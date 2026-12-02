from __future__ import annotations

from contextlib import closing

from fastapi.testclient import TestClient

from backend.agiso import (
    DIRECT_ACCOUNT_DELIVERY_GUIDE,
    EXCLUSIVE_2M_DELIVERY_GUIDE,
    EXCLUSIVE_DELIVERY_GUIDE,
    PLAN2_CODE_RE,
    format_delivery_message,
    format_trade_delivery_message,
)
from backend.db import now_iso
from backend.gateways import UpstreamError
from backend.service import SKUS


ADMIN = {"Authorization": "Bearer test-admin"}

NEW_SKUS_EXPECTED = {
    "gpt_plus_apple": ("GPTA", "6ac74ac2247ad165e50456de", "G92514493", 6.50),
    "gpt_plus_ggpay": ("GPTG", "6ae0c5f5c0080f9e151d5c21", "G81569337", 6.00),
    "gpt_pro_100": ("GPTP", "6ae9c726ed6738dee170886e", "G43648209", 72.00),
    "gmail_ytb_trial": ("GMLY", "6b105c82466cf27600359526", "G73725925", 1.20),
    "gmail_new_recovery": ("GMLR", "6b0de82509135bc1b6210452", "G89861239", 1.20),
    "gmail_multi_trial": ("GMLM", "6b05b9119363e03673ecb940", "G77693778", 1.60),
}


def _issue(client: TestClient, sku_key: str, channel: str = "taobao", **extra) -> str:
    resp = client.post(
        "/api/v1/admin/codes/issue",
        headers=ADMIN,
        json={"sku_key": sku_key, "channel": channel, **extra},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["code"]


def test_six_new_skus_seeded_with_prefixes_and_code_regex(components):
    app, _, _, _, _ = components
    with TestClient(app) as client:
        overview = client.get("/api/v1/admin/overview", headers=ADMIN)
        assert overview.status_code == 200
        by_key = {item["sku_key"]: item for item in overview.json()["skus"]}
        assert {"ultra_shared_slot", "ultra_shared_slot_random", "ultra_exclusive_admin"}.issubset(by_key)
        for sku_key, (prefix, product_id, goods_no, max_cost) in NEW_SKUS_EXPECTED.items():
            assert sku_key in by_key
            assert by_key[sku_key]["product_type"] == "account"
            assert by_key[sku_key]["canboso_product_id"] == product_id
            assert by_key[sku_key]["goods_no"] == goods_no
            assert by_key[sku_key]["max_cost_usd"] == max_cost
            code = _issue(client, sku_key)
            assert code.startswith(f"{prefix}-")
            assert PLAN2_CODE_RE.fullmatch(code) is not None
        assert by_key["gmail_new_recovery"]["title"] == "Gmail 独立新号（全设备可登·24h首登保）"


def test_instant_gpt_plus_and_gmail_direct_delivery(components):
    app, _, _, _, _ = components
    with TestClient(app) as client:
        gpt_code = _issue(client, "gpt_plus_apple")
        gpt_redeem = client.post(
            f"/api/v1/public/codes/{gpt_code}/redeem",
            json={"preflight_confirmed": True},
        )
        assert gpt_redeem.status_code == 200, gpt_redeem.text
        gpt_body = gpt_redeem.json()
        assert gpt_body["status"] == "completed"
        assert gpt_body["warranty"] is None
        assert gpt_body["fulfillment"]["completed_at"] is not None
        assert "现货秒发" in gpt_body["fulfillment"]["eta_text"]
        creds = {item["label"]: item["value"] for item in gpt_body["delivery"]["credentials"]}
        assert creds["账号邮箱"] == "gpt-plus-demo@example.com"
        assert creds["登录密码"] == "DryRunPassword!123"
        assert creds["2FA 密钥 / 附加信息"] == "JBSWY3DPEHPK3PXP"
        assert gpt_body["delivery"]["account_text"] == "gpt-plus-demo@example.com"
        assert gpt_body["delivery"]["raw_lines"] == ["gpt-plus-demo@example.com|DryRunPassword!123|JBSWY3DPEHPK3PXP"]

        warranty_attempt = client.post(
            f"/api/v1/public/codes/{gpt_code}/warranty",
            json={"admin_email": "buyer@gmail.com"},
        )
        assert warranty_attempt.status_code == 409
        assert warranty_attempt.json()["error_code"] == "WARRANTY_NOT_APPLICABLE"

        gmail_code = _issue(client, "gmail_new_recovery")
        gmail_redeem = client.post(
            f"/api/v1/public/codes/{gmail_code}/redeem",
            json={"preflight_confirmed": True},
        )
        assert gmail_redeem.status_code == 200
        gmail_body = gmail_redeem.json()
        assert gmail_body["status"] == "completed"
        assert gmail_body["warranty"] is None
        g_creds = {item["label"]: item["value"] for item in gmail_body["delivery"]["credentials"]}
        assert g_creds["账号邮箱"] == "gmail-recovery-demo@gmail.com"
        assert g_creds["登录密码"] == "DryRunGmail!123"
        assert g_creds["辅助邮箱"] == "recovery-demo@example.com"

        orders = client.get("/api/v1/admin/codes", headers=ADMIN, params={"sku_key": "gpt_plus_apple"})
        assert orders.status_code == 200
        row = orders.json()["items"][0]
        assert row["code"] == gpt_code
        assert row["display_status"] == "completed"
        assert row["store_email"] == "gpt-plus-demo@example.com"


def test_gpt_pro_100_async_waiting_and_poll_completion(components):
    app, _, canboso, _, _ = components
    with TestClient(app) as client:
        code = _issue(client, "gpt_pro_100")
        redeem = client.post(f"/api/v1/public/codes/{code}/redeem", json={"preflight_confirmed": True})
        assert redeem.status_code == 200, redeem.text
        body = redeem.json()
        assert body["status"] == "waiting_fulfillment"
        assert body["delivery"] is None
        assert body["warranty"] is None
        assert "24 小时内人工配号" in body["fulfillment"]["eta_text"]

        order_code = app.state.ledger.get_code(code)["upstream_order_code"]
        canboso.orders[order_code]["status"] = "processing"
        mid = client.post(f"/api/v1/admin/codes/{code}/poll", headers=ADMIN)
        assert mid.status_code == 200
        assert mid.json()["status"] == "waiting_fulfillment"

        canboso.orders[order_code]["status"] = "completed"
        canboso.orders[order_code]["deliveredAt"] = now_iso()
        canboso.orders[order_code]["delivery"] = {
            "accounts": [{"user": "pro-buyer@example.com", "password": "ProSecret!99", "otherInfo": "PRO2FAKEY88"}]
        }
        done = client.post(f"/api/v1/admin/codes/{code}/poll", headers=ADMIN)
        assert done.status_code == 200
        done_body = done.json()
        assert done_body["status"] == "completed"
        assert done_body["warranty"] is None
        assert done_body["completed_at"] is not None
        public_done = client.get(f"/api/v1/public/codes/{code}")
        assert public_done.status_code == 200
        assert public_done.json()["fulfillment"]["completed_at"] is not None
        creds = {item["label"]: item["value"] for item in done_body["delivery"]["credentials"]}
        assert creds == {
            "账号邮箱": "pro-buyer@example.com",
            "登录密码": "ProSecret!99",
            "2FA 密钥 / 附加信息": "PRO2FAKEY88",
        }

        with closing(app.state.ledger.connect()) as conn:
            reasons = [
                row["reason"]
                for row in conn.execute("SELECT reason FROM audit_events WHERE code=? ORDER BY rowid", (code,)).fetchall()
            ]
        assert "direct_account_order_accepted" in reasons
        assert "direct_account_poll" in reasons
        assert "direct_account_delivered" in reasons


def test_direct_account_empty_delivery_goes_manual_review_and_recovers_on_poll(components):
    app, _, canboso, _, mailer = components

    original_purchase = canboso.purchase

    def fake_empty_purchase(key, payload):
        resp = original_purchase(key, payload)
        if payload["product_id"] == "6ac74ac2247ad165e50456de":
            order_code = resp["order"]["orderCode"]
            canboso.orders[order_code] = {"orderCode": order_code, "status": "completed", "delivery": {"accounts": []}}
            return {"order": resp["order"], "payment": resp["payment"], "delivery": {"accounts": []}}
        return resp

    canboso.purchase = fake_empty_purchase
    with TestClient(app) as client:
        code = _issue(client, "gpt_plus_apple")
        redeem = client.post(f"/api/v1/public/codes/{code}/redeem", json={"preflight_confirmed": True})
        assert redeem.status_code == 200
        assert redeem.json()["status"] == "needs_manual_review"
        assert mailer.sent

        order_code = app.state.ledger.get_code(code)["upstream_order_code"]
        canboso.orders[order_code]["delivery"] = {"accounts": ["recovered@example.com|Pass!23|TOTPKEY9"]}
        polled = client.post(f"/api/v1/admin/codes/{code}/poll", headers=ADMIN)
        assert polled.status_code == 200
        polled_body = polled.json()
        assert polled_body["status"] == "completed"
        creds = {item["label"]: item["value"] for item in polled_body["delivery"]["credentials"]}
        assert creds["账号邮箱"] == "recovered@example.com"
        assert creds["登录密码"] == "Pass!23"
        assert creds["2FA 密钥 / 附加信息"] == "TOTPKEY9"


def test_safe_delivery_formats_and_ultra_exclusive_redaction_preserved(components):
    app, _, _, _, _ = components
    svc = app.state.service

    excl = svc._safe_delivery(
        {"accounts": [{"user": "store@gmail.com", "password": "SecretPassword", "verifyEmail": "rec@gmail.com"}]},
        sku_key="ultra_exclusive_admin",
    )
    assert excl["credentials"] == [{"label": "商店套餐邮箱", "value": "store@gmail.com"}]
    assert excl["raw_lines"] == ["store@gmail.com"]

    pipe_gpt = svc._safe_delivery(
        {"accounts": [{"user": "gpt@example.com|MyPass!1|SECRET2FA", "password": ""}]},
        sku_key="gpt_plus_ggpay",
    )
    assert pipe_gpt["account_text"] == "gpt@example.com"
    assert pipe_gpt["raw_lines"] == ["gpt@example.com|MyPass!1|SECRET2FA"]
    assert {c["label"]: c["value"] for c in pipe_gpt["credentials"]} == {
        "账号邮箱": "gpt@example.com",
        "登录密码": "MyPass!1",
        "2FA 密钥 / 附加信息": "SECRET2FA",
    }

    dash_gmail = svc._safe_delivery(
        {"accounts": ["mail1@gmail.com----GPass!2----backup@outlook.com"]},
        sku_key="gmail_new_recovery",
    )
    assert dash_gmail["account_text"] == "mail1@gmail.com"
    assert {c["label"]: c["value"] for c in dash_gmail["credentials"]} == {
        "账号邮箱": "mail1@gmail.com",
        "登录密码": "GPass!2",
        "辅助邮箱": "backup@outlook.com",
    }


def test_channel16688_openapi_paused_allows_direct_account_redemption(components):
    app, _, _, channel, _ = components
    svc = app.state.service

    def raise_paused(*args, **kwargs):
        raise UpstreamError(503, "16688 OpenAPI 暂不可用：平台暂停开放接口")

    channel.order_query = raise_paused
    channel.list_orders = raise_paused
    channel.query_orders = raise_paused
    channel.stock_secret_list = raise_paused
    channel.complaint_list = raise_paused

    batch_id = "BMANTEST001"
    codes = svc._generate_unique_codes("gmail_ytb_trial", 1)
    svc._persist_batch(
        batch_id,
        "gmail_ytb_trial",
        "16688",
        "G73725925",
        "manual-web-restock-gmail_ytb_trial-G73725925",
        codes,
        remark="",
        audit_reason="issued",
    )
    code = codes[0]
    with TestClient(app) as client:
        redeem = client.post(f"/api/v1/public/codes/{code}/redeem", json={"preflight_confirmed": True})
        assert redeem.status_code == 200, redeem.text
        body = redeem.json()
        assert body["status"] == "completed"
        assert body["delivery"]["account_text"] == "gmail-demo@gmail.com"

        lookup = client.get(f"/api/v1/public/codes/{code}")
        assert lookup.status_code == 200
        assert lookup.json()["status"] == "completed"
        assert lookup.json()["delivery"]["account_text"] == "gmail-demo@gmail.com"


def test_agiso_delivery_message_distinguishes_direct_account_from_exclusive():
    direct_msg = format_delivery_message(
        SKUS["gpt_plus_apple"]["title"],
        "account",
        "GPTA-1234-5678",
        "https://xiaomaoai.me/r/GPTA-1234-5678",
        sku_key="gpt_plus_apple",
    )
    assert "点链接自助提取账号信息：" in direct_msg
    assert DIRECT_ACCOUNT_DELIVERY_GUIDE in direct_msg
    assert "24 小时～7 天" in DIRECT_ACCOUNT_DELIVERY_GUIDE
    assert "及时修改密码" not in DIRECT_ACCOUNT_DELIVERY_GUIDE
    assert EXCLUSIVE_DELIVERY_GUIDE not in direct_msg

    excl_msg = format_delivery_message(
        SKUS["ultra_exclusive_admin"]["title"],
        "account",
        "U20E-1234-5678",
        "https://xiaomaoai.me/r/U20E-1234-5678",
        sku_key="ultra_exclusive_admin",
    )
    assert "点链接自助秒领会员邮箱：" in excl_msg
    assert EXCLUSIVE_DELIVERY_GUIDE in excl_msg

    mixed_msg = format_trade_delivery_message(
        [
            {"sku_key": "ultra_exclusive_admin", "code": "U20E-1111-2222"},
            {"sku_key": "gmail_ytb_trial", "code": "GMLY-3333-4444"},
        ],
        SKUS,
        "https://xiaomaoai.me",
    )
    assert "【独享整组·开通与质保须知】" in mixed_msg
    assert "【成品号·自助提货与使用须知】" in mixed_msg


def test_direct_account_colon_and_non_dict_delivery_and_replay_empty_error(components):
    app, _, canboso, _, _ = components
    # 1) Colon-delimited string list returned directly in purchase.delivery
    original_purchase = canboso.purchase

    def list_delivery_purchase(idempotency_key, payload):
        res = original_purchase(idempotency_key, payload)
        res["delivery"] = ["colon-user@example.com:SecretPass123:TOTP998877"]
        return res

    canboso.purchase = list_delivery_purchase
    with TestClient(app) as client:
        code = _issue(client, "gpt_plus_apple")
        resp = client.post(f"/api/v1/public/codes/{code}/redeem", json={"preflight_confirmed": True})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "completed"
        assert body["delivery"]["account_text"] == "colon-user@example.com"
        assert "SecretPass123" not in body["delivery"]["account_text"]
        values = [c["value"] for c in body["delivery"]["credentials"]]
        assert "colon-user@example.com" in values
        assert "SecretPass123" in values
        assert "TOTP998877" in values

        # 2) Both otherInfo and totp present in dict should preserve both
        parsed = app.state.service._safe_delivery(
            {
                "accounts": [
                    {
                        "user": "both@example.com",
                        "password": "pw1",
                        "otherInfo": "note-alpha",
                        "totp": "JBSWY3DPEHPK3PXP",
                    }
                ]
            },
            sku_key="gpt_plus_apple",
        )
        parsed_vals = [c["value"] for c in parsed["credentials"]]
        assert "note-alpha" in parsed_vals
        assert "JBSWY3DPEHPK3PXP" in parsed_vals

    # 3) replay() returning empty delivery surfaces UPSTREAM_EMPTY_DELIVERY (not CANBOSO_PURCHASE_UNCONFIRMED)
    def empty_delivery_purchase(idempotency_key, payload):
        res = original_purchase(idempotency_key, payload)
        res["order"]["status"] = "completed"
        res["delivery"] = {}
        return res

    def failing_once_purchase(*args, **kwargs):
        raise UpstreamError("UPSTREAM_ERROR", "temp err")

    canboso.purchase = failing_once_purchase
    with TestClient(app) as client:
        code2 = _issue(client, "gmail_new_recovery")
        first = client.post(f"/api/v1/public/codes/{code2}/redeem", json={"preflight_confirmed": True})
        assert first.status_code == 200
        assert first.json()["status"] == "needs_manual_review"
        canboso.purchase = empty_delivery_purchase
        replay = client.post(f"/api/v1/admin/codes/{code2}/retry", headers=ADMIN, json={"note": "retry"})
        assert replay.status_code == 503
        assert replay.json()["error_code"] == "UPSTREAM_EMPTY_DELIVERY"


def test_three_expanded_skus_direct_and_exclusive_2m_lifecycle(components):
    app, _settings, canboso, _, _ = components
    canboso.balance = 500.0
    with TestClient(app) as client:
        overview = client.get("/api/v1/admin/overview", headers=ADMIN)
        assert overview.status_code == 200
        by_key = {item["sku_key"]: item for item in overview.json()["skus"]}
        assert len(by_key) == 12

        expected_expanded = {
            "ultra_exclusive_admin_2m": ("U20M", "6acc3a4a9c22979a68b4be08", 142.0),
            "gmail_old_ytb_trial": ("GMLO", "6b0f7dfb035522f04bad5e08", 2.50),
            "capcut_pro_30d": ("CC30", "6b0f1457035522f04b98aa95", 2.50),
        }
        for sku_key, (prefix, product_id, max_cost) in expected_expanded.items():
            assert sku_key in by_key
            assert by_key[sku_key]["product_type"] == "account"
            assert by_key[sku_key]["canboso_product_id"] == product_id
            assert by_key[sku_key]["max_cost_usd"] == max_cost
            code = _issue(client, sku_key)
            assert code.startswith(f"{prefix}-")
            assert PLAN2_CODE_RE.fullmatch(code) is not None

        # 1) Direct instant delivery: gmail_old_ytb_trial & capcut_pro_30d
        gmail_old_code = _issue(client, "gmail_old_ytb_trial")
        r_old = client.post(f"/api/v1/public/codes/{gmail_old_code}/redeem", json={"preflight_confirmed": True})
        assert r_old.status_code == 200, r_old.text
        body_old = r_old.json()
        assert body_old["status"] == "completed"
        assert body_old["warranty"] is None
        assert any(c["value"] == "gmail-old-demo@gmail.com" for c in body_old["delivery"]["credentials"])

        capcut_code = _issue(client, "capcut_pro_30d")
        r_cc = client.post(f"/api/v1/public/codes/{capcut_code}/redeem", json={"preflight_confirmed": True})
        assert r_cc.status_code == 200, r_cc.text
        body_cc = r_cc.json()
        assert body_cc["status"] == "completed"
        assert body_cc["warranty"] is None
        assert any(c["value"] == "capcut-pro-demo@example.com" for c in body_cc["delivery"]["credentials"])

        # 2) Exclusive admin 2m lifecycle: deliver store email -> warranty submit -> pending_warranty_ack -> ack -> activated -> 60d retention
        u2m_code = _issue(client, "ultra_exclusive_admin_2m")
        r_u2m = client.post(f"/api/v1/public/codes/{u2m_code}/redeem", json={"preflight_confirmed": True})
        assert r_u2m.status_code == 200, r_u2m.text
        body_u2m = r_u2m.json()
        assert body_u2m["status"] == "delivered_pending_warranty"
        assert body_u2m["warranty"]["status"] == "pending"
        assert body_u2m["delivery"]["account_text"] == "store-ultra@example.com"

        w_resp = client.post(
            f"/api/v1/public/codes/{u2m_code}/warranty",
            data={"admin_email": "owner2m@gmail.com", "admin_email_confirm": "owner2m@gmail.com"},
        )
        assert w_resp.status_code == 200, w_resp.text
        assert w_resp.json()["status"] == "completed"
        assert w_resp.json()["warranty"]["status"] == "submitted"

        ov_after_submit = client.get("/api/v1/admin/overview", headers=ADMIN).json()
        assert ov_after_submit["counts"]["pending_warranty_ack"] == 1

        ack_resp = client.post(f"/api/v1/admin/codes/{u2m_code}/warranty-ack", headers=ADMIN, json={"note": "registered 2m"})
        assert ack_resp.status_code == 200, ack_resp.text
        assert ack_resp.json()["warranty"]["status"] == "registered_upstream"

        act_resp = client.post(
            f"/api/v1/admin/codes/{u2m_code}/exclusive-activated",
            headers=ADMIN,
            json={"activated": True, "note": "family active"},
        )
        assert act_resp.status_code == 200, act_resp.text
        assert act_resp.json()["warranty"]["activated_at"] is not None
        pub_u2m = client.get(f"/api/v1/public/codes/{u2m_code}")
        assert pub_u2m.status_code == 200
        assert pub_u2m.json()["fulfillment"]["exclusive_activated_at"] is not None

        # Backdate completed_at by 61 days to confirm 60-day cycle & expired copy
        with closing(app.state.ledger.connect()) as conn:
            conn.execute(
                "UPDATE codes SET completed_at = '2026-09-01T00:00:00+00:00' WHERE code = ?",
                (u2m_code,),
            )
            conn.commit()
        ret = client.get("/api/v1/admin/retention/candidates", headers=ADMIN)
        assert ret.status_code == 200, ret.text
        renewals = {item["code"]: item for item in ret.json()["exclusive_renewals"]}
        assert u2m_code in renewals
        assert renewals[u2m_code]["expires_at"].startswith("2026-10-31")
        assert "60 天使用周期已到期" in renewals[u2m_code]["copy_text"]

        # 3) Agiso delivery guides distinguish 2m exclusive & mention CapCut
        assert "CapCut Pro" in DIRECT_ACCOUNT_DELIVERY_GUIDE
        msg_2m = format_delivery_message(
            SKUS["ultra_exclusive_admin_2m"]["title"],
            "account",
            u2m_code,
            f"https://xiaomaoai.me/r/{u2m_code}",
            sku_key="ultra_exclusive_admin_2m",
        )
        assert "2 个月（60 天）" in msg_2m
        assert "不含 YouTube Premium" in msg_2m
        assert EXCLUSIVE_2M_DELIVERY_GUIDE in msg_2m

        mixed = format_trade_delivery_message(
            [
                {"sku_key": "ultra_exclusive_admin", "code": "U20E-1111-2222"},
                {"sku_key": "ultra_exclusive_admin_2m", "code": "U20M-3333-4444"},
                {"sku_key": "capcut_pro_30d", "code": "CC30-5555-6666"},
            ],
            SKUS,
            "https://xiaomaoai.me",
        )
        assert "【独享整组·开通与质保须知】" in mixed
        assert "【独享整组（2个月）·开通与质保须知】" in mixed
        assert "【成品号·自助提货与使用须知】" in mixed
