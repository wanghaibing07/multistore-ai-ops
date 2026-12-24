#!/usr/bin/env python3
"""Smart shelf, restock, and reclaim controller for Plan 2 + 16688 + Canboso.

Safety guarantees:
- Never purchases/redeems upstream Canboso products.
- Never edits cloud SQLite or .env directly (read-only SQLite + official Plan 2 admin API).
- Never prints secrets, admin tokens, API keys, cookies, buyer contacts, or raw unused codes.
- Audits on-shelf self-managed goods that have no controller rule and never silently treats
  them as healthy; stale rule goods_no values are remapped only when the current SKU mapping
  is present on 16688 and no other rule already manages it.
- Reclaim always voids unsold cards on 16688 FIRST, verifies shelf stock, then calls
  Plan 2 POST /api/v1/admin/channel16688/reclaim-codes.
- Restock uses two-phase browser import: generate unconfirmed 16688 batch (skip_channel_push=True),
  import via ego-browser, verify every code on 16688, then call confirm-import (or auto-reclaim if
  pre-submit check fails).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

POLICY_BLOCK_PATTERN = re.compile(
    r"(规则警告|禁新上|仅保留淘宝|禁上架|平台禁售|停售|平台审核下架|审核下架|审核不通过|审核驳回|强制下架|违规下架|警告下架)"
)
DEFAULT_HOST = "plan2-prod"
DEFAULT_REMOTE_DIR = "/opt/plan2_redeem_service"
DEFAULT_EGO_BASE_DIR = Path(
    os.environ.get("PLAN2_EGO_BASE_DIR")
    or os.environ.get("EGO_BASE_DIR")
    or r"C:\Users\whaib\ego"
)
LOW_BALANCE_WARN_USD = 150.0
LOW_BALANCE_URGENT_USD = 80.0
EXCLUSIVE_ADMIN_SKU_KEYS = frozenset({"ultra_exclusive_admin"})
DOT_FULFILLMENT_PROVIDERS = frozenset({"canboso", "dot_email"})


def hard_reserve(upstream_available: int) -> int:
    """Minimum safety buffer before triggering reclaim/off-shelf."""
    if upstream_available < 3:
        return 0
    if upstream_available < 10:
        return 1
    if upstream_available < 30:
        return 2
    return 3


def comfort_reserve(upstream_available: int) -> int:
    """Comfort buffer used as reclaim/restock target to prevent hourly flapping."""
    if upstream_available < 4:
        return max(0, upstream_available)
    if upstream_available < 10:
        return 2
    if upstream_available < 30:
        return 4
    return min(10, max(5, int(upstream_available * 0.15)))


def is_policy_blocked(note: str) -> bool:
    return bool(POLICY_BLOCK_PATTERN.search((note or "").strip()))


def is_exclusive_admin_sku(sku_key: Optional[str]) -> bool:
    return bool(sku_key and sku_key in EXCLUSIVE_ADMIN_SKU_KEYS)


def normalize_exclusive_provider(provider: Any) -> str:
    raw = str(provider or "canboso").strip().lower()
    return raw if raw in DOT_FULFILLMENT_PROVIDERS else "canboso"


def parse_max_cost_usd(max_cost_usd: Any) -> float:
    try:
        limit = float(max_cost_usd or 0.0)
    except (TypeError, ValueError):
        return 0.0
    return limit if math.isfinite(limit) else 0.0


def is_price_limit_exceeded(price_usd: float, max_cost_usd: Any) -> bool:
    """Align with Plan 2 service._is_price_limit_exceeded: <= 0 means unlimited."""
    limit = parse_max_cost_usd(max_cost_usd)
    return limit > 0 and price_usd > limit


def allocate_proportional_caps(total_cap: int, weights: dict[str, int]) -> dict[str, int]:
    """Allocate an integer cap across GIDs proportionally without exceeding total_cap."""
    if not weights:
        return {}
    clean_total = max(0, int(total_cap))
    clean_weights = {gid: max(1, int(weight)) for gid, weight in weights.items()}
    weight_sum = sum(clean_weights.values())
    if clean_total == 0 or weight_sum <= 0:
        return {gid: 0 for gid in clean_weights}

    exact = {gid: (clean_total * weight) / weight_sum for gid, weight in clean_weights.items()}
    floors = {gid: int(val) for gid, val in exact.items()}
    remainder = clean_total - sum(floors.values())
    if remainder > 0:
        ranked = sorted(
            clean_weights.keys(),
            key=lambda gid: (exact[gid] - floors[gid], clean_weights[gid], gid),
            reverse=True,
        )
        for gid in ranked[:remainder]:
            floors[gid] += 1
    return floors


def plan_smart_16688_actions(
    *,
    sku_settings: dict[str, dict[str, Any]],
    c16688_rules: list[dict[str, Any]],
    upstream_by_product_id: dict[str, dict[str, Any]],
    ledger_by_sku: dict[str, dict[str, Any]],
    shelf_by_gid: dict[str, dict[str, Any]],
    balance_usd: Optional[float] = None,
    exclusive_admin_fulfillment_provider: str = "canboso",
    allow_relist: bool = True,
    allow_restock: bool = True,
    allow_reclaim: bool = True,
    sku_filter: Optional[set[str]] = None,
    goods_filter: Optional[set[str]] = None,
) -> dict[str, Any]:
    """Pure planner computing hysteresis-safe shelf, reclaim, and restock actions."""
    normalized_exclusive_provider = normalize_exclusive_provider(exclusive_admin_fulfillment_provider)
    warnings: list[str] = []
    items: list[dict[str, Any]] = []

    configured_gids: set[str] = set()
    for raw_rule in c16688_rules:
        raw_sku = str(raw_rule.get("sku_key") or "").strip()
        raw_gid = str(raw_rule.get("goods_no") or "").strip()
        if raw_sku and raw_gid:
            configured_gids.add(raw_gid)

    claimed_gids: set[str] = set(configured_gids)
    resolved_rules: list[dict[str, Any]] = []
    for raw_rule in c16688_rules:
        sku_key = str(raw_rule.get("sku_key") or "").strip()
        sku = sku_settings.get(sku_key)
        if not sku:
            continue
        configured_goods_no = str(raw_rule.get("goods_no") or sku.get("goods_no") or "").strip()
        goods_no = configured_goods_no
        current_sku_goods_no = str(sku.get("goods_no") or "").strip()
        goods_no_remapped = False
        if (
            configured_goods_no
            and current_sku_goods_no
            and configured_goods_no != current_sku_goods_no
            and configured_goods_no not in shelf_by_gid
            and current_sku_goods_no in shelf_by_gid
            and current_sku_goods_no not in claimed_gids
        ):
            goods_no = current_sku_goods_no
            goods_no_remapped = True
            claimed_gids.add(goods_no)
        if not goods_no:
            continue
        if sku_filter and sku_key not in sku_filter:
            continue
        if goods_filter and goods_no not in goods_filter:
            continue
        if goods_no_remapped:
            warnings.append(
                f"STALE_RULE_GOODS_NO_REMAPPED: {sku_key} 规则商品号 {configured_goods_no} "
                f"不在 16688 列表，已按 SKU 当前映射改用 {goods_no}"
            )
        resolved_rules.append(
            {
                "sku_key": sku_key,
                "goods_no": goods_no,
                "configured_goods_no": configured_goods_no,
                "goods_no_remapped": goods_no_remapped,
                "min_stock": int(raw_rule.get("min_stock") or 0),
                "target_stock": max(1, int(raw_rule.get("target_stock") or 1)),
                "max_push": max(1, int(raw_rule.get("max_push") or 20)),
                "enabled": bool(raw_rule.get("enabled", True)),
                "note": str(raw_rule.get("note") or "").strip(),
            }
        )

    all_known_gids_by_sku: dict[str, set[str]] = {}
    for sku_key, sku in sku_settings.items():
        default_gid = str(sku.get("goods_no") or "").strip()
        if default_gid:
            all_known_gids_by_sku.setdefault(sku_key, set()).add(default_gid)
    for raw_rule in c16688_rules:
        raw_sku = str(raw_rule.get("sku_key") or "").strip()
        raw_gid = str(raw_rule.get("goods_no") or "").strip()
        if raw_sku and raw_gid:
            all_known_gids_by_sku.setdefault(raw_sku, set()).add(raw_gid)

    skus_by_product_id: dict[str, list[str]] = {}
    for sku_key, sku in sku_settings.items():
        pid = str(sku.get("product_id") or "").strip()
        if pid:
            skus_by_product_id.setdefault(pid, []).append(sku_key)

    rules_by_pool: dict[str, list[dict[str, Any]]] = {}
    for rule in resolved_rules:
        sku = sku_settings[rule["sku_key"]]
        pid = str(sku.get("product_id") or "").strip()
        pool_key = pid if pid else f"__sku__:{rule['sku_key']}"
        rules_by_pool.setdefault(pool_key, []).append(rule)

    if balance_usd is not None:
        if balance_usd < LOW_BALANCE_URGENT_USD:
            warnings.append(f"URGENT_LOW_BALANCE: Canboso余额 ${balance_usd:.2f} 低于 ${LOW_BALANCE_URGENT_USD:.0f}")
        elif balance_usd < LOW_BALANCE_WARN_USD:
            warnings.append(f"LOW_BALANCE_WARN: Canboso余额 ${balance_usd:.2f} 低于 ${LOW_BALANCE_WARN_USD:.0f}")

    planned_restock_exposure_usd = 0.0
    pending_import_on_shelf: list[str] = []

    for pool_key, pool_rules in rules_by_pool.items():
        product_id = "" if pool_key.startswith("__sku__:") else pool_key
        pool_sku_keys = (
            list(skus_by_product_id.get(product_id) or [])
            if product_id
            else [pool_rules[0]["sku_key"]]
        )
        managed_gids = {rule["goods_no"] for rule in pool_rules}
        upstream = upstream_by_product_id.get(product_id) if product_id else None
        raw_pool_avail = None if upstream is None else upstream.get("available")
        pool_upstream_available: Optional[int] = None if raw_pool_avail is None else int(raw_pool_avail)
        raw_pool_price = None if upstream is None else upstream.get("price_usd")
        pool_upstream_price_usd: Optional[float] = (
            float(raw_pool_price) if raw_pool_price is not None else (0.0 if upstream is not None else None)
        )

        product_committed_outside_shelf = 0
        unmanaged_seen_gids: set[str] = set()
        for sibling_sku in pool_sku_keys:
            sibling_ledger = ledger_by_sku.get(sibling_sku) or {}
            product_committed_outside_shelf += int(sibling_ledger.get("external_unused") or 0)
            product_committed_outside_shelf += int(sibling_ledger.get("c16688_sold_unredeemed") or 0)
            for sibling_gid in sorted(all_known_gids_by_sku.get(sibling_sku) or ()):
                if sibling_gid in managed_gids or sibling_gid in unmanaged_seen_gids:
                    continue
                unmanaged_seen_gids.add(sibling_gid)
                sibling_shelf = shelf_by_gid.get(sibling_gid)
                if (
                    sibling_shelf
                    and bool(sibling_shelf.get("on_shelf"))
                    and not sibling_shelf.get("force_off_shelf")
                    and not sibling_shelf.get("manual_delivery")
                ):
                    product_committed_outside_shelf += int(sibling_shelf.get("stock") or 0)

        sku_eval_by_key: dict[str, dict[str, Any]] = {}
        for rule in pool_rules:
            sku_key = rule["sku_key"]
            if sku_key in sku_eval_by_key:
                continue
            sku = sku_settings[sku_key]
            max_cost_usd = parse_max_cost_usd(sku.get("max_cost_usd"))
            is_dot_sku = is_exclusive_admin_sku(sku_key) and normalized_exclusive_provider == "dot_email"
            if upstream is None:
                upstream_status = "upstream_delisted"
            elif (
                pool_upstream_price_usd is None
                or not math.isfinite(pool_upstream_price_usd)
                or pool_upstream_price_usd <= 0
                or is_price_limit_exceeded(pool_upstream_price_usd, max_cost_usd)
            ):
                upstream_status = "price_limit_exceeded"
            elif pool_upstream_available is not None and pool_upstream_available <= 0:
                upstream_status = "upstream_out_of_stock"
            else:
                upstream_status = "ok"
            balance_ok = True
            if balance_usd is not None and pool_upstream_price_usd is not None and pool_upstream_price_usd > 0:
                balance_ok = balance_usd >= pool_upstream_price_usd
            sku_eval_by_key[sku_key] = {
                "sku": sku,
                "max_cost_usd": max_cost_usd,
                "upstream_status": upstream_status,
                "balance_ok": balance_ok,
                "is_dot_sku": is_dot_sku,
            }

        if upstream is not None and pool_upstream_available is not None and pool_upstream_available > 0:
            pool_hard_cap: Optional[int] = max(
                0,
                pool_upstream_available - product_committed_outside_shelf - hard_reserve(pool_upstream_available),
            )
            pool_comfort_cap: Optional[int] = max(
                0,
                pool_upstream_available - product_committed_outside_shelf - comfort_reserve(pool_upstream_available),
            )
        else:
            pool_hard_cap = None
            pool_comfort_cap = None

        participating: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for rule in pool_rules:
            if sku_eval_by_key[rule["sku_key"]]["upstream_status"] != "ok":
                continue
            gid = rule["goods_no"]
            shelf = shelf_by_gid.get(gid)
            if shelf is None:
                continue
            if is_policy_blocked(rule["note"]):
                continue
            if shelf.get("force_off_shelf") or shelf.get("manual_delivery"):
                continue
            if bool(shelf.get("on_shelf")) or rule["enabled"]:
                participating.append((rule, shelf))

        total_participating_stock = sum(int(shelf.get("stock") or 0) for _, shelf in participating)
        weights = {rule["goods_no"]: rule["target_stock"] for rule, _ in participating}
        alloc_hard = (
            allocate_proportional_caps(pool_hard_cap, weights)
            if pool_hard_cap is not None
            else {}
        )
        alloc_comfort = (
            allocate_proportional_caps(pool_comfort_cap, weights)
            if pool_comfort_cap is not None
            else {}
        )
        remaining_pool_restock_headroom: Optional[int] = (
            max(0, pool_comfort_cap - total_participating_stock)
            if pool_comfort_cap is not None
            else None
        )

        for rule in pool_rules:
            sku_key = rule["sku_key"]
            sku_eval = sku_eval_by_key[sku_key]
            sku = sku_eval["sku"]
            max_cost_usd = sku_eval["max_cost_usd"]
            upstream_status = sku_eval["upstream_status"]
            balance_ok = sku_eval["balance_ok"]
            is_dot_sku = bool(sku_eval["is_dot_sku"])
            ledger = ledger_by_sku.get(sku_key) or {}
            external_unused = int(ledger.get("external_unused") or 0)
            c16688_sold_unredeemed = int(ledger.get("c16688_sold_unredeemed") or 0)
            c16688_unsold_by_gid: dict[str, int] = dict(ledger.get("c16688_unsold_by_gid") or {})
            c16688_pending_by_gid: dict[str, int] = dict(ledger.get("c16688_pending_by_gid") or {})
            gid = rule["goods_no"]
            shelf = shelf_by_gid.get(gid)
            policy_blocked = is_policy_blocked(rule["note"])
            min_viable = min(3, max(1, rule["min_stock"]))
            ledger_unsold = int(c16688_unsold_by_gid.get(gid) or 0)
            pending_import = int(c16688_pending_by_gid.get(gid) or 0)
            manual_delivery = bool(shelf.get("manual_delivery")) if shelf else False

            base_item: dict[str, Any] = {
                "sku_key": sku_key,
                "title": str(sku.get("title") or sku_key),
                "goods_no": gid,
                "configured_goods_no": rule["configured_goods_no"],
                "goods_no_remapped": rule["goods_no_remapped"],
                "rule_present": True,
                "enabled": rule["enabled"],
                "policy_blocked": policy_blocked,
                "note": rule["note"],
                "min_stock": rule["min_stock"],
                "target_stock": rule["target_stock"],
                "max_push": rule["max_push"],
                "min_viable": min_viable,
                "upstream_status": upstream_status,
                "upstream_available": pool_upstream_available,
                "upstream_price_usd": pool_upstream_price_usd,
                "max_cost_usd": max_cost_usd,
                "fulfillment_provider": "dot_email" if is_dot_sku else "canboso",
                "external_unused": external_unused,
                "c16688_sold_unredeemed": c16688_sold_unredeemed,
                "product_committed_outside_shelf": product_committed_outside_shelf,
                "shared_product_skus": pool_sku_keys if len(pool_sku_keys) > 1 else [],
                "ledger_unsold_16688": ledger_unsold,
                "pending_import_16688": pending_import,
                "shelf_found": shelf is not None,
                "shelf_title": str(shelf.get("title") or "") if shelf else "",
                "shelf_price_cny": shelf.get("price_cny") if shelf else None,
                "shelf_on": bool(shelf.get("on_shelf")) if shelf else None,
                "shelf_stock": int(shelf.get("stock") or 0) if shelf else None,
                "manual_delivery": manual_delivery,
                "gid_hard_cap": None,
                "gid_comfort_cap": None,
                "actions": [],
                "decision": "noop",
                "reason": "",
                "projected_on": bool(shelf.get("on_shelf")) if shelf else None,
                "projected_stock": int(shelf.get("stock") or 0) if shelf else None,
            }

            if shelf is None:
                if policy_blocked:
                    base_item["decision"] = "noop"
                    base_item["reason"] = "policy_blocked_removed_from_16688"
                else:
                    base_item["decision"] = "missing_on_shelf"
                    base_item["reason"] = "goods_no_not_found_on_16688"
                    warnings.append(f"MISSING_ON_16688: {sku_key} ({gid}) 未在 16688 商品列表找到")
                items.append(base_item)
                continue

            shelf_on = bool(shelf.get("on_shelf"))
            shelf_stock = int(shelf.get("stock") or 0)
            if pending_import > 0:
                if shelf_on:
                    pending_import_on_shelf.append(gid)
                    warnings.append(
                        f"PENDING_IMPORT_16688: {sku_key} ({gid}) 在售但仍有 {pending_import} 张未确认导入码"
                        "（OpenAPI暂停期间买家提货将被拦截）"
                    )
                else:
                    warnings.append(f"PENDING_IMPORT_16688: {sku_key} ({gid}) 仍有 {pending_import} 张未确认导入码")
            if manual_delivery:
                base_item["ledger_shelf_delta"] = 0
            elif ledger_unsold - pending_import > shelf_stock:
                delta = ledger_unsold - pending_import - shelf_stock
                base_item["ledger_shelf_delta"] = delta
            else:
                base_item["ledger_shelf_delta"] = 0

            if policy_blocked:
                if shelf_on:
                    base_item["actions"].append({"type": "off_shelf", "reason": "policy_blocked"})
                    base_item["decision"] = "off_shelf"
                    base_item["reason"] = "policy_blocked"
                    base_item["projected_on"] = False
                else:
                    base_item["decision"] = "noop"
                    base_item["reason"] = "policy_blocked_off_shelf"
                items.append(base_item)
                continue

            if shelf.get("force_off_shelf"):
                base_item["decision"] = "noop"
                base_item["reason"] = "platform_force_off_shelf"
                warnings.append(f"PLATFORM_FORCE_OFF_SHELF: {sku_key} ({gid}) 已被 16688 平台强制/审核下架，跳过自动上架与补卡")
                items.append(base_item)
                continue

            if manual_delivery:
                base_item["decision"] = "noop"
                base_item["reason"] = "manual_delivery_mode"
                warnings.append(f"MANUAL_DELIVERY_MODE: {sku_key} ({gid}) 当前为人工发货模式，跳过自动上下架、补卡与收卡")
                items.append(base_item)
                continue

            if upstream_status != "ok":
                if is_dot_sku and upstream_status in {"upstream_delisted", "upstream_out_of_stock"}:
                    if not rule["enabled"] and not shelf_on:
                        base_item["decision"] = "noop"
                        base_item["reason"] = "rule_disabled_off_shelf"
                    elif shelf_on:
                        base_item["decision"] = "noop"
                        base_item["reason"] = f"dot_email_preserve_on_shelf_{upstream_status}"
                        warnings.append(
                            f"DOT_EMAIL_UPSTREAM_UNVERIFIED: {sku_key} ({gid}) 当前走 Dot 邮件履约，"
                            f"Canboso API 状态为 {upstream_status}，保留在售现状并暂停自动下架/补卡"
                        )
                    else:
                        base_item["decision"] = "noop"
                        base_item["reason"] = f"dot_email_skip_relist_{upstream_status}"
                        warnings.append(
                            f"DOT_EMAIL_UPSTREAM_UNVERIFIED: {sku_key} ({gid}) 当前走 Dot 邮件履约，"
                            f"Canboso API 状态为 {upstream_status}，暂停自动上架/补卡"
                        )
                    items.append(base_item)
                    continue
                if shelf_on:
                    base_item["actions"].append({"type": "off_shelf", "reason": upstream_status})
                    base_item["decision"] = "off_shelf"
                    base_item["reason"] = upstream_status
                    base_item["projected_on"] = False
                else:
                    base_item["decision"] = "noop"
                    base_item["reason"] = f"{upstream_status}_already_off_shelf"
                items.append(base_item)
                continue

            if not rule["enabled"] and not shelf_on:
                base_item["decision"] = "noop"
                base_item["reason"] = "rule_disabled_off_shelf"
                items.append(base_item)
                continue

            if (
                shelf_on
                and not is_dot_sku
                and not balance_ok
                and balance_usd is not None
                and pool_upstream_price_usd is not None
                and pool_upstream_price_usd > 0
            ):
                warnings.append(
                    f"ON_SHELF_UNCOVERED_BY_BALANCE: {sku_key} ({gid}) 在售但 Canboso 余额 "
                    f"${balance_usd:.2f} 不足单件成本 ${pool_upstream_price_usd:.2f}"
                )

            if pool_hard_cap is not None:
                if len(participating) <= 1:
                    gid_hard_cap: Optional[int] = pool_hard_cap
                    gid_comfort_cap: Optional[int] = pool_comfort_cap
                elif total_participating_stock <= pool_hard_cap:
                    gid_hard_cap = max(alloc_hard.get(gid, 0), shelf_stock)
                    gid_comfort_cap = max(alloc_comfort.get(gid, 0), shelf_stock)
                else:
                    gid_hard_cap = alloc_hard.get(gid, 0)
                    gid_comfort_cap = alloc_comfort.get(gid, 0)
            else:
                gid_hard_cap = None
                gid_comfort_cap = None

            base_item["gid_hard_cap"] = gid_hard_cap
            base_item["gid_comfort_cap"] = gid_comfort_cap

            if gid_hard_cap is not None and gid_hard_cap < min_viable:
                if shelf_on:
                    base_item["actions"].append({"type": "off_shelf", "reason": "upstream_below_min_viable"})
                    base_item["decision"] = "off_shelf"
                    base_item["reason"] = "upstream_below_min_viable"
                    base_item["projected_on"] = False
                else:
                    base_item["decision"] = "noop"
                    base_item["reason"] = "stay_off_shelf_below_min_viable"
                items.append(base_item)
                continue

            post_stock = shelf_stock
            post_on = shelf_on
            action_labels: list[str] = []
            reasons: list[str] = []

            if gid_hard_cap is not None and shelf_stock > gid_hard_cap:
                comfort_bound = gid_comfort_cap if gid_comfort_cap is not None else rule["target_stock"]
                reclaim_target = max(min_viable, min(gid_hard_cap, comfort_bound, rule["target_stock"]))
                void_count = shelf_stock - reclaim_target
                if allow_reclaim and void_count > 0:
                    base_item["actions"].append(
                        {
                            "type": "reclaim",
                            "void_count": void_count,
                            "target_stock": reclaim_target,
                            "before_stock": shelf_stock,
                        }
                    )
                    action_labels.append(f"reclaim(-{void_count}->{reclaim_target})")
                    reasons.append("over_upstream_hard_cap")
                    post_stock = reclaim_target
                else:
                    if shelf_on:
                        base_item["actions"].append({"type": "off_shelf", "reason": "over_cap_reclaim_disabled"})
                        action_labels.append("off_shelf")
                        reasons.append("over_cap_reclaim_disabled")
                        post_on = False
                    else:
                        reasons.append("stay_off_shelf_over_cap")
            else:
                wants_restock = rule["enabled"] and allow_restock and shelf_stock <= rule["min_stock"]
                if wants_restock:
                    if not balance_ok:
                        reasons.append("skip_restock_insufficient_balance")
                    elif pending_import > 0:
                        reasons.append("skip_restock_pending_import")
                    else:
                        desired_stock = (
                            rule["target_stock"]
                            if gid_comfort_cap is None
                            else min(rule["target_stock"], gid_comfort_cap)
                        )
                        needed = max(0, desired_stock - shelf_stock)
                        if remaining_pool_restock_headroom is not None:
                            needed = min(needed, remaining_pool_restock_headroom)
                        restock_count = min(rule["max_push"], needed)
                        if restock_count > 0:
                            base_item["actions"].append(
                                {
                                    "type": "restock",
                                    "count": restock_count,
                                    "target_stock": shelf_stock + restock_count,
                                    "before_stock": shelf_stock,
                                }
                            )
                            action_labels.append(f"restock(+{restock_count}->{shelf_stock + restock_count})")
                            reasons.append("below_or_at_min_stock")
                            post_stock = shelf_stock + restock_count
                            if remaining_pool_restock_headroom is not None:
                                remaining_pool_restock_headroom = max(0, remaining_pool_restock_headroom - restock_count)
                            if (
                                not is_dot_sku
                                and pool_upstream_price_usd is not None
                                and pool_upstream_price_usd > 0
                            ):
                                planned_restock_exposure_usd += restock_count * pool_upstream_price_usd

            if (
                not post_on
                and rule["enabled"]
                and allow_relist
                and balance_ok
                and pending_import == 0
                and post_stock > 0
                and (gid_hard_cap is None or post_stock <= gid_hard_cap)
            ):
                base_item["actions"].append({"type": "relist", "reason": "upstream_and_stock_ready"})
                action_labels.append("relist")
                reasons.append("upstream_and_stock_ready")
                post_on = True
            elif not post_on and rule["enabled"] and not balance_ok:
                reasons.append("skip_relist_insufficient_balance")
            elif not post_on and rule["enabled"] and allow_relist and pending_import > 0 and post_stock > 0:
                reasons.append("skip_relist_pending_import")

            if not reasons and post_on:
                if pending_import > 0:
                    reasons.append("pending_import_needs_confirm")
                elif not is_dot_sku and not balance_ok:
                    reasons.append("balance_below_unit_cost")

            base_item["projected_stock"] = post_stock
            base_item["projected_on"] = post_on
            base_item["decision"] = "+".join(action_labels) if action_labels else "noop"
            base_item["reason"] = ",".join(reasons) if reasons else "healthy"
            items.append(base_item)

    managed_gids = {item["goods_no"] for item in items}
    skus_by_goods_no: dict[str, list[str]] = {}
    for sku_key, sku in sku_settings.items():
        gid = str(sku.get("goods_no") or "").strip()
        if gid:
            skus_by_goods_no.setdefault(gid, []).append(sku_key)

    unmanaged_self_on_shelf: list[str] = []
    unmapped_on_shelf: list[str] = []
    ambiguous_on_shelf: list[str] = []
    docked_on_shelf = 0

    for gid, shelf in shelf_by_gid.items():
        if gid in managed_gids or not shelf.get("on_shelf"):
            continue
        if shelf.get("is_docked"):
            docked_on_shelf += 1
            continue
        if shelf.get("manual_delivery") or shelf.get("force_off_shelf"):
            continue
        if goods_filter and gid not in goods_filter:
            continue

        mapped_skus = list(skus_by_goods_no.get(gid) or [])
        if not mapped_skus:
            unmapped_on_shelf.append(gid)
            warnings.append(
                f"UNMAPPED_ON_SHELF_16688: {gid} 仍在售（库存 {int(shelf.get('stock') or 0)}），"
                "但没有 SKU/规则映射，已跳过自动操作"
            )
            continue
        candidate_skus = list(mapped_skus)
        if sku_filter:
            candidate_skus = [sku_key for sku_key in candidate_skus if sku_key in sku_filter]
        if not candidate_skus:
            continue
        if len(candidate_skus) > 1:
            ambiguous_on_shelf.append(gid)
            warnings.append(
                f"AMBIGUOUS_ON_SHELF_16688: {gid} 对应多个 SKU {','.join(sorted(candidate_skus))}，"
                "已跳过自动操作"
            )
            continue

        sku_key = candidate_skus[0]
        sku = sku_settings[sku_key]
        product_id = str(sku.get("product_id") or "").strip()
        upstream = upstream_by_product_id.get(product_id) if product_id else None
        raw_available = None if upstream is None else upstream.get("available")
        upstream_available: Optional[int] = None if raw_available is None else int(raw_available)
        raw_price = None if upstream is None else upstream.get("price_usd")
        upstream_price_usd: Optional[float] = (
            float(raw_price) if raw_price is not None else (0.0 if upstream is not None else None)
        )
        stock = int(shelf.get("stock") or 0)
        ledger = ledger_by_sku.get(sku_key) or {}
        pool_sku_keys = (
            list(skus_by_product_id.get(product_id) or [])
            if product_id
            else [sku_key]
        )
        product_committed_outside_shelf = 0
        counted_shelf_gids: set[str] = set()
        for sibling_sku in pool_sku_keys:
            sibling_ledger = ledger_by_sku.get(sibling_sku) or {}
            product_committed_outside_shelf += int(sibling_ledger.get("external_unused") or 0)
            product_committed_outside_shelf += int(
                sibling_ledger.get("c16688_sold_unredeemed") or 0
            )
            for sibling_gid in sorted(all_known_gids_by_sku.get(sibling_sku) or ()):
                if sibling_gid == gid or sibling_gid in counted_shelf_gids:
                    continue
                counted_shelf_gids.add(sibling_gid)
                sibling_shelf = shelf_by_gid.get(sibling_gid)
                if (
                    sibling_shelf
                    and bool(sibling_shelf.get("on_shelf"))
                    and not sibling_shelf.get("force_off_shelf")
                    and not sibling_shelf.get("manual_delivery")
                ):
                    product_committed_outside_shelf += int(sibling_shelf.get("stock") or 0)
        capacity_cap: Optional[int] = None
        if upstream_available is not None and upstream_available > 0:
            capacity_cap = max(
                0,
                upstream_available
                - product_committed_outside_shelf
                - hard_reserve(upstream_available),
            )
        max_cost_usd = parse_max_cost_usd(sku.get("max_cost_usd"))
        if not product_id:
            upstream_status = "upstream_mapping_missing"
        elif upstream is None:
            upstream_status = "upstream_delisted"
        elif (
            upstream_price_usd is None
            or not math.isfinite(upstream_price_usd)
            or upstream_price_usd <= 0
            or is_price_limit_exceeded(upstream_price_usd, max_cost_usd)
        ):
            upstream_status = "price_limit_exceeded"
        elif upstream_available is not None and upstream_available <= 0:
            upstream_status = "upstream_out_of_stock"
        elif capacity_cap is not None and stock > capacity_cap:
            upstream_status = "upstream_capacity_shortfall"
        else:
            upstream_status = "ok"

        is_dot_sku = (
            is_exclusive_admin_sku(sku_key)
            and normalized_exclusive_provider == "dot_email"
        )
        pending_import = int((ledger.get("c16688_pending_by_gid") or {}).get(gid) or 0)
        unmanaged_balance_uncovered = (
            upstream_status == "ok"
            and not is_dot_sku
            and balance_usd is not None
            and upstream_price_usd is not None
            and upstream_price_usd > 0
            and balance_usd < upstream_price_usd
        )
        unsafe = upstream_status != "ok"
        dot_email_preserved = (
            is_dot_sku
            and upstream_status in {"upstream_delisted", "upstream_out_of_stock"}
        )
        if dot_email_preserved:
            unsafe = False
        actions = (
            [{"type": "off_shelf", "reason": f"unmanaged_{upstream_status}"}]
            if unsafe
            else []
        )
        unmanaged_self_on_shelf.append(gid)
        warnings.append(
            f"UNMANAGED_SELF_ON_SHELF: {sku_key} ({gid}) 在售但无控制器规则；"
            f"上游状态={upstream_status}"
            + (
                "，已计划下架保护"
                if unsafe
                else (
                    "，Dot 邮件履约下保留在售现状并暂停自动操作"
                    if dot_email_preserved
                    else "，本轮不自动补卡、收卡或复架"
                )
            )
        )
        if pending_import > 0:
            pending_import_on_shelf.append(gid)
            warnings.append(
                f"PENDING_IMPORT_16688: {sku_key} ({gid}) 在售（无规则）且仍有 {pending_import} 张未确认导入码"
                "（OpenAPI暂停期间买家提货将被拦截）"
            )
        if unmanaged_balance_uncovered:
            warnings.append(
                f"ON_SHELF_UNCOVERED_BY_BALANCE: {sku_key} ({gid}) 在售（无规则）但 Canboso 余额 "
                f"${balance_usd:.2f} 不足单件成本 ${upstream_price_usd:.2f}"
            )
        items.append(
            {
                "sku_key": sku_key,
                "title": str(sku.get("title") or sku_key),
                "goods_no": gid,
                "configured_goods_no": "",
                "goods_no_remapped": False,
                "rule_present": False,
                "enabled": False,
                "policy_blocked": False,
                "note": "",
                "min_stock": 0,
                "target_stock": 0,
                "max_push": 0,
                "min_viable": 0,
                "upstream_status": upstream_status,
                "upstream_available": upstream_available,
                "upstream_price_usd": upstream_price_usd,
                "max_cost_usd": max_cost_usd,
                "fulfillment_provider": "dot_email" if is_dot_sku else "canboso",
                "external_unused": int(ledger.get("external_unused") or 0),
                "c16688_sold_unredeemed": int(ledger.get("c16688_sold_unredeemed") or 0),
                "product_committed_outside_shelf": product_committed_outside_shelf,
                "shared_product_skus": [
                    other_sku
                    for other_sku, other in sku_settings.items()
                    if other_sku != sku_key
                    and product_id
                    and str(other.get("product_id") or "").strip() == product_id
                ],
                "ledger_unsold_16688": int(
                    (ledger.get("c16688_unsold_by_gid") or {}).get(gid) or 0
                ),
                "pending_import_16688": pending_import,
                "shelf_found": True,
                "shelf_title": str(shelf.get("title") or ""),
                "shelf_price_cny": shelf.get("price_cny"),
                "shelf_on": True,
                "shelf_stock": stock,
                "manual_delivery": False,
                "gid_hard_cap": capacity_cap,
                "gid_comfort_cap": capacity_cap,
                "actions": actions,
                "decision": "off_shelf" if unsafe else "noop",
                "reason": (
                    f"unmanaged_{upstream_status}"
                    if unsafe
                    else (
                        f"dot_email_preserve_on_shelf_{upstream_status}"
                        if dot_email_preserved
                        else (
                            "rule_missing_pending_import_needs_confirm"
                            if pending_import > 0
                            else (
                                "rule_missing_balance_below_unit_cost"
                                if unmanaged_balance_uncovered
                                else "rule_missing_upstream_ok"
                            )
                        )
                    )
                ),
                "projected_on": not unsafe,
                "projected_stock": stock,
            }
        )

    if (
        balance_usd is not None
        and planned_restock_exposure_usd > 0
        and planned_restock_exposure_usd > balance_usd
    ):
        warnings.append(
            f"RESTOCK_EXPOSURE_EXCEEDS_BALANCE: 本轮计划补卡潜在总成本 ${planned_restock_exposure_usd:.2f} "
            f"高于当前 Canboso 余额 ${balance_usd:.2f}（提货时按单扣费，请留意余额）"
        )

    return {
        "balance_usd": balance_usd,
        "exclusive_admin_fulfillment_provider": normalized_exclusive_provider,
        "warnings": warnings,
        "items": items,
        "actionable_count": sum(1 for item in items if item["actions"]),
        "coverage": {
            "managed_rule_count": len(resolved_rules),
            "managed_goods_count": len(managed_gids),
            "unmanaged_self_on_shelf": unmanaged_self_on_shelf,
            "pending_import_on_shelf": pending_import_on_shelf,
            "unmapped_on_shelf": unmapped_on_shelf,
            "ambiguous_on_shelf": ambiguous_on_shelf,
            "docked_on_shelf": docked_on_shelf,
            "complete": not (unmanaged_self_on_shelf or unmapped_on_shelf or ambiguous_on_shelf),
        },
    }


def _run_ssh_python(host: str, remote_dir: str, script: str, payload: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    remote_python = f"{remote_dir.rstrip('/')}/.venv/bin/python"
    wrapper = (
        "import json, sys\n"
        f"REMOTE_DIR = {remote_dir!r}\n"
        f"PAYLOAD = json.loads({json.dumps(payload or {}, ensure_ascii=False)!r})\n"
        + script
    )
    proc = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", host, remote_python, "-"],
        input=wrapper.encode("utf-8"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if proc.returncode != 0:
        err_text = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"SSH remote Python failed on {host} (exit {proc.returncode}): {err_text[:600]}")
    out_text = proc.stdout.decode("utf-8", errors="replace").strip()
    if not out_text:
        raise RuntimeError(f"SSH remote Python returned empty stdout on {host}")
    return json.loads(out_text.splitlines()[-1])


REMOTE_SNAPSHOT_SCRIPT = r"""
import os, sqlite3, subprocess, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, REMOTE_DIR)

def load_dotenv_file(env_path: Path) -> None:
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        os.environ.setdefault(key, value)

load_dotenv_file(Path(REMOTE_DIR) / ".env")

from backend.config import Settings
from backend.gateways import CanbosoClient, parse_env_channel16688_restock_rules
from backend.agiso import parse_env_restock_rules

settings = Settings.from_env()
canboso = CanbosoClient(
    settings.canboso_base_url,
    settings.canboso_api_secret,
    timeout=settings.canboso_timeout_seconds,
    products_cache_ttl_seconds=0.0,
    max_get_retries=settings.canboso_get_retries,
)

balance_data = canboso.get_balance()
balance_usd = float(balance_data.get("balanceUsd", balance_data.get("balance", 0.0)))
catalog_data = canboso.list_products(force_refresh=True)
upstream_by_product_id = {}
for prod in catalog_data.get("products") or []:
    pid = str(prod.get("productId") or "").strip()
    if not pid:
        continue
    avail = (prod.get("availability") or {}).get("available")
    price_amt = (prod.get("price") or {}).get("amount", 0.0)
    upstream_by_product_id[pid] = {
        "productId": pid,
        "name": str(prod.get("name") or ""),
        "productType": str(prod.get("productType") or ""),
        "available": None if avail is None else int(avail),
        "price_usd": float(price_amt),
    }

c16688_rules = parse_env_channel16688_restock_rules(settings.channel16688_restock_rules_json)
agiso_rules = parse_env_restock_rules(settings.agiso_restock_rules_json)

service_active = subprocess.run(
    ["systemctl", "is-active", "plan2-redeem.service"],
    stdout=subprocess.PIPE,
    stderr=subprocess.DEVNULL,
    text=True,
    check=False,
).stdout.strip()

health_info = {}
try:
    with urllib.request.urlopen("http://127.0.0.1:8000/api/v1/health", timeout=5) as resp:
        health_info = json.loads(resp.read().decode("utf-8"))
except Exception as exc:
    health_info = {"error": str(exc)}

conn = sqlite3.connect(f"file:{settings.db_path}?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
try:
    sku_settings = {
        row["sku_key"]: dict(row)
        for row in conn.execute("SELECT * FROM sku_settings ORDER BY sku_key").fetchall()
    }

    rt_provider = ""
    try:
        rt_row = conn.execute(
            "SELECT value FROM runtime_settings WHERE key='exclusive_admin_fulfillment_provider'"
        ).fetchone()
        if rt_row and rt_row["value"]:
            rt_provider = str(rt_row["value"]).strip().lower()
    except sqlite3.OperationalError:
        rt_provider = ""
    exclusive_admin_fulfillment_provider = (
        rt_provider
        or str(getattr(settings, "exclusive_admin_fulfillment_provider", "canboso") or "canboso").strip().lower()
    )
    if exclusive_admin_fulfillment_provider not in {"canboso", "dot_email"}:
        exclusive_admin_fulfillment_provider = "canboso"

    status_totals = {
        row["status"]: int(row["cnt"])
        for row in conn.execute("SELECT status, COUNT(*) AS cnt FROM codes GROUP BY status").fetchall()
    }

    ledger_by_sku = {}
    for sku_key in sku_settings:
        ledger_by_sku[sku_key] = {
            "total_unused": 0,
            "external_unused": 0,
            "external_by_channel": {},
            "c16688_sold_unredeemed": 0,
            "c16688_unsold_ledger": 0,
            "c16688_unsold_by_gid": {},
            "c16688_pending_by_gid": {},
            "purchasing": 0,
            "waiting_fulfillment": 0,
            "needs_manual_review": 0,
            "completed": 0,
        }

    for row in conn.execute(
        "SELECT sku_key, channel, COALESCE(goods_no, '') AS goods_no, status, "
        "CASE WHEN COALESCE(external_order_id, '') != '' THEN 1 ELSE 0 END AS has_ext, "
        "COUNT(*) AS cnt "
        "FROM codes GROUP BY sku_key, channel, COALESCE(goods_no, ''), status, has_ext"
    ).fetchall():
        entry = ledger_by_sku.setdefault(
            row["sku_key"],
            {
                "total_unused": 0,
                "external_unused": 0,
                "external_by_channel": {},
                "c16688_sold_unredeemed": 0,
                "c16688_unsold_ledger": 0,
                "c16688_unsold_by_gid": {},
                "c16688_pending_by_gid": {},
                "purchasing": 0,
                "waiting_fulfillment": 0,
                "needs_manual_review": 0,
                "completed": 0,
            },
        )
        st = row["status"]
        cnt = int(row["cnt"])
        ch = row["channel"]
        gid = row["goods_no"] or str((sku_settings.get(row["sku_key"]) or {}).get("goods_no") or "")
        if st == "unused":
            entry["total_unused"] += cnt
            if ch == "16688":
                if row["has_ext"]:
                    entry["c16688_sold_unredeemed"] += cnt
                else:
                    entry["c16688_unsold_ledger"] += cnt
                    if gid:
                        entry["c16688_unsold_by_gid"][gid] = entry["c16688_unsold_by_gid"].get(gid, 0) + cnt
            else:
                entry["external_unused"] += cnt
                entry["external_by_channel"][ch] = entry["external_by_channel"].get(ch, 0) + cnt
        elif st == "purchasing":
            entry["purchasing"] += cnt
            if ch != "16688":
                entry["external_unused"] += cnt
            else:
                entry["c16688_sold_unredeemed"] += cnt
        elif st in {"waiting_fulfillment", "needs_manual_review", "completed"}:
            entry[st] += cnt

    for row in conn.execute(
        '''SELECT c.sku_key, COALESCE(c.goods_no, '') AS goods_no, COUNT(*) AS cnt
           FROM codes c
           WHERE c.channel='16688' AND c.status='unused'
             AND EXISTS (
               SELECT 1 FROM audit_events a WHERE a.code=c.code AND a.reason='issued_16688_import_uncertain'
             )
             AND NOT EXISTS (
               SELECT 1 FROM audit_events a WHERE a.code=c.code
               AND a.reason IN ('channel16688_sold_sync', 'channel16688_order_verified')
             )
           GROUP BY c.sku_key, COALESCE(c.goods_no, '')'''
    ).fetchall():
        entry = ledger_by_sku.get(row["sku_key"])
        if entry is not None:
            gid = row["goods_no"] or str((sku_settings.get(row["sku_key"]) or {}).get("goods_no") or "")
            if gid:
                entry["c16688_pending_by_gid"][gid] = int(row["cnt"])

    now_utc = datetime.now(timezone.utc)
    shanghai_now = now_utc.astimezone(timezone(timedelta(hours=8)))
    one_hour_ago = (shanghai_now - timedelta(hours=1)).isoformat(timespec="seconds")
    today_start_shanghai = shanghai_now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")
    ago_24h_shanghai = (shanghai_now - timedelta(hours=24)).isoformat(timespec="seconds")

    recent_1h = dict(
        conn.execute(
            '''SELECT
                 COALESCE(SUM(CASE WHEN status='completed' THEN 1 ELSE 0 END), 0) AS completed_1h,
                 COALESCE(SUM(CASE WHEN status='waiting_fulfillment' THEN 1 ELSE 0 END), 0) AS waiting_1h,
                 ROUND(COALESCE(SUM(cost_usd), 0), 2) AS cost_usd_1h
               FROM codes WHERE submitted_at IS NOT NULL AND julianday(submitted_at) >= julianday(?)''',
            (one_hour_ago,),
        ).fetchone()
    )
    today_sales = dict(
        conn.execute(
            '''SELECT
                 COUNT(*) AS submitted_today,
                 COALESCE(SUM(CASE WHEN status='completed' THEN 1 ELSE 0 END), 0) AS completed_today,
                 ROUND(COALESCE(SUM(cost_usd), 0), 2) AS cost_usd_today
               FROM codes WHERE submitted_at IS NOT NULL AND julianday(submitted_at) >= julianday(?)''',
            (today_start_shanghai,),
        ).fetchone()
    )

    agiso_delivery_24h_errors = int(
        conn.execute(
            "SELECT COUNT(*) FROM agiso_deliveries WHERE updated_at IS NOT NULL AND julianday(updated_at) >= julianday(?) AND COALESCE(last_error, '') != ''",
            (ago_24h_shanghai,),
        ).fetchone()[0]
    )
    try:
        agiso_event_24h_errors = int(
            conn.execute(
                '''SELECT COUNT(*) FROM agiso_events
                   WHERE created_at IS NOT NULL
                     AND julianday(created_at) >= julianday(?)
                     AND (
                       LOWER(COALESCE(status, '')) LIKE '%error%'
                       OR LOWER(COALESCE(status, '')) LIKE '%fail%'
                       OR LOWER(COALESCE(status, '')) IN (
                         'invalid_timestamp', 'timestamp_expired', 'invalid_sign',
                         'invalid_aopic', 'invalid_json', 'invalid_payload',
                         'missing_access_token', 'quantity_limit_exceeded', 'push_cards_partial'
                       )
                     )''',
                (ago_24h_shanghai,),
            ).fetchone()[0]
        )
    except sqlite3.OperationalError:
        agiso_event_24h_errors = 0

    anomalies = {
        "purchasing": [
            {
                "code_tail": row["code"][-4:],
                "sku_key": row["sku_key"],
                "channel": row["channel"],
                "submitted_at": row["submitted_at"],
                "updated_at": row["updated_at"],
            }
            for row in conn.execute(
                "SELECT code, sku_key, channel, submitted_at, updated_at FROM codes WHERE status='purchasing'"
            ).fetchall()
        ],
        "waiting_fulfillment": [
            {
                "code_tail": row["code"][-4:],
                "sku_key": row["sku_key"],
                "channel": row["channel"],
                "submitted_at": row["submitted_at"],
                "updated_at": row["updated_at"],
            }
            for row in conn.execute(
                "SELECT code, sku_key, channel, submitted_at, updated_at FROM codes WHERE status='waiting_fulfillment'"
            ).fetchall()
        ],
        "needs_manual_review": [
            {
                "code_tail": row["code"][-4:],
                "sku_key": row["sku_key"],
                "channel": row["channel"],
                "last_error_code": row["last_error_code"],
                "updated_at": row["updated_at"],
            }
            for row in conn.execute(
                "SELECT code, sku_key, channel, last_error_code, updated_at FROM codes WHERE status='needs_manual_review'"
            ).fetchall()
        ],
        "agiso_delivery_24h_errors": agiso_delivery_24h_errors,
        "agiso_event_24h_errors": agiso_event_24h_errors,
        "agiso_24h_errors": max(agiso_event_24h_errors, agiso_delivery_24h_errors),
    }
finally:
    conn.close()

print(json.dumps({
    "checked_at_utc": now_utc.isoformat(),
    "service_active": service_active,
    "health": health_info,
    "exclusive_admin_fulfillment_provider": exclusive_admin_fulfillment_provider,
    "balance_usd": round(balance_usd, 2),
    "upstream_total_products": len(upstream_by_product_id),
    "upstream_by_product_id": upstream_by_product_id,
    "sku_settings": sku_settings,
    "c16688_rules": c16688_rules,
    "agiso_rules": agiso_rules,
    "status_totals": status_totals,
    "ledger_by_sku": ledger_by_sku,
    "recent_1h": recent_1h,
    "today_sales": today_sales,
    "anomalies": anomalies,
}, ensure_ascii=False))
"""


REMOTE_ADMIN_POST_SCRIPT = r"""
import os, urllib.error, urllib.request
from pathlib import Path

def read_admin_token(env_path: Path) -> str:
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() == "PLAN2_ADMIN_TOKEN":
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
                value = value[1:-1]
            return value
    raise RuntimeError("PLAN2_ADMIN_TOKEN not found in remote .env")

token = read_admin_token(Path(REMOTE_DIR) / ".env")
url = "http://127.0.0.1:8000" + str(PAYLOAD["path"])
data = json.dumps(PAYLOAD.get("body") or {}, ensure_ascii=False).encode("utf-8")
req = urllib.request.Request(
    url,
    data=data,
    method="POST",
    headers={
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    },
)
try:
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        print(json.dumps({"status_code": resp.status, "body": json.loads(raw) if raw else {}}, ensure_ascii=False))
except urllib.error.HTTPError as exc:
    raw = exc.read().decode("utf-8", errors="replace")
    try:
        parsed = json.loads(raw) if raw else {}
    except Exception:
        parsed = {"raw": raw[:400]}
    print(json.dumps({"status_code": exc.code, "body": parsed}, ensure_ascii=False))
"""


def fetch_cloud_snapshot(host: str, remote_dir: str) -> dict[str, Any]:
    return _run_ssh_python(host, remote_dir, REMOTE_SNAPSHOT_SCRIPT)


def remote_admin_post(host: str, remote_dir: str, path: str, body: dict[str, Any]) -> dict[str, Any]:
    resp = _run_ssh_python(
        host,
        remote_dir,
        REMOTE_ADMIN_POST_SCRIPT,
        payload={"path": path, "body": body},
    )
    status_code = int(resp.get("status_code") or 0)
    if status_code < 200 or status_code >= 300:
        raise RuntimeError(f"Plan 2 admin API {path} returned HTTP {status_code}: {resp.get('body')}")
    return resp.get("body") or {}


def _file_url(path: Path) -> str:
    posix = path.resolve().as_posix()
    if not posix.startswith("/"):
        posix = "/" + posix
    return "file://" + urllib.parse.quote(posix, safe="/:")


EGO_OPEN_TASK_SPACE_JS = r"""
async function openTaskSpace(name) {
  try {
    return await taskSpace(name);
  } catch (err) {
    const msg = String(err?.message || err || "");
    const match = msg.match(/belongs to the user \(id (\d+)\)/i);
    if (match && typeof claimTaskSpace === "function") {
      await claimTaskSpace(Number(match[1]));
      return await taskSpace(name);
    }
    throw err;
  }
}

async function openTaskPage(task) {
  if (typeof task.newPage === "function") {
    return await task.newPage();
  }
  return task.page("p1");
}
"""


def _run_ego_mjs(workdir: Path, filename: str, js_code: str, timeout_sec: int = 180) -> dict[str, Any]:
    workdir.mkdir(parents=True, exist_ok=True)
    script_path = workdir / filename
    full_js = js_code + ("\n" + EGO_OPEN_TASK_SPACE_JS if "openTaskSpace(" in js_code else "")
    script_path.write_text(full_js, encoding="utf-8")
    proc = subprocess.run(
        ["ego-browser", "nodejs", "-e", f"await import('{_file_url(script_path)}')"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout_sec,
        check=False,
    )
    stdout = proc.stdout.decode("utf-8", errors="replace")
    stderr = proc.stderr.decode("utf-8", errors="replace")
    marker = "__SMART_RESULT__:"
    for line in reversed(stdout.splitlines() + stderr.splitlines()):
        if line.startswith(marker):
            return json.loads(line[len(marker):])
    raise RuntimeError(
        f"ego-browser script {filename} failed (exit {proc.returncode}): "
        f"stderr={stderr.strip()[:400]} stdout_tail={stdout.strip()[-400:]}"
    )


def fetch_16688_shelf(workdir: Path) -> dict[str, Any]:
    js = r"""
await (async () => {
const task = await openTaskSpace("smart-16688-read");
try {
  const page = await openTaskPage(task);
  await page.goto("https://www.16688.store/merchant/goods/list", { waitUntil: "domcontentloaded", timeout: 25000 });
  let initialEmptyConfirmed = false;
  for (let i = 0; i < 25; i++) {
    await page.waitForTimeout(500);
    const ready = await page.evaluate(() => ({
      url: location.href,
      rows: document.querySelectorAll("table tbody tr").length,
      empty: Boolean(document.querySelector(".arco-empty")) || /暂无数据/.test(document.body?.innerText || ""),
      loading: Boolean(document.querySelector(".arco-spin-loading, .arco-spin-mask")),
    }));
    if (ready.url.includes("/login")) {
      console.log("__SMART_RESULT__:" + JSON.stringify({ loggedIn: false, url: ready.url, goods: [] }));
      return;
    }
    if (ready.rows > 0) break;
    if (ready.empty && !ready.loading) {
      initialEmptyConfirmed = true;
      break;
    }
  }
  await page.waitForTimeout(800);

  const MAX_PAGES = 30;
  const goodsMap = new Map();
  let pagesScanned = 0;
  let expectedTotal = null;
  let truncated = false;
  let paginationStalled = false;
  let emptyConfirmed = initialEmptyConfirmed;

  for (let pageNo = 1; pageNo <= MAX_PAGES; pageNo++) {
    const pageData = await page.evaluate(() => {
      if (location.href.includes("/login")) return { loggedIn: false, url: location.href, rows: [] };
      const trs = Array.from(document.querySelectorAll("table tbody tr"));
      const rows = [];
      for (const tr of trs) {
        const text = (tr.innerText || "").replace(/\s+/g, " ").trim();
        const gidMatch = text.match(/\b(G\d{6,})\b/);
        if (!gidMatch) continue;
        const gid = gidMatch[1];
        const tds = Array.from(tr.querySelectorAll("td"));
        const sw = tr.querySelector("button[role='switch'], button.arco-switch");
        const onShelf = sw ? sw.getAttribute("aria-checked") === "true" : false;
        const stockCell = (tds[5]?.innerText || text).replace(/\s+/g, " ").trim();
        let stock = 0;
        const stockMatch = stockCell.match(/(\d+)\s*张/) || text.match(/卡密\s*(?:预警\s*)?(\d+)\s*张/);
        if (stockMatch) stock = Number(stockMatch[1]);
        const titleCellText = (tds[1]?.innerText || "").replace(/\s+/g, " ").trim();
        const isDocked = /(?:^|\s)对接(?:\s|$)|对接\s*G\d{6,}/.test(titleCellText) || (stockCell.includes("对接") && !stockCell.includes("卡密"));
        const soldMatch = ((tds[6]?.innerText || "").trim()).match(/(\d+)/);
        const sold = soldMatch ? Number(soldMatch[1]) : 0;
        const priceMatch = text.match(/¥\s*([0-9]+(?:\.[0-9]+)?)/);
        const priceCny = priceMatch ? Number(priceMatch[1]) : null;
        const titleRaw = (tds[1]?.innerText || tds[0]?.innerText || "").split("\n").map(s => s.trim()).filter(Boolean);
        const title = titleRaw.find(s => !/^G\d{6,}$/.test(s)) || titleRaw[0] || "";
        const deliverTypeCell = (tds[4]?.innerText || "").replace(/\s+/g, " ").trim();
        const manualDelivery = deliverTypeCell.includes("人工");
        const forceOffShelf = /强制下架|违规下架|平台下架|警告下架|平台审核下架|审核下架|审核不通过|审核驳回|审核失败|待审核|审核中/.test(titleCellText + " " + text);
        rows.push({
          goods_no: gid,
          title: title.slice(0, 80),
          price_cny: priceCny,
          stock,
          sold,
          on_shelf: onShelf,
          is_docked: isDocked,
          delivery_type: deliverTypeCell,
          manual_delivery: manualDelivery,
          force_off_shelf: forceOffShelf,
        });
      }
      const nextBtn = document.querySelector(".arco-pagination-item-next:not(.arco-pagination-item-disabled)");
      const activeEl = document.querySelector(".arco-pagination-item-active");
      const activePageMatch = (activeEl?.innerText || "").trim().match(/(\d+)/);
      const activePage = activePageMatch ? Number(activePageMatch[1]) : null;
      const totalText = (
        document.querySelector(".arco-pagination-total")?.innerText ||
        document.querySelector(".arco-pagination")?.innerText ||
        ""
      ).replace(/\s+/g, " ");
      const totalMatch = totalText.match(/共\s*(\d+)\s*条/);
      const expectedTotal = totalMatch ? Number(totalMatch[1]) : null;
      const empty = rows.length === 0 && (Boolean(document.querySelector(".arco-empty")) || /暂无数据/.test(document.body?.innerText || ""));
      return {
        loggedIn: true,
        url: location.href,
        rows,
        hasNext: Boolean(nextBtn),
        activePage,
        expectedTotal,
        firstGid: rows[0]?.goods_no || "",
        empty,
      };
    });

    if (!pageData.loggedIn) {
      console.log("__SMART_RESULT__:" + JSON.stringify({ loggedIn: false, url: pageData.url, goods: [] }));
      return;
    }
    pagesScanned += 1;
    if (pageData.expectedTotal !== null) expectedTotal = pageData.expectedTotal;
    if (pageData.empty) emptyConfirmed = true;
    for (const row of pageData.rows) {
      goodsMap.set(row.goods_no, row);
    }
    if (!pageData.hasNext) break;
    if (pageNo >= MAX_PAGES) {
      truncated = true;
      break;
    }
    const prevActivePage = pageData.activePage;
    const prevFirstGid = pageData.firstGid;
    await page.evaluate(() => {
      document.querySelector(".arco-pagination-item-next:not(.arco-pagination-item-disabled)")?.click();
    });
    let advanced = false;
    for (let w = 0; w < 20; w++) {
      await page.waitForTimeout(400);
      const cur = await page.evaluate(() => {
        if (location.href.includes("/login")) return { loggedIn: false, url: location.href };
        const activeEl = document.querySelector(".arco-pagination-item-active");
        const activePageMatch = (activeEl?.innerText || "").trim().match(/(\d+)/);
        const activePage = activePageMatch ? Number(activePageMatch[1]) : null;
        const firstTr = document.querySelector("table tbody tr");
        const firstText = (firstTr?.innerText || "").replace(/\s+/g, " ");
        const firstMatch = firstText.match(/\b(G\d{6,})\b/);
        return {
          loggedIn: true,
          activePage,
          firstGid: firstMatch ? firstMatch[1] : "",
          loading: Boolean(document.querySelector(".arco-spin-loading, .arco-spin-mask")),
        };
      });
      if (!cur.loggedIn) {
        console.log("__SMART_RESULT__:" + JSON.stringify({ loggedIn: false, url: cur.url, goods: [] }));
        return;
      }
      const rowChanged = Boolean(cur.firstGid) && cur.firstGid !== prevFirstGid;
      const pageChanged = prevActivePage !== null && cur.activePage !== null && cur.activePage !== prevActivePage;
      if ((prevFirstGid ? rowChanged : (rowChanged || pageChanged)) && !cur.loading) {
        advanced = true;
        break;
      }
    }
    if (!advanced) {
      paginationStalled = true;
      break;
    }
    await page.waitForTimeout(300);
  }

  const goods = Array.from(goodsMap.values());
  const complete =
    !truncated &&
    !paginationStalled &&
    (goods.length > 0 || emptyConfirmed) &&
    (expectedTotal === null || goods.length >= expectedTotal);

  console.log("__SMART_RESULT__:" + JSON.stringify({
    loggedIn: true,
    checkedAt: new Date().toISOString(),
    complete,
    pagesScanned,
    expectedTotal,
    truncated,
    paginationStalled,
    emptyConfirmed,
    goods,
  }));
} finally {
  await task.finish({ keep: [] });
}
})();
"""
    return _run_ego_mjs(workdir, "01-read-shelf.mjs", js, timeout_sec=180)


def validate_shelf_scrape(shelf_result: dict[str, Any]) -> tuple[bool, str]:
    """Fail-closed check ensuring 16688 shelf scrape is logged in and complete before apply."""
    if shelf_result.get("skipped"):
        return False, "browser_skipped"
    if not shelf_result.get("loggedIn"):
        return False, "not_logged_in"
    if shelf_result.get("truncated"):
        return False, "pagination_truncated"
    if shelf_result.get("paginationStalled"):
        return False, "pagination_stalled"
    goods = shelf_result.get("goods") or []
    expected_total = shelf_result.get("expectedTotal")
    if expected_total is not None:
        try:
            expected_int = int(expected_total)
        except (TypeError, ValueError):
            expected_int = 0
        if expected_int > 0 and len(goods) < expected_int:
            return False, f"incomplete_count:{len(goods)}/{expected_int}"
    if shelf_result.get("complete") is False:
        return False, "scrape_marked_incomplete"
    if len(goods) == 0 and not shelf_result.get("emptyConfirmed"):
        return False, "empty_unconfirmed"
    return True, "ok"


def browser_toggle_shelf(workdir: Path, goods_no: str, target_on_shelf: bool) -> dict[str, Any]:
    target_js = "true" if target_on_shelf else "false"
    action_label = "上架" if target_on_shelf else "下架"
    js = f"""
const GOODS_NO = {json.dumps(goods_no)};
const TARGET_ON = {target_js};
await (async () => {{
const task = await openTaskSpace("smart-16688-shelf-" + GOODS_NO);
try {{
  const page = await openTaskPage(task);
  async function findRowState() {{
    await page.goto("https://www.16688.store/merchant/goods/list", {{ waitUntil: "domcontentloaded", timeout: 25000 }});
    for (let i = 0; i < 20; i++) {{
      await page.waitForTimeout(500);
      const st = await page.evaluate(() => ({{
        url: location.href,
        rows: document.querySelectorAll("table tbody tr").length,
      }}));
      if (st.url.includes("/login")) return {{ loggedIn: false, url: st.url }};
      if (st.rows > 0) break;
    }}
    await page.waitForTimeout(800);
    for (let pageNo = 1; pageNo <= 30; pageNo++) {{
      const res = await page.evaluate((gid) => {{
        const rows = Array.from(document.querySelectorAll("table tbody tr"));
        const row = rows.find(tr => (tr.innerText || "").includes(gid));
        if (!row) {{
          const next = document.querySelector(".arco-pagination-item-next:not(.arco-pagination-item-disabled)");
          return {{ found: false, hasNext: Boolean(next) }};
        }}
        const sw = row.querySelector("button[role='switch'], button.arco-switch");
        const tds = Array.from(row.querySelectorAll("td"));
        const stockCell = (tds[5]?.innerText || row.innerText || "").replace(/\\s+/g, " ").trim();
        const sm = stockCell.match(/(\\d+)\\s*张/);
        return {{
          found: true,
          onShelf: sw ? sw.getAttribute("aria-checked") === "true" : null,
          stock: sm ? Number(sm[1]) : 0,
        }};
      }}, GOODS_NO);
      if (res.found) return {{ loggedIn: true, ...res }};
      if (!res.hasNext) break;
      await page.evaluate(() => {{
        document.querySelector(".arco-pagination-item-next:not(.arco-pagination-item-disabled)")?.click();
      }});
      await page.waitForTimeout(1800);
    }}
    return {{ loggedIn: true, found: false }};
  }}

  const before = await findRowState();
  if (!before.loggedIn || !before.found) {{
    console.log("__SMART_RESULT__:" + JSON.stringify({{ ok: false, stage: "locate", before }}));
    return;
  }}
  if (before.onShelf === TARGET_ON) {{
    console.log("__SMART_RESULT__:" + JSON.stringify({{ ok: true, changed: false, before, after: before }}));
    return;
  }}

  const clicked = await page.evaluate((gid) => {{
    const rows = Array.from(document.querySelectorAll("table tbody tr"));
    const row = rows.find(tr => (tr.innerText || "").includes(gid));
    const sw = row?.querySelector("button[role='switch'], button.arco-switch");
    if (!sw) return false;
    sw.click();
    return true;
  }}, GOODS_NO);
  await page.waitForTimeout(1500);

  const modal = await page.evaluate(() => {{
    const ok = Array.from(document.querySelectorAll(".arco-modal button, .arco-popconfirm button"))
      .filter(b => b.offsetParent !== null)
      .find(b => /确定|确认|下架|上架/.test((b.innerText || "").trim()));
    if (ok) {{
      ok.click();
      return {{ confirmed: true, text: ok.innerText.trim() }};
    }}
    return {{ confirmed: false }};
  }});
  await page.waitForTimeout(modal.confirmed ? 1800 : 1200);

  const after = await findRowState();
  const ok = Boolean(after.loggedIn && after.found && after.onShelf === TARGET_ON);
  console.log("__SMART_RESULT__:" + JSON.stringify({{
    ok,
    action: {json.dumps(action_label)},
    changed: before.onShelf !== after.onShelf,
    clicked,
    modal,
    before,
    after,
    checkedAt: new Date().toISOString(),
  }}));
}} finally {{
  await task.finish({{ keep: [] }});
}}
}})();
"""
    return _run_ego_mjs(workdir, f"toggle-{goods_no}-{'on' if target_on_shelf else 'off'}.mjs", js, timeout_sec=120)


def browser_void_unsold_cards(workdir: Path, goods_no: str, void_count: int) -> dict[str, Any]:
    out_file = (workdir / f"voided-{goods_no}-all.json").resolve()
    workdir_posix = workdir.resolve().as_posix()
    out_posix = out_file.as_posix()
    js = f"""
import fs from "node:fs/promises";

const GOODS_NO = {json.dumps(goods_no)};
const TARGET_VOID = {int(void_count)};
const WORKDIR = {json.dumps(workdir_posix)};
const OUT_FILE = {json.dumps(out_posix)};

await (async () => {{
const task = await openTaskSpace("smart-16688-reclaim-" + GOODS_NO);
try {{
  const page = await openTaskPage(task);
  await page.goto("https://www.16688.store/merchant/goods/stock-secret/list?goods_no=" + GOODS_NO, {{
    waitUntil: "domcontentloaded",
    timeout: 25000,
  }});
  for (let i = 0; i < 20; i++) {{
    await page.waitForTimeout(500);
    const st = await page.evaluate(() => ({{
      url: location.href,
      rows: document.querySelectorAll("table tbody tr").length,
    }}));
    if (st.url.includes("/login")) {{
      console.log("__SMART_RESULT__:" + JSON.stringify({{ ok: false, loggedIn: false, url: st.url }}));
      return;
    }}
    if (st.rows > 0) break;
  }}
  await page.waitForTimeout(800);

  const clickedUnsoldTab = await page.evaluate(() => {{
    const tabs = Array.from(document.querySelectorAll("[role='tab'], .arco-tabs-tab"));
    const unsold = tabs.find(el => /^未售出/.test((el.innerText || "").trim()));
    if (unsold && !unsold.classList.contains("arco-tabs-tab-active")) {{
      unsold.click();
      return true;
    }}
    return false;
  }});
  if (clickedUnsoldTab) await page.waitForTimeout(1800);

  async function clickCheckbox(rowIdx, label) {{
    const box = await page.evaluate((idx) => {{
      const el = idx === -1
        ? document.querySelector("table thead th .arco-checkbox, table thead th input[type='checkbox']")
        : document.querySelectorAll("table tbody tr")[idx]?.querySelector("td .arco-checkbox, td input[type='checkbox']");
      if (!el) return null;
      el.scrollIntoView({{ block: "center" }});
      const r = el.getBoundingClientRect();
      return {{ x: r.left + r.width / 2, y: r.top + r.height / 2 }};
    }}, rowIdx);
    if (!box) throw new Error("Checkbox not found for row " + rowIdx);
    await page.mouse.click(box.x, box.y, {{ label }});
    await page.waitForTimeout(180);
  }}

  const allVoided = [];
  const seenCodes = new Set();
  const maxRounds = Math.ceil(TARGET_VOID / 5) + 12;
  let rounds = 0;
  let loopError = null;

  try {{
  while (allVoided.length < TARGET_VOID && rounds < maxRounds) {{
    rounds += 1;
    const reactivatedUnsold = await page.evaluate(() => {{
      const tabs = Array.from(document.querySelectorAll("[role='tab'], .arco-tabs-tab"));
      const unsold = tabs.find(el => /^未售出/.test((el.innerText || "").trim()));
      if (unsold && !unsold.classList.contains("arco-tabs-tab-active")) {{
        unsold.click();
        return true;
      }}
      return false;
    }});
    if (reactivatedUnsold) await page.waitForTimeout(1800);

    const preChecked = await page.evaluate(() =>
      Array.from(document.querySelectorAll("table tbody tr"))
        .map((tr, i) => ({{ i, checked: Boolean(tr.querySelector("td input[type='checkbox']")?.checked) }}))
        .filter(x => x.checked)
        .map(x => x.i)
    );
    for (const idx of preChecked) {{
      await clickCheckbox(idx, "取消已选行 " + idx);
    }}

    const unsoldIndices = await page.evaluate(() => {{
      const trs = Array.from(document.querySelectorAll("table tbody tr"));
      const indices = [];
      trs.forEach((tr, idx) => {{
        const tds = Array.from(tr.querySelectorAll("td"));
        const st = (tds[5]?.innerText || "").trim();
        const hasUnsold = st === "未售出" || tds.some(td => (td.innerText || "").trim() === "未售出");
        const m = (tr.innerText || "").match(/兑换码：([A-Z0-9-]+)/);
        if (hasUnsold && m) indices.push(idx);
      }});
      return indices;
    }});

    if (unsoldIndices.length === 0) {{
      const movedNext = await page.evaluate(() => {{
        const nextBtn = document.querySelector(".arco-pagination-item-next:not(.arco-pagination-item-disabled)");
        if (!nextBtn) return false;
        nextBtn.click();
        return true;
      }});
      if (!movedNext) break;
      await page.waitForTimeout(1800);
      continue;
    }}

    const need = TARGET_VOID - allVoided.length;
    const pick = unsoldIndices.slice(-need);
    for (const idx of pick) {{
      await clickCheckbox(idx, "勾选未售行 " + idx);
    }}
    await page.waitForTimeout(350);

    const state = await page.evaluate(() => {{
      const trs = Array.from(document.querySelectorAll("table tbody tr"));
      const checkedCodes = [];
      let nonUnsoldChecked = 0;
      for (const tr of trs) {{
        const inp = tr.querySelector("td input[type='checkbox']");
        if (!inp?.checked) continue;
        const tds = Array.from(tr.querySelectorAll("td"));
        const st = (tds[5]?.innerText || "").trim();
        const hasUnsold = st === "未售出" || tds.some(td => (td.innerText || "").trim() === "未售出");
        const m = (tr.innerText || "").match(/兑换码：([A-Z0-9-]+)/);
        if (!hasUnsold || !m) {{
          nonUnsoldChecked += 1;
        }} else {{
          checkedCodes.push(m[1]);
        }}
      }}
      const btns = Array.from(document.querySelectorAll("button")).filter(b => b.offsetParent !== null);
      const voidBtn = btns.find(el => /^作废\\(\\d+\\)$/.test((el.innerText || "").trim()));
      let btnBox = null;
      if (voidBtn) {{
        voidBtn.scrollIntoView({{ block: "center" }});
        const r = voidBtn.getBoundingClientRect();
        btnBox = {{ text: voidBtn.innerText.trim(), x: r.left + r.width / 2, y: r.top + r.height / 2 }};
      }}
      return {{ checkedCodes, nonUnsoldChecked, btnBox }};
    }});

    if (
      state.nonUnsoldChecked > 0 ||
      state.checkedCodes.length !== pick.length ||
      state.btnBox?.text !== ("作废(" + pick.length + ")")
    ) {{
      throw new Error(
        "Safety check failed before voiding: nonUnsold=" + state.nonUnsoldChecked +
        " checked=" + state.checkedCodes.length + " expected=" + pick.length +
        " btn=" + (state.btnBox?.text || "none")
      );
    }}

    await fs.writeFile(
      WORKDIR + "/voided-" + GOODS_NO + "-round-" + rounds + ".json",
      JSON.stringify(state.checkedCodes, null, 2),
      "utf8"
    );

    await page.mouse.click(state.btnBox.x, state.btnBox.y, {{ label: "点击作废(" + pick.length + ")" }});
    await page.waitForTimeout(1000);

    const confirmBtn = await page.evaluate(() => {{
      const modals = Array.from(document.querySelectorAll(".arco-modal, .arco-popconfirm"))
        .filter(m => m.offsetParent !== null);
      for (const m of modals) {{
        const ok = Array.from(m.querySelectorAll("button"))
          .find(b => /确定|确认|作废/.test((b.innerText || "").trim()));
        if (ok) {{
          const r = ok.getBoundingClientRect();
          return {{ btnText: ok.innerText.trim(), x: r.left + r.width / 2, y: r.top + r.height / 2 }};
        }}
      }}
      return null;
    }});
    if (!confirmBtn) {{
      throw new Error("Confirm modal not found after clicking void button");
    }}
    await page.mouse.click(confirmBtn.x, confirmBtn.y, {{ label: "确认作废" }});
    await page.waitForTimeout(2500);

    for (const c of state.checkedCodes) {{
      if (!seenCodes.has(c)) {{
        seenCodes.add(c);
        allVoided.push(c);
      }}
    }}
    await fs.writeFile(OUT_FILE, JSON.stringify(allVoided, null, 2), "utf8");
  }}
  }} catch (err) {{
    loopError = String(err && err.message ? err.message : err);
  }}

  await fs.writeFile(OUT_FILE, JSON.stringify(allVoided, null, 2), "utf8");

  await page.goto("https://www.16688.store/merchant/goods/list", {{ waitUntil: "domcontentloaded", timeout: 25000 }});
  await page.waitForTimeout(3000);
  let shelfVerify = {{ found: false }};
  for (let pageNo = 1; pageNo <= 30; pageNo++) {{
    const res = await page.evaluate((gid) => {{
      const row = Array.from(document.querySelectorAll("table tbody tr")).find(tr => (tr.innerText || "").includes(gid));
      if (!row) {{
        const next = document.querySelector(".arco-pagination-item-next:not(.arco-pagination-item-disabled)");
        return {{ found: false, hasNext: Boolean(next) }};
      }}
      const tds = Array.from(row.querySelectorAll("td"));
      const sw = row.querySelector("button[role='switch'], button.arco-switch");
      const stockCell = (tds[5]?.innerText || row.innerText || "").replace(/\\s+/g, " ").trim();
      const sm = stockCell.match(/(\\d+)\\s*张/);
      return {{
        found: true,
        stock: sm ? Number(sm[1]) : 0,
        onShelf: sw ? sw.getAttribute("aria-checked") === "true" : null,
      }};
    }}, GOODS_NO);
    if (res.found) {{
      shelfVerify = res;
      break;
    }}
    if (!res.hasNext) break;
    await page.evaluate(() => {{
      document.querySelector(".arco-pagination-item-next:not(.arco-pagination-item-disabled)")?.click();
    }});
    await page.waitForTimeout(1800);
  }}

  console.log("__SMART_RESULT__:" + JSON.stringify({{
    ok: !loopError && allVoided.length === TARGET_VOID,
    loggedIn: true,
    goods_no: GOODS_NO,
    targetVoid: TARGET_VOID,
    voidedCount: allVoided.length,
    rounds,
    error: loopError,
    shelfVerify,
    codesFile: OUT_FILE,
    checkedAt: new Date().toISOString(),
  }}));
}} finally {{
  await task.finish({{ keep: [] }});
}}
}})();
"""
    return _run_ego_mjs(workdir, f"reclaim-{goods_no}.mjs", js, timeout_sec=240)


def browser_import_cards(workdir: Path, goods_no: str, title_hint: str, payload_file: Path) -> dict[str, Any]:
    payload_posix = payload_file.resolve().as_posix()
    short_hint = (title_hint or "").strip()[:12]
    js = f"""
import fs from "node:fs/promises";

const GOODS_NO = {json.dumps(goods_no)};
const TITLE_HINT = {json.dumps(short_hint)};
const PAYLOAD_FILE = {json.dumps(payload_posix)};

const batch = JSON.parse(await fs.readFile(PAYLOAD_FILE, "utf8"));
await (async () => {{
const task = await openTaskSpace("smart-16688-restock-" + GOODS_NO);
try {{
  const page = await openTaskPage(task);
  await page.goto("https://www.16688.store/merchant/goods/stock-secret/add?goods_no=" + GOODS_NO, {{
    waitUntil: "domcontentloaded",
    timeout: 25000,
  }});
  await page.waitForTimeout(2500);

  const preCheck = await page.evaluate(({{ gid, hint }}) => {{
    if (location.href.includes("/login")) return {{ loggedIn: false, url: location.href }};
    const txt = document.body.innerText || "";
    const multi = Array.from(document.querySelectorAll("button, div, span, [role=tab]"))
      .find(el => (el.innerText || "").trim() === "多行卡密");
    if (multi) multi.click();
    const hasGoods = location.href.includes(gid) && (txt.includes(gid) || (hint && txt.includes(hint)));
    return {{ loggedIn: true, url: location.href, hasGoods, clickedMulti: Boolean(multi) }};
  }}, {{ gid: GOODS_NO, hint: TITLE_HINT }});

  if (!preCheck.loggedIn) {{
    console.log("__SMART_RESULT__:" + JSON.stringify({{ ok: false, submitted: false, loggedIn: false, preCheck }}));
    return;
  }}
  await page.waitForTimeout(800);

  const placeholder = await page.evaluate(() => document.querySelector("textarea")?.getAttribute("placeholder") || "");
  if (!preCheck.hasGoods || !placeholder.includes("多行内容为一张卡密")) {{
    console.log("__SMART_RESULT__:" + JSON.stringify({{
      ok: false,
      submitted: false,
      loggedIn: true,
      error: "precheck_failed",
      preCheck,
      isMultiPlaceholder: placeholder.includes("多行内容为一张卡密"),
    }}));
    return;
  }}

  await page.fill("textarea", batch.export_lines_16688_multiline);
  await page.waitForTimeout(900);

  const countCheck = await page.evaluate(() => {{
    const txt = document.body.innerText || "";
    const m = txt.match(/可导入\\s*(\\d+)\\s*张/);
    const btn = Array.from(document.querySelectorAll("button")).find(b => (b.innerText || "").trim() === "添加卡密");
    return {{ parsedCount: m ? Number(m[1]) : null, hasSubmitBtn: Boolean(btn), disabled: Boolean(btn?.disabled) }};
  }});

  if (countCheck.parsedCount !== batch.count || !countCheck.hasSubmitBtn || countCheck.disabled) {{
    console.log("__SMART_RESULT__:" + JSON.stringify({{
      ok: false,
      submitted: false,
      loggedIn: true,
      error: "parsed_count_mismatch",
      expectedCount: batch.count,
      countCheck,
    }}));
    return;
  }}

  await page.evaluate(() => {{
    const btn = Array.from(document.querySelectorAll("button")).find(b => (b.innerText || "").trim() === "添加卡密");
    if (!btn) throw new Error("Submit button not found");
    btn.click();
  }});
  await page.waitForTimeout(3500);

  const afterSubmit = await page.evaluate(() => {{
    const notices = Array.from(document.querySelectorAll(".arco-message, .arco-notification, .arco-modal"))
      .map(el => (el.innerText || "").trim())
      .filter(Boolean);
    return {{ url: location.href, notices }};
  }});

  await page.goto("https://www.16688.store/merchant/goods/stock-secret/list?goods_no=" + GOODS_NO, {{
    waitUntil: "domcontentloaded",
    timeout: 25000,
  }});
  await page.waitForTimeout(2500);
  await page.evaluate(() => {{
    const tabs = Array.from(document.querySelectorAll("[role='tab'], .arco-tabs-tab"));
    const unsold = tabs.find(el => /^未售出/.test((el.innerText || "").trim()));
    if (unsold && !unsold.classList.contains("arco-tabs-tab-active")) unsold.click();
  }});
  await page.waitForTimeout(1500);

  const foundSet = new Set();
  const maxPages = Math.min(8, Math.ceil(batch.count / 10) + 2);
  for (let p = 1; p <= maxPages; p++) {{
    const pageMatches = await page.evaluate((expectedCodes) => {{
      const cells = Array.from(document.querySelectorAll("table tbody tr")).map(
        tr => (tr.querySelector("td:nth-child(2)")?.innerText || tr.querySelector("td:nth-child(2)")?.textContent || "")
      );
      return expectedCodes.filter(code => cells.some(text => text.includes("提货链接：") && text.includes("兑换码：" + code)));
    }}, batch.codes);
    for (const c of pageMatches) foundSet.add(c);
    if (foundSet.size >= batch.codes.length) break;
    const hasNext = await page.evaluate(() => {{
      const nextBtn = document.querySelector(".arco-pagination-item-next:not(.arco-pagination-item-disabled)");
      if (!nextBtn) return false;
      nextBtn.click();
      return true;
    }});
    if (!hasNext) break;
    await page.waitForTimeout(1800);
  }}

  await page.goto("https://www.16688.store/merchant/goods/list", {{ waitUntil: "domcontentloaded", timeout: 25000 }});
  await page.waitForTimeout(2500);
  let shelfVerify = {{ found: false }};
  for (let pageNo = 1; pageNo <= 30; pageNo++) {{
    const res = await page.evaluate((gid) => {{
      const row = Array.from(document.querySelectorAll("table tbody tr")).find(tr => (tr.innerText || "").includes(gid));
      if (!row) {{
        const next = document.querySelector(".arco-pagination-item-next:not(.arco-pagination-item-disabled)");
        return {{ found: false, hasNext: Boolean(next) }};
      }}
      const tds = Array.from(row.querySelectorAll("td"));
      const sw = row.querySelector("button[role='switch'], button.arco-switch");
      const stockCell = (tds[5]?.innerText || row.innerText || "").replace(/\\s+/g, " ").trim();
      const sm = stockCell.match(/(\\d+)\\s*张/);
      return {{
        found: true,
        stock: sm ? Number(sm[1]) : 0,
        onShelf: sw ? sw.getAttribute("aria-checked") === "true" : null,
      }};
    }}, GOODS_NO);
    if (res.found) {{
      shelfVerify = res;
      break;
    }}
    if (!res.hasNext) break;
    await page.evaluate(() => {{
      document.querySelector(".arco-pagination-item-next:not(.arco-pagination-item-disabled)")?.click();
    }});
    await page.waitForTimeout(1800);
  }}

  const missingCount = batch.codes.length - foundSet.size;
  console.log("__SMART_RESULT__:" + JSON.stringify({{
    ok: missingCount === 0,
    submitted: true,
    loggedIn: true,
    goods_no: GOODS_NO,
    expectedCount: batch.codes.length,
    matchedCount: foundSet.size,
    missingCount,
    afterSubmit,
    shelfVerify,
    checkedAt: new Date().toISOString(),
  }}));
}} finally {{
  await task.finish({{ keep: [] }});
}}
}})();
"""
    return _run_ego_mjs(workdir, f"restock-{goods_no}.mjs", js, timeout_sec=240)


def _execution_priority(item: dict[str, Any]) -> int:
    """Execute urgent risk-reduction steps before expansion: off_shelf -> reclaim -> restock/relist."""
    action_types = {str(act.get("type") or "") for act in (item.get("actions") or [])}
    if "off_shelf" in action_types:
        return 0
    if "reclaim" in action_types:
        return 1
    return 2


def execute_smart_plan(
    *,
    plan: dict[str, Any],
    host: str,
    remote_dir: str,
    workdir: Path,
) -> dict[str, Any]:
    """Execute planned actions safely with verification and rollback guards."""
    executions: list[dict[str, Any]] = []
    keep_recovery_dir = False

    ordered_items = sorted(
        (item for item in plan["items"] if item.get("actions")),
        key=_execution_priority,
    )
    for item in ordered_items:
        actions = item.get("actions") or []
        gid = item["goods_no"]
        sku_key = item["sku_key"]
        item_exec: dict[str, Any] = {
            "sku_key": sku_key,
            "goods_no": gid,
            "steps": [],
            "ok": True,
        }
        current_stock = int(item.get("shelf_stock") or 0)
        gid_hard_cap = item.get("gid_hard_cap")

        for act in actions:
            act_type = act["type"]
            if act_type == "off_shelf":
                res = browser_toggle_shelf(workdir, gid, target_on_shelf=False)
                item_exec["steps"].append({"type": "off_shelf", "ok": bool(res.get("ok")), "detail": res})
                if not res.get("ok"):
                    item_exec["ok"] = False
                    break

            elif act_type == "reclaim":
                void_count = int(act["void_count"])
                browser_res = browser_void_unsold_cards(workdir, gid, void_count)
                codes_file = Path(browser_res["codesFile"]) if browser_res.get("codesFile") else None
                voided_codes: list[str] = []
                if codes_file and codes_file.is_file():
                    voided_codes = json.loads(codes_file.read_text(encoding="utf-8"))

                reclaim_summary: Optional[dict[str, Any]] = None
                sync_ok = False
                if voided_codes:
                    try:
                        total_revoked = 0
                        total_already = 0
                        total_skipped = 0
                        for idx in range(0, len(voided_codes), 500):
                            chunk = voided_codes[idx : idx + 500]
                            api_res = remote_admin_post(
                                host,
                                remote_dir,
                                "/api/v1/admin/channel16688/reclaim-codes",
                                {
                                    "goods_no": gid,
                                    "reason": f"智能收卡压降(target={act['target_stock']})",
                                    "codes": chunk,
                                },
                            )
                            total_revoked += int(api_res.get("revoked_count") or 0)
                            total_already += int(api_res.get("already_revoked_count") or 0)
                            total_skipped += int(api_res.get("skipped_count") or 0)
                        reclaim_summary = {
                            "requested_count": len(voided_codes),
                            "revoked_count": total_revoked,
                            "already_revoked_count": total_already,
                            "skipped_count": total_skipped,
                        }
                        sync_ok = (total_revoked + total_already) == len(voided_codes)
                    except Exception as exc:
                        reclaim_summary = {"error": str(exc)}
                        sync_ok = False
                        keep_recovery_dir = True

                step_ok = bool(browser_res.get("ok")) and sync_ok
                if not step_ok and voided_codes:
                    keep_recovery_dir = True
                if browser_res.get("shelfVerify", {}).get("found"):
                    current_stock = int(browser_res["shelfVerify"]["stock"])
                item_exec["steps"].append(
                    {
                        "type": "reclaim",
                        "ok": step_ok,
                        "voided_on_16688": len(voided_codes),
                        "shelf_verify": browser_res.get("shelfVerify"),
                        "plan2_reclaim": reclaim_summary,
                        "recovery_file": str(codes_file) if (keep_recovery_dir and codes_file) else None,
                    }
                )
                if not step_ok:
                    item_exec["ok"] = False
                    break

            elif act_type == "restock":
                restock_count = int(act["count"])
                batch_resp = remote_admin_post(
                    host,
                    remote_dir,
                    "/api/v1/admin/codes/batch",
                    {
                        "sku_key": sku_key,
                        "channel": "16688",
                        "count": restock_count,
                        "goods_no": gid,
                        "batch_label": "smart-ops-restock",
                        "skip_channel_push": True,
                    },
                )
                batch_id = str(batch_resp["batch_id"])
                payload_file = workdir / f"restock-{gid}-{batch_id}.json"
                payload_file.write_text(
                    json.dumps(
                        {
                            "batch_id": batch_id,
                            "goods_no": gid,
                            "count": int(batch_resp["count"]),
                            "codes": batch_resp["codes"],
                            "export_lines_16688_multiline": batch_resp["export_lines_16688_multiline"],
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                import_res = browser_import_cards(workdir, gid, item.get("shelf_title") or item["title"], payload_file)

                if not import_res.get("submitted"):
                    rollback_res = remote_admin_post(
                        host,
                        remote_dir,
                        "/api/v1/admin/channel16688/reclaim-codes",
                        {
                            "goods_no": gid,
                            "reason": f"浏览器补卡前置校验失败回滚(batch={batch_id})",
                            "codes": batch_resp["codes"],
                        },
                    )
                    item_exec["steps"].append(
                        {
                            "type": "restock",
                            "ok": False,
                            "batch_id": batch_id,
                            "submitted": False,
                            "error": import_res.get("error") or "pre_submit_failed",
                            "rollback_revoked": rollback_res.get("revoked_count"),
                        }
                    )
                    item_exec["ok"] = False
                    break

                if not import_res.get("ok"):
                    keep_recovery_dir = True
                    item_exec["steps"].append(
                        {
                            "type": "restock",
                            "ok": False,
                            "batch_id": batch_id,
                            "submitted": True,
                            "matched_count": import_res.get("matchedCount"),
                            "expected_count": import_res.get("expectedCount"),
                            "warning": "已提交但未100%核验，批次保持未确认状态防止误兑换，请人工核对",
                            "recovery_file": str(payload_file),
                        }
                    )
                    item_exec["ok"] = False
                    break

                confirm_res = remote_admin_post(
                    host,
                    remote_dir,
                    f"/api/v1/admin/channel16688/batches/{batch_id}/confirm-import",
                    {},
                )
                if import_res.get("shelfVerify", {}).get("found"):
                    current_stock = int(import_res["shelfVerify"]["stock"])
                item_exec["steps"].append(
                    {
                        "type": "restock",
                        "ok": True,
                        "batch_id": batch_id,
                        "count": restock_count,
                        "matched_count": import_res.get("matchedCount"),
                        "shelf_verify": import_res.get("shelfVerify"),
                        "confirm_import": confirm_res,
                    }
                )

            elif act_type == "relist":
                if current_stock <= 0 or (gid_hard_cap is not None and current_stock > gid_hard_cap):
                    item_exec["steps"].append(
                        {
                            "type": "relist",
                            "ok": False,
                            "skipped": True,
                            "reason": f"post_action_stock_unsafe({current_stock} vs cap {gid_hard_cap})",
                        }
                    )
                    item_exec["ok"] = False
                    break
                res = browser_toggle_shelf(workdir, gid, target_on_shelf=True)
                item_exec["steps"].append({"type": "relist", "ok": bool(res.get("ok")), "detail": res})
                if not res.get("ok"):
                    item_exec["ok"] = False
                    break

        executions.append(item_exec)

    return {
        "executions": executions,
        "all_ok": all(entry["ok"] for entry in executions),
        "keep_recovery_dir": keep_recovery_dir,
    }


def build_human_summary(
    *,
    mode: str,
    cloud: dict[str, Any],
    shelf_result: dict[str, Any],
    plan: dict[str, Any],
    apply_result: Optional[dict[str, Any]],
) -> str:
    lines: list[str] = []
    bal = cloud.get("balance_usd")
    bal_str = f"${bal:.2f}" if bal is not None else "N/A"
    exclusive_provider = normalize_exclusive_provider(
        cloud.get("exclusive_admin_fulfillment_provider") or plan.get("exclusive_admin_fulfillment_provider")
    )
    lines.append(
        f"[smart_16688_ops] mode={mode} | service={cloud.get('service_active')} | "
        f"exec_mode={(cloud.get('health') or {}).get('execution_mode')} | "
        f"exclusive={exclusive_provider} | "
        f"balance={bal_str} | "
        f"16688_logged_in={shelf_result.get('loggedIn')}"
        + (
            f" | scrape={validate_shelf_scrape(shelf_result)[1]}"
            if shelf_result.get("loggedIn") and not shelf_result.get("skipped") and not validate_shelf_scrape(shelf_result)[0]
            else ""
        )
    )
    totals = cloud.get("status_totals") or {}
    recent = cloud.get("recent_1h") or {}
    today = cloud.get("today_sales") or {}
    anomalies = cloud.get("anomalies") or {}
    lines.append(
        f"ledger: unused={totals.get('unused', 0)} purchasing={totals.get('purchasing', 0)} "
        f"waiting={totals.get('waiting_fulfillment', 0)} manual={totals.get('needs_manual_review', 0)} "
        f"completed={totals.get('completed', 0)} revoked={totals.get('revoked', 0)} | "
        f"1h_cost=${recent.get('cost_usd_1h', 0)} today_cost=${today.get('cost_usd_today', 0)} "
        f"agiso_24h_err={anomalies.get('agiso_24h_errors', 0)}"
    )
    coverage = plan.get("coverage") or {}
    if coverage:
        lines.append(
            f"coverage: complete={coverage.get('complete')} managed={coverage.get('managed_goods_count', 0)} "
            f"unmanaged_on={len(coverage.get('unmanaged_self_on_shelf') or [])} "
            f"pending_on={len(coverage.get('pending_import_on_shelf') or [])} "
            f"unmapped={len(coverage.get('unmapped_on_shelf') or [])} "
            f"ambiguous={len(coverage.get('ambiguous_on_shelf') or [])} "
            f"docked={coverage.get('docked_on_shelf', 0)}"
        )
    if plan.get("warnings"):
        lines.append("warnings: " + " ; ".join(plan["warnings"]))
    lines.append(
        f"{'SKU':<26} {'GID':<10} {'EN':<3} {'UP_QTY':<7} {'UP_$':<12} {'EXT':<4} {'16688':<11} "
        f"{'CAP(H/C)':<10} {'PLAN':<28} {'REASON'}"
    )
    for item in plan["items"]:
        up_qty = "unlim" if item["upstream_status"] == "ok" and item["upstream_available"] is None else (
            "DELIST" if item["upstream_status"] == "upstream_delisted" else str(item["upstream_available"])
        )
        raw_max_cost = parse_max_cost_usd(item.get("max_cost_usd"))
        max_cost_str = f"{raw_max_cost:.2f}" if raw_max_cost > 0 else "unlim"
        up_price = (
            f"{item['upstream_price_usd']:.2f}/{max_cost_str}"
            if item["upstream_price_usd"] is not None
            else f"-/{max_cost_str}"
        )
        shelf_str = (
            f"{'ON' if item['shelf_on'] else 'OFF'}:{'人工' if item.get('manual_delivery') else item['shelf_stock']}"
            if item["shelf_found"]
            else "MISSING"
        )
        cap_str = (
            "unlim"
            if item["shelf_found"]
            and not item["policy_blocked"]
            and not item.get("manual_delivery")
            and item["upstream_status"] == "ok"
            and item["upstream_available"] is None
            and item["gid_hard_cap"] is None
            else (f"{item['gid_hard_cap']}/{item['gid_comfort_cap']}" if item["gid_hard_cap"] is not None else "-")
        )
        en_str = "Y" if item["enabled"] else ("BLK" if item["policy_blocked"] else "N")
        lines.append(
            f"{item['sku_key']:<26} {item['goods_no']:<10} {en_str:<3} {up_qty:<7} {up_price:<12} "
            f"{item.get('product_committed_outside_shelf', item['external_unused'] + item['c16688_sold_unredeemed']):<4} {shelf_str:<11} "
            f"{cap_str:<10} {item['decision']:<28} {item['reason']}"
        )

    unmapped_goods = [
        g for g in (shelf_result.get("goods") or [])
        if g["goods_no"] not in {item["goods_no"] for item in plan["items"]}
    ]
    if unmapped_goods:
        lines.append("unmapped_16688_goods:")
        for g in unmapped_goods:
            kind = "docked" if g.get("is_docked") else "card"
            lines.append(
                f"  - {g['goods_no']} | {'ON' if g['on_shelf'] else 'OFF'} | "
                f"{kind}:{g['stock']} | price=¥{g.get('price_cny')} | {g.get('title')}"
            )

    if apply_result is not None:
        lines.append(f"apply_result: all_ok={apply_result['all_ok']} executed={len(apply_result['executions'])}")
        for ex in apply_result["executions"]:
            step_str = ", ".join(f"{s['type']}:{'OK' if s['ok'] else 'FAIL'}" for s in ex["steps"])
            lines.append(f"  - {ex['sku_key']} ({ex['goods_no']}): {step_str}")
    return "\n".join(lines)


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Plan 2 + Canboso + 16688 smart shelf, restock, and reclaim controller",
    )
    parser.add_argument("--mode", choices=("audit", "apply"), default="audit")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--remote-dir", default=DEFAULT_REMOTE_DIR)
    parser.add_argument("--sku-keys", default="", help="Comma-separated sku_key filter")
    parser.add_argument("--goods-nos", default="", help="Comma-separated 16688 goods_no filter")
    parser.add_argument("--allow-relist", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--allow-restock", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--allow-reclaim", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--skip-browser", action="store_true", help="Skip 16688 browser inspection (audit only)")
    parser.add_argument("--json-out", default="", help="Optional path to save redacted JSON report")
    parser.add_argument("--keep-artifacts", action="store_true", help="Keep temporary workdir even after clean run")
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    if args.mode == "apply" and args.skip_browser:
        print("ERROR: --skip-browser cannot be used with --mode apply", file=sys.stderr)
        return 2

    sku_filter = {s.strip() for s in args.sku_keys.split(",") if s.strip()} or None
    goods_filter = {g.strip() for g in args.goods_nos.split(",") if g.strip()} or None

    run_stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    workdir = DEFAULT_EGO_BASE_DIR / f"smart-16688-{run_stamp}-{os.getpid()}"
    keep_dir = bool(args.keep_artifacts)

    try:
        cloud = fetch_cloud_snapshot(args.host, args.remote_dir)
        if args.skip_browser:
            shelf_result: dict[str, Any] = {"loggedIn": False, "skipped": True, "goods": []}
        else:
            shelf_result = fetch_16688_shelf(workdir)

        shelf_by_gid = {g["goods_no"]: g for g in (shelf_result.get("goods") or [])}
        plan = plan_smart_16688_actions(
            sku_settings=cloud["sku_settings"],
            c16688_rules=cloud["c16688_rules"],
            upstream_by_product_id=cloud["upstream_by_product_id"],
            ledger_by_sku=cloud["ledger_by_sku"],
            shelf_by_gid=shelf_by_gid,
            balance_usd=cloud.get("balance_usd"),
            exclusive_admin_fulfillment_provider=cloud.get("exclusive_admin_fulfillment_provider", "canboso"),
            allow_relist=args.allow_relist,
            allow_restock=args.allow_restock,
            allow_reclaim=args.allow_reclaim,
            sku_filter=sku_filter,
            goods_filter=goods_filter,
        )

        apply_result: Optional[dict[str, Any]] = None
        scrape_ok, scrape_reason = validate_shelf_scrape(shelf_result)
        if not args.skip_browser and shelf_result.get("loggedIn") and not scrape_ok:
            plan["warnings"].append(
                f"INCOMPLETE_16688_SCRAPE: 16688 货架抓取不完整 ({scrape_reason})，已拒绝写入"
            )
        if args.mode == "apply":
            if not shelf_result.get("loggedIn"):
                print("ERROR: 16688 browser session is not logged in; aborting apply.", file=sys.stderr)
                return 3
            if not scrape_ok:
                print(f"ERROR: 16688 shelf scrape incomplete ({scrape_reason}); aborting apply.", file=sys.stderr)
                return 4
            try:
                apply_result = execute_smart_plan(
                    plan=plan,
                    host=args.host,
                    remote_dir=args.remote_dir,
                    workdir=workdir,
                )
            except Exception:
                keep_dir = True
                raise
            if apply_result.get("keep_recovery_dir"):
                keep_dir = True

        summary_text = build_human_summary(
            mode=args.mode,
            cloud=cloud,
            shelf_result=shelf_result,
            plan=plan,
            apply_result=apply_result,
        )
        print(summary_text)

        if args.json_out:
            out_path = Path(args.json_out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            report = {
                "mode": args.mode,
                "checked_at_utc": cloud.get("checked_at_utc"),
                "service_active": cloud.get("service_active"),
                "health": cloud.get("health"),
                "exclusive_admin_fulfillment_provider": plan["exclusive_admin_fulfillment_provider"],
                "balance_usd": cloud.get("balance_usd"),
                "status_totals": cloud.get("status_totals"),
                "recent_1h": cloud.get("recent_1h"),
                "today_sales": cloud.get("today_sales"),
                "anomalies": cloud.get("anomalies"),
                "shelf_logged_in": shelf_result.get("loggedIn"),
                "shelf_scrape_complete": scrape_ok,
                "shelf_scrape_reason": scrape_reason,
                "shelf_goods": shelf_result.get("goods"),
                "plan": plan,
                "apply_result": apply_result,
            }
            out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

        if apply_result is not None and not apply_result.get("all_ok"):
            return 1
        return 0
    finally:
        if not keep_dir and workdir.exists():
            shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
