from __future__ import annotations

import json
import secrets
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Optional


STATUSES = {"unused", "validating", "purchasing", "waiting_fulfillment", "delivered_pending_warranty", "completed", "needs_manual_review", "revoked"}
DOT_TERMINAL_STATUSES = ("completed", "revoked", "delivered_pending_warranty")
RESETTABLE_PREFLIGHT_REASONS = (
    "LOW_BALANCE",
    "UPSTREAM_OUT_OF_STOCK",
    "PRICE_LIMIT_EXCEEDED",
    "UPSTREAM_ERROR",
)
PREFLIGHT_AUTO_RECOVERY_ERROR = "UPSTREAM_PREFLIGHT_RETRYABLE"
RESETTABLE_ERROR_CODES = (
    "LOW_BALANCE",
    "UPSTREAM_OUT_OF_STOCK",
    "PRICE_LIMIT_EXCEEDED",
    "UPSTREAM_ERROR",
    "CHANNEL16688_OPENAPI_PAUSED",
)
DOT_ZERO_COST_RESETTABLE_ERROR_CODES = (
    "DOT_EMAIL_SEND_FAILED",
    "UPSTREAM_OUT_OF_STOCK",
    "LOW_BALANCE",
    "PRICE_LIMIT_EXCEEDED",
    "DOT_OUT_OF_STOCK",
    "DOT_LOW_BALANCE",
    "DOT_PRICE_LIMIT_EXCEEDED",
    "DOT_PAYMENT_PROFILE_OPEN",
    "DOT_INVITE_MISSING",
    "DOT_BUYER_ACTION_REQUIRED",
)
DOT_PAID_OR_ORDERED_STAGES = ("ordered", "pm_sent", "completed")
DOT_IRREVERSIBLE_AUDIT_REASONS = (
    "shared_order_accepted",
    "exclusive_order_accepted",
    "exclusive_delivered",
    "exclusive_fulfillment_completed",
    "exclusive_auto_warranty_submitted",
    "canboso_purchase_cancelled",
    "dot_reply_ordered",
    "dot_reply_pm_sent",
    "dot_reply_completed",
    "upstream_purchase_unconfirmed",
    "admin_manual_canboso_purchase_16688_api_paused",
    "16688_openapi_paused_auto_purchase",
)
UNCONFIRMED_PURCHASE_REASONS = (
    "upstream_timeout",
    "upstream_error",
    "upstream_purchase_unconfirmed",
    "purchasing_stuck_recovery",
)
PURCHASE_ATTEMPT_AUDIT_REASONS = (
    *UNCONFIRMED_PURCHASE_REASONS,
    "canboso_purchase_cancelled",
    "canboso_order_cancelled",
    "shared_order_accepted",
    "exclusive_order_accepted",
    "exclusive_delivered",
    "exclusive_fulfillment_completed",
    "exclusive_auto_warranty_submitted",
    "fulfillment_over_24h",
    "admin_manual_canboso_purchase_16688_api_paused",
    "16688_openapi_paused_auto_purchase",
    "dot_email_dispatched",
    "dot_email_send_failed",
)

LIST_CODES_ORDER_BY: dict[str, str] = {
    "created_at_desc": "created_at DESC, code DESC",
    "used_at_desc": (
        "CASE WHEN submitted_at IS NOT NULL AND TRIM(submitted_at) <> '' THEN 0 ELSE 1 END ASC, "
        "submitted_at DESC, updated_at DESC, created_at DESC, code DESC"
    ),
    "poll_oldest_first": "COALESCE(last_polled_at, submitted_at, created_at) ASC, code ASC",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class _AutoCloseConnection(sqlite3.Connection):
    """sqlite3.Connection subclass that always closes on context-manager exit."""

    def __exit__(self, exc_type, exc_val, exc_tb):
        try:
            return super().__exit__(exc_type, exc_val, exc_tb)
        finally:
            self.close()


class Ledger:
    RUNTIME_SETTING_KEYS = frozenset(
        {
            "exclusive_admin_invite_email",
            "exclusive_admin_fulfillment_provider",
            "exclusive_admin_tier_strategy",
            "exclusive_admin_standard_product_id",
            "exclusive_admin_standard_max_cost_usd",
            "exclusive_admin_vip_product_id",
            "exclusive_admin_vip_max_cost_usd",
            "exclusive_admin_vip_pro_product_id",
            "exclusive_admin_vip_pro_max_cost_usd",
            "dot_trigger_email",
            "dot_reply_allowed_senders",
            "dot_imap_enabled",
            "dot_reply_timeout_minutes",
            "agent_fx_rate",
            "agent_recharge_guide",
        }
    )
    _DOT_UPDATABLE_COLUMNS = frozenset(
        {
            "status",
            "upstream_order_code",
            "upstream_status",
            "cost_usd",
            "delivery_json",
            "warranty_json",
            "last_error_code",
            "last_error_message",
            "last_polled_at",
            "completed_at",
            "request_payload_json",
        }
    )

    def __init__(self, path: str):
        self.path = str(Path(path).expanduser())
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            self.path,
            timeout=30,
            isolation_level=None,
            check_same_thread=False,
            factory=_AutoCloseConnection,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            yield conn
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        conn = self.connect()
        try:
            c = conn
            c.executescript("""
            CREATE TABLE IF NOT EXISTS sku_settings (
                sku_key TEXT PRIMARY KEY, title TEXT NOT NULL, product_type TEXT NOT NULL,
                product_id TEXT NOT NULL, reference_price_usd REAL NOT NULL,
                max_cost_usd REAL NOT NULL, goods_no TEXT
            );
            CREATE TABLE IF NOT EXISTS codes (
                code TEXT PRIMARY KEY, sku_key TEXT NOT NULL, channel TEXT NOT NULL,
                batch_id TEXT, goods_no TEXT, exclusive_tier TEXT, external_order_id TEXT, remark TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL, buyer_email TEXT, buyer_email_masked TEXT,
                idempotency_key TEXT, request_payload_json TEXT, upstream_order_code TEXT,
                upstream_status TEXT, cost_usd REAL, delivery_json TEXT, warranty_json TEXT,
                screenshot_path TEXT, screenshot_content_type TEXT, screenshot_size INTEGER,
                last_error_code TEXT, last_error_message TEXT, last_polled_at TEXT,
                submitted_at TEXT, completed_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS audit_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL,
                from_status TEXT, to_status TEXT NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS batches (
                batch_id TEXT PRIMARY KEY, sku_key TEXT NOT NULL, channel TEXT NOT NULL,
                goods_no TEXT, exclusive_tier TEXT, batch_label TEXT NOT NULL, count INTEGER NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS notification_keys (
                dedupe_key TEXT PRIMARY KEY, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS agiso_sku_mappings (
                mapping_id INTEGER PRIMARY KEY AUTOINCREMENT,
                num_iid TEXT NOT NULL DEFAULT '',
                sku_id TEXT NOT NULL DEFAULT '',
                outer_iid TEXT NOT NULL DEFAULT '',
                outer_sku_id TEXT NOT NULL DEFAULT '',
                sku_props_contains TEXT NOT NULL DEFAULT '',
                sku_key TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS agiso_deliveries (
                delivery_key TEXT PRIMARY KEY,
                tid TEXT NOT NULL,
                oid TEXT NOT NULL,
                seq INTEGER NOT NULL,
                num_iid TEXT NOT NULL DEFAULT '',
                sku_id TEXT NOT NULL DEFAULT '',
                sku_key TEXT NOT NULL,
                code TEXT NOT NULL UNIQUE,
                buyer_nick TEXT NOT NULL DEFAULT '',
                delivery_status TEXT NOT NULL,
                result_created INTEGER NOT NULL DEFAULT 0,
                card_sent INTEGER NOT NULL DEFAULT 0,
                ww_sent INTEGER NOT NULL DEFAULT 0,
                dummy_sent INTEGER NOT NULL DEFAULT 0,
                last_error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS agiso_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_key TEXT UNIQUE,
                source TEXT NOT NULL,
                from_platform TEXT NOT NULL DEFAULT '',
                aopic INTEGER,
                tid TEXT NOT NULL DEFAULT '',
                oid TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL,
                detail TEXT NOT NULL DEFAULT '',
                payload_summary TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS runtime_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS agents (
                agent_id TEXT PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                display_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                token_version INTEGER NOT NULL DEFAULT 1,
                tier TEXT NOT NULL DEFAULT 'silver',
                status TEXT NOT NULL DEFAULT 'active',
                balance_fen INTEGER NOT NULL DEFAULT 0 CHECK (balance_fen >= 0),
                total_recharged_fen INTEGER NOT NULL DEFAULT 0,
                total_spent_fen INTEGER NOT NULL DEFAULT 0,
                total_refunded_fen INTEGER NOT NULL DEFAULT 0,
                discount_bps INTEGER NOT NULL DEFAULT 10000,
                allow_self_refund_unused INTEGER NOT NULL DEFAULT 1,
                require_api_signature INTEGER NOT NULL DEFAULT 0,
                api_enabled INTEGER NOT NULL DEFAULT 1,
                api_key_hash TEXT UNIQUE,
                api_key_masked TEXT NOT NULL DEFAULT '',
                api_secret_enc TEXT NOT NULL DEFAULT '',
                ip_whitelist TEXT NOT NULL DEFAULT '',
                rate_limit_rpm INTEGER NOT NULL DEFAULT 120,
                contact TEXT NOT NULL DEFAULT '',
                custom_aftersales_tip TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT '',
                last_active_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS agent_wallet_ledger (
                ledger_id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_id TEXT NOT NULL,
                entry_type TEXT NOT NULL,
                delta_fen INTEGER NOT NULL,
                balance_before_fen INTEGER NOT NULL,
                balance_after_fen INTEGER NOT NULL,
                ref_no TEXT NOT NULL,
                payment_method TEXT NOT NULL DEFAULT 'manual',
                related_order_id TEXT NOT NULL DEFAULT '',
                operator TEXT NOT NULL DEFAULT 'admin',
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                UNIQUE(agent_id, ref_no)
            );
            CREATE TABLE IF NOT EXISTS agent_sku_catalog (
                sku_key TEXT PRIMARY KEY,
                default_price_fen INTEGER NOT NULL DEFAULT 0,
                suggested_retail_fen INTEGER NOT NULL DEFAULT 0,
                agent_enabled INTEGER NOT NULL DEFAULT 0,
                max_qty_per_order INTEGER NOT NULL DEFAULT 20,
                min_upstream_reserve INTEGER NOT NULL DEFAULT 2,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS agent_sku_overrides (
                agent_id TEXT NOT NULL,
                sku_key TEXT NOT NULL,
                override_price_fen INTEGER,
                override_enabled INTEGER,
                updated_at TEXT NOT NULL,
                PRIMARY KEY(agent_id, sku_key)
            );
            CREATE TABLE IF NOT EXISTS agent_orders (
                agent_order_id TEXT PRIMARY KEY,
                agent_id TEXT NOT NULL,
                sku_key TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                unit_price_fen INTEGER NOT NULL,
                total_fen INTEGER NOT NULL,
                refunded_fen INTEGER NOT NULL DEFAULT 0,
                source TEXT NOT NULL,
                external_order_id TEXT NOT NULL,
                remark TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'fulfilled',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(agent_id, source, external_order_id)
            );
            CREATE TABLE IF NOT EXISTS agent_order_items (
                agent_order_id TEXT NOT NULL,
                code TEXT NOT NULL UNIQUE,
                unit_price_fen INTEGER NOT NULL,
                refunded_at TEXT,
                PRIMARY KEY(agent_order_id, code)
            );
            CREATE TABLE IF NOT EXISTS agent_api_logs (
                log_id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_id TEXT NOT NULL DEFAULT '',
                endpoint TEXT NOT NULL,
                source TEXT NOT NULL,
                external_order_id TEXT NOT NULL DEFAULT '',
                sku_key TEXT NOT NULL DEFAULT '',
                quantity INTEGER NOT NULL DEFAULT 0,
                http_status INTEGER NOT NULL,
                ok INTEGER NOT NULL,
                error_code TEXT NOT NULL DEFAULT '',
                error_message TEXT NOT NULL DEFAULT '',
                client_ip TEXT NOT NULL DEFAULT '',
                duration_ms INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_codes_status ON codes(status);
            CREATE INDEX IF NOT EXISTS idx_codes_filter ON codes(channel, sku_key, created_at);
            CREATE INDEX IF NOT EXISTS idx_codes_submitted_at ON codes(submitted_at DESC);
            CREATE INDEX IF NOT EXISTS idx_codes_external_order ON codes(external_order_id);
            CREATE INDEX IF NOT EXISTS idx_codes_batch_id ON codes(batch_id);
            CREATE INDEX IF NOT EXISTS idx_codes_status_sku ON codes(status, sku_key);
            CREATE INDEX IF NOT EXISTS idx_codes_channel_status_created ON codes(channel, status, created_at);
            CREATE INDEX IF NOT EXISTS idx_codes_sku_created ON codes(sku_key, created_at);
            CREATE INDEX IF NOT EXISTS idx_codes_status_updated ON codes(status, updated_at);
            CREATE INDEX IF NOT EXISTS idx_codes_status_last_polled ON codes(status, last_polled_at);
            CREATE INDEX IF NOT EXISTS idx_audit_events_code_reason ON audit_events(code, reason);
            CREATE INDEX IF NOT EXISTS idx_agiso_deliveries_tid ON agiso_deliveries(tid);
            CREATE INDEX IF NOT EXISTS idx_agiso_deliveries_oid ON agiso_deliveries(oid);
            CREATE INDEX IF NOT EXISTS idx_agiso_events_created ON agiso_events(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_agiso_events_tid ON agiso_events(tid);
            CREATE INDEX IF NOT EXISTS idx_agents_status ON agents(status);
            CREATE INDEX IF NOT EXISTS idx_agent_wallet_ledger_agent_created ON agent_wallet_ledger(agent_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_agent_orders_agent_created ON agent_orders(agent_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_agent_orders_ext ON agent_orders(agent_id, external_order_id);
            CREATE INDEX IF NOT EXISTS idx_agent_order_items_order ON agent_order_items(agent_order_id);
            CREATE INDEX IF NOT EXISTS idx_agent_api_logs_created ON agent_api_logs(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_agent_api_logs_agent ON agent_api_logs(agent_id, created_at DESC);
            """)
            columns = {r["name"] for r in c.execute("PRAGMA table_info(codes)")}
            if "goods_no" not in columns:
                c.execute("ALTER TABLE codes ADD COLUMN goods_no TEXT")
            if "upstream_refund_usd" not in columns:
                c.execute("ALTER TABLE codes ADD COLUMN upstream_refund_usd REAL")
            if "upstream_refund_note" not in columns:
                c.execute("ALTER TABLE codes ADD COLUMN upstream_refund_note TEXT")
            if "dot_fulfillment_json" not in columns:
                c.execute("ALTER TABLE codes ADD COLUMN dot_fulfillment_json TEXT")
            if "exclusive_tier" not in columns:
                c.execute("ALTER TABLE codes ADD COLUMN exclusive_tier TEXT")
            batch_columns = {r["name"] for r in c.execute("PRAGMA table_info(batches)")}
            if "exclusive_tier" not in batch_columns:
                c.execute("ALTER TABLE batches ADD COLUMN exclusive_tier TEXT")
            delivery_columns = {r["name"] for r in c.execute("PRAGMA table_info(agiso_deliveries)")}
            if "result_created" not in delivery_columns:
                c.execute("ALTER TABLE agiso_deliveries ADD COLUMN result_created INTEGER NOT NULL DEFAULT 0")
            sku_columns = {r["name"] for r in c.execute("PRAGMA table_info(sku_settings)")}
            if "product_id_locked" not in sku_columns:
                c.execute("ALTER TABLE sku_settings ADD COLUMN product_id_locked INTEGER NOT NULL DEFAULT 0")
        finally:
            conn.close()

    def seed_skus(self, skus: dict[str, dict[str, Any]]) -> None:
        with self.transaction(immediate=True) as c:
            for sku_key, s in skus.items():
                c.execute("""INSERT INTO sku_settings(sku_key,title,product_type,product_id,reference_price_usd,max_cost_usd,goods_no)
                    VALUES(?,?,?,?,?,?,?) ON CONFLICT(sku_key) DO UPDATE SET title=excluded.title,product_type=excluded.product_type,
                    product_id=CASE
                        WHEN COALESCE(sku_settings.product_id_locked, 0) = 1 THEN sku_settings.product_id
                        ELSE excluded.product_id
                    END,
                    reference_price_usd=excluded.reference_price_usd,
                    goods_no=CASE
                        WHEN COALESCE(TRIM(sku_settings.goods_no), '') = '' AND COALESCE(TRIM(excluded.goods_no), '') <> ''
                        THEN excluded.goods_no
                        ELSE sku_settings.goods_no
                    END""",
                    (sku_key, s["title"], s["product_type"], s["product_id"], s["reference_price_usd"], s["max_cost_usd"], s.get("goods_no")))

    def rebind_sku(
        self,
        sku_key: str,
        product_id: str,
        max_cost_usd: Optional[float] = None,
        reason: str = "admin_upstream_rebind",
    ) -> Optional[dict[str, Any]]:
        clean_pid = str(product_id or "").strip()
        with self.transaction(immediate=True) as c:
            existing = c.execute("SELECT * FROM sku_settings WHERE sku_key=?", (sku_key,)).fetchone()
            if not existing:
                return None
            old_pid = str(existing["product_id"] or "")
            new_max = float(max_cost_usd) if max_cost_usd is not None else float(existing["max_cost_usd"])
            c.execute(
                "UPDATE sku_settings SET product_id=?, max_cost_usd=?, product_id_locked=1 WHERE sku_key=?",
                (clean_pid, new_max, sku_key),
            )
            c.execute(
                "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
                (f"SKU:{sku_key}", old_pid, clean_pid, f"{reason}:max_cost={new_max}", now_iso()),
            )
            updated = c.execute("SELECT * FROM sku_settings WHERE sku_key=?", (sku_key,)).fetchone()
            return {
                "sku_key": sku_key,
                "old_product_id": old_pid,
                "new_product_id": clean_pid,
                "max_cost_usd": float(updated["max_cost_usd"]),
            }

    def seed_agent_catalog(
        self,
        skus: dict[str, dict[str, Any]],
        default_catalog: dict[str, dict[str, int]],
    ) -> None:
        timestamp = now_iso()
        with self.transaction(immediate=True) as conn:
            for sku_key in skus:
                preset = default_catalog.get(sku_key) or {}
                conn.execute(
                    """INSERT OR IGNORE INTO agent_sku_catalog(
                        sku_key, default_price_fen, suggested_retail_fen,
                        agent_enabled, max_qty_per_order, min_upstream_reserve, updated_at
                    ) VALUES(?,?,?,?,?,?,?)""",
                    (
                        sku_key,
                        int(preset.get("default_price_fen", 0)),
                        int(preset.get("suggested_retail_fen", 0)),
                        int(preset.get("agent_enabled", 0)),
                        int(preset.get("max_qty_per_order", 20)),
                        int(preset.get("min_upstream_reserve", 2)),
                        timestamp,
                    ),
                )

    def get_sku(self, sku_key: str) -> Optional[dict[str, Any]]:
        with closing(self.connect()) as c:
            row = c.execute("SELECT * FROM sku_settings WHERE sku_key=?", (sku_key,)).fetchone()
            return dict(row) if row else None

    def get_all_skus(self) -> dict[str, dict[str, Any]]:
        with closing(self.connect()) as c:
            rows = c.execute("SELECT * FROM sku_settings").fetchall()
            return {r["sku_key"]: dict(r) for r in rows}

    def get_code(self, code: str) -> Optional[dict[str, Any]]:
        with closing(self.connect()) as c:
            row = c.execute("SELECT * FROM codes WHERE code=?", (code,)).fetchone()
            return dict(row) if row else None

    def insert_code(self, row: dict[str, Any]) -> None:
        columns = ",".join(row)
        marks = ",".join("?" for _ in row)
        with self.transaction(immediate=True) as c:
            c.execute(f"INSERT INTO codes({columns}) VALUES({marks})", tuple(row.values()))
            c.execute("INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)", (row["code"], None, row["status"], "issued", row["created_at"]))

    def claim_for_purchase(
        self, code: str, payload: dict[str, Any], buyer_email: Optional[str], masked: Optional[str],
        *, verified_trade_no: str = "", marketplace_unavailable: bool = False, verification_revision: int = 0,
    ) -> tuple[str, Optional[dict[str, Any]]]:
        with self.transaction(immediate=True) as c:
            row = c.execute("SELECT * FROM codes WHERE code=?", (code,)).fetchone()
            if not row:
                return "missing", None
            current = dict(row)
            if current["status"] != "unused":
                return "busy", current
            if current["upstream_order_code"] or self._was_consumed(c, code, current["last_error_code"]):
                return "spent", current
            if current["channel"] == "taobao" and self._has_active_agiso_refund(c, current):
                return "ineligible", current
            existing = (current["external_order_id"] or "").strip()
            if current["channel"] == "16688":
                if verified_trade_no and existing and existing != verified_trade_no:
                    return "ineligible", current
                if self._16688_sale_rejected(c, code, verification_revision if verified_trade_no else 0):
                    return "ineligible", current
                if not verified_trade_no and c.execute(
                    """SELECT 1 FROM audit_events WHERE code=? AND reason='issued_16688_import_uncertain'
                       AND NOT EXISTS (SELECT 1 FROM audit_events WHERE code=?
                           AND reason IN ('channel16688_sold_sync', 'channel16688_order_verified')) LIMIT 1""",
                    (code, code),
                ).fetchone():
                    return "unconfirmed_stock", current
            key = "plan2-" + secrets.token_urlsafe(18)
            t = now_iso()
            c.execute("""UPDATE codes SET status='purchasing', buyer_email=?, buyer_email_masked=?, idempotency_key=?,
                request_payload_json=?, submitted_at=?, updated_at=?, external_order_id=?,
                last_error_code=NULL,last_error_message=NULL WHERE code=?""",
                (buyer_email, masked, key, json.dumps(payload, ensure_ascii=False), t, t, verified_trade_no or current["external_order_id"], code))
            c.execute("INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)", (code, "unused", "purchasing", "redeem_claimed", t))
            evidence = "channel16688_order_verified" if verified_trade_no else "16688_openapi_unavailable_code_purchase" if marketplace_unavailable else ""
            if evidence:
                c.execute(
                    "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
                    (code, "purchasing", "purchasing", evidence, t),
                )
            current = dict(c.execute("SELECT * FROM codes WHERE code=?", (code,)).fetchone())
            return "claimed", current

    @staticmethod
    def _was_consumed(c: sqlite3.Connection, code: str, last_error: Optional[str], *, retry_key: str = "") -> bool:
        # Disputes apply to the code forever. Accepted orders apply to their own
        # request only when recovering a replacement with its exact existing key.
        if Ledger._is_disputed_16688(c, code, last_error):
            return True
        start = 0
        if retry_key.startswith((f"redeem:{code}:reorder:", f"redeem:{code}:canboso:")):
            start = c.execute(
                """SELECT COALESCE(MAX(event_id), 0) FROM audit_events
                   WHERE code=? AND to_status='purchasing' AND
                   (reason GLOB 'admin_reorder*' OR reason GLOB 'admin_switch_dot_to_canboso*')""",
                (code,),
            ).fetchone()[0]
        if c.execute(
            """SELECT 1 FROM audit_events WHERE code=? AND event_id>? AND reason IN (
               'shared_order_accepted','exclusive_order_accepted','exclusive_delivered',
               'exclusive_fulfillment_completed','exclusive_auto_warranty_submitted','canboso_purchase_cancelled')
               LIMIT 1""",
            (code, start),
        ).fetchone() is not None:
            return True
        reset_row = c.execute(
            """SELECT COALESCE(MAX(event_id), 0) AS max_id
               FROM audit_events
               WHERE code=? AND to_status='unused' AND reason LIKE 'admin_reset_unused%'""",
            (code,),
        ).fetchone()
        reset_id = int(reset_row["max_id"]) if reset_row and reset_row["max_id"] is not None else 0
        return (
            c.execute(
                "SELECT 1 FROM audit_events WHERE code=? AND reason IN ('dot_email_dispatched', 'admin_dot_dispatched') AND event_id>? LIMIT 1",
                (code, max(reset_id, start)),
            ).fetchone()
            is not None
        )

    def update_request_payload(self, code: str, payload: dict[str, Any]) -> bool:
        with self.transaction(immediate=True) as c:
            cur = c.execute(
                "UPDATE codes SET request_payload_json=?, updated_at=? WHERE code=? AND status='purchasing'",
                (json.dumps(payload, ensure_ascii=False), now_iso(), code),
            )
            return cur.rowcount == 1

    @staticmethod
    def _is_disputed_16688(c: sqlite3.Connection, code: str, last_error: Optional[str]) -> bool:
        return last_error == "CHANNEL16688_RECIPIENT_DISPUTED" or c.execute(
            """SELECT 1 FROM audit_events WHERE code=? AND reason IN (
               '16688_recipient_disputed','16688_platform_resold_redeemed_code',
               '16688_consumed_unsold_stock') LIMIT 1""",
            (code,),
        ).fetchone() is not None

    def is_disputed_16688_code(self, code: str, last_error: Optional[str] = None) -> bool:
        with closing(self.connect()) as c:
            return self._is_disputed_16688(c, code, last_error)

    def list_disputed_16688_codes(self, codes: list[str]) -> set[str]:
        if not codes:
            return set()
        marks = ",".join("?" for _ in codes)
        with closing(self.connect()) as c:
            rows = c.execute(
                f"""SELECT DISTINCT code FROM audit_events
                    WHERE code IN ({marks}) AND reason IN (
                        '16688_recipient_disputed','16688_platform_resold_redeemed_code',
                        '16688_consumed_unsold_stock'
                    )""",
                tuple(codes),
            ).fetchall()
            return {r["code"] for r in rows}

    def revoke_code(
        self,
        code: str,
        reason: str,
        *,
        force: bool = False,
        cancelled_statuses: tuple[str, ...] = ("cancelled", "canceled", "refunded"),
    ) -> str:
        allowed = ("unused", "validating", "waiting_fulfillment", "delivered_pending_warranty", "needs_manual_review", "revoked")
        with self.transaction(immediate=True) as c:
            row = c.execute(
                "SELECT status, channel, upstream_order_code, upstream_status FROM codes WHERE code=?",
                (code,),
            ).fetchone()
            if not row:
                return "CODE_NOT_FOUND"
            old = row["status"]
            if old == "completed":
                return "CANNOT_REVOKE_COMPLETED"
            if old not in allowed:
                return "CONCURRENT_IN_PROGRESS"
            is_agent_unused = str(row["channel"] or "").strip().lower() == "agent" and old == "unused"
            if is_agent_unused and not force:
                return "AGENT_UNUSED_USE_REFUND"
            has_active_upstream = (
                bool(row["upstream_order_code"])
                and str(row["upstream_status"] or "").strip().lower() not in cancelled_statuses
            )
            if has_active_upstream and not force:
                return "UPSTREAM_ORDER_ACTIVE"
            revoke_reason = f"{reason} [force]" if ((has_active_upstream or is_agent_unused) and force) else reason
            t = now_iso()
            c.execute(
                "UPDATE codes SET status='revoked', last_error_code='REVOKED', updated_at=? WHERE code=?",
                (t, code),
            )
            c.execute(
                "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
                (code, old, "revoked", revoke_reason, t),
            )
            return "OK"

    def get_agent_aftersales_tip_by_code(self, code: str) -> str:
        with closing(self.connect()) as conn:
            row = conn.execute(
                """SELECT a.custom_aftersales_tip
                   FROM agent_order_items i
                   JOIN agent_orders o ON o.agent_order_id = i.agent_order_id
                   JOIN agents a ON a.agent_id = o.agent_id
                   WHERE i.code = ?
                   LIMIT 1""",
                (code,),
            ).fetchone()
        if not row:
            return ""
        return str(row["custom_aftersales_tip"] or "").strip()

    def reclaim_channel16688_codes(
        self,
        codes: list[str],
        reason: str,
        *,
        goods_no: Optional[str] = None,
    ) -> dict[str, Any]:
        target_goods = (goods_no or "").strip() or None
        clean_reason = (reason or "").strip() or "16688智能收卡同步作废"
        deduped: list[str] = []
        seen: set[str] = set()
        for raw in codes:
            normalized = str(raw or "").strip()
            if normalized and normalized not in seen:
                seen.add(normalized)
                deduped.append(normalized)

        revoked_tails: list[str] = []
        already_revoked_tails: list[str] = []
        skipped: list[dict[str, str]] = []

        with self.transaction(immediate=True) as c:
            t = now_iso()
            for code in deduped:
                tail = code[-4:] if len(code) >= 4 else code
                row = c.execute(
                    """SELECT code, sku_key, channel, goods_no, status, external_order_id,
                              upstream_order_code, last_error_code
                       FROM codes WHERE code=?""",
                    (code,),
                ).fetchone()
                if not row:
                    skipped.append({"code_tail": tail, "reason": "CODE_NOT_FOUND"})
                    continue
                if row["channel"] != "16688":
                    skipped.append({"code_tail": tail, "reason": "NON_16688_CHANNEL"})
                    continue
                if target_goods and (row["goods_no"] or "").strip() != target_goods:
                    skipped.append({"code_tail": tail, "reason": "GOODS_NO_MISMATCH"})
                    continue
                if row["status"] == "revoked":
                    already_revoked_tails.append(tail)
                    continue
                if row["status"] != "unused":
                    skipped.append({"code_tail": tail, "reason": f"STATUS_{str(row['status']).upper()}"})
                    continue
                if (row["external_order_id"] or "").strip():
                    skipped.append({"code_tail": tail, "reason": "EXTERNAL_ORDER_BOUND"})
                    continue
                if (row["upstream_order_code"] or "").strip() or self._was_consumed(c, code, row["last_error_code"]):
                    skipped.append({"code_tail": tail, "reason": "UPSTREAM_OR_CONSUMED"})
                    continue
                c.execute(
                    "UPDATE codes SET status='revoked', last_error_code='REVOKED', updated_at=? WHERE code=?",
                    (t, code),
                )
                c.execute(
                    "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
                    (code, "unused", "revoked", clean_reason, t),
                )
                revoked_tails.append(tail)

        return {
            "requested_count": len(deduped),
            "revoked_count": len(revoked_tails),
            "already_revoked_count": len(already_revoked_tails),
            "skipped_count": len(skipped),
            "revoked_tails": revoked_tails,
            "already_revoked_tails": already_revoked_tails,
            "skipped": skipped,
        }

    @staticmethod
    def _extract_agiso_refund_id(payload_summary: Optional[str]) -> str:
        try:
            payload = json.loads(payload_summary or "{}")
            return str(payload.get("RefundId") or "").strip() if isinstance(payload, dict) else ""
        except (TypeError, ValueError):
            return ""

    def _has_active_agiso_refund(self, conn: sqlite3.Connection, row: dict[str, Any]) -> bool:
        code = row["code"]
        delivery = conn.execute(
            "SELECT tid, oid, delivery_status FROM agiso_deliveries WHERE code=? LIMIT 1",
            (code,),
        ).fetchone()
        if delivery is not None:
            if delivery["delivery_status"] == "revoked":
                return True
            tid = (delivery["tid"] or "").strip()
            oid = (delivery["oid"] or "").strip()
        else:
            tid = (row.get("external_order_id") or "").strip()
            oid = ""
        return bool(self._active_agiso_refunds(conn, tid, oid))

    def purchase_blocked_by_refund(self, row: dict[str, Any]) -> bool:
        with closing(self.connect()) as conn:
            return row.get("channel") == "taobao" and self._has_active_agiso_refund(conn, row)

    @staticmethod
    def _is_switched_from_dot_tombstone(row: dict[str, Any]) -> bool:
        raw_dot = (row.get("dot_fulfillment_json") or "").strip()
        if not raw_dot:
            return False
        try:
            state = json.loads(raw_dot)
        except (TypeError, ValueError):
            return False
        return (
            isinstance(state, dict)
            and state.get("provider") == "canboso"
            and bool(state.get("switched_from_dot"))
        )

    @staticmethod
    def _is_dot_zero_cost_reset_candidate(row: dict[str, Any]) -> bool:
        raw_dot = (row.get("dot_fulfillment_json") or "").strip()
        if not raw_dot:
            return False
        try:
            state = json.loads(raw_dot)
        except (TypeError, ValueError):
            return False
        if not isinstance(state, dict) or state.get("provider") != "dot_email":
            return False
        stage = str(state.get("stage") or "").strip().lower()
        last_reply_status = str(state.get("last_reply_status") or "").strip().lower()
        return (
            row.get("status") == "needs_manual_review"
            and not row.get("upstream_order_code")
            and not row.get("upstream_status")
            and row.get("cost_usd") is None
            and not row.get("delivery_json")
            and not row.get("warranty_json")
            and not row.get("completed_at")
            and stage not in DOT_PAID_OR_ORDERED_STAGES
            and stage != "dispatching"
            and last_reply_status not in DOT_PAID_OR_ORDERED_STAGES
            and not bool(state.get("ordered_seen"))
            and not bool(state.get("pm_sent"))
            and not state.get("api_last_status")
            and (row.get("last_error_code") or "") in DOT_ZERO_COST_RESETTABLE_ERROR_CODES
        )

    @classmethod
    def _is_reset_candidate_row(
        cls,
        row: dict[str, Any],
        *,
        allowed_error_codes: tuple[str, ...] = RESETTABLE_ERROR_CODES,
        allow_dot_zero_cost: bool = False,
    ) -> bool:
        if allow_dot_zero_cost and cls._is_dot_zero_cost_reset_candidate(row):
            return True
        return (
            row.get("status") == "needs_manual_review"
            and not row.get("upstream_order_code")
            and not row.get("upstream_status")
            and row.get("cost_usd") is None
            and not row.get("delivery_json")
            and not row.get("warranty_json")
            and not row.get("completed_at")
            and (not row.get("dot_fulfillment_json") or cls._is_switched_from_dot_tombstone(row))
            and (row.get("last_error_code") or "") in allowed_error_codes
        )

    def _reset_unused_block_reason(
        self,
        conn: sqlite3.Connection,
        row: dict[str, Any],
        *,
        allowed_error_codes: tuple[str, ...] = RESETTABLE_ERROR_CODES,
        allowed_preflight_reasons: tuple[str, ...] = RESETTABLE_PREFLIGHT_REASONS,
        allow_dot_zero_cost: bool = False,
    ) -> str:
        code = row["code"]
        if row.get("status") == "purchasing":
            return "CONCURRENT_IN_PROGRESS"
        if row.get("upstream_order_code"):
            return "UPSTREAM_ORDER_EXISTS"
        if allow_dot_zero_cost and self._is_dot_zero_cost_reset_candidate(row):
            if row.get("channel") == "16688" and self._16688_sale_rejected(conn, code, 0):
                return "RESET_NOT_AVAILABLE"
            if self._is_disputed_16688(conn, code, row.get("last_error_code")):
                return "RESET_NOT_AVAILABLE"
            if self._has_active_agiso_refund(conn, row):
                return "RESET_NOT_AVAILABLE"
            marks = ",".join("?" for _ in DOT_IRREVERSIBLE_AUDIT_REASONS)
            has_paid_or_delivered = conn.execute(
                f"""SELECT 1 FROM audit_events WHERE code=? AND (
                    to_status IN ('delivered_pending_warranty', 'completed')
                    OR reason IN ({marks})
                ) LIMIT 1""",
                (code, *DOT_IRREVERSIBLE_AUDIT_REASONS),
            ).fetchone()
            if has_paid_or_delivered is not None:
                return "RESET_NOT_AVAILABLE"
            return ""
        if not self._is_reset_candidate_row(row, allowed_error_codes=allowed_error_codes):
            return "RESET_NOT_AVAILABLE"
        if self._was_consumed(conn, code, row.get("last_error_code")):
            return "RESET_NOT_AVAILABLE"
        if row.get("channel") == "16688" and self._16688_sale_rejected(conn, code, 0):
            return "RESET_NOT_AVAILABLE"
        if self._has_active_agiso_refund(conn, row):
            return "RESET_NOT_AVAILABLE"
        if self._is_switched_from_dot_tombstone(row):
            if self._is_disputed_16688(conn, code, row.get("last_error_code")):
                return "RESET_NOT_AVAILABLE"
            irreversible_marks = ",".join("?" for _ in DOT_IRREVERSIBLE_AUDIT_REASONS)
            has_irreversible = conn.execute(
                f"""SELECT 1 FROM audit_events WHERE code=? AND (
                    to_status IN ('delivered_pending_warranty', 'completed')
                    OR reason IN ({irreversible_marks})
                ) LIMIT 1""",
                (code, *DOT_IRREVERSIBLE_AUDIT_REASONS),
            ).fetchone()
            if has_irreversible is not None:
                return "RESET_NOT_AVAILABLE"
            switch_event = conn.execute(
                """SELECT event_id FROM audit_events
                   WHERE code=? AND reason LIKE 'admin_switch_dot_to_canboso%'
                   ORDER BY event_id DESC LIMIT 1""",
                (code,),
            ).fetchone()
            if not switch_event:
                return "RESET_NOT_AVAILABLE"
            blocked_marks = ",".join("?" for _ in PURCHASE_ATTEMPT_AUDIT_REASONS)
            has_post_switch_attempt = conn.execute(
                f"""SELECT 1 FROM audit_events WHERE code=? AND event_id > ? AND (
                    to_status IN ('waiting_fulfillment', 'delivered_pending_warranty', 'completed')
                    OR (from_status='needs_manual_review' AND to_status='purchasing')
                    OR reason IN ({blocked_marks})
                ) LIMIT 1""",
                (code, int(switch_event["event_id"]), *PURCHASE_ATTEMPT_AUDIT_REASONS),
            ).fetchone()
            if has_post_switch_attempt is not None:
                return "RESET_NOT_AVAILABLE"
        elif self._has_purchase_attempt(conn, code):
            return "RESET_NOT_AVAILABLE"
        latest_review = conn.execute(
            """SELECT reason FROM audit_events
               WHERE code=? AND from_status='purchasing' AND to_status='needs_manual_review'
               ORDER BY event_id DESC LIMIT 1""",
            (code,),
        ).fetchone()
        if not latest_review or latest_review["reason"] not in allowed_preflight_reasons:
            return "RESET_NOT_AVAILABLE"
        return ""

    def _has_purchase_attempt(self, conn: sqlite3.Connection, code: str) -> bool:
        blocked_marks = ",".join("?" for _ in PURCHASE_ATTEMPT_AUDIT_REASONS)
        has_purchase_attempt = conn.execute(
            f"""SELECT 1 FROM audit_events WHERE code=? AND (
                to_status IN ('waiting_fulfillment', 'delivered_pending_warranty', 'completed')
                OR (from_status='needs_manual_review' AND to_status='purchasing')
                OR reason IN ({blocked_marks})
            ) LIMIT 1""",
            (code, *PURCHASE_ATTEMPT_AUDIT_REASONS),
        ).fetchone()
        return has_purchase_attempt is not None

    def has_purchase_attempt(self, code: str) -> bool:
        with closing(self.connect()) as conn:
            return self._has_purchase_attempt(conn, code)

    def list_preflight_recovery_candidates(self, *, max_attempts: int, backoff_seconds: tuple[int, ...], limit: int = 100) -> list[dict[str, Any]]:
        if max_attempts <= 0 or not backoff_seconds:
            return []
        now = datetime.now(timezone.utc).astimezone()
        with closing(self.connect()) as conn:
            rows = conn.execute(
                """SELECT c.*, COUNT(a.event_id) AS retry_count
                   FROM codes c LEFT JOIN audit_events a
                     ON a.code=c.code AND a.reason LIKE 'preflight_auto_retry_started:%'
                   WHERE c.status='needs_manual_review' AND c.last_error_code=?
                     AND TRIM(COALESCE(c.idempotency_key,''))<>''
                     AND json_valid(c.request_payload_json)=1 AND json_type(c.request_payload_json)='object'
                     AND COALESCE(TRIM(c.upstream_order_code),'')='' AND COALESCE(TRIM(c.upstream_status),'')=''
                     AND c.cost_usd IS NULL AND c.delivery_json IS NULL AND c.warranty_json IS NULL AND c.completed_at IS NULL
                   GROUP BY c.code ORDER BY c.updated_at ASC, c.code ASC LIMIT ?""",
                (PREFLIGHT_AUTO_RECOVERY_ERROR, max(1, int(limit))),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            attempts = int(item.get("retry_count") or 0)
            if attempts >= max_attempts:
                result.append(item)
                continue
            try:
                updated = datetime.fromisoformat(str(item.get("updated_at") or ""))
                if updated.tzinfo is None:
                    updated = updated.replace(tzinfo=now.tzinfo)
                elapsed = (now - updated.astimezone(now.tzinfo)).total_seconds()
            except ValueError:
                elapsed = float("inf")
            if elapsed >= backoff_seconds[min(attempts, len(backoff_seconds) - 1)]:
                result.append(item)
        return result

    def claim_preflight_auto_retry(self, code: str, *, max_attempts: int, backoff_seconds: tuple[int, ...]) -> int | str | None:
        with self.transaction(immediate=True) as conn:
            row = conn.execute(
                """SELECT * FROM codes WHERE code=? AND status='needs_manual_review' AND last_error_code=?
                   AND TRIM(COALESCE(idempotency_key,''))<>'' AND json_valid(request_payload_json)=1
                   AND json_type(request_payload_json)='object' AND COALESCE(TRIM(upstream_order_code),'')=''
                   AND COALESCE(TRIM(upstream_status),'')='' AND cost_usd IS NULL AND delivery_json IS NULL
                   AND warranty_json IS NULL AND completed_at IS NULL""",
                (code, PREFLIGHT_AUTO_RECOVERY_ERROR),
            ).fetchone()
            if not row:
                return None
            count = conn.execute(
                "SELECT COUNT(*) FROM audit_events WHERE code=? AND reason LIKE 'preflight_auto_retry_started:%'",
                (code,),
            ).fetchone()[0]
            attempts = int(count or 0)
            if attempts >= max_attempts:
                return "exhausted"
            try:
                updated = datetime.fromisoformat(str(row["updated_at"] or ""))
                if updated.tzinfo is None:
                    updated = updated.replace(tzinfo=timezone.utc)
                elapsed = (datetime.now(timezone.utc).astimezone() - updated.astimezone()).total_seconds()
            except ValueError:
                elapsed = float("inf")
            if elapsed < backoff_seconds[min(attempts, len(backoff_seconds) - 1)]:
                return None
            attempt = attempts + 1
            conn.execute(
                "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
                (code, "needs_manual_review", "needs_manual_review", f"preflight_auto_retry_started:{attempt}", now_iso()),
            )
            return attempt

    def mark_preflight_retry_exhausted(self, code: str) -> bool:
        with self.transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT 1 FROM codes WHERE code=? AND status='needs_manual_review' AND last_error_code=?",
                (code, PREFLIGHT_AUTO_RECOVERY_ERROR),
            ).fetchone()
            if not row:
                return False
            timestamp = now_iso()
            conn.execute(
                "UPDATE codes SET last_error_code='UPSTREAM_PREFLIGHT_RETRY_EXHAUSTED', last_error_message=?, updated_at=? WHERE code=?",
                ("上游连续多次预检失败，已停止自动恢复并转人工处理", timestamp, code),
            )
            conn.execute(
                "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
                (code, "needs_manual_review", "needs_manual_review", "preflight_auto_retry_exhausted", timestamp),
            )
            return True

    @staticmethod
    def _unconfirmed_purchases(conn: sqlite3.Connection, codes: list[str]) -> set[str]:
        # A later failed preflight can overwrite last_error_code without resolving a prior charge.
        if not codes:
            return set()
        marks = ",".join("?" for _ in codes)
        reasons = ",".join("?" for _ in UNCONFIRMED_PURCHASE_REASONS)
        return {row["code"] for row in conn.execute(
            f"""SELECT DISTINCT code FROM audit_events
                WHERE code IN ({marks}) AND reason IN ({reasons})""",
            (*codes, *UNCONFIRMED_PURCHASE_REASONS),
        )}

    def unconfirmed_purchases(self, codes: list[str]) -> set[str]:
        with closing(self.connect()) as conn:
            return self._unconfirmed_purchases(conn, codes)

    def can_reset_to_unused(self, row: dict[str, Any]) -> bool:
        if not self._is_reset_candidate_row(row, allow_dot_zero_cost=True):
            return False
        with closing(self.connect()) as conn:
            return self._reset_unused_block_reason(conn, row, allow_dot_zero_cost=True) == ""

    def can_auto_recover_low_balance_code(self, code: str) -> bool:
        with closing(self.connect()) as conn:
            row_obj = conn.execute("SELECT * FROM codes WHERE code=?", (code,)).fetchone()
            if not row_obj:
                return False
            return (
                self._reset_unused_block_reason(
                    conn,
                    dict(row_obj),
                    allowed_error_codes=("LOW_BALANCE",),
                    allowed_preflight_reasons=("LOW_BALANCE",),
                )
                == ""
            )

    def list_resettable_codes(self, rows: list[dict[str, Any]]) -> set[str]:
        candidates = [row for row in rows if self._is_reset_candidate_row(row, allow_dot_zero_cost=True)]
        if not candidates:
            return set()
        with closing(self.connect()) as conn:
            return {
                row["code"]
                for row in candidates
                if self._reset_unused_block_reason(conn, row, allow_dot_zero_cost=True) == ""
            }

    def list_auto_recoverable_low_balance_codes(self, limit: int = 200) -> list[dict[str, Any]]:
        with closing(self.connect()) as conn:
            rows = [
                dict(row)
                for row in conn.execute(
                    """SELECT * FROM codes
                       WHERE status='needs_manual_review'
                         AND last_error_code='LOW_BALANCE'
                         AND upstream_order_code IS NULL
                         AND upstream_status IS NULL
                         AND cost_usd IS NULL
                         AND delivery_json IS NULL
                         AND warranty_json IS NULL
                         AND completed_at IS NULL
                       ORDER BY
                         CASE WHEN submitted_at IS NOT NULL AND TRIM(submitted_at) <> '' THEN 0 ELSE 1 END ASC,
                         submitted_at ASC, created_at ASC, code ASC""",
                ).fetchall()
            ]
            eligible: list[dict[str, Any]] = []
            for row in rows:
                if self._reset_unused_block_reason(
                    conn,
                    row,
                    allowed_error_codes=("LOW_BALANCE",),
                    allowed_preflight_reasons=("LOW_BALANCE",),
                ) == "":
                    eligible.append(row)
                    if len(eligible) >= limit:
                        break
            return eligible

    def _perform_reset_to_unused(
        self,
        code: str,
        note: str = "",
        *,
        audit_prefix: str = "admin_reset_unused",
        allowed_error_codes: tuple[str, ...] = RESETTABLE_ERROR_CODES,
        allowed_preflight_reasons: tuple[str, ...] = RESETTABLE_PREFLIGHT_REASONS,
        allow_dot_zero_cost: bool = False,
    ) -> str:
        with self.transaction(immediate=True) as conn:
            row_obj = conn.execute("SELECT * FROM codes WHERE code=?", (code,)).fetchone()
            if not row_obj:
                return "CODE_NOT_FOUND"
            row = dict(row_obj)
            block_reason = self._reset_unused_block_reason(
                conn,
                row,
                allowed_error_codes=allowed_error_codes,
                allowed_preflight_reasons=allowed_preflight_reasons,
                allow_dot_zero_cost=allow_dot_zero_cost,
            )
            if block_reason:
                return block_reason
            timestamp = now_iso()
            clean_note = note.strip()[:200]
            audit_reason = f"{audit_prefix}:{clean_note}" if clean_note else audit_prefix
            preserve_tombstone = self._is_switched_from_dot_tombstone(row)
            conn.execute(
                """UPDATE codes SET status='unused', buyer_email=NULL, buyer_email_masked=NULL,
                   idempotency_key=NULL, request_payload_json=NULL,
                   dot_fulfillment_json=CASE WHEN ? THEN dot_fulfillment_json ELSE NULL END,
                   last_error_code=NULL, last_error_message=NULL, last_polled_at=NULL,
                   submitted_at=NULL, updated_at=? WHERE code=?""",
                (1 if preserve_tombstone else 0, timestamp, code),
            )
            conn.execute(
                "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
                (code, "needs_manual_review", "unused", audit_reason, timestamp),
            )
            alert_prefix = f"alert:{code}:"
            conn.execute(
                "DELETE FROM notification_keys WHERE substr(dedupe_key, 1, ?) = ?",
                (len(alert_prefix), alert_prefix),
            )
            return "OK"

    def reset_code_to_unused(self, code: str, note: str = "") -> str:
        return self._perform_reset_to_unused(
            code,
            note,
            audit_prefix="admin_reset_unused",
            allowed_error_codes=RESETTABLE_ERROR_CODES,
            allowed_preflight_reasons=RESETTABLE_PREFLIGHT_REASONS,
            allow_dot_zero_cost=True,
        )

    def auto_reset_low_balance_code(self, code: str, note: str = "") -> str:
        return self._perform_reset_to_unused(
            code,
            note,
            audit_prefix="auto_reset_low_balance",
            allowed_error_codes=("LOW_BALANCE",),
            allowed_preflight_reasons=("LOW_BALANCE",),
        )

    def transition(
        self, code: str, to_status: str, reason: str, updates: Optional[dict[str, Any]] = None,
        allowed: Optional[tuple[str, ...]] = None, *, expected_upstream_order_code: Optional[str] = None,
    ) -> bool:
        updates = updates or {}
        with self.transaction(immediate=True) as c:
            row = c.execute("SELECT status, upstream_order_code FROM codes WHERE code=?", (code,)).fetchone()
            if not row or (allowed and row["status"] not in allowed):
                return False
            if expected_upstream_order_code is not None and (row["upstream_order_code"] or "") != expected_upstream_order_code:
                return False
            old = row["status"]
            values = {"status": to_status, "updated_at": now_iso(), **updates}
            set_sql = ",".join(f"{k}=?" for k in values)
            c.execute(f"UPDATE codes SET {set_sql} WHERE code=?", tuple(values.values()) + (code,))
            c.execute("INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)", (code, old, to_status, reason, values["updated_at"]))
            return True

    def touch_poll(
        self, code: str, updates: dict[str, Any], allowed: tuple[str, ...] = ("waiting_fulfillment",),
        *, expected_upstream_order_code: Optional[str] = None,
    ) -> bool:
        with self.transaction(immediate=True) as c:
            row = c.execute("SELECT status, upstream_order_code FROM codes WHERE code=?", (code,)).fetchone()
            if not row or (allowed and row["status"] not in allowed):
                return False
            if expected_upstream_order_code is not None and (row["upstream_order_code"] or "") != expected_upstream_order_code:
                return False
            values = {"updated_at": now_iso(), **updates}
            set_sql = ",".join(f"{k}=?" for k in values)
            c.execute(f"UPDATE codes SET {set_sql} WHERE code=?", tuple(values.values()) + (code,))
            return True

    def list_stuck_purchasing(self, cutoff_iso: str) -> list[dict[str, Any]]:
        with closing(self.connect()) as c:
            rows = c.execute(
                "SELECT * FROM codes WHERE status='purchasing' AND julianday(updated_at) < julianday(?) ORDER BY updated_at ASC",
                (cutoff_iso,),
            ).fetchall()
            return [dict(r) for r in rows]

    def record_upstream_refund(self, code: str, refund_usd: float, note: str = "") -> bool:
        with self.transaction(immediate=True) as c:
            row = c.execute("SELECT status, upstream_order_code FROM codes WHERE code=?", (code,)).fetchone()
            if not row or not row["upstream_order_code"]:
                return False
            t = now_iso()
            clean_note = note.strip()[:300]
            c.execute(
                "UPDATE codes SET upstream_refund_usd=?, upstream_refund_note=?, updated_at=? WHERE code=?",
                (refund_usd, clean_note or None, t, code),
            )
            reason = f"upstream_refund_recorded:{refund_usd:.4f}"
            if clean_note:
                reason += f":{clean_note[:160]}"
            c.execute(
                "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
                (code, row["status"], row["status"], reason, t),
            )
            return True

    def audit(self, code: str) -> list[dict[str, Any]]:
        with closing(self.connect()) as c:
            return [dict(r) for r in c.execute("SELECT * FROM audit_events WHERE code=? ORDER BY event_id", (code,))]

    def claim_purchase_retry(
        self, code: str, idempotency_key: str, reason: str, trade_no: str = "", *, live_verified: bool = False,
        verification_revision: int = 0,
        force_new_order: bool = False,
        new_idempotency_key: Optional[str] = None,
        new_payload_json: Optional[str] = None,
        new_buyer_email: Optional[str] = None,
        new_buyer_email_masked: Optional[str] = None,
        cancelled_statuses: tuple[str, ...] = ("cancelled", "canceled", "refunded"),
        allow_switch_from_dot: bool = False,
    ) -> str:
        with self.transaction(immediate=True) as c:
            row = c.execute(
                """SELECT code, status, channel, upstream_order_code, upstream_status, idempotency_key, request_payload_json,
                   external_order_id, last_error_code, dot_fulfillment_json FROM codes WHERE code=?""",
                (code,),
            ).fetchone()
            allowed_statuses = ("needs_manual_review", "waiting_fulfillment") if allow_switch_from_dot else ("needs_manual_review",)
            if not row or row["status"] not in allowed_statuses:
                return "RETRY_NOT_AVAILABLE"
            if row["channel"] == "taobao" and self._has_active_agiso_refund(c, dict(row)):
                return "ORDER_NOT_ELIGIBLE"
            raw_dot = (row["dot_fulfillment_json"] or "").strip()
            dot_state: dict[str, Any] = {}
            if raw_dot:
                try:
                    loaded_dot = json.loads(raw_dot)
                    if isinstance(loaded_dot, dict):
                        dot_state = loaded_dot
                except (TypeError, ValueError):
                    dot_state = {}
            is_dot_provider = dot_state.get("provider") == "dot_email"
            if is_dot_provider and not allow_switch_from_dot:
                return "RETRY_NOT_AVAILABLE"
            if allow_switch_from_dot:
                if not is_dot_provider:
                    return "RETRY_NOT_AVAILABLE"
                dot_stage = str(dot_state.get("stage") or "").strip().lower()
                if (
                    str(row["upstream_order_code"] or "").strip()
                    or bool(dot_state.get("ordered_seen"))
                    or dot_stage in DOT_PAID_OR_ORDERED_STAGES
                ):
                    return "UPSTREAM_ORDER_ACTIVE"
            if force_new_order:
                if (row["idempotency_key"] or "") != idempotency_key and not allow_switch_from_dot:
                    return "RETRY_NOT_AVAILABLE"
                if self._is_disputed_16688(c, code, row["last_error_code"]):
                    return "RETRY_NOT_AVAILABLE"
                if row["upstream_order_code"]:
                    upstream_state = str(row["upstream_status"] or "").strip().lower()
                    if upstream_state not in cancelled_statuses:
                        return "UPSTREAM_ORDER_ACTIVE"
                elif not allow_switch_from_dot and (
                    self._unconfirmed_purchases(c, [code])
                    or row["last_error_code"] in ("UPSTREAM_TIMEOUT", "PURCHASING_STUCK_RECOVERY", "CANBOSO_PURCHASE_UNCONFIRMED")
                ):
                    return "RETRY_NOT_AVAILABLE"
                if not new_idempotency_key or not new_payload_json:
                    return "RETRY_NOT_AVAILABLE"
            else:
                if (row["upstream_order_code"] or row["idempotency_key"] != idempotency_key
                        or not row["request_payload_json"]):
                    return "RETRY_NOT_AVAILABLE"
                if self._was_consumed(c, code, row["last_error_code"], retry_key=idempotency_key):
                    return "RETRY_NOT_AVAILABLE"
            existing = (row["external_order_id"] or "").strip()
            if trade_no and existing and existing != trade_no:
                return "ORDER_NOT_ELIGIBLE"
            if row["channel"] == "16688" and self._16688_sale_rejected(
                c, code, verification_revision if live_verified else 0,
            ):
                return "ORDER_NOT_ELIGIBLE"
            t = now_iso()
            if force_new_order:
                tombstone_json: Optional[str] = None
                if allow_switch_from_dot:
                    tombstone_payload: dict[str, Any] = {
                        "provider": "canboso",
                        "switched_from_dot": True,
                        "switched_to_canboso_at": t,
                        "stage": "switched_to_canboso",
                        "timeout_alerted_at": None,
                        "processed_event_ids": [
                            str(item) for item in (dot_state.get("processed_event_ids") or []) if item
                        ],
                        "previous_dot_stage": dot_state.get("stage"),
                        "previous_dot_email_sent_at": dot_state.get("email_sent_at") or dot_state.get("dispatched_at"),
                        "previous_dot_dispatched_at": dot_state.get("last_dispatched_at") or dot_state.get("dispatched_at"),
                        "dispatch_message_id": dot_state.get("dispatch_message_id"),
                        "dispatch_message_ids": dot_state.get("dispatch_message_ids"),
                    }
                    tombstone_json = json.dumps(tombstone_payload, ensure_ascii=False)
                c.execute(
                    """UPDATE codes SET status='purchasing', external_order_id=?,
                       idempotency_key=?, request_payload_json=?,
                       buyer_email=?, buyer_email_masked=?,
                       upstream_order_code=NULL, upstream_status=NULL, cost_usd=NULL,
                       delivery_json=NULL, upstream_refund_usd=NULL, upstream_refund_note=NULL,
                       dot_fulfillment_json=CASE WHEN ? THEN ? ELSE dot_fulfillment_json END,
                       last_error_code=NULL, last_error_message=NULL,
                       submitted_at=?, updated_at=? WHERE code=?""",
                    (
                        trade_no or row["external_order_id"],
                        new_idempotency_key,
                        new_payload_json,
                        new_buyer_email,
                        new_buyer_email_masked,
                        1 if allow_switch_from_dot else 0,
                        tombstone_json,
                        t,
                        t,
                        code,
                    ),
                )
            else:
                c.execute(
                    """UPDATE codes SET status='purchasing', external_order_id=?, last_error_code=NULL,
                       last_error_message=NULL, updated_at=? WHERE code=?""",
                    (trade_no or row["external_order_id"], t, code),
                )
            c.execute(
                "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
                (code, str(row["status"] or "needs_manual_review"), "purchasing", reason, t),
            )
            if live_verified:
                c.execute(
                    "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
                    (code, "purchasing", "purchasing", "channel16688_order_verified", t),
                )
            return ""

    def canboso_purchase_totals(self, shanghai_day: str) -> dict[str, Any]:
        with closing(self.connect()) as c:
            row = c.execute(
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
            return dict(row)

    def latest_revoke_audit(self, code: str) -> Optional[dict[str, Any]]:
        with closing(self.connect()) as c:
            row = c.execute(
                "SELECT * FROM audit_events WHERE code=? AND to_status='revoked' ORDER BY event_id DESC LIMIT 1",
                (code,),
            ).fetchone()
            return dict(row) if row else None

    def claim_notification(self, dedupe_key: str) -> bool:
        with self.transaction(immediate=True) as c:
            result = c.execute(
                "INSERT OR IGNORE INTO notification_keys(dedupe_key, created_at) VALUES(?, ?)",
                (dedupe_key, now_iso()),
            )
            return result.rowcount == 1

    def has_notification(self, dedupe_key: str) -> bool:
        with closing(self.connect()) as c:
            row = c.execute("SELECT 1 FROM notification_keys WHERE dedupe_key=?", (dedupe_key,)).fetchone()
            return row is not None

    def clear_notification(self, dedupe_key: str) -> None:
        with self.transaction(immediate=True) as c:
            c.execute("DELETE FROM notification_keys WHERE dedupe_key=?", (dedupe_key,))

    def list_notification_keys_by_prefix(self, prefix: str) -> set[str]:
        with closing(self.connect()) as c:
            rows = c.execute(
                "SELECT dedupe_key FROM notification_keys WHERE dedupe_key LIKE ?",
                (f"{prefix}%",),
            ).fetchall()
            return {str(row["dedupe_key"]) for row in rows}

    def record_audit_event(self, code: str, status: str, reason: str) -> None:
        with self.transaction(immediate=True) as c:
            c.execute(
                "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
                (code, status, status, reason, now_iso()),
            )

    def list_completed_codes_with_email(self) -> list[dict[str, Any]]:
        with closing(self.connect()) as c:
            rows = c.execute(
                """SELECT * FROM codes
                   WHERE status='completed'
                     AND (
                       (buyer_email IS NOT NULL AND TRIM(buyer_email) <> '')
                       OR (warranty_json IS NOT NULL AND TRIM(warranty_json) <> '')
                     )
                   ORDER BY completed_at DESC, updated_at DESC"""
            ).fetchall()
            return [dict(row) for row in rows]

    def list_codes(
        self,
        where: str = "",
        params: tuple[Any, ...] = (),
        limit: int = 20,
        offset: int = 0,
        order_by: str = "created_at_desc",
    ) -> tuple[list[dict[str, Any]], int]:
        order_sql = LIST_CODES_ORDER_BY.get(order_by)
        if not order_sql:
            raise ValueError(f"Unsupported order_by: {order_by}")
        with closing(self.connect()) as c:
            total = c.execute("SELECT COUNT(*) FROM codes" + (" WHERE " + where if where else ""), params).fetchone()[0]
            rows = c.execute(
                "SELECT * FROM codes" + (" WHERE " + where if where else "") + f" ORDER BY {order_sql} LIMIT ? OFFSET ?",
                params + (limit, offset),
            ).fetchall()
            return [dict(r) for r in rows], total

    def list_agiso_sku_mappings(self, enabled_only: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM agiso_sku_mappings"
        if enabled_only:
            sql += " WHERE enabled=1"
        sql += " ORDER BY mapping_id ASC"
        with closing(self.connect()) as c:
            return [dict(r) for r in c.execute(sql).fetchall()]

    def create_agiso_sku_mapping(self, data: dict[str, Any]) -> dict[str, Any]:
        t = now_iso()
        with self.transaction(immediate=True) as c:
            cursor = c.execute(
                """INSERT INTO agiso_sku_mappings(
                    num_iid, sku_id, outer_iid, outer_sku_id, sku_props_contains,
                    sku_key, enabled, note, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (
                    data.get("num_iid", ""),
                    data.get("sku_id", ""),
                    data.get("outer_iid", ""),
                    data.get("outer_sku_id", ""),
                    data.get("sku_props_contains", ""),
                    data["sku_key"],
                    1 if data.get("enabled", True) else 0,
                    data.get("note", ""),
                    t,
                    t,
                ),
            )
            row = c.execute("SELECT * FROM agiso_sku_mappings WHERE mapping_id=?", (cursor.lastrowid,)).fetchone()
            return dict(row)

    def delete_agiso_sku_mapping(self, mapping_id: int) -> bool:
        with self.transaction(immediate=True) as c:
            result = c.execute("DELETE FROM agiso_sku_mappings WHERE mapping_id=?", (mapping_id,))
            return result.rowcount == 1

    def ensure_agiso_delivery(
        self,
        *,
        delivery_key: str,
        tid: str,
        oid: str,
        seq: int,
        num_iid: str,
        sku_id: str,
        sku_key: str,
        buyer_nick: str,
        remark: str,
        goods_no: Optional[str],
        code_factory: Callable[[], str],
    ) -> tuple[bool, Optional[dict[str, Any]]]:
        with self.transaction(immediate=True) as c:
            existing = c.execute("SELECT * FROM agiso_deliveries WHERE delivery_key=?", (delivery_key,)).fetchone()
            if existing:
                return False, dict(existing)
            if self._active_agiso_refunds(c, tid, oid):
                return False, None
            t = now_iso()
            code = ""
            for _ in range(16):
                candidate = code_factory()
                if not c.execute("SELECT 1 FROM codes WHERE code=?", (candidate,)).fetchone():
                    code = candidate
                    break
            if not code:
                raise RuntimeError("Failed to generate unique redemption code")
            c.execute(
                """INSERT INTO codes(
                    code, sku_key, channel, batch_id, goods_no, external_order_id,
                    remark, status, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (code, sku_key, "taobao", None, goods_no, tid, remark, "unused", t, t),
            )
            c.execute(
                "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
                (code, None, "unused", "agiso_issued", t),
            )
            c.execute(
                """INSERT INTO agiso_deliveries(
                    delivery_key, tid, oid, seq, num_iid, sku_id, sku_key, code,
                    buyer_nick, delivery_status, result_created, card_sent, ww_sent,
                    dummy_sent, last_error, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (delivery_key, tid, oid, seq, num_iid, sku_id, sku_key, code, buyer_nick, "issued", 0, 0, 0, 0, None, t, t),
            )
            row = c.execute("SELECT * FROM agiso_deliveries WHERE delivery_key=?", (delivery_key,)).fetchone()
            return True, dict(row)

    def list_agiso_deliveries_by_tid(self, tid: str) -> list[dict[str, Any]]:
        with closing(self.connect()) as c:
            rows = c.execute(
                "SELECT * FROM agiso_deliveries WHERE tid=? ORDER BY oid ASC, seq ASC",
                (tid,),
            ).fetchall()
            return [dict(r) for r in rows]

    def receive_agiso_refund(
        self, tid: str, oid: str, from_platform: str, aopic: int, summary: str,
    ) -> tuple[int, str, list[str]]:
        # Serialize the refund barrier and candidate lookup with code issuance,
        # delivery claims and purchases. Never hold the write lock during email.
        with self.transaction(immediate=True) as c:
            if not tid and oid:
                trades = c.execute("SELECT DISTINCT tid FROM agiso_deliveries WHERE oid=? LIMIT 2", (oid,)).fetchall()
                if len(trades) == 1:
                    tid = trades[0]["tid"]
            if oid and oid != tid:
                rows = c.execute(
                    "SELECT code FROM agiso_deliveries WHERE oid=? AND tid=? AND tid!='' ORDER BY seq",
                    (oid, tid),
                ).fetchall()
            else:
                rows = c.execute(
                    "SELECT code FROM agiso_deliveries WHERE tid=? AND tid!='' ORDER BY oid, seq", (tid,),
                ).fetchall()
            if not rows and tid and not c.execute(
                "SELECT 1 FROM agiso_deliveries WHERE tid=? LIMIT 1", (tid,),
            ).fetchone():
                rows = c.execute(
                    "SELECT code FROM codes WHERE external_order_id=? ORDER BY created_at", (tid,),
                ).fetchall()
            status = "refund_received" if rows else ("refund_close_no_code" if aopic == 32768 else "refund_no_code")
            event = c.execute(
                """INSERT INTO agiso_events(source, from_platform, aopic, tid, oid, status, detail, payload_summary, created_at)
                   VALUES('webhook',?,?,?,?,?,?,?,?)""",
                (from_platform, aopic, tid, oid, status, "已收到退款通知" if rows else "未找到关联兑换码",
                 summary[:1000], now_iso()),
            )
            return int(event.lastrowid), tid, [row["code"] for row in rows]

    def finish_agiso_refund(self, event_id: int, status: str, detail: str) -> None:
        with self.transaction(immediate=True) as c:
            c.execute("UPDATE agiso_events SET status=?, detail=? WHERE event_id=?", (status, detail[:500], event_id))

    def apply_agiso_refund(
        self, code: str, tid: str, oid: str, event_id: int, auto_revoke: bool,
    ) -> tuple[str, dict[str, Any]]:
        with self.transaction(immediate=True) as c:
            # A close may have arrived before this webhook, or while another
            # code on the same trade was being processed.
            event = next((e for e in self._active_agiso_refunds(c, tid, oid) if e["event_id"] == event_id), None)
            if not event:
                return "closed", {}
            row = c.execute("SELECT * FROM codes WHERE code=?", (code,)).fetchone()
            if not row:
                return "missing", {}
            t = now_iso()
            if row["status"] == "unused" and auto_revoke:
                refund_id = event["refund_id"] or tid
                c.execute(
                    """UPDATE codes SET status='revoked', last_error_code='REFUNDED', last_error_message=?, updated_at=?
                       WHERE code=?""",
                    (f"淘宝退款自动作废（RefundId={refund_id}）", t, code),
                )
                c.execute(
                    """INSERT INTO audit_events(code,from_status,to_status,reason,created_at)
                       VALUES(?,'unused','revoked',?,?)""",
                    (code, f"agiso_refund:{event['aopic']}:{refund_id}", t),
                )
                outcome = "revoked"
            elif row["status"] == "revoked":
                outcome = "already_revoked"
            else:
                return "alert", dict(row)
            c.execute("UPDATE agiso_deliveries SET delivery_status='revoked', updated_at=? WHERE code=?", (t, code))
            return outcome, {}

    def find_codes_by_external_order(self, tid: str) -> list[dict[str, Any]]:
        if not tid:
            return []
        with closing(self.connect()) as c:
            rows = c.execute(
                "SELECT * FROM codes WHERE external_order_id=? ORDER BY created_at ASC",
                (tid,),
            ).fetchall()
            return [dict(r) for r in rows]

    def bind_code_external_order(self, code: str, tid: str, reason: str = "agiso_card_bound") -> str:
        with self.transaction(immediate=True) as c:
            row = c.execute("SELECT status, external_order_id FROM codes WHERE code=?", (code,)).fetchone()
            if not row:
                return "missing"
            existing = (row["external_order_id"] or "").strip()
            if existing == tid:
                if reason == "channel16688_sold_sync" and not c.execute(
                    "SELECT 1 FROM audit_events WHERE code=? AND reason=? LIMIT 1", (code, reason),
                ).fetchone():
                    c.execute(
                        "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
                        (code, row["status"], row["status"], reason, now_iso()),
                    )
                return "already_bound"
            if existing:
                return "conflict"
            t = now_iso()
            c.execute("UPDATE codes SET external_order_id=?, updated_at=? WHERE code=?", (tid, t, code))
            c.execute(
                "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
                (code, row["status"], row["status"], reason, t),
            )
            return "bound"

    @staticmethod
    def _latest_16688_sale_verification(conn: sqlite3.Connection, code: str) -> Optional[sqlite3.Row]:
        return conn.execute(
            """SELECT event_id, reason FROM audit_events WHERE code=? AND reason IN (
               '16688_platform_sale_rejected','channel16688_order_verified') ORDER BY event_id DESC LIMIT 1""",
            (code,),
        ).fetchone()

    def channel16688_verification_revision(self, code: str) -> int:
        with closing(self.connect()) as conn:
            latest = self._latest_16688_sale_verification(conn, code)
            return latest["event_id"] if latest else 0

    def _16688_sale_rejected(self, conn: sqlite3.Connection, code: str, since_revision: int) -> bool:
        latest = self._latest_16688_sale_verification(conn, code)
        return bool(latest and latest["reason"] == "16688_platform_sale_rejected" and latest["event_id"] > since_revision)

    def has_16688_purchase_evidence(self, code: str, reason: str) -> bool:
        with closing(self.connect()) as c:
            return c.execute(
                "SELECT 1 FROM audit_events WHERE code=? AND reason=? LIMIT 1", (code, reason),
            ).fetchone() is not None

    def claim_agiso_trade_delivery(self, tid: str, stale_seconds: int = 60, force_retry: bool = False) -> list[dict[str, Any]]:
        with self.transaction(immediate=True) as c:
            if c.execute("SELECT 1 FROM agiso_deliveries WHERE tid=? AND delivery_key LIKE 'native:%'", (tid,)).fetchone():
                return []
            rows = [
                dict(r)
                for r in c.execute(
                    "SELECT * FROM agiso_deliveries WHERE tid=? AND delivery_status != 'revoked' ORDER BY oid ASC, seq ASC",
                    (tid,),
                ).fetchall()
            ]
            if not rows:
                return []
            now_dt = datetime.now(timezone.utc).astimezone()
            for row in rows:
                if row["delivery_status"] == "delivering":
                    try:
                        age = (now_dt - datetime.fromisoformat(row["updated_at"])).total_seconds()
                    except ValueError:
                        age = stale_seconds + 1
                    if age < stale_seconds:
                        return []
            # Recheck at claim time, including existing failed/partial deliveries on admin retry.
            blocked = {oid for oid in {row["oid"] for row in rows} if self._active_agiso_refunds(c, tid, oid)}
            eligible = [row for row in rows if row["oid"] not in blocked]
            pending = [row for row in eligible if row["delivery_status"] != "delivered"]
            if not pending and force_retry and not blocked:
                pending = eligible
            if not pending:
                return []
            t = now_iso()
            c.executemany(
                "UPDATE agiso_deliveries SET delivery_status='delivering', updated_at=? WHERE delivery_key=?",
                [(t, row["delivery_key"]) for row in pending],
            )
            return [dict(row, delivery_status="delivering", updated_at=t) for row in pending]

    def update_agiso_trade_deliveries(
        self, tid: str, updates: dict[str, Any], exclude_revoked: bool = True, *, codes: Optional[list[str]] = None
    ) -> list[dict[str, Any]]:
        values = {"updated_at": now_iso(), **updates}
        set_sql = ",".join(f"{key}=?" for key in values)
        where_sql = "tid=? AND delivery_status != 'revoked'" if exclude_revoked else "tid=?"
        with self.transaction(immediate=True) as c:
            params = (*values.values(), tid)
            if codes is None:
                c.execute(f"UPDATE agiso_deliveries SET {set_sql} WHERE {where_sql}", params)
            else:
                c.executemany(
                    f"UPDATE agiso_deliveries SET {set_sql} WHERE {where_sql} AND code=?",
                    [(*params, code) for code in codes],
                )
            return [
                dict(r)
                for r in c.execute(
                    "SELECT * FROM agiso_deliveries WHERE tid=? ORDER BY oid ASC, seq ASC",
                    (tid,),
                ).fetchall()
            ]

    def mark_agiso_delivery_revoked(self, code: str) -> None:
        with self.transaction(immediate=True) as c:
            c.execute(
                "UPDATE agiso_deliveries SET delivery_status='revoked', updated_at=? WHERE code=?",
                (now_iso(), code),
            )

    def restore_agiso_refund(
        self, code: str, tid: str, oid: str, refund_id: str, revoke_event_id: int,
        delivery_status: Callable[[dict[str, Any]], str],
    ) -> bool:
        with self.transaction(immediate=True) as c:
            delivery = c.execute("SELECT * FROM agiso_deliveries WHERE code=?", (code,)).fetchone()
            if self._active_agiso_refunds(c, tid, delivery["oid"] if delivery else oid):
                return False
            t = now_iso()
            changed = c.execute(
                """UPDATE codes SET status='unused', last_error_code=NULL, last_error_message=NULL, updated_at=?
                   WHERE code=? AND status='revoked' AND last_error_code='REFUNDED'
                     AND submitted_at IS NULL AND upstream_order_code IS NULL
                     AND (SELECT MAX(event_id) FROM audit_events WHERE code=? AND to_status='revoked')=?""",
                (t, code, code, revoke_event_id),
            )
            if changed.rowcount != 1:
                return False
            c.execute(
                """INSERT INTO audit_events(code,from_status,to_status,reason,created_at)
                   VALUES(?,'revoked','unused',?,?)""",
                (code, f"agiso_refund_closed:{refund_id or tid}", t),
            )
            if delivery:
                status = "delivered" if delivery["delivery_key"].startswith("native:") else delivery_status(dict(delivery))
                c.execute(
                    "UPDATE agiso_deliveries SET delivery_status=?, updated_at=? WHERE code=? AND delivery_status='revoked'",
                    (status, t, code),
                )
            return True

    def record_agiso_native_delivery(
        self,
        *,
        tid: str,
        oid: str,
        code: str,
        sku_key: str,
        buyer_nick: str = "",
        num_iid: str = "",
        sku_id: str = "",
        delivery_status: str = "delivered",
    ) -> dict[str, Any]:
        resolved_oid = oid.strip() or tid.strip()
        with self.transaction(immediate=True) as c:
            existing = c.execute("SELECT * FROM agiso_deliveries WHERE code=?", (code,)).fetchone()
            if existing:
                return dict(existing)
            next_seq = int(
                c.execute(
                    "SELECT COALESCE(MAX(seq), 0) + 1 FROM agiso_deliveries WHERE tid=? AND oid=?",
                    (tid, resolved_oid),
                ).fetchone()[0]
            )
            t = now_iso()
            delivery_key = f"native:{tid}:{resolved_oid}:{code}"
            c.execute(
                """INSERT INTO agiso_deliveries(
                    delivery_key, tid, oid, seq, num_iid, sku_id, sku_key, code,
                    buyer_nick, delivery_status, result_created, card_sent, ww_sent,
                    dummy_sent, last_error, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    delivery_key,
                    tid,
                    resolved_oid,
                    next_seq,
                    num_iid,
                    sku_id,
                    sku_key,
                    code,
                    buyer_nick,
                    delivery_status,
                    1,
                    1,
                    0,
                    1,
                    None,
                    t,
                    t,
                ),
            )
            row = c.execute("SELECT * FROM agiso_deliveries WHERE delivery_key=?", (delivery_key,)).fetchone()
            return dict(row)

    def _active_agiso_refunds(self, conn: sqlite3.Connection, tid: str, oid: str) -> list[dict[str, Any]]:
        if not tid:
            return []
        # An Oid-only webhook can precede the first payment or native binding.
        # Include that exact suborder in event order, without rewriting history
        # or applying an unbound event to the rest of the trade.
        rows = conn.execute(
            """SELECT * FROM agiso_events
               WHERE (tid=? OR (tid='' AND oid=? AND oid!=''))
                 AND aopic IN (256, 65536, 32768) AND status != 'simulated_verified'
               ORDER BY event_id""",
            (tid, oid),
        )
        active: list[dict[str, Any]] = []
        closed_ids: set[str] = set()
        for row in rows:
            event_oid = (row["oid"] or "").strip() or tid
            if oid and oid != tid and event_oid not in {oid, tid}:
                continue
            refund_id = self._extract_agiso_refund_id(row["payload_summary"])
            if row["aopic"] == 32768 and refund_id:
                # A named case stays closed even if the creation was delayed.
                # A successful refund always wins, regardless of arrival order.
                closed_ids.add(refund_id)
                active = [e for e in active if e["aopic"] != 256 or e["refund_id"] != refund_id]
                continue
            if row["aopic"] == 32768:
                # For legacy notifications without an ID only close earlier
                # anonymous requests in the same scope.
                active = [e for e in active if e["aopic"] != 256 or e["refund_id"]
                          or ((e["oid"] or "").strip() or tid) != event_oid]
            elif row["aopic"] != 256 or refund_id not in closed_ids:
                active.append(dict(row, refund_id=refund_id))
        return active

    def find_pending_unmatched_refund(self, tid: str, oid: str = "") -> list[dict[str, Any]]:
        with closing(self.connect()) as c:
            return [row for row in self._active_agiso_refunds(c, tid, oid) if row["status"] == "refund_no_code"]

    def has_active_agiso_refund(self, tid: str, oid: str) -> bool:
        with closing(self.connect()) as c:
            return bool(self._active_agiso_refunds(c, tid, oid))

    def has_agiso_refund_success(self, tid: str, oid: str = "") -> bool:
        with closing(self.connect()) as c:
            return any(row["aopic"] == 65536 for row in self._active_agiso_refunds(c, tid, oid))

    def record_agiso_event(
        self,
        *,
        source: str,
        from_platform: str = "",
        aopic: Optional[int] = None,
        tid: str = "",
        oid: str = "",
        status: str,
        detail: str = "",
        payload_summary: str = "",
        event_key: Optional[str] = None,
    ) -> int:
        t = now_iso()
        with self.transaction(immediate=True) as c:
            if event_key:
                c.execute(
                    """INSERT INTO agiso_events(
                        event_key, source, from_platform, aopic, tid, oid, status, detail, payload_summary, created_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(event_key) DO UPDATE SET
                        status=excluded.status,
                        detail=excluded.detail,
                        payload_summary=excluded.payload_summary""",
                    (event_key, source, from_platform, aopic, tid, oid, status, detail[:500], payload_summary[:1000], t),
                )
                row = c.execute("SELECT event_id FROM agiso_events WHERE event_key=?", (event_key,)).fetchone()
                return int(row["event_id"])
            cursor = c.execute(
                """INSERT INTO agiso_events(
                    event_key, source, from_platform, aopic, tid, oid, status, detail, payload_summary, created_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (None, source, from_platform, aopic, tid, oid, status, detail[:500], payload_summary[:1000], t),
            )
            return int(cursor.lastrowid)

    def list_agiso_events(
        self,
        where: str = "",
        params: tuple[Any, ...] = (),
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        with closing(self.connect()) as c:
            total = c.execute("SELECT COUNT(*) FROM agiso_events" + (" WHERE " + where if where else ""), params).fetchone()[0]
            rows = c.execute(
                "SELECT * FROM agiso_events" + (" WHERE " + where if where else "") + " ORDER BY event_id DESC LIMIT ? OFFSET ?",
                params + (limit, offset),
            ).fetchall()
            return [dict(r) for r in rows], total

    def agiso_delivery_counts(self) -> dict[str, int]:
        with closing(self.connect()) as c:
            rows = c.execute("SELECT delivery_status, COUNT(*) AS cnt FROM agiso_deliveries GROUP BY delivery_status").fetchall()
            counts = {r["delivery_status"]: int(r["cnt"]) for r in rows}
            total = sum(counts.values())
            return {
                "issued": counts.get("issued", 0),
                "delivering": counts.get("delivering", 0),
                "delivered": counts.get("delivered", 0),
                "partial": counts.get("partial", 0),
                "failed": counts.get("failed", 0),
                "revoked": counts.get("revoked", 0),
                "total": total,
            }

    def agiso_event_count(self) -> int:
        with closing(self.connect()) as c:
            return int(c.execute("SELECT COUNT(*) FROM agiso_events").fetchone()[0])

    def list_reconciliation_rows(
        self,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
        channel: str | None = None,
        exclude_inactive: bool = False,
    ) -> list[dict[str, Any]]:
        clauses = ["COALESCE(c.upstream_order_code, '') <> ''"]
        params: list[Any] = []
        if exclude_inactive:
            clauses.append("c.status <> 'revoked'")
            clauses.append("lower(COALESCE(c.upstream_status, '')) NOT IN ('cancelled', 'canceled', 'refunded')")
        channel_val = (channel or "").strip()
        if channel_val:
            channel_low = channel_val.lower()
            if channel_low in ("qianniu", "taobao", "千牛", "淘宝"):
                channel_val = "taobao"
            elif channel_low in ("16688", "16688_store", "16688自营", "16688卖货"):
                channel_val = "16688"
            elif channel_low in ("ldxp", "liandong", "wzyp", "链动小铺", "链动"):
                channel_val = "ldxp"
            elif channel_low in ("agent", "agents", "reseller", "代理", "分销", "代理分销"):
                channel_val = "agent"
            clauses.append("c.channel = ?")
            params.append(channel_val)
        start_val = (start_date or "").strip()
        if start_val:
            clauses.append("substr(COALESCE(NULLIF(c.submitted_at, ''), c.created_at), 1, 10) >= ?")
            params.append(start_val)
        end_val = (end_date or "").strip()
        if end_val:
            clauses.append("substr(COALESCE(NULLIF(c.submitted_at, ''), c.created_at), 1, 10) <= ?")
            params.append(end_val)
        sql = (
            "SELECT "
            "c.code, "
            "c.sku_key, "
            "s.title AS sku_title, "
            "s.product_type AS product_type, "
            "c.channel, "
            "c.external_order_id, "
            "ad.tid AS agiso_tid, "
            "ad.oid AS agiso_oid, "
            "c.goods_no, "
            "c.upstream_order_code, "
            "c.upstream_status, "
            "c.status, "
            "c.cost_usd, "
            "c.upstream_refund_usd, "
            "c.submitted_at, "
            "c.completed_at, "
            "c.created_at, "
            "c.updated_at "
            "FROM codes c "
            "LEFT JOIN sku_settings s ON s.sku_key = c.sku_key "
            "LEFT JOIN agiso_deliveries ad ON ad.code = c.code "
            f"WHERE {' AND '.join(clauses)} "
            "ORDER BY COALESCE(NULLIF(c.submitted_at, ''), c.created_at) DESC, c.code DESC"
        )
        with closing(self.connect()) as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            sku_title = (row["sku_title"] or "").strip() or row["sku_key"]
            external_order_id = (row["external_order_id"] or "").strip() or (row["agiso_tid"] or "").strip()
            entry: dict[str, Any] = {
                "code": row["code"],
                "sku_key": row["sku_key"],
                "sku_title": sku_title,
                "product_type": row["product_type"] or "",
                "channel": row["channel"],
                "external_order_id": external_order_id,
                "agiso_tid": (row["agiso_tid"] or "").strip(),
                "agiso_oid": (row["agiso_oid"] or "").strip(),
                "goods_no": (row["goods_no"] or "").strip(),
                "upstream_order_code": row["upstream_order_code"],
                "upstream_status": (row["upstream_status"] or "").strip(),
                "status": row["status"],
                "cost_usd": row["cost_usd"],
                "quantity": 1,
                "source": "tg_fatbunny",
                "seller": "FatBunny Hub (方案二)",
                "submitted_at": (row["submitted_at"] or "").strip(),
                "completed_at": (row["completed_at"] or "").strip(),
                "created_at": (row["created_at"] or "").strip(),
                "updated_at": (row["updated_at"] or "").strip(),
            }
            if row["upstream_refund_usd"] is not None:
                entry["upstream_refund_usd"] = row["upstream_refund_usd"]
            items.append(entry)
        return items

    def get_runtime_settings(self) -> dict[str, str]:
        with closing(self.connect()) as conn:
            rows = conn.execute("SELECT key, value FROM runtime_settings ORDER BY key").fetchall()
        return {
            row["key"]: row["value"]
            for row in rows
            if row["key"] in self.RUNTIME_SETTING_KEYS
        }

    def set_runtime_settings(self, updates: dict[str, Optional[str]]) -> dict[str, str]:
        for key in updates:
            if key not in self.RUNTIME_SETTING_KEYS:
                raise ValueError(f"Unsupported runtime setting key: {key}")
        with self.transaction(immediate=True) as conn:
            timestamp = now_iso()
            for key, raw_value in updates.items():
                if raw_value is None:
                    conn.execute("DELETE FROM runtime_settings WHERE key=?", (key,))
                    continue
                if isinstance(raw_value, bool):
                    normalized = "true" if raw_value else "false"
                else:
                    normalized = str(raw_value).strip()
                if not normalized:
                    conn.execute("DELETE FROM runtime_settings WHERE key=?", (key,))
                else:
                    conn.execute(
                        """INSERT INTO runtime_settings(key, value, updated_at) VALUES(?,?,?)
                           ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at""",
                        (key, normalized, timestamp),
                    )
            rows = conn.execute("SELECT key, value FROM runtime_settings ORDER BY key").fetchall()
            return {
                row["key"]: row["value"]
                for row in rows
                if row["key"] in self.RUNTIME_SETTING_KEYS
            }

    def update_dot_fulfillment(
        self,
        code: str,
        dot_state: dict[str, Any],
        *,
        extra_updates: Optional[dict[str, Any]] = None,
        audit_reason: Optional[str] = None,
        actor: str = "system",
        protect_terminal: bool = False,
        expected_order: Optional[dict[str, Any]] = None,
    ) -> Optional[dict[str, Any]]:
        extra = dict(extra_updates or {})
        for column in extra:
            if column not in self._DOT_UPDATABLE_COLUMNS:
                raise ValueError(f"Unsupported dot update column: {column}")
        if "status" in extra and extra["status"] not in STATUSES:
            raise ValueError(f"Unsupported status: {extra['status']}")
        with self.transaction(immediate=True) as conn:
            row = conn.execute("SELECT * FROM codes WHERE code=?", (code,)).fetchone()
            if not row:
                return None
            old_status = row["status"]
            if protect_terminal and old_status in DOT_TERMINAL_STATUSES:
                return None
            if expected_order is not None:
                if any(row[key] != expected_order.get(key) for key in (
                    "status", "idempotency_key", "upstream_order_code", "dot_fulfillment_json",
                )):
                    return None
                if row["channel"] == "taobao" and self._has_active_agiso_refund(conn, dict(row)):
                    return None
            timestamp = now_iso()
            values: dict[str, Any] = {
                "dot_fulfillment_json": json.dumps(dot_state, ensure_ascii=False),
                "updated_at": timestamp,
                **extra,
            }
            set_sql = ",".join(f"{column}=?" for column in values)
            if protect_terminal:
                placeholders = ",".join("?" for _ in DOT_TERMINAL_STATUSES)
                cur = conn.execute(
                    f"UPDATE codes SET {set_sql} WHERE code=? AND status NOT IN ({placeholders})",
                    tuple(values.values()) + (code,) + DOT_TERMINAL_STATUSES,
                )
                if cur.rowcount != 1:
                    return None
            else:
                conn.execute(f"UPDATE codes SET {set_sql} WHERE code=?", tuple(values.values()) + (code,))
            new_status = str(values.get("status", old_status))
            if audit_reason or new_status != old_status:
                reason = (audit_reason or f"{actor}_dot_updated").strip()
                conn.execute(
                    "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
                    (code, old_status, new_status, reason, timestamp),
                )
            updated = conn.execute("SELECT * FROM codes WHERE code=?", (code,)).fetchone()
            return dict(updated) if updated else None

    def apply_dot_update_atomic(
        self,
        code: str,
        builder: Callable[
            [dict[str, Any]],
            tuple[str, Optional[dict[str, Any]], Optional[dict[str, Any]], Optional[str]],
        ],
        *,
        actor: str = "system",
    ) -> tuple[str, Optional[dict[str, Any]]]:
        with self.transaction(immediate=True) as conn:
            row_obj = conn.execute("SELECT * FROM codes WHERE code=?", (code,)).fetchone()
            if not row_obj:
                return "not_found", None
            row = dict(row_obj)
            outcome, dot_state, extra_updates, audit_reason = builder(row)
            if outcome != "apply":
                return outcome, row
            if not isinstance(dot_state, dict):
                raise ValueError("dot_state must be a dict when applying atomic dot update")
            extra = dict(extra_updates or {})
            for column in extra:
                if column not in self._DOT_UPDATABLE_COLUMNS:
                    raise ValueError(f"Unsupported dot update column: {column}")
            if "status" in extra and extra["status"] not in STATUSES:
                raise ValueError(f"Unsupported status: {extra['status']}")
            old_status = row["status"]
            if old_status in DOT_TERMINAL_STATUSES:
                return "ignored_terminal", row
            timestamp = now_iso()
            values: dict[str, Any] = {
                "dot_fulfillment_json": json.dumps(dot_state, ensure_ascii=False),
                "updated_at": timestamp,
                **extra,
            }
            set_sql = ",".join(f"{column}=?" for column in values)
            placeholders = ",".join("?" for _ in DOT_TERMINAL_STATUSES)
            cur = conn.execute(
                f"UPDATE codes SET {set_sql} WHERE code=? AND status NOT IN ({placeholders})",
                tuple(values.values()) + (code,) + DOT_TERMINAL_STATUSES,
            )
            if cur.rowcount != 1:
                current = conn.execute("SELECT * FROM codes WHERE code=?", (code,)).fetchone()
                return "ignored_terminal", (dict(current) if current else None)
            new_status = str(values.get("status", old_status))
            if audit_reason or new_status != old_status:
                reason = (audit_reason or f"{actor}_dot_updated").strip()
                conn.execute(
                    "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
                    (code, old_status, new_status, reason, timestamp),
                )
            updated = conn.execute("SELECT * FROM codes WHERE code=?", (code,)).fetchone()
            return "updated", (dict(updated) if updated else None)

    def list_active_dot_waiting_codes(
        self,
        *,
        include_recent_manual_review_days: Optional[int] = None,
    ) -> list[dict[str, Any]]:
        with closing(self.connect()) as conn:
            if include_recent_manual_review_days is None:
                rows = conn.execute(
                    "SELECT * FROM codes WHERE status='waiting_fulfillment' "
                    "AND dot_fulfillment_json IS NOT NULL AND json_valid(dot_fulfillment_json)=1 "
                    "AND json_extract(dot_fulfillment_json, '$.provider') = 'dot_email' "
                    "ORDER BY updated_at ASC"
                ).fetchall()
            else:
                cutoff_iso = (
                    datetime.now(timezone.utc).astimezone()
                    - timedelta(days=max(1, int(include_recent_manual_review_days)))
                ).isoformat(timespec="seconds")
                rows = conn.execute(
                    """SELECT * FROM codes
                       WHERE dot_fulfillment_json IS NOT NULL
                         AND json_valid(dot_fulfillment_json)=1
                         AND json_extract(dot_fulfillment_json, '$.provider') = 'dot_email'
                         AND (
                           status='waiting_fulfillment'
                           OR (status='needs_manual_review' AND julianday(updated_at) >= julianday(?))
                         )
                       ORDER BY updated_at ASC""",
                    (cutoff_iso,),
                ).fetchall()
        return [dict(row) for row in rows]

    def find_code_by_dot_message_id(self, message_ids: list[str]) -> Optional[dict[str, Any]]:
        targets = {
            str(mid).strip().lower().strip("<>")
            for mid in message_ids
            if str(mid or "").strip().strip("<>")
        }
        if not targets:
            return None
        with closing(self.connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM codes "
                "WHERE dot_fulfillment_json IS NOT NULL "
                "AND json_valid(dot_fulfillment_json) = 1 "
                "AND json_extract(dot_fulfillment_json, '$.provider') = 'dot_email' "
                "ORDER BY updated_at DESC"
            ).fetchall()
        for row in rows:
            try:
                state = json.loads(row["dot_fulfillment_json"] or "{}")
            except Exception:
                continue
            if not isinstance(state, dict):
                continue
            if state.get("provider") != "dot_email" or state.get("switched_from_dot"):
                continue
            candidates: list[str] = []
            primary = state.get("dispatch_message_id")
            if primary:
                candidates.append(str(primary))
            history = state.get("dispatch_message_ids")
            if isinstance(history, list):
                candidates.extend(str(item) for item in history if item)
            for candidate in candidates:
                if candidate.strip().lower().strip("<>") in targets:
                    return dict(row)
        return None

    def list_batches(
        self,
        *,
        limit: int = 50,
        channel: Optional[str] = None,
        sku_key: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if channel and channel.strip():
            clauses.append("b.channel = ?")
            params.append(channel.strip())
        if sku_key and sku_key.strip():
            clauses.append("b.sku_key = ?")
            params.append(sku_key.strip())
        where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        safe_limit = max(1, min(int(limit), 500))
        params.append(safe_limit)
        sql = (
            "SELECT "
            "b.batch_id, b.sku_key, b.channel, b.goods_no, b.exclusive_tier, b.batch_label, b.count, b.created_at, "
            "COALESCE(SUM(CASE WHEN c.status = 'unused' THEN 1 ELSE 0 END), 0) AS unused_count, "
            "COALESCE(SUM(CASE WHEN c.status = 'completed' THEN 1 ELSE 0 END), 0) AS completed_count, "
            "COALESCE(SUM(CASE WHEN c.status = 'revoked' THEN 1 ELSE 0 END), 0) AS revoked_count, "
            "COALESCE(SUM(CASE WHEN c.status IN ('purchasing', 'waiting_fulfillment', 'delivered_pending_warranty', 'needs_manual_review') THEN 1 ELSE 0 END), 0) AS waiting_count, "
            "COALESCE(SUM(CASE WHEN c.status IS NOT NULL AND c.status NOT IN ('unused', 'revoked') THEN 1 ELSE 0 END), 0) AS redeemed_count "
            "FROM batches b "
            "LEFT JOIN codes c ON c.batch_id = b.batch_id"
            f"{where_sql} "
            "GROUP BY b.batch_id, b.sku_key, b.channel, b.goods_no, b.exclusive_tier, b.batch_label, b.count, b.created_at "
            "ORDER BY b.created_at DESC, b.batch_id DESC LIMIT ?"
        )
        with closing(self.connect()) as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [
            {
                "batch_id": row["batch_id"],
                "sku_key": row["sku_key"],
                "channel": row["channel"],
                "goods_no": row["goods_no"],
                "exclusive_tier": row["exclusive_tier"],
                "batch_label": row["batch_label"],
                "count": int(row["count"]),
                "total_count": int(row["count"]),
                "unused_count": int(row["unused_count"] or 0),
                "completed_count": int(row["completed_count"] or 0),
                "redeemed_count": int(row["redeemed_count"] or 0),
                "waiting_count": int(row["waiting_count"] or 0),
                "revoked_count": int(row["revoked_count"] or 0),
                "created_at": row["created_at"],
            }
            for row in rows
        ]

