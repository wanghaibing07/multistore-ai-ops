from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import secrets
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing, nullcontext
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from email.message import EmailMessage
from email.utils import make_msgid, parseaddr
from functools import partial
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from .agiso import (
    AOPIC_AUTO_SEND_SUCCESS,
    AOPIC_BUYER_PAY,
    AOPIC_BUYER_PAY_SIMPLE,
    AOPIC_REFUND_CLOSED,
    AOPIC_REFUND_CREATED,
    AOPIC_REFUND_SUCCESS,
    AgisoError,
    PLAN2_CODE_RE,
    build_create_order_result_content,
    build_redeem_url,
    extract_sent_card_entries,
    format_trade_delivery_message,
    is_exclusive_admin_sku,
    match_agiso_sku,
    parse_env_restock_rules,
    parse_env_sku_rules,
    rule_has_matcher,
    sync_sku_registry,
)
from .config import Settings
from .db import DOT_TERMINAL_STATUSES, Ledger, now_iso
from .dot_fulfillment import (
    DOT_PROVIDERS,
    DotOrderStatusClient,
    DryRunImapMailClient,
    ImapMailClient,
    build_dot_dispatch_email,
    build_dot_test_email,
    build_public_dot_progress,
    clean_summary_text,
    normalize_dot_status,
    parse_dot_reply,
    parse_dot_state,
    resolve_dot_imap_config,
    sanitize_buyer_hint,
    validate_status_api_url,
)
from .gateways import UpstreamError, UpstreamTimeout, parse_env_channel16688_restock_rules
from .telegram_forwarder import build_telegram_forwarder, clean_bot_credential_text, sanitize_tg_error


logger = logging.getLogger(__name__)

ALLOWED_CHANNELS = {"taobao", "16688", "ldxp", "agent"}

CHANNEL16688_OPENAPI_PAUSED_KEY = "channel16688:restock-openapi-paused"
CHANNEL16688_OPENAPI_NEGATED_PAUSE_RE = re.compile(
    r"(?:未|没|没有|不|非)\s*(?:暂停|关闭|停用|停服|下线)\s*open\s*api|"
    r"open\s*api\s*(?:接口|服务)?\s*(?:未|没|没有|不|非)\s*(?:暂停|关闭|停用|停服|下线)|"
    r"open\s*api\s*(?:接口|服务)?\s*已恢复|已恢复\s*open\s*api",
    re.IGNORECASE,
)
CHANNEL16688_OPENAPI_PAUSED_RE = re.compile(
    r"(?:暂停|关闭|停用|停服|下线|停止|不再恢复|暂不开放)\s*open\s*api|"
    r"open\s*api\s*(?:接口|服务)?\s*(?:已|暂时|临时|短时间|目前|当前)?\s*(?:暂停|关闭|停用|停服|下线|维护|不可用|暂不可用|不再恢复|停止|暂不开放|超负载)|"
    r"超负载.*open\s*api|open\s*api.*超负载",
    re.IGNORECASE,
)
CHANNEL16688_TRADE_NO_RE = re.compile(r"[A-Za-z0-9_-]{1,100}")
CHANNEL16688_STOCK_MAX_WORKERS = 4
CHANNEL16688_STOCK_REQUEST_TIMEOUT_SECONDS = 8.0
CANBOSO_CANCELLED_STATUSES = {"cancelled", "canceled", "refunded"}
EXCLUSIVE_ADMIN_TIERS = ("standard", "vip", "vip_pro")
EXCLUSIVE_ADMIN_TIER_STRATEGIES = ("vip_first", "standard_only", "standard_then_vip", "vip_pro_first")
EXCLUSIVE_ADMIN_STRATEGY_ORDERS: dict[str, tuple[str, ...]] = {
    "vip_first": ("vip", "standard"),
    "standard_only": ("standard",),
    "standard_then_vip": ("standard", "vip"),
    "vip_pro_first": ("vip_pro", "vip", "standard"),
}
_INTERNAL_PAYLOAD_KEYS = ("selected_tier", "selected_product_id", "routing_reason")
# The no-warranty mother account is not interchangeable with a guaranteed family subscription.
ULTRA_ADMIN_CATALOG_ID = "6b250ca5a4cec1f5ebde4ba6"
ULTRA_ADMIN_MOTHER_SKU_KEY = "ultra_admin_mother"
_DISALLOWED_EXCLUSIVE_PRODUCT_IDS = frozenset({"6acc3a4a9c22979a68b4be08", ULTRA_ADMIN_CATALOG_ID})
_PRO_ACCOUNT_SKUS = frozenset({"gpt_pro_100", "gpt_pro_100_x5", "gpt_pro_200", "gpt_pro_500"})
# Additional non-GPT SKUs with the same third-field convention.
_TWO_FACTOR_ACCOUNT_SKUS = frozenset(
    {
        ULTRA_ADMIN_MOTHER_SKU_KEY,
        "gmail_vip_2fa",
        "gmail_kr_aged_2fa",
        "gmail_aged_2010_2022",
        "gmail_clean_aged_2fa",
    }
)


def _ldxp_ultra_listing(products: list[dict[str, Any]], failed: bool) -> dict[str, Any]:
    """Only expose catalog metadata. Supplier inventory is not sellable shop stock."""
    matches = [p for p in products if isinstance(p, dict) and str(p.get("productId") or "").strip() == ULTRA_ADMIN_CATALOG_ID]
    listing = {
        "product_id": ULTRA_ADMIN_CATALOG_ID,
        "item_code": "3tl6xa",
        "price_usd": None,
        "available": None,
        "status": "unavailable" if failed else "missing",
    }
    if failed or not matches:
        return listing
    product = matches[0]
    if len(matches) != 1 or product.get("productType") != "account":
        return {**listing, "status": "mismatch"}
    price = product.get("price")
    availability = product.get("availability")
    stock = availability.get("available") if isinstance(availability, dict) else None
    if type(stock) is not int or stock < 0:
        stock = None
    raw = price.get("amount") if isinstance(price, dict) and price.get("currency") == "USD" else None
    try:
        amount = float(raw) if isinstance(raw, (str, float, int)) and not isinstance(raw, bool) else None
    except (ValueError, OverflowError):
        amount = None
    if amount is not None and (not math.isfinite(amount) or amount <= 0):
        amount = None
    if stock == 0:
        status = "out_of_stock"
    elif stock is None or amount is None:
        status = "incomplete"
    else:
        status = "listed"
    return {**listing, "price_usd": amount, "available": stock, "status": status}


_DISALLOWED_EXCLUSIVE_DURATION_RE = re.compile(
    r"(?:\b2\s*m(?:onths?)?\b|2\s*months?|2\s*个月|两\s*个月)",
    re.IGNORECASE,
)
CLAUDE_API_NGHIMMO_BASE_URL = "https://api.nghimmo.com"
CLAUDE_API_NGHIMMO_REDEEM_URL = "https://api.nghimmo.com/redeem"
CLAUDE_API_NGHIMMO_CHECK_URL = "https://api.nghimmo.com/check"
CLAUDE_API_VIP2_SKUS = frozenset({"claude_api_10m", "claude_api_50m"})

EMAIL_RE = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9._%+-]{0,62}[A-Za-z0-9])?@"
    r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+"
    r"(?:[A-Za-z]{2,63}|xn--[A-Za-z0-9](?:[A-Za-z0-9-]{0,57}[A-Za-z0-9])?)\Z",
    re.IGNORECASE,
)

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200d\ufeff]")
_FULLWIDTH_ASCII_MAP = {code: chr(code - 0xFEE0) for code in range(0xFF01, 0xFF5F)}
_FULLWIDTH_ASCII_MAP[0x3000] = " "
_CODE_DASH_MAP = {
    ord(ch): "-"
    for ch in ("\u2010", "\u2011", "\u2012", "\u2013", "\u2014", "\u2015", "\u2212", "\ufe63", "\uff0d")
}
_CODE_TRANS = str.maketrans({**_FULLWIDTH_ASCII_MAP, **_CODE_DASH_MAP})
_EMAIL_TRANS = str.maketrans({**_FULLWIDTH_ASCII_MAP, ord("＠"): "@", ord("．"): ".", ord("。"): "."})
_CODE_EDGE_PUNCT = "。，、；：！？）》】」』\"'()[]<>《【「『.,;:!?`~"

NON_GOOGLE_CONSUMER_EMAIL_DOMAINS = frozenset(
    {
        "qq.com",
        "foxmail.com",
        "163.com",
        "126.com",
        "yeah.net",
        "sina.com",
        "sina.cn",
        "sohu.com",
        "aliyun.com",
        "139.com",
        "189.cn",
        "hotmail.com",
        "outlook.com",
        "live.com",
        "msn.com",
        "icloud.com",
        "me.com",
        "mac.com",
        "yahoo.com",
        "yandex.com",
        "proton.me",
        "protonmail.com",
    }
)

BUYER_RECHECK_MAX_COUNT = 2
BUYER_RECHECK_COOLDOWN_SECONDS = 600
BUYER_RECHECK_ALLOWED_ERRORS = frozenset({"DOT_PAYMENT_PROFILE_OPEN", "DOT_INVITE_MISSING"})
PREFLIGHT_AUTO_RECOVERY_BACKOFF_SECONDS = (0, 60, 300)
PREFLIGHT_AUTO_RECOVERY_RETRYABLE_ERROR = "UPSTREAM_PREFLIGHT_RETRYABLE"


def normalize_public_code(raw: Optional[str]) -> str:
    text = _ZERO_WIDTH_RE.sub("", str(raw or "")).translate(_CODE_TRANS)
    text = text.strip().strip(_CODE_EDGE_PUNCT).strip()
    text = re.sub(r"\s+", "", text)
    return text.upper()


def normalize_email_input(raw: Optional[str]) -> str:
    text = _ZERO_WIDTH_RE.sub("", str(raw or "")).translate(_EMAIL_TRANS)
    return text.strip().lower()


def is_non_google_consumer_email(email: str) -> bool:
    normalized = normalize_email_input(email)
    if "@" not in normalized:
        return False
    _, domain = normalized.rsplit("@", 1)
    if domain in NON_GOOGLE_CONSUMER_EMAIL_DOMAINS:
        return True
    if domain.endswith((".qq.com", ".163.com", ".126.com")):
        return True
    if domain.startswith(("yahoo.", "outlook.", "hotmail.", "live.")):
        return True
    return False


def is_valid_email(value: str) -> bool:
    if not value or len(value) > 254 or "@" not in value:
        return False
    local_part, _ = value.split("@", 1)
    if ".." in local_part:
        return False
    return bool(EMAIL_RE.match(value))


IN_STOCK_SQL = "status='unused' AND COALESCE(TRIM(external_order_id), '') = ''"
NON_IN_STOCK_SQL = f"NOT ({IN_STOCK_SQL})"
DISPATCHED_UNUSED_SQL = "status='unused' AND COALESCE(TRIM(external_order_id), '') <> ''"
PENDING_WARRANTY_ACK_SQL = (
    "status='completed' AND sku_key = 'ultra_exclusive_admin' "
    "AND warranty_json IS NOT NULL AND json_valid(warranty_json) = 1 "
    "AND json_extract(warranty_json, '$.status') = 'submitted'"
)
MANUAL_ATTENTION_SQL = (
    f"(status IN ('needs_manual_review', 'delivered_pending_warranty') OR ({PENDING_WARRANTY_ACK_SQL}))"
)
COMPLETED_ADMIN_SQL = f"(status='completed' AND NOT ({PENDING_WARRANTY_ACK_SQL}))"
SKUS = {
    "ultra_shared_slot": {
        "title": "Google Ultra x20 共享车位",
        "code_prefix": "U20S",
        "product_type": "slot",
        "fulfillment_flow": "google_ultra_slot",
        "delivery_format": "slot_invite",
        "product_id": "6ac26aaeec73a42d6430a837",
        "reference_price_usd": 13.47,
        "max_cost_usd": 16.0,
        "eta_text": "一般 3-7 小时内发家庭组邀请，最晚 24 小时",
        "retention_upgrade_eligible": True,
        "agiso_guide_key": "google_ultra_slot",
    },
    "ultra_shared_slot_random": {
        "title": "Google Ultra x20 共享车位（随机积分）",
        "code_prefix": "U20R",
        "product_type": "slot",
        "fulfillment_flow": "google_ultra_slot",
        "delivery_format": "slot_invite",
        "product_id": "6b20106bc3fc8a99a255b9e7",
        "reference_price_usd": 17.02,
        "max_cost_usd": 20.0,
        "eta_text": "一般 3-7 小时内发家庭组邀请，最晚 24 小时",
        "retention_upgrade_eligible": True,
        "agiso_guide_key": "google_ultra_slot_random",
    },
    "ultra_exclusive_slot": {
        "title": "Google Ultra x20 全额独享席位（Antigravity专用·30天保）",
        "code_prefix": "U20F",
        "product_type": "slot",
        "fulfillment_flow": "google_ultra_slot",
        "delivery_format": "slot_invite",
        "product_id": "6b1103e116018071fe89a263",
        "reference_price_usd": 49.38,
        "max_cost_usd": 55.0,
        "eta_text": "一般 3-7 小时内发家庭组邀请，最晚 24 小时",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "google_ultra_antigravity_slot",
    },
    "ultra_exclusive_admin": {
        "title": "Google Ultra x20 独享整组（管理员版）",
        "code_prefix": "U20E",
        "product_type": "account",
        "fulfillment_flow": "exclusive_admin",
        "delivery_format": "store_email",
        "product_id": "6b1698e604feb2c14e743f59",
        "reference_price_usd": 68.60,
        "max_cost_usd": 74.0,
        "goods_no": "G80111131",
        "eta_text": "按步骤关闭付款资料并邀请店铺会员邮箱后，提交常用管理员 Gmail 排队进组；一般 3-7 小时内完成交付，最晚 24 小时",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "ultra_exclusive",
    },
    ULTRA_ADMIN_MOTHER_SKU_KEY: {
        "title": "Google AI Ultra 20X 独享成品母号（管理员主号·无月保）",
        "code_prefix": "U20M",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": ULTRA_ADMIN_CATALOG_ID,
        "reference_price_usd": 34.19,
        "max_cost_usd": 40.0,
        "eta_text": "上游人工现配交付，一般 24 小时内发出账号密码与 2FA 密钥；交付后 30 分钟内核验 Ultra 20X 订阅状态",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "direct_account",
    },
    "gpt_plus_apple": {
        "title": "ChatGPT Plus 独享成品号（VIP PRO精选版·30天全保）",
        "code_prefix": "GPTA",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6ac74ac2247ad165e50456de",
        "reference_price_usd": 7.69,
        "max_cost_usd": 9.50,
        "goods_no": "G92514493",
        "eta_text": "现货秒发，确认后数秒内显示账密与 2FA 密钥（首登后请立即将登录邮箱改绑为个人邮箱，勿改密码与 2FA；支持本页实时取 6 位验证码）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gpt_plus_direct",
    },
    "gpt_plus_ggpay": {
        "title": "ChatGPT Plus 独享成品号（VIP标准版·30天全保）",
        "code_prefix": "GPTG",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6ae0c5f5c0080f9e151d5c21",
        "reference_price_usd": 5.32,
        "max_cost_usd": 6.50,
        "goods_no": "G81569337",
        "eta_text": "现货秒发，确认后数秒内显示账密与 2FA 密钥（支持本页实时取 6 位验证码）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gpt_plus_direct",
    },
    "gpt_pro_100": {
        "title": "ChatGPT Pro 100 独享成品号（10x升级版·24h配号·7天双保）",
        "code_prefix": "GPTP",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6ae9c726ed6738dee170886e",
        "reference_price_usd": 65.11,
        "max_cost_usd": 74.00,
        "goods_no": "G43648209",
        "eta_text": "下单确认后 24 小时内人工现配交付（排单处理中不支持取消，缺货自动全额退），请收藏本页查收账密",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gpt_pro_direct",
    },
    "gpt_pro_100_x5": {
        "title": "ChatGPT Pro 100 独享成品号（经典5X档·24h配号·7天掉订阅保）",
        "code_prefix": "GPX5",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6b2f623968f8f7a5d539d5ec",
        "reference_price_usd": 68.19,
        "max_cost_usd": 78.00,
        "goods_no": "G23423567",
        "eta_text": "下单确认后 24 小时内人工现配交付（排单处理中不支持取消，缺货自动全额退；交付起 7 天质保仅保掉订阅或包裹丢失，不保账号封禁），请收藏本页查收账密",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gpt_pro_100_x5_direct",
    },
    "gpt_pro_200": {
        "title": "ChatGPT Pro 200 独享成品号（20x进阶旗舰·24h配号·24h套餐首登保）",
        "code_prefix": "GP2H",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6af5b74797bebbcda854bbac",
        "reference_price_usd": 87.39,
        "max_cost_usd": 98.00,
        "goods_no": "G31635133",
        "eta_text": "下单确认后 24 小时内人工现配交付（排单处理中不支持取消，缺货自动全额退；交付起 1 天质保仅保掉订阅、不保封号），请收藏本页查收账密",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gpt_pro_200_direct",
    },
    "gpt_pro_500": {
        "title": "ChatGPT Pro 500 独享成品号（50x满血顶配·24h配号·24h套餐首登保）",
        "code_prefix": "GP5H",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6af5b78c97bebbcda854db3f",
        "reference_price_usd": 141.71,
        "max_cost_usd": 158.00,
        "goods_no": "G51169465",
        "eta_text": "下单确认后 24 小时内人工现配交付（排单处理中不支持取消，缺货自动全额退；交付起 1 天质保仅保掉订阅、不保封号），请收藏本页查收账密",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gpt_pro_500_direct",
    },
    "gmail_ytb_trial": {
        "title": "Gmail 稳定号（含YTB试用·24h首登保）",
        "code_prefix": "GMLY",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6b105c82466cf27600359526",
        "reference_price_usd": 0.96,
        "max_cost_usd": 1.20,
        "goods_no": "G73725925",
        "eta_text": "现货秒发，一般数秒内自动显示账号密码",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gmail_direct",
    },
    "gmail_new_recovery": {
        "title": "Gmail 独立新号（全设备可登·24h首登保）",
        "code_prefix": "GMLR",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6b105c82466cf27600359526",
        "reference_price_usd": 0.96,
        "max_cost_usd": 1.20,
        "goods_no": "G89861239",
        "eta_text": "现货秒发，一般数秒内自动显示邮箱与密码（手工精养 7-15 天·全设备可登·24h 首登保）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gmail_direct",
    },
    "gmail_multi_trial": {
        "title": "Gmail 稳定号（多订阅试用·24h首登保）",
        "code_prefix": "GMLM",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6b1711233c147a05e8ec67b3",
        "reference_price_usd": 1.22,
        "max_cost_usd": 1.60,
        "goods_no": "G77693778",
        "eta_text": "现货秒发，一般数秒内自动显示账号密码",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gmail_direct",
    },
    "gmail_old_ytb_trial": {
        "title": "Gmail 老号 201X-202X（含YTB试用·24h首登保）",
        "code_prefix": "GMLO",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6b2df239ca9f7ae66cfc0eda",
        "reference_price_usd": 1.71,
        "max_cost_usd": 2.30,
        "goods_no": "G90854840",
        "eta_text": "现货秒发，一般数秒内自动显示邮箱、密码与 2FA 密钥（部分批次含辅助邮箱）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gmail_direct",
    },
    "capcut_pro_30d": {
        "title": "CapCut Pro 成品号（30天全保·个人版）",
        "code_prefix": "CC30",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6b202306c3fc8a99a25ed103",
        "reference_price_usd": 1.33,
        "max_cost_usd": 1.80,
        "goods_no": "G14859982",
        "eta_text": "现货秒发，一般数秒内自动显示账号密码（限 1 台手机 + 1 台电脑登录）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "capcut_direct",
    },
    "canva_pro_1m": {
        "title": "Canva Pro 可画团队席位（1个月全保·秒发链接）",
        "code_prefix": "CNVA",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "invite_link",
        "product_id": "6b1708b83c147a05e8ea2e75",
        "reference_price_usd": 0.38,
        "max_cost_usd": 0.70,
        "eta_text": "现货秒发，一般数秒内自动显示一次性加入链接，点击即可开通 Pro",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "canva_invite",
    },
    "gpt_business_slot_1m": {
        "title": "ChatGPT Business 独享席位（自己邮箱·自动开通·30天全保）",
        "code_prefix": "GPTB",
        "product_type": "slot",
        "fulfillment_flow": "generic_slot",
        "delivery_format": "slot_invite",
        "product_id": "6b170a063c147a05e8ea8096",
        "reference_price_usd": 11.37,
        "max_cost_usd": 13.50,
        "goods_no": "G53821208",
        "eta_text": "提交邮箱后系统自动发起官方邀请，通常数分钟内送达、最晚 24 小时；请核对邮箱无误后再提交",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gpt_business_slot",
    },
    "gpt_business_slot_renewable": {
        "title": "ChatGPT Business 旗舰可续费席位（自己邮箱·可延月·30天全保）",
        "code_prefix": "GPTR",
        "product_type": "slot",
        "fulfillment_flow": "generic_slot",
        "delivery_format": "slot_invite",
        "product_id": "6b1d8b03160111bfb6917e0c",
        "reference_price_usd": 17.05,
        "max_cost_usd": 20.00,
        "goods_no": "G91799825",
        "eta_text": "提交邮箱后排队开通官方可续费席位，最晚 24 小时内发邀请邮件；到期前可联系客服续费保留工作区",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gpt_business_slot_renewable",
    },
    "adobe_cc_account_1m": {
        "title": "Adobe Creative Cloud 全套成品号（1个月全保·100GB）",
        "code_prefix": "ADBA",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "adobe_3field",
        "product_id": "6b02b72a50b74633a57b789c",
        "reference_price_usd": 11.37,
        "max_cost_usd": 12.50,
        "eta_text": "现货秒发，一般数秒内自动显示邮箱与 Adobe 登录凭据（限 2 设备）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "adobe_account",
    },
    "adobe_cc_slot_1m": {
        "title": "Adobe Creative Cloud 全套席位（1个月全保·自己邮箱直充）",
        "code_prefix": "ADBS",
        "product_type": "slot",
        "fulfillment_flow": "generic_slot",
        "delivery_format": "slot_invite",
        "product_id": "6b0908ffdd968f5f7c7f040d",
        "reference_price_usd": 10.10,
        "max_cost_usd": 12.00,
        "eta_text": "提交您的 Adobe 邮箱后排队拉入官方团队，最晚 24 小时内发邀请邮件",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "adobe_slot",
    },
    "claude_api_10m": {
        "title": "Claude API 10M 额度（1个月全保·VIP2秒发）",
        "code_prefix": "CL10",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "api_relay",
        "product_id": "6b170a7c3c147a05e8ea96f8",
        "reference_price_usd": 1.48,
        "max_cost_usd": 1.90,
        "eta_text": "现货秒发，一般数秒内自动显示 API 兑换码 / 密钥（Base URL: https://api.nghimmo.com ，兑换 https://api.nghimmo.com/redeem ，查余额 https://api.nghimmo.com/check ）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "claude_api_vip2",
    },
    "claude_api_50m": {
        "title": "Claude API 50M 额度（1个月全保·VIP2秒发）",
        "code_prefix": "CL50",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "api_relay",
        "product_id": "6b170ac03c147a05e8eaa86e",
        "reference_price_usd": 3.22,
        "max_cost_usd": 3.80,
        "eta_text": "现货秒发，一般数秒内自动显示 API 兑换码 / 密钥（Base URL: https://api.nghimmo.com ，兑换 https://api.nghimmo.com/redeem ，查余额 https://api.nghimmo.com/check ）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "claude_api_vip2",
    },
    "claude_api_100m": {
        "title": "Claude API 100M 额度（1个月全保·VIP3秒发）",
        "code_prefix": "CL1H",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "api_relay",
        "product_id": "6b170be03c147a05e8eaee37",
        "reference_price_usd": 6.63,
        "max_cost_usd": 8.00,
        "eta_text": "现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "claude_api_vip3",
    },
    "claude_api_200m": {
        "title": "Claude API 200M 额度（1个月全保·VIP3秒发）",
        "code_prefix": "CL2H",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "api_relay",
        "product_id": "6b170c0b3c147a05e8eaf8c9",
        "reference_price_usd": 10.95,
        "max_cost_usd": 12.00,
        "eta_text": "现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "claude_api_vip3",
    },
    "codex_api_10m": {
        "title": "Codex API 10M 开发者额度（30天全保·VIP2秒发）",
        "code_prefix": "CX10",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "api_relay",
        "product_id": "6b1704f03c147a05e8e93f7c",
        "goods_no": "G92798949",
        "reference_price_usd": 1.71,
        "max_cost_usd": 2.20,
        "eta_text": "现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site 兑换 · gpt.teamsoclo.site/v1）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "codex_api",
    },
    "codex_api_50m": {
        "title": "Codex API 50M 开发者额度（30天全保·VIP2秒发）",
        "code_prefix": "CX50",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "api_relay",
        "product_id": "6b17054e3c147a05e8e95a20",
        "goods_no": "G38521433",
        "reference_price_usd": 3.22,
        "max_cost_usd": 4.00,
        "eta_text": "现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site 兑换 · gpt.teamsoclo.site/v1）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "codex_api",
    },
    "codex_api_100m": {
        "title": "Codex API 100M 高阶额度（30天全保·VIP2秒发）",
        "code_prefix": "CX1H",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "api_relay",
        "product_id": "6b1705763c147a05e8e96639",
        "goods_no": "G85115512",
        "reference_price_usd": 5.12,
        "max_cost_usd": 6.20,
        "eta_text": "现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site 兑换 · gpt.teamsoclo.site/v1）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "codex_api",
    },
    "codex_api_200m": {
        "title": "Codex API 200M 重度开发额度（30天全保·VIP2秒发）",
        "code_prefix": "CX2H",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "api_relay",
        "product_id": "6b1705f63c147a05e8e98764",
        "goods_no": "G21892203",
        "reference_price_usd": 9.66,
        "max_cost_usd": 11.50,
        "eta_text": "现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site 兑换 · gpt.teamsoclo.site/v1）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "codex_api",
    },
    "codex_api_500m": {
        "title": "Codex API 500M 旗舰开发额度（30天全保·VIP2秒发）",
        "code_prefix": "CX5H",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "api_relay",
        "product_id": "6b17066e3c147a05e8e99f05",
        "goods_no": "G44342808",
        "reference_price_usd": 16.25,
        "max_cost_usd": 19.00,
        "eta_text": "现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site 兑换 · gpt.teamsoclo.site/v1）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "codex_api",
    },
    "elevenlabs_131k": {
        "title": "ElevenLabs 语音 131K 积分（Vibi.Pro兑换·长期有效）",
        "code_prefix": "EL13",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "voucher",
        "product_id": "6b1cbe27160111bfb64cde78",
        "reference_price_usd": 2.66,
        "max_cost_usd": 2.90,
        "eta_text": "现货秒发，一般数秒内自动显示 Vibi.Pro 激活码（积分长期有效）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "vibi_elevenlabs",
    },
    "elevenlabs_300k": {
        "title": "ElevenLabs 语音 300K 积分（Vibi.Pro兑换·长期有效）",
        "code_prefix": "EL30",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "voucher",
        "product_id": "6b1cbde0160111bfb64cc517",
        "reference_price_usd": 5.65,
        "max_cost_usd": 6.30,
        "eta_text": "现货秒发，一般数秒内自动显示 Vibi.Pro 激活码（积分长期有效）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "vibi_elevenlabs",
    },
    "elevenlabs_1m": {
        "title": "ElevenLabs 语音 1M 积分（Vibi.Pro兑换·长期有效）",
        "code_prefix": "EL1M",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "voucher",
        "product_id": "6b1cbf7d160111bfb64d4a64",
        "reference_price_usd": 15.12,
        "max_cost_usd": 17.50,
        "eta_text": "现货秒发，一般数秒内自动显示 Vibi.Pro 激活码（积分长期有效）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "vibi_elevenlabs",
    },
    "gemini_pro_1m_slot_5tb": {
        "title": "Gemini Pro 1个月家庭组席位（5TB+Flow+反重力·全保）",
        "code_prefix": "GP1M",
        "product_type": "slot",
        "fulfillment_flow": "generic_slot",
        "delivery_format": "slot_invite",
        "product_id": "6af815664d43348b7c851c12",
        "reference_price_usd": 3.77,
        "max_cost_usd": 4.50,
        "eta_text": "填自用 Gmail 提交后自动占座，一般 3-7 小时内发家庭组邀请，最晚 24 小时",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gemini_pro_1m_slot",
    },
    "gemini_pro_3m_slot": {
        "title": "Gemini Pro 3个月家庭组席位（高级模型·全保）",
        "code_prefix": "GP3M",
        "product_type": "slot",
        "fulfillment_flow": "generic_slot",
        "delivery_format": "slot_invite",
        "product_id": "6b26cac64abacf639f92d123",
        "reference_price_usd": 13.26,
        "max_cost_usd": 15.50,
        "eta_text": "一般 30-60 分钟内发家庭组邀请（最晚 24 小时），收到后请及时接受防过期",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gemini_pro_3m_slot",
    },
    "gemini_plus_12m_link": {
        "title": "Gemini Plus 12个月开通链接（自备卡·6h售后）",
        "code_prefix": "GP12",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "invite_link",
        "product_id": "6ae99887ed6738dee1616ef4",
        "reference_price_usd": 2.85,
        "max_cost_usd": 3.80,
        "eta_text": "现货秒发一次性开通链接，须自备银行卡或 MOMO，仅限下单后 6 小时内售后支持",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gemini_plus_link",
    },
    "gmail_vip_2fa": {
        "title": "Gmail VIP 精养号（带2FA·24h首登保）",
        "code_prefix": "GMVP",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6b2df234ca9f7ae66cfc0df8",
        "reference_price_usd": 1.90,
        "max_cost_usd": 2.50,
        "eta_text": "现货秒发，确认后数秒内显示账密与 2FA 密钥（支持本页实时取 6 位验证码，24h 首登保）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gmail_direct",
    },
    "gmail_kr_aged_2fa": {
        "title": "韩国 Gmail 老号 2009-2023（带2FA·24h首登保）",
        "code_prefix": "GMKR",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6b2df230ca9f7ae66cfc0cd0",
        "reference_price_usd": 1.90,
        "max_cost_usd": 2.50,
        "eta_text": "现货秒发，确认后数秒内显示账密与 2FA 密钥（支持本页实时取 6 位验证码，24h 首登保）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gmail_direct",
    },
    "gpt_plus_apple_new": {
        "title": "ChatGPT Plus 独享成品号（VIP PRO通道·30天全保）",
        "code_prefix": "GPAN",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6ac74ac2247ad165e50456de",
        "reference_price_usd": 7.69,
        "max_cost_usd": 9.50,
        "eta_text": "现货秒发，确认后数秒内显示账密与 2FA 密钥（首登后请立即将登录邮箱改绑为个人邮箱，勿改密码与 2FA，30 天全保）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gpt_plus_direct",
    },
    "capcut_pro_1m_new": {
        "title": "CapCut Pro 个人成品号（1个月全保·新版）",
        "code_prefix": "CC1M",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6b09c6c75141b688825cf975",
        "reference_price_usd": 1.34,
        "max_cost_usd": 1.90,
        "eta_text": "现货秒发，一般数秒内显示账密（限 1 台手机 + 1 台电脑登录，30 天全保）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "capcut_direct",
    },
    "capcut_pro_6_7m": {
        "title": "CapCut Pro 个人成品号（6-7个月全保）",
        "code_prefix": "CC6M",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6b2827164abacf639ff12c0d",
        "reference_price_usd": 9.60,
        "max_cost_usd": 11.50,
        "eta_text": "现货秒发，一般数秒内显示账密（建议固定单设备与网络，6-7 个月全保）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "capcut_long_direct",
    },
    "deepseek_api_30": {
        "title": "DeepSeek API $30 额度（Vibi兑换·1个月全保）",
        "code_prefix": "DS30",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "voucher",
        "product_id": "6b22b7a4c8b23bd3888cf486",
        "reference_price_usd": 3.38,
        "max_cost_usd": 4.30,
        "eta_text": "现货秒发，一般数秒内显示 Vibi 平台兑换码（非 DeepSeek 官网直充，1 个月全保）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "vibi_deepseek_api",
    },
    "gemini_api_vibi_10": {
        "title": "Gemini API $10 额度（Vibi兑换·1个月全保）",
        "code_prefix": "GV10",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "voucher",
        "product_id": "6b22acbfc8b23bd38888cb3f",
        "reference_price_usd": 1.86,
        "max_cost_usd": 2.50,
        "eta_text": "现货秒发，一般数秒内显示 Vibi 平台兑换码（非 Google 官网 API Key，1 个月全保）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "vibi_gemini_api",
    },
    "minimax_300k": {
        "title": "MiniMax 语音 300K 积分（Vibi.Pro兑换·长期有效）",
        "code_prefix": "MM30",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "voucher",
        "product_id": "6b24191fb8a94f2978802ac2",
        "reference_price_usd": 5.65,
        "max_cost_usd": 6.60,
        "eta_text": "现货秒发，一般数秒内自动显示 Vibi.Pro 激活码（积分长期有效，激活后不可退换）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "vibi_minimax",
    },
    "office_365_2y": {
        "title": "Office 365 家庭版成品号（5设备·2年保）",
        "code_prefix": "O365",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6b26d0f24abacf639f948522",
        "reference_price_usd": 3.79,
        "max_cost_usd": 4.80,
        "eta_text": "现货秒发，一般数秒内显示账密（5 设备 2 年保；忘记密码不保，不建议依赖 OneDrive）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "office_365_direct",
    },
    "meitu_vip_plus_30d": {
        "title": "Meitu Vip+ 美图成品号（30天全保·单设备）",
        "code_prefix": "MTVP",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6b26d0c54abacf639f94791c",
        "reference_price_usd": 3.00,
        "max_cost_usd": 3.90,
        "eta_text": "现货秒发，一般数秒内显示手机号与密码（严格单台固定设备登录一次，30 天全保）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "meitu_direct",
    },
    "suno_pro_1m": {
        "title": "Suno Pro 成品号（1个月套餐·24h首登保）",
        "code_prefix": "SUNO",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6b1bae7f160111bfb6028d22",
        "reference_price_usd": 5.69,
        "max_cost_usd": 6.80,
        "eta_text": "现货秒发，一般数秒内显示邮箱与密码（仅享 24 小时首登质保）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "suno_direct",
    },
    "perplexity_pro_1m": {
        "title": "Perplexity Pro 1个月激活CDK（限欧区条件新号·仅保激活）",
        "code_prefix": "PPLX",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "voucher",
        "product_id": "6b26d24b4abacf639f94e0e3",
        "reference_price_usd": 14.40,
        "max_cost_usd": 16.50,
        "eta_text": "现货秒发 CDK，仅限欧洲 VPN 注册 Gmail 的新 Perplexity 账号激活（仅保套餐激活）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "perplexity_cdk",
    },
    "gpt_plus_24h": {
        "title": "ChatGPT Plus 独享成品号（24h首登保·支持Codex）",
        "code_prefix": "GP24",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6b0828113eee0b05f329a979",
        "reference_price_usd": 3.66,
        "max_cost_usd": 4.60,
        "eta_text": "现货秒发，确认后数秒内显示账密与 2FA 密钥（首登后请立即改绑个人邮箱，仅享 24 小时首登质保）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gpt_plus_24h_direct",
    },
    "gpt_plus_king_30d": {
        "title": "ChatGPT Plus 独享成品号（30天全保·Gmail一号一卡·禁Codex）",
        "code_prefix": "GPK3",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6b2975548e937af9c58c4a98",
        "reference_price_usd": 9.47,
        "max_cost_usd": 11.00,
        "eta_text": "现货秒发，确认后数秒内显示账密与 2FA 密钥（30 天全保按未使用天数退款；首登改绑个人邮箱、禁改密/2FA、严禁使用 Codex）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gpt_plus_king_direct",
    },
    "gpt_plus_student_4m": {
        "title": "ChatGPT Plus 学生版成品号（4个月套餐·24h现配·30天保）",
        "code_prefix": "GPS4",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6acaf57afac01298227a1117",
        "reference_price_usd": 30.38,
        "max_cost_usd": 34.00,
        "eta_text": "下单确认后 24 小时内人工现配交付（排单处理中不支持取消；4 个月套餐，交付起 30 天质保，验号正常后可自行修改全部资料）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gpt_plus_student_4m_direct",
    },
    "gpt_go_1m": {
        "title": "ChatGPT Go 独享成品号（1个月套餐·30天全保·支持Codex）",
        "code_prefix": "GPGO",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6ad4cac8c548a1744baaf7fb",
        "reference_price_usd": 2.86,
        "max_cost_usd": 3.80,
        "eta_text": "现货秒发，确认后数秒内显示账密、2FA 与辅助邮箱（支持 Codex；首登立即改绑个人邮箱，禁改密/2FA，30 天全保）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gpt_go_direct",
    },
    "gmail_aged_2010_2022": {
        "title": "Gmail 随机老号 2010-2022（带辅邮/2FA·24h首登保）",
        "code_prefix": "GMLA",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6b2df22bca9f7ae66cfc0bb2",
        "reference_price_usd": 1.44,
        "max_cost_usd": 1.90,
        "eta_text": "现货秒发，确认后数秒内显示账密与辅助邮箱/2FA 密钥（独立干净节点首登，24h 首登保）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gmail_direct",
    },
    "gmail_clean_aged_2fa": {
        "title": "Gmail 纯净老号 2009-2022（未过服务·带辅邮2FA·24h首登保）",
        "code_prefix": "GMLC",
        "product_type": "account",
        "fulfillment_flow": "direct_account",
        "delivery_format": "email_pass",
        "product_id": "6b2df227ca9f7ae66cfc0ac0",
        "reference_price_usd": 1.71,
        "max_cost_usd": 2.30,
        "eta_text": "现货秒发，确认后数秒内显示账密、辅助邮箱与 2FA 密钥（支持本页实时取 6 位验证码，24h 首登保）",
        "retention_upgrade_eligible": False,
        "agiso_guide_key": "gmail_direct",
    },
}
PLAN2_CODE_RE = sync_sku_registry(SKUS)

_DELIVERY_URL_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)
_DELIVERY_KV_RE = re.compile(r"^\s*([A-Za-z0-9_\u4e00-\u9fff /().-]{1,36}?)\s*[:：]\s*(.+?)\s*$")
_TOTP_SECRET_RE = re.compile(r"^[A-Za-z2-7]+={0,6}$")
_MS_OAUTH_BODY_CHARSET = r"[A-Za-z0-9._+/=!*~$-]"
_MS_OAUTH_BODY_CHARS_RE = re.compile(rf"^{_MS_OAUTH_BODY_CHARSET}+\Z")
_MS_OAUTH_TOKEN_RE = re.compile(rf"^M\.{_MS_OAUTH_BODY_CHARSET}{{80,2048}}\Z")
_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_GPT_LINE_PREFIX_RE = re.compile(r"^(?:chat)?gpt$", re.IGNORECASE)
_GPT_HOTMAIL_PREAMBLE_RE = re.compile(
    r"^\s*full[\s|]+(?:hotmail|outlook)(?:[\s|]+account)?[\s|]+provided\b([^:\r\n]{0,160}?):\s*(.+?)\s*$",
    re.IGNORECASE,
)
_GPT_PRO_PASSWORD_RE = re.compile(r"[!-~]{8,128}")
_GPT_PRO_ALPHA_ONLY_RE = re.compile(r"[a-zA-Z_-]+")
_GPT_PREAMBLE_REJECT_RE = re.compile(
    r"\b(?:pending|processing|cancelled|canceled|refunded|failed)\b",
    re.IGNORECASE,
)
_TOP_LEVEL_DELIVERY_KEYS = (
    "url",
    "link",
    "inviteUrl",
    "invite_url",
    "redeemUrl",
    "redeem_url",
    "voucher",
    "code",
    "redeemCode",
    "redeem_code",
    "apiKey",
    "api_key",
    "baseUrl",
    "base_url",
    "cdk",
    "key",
    "token",
)


def normalize_display_email(value: Optional[str]) -> Optional[str]:
    cleaned = (value or "").strip().lower()
    return cleaned if "@" in cleaned else None


def mask_email(value: Optional[str]) -> Optional[str]:
    cleaned = normalize_display_email(value)
    if not cleaned:
        return None
    if "***@" in cleaned:
        return cleaned
    local, domain = cleaned.rsplit("@", 1)
    prefix = local[:2] if len(local) >= 2 else local[:1]
    return f"{prefix}***@{domain}"


def _mask_email_address(value: Optional[str]) -> str:
    cleaned = normalize_display_email(value)
    if not cleaned:
        return ""
    local, domain = cleaned.rsplit("@", 1)
    return f"{local[:1]}***@{domain}"


def _sanitize_public_url(value: Optional[str]) -> str:
    cleaned = (value or "").strip()
    if cleaned.lower().startswith(("http://", "https://")):
        return cleaned
    return ""


def format_warranty_forward_template(order_code: str, admin_email: str) -> str:
    clean_order = (order_code or "").strip()
    clean_email = (admin_email or "").strip()
    order_line = f"• Mã đơn: {clean_order}".rstrip()
    email_line = f"• Gmail chủ nhóm: {clean_email}".rstrip()
    return (
        "Chào shop ạ,\n"
        "Em gửi thông tin đăng ký bảo hành gói Family:\n"
        "\n"
        f"{order_line}\n"
        f"{email_line}\n"
        "\n"
        "Em đã gửi lời mời vào nhóm Family cho tài khoản shop.\n"
        "Nhờ shop kiểm tra và ghi nhận bảo hành giúp em nhé.\n"
        "Cảm ơn shop nhiều ạ!"
    )


class Mailer:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.sent: list[dict[str, Any]] = []

    def is_configured(self) -> bool:
        return bool(
            (self.settings.smtp_host or "").strip()
            and (self.settings.smtp_from or self.settings.smtp_username or "").strip()
        )

    def send(
        self,
        subject: str,
        body: str,
        attachment: Optional[tuple[str, bytes, str]] = None,
        *,
        to_email: Optional[str] = None,
        reply_to: Optional[str] = None,
        message_id: Optional[str] = None,
        headers: Optional[dict[str, str]] = None,
    ) -> str:
        recipient = (to_email if to_email is not None else self.settings.merchant_email or "").strip()
        if not recipient:
            return ""
        resolved_msg_id = (message_id or "").strip() or make_msgid()
        clean_reply_to = (reply_to or "").strip() or None
        extra_headers = {
            str(k).strip(): str(v).strip()
            for k, v in (headers or {}).items()
            if str(k or "").strip() and str(v or "").strip()
        }
        if self.settings.execution_mode == "dry_run":
            self.sent.append(
                {
                    "to": recipient,
                    "subject": subject,
                    "body": body,
                    "attachment": bool(attachment),
                    "message_id": resolved_msg_id,
                    "reply_to": clean_reply_to,
                    "headers": extra_headers,
                }
            )
            return resolved_msg_id
        if not self.is_configured():
            raise RuntimeError("SMTP is not configured")
        import smtplib
        import ssl
        from_addr = (self.settings.smtp_from or self.settings.smtp_username or "").strip()
        msg = EmailMessage()
        msg["From"] = from_addr
        msg["To"] = recipient
        msg["Subject"] = subject
        msg["Message-ID"] = resolved_msg_id
        if clean_reply_to:
            msg["Reply-To"] = clean_reply_to
        reserved_headers = {"from", "to", "subject", "message-id", "reply-to", "content-type", "mime-version"}
        for header_name, header_value in extra_headers.items():
            if header_name.lower() not in reserved_headers:
                msg[header_name] = header_value
        msg.set_content(body, subtype="plain", charset="utf-8")
        if attachment:
            filename, data, content_type = attachment
            maintype, subtype = content_type.split("/", 1)
            msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=filename)
        context = ssl.create_default_context()
        if self.settings.smtp_port == 465:
            with smtplib.SMTP_SSL(self.settings.smtp_host, self.settings.smtp_port, timeout=20, context=context) as smtp:
                if self.settings.smtp_username:
                    smtp.login(self.settings.smtp_username, self.settings.smtp_password)
                smtp.send_message(msg, from_addr=from_addr, to_addrs=[recipient])
            return resolved_msg_id
        with smtplib.SMTP(self.settings.smtp_host, self.settings.smtp_port, timeout=20) as smtp:
            smtp.ehlo()
            smtp.starttls(context=context)
            smtp.ehlo()
            if self.settings.smtp_username:
                smtp.login(self.settings.smtp_username, self.settings.smtp_password)
            smtp.send_message(msg, from_addr=from_addr, to_addrs=[recipient])
        return resolved_msg_id


class Service:
    def __init__(
        self,
        ledger: Ledger,
        settings: Settings,
        canboso: Any,
        channel: Any,
        mailer: Mailer,
        agiso: Any = None,
        tg_forwarder: Any = None,
        imap_client: Any = None,
        dot_status_client: Any = None,
    ):
        self.ledger, self.settings, self.canboso, self.channel, self.mailer, self.agiso = ledger, settings, canboso, channel, mailer, agiso
        if tg_forwarder is not None:
            self.tg_forwarder = tg_forwarder
        else:
            self.tg_forwarder = build_telegram_forwarder(settings)
        if imap_client is not None:
            self.imap_client = imap_client
        else:
            self.imap_client = (
                DryRunImapMailClient()
                if settings.execution_mode == "dry_run"
                else ImapMailClient.from_settings(settings)
            )
        if dot_status_client is not None:
            self.dot_status_client = dot_status_client
        elif validate_status_api_url(settings.dot_status_api_url, fail_closed_on_dns_error=True):
            self.dot_status_client = DotOrderStatusClient(
                settings.dot_status_api_url,
                settings.dot_status_api_token,
            )
        else:
            self.dot_status_client = None
        self._restock_lock = threading.Lock()
        self._channel16688_restock_lock = threading.Lock()
        self._warranty_locks_guard = threading.Lock()
        self._warranty_locks: dict[str, threading.Lock] = {}
        self._low_balance_recovery_lock = threading.Lock()
        self._public_low_balance_guard = threading.Lock()
        self._public_low_balance_check_at: Optional[float] = None
        self._dot_sync_lock = threading.Lock()
        self._public_dot_sync_guard = threading.Lock()
        self._public_dot_sync_at: Optional[float] = None
        self._dot_code_locks_guard = threading.Lock()
        self._dot_code_locks: dict[str, threading.RLock] = {}
        self._tg_bot_delivery_cooldown_lock = threading.Lock()
        self._tg_bot_delivery_last_attempt: dict[str, float] = {}
        self._tg_bot_delivery_attempts: dict[str, int] = {}
        self._tg_bot_delivery_cooldown_seconds: float = 180.0
        self._tg_bot_delivery_max_attempts: int = 3
        self._tg_bot_delivery_grace_seconds: float = 600.0
        self._product_locks_guard = threading.Lock()
        self._product_locks: dict[str, threading.RLock] = {}
        self._agiso_err16_lock = threading.Lock()
        self._agiso_err16_cooldown_until: float = 0.0
        self._agiso_err16_cooldown_seconds: float = 900.0
        self._upstream_health_cache_lock = threading.Lock()
        self._upstream_health_cache: Optional[tuple[float, dict[str, Any]]] = None
        self._upstream_health_cache_ttl_seconds: float = 60.0
        ledger.seed_skus(SKUS)

    def _product_lock(self, product_id: Optional[str]) -> threading.RLock:
        key = str(product_id or "__default__").strip() or "__default__"
        with self._product_locks_guard:
            lock = self._product_locks.get(key)
            if lock is None:
                lock = threading.RLock()
                self._product_locks[key] = lock
            return lock

    @staticmethod
    def _is_agiso_error_16(exc: Exception) -> bool:
        code = getattr(exc, "error_code", None)
        if code is not None and str(code).strip() == "16":
            return True
        text = str(exc or "").lower()
        return ("error_code=16" in text or "error 16" in text or "code=16" in text or "预存余额不足" in text)

    def agiso_error16_cooldown_remaining(self) -> float:
        with self._agiso_err16_lock:
            return max(0.0, self._agiso_err16_cooldown_until - time.monotonic())

    def _record_agiso_error_event(
        self,
        *,
        exc: Exception,
        source: str,
        from_platform: str = "TbAlds",
        aopic: Optional[int] = None,
        tid: str = "",
        oid: str = "",
        status: str,
        detail: str = "",
        payload_summary: str = "",
        event_key: Optional[str] = None,
    ) -> bool:
        is_err16 = self._is_agiso_error_16(exc)
        if is_err16:
            now_mono = time.monotonic()
            with self._agiso_err16_lock:
                if now_mono < self._agiso_err16_cooldown_until:
                    return False
                self._agiso_err16_cooldown_until = now_mono + self._agiso_err16_cooldown_seconds
        full_detail = detail or getattr(exc, "message", "") or str(exc)
        if is_err16 and "cooldown=" not in full_detail:
            full_detail = f"{full_detail} [error16 cooldown={int(self._agiso_err16_cooldown_seconds)}s]"
        self.ledger.record_agiso_event(
            source=source,
            from_platform=from_platform,
            aopic=aopic,
            tid=tid,
            oid=oid,
            status=status,
            detail=full_detail,
            payload_summary=payload_summary,
            event_key=event_key,
        )
        return True

    def is_tg_bot_delivery_ready(self) -> bool:
        return bool(self.tg_forwarder and getattr(self.tg_forwarder, "bot_delivery_ready", False))

    def _tg_forwarder_secrets(self) -> tuple[str, ...]:
        forwarder = self.tg_forwarder
        if forwarder is None:
            return ()
        secrets_fn = getattr(forwarder, "_secrets", None)
        if callable(secrets_fn):
            try:
                return tuple(secrets_fn())
            except Exception:
                pass
        values: list[str] = []
        for attr in ("api_hash", "session_string", "target", "bot_target", "profile_dir"):
            raw = getattr(forwarder, attr, "")
            if raw:
                values.append(str(raw))
        return tuple(values)

    def _clear_tg_bot_delivery_state(self, upstream_order_code: Optional[str]) -> None:
        order_code = str(upstream_order_code or "").strip().upper()
        if not order_code:
            return
        with self._tg_bot_delivery_cooldown_lock:
            self._tg_bot_delivery_last_attempt.pop(order_code, None)
            self._tg_bot_delivery_attempts.pop(order_code, None)

    def _is_within_tg_delivery_grace_window(
        self,
        row: dict[str, Any],
        item: dict[str, Any],
        *,
        attempt_count: int,
        is_admin_triggered: bool,
        is_over_24h: bool,
    ) -> bool:
        if is_admin_triggered or is_over_24h or row.get("status") != "waiting_fulfillment":
            return False
        if attempt_count >= self._tg_bot_delivery_max_attempts:
            return False
        delivered_raw = item.get("deliveredAt")
        if delivered_raw:
            now_dt = datetime.now(timezone.utc).astimezone()
            delivered_dt = self._parse_iso_datetime(str(delivered_raw), now_dt.tzinfo)
            if delivered_dt is not None:
                elapsed = (now_dt - delivered_dt).total_seconds()
                if elapsed >= self._tg_bot_delivery_grace_seconds:
                    return False
        return True

    def _try_fetch_direct_account_delivery_from_tg(
        self,
        row: dict[str, Any],
        *,
        force: bool = False,
    ) -> tuple[Optional[dict[str, Any]], Optional[str], int]:
        if not self.is_tg_bot_delivery_ready():
            return None, None, 0
        upstream_order_code = str(row.get("upstream_order_code") or "").strip().upper()
        if not upstream_order_code:
            return None, None, 0
        now_mono = time.monotonic()
        with self._tg_bot_delivery_cooldown_lock:
            if not force:
                last_attempt = self._tg_bot_delivery_last_attempt.get(upstream_order_code)
                if last_attempt is not None and (now_mono - last_attempt) < self._tg_bot_delivery_cooldown_seconds:
                    return None, "COOLDOWN", self._tg_bot_delivery_attempts.get(upstream_order_code, 0)
            if len(self._tg_bot_delivery_last_attempt) > 512:
                cutoff = now_mono - max(self._tg_bot_delivery_cooldown_seconds * 4.0, 3600.0)
                self._tg_bot_delivery_last_attempt = {
                    key: ts for key, ts in self._tg_bot_delivery_last_attempt.items() if ts >= cutoff
                }
                self._tg_bot_delivery_attempts = {
                    key: cnt for key, cnt in self._tg_bot_delivery_attempts.items() if key in self._tg_bot_delivery_last_attempt
                }
            self._tg_bot_delivery_last_attempt[upstream_order_code] = now_mono
            if force:
                attempt_count = self._tg_bot_delivery_attempts.get(upstream_order_code, 0)
            else:
                attempt_count = self._tg_bot_delivery_attempts.get(upstream_order_code, 0) + 1
                self._tg_bot_delivery_attempts[upstream_order_code] = attempt_count
        try:
            fetched = self.tg_forwarder.fetch_order_delivery(upstream_order_code)
        except Exception as exc:
            err = sanitize_tg_error(exc, self._tg_forwarder_secrets())
            logger.warning(
                "tg bot delivery fetch failed code=%s order=%s error=%s",
                row.get("code"),
                upstream_order_code,
                err,
            )
            return None, err, attempt_count
        if not isinstance(fetched, dict):
            return None, "NOT_FOUND", attempt_count
        credential_text = clean_bot_credential_text(fetched.get("credential_text"))
        if not credential_text:
            return None, "NOT_FOUND", attempt_count
        delivery = self._safe_delivery({"accounts": [credential_text]}, sku_key=row["sku_key"])
        if not self._has_delivery_credentials(delivery):
            logger.warning(
                "tg bot delivery unparseable code=%s order=%s sku=%s source=%s length=%d %s",
                row.get("code"),
                upstream_order_code,
                row.get("sku_key"),
                str(fetched.get("source") or ""),
                len(credential_text),
                self._describe_unparseable_delivery(credential_text),
            )
            return None, "UNPARSEABLE", attempt_count
        self._clear_tg_bot_delivery_state(upstream_order_code)
        return delivery, None, attempt_count

    @staticmethod
    def _normalize_exclusive_tier(sku_key: str, exclusive_tier: Optional[str]) -> Optional[str]:
        if exclusive_tier is None:
            return None
        clean = str(exclusive_tier).strip().lower()
        if not clean:
            return None
        if clean not in EXCLUSIVE_ADMIN_TIERS:
            raise ValueError("INVALID_EXCLUSIVE_TIER")
        if not is_exclusive_admin_sku(sku_key):
            raise ValueError("EXCLUSIVE_TIER_NOT_SUPPORTED")
        return clean

    @staticmethod
    def _row_exclusive_tier(row: Optional[dict[str, Any]]) -> Optional[str]:
        if not isinstance(row, dict):
            return None
        raw = row.get("exclusive_tier")
        if raw is None:
            return None
        clean = str(raw).strip().lower()
        return clean if clean in EXCLUSIVE_ADMIN_TIERS else None

    @staticmethod
    def _row_selected_tier(row: Optional[dict[str, Any]]) -> Optional[str]:
        if not isinstance(row, dict):
            return None
        raw_payload = row.get("request_payload_json")
        if not raw_payload:
            return None
        try:
            payload = json.loads(raw_payload)
        except (TypeError, ValueError):
            return None
        if not isinstance(payload, dict):
            return None
        raw_tier = payload.get("selected_tier")
        if raw_tier is None:
            return None
        clean = str(raw_tier).strip().lower()
        return clean if clean in EXCLUSIVE_ADMIN_TIERS else None

    def issue(
        self,
        sku_key: str,
        channel: str,
        external_order_id: str = "",
        remark: str = "",
        batch_id: Optional[str] = None,
        goods_no: Optional[str] = None,
        exclusive_tier: Optional[str] = None,
    ) -> dict[str, Any]:
        sku = self.ledger.get_sku(sku_key)
        if not sku:
            raise ValueError("UNKNOWN_SKU")
        resolved_tier = self._normalize_exclusive_tier(sku_key, exclusive_tier)
        code = self._new_code(sku_key)
        t = now_iso()
        trimmed_goods = (goods_no or "").strip() or None
        sku_goods = (sku.get("goods_no") or "").strip() or None
        resolved_goods = trimmed_goods or (sku_goods if channel == "16688" else None)
        self.ledger.insert_code({
            "code": code,
            "sku_key": sku_key,
            "channel": channel,
            "batch_id": batch_id,
            "goods_no": resolved_goods,
            "exclusive_tier": resolved_tier,
            "external_order_id": external_order_id,
            "remark": remark,
            "status": "unused",
            "created_at": t,
            "updated_at": t,
        })
        return self._code_row(code)

    def _generate_unique_codes(self, sku_key: str, count: int) -> list[str]:
        codes: list[str] = []
        seen: set[str] = set()
        while len(codes) < count:
            needed = count - len(codes)
            candidates: list[str] = []
            while len(candidates) < needed:
                candidate = self._new_code(sku_key)
                if candidate not in seen:
                    seen.add(candidate)
                    candidates.append(candidate)
            placeholders = ",".join("?" for _ in candidates)
            with closing(self.ledger.connect()) as conn:
                existing = {
                    row["code"]
                    for row in conn.execute(
                        f"SELECT code FROM codes WHERE code IN ({placeholders})",
                        tuple(candidates),
                    )
                }
            for candidate in candidates:
                if candidate not in existing:
                    codes.append(candidate)
        return codes

    def _persist_batch(
        self,
        batch_id: str,
        sku_key: str,
        channel: str,
        goods_no: Optional[str],
        label: str,
        codes: list[str],
        remark: str = "",
        audit_reason: str = "issued",
        exclusive_tier: Optional[str] = None,
    ) -> None:
        timestamp = now_iso()
        with self.ledger.transaction(immediate=True) as conn:
            conn.executemany(
                """INSERT INTO codes(
                    code, sku_key, channel, batch_id, goods_no, exclusive_tier,
                    external_order_id, remark, status, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                [
                    (code, sku_key, channel, batch_id, goods_no, exclusive_tier, "", remark, "unused", timestamp, timestamp)
                    for code in codes
                ],
            )
            conn.executemany(
                "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
                [(code, None, "unused", audit_reason, timestamp) for code in codes],
            )
            conn.execute(
                "INSERT INTO batches(batch_id,sku_key,channel,goods_no,exclusive_tier,batch_label,count,created_at) VALUES(?,?,?,?,?,?,?,?)",
                (batch_id, sku_key, channel, goods_no, exclusive_tier, label, len(codes), timestamp),
            )

    def batch(
        self,
        sku_key: str,
        channel: str,
        count: int,
        goods_no: Optional[str],
        label: str,
        *,
        skip_channel_push: bool = False,
        exclusive_tier: Optional[str] = None,
    ) -> dict[str, Any]:
        if count < 1 or count > 500:
            raise ValueError("COUNT_OUT_OF_RANGE")
        sku = self.ledger.get_sku(sku_key)
        if not sku:
            raise ValueError("UNKNOWN_SKU")
        resolved_tier = self._normalize_exclusive_tier(sku_key, exclusive_tier)
        batch_id = "B" + datetime.now().strftime("%Y%m%d%H%M%S") + secrets.token_hex(2).upper()
        trimmed_goods = (goods_no or "").strip() or None
        sku_goods = (sku.get("goods_no") or "").strip() or None
        resolved_goods = trimmed_goods or (sku_goods if channel == "16688" else None)
        if channel == "16688" and not resolved_goods:
            raise ValueError("GOODS_NO_REQUIRED")
        with self._product_lock(sku.get("product_id")):
            codes = self._generate_unique_codes(sku_key, count)
            if channel == "16688" and resolved_goods:
                if skip_channel_push:
                    self._persist_batch(
                        batch_id, sku_key, channel, resolved_goods, label, codes,
                        remark=f"16688 浏览器导入待确认(batch={batch_id})",
                        audit_reason="issued_16688_import_uncertain",
                        exclusive_tier=resolved_tier,
                    )
                else:
                    self._persist_batch(
                        batch_id, sku_key, channel, resolved_goods, label, codes,
                        remark=f"16688 导入待核对库存(batch={batch_id})",
                        audit_reason="issued_16688_import_uncertain",
                        exclusive_tier=resolved_tier,
                    )
                    content = "\n\n".join(
                        f"提货链接：{build_redeem_url(self.settings.public_base_url, code)}\n兑换码：{code}"
                        for code in codes
                    )
                    try:
                        imported = self.channel.stock_secret_add(resolved_goods, content)
                        if (
                            not isinstance(imported, dict)
                            or imported.get("goods_no") != resolved_goods
                            or self._parse_16688_int(imported.get("import_count")) != count
                            or self._parse_16688_int(imported.get("stock_dup_count")) != 0
                        ):
                            raise UpstreamError(502, "16688 未确认完整导入，须核对本批次库存", rejected=False)
                    except UpstreamTimeout:
                        self._mark_channel16688_batch_import(batch_id, "16688 导入超时待核对库存")
                        raise
                    except UpstreamError as exc:
                        self._mark_channel16688_batch_import(
                            batch_id, "16688 导入结果待核对库存", rejected=exc.rejected and (
                                "仅卡密商品支持导入库存" in exc.message
                                or exc.status_code == 400 and "goods_no invalid" in exc.message
                            ),
                        )
                        raise
                    self._mark_channel16688_batch_import(batch_id, "")
            else:
                self._persist_batch(
                    batch_id, sku_key, channel, resolved_goods, label, codes,
                    exclusive_tier=resolved_tier,
                )
        # Live 16688 batches pushed via OpenAPI are delivered exclusively by the platform;
        # explicit browser-import batches return multiline export lines and stay unconfirmed until verified.
        export_codes = [] if (channel == "16688" and self.settings.execution_mode == "live" and not skip_channel_push) else codes
        multiline_export = "\n\n".join(
            f"提货链接：{build_redeem_url(self.settings.public_base_url, code)}\n兑换码：{code}"
            for code in export_codes
        )
        return {
            "batch_id": batch_id,
            "sku_key": sku_key,
            "channel": channel,
            "goods_no": resolved_goods,
            "exclusive_tier": resolved_tier,
            "count": count,
            "import_confirmed": not (channel == "16688" and skip_channel_push),
            "channel_push_skipped": bool(channel == "16688" and skip_channel_push),
            "codes": export_codes,
            "export_lines_code_only": "\n".join(export_codes),
            "export_lines_with_url": "\n".join(
                f"提货链接：{build_redeem_url(self.settings.public_base_url, code)} | 兑换码：{code}"
                for code in export_codes
            ),
            "export_lines_16688_multiline": multiline_export,
        }

    def confirm_channel16688_batch_import(self, batch_id: str) -> dict[str, Any]:
        clean_batch_id = (batch_id or "").strip()
        if not clean_batch_id:
            raise ValueError("BATCH_NOT_FOUND")
        with self.ledger.transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT batch_id, sku_key, channel, goods_no, count FROM batches WHERE batch_id=?",
                (clean_batch_id,),
            ).fetchone()
            if not row:
                raise ValueError("BATCH_NOT_FOUND")
            if row["channel"] != "16688":
                raise ValueError("INVALID_BATCH_CHANNEL")
            conn.execute(
                """UPDATE codes SET remark=''
                   WHERE batch_id=? AND status='unused' AND (
                       remark LIKE '16688 导入超时待核对库存%'
                       OR remark LIKE '16688 导入结果待核对库存%'
                       OR remark LIKE '16688 导入待核对库存%'
                       OR remark LIKE '16688 浏览器导入待确认%'
                   )""",
                (clean_batch_id,),
            )
            cur = conn.execute(
                """UPDATE audit_events SET reason='issued' WHERE reason='issued_16688_import_uncertain'
                   AND code IN (SELECT code FROM codes WHERE batch_id=?)""",
                (clean_batch_id,),
            )
            unused_count = conn.execute(
                "SELECT COUNT(*) FROM codes WHERE batch_id=? AND status='unused'",
                (clean_batch_id,),
            ).fetchone()[0]
            return {
                "batch_id": clean_batch_id,
                "sku_key": row["sku_key"],
                "goods_no": row["goods_no"],
                "batch_count": int(row["count"]),
                "confirmed_count": int(cur.rowcount),
                "unused_count": int(unused_count),
            }

    def reclaim_channel16688_codes(
        self,
        codes: list[str],
        reason: str = "16688智能收卡同步作废",
        *,
        goods_no: Optional[str] = None,
    ) -> dict[str, Any]:
        return self.ledger.reclaim_channel16688_codes(codes, reason, goods_no=goods_no)

    def _mark_channel16688_batch_import(
        self, batch_id: str, uncertain_remark: str, *, rejected: bool = False,
    ) -> None:
        with self.ledger.transaction(immediate=True) as conn:
            if rejected:
                if conn.execute(
                    """SELECT 1 FROM codes WHERE batch_id=?
                       AND (status!='unused' OR COALESCE(external_order_id,'')!='') LIMIT 1""",
                    (batch_id,),
                ).fetchone():
                    raise UpstreamError(502, "16688 拒绝响应与已发生的兑换或发货状态冲突", rejected=False)
                conn.execute("DELETE FROM audit_events WHERE code IN (SELECT code FROM codes WHERE batch_id=?)", (batch_id,))
                conn.execute("DELETE FROM codes WHERE batch_id=?", (batch_id,))
                conn.execute("DELETE FROM batches WHERE batch_id=?", (batch_id,))
            elif uncertain_remark:
                conn.execute(
                    "UPDATE codes SET remark=? WHERE batch_id=? AND status='unused'",
                    (f"{uncertain_remark}(batch={batch_id})", batch_id),
                )
            else:
                conn.execute(
                    "UPDATE codes SET remark='' WHERE batch_id=? AND status='unused' AND remark=?",
                    (batch_id, f"16688 导入待核对库存(batch={batch_id})"),
                )
                conn.execute(
                    """UPDATE audit_events SET reason='issued' WHERE reason='issued_16688_import_uncertain'
                       AND code IN (SELECT code FROM codes WHERE batch_id=?)""",
                    (batch_id,),
                )

    def redeem(
        self, code: str, buyer_email: Optional[str], confirm: Optional[str], preflight: bool,
    ) -> tuple[dict[str, Any], Optional[str]]:
        row = self.ledger.get_code(code)
        if not row:
            return {}, "CODE_NOT_FOUND"
        if row["status"] in {"completed", "waiting_fulfillment", "delivered_pending_warranty"}:
            return self.public_row(row), None
        if row["status"] == "needs_manual_review":
            return self.public_row(row), None
        if row["status"] == "revoked":
            return {}, "CODE_REVOKED"
        if row["status"] == "purchasing":
            return {}, "CONCURRENT_IN_PROGRESS"
        sku = self.ledger.get_sku(row["sku_key"])
        if not preflight:
            return {}, "PREFLIGHT_REQUIRED"
        is_exclusive = is_exclusive_admin_sku(sku["sku_key"])
        payload: dict[str, Any] = {"product_id": sku["product_id"], "quantity": 1}
        normalized: Optional[str] = None
        if sku["product_type"] == "slot" or is_exclusive:
            normalized = normalize_email_input(buyer_email)
            if not is_valid_email(normalized):
                return {}, "INVALID_EMAIL"
            confirm_norm = normalize_email_input(confirm) if confirm is not None else ""
            if confirm_norm and normalized != confirm_norm:
                return {}, "EMAIL_MISMATCH"
            if is_exclusive:
                if is_non_google_consumer_email(normalized):
                    return {}, "NON_GOOGLE_EMAIL_NOT_SUPPORTED"
                store_invite_email = self._exclusive_invite_email().lower()
                if not store_invite_email:
                    return {}, "EXCLUSIVE_INVITE_EMAIL_NOT_CONFIGURED"
                if normalized == store_invite_email:
                    return {}, "WARRANTY_SAME_AS_STORE_EMAIL"
            payload["customer_email"] = normalized
        is_dot_mode = is_exclusive and self._exclusive_fulfillment_provider() == "dot_email"
        if is_dot_mode:
            if not self._dot_trigger_email():
                return {}, "DOT_NOT_CONFIGURED"
            if self.settings.execution_mode != "dry_run" and not self.mailer.is_configured():
                return {}, "SMTP_NOT_CONFIGURED"
        trade_no = ""
        marketplace_unavailable = False
        verification_revision = 0
        if row["channel"] == "16688" and not self._is_confirmed_16688_replacement(row):
            order_goods = row.get("goods_no") or sku.get("goods_no")
            if not order_goods:
                return {}, "ORDER_NOT_ELIGIBLE"
            verification_revision = self.ledger.channel16688_verification_revision(code)
            trade_no, marketplace_unavailable, error = self._verify_16688_redemption(code, order_goods)
            if error:
                return {}, error
        state, claimed = self.ledger.claim_for_purchase(
            code, payload, normalized, mask_email(normalized),
            verified_trade_no=trade_no, marketplace_unavailable=marketplace_unavailable,
            verification_revision=verification_revision,
        )
        if state != "claimed":
            return {}, {
                "busy": "CONCURRENT_IN_PROGRESS",
                "spent": "CODE_REVOKED",
                "ineligible": "ORDER_NOT_ELIGIBLE",
                "unconfirmed_stock": "CHANNEL16688_STOCK_IMPORT_PENDING",
            }.get(state, "CODE_NOT_FOUND")
        if marketplace_unavailable:
            self._alert_16688_paused()
        if is_dot_mode:
            dispatched_row, _ = self._dispatch_dot_order(code, claimed, sku, actor="system", dispatch_seq=1)
            return self.public_row(dispatched_row), None
        live_item: Optional[dict[str, Any]] = None
        effective_sku = sku
        routing_meta: Optional[dict[str, Any]] = None
        try:
            if is_exclusive:
                bound_tier = self._row_exclusive_tier(row)
                preflight_ok, reason, cost, live_item, routing_meta = self._exclusive_admin_preflight(
                    sku,
                    tier_override=bound_tier,
                )
                effective_sku = {
                    **sku,
                    "product_id": routing_meta["selected_product_id"],
                    "max_cost_usd": routing_meta["selected_max_cost_usd"],
                }
                error_message = self._preflight_error_message(reason, effective_sku, cost)
                if not preflight_ok and routing_meta.get("routing_reason"):
                    error_message = f"{error_message}（路由：{routing_meta['routing_reason']}）"
            else:
                preflight_ok, reason, cost, live_item = self._upstream_preflight_with_item(sku)
                error_message = self._preflight_error_message(reason, sku, cost)
        except (UpstreamTimeout, UpstreamError, TimeoutError, ValueError, TypeError) as exc:
            logger.warning("upstream preflight failed code=%s sku=%s error_type=%s detail=%s", code, sku["sku_key"], type(exc).__name__, exc)
            reason = self._preflight_exception_reason(exc)
            preflight_ok, cost = False, 0
            error_message = self._format_upstream_exception("上游预检失败", exc)
        if not preflight_ok:
            self.ledger.transition(code, "needs_manual_review", reason, {"last_error_code": reason, "last_error_message": error_message}, ("purchasing",))
            self.alert(code, reason)
            return self.public_row(self.ledger.get_code(code)), None
        if is_exclusive:
            resolved_payload = self._build_purchase_payload(effective_sku, live_item, normalized)
            if routing_meta:
                resolved_payload["selected_tier"] = routing_meta["selected_tier"]
                resolved_payload["selected_product_id"] = routing_meta["selected_product_id"]
                resolved_payload["routing_reason"] = routing_meta["routing_reason"]
            if resolved_payload != payload:
                self.ledger.update_request_payload(code, resolved_payload)
                claimed = {**claimed, "request_payload_json": json.dumps(resolved_payload, ensure_ascii=False)}
            if routing_meta:
                self.ledger.record_audit_event(
                    code,
                    "purchasing",
                    f"exclusive_tier_routed:tier={routing_meta['selected_tier']}:product_id={routing_meta['selected_product_id']}:reason={routing_meta['routing_reason']}"[:240],
                )
        return self._purchase(code, claimed, effective_sku, cost), None

    def _is_confirmed_16688_replacement(self, row: dict[str, Any]) -> bool:
        return bool(row.get("external_order_id")) and self.ledger.has_16688_purchase_evidence(
            row["code"], "16688_confirmed_sale_replacement_issued",
        )

    def _verify_16688_redemption(self, code: str, goods_no: str) -> tuple[str, bool, str]:
        try:
            order = self.channel.verify_order(code, goods_no)
        except (UpstreamError, UpstreamTimeout) as exc:
            if self._channel16688_unavailable(exc):
                return "", True, ""
            return "", False, "CHANNEL16688_VERIFICATION_FAILED"
        if order.get("error") == "ORDER_NOT_ELIGIBLE":
            if order.get("final_rejection"):
                row = self.ledger.get_code(code)
                if row and row["status"] in {"unused", "needs_manual_review"}:
                    self.ledger.transition(
                        code, row["status"], "16688_platform_sale_rejected", allowed=(row["status"],),
                    )
            return "", False, "ORDER_NOT_ELIGIBLE"
        trade_no = str(order.get("trade_no") or "").strip()
        if order.get("ok") and trade_no:
            return trade_no, False, ""
        return "", False, "CHANNEL16688_VERIFICATION_FAILED"

    def _exclusive_invite_email(self, overrides: Optional[dict[str, str]] = None) -> str:
        effective_overrides = overrides if overrides is not None else self._runtime_settings()
        configured = (
            effective_overrides.get("exclusive_admin_invite_email")
            or self.settings.exclusive_admin_invite_email
            or ""
        ).strip()
        if configured:
            return configured
        if self.settings.execution_mode == "dry_run":
            return "store-ultra@example.com"
        return ""

    def _runtime_settings(self) -> dict[str, str]:
        return self.ledger.get_runtime_settings()

    def _exclusive_fulfillment_provider(self, overrides: Optional[dict[str, str]] = None) -> str:
        effective_overrides = overrides if overrides is not None else self._runtime_settings()
        raw = (
            effective_overrides.get("exclusive_admin_fulfillment_provider")
            or self.settings.exclusive_admin_fulfillment_provider
            or "canboso"
        ).strip().lower()
        return raw if raw in DOT_PROVIDERS else "canboso"

    def _exclusive_tier_strategy(self, overrides: Optional[dict[str, str]] = None) -> str:
        effective_overrides = overrides if overrides is not None else self._runtime_settings()
        raw = (
            effective_overrides.get("exclusive_admin_tier_strategy")
            or self.settings.exclusive_admin_tier_strategy
            or "vip_first"
        ).strip().lower()
        return raw if raw in EXCLUSIVE_ADMIN_TIER_STRATEGIES else "vip_first"

    def _exclusive_tier_config(
        self,
        sku: Optional[dict[str, Any]] = None,
        overrides: Optional[dict[str, str]] = None,
    ) -> dict[str, dict[str, Any]]:
        effective_overrides = overrides if overrides is not None else self._runtime_settings()
        default_std_meta = SKUS["ultra_exclusive_admin"]
        sku_pid = str((sku or {}).get("product_id") or "").strip()
        sku_cap_raw = (sku or {}).get("max_cost_usd")
        sku_cap = float(sku_cap_raw) if sku_cap_raw is not None else None

        std_pid = str(effective_overrides.get("exclusive_admin_standard_product_id") or "").strip()
        if not std_pid:
            if sku_pid and sku_pid != default_std_meta["product_id"]:
                std_pid = sku_pid
            else:
                std_pid = str(self.settings.exclusive_admin_standard_product_id or sku_pid or default_std_meta["product_id"]).strip()

        std_cap_override = effective_overrides.get("exclusive_admin_standard_max_cost_usd")
        if std_cap_override not in (None, ""):
            std_cap = float(std_cap_override)
        elif sku_cap is not None and abs(sku_cap - float(default_std_meta["max_cost_usd"])) > 1e-9:
            std_cap = sku_cap
        else:
            std_cap = float(self.settings.exclusive_admin_standard_max_cost_usd)

        vip_pid = str(
            effective_overrides.get("exclusive_admin_vip_product_id")
            or self.settings.exclusive_admin_vip_product_id
            or "6b1b706772c369a98dd224b9"
        ).strip()
        vip_cap_raw = effective_overrides.get("exclusive_admin_vip_max_cost_usd")
        vip_cap = float(vip_cap_raw) if vip_cap_raw not in (None, "") else float(self.settings.exclusive_admin_vip_max_cost_usd)

        vip_pro_pid = str(
            effective_overrides.get("exclusive_admin_vip_pro_product_id")
            or self.settings.exclusive_admin_vip_pro_product_id
            or "6b1d4081160111bfb675e511"
        ).strip()
        vip_pro_cap_raw = effective_overrides.get("exclusive_admin_vip_pro_max_cost_usd")
        vip_pro_cap = float(vip_pro_cap_raw) if vip_pro_cap_raw not in (None, "") else float(self.settings.exclusive_admin_vip_pro_max_cost_usd)

        return {
            "standard": {"product_id": std_pid, "max_cost_usd": std_cap},
            "vip": {"product_id": vip_pid, "max_cost_usd": vip_cap},
            "vip_pro": {"product_id": vip_pro_pid, "max_cost_usd": vip_pro_cap},
        }

    @staticmethod
    def _is_disallowed_exclusive_item(item: dict[str, Any]) -> bool:
        pid = str(item.get("productId") or item.get("product_id") or "").strip()
        if pid and pid in _DISALLOWED_EXCLUSIVE_PRODUCT_IDS:
            return True
        name = str(item.get("name") or item.get("title") or "").strip()
        if name and _DISALLOWED_EXCLUSIVE_DURATION_RE.search(name):
            return True
        return False

    def _exclusive_admin_preflight(
        self,
        sku: dict[str, Any],
        *,
        override: bool = False,
        tier_override: Optional[str] = None,
        explicit_tier_override: bool = False,
        overrides: Optional[dict[str, str]] = None,
    ) -> tuple[bool, str, float, Optional[dict[str, Any]], dict[str, Any]]:
        effective_overrides = overrides if overrides is not None else self._runtime_settings()
        strategy = self._exclusive_tier_strategy(effective_overrides)
        tier_configs = self._exclusive_tier_config(sku, effective_overrides)
        if tier_override:
            tier_order: tuple[str, ...] = (tier_override,)
        else:
            tier_order = EXCLUSIVE_ADMIN_STRATEGY_ORDERS.get(strategy, ("vip", "standard"))

        catalog = self.canboso.list_products()
        products_by_id = {
            str(prod.get("productId") or "").strip(): prod
            for prod in (catalog.get("products") or [])
            if isinstance(prod, dict) and str(prod.get("productId") or "").strip()
        }

        fallback_tier = tier_override if tier_override in tier_configs else "standard"
        skipped: list[str] = []
        balance: Optional[float] = None
        saw_oos = False
        saw_price_limit = False
        saw_low_balance = False
        last_over_cap_price = 0.0
        last_over_cap_cap = tier_configs[fallback_tier]["max_cost_usd"]
        last_low_balance_price = 0.0

        for tier in tier_order:
            cfg = tier_configs[tier]
            pid = cfg["product_id"]
            cap = float(cfg["max_cost_usd"])
            item = products_by_id.get(pid)
            if not item:
                skipped.append(f"{tier}:missing")
                continue
            if pid == ULTRA_ADMIN_CATALOG_ID:
                skipped.append(f"{tier}:catalog_only")
                continue
            if not (override and explicit_tier_override) and self._is_disallowed_exclusive_item(item):
                skipped.append(f"{tier}:disallowed_duration")
                saw_price_limit = True
                last_over_cap_price = float((item.get("price") or {}).get("amount", 0) or 0)
                last_over_cap_cap = cap
                continue
            available = (item.get("availability") or {}).get("available")
            if available == 0:
                skipped.append(f"{tier}:out_of_stock")
                saw_oos = True
                continue
            price = float((item.get("price") or {}).get("amount", 0))
            if price <= 0 or (not override and self._is_price_limit_exceeded(price, cap)):
                skipped.append(f"{tier}:price_limit({price:.2f}>{cap:.2f})")
                saw_price_limit = True
                last_over_cap_price = price
                last_over_cap_cap = cap
                continue
            if balance is None:
                balance_data = self.canboso.get_balance()
                balance = float(balance_data.get("balanceUsd", balance_data.get("balance", 0)))
            if balance < price:
                skipped.append(f"{tier}:low_balance({balance:.2f}<{price:.2f})")
                saw_low_balance = True
                last_low_balance_price = price
                continue
            if tier_override:
                routing_reason = f"tier_override:{tier}"
            elif skipped:
                routing_reason = f"strategy:{strategy}:fallback:{tier}({','.join(skipped)})"
            else:
                routing_reason = f"strategy:{strategy}:primary:{tier}"
            return True, "OK", price, item, {
                "selected_tier": tier,
                "selected_product_id": pid,
                "selected_max_cost_usd": cap,
                "routing_reason": routing_reason,
                "strategy": strategy,
            }

        if saw_low_balance:
            fail_reason, fail_cost = "LOW_BALANCE", last_low_balance_price
        elif saw_price_limit and not saw_oos:
            fail_reason, fail_cost = "PRICE_LIMIT_EXCEEDED", last_over_cap_price
        elif saw_oos and not saw_price_limit:
            fail_reason, fail_cost = "UPSTREAM_OUT_OF_STOCK", 0.0
        elif saw_price_limit:
            fail_reason, fail_cost = "PRICE_LIMIT_EXCEEDED", last_over_cap_price
        else:
            fail_reason, fail_cost = "UPSTREAM_ERROR", 0.0
        if tier_override:
            routing_reason = f"tier_override:{tier_override}:exhausted({','.join(skipped)})"
        else:
            routing_reason = f"strategy:{strategy}:exhausted({','.join(skipped)})"
        return False, fail_reason, fail_cost, None, {
            "selected_tier": None,
            "selected_product_id": tier_configs[fallback_tier]["product_id"],
            "selected_max_cost_usd": last_over_cap_cap,
            "routing_reason": routing_reason,
            "strategy": strategy,
        }

    def _dot_trigger_email(self, overrides: Optional[dict[str, str]] = None) -> str:
        effective_overrides = overrides if overrides is not None else self._runtime_settings()
        configured = (
            effective_overrides.get("dot_trigger_email")
            or self.settings.dot_trigger_email
            or ""
        ).strip().lower()
        if configured:
            return configured
        if self.settings.execution_mode == "dry_run":
            return "dot-bot@example.com"
        return ""

    def _dot_reply_allowed_senders_raw(self, overrides: Optional[dict[str, str]] = None) -> str:
        effective_overrides = overrides if overrides is not None else self._runtime_settings()
        return (
            effective_overrides.get("dot_reply_allowed_senders")
            or self.settings.dot_reply_allowed_senders
            or ""
        ).strip()

    def _dot_reply_allowed_senders(self, overrides: Optional[dict[str, str]] = None) -> set[str]:
        effective_overrides = overrides if overrides is not None else self._runtime_settings()
        raw = self._dot_reply_allowed_senders_raw(effective_overrides)
        parts = [item.strip().lower() for item in re.split(r"[,;\s]+", raw) if item.strip()]
        senders = {item for item in parts if is_valid_email(item)}
        if senders:
            return senders
        trigger = self._dot_trigger_email(effective_overrides)
        return {trigger} if trigger and is_valid_email(trigger) else set()

    def _dot_imap_enabled(self, overrides: Optional[dict[str, str]] = None) -> bool:
        effective_overrides = overrides if overrides is not None else self._runtime_settings()
        if "dot_imap_enabled" in effective_overrides:
            return effective_overrides["dot_imap_enabled"].strip().lower() in {"1", "true", "yes", "on"}
        return bool(self.settings.dot_imap_enabled)

    def _dot_reply_timeout_minutes(self, overrides: Optional[dict[str, str]] = None) -> int:
        effective_overrides = overrides if overrides is not None else self._runtime_settings()
        raw = effective_overrides.get("dot_reply_timeout_minutes")
        if raw is not None:
            try:
                return max(5, min(1440, int(raw)))
            except (TypeError, ValueError):
                pass
        return max(5, min(1440, int(self.settings.dot_reply_timeout_minutes or 20)))

    def _dot_from_domain(self) -> str:
        return (
            (self.settings.smtp_from or "").strip()
            or (self.settings.smtp_username or "").strip()
            or (self.settings.public_base_url or "").strip()
            or "plan2.local"
        )

    def _dot_reply_to(self) -> Optional[str]:
        imap_cfg = resolve_dot_imap_config(self.settings)
        for candidate in (
            self.settings.smtp_from,
            self.settings.smtp_username,
            imap_cfg.get("username"),
        ):
            value = str(candidate or "").strip()
            if value and is_valid_email(value):
                return value
        return None

    @staticmethod
    def _serialize_admin_dot_fulfillment(dot_state: dict[str, Any]) -> Optional[dict[str, Any]]:
        if not dot_state or dot_state.get("provider") != "dot_email":
            return None
        return {
            "provider": str(dot_state.get("provider") or "dot_email"),
            "stage": str(dot_state.get("stage") or "dispatched"),
            "dispatch_count": int(dot_state.get("dispatch_count") or 0),
            "dispatch_message_id": dot_state.get("dispatch_message_id") or None,
            "dispatched_at": dot_state.get("dispatched_at") or None,
            "last_dispatched_at": dot_state.get("last_dispatched_at") or None,
            "reply_count": int(dot_state.get("reply_count") or 0),
            "last_reply_at": dot_state.get("last_reply_at") or None,
            "last_reply_source": dot_state.get("last_reply_source") or None,
            "last_reply_status": dot_state.get("last_reply_status") or None,
            "last_reply_summary": dot_state.get("last_reply_summary") or None,
            "pm_sent": bool(dot_state.get("pm_sent")),
            "buyer_action_code": dot_state.get("buyer_action_code") or None,
            "buyer_action_hint": dot_state.get("buyer_action_hint") or None,
            "error_code": dot_state.get("error_code") or None,
            "api_last_checked_at": dot_state.get("api_last_checked_at") or None,
            "api_last_status": dot_state.get("api_last_status") or None,
            "timeout_alerted_at": dot_state.get("timeout_alerted_at") or None,
            "buyer_recheck_count": int(dot_state.get("buyer_recheck_count") or 0),
            "last_buyer_recheck_at": dot_state.get("last_buyer_recheck_at") or None,
        }

    def _smtp_sender_emails(self) -> set[str]:
        senders: set[str] = set()
        for raw_sender in (self.settings.smtp_from, self.settings.smtp_username):
            parsed_addr = parseaddr(str(raw_sender or ""))[1].strip().lower()
            if parsed_addr:
                senders.add(parsed_addr)
        return senders

    def get_exclusive_settings(self) -> dict[str, Any]:
        overrides = self._runtime_settings()
        invite_email = self._exclusive_invite_email(overrides)
        provider = self._exclusive_fulfillment_provider(overrides)
        tier_strategy = self._exclusive_tier_strategy(overrides)
        sku_row = self.ledger.get_sku("ultra_exclusive_admin")
        tier_cfg = self._exclusive_tier_config(sku_row, overrides)
        trigger_email = self._dot_trigger_email(overrides)
        allowed_senders_raw = self._dot_reply_allowed_senders_raw(overrides)
        imap_enabled = self._dot_imap_enabled(overrides)
        timeout_minutes = self._dot_reply_timeout_minutes(overrides)
        smtp_configured = self.mailer.is_configured()
        imap_configured = bool(getattr(self.imap_client, "is_configured", False))
        webhook_configured = bool((self.settings.dot_webhook_token or "").strip())
        status_api_configured = bool(
            self.dot_status_client is not None and getattr(self.dot_status_client, "is_configured", True)
        )
        smtp_senders = self._smtp_sender_emails()
        trigger_low = trigger_email.strip().lower()
        invite_low = invite_email.strip().lower()
        dot_ready = bool(
            invite_low
            and trigger_low
            and trigger_low != invite_low
            and trigger_low not in smtp_senders
            and (self.settings.execution_mode == "dry_run" or smtp_configured)
        )
        return {
            "exclusive_admin_invite_email": invite_email,
            "exclusive_admin_fulfillment_provider": provider,
            "exclusive_admin_tier_strategy": tier_strategy,
            "exclusive_admin_standard_product_id": tier_cfg["standard"]["product_id"],
            "exclusive_admin_standard_max_cost_usd": tier_cfg["standard"]["max_cost_usd"],
            "exclusive_admin_vip_product_id": tier_cfg["vip"]["product_id"],
            "exclusive_admin_vip_max_cost_usd": tier_cfg["vip"]["max_cost_usd"],
            "exclusive_admin_vip_pro_product_id": tier_cfg["vip_pro"]["product_id"],
            "exclusive_admin_vip_pro_max_cost_usd": tier_cfg["vip_pro"]["max_cost_usd"],
            "dot_trigger_email": trigger_email,
            "dot_reply_allowed_senders": allowed_senders_raw,
            "dot_imap_enabled": imap_enabled,
            "dot_reply_timeout_minutes": timeout_minutes,
            "overrides": sorted(overrides.keys()),
            "capabilities": {
                "smtp_configured": smtp_configured,
                "imap_configured": imap_configured,
                "webhook_configured": webhook_configured,
                "status_api_configured": status_api_configured,
                "dot_ready": dot_ready,
            },
        }

    def update_exclusive_settings(self, updates: dict[str, Any]) -> tuple[dict[str, Any], Optional[str]]:
        normalized: dict[str, Optional[str]] = {}
        for key, raw_val in updates.items():
            if key not in self.ledger.RUNTIME_SETTING_KEYS:
                return {}, "DOT_INVALID_PAYLOAD"
            if key == "exclusive_admin_fulfillment_provider":
                if raw_val is None or str(raw_val).strip() == "":
                    normalized[key] = None
                else:
                    val = str(raw_val).strip().lower()
                    if val not in DOT_PROVIDERS:
                        return {}, "DOT_INVALID_PAYLOAD"
                    normalized[key] = val
            elif key == "exclusive_admin_tier_strategy":
                if raw_val is None or str(raw_val).strip() == "":
                    normalized[key] = None
                else:
                    val = str(raw_val).strip().lower()
                    if val not in EXCLUSIVE_ADMIN_TIER_STRATEGIES:
                        return {}, "DOT_INVALID_PAYLOAD"
                    normalized[key] = val
            elif key in {
                "exclusive_admin_standard_product_id",
                "exclusive_admin_vip_product_id",
                "exclusive_admin_vip_pro_product_id",
            }:
                if raw_val is None or str(raw_val).strip() == "":
                    normalized[key] = None
                else:
                    pid_val = str(raw_val).strip()
                    if pid_val == ULTRA_ADMIN_CATALOG_ID:
                        return {}, "CATALOG_ONLY_PRODUCT"
                    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", pid_val):
                        return {}, "DOT_INVALID_PAYLOAD"
                    normalized[key] = pid_val
            elif key in {
                "exclusive_admin_standard_max_cost_usd",
                "exclusive_admin_vip_max_cost_usd",
                "exclusive_admin_vip_pro_max_cost_usd",
            }:
                if raw_val is None or str(raw_val).strip() == "":
                    normalized[key] = None
                else:
                    if isinstance(raw_val, bool):
                        return {}, "DOT_INVALID_PAYLOAD"
                    try:
                        cap_val = float(raw_val)
                    except (TypeError, ValueError):
                        return {}, "DOT_INVALID_PAYLOAD"
                    if not math.isfinite(cap_val) or cap_val < 0 or cap_val > 500.0:
                        return {}, "DOT_INVALID_PAYLOAD"
                    normalized[key] = f"{cap_val:.2f}"
            elif key in {"exclusive_admin_invite_email", "dot_trigger_email"}:
                if raw_val is None or str(raw_val).strip() == "":
                    normalized[key] = None
                else:
                    email_val = normalize_email_input(str(raw_val))
                    if not is_valid_email(email_val):
                        return {}, "INVALID_EMAIL"
                    normalized[key] = email_val
            elif key == "dot_reply_allowed_senders":
                if raw_val is None or str(raw_val).strip() == "":
                    normalized[key] = None
                else:
                    parts = [
                        normalize_email_input(item)
                        for item in re.split(r"[,;\s]+", str(raw_val))
                        if item.strip()
                    ]
                    if not parts:
                        normalized[key] = None
                    else:
                        deduped: list[str] = []
                        for item in parts:
                            if not is_valid_email(item):
                                return {}, "INVALID_EMAIL"
                            if item not in deduped:
                                deduped.append(item)
                        normalized[key] = ",".join(deduped)
            elif key == "dot_imap_enabled":
                if raw_val is None:
                    normalized[key] = None
                elif isinstance(raw_val, bool):
                    normalized[key] = "true" if raw_val else "false"
                else:
                    low = str(raw_val).strip().lower()
                    if low in {"1", "true", "yes", "on"}:
                        normalized[key] = "true"
                    elif low in {"0", "false", "no", "off"}:
                        normalized[key] = "false"
                    elif not low:
                        normalized[key] = None
                    else:
                        return {}, "DOT_INVALID_PAYLOAD"
            elif key == "dot_reply_timeout_minutes":
                if raw_val is None or str(raw_val).strip() == "":
                    normalized[key] = None
                else:
                    if isinstance(raw_val, bool):
                        return {}, "DOT_INVALID_PAYLOAD"
                    try:
                        minutes = int(raw_val)
                    except (TypeError, ValueError):
                        return {}, "DOT_INVALID_PAYLOAD"
                    if minutes < 5 or minutes > 1440:
                        return {}, "DOT_INVALID_PAYLOAD"
                    normalized[key] = str(minutes)
        merged_overrides = dict(self._runtime_settings())
        for key, val in normalized.items():
            if val is None:
                merged_overrides.pop(key, None)
            else:
                merged_overrides[key] = val
        effective_provider = self._exclusive_fulfillment_provider(merged_overrides)
        if effective_provider == "dot_email":
            effective_invite = (
                merged_overrides.get("exclusive_admin_invite_email")
                or self.settings.exclusive_admin_invite_email
                or ""
            ).strip().lower()
            effective_trigger = (
                merged_overrides.get("dot_trigger_email")
                or self.settings.dot_trigger_email
                or ""
            ).strip().lower()
            smtp_senders = self._smtp_sender_emails()
            missing: list[str] = []
            if not effective_invite:
                missing.append("店铺会员邮箱")
            if not effective_trigger:
                missing.append("Dot 触发派单邮箱")
            if effective_invite and effective_trigger and effective_trigger == effective_invite:
                missing.append("Dot 触发派单邮箱不能与店铺会员邮箱相同")
            if effective_trigger and effective_trigger in smtp_senders:
                missing.append("Dot 触发派单邮箱不能与系统发信邮箱相同")
            if self.settings.execution_mode != "dry_run" and not self.mailer.is_configured():
                missing.append("服务端 SMTP 发信配置")
            if missing:
                return {
                    "missing": missing,
                    "message": "切换或保持 Dot 模式前请先补齐/修正：" + "；".join(missing),
                }, "DOT_CONFIG_INCOMPLETE"
        self.ledger.set_runtime_settings(normalized)
        return self.get_exclusive_settings(), None

    def _dispatch_dot_order(
        self,
        code: str,
        row: dict[str, Any],
        sku: dict[str, Any],
        *,
        actor: str = "system",
        dispatch_seq: int = 1,
        prev_state: Optional[dict[str, Any]] = None,
        action: str = "ORDER_AND_PM",
        previous_error_code: Optional[str] = None,
        existing_upstream_order_code: Optional[str] = None,
        recheck_note: Optional[str] = None,
        stage: str = "dispatched",
    ) -> tuple[dict[str, Any], bool]:
        with self._dot_code_lock(code):
            current_row = self.ledger.get_code(code) or row
            initial_status = str(current_row.get("status") or "").strip().lower()
            base_state = (
                dict(prev_state)
                if isinstance(prev_state, dict)
                else parse_dot_state(current_row.get("dot_fulfillment_json"))
            )
            prev_count = int(base_state.get("dispatch_count") or 0)
            prev_stage = str(base_state.get("stage") or "").strip().lower()
            trigger_email = self._dot_trigger_email().strip()
            store_invite_email = self._exclusive_invite_email().lower()
            buyer_email = str(current_row.get("buyer_email") or "").strip().lower()
            idempotency_key = str(current_row.get("idempotency_key") or f"plan2-dot-{code.lower()}").strip()
            max_cost_usd = float(sku.get("max_cost_usd") or 0.0)
            seq = max(1, int(dispatch_seq))
            now = now_iso()
            subject, body, message_id, headers = build_dot_dispatch_email(
                code=code,
                idempotency_key=idempotency_key,
                sku_key=sku["sku_key"],
                buyer_email=buyer_email,
                store_invite_email=store_invite_email,
                max_cost_usd=max_cost_usd,
                dispatch_seq=seq,
                created_at=current_row.get("submitted_at") or now,
                from_domain=self._dot_from_domain(),
                action=action,
                previous_error_code=previous_error_code,
                existing_upstream_order_code=existing_upstream_order_code,
                recheck_note=recheck_note,
            )
            reply_to = self._dot_reply_to()
            clean_base_state = {
                k: v
                for k, v in base_state.items()
                if k not in {"switched_from_dot", "switched_to_canboso_at"}
            }
            dispatching_state = {
                **clean_base_state,
                "provider": "dot_email",
                "stage": "dispatching",
                "dispatch_count": prev_count,
                "pending_dispatch_seq": seq,
                "dispatch_message_id": message_id,
                "dispatching_at": now,
                "last_updated_at": now,
            }
            pre_updated = self.ledger.update_dot_fulfillment(
                code,
                dispatching_state,
                extra_updates=None,
                audit_reason=None,
                actor=actor,
                protect_terminal=True,
                expected_order=row if actor == "admin" else None,
            )
            if pre_updated is None:
                return self.ledger.get_code(code) or current_row, False
            try:
                if not trigger_email:
                    raise RuntimeError("Dot trigger email is not configured")
                raw_sent_id = self.mailer.send(
                    subject,
                    body,
                    to_email=trigger_email,
                    reply_to=reply_to,
                    message_id=message_id,
                    headers=headers,
                )
                sent_message_id = str(raw_sent_id or "").strip()
                if not sent_message_id:
                    if self.settings.execution_mode != "dry_run":
                        raise RuntimeError("SMTP send returned empty message id")
                    sent_message_id = message_id
            except Exception as exc:
                logger.warning("dot dispatch email failed code=%s error=%s", code, type(exc).__name__)
                err_msg = f"Dot 派单邮件发送失败：{type(exc).__name__}"
                is_first_clean_dispatch = (
                    seq == 1
                    and prev_count == 0
                    and prev_stage != "dispatching"
                    and not str(base_state.get("dispatch_message_id") or "").strip()
                    and (initial_status == "purchasing" or prev_stage == "dispatch_failed")
                )
                if is_first_clean_dispatch:
                    failed_state = {
                        **base_state,
                        "provider": "dot_email",
                        "stage": "dispatch_failed",
                        "dispatch_count": 0,
                        "error_code": "DOT_EMAIL_SEND_FAILED",
                        "last_updated_at": now,
                    }
                    failed_state.pop("dispatch_message_id", None)
                    failed_state.pop("pending_dispatch_seq", None)
                    failed_state.pop("dispatching_at", None)
                else:
                    failed_state = {
                        **base_state,
                        "provider": "dot_email",
                        "stage": "failed",
                        "dispatch_count": prev_count,
                        "error_code": "DOT_EMAIL_SEND_FAILED",
                        "last_updated_at": now,
                    }
                    if "pending_dispatch_seq" not in base_state:
                        failed_state.pop("pending_dispatch_seq", None)
                    if "dispatching_at" not in base_state:
                        failed_state.pop("dispatching_at", None)
                updated = self.ledger.update_dot_fulfillment(
                    code,
                    failed_state,
                    extra_updates={
                        "status": "needs_manual_review",
                        "last_error_code": "DOT_EMAIL_SEND_FAILED",
                        "last_error_message": err_msg,
                    },
                    audit_reason="dot_email_send_failed" if actor == "system" else "admin_dot_dispatch_failed",
                    actor=actor,
                    protect_terminal=True,
                )
                self.alert(code, "DOT_EMAIL_SEND_FAILED")
                return updated or self.ledger.get_code(code) or current_row, False

            prev_ids = [str(item) for item in (base_state.get("dispatch_message_ids") or []) if item]
            prev_mid = str(base_state.get("dispatch_message_id") or "").strip()
            if prev_mid and prev_mid not in prev_ids:
                prev_ids.append(prev_mid)
            if sent_message_id and sent_message_id not in prev_ids:
                prev_ids.append(sent_message_id)
            prev_ids = prev_ids[-20:]
            dispatched_state = {
                **base_state,
                "provider": "dot_email",
                "stage": stage,
                "dispatch_count": seq,
                "dispatch_message_id": sent_message_id,
                "dispatch_message_ids": prev_ids,
                "dispatched_at": base_state.get("dispatched_at") or now,
                "last_dispatched_at": now,
                "reply_count": int(base_state.get("reply_count") or 0),
                "reply_count_at_last_dispatch": int(base_state.get("reply_count") or 0),
                "pm_sent": bool(base_state.get("pm_sent")),
                "buyer_action_code": None,
                "buyer_action_hint": None,
                "error_code": None,
                "timeout_alerted_at": None,
                "processed_event_ids": list(base_state.get("processed_event_ids") or [])[-50:],
                "last_updated_at": now,
            }
            dispatched_state.pop("pending_dispatch_seq", None)
            dispatched_state.pop("dispatching_at", None)
            updated = self.ledger.update_dot_fulfillment(
                code,
                dispatched_state,
                extra_updates={
                    "status": "waiting_fulfillment",
                    "last_error_code": None,
                    "last_error_message": None,
                },
                audit_reason="dot_email_dispatched" if actor == "system" else "admin_dot_dispatched",
                actor=actor,
                protect_terminal=True,
            )
            return updated or self.ledger.get_code(code) or current_row, True

    def _dot_code_lock(self, code: str) -> threading.RLock:
        key = str(code or "").strip().upper()
        with self._dot_code_locks_guard:
            lock = self._dot_code_locks.get(key)
            if lock is None:
                lock = threading.RLock()
                self._dot_code_locks[key] = lock
            return lock

    def apply_dot_update(
        self,
        code: str,
        status: str,
        *,
        source: str = "webhook",
        upstream_order_code: Optional[str] = None,
        cost_usd: Optional[float] = None,
        pm_sent: Optional[bool] = None,
        note: Optional[str] = None,
        buyer_hint: Optional[str] = None,
        error_code: Optional[str] = None,
        event_id: Optional[str] = None,
        reply_message_id: Optional[str] = None,
        poll_now: bool = True,
        actor: str = "system",
    ) -> tuple[dict[str, Any], Optional[str]]:
        norm = normalize_dot_status(status, pm_sent=pm_sent)
        if norm is None:
            return {}, "DOT_INVALID_PAYLOAD"

        dedupe_id = (event_id or reply_message_id or "").strip()
        clean_note = clean_summary_text(note, max_len=300)
        clean_upstream = (upstream_order_code or "").strip()[:100] or None
        parsed_cost = self._canboso_usd_amount(cost_usd) if cost_usd is not None else None
        meta: dict[str, Any] = {"alert_error_code": None, "newly_bound_upstream": False}

        def _build_update(
            row: dict[str, Any],
        ) -> tuple[str, Optional[dict[str, Any]], Optional[dict[str, Any]], Optional[str]]:
            if not is_exclusive_admin_sku(row["sku_key"]):
                return "not_applicable", None, None, None
            dot_state = parse_dot_state(row.get("dot_fulfillment_json"))
            if dot_state.get("provider") == "canboso" or bool(dot_state.get("switched_from_dot")):
                return "conflict_existing_upstream", None, None, None
            processed_ids = [str(item) for item in (dot_state.get("processed_event_ids") or []) if item]
            if dedupe_id and dedupe_id in processed_ids:
                return "duplicate", None, None, None
            if row["status"] in DOT_TERMINAL_STATUSES:
                return "ignored_terminal", None, None, None
            if row["status"] in {"unused", "purchasing"}:
                return "not_applicable", None, None, None

            now = now_iso()
            prev_upstream = str(row.get("upstream_order_code") or "").strip()
            prev_upstream_status = str(row.get("upstream_status") or "").strip()
            has_existing_upstream = bool(prev_upstream or prev_upstream_status or row.get("cost_usd") is not None)
            if dot_state.get("provider") != "dot_email" and has_existing_upstream:
                return "conflict_existing_upstream", None, None, None
            if prev_upstream and source != "admin" and clean_upstream and clean_upstream != prev_upstream:
                return "conflict_existing_upstream", None, None, None

            cur_status = str(row.get("status") or "").strip().lower()
            cur_stage = str(dot_state.get("stage") or "").strip().lower()
            is_non_admin = source != "admin"
            stale_stage_regression = is_non_admin and (
                (
                    cur_stage == "pm_sent"
                    and norm.dot_stage in {"dispatched", "rechecking", "accepted", "processing", "ordered"}
                )
                or (
                    cur_stage == "ordered"
                    and norm.dot_stage in {"dispatched", "accepted", "processing"}
                )
            )
            stale_review_regression = (
                is_non_admin
                and cur_status == "needs_manual_review"
                and cur_stage != "rechecking"
                and norm.dot_stage in {"dispatched", "accepted", "processing"}
            )
            is_stale_regression = stale_stage_regression or stale_review_regression

            meta["newly_bound_upstream"] = bool(clean_upstream and clean_upstream != prev_upstream)
            if dedupe_id:
                processed_ids.append(dedupe_id)
                processed_ids = processed_ids[-50:]

            ordered_seen = (
                bool(dot_state.get("ordered_seen"))
                or norm.dot_stage in {"ordered", "pm_sent", "completed"}
                or bool(clean_upstream)
                or bool(prev_upstream)
                or parsed_cost is not None
                or row.get("cost_usd") is not None
            )

            next_state = {
                **dot_state,
                "provider": dot_state.get("provider") or "dot_email",
                "stage": cur_stage if (is_stale_regression and cur_stage) else norm.dot_stage,
                "dispatch_count": int(dot_state.get("dispatch_count") or 0),
                "reply_count": int(dot_state.get("reply_count") or 0) + 1,
                "last_reply_at": now,
                "last_reply_source": source,
                "last_reply_status": (
                    dot_state.get("last_reply_status") or cur_stage or norm.canonical_status
                    if is_stale_regression
                    else norm.canonical_status
                ),
                "last_reply_summary": (
                    dot_state.get("last_reply_summary") or clean_note
                    if is_stale_regression
                    else (clean_note or dot_state.get("last_reply_summary"))
                ),
                "pm_sent": True if (pm_sent is True or norm.dot_stage == "pm_sent") else bool(dot_state.get("pm_sent")),
                "ordered_seen": ordered_seen,
                "processed_event_ids": processed_ids,
                "last_updated_at": now,
            }
            if source == "webhook":
                next_state["last_webhook_at"] = now

            extra_updates: dict[str, Any] = {}
            if clean_upstream and (not is_stale_regression or not prev_upstream):
                extra_updates["upstream_order_code"] = clean_upstream
            if parsed_cost is not None and (not is_stale_regression or row.get("cost_usd") is None):
                extra_updates["cost_usd"] = parsed_cost

            if is_stale_regression:
                pass
            elif norm.order_status == "completed":
                next_state["buyer_action_code"] = None
                next_state["buyer_action_hint"] = None
                next_state["error_code"] = None
                extra_updates.update(
                    {
                        "status": "completed",
                        "completed_at": row.get("completed_at") or now,
                        "last_error_code": None,
                        "last_error_message": None,
                    }
                )
            elif norm.order_status == "waiting_fulfillment":
                safe_hint = sanitize_buyer_hint(buyer_hint)
                next_state["buyer_action_code"] = None
                next_state["buyer_action_hint"] = safe_hint
                next_state["error_code"] = None
                extra_updates.update(
                    {
                        "status": "waiting_fulfillment",
                        "last_error_code": None,
                        "last_error_message": None,
                    }
                )
            else:
                resolved_err = (error_code or norm.error_code or "DOT_FULFILLMENT_FAILED").strip().upper()[:64]
                safe_hint = sanitize_buyer_hint(buyer_hint, fallback=norm.default_buyer_hint)
                next_state["error_code"] = resolved_err
                next_state["buyer_action_code"] = resolved_err if norm.dot_stage == "action_required" else None
                next_state["buyer_action_hint"] = safe_hint
                extra_updates.update(
                    {
                        "status": "needs_manual_review",
                        "last_error_code": resolved_err,
                        "last_error_message": clean_note or safe_hint or resolved_err,
                    }
                )
                meta["alert_error_code"] = resolved_err

            audit_reason = "admin_dot_updated" if source == "admin" else norm.audit_reason
            return "apply", next_state, extra_updates, audit_reason

        with self._dot_code_lock(code):
            outcome, updated_row = self.ledger.apply_dot_update_atomic(code, _build_update, actor=actor)

        if outcome == "not_found" or not updated_row:
            return {}, "CODE_NOT_FOUND"
        if outcome == "not_applicable":
            return {}, "DOT_NOT_APPLICABLE"
        if outcome == "conflict_existing_upstream":
            return {}, "DOT_CONFLICT_EXISTING_UPSTREAM"
        if outcome == "duplicate":
            return {
                "ok": True,
                "code": code,
                "status": updated_row["status"],
                "dot_stage": parse_dot_state(updated_row.get("dot_fulfillment_json")).get("stage"),
                "duplicate": True,
                "ignored": False,
                "upstream_polled": False,
            }, None
        if outcome == "ignored_terminal":
            return {
                "ok": True,
                "code": code,
                "status": updated_row["status"],
                "dot_stage": parse_dot_state(updated_row.get("dot_fulfillment_json")).get("stage"),
                "duplicate": False,
                "ignored": True,
                "upstream_polled": False,
            }, None

        alert_error_code = meta["alert_error_code"]
        if alert_error_code and source != "admin":
            self.alert(code, alert_error_code)

        upstream_polled = False
        final_row = updated_row
        final_dot_state = parse_dot_state(final_row.get("dot_fulfillment_json"))
        is_dot_order = final_dot_state.get("provider") == "dot_email"
        can_poll_dot_status = bool(
            self.dot_status_client is not None and getattr(self.dot_status_client, "is_configured", True)
        )
        if (
            poll_now
            and final_row["status"] == "waiting_fulfillment"
            and final_row.get("upstream_order_code")
            and (not is_dot_order or can_poll_dot_status)
            and (meta["newly_bound_upstream"] or source == "admin" or bool(clean_upstream))
        ):
            try:
                self.poll(code)
                upstream_polled = True
                final_row = self.ledger.get_code(code) or final_row
            except Exception as exc:
                logger.warning("dot post-update upstream poll failed code=%s error=%s", code, type(exc).__name__)

        final_dot_state = parse_dot_state(final_row.get("dot_fulfillment_json"))
        return {
            "ok": True,
            "code": code,
            "status": final_row["status"],
            "dot_stage": final_dot_state.get("stage"),
            "duplicate": False,
            "ignored": False,
            "upstream_polled": upstream_polled,
        }, None

    def _check_dot_reply_timeout_for_row(
        self,
        row: dict[str, Any],
        dot_state: Optional[dict[str, Any]] = None,
    ) -> bool:
        if row.get("status") != "waiting_fulfillment":
            return False
        state = dict(dot_state) if isinstance(dot_state, dict) else parse_dot_state(row.get("dot_fulfillment_json"))
        if state.get("provider") != "dot_email":
            return False
        stage = str(state.get("stage") or "").strip().lower()
        if row.get("upstream_order_code") and stage not in {"dispatched", "rechecking"}:
            return False
        reply_baseline = int(state.get("reply_count_at_last_dispatch") or 0)
        if int(state.get("reply_count") or 0) > reply_baseline or state.get("timeout_alerted_at"):
            return False
        base_ts = state.get("last_dispatched_at") or state.get("dispatched_at") or row.get("submitted_at")
        if not base_ts:
            return False
        try:
            base_dt = datetime.fromisoformat(str(base_ts))
        except ValueError:
            return False
        timeout_minutes = self._dot_reply_timeout_minutes()
        now_dt = datetime.now(timezone.utc).astimezone()
        if now_dt - base_dt < timedelta(minutes=timeout_minutes):
            return False
        code = row["code"]
        alert_meta: dict[str, int] = {"dispatch_seq": max(1, int(state.get("dispatch_count") or 1))}

        def _build_timeout(
            fresh_row: dict[str, Any],
        ) -> tuple[str, Optional[dict[str, Any]], Optional[dict[str, Any]], Optional[str]]:
            if fresh_row.get("status") != "waiting_fulfillment":
                return "skip", None, None, None
            fresh_state = parse_dot_state(fresh_row.get("dot_fulfillment_json"))
            if fresh_state.get("provider") != "dot_email":
                return "skip", None, None, None
            fresh_stage = str(fresh_state.get("stage") or "").strip().lower()
            if fresh_row.get("upstream_order_code") and fresh_stage not in {"dispatched", "rechecking"}:
                return "skip", None, None, None
            fresh_baseline = int(fresh_state.get("reply_count_at_last_dispatch") or 0)
            if int(fresh_state.get("reply_count") or 0) > fresh_baseline or fresh_state.get("timeout_alerted_at"):
                return "skip", None, None, None
            fresh_base_ts = (
                fresh_state.get("last_dispatched_at")
                or fresh_state.get("dispatched_at")
                or fresh_row.get("submitted_at")
            )
            if not fresh_base_ts:
                return "skip", None, None, None
            try:
                fresh_base_dt = datetime.fromisoformat(str(fresh_base_ts))
            except ValueError:
                return "skip", None, None, None
            if datetime.now(timezone.utc).astimezone() - fresh_base_dt < timedelta(minutes=timeout_minutes):
                return "skip", None, None, None
            alert_meta["dispatch_seq"] = max(1, int(fresh_state.get("dispatch_count") or 1))
            now = now_iso()
            next_state = {**fresh_state, "timeout_alerted_at": now, "last_updated_at": now}
            return "apply", next_state, {}, "dot_reply_timeout_alerted"

        with self._dot_code_lock(code):
            outcome, _ = self.ledger.apply_dot_update_atomic(code, _build_timeout, actor="system")
        if outcome != "updated":
            return False
        seq = alert_meta["dispatch_seq"]
        alert_reason = "DOT_REPLY_TIMEOUT" if seq <= 1 else f"DOT_REPLY_TIMEOUT_S{seq}"
        self.alert(code, alert_reason)
        return True

    def check_dot_reply_timeouts(self) -> list[str]:
        alerted: list[str] = []
        for row in self.ledger.list_active_dot_waiting_codes():
            if self._check_dot_reply_timeout_for_row(row):
                alerted.append(row["code"])
        return alerted

    def sync_dot_replies(self) -> tuple[dict[str, Any], Optional[str]]:
        if not getattr(self.imap_client, "is_configured", False):
            return {}, "DOT_IMAP_NOT_CONFIGURED"
        with self._dot_sync_lock:
            allowed_senders = self._dot_reply_allowed_senders()
            try:
                mails = self.imap_client.fetch_recent_replies(allowed_senders)
            except Exception as exc:
                logger.warning("dot imap fetch failed error=%s", type(exc).__name__)
                return {
                    "ok": False,
                    "checked": 0,
                    "matched": 0,
                    "test_matched": 0,
                    "updated_codes": [],
                    "ignored": 0,
                    "errors": [f"IMAP 拉取失败：{type(exc).__name__}"],
                }, None

            checked = len(mails)
            matched = 0
            test_matched = 0
            ignored = 0
            updated_codes: list[str] = []
            errors: list[str] = []
            for mail in mails:
                parsed = parse_dot_reply(
                    from_header=mail.from_header,
                    subject=mail.subject,
                    body=mail.body,
                    message_id=mail.message_id,
                    in_reply_to=mail.in_reply_to,
                    references=mail.references,
                    allowed_senders=allowed_senders,
                )
                if parsed.ignored:
                    if parsed.is_test_reply:
                        test_matched += 1
                        try:
                            self.imap_client.mark_seen(mail.uid)
                        except Exception as exc:
                            logger.warning("dot imap mark_seen failed uid=%s error=%s", mail.uid, type(exc).__name__)
                    else:
                        ignored += 1
                        mark_unmatched = getattr(self.imap_client, "mark_unmatched", None)
                        if callable(mark_unmatched):
                            mark_unmatched(mail.uid)
                        if parsed.ignore_reason == "subject_body_code_mismatch":
                            mismatch_seed = (
                                parsed.reply_message_id
                                or mail.message_id
                                or f"{mail.uid}:{mail.subject}:subject_body_code_mismatch"
                            ).strip()
                            mismatch_key = (
                                f"dot_conflict:{hashlib.sha256(mismatch_seed.encode('utf-8')).hexdigest()[:32]}"
                            )
                            if self.ledger.claim_notification(mismatch_key):
                                errors.append(f"uid={mail.uid}: subject_body_code_mismatch")
                    continue

                thread_row = (
                    self.ledger.find_code_by_dot_message_id(parsed.in_reply_to_ids)
                    if parsed.in_reply_to_ids
                    else None
                )
                code_row = self.ledger.get_code(parsed.code) if parsed.code else None
                if thread_row and parsed.code and thread_row["code"].upper() != parsed.code.upper():
                    conflict_seed = (
                        parsed.reply_message_id
                        or mail.message_id
                        or f"{mail.uid}:{mail.subject}:{thread_row['code']}:{parsed.code}"
                    ).strip()
                    conflict_key = (
                        f"dot_conflict:{hashlib.sha256(conflict_seed.encode('utf-8')).hexdigest()[:32]}"
                    )
                    if self.ledger.claim_notification(conflict_key):
                        self.ledger.record_audit_event(
                            thread_row["code"],
                            thread_row["status"],
                            "dot_reply_code_conflict",
                        )
                        self.alert(thread_row["code"], "DOT_REPLY_CODE_CONFLICT")
                        errors.append(
                            f"uid={mail.uid}: in_reply_to {thread_row['code']} conflicts with code {parsed.code}"
                        )
                    ignored += 1
                    continue

                target_row = code_row or thread_row
                if not target_row:
                    ignored += 1
                    mark_unmatched = getattr(self.imap_client, "mark_unmatched", None)
                    if callable(mark_unmatched):
                        mark_unmatched(mail.uid)
                    continue

                res, err = self.apply_dot_update(
                    target_row["code"],
                    parsed.status or "processing",
                    source="imap",
                    upstream_order_code=parsed.upstream_order_code,
                    cost_usd=parsed.cost_usd,
                    pm_sent=parsed.pm_sent,
                    note=parsed.note,
                    buyer_hint=parsed.buyer_hint,
                    error_code=parsed.error_code,
                    event_id=parsed.event_id,
                    reply_message_id=parsed.reply_message_id,
                    poll_now=True,
                    actor="system",
                )
                if err:
                    if err == "DOT_CONFLICT_EXISTING_UPSTREAM":
                        fresh_row = self.ledger.get_code(target_row["code"]) or target_row
                        fresh_dot_state = parse_dot_state(fresh_row.get("dot_fulfillment_json"))
                        if fresh_dot_state.get("switched_from_dot") or fresh_dot_state.get("provider") == "canboso":
                            try:
                                self.imap_client.mark_seen(mail.uid)
                            except Exception as exc:
                                logger.warning(
                                    "dot imap mark_seen failed uid=%s error=%s",
                                    mail.uid,
                                    type(exc).__name__,
                                )
                            ignored += 1
                            continue
                    errors.append(f"uid={mail.uid}: {err}")
                    ignored += 1
                    continue
                try:
                    self.imap_client.mark_seen(mail.uid)
                except Exception as exc:
                    logger.warning("dot imap mark_seen failed uid=%s error=%s", mail.uid, type(exc).__name__)
                if res.get("duplicate") or res.get("ignored"):
                    ignored += 1
                else:
                    matched += 1
                    if target_row["code"] not in updated_codes:
                        updated_codes.append(target_row["code"])

            return {
                "ok": len(errors) == 0,
                "checked": checked,
                "matched": matched,
                "test_matched": test_matched,
                "updated_codes": updated_codes,
                "ignored": ignored,
                "errors": errors,
            }, None

    def public_dot_sync_cooldown_remaining(self) -> int:
        now_mono = time.monotonic()
        with self._public_dot_sync_guard:
            if self._public_dot_sync_at is None:
                return 0
            elapsed = now_mono - self._public_dot_sync_at
            if elapsed >= 15.0:
                return 0
            return max(1, int(math.ceil(15.0 - elapsed)))

    def try_sync_dot_replies_on_public_refresh(self) -> tuple[bool, int]:
        if not self._dot_imap_enabled() or not getattr(self.imap_client, "is_configured", False):
            return False, 0
        now_mono = time.monotonic()
        with self._public_dot_sync_guard:
            if self._public_dot_sync_at is not None and (now_mono - self._public_dot_sync_at) < 15.0:
                remaining = max(1, int(math.ceil(15.0 - (now_mono - self._public_dot_sync_at))))
                return False, remaining
            self._public_dot_sync_at = now_mono
        try:
            self.sync_dot_replies()
            return True, 15
        except Exception as exc:
            logger.warning("public refresh dot imap sync failed error=%s", type(exc).__name__)
            return False, 15

    def send_dot_test_email(self) -> tuple[dict[str, Any], Optional[str]]:
        trigger_email = self._dot_trigger_email()
        if not trigger_email:
            return {}, "DOT_NOT_CONFIGURED"
        if self.settings.execution_mode != "dry_run" and not self.mailer.is_configured():
            return {}, "SMTP_NOT_CONFIGURED"
        subject, body, message_id, headers = build_dot_test_email(
            store_invite_email=self._exclusive_invite_email(),
            from_domain=self._dot_from_domain(),
        )
        try:
            raw_sent_id = self.mailer.send(
                subject,
                body,
                to_email=trigger_email,
                reply_to=self._dot_reply_to(),
                message_id=message_id,
                headers=headers,
            )
            sent_id = str(raw_sent_id or "").strip()
            if not sent_id:
                if self.settings.execution_mode != "dry_run":
                    raise RuntimeError("SMTP send returned empty message id")
                sent_id = message_id
        except Exception as exc:
            logger.warning("dot test email failed error=%s", type(exc).__name__)
            return {}, "SMTP_ERROR"
        return {
            "ok": True,
            "recipient": trigger_email,
            "message_id": sent_id,
            "mode": self.settings.execution_mode,
        }, None

    def admin_dot_dispatch(self, code: str, *, force: bool = False) -> tuple[dict[str, Any], Optional[str]]:
        with self._dot_code_lock(code):
            row = self.ledger.get_code(code)
            if not row:
                return {}, "CODE_NOT_FOUND"
            if not is_exclusive_admin_sku(row["sku_key"]):
                return self.admin_detail(row), "DOT_NOT_APPLICABLE"
            if row["status"] not in {"waiting_fulfillment", "needs_manual_review"}:
                return self.admin_detail(row), "DOT_NOT_APPLICABLE"
            if self.ledger.purchase_blocked_by_refund(row):
                return self.admin_detail(row), "ORDER_NOT_ELIGIBLE"
            buyer_email = str(row.get("buyer_email") or "").strip().lower()
            if not is_valid_email(buyer_email):
                return self.admin_detail(row), "INVALID_EMAIL"
            dot_state = parse_dot_state(row.get("dot_fulfillment_json"))
            if dot_state.get("provider") != "dot_email" and self._purchase_unconfirmed(row):
                return self.admin_detail(row), "DOT_CONFLICT_EXISTING_UPSTREAM"
            if (
                row.get("upstream_order_code")
                and dot_state.get("provider") != "dot_email"
                and str(row.get("upstream_status") or "").strip().lower() not in CANBOSO_CANCELLED_STATUSES
            ):
                return self.admin_detail(row), "DOT_CONFLICT_EXISTING_UPSTREAM"
            prev_count = int(dot_state.get("dispatch_count") or 0)
            pending_seq = int(dot_state.get("pending_dispatch_seq") or 0)
            cur_stage = str(dot_state.get("stage") or "").strip().lower()
            was_dispatching = cur_stage == "dispatching" or pending_seq > 0
            has_prior_mid = bool(str(dot_state.get("dispatch_message_id") or "").strip())
            already_dispatched = prev_count > 0 or has_prior_mid or was_dispatching
            if already_dispatched and not force:
                return self.admin_detail(row), "DOT_ALREADY_DISPATCHED"
            if not self._exclusive_invite_email():
                return self.admin_detail(row), "EXCLUSIVE_INVITE_EMAIL_NOT_CONFIGURED"
            if not self._dot_trigger_email():
                return self.admin_detail(row), "DOT_NOT_CONFIGURED"
            if self.settings.execution_mode != "dry_run" and not self.mailer.is_configured():
                return self.admin_detail(row), "SMTP_NOT_CONFIGURED"
            sku = self.ledger.get_sku(row["sku_key"]) or SKUS.get(row["sku_key"])
            if not sku:
                return self.admin_detail(row), "DOT_NOT_APPLICABLE"
            is_dot_recheck = (
                prev_count > 0
                or was_dispatching
                or has_prior_mid
                or (dot_state.get("provider") == "dot_email" and bool(row.get("upstream_order_code")))
            )
            existing_upstream = row.get("upstream_order_code") if dot_state.get("provider") == "dot_email" else None
            next_dispatch_seq = max(prev_count, pending_seq) + 1
            updated, sent_ok = self._dispatch_dot_order(
                code,
                row,
                sku,
                actor="admin",
                dispatch_seq=next_dispatch_seq,
                prev_state=dot_state,
                action="RECHECK_ONLY" if is_dot_recheck else "ORDER_AND_PM",
                previous_error_code=row.get("last_error_code") if is_dot_recheck else None,
                existing_upstream_order_code=existing_upstream,
                stage="rechecking" if is_dot_recheck else "dispatched",
            )
            if not sent_ok:
                return self.admin_detail(updated), "SMTP_ERROR"
            return self.admin_detail(updated), None

    def _buyer_recheck_meta(
        self,
        row: dict[str, Any],
        dot_state: dict[str, Any],
        *,
        delivery_on_hold: bool,
    ) -> tuple[bool, int, int]:
        status = str(row.get("status") or "").strip().lower()
        if (
            delivery_on_hold
            or status in {"", "unused", "completed", "revoked"}
            or not is_exclusive_admin_sku(row.get("sku_key") or "")
            or dot_state.get("provider") != "dot_email"
        ):
            return False, 0, 0
        used = max(0, int(dot_state.get("buyer_recheck_count") or 0))
        remaining = max(0, BUYER_RECHECK_MAX_COUNT - used)
        cooldown_seconds = 0
        last_recheck_ts = dot_state.get("last_buyer_recheck_at")
        if last_recheck_ts:
            try:
                elapsed = (
                    datetime.now(timezone.utc).astimezone() - datetime.fromisoformat(str(last_recheck_ts))
                ).total_seconds()
                if elapsed < BUYER_RECHECK_COOLDOWN_SECONDS:
                    cooldown_seconds = max(1, int(math.ceil(BUYER_RECHECK_COOLDOWN_SECONDS - elapsed)))
            except ValueError:
                cooldown_seconds = 0
        if status != "needs_manual_review":
            return False, remaining, cooldown_seconds
        err_code = str(
            row.get("last_error_code")
            or dot_state.get("error_code")
            or dot_state.get("buyer_action_code")
            or ""
        ).strip().upper()
        if err_code not in BUYER_RECHECK_ALLOWED_ERRORS:
            return False, 0, 0
        if remaining <= 0:
            return False, remaining, cooldown_seconds
        return cooldown_seconds == 0, remaining, cooldown_seconds

    def buyer_recheck_dot_order(
        self,
        code: str,
        *,
        confirmed: bool,
        note: str = "",
    ) -> tuple[dict[str, Any], Optional[str]]:
        if not confirmed:
            return {}, "RECHECK_CONFIRM_REQUIRED"
        clean_code = normalize_public_code(code)
        clean_note = clean_summary_text(note, max_len=200) or ""
        with self._dot_code_lock(clean_code):
            row = self.ledger.get_code(clean_code)
            if not row:
                return {}, "CODE_NOT_FOUND"
            if not is_exclusive_admin_sku(row["sku_key"]) or self._channel16688_delivery_on_hold(row):
                return {}, "RECHECK_NOT_AVAILABLE"
            sku = self.ledger.get_sku(row["sku_key"]) or SKUS.get(row["sku_key"])
            if not sku:
                return {}, "RECHECK_NOT_AVAILABLE"
            buyer_email = normalize_email_input(row.get("buyer_email"))
            if not is_valid_email(buyer_email):
                return {}, "RECHECK_NOT_AVAILABLE"
            store_invite_email = self._exclusive_invite_email().lower()
            trigger_email = self._dot_trigger_email().strip()
            if (
                not store_invite_email
                or not trigger_email
                or (self.settings.execution_mode != "dry_run" and not self.mailer.is_configured())
            ):
                return {}, "SERVICE_TEMPORARILY_UNAVAILABLE"

            claim_meta: dict[str, Any] = {}

            def _claim_recheck(
                fresh_row: dict[str, Any],
            ) -> tuple[str, Optional[dict[str, Any]], Optional[dict[str, Any]], Optional[str]]:
                if fresh_row.get("status") != "needs_manual_review":
                    return "not_available", None, None, None
                if self._channel16688_delivery_on_hold(fresh_row):
                    return "not_available", None, None, None
                fresh_state = parse_dot_state(fresh_row.get("dot_fulfillment_json"))
                if fresh_state.get("provider") != "dot_email":
                    return "not_available", None, None, None
                err_code = str(
                    fresh_row.get("last_error_code")
                    or fresh_state.get("error_code")
                    or fresh_state.get("buyer_action_code")
                    or ""
                ).strip().upper()
                if err_code not in BUYER_RECHECK_ALLOWED_ERRORS:
                    return "not_available", None, None, None
                used = max(0, int(fresh_state.get("buyer_recheck_count") or 0))
                if used >= BUYER_RECHECK_MAX_COUNT:
                    return "limit_reached", None, None, None
                last_ts = fresh_state.get("last_buyer_recheck_at")
                if last_ts:
                    try:
                        elapsed = (
                            datetime.now(timezone.utc).astimezone() - datetime.fromisoformat(str(last_ts))
                        ).total_seconds()
                        if elapsed < BUYER_RECHECK_COOLDOWN_SECONDS:
                            claim_meta["retry_after_seconds"] = max(
                                1,
                                int(math.ceil(BUYER_RECHECK_COOLDOWN_SECONDS - elapsed)),
                            )
                            return "cooldown", None, None, None
                    except ValueError:
                        pass

                now = now_iso()
                next_seq = max(1, int(fresh_state.get("dispatch_count") or 0) + 1)
                claim_meta.update(
                    {
                        "prev_state": dict(fresh_state),
                        "prev_error_code": fresh_row.get("last_error_code"),
                        "prev_error_message": fresh_row.get("last_error_message"),
                        "resolved_prev_err": err_code,
                        "next_seq": next_seq,
                        "existing_upstream": fresh_row.get("upstream_order_code"),
                        "idempotency_key": str(
                            fresh_row.get("idempotency_key") or f"plan2-dot-{clean_code.lower()}"
                        ).strip(),
                        "created_at": fresh_row.get("submitted_at") or now,
                    }
                )
                claimed_state = {
                    **fresh_state,
                    "provider": "dot_email",
                    "stage": "rechecking",
                    "dispatch_count": next_seq,
                    "buyer_recheck_count": used + 1,
                    "last_buyer_recheck_at": now,
                    "dispatched_at": fresh_state.get("dispatched_at") or now,
                    "last_dispatched_at": now,
                    "reply_count": int(fresh_state.get("reply_count") or 0),
                    "reply_count_at_last_dispatch": int(fresh_state.get("reply_count") or 0),
                    "buyer_action_code": None,
                    "buyer_action_hint": None,
                    "error_code": None,
                    "timeout_alerted_at": None,
                    "processed_event_ids": list(fresh_state.get("processed_event_ids") or [])[-50:],
                    "last_updated_at": now,
                }
                return (
                    "apply",
                    claimed_state,
                    {
                        "status": "waiting_fulfillment",
                        "last_error_code": None,
                        "last_error_message": None,
                    },
                    "buyer_recheck_requested",
                )

            outcome, claimed_row = self.ledger.apply_dot_update_atomic(clean_code, _claim_recheck, actor="buyer")
            if outcome == "not_found" or not claimed_row:
                return {}, "CODE_NOT_FOUND"
            if outcome == "not_available":
                return {}, "RECHECK_NOT_AVAILABLE"
            if outcome == "limit_reached":
                return {}, "RECHECK_LIMIT_REACHED"
            if outcome == "cooldown":
                return {"retry_after_seconds": int(claim_meta.get("retry_after_seconds") or 1)}, "RECHECK_COOLDOWN"

            seq = int(claim_meta["next_seq"])
            subject, body, message_id, headers = build_dot_dispatch_email(
                code=clean_code,
                idempotency_key=str(claim_meta["idempotency_key"]),
                sku_key=sku["sku_key"],
                buyer_email=buyer_email,
                store_invite_email=store_invite_email,
                max_cost_usd=float(sku.get("max_cost_usd") or 0.0),
                dispatch_seq=seq,
                created_at=str(claim_meta["created_at"]),
                from_domain=self._dot_from_domain(),
                action="RECHECK_ONLY",
                previous_error_code=str(claim_meta["resolved_prev_err"]),
                existing_upstream_order_code=claim_meta.get("existing_upstream"),
                recheck_note=clean_note or None,
            )
            try:
                raw_sent_id = self.mailer.send(
                    subject,
                    body,
                    to_email=trigger_email,
                    reply_to=self._dot_reply_to(),
                    message_id=message_id,
                    headers=headers,
                )
                sent_message_id = str(raw_sent_id or "").strip()
                if not sent_message_id:
                    if self.settings.execution_mode != "dry_run":
                        raise RuntimeError("SMTP send returned empty message id")
                    sent_message_id = message_id
            except Exception as exc:
                logger.warning("buyer recheck dot email failed code=%s error=%s", clean_code, type(exc).__name__)
                prev_state = dict(claim_meta["prev_state"])

                def _rollback_recheck(
                    fresh_row: dict[str, Any],
                ) -> tuple[str, Optional[dict[str, Any]], Optional[dict[str, Any]], Optional[str]]:
                    fresh_state = parse_dot_state(fresh_row.get("dot_fulfillment_json"))
                    if (
                        fresh_row.get("status") != "waiting_fulfillment"
                        or int(fresh_state.get("dispatch_count") or 0) != seq
                    ):
                        return "skip", None, None, None
                    restored_state = {**prev_state, "last_updated_at": now_iso()}
                    return (
                        "apply",
                        restored_state,
                        {
                            "status": "needs_manual_review",
                            "last_error_code": claim_meta.get("prev_error_code"),
                            "last_error_message": claim_meta.get("prev_error_message"),
                        },
                        "buyer_recheck_send_failed",
                    )

                self.ledger.apply_dot_update_atomic(clean_code, _rollback_recheck, actor="system")
                self.alert(clean_code, f"DOT_RECHECK_SEND_FAILED_S{seq}")
                return {}, "SERVICE_TEMPORARILY_UNAVAILABLE"

            def _record_sent_mid(
                fresh_row: dict[str, Any],
            ) -> tuple[str, Optional[dict[str, Any]], Optional[dict[str, Any]], Optional[str]]:
                fresh_state = parse_dot_state(fresh_row.get("dot_fulfillment_json"))
                prev_ids = [str(item) for item in (fresh_state.get("dispatch_message_ids") or []) if item]
                if sent_message_id and sent_message_id not in prev_ids:
                    prev_ids.append(sent_message_id)
                next_state = {
                    **fresh_state,
                    "dispatch_message_id": sent_message_id,
                    "dispatch_message_ids": prev_ids[-20:],
                    "last_updated_at": now_iso(),
                }
                return "apply", next_state, {}, None

            _, final_row = self.ledger.apply_dot_update_atomic(clean_code, _record_sent_mid, actor="buyer")
            return self.public_row(final_row or self.ledger.get_code(clean_code) or claimed_row), None

    def admin_dot_update(
        self,
        code: str,
        *,
        status: str,
        upstream_order_code: Optional[str] = None,
        cost_usd: Optional[float] = None,
        pm_sent: Optional[bool] = None,
        note: Optional[str] = None,
        buyer_hint: Optional[str] = None,
        error_code: Optional[str] = None,
        poll_now: bool = True,
    ) -> tuple[dict[str, Any], Optional[str]]:
        res, err = self.apply_dot_update(
            code,
            status,
            source="admin",
            upstream_order_code=upstream_order_code,
            cost_usd=cost_usd,
            pm_sent=pm_sent,
            note=note,
            buyer_hint=buyer_hint,
            error_code=error_code,
            poll_now=poll_now,
            actor="admin",
        )
        if err:
            current = self.ledger.get_code(code)
            return (self.admin_detail(current) if current else {}), err
        if res.get("ignored"):
            current = self.ledger.get_code(code)
            return (self.admin_detail(current) if current else {}), "DOT_NOT_APPLICABLE"
        refreshed = self.ledger.get_code(code)
        return (self.admin_detail(refreshed) if refreshed else {}), None

    @staticmethod
    def _exclusive_live_input_mode(sku: dict[str, Any], live_item: Optional[dict[str, Any]]) -> str:
        live_type = str((live_item or {}).get("productType") or sku["product_type"]).strip().lower()
        reqs = (live_item or {}).get("purchaseRequirements")
        reqs = reqs if isinstance(reqs, dict) else {}
        if live_type == "slot" or bool(reqs.get("customerEmail")):
            return "slot"
        if live_type == "upgrade_account" or bool(reqs.get("customerAccounts")):
            return "upgrade_account"
        return "slot"

    @staticmethod
    def _is_direct_exclusive_payload(raw_payload_json: Optional[str]) -> bool:
        if not raw_payload_json:
            return False
        try:
            payload = json.loads(raw_payload_json)
        except Exception:
            return False
        if not isinstance(payload, dict):
            return False
        if str(payload.get("customer_email") or "").strip():
            return True
        accounts = payload.get("customer_accounts")
        return isinstance(accounts, list) and any(str(item or "").strip() for item in accounts)

    def _build_purchase_payload(
        self,
        sku: dict[str, Any],
        live_item: Optional[dict[str, Any]],
        buyer_email: Optional[str],
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"product_id": sku["product_id"], "quantity": 1}
        email = (buyer_email or "").strip().lower()
        if sku["product_type"] == "slot":
            if email:
                payload["customer_email"] = email
            return payload
        if is_exclusive_admin_sku(sku["sku_key"]):
            mode = self._exclusive_live_input_mode(sku, live_item)
            if mode == "slot" and email:
                payload["customer_email"] = email
            elif mode == "upgrade_account" and email:
                payload["customer_accounts"] = [email]
        return payload

    def _build_auto_warranty_record(self, upstream_order_code: str, admin_email: str) -> tuple[dict[str, Any], bool]:
        tg_ready = bool(self.tg_forwarder and getattr(self.tg_forwarder, "is_ready", False))
        submitted = {
            "status": "submitted",
            "admin_email": admin_email,
            "submitted_at": now_iso(),
            "registered_at": None,
            "note": "",
            "has_screenshot": False,
            "screenshot_path": None,
            "forward_template": format_warranty_forward_template(upstream_order_code, admin_email),
            "auto_forwarded": False,
            "tg_forward_status": "pending" if tg_ready else "disabled",
            "tg_message_id": None,
            "tg_sent_at": None,
            "tg_error": None,
        }
        return submitted, tg_ready

    def _upstream_preflight_with_item(
        self, sku: dict[str, Any], override: bool = False
    ) -> tuple[bool, str, float, Optional[dict[str, Any]]]:
        # The mother account is sold as its own SKU; other SKUs must never bind to it.
        if (
            sku["product_id"] == ULTRA_ADMIN_CATALOG_ID
            and str(sku.get("sku_key") or "") != ULTRA_ADMIN_MOTHER_SKU_KEY
        ):
            return False, "UPSTREAM_ERROR", 0, None
        catalog = self.canboso.list_products()
        item = next((p for p in catalog.get("products", []) if p.get("productId") == sku["product_id"]), None)
        if not item:
            return False, "UPSTREAM_ERROR", 0, None
        available = (item.get("availability") or {}).get("available")
        if available == 0:
            return False, "UPSTREAM_OUT_OF_STOCK", 0, item
        price = float((item.get("price") or {}).get("amount", 0))
        if price <= 0 or (not override and self._is_price_limit_exceeded(price, sku["max_cost_usd"])):
            return False, "PRICE_LIMIT_EXCEEDED", price, item
        balance_data = self.canboso.get_balance()
        balance = float(balance_data.get("balanceUsd", balance_data.get("balance", 0)))
        if balance < price:
            return False, "LOW_BALANCE", price, item
        return True, "OK", price, item

    def upstream_preflight(self, sku: dict[str, Any], override: bool = False) -> tuple[bool, str, float]:
        ok, reason, price, _ = self._upstream_preflight_with_item(sku, override)
        return ok, reason, price

    def _purchase(self, code: str, row: dict[str, Any], sku: dict[str, Any], cost: float) -> dict[str, Any]:
        try:
            raw_payload = json.loads(row["request_payload_json"])
            upstream_payload = (
                {k: v for k, v in raw_payload.items() if k not in _INTERNAL_PAYLOAD_KEYS}
                if isinstance(raw_payload, dict)
                else raw_payload
            )
            result = self.canboso.purchase(row["idempotency_key"], upstream_payload)
        except UpstreamTimeout as exc:
            logger.warning("upstream purchase timeout code=%s sku=%s detail=%s", code, sku["sku_key"], exc)
            self.ledger.transition(code, "needs_manual_review", "upstream_timeout", {"last_error_code": "UPSTREAM_TIMEOUT", "last_error_message": self._format_upstream_exception("上游下单超时", exc)}, ("purchasing",))
            self.alert(code, "UPSTREAM_ERROR")
            return self.public_row(self.ledger.get_code(code))
        except UpstreamError as e:
            logger.warning("upstream purchase error code=%s sku=%s status=%s detail=%s", code, sku["sku_key"], e.status_code, e.message)
            self.ledger.transition(code, "needs_manual_review", "upstream_error", {"last_error_code": f"HTTP_{e.status_code}", "last_error_message": e.message}, ("purchasing",))
            self.alert(code, "UPSTREAM_ERROR")
            return self.public_row(self.ledger.get_code(code))
        order = result.get("order") or {}
        if not order.get("orderCode"):
            self.ledger.transition(code, "needs_manual_review", "upstream_purchase_unconfirmed", {"last_error_code": "UPSTREAM_ERROR", "last_error_message": "Canboso 未返回订单号，需核对原请求"}, ("purchasing",))
            self.alert(code, "UPSTREAM_ERROR")
            return self.public_row(self.ledger.get_code(code))
        payment = result.get("payment") or {}
        confirmed_cost = self._canboso_usd_amount(payment.get("amountUsd"))
        if confirmed_cost is None and str(payment.get("currency")).upper() in {"USD", "USDT"}:
            confirmed_cost = self._canboso_usd_amount(payment.get("amount"))
        status = str(order.get("status") or "").strip().lower()
        updates: dict[str, Any] = {
            "upstream_order_code": order["orderCode"],
            "upstream_status": status,
            "cost_usd": cost if confirmed_cost is None else confirmed_cost,
        }
        auto_warranty: Optional[dict[str, Any]] = None
        auto_warranty_tg_ready = False
        if status in CANBOSO_CANCELLED_STATUSES:
            target, reason = "needs_manual_review", "canboso_purchase_cancelled"
            updates.update(self._canboso_cancellation(status))
        elif sku["product_type"] == "account":
            sku_key = sku["sku_key"]
            delivery = self._safe_delivery(self._extract_order_delivery(result), sku_key=sku_key)
            has_credentials = self._has_delivery_credentials(delivery)
            if is_exclusive_admin_sku(sku_key):
                is_direct_exclusive = self._is_direct_exclusive_payload(row.get("request_payload_json"))
                if is_direct_exclusive and status not in {"completed", "delivered"}:
                    updates.update({
                        "delivery_json": None,
                        "warranty_json": None,
                        "last_error_code": None,
                        "last_error_message": None,
                    })
                    target, reason = "waiting_fulfillment", "exclusive_order_accepted"
                elif has_credentials:
                    buyer_email_value = str(row.get("buyer_email") or "").strip().lower()
                    if is_valid_email(buyer_email_value):
                        auto_warranty, auto_warranty_tg_ready = self._build_auto_warranty_record(
                            str(order["orderCode"]),
                            buyer_email_value,
                        )
                        updates.update({
                            "delivery_json": json.dumps(delivery, ensure_ascii=False),
                            "warranty_json": json.dumps(auto_warranty, ensure_ascii=False),
                            "completed_at": now_iso(),
                            "last_error_code": None,
                            "last_error_message": None,
                        })
                        target, reason = "completed", "exclusive_auto_warranty_submitted"
                    else:
                        updates.update({
                            "delivery_json": json.dumps(delivery, ensure_ascii=False),
                            "completed_at": None,
                            "last_error_code": None,
                            "last_error_message": None,
                        })
                        target, reason = "delivered_pending_warranty", "exclusive_delivered"
                elif status in {"completed", "delivered"}:
                    empty_delivery_message = (
                        "上游直传邮箱下单时 0 秒返回已完成且未返回凭据，未进入排队，请核对 Canboso 订单并人工报备"
                        if is_direct_exclusive
                        else "上游显示已完成但未返回账号凭据，请核对 Canboso 订单"
                    )
                    updates.update({
                        "last_error_code": "UPSTREAM_EMPTY_DELIVERY",
                        "last_error_message": empty_delivery_message,
                    })
                    target, reason = "needs_manual_review", "exclusive_account_empty_delivery"
                else:
                    updates.update({"last_error_code": None, "last_error_message": None})
                    target, reason = "waiting_fulfillment", "exclusive_order_accepted"
            else:
                if has_credentials:
                    updates.update({
                        "delivery_json": json.dumps(delivery, ensure_ascii=False),
                        "completed_at": now_iso(),
                        "last_error_code": None,
                        "last_error_message": None,
                    })
                    target, reason = "completed", "direct_account_delivered"
                elif self._upstream_reports_delivery(order):
                    if self.is_tg_bot_delivery_ready():
                        updates.update({
                            "last_error_code": "TG_BOT_DELIVERY_PENDING",
                            "last_error_message": "上游显示已完成但未返回凭据，等待后台从 TG 机器人自动取号",
                        })
                        target, reason = "waiting_fulfillment", "direct_account_waiting_tg_delivery"
                    else:
                        updates.update({
                            "last_error_code": "UPSTREAM_EMPTY_DELIVERY",
                            "last_error_message": "上游显示已完成但未返回账号凭据，请核对 Canboso 订单",
                        })
                        target, reason = "needs_manual_review", "direct_account_empty_delivery"
                else:
                    updates.update({"last_error_code": None, "last_error_message": None})
                    target, reason = "waiting_fulfillment", "direct_account_order_accepted"
        else:
            fulfillment_status = str(order.get("fulfillmentStatus") or "").strip().lower()
            if (
                status in {"completed", "delivered"}
                or fulfillment_status in {"completed", "delivered"}
                or order.get("deliveredAt")
            ):
                raw_slot_delivery = self._extract_order_delivery(result) or self._extract_order_delivery(order)
                parsed_slot_delivery = (
                    self._safe_delivery(raw_slot_delivery, sku_key=sku["sku_key"])
                    if raw_slot_delivery
                    else None
                )
                updates.update({
                    "completed_at": now_iso(),
                    "delivery_json": (
                        json.dumps(parsed_slot_delivery, ensure_ascii=False)
                        if self._has_delivery_credentials(parsed_slot_delivery)
                        else None
                    ),
                    "last_error_code": None,
                    "last_error_message": None,
                })
                target, reason = "completed", "shared_fulfillment_completed"
            else:
                updates.update({"last_error_code": None, "last_error_message": None})
                target, reason = "waiting_fulfillment", "shared_order_accepted"
        if not self.ledger.transition(code, target, reason, updates, ("purchasing",)):
            logger.error("Canboso accepted purchase but order could not be recorded")
        elif target == "needs_manual_review" and reason in {"direct_account_empty_delivery", "exclusive_account_empty_delivery"}:
            self.alert(code, "UPSTREAM_ERROR")
        elif auto_warranty is not None:
            if auto_warranty_tg_ready:
                with self._warranty_lock(code):
                    self._forward_warranty_locked(code)
            else:
                self._safe_send("独享整组买家提交保修登记", auto_warranty["forward_template"])
        return self.public_row(self.ledger.get_code(code))

    def _purchase_unconfirmed(self, row: dict[str, Any], uncertain_codes: Optional[set[str]] = None) -> bool:
        if row.get("upstream_order_code") or row["status"] != "needs_manual_review":
            return False
        if row.get("last_error_code") in {"UPSTREAM_TIMEOUT", "PURCHASING_STUCK_RECOVERY", "CANBOSO_PURCHASE_UNCONFIRMED"}:
            return True
        if uncertain_codes is None:
            uncertain_codes = self.ledger.unconfirmed_purchases([row["code"]])
        return row["code"] in uncertain_codes

    def _is_pre_purchase_retry(self, row: dict[str, Any]) -> bool:
        return (
            not row.get("upstream_order_code")
            and row.get("last_error_code") in {
                "LOW_BALANCE",
                "UPSTREAM_OUT_OF_STOCK",
                "PRICE_LIMIT_EXCEEDED",
                "UPSTREAM_ERROR",
                PREFLIGHT_AUTO_RECOVERY_RETRYABLE_ERROR,
                "CHANNEL16688_UNAVAILABLE",
                "CHANNEL16688_ORDER_UNVERIFIED",
            }
            and not self.ledger.has_purchase_attempt(row["code"])
        )

    @staticmethod
    def _preflight_exception_reason(exc: Exception) -> str:
        if isinstance(exc, (UpstreamTimeout, TimeoutError)):
            return PREFLIGHT_AUTO_RECOVERY_RETRYABLE_ERROR
        if isinstance(exc, UpstreamError) and exc.status_code in {429, 500, 502, 503, 504}:
            return PREFLIGHT_AUTO_RECOVERY_RETRYABLE_ERROR
        return "UPSTREAM_ERROR"

    def recover_preflight_codes(self, *, limit: int = 100) -> dict[str, Any]:
        backoffs = tuple(max(0, int(value)) for value in PREFLIGHT_AUTO_RECOVERY_BACKOFF_SECONDS)
        max_attempts = len(backoffs)
        candidates = self.ledger.list_preflight_recovery_candidates(
            max_attempts=max_attempts, backoff_seconds=backoffs, limit=limit,
        )
        recovered_codes: list[str] = []
        exhausted_codes: list[str] = []
        skipped_count = 0
        for candidate in candidates:
            code = str(candidate["code"])
            attempt = self.ledger.claim_preflight_auto_retry(
                code, max_attempts=max_attempts, backoff_seconds=backoffs,
            )
            if attempt == "exhausted":
                if self.ledger.mark_preflight_retry_exhausted(code):
                    exhausted_codes.append(code)
                    self.alert(code, "UPSTREAM_PREFLIGHT_RETRY_EXHAUSTED")
                continue
            if not isinstance(attempt, int):
                skipped_count += 1
                continue
            _, err_code = self.replay(code, note=f"preflight_auto_retry_{attempt}")
            latest = self.ledger.get_code(code)
            if latest and latest.get("status") in {"waiting_fulfillment", "delivered_pending_warranty", "completed"}:
                recovered_codes.append(code)
            elif latest and latest.get("last_error_code") != PREFLIGHT_AUTO_RECOVERY_RETRYABLE_ERROR:
                skipped_count += 1
            elif attempt >= max_attempts and self.ledger.mark_preflight_retry_exhausted(code):
                exhausted_codes.append(code)
                self.alert(code, "UPSTREAM_PREFLIGHT_RETRY_EXHAUSTED")
            elif err_code:
                skipped_count += 1
        return {
            "checked": bool(candidates),
            "recovered_codes": recovered_codes,
            "exhausted_codes": exhausted_codes,
            "skipped_count": skipped_count,
        }

    def replay(
        self, code: str, override: bool = False, note: str = "", merchant_verified_order_no: str = "",
        merchant_verified_recipient_email: str = "",
        force_new_order: bool = False,
        new_buyer_email: str = "",
        force_provider: Optional[str] = None,
        tier_override: Optional[str] = None,
    ) -> tuple[dict[str, Any], Optional[str]]:
        row = self.ledger.get_code(code)
        if not row:
            return {}, "RETRY_NOT_AVAILABLE"
        force_provider_norm = (force_provider or "").strip().lower() or None
        tier_override_norm = (tier_override or "").strip().lower() or None
        if force_provider_norm is not None and force_provider_norm not in DOT_PROVIDERS:
            return self.admin_detail(row), "DOT_INVALID_PAYLOAD"
        if tier_override_norm is not None and tier_override_norm not in EXCLUSIVE_ADMIN_TIERS:
            return self.admin_detail(row), "DOT_INVALID_PAYLOAD"
        dot_state = parse_dot_state(row.get("dot_fulfillment_json"))
        is_dot_provider = dot_state.get("provider") == "dot_email"
        is_exclusive_row = is_exclusive_admin_sku(row["sku_key"])
        if force_provider_norm == "dot_email":
            if not is_exclusive_row:
                return self.admin_detail(row), "RETRY_NOT_AVAILABLE"
            return self.admin_dot_dispatch(code, force=True)
        switching_dot_to_canboso = bool(
            is_dot_provider and force_provider_norm == "canboso" and is_exclusive_row
        )
        if switching_dot_to_canboso:
            if row["status"] not in {"needs_manual_review", "waiting_fulfillment"}:
                return self.admin_detail(row), "RETRY_NOT_AVAILABLE"
            dot_stage = str(dot_state.get("stage") or "").strip().lower()
            if (
                str(row.get("upstream_order_code") or "").strip()
                or bool(dot_state.get("ordered_seen"))
                or dot_stage in {"ordered", "pm_sent", "completed"}
            ):
                return self.admin_detail(row), "UPSTREAM_ORDER_ACTIVE"
            force_new_order = True
        else:
            if row["status"] != "needs_manual_review":
                return self.admin_detail(row), "RETRY_NOT_AVAILABLE"
            if is_dot_provider:
                return self.admin_detail(row), "RETRY_NOT_AVAILABLE"
        if tier_override_norm is not None and not is_exclusive_row:
            return self.admin_detail(row), "RETRY_NOT_AVAILABLE"
        if force_new_order:
            if not switching_dot_to_canboso and self._purchase_unconfirmed(row):
                return self.admin_detail(row), "RETRY_NOT_AVAILABLE"
            if self.ledger.is_disputed_16688_code(code, row.get("last_error_code")):
                return self.admin_detail(row), "RETRY_NOT_AVAILABLE"
            if row.get("upstream_order_code"):
                upstream_state = str(row.get("upstream_status") or "").strip().lower()
                if upstream_state not in CANBOSO_CANCELLED_STATUSES:
                    return self.admin_detail(row), "UPSTREAM_ORDER_ACTIVE"
        else:
            if row.get("upstream_order_code") or not row.get("idempotency_key") or not row.get("request_payload_json"):
                return self.admin_detail(row), "RETRY_NOT_AVAILABLE"
        pre_purchase_only = self._is_pre_purchase_retry(row)
        if tier_override_norm is not None and not force_new_order and not pre_purchase_only:
            return self.admin_detail(row), "RETRY_NOT_AVAILABLE"
        manual_trade_no = merchant_verified_order_no.strip()
        if manual_trade_no and (row["channel"] != "16688" or not CHANNEL16688_TRADE_NO_RE.fullmatch(manual_trade_no)):
            return self.admin_detail(row), "ORDER_NOT_ELIGIBLE"
        sku = self.ledger.get_sku(row["sku_key"])
        orig_payload: dict[str, Any] = {}
        if row.get("request_payload_json"):
            try:
                loaded = json.loads(row["request_payload_json"])
                if isinstance(loaded, dict):
                    orig_payload = loaded
            except ValueError:
                orig_payload = {}
        target_email: Optional[str] = None
        is_exclusive = is_exclusive_admin_sku(sku["sku_key"])
        if sku["product_type"] == "slot" or is_exclusive:
            if force_new_order and new_buyer_email.strip():
                target_email = new_buyer_email.strip().lower()
                if not is_valid_email(target_email):
                    return self.admin_detail(row), "INVALID_EMAIL"
            else:
                orig_accounts = orig_payload.get("customer_accounts")
                first_account = (
                    str(orig_accounts[0]).strip().lower()
                    if isinstance(orig_accounts, list) and orig_accounts
                    else ""
                )
                target_email = (
                    str(orig_payload.get("customer_email") or first_account or row.get("buyer_email") or "").strip().lower()
                    or None
                )
                if force_new_order and sku["product_type"] == "slot" and not is_valid_email(target_email or ""):
                    return self.admin_detail(row), "INVALID_EMAIL"
            if is_exclusive and target_email:
                store_invite_email = self._exclusive_invite_email().lower()
                if store_invite_email and target_email == store_invite_email:
                    return self.admin_detail(row), "WARRANTY_SAME_AS_STORE_EMAIL"
        live_item: Optional[dict[str, Any]] = None
        effective_sku = sku
        routing_meta: Optional[dict[str, Any]] = None
        try:
            if is_exclusive:
                bound_tier = self._row_exclusive_tier(row)
                tier_settings = self._runtime_settings()
                if not force_new_order and not pre_purchase_only:
                    effective_tier_override = self._row_selected_tier(row) or bound_tier
                    if not effective_tier_override:
                        effective_tier_override = next((
                            tier for tier, config in self._exclusive_tier_config(sku, tier_settings).items()
                            if config["product_id"] == orig_payload.get("product_id")
                        ), None)
                        if not effective_tier_override:
                            return self.admin_detail(row), "RETRY_NOT_AVAILABLE"
                else:
                    effective_tier_override = tier_override_norm or bound_tier
                ok, reason, cost, live_item, routing_meta = self._exclusive_admin_preflight(
                    sku,
                    override=override,
                    tier_override=effective_tier_override,
                    explicit_tier_override=bool(tier_override_norm),
                    overrides=tier_settings,
                )
                if (
                    not force_new_order
                    and not pre_purchase_only
                    and orig_payload.get("product_id") != routing_meta["selected_product_id"]
                ):
                    return self.admin_detail(row), "RETRY_NOT_AVAILABLE"
                effective_sku = {
                    **sku,
                    "product_id": routing_meta["selected_product_id"],
                    "max_cost_usd": routing_meta["selected_max_cost_usd"],
                }
                error_message = self._preflight_error_message(reason, effective_sku, cost)
                if not ok and routing_meta.get("routing_reason"):
                    error_message = f"{error_message}（路由：{routing_meta['routing_reason']}）"
            else:
                ok, reason, cost, live_item = self._upstream_preflight_with_item(sku, override)
                error_message = self._preflight_error_message(reason, sku, cost)
        except (UpstreamTimeout, UpstreamError, TimeoutError, ValueError, TypeError) as exc:
            logger.warning("admin retry preflight failed code=%s sku=%s error_type=%s detail=%s", code, sku["sku_key"], type(exc).__name__, exc)
            reason = self._preflight_exception_reason(exc)
            ok, cost = False, 0
            error_message = self._format_upstream_exception("重试预检失败", exc)
        if not ok:
            if not switching_dot_to_canboso:
                self.ledger.transition(code, "needs_manual_review", f"admin_retry_failed:{reason}", {"last_error_code": reason, "last_error_message": error_message}, ("needs_manual_review",))
                self.alert(code, reason)
            return self.admin_detail(self.ledger.get_code(code)), reason
        if (
            (force_new_order or pre_purchase_only)
            and is_exclusive
            and self._exclusive_live_input_mode(sku, live_item) in {"slot", "upgrade_account"}
            and not is_valid_email(target_email or "")
        ):
            return self.admin_detail(row), "INVALID_EMAIL"
        verified_trade_no = ""
        manually_verified = False
        live_verified = False
        verification_revision = 0
        if row["channel"] == "16688" and not self._is_confirmed_16688_replacement(row):
            order_goods = row.get("goods_no") or sku.get("goods_no")
            if not order_goods:
                self.ledger.transition(
                    code,
                    "needs_manual_review",
                    "admin_retry_failed:ORDER_NOT_ELIGIBLE",
                    {"last_error_code": "ORDER_NOT_ELIGIBLE", "last_error_message": "16688 商品编号未配置"},
                    ("needs_manual_review",),
                )
                self.alert(code, "ORDER_NOT_ELIGIBLE")
                return self.admin_detail(self.ledger.get_code(code)), "ORDER_NOT_ELIGIBLE"
            verification_revision = self.ledger.channel16688_verification_revision(code)
            verified_trade_no, unavailable, verify_err = self._verify_16688_redemption(code, order_goods)
            live_verified = bool(verified_trade_no)
            if unavailable:
                self._alert_16688_paused()
                verified_trade_no = manual_trade_no
                manually_verified = bool(manual_trade_no)
                has_prior_evidence = (
                    self.ledger.has_16688_purchase_evidence(code, "16688_openapi_unavailable_code_purchase")
                    or self.ledger.has_16688_purchase_evidence(code, "channel16688_order_verified")
                )
                if not manually_verified and not has_prior_evidence:
                    verify_err = "CHANNEL16688_OPENAPI_PAUSED"
            if verify_err:
                verify_err = "UPSTREAM_ERROR" if verify_err == "CHANNEL16688_VERIFICATION_FAILED" else verify_err
                verify_msg = {
                    "ORDER_NOT_ELIGIBLE": "16688 订单不符合领货条件",
                    "CHANNEL16688_OPENAPI_PAUSED": "16688 接口暂不可用，请先到商家后台核验旧订单",
                }.get(verify_err, "16688 核验失败")
                self.ledger.transition(
                    code,
                    "needs_manual_review",
                    f"admin_retry_failed:{verify_err}",
                    {"last_error_code": verify_err, "last_error_message": verify_msg},
                    ("needs_manual_review",),
                )
                if verify_err != "CHANNEL16688_OPENAPI_PAUSED":
                    self.alert(code, verify_err)
                return self.admin_detail(self.ledger.get_code(code)), verify_err
            if live_verified and manual_trade_no and manual_trade_no != verified_trade_no:
                return self.admin_detail(row), "ORDER_NOT_ELIGIBLE"
        elif row["channel"] == "16688" and manual_trade_no and manual_trade_no != row["external_order_id"]:
            return self.admin_detail(row), "ORDER_NOT_ELIGIBLE"
        if force_new_order:
            if switching_dot_to_canboso:
                audit_reason = "admin_switch_dot_to_canboso"
            else:
                audit_reason = "admin_reorder_16688_merchant_verified" if manually_verified else "admin_reorder"
            prev_order = str(row.get("upstream_order_code") or "").strip()
            if prev_order:
                audit_reason += f"[prev={prev_order}]"
            old_email = str(row.get("buyer_email") or "").strip().lower()
            if target_email and old_email and target_email != old_email:
                audit_reason += f"[email:{old_email}->{target_email}]"
        else:
            audit_reason = "admin_retry_16688_merchant_verified" if manually_verified else "admin_retry"
        if note.strip():
            audit_reason += f":{note.strip()[:200]}"
        if force_new_order:
            new_payload = self._build_purchase_payload(effective_sku, live_item, target_email)
            if is_exclusive and routing_meta:
                new_payload["selected_tier"] = routing_meta["selected_tier"]
                new_payload["selected_product_id"] = routing_meta["selected_product_id"]
                new_payload["routing_reason"] = routing_meta["routing_reason"]
            idem_tag = "canboso" if switching_dot_to_canboso else "reorder"
            new_idem_key = f"redeem:{code}:{idem_tag}:{uuid.uuid4().hex[:12]}"
            resolved_buyer_email = target_email if (sku["product_type"] == "slot" or is_exclusive) else row.get("buyer_email")
            resolved_buyer_masked = mask_email(resolved_buyer_email) if resolved_buyer_email else row.get("buyer_email_masked")
            claim_error = self.ledger.claim_purchase_retry(
                code,
                row.get("idempotency_key") or "",
                audit_reason,
                verified_trade_no,
                live_verified=live_verified,
                verification_revision=verification_revision,
                force_new_order=True,
                new_idempotency_key=new_idem_key,
                new_payload_json=json.dumps(new_payload, ensure_ascii=False),
                new_buyer_email=resolved_buyer_email,
                new_buyer_email_masked=resolved_buyer_masked,
                cancelled_statuses=tuple(CANBOSO_CANCELLED_STATUSES),
                allow_switch_from_dot=switching_dot_to_canboso,
            )
        else:
            claim_error = self.ledger.claim_purchase_retry(
                code, row["idempotency_key"], audit_reason, verified_trade_no, live_verified=live_verified,
                verification_revision=verification_revision,
            )
        if claim_error:
            return self.admin_detail(self.ledger.get_code(code)), claim_error
        if (
            not force_new_order
            and is_exclusive
            and pre_purchase_only
            and is_valid_email(target_email or "")
        ):
            resolved_payload = self._build_purchase_payload(effective_sku, live_item, target_email)
            if routing_meta:
                resolved_payload["selected_tier"] = routing_meta["selected_tier"]
                resolved_payload["selected_product_id"] = routing_meta["selected_product_id"]
                resolved_payload["routing_reason"] = routing_meta["routing_reason"]
            if resolved_payload != orig_payload:
                self.ledger.update_request_payload(code, resolved_payload)
        if is_exclusive and routing_meta:
            self.ledger.record_audit_event(
                code,
                "purchasing",
                f"exclusive_tier_routed:tier={routing_meta['selected_tier']}:product_id={routing_meta['selected_product_id']}:reason={routing_meta['routing_reason']}"[:240],
            )
        self._purchase(code, self.ledger.get_code(code), effective_sku, cost)
        updated = self.ledger.get_code(code)
        if updated["status"] == "needs_manual_review" or not updated["upstream_order_code"]:
            error = {
                "UPSTREAM_TIMEOUT": "UPSTREAM_TIMEOUT",
                "CANBOSO_ORDER_CANCELLED": "CANBOSO_ORDER_CANCELLED",
                "UPSTREAM_EMPTY_DELIVERY": "UPSTREAM_EMPTY_DELIVERY",
            }.get(updated["last_error_code"], "CANBOSO_PURCHASE_UNCONFIRMED")
            return self.admin_detail(updated), error
        return self.admin_detail(updated), None

    def poll(
        self,
        code: str,
        *,
        allow_manual_review: bool = False,
        allow_tg_fallback: bool = True,
        on_poll_error: Optional[Callable[[Exception], None]] = None,
    ) -> dict[str, Any]:
        row = self.ledger.get_code(code)
        if not row:
            return {}
        is_manual_poll = (
            allow_manual_review
            and row["status"] == "needs_manual_review"
            and bool(row.get("upstream_order_code"))
        )
        if row["status"] != "waiting_fulfillment" and not is_manual_poll:
            return self.public_row(row)
        # A cancelled order may be replaced while the upstream request is in flight.
        order_code = row.get("upstream_order_code") or ""
        transition = partial(self.ledger.transition, code, expected_upstream_order_code=order_code)
        touch_poll = partial(self.ledger.touch_poll, code, expected_upstream_order_code=order_code)
        if row["status"] == "waiting_fulfillment" and row.get("upstream_status") in CANBOSO_CANCELLED_STATUSES:
            return self._record_canboso_cancellation(code, order_code, row["upstream_status"])
        is_over_24h = False
        if row["status"] == "waiting_fulfillment" and row.get("submitted_at"):
            try:
                is_over_24h = datetime.fromisoformat(row["submitted_at"]) < datetime.now(timezone.utc).astimezone() - timedelta(hours=24)
            except ValueError:
                is_over_24h = False
        dot_state = parse_dot_state(row.get("dot_fulfillment_json"))
        is_dot_order = dot_state.get("provider") == "dot_email"
        if not row.get("upstream_order_code"):
            if is_over_24h:
                timeout_updates: dict[str, Any] = {
                    "last_error_code": "FULFILLMENT_TIMEOUT",
                    "last_error_message": "上游履约超过 24 小时且缺少上游单号，请人工核对",
                }
                if is_dot_order:
                    timeout_dot_state = {
                        **dot_state,
                        "stage": "failed",
                        "error_code": "FULFILLMENT_TIMEOUT",
                        "last_updated_at": now_iso(),
                    }
                    timeout_updates["dot_fulfillment_json"] = json.dumps(timeout_dot_state, ensure_ascii=False)
                if transition(
                    "needs_manual_review",
                    "fulfillment_over_24h",
                    timeout_updates,
                    ("waiting_fulfillment",),
                ):
                    self.alert(code, "FULFILLMENT_TIMEOUT")
                return self.public_row(self.ledger.get_code(code))
            if is_dot_order and row["status"] == "waiting_fulfillment":
                self._check_dot_reply_timeout_for_row(row, dot_state)
                return self.public_row(self.ledger.get_code(code) or row)
            return self.public_row(row)
        if is_dot_order:
            if self.dot_status_client is not None and getattr(self.dot_status_client, "is_configured", True):
                return self._poll_dot_status_api(
                    row,
                    dot_state,
                    is_manual_poll=is_manual_poll,
                    is_over_24h=is_over_24h,
                    on_poll_error=on_poll_error,
                )
            if is_over_24h and row["status"] == "waiting_fulfillment":
                now_timeout = now_iso()
                timeout_dot_state = {
                    **dot_state,
                    "stage": "failed",
                    "error_code": "FULFILLMENT_TIMEOUT",
                    "last_updated_at": now_timeout,
                }
                if transition(
                    "needs_manual_review",
                    "fulfillment_over_24h",
                    {
                        "last_error_code": "FULFILLMENT_TIMEOUT",
                        "last_error_message": "Dot 履约超过 24 小时仍未完成，请人工核对",
                        "last_polled_at": now_timeout,
                        "dot_fulfillment_json": json.dumps(timeout_dot_state, ensure_ascii=False),
                    },
                    ("waiting_fulfillment",),
                ):
                    self.alert(code, "FULFILLMENT_TIMEOUT")
                return self.public_row(self.ledger.get_code(code) or row)
            return self.public_row(row)
        try:
            response = self.canboso.get_order(order_code)
        except Exception as exc:
            # Report this attempt even if a concurrent reorder rejects the stale write below.
            if on_poll_error is not None:
                on_poll_error(exc)
            err_text = (
                self._format_upstream_exception("查询上游订单失败", exc)
                if isinstance(exc, (UpstreamTimeout, UpstreamError))
                else f"查询上游订单异常：{type(exc).__name__}"
            )
            if is_over_24h:
                timeout_updates = {
                    "last_error_code": "FULFILLMENT_TIMEOUT",
                    "last_error_message": err_text,
                    "last_polled_at": now_iso(),
                }
                if transition("needs_manual_review", "fulfillment_over_24h", timeout_updates, ("waiting_fulfillment",)):
                    self.alert(code, "FULFILLMENT_TIMEOUT")
                return self.public_row(self.ledger.get_code(code))
            if is_manual_poll:
                if touch_poll({"last_polled_at": now_iso()}, allowed=("needs_manual_review",)):
                    logger.warning("manual upstream poll failed code=%s detail=%s", code, err_text)
                return self.public_row(self.ledger.get_code(code))
            return self._handle_poll_failure(code, order_code, err_text)
        item = (response.get("orders") or [{}])[0]
        status = str(item.get("status") or "").lower()
        now_poll = now_iso()
        updates: dict[str, Any] = {"upstream_status": status, "last_polled_at": now_poll}
        confirmed_cost = self._canboso_usd_amount((item.get("payment") or {}).get("amountUsd"))
        if confirmed_cost is not None:
            updates["cost_usd"] = confirmed_cost
        next_dot_state: Optional[dict[str, Any]] = None
        if is_dot_order:
            next_dot_state = {
                **dot_state,
                "api_last_checked_at": now_poll,
                "api_last_status": status,
                "last_updated_at": now_poll,
            }
        if status in CANBOSO_CANCELLED_STATUSES:
            if next_dot_state is not None:
                next_dot_state.update(
                    {
                        "stage": "failed",
                        "error_code": "CANBOSO_ORDER_CANCELLED",
                        "buyer_action_code": None,
                    }
                )
                updates["dot_fulfillment_json"] = json.dumps(next_dot_state, ensure_ascii=False)
            if is_manual_poll:
                updates.update(self._canboso_cancellation(status))
                transition("needs_manual_review", "admin_poll_cancelled", updates, ("needs_manual_review",))
                return self.public_row(self.ledger.get_code(code))
            return self._record_canboso_cancellation(code, order_code, status, updates)
        sku = self.ledger.get_sku(row["sku_key"])
        is_direct_account = bool(sku and sku["product_type"] == "account" and not is_exclusive_admin_sku(row["sku_key"]))
        fresh_direct_delivery = (
            self._safe_delivery(self._extract_order_delivery(item), sku_key=row["sku_key"])
            if is_direct_account
            else None
        )
        has_fresh_direct_credentials = self._has_delivery_credentials(fresh_direct_delivery)
        if self._upstream_reports_delivery(item) or has_fresh_direct_credentials:
            if sku and sku["product_type"] == "account":
                if is_exclusive_admin_sku(row["sku_key"]):
                    is_direct_exclusive = self._is_direct_exclusive_payload(row.get("request_payload_json"))
                    is_direct_empty_review = (
                        is_direct_exclusive
                        and row["status"] == "needs_manual_review"
                        and row.get("last_error_code") == "UPSTREAM_EMPTY_DELIVERY"
                    )
                    if (is_direct_exclusive or is_dot_order) and not is_direct_empty_review:
                        if next_dot_state is not None:
                            next_dot_state.update(
                                {
                                    "stage": "completed",
                                    "error_code": None,
                                    "buyer_action_code": None,
                                    "buyer_action_hint": None,
                                }
                            )
                            updates["dot_fulfillment_json"] = json.dumps(next_dot_state, ensure_ascii=False)
                        updates.update({
                            "completed_at": row.get("completed_at") or now_iso(),
                            "delivery_json": None,
                            "warranty_json": None,
                            "last_error_code": None,
                            "last_error_message": None,
                        })
                        reason = "admin_poll_completed" if is_manual_poll else "exclusive_fulfillment_completed"
                        transition("completed", reason, updates, ("waiting_fulfillment", "needs_manual_review"))
                    else:
                        existing_delivery = json.loads(row["delivery_json"]) if row.get("delivery_json") else None
                        fresh_delivery = self._safe_delivery(
                            self._extract_order_delivery(item),
                            sku_key=row["sku_key"],
                        )
                        has_existing_credentials = self._has_delivery_credentials(existing_delivery)
                        has_fresh_credentials = self._has_delivery_credentials(fresh_delivery)
                        if has_existing_credentials or has_fresh_credentials:
                            if not has_existing_credentials:
                                updates["delivery_json"] = json.dumps(fresh_delivery, ensure_ascii=False)
                            has_warranty = bool(row.get("warranty_json"))
                            buyer_email_value = str(row.get("buyer_email") or "").strip().lower()
                            auto_warranty: Optional[dict[str, Any]] = None
                            tg_ready = False
                            if has_warranty:
                                target = "completed"
                                updates.update({
                                    "completed_at": row.get("completed_at") or now_iso(),
                                    "last_error_code": None,
                                    "last_error_message": None,
                                })
                                reason = "admin_poll_completed" if is_manual_poll else "exclusive_delivered"
                            elif is_valid_email(buyer_email_value):
                                auto_warranty, tg_ready = self._build_auto_warranty_record(
                                    str(row.get("upstream_order_code") or ""),
                                    buyer_email_value,
                                )
                                target = "completed"
                                updates.update({
                                    "warranty_json": json.dumps(auto_warranty, ensure_ascii=False),
                                    "completed_at": row.get("completed_at") or now_iso(),
                                    "last_error_code": None,
                                    "last_error_message": None,
                                })
                                reason = "admin_poll_completed" if is_manual_poll else "exclusive_auto_warranty_submitted"
                            else:
                                target = "delivered_pending_warranty"
                                updates.update({
                                    "completed_at": None,
                                    "last_error_code": None,
                                    "last_error_message": None,
                                })
                                reason = "admin_poll_completed" if is_manual_poll else "exclusive_delivered"
                            changed = transition(target, reason, updates, ("waiting_fulfillment", "needs_manual_review"))
                            if changed and auto_warranty is not None:
                                if tg_ready:
                                    with self._warranty_lock(code):
                                        self._forward_warranty_locked(code)
                                else:
                                    self._safe_send("独享整组买家提交保修登记", auto_warranty["forward_template"])
                        else:
                            empty_delivery_message = (
                                "上游直传邮箱下单时 0 秒返回已完成且未返回凭据，未进入排队，请核对 Canboso 订单并人工报备"
                                if is_direct_empty_review
                                else "上游显示已完成但未返回账号凭据，请核对 Canboso 订单"
                            )
                            updates.update({
                                "last_error_code": "UPSTREAM_EMPTY_DELIVERY",
                                "last_error_message": empty_delivery_message,
                            })
                            reason = "admin_poll_empty_delivery" if is_manual_poll else "exclusive_account_empty_delivery"
                            changed = transition("needs_manual_review", reason, updates, ("waiting_fulfillment", "needs_manual_review"))
                            if changed and not is_manual_poll:
                                self.alert(code, "UPSTREAM_ERROR")
                else:
                    is_admin_triggered = bool(allow_manual_review)
                    # Pending Pro rows may contain unverified legacy text. Never promote it
                    # on the strength of a completion notice alone.
                    existing_delivery = None
                    if row["sku_key"] not in _PRO_ACCOUNT_SKUS and row.get("delivery_json"):
                        existing_delivery = json.loads(row["delivery_json"])
                    delivery = fresh_direct_delivery if has_fresh_direct_credentials else existing_delivery
                    delivered_via_tg = False
                    tg_fetch_note: Optional[str] = None
                    tg_attempt_count = 0
                    if not self._has_delivery_credentials(delivery) and self.is_tg_bot_delivery_ready():
                        if not allow_tg_fallback:
                            if row["status"] == "waiting_fulfillment" and not is_over_24h:
                                if not row.get("last_error_code"):
                                    updates.update(
                                        last_error_code="TG_BOT_DELIVERY_PENDING",
                                        last_error_message="上游已发货，等待后台核对交付信息",
                                    )
                                touch_poll(updates, allowed=("waiting_fulfillment",))
                                return self.public_row(self.ledger.get_code(code))
                        else:
                            tg_delivery, tg_err, tg_attempt_count = self._try_fetch_direct_account_delivery_from_tg(
                                row,
                                force=is_admin_triggered,
                            )
                            if self._has_delivery_credentials(tg_delivery):
                                delivery = tg_delivery
                                delivered_via_tg = True
                            elif tg_err == "COOLDOWN" and row["status"] == "waiting_fulfillment" and not is_over_24h:
                                touch_poll(updates, allowed=("waiting_fulfillment",))
                                return self.public_row(self.ledger.get_code(code))
                            elif tg_err == "NOT_FOUND":
                                tg_fetch_note = "已尝试从 TG 机器人自动取号但未找到匹配交付消息"
                            elif tg_err == "UNPARSEABLE":
                                tg_fetch_note = "交付消息与商品格式不符，需核对原单和商品，请勿重复采购"
                            elif tg_err:
                                tg_fetch_note = f"TG 机器人自动取号失败（{tg_err}）"
                    if self._has_delivery_credentials(delivery):
                        updates["delivery_json"] = json.dumps(delivery, ensure_ascii=False)
                        updates.update({
                            "completed_at": row.get("completed_at") or now_iso(),
                            "last_error_code": None,
                            "last_error_message": None,
                        })
                        if delivered_via_tg:
                            reason = "admin_poll_completed_via_tg" if is_admin_triggered else "direct_account_delivered_via_tg"
                        else:
                            reason = "admin_poll_completed" if is_manual_poll else "direct_account_delivered"
                        if transition("completed", reason, updates, ("waiting_fulfillment", "needs_manual_review")):
                            self._clear_tg_bot_delivery_state(order_code)
                    elif (
                        self.is_tg_bot_delivery_ready()
                        and allow_tg_fallback
                        and self._is_within_tg_delivery_grace_window(
                            row,
                            item,
                            attempt_count=tg_attempt_count,
                            is_admin_triggered=is_admin_triggered,
                            is_over_24h=is_over_24h,
                        )
                    ):
                        pending_msg = "上游显示已完成但未返回凭据，等待后台从 TG 机器人自动取号"
                        if tg_fetch_note:
                            pending_msg = (
                                f"{pending_msg}（第 {tg_attempt_count}/{self._tg_bot_delivery_max_attempts} 次："
                                f"{tg_fetch_note}，稍后将自动重试）"
                            )
                        updates.update({
                            "last_error_code": "TG_BOT_DELIVERY_PENDING",
                            "last_error_message": pending_msg,
                        })
                        touch_poll(updates, allowed=("waiting_fulfillment",))
                    else:
                        empty_msg = "上游显示已完成但未返回账号凭据，请核对 Canboso 订单"
                        if tg_fetch_note:
                            empty_msg = f"{empty_msg}；{tg_fetch_note}，可在后台补录凭据或稍后重试查询"
                        updates.update({
                            "last_error_code": "UPSTREAM_EMPTY_DELIVERY",
                            "last_error_message": empty_msg,
                        })
                        reason = "admin_poll_empty_delivery" if is_admin_triggered else "direct_account_empty_delivery"
                        changed = transition("needs_manual_review", reason, updates, ("waiting_fulfillment", "needs_manual_review"))
                        if changed and not is_admin_triggered:
                            self.alert(code, "UPSTREAM_ERROR")
            else:
                raw_slot_delivery = self._extract_order_delivery(item)
                parsed_slot_delivery = (
                    self._safe_delivery(raw_slot_delivery, sku_key=row["sku_key"])
                    if raw_slot_delivery
                    else None
                )
                next_slot_delivery_json = (
                    json.dumps(parsed_slot_delivery, ensure_ascii=False)
                    if self._has_delivery_credentials(parsed_slot_delivery)
                    else row.get("delivery_json")
                )
                updates.update({
                    "completed_at": row.get("completed_at") or now_iso(),
                    "delivery_json": next_slot_delivery_json,
                    "last_error_code": None,
                    "last_error_message": None,
                })
                reason = "admin_poll_completed" if is_manual_poll else "shared_fulfillment_completed"
                transition("completed", reason, updates, ("waiting_fulfillment", "needs_manual_review"))
            return self.public_row(self.ledger.get_code(code))
        if is_over_24h:
            if next_dot_state is not None:
                next_dot_state.update(
                    {
                        "stage": "failed",
                        "error_code": "FULFILLMENT_TIMEOUT",
                    }
                )
                updates["dot_fulfillment_json"] = json.dumps(next_dot_state, ensure_ascii=False)
            elif is_dot_order:
                timeout_dot_state = {
                    **dot_state,
                    "stage": "failed",
                    "error_code": "FULFILLMENT_TIMEOUT",
                    "last_updated_at": now_poll,
                }
                updates["dot_fulfillment_json"] = json.dumps(timeout_dot_state, ensure_ascii=False)
            updates.update({
                "last_error_code": "FULFILLMENT_TIMEOUT",
                "last_error_message": "上游履约超过 24 小时仍未完成，请核对上游订单",
            })
            if transition("needs_manual_review", "fulfillment_over_24h", updates, ("waiting_fulfillment",)):
                self.alert(code, "FULFILLMENT_TIMEOUT")
            return self.public_row(self.ledger.get_code(code))
        if next_dot_state is not None:
            updates["dot_fulfillment_json"] = json.dumps(next_dot_state, ensure_ascii=False)
        prev_status = str(row.get("upstream_status") or "").strip().lower()
        state_changed = (status != prev_status) or (confirmed_cost is not None and confirmed_cost != row.get("cost_usd"))
        recovered_from_error = bool(row.get("last_error_code"))
        if is_manual_poll:
            if state_changed:
                transition("needs_manual_review", "admin_poll_sync", updates, ("needs_manual_review",))
            else:
                touch_poll(updates, allowed=("needs_manual_review",))
        else:
            if recovered_from_error:
                updates.update({"last_error_code": None, "last_error_message": None})
            if state_changed or recovered_from_error:
                if is_exclusive_admin_sku(row["sku_key"]):
                    poll_reason = "exclusive_poll"
                elif is_direct_account:
                    poll_reason = "direct_account_poll"
                else:
                    poll_reason = "shared_poll"
                transition("waiting_fulfillment", poll_reason, updates, ("waiting_fulfillment",))
            else:
                touch_poll(updates, allowed=("waiting_fulfillment",))
        return self.public_row(self.ledger.get_code(code))

    def _poll_dot_status_api(
        self,
        row: dict[str, Any],
        dot_state: dict[str, Any],
        *,
        is_manual_poll: bool,
        is_over_24h: bool,
        on_poll_error: Optional[Callable[[Exception], None]] = None,
    ) -> dict[str, Any]:
        code = row["code"]
        order_code = str(row.get("upstream_order_code") or "").strip()
        try:
            response = self.dot_status_client.get_order_status(order_code, code)
        except (UpstreamTimeout, UpstreamError) as exc:
            if on_poll_error is not None:
                on_poll_error(exc)
            err_text = self._format_upstream_exception("查询上游订单失败", exc)
            if is_over_24h:
                now_timeout = now_iso()
                timeout_updates: dict[str, Any] = {
                    "last_error_code": "FULFILLMENT_TIMEOUT",
                    "last_error_message": err_text,
                    "last_polled_at": now_timeout,
                }
                if dot_state.get("provider") == "dot_email":
                    timeout_dot_state = {
                        **dot_state,
                        "stage": "failed",
                        "error_code": "FULFILLMENT_TIMEOUT",
                        "last_updated_at": now_timeout,
                    }
                    timeout_updates["dot_fulfillment_json"] = json.dumps(timeout_dot_state, ensure_ascii=False)
                self.ledger.transition(
                    code,
                    "needs_manual_review",
                    "fulfillment_over_24h",
                    timeout_updates,
                    ("waiting_fulfillment",),
                )
                self.alert(code, "FULFILLMENT_TIMEOUT")
                return self.public_row(self.ledger.get_code(code))
            if is_manual_poll:
                logger.warning("manual dot status poll failed code=%s detail=%s", code, err_text)
                self.ledger.touch_poll(code, {"last_polled_at": now_iso()}, allowed=("needs_manual_review",))
                return self.public_row(self.ledger.get_code(code))
            return self._handle_poll_failure(code, row["upstream_order_code"], err_text)
        except Exception as exc:
            if on_poll_error is not None:
                on_poll_error(exc)
            err_text = f"查询上游订单异常：{type(exc).__name__}"
            if is_over_24h:
                now_timeout = now_iso()
                timeout_updates = {
                    "last_error_code": "FULFILLMENT_TIMEOUT",
                    "last_error_message": err_text,
                    "last_polled_at": now_timeout,
                }
                if dot_state.get("provider") == "dot_email":
                    timeout_dot_state = {
                        **dot_state,
                        "stage": "failed",
                        "error_code": "FULFILLMENT_TIMEOUT",
                        "last_updated_at": now_timeout,
                    }
                    timeout_updates["dot_fulfillment_json"] = json.dumps(timeout_dot_state, ensure_ascii=False)
                self.ledger.transition(
                    code,
                    "needs_manual_review",
                    "fulfillment_over_24h",
                    timeout_updates,
                    ("waiting_fulfillment",),
                )
                self.alert(code, "FULFILLMENT_TIMEOUT")
                return self.public_row(self.ledger.get_code(code))
            if is_manual_poll:
                logger.warning("manual dot status poll failed code=%s detail=%s", code, err_text)
                self.ledger.touch_poll(code, {"last_polled_at": now_iso()}, allowed=("needs_manual_review",))
                return self.public_row(self.ledger.get_code(code))
            return self._handle_poll_failure(code, row["upstream_order_code"], err_text)

        raw_status = str(response.get("status") or "").strip().lower()
        now_poll = now_iso()
        updates: dict[str, Any] = {"upstream_status": raw_status, "last_polled_at": now_poll}
        confirmed_cost = self._canboso_usd_amount(response.get("cost_usd"))
        if confirmed_cost is not None:
            updates["cost_usd"] = confirmed_cost
        next_dot_state = {
            **dot_state,
            "api_last_checked_at": now_poll,
            "api_last_status": raw_status,
            "last_updated_at": now_poll,
        }
        norm = normalize_dot_status(raw_status)
        next_dot_state["ordered_seen"] = (
            bool(dot_state.get("ordered_seen"))
            or (norm is not None and norm.dot_stage in {"ordered", "pm_sent", "completed"})
            or bool(row.get("upstream_order_code"))
            or confirmed_cost is not None
            or row.get("cost_usd") is not None
        )
        if norm is not None and norm.order_status == "completed":
            next_dot_state.update(
                {
                    "stage": "completed",
                    "error_code": None,
                    "buyer_action_code": None,
                    "buyer_action_hint": None,
                }
            )
            updates.update(
                {
                    "dot_fulfillment_json": json.dumps(next_dot_state, ensure_ascii=False),
                    "completed_at": row.get("completed_at") or now_poll,
                    "delivery_json": None,
                    "warranty_json": None,
                    "last_error_code": None,
                    "last_error_message": None,
                }
            )
            reason = "admin_poll_completed" if is_manual_poll else "exclusive_fulfillment_completed"
            self.ledger.transition(code, "completed", reason, updates, ("waiting_fulfillment", "needs_manual_review"))
            return self.public_row(self.ledger.get_code(code))
        if norm is not None and norm.order_status == "needs_manual_review":
            resolved_err = (response.get("error_code") or norm.error_code or "DOT_FULFILLMENT_FAILED").strip().upper()[:64]
            safe_hint = sanitize_buyer_hint(response.get("buyer_hint"), fallback=norm.default_buyer_hint)
            next_dot_state.update(
                {
                    "stage": norm.dot_stage,
                    "error_code": resolved_err,
                    "buyer_action_code": resolved_err if norm.dot_stage == "action_required" else None,
                    "buyer_action_hint": safe_hint,
                }
            )
            updates.update(
                {
                    "dot_fulfillment_json": json.dumps(next_dot_state, ensure_ascii=False),
                    "last_error_code": resolved_err,
                    "last_error_message": clean_summary_text(response.get("note")) or safe_hint or resolved_err,
                }
            )
            reason = "admin_poll_failed" if is_manual_poll else norm.audit_reason
            self.ledger.transition(code, "needs_manual_review", reason, updates, ("waiting_fulfillment", "needs_manual_review"))
            if not is_manual_poll:
                self.alert(code, resolved_err)
            return self.public_row(self.ledger.get_code(code))
        if is_over_24h:
            next_dot_state.update({"stage": "failed", "error_code": "FULFILLMENT_TIMEOUT"})
            updates.update(
                {
                    "dot_fulfillment_json": json.dumps(next_dot_state, ensure_ascii=False),
                    "last_error_code": "FULFILLMENT_TIMEOUT",
                    "last_error_message": "上游履约超过 24 小时仍未完成，请核对上游订单",
                }
            )
            self.ledger.transition(code, "needs_manual_review", "fulfillment_over_24h", updates, ("waiting_fulfillment",))
            self.alert(code, "FULFILLMENT_TIMEOUT")
            return self.public_row(self.ledger.get_code(code))
        if norm is not None and norm.order_status == "waiting_fulfillment":
            current_stage = str(next_dot_state.get("stage") or "").strip().lower()
            stale_poll_stage = (
                (
                    current_stage == "pm_sent"
                    and norm.dot_stage in {"dispatched", "rechecking", "accepted", "processing", "ordered"}
                )
                or (
                    current_stage == "ordered"
                    and norm.dot_stage in {"dispatched", "accepted", "processing"}
                )
                or (
                    row.get("status") == "needs_manual_review"
                    and current_stage != "rechecking"
                    and norm.dot_stage in {"dispatched", "accepted", "processing"}
                )
            )
            if not stale_poll_stage:
                next_dot_state["stage"] = norm.dot_stage
        updates["dot_fulfillment_json"] = json.dumps(next_dot_state, ensure_ascii=False)
        prev_status = str(row.get("upstream_status") or "").strip().lower()
        state_changed = (raw_status != prev_status) or (confirmed_cost is not None and confirmed_cost != row.get("cost_usd"))
        recovered_from_error = bool(row.get("last_error_code"))
        if is_manual_poll:
            if state_changed:
                self.ledger.transition(code, "needs_manual_review", "admin_poll_sync", updates, ("needs_manual_review",))
            else:
                self.ledger.touch_poll(code, updates, allowed=("needs_manual_review",))
        else:
            if recovered_from_error:
                updates.update({"last_error_code": None, "last_error_message": None})
            if state_changed or recovered_from_error:
                self.ledger.transition(code, "waiting_fulfillment", "exclusive_poll", updates, ("waiting_fulfillment",))
            else:
                self.ledger.touch_poll(code, updates, allowed=("waiting_fulfillment",))
        return self.public_row(self.ledger.get_code(code))

    def recover_stuck_purchasing(self) -> list[str]:
        timeout_s = max(60, int(self.settings.purchasing_stuck_timeout_seconds))
        cutoff_iso = (datetime.now(timezone.utc).astimezone() - timedelta(seconds=timeout_s)).isoformat(timespec="seconds")
        stuck_rows = self.ledger.list_stuck_purchasing(cutoff_iso)
        recovered: list[str] = []
        for row in stuck_rows:
            code = row["code"]
            if self.ledger.transition(
                code,
                "needs_manual_review",
                "purchasing_stuck_recovery",
                {
                    "last_error_code": "PURCHASING_STUCK_RECOVERY",
                    "last_error_message": f"下单超过 {timeout_s} 秒未落账（可能进程重启或上游中断），请先在 Canboso 核对订单后再处理",
                },
                ("purchasing",),
            ):
                self.alert(code, "PURCHASING_STUCK_RECOVERY")
                recovered.append(code)
        return recovered

    @staticmethod
    def _canboso_usd_amount(value: Any) -> Optional[float]:
        if isinstance(value, bool):
            return None
        try:
            amount = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return amount if math.isfinite(amount) and amount >= 0 else None

    @staticmethod
    def _canboso_cancellation(status: str) -> dict[str, Any]:
        return {
            "upstream_status": status,
            "last_error_code": "CANBOSO_ORDER_CANCELLED",
            "last_error_message": "Canboso 已终止订单，请核对钱包退款和买家交付。",
        }

    def _record_canboso_cancellation(
        self, code: str, order_code: str, status: str, updates: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        self.ledger.transition(code, "needs_manual_review", "canboso_order_cancelled", {
            **(updates or {}), **self._canboso_cancellation(status),
        }, ("waiting_fulfillment",), expected_upstream_order_code=order_code)
        return self.public_row(self.ledger.get_code(code))

    def _handle_poll_failure(self, code: str, order_code: str, error_message: str) -> dict[str, Any]:
        current = self.ledger.get_code(code)
        updates = {
            "last_error_code": "UPSTREAM_ERROR",
            "last_error_message": error_message,
            "last_polled_at": now_iso(),
        }
        already_in_poll_error = bool(current and current.get("last_error_code") == "UPSTREAM_ERROR")
        if already_in_poll_error:
            changed = self.ledger.touch_poll(code, updates, expected_upstream_order_code=order_code)
        else:
            changed = self.ledger.transition(
                code,
                "waiting_fulfillment",
                "poll_upstream_error",
                updates,
                ("waiting_fulfillment",),
                expected_upstream_order_code=order_code,
            )
        if changed:
            logger.warning(
                "fulfillment poll failed; keeping waiting_fulfillment code=%s repeated=%s detail=%s",
                code,
                already_in_poll_error,
                error_message,
            )
        return self.public_row(self.ledger.get_code(code))

    @staticmethod
    def _format_upstream_exception(prefix: str, exc: Exception) -> str:
        if isinstance(exc, UpstreamTimeout):
            detail = str(exc).strip()
            return f"{prefix}（连接超时：{detail}）" if detail else f"{prefix}（连接超时）"
        if isinstance(exc, UpstreamError):
            detail = str(exc.message or "").strip()
            return f"{prefix}（HTTP {exc.status_code}：{detail}）" if detail else f"{prefix}（HTTP {exc.status_code}）"
        return f"{prefix}（{type(exc).__name__}）"

    @staticmethod
    def _preflight_error_message(reason: str, sku: dict[str, Any], cost: float) -> str:
        if reason == "PRICE_LIMIT_EXCEEDED":
            limit = float(sku.get("max_cost_usd") or 0.0)
            if cost > 0 and limit > 0:
                return f"上游现价 ${cost:.2f} 超过最高进价上限 ${limit:.2f}"
            return "上游商品价格异常，已暂停下单"
        if reason == "LOW_BALANCE":
            return f"Canboso 账户余额不足（需 ${cost:.2f}）"
        if reason == "UPSTREAM_OUT_OF_STOCK":
            return "上游商品当前缺货，请等补货后再重试"
        if reason == "UPSTREAM_ERROR":
            return "上游商品列表中未找到对应商品"
        if reason == PREFLIGHT_AUTO_RECOVERY_RETRYABLE_ERROR:
            return "上游暂时波动，系统会自动恢复，请稍后刷新页面"
        return reason

    @staticmethod
    def _is_price_limit_exceeded(price: float, max_cost_usd: Any) -> bool:
        limit = float(max_cost_usd or 0.0)
        return limit > 0 and price > limit

    def _warranty_lock(self, code: str) -> threading.Lock:
        with self._warranty_locks_guard:
            lock = self._warranty_locks.get(code)
            if lock is None:
                lock = threading.Lock()
                self._warranty_locks[code] = lock
            return lock

    def _forward_warranty_locked(
        self,
        code: str,
        attachment: Optional[tuple[str, bytes, str]] = None,
    ) -> tuple[bool, Optional[str]]:
        current = self.ledger.get_code(code)
        if not current:
            return False, "CODE_NOT_FOUND"
        warranty = json.loads(current["warranty_json"]) if current.get("warranty_json") else {}
        if not isinstance(warranty, dict):
            return False, "WARRANTY_NOT_ALLOWED"
        if warranty.get("status") == "registered_upstream" or warranty.get("tg_message_id") is not None:
            return True, None
        admin_email = str(warranty.get("admin_email") or "").strip()
        upstream_order_code = current.get("upstream_order_code") or ""
        text = format_warranty_forward_template(upstream_order_code, admin_email)
        try:
            sent = self.tg_forwarder.send_text(text)
        except Exception as exc:
            err_msg = sanitize_tg_error(
                exc,
                secrets=(
                    self.settings.tg_api_hash,
                    self.settings.tg_session,
                    getattr(self.tg_forwarder, "api_hash", ""),
                    getattr(self.tg_forwarder, "session", ""),
                ),
            )
            warranty.update(
                {
                    "status": "submitted",
                    "auto_forwarded": False,
                    "tg_forward_status": "failed",
                    "tg_error": err_msg,
                    "forward_template": text,
                }
            )
            self.ledger.transition(
                code,
                "completed",
                "warranty_tg_forward_failed",
                {"warranty_json": json.dumps(warranty, ensure_ascii=False)},
                ("completed",),
            )
            self._safe_send(
                "【需人工处理】独享整组保修 TG 自动报备失败",
                (
                    f"兑换码：{code}\n"
                    f"上游订单号：{upstream_order_code}\n"
                    f"买家主邮箱：{admin_email}\n"
                    f"失败原因：{err_msg}\n"
                    "\n"
                    "请人工复制以下越南语话术发给 Canboso 管理员，或在后台点击「重试 TG 报备」：\n"
                    f"{text}"
                ),
                attachment,
            )
            return False, err_msg

        sent_at = str(sent.get("sent_at") or now_iso())
        msg_id = sent.get("message_id")
        warranty.update(
            {
                "status": "registered_upstream",
                "registered_at": sent_at,
                "auto_forwarded": True,
                "tg_forward_status": "sent",
                "tg_message_id": msg_id,
                "tg_sent_at": sent_at,
                "tg_error": None,
                "forward_template": text,
            }
        )
        self.ledger.transition(
            code,
            "completed",
            "warranty_auto_forwarded",
            {"warranty_json": json.dumps(warranty, ensure_ascii=False)},
            ("completed",),
        )
        self._safe_send(
            "独享整组保修已自动 TG 报备",
            (
                f"兑换码：{code}\n"
                f"上游订单号：{upstream_order_code}\n"
                f"买家主邮箱：{admin_email}\n"
                f"Telegram 消息 ID：{msg_id}\n"
                f"发送时间：{sent_at}\n"
                "\n"
                f"{text}"
            ),
        )
        return True, None

    def warranty(
        self,
        code: str,
        admin_email: str,
        confirm: Optional[str],
        note: str,
        content: Optional[bytes] = None,
        content_type: str = "",
    ) -> tuple[dict[str, Any], Optional[str]]:
        with self._warranty_lock(code):
            row = self.ledger.get_code(code)
            if not row:
                return {}, "CODE_NOT_FOUND"
            if not is_exclusive_admin_sku(row["sku_key"]):
                return {}, "WARRANTY_NOT_APPLICABLE"
            if row["status"] not in {"delivered_pending_warranty", "completed"} or self._channel16688_delivery_on_hold(row):
                return {}, "WARRANTY_NOT_ALLOWED"
            if (
                (row["status"] == "completed" and not row.get("delivery_json") and not row.get("warranty_json"))
                or (
                    self._is_direct_exclusive_payload(row.get("request_payload_json"))
                    and not row.get("delivery_json")
                    and not row.get("warranty_json")
                )
            ):
                return {}, "WARRANTY_LOCKED"
            old_warranty = json.loads(row["warranty_json"]) if row.get("warranty_json") else {}
            if old_warranty.get("status") == "registered_upstream" or bool(old_warranty.get("activated_at")):
                return {}, "WARRANTY_LOCKED"
            email = normalize_email_input(admin_email)
            if not is_valid_email(email):
                return {}, "INVALID_EMAIL"
            confirm_norm = normalize_email_input(confirm) if confirm is not None else ""
            if confirm_norm and email != confirm_norm:
                return {}, "EMAIL_MISMATCH"
            if is_non_google_consumer_email(email):
                return {}, "NON_GOOGLE_EMAIL_NOT_SUPPORTED"
            delivery = json.loads(row["delivery_json"]) if row.get("delivery_json") else {}
            store_email = str(delivery.get("account_text") or "").strip().lower() if isinstance(delivery, dict) else ""
            configured_invite_email = self._exclusive_invite_email().lower()
            if (store_email and email == store_email) or (configured_invite_email and email == configured_invite_email):
                return {}, "WARRANTY_SAME_AS_STORE_EMAIL"

            old_path = row.get("screenshot_path")
            path: Optional[Path] = None
            has_screenshot = False
            screenshot_path_value: Optional[str] = None
            screenshot_ct_value: Optional[str] = None
            screenshot_size_value: Optional[int] = None
            email_attachment: Optional[tuple[str, bytes, str]] = None
            if content is not None:
                if not content:
                    return {}, "SCREENSHOT_EMPTY"
                if content_type not in {"image/jpeg", "image/png", "image/webp"}:
                    return {}, "INVALID_SCREENSHOT_TYPE"
                if len(content) > 5 * 1024 * 1024:
                    return {}, "SCREENSHOT_TOO_LARGE"
                path = Path(self.settings.storage_dir) / (uuid.uuid4().hex + "." + content_type.split("/")[1])
                path.write_bytes(content)
                has_screenshot = True
                screenshot_path_value = str(path)
                screenshot_ct_value = content_type
                screenshot_size_value = len(content)
                email_attachment = (path.name, content, content_type)

            tg_ready = bool(self.tg_forwarder and getattr(self.tg_forwarder, "is_ready", False))
            forward_template = format_warranty_forward_template(row.get("upstream_order_code") or "", email)
            submitted = {
                "status": "submitted",
                "admin_email": email,
                "submitted_at": now_iso(),
                "registered_at": None,
                "note": note,
                "has_screenshot": has_screenshot,
                "screenshot_path": screenshot_path_value,
                "forward_template": forward_template,
                "auto_forwarded": False,
                "tg_forward_status": "pending" if tg_ready else "disabled",
                "tg_message_id": old_warranty.get("tg_message_id"),
                "tg_sent_at": old_warranty.get("tg_sent_at"),
                "tg_error": None,
            }
            changed = self.ledger.transition(
                code,
                "completed",
                "warranty_submitted",
                {
                    "buyer_email": email,
                    "buyer_email_masked": mask_email(email),
                    "warranty_json": json.dumps(submitted, ensure_ascii=False),
                    "screenshot_path": screenshot_path_value,
                    "screenshot_content_type": screenshot_ct_value,
                    "screenshot_size": screenshot_size_value,
                    "completed_at": now_iso(),
                    "last_error_code": None,
                    "last_error_message": None,
                },
                ("delivered_pending_warranty", "completed"),
            )
            if not changed:
                if path is not None:
                    path.unlink(missing_ok=True)
                current = self.ledger.get_code(code)
                if current:
                    current_warranty = json.loads(current.get("warranty_json") or "{}")
                    if current_warranty.get("status") == "registered_upstream" or bool(current_warranty.get("activated_at")):
                        return {}, "WARRANTY_LOCKED"
                return {}, "WARRANTY_NOT_ALLOWED"
            if old_path and old_path != screenshot_path_value:
                old = Path(old_path)
                if old.is_file():
                    old.unlink()
            if tg_ready:
                self._forward_warranty_locked(code, attachment=email_attachment)
            else:
                self._safe_send("独享整组买家提交保修登记", submitted["forward_template"], email_attachment)
            return self.public_row(self.ledger.get_code(code)), None

    def warranty_forward(self, code: str) -> tuple[dict[str, Any], Optional[str], Optional[str]]:
        with self._warranty_lock(code):
            row = self.ledger.get_code(code)
            if not row:
                return {}, "CODE_NOT_FOUND", None
            if not is_exclusive_admin_sku(row["sku_key"]):
                return {}, "WARRANTY_NOT_APPLICABLE", None
            warranty = json.loads(row["warranty_json"]) if row.get("warranty_json") else {}
            if (
                row["status"] != "completed"
                or not isinstance(warranty, dict)
                or not str(warranty.get("admin_email") or "").strip()
            ):
                return {}, "WARRANTY_NOT_ALLOWED", None
            if warranty.get("status") == "registered_upstream":
                return {}, "WARRANTY_LOCKED", None
            if not (self.tg_forwarder and getattr(self.tg_forwarder, "is_ready", False)):
                return {}, "TG_NOT_CONFIGURED", None
            ok, err_msg = self._forward_warranty_locked(code)
            if not ok:
                return {}, "TG_FORWARD_FAILED", err_msg
            return self.admin_detail(self.ledger.get_code(code)), None, None

    def warranty_ack(self, code: str, note: str) -> tuple[dict[str, Any], Optional[str]]:
        with self._warranty_lock(code):
            row = self.ledger.get_code(code)
            if not row:
                return {}, "CODE_NOT_FOUND"
            if not is_exclusive_admin_sku(row["sku_key"]):
                return {}, "WARRANTY_NOT_APPLICABLE"
            warranty = json.loads(row["warranty_json"]) if row.get("warranty_json") else {}
            if (
                row["status"] != "completed"
                or not isinstance(warranty, dict)
                or not str(warranty.get("admin_email") or "").strip()
            ):
                return {}, "WARRANTY_NOT_ALLOWED"
            warranty.update({"status": "registered_upstream", "registered_at": now_iso(), "note": note or warranty.get("note", "")})
            self.ledger.transition(
                code,
                "completed",
                "warranty_ack",
                {
                    "warranty_json": json.dumps(warranty, ensure_ascii=False),
                    "last_error_code": None,
                    "last_error_message": None,
                },
                ("completed",),
            )
            return self.admin_detail(self.ledger.get_code(code)), None

    def mark_exclusive_activated(
        self,
        code: str,
        activated: bool = True,
        note: str = "",
    ) -> tuple[dict[str, Any], Optional[str]]:
        with self._warranty_lock(code):
            row = self.ledger.get_code(code)
            if not row:
                return {}, "CODE_NOT_FOUND"
            if not is_exclusive_admin_sku(row["sku_key"]):
                return {}, "WARRANTY_NOT_APPLICABLE"
            warranty = json.loads(row["warranty_json"]) if row.get("warranty_json") else {}
            if (
                row["status"] != "completed"
                or not isinstance(warranty, dict)
                or not str(warranty.get("admin_email") or "").strip()
            ):
                return {}, "WARRANTY_NOT_ALLOWED"
            clean_note = note.strip()
            if activated:
                warranty["activated_at"] = warranty.get("activated_at") or now_iso()
                reason = f"exclusive_activated:{clean_note}" if clean_note else "exclusive_activated"
            else:
                warranty["activated_at"] = None
                reason = f"exclusive_activation_reverted:{clean_note}" if clean_note else "exclusive_activation_reverted"
            self.ledger.transition(
                code,
                "completed",
                reason,
                {"warranty_json": json.dumps(warranty, ensure_ascii=False)},
                ("completed",),
            )
            return self.admin_detail(self.ledger.get_code(code)), None

    def record_upstream_refund(self, code: str, refund_usd: float, note: str = "") -> tuple[dict[str, Any], Optional[str]]:
        row = self.ledger.get_code(code)
        if not row:
            return {}, "CODE_NOT_FOUND"
        if not row.get("upstream_order_code"):
            return {}, "NO_UPSTREAM_ORDER"
        if not self.ledger.record_upstream_refund(code, refund_usd, note):
            return {}, "NO_UPSTREAM_ORDER"
        return self.admin_detail(self.ledger.get_code(code)), None

    def reset_code_to_unused(self, code: str, note: str = "") -> tuple[dict[str, Any], Optional[str]]:
        outcome = self.ledger.reset_code_to_unused(code, note)
        if outcome != "OK":
            row = self.ledger.get_code(code)
            return (self.admin_detail(row) if row else {}), outcome
        return self.admin_detail(self.ledger.get_code(code)), None

    def manual_deliver(self, code: str, delivery_text: str, note: str = "") -> tuple[dict[str, Any], Optional[str]]:
        row = self.ledger.get_code(code)
        if not row:
            return {}, "CODE_NOT_FOUND"
        sku = self.ledger.get_sku(row["sku_key"])
        is_direct_account = bool(sku and sku["product_type"] == "account" and not is_exclusive_admin_sku(row["sku_key"]))
        if not is_direct_account:
            return self.admin_detail(row), "MANUAL_DELIVERY_NOT_APPLICABLE"
        if not row.get("upstream_order_code"):
            return self.admin_detail(row), "NO_UPSTREAM_ORDER"
        upstream_status_low = str(row.get("upstream_status") or "").strip().lower()
        if (
            row["status"] not in {"needs_manual_review", "waiting_fulfillment"}
            or upstream_status_low in CANBOSO_CANCELLED_STATUSES
        ):
            return self.admin_detail(row), "MANUAL_DELIVERY_NOT_ALLOWED"
        cleaned_text = clean_bot_credential_text(delivery_text)
        delivery = (
            self._safe_delivery({"accounts": [cleaned_text]}, sku_key=row["sku_key"])
            if cleaned_text
            else None
        )
        if not self._has_delivery_credentials(delivery):
            return self.admin_detail(row), "MANUAL_DELIVERY_EMPTY"
        full_note = " ".join(str(note or "").split())
        if full_note:
            low_note = full_note.lower()
            low_cleaned = cleaned_text.lower()
            sensitive_tokens = {low_cleaned}
            for item in (delivery or {}).get("credentials") or ():
                val = str((item or {}).get("value") or "").strip()
                if len(val) >= 4:
                    sensitive_tokens.add(val.lower())
                for piece in re.split(r"[\s|:,;]+", val):
                    if len(piece) >= 6:
                        sensitive_tokens.add(piece.lower())
            for raw_line in (delivery or {}).get("raw_lines") or ():
                line_val = str(raw_line or "").strip()
                if len(line_val) >= 4:
                    sensitive_tokens.add(line_val.lower())
                for piece in re.split(r"[\s|:,;]+", line_val):
                    if len(piece) >= 6:
                        sensitive_tokens.add(piece.lower())
            if (len(low_note) >= 6 and low_note in low_cleaned) or any(
                tok and tok in low_note for tok in sensitive_tokens
            ):
                full_note = ""
        clean_note = full_note[:200]
        reason = f"admin_manual_delivery:{clean_note}" if clean_note else "admin_manual_delivery"
        now_ts = now_iso()
        changed = False
        with self.ledger.transaction(immediate=True) as conn:
            fresh = conn.execute(
                "SELECT status, upstream_order_code, upstream_status, completed_at FROM codes WHERE code=?",
                (code,),
            ).fetchone()
            if (
                fresh
                and fresh["upstream_order_code"]
                and fresh["status"] in {"needs_manual_review", "waiting_fulfillment"}
                and str(fresh["upstream_status"] or "").strip().lower() not in CANBOSO_CANCELLED_STATUSES
            ):
                values = {
                    "status": "completed",
                    "updated_at": now_ts,
                    "delivery_json": json.dumps(delivery, ensure_ascii=False),
                    "completed_at": fresh["completed_at"] or now_ts,
                    "last_error_code": None,
                    "last_error_message": None,
                }
                set_sql = ",".join(f"{k}=?" for k in values)
                conn.execute(f"UPDATE codes SET {set_sql} WHERE code=?", tuple(values.values()) + (code,))
                conn.execute(
                    "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
                    (code, fresh["status"], "completed", reason, now_ts),
                )
                changed = True
        latest = self.ledger.get_code(code)
        if not changed:
            return self.admin_detail(latest or row), "MANUAL_DELIVERY_NOT_ALLOWED"
        self._clear_tg_bot_delivery_state((latest or row).get("upstream_order_code"))
        return self.admin_detail(latest), None

    @staticmethod
    def _extract_canboso_balance_usd(balance_payload: Any) -> Optional[float]:
        if not isinstance(balance_payload, dict):
            return None
        raw_value = balance_payload.get("balanceUsd")
        if raw_value is None:
            raw_value = balance_payload.get("balance")
        if raw_value is None or isinstance(raw_value, bool):
            return None
        try:
            value = float(raw_value)
        except (TypeError, ValueError):
            return None
        return value if math.isfinite(value) else None

    def recover_low_balance_codes(
        self,
        *,
        balance_usd: Optional[float] = None,
        catalog: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        recovered_codes: list[str] = []
        recovered_details: list[str] = []
        skipped_count = 0
        checked = False
        resolved_balance: Optional[float] = (
            balance_usd if (balance_usd is not None and not isinstance(balance_usd, bool)) else None
        )
        initial_candidates = self.ledger.list_auto_recoverable_low_balance_codes()
        if not initial_candidates:
            if (
                resolved_balance is not None
                and math.isfinite(resolved_balance)
                and resolved_balance >= self.settings.canboso_low_balance_threshold_usd
            ):
                self.ledger.clear_notification("low-balance")
            return {
                "checked": False,
                "balance_usd": resolved_balance,
                "recovered_codes": [],
                "skipped_count": 0,
            }

        checked = True
        if resolved_balance is None:
            resolved_balance = self._extract_canboso_balance_usd(self.canboso.get_balance())
        elif not math.isfinite(resolved_balance):
            resolved_balance = None
        if resolved_balance is None:
            return {
                "checked": True,
                "balance_usd": None,
                "recovered_codes": [],
                "skipped_count": len(initial_candidates),
            }
        if resolved_balance >= self.settings.canboso_low_balance_threshold_usd:
            self.ledger.clear_notification("low-balance")
        if resolved_balance <= 0:
            return {
                "checked": True,
                "balance_usd": resolved_balance,
                "recovered_codes": [],
                "skipped_count": len(initial_candidates),
            }

        resolved_catalog = catalog if catalog is not None else self.canboso.list_products()
        products = resolved_catalog.get("products", []) if isinstance(resolved_catalog, dict) else []
        products_by_id = {
            item.get("productId"): item
            for item in products
            if isinstance(item, dict) and item.get("productId")
        }
        with self._low_balance_recovery_lock:
            candidates = self.ledger.list_auto_recoverable_low_balance_codes()
            runtime_overrides = self._runtime_settings()
            remaining_balance = Decimal(str(resolved_balance))
            for row in candidates:
                sku = self.ledger.get_sku(row["sku_key"])
                if not sku:
                    skipped_count += 1
                    continue
                target_product_id = sku["product_id"]
                target_max_cost_usd = sku["max_cost_usd"]
                if is_exclusive_admin_sku(row["sku_key"]):
                    bound_tier = self._row_exclusive_tier(row)
                    if bound_tier:
                        tier_cfg = self._exclusive_tier_config(sku, runtime_overrides).get(bound_tier)
                        if tier_cfg:
                            target_product_id = tier_cfg["product_id"]
                            target_max_cost_usd = tier_cfg["max_cost_usd"]
                item = products_by_id.get(target_product_id)
                if not item or (is_exclusive_admin_sku(row["sku_key"]) and self._is_disallowed_exclusive_item(item)):
                    skipped_count += 1
                    continue
                available = (item.get("availability") or {}).get("available")
                if available == 0:
                    skipped_count += 1
                    continue
                try:
                    price = float((item.get("price") or {}).get("amount", 0))
                except (TypeError, ValueError):
                    skipped_count += 1
                    continue
                if not math.isfinite(price) or price <= 0 or self._is_price_limit_exceeded(price, target_max_cost_usd):
                    skipped_count += 1
                    continue
                price_decimal = Decimal(str(price))
                if remaining_balance < price_decimal:
                    skipped_count += 1
                    continue
                outcome = self.ledger.auto_reset_low_balance_code(
                    row["code"],
                    f"当前余额 ${resolved_balance:.2f}，满足采购价 ${price:.2f}",
                )
                if outcome == "OK":
                    remaining_balance -= price_decimal
                    recovered_codes.append(row["code"])
                    recovered_details.append(
                        f"- {row['code']}（{sku['title']}，现价 ${price:.2f}，渠道 {row['channel']}，外部单号 {row.get('external_order_id') or '无'}）"
                    )
                else:
                    skipped_count += 1

        if recovered_codes:
            logger.info(
                "auto-recovered low-balance codes count=%s balance_usd=%.2f codes=%s",
                len(recovered_codes),
                resolved_balance,
                ",".join(recovered_codes),
            )
            self._safe_send(
                f"Canboso 余额已充足，已自动恢复 {len(recovered_codes)} 个兑换码为待提货",
                "\n".join([
                    f"检测到 Canboso 当前余额为 ${resolved_balance:.2f}，以下因余额不足进入人工处理的兑换码已自动退回「待提货」，买家可直接凭原兑换码重新提交：",
                    "",
                    *recovered_details,
                ]),
            )
        return {
            "checked": checked,
            "balance_usd": resolved_balance,
            "recovered_codes": recovered_codes,
            "skipped_count": skipped_count,
        }

    def try_recover_low_balance_on_public_refresh(
        self,
        cooldown_seconds: int = 15,
        code: Optional[str] = None,
    ) -> int:
        if not self.settings.low_balance_auto_recovery_enabled:
            return 0
        if code is not None:
            if not self.ledger.can_auto_recover_low_balance_code(code):
                return 0
        elif not self.ledger.list_auto_recoverable_low_balance_codes(limit=1):
            return 0
        now_mono = time.monotonic()
        with self._public_low_balance_guard:
            if self._public_low_balance_check_at is not None:
                elapsed = now_mono - self._public_low_balance_check_at
                if elapsed < cooldown_seconds:
                    return max(1, int(cooldown_seconds - elapsed))
            self._public_low_balance_check_at = now_mono
        try:
            self.recover_low_balance_codes()
        except Exception as exc:
            logger.warning("public refresh low-balance recovery failed error=%s", type(exc).__name__)
        return 0

    def alert(self, code: str, reason: str) -> None:
        if self.ledger.claim_notification(f"alert:{code}:{reason}"):
            self._safe_send("Plan 2 异常报警", f"兑换码 {code} 需要人工处理。事件：{reason}。")

    @staticmethod
    def _is_16688_openapi_paused_message(message: str) -> bool:
        text = message.strip()
        if not text or CHANNEL16688_OPENAPI_NEGATED_PAUSE_RE.search(text):
            return False
        return bool(CHANNEL16688_OPENAPI_PAUSED_RE.search(text))

    @classmethod
    def _channel16688_paused(cls, exc: Exception) -> bool:
        return (
            isinstance(exc, UpstreamError)
            and exc.status_code == 502
            and exc.rejected
            and cls._is_16688_openapi_paused_message(exc.message)
        )

    @classmethod
    def _channel16688_unavailable(cls, exc: Exception) -> bool:
        return (
            isinstance(exc, UpstreamTimeout)
            or cls._channel16688_paused(exc)
            or isinstance(exc, UpstreamError) and (
                exc.status_code in {520, 521, 522, 523, 524}
                or exc.status_code in {500, 502, 503, 504} and not exc.rejected
                or exc.status_code == 503 and exc.message.startswith("16688 network error")
            )
        )

    def _alert_16688_paused(self) -> None:
        if self.ledger.claim_notification(CHANNEL16688_OPENAPI_PAUSED_KEY) and not self._safe_send(
            "16688 接口暂不可用，库存同步受影响",
            "16688 接口暂不可用。有效、未使用且入库已确认的兑换码仍可自动提货，金额、库存和余额检查照常执行。",
        ):
            self.ledger.clear_notification(CHANNEL16688_OPENAPI_PAUSED_KEY)

    def _safe_send(self, subject: str, body: str, attachment: Optional[tuple[str, bytes, str]] = None) -> bool:
        try:
            self.mailer.send(subject, body, attachment)
            return True
        except Exception as exc:
            logger.warning("merchant email send failed subject=%s error=%s", subject, type(exc).__name__)
            return False

    def _new_code(self, sku_key: str) -> str:
        sku_meta = SKUS.get(sku_key)
        prefix = str((sku_meta or {}).get("code_prefix") or "").strip().upper()
        if not prefix:
            raise ValueError(f"UNKNOWN_SKU_PREFIX: {sku_key}")
        return f"{prefix}-" + "-".join("".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(4)) for _ in range(2))

    @staticmethod
    def _upstream_reports_delivery(item: dict[str, Any]) -> bool:
        return bool(item.get("deliveredAt")) or any(
            str(item.get(key) or "").strip().lower() in {"completed", "delivered"}
            for key in ("status", "fulfillmentStatus")
        )

    @staticmethod
    def _extract_order_delivery(item: dict[str, Any]) -> dict[str, Any]:
        delivery_obj = item.get("delivery")
        if isinstance(delivery_obj, dict) and delivery_obj:
            return delivery_obj
        if isinstance(delivery_obj, list):
            return {"accounts": delivery_obj}
        if isinstance(delivery_obj, str) and delivery_obj.strip():
            return {"text": delivery_obj.strip()}
        for key in ("accounts", "deliveredAccounts", "items"):
            value = item.get(key)
            if isinstance(value, list) and value:
                return {"accounts": value}
        structured: dict[str, Any] = {}
        for key in _TOP_LEVEL_DELIVERY_KEYS:
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                structured[key] = value.strip()
        if structured:
            for aux_key in ("email", "user", "password", "otherInfo", "other_info", "expiryText", "expiry_text"):
                aux_val = item.get(aux_key)
                if isinstance(aux_val, str) and aux_val.strip() and aux_key not in structured:
                    structured[aux_key] = aux_val.strip()
            return structured
        for key in ("account", "text", "deliveryText", "content"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                return {"text": value.strip()}
        email_val = item.get("email")
        if isinstance(email_val, str) and email_val.strip():
            return {"email": email_val.strip()}
        return {}

    @staticmethod
    def _looks_like_url(value: str) -> bool:
        return bool(_DELIVERY_URL_RE.match((value or "").strip()))

    @staticmethod
    def _looks_like_totp_secret(value: str) -> bool:
        raw = (value or "").strip()
        if not raw or "@" in raw or "://" in raw:
            return False
        tokens = raw.split()
        if len(tokens) > 1:
            if len(tokens) < 4:
                return False
            if any(len(tok) != 4 for tok in tokens[:-1]):
                return False
            if len(tokens[-1]) not in (2, 4):
                return False
        compact = "".join(tokens)
        if not (16 <= len(compact) <= 64):
            return False
        if not _TOTP_SECRET_RE.fullmatch(compact):
            return False
        body = compact.rstrip("=")
        if len(body) < 16 or body.isdigit():
            return False
        if not (body.isupper() or body.islower()):
            return False
        if body.islower() and not any(ch in "234567" for ch in body):
            return False
        return True

    @staticmethod
    def _looks_like_ms_oauth_token(value: str) -> bool:
        raw = (value or "").strip()
        if not _MS_OAUTH_TOKEN_RE.fullmatch(raw):
            return False
        body = raw[2:]
        return any(ch.isdigit() for ch in body) and any(ch.isalpha() for ch in body)

    @classmethod
    def _describe_unparseable_delivery(cls, text: str) -> str:
        cleaned = (text or "").strip()
        lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
        multiline = len(lines) > 1
        first = lines[0] if lines else ""
        delim = next(
            (
                name
                for sep, name in (("\t", "tab"), ("----", "dashes"), ("|", "pipe"), (":", "colon"))
                if sep in first and (sep != ":" or "://" not in first)
            ),
            "none",
        )
        if delim == "tab":
            parts = [part.strip() for part in first.split("\t") if part.strip()]
        elif delim == "dashes":
            parts = [part.strip() for part in first.split("----") if part.strip()]
        elif delim == "pipe":
            parts = [part.strip() for part in first.split("|") if part.strip()]
        elif delim == "colon":
            parts = [part.strip() for part in first.split(":") if part.strip()]
        else:
            parts = [first] if first else []
        ms_tokens = [
            tok
            for line in lines
            for tok in re.split(r"[\s|\t]+|----", line)
            if tok.startswith("M.")
        ]
        if not ms_tokens:
            ms_issue = "none"
        else:
            ms_tok = max(ms_tokens, key=len)
            body = ms_tok[2:]
            if cls._looks_like_ms_oauth_token(ms_tok):
                ms_issue = "ok"
            elif not (80 <= len(body) <= 2048):
                ms_issue = "length"
            elif not _MS_OAUTH_BODY_CHARS_RE.fullmatch(body):
                ms_issue = "bad_charset"
            else:
                ms_issue = "missing_alnum"
        return f"delim={delim} parts={len(parts)} multiline={str(multiline).lower()} ms_issue={ms_issue}"

    @staticmethod
    def _looks_like_uuid(value: str) -> bool:
        return bool(_UUID_RE.fullmatch((value or "").strip()))

    @classmethod
    def _is_valid_pro_password(cls, password: str) -> bool:
        return bool(
            _GPT_PRO_PASSWORD_RE.fullmatch(password)
            and not cls._looks_like_url(password)
            and not is_valid_email(password)
            and not cls._looks_like_ms_oauth_token(password)
            and not cls._looks_like_uuid(password)
            and not _GPT_PRO_ALPHA_ONLY_RE.fullmatch(password)
        )

    @classmethod
    def _expand_structured_extra_tokens(cls, extra: str) -> list[str]:
        cleaned = (extra or "").strip()
        if not cleaned:
            return []
        tokens = cleaned.split()
        if len(tokens) == 1:
            return tokens
        if len(tokens) >= 2 and all(
            cls._looks_like_ms_oauth_token(tok)
            or cls._looks_like_uuid(tok)
            or is_valid_email(tok)
            or cls._looks_like_totp_secret(tok)
            or tok.lower().startswith("otpauth://totp/")
            for tok in tokens
        ):
            return tokens
        return [cleaned]

    @classmethod
    def _parse_gpt_hotmail_preamble_line(cls, cleaned_line: str) -> Optional[list[str]]:
        match = _GPT_HOTMAIL_PREAMBLE_RE.match(cleaned_line)
        if not match:
            return None
        preamble = match.group(1) or ""
        payload = (match.group(2) or "").strip()
        if "@" in preamble or "://" in preamble or _GPT_PREAMBLE_REJECT_RE.search(preamble):
            return None
        if not payload:
            return None
        if "\t" in payload:
            raw_tokens = [part.strip() for part in payload.split("\t")]
            if len(raw_tokens) < 2 or not all(raw_tokens[:2]):
                return None
            tokens = [part for part in raw_tokens if part]
        elif "----" in payload:
            raw_tokens = [part.strip() for part in payload.split("----")]
            if len(raw_tokens) < 2 or not all(raw_tokens[:2]):
                return None
            tokens = [part for part in raw_tokens if part]
        elif "|" in payload:
            raw_tokens = [part.strip() for part in payload.split("|")]
            if len(raw_tokens) < 2 or not all(raw_tokens[:2]):
                return None
            tokens = [part for part in raw_tokens if part]
        else:
            tokens = payload.split()
        if len(tokens) < 3:
            return None
        expanded_extras: list[str] = []
        for raw_tok in tokens[2:]:
            expanded_extras.extend(cls._expand_structured_extra_tokens(raw_tok))
        tokens = tokens[:2] + expanded_extras
        if not (3 <= len(tokens) <= 5):
            return None
        if not is_valid_email(tokens[0]) or not cls._is_valid_pro_password(tokens[1]):
            return None
        has_ms_oauth = False
        has_uuid = False
        has_recovery = False
        has_totp = False
        for tok in tokens[2:]:
            if cls._looks_like_ms_oauth_token(tok) and not has_ms_oauth:
                has_ms_oauth = True
            elif cls._looks_like_uuid(tok) and not has_uuid:
                has_uuid = True
            elif is_valid_email(tok) and not has_recovery:
                has_recovery = True
            elif cls._looks_like_totp_secret(tok) and not has_totp:
                has_totp = True
            else:
                return None
        if not (has_ms_oauth or (has_totp and not has_uuid and not has_recovery)):
            return None
        return tokens

    @classmethod
    def _append_account_extras(
        cls,
        extras: Iterable[str],
        creds: list[dict[str, str]],
        *,
        is_gpt: bool,
        delivery_format: str,
        prefix: str,
        has_recovery: bool = False,
        has_two_factor: bool = False,
    ) -> None:
        has_ms_oauth = False
        has_client_id = False
        for extra in extras:
            items = (
                cls._expand_structured_extra_tokens(extra)
                if delivery_format == "email_pass"
                else [extra]
            )
            for item in items:
                if delivery_format == "email_pass" and cls._looks_like_ms_oauth_token(item) and not has_ms_oauth:
                    creds.append({"label": f"{prefix}微软 OAuth 令牌", "value": item})
                    has_ms_oauth = True
                elif delivery_format == "email_pass" and cls._looks_like_uuid(item) and not has_client_id:
                    creds.append({"label": f"{prefix}Client ID", "value": item})
                    has_client_id = True
                elif item.lower().startswith("otpauth://totp/") and not has_two_factor:
                    creds.append({"label": f"{prefix}2FA 密钥", "value": item})
                    has_two_factor = True
                elif is_valid_email(item) and not has_recovery:
                    creds.append({"label": f"{prefix}辅助邮箱", "value": item})
                    has_recovery = True
                elif is_gpt and not has_two_factor:
                    creds.append({"label": f"{prefix}2FA 密钥", "value": item})
                    has_two_factor = True
                elif not is_gpt and not has_two_factor and cls._looks_like_totp_secret(item):
                    creds.append({"label": f"{prefix}2FA 密钥", "value": item})
                    has_two_factor = True
                else:
                    creds.append({"label": f"{prefix}附加信息", "value": item})

    @staticmethod
    def _parse_key_value_token(token: str) -> Optional[tuple[str, str]]:
        cleaned = (token or "").strip()
        if not cleaned or _DELIVERY_URL_RE.match(cleaned):
            return None
        match = _DELIVERY_KV_RE.match(cleaned)
        if not match:
            return None
        key = match.group(1).strip()
        val = match.group(2).strip()
        if not key or not val:
            return None
        if key.lower() in {"http", "https"} or "@" in key:
            return None
        return key, val

    @classmethod
    def _parse_delimited_account_line(
        cls,
        line: str,
        *,
        is_gpt: bool = False,
        delivery_format: str = "email_pass",
        prefix: str = "",
        voucher_label: str = "Vibi.Pro 激活码",
    ) -> tuple[str, list[dict[str, str]]]:
        cleaned_line = (line or "").strip()
        if not cleaned_line:
            return "", []
        if is_gpt:
            # Do not shift recovery email / 2FA into an empty password slot.
            delimiter = next((sep for sep in ("\t", "----", "|", ":") if sep in cleaned_line), None)
            if delimiter:
                raw_slots = [part.strip() for part in cleaned_line.split(delimiter, 3)]
                if (
                    delivery_format == "email_pass"
                    and len(raw_slots) >= 3
                    and _GPT_LINE_PREFIX_RE.fullmatch(raw_slots[0])
                    and is_valid_email(raw_slots[1])
                ):
                    if not raw_slots[2]:
                        return "", []
                elif not all(raw_slots[:2]):
                    return "", []
        preamble_parts = (
            cls._parse_gpt_hotmail_preamble_line(cleaned_line)
            if is_gpt and delivery_format == "email_pass"
            else None
        )
        if preamble_parts is not None:
            parts = preamble_parts
        elif "\t" in cleaned_line:
            parts = [part.strip() for part in cleaned_line.split("\t") if part.strip()]
        elif "----" in cleaned_line:
            parts = [part.strip() for part in cleaned_line.split("----") if part.strip()]
        elif "|" in cleaned_line:
            parts = [part.strip() for part in cleaned_line.split("|") if part.strip()]
        elif (
            delivery_format in {"email_pass", "adobe_3field"}
            and ":" in cleaned_line
            and "://" not in cleaned_line
            and "@" in cleaned_line.split(":", 1)[0]
            and " " not in cleaned_line.split(":", 1)[0]
        ):
            parts = [part.strip() for part in cleaned_line.split(":") if part.strip()]
        else:
            parts = [cleaned_line]
        if not parts:
            return "", []
        if (
            preamble_parts is None
            and is_gpt
            and delivery_format == "email_pass"
            and len(parts) >= 3
            and _GPT_LINE_PREFIX_RE.fullmatch(parts[0])
            and is_valid_email(parts[1])
        ):
            parts = parts[1:]

        if delivery_format == "invite_link":
            creds: list[dict[str, str]] = []
            primary = ""
            seen_link = False
            for part in parts:
                kv = cls._parse_key_value_token(part)
                if kv:
                    kv_key, kv_val = kv
                    if cls._looks_like_url(kv_val) or any(tok in kv_key.lower() for tok in ("url", "link", "invite", "链接", "地址")):
                        label = f"{prefix}邀请链接" if not seen_link else f"{prefix}附加链接"
                        seen_link = True
                        if not primary:
                            primary = kv_val
                        creds.append({"label": label, "value": kv_val})
                    else:
                        creds.append({"label": f"{prefix}{kv_key}", "value": kv_val})
                elif cls._looks_like_url(part) or "http://" in part.lower() or "https://" in part.lower():
                    label = f"{prefix}邀请链接" if not seen_link else f"{prefix}附加链接"
                    seen_link = True
                    if not primary:
                        primary = part
                    creds.append({"label": label, "value": part})
                else:
                    label = f"{prefix}邀请链接" if (len(parts) == 1 and not seen_link) else f"{prefix}附加信息"
                    creds.append({"label": label, "value": part})
            return primary or parts[0], creds

        if delivery_format == "adobe_3field":
            if len(parts) >= 3:
                creds = [
                    {"label": f"{prefix}账号邮箱", "value": parts[0]},
                    {"label": f"{prefix}邮箱密码", "value": parts[1]},
                    {"label": f"{prefix}Adobe 登录密码", "value": parts[2]},
                ]
                for extra in parts[3:]:
                    creds.append({"label": f"{prefix}附加信息", "value": extra})
                return parts[0], creds
            if len(parts) == 2:
                return parts[0], [
                    {"label": f"{prefix}账号邮箱", "value": parts[0]},
                    {"label": f"{prefix}登录密码", "value": parts[1]},
                ]
            kv = cls._parse_key_value_token(parts[0])
            if kv:
                kv_key, kv_val = kv
                low = kv_key.lower()
                if any(tok in low for tok in ("adobe", "cc")) and any(tok in low for tok in ("pass", "pwd", "密码")):
                    label = f"{prefix}Adobe 登录密码"
                elif any(tok in low for tok in ("email", "mail", "邮箱")) and any(tok in low for tok in ("pass", "pwd", "密码")):
                    label = f"{prefix}邮箱密码"
                elif any(tok in low for tok in ("email", "mail", "user", "账号", "邮箱")):
                    label = f"{prefix}账号邮箱"
                elif any(tok in low for tok in ("pass", "pwd", "密码")):
                    label = f"{prefix}登录密码"
                else:
                    label = f"{prefix}{kv_key}"
                return kv_val, [{"label": label, "value": kv_val}]
            return parts[0], [{"label": f"{prefix}账号信息", "value": parts[0]}]

        if delivery_format == "api_relay":
            creds = []
            primary_key = ""
            primary_any = ""
            seen_url = False
            seen_key = False
            for part in parts:
                kv = cls._parse_key_value_token(part)
                if kv:
                    kv_key, kv_val = kv
                    low = kv_key.lower()
                    if cls._looks_like_url(kv_val) or any(tok in low for tok in ("url", "endpoint", "host", "地址", "链接", "站点")):
                        label = f"{prefix}接口/兑换地址"
                        seen_url = True
                    elif kv_val.lower().startswith("sk-") or any(tok in low for tok in ("key", "cdk", "code", "token", "secret", "密钥", "兑换码", "卡密")):
                        label = f"{prefix}API Key / 兑换码"
                        seen_key = True
                        if not primary_key:
                            primary_key = kv_val
                    else:
                        label = f"{prefix}{kv_key}"
                    if not primary_any:
                        primary_any = kv_val
                    creds.append({"label": label, "value": kv_val})
                elif cls._looks_like_url(part) or "http://" in part.lower() or "https://" in part.lower():
                    label = f"{prefix}接口/兑换地址" if not seen_url else f"{prefix}附加地址"
                    seen_url = True
                    if not primary_any:
                        primary_any = part
                    creds.append({"label": label, "value": part})
                elif part.lower().startswith("sk-") or not seen_key:
                    label = f"{prefix}API Key / 兑换码" if not seen_key else f"{prefix}附加信息"
                    seen_key = True
                    if not primary_key:
                        primary_key = part
                    if not primary_any:
                        primary_any = part
                    creds.append({"label": label, "value": part})
                else:
                    if not primary_any:
                        primary_any = part
                    creds.append({"label": f"{prefix}附加信息", "value": part})
            return primary_key or primary_any or parts[0], creds

        if delivery_format == "voucher":
            creds = []
            primary_code = ""
            primary_any = ""
            seen_url = False
            seen_code = False
            for part in parts:
                kv = cls._parse_key_value_token(part)
                if kv:
                    kv_key, kv_val = kv
                    low = kv_key.lower()
                    if cls._looks_like_url(kv_val) or any(tok in low for tok in ("url", "link", "链接", "地址", "站点")):
                        label = f"{prefix}兑换链接" if not seen_url else f"{prefix}附加链接"
                        seen_url = True
                    elif any(tok in low for tok in ("voucher", "code", "cdk", "key", "token", "激活码", "兑换码", "卡密")):
                        label = f"{prefix}{voucher_label}" if not seen_code else f"{prefix}附加信息"
                        seen_code = True
                        if not primary_code:
                            primary_code = kv_val
                    else:
                        label = f"{prefix}{kv_key}"
                    if not primary_any:
                        primary_any = kv_val
                    creds.append({"label": label, "value": kv_val})
                elif cls._looks_like_url(part) or "http://" in part.lower() or "https://" in part.lower():
                    label = f"{prefix}兑换链接" if not seen_url else f"{prefix}附加链接"
                    seen_url = True
                    if not primary_any:
                        primary_any = part
                    creds.append({"label": label, "value": part})
                elif not seen_code:
                    seen_code = True
                    if not primary_code:
                        primary_code = part
                    if not primary_any:
                        primary_any = part
                    creds.append({"label": f"{prefix}{voucher_label}", "value": part})
                else:
                    if not primary_any:
                        primary_any = part
                    creds.append({"label": f"{prefix}附加信息", "value": part})
            return primary_code or primary_any or parts[0], creds

        if len(parts) == 1:
            return parts[0], [{"label": f"{prefix}账号信息", "value": parts[0]}]
        creds: list[dict[str, str]] = [
            {"label": f"{prefix}账号邮箱", "value": parts[0]},
            {"label": f"{prefix}登录密码", "value": parts[1]},
        ]
        cls._append_account_extras(
            parts[2:],
            creds,
            is_gpt=is_gpt,
            delivery_format=delivery_format,
            prefix=prefix,
        )
        return parts[0], creds

    def _safe_delivery(self, raw: dict[str, Any], sku_key: Optional[str] = None) -> dict[str, Any]:
        if not isinstance(raw, dict):
            raw = {"accounts": raw} if isinstance(raw, list) else ({"text": str(raw).strip()} if raw else {})
        sku_meta = SKUS.get(sku_key or "") or {}
        delivery_format = str(
            sku_meta.get("delivery_format")
            or ("store_email" if (sku_key is None or is_exclusive_admin_sku(sku_key)) else "email_pass")
        )
        if sku_key is None or is_exclusive_admin_sku(sku_key) or delivery_format == "store_email":
            accounts = raw.get("accounts") or []
            first = accounts[0] if accounts else {}
            if isinstance(first, str):
                email = first.strip()
            elif isinstance(first, dict):
                email = str(first.get("user") or first.get("email") or first.get("otherInfo") or "").strip()
            else:
                email = ""
            if not email and isinstance(raw, dict):
                email = str(raw.get("account") or raw.get("email") or raw.get("text") or "").strip()
            return {
                "account_text": email,
                "credentials": [{"label": "商店套餐邮箱", "value": email}] if email else [],
                "raw_lines": [email] if email else [],
                "delivered_at": now_iso(),
            }
        is_gpt = (sku_key.startswith("gpt_") or sku_key in _TWO_FACTOR_ACCOUNT_SKUS) and delivery_format == "email_pass"
        other_label = "2FA 密钥" if is_gpt else "附加信息"
        accounts = raw.get("accounts") or []
        if not isinstance(accounts, list):
            accounts = [accounts]
        if not accounts and isinstance(raw, dict):
            direct_dict_keys = set(_TOP_LEVEL_DELIVERY_KEYS) | {
                "user",
                "password",
                "emailPassword",
                "email_password",
                "mailPassword",
                "mail_password",
                "adobePassword",
                "adobe_password",
                "verifyEmail",
                "verify_email",
                "recoveryEmail",
                "otherInfo",
                "other_info",
                "totp",
                "twoFactor",
                "2fa",
                "expiryText",
                "expiry_text",
            }
            if any(raw.get(k) not in (None, "") for k in direct_dict_keys):
                direct_entry = {
                    k: v
                    for k, v in raw.items()
                    if k not in {"accounts", "deliveredAccounts", "items"} and v not in (None, "")
                }
                if direct_entry:
                    accounts = [direct_entry]
        credentials: list[dict[str, str]] = []
        raw_lines: list[str] = []
        primary_account = ""
        multi = len(accounts) > 1
        non_email_formats = {"invite_link", "api_relay", "voucher"}
        for idx, entry in enumerate(accounts, start=1):
            prefix = f"#{idx} " if multi else ""
            if isinstance(entry, str):
                cleaned = entry.strip()
                if not cleaned:
                    continue
                entry_lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
                for sub_idx, line in enumerate(entry_lines, start=1):
                    line_prefix = prefix
                    if len(entry_lines) > 1 and delivery_format == "email_pass" and not prefix:
                        line_prefix = f"#{sub_idx} "
                    raw_lines.append(line)
                    parsed_primary, parsed_creds = self._parse_delimited_account_line(
                        line,
                        is_gpt=is_gpt,
                        delivery_format=delivery_format,
                        prefix=line_prefix,
                        voucher_label="CDK 激活码" if sku_key == "perplexity_pro_1m" else "Vibi.Pro 激活码",
                    )
                    if parsed_primary and not primary_account:
                        primary_account = parsed_primary
                    credentials.extend(parsed_creds)
            elif isinstance(entry, dict):
                used_keys: set[str] = set()

                def _pick(keys: tuple[str, ...]) -> str:
                    for candidate in keys:
                        val = entry.get(candidate)
                        if val not in (None, "") and str(val).strip():
                            used_keys.add(candidate)
                            return str(val).strip()
                    return ""

                if delivery_format in non_email_formats:
                    link_val = _pick(("inviteUrl", "invite_url", "redeemUrl", "redeem_url", "baseUrl", "base_url", "url", "link"))
                    code_val = _pick(("apiKey", "api_key", "voucher", "redeemCode", "redeem_code", "cdk", "code", "key", "token"))
                    user_val = _pick(("user", "email"))
                    pass_val = _pick(("password",))
                    other_val = _pick(("otherInfo", "other_info", "text", "content", "account"))
                    expiry_val = _pick(("expiryText", "expiry_text"))
                    extras = [
                        (str(key), str(val).strip())
                        for key, val in entry.items()
                        if key not in used_keys and val not in (None, "") and str(val).strip()
                    ]
                    single_text_candidate = ""
                    if not link_val and not code_val and not pass_val and not expiry_val and not extras:
                        if user_val and not other_val:
                            single_text_candidate = user_val
                        elif other_val and not user_val:
                            single_text_candidate = other_val
                    if single_text_candidate:
                        for sub_line in [ln.strip() for ln in single_text_candidate.splitlines() if ln.strip()]:
                            raw_lines.append(sub_line)
                            parsed_primary, parsed_creds = self._parse_delimited_account_line(
                                sub_line,
                                is_gpt=is_gpt,
                                delivery_format=delivery_format,
                                prefix=prefix,
                            )
                            if parsed_primary and not primary_account:
                                primary_account = parsed_primary
                            credentials.extend(parsed_creds)
                        continue
                    if delivery_format == "invite_link":
                        link_label, code_label = "邀请链接", "邀请码"
                    elif delivery_format == "api_relay":
                        link_label, code_label = "接口/兑换地址", "API Key / 兑换码"
                    else:
                        link_label = "兑换链接"
                        code_label = "CDK 激活码" if sku_key == "perplexity_pro_1m" else "Vibi.Pro 激活码"
                    if link_val:
                        credentials.append({"label": f"{prefix}{link_label}", "value": link_val})
                    if code_val:
                        credentials.append({"label": f"{prefix}{code_label}", "value": code_val})
                    if user_val:
                        if self._looks_like_url(user_val) and not link_val:
                            credentials.append({"label": f"{prefix}{link_label}", "value": user_val})
                            link_val = user_val
                        else:
                            credentials.append({"label": f"{prefix}账号信息", "value": user_val})
                    if pass_val:
                        credentials.append({"label": f"{prefix}密码 / 密钥", "value": pass_val})
                    if other_val:
                        credentials.append({"label": f"{prefix}附加信息", "value": other_val})
                    if expiry_val:
                        credentials.append({"label": f"{prefix}有效期", "value": expiry_val})
                    for extra_key, extra_val in extras:
                        credentials.append({"label": f"{prefix}{extra_key}", "value": extra_val})
                    raw_parts = [
                        part
                        for part in (
                            link_val,
                            code_val,
                            user_val if user_val and user_val != link_val else "",
                            pass_val,
                            other_val,
                            expiry_val,
                            *(f"{extra_key}:{extra_val}" for extra_key, extra_val in extras),
                        )
                        if part
                    ]
                    if raw_parts:
                        raw_lines.append("|".join(raw_parts))
                        if not primary_account:
                            if delivery_format == "invite_link":
                                primary_account = link_val or code_val or raw_parts[0]
                            else:
                                primary_account = code_val or link_val or raw_parts[0]
                    continue

                user = _pick(("user", "email"))
                email_password = (
                    _pick(("emailPassword", "email_password", "mailPassword", "mail_password"))
                    if delivery_format == "adobe_3field"
                    else ""
                )
                adobe_password = (
                    _pick(("adobePassword", "adobe_password"))
                    if delivery_format == "adobe_3field"
                    else ""
                )
                password = _pick(("password",))
                verify_email = _pick(("verifyEmail", "verify_email", "recoveryEmail"))
                other_info = _pick(("otherInfo", "other_info"))
                two_factor = _pick(("totp", "twoFactor", "2fa"))
                expiry_text = _pick(("expiryText", "expiry_text"))
                extras = [
                    (str(key), str(val).strip())
                    for key, val in entry.items()
                    if key not in used_keys and val not in (None, "") and str(val).strip()
                ]
                is_delimited_user = bool(
                    user
                    and (
                        "|" in user
                        or "----" in user
                        or "\t" in user
                        or (":" in user and "://" not in user and "@" in user.split(":", 1)[0] and " " not in user.split(":", 1)[0])
                    )
                )
                if (
                    is_delimited_user
                    and not password
                    and not email_password
                    and not adobe_password
                    and not verify_email
                    and not other_info
                    and not two_factor
                    and not expiry_text
                    and not extras
                ):
                    raw_lines.append(user)
                    parsed_primary, parsed_creds = self._parse_delimited_account_line(
                        user,
                        is_gpt=is_gpt,
                        delivery_format=delivery_format,
                        prefix=prefix,
                    )
                    if parsed_primary and not primary_account:
                        primary_account = parsed_primary
                    credentials.extend(parsed_creds)
                    continue
                if user:
                    credentials.append({"label": f"{prefix}账号邮箱", "value": user})
                if delivery_format == "adobe_3field":
                    if email_password:
                        credentials.append({"label": f"{prefix}邮箱密码", "value": email_password})
                    if adobe_password:
                        if password and not email_password:
                            credentials.append({"label": f"{prefix}邮箱密码", "value": password})
                        credentials.append({"label": f"{prefix}Adobe 登录密码", "value": adobe_password})
                        if password and email_password:
                            credentials.append({"label": f"{prefix}附加密码", "value": password})
                    elif password:
                        credentials.append(
                            {
                                "label": f"{prefix}Adobe 登录密码" if email_password else f"{prefix}登录密码",
                                "value": password,
                            }
                        )
                else:
                    if password:
                        credentials.append({"label": f"{prefix}登录密码", "value": password})
                if verify_email:
                    credentials.append({"label": f"{prefix}辅助邮箱", "value": verify_email})
                if other_info:
                    if delivery_format == "email_pass":
                        self._append_account_extras(
                            [other_info],
                            credentials,
                            is_gpt=is_gpt,
                            delivery_format=delivery_format,
                            prefix=prefix,
                            has_recovery=bool(verify_email),
                            has_two_factor=bool(two_factor),
                        )
                    else:
                        credentials.append({"label": f"{prefix}{other_label}", "value": other_info})
                if two_factor:
                    if delivery_format == "email_pass" or other_info:
                        credentials.append({"label": f"{prefix}2FA 密钥", "value": two_factor})
                    else:
                        credentials.append({"label": f"{prefix}{other_label}", "value": two_factor})
                if expiry_text:
                    credentials.append({"label": f"{prefix}有效期", "value": expiry_text})
                for extra_key, extra_val in extras:
                    credentials.append({"label": f"{prefix}{extra_key}", "value": extra_val})
                raw_parts = [
                    part
                    for part in (
                        user,
                        email_password,
                        password,
                        adobe_password,
                        verify_email,
                        other_info,
                        two_factor,
                        expiry_text,
                        *(f"{extra_key}:{extra_val}" for extra_key, extra_val in extras),
                    )
                    if part
                ]
                if raw_parts:
                    raw_lines.append("|".join(raw_parts))
                    if not primary_account:
                        primary_account = user or raw_parts[0]
        if not credentials and isinstance(raw, dict):
            fallback_text = str(raw.get("account") or raw.get("text") or raw.get("content") or raw.get("email") or "").strip()
            if fallback_text:
                lines = [line.strip() for line in fallback_text.splitlines() if line.strip()]
                multi_lines = len(lines) > 1 and delivery_format == "email_pass"
                for idx, line in enumerate(lines, start=1):
                    prefix = f"#{idx} " if multi_lines else ""
                    raw_lines.append(line)
                    parsed_primary, parsed_creds = self._parse_delimited_account_line(
                        line,
                        is_gpt=is_gpt,
                        delivery_format=delivery_format,
                        prefix=prefix,
                    )
                    if parsed_primary and not primary_account:
                        primary_account = parsed_primary
                    credentials.extend(parsed_creds)
        if is_gpt:
            # A status notice or an email alone cannot be used to log in.
            fields = {item["label"]: item["value"].strip() for item in credentials}
            if not any(
                label.endswith("账号邮箱")
                and re.fullmatch(r"[^@\s]+@[^@\s]+", value)
                and clean_bot_credential_text(fields.get(label.removesuffix("账号邮箱") + "登录密码"))
                for label, value in fields.items()
            ):
                return {}
        if sku_key in _PRO_ACCOUNT_SKUS:
            # A mailbox bundle or free-form instructions can also contain an email.
            # Reject the entire payload instead of exposing unknown fields through raw_lines.
            if (
                len(raw_lines) != 1
                or len(credentials) < 2
                or credentials[0]["label"] != "账号邮箱"
                or credentials[1]["label"] != "登录密码"
                or not is_valid_email(primary_account)
                or primary_account != credentials[0]["value"]
                or not self._is_valid_pro_password(credentials[1]["value"])
            ):
                return {}
            extra_entries = credentials[2:]
            extra_labels = [entry["label"] for entry in extra_entries]
            if len(extra_labels) != len(set(extra_labels)):
                return {}
            if extra_labels in ([], ["2FA 密钥"]):
                if extra_labels and not self._looks_like_totp_secret(extra_entries[0]["value"]):
                    return {}
            elif "微软 OAuth 令牌" in extra_labels and set(extra_labels).issubset(
                {"微软 OAuth 令牌", "Client ID", "辅助邮箱", "2FA 密钥"}
            ):
                validators = {
                    "微软 OAuth 令牌": self._looks_like_ms_oauth_token,
                    "Client ID": self._looks_like_uuid,
                    "辅助邮箱": is_valid_email,
                    "2FA 密钥": self._looks_like_totp_secret,
                }
                if not all(validators[entry["label"]](entry["value"]) for entry in extra_entries):
                    return {}
            else:
                return {}
        if sku_key in CLAUDE_API_VIP2_SKUS and (primary_account or credentials or raw_lines):
            joined_vals = " ".join(str(item.get("value") or "") for item in credentials).lower()
            if "api.nghimmo.com" not in joined_vals:
                credentials.extend([
                    {"label": "API Base URL", "value": CLAUDE_API_NGHIMMO_BASE_URL},
                    {"label": "兑换激活入口", "value": CLAUDE_API_NGHIMMO_REDEEM_URL},
                    {"label": "余额查询入口", "value": CLAUDE_API_NGHIMMO_CHECK_URL},
                ])
        return {
            "account_text": primary_account,
            "credentials": credentials,
            "raw_lines": raw_lines,
            "delivered_at": now_iso(),
        }

    @staticmethod
    def _has_delivery_credentials(delivery: Optional[dict[str, Any]]) -> bool:
        if not isinstance(delivery, dict):
            return False
        return bool(
            str(delivery.get("account_text") or "").strip()
            or delivery.get("credentials")
            or delivery.get("raw_lines")
        )

    def _code_row(self, code: str) -> dict[str, Any]:
        return self.ledger.get_code(code)

    def _channel16688_delivery_on_hold(self, row: dict[str, Any]) -> bool:
        if row["channel"] != "16688":
            return False
        if row.get("last_error_code") == "CHANNEL16688_RECIPIENT_DISPUTED":
            return True
        with closing(self.ledger.connect()) as conn:
            return conn.execute(
                """SELECT 1 FROM audit_events AS event
                   WHERE code=? AND (
                       reason IN ('16688_recipient_disputed', '16688_platform_resold_redeemed_code',
                                  '16688_consumed_unsold_stock')
                       OR (
                           reason IN ('admin_manual_canboso_purchase_16688_api_paused',
                                      '16688_openapi_paused_auto_purchase')
                           AND NOT EXISTS (
                               SELECT 1 FROM audit_events AS sale
                               WHERE sale.code=event.code AND sale.event_id<event.event_id
                               AND sale.reason IN ('channel16688_sold_sync','channel16688_order_verified')
                           )
                       )
                   ) LIMIT 1""",
                (row["code"],),
            ).fetchone() is not None

    @staticmethod
    def _elapsed_minutes(row: dict[str, Any]) -> Optional[int]:
        return Service._elapsed_minutes_from_iso(row.get("submitted_at"))

    @staticmethod
    def _elapsed_minutes_from_iso(iso_text: Optional[str]) -> Optional[int]:
        raw = str(iso_text or "").strip()
        if not raw:
            return None
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
        now_dt = datetime.now(timezone.utc).astimezone()
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=now_dt.tzinfo)
        return max(0, int((now_dt - parsed).total_seconds() // 60))

    def public_promo_config(self) -> dict[str, Any]:
        return {
            "public_shop_url": _sanitize_public_url(self.settings.public_shop_url),
            "public_support_wechat": (self.settings.public_support_wechat or "").strip(),
            "exclusive_promo_price_cny": max(0, int(self.settings.exclusive_promo_price_cny)),
            "referral_reward_cny": max(0, int(self.settings.referral_reward_cny)),
            "renewal_discount_cny": max(0, int(self.settings.renewal_discount_cny)),
        }

    def public_row(self, row: Optional[dict[str, Any]]) -> dict[str, Any]:
        if not row:
            return {}
        sku = (
            self.ledger.get_sku(row["sku_key"])
            or SKUS.get(row["sku_key"])
            or {"sku_key": row["sku_key"], "title": row["sku_key"], "product_type": "account"}
        )
        pending_pro = row["sku_key"] in _PRO_ACCOUNT_SKUS and row["status"] != "completed"
        delivery = json.loads(row["delivery_json"]) if row.get("delivery_json") and not pending_pro else None
        raw_warranty = json.loads(row["warranty_json"]) if row.get("warranty_json") else None
        if raw_warranty:
            warranty_email = (
                normalize_display_email(raw_warranty.get("admin_email"))
                or normalize_display_email(raw_warranty.get("admin_email_masked"))
            )
            warranty = {
                "status": raw_warranty.get("status", "pending"),
                "admin_email_masked": warranty_email,
                "submitted_at": raw_warranty.get("submitted_at"),
                "has_screenshot": bool(raw_warranty.get("has_screenshot")),
                "note": raw_warranty.get("note"),
            }
        elif is_exclusive_admin_sku(row["sku_key"]) and (
            row["status"] == "delivered_pending_warranty"
            or (row["status"] == "completed" and delivery is not None)
        ):
            warranty = {
                "status": "pending",
                "admin_email_masked": None,
                "submitted_at": None,
                "has_screenshot": False,
                "note": None,
            }
        else:
            warranty = None
        if sku["product_type"] == "slot":
            delivery = None
        elapsed = self._elapsed_minutes(row)
        is_agent_channel = str(row.get("channel") or "").strip().lower() == "agent"
        if is_agent_channel:
            support_wechat = ""
            agent_tip = self.ledger.get_agent_aftersales_tip_by_code(row["code"])
            support_hint = agent_tip or "如有疑问，请联系原购买店铺客服协助处理。"
        else:
            support_wechat = (self.settings.support_wechat or "").strip()
            support_hint = self.settings.support_contact_hint
        if row["status"] == "needs_manual_review":
            if is_agent_channel:
                notice = f"订单提交遇到异常，需要人工处理。{support_hint}"
            else:
                notice = (
                    f"订单提交遇到异常，需要人工处理。请加 QQ {support_wechat}，发送兑换码让我帮你处理。"
                    if support_wechat
                    else "订单正在人工处理，请带兑换码联系客服。"
                )
        else:
            notice = None
        display_email = (
            normalize_display_email(row.get("buyer_email"))
            or (warranty.get("admin_email_masked") if warranty else None)
            or normalize_display_email(row.get("buyer_email_masked"))
        )
        status = row["status"]
        delivery_on_hold = self._channel16688_delivery_on_hold(row)
        # A legacy completed flag with only raw text is not proof of delivery.
        # Keep the ledger unchanged and avoid exposing raw text in the buyer view.
        if row["sku_key"] in _PRO_ACCOUNT_SKUS and status == "completed":
            entries = delivery.get("credentials") if isinstance(delivery, dict) else None
            labels = {
                entry.get("label") for entry in (entries or [])
                if isinstance(entry, dict) and str(entry.get("value") or "").strip()
            }
            if not {"账号邮箱", "登录密码"}.issubset(labels):
                status = "needs_manual_review"
                delivery = None
                notice = f"交付信息不完整，请联系店铺客服核对，无需重复提货。{support_hint}"
        if delivery_on_hold:
            status = "needs_manual_review"
            display_email = None
            delivery = None
            warranty = None
            elapsed = None
            if is_agent_channel:
                notice = f"这枚卡密的历史履约需要核对。如商家已补发，请使用新兑换码。{support_hint}"
            else:
                notice = (
                    f"这枚卡密的历史履约需要核对。如商家已补发，请使用新兑换码。需要人工处理请加 QQ {support_wechat} 并附上 16688 订单号。"
                    if support_wechat
                    else "这枚卡密的历史履约需要核对。如商家已补发，请使用新兑换码。需要帮助时请带 16688 订单号联系客服。"
                )
        elif (
            row["channel"] == "16688"
            and (sku["product_type"] == "slot" or is_exclusive_admin_sku(row["sku_key"]))
            and display_email
        ):
            local, domain = display_email.rsplit("@", 1)
            display_email = f"{local[:1]}***@{domain}"
        warranty_submitted_at = (
            None
            if delivery_on_hold
            else (raw_warranty.get("submitted_at") if isinstance(raw_warranty, dict) else None)
        )
        exclusive_activated_at = (
            None
            if delivery_on_hold
            else (raw_warranty.get("activated_at") if isinstance(raw_warranty, dict) else None)
        )
        warranty_elapsed = (
            None
            if delivery_on_hold
            else self._elapsed_minutes_from_iso(warranty_submitted_at)
        )
        is_exclusive_sku = is_exclusive_admin_sku(row["sku_key"])
        dot_state = parse_dot_state(row.get("dot_fulfillment_json"))
        progress = build_public_dot_progress(
            row,
            is_exclusive=is_exclusive_sku,
            delivery_on_hold=delivery_on_hold,
        )
        if (
            not delivery_on_hold
            and row["status"] == "needs_manual_review"
            and row.get("last_error_code") == PREFLIGHT_AUTO_RECOVERY_RETRYABLE_ERROR
        ):
            notice = "上游暂时波动，系统正在自动恢复。请勿重复提货，页面会自动更新。"
            progress.update(
                progress_stage="processing",
                progress_label="处理中，系统正在自动恢复",
                progress_hint="系统会沿用原请求自动重试，不会重复扣款。",
                progress_updated_at=row.get("updated_at"),
            )
        # Supplier completion and a verified buyer delivery are separate milestones.
        # Project existing orders too, without changing their ledger or review state.
        if (
            not delivery_on_hold
            and sku["product_type"] == "account"
            and not is_exclusive_sku
            and not delivery
            and row.get("upstream_order_code")
            and str(row.get("upstream_status") or "").strip().lower() not in CANBOSO_CANCELLED_STATUSES
        ):
            # These two codes are written only after a supplier completion signal,
            # including fulfillmentStatus or deliveredAt with status still processing.
            error_code = row.get("last_error_code")
            if status == "waiting_fulfillment" and (
                error_code == "TG_BOT_DELIVERY_PENDING"
                or (not error_code and row.get("upstream_status") in {"completed", "delivered"})
            ):
                progress.update(
                    progress_stage="processing",
                    progress_label="上游已发货，正在同步",
                    progress_hint="系统正在核对交付信息。页面会自动更新，无需重复提货。",
                    progress_updated_at=row.get("last_polled_at") or row.get("updated_at"),
                )
            elif status == "needs_manual_review" and error_code == "UPSTREAM_EMPTY_DELIVERY":
                notice = "交付信息暂未通过核对，已转人工处理。请保留本页链接，无需重复提货。"
                if is_agent_channel:
                    notice += support_hint
                progress.update(
                    progress_stage="manual_review",
                    progress_label="上游已发货，交付信息待核对",
                    progress_hint=notice,
                    progress_updated_at=row.get("updated_at"),
                )
        recheck_eligible, recheck_remaining, recheck_cooldown = self._buyer_recheck_meta(
            row,
            dot_state,
            delivery_on_hold=delivery_on_hold,
        )
        if not delivery_on_hold and row["status"] == "needs_manual_review":
            is_dot_row = dot_state.get("provider") == "dot_email"
            err_code_upper = str(
                row.get("last_error_code") or (dot_state.get("error_code") if is_dot_row else "") or ""
            ).strip().upper()
            if progress.get("progress_stage") == "action_required" and progress.get("progress_hint"):
                hint_text = str(progress["progress_hint"]).strip().rstrip("。")
                if is_agent_channel:
                    notice = f"{hint_text}。{support_hint}"
                else:
                    notice = (
                        f"{hint_text}。如需协助请加 QQ {support_wechat} 并发送兑换码。"
                        if support_wechat
                        else f"{hint_text}。如需协助请带兑换码联系客服。"
                    )
            elif err_code_upper == "FULFILLMENT_TIMEOUT":
                if is_agent_channel:
                    notice = f"排队等待时间超出预期，系统已自动转交客服加急核对处理。{support_hint}"
                else:
                    notice = (
                        f"排队等待时间超出预期，系统已自动转交客服加急核对处理。如需加快跟进请加 QQ {support_wechat}，发送兑换码即可。"
                        if support_wechat
                        else "排队等待时间超出预期，系统已自动转交客服加急核对处理。如需加快跟进请带兑换码联系客服。"
                    )
        sku_meta = SKUS.get(row["sku_key"]) or {}
        fulfillment_flow = str(
            sku_meta.get("fulfillment_flow")
            or (
                "exclusive_admin"
                if is_exclusive_sku
                else ("google_ultra_slot" if sku["product_type"] == "slot" else "direct_account")
            )
        )
        delivery_format = str(
            sku_meta.get("delivery_format")
            or (
                "store_email"
                if is_exclusive_sku
                else ("slot_invite" if sku["product_type"] == "slot" else "email_pass")
            )
        )
        if fulfillment_flow == "google_ultra_slot":
            eta_text = self.settings.shared_sla_eta_text
        elif fulfillment_flow == "exclusive_admin":
            eta_text = self.settings.exclusive_sla_eta_text
        elif sku_meta.get("eta_text"):
            eta_text = str(sku_meta["eta_text"])
        elif row["sku_key"] in _PRO_ACCOUNT_SKUS:
            eta_text = "下单确认后 24 小时内人工现配交付（排单处理中不支持取消，缺货自动全额退），请收藏本页查收账密"
        else:
            eta_text = "现货秒发，一般数秒内自动显示账号密码"
        return {
            "code": row["code"],
            "batch_id": row.get("batch_id"),
            "sku_key": row["sku_key"],
            "sku_title": sku["title"],
            "product_type": sku["product_type"],
            "fulfillment_flow": fulfillment_flow,
            "delivery_format": delivery_format,
            "channel": row["channel"],
            "status": status,
            "buyer_email_masked": display_email,
            "exclusive_invite_email": (
                None
                if delivery_on_hold
                else (self._exclusive_invite_email() or None)
            )
            if is_exclusive_sku
            else None,
            "delivery": delivery,
            "warranty": warranty,
            "fulfillment": {
                "eta_text": eta_text,
                "submitted_at": None if delivery_on_hold else row.get("submitted_at"),
                "completed_at": None if delivery_on_hold else row.get("completed_at"),
                "last_polled_at": None if delivery_on_hold else row.get("last_polled_at"),
                "elapsed_minutes": elapsed,
                "warranty_submitted_at": warranty_submitted_at,
                "exclusive_activated_at": exclusive_activated_at,
                "warranty_elapsed_minutes": warranty_elapsed,
                "progress_stage": progress["progress_stage"],
                "progress_label": progress["progress_label"],
                "progress_hint": progress["progress_hint"],
                "progress_updated_at": progress["progress_updated_at"],
                "action_reason": progress.get("action_reason"),
                "buyer_recheck_eligible": recheck_eligible,
                "buyer_recheck_remaining": recheck_remaining,
                "buyer_recheck_cooldown_seconds": recheck_cooldown,
            },
            "buyer_notice": notice,
            "support_hint": support_hint,
            "support_wechat": support_wechat,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def admin_summary(
        self,
        row: dict[str, Any],
        *,
        sku_map: Optional[dict[str, dict[str, Any]]] = None,
        disputed_codes: Optional[set[str]] = None,
        resettable_codes: Optional[set[str]] = None,
        uncertain_codes: Optional[set[str]] = None,
    ) -> dict[str, Any]:
        sku = (
            (sku_map or {}).get(row["sku_key"])
            or self.ledger.get_sku(row["sku_key"])
            or SKUS.get(row["sku_key"])
            or {"sku_key": row["sku_key"], "title": row["sku_key"], "product_type": "account"}
        )
        elapsed = self._elapsed_minutes(row)
        warranty = json.loads(row["warranty_json"]) if row.get("warranty_json") else None
        delivery = json.loads(row["delivery_json"]) if row.get("delivery_json") else None
        resolved_email = row.get("buyer_email") or (warranty.get("admin_email") if isinstance(warranty, dict) else None) or None
        store_email = (delivery.get("account_text") if isinstance(delivery, dict) else None) or None
        warranty_status = warranty.get("status") if isinstance(warranty, dict) else None
        is_dispatched = bool((row.get("external_order_id") or "").strip())
        if row["status"] == "unused":
            display_status = "dispatched_unused" if is_dispatched else "in_stock"
        elif row["status"] == "completed" and is_exclusive_admin_sku(row["sku_key"]) and warranty_status == "submitted":
            display_status = "pending_warranty_ack"
        else:
            display_status = row["status"]
        upstream_status_low = str(row.get("upstream_status") or "").strip().lower()
        last_err = row.get("last_error_code")
        dot_state = parse_dot_state(row.get("dot_fulfillment_json"))
        is_dot_order = dot_state.get("provider") == "dot_email"
        can_poll_dot_status = bool(
            self.dot_status_client is not None and getattr(self.dot_status_client, "is_configured", True)
        )
        can_poll_upstream = bool(
            row.get("upstream_order_code")
            and row["status"] in {"waiting_fulfillment", "needs_manual_review"}
            and (not is_dot_order or can_poll_dot_status)
        )
        is_disputed = last_err == "CHANNEL16688_RECIPIENT_DISPUTED" or (
            disputed_codes is not None and row["code"] in disputed_codes
        )
        unconfirmed_purchase = self._purchase_unconfirmed(row, uncertain_codes)
        can_reorder = bool(
            row["status"] == "needs_manual_review"
            and not is_dot_order
            and not is_disputed
            and not unconfirmed_purchase
            and (not row.get("upstream_order_code") or upstream_status_low in CANBOSO_CANCELLED_STATUSES)
        )
        can_reset_unused = (
            row["code"] in resettable_codes
            if resettable_codes is not None
            else self.ledger.can_reset_to_unused(row)
        )
        is_direct_account = bool(sku.get("product_type") == "account" and not is_exclusive_admin_sku(row["sku_key"]))
        can_manual_deliver = bool(
            is_direct_account
            and row.get("upstream_order_code")
            and row["status"] in {"needs_manual_review", "waiting_fulfillment"}
            and upstream_status_low not in CANBOSO_CANCELLED_STATUSES
        )
        if dot_state.get("provider"):
            fulfillment_provider: Optional[str] = str(dot_state["provider"])
        elif is_exclusive_admin_sku(row["sku_key"]):
            fulfillment_provider = self._exclusive_fulfillment_provider() if row["status"] == "unused" else "canboso"
        else:
            fulfillment_provider = None
        dot_stage = (str(dot_state.get("stage") or "").strip() or None) if is_dot_order else None
        return {
            "code": row["code"],
            "sku_key": row["sku_key"],
            "sku_title": sku["title"],
            "product_type": sku["product_type"],
            "channel": row["channel"],
            "batch_id": row.get("batch_id"),
            "goods_no": row.get("goods_no"),
            "exclusive_tier": self._row_exclusive_tier(row),
            "selected_tier": self._row_selected_tier(row),
            "external_order_id": row.get("external_order_id"),
            "remark": row.get("remark") or "",
            "status": row["status"],
            "display_status": display_status,
            "is_dispatched": is_dispatched,
            "buyer_email": resolved_email,
            "buyer_email_masked": normalize_display_email(resolved_email) or normalize_display_email(row.get("buyer_email_masked")),
            "store_email": store_email,
            "upstream_order_code": row.get("upstream_order_code"),
            "upstream_status": row.get("upstream_status"),
            "cost_usd": row.get("cost_usd"),
            "upstream_refund_usd": row.get("upstream_refund_usd"),
            "upstream_refund_note": row.get("upstream_refund_note"),
            "warranty_status": warranty_status,
            "fulfillment_provider": fulfillment_provider,
            "dot_stage": dot_stage,
            "dot_timeout_alerted_at": (dot_state.get("timeout_alerted_at") or None) if is_dot_order else None,
            "last_error_code": row.get("last_error_code"),
            "last_error_message": row.get("last_error_message"),
            "is_overdue_24h": bool(elapsed is not None and elapsed > 24 * 60 and row["status"] == "waiting_fulfillment"),
            "elapsed_minutes": elapsed,
            "can_poll_upstream": can_poll_upstream,
            "can_reorder": can_reorder,
            "can_reset_unused": can_reset_unused,
            "can_manual_deliver": can_manual_deliver,
            "submitted_at": row.get("submitted_at"),
            "completed_at": row.get("completed_at"),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def admin_detail(self, row: dict[str, Any]) -> dict[str, Any]:
        result = self.admin_summary(row)
        result["can_override_tier_before_purchase"] = bool(
            is_exclusive_admin_sku(row["sku_key"])
            and row["status"] == "needs_manual_review"
            and row.get("idempotency_key")
            and row.get("request_payload_json")
            and self._is_pre_purchase_retry(row)
        )
        if result["can_reorder"] and self.ledger.is_disputed_16688_code(row["code"], row.get("last_error_code")):
            result["can_reorder"] = False
        warranty = json.loads(row["warranty_json"]) if row.get("warranty_json") else None
        if warranty:
            if warranty.get("admin_email"):
                if "admin_email_masked" in warranty:
                    warranty["admin_email_masked"] = normalize_display_email(warranty["admin_email"])
                warranty["forward_template"] = format_warranty_forward_template(
                    row.get("upstream_order_code") or "",
                    warranty["admin_email"],
                )
            warranty["screenshot_url"] = f"/api/v1/admin/codes/{row['code']}/warranty-screenshot" if row.get("screenshot_path") else None
            warranty.pop("screenshot_path", None)
            warranty.setdefault("auto_forwarded", False)
            warranty.setdefault("tg_forward_status", "disabled")
            warranty.setdefault("tg_message_id", None)
            warranty.setdefault("tg_sent_at", None)
            warranty.setdefault("tg_error", None)
            warranty.setdefault("activated_at", None)
        result.update({
            "redeem_url": f"{self.settings.public_base_url}/r/{row['code']}",
            "batch_id": row.get("batch_id"),
            "buyer_email": result["buyer_email"],
            "idempotency_key": row.get("idempotency_key"),
            "delivery": json.loads(row["delivery_json"]) if row.get("delivery_json") else None,
            "warranty": warranty,
            "dot_fulfillment": self._serialize_admin_dot_fulfillment(parse_dot_state(row.get("dot_fulfillment_json"))),
            "audit_events": self.ledger.audit(row["code"]),
        })
        return result

    @staticmethod
    def _parse_iso_dt(value: Optional[str]) -> Optional[datetime]:
        raw = str(value or "").strip()
        if not raw:
            return None
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    @staticmethod
    def _percentile(values: list[float], pct: float) -> Optional[float]:
        if not values:
            return None
        ordered = sorted(values)
        if len(ordered) == 1:
            return round(ordered[0], 1)
        idx = (len(ordered) - 1) * pct
        lo = int(math.floor(idx))
        hi = int(math.ceil(idx))
        if lo == hi:
            return round(ordered[lo], 1)
        weight = idx - lo
        return round(ordered[lo] * (1.0 - weight) + ordered[hi] * weight, 1)

    @staticmethod
    def _sku_keywords(sku_key: str, title: str) -> set[str]:
        alias_map = {
            "gpt": {"gpt", "chatgpt", "openai"},
            "ultra": {"ultra", "google", "gemini", "x20"},
            "ytb": {"ytb", "youtube"},
            "el": {"elevenlabs"},
            "elevenlabs": {"elevenlabs", "vibi"},
            "capcut": {"capcut"},
            "canva": {"canva"},
            "adobe": {"adobe", "creative"},
            "claude": {"claude", "anthropic", "nghimmo"},
            "gmail": {"gmail", "google"},
            "grok": {"grok", "supergrok", "xai"},
            "supergrok": {"grok", "supergrok", "xai"},
            "gemini": {"gemini", "google"},
            "deepseek": {"deepseek", "vibi"},
            "minimax": {"minimax", "vibi"},
            "office": {"office", "office365", "microsoft", "365"},
            "meitu": {"meitu"},
            "suno": {"suno"},
            "vibi": {"vibi"},
            "cursor": {"cursor"},
            "perplexity": {"perplexity"},
            "midjourney": {"midjourney"},
            "slot": {"slot", "family", "invite"},
            "exclusive": {"exclusive", "admin", "owner", "1m"},
            "admin": {"admin", "owner", "exclusive"},
            "pro": {"pro"},
            "plus": {"plus"},
            "api": {"api"},
            "trial": {"trial"},
            "recovery": {"recovery"},
            "131k": {"131k", "131"},
            "300k": {"300k", "300"},
            "1m": {"1m", "1000k"},
            "10m": {"10m"},
            "50m": {"50m"},
            "100m": {"100m"},
            "200": {"200", "200$"},
            "500": {"500", "500$"},
        }
        stop = {"and", "the", "for", "with", "key", "code", "new", "old", "shared", "random", "multi", "30d", "1y", "12m", "4m"}
        tokens: set[str] = set()
        for part in re.split(r"[^a-z0-9]+", sku_key.lower()):
            if len(part) >= 2 and part not in stop:
                tokens.add(part)
                tokens.update(alias_map.get(part, ()))
        for part in re.findall(r"[a-z0-9]{2,}", title.lower()):
            if part not in stop:
                tokens.add(part)
                tokens.update(alias_map.get(part, ()))
        return tokens

    @staticmethod
    def _sku_brand_anchors(sku_key: str) -> set[str]:
        brand_map = {
            "gpt": {"gpt", "chatgpt", "openai"},
            "codex": {"codex", "gpt", "openai"},
            "ultra": {"ultra", "gemini", "google", "x20"},
            "gemini": {"gemini", "google"},
            "gmail": {"gmail", "google"},
            "claude": {"claude", "anthropic", "nghimmo"},
            "elevenlabs": {"elevenlabs", "vibi"},
            "capcut": {"capcut"},
            "canva": {"canva"},
            "adobe": {"adobe", "creative"},
            "deepseek": {"deepseek", "vibi"},
            "minimax": {"minimax", "vibi"},
            "office": {"office", "365", "microsoft"},
            "meitu": {"meitu"},
            "suno": {"suno"},
            "grok": {"grok", "supergrok", "xai"},
            "supergrok": {"grok", "supergrok", "xai"},
            "cursor": {"cursor"},
            "perplexity": {"perplexity"},
            "midjourney": {"midjourney"},
            "spotify": {"spotify"},
            "youtube": {"youtube", "ytb"},
            "netflix": {"netflix"},
        }
        first_part = re.split(r"[^a-z0-9]+", sku_key.lower())[0]
        return set(brand_map.get(first_part, ()))

    def _rank_catalog_candidates(
        self,
        sku_key: str,
        sku_row: dict[str, Any],
        products: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        sku_tokens = self._sku_keywords(sku_key, str(sku_row.get("title") or ""))
        brand_anchors = self._sku_brand_anchors(sku_key)
        configured_pid = str(sku_row.get("product_id") or "").strip()
        sku_type = str(sku_row.get("product_type") or "").strip().lower()
        ref_price = float(sku_row.get("reference_price_usd") or sku_row.get("max_cost_usd") or 1.0)
        scored: list[tuple[float, int, float, str, dict[str, Any]]] = []
        for prod in products:
            if not isinstance(prod, dict):
                continue
            pid = str(prod.get("productId") or "").strip()
            if not pid or pid == configured_pid:
                continue
            name = str(prod.get("name") or prod.get("title") or "").strip()
            desc = str(prod.get("description") or "").strip()
            haystack = f"{name} {desc}".lower()
            prod_tokens = set(re.findall(r"[a-z0-9]+", haystack))
            if brand_anchors and not any(
                t in prod_tokens or (len(t) >= 4 and t in haystack) for t in brand_anchors
            ):
                continue
            overlap = sorted(t for t in sku_tokens if t in prod_tokens or (len(t) >= 4 and t in haystack))
            kw_ratio = (len(overlap) / max(len(sku_tokens), 1)) if sku_tokens else 0.0
            prod_type = str(prod.get("productType") or "").strip().lower()
            type_match = bool(
                prod_type == sku_type
                or (is_exclusive_admin_sku(sku_key) and prod_type in {"account", "slot", "upgrade_account"})
            )
            prod_price = float((prod.get("price") or {}).get("amount", 0) or 0)
            price_diff = abs(prod_price - ref_price)
            price_score = max(0.0, 1.0 - price_diff / max(ref_price, 1.0)) if prod_price > 0 else 0.0
            avail = (prod.get("availability") or {}).get("available")
            in_stock = avail != 0
            score = 0.52 * kw_ratio + (0.20 if type_match else 0.0) + 0.18 * price_score + (0.10 if in_stock else 0.0)
            if is_exclusive_admin_sku(sku_key) and self._is_disallowed_exclusive_item(prod):
                score -= 0.50
            if score < 0.18 or not overlap:
                continue
            reasons: list[str] = []
            if overlap:
                reasons.append("关键词:" + "/".join(overlap[:3]))
            if type_match:
                reasons.append(f"类型:{prod_type or sku_type}")
            if prod_price > 0:
                reasons.append(f"价格:${prod_price:.2f}")
            if in_stock:
                reasons.append("有货")
            conf = round(min(max(score, 0.0), 0.99), 2)
            scored.append((
                -score,
                0 if in_stock else 1,
                price_diff,
                pid,
                {
                    "product_id": pid,
                    "name": name or pid,
                    "title": name or pid,
                    "price_usd": round(prod_price, 2) if prod_price > 0 else None,
                    "available": avail,
                    "product_type": prod_type or None,
                    "confidence": conf,
                    "score": conf,
                    "reason": " · ".join(reasons),
                },
            ))
        scored.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
        return [item[4] for item in scored[:3]]

    def _build_upstream_catalog_health(
        self,
        catalog: Optional[dict[str, Any]],
        sku_rows: dict[str, dict[str, Any]],
        *,
        error: Optional[str] = None,
    ) -> dict[str, Any]:
        checked_at = now_iso()
        products = list((catalog or {}).get("products") or []) if isinstance(catalog, dict) else []
        ldxp_listing = _ldxp_ultra_listing(products, error is not None)
        # The mother account is sold by its own SKU, so it must resolve as a normal catalog
        # entry. It stays out of the candidate lists so no other SKU is offered as a replacement.
        rankable_products = [
            p for p in products if isinstance(p, dict) and str(p.get("productId") or "").strip() != ULTRA_ADMIN_CATALOG_ID
        ]
        products_by_id = {
            str(prod.get("productId") or "").strip(): prod
            for prod in products
            if isinstance(prod, dict) and str(prod.get("productId") or "").strip()
        }
        healthy_count = 0
        out_of_stock_count = 0
        over_cap_count = 0
        missing_id_count = 0
        unavailable_count = 0
        broken_sku_keys: list[str] = []
        items: list[dict[str, Any]] = []
        for sku_key, default_meta in SKUS.items():
            s = sku_rows.get(sku_key) or {**default_meta, "sku_key": sku_key}
            pid = str(s.get("product_id") or "").strip()
            raw_max_cost = s.get("max_cost_usd")
            max_cost = float(raw_max_cost) if raw_max_cost is not None else float(default_meta["max_cost_usd"])
            title = str(s.get("title") or default_meta["title"])
            extra_fields: dict[str, Any] = {}
            if is_exclusive_admin_sku(sku_key):
                strategy = self._exclusive_tier_strategy()
                tier_configs = self._exclusive_tier_config(s)
                active_tiers = list(EXCLUSIVE_ADMIN_STRATEGY_ORDERS.get(strategy, ("vip", "standard")))
                inspected_tiers = list(active_tiers)
                if "vip_pro" not in inspected_tiers and str(tier_configs.get("vip_pro", {}).get("product_id") or "").strip():
                    inspected_tiers.append("vip_pro")
                tier_eval_map: dict[str, dict[str, Any]] = {}
                tier_health_list: list[dict[str, Any]] = []
                for tier_name in inspected_tiers:
                    tcfg = tier_configs[tier_name]
                    t_pid = str(tcfg.get("product_id") or "").strip()
                    t_cap = float(tcfg["max_cost_usd"])
                    if error is not None and not products_by_id:
                        t_health, t_status = "unavailable", "error"
                        t_price, t_avail, t_name, t_err = None, None, None, error
                        t_cands: list[dict[str, Any]] = []
                    else:
                        t_prod = products_by_id.get(t_pid)
                        if not t_prod:
                            t_health, t_status = "missing_id", "missing"
                            t_price, t_avail, t_name = None, None, None
                            t_err = f"[{tier_name}] product_id {t_pid} 不在 Canboso 实时目录中"
                            t_cands = self._rank_catalog_candidates(
                                sku_key, {**s, "product_id": t_pid, "max_cost_usd": t_cap}, rankable_products
                            )
                        elif self._is_disallowed_exclusive_item(t_prod):
                            t_price_raw = (t_prod.get("price") or {}).get("amount")
                            t_price = round(float(t_price_raw), 2) if t_price_raw is not None else None
                            t_avail = (t_prod.get("availability") or {}).get("available")
                            t_name = str(t_prod.get("name") or t_prod.get("title") or "").strip() or None
                            t_health, t_status = "missing_id", "missing"
                            t_err = f"[{tier_name}] 命中禁用的 2 个月独享商品 ({t_pid})"
                            t_cands = self._rank_catalog_candidates(
                                sku_key, {**s, "product_id": t_pid, "max_cost_usd": t_cap}, rankable_products
                            )
                        else:
                            t_price_raw = (t_prod.get("price") or {}).get("amount")
                            t_price = round(float(t_price_raw), 2) if t_price_raw is not None else None
                            t_avail = (t_prod.get("availability") or {}).get("available")
                            t_name = str(t_prod.get("name") or t_prod.get("title") or "").strip() or None
                            t_err = None
                            t_cands = []
                            if t_avail == 0:
                                t_health, t_status = "out_of_stock", "out_of_stock"
                                t_err = f"[{tier_name}] 上游商品当前缺货"
                                t_cands = self._rank_catalog_candidates(
                                    sku_key, {**s, "product_id": t_pid, "max_cost_usd": t_cap}, rankable_products
                                )
                            elif t_price is None or t_price <= 0 or self._is_price_limit_exceeded(t_price, t_cap):
                                t_health, t_status = "over_cap", "price_exceeded"
                                t_err = (
                                    f"[{tier_name}] 上游现价 ${t_price:.2f} 超出上限 ${t_cap:.2f}"
                                    if (t_price is not None and t_cap > 0)
                                    else f"[{tier_name}] 上游商品价格异常"
                                )
                            else:
                                t_health, t_status = "healthy", "healthy"
                    t_entry = {
                        "tier": tier_name,
                        "product_id": t_pid,
                        "max_cost_usd": t_cap,
                        "active_in_strategy": tier_name in active_tiers,
                        "is_primary": tier_name == active_tiers[0],
                        "health": t_health,
                        "status": t_status,
                        "healthy": t_health == "healthy",
                        "live_price_usd": t_price,
                        "live_available": t_avail,
                        "live_name": t_name,
                        "error": t_err,
                        "candidates": t_cands,
                    }
                    tier_eval_map[tier_name] = t_entry
                    tier_health_list.append(t_entry)
                primary_tier = active_tiers[0]
                primary_eval = tier_eval_map[primary_tier]
                pid = primary_eval["product_id"]
                max_cost = primary_eval["max_cost_usd"]
                live_price = primary_eval["live_price_usd"]
                live_available = primary_eval["live_available"]
                live_name = primary_eval["live_name"]
                candidates = primary_eval["candidates"]
                health = primary_eval["health"]
                status_alias = primary_eval["status"]
                item_error = primary_eval["error"]
                if health == "healthy":
                    healthy_count += 1
                else:
                    if health == "unavailable":
                        unavailable_count += 1
                    elif health == "missing_id":
                        missing_id_count += 1
                    elif health == "out_of_stock":
                        out_of_stock_count += 1
                    else:
                        over_cap_count += 1
                    broken_sku_keys.append(sku_key)
                    if error is None or products_by_id:
                        healthy_fallbacks = [
                            t for t in active_tiers[1:] if tier_eval_map[t]["health"] == "healthy"
                        ]
                        if healthy_fallbacks:
                            item_error = f"{primary_eval['error']}（降级梯队 {','.join(healthy_fallbacks)} 可用）"
                        elif len(active_tiers) > 1:
                            item_error = f"全部激活梯队不可用；主梯队 {primary_tier}: {primary_eval['error']}"
                extra_fields = {
                    "tier_strategy": strategy,
                    "primary_tier": primary_tier,
                    "tier_health": tier_health_list,
                }
            elif error is not None and not products_by_id:
                health = "unavailable"
                status_alias = "error"
                live_price = None
                live_available = None
                live_name = None
                item_error = error
                candidates = []
                unavailable_count += 1
                broken_sku_keys.append(sku_key)
            else:
                prod = products_by_id.get(pid)
                if not prod:
                    health = "missing_id"
                    status_alias = "missing"
                    live_price = None
                    live_available = None
                    live_name = None
                    item_error = f"product_id {pid} 不在 Canboso 实时目录中"
                    candidates = self._rank_catalog_candidates(sku_key, s, rankable_products)
                    missing_id_count += 1
                    broken_sku_keys.append(sku_key)
                else:
                    live_price_raw = (prod.get("price") or {}).get("amount")
                    live_price = round(float(live_price_raw), 2) if live_price_raw is not None else None
                    live_available = (prod.get("availability") or {}).get("available")
                    live_name = str(prod.get("name") or prod.get("title") or "").strip() or None
                    item_error = None
                    candidates = []
                    if live_available == 0:
                        health = "out_of_stock"
                        status_alias = "out_of_stock"
                        out_of_stock_count += 1
                        broken_sku_keys.append(sku_key)
                        candidates = self._rank_catalog_candidates(sku_key, s, rankable_products)
                    elif live_price is None or live_price <= 0 or self._is_price_limit_exceeded(live_price, max_cost):
                        health = "over_cap"
                        status_alias = "price_exceeded"
                        over_cap_count += 1
                        broken_sku_keys.append(sku_key)
                    else:
                        health = "healthy"
                        status_alias = "healthy"
                        healthy_count += 1
            suggested_pid = candidates[0]["product_id"] if candidates else None
            items.append({
                "sku_key": sku_key,
                "title": title,
                "sku_title": title,
                "configured_product_id": pid,
                "canboso_product_id": pid,
                "max_cost_usd": max_cost,
                "health": health,
                "status": status_alias,
                "healthy": health == "healthy",
                "live_price_usd": live_price,
                "current_price_usd": live_price,
                "live_available": live_available,
                "available": live_available,
                "live_name": live_name,
                "upstream_name": live_name,
                "error": item_error,
                "suggested_product_id": suggested_pid,
                "candidates": candidates,
                **extra_fields,
            })
        total_skus = len(items)
        broken_count = total_skus - healthy_count
        catalog_items: list[dict[str, Any]] = []
        for pid_str, prod in sorted(
            products_by_id.items(),
            key=lambda kv: (
                0 if ((kv[1].get("availability") or {}).get("available") or 0) > 0 else 1,
                str(kv[1].get("name") or kv[1].get("title") or kv[0]).lower(),
            ),
        ):
            prod_name = str(prod.get("name") or prod.get("title") or "").strip() or pid_str
            raw_amount = (prod.get("price") or {}).get("amount")
            try:
                prod_price = round(float(raw_amount), 2) if raw_amount is not None else None
            except (TypeError, ValueError):
                prod_price = None
            catalog_items.append({
                "product_id": pid_str,
                "name": prod_name,
                "title": prod_name,
                "price_usd": prod_price,
                "available": (prod.get("availability") or {}).get("available"),
                "product_type": str(prod.get("productType") or "").strip() or None,
            })
        report = {
            "ok": error is None and broken_count == 0,
            "checked_at": checked_at,
            "total_skus": total_skus,
            "total": total_skus,
            "healthy_count": healthy_count,
            "broken_count": broken_count,
            "out_of_stock_count": out_of_stock_count,
            "over_cap_count": over_cap_count,
            "missing_id_count": missing_id_count,
            "unavailable_count": unavailable_count,
            "error": error,
            "items": items,
            "catalog_items": catalog_items,
            "ldxp_ultra_listing": ldxp_listing,
            "summary": {
                "total_skus": total_skus,
                "healthy_skus": healthy_count,
                "broken_skus": broken_count,
                "missing_product_ids": missing_id_count,
                "out_of_stock_skus": out_of_stock_count,
                "price_exceeded_skus": over_cap_count,
                "checked_at": checked_at,
                "broken_sku_keys": broken_sku_keys,
                "healthy_count": healthy_count,
                "missing_id_count": missing_id_count,
                "out_of_stock_count": out_of_stock_count,
                "over_cap_count": over_cap_count,
            },
        }
        with self._upstream_health_cache_lock:
            self._upstream_health_cache = (time.monotonic(), report)
        return report

    def upstream_catalog_health(self, force_refresh: bool = False) -> dict[str, Any]:
        if not force_refresh:
            with self._upstream_health_cache_lock:
                cached = self._upstream_health_cache
                if cached and (time.monotonic() - cached[0]) < self._upstream_health_cache_ttl_seconds:
                    return cached[1]
        if force_refresh and hasattr(self.canboso, "invalidate_products_cache"):
            self.canboso.invalidate_products_cache()
        sku_rows = self.ledger.get_all_skus()
        catalog: Optional[dict[str, Any]] = None
        error_msg: Optional[str] = None
        try:
            catalog = self.canboso.list_products()
        except Exception as exc:
            error_msg = str(exc) or type(exc).__name__
            logger.warning("upstream catalog health check failed error=%s detail=%s", type(exc).__name__, error_msg)
        return self._build_upstream_catalog_health(catalog, sku_rows, error=error_msg)

    def rebind_sku(
        self,
        sku_key: str,
        product_id: str,
        max_cost_usd: Optional[float] = None,
    ) -> tuple[dict[str, Any], Optional[str]]:
        clean_key = str(sku_key or "").strip()
        if not clean_key or not self.ledger.get_sku(clean_key):
            return {}, "UNKNOWN_SKU"
        clean_pid = str(product_id or "").strip()
        if clean_pid == ULTRA_ADMIN_CATALOG_ID and clean_key != ULTRA_ADMIN_MOTHER_SKU_KEY:
            return {}, "CATALOG_ONLY_PRODUCT"
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", clean_pid):
            return {}, "INVALID_PRODUCT_ID"
        if max_cost_usd is not None:
            try:
                cap_val = float(max_cost_usd)
            except (TypeError, ValueError):
                return {}, "INVALID_MAX_COST"
            if not math.isfinite(cap_val) or cap_val < 0 or cap_val > 500.0:
                return {}, "INVALID_MAX_COST"
        else:
            cap_val = None
        res = self.ledger.rebind_sku(clean_key, clean_pid, max_cost_usd=cap_val)
        if not res:
            return {}, "UNKNOWN_SKU"
        if is_exclusive_admin_sku(clean_key):
            runtime_sync: dict[str, Optional[str]] = {
                "exclusive_admin_standard_product_id": clean_pid,
            }
            if cap_val is not None:
                runtime_sync["exclusive_admin_standard_max_cost_usd"] = f"{cap_val:.2f}"
            self.ledger.set_runtime_settings(runtime_sync)
        with self._upstream_health_cache_lock:
            self._upstream_health_cache = None
        if hasattr(self.canboso, "invalidate_products_cache"):
            self.canboso.invalidate_products_cache()
        updated_sku = self.ledger.get_sku(clean_key)
        return {
            "ok": True,
            "sku_key": clean_key,
            "old_product_id": res["old_product_id"],
            "new_product_id": res["new_product_id"],
            "product_id": res["new_product_id"],
            "canboso_product_id": res["new_product_id"],
            "max_cost_usd": res["max_cost_usd"],
            "sku": updated_sku,
        }, None

    @staticmethod
    def build_quick_filter_clause(quick_filter: Optional[str]) -> tuple[Optional[str], tuple[Any, ...], Optional[str]]:
        key = str(quick_filter or "").strip().lower()
        if not key:
            return None, (), None
        now_local = datetime.now(timezone.utc).astimezone()
        if key == "overdue_24h":
            cutoff = (now_local - timedelta(hours=24)).isoformat()
            return "status='waiting_fulfillment' AND submitted_at IS NOT NULL AND julianday(submitted_at) < julianday(?)", (cutoff,), None
        if key == "dot_timeout":
            return (
                "status IN ('waiting_fulfillment', 'needs_manual_review') "
                "AND dot_fulfillment_json IS NOT NULL AND json_valid(dot_fulfillment_json)=1 "
                "AND json_extract(dot_fulfillment_json, '$.provider') = 'dot_email' "
                "AND (json_extract(dot_fulfillment_json, '$.timeout_alerted_at') IS NOT NULL "
                "OR lower(COALESCE(last_error_code, '')) LIKE '%timeout%')",
                (),
                None,
            )
        if key == "buyer_action":
            return (
                "status IN ('waiting_fulfillment', 'needs_manual_review') "
                "AND dot_fulfillment_json IS NOT NULL AND json_valid(dot_fulfillment_json)=1 "
                "AND json_extract(dot_fulfillment_json, '$.provider') = 'dot_email' "
                "AND json_extract(dot_fulfillment_json, '$.stage') IN ('action_required', 'buyer_action_required')",
                (),
                None,
            )
        if key == "stuck_purchasing":
            cutoff = (now_local - timedelta(seconds=300)).isoformat()
            return "status='purchasing' AND updated_at IS NOT NULL AND julianday(updated_at) < julianday(?)", (cutoff,), None
        if key == "needs_review":
            return "status='needs_manual_review'", (), None
        if key == "exclusive_vip":
            return (
                "sku_key='ultra_exclusive_admin' "
                "AND ("
                "exclusive_tier IN ('vip', 'vip_pro') "
                "OR (request_payload_json IS NOT NULL AND json_valid(request_payload_json)=1 "
                "AND json_extract(request_payload_json, '$.selected_tier') IN ('vip', 'vip_pro'))"
                ")",
                (),
                None,
            )
        return None, (), "INVALID_QUICK_FILTER"

    def admin_batch_code_action(
        self,
        codes: list[str],
        action: str,
        *,
        tier_override: Optional[str] = None,
        reason: str = "",
    ) -> dict[str, Any]:
        clean_action = str(action or "").strip().lower()
        deduped_codes: list[str] = []
        seen: set[str] = set()
        for raw_code in codes:
            norm = normalize_public_code(str(raw_code or ""))
            if norm and norm not in seen:
                seen.add(norm)
                deduped_codes.append(norm)
        results: list[dict[str, Any]] = []
        succeeded = 0
        failed = 0

        def _fail(item_code: str, item_status: Optional[str], err_code: str, err_msg: Optional[str] = None) -> None:
            nonlocal failed
            failed += 1
            msg = str(err_msg or err_code)
            entry: dict[str, Any] = {
                "code": item_code,
                "ok": False,
                "error_code": err_code,
                "message": msg,
                "error": msg,
            }
            if item_status is not None:
                entry["status"] = item_status
            results.append(entry)

        for code in deduped_codes:
            row = self.ledger.get_code(code)
            if not row:
                _fail(code, None, "CODE_NOT_FOUND", "兑换码不存在")
                continue
            if clean_action == "retry":
                detail, err = self.replay(code, note=reason, tier_override=tier_override)
                if err:
                    err_msg = (
                        str(detail.get("last_error_message") or err)
                        if detail and detail.get("last_error_code") == err
                        else err
                    )
                    _fail(code, detail.get("status") if detail else row["status"], err, err_msg)
                else:
                    succeeded += 1
                    results.append({"code": code, "ok": True, "status": detail.get("status")})
            elif clean_action == "switch_to_canboso":
                detail, err = self.replay(
                    code,
                    note=reason or "batch_switch_to_canboso",
                    force_provider="canboso",
                    tier_override=tier_override,
                )
                if err:
                    err_msg = (
                        str(detail.get("last_error_message") or err)
                        if detail and detail.get("last_error_code") == err
                        else err
                    )
                    _fail(code, detail.get("status") if detail else row["status"], err, err_msg)
                else:
                    succeeded += 1
                    results.append({"code": code, "ok": True, "status": detail.get("status")})
            elif clean_action == "recheck":
                if row["status"] not in {"purchasing", "waiting_fulfillment"}:
                    _fail(code, row["status"], "RECHECK_NOT_APPLICABLE", f"当前状态 {row['status']} 不支持复查")
                    continue
                try:
                    if row["status"] == "purchasing":
                        self.recover_stuck_purchasing()
                        refreshed = self.ledger.get_code(code) or row
                        if refreshed["status"] == "needs_manual_review":
                            err_code = str(refreshed.get("last_error_code") or "PURCHASING_STUCK_RECOVERY")
                            err_msg = str(refreshed.get("last_error_message") or err_code)
                            _fail(code, refreshed["status"], err_code, err_msg)
                            continue
                        if refreshed["status"] == "purchasing":
                            succeeded += 1
                            results.append({"code": code, "ok": True, "status": refreshed["status"]})
                            continue
                        row = refreshed
                    if row["status"] == "waiting_fulfillment":
                        self.poll(code, allow_manual_review=False)
                    refreshed = self.ledger.get_code(code) or row
                    if refreshed["status"] == "needs_manual_review" or bool(refreshed.get("last_error_code")):
                        err_code = str(refreshed.get("last_error_code") or "UPSTREAM_ERROR")
                        err_msg = str(refreshed.get("last_error_message") or err_code)
                        _fail(code, refreshed["status"], err_code, err_msg)
                    else:
                        succeeded += 1
                        results.append({"code": code, "ok": True, "status": refreshed["status"]})
                except Exception as exc:
                    _fail(code, row["status"], "UPSTREAM_ERROR", str(exc) or type(exc).__name__)
            elif clean_action == "revoke":
                outcome = self.ledger.revoke_code(
                    code,
                    reason or "admin_batch_revoke",
                    force=False,
                    cancelled_statuses=CANBOSO_CANCELLED_STATUSES,
                )
                if outcome == "OK":
                    self.ledger.mark_agiso_delivery_revoked(code)
                    refreshed = self.ledger.get_code(code) or row
                    succeeded += 1
                    results.append({"code": code, "ok": True, "status": refreshed["status"]})
                else:
                    _fail(code, row["status"], outcome, outcome)
            else:
                _fail(code, row["status"], "INVALID_BATCH_ACTION", "不支持的批量动作")
        return {
            "ok": failed == 0,
            "action": clean_action,
            "total": len(deduped_codes),
            "succeeded": succeeded,
            "failed": failed,
            "results": results,
        }

    def _format_poller_health(self, raw_poller_health: Optional[dict[str, Any]]) -> dict[str, Any]:
        interval = int(getattr(self.settings, "poll_interval_seconds", 120) or 120)
        if not isinstance(raw_poller_health, dict):
            return {
                "alive": False,
                "healthy": False,
                "status": "unknown",
                "last_tick_at": None,
                "last_fast_tick_at": None,
                "last_heartbeat_at": None,
                "last_run_at": None,
                "last_error": None,
                "consecutive_errors": 0,
                "interval_seconds": interval,
                "stale_seconds": None,
            }
        alive = bool(raw_poller_health.get("alive"))
        last_tick = raw_poller_health.get("last_tick_at")
        last_fast = raw_poller_health.get("last_fast_tick_at")
        heartbeat = last_fast or last_tick or raw_poller_health.get("last_heartbeat_at")
        stale_seconds: Optional[float] = None
        if heartbeat:
            hb_dt = self._parse_iso_dt(str(heartbeat))
            if hb_dt is not None:
                stale_seconds = round(max(0.0, (datetime.now(timezone.utc) - hb_dt).total_seconds()), 1)
        consecutive_errors = int(raw_poller_health.get("consecutive_errors") or 0)
        healthy = bool(
            alive and consecutive_errors < 5
            and raw_poller_health.get("last_error") != "poll_sweep_incomplete"
            and (stale_seconds is None or stale_seconds < max(interval * 3, 300))
        )
        status_label = "healthy" if healthy else ("degraded" if alive else "stopped")
        return {
            "alive": alive,
            "healthy": healthy,
            "status": status_label,
            "last_tick_at": last_tick,
            "last_fast_tick_at": last_fast,
            "last_heartbeat_at": heartbeat,
            "last_run_at": last_tick or last_fast,
            "last_error": raw_poller_health.get("last_error"),
            "last_sweep": raw_poller_health.get("last_sweep"),
            "consecutive_errors": consecutive_errors,
            "interval_seconds": int(raw_poller_health.get("interval_seconds") or interval),
            "stale_seconds": stale_seconds,
        }

    def overview(
        self,
        force_refresh: bool = False,
        poller_health: Optional[dict[str, Any]] = None,
        trigger_recovery: bool = False,
    ) -> dict[str, Any]:
        if force_refresh:
            if hasattr(self.canboso, "invalidate_products_cache"):
                self.canboso.invalidate_products_cache()
            with self._upstream_health_cache_lock:
                self._upstream_health_cache = None
        catalog: dict[str, Any] = {"products": []}
        balance_usd: Optional[float] = None
        canboso_degraded = False
        canboso_error: Optional[str] = None
        try:
            catalog = self.canboso.list_products()
            balance = self.canboso.get_balance()
            balance_usd = float(balance.get("balanceUsd", balance.get("balance", 0)))
        except Exception as exc:
            canboso_degraded = True
            canboso_error = str(exc) or type(exc).__name__
            logger.warning("overview canboso degraded error=%s detail=%s", type(exc).__name__, canboso_error)
            cached_map = self.get_cached_upstream_catalog(allow_stale=True)
            if cached_map:
                catalog = {"products": list(cached_map.values())}

        recovered_codes: list[str] = []
        if not canboso_degraded and balance_usd is not None:
            if math.isfinite(balance_usd) and balance_usd >= self.settings.canboso_low_balance_threshold_usd:
                self.ledger.clear_notification("low-balance")
            elif balance_usd < self.settings.canboso_low_balance_threshold_usd and self.ledger.claim_notification("low-balance"):
                self._safe_send("Canboso 低余额报警", f"Canboso 余额低于配置阈值，请及时处理。当前余额为 ${balance_usd:.2f}。")
            if trigger_recovery and self.settings.low_balance_auto_recovery_enabled:
                try:
                    recovery_result = self.recover_low_balance_codes(balance_usd=balance_usd, catalog=catalog)
                    recovered_codes = list(recovery_result.get("recovered_codes") or [])
                except Exception as exc:
                    logger.warning("explicit overview low-balance recovery failed error=%s", type(exc).__name__)

        now_utc = datetime.now(timezone.utc)
        now_local = now_utc.astimezone()
        cutoff_24h_dt = now_utc - timedelta(hours=24)
        cutoff_7d_dt = now_utc - timedelta(days=7)
        cutoff_30d_dt = now_utc - timedelta(days=30)
        cutoff_24h_iso = (now_local - timedelta(hours=24)).isoformat()
        cutoff_7d_iso = (now_local - timedelta(days=7)).isoformat()
        cutoff_30d_iso = (now_local - timedelta(days=30)).isoformat()
        cutoff_stuck_iso = (now_local - timedelta(seconds=300)).isoformat()
        shanghai_day = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
        fx_rate_rmb = 7.25

        with closing(self.ledger.connect()) as c:
            sku_rows = {r["sku_key"]: dict(r) for r in c.execute("SELECT * FROM sku_settings").fetchall()}
            agg = c.execute(
                f"""
                SELECT
                    COUNT(*) AS total,
                    COALESCE(SUM(CASE WHEN status='unused' THEN 1 ELSE 0 END), 0) AS unused,
                    COALESCE(SUM(CASE WHEN status='waiting_fulfillment' THEN 1 ELSE 0 END), 0) AS waiting_fulfillment,
                    COALESCE(SUM(CASE WHEN status='delivered_pending_warranty' THEN 1 ELSE 0 END), 0) AS delivered_pending_warranty,
                    COALESCE(SUM(CASE WHEN status='needs_manual_review' THEN 1 ELSE 0 END), 0) AS needs_manual_review,
                    COALESCE(SUM(CASE WHEN status='revoked' THEN 1 ELSE 0 END), 0) AS revoked,
                    COALESCE(SUM(CASE WHEN {COMPLETED_ADMIN_SQL} THEN 1 ELSE 0 END), 0) AS completed,
                    COALESCE(SUM(CASE WHEN {PENDING_WARRANTY_ACK_SQL} THEN 1 ELSE 0 END), 0) AS pending_warranty_ack,
                    COALESCE(SUM(CASE WHEN {MANUAL_ATTENTION_SQL} THEN 1 ELSE 0 END), 0) AS manual_attention,
                    COALESCE(SUM(CASE WHEN {IN_STOCK_SQL} THEN 1 ELSE 0 END), 0) AS in_stock,
                    COALESCE(SUM(CASE WHEN {DISPATCHED_UNUSED_SQL} THEN 1 ELSE 0 END), 0) AS dispatched_unused,
                    COALESCE(SUM(CASE WHEN status='waiting_fulfillment' AND submitted_at IS NOT NULL AND julianday(submitted_at) < julianday(?) THEN 1 ELSE 0 END), 0) AS overdue_24h,
                    COALESCE(SUM(CASE WHEN status='purchasing' AND updated_at IS NOT NULL AND julianday(updated_at) < julianday(?) THEN 1 ELSE 0 END), 0) AS stuck_purchasing,
                    COALESCE(SUM(CASE WHEN status IN ('waiting_fulfillment', 'needs_manual_review')
                        AND dot_fulfillment_json IS NOT NULL AND json_valid(dot_fulfillment_json)=1
                        AND json_extract(dot_fulfillment_json, '$.provider') = 'dot_email'
                        AND (json_extract(dot_fulfillment_json, '$.timeout_alerted_at') IS NOT NULL
                             OR lower(COALESCE(last_error_code, '')) LIKE '%timeout%')
                        THEN 1 ELSE 0 END), 0) AS dot_timeout,
                    COALESCE(SUM(CASE WHEN status IN ('waiting_fulfillment', 'needs_manual_review')
                        AND dot_fulfillment_json IS NOT NULL AND json_valid(dot_fulfillment_json)=1
                        AND json_extract(dot_fulfillment_json, '$.provider') = 'dot_email'
                        AND json_extract(dot_fulfillment_json, '$.stage') IN ('action_required', 'buyer_action_required')
                        THEN 1 ELSE 0 END), 0) AS buyer_action
                FROM codes
                """,
                (cutoff_24h_iso, cutoff_stuck_iso),
            ).fetchone()
            sku_channel_rows = c.execute(
                """
                SELECT sku_key, channel,
                       COUNT(*) AS unused_cnt,
                       COALESCE(SUM(CASE WHEN COALESCE(TRIM(external_order_id), '') = '' THEN 1 ELSE 0 END), 0) AS in_stock_cnt,
                       COALESCE(SUM(CASE WHEN COALESCE(TRIM(external_order_id), '') <> '' THEN 1 ELSE 0 END), 0) AS dispatched_cnt
                FROM codes
                WHERE status='unused'
                GROUP BY sku_key, channel
                """
            ).fetchall()
            completed_rows = c.execute(
                """
                SELECT sku_key, channel, cost_usd, submitted_at, created_at, completed_at
                FROM codes
                WHERE status='completed' AND completed_at IS NOT NULL AND julianday(completed_at) >= julianday(?)
                """,
                (cutoff_30d_iso,),
            ).fetchall()
            outcome_24h_row = c.execute(
                """
                SELECT COUNT(*) AS total_24h,
                       COALESCE(SUM(CASE WHEN status='completed' THEN 1 ELSE 0 END), 0) AS ok_24h
                FROM codes
                WHERE status IN ('completed', 'needs_manual_review') AND updated_at IS NOT NULL AND julianday(updated_at) >= julianday(?)
                """,
                (cutoff_24h_iso,),
            ).fetchone()
            waiting_rows = c.execute(
                "SELECT submitted_at, created_at FROM codes WHERE status='waiting_fulfillment'"
            ).fetchall()
            error_top_rows = c.execute(
                """
                SELECT last_error_code, COUNT(*) AS cnt, MAX(updated_at) AS latest_at,
                       MAX(COALESCE(last_error_message, '')) AS sample_message
                FROM codes
                WHERE COALESCE(TRIM(last_error_code), '') <> '' AND updated_at IS NOT NULL AND julianday(updated_at) >= julianday(?)
                GROUP BY last_error_code
                ORDER BY cnt DESC, latest_at DESC
                LIMIT 6
                """,
                (cutoff_7d_iso,),
            ).fetchall()
            urgent_rows = c.execute(
                """
                SELECT code, sku_key, channel, status, buyer_email, buyer_email_masked,
                       upstream_order_code, dot_fulfillment_json, last_error_code, last_error_message,
                       submitted_at, created_at, updated_at
                FROM codes
                WHERE status IN ('needs_manual_review', 'purchasing')
                   OR (status='waiting_fulfillment' AND (
                       (submitted_at IS NOT NULL AND julianday(submitted_at) < julianday(?))
                       OR (dot_fulfillment_json IS NOT NULL AND json_valid(dot_fulfillment_json)=1
                           AND json_extract(dot_fulfillment_json, '$.provider') = 'dot_email' AND (
                           json_extract(dot_fulfillment_json, '$.stage') IN ('action_required', 'buyer_action_required')
                           OR json_extract(dot_fulfillment_json, '$.timeout_alerted_at') IS NOT NULL
                       ))
                   ))
                ORDER BY
                    CASE
                        WHEN status='purchasing' AND updated_at IS NOT NULL AND julianday(updated_at) < julianday(?) THEN 0
                        WHEN status='needs_manual_review' THEN 1
                        WHEN status='waiting_fulfillment' AND submitted_at IS NOT NULL AND julianday(submitted_at) < julianday(?) THEN 2
                        ELSE 3
                    END ASC,
                    COALESCE(submitted_at, created_at) ASC
                LIMIT 8
                """,
                (cutoff_24h_iso, cutoff_stuck_iso, cutoff_24h_iso),
            ).fetchall()
            today_row = c.execute(
                """
                WITH purchases AS (
                    SELECT c.upstream_order_code, MAX(c.cost_usd) AS gross_usd,
                           MAX(CASE WHEN lower(c.upstream_status) IN ('cancelled', 'canceled', 'refunded') THEN 1 ELSE 0 END) AS cancelled,
                           MIN(julianday(a.created_at)) AS accepted_at
                    FROM audit_events a JOIN codes c ON c.code=a.code
                    WHERE a.reason IN (
                        'shared_order_accepted', 'exclusive_order_accepted', 'exclusive_delivered',
                        'exclusive_fulfillment_completed', 'exclusive_auto_warranty_submitted', 'canboso_purchase_cancelled'
                    )
                      AND COALESCE(c.upstream_order_code, '') <> '' AND c.cost_usd IS NOT NULL
                    GROUP BY c.upstream_order_code
                )
                SELECT COUNT(*) AS order_count, ROUND(COALESCE(SUM(gross_usd), 0), 2) AS gross_usd,
                       COALESCE(SUM(cancelled), 0) AS cancelled_count,
                       ROUND(COALESCE(SUM(cancelled * gross_usd), 0), 2) AS cancelled_gross_usd
                FROM purchases WHERE date(accepted_at, '+8 hours')=?
                """,
                (shanghai_day,),
            ).fetchone()

        sku_counts_map: dict[str, dict[str, tuple[int, int, int]]] = {}
        for row in sku_channel_rows:
            sku_counts_map.setdefault(row["sku_key"], {})[row["channel"]] = (
                int(row["unused_cnt"] or 0),
                int(row["in_stock_cnt"] or 0),
                int(row["dispatched_cnt"] or 0),
            )
        products_by_id = {
            str(prod.get("productId") or "").strip(): prod
            for prod in (catalog.get("products") or [])
            if isinstance(prod, dict) and str(prod.get("productId") or "").strip()
        }
        runtime_overrides = self._runtime_settings()
        skus: list[dict[str, Any]] = []
        for key, default_meta in SKUS.items():
            s = sku_rows.get(key) or {**default_meta, "sku_key": key}
            p = products_by_id.get(str(s.get("product_id") or "").strip(), {})
            price = float((p.get("price") or {}).get("amount", 0)) if p else None
            available = (p.get("availability") or {}).get("available") if p else None
            ch = sku_counts_map.get(key, {})
            tb = ch.get("taobao", (0, 0, 0))
            c16 = ch.get("16688", (0, 0, 0))
            ld = ch.get("ldxp", (0, 0, 0))
            ag = ch.get("agent", (0, 0, 0))
            sku_entry: dict[str, Any] = {
                "sku_key": key,
                "title": s["title"],
                "product_type": s["product_type"],
                "canboso_product_id": s["product_id"],
                "goods_no": s.get("goods_no"),
                "current_price_usd": price,
                "max_cost_usd": s["max_cost_usd"],
                "available": available,
                "is_available": available != 0,
                "price_exceeded": price is not None and self._is_price_limit_exceeded(price, s["max_cost_usd"]),
                "unused_codes_taobao": tb[0],
                "unused_codes_16688": c16[0],
                "unused_codes_ldxp": ld[0],
                "unused_codes_agent": ag[0],
                "in_stock_codes_taobao": tb[1],
                "dispatched_unused_codes_taobao": tb[2],
                "in_stock_codes_16688": c16[1],
                "dispatched_unused_codes_16688": c16[2],
                "in_stock_codes_ldxp": ld[1],
                "dispatched_unused_codes_ldxp": ld[2],
                "in_stock_codes_agent": ag[1],
                "dispatched_unused_codes_agent": ag[2],
            }
            if is_exclusive_admin_sku(key):
                tier_configs = self._exclusive_tier_config(s, runtime_overrides)
                exclusive_tiers: list[dict[str, Any]] = []
                for tier_name in EXCLUSIVE_ADMIN_TIERS:
                    tcfg = tier_configs[tier_name]
                    tier_pid = str(tcfg.get("product_id") or "").strip()
                    tier_cap = float(tcfg["max_cost_usd"])
                    tier_item = products_by_id.get(tier_pid)
                    tier_name_live = (
                        str(tier_item.get("name") or tier_item.get("title") or "").strip()
                        if isinstance(tier_item, dict)
                        else ""
                    )
                    tier_price: Optional[float] = None
                    if isinstance(tier_item, dict):
                        raw_amount = (tier_item.get("price") or {}).get("amount")
                        if raw_amount is not None:
                            try:
                                parsed_amount = float(raw_amount)
                                if parsed_amount > 0:
                                    tier_price = parsed_amount
                            except (TypeError, ValueError):
                                tier_price = None
                    tier_available: Optional[int] = None
                    if isinstance(tier_item, dict):
                        raw_avail = (tier_item.get("availability") or {}).get("available")
                        if raw_avail is not None:
                            try:
                                tier_available = int(raw_avail)
                            except (TypeError, ValueError):
                                tier_available = None
                    exclusive_tiers.append({
                        "tier": tier_name,
                        "product_id": tier_pid,
                        "product_name": tier_name_live,
                        "current_price_usd": tier_price,
                        "max_cost_usd": tier_cap,
                        "available": tier_available,
                        "is_available": bool(tier_item) and tier_available != 0,
                        "price_exceeded": bool(
                            tier_price is not None
                            and self._is_price_limit_exceeded(tier_price, tier_cap)
                        ),
                    })
                sku_entry["exclusive_tier_strategy"] = self._exclusive_tier_strategy(runtime_overrides)
                sku_entry["exclusive_fulfillment_provider"] = self._exclusive_fulfillment_provider(runtime_overrides)
                sku_entry["exclusive_tiers"] = exclusive_tiers
            skus.append(sku_entry)

        counts = {
            "unused": int(agg["unused"] or 0),
            "waiting_fulfillment": int(agg["waiting_fulfillment"] or 0),
            "delivered_pending_warranty": int(agg["delivered_pending_warranty"] or 0),
            "needs_manual_review": int(agg["needs_manual_review"] or 0),
            "revoked": int(agg["revoked"] or 0),
            "completed": int(agg["completed"] or 0),
            "pending_warranty_ack": int(agg["pending_warranty_ack"] or 0),
            "manual_attention": int(agg["manual_attention"] or 0),
            "in_stock": int(agg["in_stock"] or 0),
            "dispatched_unused": int(agg["dispatched_unused"] or 0),
            "total": int(agg["total"] or 0),
            "overdue_24h": int(agg["overdue_24h"] or 0),
        }

        completed_24h = 0
        spend_usd_24h = 0.0
        completed_7d = 0
        spend_usd_7d = 0.0
        completed_30d = 0
        spend_usd_30d = 0.0
        durations_24h: list[float] = []
        durations_7d: list[float] = []
        durations_by_sku: dict[str, list[float]] = {}
        by_channel_7d: dict[str, dict[str, Any]] = {}
        for crow in completed_rows:
            comp_dt = self._parse_iso_dt(crow["completed_at"])
            if comp_dt is None:
                continue
            ref_dt = self._parse_iso_dt(crow["submitted_at"]) or self._parse_iso_dt(crow["created_at"])
            dur_min = max(0.0, (comp_dt - ref_dt).total_seconds() / 60.0) if ref_dt is not None else None
            cost = float(crow["cost_usd"] or 0.0)
            if comp_dt >= cutoff_30d_dt:
                completed_30d += 1
                spend_usd_30d += cost
            if comp_dt >= cutoff_7d_dt:
                completed_7d += 1
                spend_usd_7d += cost
                if dur_min is not None:
                    durations_7d.append(dur_min)
                    durations_by_sku.setdefault(crow["sku_key"], []).append(dur_min)
                ch_key = str(crow["channel"] or "unknown")
                ch_entry = by_channel_7d.setdefault(ch_key, {"completed": 0, "spend_usd": 0.0, "spend_rmb": 0.0})
                ch_entry["completed"] += 1
                ch_entry["spend_usd"] += cost
            if comp_dt >= cutoff_24h_dt:
                completed_24h += 1
                spend_usd_24h += cost
                if dur_min is not None:
                    durations_24h.append(dur_min)

        for ch_entry in by_channel_7d.values():
            ch_entry["spend_usd"] = round(ch_entry["spend_usd"], 2)
            ch_entry["spend_rmb"] = round(ch_entry["spend_usd"] * fx_rate_rmb, 2)

        aging_buckets = {"under_30m": 0, "m30_to_2h": 0, "h2_to_24h": 0, "over_24h": 0}
        for wrow in waiting_rows:
            ref_dt = self._parse_iso_dt(wrow["submitted_at"]) or self._parse_iso_dt(wrow["created_at"])
            age_min = max(0.0, (now_utc - ref_dt).total_seconds() / 60.0) if ref_dt is not None else 0.0
            if age_min < 30.0:
                aging_buckets["under_30m"] += 1
            elif age_min < 120.0:
                aging_buckets["m30_to_2h"] += 1
            elif age_min < 1440.0:
                aging_buckets["h2_to_24h"] += 1
            else:
                aging_buckets["over_24h"] += 1

        sla_by_sku = {
            sk: {
                "completed_7d": len(vals),
                "median_minutes_7d": self._percentile(vals, 0.50),
                "p95_minutes_7d": self._percentile(vals, 0.95),
            }
            for sk, vals in sorted(durations_by_sku.items())
        }
        total_24h_outcomes = int(outcome_24h_row["total_24h"] or 0) if outcome_24h_row else 0
        ok_24h_outcomes = int(outcome_24h_row["ok_24h"] or 0) if outcome_24h_row else 0
        success_rate_24h = round((ok_24h_outcomes / total_24h_outcomes) * 100.0, 1) if total_24h_outcomes > 0 else None
        avg_24h = round(sum(durations_24h) / len(durations_24h), 1) if durations_24h else None
        p95_24h = self._percentile(durations_24h, 0.95)
        sla_metrics = {
            "median_minutes_7d": self._percentile(durations_7d, 0.50),
            "p95_minutes_7d": self._percentile(durations_7d, 0.95),
            "overdue_24h_count": counts["overdue_24h"],
            "aging_buckets": aging_buckets,
            "by_sku": sla_by_sku,
            "avg_fulfill_minutes_24h": avg_24h,
            "p95_fulfill_minutes_24h": p95_24h,
            "completed_24h": completed_24h,
            "completed_7d": completed_7d,
            "dot_timeout_count": int(agg["dot_timeout"] or 0),
            "stuck_purchasing_count": int(agg["stuck_purchasing"] or 0),
            "buyer_action_count": int(agg["buyer_action"] or 0),
            "needs_review_count": counts["needs_manual_review"],
            "success_rate_24h": success_rate_24h,
        }

        spend_usd_24h = round(spend_usd_24h, 2)
        spend_usd_7d = round(spend_usd_7d, 2)
        spend_usd_30d = round(spend_usd_30d, 2)
        spend_rmb_24h = round(spend_usd_24h * fx_rate_rmb, 2)
        spend_rmb_7d = round(spend_usd_7d * fx_rate_rmb, 2)
        spend_rmb_30d = round(spend_usd_30d * fx_rate_rmb, 2)
        avg_daily_usd_7d = round(spend_usd_7d / 7.0, 2)
        runway_days = (
            round(balance_usd / avg_daily_usd_7d, 1)
            if (balance_usd is not None and avg_daily_usd_7d > 0)
            else None
        )
        finance_summary = {
            "fx_rate_rmb": fx_rate_rmb,
            "fx_rate": fx_rate_rmb,
            "completed_24h": completed_24h,
            "orders_24h": completed_24h,
            "spend_usd_24h": spend_usd_24h,
            "spend_24h_usd": spend_usd_24h,
            "spend_rmb_24h": spend_rmb_24h,
            "spend_24h_rmb": spend_rmb_24h,
            "completed_7d": completed_7d,
            "orders_7d": completed_7d,
            "spend_usd_7d": spend_usd_7d,
            "spend_7d_usd": spend_usd_7d,
            "spend_rmb_7d": spend_rmb_7d,
            "spend_7d_rmb": spend_rmb_7d,
            "completed_30d": completed_30d,
            "spend_usd_30d": spend_usd_30d,
            "spend_rmb_30d": spend_rmb_30d,
            "avg_daily_usd_7d": avg_daily_usd_7d,
            "avg_daily_spend_usd": avg_daily_usd_7d,
            "runway_days": runway_days,
            "estimated_runway_days": runway_days,
            "by_channel_7d": by_channel_7d,
        }

        error_top = [
            {
                "error_code": str(erow["last_error_code"]),
                "count": int(erow["cnt"] or 0),
                "latest_at": erow["latest_at"],
                "sample_message": str(erow["sample_message"] or "")[:200],
            }
            for erow in error_top_rows
        ]

        urgent_orders: list[dict[str, Any]] = []
        for urow in urgent_rows:
            dot_state = parse_dot_state(urow["dot_fulfillment_json"])
            is_dot_order = dot_state.get("provider") == "dot_email"
            provider = "dot_email" if is_dot_order else "canboso"
            dot_stage = dot_state.get("stage") if is_dot_order else None
            ref_dt = self._parse_iso_dt(urow["submitted_at"]) or self._parse_iso_dt(urow["created_at"])
            elapsed_min = round(max(0.0, (now_utc - ref_dt).total_seconds() / 60.0), 1) if ref_dt is not None else 0.0
            is_overdue = bool(urow["status"] == "waiting_fulfillment" and elapsed_min >= 1440.0)
            if urow["status"] == "purchasing":
                urgent_reason = "stuck_purchasing"
            elif is_dot_order and dot_stage in ("action_required", "buyer_action_required"):
                urgent_reason = "buyer_action_required"
            elif is_dot_order and dot_state.get("timeout_alerted_at"):
                urgent_reason = "dot_timeout"
            elif is_overdue:
                urgent_reason = "overdue_24h"
            else:
                urgent_reason = str(urow["last_error_code"] or urow["status"])
            sku_meta = sku_rows.get(urow["sku_key"]) or SKUS.get(urow["sku_key"]) or {}
            urgent_orders.append({
                "code": urow["code"],
                "sku_key": urow["sku_key"],
                "sku_title": str(sku_meta.get("title") or urow["sku_key"]),
                "channel": urow["channel"],
                "status": urow["status"],
                "buyer_email_masked": mask_email(urow["buyer_email"] or urow["buyer_email_masked"]),
                "fulfillment_provider": provider,
                "dot_stage": dot_stage,
                "upstream_order_code": urow["upstream_order_code"],
                "dot_ordered_seen": bool(dot_state.get("ordered_seen")) if is_dot_order else False,
                "last_error_code": urow["last_error_code"],
                "last_error_message": urow["last_error_message"],
                "elapsed_minutes": elapsed_min,
                "is_overdue_24h": is_overdue,
                "urgent_reason": urgent_reason,
                "submitted_at": urow["submitted_at"],
                "updated_at": urow["updated_at"],
            })

        today_purchases = {
            "order_count": int(today_row["order_count"] or 0) if today_row else 0,
            "gross_usd": float(today_row["gross_usd"] or 0.0) if today_row else 0.0,
            "cancelled_count": int(today_row["cancelled_count"] or 0) if today_row else 0,
            "cancelled_gross_usd": float(today_row["cancelled_gross_usd"] or 0.0) if today_row else 0.0,
        }
        catalog_health_report = self._build_upstream_catalog_health(
            catalog if not canboso_degraded else None,
            sku_rows,
            error=canboso_error,
        )
        formatted_poller = self._format_poller_health(poller_health)
        return {
            "execution_mode": self.settings.execution_mode,
            "public_base_url": self.settings.public_base_url,
            "canboso_degraded": canboso_degraded,
            "canboso_error": canboso_error,
            "canboso": {
                "balance_usd": balance_usd,
                "low_balance_threshold_usd": self.settings.canboso_low_balance_threshold_usd,
                "is_low_balance": (
                    balance_usd < self.settings.canboso_low_balance_threshold_usd
                    if balance_usd is not None
                    else False
                ),
                "degraded": canboso_degraded,
                "checked_at": now_iso(),
                "error": canboso_error,
                "today_purchases": today_purchases,
            },
            "telegram_warranty": {
                "enabled": bool(self.settings.tg_warranty_enabled),
                "ready": bool(self.tg_forwarder and getattr(self.tg_forwarder, "is_ready", False)),
                "target_configured": bool((self.settings.tg_admin_target or "").strip()),
            },
            "telegram_bot_delivery": {
                "enabled": bool(self.settings.tg_bot_delivery_enabled),
                "ready": self.is_tg_bot_delivery_ready(),
                "target_configured": bool((self.settings.tg_bot_target or "").strip()),
            },
            "low_balance_recovery": {
                "enabled": bool(self.settings.low_balance_auto_recovery_enabled),
                "interval_seconds": int(self.settings.low_balance_recovery_interval_seconds),
                "recovered_codes": recovered_codes,
            },
            "skus": skus,
            "counts": counts,
            "sla_metrics": sla_metrics,
            "finance_summary": finance_summary,
            "error_top": error_top,
            "urgent_orders": urgent_orders,
            "poller_health": formatted_poller,
            "upstream_health_summary": catalog_health_report["summary"],
        }

    def sku_status(self, sku_key: str, catalog: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        s = self.ledger.get_sku(sku_key)
        if not s:
            raise ValueError("UNKNOWN_SKU")
        catalog = catalog if catalog is not None else self.canboso.list_products()
        p = next((x for x in catalog.get("products", []) if x.get("productId") == s["product_id"]), {})
        price = float((p.get("price") or {}).get("amount", 0)) if p else None
        available = (p.get("availability") or {}).get("available") if p else None
        return {
            "sku_key": sku_key,
            "title": s["title"],
            "product_type": s["product_type"],
            "canboso_product_id": s["product_id"],
            "goods_no": s.get("goods_no"),
            "current_price_usd": price,
            "max_cost_usd": s["max_cost_usd"],
            "available": available,
            "is_available": available != 0,
            "price_exceeded": price is not None and self._is_price_limit_exceeded(price, s["max_cost_usd"]),
            "unused_codes_taobao": self._count("sku_key=? AND channel='taobao' AND status='unused'", (sku_key,)),
            "unused_codes_16688": self._count("sku_key=? AND channel='16688' AND status='unused'", (sku_key,)),
            "unused_codes_ldxp": self._count("sku_key=? AND channel='ldxp' AND status='unused'", (sku_key,)),
            "unused_codes_agent": self._count("sku_key=? AND channel='agent' AND status='unused'", (sku_key,)),
            "in_stock_codes_taobao": self._count("sku_key=? AND channel='taobao' AND status='unused' AND COALESCE(TRIM(external_order_id), '') = ''", (sku_key,)),
            "dispatched_unused_codes_taobao": self._count("sku_key=? AND channel='taobao' AND status='unused' AND COALESCE(TRIM(external_order_id), '') <> ''", (sku_key,)),
            "in_stock_codes_16688": self._count("sku_key=? AND channel='16688' AND status='unused' AND COALESCE(TRIM(external_order_id), '') = ''", (sku_key,)),
            "dispatched_unused_codes_16688": self._count("sku_key=? AND channel='16688' AND status='unused' AND COALESCE(TRIM(external_order_id), '') <> ''", (sku_key,)),
            "in_stock_codes_ldxp": self._count("sku_key=? AND channel='ldxp' AND status='unused' AND COALESCE(TRIM(external_order_id), '') = ''", (sku_key,)),
            "dispatched_unused_codes_ldxp": self._count("sku_key=? AND channel='ldxp' AND status='unused' AND COALESCE(TRIM(external_order_id), '') <> ''", (sku_key,)),
            "in_stock_codes_agent": self._count("sku_key=? AND channel='agent' AND status='unused' AND COALESCE(TRIM(external_order_id), '') = ''", (sku_key,)),
            "dispatched_unused_codes_agent": self._count("sku_key=? AND channel='agent' AND status='unused' AND COALESCE(TRIM(external_order_id), '') <> ''", (sku_key,)),
        }

    def get_cached_upstream_catalog(self, *, allow_stale: bool = False) -> dict[str, dict[str, Any]]:
        catalog_by_product_id: dict[str, dict[str, Any]] = {}
        canboso = self.canboso
        if hasattr(canboso, "_products_cache"):
            lock = getattr(canboso, "_products_lock", None)
            if lock is not None:
                with lock:
                    cached = getattr(canboso, "_products_cache", None)
            else:
                cached = getattr(canboso, "_products_cache", None)
            if isinstance(cached, tuple) and len(cached) >= 2 and isinstance(cached[1], dict):
                if not allow_stale:
                    ttl = getattr(canboso, "products_cache_ttl_seconds", None)
                    cached_at = cached[0]
                    if ttl is not None:
                        try:
                            ttl_val = float(ttl)
                        except (TypeError, ValueError):
                            ttl_val = 0.0
                        if ttl_val <= 0:
                            return {}
                        if isinstance(cached_at, (int, float)) and (time.monotonic() - float(cached_at)) >= ttl_val:
                            return {}
                for product in cached[1].get("products") or []:
                    if isinstance(product, dict) and product.get("productId"):
                        catalog_by_product_id[str(product["productId"])] = product
                return catalog_by_product_id
        products_attr = getattr(canboso, "products", None)
        if isinstance(products_attr, dict):
            for product_id, product in products_attr.items():
                if isinstance(product, dict):
                    key = str(product.get("productId") or product_id)
                    catalog_by_product_id[key] = product
        return catalog_by_product_id

    def get_cached_upstream_sku_info(
        self,
        sku_key: str,
        *,
        sku_map: Optional[dict[str, dict[str, Any]]] = None,
        cached_catalog: Optional[dict[str, dict[str, Any]]] = None,
    ) -> dict[str, Any]:
        sku_row = (sku_map or {}).get(sku_key) or self.ledger.get_sku(sku_key) or SKUS.get(sku_key) or {}
        product_id = str(sku_row.get("product_id") or "")
        catalog = cached_catalog if cached_catalog is not None else self.get_cached_upstream_catalog()
        raw_max_cost = sku_row.get("max_cost_usd")
        product = catalog.get(product_id) if product_id else None
        available: Optional[int] = None
        if is_exclusive_admin_sku(sku_key):
            effective_overrides = self._runtime_settings()
            strategy = self._exclusive_tier_strategy(effective_overrides)
            tier_configs = self._exclusive_tier_config(sku_row, effective_overrides)
            tier_order = EXCLUSIVE_ADMIN_STRATEGY_ORDERS.get(strategy, ("vip", "standard"))
            primary_tier = tier_order[0]
            primary_cfg = tier_configs.get(primary_tier) or {}
            primary_pid = str(primary_cfg.get("product_id") or product_id)
            if primary_cfg.get("max_cost_usd") is not None:
                raw_max_cost = primary_cfg.get("max_cost_usd")
            selected_product = catalog.get(primary_pid) if primary_pid else None
            if selected_product is None:
                for fallback_tier in tier_order[1:]:
                    fb_cfg = tier_configs.get(fallback_tier) or {}
                    fb_pid = str(fb_cfg.get("product_id") or "")
                    if fb_pid and fb_pid in catalog:
                        selected_product = catalog[fb_pid]
                        if fb_cfg.get("max_cost_usd") is not None:
                            raw_max_cost = fb_cfg.get("max_cost_usd")
                        break
            if selected_product is not None:
                product = selected_product
            tier_avails: list[int] = []
            for tier_name in tier_order:
                tier_pid = str((tier_configs.get(tier_name) or {}).get("product_id") or "")
                tier_item = catalog.get(tier_pid) if tier_pid else None
                if isinstance(tier_item, dict):
                    raw_tier_avail = (tier_item.get("availability") or {}).get("available")
                    if raw_tier_avail is not None:
                        try:
                            tier_avails.append(int(raw_tier_avail))
                        except (TypeError, ValueError):
                            pass
            if tier_avails:
                available = max(tier_avails)
        price_usd: Optional[float] = None
        if isinstance(product, dict):
            if available is None:
                raw_avail = (product.get("availability") or {}).get("available")
                if raw_avail is not None:
                    try:
                        available = int(raw_avail)
                    except (TypeError, ValueError):
                        available = None
            raw_price = (product.get("price") or {}).get("amount")
            if raw_price is not None:
                try:
                    price_usd = float(raw_price)
                except (TypeError, ValueError):
                    price_usd = None
        max_cost_usd: Optional[float] = None
        if raw_max_cost is not None:
            try:
                max_cost_usd = float(raw_max_cost)
            except (TypeError, ValueError):
                max_cost_usd = None
        return {
            "upstream_available": available,
            "upstream_price_usd": price_usd,
            "max_cost_usd": max_cost_usd,
        }

    def _count(self, where: str = "", params: tuple[Any, ...] = ()) -> int:
        with closing(self.ledger.connect()) as c:
            return c.execute("SELECT COUNT(*) FROM codes" + (" WHERE " + where if where else ""), params).fetchone()[0]

    def agiso_sku_rules(self, enabled_only: bool = False) -> list[dict[str, Any]]:
        db_rules = [
            {
                **row,
                "enabled": bool(row["enabled"]),
                "source": "db",
            }
            for row in self.ledger.list_agiso_sku_mappings(enabled_only=enabled_only)
        ]
        env_rules: list[dict[str, Any]] = []
        try:
            env_rules = parse_env_sku_rules(self.settings.agiso_sku_rules_json)
        except ValueError as exc:
            logger.warning("invalid PLAN2_AGISO_SKU_RULES_JSON: %s", exc)
        if enabled_only:
            env_rules = [rule for rule in env_rules if rule.get("enabled")]
        return db_rules + env_rules

    def agiso_restock_rules(self, enabled_only: bool = False) -> list[dict[str, Any]]:
        try:
            rules = parse_env_restock_rules(self.settings.agiso_restock_rules_json)
        except ValueError as exc:
            logger.warning("invalid PLAN2_AGISO_RESTOCK_RULES_JSON: %s", exc)
            return []
        valid: list[dict[str, Any]] = []
        for rule in rules:
            if rule["sku_key"] not in SKUS:
                logger.warning("ignoring agiso restock rule with unknown sku_key=%s", rule["sku_key"])
                continue
            if enabled_only and not rule.get("enabled"):
                continue
            valid.append(rule)
        return valid

    def agiso_status(self) -> dict[str, Any]:
        enabled_rules = self.agiso_sku_rules(enabled_only=True)
        enabled_restock_rules = self.agiso_restock_rules(enabled_only=True)
        return {
            "configured": bool(self.settings.agiso_app_secret.strip()),
            "webhook_ready": bool(self.settings.agiso_app_secret.strip()),
            "api_ready": bool(self.agiso and getattr(self.agiso, "is_ready", False)),
            "app_id": self.settings.agiso_app_id,
            "has_app_secret": bool(self.settings.agiso_app_secret.strip()),
            "has_access_token": bool(self.settings.agiso_access_token.strip()),
            "webhook_url": f"{self.settings.public_base_url.rstrip('/')}/api/v1/webhooks/agiso",
            "api_base_url": self.settings.agiso_api_base_url,
            "execution_mode": self.settings.execution_mode,
            "auto_create_result": self.settings.agiso_auto_create_result,
            "auto_dummy_send": self.settings.agiso_auto_dummy_send,
            "auto_send_tb_card": self.settings.agiso_auto_send_tb_card,
            "auto_send_ww_msg": self.settings.agiso_auto_send_ww_msg,
            "auto_revoke_on_refund": self.settings.agiso_auto_revoke_on_refund,
            "auto_restore_on_refund_close": self.settings.agiso_auto_restore_on_refund_close,
            "poll_enabled": self.settings.agiso_poll_enabled,
            "poll_interval_seconds": self.settings.agiso_poll_interval_seconds,
            "restock_enabled": self.settings.agiso_restock_enabled,
            "restock_interval_seconds": self.settings.agiso_restock_interval_seconds,
            "restock_rules_count": len(enabled_restock_rules),
            "sku_mappings_count": len(enabled_rules),
            "deliveries_summary": self.ledger.agiso_delivery_counts(),
            "events_total": self.ledger.agiso_event_count(),
        }

    def create_agiso_sku_mapping(self, data: dict[str, Any]) -> dict[str, Any]:
        sku_key = str(data.get("sku_key") or "").strip()
        if sku_key not in SKUS:
            raise ValueError("UNKNOWN_SKU")
        normalized = {
            "sku_key": sku_key,
            "num_iid": str(data.get("num_iid") or "").strip(),
            "sku_id": str(data.get("sku_id") or "").strip(),
            "outer_iid": str(data.get("outer_iid") or "").strip(),
            "outer_sku_id": str(data.get("outer_sku_id") or "").strip(),
            "sku_props_contains": str(data.get("sku_props_contains") or "").strip(),
            "enabled": bool(data.get("enabled", True)),
            "note": str(data.get("note") or "").strip()[:200],
        }
        if not rule_has_matcher(normalized):
            raise ValueError("MATCHER_REQUIRED")
        created = self.ledger.create_agiso_sku_mapping(normalized)
        created["enabled"] = bool(created["enabled"])
        created["source"] = "db"
        return created

    def _agiso_alert(self, dedupe_key: str, subject: str, body: str) -> None:
        if self.ledger.claim_notification(f"agiso:{dedupe_key}"):
            self._safe_send(subject, body)

    @staticmethod
    def _summarize_agiso_payload(payload: dict[str, Any]) -> str:
        orders = payload.get("Orders") if isinstance(payload.get("Orders"), list) else []
        num_iids = sorted({str(item.get("NumIid")) for item in orders if isinstance(item, dict) and item.get("NumIid") is not None})
        summary = {
            "Tid": str(payload.get("Tid") or ""),
            "Oid": str(payload.get("Oid") or ""),
            "Status": str(payload.get("Status") or ""),
            "RefundId": str(payload.get("RefundId") or ""),
            "OrdersCount": len(orders),
            "NumIids": num_iids[:10],
        }
        return json.dumps({k: v for k, v in summary.items() if v not in ("", [], 0)}, ensure_ascii=False)

    def handle_agiso_webhook(
        self,
        *,
        from_platform: str,
        aopic: int,
        payload: dict[str, Any],
        timestamp: str,
        sign: str,
    ) -> tuple[int, str, dict[str, Any]]:
        tid = str(payload.get("Tid") or "").strip()
        oid = str(payload.get("Oid") or "").strip()
        summary = self._summarize_agiso_payload(payload)

        if from_platform.lower() == "open":
            self.ledger.record_agiso_event(
                source="webhook",
                from_platform=from_platform,
                aopic=aopic,
                tid=tid,
                oid=oid,
                status="simulated_verified",
                detail="开放平台模拟推送验签通过",
                payload_summary=summary,
            )
            return 200, "", {"status": "simulated_verified", "tid": tid}

        if aopic in (AOPIC_BUYER_PAY, AOPIC_BUYER_PAY_SIMPLE):
            trade_status = str(payload.get("Status") or "").strip()
            if trade_status and trade_status != "WAIT_SELLER_SEND_GOODS":
                self.ledger.record_agiso_event(
                    source="webhook",
                    from_platform=from_platform,
                    aopic=aopic,
                    tid=tid,
                    oid=oid,
                    status="ignored_status",
                    detail=f"订单状态为 {trade_status}，仅处理 WAIT_SELLER_SEND_GOODS",
                    payload_summary=summary,
                )
                return 200, "", {"status": "ignored_status", "tid": tid, "trade_status": trade_status}

            trade = payload
            orders = payload.get("Orders")
            if aopic == AOPIC_BUYER_PAY_SIMPLE or not isinstance(orders, list) or not orders:
                if not tid:
                    self.ledger.record_agiso_event(
                        source="webhook",
                        from_platform=from_platform,
                        aopic=aopic,
                        tid="",
                        oid=oid,
                        status="invalid_payload",
                        detail="推送缺少 Tid",
                        payload_summary=summary,
                    )
                    return 400, "缺少订单号", {"status": "invalid_payload"}
                if not self.agiso or not getattr(self.agiso, "is_ready", False):
                    self.ledger.record_agiso_event(
                        source="webhook",
                        from_platform=from_platform,
                        aopic=aopic,
                        tid=tid,
                        oid=oid,
                        status="missing_access_token",
                        detail="收到简化付款推送，但尚未配置 AccessToken 无法反查订单详情",
                        payload_summary=summary,
                    )
                    self._agiso_alert(
                        f"missing-token:{tid}",
                        "阿奇索自动发货需人工处理（未配置 AccessToken）",
                        f"淘宝订单 {tid} 收到付款推送（aopic={aopic}），但服务尚未配置 AccessToken，无法反查订单明细并自动发码。",
                    )
                    return 503, "未配置AccessToken", {"status": "missing_access_token", "tid": tid}
                try:
                    trade = self.agiso.trade_info(tid)
                except AgisoError as exc:
                    self._record_agiso_error_event(
                        exc=exc,
                        source="webhook",
                        from_platform=from_platform,
                        aopic=aopic,
                        tid=tid,
                        oid=oid,
                        status="trade_info_error",
                        detail=exc.message,
                        payload_summary=summary,
                    )
                    should_retry = exc.transient or exc.error_code in {1, 2, 8, 10, 13, 16, 28}
                    if should_retry:
                        self._agiso_alert(
                            f"tradeinfo:{tid}",
                            "阿奇索订单查询失败（需人工核对）",
                            f"淘宝订单 {tid} 反查 TradeInfo 失败：{exc.message}",
                        )
                        return 503, "订单查询失败", {"status": "trade_info_error", "tid": tid}
                    return 200, "", {"status": "trade_info_error", "tid": tid}
                fetched_status = str(trade.get("Status") or "").strip()
                if fetched_status and fetched_status != "WAIT_SELLER_SEND_GOODS":
                    self.ledger.record_agiso_event(
                        source="webhook",
                        from_platform=from_platform,
                        aopic=aopic,
                        tid=tid,
                        oid=oid,
                        status="ignored_status",
                        detail=f"反查订单状态为 {fetched_status}，跳过自动发码",
                        payload_summary=self._summarize_agiso_payload(trade),
                    )
                    return 200, "", {"status": "ignored_status", "tid": tid, "trade_status": fetched_status}

            outcome = self.fulfill_agiso_trade(
                trade,
                source="webhook",
                from_platform=from_platform,
                aopic=aopic,
            )
            if outcome.get("retry_webhook"):
                return 503, outcome.get("detail", "发货暂不可用"), outcome
            return 200, "", outcome

        if aopic in (AOPIC_REFUND_CREATED, AOPIC_REFUND_SUCCESS):
            outcome = self.handle_agiso_refund(payload, aopic=aopic, from_platform=from_platform)
            return 200, "", outcome

        if aopic == AOPIC_REFUND_CLOSED:
            outcome = self.handle_agiso_refund_closed(payload, from_platform=from_platform)
            return 200, "", outcome

        if aopic == AOPIC_AUTO_SEND_SUCCESS:
            outcome = self.handle_agiso_sent_cards(payload, from_platform=from_platform)
            return 200, "", outcome

        self.ledger.record_agiso_event(
            source="webhook",
            from_platform=from_platform,
            aopic=aopic,
            tid=tid,
            oid=oid,
            status="ignored_aopic",
            detail=f"暂不处理的推送类型 aopic={aopic}",
            payload_summary=summary,
        )
        return 200, "", {"status": "ignored_aopic", "aopic": aopic, "tid": tid}

    def fulfill_agiso_trade(
        self,
        trade: dict[str, Any],
        *,
        source: str,
        from_platform: str = "TbAlds",
        aopic: Optional[int] = None,
    ) -> dict[str, Any]:
        tid = str(trade.get("Tid") or "").strip()
        buyer_nick = str(trade.get("BuyerNick") or "").strip()
        orders = trade.get("Orders") if isinstance(trade.get("Orders"), list) else []
        summary = self._summarize_agiso_payload(trade)
        if not tid:
            self.ledger.record_agiso_event(
                source=source,
                from_platform=from_platform,
                aopic=aopic,
                tid="",
                oid="",
                status="invalid_payload",
                detail="订单缺少 Tid",
                payload_summary=summary,
            )
            return {"status": "invalid_payload", "tid": "", "codes": []}

        existing_deliveries = self.ledger.list_agiso_deliveries_by_tid(tid)
        has_native_delivery = any(str(row.get("delivery_key") or "").startswith("native:") for row in existing_deliveries)
        if has_native_delivery:
            existing_codes = [row["code"] for row in existing_deliveries]
            detail = f"订单已存在原生卡密库绑定记录，跳过开放平台重复发码（{len(existing_codes)} 份）"
            self.ledger.record_agiso_event(
                source=source,
                from_platform=from_platform,
                aopic=aopic,
                tid=tid,
                oid="",
                status="already_bound_external",
                detail=detail,
                payload_summary=summary,
            )
            return {
                "status": "already_bound_external",
                "tid": tid,
                "codes": existing_codes,
                "deliveries": existing_deliveries,
                "retry_webhook": False,
            }
        if not existing_deliveries:
            external_codes = self.ledger.find_codes_by_external_order(tid)
            if external_codes:
                existing_codes = [row["code"] for row in external_codes]
                detail = f"订单已存在外部绑定兑换码（可能已由原生卡密库或人工发码），跳过开放平台重复发码（{len(existing_codes)} 份）"
                self.ledger.record_agiso_event(
                    source=source,
                    from_platform=from_platform,
                    aopic=aopic,
                    tid=tid,
                    oid="",
                    status="already_bound_external",
                    detail=detail,
                    payload_summary=summary,
                )
                return {
                    "status": "already_bound_external",
                    "tid": tid,
                    "codes": existing_codes,
                    "deliveries": [],
                    "retry_webhook": False,
                }

        rules = self.agiso_sku_rules(enabled_only=True)
        valid_skus = set(SKUS.keys())
        matched_deliveries: list[dict[str, Any]] = []
        refund_blocked = False
        unmapped_num_iids: list[str] = []
        oversized_oids: list[str] = []

        for order in orders:
            if not isinstance(order, dict):
                continue
            oid = str(order.get("Oid") or tid).strip()
            num_iid = str(order.get("NumIid") or "").strip()
            sku_id = str(order.get("SkuId") or "").strip()
            matched_rule = match_agiso_sku(order, rules, valid_sku_keys=valid_skus)
            if not matched_rule:
                unmapped_num_iids.append(num_iid or oid)
                continue
            try:
                qty = int(order.get("Num") or 1)
            except (TypeError, ValueError):
                qty = 1
            if qty < 1:
                qty = 1
            if qty > 50:
                oversized_oids.append(f"{oid}(qty={qty})")
                continue
            sku_key = matched_rule["sku_key"]
            sku = self.ledger.get_sku(sku_key)
            goods_no = sku.get("goods_no") if sku else None
            for seq in range(1, qty + 1):
                delivery_key = f"{tid}:{oid}:{seq}"
                remark = f"阿奇索自动发码(Oid={oid}, 序号={seq}/{qty})" if qty > 1 else f"阿奇索自动发码(Oid={oid})"
                _, delivery = self.ledger.ensure_agiso_delivery(
                    delivery_key=delivery_key,
                    tid=tid,
                    oid=oid,
                    seq=seq,
                    num_iid=num_iid,
                    sku_id=sku_id,
                    sku_key=sku_key,
                    buyer_nick=buyer_nick,
                    remark=remark,
                    goods_no=goods_no,
                    code_factory=lambda key=sku_key: self._new_code(key),
                )
                if delivery is None:
                    refund_blocked = True
                    break
                matched_deliveries.append(delivery)

        if oversized_oids:
            detail = f"子订单购买数量超安全阈值(>50)，已暂停自动发码：{', '.join(oversized_oids)}"
            self.ledger.record_agiso_event(
                source=source,
                from_platform=from_platform,
                aopic=aopic,
                tid=tid,
                oid="",
                status="quantity_limit_exceeded",
                detail=detail,
                payload_summary=summary,
            )
            self._agiso_alert(f"qty-limit:{tid}", "阿奇索大额数量订单需人工审核", f"淘宝订单 {tid}：{detail}")

        if not matched_deliveries:
            if refund_blocked:
                self.ledger.record_agiso_event(
                    source=source, from_platform=from_platform, aopic=aopic, tid=tid,
                    status="refund_blocked", detail="存在未关闭或已成功的退款，跳过自动制码", payload_summary=summary,
                )
                return {"status": "refund_blocked", "tid": tid, "codes": [], "retry_webhook": False}
            detail = f"未命中任何 SKU 映射规则，已安全忽略（num_iids={','.join(sorted(set(unmapped_num_iids))) or '-'}）"
            self.ledger.record_agiso_event(
                source=source,
                from_platform=from_platform,
                aopic=aopic,
                tid=tid,
                oid="",
                status="ignored_unmapped",
                detail=detail,
                payload_summary=summary,
            )
            return {
                "status": "ignored_unmapped",
                "tid": tid,
                "codes": [],
                "unmapped_count": len(unmapped_num_iids),
                "retry_webhook": False,
            }

        return self._dispatch_agiso_trade_delivery(
            tid,
            source=source,
            from_platform=from_platform,
            aopic=aopic,
            payload_summary=summary,
            force_retry=False,
        )

    def _dispatch_agiso_trade_delivery(
        self,
        tid: str,
        *,
        source: str,
        from_platform: str,
        aopic: Optional[int],
        payload_summary: str = "",
        force_retry: bool = False,
    ) -> dict[str, Any]:
        claimed = self.ledger.claim_agiso_trade_delivery(tid, force_retry=force_retry)
        if not claimed:
            existing = self.ledger.list_agiso_deliveries_by_tid(tid)
            codes = [item["code"] for item in existing]
            active = [item for item in existing if item["delivery_status"] != "revoked"]
            if existing and not active:
                self.ledger.record_agiso_event(
                    source=source,
                    from_platform=from_platform,
                    aopic=aopic,
                    tid=tid,
                    oid="",
                    status="already_revoked",
                    detail=f"订单关联兑换码已作废，跳过重复发货（{len(codes)} 份）",
                    payload_summary=payload_summary,
                )
                return {"status": "already_revoked", "tid": tid, "codes": codes, "deliveries": existing, "retry_webhook": False}
            if any(self.ledger.has_active_agiso_refund(tid, oid) for oid in {item["oid"] for item in active}):
                self.ledger.record_agiso_event(
                    source=source,
                    from_platform=from_platform,
                    aopic=aopic,
                    tid=tid,
                    status="refund_blocked",
                    detail="存在未关闭或已成功的退款，跳过自动发码",
                    payload_summary=payload_summary,
                )
                return {"status": "refund_blocked", "tid": tid, "codes": [], "retry_webhook": False}
            if active and all(item["delivery_status"] == "delivered" for item in active):
                self.ledger.record_agiso_event(
                    source=source,
                    from_platform=from_platform,
                    aopic=aopic,
                    tid=tid,
                    oid="",
                    status="already_delivered",
                    detail=f"订单已发货，幂等跳过（{len(codes)} 份）",
                    payload_summary=payload_summary,
                )
                return {"status": "already_delivered", "tid": tid, "codes": codes, "deliveries": existing, "retry_webhook": False}
            self.ledger.record_agiso_event(
                source=source,
                from_platform=from_platform,
                aopic=aopic,
                tid=tid,
                oid="",
                status="in_flight",
                detail="订单正在发货处理中，并发重复请求已跳过",
                payload_summary=payload_summary,
            )
            return {"status": "in_flight", "tid": tid, "codes": codes, "deliveries": existing, "retry_webhook": False}

        codes = [item["code"] for item in claimed]
        if not self.agiso or not getattr(self.agiso, "is_ready", False):
            error_text = "AGISO_ACCESS_TOKEN_MISSING"
            updated = self.ledger.update_agiso_trade_deliveries(
                tid,
                {"delivery_status": "failed", "last_error": error_text},
                codes=codes,
            )
            self.ledger.record_agiso_event(
                source=source,
                from_platform=from_platform,
                aopic=aopic,
                tid=tid,
                oid="",
                status="delivery_failed",
                detail="已生成兑换码但未配置 AccessToken，无法调用阿奇索发货接口",
                payload_summary=payload_summary,
            )
            self._agiso_alert(
                f"delivery-token:{tid}",
                "阿奇索自动发货失败（需人工处理）",
                f"淘宝订单 {tid} 已生成兑换码 {', '.join(codes)}，但未配置 AccessToken，无法自动写入发货结果和标记发货。",
            )
            return {
                "status": "failed",
                "tid": tid,
                "codes": codes,
                "deliveries": updated,
                "errors": [error_text],
                "detail": error_text,
                "retry_webhook": False,
            }

        result_created = all(bool(row["result_created"]) for row in claimed)
        dummy_sent = all(bool(row["dummy_sent"]) for row in claimed)
        card_sent = all(bool(row["card_sent"]) for row in claimed)
        ww_sent = all(bool(row["ww_sent"]) for row in claimed)
        errors: list[str] = []
        transient_core_failure = False

        err16_exc: Optional[AgisoError] = None
        if self.settings.agiso_auto_create_result and not result_created:
            content = build_create_order_result_content(claimed, SKUS, self.settings.public_base_url)
            try:
                self.agiso.create_order_result(tid, content, alds_type=1)
                result_created = True
                self.ledger.update_agiso_trade_deliveries(tid, {"result_created": 1}, codes=codes)
            except AgisoError as exc:
                errors.append(f"CreateOrderResult: {exc.message}")
                transient_core_failure = transient_core_failure or exc.transient
                if err16_exc is None and self._is_agiso_error_16(exc):
                    err16_exc = exc

        if self.settings.agiso_auto_dummy_send and not dummy_sent and (result_created or not self.settings.agiso_auto_create_result):
            try:
                self.agiso.logistics_dummy_send([tid])
                dummy_sent = True
                self.ledger.update_agiso_trade_deliveries(tid, {"dummy_sent": 1}, codes=codes)
            except AgisoError as exc:
                errors.append(f"LogisticsDummySend: {exc.message}")
                transient_core_failure = transient_core_failure or exc.transient
                if err16_exc is None and self._is_agiso_error_16(exc):
                    err16_exc = exc

        if self.settings.agiso_auto_send_tb_card and not card_sent and result_created:
            try:
                self.agiso.send_tb_app_card(tid)
                card_sent = True
                self.ledger.update_agiso_trade_deliveries(tid, {"card_sent": 1}, codes=codes)
            except AgisoError as exc:
                errors.append(f"SendTbAppCard: {exc.message}")
                if err16_exc is None and self._is_agiso_error_16(exc):
                    err16_exc = exc

        if self.settings.agiso_auto_send_ww_msg and not ww_sent:
            msg = format_trade_delivery_message(claimed, SKUS, self.settings.public_base_url)
            try:
                self.agiso.send_ww_msg(tid, msg)
                ww_sent = True
                self.ledger.update_agiso_trade_deliveries(tid, {"ww_sent": 1}, codes=codes)
            except AgisoError as exc:
                errors.append(f"WwMsg/Send: {exc.message}")
                if err16_exc is None and self._is_agiso_error_16(exc):
                    err16_exc = exc

        progress = {
            "result_created": int(result_created), "dummy_sent": int(dummy_sent),
            "card_sent": int(card_sent), "ww_sent": int(ww_sent),
        }
        final_status = self._agiso_delivery_status(progress)
        last_error = None
        if final_status != "delivered":
            last_error = "; ".join(errors)[:450] or ("部分发货步骤未完成" if final_status == "partial" else "发货失败")
        updated = self.ledger.update_agiso_trade_deliveries(
            tid, {**progress, "delivery_status": final_status, "last_error": last_error}, codes=codes,
        )
        if final_status != "delivered" and err16_exc is not None:
            self._record_agiso_error_event(
                exc=err16_exc,
                source=source,
                from_platform=from_platform,
                aopic=aopic,
                tid=tid,
                oid="",
                status=final_status,
                detail=last_error or err16_exc.message,
                payload_summary=payload_summary,
            )
        else:
            self.ledger.record_agiso_event(
                source=source,
                from_platform=from_platform,
                aopic=aopic,
                tid=tid,
                oid="",
                status=final_status,
                detail=last_error or f"自动发货完成（{len(codes)} 份）",
                payload_summary=payload_summary,
            )
        if final_status != "delivered":
            self._agiso_alert(
                f"delivery:{tid}:{final_status}",
                "阿奇索自动发货异常（需人工处理）",
                (
                    f"淘宝订单 {tid} 自动发货状态：{final_status}\n"
                    f"已生成兑换码：{', '.join(codes)}\n"
                    f"步骤状态：结果={result_created}, 虚拟发货={dummy_sent}, 手淘卡片={card_sent}, 旺旺消息={ww_sent}\n"
                    f"错误详情：{last_error}"
                ),
            )
        return {
            "status": final_status,
            "tid": tid,
            "codes": codes,
            "deliveries": updated,
            "errors": errors,
            "detail": last_error or "",
            "retry_webhook": final_status == "failed" and transient_core_failure,
        }

    def _agiso_delivery_status(self, progress: dict[str, Any]) -> str:
        required = {
            "result_created": self.settings.agiso_auto_create_result,
            "dummy_sent": self.settings.agiso_auto_dummy_send,
            "card_sent": self.settings.agiso_auto_send_tb_card and self.settings.agiso_auto_create_result,
            "ww_sent": self.settings.agiso_auto_send_ww_msg,
        }
        if all(progress[step] for step, enabled in required.items() if enabled):
            return "delivered"
        return "partial" if any(progress[step] for step in required) else "failed"

    def handle_agiso_refund(
        self,
        payload: dict[str, Any],
        *,
        aopic: int,
        from_platform: str = "TbAlds",
    ) -> dict[str, Any]:
        tid = str(payload.get("Tid") or "").strip()
        oid = str(payload.get("Oid") or "").strip()
        refund_id = str(payload.get("RefundId") or "").strip()
        refund_fee = str(payload.get("RefundFee") or "").strip()
        summary = self._summarize_agiso_payload(payload)

        event_id, tid, candidate_codes = self.ledger.receive_agiso_refund(tid, oid, from_platform, aopic, summary)
        if not candidate_codes:
            return {"status": "refund_no_code", "tid": tid, "oid": oid, "refund_id": refund_id}

        revoked_codes: list[str] = []
        already_revoked: list[str] = []
        alerted_codes: list[str] = []

        for code in candidate_codes:
            outcome, row = self.ledger.apply_agiso_refund(
                code, tid, oid, event_id, self.settings.agiso_auto_revoke_on_refund,
            )
            if outcome == "revoked":
                revoked_codes.append(code)
                continue
            if outcome == "already_revoked":
                already_revoked.append(code)
                continue
            if outcome != "alert":
                continue
            alerted_codes.append(code)
            is_unused = row["status"] == "unused"
            subject = (
                "淘宝退款需人工处理（未开启自动作废）"
                if is_unused
                else "淘宝退款需人工处理（兑换码已使用）"
            )
            self._agiso_alert(
                f"refund-used:{code}:{refund_id or aopic}",
                subject,
                (
                    f"淘宝订单 {tid}（子订单 {oid or '-'}，退款单 {refund_id or '-'}，退款金额 {refund_fee or '-'}）收到退款通知（aopic={aopic}），\n"
                    f"但对应兑换码 {code} 当前状态为 {row['status']}（买家邮箱：{row.get('buyer_email') or row.get('buyer_email_masked') or '-'}，"
                    f"上游单号：{row.get('upstream_order_code') or '-'}），系统未自动作废，请立即人工核对。"
                ),
            )

        if alerted_codes:
            event_status = "refund_alert_sent"
            detail = f"已核对退款：自动作废 {len(revoked_codes)} 个，需人工处理 {len(alerted_codes)} 个（{','.join(alerted_codes)}）"
        elif revoked_codes:
            event_status = "refund_revoked"
            detail = f"买家未提货，已自动作废兑换码：{','.join(revoked_codes)}"
        elif already_revoked:
            event_status = "refund_already_revoked"
            detail = f"相关兑换码此前已作废：{','.join(already_revoked)}"
        else:
            event_status = "refund_ignored"
            detail = "退款申请已关闭或无可处理的关联码，跳过本次通知"

        self.ledger.finish_agiso_refund(event_id, event_status, detail)
        return {
            "status": event_status,
            "tid": tid,
            "oid": oid,
            "refund_id": refund_id,
            "revoked_codes": revoked_codes,
            "already_revoked": already_revoked,
            "alerted_codes": alerted_codes,
        }

    def handle_agiso_refund_closed(
        self,
        payload: dict[str, Any],
        *,
        from_platform: str = "TbAlds",
    ) -> dict[str, Any]:
        tid = str(payload.get("Tid") or "").strip()
        oid = str(payload.get("Oid") or "").strip()
        refund_id = str(payload.get("RefundId") or "").strip()
        refund_fee = str(payload.get("RefundFee") or "").strip()
        summary = self._summarize_agiso_payload(payload)

        event_id, tid, candidate_codes = self.ledger.receive_agiso_refund(
            tid, oid, from_platform, AOPIC_REFUND_CLOSED, summary,
        )
        if not candidate_codes:
            return {"status": "refund_close_no_code", "tid": tid, "oid": oid, "refund_id": refund_id}

        refund_succeeded = self.ledger.has_agiso_refund_success(tid, oid)
        allowed_reasons: set[str] = set()
        if tid:
            allowed_reasons.add(f"agiso_refund:{AOPIC_REFUND_CREATED}:{tid}")
        if refund_id:
            allowed_reasons.add(f"agiso_refund:{AOPIC_REFUND_CREATED}:{refund_id}")

        restored_codes: list[str] = []
        already_active: list[str] = []
        alerted_codes: list[str] = []

        for code in candidate_codes:
            row = self.ledger.get_code(code)
            if not row:
                continue
            if row["status"] != "revoked":
                already_active.append(code)
                continue
            latest_audit = self.ledger.latest_revoke_audit(code)
            audit_reason = (latest_audit.get("reason") or "") if latest_audit else ""
            can_auto_restore = (
                self.settings.agiso_auto_restore_on_refund_close
                and not refund_succeeded
                and (row.get("last_error_code") or "") == "REFUNDED"
                and row.get("submitted_at") is None
                and row.get("upstream_order_code") is None
                and audit_reason in allowed_reasons
            )
            if can_auto_restore:
                changed = self.ledger.restore_agiso_refund(
                    code, tid, oid, refund_id, latest_audit["event_id"], self._agiso_delivery_status,
                )
                if changed:
                    restored_codes.append(code)
                    continue
                refreshed = self.ledger.get_code(code)
                if refreshed and refreshed["status"] != "revoked":
                    already_active.append(code)
                    continue

            alerted_codes.append(code)
            self._agiso_alert(
                f"refund-close-manual:{code}:{refund_id or tid}",
                "淘宝买家撤销退款需人工核对（兑换码未自动恢复）",
                (
                    f"淘宝订单 {tid}（子订单 {oid or '-'}，退款单 {refund_id or '-'}，退款金额 {refund_fee or '-'}）收到撤销退款通知（aopic=32768），\n"
                    f"但兑换码 {code} 当前为已作废状态（最近作废原因：{audit_reason or '-'}，错误码：{row.get('last_error_code') or '-'}），\n"
                    f"未满足安全自动恢复条件（auto_restore={self.settings.agiso_auto_restore_on_refund_close}，refund_success={refund_succeeded}），请人工核对。"
                ),
            )

        if alerted_codes:
            event_status = "refund_close_manual_review"
            detail = f"撤销退款核对完成：自动恢复 {len(restored_codes)} 个，需人工核对 {len(alerted_codes)} 个（{','.join(alerted_codes)}）"
        elif restored_codes:
            event_status = "refund_close_restored"
            detail = f"买家已撤销退款，自动恢复兑换码：{','.join(restored_codes)}"
        else:
            event_status = "refund_close_noop"
            detail = f"撤销退款关联兑换码已处于可用或处理中状态：{','.join(already_active)}"

        self.ledger.finish_agiso_refund(event_id, event_status, detail)
        return {
            "status": event_status,
            "tid": tid,
            "oid": oid,
            "refund_id": refund_id,
            "restored_codes": restored_codes,
            "already_active": already_active,
            "alerted_codes": alerted_codes,
        }

    def handle_agiso_sent_cards(self, payload: dict[str, Any], *, from_platform: str = "TbAlds") -> dict[str, Any]:
        tid = str(payload.get("Tid") or "").strip()
        buyer_nick = str(payload.get("BuyerNick") or "").strip()
        summary = self._summarize_agiso_payload(payload)
        extracted = extract_sent_card_entries(payload)
        bound: list[str] = []
        bound_sku_keys: set[str] = set()
        newly_bound_oids: set[str] = set()
        already_bound: list[str] = []
        unmatched: list[str] = []
        conflicts: list[str] = []

        for entry in extracted:
            code = entry["code"]
            entry_oid = entry["oid"] or tid
            if not tid:
                unmatched.append(code)
                continue
            result = self.ledger.bind_code_external_order(code, tid, reason="agiso_card_bound")
            if result in ("bound", "already_bound"):
                code_row = self.ledger.get_code(code)
                if code_row:
                    self.ledger.record_agiso_native_delivery(
                        tid=tid,
                        oid=entry_oid,
                        code=code,
                        sku_key=code_row["sku_key"],
                        buyer_nick=buyer_nick,
                        num_iid=entry["num_iid"],
                        sku_id=entry["sku_id"],
                        delivery_status="revoked" if code_row["status"] == "revoked" else "delivered",
                    )
                if result == "bound":
                    bound.append(code)
                    if code_row:
                        bound_sku_keys.add(code_row["sku_key"])
                    newly_bound_oids.add(entry_oid)
                else:
                    already_bound.append(code)
            elif result == "conflict":
                conflicts.append(code)
            else:
                unmatched.append(code)

        if conflicts:
            self._agiso_alert(
                f"cards-conflict:{tid}:{','.join(sorted(conflicts))}",
                "阿奇索自动发卡发现兑换码冲突（需人工处理）",
                (
                    f"淘宝订单 {tid} 收到自动发货成功推送（aopic=2048），但以下兑换码此前已绑定其他订单号：{', '.join(conflicts)}。\n"
                    "请立即核查阿奇索卡密库存是否存在重复卡密或误导入，避免一码多发。"
                ),
            )

        status = "cards_bound" if bound else ("cards_conflict" if conflicts else "cards_noop")
        detail = f"解析出 {len(extracted)} 个兑换码：新绑定 {len(bound)}，已绑定 {len(already_bound)}，冲突 {len(conflicts)}，未知 {len(unmatched)}"
        self.ledger.record_agiso_event(
            source="webhook",
            from_platform=from_platform,
            aopic=AOPIC_AUTO_SEND_SUCCESS,
            tid=tid,
            oid="",
            status=status,
            detail=detail,
            payload_summary=summary,
        )

        replayed_refunds: list[dict[str, Any]] = []
        if tid and newly_bound_oids:
            seen_refund_events: set[int] = set()
            seen_refund_keys: set[tuple[int, str, str]] = set()
            for entry_oid in sorted(newly_bound_oids):
                for pending in self.ledger.find_pending_unmatched_refund(tid, entry_oid):
                    ev_id = int(pending["event_id"])
                    if ev_id in seen_refund_events:
                        continue
                    seen_refund_events.add(ev_id)
                    pending_aopic = int(pending["aopic"])
                    replay_oid = str(pending.get("oid") or "").strip()
                    replay_refund_id = pending["refund_id"]
                    dedupe_key = (pending_aopic, replay_oid, replay_refund_id)
                    if dedupe_key in seen_refund_keys:
                        continue
                    seen_refund_keys.add(dedupe_key)
                    replay_payload = {
                        "Tid": tid,
                        "Oid": replay_oid,
                        "RefundId": replay_refund_id,
                    }
                    replayed_refunds.append(
                        self.handle_agiso_refund(
                            replay_payload,
                            aopic=pending_aopic,
                            from_platform=pending.get("from_platform") or from_platform,
                        )
                    )

        return {
            "status": status,
            "tid": tid,
            "bound_codes": bound,
            "bound_sku_keys": sorted(bound_sku_keys),
            "already_bound": already_bound,
            "conflicts": conflicts,
            "unmatched": unmatched,
            "replayed_refunds": replayed_refunds,
        }

    def sync_agiso_orders(self, *, lookback_minutes: int = 60, page_size: int = 50, max_pages: int = 5) -> dict[str, Any]:
        if not self.agiso or not getattr(self.agiso, "is_ready", False):
            raise AgisoError("Agiso API credentials are not configured", status_code=503)
        tz_cn = timezone(timedelta(hours=8))
        start_str = (datetime.now(tz_cn) - timedelta(minutes=lookback_minutes)).strftime("%Y-%m-%d %H:%M:%S")
        fetched = 0
        fulfilled = 0
        skipped = 0
        failed = 0
        items: list[dict[str, Any]] = []

        for page_no in range(1, max_pages + 1):
            trades = self.agiso.trades_buyer_pay(start_str, page_no=page_no, page_size=page_size)
            fetched += len(trades)
            for trade in trades:
                status_str = str(trade.get("Status") or "").strip()
                if status_str and status_str != "WAIT_SELLER_SEND_GOODS":
                    skipped += 1
                    continue
                outcome = self.fulfill_agiso_trade(trade, source="poll", from_platform="TbAlds", aopic=None)
                items.append({"tid": outcome.get("tid"), "status": outcome.get("status"), "codes": outcome.get("codes", [])})
                if outcome.get("status") == "delivered":
                    fulfilled += 1
                elif outcome.get("status") in {"failed", "partial"}:
                    failed += 1
                else:
                    skipped += 1
            if len(trades) < page_size:
                break
        return {
            "modify_time_start": start_str,
            "fetched": fetched,
            "fulfilled": fulfilled,
            "skipped": skipped,
            "failed": failed,
            "items": items,
        }

    def retry_agiso_order(self, tid: str, *, fetch_from_agiso: bool = True) -> Optional[dict[str, Any]]:
        clean_tid = tid.strip()
        existing = self.ledger.list_agiso_deliveries_by_tid(clean_tid)
        if not existing:
            if not fetch_from_agiso:
                return None
            if not self.agiso or not getattr(self.agiso, "is_ready", False):
                raise AgisoError("Agiso API credentials are not configured", status_code=503)
            trade = self.agiso.trade_info(clean_tid)
            fetched_status = str(trade.get("Status") or "").strip()
            if fetched_status and fetched_status != "WAIT_SELLER_SEND_GOODS":
                self.ledger.record_agiso_event(
                    source="admin_retry",
                    from_platform="TbAlds",
                    aopic=None,
                    tid=clean_tid,
                    oid="",
                    status="ignored_status",
                    detail=f"反查订单状态为 {fetched_status}，仅处理 WAIT_SELLER_SEND_GOODS",
                    payload_summary=self._summarize_agiso_payload(trade),
                )
                return {
                    "status": "ignored_status",
                    "tid": clean_tid,
                    "trade_status": fetched_status,
                    "codes": [],
                }
            return self.fulfill_agiso_trade(trade, source="admin_retry", from_platform="TbAlds", aopic=None)
        if any(str(row.get("delivery_key") or "").startswith("native:") for row in existing):
            return {
                "status": "already_bound_external",
                "tid": clean_tid,
                "codes": [row["code"] for row in existing],
                "deliveries": existing,
            }
        return self._dispatch_agiso_trade_delivery(
            clean_tid,
            source="admin_retry",
            from_platform="TbAlds",
            aopic=None,
            force_retry=True,
        )

    def get_agiso_remote_skus(self, num_iids: list[str]) -> list[dict[str, Any]]:
        if not self.agiso or not getattr(self.agiso, "is_ready", False):
            raise AgisoError("Agiso API credentials are not configured", status_code=503)
        cleaned = [item.strip() for item in num_iids if item and item.strip()]
        if not cleaned:
            raise ValueError("NUM_IIDS_REQUIRED")
        return self.agiso.item_skus_get(cleaned)

    def push_agiso_cards(
        self,
        *,
        sku_key: str,
        cpc_id: int,
        count: int,
        batch_label: str = "",
        is_use_first: bool = False,
        allow_replace: bool = False,
        source: str = "admin_push_cards",
    ) -> dict[str, Any]:
        if count < 1 or count > 500:
            raise ValueError("COUNT_OUT_OF_RANGE")
        if sku_key not in SKUS:
            raise ValueError("UNKNOWN_SKU")
        if not self.agiso or not getattr(self.agiso, "is_ready", False):
            raise AgisoError("Agiso API credentials are not configured", status_code=503)

        batch_id = "AG" + datetime.now().strftime("%Y%m%d%H%M%S") + secrets.token_hex(2).upper()
        sku = self.ledger.get_sku(sku_key)
        goods_no = sku.get("goods_no") if sku else None
        with self._product_lock((sku or {}).get("product_id")):
            codes = self._generate_unique_codes(sku_key, count)
            self._persist_batch(
                batch_id=batch_id,
                sku_key=sku_key,
                channel="taobao",
                goods_no=goods_no,
                label=batch_label or f"agiso-cpc-{cpc_id}",
                codes=codes,
                remark=f"阿奇索卡密库推送(cpcId={cpc_id}, batch={batch_id})",
                audit_reason="agiso_push_cards_issued",
            )
            lines = [f"{build_redeem_url(self.settings.public_base_url, code)},{code}" for code in codes]
            try:
                agiso_result = self.agiso.card_pwd_add(
                    cpc_id,
                    lines,
                    is_use_first=is_use_first,
                    allow_replace=allow_replace,
                    summary=batch_label or batch_id,
                )
            except AgisoError as exc:
                if not exc.transient and exc.status_code == 200:
                    for code in codes:
                        self.ledger.transition(
                            code,
                            "revoked",
                            "agiso_push_cards_failed",
                            {"last_error_code": "AGISO_PUSH_FAILED", "last_error_message": exc.message},
                            ("unused",),
                        )
                self._record_agiso_error_event(
                    exc=exc,
                    source=source,
                    from_platform="TbAlds",
                    aopic=None,
                    tid="",
                    oid="",
                    status="push_cards_failed",
                    detail=f"batch={batch_id}, cpcId={cpc_id}: {exc.message}",
                )
                raise

            def _to_int(value: Any) -> int:
                try:
                    return int(value or 0)
                except (TypeError, ValueError):
                    return 0

            add_success = _to_int(agiso_result.get("AddSuccessCount"))
            add_fail = _to_int(agiso_result.get("AddFailCount"))
            replace_success = _to_int(agiso_result.get("ReplaceUnSoldSuccessCount")) + _to_int(
                agiso_result.get("ReplaceSoldSuccessCount")
            )
            replace_fail = _to_int(agiso_result.get("ReplaceFailCount"))
            total_success = add_success + replace_success
            total_fail = add_fail + replace_fail
            result_msg = str(agiso_result.get("ResultMsg") or "").strip()

            if total_success == 0 and (total_fail > 0 or ("AddSuccessCount" in agiso_result and count > 0)):
                error_detail = (
                    f"Agiso CardPwd/Add 全部失败 (cpcId={cpc_id}, fail={total_fail}, msg={result_msg or 'AddSuccessCount=0'})"
                )
                for code in codes:
                    self.ledger.transition(
                        code,
                        "revoked",
                        "agiso_push_cards_failed",
                        {"last_error_code": "AGISO_PUSH_FAILED", "last_error_message": error_detail},
                        ("unused",),
                    )
                self.ledger.record_agiso_event(
                    source=source,
                    from_platform="TbAlds",
                    aopic=None,
                    tid="",
                    oid="",
                    status="push_cards_failed",
                    detail=f"batch={batch_id}, {error_detail}",
                )
                raise AgisoError(error_detail, status_code=200, transient=False, data=agiso_result)

        if total_fail > 0:
            partial_detail = (
                f"batch={batch_id}, cpcId={cpc_id}, success={total_success}, fail={total_fail}, msg={result_msg or '-'}"
            )
            self.ledger.record_agiso_event(
                source=source,
                from_platform="TbAlds",
                aopic=None,
                tid="",
                oid="",
                status="push_cards_partial",
                detail=partial_detail,
            )
            self._agiso_alert(
                f"push-partial:{batch_id}",
                "阿奇索卡密库推卡部分失败（需人工核对）",
                (
                    f"SKU {sku_key}（卡种 cpcId={cpc_id}，批次 {batch_id}）共生成 {count} 个码，"
                    f"阿奇索入库成功 {total_success} 个、失败 {total_fail} 个（ResultMsg={result_msg or '-'}）。\n"
                    "为避免误作废已入库的码，本次未自动回滚，请去阿奇索卡密库核对缺失卡密。"
                ),
            )
            return {
                "batch_id": batch_id,
                "sku_key": sku_key,
                "cpc_id": cpc_id,
                "count": count,
                "codes": codes,
                "partial_failure": True,
                "add_success_count": add_success,
                "add_fail_count": add_fail,
                "replace_fail_count": replace_fail,
                "agiso_result": agiso_result,
            }

        self.ledger.record_agiso_event(
            source=source,
            from_platform="TbAlds",
            aopic=None,
            tid="",
            oid="",
            status="push_cards_ok",
            detail=f"batch={batch_id}, cpcId={cpc_id}, count={count}, added={total_success}",
        )
        return {
            "batch_id": batch_id,
            "sku_key": sku_key,
            "cpc_id": cpc_id,
            "count": count,
            "codes": codes,
            "partial_failure": False,
            "add_success_count": add_success,
            "add_fail_count": add_fail,
            "replace_fail_count": replace_fail,
            "agiso_result": agiso_result,
        }

    @staticmethod
    def _parse_storage_map(storage_rows: list[dict[str, Any]]) -> dict[int, int]:
        qty_by_cpc: dict[int, int] = {}
        for entry in storage_rows:
            if not isinstance(entry, dict):
                continue
            raw_id = entry.get("IdNo") if "IdNo" in entry else entry.get("idNo")
            raw_qty = entry.get("Qty") if "Qty" in entry else entry.get("qty")
            if raw_id is None:
                continue
            try:
                qty_by_cpc[int(str(raw_id).strip())] = int(raw_qty or 0)
            except (TypeError, ValueError):
                continue
        return qty_by_cpc

    def get_agiso_card_stock(self, sku_keys: Optional[list[str]] = None) -> dict[str, Any]:
        if not self.agiso or not getattr(self.agiso, "is_ready", False):
            raise AgisoError("Agiso API credentials are not configured", status_code=503)
        rules = self.agiso_restock_rules(enabled_only=False)
        if sku_keys:
            wanted = {item.strip() for item in sku_keys if item and item.strip()}
            rules = [rule for rule in rules if rule["sku_key"] in wanted]
        if not rules:
            return {"restock_enabled": self.settings.agiso_restock_enabled, "items": []}
        cpc_ids = list(dict.fromkeys(rule["cpc_id"] for rule in rules))
        storage_rows = self.agiso.card_pwd_category_get_storage(cpc_ids)
        qty_by_cpc = self._parse_storage_map(storage_rows)
        items: list[dict[str, Any]] = []
        for rule in rules:
            cpc_id = rule["cpc_id"]
            found = cpc_id in qty_by_cpc
            current_qty = qty_by_cpc.get(cpc_id) if found else None
            planned_push = 0
            if found and current_qty is not None and rule["enabled"] and current_qty <= rule["min_stock"]:
                planned_push = min(max(0, rule["target_stock"] - current_qty), rule["max_push"])
            sku_key = rule["sku_key"]
            items.append(
                {
                    "sku_key": sku_key,
                    "sku_title": (SKUS.get(sku_key) or {}).get("title") or sku_key,
                    "cpc_id": cpc_id,
                    "enabled": rule["enabled"],
                    "min_stock": rule["min_stock"],
                    "target_stock": rule["target_stock"],
                    "max_push": rule["max_push"],
                    "current_qty": current_qty,
                    "storage_found": found,
                    "needs_restock": planned_push > 0,
                    "planned_push": planned_push,
                    "local_unused_taobao": self._count(
                        "sku_key=? AND channel='taobao' AND status='unused'",
                        (sku_key,),
                    ),
                    "local_in_stock_taobao": self._count(
                        "sku_key=? AND channel='taobao' AND status='unused' AND COALESCE(TRIM(external_order_id), '') = ''",
                        (sku_key,),
                    ),
                    "local_dispatched_unused_taobao": self._count(
                        "sku_key=? AND channel='taobao' AND status='unused' AND COALESCE(TRIM(external_order_id), '') <> ''",
                        (sku_key,),
                    ),
                }
            )
        return {"restock_enabled": self.settings.agiso_restock_enabled, "items": items}

    def check_and_restock_agiso_cards(
        self,
        *,
        sku_keys: Optional[list[str]] = None,
        dry_check: bool = False,
        trigger: str = "manual",
    ) -> dict[str, Any]:
        with self._restock_lock:
            if not self.agiso or not getattr(self.agiso, "is_ready", False):
                raise AgisoError("Agiso API credentials are not configured", status_code=503)
            cooldown_rem = self.agiso_error16_cooldown_remaining()
            if trigger != "manual" and cooldown_rem > 0:
                return {
                    "trigger": trigger,
                    "dry_check": dry_check,
                    "checked": 0,
                    "restocked": 0,
                    "total_pushed": 0,
                    "cooldown_active": True,
                    "cooldown_remaining_seconds": int(cooldown_rem),
                    "errors": [],
                    "items": [],
                }
            rules = self.agiso_restock_rules(enabled_only=True)
            if sku_keys:
                wanted = {item.strip() for item in sku_keys if item and item.strip()}
                rules = [rule for rule in rules if rule["sku_key"] in wanted]
            if not rules:
                return {
                    "trigger": trigger,
                    "dry_check": dry_check,
                    "checked": 0,
                    "restocked": 0,
                    "total_pushed": 0,
                    "errors": [],
                    "items": [],
                }

            hour_bucket = datetime.now(timezone.utc).strftime("%Y%m%d%H")
            cpc_ids = list(dict.fromkeys(rule["cpc_id"] for rule in rules))
            try:
                storage_rows = self.agiso.card_pwd_category_get_storage(cpc_ids)
            except AgisoError as exc:
                logger.warning(
                    "agiso restock storage query failed trigger=%s cpc_ids=%s detail=%s",
                    trigger,
                    cpc_ids,
                    exc.message,
                )
                self._record_agiso_error_event(
                    exc=exc,
                    source=f"restock:{trigger}",
                    from_platform="TbAlds",
                    aopic=None,
                    tid="",
                    oid="",
                    status="restock_storage_error",
                    detail=exc.message,
                )
                raise

            qty_by_cpc = self._parse_storage_map(storage_rows)
            restocked = 0
            total_pushed = 0
            errors: list[str] = []
            items: list[dict[str, Any]] = []
            upstream_catalog_loaded = False
            upstream_catalog: Optional[dict[str, Any]] = None
            upstream_catalog_error: Optional[str] = None
            planned_by_product: dict[str, int] = {}

            for rule in rules:
                sku_key = rule["sku_key"]
                cpc_id = rule["cpc_id"]
                if cpc_id not in qty_by_cpc:
                    msg = f"{sku_key}(cpcId={cpc_id}) 未出现在 GetStorage 返回结果中"
                    errors.append(msg)
                    self._agiso_alert(
                        f"restock-missing-cpc:{cpc_id}:{hour_bucket}",
                        "阿奇索自动补卡未找到对应卡种（需人工排查）",
                        f"自动补卡规则配置了 {sku_key} -> cpcId={cpc_id}，但阿奇索库存查询未返回该卡种，请核对卡种 ID 是否正确。",
                    )
                    items.append(
                        {
                            "sku_key": sku_key,
                            "cpc_id": cpc_id,
                            "current_qty": None,
                            "min_stock": rule["min_stock"],
                            "target_stock": rule["target_stock"],
                            "action": "missing_cpc",
                            "pushed_count": 0,
                            "error": msg,
                        }
                    )
                    continue

                current_qty = qty_by_cpc[cpc_id]
                if current_qty > rule["min_stock"]:
                    items.append(
                        {
                            "sku_key": sku_key,
                            "cpc_id": cpc_id,
                            "current_qty": current_qty,
                            "min_stock": rule["min_stock"],
                            "target_stock": rule["target_stock"],
                            "action": "sufficient",
                            "pushed_count": 0,
                        }
                    )
                    continue

                needed = min(max(0, rule["target_stock"] - current_qty), rule["max_push"])
                if needed <= 0:
                    items.append(
                        {
                            "sku_key": sku_key,
                            "cpc_id": cpc_id,
                            "current_qty": current_qty,
                            "min_stock": rule["min_stock"],
                            "target_stock": rule["target_stock"],
                            "action": "noop",
                            "pushed_count": 0,
                        }
                    )
                    continue

                if not upstream_catalog_loaded:
                    upstream_catalog, upstream_catalog_error = self._fetch_restock_upstream_catalog()
                    upstream_catalog_loaded = True
                sku_row = self.ledger.get_sku(sku_key)
                pid_key = str((sku_row or {}).get("product_id") or "").strip() or sku_key
                with self._product_lock((sku_row or {}).get("product_id")):
                    cap, block_reason, upstream_meta = self._evaluate_upstream_restock_limit(
                        sku_key,
                        upstream_catalog,
                        planned_for_product=planned_by_product.get(pid_key, 0),
                    )
                    if block_reason:
                        if block_reason == "upstream_catalog_unavailable" and upstream_catalog_error:
                            errors.append(f"{sku_key}(cpcId={cpc_id}) 上游商品校验失败: {upstream_catalog_error}")
                        items.append(
                            {
                                "sku_key": sku_key,
                                "cpc_id": cpc_id,
                                "current_qty": current_qty,
                                "min_stock": rule["min_stock"],
                                "target_stock": rule["target_stock"],
                                "action": "upstream_blocked",
                                "block_reason": block_reason,
                                "pushed_count": 0,
                                **upstream_meta,
                            }
                        )
                        continue
                    if cap is not None:
                        needed = min(needed, cap)
                        if needed <= 0:
                            items.append(
                                {
                                    "sku_key": sku_key,
                                    "cpc_id": cpc_id,
                                    "current_qty": current_qty,
                                    "min_stock": rule["min_stock"],
                                    "target_stock": rule["target_stock"],
                                    "action": "upstream_blocked",
                                    "block_reason": "upstream_capacity_full",
                                    "pushed_count": 0,
                                    **upstream_meta,
                                }
                            )
                            continue

                    if dry_check:
                        planned_by_product[pid_key] = planned_by_product.get(pid_key, 0) + needed
                        items.append(
                            {
                                "sku_key": sku_key,
                                "cpc_id": cpc_id,
                                "current_qty": current_qty,
                                "min_stock": rule["min_stock"],
                                "target_stock": rule["target_stock"],
                                "action": "would_restock",
                                "planned_push": needed,
                                "pushed_count": 0,
                                **upstream_meta,
                            }
                        )
                        continue

                    try:
                        push_res = self.push_agiso_cards(
                            sku_key=sku_key,
                            cpc_id=cpc_id,
                            count=needed,
                            batch_label=f"auto-restock-{trigger}-{sku_key}",
                            is_use_first=rule["is_use_first"],
                            allow_replace=rule["allow_replace"],
                            source=f"restock:{trigger}",
                        )
                    except AgisoError as exc:
                        err_msg = f"{sku_key}(cpcId={cpc_id}): {exc.message}"
                        errors.append(err_msg)
                        self._agiso_alert(
                            f"restock-push:{sku_key}:{hour_bucket}",
                            "阿奇索自动补卡推送失败（需人工处理）",
                            f"触发来源 {trigger} 为 {sku_key}（cpcId={cpc_id}，当前库存 {current_qty}）自动补发 {needed} 个卡密失败：{exc.message}",
                        )
                        items.append(
                            {
                                "sku_key": sku_key,
                                "cpc_id": cpc_id,
                                "current_qty": current_qty,
                                "min_stock": rule["min_stock"],
                                "target_stock": rule["target_stock"],
                                "action": "failed",
                                "pushed_count": 0,
                                "error": exc.message,
                            }
                        )
                        continue

                restocked += 1
                pushed_ok = int(push_res.get("add_success_count") or 0)
                if pushed_ok == 0 and not push_res.get("partial_failure"):
                    pushed_ok = needed
                total_pushed += pushed_ok
                qty_by_cpc[cpc_id] = current_qty + pushed_ok
                action = "partial" if push_res.get("partial_failure") else "restocked"
                if push_res.get("partial_failure"):
                    errors.append(
                        f"{sku_key}(cpcId={cpc_id}): 部分入库失败 (success={pushed_ok}, fail={push_res.get('add_fail_count', 0)})"
                    )
                items.append(
                    {
                        "sku_key": sku_key,
                        "cpc_id": cpc_id,
                        "current_qty": current_qty,
                        "after_qty": qty_by_cpc[cpc_id],
                        "min_stock": rule["min_stock"],
                        "target_stock": rule["target_stock"],
                        "action": action,
                        "batch_id": push_res["batch_id"],
                        "pushed_count": pushed_ok,
                        "agiso_result": push_res["agiso_result"],
                    }
                )

            return {
                "trigger": trigger,
                "dry_check": dry_check,
                "checked": len(rules),
                "restocked": restocked,
                "total_pushed": total_pushed,
                "errors": errors,
                "items": items,
            }

    def _channel16688_ready(self) -> bool:
        return bool(self.channel is not None and getattr(self.channel, "is_ready", True))

    @staticmethod
    def _parse_16688_int(value: Any) -> Optional[int]:
        if value is None or isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value
        text = str(value).strip()
        if not text:
            return None
        try:
            return int(text)
        except (TypeError, ValueError):
            return None

    @classmethod
    def _extract_16688_available_qty(cls, stock: dict[str, Any]) -> Optional[int]:
        raw_avail = stock.get("available_quantity")
        avail = cls._parse_16688_int(raw_avail)
        if avail is not None:
            return avail
        raw_total = stock.get("total")
        total = cls._parse_16688_int(raw_total)
        if total is not None:
            return total
        avail_blank = raw_avail is None or (isinstance(raw_avail, str) and not raw_avail.strip())
        total_blank = raw_total is None or (isinstance(raw_total, str) and not raw_total.strip())
        return 0 if (avail_blank and total_blank) else None

    def _channel16688_alert(self, dedupe_key: str, subject: str, body: str) -> None:
        if self.ledger.claim_notification(f"channel16688:{dedupe_key}"):
            self._safe_send(subject, body)

    def _fetch_restock_upstream_catalog(self) -> tuple[Optional[dict[str, Any]], Optional[str]]:
        try:
            try:
                return self.canboso.list_products(force_refresh=True), None
            except TypeError:
                return self.canboso.list_products(), None
        except (UpstreamTimeout, UpstreamError) as exc:
            return None, str(exc) or type(exc).__name__

    def _evaluate_upstream_restock_limit(
        self,
        sku_key: str,
        catalog: Optional[dict[str, Any]],
        *,
        planned_for_sku: int = 0,
        planned_for_product: Optional[int] = None,
    ) -> tuple[Optional[int], Optional[str], dict[str, Any]]:
        sku = self.ledger.get_sku(sku_key)
        product_id = str(sku.get("product_id") or "").strip() if sku else ""
        if product_id:
            shared_active_unused = self._count(
                "sku_key IN (SELECT sku_key FROM sku_settings WHERE product_id=?) AND status IN ('unused', 'purchasing')",
                (product_id,),
            )
        else:
            shared_active_unused = self._count(
                "sku_key=? AND status IN ('unused', 'purchasing')",
                (sku_key,),
            )
        effective_planned = (
            max(0, int(planned_for_product))
            if planned_for_product is not None
            else max(0, int(planned_for_sku))
        )
        active_unused = shared_active_unused + effective_planned
        meta: dict[str, Any] = {
            "upstream_available": None,
            "upstream_price_usd": None,
            "max_cost_usd": float(sku["max_cost_usd"]) if sku else None,
            "active_unused_all_channels": active_unused,
            "shared_product_id": product_id or None,
        }
        if not sku:
            return 0, "unknown_sku", meta
        if catalog is None:
            return 0, "upstream_catalog_unavailable", meta
        item = next(
            (p for p in (catalog.get("products") or []) if p.get("productId") == sku["product_id"]),
            None,
        )
        if not item:
            return 0, "upstream_delisted", meta
        price = float((item.get("price") or {}).get("amount", 0))
        available = (item.get("availability") or {}).get("available")
        meta["upstream_available"] = available
        meta["upstream_price_usd"] = price
        if price <= 0 or self._is_price_limit_exceeded(price, sku["max_cost_usd"]):
            return 0, "price_limit_exceeded", meta
        if available is None:
            return None, None, meta
        avail_int = int(available)
        if avail_int <= 0:
            return 0, "upstream_out_of_stock", meta
        headroom = max(0, avail_int - active_unused)
        if headroom <= 0:
            return 0, "upstream_capacity_full", meta
        return headroom, None, meta

    def channel16688_restock_rules(
        self,
        enabled_only: bool = False,
        *,
        sku_map: Optional[dict[str, dict[str, Any]]] = None,
    ) -> list[dict[str, Any]]:
        try:
            rules = parse_env_channel16688_restock_rules(self.settings.channel16688_restock_rules_json)
        except ValueError as exc:
            logger.warning("invalid PLAN2_CHANNEL16688_RESTOCK_RULES_JSON: %s", exc)
            return []
        if not rules:
            return []
        resolved_sku_map = sku_map if sku_map is not None else self.ledger.get_all_skus()
        valid: list[dict[str, Any]] = []
        seen_resolved_goods: set[str] = set()
        for rule in rules:
            sku_key = rule["sku_key"]
            if sku_key not in SKUS:
                logger.warning("ignoring 16688 restock rule with unknown sku_key=%s", sku_key)
                continue
            if enabled_only and not rule.get("enabled"):
                continue
            sku_row = resolved_sku_map.get(sku_key) or {}
            resolved_goods = (rule.get("goods_no") or "").strip() or (sku_row.get("goods_no") or "").strip()
            if resolved_goods:
                if resolved_goods in seen_resolved_goods:
                    logger.warning(
                        "ignoring duplicate resolved 16688 restock rule sku_key=%s goods_no=%s",
                        sku_key,
                        resolved_goods,
                    )
                    continue
                seen_resolved_goods.add(resolved_goods)
            valid.append({**rule, "goods_no": resolved_goods})
        return valid

    def sync_channel16688_sold_codes(
        self,
        *,
        sku_keys: Optional[list[str]] = None,
        max_pages: int = 5,
        page_size: int = 50,
    ) -> dict[str, Any]:
        if not self._channel16688_ready():
            raise UpstreamError(503, "16688 API credentials are not configured", rejected=True)
        wanted = {item.strip() for item in (sku_keys or []) if item and item.strip()}
        targets: list[tuple[str, str]] = []
        seen_goods: set[str] = set()
        rules = self.channel16688_restock_rules(enabled_only=False)
        for rule in rules:
            sku_key = rule["sku_key"]
            goods_no = (rule.get("goods_no") or "").strip()
            if wanted and sku_key not in wanted:
                continue
            if goods_no and goods_no not in seen_goods:
                seen_goods.add(goods_no)
                targets.append((sku_key, goods_no))
        if not targets:
            for sku_key in SKUS:
                if wanted and sku_key not in wanted:
                    continue
                sku_row = self.ledger.get_sku(sku_key) or {}
                goods_no = (sku_row.get("goods_no") or "").strip()
                if goods_no and goods_no not in seen_goods:
                    seen_goods.add(goods_no)
                    targets.append((sku_key, goods_no))

        scanned = 0
        bound = 0
        already_bound = 0
        missing = 0
        conflicts = 0
        errors: list[str] = []
        per_sku: list[dict[str, Any]] = []
        any_truncated = False
        page_limit = max(1, int(max_pages))

        for sku_key, goods_no in targets:
            sku_scanned = 0
            sku_bound = 0
            sku_already = 0
            sku_error = ""
            sku_truncated = False
            try:
                for page_no in range(1, page_limit + 1):
                    resp = self.channel.stock_secret_list(
                        goods_no,
                        status=1,
                        page_no=page_no,
                        page_size=page_size,
                    )
                    rows = resp.get("list") or []
                    total = self._parse_16688_int(resp.get("total")) or 0
                    for entry in rows:
                        if not isinstance(entry, dict):
                            continue
                        try:
                            entry_status = int(entry.get("status", -1))
                        except (TypeError, ValueError):
                            entry_status = -1
                        trade_no = str(entry.get("trade_no") or "").strip()
                        if entry_status != 2 or not trade_no:
                            continue
                        secret_text = str(entry.get("secret_code") or "")
                        extracted_codes = list(dict.fromkeys(PLAN2_CODE_RE.findall(secret_text)))
                        if len(extracted_codes) > 1:
                            conflicts += 1
                            continue
                        for found_code in extracted_codes:
                            sku_scanned += 1
                            scanned += 1
                            code_row = self.ledger.get_code(found_code)
                            if not code_row or code_row.get("channel") != "16688":
                                missing += 1
                                continue
                            code_goods = code_row.get("goods_no") or self.ledger.get_sku(code_row["sku_key"])["goods_no"]
                            if code_row["sku_key"] != sku_key or code_goods != goods_no:
                                conflicts += 1
                                continue
                            result = self.ledger.bind_code_external_order(
                                found_code,
                                trade_no,
                                reason="channel16688_sold_sync",
                            )
                            if result == "bound":
                                bound += 1
                                sku_bound += 1
                            elif result == "already_bound":
                                already_bound += 1
                                sku_already += 1
                            elif result == "conflict":
                                conflicts += 1
                            else:
                                missing += 1
                    if not rows or len(rows) < page_size or (total > 0 and page_no * page_size >= total):
                        break
                    if page_no == page_limit:
                        sku_truncated = True
                        any_truncated = True
            except (UpstreamTimeout, UpstreamError) as exc:
                sku_error = str(exc) or type(exc).__name__
                errors.append(f"{sku_key}({goods_no}): {sku_error}")
            per_sku.append(
                {
                    "sku_key": sku_key,
                    "goods_no": goods_no,
                    "scanned": sku_scanned,
                    "bound": sku_bound,
                    "already_bound": sku_already,
                    "truncated": sku_truncated,
                    "error": sku_error or None,
                }
            )

        return {
            "scanned": scanned,
            "bound": bound,
            "already_bound": already_bound,
            "missing": missing,
            "conflicts": conflicts,
            "truncated": any_truncated,
            "errors": errors,
            "items": per_sku,
        }

    def _channel16688_stock_timeout_context(self):
        timeout_override = getattr(self.channel, "timeout_override", None)
        if not callable(timeout_override):
            return nullcontext()
        raw_timeout = getattr(self.channel, "timeout", None)
        try:
            base_timeout = float(raw_timeout) if raw_timeout is not None else 0.0
        except (TypeError, ValueError):
            base_timeout = 0.0
        effective = (
            min(base_timeout, CHANNEL16688_STOCK_REQUEST_TIMEOUT_SECONDS)
            if base_timeout > 0
            else CHANNEL16688_STOCK_REQUEST_TIMEOUT_SECONDS
        )
        return timeout_override(effective)

    def _fetch_channel16688_rule_stock(
        self,
        rule: dict[str, Any],
    ) -> tuple[Optional[int], Optional[int], Optional[int], bool, Optional[str]]:
        sku_key = rule["sku_key"]
        goods_no = (rule.get("goods_no") or "").strip()
        if not goods_no:
            return None, None, None, False, "GOODS_NO_REQUIRED"
        try:
            with self._channel16688_stock_timeout_context():
                stock = self.channel.stock_secret_list(goods_no, status=0, page_no=1, page_size=1)
            current_qty = self._extract_16688_available_qty(stock)
            locked_qty = self._parse_16688_int(stock.get("locked_quantity")) or 0
            sold_qty = self._parse_16688_int(stock.get("sold_quantity")) or 0
            if current_qty is None:
                return current_qty, locked_qty, sold_qty, False, "INVALID_STOCK_RESPONSE"
            return current_qty, locked_qty, sold_qty, True, None
        except UpstreamTimeout:
            logger.warning("channel16688 stock lookup timeout sku=%s goods_no=%s", sku_key, goods_no)
            return None, None, None, False, "UPSTREAM_TIMEOUT"
        except UpstreamError as exc:
            logger.warning(
                "channel16688 stock lookup failed sku=%s goods_no=%s status=%s detail=%s",
                sku_key,
                goods_no,
                exc.status_code,
                exc.message,
            )
            return None, None, None, False, exc.message or f"UPSTREAM_ERROR_{exc.status_code}"
        except Exception as exc:
            logger.warning(
                "channel16688 stock lookup error sku=%s goods_no=%s error=%s",
                sku_key,
                goods_no,
                type(exc).__name__,
            )
            return None, None, None, False, str(exc) or type(exc).__name__

    def _get_channel16688_local_unused_counts(
        self,
        sku_keys: set[str],
    ) -> tuple[dict[tuple[str, str], tuple[int, int, int]], dict[str, tuple[int, int, int]]]:
        by_goods: dict[tuple[str, str], tuple[int, int, int]] = {}
        by_sku: dict[str, tuple[int, int, int]] = {}
        if not sku_keys:
            return by_goods, by_sku
        placeholders = ",".join("?" for _ in sku_keys)
        params = tuple(sorted(sku_keys))
        with closing(self.ledger.connect()) as c:
            rows = c.execute(
                f"""
                SELECT sku_key,
                       COALESCE(goods_no, '') AS goods_no,
                       COUNT(*) AS unused_cnt,
                       COALESCE(SUM(CASE WHEN {IN_STOCK_SQL} THEN 1 ELSE 0 END), 0) AS in_stock_cnt,
                       COALESCE(SUM(CASE WHEN {DISPATCHED_UNUSED_SQL} THEN 1 ELSE 0 END), 0) AS dispatched_cnt
                FROM codes
                WHERE channel='16688' AND status='unused' AND sku_key IN ({placeholders})
                GROUP BY sku_key, COALESCE(goods_no, '')
                """,
                params,
            ).fetchall()
        for row in rows:
            sku_key = str(row["sku_key"])
            goods_no = str(row["goods_no"])
            unused_cnt = int(row["unused_cnt"] or 0)
            in_stock_cnt = int(row["in_stock_cnt"] or 0)
            dispatched_cnt = int(row["dispatched_cnt"] or 0)
            by_goods[(sku_key, goods_no)] = (unused_cnt, in_stock_cnt, dispatched_cnt)
            prev_unused, prev_in_stock, prev_dispatched = by_sku.get(sku_key, (0, 0, 0))
            by_sku[sku_key] = (
                prev_unused + unused_cnt,
                prev_in_stock + in_stock_cnt,
                prev_dispatched + dispatched_cnt,
            )
        return by_goods, by_sku

    def get_channel16688_stock(self, sku_keys: Optional[list[str]] = None) -> dict[str, Any]:
        if not self._channel16688_ready():
            raise UpstreamError(503, "16688 API credentials are not configured", rejected=True)
        sku_map = self.ledger.get_all_skus()
        rules = self.channel16688_restock_rules(enabled_only=False, sku_map=sku_map)
        if sku_keys:
            wanted = {item.strip() for item in sku_keys if item and item.strip()}
            rules = [rule for rule in rules if rule["sku_key"] in wanted]
        if not rules:
            return {
                "restock_enabled": self.settings.channel16688_restock_enabled,
                "restock_interval_seconds": self.settings.channel16688_restock_interval_seconds,
                "items": [],
            }
        cached_catalog = self.get_cached_upstream_catalog(allow_stale=True)
        lookup_results: dict[int, tuple[Optional[int], Optional[int], Optional[int], bool, Optional[str]]] = {}
        lookup_indices = [idx for idx, rule in enumerate(rules) if (rule.get("goods_no") or "").strip()]
        if len(lookup_indices) == 1:
            idx = lookup_indices[0]
            lookup_results[idx] = self._fetch_channel16688_rule_stock(rules[idx])
        elif len(lookup_indices) > 1:
            max_workers = min(CHANNEL16688_STOCK_MAX_WORKERS, len(lookup_indices))
            with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="ch16688-stock") as executor:
                futures = {
                    executor.submit(self._fetch_channel16688_rule_stock, rules[idx]): idx
                    for idx in lookup_indices
                }
                for future in as_completed(futures):
                    idx = futures[future]
                    try:
                        lookup_results[idx] = future.result()
                    except Exception as exc:
                        lookup_results[idx] = (None, None, None, False, str(exc) or type(exc).__name__)
        local_counts_by_goods, local_counts_by_sku = self._get_channel16688_local_unused_counts(
            {rule["sku_key"] for rule in rules}
        )
        items: list[dict[str, Any]] = []
        for idx, rule in enumerate(rules):
            sku_key = rule["sku_key"]
            goods_no = (rule.get("goods_no") or "").strip()
            if not goods_no:
                current_qty, locked_qty, sold_qty, stock_found, item_error = None, None, None, False, "GOODS_NO_REQUIRED"
            else:
                current_qty, locked_qty, sold_qty, stock_found, item_error = lookup_results[idx]
            upstream_info = self.get_cached_upstream_sku_info(
                sku_key,
                sku_map=sku_map,
                cached_catalog=cached_catalog,
            )
            planned_push = 0
            if stock_found and current_qty is not None and rule["enabled"] and current_qty <= rule["min_stock"]:
                planned_push = min(max(0, rule["target_stock"] - current_qty), rule["max_push"])
            local_unused, local_in_stock, local_dispatched = (
                local_counts_by_goods.get((sku_key, goods_no), (0, 0, 0))
                if goods_no
                else local_counts_by_sku.get(sku_key, (0, 0, 0))
            )
            items.append(
                {
                    "sku_key": sku_key,
                    "sku_title": (SKUS.get(sku_key) or {}).get("title") or sku_key,
                    "goods_no": goods_no,
                    "enabled": rule["enabled"],
                    "min_stock": rule["min_stock"],
                    "target_stock": rule["target_stock"],
                    "max_push": rule["max_push"],
                    "current_qty": current_qty,
                    "locked_qty": locked_qty,
                    "sold_qty": sold_qty,
                    "stock_found": stock_found,
                    "needs_restock": planned_push > 0,
                    "planned_push": planned_push,
                    "error": item_error,
                    "upstream_available": upstream_info["upstream_available"],
                    "upstream_price_usd": upstream_info["upstream_price_usd"],
                    "max_cost_usd": upstream_info["max_cost_usd"],
                    "local_unused_16688": local_unused,
                    "local_in_stock_16688": local_in_stock,
                    "local_dispatched_unused_16688": local_dispatched,
                }
            )
        return {
            "restock_enabled": self.settings.channel16688_restock_enabled,
            "restock_interval_seconds": self.settings.channel16688_restock_interval_seconds,
            "items": items,
        }

    def _check_channel16688_available_stock(
        self, goods_no: str, sku_key: str,
    ) -> tuple[dict[str, Any], int]:
        page_size = 50
        page_no = 1
        stock = self.channel.stock_secret_list(goods_no, status=0, page_no=page_no, page_size=page_size)
        page = stock
        conflicts = 0
        seen_ids: set[int] = set()
        seen_codes: set[str] = set()
        while items := page.get("list"):
            entries: dict[int, set[str]] = {}
            page_ids: set[int] = set()
            for item in items:
                if not isinstance(item, dict) or self._parse_16688_int(item.get("status")) != 0 or item.get("trade_no"):
                    continue
                secret_id = self._parse_16688_int(item.get("id"))
                if secret_id is None or secret_id <= 0:
                    continue
                page_ids.add(secret_id)
                codes = set(PLAN2_CODE_RE.findall(str(item.get("secret_code") or "")))
                if codes:
                    entries[secret_id] = codes
            if len(items) >= page_size and page_ids <= seen_ids:
                raise UpstreamError(502, "16688 待售卡密分页重复", rejected=False)
            with closing(self.ledger.connect()) as conn:
                for secret_id, codes in entries.items():
                    if secret_id in seen_ids:
                        continue
                    placeholders = ",".join("?" for _ in codes)
                    known = conn.execute(
                        f"""SELECT code, status, goods_no, sku_key, external_order_id, upstream_order_code, last_error_code
                            FROM codes WHERE channel='16688' AND code IN ({placeholders})""",
                        tuple(codes),
                    ).fetchall()
                    if (
                        len(codes) != 1 or len(known) != 1
                        or known[0]["status"] != "unused" or (known[0]["external_order_id"] or "").strip()
                        or known[0]["goods_no"] != goods_no or known[0]["sku_key"] != sku_key or known[0]["code"] in seen_codes
                        or known[0]["upstream_order_code"]
                        or self.ledger._was_consumed(conn, known[0]["code"], known[0]["last_error_code"])
                    ):
                        conflicts += 1
                    else:
                        seen_codes.add(known[0]["code"])
            seen_ids.update(page_ids)
            if len(items) < page_size:
                break
            page_no += 1
            page = self.channel.stock_secret_list(goods_no, status=0, page_no=page_no, page_size=page_size)

        return stock, conflicts

    def check_and_restock_channel16688_cards(
        self,
        *,
        sku_keys: Optional[list[str]] = None,
        dry_check: bool = False,
        sync_sold: bool = True,
        trigger: str = "manual",
    ) -> dict[str, Any]:
        with self._channel16688_restock_lock:
            if not self._channel16688_ready():
                raise UpstreamError(503, "16688 API credentials are not configured", rejected=True)
            rules = self.channel16688_restock_rules(enabled_only=True)
            if sku_keys:
                wanted = {item.strip() for item in sku_keys if item and item.strip()}
                rules = [rule for rule in rules if rule["sku_key"] in wanted]
            if not rules:
                return {
                    "trigger": trigger,
                    "dry_check": dry_check,
                    "checked": 0,
                    "restocked": 0,
                    "total_pushed": 0,
                    "sync_sold": {"skipped": True, "reason": "no_rules"},
                    "stock_conflicts": 0,
                    "errors": [],
                    "items": [],
                }

            hour_bucket = datetime.now(timezone.utc).strftime("%Y%m%d%H")
            target_skus = list(dict.fromkeys(rule["sku_key"] for rule in rules))
            if not sync_sold:
                sync_result: dict[str, Any] = {"skipped": True, "reason": "disabled"}
            elif dry_check:
                sync_result = {"skipped": True, "reason": "dry_check"}
            else:
                sync_result = self.sync_channel16688_sold_codes(sku_keys=target_skus)

            restocked = 0
            total_pushed = 0
            errors: list[str] = list(sync_result.get("errors") or [])
            items: list[dict[str, Any]] = []
            openapi_paused = False
            checked_stock = False
            stock_conflicts = 0
            upstream_catalog_loaded = False
            upstream_catalog: Optional[dict[str, Any]] = None
            upstream_catalog_error: Optional[str] = None
            planned_by_product: dict[str, int] = {}

            for rule in rules:
                sku_key = rule["sku_key"]
                goods_no = (rule.get("goods_no") or "").strip()
                if not goods_no:
                    msg = f"{sku_key} 缺少 16688 商品编号 goods_no"
                    errors.append(msg)
                    if not dry_check:
                        self._channel16688_alert(
                            f"restock-missing-goods:{sku_key}:{hour_bucket}",
                            "16688 自动补卡缺少商品编号（需人工排查）",
                            f"触发来源 {trigger} 检查 {sku_key} 时未找到 16688 商品编号，请在管理台 SKU 配置或规则中补全 goods_no。",
                        )
                    items.append(
                        {
                            "sku_key": sku_key,
                            "goods_no": "",
                            "current_qty": None,
                            "min_stock": rule["min_stock"],
                            "target_stock": rule["target_stock"],
                            "action": "missing_goods_no",
                            "pushed_count": 0,
                            "error": msg,
                        }
                    )
                    continue

                try:
                    conflicts = 0
                    if dry_check:
                        stock = self.channel.stock_secret_list(goods_no, status=0, page_no=1, page_size=1)
                    else:
                        stock, conflicts = self._check_channel16688_available_stock(goods_no, sku_key)
                        stock_conflicts += conflicts
                except (UpstreamTimeout, UpstreamError) as exc:
                    detail = str(exc) or type(exc).__name__
                    err_msg = f"{sku_key}({goods_no}) 查询库存失败: {detail}"
                    errors.append(err_msg)
                    if self._channel16688_unavailable(exc) or (
                        isinstance(exc, UpstreamError) and self._is_16688_openapi_paused_message(detail)
                    ):
                        openapi_paused = True
                    elif not dry_check:
                        logger.warning(
                            "16688 restock stock query failed trigger=%s sku=%s goods_no=%s detail=%s",
                            trigger,
                            sku_key,
                            goods_no,
                            detail,
                        )
                    items.append(
                        {
                            "sku_key": sku_key,
                            "goods_no": goods_no,
                            "current_qty": None,
                            "min_stock": rule["min_stock"],
                            "target_stock": rule["target_stock"],
                            "action": "stock_error",
                            "pushed_count": 0,
                            "error": detail,
                        }
                    )
                    continue

                current_qty = self._extract_16688_available_qty(stock)
                if current_qty is None:
                    err_msg = f"{sku_key}({goods_no}) 返回的库存数据格式异常"
                    errors.append(err_msg)
                    if not dry_check:
                        logger.warning(
                            "16688 restock stock response invalid trigger=%s sku=%s goods_no=%s",
                            trigger,
                            sku_key,
                            goods_no,
                        )
                    items.append(
                        {
                            "sku_key": sku_key,
                            "goods_no": goods_no,
                            "current_qty": None,
                            "min_stock": rule["min_stock"],
                            "target_stock": rule["target_stock"],
                            "action": "stock_error",
                            "pushed_count": 0,
                            "error": "INVALID_STOCK_RESPONSE",
                        }
                    )
                    continue
                checked_stock = True
                if conflicts:
                    err_msg = f"{sku_key}({goods_no}) 有 {conflicts} 条 16688 待售库存与本地账本冲突，已暂停该商品补货"
                    errors.append(err_msg)
                    logger.warning("%s", err_msg)
                    items.append(
                        {
                            "sku_key": sku_key,
                            "goods_no": goods_no,
                            "current_qty": current_qty,
                            "min_stock": rule["min_stock"],
                            "target_stock": rule["target_stock"],
                            "action": "stock_conflict",
                            "pushed_count": 0,
                            "error": err_msg,
                        }
                    )
                    continue
                if current_qty > rule["min_stock"]:
                    items.append(
                        {
                            "sku_key": sku_key,
                            "goods_no": goods_no,
                            "current_qty": current_qty,
                            "min_stock": rule["min_stock"],
                            "target_stock": rule["target_stock"],
                            "action": "sufficient",
                            "pushed_count": 0,
                        }
                    )
                    continue

                needed = min(max(0, rule["target_stock"] - current_qty), rule["max_push"])
                if needed <= 0:
                    items.append(
                        {
                            "sku_key": sku_key,
                            "goods_no": goods_no,
                            "current_qty": current_qty,
                            "min_stock": rule["min_stock"],
                            "target_stock": rule["target_stock"],
                            "action": "noop",
                            "pushed_count": 0,
                        }
                    )
                    continue

                if not upstream_catalog_loaded:
                    upstream_catalog, upstream_catalog_error = self._fetch_restock_upstream_catalog()
                    upstream_catalog_loaded = True
                sku_row = self.ledger.get_sku(sku_key)
                pid_key = str((sku_row or {}).get("product_id") or "").strip() or sku_key
                with self._product_lock((sku_row or {}).get("product_id")):
                    cap, block_reason, upstream_meta = self._evaluate_upstream_restock_limit(
                        sku_key,
                        upstream_catalog,
                        planned_for_product=planned_by_product.get(pid_key, 0),
                    )
                    if block_reason:
                        if block_reason == "upstream_catalog_unavailable" and upstream_catalog_error:
                            errors.append(f"{sku_key}({goods_no}) 上游商品校验失败: {upstream_catalog_error}")
                        items.append(
                            {
                                "sku_key": sku_key,
                                "goods_no": goods_no,
                                "current_qty": current_qty,
                                "min_stock": rule["min_stock"],
                                "target_stock": rule["target_stock"],
                                "action": "upstream_blocked",
                                "block_reason": block_reason,
                                "pushed_count": 0,
                                **upstream_meta,
                            }
                        )
                        continue
                    if cap is not None:
                        needed = min(needed, cap)
                        if needed <= 0:
                            items.append(
                                {
                                    "sku_key": sku_key,
                                    "goods_no": goods_no,
                                    "current_qty": current_qty,
                                    "min_stock": rule["min_stock"],
                                    "target_stock": rule["target_stock"],
                                    "action": "upstream_blocked",
                                    "block_reason": "upstream_capacity_full",
                                    "pushed_count": 0,
                                    **upstream_meta,
                                }
                            )
                            continue

                    if dry_check:
                        planned_by_product[pid_key] = planned_by_product.get(pid_key, 0) + needed
                        items.append(
                            {
                                "sku_key": sku_key,
                                "goods_no": goods_no,
                                "current_qty": current_qty,
                                "min_stock": rule["min_stock"],
                                "target_stock": rule["target_stock"],
                                "action": "would_restock",
                                "planned_push": needed,
                                "pushed_count": 0,
                                **upstream_meta,
                            }
                        )
                        continue

                    try:
                        batch_res = self.batch(
                            sku_key,
                            "16688",
                            needed,
                            goods_no,
                            f"auto-restock-{trigger}-{sku_key}-{goods_no}",
                        )
                    except (UpstreamTimeout, UpstreamError, ValueError) as exc:
                        detail = str(exc) or type(exc).__name__
                        err_msg = f"{sku_key}({goods_no}) 补卡失败: {detail}"
                        errors.append(err_msg)
                        self._channel16688_alert(
                            f"restock-push:{sku_key}:{goods_no}:{hour_bucket}",
                            "16688 自动补卡导入失败（需人工处理）",
                            f"触发来源 {trigger} 为 {sku_key}（goods_no={goods_no}，当前库存 {current_qty}）自动补发 {needed} 张卡密失败：{detail}",
                        )
                        items.append(
                            {
                                "sku_key": sku_key,
                                "goods_no": goods_no,
                                "current_qty": current_qty,
                                "min_stock": rule["min_stock"],
                                "target_stock": rule["target_stock"],
                                "action": "failed",
                                "pushed_count": 0,
                                "error": detail,
                            }
                        )
                        continue

                pushed_count = int(batch_res.get("count") or needed)
                restocked += 1
                total_pushed += pushed_count
                items.append(
                    {
                        "sku_key": sku_key,
                        "goods_no": goods_no,
                        "current_qty": current_qty,
                        "after_qty": current_qty + pushed_count,
                        "min_stock": rule["min_stock"],
                        "target_stock": rule["target_stock"],
                        "action": "restocked",
                        "batch_id": batch_res["batch_id"],
                        "pushed_count": pushed_count,
                    }
                )

            if not dry_check and openapi_paused:
                logger.warning("16688 OpenAPI is paused (restock trigger=%s)", trigger)
            elif not dry_check and checked_stock:
                self.ledger.clear_notification(CHANNEL16688_OPENAPI_PAUSED_KEY)

            return {
                "trigger": trigger,
                "dry_check": dry_check,
                "checked": len(rules),
                "restocked": restocked,
                "total_pushed": total_pushed,
                "sync_sold": sync_result,
                "stock_conflicts": stock_conflicts,
                "errors": errors,
                "items": items,
            }

    @staticmethod
    def _resolve_retention_email(row: dict[str, Any]) -> str:
        direct = (row.get("buyer_email") or "").strip().lower()
        if is_valid_email(direct):
            return direct
        raw_warranty = row.get("warranty_json")
        if raw_warranty:
            try:
                warranty = json.loads(raw_warranty)
                if isinstance(warranty, dict):
                    fallback = (warranty.get("admin_email") or "").strip().lower()
                    if is_valid_email(fallback):
                        return fallback
            except Exception:
                pass
        return ""

    @staticmethod
    def _parse_iso_datetime(value: Optional[str], fallback_tz: Any) -> Optional[datetime]:
        raw = str(value or "").strip()
        if not raw:
            return None
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=fallback_tz)
        return parsed

    def _compute_exclusive_expiry(self, row: dict[str, Any], now_dt: datetime) -> tuple[str, str, int, datetime]:
        completed_raw = str(row.get("completed_at") or row.get("updated_at") or row.get("created_at") or "")
        completed_dt = self._parse_iso_datetime(completed_raw, now_dt.tzinfo) or now_dt
        cycle_days = 30
        expires_dt = completed_dt + timedelta(days=cycle_days)
        days_remaining = int(math.ceil((expires_dt - now_dt).total_seconds() / 86400.0))
        completed_iso = completed_raw or completed_dt.isoformat(timespec="seconds")
        expires_iso = expires_dt.isoformat(timespec="seconds")
        return completed_iso, expires_iso, days_remaining, expires_dt

    def _build_renewal_copy(
        self,
        code: str,
        days_remaining: int,
        expires_at: str,
        cycle_days: int = 30,
        *,
        channel: str = "",
    ) -> str:
        promo = self.public_promo_config()
        expires_date = expires_at[:10] if len(expires_at) >= 10 else expires_at
        if days_remaining > 0:
            lead = f"您好，您的 Google AI Ultra 20x 独享整组（兑换码 {code}）预计还有 {days_remaining} 天到期（到期日约 {expires_date}）。"
        else:
            lead = f"您好，您的 Google AI Ultra 20x 独享整组（兑换码 {code}）的 {cycle_days} 天使用周期已到期（约 {expires_date}）。"
        resolved_channel = (channel or "").strip().lower()
        if not resolved_channel and code:
            code_row = self.ledger.get_code(code)
            if code_row:
                resolved_channel = str(code_row.get("channel") or "").strip().lower()
        if resolved_channel == "agent":
            agent_tip = self.ledger.get_agent_aftersales_tip_by_code(code)
            return "\n".join(
                [
                    lead,
                    agent_tip or "如需续费或售后协助，请联系原购买店铺客服处理。",
                ]
            )
        lines = [
            lead,
            (
                f"老客次月续费享直减 ¥{promo['renewal_discount_cny']}；"
                f"推荐朋友/开发小队/工作室下单独享整组，成交即返 ¥{promo['referral_reward_cny']}（或直接抵扣次月续费）。"
            ),
        ]
        if promo["public_shop_url"]:
            lines.append(f"续费/下单链接：{promo['public_shop_url']}")
        if promo["public_support_wechat"]:
            lines.append(f"客服 QQ：{promo['public_support_wechat']}（备注老客续费或推荐返现）")
        return "\n".join(lines)

    def _build_upgrade_copy(self, *, channel: str = "", code: str = "") -> str:
        resolved_channel = (channel or "").strip().lower()
        if not resolved_channel and code:
            code_row = self.ledger.get_code(code)
            if code_row:
                resolved_channel = str(code_row.get("channel") or "").strip().lower()
        if resolved_channel == "agent":
            agent_tip = self.ledger.get_agent_aftersales_tip_by_code(code) if code else ""
            return "\n".join(
                [
                    "您好，感谢您使用 Google AI Ultra 20x 共享车位！",
                    agent_tip or "如需了解独享整组升级方案，请联系原购买店铺客服咨询。",
                ]
            )
        promo = self.public_promo_config()
        per_seat = round(promo["exclusive_promo_price_cny"] / 5) if promo["exclusive_promo_price_cny"] else 0
        lines = [
            "您好，感谢您使用 Google AI Ultra 20x 共享车位！",
            (
                "如需独占 25,000 Flow 积分与 30TB 空间，或想和 2–5 人合用，推荐升级「独享整组（管理员版）」："
                f"自有 Gmail 当管理员 + 可拉 4 个成员（共 5 席位，整组 ¥{promo['exclusive_promo_price_cny']}，人均约 ¥{per_seat}），"
                "零陌生人抢 Antigravity 额度。"
            ),
        ]
        if promo["public_shop_url"]:
            lines.append(f"查看独享整组：{promo['public_shop_url']}")
        if promo["public_support_wechat"]:
            lines.append(f"老客升级咨询客服 QQ：{promo['public_support_wechat']}")
        return "\n".join(lines)

    def retention_candidates(self) -> dict[str, Any]:
        now_dt = datetime.now(timezone.utc).astimezone()
        rows = self.ledger.list_completed_codes_with_email()
        sku_map = self.ledger.get_all_skus()
        sent_keys = self.ledger.list_notification_keys_by_prefix("retention:")
        promo = self.public_promo_config()

        exclusive_emails: set[str] = set()
        exclusive_entries: list[tuple[datetime, str, dict[str, Any]]] = []
        shared_groups: dict[str, dict[str, Any]] = {}

        for row in rows:
            if self._channel16688_delivery_on_hold(row):
                continue
            email = self._resolve_retention_email(row)
            if not email:
                continue
            sku_key = row["sku_key"]
            sku = sku_map.get(sku_key) or SKUS.get(sku_key) or {}
            product_type = sku.get("product_type")

            if is_exclusive_admin_sku(sku_key):
                exclusive_emails.add(email)
                completed_at, expires_at, days_remaining, expires_dt = self._compute_exclusive_expiry(row, now_dt)
                cycle_days = 30
                code = row["code"]
                reminder_sent = f"retention:renewal:{code}" in sent_keys
                item = {
                    "code": code,
                    "buyer_email": email,
                    "buyer_email_masked": _mask_email_address(email),
                    "channel": row["channel"],
                    "goods_no": row.get("goods_no"),
                    "completed_at": completed_at,
                    "expires_at": expires_at,
                    "days_remaining": days_remaining,
                    "due_soon": days_remaining <= 5,
                    "reminder_sent": reminder_sent,
                    "copy_text": self._build_renewal_copy(
                        code,
                        days_remaining,
                        expires_at,
                        cycle_days=cycle_days,
                        channel=row["channel"],
                    ),
                }
                exclusive_entries.append((expires_dt, code, item))
            elif bool((SKUS.get(sku_key) or {}).get("retention_upgrade_eligible", False)):
                completed_raw = str(row.get("completed_at") or row.get("updated_at") or row.get("created_at") or "")
                completed_dt = self._parse_iso_datetime(completed_raw, now_dt.tzinfo) or datetime.min.replace(tzinfo=timezone.utc)
                existing = shared_groups.get(email)
                if existing is None:
                    shared_groups[email] = {
                        "latest_code": row["code"],
                        "buyer_email": email,
                        "buyer_email_masked": _mask_email_address(email),
                        "order_count": 1,
                        "channel": row["channel"],
                        "last_completed_at": completed_raw,
                        "_latest_dt": completed_dt,
                    }
                else:
                    existing["order_count"] += 1
                    if completed_dt > existing["_latest_dt"] or (
                        completed_dt == existing["_latest_dt"] and row["code"] > existing["latest_code"]
                    ):
                        existing["latest_code"] = row["code"]
                        existing["channel"] = row["channel"]
                        existing["last_completed_at"] = completed_raw
                        existing["_latest_dt"] = completed_dt

        exclusive_entries.sort(key=lambda entry: (entry[0], entry[1]))
        exclusive_renewals = [entry[2] for entry in exclusive_entries]

        upgrade_copy = self._build_upgrade_copy()
        shared_entries: list[tuple[datetime, str, dict[str, Any]]] = []
        for email, group in shared_groups.items():
            if email in exclusive_emails:
                continue
            latest_code = group["latest_code"]
            reminder_sent = f"retention:upgrade:{latest_code}" in sent_keys
            group_copy = (
                self._build_upgrade_copy(channel=group["channel"], code=latest_code)
                if str(group["channel"] or "").strip().lower() == "agent"
                else upgrade_copy
            )
            shared_entries.append(
                (
                    group["_latest_dt"],
                    latest_code,
                    {
                        "latest_code": latest_code,
                        "buyer_email": email,
                        "buyer_email_masked": group["buyer_email_masked"],
                        "order_count": group["order_count"],
                        "channel": group["channel"],
                        "last_completed_at": group["last_completed_at"],
                        "reminder_sent": reminder_sent,
                        "copy_text": group_copy,
                    },
                )
            )

        shared_entries.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
        shared_upgrade_targets = [entry[2] for entry in shared_entries]

        reminders_sent_count = sum(1 for item in exclusive_renewals if item["reminder_sent"]) + sum(
            1 for item in shared_upgrade_targets if item["reminder_sent"]
        )

        return {
            "execution_mode": self.settings.execution_mode,
            "smtp_configured": self.mailer.is_configured(),
            "promo": promo,
            "summary": {
                "exclusive_completed_count": len(exclusive_renewals),
                "exclusive_due_soon_count": sum(1 for item in exclusive_renewals if item["due_soon"]),
                "shared_upgrade_count": len(shared_upgrade_targets),
                "reminders_sent_count": reminders_sent_count,
            },
            "exclusive_renewals": exclusive_renewals,
            "shared_upgrade_targets": shared_upgrade_targets,
        }

    def send_retention_reminder(self, code: str, kind: str, force: bool = False) -> tuple[dict[str, Any], Optional[str]]:
        normalized_code = (code or "").strip()
        row = self.ledger.get_code(normalized_code)
        if not row:
            return {}, "CODE_NOT_FOUND"
        if row["status"] != "completed" or self._channel16688_delivery_on_hold(row):
            return {}, "RETENTION_NOT_ELIGIBLE"

        sku = self.ledger.get_sku(row["sku_key"]) or SKUS.get(row["sku_key"]) or {}
        product_type = sku.get("product_type")
        if kind == "renewal":
            if not is_exclusive_admin_sku(row["sku_key"]):
                return {}, "RETENTION_KIND_MISMATCH"
        elif kind == "upgrade":
            if not bool((SKUS.get(row["sku_key"]) or {}).get("retention_upgrade_eligible", False)):
                return {}, "RETENTION_KIND_MISMATCH"
        else:
            return {}, "RETENTION_KIND_MISMATCH"

        buyer_email = self._resolve_retention_email(row)
        if not buyer_email:
            return {}, "INVALID_EMAIL"

        now_dt = datetime.now(timezone.utc).astimezone()
        is_agent_channel = str(row.get("channel") or "").strip().lower() == "agent"
        if kind == "renewal":
            _, expires_at, days_remaining, _ = self._compute_exclusive_expiry(row, now_dt)
            cycle_days = 30
            subject = (
                "Google AI Ultra 20x 独享整组到期提醒"
                if is_agent_channel
                else "Google AI Ultra 20x 独享整组到期续费提醒与老客礼遇"
            )
            copy_text = self._build_renewal_copy(
                normalized_code,
                days_remaining,
                expires_at,
                cycle_days=cycle_days,
                channel=row["channel"],
            )
            body = f"{copy_text}\n\n如暂不需要续费，直接忽略本邮件即可。祝您使用顺心！"
        else:
            subject = (
                "Google AI Ultra 20x 使用提醒"
                if is_agent_channel
                else "Google AI Ultra 20x 老客升级独享整组说明"
            )
            copy_text = self._build_upgrade_copy(channel=row["channel"], code=normalized_code)
            body = f"{copy_text}\n\n如暂不需要升级，直接忽略本邮件即可。祝您使用顺心！"

        dedupe_key = f"retention:{kind}:{normalized_code}"
        already_existed = self.ledger.has_notification(dedupe_key)
        claimed_now = False
        if not force:
            if not self.ledger.claim_notification(dedupe_key):
                return (
                    {
                        "ok": True,
                        "status": "already_sent",
                        "already_sent": True,
                        "simulated": False,
                        "code": normalized_code,
                        "kind": kind,
                        "recipient": buyer_email,
                        "subject": subject,
                        "message": "该订单已发过此类型提醒邮件，如需重发请勾选强制重发",
                    },
                    None,
                )
            claimed_now = True
        elif not already_existed:
            claimed_now = self.ledger.claim_notification(dedupe_key)

        is_dry_run = self.settings.execution_mode == "dry_run"
        if not is_dry_run and not self.mailer.is_configured():
            if claimed_now:
                self.ledger.clear_notification(dedupe_key)
            return {}, "SMTP_NOT_CONFIGURED"

        try:
            self.mailer.send(subject, body, to_email=buyer_email)
        except Exception as exc:
            if claimed_now:
                self.ledger.clear_notification(dedupe_key)
            logger.warning(
                "retention reminder email failed code=%s kind=%s error_type=%s",
                normalized_code,
                kind,
                type(exc).__name__,
            )
            return {}, "SMTP_ERROR"

        if not already_existed and not claimed_now:
            self.ledger.claim_notification(dedupe_key)

        if is_dry_run:
            audit_reason = f"retention_reminder_{kind}_forced:dry_run" if force else f"retention_reminder_{kind}:dry_run"
        else:
            audit_reason = f"retention_reminder_{kind}:forced" if force else f"retention_reminder_{kind}"
        self.ledger.record_audit_event(normalized_code, row["status"], audit_reason)

        return (
            {
                "ok": True,
                "status": "simulated" if is_dry_run else "sent",
                "already_sent": False,
                "simulated": is_dry_run,
                "code": normalized_code,
                "kind": kind,
                "recipient": buyer_email,
                "subject": subject,
                "message": "当前为 dry_run 模式，已模拟记录提醒邮件（未连接真实 SMTP）"
                if is_dry_run
                else "提醒邮件已发出",
            },
            None,
        )

