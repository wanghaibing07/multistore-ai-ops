from __future__ import annotations

import email
from email.header import decode_header, make_header
from email.message import Message
from email.utils import parseaddr
import hashlib
import html
import imaplib
import ipaddress
import json
import logging
import math
import re
import secrets
import socket
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from urllib.parse import quote, urlparse

import httpx

from .config import Settings
from .gateways import UpstreamError, UpstreamTimeout


logger = logging.getLogger(__name__)

DOT_PROVIDERS = ("canboso", "dot_email")
DOT_TASK_BEGIN = "PLAN2_DOT_TASK_BEGIN"
DOT_TASK_END = "PLAN2_DOT_TASK_END"
DOT_RESULT_BEGIN = "PLAN2_DOT_RESULT_BEGIN"
DOT_RESULT_END = "PLAN2_DOT_RESULT_END"
DOT_SUBJECT_PREFIX = "[PLAN2-DOT]"
DOT_TEST_SUBJECT_PREFIX = "[PLAN2-DOT-TEST]"

_IMAP_MONTHS = (
    "",
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)

_DOT_SUBJECT_CODE_RE = re.compile(r"\[PLAN2-DOT\]\[([A-Za-z0-9_-]{4,64})\]", re.IGNORECASE)
_DOT_TEST_SUBJECT_RE = re.compile(r"\[PLAN2-DOT-TEST\]", re.IGNORECASE)
_RESULT_BLOCK_RE = re.compile(
    r"PLAN2_DOT_RESULT_BEGIN\s*(.*?)\s*PLAN2_DOT_RESULT_END",
    re.IGNORECASE | re.DOTALL,
)
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.IGNORECASE | re.DOTALL)
_UPSTREAM_ORDER_CODE_RE = re.compile(r"\b(ORDER[-_A-Z0-9]{6,64})\b", re.IGNORECASE)
_MESSAGE_ID_RE = re.compile(r"<[^<>\s]+>")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_QUOTE_DIVIDER_RE = re.compile(
    r"(?im)^(?:"
    r"-{3,}\s*(?:Original(?:\s+Message)?|原始邮件|转发邮件)\s*-{3,}|"
    r"On\s+.+?wrote:\s*$|"
    r"在\s*.+?写道[:：]\s*$|"
    r"PLAN2_DOT_TASK_BEGIN\b"
    r")"
)
_FORBIDDEN_PUBLIC_HINT_RE = re.compile(
    r"(?:"
    r"(?<![A-Za-z0-9])(?:dot|tg|api|bot)(?![A-Za-z0-9])|"
    r"(?<![A-Za-z0-9])(?:qq|wechat|wx)(?![A-Za-z])|"
    r"点点|canboso|telegram|webhook|imap|smtp|微信|处理端|"
    r"upstream_order_code|dot_email|dot_trigger|"
    r"https?://|www\.|"
    r"(?:[$＄]\s*\d+(?:\.\d+)?|\b\d+(?:\.\d+)?\s*(?:usd|usdt)\b)|"
    r"4\s*号|四号|上游|供应商|余额不足|成本|采购价|进价|超限|机器人|派单|通道|"
    r"ORDER[-_A-Z0-9]{4,}|"
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
    r")",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class NormalizedDotStatus:
    canonical_status: str
    order_status: str
    dot_stage: str
    audit_reason: str
    error_code: Optional[str] = None
    default_buyer_hint: Optional[str] = None


_DEFAULT_PAYMENT_PROFILE_HINT = (
    "检测到您的 Google 付款资料可能尚未关闭，请按示例图仅关闭付款资料（不要删卡或注销账号），完成后在本页勾选确认并点击重新核验"
)
_DEFAULT_INVITE_MISSING_HINT = (
    "暂未检测到您的家庭组邀请，请打开家庭组页面向指定邮箱发送邀请，完成后在本页勾选确认并点击重新核验"
)
_DEFAULT_BUYER_ACTION_HINT = (
    "订单需要您补充配合操作，请核对账号与家庭组状态后协助继续开通"
)

_STATUS_MAP: dict[str, NormalizedDotStatus] = {
    "accepted": NormalizedDotStatus(
        canonical_status="accepted",
        order_status="waiting_fulfillment",
        dot_stage="accepted",
        audit_reason="dot_reply_accepted",
    ),
    "ordered": NormalizedDotStatus(
        canonical_status="ordered",
        order_status="waiting_fulfillment",
        dot_stage="ordered",
        audit_reason="dot_reply_ordered",
    ),
    "pm_sent": NormalizedDotStatus(
        canonical_status="pm_sent",
        order_status="waiting_fulfillment",
        dot_stage="pm_sent",
        audit_reason="dot_reply_pm_sent",
    ),
    "processing": NormalizedDotStatus(
        canonical_status="processing",
        order_status="waiting_fulfillment",
        dot_stage="processing",
        audit_reason="dot_reply_accepted",
    ),
    "pending": NormalizedDotStatus(
        canonical_status="processing",
        order_status="waiting_fulfillment",
        dot_stage="processing",
        audit_reason="dot_reply_accepted",
    ),
    "in_progress": NormalizedDotStatus(
        canonical_status="processing",
        order_status="waiting_fulfillment",
        dot_stage="processing",
        audit_reason="dot_reply_accepted",
    ),
    "queued": NormalizedDotStatus(
        canonical_status="processing",
        order_status="waiting_fulfillment",
        dot_stage="processing",
        audit_reason="dot_reply_accepted",
    ),
    "completed": NormalizedDotStatus(
        canonical_status="completed",
        order_status="completed",
        dot_stage="completed",
        audit_reason="dot_reply_completed",
    ),
    "activated": NormalizedDotStatus(
        canonical_status="activated",
        order_status="completed",
        dot_stage="completed",
        audit_reason="dot_reply_completed",
    ),
    "done": NormalizedDotStatus(
        canonical_status="done",
        order_status="completed",
        dot_stage="completed",
        audit_reason="dot_reply_completed",
    ),
    "delivered": NormalizedDotStatus(
        canonical_status="delivered",
        order_status="completed",
        dot_stage="completed",
        audit_reason="dot_reply_completed",
    ),
    "fulfilled": NormalizedDotStatus(
        canonical_status="fulfilled",
        order_status="completed",
        dot_stage="completed",
        audit_reason="dot_reply_completed",
    ),
    "payment_profile_open": NormalizedDotStatus(
        canonical_status="payment_profile_open",
        order_status="needs_manual_review",
        dot_stage="action_required",
        audit_reason="dot_reply_action_required",
        error_code="DOT_PAYMENT_PROFILE_OPEN",
        default_buyer_hint=_DEFAULT_PAYMENT_PROFILE_HINT,
    ),
    "invite_missing": NormalizedDotStatus(
        canonical_status="invite_missing",
        order_status="needs_manual_review",
        dot_stage="action_required",
        audit_reason="dot_reply_action_required",
        error_code="DOT_INVITE_MISSING",
        default_buyer_hint=_DEFAULT_INVITE_MISSING_HINT,
    ),
    "need_buyer_action": NormalizedDotStatus(
        canonical_status="need_buyer_action",
        order_status="needs_manual_review",
        dot_stage="action_required",
        audit_reason="dot_reply_action_required",
        error_code="DOT_BUYER_ACTION_REQUIRED",
        default_buyer_hint=_DEFAULT_BUYER_ACTION_HINT,
    ),
    "price_exceeded": NormalizedDotStatus(
        canonical_status="price_exceeded",
        order_status="needs_manual_review",
        dot_stage="failed",
        audit_reason="dot_reply_failed",
        error_code="PRICE_LIMIT_EXCEEDED",
    ),
    "out_of_stock": NormalizedDotStatus(
        canonical_status="out_of_stock",
        order_status="needs_manual_review",
        dot_stage="failed",
        audit_reason="dot_reply_failed",
        error_code="UPSTREAM_OUT_OF_STOCK",
    ),
    "low_balance": NormalizedDotStatus(
        canonical_status="low_balance",
        order_status="needs_manual_review",
        dot_stage="failed",
        audit_reason="dot_reply_failed",
        error_code="LOW_BALANCE",
    ),
    "failed": NormalizedDotStatus(
        canonical_status="failed",
        order_status="needs_manual_review",
        dot_stage="failed",
        audit_reason="dot_reply_failed",
        error_code="DOT_FULFILLMENT_FAILED",
    ),
    "rejected": NormalizedDotStatus(
        canonical_status="rejected",
        order_status="needs_manual_review",
        dot_stage="failed",
        audit_reason="dot_reply_failed",
        error_code="DOT_FULFILLMENT_FAILED",
    ),
    "cancelled": NormalizedDotStatus(
        canonical_status="cancelled",
        order_status="needs_manual_review",
        dot_stage="failed",
        audit_reason="dot_reply_failed",
        error_code="DOT_FULFILLMENT_FAILED",
    ),
    "canceled": NormalizedDotStatus(
        canonical_status="cancelled",
        order_status="needs_manual_review",
        dot_stage="failed",
        audit_reason="dot_reply_failed",
        error_code="DOT_FULFILLMENT_FAILED",
    ),
    "error": NormalizedDotStatus(
        canonical_status="error",
        order_status="needs_manual_review",
        dot_stage="failed",
        audit_reason="dot_reply_failed",
        error_code="DOT_FULFILLMENT_FAILED",
    ),
}


def normalize_dot_status(
    raw_status: Optional[str],
    *,
    pm_sent: Optional[bool] = None,
) -> Optional[NormalizedDotStatus]:
    key = re.sub(r"[\s-]+", "_", (raw_status or "").strip().lower()).strip("_")
    if not key:
        return None
    mapped = _STATUS_MAP.get(key)
    if mapped is None:
        return None
    if pm_sent is True and mapped.order_status == "waiting_fulfillment" and mapped.dot_stage in {"accepted", "ordered"}:
        return NormalizedDotStatus(
            canonical_status="pm_sent",
            order_status="waiting_fulfillment",
            dot_stage="pm_sent",
            audit_reason="dot_reply_pm_sent",
        )
    return mapped


def parse_dot_state(raw_json: Optional[str]) -> dict[str, Any]:
    if not raw_json:
        return {}
    try:
        loaded = json.loads(raw_json)
        return dict(loaded) if isinstance(loaded, dict) else {}
    except Exception:
        return {}


def clean_summary_text(value: Optional[str], max_len: int = 300) -> Optional[str]:
    if value is None:
        return None
    text = re.sub(r"[\r\n\t]+", " ", str(value))
    text = re.sub(r"\s{2,}", " ", text).strip()
    if not text:
        return None
    return text[:max_len]


def sanitize_buyer_hint(value: Optional[str], fallback: Optional[str] = None) -> Optional[str]:
    cleaned = clean_summary_text(value, max_len=240)
    if not cleaned:
        return fallback
    if _FORBIDDEN_PUBLIC_HINT_RE.search(cleaned):
        return fallback
    return cleaned


def _sanitize_single_line(value: Any) -> str:
    return re.sub(r"[\r\n]+", " ", str(value or "")).strip()


def _extract_domain(email_or_domain: str) -> str:
    candidate = _sanitize_single_line(email_or_domain)
    if "@" in candidate:
        candidate = candidate.rsplit("@", 1)[1]
    candidate = re.sub(r"[^A-Za-z0-9.-]", "", candidate).strip(".")
    return candidate or "plan2.local"


def build_dot_dispatch_email(
    *,
    code: str,
    idempotency_key: str,
    sku_key: str,
    buyer_email: str,
    store_invite_email: str,
    max_cost_usd: float,
    dispatch_seq: int = 1,
    created_at: Optional[str] = None,
    from_domain: str = "plan2.local",
    action: str = "ORDER_AND_PM",
    previous_error_code: Optional[str] = None,
    existing_upstream_order_code: Optional[str] = None,
    recheck_note: Optional[str] = None,
) -> tuple[str, str, str, dict[str, str]]:
    clean_code = _sanitize_single_line(code).upper()
    clean_idem = _sanitize_single_line(idempotency_key)
    clean_sku = _sanitize_single_line(sku_key)
    clean_buyer = _sanitize_single_line(buyer_email).lower()
    clean_store = _sanitize_single_line(store_invite_email).lower()
    clean_created = _sanitize_single_line(
        created_at or datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    )
    seq = max(1, int(dispatch_seq))
    clean_action = _sanitize_single_line(action).upper() or "ORDER_AND_PM"
    if clean_action not in {"ORDER_AND_PM", "RECHECK_ONLY"}:
        clean_action = "ORDER_AND_PM"
    clean_prev_err = _sanitize_single_line(previous_error_code).upper()
    clean_existing_upstream = _sanitize_single_line(existing_upstream_order_code)
    clean_recheck_note = _sanitize_single_line(recheck_note)[:200]
    clean_max_cost = float(max_cost_usd or 0.0)
    unlimited_cost = not math.isfinite(clean_max_cost) or clean_max_cost <= 0.0
    max_cost_display = "UNLIMITED" if unlimited_cost else f"{clean_max_cost:.2f}"
    domain = _extract_domain(from_domain)
    message_id = f"<plan2-dot-{clean_code.lower()}-{seq}-{secrets.token_hex(6)}@{domain}>"
    if clean_action == "RECHECK_ONLY":
        subject = f"{DOT_SUBJECT_PREFIX}[{clean_code}] 买家已处理待复核 #{seq}"
    else:
        subject = f"{DOT_SUBJECT_PREFIX}[{clean_code}] 独享整车管理员自动派单 #{seq}"
    headers = {
        "X-Plan2-Redeem-Code": clean_code,
        "X-Plan2-Idempotency-Key": clean_idem,
        "X-Plan2-Dispatch-Seq": str(seq),
        "X-Plan2-Dot-Action": clean_action,
        "Auto-Submitted": "auto-generated",
    }
    task_lines = [
        f"ACTION: {clean_action}",
        f"REDEEM_CODE: {clean_code}",
        f"IDEMPOTENCY_KEY: {clean_idem}",
        f"SKU_KEY: {clean_sku}",
        f"BUYER_ADMIN_GMAIL: {clean_buyer}",
        f"STORE_INVITE_EMAIL: {clean_store}",
        f"MAX_COST_USD: {max_cost_display}",
        f"DISPATCH_SEQ: {seq}",
        f"EXISTING_UPSTREAM_ORDER_CODE: {clean_existing_upstream or 'NONE'}",
    ]
    if clean_prev_err:
        task_lines.append(f"PREVIOUS_ERROR_CODE: {clean_prev_err}")
    if clean_recheck_note:
        task_lines.append(f"RECHECK_NOTE: {clean_recheck_note}")
    task_lines.append(f"CREATED_AT: {clean_created}")
    task_block = "\n".join(task_lines)
    if clean_action == "RECHECK_ONLY":
        lead = (
            "【复核/补核验任务：严禁重复扣费下单！】\n"
            "买家反馈已完成问题排查并申请复核。执行规则：\n"
            "1. 若 EXISTING_UPSTREAM_ORDER_CODE 非 NONE，或已存在该 REDEEM_CODE / IDEMPOTENCY_KEY 的有效上游订单，"
            "严禁新建订单或二次扣费，只能核查家庭组邀请/付款资料并重发私信或回报最新状态。\n"
            "2. 若查不到任何历史下单记录，严禁擅自重新下单，请直接回传 status=failed 并在 note 中说明交由商家人工核查。\n\n"
        )
    elif unlimited_cost:
        lead = (
            "你好，请按下方任务块为独享整车管理员订单执行自动下单并私信上游履约。\n"
            "安全要求：下单前必须先按 REDEEM_CODE 与 IDEMPOTENCY_KEY 检查是否已下单（严禁重复下单）；"
            "本单不设成本上限（MAX_COST_USD=UNLIMITED），仍须按既定套餐优先级下单，严禁自动升档。\n\n"
        )
    else:
        lead = (
            "你好，请按下方任务块为独享整车管理员订单执行自动下单并私信上游履约。\n"
            "安全要求：下单前必须先按 REDEEM_CODE 与 IDEMPOTENCY_KEY 检查是否已下单（严禁重复下单），"
            "且实时售价须 <= MAX_COST_USD。\n\n"
        )
    body = (
        f"{lead}"
        f"{DOT_TASK_BEGIN}\n"
        f"{task_block}\n"
        f"{DOT_TASK_END}\n\n"
        "完成后请直接回复本邮件（保留原主题与引用头），务必将下方结构化回执块放在回复正文最顶部（任何引用原文之前），"
        "且 event_id 需带上当前 DISPATCH_SEQ 防止去重吞掉：\n"
        f"{DOT_RESULT_BEGIN}\n"
        f'{{"code": "{clean_code}", "status": "pm_sent", "upstream_order_code": "<上游单号>", '
        f'"cost_usd": 0.0, "pm_sent": true, "event_id": "{clean_code}-seq{seq}-pm_sent", "note": "<简短处理说明>"}}\n'
        f"{DOT_RESULT_END}\n"
    )
    return subject, body, message_id, headers


def build_dot_test_email(
    *,
    nonce: Optional[str] = None,
    store_invite_email: str = "",
    from_domain: str = "plan2.local",
) -> tuple[str, str, str, dict[str, str]]:
    token = _sanitize_single_line(nonce or secrets.token_hex(4)).upper()
    domain = _extract_domain(from_domain)
    message_id = f"<plan2-dot-test-{token.lower()}-{secrets.token_hex(4)}@{domain}>"
    subject = f"{DOT_TEST_SUBJECT_PREFIX}[{token}] Dot 邮件触发链路测试（严禁下单）"
    headers = {
        "X-Plan2-Dot-Test": token,
        "Auto-Submitted": "auto-generated",
    }
    clean_store = _sanitize_single_line(store_invite_email).lower()
    store_line = f"当前店铺邀请邮箱配置：{clean_store}\n" if clean_store else ""
    body = (
        "【仅链路测试，严禁执行任何下单或私信，请直接回复 `status: test_ok`】\n"
        f"测试编号：{token}\n"
        f"{store_line}\n"
        "请直接回复本邮件，正文包含：\n"
        f"{DOT_RESULT_BEGIN}\n"
        '{"status": "test_ok", "note": "Dot email trigger connectivity verified"}\n'
        f"{DOT_RESULT_END}\n"
    )
    return subject, body, message_id, headers


@dataclass
class RawDotMail:
    uid: str
    from_header: str
    subject: str
    body: str
    message_id: str = ""
    in_reply_to: str = ""
    references: str = ""
    received_at: str = ""


@dataclass
class DotParsedReply:
    ignored: bool
    ignore_reason: Optional[str] = None
    is_test_reply: bool = False
    sender_email: str = ""
    code: Optional[str] = None
    subject_code: Optional[str] = None
    status: Optional[str] = None
    upstream_order_code: Optional[str] = None
    cost_usd: Optional[float] = None
    pm_sent: Optional[bool] = None
    note: Optional[str] = None
    buyer_hint: Optional[str] = None
    error_code: Optional[str] = None
    event_id: str = ""
    reply_message_id: str = ""
    in_reply_to_ids: list[str] = field(default_factory=list)
    parse_mode: str = "ignored"


def _extract_message_ids(*header_values: str) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw in header_values:
        text = str(raw or "").strip()
        if not text:
            continue
        matches = _MESSAGE_ID_RE.findall(text)
        if not matches and "@" in text and " " not in text:
            matches = [f"<{text.strip('<>')}>"]
        for item in matches:
            normalized = item.strip().lower()
            if normalized not in seen:
                seen.add(normalized)
                result.append(normalized)
    return result


def _strip_quoted_reply(body: str) -> str:
    text = str(body or "").replace("\r\n", "\n").replace("\r", "\n")
    divider_match = _QUOTE_DIVIDER_RE.search(text)
    if divider_match:
        text = text[: divider_match.start()]
    kept_lines: list[str] = []
    for line in text.split("\n"):
        if line.lstrip().startswith(">"):
            continue
        kept_lines.append(line)
    return "\n".join(kept_lines).strip()


def _parse_bool_optional(value: Any) -> Optional[bool]:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on", "y"}:
        return True
    if text in {"0", "false", "no", "off", "n"}:
        return False
    return None


def _parse_cost_optional(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        cleaned = str(value).strip().lstrip("$").strip()
        amount = float(cleaned)
        if math.isfinite(amount) and amount > 0:
            return round(amount, 4)
    except (TypeError, ValueError):
        return None
    return None


def _clean_placeholder(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text.startswith("<") and text.endswith(">"):
        return None
    return text


def _clean_identifier(value: Optional[str]) -> Optional[str]:
    text = _clean_placeholder(value)
    if not text:
        return None
    unfolded = re.sub(r"[\r\n]+", "", text).strip()
    return unfolded or None


def _clean_status_value(value: Optional[str]) -> Optional[str]:
    text = _clean_placeholder(value)
    if not text:
        return None
    if "\r" in text or "\n" in text:
        unfolded = re.sub(r"[\r\n]+", "", text).strip()
        if unfolded and (unfolded.lower() == "test_ok" or normalize_dot_status(unfolded) is not None):
            return unfolded
        text = re.sub(r"[\r\n]+", " ", text).strip()
    return text or None


def _loads_json_dict(raw: str) -> Optional[dict[str, Any]]:
    for strict in (True, False):
        try:
            loaded = json.loads(raw, strict=strict)
        except ValueError:
            continue
        if isinstance(loaded, dict):
            return loaded
    return None


def _parse_kv_or_json_block(block: str) -> Optional[dict[str, Any]]:
    content = block.strip()
    if not content:
        return None
    if content.startswith("{"):
        loaded = _loads_json_dict(content)
        if loaded is not None:
            return loaded
    first_brace = content.find("{")
    last_brace = content.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        candidate = content[first_brace : last_brace + 1]
        if candidate != content:
            loaded = _loads_json_dict(candidate)
            if loaded is not None:
                return loaded
    parsed: dict[str, Any] = {}
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or ":" not in line:
            continue
        key, value = line.split(":", 1)
        norm_key = re.sub(r"[\s-]+", "_", key.strip().lower()).strip("_")
        if norm_key:
            parsed[norm_key] = value.strip()
    return parsed or None


def _normalize_payload_dict(data: dict[str, Any]) -> dict[str, Any]:
    lowered: dict[str, Any] = {}
    for key, value in data.items():
        unfolded_key = re.sub(r"[\r\n]+", "", str(key))
        norm_key = re.sub(r"[\s-]+", "_", unfolded_key.strip().lower()).strip("_")
        if norm_key:
            lowered[norm_key] = value
    code_raw = _clean_identifier(
        lowered.get("code") or lowered.get("redeem_code") or lowered.get("voucher_code")
    )
    order_raw = _clean_identifier(
        lowered.get("upstream_order_code")
        or lowered.get("order_code")
        or lowered.get("order_id")
        or lowered.get("upstream_order_id")
    )
    status_raw = _clean_status_value(lowered.get("status") or lowered.get("state"))
    note_raw = _clean_placeholder(lowered.get("note") or lowered.get("summary") or lowered.get("message"))
    hint_raw = _clean_placeholder(lowered.get("buyer_hint") or lowered.get("buyer_action_hint"))
    error_raw = _clean_identifier(lowered.get("error_code"))
    event_raw = _clean_identifier(lowered.get("event_id"))
    return {
        "code": code_raw.upper() if code_raw else None,
        "status": status_raw.lower() if status_raw else None,
        "upstream_order_code": order_raw[:100] if order_raw else None,
        "cost_usd": _parse_cost_optional(lowered.get("cost_usd") or lowered.get("cost") or lowered.get("amount_usd")),
        "pm_sent": _parse_bool_optional(lowered.get("pm_sent")),
        "note": clean_summary_text(note_raw, max_len=300),
        "buyer_hint": clean_summary_text(hint_raw, max_len=300),
        "error_code": error_raw.upper()[:64] if error_raw else None,
        "event_id": event_raw[:200] if event_raw else None,
    }


def parse_dot_reply(
    *,
    from_header: str,
    subject: str,
    body: str,
    message_id: str = "",
    in_reply_to: str = "",
    references: str = "",
    allowed_senders: set[str],
) -> DotParsedReply:
    _, raw_sender = parseaddr(from_header or "")
    sender_email = raw_sender.strip().lower()
    allowed = {addr.strip().lower() for addr in allowed_senders if addr and addr.strip()}
    reply_msg_ids = _extract_message_ids(message_id)
    reply_msg_id = reply_msg_ids[0] if reply_msg_ids else (message_id or "").strip().lower()
    thread_ids = _extract_message_ids(in_reply_to, references)

    if not sender_email or not allowed or sender_email not in allowed:
        return DotParsedReply(
            ignored=True,
            ignore_reason="sender_not_allowed",
            sender_email=sender_email,
            reply_message_id=reply_msg_id,
            in_reply_to_ids=thread_ids,
        )

    subject_text = str(subject or "")
    body_text = str(body or "")
    unquoted = _strip_quoted_reply(body_text)
    search_text = unquoted

    subject_match = _DOT_SUBJECT_CODE_RE.search(subject_text)
    subject_code = subject_match.group(1).upper() if subject_match else None

    structured_payload: Optional[dict[str, Any]] = None
    parse_mode = "ignored"

    block_match = _RESULT_BLOCK_RE.search(search_text)
    if block_match:
        parsed_block = _parse_kv_or_json_block(block_match.group(1))
        if parsed_block:
            structured_payload = _normalize_payload_dict(parsed_block)
            parse_mode = "structured_block"

    if structured_payload is None:
        fence_match = _JSON_FENCE_RE.search(search_text)
        if fence_match:
            parsed_fence = _parse_kv_or_json_block(fence_match.group(1))
            if parsed_fence:
                structured_payload = _normalize_payload_dict(parsed_fence)
                parse_mode = "json_fence"

    if _DOT_TEST_SUBJECT_RE.search(subject_text) or (
        structured_payload and structured_payload.get("status") == "test_ok"
    ):
        return DotParsedReply(
            ignored=True,
            ignore_reason="test_reply",
            is_test_reply=True,
            sender_email=sender_email,
            status="test_ok",
            note=(structured_payload or {}).get("note") or clean_summary_text(search_text, max_len=200),
            reply_message_id=reply_msg_id,
            in_reply_to_ids=thread_ids,
            parse_mode=parse_mode if parse_mode != "ignored" else "plain_text_fallback",
        )

    if not search_text.strip():
        return DotParsedReply(
            ignored=True,
            ignore_reason="empty_reply",
            sender_email=sender_email,
            subject_code=subject_code,
            reply_message_id=reply_msg_id,
            in_reply_to_ids=thread_ids,
            parse_mode="ignored",
        )

    fallback_event_hash = hashlib.sha256(
        f"{sender_email}|{subject_text}|{search_text[:200]}".encode("utf-8", errors="ignore")
    ).hexdigest()[:16]

    if structured_payload is not None:
        body_code = structured_payload.get("code")
        if body_code and subject_code and body_code != subject_code:
            return DotParsedReply(
                ignored=True,
                ignore_reason="subject_body_code_mismatch",
                sender_email=sender_email,
                code=body_code,
                subject_code=subject_code,
                reply_message_id=reply_msg_id,
                in_reply_to_ids=thread_ids,
                parse_mode=parse_mode,
            )
        resolved_code = body_code or subject_code
        raw_status = structured_payload.get("status")
        if not raw_status:
            raw_status = "pm_sent" if structured_payload.get("pm_sent") else "processing"
        if normalize_dot_status(raw_status, pm_sent=structured_payload.get("pm_sent")) is None:
            return DotParsedReply(
                ignored=True,
                ignore_reason="unsupported_status",
                sender_email=sender_email,
                code=resolved_code,
                subject_code=subject_code,
                status=raw_status,
                reply_message_id=reply_msg_id,
                in_reply_to_ids=thread_ids,
                parse_mode=parse_mode,
            )
        if not resolved_code and not thread_ids:
            return DotParsedReply(
                ignored=True,
                ignore_reason="missing_order_reference",
                sender_email=sender_email,
                reply_message_id=reply_msg_id,
                in_reply_to_ids=thread_ids,
                parse_mode=parse_mode,
            )
        event_id = structured_payload.get("event_id") or reply_msg_id or f"imap:{fallback_event_hash}"
        return DotParsedReply(
            ignored=False,
            sender_email=sender_email,
            code=resolved_code,
            subject_code=subject_code,
            status=raw_status,
            upstream_order_code=structured_payload.get("upstream_order_code"),
            cost_usd=structured_payload.get("cost_usd"),
            pm_sent=structured_payload.get("pm_sent"),
            note=structured_payload.get("note"),
            buyer_hint=structured_payload.get("buyer_hint"),
            error_code=structured_payload.get("error_code"),
            event_id=event_id,
            reply_message_id=reply_msg_id,
            in_reply_to_ids=thread_ids,
            parse_mode=parse_mode,
        )

    body_code_match = _DOT_SUBJECT_CODE_RE.search(search_text)
    body_code = body_code_match.group(1).upper() if body_code_match else None
    if body_code and subject_code and body_code != subject_code:
        return DotParsedReply(
            ignored=True,
            ignore_reason="subject_body_code_mismatch",
            sender_email=sender_email,
            code=body_code,
            subject_code=subject_code,
            reply_message_id=reply_msg_id,
            in_reply_to_ids=thread_ids,
            parse_mode="plain_text_fallback",
        )
    resolved_code = body_code or subject_code
    order_match = _UPSTREAM_ORDER_CODE_RE.search(search_text)
    upstream_order_code = order_match.group(1).upper() if order_match else None
    if not resolved_code and not thread_ids:
        return DotParsedReply(
            ignored=True,
            ignore_reason="unrecognized_reply",
            sender_email=sender_email,
            reply_message_id=reply_msg_id,
            in_reply_to_ids=thread_ids,
            parse_mode="ignored",
        )
    return DotParsedReply(
        ignored=False,
        sender_email=sender_email,
        code=resolved_code,
        subject_code=subject_code,
        status="processing",
        upstream_order_code=upstream_order_code,
        note=clean_summary_text(search_text, max_len=300),
        event_id=reply_msg_id or f"imap:{fallback_event_hash}",
        reply_message_id=reply_msg_id,
        in_reply_to_ids=thread_ids,
        parse_mode="plain_text_fallback",
    )


def resolve_dot_imap_config(settings: Settings) -> dict[str, Any]:
    explicit_host = (settings.dot_imap_host or "").strip()
    smtp_host = (settings.smtp_host or "").strip().lower()
    host = explicit_host or ("imap.qq.com" if smtp_host == "smtp.qq.com" else "")
    port = int(settings.dot_imap_port or 993)
    username = (settings.dot_imap_username or settings.smtp_username or "").strip()
    password = (settings.dot_imap_password or settings.smtp_password or "").strip()
    folder = (settings.dot_imap_folder or "INBOX").strip() or "INBOX"
    return {
        "host": host,
        "port": port,
        "username": username,
        "password": password,
        "folder": folder,
        "is_configured": bool(host and username and password),
    }


def _decode_mime_header(raw: Optional[str]) -> str:
    if not raw:
        return ""
    try:
        return str(make_header(decode_header(raw)))
    except Exception:
        return str(raw)


def _decode_payload_bytes(payload: bytes, charset: Optional[str]) -> str:
    candidates = [charset] if charset else []
    candidates.extend(["utf-8", "gb18030", "latin-1"])
    for enc in candidates:
        if not enc:
            continue
        try:
            return payload.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return payload.decode("utf-8", errors="replace")


def _extract_email_body(msg: Message) -> str:
    plain_parts: list[str] = []
    html_parts: list[str] = []
    if msg.is_multipart():
        for part in msg.walk():
            disposition = str(part.get("Content-Disposition") or "").lower()
            if "attachment" in disposition:
                continue
            ctype = (part.get_content_type() or "").lower()
            if ctype not in {"text/plain", "text/html"}:
                continue
            payload = part.get_payload(decode=True)
            if payload is None:
                continue
            decoded = _decode_payload_bytes(payload, part.get_content_charset())
            if ctype == "text/plain":
                plain_parts.append(decoded)
            else:
                html_parts.append(decoded)
    else:
        payload = msg.get_payload(decode=True)
        if payload is not None:
            decoded = _decode_payload_bytes(payload, msg.get_content_charset())
            if (msg.get_content_type() or "").lower() == "text/html":
                html_parts.append(decoded)
            else:
                plain_parts.append(decoded)
    if plain_parts:
        return "\n".join(plain_parts)
    if html_parts:
        raw_html = "\n".join(html_parts)
        text = re.sub(r"(?i)<br\s*/?>", "\n", raw_html)
        text = re.sub(r"(?i)</p\s*>", "\n", text)
        return html.unescape(_HTML_TAG_RE.sub("", text))
    return ""


class ImapMailClient:
    def __init__(
        self,
        *,
        host: str = "",
        port: int = 993,
        username: str = "",
        password: str = "",
        folder: str = "INBOX",
        timeout: float = 20.0,
        unmatched_cooldown_seconds: float = 300.0,
    ):
        self.host = (host or "").strip()
        self.port = int(port or 993)
        self.username = (username or "").strip()
        self.password = (password or "").strip()
        self.folder = (folder or "INBOX").strip() or "INBOX"
        self.timeout = float(timeout)
        self.unmatched_cooldown_seconds = max(0.0, float(unmatched_cooldown_seconds))
        self._conn: Optional[imaplib.IMAP4_SSL] = None
        self._lock = threading.RLock()
        self._unmatched_cooldowns: dict[str, float] = {}

    @classmethod
    def from_settings(cls, settings: Settings) -> "ImapMailClient":
        cfg = resolve_dot_imap_config(settings)
        return cls(
            host=cfg["host"],
            port=cfg["port"],
            username=cfg["username"],
            password=cfg["password"],
            folder=cfg["folder"],
        )

    @property
    def is_configured(self) -> bool:
        return bool(self.host and self.username and self.password)

    @staticmethod
    def _close_client(client: Any) -> None:
        if client is None:
            return
        try:
            client.logout()
        except Exception:
            pass
        try:
            if hasattr(client, "shutdown"):
                client.shutdown()
        except Exception:
            pass
        try:
            sock = getattr(client, "sock", None)
            if sock is not None:
                sock.close()
        except Exception:
            pass

    @staticmethod
    def _extract_fetch_bytes(fetch_data: Any) -> Optional[bytes]:
        if not fetch_data:
            return None
        for part in fetch_data:
            if isinstance(part, tuple) and len(part) >= 2 and isinstance(part[1], (bytes, bytearray)):
                return bytes(part[1])
        return None

    @staticmethod
    def _uid_sort_key(uid: str) -> tuple[int, str]:
        return (int(uid), uid) if uid.isdigit() else (0, uid)

    def _connect(self) -> imaplib.IMAP4_SSL:
        if not self.is_configured:
            raise RuntimeError("IMAP is not configured")
        client = imaplib.IMAP4_SSL(self.host, self.port, timeout=self.timeout)
        try:
            client.login(self.username, self.password)
            status, _ = client.select(self.folder)
            if status != "OK":
                raise RuntimeError(f"Failed to select IMAP folder {self.folder}")
        except Exception:
            self._close_client(client)
            raise
        return client

    def _get_or_connect(self) -> imaplib.IMAP4_SSL:
        if self._conn is not None and isinstance(self._conn, imaplib.IMAP4_SSL):
            try:
                noop_fn = getattr(self._conn, "noop", None)
                noop_ok = True
                if callable(noop_fn):
                    noop_typ, _ = noop_fn()
                    noop_ok = noop_typ == "OK"
                if noop_ok:
                    sel_typ, _ = self._conn.select(self.folder)
                    if sel_typ == "OK":
                        return self._conn
            except (imaplib.IMAP4.error, OSError):
                pass
            self._close_client(self._conn)
            self._conn = None
        elif self._conn is not None:
            self._close_client(self._conn)
            self._conn = None
        self._conn = self._connect()
        return self._conn

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._close_client(self._conn)
                self._conn = None

    def _prune_cooldowns(self, now: Optional[float] = None) -> None:
        current = time.monotonic() if now is None else now
        expired = [uid for uid, until in self._unmatched_cooldowns.items() if until <= current]
        for uid in expired:
            self._unmatched_cooldowns.pop(uid, None)

    def mark_unmatched(self, uid: str, *, cooldown_seconds: Optional[float] = None) -> None:
        uid_str = str(uid or "").strip()
        if not uid_str:
            return
        ttl = self.unmatched_cooldown_seconds if cooldown_seconds is None else max(0.0, float(cooldown_seconds))
        if ttl <= 0:
            return
        with self._lock:
            now = time.monotonic()
            self._prune_cooldowns(now)
            self._unmatched_cooldowns[uid_str] = now + ttl

    def clear_unmatched(self, uid: str) -> None:
        uid_str = str(uid or "").strip()
        if not uid_str:
            return
        with self._lock:
            self._unmatched_cooldowns.pop(uid_str, None)

    def is_uid_in_cooldown(self, uid: str) -> bool:
        uid_str = str(uid or "").strip()
        if not uid_str:
            return False
        with self._lock:
            now = time.monotonic()
            until = self._unmatched_cooldowns.get(uid_str)
            if until is None:
                return False
            if until <= now:
                self._unmatched_cooldowns.pop(uid_str, None)
                return False
            return True

    def _fetch_recent_replies_with_client(
        self,
        client: imaplib.IMAP4_SSL,
        normalized_allowed: list[str],
        allowed_set: set[str],
        since_days: int,
        max_items: int,
    ) -> list[RawDotMail]:
        since_dt = datetime.now(timezone.utc) - timedelta(days=max(1, int(since_days)))
        since_criteria = f"{since_dt.day:02d}-{_IMAP_MONTHS[since_dt.month]}-{since_dt.year}"
        uid_set: set[str] = set()
        from_search_ok = True
        for sender in normalized_allowed:
            if any(ch in sender for ch in ('"', "\\", "\r", "\n")):
                from_search_ok = False
                break
            try:
                typ, data = client.uid(
                    "SEARCH",
                    None,
                    "UNSEEN",
                    "SINCE",
                    since_criteria,
                    "FROM",
                    f'"{sender}"',
                )
            except Exception:
                from_search_ok = False
                break
            if typ != "OK":
                from_search_ok = False
                break
            if data and data[0]:
                for raw_uid in data[0].split():
                    uid_str = raw_uid.decode("ascii", errors="ignore").strip()
                    if uid_str:
                        uid_set.add(uid_str)

        if from_search_ok:
            eligible_uids = [u for u in sorted(uid_set, key=self._uid_sort_key) if not self.is_uid_in_cooldown(u)]
            selected_uids = eligible_uids[-max_items:]
        else:
            typ, data = client.uid("SEARCH", None, "UNSEEN", "SINCE", since_criteria)
            if typ != "OK" or not data or not data[0]:
                return []
            all_uids = sorted(
                {
                    uid_str
                    for raw_uid in data[0].split()
                    for uid_str in [raw_uid.decode("ascii", errors="ignore").strip()]
                    if uid_str and not self.is_uid_in_cooldown(uid_str)
                },
                key=self._uid_sort_key,
            )
            matched_uids: list[str] = []
            for uid_str in reversed(all_uids):
                hdr_typ, hdr_data = client.uid("FETCH", uid_str, "(BODY.PEEK[HEADER.FIELDS (FROM)])")
                if hdr_typ != "OK" or not hdr_data:
                    continue
                hdr_bytes = self._extract_fetch_bytes(hdr_data)
                if not hdr_bytes:
                    continue
                hdr_msg = email.message_from_bytes(hdr_bytes)
                from_addr = parseaddr(_decode_mime_header(hdr_msg.get("From")))[1].strip().lower()
                if from_addr in allowed_set:
                    matched_uids.append(uid_str)
                    if len(matched_uids) >= max_items:
                        break
            selected_uids = list(reversed(matched_uids))

        results: list[RawDotMail] = []
        for uid_str in selected_uids:
            if not uid_str or self.is_uid_in_cooldown(uid_str):
                continue
            fetch_typ, fetch_data = client.uid("FETCH", uid_str, "(BODY.PEEK[])")
            if fetch_typ != "OK" or not fetch_data:
                continue
            raw_bytes = self._extract_fetch_bytes(fetch_data)
            if not raw_bytes:
                continue
            msg = email.message_from_bytes(raw_bytes)
            results.append(
                RawDotMail(
                    uid=uid_str,
                    from_header=_decode_mime_header(msg.get("From")),
                    subject=_decode_mime_header(msg.get("Subject")),
                    body=_extract_email_body(msg),
                    message_id=str(msg.get("Message-ID") or "").strip(),
                    in_reply_to=str(msg.get("In-Reply-To") or "").strip(),
                    references=str(msg.get("References") or "").strip(),
                    received_at=str(msg.get("Date") or "").strip(),
                )
            )
        return results

    def fetch_recent_replies(
        self,
        allowed_senders: set[str],
        since_days: int = 3,
        limit: int = 30,
    ) -> list[RawDotMail]:
        normalized_allowed = sorted(
            {
                parsed_addr
                for raw in (allowed_senders or set())
                for parsed_addr in [parseaddr(str(raw or ""))[1].strip().lower()]
                if parsed_addr
            }
        )
        if not normalized_allowed:
            return []
        allowed_set = set(normalized_allowed)
        max_items = max(1, int(limit))
        with self._lock:
            last_exc: Optional[Exception] = None
            for attempt in range(2):
                client = self._get_or_connect()
                try:
                    return self._fetch_recent_replies_with_client(
                        client,
                        normalized_allowed,
                        allowed_set,
                        since_days,
                        max_items,
                    )
                except (imaplib.IMAP4.error, OSError) as exc:
                    last_exc = exc
                    self._close_client(self._conn)
                    self._conn = None
                    if attempt == 1:
                        raise
            if last_exc is not None:
                raise last_exc
            return []

    def mark_seen(self, uid: str) -> None:
        uid_str = str(uid or "").strip()
        if not uid_str:
            return
        with self._lock:
            self._unmatched_cooldowns.pop(uid_str, None)
            for attempt in range(2):
                client = self._get_or_connect()
                try:
                    client.uid("STORE", uid_str, "+FLAGS", r"(\Seen)")
                    return
                except (imaplib.IMAP4.error, OSError):
                    self._close_client(self._conn)
                    self._conn = None
                    if attempt == 1:
                        raise


class DryRunImapMailClient:
    def __init__(self, *, configured: bool = True, unmatched_cooldown_seconds: float = 300.0):
        self._configured = configured
        self.inbox: list[RawDotMail] = []
        self.seen_uids: set[str] = set()
        self._seq = 0
        self.unmatched_cooldown_seconds = max(0.0, float(unmatched_cooldown_seconds))
        self._unmatched_cooldowns: dict[str, float] = {}

    @property
    def is_configured(self) -> bool:
        return self._configured

    def close(self) -> None:
        return None

    def mark_unmatched(self, uid: str, *, cooldown_seconds: Optional[float] = None) -> None:
        uid_str = str(uid or "").strip()
        if not uid_str:
            return
        ttl = self.unmatched_cooldown_seconds if cooldown_seconds is None else max(0.0, float(cooldown_seconds))
        if ttl > 0:
            self._unmatched_cooldowns[uid_str] = time.monotonic() + ttl

    def clear_unmatched(self, uid: str) -> None:
        if uid:
            self._unmatched_cooldowns.pop(str(uid), None)

    def is_uid_in_cooldown(self, uid: str) -> bool:
        uid_str = str(uid or "").strip()
        until = self._unmatched_cooldowns.get(uid_str)
        if until is None:
            return False
        if until <= time.monotonic():
            self._unmatched_cooldowns.pop(uid_str, None)
            return False
        return True

    def push_reply(
        self,
        *,
        from_header: str,
        subject: str,
        body: str,
        message_id: str = "",
        in_reply_to: str = "",
        references: str = "",
        uid: Optional[str] = None,
    ) -> RawDotMail:
        self._seq += 1
        resolved_uid = uid or str(self._seq)
        mail = RawDotMail(
            uid=resolved_uid,
            from_header=from_header,
            subject=subject,
            body=body,
            message_id=message_id or f"<dry-dot-reply-{resolved_uid}@example.com>",
            in_reply_to=in_reply_to,
            references=references,
            received_at=datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        )
        self.inbox.append(mail)
        return mail

    def fetch_recent_replies(
        self,
        allowed_senders: set[str],
        since_days: int = 3,
        limit: int = 30,
    ) -> list[RawDotMail]:
        del allowed_senders, since_days
        unseen = [
            mail
            for mail in self.inbox
            if mail.uid not in self.seen_uids and not self.is_uid_in_cooldown(mail.uid)
        ]
        return unseen[-max(1, int(limit)) :]

    def mark_seen(self, uid: str) -> None:
        if uid:
            uid_str = str(uid)
            self.seen_uids.add(uid_str)
            self._unmatched_cooldowns.pop(uid_str, None)


_BLOCKED_STATUS_API_NETWORKS = (
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("100.64.0.0/10"),
)
_TUN_FAKE_IP_NETWORK = ipaddress.ip_network("198.18.0.0/15")


def _is_forbidden_status_api_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        return _is_forbidden_status_api_ip(ip_obj.ipv4_mapped)
    if (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
        or ip_obj.is_multicast
    ):
        return True
    for net in _BLOCKED_STATUS_API_NETWORKS:
        if ip_obj.version == net.version and ip_obj in net:
            return True
    return False


def validate_status_api_url(url_template: str, *, fail_closed_on_dns_error: bool = False) -> bool:
    raw = (url_template or "").strip()
    if not raw or any(ch.isspace() for ch in raw):
        return False
    probe = raw.replace("{order_code}", "ORDER123").replace("{code}", "U20E-TEST-0001")
    try:
        parsed = urlparse(probe)
    except ValueError:
        return False
    if parsed.scheme.lower() not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host or host.isdigit():
        return False
    if (
        host == "localhost"
        or host.endswith(".localhost")
        or host.endswith(".local")
        or host.endswith(".internal")
    ):
        return False
    ip_candidate = host.strip("[]").split("%", 1)[0]
    try:
        ip_obj = ipaddress.ip_address(ip_candidate)
    except ValueError:
        ip_obj = None
    if ip_obj is not None and _is_forbidden_status_api_ip(ip_obj):
        return False
    if ip_obj is None:
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
        try:
            addr_infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError:
            if fail_closed_on_dns_error:
                return False
            addr_infos = []
        for info in addr_infos:
            sockaddr = info[4]
            if not sockaddr:
                continue
            resolved_host = str(sockaddr[0]).split("%", 1)[0]
            try:
                resolved_ip = ipaddress.ip_address(resolved_host)
            except ValueError:
                continue
            if resolved_ip.version == 4 and resolved_ip in _TUN_FAKE_IP_NETWORK:
                continue
            if _is_forbidden_status_api_ip(resolved_ip):
                return False
    return True


class DotOrderStatusClient:
    def __init__(
        self,
        url_template: str,
        token: str = "",
        *,
        timeout: float = 15.0,
        transport: Optional[httpx.BaseTransport] = None,
    ):
        self.url_template = (url_template or "").strip()
        self.token = (token or "").strip()
        self.timeout = float(timeout)
        self._transport = transport

    @property
    def is_configured(self) -> bool:
        return validate_status_api_url(
            self.url_template,
            fail_closed_on_dns_error=(self._transport is None),
        )

    def build_url(self, order_code: str, redeem_code: str = "") -> str:
        raw = self.url_template
        if not raw or any(ch.isspace() for ch in raw):
            raise ValueError("Invalid dot status API URL")
        encoded_order = quote(str(order_code or "").strip(), safe="")
        encoded_code = quote(str(redeem_code or "").strip(), safe="")
        url = raw.replace("{order_code}", encoded_order).replace("{code}", encoded_code)
        if not validate_status_api_url(
            url,
            fail_closed_on_dns_error=(self._transport is None),
        ):
            raise ValueError("Resolved dot status API URL failed validation")
        return url

    def get_order_status(self, order_code: str, redeem_code: str = "") -> dict[str, Any]:
        url = self.build_url(order_code, redeem_code)
        headers: dict[str, str] = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            with httpx.Client(
                timeout=self.timeout,
                follow_redirects=False,
                transport=self._transport,
            ) as client:
                response = client.get(url, headers=headers)
        except httpx.TimeoutException as exc:
            raise UpstreamTimeout(f"dot status api timeout: {exc}") from exc
        except httpx.HTTPError as exc:
            raise UpstreamError(503, f"dot status api network error: {exc}") from exc

        if 300 <= response.status_code < 400:
            raise UpstreamError(
                response.status_code,
                f"dot status api redirect rejected HTTP {response.status_code}",
            )
        if response.status_code >= 400:
            raise UpstreamError(
                response.status_code,
                f"dot status api HTTP {response.status_code}",
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise UpstreamError(502, "dot status api returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise UpstreamError(502, "dot status api returned non-object JSON")

        order_obj = payload.get("order") if isinstance(payload.get("order"), dict) else {}
        data_obj = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        data_order = data_obj.get("order") if isinstance(data_obj.get("order"), dict) else {}

        raw_status = (
            payload.get("status")
            or order_obj.get("status")
            or data_obj.get("status")
            or data_order.get("status")
            or ""
        )
        payment_obj = (
            payload.get("payment")
            if isinstance(payload.get("payment"), dict)
            else (
                order_obj.get("payment")
                if isinstance(order_obj.get("payment"), dict)
                else (data_obj.get("payment") if isinstance(data_obj.get("payment"), dict) else {})
            )
        )
        cost_usd = _parse_cost_optional(
            payload.get("cost_usd")
            or payload.get("amount_usd")
            or order_obj.get("cost_usd")
            or data_obj.get("cost_usd")
            or payment_obj.get("amountUsd")
            or payment_obj.get("amount_usd")
        )
        note = clean_summary_text(
            payload.get("note")
            or payload.get("message")
            or order_obj.get("note")
            or data_obj.get("note"),
            max_len=300,
        )
        buyer_hint = clean_summary_text(
            payload.get("buyer_hint") or order_obj.get("buyer_hint") or data_obj.get("buyer_hint"),
            max_len=300,
        )
        error_code = _clean_placeholder(
            payload.get("error_code") or order_obj.get("error_code") or data_obj.get("error_code")
        )
        return {
            "status": str(raw_status).strip().lower(),
            "cost_usd": cost_usd,
            "note": note,
            "buyer_hint": buyer_hint,
            "error_code": error_code.upper()[:64] if error_code else None,
        }


def build_public_dot_progress(
    row: dict[str, Any],
    dot_state: Optional[dict[str, Any]] = None,
    *,
    is_exclusive: bool = True,
    delivery_on_hold: bool = False,
) -> dict[str, Optional[str]]:
    empty: dict[str, Optional[str]] = {
        "progress_stage": None,
        "progress_label": None,
        "progress_hint": None,
        "progress_updated_at": None,
        "action_reason": None,
    }
    if not is_exclusive or delivery_on_hold:
        return empty
    status = str(row.get("status") or "").strip().lower()
    if status in {"", "unused", "revoked"}:
        return empty

    state = dot_state if isinstance(dot_state, dict) else parse_dot_state(row.get("dot_fulfillment_json"))
    if state.get("provider") == "canboso" or state.get("switched_from_dot"):
        state = {}
    dot_stage = str(state.get("stage") or "").strip().lower()
    updated_at = (
        state.get("last_updated_at")
        or state.get("api_last_checked_at")
        or state.get("last_reply_at")
        or state.get("last_webhook_at")
        or state.get("last_dispatched_at")
        or row.get("last_polled_at")
        or row.get("completed_at")
        or row.get("submitted_at")
        or row.get("updated_at")
    )

    if status == "completed":
        return {
            "progress_stage": "completed",
            "progress_label": "已进组生效",
            "progress_hint": None,
            "progress_updated_at": row.get("completed_at") or updated_at,
            "action_reason": None,
        }
    if status == "purchasing":
        return {
            "progress_stage": "submitted",
            "progress_label": "已提交请求，正在安排开通",
            "progress_hint": None,
            "progress_updated_at": row.get("submitted_at") or row.get("updated_at"),
            "action_reason": None,
        }
    if status == "delivered_pending_warranty":
        return {
            "progress_stage": "processing",
            "progress_label": "待完成管理员邮箱登记",
            "progress_hint": None,
            "progress_updated_at": row.get("updated_at"),
            "action_reason": None,
        }
    if status == "waiting_fulfillment":
        if dot_stage == "rechecking":
            stage = "processing"
            label = "已提交复核请求，正在核对最新状态"
        elif dot_stage == "dispatched":
            stage = "dispatched"
            label = "已提交开通请求，等待受理"
        elif dot_stage == "accepted":
            stage = "accepted"
            label = "已受理订单，正在核对家庭组邀请"
        elif dot_stage == "ordered":
            stage = "processing"
            label = "已受理订单，正在安排进组开通"
        elif dot_stage in {"pm_sent", "processing"}:
            stage = "processing"
            label = "已提交开通核验，正在进组生效中"
        elif row.get("upstream_order_code"):
            stage = "processing"
            label = "排队进组开通中"
        else:
            stage = "submitted"
            label = "已提交，排队处理中"
        return {
            "progress_stage": stage,
            "progress_label": label,
            "progress_hint": sanitize_buyer_hint(state.get("buyer_action_hint")),
            "progress_updated_at": updated_at,
            "action_reason": None,
        }
    if status == "needs_manual_review":
        err_code = str(
            row.get("last_error_code")
            or state.get("error_code")
            or state.get("last_error_code")
            or ""
        ).strip().upper()
        default_hint: Optional[str] = None
        action_reason: Optional[str] = None
        progress_stage = "manual_review"
        if err_code == "DOT_PAYMENT_PROFILE_OPEN":
            progress_stage = "action_required"
            action_reason = "payment_profile_open"
            label = "请先关闭 Google 付款资料"
            default_hint = _DEFAULT_PAYMENT_PROFILE_HINT
        elif err_code == "DOT_INVITE_MISSING":
            progress_stage = "action_required"
            action_reason = "invite_missing"
            label = "尚未检测到家庭组邀请"
            default_hint = _DEFAULT_INVITE_MISSING_HINT
        elif err_code == "DOT_BUYER_ACTION_REQUIRED":
            progress_stage = "action_required"
            action_reason = "buyer_action_required"
            label = "需要您补充配合操作"
            default_hint = _DEFAULT_BUYER_ACTION_HINT
        elif err_code == "FULFILLMENT_TIMEOUT":
            label = "排队超时，已转人工加急处理"
        else:
            label = "客服正在人工核对处理"
        hint = (
            sanitize_buyer_hint(state.get("buyer_action_hint"), fallback=default_hint)
            if progress_stage == "action_required"
            else None
        )
        return {
            "progress_stage": progress_stage,
            "progress_label": label,
            "progress_hint": hint,
            "progress_updated_at": updated_at,
            "action_reason": action_reason,
        }
    return empty
