from __future__ import annotations

import json
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
import pytest

from backend.db import Ledger, now_iso
from backend.service import mask_email

ADMIN = {"Authorization": "Bearer test-admin"}


def _issue_code(
    client: TestClient,
    *,
    sku_key: str = "ultra_exclusive_admin",
    channel: str = "taobao",
    external_order_id: str = "",
    exclusive_tier: str | None = None,
    include_tier_key: bool = True,
):
    body: dict[str, object] = {
        "sku_key": sku_key,
        "channel": channel,
        "external_order_id": external_order_id,
    }
    if include_tier_key:
        body["exclusive_tier"] = exclusive_tier
    return client.post("/api/v1/admin/codes/issue", headers=ADMIN, json=body)


def test_issue_and_batch_exclusive_tier_validation_and_persistence(components) -> None:
    app, _, _, _, _ = components
    client = TestClient(app)
    ledger = app.state.ledger
    svc = app.state.service

    res_omitted = _issue_code(client, include_tier_key=False)
    assert res_omitted.status_code == 201, res_omitted.text
    data_omitted = res_omitted.json()
    assert data_omitted["item"]["exclusive_tier"] is None
    assert data_omitted["item"]["selected_tier"] is None
    assert ledger.get_code(data_omitted["code"])["exclusive_tier"] is None

    res_none = _issue_code(client, exclusive_tier=None)
    assert res_none.status_code == 201, res_none.text
    assert res_none.json()["item"]["exclusive_tier"] is None

    res_empty = _issue_code(client, exclusive_tier="")
    assert res_empty.status_code == 201, res_empty.text
    assert res_empty.json()["item"]["exclusive_tier"] is None

    for tier in ("standard", "vip", "vip_pro"):
        res = _issue_code(client, exclusive_tier=tier)
        assert res.status_code == 201, res.text
        data = res.json()
        assert data["item"]["exclusive_tier"] == tier
        assert data["item"]["selected_tier"] is None
        assert ledger.get_code(data["code"])["exclusive_tier"] == tier
        assert "Canboso" not in data["wangwang_message"]
        assert "USD" not in data["wangwang_message"]
        assert "$" not in data["wangwang_message"]
        normalized_msg = data["wangwang_message"].replace(data["code"], "CODE_TOKEN")
        omitted_msg = data_omitted["wangwang_message"].replace(data_omitted["code"], "CODE_TOKEN")
        assert normalized_msg == omitted_msg

    res_non_excl = _issue_code(client, sku_key="ultra_shared_slot", exclusive_tier="vip")
    assert res_non_excl.status_code == 422, res_non_excl.text
    assert res_non_excl.json()["error_code"] == "EXCLUSIVE_TIER_NOT_SUPPORTED"

    res_invalid_http = _issue_code(client, exclusive_tier="platinum")
    assert res_invalid_http.status_code == 422
    assert res_invalid_http.json()["error_code"] == "INVALID_EXCLUSIVE_TIER"

    with pytest.raises(ValueError, match="UNKNOWN_SKU"):
        svc.issue("nonexistent_sku", "taobao", exclusive_tier="invalid_tier")
    with pytest.raises(ValueError, match="INVALID_EXCLUSIVE_TIER"):
        svc.issue("ultra_exclusive_admin", "taobao", exclusive_tier="platinum")
    with pytest.raises(ValueError, match="EXCLUSIVE_TIER_NOT_SUPPORTED"):
        svc.issue("ultra_shared_slot", "taobao", exclusive_tier="standard")

    for tier in ("standard", "vip", "vip_pro", None):
        payload: dict[str, object] = {
            "sku_key": "ultra_exclusive_admin",
            "channel": "taobao",
            "count": 2,
            "batch_label": f"tier-batch-{tier or 'auto'}",
        }
        if tier is not None:
            payload["exclusive_tier"] = tier
        bres = client.post("/api/v1/admin/codes/batch", headers=ADMIN, json=payload)
        assert bres.status_code == 201, bres.text
        bdata = bres.json()
        assert bdata["exclusive_tier"] == tier
        assert bdata["import_confirmed"] is True
        assert bdata["channel_push_skipped"] is False
        assert len(bdata["codes"]) == 2
        for code in bdata["codes"]:
            assert ledger.get_code(code)["exclusive_tier"] == tier

    b16688_skip = client.post(
        "/api/v1/admin/codes/batch",
        headers=ADMIN,
        json={
            "sku_key": "ultra_exclusive_admin",
            "channel": "16688",
            "count": 2,
            "goods_no": "G-EXCL-VIP",
            "batch_label": "16688-vip-skip",
            "skip_channel_push": True,
            "exclusive_tier": "vip",
        },
    )
    assert b16688_skip.status_code == 201, b16688_skip.text
    skip_data = b16688_skip.json()
    assert skip_data["exclusive_tier"] == "vip"
    assert skip_data["import_confirmed"] is False
    assert skip_data["channel_push_skipped"] is True
    for code in skip_data["codes"]:
        assert ledger.get_code(code)["exclusive_tier"] == "vip"

    b16688_push = client.post(
        "/api/v1/admin/codes/batch",
        headers=ADMIN,
        json={
            "sku_key": "ultra_exclusive_admin",
            "channel": "16688",
            "count": 2,
            "goods_no": "G-EXCL-STD",
            "batch_label": "16688-std-push",
            "skip_channel_push": False,
            "exclusive_tier": "standard",
        },
    )
    assert b16688_push.status_code == 201, b16688_push.text
    push_data = b16688_push.json()
    assert push_data["exclusive_tier"] == "standard"
    assert push_data["import_confirmed"] is True
    assert push_data["channel_push_skipped"] is False

    bres_non_excl = client.post(
        "/api/v1/admin/codes/batch",
        headers=ADMIN,
        json={
            "sku_key": "ultra_shared_slot",
            "channel": "taobao",
            "count": 1,
            "exclusive_tier": "vip_pro",
        },
    )
    assert bres_non_excl.status_code == 422, bres_non_excl.text
    assert bres_non_excl.json()["error_code"] == "EXCLUSIVE_TIER_NOT_SUPPORTED"

    bres_invalid = client.post(
        "/api/v1/admin/codes/batch",
        headers=ADMIN,
        json={
            "sku_key": "ultra_exclusive_admin",
            "channel": "taobao",
            "count": 1,
            "exclusive_tier": "invalid_tier",
        },
    )
    assert bres_invalid.status_code == 422
    assert bres_invalid.json()["error_code"] == "INVALID_EXCLUSIVE_TIER"

    with pytest.raises(ValueError, match="INVALID_EXCLUSIVE_TIER"):
        svc.batch("ultra_exclusive_admin", "taobao", 1, None, "bad", exclusive_tier="bad")
    with pytest.raises(ValueError, match="EXCLUSIVE_TIER_NOT_SUPPORTED"):
        svc.batch("ultra_shared_slot", "taobao", 1, None, "bad", exclusive_tier="vip")

    batches_resp = client.get("/api/v1/admin/batches", headers=ADMIN)
    assert batches_resp.status_code == 200, batches_resp.text
    by_label = {item["batch_label"]: item for item in batches_resp.json()["items"]}
    assert by_label["tier-batch-standard"]["exclusive_tier"] == "standard"
    assert by_label["tier-batch-vip"]["exclusive_tier"] == "vip"
    assert by_label["tier-batch-vip_pro"]["exclusive_tier"] == "vip_pro"
    assert by_label["tier-batch-auto"]["exclusive_tier"] is None
    assert by_label["16688-vip-skip"]["exclusive_tier"] == "vip"
    assert by_label["16688-std-push"]["exclusive_tier"] == "standard"


def test_legacy_db_schema_migrates_exclusive_tier_idempotently(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.sqlite3"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE codes (
                code TEXT PRIMARY KEY, sku_key TEXT NOT NULL, channel TEXT NOT NULL,
                batch_id TEXT, external_order_id TEXT, remark TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL, buyer_email TEXT, buyer_email_masked TEXT,
                idempotency_key TEXT, request_payload_json TEXT, upstream_order_code TEXT,
                upstream_status TEXT, cost_usd REAL, delivery_json TEXT, warranty_json TEXT,
                screenshot_path TEXT, screenshot_content_type TEXT, screenshot_size INTEGER,
                last_error_code TEXT, last_error_message TEXT, last_polled_at TEXT,
                submitted_at TEXT, completed_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE batches (
                batch_id TEXT PRIMARY KEY, sku_key TEXT NOT NULL, channel TEXT NOT NULL,
                goods_no TEXT, batch_label TEXT NOT NULL, count INTEGER NOT NULL, created_at TEXT NOT NULL
            );
            """
        )
        ts = now_iso()
        conn.execute(
            "INSERT INTO batches(batch_id, sku_key, channel, goods_no, batch_label, count, created_at) VALUES(?,?,?,?,?,?,?)",
            ("B-LEGACY-1", "ultra_exclusive_admin", "taobao", None, "legacy-batch", 1, ts),
        )
        conn.execute(
            "INSERT INTO codes(code, sku_key, channel, batch_id, external_order_id, remark, status, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            ("U20E-LEGA-CY01", "ultra_exclusive_admin", "taobao", "B-LEGACY-1", "", "", "unused", ts, ts),
        )
        conn.commit()
    finally:
        conn.close()

    ledger = Ledger(str(db_path))
    ledger2 = Ledger(str(db_path))
    with ledger2.connect() as c:
        code_cols = {r["name"] for r in c.execute("PRAGMA table_info(codes)")}
        batch_cols = {r["name"] for r in c.execute("PRAGMA table_info(batches)")}
    assert "exclusive_tier" in code_cols
    assert "exclusive_tier" in batch_cols

    legacy_row = ledger.get_code("U20E-LEGA-CY01")
    assert legacy_row is not None
    assert legacy_row["exclusive_tier"] is None

    batches = ledger.list_batches()
    assert len(batches) == 1
    assert batches[0]["batch_id"] == "B-LEGACY-1"
    assert batches[0]["exclusive_tier"] is None


def test_strict_single_tier_redeem_routing_and_preflight_exhaustion(components) -> None:
    app, settings, canboso, _, _ = components
    client = TestClient(app)
    ledger = app.state.ledger
    svc = app.state.service
    sku = ledger.get_sku("ultra_exclusive_admin")

    std_pid = settings.exclusive_admin_standard_product_id
    vip_pid = settings.exclusive_admin_vip_product_id
    vip_pro_pid = settings.exclusive_admin_vip_pro_product_id

    code_std_ok = _issue_code(client, exclusive_tier="standard").json()["code"]
    r_std = client.post(
        f"/api/v1/public/codes/{code_std_ok}/redeem",
        json={"buyer_email": "std.ok@gmail.com", "preflight_confirmed": True},
    )
    assert r_std.status_code == 200, r_std.text
    row_std = ledger.get_code(code_std_ok)
    assert row_std["status"] == "waiting_fulfillment"
    payload_std = json.loads(row_std["request_payload_json"])
    assert payload_std["selected_tier"] == "standard"
    assert payload_std["selected_product_id"] == std_pid
    assert payload_std["routing_reason"] == "tier_override:standard"

    canboso.products[std_pid]["availability"]["available"] = 0
    code_std_oos = _issue_code(client, exclusive_tier="standard").json()["code"]
    r_std_oos = client.post(
        f"/api/v1/public/codes/{code_std_oos}/redeem",
        json={"buyer_email": "std.oos@gmail.com", "preflight_confirmed": True},
    )
    assert r_std_oos.status_code == 200, r_std_oos.text
    row_std_oos = ledger.get_code(code_std_oos)
    assert row_std_oos["status"] == "needs_manual_review"
    assert row_std_oos["last_error_code"] == "UPSTREAM_OUT_OF_STOCK"
    assert "tier_override:standard:exhausted(standard:out_of_stock)" in row_std_oos["last_error_message"]
    assert row_std_oos["upstream_order_code"] is None

    ok_pre, reason_pre, _, _, meta_pre = svc._exclusive_admin_preflight(sku, tier_override="standard")
    assert ok_pre is False
    assert reason_pre == "UPSTREAM_OUT_OF_STOCK"
    assert meta_pre["selected_product_id"] == std_pid
    assert meta_pre["selected_max_cost_usd"] == pytest.approx(settings.exclusive_admin_standard_max_cost_usd)
    assert meta_pre["routing_reason"] == "tier_override:standard:exhausted(standard:out_of_stock)"
    canboso.products[std_pid]["availability"]["available"] = 100

    canboso.products[vip_pid]["availability"]["available"] = 0
    code_vip_oos = _issue_code(client, exclusive_tier="vip").json()["code"]
    r_vip_oos = client.post(
        f"/api/v1/public/codes/{code_vip_oos}/redeem",
        json={"buyer_email": "vip.oos@gmail.com", "preflight_confirmed": True},
    )
    assert r_vip_oos.status_code == 200, r_vip_oos.text
    row_vip_oos = ledger.get_code(code_vip_oos)
    assert row_vip_oos["status"] == "needs_manual_review"
    assert row_vip_oos["last_error_code"] == "UPSTREAM_OUT_OF_STOCK"
    assert "tier_override:vip:exhausted(vip:out_of_stock)" in row_vip_oos["last_error_message"]

    ok_vip, reason_vip, _, _, meta_vip = svc._exclusive_admin_preflight(sku, tier_override="vip")
    assert ok_vip is False
    assert reason_vip == "UPSTREAM_OUT_OF_STOCK"
    assert meta_vip["selected_product_id"] == vip_pid
    assert meta_vip["selected_max_cost_usd"] == pytest.approx(settings.exclusive_admin_vip_max_cost_usd)
    assert meta_vip["routing_reason"] == "tier_override:vip:exhausted(vip:out_of_stock)"
    canboso.products[vip_pid]["availability"]["available"] = 120

    code_pro_ok = _issue_code(client, exclusive_tier="vip_pro").json()["code"]
    r_pro_ok = client.post(
        f"/api/v1/public/codes/{code_pro_ok}/redeem",
        json={"buyer_email": "pro.ok@gmail.com", "preflight_confirmed": True},
    )
    assert r_pro_ok.status_code == 200, r_pro_ok.text
    row_pro_ok = ledger.get_code(code_pro_ok)
    assert row_pro_ok["status"] == "waiting_fulfillment"
    payload_pro = json.loads(row_pro_ok["request_payload_json"])
    assert payload_pro["selected_tier"] == "vip_pro"
    assert payload_pro["selected_product_id"] == vip_pro_pid
    assert payload_pro["routing_reason"] == "tier_override:vip_pro"

    orig_pro_price = canboso.products[vip_pro_pid]["price"]["amount"]
    canboso.products[vip_pro_pid]["price"]["amount"] = settings.exclusive_admin_vip_pro_max_cost_usd + 15.0
    code_pro_cap = _issue_code(client, exclusive_tier="vip_pro").json()["code"]
    r_pro_cap = client.post(
        f"/api/v1/public/codes/{code_pro_cap}/redeem",
        json={"buyer_email": "pro.cap@gmail.com", "preflight_confirmed": True},
    )
    assert r_pro_cap.status_code == 200, r_pro_cap.text
    row_pro_cap = ledger.get_code(code_pro_cap)
    assert row_pro_cap["status"] == "needs_manual_review"
    assert row_pro_cap["last_error_code"] == "PRICE_LIMIT_EXCEEDED"
    assert "tier_override:vip_pro:exhausted(vip_pro:price_limit" in row_pro_cap["last_error_message"]

    ok_pro, reason_pro, _, _, meta_pro = svc._exclusive_admin_preflight(sku, tier_override="vip_pro")
    assert ok_pro is False
    assert reason_pro == "PRICE_LIMIT_EXCEEDED"
    assert meta_pro["selected_product_id"] == vip_pro_pid
    assert meta_pro["selected_max_cost_usd"] == pytest.approx(settings.exclusive_admin_vip_pro_max_cost_usd)
    assert meta_pro["routing_reason"].startswith("tier_override:vip_pro:exhausted(")
    canboso.products[vip_pro_pid]["price"]["amount"] = orig_pro_price

    canboso.products[vip_pid]["availability"]["available"] = 0
    code_unbound = _issue_code(client, include_tier_key=False).json()["code"]
    r_unbound = client.post(
        f"/api/v1/public/codes/{code_unbound}/redeem",
        json={"buyer_email": "unbound.fb@gmail.com", "preflight_confirmed": True},
    )
    assert r_unbound.status_code == 200, r_unbound.text
    row_unbound = ledger.get_code(code_unbound)
    assert row_unbound["status"] == "waiting_fulfillment"
    payload_unbound = json.loads(row_unbound["request_payload_json"])
    assert payload_unbound["selected_tier"] == "standard"
    assert payload_unbound["selected_product_id"] == std_pid
    assert payload_unbound["routing_reason"].startswith("strategy:vip_first:fallback:standard")


def test_replay_with_bound_exclusive_tier_pre_purchase_and_idempotent_paths(components) -> None:
    app, settings, canboso, _, _ = components
    client = TestClient(app)
    ledger = app.state.ledger

    std_pid = settings.exclusive_admin_standard_product_id
    vip_pid = settings.exclusive_admin_vip_product_id

    patch_resp = client.patch(
        "/api/v1/admin/settings",
        headers=ADMIN,
        json={"exclusive_admin_tier_strategy": "standard_only"},
    )
    assert patch_resp.status_code == 200, patch_resp.text

    canboso.products[vip_pid]["availability"]["available"] = 0
    code_pre_default = _issue_code(client, exclusive_tier="vip").json()["code"]
    r_fail = client.post(
        f"/api/v1/public/codes/{code_pre_default}/redeem",
        json={"buyer_email": "pre.default@gmail.com", "preflight_confirmed": True},
    )
    assert r_fail.status_code == 200
    assert ledger.get_code(code_pre_default)["status"] == "needs_manual_review"

    canboso.products[vip_pid]["availability"]["available"] = 50
    retry_default = client.post(
        f"/api/v1/admin/codes/{code_pre_default}/retry",
        headers=ADMIN,
        json={"note": "retry_bound_default"},
    )
    assert retry_default.status_code == 200, retry_default.text
    row_default = ledger.get_code(code_pre_default)
    assert row_default["status"] == "waiting_fulfillment"
    payload_default = json.loads(row_default["request_payload_json"])
    assert payload_default["selected_tier"] == "vip"
    assert payload_default["selected_product_id"] == vip_pid

    canboso.products[vip_pid]["availability"]["available"] = 0
    code_pre_override = _issue_code(client, exclusive_tier="vip").json()["code"]
    client.post(
        f"/api/v1/public/codes/{code_pre_override}/redeem",
        json={"buyer_email": "pre.override@gmail.com", "preflight_confirmed": True},
    )
    assert ledger.get_code(code_pre_override)["status"] == "needs_manual_review"
    assert app.state.service.admin_detail(ledger.get_code(code_pre_override))["can_override_tier_before_purchase"]

    retry_override = client.post(
        f"/api/v1/admin/codes/{code_pre_override}/retry",
        headers=ADMIN,
        json={"tier_override": "standard", "note": "override_to_standard"},
    )
    assert retry_override.status_code == 200, retry_override.text
    row_override = ledger.get_code(code_pre_override)
    assert row_override["status"] == "waiting_fulfillment"
    payload_override = json.loads(row_override["request_payload_json"])
    assert payload_override["selected_tier"] == "standard"
    assert payload_override["selected_product_id"] == std_pid
    detail_override = client.get(f"/api/v1/admin/codes/{code_pre_override}", headers=ADMIN).json()
    assert detail_override["exclusive_tier"] == "vip"
    assert detail_override["selected_tier"] == "standard"

    canboso.products[vip_pid]["availability"]["available"] = 50
    code_idem_ok = _issue_code(client, exclusive_tier="vip").json()["code"]
    orig_payload = json.dumps(
        {
            "product_id": vip_pid,
            "quantity": 1,
            "customer_email": "idem.bound@gmail.com",
            "selected_tier": "vip",
            "selected_product_id": vip_pid,
        },
        ensure_ascii=False,
    )
    assert ledger.transition(
        code_idem_ok,
        "purchasing",
        "purchase_started",
        {
            "buyer_email": "idem.bound@gmail.com",
            "buyer_email_masked": mask_email("idem.bound@gmail.com"),
            "idempotency_key": "idem-bound-ok-1",
            "request_payload_json": orig_payload,
            "submitted_at": now_iso(),
        },
        ("unused",),
    )
    assert ledger.transition(
        code_idem_ok,
        "needs_manual_review",
        "upstream_purchase_unconfirmed",
        {
            "last_error_code": "UPSTREAM_ERROR",
            "last_error_message": "下单请求超时待确认",
        },
        ("purchasing",),
    )
    retry_idem = client.post(
        f"/api/v1/admin/codes/{code_idem_ok}/retry",
        headers=ADMIN,
        json={"force_new_order": False},
    )
    assert retry_idem.status_code == 200, retry_idem.text
    assert ledger.get_code(code_idem_ok)["status"] == "waiting_fulfillment"

    code_idem_conflict = _issue_code(client, exclusive_tier="vip").json()["code"]
    assert ledger.transition(
        code_idem_conflict,
        "purchasing",
        "purchase_started",
        {
            "buyer_email": "idem.conflict@gmail.com",
            "buyer_email_masked": mask_email("idem.conflict@gmail.com"),
            "idempotency_key": "idem-bound-conflict-1",
            "request_payload_json": orig_payload,
            "submitted_at": now_iso(),
        },
        ("unused",),
    )
    assert ledger.transition(
        code_idem_conflict,
        "needs_manual_review",
        "upstream_purchase_unconfirmed",
        {
            "last_error_code": "UPSTREAM_ERROR",
            "last_error_message": "下单请求超时待确认",
        },
        ("purchasing",),
    )
    retry_conflict = client.post(
        f"/api/v1/admin/codes/{code_idem_conflict}/retry",
        headers=ADMIN,
        json={"force_new_order": False, "tier_override": "vip_pro"},
    )
    assert retry_conflict.status_code == 409, retry_conflict.text
    assert retry_conflict.json()["error_code"] == "RETRY_NOT_AVAILABLE"


def test_overview_three_tier_status_and_admin_summary_quick_filter(components) -> None:
    app, settings, canboso, _, _ = components
    client = TestClient(app)
    ledger = app.state.ledger

    std_pid = settings.exclusive_admin_standard_product_id
    vip_pid = settings.exclusive_admin_vip_product_id
    vip_pro_pid = settings.exclusive_admin_vip_pro_product_id

    canboso.products[std_pid]["availability"] = {"available": None}
    canboso.products[vip_pid]["availability"] = {"available": 0}
    canboso.products[vip_pro_pid]["availability"] = {"available": 12}
    canboso.products[vip_pro_pid]["price"]["amount"] = settings.exclusive_admin_vip_pro_max_cost_usd + 10.0

    patch_resp = client.patch(
        "/api/v1/admin/settings",
        headers=ADMIN,
        json={"exclusive_admin_tier_strategy": "vip_pro_first"},
    )
    assert patch_resp.status_code == 200, patch_resp.text

    overview_resp = client.get("/api/v1/admin/overview", headers=ADMIN)
    assert overview_resp.status_code == 200, overview_resp.text
    skus = overview_resp.json()["skus"]
    excl = next(s for s in skus if s["sku_key"] == "ultra_exclusive_admin")
    shared = next(s for s in skus if s["sku_key"] == "ultra_shared_slot")

    assert "exclusive_tiers" not in shared
    for field in ("sku_key", "title", "product_type", "canboso_product_id", "current_price_usd", "max_cost_usd", "available", "is_available", "price_exceeded"):
        assert field in excl

    assert excl["exclusive_tier_strategy"] == "vip_pro_first"
    assert excl["exclusive_fulfillment_provider"] == "canboso"
    tiers = excl["exclusive_tiers"]
    assert [t["tier"] for t in tiers] == ["standard", "vip", "vip_pro"]

    expected_keys = {
        "tier",
        "product_id",
        "product_name",
        "current_price_usd",
        "max_cost_usd",
        "available",
        "is_available",
        "price_exceeded",
    }
    for t in tiers:
        assert set(t.keys()) == expected_keys

    std_tier, vip_tier, pro_tier = tiers
    assert std_tier["product_id"] == std_pid
    assert std_tier["product_name"] == canboso.products[std_pid]["name"]
    assert std_tier["current_price_usd"] == pytest.approx(canboso.products[std_pid]["price"]["amount"])
    assert std_tier["max_cost_usd"] == pytest.approx(settings.exclusive_admin_standard_max_cost_usd)
    assert std_tier["available"] is None
    assert std_tier["is_available"] is True
    assert std_tier["price_exceeded"] is False

    assert vip_tier["product_id"] == vip_pid
    assert vip_tier["available"] == 0
    assert vip_tier["is_available"] is False
    assert vip_tier["price_exceeded"] is False

    assert pro_tier["product_id"] == vip_pro_pid
    assert pro_tier["available"] == 12
    assert pro_tier["is_available"] is True
    assert pro_tier["price_exceeded"] is True

    removed_pro = canboso.products.pop(vip_pro_pid)
    try:
        overview_missing = client.get("/api/v1/admin/overview", headers=ADMIN).json()
        excl_missing = next(s for s in overview_missing["skus"] if s["sku_key"] == "ultra_exclusive_admin")
        missing_pro_tier = excl_missing["exclusive_tiers"][2]
        assert missing_pro_tier["tier"] == "vip_pro"
        assert missing_pro_tier["product_name"] == ""
        assert missing_pro_tier["current_price_usd"] is None
        assert missing_pro_tier["available"] is None
        assert missing_pro_tier["is_available"] is False
        assert missing_pro_tier["price_exceeded"] is False
    finally:
        canboso.products[vip_pro_pid] = removed_pro

    canboso.products[vip_pid]["availability"] = {"available": 100}
    canboso.products[vip_pro_pid]["price"]["amount"] = 95.28
    client.patch("/api/v1/admin/settings", headers=ADMIN, json={"exclusive_admin_tier_strategy": "vip_first"})

    code_bound_vip = _issue_code(
        client,
        external_order_id="TB-BOUND-VIP",
        exclusive_tier="vip",
    ).json()["code"]
    code_bound_pro_stock = _issue_code(client, exclusive_tier="vip_pro").json()["code"]
    code_routed_vip = _issue_code(client, include_tier_key=False).json()["code"]
    assert client.post(
        f"/api/v1/public/codes/{code_routed_vip}/redeem",
        json={"buyer_email": "routed.vip@gmail.com", "preflight_confirmed": True},
    ).status_code == 200
    code_bound_std = _issue_code(client, exclusive_tier="standard").json()["code"]
    assert client.post(
        f"/api/v1/public/codes/{code_bound_std}/redeem",
        json={"buyer_email": "bound.std@gmail.com", "preflight_confirmed": True},
    ).status_code == 200

    qf_resp = client.get("/api/v1/admin/codes?quick_filter=exclusive_vip&page_size=50", headers=ADMIN)
    assert qf_resp.status_code == 200, qf_resp.text
    qf_items = {item["code"]: item for item in qf_resp.json()["items"]}
    assert code_bound_vip in qf_items
    assert qf_items[code_bound_vip]["exclusive_tier"] == "vip"
    assert qf_items[code_bound_vip]["selected_tier"] is None
    assert code_routed_vip in qf_items
    assert qf_items[code_routed_vip]["exclusive_tier"] is None
    assert qf_items[code_routed_vip]["selected_tier"] == "vip"
    assert code_bound_std not in qf_items

    qf_stock = client.get(
        "/api/v1/admin/codes?status=in_stock&quick_filter=exclusive_vip&page_size=50",
        headers=ADMIN,
    )
    assert qf_stock.status_code == 200, qf_stock.text
    stock_codes = {item["code"] for item in qf_stock.json()["items"]}
    assert code_bound_pro_stock in stock_codes

    std_detail = client.get(f"/api/v1/admin/codes/{code_bound_std}", headers=ADMIN).json()
    assert std_detail["exclusive_tier"] == "standard"
    assert std_detail["selected_tier"] == "standard"
    assert ledger.get_code(code_bound_std)["exclusive_tier"] == "standard"


@pytest.mark.parametrize("legacy", [False, True])
def test_idempotent_retry_preflights_previous_purchase_tier(components, legacy: bool) -> None:
    app, settings, canboso, _, _ = components
    client = TestClient(app)
    ledger = app.state.ledger
    std_pid = settings.exclusive_admin_standard_product_id
    vip_pid = settings.exclusive_admin_vip_product_id
    canboso.products[vip_pid]["availability"]["available"] = 10 if legacy else 0
    canboso.products[std_pid]["availability"]["available"] = 25
    code_shifted = _issue_code(client, exclusive_tier=None if legacy else "vip").json()["code"]
    shifted_payload = json.dumps(
        {
            "product_id": std_pid,
            "quantity": 1,
            "customer_email": "shifted.idem@gmail.com",
            **({} if legacy else {"selected_tier": "standard", "selected_product_id": std_pid}),
        },
        ensure_ascii=False,
    )
    assert ledger.transition(
        code_shifted,
        "purchasing",
        "purchase_started",
        {
            "buyer_email": "shifted.idem@gmail.com",
            "buyer_email_masked": mask_email("shifted.idem@gmail.com"),
            "idempotency_key": "idem-shifted-std-1",
            "request_payload_json": shifted_payload,
            "submitted_at": now_iso(),
        },
        ("unused",),
    )
    assert ledger.transition(
        code_shifted,
        "needs_manual_review",
        "upstream_purchase_unconfirmed",
        {
            "last_error_code": "UPSTREAM_ERROR",
            "last_error_message": "下单请求超时待确认",
        },
        ("purchasing",),
    )
    assert not app.state.service.admin_detail(ledger.get_code(code_shifted))["can_override_tier_before_purchase"]
    retry_shifted = client.post(
        f"/api/v1/admin/codes/{code_shifted}/retry",
        headers=ADMIN,
        json={"force_new_order": False},
    )
    assert retry_shifted.status_code == 200, retry_shifted.text
    assert ledger.get_code(code_shifted)["status"] == "waiting_fulfillment"
    assert canboso.idempotent["idem-shifted-std-1"]["order"]["productId"] == std_pid
    audit_reasons = [event["reason"] for event in ledger.audit(code_shifted)]
    assert any("exclusive_tier_routed:tier=standard" in reason for reason in audit_reasons)
    assert not any("exclusive_tier_routed:tier=vip" in reason for reason in audit_reasons)


def test_bound_tier_does_not_override_duration_guard(components) -> None:
    app, settings, canboso, _, _ = components
    client = TestClient(app)
    ledger = app.state.ledger
    vip_pid = settings.exclusive_admin_vip_product_id
    canboso.products[vip_pid]["availability"]["available"] = 50
    orig_vip_name = canboso.products[vip_pid]["name"]
    try:
        canboso.products[vip_pid]["name"] = "Google AI Ultra 2 Months VIP"
        code_disallowed = _issue_code(client, exclusive_tier="vip").json()["code"]
        r_block = client.post(
            f"/api/v1/public/codes/{code_disallowed}/redeem",
            json={"buyer_email": "disallowed.vip@gmail.com", "preflight_confirmed": True},
        )
        assert r_block.status_code == 200
        assert ledger.get_code(code_disallowed)["status"] == "needs_manual_review"
        assert ledger.get_code(code_disallowed)["last_error_code"] == "PRICE_LIMIT_EXCEEDED"

        retry_implicit = client.post(
            f"/api/v1/admin/codes/{code_disallowed}/retry",
            headers=ADMIN,
            json={"override_price_limit": True},
        )
        assert retry_implicit.status_code == 503, retry_implicit.text
        assert retry_implicit.json()["error_code"] == "PRICE_LIMIT_EXCEEDED"

        retry_explicit = client.post(
            f"/api/v1/admin/codes/{code_disallowed}/retry",
            headers=ADMIN,
            json={"override_price_limit": True, "tier_override": "vip"},
        )
        assert retry_explicit.status_code == 200, retry_explicit.text
        assert ledger.get_code(code_disallowed)["status"] == "waiting_fulfillment"
    finally:
        canboso.products[vip_pid]["name"] = orig_vip_name


def test_low_balance_recovery_uses_bound_tier_price(components) -> None:
    app, _, canboso, _, _ = components
    client = TestClient(app)
    ledger = app.state.ledger
    svc = app.state.service
    orig_balance = canboso.balance
    try:
        canboso.balance = 50.0
        code_lb_vip = _issue_code(client, exclusive_tier="vip").json()["code"]
        r_lb = client.post(
            f"/api/v1/public/codes/{code_lb_vip}/redeem",
            json={"buyer_email": "lowbal.vip@gmail.com", "preflight_confirmed": True},
        )
        assert r_lb.status_code == 200
        assert ledger.get_code(code_lb_vip)["status"] == "needs_manual_review"
        assert ledger.get_code(code_lb_vip)["last_error_code"] == "LOW_BALANCE"

        recovered_mid = svc.recover_low_balance_codes(balance_usd=72.0)
        assert code_lb_vip not in recovered_mid["recovered_codes"]
        assert ledger.get_code(code_lb_vip)["status"] == "needs_manual_review"

        recovered_ok = svc.recover_low_balance_codes(balance_usd=85.0)
        assert code_lb_vip in recovered_ok["recovered_codes"]
        assert ledger.get_code(code_lb_vip)["status"] == "unused"
    finally:
        canboso.balance = orig_balance
