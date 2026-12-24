from __future__ import annotations

import concurrent.futures
from contextlib import closing
import hashlib
import hmac
import json
from pathlib import Path
from threading import Barrier
import threading
import time
from urllib.parse import urlencode

from fastapi.testclient import TestClient

from backend.agiso import format_delivery_message
from backend.agent_service import _ip_matches_whitelist, _sku_category, normalize_ip_whitelist
from backend.app import _is_trusted_proxy_peer, create_app
from backend.config import Settings
from backend.db import now_iso
from backend.gateways import DryRunCanboso, UpstreamError
from backend.service import Mailer, SKUS


ADMIN_HEADERS = {"Authorization": "Bearer test-admin"}

EXPECTED_TEN_GOODS_NO = {
    "gpt_plus_ggpay": "G81569337",
    "gpt_plus_apple": "G92514493",
    "gpt_pro_100": "G43648209",
    "gpt_business_slot_1m": "G53821208",
    "gpt_business_slot_renewable": "G91799825",
    "codex_api_10m": "G92798949",
    "codex_api_50m": "G38521433",
    "codex_api_100m": "G85115512",
    "codex_api_200m": "G21892203",
    "codex_api_500m": "G44342808",
}


def _create_agent(client: TestClient, username: str = "agent_alpha", **extra):
    payload = {
        "username": username,
        "display_name": extra.pop("display_name", f"代理-{username}"),
        "tier": extra.pop("tier", "silver"),
        "discount_bps": extra.pop("discount_bps", 10000),
        "custom_aftersales_tip": extra.pop("custom_aftersales_tip", "加微信 agent_kf_888 极速售后"),
        **extra,
    }
    resp = client.post("/api/v1/admin/agents", headers=ADMIN_HEADERS, json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _recharge_agent(client: TestClient, agent_id: str, amount_yuan: float, ref_no: str, **extra):
    resp = client.post(
        f"/api/v1/admin/agents/{agent_id}/wallet-adjust",
        headers=ADMIN_HEADERS,
        json={
            "entry_type": extra.pop("entry_type", "recharge"),
            "amount_yuan": amount_yuan,
            "ref_no": ref_no,
            "payment_method": extra.pop("payment_method", "alipay"),
            "note": extra.pop("note", "支付宝打款"),
            **extra,
        },
    )
    return resp


def _login_agent(client: TestClient, username: str, password: str) -> str:
    resp = client.post("/api/v1/agent/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["token"]


def test_agent_auth_isolation_freeze_and_key_rotation(components):
    app, _, _, _, _ = components
    c = TestClient(app)

    created = _create_agent(c, "laozhang")
    agent = created["agent"]
    creds = created["credentials"]
    agent_id = agent["agent_id"]
    assert agent_id.startswith("AGT-")
    assert creds["username"] == "laozhang"
    assert creds["api_key"].startswith("agk_")
    assert creds["api_secret"].startswith("ags_")
    assert creds["portal_url"].endswith("/agent")

    # Duplicate username rejected
    dup = c.post(
        "/api/v1/admin/agents",
        headers=ADMIN_HEADERS,
        json={"username": "LaoZhang", "display_name": "重复代理"},
    )
    assert dup.status_code == 409
    assert dup.json()["error_code"] == "DUPLICATE_USERNAME"

    # Verify DB stores scrypt hash, SHA-256 api_key_hash, and encrypted api_secret (not plaintext)
    with closing(app.state.ledger.connect()) as conn:
        row = dict(conn.execute("SELECT * FROM agents WHERE agent_id=?", (agent_id,)).fetchone())
    assert row["password_hash"].startswith("scrypt$")
    assert row["api_key_hash"] == hashlib.sha256(creds["api_key"].encode("utf-8")).hexdigest()
    assert row["api_secret_enc"] != creds["api_secret"]
    assert creds["api_secret"] not in row["api_secret_enc"]
    assert app.state.agent_service.decrypt_api_secret(row["api_secret_enc"]) == creds["api_secret"]

    # Independent login
    agent_token = _login_agent(c, "laozhang", creds["password"])
    agent_headers = {"Authorization": f"Bearer {agent_token}"}

    # Strict token isolation: Agent token cannot call Admin endpoints; Admin token cannot call Agent endpoints
    assert c.get("/api/v1/admin/agents", headers=agent_headers).status_code == 401
    assert c.get("/api/v1/admin/overview", headers=agent_headers).status_code == 401
    assert c.get("/api/v1/agent/me", headers=ADMIN_HEADERS).status_code == 401
    assert c.get("/api/v1/agent/catalog", headers=ADMIN_HEADERS).status_code == 401

    me_resp = c.get("/api/v1/agent/me", headers=agent_headers)
    assert me_resp.status_code == 200
    me_data = me_resp.json()
    assert me_data["agent"]["agent_id"] == agent_id
    assert "支付宝" in me_data["recharge_guide"]
    assert me_data["today_orders_count"] == 0
    assert me_data["today_spent_fen"] == 0

    # Self password change rotates session token & revokes old token
    pwd_resp = c.patch(
        "/api/v1/agent/me/settings",
        headers=agent_headers,
        json={"current_password": creds["password"], "new_password": "NewStrongPassword!9"},
    )
    assert pwd_resp.status_code == 200
    new_token = pwd_resp.json()["token"]
    assert new_token and new_token != agent_token
    assert c.get("/api/v1/agent/me", headers=agent_headers).status_code == 401
    agent_headers = {"Authorization": f"Bearer {new_token}"}
    assert c.get("/api/v1/agent/me", headers=agent_headers).status_code == 200

    # Freeze immediately kicks out active session and blocks login + partner API
    freeze_resp = c.patch(
        f"/api/v1/admin/agents/{agent_id}",
        headers=ADMIN_HEADERS,
        json={"status": "frozen"},
    )
    assert freeze_resp.status_code == 200
    assert freeze_resp.json()["agent"]["status"] == "frozen"
    assert c.get("/api/v1/agent/me", headers=agent_headers).status_code == 401
    login_frozen = c.post(
        "/api/v1/agent/auth/login",
        json={"username": "laozhang", "password": "NewStrongPassword!9"},
    )
    assert login_frozen.status_code == 403
    assert login_frozen.json()["error_code"] == "AGENT_FROZEN"
    partner_frozen = c.get("/api/v1/partner/balance", headers={"X-Api-Key": creds["api_key"]})
    assert partner_frozen.status_code == 403
    assert partner_frozen.json()["error_code"] == "AGENT_FROZEN"

    # Unfreeze: old pre-freeze token MUST stay invalid due to token_version increment
    unfreeze = c.patch(f"/api/v1/admin/agents/{agent_id}", headers=ADMIN_HEADERS, json={"status": "active"})
    assert unfreeze.status_code == 200
    assert c.get("/api/v1/agent/me", headers=agent_headers).status_code == 401
    fresh_token = _login_agent(c, "laozhang", "NewStrongPassword!9")
    agent_headers = {"Authorization": f"Bearer {fresh_token}"}

    # Self API key rotation invalidates old key immediately
    rot_resp = c.post("/api/v1/agent/me/rotate-api-keys", headers=agent_headers)
    assert rot_resp.status_code == 200
    rotated_key = rot_resp.json()["api_key"]
    assert rotated_key != creds["api_key"]
    assert c.get("/api/v1/partner/balance", headers={"X-Api-Key": creds["api_key"]}).status_code == 401
    assert c.get("/api/v1/partner/balance", headers={"X-Api-Key": rotated_key}).status_code == 200

    # Admin credential reset invalidates session + API keys
    reset_resp = c.post(
        f"/api/v1/admin/agents/{agent_id}/reset-credentials",
        headers=ADMIN_HEADERS,
        json={"reset_password": True, "new_password": "AdminReset#2026", "reset_api_keys": True},
    )
    assert reset_resp.status_code == 200
    reset_creds = reset_resp.json()["credentials"]
    assert c.get("/api/v1/agent/me", headers=agent_headers).status_code == 401
    assert c.get("/api/v1/partner/balance", headers={"X-Api-Key": rotated_key}).status_code == 401
    assert c.get("/api/v1/partner/balance", headers={"X-Api-Key": reset_creds["api_key"]}).status_code == 200
    assert _login_agent(c, "laozhang", "AdminReset#2026")


def test_wallet_recharge_idempotency_and_insufficient_balance_guard(components):
    app, _, _, _, _ = components
    c = TestClient(app)

    created = _create_agent(c, "wallet_user")
    agent_id = created["agent"]["agent_id"]
    token = _login_agent(c, "wallet_user", created["credentials"]["password"])

    # Alipay recharge
    r1 = _recharge_agent(c, agent_id, 500.0, "ALI-20261214-001")
    assert r1.status_code == 200, r1.text
    assert r1.json()["agent"]["balance_fen"] == 50000
    assert r1.json()["agent"]["total_recharged_fen"] == 50000
    assert r1.json()["ledger"]["delta_fen"] == 50000
    assert r1.json()["ledger"]["balance_before_fen"] == 0
    assert r1.json()["ledger"]["balance_after_fen"] == 50000

    # Duplicate ref_no strictly rejected with 409
    r_dup = _recharge_agent(c, agent_id, 500.0, "ALI-20261214-001")
    assert r_dup.status_code == 409
    assert r_dup.json()["error_code"] == "DUPLICATE_REF_NO"

    # Frontend aliases adjust_plus / adjust_minus supported
    r_plus = _recharge_agent(c, agent_id, 10.5, "ADJ-PLUS-1", entry_type="adjust_plus", payment_method="manual")
    assert r_plus.status_code == 200
    assert r_plus.json()["agent"]["balance_fen"] == 51050

    r_minus = _recharge_agent(c, agent_id, 5.5, "ADJ-MINUS-1", entry_type="adjust_minus", payment_method="manual")
    assert r_minus.status_code == 200
    assert r_minus.json()["agent"]["balance_fen"] == 50500

    # Manual debit exceeding balance blocked (400 INSUFFICIENT_BALANCE)
    r_over = _recharge_agent(c, agent_id, 600.0, "ADJ-OVER-1", entry_type="adjust_debit", payment_method="manual")
    assert r_over.status_code == 400
    assert r_over.json()["error_code"] == "INSUFFICIENT_BALANCE"

    # Verify admin and agent ledgers match
    admin_ledger = c.get("/api/v1/admin/agents/ledger", headers=ADMIN_HEADERS, params={"agent_id": agent_id})
    assert admin_ledger.status_code == 200
    assert admin_ledger.json()["total"] == 3

    agent_ledger = c.get(
        "/api/v1/agent/ledger",
        headers={"Authorization": f"Bearer {token}"},
        params={"entry_type": "recharge"},
    )
    assert agent_ledger.status_code == 200
    assert agent_ledger.json()["total"] == 1
    assert agent_ledger.json()["items"][0]["ref_no"] == "ALI-20261214-001"


def test_pricing_overrides_zero_price_guard_and_upstream_anti_oversell(components):
    app, _, canboso, _, _ = components
    c = TestClient(app)

    # Check global pricing defaults
    pricing_resp = c.get("/api/v1/admin/agents/pricing", headers=ADMIN_HEADERS)
    assert pricing_resp.status_code == 200
    pricing_data = pricing_resp.json()
    assert pricing_data["fx_rate"] == 7.3
    items_by_sku = {item["sku_key"]: item for item in pricing_data["items"]}
    assert items_by_sku["gpt_plus_ggpay"]["default_price_fen"] == 4890
    assert items_by_sku["gpt_plus_ggpay"]["agent_enabled"] is True
    assert items_by_sku["codex_api_10m"]["default_price_fen"] == 1680
    assert items_by_sku["codex_api_10m"]["min_upstream_reserve"] == 5
    assert items_by_sku["ultra_shared_slot"]["default_price_fen"] == 0
    assert items_by_sku["ultra_shared_slot"]["agent_enabled"] is False

    # Update global pricing + fx_rate + recharge_guide
    put_pricing = c.put(
        "/api/v1/admin/agents/pricing",
        headers=ADMIN_HEADERS,
        json={
            "fx_rate": 7.35,
            "recharge_guide": "支付宝扫码打款并备注账号",
            "items": [
                {
                    "sku_key": "codex_api_10m",
                    "default_price_fen": 1700,
                    "suggested_retail_fen": 2090,
                    "agent_enabled": True,
                    "max_qty_per_order": 50,
                    "min_upstream_reserve": 5,
                }
            ],
        },
    )
    assert put_pricing.status_code == 200
    assert put_pricing.json()["fx_rate"] == 7.35
    assert put_pricing.json()["recharge_guide"] == "支付宝扫码打款并备注账号"

    # Create discounted agent (95%)
    created = _create_agent(c, "vip_discount", tier="gold", discount_bps=9500)
    agent_id = created["agent"]["agent_id"]
    token = _login_agent(c, "vip_discount", created["credentials"]["password"])
    agent_headers = {"Authorization": f"Bearer {token}"}
    api_key = created["credentials"]["api_key"]
    assert _recharge_agent(c, agent_id, 200.0, "REF-PRICE-1").status_code == 200

    # Agent catalog must NEVER expose upstream USD/RMB cost fields
    cat_resp = c.get("/api/v1/agent/catalog", headers=agent_headers)
    assert cat_resp.status_code == 200
    forbidden_cost_keys = {
        "reference_price_usd",
        "est_cost_fen",
        "upstream_cost_usd",
        "cost_rmb_fen",
        "max_cost_usd",
        "est_profit_fen",
        "profit_fen",
    }
    cat_by_sku = {item["sku_key"]: item for item in cat_resp.json()["items"]}
    for item in cat_by_sku.values():
        assert forbidden_cost_keys.isdisjoint(item.keys())
    # Discounted price: round(1700 * 9500 / 10000) == 1615
    assert cat_by_sku["codex_api_10m"]["price_fen"] == 1615
    assert "ultra_shared_slot" not in cat_by_sku

    # Partner catalog also hides upstream cost
    p_cat = c.get("/api/v1/partner/catalog", headers={"X-Api-Key": api_key})
    assert p_cat.status_code == 200
    for item in p_cat.json()["items"]:
        assert forbidden_cost_keys.isdisjoint(item.keys())

    # Apply per-agent override: custom price for codex_api_10m, disable gpt_plus_ggpay, enable ultra_shared_slot at 0 fen
    ovr_resp = c.put(
        f"/api/v1/admin/agents/{agent_id}/prices",
        headers=ADMIN_HEADERS,
        json={
            "discount_bps": 9500,
            "items": [
                {"sku_key": "codex_api_10m", "override_price_fen": 1500, "override_enabled": True},
                {"sku_key": "gpt_plus_ggpay", "override_price_fen": None, "override_enabled": False},
                {"sku_key": "ultra_shared_slot", "override_price_fen": 0, "override_enabled": True},
            ],
        },
    )
    assert ovr_resp.status_code == 200
    ovr_items = {item["sku_key"]: item for item in ovr_resp.json()["items"]}
    assert ovr_items["codex_api_10m"]["effective_price_fen"] == 1500
    assert ovr_items["gpt_plus_ggpay"]["effective_enabled"] is False

    # Disabled SKU and 0-price SKU are strictly blocked from ordering
    disabled_ord = c.post(
        "/api/v1/agent/orders",
        headers=agent_headers,
        json={"sku_key": "gpt_plus_ggpay", "quantity": 1},
    )
    assert disabled_ord.status_code == 400
    assert disabled_ord.json()["error_code"] == "SKU_AGENT_DISABLED"

    zero_price_ord = c.post(
        "/api/v1/agent/orders",
        headers=agent_headers,
        json={"sku_key": "ultra_shared_slot", "quantity": 1},
    )
    assert zero_price_ord.status_code == 400
    assert zero_price_ord.json()["error_code"] == "SKU_AGENT_DISABLED"

    # Upstream reserve anti-oversell: set available=6 with reserve=5 -> qty=2 blocked (409), zero wallet deduction
    codex_product_id = SKUS["codex_api_10m"]["product_id"]
    canboso.products[codex_product_id]["availability"]["available"] = 6
    low_stock = c.post(
        "/api/v1/agent/orders",
        headers=agent_headers,
        json={"sku_key": "codex_api_10m", "quantity": 2},
    )
    assert low_stock.status_code == 409
    assert low_stock.json()["error_code"] == "UPSTREAM_STOCK_LOW"
    assert c.get("/api/v1/agent/me", headers=agent_headers).json()["agent"]["balance_fen"] == 20000

    # qty=1 satisfies 1 + 5 <= 6 and charges override price 1500 fen
    ok_ord = c.post(
        "/api/v1/agent/orders",
        headers=agent_headers,
        json={"sku_key": "codex_api_10m", "quantity": 1},
    )
    assert ok_ord.status_code == 201
    assert ok_ord.json()["order"]["unit_price_fen"] == 1500
    assert ok_ord.json()["balance_after_fen"] == 18500


def test_portal_order_concurrency_idempotency_and_public_redeem_without_16688(components):
    app, _, _, fake_16688, _ = components
    c = TestClient(app)

    created = _create_agent(c, "portal_runner", custom_aftersales_tip="联系专属客服微信 runner_kf")
    agent_id = created["agent"]["agent_id"]
    token = _login_agent(c, "portal_runner", created["credentials"]["password"])
    agent_headers = {"Authorization": f"Bearer {token}"}

    # Recharge exact amount for 1 codex_api_10m (16.80 RMB = 1680 fen)
    assert _recharge_agent(c, agent_id, 16.80, "REF-PORTAL-1").status_code == 200

    # Ordering 2 fails with 402 INSUFFICIENT_BALANCE
    over = c.post(
        "/api/v1/agent/orders",
        headers=agent_headers,
        json={"sku_key": "codex_api_10m", "quantity": 2},
    )
    assert over.status_code == 402
    assert over.json()["error_code"] == "INSUFFICIENT_BALANCE"

    # First order succeeds, non-taobao copy + custom aftersales tip
    ord1 = c.post(
        "/api/v1/agent/orders",
        headers=agent_headers,
        json={"sku_key": "codex_api_10m", "quantity": 1, "external_order_id": "PORTAL-EXT-001", "remark": "闲鱼买家A"},
    )
    assert ord1.status_code == 201, ord1.text
    d1 = ord1.json()
    assert d1["idempotent_replay"] is False
    assert d1["balance_after_fen"] == 0
    assert "旺旺" not in d1["delivery_message"]
    assert "售后支持：联系专属客服微信 runner_kf" in d1["delivery_message"]
    code1 = d1["order"]["codes"][0]
    assert code1 in d1["export_lines_code_only"]
    assert code1 in d1["export_lines_with_url"]
    assert code1 in d1["export_lines_ldxp"]

    # Idempotent replay with same external_order_id returns identical order even with 0 balance
    ord1_replay = c.post(
        "/api/v1/agent/orders",
        headers=agent_headers,
        json={"sku_key": "codex_api_10m", "quantity": 1, "external_order_id": "PORTAL-EXT-001"},
    )
    assert ord1_replay.status_code == 201
    assert ord1_replay.json()["idempotent_replay"] is True
    assert ord1_replay.json()["order"]["agent_order_id"] == d1["order"]["agent_order_id"]
    assert ord1_replay.json()["order"]["codes"] == [code1]
    assert ord1_replay.json()["balance_after_fen"] == 0

    # Public redemption of agent-channel code MUST NOT trigger 16688 sale verification
    fake_16688.allowed = False
    pub_info = c.get(f"/api/v1/public/codes/{code1}")
    assert pub_info.status_code == 200
    assert pub_info.json()["channel"] == "agent"
    redeem_resp = c.post(
        f"/api/v1/public/codes/{code1}/redeem",
        json={"buyer_email": "buyer@example.com", "preflight_confirmed": True},
    )
    assert redeem_resp.status_code == 200, redeem_resp.text
    assert redeem_resp.json()["status"] == "completed"

    # Concurrency test: recharge enough for 2 orders (33.60 RMB = 3360 fen)
    assert _recharge_agent(c, agent_id, 33.60, "REF-CONC-1").status_code == 200

    # 4 threads with SAME external_order_id -> all get same order, debited ONLY ONCE (1680 remaining)
    barrier1 = Barrier(4)

    def _same_ext_call():
        barrier1.wait()
        return app.state.agent_service.create_order(
            agent_id,
            sku_key="codex_api_10m",
            quantity=1,
            source="portal",
            external_order_id="CONC-SAME-EXT",
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = [fut.result() for fut in [pool.submit(_same_ext_call) for _ in range(4)]]
    assert len({r["order"]["agent_order_id"] for r in results}) == 1
    assert sum(1 for r in results if not r["idempotent_replay"]) == 1
    assert c.get("/api/v1/agent/me", headers=agent_headers).json()["agent"]["balance_fen"] == 1680

    # 4 threads with DIFFERENT external_order_ids when balance only covers 1 order -> exactly 1 wins, 3 get 402
    barrier2 = Barrier(4)

    def _diff_ext_call(idx: int):
        barrier2.wait()
        try:
            app.state.agent_service.create_order(
                agent_id,
                sku_key="codex_api_10m",
                quantity=1,
                source="portal",
                external_order_id=f"CONC-DIFF-{idx}",
            )
            return "ok"
        except Exception as exc:
            return getattr(exc, "code", type(exc).__name__)

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = [fut.result() for fut in [pool.submit(_diff_ext_call, i) for i in range(4)]]
    assert outcomes.count("ok") == 1
    assert outcomes.count("INSUFFICIENT_BALANCE") == 3
    assert c.get("/api/v1/agent/me", headers=agent_headers).json()["agent"]["balance_fen"] == 0


def test_partner_openapi_agiso_adapter_signatures_ip_whitelist_and_sandbox(components):
    app, _, _, _, _ = components
    c = TestClient(app)

    created = _create_agent(c, "partner_bot", custom_aftersales_tip="代理微信 bot_kf")
    agent_id = created["agent"]["agent_id"]
    api_key = created["credentials"]["api_key"]
    api_secret = created["credentials"]["api_secret"]
    token = _login_agent(c, "partner_bot", created["credentials"]["password"])
    assert _recharge_agent(c, agent_id, 200.0, "REF-PARTNER-1").status_code == 200

    # Balance & catalog via X-Api-Key and Bearer
    b1 = c.get("/api/v1/partner/balance", headers={"X-Api-Key": api_key})
    assert b1.status_code == 200
    assert b1.json()["balance_fen"] == 20000
    b2 = c.get("/api/v1/partner/balance", headers={"Authorization": f"Bearer {api_key}"})
    assert b2.status_code == 200

    # Standard Partner Order dry_run does NOT deduct balance or create codes
    dry_resp = c.post(
        "/api/v1/partner/orders",
        headers={"X-Api-Key": api_key},
        json={"sku_key": "codex_api_10m", "quantity": 2, "external_order_id": "P-DRY-1", "dry_run": True},
    )
    assert dry_resp.status_code == 200
    assert dry_resp.json()["dry_run"] is True
    assert dry_resp.json()["balance_after_fen"] == 20000
    assert c.get("/api/v1/partner/balance", headers={"X-Api-Key": api_key}).json()["balance_fen"] == 20000

    # Real Standard Partner Order + lookup by external_order_id and agent_order_id
    real_ord = c.post(
        "/api/v1/partner/orders",
        headers={"X-Api-Key": api_key},
        json={"sku_key": "codex_api_10m", "quantity": 1, "external_order_id": "P-EXT-1001"},
    )
    assert real_ord.status_code == 201
    order_id = real_ord.json()["order"]["agent_order_id"]
    assert real_ord.json()["balance_after_fen"] == 18320

    q_by_ext = c.get("/api/v1/partner/orders/P-EXT-1001", headers={"X-Api-Key": api_key})
    assert q_by_ext.status_code == 200
    assert q_by_ext.json()["order"]["agent_order_id"] == order_id
    q_by_id = c.get(f"/api/v1/partner/orders/{order_id}", headers={"X-Api-Key": api_key})
    assert q_by_id.status_code == 200
    assert q_by_id.json()["order"]["agent_order_id"] == order_id

    # Agiso/91 custom adapter: JSON payload + dual top-level & data fields + idempotent replay
    agiso_json = c.post(
        "/api/v1/partner/adapters/agiso-custom",
        headers={"X-Api-Key": api_key},
        json={
            "productCode": "codex_api_10m",
            "num": 2,
            "orderId": "AGISO-JSON-001",
            "buyerNick": "tb_buyer_88",
        },
    )
    assert agiso_json.status_code == 200, agiso_json.text
    aj = agiso_json.json()
    assert aj["code"] == 200 and aj["ok"] is True
    assert aj["data"]["code"] == 200 and aj["data"]["ok"] is True
    assert len(aj["cards"]) == 2 and len(aj["data"]["cards"]) == 2
    assert aj["card_no"] == aj["data"]["card_no"]
    assert aj["card_pwd"] == aj["data"]["card_pwd"]
    assert aj["card_text"] == aj["delivery_message"] == aj["data"]["delivery_message"]
    assert "旺旺" not in aj["delivery_message"]
    assert "售后支持：代理微信 bot_kf" in aj["delivery_message"]
    assert aj["balance_after_fen"] == 18320 - 3360

    # Replay same Agiso orderId -> idempotent, zero extra charge
    agiso_replay = c.post(
        "/api/v1/partner/adapters/agiso-custom",
        headers={"X-Api-Key": api_key},
        json={"productCode": "codex_api_10m", "num": 2, "orderId": "AGISO-JSON-001"},
    )
    assert agiso_replay.status_code == 200
    assert agiso_replay.json()["idempotent_replay"] is True
    assert agiso_replay.json()["card_no"] == aj["card_no"]

    # Agiso custom adapter: application/x-www-form-urlencoded (dryRun then real)
    form_dry = c.post(
        "/api/v1/partner/adapters/agiso-custom",
        headers={"X-Api-Key": api_key, "Content-Type": "application/x-www-form-urlencoded"},
        content=urlencode(
            {"productCode": "codex_api_10m", "num": "1", "orderId": "AGISO-FORM-DRY", "dryRun": "true"}
        ),
    )
    assert form_dry.status_code == 200
    assert form_dry.json()["dry_run"] is True
    assert form_dry.json()["balance_after_fen"] == 14960

    form_real = c.post(
        "/api/v1/partner/adapters/agiso-custom",
        headers={"X-Api-Key": api_key, "Content-Type": "application/x-www-form-urlencoded"},
        content=urlencode(
            {"goods_id": "codex_api_10m", "count": "1", "tid": "AGISO-FORM-001", "buyer_nick": "form_buyer"}
        ),
    )
    assert form_real.status_code == 200
    assert form_real.json()["balance_after_fen"] == 13280

    # Enable strict API signature + IP whitelist
    upd = c.patch(
        f"/api/v1/admin/agents/{agent_id}",
        headers=ADMIN_HEADERS,
        json={"require_api_signature": True, "ip_whitelist": "10.20.30.40, 192.168.50.0/24"},
    )
    assert upd.status_code == 200

    # Untrusted peer sending spoofed X-Forwarded-For MUST NOT bypass IP whitelist
    untrusted_spoof = c.get(
        "/api/v1/partner/balance",
        headers={"X-Api-Key": api_key, "X-Forwarded-For": "10.20.30.40"},
    )
    assert untrusted_spoof.status_code == 403
    assert untrusted_spoof.json()["error_code"] == "IP_NOT_ALLOWED"

    # Now mark TestClient peer as trusted proxy (simulating local Caddy loopback)
    app.state.settings.trusted_proxy_ips = "127.0.0.1,::1,testclient"

    # Spoofed leftmost X-Forwarded-For entry cannot bypass whitelist (uses rightmost non-trusted IP)
    chain_spoof = c.get(
        "/api/v1/partner/balance",
        headers={"X-Api-Key": api_key, "X-Forwarded-For": "10.20.30.40, 203.0.113.99"},
    )
    assert chain_spoof.status_code == 403
    assert chain_spoof.json()["error_code"] == "IP_NOT_ALLOWED"

    # Unmanaged X-Real-IP header is ignored even behind trusted proxy
    real_ip_spoof = c.get(
        "/api/v1/partner/balance",
        headers={"X-Api-Key": api_key, "X-Real-IP": "10.20.30.40"},
    )
    assert real_ip_spoof.status_code == 403
    assert real_ip_spoof.json()["error_code"] == "IP_NOT_ALLOWED"

    # Blocked IP returns 403 IP_NOT_ALLOWED
    ip_blocked = c.get(
        "/api/v1/partner/balance",
        headers={"X-Api-Key": api_key, "X-Forwarded-For": "8.8.8.8"},
    )
    assert ip_blocked.status_code == 403
    assert ip_blocked.json()["error_code"] == "IP_NOT_ALLOWED"

    # Allowed IP but missing signature -> 401 SIGNATURE_REQUIRED
    no_sig = c.get(
        "/api/v1/partner/balance",
        headers={"X-Api-Key": api_key, "X-Forwarded-For": "192.168.50.99"},
    )
    assert no_sig.status_code == 401
    assert no_sig.json()["error_code"] == "SIGNATURE_REQUIRED"

    # Valid Header HMAC-SHA256 signature
    now_ts = str(int(time.time()))
    body_bytes = json.dumps({"sku_key": "codex_api_10m", "quantity": 1, "dry_run": True}).encode("utf-8")
    body_sha = hashlib.sha256(body_bytes).hexdigest()
    signing_str = f"{now_ts}\nPOST\n/api/v1/partner/orders\n{body_sha}"
    header_sig = hmac.new(api_secret.encode("utf-8"), signing_str.encode("utf-8"), hashlib.sha256).hexdigest()
    signed_ok = c.post(
        "/api/v1/partner/orders",
        headers={
            "Content-Type": "application/json",
            "X-Api-Key": api_key,
            "X-Forwarded-For": "10.20.30.40",
            "X-Timestamp": now_ts,
            "X-Signature": header_sig,
        },
        content=body_bytes,
    )
    assert signed_ok.status_code == 200, signed_ok.text

    # Expired timestamp (>600s) rejected
    old_ts = str(int(time.time()) - 900)
    old_sig = hmac.new(
        api_secret.encode("utf-8"),
        f"{old_ts}\nPOST\n/api/v1/partner/orders\n{body_sha}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    expired_resp = c.post(
        "/api/v1/partner/orders",
        headers={
            "Content-Type": "application/json",
            "X-Api-Key": api_key,
            "X-Forwarded-For": "10.20.30.40",
            "X-Timestamp": old_ts,
            "X-Signature": old_sig,
        },
        content=body_bytes,
    )
    assert expired_resp.status_code == 401
    assert expired_resp.json()["error_code"] == "SIGNATURE_EXPIRED"

    # Param MD5 signature on form-urlencoded agiso-custom
    md5_fields = {
        "api_key": api_key,
        "productCode": "codex_api_10m",
        "num": "1",
        "orderId": "AGISO-MD5-DRY",
        "dryRun": "true",
        "timestamp": now_ts,
    }
    qs_sorted = "&".join(f"{k}={v}" for k, v in sorted(md5_fields.items()))
    md5_fields["sign"] = hashlib.md5((qs_sorted + api_secret).encode("utf-8")).hexdigest()
    md5_ok = c.post(
        "/api/v1/partner/adapters/agiso-custom",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Forwarded-For": "192.168.50.12",
        },
        content=urlencode(md5_fields),
    )
    assert md5_ok.status_code == 200, md5_ok.text

    # Param HMAC-SHA256 signature on form-urlencoded agiso-custom
    hmac_fields = {
        "api_key": api_key,
        "productCode": "codex_api_10m",
        "num": "1",
        "orderId": "AGISO-HMAC-DRY",
        "dryRun": "true",
        "timestamp": now_ts,
    }
    qs_sorted2 = "&".join(f"{k}={v}" for k, v in sorted(hmac_fields.items()))
    hmac_fields["sign"] = hmac.new(
        api_secret.encode("utf-8"), qs_sorted2.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    hmac_ok = c.post(
        "/api/v1/partner/adapters/agiso-custom",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Forwarded-For": "10.20.30.40",
        },
        content=urlencode(hmac_fields),
    )
    assert hmac_ok.status_code == 200, hmac_ok.text

    # API logs capture both successes and failures
    logs_fail = c.get("/api/v1/admin/agents/api-logs", headers=ADMIN_HEADERS, params={"agent_id": agent_id, "ok": "false"})
    assert logs_fail.status_code == 200
    fail_codes = {item["error_code"] for item in logs_fail.json()["items"]}
    assert {"IP_NOT_ALLOWED", "SIGNATURE_REQUIRED", "SIGNATURE_EXPIRED"}.issubset(fail_codes)

    # Portal sandbox test-deliver does not deduct balance
    bal_before_sandbox = c.get("/api/v1/agent/me", headers={"Authorization": f"Bearer {token}"}).json()["agent"]["balance_fen"]
    sb = c.post(
        "/api/v1/agent/sandbox/test-deliver",
        headers={"Authorization": f"Bearer {token}"},
        json={"mode": "agiso_custom", "sku_key": "codex_api_10m", "quantity": 1},
    )
    assert sb.status_code == 200
    sb_data = sb.json()
    assert "/api/v1/partner/adapters/agiso-custom" in sb_data["request_url"]
    assert "X-Signature" in sb_data["request_headers"]
    assert sb_data["simulated_response"]["ok"] is True
    bal_after_sandbox = c.get("/api/v1/agent/me", headers={"Authorization": f"Bearer {token}"}).json()["agent"]["balance_fen"]
    assert bal_after_sandbox == bal_before_sandbox


def test_atomic_refund_unused_codes_and_self_refund_guard(components):
    app, _, _, _, _ = components
    c = TestClient(app)

    created = _create_agent(c, "refund_agent", allow_self_refund_unused=True)
    agent_id = created["agent"]["agent_id"]
    api_key = created["credentials"]["api_key"]
    token = _login_agent(c, "refund_agent", created["credentials"]["password"])
    agent_headers = {"Authorization": f"Bearer {token}"}

    assert _recharge_agent(c, agent_id, 100.0, "REF-REFUND-1").status_code == 200

    # Order 3 codes of codex_api_10m (3 * 1680 = 5040 fen)
    ord_resp = c.post(
        "/api/v1/agent/orders",
        headers=agent_headers,
        json={"sku_key": "codex_api_10m", "quantity": 3, "external_order_id": "REF-ORD-001"},
    )
    assert ord_resp.status_code == 201
    order_id = ord_resp.json()["order"]["agent_order_id"]
    codes = ord_resp.json()["order"]["codes"]
    assert len(codes) == 3
    assert ord_resp.json()["balance_after_fen"] == 10000 - 5040

    # Redeem codes[0] -> completed, MUST NOT be refundable
    rd = c.post(
        f"/api/v1/public/codes/{codes[0]}/redeem",
        json={"buyer_email": "used@example.com", "preflight_confirmed": True},
    )
    assert rd.status_code == 200, rd.text
    assert rd.json()["status"] == "completed"

    # Agent refunds [codes[0], codes[1]] -> only codes[1] refunded, codes[0] skipped
    ref1 = c.post(
        f"/api/v1/agent/orders/{order_id}/refund-unused",
        headers=agent_headers,
        json={"codes": [codes[0], codes[1]], "note": "买家退单"},
    )
    assert ref1.status_code == 200, ref1.text
    assert ref1.json()["refunded_codes"] == [codes[1]]
    assert ref1.json()["skipped_codes"] == [codes[0]]
    assert ref1.json()["refunded_fen"] == 1680
    assert ref1.json()["balance_after_fen"] == 4960 + 1680
    assert app.state.ledger.get_code(codes[1])["status"] == "revoked"
    assert app.state.ledger.get_code(codes[0])["status"] == "completed"

    # Double-refund same code[1] -> refunded_fen == 0, balance unchanged
    ref_dup = c.post(
        f"/api/v1/agent/orders/{order_id}/refund-unused",
        headers=agent_headers,
        json={"codes": [codes[1]]},
    )
    assert ref_dup.status_code == 200
    assert ref_dup.json()["refunded_codes"] == []
    assert ref_dup.json()["skipped_codes"] == [codes[1]]
    assert ref_dup.json()["refunded_fen"] == 0
    assert ref_dup.json()["balance_after_fen"] == 6640

    # Disable agent self-refund -> agent gets 403, admin can still refund remaining unused codes[2]
    assert c.patch(
        f"/api/v1/admin/agents/{agent_id}",
        headers=ADMIN_HEADERS,
        json={"allow_self_refund_unused": False},
    ).status_code == 200
    blocked_self = c.post(
        f"/api/v1/agent/orders/{order_id}/refund-unused",
        headers=agent_headers,
        json={"codes": [codes[2]]},
    )
    assert blocked_self.status_code == 403
    assert blocked_self.json()["error_code"] == "SELF_REFUND_DISABLED"

    admin_ref = c.post(
        f"/api/v1/admin/agents/orders/{order_id}/refund-unused",
        headers=ADMIN_HEADERS,
        json={"note": "管理员代退未用码"},
    )
    assert admin_ref.status_code == 200
    assert admin_ref.json()["refunded_codes"] == [codes[2]]
    assert admin_ref.json()["refunded_fen"] == 1680
    assert admin_ref.json()["balance_after_fen"] == 8320

    # Re-enable self-refund and test full Partner API refund by external_order_id -> order status='refunded'
    assert c.patch(
        f"/api/v1/admin/agents/{agent_id}",
        headers=ADMIN_HEADERS,
        json={"allow_self_refund_unused": True},
    ).status_code == 200
    p_ord = c.post(
        "/api/v1/partner/orders",
        headers={"X-Api-Key": api_key},
        json={"sku_key": "codex_api_10m", "quantity": 2, "external_order_id": "FULL-REF-EXT"},
    )
    assert p_ord.status_code == 201
    p_ref = c.post(
        "/api/v1/partner/orders/FULL-REF-EXT/refund-unused",
        headers={"X-Api-Key": api_key},
        json={"note": "整单未用退回"},
    )
    assert p_ref.status_code == 200
    assert len(p_ref.json()["refunded_codes"]) == 2
    assert p_ref.json()["refunded_fen"] == 3360
    assert p_ref.json()["balance_after_fen"] == 8320
    q_order = c.get("/api/v1/partner/orders/FULL-REF-EXT", headers={"X-Api-Key": api_key})
    assert q_order.status_code == 200
    assert q_order.json()["order"]["status"] == "refunded"

    # Admin dashboard summary reflects active agents, total balance, today orders/revenue
    summary = c.get("/api/v1/admin/agents/summary", headers=ADMIN_HEADERS)
    assert summary.status_code == 200
    sdata = summary.json()
    assert sdata["total_agents"] == 1
    assert sdata["active_agents"] == 1
    assert sdata["total_balance_fen"] == 8320
    assert sdata["today_orders_count"] == 2
    assert sdata["open_sku_count"] >= 10


def test_task1_goods_no_agent_channel_batches_copy_and_16688_hardening(tmp_path: Path):
    class PartialFail16688:
        def verify_order(self, code, goods_no):
            return {"ok": True, "trade_no": "TB-1"}

        def stock_secret_add(self, goods_no, content):
            return {"goods_no": goods_no, "import_count": 1, "stock_dup_count": 0}

        def stock_secret_list(self, goods_no, status=0, page_no=1, page_size=1):
            if goods_no == "G_FAIL":
                raise UpstreamError(502, "商品已下架或无权限", rejected=True)
            return {"available_quantity": 12, "locked_quantity": 1, "sold_quantity": 5}

    settings = Settings(
        db_path=str(tmp_path / "task1.sqlite3"),
        storage_dir=str(tmp_path / "private"),
        admin_token="test-admin",
        public_base_url="http://testserver",
        execution_mode="dry_run",
        merchant_email="merchant@example.com",
        channel16688_restock_rules_json=json.dumps(
            [
                {"sku_key": "gpt_plus_ggpay", "goods_no": "G81569337", "enabled": True, "min_stock": 5, "target_stock": 20, "max_push": 15},
                {"sku_key": "codex_api_10m", "goods_no": "G_FAIL", "enabled": True, "min_stock": 5, "target_stock": 20, "max_push": 15},
            ]
        ),
    )
    canboso = DryRunCanboso(initial_balance=1000)
    app = create_app(settings, canboso=canboso, channel=PartialFail16688(), mailer=Mailer(settings))
    c = TestClient(app)

    # 1. All 10 ChatGPT/Codex SKUs seeded with default goods_no, and seed_skus preserves non-empty custom goods_no
    all_skus = app.state.ledger.get_all_skus()
    for sku_key, expected_goods_no in EXPECTED_TEN_GOODS_NO.items():
        assert SKUS[sku_key]["goods_no"] == expected_goods_no
        assert all_skus[sku_key]["goods_no"] == expected_goods_no

    with app.state.ledger.transaction(immediate=True) as conn:
        conn.execute("UPDATE sku_settings SET goods_no=? WHERE sku_key=?", ("G_CUSTOM_1", "gpt_plus_ggpay"))
        conn.execute("UPDATE sku_settings SET goods_no=? WHERE sku_key=?", ("", "codex_api_10m"))
    app.state.ledger.seed_skus(SKUS)
    assert app.state.ledger.get_sku("gpt_plus_ggpay")["goods_no"] == "G_CUSTOM_1"
    assert app.state.ledger.get_sku("codex_api_10m")["goods_no"] == "G92798949"

    # 2. Single issue: 16688 passes through explicit goods_no; ldxp does NOT write goods_no; agent works + neutral copy
    i_16688 = c.post(
        "/api/v1/admin/codes/issue",
        headers=ADMIN_HEADERS,
        json={"sku_key": "codex_api_10m", "channel": "16688", "goods_no": "G_SINGLE_888"},
    )
    assert i_16688.status_code == 201
    assert i_16688.json()["item"]["goods_no"] == "G_SINGLE_888"
    assert "旺旺" not in i_16688.json()["wangwang_message"]

    i_ldxp = c.post(
        "/api/v1/admin/codes/issue",
        headers=ADMIN_HEADERS,
        json={"sku_key": "codex_api_10m", "channel": "ldxp", "goods_no": "G_SHOULD_IGNORE"},
    )
    assert i_ldxp.status_code == 201
    assert i_ldxp.json()["item"]["goods_no"] is None
    assert "旺旺" not in i_ldxp.json()["wangwang_message"]

    i_agent = c.post(
        "/api/v1/admin/codes/issue",
        headers=ADMIN_HEADERS,
        json={"sku_key": "gpt_business_slot_1m", "channel": "agent", "external_order_id": "AGT-MANUAL-1"},
    )
    assert i_agent.status_code == 201
    assert "旺旺" not in i_agent.json()["wangwang_message"]
    assert "不用在聊天窗口发邮箱" in i_agent.json()["wangwang_message"]

    # 3. Copy channel adaptation (taobao keeps 旺旺; non-taobao removes 旺旺; custom tip appended)
    tb_msg = format_delivery_message("ChatGPT Plus", "slot", "CODE-1", "http://test/r/CODE-1", sku_key="ultra_shared_slot", channel="taobao")
    assert "不用在旺旺发邮箱" in tb_msg
    non_tb_msg = format_delivery_message(
        "ChatGPT Plus",
        "slot",
        "CODE-1",
        "http://test/r/CODE-1",
        sku_key="ultra_shared_slot",
        channel="agent",
        custom_aftersales_tip="微信 kf123",
    )
    assert "旺旺" not in non_tb_msg
    assert "不用在聊天窗口发邮箱" in non_tb_msg
    assert "售后支持：微信 kf123" in non_tb_msg

    # 4. Batch issue with agent channel + GET /api/v1/admin/batches + GET /api/v1/admin/codes?batch_id=...
    b_agent = c.post(
        "/api/v1/admin/codes/batch",
        headers=ADMIN_HEADERS,
        json={"sku_key": "codex_api_10m", "channel": "agent", "count": 3, "batch_label": "代理预留批次"},
    )
    assert b_agent.status_code == 201, b_agent.text
    batch_id = b_agent.json()["batch_id"]
    batch_codes = b_agent.json()["codes"]

    batches_resp = c.get("/api/v1/admin/batches", headers=ADMIN_HEADERS, params={"channel": "agent"})
    assert batches_resp.status_code == 200
    b_items = batches_resp.json()["items"]
    assert len(b_items) == 1
    assert b_items[0]["batch_id"] == batch_id
    assert b_items[0]["count"] == 3
    assert b_items[0]["unused_count"] == 3
    assert b_items[0]["completed_count"] == 0
    assert b_items[0]["revoked_count"] == 0

    codes_in_batch = c.get("/api/v1/admin/codes", headers=ADMIN_HEADERS, params={"batch_id": batch_id})
    assert codes_in_batch.status_code == 200
    assert codes_in_batch.json()["total"] == 3
    assert {item["code"] for item in codes_in_batch.json()["items"]} == set(batch_codes)
    assert all(item["batch_id"] == batch_id for item in codes_in_batch.json()["items"])

    # Overview sku_status includes agent counters + reconciliation export supports channel=agent
    ov = c.get("/api/v1/admin/overview", headers=ADMIN_HEADERS)
    assert ov.status_code == 200
    codex_status = next(item for item in ov.json()["skus"] if item["sku_key"] == "codex_api_10m")
    assert codex_status["unused_codes_agent"] == 3
    assert codex_status["in_stock_codes_agent"] == 3

    redeem_one = c.post(
        f"/api/v1/public/codes/{batch_codes[0]}/redeem",
        json={"buyer_email": "recon@example.com", "preflight_confirmed": True},
    )
    assert redeem_one.status_code == 200, redeem_one.text
    recon = c.get(
        "/api/v1/admin/reconciliation-export",
        headers=ADMIN_HEADERS,
        params={"channel": "agent", "format": "json"},
    )
    assert recon.status_code == 200
    assert recon.json()["count"] == 1
    assert recon.json()["items"][0]["code"] == batch_codes[0]
    assert recon.json()["items"][0]["channel"] == "agent"

    # 5. confirm_channel16688_batch_import clears all 4 pending remarks
    pending_remarks = [
        "16688 导入超时待核对库存(batch=BATCH-TEST-CLEAN)",
        "16688 导入结果待核对库存(batch=BATCH-TEST-CLEAN)",
        "16688 导入待核对库存(batch=BATCH-TEST-CLEAN)",
        "16688 浏览器导入待确认(batch=BATCH-TEST-CLEAN)",
    ]
    inserted_codes = []
    ts = now_iso()
    with app.state.ledger.transaction(immediate=True) as conn:
        conn.execute(
            """INSERT INTO batches(batch_id, sku_key, channel, goods_no, batch_label, count, created_at)
               VALUES(?,?,?,?,?,?,?)""",
            ("BATCH-TEST-CLEAN", "codex_api_10m", "16688", "G92798949", "待核对清理验证", 4, ts),
        )
    for idx, remark in enumerate(pending_remarks):
        code = f"CX10-PEND{idx:04d}"
        app.state.ledger.insert_code(
            {
                "code": code,
                "sku_key": "codex_api_10m",
                "channel": "16688",
                "batch_id": "BATCH-TEST-CLEAN",
                "goods_no": "G92798949",
                "external_order_id": "",
                "remark": remark,
                "status": "unused",
                "created_at": ts,
                "updated_at": ts,
            }
        )
        inserted_codes.append(code)
    confirm_resp = c.post("/api/v1/admin/channel16688/batches/BATCH-TEST-CLEAN/confirm-import", headers=ADMIN_HEADERS)
    assert confirm_resp.status_code == 200, confirm_resp.text
    assert confirm_resp.json()["unused_count"] == 4
    for code in inserted_codes:
        assert app.state.ledger.get_code(code)["remark"] == ""

    # 6. get_channel16688_stock isolates per-rule errors (HTTP 200, not 503) & attaches upstream cache fields
    stock_resp = c.get("/api/v1/admin/channel16688/stock", headers=ADMIN_HEADERS)
    assert stock_resp.status_code == 200, stock_resp.text
    stock_items = {item["sku_key"]: item for item in stock_resp.json()["items"]}
    good_item = stock_items["gpt_plus_ggpay"]
    bad_item = stock_items["codex_api_10m"]
    assert good_item["stock_found"] is True
    assert good_item["current_qty"] == 12
    assert good_item["error"] is None
    assert good_item["upstream_available"] == 10
    assert good_item["upstream_price_usd"] == 5.32
    assert good_item["max_cost_usd"] is not None
    assert bad_item["stock_found"] is False
    assert bad_item["error"] and "下架" in bad_item["error"]
    assert bad_item["upstream_available"] == 200
    assert bad_item["upstream_price_usd"] == 1.71
    assert bad_item["max_cost_usd"] is not None


def test_agent_security_hardening_and_buyer_redeem_e2e(tmp_path: Path):
    settings = Settings(
        execution_mode="dry_run",
        db_path=str(tmp_path / "hardening.sqlite3"),
        storage_dir=str(tmp_path / "private"),
        public_base_url="https://redeem.example.com",
        admin_token="test-admin",
        agent_master_secret="independent-agent-secret-v1",
    )
    canboso = DryRunCanboso()
    gpt_plus_pid = SKUS["gpt_plus_ggpay"]["product_id"]
    canboso.products[gpt_plus_pid]["availability"]["available"] = 5
    app = create_app(settings=settings, canboso=canboso, mailer=Mailer(settings))
    c = TestClient(app)

    # P0-2: Admin internal note stays visible to admin, NEVER exposed to agent endpoints
    created = _create_agent(c, "hardened_agent", note="INTERNAL_SECRET_RISK_NOTE")
    agent_id = created["agent"]["agent_id"]
    assert created["agent"]["note"] == "INTERNAL_SECRET_RISK_NOTE"
    assert _recharge_agent(c, agent_id, 500.0, "REF-HARD-1").status_code == 200

    login_resp = c.post(
        "/api/v1/agent/auth/login",
        json={"username": "hardened_agent", "password": created["credentials"]["password"]},
    )
    assert login_resp.status_code == 200
    assert "note" not in login_resp.json()["agent"]
    agent_headers = {"Authorization": f"Bearer {login_resp.json()['token']}"}

    me_resp = c.get("/api/v1/agent/me", headers=agent_headers)
    assert me_resp.status_code == 200
    assert "note" not in me_resp.json()["agent"]

    patch_resp = c.patch("/api/v1/agent/me/settings", headers=agent_headers, json={"contact": "tg:@hardened"})
    assert patch_resp.status_code == 200
    assert "note" not in patch_resp.json()["agent"]

    rot_resp = c.post("/api/v1/agent/me/rotate-api-keys", headers=agent_headers)
    assert rot_resp.status_code == 200
    assert "note" not in rot_resp.json()["agent"]
    api_key = rot_resp.json()["api_key"]
    api_secret = rot_resp.json()["api_secret"]

    # P1-1: Back-to-back orders deduct pending agent codes against upstream_avail (5) - min_reserve (2) = 3 max
    ord1 = c.post(
        "/api/v1/agent/orders",
        headers=agent_headers,
        json={"sku_key": "gpt_plus_ggpay", "quantity": 3, "external_order_id": "OV-1"},
    )
    assert ord1.status_code == 201, ord1.text
    ord1_codes = ord1.json()["order"]["codes"]
    ord1_id = ord1.json()["order"]["agent_order_id"]

    # Second order must be blocked (3 pending + 1 requested + 2 reserve = 6 > 5)
    ord2 = c.post(
        "/api/v1/agent/orders",
        headers=agent_headers,
        json={"sku_key": "gpt_plus_ggpay", "quantity": 1, "external_order_id": "OV-2"},
    )
    assert ord2.status_code == 409
    assert ord2.json()["error_code"] == "UPSTREAM_STOCK_LOW"

    # Catalog reflects out_of_stock after pending deduction
    cat_items = {it["sku_key"]: it for it in c.get("/api/v1/agent/catalog", headers=agent_headers).json()["items"]}
    assert cat_items["gpt_plus_ggpay"]["can_order"] is False
    assert cat_items["gpt_plus_ggpay"]["stock_state"] == "out_of_stock"

    # P1-2: Idempotent replay with mismatched sku_key or quantity returns 409 IDEMPOTENCY_CONFLICT
    conflict_sku = c.post(
        "/api/v1/agent/orders",
        headers=agent_headers,
        json={"sku_key": "gpt_plus_apple", "quantity": 3, "external_order_id": "OV-1"},
    )
    assert conflict_sku.status_code == 409
    assert conflict_sku.json()["error_code"] == "IDEMPOTENCY_CONFLICT"

    conflict_qty = c.post(
        "/api/v1/agent/orders",
        headers=agent_headers,
        json={"sku_key": "gpt_plus_ggpay", "quantity": 1, "external_order_id": "OV-1"},
    )
    assert conflict_qty.status_code == 409
    assert conflict_qty.json()["error_code"] == "IDEMPOTENCY_CONFLICT"

    # Refund 1 unused code releases capacity so 1 new order succeeds
    ref_resp = c.post(
        f"/api/v1/agent/orders/{ord1_id}/refund-unused",
        headers=agent_headers,
        json={"codes": [ord1_codes[0]]},
    )
    assert ref_resp.status_code == 200
    ord3 = c.post(
        "/api/v1/agent/orders",
        headers=agent_headers,
        json={"sku_key": "gpt_plus_ggpay", "quantity": 1, "external_order_id": "OV-3"},
    )
    assert ord3.status_code == 201, ord3.text

    # P1-3: Huge monetary values rejected cleanly with 422 (never SQLite OverflowError 500)
    huge_fen = c.post(
        f"/api/v1/admin/agents/{agent_id}/wallet-adjust",
        headers=ADMIN_HEADERS,
        json={"entry_type": "recharge", "amount_fen": 10**20, "ref_no": "REF-HUGE-1"},
    )
    assert huge_fen.status_code == 422

    huge_yuan = c.post(
        f"/api/v1/admin/agents/{agent_id}/wallet-adjust",
        headers=ADMIN_HEADERS,
        json={"entry_type": "recharge", "amount_yuan": 1e20, "ref_no": "REF-HUGE-2"},
    )
    assert huge_yuan.status_code == 422

    huge_price = c.put(
        "/api/v1/admin/agents/pricing",
        headers=ADMIN_HEADERS,
        json={"items": [{"sku_key": "codex_api_10m", "default_price_fen": 10**20}]},
    )
    assert huge_price.status_code == 422

    # P1-4: Rotating admin_token does NOT break api_secret_enc when agent_master_secret is set
    assert c.patch(
        f"/api/v1/admin/agents/{agent_id}",
        headers=ADMIN_HEADERS,
        json={"require_api_signature": True},
    ).status_code == 200
    app.state.settings.admin_token = "rotated-completely-different-admin-token"
    now_ts = str(int(time.time()))
    empty_sha = hashlib.sha256(b"").hexdigest()
    sig = hmac.new(
        api_secret.encode("utf-8"),
        f"{now_ts}\nGET\n/api/v1/partner/balance\n{empty_sha}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    bal_after_rotate = c.get(
        "/api/v1/partner/balance",
        headers={"X-Api-Key": api_key, "X-Timestamp": now_ts, "X-Signature": sig},
    )
    assert bal_after_rotate.status_code == 200, bal_after_rotate.text
    app.state.settings.admin_token = "test-admin"

    # Buyer E2E: channel="agent" code redeems cleanly with preflight_confirmed=True without 16688 verification
    codex_ord = c.post(
        "/api/v1/agent/orders",
        headers=agent_headers,
        json={"sku_key": "codex_api_10m", "quantity": 1, "external_order_id": "OV-REDEEM-1"},
    )
    assert codex_ord.status_code == 201
    codex_code = codex_ord.json()["order"]["codes"][0]
    redeem_resp = c.post(
        f"/api/v1/public/codes/{codex_code}/redeem",
        json={"preflight_confirmed": True},
    )
    assert redeem_resp.status_code == 200, redeem_resp.text
    assert redeem_resp.json()["status"] == "completed"

    # P1-1 cold-start in live mode: empty cache + failing upstream refuses agent order with 503
    class _FailingUpstream:
        def list_products(self, force_refresh: bool = False):
            raise UpstreamError(503, "upstream unreachable")

    live_settings = Settings(
        execution_mode="live",
        db_path=str(tmp_path / "live_cold.sqlite3"),
        storage_dir=str(tmp_path / "live_private"),
        public_base_url="https://redeem.example.com",
        admin_token="test-admin",
        agent_master_secret="live-agent-secret-xyz",
    )
    live_app = create_app(settings=live_settings, canboso=_FailingUpstream(), mailer=Mailer(live_settings))
    live_c = TestClient(live_app)
    live_agent = _create_agent(live_c, "live_agent_cold")
    assert _recharge_agent(live_c, live_agent["agent"]["agent_id"], 200.0, "REF-LIVE-1").status_code == 200
    live_tok = _login_agent(live_c, "live_agent_cold", live_agent["credentials"]["password"])
    live_cat = live_c.get("/api/v1/agent/catalog", headers={"Authorization": f"Bearer {live_tok}"})
    assert live_cat.status_code == 200
    assert all(item["can_order"] is False for item in live_cat.json()["items"])
    live_ord = live_c.post(
        "/api/v1/agent/orders",
        headers={"Authorization": f"Bearer {live_tok}"},
        json={"sku_key": "codex_api_10m", "quantity": 1, "external_order_id": "LIVE-COLD-1"},
    )
    assert live_ord.status_code == 503
    assert live_ord.json()["error_code"] == "UPSTREAM_STOCK_UNAVAILABLE"

    # P1-4: live mode refuses hardcoded dev fallback when both agent_master_secret and admin_token are default/empty
    bad_live_settings = Settings(
        execution_mode="live",
        db_path=str(tmp_path / "bad_live.sqlite3"),
        storage_dir=str(tmp_path / "bad_live_private"),
        admin_token="change-me",
        agent_master_secret="",
    )
    try:
        create_app(settings=bad_live_settings, canboso=_FailingUpstream(), mailer=Mailer(bad_live_settings))
        raise AssertionError("Expected ValueError when live admin_token is default 'change-me'")
    except ValueError as exc:
        assert "admin_token" in str(exc)


def _sign_partner_request(api_secret: str, method: str, path: str, raw_body: bytes, ts: str) -> str:
    body_sha = hashlib.sha256(raw_body).hexdigest()
    signing_str = f"{ts}\n{method.upper()}\n{path}\n{body_sha}"
    return hmac.new(api_secret.encode("utf-8"), signing_str.encode("utf-8"), hashlib.sha256).hexdigest()


def test_upstream_cache_ttl_expiry_and_cross_channel_anti_oversell(tmp_path: Path):
    codex_product_id = SKUS["codex_api_10m"]["product_id"]

    class _LiveCachingCanboso:
        def __init__(self):
            self.products_cache_ttl_seconds = 60.0
            self._products_lock = threading.Lock()
            self._products_cache = None
            self.list_calls = 0
            self.current_available = 10
            self.current_price_usd = 1.50

        def list_products(self, force_refresh: bool = False):
            if self.products_cache_ttl_seconds > 0 and not force_refresh:
                now = time.monotonic()
                with self._products_lock:
                    if self._products_cache is not None:
                        cached_at, cached_data = self._products_cache
                        if now - cached_at < self.products_cache_ttl_seconds:
                            return cached_data
            self.list_calls += 1
            data = {
                "products": [
                    {
                        "productId": codex_product_id,
                        "name": "Codex API 10M",
                        "productType": "account",
                        "price": {"amount": self.current_price_usd, "currency": "USD"},
                        "availability": {"available": self.current_available},
                    }
                ]
            }
            with self._products_lock:
                self._products_cache = (time.monotonic(), data)
            return data

    canboso = _LiveCachingCanboso()
    live_settings = Settings(
        execution_mode="live",
        db_path=str(tmp_path / "ttl_oversell.sqlite3"),
        storage_dir=str(tmp_path / "ttl_private"),
        public_base_url="https://redeem.example.com",
        admin_token="test-admin",
        agent_master_secret="ttl-test-master-secret",
    )
    app = create_app(settings=live_settings, canboso=canboso, mailer=Mailer(live_settings))
    c = TestClient(app)
    svc = app.state.service

    # Seed initial fresh cache
    canboso.list_products()
    assert canboso.list_calls == 1
    assert codex_product_id in svc.get_cached_upstream_catalog()

    # Expire cache timestamp beyond 60s TTL -> default read returns {}, allow_stale=True still reads old cache
    stale_payload = canboso._products_cache[1]
    canboso._products_cache = (time.monotonic() - 120.0, stale_payload)
    assert svc.get_cached_upstream_catalog() == {}
    stale_map = svc.get_cached_upstream_catalog(allow_stale=True)
    assert codex_product_id in stale_map
    assert stale_map[codex_product_id]["availability"]["available"] == 10

    # Prepare agent and set min_upstream_reserve=2 for deterministic calculation
    created = _create_agent(c, "ttl_agent")
    agent_id = created["agent"]["agent_id"]
    assert _recharge_agent(c, agent_id, 500.0, "REF-TTL-1").status_code == 200
    tok = _login_agent(c, "ttl_agent", created["credentials"]["password"])
    agent_headers = {"Authorization": f"Bearer {tok}"}
    assert (
        c.put(
            "/api/v1/admin/agents/pricing",
            headers=ADMIN_HEADERS,
            json={
                "items": [
                    {
                        "sku_key": "codex_api_10m",
                        "default_price_fen": 1680,
                        "agent_enabled": True,
                        "min_upstream_reserve": 2,
                    }
                ]
            },
        ).status_code
        == 200
    )

    # When upstream changes and cache is expired, agent catalog triggers list_products() refresh
    canboso.current_available = 12
    cat_resp = c.get("/api/v1/agent/catalog", headers=agent_headers)
    assert cat_resp.status_code == 200, cat_resp.text
    assert canboso.list_calls == 2
    codex_item = next(item for item in cat_resp.json()["items"] if item["sku_key"] == "codex_api_10m")
    assert codex_item["stock_state"] == "in_stock"
    assert codex_item["can_order"] is True

    # Insert mixed-channel codes into DB:
    # - 3 unsold self-op warehouse codes (channel='16688'/'direct', status='unused', external_order_id='') -> NOT deducted
    # - 2 dispatched taobao unused codes (external_order_id <> '') -> DEDUCTED
    # - 1 direct purchasing code -> DEDUCTED
    # - 1 agent unused code -> DEDUCTED
    # - 1 completed & 1 revoked -> NOT deducted
    ts = now_iso()
    with app.state.ledger.transaction(immediate=True) as conn:
        rows = [
            ("CX10-SELF-1", "16688", "", "unused"),
            ("CX10-SELF-2", "16688", "   ", "unused"),
            ("CX10-SELF-3", "direct", "", "unused"),
            ("CX10-TB-1", "taobao", "TB-ORD-1", "unused"),
            ("CX10-TB-2", "taobao", "TB-ORD-2", "unused"),
            ("CX10-PUR-1", "direct", "", "purchasing"),
            ("CX10-AGT-1", "agent", "AGT-EXT-1", "unused"),
            ("CX10-DONE-1", "taobao", "TB-DONE-1", "completed"),
            ("CX10-REV-1", "agent", "AGT-REV-1", "revoked"),
        ]
        for code_val, ch, ext_id, st in rows:
            conn.execute(
                """INSERT INTO codes (code, sku_key, channel, external_order_id, status, created_at, updated_at)
                   VALUES (?, 'codex_api_10m', ?, ?, ?, ?, ?)""",
                (code_val, ch, ext_id, st, ts, ts),
            )

    # Expire cache again and set upstream available to 10; pending = 2 + 1 + 1 = 4; reserve = 2 => max orderable = 4
    canboso.current_available = 10
    canboso._products_cache = (time.monotonic() - 120.0, canboso._products_cache[1])

    cat_resp2 = c.get("/api/v1/agent/catalog", headers=agent_headers)
    assert cat_resp2.status_code == 200
    assert canboso.list_calls == 3
    codex_item2 = next(item for item in cat_resp2.json()["items"] if item["sku_key"] == "codex_api_10m")
    assert codex_item2["stock_state"] == "low_stock"
    assert codex_item2["can_order"] is True

    # Ordering 5 fails with 409 UPSTREAM_STOCK_LOW; ordering 4 succeeds (proving unsold 16688 codes were not deducted)
    too_many = c.post(
        "/api/v1/agent/orders",
        headers=agent_headers,
        json={"sku_key": "codex_api_10m", "quantity": 5, "external_order_id": "OV-CROSS-5"},
    )
    assert too_many.status_code == 409
    assert too_many.json()["error_code"] == "UPSTREAM_STOCK_LOW"

    exact_ok = c.post(
        "/api/v1/agent/orders",
        headers=agent_headers,
        json={"sku_key": "codex_api_10m", "quantity": 4, "external_order_id": "OV-CROSS-4"},
    )
    assert exact_ok.status_code == 201, exact_ok.text
    assert len(exact_ok.json()["order"]["codes"]) == 4

    # After ordering 4, effective_avail = 10 - 8 = 2 < 1 + reserve(2) -> catalog shows out_of_stock
    cat_resp3 = c.get("/api/v1/agent/catalog", headers=agent_headers)
    assert cat_resp3.status_code == 200
    codex_item3 = next(item for item in cat_resp3.json()["items"] if item["sku_key"] == "codex_api_10m")
    assert codex_item3["stock_state"] == "out_of_stock"
    assert codex_item3["can_order"] is False


def test_cost_guard_price_inversion_override_profit_and_admin_summary(components):
    app, _, canboso, _, _ = components
    c = TestClient(app)
    codex_product_id = SKUS["codex_api_10m"]["product_id"]

    # Set predictable upstream price ($1.50) and fx_rate (7.35 -> est_cost_fen = 1103)
    canboso.products[codex_product_id]["price"]["amount"] = 1.50
    assert (
        c.put(
            "/api/v1/admin/agents/pricing",
            headers=ADMIN_HEADERS,
            json={"fx_rate": 7.35},
        ).status_code
        == 200
    )

    # Admin summary new fields before & after configuring recharge guide and creating an inverted default price
    sum_initial = c.get("/api/v1/admin/agents/summary", headers=ADMIN_HEADERS)
    assert sum_initial.status_code == 200
    assert sum_initial.json()["recharge_guide_configured"] is False
    assert sum_initial.json()["inverted_enabled_count"] == 0

    assert (
        c.put(
            "/api/v1/admin/agents/pricing",
            headers=ADMIN_HEADERS,
            json={
                "recharge_guide": "请转账至对公支付宝并联系管理员核销",
                "items": [{"sku_key": "codex_api_10m", "default_price_fen": 900, "agent_enabled": True}],
            },
        ).status_code
        == 200
    )
    sum_inverted = c.get("/api/v1/admin/agents/summary", headers=ADMIN_HEADERS)
    assert sum_inverted.status_code == 200
    assert sum_inverted.json()["recharge_guide_configured"] is True
    assert sum_inverted.json()["inverted_enabled_count"] == 1

    # Break-even boundary (price == est_cost_fen == 1103): strictly `<` means NOT inverted across pricing & summary
    assert (
        c.put(
            "/api/v1/admin/agents/pricing",
            headers=ADMIN_HEADERS,
            json={"items": [{"sku_key": "codex_api_10m", "default_price_fen": 1103, "agent_enabled": True}]},
        ).status_code
        == 200
    )
    pricing_even = c.get("/api/v1/admin/agents/pricing", headers=ADMIN_HEADERS)
    assert pricing_even.status_code == 200
    codex_even = next(item for item in pricing_even.json()["items"] if item["sku_key"] == "codex_api_10m")
    assert codex_even["est_cost_fen"] == 1103
    assert codex_even["is_inverted"] is False
    assert c.get("/api/v1/admin/agents/summary", headers=ADMIN_HEADERS).json()["inverted_enabled_count"] == 0

    # Restore global default price to healthy 1680 fen
    assert (
        c.put(
            "/api/v1/admin/agents/pricing",
            headers=ADMIN_HEADERS,
            json={"items": [{"sku_key": "codex_api_10m", "default_price_fen": 1680, "agent_enabled": True}]},
        ).status_code
        == 200
    )
    assert c.get("/api/v1/admin/agents/summary", headers=ADMIN_HEADERS).json()["inverted_enabled_count"] == 0

    # Agent override price below cost -> override endpoint exposes est_cost_fen / est_profit_fen / is_inverted
    created = _create_agent(c, "cost_guard_agent")
    agent_id = created["agent"]["agent_id"]
    api_key = created["credentials"]["api_key"]
    assert _recharge_agent(c, agent_id, 500.0, "REF-CG-1").status_code == 200
    tok = _login_agent(c, "cost_guard_agent", created["credentials"]["password"])
    agent_headers = {"Authorization": f"Bearer {tok}"}

    assert (
        c.put(
            f"/api/v1/admin/agents/{agent_id}/prices",
            headers=ADMIN_HEADERS,
            json={"items": [{"sku_key": "codex_api_10m", "override_price_fen": 900, "enabled": True}]},
        ).status_code
        == 200
    )
    ov_resp = c.get(f"/api/v1/admin/agents/{agent_id}/prices", headers=ADMIN_HEADERS)
    assert ov_resp.status_code == 200
    ov_codex = next(item for item in ov_resp.json()["items"] if item["sku_key"] == "codex_api_10m")
    assert ov_codex["est_cost_fen"] == 1103
    assert ov_codex["est_profit_fen"] == -203
    assert ov_codex["is_inverted"] is True

    # Inverted price blocked with 409 PRICE_INVERTED (both real order and partner dry_run), wallet untouched
    inv_ord = c.post(
        "/api/v1/agent/orders",
        headers=agent_headers,
        json={"sku_key": "codex_api_10m", "quantity": 1, "external_order_id": "CG-INV-1"},
    )
    assert inv_ord.status_code == 409
    assert inv_ord.json()["error_code"] == "PRICE_INVERTED"
    assert "$" not in inv_ord.text
    assert "1.50" not in inv_ord.text
    assert "11.03" not in inv_ord.text
    assert "9.00" not in inv_ord.text

    inv_dry = c.post(
        "/api/v1/partner/orders",
        headers={"X-Api-Key": api_key},
        json={"sku_key": "codex_api_10m", "quantity": 1, "dry_run": True},
    )
    assert inv_dry.status_code == 409
    assert inv_dry.json()["error_code"] == "PRICE_INVERTED"
    assert "$" not in inv_dry.text
    assert "11.03" not in inv_dry.text
    assert c.get("/api/v1/agent/me", headers=agent_headers).json()["agent"]["balance_fen"] == 50000

    # Break-even override (1103 == est_cost_fen) is NOT inverted and passes cost guard
    assert (
        c.put(
            f"/api/v1/admin/agents/{agent_id}/prices",
            headers=ADMIN_HEADERS,
            json={"items": [{"sku_key": "codex_api_10m", "override_price_fen": 1103, "enabled": True}]},
        ).status_code
        == 200
    )
    ov_even = next(
        item
        for item in c.get(f"/api/v1/admin/agents/{agent_id}/prices", headers=ADMIN_HEADERS).json()["items"]
        if item["sku_key"] == "codex_api_10m"
    )
    assert ov_even["is_inverted"] is False
    even_dry = c.post(
        "/api/v1/partner/orders",
        headers={"X-Api-Key": api_key},
        json={"sku_key": "codex_api_10m", "quantity": 1, "dry_run": True},
    )
    assert even_dry.status_code == 200, even_dry.text

    # Upstream cost above max_cost_usd -> 409 UPSTREAM_COST_EXCEEDED even when agent price > est_cost_fen
    max_cost = float(SKUS["codex_api_10m"]["max_cost_usd"])
    canboso.products[codex_product_id]["price"]["amount"] = max_cost + 1.0
    assert (
        c.put(
            f"/api/v1/admin/agents/{agent_id}/prices",
            headers=ADMIN_HEADERS,
            json={"items": [{"sku_key": "codex_api_10m", "override_price_fen": 9900, "enabled": True}]},
        ).status_code
        == 200
    )
    cap_ord = c.post(
        "/api/v1/agent/orders",
        headers=agent_headers,
        json={"sku_key": "codex_api_10m", "quantity": 1, "external_order_id": "CG-CAP-1"},
    )
    assert cap_ord.status_code == 409
    assert cap_ord.json()["error_code"] == "UPSTREAM_COST_EXCEEDED"
    assert "$" not in cap_ord.text
    assert f"{max_cost:.2f}" not in cap_ord.text
    assert f"{max_cost + 1.0:.2f}" not in cap_ord.text
    assert c.get("/api/v1/agent/me", headers=agent_headers).json()["agent"]["balance_fen"] == 50000


def test_partner_signature_downgrade_query_tamper_and_replay_protection(components):
    app, _, _, _, _ = components
    c = TestClient(app)

    created = _create_agent(c, "sig_hardening_agent")
    agent_id = created["agent"]["agent_id"]
    api_key = created["credentials"]["api_key"]
    api_secret = created["credentials"]["api_secret"]
    assert _recharge_agent(c, agent_id, 500.0, "REF-SIG-1").status_code == 200
    tok = _login_agent(c, "sig_hardening_agent", created["credentials"]["password"])
    agent_headers = {"Authorization": f"Bearer {tok}"}

    # Self-service: False -> True is allowed
    enable_resp = c.patch(
        "/api/v1/agent/me/settings",
        headers=agent_headers,
        json={"require_api_signature": True},
    )
    assert enable_resp.status_code == 200
    assert enable_resp.json()["agent"]["require_api_signature"] is True

    # Self-service: True -> False is forbidden (403)
    downgrade_resp = c.patch(
        "/api/v1/agent/me/settings",
        headers=agent_headers,
        json={"require_api_signature": False},
    )
    assert downgrade_resp.status_code == 403
    assert downgrade_resp.json()["error_code"] == "SIGNATURE_DOWNGRADE_FORBIDDEN"

    # Admin CAN turn it off and back on
    assert (
        c.patch(
            f"/api/v1/admin/agents/{agent_id}",
            headers=ADMIN_HEADERS,
            json={"require_api_signature": False},
        ).status_code
        == 200
    )
    assert (
        c.patch(
            f"/api/v1/admin/agents/{agent_id}",
            headers=ADMIN_HEADERS,
            json={"require_api_signature": True},
        ).status_code
        == 200
    )

    # X-Signature POST /api/v1/partner/orders ignores URL query overrides/injections
    now_ts = str(int(time.time()))
    order_body = json.dumps({"sku_key": "codex_api_10m", "external_order_id": "SIG-QUERY-1"}).encode("utf-8")
    order_sig = _sign_partner_request(api_secret, "POST", "/api/v1/partner/orders", order_body, now_ts)
    tampered_order = c.post(
        "/api/v1/partner/orders?quantity=5&sku_key=gpt_pro_100&dry_run=true",
        content=order_body,
        headers={
            "Content-Type": "application/json",
            "X-Api-Key": api_key,
            "X-Timestamp": now_ts,
            "X-Signature": order_sig,
        },
    )
    assert tampered_order.status_code == 201, tampered_order.text
    ord_data = tampered_order.json()["order"]
    assert ord_data["sku_key"] == "codex_api_10m"
    assert ord_data["quantity"] == 1
    assert len(ord_data["codes"]) == 1

    # X-Signature POST /api/v1/partner/adapters/agiso-custom ignores URL query injections
    agiso_body = json.dumps({"productCode": "codex_api_10m", "orderId": "AG-QUERY-1"}).encode("utf-8")
    agiso_sig = _sign_partner_request(api_secret, "POST", "/api/v1/partner/adapters/agiso-custom", agiso_body, now_ts)
    tampered_agiso = c.post(
        "/api/v1/partner/adapters/agiso-custom?num=8&productCode=gpt_pro_100&dryRun=true",
        content=agiso_body,
        headers={
            "Content-Type": "application/json",
            "X-Api-Key": api_key,
            "X-Timestamp": now_ts,
            "X-Signature": agiso_sig,
        },
    )
    assert tampered_agiso.status_code == 200, tampered_agiso.text
    assert len(tampered_agiso.json()["data"]["cards"]) == 1

    # X-Signature POST refund ignores URL query ?codes=INVALID-CODE
    refund_path = f"/api/v1/partner/orders/{ord_data['agent_order_id']}/refund-unused"
    refund_body = b"{}"
    refund_sig = _sign_partner_request(api_secret, "POST", refund_path, refund_body, now_ts)
    tampered_refund = c.post(
        f"{refund_path}?codes=NON-EXISTENT-CODE",
        content=refund_body,
        headers={
            "Content-Type": "application/json",
            "X-Api-Key": api_key,
            "X-Timestamp": now_ts,
            "X-Signature": refund_sig,
        },
    )
    assert tampered_refund.status_code == 200, tampered_refund.text
    assert len(tampered_refund.json()["refunded_codes"]) == 1

    # Replay protection for signed POST write without external_order_id -> 401 REPLAY_DETECTED
    no_ext_body = json.dumps({"sku_key": "codex_api_10m", "quantity": 1}).encode("utf-8")
    no_ext_sig = _sign_partner_request(api_secret, "POST", "/api/v1/partner/orders", no_ext_body, now_ts)
    no_ext_headers = {
        "Content-Type": "application/json",
        "X-Api-Key": api_key,
        "X-Timestamp": now_ts,
        "X-Signature": no_ext_sig,
    }
    first_call = c.post("/api/v1/partner/orders", content=no_ext_body, headers=no_ext_headers)
    assert first_call.status_code == 201, first_call.text
    replay_call = c.post("/api/v1/partner/orders", content=no_ext_body, headers=no_ext_headers)
    assert replay_call.status_code == 401
    assert replay_call.json()["error_code"] == "REPLAY_DETECTED"

    # Regression: passing ignored tid/orderId to /partner/orders CANNOT bypass replay cache
    bal_before_bypass = c.get("/api/v1/agent/me", headers=agent_headers).json()["agent"]["balance_fen"]
    bypass_body = json.dumps(
        {"sku_key": "codex_api_10m", "quantity": 1, "tid": "FAKE-TID-1", "orderId": "FAKE-OID-1"}
    ).encode("utf-8")
    bypass_sig = _sign_partner_request(api_secret, "POST", "/api/v1/partner/orders", bypass_body, now_ts)
    bypass_headers = {
        "Content-Type": "application/json",
        "X-Api-Key": api_key,
        "X-Timestamp": now_ts,
        "X-Signature": bypass_sig,
    }
    bypass_first = c.post("/api/v1/partner/orders", content=bypass_body, headers=bypass_headers)
    assert bypass_first.status_code == 201, bypass_first.text
    bal_after_first = c.get("/api/v1/agent/me", headers=agent_headers).json()["agent"]["balance_fen"]
    assert bal_after_first < bal_before_bypass
    bypass_second = c.post("/api/v1/partner/orders", content=bypass_body, headers=bypass_headers)
    assert bypass_second.status_code == 401
    assert bypass_second.json()["error_code"] == "REPLAY_DETECTED"
    assert c.get("/api/v1/agent/me", headers=agent_headers).json()["agent"]["balance_fen"] == bal_after_first

    # Signed POST write WITH external_order_id keeps idempotency (not blocked as replay)
    idem_retry = c.post(
        "/api/v1/partner/orders",
        content=order_body,
        headers={
            "Content-Type": "application/json",
            "X-Api-Key": api_key,
            "X-Timestamp": now_ts,
            "X-Signature": order_sig,
        },
    )
    assert idem_retry.status_code == 201
    assert idem_retry.json()["idempotent_replay"] is True


def test_buyer_brand_isolation_and_generic_revoke_guard(tmp_path: Path):
    settings = Settings(
        execution_mode="dry_run",
        db_path=str(tmp_path / "brand_iso.sqlite3"),
        storage_dir=str(tmp_path / "brand_private"),
        public_base_url="https://redeem.example.com",
        admin_token="test-admin",
        agent_master_secret="brand-isolation-secret",
        support_wechat="platform_self_wx_999",
        public_support_wechat="platform_promo_wx_888",
        public_shop_url="https://self-shop.example.com/buy",
    )
    app = create_app(settings=settings, canboso=DryRunCanboso(), mailer=Mailer(settings))
    c = TestClient(app)

    # Create agent with custom aftersales tip & agent without tip
    a1 = _create_agent(c, "brand_agent_tip", custom_aftersales_tip="请联系代理A专属客服 QQ123456")
    a2 = _create_agent(c, "brand_agent_notip", custom_aftersales_tip="")
    assert _recharge_agent(c, a1["agent"]["agent_id"], 500.0, "REF-BR-1").status_code == 200
    assert _recharge_agent(c, a2["agent"]["agent_id"], 500.0, "REF-BR-2").status_code == 200
    tok1 = _login_agent(c, "brand_agent_tip", a1["credentials"]["password"])
    tok2 = _login_agent(c, "brand_agent_notip", a2["credentials"]["password"])

    o1 = c.post(
        "/api/v1/agent/orders",
        headers={"Authorization": f"Bearer {tok1}"},
        json={"sku_key": "codex_api_10m", "quantity": 2, "external_order_id": "BR-ORD-1"},
    )
    assert o1.status_code == 201
    code_tip_1, code_tip_2 = o1.json()["order"]["codes"]

    o2 = c.post(
        "/api/v1/agent/orders",
        headers={"Authorization": f"Bearer {tok2}"},
        json={"sku_key": "codex_api_10m", "quantity": 1, "external_order_id": "BR-ORD-2"},
    )
    assert o2.status_code == 201
    code_notip = o2.json()["order"]["codes"][0]

    # Buyer public query hides platform support_wechat and shows agent tip / fallback
    pub_tip = c.get(f"/api/v1/public/codes/{code_tip_1}")
    assert pub_tip.status_code == 200
    assert pub_tip.json()["support_wechat"] == ""
    assert pub_tip.json()["support_hint"] == "请联系代理A专属客服 QQ123456"
    assert "platform_self_wx_999" not in pub_tip.text

    # Force agent codes into needs_manual_review & FULFILLMENT_TIMEOUT -> buyer_notice still omits platform wechat
    with app.state.ledger.transaction(immediate=True) as conn:
        conn.execute(
            "UPDATE codes SET status='needs_manual_review', last_error_code='FULFILLMENT_TIMEOUT' WHERE code=?",
            (code_tip_1,),
        )
        conn.execute(
            "UPDATE codes SET status='needs_manual_review', last_error_code='UPSTREAM_ERR' WHERE code=?",
            (code_notip,),
        )
    pub_tip_err = c.get(f"/api/v1/public/codes/{code_tip_1}")
    assert pub_tip_err.status_code == 200
    assert pub_tip_err.json()["support_wechat"] == ""
    assert "请联系代理A专属客服 QQ123456" in (pub_tip_err.json()["buyer_notice"] or "")
    assert "platform_self_wx_999" not in pub_tip_err.text

    pub_notip_err = c.get(f"/api/v1/public/codes/{code_notip}")
    assert pub_notip_err.status_code == 200
    assert pub_notip_err.json()["support_wechat"] == ""
    assert pub_notip_err.json()["support_hint"] == "如有疑问，请联系原购买店铺客服协助处理。"
    assert "如有疑问，请联系原购买店铺客服协助处理。" in (pub_notip_err.json()["buyer_notice"] or "")
    assert "platform_self_wx_999" not in pub_notip_err.text

    # Non-agent direct code keeps platform support_wechat as before
    direct_code = "CX10-DIRECT-BRAND-1"
    ts_now = now_iso()
    app.state.ledger.insert_code(
        {
            "code": direct_code,
            "sku_key": "codex_api_10m",
            "channel": "direct",
            "status": "unused",
            "created_at": ts_now,
            "updated_at": ts_now,
        }
    )
    with app.state.ledger.transaction(immediate=True) as conn:
        conn.execute("UPDATE codes SET status='needs_manual_review' WHERE code=?", (direct_code,))
    pub_direct = c.get(f"/api/v1/public/codes/{direct_code}")
    assert pub_direct.status_code == 200
    assert pub_direct.json()["support_wechat"] == "platform_self_wx_999"
    assert "platform_self_wx_999" in (pub_direct.json()["buyer_notice"] or "")

    # Buyer retention/upgrade email copy for channel='agent' strips self-op shop URL & self-op wechat
    svc = app.state.service
    agent_renewal = svc._build_renewal_copy(code_tip_1, 3, "2027-01-01T00:00:00+08:00", channel="agent")
    assert "请联系代理A专属客服 QQ123456" in agent_renewal
    assert "self-shop.example.com" not in agent_renewal
    assert "platform_promo_wx_888" not in agent_renewal

    agent_upgrade = svc._build_upgrade_copy(channel="agent", code=code_notip)
    assert "原购买店铺客服" in agent_upgrade
    assert "self-shop.example.com" not in agent_upgrade
    assert "platform_promo_wx_888" not in agent_upgrade

    # Fallback channel lookup when caller passes code without explicit channel, plus send_retention_reminder E2E
    assert "self-shop.example.com" not in svc._build_renewal_copy(code_tip_1, 3, "2027-01-01T00:00:00+08:00")
    assert "platform_promo_wx_888" not in svc._build_upgrade_copy(code=code_notip)

    sent_mails: list[tuple[str, str, str]] = []
    orig_send = svc.mailer.send
    svc.mailer.send = lambda subject, body, attachment=None, to_email=None: sent_mails.append((subject, body, str(to_email or "")))
    try:
        with app.state.ledger.transaction(immediate=True) as conn:
            conn.execute(
                "UPDATE codes SET sku_key='ultra_shared_slot', status='completed', buyer_email='buyer_agent_shared@example.com' WHERE code=?",
                (code_notip,),
            )
            conn.execute(
                "UPDATE codes SET sku_key='ultra_exclusive_admin', status='completed', buyer_email='buyer_agent_excl@example.com' WHERE code=?",
                (code_tip_1,),
            )
        candidates = svc.retention_candidates()
        shared_cand = next(x for x in candidates["shared_upgrade_targets"] if x["latest_code"] == code_notip)
        assert "self-shop.example.com" not in shared_cand["copy_text"]
        assert "platform_promo_wx_888" not in shared_cand["copy_text"]
        excl_cand = next(x for x in candidates["exclusive_renewals"] if x["code"] == code_tip_1)
        assert "请联系代理A专属客服 QQ123456" in excl_cand["copy_text"]
        assert "self-shop.example.com" not in excl_cand["copy_text"]
        assert "platform_promo_wx_888" not in excl_cand["copy_text"]

        ret_payload, ret_err = svc.send_retention_reminder(code_notip, "upgrade", force=True)
        assert ret_err is None, ret_err
        assert ret_payload["ok"] is True
        ret_payload2, ret_err2 = svc.send_retention_reminder(code_tip_1, "renewal", force=True)
        assert ret_err2 is None, ret_err2
        assert ret_payload2["ok"] is True
        assert len(sent_mails) == 2
        for _, sent_body, _ in sent_mails:
            assert "self-shop.example.com" not in sent_body
            assert "platform_promo_wx_888" not in sent_body
        assert "原购买店铺客服" in sent_mails[0][1]
        assert "请联系代理A专属客服 QQ123456" in sent_mails[1][1]
    finally:
        svc.mailer.send = orig_send

    direct_renewal = svc._build_renewal_copy(direct_code, 3, "2027-01-01T00:00:00+08:00", channel="direct")
    assert "self-shop.example.com" in direct_renewal
    assert "platform_promo_wx_888" in direct_renewal

    # Generic admin revoke blocks unused channel='agent' code unless force=True
    blocked_revoke = c.post(
        f"/api/v1/admin/codes/{code_tip_2}/revoke",
        headers=ADMIN_HEADERS,
        json={"reason": "误点作废", "force": False},
    )
    assert blocked_revoke.status_code == 409
    assert blocked_revoke.json()["error_code"] == "AGENT_UNUSED_USE_REFUND"
    assert "退未用码" in blocked_revoke.json()["message"]
    assert app.state.ledger.get_code(code_tip_2)["status"] == "unused"

    forced_revoke = c.post(
        f"/api/v1/admin/codes/{code_tip_2}/revoke",
        headers=ADMIN_HEADERS,
        json={"reason": "确认强制作废", "force": True},
    )
    assert forced_revoke.status_code == 200, forced_revoke.text
    assert app.state.ledger.get_code(code_tip_2)["status"] == "revoked"


def test_login_rate_limit_ip_whitelist_dual_stack_ref_no_and_api_log_search(components):
    app, _, _, _, _ = components
    c = TestClient(app)

    # 1. Login brute-force sliding window lockout (8 failures -> 9th returns 429) & success resets counter
    brute = _create_agent(c, "brute_target")
    brute_pwd = brute["credentials"]["password"]
    for _ in range(8):
        bad = c.post("/api/v1/agent/auth/login", json={"username": "brute_target", "password": "wrong-password"})
        assert bad.status_code == 401
    locked = c.post("/api/v1/agent/auth/login", json={"username": "brute_target", "password": brute_pwd})
    assert locked.status_code == 429
    assert locked.json()["error_code"] == "LOGIN_RATE_LIMITED"
    # Lockout pops failure queue instead of retaining empty deque
    assert all(key[1] != "brute_target" for key in app.state.agent_service._login_failures)

    # Memory cap & expired-entry cleanup for login brute-force trackers
    from backend import agent_service as agent_service_mod

    orig_cap = agent_service_mod.LOGIN_TRACKER_MAX_ENTRIES
    agent_service_mod.LOGIN_TRACKER_MAX_ENTRIES = 8
    try:
        agent_svc = app.state.agent_service
        stale_ts = time.monotonic() - 1200.0
        with agent_svc._login_lock:
            agent_svc._login_locked_until[("198.51.100.1", "stale_lock")] = stale_ts
        for idx in range(15):
            app.state.rate_limit_reset()
            resp_spam = c.post(
                "/api/v1/agent/auth/login",
                json={"username": f"random_probe_{idx}", "password": "wrong"},
            )
            assert resp_spam.status_code == 401
        with agent_svc._login_lock:
            assert ("198.51.100.1", "stale_lock") not in agent_svc._login_locked_until
            assert len(agent_svc._login_failures) <= 8
            assert len(agent_svc._login_locked_until) <= 8
    finally:
        agent_service_mod.LOGIN_TRACKER_MAX_ENTRIES = orig_cap

    # Success clears failure count
    app.state.rate_limit_reset()
    ok_user = _create_agent(c, "reset_target")
    ok_pwd = ok_user["credentials"]["password"]
    for _ in range(5):
        assert c.post("/api/v1/agent/auth/login", json={"username": "reset_target", "password": "bad"}).status_code == 401
    assert c.post("/api/v1/agent/auth/login", json={"username": "reset_target", "password": ok_pwd}).status_code == 200
    for _ in range(5):
        assert c.post("/api/v1/agent/auth/login", json={"username": "reset_target", "password": "bad"}).status_code == 401
    assert c.post("/api/v1/agent/auth/login", json={"username": "reset_target", "password": ok_pwd}).status_code == 200

    # 2. IP whitelist strict validation, Chinese comma normalization, and dual-stack matching
    assert normalize_ip_whitelist("10.20.30.40，::ffff:192.168.1.5；172.16.0.0/16") == "10.20.30.40,192.168.1.5,172.16.0.0/16"
    assert _ip_matches_whitelist("::ffff:10.20.30.40", "10.20.30.40") is True
    assert _ip_matches_whitelist("10.20.30.40", "::ffff:10.20.30.40") is True
    assert _ip_matches_whitelist("::ffff:172.16.8.9", "172.16.0.0/16") is True
    assert _is_trusted_proxy_peer("::ffff:127.0.0.1", "127.0.0.1,::1") is True
    assert _is_trusted_proxy_peer("::ffff:10.0.0.5", "10.0.0.0/8") is True
    assert _is_trusted_proxy_peer("::ffff:8.8.8.8", "127.0.0.1,::1") is False

    bad_create = c.post(
        "/api/v1/admin/agents",
        headers=ADMIN_HEADERS,
        json={"username": "bad_ip_agent", "display_name": "非法IP代理", "ip_whitelist": "10.0.0.1，not_an_ip"},
    )
    assert bad_create.status_code == 400
    assert bad_create.json()["error_code"] == "INVALID_IP_WHITELIST"
    assert "not_an_ip" in bad_create.json()["message"]

    good_ip_created = _create_agent(
        c,
        "good_ip_agent",
        display_name="双栈白名单代理",
        ip_whitelist="10.20.30.40，::ffff:192.168.1.8；172.16.0.0/16",
    )
    agent_a_id = good_ip_created["agent"]["agent_id"]
    assert good_ip_created["agent"]["ip_whitelist"] == "10.20.30.40,192.168.1.8,172.16.0.0/16"

    bad_admin_patch = c.patch(
        f"/api/v1/admin/agents/{agent_a_id}",
        headers=ADMIN_HEADERS,
        json={"ip_whitelist": "999.1.1.1"},
    )
    assert bad_admin_patch.status_code == 400
    assert bad_admin_patch.json()["error_code"] == "INVALID_IP_WHITELIST"

    agent_a_tok = _login_agent(c, "good_ip_agent", good_ip_created["credentials"]["password"])
    bad_self_patch = c.patch(
        "/api/v1/agent/me/settings",
        headers={"Authorization": f"Bearer {agent_a_tok}"},
        json={"ip_whitelist": "10.0.0.1/99"},
    )
    assert bad_self_patch.status_code == 400
    assert bad_self_patch.json()["error_code"] == "INVALID_IP_WHITELIST"

    ok_self_patch = c.patch(
        "/api/v1/agent/me/settings",
        headers={"Authorization": f"Bearer {agent_a_tok}"},
        json={"ip_whitelist": ""},
    )
    assert ok_self_patch.status_code == 200

    # 3. Wallet amount_fen/amount_yuan mismatch (400) & cross-agent recharge ref_no dedupe (409)
    agent_b = _create_agent(c, "wallet_agent_b", display_name="钱包防重代理B")
    agent_b_id = agent_b["agent"]["agent_id"]

    mismatch = c.post(
        f"/api/v1/admin/agents/{agent_a_id}/wallet-adjust",
        headers=ADMIN_HEADERS,
        json={"entry_type": "recharge", "amount_fen": 1000, "amount_yuan": 25.0, "ref_no": "REF-MISMATCH-1"},
    )
    assert mismatch.status_code == 400
    assert mismatch.json()["error_code"] == "AMOUNT_MISMATCH"

    r1 = _recharge_agent(c, agent_a_id, 100.0, "  AliPay-20261215-XYZ  ")
    assert r1.status_code == 200, r1.text

    r_same = _recharge_agent(c, agent_a_id, 100.0, "alipay-20261215-xyz")
    assert r_same.status_code == 409
    assert r_same.json()["error_code"] == "DUPLICATE_REF_NO"

    r_other = _recharge_agent(c, agent_b_id, 100.0, "ALIPAY-20261215-XYZ ")
    assert r_other.status_code == 409
    assert r_other.json()["error_code"] == "DUPLICATE_REF_NO_OTHER_AGENT"
    agent_b_row = app.state.agent_service._get_agent_row(agent_b_id)
    assert agent_b_row["balance_fen"] == 0

    # 4. Admin API logs fuzzy search via q parameter
    api_key_a = good_ip_created["credentials"]["api_key"]
    ok_ord = c.post(
        "/api/v1/partner/orders",
        headers={"X-Api-Key": api_key_a},
        json={"sku_key": "codex_api_10m", "quantity": 1, "external_order_id": "LOG-FIND-9988"},
    )
    assert ok_ord.status_code == 201
    bad_ord = c.post(
        "/api/v1/partner/orders",
        headers={"X-Api-Key": api_key_a},
        json={"external_order_id": "LOG-ERR-7766"},
    )
    assert bad_ord.status_code == 400

    by_ext = c.get("/api/v1/admin/agents/api-logs?q=LOG-FIND-9988", headers=ADMIN_HEADERS)
    assert by_ext.status_code == 200
    assert len(by_ext.json()["items"]) == 1
    assert by_ext.json()["items"][0]["external_order_id"] == "LOG-FIND-9988"

    by_err = c.get("/api/v1/admin/agents/api-logs?q=SKU_REQUIRED", headers=ADMIN_HEADERS)
    assert by_err.status_code == 200
    assert len(by_err.json()["items"]) == 1
    assert by_err.json()["items"][0]["error_code"] == "SKU_REQUIRED"

    by_agent_name = c.get("/api/v1/admin/agents/api-logs?q=双栈白名单代理", headers=ADMIN_HEADERS)
    assert by_agent_name.status_code == 200
    assert len(by_agent_name.json()["items"]) >= 2

    by_miss = c.get("/api/v1/admin/agents/api-logs?q=NO-SUCH-LOG-TOKEN-XYZ", headers=ADMIN_HEADERS)
    assert by_miss.status_code == 200
    assert by_miss.json()["items"] == []


def test_sku_category_unifies_all_skus_into_six_categories():
    counts: dict[str, int] = {}
    for sku_key in SKUS:
        category = _sku_category(sku_key)
        counts[category] = counts.get(category, 0) + 1

    assert counts == {
        "Google / Gemini": 8,
        "ChatGPT": 12,
        "AI 开发 API": 11,
        "Gmail": 6,
        "语音 / 音乐 / 搜索": 6,
        "创意与办公": 8,
    }
    assert "其他" not in counts
    assert _sku_category("gemini_api_vibi_10") == "AI 开发 API"
    assert _sku_category("gemini_pro_1m_slot_5tb") == "Google / Gemini"
    assert _sku_category("perplexity_pro_1m") == "语音 / 音乐 / 搜索"
