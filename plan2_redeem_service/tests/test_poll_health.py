import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import DEFAULT, AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import Settings
from backend.gateways import DryRun16688, DryRunCanboso, UpstreamError, UpstreamTimeout


def waiting_code(app):
    service = app.state.service
    code = service.issue("ultra_shared_slot", "taobao")["code"]
    redeemed, error = service.redeem(code, "buyer@example.com", None, True)
    assert not error and redeemed["status"] == "waiting_fulfillment"
    return code


@pytest.mark.parametrize("failure", [
    pytest.param(UpstreamError(503, "unavailable"), id="503"),
    pytest.param(UpstreamError(429, "rate limited", retry_after=30), id="429"),
    pytest.param(UpstreamTimeout("timed out"), id="timeout"),
])
def test_gateway_failure_preserves_success_ticks_until_recovery(components, monkeypatch, failure):
    app, _, upstream, _, mailer = components
    code = waiting_code(app)
    health = app.state.poller_health
    health["alive"] = True
    assert asyncio.run(app.state.run_poller_step(run_regular=True))["ok"]
    regular, fast = health["last_tick_at"], health["last_fast_tick_at"]
    previous_mail = len(mailer.sent)
    get_order = Mock(wraps=upstream.get_order, side_effect=failure)
    monkeypatch.setattr(upstream, "get_order", get_order)

    for count, run_regular in enumerate((False, True), 1):
        result = asyncio.run(app.state.run_poller_step(run_regular=run_regular))
        assert not result["ok"] and result["error"] == "poll_sweep_incomplete"
        assert health["consecutive_errors"] == count
        assert (health["last_tick_at"], health["last_fast_tick_at"]) == (regular, fast)
        assert app.state.service._format_poller_health(health)["status"] == "degraded"
        sweep = health["last_sweep"]
        assert (sweep["attempted"], sweep["succeeded"], sweep["failed"]) == (1, 0, 1)
        assert sweep["unprocessed"] == 1
    row = app.state.ledger.get_code(code)
    assert row["last_error_code"] == "UPSTREAM_ERROR" and row["last_polled_at"]
    assert len(mailer.sent) == previous_mail
    refresh = TestClient(app).post(f"/api/v1/public/codes/{code}/refresh").json()
    assert refresh["cooldown_seconds"] > 0 and get_order.call_count == 2

    get_order.side_effect = None
    assert asyncio.run(app.state.run_poller_step(run_regular=True))["ok"]
    assert health["last_tick_at"] != regular and health["last_fast_tick_at"] != fast
    assert health["consecutive_errors"] == 0 and health["last_error"] is None
    assert health["last_sweep"]["succeeded"] == 1 and health["last_sweep"]["failed"] == 0
    assert app.state.ledger.get_code(code)["last_error_code"] is None


def test_mixed_sweep_paces_failures_and_stops_on_consecutive_timeouts(components, monkeypatch):
    app, settings, upstream, _, _ = components
    for _ in range(5):
        waiting_code(app)
    sleep = AsyncMock()
    monkeypatch.setattr("backend.app.asyncio.sleep", sleep)
    get_order = Mock(wraps=upstream.get_order, side_effect=[
        UpstreamError(503, "unavailable"), DEFAULT, UpstreamTimeout(), UpstreamTimeout(), DEFAULT,
    ])
    monkeypatch.setattr(upstream, "get_order", get_order)
    result = asyncio.run(app.state.run_poller_step(run_regular=True))
    assert not result["ok"] and result["result"]["aborted"]
    assert get_order.call_count == 4
    assert [call.args[0] for call in sleep.await_args_list] == [settings.poll_order_delay_seconds] * 3
    sweep = app.state.poller_health["last_sweep"]
    assert (sweep["attempted"], sweep["succeeded"], sweep["failed"]) == (4, 1, 3)
    assert sweep["stop_reason"] == "timeout" and sweep["unprocessed"] == 4


@pytest.mark.parametrize("limited", ["dot", "canboso"])
def test_rate_limit_fails_sweep_but_does_not_pause_other_provider(components, monkeypatch, limited):
    app, _, upstream, _, _ = components
    dot_code = waiting_code(app)
    canboso_code = waiting_code(app)
    assert app.state.ledger.transition(dot_code, "waiting_fulfillment", "dot_order", {
        "dot_fulfillment_json": '{"provider":"dot_email","stage":"ordered"}',
    })
    first_code = dot_code if limited == "dot" else canboso_code
    earlier = (datetime.now(timezone.utc).astimezone() - timedelta(minutes=5)).isoformat()
    assert app.state.ledger.touch_poll(first_code, {"last_polled_at": earlier})
    dot = Mock(is_configured=True)
    dot.get_order_status.return_value = {"status": "processing"}
    monkeypatch.setattr(app.state.service, "dot_status_client", dot)
    monkeypatch.setattr(upstream, "get_order", Mock(wraps=upstream.get_order))
    first_request = dot.get_order_status if limited == "dot" else upstream.get_order
    first_request.side_effect = UpstreamError(429, "rate limited")
    result = asyncio.run(app.state.run_poller_step(run_regular=True))
    assert not result["ok"] and result["result"]["aborted"] == (limited == "canboso")
    assert dot.get_order_status.call_count == upstream.get_order.call_count == 1
    sweep = app.state.poller_health["last_sweep"]
    assert (sweep["attempted"], sweep["succeeded"], sweep["failed"]) == (2, 1, 1)
    assert sweep["stop_reason"] == ("cooldown" if limited == "canboso" else None)
    assert sweep["unprocessed"] == 1


def test_late_gateway_failure_cannot_mark_replacement_order_or_sweep_successful(components, monkeypatch):
    app, _, upstream, _, _ = components
    ledger = app.state.ledger
    code = waiting_code(app)

    def reorder_during_poll(order_code):
        assert ledger.transition(code, "waiting_fulfillment", "replacement", {
            "upstream_order_code": "replacement", "last_polled_at": None,
        }, expected_upstream_order_code=order_code)
        raise UpstreamError(503, "unavailable")

    monkeypatch.setattr(upstream, "get_order", reorder_during_poll)
    result = asyncio.run(app.state.run_poller_step(run_regular=True))
    assert not result["ok"] and result["result"]["failed"] == 1
    row = ledger.get_code(code)
    assert row["upstream_order_code"] == "replacement"
    assert row["last_polled_at"] is None and row["last_error_code"] is None
    assert app.state.poller_health["last_tick_at"] is None


def test_rate_limit_does_not_claim_a_successful_poll_or_publish_queue_size(tmp_path, monkeypatch):
    upstream = DryRunCanboso()
    app = create_app(Settings(
        db_path=str(tmp_path / "test.sqlite3"), storage_dir=str(tmp_path / "private"),
        execution_mode="dry_run", admin_token="test-admin", poll_order_delay_seconds=3.0,
    ), canboso=upstream, channel=DryRun16688())
    health = app.state.poller_health
    health["alive"] = True
    then = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    rows = [{"code": "test-a", "created_at": then}, {"code": "test-b", "created_at": then}]
    monkeypatch.setattr(app.state.ledger, "list_codes", lambda *args: (rows, 9))
    monkeypatch.setattr(upstream, "cooldown_remaining", lambda _: 30, raising=False)
    result = asyncio.run(app.state.run_poller_step(run_regular=True))
    assert not result["ok"] and result["result"]["aborted"]
    assert health["consecutive_errors"] == 1
    assert health["last_tick_at"] is None
    formatted = app.state.service._format_poller_health(health)
    assert formatted["status"] == "degraded"
    assert formatted["last_sweep"]["unprocessed"] == 9
    assert formatted["last_sweep"]["oldest_wait_seconds"] >= 300
    assert formatted["last_sweep"]["stop_reason"] == "cooldown"
    public = TestClient(app).get("/api/v1/health").json()["poller_health"]
    assert public["last_error"] == "error_recorded" and "last_sweep" not in public

    delays = []

    async def sleep(seconds):
        delays.append(seconds)

    monkeypatch.setattr(upstream, "cooldown_remaining", lambda _: 0)
    monkeypatch.setattr("backend.app.asyncio.sleep", sleep)
    monkeypatch.setattr(app.state.service, "poll", Mock(side_effect=RuntimeError("test")))
    monkeypatch.setattr(app.state.service, "alert", lambda *args: None)
    failed = asyncio.run(app.state.run_poller_step(run_regular=True))
    assert not failed["ok"] and delays == [3.0]
    assert health["consecutive_errors"] == 2
    monkeypatch.setattr(app.state.service, "poll", Mock(return_value={}))
    recovered = asyncio.run(app.state.run_poller_step(run_regular=True))
    assert recovered["ok"] and health["last_tick_at"]
    assert health["consecutive_errors"] == 0 and health["last_error"] is None
    assert health["last_sweep"]["unprocessed"] == 7
    assert app.state.service._format_poller_health(health)["status"] == "healthy"
