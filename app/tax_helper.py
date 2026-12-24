from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import accounting, card_reconciliation, importer
from .models import Adjustment, CardMatch, CardPurchase, OrderItem, Store, StoreSetting, TaxEntry, now_iso

ENTITY_PERSONAL = "personal"
ENTITY_SOLE_PROPRIETOR = "sole_proprietor"
VALID_TAX_ENTITIES = frozenset({ENTITY_PERSONAL, ENTITY_SOLE_PROPRIETOR})
VALID_ENTITY_FILTERS = frozenset({ENTITY_SOLE_PROPRIETOR, ENTITY_PERSONAL, "all"})

ENTITY_LABELS = {
    ENTITY_PERSONAL: "归属个人",
    ENTITY_SOLE_PROPRIETOR: "已绑个体户",
    "all": "全部渠道合计",
}

DEFAULT_CHANNELS = ("qianniu", "16688", "ldxp")
OVERSEAS_SOURCES = frozenset({"tg_fatbunny", "tg_chugax", "tg_canboso", "thatim"})

ENTRY_KIND_INVOICED_REVENUE = "invoiced_revenue"
ENTRY_KIND_DOMESTIC_EXPENSE = "domestic_expense"
VALID_ENTRY_KINDS = frozenset({ENTRY_KIND_INVOICED_REVENUE, ENTRY_KIND_DOMESTIC_EXPENSE})

ENTRY_KIND_LABELS = {
    ENTRY_KIND_INVOICED_REVENUE: "已开票收入",
    ENTRY_KIND_DOMESTIC_EXPENSE: "国内有票费用",
}

DEFAULT_EXPENSE_CATEGORIES = (
    "平台服务费",
    "服务器与云资源",
    "软件与域名",
    "办公与快递",
    "其他有票费用",
)

VAT_YELLOW_THRESHOLD_FEN = 25_000_000
VAT_RED_THRESHOLD_FEN = 28_000_000
VAT_EXEMPT_LIMIT_FEN = 30_000_000
VAT_SMALL_SCALE_RATE = Decimal("0.01")

_QUARTER_PATTERN = re.compile(r"^(\d{4})-?[Qq]([1-4])$")
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")


def format_fen_yuan(fen: int) -> str:
    value = (Decimal(fen) / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{value:.2f}"


def _parse_decimal(raw: Any) -> Decimal | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        parsed = Decimal(text)
    except InvalidOperation:
        return None
    return parsed if parsed.is_finite() else None


def _format_rate(rate: Decimal, decimals: int = 4) -> str:
    if rate < Decimal("0.01"):
        decimals = 6
    quant = Decimal("1").scaleb(-decimals)
    text = format(rate.quantize(quant, rounding=ROUND_HALF_UP), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _safe_csv_text(value: Any) -> str:
    text = str(value if value is not None else "")
    if not text:
        return text
    stripped = text.lstrip(" \t\r\n")
    if text[0] in _FORMULA_PREFIXES or (stripped and stripped[0] in ("=", "+", "-", "@")):
        return "'" + text
    return text


def _active_tax_matches(
    db: Session,
    store_id: int,
    cost_adjustments: list[Adjustment],
) -> list[tuple[CardMatch, CardPurchase]]:
    latest_invalidate_ts: dict[str, str] = {}
    latest_cost_set_id: dict[str, int] = {}
    for adj in cost_adjustments:
        if adj.kind == "cost_invalidate":
            latest_invalidate_ts[adj.item_external_id] = adj.created_at or ""
        elif adj.kind == "cost_set":
            latest_cost_set_id[adj.item_external_id] = adj.id

    raw_matches = list(
        db.scalars(
            select(CardMatch)
            .where(CardMatch.store_id == store_id, CardMatch.status == "confirmed")
            .order_by(CardMatch.id)
        )
    )
    if not raw_matches:
        return []
    purchase_ids = {match.purchase_id for match in raw_matches}
    purchases_by_id = {
        purchase.id: purchase
        for purchase in db.scalars(
            select(CardPurchase).where(
                CardPurchase.store_id == store_id,
                CardPurchase.id.in_(purchase_ids),
            )
        )
    }
    active_pairs: list[tuple[CardMatch, CardPurchase]] = []
    for match in raw_matches:
        purchase = purchases_by_id.get(match.purchase_id)
        if purchase is None or card_reconciliation._is_inactive_purchase(purchase):
            continue
        inv_ts = latest_invalidate_ts.get(match.item_external_id)
        if inv_ts and (match.created_at or "") <= inv_ts:
            continue
        latest_set_id = latest_cost_set_id.get(match.item_external_id)
        if latest_set_id is not None:
            meta = match.metadata_json if isinstance(match.metadata_json, dict) else {}
            raw_adj_id = meta.get("adjustment_id")
            if raw_adj_id is not None:
                try:
                    if int(raw_adj_id) != latest_set_id:
                        continue
                except (TypeError, ValueError):
                    continue
        active_pairs.append((match, purchase))
    return active_pairs


def current_quarter_code(today: date | None = None) -> str:
    day = today or date.today()
    quarter_num = (day.month - 1) // 3 + 1
    return f"{day.year}Q{quarter_num}"


def parse_quarter(quarter: str | None, today: date | None = None) -> dict[str, Any]:
    raw = str(quarter or "").strip()
    if not raw:
        raw = current_quarter_code(today)
    matched = _QUARTER_PATTERN.fullmatch(raw)
    if not matched:
        raise ValueError("季度格式不正确，请使用如 2026Q4 或 2027Q1 的格式")
    year = int(matched.group(1))
    quarter_num = int(matched.group(2))
    if year < 2020 or year > 2100:
        raise ValueError("季度年份超出支持范围（2020-2100）")
    start_month = (quarter_num - 1) * 3 + 1
    end_month = start_month + 2
    end_day = monthrange(year, end_month)[1]
    start_iso = date(year, start_month, 1).isoformat()
    end_iso = date(year, end_month, end_day).isoformat()

    if quarter_num == 4:
        filing_year, filing_month = year + 1, 1
    else:
        filing_year, filing_month = year, end_month + 1
    filing_window = f"{filing_year}年{filing_month}月1日～{filing_month}月15日（遇节假日顺延）"
    return {
        "quarter": f"{year}Q{quarter_num}",
        "year": year,
        "quarter_num": quarter_num,
        "start": start_iso,
        "end": end_iso,
        "label": f"{year}年第{quarter_num}季度",
        "filing_window": filing_window,
    }


def _quarter_from_iso(iso_text: str | None) -> str | None:
    text = str(iso_text or "").strip()
    if len(text) < 7:
        return None
    try:
        year = int(text[0:4])
        month = int(text[5:7])
    except ValueError:
        return None
    if not (2020 <= year <= 2100 and 1 <= month <= 12):
        return None
    return f"{year}Q{(month - 1) // 3 + 1}"


def normalize_tax_entity(value: str | None, *, allow_all: bool = False) -> str:
    raw = str(value or "").strip().lower()
    aliases = {
        "personal": ENTITY_PERSONAL,
        "个人": ENTITY_PERSONAL,
        "归属个人": ENTITY_PERSONAL,
        "sole_proprietor": ENTITY_SOLE_PROPRIETOR,
        "individual_business": ENTITY_SOLE_PROPRIETOR,
        "geti": ENTITY_SOLE_PROPRIETOR,
        "个体户": ENTITY_SOLE_PROPRIETOR,
        "已绑个体户": ENTITY_SOLE_PROPRIETOR,
        "all": "all",
        "全部": "all",
    }
    normalized = aliases.get(raw, "")
    if allow_all and normalized in VALID_ENTITY_FILTERS:
        return normalized
    if normalized in VALID_TAX_ENTITIES:
        return normalized
    allowed = "已绑个体户 / 归属个人 / 全部" if allow_all else "归属个人 / 已绑个体户"
    raise ValueError(f"主体类型无效，可选：{allowed}")


def _normalize_channel_key(channel: str | None) -> str:
    raw = str(channel or "").strip().lower()
    if not raw or raw == "all":
        return "all"
    normalized = accounting.normalize_channel_filter(raw)
    if normalized:
        return normalized
    return raw


def _load_channel_entity_map(raw_text: str | None) -> dict[str, str]:
    if not raw_text:
        return {}
    try:
        parsed = json.loads(raw_text)
    except ValueError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    result: dict[str, str] = {}
    for key, val in parsed.items():
        channel_key = _normalize_channel_key(str(key))
        if channel_key == "all":
            continue
        try:
            result[channel_key] = normalize_tax_entity(str(val))
        except ValueError:
            continue
    return result


def get_store_tax_entities(db: Session, store_id: int) -> dict[str, Any]:
    store = db.get(Store, store_id)
    setting = db.scalar(select(StoreSetting).where(StoreSetting.store_id == store_id))
    default_entity = ENTITY_PERSONAL
    if setting and setting.default_tax_entity in VALID_TAX_ENTITIES:
        default_entity = setting.default_tax_entity
    overrides = _load_channel_entity_map(setting.channel_tax_entities if setting else "")
    entity_name = (setting.tax_entity_name if setting else "") or ""

    db_channels = [
        _normalize_channel_key(ch)
        for ch in db.scalars(
            select(OrderItem.channel).where(OrderItem.store_id == store_id).distinct()
        )
        if ch
    ]
    ordered_channels: list[str] = []
    for ch in (*DEFAULT_CHANNELS, *db_channels, *sorted(overrides.keys())):
        if ch and ch != "all" and ch not in ordered_channels:
            ordered_channels.append(ch)

    channels = []
    for ch in ordered_channels:
        effective = overrides.get(ch, default_entity)
        channels.append(
            {
                "channel": ch,
                "label": accounting.CHANNEL_LABELS.get(ch, ch),
                "tax_entity": effective,
                "tax_entity_label": ENTITY_LABELS[effective],
                "is_override": ch in overrides,
            }
        )
    return {
        "store_id": store_id,
        "store_name": store.name if store else f"店铺 #{store_id}",
        "default_tax_entity": default_entity,
        "default_tax_entity_label": ENTITY_LABELS[default_entity],
        "tax_entity_name": entity_name,
        "channels": channels,
        "channel_map": {item["channel"]: item["tax_entity"] for item in channels},
        "updated_at": setting.updated_at if setting else "",
    }


def update_store_tax_entities(
    db: Session,
    store_id: int,
    *,
    default_tax_entity: str | None = None,
    channel_tax_entities: dict[str, str] | None = None,
    tax_entity_name: str | None = None,
) -> dict[str, Any]:
    if default_tax_entity is None and channel_tax_entities is None and tax_entity_name is None:
        raise ValueError("请至少提供一项主体设置")

    normalized_default: str | None = None
    if default_tax_entity is not None:
        normalized_default = normalize_tax_entity(default_tax_entity)

    normalized_channels: dict[str, str] | None = None
    if channel_tax_entities is not None:
        if not isinstance(channel_tax_entities, dict):
            raise ValueError("渠道主体配置格式无效")
        normalized_channels = {}
        for key, val in channel_tax_entities.items():
            channel_key = _normalize_channel_key(str(key))
            if channel_key == "all":
                continue
            if len(channel_key) > 20:
                raise ValueError(f"渠道名称过长：{channel_key}")
            normalized_channels[channel_key] = normalize_tax_entity(str(val))

    cleaned_name: str | None = None
    if tax_entity_name is not None:
        cleaned_name = tax_entity_name.strip()
        if len(cleaned_name) > 200:
            raise ValueError("个体户名称不能超过 200 个字符")

    importer.serialize_sqlite_writes(db)
    setting = db.scalar(select(StoreSetting).where(StoreSetting.store_id == store_id))
    now = now_iso()
    if setting is None:
        existing_map: dict[str, str] = {}
        if normalized_channels:
            existing_map.update(normalized_channels)
        setting = StoreSetting(
            store_id=store_id,
            contact_email="",
            default_tax_entity=normalized_default or ENTITY_PERSONAL,
            channel_tax_entities=json.dumps(existing_map, ensure_ascii=False, sort_keys=True),
            tax_entity_name=cleaned_name or "",
            updated_at=now,
        )
        db.add(setting)
    else:
        if normalized_default is not None:
            setting.default_tax_entity = normalized_default
        if normalized_channels is not None:
            merged = _load_channel_entity_map(setting.channel_tax_entities)
            merged.update(normalized_channels)
            setting.channel_tax_entities = json.dumps(merged, ensure_ascii=False, sort_keys=True)
        if cleaned_name is not None:
            setting.tax_entity_name = cleaned_name
        setting.updated_at = now
    db.commit()
    return get_store_tax_entities(db, store_id)


def create_tax_entry(
    db: Session,
    store_id: int,
    *,
    quarter: str,
    tax_entity: str,
    kind: str,
    amount: str,
    category: str = "",
    channel: str = "all",
    occurred_on: str = "",
    invoice_no: str = "",
    note: str = "",
) -> dict[str, Any]:
    qinfo = parse_quarter(quarter)
    normalized_entity = normalize_tax_entity(tax_entity)
    cleaned_kind = str(kind or "").strip()
    if cleaned_kind not in VALID_ENTRY_KINDS:
        raise ValueError("记录类型无效，只能选已开票收入或国内有票费用")
    try:
        amount_fen = importer.money(amount)
    except importer.ImportProblem as exc:
        raise ValueError(str(exc)) from None
    if amount_fen <= 0:
        raise ValueError("金额必须大于 0 元")

    cleaned_date = str(occurred_on or "").strip()
    if cleaned_date:
        try:
            date.fromisoformat(cleaned_date)
        except ValueError:
            raise ValueError("日期格式无效，请使用 YYYY-MM-DD") from None
    else:
        cleaned_date = qinfo["end"]

    cleaned_channel = _normalize_channel_key(channel)
    if len(cleaned_channel) > 20:
        raise ValueError("渠道标识过长")
    cleaned_category = str(category or "").strip()
    if not cleaned_category:
        cleaned_category = (
            "蓝字普通发票" if cleaned_kind == ENTRY_KIND_INVOICED_REVENUE else "平台服务费"
        )
    if len(cleaned_category) > 60:
        raise ValueError("费用/发票分类不能超过 60 个字符")
    cleaned_invoice = str(invoice_no or "").strip()[:100]
    cleaned_note = str(note or "").strip()[:300]

    importer.serialize_sqlite_writes(db)
    entry = TaxEntry(
        store_id=store_id,
        quarter=qinfo["quarter"],
        tax_entity=normalized_entity,
        channel=cleaned_channel,
        kind=cleaned_kind,
        category=cleaned_category,
        amount_fen=amount_fen,
        occurred_on=cleaned_date,
        invoice_no=cleaned_invoice,
        note=cleaned_note,
        created_at=now_iso(),
    )
    db.add(entry)
    db.commit()
    return _serialize_tax_entry(entry)


def delete_tax_entry(db: Session, store_id: int, entry_id: int) -> dict[str, Any]:
    importer.serialize_sqlite_writes(db)
    entry = db.scalar(
        select(TaxEntry).where(TaxEntry.store_id == store_id, TaxEntry.id == entry_id)
    )
    if entry is None:
        raise ValueError("未找到这条报税记录")
    db.delete(entry)
    db.commit()
    return {"deleted": True, "id": entry_id}


def _serialize_tax_entry(entry: TaxEntry) -> dict[str, Any]:
    return {
        "id": entry.id,
        "quarter": entry.quarter,
        "tax_entity": entry.tax_entity,
        "tax_entity_label": ENTITY_LABELS.get(entry.tax_entity, entry.tax_entity),
        "channel": entry.channel,
        "channel_label": "全部渠道" if entry.channel == "all" else accounting.CHANNEL_LABELS.get(entry.channel, entry.channel),
        "kind": entry.kind,
        "kind_label": ENTRY_KIND_LABELS.get(entry.kind, entry.kind),
        "category": entry.category,
        "amount_fen": entry.amount_fen,
        "amount_yuan": format_fen_yuan(entry.amount_fen),
        "occurred_on": entry.occurred_on,
        "invoice_no": entry.invoice_no,
        "note": entry.note,
        "created_at": entry.created_at,
    }


def _build_vat_threshold(net_sales_fen: int) -> dict[str, Any]:
    safe_sales = max(0, net_sales_fen)
    exceeded = safe_sales > VAT_EXEMPT_LIMIT_FEN
    if safe_sales >= VAT_RED_THRESHOLD_FEN:
        level = "red"
    elif safe_sales >= VAT_YELLOW_THRESHOLD_FEN:
        level = "yellow"
    else:
        level = "green"

    remaining_fen = max(0, VAT_EXEMPT_LIMIT_FEN - safe_sales)
    over_limit_fen = max(0, safe_sales - VAT_EXEMPT_LIMIT_FEN)
    estimated_vat_fen = (
        int((Decimal(safe_sales) * VAT_SMALL_SCALE_RATE).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        if exceeded
        else 0
    )
    progress_pct = min(
        100.0,
        float(
            (Decimal(safe_sales) * Decimal("100") / Decimal(VAT_EXEMPT_LIMIT_FEN)).quantize(
                Decimal("0.1"), rounding=ROUND_HALF_UP
            )
        ),
    )

    if exceeded:
        badge_label = "红灯 · 已超 30 万免税线"
        plain_message = (
            f"本季净收入已超过 30 万免税线 ¥{format_fen_yuan(over_limit_fen)}！"
            f"按规定超过 30 万要按全额交 1% 增值税，预计要交约 ¥{format_fen_yuan(estimated_vat_fen)}。"
        )
    elif level == "red":
        badge_label = "红灯 · 逼近 30 万免税线"
        plain_message = (
            f"高危预警！本季净收入已满 28 万，离 30 万免税线只差 ¥{format_fen_yuan(remaining_fen)}。"
            "一旦超过 30 万就要按全额交 1% 增值税（不是只交超过部分，至少 ¥3,000 起步），请提前控节奏。"
        )
    elif level == "yellow":
        badge_label = "黄灯 · 已过 25 万警戒线"
        plain_message = (
            f"注意！本季净收入已满 25 万，离 30 万免税线还剩 ¥{format_fen_yuan(remaining_fen)}。"
            "超过 30 万要按全额交 1% 增值税（不是只交超过部分），后面收单多留意进度。"
        )
    else:
        badge_label = "绿灯 · 30 万免税安全区"
        plain_message = (
            f"安心！本季净收入离 30 万免税线还差 ¥{format_fen_yuan(remaining_fen)}，"
            "不超过 30 万就免交增值税（交 0 元）。"
        )

    return {
        "level": level,
        "exceeded": exceeded,
        "badge_label": badge_label,
        "net_sales_fen": safe_sales,
        "net_sales_yuan": format_fen_yuan(safe_sales),
        "yellow_fen": VAT_YELLOW_THRESHOLD_FEN,
        "red_fen": VAT_RED_THRESHOLD_FEN,
        "limit_fen": VAT_EXEMPT_LIMIT_FEN,
        "remaining_fen": remaining_fen,
        "remaining_yuan": format_fen_yuan(remaining_fen),
        "over_limit_fen": over_limit_fen,
        "over_limit_yuan": format_fen_yuan(over_limit_fen),
        "estimated_vat_fen": estimated_vat_fen,
        "estimated_vat_yuan": format_fen_yuan(estimated_vat_fen),
        "progress_pct": progress_pct,
        "plain_message": plain_message,
    }


def _list_available_quarters(
    db: Session,
    store_id: int,
    selected_quarter: str,
    today: date | None = None,
) -> list[str]:
    day = today or date.today()
    cur_year = day.year
    cur_q = (day.month - 1) // 3 + 1
    found: set[str] = {selected_quarter}
    for offset in range(-3, 2):
        idx = cur_year * 4 + (cur_q - 1) + offset
        year, q0 = divmod(idx, 4)
        if 2020 <= year <= 2100:
            found.add(f"{year}Q{q0 + 1}")

    for paid_at in db.scalars(
        select(OrderItem.paid_at).where(OrderItem.store_id == store_id, OrderItem.paid_at.is_not(None))
    ):
        qcode = _quarter_from_iso(paid_at)
        if qcode:
            found.add(qcode)
    for entry_q in db.scalars(select(TaxEntry.quarter).where(TaxEntry.store_id == store_id).distinct()):
        if _QUARTER_PATTERN.fullmatch(str(entry_q or "").strip()):
            found.add(str(entry_q).upper())
    return sorted(found, reverse=True)


def _effective_refund_fen(item: dict[str, Any]) -> int:
    if item.get("reviewed_refund_fen") is not None:
        return int(item["reviewed_refund_fen"])
    if item.get("refund_fen") is not None:
        return int(item["refund_fen"])
    return sum(
        int(rec.get("amount_fen") or 0)
        for rec in (item.get("refund_records") or [])
        if rec.get("status") == "success"
    )


def _purchase_consumed_foreign_amount(purchase: CardPurchase, alloc_qty: int, alloc_cny_fen: int) -> Decimal | None:
    purchase_qty = max(1, purchase.quantity or 1)
    orig_dec = _parse_decimal(purchase.original_amount)
    if orig_dec is not None and orig_dec > 0:
        if purchase.amount_fen > 0:
            net_ratio = Decimal(max(0, purchase.amount_fen - (purchase.refund_fen or 0))) / Decimal(purchase.amount_fen)
        else:
            net_ratio = Decimal("1")
        return orig_dec * (Decimal(alloc_qty) / Decimal(purchase_qty)) * net_ratio
    fx_dec = _parse_decimal(purchase.fx_rate)
    if fx_dec is not None and fx_dec > 0 and alloc_cny_fen > 0:
        return (Decimal(alloc_cny_fen) / Decimal("100")) / fx_dec
    return None


def _is_overseas_purchase(purchase: CardPurchase) -> bool:
    ccy = (purchase.original_currency or "CNY").strip().upper() or "CNY"
    src = (purchase.source or "").strip().lower()
    return ccy != "CNY" or src in OVERSEAS_SOURCES


def _build_etax_guide(
    *,
    qinfo: dict[str, Any],
    entity_filter: str,
    entity_name: str,
    net_sales_fen: int,
    invoiced_sales_fen: int,
    uninvoiced_sales_fen: int,
    total_cost_fen: int,
    domestic_expense_fen: int,
    net_profit_fen: int,
    vat_threshold: dict[str, Any],
    missing_cost_count: int,
) -> dict[str, Any]:
    who = entity_name or "个体工商户"
    total_cost_and_expense_fen = total_cost_fen + domestic_expense_fen
    if net_sales_fen == 0:
        headline = f"{qinfo['label']}无应税收入，进电子税务局 APP 点「零申报」就行"
        steps = [
            {
                "title": "第一步：看申报时间并切换身份",
                "detail": f"在 {qinfo['filing_window']} 打开电子税务局 APP，右上角确认当前身份是「{who}」。",
            },
            {
                "title": "第二步：增值税直接零申报",
                "detail": "进「简易确认式申报」或「增值税小规模纳税人申报」，开票收入填 0、未开票收入填 0，确认提交（交税 0 元）。没收入也一定要点一次，千万别逾期！",
            },
            {
                "title": "第三步：经营所得个税同步填 0",
                "detail": "进「个人所得税经营所得（A表）」季报，收入总额填 0，如有本季国内有票费用（当前 ¥"
                + format_fen_yuan(domestic_expense_fen)
                + "）可按发票实填，系统算完税额为 0 元直接提交。",
            },
        ]
    else:
        if vat_threshold["exceeded"]:
            vat_step = (
                f"开票收入填 ¥{format_fen_yuan(invoiced_sales_fen)}，未开票收入填 ¥{format_fen_yuan(uninvoiced_sales_fen)}。"
                f"因为本季净收入已超过 30 万免税线，需按全额交 1% 增值税，预计交税约 ¥{vat_threshold['estimated_vat_yuan']}。"
            )
        else:
            vat_step = (
                f"开票收入填 ¥{format_fen_yuan(invoiced_sales_fen)}，未开票收入填 ¥{format_fen_yuan(uninvoiced_sales_fen)}。"
                "本季净收入没超 30 万免税线，系统会自动免征增值税（交税 0 元），核对无误点确认提交。"
            )
        cost_tip = (
            f"收入总额照抄 ¥{format_fen_yuan(net_sales_fen)}，成本费用合计照抄 ¥{format_fen_yuan(total_cost_and_expense_fen)}"
            f"（其中进货成本 ¥{format_fen_yuan(total_cost_fen)} + 国内有票费用 ¥{format_fen_yuan(domestic_expense_fen)}），"
            f"折合实际纯赚 ¥{format_fen_yuan(net_profit_fen)}。"
        )
        if missing_cost_count > 0:
            cost_tip += f" 注意：还有 {missing_cost_count} 单没配进货成本，先补齐成本再报，不然利润算高会多交个税！"
        headline = f"{qinfo['label']}照抄下面 3 步，1 分钟点完电子税务局 APP"
        steps = [
            {
                "title": "第一步：确认身份与申报窗口",
                "detail": f"在 {qinfo['filing_window']} 打开电子税务局 APP，确认已切换到「{who}」身份。",
            },
            {
                "title": "第二步：填报增值税（按季）",
                "detail": vat_step,
            },
            {
                "title": "第三步：填报经营所得个税（季报）",
                "detail": cost_tip,
            },
        ]

    scope_note = ""
    if entity_filter == ENTITY_PERSONAL:
        scope_note = "当前查看的是「归属个人」渠道的数据，仅供自己对账参考；个体户报税请切回「已绑个体户」。"
    elif entity_filter == "all":
        scope_note = "当前合并显示了「已绑个体户 + 归属个人」全部渠道；去电子税务局报税时，请切回「已绑个体户」抄数。"

    return {
        "headline": headline,
        "filing_window": qinfo["filing_window"],
        "scope_note": scope_note,
        "steps": steps,
    }


def build_quarterly_summary(
    db: Session,
    store_id: int,
    *,
    quarter: str | None = None,
    entity: str = ENTITY_SOLE_PROPRIETOR,
    channel: str | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    qinfo = parse_quarter(quarter, today=today)
    entity_filter = normalize_tax_entity(entity, allow_all=True)
    channel_filter = accounting.normalize_channel_filter(channel)
    entities_cfg = get_store_tax_entities(db, store_id)
    channel_map: dict[str, str] = entities_cfg["channel_map"]
    default_entity: str = entities_cfg["default_tax_entity"]

    calc = accounting.calculate(
        db,
        store_id,
        qinfo["start"],
        qinfo["end"],
        channel=channel_filter,
    )
    all_items: list[dict[str, Any]] = calc["items"]

    def resolve_entity(ch: str) -> str:
        return channel_map.get(ch, default_entity)

    selected_items: list[dict[str, Any]] = []
    sole_prop_net_sales_fen = 0
    channel_stats: dict[str, dict[str, Any]] = {}
    for cfg_ch in entities_cfg["channels"]:
        ch_code = cfg_ch["channel"]
        channel_stats[ch_code] = {
            "channel": ch_code,
            "label": cfg_ch["label"],
            "tax_entity": cfg_ch["tax_entity"],
            "tax_entity_label": cfg_ch["tax_entity_label"],
            "included": entity_filter == "all" or cfg_ch["tax_entity"] == entity_filter,
            "order_count": 0,
            "gross_sales_fen": 0,
            "refund_fen": 0,
            "net_sales_fen": 0,
            "cost_fen": 0,
            "fee_fen": 0,
            "missing_cost_count": 0,
        }

    for item in all_items:
        ch_code = item.get("channel") or "qianniu"
        item_entity = resolve_entity(ch_code)
        bucket = channel_stats.setdefault(
            ch_code,
            {
                "channel": ch_code,
                "label": accounting.CHANNEL_LABELS.get(ch_code, ch_code),
                "tax_entity": item_entity,
                "tax_entity_label": ENTITY_LABELS[item_entity],
                "included": entity_filter == "all" or item_entity == entity_filter,
                "order_count": 0,
                "gross_sales_fen": 0,
                "refund_fen": 0,
                "net_sales_fen": 0,
                "cost_fen": 0,
                "fee_fen": 0,
                "missing_cost_count": 0,
            },
        )
        if item.get("status") != "unpaid":
            eff_refund = _effective_refund_fen(item)
            pay = item.get("payment_fen")
            basis = item.get("basis") or "unknown"
            if pay is not None:
                if basis == "net":
                    gross = int(pay) + eff_refund
                    net = int(pay)
                else:
                    gross = int(pay)
                    net = int(pay) - eff_refund
            else:
                gross = 0
                net = 0
            bucket["order_count"] += 1
            bucket["gross_sales_fen"] += gross
            bucket["refund_fen"] += eff_refund
            bucket["net_sales_fen"] += net
            if item.get("cost_fen") is not None:
                bucket["cost_fen"] += int(item["cost_fen"])
            else:
                bucket["missing_cost_count"] += 1
            bucket["fee_fen"] += int(item.get("fee_fen") or 0)
            if item_entity == ENTITY_SOLE_PROPRIETOR:
                sole_prop_net_sales_fen += net

        if entity_filter == "all" or item_entity == entity_filter:
            selected_items.append(item)

    selected_item_ids = [item["item_id"] for item in selected_items]
    cost_adjustments = list(
        db.scalars(
            select(Adjustment)
            .where(
                Adjustment.store_id == store_id,
                Adjustment.kind.in_(("cost_invalidate", "cost_set")),
            )
            .order_by(Adjustment.id)
        )
    )
    active_pairs = _active_tax_matches(db, store_id, cost_adjustments)
    all_confirmed_purchase_ids = {purchase.id for _, purchase in active_pairs}
    matches_by_item: dict[str, list[tuple[CardMatch, CardPurchase]]] = defaultdict(list)
    if selected_item_ids and active_pairs:
        selected_item_id_set = set(selected_item_ids)
        for match, purchase in active_pairs:
            if match.item_external_id in selected_item_id_set:
                matches_by_item[match.item_external_id].append((match, purchase))

    gross_sales_fen = 0
    refund_fen = 0
    net_sales_fen = 0
    overseas_cost_fen = 0
    other_cost_fen = 0
    order_fee_fen = 0
    paid_order_count = 0
    unpaid_skipped_count = 0
    pending_order_count = 0
    unknown_basis_count = 0
    refund_review_count = 0
    missing_payment_count = 0

    missing_cost_items: list[dict[str, Any]] = []
    missing_cost_sales_fen = 0
    consumed_fx_acc: dict[str, dict[str, Any]] = {}
    order_export_rows: list[dict[str, Any]] = []
    refund_export_rows: list[dict[str, Any]] = []
    matched_purchase_export_rows: list[dict[str, Any]] = []
    matched_purchase_ids: set[int] = set()

    for item in selected_items:
        if item.get("status") == "unpaid":
            unpaid_skipped_count += 1
            continue
        paid_order_count += 1
        if item.get("status") == "pending":
            pending_order_count += 1

        eff_refund = _effective_refund_fen(item)
        pay = item.get("payment_fen")
        basis = item.get("basis") or "unknown"
        if pay is None:
            missing_payment_count += 1
            item_gross = 0
            item_net = 0
        elif basis == "net":
            item_gross = int(pay) + eff_refund
            item_net = int(pay)
        else:
            if basis == "unknown":
                unknown_basis_count += 1
            item_gross = int(pay)
            item_net = int(pay) - eff_refund

        reasons = list(item.get("reasons") or [])
        if any("退款" in reason for reason in reasons):
            refund_review_count += 1

        gross_sales_fen += item_gross
        refund_fen += eff_refund
        net_sales_fen += item_net
        item_fee = int(item.get("fee_fen") or 0)
        order_fee_fen += item_fee

        item_cost = item.get("cost_fen")
        item_overseas_cost = 0
        item_other_cost = 0
        item_matches = matches_by_item.get(item["item_id"], [])

        if item_cost is None:
            missing_cost_sales_fen += max(0, item_net)
            missing_cost_items.append(
                {
                    "item_id": item["item_id"],
                    "order_id": item["order_id"],
                    "channel": item["channel"],
                    "channel_label": item["channel_label"],
                    "paid_at": item.get("paid_at") or "",
                    "sku": item.get("sku") or "",
                    "title": item.get("title") or "",
                    "net_sales_fen": item_net,
                    "net_sales_yuan": format_fen_yuan(item_net),
                    "reason": "成本待重核" if item.get("cost_needs_review") else "未匹配进货成本",
                }
            )
        else:
            item_cost_int = int(item_cost)
            overseas_match_fen = 0
            domestic_match_fen = 0
            for match, purchase in item_matches:
                matched_purchase_ids.add(purchase.id)
                alloc_qty = max(1, match.allocated_quantity or 1)
                purchase_qty = max(1, purchase.quantity or 1)
                ev = match.evidence if isinstance(match.evidence, dict) else {}
                alloc_cny_fen = (
                    int(ev["allocated_cost_fen"])
                    if ev.get("allocated_cost_fen") is not None
                    else round((purchase.amount_fen - purchase.refund_fen) * alloc_qty / purchase_qty)
                )
                is_overseas = _is_overseas_purchase(purchase)
                orig_ccy = (purchase.original_currency or "CNY").strip().upper() or "CNY"
                consumed_orig = _purchase_consumed_foreign_amount(purchase, alloc_qty, alloc_cny_fen)
                if is_overseas:
                    overseas_match_fen += alloc_cny_fen
                    if orig_ccy != "CNY":
                        acc = consumed_fx_acc.setdefault(
                            orig_ccy,
                            {"currency": orig_ccy, "original_amount": Decimal("0"), "cny_fen": 0, "match_count": 0},
                        )
                        if consumed_orig is not None:
                            acc["original_amount"] += consumed_orig
                        acc["cny_fen"] += alloc_cny_fen
                        acc["match_count"] += 1
                else:
                    domestic_match_fen += alloc_cny_fen

                matched_purchase_export_rows.append(
                    {
                        "scope": "本季订单已实耗",
                        "order_id": item["order_id"],
                        "item_id": item["item_id"],
                        "channel_label": item["channel_label"],
                        "purchase_id": purchase.purchase_external_id,
                        "source_label": card_reconciliation.source_label(purchase.source),
                        "product_title": purchase.product_title,
                        "paid_at": purchase.paid_at or "",
                        "is_overseas": "是" if is_overseas else "否",
                        "original_currency": orig_ccy,
                        "original_amount": (
                            _format_rate(consumed_orig, 4) if consumed_orig is not None else purchase.original_amount
                        ),
                        "fx_rate": purchase.fx_rate or "1",
                        "allocated_qty": f"{alloc_qty}/{purchase_qty}",
                        "cny_fen": alloc_cny_fen,
                    }
                )

            if overseas_match_fen > 0 and domestic_match_fen == 0:
                item_overseas_cost = max(0, item_cost_int)
                item_other_cost = item_cost_int - item_overseas_cost
            elif overseas_match_fen > 0 and domestic_match_fen > 0:
                item_overseas_cost = min(overseas_match_fen, max(0, item_cost_int))
                item_other_cost = item_cost_int - item_overseas_cost
            else:
                item_overseas_cost = 0
                item_other_cost = item_cost_int

            overseas_cost_fen += item_overseas_cost
            other_cost_fen += item_other_cost

        item_entity = resolve_entity(item["channel"])
        order_export_rows.append(
            {
                "channel_label": item["channel_label"],
                "entity_label": ENTITY_LABELS[item_entity],
                "paid_at": item.get("paid_at") or "",
                "order_id": item["order_id"],
                "item_id": item["item_id"],
                "sku": item.get("sku") or "",
                "title": item.get("title") or "",
                "quantity": item.get("quantity") or 1,
                "status": item.get("status") or "",
                "gross_sales_fen": item_gross,
                "refund_fen": eff_refund,
                "net_sales_fen": item_net,
                "cost_fen": item_cost,
                "overseas_cost_fen": item_overseas_cost,
                "other_cost_fen": item_other_cost,
                "fee_fen": item_fee,
                "profit_fen": (item_net - int(item_cost) - item_fee) if item_cost is not None else None,
                "cost_status": "缺成本" if item_cost is None else "已配成本",
                "reasons": "；".join(reasons),
            }
        )
        if eff_refund > 0 or item.get("refund_status") not in ("none", ""):
            refund_export_rows.append(
                {
                    "channel_label": item["channel_label"],
                    "entity_label": ENTITY_LABELS[item_entity],
                    "paid_at": item.get("paid_at") or "",
                    "order_id": item["order_id"],
                    "item_id": item["item_id"],
                    "title": item.get("title") or "",
                    "gross_sales_fen": item_gross,
                    "refund_status": item.get("refund_status") or "",
                    "effective_refund_fen": eff_refund,
                    "reviewed": "是" if item.get("refund_review_id") else "否",
                    "refund_ids": ",".join(
                        str(rec.get("refund_id") or "") for rec in (item.get("refund_records") or [])
                    ),
                    "reasons": "；".join(r for r in reasons if "退款" in r),
                }
            )

    next_day_iso = (date.fromisoformat(qinfo["end"]) + timedelta(days=1)).isoformat()
    quarter_purchases = list(
        db.scalars(
            select(CardPurchase)
            .where(
                CardPurchase.store_id == store_id,
                CardPurchase.paid_at.is_not(None),
                CardPurchase.paid_at >= qinfo["start"],
                CardPurchase.paid_at < next_day_iso,
            )
            .order_by(CardPurchase.paid_at.desc(), CardPurchase.id.desc())
        )
    )
    quarter_overseas_fx_acc: dict[str, dict[str, Any]] = {}
    unmatched_overseas_purchases_count = 0
    unmatched_purchase_export_rows: list[dict[str, Any]] = []
    for purchase in quarter_purchases:
        if card_reconciliation._is_inactive_purchase(purchase):
            continue
        if not _is_overseas_purchase(purchase):
            continue
        orig_ccy = (purchase.original_currency or "CNY").strip().upper() or "CNY"
        net_cny_fen = max(0, purchase.amount_fen - (purchase.refund_fen or 0))
        orig_amt = _purchase_consumed_foreign_amount(purchase, max(1, purchase.quantity or 1), net_cny_fen)
        if orig_ccy != "CNY":
            acc = quarter_overseas_fx_acc.setdefault(
                orig_ccy,
                {"currency": orig_ccy, "original_amount": Decimal("0"), "cny_fen": 0, "purchase_count": 0},
            )
            if orig_amt is not None:
                acc["original_amount"] += orig_amt
            acc["cny_fen"] += net_cny_fen
            acc["purchase_count"] += 1
        if purchase.id not in all_confirmed_purchase_ids:
            unmatched_overseas_purchases_count += 1
        if purchase.id not in matched_purchase_ids:
            unmatched_purchase_export_rows.append(
                {
                    "scope": "本季海外进货单（未配对到当前筛选订单）",
                    "order_id": purchase.linked_order_external_id or "",
                    "item_id": "",
                    "channel_label": accounting.CHANNEL_LABELS.get(purchase.linked_channel, purchase.linked_channel or ""),
                    "purchase_id": purchase.purchase_external_id,
                    "source_label": card_reconciliation.source_label(purchase.source),
                    "product_title": purchase.product_title,
                    "paid_at": purchase.paid_at or "",
                    "is_overseas": "是",
                    "original_currency": orig_ccy,
                    "original_amount": _format_rate(orig_amt, 4) if orig_amt is not None else purchase.original_amount,
                    "fx_rate": purchase.fx_rate or "1",
                    "allocated_qty": f"0/{max(1, purchase.quantity or 1)}",
                    "cny_fen": net_cny_fen,
                }
            )

    def finalize_fx(acc_map: dict[str, dict[str, Any]], count_key: str) -> list[dict[str, Any]]:
        out = []
        for ccy in sorted(acc_map.keys()):
            rec = acc_map[ccy]
            orig: Decimal = rec["original_amount"]
            cny_fen = int(rec["cny_fen"])
            weighted_rate = ""
            if orig > 0 and cny_fen > 0:
                weighted_rate = _format_rate((Decimal(cny_fen) / Decimal("100")) / orig)
            out.append(
                {
                    "currency": ccy,
                    "original_amount": _format_rate(orig, 2 if ccy == "USD" else 4),
                    "cny_fen": cny_fen,
                    "cny_yuan": format_fen_yuan(cny_fen),
                    "weighted_rate": weighted_rate,
                    count_key: rec[count_key],
                }
            )
        return out

    usd_rate, vnd_rate = card_reconciliation.get_store_fx_rates(db, store_id)
    consumed_fx_list = finalize_fx(consumed_fx_acc, "match_count")
    quarter_fx_list = finalize_fx(quarter_overseas_fx_acc, "purchase_count")

    entry_query = select(TaxEntry).where(
        TaxEntry.store_id == store_id,
        TaxEntry.quarter == qinfo["quarter"],
    )
    if entity_filter != "all":
        entry_query = entry_query.where(TaxEntry.tax_entity == entity_filter)
    if channel_filter:
        entry_query = entry_query.where(TaxEntry.channel.in_(("all", channel_filter)))
    entries = list(db.scalars(entry_query.order_by(TaxEntry.occurred_on.desc(), TaxEntry.id.desc())))

    invoiced_entries = [_serialize_tax_entry(e) for e in entries if e.kind == ENTRY_KIND_INVOICED_REVENUE]
    expense_entries = [_serialize_tax_entry(e) for e in entries if e.kind == ENTRY_KIND_DOMESTIC_EXPENSE]

    invoiced_sales_fen = sum(e["amount_fen"] for e in invoiced_entries)
    uninvoiced_sales_fen = max(0, net_sales_fen - invoiced_sales_fen)
    invoiced_exceeds_net = invoiced_sales_fen > max(0, net_sales_fen)

    manual_domestic_expense_fen = sum(e["amount_fen"] for e in expense_entries)
    domestic_expense_fen = order_fee_fen + manual_domestic_expense_fen
    total_cost_fen = overseas_cost_fen + other_cost_fen
    net_profit_fen = net_sales_fen - total_cost_fen - domestic_expense_fen

    vat_threshold = _build_vat_threshold(net_sales_fen)
    sole_prop_vat_threshold = _build_vat_threshold(sole_prop_net_sales_fen)

    missing_count = len(missing_cost_items)
    if missing_count > 0:
        missing_msg = (
            f"发现 {missing_count} 笔订单（涉及净收入 ¥{format_fen_yuan(missing_cost_sales_fen)}）还没配进货成本！"
            "不补齐就直接报税，这些钱会被当成纯赚，容易多交冤枉税。"
        )
        if unmatched_overseas_purchases_count > 0:
            missing_msg += f" 账本里还有 {unmatched_overseas_purchases_count} 笔海外进货单待匹配，建议先去「已入库订单」补齐成本。"
    else:
        missing_msg = "太好了，本季所有有效订单都已配齐进货成本，不会因为漏填成本多交税。"

    review_warnings: list[str] = []
    if invoiced_exceeds_net:
        diff = invoiced_sales_fen - max(0, net_sales_fen)
        review_warnings.append(
            f"已登记的开票金额比本季净收入多出 ¥{format_fen_yuan(diff)}，请核对是不是把跨季订单或退款单算进去了。"
        )
    if unknown_basis_count > 0:
        review_warnings.append(
            f"有 {unknown_basis_count} 笔订单还没确认金额是否已扣退款，建议去「工作台」点一下统一按退款前实付统计。"
        )
    if refund_review_count > 0:
        review_warnings.append(
            f"有 {refund_review_count} 笔订单存在待核对退款，报税前建议核一眼退款金额。"
        )
    if pending_order_count > 0:
        review_warnings.append(
            f"有 {pending_order_count} 笔已付款但待完成订单（已先计入本季流水，跨季退款需注意同步）。"
        )
    if missing_payment_count > 0:
        review_warnings.append(f"有 {missing_payment_count} 笔订单缺少实付金额，请核对原始导表。")

    etax_guide = _build_etax_guide(
        qinfo=qinfo,
        entity_filter=entity_filter,
        entity_name=entities_cfg["tax_entity_name"],
        net_sales_fen=net_sales_fen,
        invoiced_sales_fen=invoiced_sales_fen,
        uninvoiced_sales_fen=uninvoiced_sales_fen,
        total_cost_fen=total_cost_fen,
        domestic_expense_fen=domestic_expense_fen,
        net_profit_fen=net_profit_fen,
        vat_threshold=vat_threshold,
        missing_cost_count=missing_count,
    )

    order_expense_adjustments: list[dict[str, Any]] = []
    if selected_item_ids:
        adj_rows = db.scalars(
            select(Adjustment)
            .where(
                Adjustment.store_id == store_id,
                Adjustment.kind == "expense",
                Adjustment.item_external_id.in_(selected_item_ids),
            )
            .order_by(Adjustment.id.desc())
        )
        for adj in adj_rows:
            order_expense_adjustments.append(
                {
                    "id": adj.id,
                    "item_external_id": adj.item_external_id,
                    "amount_fen": adj.amount_fen,
                    "note": adj.note or "逐单费用",
                    "created_at": adj.created_at,
                }
            )

    channel_order = {"qianniu": 0, "16688": 1, "ldxp": 2}
    channel_breakdown = sorted(
        channel_stats.values(),
        key=lambda row: (channel_order.get(row["channel"], 99), row["channel"]),
    )

    return {
        "quarter": qinfo["quarter"],
        "quarter_info": qinfo,
        "available_quarters": _list_available_quarters(db, store_id, qinfo["quarter"], today=today),
        "entity": entity_filter,
        "entity_label": ENTITY_LABELS[entity_filter],
        "channel": channel_filter or "all",
        "entities": entities_cfg,
        "counts": {
            "paid_items": paid_order_count,
            "unpaid_skipped": unpaid_skipped_count,
            "pending_items": pending_order_count,
            "missing_cost_items": missing_count,
            "unmatched_overseas_purchases": unmatched_overseas_purchases_count,
        },
        "copy_card": {
            "gross_sales_fen": gross_sales_fen,
            "gross_sales_yuan": format_fen_yuan(gross_sales_fen),
            "refund_fen": refund_fen,
            "refund_yuan": format_fen_yuan(refund_fen),
            "net_sales_fen": net_sales_fen,
            "net_sales_yuan": format_fen_yuan(net_sales_fen),
            "invoiced_sales_fen": invoiced_sales_fen,
            "invoiced_sales_yuan": format_fen_yuan(invoiced_sales_fen),
            "uninvoiced_sales_fen": uninvoiced_sales_fen,
            "uninvoiced_sales_yuan": format_fen_yuan(uninvoiced_sales_fen),
            "invoiced_exceeds_net": invoiced_exceeds_net,
            "overseas_cost_fen": overseas_cost_fen,
            "overseas_cost_yuan": format_fen_yuan(overseas_cost_fen),
            "other_cost_fen": other_cost_fen,
            "other_cost_yuan": format_fen_yuan(other_cost_fen),
            "total_cost_fen": total_cost_fen,
            "total_cost_yuan": format_fen_yuan(total_cost_fen),
            "order_fee_fen": order_fee_fen,
            "order_fee_yuan": format_fen_yuan(order_fee_fen),
            "manual_domestic_expense_fen": manual_domestic_expense_fen,
            "manual_domestic_expense_yuan": format_fen_yuan(manual_domestic_expense_fen),
            "domestic_expense_fen": domestic_expense_fen,
            "domestic_expense_yuan": format_fen_yuan(domestic_expense_fen),
            "net_profit_fen": net_profit_fen,
            "net_profit_yuan": format_fen_yuan(net_profit_fen),
            "profit_is_upper_bound": missing_count > 0,
        },
        "overseas_fx": {
            "consumed_by_currency": consumed_fx_list,
            "quarter_purchases_by_currency": quarter_fx_list,
            "configured_usd_cny_rate": card_reconciliation._format_decimal_clean(usd_rate),
            "configured_vnd_cny_rate": card_reconciliation._format_decimal_clean(vnd_rate),
        },
        "vat_threshold": vat_threshold,
        "sole_proprietor_vat_threshold": sole_prop_vat_threshold,
        "missing_cost_alert": {
            "severity": "danger" if missing_count > 0 else "ok",
            "count": missing_count,
            "affected_sales_fen": missing_cost_sales_fen,
            "affected_sales_yuan": format_fen_yuan(missing_cost_sales_fen),
            "unmatched_overseas_purchases": unmatched_overseas_purchases_count,
            "plain_message": missing_msg,
            "items": missing_cost_items[:50],
            "total_items": missing_count,
        },
        "review_warnings": review_warnings,
        "etax_guide": etax_guide,
        "channel_breakdown": channel_breakdown,
        "entries": {
            "invoiced_revenue": invoiced_entries,
            "domestic_expense": expense_entries,
            "order_expenses": order_expense_adjustments,
            "expense_categories": list(DEFAULT_EXPENSE_CATEGORIES),
        },
        "_export_rows": {
            "orders": order_export_rows,
            "refunds": refund_export_rows,
            "purchases": matched_purchase_export_rows + unmatched_purchase_export_rows,
        },
    }


def public_quarterly_summary(
    db: Session,
    store_id: int,
    *,
    quarter: str | None = None,
    entity: str = ENTITY_SOLE_PROPRIETOR,
    channel: str | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    data = build_quarterly_summary(
        db,
        store_id,
        quarter=quarter,
        entity=entity,
        channel=channel,
        today=today,
    )
    data.pop("_export_rows", None)
    return data


def _encode_csv_rows(headers: list[str], rows: list[list[Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(headers)
    for row in rows:
        writer.writerow(row)
    return buf.getvalue().encode("utf-8-sig")


def export_quarterly_bundle_zip(
    db: Session,
    store_id: int,
    *,
    quarter: str | None = None,
    entity: str = ENTITY_SOLE_PROPRIETOR,
    channel: str | None = None,
    today: date | None = None,
) -> tuple[str, bytes]:
    data = build_quarterly_summary(
        db,
        store_id,
        quarter=quarter,
        entity=entity,
        channel=channel,
        today=today,
    )
    qcode = data["quarter"]
    entity_code = data["entity"]
    card = data["copy_card"]
    vat = data["vat_threshold"]
    missing = data["missing_cost_alert"]
    export_rows = data["_export_rows"]

    summary_rows: list[list[Any]] = [
        ["统计季度", _safe_csv_text(f"{qcode}（{data['quarter_info']['start']} 至 {data['quarter_info']['end']}）"), "按订单付款日期归属"],
        ["筛选主体", _safe_csv_text(data["entity_label"]), _safe_csv_text(data["entities"]["tax_entity_name"] or "未填个体户名称")],
        ["申报窗口", _safe_csv_text(data["quarter_info"]["filing_window"]), "电子税务局 APP 季报时间"],
        ["卖了多少钱（元）", card["gross_sales_yuan"], f"含 {data['counts']['paid_items']} 笔有效付款订单"],
        ["退了多少钱（元）", card["refund_yuan"], "本季订单累计退款回冲"],
        ["实际净收入（元）", card["net_sales_yuan"], "卖了多少钱 - 退了多少钱"],
        ["其中：开了票收入（元）", card["invoiced_sales_yuan"], "本季已登记蓝字发票金额"],
        ["其中：没开票收入（元）", card["uninvoiced_sales_yuan"], "实际净收入 - 已开票收入"],
        ["Plan 2 海外进货实耗成本（元）", card["overseas_cost_yuan"], "按已配对订单加权汇率折算人民币"],
        ["其他已确认进货成本（元）", card["other_cost_yuan"], "国内卡网或手动录入商品成本"],
        ["进货成本合计（元）", card["total_cost_yuan"], "海外实耗 + 其他进货成本"],
        ["国内有票费用（元）", card["domestic_expense_yuan"], f"登记费用 ¥{card['manual_domestic_expense_yuan']} + 逐单费用 ¥{card['order_fee_yuan']}"],
        ["实际纯赚多少钱（元）", card["net_profit_yuan"], "有缺成本订单时偏高" if card["profit_is_upper_bound"] else "已扣除全部已知成本与费用"],
        ["30 万免税线状态", _safe_csv_text(vat["badge_label"]), _safe_csv_text(vat["plain_message"])],
        ["预计本季增值税（元）", vat["estimated_vat_yuan"], "未超 30 万免征；超 30 万全额按 1% 计税"],
        ["缺成本订单提醒", f"{missing['count']} 笔（净收入 ¥{missing['affected_sales_yuan']}）", _safe_csv_text(missing["plain_message"])],
    ]
    for fx in data["overseas_fx"]["consumed_by_currency"]:
        summary_rows.append(
            [
                f"海外实耗汇率（{fx['currency']}）",
                fx["weighted_rate"] or "-",
                f"实耗原币 {fx['original_amount']} {fx['currency']}，折人民币 ¥{fx['cny_yuan']}（{fx['match_count']} 笔匹配）",
            ]
        )
    for idx, step in enumerate(data["etax_guide"]["steps"], start=1):
        summary_rows.append([f"电子税务局填报指引{idx}", _safe_csv_text(step["title"]), _safe_csv_text(step["detail"])])

    order_csv_rows = [
        [
            _safe_csv_text(row["channel_label"]),
            _safe_csv_text(row["entity_label"]),
            _safe_csv_text(row["paid_at"]),
            _safe_csv_text(row["order_id"]),
            _safe_csv_text(row["item_id"]),
            _safe_csv_text(row["sku"]),
            _safe_csv_text(row["title"]),
            row["quantity"],
            _safe_csv_text(row["status"]),
            format_fen_yuan(row["gross_sales_fen"]),
            format_fen_yuan(row["refund_fen"]),
            format_fen_yuan(row["net_sales_fen"]),
            "" if row["cost_fen"] is None else format_fen_yuan(row["cost_fen"]),
            format_fen_yuan(row["overseas_cost_fen"]),
            format_fen_yuan(row["other_cost_fen"]),
            format_fen_yuan(row["fee_fen"]),
            "" if row["profit_fen"] is None else format_fen_yuan(row["profit_fen"]),
            _safe_csv_text(row["cost_status"]),
            _safe_csv_text(row["reasons"]),
        ]
        for row in export_rows["orders"]
    ]

    refund_csv_rows = [
        [
            _safe_csv_text(row["channel_label"]),
            _safe_csv_text(row["entity_label"]),
            _safe_csv_text(row["paid_at"]),
            _safe_csv_text(row["order_id"]),
            _safe_csv_text(row["item_id"]),
            _safe_csv_text(row["title"]),
            format_fen_yuan(row["gross_sales_fen"]),
            _safe_csv_text(row["refund_status"]),
            format_fen_yuan(row["effective_refund_fen"]),
            _safe_csv_text(row["reviewed"]),
            _safe_csv_text(row["refund_ids"]),
            _safe_csv_text(row["reasons"]),
        ]
        for row in export_rows["refunds"]
    ]

    purchase_csv_rows = [
        [
            _safe_csv_text(row["scope"]),
            _safe_csv_text(row["channel_label"]),
            _safe_csv_text(row["order_id"]),
            _safe_csv_text(row["item_id"]),
            _safe_csv_text(row["purchase_id"]),
            _safe_csv_text(row["source_label"]),
            _safe_csv_text(row["product_title"]),
            _safe_csv_text(row["paid_at"]),
            _safe_csv_text(row["is_overseas"]),
            _safe_csv_text(row["original_currency"]),
            _safe_csv_text(row["original_amount"]),
            _safe_csv_text(row["fx_rate"]),
            _safe_csv_text(row["allocated_qty"]),
            format_fen_yuan(row["cny_fen"]),
        ]
        for row in export_rows["purchases"]
    ]

    entries_csv_rows: list[list[Any]] = []
    for entry in data["entries"]["invoiced_revenue"] + data["entries"]["domestic_expense"]:
        entries_csv_rows.append(
            [
                _safe_csv_text(entry["kind_label"]),
                _safe_csv_text(entry["tax_entity_label"]),
                _safe_csv_text(entry["channel_label"]),
                _safe_csv_text(entry["category"]),
                entry["amount_yuan"],
                _safe_csv_text(entry["occurred_on"]),
                _safe_csv_text(entry["invoice_no"]),
                _safe_csv_text(entry["note"]),
            ]
        )
    for adj in data["entries"]["order_expenses"]:
        entries_csv_rows.append(
            [
                "逐单国内费用",
                _safe_csv_text(data["entity_label"]),
                "订单明细",
                "订单费用调整",
                format_fen_yuan(adj["amount_fen"]),
                _safe_csv_text(adj["created_at"][:10]),
                _safe_csv_text(adj["item_external_id"]),
                _safe_csv_text(adj["note"]),
            ]
        )

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "01-季度抄数汇总.csv",
            _encode_csv_rows(["项目", "数值 / 结论", "大白话说明"], summary_rows),
        )
        zf.writestr(
            "02-订单销售明细.csv",
            _encode_csv_rows(
                [
                    "渠道", "主体归属", "付款时间", "订单号", "子订单号", "SKU", "商品标题", "数量",
                    "订单状态", "卖了多少钱(元)", "退了多少钱(元)", "实际净收入(元)", "进货总成本(元)",
                    "海外进货成本(元)", "其他进货成本(元)", "逐单费用(元)", "单笔纯赚(元)", "成本状态", "核对备注",
                ],
                order_csv_rows,
            ),
        )
        zf.writestr(
            "03-退款对账明细.csv",
            _encode_csv_rows(
                [
                    "渠道", "主体归属", "原订单付款时间", "订单号", "子订单号", "商品标题",
                    "原卖价(元)", "退款状态", "确认退款额(元)", "是否人工核对", "退款单号", "退款提示",
                ],
                refund_csv_rows,
            ),
        )
        zf.writestr(
            "04-采购与汇率成本明细.csv",
            _encode_csv_rows(
                [
                    "成本归属", "销售渠道", "关联订单号", "关联子订单号", "采购单号", "采购来源",
                    "采购商品", "采购时间", "是否海外进货", "原币币种", "实耗/原币金额", "参考汇率",
                    "分摊数量", "折人民币成本(元)",
                ],
                purchase_csv_rows,
            ),
        )
        zf.writestr(
            "05-开票与国内有票费用明细.csv",
            _encode_csv_rows(
                ["记录类型", "主体归属", "适用渠道", "分类", "金额(元)", "发生日期", "发票/凭证号", "备注"],
                entries_csv_rows,
            ),
        )

    filename = f"tax-bundle-{qcode}-{entity_code}.zip"
    return filename, zip_buf.getvalue()
