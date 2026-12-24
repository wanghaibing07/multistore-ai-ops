from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import socket

from fastapi.testclient import TestClient
import httpx
import pytest

from backend.agent_service import AgentServiceError
from backend.app import create_app
from backend.config import Settings
from backend.db import Ledger, now_iso
from backend.dot_fulfillment import DotOrderStatusClient, validate_status_api_url
from backend.gateways import DryRunCanboso, UpstreamError
from backend.service import Mailer, SKUS, mask_email

ADMIN = {"Authorization": "Bearer test-admin"}


def _issue(client: TestClient, sku_key: str = "ultra_exclusive_admin", channel: str = "taobao") -> str:
    res = client.post("/api/v1/admin/codes/issue", headers=ADMIN, json={"sku_key": sku_key, "channel": channel})
    assert res.status_code == 201, res.text
    return res.json()["code"]


def _seed_stuck_dot_order(app, code: str, *, status: str = "waiting_fulfillment", buyer_email: str = "buyer@gmail.com") -> None:
    dot_state = {
        "provider": "dot_email",
        "stage": "awaiting_dot_reply",
        "buyer_email": buyer_email,
        "store_email": "store-invite@example.com",
        "dispatched_at": (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat(),
        "timeout_alerted_at": now_iso(),
        "processed_event_ids": ["evt-old-dot-1"],
        "dispatch_message_id": f"<dot-{code}@example.com>",
    }
    ok = app.state.ledger.transition(
        code,
        status,
        "dot_dispatched_test",
        {
            "buyer_email": buyer_email,
            "buyer_email_masked": mask_email(buyer_email),
            "submitted_at": (datetime.now(timezone.utc) - timedelta(hours=30)).isoformat(),
            "dot_fulfillment_json": json.dumps(dot_state, ensure_ascii=False),
            "last_error_code": "DOT_REPLY_TIMEOUT" if status == "needs_manual_review" else None,
            "last_error_message": "等待 Dot 邮件回信超时" if status == "needs_manual_review" else None,
        },
        ("unused",),
    )
    assert ok


def test_exclusive_admin_vip_first_routing_and_automatic_fallback(components) -> None:
    app, settings, canboso, _, _ = components
    c = TestClient(app)

    # Verify settings endpoints return canboso + vip_first defaults
    settings_resp = c.get("/api/v1/admin/settings", headers=ADMIN)
    assert settings_resp.status_code == 200
    settings_data = settings_resp.json()
    assert settings_data["exclusive_admin_fulfillment_provider"] == "canboso"
    assert settings_data["exclusive_admin_tier_strategy"] == "vip_first"
    assert settings_data["exclusive_admin_vip_product_id"] == "6b1b706772c369a98dd224b9"
    assert settings_data["exclusive_admin_standard_product_id"] == "6b1698e604feb2c14e743f59"

    # 1. Primary path: vip_first selects VIP priority tier ($80.04)
    code_vip = _issue(c, "ultra_exclusive_admin")
    redeem_vip = c.post(
        f"/api/v1/public/codes/{code_vip}/redeem",
        json={"buyer_email": "alice.vip@gmail.com", "preflight_confirmed": True},
    )
    assert redeem_vip.status_code == 200, redeem_vip.text
    row_vip = app.state.ledger.get_code(code_vip)
    assert row_vip["status"] == "waiting_fulfillment"
    assert not (row_vip.get("dot_fulfillment_json") or "").strip()
    payload_vip = json.loads(row_vip["request_payload_json"])
    assert payload_vip["selected_tier"] == "vip"
    assert payload_vip["selected_product_id"] == settings.exclusive_admin_vip_product_id
    assert "primary:vip" in payload_vip["routing_reason"]
    assert row_vip["cost_usd"] == pytest.approx(80.04, abs=0.01)

    # 2. Fallback path: VIP out of stock -> automatically routes to Standard ($68.60)
    canboso.products[settings.exclusive_admin_vip_product_id]["availability"]["available"] = 0
    code_fb = _issue(c, "ultra_exclusive_admin")
    redeem_fb = c.post(
        f"/api/v1/public/codes/{code_fb}/redeem",
        json={"buyer_email": "bob.fallback@gmail.com", "preflight_confirmed": True},
    )
    assert redeem_fb.status_code == 200, redeem_fb.text
    row_fb = app.state.ledger.get_code(code_fb)
    payload_fb = json.loads(row_fb["request_payload_json"])
    assert payload_fb["selected_tier"] == "standard"
    assert payload_fb["selected_product_id"] == settings.exclusive_admin_standard_product_id
    assert "fallback:standard" in payload_fb["routing_reason"]
    assert row_fb["cost_usd"] == pytest.approx(68.60, abs=0.01)

    # 3. Switch strategy to vip_pro_first via PATCH /api/v1/admin/settings
    patch_resp = c.patch(
        "/api/v1/admin/settings",
        headers=ADMIN,
        json={"exclusive_admin_tier_strategy": "vip_pro_first"},
    )
    assert patch_resp.status_code == 200, patch_resp.text
    assert patch_resp.json()["exclusive_admin_tier_strategy"] == "vip_pro_first"
    code_pro = _issue(c, "ultra_exclusive_admin")
    redeem_pro = c.post(
        f"/api/v1/public/codes/{code_pro}/redeem",
        json={"buyer_email": "carol.pro@gmail.com", "preflight_confirmed": True},
    )
    assert redeem_pro.status_code == 200, redeem_pro.text
    payload_pro = json.loads(app.state.ledger.get_code(code_pro)["request_payload_json"])
    assert payload_pro["selected_tier"] == "vip_pro"
    assert payload_pro["selected_product_id"] == settings.exclusive_admin_vip_pro_product_id


def test_exclusive_admin_never_auto_selects_two_month_product(components) -> None:
    app, _, canboso, _, _ = components
    c = TestClient(app)

    # Inject the known 2-month product even with a benign title (guard checks both ID and name)
    two_month_id = "6acc3a4a9c22979a68b4be08"
    canboso.products[two_month_id] = {
        "productId": two_month_id,
        "name": "Gemini Ultra Private Admin Priority",
        "productType": "upgrade_account",
        "price": {"amount": 78.0, "currency": "USD"},
        "availability": {"available": 5},
    }
    canboso.products["fake2mproductid00000001"] = {
        "productId": "fake2mproductid00000001",
        "name": "Gemini Ultra Private Admin 2 Months",
        "productType": "upgrade_account",
        "price": {"amount": 72.0, "currency": "USD"},
        "availability": {"available": 5},
    }
    patch_resp = c.patch(
        "/api/v1/admin/settings",
        headers=ADMIN,
        json={
            "exclusive_admin_tier_strategy": "vip_first",
            "exclusive_admin_vip_product_id": two_month_id,
            "exclusive_admin_standard_product_id": "fake2mproductid00000001",
        },
    )
    assert patch_resp.status_code == 200, patch_resp.text

    code = _issue(c, "ultra_exclusive_admin")
    redeem = c.post(
        f"/api/v1/public/codes/{code}/redeem",
        json={"buyer_email": "guard.test@gmail.com", "preflight_confirmed": True},
    )
    assert redeem.status_code == 200, redeem.text
    assert redeem.json()["status"] == "needs_manual_review"
    row = app.state.ledger.get_code(code)
    assert row["status"] == "needs_manual_review"
    assert not row.get("upstream_order_code")
    assert "disallowed_duration" in (row.get("last_error_message") or "")


def test_switch_stuck_dot_orders_to_canboso_single_and_batch(components) -> None:
    app, settings, _, _, _ = components
    c = TestClient(app)

    # Single switch from waiting_fulfillment via /retry
    code1 = _issue(c, "ultra_exclusive_admin")
    _seed_stuck_dot_order(app, code1, status="waiting_fulfillment", buyer_email="dot.single@gmail.com")
    retry_resp = c.post(
        f"/api/v1/admin/codes/{code1}/retry",
        headers=ADMIN,
        json={"force_provider": "canboso"},
    )
    assert retry_resp.status_code == 200, retry_resp.text
    row1 = app.state.ledger.get_code(code1)
    assert row1["status"] == "waiting_fulfillment"
    tomb1 = json.loads(row1["dot_fulfillment_json"])
    assert tomb1["provider"] == "canboso"
    assert tomb1["switched_from_dot"] is True
    assert tomb1["stage"] == "switched_to_canboso"
    assert tomb1["timeout_alerted_at"] is None
    assert "evt-old-dot-1" in tomb1["processed_event_ids"]
    detail1 = c.get(f"/api/v1/admin/codes/{code1}", headers=ADMIN).json()
    assert detail1["fulfillment_provider"] == "canboso"
    assert detail1["dot_stage"] is None
    assert detail1["dot_fulfillment"] is None
    assert detail1["dot_timeout_alerted_at"] is None
    assert row1["upstream_order_code"]
    payload1 = json.loads(row1["request_payload_json"])
    assert payload1["selected_tier"] == "vip"
    assert payload1["selected_product_id"] == settings.exclusive_admin_vip_product_id
    audit_reasons = [ev["reason"] for ev in app.state.ledger.audit(code1)]
    assert any("admin_switch_dot_to_canboso" in r for r in audit_reasons)

    # Batch switch via /codes/batch-action
    code2 = _issue(c, "ultra_exclusive_admin")
    _seed_stuck_dot_order(app, code2, status="needs_manual_review", buyer_email="dot.batch@gmail.com")
    code3 = _issue(c, "gpt_plus_ggpay")
    batch_resp = c.post(
        "/api/v1/admin/codes/batch-action",
        headers=ADMIN,
        json={
            "codes": [code2, "NON-EXISTENT-CODE"],
            "action": "switch_to_canboso",
            "reason": "bulk_cutover",
        },
    )
    assert batch_resp.status_code == 200, batch_resp.text
    bdata = batch_resp.json()
    assert bdata["total"] == 2
    assert bdata["succeeded"] == 1
    assert bdata["failed"] == 1
    assert bdata["ok"] is False
    failed_entry = next(item for item in bdata["results"] if item["code"] == "NON-EXISTENT-CODE")
    assert failed_entry["ok"] is False
    assert failed_entry["error_code"] == "CODE_NOT_FOUND"
    assert failed_entry["message"]
    assert failed_entry["error"] == failed_entry["message"]
    row2 = app.state.ledger.get_code(code2)
    assert row2["status"] == "waiting_fulfillment"
    tomb2 = json.loads(row2["dot_fulfillment_json"])
    assert tomb2["provider"] == "canboso"
    assert tomb2["switched_from_dot"] is True
    assert tomb2["stage"] == "switched_to_canboso"
    assert "evt-old-dot-1" in tomb2["processed_event_ids"]
    assert row2["upstream_order_code"]

    # Batch revoke + recheck
    revoke_resp = c.post(
        "/api/v1/admin/codes/batch-action",
        headers=ADMIN,
        json={"codes": [code3], "action": "revoke", "reason": "cleanup"},
    )
    assert revoke_resp.status_code == 200
    assert revoke_resp.json()["succeeded"] == 1
    assert app.state.ledger.get_code(code3)["status"] == "revoked"


def test_mother_account_is_sellable_but_never_bound_to_other_skus(components) -> None:
    app, _, canboso, _, _ = components
    c = TestClient(app)
    path = "/api/v1/admin/upstream/catalog-health?refresh=true"
    pid = "6b250ca5a4cec1f5ebde4ba6"
    canboso.products[pid] = {
        "productId": pid, "name": "ADMIN ULTRA FULL FAM VEO 3 x20", "productType": "account",
        "price": {"currency": "USD", "amount": "34.19"}, "availability": {"available": 374},
    }
    canboso.products.pop(SKUS["ultra_exclusive_admin"]["product_id"], None)
    assert c.get(path).status_code in (401, 403)
    data = c.get(path, headers=ADMIN).json()
    assert data["ldxp_ultra_listing"] == {
        "product_id": pid, "item_code": "3tl6xa", "price_usd": 34.19,
        "available": 374, "status": "listed",
    }
    assert data["total_skus"] == len(SKUS)
    # The mother account is now its own sellable SKU and resolves from the live catalog.
    mother_item = next(row for row in data["items"] if row["sku_key"] == "ultra_admin_mother")
    assert mother_item["health"] == "healthy"
    assert mother_item["live_price_usd"] == 34.19
    assert mother_item["live_available"] == 374
    # No other SKU may be offered the mother account as a replacement candidate.
    assert all(prod["product_id"] != pid for row in data["items"] for prod in row["candidates"])
    response = c.post("/api/v1/admin/upstream/rebind-sku", headers=ADMIN,
                      json={"sku_key": "ultra_exclusive_admin", "product_id": pid})
    assert response.status_code == 422
    assert "CATALOG_ONLY_PRODUCT" in response.text
    settings_path = "/api/v1/admin/settings/exclusive"
    before = c.get(settings_path, headers=ADMIN).json()
    for tier in ("standard", "vip", "vip_pro"):
        field = f"exclusive_admin_{tier}_product_id"
        resp = c.patch(settings_path, headers=ADMIN, json={field: pid})
        assert resp.status_code == 422 and "CATALOG_ONLY_PRODUCT" in resp.text
        assert c.get(settings_path, headers=ADMIN).json()[field] == before[field]
    svc = app.state.service
    assert not svc.upstream_preflight({"product_id": pid}, override=True)[0]
    # The dedicated mother-account SKU is allowed to preflight against that catalog item.
    mother_sku = svc.ledger.get_sku("ultra_admin_mother")
    assert mother_sku is not None
    assert svc.upstream_preflight(mother_sku, override=True)[0]
    assert not svc._exclusive_admin_preflight(
        SKUS["ultra_exclusive_admin"], override=True, tier_override="standard",
        explicit_tier_override=True, overrides={"exclusive_admin_standard_product_id": pid},
    )[0]
    canboso.products[pid]["availability"]["available"] = 0
    assert c.get(path, headers=ADMIN).json()["ldxp_ultra_listing"]["status"] == "out_of_stock"
    del canboso.products[pid]
    assert c.get(path, headers=ADMIN).json()["ldxp_ultra_listing"]["status"] == "missing"


def test_ldxp_catalog_does_not_infer_price_stock_or_identity() -> None:
    from backend.service import ULTRA_ADMIN_CATALOG_ID, _ldxp_ultra_listing

    item = {"productId": ULTRA_ADMIN_CATALOG_ID, "productType": "account",
            "price": {"amount": "NaN", "currency": "USD"}, "availability": {"available": True}}
    result = _ldxp_ultra_listing([item], False)
    assert result["status"] == "incomplete"
    assert result["price_usd"] is None and result["available"] is None
    item["price"] = {"amount": 35, "currency": "VND"}
    assert _ldxp_ultra_listing([item], False)["price_usd"] is None
    assert _ldxp_ultra_listing([item], True)["status"] == "unavailable"
    assert _ldxp_ultra_listing([item, item], False)["status"] == "mismatch"
    assert _ldxp_ultra_listing([{**item, "productType": "slot"}], False)["status"] == "mismatch"


def test_upstream_catalog_health_candidates_catalog_items_and_locked_rebind(components) -> None:
    app, settings, canboso, _, _ = components
    c = TestClient(app)

    # Simulate missing product ID for canva_pro_1m and OOS for cursor_pro_1m
    missing_pid = SKUS["canva_pro_1m"]["product_id"]
    canboso.products.pop(missing_pid, None)
    canboso.products["newcanvaid000000000001"] = {
        "productId": "newcanvaid000000000001",
        "name": "Canva Pro 1 Month Slot",
        "productType": "slot",
        "price": {"amount": 0.95, "currency": "USD"},
        "availability": {"available": 15},
    }
    oos_pid = SKUS["gpt_plus_ggpay"]["product_id"]
    canboso.products[oos_pid]["availability"]["available"] = 0

    health_resp = c.get("/api/v1/admin/upstream/catalog-health?refresh=true", headers=ADMIN)
    assert health_resp.status_code == 200, health_resp.text
    hdata = health_resp.json()
    assert hdata["total_skus"] == 51
    assert hdata["missing_id_count"] >= 1
    assert hdata["out_of_stock_count"] >= 1
    assert hdata["broken_count"] == hdata["total_skus"] - hdata["healthy_count"]

    # Verify catalog_items contains actual live Canboso products (NOT SKU health rows)
    assert isinstance(hdata["catalog_items"], list) and len(hdata["catalog_items"]) > 0
    sample_cat = hdata["catalog_items"][0]
    assert "product_id" in sample_cat and "name" in sample_cat and "sku_key" not in sample_cat
    assert any(item["product_id"] == "newcanvaid000000000001" for item in hdata["catalog_items"])

    canva_item = next(item for item in hdata["items"] if item["sku_key"] == "canva_pro_1m")
    assert canva_item["health"] == "missing_id"
    assert canva_item["status"] == "missing"
    assert canva_item["candidates"]
    assert canva_item["candidates"][0]["product_id"] == "newcanvaid000000000001"

    # Rebind SKU and verify persistence across Ledger re-seed (product_id_locked=1)
    rebind_resp = c.post(
        "/api/v1/admin/upstream/rebind-sku",
        headers=ADMIN,
        json={"sku_key": "canva_pro_1m", "product_id": "newcanvaid000000000001", "max_cost_usd": 1.65},
    )
    assert rebind_resp.status_code == 200, rebind_resp.text
    rdata = rebind_resp.json()
    assert rdata["ok"] is True
    assert rdata["new_product_id"] == "newcanvaid000000000001"
    assert rdata["max_cost_usd"] == pytest.approx(1.65)

    # Re-seeding SKUS must not overwrite the operator-locked product_id
    reopened_ledger = Ledger(settings.db_path)
    reopened_ledger.seed_skus(SKUS)
    persisted = reopened_ledger.get_sku("canva_pro_1m")
    assert persisted["product_id"] == "newcanvaid000000000001"
    assert persisted["max_cost_usd"] == pytest.approx(1.65)

    # Validation errors on bad inputs
    bad_pid = c.post(
        "/api/v1/admin/upstream/rebind-sku",
        headers=ADMIN,
        json={"sku_key": "canva_pro_1m", "product_id": "bad"},
    )
    assert bad_pid.status_code == 422


def test_overview_graceful_degradation_sla_finance_quick_filters_and_batches(components) -> None:
    app, _, canboso, _, _ = components
    c = TestClient(app)

    # Create a batch and verify GET /api/v1/admin/batches
    batch_create = c.post(
        "/api/v1/admin/codes/batch",
        headers=ADMIN,
        json={"sku_key": "gpt_plus_ggpay", "channel": "taobao", "count": 2, "batch_label": "test-batch-10x"},
    )
    assert batch_create.status_code == 201
    batches_resp = c.get("/api/v1/admin/batches", headers=ADMIN)
    assert batches_resp.status_code == 200
    assert any(b.get("batch_label") == "test-batch-10x" and b.get("sku_title") for b in batches_resp.json()["items"])

    # Seed orders matching quick filters: overdue_24h, dot_timeout, buyer_action, stuck_purchasing, exclusive_vip
    code_dot = _issue(c, "ultra_exclusive_admin")
    _seed_stuck_dot_order(app, code_dot, status="waiting_fulfillment", buyer_email="overdue.dot@gmail.com")

    code_action = _issue(c, "ultra_exclusive_admin")
    app.state.ledger.transition(
        code_action,
        "needs_manual_review",
        "dot_buyer_action_test",
        {
            "buyer_email": "action.buyer@gmail.com",
            "buyer_email_masked": mask_email("action.buyer@gmail.com"),
            "submitted_at": now_iso(),
            "dot_fulfillment_json": json.dumps({"provider": "dot_email", "stage": "buyer_action_required"}),
            "last_error_code": "DOT_PAYMENT_PROFILE_OPEN",
            "last_error_message": "请关闭 Google 付款资料",
        },
        ("unused",),
    )

    code_stuck = _issue(c, "gpt_plus_ggpay")
    stale_ts = (datetime.now(timezone.utc) - timedelta(minutes=15)).isoformat()
    with closing(app.state.ledger.connect()) as conn:
        conn.execute(
            "UPDATE codes SET status='purchasing', submitted_at=?, updated_at=? WHERE code=?",
            (stale_ts, stale_ts, code_stuck),
        )
        conn.commit()

    code_vip = _issue(c, "ultra_exclusive_admin")
    assert (
        c.post(
            f"/api/v1/public/codes/{code_vip}/redeem",
            json={"buyer_email": "vip.filter@gmail.com", "preflight_confirmed": True},
        ).status_code
        == 200
    )

    for qf, expected_code in (
        ("overdue_24h", code_dot),
        ("dot_timeout", code_dot),
        ("buyer_action", code_action),
        ("stuck_purchasing", code_stuck),
        ("needs_review", code_action),
        ("exclusive_vip", code_vip),
    ):
        resp = c.get(f"/api/v1/admin/codes?quick_filter={qf}", headers=ADMIN)
        assert resp.status_code == 200, f"quick_filter={qf} failed: {resp.text}"
        codes_returned = {item["code"] for item in resp.json()["items"]}
        assert expected_code in codes_returned, f"expected {expected_code} in quick_filter={qf}, got {codes_returned}"

    bad_qf = c.get("/api/v1/admin/codes?quick_filter=not_a_filter", headers=ADMIN)
    assert bad_qf.status_code == 400

    # Graceful degradation: Canboso errors MUST NOT 503 /admin/overview
    def _boom(*args, **kwargs):
        raise UpstreamError(503, "simulated canboso outage")

    canboso.get_balance = _boom  # type: ignore[method-assign]
    canboso.list_products = _boom  # type: ignore[method-assign]

    ov_resp = c.get("/api/v1/admin/overview", headers=ADMIN)
    assert ov_resp.status_code == 200, ov_resp.text
    ov = ov_resp.json()
    assert ov["canboso_degraded"] is True
    assert "simulated canboso outage" in (ov["canboso_error"] or "")
    assert ov["sla_metrics"]["overdue_24h_count"] >= 1
    assert ov["sla_metrics"]["stuck_purchasing_count"] >= 1
    assert ov["sla_metrics"]["buyer_action_count"] >= 1
    assert "finance_summary" in ov and "fx_rate_rmb" in ov["finance_summary"]
    assert any(err["error_code"] == "DOT_PAYMENT_PROFILE_OPEN" for err in ov["error_top"])
    assert any(u["code"] == code_stuck and u["urgent_reason"] == "stuck_purchasing" for u in ov["urgent_orders"])
    assert "poller_health" in ov and "upstream_health_summary" in ov


def test_security_headers_gzip_rate_limit_health_and_live_weak_token(tmp_path: Path) -> None:
    # Live mode refuses default weak admin_token
    with pytest.raises(ValueError, match="admin_token"):
        Settings(
            db_path=str(tmp_path / "live.sqlite3"),
            storage_dir=str(tmp_path / "live_private"),
            execution_mode="live",
            admin_token="change-me",
        ).prepare()

    settings = Settings(
        db_path=str(tmp_path / "sec.sqlite3"),
        storage_dir=str(tmp_path / "sec_private"),
        execution_mode="dry_run",
        admin_token="strong-test-token-10x",
        rate_limit_enabled=True,
        admin_login_rate_limit_per_min=2,
        public_code_rate_limit_per_min=3,
    )
    app = create_app(settings, canboso=DryRunCanboso(initial_balance=500), mailer=Mailer(settings))
    c = TestClient(app)

    # Health exposes poller_health + security headers
    health = c.get("/api/v1/health")
    assert health.status_code == 200
    hjson = health.json()
    assert "poller_health" in hjson
    for key in ("alive", "last_tick_at", "last_fast_tick_at", "last_error", "consecutive_errors"):
        assert key in hjson["poller_health"]
    assert health.headers.get("referRer-policy".lower()) == "no-referrer"
    assert health.headers.get("x-content-type-options") == "nosniff"
    assert health.headers.get("x-frame-options") == "DENY"

    # GZip compression on >500B JSON response
    ov = c.get("/api/v1/admin/overview", headers={"Authorization": "Bearer strong-test-token-10x", "Accept-Encoding": "gzip"})
    assert ov.status_code == 200
    assert ov.headers.get("content-encoding") == "gzip"

    # Admin login rate limit + X-Forwarded-For spoofing from untrusted peer ('testclient') cannot bypass
    r1 = c.post("/api/v1/admin/login", json={"token": "wrong"}, headers={"X-Forwarded-For": "198.51.100.1"})
    r2 = c.post("/api/v1/admin/login", json={"token": "wrong"}, headers={"X-Forwarded-For": "198.51.100.2"})
    r3 = c.post("/api/v1/admin/login", json={"token": "strong-test-token-10x"}, headers={"X-Forwarded-For": "198.51.100.3"})
    assert r1.status_code == 401
    assert r2.status_code == 401
    assert r3.status_code == 429
    assert r3.json()["error_code"] == "RATE_LIMITED"
    assert int(r3.headers["Retry-After"]) >= 1

    # After reset, valid login succeeds
    app.state.rate_limit_reset()
    ok_login = c.post("/api/v1/admin/login", json={"token": "strong-test-token-10x"})
    assert ok_login.status_code == 200
    assert ok_login.json()["ok"] is True


def test_ssrf_mask_email_agent_cost_guard_fail_closed_and_product_lock(components) -> None:
    app, _, _, _, _ = components
    svc = app.state.service
    agent_svc = app.state.agent_service

    # SSRF validation blocks private/loopback/link-local/CGNAT/IPv4-mapped/internal hosts
    for bad_url in (
        "http://127.0.0.1/status/{order_code}",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/internal",
        "http://100.64.0.1/cgnat",
        "http://[::ffff:127.0.0.1]/loop",
        "http://service.localhost/status",
        "https://meta.internal/api",
        "ftp://example.com/status",
    ):
        assert validate_status_api_url(bad_url) is False, f"SSRF check failed to block {bad_url}"
    assert validate_status_api_url("https://8.8.8.8/orders/{order_code}") is True

    # Email masking edge cases
    assert mask_email("a@example.com") == "a***@example.com"
    assert mask_email("ab@example.com") == "ab***@example.com"
    assert mask_email("alice.bob@example.com") == "al***@example.com"
    assert mask_email("al***@example.com") == "al***@example.com"

    # Fail-closed agent cost guard when upstream price is unavailable
    with pytest.raises(AgentServiceError) as exc_info:
        agent_svc._enforce_cost_guard("gpt_plus_ggpay", 4890, {"upstream_price_usd": None}, 7.3)
    assert exc_info.value.code == "UPSTREAM_PRICE_UNAVAILABLE"
    assert exc_info.value.status_code == 503

    # Shared product_id lock returns the exact same RLock instance
    lock_a = svc._product_lock("6b1b706772c369a98dd224b9")
    lock_b = svc._product_lock("6b1b706772c369a98dd224b9")
    lock_c = svc._product_lock("6b1698e604feb2c14e743f59")
    assert lock_a is lock_b
    assert lock_a is not lock_c


def test_p0_dot_switch_blocks_active_upstream_and_late_dot_reply(components) -> None:
    app, _, canboso, _, _ = components
    c = TestClient(app)
    ledger = app.state.ledger
    svc = app.state.service

    # 1a. Dot order already has upstream_order_code -> refuse switch (409 UPSTREAM_ORDER_ACTIVE)
    code_with_order = _issue(c, "ultra_exclusive_admin")
    _seed_stuck_dot_order(app, code_with_order, status="waiting_fulfillment", buyer_email="has.order@gmail.com")
    with closing(ledger.connect()) as conn:
        conn.execute(
            "UPDATE codes SET upstream_order_code='DOT-ORD-100', upstream_status='processing' WHERE code=?",
            (code_with_order,),
        )
        conn.commit()
    charges_before = canboso.charge_count
    resp_order = c.post(
        f"/api/v1/admin/codes/{code_with_order}/retry",
        headers=ADMIN,
        json={"force_provider": "canboso"},
    )
    assert resp_order.status_code == 409, resp_order.text
    assert resp_order.json()["error_code"] == "UPSTREAM_ORDER_ACTIVE"
    batch_active = c.post(
        "/api/v1/admin/codes/batch-action",
        headers=ADMIN,
        json={"codes": [code_with_order], "action": "switch_to_canboso"},
    ).json()
    assert batch_active["ok"] is False
    assert batch_active["results"][0]["error_code"] == "UPSTREAM_ORDER_ACTIVE"
    assert canboso.charge_count == charges_before

    # 1b. Dot order has ordered_seen=True (no upstream_order_code yet) -> blocked at both service & DB TX
    code_ordered_seen = _issue(c, "ultra_exclusive_admin")
    _seed_stuck_dot_order(app, code_ordered_seen, status="waiting_fulfillment", buyer_email="seen.order@gmail.com")
    with closing(ledger.connect()) as conn:
        raw = json.loads(conn.execute("SELECT dot_fulfillment_json FROM codes WHERE code=?", (code_ordered_seen,)).fetchone()[0])
        raw["ordered_seen"] = True
        conn.execute("UPDATE codes SET dot_fulfillment_json=? WHERE code=?", (json.dumps(raw), code_ordered_seen))
        conn.commit()
    resp_seen = c.post(
        f"/api/v1/admin/codes/{code_ordered_seen}/retry",
        headers=ADMIN,
        json={"force_provider": "canboso"},
    )
    assert resp_seen.status_code == 409
    assert resp_seen.json()["error_code"] == "UPSTREAM_ORDER_ACTIVE"
    tx_outcome = ledger.claim_purchase_retry(
        code_ordered_seen,
        "unused-idem",
        "tx_race_check",
        force_new_order=True,
        new_idempotency_key="new-idem-1",
        new_payload_json="{}",
        new_buyer_email="seen.order@gmail.com",
        new_buyer_email_masked=mask_email("seen.order@gmail.com"),
        allow_switch_from_dot=True,
    )
    assert tx_outcome == "UPSTREAM_ORDER_ACTIVE"

    # 1c. Dot order has stage='ordered' (no upstream_order_code, ordered_seen=False) -> blocked
    code_stage_ordered = _issue(c, "ultra_exclusive_admin")
    _seed_stuck_dot_order(app, code_stage_ordered, status="waiting_fulfillment", buyer_email="stage.order@gmail.com")
    with closing(ledger.connect()) as conn:
        raw = json.loads(conn.execute("SELECT dot_fulfillment_json FROM codes WHERE code=?", (code_stage_ordered,)).fetchone()[0])
        raw["stage"] = "ordered"
        conn.execute("UPDATE codes SET dot_fulfillment_json=? WHERE code=?", (json.dumps(raw), code_stage_ordered))
        conn.commit()
    resp_stage = c.post(
        f"/api/v1/admin/codes/{code_stage_ordered}/retry",
        headers=ADMIN,
        json={"force_provider": "canboso"},
    )
    assert resp_stage.status_code == 409
    assert resp_stage.json()["error_code"] == "UPSTREAM_ORDER_ACTIVE"

    # 2. Switch to Canboso -> Canboso times out into needs_manual_review (upstream_order_code=None) ->
    #    late Dot reply MUST be unconditionally rejected with DOT_CONFLICT_EXISTING_UPSTREAM
    code_switched = _issue(c, "ultra_exclusive_admin")
    _seed_stuck_dot_order(app, code_switched, status="waiting_fulfillment", buyer_email="late.reply@gmail.com")
    ok_switch = c.post(
        f"/api/v1/admin/codes/{code_switched}/retry",
        headers=ADMIN,
        json={"force_provider": "canboso"},
    )
    assert ok_switch.status_code == 200, ok_switch.text
    with closing(ledger.connect()) as conn:
        conn.execute(
            "UPDATE codes SET status='needs_manual_review', upstream_order_code=NULL, upstream_status=NULL, last_error_code='CANBOSO_TIMEOUT' WHERE code=?",
            (code_switched,),
        )
        conn.commit()

    # Switched order must not be miscounted as an active Dot order or Dot timeout
    assert code_switched not in {item["code"] for item in ledger.list_active_dot_waiting_codes()}
    dot_timeout_list = c.get("/api/v1/admin/codes", headers=ADMIN, params={"quick_filter": "dot_timeout"}).json()["items"]
    assert code_switched not in {item["code"] for item in dot_timeout_list}

    # Late Dot reply with brand-new event_id AND replayed old event_id must both fail with conflict
    res_late_new, err_late_new = svc.apply_dot_update(
        code_switched,
        "ordered",
        source="imap",
        upstream_order_code="LATE-DOT-999",
        event_id="evt-late-new-999",
    )
    assert res_late_new == {}
    assert err_late_new == "DOT_CONFLICT_EXISTING_UPSTREAM"

    res_late_old, err_late_old = svc.apply_dot_update(
        code_switched,
        "ordered",
        source="imap",
        upstream_order_code="LATE-DOT-OLD",
        event_id="evt-old-dot-1",
    )
    assert res_late_old == {}
    assert err_late_old == "DOT_CONFLICT_EXISTING_UPSTREAM"

    final_row = ledger.get_code(code_switched)
    assert final_row["status"] == "needs_manual_review"
    assert final_row["upstream_order_code"] is None
    final_tomb = json.loads(final_row["dot_fulfillment_json"])
    assert final_tomb["provider"] == "canboso"
    assert final_tomb["switched_from_dot"] is True


def test_p1_admin_auth_fail_bucket_agent_login_limit_and_health_redaction(tmp_path: Path) -> None:
    settings = Settings(
        db_path=str(tmp_path / "sec_p1.sqlite3"),
        storage_dir=str(tmp_path / "sec_p1_private"),
        execution_mode="dry_run",
        admin_token="strong-token-p1-10x",
        rate_limit_enabled=True,
        admin_login_rate_limit_per_min=2,
        public_code_rate_limit_per_min=10,
    )
    app = create_app(settings, canboso=DryRunCanboso(initial_balance=500), mailer=Mailer(settings))
    c = TestClient(app)
    valid_headers = {"Authorization": "Bearer strong-token-p1-10x"}
    bad_headers = {"Authorization": "Bearer wrong-token"}

    # Valid 200 admin calls must NOT trigger the 401 failure bucket
    for _ in range(4):
        ok = c.get("/api/v1/admin/overview", headers=valid_headers)
        assert ok.status_code == 200

    # Repeated 401s on /api/v1/admin/overview trip 429 RATE_LIMITED
    assert c.get("/api/v1/admin/overview", headers=bad_headers).status_code == 401
    assert c.get("/api/v1/admin/overview", headers=bad_headers).status_code == 401
    blocked = c.get("/api/v1/admin/overview", headers=bad_headers)
    assert blocked.status_code == 429
    assert blocked.json()["error_code"] == "RATE_LIMITED"

    # Reset buckets and verify /api/v1/agent/auth/login rate limiting
    app.state.rate_limit_reset()
    a1 = c.post("/api/v1/agent/auth/login", json={"username": "no_such_agent", "password": "bad"})
    a2 = c.post("/api/v1/agent/auth/login", json={"username": "no_such_agent", "password": "bad"})
    a3 = c.post("/api/v1/agent/auth/login", json={"username": "no_such_agent", "password": "bad"})
    assert a1.status_code in {401, 403}
    assert a2.status_code in {401, 403}
    assert a3.status_code == 429
    assert a3.json()["error_code"] == "RATE_LIMITED"

    # Unauthenticated /api/v1/health redacts non-empty last_error while /api/v1/admin/overview keeps raw text
    app.state.rate_limit_reset()
    app.state.poller_health["last_error"] = "RuntimeError: secret-upstream-dsn-123"
    health_resp = c.get("/api/v1/health")
    assert health_resp.status_code == 200
    assert health_resp.json()["poller_health"]["last_error"] == "error_recorded"

    overview_resp = c.get("/api/v1/admin/overview", headers=valid_headers)
    assert overview_resp.status_code == 200
    assert overview_resp.json()["poller_health"]["last_error"] == "RuntimeError: secret-upstream-dsn-123"

    app.state.poller_health["last_error"] = None
    assert c.get("/api/v1/health").json()["poller_health"]["last_error"] is None


def test_p1_zero_price_cap_rebind_exclusive_sync_and_catalog_health_tiers(components) -> None:
    app, settings, canboso, _, _ = components
    c = TestClient(app)

    # 1. Setting max_cost_usd = 0 means unlimited (does not fall back to default cap)
    patch_zero = c.patch(
        "/api/v1/admin/settings",
        headers=ADMIN,
        json={
            "exclusive_admin_vip_max_cost_usd": 0,
            "exclusive_admin_standard_max_cost_usd": 0,
            "exclusive_admin_vip_pro_max_cost_usd": 0,
        },
    )
    assert patch_zero.status_code == 200, patch_zero.text
    sdata = patch_zero.json()
    assert sdata["exclusive_admin_vip_max_cost_usd"] == 0.0
    assert sdata["exclusive_admin_standard_max_cost_usd"] == 0.0
    assert sdata["exclusive_admin_vip_pro_max_cost_usd"] == 0.0

    canboso.products[settings.exclusive_admin_vip_product_id]["price"]["amount"] = 250.0
    code_unlimited = _issue(c, "ultra_exclusive_admin")
    redeem_unlimited = c.post(
        f"/api/v1/public/codes/{code_unlimited}/redeem",
        json={"buyer_email": "unlimited.cap@gmail.com", "preflight_confirmed": True},
    )
    assert redeem_unlimited.status_code == 200, redeem_unlimited.text
    assert app.state.ledger.get_code(code_unlimited)["status"] == "waiting_fulfillment"

    # 2. rebind_sku("ultra_exclusive_admin") syncs runtime_settings standard_product_id & standard_max_cost_usd=0
    new_std_pid = "newexclstd000000000001"
    canboso.products[new_std_pid] = {
        "productId": new_std_pid,
        "name": "Google Ultra Admin Standard Replacement",
        "productType": "account",
        "price": {"amount": 69.0, "currency": "USD"},
        "availability": {"available": 10},
    }
    rebind_excl = c.post(
        "/api/v1/admin/upstream/rebind-sku",
        headers=ADMIN,
        json={"sku_key": "ultra_exclusive_admin", "product_id": new_std_pid, "max_cost_usd": 0},
    )
    assert rebind_excl.status_code == 200, rebind_excl.text
    assert rebind_excl.json()["max_cost_usd"] == 0.0
    settings_after = c.get("/api/v1/admin/settings", headers=ADMIN).json()
    assert settings_after["exclusive_admin_standard_product_id"] == new_std_pid
    assert settings_after["exclusive_admin_standard_max_cost_usd"] == 0.0

    # 3. catalog-health reflects active tier strategy (vip_first): VIP OOS alerts instead of false-green ok
    canboso.products[settings.exclusive_admin_vip_product_id]["price"]["amount"] = 80.04
    canboso.products[settings.exclusive_admin_vip_product_id]["availability"]["available"] = 0
    health_oos = c.get("/api/v1/admin/upstream/catalog-health?refresh=true", headers=ADMIN).json()
    excl_oos = next(item for item in health_oos["items"] if item["sku_key"] == "ultra_exclusive_admin")
    assert excl_oos["tier_strategy"] == "vip_first"
    assert excl_oos["primary_tier"] == "vip"
    assert excl_oos["health"] == "out_of_stock"
    assert health_oos["ok"] is False
    assert health_oos["out_of_stock_count"] >= 1
    assert "ultra_exclusive_admin" in health_oos["summary"]["broken_sku_keys"]
    assert {t["tier"] for t in excl_oos["tier_health"]} >= {"vip", "standard", "vip_pro"}
    assert "standard" in (excl_oos.get("error") or "")

    # VIP back in stock, but VIP cap below live price -> over_cap
    canboso.products[settings.exclusive_admin_vip_product_id]["availability"]["available"] = 5
    c.patch("/api/v1/admin/settings", headers=ADMIN, json={"exclusive_admin_vip_max_cost_usd": 50.0})
    health_cap = c.get("/api/v1/admin/upstream/catalog-health?refresh=true", headers=ADMIN).json()
    excl_cap = next(item for item in health_cap["items"] if item["sku_key"] == "ultra_exclusive_admin")
    assert excl_cap["health"] == "over_cap"
    assert health_cap["ok"] is False
    assert health_cap["over_cap_count"] >= 1
    assert "ultra_exclusive_admin" in health_cap["summary"]["broken_sku_keys"]


def test_p1_replay_upstream_error_preflight_tier_override_and_batch_recheck(components) -> None:
    app, settings, canboso, _, _ = components
    c = TestClient(app)
    ledger = app.state.ledger

    # 1. Pre-purchase UPSTREAM_ERROR (no purchase attempt) allows payload/tier refresh on retry
    code_pre = _issue(c, "ultra_exclusive_admin")
    old_payload = json.dumps(
        {
            "selected_tier": "vip",
            "selected_product_id": settings.exclusive_admin_vip_product_id,
            "buyer_email": "pre.upstream@gmail.com",
        },
        ensure_ascii=False,
    )
    assert ledger.transition(
        code_pre,
        "needs_manual_review",
        "UPSTREAM_ERROR",
        {
            "buyer_email": "pre.upstream@gmail.com",
            "buyer_email_masked": mask_email("pre.upstream@gmail.com"),
            "idempotency_key": "idem-pre-upstream-err",
            "request_payload_json": old_payload,
            "last_error_code": "UPSTREAM_ERROR",
            "last_error_message": "预检拉取商品目录超时",
            "submitted_at": now_iso(),
        },
        ("unused",),
    )
    retry_pre = c.post(
        f"/api/v1/admin/codes/{code_pre}/retry",
        headers=ADMIN,
        json={"tier_override": "standard", "note": "switch_to_standard_after_preflight_err"},
    )
    assert retry_pre.status_code == 200, retry_pre.text
    row_pre = ledger.get_code(code_pre)
    assert row_pre["status"] == "waiting_fulfillment"
    refreshed_payload = json.loads(row_pre["request_payload_json"])
    assert refreshed_payload["selected_tier"] == "standard"
    assert refreshed_payload["selected_product_id"] == settings.exclusive_admin_standard_product_id

    # 2. When a purchase attempt already exists, tier_override without force_new_order must fail 409 RETRY_NOT_AVAILABLE
    code_attempted = _issue(c, "ultra_exclusive_admin")
    assert ledger.transition(
        code_attempted,
        "purchasing",
        "purchase_started",
        {
            "buyer_email": "attempted.tier@gmail.com",
            "buyer_email_masked": mask_email("attempted.tier@gmail.com"),
            "idempotency_key": "idem-attempted-tier",
            "request_payload_json": old_payload,
            "submitted_at": now_iso(),
        },
        ("unused",),
    )
    assert ledger.transition(
        code_attempted,
        "needs_manual_review",
        "upstream_purchase_unconfirmed",
        {
            "last_error_code": "UPSTREAM_ERROR",
            "last_error_message": "下单请求超时待确认",
        },
        ("purchasing",),
    )
    retry_conflict = c.post(
        f"/api/v1/admin/codes/{code_attempted}/retry",
        headers=ADMIN,
        json={"tier_override": "vip_pro", "force_new_order": False},
    )
    assert retry_conflict.status_code == 409, retry_conflict.text
    assert retry_conflict.json()["error_code"] == "RETRY_NOT_AVAILABLE"

    # 3. batch-action recheck: rejects unused/completed/revoked/needs_manual_review and surfaces upstream poll errors
    code_unused = _issue(c, "gpt_plus_ggpay")
    code_revoked = _issue(c, "gpt_plus_ggpay")
    c.post(f"/api/v1/admin/codes/{code_revoked}/revoke", headers=ADMIN, json={"reason": "test"})
    code_completed = _issue(c, "gpt_plus_ggpay")
    assert ledger.transition(code_completed, "completed", "done_test", {"completed_at": now_iso()}, ("unused",))

    recheck_invalid = c.post(
        "/api/v1/admin/codes/batch-action",
        headers=ADMIN,
        json={"codes": [code_unused, code_revoked, code_completed, code_attempted], "action": "recheck"},
    )
    assert recheck_invalid.status_code == 200, recheck_invalid.text
    rdata = recheck_invalid.json()
    assert rdata["ok"] is False
    assert rdata["succeeded"] == 0
    assert rdata["failed"] == 4
    for item in rdata["results"]:
        assert item["ok"] is False
        assert item["error_code"] == "RECHECK_NOT_APPLICABLE"
        assert item["message"] and item["error"] == item["message"]

    # Waiting order where upstream poll throws UpstreamError must be counted as failed (UPSTREAM_ERROR)
    orig_get_order = canboso.get_order

    def _boom_get_order(order_code: str):
        raise UpstreamError("canboso gateway 502")

    canboso.get_order = _boom_get_order
    try:
        recheck_err = c.post(
            "/api/v1/admin/codes/batch-action",
            headers=ADMIN,
            json={"codes": [code_pre], "action": "recheck"},
        )
    finally:
        canboso.get_order = orig_get_order
    assert recheck_err.status_code == 200, recheck_err.text
    edata = recheck_err.json()
    assert edata["ok"] is False
    assert edata["succeeded"] == 0
    assert edata["failed"] == 1
    assert edata["results"][0]["error_code"] == "UPSTREAM_ERROR"
    assert edata["results"][0]["error"] == edata["results"][0]["message"]


def test_p2_dot_status_url_dns_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise_dns(*args, **kwargs):
        raise OSError("temporary dns failure")

    monkeypatch.setattr(socket, "getaddrinfo", _raise_dns)
    url_tpl = "https://status.example.com/orders/{order_code}"

    assert validate_status_api_url(url_tpl, fail_closed_on_dns_error=True) is False
    assert validate_status_api_url(url_tpl, fail_closed_on_dns_error=False) is True

    live_client = DotOrderStatusClient(url_tpl, transport=None)
    assert live_client.is_configured is False
    with pytest.raises(ValueError):
        live_client.build_url("ORD-1", "U20E-1")

    mock_transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"status": "processing"}))
    test_client = DotOrderStatusClient(url_tpl, transport=mock_transport)
    assert test_client.is_configured is True
    assert test_client.build_url("ORD-1", "U20E-1") == "https://status.example.com/orders/ORD-1"


def test_p1_buyer_action_filter_urgent_fields_and_tombstone_imap_silence(components) -> None:
    app, settings, _, _, _ = components
    c = TestClient(app)
    ledger = app.state.ledger
    svc = app.state.service

    # 1. Dot order entering action_required must appear in quick_filter=buyer_action & overview urgent_orders
    code_action = _issue(c, "ultra_exclusive_admin")
    _seed_stuck_dot_order(app, code_action, status="waiting_fulfillment", buyer_email="actionbuyer@gmail.com")
    upd = c.post(
        f"/api/v1/admin/codes/{code_action}/dot-update",
        headers=ADMIN,
        json={
            "status": "need_buyer_action",
            "upstream_order_code": "DOT-ACT-001",
            "buyer_hint": "请先退出原家庭组",
            "poll_now": False,
        },
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["dot_fulfillment"]["stage"] == "action_required"

    qf = c.get("/api/v1/admin/codes", headers=ADMIN, params={"quick_filter": "buyer_action"})
    assert qf.status_code == 200, qf.text
    qf_codes = [item["code"] for item in qf.json()["items"]]
    assert code_action in qf_codes

    ov = c.get("/api/v1/admin/overview", headers=ADMIN)
    assert ov.status_code == 200, ov.text
    ov_data = ov.json()
    assert ov_data["sla_metrics"]["buyer_action_count"] >= 1
    urgent_map = {item["code"]: item for item in ov_data["urgent_orders"]}
    assert code_action in urgent_map
    assert urgent_map[code_action]["urgent_reason"] == "buyer_action_required"
    assert urgent_map[code_action]["upstream_order_code"] == "DOT-ACT-001"
    assert isinstance(urgent_map[code_action]["dot_ordered_seen"], bool)

    # 2. Switched Dot->Canboso tombstone is ignored by find_code_by_dot_message_id and silenced in IMAP sync
    code_sw = _issue(c, "ultra_exclusive_admin")
    _seed_stuck_dot_order(app, code_sw, status="waiting_fulfillment", buyer_email="switchimap@gmail.com")
    row_before = ledger.get_code(code_sw)
    assert row_before is not None
    old_dot_state = json.loads(row_before["dot_fulfillment_json"])
    old_msg_id = old_dot_state.get("dispatch_message_id")
    assert old_msg_id
    assert ledger.find_code_by_dot_message_id([old_msg_id]) is not None

    sw = c.post(
        f"/api/v1/admin/codes/{code_sw}/retry",
        headers=ADMIN,
        json={"force_provider": "canboso", "note": "switch before dot ack"},
    )
    assert sw.status_code == 200, sw.text
    assert ledger.find_code_by_dot_message_id([old_msg_id]) is None

    allowed_sender = (
        (settings.dot_reply_allowed_senders or "").split(",")[0].strip()
        or (settings.dot_trigger_email or "").strip()
        or "dot-support@example.com"
    )
    if not settings.dot_trigger_email and not settings.dot_reply_allowed_senders:
        settings.dot_reply_allowed_senders = allowed_sender
    svc.imap_client.push_reply(
        uid="9001",
        from_header=allowed_sender,
        subject=f"Re: [PLAN2-DOT][{code_sw}]",
        body=(
            "PLAN2_DOT_RESULT_BEGIN\n"
            f"REDEEM_CODE: {code_sw}\n"
            "STATUS: ordered\n"
            "UPSTREAM_ORDER_CODE: DOT-LATE-9001\n"
            "PLAN2_DOT_RESULT_END\n"
        ),
        message_id="<late-reply-9001@example.com>",
        in_reply_to=old_msg_id,
        references=old_msg_id,
    )
    sync_res, sync_err = svc.sync_dot_replies()
    assert sync_err is None
    assert sync_res["ok"] is True
    assert sync_res["errors"] == []
    assert sync_res["ignored"] >= 1
    assert "9001" in svc.imap_client.seen_uids
    row_after = ledger.get_code(code_sw)
    assert row_after is not None
    assert row_after["upstream_order_code"] != "DOT-LATE-9001"


def test_p2_tombstone_zero_cost_reset_preserves_dot_block_and_vip_agent_cost(components) -> None:
    app, settings, canboso, _, _ = components
    svc = app.state.service
    ledger = app.state.ledger
    c = TestClient(app)

    # 1. Agent pricing reflects VIP tier ($80.04) under default vip_first strategy
    pricing_resp = c.get("/api/v1/admin/agents/pricing", headers=ADMIN)
    assert pricing_resp.status_code == 200, pricing_resp.text
    excl_pricing = next(item for item in pricing_resp.json()["items"] if item["sku_key"] == "ultra_exclusive_admin")
    assert excl_pricing["upstream_cost_usd"] == pytest.approx(80.04, rel=1e-4)
    assert excl_pricing["max_cost_usd"] == pytest.approx(85.0, rel=1e-4)

    # 2. Dot order switched to Canboso -> zero-cost LOW_BALANCE preflight -> reset to unused works & preserves tombstone
    code_reset = _issue(c, "ultra_exclusive_admin")
    _seed_stuck_dot_order(app, code_reset, status="waiting_fulfillment", buyer_email="tombstone.reset@gmail.com")
    old_msg_id = json.loads(ledger.get_code(code_reset)["dot_fulfillment_json"]).get("dispatch_message_id")
    claim_err = ledger.claim_purchase_retry(
        code_reset,
        "",
        "admin_switch_dot_to_canboso:test zero-cost preflight",
        force_new_order=True,
        new_idempotency_key=f"redeem:{code_reset}:canboso:test1",
        new_payload_json=json.dumps({"productId": "6b1b706772c369a98dd224b9", "quantity": 1}),
        new_buyer_email="tombstone.reset@gmail.com",
        new_buyer_email_masked=mask_email("tombstone.reset@gmail.com"),
        allow_switch_from_dot=True,
    )
    assert claim_err == ""
    assert ledger.transition(
        code_reset,
        "needs_manual_review",
        "LOW_BALANCE",
        {"last_error_code": "LOW_BALANCE", "last_error_message": "Canboso 余额不足"},
        ("purchasing",),
    )

    sw_row = ledger.get_code(code_reset)
    assert sw_row["status"] == "needs_manual_review"
    assert sw_row["last_error_code"] == "LOW_BALANCE"
    assert ledger.can_reset_to_unused(sw_row) is True

    reset_resp = c.post(
        f"/api/v1/admin/codes/{code_reset}/reset-unused",
        headers=ADMIN,
        json={"note": "zero-cost preflight after dot switch"},
    )
    assert reset_resp.status_code == 200, reset_resp.text
    after_reset = ledger.get_code(code_reset)
    assert after_reset["status"] == "unused"
    preserved_state = json.loads(after_reset["dot_fulfillment_json"] or "{}")
    assert preserved_state.get("provider") == "canboso"
    assert preserved_state.get("switched_from_dot") is True

    # Re-redeeming the reset code under Canboso LOW_BALANCE also stays resettable & preserves tombstone
    canboso.balance = 5.0
    re_redeem = c.post(
        f"/api/v1/public/codes/{code_reset}/redeem",
        json={"buyer_email": "tombstone.reset2@gmail.com", "preflight_confirmed": True},
    )
    assert re_redeem.status_code == 200, re_redeem.text
    assert ledger.get_code(code_reset)["last_error_code"] == "LOW_BALANCE"
    assert ledger.can_reset_to_unused(ledger.get_code(code_reset)) is True
    reset_resp2 = c.post(
        f"/api/v1/admin/codes/{code_reset}/reset-unused",
        headers=ADMIN,
        json={"note": "second zero-cost preflight after dot switch"},
    )
    assert reset_resp2.status_code == 200, reset_resp2.text
    assert ledger.get_code(code_reset)["status"] == "unused"
    assert json.loads(ledger.get_code(code_reset)["dot_fulfillment_json"] or "{}").get("switched_from_dot") is True

    # Late Dot IMAP reply for the reset code is still silently ignored & marked seen
    allowed_sender = (
        (settings.dot_reply_allowed_senders or "").split(",")[0].strip()
        or (settings.dot_trigger_email or "").strip()
        or "dot-support@example.com"
    )
    if not settings.dot_trigger_email and not settings.dot_reply_allowed_senders:
        settings.dot_reply_allowed_senders = allowed_sender
    svc.imap_client.push_reply(
        uid="9102",
        from_header=allowed_sender,
        subject=f"Re: [PLAN2-DOT][{code_reset}]",
        body=(
            "PLAN2_DOT_RESULT_BEGIN\n"
            f"REDEEM_CODE: {code_reset}\n"
            "STATUS: ordered\n"
            "UPSTREAM_ORDER_CODE: DOT-LATE-9102\n"
            "PLAN2_DOT_RESULT_END\n"
        ),
        message_id="<late-reply-9102@example.com>",
        in_reply_to=old_msg_id or "",
        references=old_msg_id or "",
    )
    sync_res, sync_err = svc.sync_dot_replies()
    assert sync_err is None
    assert sync_res["ok"] is True
    assert "9102" in svc.imap_client.seen_uids
    assert ledger.get_code(code_reset)["status"] == "unused"

    # 3. Post-switch real purchase attempt (upstream_timeout) must still block zero-cost reset
    canboso.balance = 500.0
    code_blocked = _issue(c, "ultra_exclusive_admin")
    _seed_stuck_dot_order(app, code_blocked, status="waiting_fulfillment", buyer_email="tombstone.blocked@gmail.com")
    claim_err2 = ledger.claim_purchase_retry(
        code_blocked,
        "",
        "admin_switch_dot_to_canboso:test blocked attempt",
        force_new_order=True,
        new_idempotency_key=f"redeem:{code_blocked}:canboso:test2",
        new_payload_json=json.dumps({"productId": "6b1b706772c369a98dd224b9", "quantity": 1}),
        new_buyer_email="tombstone.blocked@gmail.com",
        new_buyer_email_masked=mask_email("tombstone.blocked@gmail.com"),
        allow_switch_from_dot=True,
    )
    assert claim_err2 == ""
    assert ledger.transition(
        code_blocked,
        "needs_manual_review",
        "upstream_timeout",
        {"last_error_code": "LOW_BALANCE", "last_error_message": "模拟真实下单超时"},
        ("purchasing",),
    )
    assert ledger.can_reset_to_unused(ledger.get_code(code_blocked)) is False
