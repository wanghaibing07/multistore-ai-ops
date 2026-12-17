import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import event, select

from app.accounting import calculate
from app.card_reconciliation import auto_confirm_exact_matches, confirm_match, import_purchases, ledger, suggestions
from app.models import Adjustment, CardMatch, CardPurchase, Store
from test_accounting import HEADER, db, import_file
from test_api_agent import auth, client


def purchase(order_id="FF-A", amount="6.00", qty=1, **extra):
    return dict(order_id=order_id, product="Gemini Pro", amount=amount, qty=qty,
                paid_at="2026-10-01 12:01:00", status="已完成", **extra)


def upload(db, *rows, store=1):
    return import_purchases(db, store, "cards.json", json.dumps(rows).encode())


def confirm(db, item, *ids, cost="", purchase_quantity=None):
    allocations = [dict(purchase_id=pid, allocated_quantity=1, purchase_quantity=purchase_quantity) for pid in ids]
    body = SimpleNamespace(request_id=uuid4(), item_id=item, purchase_id=ids[0],
                           purchase_quantity=purchase_quantity, allocations=allocations, score=95, cost=cost, note="")
    return confirm_match(db, 1, body, reviewer_id=1)


def report(db):
    return calculate(db, 1, "2026-10-01", "2026-10-31")


@pytest.mark.parametrize("bundle", [False, True], ids=["single", "bundle"])
@pytest.mark.parametrize("cost", ["", "4.00"], ids=["allocated", "manual"])
def test_confirm_rejects_expanding_an_allocated_purchase(client, bundle, cost):
    api, factory = client
    with factory() as db:
        import_file(db, "orders", HEADER +
                    "i1,o1,A,1,2026-10-01,completed,10,none,0\n"
                    f"i2,o2,A,{2 if bundle else 1},2026-10-01,completed,10,none,0\n")
        upload(db, purchase(), purchase("FF-B", "2.00"))
        a, b = db.scalars(select(CardPurchase.id).order_by(CardPurchase.id))
        assert confirm(db, "i1", a, cost=cost)["amount_fen"] == (400 if cost else 600)
        before = report(db)["items"]

    body = dict(request_id=str(uuid4()), item_id="i2", score=95, purchase_id=b if bundle else a)
    if bundle:
        # The first, unused purchase must not be expanded if the second one fails.
        body["allocations"] = [dict(purchase_id=pid, allocated_quantity=1, purchase_quantity=2) for pid in (b, a)]
    else:
        body["purchase_quantity"] = 2
    response = api.post("/api/stores/1/card-matches", headers=auth(api), json=body)
    assert response.status_code == 400, response.text
    assert "已分配" in response.json()["detail"]
    with factory() as db:
        assert list(db.scalars(select(CardPurchase.quantity))) == [1, 1]
        assert report(db)["items"] == before


def test_bundle_can_expand_unused_purchases_and_allocate_remaining_shares(db):
    import_file(db, "orders", HEADER +
                "i1,o1,A,2,2026-10-01,completed,10,none,0\n"
                "i2,o2,A,2,2026-10-01,completed,10,none,0\n")
    upload(db, purchase(), purchase("FF-B", "2.00"))
    a, b = db.scalars(select(CardPurchase.id).order_by(CardPurchase.id))
    assert confirm(db, "i1", a, b, purchase_quantity=2)["amount_fen"] == 400
    assert confirm(db, "i2", a, b, purchase_quantity=2)["amount_fen"] == 400
    assert report(db)["known"]["profit_fen"] == 1200


def test_auto_match_reopens_once_only_after_merged_cost_changes(db):
    import_file(db, "orders", HEADER + "i1,o1,Gemini,1,2026-10-01 12:00:00,completed,10,none,0\n")
    upload(db, purchase(agiso_oid="i1"))
    assert auto_confirm_exact_matches(db, 1, reviewer_id=1)["confirmed_count"] == 1
    original = report(db)["items"][0]
    assert original["profit_fen"] == 400

    db.add(Store(id=2, name="other"))
    db.commit()
    upload(db, purchase(), store=2)
    upload(db, purchase(amount="8.00"), store=2)
    upload(db, purchase(merchant="补充信息"))
    assert report(db)["items"][0]["profit_fen"] == 400

    changed = purchase(amount="7.00")
    assert upload(db, changed)["updated"] == 1
    assert upload(db, changed)["duplicate"]
    reopened = report(db)
    item = reopened["items"][0]
    assert item["cost_needs_review"] and item["cost_override_id"] is None
    assert item["cost_fen"] is None and item["profit_fen"] is None and not item["card_match_ids"]
    assert any("采购" in reason for reason in item["reasons"])
    assert reopened["counts"]["settled"] == reopened["known"]["profit_fen"] == 0
    assert db.get(Adjustment, original["cost_override_id"]).amount_fen == 600
    assert len(item["adjustment_ids"]) == 2
    assert ledger(db, 1)["orders"][0]["reconcile_status"] == "pending"
    candidate = suggestions(db, 1)["suggestions"][0]["candidates"][0]
    assert candidate["is_exact_link"] and not candidate["auto_confirmable"]
    assert auto_confirm_exact_matches(db, 1, reviewer_id=1)["matched_exact_candidates"] == 0
    pid = db.scalar(select(CardPurchase.id).where(CardPurchase.store_id == 1))
    confirm(db, "i1", pid)
    assert report(db)["known"]["profit_fen"] == 300
    upload(db, purchase(amount="7.00", payment_refund="7.00"))
    assert report(db)["items"][0]["cost_needs_review"]


def test_bundle_and_shared_purchase_reopen_together_without_reapplying_refunds(db):
    import_file(db, "orders", HEADER +
                "i1,o1,A,2,2026-10-01,completed,20,none,0\n"
                "i2,o2,A,1,2026-10-01,completed,10,none,0\n"
                "i3,o3,A,1,2026-10-01,completed,10,none,0\n")
    upload(db, purchase(qty=3), purchase("FF-B", "4.00"))
    a, b = db.scalars(select(CardPurchase.id).order_by(CardPurchase.id))
    assert confirm(db, "i1", b, a)["amount_fen"] == 600
    assert confirm(db, "i2", a)["amount_fen"] == 200
    confirm(db, "i3", a, cost="2.00")  # Explicit, even though equal to one share.
    db.add_all([Adjustment(store_id=1, item_external_id="i2", kind="supplier_refund", amount_fen=50),
                Adjustment(store_id=1, item_external_id="i2", kind="cost_delta", amount_fen=10)])
    db.commit()
    upload(db, purchase(qty=3, payment_refund="1.50"))
    rows = {i["item_id"]: i for i in report(db)["items"]}
    assert rows["i1"]["cost_needs_review"] and rows["i2"]["cost_needs_review"]
    assert not rows["i1"]["card_match_ids"] and not rows["i2"]["card_match_ids"]
    assert rows["i3"]["cost_fen"] == 200 and rows["i3"]["profit_fen"] == 800
    upload(db, purchase("FF-B", "5.00"), purchase(qty=3, payment_refund="2.00"))
    assert sorted(db.scalars(select(Adjustment.item_external_id).where(Adjustment.kind == "cost_invalidate"))) == ["i1", "i2"]
    db.add(Adjustment(store_id=1, item_external_id="i2", kind="cost_set", amount_fen=200))
    db.commit()
    recovered = next(i for i in report(db)["items"] if i["item_id"] == "i2")
    assert recovered["cost_fen"] == 160 and recovered["profit_fen"] == 840


def test_merged_net_and_quantity_review_is_atomic_with_purchase_update(db):
    import_file(db, "orders", HEADER + "i1,o1,A,1,2026-10-01,completed,10,none,0\n")
    upload(db, purchase(qty=2))
    confirm(db, "i1", db.scalar(select(CardPurchase.id)))
    upload(db, purchase(amount="7.00", qty=2, payment_refund="1.00"))
    before = report(db)["items"][0]
    assert before["cost_fen"] == 300

    def interrupt_review(session, context):
        if any(isinstance(a, Adjustment) and a.kind == "cost_invalidate" for a in session.new):
            raise RuntimeError("interrupted review")

    changed = purchase(amount="7.00", qty=3, payment_refund="1.00")
    event.listen(db, "after_flush", interrupt_review)
    with pytest.raises(RuntimeError, match="interrupted review"):
        upload(db, changed)
    db.rollback()
    event.remove(db, "after_flush", interrupt_review)
    assert db.scalar(select(CardPurchase.quantity)) == 2
    assert report(db)["items"][0] == before
    assert upload(db, changed)["updated"] == 1
    assert report(db)["items"][0]["cost_needs_review"]


@pytest.mark.parametrize("mode", [
    "later_manual", "explicit_bundle", "legacy_manual", "missing_link", "legacy_purchase", "legacy_bundle",
])
def test_purchase_review_requires_traceable_current_cost(db, mode):
    qty = 2 if mode.endswith("bundle") else 1
    import_file(db, "orders", HEADER + f"i1,o1,A,{qty},2026-10-01,completed,10,none,0\n")
    upload(db, purchase(), purchase("FF-B", "1.00"))
    a, b = db.scalars(select(CardPurchase.id).order_by(CardPurchase.id))
    ids = [a, b] if qty == 2 else [a]
    amount = {"explicit_bundle": "7.00", "legacy_manual": "4.00"}.get(mode, "")
    confirmation = confirm(db, "i1", *ids, cost=amount)
    if mode.startswith("legacy"):
        for match in db.scalars(select(CardMatch)):
            match.metadata_json = {"adjustment_id": confirmation["adjustment_id"], "reviewer_id": 1}
    if mode == "missing_link":
        db.get(CardMatch, confirmation["id"]).metadata_json = {}
    if mode == "later_manual":
        db.add(Adjustment(store_id=1, item_external_id="i1", kind="cost_set", amount_fen=500, note="卡网采购单 FF-A"))
    db.commit()
    before = report(db)["items"][0]
    upload(db, purchase(amount="8.00"), purchase("FF-B", "2.00"))
    after = report(db)["items"][0]
    if mode in ("legacy_purchase", "legacy_bundle"):
        assert after["cost_needs_review"] and not after["card_match_ids"]
        assert len(after["adjustment_ids"]) == len(before["adjustment_ids"]) + 1
    else:
        assert after == before
