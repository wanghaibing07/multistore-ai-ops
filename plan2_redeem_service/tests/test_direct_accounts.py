from __future__ import annotations

from contextlib import closing
import json
import time
from pathlib import Path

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
    CODEX_API_DELIVERY_GUIDE,
    DIRECT_ACCOUNT_DELIVERY_GUIDE,
    EXCLUSIVE_DELIVERY_GUIDE,
    GMAIL_DIRECT_DELIVERY_GUIDE,
    GPT_BUSINESS_SLOT_DELIVERY_GUIDE,
    GPT_BUSINESS_SLOT_RENEWABLE_DELIVERY_GUIDE,
    GPT_DIRECT_DELIVERY_GUIDE,
    GPT_PLUS_DIRECT_DELIVERY_GUIDE,
    GPT_PRO_200_DIRECT_DELIVERY_GUIDE,
    GPT_PRO_500_DIRECT_DELIVERY_GUIDE,
    GPT_PRO_DIRECT_DELIVERY_GUIDE,
    PLAN2_CODE_RE,
    SLOT_ANTIGRAVITY_EXCLUSIVE_DELIVERY_GUIDE,
    VIBI_ELEVENLABS_DELIVERY_GUIDE,
    format_delivery_message,
    format_trade_delivery_message,
    is_exclusive_admin_sku,
    resolve_agiso_guide_key,
)
from backend.db import now_iso
from backend.app import create_app
from backend.config import Settings
from backend.gateways import DryRunCanboso
from backend.gateways import UpstreamError
from backend.service import Mailer
from backend.service import SKUS
from backend.telegram_forwarder import DryRunTelegramForwarder
from tests.conftest import Fake16688


ADMIN = {"Authorization": "Bearer test-admin"}

NEW_SKUS_EXPECTED = {
    "gpt_plus_apple": ("GPTA", "6ac74ac2247ad165e50456de", "G92514493", 9.50),
    "gpt_plus_ggpay": ("GPTG", "6ae0c5f5c0080f9e151d5c21", "G81569337", 6.50),
    "gpt_pro_100": ("GPTP", "6ae9c726ed6738dee170886e", "G43648209", 74.00),
    "gmail_ytb_trial": ("GMLY", "6b105c82466cf27600359526", "G73725925", 1.20),
    "gmail_new_recovery": ("GMLR", "6b105c82466cf27600359526", "G89861239", 1.20),
    "gmail_multi_trial": ("GMLM", "6b1711233c147a05e8ec67b3", "G77693778", 1.60),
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
        assert creds["2FA 密钥"] == "JBSWY3DPEHPK3PXP"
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


def test_gpt_delivery_requires_email_and_password(components):
    app, *_ = components
    for text in ("demo@example.com", "demo@example.com||backup@example.com",
                 "demo@example.com | 卖家正在处理订单，请稍候", "账号准备中\n请稍后查看"):
        parsed = app.state.service._safe_delivery({"accounts": [text]}, sku_key="gpt_pro_100")
        assert not app.state.service._has_delivery_credentials(parsed)


@pytest.mark.parametrize("signal", [
    {"status": "completed"}, {"status": "processing", "fulfillmentStatus": "delivered"},
    {"status": "processing", "deliveredAt": "recent"},
])
def test_direct_shipped_progress_is_distinct_from_buyer_delivery(components, signal):
    app, _, canboso, *_ = components
    svc = app.state.service
    with TestClient(app) as client:
        code = _issue(client, "gpt_pro_200")
        path = f"/api/v1/public/codes/{code}"
        accepted = client.post(f"{path}/redeem", json={"preflight_confirmed": True}).json()
        assert accepted["status"] == "waiting_fulfillment"
        assert not accepted["fulfillment"]["progress_label"]
        order = app.state.ledger.get_code(code)["upstream_order_code"]
        if "deliveredAt" in signal:
            signal = {**signal, "deliveredAt": now_iso()}
        canboso.orders[order].update(**signal, delivery={})
        bot = DryRunTelegramForwarder(bot_delivery_enabled=True, bot_target="test")
        bot.bot_deliveries[order] = "Supplier instructions | account | pending verification"
        svc.tg_forwarder = bot
        refreshed = client.post(f"{path}/refresh").json()
        assert refreshed["fulfillment"]["progress_label"] == "上游已发货，正在同步"
        assert not bot.fetched_orders
        pending = svc.poll(code)
        assert pending["fulfillment"]["progress_label"] == "上游已发货，正在同步"
        assert pending["delivery"] is None
        with app.state.ledger.transaction(immediate=True) as conn:
            conn.execute("UPDATE codes SET delivery_json=? WHERE code=?",
                         (json.dumps({"raw_lines": ["unverified-marker"]}), code))
        assert client.get(path).json()["delivery"] is None
        svc.poll(code, allow_manual_review=True)
        for result in (client.get(path), client.post(f"{path}/refresh")):
            assert "no-store" in result.headers["cache-control"]
            body = result.json()
            assert body["status"] == "needs_manual_review"
            assert body["delivery"] is None
            assert body["fulfillment"]["progress_stage"] == "manual_review"
            assert body["fulfillment"]["progress_label"] == "上游已发货，交付信息待核对"
            assert "无需重复提货" in body["buyer_notice"]
            assert "Supplier instructions" not in result.text and order not in result.text
        row = app.state.ledger.get_code(code)
        for override in ({"upstream_status": "cancelled"}, {"last_error_code": "LOW_BALANCE"},
                         {"channel": "16688", "last_error_code": "CHANNEL16688_RECIPIENT_DISPUTED"},
                         {"upstream_order_code": None}, {"status": "revoked"}):
            assert not svc.public_row({**row, **override})["fulfillment"]["progress_label"]
        assert svc.public_row({**row, "channel": "agent"})["support_wechat"] == ""
        legacy = svc.public_row({**row, "status": "completed", "last_error_code": None})
        assert legacy["status"] == "needs_manual_review"
        assert legacy["delivery"] is None
        assert "unverified-marker" not in json.dumps(legacy)
        canboso.orders[order]["delivery"] = {"accounts": ["test@example.com|Demo-Only!42"]}
        recovered = svc.poll(code, allow_manual_review=True)
        assert recovered["status"] == "completed"
        assert not recovered["fulfillment"]["progress_label"]
        assert not recovered["buyer_notice"]


def test_pro_rejects_mixed_or_unverified_delivery(components):
    app, *_ = components
    for entry in (
        "Supplier | mailbox | instructions: test@example.com text other",
        "test@example.com | see instructions | unverified",
        "test@example.com | pending",
        "test@example.com | not-a-password",
        {"user": "test@example.com", "password": "Demo-Only!42", "otherInfo": "testmarker1234"},
        "test@example.com | placeholder | " + "x" * 200,
        "test@example.com | example | third-part | extra-field",
        {"user": "test@example.com", "password": "demo", "opaque": "unverified"},
    ):
        assert not app.state.service._safe_delivery({"accounts": [entry]}, sku_key="gpt_pro_200")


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
        assert "24 小时内人工现配" in body["fulfillment"]["eta_text"]

        order_code = app.state.ledger.get_code(code)["upstream_order_code"]
        canboso.orders[order_code]["status"] = "processing"
        mid = client.post(f"/api/v1/admin/codes/{code}/poll", headers=ADMIN)
        assert mid.status_code == 200
        assert mid.json()["status"] == "waiting_fulfillment"

        canboso.orders[order_code]["status"] = "completed"
        canboso.orders[order_code]["deliveredAt"] = now_iso()
        canboso.orders[order_code]["delivery"] = {
            "accounts": [{"user": "pro-buyer@example.com", "password": "ProSecret!99", "otherInfo": "TESTONLYEXAMPLEA"}]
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
            "2FA 密钥": "TESTONLYEXAMPLEA",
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
        assert creds["2FA 密钥"] == "TOTPKEY9"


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
        "2FA 密钥": "SECRET2FA",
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
    assert "点链接查店铺邮箱并填管理员 Gmail 提货：" in excl_msg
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


def test_expanded_direct_skus_and_exclusive_30d_lifecycle(components):
    app, _settings, canboso, _, _ = components
    canboso.balance = 500.0
    with TestClient(app) as client:
        overview = client.get("/api/v1/admin/overview", headers=ADMIN)
        assert overview.status_code == 200
        by_key = {item["sku_key"]: item for item in overview.json()["skus"]}
        assert len(by_key) == 54
        assert "ultra_exclusive_admin_2m" not in by_key

        expected_expanded = {
            "gmail_old_ytb_trial": ("GMLO", "6b2df239ca9f7ae66cfc0eda", 2.30),
            "capcut_pro_30d": ("CC30", "6b202306c3fc8a99a25ed103", 1.80),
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

        # 2) Exclusive admin lifecycle (new upfront-invite slot flow -> poll -> completed -> 30d retention)
        u20e_code = _issue(client, "ultra_exclusive_admin")
        r_u20e = client.post(
            f"/api/v1/public/codes/{u20e_code}/redeem",
            json={
                "buyer_email": "owner30d@gmail.com",
                "buyer_email_confirm": "owner30d@gmail.com",
                "preflight_confirmed": True,
            },
        )
        assert r_u20e.status_code == 200, r_u20e.text
        body_u20e = r_u20e.json()
        assert body_u20e["status"] == "waiting_fulfillment"
        assert body_u20e["exclusive_invite_email"] == "store-ultra@example.com"
        assert body_u20e["delivery"] is None
        assert body_u20e["warranty"] is None

        u20e_order_code = app.state.ledger.get_code(u20e_code)["upstream_order_code"]
        assert u20e_order_code
        canboso.orders[u20e_order_code]["status"] = "completed"
        canboso.orders[u20e_order_code]["deliveredAt"] = "2026-12-06T12:00:00+08:00"
        poll_resp = client.post(f"/api/v1/admin/codes/{u20e_code}/poll", headers=ADMIN)
        assert poll_resp.status_code == 200, poll_resp.text
        assert poll_resp.json()["status"] == "completed"
        assert poll_resp.json()["delivery"] is None
        assert poll_resp.json()["warranty"] is None

        ov_after_complete = client.get("/api/v1/admin/overview", headers=ADMIN).json()
        assert ov_after_complete["counts"]["pending_warranty_ack"] == 0

        pub_u20e = client.get(f"/api/v1/public/codes/{u20e_code}")
        assert pub_u20e.status_code == 200
        assert pub_u20e.json()["status"] == "completed"
        assert pub_u20e.json()["delivery"] is None
        assert pub_u20e.json()["warranty"] is None

        # Backdate completed_at to confirm 30-day cycle & expired copy
        with closing(app.state.ledger.connect()) as conn:
            conn.execute(
                "UPDATE codes SET completed_at = '2026-09-01T00:00:00+00:00' WHERE code = ?",
                (u20e_code,),
            )
            conn.commit()
        ret = client.get("/api/v1/admin/retention/candidates", headers=ADMIN)
        assert ret.status_code == 200, ret.text
        renewals = {item["code"]: item for item in ret.json()["exclusive_renewals"]}
        assert u20e_code in renewals
        assert renewals[u20e_code]["expires_at"].startswith("2026-10-01")
        assert "30 天使用周期已到期" in renewals[u20e_code]["copy_text"]

        # 3) Agiso delivery guides cover exclusive admin & CapCut
        assert "CapCut Pro" in DIRECT_ACCOUNT_DELIVERY_GUIDE
        msg_exclusive = format_delivery_message(
            SKUS["ultra_exclusive_admin"]["title"],
            "account",
            u20e_code,
            f"https://xiaomaoai.me/r/{u20e_code}",
            sku_key="ultra_exclusive_admin",
        )
        assert "质保 30 天" in msg_exclusive
        assert EXCLUSIVE_DELIVERY_GUIDE in msg_exclusive

        mixed = format_trade_delivery_message(
            [
                {"sku_key": "ultra_exclusive_admin", "code": "U20E-1111-2222"},
                {"sku_key": "capcut_pro_30d", "code": "CC30-5555-6666"},
            ],
            SKUS,
            "https://xiaomaoai.me",
        )
        assert "【独享整组·开通与质保须知】" in mixed
        assert "【CapCut Pro 成品号·自助提货与使用须知】" in mixed
        assert CAPCUT_DIRECT_DELIVERY_GUIDE in mixed


def test_all_31_skus_registry_prefixes_regex_public_row_and_unknown_sku_error(components):
    app, _, _, _, _ = components
    svc = app.state.service
    assert len(SKUS) == 54
    assert "ultra_exclusive_admin_2m" not in SKUS

    prefixes = [meta["code_prefix"] for meta in SKUS.values()]
    assert len(set(prefixes)) == 54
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

    pplx_single = svc._safe_delivery({"accounts": ["PPLX-CDK-ABC"]}, sku_key="perplexity_pro_1m")
    assert pplx_single["account_text"] == "PPLX-CDK-ABC"
    assert pplx_single["credentials"] == [{"label": "CDK 激活码", "value": "PPLX-CDK-ABC"}]

    pplx_pipe = svc._safe_delivery(
        {"accounts": ["https://aizugo.com|PPLX-CDK-XYZ"]}, sku_key="perplexity_pro_1m"
    )
    assert pplx_pipe["account_text"] == "PPLX-CDK-XYZ"
    assert pplx_pipe["credentials"] == [
        {"label": "兑换链接", "value": "https://aizugo.com"},
        {"label": "CDK 激活码", "value": "PPLX-CDK-XYZ"},
    ]

    pplx_kv = svc._safe_delivery({"accounts": ["code: PPLX-KV-1|https://aizugo.com"]}, sku_key="perplexity_pro_1m")
    assert {c["label"]: c["value"] for c in pplx_kv["credentials"]} == {
        "CDK 激活码": "PPLX-KV-1",
        "兑换链接": "https://aizugo.com",
    }

    pplx_dict = svc._safe_delivery({"redeemCode": "PPLX-DICT-1"}, sku_key="perplexity_pro_1m")
    assert pplx_dict["credentials"] == [{"label": "CDK 激活码", "value": "PPLX-DICT-1"}]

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
            ("perplexity_pro_1m", "voucher", "CDK 激活码", "PPLX-CDK-DRYRUN-01"),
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
        ("perplexity_pro_1m", "PPLX-1111-2222", __import__("backend.agiso", fromlist=["PERPLEXITY_CDK_DELIVERY_GUIDE"]).PERPLEXITY_CDK_DELIVERY_GUIDE, ("aizugo.com", "欧洲地区 VPN", "仅保修套餐激活"), ("Vibi.Pro", "Vibi.Pro 激活码", *google_family_terms)),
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


def test_chatgpt_codex_overhaul_skus_prefixes_agiso_and_copy_guard(components):
    app, _, canboso, _, _ = components
    canboso.balance = 500.0

    new_six_expected = {
        "gpt_business_slot_renewable": ("GPTR", "slot", "generic_slot", "slot_invite", "6b1d8b03160111bfb6917e0c", 17.05, 20.00, "gpt_business_slot_renewable"),
        "codex_api_10m": ("CX10", "account", "direct_account", "api_relay", "6b1704f03c147a05e8e93f7c", 1.71, 2.20, "codex_api"),
        "codex_api_50m": ("CX50", "account", "direct_account", "api_relay", "6b17054e3c147a05e8e95a20", 3.22, 4.00, "codex_api"),
        "codex_api_100m": ("CX1H", "account", "direct_account", "api_relay", "6b1705763c147a05e8e96639", 5.12, 6.20, "codex_api"),
        "codex_api_200m": ("CX2H", "account", "direct_account", "api_relay", "6b1705f63c147a05e8e98764", 9.66, 11.50, "codex_api"),
        "codex_api_500m": ("CX5H", "account", "direct_account", "api_relay", "6b17066e3c147a05e8e99f05", 16.25, 19.00, "codex_api"),
    }

    with TestClient(app) as client:
        overview = client.get("/api/v1/admin/overview", headers=ADMIN)
        assert overview.status_code == 200
        by_key = {item["sku_key"]: item for item in overview.json()["skus"]}
        assert len(by_key) == 54

        assert by_key["gpt_plus_ggpay"]["max_cost_usd"] == 6.50
        assert by_key["gpt_plus_ggpay"]["goods_no"] == "G81569337"
        assert by_key["gpt_plus_apple"]["max_cost_usd"] == 9.50
        assert by_key["gpt_plus_apple"]["goods_no"] == "G92514493"
        assert by_key["gpt_pro_100"]["max_cost_usd"] == 74.00
        assert by_key["gpt_pro_100"]["goods_no"] == "G43648209"
        assert "10x升级版" in by_key["gpt_pro_100"]["title"]
        assert by_key["gpt_pro_200"]["max_cost_usd"] == 98.00
        assert by_key["gpt_pro_200"]["canboso_product_id"] == "6af5b74797bebbcda854bbac"
        assert by_key["gpt_pro_200"]["goods_no"] == "G31635133"
        assert "20x进阶旗舰" in by_key["gpt_pro_200"]["title"]
        assert "24h套餐首登保" in by_key["gpt_pro_200"]["title"]
        assert by_key["gpt_pro_500"]["max_cost_usd"] == 158.00
        assert by_key["gpt_pro_500"]["canboso_product_id"] == "6af5b78c97bebbcda854db3f"
        assert by_key["gpt_pro_500"]["goods_no"] == "G51169465"
        assert "50x满血顶配" in by_key["gpt_pro_500"]["title"]
        assert "24h套餐首登保" in by_key["gpt_pro_500"]["title"]
        assert by_key["gpt_business_slot_1m"]["max_cost_usd"] == 13.50
        assert by_key["gpt_business_slot_1m"]["goods_no"] == "G53821208"

        for sku_key, (prefix, ptype, flow, dformat, prod_id, ref_usd, max_usd, guide_key) in new_six_expected.items():
            meta = SKUS[sku_key]
            assert meta["code_prefix"] == prefix
            assert meta["product_type"] == ptype
            assert meta["fulfillment_flow"] == flow
            assert meta["delivery_format"] == dformat
            assert meta["product_id"] == prod_id
            assert meta["reference_price_usd"] == ref_usd
            assert meta["max_cost_usd"] == max_usd
            assert meta["agiso_guide_key"] == guide_key
            assert by_key[sku_key]["max_cost_usd"] == max_usd
            assert by_key[sku_key]["canboso_product_id"] == prod_id
            code = _issue(client, sku_key)
            assert code.startswith(f"{prefix}-")
            assert PLAN2_CODE_RE.fullmatch(code) is not None

        for sku_key, tier in (
            ("codex_api_10m", "10M"),
            ("codex_api_50m", "50M"),
            ("codex_api_100m", "100M"),
            ("codex_api_200m", "200M"),
            ("codex_api_500m", "500M"),
        ):
            code = _issue(client, sku_key)
            resp = client.post(f"/api/v1/public/codes/{code}/redeem", json={"preflight_confirmed": True})
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["status"] == "completed"
            assert body["delivery_format"] == "api_relay"
            creds = {item["label"]: item["value"] for item in body["delivery"]["credentials"]}
            assert creds["接口/兑换地址"] == "https://redeem.teamsoclo.site/"
            assert creds["API Key / 兑换码"] == f"CDK-CODEX-{tier}-DRYRUN"

    assert resolve_agiso_guide_key(agiso_guide_key="gpt_direct") == "gpt_plus_direct"
    assert GPT_DIRECT_DELIVERY_GUIDE == GPT_PLUS_DIRECT_DELIVERY_GUIDE
    assert resolve_agiso_guide_key("gpt_plus_apple") == "gpt_plus_direct"
    assert resolve_agiso_guide_key("gpt_plus_ggpay") == "gpt_plus_direct"
    assert resolve_agiso_guide_key("gpt_pro_100") == "gpt_pro_direct"
    assert resolve_agiso_guide_key("gpt_pro_100_x5") == "gpt_pro_100_x5_direct"
    assert resolve_agiso_guide_key("gpt_pro_200") == "gpt_pro_200_direct"
    assert resolve_agiso_guide_key("gpt_pro_500") == "gpt_pro_500_direct"
    assert resolve_agiso_guide_key("gpt_business_slot_1m") == "gpt_business_slot"
    assert resolve_agiso_guide_key("gpt_business_slot_renewable") == "gpt_business_slot_renewable"
    assert resolve_agiso_guide_key("codex_api_10m") == "codex_api"

    guide_checks = [
        ("gpt_plus_ggpay", "GPTG-1111-2222", GPT_PLUS_DIRECT_DELIVERY_GUIDE, ("Continue with password", "2FA", "Cancel Subscription", "30天全保")),
        ("gpt_pro_100", "GPTP-1111-2222", GPT_PRO_DIRECT_DELIVERY_GUIDE, ("10x", "24 小时内人工现配", "7 天双保", "Ultrafast")),
        ("gpt_pro_100_x5", "GPX5-1111-2222", AGISO_GUIDE_TEMPLATES["gpt_pro_100_x5_direct"]["guide"], ("Pro 100", "24 小时内人工现配", "仅保套餐掉订阅", "不保账号封禁")),
        ("gpt_pro_200", "GP2H-1111-2222", GPT_PRO_200_DIRECT_DELIVERY_GUIDE, ("20x", "24 小时内人工现配", "1 天质保", "仅保掉订阅", "不保账户封禁", "Ultrafast")),
        ("gpt_pro_500", "GP5H-1111-2222", GPT_PRO_500_DIRECT_DELIVERY_GUIDE, ("50x", "24 小时内人工现配", "1 天质保", "仅保掉订阅", "不保账户封禁", "Ultrafast")),
        ("gpt_business_slot_1m", "GPTB-1111-2222", GPT_BUSINESS_SLOT_DELIVERY_GUIDE, ("合并个人空间", "API Credits", "30 天全保")),
        ("gpt_business_slot_renewable", "GPTR-1111-2222", GPT_BUSINESS_SLOT_RENEWABLE_DELIVERY_GUIDE, ("按月续费", "合并个人空间", "30 天全保")),
        ("codex_api_100m", "CX1H-1111-2222", CODEX_API_DELIVERY_GUIDE, ("redeem.teamsoclo.site", "gpt.teamsoclo.site/v1", "gpt.teamsoclo.site/check", "docs.teamsoclo.site")),
    ]
    for sku_key, code, expected_guide, must_include in guide_checks:
        sku = SKUS[sku_key]
        msg = format_delivery_message(sku["title"], sku["product_type"], code, f"https://xiaomaoai.me/r/{code}", sku_key=sku_key)
        assert expected_guide in msg
        for token in must_include:
            assert token in msg, f"{sku_key} missing {token}"

    mixed = format_trade_delivery_message(
        [
            {"sku_key": "gpt_pro_100", "code": "GPTP-1111-2222"},
            {"sku_key": "gpt_business_slot_renewable", "code": "GPTR-3333-4444"},
            {"sku_key": "codex_api_500m", "code": "CX5H-5555-6666"},
        ],
        SKUS,
        "https://xiaomaoai.me",
    )
    assert "【ChatGPT Pro 100（10x升级版）·交付与使用须知】" in mixed
    assert "【ChatGPT Business 旗舰可续费席位·提货与使用须知】" in mixed
    assert "【Codex API (VIP2)·兑换与使用须知】" in mixed

    global_banned = ("iOS直充", "GGPay直充", "5x", "24 小时内发现填错邮箱", "防呆", "防扯皮", "违者不保", "后果自负", "Canboso")
    for sku_key, meta in SKUS.items():
        combined = f"{meta['title']} {meta.get('eta_text', '')}"
        for bad in global_banned:
            assert bad not in combined, f"SKU {sku_key} leaked {bad}"
    for guide_key, tpl in AGISO_GUIDE_TEMPLATES.items():
        combined = f"{tpl['link_label']} {tpl['section_title']} {tpl['guide']}"
        for bad in global_banned:
            assert bad not in combined, f"agiso guide {guide_key} leaked {bad}"

    gpt_codex_banned = ("VPN", "翻墙", "梯子", "节点", "海外网络", "接码", "银行卡", "永久", "不过期", "严禁", "上游", "越南")
    for guide_key in ("gpt_plus_direct", "gpt_pro_direct", "gpt_pro_100_x5_direct", "gpt_pro_200_direct", "gpt_pro_500_direct", "gpt_business_slot", "gpt_business_slot_renewable", "codex_api"):
        tpl = AGISO_GUIDE_TEMPLATES[guide_key]
        combined = f"{tpl['link_label']} {tpl['section_title']} {tpl['guide']}"
        for bad in gpt_codex_banned:
            assert bad not in combined, f"GPT/Codex guide {guide_key} leaked {bad}"


def test_generic_slot_instant_completed_vs_processing_and_email_confirm(components):
    app, _, canboso, _, _ = components
    canboso.balance = 500.0

    with TestClient(app) as client:
        # 1) Mismatched confirmation email is rejected before purchasing
        code_mismatch = _issue(client, "gpt_business_slot_1m")
        mismatch_resp = client.post(
            f"/api/v1/public/codes/{code_mismatch}/redeem",
            json={
                "buyer_email": "buyer@example.com",
                "buyer_email_confirm": "typo@example.com",
                "preflight_confirmed": True,
            },
        )
        assert mismatch_resp.status_code == 422
        assert mismatch_resp.json()["error_code"] == "EMAIL_MISMATCH"

        # 2) Default processing/paid response stays waiting_fulfillment
        code_wait = _issue(client, "gpt_business_slot_renewable")
        wait_resp = client.post(
            f"/api/v1/public/codes/{code_wait}/redeem",
            json={
                "buyer_email": "renew@example.com",
                "buyer_email_confirm": "RENEW@example.com",
                "preflight_confirmed": True,
            },
        )
        assert wait_resp.status_code == 200, wait_resp.text
        wait_body = wait_resp.json()
        assert wait_body["status"] == "waiting_fulfillment"
        assert wait_body["fulfillment"]["completed_at"] is None
        with closing(app.state.ledger.connect()) as conn:
            wait_reasons = [
                r["reason"]
                for r in conn.execute("SELECT reason FROM audit_events WHERE code=? ORDER BY rowid", (code_wait,)).fetchall()
            ]
        assert "shared_order_accepted" in wait_reasons

        # 3) Upstream instant completed (with receipt) completes immediately and keeps non-2FA label
        original_purchase = canboso.purchase

        def instant_completed_purchase(key, payload):
            resp = original_purchase(key, payload)
            if payload["product_id"] == "6b170a063c147a05e8ea8096":
                resp["order"]["status"] = "completed"
                resp["order"]["deliveredAt"] = now_iso()
                resp["delivery"] = {"otherInfo": "Workspace invite dispatched"}
                canboso.orders[resp["order"]["orderCode"]]["status"] = "completed"
            elif payload["product_id"] == "6b1d8b03160111bfb6917e0c":
                resp["order"]["status"] = "paid"
                resp["order"]["fulfillmentStatus"] = "delivered"
                canboso.orders[resp["order"]["orderCode"]]["status"] = "delivered"
            return resp

        canboso.purchase = instant_completed_purchase

        code_instant = _issue(client, "gpt_business_slot_1m")
        instant_resp = client.post(
            f"/api/v1/public/codes/{code_instant}/redeem",
            json={
                "buyer_email": "auto@example.com",
                "buyer_email_confirm": "auto@example.com",
                "preflight_confirmed": True,
            },
        )
        assert instant_resp.status_code == 200, instant_resp.text
        instant_body = instant_resp.json()
        assert instant_body["status"] == "completed"
        assert instant_body["fulfillment"]["completed_at"] is not None
        assert instant_body["delivery"] is None
        stored_delivery = json.loads(app.state.ledger.get_code(code_instant)["delivery_json"])
        stored_creds = {item["label"]: item["value"] for item in stored_delivery["credentials"]}
        assert stored_creds == {"附加信息": "Workspace invite dispatched"}
        with closing(app.state.ledger.connect()) as conn:
            instant_reasons = [
                r["reason"]
                for r in conn.execute("SELECT reason FROM audit_events WHERE code=? ORDER BY rowid", (code_instant,)).fetchall()
            ]
        assert "shared_fulfillment_completed" in instant_reasons

        # 4) Upstream instant fulfillmentStatus=delivered (no delivery payload) also completes immediately
        code_delivered = _issue(client, "gpt_business_slot_renewable")
        delivered_resp = client.post(
            f"/api/v1/public/codes/{code_delivered}/redeem",
            json={
                "buyer_email": "auto-renew@example.com",
                "buyer_email_confirm": "auto-renew@example.com",
                "preflight_confirmed": True,
            },
        )
        assert delivered_resp.status_code == 200, delivered_resp.text
        delivered_body = delivered_resp.json()
        assert delivered_body["status"] == "completed"
        assert delivered_body["fulfillment"]["completed_at"] is not None
        assert delivered_body["delivery"] is None

        # 5) Async slot order transitioning via fulfillmentStatus=delivered during poll() preserves delivery_json
        async_order_code = app.state.ledger.get_code(code_wait)["upstream_order_code"]
        canboso.orders[async_order_code].update({
            "status": "processing",
            "fulfillmentStatus": "delivered",
            "delivery": {"otherInfo": "Async invite dispatched"},
        })
        polled_resp = client.post(f"/api/v1/admin/codes/{code_wait}/poll", headers=ADMIN)
        assert polled_resp.status_code == 200, polled_resp.text
        polled_row = polled_resp.json()
        assert polled_row["status"] == "completed"
        assert polled_row["completed_at"] is not None
        polled_stored = json.loads(app.state.ledger.get_code(code_wait)["delivery_json"])
        assert {item["label"]: item["value"] for item in polled_stored["credentials"]} == {"附加信息": "Async invite dispatched"}


def test_direct_account_tg_bot_auto_fetch_poll_public_refresh_cooldown_and_fallback(tmp_path: Path):
    settings = Settings(
        db_path=str(tmp_path / "redeem.sqlite3"),
        storage_dir=str(tmp_path / "private"),
        admin_token="test-admin",
        public_base_url="http://testserver",
        execution_mode="dry_run",
        merchant_email="merchant@example.com",
        tg_warranty_enabled=False,
        tg_admin_target="",
        tg_bot_delivery_enabled=True,
        tg_bot_target="7766554433",
    )
    canboso = DryRunCanboso(initial_balance=1000)
    channel = Fake16688()
    mailer = Mailer(settings)
    tg_fwd = DryRunTelegramForwarder(
        enabled=False,
        target="",
        bot_delivery_enabled=True,
        bot_target="7766554433",
    )
    fetch_calls: list[str] = []
    orig_fetch = tg_fwd.fetch_order_delivery

    def tracked_fetch(order_code: str, target: str | None = None):
        fetch_calls.append(order_code)
        return orig_fetch(order_code, target=target)

    tg_fwd.fetch_order_delivery = tracked_fetch
    app = create_app(settings, canboso=canboso, channel=channel, mailer=mailer, tg_forwarder=tg_fwd)

    with TestClient(app) as client:
        overview = client.get("/api/v1/admin/overview", headers=ADMIN)
        assert overview.status_code == 200
        ov = overview.json()
        assert ov["telegram_warranty"] == {"enabled": False, "ready": False, "target_configured": False}
        assert ov["telegram_bot_delivery"] == {"enabled": True, "ready": True, "target_configured": True}

        # 1) Background poll auto-recovers empty Canboso delivery via TG bot
        code1 = _issue(client, "gpt_pro_100", channel="16688")
        r1 = client.post(f"/api/v1/public/codes/{code1}/redeem", json={"preflight_confirmed": True})
        assert r1.status_code == 200 and r1.json()["status"] == "waiting_fulfillment"
        order1 = app.state.ledger.get_code(code1)["upstream_order_code"]
        canboso.orders[order1]["status"] = "completed"
        canboso.orders[order1]["deliveredAt"] = now_iso()
        canboso.orders[order1]["delivery"] = {}
        tg_fwd.bot_deliveries[order1] = "copy\npro.tg1@example.com | TgPass!11 | TESTONLYEXAMPLEB"

        polled1 = app.state.service.poll(code1)
        assert polled1["status"] == "completed"
        creds1 = {item["label"]: item["value"] for item in polled1["delivery"]["credentials"]}
        assert creds1 == {
            "账号邮箱": "pro.tg1@example.com",
            "登录密码": "TgPass!11",
            "2FA 密钥": "TESTONLYEXAMPLEB",
        }
        assert fetch_calls == [order1]
        with closing(app.state.ledger.connect()) as conn:
            reasons1 = [
                row["reason"]
                for row in conn.execute("SELECT reason FROM audit_events WHERE code=? ORDER BY rowid", (code1,)).fetchall()
            ]
        assert "direct_account_delivered_via_tg" in reasons1

        # 2) Public refresh skips TG fallback and keeps waiting_fulfillment without alerting
        code2 = _issue(client, "gpt_pro_100", channel="16688")
        r2 = client.post(f"/api/v1/public/codes/{code2}/redeem", json={"preflight_confirmed": True})
        assert r2.status_code == 200 and r2.json()["status"] == "waiting_fulfillment"
        order2 = app.state.ledger.get_code(code2)["upstream_order_code"]
        canboso.orders[order2]["status"] = "completed"
        canboso.orders[order2]["deliveredAt"] = now_iso()
        canboso.orders[order2]["delivery"] = {}

        fetch_calls.clear()
        sent_before = len(mailer.sent)
        tg_fwd.bot_deliveries[order2] = "卖家正在处理您的订单，将为您交付 1 个账号。\n请查看购买记录。"
        pub_refresh = client.post(f"/api/v1/public/codes/{code2}/refresh")
        assert pub_refresh.status_code == 200
        assert pub_refresh.json()["status"] == "waiting_fulfillment"
        assert fetch_calls == []
        assert len(mailer.sent) == sent_before

        # 3) Background poll miss retries within 3-attempt grace window before falling back + alerting
        miss1 = app.state.service.poll(code2)
        assert miss1["status"] == "waiting_fulfillment"
        assert fetch_calls == [order2]
        row2_after_1 = app.state.ledger.get_code(code2)
        assert row2_after_1["delivery_json"] is None
        del tg_fwd.bot_deliveries[order2]
        assert row2_after_1["last_error_code"] == "TG_BOT_DELIVERY_PENDING"
        assert "第 1/3 次" in (row2_after_1["last_error_message"] or "")
        assert len(mailer.sent) == sent_before

        # Active cooldown right after attempt 1 skips TG without consuming attempt budget
        cd_mid = app.state.service.poll(code2)
        assert cd_mid["status"] == "waiting_fulfillment"
        assert fetch_calls == [order2]
        assert len(mailer.sent) == sent_before

        # Attempt 2 (after cooldown) still waits within grace window
        app.state.service._tg_bot_delivery_last_attempt[order2] = time.monotonic() - 200.0
        miss2 = app.state.service.poll(code2)
        assert miss2["status"] == "waiting_fulfillment"
        assert fetch_calls == [order2, order2]
        row2_after_2 = app.state.ledger.get_code(code2)
        assert row2_after_2["last_error_code"] == "TG_BOT_DELIVERY_PENDING"
        assert "第 2/3 次" in (row2_after_2["last_error_message"] or "")
        assert len(mailer.sent) == sent_before

        # Attempt 3 exhausts grace window -> needs_manual_review + single alert
        app.state.service._tg_bot_delivery_last_attempt[order2] = time.monotonic() - 200.0
        miss_res = app.state.service.poll(code2)
        assert miss_res["status"] == "needs_manual_review"
        assert fetch_calls == [order2, order2, order2]
        row2 = app.state.ledger.get_code(code2)
        assert row2["last_error_code"] == "UPSTREAM_EMPTY_DELIVERY"
        assert "已尝试从 TG 机器人自动取号但未找到匹配交付消息" in (row2["last_error_message"] or "")
        assert len(mailer.sent) == sent_before + 1

        # 4) Admin poll bypasses 180s cooldown and recovers needs_manual_review via TG
        tg_fwd.bot_deliveries[order2] = "pro.tg2@example.com | TgPass!22 | TESTONLYEXAMPLEC"
        admin_poll = client.post(f"/api/v1/admin/codes/{code2}/poll", headers=ADMIN)
        assert admin_poll.status_code == 200
        admin_body = admin_poll.json()
        assert admin_body["status"] == "completed"
        creds2 = {item["label"]: item["value"] for item in admin_body["delivery"]["credentials"]}
        assert creds2 == {
            "账号邮箱": "pro.tg2@example.com",
            "登录密码": "TgPass!22",
            "2FA 密钥": "TESTONLYEXAMPLEC",
        }
        assert fetch_calls == [order2, order2, order2, order2]
        with closing(app.state.ledger.connect()) as conn:
            reasons2 = [
                row["reason"]
                for row in conn.execute("SELECT reason FROM audit_events WHERE code=? ORDER BY rowid", (code2,)).fetchall()
            ]
        assert "admin_poll_completed_via_tg" in reasons2

        # 5) Active cooldown during background poll keeps waiting_fulfillment without hitting TG again
        code3 = _issue(client, "gpt_pro_100", channel="16688")
        r3 = client.post(f"/api/v1/public/codes/{code3}/redeem", json={"preflight_confirmed": True})
        assert r3.status_code == 200 and r3.json()["status"] == "waiting_fulfillment"
        order3 = app.state.ledger.get_code(code3)["upstream_order_code"]
        canboso.orders[order3]["status"] = "completed"
        canboso.orders[order3]["deliveredAt"] = now_iso()
        canboso.orders[order3]["delivery"] = {}
        app.state.service._tg_bot_delivery_last_attempt[order3] = time.monotonic()

        fetch_calls.clear()
        cooldown_res = app.state.service.poll(code3)
        assert cooldown_res["status"] == "waiting_fulfillment"
        assert fetch_calls == []

        # 6) Admin poll on waiting_fulfillment writes admin_poll_completed_via_tg on hit,
        #    and transitions without sending an email alert on miss
        tg_fwd.bot_deliveries[order3] = "pro.tg3@example.com | TgPass!33 | TESTONLYEXAMPLED"
        admin_wait_hit = client.post(f"/api/v1/admin/codes/{code3}/poll", headers=ADMIN)
        assert admin_wait_hit.status_code == 200
        assert admin_wait_hit.json()["status"] == "completed"
        with closing(app.state.ledger.connect()) as conn:
            reasons3 = [
                row["reason"]
                for row in conn.execute("SELECT reason FROM audit_events WHERE code=? ORDER BY rowid", (code3,)).fetchall()
            ]
        assert "admin_poll_completed_via_tg" in reasons3

        code4 = _issue(client, "gpt_pro_100", channel="16688")
        r4 = client.post(f"/api/v1/public/codes/{code4}/redeem", json={"preflight_confirmed": True})
        assert r4.status_code == 200 and r4.json()["status"] == "waiting_fulfillment"
        order4 = app.state.ledger.get_code(code4)["upstream_order_code"]
        canboso.orders[order4]["status"] = "completed"
        canboso.orders[order4]["deliveredAt"] = now_iso()
        canboso.orders[order4]["delivery"] = {}
        sent_before_admin_miss = len(mailer.sent)
        admin_wait_miss = client.post(f"/api/v1/admin/codes/{code4}/poll", headers=ADMIN)
        assert admin_wait_miss.status_code == 200
        assert admin_wait_miss.json()["status"] == "needs_manual_review"
        assert len(mailer.sent) == sent_before_admin_miss
        with closing(app.state.ledger.connect()) as conn:
            reasons4 = [
                row["reason"]
                for row in conn.execute("SELECT reason FROM audit_events WHERE code=? ORDER BY rowid", (code4,)).fetchall()
            ]
        assert "admin_poll_empty_delivery" in reasons4

        # 7) Synchronous empty Canboso completion in _purchase() waits for TG instead of immediate manual review
        orig_purchase = canboso.purchase

        def sync_empty_purchase(*args, **kwargs):
            res = orig_purchase(*args, **kwargs)
            order_id = res["order"]["orderCode"]
            res["order"]["status"] = "processing"
            res["order"]["deliveredAt"] = now_iso()
            res["order"]["delivery"] = {}
            canboso.orders[order_id]["status"] = "completed"
            canboso.orders[order_id]["deliveredAt"] = res["order"]["deliveredAt"]
            canboso.orders[order_id]["delivery"] = {}
            return res

        canboso.purchase = sync_empty_purchase
        try:
            sent_before_sync = len(mailer.sent)
            code5 = _issue(client, "gpt_pro_100", channel="16688")
            r5 = client.post(f"/api/v1/public/codes/{code5}/redeem", json={"preflight_confirmed": True})
            assert r5.status_code == 200
            assert r5.json()["status"] == "waiting_fulfillment"
            assert r5.json()["fulfillment"]["progress_label"] == "上游已发货，正在同步"
            assert len(mailer.sent) == sent_before_sync
            order5 = app.state.ledger.get_code(code5)["upstream_order_code"]
            row5 = app.state.ledger.get_code(code5)
            assert row5["last_error_code"] == "TG_BOT_DELIVERY_PENDING"
            with closing(app.state.ledger.connect()) as conn:
                reasons5 = [
                    row["reason"]
                    for row in conn.execute("SELECT reason FROM audit_events WHERE code=? ORDER BY rowid", (code5,)).fetchall()
                ]
            assert "direct_account_waiting_tg_delivery" in reasons5

            tg_fwd.bot_deliveries[order5] = "pro.tg5@example.com | TgPass!55 | TESTONLYEXAMPLEE"
            polled5 = app.state.service.poll(code5)
            assert polled5["status"] == "completed"
        finally:
            canboso.purchase = orig_purchase


def test_admin_manual_delivery_success_redaction_and_error_guards(components):
    app, _, canboso, _, _ = components
    with TestClient(app) as client:
        # 404 unknown code
        not_found = client.post(
            "/api/v1/admin/codes/GPTP-XXXX-YYYY/manual-delivery",
            headers=ADMIN,
            json={"delivery_text": "u@example.com | Pass!1 | KEY1"},
        )
        assert not_found.status_code == 404
        assert not_found.json()["error_code"] == "CODE_NOT_FOUND"

        # 409 non-direct SKU (shared slot & exclusive admin)
        slot_code = _issue(client, "ultra_shared_slot")
        slot_resp = client.post(
            f"/api/v1/admin/codes/{slot_code}/manual-delivery",
            headers=ADMIN,
            json={"delivery_text": "u@example.com | Pass!1 | KEY1"},
        )
        assert slot_resp.status_code == 409
        assert slot_resp.json()["error_code"] == "MANUAL_DELIVERY_NOT_APPLICABLE"

        excl_code = _issue(client, "ultra_exclusive_admin")
        excl_resp = client.post(
            f"/api/v1/admin/codes/{excl_code}/manual-delivery",
            headers=ADMIN,
            json={"delivery_text": "u@example.com | Pass!1 | KEY1"},
        )
        assert excl_resp.status_code == 409
        assert excl_resp.json()["error_code"] == "MANUAL_DELIVERY_NOT_APPLICABLE"

        # 409 direct account without upstream order yet
        unused_code = _issue(client, "gpt_pro_100")
        unused_detail = client.get(f"/api/v1/admin/codes/{unused_code}", headers=ADMIN).json()
        assert unused_detail["can_manual_deliver"] is False
        no_order = client.post(
            f"/api/v1/admin/codes/{unused_code}/manual-delivery",
            headers=ADMIN,
            json={"delivery_text": "u@example.com | Pass!1 | KEY1"},
        )
        assert no_order.status_code == 409
        assert no_order.json()["error_code"] == "NO_UPSTREAM_ORDER"

        # Transition a gpt_pro_100 order to needs_manual_review via empty Canboso completion
        code = _issue(client, "gpt_pro_100", channel="16688")
        redeem = client.post(f"/api/v1/public/codes/{code}/redeem", json={"preflight_confirmed": True})
        assert redeem.status_code == 200 and redeem.json()["status"] == "waiting_fulfillment"
        order_code = app.state.ledger.get_code(code)["upstream_order_code"]
        canboso.orders[order_code]["status"] = "completed"
        canboso.orders[order_code]["deliveredAt"] = now_iso()
        canboso.orders[order_code]["delivery"] = {}
        app.state.service.poll(code)
        detail_before = client.get(f"/api/v1/admin/codes/{code}", headers=ADMIN).json()
        assert detail_before["status"] == "needs_manual_review"
        assert detail_before["can_manual_deliver"] is True

        # 422 empty / copy-only credential text
        empty_resp = client.post(
            f"/api/v1/admin/codes/{code}/manual-delivery",
            headers=ADMIN,
            json={"delivery_text": "copy\n   "},
        )
        assert empty_resp.status_code == 422
        assert empty_resp.json()["error_code"] == "MANUAL_DELIVERY_EMPTY"

        # 200 success + note secret redaction
        ok_resp = client.post(
            f"/api/v1/admin/codes/{code}/manual-delivery",
            headers=ADMIN,
            json={
                "delivery_text": "copy\nmanual.pro@example.com | SecretPass!88 | TESTONLYEXAMPLEF",
                "note": "人工补录含密码 SecretPass!88",
            },
        )
        assert ok_resp.status_code == 200, ok_resp.text
        ok_body = ok_resp.json()
        assert ok_body["status"] == "completed"
        assert ok_body["can_manual_deliver"] is False
        assert ok_body["last_error_code"] is None
        creds = {item["label"]: item["value"] for item in ok_body["delivery"]["credentials"]}
        assert creds == {
            "账号邮箱": "manual.pro@example.com",
            "登录密码": "SecretPass!88",
            "2FA 密钥": "TESTONLYEXAMPLEF",
        }
        reasons = [ev["reason"] for ev in ok_body["audit_events"]]
        assert "admin_manual_delivery" in reasons
        assert all("SecretPass!88" not in r for r in reasons)

        pub = client.get(f"/api/v1/public/codes/{code}")
        assert pub.status_code == 200
        assert pub.json()["status"] == "completed"

        # Already completed -> 409 MANUAL_DELIVERY_NOT_ALLOWED
        again = client.post(
            f"/api/v1/admin/codes/{code}/manual-delivery",
            headers=ADMIN,
            json={"delivery_text": "other@example.com | Other!1 | KEY2"},
        )
        assert again.status_code == 409
        assert again.json()["error_code"] == "MANUAL_DELIVERY_NOT_ALLOWED"

        # Clean non-secret note works on waiting_fulfillment order
        wait_code = _issue(client, "gpt_pro_100", channel="16688")
        w_redeem = client.post(f"/api/v1/public/codes/{wait_code}/redeem", json={"preflight_confirmed": True})
        assert w_redeem.status_code == 200 and w_redeem.json()["status"] == "waiting_fulfillment"
        w_resp = client.post(
            f"/api/v1/admin/codes/{wait_code}/manual-delivery",
            headers=ADMIN,
            json={
                "delivery_text": "wait.pro@example.com | WaitPass!99 | TESTONLYEXAMPLEG",
                "note": "人工从TG补录",
            },
        )
        assert w_resp.status_code == 200, w_resp.text
        assert w_resp.json()["status"] == "completed"
        assert "admin_manual_delivery:人工从TG补录" in [ev["reason"] for ev in w_resp.json()["audit_events"]]

        # Cancelled upstream order -> 409 MANUAL_DELIVERY_NOT_ALLOWED
        cancelled_code = _issue(client, "gpt_pro_100", channel="16688")
        c_redeem = client.post(f"/api/v1/public/codes/{cancelled_code}/redeem", json={"preflight_confirmed": True})
        assert c_redeem.status_code == 200
        c_order = app.state.ledger.get_code(cancelled_code)["upstream_order_code"]
        canboso.orders[c_order]["status"] = "cancelled"
        app.state.service.poll(cancelled_code)
        c_detail = client.get(f"/api/v1/admin/codes/{cancelled_code}", headers=ADMIN).json()
        assert c_detail["can_manual_deliver"] is False
        c_resp = client.post(
            f"/api/v1/admin/codes/{cancelled_code}/manual-delivery",
            headers=ADMIN,
            json={"delivery_text": "cancel@example.com | Pass!1 | KEY1"},
        )
        assert c_resp.status_code == 409
        assert c_resp.json()["error_code"] == "MANUAL_DELIVERY_NOT_ALLOWED"

        # Note > 200 chars rejected at validation boundary, and pre-truncation redaction catches secrets near boundary
        boundary_code = _issue(client, "gpt_pro_100", channel="16688")
        b_redeem = client.post(f"/api/v1/public/codes/{boundary_code}/redeem", json={"preflight_confirmed": True})
        assert b_redeem.status_code == 200
        too_long = client.post(
            f"/api/v1/admin/codes/{boundary_code}/manual-delivery",
            headers=ADMIN,
            json={
                "delivery_text": "bound@example.com | BoundaryPass!99 | TESTONLYEXAMPLEH",
                "note": "x" * 201,
            },
        )
        assert too_long.status_code == 422

        # Direct service call with >200 char note whose secret crosses char 200 must redact before truncating
        detail_redacted, err_redacted = app.state.service.manual_deliver(
            boundary_code,
            "bound@example.com | BoundaryPass!99 | TESTONLYEXAMPLEH",
            note=("a" * 195) + "BoundaryPass!99",
        )
        assert err_redacted is None
        assert detail_redacted["status"] == "completed"
        b_reasons = [ev["reason"] for ev in detail_redacted["audit_events"]]
        assert "admin_manual_delivery" in b_reasons
        assert all("Boundary" not in r for r in b_reasons)

        # Atomic TOCTOU guard: if upstream_status becomes cancelled in DB before commit, manual_deliver must reject
        race_code = _issue(client, "gpt_pro_100", channel="16688")
        race_redeem = client.post(f"/api/v1/public/codes/{race_code}/redeem", json={"preflight_confirmed": True})
        assert race_redeem.status_code == 200
        orig_transaction = app.state.ledger.transaction
        injected = {"done": False}

        def racing_transaction(*args, **kwargs):
            if not injected["done"]:
                injected["done"] = True
                with closing(app.state.ledger.connect()) as conn:
                    conn.execute(
                        "UPDATE codes SET upstream_status='cancelled' WHERE code=?",
                        (race_code,),
                    )
                    conn.commit()
            return orig_transaction(*args, **kwargs)

        app.state.ledger.transaction = racing_transaction
        try:
            race_detail, race_err = app.state.service.manual_deliver(
                race_code,
                "race@example.com | RacePass!1 | TESTONLYEXAMPLEI",
                note="race check",
            )
        finally:
            app.state.ledger.transaction = orig_transaction
        assert race_err == "MANUAL_DELIVERY_NOT_ALLOWED"
        assert race_detail["status"] == "waiting_fulfillment"
        assert app.state.ledger.get_code(race_code)["delivery_json"] is None


@pytest.mark.parametrize(
    ("sku_key", "expected_prefix", "expected_default_price_fen", "expected_retail_fen"),
    [
        ("gpt_pro_200", "GP2H", 76800, 82800),
        ("gpt_pro_500", "GP5H", 136800, 148800),
    ],
)
def test_gpt_pro_200_and_500_async_waiting_tg_delivery_and_agent_catalog(
    components,
    sku_key,
    expected_prefix,
    expected_default_price_fen,
    expected_retail_fen,
):
    app, _, canboso, _, _ = components
    canboso.balance = 500.0

    class _StubTgBotForwarder:
        bot_delivery_ready = True

        def __init__(self):
            self.calls: list[str] = []

        def fetch_order_delivery(self, order_code: str):
            self.calls.append(order_code)
            return {
                "credential_text": f"{sku_key}@example.com | FlagshipPass!2026 | TESTONLYEXAMPLEJ",
                "order_message_id": 201,
                "delivery_message_id": 202,
            }

    stub_tg = _StubTgBotForwarder()
    app.state.service.tg_forwarder = stub_tg

    with TestClient(app) as client:
        catalog_resp = client.get("/api/v1/admin/agents/pricing", headers=ADMIN)
        assert catalog_resp.status_code == 200
        catalog_by_key = {row["sku_key"]: row for row in catalog_resp.json()["items"]}
        assert sku_key in catalog_by_key
        assert catalog_by_key[sku_key]["agent_enabled"] is True
        assert catalog_by_key[sku_key]["is_inverted"] is False
        assert catalog_by_key[sku_key]["default_price_fen"] == expected_default_price_fen
        assert catalog_by_key[sku_key]["suggested_retail_fen"] == expected_retail_fen
        from backend.agent_service import _delivery_summary

        assert "24 小时内人工现配交付" in _delivery_summary(SKUS[sku_key])

        bind_resp = client.patch(
            f"/api/v1/admin/settings/skus/{sku_key}",
            headers=ADMIN,
            json={
                "max_cost_usd": 98.0 if sku_key == "gpt_pro_200" else 158.0,
                "goods_no": "G99200001" if sku_key == "gpt_pro_200" else "G99500001",
            },
        )
        assert bind_resp.status_code == 200, bind_resp.text

        code = _issue(client, sku_key, channel="16688")
        assert code.startswith(f"{expected_prefix}-")
        assert PLAN2_CODE_RE.fullmatch(code) is not None

        redeem = client.post(f"/api/v1/public/codes/{code}/redeem", json={"preflight_confirmed": True})
        assert redeem.status_code == 200, redeem.text
        body = redeem.json()
        assert body["status"] == "waiting_fulfillment"
        assert body["delivery"] is None
        assert "24 小时内人工现配" in body["fulfillment"]["eta_text"]
        assert "仅保掉订阅" in body["fulfillment"]["eta_text"]

        order_code = app.state.ledger.get_code(code)["upstream_order_code"]
        canboso.orders[order_code]["status"] = "completed"
        canboso.orders[order_code]["deliveredAt"] = now_iso()
        canboso.orders[order_code]["delivery"] = {}

        polled = client.post(f"/api/v1/admin/codes/{code}/poll", headers=ADMIN)
        assert polled.status_code == 200, polled.text
        polled_body = polled.json()
        assert polled_body["status"] == "completed"
        assert stub_tg.calls == [order_code]
        creds = {item["label"]: item["value"] for item in polled_body["delivery"]["credentials"]}
        assert creds == {
            "账号邮箱": f"{sku_key}@example.com",
            "登录密码": "FlagshipPass!2026",
            "2FA 密钥": "TESTONLYEXAMPLEJ",
        }


def test_gpt_pro_ms_oauth_formats_validation_and_redacted_unparseable_log(components, caplog):
    app, *_ = components
    svc = app.state.service
    ms_tok = "M.C100_BAY.0.U.SyntheticOnlyToken1234567890!*-._" + "Ab12Cd34Ef56" * 8
    ms_tok_103 = "M.C100_BAY.0.U." + "Ab12Cd34Ef56" * 7 + "Xy9Z"
    client_uuid = "11111111-2222-3333-4444-555555555555"
    acct_email = "buyer.synth@example.com"
    recovery_email = "recovery.synth@example.com"
    acct_pass = "SynthPass!2026"
    totp_32 = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"

    full_expected = [
        ("账号邮箱", acct_email),
        ("登录密码", acct_pass),
        ("微软 OAuth 令牌", ms_tok),
        ("Client ID", client_uuid),
        ("辅助邮箱", recovery_email),
    ]
    four_expected = full_expected[:4]

    for sku_key in ("gpt_pro_100", "gpt_pro_200", "gpt_pro_500"):
        for raw_line, expected in (
            (f"Gpt | {acct_email} | {acct_pass} | {ms_tok} | {client_uuid} {recovery_email}", full_expected),
            (f"ChatGpt | {acct_email} | {acct_pass} | {ms_tok} | {client_uuid} {recovery_email}", full_expected),
            (
                f"Full | Hotmail | account | provided | – synth bundle: "
                f"{acct_email} {acct_pass} {ms_tok} {client_uuid}",
                four_expected,
            ),
            (
                f"Full | Hotmail | account | provided | – synth bundle: "
                f"{acct_email} | {acct_pass} | {ms_tok} | {client_uuid} {recovery_email}",
                full_expected,
            ),
            (f"{acct_email} | {acct_pass} | {ms_tok} | {client_uuid} | {recovery_email}", full_expected),
        ):
            parsed = svc._safe_delivery({"accounts": [raw_line]}, sku_key=sku_key)
            assert parsed, f"expected valid delivery for {sku_key}: {raw_line[:40]}"
            actual = [(item["label"], item["value"]) for item in parsed["credentials"]]
            assert actual == expected
            labels = [label for label, _ in actual]
            assert "2FA 密钥" not in labels
            assert "附加信息" not in labels

    for raw_dict, expected in (
        (
            {"user": acct_email, "password": acct_pass, "otherInfo": ms_tok},
            [("账号邮箱", acct_email), ("登录密码", acct_pass), ("微软 OAuth 令牌", ms_tok)],
        ),
        (
            {"user": acct_email, "password": acct_pass, "otherInfo": f"{ms_tok} {client_uuid} {recovery_email}"},
            full_expected,
        ),
        (
            {"user": acct_email, "password": acct_pass, "otherInfo": f"{ms_tok} {totp_32}"},
            [
                ("账号邮箱", acct_email),
                ("登录密码", acct_pass),
                ("微软 OAuth 令牌", ms_tok),
                ("2FA 密钥", totp_32),
            ],
        ),
        (
            {"user": acct_email, "password": acct_pass, "otherInfo": ms_tok, "2fa": totp_32},
            [
                ("账号邮箱", acct_email),
                ("登录密码", acct_pass),
                ("微软 OAuth 令牌", ms_tok),
                ("2FA 密钥", totp_32),
            ],
        ),
    ):
        parsed = svc._safe_delivery({"accounts": [raw_dict]}, sku_key="gpt_pro_200")
        assert parsed
        assert [(item["label"], item["value"]) for item in parsed["credentials"]] == expected

    otpauth_uri = f"otpauth://totp/OpenAI:{acct_email}?secret=JBSWY3DPEHPK3PXP&issuer=OpenAI"
    for otpauth_dict in (
        {"user": acct_email, "password": acct_pass, "totp": otpauth_uri},
        {"user": acct_email, "password": acct_pass, "otherInfo": otpauth_uri},
    ):
        parsed_plus = svc._safe_delivery({"accounts": [otpauth_dict]}, sku_key="gpt_plus_apple")
        assert parsed_plus
        assert [(item["label"], item["value"]) for item in parsed_plus["credentials"]] == [
            ("账号邮箱", acct_email),
            ("登录密码", acct_pass),
            ("2FA 密钥", otpauth_uri),
        ]
        assert not svc._safe_delivery({"accounts": [otpauth_dict]}, sku_key="gpt_pro_200")

    for raw_line, expected_extra in (
        (f"{acct_email} | {acct_pass} | TESTONLYEXAMPLEJ", [("2FA 密钥", "TESTONLYEXAMPLEJ")]),
        (f"{acct_email} | {acct_pass} | {totp_32}", [("2FA 密钥", totp_32)]),
        (
            f"{acct_email} | {acct_pass} | {ms_tok} | {totp_32}",
            [("微软 OAuth 令牌", ms_tok), ("2FA 密钥", totp_32)],
        ),
        (
            f"{acct_email} | {acct_pass} | {ms_tok} {totp_32}",
            [("微软 OAuth 令牌", ms_tok), ("2FA 密钥", totp_32)],
        ),
    ):
        parsed = svc._safe_delivery({"accounts": [raw_line]}, sku_key="gpt_pro_200")
        assert parsed
        assert [(item["label"], item["value"]) for item in parsed["credentials"]] == [
            ("账号邮箱", acct_email),
            ("登录密码", acct_pass),
            *expected_extra,
        ]

    for bad_entry in (
        f"{acct_email} | {acct_pass} | M.Short123",
        f"{acct_email} | {acct_pass} | M.{'A' * 100}",
        f"{acct_email} | {acct_pass} | M.{'A1' * 45} bad",
        f"{acct_email} | {acct_pass} | {ms_tok} | 11111111-2222-3333-4444-notauuid",
        f"{acct_email} | {acct_pass} | {ms_tok} | bad@@example..com",
        f"{acct_email} | {acct_pass} | {ms_tok} | {ms_tok}",
        f"{acct_email} | {acct_pass} | {ms_tok} | {client_uuid} | {client_uuid}",
        f"{acct_email} | {acct_pass} | {ms_tok} | {recovery_email} | other.synth@example.com",
        f"Full | Hotmail | account | provided | – note@example.com: {acct_email} {acct_pass} {ms_tok} {client_uuid}",
        f"Full | Hotmail | account | provided | – https://example.com: {acct_email} {acct_pass} {ms_tok} {client_uuid}",
        f"Full | Hotmail | account | provided | – pending review: {acct_email} {acct_pass} {ms_tok} {client_uuid}",
        f"Full | Hotmail | account | provided | – processing: {acct_email} {acct_pass} {ms_tok} {client_uuid}",
        f"Full | Hotmail | account | provided | – cancelled order: {acct_email} {acct_pass} {ms_tok} {client_uuid}",
        f"Full | Hotmail | account | provided | – info: {acct_email} alphaonly {ms_tok}",
        f"Full | Hotmail | account | provided | – info: {acct_email} {acct_pass} {ms_tok} extra note",
        f"Full | Hotmail | account | provided | – synth: {acct_email} | | {ms_tok_103}",
        f"Gpt | {acct_email} | | {ms_tok}",
        f"Gpt | {acct_email} | | {ms_tok_103}",
        f"ChatGpt | {acct_email} | | JBSWY3DPEHPK3PXP",
        f"{acct_email} | {ms_tok_103}",
        f"{acct_email} | {client_uuid}",
        f"Gpt | not-an-email | {acct_pass} | {ms_tok}",
        f"{acct_email} | {acct_pass} | {ms_tok} | please wait for verification",
        f"{acct_email} | {acct_pass} | {recovery_email}",
        {
            "user": acct_email,
            "password": acct_pass,
            "verifyEmail": recovery_email,
            "otherInfo": f"{ms_tok} dup@example.com",
        },
    ):
        assert not svc._safe_delivery({"accounts": [bad_entry]}, sku_key="gpt_pro_200"), f"should reject {bad_entry!r}"
    assert not svc._safe_delivery(
        {"accounts": [f"Gpt | {acct_email} | | {recovery_email}"]},
        sku_key="gpt_plus_apple",
    )

    class _UnparseableTgForwarder:
        bot_delivery_ready = True

        def fetch_order_delivery(self, order_code: str):
            return {
                "credential_text": f"opaque-secret-{order_code}-marker",
                "order_message_id": 10,
                "delivery_message_id": 11,
                "source": "message_text",
            }

    svc.tg_forwarder = _UnparseableTgForwarder()
    row = {"code": "GP2H-TEST-UNPA", "sku_key": "gpt_pro_200", "upstream_order_code": "ORDERSYNTHUNPARSE"}
    with caplog.at_level("WARNING"):
        delivery, err_code, _attempts = svc._try_fetch_direct_account_delivery_from_tg(
            row,
            force=True,
        )
    assert delivery is None
    assert err_code == "UNPARSEABLE"
    assert "tg bot delivery unparseable" in caplog.text
    assert "ORDERSYNTHUNPARSE" in caplog.text
    assert "opaque-secret-" not in caplog.text
    assert "delim=none parts=1 multiline=false ms_issue=none" in caplog.text


def test_gpt_pro_ms_oauth_dollar_tilde_and_diagnostics(components, caplog):
    app, *_ = components
    svc = app.state.service
    acct_email = "synth.pro@example.com"
    recovery_email = "synth.recovery@example.com"
    acct_pass = "synthpass12"
    client_uuid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    ms_tok_trailing_dollars = (
        "M.C500_SYN.0.U.SyntheticDollarToken!*-._"
        + "Ab12Cd34Ef56" * 30
        + "Xy9Z123456789012345$$"
    )
    ms_tok_mid_dollar_tilde = (
        "M.C500_SYN.0.U.Syn$Mid~Token!*-._"
        + "Gh34Ij56Kl78" * 8
        + "Mn90$$"
    )
    assert ms_tok_trailing_dollars.endswith("$$")
    assert "$" in ms_tok_mid_dollar_tilde and "~" in ms_tok_mid_dollar_tilde

    four_expected = [
        ("账号邮箱", acct_email),
        ("登录密码", acct_pass),
        ("微软 OAuth 令牌", ms_tok_trailing_dollars),
        ("Client ID", client_uuid),
    ]
    five_expected = [*four_expected, ("辅助邮箱", recovery_email)]

    for sku_key in ("gpt_pro_100", "gpt_pro_200", "gpt_pro_500"):
        for raw_line, expected in (
            (f"{acct_email} | {acct_pass} | {ms_tok_trailing_dollars} | {client_uuid}", four_expected),
            (f"{acct_email}|{acct_pass}|{ms_tok_trailing_dollars}|{client_uuid}", four_expected),
            (
                f"{acct_email} | {acct_pass} | {ms_tok_trailing_dollars} | {client_uuid} | {recovery_email}",
                five_expected,
            ),
            (
                f"Gpt | {acct_email} | {acct_pass} | {ms_tok_trailing_dollars} | {client_uuid} {recovery_email}",
                five_expected,
            ),
            (
                f"Full | Hotmail | account | provided | – synth bundle: "
                f"{acct_email} {acct_pass} {ms_tok_trailing_dollars} {client_uuid}",
                four_expected,
            ),
            (
                f"{acct_email} | {acct_pass} | {ms_tok_mid_dollar_tilde}",
                [("账号邮箱", acct_email), ("登录密码", acct_pass), ("微软 OAuth 令牌", ms_tok_mid_dollar_tilde)],
            ),
        ):
            parsed = svc._safe_delivery({"accounts": [raw_line]}, sku_key=sku_key)
            assert parsed, f"expected valid delivery for {sku_key}"
            actual = [(item["label"], item["value"]) for item in parsed["credentials"]]
            assert actual == expected
            labels = [label for label, _ in actual]
            assert "2FA 密钥" not in labels
            assert "附加信息" not in labels

    parsed_dict = svc._safe_delivery(
        {"accounts": [{"user": acct_email, "password": acct_pass, "otherInfo": ms_tok_trailing_dollars}]},
        sku_key="gpt_pro_200",
    )
    assert [(item["label"], item["value"]) for item in parsed_dict["credentials"]] == [
        ("账号邮箱", acct_email),
        ("登录密码", acct_pass),
        ("微软 OAuth 令牌", ms_tok_trailing_dollars),
    ]

    otpauth_uri = f"otpauth://totp/OpenAI:{acct_email}?secret=JBSWY3DPEHPK3PXP&issuer=OpenAI"
    parsed_plus_mixed = svc._safe_delivery(
        {"accounts": [{"user": acct_email, "password": acct_pass, "otherInfo": f"{ms_tok_mid_dollar_tilde} {otpauth_uri}"}]},
        sku_key="gpt_plus_apple",
    )
    assert [(item["label"], item["value"]) for item in parsed_plus_mixed["credentials"]] == [
        ("账号邮箱", acct_email),
        ("登录密码", acct_pass),
        ("微软 OAuth 令牌", ms_tok_mid_dollar_tilde),
        ("2FA 密钥", otpauth_uri),
    ]
    assert not svc._safe_delivery(
        {"accounts": [{"user": acct_email, "password": acct_pass, "otherInfo": f"{ms_tok_mid_dollar_tilde} {otpauth_uri}"}]},
        sku_key="gpt_pro_200",
    )

    for bad_token in (
        "M.Short123$$",
        "M." + "A" * 100 + "$$",
        "M." + "A1" * 45 + "%24$$",
        "M." + "A1" * 45 + ";bad$$",
        "M." + "A1" * 45 + "?bad$$",
        "M." + "A1" * 45 + "$$ bad",
        ms_tok_mid_dollar_tilde + "\n",
    ):
        assert not svc._safe_delivery(
            {"accounts": [f"{acct_email} | {acct_pass} | {bad_token} | {client_uuid}"]},
            sku_key="gpt_pro_200",
        )
    from backend.service import _MS_OAUTH_TOKEN_RE
    assert _MS_OAUTH_TOKEN_RE.fullmatch(ms_tok_mid_dollar_tilde + "\n") is None

    class _BadCharsetTgForwarder:
        bot_delivery_ready = True

        def fetch_order_delivery(self, order_code: str):
            return {
                "credential_text": f"{acct_email} | {acct_pass} | M." + "A1" * 50 + "%24$$ | " + client_uuid,
                "order_message_id": 20,
                "delivery_message_id": 21,
                "source": "code_block",
            }

    caplog.clear()
    svc.tg_forwarder = _BadCharsetTgForwarder()
    row = {"code": "GP2H-TEST-CHAR", "sku_key": "gpt_pro_200", "upstream_order_code": "ORDERSYNTHCHAR"}
    with caplog.at_level("WARNING"):
        delivery, err_code, _attempts = svc._try_fetch_direct_account_delivery_from_tg(row, force=True)
    assert delivery is None
    assert err_code == "UNPARSEABLE"
    assert "delim=pipe parts=4 multiline=false ms_issue=bad_charset" in caplog.text
    assert acct_email not in caplog.text
    assert acct_pass not in caplog.text
    assert "%24" not in caplog.text
