from __future__ import annotations

from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from backend.agiso import (
    ADOBE_ACCOUNT_DELIVERY_GUIDE,
    ADOBE_SLOT_DELIVERY_GUIDE,
    AGISO_GUIDE_TEMPLATES,
    CANVA_INVITE_DELIVERY_GUIDE,
    CAPCUT_DIRECT_DELIVERY_GUIDE,
    CLAUDE_API_VIP2_DELIVERY_GUIDE,
    CLAUDE_API_VIP3_DELIVERY_GUIDE,
    DIRECT_ACCOUNT_DELIVERY_GUIDE,
    EXCLUSIVE_2M_DELIVERY_GUIDE,
    EXCLUSIVE_DELIVERY_GUIDE,
    GMAIL_DIRECT_DELIVERY_GUIDE,
    GPT_BUSINESS_SLOT_DELIVERY_GUIDE,
    GPT_DIRECT_DELIVERY_GUIDE,
    PLAN2_CODE_RE,
    SLOT_ANTIGRAVITY_EXCLUSIVE_DELIVERY_GUIDE,
    VIBI_ELEVENLABS_DELIVERY_GUIDE,
    format_delivery_message,
    format_trade_delivery_message,
    is_exclusive_admin_sku,
    resolve_agiso_guide_key,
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
    "gmail_new_recovery": ("GMLR", "6b105c82466cf27600359526", "G89861239", 1.20),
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
        assert g_creds["账号邮箱"] == "gmail-demo@gmail.com"
        assert g_creds["登录密码"] == "DryRunGmail!123"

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
    assert GPT_DIRECT_DELIVERY_GUIDE in direct_msg
    assert "3–7 天" in GMAIL_DIRECT_DELIVERY_GUIDE
    assert "gmailcheck.com" in GMAIL_DIRECT_DELIVERY_GUIDE
    assert "mail.google.com" in GMAIL_DIRECT_DELIVERY_GUIDE
    assert "最后改密码" in GMAIL_DIRECT_DELIVERY_GUIDE
    assert "首登成功即质保结束" in GMAIL_DIRECT_DELIVERY_GUIDE
    assert "及时修改密码" not in GMAIL_DIRECT_DELIVERY_GUIDE
    assert "第一时间改密" not in GMAIL_DIRECT_DELIVERY_GUIDE
    for bad_word in ("防呆", "防扯皮", "违者", "严禁", "节点", "梯子", "VPN", "代理", "接码", "ZeroAI"):
        assert bad_word not in GMAIL_DIRECT_DELIVERY_GUIDE
    assert "24 小时～7 天" in DIRECT_ACCOUNT_DELIVERY_GUIDE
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
    assert "【Gmail 成品号·自助提货与使用须知】" in mixed_msg
    assert GMAIL_DIRECT_DELIVERY_GUIDE in mixed_msg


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
        assert len(by_key) == 24

        expected_expanded = {
            "ultra_exclusive_admin_2m": ("U20M", "6acc3a4a9c22979a68b4be08", 142.0),
            "gmail_old_ytb_trial": ("GMLO", "6b0f7dfb035522f04bad5e08", 2.50),
            "capcut_pro_30d": ("CC30", "6b09c6c75141b688825cf975", 1.80),
        }
        for sku_key, (prefix, product_id, max_cost) in expected_expanded.items():
            assert sku_key in by_key
            assert by_key[sku_key]["product_type"] == "account"
            assert by_key[sku_key]["canboso_product_id"] == product_id
            assert by_key[sku_key]["max_cost_usd"] == max_cost
            code = _issue(client, sku_key)
            assert code.startswith(f"{prefix}-")
            assert PLAN2_CODE_RE.fullmatch(code) is not None
        assert by_key["capcut_pro_30d"]["goods_no"] == "G14859982"
        assert by_key["gmail_old_ytb_trial"]["goods_no"] == "G90854840"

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
        assert "【CapCut Pro 成品号·自助提货与使用须知】" in mixed
        assert CAPCUT_DIRECT_DELIVERY_GUIDE in mixed


def test_all_23_skus_registry_prefixes_regex_public_row_and_unknown_sku_error(components):
    app, _, _, _, _ = components
    svc = app.state.service
    assert len(SKUS) == 24

    prefixes = [meta["code_prefix"] for meta in SKUS.values()]
    assert len(set(prefixes)) == 24
    eligible_skus = {key for key, meta in SKUS.items() if meta.get("retention_upgrade_eligible")}
    assert eligible_skus == {"ultra_shared_slot", "ultra_shared_slot_random"}

    with pytest.raises(ValueError, match="UNKNOWN_SKU_PREFIX"):
        svc._new_code("nonexistent_sku_xyz")

    with TestClient(app) as client:
        for sku_key, meta in SKUS.items():
            code = _issue(client, sku_key)
            assert code.startswith(f"{meta['code_prefix']}-")
            assert PLAN2_CODE_RE.fullmatch(code) is not None
            assert PLAN2_CODE_RE.findall(f"提货码：{code} 链接：https://xiaomaoai.me/r/{code}") == [code, code]

            pub = client.get(f"/api/v1/public/codes/{code}")
            assert pub.status_code == 200, pub.text
            body = pub.json()
            assert body["fulfillment_flow"] == meta["fulfillment_flow"]
            assert body["delivery_format"] == meta["delivery_format"]
            assert body["fulfillment"]["eta_text"]
            if meta["fulfillment_flow"] not in {"google_ultra_slot", "exclusive_admin"}:
                assert body["fulfillment"]["eta_text"] == meta["eta_text"]


def test_multi_format_lossless_delivery_parsing_and_top_level_extraction(components):
    app, _, _, _, _ = components
    svc = app.state.service

    # 1) invite_link: single URL, multi-segment pipe, and top-level inviteUrl
    canva_single = svc._safe_delivery({"accounts": ["https://www.canva.com/brand/join?token=AAA"]}, sku_key="canva_pro_1m")
    assert canva_single["account_text"] == "https://www.canva.com/brand/join?token=AAA"
    assert canva_single["credentials"] == [{"label": "邀请链接", "value": "https://www.canva.com/brand/join?token=AAA"}]

    canva_pipe = svc._safe_delivery(
        {"accounts": ["https://www.canva.com/brand/join?token=BBB|仅限一次使用"]},
        sku_key="canva_pro_1m",
    )
    assert {c["label"]: c["value"] for c in canva_pipe["credentials"]} == {
        "邀请链接": "https://www.canva.com/brand/join?token=BBB",
        "附加信息": "仅限一次使用",
    }

    extracted_url = svc._extract_order_delivery({"orderCode": "ORD1", "inviteUrl": "https://www.canva.com/brand/join?token=TOP"})
    canva_top = svc._safe_delivery(extracted_url, sku_key="canva_pro_1m")
    assert canva_top["credentials"] == [{"label": "邀请链接", "value": "https://www.canva.com/brand/join?token=TOP"}]

    # 2) adobe_3field: 3-part, 4-part lossless, 2-part fallback, and structured dict
    adobe_3 = svc._safe_delivery({"accounts": ["cc@example.com|MailPwd!1|AdobePwd!2"]}, sku_key="adobe_cc_account_1m")
    assert adobe_3["account_text"] == "cc@example.com"
    assert adobe_3["credentials"] == [
        {"label": "账号邮箱", "value": "cc@example.com"},
        {"label": "邮箱密码", "value": "MailPwd!1"},
        {"label": "Adobe 登录密码", "value": "AdobePwd!2"},
    ]

    adobe_4 = svc._safe_delivery(
        {"accounts": ["cc4@example.com|MailPwd!1|AdobePwd!2|100GB-Personal"]},
        sku_key="adobe_cc_account_1m",
    )
    assert [c["label"] for c in adobe_4["credentials"]] == ["账号邮箱", "邮箱密码", "Adobe 登录密码", "附加信息"]
    assert adobe_4["credentials"][3]["value"] == "100GB-Personal"

    adobe_2 = svc._safe_delivery({"accounts": ["cc2@example.com|SimplePwd!1"]}, sku_key="adobe_cc_account_1m")
    assert adobe_2["credentials"] == [
        {"label": "账号邮箱", "value": "cc2@example.com"},
        {"label": "登录密码", "value": "SimplePwd!1"},
    ]

    adobe_dict = svc._safe_delivery(
        {"accounts": [{"email": "dict@example.com", "emailPassword": "EP1", "adobePassword": "AP2"}]},
        sku_key="adobe_cc_account_1m",
    )
    assert {c["label"]: c["value"] for c in adobe_dict["credentials"]} == {
        "账号邮箱": "dict@example.com",
        "邮箱密码": "EP1",
        "Adobe 登录密码": "AP2",
    }

    # 3) api_relay: pipe url|key, multiline Key: Value, and top-level baseUrl + apiKey
    api_pipe = svc._safe_delivery(
        {"accounts": ["https://api.nghimmo.com/redeem|sk-ant-vip2-9999|30d"]},
        sku_key="claude_api_10m",
    )
    assert api_pipe["account_text"] == "sk-ant-vip2-9999"
    assert api_pipe["credentials"] == [
        {"label": "接口/兑换地址", "value": "https://api.nghimmo.com/redeem"},
        {"label": "API Key / 兑换码", "value": "sk-ant-vip2-9999"},
        {"label": "附加信息", "value": "30d"},
    ]

    api_multiline = svc._safe_delivery(
        {"text": "Base URL: https://gpt.teamsoclo.site/\nAPI Key: sk-vip3-abcdef123456\nQuota: 100M"},
        sku_key="claude_api_100m",
    )
    assert api_multiline["credentials"] == [
        {"label": "接口/兑换地址", "value": "https://gpt.teamsoclo.site/"},
        {"label": "API Key / 兑换码", "value": "sk-vip3-abcdef123456"},
        {"label": "Quota", "value": "100M"},
    ]

    extracted_api = svc._extract_order_delivery(
        {"orderCode": "ORD2", "baseUrl": "https://gpt.teamsoclo.site/", "apiKey": "sk-vip3-top"}
    )
    api_top = svc._safe_delivery(extracted_api, sku_key="claude_api_200m")
    assert {c["label"]: c["value"] for c in api_top["credentials"]} == {
        "接口/兑换地址": "https://gpt.teamsoclo.site/",
        "API Key / 兑换码": "sk-vip3-top",
    }

    # 4) voucher: single activation code, url|code, and top-level redeemCode
    vibi_single = svc._safe_delivery({"accounts": ["VIBI-CODE-131K"]}, sku_key="elevenlabs_131k")
    assert vibi_single["account_text"] == "VIBI-CODE-131K"
    assert vibi_single["credentials"] == [{"label": "Vibi.Pro 激活码", "value": "VIBI-CODE-131K"}]

    vibi_pipe = svc._safe_delivery(
        {"accounts": ["https://vibi.pro|VIBI-300K-XYZ|永久不过期"]},
        sku_key="elevenlabs_300k",
    )
    assert vibi_pipe["account_text"] == "VIBI-300K-XYZ"
    assert vibi_pipe["credentials"] == [
        {"label": "兑换链接", "value": "https://vibi.pro"},
        {"label": "Vibi.Pro 激活码", "value": "VIBI-300K-XYZ"},
        {"label": "附加信息", "value": "永久不过期"},
    ]

    extracted_voucher = svc._extract_order_delivery({"orderCode": "ORD3", "redeemCode": "VIBI-1M-TOP"})
    vibi_top = svc._safe_delivery(extracted_voucher, sku_key="elevenlabs_1m")
    assert vibi_top["credentials"] == [{"label": "Vibi.Pro 激活码", "value": "VIBI-1M-TOP"}]


def test_new_skus_end_to_end_dry_run_redemption(components):
    app, _, canboso, _, _ = components
    canboso.balance = 500.0
    with TestClient(app) as client:
        direct_cases = [
            ("canva_pro_1m", "invite_link", "邀请链接", "https://www.canva.com/brand/join?token=DRYRUNCANVA001"),
            ("adobe_cc_account_1m", "adobe_3field", "Adobe 登录密码", "AdobePass!456"),
            ("claude_api_10m", "api_relay", "API Key / 兑换码", "sk-vip2-10m-dryrun-key"),
            ("claude_api_100m", "api_relay", "API Key / 兑换码", "CDK-VIP3-100M-DRYRUN"),
            ("elevenlabs_131k", "voucher", "Vibi.Pro 激活码", "VIBI-131K-DRYRUN-01"),
        ]
        for sku_key, expected_format, expected_label, expected_value in direct_cases:
            code = _issue(client, sku_key)
            resp = client.post(f"/api/v1/public/codes/{code}/redeem", json={"preflight_confirmed": True})
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["status"] == "completed"
            assert body["fulfillment_flow"] == "direct_account"
            assert body["delivery_format"] == expected_format
            creds = {item["label"]: item["value"] for item in body["delivery"]["credentials"]}
            assert creds[expected_label] == expected_value


def test_agiso_new_sku_guides_have_no_cross_contamination():
    forbidden_taobao_words = ("虚拟服务", "非空包裹", "非实物", "虚拟发货", "无需物流")
    google_family_terms = ("Google 家庭组", "payments.google.com", "g.co/yourfamily", "49.9 元", "最近 12 个月")

    cases = [
        ("canva_pro_1m", "CNVA-1111-2222", CANVA_INVITE_DELIVERY_GUIDE, ("Canva Pro",), ("ChatGPT", "Gmail", *google_family_terms)),
        ("gpt_business_slot_1m", "GPTB-1111-2222", GPT_BUSINESS_SLOT_DELIVERY_GUIDE, ("Workspace", "24 小时"), ("Gmail", *google_family_terms)),
        ("adobe_cc_account_1m", "ADBA-1111-2222", ADOBE_ACCOUNT_DELIVERY_GUIDE, ("Adobe 登录密码", "100GB"), ("ChatGPT", "Gmail", *google_family_terms)),
        ("adobe_cc_slot_1m", "ADBS-1111-2222", ADOBE_SLOT_DELIVERY_GUIDE, ("Adobe 账号邮箱", "reseller.ado-besoft.com/status"), ("ChatGPT", "Gmail", *google_family_terms)),
        ("claude_api_10m", "CL10-1111-2222", CLAUDE_API_VIP2_DELIVERY_GUIDE, ("api.nghimmo.com",), ("ChatGPT", "Gmail", *google_family_terms)),
        ("claude_api_100m", "CL1H-1111-2222", CLAUDE_API_VIP3_DELIVERY_GUIDE, ("redeem.teamsoclo.site", "gpt.teamsoclo.site"), ("ChatGPT", "Gmail", *google_family_terms)),
        ("elevenlabs_131k", "EL13-1111-2222", VIBI_ELEVENLABS_DELIVERY_GUIDE, ("Vibi.Pro", "vibi.pro", "并非 ElevenLabs 官网直充"), ("ChatGPT", "Gmail", *google_family_terms)),
    ]
    for sku_key, code, expected_guide, must_include, must_exclude in cases:
        sku = SKUS[sku_key]
        msg = format_delivery_message(
            sku["title"],
            sku["product_type"],
            code,
            f"https://xiaomaoai.me/r/{code}",
            sku_key=sku_key,
        )
        assert expected_guide in msg
        for token in must_include:
            assert token in msg, f"{sku_key} missing {token}"
        for bad in (*must_exclude, *forbidden_taobao_words):
            assert bad not in msg, f"{sku_key} leaked {bad}"

    mixed_new = format_trade_delivery_message(
        [
            {"sku_key": "gpt_business_slot_1m", "code": "GPTB-1111-2222"},
            {"sku_key": "elevenlabs_131k", "code": "EL13-3333-4444"},
        ],
        SKUS,
        "https://xiaomaoai.me",
    )
    assert "【ChatGPT Business 独享席位·提货与使用须知】" in mixed_new
    assert "【ElevenLabs 语音积分（Vibi.Pro 兑换）·提货与使用须知】" in mixed_new
    for bad in (*google_family_terms, *forbidden_taobao_words):
        assert bad not in mixed_new


def test_ultra_exclusive_slot_catalog_isolation_and_flow(components):
    app, _settings, canboso, _, _ = components
    canboso.balance = 500.0
    sku = SKUS["ultra_exclusive_slot"]
    assert sku["code_prefix"] == "U20F"
    assert sku["product_type"] == "slot"
    assert sku["fulfillment_flow"] == "google_ultra_slot"
    assert sku["delivery_format"] == "slot_invite"
    assert sku["product_id"] == "6b1103e116018071fe89a263"
    assert sku["reference_price_usd"] == pytest.approx(49.38)
    assert sku["max_cost_usd"] == pytest.approx(55.0)
    assert sku["retention_upgrade_eligible"] is False
    assert sku["agiso_guide_key"] == "google_ultra_antigravity_slot"
    assert is_exclusive_admin_sku("ultra_exclusive_slot") is False
    assert PLAN2_CODE_RE.fullmatch("U20F-AB12-CD34") is not None
    assert resolve_agiso_guide_key("ultra_exclusive_slot", sku_meta=sku) == "google_ultra_antigravity_slot"

    guide_msg = format_delivery_message(
        sku["title"],
        sku["product_type"],
        "U20F-AB12-CD34",
        "https://xiaomaoai.me/r/U20F-AB12-CD34",
        sku_key="ultra_exclusive_slot",
    )
    assert SLOT_ANTIGRAVITY_EXCLUSIVE_DELIVERY_GUIDE in guide_msg
    for token in (
        "100% 独享完整 Family x20 Ultra 额度",
        "仅限 Antigravity（反重力）使用",
        "严禁使用 VEO3 / Google Flow",
        "质保 30 天",
        "24 小时内修复",
        "无法修复则退款",
        "38 元/次",
        "主号邀请次数上限",
    ):
        assert token in guide_msg
    for bad in ("49.9 元", "0 积分", "虚拟发货", "上游", "$5", "Canboso", "canboso"):
        assert bad not in guide_msg
    for guide_key, tpl in AGISO_GUIDE_TEMPLATES.items():
        combined_guide = f"{tpl['link_label']}\n{tpl['section_title']}\n{tpl['guide']}"
        for secret_word in ("上游", "$5", "Canboso", "canboso"):
            assert secret_word not in combined_guide, f"{guide_key} leaked {secret_word}"

    with TestClient(app) as client:
        code = _issue(client, "ultra_exclusive_slot", channel="ldxp")
        assert code.startswith("U20F-")
        redeem_resp = client.post(
            f"/api/v1/public/codes/{code}/redeem",
            json={"buyer_email": "antigravity.user@gmail.com", "preflight_confirmed": True},
        )
        assert redeem_resp.status_code == 200, redeem_resp.text
        body = redeem_resp.json()
        assert body["status"] == "waiting_fulfillment"
        assert body["fulfillment_flow"] == "google_ultra_slot"
        assert body["delivery_format"] == "slot_invite"

        order_code = next(iter(canboso.orders))
        canboso.orders[order_code]["status"] = "completed"
        canboso.orders[order_code]["deliveredAt"] = now_iso()
        refresh_resp = client.post(f"/api/v1/public/codes/{code}/refresh")
        assert refresh_resp.status_code == 200, refresh_resp.text
        polled = refresh_resp.json()
        assert polled["status"] == "completed"

        candidates_resp = client.get("/api/v1/admin/retention/candidates", headers=ADMIN)
        assert candidates_resp.status_code == 200, candidates_resp.text
        candidates = candidates_resp.json()
        assert code not in {item["code"] for item in candidates["exclusive_renewals"]}
        assert code not in {item["latest_code"] for item in candidates["shared_upgrade_targets"]}


def test_gmail_credential_parsing_tab_space_2fa_and_plain_pipe(components):
    app, _, _, _, _ = components
    svc = app.state.service

    # 1) Tab-delimited 4-part Gmail old account (string entry)
    tab_line = "old-buyer@gmail.com\tOldPass!88\trecovery@bareed.ws\tMFRGGZDFMZTWQ2LKMFRGGZDFMZTWQ2LK"
    tab_parsed = svc._safe_delivery({"accounts": [tab_line]}, sku_key="gmail_old_ytb_trial")
    assert tab_parsed["account_text"] == "old-buyer@gmail.com"
    assert tab_parsed["credentials"] == [
        {"label": "账号邮箱", "value": "old-buyer@gmail.com"},
        {"label": "登录密码", "value": "OldPass!88"},
        {"label": "辅助邮箱", "value": "recovery@bareed.ws"},
        {"label": "2FA 密钥", "value": "MFRGGZDFMZTWQ2LKMFRGGZDFMZTWQ2LK"},
    ]

    # 1b) Tab-delimited line whose password contains '|' or '----' must split on tab first
    tab_pipe_line = "old-pipepass@gmail.com\tPass|123----X\trec@bareed.ws\tMFRGGZDFMZTWQ2LKMFRGGZDFMZTWQ2LK"
    tab_pipe_parsed = svc._safe_delivery({"accounts": [tab_pipe_line]}, sku_key="gmail_old_ytb_trial")
    assert tab_pipe_parsed["account_text"] == "old-pipepass@gmail.com"
    assert tab_pipe_parsed["credentials"] == [
        {"label": "账号邮箱", "value": "old-pipepass@gmail.com"},
        {"label": "登录密码", "value": "Pass|123----X"},
        {"label": "辅助邮箱", "value": "rec@bareed.ws"},
        {"label": "2FA 密钥", "value": "MFRGGZDFMZTWQ2LKMFRGGZDFMZTWQ2LK"},
    ]

    # 2) Tab-delimited 4-part inside dict user field with empty password
    tab_dict_parsed = svc._safe_delivery(
        {"accounts": [{"user": tab_line, "password": ""}]},
        sku_key="gmail_old_ytb_trial",
    )
    assert tab_dict_parsed["account_text"] == "old-buyer@gmail.com"
    assert tab_dict_parsed["credentials"] == tab_parsed["credentials"]

    # 3) Pipe-delimited 3-part Gmail old account with space-grouped 32-char Base32 TOTP secret
    spaced_secret = "AAAA BBBB CCCC DDDD EEEE FFFF GGGG HHHH"
    pipe_2fa = svc._safe_delivery(
        {"accounts": [f"old-pipe@gmail.com|PipePass!99|{spaced_secret}"]},
        sku_key="gmail_old_ytb_trial",
    )
    assert pipe_2fa["account_text"] == "old-pipe@gmail.com"
    assert pipe_2fa["credentials"] == [
        {"label": "账号邮箱", "value": "old-pipe@gmail.com"},
        {"label": "登录密码", "value": "PipePass!99"},
        {"label": "2FA 密钥", "value": spaced_secret},
    ]

    # 4) Pure email|pass Gmail accounts (no recovery email, no 2FA)
    for sku_key in ("gmail_ytb_trial", "gmail_new_recovery", "gmail_multi_trial"):
        plain = svc._safe_delivery({"accounts": ["plain@gmail.com|PlainPass!12"]}, sku_key=sku_key)
        assert plain["account_text"] == "plain@gmail.com"
        assert plain["credentials"] == [
            {"label": "账号邮箱", "value": "plain@gmail.com"},
            {"label": "登录密码", "value": "PlainPass!12"},
        ]

    # 5) Non-TOTP extras (pure digits, URL, short note) remain labeled as 附加信息
    non_totp = svc._safe_delivery(
        {"accounts": ["note@gmail.com|Pass!12|2345672345672345|https://mail.google.com|2019老号"]},
        sku_key="gmail_old_ytb_trial",
    )
    assert non_totp["credentials"] == [
        {"label": "账号邮箱", "value": "note@gmail.com"},
        {"label": "登录密码", "value": "Pass!12"},
        {"label": "附加信息", "value": "2345672345672345"},
        {"label": "附加信息", "value": "https://mail.google.com"},
        {"label": "附加信息", "value": "2019老号"},
    ]

    # 5b) English phrases / notes on non-GPT email_pass SKUs (e.g. CapCut) must NOT be mislabeled as 2FA
    capcut_note = svc._safe_delivery(
        {"accounts": ["cap@gmail.com|Pass!123|YouTube Premium Trial"]},
        sku_key="capcut_pro_30d",
    )
    assert capcut_note["credentials"] == [
        {"label": "账号邮箱", "value": "cap@gmail.com"},
        {"label": "登录密码", "value": "Pass!123"},
        {"label": "附加信息", "value": "YouTube Premium Trial"},
    ]

    # 6) Direct _looks_like_totp_secret checks
    assert svc._looks_like_totp_secret("AAAA BBBB CCCC DDDD EEEE FFFF GGGG HHHH") is True
    assert svc._looks_like_totp_secret("JBSWY3DPEHPK3PXP") is True
    assert svc._looks_like_totp_secret("JBSWY3DPEHPK3PXP====") is True
    assert svc._looks_like_totp_secret("mfrggzdfmztwq2lkmfrggzdfmztwq2lk") is True
    assert svc._looks_like_totp_secret("jbsw y3dp ehpk 3pxp") is True
    assert svc._looks_like_totp_secret("2345672345672345") is False
    assert svc._looks_like_totp_secret("recovery@bareed.ws") is False
    assert svc._looks_like_totp_secret("https://2fa.live/abcdef123456") is False
    assert svc._looks_like_totp_secret("SHORTKEY") is False
    assert svc._looks_like_totp_secret("A" * 65) is False
    assert svc._looks_like_totp_secret("ABCDEFGHIJ======") is False
    assert svc._looks_like_totp_secret("YouTube Premium Trial") is False
    assert svc._looks_like_totp_secret("Manual account no phone") is False
    assert svc._looks_like_totp_secret("manual account no phone") is False
    assert svc._looks_like_totp_secret("CapCut Pro Personal") is False
    assert svc._looks_like_totp_secret("StrongPass234567") is False
    assert svc._looks_like_totp_secret("AbCdEfGh2345JkLm") is False
    assert svc._looks_like_totp_secret("capcutpropersonal") is False
    assert svc._looks_like_totp_secret("four word test code") is False
