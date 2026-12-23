from __future__ import annotations

import asyncio
from collections import deque
from contextlib import asynccontextmanager
import csv
from datetime import date, datetime, timedelta, timezone
import hmac
import io
import ipaddress
import json
import logging
import math
from pathlib import Path
import re
import threading
import time
from typing import Any, Optional
from urllib.parse import parse_qsl

from fastapi import BackgroundTasks, Body, Depends, FastAPI, Header, HTTPException, Query, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from pydantic import ValidationError
from starlette.datastructures import UploadFile as StarletteUploadFile
from starlette.routing import Match

from .agiso import (
    AOPIC_AUTO_SEND_SUCCESS,
    AgisoClient,
    AgisoError,
    DryRunAgisoClient,
    build_redeem_url,
    format_delivery_message,
    verify_agiso_push_signature,
)
from .agent_service import AgentService, AgentServiceError
from .config import Settings
from .db import Ledger
from .dot_fulfillment import parse_dot_state
from .gateways import CanbosoClient, Channel16688Client, DryRun16688, DryRunCanboso, UpstreamError, UpstreamTimeout
from .models import (
    AdminBatchCodeActionRequest,
    AdminCreateAgentRequest,
    AdminResetAgentCredentialsRequest,
    AdminUpdateAgentOverridesRequest,
    AdminUpdateAgentPricingRequest,
    AdminUpdateAgentRequest,
    AdminWalletAdjustRequest,
    AgentCreateOrderRequest,
    AgentLoginRequest,
    AgentRefundUnusedRequest,
    AgentSandboxDeliverRequest,
    AgentSelfSettingsPatchRequest,
    AgisoOrderRetryRequest,
    AgisoPushCardsRequest,
    AgisoRestockRequest,
    AgisoSkuMappingRequest,
    AgisoSyncOrdersRequest,
    BatchRequest,
    BuyerRecheckRequest,
    Channel16688ReclaimCodesRequest,
    Channel16688RestockRequest,
    DotDispatchRequest,
    DotManualUpdateRequest,
    DotWebhookRequest,
    ExclusiveActivatedRequest,
    ExclusiveSettingsPatchRequest,
    IssueRequest,
    ManualDeliveryRequest,
    RedeemRequest,
    ResetUnusedRequest,
    RetentionSendReminderRequest,
    RetryRequest,
    RevokeRequest,
    SkuPatchRequest,
    UpstreamRebindSkuRequest,
    UpstreamRefundRequest,
    WarrantyAckRequest,
    WarrantyForm,
)
from .service import (
    ALLOWED_CHANNELS,
    CANBOSO_CANCELLED_STATUSES,
    COMPLETED_ADMIN_SQL,
    DISPATCHED_UNUSED_SQL,
    IN_STOCK_SQL,
    MANUAL_ATTENTION_SQL,
    NON_IN_STOCK_SQL,
    PENDING_WARRANTY_ACK_SQL,
    Mailer,
    SKUS,
    Service,
    is_exclusive_admin_sku,
    normalize_public_code,
)


logger = logging.getLogger(__name__)

RECONCILIATION_CSV_COLUMNS = [
    "采购单号",
    "来源",
    "商品名称",
    "商家名称",
    "数量",
    "原币币种",
    "原币金额",
    "付款时间",
    "状态",
    "关联渠道",
    "关联销售单号",
    "关联子单号",
    "兑换码",
    "SKU",
]


def _parse_iso_date_param(raw: Optional[str], field_name: str) -> Optional[str]:
    if raw is None:
        return None
    trimmed = raw.strip()
    if not trimmed:
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", trimmed):
        raise ValueError(f"{field_name} 必须为 YYYY-MM-DD 格式")
    try:
        date.fromisoformat(trimmed)
    except ValueError as exc:
        raise ValueError(f"{field_name} 不是合法日期") from exc
    return trimmed


def error(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error_code": code, "message": message})


def status_for(code: str) -> int:
    return {
        "CODE_NOT_FOUND": 404,
        "UNKNOWN_SKU": 404,
        "WARRANTY_SAME_AS_STORE_EMAIL": 400,
        "INVALID_QUICK_FILTER": 400,
        "INVALID_PRODUCT_ID": 422,
        "CATALOG_ONLY_PRODUCT": 422,
        "INVALID_MAX_COST": 422,
        "CODE_REVOKED": 409,
        "CONCURRENT_IN_PROGRESS": 409,
        "ORDER_NOT_ELIGIBLE": 409,
        "CANNOT_REVOKE_COMPLETED": 409,
        "RETRY_NOT_AVAILABLE": 409,
        "RESET_NOT_AVAILABLE": 409,
        "UPSTREAM_ORDER_EXISTS": 409,
        "CANBOSO_ORDER_CANCELLED": 409,
        "UPSTREAM_ORDER_ACTIVE": 409,
        "NO_UPSTREAM_ORDER": 409,
        "WARRANTY_LOCKED": 409,
        "WARRANTY_NOT_APPLICABLE": 409,
        "WARRANTY_NOT_ALLOWED": 409,
        "RETENTION_NOT_ELIGIBLE": 409,
        "RETENTION_KIND_MISMATCH": 409,
        "MANUAL_DELIVERY_NOT_APPLICABLE": 409,
        "MANUAL_DELIVERY_NOT_ALLOWED": 409,
        "MANUAL_DELIVERY_EMPTY": 422,
        "INVALID_EMAIL": 422,
        "EMAIL_MISMATCH": 422,
        "MERCHANT_RECIPIENT_CONFIRMATION_REQUIRED": 422,
        "PREFLIGHT_REQUIRED": 422,
        "INVALID_SCREENSHOT_TYPE": 422,
        "SCREENSHOT_TOO_LARGE": 422,
        "SCREENSHOT_EMPTY": 422,
        "NOTE_TOO_LONG": 422,
        "INVALID_CHANNEL": 422,
        "GOODS_NO_REQUIRED": 422,
        "TG_NOT_CONFIGURED": 503,
        "TG_FORWARD_FAILED": 503,
        "SMTP_NOT_CONFIGURED": 503,
        "SMTP_ERROR": 503,
        "EXCLUSIVE_INVITE_EMAIL_NOT_CONFIGURED": 503,
        "DOT_NOT_CONFIGURED": 503,
        "DOT_WEBHOOK_NOT_CONFIGURED": 503,
        "DOT_IMAP_NOT_CONFIGURED": 503,
        "DOT_ALREADY_DISPATCHED": 409,
        "DOT_INVALID_PAYLOAD": 400,
        "DOT_NOT_APPLICABLE": 409,
        "NON_GOOGLE_EMAIL_NOT_SUPPORTED": 400,
        "DOT_CONFIG_INCOMPLETE": 400,
        "DOT_CONFLICT_EXISTING_UPSTREAM": 409,
        "RECHECK_CONFIRM_REQUIRED": 400,
        "RECHECK_NOT_AVAILABLE": 409,
        "RECHECK_LIMIT_REACHED": 409,
        "RECHECK_COOLDOWN": 429,
        "SERVICE_TEMPORARILY_UNAVAILABLE": 503,
    }.get(code, 503)


def create_app(
    settings: Optional[Settings] = None,
    canboso: Any = None,
    channel: Any = None,
    mailer: Optional[Mailer] = None,
    agiso: Any = None,
    tg_forwarder: Any = None,
    imap_client: Any = None,
    dot_status_client: Any = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    settings.prepare()
    ledger = Ledger(settings.db_path)
    canboso = canboso or (
        DryRunCanboso()
        if settings.execution_mode == "dry_run"
        else CanbosoClient(
            settings.canboso_base_url,
            settings.canboso_api_secret,
            settings.canboso_timeout_seconds,
            settings.canboso_products_cache_ttl_seconds,
            settings.canboso_get_retries,
            proxy_url=settings.canboso_proxy_url,
        )
    )
    channel = channel or (DryRun16688() if settings.execution_mode == "dry_run" else Channel16688Client(settings.channel16688_base_url, settings.channel16688_api_key, settings.channel16688_api_secret, settings.canboso_timeout_seconds))
    agiso = agiso or (
        DryRunAgisoClient()
        if settings.execution_mode == "dry_run"
        else AgisoClient(
            settings.agiso_api_base_url,
            settings.agiso_app_secret,
            settings.agiso_access_token,
            settings.agiso_timeout_seconds,
        )
    )
    mailer = mailer or Mailer(settings)
    service = Service(
        ledger,
        settings,
        canboso,
        channel,
        mailer,
        agiso=agiso,
        tg_forwarder=tg_forwarder,
        imap_client=imap_client,
        dot_status_client=dot_status_client,
    )
    agent_service = AgentService(ledger, settings, service)

    poller_health: dict[str, Any] = {
        "alive": False,
        "last_tick_at": None,
        "last_fast_tick_at": None,
        "last_error": None,
        "consecutive_errors": 0,
        "interval_seconds": max(10, int(settings.poll_interval_seconds or 120)),
        "fast_interval_seconds": max(10, int(getattr(settings, "fast_poll_interval_seconds", 60) or 60)),
    }

    def poll_one(code: str) -> str | None:
        failure: str | None = None

        def record_error(exc: Exception) -> None:
            nonlocal failure
            if isinstance(exc, (UpstreamTimeout, TimeoutError)):
                failure = "timeout"
            elif isinstance(exc, UpstreamError) and exc.status_code == 429:
                failure = "cooldown"
            else:
                failure = "error"

        try:
            service.poll(code, on_poll_error=record_error)
        except Exception as exc:
            if failure is None:
                record_error(exc)
            logger.warning("background poll failed error=%s", type(exc).__name__)
            service.alert(code, "UPSTREAM_ERROR")
        return failure

    async def _run_poll_sweep(*, fast_only: bool = False) -> dict[str, int | bool]:
        try:
            recovered = await asyncio.to_thread(service.recover_stuck_purchasing)
            if recovered:
                logger.warning("recovered stuck purchasing count=%s", len(recovered))
        except Exception as exc:
            logger.warning("stuck purchasing recovery failed error=%s", type(exc).__name__)
        if fast_only:
            recent_cutoff = (datetime.now(timezone.utc).astimezone() - timedelta(hours=2)).isoformat()
            rows, eligible = await asyncio.to_thread(
                ledger.list_codes,
                (
                    "status='waiting_fulfillment' AND ("
                    "julianday(COALESCE(NULLIF(submitted_at, ''), created_at)) >= julianday(?) "
                    "OR sku_key = 'ultra_exclusive_admin' "
                    "OR last_error_code = 'TG_BOT_DELIVERY_PENDING' "
                    "OR sku_key IN (SELECT sku_key FROM sku_settings WHERE product_type = 'account')"
                    ")"
                ),
                (recent_cutoff,),
                100,
                0,
                "poll_oldest_first",
            )
        else:
            rows, eligible = await asyncio.to_thread(
                ledger.list_codes,
                "status='waiting_fulfillment'",
                (),
                500,
                0,
                "poll_oldest_first",
            )
        oldest = None
        if rows:
            first = rows[0]
            oldest = service._parse_iso_dt(first.get("last_polled_at") or first.get("submitted_at") or first.get("created_at"))
        oldest_wait = max(0, int((datetime.now(timezone.utc) - oldest).total_seconds())) if oldest else None
        attempted = succeeded = 0
        stopped_reason = ""
        consecutive_timeouts = 0
        canboso_attempted = False
        cooldown_fn = getattr(canboso, "cooldown_remaining", None)
        order_delay = max(0.0, float(settings.poll_order_delay_seconds))

        def cooling_down() -> bool:
            remaining = float(cooldown_fn("orders") or 0.0) if callable(cooldown_fn) else 0.0
            if remaining <= 0:
                return False
            logger.warning(
                "background poll paused for canboso cooldown remaining=%.1fs processed=%s/%s",
                remaining, attempted, len(rows),
            )
            return True

        for row in rows:
            is_dot = parse_dot_state(row.get("dot_fulfillment_json")).get("provider") == "dot_email"
            if not is_dot:
                if stopped_reason:
                    continue
                if cooling_down():
                    stopped_reason = "cooldown"
                    continue
                if canboso_attempted and order_delay > 0:
                    await asyncio.sleep(order_delay)
                    if cooling_down():
                        stopped_reason = "cooldown"
                        continue
                canboso_attempted = True
            attempted += 1
            failure = await asyncio.to_thread(poll_one, row["code"])
            if failure is None:
                succeeded += 1
            if is_dot:
                continue
            consecutive_timeouts = consecutive_timeouts + 1 if failure == "timeout" else 0
            if failure == "cooldown":
                stopped_reason = "cooldown"
            elif consecutive_timeouts >= 2:
                stopped_reason = "timeout"
                logger.warning(
                    "background poll aborted after %s consecutive canboso timeouts processed=%s/%s",
                    consecutive_timeouts, attempted, len(rows),
                )
        counts = {"attempted": attempted, "succeeded": succeeded, "failed": attempted - succeeded}
        poller_health["last_sweep"] = {
            "fast_only": fast_only, "eligible": eligible, "selected": len(rows),
            **counts, "polled": attempted, "unprocessed": eligible - succeeded,
            "stop_reason": stopped_reason or None, "oldest_wait_seconds": oldest_wait,
        }
        return {"total": len(rows), "polled": attempted, "aborted": bool(stopped_reason), **counts}

    async def run_poll_sweep(*, fast_only: bool = False) -> dict[str, int | bool]:
        # Existing direct sweep callers expect exactly these keys and count attempts as polled.
        result = await _run_poll_sweep(fast_only=fast_only)
        return {key: result[key] for key in ("total", "polled", "aborted")}

    async def run_fast_poll_sweep() -> dict[str, int | bool]:
        return await run_poll_sweep(fast_only=True)

    async def run_poller_step(
        *,
        run_regular: bool,
        sweep_fn: Any = None,
    ) -> dict[str, Any]:
        target_sweep = _run_poll_sweep if sweep_fn is None or sweep_fn is run_poll_sweep else sweep_fn
        try:
            res = await target_sweep(fast_only=not run_regular)
            succeeded = res.get("succeeded", res.get("polled", 0))
            if res.get("aborted") or res.get("failed") or succeeded < res.get("total", 0):
                poller_health["consecutive_errors"] += 1
                poller_health["last_error"] = "poll_sweep_incomplete"
                return {"ok": False, "result": res, "error": "poll_sweep_incomplete"}
            now_iso_str = datetime.now(timezone.utc).astimezone().isoformat()
            if run_regular:
                poller_health["last_tick_at"] = now_iso_str
            poller_health["last_fast_tick_at"] = now_iso_str
            poller_health["consecutive_errors"] = 0
            poller_health["last_error"] = None
            return {"ok": True, "result": res}
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            poller_health["consecutive_errors"] = int(poller_health.get("consecutive_errors") or 0) + 1
            poller_health["last_error"] = f"{type(exc).__name__}: {str(exc) or 'unknown'}"[:300]
            logger.warning(
                "poller tick failed consecutive_errors=%s error=%s",
                poller_health["consecutive_errors"],
                poller_health["last_error"],
            )
            return {"ok": False, "error": poller_health["last_error"]}

    async def poller() -> None:
        poller_health["alive"] = True
        fast_interval = max(10, int(getattr(settings, "fast_poll_interval_seconds", 60) or 60))
        regular_interval = max(10, int(settings.poll_interval_seconds or 120))
        last_regular_mono = 0.0
        try:
            await asyncio.sleep(min(10, fast_interval))
            while True:
                now_mono = time.monotonic()
                do_regular = (last_regular_mono == 0.0) or ((now_mono - last_regular_mono) >= regular_interval)
                outcome = await run_poller_step(run_regular=do_regular)
                if outcome["ok"]:
                    if do_regular:
                        last_regular_mono = time.monotonic()
                    sleep_for = fast_interval
                else:
                    err_count = int(poller_health.get("consecutive_errors") or 1)
                    sleep_for = min(300, max(5, 5 * (2 ** min(err_count - 1, 6))))
                    if outcome.get("error") == "poll_sweep_incomplete":
                        sleep_for = max(fast_interval, sleep_for)
                await asyncio.sleep(sleep_for)
        except asyncio.CancelledError:
            poller_health["alive"] = False
            raise
        finally:
            poller_health["alive"] = False

    async def agiso_poller() -> None:
        while True:
            await asyncio.sleep(max(15, settings.agiso_poll_interval_seconds))
            if not settings.agiso_poll_enabled or not getattr(agiso, "is_ready", False):
                continue
            if service.agiso_error16_cooldown_remaining() > 0:
                continue
            try:
                await asyncio.to_thread(service.sync_agiso_orders)
            except Exception as exc:
                logger.warning("background agiso sync failed error=%s", type(exc).__name__)
                hour_bucket = datetime.now(timezone.utc).strftime("%Y%m%d%H")
                detail = str(exc)[:300]

                def _record_poll_error() -> None:
                    recorded = service._record_agiso_error_event(
                        exc=exc,
                        source="poll",
                        from_platform="TbAlds",
                        aopic=None,
                        tid="",
                        oid="",
                        status="poll_error",
                        detail=detail,
                    )
                    if recorded:
                        service._agiso_alert(
                            f"poll-error:{hour_bucket}",
                            "阿奇索定时补漏巡检失败（需排查）",
                            f"后台定时同步阿奇索订单失败（{type(exc).__name__}）：{detail}",
                        )

                try:
                    await asyncio.to_thread(_record_poll_error)
                except Exception:
                    logger.warning("recording agiso poll error failed")

    async def agiso_restocker() -> None:
        while True:
            await asyncio.sleep(max(30, settings.agiso_restock_interval_seconds))
            if not settings.agiso_restock_enabled or not getattr(agiso, "is_ready", False):
                continue
            if service.agiso_error16_cooldown_remaining() > 0:
                continue
            try:
                await asyncio.to_thread(service.check_and_restock_agiso_cards, trigger="scheduler")
            except Exception as exc:
                logger.warning("background agiso restock failed error=%s", type(exc).__name__)

    async def channel16688_restocker() -> None:
        while True:
            await asyncio.sleep(max(30, settings.channel16688_restock_interval_seconds))
            if not settings.channel16688_restock_enabled or not service._channel16688_ready():
                continue
            try:
                await asyncio.to_thread(service.check_and_restock_channel16688_cards, trigger="scheduler")
            except Exception as exc:
                logger.warning("background channel16688 restock failed error=%s", type(exc).__name__)

    async def low_balance_recovery_poller() -> None:
        await asyncio.sleep(15)
        while True:
            try:
                await asyncio.to_thread(service.recover_low_balance_codes)
            except Exception as exc:
                logger.warning("background low-balance recovery failed error=%s", type(exc).__name__)
            await asyncio.sleep(max(15, settings.low_balance_recovery_interval_seconds))

    async def preflight_recovery_poller() -> None:
        await asyncio.sleep(5)
        while True:
            try:
                await asyncio.to_thread(service.recover_preflight_codes)
            except Exception as exc:
                logger.warning("background preflight recovery failed error=%s", type(exc).__name__)
            await asyncio.sleep(max(15, settings.fast_poll_interval_seconds))

    async def run_dot_reply_sweep() -> dict[str, Any]:
        raw_active = await asyncio.to_thread(
            ledger.list_active_dot_waiting_codes, include_recent_manual_review_days=7
        )
        active_rows = [
            row
            for row in raw_active
            if parse_dot_state(row.get("dot_fulfillment_json")).get("provider") == "dot_email"
        ]
        if not active_rows:
            return {"active": 0, "synced": False, "updated_codes": [], "timeout_alerted": []}
        updated_codes: list[str] = []
        synced = False
        if service._dot_imap_enabled() and getattr(service.imap_client, "is_configured", False):
            sync_result, sync_err = await asyncio.to_thread(service.sync_dot_replies)
            if not sync_err:
                synced = True
                updated_codes = list(sync_result.get("updated_codes") or [])
        timeout_alerted = await asyncio.to_thread(service.check_dot_reply_timeouts)
        return {
            "active": len(active_rows),
            "synced": synced,
            "updated_codes": updated_codes,
            "timeout_alerted": timeout_alerted,
        }

    async def dot_reply_poller() -> None:
        await asyncio.sleep(5)
        while True:
            try:
                await run_dot_reply_sweep()
            except Exception as exc:
                logger.warning("background dot reply sweep failed error=%s", type(exc).__name__)
            await asyncio.sleep(max(10, int(settings.dot_imap_poll_interval_seconds or 30)))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        tasks = [asyncio.create_task(poller()), asyncio.create_task(dot_reply_poller())]
        if settings.low_balance_auto_recovery_enabled:
            tasks.append(asyncio.create_task(low_balance_recovery_poller()))
        tasks.append(asyncio.create_task(preflight_recovery_poller()))
        if settings.agiso_poll_enabled:
            tasks.append(asyncio.create_task(agiso_poller()))
        if settings.agiso_restock_enabled:
            tasks.append(asyncio.create_task(agiso_restocker()))
        if settings.channel16688_restock_enabled:
            tasks.append(asyncio.create_task(channel16688_restocker()))
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for client in (service.imap_client, service.channel):
                try:
                    close_fn = getattr(client, "close", None)
                    if callable(close_fn):
                        close_fn()
                except Exception:
                    pass

    app = FastAPI(title="Plan 2 Redeem Service", version="1.0.0", lifespan=lifespan)
    app.add_middleware(GZipMiddleware, minimum_size=500)

    _rate_limit_lock = threading.Lock()
    _rate_limit_buckets: dict[tuple[str, str], deque[float]] = {}

    def _rate_limit_reset() -> None:
        with _rate_limit_lock:
            _rate_limit_buckets.clear()

    def _resolve_client_ip(request: Request) -> str:
        return _extract_client_ip(request, settings.trusted_proxy_ips) or "unknown"

    def _check_rate_limit(
        bucket_name: str,
        client_ip: str,
        limit: int,
        window_seconds: float = 60.0,
        *,
        record: bool = True,
    ) -> Optional[int]:
        if limit <= 0:
            return None
        now_mono = time.monotonic()
        cutoff = now_mono - window_seconds
        key = (bucket_name, client_ip)
        with _rate_limit_lock:
            if len(_rate_limit_buckets) > 2048:
                stale_keys = [k for k, dq in _rate_limit_buckets.items() if not dq or dq[-1] < cutoff]
                for stale_k in stale_keys:
                    _rate_limit_buckets.pop(stale_k, None)
            dq = _rate_limit_buckets.get(key)
            if dq is None:
                if not record:
                    return None
                dq = deque()
                _rate_limit_buckets[key] = dq
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit:
                retry_after = max(1, int(math.ceil(window_seconds - (now_mono - dq[0]))))
                return retry_after
            if record:
                dq.append(now_mono)
            return None

    @app.middleware("http")
    async def security_and_rate_limit_middleware(request: Request, call_next: Any) -> Response:
        path = request.url.path or ""
        norm_path = path.rstrip("/")
        client_ip = _resolve_client_ip(request)
        admin_auth_fail_limit = int(getattr(settings, "admin_login_rate_limit_per_min", 15) or 15)
        is_admin_non_login = path.startswith("/api/v1/admin/") and norm_path != "/api/v1/admin/login"
        if settings.rate_limit_enabled:
            limit_cfg: Optional[tuple[str, int]] = None
            if path.startswith("/api/v1/public/codes/"):
                limit_cfg = ("public_codes", int(getattr(settings, "public_code_rate_limit_per_min", 60) or 60))
            elif norm_path == "/api/v1/admin/login":
                limit_cfg = ("admin_login", admin_auth_fail_limit)
            elif norm_path == "/api/v1/agent/auth/login":
                limit_cfg = ("agent_login", admin_auth_fail_limit)
            retry_after: Optional[int] = None
            if limit_cfg is not None:
                retry_after = _check_rate_limit(limit_cfg[0], client_ip, limit_cfg[1], record=True)
            elif is_admin_non_login:
                retry_after = _check_rate_limit("admin_auth_fail", client_ip, admin_auth_fail_limit, record=False)
            if retry_after is not None:
                resp = JSONResponse(
                    status_code=429,
                    content={
                        "error_code": "RATE_LIMITED",
                        "message": "请求过于频繁，请稍后再试",
                        "retry_after_seconds": retry_after,
                    },
                )
                resp.headers["Retry-After"] = str(retry_after)
                resp.headers.setdefault("Referrer-Policy", "no-referrer")
                resp.headers.setdefault("X-Content-Type-Options", "nosniff")
                resp.headers.setdefault("X-Frame-Options", "DENY")
                return resp
        response = await call_next(request)
        if path.startswith("/api/v1/public/codes/"):
            response.headers["Cache-Control"] = "private, no-store"
        if settings.rate_limit_enabled and is_admin_non_login and response.status_code == 401:
            _check_rate_limit("admin_auth_fail", client_ip, admin_auth_fail_limit, record=True)
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        return response

    app.state.settings, app.state.ledger, app.state.service, app.state.mailer, app.state.agiso = settings, ledger, service, mailer, agiso
    app.state.agent_service = agent_service
    app.state.tg_forwarder = service.tg_forwarder
    app.state.run_poll_sweep = run_poll_sweep
    app.state.run_fast_poll_sweep = run_fast_poll_sweep
    app.state.run_poller_step = run_poller_step
    app.state.poller_health = poller_health
    app.state.rate_limit_reset = _rate_limit_reset
    app.state.run_dot_reply_sweep = run_dot_reply_sweep
    app.state.imap_client = service.imap_client
    app.state.dot_status_client = service.dot_status_client

    @app.exception_handler(AgentServiceError)
    async def agent_service_exception_handler(_, exc: AgentServiceError) -> JSONResponse:
        return error(exc.code, exc.message, exc.status_code)

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_, exc: HTTPException) -> JSONResponse:
        if isinstance(exc.detail, dict) and "error_code" in exc.detail:
            return JSONResponse(status_code=exc.status_code, content=exc.detail)
        return JSONResponse(status_code=exc.status_code, content={"error_code": "HTTP_ERROR", "message": str(exc.detail)})

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        if request.url.path.startswith("/api/v1/public/"):
            return error("INVALID_INPUT", "提交的信息格式有误，请核对邮箱和必填项后重试", 422)

        def _sanitize(obj: Any) -> Any:
            if isinstance(obj, float) and not math.isfinite(obj):
                return str(obj)
            if isinstance(obj, dict):
                return {key: _sanitize(val) for key, val in obj.items()}
            if isinstance(obj, (list, tuple)):
                return [_sanitize(item) for item in obj]
            return obj

        return JSONResponse(status_code=422, content={"detail": jsonable_encoder(_sanitize(exc.errors()))})

    def get_service() -> Service:
        return service

    def get_agent_service() -> AgentService:
        return agent_service

    def require_admin(authorization: Optional[str] = Header(default=None)) -> None:
        expected = f"Bearer {settings.admin_token}"
        if not authorization or not hmac.compare_digest(authorization, expected):
            raise HTTPException(status_code=401, detail={"error_code": "UNAUTHORIZED", "message": "后台密钥不对，请重新登录"})

    def require_agent(
        authorization: Optional[str] = Header(default=None),
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(
                status_code=401,
                detail={"error_code": "AGENT_UNAUTHORIZED", "message": "请先登录代理账号"},
            )
        token = authorization[len("Bearer "):].strip()
        if not token or hmac.compare_digest(token, settings.admin_token):
            raise HTTPException(
                status_code=401,
                detail={"error_code": "AGENT_UNAUTHORIZED", "message": "代理登录态无效，请重新登录"},
            )
        try:
            return agent_svc.verify_session_token(token)
        except AgentServiceError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail={"error_code": exc.code, "message": exc.message},
            ) from exc

    @app.get("/api/v1/health")
    def health() -> dict[str, Any]:
        formatted_poller = dict(service._format_poller_health(poller_health))
        formatted_poller.pop("last_sweep", None)
        formatted_poller["last_error"] = "error_recorded" if formatted_poller.get("last_error") else None
        return {
            "status": "ok",
            "execution_mode": settings.execution_mode,
            "poller_health": formatted_poller,
        }

    @app.post("/api/v1/admin/login")
    async def admin_login(
        request: Request,
        authorization: Optional[str] = Header(default=None),
    ) -> Any:
        candidate = ""
        if authorization and authorization.startswith("Bearer "):
            candidate = authorization[len("Bearer "):].strip()
        if not candidate:
            try:
                payload = await request.json()
                if isinstance(payload, dict):
                    candidate = str(payload.get("token") or "").strip()
            except Exception:
                candidate = ""
        if not candidate or not hmac.compare_digest(candidate, settings.admin_token):
            return error("UNAUTHORIZED", "后台密钥不对，请重新登录", 401)
        return {"ok": True}

    @app.post("/api/v1/webhooks/agiso")
    async def agiso_webhook(
        request: Request,
        background_tasks: BackgroundTasks,
        svc: Service = Depends(get_service),
    ) -> PlainTextResponse:
        if not settings.agiso_app_secret.strip():
            return PlainTextResponse("服务未配置", status_code=503)
        try:
            form = await request.form()
        except Exception:
            form = {}
        from_platform = (request.query_params.get("fromPlatform") or str(form.get("fromPlatform") or "")).strip()
        timestamp_raw = (request.query_params.get("timestamp") or str(form.get("timestamp") or "")).strip()
        aopic_raw = (request.query_params.get("aopic") or str(form.get("aopic") or "")).strip()
        sign = (request.query_params.get("sign") or str(form.get("sign") or "")).strip()
        raw_json_value = form.get("json")
        if raw_json_value is None:
            raw_json_value = request.query_params.get("json")
        raw_json = str(raw_json_value) if raw_json_value is not None else ""

        try:
            ts_int = int(timestamp_raw)
        except ValueError:
            ledger.record_agiso_event(
                source="webhook",
                from_platform=from_platform,
                aopic=None,
                tid="",
                oid="",
                status="invalid_timestamp",
                detail="缺少或非法 timestamp",
            )
            return PlainTextResponse("时间戳无效", status_code=403)

        if settings.agiso_timestamp_tolerance_seconds > 0:
            skew = abs(int(time.time()) - ts_int)
            if skew > settings.agiso_timestamp_tolerance_seconds:
                ledger.record_agiso_event(
                    source="webhook",
                    from_platform=from_platform,
                    aopic=int(aopic_raw) if aopic_raw.isdigit() else None,
                    tid="",
                    oid="",
                    status="timestamp_expired",
                    detail=f"时间戳偏差 {skew}s 超出允许范围 {settings.agiso_timestamp_tolerance_seconds}s",
                )
                return PlainTextResponse("时间戳无效", status_code=403)

        if not verify_agiso_push_signature(raw_json, timestamp_raw, sign, settings.agiso_app_secret.strip()):
            ledger.record_agiso_event(
                source="webhook",
                from_platform=from_platform,
                aopic=int(aopic_raw) if aopic_raw.isdigit() else None,
                tid="",
                oid="",
                status="invalid_signature",
                detail="推送签名校验未通过",
            )
            return PlainTextResponse("验签失败", status_code=403)

        try:
            aopic = int(aopic_raw)
        except ValueError:
            ledger.record_agiso_event(
                source="webhook",
                from_platform=from_platform,
                aopic=None,
                tid="",
                oid="",
                status="invalid_aopic",
                detail=f"非法 aopic: {aopic_raw[:32]}",
            )
            return PlainTextResponse("参数错误", status_code=400)

        try:
            payload = json.loads(raw_json)
        except ValueError:
            ledger.record_agiso_event(
                source="webhook",
                from_platform=from_platform,
                aopic=aopic,
                tid="",
                oid="",
                status="invalid_json",
                detail="json 参数解析失败",
            )
            return PlainTextResponse("参数错误", status_code=400)
        if not isinstance(payload, dict):
            ledger.record_agiso_event(
                source="webhook",
                from_platform=from_platform,
                aopic=aopic,
                tid="",
                oid="",
                status="invalid_json",
                detail="json 参数必须为对象",
            )
            return PlainTextResponse("参数错误", status_code=400)

        status_code, body_text, outcome = await asyncio.to_thread(
            svc.handle_agiso_webhook,
            from_platform=from_platform,
            aopic=aopic,
            payload=payload,
            timestamp=timestamp_raw,
            sign=sign,
        )
        if (
            status_code == 200
            and aopic == AOPIC_AUTO_SEND_SUCCESS
            and settings.agiso_restock_enabled
            and getattr(agiso, "is_ready", False)
            and isinstance(outcome, dict)
            and outcome.get("bound_sku_keys")
        ):
            bound_sku_keys = list(outcome["bound_sku_keys"])

            def _run_webhook_restock() -> None:
                try:
                    svc.check_and_restock_agiso_cards(sku_keys=bound_sku_keys, trigger="webhook_2048")
                except Exception as exc:
                    logger.warning(
                        "webhook-triggered agiso restock failed skus=%s error=%s",
                        bound_sku_keys,
                        type(exc).__name__,
                    )

            background_tasks.add_task(_run_webhook_restock)
        return PlainTextResponse(body_text, status_code=status_code)

    @app.get("/api/v1/public/codes/{code}")
    def public_code(code: str, svc: Service = Depends(get_service)) -> Any:
        clean_code = normalize_public_code(code)
        row = ledger.get_code(clean_code)
        return svc.public_row(row) if row else error("CODE_NOT_FOUND", "没找到这个兑换码，请核对后重试", 404)

    @app.post("/api/v1/public/codes/{code}/redeem")
    def public_redeem(code: str, body: RedeemRequest, svc: Service = Depends(get_service)) -> Any:
        clean_code = normalize_public_code(code)
        result, err_code = svc.redeem(
            clean_code, body.buyer_email, body.buyer_email_confirm, body.preflight_confirmed,
        )
        if err_code:
            if err_code in {"DOT_NOT_CONFIGURED", "SMTP_NOT_CONFIGURED", "EXCLUSIVE_INVITE_EMAIL_NOT_CONFIGURED"}:
                return error(
                    "SERVICE_TEMPORARILY_UNAVAILABLE",
                    "当前服务配置正在同步，请稍后重试或联系客服",
                    503,
                )
            messages = {
                "CODE_NOT_FOUND": "没找到这个兑换码，请核对后重试",
                "CODE_REVOKED": "这个兑换码已作废，有问题请联系客服",
                "CONCURRENT_IN_PROGRESS": "正在处理中，请等几秒刷新看看",
                "ORDER_NOT_ELIGIBLE": "这个兑换码关联的交易暂不可提货，请联系客服核对",
                "CHANNEL16688_VERIFICATION_FAILED": "这个兑换码暂时无法确认可用，请稍后重试或联系客服",
                "CHANNEL16688_STOCK_IMPORT_PENDING": "这个兑换码还在核对入库结果，请联系客服",
                "INVALID_EMAIL": "请填正确的邮箱地址",
                "EMAIL_MISMATCH": "两次填的邮箱不一样，请核对后再提交",
                "NON_GOOGLE_EMAIL_NOT_SUPPORTED": "独享整车管理员必须是 Google 邮箱（例如 @gmail.com），暂不支持 QQ / 163 / Outlook 等普通邮箱，请换用你的 Google 邮箱",
                "PREFLIGHT_REQUIRED": "请先勾选上面的确认项再提交",
                "WARRANTY_SAME_AS_STORE_EMAIL": "请填写你自己的常用管理员 Gmail，不要填店铺会员邮箱",
            }
            return error(err_code, messages.get(err_code, "现在暂时处理不了，请稍后再试或联系客服"), status_for(err_code))
        return result

    @app.post("/api/v1/public/codes/{code}/refresh")
    def public_refresh(code: str, svc: Service = Depends(get_service)) -> Any:
        clean_code = normalize_public_code(code)
        row = ledger.get_code(clean_code)
        if not row:
            return error("CODE_NOT_FOUND", "没找到这个兑换码，请核对后重试", 404)
        if (
            row["status"] == "needs_manual_review"
            and row.get("last_error_code") == "LOW_BALANCE"
            and svc.settings.low_balance_auto_recovery_enabled
            and parse_dot_state(row.get("dot_fulfillment_json")).get("provider") != "dot_email"
        ):
            cooldown = svc.try_recover_low_balance_on_public_refresh(code=clean_code)
            refreshed = ledger.get_code(clean_code)
            result = svc.public_row(refreshed or row)
            result["cooldown_seconds"] = cooldown
            return result
        if row["status"] == "needs_manual_review":
            dot_state = parse_dot_state(row.get("dot_fulfillment_json"))
            if dot_state.get("provider") == "dot_email":
                ts_raw = row.get("updated_at") or row.get("submitted_at")
                is_recent = True
                if ts_raw:
                    try:
                        is_recent = datetime.fromisoformat(str(ts_raw)) >= (
                            datetime.now(timezone.utc).astimezone() - timedelta(days=7)
                        )
                    except ValueError:
                        is_recent = True
                if is_recent:
                    sync_cd = 0
                    try:
                        _, sync_cd = svc.try_sync_dot_replies_on_public_refresh()
                    except Exception as exc:
                        logger.warning(
                            "public refresh dot manual review sync failed code=%s error=%s",
                            clean_code,
                            type(exc).__name__,
                        )
                    row = ledger.get_code(clean_code) or row
                    result = svc.public_row(row)
                    if row["status"] == "completed":
                        result["cooldown_seconds"] = 0
                    else:
                        result["cooldown_seconds"] = max(sync_cd, svc.public_dot_sync_cooldown_remaining())
                    return result
            return svc.public_row(row)
        if row["status"] != "waiting_fulfillment":
            return svc.public_row(row)
        dot_state = parse_dot_state(row.get("dot_fulfillment_json"))
        is_dot_order = dot_state.get("provider") == "dot_email"
        dot_sync_cd = 0
        if is_dot_order:
            try:
                _, dot_sync_cd = svc.try_sync_dot_replies_on_public_refresh()
            except Exception as exc:
                logger.warning("public refresh dot reply sync failed code=%s error=%s", clean_code, type(exc).__name__)
            row = ledger.get_code(clean_code) or row
            if row["status"] != "waiting_fulfillment":
                result = svc.public_row(row)
                result["cooldown_seconds"] = 0
                return result
        uses_canboso = not is_dot_order
        cooldown_fn = getattr(svc.canboso, "cooldown_remaining", None) if uses_canboso else None
        if callable(cooldown_fn):
            upstream_cooldown = float(cooldown_fn("orders") or 0.0)
            if upstream_cooldown > 0:
                result = svc.public_row(row)
                result["cooldown_seconds"] = min(300, max(1, int(math.ceil(upstream_cooldown))))
                return result
        if row.get("last_polled_at"):
            try:
                elapsed = (datetime.now(timezone.utc).astimezone() - datetime.fromisoformat(row["last_polled_at"])).total_seconds()
                if elapsed < 15:
                    result = svc.public_row(row)
                    result["cooldown_seconds"] = max(dot_sync_cd, int(15 - elapsed))
                    return result
            except ValueError:
                pass
        result = svc.poll(clean_code, allow_tg_fallback=False)
        if is_dot_order:
            if result.get("status") != "waiting_fulfillment":
                result["cooldown_seconds"] = 0
            else:
                result["cooldown_seconds"] = max(dot_sync_cd, svc.public_dot_sync_cooldown_remaining(), 15)
            return result
        post_cooldown = float(cooldown_fn("orders") or 0.0) if callable(cooldown_fn) else 0.0
        result["cooldown_seconds"] = min(300, max(1, int(math.ceil(post_cooldown)))) if post_cooldown > 0 else 0
        return result

    @app.post("/api/v1/public/codes/{code}/recheck")
    async def public_recheck(
        code: str,
        body: BuyerRecheckRequest,
        svc: Service = Depends(get_service),
    ) -> Any:
        clean_code = normalize_public_code(code)
        result, err_code = await asyncio.to_thread(
            svc.buyer_recheck_dot_order,
            clean_code,
            confirmed=body.confirmed,
            note=body.note,
        )
        if err_code:
            if err_code == "RECHECK_COOLDOWN":
                retry_after = max(1, int(result.get("retry_after_seconds") or 60))
                minutes = max(1, int(math.ceil(retry_after / 60.0)))
                return JSONResponse(
                    status_code=status_for(err_code),
                    content={
                        "error_code": err_code,
                        "message": f"刚才已经发起过一次重新核对，请约 {minutes} 分钟后再试",
                        "retry_after_seconds": retry_after,
                    },
                )
            messages = {
                "CODE_NOT_FOUND": "没找到这个兑换码，请核对后重试",
                "RECHECK_CONFIRM_REQUIRED": "请先勾选确认你已完成整改，再发起重新核对",
                "RECHECK_NOT_AVAILABLE": "当前订单状态暂不支持自助重新核对，请刷新页面或联系客服",
                "RECHECK_LIMIT_REACHED": "自助重新核对次数已达上限，请联系客服人工协助处理",
                "SERVICE_TEMPORARILY_UNAVAILABLE": "当前服务暂时繁忙，请稍后重试或联系客服",
            }
            return error(
                err_code,
                messages.get(err_code, "暂时无法发起重新核对，请稍后再试或联系客服"),
                status_for(err_code),
            )
        return result

    @app.post("/api/v1/public/codes/{code}/warranty")
    async def public_warranty(code: str, request: Request, svc: Service = Depends(get_service)) -> Any:
        clean_code = normalize_public_code(code)
        content_type_header = (request.headers.get("content-type") or "").lower()
        content: Optional[bytes] = None
        upload_content_type = ""
        if "application/json" in content_type_header:
            try:
                raw_json = await request.json()
            except Exception:
                return error("INVALID_REQUEST", "请求格式不对，请刷新页面后重试", 422)
            if not isinstance(raw_json, dict):
                return error("INVALID_REQUEST", "请求格式不对，请刷新页面后重试", 422)
            try:
                payload = WarrantyForm.model_validate(raw_json)
            except ValidationError:
                return error("INVALID_EMAIL", "请填正确的邮箱地址", 422)
            admin_email = payload.admin_email
            admin_email_confirm = payload.admin_email_confirm
            note = payload.note or ""
        else:
            try:
                form = await request.form()
            except Exception:
                return error("INVALID_REQUEST", "请求格式不对，请刷新页面后重试", 422)
            raw_email = form.get("admin_email")
            if not isinstance(raw_email, str):
                return error("INVALID_EMAIL", "请填正确的邮箱地址", 422)
            admin_email = raw_email
            raw_confirm = form.get("admin_email_confirm")
            admin_email_confirm = raw_confirm if isinstance(raw_confirm, str) else None
            raw_note = form.get("note")
            note = raw_note if isinstance(raw_note, str) else ""
            screenshot = form.get("screenshot")
            if isinstance(screenshot, StarletteUploadFile):
                try:
                    content = await _read_upload_limited(screenshot, 5 * 1024 * 1024)
                    upload_content_type = screenshot.content_type or ""
                finally:
                    await screenshot.close()
                if content is None:
                    return error("SCREENSHOT_TOO_LARGE", "截图太大了，请传 5MB 以内的图片", 422)
            elif screenshot is not None and screenshot != "":
                return error("INVALID_SCREENSHOT_TYPE", "截图只支持 JPG、PNG 或 WEBP 格式", 422)

        if len(note) > 300:
            return error("NOTE_TOO_LONG", "备注最多写 300 字", 422)
        result, err_code = await asyncio.to_thread(
            svc.warranty,
            clean_code,
            admin_email,
            admin_email_confirm,
            note,
            content,
            upload_content_type,
        )
        if err_code:
            messages = {
                "CODE_NOT_FOUND": "没找到这个兑换码，请核对后重试",
                "WARRANTY_LOCKED": "主邮箱已完成系统登记，不能再修改了，如有变化请联系客服",
                "INVALID_EMAIL": "请填正确的邮箱地址",
                "EMAIL_MISMATCH": "两次填的邮箱不一样，请核对后再提交",
                "NON_GOOGLE_EMAIL_NOT_SUPPORTED": "独享整车管理员必须是 Google 邮箱（例如 @gmail.com），暂不支持 QQ / 163 / Outlook 等普通邮箱，请换用你的 Google 邮箱",
                "WARRANTY_SAME_AS_STORE_EMAIL": "这里请填你自己的常用邮箱（家庭组组长邮箱），不要填我们发给你的商店会员邮箱",
                "INVALID_SCREENSHOT_TYPE": "截图只支持 JPG、PNG 或 WEBP 格式",
                "SCREENSHOT_TOO_LARGE": "截图太大了，请传 5MB 以内的图片",
                "SCREENSHOT_EMPTY": "截图文件是空的，请重新上传",
                "WARRANTY_NOT_APPLICABLE": "这个商品不用在这里登记交付主邮箱",
                "WARRANTY_NOT_ALLOWED": "还没到登记主邮箱这一步，请先领会员邮箱",
            }
            return error(err_code, messages.get(err_code, "现在提交不了主邮箱登记，请刷新页面后再试"), status_for(err_code))
        return result

    @app.get("/api/v1/admin/overview", dependencies=[Depends(require_admin)])
    def overview(svc: Service = Depends(get_service)) -> Any:
        try:
            return svc.overview(poller_health=poller_health)
        except Exception as exc:
            logger.warning("admin overview failed error_type=%s detail=%s", type(exc).__name__, exc)
            return error("UPSTREAM_ERROR", "上游暂时连不上，请稍后再试", 503)

    @app.post("/api/v1/admin/upstream/refresh", dependencies=[Depends(require_admin)])
    def refresh(svc: Service = Depends(get_service)) -> Any:
        try:
            return svc.overview(force_refresh=True, poller_health=poller_health, trigger_recovery=True)
        except Exception as exc:
            logger.warning("admin upstream refresh failed error_type=%s detail=%s", type(exc).__name__, exc)
            return error("UPSTREAM_ERROR", "上游暂时连不上，请稍后再试", 503)

    @app.get("/api/v1/admin/upstream/catalog-health", dependencies=[Depends(require_admin)])
    def upstream_catalog_health(
        refresh: bool = False,
        force_refresh: bool = False,
        svc: Service = Depends(get_service),
    ) -> Any:
        return svc.upstream_catalog_health(force_refresh=bool(refresh or force_refresh))

    @app.post("/api/v1/admin/upstream/rebind-sku", dependencies=[Depends(require_admin)])
    def upstream_rebind_sku(
        body: UpstreamRebindSkuRequest,
        svc: Service = Depends(get_service),
    ) -> Any:
        result, err_code = svc.rebind_sku(
            body.sku_key,
            body.resolved_product_id(),
            max_cost_usd=body.max_cost_usd,
        )
        if err_code:
            messages = {
                "UNKNOWN_SKU": "找不到这个商品 SKU",
                "INVALID_PRODUCT_ID": "上游商品 product_id 格式不合法（需 8-64 位字母数字或下划线/连字符）",
                "CATALOG_ONLY_PRODUCT": "这是链动小铺无月保母号，仅供核对库存和价格，不能换绑现有商品",
                "INVALID_MAX_COST": "价格上限 max_cost_usd 必须在 0 到 500 之间",
            }
            return error(err_code, messages.get(err_code, "重新绑定上游商品失败"), status_for(err_code))
        return result

    @app.post("/api/v1/admin/codes/issue", status_code=201, dependencies=[Depends(require_admin)])
    def issue(body: IssueRequest, svc: Service = Depends(get_service)) -> Any:
        if body.channel not in ALLOWED_CHANNELS:
            return error("INVALID_CHANNEL", "渠道不对，只能选 taobao、16688、ldxp 或 agent", 422)
        try:
            row = svc.issue(
                body.sku_key,
                body.channel,
                body.external_order_id,
                body.remark,
                goods_no=body.goods_no if body.channel == "16688" else None,
                exclusive_tier=body.exclusive_tier,
            )
        except ValueError as e:
            issue_messages = {
                "UNKNOWN_SKU": "找不到这个商品 SKU",
                "INVALID_EXCLUSIVE_TIER": "专属档位参数不对，只能选 standard、vip 或 vip_pro",
                "EXCLUSIVE_TIER_NOT_SUPPORTED": "仅独享整组商品支持指定专属档位",
            }
            return error(str(e), issue_messages.get(str(e), "发码参数不对，请检查后再试"), 422)
        sku = SKUS[body.sku_key]
        url = build_redeem_url(settings.public_base_url, row["code"])
        wangwang_message = format_delivery_message(
            sku["title"],
            sku["product_type"],
            row["code"],
            url,
            sku_key=body.sku_key,
            channel=body.channel,
        )
        return {"code": row["code"], "redeem_url": url, "wangwang_message": wangwang_message, "item": svc.admin_summary(row)}

    @app.post("/api/v1/admin/codes/batch", status_code=201, dependencies=[Depends(require_admin)])
    def batch(body: BatchRequest, svc: Service = Depends(get_service)) -> Any:
        if body.channel not in ALLOWED_CHANNELS:
            return error("INVALID_CHANNEL", "渠道不对，只能选 taobao、16688、ldxp 或 agent", 422)
        try:
            return svc.batch(
                body.sku_key,
                body.channel,
                body.count,
                body.goods_no,
                body.batch_label,
                skip_channel_push=body.skip_channel_push,
                exclusive_tier=body.exclusive_tier,
            )
        except ValueError as e:
            batch_messages = {
                "COUNT_OUT_OF_RANGE": "数量要在 1 到 500 之间",
                "UNKNOWN_SKU": "找不到这个商品 SKU",
                "GOODS_NO_REQUIRED": "16688 批量制码需要先填商品编号",
                "INVALID_EXCLUSIVE_TIER": "专属档位参数不对，只能选 standard、vip 或 vip_pro",
                "EXCLUSIVE_TIER_NOT_SUPPORTED": "仅独享整组商品支持指定专属档位",
            }
            return error(str(e), batch_messages.get(str(e), "批量制码参数不对，请检查后再试"), 422)
        except UpstreamTimeout as exc:
            logger.warning(
                "admin batch 16688 timeout sku=%s goods_no=%s detail=%s",
                body.sku_key,
                body.goods_no or "",
                exc,
            )
            return error(
                "CHANNEL_16688_TIMEOUT",
                "16688 卡密导入超时，本地已先保留本次兑换码（备注待核对库存），请先去 16688 后台确认是否已导入成功，避免重复制码",
                504,
            )
        except UpstreamError as exc:
            logger.warning(
                "admin batch 16688 failed sku=%s goods_no=%s status=%s rejected=%s detail=%s",
                body.sku_key,
                body.goods_no or "",
                exc.status_code,
                exc.rejected,
                exc.message,
            )
            detail = exc.message or "16688 接口异常"
            if exc.rejected:
                status = 422 if 400 <= exc.status_code < 500 else 502
                hint = ""
                if "卡密" in detail or "自动发货" in detail:
                    hint = "。请确认该 16688 商品的发货方式为「卡密/自动发货」，或改选「淘宝提前备码」"
                return error(
                    "CHANNEL_16688_REJECTED",
                    f"16688 拒绝导入卡密：{detail}{hint}",
                    status,
                )
            return error(
                "CHANNEL_16688_ERROR",
                f"16688 卡密导入结果异常（{detail}），本地已先保留本次兑换码（备注待核对库存），请先去 16688 后台核对是否已导入",
                502,
            )

    @app.get("/api/v1/admin/codes", dependencies=[Depends(require_admin)])
    def list_codes(
        status: Optional[str] = None,
        channel: Optional[str] = None,
        sku_key: Optional[str] = None,
        batch_id: Optional[str] = None,
        q: Optional[str] = None,
        error_code: Optional[str] = None,
        quick_filter: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        page: int = Query(1, ge=1),
        page_size: int = Query(20, ge=1, le=100),
        svc: Service = Depends(get_service),
    ) -> Any:
        try:
            parsed_start = _parse_iso_date_param(start_date, "start_date")
            parsed_end = _parse_iso_date_param(end_date, "end_date")
        except ValueError as exc:
            return error("INVALID_DATE", str(exc), 400)
        qf_sql, qf_params, qf_err = svc.build_quick_filter_clause(quick_filter)
        if qf_err:
            return error(qf_err, "不支持的快捷筛选条件", status_for(qf_err))
        normalized_status = (status or "").strip()
        normalized_batch_id = (batch_id or "").strip()
        clauses, params = [], []
        if normalized_status == "in_stock":
            clauses.append(IN_STOCK_SQL)
            order_by = "created_at_desc"
        else:
            order_by = "used_at_desc"
            if normalized_status == "dispatched_unused":
                clauses.append(DISPATCHED_UNUSED_SQL)
            elif normalized_status == "manual_attention":
                clauses.append(MANUAL_ATTENTION_SQL)
            elif normalized_status == "pending_warranty_ack":
                clauses.append(PENDING_WARRANTY_ACK_SQL)
            elif normalized_status == "completed":
                clauses.append(COMPLETED_ADMIN_SQL)
            elif normalized_status:
                clauses.append("status=?")
                params.append(normalized_status)
            elif normalized_batch_id:
                order_by = "created_at_desc"
            else:
                clauses.append(NON_IN_STOCK_SQL)
        for field, value in (("channel", channel), ("sku_key", sku_key)):
            if value:
                clauses.append(field + "=?"); params.append(value)
        if normalized_batch_id:
            clauses.append("batch_id=?")
            params.append(normalized_batch_id)
        if error_code and error_code.strip():
            clauses.append("last_error_code=?")
            params.append(error_code.strip())
        if qf_sql:
            clauses.append(f"({qf_sql})")
            params.extend(qf_params)
        if parsed_start:
            clauses.append("substr(COALESCE(NULLIF(submitted_at, ''), created_at), 1, 10) >= ?")
            params.append(parsed_start)
        if parsed_end:
            clauses.append("substr(COALESCE(NULLIF(submitted_at, ''), created_at), 1, 10) <= ?")
            params.append(parsed_end)
        if q and q.strip():
            pattern = f"%{q.strip()}%"
            clauses.append("(code LIKE ? OR external_order_id LIKE ? OR buyer_email LIKE ? OR upstream_order_code LIKE ? OR remark LIKE ? OR warranty_json LIKE ? OR delivery_json LIKE ?)")
            params.extend([pattern] * 7)
        rows, total = ledger.list_codes(
            " AND ".join(clauses),
            tuple(params),
            page_size,
            (page - 1) * page_size,
            order_by=order_by,
        )
        sku_map = ledger.get_all_skus()
        review_codes = [row["code"] for row in rows if row["status"] == "needs_manual_review"]
        disputed_codes = ledger.list_disputed_16688_codes(review_codes)
        uncertain_codes = ledger.unconfirmed_purchases(review_codes)
        resettable_codes = ledger.list_resettable_codes(rows)
        return {
            "items": [
                svc.admin_summary(
                    row,
                    sku_map=sku_map,
                    disputed_codes=disputed_codes,
                    uncertain_codes=uncertain_codes,
                    resettable_codes=resettable_codes,
                )
                for row in rows
            ],
            "total": total, "page": page, "page_size": page_size,
        }

    @app.get("/api/v1/admin/batches", dependencies=[Depends(require_admin)])
    def list_admin_batches(
        limit: int = Query(50, ge=1, le=500),
        channel: Optional[str] = None,
        sku_key: Optional[str] = None,
    ) -> dict[str, Any]:
        items = ledger.list_batches(limit=limit, channel=channel, sku_key=sku_key)
        for item in items:
            sku = SKUS.get(item["sku_key"]) or {}
            item["sku_title"] = sku.get("title") or item["sku_key"]
        return {"items": items}

    @app.post("/api/v1/admin/codes/batch-action", dependencies=[Depends(require_admin)])
    def batch_action_codes(
        body: AdminBatchCodeActionRequest,
        svc: Service = Depends(get_service),
    ) -> Any:
        return svc.admin_batch_code_action(
            body.codes,
            body.action,
            tier_override=body.tier_override,
            reason=body.reason,
        )

    @app.get("/api/v1/admin/codes/{code}", dependencies=[Depends(require_admin)])
    def admin_code(code: str, svc: Service = Depends(get_service)) -> Any:
        row = ledger.get_code(code)
        return svc.admin_detail(row) if row else error("CODE_NOT_FOUND", "没找到这个兑换码", 404)

    @app.get("/api/v1/admin/codes/{code}/warranty-screenshot", dependencies=[Depends(require_admin)])
    def screenshot(code: str) -> Any:
        row = ledger.get_code(code)
        if not row:
            return error("CODE_NOT_FOUND", "没找到这个兑换码", 404)
        path = row.get("screenshot_path")
        if not path or not _is_private_path(path, settings.storage_dir) or not Path(path).is_file():
            return error("SCREENSHOT_NOT_FOUND", "没找到这张保修截图", 404)
        return FileResponse(path, media_type=row.get("screenshot_content_type") or "application/octet-stream")

    @app.post("/api/v1/admin/codes/{code}/poll", dependencies=[Depends(require_admin)])
    def admin_poll(code: str, svc: Service = Depends(get_service)) -> Any:
        row = ledger.get_code(code)
        if not row:
            return error("CODE_NOT_FOUND", "没找到这个兑换码", 404)
        svc.poll(code, allow_manual_review=True)
        return svc.admin_detail(ledger.get_code(code))

    @app.post("/api/v1/admin/codes/{code}/manual-delivery", dependencies=[Depends(require_admin)])
    def admin_manual_delivery(
        code: str,
        body: ManualDeliveryRequest,
        svc: Service = Depends(get_service),
    ) -> Any:
        detail, err_code = svc.manual_deliver(code, body.delivery_text, body.note)
        if err_code:
            messages = {
                "CODE_NOT_FOUND": "没找到这个兑换码",
                "MANUAL_DELIVERY_NOT_APPLICABLE": "仅限直发成品号/凭据类商品支持人工补录凭据",
                "NO_UPSTREAM_ORDER": "这笔单尚未关联上游采购单号，无法人工补录凭据",
                "MANUAL_DELIVERY_NOT_ALLOWED": "当前订单状态不允许人工补录凭据（仅支持待人工处理或排队处理中且上游未取消的订单）",
                "MANUAL_DELIVERY_EMPTY": "未能从粘贴内容中识别出有效账号凭据，请核对后重试",
            }
            return error(err_code, messages.get(err_code, "人工补录凭据失败"), status_for(err_code))
        return detail

    @app.post("/api/v1/admin/codes/{code}/revoke", dependencies=[Depends(require_admin)])
    def revoke(code: str, body: RevokeRequest, svc: Service = Depends(get_service)) -> Any:
        outcome = svc.ledger.revoke_code(
            code,
            body.reason,
            force=body.force,
            cancelled_statuses=CANBOSO_CANCELLED_STATUSES,
        )
        if outcome == "CODE_NOT_FOUND":
            return error("CODE_NOT_FOUND", "没找到这个兑换码", 404)
        if outcome == "CANNOT_REVOKE_COMPLETED":
            return error("CANNOT_REVOKE_COMPLETED", "这笔单已经完成了，不能作废", 409)
        if outcome == "AGENT_UNUSED_USE_REFUND":
            return error(
                "AGENT_UNUSED_USE_REFUND",
                "代理渠道未用兑换码请前往「代理分销 → 资金流水 & 提货订单」执行「退未用码」，以同步退还代理钱包余额",
                409,
            )
        if outcome == "UPSTREAM_ORDER_ACTIVE":
            return error(
                "UPSTREAM_ORDER_ACTIVE",
                "这笔单已在上游下单扣款且未取消，默认禁止直接作废；如已核对上游退款或确认要强制本地作废，请开启强制确认",
                409,
            )
        if outcome != "OK":
            return error("CONCURRENT_IN_PROGRESS", "订单正在处理，请等下单结果落账后再作废", 409)
        svc.ledger.mark_agiso_delivery_revoked(code)
        return svc.admin_detail(ledger.get_code(code))

    @app.post("/api/v1/admin/codes/{code}/reset-unused", dependencies=[Depends(require_admin)])
    def reset_unused(code: str, body: ResetUnusedRequest, svc: Service = Depends(get_service)) -> Any:
        detail, err_code = svc.reset_code_to_unused(code, body.note)
        if err_code:
            messages = {
                "CODE_NOT_FOUND": "没找到这个兑换码",
                "CONCURRENT_IN_PROGRESS": "订单正在处理中，请稍候再操作",
                "UPSTREAM_ORDER_EXISTS": "这笔单已经生成上游采购单号，禁止退回待提货（防止重复扣款）",
                "RESET_NOT_AVAILABLE": "仅限未向上游发起下单的预检失败单（如余额不足、缺货或超限价）才能退回待提货；已尝试下单或状态不符的订单请走核对或重下流程",
            }
            return error(err_code, messages.get(err_code, "退回待提货失败"), status_for(err_code))
        return detail

    @app.post("/api/v1/admin/codes/{code}/retry", dependencies=[Depends(require_admin)])
    def retry(
        code: str,
        body: Optional[RetryRequest] = Body(default=None),
        svc: Service = Depends(get_service),
    ) -> Any:
        req = body or RetryRequest()
        row = ledger.get_code(code)
        if not row:
            return error("CODE_NOT_FOUND", "没找到这个兑换码", 404)
        allow_waiting_retry = (
            row["status"] == "waiting_fulfillment"
            and is_exclusive_admin_sku(row["sku_key"])
            and (
                (
                    req.force_provider == "canboso"
                    and parse_dot_state(row.get("dot_fulfillment_json")).get("provider") == "dot_email"
                )
                or req.force_provider == "dot_email"
            )
        )
        if row["status"] != "needs_manual_review" and not allow_waiting_retry:
            return svc.admin_detail(row)
        detail, err_code = svc.replay(
            code,
            req.override_price_limit,
            req.note,
            req.merchant_verified_order_no,
            req.merchant_verified_recipient_email,
            force_new_order=req.force_new_order,
            new_buyer_email=req.new_buyer_email,
            force_provider=req.force_provider,
            tier_override=req.tier_override,
        )
        if err_code:
            messages = {
                "RETRY_NOT_AVAILABLE": "这笔单已有上游订单、正在处理，或没有可重试的原始请求，请核对详情",
                "UPSTREAM_ORDER_ACTIVE": "原上游订单尚未取消，禁止重下新单（防止重复扣款）；请先点“同步上游状态”确认已取消",
                "INVALID_EMAIL": "新的收件邮箱格式不对，请检查后再试",
                "WARRANTY_SAME_AS_STORE_EMAIL": "新买家邮箱不能填店铺会员邮箱，请填买家自己的常用管理员 Gmail",
                "ORDER_NOT_ELIGIBLE": "单号、订单状态或退款记录不符合提货条件，已拦截重试",
                "CHANNEL16688_OPENAPI_PAUSED": "16688 暂停 OpenAPI，请在商家后台核验订单后再试",
                "MERCHANT_RECIPIENT_CONFIRMATION_REQUIRED": "请和买家核对收邀请邮箱，并确认它与原请求一致。邮箱不一致时请停止续单。",
                "PRICE_LIMIT_EXCEEDED": "上游现价还是高于上限，确认接受再勾选放行重试",
                "LOW_BALANCE": "Canboso 余额不够，充值后再试",
                "UPSTREAM_OUT_OF_STOCK": "上游暂时没货，等补货后再试",
                "UPSTREAM_ERROR": "上游暂时连不上，请稍后再试",
                "UPSTREAM_TIMEOUT": "Canboso 下单超时，请在订单详情核对状态。重试会沿用原请求。",
                "CANBOSO_PURCHASE_UNCONFIRMED": "Canboso 未确认下单，请查看订单详情。重试会沿用原请求。",
                "CANBOSO_ORDER_CANCELLED": "Canboso 返回的订单已终止，请核对钱包退款和买家交付。",
                "UPSTREAM_EMPTY_DELIVERY": "上游已生成订单但未返回账号凭据，请核对 Canboso 订单后再处理。",
                "DOT_INVALID_PAYLOAD": "切换通道或档位参数不合法，请核对后重试",
                "DOT_CONFIG_INCOMPLETE": "Dot 履约配置未补齐，无法切换到 Dot 通道",
            }
            return error(err_code, messages.get(err_code, "重试没成功，点开详情看看原因"), status_for(err_code))
        return detail

    @app.post("/api/v1/admin/codes/{code}/upstream-refund", dependencies=[Depends(require_admin)])
    def upstream_refund(code: str, body: UpstreamRefundRequest, svc: Service = Depends(get_service)) -> Any:
        detail, err_code = svc.record_upstream_refund(code, body.upstream_refund_usd, body.note)
        if err_code:
            messages = {
                "CODE_NOT_FOUND": "没找到这个兑换码",
                "NO_UPSTREAM_ORDER": "这笔单还没有关联上游采购单号，无法登记上游退款金额",
            }
            return error(err_code, messages.get(err_code, "登记上游退款失败"), status_for(err_code))
        return detail

    @app.post("/api/v1/admin/codes/{code}/warranty-ack", dependencies=[Depends(require_admin)])
    def warranty_ack(code: str, body: WarrantyAckRequest, svc: Service = Depends(get_service)) -> Any:
        detail, err_code = svc.warranty_ack(code, body.note)
        if err_code:
            messages = {
                "CODE_NOT_FOUND": "没找到这个兑换码",
                "WARRANTY_NOT_APPLICABLE": "这个商品不用登记保修报备",
                "WARRANTY_NOT_ALLOWED": "买家还没提交保修邮箱或订单状态不符合，暂时不能确认已报备",
            }
            return error(err_code, messages.get(err_code, "确认保修报备失败"), status_for(err_code))
        return detail

    @app.post("/api/v1/admin/codes/{code}/exclusive-activated", dependencies=[Depends(require_admin)])
    def exclusive_activated(code: str, body: ExclusiveActivatedRequest, svc: Service = Depends(get_service)) -> Any:
        detail, err_code = svc.mark_exclusive_activated(code, activated=body.activated, note=body.note)
        if err_code:
            messages = {
                "CODE_NOT_FOUND": "没找到这个兑换码",
                "WARRANTY_NOT_APPLICABLE": "只有独享家庭组套餐支持标记进组生效",
                "WARRANTY_NOT_ALLOWED": "买家还没提交主邮箱或订单状态不符合，暂时不能标记进组生效",
            }
            return error(err_code, messages.get(err_code, "更新独享生效状态失败"), status_for(err_code))
        return detail

    @app.post("/api/v1/admin/codes/{code}/warranty-forward", dependencies=[Depends(require_admin)])
    async def warranty_forward(code: str, svc: Service = Depends(get_service)) -> Any:
        result, err_code, err_detail = await asyncio.to_thread(svc.warranty_forward, code)
        if err_code:
            messages = {
                "CODE_NOT_FOUND": "没找到这个兑换码",
                "WARRANTY_NOT_APPLICABLE": "这个商品不用登记保修报备",
                "WARRANTY_NOT_ALLOWED": "买家还没提交保修邮箱，暂时不能报备",
                "WARRANTY_LOCKED": "保修已经完成上游报备，不能重复发送",
                "TG_NOT_CONFIGURED": "Telegram 自动报备未启用或配置不完整",
                "TG_FORWARD_FAILED": f"Telegram 报备发送失败：{err_detail}" if err_detail else "Telegram 报备发送失败，请稍后重试或改用手动复制话术",
            }
            return error(err_code, messages.get(err_code, "Telegram 报备发送失败，请稍后重试"), status_for(err_code))
        return result

    @app.patch("/api/v1/admin/settings/skus/{sku_key}", dependencies=[Depends(require_admin)])
    def patch_sku(sku_key: str, body: SkuPatchRequest, svc: Service = Depends(get_service)) -> Any:
        current = ledger.get_sku(sku_key)
        if not current:
            return error("UNKNOWN_SKU", "找不到这个商品 SKU", 404)
        goods_no = current.get("goods_no")
        if "goods_no" in body.model_fields_set:
            goods_no = body.goods_no.strip() if body.goods_no and body.goods_no.strip() else None
        with ledger.transaction(immediate=True) as c:
            c.execute("UPDATE sku_settings SET max_cost_usd=?, goods_no=? WHERE sku_key=?", (body.max_cost_usd, goods_no, sku_key))
        try:
            return svc.sku_status(sku_key)
        except Exception as exc:
            logger.warning("admin patch_sku status lookup failed sku=%s error_type=%s detail=%s", sku_key, type(exc).__name__, exc)
            return error("UPSTREAM_ERROR", "上游暂时连不上，请稍后再试", 503)

    @app.post("/api/v1/admin/notifications/test-email", dependencies=[Depends(require_admin)])
    def test_email() -> Any:
        try:
            mailer.send("Plan 2 测试邮件", "这是一封 Plan 2 自助提货服务测试邮件。")
            return {"ok": True, "message": "测试邮件已发出，请去收件箱看看"}
        except Exception:
            return error("SMTP_ERROR", "测试邮件没发出去，请检查邮箱配置", 503)

    @app.get("/api/v1/admin/retention/candidates", dependencies=[Depends(require_admin)])
    def admin_retention_candidates(svc: Service = Depends(get_service)) -> Any:
        return svc.retention_candidates()

    @app.post("/api/v1/admin/retention/send-reminder", dependencies=[Depends(require_admin)])
    def admin_retention_send_reminder(
        body: RetentionSendReminderRequest,
        svc: Service = Depends(get_service),
    ) -> Any:
        result, err_code = svc.send_retention_reminder(body.code, body.kind, body.force)
        if err_code:
            messages = {
                "CODE_NOT_FOUND": "没找到这个兑换码",
                "RETENTION_NOT_ELIGIBLE": "只有已完成且无异常挂起的订单才能发送老客提醒",
                "RETENTION_KIND_MISMATCH": "提醒类型与该订单规格不匹配",
                "INVALID_EMAIL": "该订单没有可用的买家邮箱，无法发送邮件",
                "SMTP_NOT_CONFIGURED": "未配置 SMTP 发信参数，请先配置 PLAN2_SMTP_HOST 和发件箱",
                "SMTP_ERROR": "提醒邮件发送失败，请检查 SMTP 配置后重试",
            }
            return error(err_code, messages.get(err_code, "暂时无法发送提醒邮件"), status_for(err_code))
        return result

    @app.get("/api/v1/admin/agiso/status", dependencies=[Depends(require_admin)])
    def admin_agiso_status(svc: Service = Depends(get_service)) -> Any:
        return svc.agiso_status()

    @app.get("/api/v1/admin/agiso/sku-mappings", dependencies=[Depends(require_admin)])
    def admin_agiso_list_sku_mappings(svc: Service = Depends(get_service)) -> Any:
        all_rules = svc.agiso_sku_rules(enabled_only=False)
        db_items = [rule for rule in all_rules if rule.get("source") == "db"]
        env_items = [rule for rule in all_rules if rule.get("source") == "env"]
        return {"items": db_items, "env_rules": env_items}

    @app.post("/api/v1/admin/agiso/sku-mappings", status_code=201, dependencies=[Depends(require_admin)])
    def admin_agiso_create_sku_mapping(body: AgisoSkuMappingRequest, svc: Service = Depends(get_service)) -> Any:
        try:
            return svc.create_agiso_sku_mapping(body.model_dump())
        except ValueError as exc:
            messages = {
                "UNKNOWN_SKU": "找不到这个商品 SKU",
                "MATCHER_REQUIRED": "至少需要填写一个匹配条件（num_iid / sku_id / outer_iid / outer_sku_id / sku_props_contains）",
            }
            return error(str(exc), messages.get(str(exc), "SKU 映射参数不对"), 422)

    @app.delete("/api/v1/admin/agiso/sku-mappings/{mapping_id}", dependencies=[Depends(require_admin)])
    def admin_agiso_delete_sku_mapping(mapping_id: int) -> Any:
        deleted = ledger.delete_agiso_sku_mapping(mapping_id)
        if not deleted:
            return error("MAPPING_NOT_FOUND", "没找到这条 SKU 映射规则", 404)
        return {"ok": True, "mapping_id": mapping_id}

    @app.get("/api/v1/admin/agiso/events", dependencies=[Depends(require_admin)])
    def admin_agiso_events(
        tid: Optional[str] = None,
        aopic: Optional[int] = None,
        status: Optional[str] = None,
        page: int = Query(1, ge=1),
        page_size: int = Query(20, ge=1, le=100),
    ) -> Any:
        clauses: list[str] = []
        params: list[Any] = []
        if tid and tid.strip():
            clauses.append("tid=?")
            params.append(tid.strip())
        if aopic is not None:
            clauses.append("aopic=?")
            params.append(aopic)
        if status and status.strip():
            clauses.append("status=?")
            params.append(status.strip())
        rows, total = ledger.list_agiso_events(" AND ".join(clauses), tuple(params), page_size, (page - 1) * page_size)
        response: dict[str, Any] = {"items": rows, "total": total, "page": page, "page_size": page_size}
        if tid and tid.strip():
            response["deliveries"] = ledger.list_agiso_deliveries_by_tid(tid.strip())
        return response

    @app.post("/api/v1/admin/agiso/orders/{tid}/retry", dependencies=[Depends(require_admin)])
    def admin_agiso_retry_order(
        tid: str,
        body: Optional[AgisoOrderRetryRequest] = None,
        svc: Service = Depends(get_service),
    ) -> Any:
        req = body or AgisoOrderRetryRequest()
        try:
            result = svc.retry_agiso_order(tid, fetch_from_agiso=req.fetch_from_agiso)
        except AgisoError as exc:
            return error("AGISO_ERROR", exc.message, 503)
        if result is None:
            return error("ORDER_NOT_FOUND", "没找到这笔阿奇索发货记录", 404)
        return result

    @app.post("/api/v1/admin/agiso/sync-orders", dependencies=[Depends(require_admin)])
    def admin_agiso_sync_orders(
        body: Optional[AgisoSyncOrdersRequest] = None,
        svc: Service = Depends(get_service),
    ) -> Any:
        req = body or AgisoSyncOrdersRequest()
        try:
            return svc.sync_agiso_orders(
                lookback_minutes=req.lookback_minutes,
                page_size=req.page_size,
                max_pages=req.max_pages,
            )
        except AgisoError as exc:
            return error("AGISO_ERROR", exc.message, 503)

    @app.get("/api/v1/admin/agiso/remote-skus", dependencies=[Depends(require_admin)])
    def admin_agiso_remote_skus(num_iids: str = Query(..., min_length=1), svc: Service = Depends(get_service)) -> Any:
        parsed = [item.strip() for item in num_iids.split(",") if item.strip()]
        if not parsed:
            return error("NUM_IIDS_REQUIRED", "请提供至少一个宝贝 ID（num_iids）", 422)
        if len(parsed) > 40:
            return error("TOO_MANY_NUM_IIDS", "单次最多查询 40 个宝贝 ID", 422)
        try:
            return {"items": svc.get_agiso_remote_skus(parsed)}
        except AgisoError as exc:
            return error("AGISO_ERROR", exc.message, 503)

    @app.post("/api/v1/admin/agiso/push-cards", status_code=201, dependencies=[Depends(require_admin)])
    def admin_agiso_push_cards(body: AgisoPushCardsRequest, svc: Service = Depends(get_service)) -> Any:
        try:
            return svc.push_agiso_cards(
                sku_key=body.sku_key,
                cpc_id=body.cpc_id,
                count=body.count,
                batch_label=body.batch_label,
                is_use_first=body.is_use_first,
                allow_replace=body.allow_replace,
            )
        except ValueError as exc:
            messages = {
                "COUNT_OUT_OF_RANGE": "数量要在 1 到 500 之间",
                "UNKNOWN_SKU": "找不到这个商品 SKU",
            }
            return error(str(exc), messages.get(str(exc), "推送卡密参数不对"), 422)
        except AgisoError as exc:
            return error("AGISO_ERROR", exc.message, 503)

    @app.get("/api/v1/admin/agiso/stock", dependencies=[Depends(require_admin)])
    def admin_agiso_stock(
        sku_keys: Optional[str] = Query(default=None),
        svc: Service = Depends(get_service),
    ) -> Any:
        parsed_skus = [item.strip() for item in sku_keys.split(",") if item.strip()] if sku_keys else None
        try:
            return svc.get_agiso_card_stock(sku_keys=parsed_skus)
        except AgisoError as exc:
            return error("AGISO_ERROR", exc.message, 503)

    @app.post("/api/v1/admin/agiso/restock", dependencies=[Depends(require_admin)])
    def admin_agiso_restock(
        body: Optional[AgisoRestockRequest] = None,
        svc: Service = Depends(get_service),
    ) -> Any:
        req = body or AgisoRestockRequest()
        try:
            return svc.check_and_restock_agiso_cards(
                sku_keys=req.sku_keys,
                dry_check=req.dry_check,
                trigger="manual",
            )
        except AgisoError as exc:
            return error("AGISO_ERROR", exc.message, 503)

    @app.get("/api/v1/admin/channel16688/stock", dependencies=[Depends(require_admin)])
    def admin_channel16688_stock(
        sku_keys: Optional[str] = Query(default=None),
        svc: Service = Depends(get_service),
    ) -> Any:
        parsed_skus = [item.strip() for item in sku_keys.split(",") if item.strip()] if sku_keys else None
        try:
            return svc.get_channel16688_stock(sku_keys=parsed_skus)
        except UpstreamTimeout as exc:
            return error("CHANNEL_16688_TIMEOUT", str(exc) or "16688 查询库存超时", 504)
        except UpstreamError as exc:
            return error("CHANNEL_16688_ERROR", exc.message or "16688 查询库存失败", 503)

    @app.post("/api/v1/admin/channel16688/restock", dependencies=[Depends(require_admin)])
    def admin_channel16688_restock(
        body: Optional[Channel16688RestockRequest] = None,
        svc: Service = Depends(get_service),
    ) -> Any:
        req = body or Channel16688RestockRequest()
        try:
            return svc.check_and_restock_channel16688_cards(
                sku_keys=req.sku_keys,
                dry_check=req.dry_check,
                sync_sold=req.sync_sold,
                trigger="manual",
            )
        except UpstreamTimeout as exc:
            return error("CHANNEL_16688_TIMEOUT", str(exc) or "16688 自动补卡超时", 504)
        except UpstreamError as exc:
            return error("CHANNEL_16688_ERROR", exc.message or "16688 自动补卡失败", 503)

    @app.post("/api/v1/admin/channel16688/batches/{batch_id}/confirm-import", dependencies=[Depends(require_admin)])
    def admin_channel16688_confirm_import(
        batch_id: str,
        svc: Service = Depends(get_service),
    ) -> Any:
        try:
            return svc.confirm_channel16688_batch_import(batch_id)
        except ValueError as exc:
            code_key = str(exc)
            if code_key == "BATCH_NOT_FOUND":
                return error("BATCH_NOT_FOUND", "找不到这个批次号", 404)
            if code_key == "INVALID_BATCH_CHANNEL":
                return error("INVALID_BATCH_CHANNEL", "只有 16688 渠道批次支持导入确认", 422)
            return error(code_key, "批次确认参数不对", 422)

    @app.post("/api/v1/admin/channel16688/reclaim-codes", dependencies=[Depends(require_admin)])
    def admin_channel16688_reclaim_codes(
        body: Channel16688ReclaimCodesRequest,
        svc: Service = Depends(get_service),
    ) -> Any:
        return svc.reclaim_channel16688_codes(
            body.codes,
            body.reason,
            goods_no=body.goods_no,
        )

    @app.get("/api/v1/admin/reconciliation-export", dependencies=[Depends(require_admin)])
    def admin_reconciliation_export(
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        channel: Optional[str] = None,
        format: str = "json",
        exclude_inactive: bool = False,
    ) -> Any:
        try:
            parsed_start = _parse_iso_date_param(start_date, "start_date")
            parsed_end = _parse_iso_date_param(end_date, "end_date")
        except ValueError as exc:
            return error("INVALID_DATE", str(exc), 400)

        export_format = (format or "").strip().lower()
        if export_format not in ("json", "csv"):
            return error("INVALID_FORMAT", "format 仅支持 json 或 csv", 400)

        items = ledger.list_reconciliation_rows(
            start_date=parsed_start,
            end_date=parsed_end,
            channel=channel,
            exclude_inactive=exclude_inactive,
        )
        if export_format == "json":
            return {"source": "tg_fatbunny", "count": len(items), "items": items}

        buf = io.StringIO()
        buf.write("\ufeff")
        writer = csv.DictWriter(buf, fieldnames=RECONCILIATION_CSV_COLUMNS)
        writer.writeheader()

        def _csv_safe(value: Any, *, allow_numeric_sign: bool = False) -> str:
            text = "" if value is None else str(value)
            if not text:
                return ""
            if allow_numeric_sign:
                stripped = text.lstrip()
                if stripped and stripped[0] in ("+", "-"):
                    try:
                        float(stripped)
                        return text
                    except ValueError:
                        pass
            if text[0] in ("=", "+", "-", "@", "\t", "\r"):
                return f"'{text}"
            return text

        for item in items:
            cost_usd = item["cost_usd"]
            writer.writerow(
                {
                    "采购单号": _csv_safe(item["upstream_order_code"]),
                    "来源": _csv_safe(item["source"]),
                    "商品名称": _csv_safe(item["sku_title"]),
                    "商家名称": _csv_safe(item["seller"]),
                    "数量": _csv_safe(item["quantity"], allow_numeric_sign=True),
                    "原币币种": "USD",
                    "原币金额": _csv_safe(f"{cost_usd:.4f}" if cost_usd is not None else "", allow_numeric_sign=True),
                    "付款时间": _csv_safe(item["submitted_at"] or item["created_at"]),
                    "状态": _csv_safe(item["status"]),
                    "关联渠道": _csv_safe(item["channel"]),
                    "关联销售单号": _csv_safe(item["external_order_id"]),
                    "关联子单号": _csv_safe(item["agiso_oid"]),
                    "兑换码": _csv_safe(item["code"]),
                    "SKU": _csv_safe(item["sku_key"]),
                }
            )
        return Response(
            content=buf.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="plan2-reconciliation.csv"'},
        )

    @app.post("/api/v1/webhooks/dot")
    async def dot_webhook(
        body: DotWebhookRequest,
        x_dot_token: Optional[str] = Header(default=None, alias="X-Dot-Token"),
        authorization: Optional[str] = Header(default=None),
        svc: Service = Depends(get_service),
    ) -> Any:
        expected = (settings.dot_webhook_token or "").strip()
        if not expected:
            return error("DOT_WEBHOOK_NOT_CONFIGURED", "Dot Webhook 密钥未配置", 503)
        provided = (x_dot_token or "").strip()
        if not provided and authorization:
            auth_value = authorization.strip()
            if auth_value.lower().startswith("bearer "):
                provided = auth_value[7:].strip()
        if not provided or not hmac.compare_digest(provided, expected):
            return error("UNAUTHORIZED", "Webhook 鉴权失败", 401)
        result, err_code = await asyncio.to_thread(
            svc.apply_dot_update,
            body.code.strip().upper(),
            body.status,
            source="webhook",
            upstream_order_code=body.upstream_order_code,
            cost_usd=body.cost_usd,
            pm_sent=body.pm_sent,
            note=body.note,
            buyer_hint=body.buyer_hint,
            error_code=body.error_code,
            event_id=body.event_id,
            poll_now=True,
            actor="webhook",
        )
        if err_code:
            messages = {
                "CODE_NOT_FOUND": "没找到这个兑换码",
                "DOT_NOT_APPLICABLE": "该兑换码不支持 Dot 履约状态更新",
                "DOT_INVALID_PAYLOAD": "Dot 状态回调参数不合法",
                "DOT_CONFLICT_EXISTING_UPSTREAM": "该订单已关联现有上游履约单，拒绝覆写或跨通道更新",
            }
            return error(err_code, messages.get(err_code, "处理 Dot 回调失败"), status_for(err_code))
        return {
            "ok": bool(result.get("ok", True)),
            "code": result.get("code", body.code.strip().upper()),
            "status": result.get("status"),
            "dot_stage": result.get("dot_stage"),
            "duplicate": bool(result.get("duplicate", False)),
            "ignored": bool(result.get("ignored", False)),
            "upstream_polled": bool(result.get("upstream_polled", False)),
        }

    @app.get("/api/v1/admin/settings", dependencies=[Depends(require_admin)])
    @app.get("/api/v1/admin/settings/exclusive", dependencies=[Depends(require_admin)])
    def admin_get_exclusive_settings(svc: Service = Depends(get_service)) -> dict[str, Any]:
        return svc.get_exclusive_settings()

    @app.patch("/api/v1/admin/settings", dependencies=[Depends(require_admin)])
    @app.patch("/api/v1/admin/settings/exclusive", dependencies=[Depends(require_admin)])
    def admin_patch_exclusive_settings(
        body: ExclusiveSettingsPatchRequest,
        svc: Service = Depends(get_service),
    ) -> Any:
        updates = {field: getattr(body, field) for field in body.model_fields_set}
        result, err_code = svc.update_exclusive_settings(updates)
        if err_code:
            messages = {
                "INVALID_EMAIL": "邮箱格式不正确，请核对后重试",
                "DOT_INVALID_PAYLOAD": "独享履约配置参数不合法，请核对后重试",
                "CATALOG_ONLY_PRODUCT": "无月保母号仅供核对，不能用于独享整组履约",
                "DOT_CONFIG_INCOMPLETE": str(result.get("message") or "切换或保持 Dot 模式前请先补齐必填配置"),
            }
            return error(err_code, messages.get(err_code, "更新独享履约配置失败"), status_for(err_code))
        return result

    @app.post("/api/v1/admin/dot/sync-replies", dependencies=[Depends(require_admin)])
    async def admin_dot_sync_replies(svc: Service = Depends(get_service)) -> Any:
        result, err_code = await asyncio.to_thread(svc.sync_dot_replies)
        if err_code:
            messages = {
                "DOT_IMAP_NOT_CONFIGURED": "IMAP 收信参数未配置完成，请先在服务端 .env 中配置 IMAP/QQ 邮箱授权码",
            }
            return error(err_code, messages.get(err_code, "同步 Dot 回信失败"), status_for(err_code))
        return result

    @app.post("/api/v1/admin/dot/test-email", dependencies=[Depends(require_admin)])
    async def admin_dot_test_email(svc: Service = Depends(get_service)) -> Any:
        result, err_code = await asyncio.to_thread(svc.send_dot_test_email)
        if err_code:
            messages = {
                "DOT_NOT_CONFIGURED": "Dot 触发派单邮箱未配置",
                "SMTP_NOT_CONFIGURED": "SMTP 发信服务未配置完成",
                "SMTP_ERROR": "发送 Dot 测试邮件失败，请检查 SMTP 配置与网络",
            }
            return error(err_code, messages.get(err_code, "发送 Dot 测试邮件失败"), status_for(err_code))
        return result

    @app.post("/api/v1/admin/codes/{code}/dot-dispatch", dependencies=[Depends(require_admin)])
    async def admin_dot_dispatch(
        code: str,
        body: Optional[DotDispatchRequest] = None,
        svc: Service = Depends(get_service),
    ) -> Any:
        result, err_code = await asyncio.to_thread(
            svc.admin_dot_dispatch,
            code,
            force=bool(body.force if body else False),
        )
        if err_code:
            messages = {
                "CODE_NOT_FOUND": "没找到这个兑换码",
                "DOT_NOT_APPLICABLE": "当前订单类型或状态不支持 Dot 派单",
                "ORDER_NOT_ELIGIBLE": "关联交易存在退款或作废记录，已拦截派单",
                "DOT_CONFLICT_EXISTING_UPSTREAM": "该订单已有有效非 Dot 上游单号，为防重复扣费已拦截 Dot 派单",
                "INVALID_EMAIL": "该订单缺少有效的买家管理员邮箱，无法派单",
                "DOT_ALREADY_DISPATCHED": "该订单已派单，如需重新发送请勾选强制重发（force=true）",
                "EXCLUSIVE_INVITE_EMAIL_NOT_CONFIGURED": "店铺会员邮箱未配置完成",
                "DOT_NOT_CONFIGURED": "Dot 触发派单邮箱未配置",
                "SMTP_NOT_CONFIGURED": "SMTP 发信服务未配置完成",
                "SMTP_ERROR": "发送 Dot 派单邮件失败，请稍后重试",
            }
            return error(err_code, messages.get(err_code, "执行 Dot 派单失败"), status_for(err_code))
        return result

    @app.post("/api/v1/admin/codes/{code}/dot-update", dependencies=[Depends(require_admin)])
    async def admin_dot_update(
        code: str,
        body: DotManualUpdateRequest,
        svc: Service = Depends(get_service),
    ) -> Any:
        result, err_code = await asyncio.to_thread(
            svc.admin_dot_update,
            code,
            status=body.status,
            upstream_order_code=body.upstream_order_code,
            cost_usd=body.cost_usd,
            pm_sent=body.pm_sent,
            note=body.note,
            buyer_hint=body.buyer_hint,
            error_code=body.error_code,
            poll_now=body.poll_now,
        )
        if err_code:
            messages = {
                "CODE_NOT_FOUND": "没找到这个兑换码",
                "DOT_NOT_APPLICABLE": "该订单不支持 Dot 手动状态更新",
                "DOT_INVALID_PAYLOAD": "状态参数不合法，请核对后重试",
                "DOT_CONFLICT_EXISTING_UPSTREAM": "该订单已存在非 Dot 上游记录，请勿通过 Dot 状态更新覆盖",
            }
            return error(err_code, messages.get(err_code, "手动更新 Dot 状态失败"), status_for(err_code))
        return result

    # =========================================================================
    # Admin Agent Distribution APIs
    # =========================================================================

    @app.get("/api/v1/admin/agents/summary", dependencies=[Depends(require_admin)])
    def admin_agents_summary(agent_svc: AgentService = Depends(get_agent_service)) -> dict[str, Any]:
        return agent_svc.get_admin_summary()

    @app.get("/api/v1/admin/agents", dependencies=[Depends(require_admin)])
    def admin_list_agents(
        status: Optional[str] = None,
        q: Optional[str] = None,
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        return agent_svc.list_agents(status=status, q=q)

    @app.post("/api/v1/admin/agents", status_code=201, dependencies=[Depends(require_admin)])
    def admin_create_agent(
        body: AdminCreateAgentRequest,
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        display_name = (body.display_name or body.name or body.username).strip()
        tip = (
            body.custom_aftersales_tip
            if body.custom_aftersales_tip is not None
            else (body.custom_aftersale_hint or "")
        )
        return agent_svc.create_agent(
            username=body.username,
            display_name=display_name,
            password=body.password,
            tier=body.tier,
            discount_bps=body.discount_bps,
            allow_self_refund_unused=body.allow_self_refund_unused,
            require_api_signature=body.require_api_signature,
            api_enabled=body.api_enabled,
            ip_whitelist=body.ip_whitelist,
            rate_limit_rpm=body.rate_limit_rpm,
            contact=body.contact,
            custom_aftersales_tip=tip,
            note=body.note,
        )

    @app.get("/api/v1/admin/agents/pricing", dependencies=[Depends(require_admin)])
    def admin_get_agent_pricing(agent_svc: AgentService = Depends(get_agent_service)) -> dict[str, Any]:
        return agent_svc.get_admin_pricing()

    @app.put("/api/v1/admin/agents/pricing", dependencies=[Depends(require_admin)])
    def admin_update_agent_pricing(
        body: AdminUpdateAgentPricingRequest,
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        items_payload = [item.model_dump() for item in body.items] if body.items is not None else None
        return agent_svc.update_admin_pricing(
            fx_rate=body.fx_rate,
            recharge_guide=body.recharge_guide,
            items=items_payload,
        )

    @app.get("/api/v1/admin/agents/ledger", dependencies=[Depends(require_admin)])
    def admin_list_agent_ledger(
        agent_id: Optional[str] = None,
        entry_type: Optional[str] = None,
        q: Optional[str] = None,
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0),
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        return agent_svc.list_ledger(
            agent_id=agent_id,
            entry_type=entry_type,
            q=q,
            limit=limit,
            offset=offset,
        )

    @app.get("/api/v1/admin/agents/orders", dependencies=[Depends(require_admin)])
    def admin_list_agent_orders(
        agent_id: Optional[str] = None,
        sku_key: Optional[str] = None,
        source: Optional[str] = None,
        status: Optional[str] = None,
        q: Optional[str] = None,
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0),
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        return agent_svc.list_orders(
            agent_id=agent_id,
            sku_key=sku_key,
            source=source,
            status=status,
            q=q,
            limit=limit,
            offset=offset,
        )

    @app.post(
        "/api/v1/admin/agents/orders/{agent_order_id}/refund-unused",
        dependencies=[Depends(require_admin)],
    )
    def admin_refund_agent_order_unused(
        agent_order_id: str,
        body: Optional[AgentRefundUnusedRequest] = None,
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        req = body or AgentRefundUnusedRequest()
        return agent_svc.refund_order_unused(
            agent_order_id,
            actor_type="admin",
            codes=req.codes,
            note=req.note,
        )

    @app.get("/api/v1/admin/agents/api-logs", dependencies=[Depends(require_admin)])
    def admin_list_agent_api_logs(
        agent_id: Optional[str] = None,
        ok: Optional[bool] = None,
        q: Optional[str] = None,
        limit: int = Query(50, ge=1, le=200),
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        return agent_svc.list_api_logs(agent_id=agent_id, ok=ok, q=q, limit=limit)

    @app.patch("/api/v1/admin/agents/{agent_id}", dependencies=[Depends(require_admin)])
    def admin_update_agent(
        agent_id: str,
        body: AdminUpdateAgentRequest,
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        updates = body.model_dump(exclude_unset=True)
        if "display_name" not in updates and "name" in updates:
            updates["display_name"] = updates.pop("name")
        else:
            updates.pop("name", None)
        if "custom_aftersales_tip" not in updates and "custom_aftersale_hint" in updates:
            updates["custom_aftersales_tip"] = updates.pop("custom_aftersale_hint")
        else:
            updates.pop("custom_aftersale_hint", None)
        return agent_svc.update_agent(agent_id, updates)

    @app.post("/api/v1/admin/agents/{agent_id}/reset-credentials", dependencies=[Depends(require_admin)])
    def admin_reset_agent_credentials(
        agent_id: str,
        body: Optional[AdminResetAgentCredentialsRequest] = None,
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        req = body or AdminResetAgentCredentialsRequest()
        return agent_svc.reset_agent_credentials(
            agent_id,
            reset_password=req.reset_password,
            new_password=req.new_password,
            reset_api_keys=req.reset_api_keys,
        )

    @app.post("/api/v1/admin/agents/{agent_id}/wallet-adjust", dependencies=[Depends(require_admin)])
    def admin_adjust_agent_wallet(
        agent_id: str,
        body: AdminWalletAdjustRequest,
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        return agent_svc.adjust_wallet(
            agent_id,
            entry_type=body.entry_type,
            amount_yuan=body.amount_yuan,
            amount_fen=body.amount_fen,
            ref_no=body.ref_no,
            payment_method=body.payment_method,
            note=body.note,
        )

    @app.get("/api/v1/admin/agents/{agent_id}/prices", dependencies=[Depends(require_admin)])
    def admin_get_agent_override_prices(
        agent_id: str,
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        return agent_svc.get_agent_override_prices(agent_id)

    @app.put("/api/v1/admin/agents/{agent_id}/prices", dependencies=[Depends(require_admin)])
    def admin_update_agent_override_prices(
        agent_id: str,
        body: AdminUpdateAgentOverridesRequest,
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        return agent_svc.update_agent_override_prices(
            agent_id,
            discount_bps=body.discount_bps,
            items=[item.model_dump() for item in body.items],
        )

    # =========================================================================
    # Agent Portal APIs
    # =========================================================================

    @app.post("/api/v1/agent/auth/login")
    def agent_login(
        request: Request,
        body: AgentLoginRequest,
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        client_ip = _extract_client_ip(request, settings.trusted_proxy_ips)
        return agent_svc.login_agent(body.username, body.password, client_ip=client_ip)

    @app.get("/api/v1/agent/me")
    def agent_me(
        agent_row: dict[str, Any] = Depends(require_agent),
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        return agent_svc.get_agent_me(agent_row)

    @app.patch("/api/v1/agent/me/settings")
    def agent_update_settings(
        body: AgentSelfSettingsPatchRequest,
        agent_row: dict[str, Any] = Depends(require_agent),
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        tip = (
            body.custom_aftersales_tip
            if body.custom_aftersales_tip is not None
            else body.custom_aftersale_hint
        )
        return agent_svc.update_agent_self_settings(
            agent_row["agent_id"],
            current_password=body.current_password,
            new_password=body.new_password,
            require_api_signature=body.require_api_signature,
            ip_whitelist=body.ip_whitelist,
            custom_aftersales_tip=tip,
            contact=body.contact,
        )

    @app.post("/api/v1/agent/me/rotate-api-keys")
    def agent_rotate_keys(
        agent_row: dict[str, Any] = Depends(require_agent),
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        return agent_svc.rotate_agent_api_keys(agent_row["agent_id"])

    @app.get("/api/v1/agent/catalog")
    def agent_catalog(
        agent_row: dict[str, Any] = Depends(require_agent),
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        return agent_svc.get_agent_catalog(agent_row)

    @app.post("/api/v1/agent/orders", status_code=201)
    def agent_create_order(
        body: AgentCreateOrderRequest,
        agent_row: dict[str, Any] = Depends(require_agent),
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        quantity = body.quantity if body.quantity is not None else (body.qty if body.qty is not None else 1)
        ext_id = (body.external_order_id or body.out_trade_no or "").strip()
        remark = (body.remark or body.note or "").strip()
        return agent_svc.create_order(
            agent_row["agent_id"],
            sku_key=body.sku_key,
            quantity=quantity,
            source="portal",
            external_order_id=ext_id,
            remark=remark,
        )

    @app.get("/api/v1/agent/orders")
    def agent_list_orders(
        sku_key: Optional[str] = None,
        status: Optional[str] = None,
        q: Optional[str] = None,
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0),
        agent_row: dict[str, Any] = Depends(require_agent),
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        return agent_svc.list_orders(
            agent_id=agent_row["agent_id"],
            sku_key=sku_key,
            status=status,
            q=q,
            limit=limit,
            offset=offset,
        )

    @app.post("/api/v1/agent/orders/{agent_order_id}/refund-unused")
    def agent_refund_order_unused(
        agent_order_id: str,
        body: Optional[AgentRefundUnusedRequest] = None,
        agent_row: dict[str, Any] = Depends(require_agent),
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        req = body or AgentRefundUnusedRequest()
        return agent_svc.refund_order_unused(
            agent_order_id,
            actor_type="agent",
            agent_id=agent_row["agent_id"],
            codes=req.codes,
            note=req.note,
        )

    @app.get("/api/v1/agent/ledger")
    def agent_list_ledger(
        entry_type: Optional[str] = None,
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0),
        agent_row: dict[str, Any] = Depends(require_agent),
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        return agent_svc.list_ledger(
            agent_id=agent_row["agent_id"],
            entry_type=entry_type,
            limit=limit,
            offset=offset,
        )

    @app.post("/api/v1/agent/sandbox/test-deliver")
    def agent_sandbox_test_deliver(
        body: AgentSandboxDeliverRequest,
        agent_row: dict[str, Any] = Depends(require_agent),
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> dict[str, Any]:
        quantity = body.quantity if body.quantity is not None else (body.qty if body.qty is not None else 1)
        ext_id = (body.external_order_id or body.out_trade_no or "").strip()
        return agent_svc.run_sandbox_test_deliver(
            agent_row,
            mode=body.mode,
            sku_key=body.sku_key,
            quantity=quantity,
            external_order_id=ext_id,
        )

    # =========================================================================
    # Partner Auto-Delivery OpenAPI (/api/v1/partner/*)
    # =========================================================================

    @app.get("/api/v1/partner/balance")
    async def partner_balance(
        request: Request,
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> Any:
        started = time.monotonic()
        raw_body = await request.body()
        params = _parse_partner_body(request, raw_body)
        api_key = _extract_partner_api_key(request, params)
        client_ip = _extract_client_ip(request, settings.trusted_proxy_ips)
        agent_id = ""
        try:
            agent_row = agent_svc.authenticate_partner(
                api_key=api_key,
                method=request.method,
                path=request.url.path,
                raw_body=raw_body,
                headers=dict(request.headers),
                params=params,
                client_ip=client_ip,
            )
            agent_id = agent_row["agent_id"]
            payload = {
                "agent_id": agent_id,
                "username": agent_row["username"],
                "display_name": agent_row["display_name"],
                "tier": agent_row["tier"],
                "status": agent_row["status"],
                "balance_fen": int(agent_row["balance_fen"]),
                "balance_yuan": round(int(agent_row["balance_fen"]) / 100.0, 2),
                "total_recharged_fen": int(agent_row["total_recharged_fen"]),
                "total_spent_fen": int(agent_row["total_spent_fen"]),
                "total_refunded_fen": int(agent_row["total_refunded_fen"]),
            }
            agent_svc.record_api_log(
                agent_id=agent_id,
                endpoint=request.url.path,
                source="api_generic",
                http_status=200,
                ok=True,
                client_ip=client_ip,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            return payload
        except AgentServiceError as exc:
            agent_svc.record_api_log(
                agent_id=agent_id or exc.agent_id,
                endpoint=request.url.path,
                source="api_generic",
                http_status=exc.status_code,
                ok=False,
                error_code=exc.code,
                error_message=exc.message,
                client_ip=client_ip,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            return error(exc.code, exc.message, exc.status_code)

    @app.get("/api/v1/partner/catalog")
    async def partner_catalog(
        request: Request,
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> Any:
        started = time.monotonic()
        raw_body = await request.body()
        params = _parse_partner_body(request, raw_body)
        api_key = _extract_partner_api_key(request, params)
        client_ip = _extract_client_ip(request, settings.trusted_proxy_ips)
        agent_id = ""
        try:
            agent_row = agent_svc.authenticate_partner(
                api_key=api_key,
                method=request.method,
                path=request.url.path,
                raw_body=raw_body,
                headers=dict(request.headers),
                params=params,
                client_ip=client_ip,
            )
            agent_id = agent_row["agent_id"]
            payload = agent_svc.get_agent_catalog(agent_row)
            agent_svc.record_api_log(
                agent_id=agent_id,
                endpoint=request.url.path,
                source="api_generic",
                http_status=200,
                ok=True,
                client_ip=client_ip,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            return payload
        except AgentServiceError as exc:
            agent_svc.record_api_log(
                agent_id=agent_id or exc.agent_id,
                endpoint=request.url.path,
                source="api_generic",
                http_status=exc.status_code,
                ok=False,
                error_code=exc.code,
                error_message=exc.message,
                client_ip=client_ip,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            return error(exc.code, exc.message, exc.status_code)

    @app.post("/api/v1/partner/orders")
    async def partner_create_order(
        request: Request,
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> Any:
        started = time.monotonic()
        raw_body = await request.body()
        has_header_sig = bool((request.headers.get("x-signature") or "").strip())
        params = _parse_partner_body(request, raw_body, include_query=not has_header_sig)
        api_key = _extract_partner_api_key(request, params)
        client_ip = _extract_client_ip(request, settings.trusted_proxy_ips)
        agent_id = ""
        sku_key = str(params.get("sku_key") or params.get("productCode") or params.get("product_code") or "").strip()
        external_order_id = str(params.get("external_order_id") or params.get("out_trade_no") or "").strip()
        raw_source = str(params.get("source") or "").strip().lower()
        source = "api_ldxp" if raw_source == "api_ldxp" else "api_generic"
        qty_for_log = 0
        try:
            agent_row = agent_svc.authenticate_partner(
                api_key=api_key,
                method=request.method,
                path=request.url.path,
                raw_body=raw_body,
                headers=dict(request.headers),
                params=params,
                client_ip=client_ip,
                idempotency_key=external_order_id,
            )
            agent_id = agent_row["agent_id"]
            if not sku_key:
                raise AgentServiceError("SKU_REQUIRED", "请提供商品 sku_key", 400)
            raw_qty = params.get("quantity") if params.get("quantity") not in (None, "") else params.get("qty")
            quantity = _parse_int_field(raw_qty, 1)
            qty_for_log = quantity
            remark = str(params.get("remark") or params.get("note") or "").strip()
            raw_dry = params.get("dry_run") if params.get("dry_run") is not None else params.get("dryRun")
            dry_run = _parse_bool_flag(raw_dry, False)
            result = agent_svc.create_order(
                agent_id,
                sku_key=sku_key,
                quantity=quantity,
                source=source,
                external_order_id=external_order_id,
                remark=remark,
                dry_run=dry_run,
            )
            status_code = 200 if dry_run else 201
            agent_svc.record_api_log(
                agent_id=agent_id,
                endpoint=request.url.path,
                source=source,
                external_order_id=external_order_id,
                sku_key=sku_key,
                quantity=quantity,
                http_status=status_code,
                ok=True,
                client_ip=client_ip,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            return JSONResponse(status_code=status_code, content=result)
        except AgentServiceError as exc:
            agent_svc.record_api_log(
                agent_id=agent_id or exc.agent_id,
                endpoint=request.url.path,
                source=source,
                external_order_id=external_order_id,
                sku_key=sku_key,
                quantity=qty_for_log,
                http_status=exc.status_code,
                ok=False,
                error_code=exc.code,
                error_message=exc.message,
                client_ip=client_ip,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            return error(exc.code, exc.message, exc.status_code)

    @app.post("/api/v1/partner/adapters/agiso-custom")
    async def partner_agiso_custom_deliver(
        request: Request,
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> Any:
        started = time.monotonic()
        raw_body = await request.body()
        has_header_sig = bool((request.headers.get("x-signature") or "").strip())
        params = _parse_partner_body(request, raw_body, include_query=not has_header_sig)
        api_key = _extract_partner_api_key(request, params)
        client_ip = _extract_client_ip(request, settings.trusted_proxy_ips)
        agent_id = ""
        sku_key = str(
            params.get("productCode")
            or params.get("sku_key")
            or params.get("goods_id")
            or params.get("product_code")
            or ""
        ).strip()
        external_order_id = str(
            params.get("orderId")
            or params.get("out_trade_no")
            or params.get("tid")
            or params.get("external_order_id")
            or ""
        ).strip()
        qty_for_log = 0
        try:
            agent_row = agent_svc.authenticate_partner(
                api_key=api_key,
                method=request.method,
                path=request.url.path,
                raw_body=raw_body,
                headers=dict(request.headers),
                params=params,
                client_ip=client_ip,
                idempotency_key=external_order_id,
            )
            agent_id = agent_row["agent_id"]
            if not sku_key:
                raise AgentServiceError("SKU_REQUIRED", "请提供 productCode 或 sku_key", 400)
            raw_qty = next(
                (params[key] for key in ("num", "quantity", "count", "qty") if params.get(key) not in (None, "")),
                1,
            )
            quantity = _parse_int_field(raw_qty, 1)
            qty_for_log = quantity
            remark = str(
                params.get("buyerNick")
                or params.get("buyer_nick")
                or params.get("remark")
                or params.get("note")
                or ""
            ).strip()
            raw_dry = params.get("dryRun") if params.get("dryRun") is not None else params.get("dry_run")
            dry_run = _parse_bool_flag(raw_dry, False)
            order_result = agent_svc.create_order(
                agent_id,
                sku_key=sku_key,
                quantity=quantity,
                source="api_agiso",
                external_order_id=external_order_id,
                remark=remark,
                dry_run=dry_run,
            )
            payload = agent_svc.build_agiso_custom_response(order_result)
            agent_svc.record_api_log(
                agent_id=agent_id,
                endpoint=request.url.path,
                source="api_agiso",
                external_order_id=external_order_id,
                sku_key=sku_key,
                quantity=quantity,
                http_status=200,
                ok=True,
                client_ip=client_ip,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            return JSONResponse(status_code=200, content=payload)
        except AgentServiceError as exc:
            agent_svc.record_api_log(
                agent_id=agent_id or exc.agent_id,
                endpoint=request.url.path,
                source="api_agiso",
                external_order_id=external_order_id,
                sku_key=sku_key,
                quantity=qty_for_log,
                http_status=exc.status_code,
                ok=False,
                error_code=exc.code,
                error_message=exc.message,
                client_ip=client_ip,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            return JSONResponse(
                status_code=exc.status_code,
                content={
                    "error_code": exc.code,
                    "message": exc.message,
                    "ok": False,
                    "code": exc.status_code,
                    "msg": exc.message,
                },
            )

    @app.get("/api/v1/partner/orders/{order_no}")
    async def partner_get_order(
        order_no: str,
        request: Request,
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> Any:
        started = time.monotonic()
        raw_body = await request.body()
        params = _parse_partner_body(request, raw_body)
        api_key = _extract_partner_api_key(request, params)
        client_ip = _extract_client_ip(request, settings.trusted_proxy_ips)
        agent_id = ""
        try:
            agent_row = agent_svc.authenticate_partner(
                api_key=api_key,
                method=request.method,
                path=request.url.path,
                raw_body=raw_body,
                headers=dict(request.headers),
                params=params,
                client_ip=client_ip,
            )
            agent_id = agent_row["agent_id"]
            payload = agent_svc.get_partner_order(agent_id, order_no)
            agent_svc.record_api_log(
                agent_id=agent_id,
                endpoint=request.url.path,
                source="api_generic",
                external_order_id=order_no,
                http_status=200,
                ok=True,
                client_ip=client_ip,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            return payload
        except AgentServiceError as exc:
            agent_svc.record_api_log(
                agent_id=agent_id or exc.agent_id,
                endpoint=request.url.path,
                source="api_generic",
                external_order_id=order_no,
                http_status=exc.status_code,
                ok=False,
                error_code=exc.code,
                error_message=exc.message,
                client_ip=client_ip,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            return error(exc.code, exc.message, exc.status_code)

    @app.post("/api/v1/partner/orders/{order_no}/refund-unused")
    async def partner_refund_order_unused(
        order_no: str,
        request: Request,
        agent_svc: AgentService = Depends(get_agent_service),
    ) -> Any:
        started = time.monotonic()
        raw_body = await request.body()
        has_header_sig = bool((request.headers.get("x-signature") or "").strip())
        params = _parse_partner_body(request, raw_body, include_query=not has_header_sig)
        api_key = _extract_partner_api_key(request, params)
        client_ip = _extract_client_ip(request, settings.trusted_proxy_ips)
        agent_id = ""
        try:
            agent_row = agent_svc.authenticate_partner(
                api_key=api_key,
                method=request.method,
                path=request.url.path,
                raw_body=raw_body,
                headers=dict(request.headers),
                params=params,
                client_ip=client_ip,
                idempotency_key="",
            )
            agent_id = agent_row["agent_id"]
            raw_codes = params.get("codes")
            codes_list: Optional[list[str]] = None
            if isinstance(raw_codes, list):
                codes_list = [str(item).strip() for item in raw_codes if str(item).strip()]
            elif isinstance(raw_codes, str) and raw_codes.strip():
                codes_list = [part.strip() for part in raw_codes.split(",") if part.strip()]
            note = str(params.get("note") or params.get("remark") or "").strip()
            payload = agent_svc.refund_order_unused(
                order_no,
                actor_type="agent",
                agent_id=agent_id,
                codes=codes_list,
                note=note,
            )
            agent_svc.record_api_log(
                agent_id=agent_id,
                endpoint=request.url.path,
                source="api_generic",
                external_order_id=order_no,
                http_status=200,
                ok=True,
                client_ip=client_ip,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            return payload
        except AgentServiceError as exc:
            agent_svc.record_api_log(
                agent_id=agent_id or exc.agent_id,
                endpoint=request.url.path,
                source="api_generic",
                external_order_id=order_no,
                http_status=exc.status_code,
                ok=False,
                error_code=exc.code,
                error_message=exc.message,
                client_ip=client_ip,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            return error(exc.code, exc.message, exc.status_code)

    async def api_fallback(request: Request, path: str = "") -> Response:
        allowed_methods: set[str] = set()
        for route in app.routes:
            if getattr(route, "endpoint", None) is api_fallback:
                continue
            if not str(getattr(route, "path", "")).startswith("/api"):
                continue
            match, _ = route.matches(request.scope)
            if match == Match.PARTIAL:
                allowed_methods.update(getattr(route, "methods", set()) or set())
        if allowed_methods:
            return JSONResponse(
                status_code=405,
                content={"error_code": "METHOD_NOT_ALLOWED", "message": "该接口不支持当前请求方法"},
                headers={"Allow": ", ".join(sorted(allowed_methods))},
            )
        return error("NOT_FOUND", "没有这个接口", 404)

    _api_fallback_methods = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"]
    app.add_api_route("/api", api_fallback, methods=_api_fallback_methods, include_in_schema=False)
    app.add_api_route("/api/{path:path}", api_fallback, methods=_api_fallback_methods, include_in_schema=False)

    dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    if dist.is_dir():
        dist_root = dist.resolve()
        index_html = dist_root / "index.html"
        vite_hashed_asset_re = re.compile(r"-[A-Za-z0-9_-]{8}\.[^.]+$")

        async def spa(request: Request, path: str = "") -> Response:
            if path == "api" or path.startswith("api/"):
                return error("NOT_FOUND", "没有这个接口", 404)
            requested = (dist_root / path).resolve()
            try:
                rel = requested.relative_to(dist_root)
            except ValueError:
                requested = index_html
                rel = Path("index.html")
            if not requested.is_file():
                requested = index_html
                rel = Path("index.html")
            if requested == index_html:
                cache_control = "no-cache"
            elif len(rel.parts) == 2 and rel.parts[0] == "assets" and vite_hashed_asset_re.search(requested.name):
                cache_control = "public, max-age=31536000, immutable"
            else:
                cache_control = "public, max-age=604800, stale-while-revalidate=86400"
            return FileResponse(str(requested), headers={"Cache-Control": cache_control})

        app.add_api_route("/{path:path}", spa, methods=["GET"])
    return app


app = create_app()


async def _read_upload_limited(upload: UploadFile, limit: int) -> Optional[bytes]:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(min(1024 * 1024, limit - total + 1))
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def _is_private_path(path: str, storage_dir: str) -> bool:
    try:
        Path(path).resolve().relative_to(Path(storage_dir).expanduser().resolve())
        return True
    except ValueError:
        return False


def _is_trusted_proxy_peer(peer: str, trusted_proxy_ips: str) -> bool:
    clean_peer = (peer or "").strip()
    if not clean_peer:
        return False
    tokens = [part.strip() for part in re.split(r"[\s,;]+", trusted_proxy_ips or "") if part.strip()]
    if not tokens:
        return False
    raw_peer_addr: Optional[ipaddress.IPv4Address | ipaddress.IPv6Address]
    try:
        raw_peer_addr = ipaddress.ip_address(clean_peer)
    except ValueError:
        raw_peer_addr = None
    peer_addr = getattr(raw_peer_addr, "ipv4_mapped", None) or raw_peer_addr if raw_peer_addr is not None else None
    for token in tokens:
        if token == clean_peer:
            return True
        if peer_addr is None or raw_peer_addr is None:
            continue
        try:
            if "/" in token:
                net = ipaddress.ip_network(token, strict=False)
                if (peer_addr.version == net.version and peer_addr in net) or (
                    raw_peer_addr.version == net.version and raw_peer_addr in net
                ):
                    return True
            else:
                token_addr = ipaddress.ip_address(token)
                token_addr = getattr(token_addr, "ipv4_mapped", None) or token_addr
                if peer_addr == token_addr:
                    return True
        except ValueError:
            continue
    return False


def _extract_client_ip(request: Request, trusted_proxy_ips: str = "127.0.0.1,::1") -> str:
    peer_ip = (request.client.host if request.client else "").strip()
    if not _is_trusted_proxy_peer(peer_ip, trusted_proxy_ips):
        return peer_ip
    forwarded = (request.headers.get("x-forwarded-for") or "").strip()
    if forwarded:
        hops = [part.strip() for part in forwarded.split(",") if part.strip()]
        for hop in reversed(hops):
            try:
                ip_obj = ipaddress.ip_address(hop)
            except ValueError:
                continue
            ip_str = str(ip_obj)
            if not _is_trusted_proxy_peer(ip_str, trusted_proxy_ips):
                return ip_str
    return peer_ip


def _parse_partner_body(
    request: Request,
    raw_body: bytes,
    *,
    include_query: bool = True,
) -> dict[str, Any]:
    params: dict[str, Any] = {key: value for key, value in request.query_params.items()} if include_query else {}
    if not raw_body:
        return params
    content_type = (request.headers.get("content-type") or "").lower()
    text = raw_body.decode("utf-8", errors="replace").strip()
    if not text:
        return params
    if "application/x-www-form-urlencoded" in content_type:
        for key, value in parse_qsl(text, keep_blank_values=True):
            params[key] = value
        return params
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            params.update(parsed)
            return params
    except json.JSONDecodeError:
        pass
    if "=" in text:
        for key, value in parse_qsl(text, keep_blank_values=True):
            params[key] = value
    return params


def _extract_partner_api_key(request: Request, params: dict[str, Any]) -> str:
    header_key = (request.headers.get("x-api-key") or "").strip()
    if header_key:
        return header_key
    auth = (request.headers.get("authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    for candidate in ("api_key", "app_key", "apiKey", "appKey"):
        value = params.get(candidate)
        if value is not None and str(value).strip():
            return str(value).strip()
    for candidate in ("api_key", "app_key", "apiKey", "appKey"):
        value = request.query_params.get(candidate)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def _parse_bool_flag(raw: Any, default: bool = False) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return bool(raw)
    if isinstance(raw, str):
        cleaned = raw.strip().lower()
        if cleaned in {"1", "true", "yes", "on"}:
            return True
        if cleaned in {"0", "false", "no", "off", ""}:
            return False
    return default


def _parse_int_field(raw: Any, default: int = 1) -> int:
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise AgentServiceError("INVALID_QUANTITY", "数量参数必须为整数", 400) from exc

