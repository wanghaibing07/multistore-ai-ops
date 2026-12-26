from __future__ import annotations

from collections import deque
from contextlib import contextmanager
import hashlib
import hmac
import json
import logging
import math
import re
import secrets
import threading
import time
from typing import Any, Optional

import httpx

from . import agiso as _agiso


logger = logging.getLogger(__name__)
_DEFAULT_HTTPX_POST = httpx.post
TRANSIENT_HTTP_STATUSES = {500, 502, 503, 504}
_KEY_PARAM_RE = re.compile(r"(key=)[^&\s\"']+", re.IGNORECASE)
CANBOSO_RATE_LIMIT_WINDOW_SECONDS = 61.0
CANBOSO_GLOBAL_QUOTA_PER_WINDOW = 48
CANBOSO_ENDPOINT_QUOTAS_PER_WINDOW: dict[str, int] = {
    "products": 22,
    "balance": 22,
    "orders": 22,
    "purchase": 48,
}
CANBOSO_PENALTY_FALLBACK_SECONDS: dict[int, int] = {
    0: 12,
    1: 60,
    2: 300,
    3: 900,
    4: 3600,
    5: 21600,
}
_RETRY_SECONDS_RE = re.compile(r"(\d+)\s*(?:giây|giay|seconds?|secs?)\b", re.IGNORECASE)


def _header_get(headers: Any, name: str) -> Optional[str]:
    if not headers:
        return None
    direct = headers.get(name)
    if direct is not None:
        return str(direct)
    target = name.lower()
    for key, value in headers.items():
        if str(key).lower() == target and value is not None:
            return str(value)
    return None


def _parse_positive_int(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _parse_non_negative_int(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None


def _canboso_endpoint_bucket(path: str) -> str:
    normalized = (path or "").split("?", 1)[0].rstrip("/").lower()
    if normalized.endswith("/products"):
        return "products"
    if normalized.endswith("/balance"):
        return "balance"
    if normalized.endswith("/orders"):
        return "orders"
    if normalized.endswith("/purchase"):
        return "purchase"
    return "other"


def _canboso_cooldown_key(scope: str, penalty_level: Optional[int], retry_after: int) -> str:
    if (penalty_level is not None and penalty_level >= 1) or retry_after > 15:
        return "*"
    normalized = (scope or "").strip().lower()
    scope_map = {
        "products_buyer": "products",
        "balance_buyer": "balance",
        "orders_buyer": "orders",
        "purchase_buyer": "purchase",
    }
    return scope_map.get(normalized, "*")


def _parse_canboso_429(response: Any) -> tuple[int, str, Optional[int]]:
    headers = getattr(response, "headers", None)
    header_retry = _parse_positive_int(_header_get(headers, "Retry-After"))
    header_scope = (_header_get(headers, "X-RateLimit-Scope") or "").strip()
    header_level = _parse_non_negative_int(_header_get(headers, "X-RateLimit-Penalty-Level"))
    header_reset = _parse_positive_int(_header_get(headers, "X-RateLimit-Reset"))

    body_retry: Optional[int] = None
    body_scope = ""
    body_level: Optional[int] = None
    body_message = ""
    try:
        payload = response.json()
        if isinstance(payload, dict):
            rate_limit = payload.get("rateLimit")
            if isinstance(rate_limit, dict):
                body_retry = _parse_positive_int(rate_limit.get("retryAfter"))
                body_scope = str(rate_limit.get("scope") or "").strip()
                body_level = _parse_non_negative_int(rate_limit.get("penaltyLevel"))
            body_message = str(payload.get("message") or payload.get("error") or "")
    except Exception:
        body_message = str(getattr(response, "text", "") or "")

    scope = header_scope or body_scope
    penalty_level = header_level if header_level is not None else body_level

    explicit_retries = [value for value in (header_retry, body_retry) if value is not None]
    if explicit_retries:
        retry_after = max(explicit_retries)
    elif header_reset is not None and header_reset > int(time.time()):
        retry_after = max(1, int(math.ceil(header_reset - time.time())))
    else:
        matched = _RETRY_SECONDS_RE.search(body_message or str(getattr(response, "text", "") or ""))
        parsed_from_text = _parse_positive_int(matched.group(1)) if matched else None
        if parsed_from_text is not None:
            retry_after = parsed_from_text
        elif penalty_level is not None:
            retry_after = CANBOSO_PENALTY_FALLBACK_SECONDS.get(min(penalty_level, 5), 21600)
        else:
            retry_after = 12
    return retry_after, scope, penalty_level


def _sanitize_error_text(text: str, secret: str = "", *extra_secrets: str) -> str:
    cleaned = (text or "").strip()
    for candidate in (secret, *extra_secrets):
        if candidate:
            cleaned = cleaned.replace(candidate, "[REDACTED]")
    cleaned = _KEY_PARAM_RE.sub(r"\1[REDACTED]", cleaned)
    cleaned = " ".join(cleaned.split())
    return cleaned[:200]


def _extract_response_error_detail(response: Any, secret: str = "", *extra_secrets: str) -> str:
    detail = ""
    try:
        payload = response.json()
        if isinstance(payload, dict):
            detail = str(payload.get("message") or payload.get("msg") or payload.get("error") or "")
    except Exception:
        detail = str(getattr(response, "text", "") or "")
    return _sanitize_error_text(detail, secret, *extra_secrets)


class UpstreamTimeout(Exception):
    pass


class UpstreamError(Exception):
    def __init__(
        self,
        status_code: int,
        message: str,
        retry_after: Optional[int] = None,
        rejected: bool = False,
    ):
        self.status_code = status_code
        self.message = message
        self.retry_after = retry_after
        self.rejected = rejected
        super().__init__(message)


class CanbosoClient:
    def __init__(
        self,
        base_url: str,
        api_secret: str,
        timeout: float = 25.0,
        products_cache_ttl_seconds: float = 60.0,
        max_get_retries: int = 2,
        rate_limit_window_seconds: float = CANBOSO_RATE_LIMIT_WINDOW_SECONDS,
        global_quota_per_window: int = CANBOSO_GLOBAL_QUOTA_PER_WINDOW,
        endpoint_quotas_per_window: Optional[dict[str, int]] = None,
        max_inline_429_wait_seconds: int = 15,
        max_rate_limit_wait_seconds: float = 15.0,
        proxy_url: str = "",
    ):
        self.base_url, self.api_secret, self.timeout = base_url.rstrip("/"), api_secret, timeout
        self.proxy_url = (proxy_url or "").strip()
        self.products_cache_ttl_seconds = max(0.0, float(products_cache_ttl_seconds))
        self.max_get_retries = max(0, int(max_get_retries))
        self.rate_limit_window_seconds = max(1.0, float(rate_limit_window_seconds))
        self.global_quota_per_window = max(0, int(global_quota_per_window))
        quotas = dict(CANBOSO_ENDPOINT_QUOTAS_PER_WINDOW)
        if endpoint_quotas_per_window is not None:
            quotas.update(endpoint_quotas_per_window)
        self.endpoint_quotas_per_window = quotas
        self.max_inline_429_wait_seconds = max(0, int(max_inline_429_wait_seconds))
        self.max_rate_limit_wait_seconds = max(0.0, float(max_rate_limit_wait_seconds))
        self._products_cache: Optional[tuple[float, dict[str, Any]]] = None
        self._products_lock = threading.Lock()
        self._rate_limit_lock = threading.Lock()
        self._global_timestamps: deque[float] = deque()
        self._endpoint_timestamps: dict[str, deque[float]] = {}
        self._cooldown_until: dict[str, float] = {}
        self._timeout_count = 0

    @property
    def timeout_count(self) -> int:
        with self._rate_limit_lock:
            return self._timeout_count

    def cooldown_remaining(self, endpoint: Optional[str] = None) -> float:
        now = time.monotonic()
        with self._rate_limit_lock:
            deadlines = [self._cooldown_until.get("*", 0.0)]
            if endpoint:
                deadlines.append(self._cooldown_until.get(endpoint, 0.0))
            else:
                deadlines.extend(self._cooldown_until.values())
            remaining = max(deadlines, default=0.0) - now
            return remaining if remaining > 0 else 0.0

    def _record_cooldown(self, key: str, seconds: float) -> float:
        if seconds <= 0:
            return 0.0
        deadline = time.monotonic() + float(seconds)
        with self._rate_limit_lock:
            current = self._cooldown_until.get(key, 0.0)
            if deadline > current:
                self._cooldown_until[key] = deadline
            return self._cooldown_until[key]

    def _check_cooldown(self, bucket: str, bypass_until: Optional[tuple[str, float]] = None) -> None:
        now = time.monotonic()
        with self._rate_limit_lock:
            max_remaining = 0.0
            for key in ("*", bucket):
                deadline = self._cooldown_until.get(key, 0.0)
                if bypass_until is not None and bypass_until[0] == key and deadline <= bypass_until[1]:
                    continue
                remaining = deadline - now
                if remaining > max_remaining:
                    max_remaining = remaining
        if max_remaining > 0:
            wait_sec = max(1, int(math.ceil(max_remaining)))
            raise UpstreamError(
                429,
                f"upstream HTTP 429: canboso cooldown active ({wait_sec}s remaining)",
                retry_after=wait_sec,
            )

    def _acquire_rate_limit_slot(self, bucket: str, bypass_cooldown: Optional[tuple[str, float]] = None) -> None:
        while True:
            self._check_cooldown(bucket, bypass_until=bypass_cooldown)
            wait_seconds = 0.0
            now = time.monotonic()
            cutoff = now - self.rate_limit_window_seconds
            with self._rate_limit_lock:
                while self._global_timestamps and self._global_timestamps[0] <= cutoff:
                    self._global_timestamps.popleft()
                ep_queue = self._endpoint_timestamps.setdefault(bucket, deque())
                while ep_queue and ep_queue[0] <= cutoff:
                    ep_queue.popleft()
                if self.global_quota_per_window > 0 and len(self._global_timestamps) >= self.global_quota_per_window:
                    wait_seconds = max(wait_seconds, self._global_timestamps[0] + self.rate_limit_window_seconds - now)
                ep_limit = self.endpoint_quotas_per_window.get(bucket, 0)
                if ep_limit > 0 and len(ep_queue) >= ep_limit:
                    wait_seconds = max(wait_seconds, ep_queue[0] + self.rate_limit_window_seconds - now)
                if wait_seconds <= 0:
                    self._global_timestamps.append(now)
                    if ep_limit > 0:
                        ep_queue.append(now)
                    return
            if wait_seconds > self.max_rate_limit_wait_seconds:
                retry_after = max(1, int(math.ceil(wait_seconds)))
                raise UpstreamError(
                    429,
                    f"upstream HTTP 429: local rate-limit budget exhausted for {bucket} ({retry_after}s)",
                    retry_after=retry_after,
                )
            time.sleep(wait_seconds)
            if time.monotonic() <= now:
                retry_after = max(1, int(math.ceil(wait_seconds)))
                raise UpstreamError(
                    429,
                    f"upstream HTTP 429: local rate-limit budget exhausted for {bucket} ({retry_after}s)",
                    retry_after=retry_after,
                )

    def _request(
        self,
        method: str,
        path: str,
        _retry_429: bool = True,
        _bypass_cooldown: Optional[tuple[str, float]] = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        headers = dict(kwargs.pop("headers", {}))
        bucket = _canboso_endpoint_bucket(path)
        is_get = method.upper() == "GET"
        max_attempts = 1 + (self.max_get_retries if is_get else 0)
        for attempt in range(max_attempts):
            self._acquire_rate_limit_slot(bucket, bypass_cooldown=_bypass_cooldown)
            try:
                if self.proxy_url:
                    with httpx.Client(proxy=self.proxy_url, timeout=self.timeout, trust_env=False) as http_client:
                        r = http_client.request(method, self.base_url + path, headers=headers, **kwargs)
                else:
                    r = httpx.request(method, self.base_url + path, headers=headers, timeout=self.timeout, **kwargs)
            except httpx.TimeoutException as e:
                if attempt + 1 < max_attempts:
                    backoff = 0.5 * (attempt + 1)
                    logger.warning("canboso %s %s timed out (attempt %s/%s), retrying in %.1fs", method, path, attempt + 1, max_attempts, backoff)
                    time.sleep(backoff)
                    continue
                with self._rate_limit_lock:
                    self._timeout_count += 1
                raise UpstreamTimeout(f"{method} {path} timed out after {self.timeout:g}s") from e
            except httpx.HTTPError as e:
                if attempt + 1 < max_attempts:
                    backoff = 0.5 * (attempt + 1)
                    logger.warning("canboso %s %s network error %s (attempt %s/%s), retrying in %.1fs", method, path, type(e).__name__, attempt + 1, max_attempts, backoff)
                    time.sleep(backoff)
                    continue
                raise UpstreamError(503, f"upstream network error ({type(e).__name__})") from e
            if r.status_code == 429:
                retry_after, scope, penalty_level = _parse_canboso_429(r)
                cooldown_key = _canboso_cooldown_key(scope, penalty_level, retry_after)
                deadline = self._record_cooldown(cooldown_key, retry_after)
                logger.warning(
                    "canboso %s %s rate-limited HTTP 429 scope=%s penalty_level=%s retry_after=%ss",
                    method,
                    path,
                    scope or "unknown",
                    penalty_level if penalty_level is not None else "unknown",
                    retry_after,
                )
                can_inline_retry = (
                    _retry_429
                    and retry_after <= self.max_inline_429_wait_seconds
                    and (penalty_level is None or penalty_level == 0)
                )
                if can_inline_retry:
                    time.sleep(retry_after)
                    return self._request(
                        method,
                        path,
                        _retry_429=False,
                        _bypass_cooldown=(cooldown_key, deadline),
                        headers=headers,
                        **kwargs,
                    )
                detail = _extract_response_error_detail(r, self.api_secret)
                message = f"upstream HTTP 429: {detail}" if detail else f"upstream HTTP 429 (retry after {retry_after}s)"
                raise UpstreamError(429, message, retry_after=retry_after)
            retry_after = _parse_positive_int(_header_get(getattr(r, "headers", None), "Retry-After"))
            if r.status_code in TRANSIENT_HTTP_STATUSES and attempt + 1 < max_attempts:
                backoff = 0.5 * (attempt + 1)
                logger.warning("canboso %s %s returned HTTP %s (attempt %s/%s), retrying in %.1fs", method, path, r.status_code, attempt + 1, max_attempts, backoff)
                time.sleep(backoff)
                continue
            if r.status_code >= 400:
                detail = _extract_response_error_detail(r, self.api_secret)
                message = f"upstream HTTP {r.status_code}: {detail}" if detail else f"upstream HTTP {r.status_code}"
                raise UpstreamError(r.status_code, message, retry_after)
            try:
                data = r.json()
            except ValueError as e:
                if attempt + 1 < max_attempts:
                    backoff = 0.5 * (attempt + 1)
                    logger.warning("canboso %s %s returned invalid JSON (attempt %s/%s), retrying in %.1fs", method, path, attempt + 1, max_attempts, backoff)
                    time.sleep(backoff)
                    continue
                raise UpstreamError(502, "invalid upstream response") from e
            if isinstance(data, dict) and data.get("success") is False:
                detail = _sanitize_error_text(str(data.get("message") or data.get("error") or "upstream rejected request"), self.api_secret)
                raise UpstreamError(502, detail or "upstream rejected request", retry_after)
            return data
        raise UpstreamError(503, "upstream request exhausted retries")

    def invalidate_products_cache(self) -> None:
        with self._products_lock:
            self._products_cache = None

    def list_products(self, force_refresh: bool = False) -> dict[str, Any]:
        if self.products_cache_ttl_seconds > 0 and not force_refresh:
            now = time.monotonic()
            with self._products_lock:
                if self._products_cache is not None:
                    cached_at, cached_data = self._products_cache
                    if now - cached_at < self.products_cache_ttl_seconds:
                        return cached_data
        data = self._request("GET", "/api/v2/telegram-buyer/products", params={"key": self.api_secret})
        if self.products_cache_ttl_seconds > 0:
            with self._products_lock:
                self._products_cache = (time.monotonic(), data)
        return data

    def get_balance(self) -> dict[str, Any]:
        return self._request("GET", "/api/v2/telegram-buyer/balance", params={"key": self.api_secret})

    def purchase(self, key: str, payload: dict[str, Any]) -> dict[str, Any]:
        request_payload = {**payload, "key": self.api_secret}
        return self._request("POST", "/api/v2/telegram-buyer/purchase", headers={"Idempotency-Key": key}, json=request_payload)

    def get_order(self, order_code: str) -> dict[str, Any]:
        return self._request("GET", "/api/v2/telegram-buyer/orders", params={"key": self.api_secret, "orderCode": order_code})


class Channel16688Client:
    """16688 Open API adapter. Paths keep the platform's camelCase spelling."""

    def __init__(self, base_url: str, api_key: str, api_secret: str, timeout: float = 15):
        self.base_url, self.api_key, self.api_secret, self.timeout = base_url.rstrip("/"), api_key, api_secret, timeout
        self._http_client: Optional[httpx.Client] = None
        self._http_client_lock = threading.Lock()
        self._timeout_local = threading.local()

    @property
    def is_ready(self) -> bool:
        return bool(self.base_url and self.api_key.strip() and self.api_secret.strip())

    def _get_http_client(self) -> httpx.Client:
        with self._http_client_lock:
            if self._http_client is None or self._http_client.is_closed:
                self._http_client = httpx.Client(
                    limits=httpx.Limits(max_connections=16, max_keepalive_connections=8),
                )
            return self._http_client

    def close(self) -> None:
        with self._http_client_lock:
            client = self._http_client
            self._http_client = None
        if client is not None:
            try:
                client.close()
            except Exception:
                pass

    @contextmanager
    def timeout_override(self, timeout: Optional[float]):
        prev = getattr(self._timeout_local, "timeout", None)
        self._timeout_local.timeout = timeout
        try:
            yield
        finally:
            if prev is None:
                try:
                    delattr(self._timeout_local, "timeout")
                except AttributeError:
                    pass
            else:
                self._timeout_local.timeout = prev

    def _call(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        nonce = "".join(secrets.choice("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789") for _ in range(24))
        params = {**params, "app_id": self.api_key, "nonce": nonce, "timestamp": int(time.time())}
        normalized_path = path.strip("/")
        controller, action = normalized_path.split("/")[-2:]
        canonical = "&".join(f"{key}={_canonical_value(params[key])}" for key in sorted(params))
        plain = f"POST\n{controller.lower()}\n{action.lower()}\n{canonical}"
        params["sign"] = hmac.new(self.api_secret.encode(), plain.encode(), hashlib.sha256).hexdigest()
        if self.base_url.lower().endswith("/openapi") and normalized_path.lower().startswith("openapi/"):
            url = self.base_url + "/" + normalized_path[len("openapi/"):]
        else:
            url = self.base_url + "/" + normalized_path
        override_timeout = getattr(self._timeout_local, "timeout", None)
        effective_timeout = self.timeout if override_timeout is None else override_timeout
        try:
            if httpx.post is not _DEFAULT_HTTPX_POST:
                r = httpx.post(url, json=params, timeout=effective_timeout)
            else:
                r = self._get_http_client().post(url, json=params, timeout=effective_timeout)
        except httpx.TimeoutException as e:
            detail = _sanitize_error_text(str(e) or "16688 request timed out", self.api_secret, self.api_key)
            raise UpstreamTimeout(detail or "16688 request timed out") from e
        except httpx.ConnectError as e:
            raise UpstreamError(503, f"16688 network error ({type(e).__name__})", rejected=True) from e
        except httpx.HTTPError as e:
            raise UpstreamError(503, f"16688 network error ({type(e).__name__})", rejected=False) from e
        if r.status_code >= 400:
            detail = _extract_response_error_detail(r, self.api_secret, self.api_key)
            message = f"16688 HTTP {r.status_code}: {detail}" if detail else f"16688 HTTP {r.status_code}"
            raise UpstreamError(r.status_code, message, rejected=(400 <= r.status_code < 500))
        try:
            body = r.json()
        except ValueError as e:
            raise UpstreamError(502, "invalid 16688 response", rejected=False) from e
        if not isinstance(body, dict):
            raise UpstreamError(502, "invalid 16688 response", rejected=False)
        if body.get("code") not in (None, 1, "1"):
            detail = _sanitize_error_text(
                str(body.get("msg") or body.get("message") or body.get("error") or ""),
                self.api_secret,
                self.api_key,
            )
            message = detail or f"16688 business error (code={body.get('code')})"
            raise UpstreamError(502, message, rejected=True)
        return body.get("data") or body

    def stock_secret_list(
        self,
        goods_no: str,
        *,
        status: Optional[int] = None,
        keywords: str = "",
        page_no: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "goods_no": goods_no,
            "page_no": max(1, int(page_no)),
            "page_size": max(1, min(100, int(page_size))),
        }
        if status is not None:
            params["status"] = int(status)
        if keywords:
            params["keywords"] = keywords
        return self._call("openApi/stockSecret/list", params)

    def verify_order(self, code: str, goods_no: str) -> dict[str, Any]:
        card_pattern = re.compile(rf"(?<![A-Za-z0-9-]){re.escape(code)}(?![A-Za-z0-9-])")

        def matches_single_code(text: str) -> bool:
            return bool(card_pattern.search(text)) and len(set(_agiso.PLAN2_CODE_RE.findall(text))) <= 1

        trade_no = ""
        stock = self.stock_secret_list(goods_no, keywords=code, page_no=1, page_size=20)
        stock_matches = [
            item
            for item in (stock.get("list") or [])
            if isinstance(item, dict) and card_pattern.search(str(item.get("secret_code") or ""))
        ]
        if len(stock_matches) > 1:
            return {"ok": False, "error": "ORDER_NOT_ELIGIBLE"}
        if len(stock_matches) == 1:
            matched = stock_matches[0]
            try:
                secret_status = int(matched.get("status", -1))
            except (TypeError, ValueError):
                secret_status = -1
            trade_no = str(matched.get("trade_no") or "").strip()
            if secret_status != 2 or not trade_no or not matches_single_code(str(matched.get("secret_code") or "")):
                return {"ok": False, "error": "ORDER_NOT_ELIGIBLE"}
        else:
            listing = self._call("openApi/order/list", {"card_no": code, "page_no": 1, "page_size": 20})
            orders = listing.get("list") or []
            if len(orders) != 1:
                return {"ok": False, "error": "ORDER_NOT_ELIGIBLE"}
            summary = orders[0]
            if summary.get("identity") != "merchant":
                return {"ok": False, "error": "ORDER_NOT_ELIGIBLE"}
            trade_no = str(summary.get("trade_no") or "").strip()
            if not trade_no:
                return {"ok": False, "error": "ORDER_NOT_ELIGIBLE"}
        detail = self._call("openApi/order/info", {"trade_no": trade_no})
        detail_identity = detail.get("identity")
        if detail_identity is not None and detail_identity != "merchant":
            return {"ok": False, "error": "ORDER_NOT_ELIGIBLE", "trade_no": trade_no}
        cards = detail.get("cards") or []
        code_in_cards = any(
            matches_single_code(str((item.get("code") if isinstance(item, dict) else item) or ""))
            for item in cards
        )
        if detail.get("trade_no") not in (None, "", trade_no) or detail.get("goods_no") != goods_no or not code_in_cards:
            return {"ok": False, "error": "ORDER_NOT_ELIGIBLE", "trade_no": trade_no}
        try:
            status = int(detail.get("status", -1))
        except (TypeError, ValueError):
            status = -1
        if status in (2, 3):
            return {"ok": False, "error": "ORDER_NOT_ELIGIBLE", "trade_no": trade_no, "final_rejection": True}
        if status not in (4, 5):
            return {"ok": False, "error": "ORDER_NOT_ELIGIBLE", "trade_no": trade_no}
        complaints = self._call("openApi/complaint/list", {"keywords": trade_no, "page_no": 1, "page_size": 20})
        for item in complaints.get("list") or []:
            if not isinstance(item, dict) or item.get("trade_no") != trade_no:
                continue
            try:
                complaint_status = int(item.get("status", -1))
            except (TypeError, ValueError):
                complaint_status = -1
            if complaint_status in (0, 1):
                return {"ok": False, "error": "ORDER_NOT_ELIGIBLE", "trade_no": trade_no, "final_rejection": True}
            if complaint_status == 2:
                complaint_no = str(item.get("complaint_no") or "").strip()
                if not complaint_no:
                    return {"ok": False, "error": "ORDER_NOT_ELIGIBLE", "trade_no": trade_no}
                complaint_detail = self._call("openApi/complaint/detail", {"complaint_no": complaint_no})
                try:
                    complaint_result = int(complaint_detail.get("result", 0))
                except (TypeError, ValueError):
                    complaint_result = 0
                if complaint_result == 2:
                    return {"ok": False, "error": "ORDER_NOT_ELIGIBLE", "trade_no": trade_no, "final_rejection": True}
        return {"ok": True, "trade_no": trade_no}

    def stock_secret_add(self, goods_no: str, content: str) -> dict[str, Any]:
        return self._call("openApi/stockSecretBatch/add", {"goods_no": goods_no, "content": content, "split_type": 2, "remove_repeat": 1})

    def invalidate(self, goods_no: str, secret_ids: list[int]) -> dict[str, Any]:
        return self._call("openApi/stockSecret/invalidate", {"goods_no": goods_no, "ids": secret_ids})


def _parse_rule_int(
    entry: dict[str, Any],
    key: str,
    *,
    default: Optional[int] = None,
    minimum: int = 0,
    maximum: Optional[int] = None,
    idx: int = 0,
) -> int:
    raw = entry.get(key)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if default is None:
            raise ValueError(f"16688 restock rule at index {idx} requires {key}")
        value = default
    elif isinstance(raw, bool):
        raise ValueError(f"16688 restock rule at index {idx} field {key} must be an integer")
    else:
        try:
            value = int(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"16688 restock rule at index {idx} field {key} must be an integer") from exc
    if value < minimum:
        raise ValueError(f"16688 restock rule at index {idx} field {key} must be >= {minimum}")
    if maximum is not None and value > maximum:
        raise ValueError(f"16688 restock rule at index {idx} field {key} must be <= {maximum}")
    return value


def parse_env_channel16688_restock_rules(raw_json: str) -> list[dict[str, Any]]:
    text = (raw_json or "").strip()
    if not text:
        return []
    parsed = json.loads(text)
    if not isinstance(parsed, list):
        raise ValueError("PLAN2_CHANNEL16688_RESTOCK_RULES_JSON must be a JSON array")
    normalized: list[dict[str, Any]] = []
    seen_default_skus: set[str] = set()
    seen_goods: set[str] = set()
    for idx, entry in enumerate(parsed):
        if not isinstance(entry, dict):
            raise ValueError(f"16688 restock rule at index {idx} must be an object")
        sku_key = str(entry.get("sku_key") or "").strip()
        if not sku_key:
            raise ValueError(f"16688 restock rule at index {idx} requires sku_key")
        goods_no = str(entry.get("goods_no") or "").strip()
        if goods_no:
            if goods_no in seen_goods:
                raise ValueError(f"16688 restock rule at index {idx} has duplicate goods_no: {goods_no}")
            seen_goods.add(goods_no)
        else:
            if sku_key in seen_default_skus:
                raise ValueError(f"16688 restock rule at index {idx} has duplicate default sku_key: {sku_key}")
            seen_default_skus.add(sku_key)
        min_stock = _parse_rule_int(entry, "min_stock", default=0, minimum=0, idx=idx)
        target_stock = _parse_rule_int(entry, "target_stock", minimum=max(1, min_stock), idx=idx)
        max_push = _parse_rule_int(entry, "max_push", default=20, minimum=1, maximum=500, idx=idx)
        normalized.append(
            {
                "sku_key": sku_key,
                "goods_no": goods_no,
                "min_stock": min_stock,
                "target_stock": target_stock,
                "max_push": max_push,
                "enabled": bool(entry.get("enabled", True)),
                "note": str(entry.get("note") or "").strip()[:200],
            }
        )
    return normalized


def _canonical_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        normalized = _normalize_sign_value(value)
        return json.dumps(normalized, ensure_ascii=False, separators=(",", ":"))
    if value is None:
        return ""
    return str(value)


def _normalize_sign_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _normalize_sign_value(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return [_normalize_sign_value(item) for item in value]
    return value


class DryRunCanboso:
    def __init__(self, initial_balance: float = 1000.0):
        self.balance = initial_balance
        self.products = {
            "6ac26aaeec73a42d6430a837": {"productId": "6ac26aaeec73a42d6430a837", "name": "Google AI Ultra shared slot", "productType": "slot", "price": {"amount": 13.47, "currency": "USD"}, "availability": {"available": None}},
            "6b20106bc3fc8a99a255b9e7": {"productId": "6b20106bc3fc8a99a255b9e7", "name": "Google AI Ultra shared slot random credit", "productType": "slot", "price": {"amount": 17.02, "currency": "USD"}, "availability": {"available": None}},
            "6b1103e116018071fe89a263": {"productId": "6b1103e116018071fe89a263", "name": "SLOT VEO3 Ultra x20 全额配额独用 – 1个月全保修", "productType": "slot", "price": {"amount": 49.38, "currency": "USD"}, "availability": {"available": None}},
            "6b1698e604feb2c14e743f59": {"productId": "6b1698e604feb2c14e743f59", "name": "ADMIN ULTRA FULL FAM VEO 3 x20 - 25K 信用 1 个月全保", "productType": "account", "price": {"amount": 68.60, "currency": "USD"}, "availability": {"available": 340}, "purchaseRequirements": {}},
            "6b250ca5a4cec1f5ebde4ba6": {"productId": "6b250ca5a4cec1f5ebde4ba6", "name": "ADMIN ULTRA FULL FAM VEO 3 x20 - 1 个月，无保修", "productType": "account", "price": {"amount": 34.19, "currency": "USD"}, "availability": {"available": 371}, "purchaseRequirements": {}},
            "6b1b706772c369a98dd224b9": {"productId": "6b1b706772c369a98dd224b9", "name": "VIP ADMIN ULTRA FULL FAM VEO 3 x20 - 25K 信用 1 个月全保", "productType": "account", "price": {"amount": 80.04, "currency": "USD"}, "availability": {"available": 120}, "purchaseRequirements": {}},
            "6b1d4081160111bfb675e511": {"productId": "6b1d4081160111bfb675e511", "name": "VIP PRO ADMIN ULTRA FULL FAM VEO 3 x20 - 25K 信用 1 个月全保", "productType": "account", "price": {"amount": 95.28, "currency": "USD"}, "availability": {"available": 45}, "purchaseRequirements": {}},
            "6ac74ac2247ad165e50456de": {"productId": "6ac74ac2247ad165e50456de", "name": "ChatGPT Plus VIP PRO 30d", "productType": "account", "price": {"amount": 7.69, "currency": "USD"}, "availability": {"available": 19}},
            "6ae0c5f5c0080f9e151d5c21": {"productId": "6ae0c5f5c0080f9e151d5c21", "name": "ChatGPT Plus VIP Standard 30d", "productType": "account", "price": {"amount": 5.32, "currency": "USD"}, "availability": {"available": 10}},
            "6ae9c726ed6738dee170886e": {"productId": "6ae9c726ed6738dee170886e", "name": "ChatGPT Pro 100 10x 24h", "productType": "account", "price": {"amount": 65.11, "currency": "USD"}, "availability": {"available": 10}},
            "6b2f623968f8f7a5d539d5ec": {"productId": "6b2f623968f8f7a5d539d5ec", "name": "Chatgpt Pro 100 (x5) 1m 7d", "productType": "account", "price": {"amount": 68.19, "currency": "USD"}, "availability": {"available": 8}},
            "6af5b74797bebbcda854bbac": {"productId": "6af5b74797bebbcda854bbac", "name": "ChatGPT Pro 200 20x 24h", "productType": "account", "price": {"amount": 87.39, "currency": "USD"}, "availability": {"available": 10}},
            "6af5b78c97bebbcda854db3f": {"productId": "6af5b78c97bebbcda854db3f", "name": "ChatGPT Pro 500 50x 24h", "productType": "account", "price": {"amount": 141.71, "currency": "USD"}, "availability": {"available": 10}},
            "6b105c82466cf27600359526": {"productId": "6b105c82466cf27600359526", "name": "Gmail Stable YTB Trial", "productType": "account", "price": {"amount": 0.96, "currency": "USD"}, "availability": {"available": 126}},
            "6b1711233c147a05e8ec67b3": {"productId": "6b1711233c147a05e8ec67b3", "name": "Gmail Multi Trial", "productType": "account", "price": {"amount": 1.22, "currency": "USD"}, "availability": {"available": 50}},
            "6b17111e3c147a05e8ec655d": {"productId": "6b17111e3c147a05e8ec655d", "name": "Gmail Old 201X-202X YTB Trial", "productType": "account", "price": {"amount": 1.82, "currency": "USD"}, "availability": {"available": 50}},
            "6b202306c3fc8a99a25ed103": {"productId": "6b202306c3fc8a99a25ed103", "name": "CapCut Pro 30d Personal", "productType": "account", "price": {"amount": 1.33, "currency": "USD"}, "availability": {"available": 45}},
            "6b1708b83c147a05e8ea2e75": {"productId": "6b1708b83c147a05e8ea2e75", "name": "Canva Pro Team Invite 1m", "productType": "account", "price": {"amount": 0.38, "currency": "USD"}, "availability": {"available": 28}},
            "6b170a063c147a05e8ea8096": {"productId": "6b170a063c147a05e8ea8096", "name": "ChatGPT Business Slot 1m", "productType": "slot", "price": {"amount": 11.37, "currency": "USD"}, "availability": {"available": 22}},
            "6b1d8b03160111bfb6917e0c": {"productId": "6b1d8b03160111bfb6917e0c", "name": "ChatGPT Business Slot Renewable 1m", "productType": "slot", "price": {"amount": 17.05, "currency": "USD"}, "availability": {"available": 20}},
            "6b02b72a50b74633a57b789c": {"productId": "6b02b72a50b74633a57b789c", "name": "Adobe Creative Cloud Account 1m", "productType": "account", "price": {"amount": 11.37, "currency": "USD"}, "availability": {"available": 37}},
            "6b0908ffdd968f5f7c7f040d": {"productId": "6b0908ffdd968f5f7c7f040d", "name": "Adobe Creative Cloud Slot 1m", "productType": "slot", "price": {"amount": 10.10, "currency": "USD"}, "availability": {"available": 74}},
            "6b170a7c3c147a05e8ea96f8": {"productId": "6b170a7c3c147a05e8ea96f8", "name": "Claude API 10M VIP2", "productType": "account", "price": {"amount": 1.48, "currency": "USD"}, "availability": {"available": 499}},
            "6b170ac03c147a05e8eaa86e": {"productId": "6b170ac03c147a05e8eaa86e", "name": "Claude API 50M VIP2", "productType": "account", "price": {"amount": 3.22, "currency": "USD"}, "availability": {"available": 345}},
            "6b170be03c147a05e8eaee37": {"productId": "6b170be03c147a05e8eaee37", "name": "Claude API 100M VIP3", "productType": "account", "price": {"amount": 6.63, "currency": "USD"}, "availability": {"available": 131}},
            "6b170c0b3c147a05e8eaf8c9": {"productId": "6b170c0b3c147a05e8eaf8c9", "name": "Claude API 200M VIP3", "productType": "account", "price": {"amount": 10.95, "currency": "USD"}, "availability": {"available": 83}},
            "6b1704f03c147a05e8e93f7c": {"productId": "6b1704f03c147a05e8e93f7c", "name": "Codex API 10M VIP2", "productType": "account", "price": {"amount": 1.71, "currency": "USD"}, "availability": {"available": 200}},
            "6b17054e3c147a05e8e95a20": {"productId": "6b17054e3c147a05e8e95a20", "name": "Codex API 50M VIP2", "productType": "account", "price": {"amount": 3.22, "currency": "USD"}, "availability": {"available": 180}},
            "6b1705763c147a05e8e96639": {"productId": "6b1705763c147a05e8e96639", "name": "Codex API 100M VIP2", "productType": "account", "price": {"amount": 5.12, "currency": "USD"}, "availability": {"available": 120}},
            "6b1705f63c147a05e8e98764": {"productId": "6b1705f63c147a05e8e98764", "name": "Codex API 200M VIP2", "productType": "account", "price": {"amount": 9.66, "currency": "USD"}, "availability": {"available": 90}},
            "6b17066e3c147a05e8e99f05": {"productId": "6b17066e3c147a05e8e99f05", "name": "Codex API 500M VIP2", "productType": "account", "price": {"amount": 16.25, "currency": "USD"}, "availability": {"available": 50}},
            "6b1cbe27160111bfb64cde78": {"productId": "6b1cbe27160111bfb64cde78", "name": "ElevenLabs 131K Vibi.Pro", "productType": "account", "price": {"amount": 2.66, "currency": "USD"}, "availability": {"available": 513}},
            "6b26d24b4abacf639f94e0e3": {"productId": "6b26d24b4abacf639f94e0e3", "name": "Perplexity Pro 1M CDK", "productType": "account", "price": {"amount": 14.40, "currency": "USD"}, "availability": {"available": 3}},
            "6b1cbde0160111bfb64cc517": {"productId": "6b1cbde0160111bfb64cc517", "name": "ElevenLabs 300K Vibi.Pro", "productType": "account", "price": {"amount": 5.65, "currency": "USD"}, "availability": {"available": 159}},
            "6b1cbf7d160111bfb64d4a64": {"productId": "6b1cbf7d160111bfb64d4a64", "name": "ElevenLabs 1M Vibi.Pro", "productType": "account", "price": {"amount": 10.25, "currency": "USD"}, "availability": {"available": 66}},
            "6af815664d43348b7c851c12": {"productId": "6af815664d43348b7c851c12", "name": "Gemini Pro Slot 1m 5TB", "productType": "slot", "price": {"amount": 3.77, "currency": "USD"}, "availability": {"available": 7}, "purchaseRequirements": {"customerEmail": True, "quantityFixed": 1}},
            "6b26cac64abacf639f92d123": {"productId": "6b26cac64abacf639f92d123", "name": "Gemini Pro Slot 3m", "productType": "slot", "price": {"amount": 13.26, "currency": "USD"}, "availability": {"available": 35}, "purchaseRequirements": {"customerEmail": True, "quantityFixed": 1}},
            "6ae99887ed6738dee1616ef4": {"productId": "6ae99887ed6738dee1616ef4", "name": "Gemini Plus 12m Link", "productType": "account", "price": {"amount": 2.85, "currency": "USD"}, "availability": {"available": 73}},
            "6b26ca054abacf639f929a9e": {"productId": "6b26ca054abacf639f929a9e", "name": "Gmail VIP 2FA", "productType": "account", "price": {"amount": 2.28, "currency": "USD"}, "availability": {"available": 180}},
            "6b29edb2f69ee1a7b37ee72f": {"productId": "6b29edb2f69ee1a7b37ee72f", "name": "Korea Gmail 2009-2023 2FA", "productType": "account", "price": {"amount": 2.66, "currency": "USD"}, "availability": {"available": 309}},
            "6b29f05af69ee1a7b3805e25": {"productId": "6b29f05af69ee1a7b3805e25", "name": "ChatGPT Plus Apple Pay 1m", "productType": "account", "price": {"amount": 9.44, "currency": "USD"}, "availability": {"available": 125}},
            "6b09c6c75141b688825cf975": {"productId": "6b09c6c75141b688825cf975", "name": "CapCut Pro 30d Personal New", "productType": "account", "price": {"amount": 1.34, "currency": "USD"}, "availability": {"available": 23}},
            "6b2827164abacf639ff12c0d": {"productId": "6b2827164abacf639ff12c0d", "name": "CapCut Pro 6-7m", "productType": "account", "price": {"amount": 9.60, "currency": "USD"}, "availability": {"available": 27}},
            "6b22b7a4c8b23bd3888cf486": {"productId": "6b22b7a4c8b23bd3888cf486", "name": "DeepSeek API $30 1m Vibi", "productType": "account", "price": {"amount": 3.38, "currency": "USD"}, "availability": {"available": 459}},
            "6b22acbfc8b23bd38888cb3f": {"productId": "6b22acbfc8b23bd38888cb3f", "name": "Gemini API $10 1m Vibi", "productType": "account", "price": {"amount": 1.86, "currency": "USD"}, "availability": {"available": 779}},
            "6b24191fb8a94f2978802ac2": {"productId": "6b24191fb8a94f2978802ac2", "name": "MiniMax 300K Vibi.Pro", "productType": "account", "price": {"amount": 5.65, "currency": "USD"}, "availability": {"available": 229}},
            "6b26d0f24abacf639f948522": {"productId": "6b26d0f24abacf639f948522", "name": "Office 365 100GB 5 devices 2y", "productType": "account", "price": {"amount": 3.79, "currency": "USD"}, "availability": {"available": 456}},
            "6b26d0c54abacf639f94791c": {"productId": "6b26d0c54abacf639f94791c", "name": "Meitu Vip+ 30d", "productType": "account", "price": {"amount": 3.00, "currency": "USD"}, "availability": {"available": 11}},
            "6b1bae7f160111bfb6028d22": {"productId": "6b1bae7f160111bfb6028d22", "name": "Suno Pro 1m", "productType": "account", "price": {"amount": 5.69, "currency": "USD"}, "availability": {"available": 22}},
            "6b0828113eee0b05f329a979": {"productId": "6b0828113eee0b05f329a979", "name": "ChatGPT Plus 1m 24h Warranty", "productType": "account", "price": {"amount": 3.66, "currency": "USD"}, "availability": {"available": 16}},
            "6b2975548e937af9c58c4a98": {"productId": "6b2975548e937af9c58c4a98", "name": "ChatGPT Plus King 30d Full Warranty", "productType": "account", "price": {"amount": 9.47, "currency": "USD"}, "availability": {"available": 196}},
            "6acaf57afac01298227a1117": {"productId": "6acaf57afac01298227a1117", "name": "ChatGPT Plus Student 4m", "productType": "account", "price": {"amount": 30.38, "currency": "USD"}, "availability": {"available": 117}},
            "6ad4cac8c548a1744baaf7fb": {"productId": "6ad4cac8c548a1744baaf7fb", "name": "ChatGPT Go 1m Full Warranty", "productType": "account", "price": {"amount": 2.86, "currency": "USD"}, "availability": {"available": 60}},
            "6b2df239ca9f7ae66cfc0eda": {"productId": "6b2df239ca9f7ae66cfc0eda", "name": "Gmail Aged 2010-2025 YTB Trial 2FA", "productType": "account", "price": {"amount": 1.71, "currency": "USD"}, "availability": {"available": 183}},
            "6b2df234ca9f7ae66cfc0df8": {"productId": "6b2df234ca9f7ae66cfc0df8", "name": "Gmail VIP 2FA", "productType": "account", "price": {"amount": 1.90, "currency": "USD"}, "availability": {"available": 26}},
            "6b2df230ca9f7ae66cfc0cd0": {"productId": "6b2df230ca9f7ae66cfc0cd0", "name": "Gmail KR Aged 2009-2023 2FA", "productType": "account", "price": {"amount": 1.90, "currency": "USD"}, "availability": {"available": 349}},
            "6b2df22bca9f7ae66cfc0bb2": {"productId": "6b2df22bca9f7ae66cfc0bb2", "name": "Gmail Random Aged 2010-2022", "productType": "account", "price": {"amount": 1.44, "currency": "USD"}, "availability": {"available": 73}},
            "6b2df227ca9f7ae66cfc0ac0": {"productId": "6b2df227ca9f7ae66cfc0ac0", "name": "Gmail Clean Aged 2009-2022 2FA", "productType": "account", "price": {"amount": 1.71, "currency": "USD"}, "availability": {"available": 112}},
        }
        self.idempotent: dict[str, dict[str, Any]] = {}
        self.orders: dict[str, dict[str, Any]] = {}
        self.charge_count = 0

    def list_products(self, force_refresh: bool = False) -> dict[str, Any]:
        return {"walletCurrency": "USD", "products": list(self.products.values())}

    def get_balance(self) -> dict[str, Any]:
        return {"balance": self.balance, "balanceUsd": self.balance, "walletCurrency": "USD"}

    def purchase(self, key: str, payload: dict[str, Any]) -> dict[str, Any]:
        if key in self.idempotent:
            return self.idempotent[key]
        product = self.products[payload["product_id"]]
        quantity = int(payload["quantity"])
        amount = float(product["price"]["amount"]) * quantity
        if self.balance < amount:
            raise UpstreamError(400, "insufficient balance")
        self.balance -= amount
        self.charge_count += 1
        order_code = "DRY-" + secrets.token_hex(6).upper()
        product_id = payload["product_id"]
        if product["productType"] == "account":
            if product_id in {"6ae9c726ed6738dee170886e", "6af5b74797bebbcda854bbac", "6af5b78c97bebbcda854db3f"}:
                response = {"order": {"orderCode": order_code, "status": "paid", "fulfillmentStatus": "waiting_seller", "productId": product_id}, "payment": {"amount": amount, "currency": "USD"}}
                self.orders[order_code] = {"orderCode": order_code, "status": "paid", "deliveredAt": None}
                self.idempotent[key] = response
                return response
            if product_id == "6b250ca5a4cec1f5ebde4ba6":
                delivery = {"accounts": [{"user": "ultra-mother-demo@gmail.com", "password": "DryRunUltraMother!123", "otherInfo": "JBSWY3DPEHPK3PXP"}]}
            if product_id in {
                "6b1698e604feb2c14e743f59",
                "6b1b706772c369a98dd224b9",
                "6b1d4081160111bfb675e511",
            }:
                if payload.get("customer_email") or payload.get("customer_accounts"):
                    response = {
                        "order": {
                            "orderCode": order_code,
                            "status": "paid",
                            "fulfillmentStatus": "waiting_seller",
                            "productId": product_id,
                            "customerEmail": payload.get("customer_email"),
                        },
                        "payment": {"amount": amount, "currency": "USD"},
                    }
                    self.orders[order_code] = {"orderCode": order_code, "status": "paid", "deliveredAt": None}
                    self.idempotent[key] = response
                    return response
                delivery = {"accounts": [{"user": "store-ultra@example.com", "password": "redacted", "verifyEmail": "redacted"}]}
            elif product_id in {"6ac74ac2247ad165e50456de", "6ae0c5f5c0080f9e151d5c21", "6b29f05af69ee1a7b3805e25"}:
                delivery = {"accounts": [{"user": "gpt-plus-demo@example.com", "password": "DryRunPassword!123", "otherInfo": "JBSWY3DPEHPK3PXP"}]}
            elif product_id == "6b0828113eee0b05f329a979":
                delivery = {"accounts": ["gpt-plus-24h-demo@example.com|DryRunPassword!24h|JBSWY3DPEHPK3PXP|gpt-plus-24h-mail@example.com"]}
            elif product_id == "6b2975548e937af9c58c4a98":
                delivery = {"accounts": ["gpt-plus-king-demo@gmail.com|DryRunKing!123|JBSWY3DPEHPK3PXP"]}
            elif product_id == "6acaf57afac01298227a1117":
                delivery = {"accounts": ["gpt-student-4m-demo@example.com|DryRunStudent4m!123|JBSWY3DPEHPK3PXP"]}
            elif product_id == "6ad4cac8c548a1744baaf7fb":
                delivery = {"accounts": ["gpt-go-demo@example.com|DryRunGo!123|JBSWY3DPEHPK3PXP|gpt-go-mail@example.com"]}
            elif product_id in {"6b26ca054abacf639f929a9e", "6b29edb2f69ee1a7b37ee72f"}:
                delivery = {"accounts": [{"user": "gmail-vip-demo@gmail.com", "password": "DryRunGmailVip!123", "otherInfo": "JBSWY3DPEHPK3PXP"}]}
            elif product_id == "6b2df239ca9f7ae66cfc0eda":
                delivery = {"accounts": [{"user": "gmail-old-demo@gmail.com", "password": "DryRunGmailOld!123", "verifyEmail": "old-recovery@example.com", "otherInfo": "JBSWY3DPEHPK3PXP"}]}
            elif product_id in {"6b2df234ca9f7ae66cfc0df8", "6b2df230ca9f7ae66cfc0cd0"}:
                delivery = {"accounts": ["gmail-aged-2fa-demo@gmail.com|DryRunGmailAged!123|JBSWY3DPEHPK3PXP"]}
            elif product_id in {"6b2df22bca9f7ae66cfc0bb2", "6b2df227ca9f7ae66cfc0ac0"}:
                delivery = {"accounts": ["gmail-clean-aged-demo@gmail.com|DryRunGmailClean!123|clean-recovery@example.com|JBSWY3DPEHPK3PXP"]}
            elif product_id == "6ae99887ed6738dee1616ef4":
                delivery = {"accounts": ["https://one.google.com/ai-student?token=DRYRUNGPLUS12M"]}
            elif product_id == "6b17111e3c147a05e8ec655d":
                delivery = {"accounts": [{"user": "gmail-old-demo@gmail.com", "password": "DryRunGmailOld!123", "verifyEmail": "old-recovery@example.com"}]}
            elif product_id in {"6b202306c3fc8a99a25ed103", "6b09c6c75141b688825cf975", "6b2827164abacf639ff12c0d"}:
                delivery = {"accounts": [{"user": "capcut-pro-demo@example.com", "password": "DryRunCapCut!123"}]}
            elif product_id == "6b22b7a4c8b23bd3888cf486":
                delivery = {"accounts": ["https://vibi.top|VIBI-DS30-DRYRUN-01"]}
            elif product_id == "6b22acbfc8b23bd38888cb3f":
                delivery = {"accounts": ["https://vibi.top|VIBI-GV10-DRYRUN-01"]}
            elif product_id == "6b24191fb8a94f2978802ac2":
                delivery = {"accounts": ["https://vibi.pro|VIBI-MM300K-DRYRUN-01"]}
            elif product_id == "6b26d0f24abacf639f948522":
                delivery = {"accounts": [{"user": "o365-demo@example.onmicrosoft.com", "password": "DryRunOffice!123"}]}
            elif product_id == "6b26d0c54abacf639f94791c":
                delivery = {"accounts": [{"user": "+84901234567", "password": "DryRunMeitu!123"}]}
            elif product_id == "6b1bae7f160111bfb6028d22":
                delivery = {"accounts": [{"user": "suno-demo@example.com", "password": "DryRunSuno!123", "verifyEmail": "suno-recovery@example.com"}]}
            elif product_id == "6b1708b83c147a05e8ea2e75":
                delivery = {"accounts": ["https://www.canva.com/brand/join?token=DRYRUNCANVA001"]}
            elif product_id == "6b02b72a50b74633a57b789c":
                delivery = {"accounts": ["adobe-demo@example.com|MailPass!123|AdobePass!456"]}
            elif product_id == "6b170a7c3c147a05e8ea96f8":
                delivery = {"accounts": ["https://api.nghimmo.com/redeem|sk-vip2-10m-dryrun-key"]}
            elif product_id == "6b170ac03c147a05e8eaa86e":
                delivery = {"accounts": ["https://api.nghimmo.com/redeem|sk-vip2-50m-dryrun-key"]}
            elif product_id == "6b170be03c147a05e8eaee37":
                delivery = {"accounts": ["https://redeem.teamsoclo.site|CDK-VIP3-100M-DRYRUN"]}
            elif product_id == "6b170c0b3c147a05e8eaf8c9":
                delivery = {"accounts": ["https://redeem.teamsoclo.site|CDK-VIP3-200M-DRYRUN"]}
            elif product_id == "6b1704f03c147a05e8e93f7c":
                delivery = {"accounts": ["https://redeem.teamsoclo.site/|CDK-CODEX-10M-DRYRUN"]}
            elif product_id == "6b17054e3c147a05e8e95a20":
                delivery = {"accounts": ["https://redeem.teamsoclo.site/|CDK-CODEX-50M-DRYRUN"]}
            elif product_id == "6b1705763c147a05e8e96639":
                delivery = {"accounts": ["https://redeem.teamsoclo.site/|CDK-CODEX-100M-DRYRUN"]}
            elif product_id == "6b1705f63c147a05e8e98764":
                delivery = {"accounts": ["https://redeem.teamsoclo.site/|CDK-CODEX-200M-DRYRUN"]}
            elif product_id == "6b17066e3c147a05e8e99f05":
                delivery = {"accounts": ["https://redeem.teamsoclo.site/|CDK-CODEX-500M-DRYRUN"]}
            elif product_id == "6b1cbe27160111bfb64cde78":
                delivery = {"accounts": ["https://vibi.pro|VIBI-131K-DRYRUN-01"]}
            elif product_id == "6b26d24b4abacf639f94e0e3":
                delivery = {"accounts": ["https://aizugo.com|PPLX-CDK-DRYRUN-01"]}
            elif product_id == "6b1cbde0160111bfb64cc517":
                delivery = {"accounts": ["https://vibi.pro|VIBI-300K-DRYRUN-01"]}
            elif product_id == "6b1cbf7d160111bfb64d4a64":
                delivery = {"accounts": ["https://vibi.pro|VIBI-1M-DRYRUN-01"]}
            else:
                delivery = {"accounts": [{"user": "gmail-demo@gmail.com", "password": "DryRunGmail!123"}]}
            response = {"order": {"orderCode": order_code, "status": "completed", "productId": product_id}, "payment": {"amount": amount, "currency": "USD"}, "delivery": delivery}
            self.orders[order_code] = {"orderCode": order_code, "status": "completed", "delivery": delivery}
        else:
            response = {"order": {"orderCode": order_code, "status": "paid", "fulfillmentStatus": "waiting_seller", "productId": product_id}}
            self.orders[order_code] = {"orderCode": order_code, "status": "paid", "deliveredAt": None}
        self.idempotent[key] = response
        return response

    def get_order(self, order_code: str) -> dict[str, Any]:
        return {"orders": [self.orders[order_code]]}


class DryRun16688:
    def __init__(self):
        self.orders: dict[str, dict[str, Any]] = {}
        self.complaints: set[str] = set()
        self.imported: list[str] = []
        self.stock: dict[str, list[dict[str, Any]]] = {}
        self._next_id = 1

    @property
    def is_ready(self) -> bool:
        return True

    def stock_secret_add(self, goods_no: str, content: str) -> dict[str, Any]:
        blocks = [block.strip() for block in content.split("\n\n") if block.strip()]
        bucket = self.stock.setdefault(goods_no, [])
        existing = {entry["secret_code"] for entry in bucket}
        added = 0
        dup = 0
        for block in blocks:
            if block in existing:
                dup += 1
                continue
            existing.add(block)
            bucket.append(
                {
                    "id": self._next_id,
                    "secret_code": block,
                    "batch_no": "DRY-BATCH",
                    "status": 0,
                    "first": 0,
                    "trade_no": "",
                }
            )
            self._next_id += 1
            added += 1
        self.imported.extend([line for line in content.splitlines() if line.startswith("CODE-")])
        available = sum(1 for item in bucket if item["status"] == 0)
        return {
            "goods_no": goods_no,
            "import_count": added,
            "stock_dup_count": dup,
            "available_quantity": available,
        }

    def stock_secret_list(
        self,
        goods_no: str,
        *,
        status: Optional[int] = None,
        keywords: str = "",
        page_no: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        bucket = list(self.stock.get(goods_no, []))
        available = sum(1 for item in bucket if item["status"] == 0)
        locked = sum(1 for item in bucket if item["status"] == 1)
        sold = sum(1 for item in bucket if item["status"] == 2)
        filter_map = {0: 0, 1: 2, 3: 3, 4: 4}
        filtered = bucket
        if status is not None:
            target = filter_map.get(int(status), int(status))
            filtered = [item for item in filtered if item["status"] == target]
        if keywords:
            filtered = [
                item
                for item in filtered
                if keywords in item["secret_code"] or keywords in str(item.get("trade_no") or "")
            ]
        start = (max(1, page_no) - 1) * max(1, page_size)
        end = start + max(1, page_size)
        return {
            "goods_no": goods_no,
            "total": len(filtered),
            "available_quantity": available,
            "locked_quantity": locked,
            "sold_quantity": sold,
            "list": [dict(item) for item in filtered[start:end]],
        }

    def verify_order(self, code: str, goods_no: str) -> dict[str, Any]:
        return {"ok": True, "trade_no": "DRY-16688-" + code[-8:]}

