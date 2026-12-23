from __future__ import annotations

import asyncio
import concurrent.futures
import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import Settings
from backend.gateways import DryRunCanboso
from backend.service import Mailer, format_warranty_forward_template
from backend.telegram_forwarder import (
    DryRunTelegramForwarder,
    PlaywrightTelegramWebForwarder,
    TelegramForwardError,
    TelegramWarrantyForwarder,
    _build_playwright_env,
    _sanitize_tg_log_error,
    build_telegram_forwarder,
    clean_bot_credential_text,
    extract_bot_order_delivery,
    normalize_web_timeout_seconds,
    resolve_tg_transport,
    sanitize_tg_error,
)
from tests.conftest import Fake16688


ADMIN = {"Authorization": "Bearer test-admin"}


def _issue_and_redeem_exclusive(c: TestClient) -> tuple[str, str]:
    issued = c.post(
        "/api/v1/admin/codes/issue",
        headers=ADMIN,
        json={"sku_key": "ultra_exclusive_admin", "channel": "taobao"},
    )
    assert issued.status_code == 201, issued.text
    code = issued.json()["code"]
    delivery = {
        "account_text": "store-ultra@example.com",
        "credentials": [{"label": "店铺会员邮箱", "value": "store-ultra@example.com"}],
    }
    changed = c.app.state.ledger.transition(
        code,
        "delivered_pending_warranty",
        "exclusive_delivered",
        {
            "upstream_order_code": f"DRY-ORD-{code.replace('-', '')}",
            "upstream_status": "completed",
            "cost_usd": 68.24,
            "delivery_json": json.dumps(delivery, ensure_ascii=False),
            "request_payload_json": json.dumps(
                {"product_id": "6b1698e604feb2c14e743f59", "quantity": 1},
                ensure_ascii=False,
            ),
            "idempotency_key": f"redeem:{code}",
        },
        ("unused",),
    )
    assert changed
    pub = c.get(f"/api/v1/public/codes/{code}")
    assert pub.status_code == 200, pub.text
    assert pub.json()["status"] == "delivered_pending_warranty"
    store_email = pub.json()["delivery"]["account_text"]
    return code, store_email


def _build_app(
    tmp_path: Path,
    *,
    tg_enabled: bool = False,
    tg_target: str = "",
    tg_api_id: int = 0,
    tg_api_hash: str = "",
    tg_session: str = "",
    tg_forwarder: Any = None,
):
    settings = Settings(
        db_path=str(tmp_path / "redeem.sqlite3"),
        storage_dir=str(tmp_path / "private"),
        admin_token="test-admin",
        public_base_url="http://testserver",
        execution_mode="dry_run",
        merchant_email="merchant@example.com",
        tg_warranty_enabled=tg_enabled,
        tg_api_id=tg_api_id,
        tg_api_hash=tg_api_hash,
        tg_session=tg_session,
        tg_admin_target=tg_target,
    )
    canboso = DryRunCanboso(initial_balance=1000)
    channel = Fake16688()
    mailer = Mailer(settings)
    app = create_app(
        settings,
        canboso=canboso,
        channel=channel,
        mailer=mailer,
        tg_forwarder=tg_forwarder,
    )
    return app, settings, mailer


def test_settings_from_env_handles_empty_tg_numeric_fields_and_yaml(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("PLAN2_CONFIG_FILE", raising=False)
    monkeypatch.setenv("PLAN2_TG_WARRANTY_ENABLED", "")
    monkeypatch.setenv("PLAN2_TG_API_ID", "")
    monkeypatch.setenv("PLAN2_TG_TIMEOUT_SECONDS", "")
    monkeypatch.setenv("PLAN2_TG_ADMIN_TARGET", "")
    settings = Settings.from_env()
    assert settings.tg_warranty_enabled is False
    assert settings.tg_api_id == 0
    assert settings.tg_timeout_seconds == 20.0
    assert settings.tg_admin_target == ""

    monkeypatch.setenv("PLAN2_TG_API_ID", "   ")
    monkeypatch.setenv("PLAN2_TG_TIMEOUT_SECONDS", "   ")
    settings_spaces = Settings.from_env()
    assert settings_spaces.tg_api_id == 0
    assert settings_spaces.tg_timeout_seconds == 20.0

    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "tg_warranty_enabled: true\n"
        "tg_api_id: ''\n"
        "tg_admin_target: 123456789\n"
        "tg_timeout_seconds: ''\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PLAN2_CONFIG_FILE", str(cfg))
    for key in (
        "PLAN2_TG_WARRANTY_ENABLED",
        "PLAN2_TG_API_ID",
        "PLAN2_TG_TIMEOUT_SECONDS",
        "PLAN2_TG_ADMIN_TARGET",
    ):
        monkeypatch.delenv(key, raising=False)
    from_yaml = Settings.from_env()
    assert from_yaml.tg_warranty_enabled is True
    assert from_yaml.tg_api_id == 0
    assert from_yaml.tg_admin_target == "123456789"
    assert from_yaml.tg_timeout_seconds == 20.0
    assert "tg_api_hash" not in repr(from_yaml)
    assert "tg_session" not in repr(from_yaml)


def test_warranty_no_screenshot_json_and_multipart_submissions(tmp_path: Path):
    app, _, mailer = _build_app(tmp_path, tg_enabled=False)
    with TestClient(app) as c:
        code_json, _ = _issue_and_redeem_exclusive(c)
        resp_json = c.post(
            f"/api/v1/public/codes/{code_json}/warranty",
            json={"admin_email": "buyer.json@gmail.com", "note": "JSON无图提交"},
        )
        assert resp_json.status_code == 200, resp_json.text
        body_json = resp_json.json()
        assert body_json["status"] == "completed"
        assert set(body_json["warranty"]) == {"status", "admin_email_masked", "submitted_at", "has_screenshot", "note"}
        assert body_json["warranty"]["status"] == "submitted"
        assert body_json["warranty"]["has_screenshot"] is False
        assert body_json["warranty"]["admin_email_masked"] == "buyer.json@gmail.com"
        assert body_json["buyer_email_masked"] == "buyer.json@gmail.com"
        assert "tg_forward_status" not in resp_json.text

        detail_json = c.get(f"/api/v1/admin/codes/{code_json}", headers=ADMIN).json()
        assert detail_json["warranty"]["has_screenshot"] is False
        assert detail_json["warranty"]["screenshot_url"] is None
        assert "screenshot_path" not in detail_json["warranty"]
        assert detail_json["warranty"]["auto_forwarded"] is False
        assert detail_json["warranty"]["tg_forward_status"] == "disabled"
        assert detail_json["warranty"]["tg_message_id"] is None
        assert detail_json["warranty"]["tg_sent_at"] is None
        assert detail_json["warranty"]["tg_error"] is None

        code_mp, _ = _issue_and_redeem_exclusive(c)
        resp_mp = c.post(
            f"/api/v1/public/codes/{code_mp}/warranty",
            files={
                "admin_email": (None, "buyer.multipart@gmail.com"),
                "note": (None, "multipart无图提交"),
            },
        )
        assert resp_mp.status_code == 200, resp_mp.text
        body_mp = resp_mp.json()
        assert body_mp["status"] == "completed"
        assert body_mp["warranty"]["status"] == "submitted"
        assert body_mp["warranty"]["has_screenshot"] is False
        assert body_mp["warranty"]["admin_email_masked"] == "buyer.multipart@gmail.com"
        assert len(mailer.sent) == 2
        assert all(m["attachment"] is False for m in mailer.sent)


def test_warranty_rejects_store_email_case_and_whitespace_insensitive(tmp_path: Path):
    app, _, _ = _build_app(tmp_path, tg_enabled=True, tg_target="100001")
    with TestClient(app) as c:
        code, store_email = _issue_and_redeem_exclusive(c)
        resp = c.post(
            f"/api/v1/public/codes/{code}/warranty",
            json={"admin_email": f"  {store_email.upper()}  "},
        )
        assert resp.status_code == 400
        payload = resp.json()
        assert payload["error_code"] == "WARRANTY_SAME_AS_STORE_EMAIL"
        assert "商店会员邮箱" in payload["message"]
        assert app.state.tg_forwarder.sent == []
        assert app.state.ledger.get_code(code)["status"] == "delivered_pending_warranty"


def test_warranty_legacy_screenshot_validation_and_authenticated_download(tmp_path: Path):
    app, _, _ = _build_app(tmp_path, tg_enabled=False)
    with TestClient(app) as c:
        code, _ = _issue_and_redeem_exclusive(c)
        empty = c.post(
            f"/api/v1/public/codes/{code}/warranty",
            data={"admin_email": "owner@gmail.com"},
            files={"screenshot": ("empty.png", b"", "image/png")},
        )
        assert empty.status_code == 422 and empty.json()["error_code"] == "SCREENSHOT_EMPTY"

        too_large = c.post(
            f"/api/v1/public/codes/{code}/warranty",
            data={"admin_email": "owner@gmail.com"},
            files={"screenshot": ("big.png", b"a" * (5 * 1024 * 1024 + 1), "image/png")},
        )
        assert too_large.status_code == 422 and too_large.json()["error_code"] == "SCREENSHOT_TOO_LARGE"

        bad_type = c.post(
            f"/api/v1/public/codes/{code}/warranty",
            data={"admin_email": "owner@gmail.com"},
            files={"screenshot": ("doc.txt", b"hello", "text/plain")},
        )
        assert bad_type.status_code == 422 and bad_type.json()["error_code"] == "INVALID_SCREENSHOT_TYPE"

        ok = c.post(
            f"/api/v1/public/codes/{code}/warranty",
            data={"admin_email": "owner@gmail.com", "note": "带图兼容"},
            files={"screenshot": ("proof.png", b"valid-png", "image/png")},
        )
        assert ok.status_code == 200
        assert ok.json()["warranty"]["has_screenshot"] is True
        assert c.get(f"/api/v1/admin/codes/{code}/warranty-screenshot").status_code == 401
        dl = c.get(f"/api/v1/admin/codes/{code}/warranty-screenshot", headers=ADMIN)
        assert dl.status_code == 200 and dl.content == b"valid-png"


def test_tg_auto_forward_success_transitions_and_is_idempotent(tmp_path: Path):
    tg = DryRunTelegramForwarder(enabled=True, target="900001")
    app, _, mailer = _build_app(tmp_path, tg_enabled=True, tg_target="900001", tg_forwarder=tg)
    with TestClient(app) as c:
        code, _ = _issue_and_redeem_exclusive(c)
        upstream_order = app.state.ledger.get_code(code)["upstream_order_code"]

        resp = c.post(
            f"/api/v1/public/codes/{code}/warranty",
            json={"admin_email": "buyer.auto@gmail.com", "note": "已拉商店号"},
        )
        assert resp.status_code == 200, resp.text
        pub = resp.json()
        assert pub["status"] == "completed"
        assert set(pub["warranty"]) == {"status", "admin_email_masked", "submitted_at", "has_screenshot", "note"}
        assert pub["warranty"]["status"] == "registered_upstream"
        assert pub["warranty"]["has_screenshot"] is False
        assert pub["warranty"]["admin_email_masked"] == "buyer.auto@gmail.com"
        assert pub["buyer_email_masked"] == "buyer.auto@gmail.com"
        assert "tg_message_id" not in resp.text
        assert "auto_forwarded" not in resp.text

        expected_template = format_warranty_forward_template(upstream_order, "buyer.auto@gmail.com")
        assert len(tg.sent) == 1
        assert tg.sent[0]["text"] == expected_template
        assert tg.sent[0]["target"] == "900001"
        assert "gửi kèm ảnh" not in tg.sent[0]["text"]

        detail = c.get(f"/api/v1/admin/codes/{code}", headers=ADMIN).json()
        assert detail["warranty_status"] == "registered_upstream"
        assert detail["display_status"] == "completed"
        assert detail["warranty"]["status"] == "registered_upstream"
        assert detail["warranty"]["auto_forwarded"] is True
        assert detail["warranty"]["tg_forward_status"] == "sent"
        assert detail["warranty"]["tg_message_id"] == tg.sent[0]["message_id"]
        assert detail["warranty"]["tg_sent_at"] == tg.sent[0]["sent_at"]
        assert detail["warranty"]["tg_error"] is None
        assert detail["warranty"]["forward_template"] == expected_template
        audit_reasons = [event["reason"] for event in detail["audit_events"]]
        assert "warranty_submitted" in audit_reasons
        assert "warranty_auto_forwarded" in audit_reasons
        assert any("自动 TG 报备" in mail["subject"] for mail in mailer.sent)

        overview = c.get("/api/v1/admin/overview", headers=ADMIN).json()
        assert overview["counts"]["pending_warranty_ack"] == 0
        assert overview["counts"]["manual_attention"] == 0
        assert overview["counts"]["completed"] == 1
        manual = c.get("/api/v1/admin/codes", headers=ADMIN, params={"status": "manual_attention"}).json()
        assert manual["items"] == []

        repeat_buyer = c.post(
            f"/api/v1/public/codes/{code}/warranty",
            json={"admin_email": "another@gmail.com"},
        )
        assert repeat_buyer.status_code == 409
        assert repeat_buyer.json()["error_code"] == "WARRANTY_LOCKED"

        repeat_admin = c.post(f"/api/v1/admin/codes/{code}/warranty-forward", headers=ADMIN)
        assert repeat_admin.status_code == 409
        assert repeat_admin.json()["error_code"] == "WARRANTY_LOCKED"
        assert len(tg.sent) == 1


def test_tg_forward_concurrent_submissions_send_only_once(tmp_path: Path):
    class SlowDryRunTG(DryRunTelegramForwarder):
        def send_text(self, text: str) -> dict[str, Any]:
            time.sleep(0.08)
            return super().send_text(text)

    tg = SlowDryRunTG(enabled=True, target="900001")
    app, _, _ = _build_app(tmp_path, tg_enabled=True, tg_target="900001", tg_forwarder=tg)
    with TestClient(app) as c:
        code, _ = _issue_and_redeem_exclusive(c)

    svc = app.state.service
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        fut1 = pool.submit(svc.warranty, code, "race.owner@gmail.com", None, "first", None, "")
        fut2 = pool.submit(svc.warranty, code, "race.owner@gmail.com", None, "second", None, "")
        res1, err1 = fut1.result()
        res2, err2 = fut2.result()

    assert sorted([err1 or "OK", err2 or "OK"]) == ["OK", "WARRANTY_LOCKED"]
    assert len(tg.sent) == 1


def test_tg_forward_failure_fallback_sanitizes_secrets_and_admin_retry_recovers(tmp_path: Path):
    fake_hash = "test_secret_api_hash_value_999"
    fake_session = "1AAABBBCCC_TEST_SESSION_TOKEN_XYZ"

    class FlakyTG:
        enabled = True
        target_configured = True
        is_ready = True
        api_hash = fake_hash
        session = fake_session

        def __init__(self) -> None:
            self.should_fail = True
            self.sent: list[str] = []

        def send_text(self, text: str) -> dict[str, Any]:
            if self.should_fail:
                raise RuntimeError(
                    f"Network failure\nusing api_hash={fake_hash} session={fake_session} details"
                )
            self.sent.append(text)
            return {"message_id": 7788, "sent_at": "2026-11-26T00:10:00+08:00", "target": "900001"}

    flaky_tg = FlakyTG()
    app, _, mailer = _build_app(
        tmp_path,
        tg_enabled=True,
        tg_target="900001",
        tg_api_id=123456,
        tg_api_hash=fake_hash,
        tg_session=fake_session,
        tg_forwarder=flaky_tg,
    )
    with TestClient(app) as c:
        code, _ = _issue_and_redeem_exclusive(c)
        upstream_order = app.state.ledger.get_code(code)["upstream_order_code"]

        resp = c.post(
            f"/api/v1/public/codes/{code}/warranty",
            json={"admin_email": "fallback.buyer@gmail.com", "note": "请保修"},
        )
        assert resp.status_code == 200, resp.text
        pub = resp.json()
        assert pub["status"] == "completed"
        assert pub["warranty"]["status"] == "submitted"
        assert fake_hash not in resp.text
        assert fake_session not in resp.text

        detail = c.get(f"/api/v1/admin/codes/{code}", headers=ADMIN).json()
        assert detail["warranty"]["status"] == "submitted"
        assert detail["warranty"]["auto_forwarded"] is False
        assert detail["warranty"]["tg_forward_status"] == "failed"
        assert detail["warranty"]["tg_message_id"] is None
        tg_error = detail["warranty"]["tg_error"]
        assert tg_error and "RuntimeError:" in tg_error
        assert fake_hash not in tg_error
        assert fake_session not in tg_error
        assert "[REDACTED]" in tg_error
        assert "\n" not in tg_error
        assert "warranty_tg_forward_failed" in [e["reason"] for e in detail["audit_events"]]

        assert len(mailer.sent) == 1
        alert_mail = mailer.sent[0]
        assert "失败" in alert_mail["subject"]
        assert code in alert_mail["body"]
        assert upstream_order in alert_mail["body"]
        assert "fallback.buyer@gmail.com" in alert_mail["body"]
        assert format_warranty_forward_template(upstream_order, "fallback.buyer@gmail.com") in alert_mail["body"]
        assert fake_hash not in alert_mail["body"]
        assert fake_session not in alert_mail["body"]

        overview = c.get("/api/v1/admin/overview", headers=ADMIN).json()
        assert overview["counts"]["pending_warranty_ack"] == 1
        assert overview["counts"]["manual_attention"] == 1
        assert overview["counts"]["completed"] == 0

        retry_fail = c.post(f"/api/v1/admin/codes/{code}/warranty-forward", headers=ADMIN)
        assert retry_fail.status_code == 503
        assert retry_fail.json()["error_code"] == "TG_FORWARD_FAILED"
        assert fake_hash not in retry_fail.text
        assert fake_session not in retry_fail.text

        flaky_tg.should_fail = False
        retry_ok = c.post(f"/api/v1/admin/codes/{code}/warranty-forward", headers=ADMIN)
        assert retry_ok.status_code == 200, retry_ok.text
        recovered = retry_ok.json()
        assert recovered["warranty"]["status"] == "registered_upstream"
        assert recovered["warranty"]["auto_forwarded"] is True
        assert recovered["warranty"]["tg_forward_status"] == "sent"
        assert recovered["warranty"]["tg_message_id"] == 7788
        assert recovered["warranty"]["tg_error"] is None
        assert recovered["display_status"] == "completed"
        assert len(flaky_tg.sent) == 1

        overview_after = c.get("/api/v1/admin/overview", headers=ADMIN).json()
        assert overview_after["counts"]["pending_warranty_ack"] == 0
        assert overview_after["counts"]["manual_attention"] == 0
        assert overview_after["counts"]["completed"] == 1


def test_admin_warranty_forward_errors_and_overview_redaction(tmp_path: Path):
    fake_hash = "super_secret_hash_do_not_leak"
    fake_session = "super_secret_session_do_not_leak"
    app, _, _ = _build_app(
        tmp_path,
        tg_enabled=False,
        tg_target="900002",
        tg_api_id=654321,
        tg_api_hash=fake_hash,
        tg_session=fake_session,
    )
    with TestClient(app) as c:
        overview_resp = c.get("/api/v1/admin/overview", headers=ADMIN)
        assert overview_resp.status_code == 200
        overview = overview_resp.json()
        assert overview["telegram_warranty"] == {
            "enabled": False,
            "ready": False,
            "target_configured": True,
        }
        assert fake_hash not in overview_resp.text
        assert fake_session not in overview_resp.text
        assert "900002" not in overview_resp.text

        assert c.post("/api/v1/admin/codes/U20E-NONE/warranty-forward").status_code == 401
        not_found = c.post("/api/v1/admin/codes/U20E-NONE/warranty-forward", headers=ADMIN)
        assert not_found.status_code == 404 and not_found.json()["error_code"] == "CODE_NOT_FOUND"

        shared_code = c.post(
            "/api/v1/admin/codes/issue",
            headers=ADMIN,
            json={"sku_key": "ultra_shared_slot", "channel": "taobao"},
        ).json()["code"]
        not_applicable = c.post(f"/api/v1/admin/codes/{shared_code}/warranty-forward", headers=ADMIN)
        assert not_applicable.status_code == 409 and not_applicable.json()["error_code"] == "WARRANTY_NOT_APPLICABLE"

        excl_code, _ = _issue_and_redeem_exclusive(c)
        not_submitted = c.post(f"/api/v1/admin/codes/{excl_code}/warranty-forward", headers=ADMIN)
        assert not_submitted.status_code == 409 and not_submitted.json()["error_code"] == "WARRANTY_NOT_ALLOWED"

        sub = c.post(
            f"/api/v1/public/codes/{excl_code}/warranty",
            json={"admin_email": "manual.retry@gmail.com"},
        )
        assert sub.status_code == 200
        not_configured = c.post(f"/api/v1/admin/codes/{excl_code}/warranty-forward", headers=ADMIN)
        assert not_configured.status_code == 503
        assert not_configured.json()["error_code"] == "TG_NOT_CONFIGURED"


def test_sanitize_tg_error_and_forwarder_entity_warmup_and_verify():
    long_msg = "x" * 300 + "\nsecret_hash\tsecret_session"
    sanitized = sanitize_tg_error(
        ValueError(long_msg),
        secrets=("secret_hash", "secret_session"),
    )
    assert sanitized.startswith("ValueError: ")
    assert "secret_hash" not in sanitized
    assert "secret_session" not in sanitized
    assert "\n" not in sanitized
    assert len(sanitized) <= 240

    class FakeTelethonClient:
        def __init__(self, *, authorized: bool = True, fail_first_entity: bool = False) -> None:
            self.authorized = authorized
            self.fail_first_entity = fail_first_entity
            self.entity_calls: list[Any] = []
            self.dialogs_calls: list[int] = []
            self.sent_messages: list[tuple[Any, str]] = []
            self.disconnected = False

        async def connect(self) -> None:
            return None

        async def is_user_authorized(self) -> bool:
            return self.authorized

        async def get_me(self) -> Any:
            return SimpleNamespace(id=111, username="shop_sender")

        async def get_entity(self, target: Any) -> Any:
            self.entity_calls.append(target)
            if self.fail_first_entity and len(self.entity_calls) == 1:
                raise ValueError("Could not find the input entity for PeerUser")
            return SimpleNamespace(id=999888, username="canboso_admin")

        async def get_dialogs(self, limit: int = 200) -> list[Any]:
            self.dialogs_calls.append(limit)
            return []

        async def send_message(self, entity: Any, text: str) -> Any:
            self.sent_messages.append((entity, text))
            return SimpleNamespace(id=4242)

        async def disconnect(self) -> None:
            self.disconnected = True

    created_clients: list[FakeTelethonClient] = []

    def factory_warmup() -> FakeTelethonClient:
        client = FakeTelethonClient(authorized=True, fail_first_entity=True)
        created_clients.append(client)
        return client

    fwd = TelegramWarrantyForwarder(
        enabled=True,
        api_id=12345,
        api_hash="hash_secret_1",
        session="session_secret_1",
        target="999888",
        timeout_seconds=10.0,
        min_interval_seconds=0.05,
        client_factory=factory_warmup,
    )
    assert fwd.is_ready is True
    res1 = fwd.send_text("hello 1")
    assert res1["message_id"] == 4242
    assert created_clients[0].entity_calls == [999888, 999888]
    assert created_clients[0].dialogs_calls == [200]
    assert created_clients[0].disconnected is True

    # Verify read-only check never sends messages
    verify_summary = fwd.verify_connection()
    assert verify_summary["ok"] is True
    assert verify_summary["me_id"] == 111
    assert verify_summary["target_id"] == 999888
    assert created_clients[-1].sent_messages == []
    assert created_clients[-1].disconnected is True

    # Verify running inside an active asyncio event loop works without nested-loop error
    async def _call_inside_loop() -> dict[str, Any]:
        return fwd.send_text("hello from running loop")

    res2 = asyncio.run(_call_inside_loop())
    assert res2["message_id"] == 4242

    # Verify min_interval_seconds pacing on consecutive sends
    fwd.send_text("hello pacing anchor")
    t0 = time.monotonic()
    res3 = fwd.send_text("hello paced")
    elapsed = time.monotonic() - t0
    assert res3["message_id"] == 4242
    assert elapsed >= 0.045

    # Unauthorized session raises TelegramForwardError and still disconnects
    unauth_client = FakeTelethonClient(authorized=False)
    fwd_unauth = TelegramWarrantyForwarder(
        enabled=True,
        api_id=12345,
        api_hash="hash_secret_2",
        session="session_secret_2",
        target="@shop_admin",
        min_interval_seconds=0.0,
        client_factory=lambda: unauth_client,
    )
    with pytest.raises(TelegramForwardError, match="not authorized"):
        fwd_unauth.send_text("should fail")
    assert unauth_client.disconnected is True

    # Secret leakage in exception from client is stripped by forwarder
    class FailingClient(FakeTelethonClient):
        async def send_message(self, entity: Any, text: str) -> Any:
            raise RuntimeError("boom hash_secret_3 session_secret_3")

    fail_client = FailingClient()
    fwd_fail = TelegramWarrantyForwarder(
        enabled=True,
        api_id=12345,
        api_hash="hash_secret_3",
        session="session_secret_3",
        target="@shop_admin",
        min_interval_seconds=0.0,
        client_factory=lambda: fail_client,
    )
    with pytest.raises(TelegramForwardError) as exc_info:
        fwd_fail.send_text("trigger failure")
    assert "hash_secret_3" not in str(exc_info.value)
    assert "session_secret_3" not in str(exc_info.value)
    assert "[REDACTED]" in str(exc_info.value)
    assert fail_client.disconnected is True


def test_tg_login_verify_only_cli(tmp_path: Path, monkeypatch, capsys):
    from backend import tg_login

    tg_keys = (
        "PLAN2_CONFIG_FILE",
        "PLAN2_TG_WARRANTY_ENABLED",
        "PLAN2_TG_API_ID",
        "PLAN2_TG_API_HASH",
        "PLAN2_TG_SESSION",
        "PLAN2_TG_ADMIN_TARGET",
        "PLAN2_TG_TIMEOUT_SECONDS",
    )
    for key in tg_keys:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(tg_login.os, "environ", tg_login.os.environ.copy())

    empty_env = tmp_path / "empty.env"
    empty_env.write_text("PLAN2_TG_API_ID=\n", encoding="utf-8")
    exit_missing = tg_login.main(["--verify-only", "--env-file", str(empty_env)])
    assert exit_missing == 1
    captured_missing = capsys.readouterr()
    assert "PLAN2_TG_API_ID" in captured_missing.err

    valid_env = tmp_path / "valid.env"
    valid_env.write_text(
        "PLAN2_TG_API_ID=123456\n"
        "PLAN2_TG_API_HASH=dummy_hash_for_cli_test\n"
        "PLAN2_TG_SESSION=dummy_session_for_cli_test\n"
        "PLAN2_TG_ADMIN_TARGET=998877\n",
        encoding="utf-8",
    )

    def fake_verify(self):
        return {
            "ok": True,
            "mode": "live",
            "target": self.target,
            "me_id": 100,
            "me_username": "sender_bot",
            "target_id": 998877,
            "target_type": "User",
            "target_username": "admin_user",
        }

    monkeypatch.setattr(TelegramWarrantyForwarder, "verify_connection", fake_verify)
    exit_ok = tg_login.main(["--verify-only", "--env-file", str(valid_env)])
    assert exit_ok == 0
    captured_ok = capsys.readouterr()
    assert '"ok": true' in captured_ok.out
    assert "dummy_hash_for_cli_test" not in captured_ok.out
    assert "dummy_session_for_cli_test" not in captured_ok.out


class _FakeKeyboard:
    def __init__(self, page: "_FakeWebPage") -> None:
        self.page = page
        self.events: list[tuple[str, str]] = []

    async def press(self, key: str) -> None:
        self.events.append(("press", key))
        if key == "Backspace":
            self.page.composer_text = ""
        elif key == "Shift+Enter":
            self.page.composer_text += "\n"

    async def insert_text(self, text: str) -> None:
        self.events.append(("insert_text", text))
        self.page.composer_text += text


class _FakeLocator:
    def __init__(self, page: "_FakeWebPage", selector: str) -> None:
        self.page = page
        self.selector = selector

    @property
    def first(self) -> "_FakeLocator":
        return self

    async def count(self) -> int:
        return 1

    async def click(self, **kwargs: Any) -> None:
        self.page.clicks.append(self.selector)
        if "btn-send" in self.selector:
            self.page.sent_payloads.append(self.page.composer_text)
            self.page.composer_text = ""
            self.page.send_clicked = True


class _FakeWebPage:
    def __init__(
        self,
        *,
        logged_in: bool = True,
        target_peer: str = "998877",
        active_peer: str = "998877",
        before_mid: int = 11550,
        confirmed_mid: int = 11565,
        delivery_error: bool = False,
        mismatch_before_click: bool = False,
        stuck_draft: bool = False,
        corrupt_text_before_click: bool = False,
    ) -> None:
        self.logged_in = logged_in
        self.target_peer = target_peer
        self.active_peer = active_peer
        self.before_mid = before_mid
        self.confirmed_mid = confirmed_mid
        self.delivery_error = delivery_error
        self.mismatch_before_click = mismatch_before_click
        self.stuck_draft = stuck_draft
        self.corrupt_text_before_click = corrupt_text_before_click
        self.composer_text = ""
        self.clicks: list[str] = []
        self.sent_payloads: list[str] = []
        self.send_clicked = False
        self.poll_after_send = 0
        self.keyboard = _FakeKeyboard(self)

    async def goto(self, url: str, **kwargs: Any) -> None:
        self.last_url = url

    async def wait_for_timeout(self, ms: int) -> None:
        return None

    def locator(self, selector: str) -> _FakeLocator:
        return _FakeLocator(self, selector)

    async def evaluate(self, script: str, arg: Any = None) -> Any:
        if "hasLoginPrompt" in script:
            return {
                "hasAuth": self.logged_in,
                "inChats": self.logged_in,
                "authVisible": not self.logged_in,
                "hasLoginPrompt": not self.logged_in,
                "meId": 100 if self.logged_in else None,
            }
        if ".chatlist a.chatlist-chat')" in script:
            return True
        if "el.click()" in script:
            return True
        if "window.location.hash" in script:
            return None
        if "composerVisible" in script:
            return {
                "hash": f"#{self.active_peer}",
                "peerId": self.active_peer,
                "peerTitle": "Admin Peer",
                "composerVisible": True,
            }
        if "btnReady:" in script:
            assert isinstance(arg, dict)
            expected_peer = str(arg.get("expectedPeer") or "")
            expected_norm = str(arg.get("expectedNorm") or "")
            actual_norm = " ".join(self.composer_text.split())
            if self.corrupt_text_before_click:
                actual_norm = "stale draft " + actual_norm
            return {
                "peerMatch": (not self.mismatch_before_click) and (self.active_peer == expected_peer),
                "textLen": len(actual_norm),
                "textMatch": bool(expected_norm) and actual_norm == expected_norm,
                "btnReady": bool(actual_norm),
                "maxMid": self.before_mid,
                "errorMids": [],
            }
        if "allCount" in script:
            return {"maxMid": self.before_mid, "allCount": 3, "errorMids": []}
        if "innerText || '').trim().length)" in script:
            return 5 if self.stuck_draft else len(self.composer_text.strip())
        if "let maxMid = 0;" in script:
            return self.before_mid
        if "peer-title')?.getAttribute('data-peer-id')" in script:
            return self.active_peer
        if "confirmedMid" in script:
            self.poll_after_send += 1
            assert isinstance(arg, dict)
            assert int(arg.get("minMid", -1)) == self.before_mid
            assert isinstance(arg.get("requiredTokens"), list) and len(arg["requiredTokens"]) >= 1
            if self.delivery_error:
                return {"confirmedMid": 0, "hasError": True, "remainingDraftLen": 0}
            if self.poll_after_send == 1:
                return {"confirmedMid": 0, "hasError": False, "remainingDraftLen": 0}
            return {
                "confirmedMid": self.confirmed_mid if self.send_clicked else 0,
                "hasError": False,
                "remainingDraftLen": 0,
            }
        raise AssertionError(f"Unexpected evaluate script: {script[:80]}")


def _page_ctx_factory(page: _FakeWebPage):
    class _Ctx:
        async def __aenter__(self) -> _FakeWebPage:
            return page

        async def __aexit__(self, exc_type, exc, tb) -> None:
            return None

    return _Ctx


def test_build_telegram_forwarder_transport_selection(tmp_path: Path):
    profile_dir = tmp_path / "tg_web_profile"
    profile_dir.mkdir()

    dry_settings = Settings(
        execution_mode="dry_run",
        tg_warranty_enabled=True,
        tg_transport="web",
        tg_web_profile_dir=str(profile_dir),
        tg_admin_target="998877",
    )
    assert isinstance(build_telegram_forwarder(dry_settings), DryRunTelegramForwarder)

    auto_web_settings = Settings(
        execution_mode="live",
        tg_warranty_enabled=True,
        tg_transport="auto",
        tg_web_profile_dir=str(profile_dir),
        tg_admin_target="998877",
        tg_timeout_seconds=45.0,
    )
    assert resolve_tg_transport(auto_web_settings) == "web"
    web_fwd = build_telegram_forwarder(auto_web_settings)
    assert isinstance(web_fwd, PlaywrightTelegramWebForwarder)
    assert web_fwd.is_ready is True
    assert web_fwd.timeout_seconds == 45.0

    low_timeout_web_settings = Settings(
        execution_mode="live",
        tg_warranty_enabled=True,
        tg_transport="web",
        tg_web_profile_dir=str(profile_dir),
        tg_admin_target="998877",
        tg_timeout_seconds=15.0,
    )
    low_timeout_web_fwd = build_telegram_forwarder(low_timeout_web_settings)
    assert isinstance(low_timeout_web_fwd, PlaywrightTelegramWebForwarder)
    assert low_timeout_web_fwd.timeout_seconds == 30.0
    assert normalize_web_timeout_seconds(None) == 45.0
    assert normalize_web_timeout_seconds(0) == 45.0
    assert normalize_web_timeout_seconds(15) == 30.0
    assert normalize_web_timeout_seconds(60) == 60.0

    auto_telethon_settings = Settings(
        execution_mode="live",
        tg_warranty_enabled=True,
        tg_transport="auto",
        tg_api_id=123456,
        tg_api_hash="hash_value",
        tg_session="session_value",
        tg_web_profile_dir=str(profile_dir),
        tg_admin_target="998877",
    )
    assert resolve_tg_transport(auto_telethon_settings) == "telethon"
    assert isinstance(build_telegram_forwarder(auto_telethon_settings), TelegramWarrantyForwarder)

    missing_profile_fwd = PlaywrightTelegramWebForwarder(
        enabled=True,
        profile_dir=str(tmp_path / "does_not_exist"),
        target="998877",
    )
    assert missing_profile_fwd.is_ready is False

    username_target_fwd = PlaywrightTelegramWebForwarder(
        enabled=True,
        profile_dir=str(profile_dir),
        target="@admin_handle",
    )
    assert username_target_fwd.is_ready is False
    with pytest.raises(TelegramForwardError, match="numeric peerId"):
        username_target_fwd.send_text("hello")


def test_playwright_web_forwarder_send_verify_and_guards(tmp_path: Path):
    profile_dir = tmp_path / "tg_web_profile"
    profile_dir.mkdir()

    ok_page = _FakeWebPage(before_mid=11550, confirmed_mid=11588)
    fwd = PlaywrightTelegramWebForwarder(
        enabled=True,
        profile_dir=str(profile_dir),
        target="998877",
        timeout_seconds=10.0,
        min_interval_seconds=0.0,
        page_factory=_page_ctx_factory(ok_page),
    )

    verified = fwd.verify_connection()
    assert verified["ok"] is True
    assert verified["transport"] == "web"
    assert verified["target_id"] == "998877"
    assert ok_page.last_url == "https://web.telegram.org/k/#998877"
    assert ok_page.sent_payloads == []

    vn_text = format_warranty_forward_template("CAN-9901", "buyer.demo@gmail.com")
    sent = fwd.send_text(vn_text)
    assert sent["message_id"] == 11588
    assert sent["target"] == "998877"
    assert ok_page.sent_payloads == [vn_text]
    assert ("press", "Shift+Enter") in ok_page.keyboard.events

    logged_out_fwd = PlaywrightTelegramWebForwarder(
        enabled=True,
        profile_dir=str(profile_dir),
        target="998877",
        timeout_seconds=5.0,
        min_interval_seconds=0.0,
        page_factory=_page_ctx_factory(_FakeWebPage(logged_in=False)),
    )
    with pytest.raises(TelegramForwardError, match="not logged in"):
        logged_out_fwd.verify_connection()

    mismatch_page = _FakeWebPage(mismatch_before_click=True)
    mismatch_fwd = PlaywrightTelegramWebForwarder(
        enabled=True,
        profile_dir=str(profile_dir),
        target="998877",
        timeout_seconds=5.0,
        min_interval_seconds=0.0,
        page_factory=_page_ctx_factory(mismatch_page),
    )
    with pytest.raises(TelegramForwardError, match="peer mismatch"):
        mismatch_fwd.send_text("test")
    assert mismatch_page.sent_payloads == []

    err_fwd = PlaywrightTelegramWebForwarder(
        enabled=True,
        profile_dir=str(profile_dir),
        target="998877",
        timeout_seconds=5.0,
        min_interval_seconds=0.0,
        page_factory=_page_ctx_factory(_FakeWebPage(delivery_error=True)),
    )
    with pytest.raises(TelegramForwardError, match="failed to deliver"):
        err_fwd.send_text("test")

    stuck_page = _FakeWebPage(stuck_draft=True)
    stuck_fwd = PlaywrightTelegramWebForwarder(
        enabled=True,
        profile_dir=str(profile_dir),
        target="998877",
        timeout_seconds=5.0,
        min_interval_seconds=0.0,
        page_factory=_page_ctx_factory(stuck_page),
    )
    with pytest.raises(TelegramForwardError, match="could not be cleared"):
        stuck_fwd.send_text("test")
    assert stuck_page.sent_payloads == []

    corrupt_page = _FakeWebPage(corrupt_text_before_click=True)
    corrupt_fwd = PlaywrightTelegramWebForwarder(
        enabled=True,
        profile_dir=str(profile_dir),
        target="998877",
        timeout_seconds=5.0,
        min_interval_seconds=0.0,
        page_factory=_page_ctx_factory(corrupt_page),
    )
    with pytest.raises(TelegramForwardError, match="text mismatch"):
        corrupt_fwd.send_text("test")
    assert corrupt_page.sent_payloads == []


def test_tg_login_verify_only_web_transport(tmp_path: Path, monkeypatch, capsys):
    from backend import tg_login

    tg_keys = (
        "PLAN2_CONFIG_FILE",
        "PLAN2_TG_WARRANTY_ENABLED",
        "PLAN2_TG_TRANSPORT",
        "PLAN2_TG_API_ID",
        "PLAN2_TG_API_HASH",
        "PLAN2_TG_SESSION",
        "PLAN2_TG_WEB_PROFILE_DIR",
        "PLAN2_TG_WEB_URL",
        "PLAN2_TG_ADMIN_TARGET",
        "PLAN2_TG_TIMEOUT_SECONDS",
    )
    for key in tg_keys:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(tg_login.os, "environ", tg_login.os.environ.copy())

    profile_dir = tmp_path / "tg_web_profile"
    profile_dir.mkdir()

    missing_env = tmp_path / "web_missing.env"
    missing_env.write_text(
        "PLAN2_TG_TRANSPORT=web\n"
        f"PLAN2_TG_WEB_PROFILE_DIR={tmp_path / 'absent'}\n"
        "PLAN2_TG_ADMIN_TARGET=998877\n",
        encoding="utf-8",
    )
    assert tg_login.main(["--verify-only", "--env-file", str(missing_env)]) == 1
    assert "不存在" in capsys.readouterr().err

    tg_login.os.environ.pop("PLAN2_TG_WEB_PROFILE_DIR", None)

    valid_env = tmp_path / "web_valid.env"
    valid_env.write_text(
        "PLAN2_TG_TRANSPORT=web\n"
        f"PLAN2_TG_WEB_PROFILE_DIR={profile_dir}\n"
        "PLAN2_TG_ADMIN_TARGET=998877\n",
        encoding="utf-8",
    )

    def fake_web_verify(self):
        return {
            "ok": True,
            "mode": "live",
            "transport": "web",
            "target": self.target,
            "me_id": 100,
            "target_id": "998877",
            "target_title": "Admin",
            "composer_ready": True,
        }

    monkeypatch.setattr(PlaywrightTelegramWebForwarder, "verify_connection", fake_web_verify)
    assert tg_login.main(["--verify-only", "--env-file", str(valid_env)]) == 0
    out = capsys.readouterr().out
    assert '"transport": "web"' in out
    assert '"ok": true' in out

    assert tg_login.main(["--env-file", str(valid_env)]) == 1
    assert "--verify-only" in capsys.readouterr().err


def test_tg_login_verify_only_web_enforces_timeout_floor(tmp_path: Path, monkeypatch, capsys):
    from backend import tg_login

    tg_keys = (
        "PLAN2_CONFIG_FILE",
        "PLAN2_TG_WARRANTY_ENABLED",
        "PLAN2_TG_TRANSPORT",
        "PLAN2_TG_API_ID",
        "PLAN2_TG_API_HASH",
        "PLAN2_TG_SESSION",
        "PLAN2_TG_WEB_PROFILE_DIR",
        "PLAN2_TG_WEB_URL",
        "PLAN2_TG_ADMIN_TARGET",
        "PLAN2_TG_TIMEOUT_SECONDS",
    )
    for key in tg_keys:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(tg_login.os, "environ", tg_login.os.environ.copy())

    profile_dir = tmp_path / "tg_web_profile"
    profile_dir.mkdir()

    recorded_timeouts: list[float] = []

    def fake_web_verify(self):
        recorded_timeouts.append(self.timeout_seconds)
        return {
            "ok": True,
            "mode": "live",
            "transport": "web",
            "target": self.target,
            "me_id": 100,
            "target_id": "998877",
            "target_title": "Admin",
            "composer_ready": True,
        }

    monkeypatch.setattr(PlaywrightTelegramWebForwarder, "verify_connection", fake_web_verify)

    low_timeout_env = tmp_path / "web_low_timeout.env"
    low_timeout_env.write_text(
        "PLAN2_TG_TRANSPORT=web\n"
        f"PLAN2_TG_WEB_PROFILE_DIR={profile_dir}\n"
        "PLAN2_TG_ADMIN_TARGET=998877\n"
        "PLAN2_TG_TIMEOUT_SECONDS=15\n",
        encoding="utf-8",
    )
    assert tg_login.main(["--verify-only", "--env-file", str(low_timeout_env)]) == 0
    capsys.readouterr()
    assert recorded_timeouts == [30.0]

    tg_login.os.environ.pop("PLAN2_TG_TIMEOUT_SECONDS", None)
    high_timeout_env = tmp_path / "web_high_timeout.env"
    high_timeout_env.write_text(
        "PLAN2_TG_TRANSPORT=web\n"
        f"PLAN2_TG_WEB_PROFILE_DIR={profile_dir}\n"
        "PLAN2_TG_ADMIN_TARGET=998877\n"
        "PLAN2_TG_TIMEOUT_SECONDS=60\n",
        encoding="utf-8",
    )
    assert tg_login.main(["--verify-only", "--env-file", str(high_timeout_env)]) == 0
    capsys.readouterr()
    assert recorded_timeouts == [30.0, 60.0]


def test_build_playwright_env_isolates_fallback_dirs_by_user_or_uid(tmp_path: Path, monkeypatch):
    from backend import telegram_forwarder

    env_keys = (
        "HOME",
        "XDG_CONFIG_HOME",
        "XDG_CACHE_HOME",
        "XDG_DATA_HOME",
        "XDG_RUNTIME_DIR",
        "USERNAME",
        "USER",
        "LOGNAME",
        "LNAME",
    )
    for key in env_keys:
        monkeypatch.delenv(key, raising=False)

    posix_tmp = tmp_path / "posix_tmp"
    posix_tmp.mkdir()
    unwritable_dir = tmp_path / "missing_home"
    chmod_calls: list[tuple[str, int]] = []

    def fake_chmod(path: str, mode: int) -> None:
        chmod_calls.append((path, mode))

    with monkeypatch.context() as mp_ctx:
        mp_ctx.setenv("HOME", str(unwritable_dir))
        mp_ctx.setenv("XDG_CONFIG_HOME", str(tmp_path / "missing_cfg"))
        mp_ctx.setattr(telegram_forwarder.tempfile, "gettempdir", lambda: str(posix_tmp))
        mp_ctx.setattr(telegram_forwarder.os, "getuid", lambda: 1042, raising=False)
        mp_ctx.setattr(telegram_forwarder.os, "name", "posix")
        mp_ctx.setattr(telegram_forwarder.os, "chmod", fake_chmod)
        posix_env = _build_playwright_env()

    expected_posix_root = posix_tmp / "plan2-pw-1042"
    assert Path(posix_env["HOME"]) == expected_posix_root
    assert expected_posix_root.is_dir()
    expected_subdirs = {
        "XDG_CONFIG_HOME": ".config",
        "XDG_CACHE_HOME": ".cache",
        "XDG_DATA_HOME": ".local-share",
        "XDG_RUNTIME_DIR": ".runtime",
    }
    for key, subdir in expected_subdirs.items():
        target_dir = expected_posix_root / subdir
        assert Path(posix_env[key]) == target_dir
        assert target_dir.is_dir()
    assert (str(expected_posix_root), 0o700) in chmod_calls
    assert (str(expected_posix_root / ".runtime"), 0o700) in chmod_calls

    def failing_chmod(path: str, mode: int) -> None:
        raise PermissionError("chmod denied")

    with monkeypatch.context() as mp_ctx:
        mp_ctx.setattr(telegram_forwarder.tempfile, "gettempdir", lambda: str(posix_tmp))
        mp_ctx.setattr(telegram_forwarder.os, "getuid", lambda: 1042, raising=False)
        mp_ctx.setattr(telegram_forwarder.os, "name", "posix")
        mp_ctx.setattr(telegram_forwarder.os, "chmod", failing_chmod)
        tolerated_env = _build_playwright_env()
    assert Path(tolerated_env["HOME"]) == expected_posix_root

    win_tmp = tmp_path / "win_tmp"
    win_tmp.mkdir()
    with monkeypatch.context() as mp_ctx:
        mp_ctx.delattr(telegram_forwarder.os, "getuid", raising=False)
        mp_ctx.setattr(telegram_forwarder.tempfile, "gettempdir", lambda: str(win_tmp))
        mp_ctx.setattr(telegram_forwarder.getpass, "getuser", lambda: "CORP\\Alice Smith")
        win_env = _build_playwright_env()

    expected_win_root = win_tmp / "plan2-pw-CORP_Alice_Smith"
    assert Path(win_env["HOME"]) == expected_win_root
    assert expected_win_root.is_dir()
    for key, subdir in expected_subdirs.items():
        target_dir = expected_win_root / subdir
        assert Path(win_env[key]) == target_dir
        assert target_dir.is_dir()

    def raise_getuser() -> str:
        raise RuntimeError("no user")

    with monkeypatch.context() as mp_ctx:
        mp_ctx.delattr(telegram_forwarder.os, "getuid", raising=False)
        mp_ctx.setattr(telegram_forwarder.tempfile, "gettempdir", lambda: str(win_tmp))
        mp_ctx.setattr(telegram_forwarder.getpass, "getuser", raise_getuser)
        mp_ctx.setenv("USERNAME", "ops.bot@host")
        env_user_fallback = _build_playwright_env()
    assert Path(env_user_fallback["HOME"]) == win_tmp / "plan2-pw-ops_bot_host"

    with monkeypatch.context() as mp_ctx:
        mp_ctx.delattr(telegram_forwarder.os, "getuid", raising=False)
        mp_ctx.setattr(telegram_forwarder.tempfile, "gettempdir", lambda: str(win_tmp))
        mp_ctx.setattr(telegram_forwarder.getpass, "getuser", raise_getuser)
        default_env = _build_playwright_env()
    expected_default_root = win_tmp / "plan2-pw-default"
    assert Path(default_env["HOME"]) == expected_default_root
    assert expected_default_root.is_dir()
    assert (expected_default_root / ".runtime").is_dir()

    writable_tmp = tmp_path / "writable_tmp"
    writable_tmp.mkdir()
    existing_dirs = {}
    for key in ("HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR"):
        dir_path = tmp_path / f"existing_{key.lower()}"
        dir_path.mkdir()
        existing_dirs[key] = str(dir_path)
    with monkeypatch.context() as mp_ctx:
        mp_ctx.setattr(telegram_forwarder.tempfile, "gettempdir", lambda: str(writable_tmp))
        for key, dir_value in existing_dirs.items():
            mp_ctx.setenv(key, dir_value)
        preserved_env = _build_playwright_env()
    for key, dir_value in existing_dirs.items():
        assert preserved_env[key] == dir_value
    assert list(writable_tmp.iterdir()) == []


def test_processing_notice_is_not_a_delivery():
    order = "ORDERDEMO123456"
    notice = "卖家正在处理您的订单，将为您交付 1 个账号。\n您可以在购买记录中查看订单详情和状态。"
    for messages in (
        [{"id": 1, "text": f"{order}\n{notice}"}],
        [{"id": 1, "text": f"{order} 已完成"}, {"id": 2, "text": notice}],
        [{"id": 1, "text": f"{order}\n账号准备中\n请稍后查看"}],
    ):
        assert extract_bot_order_delivery(messages, order) is None

    valid = "demo@example.com|Example123"
    # A recent acknowledgement must not hide an older completed delivery.
    hit = extract_bot_order_delivery(
        [{"id": 1, "text": f"{order} 已完成"}, {"id": 2, "text": valid},
         {"id": 3, "text": f"{order}\n{notice}"}],
        order,
    )
    assert hit and hit["credential_text"] == valid
    hit = extract_bot_order_delivery(
        [{"id": 1, "text": f"{order} 已完成"}, {"id": 2, "text": valid + "\n您可以在购买记录中查看订单详情。"}],
        order,
    )
    assert hit and hit["credential_text"] == valid


def test_clean_bot_credential_text_and_extract_bot_order_delivery():
    assert clean_bot_credential_text("  copy\r\nuser@example.com | Pass!123 | KEY2FA  \r\n") == (
        "user@example.com | Pass!123 | KEY2FA"
    )
    assert clean_bot_credential_text("COPY user@example.com | Pass!123") == "user@example.com | Pass!123"
    assert clean_bot_credential_text("   copy   \n   ") == ""

    two_bubble = extract_bot_order_delivery(
        [
            {"id": 25085, "is_out": True, "text": "/find ORDERDEMO123456", "code_blocks": []},
            {
                "id": 25086,
                "is_out": False,
                "text": "✅ Your order ORDERDEMO123456 is completed! Account details below:",
                "code_blocks": [],
            },
            {
                "id": 25087,
                "is_out": False,
                "text": "copy\npro.buyer@example.com | ProPass!2026 | JBSWY3DPEHPK3PXP",
                "code_blocks": ["copy\npro.buyer@example.com | ProPass!2026 | JBSWY3DPEHPK3PXP"],
            },
        ],
        "orderdemo123456",
    )
    assert two_bubble is not None
    assert two_bubble["order_code"] == "ORDERDEMO123456"
    assert two_bubble["credential_text"] == "pro.buyer@example.com | ProPass!2026 | JBSWY3DPEHPK3PXP"
    assert two_bubble["order_message_id"] == 25086
    assert two_bubble["delivery_message_id"] == 25087
    assert two_bubble["source"] == "code_block"

    inline_hit = extract_bot_order_delivery(
        [
            {
                "id": 26001,
                "is_out": False,
                "text": "🎉 Order ORDERINLINE8888 completed\nYour account: inline@example.com | Pass!88 | TOTPINLINE88",
                "code_blocks": [],
            }
        ],
        "ORDERINLINE8888",
    )
    assert inline_hit is not None
    assert inline_hit["credential_text"] == "inline@example.com | Pass!88 | TOTPINLINE88"
    assert inline_hit["order_message_id"] == 26001
    assert inline_hit["delivery_message_id"] == 26001
    assert inline_hit["source"] == "inline"

    english_word_in_cred = extract_bot_order_delivery(
        [
            {
                "id": 26100,
                "is_out": False,
                "text": "Order ORDERWORDS99999 completed",
                "code_blocks": [],
            },
            {
                "id": 26101,
                "is_out": False,
                "text": "pending.user@example.com | FailedPass!9 | REFUND2FAKEY",
                "code_blocks": [],
            },
        ],
        "ORDERWORDS99999",
    )
    assert english_word_in_cred is not None
    assert english_word_in_cred["credential_text"] == "pending.user@example.com | FailedPass!9 | REFUND2FAKEY"

    assert (
        extract_bot_order_delivery(
            [
                {"id": 10, "is_out": True, "text": "Order ORDEROUTONLY123 completed", "code_blocks": []},
                {"id": 11, "is_out": False, "text": "out@example.com | Pass!1 | KEY1", "code_blocks": []},
            ],
            "ORDEROUTONLY123",
        )
        is None
    )
    assert (
        extract_bot_order_delivery(
            [
                {"id": 20, "is_out": False, "text": "Order ORDERBOUNDARY11 completed", "code_blocks": []},
                {"id": 21, "is_out": False, "text": "Order ORDEROTHER99999 completed", "code_blocks": []},
                {"id": 22, "is_out": False, "text": "wrong@example.com | Pass!2 | KEY2", "code_blocks": []},
            ],
            "ORDERBOUNDARY11",
        )
        is None
    )
    assert (
        extract_bot_order_delivery(
            [
                {
                    "id": 30,
                    "is_out": False,
                    "text": "找到 1 个与 ORDERFIND123456 相关的订单\n状态：已完成",
                    "code_blocks": [],
                },
                {"id": 31, "is_out": False, "text": "no@example.com | Pass!3 | KEY3", "code_blocks": []},
            ],
            "ORDERFIND123456",
        )
        is None
    )
    assert (
        extract_bot_order_delivery(
            [
                {
                    "id": 32,
                    "is_out": False,
                    "text": "Found 1 matching order for ORDERFIND789012\nStatus: completed",
                    "code_blocks": [],
                },
                {"id": 33, "is_out": False, "text": "no2@example.com | Pass!3 | KEY3", "code_blocks": []},
            ],
            "ORDERFIND789012",
        )
        is None
    )
    assert (
        extract_bot_order_delivery(
            [
                {"id": 40, "is_out": False, "text": "Order ORDERPENDING111 is still pending", "code_blocks": []},
                {"id": 41, "is_out": False, "text": "notready@example.com | Pass!4 | KEY4", "code_blocks": []},
            ],
            "ORDERPENDING111",
        )
        is None
    )


def test_bot_delivery_readiness_decoupled_from_warranty_toggle(tmp_path: Path, monkeypatch):
    profile_dir = tmp_path / "tg_web_profile"
    profile_dir.mkdir()

    monkeypatch.setenv("PLAN2_TG_BOT_DELIVERY_ENABLED", "true")
    monkeypatch.setenv("PLAN2_TG_BOT_TARGET", "7766554433")
    env_settings = Settings.from_env()
    assert env_settings.tg_bot_delivery_enabled is True
    assert env_settings.tg_bot_target == "7766554433"

    dry_fwd = build_telegram_forwarder(
        Settings(
            execution_mode="dry_run",
            tg_warranty_enabled=False,
            tg_admin_target="",
            tg_bot_delivery_enabled=True,
            tg_bot_target="7766554433",
        )
    )
    assert isinstance(dry_fwd, DryRunTelegramForwarder)
    assert dry_fwd.is_ready is False
    assert dry_fwd.bot_delivery_ready is True
    assert dry_fwd.fetch_order_delivery("ORDERMISSING1") is None
    dry_fwd.bot_deliveries["ORDERDRYHIT01"] = "dry@example.com | DryPass!1 | DRY2FA"
    dry_hit = dry_fwd.fetch_order_delivery("orderdryhit01")
    assert dry_hit is not None
    assert dry_hit["credential_text"] == "dry@example.com | DryPass!1 | DRY2FA"

    telethon_fwd = build_telegram_forwarder(
        Settings(
            execution_mode="live",
            tg_transport="telethon",
            tg_warranty_enabled=False,
            tg_admin_target="",
            tg_api_id=123456,
            tg_api_hash="hash-secret-value",
            tg_session="session-secret-value",
            tg_bot_delivery_enabled=True,
            tg_bot_target="@bot_handle_demo",
        )
    )
    assert isinstance(telethon_fwd, TelegramWarrantyForwarder)
    assert telethon_fwd.is_ready is False
    assert telethon_fwd.bot_delivery_ready is True

    web_fwd = build_telegram_forwarder(
        Settings(
            execution_mode="live",
            tg_transport="web",
            tg_warranty_enabled=False,
            tg_admin_target="",
            tg_web_profile_dir=str(profile_dir),
            tg_bot_delivery_enabled=True,
            tg_bot_target="7766554433",
        )
    )
    assert isinstance(web_fwd, PlaywrightTelegramWebForwarder)
    assert web_fwd.is_ready is False
    assert web_fwd.bot_delivery_ready is True

    bad_web_fwd = build_telegram_forwarder(
        Settings(
            execution_mode="live",
            tg_transport="web",
            tg_warranty_enabled=False,
            tg_web_profile_dir=str(profile_dir),
            tg_bot_delivery_enabled=True,
            tg_bot_target="@non_numeric_bot",
        )
    )
    assert isinstance(bad_web_fwd, PlaywrightTelegramWebForwarder)
    assert bad_web_fwd.bot_delivery_ready is False
    with pytest.raises(TelegramForwardError, match="numeric peerId"):
        bad_web_fwd.fetch_order_delivery("ORDERDEMO123456")


def test_telethon_fetch_order_delivery_search_neighbors_and_recent_fallback():
    class _FakeTelethonClient:
        def __init__(self, *, authorized: bool = True, use_recent_fallback: bool = False) -> None:
            self.authorized = authorized
            self.use_recent_fallback = use_recent_fallback
            self.calls: list[dict[str, Any]] = []

        async def connect(self) -> None:
            return None

        async def disconnect(self) -> None:
            return None

        async def is_user_authorized(self) -> bool:
            return self.authorized

        async def get_entity(self, target: Any) -> Any:
            return SimpleNamespace(id=7766554433, title="Demo Bot")

        async def get_messages(self, entity: Any, **kwargs: Any) -> list[Any]:
            self.calls.append(kwargs)
            if "search" in kwargs:
                if self.use_recent_fallback:
                    return []
                return [
                    SimpleNamespace(
                        id=500,
                        out=False,
                        raw_text="✅ Order ORDERTELE500001 completed!",
                    )
                ]
            if kwargs.get("min_id") == 500 and kwargs.get("reverse") is True:
                return [
                    SimpleNamespace(
                        id=509,
                        out=False,
                        raw_text="tele@example.com | TelePass!501 | TELE2FA501",
                    )
                ]
            return [
                SimpleNamespace(id=600, out=False, raw_text="✅ Order ORDERFALLBACK600 completed!"),
                SimpleNamespace(id=601, out=False, raw_text="fb@example.com | FbPass!601 | FB2FA601"),
            ]

    client_hit = _FakeTelethonClient()
    fwd_hit = TelegramWarrantyForwarder(
        enabled=False,
        api_id=123456,
        api_hash="secret-hash",
        session="secret-session",
        target="",
        bot_delivery_enabled=True,
        bot_target="7766554433",
        client_factory=lambda: client_hit,
    )
    result = fwd_hit.fetch_order_delivery("ORDERTELE500001")
    assert result is not None
    assert result["credential_text"] == "tele@example.com | TelePass!501 | TELE2FA501"
    assert result["order_message_id"] == 500
    assert result["delivery_message_id"] == 509
    assert result["target"] == "7766554433"
    assert result["fetched_at"]
    assert any(
        call.get("min_id") == 500 and call.get("reverse") is True and call.get("limit") == 5
        for call in client_hit.calls
    )

    client_fb = _FakeTelethonClient(use_recent_fallback=True)
    fwd_fb = TelegramWarrantyForwarder(
        enabled=False,
        api_id=123456,
        api_hash="secret-hash",
        session="secret-session",
        target="",
        bot_delivery_enabled=True,
        bot_target="7766554433",
        client_factory=lambda: client_fb,
    )
    fb_result = fwd_fb.fetch_order_delivery("ORDERFALLBACK600")
    assert fb_result is not None
    assert fb_result["credential_text"] == "fb@example.com | FbPass!601 | FB2FA601"
    assert any(call.get("limit") == 30 for call in client_fb.calls)

    fwd_unauth = TelegramWarrantyForwarder(
        enabled=False,
        api_id=123456,
        api_hash="secret-hash",
        session="secret-session",
        target="",
        bot_delivery_enabled=True,
        bot_target="7766554433",
        client_factory=lambda: _FakeTelethonClient(authorized=False),
    )
    with pytest.raises(TelegramForwardError, match="not authorized"):
        fwd_unauth.fetch_order_delivery("ORDERTELE500001")


def test_playwright_web_fetch_order_delivery_bubbles_scroll_and_guards(tmp_path: Path):
    profile_dir = tmp_path / "tg_web_profile"
    profile_dir.mkdir()

    class _FakeBotWebPage(_FakeWebPage):
        def __init__(
            self,
            *,
            initial_bubbles: list[dict[str, Any]],
            after_scroll_bubbles: list[dict[str, Any]] | None = None,
            **kwargs: Any,
        ) -> None:
            super().__init__(**kwargs)
            self._bubbles = list(initial_bubbles)
            self._after_scroll = list(after_scroll_bubbles or [])
            self.scroll_calls = 0

        async def evaluate(self, script: str, arg: Any = None) -> Any:
            if "querySelectorAll('.chat.active .bubble[data-mid]')" in script and "codeBlocks" in script:
                return list(self._bubbles)
            if "scroller.scrollTop = 0" in script:
                self.scroll_calls += 1
                if self._after_scroll:
                    self._bubbles = self._after_scroll + self._bubbles
                    self._after_scroll = []
                    return True
                return False
            return await super().evaluate(script, arg)

    direct_page = _FakeBotWebPage(
        target_peer="7766554433",
        active_peer="7766554433",
        initial_bubbles=[
            {
                "id": 25086,
                "is_out": False,
                "text": "✅ Your order ORDERWEB25086 is completed!",
                "code_blocks": [],
            },
            {
                "id": 25087,
                "is_out": False,
                "text": "copy\nweb.acct@example.com | WebPass!87 | WEB2FA87",
                "code_blocks": ["copy\nweb.acct@example.com | WebPass!87 | WEB2FA87"],
            },
        ],
    )
    fwd_direct = PlaywrightTelegramWebForwarder(
        enabled=False,
        profile_dir=str(profile_dir),
        target="",
        bot_delivery_enabled=True,
        bot_target="7766554433",
        timeout_seconds=10.0,
        min_interval_seconds=0.0,
        page_factory=_page_ctx_factory(direct_page),
    )
    hit = fwd_direct.fetch_order_delivery("ORDERWEB25086")
    assert hit is not None
    assert hit["credential_text"] == "web.acct@example.com | WebPass!87 | WEB2FA87"
    assert hit["order_message_id"] == 25086
    assert hit["delivery_message_id"] == 25087
    assert hit["target"] == "7766554433"
    assert direct_page.last_url == "https://web.telegram.org/k/#7766554433"
    assert direct_page.scroll_calls == 0

    scroll_page = _FakeBotWebPage(
        target_peer="7766554433",
        active_peer="7766554433",
        initial_bubbles=[
            {"id": 25100, "is_out": False, "text": "Recent unrelated notice", "code_blocks": []},
        ],
        after_scroll_bubbles=[
            {"id": 25070, "is_out": False, "text": "Order ORDERSCROLL70 completed", "code_blocks": []},
            {
                "id": 25071,
                "is_out": False,
                "text": "scroll@example.com | ScrollPass!70 | SCROLL2FA",
                "code_blocks": ["scroll@example.com | ScrollPass!70 | SCROLL2FA"],
            },
        ],
    )
    fwd_scroll = PlaywrightTelegramWebForwarder(
        enabled=False,
        profile_dir=str(profile_dir),
        target="",
        bot_delivery_enabled=True,
        bot_target="7766554433",
        timeout_seconds=10.0,
        min_interval_seconds=0.0,
        page_factory=_page_ctx_factory(scroll_page),
    )
    scroll_hit = fwd_scroll.fetch_order_delivery("ORDERSCROLL70")
    assert scroll_hit is not None
    assert scroll_hit["credential_text"] == "scroll@example.com | ScrollPass!70 | SCROLL2FA"
    assert scroll_page.scroll_calls == 1

    logged_out_page = _FakeBotWebPage(
        logged_in=False,
        target_peer="7766554433",
        active_peer="7766554433",
        initial_bubbles=[],
    )
    fwd_logged_out = PlaywrightTelegramWebForwarder(
        enabled=False,
        profile_dir=str(profile_dir),
        target="",
        bot_delivery_enabled=True,
        bot_target="7766554433",
        timeout_seconds=10.0,
        min_interval_seconds=0.0,
        page_factory=_page_ctx_factory(logged_out_page),
    )
    with pytest.raises(TelegramForwardError, match="not logged in"):
        fwd_logged_out.fetch_order_delivery("ORDERWEB25086")


def test_bot_delivery_multi_code_blocks_advisory_skip_gap_and_secret_redaction(tmp_path: Path):
    # 1) Multi-<code> block bubble preserves email, password, and 2FA without truncating to first block
    multi_block_hit = extract_bot_order_delivery(
        [
            {"id": 100, "is_out": False, "text": "✅ Order ORDERMULTI100 completed!", "code_blocks": []},
            {
                "id": 108,
                "is_out": False,
                "text": "Email: multi@example.com\nPassword: MultiPass!108\n2FA: MULTI2FA108",
                "code_blocks": ["multi@example.com", "MultiPass!108", "MULTI2FA108"],
            },
        ],
        "ORDERMULTI100",
    )
    assert multi_block_hit is not None
    assert multi_block_hit["order_message_id"] == 100
    assert multi_block_hit["delivery_message_id"] == 108
    assert "multi@example.com" in multi_block_hit["credential_text"]
    assert "MultiPass!108" in multi_block_hit["credential_text"]
    assert "MULTI2FA108" in multi_block_hit["credential_text"]

    # 2) Advisory text / guide link on anchor does not short-circuit next credential bubble (even with ID gap > 3)
    advisory_hit = extract_bot_order_delivery(
        [
            {
                "id": 300,
                "is_out": False,
                "text": (
                    "✅ Order ORDERGUIDE300 completed!\n"
                    "提示：请勿修改密码或泄露账号\n"
                    "Guide: https://docs.example.com/setup"
                ),
                "code_blocks": [],
            },
            {
                "id": 307,
                "is_out": False,
                "text": "copy\nguide.user@example.com | GuidePass!307 | GUIDE2FA307",
                "code_blocks": ["copy\nguide.user@example.com | GuidePass!307 | GUIDE2FA307"],
            },
        ],
        "ORDERGUIDE300",
    )
    assert advisory_hit is not None
    assert advisory_hit["order_message_id"] == 300
    assert advisory_hit["delivery_message_id"] == 307
    assert advisory_hit["credential_text"] == "guide.user@example.com | GuidePass!307 | GUIDE2FA307"

    # 3) Telethon & Playwright error sanitization redacts bot_target and profile_dir
    class _BoomTelethonClient:
        async def connect(self) -> None:
            return None

        async def disconnect(self) -> None:
            return None

        async def is_user_authorized(self) -> bool:
            return True

        async def get_entity(self, target: Any) -> Any:
            raise RuntimeError(f"peer lookup failed for {target} with secret-hash")

    tele_fwd = TelegramWarrantyForwarder(
        enabled=False,
        api_id=123456,
        api_hash="secret-hash",
        session="secret-session",
        target="1122334455",
        bot_delivery_enabled=True,
        bot_target="9988776655",
        client_factory=lambda: _BoomTelethonClient(),
    )
    with pytest.raises(TelegramForwardError) as tele_err:
        tele_fwd.fetch_order_delivery("ORDERBOOM1")
    assert "9988776655" not in str(tele_err.value)
    assert "secret-hash" not in str(tele_err.value)

    profile_dir = tmp_path / "secret_tg_profile_dir"
    profile_dir.mkdir()

    class _BoomWebPage(_FakeWebPage):
        async def goto(self, url: str, **kwargs: Any) -> None:
            raise RuntimeError(f"failed loading {url} from {profile_dir}")

    web_fwd = PlaywrightTelegramWebForwarder(
        enabled=False,
        profile_dir=str(profile_dir),
        target="1122334455",
        bot_delivery_enabled=True,
        bot_target="9988776655",
        timeout_seconds=10.0,
        min_interval_seconds=0.0,
        page_factory=_page_ctx_factory(_BoomWebPage(target_peer="9988776655", active_peer="9988776655")),
    )
    with pytest.raises(TelegramForwardError) as web_err:
        web_fwd.fetch_order_delivery("ORDERBOOM2")
    assert "9988776655" not in str(web_err.value)
    assert str(profile_dir) not in str(web_err.value)


def test_extract_bot_order_delivery_widened_neighbor_window_and_guards():
    for offset in (3, 4):
        msgs = [
            {"id": 100, "is_out": False, "text": f"✅ Order ORDERNEIGH{offset} completed!", "code_blocks": []},
            *[
                {"id": 100 + step, "is_out": False, "text": f"Notice step {step}", "code_blocks": []}
                for step in range(1, offset)
            ],
            {
                "id": 100 + offset,
                "is_out": False,
                "text": f"neigh{offset}@example.com | NeighPass!{offset} | NEIGH2FA{offset}",
                "code_blocks": [],
            },
        ]
        hit = extract_bot_order_delivery(msgs, f"ORDERNEIGH{offset}")
        assert hit is not None
        assert hit["delivery_message_id"] == 100 + offset

    too_far = [
        {"id": 200, "is_out": False, "text": "✅ Order ORDERNEIGH5 completed!", "code_blocks": []},
        {"id": 201, "is_out": False, "text": "Notice 1", "code_blocks": []},
        {"id": 202, "is_out": False, "text": "Notice 2", "code_blocks": []},
        {"id": 203, "is_out": False, "text": "Notice 3", "code_blocks": []},
        {"id": 204, "is_out": False, "text": "Notice 4", "code_blocks": []},
        {"id": 205, "is_out": False, "text": "far5@example.com | FarPass!5 | FAR2FA5", "code_blocks": []},
    ]
    assert extract_bot_order_delivery(too_far, "ORDERNEIGH5") is None

    blocked_by_other_order = [
        {"id": 300, "is_out": False, "text": "✅ Order ORDERBLK1 completed!", "code_blocks": []},
        {"id": 301, "is_out": False, "text": "Notice 1", "code_blocks": []},
        {"id": 302, "is_out": False, "text": "Order ORDEROTHER9 pending", "code_blocks": []},
        {"id": 303, "is_out": False, "text": "blk1@example.com | BlkPass!1 | BLK2FA1", "code_blocks": []},
    ]
    assert extract_bot_order_delivery(blocked_by_other_order, "ORDERBLK1") is None

    blocked_by_reject = [
        {"id": 400, "is_out": False, "text": "✅ Order ORDERBLK2 completed!", "code_blocks": []},
        {"id": 401, "is_out": False, "text": "Notice 1", "code_blocks": []},
        {"id": 402, "is_out": False, "text": "已退款", "code_blocks": []},
        {"id": 403, "is_out": False, "text": "blk2@example.com | BlkPass!2 | BLK2FA2", "code_blocks": []},
    ]
    assert extract_bot_order_delivery(blocked_by_reject, "ORDERBLK2") is None

    blocked_by_gap = [
        {"id": 500, "is_out": False, "text": "✅ Order ORDERBLK3 completed!", "code_blocks": []},
        {"id": 501, "is_out": False, "text": "Notice 1", "code_blocks": []},
        {"id": 1002, "is_out": False, "text": "blk3@example.com | BlkPass!3 | BLK2FA3", "code_blocks": []},
    ]
    assert extract_bot_order_delivery(blocked_by_gap, "ORDERBLK3") is None


def test_playwright_web_search_modern_hits_ranking_settle_and_guards(tmp_path: Path, caplog):
    profile_dir = tmp_path / "tg_search_profile"
    profile_dir.mkdir()

    class _SearchLocator:
        def __init__(self, page: "_SearchWebPage", selector: str) -> None:
            self.page = page
            self.selector = selector

        @property
        def first(self) -> "_SearchLocator":
            return self

        async def count(self) -> int:
            if "data-mid=" in self.selector:
                return 1 if self.page.selector_exists(self.selector) else 0
            return 1

        async def click(self, **kwargs: Any) -> None:
            self.page.clicks.append(self.selector)
            await self.page.on_click(self.selector)

    class _SearchWebPage(_FakeWebPage):
        def __init__(
            self,
            *,
            search_input_open: bool = True,
            bubble_batches: list[list[dict[str, Any]]] | None = None,
            hit_batches: list[list[dict[str, Any]]] | None = None,
            click_bubbles: dict[int, list[dict[str, Any]]] | None = None,
            click_active_peer: dict[int, str] | None = None,
            raise_on_search: bool = False,
            **kwargs: Any,
        ) -> None:
            super().__init__(**kwargs)
            self.search_input_open = search_input_open
            self.bubble_batches = list(bubble_batches or [[]])
            self.bubble_idx = 0
            self.bubbles: list[dict[str, Any]] = list(self.bubble_batches[0])
            self.hit_batches = list(hit_batches or [[]])
            self.hit_idx = 0
            self.click_bubbles = click_bubbles or {}
            self.click_active_peer = click_active_peer or {}
            self.raise_on_search = raise_on_search
            self.reopen_count = 0
            self.last_hits: list[dict[str, Any]] = []

        def locator(self, selector: str) -> _SearchLocator:
            return _SearchLocator(self, selector)

        def selector_exists(self, selector: str) -> bool:
            return any(
                f'[data-mid="{item["mid"]}"]' in selector
                and (
                    not item.get("container")
                    or item["container"] in selector
                )
                and (
                    not item.get("peer_id")
                    or f'[data-peer-id="{item["peer_id"]}"]' in selector
                )
                for item in self.last_hits
            )

        async def on_click(self, selector: str) -> None:
            if "data-mid=" in selector:
                for mid, peer in self.click_active_peer.items():
                    if f'[data-mid="{mid}"]' in selector:
                        self.active_peer = peer
                for mid, batch in self.click_bubbles.items():
                    if f'[data-mid="{mid}"]' in selector:
                        self.bubbles = list(batch)
                        self.bubble_batches = [list(batch)]
                        self.bubble_idx = 0

        async def goto(self, url: str, **kwargs: Any) -> None:
            await super().goto(url, **kwargs)
            if self.active_peer != self.target_peer:
                self.reopen_count += 1
                self.active_peer = self.target_peer

        async def evaluate(self, script: str, arg: Any = None) -> Any:
            if "getBoundingClientRect" in script and "topbar-search-input" in script:
                if self.raise_on_search:
                    raise RuntimeError(f"search boom peer={self.target_peer} profile={profile_dir}")
                return self.search_input_open
            if "globalSelectors" in script and "topbar-search-left-results-list" in script:
                target_peer = str((arg or {}).get("targetPeer") or "")
                batch = self.hit_batches[min(self.hit_idx, len(self.hit_batches) - 1)]
                self.hit_idx += 1
                seen: set[str] = set()
                collected: list[dict[str, Any]] = []
                for item in batch:
                    if item.get("in_column_right"):
                        continue
                    peer_attr = str(item.get("peer_id") or "")
                    container = str(item.get("container") or "")
                    require_peer = "left-results-list" in container or "left-chatlist" in container
                    if require_peer:
                        if peer_attr != target_peer:
                            continue
                    elif peer_attr and peer_attr != target_peer:
                        continue
                    key = f"{peer_attr or target_peer}:{item['mid']}"
                    if key in seen:
                        continue
                    seen.add(key)
                    collected.append(
                        {
                            "mid": item["mid"],
                            "peer_id": peer_attr,
                            "container": container,
                            "text": item["text"],
                        }
                    )
                self.last_hits = collected
                return collected
            if "querySelectorAll('.chat.active .bubble[data-mid]')" in script and "codeBlocks" in script:
                idx = min(self.bubble_idx, len(self.bubble_batches) - 1)
                self.bubble_idx += 1
                self.bubbles = list(self.bubble_batches[idx])
                return self.bubbles
            if "scroller.scrollTop = 0" in script:
                return False
            if (
                "composerVisible" not in script
                and ".topbar .peer-title" in script
                and "getAttribute('data-peer-id')" in script
            ):
                return self.active_peer
            return await super().evaluate(script, arg)

    def _make_fwd(page: _SearchWebPage) -> PlaywrightTelegramWebForwarder:
        return PlaywrightTelegramWebForwarder(
            enabled=False,
            profile_dir=str(profile_dir),
            target="",
            bot_delivery_enabled=True,
            bot_target="7766554433",
            timeout_seconds=15.0,
            min_interval_seconds=0.0,
            page_factory=_page_ctx_factory(page),
        )

    # 1) Single initial bubble waits until second bubble renders instead of exiting early
    settle_page = _SearchWebPage(
        target_peer="7766554433",
        active_peer="7766554433",
        bubble_batches=[
            [{"id": 1001, "is_out": False, "text": "✅ Order ORDERSETTLE1 completed!", "code_blocks": []}],
            [
                {"id": 1001, "is_out": False, "text": "✅ Order ORDERSETTLE1 completed!", "code_blocks": []},
                {"id": 1002, "is_out": False, "text": "settle@example.com | SettlePass!1 | SETTLE2FA", "code_blocks": []},
            ],
        ],
    )
    settle_hit = _make_fwd(settle_page).fetch_order_delivery("ORDERSETTLE1")
    assert settle_hit is not None
    assert settle_hit["delivery_message_id"] == 1002
    assert settle_page.clicks == []

    # 2) Reuses open search input, skips column-right/other-peer, dedups modern containers,
    #    waits past stale hits, keeps summary below real completion hit, handles >5 hits and peer drift
    order_id = "ORDERMODERN99"
    modern_page = _SearchWebPage(
        target_peer="7766554433",
        active_peer="7766554433",
        search_input_open=True,
        bubble_batches=[
            [
                {"id": 9001, "is_out": False, "text": "Recent noise 1", "code_blocks": []},
                {"id": 9002, "is_out": False, "text": "Recent noise 2", "code_blocks": []},
            ]
        ],
        hit_batches=[
            [
                {
                    "mid": 8800,
                    "peer_id": "7766554433",
                    "container": ".topbar-search-left-results-list",
                    "text": "Order ORDERSTALE1 completed",
                }
            ],
            [
                {
                    "mid": 7700,
                    "peer_id": "7766554433",
                    "container": ".topbar-search-left-results-list",
                    "text": f"Found 1 matching orders for {order_id} completed",
                }
            ],
            [
                {
                    "mid": 7700,
                    "peer_id": "7766554433",
                    "container": ".topbar-search-left-results-list",
                    "text": f"Found 1 matching orders for {order_id} completed",
                },
                {
                    "mid": 7701,
                    "peer_id": "1111111111",
                    "container": ".topbar-search-left-results-list",
                    "text": f"Order {order_id} completed wrong peer",
                },
                {
                    "mid": 7702,
                    "peer_id": "7766554433",
                    "container": ".topbar-search-left-results-list",
                    "text": f"Order {order_id} completed column right",
                    "in_column_right": True,
                },
                *[
                    {
                        "mid": 7600 + idx,
                        "peer_id": "7766554433",
                        "container": ".topbar-search-left-results-list",
                        "text": f"Order {order_id} pending update {idx}",
                    }
                    for idx in range(6)
                ],
                {
                    "mid": 7500,
                    "peer_id": "7766554433",
                    "container": ".topbar-search-left-results-list",
                    "text": f"✅ Order {order_id} completed!",
                },
                {
                    "mid": 7500,
                    "peer_id": "7766554433",
                    "container": ".topbar-search-left-chatlist",
                    "text": f"✅ Order {order_id} completed duplicate!",
                },
            ],
        ],
        click_bubbles={
            7500: [
                {"id": 7500, "is_out": False, "text": f"✅ Order {order_id} completed!", "code_blocks": []},
                {"id": 7501, "is_out": False, "text": "modern@example.com | ModernPass!99 | MOD2FA99", "code_blocks": []},
            ]
        },
    )
    modern_hit = _make_fwd(modern_page).fetch_order_delivery(order_id)
    assert modern_hit is not None
    assert modern_hit["delivery_message_id"] == 7501
    assert not any("aria-label=\"Search\"" in sel for sel in modern_page.clicks)
    assert any(
        '.topbar-search-left-results-list [data-peer-id="7766554433"][data-mid="7500"]' in sel
        for sel in modern_page.clicks
    )
    assert not any('[data-mid="7701"]' in sel or '[data-mid="7702"]' in sel for sel in modern_page.clicks)

    # 3) Active peer drift after click reopens the target bot chat
    drift_page = _SearchWebPage(
        target_peer="7766554433",
        active_peer="7766554433",
        search_input_open=True,
        bubble_batches=[
            [
                {"id": 9101, "is_out": False, "text": "Unrelated 1", "code_blocks": []},
                {"id": 9102, "is_out": False, "text": "Unrelated 2", "code_blocks": []},
            ]
        ],
        hit_batches=[
            [
                {
                    "mid": 8100,
                    "peer_id": "7766554433",
                    "container": ".topbar-search-left-results-list",
                    "text": "✅ Order ORDERDRIFT1 completed!",
                }
            ]
        ],
        click_active_peer={8100: "2222222222"},
    )
    assert _make_fwd(drift_page).fetch_order_delivery("ORDERDRIFT1") is None
    assert drift_page.reopen_count == 1

    # 4) Search exception logs sanitized warning without leaking target or profile path
    boom_page = _SearchWebPage(
        target_peer="7766554433",
        active_peer="7766554433",
        raise_on_search=True,
        bubble_batches=[
            [
                {"id": 9201, "is_out": False, "text": "Unrelated 1", "code_blocks": []},
                {"id": 9202, "is_out": False, "text": "Unrelated 2", "code_blocks": []},
            ]
        ],
    )
    with caplog.at_level("WARNING"):
        assert _make_fwd(boom_page).fetch_order_delivery("ORDERBOOMSEARCH") is None
    assert "tg web search failed" in caplog.text
    assert "ORDERBOOMSEARCH" in caplog.text
    assert "7766554433" not in caplog.text
    assert str(profile_dir) not in caplog.text

    # 5) Prefix/multi-order collisions, sustained summary hits, hidden search input wait,
    #    Python container/peer guards, blank active_peer skip, and DOM error redaction
    class _HardenedSearchPage(_SearchWebPage):
        def __init__(self, *, open_after_polls: int = 0, click_error_msg: str = "", **kwargs: Any) -> None:
            super().__init__(**kwargs)
            self.open_after_polls = open_after_polls
            self.visibility_checks = 0
            self.click_error_msg = click_error_msg
            self.peer_polls = 0
            self.scan_calls_after_click = 0
            self.clicked_once = False

        async def on_click(self, selector: str) -> None:
            if "data-mid=" in selector:
                self.clicked_once = True
                if self.click_error_msg:
                    raise RuntimeError(self.click_error_msg)
            await super().on_click(selector)

        async def evaluate(self, script: str, arg: Any = None) -> Any:
            if "getBoundingClientRect" in script and "topbar-search-input" in script:
                self.visibility_checks += 1
                return self.visibility_checks > self.open_after_polls
            if "globalSelectors" in script and "topbar-search-left-results-list" in script:
                batch = self.hit_batches[min(self.hit_idx, len(self.hit_batches) - 1)]
                self.hit_idx += 1
                self.last_hits = list(batch)
                return list(batch)
            if (
                "composerVisible" not in script
                and ".topbar .peer-title" in script
                and "getAttribute('data-peer-id')" in script
            ):
                self.peer_polls += 1
                return "" if self.peer_polls == 1 else self.active_peer
            if (
                self.clicked_once
                and "querySelectorAll('.chat.active .bubble[data-mid]')" in script
                and "codeBlocks" in script
            ):
                self.scan_calls_after_click += 1
            return await super().evaluate(script, arg)

    short_order = "ORDER1234"
    boundary_page = _HardenedSearchPage(
        target_peer="7766554433",
        active_peer="7766554433",
        open_after_polls=2,
        bubble_batches=[
            [
                {"id": 9301, "is_out": False, "text": "Unrelated 1", "code_blocks": []},
                {"id": 9302, "is_out": False, "text": "Unrelated 2", "code_blocks": []},
            ]
        ],
        hit_batches=[
            [
                {
                    "mid": 8900,
                    "peer_id": "7766554433",
                    "container": ".topbar-search-left-results-list",
                    "text": "ORDER12345 completed!",
                },
                {
                    "mid": 8899,
                    "peer_id": "7766554433",
                    "container": ".topbar-search-left-results-list",
                    "text": "Orders ORDER1234 and ORDER9999 completed!",
                },
                {
                    "mid": 8898,
                    "peer_id": "7766554433",
                    "container": ".topbar-search-left-results-list",
                    "text": f"Found 1 matching orders for {short_order} completed",
                },
            ],
            [
                {
                    "mid": 8898,
                    "peer_id": "7766554433",
                    "container": ".topbar-search-left-results-list",
                    "text": f"Found 1 matching orders for {short_order} completed",
                }
            ],
            [
                {
                    "mid": 8897,
                    "peer_id": "7766554433",
                    "container": ".untrusted-container",
                    "text": f"Order {short_order} completed!",
                },
                {
                    "mid": 8896,
                    "peer_id": '7766554433"] [data-x="1',
                    "container": ".topbar-search-left-results-list",
                    "text": f"Order {short_order} completed!",
                },
                {
                    "mid": 8800,
                    "peer_id": "7766554433",
                    "container": ".topbar-search-left-results-list",
                    "text": f"✅ Order {short_order} completed!",
                },
            ],
        ],
        click_bubbles={
            8800: [
                {"id": 8800, "is_out": False, "text": f"✅ Order {short_order} completed!", "code_blocks": []},
                {"id": 8801, "is_out": False, "text": "bound@example.com | BoundPass!1 | BOUND2FA", "code_blocks": []},
            ]
        },
    )
    bound_hit = _make_fwd(boundary_page).fetch_order_delivery(short_order)
    assert bound_hit is not None
    assert bound_hit["delivery_message_id"] == 8801
    assert any('aria-label="Search"' in sel for sel in boundary_page.clicks)
    assert boundary_page.visibility_checks >= 3
    assert boundary_page.scan_calls_after_click == 1
    assert not any('[data-mid="8900"]' in sel or '[data-mid="8899"]' in sel for sel in boundary_page.clicks)
    assert not any('.untrusted-container' in sel or 'data-x=' in sel for sel in boundary_page.clicks)

    caplog.clear()
    dom_err_page = _HardenedSearchPage(
        target_peer="7766554433",
        active_peer="7766554433",
        click_error_msg='<div data-mid="1">secret@example.com | SecretPass!1</div> intercepts pointer events',
        bubble_batches=[
            [
                {"id": 9401, "is_out": False, "text": "Unrelated 1", "code_blocks": []},
                {"id": 9402, "is_out": False, "text": "Unrelated 2", "code_blocks": []},
            ]
        ],
        hit_batches=[
            [
                {
                    "mid": 8700,
                    "peer_id": "7766554433",
                    "container": ".topbar-search-left-results-list",
                    "text": "✅ Order ORDERDOMERR1 completed!",
                }
            ]
        ],
    )
    with caplog.at_level("WARNING"):
        assert _make_fwd(dom_err_page).fetch_order_delivery("ORDERDOMERR1") is None
    assert "tg web search hit click failed" in caplog.text
    assert "intercepts pointer events" in caplog.text
    assert "secret@example.com" not in caplog.text
    assert "SecretPass!1" not in caplog.text
    assert "<div" not in caplog.text


def test_tg_log_redaction_and_search_container_bool_mid_guards(tmp_path: Path):
    ms_token_early_dollar = "M.C500$SYN~1234567890" + "Ab12Cd34Ef56" * 6 + "$$"
    for noisy_msg in (
        RuntimeError(f"locator failed with {ms_token_early_dollar} timed out"),
        RuntimeError("waiting failed\nCall log:\n  - locator('SynthSecretPass') not visible"),
        RuntimeError("match failed text=SynthSecretPass timeout"),
        RuntimeError("bad line acct_synth\tSynthSecretPass"),
        RuntimeError("uri otpauth://totp/Issuer:acct?secret=JBSWY3DPEHPK3PXP timeout"),
    ):
        redacted = _sanitize_tg_log_error(noisy_msg, secrets=("7766554433",))
        assert "M.C500" not in redacted
        assert "$$" not in redacted
        assert "SynthSecretPass" not in redacted
        assert "acct_synth" not in redacted
        assert "JBSWY3DPEHPK3PXP" not in redacted
        assert "\t" not in redacted
    assert "timed out" in _sanitize_tg_log_error(RuntimeError(f"locator failed {ms_token_early_dollar} timed out"))
    assert "context=closed" in _sanitize_tg_log_error(RuntimeError("browser context=closed timeout"))

    class _TinyLocator:
        def __init__(self, page: Any, selector: str) -> None:
            self.page = page
            self.selector = selector

        @property
        def first(self) -> "_TinyLocator":
            return self

        async def count(self) -> int:
            if "data-mid=" in self.selector:
                return 1
            return 1

        async def click(self, timeout: int = 0) -> None:
            self.page.clicks.append(self.selector)

    class _TinyKeyboard:
        async def press(self, key: str) -> None:
            return None

        async def insert_text(self, text: str) -> None:
            return None

    class _TinyPage:
        def __init__(self) -> None:
            self.url = "https://web.telegram.org/k/#7766554433"
            self.keyboard = _TinyKeyboard()
            self.clicks: list[str] = []
            self.locator_selectors: list[str] = []
            self.visibility_scripts: list[str] = []

        async def goto(self, url: str, **kwargs: Any) -> None:
            self.url = url

        async def wait_for_timeout(self, ms: int) -> None:
            return None

        def locator(self, selector: str) -> _TinyLocator:
            self.locator_selectors.append(selector)
            return _TinyLocator(self, selector)

        async def evaluate(self, script: str, arg: Any = None) -> Any:
            if "getBoundingClientRect" in script and "topbar-search-input" in script:
                self.visibility_scripts.append(script)
                return True
            if "globalSelectors" in script and "topbar-search-left-results-list" in script:
                return [
                    {
                        "mid": True,
                        "peer_id": "7766554433",
                        "container": ".topbar-search-left-results-list",
                        "text": "Order ORDERBOOLMID1 completed!",
                    },
                    {
                        "mid": 9100,
                        "peer_id": "",
                        "container": "",
                        "text": "Order ORDERBOOLMID1 completed!",
                    },
                    {
                        "mid": 9101,
                        "peer_id": "7766554433",
                        "container": ".evil-container",
                        "text": "Order ORDERBOOLMID1 completed!",
                    },
                    {
                        "mid": 9102,
                        "peer_id": "",
                        "container": ".topbar-search-left-results-list",
                        "text": "Order ORDERBOOLMID1 completed!",
                    },
                    {
                        "mid": 9103.5,
                        "peer_id": "7766554433",
                        "container": ".topbar-search-left-results-list",
                        "text": "Order ORDERBOOLMID1 completed!",
                    },
                ]
            if "peer-title" in script and "data-peer-id" in script:
                return "7766554433"
            if "querySelectorAll('.chat.active .bubble[data-mid]')" in script:
                return [
                    {"id": 9201, "is_out": False, "text": "Unrelated 1", "code_blocks": []},
                    {"id": 9202, "is_out": False, "text": "Unrelated 2", "code_blocks": []},
                ]
            return True

    page = _TinyPage()
    fwd = PlaywrightTelegramWebForwarder(
        enabled=False,
        profile_dir=str(tmp_path / "tg-profile"),
        target="",
        bot_delivery_enabled=True,
        bot_target="7766554433",
        timeout_seconds=15.0,
        min_interval_seconds=0.0,
    )

    async def _fake_open_chat(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"target_id": "7766554433"}

    fwd._open_target_chat = _fake_open_chat  # type: ignore[method-assign]
    result = asyncio.run(fwd._fetch_order_delivery_on_page(page, "ORDERBOOLMID1", "7766554433", time.monotonic() + 20.0))
    assert result is None
    assert page.clicks == ["input.topbar-search-input, .topbar-search-input input"]
    assert any("visibility" in script and "opacity" in script for script in page.visibility_scripts)
    assert any(sel == "input.topbar-search-input, .topbar-search-input input" for sel in page.locator_selectors)
    assert not any(sel.endswith(", .topbar-search-input") for sel in page.locator_selectors)
