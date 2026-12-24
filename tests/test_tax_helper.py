import csv
import io
import zipfile
from datetime import date
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlalchemy.orm import sessionmaker

from app import db as db_mod
from app import tax_helper
from app.auth import passwords
from app.db import Base, get_db, make_engine
from app.main import app
from app.models import (
    Adjustment,
    CardMatch,
    CardPurchase,
    ImportBatch,
    Membership,
    OrderItem,
    Store,
    User,
    now_iso,
)


@pytest.fixture
def client(tmp_path):
    engine = make_engine("sqlite:///" + (tmp_path / "tax.db").as_posix())
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as db:
        db.add_all(
            [
                Store(id=1, name="小猫AI工作室"),
                Store(id=2, name="其他店铺"),
                User(
                    id=1,
                    username="owner",
                    password_hash=passwords.hash("correct-password"),
                    is_admin=True,
                ),
            ]
        )
        db.flush()
        db.add(Membership(user_id=1, store_id=1))
        db.commit()

    def override():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override
    with TestClient(app) as test_client:
        yield test_client, factory
    app.dependency_overrides.clear()
    engine.dispose()


def _auth(client: TestClient) -> dict[str, str]:
    resp = client.post("/api/login", json={"username": "owner", "password": "correct-password"})
    assert resp.status_code == 200
    return {"X-CSRF-Token": resp.json()["csrf"]}


def _seed_batch(db, store_id: int, kind: str = "orders") -> int:
    batch = ImportBatch(
        store_id=store_id,
        kind=kind,
        channel="qianniu",
        file_hash=f"hash-{store_id}-{kind}-{now_iso()}",
        status="committed",
        row_count=1,
        created_at=now_iso(),
        committed_at=now_iso(),
    )
    db.add(batch)
    db.flush()
    return batch.id


def test_tax_entities_defaults_crud_and_isolation(client):
    c, _ = client
    assert c.get("/api/stores/1/tax-entities").status_code == 401
    assert c.get("/api/stores/1/tax-helper/summary").status_code == 401

    headers = _auth(c)
    assert c.get("/api/stores/2/tax-entities", headers=headers).status_code == 403
    assert c.get("/api/stores/2/tax-helper/summary", headers=headers).status_code == 403
    assert c.put("/api/stores/1/tax-entities", json={"default_tax_entity": "personal"}).status_code == 403

    default_res = c.get("/api/stores/1/tax-entities", headers=headers)
    assert default_res.status_code == 200
    body = default_res.json()
    assert body["default_tax_entity"] == "personal"
    assert body["channel_map"]["qianniu"] == "personal"
    assert body["channel_map"]["16688"] == "personal"
    assert body["channel_map"]["ldxp"] == "personal"

    update_res = c.put(
        "/api/stores/1/tax-entities",
        headers=headers,
        json={
            "default_tax_entity": "personal",
            "channel_tax_entities": {"qianniu": "sole_proprietor", "16688": "personal"},
            "tax_entity_name": "测试个体工作室（个体工商户）",
        },
    )
    assert update_res.status_code == 200
    updated = update_res.json()
    assert updated["tax_entity_name"] == "测试个体工作室（个体工商户）"
    assert updated["channel_map"]["qianniu"] == "sole_proprietor"
    assert updated["channel_map"]["16688"] == "personal"

    bad_res = c.put(
        "/api/stores/1/tax-entities",
        headers=headers,
        json={"default_tax_entity": "invalid_entity"},
    )
    assert bad_res.status_code == 400


def test_quarterly_copy_card_fx_expenses_and_missing_cost_alert(client):
    c, factory = client
    headers = _auth(c)

    assert (
        c.put(
            "/api/stores/1/tax-entities",
            headers=headers,
            json={
                "default_tax_entity": "personal",
                "channel_tax_entities": {"qianniu": "sole_proprietor", "16688": "personal"},
                "tax_entity_name": "示例智能工作室（个体工商户）",
            },
        ).status_code
        == 200
    )

    with factory() as db:
        order_batch = _seed_batch(db, 1, "orders")
        purchase_batch = _seed_batch(db, 1, "card_purchases")

        db.add_all(
            [
                # Q4 qianniu order 1: gross 200.00, refund 20.00 -> net 180.00, overseas cost $10 @ 7.20 = 72.00
                OrderItem(
                    store_id=1,
                    batch_id=order_batch,
                    channel="qianniu",
                    item_external_id="qn-item-1",
                    order_external_id="qn-ord-1",
                    sku="GPT-PLUS",
                    product_title="GPT Plus 30天",
                    quantity=1,
                    paid_at="2026-11-10 10:00:00",
                    status="completed",
                    fulfillment_status="shipped",
                    payment_fen=20000,
                    payment_basis="gross",
                    refund_status="success",
                    refund_snapshot_fen=2000,
                    cost_fen=7200,
                ),
                # Q4 qianniu order 2: gross 300.00, overseas cost $30 @ 7.40 = 222.00 + order fee 5.00
                OrderItem(
                    store_id=1,
                    batch_id=order_batch,
                    channel="qianniu",
                    item_external_id="qn-item-2",
                    order_external_id="qn-ord-2",
                    sku="GEMINI-PRO",
                    product_title="Gemini Pro",
                    quantity=1,
                    paid_at="2026-12-05 14:30:00",
                    status="completed",
                    fulfillment_status="shipped",
                    payment_fen=30000,
                    payment_basis="gross",
                    refund_status="none",
                    cost_fen=22200,
                ),
                # Q4 qianniu order 3: missing cost -> triggers red missing-cost alert
                OrderItem(
                    store_id=1,
                    batch_id=order_batch,
                    channel="qianniu",
                    item_external_id="qn-item-3",
                    order_external_id="qn-ord-3",
                    sku="CLAUDE-PRO",
                    product_title="Claude Pro",
                    quantity=1,
                    paid_at="2026-12-20 09:00:00",
                    status="completed",
                    fulfillment_status="shipped",
                    payment_fen=10000,
                    payment_basis="gross",
                    refund_status="none",
                    cost_fen=None,
                ),
                # Q4 qianniu order 4: unshipped full refund -> auto_zero_cost, must NOT trigger missing-cost alert
                OrderItem(
                    store_id=1,
                    batch_id=order_batch,
                    channel="qianniu",
                    item_external_id="qn-item-4",
                    order_external_id="qn-ord-4",
                    sku="GPT-PLUS",
                    product_title="未发货秒退单",
                    quantity=1,
                    paid_at="2026-12-21 11:00:00",
                    status="closed",
                    fulfillment_status="unshipped",
                    payment_fen=8000,
                    payment_basis="gross",
                    refund_status="success",
                    refund_snapshot_fen=8000,
                    cost_fen=None,
                ),
                # Q4 qianniu unpaid order -> skipped completely
                OrderItem(
                    store_id=1,
                    batch_id=order_batch,
                    channel="qianniu",
                    item_external_id="qn-item-unpaid",
                    order_external_id="qn-ord-unpaid",
                    sku="GPT-PLUS",
                    product_title="未付款单",
                    quantity=1,
                    paid_at="2026-12-22 12:00:00",
                    status="unpaid",
                    fulfillment_status="unshipped",
                    payment_fen=99900,
                    payment_basis="gross",
                    refund_status="none",
                    cost_fen=None,
                ),
                # Q3 qianniu order -> outside 2026Q4
                OrderItem(
                    store_id=1,
                    batch_id=order_batch,
                    channel="qianniu",
                    item_external_id="qn-item-q3",
                    order_external_id="qn-ord-q3",
                    sku="GPT-PLUS",
                    product_title="上季度订单",
                    quantity=1,
                    paid_at="2026-09-30 23:00:00",
                    status="completed",
                    fulfillment_status="shipped",
                    payment_fen=50000,
                    payment_basis="gross",
                    refund_status="none",
                    cost_fen=10000,
                ),
                # Q4 16688 personal order -> excluded when entity=sole_proprietor, included in personal/all
                OrderItem(
                    store_id=1,
                    batch_id=order_batch,
                    channel="16688",
                    item_external_id="c16688-item-1",
                    order_external_id="c16688-ord-1",
                    sku="G-SKU-1",
                    product_title="16688 个人渠道单",
                    quantity=1,
                    paid_at="2026-12-15 16:00:00",
                    status="completed",
                    fulfillment_status="shipped",
                    payment_fen=15000,
                    payment_basis="gross",
                    refund_status="none",
                    cost_fen=5000,
                ),
            ]
        )
        db.flush()

        p1 = CardPurchase(
            store_id=1,
            batch_id=purchase_batch,
            source="tg_fatbunny",
            purchase_external_id="FB-001",
            product_title="GPT Plus USD",
            quantity=1,
            paid_at="2026-11-10 09:50:00",
            status="已支付",
            amount_fen=7200,
            refund_fen=0,
            original_currency="USD",
            original_amount="10.00",
            fx_rate="7.20",
            raw_data={},
        )
        p2 = CardPurchase(
            store_id=1,
            batch_id=purchase_batch,
            source="tg_canboso",
            purchase_external_id="CB-002",
            product_title="Gemini Pro USD",
            quantity=1,
            paid_at="2026-12-05T14:20:00",
            status="已支付",
            amount_fen=22200,
            refund_fen=0,
            original_currency="USD",
            original_amount="30.00",
            fx_rate="7.40",
            raw_data={},
        )
        p_unmatched = CardPurchase(
            store_id=1,
            batch_id=purchase_batch,
            source="tg_canboso",
            purchase_external_id="CB-UNMATCHED",
            product_title="待配对海外单",
            quantity=1,
            paid_at="2026-12-31T20:00:00",
            status="已支付",
            amount_fen=7300,
            refund_fen=0,
            original_currency="USD",
            original_amount="10.00",
            fx_rate="7.30",
            raw_data={},
        )
        p_cancelled = CardPurchase(
            store_id=1,
            batch_id=purchase_batch,
            source="tg_canboso",
            purchase_external_id="CB-CANCELLED",
            product_title="已取消海外单",
            quantity=1,
            paid_at="2026-12-25 10:00:00",
            status="已取消",
            amount_fen=7300,
            refund_fen=0,
            original_currency="USD",
            original_amount="10.00",
            fx_rate="7.30",
            raw_data={},
        )
        db.add_all([p1, p2, p_unmatched, p_cancelled])
        db.flush()

        db.add_all(
            [
                CardMatch(
                    store_id=1,
                    item_external_id="qn-item-1",
                    purchase_id=p1.id,
                    score=95,
                    allocated_quantity=1,
                    status="confirmed",
                    evidence={"allocated_cost_fen": 7200},
                    metadata_json={},
                    request_key="req-tax-1",
                    created_at="2026-11-10T10:05:00",
                ),
                CardMatch(
                    store_id=1,
                    item_external_id="qn-item-2",
                    purchase_id=p2.id,
                    score=95,
                    allocated_quantity=1,
                    status="confirmed",
                    evidence={"allocated_cost_fen": 22200},
                    metadata_json={},
                    request_key="req-tax-2",
                    created_at="2026-12-05T14:35:00",
                ),
                Adjustment(
                    store_id=1,
                    item_external_id="qn-item-2",
                    kind="expense",
                    amount_fen=500,
                    note="平台扣点",
                    created_at="2026-12-06T00:00:00",
                ),
            ]
        )
        db.commit()

    # Add invoiced revenue entry (120.00) and domestic invoiced expense (50.00)
    inv_resp = c.post(
        "/api/stores/1/tax-helper/entries",
        headers=headers,
        json={
            "quarter": "2026Q4",
            "tax_entity": "sole_proprietor",
            "channel": "all",
            "kind": "invoiced_revenue",
            "category": "蓝字普票",
            "amount": "120.00",
            "occurred_on": "2026-12-12",
            "invoice_no": "=HYPERLINK(\"http://evil\",\"INV-01\")",
            "note": "+企业买家开票",
        },
    )
    assert inv_resp.status_code == 200
    inv_id = inv_resp.json()["id"]

    exp_resp = c.post(
        "/api/stores/1/tax-helper/entries",
        headers=headers,
        json={
            "quarter": "2026Q4",
            "tax_entity": "sole_proprietor",
            "channel": "all",
            "kind": "domestic_expense",
            "category": "服务器与云资源",
            "amount": "50.00",
            "occurred_on": "2026-12-18",
            "note": "云服务器月费",
        },
    )
    assert exp_resp.status_code == 200

    res = c.get("/api/stores/1/tax-helper/summary?quarter=2026Q4&entity=sole_proprietor", headers=headers)
    assert res.status_code == 200
    summary = res.json()
    card = summary["copy_card"]
    # Paid items: qn-item-1 (200-20=180), qn-item-2 (300), qn-item-3 (100), qn-item-4 (80-80=0)
    assert summary["counts"]["paid_items"] == 4
    assert summary["counts"]["unpaid_skipped"] == 1
    assert card["gross_sales_fen"] == 68000
    assert card["refund_fen"] == 10000
    assert card["net_sales_fen"] == 58000
    assert card["invoiced_sales_fen"] == 12000
    assert card["uninvoiced_sales_fen"] == 46000
    assert card["overseas_cost_fen"] == 29400
    assert card["other_cost_fen"] == 0
    assert card["order_fee_fen"] == 500
    assert card["manual_domestic_expense_fen"] == 5000
    assert card["domestic_expense_fen"] == 5500
    # Net profit = 580.00 - 294.00 - 55.00 = 231.00
    assert card["net_profit_fen"] == 23100
    assert card["profit_is_upper_bound"] is True

    # Weighted USD FX rate: ($10@7.20 + $30@7.40) => $40 / ¥294.00 => 7.35
    consumed_fx = summary["overseas_fx"]["consumed_by_currency"]
    assert len(consumed_fx) == 1
    assert consumed_fx[0]["currency"] == "USD"
    assert consumed_fx[0]["original_amount"] == "40"
    assert consumed_fx[0]["weighted_rate"] == "7.35"

    # Missing cost alert: only qn-item-3 (qn-item-4 unshipped full refund excluded), plus 1 active unmatched overseas purchase (cancelled ignored)
    alert = summary["missing_cost_alert"]
    assert alert["severity"] == "danger"
    assert alert["count"] == 1
    assert alert["items"][0]["item_id"] == "qn-item-3"
    assert alert["unmatched_overseas_purchases"] == 1

    # Personal filter only sees 16688 order (150.00 sales, 50.00 other cost)
    personal_res = c.get("/api/stores/1/tax-helper/summary?quarter=2026Q4&entity=personal", headers=headers)
    assert personal_res.status_code == 200
    personal_card = personal_res.json()["copy_card"]
    assert personal_card["net_sales_fen"] == 15000
    assert personal_card["other_cost_fen"] == 5000
    assert personal_res.json()["missing_cost_alert"]["count"] == 0

    # Export ZIP bundle and verify all 5 UTF-8-BOM CSVs + CSV formula injection protection
    export_resp = c.get("/api/stores/1/tax-helper/export?quarter=2026Q4&entity=sole_proprietor", headers=headers)
    assert export_resp.status_code == 200
    assert "application/zip" in export_resp.headers["content-type"]
    assert "tax-bundle-2026Q4-sole_proprietor.zip" in export_resp.headers["content-disposition"]

    with zipfile.ZipFile(io.BytesIO(export_resp.content)) as zf:
        names = set(zf.namelist())
        expected_files = {
            "01-季度抄数汇总.csv",
            "02-订单销售明细.csv",
            "03-退款对账明细.csv",
            "04-采购与汇率成本明细.csv",
            "05-开票与国内有票费用明细.csv",
        }
        assert names == expected_files
        for name in expected_files:
            raw = zf.read(name)
            assert raw.startswith(b"\xef\xbb\xbf")

        entries_rows = list(csv.reader(io.StringIO(zf.read("05-开票与国内有票费用明细.csv").decode("utf-8-sig"))))
        invoiced_row = next(row for row in entries_rows if row and row[0] == "已开票收入")
        assert invoiced_row[6].startswith("'=")
        assert invoiced_row[7].startswith("'+")

        purchases_rows = list(csv.reader(io.StringIO(zf.read("04-采购与汇率成本明细.csv").decode("utf-8-sig"))))
        purchase_ids = {row[4] for row in purchases_rows[1:]}
        assert "FB-001" in purchase_ids
        assert "CB-002" in purchase_ids
        assert "CB-UNMATCHED" in purchase_ids
        assert "CB-CANCELLED" not in purchase_ids

    # Cross-store delete blocked, own-store delete succeeds
    assert c.delete(f"/api/stores/2/tax-helper/entries/{inv_id}", headers=headers).status_code == 403
    assert c.delete(f"/api/stores/1/tax-helper/entries/{inv_id}", headers=headers).status_code == 200
    after_del = c.get("/api/stores/1/tax-helper/summary?quarter=2026Q4&entity=sole_proprietor", headers=headers).json()
    assert after_del["copy_card"]["invoiced_sales_fen"] == 0
    assert after_del["copy_card"]["uninvoiced_sales_fen"] == 58000


@pytest.mark.parametrize(
    ("net_sales_fen", "level", "exceeded", "expected_vat_fen"),
    [
        (0, "green", False, 0),
        (24_999_999, "green", False, 0),
        (25_000_000, "yellow", False, 0),
        (27_999_999, "yellow", False, 0),
        (28_000_000, "red", False, 0),
        (30_000_000, "red", False, 0),
        (30_000_001, "red", True, 300_000),
        (35_000_000, "red", True, 350_000),
    ],
)
def test_vat_threshold_traffic_light_boundaries(net_sales_fen, level, exceeded, expected_vat_fen):
    result = tax_helper._build_vat_threshold(net_sales_fen)
    assert result["level"] == level
    assert result["exceeded"] is exceeded
    assert result["estimated_vat_fen"] == expected_vat_fen


def test_zero_filing_guide_and_invalidated_cost_match(client):
    c, factory = client
    headers = _auth(c)

    # Empty quarter 2027Q1 -> zero-filing plain-language guide
    empty_res = c.get("/api/stores/1/tax-helper/summary?quarter=2027Q1&entity=sole_proprietor", headers=headers)
    assert empty_res.status_code == 200
    empty_data = empty_res.json()
    assert "零申报" in empty_data["etax_guide"]["headline"]
    assert empty_data["vat_threshold"]["level"] == "green"

    # Invalidate a previously confirmed CardMatch -> should no longer count as matched purchase
    c.put(
        "/api/stores/1/tax-entities",
        headers=headers,
        json={"channel_tax_entities": {"qianniu": "sole_proprietor"}},
    )
    with factory() as db:
        order_batch = _seed_batch(db, 1, "orders")
        purchase_batch = _seed_batch(db, 1, "card_purchases")
        db.add(
            OrderItem(
                store_id=1,
                batch_id=order_batch,
                channel="qianniu",
                item_external_id="qn-inv-1",
                order_external_id="ord-inv-1",
                sku="SKU-INV",
                    product_title="成本作废测试单",
                quantity=1,
                paid_at="2027-02-10 10:00:00",
                status="completed",
                fulfillment_status="shipped",
                payment_fen=10000,
                payment_basis="gross",
                refund_status="none",
                cost_fen=4000,
            )
        )
        purchase = CardPurchase(
            store_id=1,
            batch_id=purchase_batch,
            source="tg_fatbunny",
            purchase_external_id="FB-INV-1",
            product_title="Overseas USD",
            quantity=1,
            paid_at="2027-02-10 09:50:00",
            status="已支付",
            amount_fen=4000,
            refund_fen=0,
            original_currency="USD",
            original_amount="5.50",
            fx_rate="7.27",
            raw_data={},
        )
        db.add(purchase)
        db.flush()
        db.add(
            CardMatch(
                store_id=1,
                item_external_id="qn-inv-1",
                purchase_id=purchase.id,
                score=95,
                allocated_quantity=1,
                status="confirmed",
                evidence={"allocated_cost_fen": 4000},
                metadata_json={},
                request_key="req-tax-inv-1",
                created_at="2027-02-10T10:05:00",
            )
        )
        db.add(
            Adjustment(
                store_id=1,
                item_external_id="qn-inv-1",
                kind="cost_invalidate",
                amount_fen=0,
                note="重算成本",
                created_at="2027-02-11T00:00:00",
            )
        )
        db.commit()

    after_inv = c.get("/api/stores/1/tax-helper/summary?quarter=2027Q1&entity=sole_proprietor", headers=headers).json()
    assert after_inv["missing_cost_alert"]["count"] == 1
    assert after_inv["missing_cost_alert"]["unmatched_overseas_purchases"] == 1
    assert after_inv["copy_card"]["overseas_cost_fen"] == 0


def test_cancelled_purchase_and_manual_cost_override_excluded_from_overseas(client):
    c, factory = client
    headers = _auth(c)
    c.put(
        "/api/stores/1/tax-entities",
        headers=headers,
        json={"channel_tax_entities": {"qianniu": "sole_proprietor"}},
    )

    with factory() as db:
        order_batch = _seed_batch(db, 1, "orders")
        purchase_batch = _seed_batch(db, 1, "card_purchases")
        db.add_all(
            [
                OrderItem(
                    store_id=1,
                    batch_id=order_batch,
                    channel="qianniu",
                    item_external_id="qn-cancel-match",
                    order_external_id="ord-cancel-match",
                    sku="SKU-C1",
                    product_title="已作废海外单绑定测试",
                    quantity=1,
                    paid_at="2027-02-12 10:00:00",
                    status="completed",
                    fulfillment_status="shipped",
                    payment_fen=15000,
                    payment_basis="gross",
                    refund_status="none",
                    cost_fen=5000,
                ),
                OrderItem(
                    store_id=1,
                    batch_id=order_batch,
                    channel="qianniu",
                    item_external_id="qn-inv-then-manual",
                    order_external_id="ord-inv-then-manual",
                    sku="SKU-C2",
                    product_title="作废后手动改国内成本测试",
                    quantity=1,
                    paid_at="2027-02-13 10:00:00",
                    status="completed",
                    fulfillment_status="shipped",
                    payment_fen=20000,
                    payment_basis="gross",
                    refund_status="none",
                    cost_fen=6000,
                ),
            ]
        )
        cancelled_purchase = CardPurchase(
            store_id=1,
            batch_id=purchase_batch,
            source="canboso",
            purchase_external_id="CB-CANCEL-CONFIRMED",
            product_title="Cancelled Overseas USD",
            quantity=1,
            paid_at="2027-02-12 09:50:00",
            status="已取消",
            amount_fen=5000,
            refund_fen=0,
            original_currency="USD",
            original_amount="7.00",
            fx_rate="7.14",
            raw_data={},
        )
        old_purchase = CardPurchase(
            store_id=1,
            batch_id=purchase_batch,
            source="tg_fatbunny",
            purchase_external_id="FB-OLD-RESURRECT",
            product_title="Old Overseas USD",
            quantity=1,
            paid_at="2027-02-13 09:50:00",
            status="已支付",
            amount_fen=6000,
            refund_fen=0,
            original_currency="USD",
            original_amount="8.00",
            fx_rate="7.50",
            raw_data={},
        )
        db.add_all([cancelled_purchase, old_purchase])
        db.flush()
        db.add_all(
            [
                CardMatch(
                    store_id=1,
                    item_external_id="qn-cancel-match",
                    purchase_id=cancelled_purchase.id,
                    score=95,
                    allocated_quantity=1,
                    status="confirmed",
                    evidence={"allocated_cost_fen": 5000},
                    metadata_json={},
                    request_key="req-cancel-confirmed",
                    created_at="2027-02-12T10:05:00",
                ),
                CardMatch(
                    store_id=1,
                    item_external_id="qn-inv-then-manual",
                    purchase_id=old_purchase.id,
                    score=95,
                    allocated_quantity=1,
                    status="confirmed",
                    evidence={"allocated_cost_fen": 6000},
                    metadata_json={},
                    request_key="req-old-resurrect",
                    created_at="2027-02-13T10:05:00",
                ),
                Adjustment(
                    store_id=1,
                    item_external_id="qn-inv-then-manual",
                    kind="cost_invalidate",
                    amount_fen=0,
                    note="原海外单解绑",
                    created_at="2027-02-14T00:00:00",
                ),
                Adjustment(
                    store_id=1,
                    item_external_id="qn-inv-then-manual",
                    kind="cost_set",
                    amount_fen=3000,
                    note="手动补国内成本",
                    created_at="2027-02-14T01:00:00",
                ),
            ]
        )
        db.commit()

    res = c.get("/api/stores/1/tax-helper/summary?quarter=2027Q1&entity=sole_proprietor", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["copy_card"]["overseas_cost_fen"] == 0
    assert data["copy_card"]["other_cost_fen"] == 8000
    assert data["overseas_fx"]["consumed_by_currency"] == []
    assert data["missing_cost_alert"]["unmatched_overseas_purchases"] == 1

    export_resp = c.get("/api/stores/1/tax-helper/export?quarter=2027Q1&entity=sole_proprietor", headers=headers)
    assert export_resp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(export_resp.content)) as zf:
        purchases_rows = list(csv.reader(io.StringIO(zf.read("04-采购与汇率成本明细.csv").decode("utf-8-sig"))))
        exported_ids = {row[4] for row in purchases_rows[1:]}
        assert "CB-CANCEL-CONFIRMED" not in exported_ids
        assert "FB-OLD-RESURRECT" in exported_ids

    assert tax_helper._safe_csv_text(" =1+1") == "' =1+1"
    assert tax_helper._safe_csv_text("\n=SUM(A1)") == "'\n=SUM(A1)"


def test_alembic_0013_upgrade_downgrade_roundtrip(tmp_path, monkeypatch):
    db_file = tmp_path / "alembic_roundtrip.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setattr(db_mod, "DB_URL", db_url)

    repo_root = Path(__file__).resolve().parent.parent
    cfg = Config(str(repo_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(repo_root / "migrations"))

    command.upgrade(cfg, "head")
    engine = make_engine(db_url)
    try:
        insp = inspect(engine)
        assert "tax_entries" in insp.get_table_names()
        setting_cols = {col["name"] for col in insp.get_columns("store_settings")}
        assert {"default_tax_entity", "channel_tax_entities", "tax_entity_name"} <= setting_cols
    finally:
        engine.dispose()

    command.downgrade(cfg, "0012_multi_channel_upstreams")
    engine = make_engine(db_url)
    try:
        insp = inspect(engine)
        assert "tax_entries" not in insp.get_table_names()
        setting_cols = {col["name"] for col in insp.get_columns("store_settings")}
        assert not ({"default_tax_entity", "channel_tax_entities", "tax_entity_name"} & setting_cols)
    finally:
        engine.dispose()

    command.upgrade(cfg, "head")
    engine = make_engine(db_url)
    try:
        insp = inspect(engine)
        assert "tax_entries" in insp.get_table_names()
    finally:
        engine.dispose()


def test_parse_quarter_validation():
    q = tax_helper.parse_quarter("2026Q4")
    assert q["start"] == "2026-10-01"
    assert q["end"] == "2026-12-31"
    assert "2027年1月1日" in q["filing_window"]

    q_default = tax_helper.parse_quarter("", today=date(2027, 2, 15))
    assert q_default["quarter"] == "2027Q1"

    with pytest.raises(ValueError):
        tax_helper.parse_quarter("2026Q5")
