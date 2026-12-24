from __future__ import annotations

import ast
import importlib.util
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "smart_16688_ops.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("smart_16688_ops", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ops = _load_module()


def _sku(
    sku_key: str,
    product_id: str = "prod-1",
    max_cost_usd: float = 20.0,
    goods_no: str = "G1000001",
    title: str = "",
) -> dict[str, Any]:
    return {
        "sku_key": sku_key,
        "title": title or sku_key,
        "product_type": "account",
        "product_id": product_id,
        "reference_price_usd": max_cost_usd * 0.8,
        "max_cost_usd": max_cost_usd,
        "goods_no": goods_no,
    }


def _rule(
    sku_key: str,
    goods_no: str,
    *,
    min_stock: int = 3,
    target_stock: int = 10,
    max_push: int = 10,
    enabled: bool = True,
    note: str = "",
) -> dict[str, Any]:
    return {
        "sku_key": sku_key,
        "goods_no": goods_no,
        "min_stock": min_stock,
        "target_stock": target_stock,
        "max_push": max_push,
        "enabled": enabled,
        "note": note,
    }


def _shelf(goods_no: str, *, on_shelf: bool, stock: int, title: str = "Test Item") -> dict[str, Any]:
    return {
        "goods_no": goods_no,
        "title": title,
        "price_cny": 99.0,
        "stock": stock,
        "sold": 0,
        "on_shelf": on_shelf,
        "is_docked": False,
    }


def test_reserves_policy_and_proportional_caps():
    assert ops.hard_reserve(0) == 0
    assert ops.hard_reserve(2) == 0
    assert ops.hard_reserve(3) == 1
    assert ops.hard_reserve(9) == 1
    assert ops.hard_reserve(10) == 2
    assert ops.hard_reserve(29) == 2
    assert ops.hard_reserve(30) == 3

    assert ops.comfort_reserve(3) == 3
    assert ops.comfort_reserve(4) == 2
    assert ops.comfort_reserve(9) == 2
    assert ops.comfort_reserve(10) == 4
    assert ops.comfort_reserve(29) == 4
    assert ops.comfort_reserve(30) == 5
    assert ops.comfort_reserve(100) == 10

    assert ops.is_policy_blocked("16688平台规则警告下架(禁新上Ultra整组/超30天质保)-仅保留淘宝/私域")
    assert not ops.is_policy_blocked("常规正常补卡")

    alloc = ops.allocate_proportional_caps(10, {"G1": 2, "G2": 1})
    assert sum(alloc.values()) == 10
    assert alloc == {"G1": 7, "G2": 3}
    assert ops.allocate_proportional_caps(0, {"G1": 2, "G2": 1}) == {"G1": 0, "G2": 0}


def test_gpt_plus_ggpay_reclaim_relist_and_hysteresis():
    sku_settings = {"gpt_plus_ggpay": _sku("gpt_plus_ggpay", "p-ggpay", 10.0, "G81569337")}
    rules = [_rule("gpt_plus_ggpay", "G81569337", min_stock=5, target_stock=15, max_push=10, enabled=True)]
    ledger = {"gpt_plus_ggpay": {"external_unused": 0, "c16688_sold_unredeemed": 0}}

    plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={"p-ggpay": {"available": 14, "price_usd": 6.5}},
        ledger_by_sku=ledger,
        shelf_by_gid={"G81569337": _shelf("G81569337", on_shelf=False, stock=30)},
        balance_usd=300.0,
    )
    item = plan["items"][0]
    assert item["gid_hard_cap"] == 12
    assert item["gid_comfort_cap"] == 10
    assert [a["type"] for a in item["actions"]] == ["reclaim", "relist"]
    assert item["actions"][0]["void_count"] == 20
    assert item["actions"][0]["target_stock"] == 10
    assert item["projected_stock"] == 10
    assert item["projected_on"] is True

    for u_next in (13, 12):
        next_plan = ops.plan_smart_16688_actions(
            sku_settings=sku_settings,
            c16688_rules=rules,
            upstream_by_product_id={"p-ggpay": {"available": u_next, "price_usd": 6.5}},
            ledger_by_sku=ledger,
            shelf_by_gid={"G81569337": _shelf("G81569337", on_shelf=True, stock=10)},
            balance_usd=300.0,
        )
        assert next_plan["actionable_count"] == 0
        assert next_plan["items"][0]["decision"] == "noop"


def test_disabled_rule_protects_on_shelf_and_ignores_off_shelf():
    sku_settings = {"gmail_ytb_trial": _sku("gmail_ytb_trial", "p-ytb", 3.0, "G73725925")}
    rules = [_rule("gmail_ytb_trial", "G73725925", min_stock=5, target_stock=20, max_push=10, enabled=False)]
    ledger = {"gmail_ytb_trial": {"external_unused": 10, "c16688_sold_unredeemed": 0}}

    plan_on = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={"p-ytb": {"available": 35, "price_usd": 1.2}},
        ledger_by_sku=ledger,
        shelf_by_gid={"G73725925": _shelf("G73725925", on_shelf=True, stock=24)},
        balance_usd=300.0,
    )
    item_on = plan_on["items"][0]
    assert [a["type"] for a in item_on["actions"]] == ["reclaim"]
    assert item_on["actions"][0]["void_count"] == 4
    assert item_on["actions"][0]["target_stock"] == 20
    assert item_on["projected_on"] is True

    plan_off = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={"p-ytb": {"available": 35, "price_usd": 1.2}},
        ledger_by_sku=ledger,
        shelf_by_gid={"G73725925": _shelf("G73725925", on_shelf=False, stock=0)},
        balance_usd=300.0,
    )
    assert plan_off["actionable_count"] == 0
    assert plan_off["items"][0]["reason"] == "rule_disabled_off_shelf"


def test_gpt_pro_100_within_cap_noop():
    sku_settings = {"gpt_pro_100": _sku("gpt_pro_100", "p-pro100", 50.0, "G62000001")}
    rules = [_rule("gpt_pro_100", "G62000001", min_stock=2, target_stock=8, max_push=5, enabled=True)]
    plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={"p-pro100": {"available": 13, "price_usd": 35.0}},
        ledger_by_sku={"gpt_pro_100": {"external_unused": 4, "c16688_sold_unredeemed": 0}},
        shelf_by_gid={"G62000001": _shelf("G62000001", on_shelf=True, stock=6)},
        balance_usd=300.0,
    )
    item = plan["items"][0]
    assert item["gid_hard_cap"] == 7
    assert item["decision"] == "noop"


def test_policy_blocked_never_relists_and_takes_off_shelf():
    sku_settings = {"ultra_exclusive_admin": _sku("ultra_exclusive_admin", "p-u20e", 72.0, "G69632649")}
    rules = [
        _rule(
            "ultra_exclusive_admin",
            "G69632649",
            min_stock=2,
            target_stock=5,
            enabled=True,
            note="16688平台规则警告下架(禁新上Ultra整组/超30天质保)-仅保留淘宝/私域",
        )
    ]
    upstream = {"p-u20e": {"available": 50, "price_usd": 67.5}}

    plan_on = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id=upstream,
        ledger_by_sku={},
        shelf_by_gid={"G69632649": _shelf("G69632649", on_shelf=True, stock=5)},
        balance_usd=300.0,
    )
    assert [a["type"] for a in plan_on["items"][0]["actions"]] == ["off_shelf"]
    assert plan_on["items"][0]["reason"] == "policy_blocked"

    plan_off = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id=upstream,
        ledger_by_sku={},
        shelf_by_gid={"G69632649": _shelf("G69632649", on_shelf=False, stock=5)},
        balance_usd=300.0,
    )
    assert plan_off["actionable_count"] == 0
    assert plan_off["items"][0]["reason"] == "policy_blocked_off_shelf"

    plan_removed = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id=upstream,
        ledger_by_sku={},
        shelf_by_gid={},
        balance_usd=300.0,
    )
    assert plan_removed["actionable_count"] == 0
    assert plan_removed["warnings"] == []
    assert plan_removed["items"][0]["reason"] == "policy_blocked_removed_from_16688"


@pytest.mark.parametrize(
    "upstream_map,expected_reason",
    [
        ({}, "upstream_delisted"),
        ({"p-1": {"available": 0, "price_usd": 10.0}}, "upstream_out_of_stock"),
        ({"p-1": {"available": 20, "price_usd": 25.0}}, "price_limit_exceeded"),
        ({"p-1": {"available": 2, "price_usd": 10.0}}, "upstream_below_min_viable"),
    ],
)
def test_upstream_failure_modes_force_off_shelf(upstream_map, expected_reason):
    sku_settings = {"sku_a": _sku("sku_a", "p-1", 20.0, "G1111111")}
    rules = [_rule("sku_a", "G1111111", min_stock=3, target_stock=8, enabled=True)]
    plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id=upstream_map,
        ledger_by_sku={},
        shelf_by_gid={"G1111111": _shelf("G1111111", on_shelf=True, stock=5)},
        balance_usd=300.0,
    )
    item = plan["items"][0]
    assert [a["type"] for a in item["actions"]] == ["off_shelf"]
    assert item["reason"] == expected_reason


def test_multi_gid_proportional_allocation_and_restock_headroom():
    sku_settings = {"ultra_exclusive_admin": _sku("ultra_exclusive_admin", "p-u1m", 40.0, "G1000001")}
    rules = [
        _rule("ultra_exclusive_admin", "G1000001", min_stock=2, target_stock=10, max_push=10, enabled=True),
        _rule("ultra_exclusive_admin", "G1000002", min_stock=2, target_stock=5, max_push=10, enabled=True),
    ]
    plan_reclaim = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={"p-u1m": {"available": 12, "price_usd": 25.0}},
        ledger_by_sku={},
        shelf_by_gid={
            "G1000001": _shelf("G1000001", on_shelf=True, stock=9),
            "G1000002": _shelf("G1000002", on_shelf=True, stock=6),
        },
        balance_usd=300.0,
    )
    projected_total = sum(item["projected_stock"] for item in plan_reclaim["items"])
    assert projected_total <= 10
    assert all(item["actions"][0]["type"] == "reclaim" for item in plan_reclaim["items"])

    plan_restock = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={"p-u1m": {"available": 12, "price_usd": 25.0}},
        ledger_by_sku={},
        shelf_by_gid={
            "G1000001": _shelf("G1000001", on_shelf=True, stock=1),
            "G1000002": _shelf("G1000002", on_shelf=True, stock=1),
        },
        balance_usd=300.0,
    )
    projected_after_restock = sum(item["projected_stock"] for item in plan_restock["items"])
    assert projected_after_restock <= 8
    assert all(item["actions"][0]["type"] == "restock" for item in plan_restock["items"])


def test_unlimited_slot_restocks_without_false_reclaim():
    sku_settings = {"ultra_shared_slot_random": _sku("ultra_shared_slot_random", "p-slot", 15.0, "G9000001")}
    rules = [_rule("ultra_shared_slot_random", "G9000001", min_stock=3, target_stock=10, max_push=5, enabled=True)]

    plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={"p-slot": {"available": None, "price_usd": 9.0}},
        ledger_by_sku={},
        shelf_by_gid={"G9000001": _shelf("G9000001", on_shelf=True, stock=3)},
        balance_usd=300.0,
    )
    item = plan["items"][0]
    assert item["gid_hard_cap"] is None
    assert [a["type"] for a in item["actions"]] == ["restock"]
    assert item["actions"][0]["count"] == 5
    assert item["projected_stock"] == 8


def test_reclaim_disabled_pending_import_and_low_balance_guards():
    sku_settings = {"sku_b": _sku("sku_b", "p-b", 30.0, "G2222222")}
    rules = [_rule("sku_b", "G2222222", min_stock=3, target_stock=10, max_push=10, enabled=True)]

    plan_no_reclaim = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={"p-b": {"available": 10, "price_usd": 20.0}},
        ledger_by_sku={},
        shelf_by_gid={"G2222222": _shelf("G2222222", on_shelf=True, stock=15)},
        balance_usd=300.0,
        allow_reclaim=False,
    )
    assert [a["type"] for a in plan_no_reclaim["items"][0]["actions"]] == ["off_shelf"]

    plan_pending = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={"p-b": {"available": 50, "price_usd": 20.0}},
        ledger_by_sku={"sku_b": {"c16688_pending_by_gid": {"G2222222": 2}}},
        shelf_by_gid={"G2222222": _shelf("G2222222", on_shelf=True, stock=1)},
        balance_usd=300.0,
    )
    assert plan_pending["actionable_count"] == 0
    assert any("PENDING_IMPORT_16688" in w for w in plan_pending["warnings"])

    plan_low_bal = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={"p-b": {"available": 50, "price_usd": 20.0}},
        ledger_by_sku={},
        shelf_by_gid={"G2222222": _shelf("G2222222", on_shelf=False, stock=2)},
        balance_usd=15.0,
    )
    assert plan_low_bal["actionable_count"] == 0
    assert "skip_relist_insufficient_balance" in plan_low_bal["items"][0]["reason"]
    assert any("URGENT_LOW_BALANCE" in w for w in plan_low_bal["warnings"])


def test_execute_smart_plan_reclaim_then_relist_order(tmp_path, monkeypatch):
    call_log: list[str] = []

    def fake_void(workdir: Path, goods_no: str, void_count: int):
        call_log.append(f"void:{goods_no}:{void_count}")
        codes_file = workdir / f"voided-{goods_no}-all.json"
        codes_file.write_text(json.dumps(["CODE-1", "CODE-2"]), encoding="utf-8")
        return {
            "ok": True,
            "codesFile": str(codes_file),
            "shelfVerify": {"found": True, "stock": 10, "onShelf": False},
        }

    def fake_post(host: str, remote_dir: str, path: str, body: dict[str, Any]):
        call_log.append(f"post:{path}:{len(body.get('codes') or [])}")
        return {"revoked_count": 2, "already_revoked_count": 0, "skipped_count": 0}

    def fake_toggle(workdir: Path, goods_no: str, target_on_shelf: bool):
        call_log.append(f"toggle:{goods_no}:{target_on_shelf}")
        return {"ok": True}

    monkeypatch.setattr(ops, "browser_void_unsold_cards", fake_void)
    monkeypatch.setattr(ops, "remote_admin_post", fake_post)
    monkeypatch.setattr(ops, "browser_toggle_shelf", fake_toggle)

    plan = {
        "items": [
            {
                "sku_key": "gpt_plus_ggpay",
                "title": "GPT Plus",
                "goods_no": "G81569337",
                "shelf_stock": 12,
                "gid_hard_cap": 12,
                "actions": [
                    {"type": "reclaim", "void_count": 2, "target_stock": 10, "before_stock": 12},
                    {"type": "relist", "reason": "upstream_and_stock_ready"},
                ],
            }
        ]
    }
    res = ops.execute_smart_plan(plan=plan, host="plan2-prod", remote_dir="/opt/p2", workdir=tmp_path)
    assert res["all_ok"] is True
    assert res["keep_recovery_dir"] is False
    assert call_log == [
        "void:G81569337:2",
        "post:/api/v1/admin/channel16688/reclaim-codes:2",
        "toggle:G81569337:True",
    ]


def test_execute_smart_plan_reclaim_sync_failure_keeps_recovery_and_skips_relist(tmp_path, monkeypatch):
    def fake_void(workdir: Path, goods_no: str, void_count: int):
        codes_file = workdir / f"voided-{goods_no}-all.json"
        codes_file.write_text(json.dumps(["CODE-1", "CODE-2"]), encoding="utf-8")
        return {"ok": True, "codesFile": str(codes_file), "shelfVerify": {"found": True, "stock": 10}}

    def fake_post(host: str, remote_dir: str, path: str, body: dict[str, Any]):
        raise RuntimeError("network timeout")

    toggle_called = False

    def fake_toggle(*args, **kwargs):
        nonlocal toggle_called
        toggle_called = True
        return {"ok": True}

    monkeypatch.setattr(ops, "browser_void_unsold_cards", fake_void)
    monkeypatch.setattr(ops, "remote_admin_post", fake_post)
    monkeypatch.setattr(ops, "browser_toggle_shelf", fake_toggle)

    plan = {
        "items": [
            {
                "sku_key": "gpt_plus_ggpay",
                "title": "GPT Plus",
                "goods_no": "G81569337",
                "shelf_stock": 12,
                "gid_hard_cap": 12,
                "actions": [
                    {"type": "reclaim", "void_count": 2, "target_stock": 10, "before_stock": 12},
                    {"type": "relist", "reason": "upstream_and_stock_ready"},
                ],
            }
        ]
    }
    res = ops.execute_smart_plan(plan=plan, host="plan2-prod", remote_dir="/opt/p2", workdir=tmp_path)
    assert res["all_ok"] is False
    assert res["keep_recovery_dir"] is True
    assert toggle_called is False


def test_execute_smart_plan_restock_two_phase_and_pre_submit_rollback(tmp_path, monkeypatch):
    calls: list[tuple[str, Any]] = []

    def fake_post_ok(host: str, remote_dir: str, path: str, body: dict[str, Any]):
        calls.append((path, body))
        if path == "/api/v1/admin/codes/batch":
            assert body["skip_channel_push"] is True
            return {
                "batch_id": "B-100",
                "count": 2,
                "codes": ["C-1", "C-2"],
                "export_lines_16688_multiline": "提货链接：https://x/C-1\n兑换码：C-1\n\n提货链接：https://x/C-2\n兑换码：C-2",
            }
        return {"confirmed_count": 2, "unused_count": 2}

    def fake_import_ok(workdir: Path, goods_no: str, title_hint: str, payload_file: Path):
        payload = json.loads(payload_file.read_text(encoding="utf-8"))
        assert payload["batch_id"] == "B-100"
        return {
            "ok": True,
            "submitted": True,
            "matchedCount": 2,
            "expectedCount": 2,
            "shelfVerify": {"found": True, "stock": 7},
        }

    monkeypatch.setattr(ops, "remote_admin_post", fake_post_ok)
    monkeypatch.setattr(ops, "browser_import_cards", fake_import_ok)

    plan = {
        "items": [
            {
                "sku_key": "sku_r",
                "title": "Restock SKU",
                "shelf_title": "Restock SKU",
                "goods_no": "G3333333",
                "shelf_stock": 5,
                "gid_hard_cap": 10,
                "actions": [{"type": "restock", "count": 2, "target_stock": 7, "before_stock": 5}],
            }
        ]
    }
    res_ok = ops.execute_smart_plan(plan=plan, host="plan2-prod", remote_dir="/opt/p2", workdir=tmp_path)
    assert res_ok["all_ok"] is True
    assert res_ok["keep_recovery_dir"] is False
    assert [c[0] for c in calls] == [
        "/api/v1/admin/codes/batch",
        "/api/v1/admin/channel16688/batches/B-100/confirm-import",
    ]

    rollback_calls: list[tuple[str, Any]] = []

    def fake_post_rollback(host: str, remote_dir: str, path: str, body: dict[str, Any]):
        rollback_calls.append((path, body))
        if path == "/api/v1/admin/codes/batch":
            return {
                "batch_id": "B-200",
                "count": 2,
                "codes": ["C-3", "C-4"],
                "export_lines_16688_multiline": "line",
            }
        return {"revoked_count": 2}

    monkeypatch.setattr(ops, "remote_admin_post", fake_post_rollback)
    monkeypatch.setattr(
        ops,
        "browser_import_cards",
        lambda *args, **kwargs: {"ok": False, "submitted": False, "error": "parsed_count_mismatch"},
    )
    res_fail = ops.execute_smart_plan(plan=plan, host="plan2-prod", remote_dir="/opt/p2", workdir=tmp_path)
    assert res_fail["all_ok"] is False
    assert res_fail["keep_recovery_dir"] is False
    assert [c[0] for c in rollback_calls] == [
        "/api/v1/admin/codes/batch",
        "/api/v1/admin/channel16688/reclaim-codes",
    ]
    assert rollback_calls[1][1]["codes"] == ["C-3", "C-4"]


def test_execute_smart_plan_restock_partial_verify_keeps_unconfirmed(tmp_path, monkeypatch):
    calls: list[str] = []

    def fake_post(host: str, remote_dir: str, path: str, body: dict[str, Any]):
        calls.append(path)
        return {
            "batch_id": "B-300",
            "count": 2,
            "codes": ["C-5", "C-6"],
            "export_lines_16688_multiline": "line",
        }

    monkeypatch.setattr(ops, "remote_admin_post", fake_post)
    monkeypatch.setattr(
        ops,
        "browser_import_cards",
        lambda *args, **kwargs: {"ok": False, "submitted": True, "matchedCount": 1, "expectedCount": 2},
    )

    plan = {
        "items": [
            {
                "sku_key": "sku_r",
                "title": "Restock SKU",
                "shelf_title": "Restock SKU",
                "goods_no": "G3333333",
                "shelf_stock": 5,
                "gid_hard_cap": 10,
                "actions": [{"type": "restock", "count": 2, "target_stock": 7, "before_stock": 5}],
            }
        ]
    }
    res = ops.execute_smart_plan(plan=plan, host="plan2-prod", remote_dir="/opt/p2", workdir=tmp_path)
    assert res["all_ok"] is False
    assert res["keep_recovery_dir"] is True
    assert calls == ["/api/v1/admin/codes/batch"]


def test_embedded_scripts_parse_and_browser_templates_safe(tmp_path, monkeypatch):
    ast.parse(ops.REMOTE_SNAPSHOT_SCRIPT)
    ast.parse(ops.REMOTE_ADMIN_POST_SCRIPT)

    captured_js: dict[str, str] = {}

    def capture_mjs(workdir: Path, filename: str, js_code: str, timeout_sec: int = 180):
        captured_js[filename] = js_code
        return {"ok": True, "loggedIn": True, "goods": []}

    monkeypatch.setattr(ops, "_run_ego_mjs", capture_mjs)
    ops.fetch_16688_shelf(tmp_path)
    ops.browser_toggle_shelf(tmp_path, "G81569337", True)
    ops.browser_void_unsold_cards(tmp_path, "G81569337", 5)
    payload_file = tmp_path / "payload.json"
    payload_file.write_text("{}", encoding="utf-8")
    ops.browser_import_cards(tmp_path, "G81569337", "GPT Plus", payload_file)

    assert len(captured_js) == 4
    node_bin = shutil.which("node")
    for name, code in captured_js.items():
        assert "task.finish({ keep: [] })" in code, f"{name} missing cleanup"
        assert "openTaskSpace(" in code, f"{name} missing auto-claim taskSpace helper"
        assert "openTaskPage(task)" in code, f"{name} missing openTaskPage helper"
        if node_bin:
            js_path = tmp_path / name
            js_path.write_text(code + "\n" + ops.EGO_OPEN_TASK_SPACE_JS, encoding="utf-8")
            proc = subprocess.run([node_bin, "--check", str(js_path)], capture_output=True, text=True)
            assert proc.returncode == 0, f"{name} JS syntax error: {proc.stderr}"
    assert "({ gid, hint })" in captured_js["restock-G81569337.mjs"]
    assert "arco-pagination-item-next" in captured_js["reclaim-G81569337.mjs"]
    assert "arco-pagination-item-next" in captured_js["restock-G81569337.mjs"]


def test_run_ego_mjs_parses_result_from_stderr(tmp_path, monkeypatch):
    class DummyProc:
        returncode = 0
        stdout = b""
        stderr = b'__SMART_RESULT__:{"ok": true, "loggedIn": true}\n'

    monkeypatch.setattr(ops.subprocess, "run", lambda *args, **kwargs: DummyProc())
    parsed = ops._run_ego_mjs(tmp_path, "probe.mjs", "console.log('hi');")
    assert parsed == {"ok": True, "loggedIn": True}


def test_run_ego_mjs_injects_open_task_space_helper(tmp_path, monkeypatch):
    class DummyProc:
        returncode = 0
        stdout = b'__SMART_RESULT__:{"ok": true}\n'
        stderr = b""

    monkeypatch.setattr(ops.subprocess, "run", lambda *args, **kwargs: DummyProc())
    parsed = ops._run_ego_mjs(tmp_path, "probe.mjs", 'const task = await openTaskSpace("smart-16688-read");')
    assert parsed == {"ok": True}
    written = (tmp_path / "probe.mjs").read_text(encoding="utf-8")
    assert "async function openTaskSpace(name)" in written
    assert "claimTaskSpace(Number(match[1]))" in written


def test_plan_skips_platform_force_off_shelf_item():
    sku_settings = {"ultra_exclusive_admin": _sku("ultra_exclusive_admin", "p-ultra", 72.0, "G63442398")}
    rules = [_rule("ultra_exclusive_admin", "G63442398", min_stock=5, target_stock=15, max_push=20, enabled=True)]
    ledger = {"ultra_exclusive_admin": {"external_unused": 10, "c16688_sold_unredeemed": 0}}
    shelf_row = _shelf("G63442398", on_shelf=False, stock=28)
    shelf_row["force_off_shelf"] = True
    plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={"p-ultra": {"available": 600, "price_usd": 68.42}},
        ledger_by_sku=ledger,
        shelf_by_gid={"G63442398": shelf_row},
        balance_usd=300.0,
    )
    item = plan["items"][0]
    assert item["decision"] == "noop"
    assert item["reason"] == "platform_force_off_shelf"
    assert item["actions"] == []
    assert any("PLATFORM_FORCE_OFF_SHELF" in w for w in plan["warnings"])


def test_policy_block_and_audit_reject_patterns_and_sibling_exclusion():
    assert ops.is_policy_blocked("16688平台强制下架(Gemini Ultra 20X成品号违规)")
    assert ops.is_policy_blocked("16688平台审核下架，禁上架")
    assert ops.is_policy_blocked("16688平台警告下架(掉订阅暂停上架)")

    sku_settings = {"ultra_exclusive_admin": _sku("ultra_exclusive_admin", "p-ultra", 72.0, "G63442398")}
    rules = [
        _rule("ultra_exclusive_admin", "G63442398", min_stock=10, target_stock=30, max_push=25, enabled=True),
        _rule("ultra_exclusive_admin", "G91219531", min_stock=10, target_stock=30, max_push=25, enabled=True),
    ]
    blocked_row = _shelf("G63442398", on_shelf=False, stock=28)
    blocked_row["force_off_shelf"] = True
    active_row = _shelf("G91219531", on_shelf=True, stock=10)
    plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={"p-ultra": {"available": 40, "price_usd": 68.42}},
        ledger_by_sku={"ultra_exclusive_admin": {"external_unused": 5, "c16688_sold_unredeemed": 0}},
        shelf_by_gid={"G63442398": blocked_row, "G91219531": active_row},
        balance_usd=300.0,
    )
    by_gid = {item["goods_no"]: item for item in plan["items"]}
    assert by_gid["G63442398"]["reason"] == "platform_force_off_shelf"
    assert by_gid["G91219531"]["gid_hard_cap"] == 32
    assert by_gid["G91219531"]["gid_comfort_cap"] == 29
    assert by_gid["G91219531"]["actions"] == [
        {"type": "restock", "count": 19, "target_stock": 29, "before_stock": 10}
    ]


def test_plan_skips_manual_delivery_rows_without_restock_or_off_shelf():
    sku_settings = {"gpt_plus_apple": _sku("gpt_plus_apple", "p-plus", 6.5, "G92514493")}
    rules = [_rule("gpt_plus_apple", "G92514493", min_stock=5, target_stock=15, max_push=20, enabled=True)]
    manual_row = _shelf("G92514493", on_shelf=True, stock=0)
    manual_row["manual_delivery"] = True
    plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={"p-plus": {"available": 50, "price_usd": 4.91}},
        ledger_by_sku={"gpt_plus_apple": {"external_unused": 2, "c16688_unsold_by_gid": {"G92514493": 3}}},
        shelf_by_gid={"G92514493": manual_row},
        balance_usd=300.0,
    )
    item = plan["items"][0]
    assert item["decision"] == "noop"
    assert item["reason"] == "manual_delivery_mode"
    assert item["actions"] == []
    assert item["ledger_shelf_delta"] == 0
    assert any("MANUAL_DELIVERY_MODE" in w for w in plan["warnings"])


def test_shared_product_id_prevents_oversell_across_multiple_skus():
    sku_settings = {
        "gmail_ytb_trial": _sku("gmail_ytb_trial", "p-gmail-shared", 1.2, "G73725925"),
        "gmail_new_recovery": _sku("gmail_new_recovery", "p-gmail-shared", 1.2, "G89861239"),
    }
    rules = [
        _rule("gmail_ytb_trial", "G73725925", min_stock=3, target_stock=10, max_push=10, enabled=True),
        _rule("gmail_new_recovery", "G89861239", min_stock=3, target_stock=10, max_push=15, enabled=True),
    ]
    ledger = {
        "gmail_ytb_trial": {"external_unused": 10, "c16688_sold_unredeemed": 0},
        "gmail_new_recovery": {"external_unused": 0, "c16688_sold_unredeemed": 0},
    }
    shelf = {
        "G73725925": _shelf("G73725925", on_shelf=True, stock=0),
        "G89861239": _shelf("G89861239", on_shelf=True, stock=15),
    }

    tight_plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={"p-gmail-shared": {"available": 25, "price_usd": 0.96}},
        ledger_by_sku=ledger,
        shelf_by_gid=shelf,
        balance_usd=300.0,
    )
    tight_by_gid = {item["goods_no"]: item for item in tight_plan["items"]}
    assert tight_by_gid["G73725925"]["product_committed_outside_shelf"] == 10
    assert tight_by_gid["G89861239"]["product_committed_outside_shelf"] == 10
    assert tight_by_gid["G73725925"]["gid_comfort_cap"] == 5
    assert tight_by_gid["G89861239"]["gid_comfort_cap"] == 6
    assert tight_by_gid["G73725925"]["actions"] == []
    assert tight_by_gid["G89861239"]["actions"] == [
        {"type": "reclaim", "void_count": 9, "target_stock": 6, "before_stock": 15}
    ]

    filtered_plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={"p-gmail-shared": {"available": 35, "price_usd": 0.96}},
        ledger_by_sku=ledger,
        shelf_by_gid=shelf,
        balance_usd=300.0,
        sku_filter={"gmail_ytb_trial"},
    )
    filtered_item = filtered_plan["items"][0]
    assert filtered_item["product_committed_outside_shelf"] == 25
    assert filtered_item["gid_comfort_cap"] == 5
    assert filtered_item["actions"] == [
        {"type": "restock", "count": 5, "target_stock": 5, "before_stock": 0}
    ]

    plenty_plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={"p-gmail-shared": {"available": 91, "price_usd": 0.96}},
        ledger_by_sku=ledger,
        shelf_by_gid=shelf,
        balance_usd=300.0,
    )
    plenty_by_gid = {item["goods_no"]: item for item in plenty_plan["items"]}
    assert plenty_by_gid["G73725925"]["actions"] == [
        {"type": "restock", "count": 10, "target_stock": 10, "before_stock": 0}
    ]
    assert plenty_by_gid["G89861239"]["actions"] == []


def test_fetch_16688_shelf_template_checks_manual_delivery_and_audit_badges(tmp_path, monkeypatch):
    captured: dict[str, str] = {}

    def capture_mjs(workdir: Path, filename: str, js_code: str, timeout_sec: int = 180):
        captured[filename] = js_code
        return {"ok": True, "loggedIn": True, "goods": []}

    monkeypatch.setattr(ops, "_run_ego_mjs", capture_mjs)
    ops.fetch_16688_shelf(tmp_path)
    js_code = captured["01-read-shelf.mjs"]
    assert 'deliverTypeCell.includes("人工")' in js_code
    assert "警告下架" in js_code
    assert "审核不通过" in js_code
    assert "manual_delivery: manualDelivery" in js_code


def test_unlimited_max_cost_zero_relists_new_exclusive_and_guards_invalid_prices():
    sku_settings = {"ultra_exclusive_admin": _sku("ultra_exclusive_admin", "p-ultra", 0.0, "G80111131")}
    rules = [
        _rule(
            "ultra_exclusive_admin",
            "G63442398",
            min_stock=10,
            target_stock=30,
            max_push=25,
            enabled=False,
            note="16688平台强制下架(Gemini Ultra 20X成品号违规)，严禁自动上架或补卡",
        ),
        _rule(
            "ultra_exclusive_admin",
            "G91219531",
            min_stock=10,
            target_stock=30,
            max_push=25,
            enabled=False,
            note="PriceAI商品风险已下架，已切换新链G80111131",
        ),
        _rule(
            "ultra_exclusive_admin",
            "G80111131",
            min_stock=10,
            target_stock=30,
            max_push=25,
            enabled=True,
            note="独享家庭组主号-799新链",
        ),
    ]
    shelf = {
        "G63442398": _shelf("G63442398", on_shelf=False, stock=28),
        "G91219531": _shelf("G91219531", on_shelf=False, stock=0),
        "G80111131": _shelf("G80111131", on_shelf=False, stock=17),
    }
    plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={"p-ultra": {"available": 608, "price_usd": 68.60}},
        ledger_by_sku={"ultra_exclusive_admin": {"external_unused": 8, "c16688_sold_unredeemed": 0}},
        shelf_by_gid=shelf,
        balance_usd=5918.73,
        exclusive_admin_fulfillment_provider="dot_email",
    )
    by_gid = {item["goods_no"]: item for item in plan["items"]}
    assert plan["actionable_count"] == 1
    assert by_gid["G63442398"]["actions"] == []
    assert by_gid["G63442398"]["reason"] == "policy_blocked_off_shelf"
    assert by_gid["G91219531"]["actions"] == []
    assert by_gid["G91219531"]["reason"] == "rule_disabled_off_shelf"
    assert by_gid["G80111131"]["upstream_status"] == "ok"
    assert by_gid["G80111131"]["actions"] == [{"type": "relist", "reason": "upstream_and_stock_ready"}]
    assert by_gid["G80111131"]["projected_on"] is True
    assert by_gid["G80111131"]["projected_stock"] == 17

    summary = ops.build_human_summary(
        mode="audit",
        cloud={"service_active": "active", "health": {"execution_mode": "live"}, "balance_usd": 5918.73, "exclusive_admin_fulfillment_provider": "dot_email"},
        shelf_result={"loggedIn": True, "goods": []},
        plan=plan,
        apply_result=None,
    )
    assert "exclusive=dot_email" in summary
    assert "68.60/unlim" in summary

    zero_price_plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=[rules[2]],
        upstream_by_product_id={"p-ultra": {"available": 608, "price_usd": 0.0}},
        ledger_by_sku={},
        shelf_by_gid={"G80111131": _shelf("G80111131", on_shelf=True, stock=17)},
        balance_usd=5918.73,
        exclusive_admin_fulfillment_provider="dot_email",
    )
    assert zero_price_plan["items"][0]["upstream_status"] == "price_limit_exceeded"
    assert [a["type"] for a in zero_price_plan["items"][0]["actions"]] == ["off_shelf"]


def test_dot_email_provider_preserves_on_shelf_on_canboso_delist_without_blind_relist():
    sku_settings = {
        "ultra_exclusive_admin": _sku("ultra_exclusive_admin", "p-ultra", 0.0, "G80111131"),
        "gpt_plus_ggpay": _sku("gpt_plus_ggpay", "p-ggpay", 6.5, "G81569337"),
    }
    rules = [
        _rule(
            "ultra_exclusive_admin",
            "G63442398",
            min_stock=10,
            target_stock=30,
            enabled=False,
            note="16688平台强制下架，严禁自动上架或补卡",
        ),
        _rule(
            "ultra_exclusive_admin",
            "G91219531",
            min_stock=10,
            target_stock=30,
            enabled=False,
            note="PriceAI商品风险已下架，已切换新链G80111131",
        ),
        _rule(
            "ultra_exclusive_admin",
            "G80111131",
            min_stock=10,
            target_stock=30,
            enabled=True,
            note="独享家庭组主号-799新链",
        ),
        _rule("gpt_plus_ggpay", "G81569337", min_stock=5, target_stock=15, enabled=True),
    ]
    shelf_on = {
        "G63442398": _shelf("G63442398", on_shelf=False, stock=28),
        "G91219531": _shelf("G91219531", on_shelf=False, stock=0),
        "G80111131": _shelf("G80111131", on_shelf=True, stock=17),
        "G81569337": _shelf("G81569337", on_shelf=True, stock=10),
    }
    plan_dot_delist = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={},
        ledger_by_sku={},
        shelf_by_gid=shelf_on,
        balance_usd=5000.0,
        exclusive_admin_fulfillment_provider="dot_email",
    )
    by_gid = {item["goods_no"]: item for item in plan_dot_delist["items"]}
    assert by_gid["G80111131"]["actions"] == []
    assert by_gid["G80111131"]["projected_on"] is True
    assert by_gid["G80111131"]["reason"] == "dot_email_preserve_on_shelf_upstream_delisted"
    assert by_gid["G63442398"]["reason"] == "policy_blocked_off_shelf"
    assert by_gid["G91219531"]["reason"] == "rule_disabled_off_shelf"
    assert [a["type"] for a in by_gid["G81569337"]["actions"]] == ["off_shelf"]
    dot_warnings = [w for w in plan_dot_delist["warnings"] if "DOT_EMAIL_UPSTREAM_UNVERIFIED" in w]
    assert len(dot_warnings) == 1
    assert "G80111131" in dot_warnings[0]

    plan_dot_off = ops.plan_smart_16688_actions(
        sku_settings={"ultra_exclusive_admin": sku_settings["ultra_exclusive_admin"]},
        c16688_rules=[rules[2]],
        upstream_by_product_id={"p-ultra": {"available": 0, "price_usd": 68.60}},
        ledger_by_sku={},
        shelf_by_gid={"G80111131": _shelf("G80111131", on_shelf=False, stock=17)},
        balance_usd=5000.0,
        exclusive_admin_fulfillment_provider="dot_email",
    )
    assert plan_dot_off["actionable_count"] == 0
    assert plan_dot_off["items"][0]["reason"] == "dot_email_skip_relist_upstream_out_of_stock"
    assert plan_dot_off["items"][0]["projected_on"] is False

    plan_canboso_delist = ops.plan_smart_16688_actions(
        sku_settings={"ultra_exclusive_admin": sku_settings["ultra_exclusive_admin"]},
        c16688_rules=[rules[2]],
        upstream_by_product_id={},
        ledger_by_sku={},
        shelf_by_gid={"G80111131": _shelf("G80111131", on_shelf=True, stock=17)},
        balance_usd=5000.0,
        exclusive_admin_fulfillment_provider="canboso",
    )
    assert [a["type"] for a in plan_canboso_delist["items"][0]["actions"]] == ["off_shelf"]
    assert plan_canboso_delist["items"][0]["reason"] == "upstream_delisted"

    plan_dot_price_cap = ops.plan_smart_16688_actions(
        sku_settings={"ultra_exclusive_admin": _sku("ultra_exclusive_admin", "p-ultra", 65.0, "G80111131")},
        c16688_rules=[rules[2]],
        upstream_by_product_id={"p-ultra": {"available": 500, "price_usd": 68.60}},
        ledger_by_sku={},
        shelf_by_gid={"G80111131": _shelf("G80111131", on_shelf=True, stock=17)},
        balance_usd=5000.0,
        exclusive_admin_fulfillment_provider="dot_email",
    )
    assert [a["type"] for a in plan_dot_price_cap["items"][0]["actions"]] == ["off_shelf"]
    assert plan_dot_price_cap["items"][0]["reason"] == "price_limit_exceeded"

    assert "exclusive_admin_fulfillment_provider" in ops.REMOTE_SNAPSHOT_SCRIPT


def test_price_limit_and_parse_max_cost_edge_cases():
    assert ops.parse_max_cost_usd(None) == 0.0
    assert ops.parse_max_cost_usd(-5.0) == -5.0
    assert ops.parse_max_cost_usd(float("nan")) == 0.0
    assert ops.parse_max_cost_usd(float("inf")) == 0.0
    assert ops.parse_max_cost_usd("bad") == 0.0

    for unlimited_cap in (-5.0, None, float("nan"), "bad"):
        assert ops.is_price_limit_exceeded(68.60, unlimited_cap) is False
        plan = ops.plan_smart_16688_actions(
            sku_settings={
                "ultra_exclusive_admin": {
                    **_sku("ultra_exclusive_admin", "p-ultra", 0.0, "G80111131"),
                    "max_cost_usd": unlimited_cap,
                }
            },
            c16688_rules=[_rule("ultra_exclusive_admin", "G80111131", min_stock=10, target_stock=30, enabled=True)],
            upstream_by_product_id={"p-ultra": {"available": 100, "price_usd": 68.60}},
            ledger_by_sku={},
            shelf_by_gid={"G80111131": _shelf("G80111131", on_shelf=False, stock=17)},
            balance_usd=500.0,
            exclusive_admin_fulfillment_provider="dot_email",
        )
        assert plan["items"][0]["upstream_status"] == "ok"
        assert [a["type"] for a in plan["items"][0]["actions"]] == ["relist"]

    exact_cap_plan = ops.plan_smart_16688_actions(
        sku_settings={"ultra_exclusive_admin": _sku("ultra_exclusive_admin", "p-ultra", 68.60, "G80111131")},
        c16688_rules=[_rule("ultra_exclusive_admin", "G80111131", min_stock=10, target_stock=30, enabled=True)],
        upstream_by_product_id={"p-ultra": {"available": 100, "price_usd": 68.60}},
        ledger_by_sku={},
        shelf_by_gid={"G80111131": _shelf("G80111131", on_shelf=False, stock=17)},
        balance_usd=500.0,
        exclusive_admin_fulfillment_provider="dot_email",
    )
    assert ops.is_price_limit_exceeded(68.60, 68.60) is False
    assert exact_cap_plan["items"][0]["upstream_status"] == "ok"
    assert [a["type"] for a in exact_cap_plan["items"][0]["actions"]] == ["relist"]

    for invalid_price in (float("nan"), float("inf"), -1.0):
        bad_price_plan = ops.plan_smart_16688_actions(
            sku_settings={"ultra_exclusive_admin": _sku("ultra_exclusive_admin", "p-ultra", 0.0, "G80111131")},
            c16688_rules=[_rule("ultra_exclusive_admin", "G80111131", min_stock=10, target_stock=30, enabled=True)],
            upstream_by_product_id={"p-ultra": {"available": 100, "price_usd": invalid_price}},
            ledger_by_sku={},
            shelf_by_gid={"G80111131": _shelf("G80111131", on_shelf=True, stock=17)},
            balance_usd=500.0,
            exclusive_admin_fulfillment_provider="dot_email",
        )
        assert bad_price_plan["items"][0]["upstream_status"] == "price_limit_exceeded"
        assert [a["type"] for a in bad_price_plan["items"][0]["actions"]] == ["off_shelf"]


def test_dot_email_guards_and_out_of_stock_preserve_on_shelf():
    sku_settings = {"ultra_exclusive_admin": _sku("ultra_exclusive_admin", "p-ultra", 0.0, "G80111131")}
    rules = [
        _rule(
            "ultra_exclusive_admin",
            "G63442398",
            min_stock=10,
            target_stock=30,
            enabled=False,
            note="16688平台强制下架，严禁自动上架或补卡",
        ),
        _rule("ultra_exclusive_admin", "G91219531", min_stock=10, target_stock=30, enabled=False),
        _rule("ultra_exclusive_admin", "G80111131", min_stock=10, target_stock=30, enabled=True),
        _rule("ultra_exclusive_admin", "G80111132", min_stock=10, target_stock=30, enabled=True),
        _rule("ultra_exclusive_admin", "G80111133", min_stock=10, target_stock=30, enabled=True),
    ]
    shelf = {
        "G63442398": _shelf("G63442398", on_shelf=True, stock=28),
        "G91219531": _shelf("G91219531", on_shelf=True, stock=5),
        "G80111131": _shelf("G80111131", on_shelf=True, stock=17),
        "G80111132": {**_shelf("G80111132", on_shelf=False, stock=10), "force_off_shelf": True},
        "G80111133": {**_shelf("G80111133", on_shelf=True, stock=10), "manual_delivery": True},
    }
    plan_oos = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={"p-ultra": {"available": 0, "price_usd": 68.60}},
        ledger_by_sku={},
        shelf_by_gid=shelf,
        balance_usd=5000.0,
        exclusive_admin_fulfillment_provider="dot_email",
    )
    by_gid = {item["goods_no"]: item for item in plan_oos["items"]}
    assert [a["type"] for a in by_gid["G63442398"]["actions"]] == ["off_shelf"]
    assert by_gid["G63442398"]["reason"] == "policy_blocked"
    assert by_gid["G91219531"]["actions"] == []
    assert by_gid["G91219531"]["reason"] == "dot_email_preserve_on_shelf_upstream_out_of_stock"
    assert by_gid["G80111131"]["actions"] == []
    assert by_gid["G80111131"]["projected_on"] is True
    assert by_gid["G80111131"]["reason"] == "dot_email_preserve_on_shelf_upstream_out_of_stock"
    assert by_gid["G80111132"]["actions"] == []
    assert by_gid["G80111132"]["reason"] == "platform_force_off_shelf"
    assert by_gid["G80111133"]["actions"] == []
    assert by_gid["G80111133"]["reason"] == "manual_delivery_mode"

    low_bal_plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=[_rule("ultra_exclusive_admin", "G80111131", min_stock=10, target_stock=30, enabled=True)],
        upstream_by_product_id={"p-ultra": {"available": 200, "price_usd": 68.60}},
        ledger_by_sku={},
        shelf_by_gid={"G80111131": _shelf("G80111131", on_shelf=False, stock=17)},
        balance_usd=50.0,
        exclusive_admin_fulfillment_provider="dot_email",
    )
    assert low_bal_plan["actionable_count"] == 0
    assert low_bal_plan["items"][0]["actions"] == []
    assert low_bal_plan["items"][0]["reason"] == "skip_relist_insufficient_balance"
    assert low_bal_plan["items"][0]["projected_on"] is False


def test_build_human_summary_provider_fallback_and_unlimited_max_cost_formatting():
    base_item = {
        "sku_key": "ultra_exclusive_admin",
        "goods_no": "G80111131",
        "enabled": True,
        "policy_blocked": False,
        "upstream_status": "ok",
        "upstream_available": 608,
        "upstream_price_usd": 68.60,
        "max_cost_usd": None,
        "external_unused": 0,
        "c16688_sold_unredeemed": 0,
        "product_committed_outside_shelf": 0,
        "shelf_found": True,
        "shelf_on": True,
        "shelf_stock": 17,
        "manual_delivery": False,
        "gid_hard_cap": 585,
        "gid_comfort_cap": 578,
        "decision": "noop",
        "reason": "healthy",
        "actions": [],
    }
    plan = {
        "exclusive_admin_fulfillment_provider": "dot_email",
        "warnings": [],
        "items": [
            {**base_item, "goods_no": "G80111131", "max_cost_usd": None},
            {**base_item, "goods_no": "G80111132", "max_cost_usd": -5.0},
            {**base_item, "goods_no": "G80111133", "max_cost_usd": float("nan")},
            {**base_item, "goods_no": "G80111134", "max_cost_usd": "bad", "upstream_price_usd": None},
        ],
        "actionable_count": 0,
    }
    for cloud_provider_payload in (
        {},
        {"exclusive_admin_fulfillment_provider": None},
        {"exclusive_admin_fulfillment_provider": ""},
    ):
        summary = ops.build_human_summary(
            mode="audit",
            cloud={
                "service_active": "active",
                "health": {"execution_mode": "live"},
                "balance_usd": 5918.73,
                **cloud_provider_payload,
            },
            shelf_result={"loggedIn": True, "goods": []},
            plan=plan,
            apply_result=None,
        )
        assert "exclusive=dot_email" in summary
        assert summary.count("68.60/unlim") == 3
        assert "-/unlim" in summary


def test_stale_rule_goods_no_remaps_to_current_sku_mapping():
    sku_settings = {
        "elevenlabs_131k": _sku(
            "elevenlabs_131k",
            "p-eleven",
            2.9,
            "G11416295",
        )
    }
    rules = [
        _rule(
            "elevenlabs_131k",
            "G87941625",
            min_stock=3,
            target_stock=10,
            max_push=10,
            enabled=True,
        )
    ]
    plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={"p-eleven": {"available": 1163, "price_usd": 2.66}},
        ledger_by_sku={},
        shelf_by_gid={
            "G11416295": _shelf("G11416295", on_shelf=True, stock=10),
        },
        balance_usd=500.0,
    )

    item = plan["items"][0]
    assert item["goods_no"] == "G11416295"
    assert item["configured_goods_no"] == "G87941625"
    assert item["goods_no_remapped"] is True
    assert item["decision"] == "noop"
    assert item["reason"] == "healthy"
    assert plan["actionable_count"] == 0
    assert plan["coverage"]["complete"] is True
    assert any("STALE_RULE_GOODS_NO_REMAPPED" in warning for warning in plan["warnings"])
    assert not any("MISSING_ON_16688" in warning for warning in plan["warnings"])


def test_stale_rule_does_not_duplicate_current_goods_no():
    sku_settings = {"ultra_exclusive_admin": _sku("ultra_exclusive_admin", "p-ultra", 0.0, "G80111131")}
    rules = [
        _rule("ultra_exclusive_admin", "G63442398", enabled=False, note="平台强制下架"),
        _rule("ultra_exclusive_admin", "G91219531", enabled=False),
        _rule("ultra_exclusive_admin", "G80111131", enabled=True),
    ]
    plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={"p-ultra": {"available": 100, "price_usd": 68.60}},
        ledger_by_sku={},
        shelf_by_gid={"G80111131": _shelf("G80111131", on_shelf=True, stock=5)},
        balance_usd=500.0,
    )

    by_gid = {item["goods_no"]: item for item in plan["items"]}
    assert sorted(by_gid) == ["G63442398", "G80111131", "G91219531"]
    assert by_gid["G80111131"]["goods_no_remapped"] is False
    assert by_gid["G80111131"]["reason"] == "healthy"
    assert plan["coverage"]["complete"] is True
    assert not any("STALE_RULE_GOODS_NO_REMAPPED" in warning for warning in plan["warnings"])


def test_unmanaged_on_shelf_sku_uses_upstream_safety_gate():
    sku_settings = {
        "capcut_pro_1m_new": _sku(
            "capcut_pro_1m_new",
            "p-capcut",
            1.9,
            "G22001372",
        ),
        "suno_pro_1m": _sku(
            "suno_pro_1m",
            "p-suno",
            6.8,
            "G44000593",
        ),
    }
    plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=[],
        upstream_by_product_id={
            "p-capcut": {"available": 0, "price_usd": 1.34},
            "p-suno": {"available": 10, "price_usd": 5.69},
        },
        ledger_by_sku={},
        shelf_by_gid={
            "G22001372": _shelf("G22001372", on_shelf=True, stock=8),
            "G44000593": _shelf("G44000593", on_shelf=True, stock=4),
        },
        balance_usd=500.0,
    )

    by_gid = {item["goods_no"]: item for item in plan["items"]}
    assert by_gid["G22001372"]["rule_present"] is False
    assert by_gid["G22001372"]["decision"] == "off_shelf"
    assert by_gid["G22001372"]["reason"] == "unmanaged_upstream_out_of_stock"
    assert [action["type"] for action in by_gid["G22001372"]["actions"]] == ["off_shelf"]
    assert by_gid["G44000593"]["actions"] == []
    assert by_gid["G44000593"]["reason"] == "rule_missing_upstream_ok"
    assert plan["actionable_count"] == 1
    assert set(plan["coverage"]["unmanaged_self_on_shelf"]) == {"G22001372", "G44000593"}
    assert plan["coverage"]["complete"] is False
    assert sum("UNMANAGED_SELF_ON_SHELF" in warning for warning in plan["warnings"]) == 2


def test_unmanaged_on_shelf_unknown_and_docked_goods_are_not_written():
    sku_settings = {
        "gpt_pro_200": _sku("gpt_pro_200", "p-pro200", 98.0, "G31635133"),
    }
    plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=[],
        upstream_by_product_id={"p-pro200": {"available": 100, "price_usd": 87.36}},
        ledger_by_sku={},
        shelf_by_gid={
            "G99999999": _shelf("G99999999", on_shelf=True, stock=2),
            "G88888888": {
                **_shelf("G88888888", on_shelf=True, stock=5),
                "is_docked": True,
            },
        },
        balance_usd=500.0,
    )

    assert plan["items"] == []
    assert plan["actionable_count"] == 0
    assert plan["coverage"]["unmapped_on_shelf"] == ["G99999999"]
    assert plan["coverage"]["docked_on_shelf"] == 1
    assert plan["coverage"]["complete"] is False
    assert any("UNMAPPED_ON_SHELF_16688" in warning for warning in plan["warnings"])


def test_stale_rule_does_not_remap_into_another_skus_goods_no():
    sku_settings = {
        "alpha": _sku("alpha", "p-alpha", 20.0, "G1000001"),
        "beta": _sku("beta", "p-beta", 20.0, "G2000002"),
    }
    rules = [
        _rule("alpha", "G9999999", enabled=False),
        _rule("beta", "G1000001", enabled=True),
    ]
    plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=rules,
        upstream_by_product_id={
            "p-alpha": {"available": 100, "price_usd": 5.0},
            "p-beta": {"available": 100, "price_usd": 5.0},
        },
        ledger_by_sku={},
        shelf_by_gid={
            "G1000001": _shelf("G1000001", on_shelf=True, stock=5),
        },
        balance_usd=500.0,
    )

    by_sku = {item["sku_key"]: item for item in plan["items"]}
    assert by_sku["alpha"]["goods_no"] == "G9999999"
    assert by_sku["alpha"]["goods_no_remapped"] is False
    assert by_sku["alpha"]["decision"] == "missing_on_shelf"
    assert by_sku["beta"]["goods_no"] == "G1000001"
    assert by_sku["beta"]["goods_no_remapped"] is False
    assert len([item for item in plan["items"] if item["goods_no"] == "G1000001"]) == 1


def test_unmanaged_on_shelf_uses_capacity_reserve_and_external_commitments():
    sku_settings = {
        "solo": _sku("solo", "p-solo", 10.0, "G3000003"),
    }
    plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=[],
        upstream_by_product_id={"p-solo": {"available": 5, "price_usd": 5.0}},
        ledger_by_sku={"solo": {"external_unused": 2}},
        shelf_by_gid={
            "G3000003": _shelf("G3000003", on_shelf=True, stock=3),
        },
        balance_usd=500.0,
    )

    item = plan["items"][0]
    assert item["rule_present"] is False
    assert item["product_committed_outside_shelf"] == 2
    assert item["gid_hard_cap"] == 2
    assert item["decision"] == "off_shelf"
    assert item["reason"] == "unmanaged_upstream_capacity_shortfall"
    assert [action["type"] for action in item["actions"]] == ["off_shelf"]
    assert plan["actionable_count"] == 1


def test_unmanaged_on_shelf_counts_sibling_shelf_commitments_for_shared_product():
    sku_settings = {
        "current": _sku("current", "p-shared", 10.0, "G3000003"),
        "sibling": _sku("sibling", "p-shared", 10.0, "G4000004"),
    }
    plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=[],
        upstream_by_product_id={"p-shared": {"available": 7, "price_usd": 5.0}},
        ledger_by_sku={},
        shelf_by_gid={
            "G3000003": _shelf("G3000003", on_shelf=True, stock=2),
            "G4000004": _shelf("G4000004", on_shelf=True, stock=5),
        },
        balance_usd=500.0,
    )

    by_gid = {item["goods_no"]: item for item in plan["items"]}
    assert by_gid["G4000004"]["decision"] == "off_shelf"
    assert by_gid["G4000004"]["reason"] == "unmanaged_upstream_capacity_shortfall"
    assert by_gid["G3000003"]["product_committed_outside_shelf"] == 5
    assert by_gid["G3000003"]["gid_hard_cap"] == 1
    assert by_gid["G3000003"]["decision"] == "off_shelf"
    assert by_gid["G3000003"]["reason"] == "unmanaged_upstream_capacity_shortfall"


def test_unmanaged_on_shelf_does_not_double_count_duplicate_sibling_goods_no():
    sku_settings = {
        "current": _sku("current", "p-shared", 10.0, "G3000003"),
        "sibling_a": _sku("sibling_a", "p-shared", 10.0, "G4000004"),
        "sibling_b": _sku("sibling_b", "p-shared", 10.0, "G4000004"),
    }
    plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=[],
        upstream_by_product_id={"p-shared": {"available": 10, "price_usd": 5.0}},
        ledger_by_sku={},
        shelf_by_gid={
            "G3000003": _shelf("G3000003", on_shelf=True, stock=2),
            "G4000004": _shelf("G4000004", on_shelf=True, stock=4),
        },
        balance_usd=500.0,
    )

    by_gid = {item["goods_no"]: item for item in plan["items"]}
    assert by_gid["G3000003"]["product_committed_outside_shelf"] == 4
    assert by_gid["G3000003"]["gid_hard_cap"] == 4
    assert by_gid["G3000003"]["decision"] == "noop"


def test_sku_filter_does_not_report_mapped_on_shelf_goods_as_unmapped():
    sku_settings = {
        "selected": _sku("selected", "p-selected", 10.0, "G5000005"),
        "other": _sku("other", "p-other", 10.0, "G6000006"),
    }
    plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=[],
        upstream_by_product_id={
            "p-selected": {"available": 100, "price_usd": 5.0},
            "p-other": {"available": 100, "price_usd": 5.0},
        },
        ledger_by_sku={},
        shelf_by_gid={
            "G5000005": _shelf("G5000005", on_shelf=True, stock=2),
            "G6000006": _shelf("G6000006", on_shelf=True, stock=2),
        },
        balance_usd=500.0,
        sku_filter={"selected"},
    )

    assert [item["sku_key"] for item in plan["items"]] == ["selected"]
    assert plan["coverage"]["unmapped_on_shelf"] == []
    assert not any("UNMAPPED_ON_SHELF_16688" in warning for warning in plan["warnings"])


def test_validate_shelf_scrape_fail_closed_conditions():
    assert ops.validate_shelf_scrape({"skipped": True, "loggedIn": True, "goods": []}) == (
        False,
        "browser_skipped",
    )
    assert ops.validate_shelf_scrape({"loggedIn": False, "goods": []}) == (
        False,
        "not_logged_in",
    )
    assert ops.validate_shelf_scrape(
        {"loggedIn": True, "truncated": True, "goods": [_shelf("G1", on_shelf=True, stock=1)]}
    ) == (False, "pagination_truncated")
    assert ops.validate_shelf_scrape(
        {"loggedIn": True, "paginationStalled": True, "goods": [_shelf("G1", on_shelf=True, stock=1)]}
    ) == (False, "pagination_stalled")
    assert ops.validate_shelf_scrape(
        {"loggedIn": True, "expectedTotal": 69, "goods": [_shelf("G1", on_shelf=True, stock=1)]}
    ) == (False, "incomplete_count:1/69")
    assert ops.validate_shelf_scrape(
        {"loggedIn": True, "complete": False, "goods": [_shelf("G1", on_shelf=True, stock=1)]}
    ) == (False, "scrape_marked_incomplete")
    assert ops.validate_shelf_scrape({"loggedIn": True, "goods": [], "emptyConfirmed": False}) == (
        False,
        "empty_unconfirmed",
    )
    assert ops.validate_shelf_scrape({"loggedIn": True, "goods": [], "emptyConfirmed": True}) == (
        True,
        "ok",
    )
    assert ops.validate_shelf_scrape(
        {
            "loggedIn": True,
            "complete": True,
            "expectedTotal": 1,
            "goods": [_shelf("G1", on_shelf=True, stock=2)],
        }
    ) == (True, "ok")


def test_main_apply_aborts_on_incomplete_scrape_and_audit_warns(tmp_path, monkeypatch, capsys):
    cloud_snapshot = {
        "checked_at_utc": "2026-12-24T07:00:00+00:00",
        "service_active": "active",
        "health": {"status": "ok", "execution_mode": "live"},
        "exclusive_admin_fulfillment_provider": "canboso",
        "balance_usd": 500.0,
        "sku_settings": {"demo": _sku("demo", "p-demo", 10.0, "G1000001")},
        "c16688_rules": [_rule("demo", "G1000001", min_stock=3, target_stock=10)],
        "upstream_by_product_id": {"p-demo": {"available": 50, "price_usd": 5.0}},
        "ledger_by_sku": {},
        "status_totals": {"unused": 10},
        "recent_1h": {"completed_1h": 0, "waiting_1h": 0, "cost_usd_1h": 0.0},
        "today_sales": {"submitted_today": 0, "completed_today": 0, "cost_usd_today": 0.0},
        "anomalies": {"agiso_24h_errors": 0},
    }
    monkeypatch.setattr(ops, "DEFAULT_EGO_BASE_DIR", tmp_path)
    monkeypatch.setattr(ops, "fetch_cloud_snapshot", lambda *args, **kwargs: cloud_snapshot)

    called_exec: list[bool] = []
    monkeypatch.setattr(ops, "execute_smart_plan", lambda **kwargs: called_exec.append(True) or {})

    monkeypatch.setattr(
        ops,
        "fetch_16688_shelf",
        lambda workdir: {
            "loggedIn": True,
            "complete": False,
            "paginationStalled": True,
            "expectedTotal": 69,
            "goods": [_shelf("G1000001", on_shelf=True, stock=1)],
        },
    )
    rc_apply = ops.main(["--mode", "apply"])
    assert rc_apply == 4
    assert called_exec == []
    assert "aborting apply" in capsys.readouterr().err

    out_json = tmp_path / "audit.json"
    rc_audit = ops.main(["--mode", "audit", "--json-out", str(out_json)])
    assert rc_audit == 0
    out_text = capsys.readouterr().out
    assert "scrape=pagination_stalled" in out_text
    assert "INCOMPLETE_16688_SCRAPE" in out_text
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["shelf_scrape_complete"] is False
    assert payload["shelf_scrape_reason"] == "pagination_stalled"

    monkeypatch.setattr(
        ops,
        "fetch_16688_shelf",
        lambda workdir: {"loggedIn": False, "goods": []},
    )
    assert ops.main(["--mode", "apply"]) == 3
    assert called_exec == []


def test_pending_import_elevates_warning_blocks_relist_and_marks_unmanaged_reason():
    sku_settings = {
        "on_managed": _sku("on_managed", "p-1", 10.0, "G1000001"),
        "off_managed": _sku("off_managed", "p-2", 10.0, "G1000002"),
        "low_managed": _sku("low_managed", "p-3", 10.0, "G1000003"),
        "on_unmanaged": _sku("on_unmanaged", "p-4", 10.0, "G1000004"),
    }
    plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=[
            _rule("on_managed", "G1000001", min_stock=2, target_stock=10),
            _rule("off_managed", "G1000002", min_stock=2, target_stock=10),
            _rule("low_managed", "G1000003", min_stock=5, target_stock=10),
        ],
        upstream_by_product_id={
            "p-1": {"available": 100, "price_usd": 5.0},
            "p-2": {"available": 100, "price_usd": 5.0},
            "p-3": {"available": 100, "price_usd": 5.0},
            "p-4": {"available": 100, "price_usd": 5.0},
        },
        ledger_by_sku={
            "on_managed": {"c16688_pending_by_gid": {"G1000001": 5}},
            "off_managed": {"c16688_pending_by_gid": {"G1000002": 3}},
            "low_managed": {"c16688_pending_by_gid": {"G1000003": 2}},
            "on_unmanaged": {"c16688_pending_by_gid": {"G1000004": 4}},
        },
        shelf_by_gid={
            "G1000001": _shelf("G1000001", on_shelf=True, stock=8),
            "G1000002": _shelf("G1000002", on_shelf=False, stock=5),
            "G1000003": _shelf("G1000003", on_shelf=True, stock=3),
            "G1000004": _shelf("G1000004", on_shelf=True, stock=6),
        },
        balance_usd=500.0,
    )

    by_gid = {item["goods_no"]: item for item in plan["items"]}
    assert by_gid["G1000001"]["reason"] == "pending_import_needs_confirm"
    assert by_gid["G1000002"]["actions"] == []
    assert by_gid["G1000002"]["reason"] == "skip_relist_pending_import"
    assert by_gid["G1000003"]["actions"] == []
    assert by_gid["G1000003"]["reason"] == "skip_restock_pending_import"
    assert by_gid["G1000004"]["reason"] == "rule_missing_pending_import_needs_confirm"
    assert set(plan["coverage"]["pending_import_on_shelf"]) == {"G1000001", "G1000003", "G1000004"}
    assert any("OpenAPI暂停期间买家提货将被拦截" in w and "G1000001" in w for w in plan["warnings"])
    assert any("OpenAPI暂停期间买家提货将被拦截" in w and "G1000004" in w for w in plan["warnings"])


def test_balance_safety_warns_uncovered_on_shelf_and_restock_exposure():
    sku_settings = {
        "expensive_managed": _sku("expensive_managed", "p-exp", 150.0, "G2000001"),
        "expensive_unmanaged": _sku("expensive_unmanaged", "p-exp2", 150.0, "G2000002"),
        "restock_item": _sku("restock_item", "p-restock", 60.0, "G2000003"),
    }
    plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=[
            _rule("expensive_managed", "G2000001", min_stock=1, target_stock=5),
            _rule("restock_item", "G2000003", min_stock=3, target_stock=10, max_push=10),
        ],
        upstream_by_product_id={
            "p-exp": {"available": 50, "price_usd": 120.0},
            "p-exp2": {"available": 50, "price_usd": 120.0},
            "p-restock": {"available": 100, "price_usd": 40.0},
        },
        ledger_by_sku={},
        shelf_by_gid={
            "G2000001": _shelf("G2000001", on_shelf=True, stock=3),
            "G2000002": _shelf("G2000002", on_shelf=True, stock=2),
            "G2000003": _shelf("G2000003", on_shelf=True, stock=2),
        },
        balance_usd=100.0,
    )

    by_gid = {item["goods_no"]: item for item in plan["items"]}
    assert by_gid["G2000001"]["reason"] == "balance_below_unit_cost"
    assert by_gid["G2000002"]["reason"] == "rule_missing_balance_below_unit_cost"
    assert [act["type"] for act in by_gid["G2000003"]["actions"]] == ["restock"]
    assert any("ON_SHELF_UNCOVERED_BY_BALANCE" in w and "G2000001" in w for w in plan["warnings"])
    assert any("ON_SHELF_UNCOVERED_BY_BALANCE" in w and "G2000002" in w for w in plan["warnings"])
    assert any("RESTOCK_EXPOSURE_EXCEEDS_BALANCE" in w for w in plan["warnings"])


def test_execute_smart_plan_runs_risk_first_order(tmp_path, monkeypatch):
    call_order: list[str] = []

    def fake_toggle(workdir: Path, goods_no: str, target_on_shelf: bool):
        call_order.append(f"toggle:{goods_no}:{target_on_shelf}")
        return {"ok": True}

    def fake_void(workdir: Path, goods_no: str, void_count: int):
        call_order.append(f"void:{goods_no}:{void_count}")
        codes_file = workdir / f"voided-{goods_no}-all.json"
        codes_file.write_text(json.dumps(["CODE-1"]), encoding="utf-8")
        return {
            "ok": True,
            "codesFile": str(codes_file),
            "shelfVerify": {"found": True, "stock": 4, "onShelf": True},
        }

    def fake_post(host: str, remote_dir: str, path: str, body: dict[str, Any]):
        call_order.append(f"post:{path}")
        if "reclaim-codes" in path:
            return {"revoked_count": 1, "already_revoked_count": 0, "skipped_count": 0}
        if path.endswith("/codes/batch"):
            return {
                "batch_id": "BATCH-1",
                "count": 1,
                "codes": ["NEW-1"],
                "export_lines_16688_multiline": "NEW-1",
            }
        return {"confirmed_count": 1}

    def fake_import(workdir: Path, goods_no: str, title_hint: str, payload_file: Path):
        call_order.append(f"import:{goods_no}")
        return {"ok": True, "submitted": True, "missingCount": 0, "shelfVerify": {"found": True, "stock": 6}}

    monkeypatch.setattr(ops, "browser_toggle_shelf", fake_toggle)
    monkeypatch.setattr(ops, "browser_void_unsold_cards", fake_void)
    monkeypatch.setattr(ops, "remote_admin_post", fake_post)
    monkeypatch.setattr(ops, "browser_import_cards", fake_import)

    plan = {
        "items": [
            {
                "sku_key": "item_restock",
                "title": "Restock First In List",
                "goods_no": "G-RESTOCK",
                "shelf_stock": 1,
                "gid_hard_cap": 10,
                "actions": [{"type": "restock", "count": 1, "target_stock": 2, "before_stock": 1}],
            },
            {
                "sku_key": "item_reclaim",
                "title": "Reclaim Second In List",
                "goods_no": "G-RECLAIM",
                "shelf_stock": 5,
                "gid_hard_cap": 4,
                "actions": [{"type": "reclaim", "void_count": 1, "target_stock": 4, "before_stock": 5}],
            },
            {
                "sku_key": "item_off",
                "title": "OffShelf Last In List",
                "goods_no": "G-OFF",
                "shelf_stock": 3,
                "gid_hard_cap": 0,
                "actions": [{"type": "off_shelf", "reason": "upstream_out_of_stock"}],
            },
        ]
    }

    res = ops.execute_smart_plan(plan=plan, host="plan2-prod", remote_dir="/opt/p2", workdir=tmp_path)
    assert res["all_ok"] is True
    assert [entry["goods_no"] for entry in res["executions"]] == ["G-OFF", "G-RECLAIM", "G-RESTOCK"]
    assert call_order[0] == "toggle:G-OFF:False"
    assert call_order[1] == "void:G-RECLAIM:1"
    assert call_order[2] == "post:/api/v1/admin/channel16688/reclaim-codes"
    assert call_order[3] == "post:/api/v1/admin/codes/batch"
    assert call_order[4] == "import:G-RESTOCK"


def test_stale_rule_remap_prevents_two_rules_claiming_same_target_gid():
    sku_settings = {"sku_a": _sku("sku_a", "p-a", 10.0, "G-CURRENT")}
    plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=[
            _rule("sku_a", "G-STALE-1", min_stock=2, target_stock=10),
            _rule("sku_a", "G-STALE-2", min_stock=2, target_stock=10),
        ],
        upstream_by_product_id={"p-a": {"available": 50, "price_usd": 5.0}},
        ledger_by_sku={},
        shelf_by_gid={"G-CURRENT": _shelf("G-CURRENT", on_shelf=True, stock=5)},
        balance_usd=500.0,
    )

    gids = [item["goods_no"] for item in plan["items"]]
    assert gids == ["G-CURRENT", "G-STALE-2"]
    assert plan["items"][0]["goods_no_remapped"] is True
    assert plan["items"][1]["goods_no_remapped"] is False
    assert plan["items"][1]["decision"] == "missing_on_shelf"


def test_build_human_summary_coverage_and_finite_disabled_cap_and_snapshot_sql(tmp_path, monkeypatch):
    sku_settings = {
        "disabled_finite": _sku("disabled_finite", "p-fin", 10.0, "G9000001"),
    }
    plan = ops.plan_smart_16688_actions(
        sku_settings=sku_settings,
        c16688_rules=[_rule("disabled_finite", "G9000001", enabled=False)],
        upstream_by_product_id={"p-fin": {"available": 11, "price_usd": 7.69}},
        ledger_by_sku={},
        shelf_by_gid={"G9000001": _shelf("G9000001", on_shelf=False, stock=7)},
        balance_usd=500.0,
    )
    summary = ops.build_human_summary(
        mode="audit",
        cloud={
            "service_active": "active",
            "health": {"execution_mode": "live"},
            "exclusive_admin_fulfillment_provider": "canboso",
            "balance_usd": 500.0,
            "status_totals": {"unused": 7},
            "recent_1h": {"completed_1h": 0, "waiting_1h": 0, "cost_usd_1h": 0.0},
            "today_sales": {"submitted_today": 0, "completed_today": 0, "cost_usd_today": 0.0},
            "anomalies": {"agiso_24h_errors": 95},
        },
        shelf_result={"loggedIn": True, "complete": True, "goods": [_shelf("G9000001", on_shelf=False, stock=7)]},
        plan=plan,
        apply_result=None,
    )
    assert "agiso_24h_err=95" in summary
    assert "coverage: complete=True managed=1 unmanaged_on=0 pending_on=0 unmapped=0 ambiguous=0 docked=0" in summary
    row_line = next(line for line in summary.splitlines() if "disabled_finite" in line)
    assert "unlim" not in row_line

    assert 'elif st == "purchasing":' in ops.REMOTE_SNAPSHOT_SCRIPT
    assert 'entry["c16688_sold_unredeemed"] += cnt' in ops.REMOTE_SNAPSHOT_SCRIPT
    assert "FROM agiso_events" in ops.REMOTE_SNAPSHOT_SCRIPT
    assert "max(agiso_event_24h_errors, agiso_delivery_24h_errors)" in ops.REMOTE_SNAPSHOT_SCRIPT

    captured_js: list[str] = []

    def fake_run(workdir: Path, name: str, js: str, timeout_sec: int = 120):
        captured_js.append(js)
        return {"ok": True, "loggedIn": True, "goods": []}

    monkeypatch.setattr(ops, "_run_ego_mjs", fake_run)
    ops.fetch_16688_shelf(tmp_path)
    ops.browser_toggle_shelf(tmp_path, "G1", False)
    ops.browser_void_unsold_cards(tmp_path, "G1", 1)
    ops.browser_import_cards(tmp_path, "G1", "title", tmp_path / "payload.json")
    assert ".arco-spin-loading, .arco-spin-mask" in captured_js[0]
    assert "MAX_PAGES = 30" in captured_js[0]
    assert all("pageNo <= 30" in js for js in captured_js[1:])
