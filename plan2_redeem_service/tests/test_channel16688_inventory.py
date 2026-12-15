import json
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from backend.agiso import DryRunAgisoClient
from backend.app import create_app
from backend.config import Settings
from backend.gateways import DryRun16688, DryRunCanboso, UpstreamError
from backend.service import SKUS


GOODS = "G10000001"
SKU = "ultra_shared_slot"


def make_service(tmp_path, rules=()):
    settings = Settings(
        db_path=str(tmp_path / "redeem.sqlite3"),
        storage_dir=str(tmp_path / "private"),
        admin_token="test-admin",
        execution_mode="dry_run",
        channel16688_restock_enabled=True,
        channel16688_restock_rules_json=json.dumps(rules),
    )
    return create_app(settings, canboso=DryRunCanboso(), channel=DryRun16688()).state.service


def test_16688_live_batch_exists_in_ledger_before_inventory_upload_and_is_not_exported(tmp_path):
    svc = make_service(tmp_path)
    svc.settings.execution_mode = "live"

    class Reading16688(DryRun16688):
        def stock_secret_add(self, goods_no, content):
            codes = [line.split("：", 1)[1] for line in content.splitlines() if line.startswith("兑换码：")]
            assert len(codes) == 2
            assert all(svc.ledger.get_code(code)["status"] == "unused" for code in codes)
            return super().stock_secret_add(goods_no, content)

    svc.channel = Reading16688()
    result = svc.batch(SKU, "16688", 2, GOODS, "")
    assert result["count"] == 2
    assert result["codes"] == []
    assert not result["export_lines_code_only"]
    assert not result["export_lines_with_url"]
    with closing(svc.ledger.connect()) as conn:
        assert [r[0] for r in conn.execute("SELECT reason FROM audit_events")] == ["issued", "issued"]


def test_16688_partial_upload_is_uncertain_and_leaves_original_batch_for_reconciliation(tmp_path):
    svc = make_service(tmp_path)

    class Partial16688(DryRun16688):
        def stock_secret_add(self, goods_no, content):
            return super().stock_secret_add(goods_no, content.split("\n\n")[0])

    svc.channel = Partial16688()
    with pytest.raises(UpstreamError) as exc:
        svc.batch(SKU, "16688", 2, GOODS, "")
    assert not exc.value.rejected
    assert len(svc.channel.stock[GOODS]) == 1
    with closing(svc.ledger.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM codes WHERE status='unused'").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM batches").fetchone()[0] == 1


def test_16688_restock_reports_consumed_and_duplicate_cards_without_changing_platform_stock(tmp_path):
    rules = [{"sku_key": SKU, "goods_no": GOODS, "min_stock": 1, "target_stock": 2, "max_push": 10, "enabled": True}]
    svc = make_service(tmp_path, rules)
    svc.channel = channel = DryRun16688()
    good_codes = svc.batch(SKU, "16688", 50, GOODS, "")["codes"]
    used, sold = svc.batch(SKU, "16688", 2, GOODS, "")["codes"]
    used_item, sold_item = channel.stock[GOODS][-2:]
    assert used in used_item["secret_code"]
    with svc.ledger.transaction(immediate=True) as conn:
        conn.execute("UPDATE codes SET status='completed' WHERE code IN (?,?)", (used, sold))
    sold_item.update(status=2, trade_no="SOLD-1")
    channel.stock_secret_add(GOODS, f"PREFIX-{used}")
    partial_match = channel.stock[GOODS][-1]
    channel.stock_secret_add(GOODS, f"兑换码：{good_codes[0]}")
    duplicate = channel.stock[GOODS][-1]
    before = svc.check_and_restock_channel16688_cards(dry_check=True, sync_sold=False)
    assert before["stock_conflicts"] == 0 and used_item["status"] == 0

    result = svc.check_and_restock_channel16688_cards(sync_sold=False)
    assert result["stock_conflicts"] == 2
    assert result["items"][0]["action"] == "stock_conflict"
    assert result["total_pushed"] == 0
    assert used_item["status"] == 0 and sold_item["status"] == 2 and partial_match["status"] == 0
    assert channel.stock[GOODS][0]["status"] == 0 and duplicate["status"] == 0
    assert all(svc.ledger.get_code(code)["status"] == "unused" for code in good_codes)


def test_legacy_resold_16688_card_hides_original_exclusive_credentials_after_late_sale_import(tmp_path):
    svc = make_service(tmp_path)
    row = svc.issue("ultra_exclusive_admin", "16688", goods_no=GOODS)
    code = row["code"]
    svc.ledger.transition(code, "purchasing", "admin_manual_canboso_purchase_16688_api_paused", allowed=("unused",))
    svc.ledger.transition(
        code, "completed", "exclusive_delivered", allowed=("purchasing",),
        updates={"delivery_json": json.dumps({"account_text": "prior@example.net", "password": "mock-password"})},
    )
    svc.ledger.transition(
        code, "completed", "channel16688_sold_sync", allowed=("completed",),
        updates={"external_order_id": "COURSE-ORDER-1"},
    )

    public = svc.public_row(svc.ledger.get_code(code))
    assert public["status"] == "needs_manual_review"
    assert public["buyer_email_masked"] is None
    assert public["delivery"] is None and public["warranty"] is None
    assert svc.warranty(code, "buyer@example.net", None, "")[1] == "WARRANTY_NOT_ALLOWED"
    assert svc.ledger.get_code(code)["status"] == "completed"


def test_16688_skip_channel_push_two_phase_browser_import_and_confirm(tmp_path):
    settings = Settings(
        db_path=str(tmp_path / "redeem.sqlite3"),
        storage_dir=str(tmp_path / "private"),
        admin_token="test-admin",
        execution_mode="live",
        public_base_url="https://redeem.example.com",
    )

    class Paused16688(DryRun16688):
        def stock_secret_add(self, goods_no, content):
            raise UpstreamError(503, "短时间OpenAPI不再恢复", rejected=False)

        def verify_order(self, code, goods_no):
            raise UpstreamError(503, "短时间OpenAPI不再恢复", rejected=False)

    app = create_app(settings, canboso=DryRunCanboso(), channel=Paused16688())
    headers = {"Authorization": "Bearer test-admin"}
    with TestClient(app) as client:
        batch_resp = client.post(
            "/api/v1/admin/codes/batch",
            headers=headers,
            json={
                "sku_key": "gpt_plus_ggpay",
                "channel": "16688",
                "count": 2,
                "goods_no": "G81569337",
                "batch_label": "smart-browser-import",
                "skip_channel_push": True,
            },
        )
        assert batch_resp.status_code == 201
        body = batch_resp.json()
        assert body["import_confirmed"] is False
        assert body["goods_no"] == "G81569337"
        assert len(body["codes"]) == 2
        assert "\n\n" in body["export_lines_16688_multiline"]
        code0 = body["codes"][0]
        assert f"提货链接：https://redeem.example.com/r/{code0}\n兑换码：{code0}" in body["export_lines_16688_multiline"]

        # Before confirm-import, unconfirmed browser batch cannot be redeemed while OpenAPI is paused
        pre_redeem = client.post(f"/api/v1/public/codes/{code0}/redeem", json={"preflight_confirmed": True})
        assert pre_redeem.status_code == 503
        assert pre_redeem.json()["error_code"] == "CHANNEL16688_STOCK_IMPORT_PENDING"

        # Confirm import after browser verification
        confirm_resp = client.post(
            f"/api/v1/admin/channel16688/batches/{body['batch_id']}/confirm-import",
            headers=headers,
        )
        assert confirm_resp.status_code == 200
        confirm_body = confirm_resp.json()
        assert confirm_body["batch_id"] == body["batch_id"]
        assert confirm_body["confirmed_count"] == 2
        assert confirm_body["unused_count"] == 2

        # After confirm-import, remark is cleared and audit reason becomes 'issued'
        row = app.state.service.ledger.get_code(code0)
        assert row["remark"] == ""
        with closing(app.state.service.ledger.connect()) as conn:
            reasons = [r[0] for r in conn.execute("SELECT reason FROM audit_events WHERE code=?", (code0,))]
            assert reasons == ["issued"]

        # After confirm-import, redemption is unblocked even while 16688 OpenAPI stays paused
        post_redeem = client.post(f"/api/v1/public/codes/{code0}/redeem", json={"preflight_confirmed": True})
        assert post_redeem.status_code == 200
        assert post_redeem.json()["status"] in {"waiting_fulfillment", "completed", "delivered_pending_warranty"}

        # Unknown or non-16688 batch returns clean error
        assert client.post("/api/v1/admin/channel16688/batches/B-MISSING/confirm-import", headers=headers).status_code == 404
        tb_batch = client.post(
            "/api/v1/admin/codes/batch",
            headers=headers,
            json={"sku_key": "gpt_plus_ggpay", "channel": "taobao", "count": 1},
        ).json()
        assert client.post(
            f"/api/v1/admin/channel16688/batches/{tb_batch['batch_id']}/confirm-import",
            headers=headers,
        ).status_code == 422


def test_16688_reclaim_codes_enforces_strict_safety_guards(tmp_path):
    settings = Settings(
        db_path=str(tmp_path / "redeem.sqlite3"),
        storage_dir=str(tmp_path / "private"),
        admin_token="test-admin",
        execution_mode="dry_run",
    )
    app = create_app(settings, canboso=DryRunCanboso(), channel=DryRun16688())
    svc = app.state.service
    headers = {"Authorization": "Bearer test-admin"}
    with TestClient(app) as client:
        c16688_ok = svc.issue("gpt_plus_ggpay", "16688", goods_no="G81569337")["code"]
        c16688_bound = svc.issue("gpt_plus_ggpay", "16688", goods_no="G81569337", external_order_id="ORD-999")["code"]
        c16688_other_goods = svc.issue("gpt_plus_apple", "16688", goods_no="G92514493")["code"]
        c16688_done = svc.issue("gpt_plus_ggpay", "16688", goods_no="G81569337")["code"]
        with svc.ledger.transaction(immediate=True) as conn:
            conn.execute("UPDATE codes SET status='completed' WHERE code=?", (c16688_done,))
        c_taobao = svc.issue("gpt_plus_ggpay", "taobao")["code"]
        c_ldxp = svc.issue("gpt_plus_ggpay", "ldxp")["code"]

        resp = client.post(
            "/api/v1/admin/channel16688/reclaim-codes",
            headers=headers,
            json={
                "goods_no": "G81569337",
                "reason": "智能收卡压降",
                "codes": [c16688_ok, c16688_bound, c16688_other_goods, c16688_done, c_taobao, c_ldxp, "NOT-EXIST"],
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["requested_count"] == 7
        assert body["revoked_count"] == 1
        assert body["skipped_count"] == 6
        skip_reasons = {item["reason"] for item in body["skipped"]}
        assert skip_reasons == {
            "EXTERNAL_ORDER_BOUND",
            "GOODS_NO_MISMATCH",
            "STATUS_COMPLETED",
            "NON_16688_CHANNEL",
            "CODE_NOT_FOUND",
        }
        assert svc.ledger.get_code(c16688_ok)["status"] == "revoked"
        assert svc.ledger.get_code(c16688_bound)["status"] == "unused"
        assert svc.ledger.get_code(c16688_other_goods)["status"] == "unused"
        assert svc.ledger.get_code(c16688_done)["status"] == "completed"
        assert svc.ledger.get_code(c_taobao)["status"] == "unused"
        assert svc.ledger.get_code(c_ldxp)["status"] == "unused"

        # Second call is idempotent on already-revoked code
        again = client.post(
            "/api/v1/admin/channel16688/reclaim-codes",
            headers=headers,
            json={"goods_no": "G81569337", "codes": [c16688_ok]},
        ).json()
        assert again["revoked_count"] == 0
        assert again["already_revoked_count"] == 1


def test_restock_respects_upstream_stock_cap_and_price_limit(tmp_path):
    rules_16688 = [
        {"sku_key": "gpt_plus_ggpay", "goods_no": "G81569337", "min_stock": 5, "target_stock": 15, "max_push": 20, "enabled": True},
        {"sku_key": "gpt_plus_apple", "goods_no": "G92514493", "min_stock": 5, "target_stock": 15, "max_push": 20, "enabled": True},
        {"sku_key": "capcut_pro_30d", "goods_no": "G14859982", "min_stock": 5, "target_stock": 15, "max_push": 20, "enabled": True},
    ]
    rules_agiso = [
        {"sku_key": "gpt_plus_ggpay", "cpc_id": 3009999, "min_stock": 5, "target_stock": 15, "max_push": 20, "enabled": True},
    ]
    canboso = DryRunCanboso()
    # ggpay: upstream has 7 left, and ldxp already holds 3 unused -> headroom is 4
    canboso.products["6ae0c5f5c0080f9e151d5c21"]["availability"]["available"] = 7
    # apple: upstream is out of stock (0)
    canboso.products["6ac74ac2247ad165e50456de"]["availability"]["available"] = 0
    # capcut: upstream price exceeds max_cost_usd ($1.80)
    canboso.products[SKUS["capcut_pro_30d"]["product_id"]]["price"]["amount"] = 3.20

    settings = Settings(
        db_path=str(tmp_path / "redeem.sqlite3"),
        storage_dir=str(tmp_path / "private"),
        admin_token="test-admin",
        execution_mode="dry_run",
        channel16688_restock_enabled=True,
        channel16688_restock_rules_json=json.dumps(rules_16688),
        agiso_restock_enabled=True,
        agiso_restock_rules_json=json.dumps(rules_agiso),
    )
    agiso = DryRunAgisoClient()
    agiso.storage[3009999] = 0
    svc = create_app(settings, canboso=canboso, channel=DryRun16688(), agiso=agiso).state.service
    # Pre-issue 3 ldxp unused codes for ggpay
    svc.batch("gpt_plus_ggpay", "ldxp", 3, None, "ldxp-reserve")

    res = svc.check_and_restock_channel16688_cards(sync_sold=False)
    by_sku = {item["sku_key"]: item for item in res["items"]}
    assert by_sku["gpt_plus_ggpay"]["action"] == "restocked"
    assert by_sku["gpt_plus_ggpay"]["pushed_count"] == 4
    assert by_sku["gpt_plus_apple"]["action"] == "upstream_blocked"
    assert by_sku["gpt_plus_apple"]["block_reason"] == "upstream_out_of_stock"
    assert by_sku["capcut_pro_30d"]["action"] == "upstream_blocked"
    assert by_sku["capcut_pro_30d"]["block_reason"] == "price_limit_exceeded"

    # Now all 7 upstream units of ggpay are covered (3 ldxp + 4 on 16688); Agiso restock must block!
    agiso_res = svc.check_and_restock_agiso_cards()
    assert agiso_res["total_pushed"] == 0
    assert agiso_res["items"][0]["action"] == "upstream_blocked"
    assert agiso_res["items"][0]["block_reason"] == "upstream_capacity_full"
