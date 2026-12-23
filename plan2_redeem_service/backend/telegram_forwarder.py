from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, contextmanager
import getpass
import inspect
import logging
import math
import os
from pathlib import Path
import re
import tempfile
import threading
import time
from typing import Any, AsyncIterator, Callable, Coroutine, Iterable, Iterator, Optional

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None

from .db import now_iso


logger = logging.getLogger(__name__)

NUMERIC_PEER_RE = re.compile(r"^-?\d+\Z")
ERROR_PREFIX_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:Error|Exception|Warning):")
WEB_MIN_TIMEOUT_SECONDS = 30.0
WEB_DEFAULT_TIMEOUT_SECONDS = 45.0
_SEARCH_GLOBAL_CONTAINERS = (
    ".topbar-search-left-results-list",
    ".topbar-search-left-chatlist",
)
_SEARCH_LEGACY_CONTAINERS = (
    ".topbar-search-results",
    ".search-super-content-messages",
    ".search-group-messages",
)
_SEARCH_ALLOWED_CONTAINERS = frozenset(_SEARCH_GLOBAL_CONTAINERS + _SEARCH_LEGACY_CONTAINERS)
_SAFE_PLAYWRIGHT_LOG_CUES = (
    "intercepts pointer events",
    "not visible",
    "not enabled",
    "not stable",
    "timed out",
    "timeout",
    "detached",
    "target page",
    "closed",
)
_SENSITIVE_LOG_DOM_RE = re.compile(
    r"[<>@|]|----|M\.[A-Za-z0-9._+/=!*~$-]{20,}|\t|(?i:call\s+log:|\btext=|otpauth://)"
)

_BOT_ORDER_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])ORDER[A-Za-z0-9]{4,32}(?![A-Za-z0-9])", re.IGNORECASE)
_BOT_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_BOT_FIND_SUMMARY_RE = re.compile(
    r"(?:找到\s*\d+\s*个与.+相关的订单|found\s+\d+\s+(?:matching\s+)?orders?)",
    re.IGNORECASE,
)
_BOT_COPY_LINE_RE = re.compile(r"^(?:copy|copied|复制|已复制)$", re.IGNORECASE)
_BOT_COPY_PREFIX_RE = re.compile(r"^(?:copy|copied|复制|已复制)(?:\s+|[:：]\s*)", re.IGNORECASE)
_BOT_INLINE_SPLIT_RE = re.compile(
    r"(?:您的账号|账号信息|账号如下|交付内容|your\s+account|account)\s*[:：]\s*",
    re.IGNORECASE,
)
_BOT_COMPLETION_CUES = (
    "已完成",
    "您的账号",
    "账号信息",
    "账号如下",
    "发货完成",
    "交付完成",
    "已交付",
    "completed",
    "delivered",
    "your account",
    "account:",
)
_BOT_REJECT_CUES = (
    "已受理",
    "正在等待处理",
    "等待处理",
    "排队中",
    "处理中",
    "已取消",
    "已退款",
    "退款成功",
    "未找到",
    "不存在",
    "order received",
    "order pending",
    "order cancelled",
    "order canceled",
    "order refunded",
    "order failed",
)
_BOT_ENGLISH_REJECT_RE = re.compile(
    r"\b(?:order\s+received|pending|processing|cancelled|canceled|refunded|failed)\b",
    re.IGNORECASE,
)
_BOT_MENU_NOISE_CUES = (
    "欢迎使用",
    "主菜单",
    "请选择",
    "可用命令",
    "/start",
    "/help",
    "/find",
    "/orders",
    "查询余额",
    "联系客服",
    "welcome to",
    "main menu",
)
_BOT_CREDENTIAL_HINTS = (
    "账号",
    "邮箱",
    "密码",
    "密钥",
    "激活码",
    "兑换码",
    "卡密",
    "password",
    "email",
    "token",
    "api key",
    "sk-",
    "2fa",
    "totp",
)
_BOT_ADVISORY_CUES = (
    "请勿",
    "切勿",
    "不要修改",
    "勿改",
    "不要泄露",
    "请妥善保管",
    "质保说明",
    "售后说明",
    "使用说明",
    "使用教程",
    "操作教程",
    "注意事项",
    "温馨提示",
    "do not change",
    "don't change",
    "do not share",
    "don't share",
    "tutorial",
    "instructions",
)
_BOT_ADVISORY_PREFIX_RE = re.compile(
    r"^(?:温馨提示|重要提示|注意事项|提示|注意|说明|教程|帮助|guide|tip|tips|note|warning|notice|docs?)\s*[:：]",
    re.IGNORECASE,
)
_BOT_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_BOT_DOC_URL_RE = re.compile(
    r"https?://(?:docs|help|support|wiki|guide|faq)\.",
    re.IGNORECASE,
)
_BOT_CLAIM_URL_RE = re.compile(
    r"https?://\S*(?:/(?:r|redeem|invite|claim|activate|gift|join|login|auth)/|\b(?:redeem|invite|claim|token)=)\S*",
    re.IGNORECASE,
)
_BOT_SECRET_TOKEN_RE = re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b")
_BOT_CREDENTIAL_KV_RE = re.compile(
    r"^\s*(?:[-•*]\s*)?(账号邮箱|登录邮箱|登录账号|账号|邮箱|登录密码|密码|2fa\s*密钥|2fa|totp|密钥|激活码|兑换码|卡密|account|email|username|user|password|pass|pwd|secret|token|api[\s_-]*key|redeem[\s_-]*code|license)\s*[:：=]\s*(\S.+?)\s*$",
    re.IGNORECASE,
)
_BOT_STRONG_KV_SECRET_KEYS = (
    "密码",
    "密钥",
    "2fa",
    "totp",
    "激活码",
    "兑换码",
    "卡密",
    "password",
    "pass",
    "pwd",
    "secret",
    "token",
    "api",
    "redeem",
    "license",
)
_BOT_ASCII_TOKEN_RE = re.compile(r"[A-Za-z0-9_@.+*/=-]{4,}")
_BOT_CJK_PROSE_RE = re.compile(r"[\u4e00-\u9fff]{4,}")


def _is_advisory_or_guide_line(line: str) -> bool:
    stripped = str(line or "").strip()
    if not stripped:
        return True
    low = stripped.lower()
    if any(cue in low for cue in _BOT_ADVISORY_CUES):
        return True
    if _BOT_DOC_URL_RE.search(stripped):
        return True
    if _BOT_ADVISORY_PREFIX_RE.match(stripped):
        if (
            not _BOT_EMAIL_RE.search(stripped)
            and not _BOT_SECRET_TOKEN_RE.search(stripped)
            and not any(delim in stripped for delim in ("|", "----", "\t"))
        ):
            return True
    return False


def _is_advisory_or_guide_text(text: str) -> bool:
    lines = [line.strip() for line in str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n") if line.strip()]
    if not lines:
        return True
    return all(_is_advisory_or_guide_line(line) for line in lines)


def _has_strong_credential_kv(text: str) -> bool:
    kv_count = 0
    has_secret_kv = False
    for raw_line in str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw_line.strip()
        if not line or _is_advisory_or_guide_line(line):
            continue
        match = _BOT_CREDENTIAL_KV_RE.match(line)
        if not match:
            continue
        key = match.group(1).strip().lower()
        val = match.group(2).strip()
        if not val or _BOT_DOC_URL_RE.search(val):
            continue
        if not _BOT_ASCII_TOKEN_RE.search(val):
            continue
        if _BOT_CJK_PROSE_RE.search(val) and not _BOT_EMAIL_RE.search(val):
            continue
        kv_count += 1
        if any(k in key for k in _BOT_STRONG_KV_SECRET_KEYS):
            has_secret_kv = True
    return kv_count >= 2 or (kv_count >= 1 and has_secret_kv)


_ORDER_NOTICE_RE = re.compile(r"正在处理.*订单|将为您交付|购买记录中查看订单")


def clean_bot_credential_text(raw: Any) -> str:
    text = str(raw or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return ""
    lines = [line.rstrip() for line in text.split("\n") if not _ORDER_NOTICE_RE.search(line)]
    while lines and (not lines[0].strip() or _BOT_COPY_LINE_RE.match(lines[0].strip())):
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return ""
    first_clean = _BOT_COPY_PREFIX_RE.sub("", lines[0].lstrip(), count=1).strip()
    if first_clean:
        lines[0] = first_clean
    elif len(lines) > 1:
        lines.pop(0)
        while lines and (not lines[0].strip() or _BOT_COPY_LINE_RE.match(lines[0].strip())):
            lines.pop(0)
    return "\n".join(lines).strip()


def _has_bot_reject_cue(text: str, *, allow_english_words: bool = True) -> bool:
    low = str(text or "").lower()
    if any(cue in low for cue in _BOT_REJECT_CUES):
        return True
    if allow_english_words and _BOT_ENGLISH_REJECT_RE.search(low):
        return True
    return False


def _looks_like_credential_payload(text: str, *, order_code: str = "", strong_only: bool = False) -> bool:
    cleaned = clean_bot_credential_text(text)
    if not cleaned or len(cleaned) > 2000:
        return False
    norm_order = str(order_code or "").strip().upper()
    if norm_order and cleaned.upper() == norm_order:
        return False
    if _BOT_ORDER_TOKEN_RE.search(cleaned):
        return False
    if _BOT_FIND_SUMMARY_RE.search(cleaned):
        return False
    low = cleaned.lower()
    if any(cue in low for cue in _BOT_MENU_NOISE_CUES):
        return False
    if _has_bot_reject_cue(cleaned, allow_english_words=False):
        return False
    if _BOT_EMAIL_RE.search(cleaned):
        return True
    for delim in ("|", "----", "\t"):
        if delim in cleaned:
            parts = [part.strip() for part in cleaned.split(delim) if part.strip()]
            if len(parts) >= 2 and sum(len(p) for p in parts) >= 8:
                return True
    if _BOT_SECRET_TOKEN_RE.search(cleaned):
        return True
    if _has_strong_credential_kv(cleaned):
        return True
    if strong_only:
        return False
    if _BOT_ENGLISH_REJECT_RE.search(low):
        return False
    if _is_advisory_or_guide_text(cleaned):
        return False
    if _BOT_CLAIM_URL_RE.search(cleaned) and not _BOT_DOC_URL_RE.search(cleaned):
        return True
    # A multiline order notice can mention an account without providing one.
    if any(hint in low for hint in _BOT_CREDENTIAL_HINTS):
        if len(cleaned) >= 8 and any(ch in cleaned for ch in (":", "：", "=", "|", "@", "/")):
            return True
    return False


def _extract_credential_from_code_blocks(
    code_blocks: Iterable[Any],
    full_text: str,
    *,
    order_code: str,
    strong_only: bool = False,
    is_anchor: bool = False,
) -> tuple[str, str]:
    norm_order = str(order_code or "").strip().upper()
    non_trivial_blocks: list[str] = []
    for block in code_blocks or ():
        cleaned = clean_bot_credential_text(block)
        if not cleaned:
            continue
        if norm_order and cleaned.upper() == norm_order:
            continue
        if is_anchor and _BOT_ORDER_TOKEN_RE.search(cleaned):
            continue
        non_trivial_blocks.append(cleaned)
    if not non_trivial_blocks:
        return "", ""

    block_source = "inline_code_block" if is_anchor else "code_block"
    if len(non_trivial_blocks) == 1:
        single = non_trivial_blocks[0]
        if _looks_like_credential_payload(single, order_code=norm_order, strong_only=strong_only):
            return single, block_source
        return "", ""

    if all(
        _looks_like_credential_payload(block, order_code=norm_order, strong_only=strong_only)
        for block in non_trivial_blocks
    ):
        return "\n".join(non_trivial_blocks), block_source

    if not is_anchor:
        cleaned_full = clean_bot_credential_text(full_text)
        if (
            cleaned_full
            and _has_strong_credential_kv(cleaned_full)
            and _looks_like_credential_payload(cleaned_full, order_code=norm_order, strong_only=strong_only)
        ):
            return cleaned_full, "message_text"
        joined = "\n".join(non_trivial_blocks)
        if _looks_like_credential_payload(joined, order_code=norm_order, strong_only=strong_only):
            return joined, block_source
        if cleaned_full and _looks_like_credential_payload(cleaned_full, order_code=norm_order, strong_only=strong_only):
            return cleaned_full, "message_text"
        return "", ""

    joined = "\n".join(non_trivial_blocks)
    if _looks_like_credential_payload(joined, order_code=norm_order, strong_only=strong_only):
        return joined, block_source
    return "", ""


def _extract_inline_credential_from_anchor(
    anchor_text: str,
    order_code: str,
    code_blocks: Iterable[Any],
    *,
    strong_only: bool = False,
) -> tuple[str, str]:
    order_re = re.compile(rf"(?<![A-Za-z0-9]){re.escape(order_code)}(?![A-Za-z0-9])", re.IGNORECASE)
    trailing_lines: list[str] = []
    saw_order = False
    for raw_line in anchor_text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        if order_re.search(line):
            saw_order = True
            continue
        if saw_order:
            low_line = line.lower()
            if any(cue in low_line for cue in _BOT_COMPLETION_CUES) and not _looks_like_credential_payload(
                line, order_code=order_code, strong_only=True
            ):
                continue
            if _is_advisory_or_guide_line(line):
                continue
            trailing_lines.append(line)

    norm_order = str(order_code or "").strip().upper()
    non_trivial_anchor_blocks = [
        cleaned
        for block in (code_blocks or ())
        if (cleaned := clean_bot_credential_text(block))
        and cleaned.upper() != norm_order
        and not _BOT_ORDER_TOKEN_RE.search(cleaned)
    ]
    if len(non_trivial_anchor_blocks) > 1 and trailing_lines:
        joined_trailing = clean_bot_credential_text("\n".join(trailing_lines))
        if (
            joined_trailing
            and _has_strong_credential_kv(joined_trailing)
            and all(block in joined_trailing for block in non_trivial_anchor_blocks)
            and _looks_like_credential_payload(joined_trailing, order_code=order_code, strong_only=strong_only)
        ):
            return joined_trailing, "inline"

    block_cred, block_source = _extract_credential_from_code_blocks(
        code_blocks,
        anchor_text,
        order_code=order_code,
        strong_only=strong_only,
        is_anchor=True,
    )
    if block_cred:
        return block_cred, block_source

    match = _BOT_INLINE_SPLIT_RE.search(anchor_text)
    if match:
        remainder = clean_bot_credential_text(anchor_text[match.end() :])
        if remainder and _looks_like_credential_payload(remainder, order_code=order_code, strong_only=strong_only):
            return remainder, "inline"

    if trailing_lines:
        joined = clean_bot_credential_text("\n".join(trailing_lines))
        if joined and _looks_like_credential_payload(joined, order_code=order_code, strong_only=strong_only):
            return joined, "inline"
    return "", ""


def extract_bot_order_delivery(
    messages: Iterable[dict[str, Any]],
    order_code: str,
) -> Optional[dict[str, Any]]:
    norm_order = str(order_code or "").strip().upper()
    if not norm_order:
        return None
    order_re = re.compile(rf"(?<![A-Za-z0-9]){re.escape(norm_order)}(?![A-Za-z0-9])", re.IGNORECASE)

    incoming_by_id: dict[int, dict[str, Any]] = {}
    for item in messages or ():
        if not isinstance(item, dict):
            continue
        if bool(item.get("is_out")):
            continue
        raw_id = item.get("id")
        try:
            mid = int(raw_id)
        except (TypeError, ValueError):
            continue
        if mid <= 0:
            continue
        raw_blocks = item.get("code_blocks") or []
        code_blocks = [str(b) for b in raw_blocks if str(b or "").strip()] if isinstance(raw_blocks, list) else []
        incoming_by_id[mid] = {
            "id": mid,
            "text": str(item.get("text") or ""),
            "code_blocks": code_blocks,
        }

    if not incoming_by_id:
        return None

    ordered = [incoming_by_id[mid] for mid in sorted(incoming_by_id)]
    anchor_indices = [
        idx for idx, msg in enumerate(ordered) if order_re.search(msg["text"])
    ]
    for idx in reversed(anchor_indices):
        anchor = ordered[idx]
        anchor_text = anchor["text"]
        anchor_mid = anchor["id"]
        if _BOT_FIND_SUMMARY_RE.search(anchor_text):
            continue
        other_orders = {
            tok.upper() for tok in _BOT_ORDER_TOKEN_RE.findall(anchor_text) if tok.upper() != norm_order
        }
        if other_orders:
            continue
        low_anchor = anchor_text.lower()
        has_completion = any(cue in low_anchor for cue in _BOT_COMPLETION_CUES)
        has_reject = _has_bot_reject_cue(anchor_text, allow_english_words=True)
        if has_reject and not has_completion:
            continue

        inline_cred, inline_source = _extract_inline_credential_from_anchor(
            anchor_text,
            norm_order,
            anchor["code_blocks"],
            strong_only=True,
        )
        if inline_cred:
            return {
                "order_code": norm_order,
                "credential_text": inline_cred,
                "order_message_id": anchor_mid,
                "delivery_message_id": anchor_mid,
                "source": inline_source,
            }

        if not has_completion:
            weak_inline, weak_source = _extract_inline_credential_from_anchor(
                anchor_text,
                norm_order,
                anchor["code_blocks"],
                strong_only=False,
            )
            if weak_inline:
                return {
                    "order_code": norm_order,
                    "credential_text": weak_inline,
                    "order_message_id": anchor_mid,
                    "delivery_message_id": anchor_mid,
                    "source": weak_source,
                }
            continue

        for cand in ordered[idx + 1 : idx + 5]:
            cand_mid = cand["id"]
            if cand_mid <= anchor_mid:
                continue
            if cand_mid - anchor_mid > 500:
                break
            cand_text = cand["text"]
            cand_blocks = cand["code_blocks"]
            combined_check = "\n".join([cand_text, *cand_blocks])
            if _BOT_ORDER_TOKEN_RE.search(combined_check):
                break
            if _BOT_FIND_SUMMARY_RE.search(cand_text):
                break
            low_cand = cand_text.lower()
            if any(cue in low_cand for cue in _BOT_MENU_NOISE_CUES):
                break
            if _has_bot_reject_cue(cand_text, allow_english_words=False):
                break
            if (
                not cand_blocks
                and not _BOT_EMAIL_RE.search(cand_text)
                and not any(d in cand_text for d in ("|", "----", "\t"))
                and _BOT_ENGLISH_REJECT_RE.search(low_cand)
            ):
                break

            block_cred, block_source = _extract_credential_from_code_blocks(
                cand_blocks,
                cand_text,
                order_code=norm_order,
                strong_only=False,
                is_anchor=False,
            )
            if block_cred:
                return {
                    "order_code": norm_order,
                    "credential_text": block_cred,
                    "order_message_id": anchor_mid,
                    "delivery_message_id": cand_mid,
                    "source": block_source,
                }

            cleaned_cand = clean_bot_credential_text(cand_text)
            if cleaned_cand and _looks_like_credential_payload(cleaned_cand, order_code=norm_order):
                return {
                    "order_code": norm_order,
                    "credential_text": cleaned_cand,
                    "order_message_id": anchor_mid,
                    "delivery_message_id": cand_mid,
                    "source": "message_text",
                }

        weak_inline, weak_source = _extract_inline_credential_from_anchor(
            anchor_text,
            norm_order,
            anchor["code_blocks"],
            strong_only=False,
        )
        if weak_inline:
            return {
                "order_code": norm_order,
                "credential_text": weak_inline,
                "order_message_id": anchor_mid,
                "delivery_message_id": anchor_mid,
                "source": weak_source,
            }
    return None


def normalize_web_timeout_seconds(timeout_seconds: Any) -> float:
    if timeout_seconds is None or timeout_seconds == "":
        resolved = WEB_DEFAULT_TIMEOUT_SECONDS
    else:
        try:
            parsed = float(timeout_seconds)
        except (TypeError, ValueError):
            parsed = WEB_DEFAULT_TIMEOUT_SECONDS
        resolved = parsed if math.isfinite(parsed) and parsed > 0 else WEB_DEFAULT_TIMEOUT_SECONDS
    return max(WEB_MIN_TIMEOUT_SECONDS, resolved)


class TelegramForwardError(RuntimeError):
    """Raised when forwarding a warranty message via Telegram fails."""


def sanitize_tg_error(exc_or_msg: Any, secrets: Iterable[str] = ()) -> str:
    if isinstance(exc_or_msg, BaseException):
        cls_name = type(exc_or_msg).__name__
        detail = str(exc_or_msg)
        stripped_detail = detail.strip()
        if stripped_detail:
            if isinstance(exc_or_msg, TelegramForwardError) and ERROR_PREFIX_RE.match(stripped_detail):
                text = stripped_detail
            elif stripped_detail.startswith(f"{cls_name}:"):
                text = stripped_detail
            else:
                text = f"{cls_name}: {detail}"
        else:
            text = cls_name
    else:
        text = str(exc_or_msg or "")

    unique_secrets: list[str] = []
    seen: set[str] = set()
    for item in secrets or ():
        if not item:
            continue
        raw_secret = str(item)
        for candidate in (raw_secret, raw_secret.strip()):
            if candidate and candidate not in seen:
                seen.add(candidate)
                unique_secrets.append(candidate)
    unique_secrets.sort(key=len, reverse=True)
    for secret in unique_secrets:
        text = text.replace(secret, "[REDACTED]")

    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return "Telegram forward failed"
    if len(text) > 240:
        return text[:237].rstrip() + "..."
    return text


def _sanitize_tg_log_error(exc_or_msg: Any, secrets: Iterable[str] = ()) -> str:
    sanitized = sanitize_tg_error(exc_or_msg, secrets)
    raw_text = str(exc_or_msg or "")
    if _SENSITIVE_LOG_DOM_RE.search(raw_text) or _SENSITIVE_LOG_DOM_RE.search(sanitized):
        cls_name = type(exc_or_msg).__name__ if isinstance(exc_or_msg, BaseException) else "Error"
        low = raw_text.lower()
        cues = [cue for cue in _SAFE_PLAYWRIGHT_LOG_CUES if cue in low]
        summary = ", ".join(cues) if cues else "<redacted>"
        return f"{cls_name}: {summary}"[:240]
    return sanitized


def _run_async(coro_factory: Callable[[], Coroutine[Any, Any, Any]]) -> Any:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro_factory())

    result_box: dict[str, Any] = {}
    error_box: dict[str, BaseException] = {}

    def _worker() -> None:
        try:
            result_box["value"] = asyncio.run(coro_factory())
        except BaseException as exc:  # noqa: BLE001
            error_box["error"] = exc

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()
    thread.join()
    if "error" in error_box:
        raise error_box["error"]
    return result_box.get("value")


async def _safe_disconnect(client: Any) -> None:
    disconnect = getattr(client, "disconnect", None)
    if disconnect is None:
        return
    try:
        result = disconnect()
        if inspect.isawaitable(result):
            await asyncio.wait_for(result, timeout=5.0)
    except Exception:
        pass


async def _resolve_entity(client: Any, target_text: str) -> Any:
    cleaned = (target_text or "").strip()
    if not cleaned:
        raise TelegramForwardError("Telegram admin target is empty")
    if NUMERIC_PEER_RE.match(cleaned):
        peer_id = int(cleaned)
        try:
            return await client.get_entity(peer_id)
        except ValueError:
            await client.get_dialogs(limit=200)
            return await client.get_entity(peer_id)
    return await client.get_entity(cleaned)


class DryRunTelegramForwarder:
    transport = "dry_run"

    def __init__(
        self,
        enabled: bool = False,
        target: str = "",
        *,
        bot_delivery_enabled: bool = False,
        bot_target: str = "",
        bot_deliveries: Optional[dict[str, str]] = None,
    ):
        self.enabled = bool(enabled)
        self.target = str(target or "")
        self.bot_delivery_enabled = bool(bot_delivery_enabled)
        self.bot_target = str(bot_target or "")
        self.bot_deliveries: dict[str, str] = {
            str(k).strip().upper(): str(v) for k, v in (bot_deliveries or {}).items() if str(k or "").strip()
        }
        self.sent: list[dict[str, Any]] = []
        self.fetched_orders: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._seq = 0

    @property
    def target_configured(self) -> bool:
        return bool(self.target.strip())

    @property
    def is_ready(self) -> bool:
        return bool(self.enabled and self.target.strip())

    @property
    def bot_target_configured(self) -> bool:
        return bool(self.bot_target.strip())

    @property
    def bot_delivery_ready(self) -> bool:
        return bool(self.bot_delivery_enabled and self.bot_target.strip())

    def send_text(self, text: str) -> dict[str, Any]:
        with self._lock:
            self._seq += 1
            msg_id = self._seq
            sent_at = now_iso()
            target = self.target.strip()
            self.sent.append(
                {
                    "message_id": msg_id,
                    "sent_at": sent_at,
                    "target": target,
                    "text": text,
                }
            )
        return {"message_id": msg_id, "sent_at": sent_at, "target": target}

    def verify_connection(self) -> dict[str, Any]:
        return {"ok": self.is_ready, "mode": "dry_run", "target": self.target.strip()}

    def fetch_order_delivery(self, order_code: str, target: Optional[str] = None) -> Optional[dict[str, Any]]:
        resolved_target = (self.bot_target if target is None else str(target or "")).strip()
        if not self.bot_delivery_enabled or not resolved_target:
            raise TelegramForwardError("Telegram bot delivery fetcher is not configured")
        norm_order = str(order_code or "").strip().upper()
        with self._lock:
            self.fetched_orders.append(
                {
                    "order_code": norm_order,
                    "target": resolved_target,
                    "fetched_at": now_iso(),
                }
            )
            raw = self.bot_deliveries.get(norm_order)
        cleaned = clean_bot_credential_text(raw)
        if not cleaned:
            return None
        return {
            "order_code": norm_order,
            "credential_text": cleaned,
            "order_message_id": 1,
            "delivery_message_id": 2,
            "target": resolved_target,
            "source": "dry_run",
            "fetched_at": now_iso(),
        }


class TelegramWarrantyForwarder:
    transport = "telethon"

    def __init__(
        self,
        enabled: bool,
        api_id: int,
        api_hash: str,
        session: str,
        target: str,
        timeout_seconds: float = 20.0,
        min_interval_seconds: float = 1.5,
        *,
        client_factory: Optional[Callable[[], Any]] = None,
        bot_delivery_enabled: bool = False,
        bot_target: str = "",
    ):
        self.enabled = bool(enabled)
        self.api_id = int(api_id or 0)
        self.api_hash = str(api_hash or "")
        self.session = str(session or "")
        self.target = str(target or "")
        self.bot_delivery_enabled = bool(bot_delivery_enabled)
        self.bot_target = str(bot_target or "")
        self.timeout_seconds = max(1.0, float(timeout_seconds or 20.0))
        self.min_interval_seconds = max(0.0, float(min_interval_seconds))
        self._client_factory = client_factory
        self._send_lock = threading.Lock()
        self._last_send_monotonic: Optional[float] = None

    @property
    def target_configured(self) -> bool:
        return bool(self.target.strip())

    @property
    def is_ready(self) -> bool:
        return bool(
            self.enabled
            and self.api_id > 0
            and self.api_hash.strip()
            and self.session.strip()
            and self.target.strip()
        )

    @property
    def bot_target_configured(self) -> bool:
        return bool(self.bot_target.strip())

    @property
    def bot_delivery_ready(self) -> bool:
        return bool(
            self.bot_delivery_enabled
            and self.api_id > 0
            and self.api_hash.strip()
            and self.session.strip()
            and self.bot_target.strip()
        )

    def _secrets(self, extra: Iterable[str] = ()) -> tuple[str, ...]:
        return (self.api_hash, self.session, self.target, self.bot_target, *tuple(str(item or "") for item in extra))

    def _build_client(self) -> Any:
        if self._client_factory is not None:
            return self._client_factory()
        from telethon import TelegramClient
        from telethon.sessions import StringSession

        return TelegramClient(
            StringSession(self.session.strip()),
            self.api_id,
            self.api_hash.strip(),
            receive_updates=False,
            timeout=max(5, int(self.timeout_seconds)),
            connection_retries=2,
            request_retries=2,
        )

    def send_text(self, text: str) -> dict[str, Any]:
        if not self.is_ready:
            raise TelegramForwardError("Telegram warranty forwarder is not configured")

        async def _do_send() -> dict[str, Any]:
            client = self._build_client()
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise TelegramForwardError("Telegram session is not authorized")
                entity = await _resolve_entity(client, self.target)
                message = await client.send_message(entity, text)
                return {
                    "message_id": int(message.id),
                    "sent_at": now_iso(),
                    "target": self.target.strip(),
                }
            finally:
                await _safe_disconnect(client)

        async def _with_timeout() -> dict[str, Any]:
            return await asyncio.wait_for(_do_send(), timeout=self.timeout_seconds)

        with self._send_lock:
            if self._last_send_monotonic is not None and self.min_interval_seconds > 0:
                elapsed = time.monotonic() - self._last_send_monotonic
                wait_seconds = self.min_interval_seconds - elapsed
                if wait_seconds > 0:
                    time.sleep(wait_seconds)
            try:
                return _run_async(_with_timeout)
            except TelegramForwardError as exc:
                raise TelegramForwardError(sanitize_tg_error(exc, self._secrets())) from None
            except Exception as exc:
                raise TelegramForwardError(sanitize_tg_error(exc, self._secrets())) from None
            finally:
                self._last_send_monotonic = time.monotonic()

    def verify_connection(self) -> dict[str, Any]:
        if not self.is_ready:
            return {
                "ok": False,
                "mode": "live",
                "target": self.target.strip(),
                "error": "Telegram warranty forwarder is not configured",
            }

        async def _do_verify() -> dict[str, Any]:
            client = self._build_client()
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise TelegramForwardError("Telegram session is not authorized")
                me = await client.get_me()
                entity = await _resolve_entity(client, self.target)
                return {
                    "ok": True,
                    "mode": "live",
                    "target": self.target.strip(),
                    "me_id": getattr(me, "id", None),
                    "me_username": getattr(me, "username", None),
                    "target_id": getattr(entity, "id", None),
                    "target_type": type(entity).__name__,
                    "target_username": getattr(entity, "username", None),
                }
            finally:
                await _safe_disconnect(client)

        async def _with_timeout() -> dict[str, Any]:
            return await asyncio.wait_for(_do_verify(), timeout=self.timeout_seconds)

        try:
            return _run_async(_with_timeout)
        except TelegramForwardError as exc:
            raise TelegramForwardError(sanitize_tg_error(exc, self._secrets())) from None
        except Exception as exc:
            raise TelegramForwardError(sanitize_tg_error(exc, self._secrets())) from None

    def fetch_order_delivery(self, order_code: str, target: Optional[str] = None) -> Optional[dict[str, Any]]:
        resolved_target = (self.bot_target if target is None else str(target or "")).strip()
        if not (
            self.bot_delivery_enabled
            and resolved_target
            and (
                self._client_factory is not None
                or (self.api_id > 0 and self.api_hash.strip() and self.session.strip())
            )
        ):
            raise TelegramForwardError("Telegram bot delivery fetcher is not configured")
        norm_order = str(order_code or "").strip().upper()
        if not norm_order:
            return None

        def _to_msg_dict(msg: Any) -> Optional[dict[str, Any]]:
            if msg is None:
                return None
            mid = getattr(msg, "id", None)
            if mid is None:
                return None
            text = getattr(msg, "raw_text", None)
            if text is None:
                text = getattr(msg, "message", None)
            if text is None:
                text = getattr(msg, "text", "")
            return {
                "id": int(mid),
                "is_out": bool(getattr(msg, "out", False)),
                "text": str(text or ""),
                "code_blocks": [],
            }

        async def _do_fetch() -> Optional[dict[str, Any]]:
            client = self._build_client()
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise TelegramForwardError("Telegram session is not authorized")
                entity = await _resolve_entity(client, resolved_target)
                collected: dict[int, dict[str, Any]] = {}
                anchor_ids: list[int] = []

                search_hits = await client.get_messages(entity, search=norm_order, limit=10)
                for hit in search_hits or ():
                    parsed = _to_msg_dict(hit)
                    if parsed is None:
                        continue
                    collected[parsed["id"]] = parsed
                    if not parsed["is_out"]:
                        anchor_ids.append(parsed["id"])

                for anchor_id in sorted(set(anchor_ids), reverse=True)[:5]:
                    neighbors = await client.get_messages(entity, min_id=anchor_id, reverse=True, limit=5)
                    if not isinstance(neighbors, (list, tuple)):
                        neighbors = [neighbors] if neighbors is not None else []
                    for item in neighbors:
                        parsed = _to_msg_dict(item)
                        if parsed is not None:
                            collected[parsed["id"]] = parsed

                match = extract_bot_order_delivery(collected.values(), norm_order)
                if match is None:
                    recent = await client.get_messages(entity, limit=30)
                    for item in recent or ():
                        parsed = _to_msg_dict(item)
                        if parsed is not None:
                            collected[parsed["id"]] = parsed
                    match = extract_bot_order_delivery(collected.values(), norm_order)

                if match is None:
                    return None
                match["target"] = resolved_target
                match["fetched_at"] = now_iso()
                return match
            finally:
                await _safe_disconnect(client)

        async def _with_timeout() -> Optional[dict[str, Any]]:
            return await asyncio.wait_for(_do_fetch(), timeout=self.timeout_seconds)

        with self._send_lock:
            try:
                return _run_async(_with_timeout)
            except TelegramForwardError as exc:
                raise TelegramForwardError(sanitize_tg_error(exc, self._secrets((resolved_target,)))) from None
            except Exception as exc:
                raise TelegramForwardError(sanitize_tg_error(exc, self._secrets((resolved_target,)))) from None


@contextmanager
def _profile_file_lock(profile_dir: Path, timeout_seconds: float = 30.0) -> Iterator[None]:
    if fcntl is None or not profile_dir.is_dir():
        yield
        return
    lock_path = profile_dir / ".plan2_tg_web.lock"
    handle = open(lock_path, "a+", encoding="utf-8")
    acquired = False
    try:
        deadline = time.monotonic() + max(1.0, float(timeout_seconds))
        while True:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TelegramForwardError("Timed out waiting for Telegram Web profile lock") from None
                time.sleep(0.1)
        yield
    finally:
        if acquired:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except Exception:
                pass
        try:
            handle.close()
        except Exception:
            pass


def _cleanup_stale_singleton_files(profile_dir: Path) -> None:
    for name in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
        candidate = profile_dir / name
        try:
            if os.path.lexists(candidate):
                candidate.unlink()
        except OSError:
            pass


def _playwright_fallback_dir_name(env: dict[str, str]) -> str:
    getuid = getattr(os, "getuid", None)
    if callable(getuid):
        return f"plan2-pw-{getuid()}"
    raw_user = ""
    try:
        raw_user = getpass.getuser() or ""
    except Exception:
        raw_user = ""
    if not raw_user.strip():
        raw_user = env.get("USERNAME") or env.get("USER") or ""
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", raw_user.strip()).strip("_-")
    return f"plan2-pw-{cleaned or 'default'}"


def _ensure_playwright_dir(path: str, *, private: bool = False) -> None:
    if private and os.name == "posix":
        os.makedirs(path, mode=0o700, exist_ok=True)
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass
        return
    os.makedirs(path, exist_ok=True)


def _build_playwright_env() -> dict[str, str]:
    env = os.environ.copy()
    fallback_root = os.path.join(tempfile.gettempdir(), _playwright_fallback_dir_name(env))
    fallback_root_ready = False

    def _ensure_fallback_root() -> str:
        nonlocal fallback_root_ready
        if not fallback_root_ready:
            _ensure_playwright_dir(fallback_root, private=True)
            fallback_root_ready = True
        return fallback_root

    home = env.get("HOME", "")
    if not home or not os.path.isdir(home) or not os.access(home, os.W_OK):
        env["HOME"] = _ensure_fallback_root()
    for key, subdir in (
        ("XDG_CONFIG_HOME", ".config"),
        ("XDG_CACHE_HOME", ".cache"),
        ("XDG_DATA_HOME", ".local-share"),
        ("XDG_RUNTIME_DIR", ".runtime"),
    ):
        current = env.get(key, "")
        if not current or not os.path.isdir(current) or not os.access(current, os.W_OK):
            root = _ensure_fallback_root()
            fallback = os.path.join(root, subdir)
            _ensure_playwright_dir(fallback, private=(key == "XDG_RUNTIME_DIR"))
            env[key] = fallback
    return env


class PlaywrightTelegramWebForwarder:
    transport = "web"

    def __init__(
        self,
        enabled: bool,
        profile_dir: str,
        target: str,
        web_url: str = "https://web.telegram.org/k/",
        timeout_seconds: float = 45.0,
        min_interval_seconds: float = 1.5,
        *,
        page_factory: Optional[Callable[[], Any]] = None,
        bot_delivery_enabled: bool = False,
        bot_target: str = "",
    ):
        self.enabled = bool(enabled)
        self.profile_dir = str(profile_dir or "").strip()
        self.target = str(target or "")
        self.bot_delivery_enabled = bool(bot_delivery_enabled)
        self.bot_target = str(bot_target or "")
        self.web_url = (str(web_url or "").strip() or "https://web.telegram.org/k/").rstrip("/") + "/"
        self.timeout_seconds = max(5.0, float(timeout_seconds or 45.0))
        self.min_interval_seconds = max(0.0, float(min_interval_seconds))
        self._page_factory = page_factory
        self._send_lock = threading.Lock()
        self._last_send_monotonic: Optional[float] = None

    @property
    def target_configured(self) -> bool:
        return bool(self.target.strip())

    @property
    def profile_path(self) -> Optional[Path]:
        if not self.profile_dir:
            return None
        return Path(self.profile_dir).expanduser()

    def _secrets(self, extra: Iterable[str] = ()) -> tuple[str, ...]:
        profile = self.profile_path
        return (
            self.target,
            self.bot_target,
            self.profile_dir,
            str(profile) if profile is not None else "",
            *extra,
        )

    @property
    def is_ready(self) -> bool:
        profile = self.profile_path
        cleaned_target = self.target.strip()
        return bool(
            self.enabled
            and cleaned_target
            and NUMERIC_PEER_RE.match(cleaned_target)
            and profile is not None
            and profile.is_dir()
        )

    @property
    def bot_target_configured(self) -> bool:
        return bool(self.bot_target.strip())

    @property
    def bot_delivery_ready(self) -> bool:
        profile = self.profile_path
        cleaned_target = self.bot_target.strip()
        return bool(
            self.bot_delivery_enabled
            and cleaned_target
            and NUMERIC_PEER_RE.match(cleaned_target)
            and profile is not None
            and profile.is_dir()
        )

    @asynccontextmanager
    async def _open_page(self) -> AsyncIterator[Any]:
        if self._page_factory is not None:
            async with self._page_factory() as page:
                yield page
            return
        profile = self.profile_path
        if profile is None or not profile.is_dir():
            raise TelegramForwardError("Telegram Web profile directory does not exist")
        from playwright.async_api import async_playwright

        _cleanup_stale_singleton_files(profile)
        env = _build_playwright_env()
        async with async_playwright() as playwright:
            context = await playwright.chromium.launch_persistent_context(
                str(profile),
                headless=True,
                viewport={"width": 1280, "height": 900},
                args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
                env=env,
            )
            try:
                page = context.pages[0] if context.pages else await context.new_page()
                yield page
            finally:
                try:
                    await asyncio.wait_for(context.close(), timeout=5.0)
                except Exception:
                    pass

    async def _open_target_chat(
        self,
        page: Any,
        deadline: float,
        *,
        target: Optional[str] = None,
        require_composer: bool = True,
    ) -> dict[str, Any]:
        cleaned = (self.target if target is None else str(target or "")).strip()
        if not cleaned:
            raise TelegramForwardError("Telegram admin target is empty")
        if not NUMERIC_PEER_RE.match(cleaned):
            raise TelegramForwardError("Telegram Web transport requires a numeric peerId target")

        target_fragment = f"#{cleaned}"
        target_url = f"{self.web_url}{target_fragment}"

        nav_timeout_ms = max(5000, int(min(30.0, max(5.0, deadline - time.monotonic())) * 1000))
        await page.goto(target_url, wait_until="domcontentloaded", timeout=nav_timeout_ms)

        logged_in = False
        me_id: Any = None
        while time.monotonic() < deadline:
            auth_state = await page.evaluate(
                """() => {
                    const pageChats = document.querySelector('#page-chats');
                    const inChats = !!pageChats && getComputedStyle(pageChats).display !== 'none';
                    const authPages = document.querySelector('#auth-pages');
                    const authVisible = !!authPages && getComputedStyle(authPages).display !== 'none';
                    const hasLoginPrompt = authVisible && (
                        !!document.querySelector('.page-signQR, .page-sign, .input-field-phone') ||
                        Array.from(document.querySelectorAll('button')).some(b => /LOG IN BY PHONE NUMBER/i.test(b.innerText || ''))
                    );
                    let parsedMeId = null;
                    for (const key of ['user_auth', 'account1']) {
                        const raw = localStorage.getItem(key);
                        if (!raw) continue;
                        try {
                            const data = JSON.parse(raw);
                            if (data && (data.id || data.userId)) {
                                parsedMeId = data.id || data.userId;
                                break;
                            }
                        } catch {}
                    }
                    const hasAuth = parsedMeId !== null || Boolean(localStorage.getItem('user_auth') || localStorage.getItem('account1'));
                    return { hasAuth, inChats, authVisible, hasLoginPrompt, meId: parsedMeId };
                }"""
            )
            if auth_state.get("hasLoginPrompt") and not auth_state.get("hasAuth"):
                raise TelegramForwardError("Telegram Web session is not logged in")
            if auth_state.get("inChats") and auth_state.get("hasAuth") and not auth_state.get("authVisible"):
                logged_in = True
                me_id = auth_state.get("meId")
                break
            await page.wait_for_timeout(400)

        if not logged_in:
            raise TelegramForwardError("Telegram Web session did not reach chat list before timeout")

        click_fallback_at = time.monotonic() + 3.0
        hash_retry_at = time.monotonic() + 6.0
        fallback_clicked = False
        hash_retried = False
        while time.monotonic() < deadline:
            chat_state = await page.evaluate(
                """() => {
                    const topPeer = document.querySelector('.chat.active .topbar .peer-title, .chat.active .chat-info .peer-title');
                    const composer = document.querySelector('.chat.active .input-message-input[contenteditable="true"]');
                    const rect = composer ? composer.getBoundingClientRect() : null;
                    const bubbleCount = document.querySelectorAll('.chat.active .bubble[data-mid]').length;
                    return {
                        hash: (location.hash || '').trim(),
                        peerId: topPeer ? (topPeer.getAttribute('data-peer-id') || '').trim() : '',
                        peerTitle: topPeer ? (topPeer.innerText || '').trim().slice(0, 80) : '',
                        composerVisible: Boolean(rect && rect.width > 0 && rect.height > 0),
                        bubbleCount,
                    };
                }"""
            )
            active_peer_id = str(chat_state.get("peerId") or "")
            composer_visible = bool(chat_state.get("composerVisible"))
            bubble_count = int(chat_state.get("bubbleCount") or 0)

            if active_peer_id == cleaned and (composer_visible if require_composer else (composer_visible or bubble_count > 0)):
                return {
                    "me_id": me_id,
                    "target_id": active_peer_id,
                    "target_title": str(chat_state.get("peerTitle") or ""),
                    "composer_ready": composer_visible,
                }
            if not fallback_clicked and time.monotonic() >= click_fallback_at:
                fallback_clicked = True
                chat_item = page.locator(
                    f'.chatlist a.chatlist-chat[data-peer-id="{cleaned}"], '
                    f'.chatlist [data-peer-id="{cleaned}"]'
                ).first
                try:
                    if await chat_item.count() > 0:
                        await chat_item.click(timeout=5000)
                except Exception:
                    pass
            elif not hash_retried and time.monotonic() >= hash_retry_at:
                hash_retried = True
                await page.evaluate(
                    "(frag) => { window.location.hash = frag; window.dispatchEvent(new HashChangeEvent('hashchange')); }",
                    target_fragment,
                )

            await page.wait_for_timeout(300)

        raise TelegramForwardError("Telegram Web target chat could not be opened or peer mismatch")

    async def _collect_active_chat_bubbles(self, page: Any) -> list[dict[str, Any]]:
        raw_bubbles = await page.evaluate(
            """() => {
                const SKIP_SELECTOR = [
                    'button',
                    '.time',
                    '.time-inner',
                    '.reactions',
                    '.reply-markup',
                    '.code-header',
                    '.code-title',
                    '.code-language',
                    '.copy-button',
                    '.btn-copy',
                    '.btn-icon',
                    '[class*="copy-btn"]',
                    '[class*="copy-button"]',
                    '[aria-label="Copy"]',
                    '[aria-label="Copied"]',
                    '.translatable-message-button',
                    '.message-date-group',
                    '.name',
                ].join(',');
                const BLOCK_TAGS = new Set(['DIV', 'P', 'PRE', 'LI', 'TR', 'BLOCKQUOTE']);
                const extractText = (node) => {
                    if (!node) return '';
                    if (node.nodeType === Node.TEXT_NODE) {
                        return node.nodeValue || '';
                    }
                    if (node.nodeType !== Node.ELEMENT_NODE) {
                        return '';
                    }
                    if (node.tagName === 'BR') {
                        return '\\n';
                    }
                    if (node.matches && node.matches(SKIP_SELECTOR)) {
                        return '';
                    }
                    let out = '';
                    for (const child of node.childNodes) {
                        out += extractText(child);
                    }
                    if (BLOCK_TAGS.has(node.tagName) && out && !out.endsWith('\\n')) {
                        out += '\\n';
                    }
                    return out;
                };
                const results = [];
                for (const el of document.querySelectorAll('.chat.active .bubble[data-mid]')) {
                    const rawMid = (el.getAttribute('data-mid') || '').trim();
                    if (!/^\\d+$/.test(rawMid)) continue;
                    const mid = Number(rawMid);
                    if (!Number.isSafeInteger(mid) || mid <= 0) continue;
                    const msgRoot = el.querySelector('.message') || el;
                    const codeBlocks = [];
                    for (const codeEl of msgRoot.querySelectorAll('pre code, code.monospace-text, code')) {
                        const codeText = extractText(codeEl).trim();
                        if (codeText && !codeBlocks.includes(codeText)) {
                            codeBlocks.push(codeText);
                        }
                    }
                    const text = extractText(msgRoot).trim();
                    results.push({
                        id: mid,
                        is_out: el.classList.contains('is-out'),
                        text,
                        code_blocks: codeBlocks,
                    });
                }
                return results;
            }"""
        )
        if not isinstance(raw_bubbles, list):
            return []
        return [item for item in raw_bubbles if isinstance(item, dict)]

    async def _fetch_order_delivery_on_page(
        self,
        page: Any,
        order_code: str,
        target: str,
        deadline: float,
    ) -> Optional[dict[str, Any]]:
        await self._open_target_chat(page, deadline, target=target, require_composer=False)
        norm_order = str(order_code or "").strip().upper()

        seen_by_mid: dict[int, dict[str, Any]] = {}

        async def _scan() -> Optional[dict[str, Any]]:
            bubbles = await self._collect_active_chat_bubbles(page)
            for item in bubbles:
                try:
                    mid = int(item.get("id"))
                except (TypeError, ValueError):
                    continue
                if mid > 0:
                    seen_by_mid[mid] = item
            return extract_bot_order_delivery(seen_by_mid.values(), norm_order)

        settle_until = min(deadline, time.monotonic() + 2.0)
        settle_attempts = 0
        match = await _scan()
        while match is None and len(seen_by_mid) < 2 and settle_attempts < 8 and time.monotonic() < settle_until:
            settle_attempts += 1
            await page.wait_for_timeout(300)
            match = await _scan()
        if match is not None:
            return match

        for _scroll_pass in range(4):
            if time.monotonic() >= deadline - 6.0:
                break
            prev_min_mid = min(seen_by_mid) if seen_by_mid else None
            scrolled = await page.evaluate(
                """() => {
                    const scroller =
                        document.querySelector('.chat.active .bubbles .scrollable') ||
                        document.querySelector('.chat.active .bubbles-inner')?.parentElement ||
                        document.querySelector('.chat.active .scrollable-y');
                    if (!scroller) return false;
                    if (scroller.scrollTop <= 0) return false;
                    scroller.scrollTop = 0;
                    scroller.dispatchEvent(new Event('scroll', { bubbles: true }));
                    return true;
                }"""
            )
            if not scrolled:
                break
            loaded_older = False
            wait_until = min(deadline - 5.0, time.monotonic() + 2.0)
            while True:
                await page.wait_for_timeout(400)
                match = await _scan()
                if match is not None:
                    return match
                next_min_mid = min(seen_by_mid) if seen_by_mid else None
                if prev_min_mid is None or (next_min_mid is not None and next_min_mid < prev_min_mid):
                    loaded_older = True
                    break
                if time.monotonic() >= wait_until:
                    break
            if prev_min_mid is not None and not loaded_older:
                break

        if time.monotonic() < deadline - 4.0:
            try:
                order_re = re.compile(rf"(?<![A-Za-z0-9]){re.escape(norm_order)}(?![A-Za-z0-9])", re.IGNORECASE)

                async def _visible_search_input_index() -> int:
                    raw_idx = await page.evaluate(
                        """() => {
                            const nodes = document.querySelectorAll('input.topbar-search-input, .topbar-search-input input');
                            for (let idx = 0; idx < nodes.length; idx += 1) {
                                const el = nodes[idx];
                                let hidden = false;
                                for (let cur = el; cur && cur.nodeType === 1; cur = cur.parentElement) {
                                    const style = window.getComputedStyle ? window.getComputedStyle(cur) : null;
                                    if (style && (style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) === 0)) {
                                        hidden = true;
                                        break;
                                    }
                                }
                                if (hidden) continue;
                                const rect = el.getBoundingClientRect();
                                if (rect.width > 0 && rect.height > 0) return idx;
                            }
                            return -1;
                        }"""
                    )
                    if raw_idx is True:
                        return 0
                    if isinstance(raw_idx, bool) or not isinstance(raw_idx, int) or raw_idx < 0:
                        return -1
                    return raw_idx

                search_inputs = page.locator(
                    'input.topbar-search-input, .topbar-search-input input'
                )
                visible_input_idx = await _visible_search_input_index()
                if visible_input_idx < 0:
                    search_btn = page.locator(
                        '.chat.active .topbar button[aria-label="Search"], '
                        '.chat.active .topbar .btn-icon.tgico-search'
                    ).first
                    if await search_btn.count() > 0:
                        await search_btn.click(timeout=4000)
                        for _wait_idx in range(4):
                            await page.wait_for_timeout(300)
                            visible_input_idx = await _visible_search_input_index()
                            if visible_input_idx >= 0:
                                break
                if visible_input_idx >= 0 and await search_inputs.count() > visible_input_idx:
                    search_input = (
                        search_inputs.nth(visible_input_idx)
                        if visible_input_idx > 0 and hasattr(search_inputs, "nth")
                        else search_inputs.first
                    )
                    await search_input.click(timeout=3000)
                    await page.keyboard.press("Control+A")
                    await page.keyboard.press("Backspace")
                    await page.keyboard.insert_text(norm_order)
                    await page.keyboard.press("Enter")
                    await page.wait_for_timeout(400)
                    match = await _scan()
                    if match is not None:
                        return match

                    async def _collect_search_hits() -> list[dict[str, Any]]:
                        raw_hits = await page.evaluate(
                            """({ targetPeer }) => {
                                const globalSelectors = [
                                    '.topbar-search-left-results-list [data-mid]',
                                    '.topbar-search-left-chatlist [data-mid]',
                                ];
                                const legacySelectors = [
                                    '.topbar-search-results [data-mid]',
                                    '.search-super-content-messages [data-mid]',
                                    '.search-group-messages [data-mid]',
                                ];
                                const seen = new Set();
                                const hits = [];
                                const collect = (selector, requirePeer) => {
                                    const container = selector.replace(/\\s+\\[data-mid\\]$/, '');
                                    for (const el of document.querySelectorAll(selector)) {
                                        if (el.closest && el.closest('#column-right')) continue;
                                        const midRaw = (el.getAttribute('data-mid') || '').trim();
                                        if (!/^\\d+$/.test(midRaw)) continue;
                                        const mid = Number(midRaw);
                                        if (!Number.isSafeInteger(mid) || mid <= 0) continue;
                                        const peerAttr = (el.getAttribute('data-peer-id') || '').trim();
                                        if (requirePeer) {
                                            if (peerAttr !== targetPeer) continue;
                                        } else if (peerAttr && peerAttr !== targetPeer) {
                                            continue;
                                        }
                                        const key = `${peerAttr || targetPeer}:${mid}`;
                                        if (seen.has(key)) continue;
                                        seen.add(key);
                                        const text = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
                                        hits.push({
                                            mid,
                                            peer_id: peerAttr,
                                            container,
                                            text,
                                        });
                                    }
                                };
                                for (const sel of globalSelectors) collect(sel, true);
                                for (const sel of legacySelectors) collect(sel, false);
                                return hits;
                            }""",
                            {"targetPeer": target},
                        )
                        if not isinstance(raw_hits, list):
                            return []
                        return [item for item in raw_hits if isinstance(item, dict)]

                    hits: list[dict[str, Any]] = []
                    search_wait_until = min(deadline - 2.5, time.monotonic() + 3.0)
                    extra_settle_done = False
                    for _search_attempt in range(10):
                        hits = await _collect_search_hits()
                        has_non_summary_order_hit = False
                        has_completion_order_hit = False
                        for hit in hits:
                            hit_text = str(hit.get("text") or "")
                            if order_re.search(hit_text):
                                other_orders = {
                                    tok.upper()
                                    for tok in _BOT_ORDER_TOKEN_RE.findall(hit_text)
                                    if tok.upper() != norm_order
                                }
                                if not other_orders and not _BOT_FIND_SUMMARY_RE.search(hit_text):
                                    has_non_summary_order_hit = True
                                    if any(cue in hit_text.lower() for cue in _BOT_COMPLETION_CUES):
                                        has_completion_order_hit = True
                                        break
                        if has_completion_order_hit:
                            break
                        if has_non_summary_order_hit:
                            if extra_settle_done:
                                break
                            extra_settle_done = True
                        if time.monotonic() >= search_wait_until:
                            break
                        await page.wait_for_timeout(300)

                    def _validate_search_hit(item: dict[str, Any]) -> Optional[tuple[int, str, str]]:
                        raw_mid = item.get("mid")
                        if isinstance(raw_mid, (bool, float)):
                            return None
                        if isinstance(raw_mid, str):
                            raw_mid = raw_mid.strip()
                            if not raw_mid.isdigit():
                                return None
                        elif not isinstance(raw_mid, int):
                            return None
                        mid = int(raw_mid)
                        if mid <= 0:
                            return None
                        container = str(item.get("container") or "").strip()
                        peer_attr = str(item.get("peer_id") or "").strip()
                        if container not in _SEARCH_ALLOWED_CONTAINERS:
                            return None
                        if peer_attr and not NUMERIC_PEER_RE.match(peer_attr):
                            return None
                        if container in _SEARCH_GLOBAL_CONTAINERS:
                            if peer_attr != target:
                                return None
                        elif peer_attr and peer_attr != target:
                            return None
                        return (mid, container, peer_attr)

                    def _rank_search_hit(item: dict[str, Any]) -> Optional[tuple[int, int]]:
                        validated = _validate_search_hit(item)
                        if validated is None:
                            return None
                        mid, _container, _peer_attr = validated
                        text = str(item.get("text") or "")
                        low = text.lower()
                        has_order = bool(order_re.search(text))
                        other_orders = {
                            tok.upper() for tok in _BOT_ORDER_TOKEN_RE.findall(text) if tok.upper() != norm_order
                        }
                        if not has_order and other_orders:
                            return None
                        if (
                            has_order
                            and not other_orders
                            and not _BOT_FIND_SUMMARY_RE.search(text)
                            and any(cue in low for cue in _BOT_COMPLETION_CUES)
                        ):
                            tier = 0
                        elif (
                            has_order
                            and not other_orders
                            and not _BOT_FIND_SUMMARY_RE.search(text)
                            and not _has_bot_reject_cue(text, allow_english_words=True)
                        ):
                            tier = 1
                        elif has_order and not other_orders and not _BOT_FIND_SUMMARY_RE.search(text):
                            tier = 2
                        elif has_order:
                            tier = 3
                        else:
                            tier = 4
                        return (tier, -mid)

                    ranked_all: list[tuple[tuple[int, int], dict[str, Any]]] = []
                    for item in hits:
                        rank = _rank_search_hit(item)
                        if rank is not None:
                            ranked_all.append((rank, item))
                    if any(rank[0] <= 3 for rank, _ in ranked_all):
                        ranked_all = [pair for pair in ranked_all if pair[0][0] <= 3]
                    ranked_all.sort(key=lambda pair: pair[0])
                    candidate_hits = [item for _, item in ranked_all[:20]]

                    for item in candidate_hits:
                        if time.monotonic() >= deadline - 2.0:
                            break
                        validated = _validate_search_hit(item)
                        if validated is None:
                            continue
                        mid, container, peer_attr = validated
                        if peer_attr:
                            hit_selector = f'{container} [data-peer-id="{peer_attr}"][data-mid="{mid}"]'
                        else:
                            hit_selector = f'{container} [data-mid="{mid}"]'
                        try:
                            candidate_hit = page.locator(hit_selector).first
                            if await candidate_hit.count() == 0:
                                continue
                            await candidate_hit.click(timeout=4000)
                        except Exception as exc:
                            logger.warning(
                                "tg web search hit click failed order=%s mid=%d error=%s",
                                norm_order,
                                mid,
                                _sanitize_tg_log_error(exc, self._secrets((target,))),
                            )
                            continue
                        click_wait_until = min(deadline - 1.5, time.monotonic() + 1.5)
                        for _poll_idx in range(3):
                            await page.wait_for_timeout(500)
                            active_peer = str(
                                await page.evaluate(
                                    "() => (document.querySelector('.chat.active .topbar .peer-title, .chat.active .chat-info .peer-title')?.getAttribute('data-peer-id') || '').trim()"
                                )
                                or ""
                            )
                            if not active_peer:
                                if time.monotonic() >= click_wait_until:
                                    break
                                continue
                            if active_peer != target:
                                await self._open_target_chat(page, deadline, target=target, require_composer=False)
                                break
                            match = await _scan()
                            if match is not None:
                                return match
                            if time.monotonic() >= click_wait_until:
                                break
            except Exception as exc:
                logger.warning(
                    "tg web search failed order=%s error=%s",
                    norm_order,
                    _sanitize_tg_log_error(exc, self._secrets((target,))),
                )

        return None

    async def _send_on_page(self, page: Any, text: str, deadline: float) -> dict[str, Any]:
        chat_info = await self._open_target_chat(page, deadline)
        expected_peer_id = str(chat_info["target_id"])

        history_wait_until = min(deadline, time.monotonic() + 1.5)
        before_max_mid = 0
        before_error_mids: set[str] = set()
        while True:
            snap = await page.evaluate(
                """() => {
                    let maxMid = 0;
                    const errorMids = [];
                    const allCount = document.querySelectorAll('.chat.active .bubble[data-mid]').length;
                    for (const el of document.querySelectorAll('.chat.active .bubble.is-out[data-mid]')) {
                        const raw = (el.getAttribute('data-mid') || '').trim();
                        if (el.classList.contains('is-error') && raw) {
                            errorMids.push(raw);
                        }
                        if (/^\\d+$/.test(raw)) {
                            const num = Number(raw);
                            if (Number.isSafeInteger(num) && num > maxMid) maxMid = num;
                        }
                    }
                    return { maxMid, allCount, errorMids };
                }"""
            )
            before_max_mid = max(before_max_mid, int((snap or {}).get("maxMid") or 0))
            for item in (snap or {}).get("errorMids") or ():
                before_error_mids.add(str(item))
            if int((snap or {}).get("allCount") or 0) > 0 or time.monotonic() >= history_wait_until:
                break
            await page.wait_for_timeout(200)

        current_peer_id = str(
            await page.evaluate(
                "() => (document.querySelector('.chat.active .topbar .peer-title, .chat.active .chat-info .peer-title')?.getAttribute('data-peer-id') || '').trim()"
            )
            or ""
        )
        if current_peer_id != expected_peer_id:
            raise TelegramForwardError("Active Telegram Web chat peer mismatch before send")

        composer = page.locator('.chat.active .input-message-input[contenteditable="true"]').first
        for _attempt in range(2):
            await composer.click(timeout=5000)
            await page.keyboard.press("Control+A")
            await page.keyboard.press("Backspace")
            draft_len = int(
                await page.evaluate(
                    "() => ((document.querySelector('.chat.active .input-message-input[contenteditable=\"true\"]')?.innerText || '').trim().length)"
                )
                or 0
            )
            if draft_len == 0:
                break
        else:
            raise TelegramForwardError("Telegram Web composer could not be cleared")

        normalized_text = text.replace("\r\n", "\n").replace("\r", "\n")
        lines = normalized_text.split("\n")
        expected_norm = re.sub(r"\s+", " ", normalized_text).strip()
        if not expected_norm:
            raise TelegramForwardError("Telegram message text is empty")
        for idx, line in enumerate(lines):
            if idx > 0:
                await page.keyboard.press("Shift+Enter")
            if line:
                await page.keyboard.insert_text(line)
        await page.wait_for_timeout(250)

        send_ready = await page.evaluate(
            """(payload) => {
                const expectedPeer = String(payload?.expectedPeer || '');
                const expectedNorm = String(payload?.expectedNorm || '');
                const topPeer = document.querySelector('.chat.active .topbar .peer-title, .chat.active .chat-info .peer-title');
                const box = document.querySelector('.chat.active .input-message-input[contenteditable="true"]');
                const btn = document.querySelector('.chat.active button.btn-send');
                let maxMid = 0;
                const errorMids = [];
                for (const el of document.querySelectorAll('.chat.active .bubble.is-out[data-mid]')) {
                    const raw = (el.getAttribute('data-mid') || '').trim();
                    if (el.classList.contains('is-error') && raw) {
                        errorMids.push(raw);
                    }
                    if (/^\\d+$/.test(raw)) {
                        const num = Number(raw);
                        if (Number.isSafeInteger(num) && num > maxMid) maxMid = num;
                    }
                }
                const boxNorm = box ? (box.innerText || '').replace(/\\s+/g, ' ').trim() : '';
                return {
                    peerMatch: (topPeer?.getAttribute('data-peer-id') || '').trim() === expectedPeer,
                    textLen: boxNorm.length,
                    textMatch: Boolean(expectedNorm) && boxNorm === expectedNorm,
                    btnReady: Boolean(btn && !btn.disabled && btn.classList.contains('send')),
                    maxMid,
                    errorMids,
                };
            }""",
            {"expectedPeer": expected_peer_id, "expectedNorm": expected_norm},
        )
        if not send_ready.get("peerMatch"):
            raise TelegramForwardError("Active Telegram Web chat peer mismatch before click")
        if not send_ready.get("textLen") or not send_ready.get("btnReady"):
            raise TelegramForwardError("Telegram Web composer or send button is not ready")
        if not send_ready.get("textMatch"):
            raise TelegramForwardError("Telegram Web composer text mismatch before send")
        before_max_mid = max(before_max_mid, int(send_ready.get("maxMid") or 0))
        for item in send_ready.get("errorMids") or ():
            before_error_mids.add(str(item))
        required_tokens = [re.sub(r"\s+", " ", line).strip() for line in lines if line.strip()]

        await page.locator(".chat.active button.btn-send").first.click(timeout=5000)

        confirm_deadline = max(deadline, time.monotonic() + 12.0)
        while time.monotonic() < confirm_deadline:
            status = await page.evaluate(
                """(payload) => {
                    const minMid = Number(payload?.minMid || 0);
                    const requiredTokens = Array.isArray(payload?.requiredTokens) ? payload.requiredTokens : [];
                    const ignoredErrorMids = new Set(Array.isArray(payload?.ignoredErrorMids) ? payload.ignoredErrorMids : []);
                    const bubbles = Array.from(document.querySelectorAll('.chat.active .bubble.is-out[data-mid]'));
                    let confirmedMid = 0;
                    let hasError = false;
                    for (const el of bubbles) {
                        const raw = (el.getAttribute('data-mid') || '').trim();
                        const isSending = el.classList.contains('is-sending');
                        const isError = el.classList.contains('is-error');
                        if (isError) {
                            const num = Number(raw);
                            if (!ignoredErrorMids.has(raw) && (!Number.isFinite(num) || num > minMid)) hasError = true;
                        }
                        if (/^\\d+$/.test(raw) && !isSending && !isError) {
                            const num = Number(raw);
                            if (Number.isSafeInteger(num) && num > minMid && num > confirmedMid) {
                                const bodyText = ((el.querySelector('.message')?.innerText || el.innerText || '').replace(/\\s+/g, ' ')).trim();
                                const tokensOk = requiredTokens.every((token) => bodyText.includes(token));
                                if (tokensOk) {
                                    confirmedMid = num;
                                }
                            }
                        }
                    }
                    const box = document.querySelector('.chat.active .input-message-input[contenteditable="true"]');
                    return {
                        confirmedMid,
                        hasError,
                        remainingDraftLen: box ? (box.innerText || '').trim().length : 0,
                    };
                }""",
                {
                    "minMid": before_max_mid,
                    "requiredTokens": required_tokens,
                    "ignoredErrorMids": sorted(before_error_mids),
                },
            )
            if status.get("hasError"):
                raise TelegramForwardError("Telegram Web failed to deliver message")
            confirmed_mid = int(status.get("confirmedMid") or 0)
            if confirmed_mid > before_max_mid:
                await page.wait_for_timeout(800)
                return {
                    "message_id": confirmed_mid,
                    "sent_at": now_iso(),
                    "target": self.target.strip(),
                }
            await page.wait_for_timeout(300)

        raise TelegramForwardError("Timed out waiting for Telegram Web message confirmation")

    def send_text(self, text: str) -> dict[str, Any]:
        if not self.is_ready:
            if self.enabled and self.target.strip() and not NUMERIC_PEER_RE.match(self.target.strip()):
                raise TelegramForwardError("Telegram Web transport requires a numeric peerId target")
            raise TelegramForwardError("Telegram Web warranty forwarder is not configured")

        async def _do_send() -> dict[str, Any]:
            async with self._open_page() as page:
                deadline = time.monotonic() + self.timeout_seconds
                return await self._send_on_page(page, text, deadline)

        async def _with_timeout() -> dict[str, Any]:
            return await asyncio.wait_for(_do_send(), timeout=self.timeout_seconds + 15.0)

        profile = self.profile_path
        lock_timeout = min(self.timeout_seconds, 30.0)
        with self._send_lock:
            try:
                with _profile_file_lock(profile, timeout_seconds=lock_timeout) if profile is not None else contextmanager(lambda: (yield))():
                    if self._last_send_monotonic is not None and self.min_interval_seconds > 0:
                        elapsed = time.monotonic() - self._last_send_monotonic
                        wait_seconds = self.min_interval_seconds - elapsed
                        if wait_seconds > 0:
                            time.sleep(wait_seconds)
                    return _run_async(_with_timeout)
            except TelegramForwardError as exc:
                raise TelegramForwardError(sanitize_tg_error(exc, self._secrets())) from None
            except Exception as exc:
                raise TelegramForwardError(sanitize_tg_error(exc, self._secrets())) from None
            finally:
                self._last_send_monotonic = time.monotonic()

    def verify_connection(self) -> dict[str, Any]:
        if not self.is_ready:
            error_msg = (
                "Telegram Web transport requires a numeric peerId target"
                if self.enabled and self.target.strip() and not NUMERIC_PEER_RE.match(self.target.strip())
                else "Telegram Web warranty forwarder is not configured"
            )
            return {
                "ok": False,
                "mode": "live",
                "transport": "web",
                "target": self.target.strip(),
                "error": error_msg,
            }

        async def _do_verify() -> dict[str, Any]:
            async with self._open_page() as page:
                deadline = time.monotonic() + self.timeout_seconds
                chat_info = await self._open_target_chat(page, deadline)
                return {
                    "ok": True,
                    "mode": "live",
                    "transport": "web",
                    "target": self.target.strip(),
                    "me_id": chat_info.get("me_id"),
                    "target_id": chat_info.get("target_id"),
                    "target_title": chat_info.get("target_title"),
                    "composer_ready": bool(chat_info.get("composer_ready")),
                }

        async def _with_timeout() -> dict[str, Any]:
            return await asyncio.wait_for(_do_verify(), timeout=self.timeout_seconds + 10.0)

        profile = self.profile_path
        lock_timeout = min(self.timeout_seconds, 30.0)
        with self._send_lock:
            try:
                with _profile_file_lock(profile, timeout_seconds=lock_timeout) if profile is not None else contextmanager(lambda: (yield))():
                    return _run_async(_with_timeout)
            except TelegramForwardError as exc:
                raise TelegramForwardError(sanitize_tg_error(exc, self._secrets())) from None
            except Exception as exc:
                raise TelegramForwardError(sanitize_tg_error(exc, self._secrets())) from None

    def fetch_order_delivery(self, order_code: str, target: Optional[str] = None) -> Optional[dict[str, Any]]:
        resolved_target = (self.bot_target if target is None else str(target or "")).strip()
        if not self.bot_delivery_enabled or not resolved_target:
            raise TelegramForwardError("Telegram Web bot delivery fetcher is not configured")
        if not NUMERIC_PEER_RE.match(resolved_target):
            raise TelegramForwardError("Telegram Web transport requires a numeric peerId target")
        profile = self.profile_path
        if self._page_factory is None and (profile is None or not profile.is_dir()):
            raise TelegramForwardError("Telegram Web profile directory does not exist")
        norm_order = str(order_code or "").strip().upper()
        if not norm_order:
            return None

        async def _do_fetch() -> Optional[dict[str, Any]]:
            async with self._open_page() as page:
                deadline = time.monotonic() + self.timeout_seconds
                result = await self._fetch_order_delivery_on_page(page, norm_order, resolved_target, deadline)
                if result is None:
                    return None
                result["target"] = resolved_target
                result["fetched_at"] = now_iso()
                return result

        async def _with_timeout() -> Optional[dict[str, Any]]:
            return await asyncio.wait_for(_do_fetch(), timeout=self.timeout_seconds + 15.0)

        lock_timeout = min(self.timeout_seconds, 30.0)
        with self._send_lock:
            try:
                with _profile_file_lock(profile, timeout_seconds=lock_timeout) if profile is not None else contextmanager(lambda: (yield))():
                    return _run_async(_with_timeout)
            except TelegramForwardError as exc:
                raise TelegramForwardError(sanitize_tg_error(exc, self._secrets((resolved_target,)))) from None
            except Exception as exc:
                raise TelegramForwardError(sanitize_tg_error(exc, self._secrets((resolved_target,)))) from None


def resolve_tg_transport(settings: Any) -> str:
    configured = str(getattr(settings, "tg_transport", "auto") or "auto").strip().lower()
    if configured in {"telethon", "web"}:
        return configured
    if configured != "auto":
        raise ValueError("tg_transport must be auto, telethon, or web")
    has_telethon = bool(
        int(getattr(settings, "tg_api_id", 0) or 0) > 0
        and str(getattr(settings, "tg_api_hash", "") or "").strip()
        and str(getattr(settings, "tg_session", "") or "").strip()
    )
    if has_telethon:
        return "telethon"
    if str(getattr(settings, "tg_web_profile_dir", "") or "").strip():
        return "web"
    return "telethon"


def build_telegram_forwarder(settings: Any) -> Any:
    if getattr(settings, "execution_mode", "dry_run") == "dry_run":
        return DryRunTelegramForwarder(
            enabled=settings.tg_warranty_enabled,
            target=settings.tg_admin_target,
            bot_delivery_enabled=getattr(settings, "tg_bot_delivery_enabled", False),
            bot_target=getattr(settings, "tg_bot_target", ""),
        )
    transport = resolve_tg_transport(settings)
    if transport == "web":
        return PlaywrightTelegramWebForwarder(
            enabled=settings.tg_warranty_enabled,
            profile_dir=getattr(settings, "tg_web_profile_dir", ""),
            target=settings.tg_admin_target,
            web_url=getattr(settings, "tg_web_url", "https://web.telegram.org/k/"),
            timeout_seconds=normalize_web_timeout_seconds(getattr(settings, "tg_timeout_seconds", None)),
            bot_delivery_enabled=getattr(settings, "tg_bot_delivery_enabled", False),
            bot_target=getattr(settings, "tg_bot_target", ""),
        )
    return TelegramWarrantyForwarder(
        enabled=settings.tg_warranty_enabled,
        api_id=settings.tg_api_id,
        api_hash=settings.tg_api_hash,
        session=settings.tg_session,
        target=settings.tg_admin_target,
        timeout_seconds=settings.tg_timeout_seconds,
        bot_delivery_enabled=getattr(settings, "tg_bot_delivery_enabled", False),
        bot_target=getattr(settings, "tg_bot_target", ""),
    )
