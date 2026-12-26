from __future__ import annotations

import base64
from collections import defaultdict, deque
from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import hmac
import ipaddress
import json
import logging
import re
import secrets
import sqlite3
import threading
import time
from typing import Any, Optional

from .agiso import build_redeem_url, format_trade_delivery_message
from .config import Settings
from .db import Ledger, now_iso
from .service import SKUS, Service, _mask_email_address

logger = logging.getLogger(__name__)

DEFAULT_AGENT_FX_RATE = 7.30
DEFAULT_AGENT_RECHARGE_GUIDE = (
    "请先联系管理员获取支付宝收款信息，转账备注您的代理账号，"
    "完成后将转账截图或交易单号发给管理员，后台核对后秒到账。"
)

AGENT_TIERS = frozenset({"bronze", "silver", "gold", "vip"})
AGENT_STATUSES = frozenset({"active", "frozen"})
AGENT_ORDER_SOURCES = frozenset({"portal", "api_generic", "api_agiso", "api_ldxp"})
MAX_TX_FEN = 100_000_000
MAX_BALANCE_FEN = 10_000_000_000
LOGIN_FAIL_WINDOW_SECONDS = 600.0
LOGIN_MAX_FAILURES = 8
LOGIN_LOCKOUT_SECONDS = 600.0
LOGIN_TRACKER_MAX_ENTRIES = 4096
PARTNER_REPLAY_TTL_SECONDS = 600.0
_DUMMY_PASSWORD_HASH = "scrypt$" + ("00" * 16) + "$" + ("00" * 32)

DEFAULT_AGENT_CATALOG: dict[str, dict[str, int]] = {
    "ultra_shared_slot": {
        "default_price_fen": 0,
        "suggested_retail_fen": 14800,
        "agent_enabled": 0,
        "max_qty_per_order": 5,
        "min_upstream_reserve": 2,
    },
    "ultra_shared_slot_random": {
        "default_price_fen": 14800,
        "suggested_retail_fen": 17800,
        "agent_enabled": 0,
        "max_qty_per_order": 5,
        "min_upstream_reserve": 2,
    },
    "ultra_exclusive_slot": {
        "default_price_fen": 42800,
        "suggested_retail_fen": 48800,
        "agent_enabled": 0,
        "max_qty_per_order": 3,
        "min_upstream_reserve": 1,
    },
    "ultra_exclusive_admin": {
        "default_price_fen": 62800,
        "suggested_retail_fen": 69800,
        "agent_enabled": 0,
        "max_qty_per_order": 2,
        "min_upstream_reserve": 1,
    },
    "ultra_admin_mother": {
        "default_price_fen": 39999,
        "suggested_retail_fen": 49999,
        "agent_enabled": 1,
        "max_qty_per_order": 2,
        "min_upstream_reserve": 1,
    },
    "gpt_plus_ggpay": {
        "default_price_fen": 4890,
        "suggested_retail_fen": 5690,
        "agent_enabled": 1,
        "max_qty_per_order": 20,
        "min_upstream_reserve": 2,
    },
    "gpt_plus_apple": {
        "default_price_fen": 6299,
        "suggested_retail_fen": 6999,
        "agent_enabled": 1,
        "max_qty_per_order": 20,
        "min_upstream_reserve": 2,
    },
    "gpt_pro_100": {
        "default_price_fen": 52800,
        "suggested_retail_fen": 54999,
        "agent_enabled": 1,
        "max_qty_per_order": 2,
        "min_upstream_reserve": 2,
    },
    "gpt_pro_100_x5": {
        "default_price_fen": 54900,
        "suggested_retail_fen": 56999,
        "agent_enabled": 1,
        "max_qty_per_order": 2,
        "min_upstream_reserve": 2,
    },
    "gpt_pro_200": {
        "default_price_fen": 76800,
        "suggested_retail_fen": 82800,
        "agent_enabled": 1,
        "max_qty_per_order": 2,
        "min_upstream_reserve": 3,
    },
    "gpt_pro_500": {
        "default_price_fen": 136800,
        "suggested_retail_fen": 148800,
        "agent_enabled": 1,
        "max_qty_per_order": 2,
        "min_upstream_reserve": 3,
    },
    "gpt_business_slot_1m": {
        "default_price_fen": 9590,
        "suggested_retail_fen": 10690,
        "agent_enabled": 1,
        "max_qty_per_order": 10,
        "min_upstream_reserve": 2,
    },
    "gpt_business_slot_renewable": {
        "default_price_fen": 13890,
        "suggested_retail_fen": 14990,
        "agent_enabled": 1,
        "max_qty_per_order": 10,
        "min_upstream_reserve": 2,
    },
    "gmail_ytb_trial": {
        "default_price_fen": 990,
        "suggested_retail_fen": 1490,
        "agent_enabled": 1,
        "max_qty_per_order": 50,
        "min_upstream_reserve": 5,
    },
    "gmail_new_recovery": {
        "default_price_fen": 990,
        "suggested_retail_fen": 1490,
        "agent_enabled": 1,
        "max_qty_per_order": 50,
        "min_upstream_reserve": 5,
    },
    "gmail_multi_trial": {
        "default_price_fen": 1099,
        "suggested_retail_fen": 1399,
        "agent_enabled": 1,
        "max_qty_per_order": 30,
        "min_upstream_reserve": 5,
    },
    "gmail_old_ytb_trial": {
        "default_price_fen": 1499,
        "suggested_retail_fen": 1899,
        "agent_enabled": 1,
        "max_qty_per_order": 20,
        "min_upstream_reserve": 3,
    },
    "capcut_pro_30d": {
        "default_price_fen": 1490,
        "suggested_retail_fen": 1990,
        "agent_enabled": 1,
        "max_qty_per_order": 30,
        "min_upstream_reserve": 5,
    },
    "canva_pro_1m": {
        "default_price_fen": 690,
        "suggested_retail_fen": 1290,
        "agent_enabled": 1,
        "max_qty_per_order": 50,
        "min_upstream_reserve": 5,
    },
    "adobe_cc_account_1m": {
        "default_price_fen": 9900,
        "suggested_retail_fen": 11900,
        "agent_enabled": 1,
        "max_qty_per_order": 10,
        "min_upstream_reserve": 2,
    },
    "adobe_cc_slot_1m": {
        "default_price_fen": 9500,
        "suggested_retail_fen": 11500,
        "agent_enabled": 1,
        "max_qty_per_order": 10,
        "min_upstream_reserve": 2,
    },
    "claude_api_10m": {
        "default_price_fen": 1590,
        "suggested_retail_fen": 1990,
        "agent_enabled": 1,
        "max_qty_per_order": 50,
        "min_upstream_reserve": 5,
    },
    "claude_api_50m": {
        "default_price_fen": 2990,
        "suggested_retail_fen": 3690,
        "agent_enabled": 1,
        "max_qty_per_order": 30,
        "min_upstream_reserve": 5,
    },
    "claude_api_100m": {
        "default_price_fen": 6290,
        "suggested_retail_fen": 7490,
        "agent_enabled": 1,
        "max_qty_per_order": 20,
        "min_upstream_reserve": 3,
    },
    "claude_api_200m": {
        "default_price_fen": 9490,
        "suggested_retail_fen": 11290,
        "agent_enabled": 1,
        "max_qty_per_order": 10,
        "min_upstream_reserve": 2,
    },
    "codex_api_10m": {
        "default_price_fen": 1680,
        "suggested_retail_fen": 1990,
        "agent_enabled": 1,
        "max_qty_per_order": 50,
        "min_upstream_reserve": 5,
    },
    "codex_api_50m": {
        "default_price_fen": 2990,
        "suggested_retail_fen": 3590,
        "agent_enabled": 1,
        "max_qty_per_order": 30,
        "min_upstream_reserve": 5,
    },
    "codex_api_100m": {
        "default_price_fen": 4790,
        "suggested_retail_fen": 5690,
        "agent_enabled": 1,
        "max_qty_per_order": 20,
        "min_upstream_reserve": 5,
    },
    "codex_api_200m": {
        "default_price_fen": 8490,
        "suggested_retail_fen": 9890,
        "agent_enabled": 1,
        "max_qty_per_order": 10,
        "min_upstream_reserve": 3,
    },
    "codex_api_500m": {
        "default_price_fen": 13990,
        "suggested_retail_fen": 15990,
        "agent_enabled": 1,
        "max_qty_per_order": 5,
        "min_upstream_reserve": 2,
    },
    "elevenlabs_131k": {
        "default_price_fen": 2290,
        "suggested_retail_fen": 2890,
        "agent_enabled": 1,
        "max_qty_per_order": 30,
        "min_upstream_reserve": 3,
    },
    "elevenlabs_300k": {
        "default_price_fen": 4890,
        "suggested_retail_fen": 5890,
        "agent_enabled": 1,
        "max_qty_per_order": 20,
        "min_upstream_reserve": 3,
    },
    "elevenlabs_1m": {
        "default_price_fen": 12499,
        "suggested_retail_fen": 13999,
        "agent_enabled": 1,
        "max_qty_per_order": 10,
        "min_upstream_reserve": 2,
    },
    "gemini_pro_1m_slot_5tb": {
        "default_price_fen": 5499,
        "suggested_retail_fen": 6999,
        "agent_enabled": 1,
        "max_qty_per_order": 5,
        "min_upstream_reserve": 2,
    },
    "gemini_pro_3m_slot": {
        "default_price_fen": 11999,
        "suggested_retail_fen": 13999,
        "agent_enabled": 1,
        "max_qty_per_order": 5,
        "min_upstream_reserve": 2,
    },
    "gemini_plus_12m_link": {
        "default_price_fen": 2499,
        "suggested_retail_fen": 2999,
        "agent_enabled": 1,
        "max_qty_per_order": 10,
        "min_upstream_reserve": 3,
    },
    "gmail_vip_2fa": {
        "default_price_fen": 1699,
        "suggested_retail_fen": 2199,
        "agent_enabled": 1,
        "max_qty_per_order": 20,
        "min_upstream_reserve": 5,
    },
    "gmail_kr_aged_2fa": {
        "default_price_fen": 1749,
        "suggested_retail_fen": 2299,
        "agent_enabled": 1,
        "max_qty_per_order": 20,
        "min_upstream_reserve": 5,
    },
    "gpt_plus_apple_new": {
        "default_price_fen": 6299,
        "suggested_retail_fen": 6999,
        "agent_enabled": 0,
        "max_qty_per_order": 10,
        "min_upstream_reserve": 3,
    },
    "capcut_pro_1m_new": {
        "default_price_fen": 1499,
        "suggested_retail_fen": 1999,
        "agent_enabled": 1,
        "max_qty_per_order": 15,
        "min_upstream_reserve": 3,
    },
    "capcut_pro_6_7m": {
        "default_price_fen": 8499,
        "suggested_retail_fen": 9999,
        "agent_enabled": 1,
        "max_qty_per_order": 10,
        "min_upstream_reserve": 3,
    },
    "deepseek_api_30": {
        "default_price_fen": 3199,
        "suggested_retail_fen": 3999,
        "agent_enabled": 1,
        "max_qty_per_order": 20,
        "min_upstream_reserve": 5,
    },
    "gemini_api_vibi_10": {
        "default_price_fen": 2199,
        "suggested_retail_fen": 2999,
        "agent_enabled": 1,
        "max_qty_per_order": 20,
        "min_upstream_reserve": 5,
    },
    "minimax_300k": {
        "default_price_fen": 4999,
        "suggested_retail_fen": 5999,
        "agent_enabled": 1,
        "max_qty_per_order": 15,
        "min_upstream_reserve": 3,
    },
    "office_365_2y": {
        "default_price_fen": 3699,
        "suggested_retail_fen": 4999,
        "agent_enabled": 1,
        "max_qty_per_order": 15,
        "min_upstream_reserve": 5,
    },
    "meitu_vip_plus_30d": {
        "default_price_fen": 2999,
        "suggested_retail_fen": 3999,
        "agent_enabled": 1,
        "max_qty_per_order": 10,
        "min_upstream_reserve": 2,
    },
    "suno_pro_1m": {
        "default_price_fen": 4999,
        "suggested_retail_fen": 5999,
        "agent_enabled": 1,
        "max_qty_per_order": 10,
        "min_upstream_reserve": 3,
    },
    "perplexity_pro_1m": {
        "default_price_fen": 11999,
        "suggested_retail_fen": 13999,
        "agent_enabled": 0,
        "max_qty_per_order": 2,
        "min_upstream_reserve": 1,
    },
    "gpt_plus_24h": {
        "default_price_fen": 3199,
        "suggested_retail_fen": 3899,
        "agent_enabled": 0,
        "max_qty_per_order": 5,
        "min_upstream_reserve": 2,
    },
    "gpt_plus_king_30d": {
        "default_price_fen": 7199,
        "suggested_retail_fen": 7999,
        "agent_enabled": 0,
        "max_qty_per_order": 5,
        "min_upstream_reserve": 5,
    },
    "gpt_plus_student_4m": {
        "default_price_fen": 23499,
        "suggested_retail_fen": 25999,
        "agent_enabled": 0,
        "max_qty_per_order": 2,
        "min_upstream_reserve": 3,
    },
    "gpt_go_1m": {
        "default_price_fen": 2399,
        "suggested_retail_fen": 2899,
        "agent_enabled": 0,
        "max_qty_per_order": 10,
        "min_upstream_reserve": 5,
    },
    "gmail_aged_2010_2022": {
        "default_price_fen": 1249,
        "suggested_retail_fen": 1599,
        "agent_enabled": 1,
        "max_qty_per_order": 30,
        "min_upstream_reserve": 5,
    },
    "gmail_clean_aged_2fa": {
        "default_price_fen": 1549,
        "suggested_retail_fen": 1999,
        "agent_enabled": 1,
        "max_qty_per_order": 20,
        "min_upstream_reserve": 5,
    },
}

USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")


class AgentServiceError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400, *, agent_id: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.agent_id = agent_id


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(raw: str) -> bytes:
    padded = raw + "=" * ((4 - len(raw) % 4) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def _sku_category(sku_key: str) -> str:
    if sku_key.startswith(("gemini_api_", "codex_", "claude_", "deepseek_")):
        return "AI 开发 API"
    if sku_key.startswith(("ultra_", "gemini_")):
        return "Google / Gemini"
    if sku_key.startswith("gpt_"):
        return "ChatGPT"
    if sku_key.startswith("gmail_"):
        return "Gmail"
    if sku_key.startswith(("elevenlabs_", "minimax_", "suno_", "perplexity_")):
        return "语音 / 音乐 / 搜索"
    if sku_key.startswith(("capcut_", "canva_", "adobe_", "office_", "meitu_")):
        return "创意与办公"
    return "其他"


def _delivery_summary(sku: dict[str, Any]) -> str:
    product_type = sku.get("product_type")
    flow = sku.get("fulfillment_flow")
    eta_text = str(sku.get("eta_text") or "")
    if flow == "api_relay":
        return "提货后自动发放 API Key 与中转地址，即提即用"
    if product_type == "slot":
        return "买家在提货页提交自己邮箱，系统自动发起邀请"
    if "人工现配" in eta_text:
        return "买家提交后 24 小时内人工现配交付，请提前告知排单不可取消"
    return "买家打开提货页一键领号，系统自动发货"


def yuan_to_fen(amount_yuan: float | int | str) -> int:
    try:
        dec = Decimal(str(amount_yuan))
    except (InvalidOperation, ValueError) as exc:
        raise AgentServiceError("INVALID_AMOUNT", "金额格式不正确", 400) from exc
    if not dec.is_finite() or dec <= 0:
        raise AgentServiceError("INVALID_AMOUNT", "金额必须大于 0", 400)
    if dec > Decimal(MAX_TX_FEN) / Decimal("100"):
        raise AgentServiceError("AMOUNT_TOO_LARGE", "单笔金额不能超过 1,000,000 元", 400)
    fen = int((dec * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if fen <= 0:
        raise AgentServiceError("INVALID_AMOUNT", "金额换算后必须大于 0 分", 400)
    if fen > MAX_TX_FEN:
        raise AgentServiceError("AMOUNT_TOO_LARGE", "单笔金额不能超过 1,000,000 元", 400)
    return fen


def fen_to_yuan(fen: int) -> float:
    return round(int(fen) / 100.0, 2)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, salt_hex, dk_hex = stored_hash.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
    except (ValueError, AttributeError):
        return False
    derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return hmac.compare_digest(derived, expected)


def _generate_random_password(length: int = 12) -> str:
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def _mask_api_key(api_key: str) -> str:
    if len(api_key) <= 12:
        return api_key[:4] + "..."
    return f"{api_key[:10]}...{api_key[-4:]}"


def _normalize_ip_entries(raw: str) -> list[str]:
    if not raw or not raw.strip():
        return []
    cleaned = re.sub(r"[，；、]+", ",", raw.strip())
    parts = re.split(r"[\s,;]+", cleaned)
    return [item.strip() for item in parts if item.strip()]


def normalize_ip_whitelist(raw: str) -> str:
    entries = _normalize_ip_entries(raw)
    if not entries:
        return ""
    normalized: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        if "/" in entry:
            try:
                net = ipaddress.ip_network(entry, strict=False)
            except ValueError as exc:
                raise AgentServiceError(
                    "INVALID_IP_WHITELIST",
                    f"IP 白名单包含非法网段：{entry}（仅支持合法 IPv4、IPv6 或 CIDR 网段）",
                    400,
                ) from exc
            canonical = str(net)
        else:
            try:
                addr = ipaddress.ip_address(entry)
            except ValueError as exc:
                raise AgentServiceError(
                    "INVALID_IP_WHITELIST",
                    f"IP 白名单包含非法地址：{entry}（仅支持合法 IPv4、IPv6 或 CIDR 网段）",
                    400,
                ) from exc
            addr = getattr(addr, "ipv4_mapped", None) or addr
            canonical = str(addr)
        if canonical not in seen:
            seen.add(canonical)
            normalized.append(canonical)
    return ",".join(normalized)


def _ip_matches_whitelist(client_ip: str, whitelist_raw: str) -> bool:
    entries = _normalize_ip_entries(whitelist_raw)
    if not entries:
        return True
    clean_ip = (client_ip or "").strip()
    if not clean_ip:
        return False
    try:
        raw_addr = ipaddress.ip_address(clean_ip)
    except ValueError:
        return clean_ip in entries
    addr = getattr(raw_addr, "ipv4_mapped", None) or raw_addr
    for entry in entries:
        if entry == "*":
            return True
        if "/" in entry:
            try:
                net = ipaddress.ip_network(entry, strict=False)
                if (addr.version == net.version and addr in net) or (
                    raw_addr.version == net.version and raw_addr in net
                ):
                    return True
            except ValueError:
                continue
        else:
            try:
                entry_addr = ipaddress.ip_address(entry)
                entry_addr = getattr(entry_addr, "ipv4_mapped", None) or entry_addr
                if addr == entry_addr:
                    return True
            except ValueError:
                if clean_ip == entry:
                    return True
    return False


def _parse_timestamp_seconds(raw: Any) -> Optional[int]:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        val = int(float(text))
    except (TypeError, ValueError):
        return None
    if val > 10**12:
        val = val // 1000
    return val


def _compute_discounted_price_fen(default_price_fen: int, discount_bps: int) -> int:
    if default_price_fen <= 0:
        return 0
    val = (Decimal(default_price_fen) * Decimal(discount_bps) / Decimal(10000)).quantize(
        Decimal("1"),
        rounding=ROUND_HALF_UP,
    )
    return int(val)


class AgentService:
    def __init__(self, ledger: Ledger, settings: Settings, service: Service) -> None:
        self.ledger = ledger
        self.settings = settings
        self.service = service
        self._rate_lock = threading.Lock()
        self._rate_windows: dict[str, deque[float]] = defaultdict(deque)
        self._replay_lock = threading.Lock()
        self._replay_cache: dict[str, float] = {}
        self._login_lock = threading.Lock()
        self._login_failures: dict[tuple[str, str], deque[float]] = {}
        self._login_locked_until: dict[tuple[str, str], float] = {}
        self.ledger.seed_agent_catalog(SKUS, DEFAULT_AGENT_CATALOG)

    # ------------------------------------------------------------------
    # Key derivation, session tokens & authenticated secret storage
    # ------------------------------------------------------------------

    def _master_secret_bytes(self) -> bytes:
        dedicated = (self.settings.agent_master_secret or "").strip()
        if dedicated:
            return dedicated.encode("utf-8")
        admin_tok = (self.settings.admin_token or "").strip()
        if self.settings.execution_mode == "live":
            if admin_tok and admin_tok != "change-me":
                return admin_tok.encode("utf-8")
            raise RuntimeError("PLAN2_AGENT_MASTER_SECRET is required in live mode")
        return (admin_tok or "plan2-default-dev-secret").encode("utf-8")

    def _session_signing_key(self) -> bytes:
        return hmac.new(self._master_secret_bytes(), b"plan2-agent-session-v1", hashlib.sha256).digest()

    def _secret_cipher_keys(self) -> tuple[bytes, bytes]:
        base_key = hmac.new(self._master_secret_bytes(), b"plan2-agent-secret-v1", hashlib.sha256).digest()
        enc_key = hmac.new(base_key, b"enc", hashlib.sha256).digest()
        mac_key = hmac.new(base_key, b"mac", hashlib.sha256).digest()
        return enc_key, mac_key

    def encrypt_api_secret(self, plaintext: str) -> str:
        enc_key, mac_key = self._secret_cipher_keys()
        nonce = secrets.token_bytes(16)
        raw = plaintext.encode("utf-8")
        stream = self._keystream(enc_key, nonce, len(raw))
        ciphertext = bytes(a ^ b for a, b in zip(raw, stream))
        tag = hmac.new(mac_key, b"v1" + nonce + ciphertext, hashlib.sha256).digest()
        return "v1:" + _b64url_encode(nonce + ciphertext + tag)

    def decrypt_api_secret(self, token: str) -> str:
        if not token or not token.startswith("v1:"):
            raise AgentServiceError("API_SECRET_INVALID", "代理 API 密钥状态异常，请重新重置密钥", 500)
        try:
            blob = _b64url_decode(token[3:])
        except Exception as exc:
            raise AgentServiceError("API_SECRET_INVALID", "代理 API 密钥解码失败", 500) from exc
        if len(blob) < 48:
            raise AgentServiceError("API_SECRET_INVALID", "代理 API 密钥损坏", 500)
        nonce = blob[:16]
        tag = blob[-32:]
        ciphertext = blob[16:-32]
        enc_key, mac_key = self._secret_cipher_keys()
        expected_tag = hmac.new(mac_key, b"v1" + nonce + ciphertext, hashlib.sha256).digest()
        if not hmac.compare_digest(tag, expected_tag):
            raise AgentServiceError("API_SECRET_INVALID", "代理 API 密钥校验失败", 500)
        stream = self._keystream(enc_key, nonce, len(ciphertext))
        plaintext = bytes(a ^ b for a, b in zip(ciphertext, stream))
        return plaintext.decode("utf-8")

    @staticmethod
    def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
        blocks: list[bytes] = []
        counter = 0
        total = 0
        while total < length:
            block = hmac.new(enc_key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest()
            blocks.append(block)
            total += len(block)
            counter += 1
        return b"".join(blocks)[:length]

    def issue_session_token(self, agent_id: str, token_version: int) -> tuple[str, str]:
        now_ts = int(time.time())
        exp_ts = now_ts + 7 * 86400
        payload = {"sub": agent_id, "ver": int(token_version), "exp": exp_ts}
        payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
        sig = hmac.new(self._session_signing_key(), payload_b64.encode("ascii"), hashlib.sha256).digest()
        token = f"{payload_b64}.{_b64url_encode(sig)}"
        expires_at = datetime.fromtimestamp(exp_ts, tz=timezone.utc).astimezone().isoformat(timespec="seconds")
        return token, expires_at

    def verify_session_token(self, token: str) -> dict[str, Any]:
        clean = (token or "").strip()
        if not clean or clean == self.settings.admin_token or "." not in clean:
            raise AgentServiceError("AGENT_UNAUTHORIZED", "代理登录态无效，请重新登录", 401)
        parts = clean.split(".", 1)
        if len(parts) != 2:
            raise AgentServiceError("AGENT_UNAUTHORIZED", "代理登录态无效，请重新登录", 401)
        payload_b64, sig_b64 = parts
        expected_sig = hmac.new(
            self._session_signing_key(),
            payload_b64.encode("ascii"),
            hashlib.sha256,
        ).digest()
        try:
            provided_sig = _b64url_decode(sig_b64)
        except Exception as exc:
            raise AgentServiceError("AGENT_UNAUTHORIZED", "代理登录态无效，请重新登录", 401) from exc
        if not hmac.compare_digest(expected_sig, provided_sig):
            raise AgentServiceError("AGENT_UNAUTHORIZED", "代理登录态校验失败，请重新登录", 401)
        try:
            payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        except Exception as exc:
            raise AgentServiceError("AGENT_UNAUTHORIZED", "代理登录态格式错误，请重新登录", 401) from exc
        agent_id = str(payload.get("sub") or "")
        token_ver = payload.get("ver")
        exp_ts = payload.get("exp")
        if not agent_id or not isinstance(exp_ts, int) or exp_ts < int(time.time()):
            raise AgentServiceError("AGENT_TOKEN_EXPIRED", "登录态已过期，请重新登录", 401)
        row = self._get_agent_row(agent_id)
        if not row:
            raise AgentServiceError("AGENT_UNAUTHORIZED", "代理账号不存在", 401)
        if row["status"] != "active":
            raise AgentServiceError("AGENT_FROZEN", "代理账号已被冻结，请联系管理员", 401)
        if int(row["token_version"]) != int(token_ver):
            raise AgentServiceError("AGENT_TOKEN_REVOKED", "登录态已失效，请重新登录", 401)
        return row

    def _generate_api_credentials(self) -> tuple[str, str, str, str, str]:
        api_key = f"agk_{secrets.token_hex(16)}"
        api_key_hash = hashlib.sha256(api_key.encode("utf-8")).hexdigest()
        api_key_masked = _mask_api_key(api_key)
        api_secret = f"ags_{secrets.token_hex(24)}"
        api_secret_enc = self.encrypt_api_secret(api_secret)
        return api_key, api_key_hash, api_key_masked, api_secret, api_secret_enc

    def _portal_url(self) -> str:
        return self.settings.public_base_url.rstrip("/") + "/agent"

    def _api_base_url(self) -> str:
        return self.settings.public_base_url.rstrip("/")

    # ------------------------------------------------------------------
    # Runtime settings helpers (fx_rate, recharge_guide)
    # ------------------------------------------------------------------

    def get_fx_rate(self) -> float:
        raw = self.ledger.get_runtime_settings().get("agent_fx_rate")
        if raw:
            try:
                val = float(raw)
                if val > 0:
                    return round(val, 4)
            except ValueError:
                pass
        return DEFAULT_AGENT_FX_RATE

    def get_recharge_guide(self) -> str:
        raw = self.ledger.get_runtime_settings().get("agent_recharge_guide")
        return raw if raw else DEFAULT_AGENT_RECHARGE_GUIDE

    # ------------------------------------------------------------------
    # Row lookups & formatters
    # ------------------------------------------------------------------

    def _get_agent_row(self, agent_id: str) -> Optional[dict[str, Any]]:
        with closing(self.ledger.connect()) as conn:
            row = conn.execute("SELECT * FROM agents WHERE agent_id=?", (agent_id,)).fetchone()
        return dict(row) if row else None

    def _get_agent_by_username(self, username: str) -> Optional[dict[str, Any]]:
        clean = (username or "").strip().lower()
        with closing(self.ledger.connect()) as conn:
            row = conn.execute("SELECT * FROM agents WHERE username=?", (clean,)).fetchone()
        return dict(row) if row else None

    def _get_agent_by_api_key(self, api_key: str) -> Optional[dict[str, Any]]:
        clean = (api_key or "").strip()
        if not clean:
            return None
        key_hash = hashlib.sha256(clean.encode("utf-8")).hexdigest()
        with closing(self.ledger.connect()) as conn:
            row = conn.execute("SELECT * FROM agents WHERE api_key_hash=?", (key_hash,)).fetchone()
        return dict(row) if row else None

    def _agent_order_stats(self, agent_ids: Optional[list[str]] = None) -> dict[str, dict[str, int]]:
        today = now_iso()[:10]
        with closing(self.ledger.connect()) as conn:
            if agent_ids is not None:
                if not agent_ids:
                    return {}
                placeholders = ",".join("?" for _ in agent_ids)
                rows = conn.execute(
                    f"""SELECT agent_id,
                               COUNT(*) AS total_orders,
                               SUM(CASE WHEN substr(created_at, 1, 10) = ? THEN 1 ELSE 0 END) AS today_orders,
                               COALESCE(SUM(CASE WHEN substr(created_at, 1, 10) = ? THEN (total_fen - refunded_fen) ELSE 0 END), 0) AS today_spent_fen
                        FROM agent_orders
                        WHERE agent_id IN ({placeholders})
                        GROUP BY agent_id""",
                    (today, today, *agent_ids),
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT agent_id,
                              COUNT(*) AS total_orders,
                              SUM(CASE WHEN substr(created_at, 1, 10) = ? THEN 1 ELSE 0 END) AS today_orders,
                              COALESCE(SUM(CASE WHEN substr(created_at, 1, 10) = ? THEN (total_fen - refunded_fen) ELSE 0 END), 0) AS today_spent_fen
                       FROM agent_orders
                       GROUP BY agent_id""",
                    (today, today),
                ).fetchall()
        return {
            row["agent_id"]: {
                "order_count": int(row["total_orders"] or 0),
                "today_orders_count": int(row["today_orders"] or 0),
                "today_spent_fen": int(row["today_spent_fen"] or 0),
            }
            for row in rows
        }

    def format_agent(
        self,
        row: dict[str, Any],
        stats: Optional[dict[str, int]] = None,
        *,
        include_admin_note: bool = False,
    ) -> dict[str, Any]:
        if stats is None:
            stats = self._agent_order_stats([row["agent_id"]]).get(row["agent_id"], {})
        order_count = int(stats.get("order_count", 0))
        today_orders_count = int(stats.get("today_orders_count", 0))
        today_spent_fen = int(stats.get("today_spent_fen", 0))
        balance_fen = int(row["balance_fen"])
        tip = row.get("custom_aftersales_tip") or ""
        payload = {
            "agent_id": row["agent_id"],
            "username": row["username"],
            "display_name": row["display_name"],
            "name": row["display_name"],
            "tier": row["tier"],
            "status": row["status"],
            "balance_fen": balance_fen,
            "balance_yuan": fen_to_yuan(balance_fen),
            "total_recharged_fen": int(row["total_recharged_fen"]),
            "total_spent_fen": int(row["total_spent_fen"]),
            "total_refunded_fen": int(row["total_refunded_fen"]),
            "order_count": order_count,
            "orders_count": order_count,
            "today_orders_count": today_orders_count,
            "today_spent_fen": today_spent_fen,
            "allow_self_refund_unused": bool(row["allow_self_refund_unused"]),
            "require_api_signature": bool(row["require_api_signature"]),
            "api_key_masked": row.get("api_key_masked") or "",
            "api_key_prefix": row.get("api_key_masked") or "",
            "api_enabled": bool(row["api_enabled"]),
            "ip_whitelist": row.get("ip_whitelist") or "",
            "rate_limit_rpm": int(row["rate_limit_rpm"]),
            "discount_bps": int(row["discount_bps"]),
            "contact": row.get("contact") or "",
            "custom_aftersales_tip": tip,
            "custom_aftersale_hint": tip,
            "last_active_at": row.get("last_active_at"),
            "last_login_at": row.get("last_active_at"),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
        if include_admin_note:
            payload["note"] = row.get("note") or ""
        return payload

    def _sku_est_cost_fen(
        self,
        sku_key: str,
        fx_rate: float,
        *,
        sku_map: Optional[dict[str, dict[str, Any]]] = None,
        cached_catalog: Optional[dict[str, dict[str, Any]]] = None,
    ) -> tuple[float, Optional[float], Optional[float], Optional[int], int]:
        sku_meta = SKUS.get(sku_key) or {}
        sku_row = (sku_map or {}).get(sku_key) or self.ledger.get_sku(sku_key) or sku_meta
        ref_usd = float(sku_row.get("reference_price_usd") or sku_meta.get("reference_price_usd") or 0.0)
        upstream_info = self.service.get_cached_upstream_sku_info(
            sku_key,
            sku_map=sku_map,
            cached_catalog=cached_catalog,
        )
        upstream_price_usd = upstream_info["upstream_price_usd"]
        max_cost_usd = upstream_info["max_cost_usd"]
        upstream_available = upstream_info["upstream_available"]
        cost_usd = upstream_price_usd if upstream_price_usd is not None else ref_usd
        est_cost_fen = int(
            (Decimal(str(cost_usd)) * Decimal(str(fx_rate)) * Decimal("100")).quantize(
                Decimal("1"),
                rounding=ROUND_HALF_UP,
            )
        )
        return ref_usd, upstream_price_usd, max_cost_usd, upstream_available, est_cost_fen

    # ------------------------------------------------------------------
    # Admin Dashboard & Agents CRUD
    # ------------------------------------------------------------------

    def get_admin_summary(self) -> dict[str, Any]:
        today = now_iso()[:10]
        fx_rate = self.get_fx_rate()
        sku_map = self.ledger.get_all_skus()
        cached_catalog = self.service.get_cached_upstream_catalog()
        with closing(self.ledger.connect()) as conn:
            agent_agg = conn.execute(
                """SELECT COUNT(*) AS total_agents,
                          COALESCE(SUM(CASE WHEN status='active' THEN 1 ELSE 0 END), 0) AS active_agents,
                          COALESCE(SUM(CASE WHEN status='frozen' THEN 1 ELSE 0 END), 0) AS frozen_agents,
                          COALESCE(SUM(balance_fen), 0) AS total_balance_fen
                   FROM agents"""
            ).fetchone()
            today_orders = conn.execute(
                """SELECT sku_key, quantity, total_fen, refunded_fen, unit_price_fen
                   FROM agent_orders
                   WHERE substr(created_at, 1, 10) = ?""",
                (today,),
            ).fetchall()
            today_recharged = conn.execute(
                """SELECT COALESCE(SUM(delta_fen), 0) AS total_recharged
                   FROM agent_wallet_ledger
                   WHERE entry_type='recharge' AND substr(created_at, 1, 10) = ?""",
                (today,),
            ).fetchone()
            open_sku_row = conn.execute(
                """SELECT COUNT(*) AS cnt FROM agent_sku_catalog
                   WHERE agent_enabled=1 AND default_price_fen > 0"""
            ).fetchone()
            enabled_catalog_rows = conn.execute(
                """SELECT sku_key, default_price_fen FROM agent_sku_catalog
                   WHERE agent_enabled=1"""
            ).fetchall()

        today_orders_count = len(today_orders)
        today_revenue_fen = 0
        today_est_cost_fen = 0
        cost_cache: dict[str, int] = {}
        for row in today_orders:
            net_fen = max(0, int(row["total_fen"]) - int(row["refunded_fen"]))
            today_revenue_fen += net_fen
            unit_fen = int(row["unit_price_fen"])
            refunded_qty = int(row["refunded_fen"]) // unit_fen if unit_fen > 0 else 0
            net_qty = max(0, int(row["quantity"]) - refunded_qty)
            if net_qty > 0:
                sku_key = row["sku_key"]
                if sku_key not in cost_cache:
                    _, _, _, _, est_cost = self._sku_est_cost_fen(
                        sku_key,
                        fx_rate,
                        sku_map=sku_map,
                        cached_catalog=cached_catalog,
                    )
                    cost_cache[sku_key] = est_cost
                today_est_cost_fen += cost_cache[sku_key] * net_qty

        today_est_profit_fen = today_revenue_fen - today_est_cost_fen
        open_sku_count = int(open_sku_row["cnt"] or 0)
        inverted_enabled_count = 0
        for cat_row in enabled_catalog_rows:
            sku_key = cat_row["sku_key"]
            if sku_key not in SKUS:
                continue
            if sku_key not in cost_cache:
                _, _, _, _, est_cost = self._sku_est_cost_fen(
                    sku_key,
                    fx_rate,
                    sku_map=sku_map,
                    cached_catalog=cached_catalog,
                )
                cost_cache[sku_key] = est_cost
            if int(cat_row["default_price_fen"]) < cost_cache[sku_key]:
                inverted_enabled_count += 1
        recharge_guide_configured = bool(
            (self.ledger.get_runtime_settings().get("agent_recharge_guide") or "").strip()
        )
        return {
            "total_agents": int(agent_agg["total_agents"] or 0),
            "active_agents": int(agent_agg["active_agents"] or 0),
            "frozen_agents": int(agent_agg["frozen_agents"] or 0),
            "total_balance_fen": int(agent_agg["total_balance_fen"] or 0),
            "today_orders_count": today_orders_count,
            "today_revenue_fen": today_revenue_fen,
            "today_recharged_fen": int(today_recharged["total_recharged"] or 0),
            "today_est_profit_fen": today_est_profit_fen,
            "today_profit_fen": today_est_profit_fen,
            "fx_rate": fx_rate,
            "open_sku_count": open_sku_count,
            "enabled_skus_count": open_sku_count,
            "inverted_enabled_count": inverted_enabled_count,
            "recharge_guide_configured": recharge_guide_configured,
        }

    def list_agents(self, *, status: Optional[str] = None, q: Optional[str] = None) -> dict[str, Any]:
        clauses: list[str] = []
        params: list[Any] = []
        if status and status.strip():
            clauses.append("status=?")
            params.append(status.strip().lower())
        if q and q.strip():
            pattern = f"%{q.strip()}%"
            clauses.append("(agent_id LIKE ? OR username LIKE ? OR display_name LIKE ? OR contact LIKE ? OR note LIKE ?)")
            params.extend([pattern] * 5)
        where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with closing(self.ledger.connect()) as conn:
            rows = conn.execute(
                f"SELECT * FROM agents{where_sql} ORDER BY created_at DESC, agent_id DESC",
                tuple(params),
            ).fetchall()
        agent_rows = [dict(r) for r in rows]
        stats_map = self._agent_order_stats([r["agent_id"] for r in agent_rows])
        items = [
            self.format_agent(r, stats=stats_map.get(r["agent_id"], {}), include_admin_note=True)
            for r in agent_rows
        ]
        return {
            "summary": self.get_admin_summary(),
            "items": items,
        }

    def create_agent(
        self,
        *,
        username: str,
        display_name: str,
        password: Optional[str] = None,
        tier: str = "silver",
        discount_bps: int = 10000,
        allow_self_refund_unused: bool = True,
        require_api_signature: bool = False,
        api_enabled: bool = True,
        ip_whitelist: str = "",
        rate_limit_rpm: int = 120,
        contact: str = "",
        custom_aftersales_tip: str = "",
        note: str = "",
    ) -> dict[str, Any]:
        clean_username = (username or "").strip().lower()
        if not USERNAME_RE.fullmatch(clean_username):
            raise AgentServiceError(
                "INVALID_USERNAME",
                "用户名需为 2-64 位小写字母、数字、点、下划线或连字符，且以字母或数字开头",
                400,
            )
        clean_display = (display_name or "").strip() or clean_username
        clean_tier = (tier or "silver").strip().lower()
        if clean_tier not in AGENT_TIERS:
            raise AgentServiceError("INVALID_TIER", "代理等级仅支持 bronze、silver、gold、vip", 400)
        if discount_bps < 5000 or discount_bps > 15000:
            raise AgentServiceError("INVALID_DISCOUNT", "折扣系数须在 5000 到 15000 之间", 400)
        raw_password = (password or "").strip() or _generate_random_password(12)
        if len(raw_password) < 6:
            raise AgentServiceError("WEAK_PASSWORD", "代理登录密码至少 6 位", 400)
        clean_ip_whitelist = normalize_ip_whitelist(ip_whitelist)

        agent_id = f"AGT-{secrets.token_hex(4).upper()}"
        pwd_hash = hash_password(raw_password)
        api_key, api_key_hash, api_key_masked, api_secret, api_secret_enc = self._generate_api_credentials()
        ts = now_iso()
        try:
            with self.ledger.transaction(immediate=True) as conn:
                existing = conn.execute("SELECT 1 FROM agents WHERE username=?", (clean_username,)).fetchone()
                if existing:
                    raise AgentServiceError("DUPLICATE_USERNAME", f"用户名 {clean_username} 已存在", 409)
                conn.execute(
                    """INSERT INTO agents(
                        agent_id, username, display_name, password_hash, token_version,
                        tier, status, balance_fen, total_recharged_fen, total_spent_fen,
                        total_refunded_fen, discount_bps, allow_self_refund_unused,
                        require_api_signature, api_enabled, api_key_hash, api_key_masked,
                        api_secret_enc, ip_whitelist, rate_limit_rpm, contact,
                        custom_aftersales_tip, note, last_active_at, created_at, updated_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        agent_id,
                        clean_username,
                        clean_display,
                        pwd_hash,
                        1,
                        clean_tier,
                        "active",
                        0,
                        0,
                        0,
                        0,
                        int(discount_bps),
                        1 if allow_self_refund_unused else 0,
                        1 if require_api_signature else 0,
                        1 if api_enabled else 0,
                        api_key_hash,
                        api_key_masked,
                        api_secret_enc,
                        clean_ip_whitelist,
                        int(rate_limit_rpm),
                        (contact or "").strip(),
                        (custom_aftersales_tip or "").strip(),
                        (note or "").strip(),
                        None,
                        ts,
                        ts,
                    ),
                )
                row = dict(conn.execute("SELECT * FROM agents WHERE agent_id=?", (agent_id,)).fetchone())
        except sqlite3.IntegrityError as exc:
            raise AgentServiceError("DUPLICATE_USERNAME", f"用户名 {clean_username} 已存在", 409) from exc

        return {
            "agent": self.format_agent(
                row,
                stats={"order_count": 0, "today_orders_count": 0, "today_spent_fen": 0},
                include_admin_note=True,
            ),
            "credentials": {
                "username": clean_username,
                "password": raw_password,
                "api_key": api_key,
                "api_secret": api_secret,
                "portal_url": self._portal_url(),
            },
        }

    def update_agent(self, agent_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        with self.ledger.transaction(immediate=True) as conn:
            row = conn.execute("SELECT * FROM agents WHERE agent_id=?", (agent_id,)).fetchone()
            if not row:
                raise AgentServiceError("AGENT_NOT_FOUND", "未找到该代理账号", 404)
            current = dict(row)
            set_clauses: list[str] = []
            params: list[Any] = []
            bump_token_version = False

            if "display_name" in updates and updates["display_name"] is not None:
                val = str(updates["display_name"]).strip()
                if val:
                    set_clauses.append("display_name=?")
                    params.append(val)
            if "tier" in updates and updates["tier"] is not None:
                tier = str(updates["tier"]).strip().lower()
                if tier not in AGENT_TIERS:
                    raise AgentServiceError("INVALID_TIER", "代理等级仅支持 bronze、silver、gold、vip", 400)
                set_clauses.append("tier=?")
                params.append(tier)
            if "status" in updates and updates["status"] is not None:
                new_status = str(updates["status"]).strip().lower()
                if new_status not in AGENT_STATUSES:
                    raise AgentServiceError("INVALID_STATUS", "代理状态仅支持 active 或 frozen", 400)
                set_clauses.append("status=?")
                params.append(new_status)
                if new_status == "frozen" and current["status"] != "frozen":
                    bump_token_version = True
            if "discount_bps" in updates and updates["discount_bps"] is not None:
                bps = int(updates["discount_bps"])
                if bps < 5000 or bps > 15000:
                    raise AgentServiceError("INVALID_DISCOUNT", "折扣系数须在 5000 到 15000 之间", 400)
                set_clauses.append("discount_bps=?")
                params.append(bps)
            for bool_field in ("allow_self_refund_unused", "require_api_signature", "api_enabled"):
                if bool_field in updates and updates[bool_field] is not None:
                    set_clauses.append(f"{bool_field}=?")
                    params.append(1 if updates[bool_field] else 0)
            if "rate_limit_rpm" in updates and updates["rate_limit_rpm"] is not None:
                rpm = int(updates["rate_limit_rpm"])
                if rpm < 1 or rpm > 6000:
                    raise AgentServiceError("INVALID_RATE_LIMIT", "频率限制须在 1 到 6000 RPM 之间", 400)
                set_clauses.append("rate_limit_rpm=?")
                params.append(rpm)
            if "ip_whitelist" in updates and updates["ip_whitelist"] is not None:
                set_clauses.append("ip_whitelist=?")
                params.append(normalize_ip_whitelist(str(updates["ip_whitelist"])))
            for str_field in ("contact", "custom_aftersales_tip", "note"):
                if str_field in updates and updates[str_field] is not None:
                    set_clauses.append(f"{str_field}=?")
                    params.append(str(updates[str_field]).strip())
            if bump_token_version:
                set_clauses.append("token_version=token_version+1")
            set_clauses.append("updated_at=?")
            params.append(now_iso())
            params.append(agent_id)
            conn.execute(f"UPDATE agents SET {', '.join(set_clauses)} WHERE agent_id=?", tuple(params))
            updated = dict(conn.execute("SELECT * FROM agents WHERE agent_id=?", (agent_id,)).fetchone())
        return {"agent": self.format_agent(updated, include_admin_note=True)}

    def reset_agent_credentials(
        self,
        agent_id: str,
        *,
        reset_password: bool = True,
        new_password: Optional[str] = None,
        reset_api_keys: bool = True,
    ) -> dict[str, Any]:
        if not reset_password and not reset_api_keys:
            raise AgentServiceError("NOTHING_TO_RESET", "请至少选择重置登录密码或 API 密钥之一", 400)
        with self.ledger.transaction(immediate=True) as conn:
            row = conn.execute("SELECT * FROM agents WHERE agent_id=?", (agent_id,)).fetchone()
            if not row:
                raise AgentServiceError("AGENT_NOT_FOUND", "未找到该代理账号", 404)
            current = dict(row)
            set_clauses: list[str] = []
            params: list[Any] = []
            returned_password: Optional[str] = None
            returned_api_key = ""
            returned_api_secret = ""

            if reset_password:
                raw_password = (new_password or "").strip() or _generate_random_password(12)
                if len(raw_password) < 6:
                    raise AgentServiceError("WEAK_PASSWORD", "代理登录密码至少 6 位", 400)
                set_clauses.append("password_hash=?")
                params.append(hash_password(raw_password))
                set_clauses.append("token_version=token_version+1")
                returned_password = raw_password

            if reset_api_keys:
                api_key, api_key_hash, api_key_masked, api_secret, api_secret_enc = self._generate_api_credentials()
                set_clauses.append("api_key_hash=?")
                params.append(api_key_hash)
                set_clauses.append("api_key_masked=?")
                params.append(api_key_masked)
                set_clauses.append("api_secret_enc=?")
                params.append(api_secret_enc)
                returned_api_key = api_key
                returned_api_secret = api_secret

            set_clauses.append("updated_at=?")
            params.append(now_iso())
            params.append(agent_id)
            conn.execute(f"UPDATE agents SET {', '.join(set_clauses)} WHERE agent_id=?", tuple(params))
            updated = dict(conn.execute("SELECT * FROM agents WHERE agent_id=?", (agent_id,)).fetchone())

        creds: dict[str, Any] = {
            "username": current["username"],
            "api_key": returned_api_key,
            "api_secret": returned_api_secret,
            "portal_url": self._portal_url(),
        }
        if returned_password is not None:
            creds["password"] = returned_password
        return {"agent": self.format_agent(updated, include_admin_note=True), "credentials": creds}

    # ------------------------------------------------------------------
    # Wallet Adjustments & Ledger
    # ------------------------------------------------------------------

    def adjust_wallet(
        self,
        agent_id: str,
        *,
        entry_type: str,
        amount_yuan: Optional[float] = None,
        amount_fen: Optional[int] = None,
        ref_no: str,
        payment_method: str = "alipay",
        note: str = "",
        operator: str = "admin",
    ) -> dict[str, Any]:
        raw_type = (entry_type or "").strip().lower()
        type_map = {
            "recharge": ("recharge", 1),
            "adjust_credit": ("adjust_credit", 1),
            "adjust_plus": ("adjust_credit", 1),
            "adjust_debit": ("adjust_debit", -1),
            "adjust_minus": ("adjust_debit", -1),
        }
        if raw_type not in type_map:
            raise AgentServiceError(
                "INVALID_ENTRY_TYPE",
                "调账类型仅支持 recharge、adjust_credit 或 adjust_debit",
                400,
            )
        canonical_type, sign = type_map[raw_type]
        if amount_fen is not None and amount_yuan is not None:
            fen_from_int = int(amount_fen)
            if fen_from_int <= 0:
                raise AgentServiceError("INVALID_AMOUNT", "金额必须大于 0", 400)
            if fen_from_int > MAX_TX_FEN:
                raise AgentServiceError("AMOUNT_TOO_LARGE", "单笔金额不能超过 1,000,000 元", 400)
            fen_from_yuan = yuan_to_fen(amount_yuan)
            if fen_from_int != fen_from_yuan:
                raise AgentServiceError(
                    "AMOUNT_MISMATCH",
                    f"amount_fen({fen_from_int}) 与 amount_yuan({amount_yuan} -> {fen_from_yuan}分) 换算不一致，请核对后重试",
                    400,
                )
            abs_fen = fen_from_int
        elif amount_fen is not None:
            abs_fen = int(amount_fen)
            if abs_fen <= 0:
                raise AgentServiceError("INVALID_AMOUNT", "金额必须大于 0", 400)
            if abs_fen > MAX_TX_FEN:
                raise AgentServiceError("AMOUNT_TOO_LARGE", "单笔金额不能超过 1,000,000 元", 400)
        elif amount_yuan is not None:
            abs_fen = yuan_to_fen(amount_yuan)
        else:
            raise AgentServiceError("INVALID_AMOUNT", "请提供充值或调账金额", 400)
        clean_ref = (ref_no or "").strip()
        if not clean_ref:
            raise AgentServiceError("REF_NO_REQUIRED", "请填写唯一流水号/交易单号以防重复入账", 400)
        clean_method = (payment_method or "manual").strip().lower() or "manual"
        delta_fen = sign * abs_fen
        ts = now_iso()

        try:
            with self.ledger.transaction(immediate=True) as conn:
                row = conn.execute("SELECT * FROM agents WHERE agent_id=?", (agent_id,)).fetchone()
                if not row:
                    raise AgentServiceError("AGENT_NOT_FOUND", "未找到该代理账号", 404)
                if canonical_type == "recharge":
                    global_dup = conn.execute(
                        """SELECT l.ledger_id, l.agent_id, a.display_name AS agent_name, a.username AS agent_username
                           FROM agent_wallet_ledger l
                           LEFT JOIN agents a ON a.agent_id = l.agent_id
                           WHERE l.entry_type = 'recharge' AND LOWER(l.ref_no) = LOWER(?)
                           LIMIT 1""",
                        (clean_ref,),
                    ).fetchone()
                    if global_dup:
                        if str(global_dup["agent_id"]) == str(agent_id):
                            raise AgentServiceError(
                                "DUPLICATE_REF_NO",
                                f"流水号 {clean_ref} 已入账，已拦截防重复操作",
                                409,
                            )
                        other_label = (
                            global_dup["agent_name"]
                            or global_dup["agent_username"]
                            or global_dup["agent_id"]
                        )
                        raise AgentServiceError(
                            "DUPLICATE_REF_NO_OTHER_AGENT",
                            f"交易单号 {clean_ref} 已给其他代理（{other_label}）入账，已拦截以防重复充值",
                            409,
                        )
                dup = conn.execute(
                    "SELECT ledger_id FROM agent_wallet_ledger WHERE agent_id=? AND ref_no=?",
                    (agent_id, clean_ref),
                ).fetchone()
                if dup:
                    raise AgentServiceError(
                        "DUPLICATE_REF_NO",
                        f"流水号 {clean_ref} 已入账，已拦截防重复操作",
                        409,
                    )
                balance_before = int(row["balance_fen"])
                balance_after = balance_before + delta_fen
                if balance_after < 0:
                    raise AgentServiceError(
                        "INSUFFICIENT_BALANCE",
                        f"当前可用余额 ¥{fen_to_yuan(balance_before):.2f} 不足扣减 ¥{fen_to_yuan(abs_fen):.2f}",
                        400,
                    )
                if balance_after > MAX_BALANCE_FEN:
                    raise AgentServiceError(
                        "BALANCE_LIMIT_EXCEEDED",
                        "代理账户余额超出系统安全上限，请核对充值金额",
                        400,
                    )
                if canonical_type == "recharge":
                    conn.execute(
                        """UPDATE agents
                           SET balance_fen=?, total_recharged_fen=total_recharged_fen+?, updated_at=?
                           WHERE agent_id=?""",
                        (balance_after, abs_fen, ts, agent_id),
                    )
                else:
                    conn.execute(
                        "UPDATE agents SET balance_fen=?, updated_at=? WHERE agent_id=?",
                        (balance_after, ts, agent_id),
                    )
                cur = conn.execute(
                    """INSERT INTO agent_wallet_ledger(
                        agent_id, entry_type, delta_fen, balance_before_fen, balance_after_fen,
                        ref_no, payment_method, related_order_id, operator, note, created_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        agent_id,
                        canonical_type,
                        delta_fen,
                        balance_before,
                        balance_after,
                        clean_ref,
                        clean_method,
                        "",
                        operator,
                        (note or "").strip(),
                        ts,
                    ),
                )
                ledger_row = dict(
                    conn.execute(
                        "SELECT * FROM agent_wallet_ledger WHERE ledger_id=?",
                        (cur.lastrowid,),
                    ).fetchone()
                )
                updated_agent = dict(conn.execute("SELECT * FROM agents WHERE agent_id=?", (agent_id,)).fetchone())
        except sqlite3.IntegrityError as exc:
            raise AgentServiceError(
                "DUPLICATE_REF_NO",
                f"流水号 {clean_ref} 已入账，已拦截防重复操作",
                409,
            ) from exc

        return {
            "agent": self.format_agent(updated_agent, include_admin_note=True),
            "ledger": self._format_ledger_row(
                ledger_row,
                agent_name=updated_agent["display_name"],
                agent_username=updated_agent["username"],
            ),
        }

    @staticmethod
    def _format_ledger_row(
        row: dict[str, Any],
        *,
        agent_name: str = "",
        agent_username: str = "",
    ) -> dict[str, Any]:
        related = row.get("related_order_id") or ""
        return {
            "ledger_id": int(row["ledger_id"]),
            "agent_id": row["agent_id"],
            "agent_name": agent_name or row.get("agent_name") or "",
            "agent_display_name": agent_name or row.get("agent_name") or "",
            "agent_username": agent_username or row.get("agent_username") or "",
            "entry_type": row["entry_type"],
            "delta_fen": int(row["delta_fen"]),
            "balance_before_fen": int(row["balance_before_fen"]),
            "balance_after_fen": int(row["balance_after_fen"]),
            "ref_no": row["ref_no"],
            "payment_method": row["payment_method"],
            "related_order_id": related,
            "related_order_no": related,
            "operator": row["operator"],
            "note": row["note"],
            "created_at": row["created_at"],
        }

    def list_ledger(
        self,
        *,
        agent_id: Optional[str] = None,
        entry_type: Optional[str] = None,
        q: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        clauses: list[str] = []
        params: list[Any] = []
        if agent_id and agent_id.strip():
            clauses.append("l.agent_id = ?")
            params.append(agent_id.strip())
        if entry_type and entry_type.strip():
            alias_map = {
                "order_debit": "debit",
                "refund_unused": "refund",
                "adjust_plus": "adjust_credit",
                "adjust_minus": "adjust_debit",
            }
            raw_et = entry_type.strip().lower()
            clauses.append("l.entry_type = ?")
            params.append(alias_map.get(raw_et, raw_et))
        if q and q.strip():
            pattern = f"%{q.strip()}%"
            clauses.append("(l.ref_no LIKE ? OR l.related_order_id LIKE ? OR l.note LIKE ? OR a.username LIKE ? OR a.display_name LIKE ?)")
            params.extend([pattern] * 5)
        where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        safe_limit = max(1, min(int(limit), 200))
        safe_offset = max(0, int(offset))
        with closing(self.ledger.connect()) as conn:
            total = int(
                conn.execute(
                    f"SELECT COUNT(*) AS cnt FROM agent_wallet_ledger l LEFT JOIN agents a ON a.agent_id = l.agent_id{where_sql}",
                    tuple(params),
                ).fetchone()["cnt"]
            )
            rows = conn.execute(
                f"""SELECT l.*, a.display_name AS agent_name, a.username AS agent_username
                    FROM agent_wallet_ledger l
                    LEFT JOIN agents a ON a.agent_id = l.agent_id
                    {where_sql}
                    ORDER BY l.ledger_id DESC
                    LIMIT ? OFFSET ?""",
                (*params, safe_limit, safe_offset),
            ).fetchall()
        return {
            "total": total,
            "items": [self._format_ledger_row(dict(r)) for r in rows],
        }

    # ------------------------------------------------------------------
    # Pricing & Per-Agent Overrides
    # ------------------------------------------------------------------

    def get_admin_pricing(self) -> dict[str, Any]:
        fx_rate = self.get_fx_rate()
        recharge_guide = self.get_recharge_guide()
        sku_map = self.ledger.get_all_skus()
        cached_catalog = self.service.get_cached_upstream_catalog()
        with closing(self.ledger.connect()) as conn:
            catalog_rows = {
                r["sku_key"]: dict(r)
                for r in conn.execute("SELECT * FROM agent_sku_catalog").fetchall()
            }
        items: list[dict[str, Any]] = []
        for sku_key, sku_meta in SKUS.items():
            cat = catalog_rows.get(sku_key) or {
                "sku_key": sku_key,
                "default_price_fen": 0,
                "suggested_retail_fen": 0,
                "agent_enabled": 0,
                "max_qty_per_order": 20,
                "min_upstream_reserve": 2,
                "updated_at": "",
            }
            default_price_fen = int(cat["default_price_fen"])
            suggested_retail_fen = int(cat["suggested_retail_fen"])
            agent_enabled = bool(cat["agent_enabled"])
            max_qty = int(cat["max_qty_per_order"])
            min_reserve = int(cat["min_upstream_reserve"])
            ref_usd, upstream_price_usd, max_cost_usd, upstream_avail, est_cost_fen = self._sku_est_cost_fen(
                sku_key,
                fx_rate,
                sku_map=sku_map,
                cached_catalog=cached_catalog,
            )
            est_profit_fen = default_price_fen - est_cost_fen if default_price_fen > 0 else -est_cost_fen
            est_margin_pct = round(est_profit_fen * 100.0 / default_price_fen, 2) if default_price_fen > 0 else 0.0
            is_inverted = (agent_enabled or default_price_fen > 0) and default_price_fen < est_cost_fen
            effective_cost_usd = upstream_price_usd if upstream_price_usd is not None else ref_usd
            items.append(
                {
                    "sku_key": sku_key,
                    "title": sku_meta["title"],
                    "sku_title": sku_meta["title"],
                    "category": _sku_category(sku_key),
                    "reference_price_usd": ref_usd,
                    "upstream_cost_usd": effective_cost_usd,
                    "current_price_usd": upstream_price_usd,
                    "max_cost_usd": max_cost_usd,
                    "est_cost_fen": est_cost_fen,
                    "cost_rmb_fen": est_cost_fen,
                    "default_price_fen": default_price_fen,
                    "price_fen": default_price_fen,
                    "suggested_retail_fen": suggested_retail_fen,
                    "agent_enabled": agent_enabled,
                    "enabled": agent_enabled,
                    "max_qty_per_order": max_qty,
                    "min_upstream_reserve": min_reserve,
                    "upstream_reserve_min": min_reserve,
                    "upstream_available": upstream_avail,
                    "est_profit_fen": est_profit_fen,
                    "profit_fen": est_profit_fen,
                    "est_margin_pct": est_margin_pct,
                    "profit_margin_pct": est_margin_pct,
                    "is_inverted": is_inverted,
                    "updated_at": cat.get("updated_at") or "",
                }
            )
        return {
            "fx_rate": fx_rate,
            "recharge_guide": recharge_guide,
            "items": items,
        }

    def update_admin_pricing(
        self,
        *,
        fx_rate: Optional[float] = None,
        recharge_guide: Optional[str] = None,
        items: Optional[list[dict[str, Any]]] = None,
    ) -> dict[str, Any]:
        runtime_updates: dict[str, Optional[str]] = {}
        if fx_rate is not None:
            if fx_rate <= 0 or fx_rate > 50:
                raise AgentServiceError("INVALID_FX_RATE", "汇率须在 0 到 50 之间", 400)
            runtime_updates["agent_fx_rate"] = f"{fx_rate:.4f}".rstrip("0").rstrip(".")
        if recharge_guide is not None:
            runtime_updates["agent_recharge_guide"] = recharge_guide.strip() or DEFAULT_AGENT_RECHARGE_GUIDE
        if runtime_updates:
            self.ledger.set_runtime_settings(runtime_updates)

        if items:
            ts = now_iso()
            with self.ledger.transaction(immediate=True) as conn:
                for item in items:
                    sku_key = str(item.get("sku_key") or "").strip()
                    if sku_key not in SKUS:
                        raise AgentServiceError("UNKNOWN_SKU", f"未知商品 SKU: {sku_key}", 400)
                    existing = conn.execute(
                        "SELECT * FROM agent_sku_catalog WHERE sku_key=?",
                        (sku_key,),
                    ).fetchone()
                    cur = dict(existing) if existing else {
                        "default_price_fen": 0,
                        "suggested_retail_fen": 0,
                        "agent_enabled": 0,
                        "max_qty_per_order": 20,
                        "min_upstream_reserve": 2,
                    }
                    raw_price = item.get("default_price_fen")
                    if raw_price is None:
                        raw_price = item.get("price_fen")
                    default_price_fen = int(raw_price) if raw_price is not None else int(cur["default_price_fen"])
                    suggested_retail_fen = (
                        int(item["suggested_retail_fen"])
                        if item.get("suggested_retail_fen") is not None
                        else int(cur["suggested_retail_fen"])
                    )
                    raw_enabled = item.get("agent_enabled")
                    if raw_enabled is None:
                        raw_enabled = item.get("enabled")
                    agent_enabled = (1 if raw_enabled else 0) if raw_enabled is not None else int(cur["agent_enabled"])
                    max_qty = (
                        int(item["max_qty_per_order"])
                        if item.get("max_qty_per_order") is not None
                        else int(cur["max_qty_per_order"])
                    )
                    raw_reserve = item.get("min_upstream_reserve")
                    if raw_reserve is None:
                        raw_reserve = item.get("upstream_reserve_min")
                    min_reserve = int(raw_reserve) if raw_reserve is not None else int(cur["min_upstream_reserve"])
                    if (
                        default_price_fen < 0
                        or default_price_fen > MAX_TX_FEN
                        or suggested_retail_fen < 0
                        or suggested_retail_fen > MAX_TX_FEN
                        or max_qty < 1
                        or max_qty > 100
                        or min_reserve < 0
                    ):
                        raise AgentServiceError("INVALID_PRICING_ITEM", f"商品 {sku_key} 定价参数不合法", 400)
                    conn.execute(
                        """INSERT INTO agent_sku_catalog(
                            sku_key, default_price_fen, suggested_retail_fen,
                            agent_enabled, max_qty_per_order, min_upstream_reserve, updated_at
                        ) VALUES(?,?,?,?,?,?,?)
                        ON CONFLICT(sku_key) DO UPDATE SET
                            default_price_fen=excluded.default_price_fen,
                            suggested_retail_fen=excluded.suggested_retail_fen,
                            agent_enabled=excluded.agent_enabled,
                            max_qty_per_order=excluded.max_qty_per_order,
                            min_upstream_reserve=excluded.min_upstream_reserve,
                            updated_at=excluded.updated_at""",
                        (sku_key, default_price_fen, suggested_retail_fen, agent_enabled, max_qty, min_reserve, ts),
                    )
        return self.get_admin_pricing()

    def get_agent_override_prices(self, agent_id: str) -> dict[str, Any]:
        agent_row = self._get_agent_row(agent_id)
        if not agent_row:
            raise AgentServiceError("AGENT_NOT_FOUND", "未找到该代理账号", 404)
        fx_rate = self.get_fx_rate()
        sku_map = self.ledger.get_all_skus()
        cached_catalog = self.service.get_cached_upstream_catalog()
        discount_bps = int(agent_row["discount_bps"])
        with closing(self.ledger.connect()) as conn:
            catalog_rows = {
                r["sku_key"]: dict(r)
                for r in conn.execute("SELECT * FROM agent_sku_catalog").fetchall()
            }
            override_rows = {
                r["sku_key"]: dict(r)
                for r in conn.execute(
                    "SELECT * FROM agent_sku_overrides WHERE agent_id=?",
                    (agent_id,),
                ).fetchall()
            }
        items: list[dict[str, Any]] = []
        for sku_key, sku_meta in SKUS.items():
            cat = catalog_rows.get(sku_key) or {"default_price_fen": 0, "agent_enabled": 0}
            ovr = override_rows.get(sku_key)
            global_enabled = bool(cat["agent_enabled"])
            default_price_fen = int(cat["default_price_fen"])
            override_price_fen = (
                int(ovr["override_price_fen"])
                if ovr and ovr["override_price_fen"] is not None
                else None
            )
            override_enabled = (
                bool(ovr["override_enabled"])
                if ovr and ovr["override_enabled"] is not None
                else None
            )
            effective_enabled = override_enabled if override_enabled is not None else global_enabled
            effective_price_fen = (
                override_price_fen
                if override_price_fen is not None
                else _compute_discounted_price_fen(default_price_fen, discount_bps)
            )
            ref_usd, upstream_price_usd, _, _, est_cost_fen = self._sku_est_cost_fen(
                sku_key,
                fx_rate,
                sku_map=sku_map,
                cached_catalog=cached_catalog,
            )
            est_profit_fen = effective_price_fen - est_cost_fen if effective_price_fen > 0 else -est_cost_fen
            is_inverted = (effective_enabled or effective_price_fen > 0) and effective_price_fen < est_cost_fen
            items.append(
                {
                    "sku_key": sku_key,
                    "title": sku_meta["title"],
                    "sku_title": sku_meta["title"],
                    "category": _sku_category(sku_key),
                    "global_enabled": global_enabled,
                    "default_price_fen": default_price_fen,
                    "override_enabled": override_enabled,
                    "override_price_fen": override_price_fen,
                    "effective_enabled": effective_enabled,
                    "effective_price_fen": effective_price_fen,
                    "upstream_cost_usd": upstream_price_usd if upstream_price_usd is not None else ref_usd,
                    "cost_rmb_fen": est_cost_fen,
                    "est_cost_fen": est_cost_fen,
                    "est_profit_fen": est_profit_fen,
                    "is_inverted": is_inverted,
                }
            )
        return {
            "agent_id": agent_id,
            "discount_bps": discount_bps,
            "agent": self.format_agent(agent_row, include_admin_note=True),
            "fx_rate": fx_rate,
            "items": items,
        }

    def update_agent_override_prices(
        self,
        agent_id: str,
        *,
        discount_bps: Optional[int] = None,
        items: list[dict[str, Any]],
    ) -> dict[str, Any]:
        ts = now_iso()
        with self.ledger.transaction(immediate=True) as conn:
            row = conn.execute("SELECT * FROM agents WHERE agent_id=?", (agent_id,)).fetchone()
            if not row:
                raise AgentServiceError("AGENT_NOT_FOUND", "未找到该代理账号", 404)
            if discount_bps is not None:
                if discount_bps < 5000 or discount_bps > 15000:
                    raise AgentServiceError("INVALID_DISCOUNT", "折扣系数须在 5000 到 15000 之间", 400)
                conn.execute(
                    "UPDATE agents SET discount_bps=?, updated_at=? WHERE agent_id=?",
                    (int(discount_bps), ts, agent_id),
                )
            for item in items:
                sku_key = str(item.get("sku_key") or "").strip()
                if sku_key not in SKUS:
                    raise AgentServiceError("UNKNOWN_SKU", f"未知商品 SKU: {sku_key}", 400)
                ovr_price = item.get("override_price_fen")
                ovr_enabled = item.get("override_enabled")
                if ovr_price is None and ovr_enabled is None:
                    conn.execute(
                        "DELETE FROM agent_sku_overrides WHERE agent_id=? AND sku_key=?",
                        (agent_id, sku_key),
                    )
                else:
                    price_val = int(ovr_price) if ovr_price is not None else None
                    if price_val is not None and (price_val < 0 or price_val > MAX_TX_FEN):
                        raise AgentServiceError("INVALID_PRICE", f"商品 {sku_key} 专属价格不合法", 400)
                    enabled_val = (1 if ovr_enabled else 0) if ovr_enabled is not None else None
                    conn.execute(
                        """INSERT INTO agent_sku_overrides(
                            agent_id, sku_key, override_price_fen, override_enabled, updated_at
                        ) VALUES(?,?,?,?,?)
                        ON CONFLICT(agent_id, sku_key) DO UPDATE SET
                            override_price_fen=excluded.override_price_fen,
                            override_enabled=excluded.override_enabled,
                            updated_at=excluded.updated_at""",
                        (agent_id, sku_key, price_val, enabled_val, ts),
                    )
        return self.get_agent_override_prices(agent_id)

    # ------------------------------------------------------------------
    # Agent Auth & Portal Self-Service
    # ------------------------------------------------------------------

    def _prune_login_trackers_locked(self, now_mono: float) -> None:
        expired_locks = [key for key, exp in self._login_locked_until.items() if exp <= now_mono]
        for key in expired_locks:
            self._login_locked_until.pop(key, None)

        cutoff = now_mono - LOGIN_FAIL_WINDOW_SECONDS
        expired_fail_keys: list[tuple[str, str]] = []
        for key, window in self._login_failures.items():
            while window and window[0] < cutoff:
                window.popleft()
            if not window:
                expired_fail_keys.append(key)
        for key in expired_fail_keys:
            self._login_failures.pop(key, None)

        max_entries = max(1, int(LOGIN_TRACKER_MAX_ENTRIES))
        if len(self._login_locked_until) > max_entries:
            overflow = len(self._login_locked_until) - max_entries
            oldest_locks = sorted(self._login_locked_until.items(), key=lambda item: item[1])[:overflow]
            for key, _ in oldest_locks:
                self._login_locked_until.pop(key, None)

        if len(self._login_failures) > max_entries:
            overflow = len(self._login_failures) - max_entries
            oldest_fails = sorted(
                self._login_failures.items(),
                key=lambda item: item[1][-1] if item[1] else 0.0,
            )[:overflow]
            for key, _ in oldest_fails:
                self._login_failures.pop(key, None)

    def login_agent(self, username: str, password: str, *, client_ip: str = "") -> dict[str, Any]:
        clean_user = (username or "").strip().lower()
        clean_ip = (client_ip or "").strip() or "unknown"
        fail_key = (clean_ip, clean_user)
        now_mono = time.monotonic()
        with self._login_lock:
            if (
                len(self._login_failures) >= LOGIN_TRACKER_MAX_ENTRIES
                or len(self._login_locked_until) >= LOGIN_TRACKER_MAX_ENTRIES
            ):
                self._prune_login_trackers_locked(now_mono)
            locked_until = self._login_locked_until.get(fail_key, 0.0)
            if locked_until > now_mono:
                remain_sec = max(1, int(locked_until - now_mono))
                remain_min = max(1, (remain_sec + 59) // 60)
                raise AgentServiceError(
                    "LOGIN_RATE_LIMITED",
                    f"登录失败次数过多，账号已临时锁定，请约 {remain_min} 分钟后重试",
                    429,
                )
            if fail_key in self._login_locked_until:
                self._login_locked_until.pop(fail_key, None)

        row = self._get_agent_by_username(clean_user)
        if not row:
            verify_password(password or "", _DUMMY_PASSWORD_HASH)
            valid_pwd = False
        else:
            valid_pwd = verify_password(password or "", row["password_hash"])

        if not valid_pwd:
            fail_now = time.monotonic()
            with self._login_lock:
                if (
                    len(self._login_failures) >= LOGIN_TRACKER_MAX_ENTRIES
                    or len(self._login_locked_until) >= LOGIN_TRACKER_MAX_ENTRIES
                ):
                    self._prune_login_trackers_locked(fail_now)
                window = self._login_failures.get(fail_key)
                if window is None:
                    window = deque()
                    self._login_failures[fail_key] = window
                cutoff = fail_now - LOGIN_FAIL_WINDOW_SECONDS
                while window and window[0] < cutoff:
                    window.popleft()
                window.append(fail_now)
                if len(window) >= LOGIN_MAX_FAILURES:
                    self._login_locked_until[fail_key] = fail_now + LOGIN_LOCKOUT_SECONDS
                    self._login_failures.pop(fail_key, None)
                if (
                    len(self._login_failures) > LOGIN_TRACKER_MAX_ENTRIES
                    or len(self._login_locked_until) > LOGIN_TRACKER_MAX_ENTRIES
                ):
                    self._prune_login_trackers_locked(fail_now)
            raise AgentServiceError("INVALID_CREDENTIALS", "用户名或密码错误", 401)

        with self._login_lock:
            self._login_failures.pop(fail_key, None)
            self._login_locked_until.pop(fail_key, None)

        if row["status"] != "active":
            raise AgentServiceError("AGENT_FROZEN", "该代理账号已被冻结，请联系管理员", 403)
        ts = now_iso()
        with self.ledger.transaction(immediate=True) as conn:
            conn.execute(
                "UPDATE agents SET last_active_at=?, updated_at=? WHERE agent_id=?",
                (ts, ts, row["agent_id"]),
            )
            fresh = dict(conn.execute("SELECT * FROM agents WHERE agent_id=?", (row["agent_id"],)).fetchone())
        token, expires_at = self.issue_session_token(fresh["agent_id"], int(fresh["token_version"]))
        return {
            "token": token,
            "expires_at": expires_at,
            "agent": self.format_agent(fresh),
        }

    def get_agent_me(self, agent_row: dict[str, Any]) -> dict[str, Any]:
        stats = self._agent_order_stats([agent_row["agent_id"]]).get(agent_row["agent_id"], {})
        formatted = self.format_agent(agent_row, stats=stats)
        return {
            "agent": formatted,
            "recharge_guide": self.get_recharge_guide(),
            "today_orders_count": formatted["today_orders_count"],
            "today_spent_fen": formatted["today_spent_fen"],
            "api_base_url": self._api_base_url(),
        }

    def update_agent_self_settings(
        self,
        agent_id: str,
        *,
        current_password: Optional[str] = None,
        new_password: Optional[str] = None,
        require_api_signature: Optional[bool] = None,
        ip_whitelist: Optional[str] = None,
        custom_aftersales_tip: Optional[str] = None,
        contact: Optional[str] = None,
    ) -> dict[str, Any]:
        new_token: Optional[str] = None
        with self.ledger.transaction(immediate=True) as conn:
            row = conn.execute("SELECT * FROM agents WHERE agent_id=?", (agent_id,)).fetchone()
            if not row:
                raise AgentServiceError("AGENT_NOT_FOUND", "代理账号不存在", 404)
            current = dict(row)
            if current["status"] != "active":
                raise AgentServiceError("AGENT_FROZEN", "代理账号已被冻结", 403)
            set_clauses: list[str] = []
            params: list[Any] = []
            changed_password = False
            if new_password is not None and new_password.strip():
                if not current_password or not verify_password(current_password, current["password_hash"]):
                    raise AgentServiceError("INVALID_PASSWORD", "当前密码不正确", 400)
                if len(new_password.strip()) < 6:
                    raise AgentServiceError("WEAK_PASSWORD", "新密码至少需要 6 位", 400)
                set_clauses.append("password_hash=?")
                params.append(hash_password(new_password.strip()))
                set_clauses.append("token_version=token_version+1")
                changed_password = True
            if require_api_signature is not None:
                if bool(current["require_api_signature"]) and not bool(require_api_signature):
                    raise AgentServiceError(
                        "SIGNATURE_DOWNGRADE_FORBIDDEN",
                        "已开启强制签名校验的账号禁止代理自助关闭，如需调整请联系管理员在后台操作",
                        403,
                    )
                set_clauses.append("require_api_signature=?")
                params.append(1 if require_api_signature else 0)
            if ip_whitelist is not None:
                set_clauses.append("ip_whitelist=?")
                params.append(normalize_ip_whitelist(ip_whitelist))
            if custom_aftersales_tip is not None:
                set_clauses.append("custom_aftersales_tip=?")
                params.append(custom_aftersales_tip.strip())
            if contact is not None:
                set_clauses.append("contact=?")
                params.append(contact.strip())
            set_clauses.append("updated_at=?")
            params.append(now_iso())
            params.append(agent_id)
            conn.execute(f"UPDATE agents SET {', '.join(set_clauses)} WHERE agent_id=?", tuple(params))
            updated = dict(conn.execute("SELECT * FROM agents WHERE agent_id=?", (agent_id,)).fetchone())
        if changed_password:
            new_token, _ = self.issue_session_token(updated["agent_id"], int(updated["token_version"]))
        result: dict[str, Any] = {"agent": self.format_agent(updated)}
        if new_token:
            result["token"] = new_token
        return result

    def rotate_agent_api_keys(self, agent_id: str) -> dict[str, Any]:
        api_key, api_key_hash, api_key_masked, api_secret, api_secret_enc = self._generate_api_credentials()
        with self.ledger.transaction(immediate=True) as conn:
            row = conn.execute("SELECT * FROM agents WHERE agent_id=?", (agent_id,)).fetchone()
            if not row:
                raise AgentServiceError("AGENT_NOT_FOUND", "代理账号不存在", 404)
            if row["status"] != "active":
                raise AgentServiceError("AGENT_FROZEN", "代理账号已被冻结", 403)
            conn.execute(
                """UPDATE agents
                   SET api_key_hash=?, api_key_masked=?, api_secret_enc=?, updated_at=?
                   WHERE agent_id=?""",
                (api_key_hash, api_key_masked, api_secret_enc, now_iso(), agent_id),
            )
            updated = dict(conn.execute("SELECT * FROM agents WHERE agent_id=?", (agent_id,)).fetchone())
        return {
            "agent": self.format_agent(updated),
            "api_key": api_key,
            "api_secret": api_secret,
        }

    def _resolve_agent_sku_pricing(
        self,
        agent_row: dict[str, Any],
        sku_key: str,
        conn: Optional[sqlite3.Connection] = None,
    ) -> dict[str, Any]:
        def _fetch(connection: sqlite3.Connection) -> tuple[Optional[dict[str, Any]], Optional[dict[str, Any]]]:
            cat_row = connection.execute(
                "SELECT * FROM agent_sku_catalog WHERE sku_key=?",
                (sku_key,),
            ).fetchone()
            ovr_row = connection.execute(
                "SELECT * FROM agent_sku_overrides WHERE agent_id=? AND sku_key=?",
                (agent_row["agent_id"], sku_key),
            ).fetchone()
            return (dict(cat_row) if cat_row else None), (dict(ovr_row) if ovr_row else None)

        if conn is not None:
            cat, ovr = _fetch(conn)
        else:
            with closing(self.ledger.connect()) as new_conn:
                cat, ovr = _fetch(new_conn)

        default_price_fen = int(cat["default_price_fen"]) if cat else 0
        suggested_retail_fen = int(cat["suggested_retail_fen"]) if cat else 0
        global_enabled = bool(cat["agent_enabled"]) if cat else False
        max_qty = min(int(cat["max_qty_per_order"]) if cat else 20, 100)
        min_reserve = int(cat["min_upstream_reserve"]) if cat else 2

        override_price = int(ovr["override_price_fen"]) if ovr and ovr["override_price_fen"] is not None else None
        override_enabled = bool(ovr["override_enabled"]) if ovr and ovr["override_enabled"] is not None else None

        effective_enabled = override_enabled if override_enabled is not None else global_enabled
        effective_price_fen = (
            override_price
            if override_price is not None
            else _compute_discounted_price_fen(default_price_fen, int(agent_row["discount_bps"]))
        )
        return {
            "effective_enabled": effective_enabled,
            "effective_price_fen": effective_price_fen,
            "suggested_retail_fen": suggested_retail_fen,
            "max_qty_per_order": max_qty,
            "min_upstream_reserve": min_reserve,
        }

    def _get_upstream_sku_info_for_order(self, sku_key: str) -> dict[str, Any]:
        info = self.service.get_cached_upstream_sku_info(sku_key)
        if (
            (info["upstream_available"] is None or info["upstream_price_usd"] is None)
            and self.settings.execution_mode == "live"
        ):
            try:
                self.service.canboso.list_products()
                info = self.service.get_cached_upstream_sku_info(sku_key)
            except Exception:
                pass
        return info

    @staticmethod
    def _count_pending_upstream_codes_by_sku(conn: sqlite3.Connection) -> dict[str, int]:
        return {
            r["sku_key"]: int(r["cnt"])
            for r in conn.execute(
                """SELECT sku_key, COUNT(*) AS cnt FROM codes
                   WHERE status = 'purchasing'
                      OR (
                          status = 'unused'
                          AND (channel = 'agent' OR COALESCE(TRIM(external_order_id), '') <> '')
                      )
                   GROUP BY sku_key"""
            ).fetchall()
        }

    @staticmethod
    def _count_pending_upstream_codes(conn: sqlite3.Connection, sku_key: str) -> int:
        return int(
            conn.execute(
                """SELECT COUNT(*) AS cnt FROM codes
                   WHERE sku_key = ?
                     AND (
                         status = 'purchasing'
                         OR (
                             status = 'unused'
                             AND (channel = 'agent' OR COALESCE(TRIM(external_order_id), '') <> '')
                         )
                     )""",
                (sku_key,),
            ).fetchone()["cnt"]
        )

    @staticmethod
    def _enforce_cost_guard(
        sku_key: str,
        unit_price_fen: int,
        upstream_info: dict[str, Any],
        fx_rate: float,
    ) -> None:
        upstream_price_usd = upstream_info.get("upstream_price_usd")
        if upstream_price_usd is None:
            if upstream_info.get("allow_missing_upstream_price"):
                return
            logger.warning(
                "agent cost guard triggered: UPSTREAM_PRICE_UNAVAILABLE sku=%s unit_price_fen=%d",
                sku_key,
                unit_price_fen,
            )
            raise AgentServiceError(
                "UPSTREAM_PRICE_UNAVAILABLE",
                "上游实时报价暂不可用，为防定价倒挂已暂停出码，请稍后重试",
                503,
            )
        max_cost_usd = upstream_info.get("max_cost_usd")
        if max_cost_usd is not None and max_cost_usd > 0 and upstream_price_usd > max_cost_usd:
            logger.warning(
                "agent cost guard triggered: UPSTREAM_COST_EXCEEDED sku=%s upstream_usd=%.4f max_cost_usd=%.4f unit_price_fen=%d",
                sku_key,
                upstream_price_usd,
                max_cost_usd,
                unit_price_fen,
            )
            raise AgentServiceError(
                "UPSTREAM_COST_EXCEEDED",
                "当前商品上游价格异常波动，已临时暂停出码，请联系管理员核对后再试",
                409,
            )
        est_cost_fen = int(
            (Decimal(str(upstream_price_usd)) * Decimal(str(fx_rate)) * Decimal("100")).quantize(
                Decimal("1"),
                rounding=ROUND_HALF_UP,
            )
        )
        if unit_price_fen < est_cost_fen:
            logger.warning(
                "agent cost guard triggered: PRICE_INVERTED sku=%s unit_price_fen=%d est_cost_fen=%d upstream_usd=%.4f fx_rate=%.4f",
                sku_key,
                unit_price_fen,
                est_cost_fen,
                upstream_price_usd,
                fx_rate,
            )
            raise AgentServiceError(
                "PRICE_INVERTED",
                "当前商品代理定价待管理员核对，已临时暂停出码，请联系管理员处理",
                409,
            )

    def _validate_idempotent_match(self, existing: dict[str, Any], sku_key: str, quantity: int) -> None:
        if existing["sku_key"] != sku_key or int(existing["quantity"]) != int(quantity):
            raise AgentServiceError(
                "IDEMPOTENCY_CONFLICT",
                f"外部单号 {existing['external_order_id']} 已关联其他提货参数（原：{existing['sku_key']} x{existing['quantity']}），请更换单号",
                409,
            )

    def get_agent_catalog(self, agent_row: dict[str, Any]) -> dict[str, Any]:
        """Return agent-facing catalog WITHOUT exposing any upstream USD/RMB cost."""
        sku_map = self.ledger.get_all_skus()
        cached_catalog = self.service.get_cached_upstream_catalog()
        if not cached_catalog and self.settings.execution_mode == "live":
            try:
                self.service.canboso.list_products()
                cached_catalog = self.service.get_cached_upstream_catalog()
            except Exception:
                cached_catalog = {}
        discount_bps = int(agent_row["discount_bps"])
        with closing(self.ledger.connect()) as conn:
            catalog_rows = {
                r["sku_key"]: dict(r)
                for r in conn.execute("SELECT * FROM agent_sku_catalog").fetchall()
            }
            override_rows = {
                r["sku_key"]: dict(r)
                for r in conn.execute(
                    "SELECT * FROM agent_sku_overrides WHERE agent_id=?",
                    (agent_row["agent_id"],),
                ).fetchall()
            }
            pending_by_sku = self._count_pending_upstream_codes_by_sku(conn)
        items: list[dict[str, Any]] = []
        for sku_key, sku_meta in SKUS.items():
            cat = catalog_rows.get(sku_key)
            if not cat:
                continue
            ovr = override_rows.get(sku_key)
            override_enabled = bool(ovr["override_enabled"]) if ovr and ovr["override_enabled"] is not None else None
            effective_enabled = override_enabled if override_enabled is not None else bool(cat["agent_enabled"])
            override_price = int(ovr["override_price_fen"]) if ovr and ovr["override_price_fen"] is not None else None
            effective_price_fen = (
                override_price
                if override_price is not None
                else _compute_discounted_price_fen(int(cat["default_price_fen"]), discount_bps)
            )
            if not effective_enabled or effective_price_fen <= 0:
                continue
            min_reserve = int(cat["min_upstream_reserve"])
            upstream_info = self.service.get_cached_upstream_sku_info(
                sku_key,
                sku_map=sku_map,
                cached_catalog=cached_catalog,
            )
            avail = upstream_info["upstream_available"]
            if avail is None:
                if self.settings.execution_mode == "live":
                    stock_state, stock_label, can_order = "out_of_stock", "库存校验中", False
                else:
                    stock_state, stock_label, can_order = "in_stock", "库存充足", True
            else:
                effective_avail = avail - pending_by_sku.get(sku_key, 0)
                if effective_avail < 1 + min_reserve:
                    stock_state, stock_label, can_order = "out_of_stock", "暂时缺货", False
                elif effective_avail <= min_reserve + 5:
                    stock_state, stock_label, can_order = "low_stock", "余量紧张", True
                else:
                    stock_state, stock_label, can_order = "in_stock", "库存充足", True
            items.append(
                {
                    "sku_key": sku_key,
                    "title": sku_meta["title"],
                    "sku_title": sku_meta["title"],
                    "category": _sku_category(sku_key),
                    "product_type": sku_meta["product_type"],
                    "fulfillment_flow": sku_meta["fulfillment_flow"],
                    "delivery_format": sku_meta["delivery_format"],
                    "price_fen": effective_price_fen,
                    "unit_price_fen": effective_price_fen,
                    "suggested_retail_fen": int(cat["suggested_retail_fen"]),
                    "max_qty_per_order": min(int(cat["max_qty_per_order"]), 100),
                    "stock_state": stock_state,
                    "stock_label": stock_label,
                    "can_order": can_order,
                    "delivery_summary": _delivery_summary(sku_meta),
                }
            )
        return {"items": items}

    # ------------------------------------------------------------------
    # Atomic Ordering, Idempotency & Export Helpers
    # ------------------------------------------------------------------

    def _generate_unique_codes_in_conn(self, conn: sqlite3.Connection, sku_key: str, count: int) -> list[str]:
        codes: list[str] = []
        seen: set[str] = set()
        while len(codes) < count:
            needed = count - len(codes)
            candidates: list[str] = []
            while len(candidates) < needed:
                candidate = self.service._new_code(sku_key)
                if candidate not in seen:
                    seen.add(candidate)
                    candidates.append(candidate)
            placeholders = ",".join("?" for _ in candidates)
            existing = {
                r["code"]
                for r in conn.execute(
                    f"SELECT code FROM codes WHERE code IN ({placeholders})",
                    tuple(candidates),
                )
            }
            for candidate in candidates:
                if candidate not in existing:
                    codes.append(candidate)
        return codes

    def _build_delivery_exports(
        self,
        sku_key: str,
        codes: list[str],
        *,
        custom_aftersales_tip: str = "",
    ) -> dict[str, Any]:
        pairs = [(code, build_redeem_url(self.settings.public_base_url, code)) for code in codes]
        delivery_message = format_trade_delivery_message(
            [{"sku_key": sku_key, "code": code} for code in codes],
            SKUS,
            self.settings.public_base_url,
            channel="agent",
            custom_aftersales_tip=custom_aftersales_tip,
        )
        return {
            "delivery_message": delivery_message,
            "export_lines_with_url": "\n".join(
                f"提货链接：{url} | 兑换码：{code}" for code, url in pairs
            ),
            "export_lines_code_only": "\n".join(codes),
            "export_lines_ldxp": "\n".join(f"{code} {url}" for code, url in pairs),
        }

    def _hydrate_orders(self, order_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not order_rows:
            return []
        order_ids = [row["agent_order_id"] for row in order_rows]
        placeholders = ",".join("?" for _ in order_ids)
        with closing(self.ledger.connect()) as conn:
            item_rows = conn.execute(
                f"""SELECT i.agent_order_id, i.code, i.unit_price_fen, i.refunded_at,
                           c.status AS code_status, c.buyer_email, c.updated_at AS code_updated_at
                    FROM agent_order_items i
                    LEFT JOIN codes c ON c.code = i.code
                    WHERE i.agent_order_id IN ({placeholders})
                    ORDER BY i.rowid ASC""",
                tuple(order_ids),
            ).fetchall()
            agent_ids = list({row["agent_id"] for row in order_rows})
            agent_placeholders = ",".join("?" for _ in agent_ids)
            agent_map = {
                r["agent_id"]: dict(r)
                for r in conn.execute(
                    f"SELECT agent_id, username, display_name, custom_aftersales_tip FROM agents WHERE agent_id IN ({agent_placeholders})",
                    tuple(agent_ids),
                ).fetchall()
            }

        items_by_order: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in item_rows:
            code = r["code"]
            code_status = r["code_status"] or "unused"
            redeem_url = build_redeem_url(self.settings.public_base_url, code)
            masked_email = _mask_email_address(r["buyer_email"]) or None
            items_by_order[r["agent_order_id"]].append(
                {
                    "code": code,
                    "redeem_url": redeem_url,
                    "code_status": code_status,
                    "status": code_status,
                    "unit_price_fen": int(r["unit_price_fen"]),
                    "refunded": r["refunded_at"] is not None,
                    "refunded_at": r["refunded_at"],
                    "buyer_email_masked": masked_email,
                    "updated_at": r["code_updated_at"],
                }
            )

        hydrated: list[dict[str, Any]] = []
        for row in order_rows:
            oid = row["agent_order_id"]
            agent_info = agent_map.get(row["agent_id"]) or {}
            sku_key = row["sku_key"]
            sku_title = (SKUS.get(sku_key) or {}).get("title") or sku_key
            order_items = items_by_order.get(oid, [])
            codes = [it["code"] for it in order_items]
            unused_count = sum(1 for it in order_items if not it["refunded"] and it["code_status"] == "unused")
            exports = self._build_delivery_exports(
                sku_key,
                codes,
                custom_aftersales_tip=agent_info.get("custom_aftersales_tip") or "",
            )
            ext_id = row["external_order_id"] or ""
            hydrated.append(
                {
                    "agent_order_id": oid,
                    "order_no": oid,
                    "agent_id": row["agent_id"],
                    "agent_name": agent_info.get("display_name") or row.get("agent_name") or "",
                    "agent_display_name": agent_info.get("display_name") or row.get("agent_name") or "",
                    "agent_username": agent_info.get("username") or row.get("agent_username") or "",
                    "sku_key": sku_key,
                    "sku_title": sku_title,
                    "quantity": int(row["quantity"]),
                    "qty": int(row["quantity"]),
                    "unit_price_fen": int(row["unit_price_fen"]),
                    "total_fen": int(row["total_fen"]),
                    "refunded_fen": int(row["refunded_fen"]),
                    "source": row["source"],
                    "external_order_id": ext_id,
                    "out_trade_no": ext_id,
                    "remark": row["remark"] or "",
                    "note": row["remark"] or "",
                    "status": row["status"],
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                    "unused_count": unused_count,
                    "codes": codes,
                    "items": order_items,
                    "code_items": order_items,
                    "delivery_message": exports["delivery_message"],
                }
            )
        return hydrated

    def _build_order_result_from_existing(self, order_row: dict[str, Any], balance_after_fen: int, *, idempotent_replay: bool) -> dict[str, Any]:
        hydrated = self._hydrate_orders([order_row])[0]
        agent_row = self._get_agent_row(order_row["agent_id"]) or {}
        exports = self._build_delivery_exports(
            order_row["sku_key"],
            hydrated["codes"],
            custom_aftersales_tip=agent_row.get("custom_aftersales_tip") or "",
        )
        return {
            "order": hydrated,
            "delivery_message": exports["delivery_message"],
            "export_lines_with_url": exports["export_lines_with_url"],
            "export_lines_code_only": exports["export_lines_code_only"],
            "export_lines_ldxp": exports["export_lines_ldxp"],
            "balance_after_fen": int(balance_after_fen),
            "idempotent_replay": idempotent_replay,
            "dry_run": False,
        }

    def create_order(
        self,
        agent_id: str,
        *,
        sku_key: str,
        quantity: int,
        source: str = "portal",
        external_order_id: str = "",
        remark: str = "",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        clean_sku = (sku_key or "").strip()
        if clean_sku not in SKUS:
            raise AgentServiceError("UNKNOWN_SKU", f"找不到商品 SKU: {clean_sku}", 400)
        clean_source = (source or "portal").strip().lower()
        if clean_source not in AGENT_ORDER_SOURCES:
            clean_source = "api_generic"
        clean_ext = (external_order_id or "").strip()
        clean_remark = (remark or "").strip()

        # Idempotent replay fast path before stock/balance checks so client retries succeed safely.
        if not dry_run and clean_ext:
            with closing(self.ledger.connect()) as conn:
                existing = conn.execute(
                    """SELECT * FROM agent_orders
                       WHERE agent_id=? AND source=? AND external_order_id=?""",
                    (agent_id, clean_source, clean_ext),
                ).fetchone()
                if existing:
                    existing_dict = dict(existing)
                    self._validate_idempotent_match(existing_dict, clean_sku, quantity)
                    agent_row = conn.execute("SELECT balance_fen FROM agents WHERE agent_id=?", (agent_id,)).fetchone()
                    bal = int(agent_row["balance_fen"]) if agent_row else 0
                    return self._build_order_result_from_existing(existing_dict, bal, idempotent_replay=True)

        agent_row = self._get_agent_row(agent_id)
        if not agent_row:
            raise AgentServiceError("AGENT_NOT_FOUND", "代理账号不存在", 404)
        if agent_row["status"] != "active":
            raise AgentServiceError("AGENT_FROZEN", "代理账号已被冻结，无法下单", 403)

        pricing = self._resolve_agent_sku_pricing(agent_row, clean_sku)
        if not pricing["effective_enabled"] or pricing["effective_price_fen"] <= 0:
            raise AgentServiceError("SKU_AGENT_DISABLED", "该商品未对当前代理开放或未设置有效代理价", 400)
        max_qty = pricing["max_qty_per_order"]
        if quantity < 1 or quantity > max_qty:
            raise AgentServiceError("QUANTITY_OUT_OF_RANGE", f"单笔提货数量须在 1 到 {max_qty} 之间", 400)

        # Anti-oversell lookup (refreshes cache once on cold-start in live mode)
        upstream_info = self._get_upstream_sku_info_for_order(clean_sku)
        upstream_avail = upstream_info["upstream_available"]
        min_reserve = pricing["min_upstream_reserve"]
        if upstream_avail is None and self.settings.execution_mode == "live":
            raise AgentServiceError(
                "UPSTREAM_STOCK_UNAVAILABLE",
                "上游实时库存暂不可查，为防超卖已暂停提货，请稍后重试",
                503,
            )

        unit_price_fen = int(pricing["effective_price_fen"])
        total_fen = unit_price_fen * int(quantity)
        fx_rate = self.get_fx_rate()
        self._enforce_cost_guard(clean_sku, unit_price_fen, upstream_info, fx_rate)

        if dry_run:
            if upstream_avail is not None:
                with closing(self.ledger.connect()) as conn:
                    pending_agent_codes = self._count_pending_upstream_codes(conn, clean_sku)
                effective_avail = upstream_avail - pending_agent_codes
                if effective_avail < quantity + min_reserve:
                    remaining = max(0, effective_avail - min_reserve)
                    raise AgentServiceError(
                        "UPSTREAM_STOCK_LOW",
                        f"上游可分配余量不足（当前最多可提 {remaining} 张），本次未扣款",
                        409,
                    )
            prefix = SKUS[clean_sku]["code_prefix"]
            sim_order_id = "AGO_DRY_" + secrets.token_hex(4).upper()
            sim_codes = [f"{prefix}-DRY{secrets.token_hex(2).upper()}{idx:02d}" for idx in range(1, quantity + 1)]
            exports = self._build_delivery_exports(
                clean_sku,
                sim_codes,
                custom_aftersales_tip=agent_row.get("custom_aftersales_tip") or "",
            )
            ts = now_iso()
            sim_items = [
                {
                    "code": c,
                    "redeem_url": build_redeem_url(self.settings.public_base_url, c),
                    "code_status": "unused",
                    "status": "unused",
                    "unit_price_fen": unit_price_fen,
                    "refunded": False,
                    "refunded_at": None,
                    "buyer_email_masked": None,
                    "updated_at": ts,
                }
                for c in sim_codes
            ]
            sim_order = {
                "agent_order_id": sim_order_id,
                "order_no": sim_order_id,
                "agent_id": agent_id,
                "agent_name": agent_row["display_name"],
                "agent_display_name": agent_row["display_name"],
                "agent_username": agent_row["username"],
                "sku_key": clean_sku,
                "sku_title": SKUS[clean_sku]["title"],
                "quantity": quantity,
                "qty": quantity,
                "unit_price_fen": unit_price_fen,
                "total_fen": total_fen,
                "refunded_fen": 0,
                "source": clean_source,
                "external_order_id": clean_ext or sim_order_id,
                "out_trade_no": clean_ext or sim_order_id,
                "remark": clean_remark,
                "note": clean_remark,
                "status": "dry_run",
                "created_at": ts,
                "updated_at": ts,
                "unused_count": quantity,
                "codes": sim_codes,
                "items": sim_items,
                "code_items": sim_items,
                "delivery_message": exports["delivery_message"],
            }
            return {
                "order": sim_order,
                "delivery_message": exports["delivery_message"],
                "export_lines_with_url": exports["export_lines_with_url"],
                "export_lines_code_only": exports["export_lines_code_only"],
                "export_lines_ldxp": exports["export_lines_ldxp"],
                "balance_after_fen": int(agent_row["balance_fen"]),
                "sufficient_balance": int(agent_row["balance_fen"]) >= total_fen,
                "idempotent_replay": False,
                "dry_run": True,
            }

        # Single atomic SQLite BEGIN IMMEDIATE transaction for idempotency + debit + code issuance.
        ts = now_iso()
        with self.ledger.transaction(immediate=True) as conn:
            if clean_ext:
                existing = conn.execute(
                    """SELECT * FROM agent_orders
                       WHERE agent_id=? AND source=? AND external_order_id=?""",
                    (agent_id, clean_source, clean_ext),
                ).fetchone()
                if existing:
                    existing_dict = dict(existing)
                    self._validate_idempotent_match(existing_dict, clean_sku, quantity)
                    cur_agent = conn.execute("SELECT balance_fen FROM agents WHERE agent_id=?", (agent_id,)).fetchone()
                    bal = int(cur_agent["balance_fen"]) if cur_agent else 0
                    replay_flag = True
                    final_balance = bal
                    created_order_row = existing_dict
                else:
                    replay_flag = False
                    created_order_row = None
                    final_balance = 0
            else:
                replay_flag = False
                created_order_row = None
                final_balance = 0

            if not replay_flag:
                cur_agent_row = conn.execute("SELECT * FROM agents WHERE agent_id=?", (agent_id,)).fetchone()
                if not cur_agent_row:
                    raise AgentServiceError("AGENT_NOT_FOUND", "代理账号不存在", 404)
                cur_agent = dict(cur_agent_row)
                if cur_agent["status"] != "active":
                    raise AgentServiceError("AGENT_FROZEN", "代理账号已被冻结，无法下单", 403)
                live_pricing = self._resolve_agent_sku_pricing(cur_agent, clean_sku, conn=conn)
                if not live_pricing["effective_enabled"] or live_pricing["effective_price_fen"] <= 0:
                    raise AgentServiceError("SKU_AGENT_DISABLED", "该商品未对当前代理开放或未设置有效代理价", 400)
                live_max_qty = int(live_pricing["max_qty_per_order"])
                if quantity < 1 or quantity > live_max_qty:
                    raise AgentServiceError("QUANTITY_OUT_OF_RANGE", f"单笔提货数量须在 1 到 {live_max_qty} 之间", 400)
                if upstream_avail is not None:
                    live_min_reserve = int(live_pricing["min_upstream_reserve"])
                    pending_agent_codes = self._count_pending_upstream_codes(conn, clean_sku)
                    effective_avail = upstream_avail - pending_agent_codes
                    if effective_avail < quantity + live_min_reserve:
                        remaining = max(0, effective_avail - live_min_reserve)
                        raise AgentServiceError(
                            "UPSTREAM_STOCK_LOW",
                            f"上游可分配余量不足（当前最多可提 {remaining} 张），本次未扣款",
                            409,
                        )
                unit_price_fen = int(live_pricing["effective_price_fen"])
                self._enforce_cost_guard(clean_sku, unit_price_fen, upstream_info, fx_rate)
                total_fen = unit_price_fen * int(quantity)
                balance_before = int(cur_agent["balance_fen"])
                if balance_before < total_fen:
                    raise AgentServiceError(
                        "INSUFFICIENT_BALANCE",
                        f"可用余额 ¥{fen_to_yuan(balance_before):.2f} 不足本次提货 ¥{fen_to_yuan(total_fen):.2f}，请先充值",
                        402,
                    )
                final_balance = balance_before - total_fen
                agent_order_id = "AGO" + datetime.now().strftime("%Y%m%d%H%M%S") + secrets.token_hex(3).upper()
                stored_ext = clean_ext or agent_order_id
                conn.execute(
                    """UPDATE agents
                       SET balance_fen=?, total_spent_fen=total_spent_fen+?,
                           last_active_at=?, updated_at=?
                       WHERE agent_id=?""",
                    (final_balance, total_fen, ts, ts, agent_id),
                )
                conn.execute(
                    """INSERT INTO agent_wallet_ledger(
                        agent_id, entry_type, delta_fen, balance_before_fen, balance_after_fen,
                        ref_no, payment_method, related_order_id, operator, note, created_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        agent_id,
                        "debit",
                        -total_fen,
                        balance_before,
                        final_balance,
                        f"order:{agent_order_id}",
                        "wallet",
                        agent_order_id,
                        f"agent:{cur_agent['username']}",
                        f"提货 {SKUS[clean_sku]['title']} x{quantity}" + (f" | {clean_remark}" if clean_remark else ""),
                        ts,
                    ),
                )
                conn.execute(
                    """INSERT INTO agent_orders(
                        agent_order_id, agent_id, sku_key, quantity, unit_price_fen,
                        total_fen, refunded_fen, source, external_order_id, remark,
                        status, created_at, updated_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        agent_order_id,
                        agent_id,
                        clean_sku,
                        int(quantity),
                        unit_price_fen,
                        total_fen,
                        0,
                        clean_source,
                        stored_ext,
                        clean_remark,
                        "fulfilled",
                        ts,
                        ts,
                    ),
                )
                codes = self._generate_unique_codes_in_conn(conn, clean_sku, int(quantity))
                code_remark = f"代理:{cur_agent['display_name']}({agent_id})"
                if clean_ext:
                    code_remark += f" | 外部单:{clean_ext}"
                if clean_remark:
                    code_remark += f" | {clean_remark}"
                conn.executemany(
                    """INSERT INTO codes(
                        code, sku_key, channel, batch_id, goods_no,
                        external_order_id, remark, status, created_at, updated_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    [
                        (code, clean_sku, "agent", None, None, agent_order_id, code_remark, "unused", ts, ts)
                        for code in codes
                    ],
                )
                conn.executemany(
                    "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
                    [(code, None, "unused", "agent_issued", ts) for code in codes],
                )
                conn.executemany(
                    """INSERT INTO agent_order_items(agent_order_id, code, unit_price_fen, refunded_at)
                       VALUES(?,?,?,?)""",
                    [(agent_order_id, code, unit_price_fen, None) for code in codes],
                )
                created_order_row = dict(
                    conn.execute(
                        "SELECT * FROM agent_orders WHERE agent_order_id=?",
                        (agent_order_id,),
                    ).fetchone()
                )

        assert created_order_row is not None
        return self._build_order_result_from_existing(
            created_order_row,
            final_balance,
            idempotent_replay=replay_flag,
        )

    def list_orders(
        self,
        *,
        agent_id: Optional[str] = None,
        sku_key: Optional[str] = None,
        source: Optional[str] = None,
        status: Optional[str] = None,
        q: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        clauses: list[str] = []
        params: list[Any] = []
        if agent_id and agent_id.strip():
            clauses.append("o.agent_id = ?")
            params.append(agent_id.strip())
        if sku_key and sku_key.strip():
            clauses.append("o.sku_key = ?")
            params.append(sku_key.strip())
        if source and source.strip():
            clauses.append("o.source = ?")
            params.append(source.strip())
        if status and status.strip():
            clauses.append("o.status = ?")
            params.append(status.strip())
        if q and q.strip():
            pattern = f"%{q.strip()}%"
            clauses.append(
                """(o.agent_order_id LIKE ? OR o.external_order_id LIKE ? OR o.remark LIKE ?
                    OR a.username LIKE ? OR a.display_name LIKE ?
                    OR EXISTS (SELECT 1 FROM agent_order_items i WHERE i.agent_order_id = o.agent_order_id AND i.code LIKE ?))"""
            )
            params.extend([pattern] * 6)
        where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        safe_limit = max(1, min(int(limit), 200))
        safe_offset = max(0, int(offset))
        with closing(self.ledger.connect()) as conn:
            total = int(
                conn.execute(
                    f"SELECT COUNT(*) AS cnt FROM agent_orders o LEFT JOIN agents a ON a.agent_id = o.agent_id{where_sql}",
                    tuple(params),
                ).fetchone()["cnt"]
            )
            rows = conn.execute(
                f"""SELECT o.*, a.display_name AS agent_name, a.username AS agent_username
                    FROM agent_orders o
                    LEFT JOIN agents a ON a.agent_id = o.agent_id
                    {where_sql}
                    ORDER BY o.created_at DESC, o.agent_order_id DESC
                    LIMIT ? OFFSET ?""",
                (*params, safe_limit, safe_offset),
            ).fetchall()
        return {
            "total": total,
            "items": self._hydrate_orders([dict(r) for r in rows]),
        }

    def get_partner_order(self, agent_id: str, order_no: str) -> dict[str, Any]:
        clean_ref = (order_no or "").strip()
        with closing(self.ledger.connect()) as conn:
            row = conn.execute(
                """SELECT * FROM agent_orders
                   WHERE agent_id=? AND (agent_order_id=? OR external_order_id=?)
                   ORDER BY created_at DESC LIMIT 1""",
                (agent_id, clean_ref, clean_ref),
            ).fetchone()
        if not row:
            raise AgentServiceError("ORDER_NOT_FOUND", "未找到对应代理订单", 404)
        hydrated = self._hydrate_orders([dict(row)])[0]
        agent_row = self._get_agent_row(agent_id) or {}
        exports = self._build_delivery_exports(
            row["sku_key"],
            hydrated["codes"],
            custom_aftersales_tip=agent_row.get("custom_aftersales_tip") or "",
        )
        return {
            "order": hydrated,
            "delivery_message": exports["delivery_message"],
            "export_lines_with_url": exports["export_lines_with_url"],
            "export_lines_code_only": exports["export_lines_code_only"],
            "export_lines_ldxp": exports["export_lines_ldxp"],
        }

    # ------------------------------------------------------------------
    # Atomic Unused Code Revocation & Refund
    # ------------------------------------------------------------------

    def refund_order_unused(
        self,
        order_ref: str,
        *,
        actor_type: str,
        agent_id: Optional[str] = None,
        codes: Optional[list[str]] = None,
        note: str = "",
    ) -> dict[str, Any]:
        clean_ref = (order_ref or "").strip()
        if not clean_ref:
            raise AgentServiceError("ORDER_NOT_FOUND", "请提供代理订单号", 404)
        requested_codes = (
            {c.strip().upper() for c in codes if c and c.strip()}
            if codes is not None and len(codes) > 0
            else None
        )
        clean_note = (note or "").strip()
        ts = now_iso()

        with self.ledger.transaction(immediate=True) as conn:
            if actor_type == "agent":
                if not agent_id:
                    raise AgentServiceError("AGENT_UNAUTHORIZED", "缺少代理身份", 401)
                agent_row = conn.execute("SELECT * FROM agents WHERE agent_id=?", (agent_id,)).fetchone()
                if not agent_row:
                    raise AgentServiceError("AGENT_NOT_FOUND", "代理账号不存在", 404)
                if agent_row["status"] != "active":
                    raise AgentServiceError("AGENT_FROZEN", "代理账号已被冻结", 403)
                if not int(agent_row["allow_self_refund_unused"]):
                    raise AgentServiceError("SELF_REFUND_DISABLED", "当前代理未开通未用码自助作废退余额权限，请联系管理员处理", 403)
                order_row = conn.execute(
                    """SELECT * FROM agent_orders
                       WHERE agent_id=? AND (agent_order_id=? OR external_order_id=?)
                       ORDER BY created_at DESC LIMIT 1""",
                    (agent_id, clean_ref, clean_ref),
                ).fetchone()
            else:
                order_row = conn.execute(
                    "SELECT * FROM agent_orders WHERE agent_order_id=?",
                    (clean_ref,),
                ).fetchone()

            if not order_row:
                raise AgentServiceError("ORDER_NOT_FOUND", "未找到该代理订单", 404)
            order_dict = dict(order_row)
            oid = order_dict["agent_order_id"]
            target_agent_id = order_dict["agent_id"]
            agent_row = conn.execute("SELECT * FROM agents WHERE agent_id=?", (target_agent_id,)).fetchone()
            if not agent_row:
                raise AgentServiceError("AGENT_NOT_FOUND", "关联代理账号不存在", 404)

            item_rows = [
                dict(r)
                for r in conn.execute(
                    """SELECT i.code, i.unit_price_fen, i.refunded_at, c.status AS code_status, c.remark AS code_remark
                       FROM agent_order_items i
                       LEFT JOIN codes c ON c.code = i.code
                       WHERE i.agent_order_id=?
                       ORDER BY i.rowid ASC""",
                    (oid,),
                ).fetchall()
            ]

            known_codes = {it["code"].upper() for it in item_rows}
            eligible_items: list[dict[str, Any]] = []
            skipped_codes: list[str] = []

            if requested_codes is not None:
                for unknown in sorted(requested_codes - known_codes):
                    skipped_codes.append(unknown)

            for item in item_rows:
                if requested_codes is not None and item["code"].upper() not in requested_codes:
                    continue
                if item["refunded_at"] is None and item["code_status"] == "unused":
                    eligible_items.append(item)
                else:
                    skipped_codes.append(item["code"])

            balance_before = int(agent_row["balance_fen"])
            refunded_codes: list[str] = []
            refunded_fen = 0

            for item in eligible_items:
                code_val = item["code"]
                suffix = " | 代理未用退单作废" + (f":{clean_note}" if clean_note else "")
                new_remark = ((item["code_remark"] or "") + suffix)[:500]
                upd = conn.execute(
                    "UPDATE codes SET status='revoked', remark=?, updated_at=? WHERE code=? AND status='unused'",
                    (new_remark, ts, code_val),
                )
                if upd.rowcount != 1:
                    skipped_codes.append(code_val)
                    continue
                conn.execute(
                    "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
                    (code_val, "unused", "revoked", "agent_refund_unused", ts),
                )
                conn.execute(
                    "UPDATE agent_order_items SET refunded_at=? WHERE agent_order_id=? AND code=? AND refunded_at IS NULL",
                    (ts, oid, code_val),
                )
                refunded_codes.append(code_val)
                refunded_fen += int(item["unit_price_fen"])

            balance_after = balance_before + refunded_fen
            new_order_status = order_dict["status"]
            if refunded_fen > 0:
                conn.execute(
                    """UPDATE agents
                       SET balance_fen=?, total_refunded_fen=total_refunded_fen+?, updated_at=?
                       WHERE agent_id=?""",
                    (balance_after, refunded_fen, ts, target_agent_id),
                )
                seq_row = conn.execute(
                    """SELECT COUNT(*) AS cnt FROM agent_wallet_ledger
                       WHERE agent_id=? AND related_order_id=? AND entry_type='refund'""",
                    (target_agent_id, oid),
                ).fetchone()
                seq = int(seq_row["cnt"] or 0) + 1
                operator = "admin" if actor_type == "admin" else f"agent:{agent_row['username']}"
                conn.execute(
                    """INSERT INTO agent_wallet_ledger(
                        agent_id, entry_type, delta_fen, balance_before_fen, balance_after_fen,
                        ref_no, payment_method, related_order_id, operator, note, created_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        target_agent_id,
                        "refund",
                        refunded_fen,
                        balance_before,
                        balance_after,
                        f"refund:{oid}:{seq}",
                        "wallet",
                        oid,
                        operator,
                        f"未用码作废原路退款 {len(refunded_codes)} 份" + (f" | {clean_note}" if clean_note else ""),
                        ts,
                    ),
                )
                counts_row = conn.execute(
                    """SELECT COUNT(*) AS total_cnt,
                              SUM(CASE WHEN refunded_at IS NOT NULL THEN 1 ELSE 0 END) AS refunded_cnt
                       FROM agent_order_items WHERE agent_order_id=?""",
                    (oid,),
                ).fetchone()
                total_cnt = int(counts_row["total_cnt"] or 0)
                refunded_cnt = int(counts_row["refunded_cnt"] or 0)
                new_order_status = "refunded" if refunded_cnt >= total_cnt else "partial_refunded"
                conn.execute(
                    """UPDATE agent_orders
                       SET refunded_fen=refunded_fen+?, status=?, updated_at=?
                       WHERE agent_order_id=?""",
                    (refunded_fen, new_order_status, ts, oid),
                )

        return {
            "agent_order_id": oid,
            "refunded_codes": refunded_codes,
            "skipped_codes": skipped_codes,
            "refunded_fen": refunded_fen,
            "balance_after_fen": balance_after,
            "status": new_order_status,
        }

    # ------------------------------------------------------------------
    # Partner API Auth, Rate Limit, Signature, Agiso Custom Format & Logs
    # ------------------------------------------------------------------

    def _check_rate_limit(self, agent_id: str, limit_rpm: int) -> None:
        now = time.monotonic()
        cutoff = now - 60.0
        with self._rate_lock:
            window = self._rate_windows[agent_id]
            while window and window[0] < cutoff:
                window.popleft()
            if len(window) >= max(1, int(limit_rpm)):
                raise AgentServiceError("RATE_LIMITED", "请求频率超过限流阈值，请稍后再试", 429, agent_id=agent_id)
            window.append(now)

    def authenticate_partner(
        self,
        *,
        api_key: str,
        method: str,
        path: str,
        raw_body: bytes,
        headers: dict[str, str],
        params: dict[str, Any],
        client_ip: str,
        idempotency_key: str = "",
    ) -> dict[str, Any]:
        agent_row = self._get_agent_by_api_key(api_key)
        if not agent_row:
            raise AgentServiceError("INVALID_API_KEY", "API Key 无效", 401)
        found_agent_id = str(agent_row["agent_id"])
        if agent_row["status"] != "active":
            raise AgentServiceError("AGENT_FROZEN", "代理账号已被冻结", 403, agent_id=found_agent_id)
        if not int(agent_row["api_enabled"]):
            raise AgentServiceError("API_DISABLED", "该代理账号未启用 OpenAPI 对接", 403, agent_id=found_agent_id)
        if not _ip_matches_whitelist(client_ip, agent_row.get("ip_whitelist") or ""):
            raise AgentServiceError(
                "IP_NOT_ALLOWED",
                f"来源 IP {client_ip or 'unknown'} 不在白名单中",
                403,
                agent_id=found_agent_id,
            )
        self._check_rate_limit(found_agent_id, int(agent_row["rate_limit_rpm"]))

        lower_headers = {k.lower(): v for k, v in headers.items()}
        header_sig = (lower_headers.get("x-signature") or "").strip()
        param_sig = str(params.get("sign") or "").strip()
        must_sign = bool(agent_row["require_api_signature"]) or bool(header_sig) or bool(param_sig)

        if must_sign:
            if not header_sig and not param_sig:
                raise AgentServiceError(
                    "SIGNATURE_REQUIRED",
                    "当前账号已开启接口签名校验，请提供 X-Signature 或 sign",
                    401,
                    agent_id=found_agent_id,
                )
            api_secret = self.decrypt_api_secret(agent_row.get("api_secret_enc") or "")
            now_ts = int(time.time())
            if header_sig:
                raw_ts = (lower_headers.get("x-timestamp") or "").strip()
                ts_val = _parse_timestamp_seconds(raw_ts)
                if ts_val is None or abs(now_ts - ts_val) > 600:
                    raise AgentServiceError(
                        "SIGNATURE_EXPIRED",
                        "X-Timestamp 缺失或超出 ±600 秒有效期",
                        401,
                        agent_id=found_agent_id,
                    )
                body_sha = hashlib.sha256(raw_body).hexdigest()
                signing_str = f"{raw_ts}\n{method.upper()}\n{path}\n{body_sha}"
                expected = hmac.new(api_secret.encode("utf-8"), signing_str.encode("utf-8"), hashlib.sha256).hexdigest()
                if not hmac.compare_digest(header_sig.lower(), expected.lower()):
                    raise AgentServiceError(
                        "INVALID_SIGNATURE",
                        "X-Signature 签名校验失败",
                        401,
                        agent_id=found_agent_id,
                    )
            else:
                raw_ts = params.get("timestamp")
                if raw_ts is None:
                    raw_ts = params.get("ts") or lower_headers.get("x-timestamp")
                ts_val = _parse_timestamp_seconds(raw_ts)
                if ts_val is None or abs(now_ts - ts_val) > 600:
                    raise AgentServiceError(
                        "SIGNATURE_EXPIRED",
                        "timestamp 缺失或超出 ±600 秒有效期",
                        401,
                        agent_id=found_agent_id,
                    )
                sorted_items = sorted(
                    (str(k), "" if v is None else str(v))
                    for k, v in params.items()
                    if str(k) != "sign" and v is not None
                )
                qs_str = "&".join(f"{k}={v}" for k, v in sorted_items)
                concat_str = "".join(f"{k}{v}" for k, v in sorted_items)
                candidates = {
                    hashlib.md5((qs_str + api_secret).encode("utf-8")).hexdigest().lower(),
                    hashlib.md5((qs_str + "&key=" + api_secret).encode("utf-8")).hexdigest().lower(),
                    hashlib.md5((concat_str + api_secret).encode("utf-8")).hexdigest().lower(),
                    hashlib.md5((api_secret + concat_str + api_secret).encode("utf-8")).hexdigest().lower(),
                    hmac.new(api_secret.encode("utf-8"), qs_str.encode("utf-8"), hashlib.sha256).hexdigest().lower(),
                    hmac.new(api_secret.encode("utf-8"), concat_str.encode("utf-8"), hashlib.sha256).hexdigest().lower(),
                }
                provided_lower = param_sig.lower()
                if not any(hmac.compare_digest(provided_lower, cand) for cand in candidates):
                    raise AgentServiceError(
                        "INVALID_SIGNATURE",
                        "sign 签名校验失败",
                        401,
                        agent_id=found_agent_id,
                    )

            if method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
                has_ext_order_id = bool((idempotency_key or "").strip())
                if not has_ext_order_id:
                    if header_sig:
                        replay_key = f"hdr:{found_agent_id}:{method.upper()}:{path}:{raw_ts}:{header_sig.lower()}"
                    else:
                        replay_key = f"prm:{found_agent_id}:{method.upper()}:{path}:{str(raw_ts)}:{param_sig.lower()}"
                    now_mono = time.monotonic()
                    with self._replay_lock:
                        expired_keys = [k for k, exp in self._replay_cache.items() if exp <= now_mono]
                        for expired_key in expired_keys:
                            self._replay_cache.pop(expired_key, None)
                        if replay_key in self._replay_cache:
                            raise AgentServiceError(
                                "REPLAY_DETECTED",
                                "检测到重复的签名写请求重放，请刷新时间戳重新签名或传入唯一 external_order_id",
                                401,
                                agent_id=found_agent_id,
                            )
                        if len(self._replay_cache) >= 10000:
                            oldest_key = min(self._replay_cache, key=self._replay_cache.get)
                            self._replay_cache.pop(oldest_key, None)
                        self._replay_cache[replay_key] = now_mono + PARTNER_REPLAY_TTL_SECONDS

        return agent_row

    def build_agiso_custom_response(self, order_result: dict[str, Any]) -> dict[str, Any]:
        order = order_result["order"]
        codes: list[str] = order["codes"]
        urls = [build_redeem_url(self.settings.public_base_url, code) for code in codes]
        delivery_message = order_result["delivery_message"]
        cards = [
            {
                "card_no": code,
                "card_pwd": url,
                "code": code,
                "redeem_url": url,
            }
            for code, url in zip(codes, urls)
        ]
        card_no = "\n".join(codes)
        card_pwd = "\n".join(urls)
        data_block = {
            "code": 200,
            "ok": True,
            "agent_order_id": order["agent_order_id"],
            "external_order_id": order["external_order_id"],
            "sku_key": order["sku_key"],
            "quantity": order["quantity"],
            "unit_price_fen": order["unit_price_fen"],
            "total_fen": order["total_fen"],
            "balance_after_fen": order_result["balance_after_fen"],
            "idempotent_replay": bool(order_result.get("idempotent_replay", False)),
            "dry_run": bool(order_result.get("dry_run", False)),
            "card_no": card_no,
            "card_pwd": card_pwd,
            "card_text": delivery_message,
            "delivery_message": delivery_message,
            "cards": cards,
        }
        return {
            "code": 200,
            "ok": True,
            "msg": "ok",
            "message": "ok",
            "agent_order_id": order["agent_order_id"],
            "external_order_id": order["external_order_id"],
            "sku_key": order["sku_key"],
            "quantity": order["quantity"],
            "total_fen": order["total_fen"],
            "balance_after_fen": order_result["balance_after_fen"],
            "idempotent_replay": bool(order_result.get("idempotent_replay", False)),
            "dry_run": bool(order_result.get("dry_run", False)),
            "card_no": card_no,
            "card_pwd": card_pwd,
            "card_text": delivery_message,
            "delivery_message": delivery_message,
            "cards": cards,
            "data": data_block,
        }

    def run_sandbox_test_deliver(
        self,
        agent_row: dict[str, Any],
        *,
        mode: str = "agiso_custom",
        sku_key: str,
        quantity: int = 1,
        external_order_id: str = "",
    ) -> dict[str, Any]:
        clean_mode = (mode or "agiso_custom").strip().lower()
        ext_id = (external_order_id or "").strip() or f"TEST-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        source = "api_agiso" if clean_mode == "agiso_custom" else ("api_ldxp" if clean_mode == "ldxp" else "api_generic")
        sim_result = self.create_order(
            agent_row["agent_id"],
            sku_key=sku_key,
            quantity=quantity,
            source=source,
            external_order_id=ext_id,
            remark="沙箱模拟测试",
            dry_run=True,
        )
        base = self._api_base_url()
        masked_key = agent_row.get("api_key_masked") or "agk_***"
        if clean_mode == "agiso_custom":
            request_url = f"{base}/api/v1/partner/adapters/agiso-custom"
            request_body: dict[str, Any] = {
                "productCode": sku_key,
                "num": quantity,
                "orderId": ext_id,
                "buyerNick": "sandbox_buyer",
                "dryRun": True,
            }
            simulated_response = self.build_agiso_custom_response(sim_result)
        else:
            request_url = f"{base}/api/v1/partner/orders"
            request_body = {
                "sku_key": sku_key,
                "quantity": quantity,
                "external_order_id": ext_id,
                "remark": "沙箱模拟测试",
                "dry_run": True,
            }
            simulated_response = sim_result
        request_headers: dict[str, str] = {
            "Content-Type": "application/json",
            "X-Api-Key": masked_key,
        }
        if agent_row.get("require_api_signature"):
            request_headers["X-Timestamp"] = str(int(time.time()))
            request_headers["X-Signature"] = "<HMAC-SHA256(api_secret, ts\\nPOST\\npath\\nbody_sha256)>"
        return {
            "request_url": request_url,
            "request_headers": request_headers,
            "request_body": request_body,
            "simulated_response": simulated_response,
        }

    def record_api_log(
        self,
        *,
        agent_id: str = "",
        endpoint: str,
        source: str,
        external_order_id: str = "",
        sku_key: str = "",
        quantity: int = 0,
        http_status: int,
        ok: bool,
        error_code: str = "",
        error_message: str = "",
        client_ip: str = "",
        duration_ms: int = 0,
    ) -> None:
        try:
            with self.ledger.transaction(immediate=True) as conn:
                conn.execute(
                    """INSERT INTO agent_api_logs(
                        agent_id, endpoint, source, external_order_id, sku_key, quantity,
                        http_status, ok, error_code, error_message, client_ip, duration_ms, created_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        agent_id or "",
                        endpoint,
                        source,
                        (external_order_id or "")[:128],
                        (sku_key or "")[:64],
                        int(quantity or 0),
                        int(http_status),
                        1 if ok else 0,
                        (error_code or "")[:64],
                        (error_message or "")[:500],
                        (client_ip or "")[:64],
                        max(0, int(duration_ms)),
                        now_iso(),
                    ),
                )
        except Exception:
            # Logging failure must never break partner responses.
            pass

    def list_api_logs(
        self,
        *,
        agent_id: Optional[str] = None,
        ok: Optional[bool] = None,
        q: Optional[str] = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        clauses: list[str] = []
        params: list[Any] = []
        if agent_id and agent_id.strip():
            clauses.append("l.agent_id = ?")
            params.append(agent_id.strip())
        if ok is not None:
            clauses.append("l.ok = ?")
            params.append(1 if ok else 0)
        if q and q.strip():
            pattern = f"%{q.strip()}%"
            clauses.append(
                """(l.agent_id LIKE ?
                    OR COALESCE(a.display_name, '') LIKE ?
                    OR COALESCE(a.username, '') LIKE ?
                    OR l.endpoint LIKE ?
                    OR l.error_code LIKE ?
                    OR l.error_message LIKE ?
                    OR l.external_order_id LIKE ?
                    OR l.sku_key LIKE ?
                    OR l.client_ip LIKE ?)"""
            )
            params.extend([pattern] * 9)
        where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        safe_limit = max(1, min(int(limit), 200))
        with closing(self.ledger.connect()) as conn:
            rows = conn.execute(
                f"""SELECT l.*, a.display_name AS agent_name, a.username AS agent_username
                    FROM agent_api_logs l
                    LEFT JOIN agents a ON a.agent_id = l.agent_id
                    {where_sql}
                    ORDER BY l.log_id DESC
                    LIMIT ?""",
                (*params, safe_limit),
            ).fetchall()
        items = [
            {
                "log_id": int(r["log_id"]),
                "agent_id": r["agent_id"],
                "agent_name": r["agent_name"] or "",
                "agent_display_name": r["agent_name"] or "",
                "agent_username": r["agent_username"] or "",
                "endpoint": r["endpoint"],
                "source": r["source"],
                "external_order_id": r["external_order_id"],
                "out_trade_no": r["external_order_id"],
                "sku_key": r["sku_key"],
                "quantity": int(r["quantity"] or 0),
                "qty": int(r["quantity"] or 0),
                "http_status": int(r["http_status"]),
                "status_code": int(r["http_status"]),
                "ok": bool(r["ok"]),
                "error_code": r["error_code"],
                "error_message": r["error_message"],
                "client_ip": r["client_ip"],
                "duration_ms": int(r["duration_ms"] or 0),
                "created_at": r["created_at"],
            }
            for r in rows
        ]
        return {"items": items}
