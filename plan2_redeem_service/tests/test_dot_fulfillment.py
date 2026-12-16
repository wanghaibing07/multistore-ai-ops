from __future__ import annotations

import asyncio
import imaplib
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import Settings
from backend.db import now_iso
from backend.dot_fulfillment import (
    DotOrderStatusClient,
    DryRunImapMailClient,
    ImapMailClient,
    _parse_kv_or_json_block,
    build_dot_dispatch_email,
    parse_dot_reply,
    sanitize_buyer_hint,
    validate_status_api_url,
)
from backend.gateways import DryRun16688, DryRunCanboso, UpstreamError, UpstreamTimeout
from backend.service import Mailer


ADMIN = {"Authorization": "Bearer test-admin"}


def _make_settings(tmp_path, **overrides) -> Settings:
    defaults = dict(
        execution_mode="dry_run",
        db_path=str(tmp_path / "dot_redeem.sqlite3"),
        storage_dir=str(tmp_path / "private"),
        admin_token="test-admin",
        public_base_url="https://redeem.example.com",
        support_wechat="TestWeChat01",
        smtp_from="sender@example.com",
        smtp_username="sender@example.com",
        smtp_password="smtp-secret-placeholder",
        merchant_email="merchant@example.com",
        exclusive_admin_invite_email="store-ultra@example.com",
        exclusive_admin_fulfillment_provider="dot_email",
        dot_trigger_email="dot-bot@example.com",
        dot_reply_allowed_senders="",
        dot_imap_enabled=True,
        dot_imap_poll_interval_seconds=15,
        dot_reply_timeout_minutes=20,
        dot_webhook_token="test-dot-webhook-token",
        dot_status_api_url="",
        dot_status_api_token="test-status-api-token",
        agiso_poll_enabled=False,
        agiso_restock_enabled=False,
        channel16688_restock_enabled=False,
        low_balance_auto_recovery_enabled=False,
    )
    defaults.update(overrides)
    return Settings(**defaults)


def _issue_exclusive(client: TestClient, channel: str = "taobao", **extra) -> str:
    resp = client.post(
        "/api/v1/admin/codes/issue",
        headers=ADMIN,
        json={"sku_key": "ultra_exclusive_admin", "channel": channel, **extra},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["code"]


def _redeem_exclusive(
    client: TestClient,
    code: str,
    email: str = "buyer@gmail.com",
    *,
    confirm: str | None = None,
    preflight: bool = True,
):
    return client.post(
        f"/api/v1/public/codes/{code}/redeem",
        json={
            "buyer_email": email,
            "buyer_email_confirm": confirm if confirm is not None else email,
            "preflight_confirmed": preflight,
        },
    )


def _assert_no_public_leak(public_payload: dict, *forbidden_tokens: str) -> None:
    fulfillment = public_payload.get("fulfillment") or {}
    inspect_fields = [
        fulfillment.get("progress_stage"),
        fulfillment.get("progress_label"),
        fulfillment.get("progress_hint"),
        public_payload.get("buyer_notice"),
        public_payload.get("support_hint"),
    ]
    combined = " ".join(str(item) for item in inspect_fields if item).lower()
    for token in ("dot", "canboso", "dot-bot@example.com", "sender@example.com", *forbidden_tokens):
        assert token.lower() not in combined, f"Leaked {token!r} in public text: {combined!r}"


def test_dot_email_full_lifecycle_with_imap_and_canboso_poll(tmp_path):
    settings = _make_settings(tmp_path)
    canboso = DryRunCanboso()
    imap = DryRunImapMailClient(configured=True)
    app = create_app(settings=settings, canboso=canboso, channel=DryRun16688(), imap_client=imap)
    c = TestClient(app)

    code = _issue_exclusive(c)
    resp = _redeem_exclusive(c, code, "buyer@gmail.com")
    assert resp.status_code == 200, resp.text
    pub = resp.json()
    assert pub["status"] == "waiting_fulfillment"
    assert pub["fulfillment"]["progress_stage"] == "dispatched"
    assert pub["fulfillment"]["progress_label"]
    assert pub["fulfillment"]["progress_updated_at"]
    assert canboso.charge_count == 0
    _assert_no_public_leak(pub, "ORDER-DOT-1001")

    assert len(app.state.mailer.sent) == 1
    sent_mail = app.state.mailer.sent[0]
    assert sent_mail["to"] == "dot-bot@example.com"
    assert sent_mail["reply_to"] == "sender@example.com"
    assert sent_mail["message_id"]
    assert f"[PLAN2-DOT][{code}]" in sent_mail["subject"]
    body = sent_mail["body"]
    for expected_key in (
        "PLAN2_DOT_TASK_BEGIN",
        "PLAN2_DOT_TASK_END",
        f"REDEEM_CODE: {code}",
        "IDEMPOTENCY_KEY:",
        "SKU_KEY: ultra_exclusive_admin",
        "BUYER_ADMIN_GMAIL: buyer@gmail.com",
        "STORE_INVITE_EMAIL: store-ultra@example.com",
        "MAX_COST_USD:",
        "DISPATCH_SEQ: 1",
        "CREATED_AT:",
    ):
        assert expected_key in body
    for secret in (
        settings.dot_webhook_token,
        settings.admin_token,
        settings.smtp_password,
        settings.dot_status_api_token,
    ):
        assert secret not in body
        assert secret not in sent_mail["subject"]

    list_resp = c.get("/api/v1/admin/codes", headers=ADMIN)
    assert list_resp.status_code == 200
    summary = next(item for item in list_resp.json()["items"] if item["code"] == code)
    assert summary["fulfillment_provider"] == "dot_email"
    assert summary["dot_stage"] == "dispatched"

    detail_resp = c.get(f"/api/v1/admin/codes/{code}", headers=ADMIN)
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["dot_fulfillment"]["provider"] == "dot_email"
    assert detail["dot_fulfillment"]["stage"] == "dispatched"
    assert detail["dot_fulfillment"]["dispatch_count"] == 1
    assert detail["dot_fulfillment"]["dispatch_message_id"] == sent_mail["message_id"]

    canboso.orders["ORDER-DOT-1001"] = {"orderCode": "ORDER-DOT-1001", "status": "paid", "deliveredAt": None}
    reply_mail = imap.push_reply(
        from_header="Dot Bot <dot-bot@example.com>",
        subject=f"Re: [PLAN2-DOT][{code}]",
        in_reply_to=sent_mail["message_id"],
        message_id="<dot-reply-1@example.com>",
        body=(
            "已下单并私信卖家核验。\n"
            "PLAN2_DOT_RESULT_BEGIN\n"
            f"REDEEM_CODE: {code}\n"
            "STATUS: pm_sent\n"
            "UPSTREAM_ORDER_CODE: ORDER-DOT-1001\n"
            "COST_USD: 67.85\n"
            "PM_SENT: true\n"
            "NOTE: Seller notified via Canboso chat\n"
            "PLAN2_DOT_RESULT_END\n"
        ),
    )

    sync_resp = c.post("/api/v1/admin/dot/sync-replies", headers=ADMIN)
    assert sync_resp.status_code == 200, sync_resp.text
    sync_data = sync_resp.json()
    assert sync_data["ok"] is True
    assert sync_data["checked"] == 1
    assert sync_data["matched"] == 1
    assert sync_data["updated_codes"] == [code]
    assert reply_mail.uid in imap.seen_uids

    detail_after_pm = c.get(f"/api/v1/admin/codes/{code}", headers=ADMIN).json()
    assert detail_after_pm["status"] == "waiting_fulfillment"
    assert detail_after_pm["upstream_order_code"] == "ORDER-DOT-1001"
    assert detail_after_pm["cost_usd"] == pytest.approx(67.85)
    assert detail_after_pm["dot_stage"] == "pm_sent"
    assert detail_after_pm["dot_fulfillment"]["pm_sent"] is True
    assert detail_after_pm["dot_fulfillment"]["reply_count"] == 1
    assert detail_after_pm["can_poll_upstream"] is False

    pub_after_pm = c.get(f"/api/v1/public/codes/{code}").json()
    assert pub_after_pm["fulfillment"]["progress_stage"] == "processing"
    _assert_no_public_leak(pub_after_pm, "ORDER-DOT-1001", "Seller notified")

    # Dot orders without dot_status_client must NEVER fall back to Canboso get_order()
    canboso.orders["ORDER-DOT-1001"] = {"orderCode": "ORDER-DOT-1001", "status": "completed", "deliveredAt": now_iso()}
    canboso_get_calls = 0
    orig_get_order = canboso.get_order

    def _tracked_get_order(order_code: str):
        nonlocal canboso_get_calls
        canboso_get_calls += 1
        return orig_get_order(order_code)

    canboso.get_order = _tracked_get_order
    polled = app.state.service.poll(code)
    assert canboso_get_calls == 0
    assert polled["status"] == "waiting_fulfillment"
    assert polled["fulfillment"]["progress_stage"] == "processing"

    # Completion arrives via IMAP reply (or webhook / configured dot_status_client)
    imap.push_reply(
        from_header="Dot Bot <dot-bot@example.com>",
        subject=f"Re: [PLAN2-DOT][{code}]",
        in_reply_to=sent_mail["message_id"],
        message_id="<dot-reply-2@example.com>",
        body=(
            "PLAN2_DOT_RESULT_BEGIN\n"
            f'{{"code": "{code}", "status": "completed", "upstream_order_code": "ORDER-DOT-1001", "event_id": "{code}-done-1"}}\n'
            "PLAN2_DOT_RESULT_END\n"
        ),
    )
    sync_done = c.post("/api/v1/admin/dot/sync-replies", headers=ADMIN)
    assert sync_done.status_code == 200, sync_done.text
    assert sync_done.json()["updated_codes"] == [code]

    pub_done = c.get(f"/api/v1/public/codes/{code}").json()
    assert pub_done["status"] == "completed"
    assert pub_done["fulfillment"]["progress_stage"] == "completed"
    _assert_no_public_leak(pub_done, "ORDER-DOT-1001")

    final_detail = c.get(f"/api/v1/admin/codes/{code}", headers=ADMIN).json()
    assert final_detail["status"] == "completed"
    assert final_detail["dot_fulfillment"]["stage"] == "completed"
    assert canboso_get_calls == 0


def test_dot_custom_status_api_completion_and_ssrf_guard(tmp_path):
    assert validate_status_api_url("https://status.example.com/orders/{order_code}") is True
    assert validate_status_api_url("file:///etc/passwd") is False
    assert validate_status_api_url("ftp://status.example.com/orders/{order_code}") is False
    assert validate_status_api_url("http://169.254.169.254/latest/meta-data/{order_code}") is False
    assert validate_status_api_url("https://status.example.com/bad url/{order_code}") is False

    api_state = {"status": "processing", "cost_usd": None, "calls": []}

    def handler(request: httpx.Request) -> httpx.Response:
        api_state["calls"].append((str(request.url), request.headers.get("authorization")))
        payload = {"data": {"status": api_state["status"], "note": "api sync"}}
        if api_state["cost_usd"] is not None:
            payload["data"]["cost_usd"] = api_state["cost_usd"]
        return httpx.Response(200, json=payload)

    status_client = DotOrderStatusClient(
        "https://status.example.com/v1/orders/{order_code}?redeem={code}",
        token="test-status-api-token",
        transport=httpx.MockTransport(handler),
    )
    settings = _make_settings(
        tmp_path,
        dot_status_api_url="https://status.example.com/v1/orders/{order_code}?redeem={code}",
    )
    canboso = DryRunCanboso()
    app = create_app(
        settings=settings,
        canboso=canboso,
        channel=DryRun16688(),
        imap_client=DryRunImapMailClient(configured=True),
        dot_status_client=status_client,
    )
    c = TestClient(app)

    code = _issue_exclusive(c)
    assert _redeem_exclusive(c, code).status_code == 200

    wh = c.post(
        "/api/v1/webhooks/dot",
        headers={"X-Dot-Token": settings.dot_webhook_token},
        json={
            "code": code,
            "status": "processing",
            "upstream_order_code": "ORDER-API-777",
            "event_id": "evt-api-1",
        },
    )
    assert wh.status_code == 200, wh.text
    assert wh.json()["upstream_polled"] is True
    assert wh.json()["status"] == "waiting_fulfillment"
    assert len(api_state["calls"]) == 1
    assert api_state["calls"][0][0] == f"https://status.example.com/v1/orders/ORDER-API-777?redeem={code}"
    assert api_state["calls"][0][1] == "Bearer test-status-api-token"

    api_state["status"] = "completed"
    api_state["cost_usd"] = 66.5
    polled = app.state.service.poll(code)
    assert polled["status"] == "completed"
    assert polled["fulfillment"]["progress_stage"] == "completed"
    assert len(api_state["calls"]) == 2
    assert canboso.charge_count == 0

    detail = c.get(f"/api/v1/admin/codes/{code}", headers=ADMIN).json()
    assert detail["cost_usd"] == pytest.approx(66.5)
    assert detail["dot_fulfillment"]["stage"] == "completed"
    assert detail["dot_fulfillment"]["api_last_status"] == "completed"


def test_imap_security_sender_whitelist_dedup_conflict_terminal_and_fallback(tmp_path):
    settings = _make_settings(tmp_path)
    canboso = DryRunCanboso()
    imap = DryRunImapMailClient(configured=True)
    app = create_app(settings=settings, canboso=canboso, channel=DryRun16688(), imap_client=imap)
    c = TestClient(app)

    code_a = _issue_exclusive(c)
    code_b = _issue_exclusive(c)
    assert _redeem_exclusive(c, code_a, "buyer-a@gmail.com").status_code == 200
    assert _redeem_exclusive(c, code_b, "buyer-b@gmail.com").status_code == 200
    msg_id_a = app.state.mailer.sent[0]["message_id"]
    msg_id_b = app.state.mailer.sent[1]["message_id"]

    # 1. Disallowed sender is ignored and never marked seen
    bad_mail = imap.push_reply(
        from_header="Spoofed <evil@untrusted.example>",
        subject=f"Re: [PLAN2-DOT][{code_a}]",
        in_reply_to=msg_id_a,
        message_id="<evil-1@untrusted.example>",
        body=f"PLAN2_DOT_RESULT_BEGIN\nREDEEM_CODE: {code_a}\nSTATUS: completed\nPLAN2_DOT_RESULT_END",
    )
    sync1 = c.post("/api/v1/admin/dot/sync-replies", headers=ADMIN).json()
    assert sync1["matched"] == 0
    assert sync1["ignored"] == 1
    assert bad_mail.uid not in imap.seen_uids
    assert c.get(f"/api/v1/admin/codes/{code_a}", headers=ADMIN).json()["status"] == "waiting_fulfillment"

    # Clear unseen evil mail for next isolated checks
    imap.inbox.clear()

    # 2. In-Reply-To points to code_a while body specifies code_b -> conflict guard rejects both
    conflict_mail = imap.push_reply(
        from_header="dot-bot@example.com",
        subject=f"Re: [PLAN2-DOT][{code_b}]",
        in_reply_to=msg_id_a,
        message_id="<conflict-1@example.com>",
        body=f"PLAN2_DOT_RESULT_BEGIN\nREDEEM_CODE: {code_b}\nSTATUS: completed\nPLAN2_DOT_RESULT_END",
    )
    sync_conflict = c.post("/api/v1/admin/dot/sync-replies", headers=ADMIN).json()
    assert sync_conflict["updated_codes"] == []
    assert sync_conflict["ignored"] == 1
    assert conflict_mail.uid not in imap.seen_uids
    detail_a = c.get(f"/api/v1/admin/codes/{code_a}", headers=ADMIN).json()
    detail_b = c.get(f"/api/v1/admin/codes/{code_b}", headers=ADMIN).json()
    assert detail_a["status"] == "waiting_fulfillment"
    assert detail_b["status"] == "waiting_fulfillment"
    assert any(ev["reason"] == "dot_reply_code_conflict" for ev in detail_a["audit_events"])

    imap.inbox.clear()

    # 3. Plain-text fallback never blindly marks completed; maps to processing & extracts order code
    canboso.orders["ORDER-TEXT-9999"] = {"orderCode": "ORDER-TEXT-9999", "status": "paid", "deliveredAt": None}
    parsed_plain = parse_dot_reply(
        from_header="dot-bot@example.com",
        subject=f"Re: [PLAN2-DOT][{code_a}]",
        body=f"All done! Completed order ORDER-TEXT-9999 for [PLAN2-DOT][{code_a}]",
        message_id="<plain-1@example.com>",
        in_reply_to=msg_id_a,
        allowed_senders={"dot-bot@example.com"},
    )
    assert parsed_plain.ignored is False
    assert parsed_plain.status == "processing"
    assert parsed_plain.upstream_order_code == "ORDER-TEXT-9999"

    imap.push_reply(
        from_header="dot-bot@example.com",
        subject=f"Re: [PLAN2-DOT][{code_a}]",
        in_reply_to=msg_id_a,
        message_id="<plain-1@example.com>",
        body=f"Order ORDER-TEXT-9999 completed for [PLAN2-DOT][{code_a}]",
    )
    sync_plain = c.post("/api/v1/admin/dot/sync-replies", headers=ADMIN).json()
    assert sync_plain["updated_codes"] == [code_a]
    detail_a_plain = c.get(f"/api/v1/admin/codes/{code_a}", headers=ADMIN).json()
    assert detail_a_plain["status"] == "waiting_fulfillment"
    assert detail_a_plain["upstream_order_code"] == "ORDER-TEXT-9999"
    assert detail_a_plain["dot_fulfillment"]["reply_count"] == 1

    # 4. Duplicate Message-ID is idempotent (does not increment reply_count)
    dup_mail = imap.push_reply(
        from_header="dot-bot@example.com",
        subject=f"Re: [PLAN2-DOT][{code_a}]",
        in_reply_to=msg_id_a,
        message_id="<plain-1@example.com>",
        body=f"PLAN2_DOT_RESULT_BEGIN\nREDEEM_CODE: {code_a}\nSTATUS: pm_sent\nPLAN2_DOT_RESULT_END",
    )
    sync_dup = c.post("/api/v1/admin/dot/sync-replies", headers=ADMIN).json()
    assert sync_dup["updated_codes"] == []
    assert dup_mail.uid in imap.seen_uids
    assert c.get(f"/api/v1/admin/codes/{code_a}", headers=ADMIN).json()["dot_fulfillment"]["reply_count"] == 1

    # 5. Terminal state protection: completed code is NOT rolled back by late intermediate reply
    imap.push_reply(
        from_header="dot-bot@example.com",
        subject=f"Re: [PLAN2-DOT][{code_b}]",
        in_reply_to=msg_id_b,
        message_id="<done-b@example.com>",
        body=f"PLAN2_DOT_RESULT_BEGIN\nREDEEM_CODE: {code_b}\nSTATUS: completed\nPLAN2_DOT_RESULT_END",
    )
    assert c.post("/api/v1/admin/dot/sync-replies", headers=ADMIN).json()["updated_codes"] == [code_b]
    assert c.get(f"/api/v1/admin/codes/{code_b}", headers=ADMIN).json()["status"] == "completed"

    imap.push_reply(
        from_header="dot-bot@example.com",
        subject=f"Re: [PLAN2-DOT][{code_b}]",
        in_reply_to=msg_id_b,
        message_id="<late-b@example.com>",
        body=f"PLAN2_DOT_RESULT_BEGIN\nREDEEM_CODE: {code_b}\nSTATUS: processing\nPLAN2_DOT_RESULT_END",
    )
    sync_late = c.post("/api/v1/admin/dot/sync-replies", headers=ADMIN).json()
    assert sync_late["updated_codes"] == []
    assert c.get(f"/api/v1/admin/codes/{code_b}", headers=ADMIN).json()["status"] == "completed"


def test_dot_exception_hints_smtp_failure_and_admin_dispatch_update(tmp_path):
    settings = _make_settings(tmp_path)
    imap = DryRunImapMailClient(configured=True)
    app = create_app(settings=settings, canboso=DryRunCanboso(), channel=DryRun16688(), imap_client=imap)
    c = TestClient(app)

    # 1. payment_profile_open -> needs_manual_review with sanitized buyer hint
    code_pp = _issue_exclusive(c)
    assert _redeem_exclusive(c, code_pp, "buyer-pp@gmail.com").status_code == 200
    msg_id_pp = app.state.mailer.sent[-1]["message_id"]
    imap.push_reply(
        from_header="dot-bot@example.com",
        subject=f"Re: [PLAN2-DOT][{code_pp}]",
        in_reply_to=msg_id_pp,
        message_id="<pp-reply@example.com>",
        body=(
            "PLAN2_DOT_RESULT_BEGIN\n"
            f"REDEEM_CODE: {code_pp}\n"
            "STATUS: payment_profile_open\n"
            "NOTE: Canboso seller said buyer payment profile is still open\n"
            "PLAN2_DOT_RESULT_END"
        ),
    )
    assert c.post("/api/v1/admin/dot/sync-replies", headers=ADMIN).json()["updated_codes"] == [code_pp]
    pub_pp = c.get(f"/api/v1/public/codes/{code_pp}").json()
    assert pub_pp["status"] == "needs_manual_review"
    assert pub_pp["fulfillment"]["progress_stage"] == "action_required"
    assert "付款资料" in (pub_pp["fulfillment"]["progress_hint"] or "")
    assert "付款资料" in (pub_pp["buyer_notice"] or "")
    assert settings.support_wechat in (pub_pp["buyer_notice"] or "")
    _assert_no_public_leak(pub_pp, "Canboso seller")

    # 2. invite_missing -> needs_manual_review with sanitized buyer hint
    code_inv = _issue_exclusive(c)
    assert _redeem_exclusive(c, code_inv, "buyer-inv@gmail.com").status_code == 200
    msg_id_inv = app.state.mailer.sent[-1]["message_id"]
    imap.push_reply(
        from_header="dot-bot@example.com",
        subject=f"Re: [PLAN2-DOT][{code_inv}]",
        in_reply_to=msg_id_inv,
        message_id="<inv-reply@example.com>",
        body=(
            "PLAN2_DOT_RESULT_BEGIN\n"
            f"REDEEM_CODE: {code_inv}\n"
            "STATUS: invite_missing\n"
            "PLAN2_DOT_RESULT_END"
        ),
    )
    assert c.post("/api/v1/admin/dot/sync-replies", headers=ADMIN).json()["updated_codes"] == [code_inv]
    pub_inv = c.get(f"/api/v1/public/codes/{code_inv}").json()
    assert pub_inv["status"] == "needs_manual_review"
    assert pub_inv["fulfillment"]["progress_stage"] == "action_required"
    assert "家庭组邀请" in (pub_inv["fulfillment"]["progress_hint"] or "")
    assert "家庭组邀请" in (pub_inv["buyer_notice"] or "")
    _assert_no_public_leak(pub_inv)

    # 3. SMTP send failure -> needs_manual_review (DOT_EMAIL_SEND_FAILED), admin can dispatch & force redispatch
    code_fail = _issue_exclusive(c)
    original_send = app.state.mailer.send
    fail_state = {"fail_dot": True}

    def flaky_send(subject, body, attachment=None, *, to_email=None, reply_to=None, message_id=None, headers=None):
        if fail_state["fail_dot"] and to_email == "dot-bot@example.com":
            raise RuntimeError("smtp connection refused")
        return original_send(
            subject,
            body,
            attachment=attachment,
            to_email=to_email,
            reply_to=reply_to,
            message_id=message_id,
            headers=headers,
        )

    app.state.mailer.send = flaky_send
    resp_fail = _redeem_exclusive(c, code_fail, "buyer-fail@gmail.com")
    assert resp_fail.status_code == 200
    assert resp_fail.json()["status"] == "needs_manual_review"
    detail_fail = c.get(f"/api/v1/admin/codes/{code_fail}", headers=ADMIN).json()
    assert detail_fail["last_error_code"] == "DOT_EMAIL_SEND_FAILED"
    assert detail_fail["dot_fulfillment"]["dispatch_count"] == 0

    # Recover SMTP and dispatch via admin endpoint
    fail_state["fail_dot"] = False
    disp1 = c.post(f"/api/v1/admin/codes/{code_fail}/dot-dispatch", headers=ADMIN)
    assert disp1.status_code == 200, disp1.text
    assert disp1.json()["status"] == "waiting_fulfillment"
    assert disp1.json()["dot_fulfillment"]["dispatch_count"] == 1
    first_mid = disp1.json()["dot_fulfillment"]["dispatch_message_id"]

    # Second dispatch without force=true is blocked with 409
    disp_dup = c.post(f"/api/v1/admin/codes/{code_fail}/dot-dispatch", headers=ADMIN, json={"force": False})
    assert disp_dup.status_code == 409
    assert disp_dup.json()["error_code"] == "DOT_ALREADY_DISPATCHED"

    # Dispatch with force=true succeeds and increments dispatch_count
    disp_force = c.post(f"/api/v1/admin/codes/{code_fail}/dot-dispatch", headers=ADMIN, json={"force": True})
    assert disp_force.status_code == 200, disp_force.text
    assert disp_force.json()["dot_fulfillment"]["dispatch_count"] == 2
    assert disp_force.json()["dot_fulfillment"]["dispatch_message_id"] != first_mid

    # Admin manual dot-update can mark completed directly
    upd = c.post(
        f"/api/v1/admin/codes/{code_fail}/dot-update",
        headers=ADMIN,
        json={"status": "completed", "note": "人工核实家庭组已生效", "poll_now": False},
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["status"] == "completed"
    assert upd.json()["dot_fulfillment"]["stage"] == "completed"


def test_dot_webhook_auth_and_idempotency(tmp_path):
    # 1. Unconfigured webhook token -> 503
    app_unconf = create_app(
        settings=_make_settings(tmp_path / "unconf", dot_webhook_token=""),
        canboso=DryRunCanboso(),
        channel=DryRun16688(),
    )
    c_unconf = TestClient(app_unconf)
    res_503 = c_unconf.post(
        "/api/v1/webhooks/dot",
        json={"code": "U20E-TEST-0001", "status": "accepted"},
    )
    assert res_503.status_code == 503
    assert res_503.json()["error_code"] == "DOT_WEBHOOK_NOT_CONFIGURED"

    # 2. Configured webhook auth & dedup
    canboso = DryRunCanboso()
    settings = _make_settings(tmp_path / "conf", dot_webhook_token="test-dot-webhook-token")
    app = create_app(settings=settings, canboso=canboso, channel=DryRun16688())
    c = TestClient(app)
    code = _issue_exclusive(c)
    assert _redeem_exclusive(c, code).status_code == 200

    # Missing / wrong tokens -> 401
    assert c.post("/api/v1/webhooks/dot", json={"code": code, "status": "accepted"}).status_code == 401
    assert c.post(
        "/api/v1/webhooks/dot",
        headers={"X-Dot-Token": "wrong-token"},
        json={"code": code, "status": "accepted"},
    ).status_code == 401
    assert c.post(
        "/api/v1/webhooks/dot",
        headers={"Authorization": "Bearer wrong-token"},
        json={"code": code, "status": "accepted"},
    ).status_code == 401

    # Valid X-Dot-Token updates state
    r1 = c.post(
        "/api/v1/webhooks/dot",
        headers={"X-Dot-Token": "test-dot-webhook-token"},
        json={"code": code, "status": "accepted", "event_id": "wh-evt-1"},
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["ok"] is True
    assert r1.json()["dot_stage"] == "accepted"
    assert r1.json()["duplicate"] is False

    # Same event_id via Bearer token is deduplicated
    r2 = c.post(
        "/api/v1/webhooks/dot",
        headers={"Authorization": "Bearer test-dot-webhook-token"},
        json={"code": code, "status": "completed", "event_id": "wh-evt-1"},
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["duplicate"] is True
    assert r2.json()["status"] == "waiting_fulfillment"

    # New event_id binding upstream_order_code does NOT call Canboso when dot_status_client is absent
    canboso.orders["ORDER-WH-200"] = {"orderCode": "ORDER-WH-200", "status": "completed", "deliveredAt": now_iso()}
    canboso_get_calls = 0
    orig_get_order = canboso.get_order

    def _count_get_order(order_code: str):
        nonlocal canboso_get_calls
        canboso_get_calls += 1
        return orig_get_order(order_code)

    canboso.get_order = _count_get_order
    r3 = c.post(
        "/api/v1/webhooks/dot",
        headers={"Authorization": "Bearer test-dot-webhook-token"},
        json={
            "code": code,
            "status": "pm_sent",
            "upstream_order_code": "ORDER-WH-200",
            "cost_usd": 68.1,
            "pm_sent": True,
            "event_id": "wh-evt-2",
        },
    )
    assert r3.status_code == 200, r3.text
    assert r3.json()["duplicate"] is False
    assert r3.json()["upstream_polled"] is False
    assert r3.json()["status"] == "waiting_fulfillment"
    assert r3.json()["dot_stage"] == "pm_sent"
    assert canboso_get_calls == 0

    r4 = c.post(
        "/api/v1/webhooks/dot",
        headers={"Authorization": "Bearer test-dot-webhook-token"},
        json={
            "code": code,
            "status": "completed",
            "upstream_order_code": "ORDER-WH-200",
            "event_id": "wh-evt-3",
        },
    )
    assert r4.status_code == 200, r4.text
    assert r4.json()["status"] == "completed"
    assert r4.json()["dot_stage"] == "completed"
    assert canboso_get_calls == 0


def test_exclusive_runtime_settings_hot_switch_and_live_preflight(tmp_path):
    # 1. Default provider is canboso (backward compatible) and no credentials leak
    canboso = DryRunCanboso()
    settings = _make_settings(
        tmp_path / "hot",
        exclusive_admin_fulfillment_provider="canboso",
        dot_imap_enabled=False,
    )
    app = create_app(settings=settings, canboso=canboso, channel=DryRun16688())
    c = TestClient(app)

    get1 = c.get("/api/v1/admin/settings/exclusive", headers=ADMIN)
    assert get1.status_code == 200
    body1 = get1.json()
    assert body1["exclusive_admin_fulfillment_provider"] == "canboso"
    assert body1["exclusive_admin_invite_email"] == "store-ultra@example.com"
    assert body1["overrides"] == []
    assert body1["capabilities"]["webhook_configured"] is True
    raw_text = json.dumps(body1, ensure_ascii=False)
    for secret in (
        settings.admin_token,
        settings.smtp_password,
        settings.dot_webhook_token,
        settings.dot_status_api_token,
    ):
        assert secret not in raw_text

    # Default canboso redeem still goes to Canboso
    code_cb = _issue_exclusive(c)
    assert _redeem_exclusive(c, code_cb, "buyer-cb@gmail.com").status_code == 200
    assert canboso.charge_count == 1
    assert len(app.state.mailer.sent) == 0

    # Validation errors on PATCH
    bad_provider = c.patch(
        "/api/v1/admin/settings/exclusive",
        headers=ADMIN,
        json={"exclusive_admin_fulfillment_provider": "unknown_provider"},
    )
    assert bad_provider.status_code == 400
    assert bad_provider.json()["error_code"] == "DOT_INVALID_PAYLOAD"

    bad_email = c.patch(
        "/api/v1/admin/settings/exclusive",
        headers=ADMIN,
        json={"dot_trigger_email": "not-an-email"},
    )
    assert bad_email.status_code == 422
    assert bad_email.json()["error_code"] == "INVALID_EMAIL"

    # Hot switch to dot_email + updated invite email & trigger email
    patch1 = c.patch(
        "/api/v1/admin/settings/exclusive",
        headers=ADMIN,
        json={
            "exclusive_admin_fulfillment_provider": "dot_email",
            "exclusive_admin_invite_email": "store-hot@example.com",
            "dot_trigger_email": "dot-hot@example.com",
            "dot_reply_allowed_senders": "dot-hot@example.com, dot-backup@example.com",
            "dot_imap_enabled": True,
            "dot_reply_timeout_minutes": 15,
        },
    )
    assert patch1.status_code == 200, patch1.text
    p1 = patch1.json()
    assert p1["exclusive_admin_fulfillment_provider"] == "dot_email"
    assert p1["exclusive_admin_invite_email"] == "store-hot@example.com"
    assert p1["dot_trigger_email"] == "dot-hot@example.com"
    assert p1["dot_imap_enabled"] is True
    assert p1["dot_reply_timeout_minutes"] == 15
    assert set(p1["overrides"]) == {
        "exclusive_admin_fulfillment_provider",
        "exclusive_admin_invite_email",
        "dot_trigger_email",
        "dot_reply_allowed_senders",
        "dot_imap_enabled",
        "dot_reply_timeout_minutes",
    }

    code_dot = _issue_exclusive(c)
    assert c.get(f"/api/v1/public/codes/{code_dot}").json()["exclusive_invite_email"] == "store-hot@example.com"
    assert _redeem_exclusive(c, code_dot, "buyer-dot@gmail.com").status_code == 200
    assert canboso.charge_count == 1  # unchanged!
    assert len(app.state.mailer.sent) == 1
    assert app.state.mailer.sent[0]["to"] == "dot-hot@example.com"
    assert "STORE_INVITE_EMAIL: store-hot@example.com" in app.state.mailer.sent[0]["body"]

    # Reset overrides via null / empty string -> reverts to .env defaults
    patch2 = c.patch(
        "/api/v1/admin/settings/exclusive",
        headers=ADMIN,
        json={
            "exclusive_admin_fulfillment_provider": None,
            "exclusive_admin_invite_email": "",
        },
    )
    assert patch2.status_code == 200
    assert patch2.json()["exclusive_admin_fulfillment_provider"] == "canboso"
    assert patch2.json()["exclusive_admin_invite_email"] == "store-ultra@example.com"

    # 2. Live mode preflight checks leave redeem code unused on missing Dot or SMTP config
    live_missing_trigger = _make_settings(
        tmp_path / "live_no_dot",
        execution_mode="live",
        smtp_host="smtp.example.com",
        smtp_username="sender@example.com",
        smtp_password="smtp-secret-placeholder",
        exclusive_admin_fulfillment_provider="dot_email",
        dot_trigger_email="",
    )
    app_live1 = create_app(
        settings=live_missing_trigger,
        canboso=DryRunCanboso(),
        channel=DryRun16688(),
        imap_client=DryRunImapMailClient(configured=False),
    )
    c_live1 = TestClient(app_live1)
    code_l1 = _issue_exclusive(c_live1)
    r_l1 = _redeem_exclusive(c_live1, code_l1)
    assert r_l1.status_code == 503
    assert r_l1.json()["error_code"] == "SERVICE_TEMPORARILY_UNAVAILABLE"
    assert "派单" not in r_l1.json()["message"]
    assert c_live1.get(f"/api/v1/admin/codes/{code_l1}", headers=ADMIN).json()["status"] == "unused"

    live_missing_smtp = _make_settings(
        tmp_path / "live_no_smtp",
        execution_mode="live",
        smtp_host="",
        smtp_username="",
        smtp_password="",
        exclusive_admin_fulfillment_provider="dot_email",
        dot_trigger_email="dot-bot@example.com",
    )
    app_live2 = create_app(
        settings=live_missing_smtp,
        canboso=DryRunCanboso(),
        channel=DryRun16688(),
        imap_client=DryRunImapMailClient(configured=False),
    )
    c_live2 = TestClient(app_live2)
    code_l2 = _issue_exclusive(c_live2)
    r_l2 = _redeem_exclusive(c_live2, code_l2)
    assert r_l2.status_code == 503
    assert r_l2.json()["error_code"] == "SERVICE_TEMPORARILY_UNAVAILABLE"
    assert "派单" not in r_l2.json()["message"]
    assert c_live2.get(f"/api/v1/admin/codes/{code_l2}", headers=ADMIN).json()["status"] == "unused"


def test_dot_timeout_alert_test_email_sweep_and_public_refresh(tmp_path):
    settings = _make_settings(tmp_path, dot_reply_timeout_minutes=20, dot_imap_enabled=True)
    imap = DryRunImapMailClient(configured=True)
    fetch_calls = {"count": 0}
    original_fetch = imap.fetch_recent_replies

    def tracked_fetch(allowed_senders, since_days=3, limit=30):
        fetch_calls["count"] += 1
        return original_fetch(allowed_senders, since_days=since_days, limit=limit)

    imap.fetch_recent_replies = tracked_fetch
    app = create_app(settings=settings, canboso=DryRunCanboso(), channel=DryRun16688(), imap_client=imap)
    c = TestClient(app)

    # 1. Zero active Dot orders -> run_dot_reply_sweep skips IMAP completely
    sweep_idle = asyncio.run(app.state.run_dot_reply_sweep())
    assert sweep_idle["active"] == 0
    assert sweep_idle["synced"] is False
    assert fetch_calls["count"] == 0

    # 2. Admin test email sends safe dry test prompt
    test_mail_resp = c.post("/api/v1/admin/dot/test-email", headers=ADMIN)
    assert test_mail_resp.status_code == 200, test_mail_resp.text
    tm = test_mail_resp.json()
    assert tm["ok"] is True
    assert tm["recipient"] == "dot-bot@example.com"
    assert tm["message_id"]
    last_sent = app.state.mailer.sent[-1]
    assert "[PLAN2-DOT-TEST]" in last_sent["subject"]
    assert "严禁执行任何下单或私信" in last_sent["body"]
    assert "status: test_ok" in last_sent["body"]

    # 3. Reply timeout alert fires exactly once and keeps waiting_fulfillment
    code = _issue_exclusive(c)
    assert _redeem_exclusive(c, code, "buyer-timeout@gmail.com").status_code == 200
    dispatch_msg_id = app.state.mailer.sent[-1]["message_id"]
    old_ts = (datetime.now(timezone.utc) - timedelta(minutes=25)).isoformat(timespec="seconds")
    row = app.state.ledger.get_code(code)
    dot_state = json.loads(row["dot_fulfillment_json"])
    dot_state["dispatched_at"] = old_ts
    dot_state["last_dispatched_at"] = old_ts
    app.state.ledger.update_dot_fulfillment(code, dot_state)

    sent_before_timeout = len(app.state.mailer.sent)
    sweep1 = asyncio.run(app.state.run_dot_reply_sweep())
    assert sweep1["active"] == 1
    assert sweep1["synced"] is True
    assert sweep1["timeout_alerted"] == [code]
    assert fetch_calls["count"] == 1
    assert len(app.state.mailer.sent) == sent_before_timeout + 1
    alert_mail = app.state.mailer.sent[-1]
    assert alert_mail["to"] == "merchant@example.com"
    assert "DOT_REPLY_TIMEOUT" in alert_mail["body"]

    detail_after_timeout = c.get(f"/api/v1/admin/codes/{code}", headers=ADMIN).json()
    assert detail_after_timeout["status"] == "waiting_fulfillment"
    assert detail_after_timeout["dot_fulfillment"]["timeout_alerted_at"] is not None

    # Running sweep a second time does NOT emit duplicate timeout alert
    sweep2 = asyncio.run(app.state.run_dot_reply_sweep())
    assert sweep2["timeout_alerted"] == []
    assert len(app.state.mailer.sent) == sent_before_timeout + 1

    # 4. Buyer public refresh triggers lightweight IMAP sync and completes order
    imap.push_reply(
        from_header="dot-bot@example.com",
        subject=f"Re: [PLAN2-DOT][{code}]",
        in_reply_to=dispatch_msg_id,
        message_id="<refresh-complete@example.com>",
        body=f"PLAN2_DOT_RESULT_BEGIN\nREDEEM_CODE: {code}\nSTATUS: completed\nPLAN2_DOT_RESULT_END",
    )
    refresh_resp = c.post(f"/api/v1/public/codes/{code}/refresh")
    assert refresh_resp.status_code == 200, refresh_resp.text
    refreshed = refresh_resp.json()
    assert refreshed["status"] == "completed"
    assert refreshed["fulfillment"]["progress_stage"] == "completed"
    assert refreshed["cooldown_seconds"] == 0


def test_build_dot_dispatch_email_and_parse_json_code_fence():
    subject, body, message_id, headers = build_dot_dispatch_email(
        code="U20E-ABCD-1234",
        idempotency_key="redeem:U20E-ABCD-1234",
        sku_key="ultra_exclusive_admin",
        buyer_email="buyer@gmail.com",
        store_invite_email="store-ultra@example.com",
        max_cost_usd=72.0,
        dispatch_seq=1,
    )
    assert "[PLAN2-DOT][U20E-ABCD-1234]" in subject
    assert message_id.startswith("<") and message_id.endswith(">")
    assert headers["X-Plan2-Redeem-Code"] == "U20E-ABCD-1234"
    assert "PLAN2_DOT_TASK_BEGIN" in body and "PLAN2_DOT_TASK_END" in body

    parsed = parse_dot_reply(
        from_header="Dot <dot-bot@example.com>",
        subject=f"Re: {subject}",
        body='Got it!\n```json\n{"code": "U20E-ABCD-1234", "status": "ordered", "upstream_order_code": "ORD-JSON-88", "cost_usd": 68.0}\n```',
        message_id="<json-reply@example.com>",
        in_reply_to=message_id,
        allowed_senders={"dot-bot@example.com"},
    )
    assert parsed.ignored is False
    assert parsed.code == "U20E-ABCD-1234"
    assert parsed.status == "ordered"
    assert parsed.upstream_order_code == "ORD-JSON-88"
    assert parsed.cost_usd == pytest.approx(68.0)


def test_imap_qq_autoderivation_ledger_whitelist_and_non_exclusive_isolation(tmp_path):
    settings = _make_settings(
        tmp_path,
        smtp_host="smtp.qq.com",
        smtp_username="sender@example.com",
        smtp_password="smtp-secret-placeholder",
        dot_imap_host="",
        dot_imap_username="",
        dot_imap_password="",
    )
    imap_live = ImapMailClient.from_settings(settings)
    assert imap_live.host == "imap.qq.com"
    assert imap_live.port == 993
    assert imap_live.username == "sender@example.com"
    assert imap_live.password == "smtp-secret-placeholder"
    assert imap_live.is_configured is True

    app = create_app(settings=settings, canboso=DryRunCanboso(), channel=DryRun16688())
    with pytest.raises(ValueError):
        app.state.ledger.set_runtime_settings({"admin_token": "hijack"})
    with pytest.raises(ValueError):
        app.state.ledger.set_runtime_settings({"dot_webhook_token": "hijack"})

    c = TestClient(app)
    slot_resp = c.post(
        "/api/v1/admin/codes/issue",
        headers=ADMIN,
        json={"sku_key": "ultra_shared_slot", "channel": "taobao"},
    )
    assert slot_resp.status_code == 201
    slot_code = slot_resp.json()["code"]
    pub_slot = c.get(f"/api/v1/public/codes/{slot_code}").json()
    assert pub_slot["fulfillment"]["progress_stage"] is None
    assert pub_slot["fulfillment"]["progress_label"] is None
    assert pub_slot["fulfillment"]["progress_hint"] is None
    assert pub_slot["fulfillment"]["progress_updated_at"] is None

    assert c.post(f"/api/v1/admin/codes/{slot_code}/dot-dispatch", headers=ADMIN).status_code == 409
    assert (
        c.post(
            f"/api/v1/admin/codes/{slot_code}/dot-update",
            headers=ADMIN,
            json={"status": "processing", "poll_now": False},
        ).status_code
        == 409
    )
    assert (
        c.post(
            "/api/v1/webhooks/dot",
            headers={"X-Dot-Token": settings.dot_webhook_token},
            json={"code": slot_code, "status": "processing"},
        ).status_code
        == 409
    )


def test_dot_order_blocks_canboso_reorder_and_replay(tmp_path):
    settings = _make_settings(tmp_path)
    canboso = DryRunCanboso()
    mailer = Mailer(settings)
    imap = DryRunImapMailClient()
    app = create_app(
        settings=settings,
        canboso=canboso,
        channel=DryRun16688(),
        mailer=mailer,
        imap_client=imap,
    )
    c = TestClient(app)

    code = _issue_exclusive(c)
    assert _redeem_exclusive(c, code).status_code == 200
    fail_resp = c.post(
        f"/api/v1/admin/codes/{code}/dot-update",
        headers=ADMIN,
        json={"status": "failed", "note": "人工复核中", "poll_now": False},
    )
    assert fail_resp.status_code == 200, fail_resp.text
    assert fail_resp.json()["status"] == "needs_manual_review"
    assert fail_resp.json()["can_reorder"] is False

    list_resp = c.get("/api/v1/admin/codes", headers=ADMIN)
    assert list_resp.status_code == 200
    items = [item for item in list_resp.json()["items"] if item["code"] == code]
    assert len(items) == 1
    assert items[0]["can_reorder"] is False

    retry_same = c.post(
        f"/api/v1/admin/codes/{code}/retry",
        headers=ADMIN,
        json={"force_new_order": False},
    )
    assert retry_same.status_code == 409, retry_same.text
    assert retry_same.json()["error_code"] == "RETRY_NOT_AVAILABLE"

    retry_force = c.post(
        f"/api/v1/admin/codes/{code}/retry",
        headers=ADMIN,
        json={"force_new_order": True},
    )
    assert retry_force.status_code == 409, retry_force.text
    assert retry_force.json()["error_code"] == "RETRY_NOT_AVAILABLE"
    assert len(canboso.orders) == 0

    row = app.state.ledger.get_code(code)
    assert (
        app.state.ledger.claim_purchase_retry(
            code,
            str(row["idempotency_key"] or ""),
            "direct_retry_check",
            force_new_order=False,
        )
        == "RETRY_NOT_AVAILABLE"
    )
    assert (
        app.state.ledger.claim_purchase_retry(
            code,
            str(row["idempotency_key"] or ""),
            "direct_retry_check_force",
            force_new_order=True,
            new_idempotency_key="new-idem-key",
            new_payload_json="{}",
        )
        == "RETRY_NOT_AVAILABLE"
    )


def test_dot_terminal_protection_and_live_empty_send_guard(tmp_path):
    settings = _make_settings(tmp_path)
    app = create_app(
        settings=settings,
        canboso=DryRunCanboso(),
        channel=DryRun16688(),
        mailer=Mailer(settings),
        imap_client=DryRunImapMailClient(),
    )
    c = TestClient(app)

    completed_code = _issue_exclusive(c)
    assert _redeem_exclusive(c, completed_code).status_code == 200
    done_resp = c.post(
        f"/api/v1/admin/codes/{completed_code}/dot-update",
        headers=ADMIN,
        json={"status": "completed", "poll_now": False},
    )
    assert done_resp.status_code == 200
    assert done_resp.json()["status"] == "completed"

    admin_blocked = c.post(
        f"/api/v1/admin/codes/{completed_code}/dot-update",
        headers=ADMIN,
        json={"status": "failed", "poll_now": False},
    )
    assert admin_blocked.status_code == 409, admin_blocked.text
    assert admin_blocked.json()["error_code"] == "DOT_NOT_APPLICABLE"
    assert app.state.ledger.get_code(completed_code)["status"] == "completed"

    webhook_ignored = c.post(
        "/api/v1/webhooks/dot",
        headers={"X-Dot-Token": settings.dot_webhook_token},
        json={"code": completed_code, "status": "processing", "event_id": "evt-late-completed"},
    )
    assert webhook_ignored.status_code == 200
    assert webhook_ignored.json()["ignored"] is True
    assert app.state.ledger.get_code(completed_code)["status"] == "completed"

    warranty_code = _issue_exclusive(c)
    assert _redeem_exclusive(c, warranty_code).status_code == 200
    with app.state.ledger.transaction(immediate=True) as conn:
        conn.execute(
            "UPDATE codes SET status='delivered_pending_warranty' WHERE code=?",
            (warranty_code,),
        )

    warranty_admin_blocked = c.post(
        f"/api/v1/admin/codes/{warranty_code}/dot-update",
        headers=ADMIN,
        json={"status": "processing", "poll_now": False},
    )
    assert warranty_admin_blocked.status_code == 409, warranty_admin_blocked.text
    assert warranty_admin_blocked.json()["error_code"] == "DOT_NOT_APPLICABLE"
    assert app.state.ledger.get_code(warranty_code)["status"] == "delivered_pending_warranty"

    warranty_webhook_ignored = c.post(
        "/api/v1/webhooks/dot",
        headers={"X-Dot-Token": settings.dot_webhook_token},
        json={"code": warranty_code, "status": "failed", "event_id": "evt-late-warranty"},
    )
    assert warranty_webhook_ignored.status_code == 200
    assert warranty_webhook_ignored.json()["ignored"] is True
    assert app.state.ledger.get_code(warranty_code)["status"] == "delivered_pending_warranty"

    class EmptyReturnLiveMailer(Mailer):
        def is_configured(self) -> bool:
            return True

        def send(self, *args, **kwargs) -> str:
            return ""

    live_settings = _make_settings(
        tmp_path / "live_empty_send",
        execution_mode="live",
        smtp_host="smtp.example.com",
        smtp_port=465,
        smtp_username="sender@example.com",
        smtp_password="smtp-secret-placeholder",
        smtp_from="sender@example.com",
    )
    live_app = create_app(
        settings=live_settings,
        canboso=DryRunCanboso(),
        channel=DryRun16688(),
        mailer=EmptyReturnLiveMailer(live_settings),
        imap_client=DryRunImapMailClient(),
    )
    live_client = TestClient(live_app)
    live_code = _issue_exclusive(live_client)
    assert _redeem_exclusive(live_client, live_code).status_code == 200
    live_row = live_app.state.ledger.get_code(live_code)
    assert live_row["status"] == "needs_manual_review"
    assert live_row["last_error_code"] == "DOT_EMAIL_SEND_FAILED"

    redispatch_resp = live_client.post(
        f"/api/v1/admin/codes/{live_code}/dot-dispatch",
        headers=ADMIN,
        json={"force": True},
    )
    assert redispatch_resp.status_code >= 500
    assert redispatch_resp.json()["error_code"] == "SMTP_ERROR"

    test_mail_resp = live_client.post("/api/v1/admin/dot/test-email", headers=ADMIN)
    assert test_mail_resp.status_code >= 500
    assert test_mail_resp.json()["error_code"] == "SMTP_ERROR"


def test_sanitize_buyer_hint_chinese_boundaries_and_channel4():
    fallback = "订单处理中，请稍后刷新查看进度"
    blocked_samples = [
        "Dot机器人正在处理，请稍候",
        "已通过dot发信等待回复",
        "请等TG私信确认后再刷新",
        "4号渠道处理中，请稍候",
        "4 号队列排队中",
        "四号通道暂时异常",
    ]
    for sample in blocked_samples:
        assert sanitize_buyer_hint(sample, fallback=fallback) == fallback
    safe_text = "请确认已关闭 Google 付款资料后联系客服核对"
    assert sanitize_buyer_hint(safe_text, fallback=fallback) == safe_text


def test_imap_conflict_dedup_allowed_senders_search_fallback_and_close_on_login_error(
    tmp_path,
    monkeypatch,
):
    settings = _make_settings(tmp_path)
    mailer = Mailer(settings)
    imap = DryRunImapMailClient()
    app = create_app(
        settings=settings,
        canboso=DryRunCanboso(),
        channel=DryRun16688(),
        mailer=mailer,
        imap_client=imap,
    )
    c = TestClient(app)

    code_a = _issue_exclusive(c)
    code_b = _issue_exclusive(c)
    assert _redeem_exclusive(c, code_a, "buyer-a@gmail.com").status_code == 200
    assert _redeem_exclusive(c, code_b, "buyer-b@gmail.com").status_code == 200
    msg_id_a = json.loads(app.state.ledger.get_code(code_a)["dot_fulfillment_json"])["dispatch_message_id"]

    sent_before = len(mailer.sent)
    imap.push_reply(
        from_header="dot-bot@example.com",
        subject=f"Re: [PLAN2-DOT][{code_b}] status update",
        body=f"PLAN2_DOT_RESULT_BEGIN\nREDEEM_CODE: {code_b}\nSTATUS: processing\nPLAN2_DOT_RESULT_END",
        message_id="<conflict-dedup-001@example.com>",
        in_reply_to=msg_id_a,
    )

    first_sync = c.post("/api/v1/admin/dot/sync-replies", headers=ADMIN)
    assert first_sync.status_code == 200
    first_data = first_sync.json()
    assert first_data["ok"] is False
    assert first_data["ignored"] == 1
    assert len(first_data["errors"]) == 1
    conflict_events_1 = [
        evt for evt in app.state.ledger.audit(code_a) if evt["reason"] == "dot_reply_code_conflict"
    ]
    assert len(conflict_events_1) == 1
    sent_after_first = len(mailer.sent)
    assert sent_after_first == sent_before + 1

    second_sync = c.post("/api/v1/admin/dot/sync-replies", headers=ADMIN)
    assert second_sync.status_code == 200
    second_data = second_sync.json()
    assert second_data["ok"] is True
    assert second_data["errors"] == []
    assert second_data["ignored"] == 1
    conflict_events_2 = [
        evt for evt in app.state.ledger.audit(code_a) if evt["reason"] == "dot_reply_code_conflict"
    ]
    assert len(conflict_events_2) == 1
    assert len(mailer.sent) == sent_after_first

    # ImapMailClient._connect() must close client/socket when login() raises.
    closed_state = {"logout": False, "shutdown": False, "sock_closed": False}

    class FakeSock:
        def close(self):
            closed_state["sock_closed"] = True

    class FailingLoginImap:
        def __init__(self, host, port, timeout=None):
            self.sock = FakeSock()

        def login(self, user, password):
            raise imaplib.IMAP4.error("auth failed")

        def logout(self):
            closed_state["logout"] = True

        def shutdown(self):
            closed_state["shutdown"] = True

    monkeypatch.setattr(imaplib, "IMAP4_SSL", FailingLoginImap)
    imap_client = ImapMailClient(
        host="imap.example.com",
        port=993,
        username="sender@example.com",
        password="smtp-secret-placeholder",
    )
    with pytest.raises(imaplib.IMAP4.error):
        imap_client._connect()
    assert closed_state["logout"] is True
    assert closed_state["shutdown"] is True
    assert closed_state["sock_closed"] is True

    # Empty allowed_senders short-circuits without opening IMAP connection.
    connect_calls = {"count": 0}

    class NeverConnectImap:
        def __init__(self, *args, **kwargs):
            connect_calls["count"] += 1
            raise AssertionError("Should not connect when allowed_senders is empty")

    monkeypatch.setattr(imaplib, "IMAP4_SSL", NeverConnectImap)
    assert imap_client.fetch_recent_replies(set()) == []
    assert connect_calls["count"] == 0

    # Allowed-sender FROM search & fallback when FROM search is unsupported (>30 noise unseen mails).
    raw_dot_mail = (
        b"From: dot-bot@example.com\r\n"
        b"Subject: Re: [PLAN2-DOT][U20E-TEST-0001]\r\n"
        b"Message-ID: <dot-uid-5@example.com>\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n\r\n"
        b"PLAN2_DOT_RESULT_BEGIN\r\nSTATUS: processing\r\nPLAN2_DOT_RESULT_END\r\n"
    )
    raw_noise_header = b"From: noise@example.com\r\n\r\n"
    raw_dot_header = b"From: dot-bot@example.com\r\n\r\n"

    search_log: list[tuple] = []

    def _make_fake_imap(*, fail_from_search: bool):
        class FakeSearchImap:
            def __init__(self, host, port, timeout=None):
                self.sock = FakeSock()

            def login(self, user, password):
                return ("OK", [b"Logged in"])

            def select(self, folder):
                return ("OK", [b"40"])

            def uid(self, cmd, *args):
                if cmd == "SEARCH":
                    search_log.append(args)
                    if "FROM" in args:
                        if fail_from_search:
                            return ("NO", [b"FROM search unsupported"])
                        return ("OK", [b"5"])
                    return ("OK", [" ".join(str(i) for i in range(1, 41)).encode("ascii")])
                if cmd == "FETCH":
                    uid_str, spec = args[0], args[1]
                    if "HEADER.FIELDS" in spec:
                        hdr = raw_dot_header if uid_str == "5" else raw_noise_header
                        return ("OK", [(b"HDR", hdr)])
                    if uid_str == "5":
                        return ("OK", [(b"BODY", raw_dot_mail)])
                    return ("NO", [])
                return ("OK", [])

            def logout(self):
                return ("BYE", [])

            def shutdown(self):
                return None

        return FakeSearchImap

    monkeypatch.setattr(imaplib, "IMAP4_SSL", _make_fake_imap(fail_from_search=False))
    direct_mails = imap_client.fetch_recent_replies({"dot-bot@example.com"}, limit=10)
    assert [m.uid for m in direct_mails] == ["5"]
    assert any("FROM" in call and '"dot-bot@example.com"' in call for call in search_log)

    search_log.clear()
    monkeypatch.setattr(imaplib, "IMAP4_SSL", _make_fake_imap(fail_from_search=True))
    fallback_mails = imap_client.fetch_recent_replies({"dot-bot@example.com"}, limit=10)
    assert [m.uid for m in fallback_mails] == ["5"]
    assert fallback_mails[0].message_id == "<dot-uid-5@example.com>"


def test_dot_status_api_ssrf_networks_and_redirect_rejection():
    forbidden_urls = [
        "http://localhost/orders/{order_code}",
        "http://api.localhost/orders/{order_code}",
        "http://svc.local/orders/{order_code}",
        "http://meta.internal/orders/{order_code}",
        "http://127.0.0.1/orders/{order_code}",
        "http://[::1]/orders/{order_code}",
        "http://10.0.0.1/orders/{order_code}",
        "http://172.16.0.1/orders/{order_code}",
        "http://192.168.1.1/orders/{order_code}",
        "http://[fe80::1]/orders/{order_code}",
        "http://169.254.169.254/latest/meta-data",
        "http://100.100.100.200/latest/meta-data",
        "http://[::ffff:127.0.0.1]/orders/{order_code}",
    ]
    for url in forbidden_urls:
        assert validate_status_api_url(url) is False, f"Expected SSRF URL blocked: {url}"
    assert validate_status_api_url("https://api.example.com/orders/{order_code}") is True

    redirect_client = DotOrderStatusClient(
        "https://api.example.com/orders/{order_code}",
        token="status-token-placeholder",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(302, headers={"Location": "http://169.254.169.254/"})
        ),
    )
    with pytest.raises(UpstreamError) as exc_info:
        redirect_client.get_order_status("ORDER-REDIR-01", "U20E-TEST-0001")
    assert exc_info.value.status_code == 302


def test_dot_sweep_includes_recent_manual_review_and_24h_timeout_marks_stage_failed(tmp_path):
    settings = _make_settings(tmp_path)
    imap = DryRunImapMailClient()
    canboso = DryRunCanboso()
    app = create_app(
        settings=settings,
        canboso=canboso,
        channel=DryRun16688(),
        mailer=Mailer(settings),
        imap_client=imap,
    )
    c = TestClient(app)

    # Part A: only a recent needs_manual_review Dot order exists -> sweep still polls IMAP and recovers it.
    recover_code = _issue_exclusive(c)
    assert _redeem_exclusive(c, recover_code).status_code == 200
    review_resp = c.post(
        f"/api/v1/admin/codes/{recover_code}/dot-update",
        headers=ADMIN,
        json={"status": "payment_profile_open", "poll_now": False},
    )
    assert review_resp.status_code == 200
    assert review_resp.json()["status"] == "needs_manual_review"

    old_review_code = _issue_exclusive(c)
    assert _redeem_exclusive(c, old_review_code, "old-buyer@gmail.com").status_code == 200
    assert (
        c.post(
            f"/api/v1/admin/codes/{old_review_code}/dot-update",
            headers=ADMIN,
            json={"status": "failed", "poll_now": False},
        ).status_code
        == 200
    )
    old_ts = (datetime.now(timezone.utc).astimezone() - timedelta(days=9)).isoformat(timespec="seconds")
    with app.state.ledger.transaction(immediate=True) as conn:
        conn.execute("UPDATE codes SET updated_at=? WHERE code=?", (old_ts, old_review_code))

    recent_candidates = app.state.ledger.list_active_dot_waiting_codes(include_recent_manual_review_days=7)
    assert [r["code"] for r in recent_candidates] == [recover_code]

    imap.push_reply(
        from_header="dot-bot@example.com",
        subject=f"Re: [PLAN2-DOT][{recover_code}] completed",
        body=f"PLAN2_DOT_RESULT_BEGIN\nREDEEM_CODE: {recover_code}\nSTATUS: completed\nPLAN2_DOT_RESULT_END",
        message_id="<recover-manual-review-001@example.com>",
    )
    sweep_result = asyncio.run(app.state.run_dot_reply_sweep())
    assert sweep_result["active"] == 1
    assert sweep_result["synced"] is True
    assert recover_code in sweep_result["updated_codes"]
    assert sweep_result["timeout_alerted"] == []
    assert app.state.ledger.get_code(recover_code)["status"] == "completed"

    # Part B1: poll() >24h timeout on Dot order without status API marks FULFILLMENT_TIMEOUT WITHOUT touching Canboso.
    timeout_code_1 = _issue_exclusive(c)
    assert _redeem_exclusive(c, timeout_code_1, "timeout1@gmail.com").status_code == 200
    assert (
        c.post(
            f"/api/v1/admin/codes/{timeout_code_1}/dot-update",
            headers=ADMIN,
            json={"status": "processing", "upstream_order_code": "ORDER-TO-24H-1", "poll_now": False},
        ).status_code
        == 200
    )
    over_24h = (datetime.now(timezone.utc).astimezone() - timedelta(hours=25)).isoformat(timespec="seconds")
    with app.state.ledger.transaction(immediate=True) as conn:
        conn.execute("UPDATE codes SET submitted_at=? WHERE code=?", (over_24h, timeout_code_1))

    orig_get_order = canboso.get_order
    canboso_calls = 0

    def _raise_timeout(order_code: str):
        nonlocal canboso_calls
        canboso_calls += 1
        raise UpstreamTimeout(f"timeout {order_code}")

    canboso.get_order = _raise_timeout
    try:
        app.state.service.poll(timeout_code_1)
    finally:
        canboso.get_order = orig_get_order

    assert canboso_calls == 0
    row_t1 = app.state.ledger.get_code(timeout_code_1)
    dot_t1 = json.loads(row_t1["dot_fulfillment_json"])
    assert row_t1["status"] == "needs_manual_review"
    assert row_t1["last_error_code"] == "FULFILLMENT_TIMEOUT"
    assert dot_t1["stage"] == "failed"
    assert dot_t1["error_code"] == "FULFILLMENT_TIMEOUT"

    # Part B2: _poll_dot_status_api() 24h timeout exception sets dot_fulfillment.stage == "failed".
    failing_status_client = DotOrderStatusClient(
        "https://api.example.com/orders/{order_code}",
        token="status-token-placeholder",
        transport=httpx.MockTransport(lambda request: httpx.Response(500, json={"error": "boom"})),
    )
    settings_b2 = _make_settings(
        tmp_path / "status_timeout",
        dot_status_api_url="https://api.example.com/orders/{order_code}",
    )
    app_b2 = create_app(
        settings=settings_b2,
        canboso=DryRunCanboso(),
        channel=DryRun16688(),
        mailer=Mailer(settings_b2),
        imap_client=DryRunImapMailClient(),
        dot_status_client=failing_status_client,
    )
    c_b2 = TestClient(app_b2)
    timeout_code_2 = _issue_exclusive(c_b2)
    assert _redeem_exclusive(c_b2, timeout_code_2, "timeout2@gmail.com").status_code == 200
    assert (
        c_b2.post(
            f"/api/v1/admin/codes/{timeout_code_2}/dot-update",
            headers=ADMIN,
            json={"status": "processing", "upstream_order_code": "ORDER-TO-24H-2", "poll_now": False},
        ).status_code
        == 200
    )
    with app_b2.state.ledger.transaction(immediate=True) as conn:
        conn.execute("UPDATE codes SET submitted_at=? WHERE code=?", (over_24h, timeout_code_2))

    app_b2.state.service.poll(timeout_code_2)
    row_t2 = app_b2.state.ledger.get_code(timeout_code_2)
    dot_t2 = json.loads(row_t2["dot_fulfillment_json"])
    assert row_t2["status"] == "needs_manual_review"
    assert row_t2["last_error_code"] == "FULFILLMENT_TIMEOUT"
    assert dot_t2["stage"] == "failed"
    assert dot_t2["error_code"] == "FULFILLMENT_TIMEOUT"


def test_ux_input_normalization_non_google_block_and_friendly_422(tmp_path):
    settings = _make_settings(tmp_path)
    app = create_app(
        settings=settings,
        canboso=DryRunCanboso(),
        channel=DryRun16688(),
        imap_client=DryRunImapMailClient(configured=True),
    )
    c = TestClient(app)
    code = _issue_exclusive(c)

    # Fullwidth / whitespace / trailing Chinese punctuation in public code route
    messy_code = code.lower().replace("-", "－") + "。  "
    r_get = c.get(f"/api/v1/public/codes/{messy_code}")
    assert r_get.status_code == 200, r_get.text
    assert r_get.json()["code"] == code

    # Friendly Chinese 422 on malformed public payload (no raw Pydantic detail leak)
    r_422 = c.post(
        f"/api/v1/public/codes/{code}/redeem",
        json={"buyer_email": 12345, "preflight_confirmed": ["bad"]},
    )
    assert r_422.status_code == 422
    body_422 = r_422.json()
    assert body_422["error_code"] == "INVALID_INPUT"
    assert "detail" not in body_422

    # Non-Google consumer domains hard-blocked on ultra_exclusive_admin
    for bad_email in ("123456@qq.com", "user@163.com", "user@outlook.com", "user@vip.qq.com"):
        r_block = _redeem_exclusive(c, messy_code, bad_email)
        assert r_block.status_code == 400, bad_email
        assert r_block.json()["error_code"] == "NON_GOOGLE_EMAIL_NOT_SUPPORTED"
        assert app.state.ledger.get_code(code)["status"] == "unused"

    # Fullwidth + zero-width Gmail normalizes cleanly and succeeds
    fullwidth_gmail = "\u200bＢｕｙｅｒ．Ｎｏｒｍ＠ｇｍａｉｌ．ｃｏｍ\ufeff"
    r_ok = _redeem_exclusive(c, messy_code, fullwidth_gmail)
    assert r_ok.status_code == 200, r_ok.text
    assert r_ok.json()["buyer_email_masked"] == "buyer.norm@gmail.com"

    # Google Workspace custom domain is allowed
    ws_code = _issue_exclusive(c)
    r_ws = _redeem_exclusive(c, ws_code, "admin@acme-workspace.io")
    assert r_ws.status_code == 200, r_ws.text
    assert r_ws.json()["buyer_email_masked"] == "admin@acme-workspace.io"


def test_ux_action_required_vs_manual_review_and_hint_sanitizer(tmp_path):
    settings = _make_settings(tmp_path)
    app = create_app(
        settings=settings,
        canboso=DryRunCanboso(),
        channel=DryRun16688(),
        imap_client=DryRunImapMailClient(configured=True),
    )
    c = TestClient(app)

    # 1. payment_profile_open -> action_required + payment_profile_open + sanitized hint
    code_pay = _issue_exclusive(c)
    assert _redeem_exclusive(c, code_pay, "paycheck@gmail.com").status_code == 200
    r_wh1 = c.post(
        "/api/v1/webhooks/dot",
        headers={"X-Dot-Token": "test-dot-webhook-token"},
        json={
            "code": code_pay,
            "status": "payment_profile_open",
            "buyer_hint": "点点反馈4号电报微信检查 webhook API 成本失败 https://evil.example test@example.com",
            "event_id": "evt-pay-sanitize-1",
        },
    )
    assert r_wh1.status_code == 200
    pub_pay = c.get(f"/api/v1/public/codes/{code_pay}").json()
    assert pub_pay["status"] == "needs_manual_review"
    assert pub_pay["fulfillment"]["progress_stage"] == "action_required"
    assert pub_pay["fulfillment"]["action_reason"] == "payment_profile_open"
    assert pub_pay["fulfillment"]["buyer_recheck_eligible"] is True
    assert pub_pay["fulfillment"]["buyer_recheck_remaining"] == 2
    _assert_no_public_leak(pub_pay, "点点", "4号", "电报", "webhook", "https://evil.example", "test@example.com")

    # 2. invite_missing -> action_required + invite_missing
    code_inv = _issue_exclusive(c)
    assert _redeem_exclusive(c, code_inv, "invcheck@gmail.com").status_code == 200
    assert (
        c.post(
            "/api/v1/webhooks/dot",
            headers={"X-Dot-Token": "test-dot-webhook-token"},
            json={"code": code_inv, "status": "invite_missing", "event_id": "evt-inv-1"},
        ).status_code
        == 200
    )
    pub_inv = c.get(f"/api/v1/public/codes/{code_inv}").json()
    assert pub_inv["fulfillment"]["progress_stage"] == "action_required"
    assert pub_inv["fulfillment"]["action_reason"] == "invite_missing"
    assert pub_inv["fulfillment"]["buyer_recheck_eligible"] is True

    # 3. Merchant/upstream failure -> manual_review (NOT action_required) and NOT recheckable
    code_err = _issue_exclusive(c)
    assert _redeem_exclusive(c, code_err, "merchantfail@gmail.com").status_code == 200
    assert (
        c.post(
            "/api/v1/webhooks/dot",
            headers={"X-Dot-Token": "test-dot-webhook-token"},
            json={"code": code_err, "status": "out_of_stock", "event_id": "evt-oos-1"},
        ).status_code
        == 200
    )
    pub_err = c.get(f"/api/v1/public/codes/{code_err}").json()
    assert pub_err["fulfillment"]["progress_stage"] == "manual_review"
    assert pub_err["fulfillment"]["action_reason"] is None
    assert pub_err["fulfillment"]["progress_label"] == "客服正在人工核对处理"
    assert pub_err["fulfillment"]["progress_hint"] is None
    assert pub_err["fulfillment"]["buyer_recheck_eligible"] is False

    # 4. FULFILLMENT_TIMEOUT -> manual_review with reassuring timeout label
    code_to = _issue_exclusive(c)
    assert _redeem_exclusive(c, code_to, "timeoutlabel@gmail.com").status_code == 200
    over_24h = (datetime.now(timezone.utc).astimezone() - timedelta(hours=25)).isoformat(timespec="seconds")
    with app.state.ledger.transaction(immediate=True) as conn:
        conn.execute("UPDATE codes SET submitted_at=? WHERE code=?", (over_24h, code_to))
    app.state.service.poll(code_to)
    pub_to = c.get(f"/api/v1/public/codes/{code_to}").json()
    assert pub_to["status"] == "needs_manual_review"
    assert pub_to["fulfillment"]["progress_stage"] == "manual_review"
    assert pub_to["fulfillment"]["progress_label"] == "排队超时，已转人工加急处理"
    assert pub_to["fulfillment"]["progress_hint"] is None
    assert pub_to["fulfillment"]["buyer_recheck_eligible"] is False


def test_buyer_self_recheck_guardrails_and_smtp_rollback(tmp_path):
    settings = _make_settings(tmp_path)
    imap = DryRunImapMailClient(configured=True)
    app = create_app(settings=settings, canboso=DryRunCanboso(), channel=DryRun16688(), imap_client=imap)
    c = TestClient(app)

    code = _issue_exclusive(c)
    assert _redeem_exclusive(c, code, "recheck.buyer@gmail.com").status_code == 200
    assert len(app.state.mailer.sent) == 1

    # Cannot recheck while waiting_fulfillment
    r_wait = c.post(f"/api/v1/public/codes/{code}/recheck", json={"confirmed": True})
    assert r_wait.status_code == 409
    assert r_wait.json()["error_code"] == "RECHECK_NOT_AVAILABLE"

    # Transition to DOT_PAYMENT_PROFILE_OPEN with an existing upstream_order_code
    assert (
        c.post(
            "/api/v1/webhooks/dot",
            headers={"X-Dot-Token": "test-dot-webhook-token"},
            json={
                "code": code,
                "status": "payment_profile_open",
                "upstream_order_code": "ORD-RECHECK-99",
                "event_id": "evt-rc-fail-1",
            },
        ).status_code
        == 200
    )

    # Guardrail 1: confirmed=False rejected
    r_unconf = c.post(f"/api/v1/public/codes/{code}/recheck", json={"confirmed": False})
    assert r_unconf.status_code == 400
    assert r_unconf.json()["error_code"] == "RECHECK_CONFIRM_REQUIRED"

    # Guardrail 2: SMTP failure rolls back state WITHOUT consuming buyer_recheck_count
    orig_send = app.state.mailer.send

    def _boom_send(*args, **kwargs):
        raise RuntimeError("smtp down")

    app.state.mailer.send = _boom_send
    try:
        r_fail_send = c.post(
            f"/api/v1/public/codes/{code}/recheck",
            json={"confirmed": True, "note": "已关闭美国区付款资料"},
        )
    finally:
        app.state.mailer.send = orig_send

    assert r_fail_send.status_code == 503
    assert r_fail_send.json()["error_code"] == "SERVICE_TEMPORARILY_UNAVAILABLE"
    after_fail_pub = c.get(f"/api/v1/public/codes/{code}").json()
    assert after_fail_pub["status"] == "needs_manual_review"
    assert after_fail_pub["fulfillment"]["buyer_recheck_eligible"] is True
    assert after_fail_pub["fulfillment"]["buyer_recheck_remaining"] == 2

    # 1st valid recheck succeeds, sends ACTION: RECHECK_ONLY + EXISTING_UPSTREAM_ORDER_CODE
    r_rc1 = c.post(
        f"/api/v1/public/codes/{code}/recheck",
        json={"confirmed": True, "note": "已关闭美国区付款资料"},
    )
    assert r_rc1.status_code == 200, r_rc1.text
    body_rc1 = r_rc1.json()
    assert body_rc1["status"] == "waiting_fulfillment"
    assert body_rc1["fulfillment"]["progress_stage"] == "processing"
    assert body_rc1["fulfillment"]["buyer_recheck_remaining"] == 1

    recheck_mail = app.state.mailer.sent[-1]
    assert recheck_mail["headers"].get("X-Plan2-Dot-Action") == "RECHECK_ONLY"
    assert "ACTION: RECHECK_ONLY" in recheck_mail["body"]
    assert "PREVIOUS_ERROR_CODE: DOT_PAYMENT_PROFILE_OPEN" in recheck_mail["body"]
    assert "EXISTING_UPSTREAM_ORDER_CODE: ORD-RECHECK-99" in recheck_mail["body"]
    assert "RECHECK_NOTE: 已关闭美国区付款资料" in recheck_mail["body"]

    detail_rc1 = c.get(f"/api/v1/admin/codes/{code}", headers=ADMIN).json()
    assert detail_rc1["dot_fulfillment"]["stage"] == "rechecking"
    assert detail_rc1["dot_fulfillment"]["buyer_recheck_count"] == 1
    assert detail_rc1["dot_fulfillment"]["last_buyer_recheck_at"] is not None

    # Fail again immediately -> within 10-minute cooldown (429 with retry_after_seconds)
    assert (
        c.post(
            "/api/v1/webhooks/dot",
            headers={"X-Dot-Token": "test-dot-webhook-token"},
            json={"code": code, "status": "invite_missing", "event_id": "evt-rc-fail-2"},
        ).status_code
        == 200
    )
    pub_cd = c.get(f"/api/v1/public/codes/{code}").json()
    assert pub_cd["fulfillment"]["buyer_recheck_eligible"] is False
    assert pub_cd["fulfillment"]["buyer_recheck_remaining"] == 1
    assert pub_cd["fulfillment"]["buyer_recheck_cooldown_seconds"] > 0

    r_cd = c.post(f"/api/v1/public/codes/{code}/recheck", json={"confirmed": True})
    assert r_cd.status_code == 429
    assert r_cd.json()["error_code"] == "RECHECK_COOLDOWN"
    assert r_cd.json()["retry_after_seconds"] > 0

    # Backdate last_buyer_recheck_at > 10 minutes -> 2nd recheck succeeds
    old_ts = (datetime.now(timezone.utc).astimezone() - timedelta(minutes=11)).isoformat(timespec="seconds")
    row = app.state.ledger.get_code(code)
    dot_json = json.loads(row["dot_fulfillment_json"])
    dot_json["last_buyer_recheck_at"] = old_ts
    with app.state.ledger.transaction(immediate=True) as conn:
        conn.execute("UPDATE codes SET dot_fulfillment_json=? WHERE code=?", (json.dumps(dot_json, ensure_ascii=False), code))

    r_rc2 = c.post(f"/api/v1/public/codes/{code}/recheck", json={"confirmed": True})
    assert r_rc2.status_code == 200, r_rc2.text
    assert r_rc2.json()["fulfillment"]["buyer_recheck_remaining"] == 0

    # Fail a 3rd time -> limit reached (409 RECHECK_LIMIT_REACHED)
    assert (
        c.post(
            "/api/v1/webhooks/dot",
            headers={"X-Dot-Token": "test-dot-webhook-token"},
            json={"code": code, "status": "payment_profile_open", "event_id": "evt-rc-fail-3"},
        ).status_code
        == 200
    )
    r_lim = c.post(f"/api/v1/public/codes/{code}/recheck", json={"confirmed": True})
    assert r_lim.status_code == 409
    assert r_lim.json()["error_code"] == "RECHECK_LIMIT_REACHED"


def test_admin_safety_cutover_conflict_reset_timeouts_and_refresh_recovery(tmp_path):
    # 1. Settings cutover validation (DOT_CONFIG_INCOMPLETE)
    settings = _make_settings(
        tmp_path / "cutover",
        exclusive_admin_fulfillment_provider="canboso",
        dot_trigger_email="",
        dot_imap_enabled=False,
    )
    canboso = DryRunCanboso()
    imap = DryRunImapMailClient(configured=True)
    app = create_app(settings=settings, canboso=canboso, channel=DryRun16688(), imap_client=imap)
    c = TestClient(app)

    # Empty trigger_email blocked when switching to dot_email
    r_inc1 = c.patch(
        "/api/v1/admin/settings/exclusive",
        headers=ADMIN,
        json={"exclusive_admin_fulfillment_provider": "dot_email"},
    )
    assert r_inc1.status_code == 400
    assert r_inc1.json()["error_code"] == "DOT_CONFIG_INCOMPLETE"

    # trigger == invite blocked
    r_inc2 = c.patch(
        "/api/v1/admin/settings/exclusive",
        headers=ADMIN,
        json={
            "exclusive_admin_fulfillment_provider": "dot_email",
            "exclusive_admin_invite_email": "same@example.com",
            "dot_trigger_email": "same@example.com",
        },
    )
    assert r_inc2.status_code == 400
    assert r_inc2.json()["error_code"] == "DOT_CONFIG_INCOMPLETE"

    # trigger == smtp sender blocked
    r_inc3 = c.patch(
        "/api/v1/admin/settings/exclusive",
        headers=ADMIN,
        json={
            "exclusive_admin_fulfillment_provider": "dot_email",
            "exclusive_admin_invite_email": "store-ultra@example.com",
            "dot_trigger_email": "sender@example.com",
        },
    )
    assert r_inc3.status_code == 400
    assert r_inc3.json()["error_code"] == "DOT_CONFIG_INCOMPLETE"

    # 2. Canboso order with active upstream_order_code cannot be Dot-dispatched (DOT_CONFLICT_EXISTING_UPSTREAM)
    cb_code = _issue_exclusive(c)
    assert _redeem_exclusive(c, cb_code, "canboso.order@gmail.com").status_code == 200
    assert app.state.ledger.get_code(cb_code)["upstream_order_code"]

    # Now enable valid dot_email settings (with IMAP disabled to test pure-webhook timeout sweep too!)
    assert (
        c.patch(
            "/api/v1/admin/settings/exclusive",
            headers=ADMIN,
            json={
                "exclusive_admin_fulfillment_provider": "dot_email",
                "exclusive_admin_invite_email": "store-ultra@example.com",
                "dot_trigger_email": "dot-bot@example.com",
                "dot_imap_enabled": False,
                "dot_reply_timeout_minutes": 15,
            },
        ).status_code
        == 200
    )
    r_conflict = c.post(
        f"/api/v1/admin/codes/{cb_code}/dot-dispatch",
        headers=ADMIN,
        json={"force": True},
    )
    assert r_conflict.status_code == 409
    assert r_conflict.json()["error_code"] == "DOT_CONFLICT_EXISTING_UPSTREAM"

    # 3. Pure-webhook mode (dot_imap_enabled=False) STILL runs 20-min reply timeout sweep + 2nd dispatch timeout
    dot_code = _issue_exclusive(c)
    assert _redeem_exclusive(c, dot_code, "pure.webhook@gmail.com").status_code == 200
    stale_ts = (datetime.now(timezone.utc).astimezone() - timedelta(minutes=25)).isoformat(timespec="seconds")
    row = app.state.ledger.get_code(dot_code)
    ds = json.loads(row["dot_fulfillment_json"])
    ds["dispatched_at"] = stale_ts
    ds["last_dispatched_at"] = stale_ts
    with app.state.ledger.transaction(immediate=True) as conn:
        conn.execute("UPDATE codes SET dot_fulfillment_json=? WHERE code=?", (json.dumps(ds, ensure_ascii=False), dot_code))

    sweep_1 = asyncio.run(app.state.run_dot_reply_sweep())
    assert sweep_1["synced"] is False
    assert dot_code in sweep_1["timeout_alerted"]
    list_item = next(item for item in c.get("/api/v1/admin/codes", headers=ADMIN).json()["items"] if item["code"] == dot_code)
    assert list_item["dot_timeout_alerted_at"] is not None

    # Receive reply #1 (binding upstream_order_code), then force admin re-dispatch -> RECHECK_ONLY + 2nd timeout alert
    assert (
        c.post(
            "/api/v1/webhooks/dot",
            headers={"X-Dot-Token": "test-dot-webhook-token"},
            json={
                "code": dot_code,
                "status": "payment_profile_open",
                "upstream_order_code": "ORD-SEQ2-88",
                "event_id": "evt-seq2-1",
            },
        ).status_code
        == 200
    )
    r_redispatch = c.post(f"/api/v1/admin/codes/{dot_code}/dot-dispatch", headers=ADMIN, json={"force": True})
    assert r_redispatch.status_code == 200, r_redispatch.text
    assert r_redispatch.json()["dot_fulfillment"]["stage"] == "rechecking"
    assert "ACTION: RECHECK_ONLY" in app.state.mailer.sent[-1]["body"]
    assert "EXISTING_UPSTREAM_ORDER_CODE: ORD-SEQ2-88" in app.state.mailer.sent[-1]["body"]

    # Backdate 2nd dispatch -> timeout alert fires again for seq 2 even though upstream_order_code exists!
    row2 = app.state.ledger.get_code(dot_code)
    ds2 = json.loads(row2["dot_fulfillment_json"])
    ds2["last_dispatched_at"] = stale_ts
    with app.state.ledger.transaction(immediate=True) as conn:
        conn.execute("UPDATE codes SET dot_fulfillment_json=? WHERE code=?", (json.dumps(ds2, ensure_ascii=False), dot_code))
    sweep_2 = asyncio.run(app.state.run_dot_reply_sweep())
    assert dot_code in sweep_2["timeout_alerted"]

    # 4. Zero-cost Dot failure is resettable to unused, while paid Dot failure is NOT resettable
    zero_code = _issue_exclusive(c)
    assert _redeem_exclusive(c, zero_code, "zerocost@gmail.com").status_code == 200
    assert (
        c.post(
            "/api/v1/webhooks/dot",
            headers={"X-Dot-Token": "test-dot-webhook-token"},
            json={"code": zero_code, "status": "out_of_stock", "event_id": "evt-zero-oos"},
        ).status_code
        == 200
    )
    zero_detail = c.get(f"/api/v1/admin/codes/{zero_code}", headers=ADMIN).json()
    assert zero_detail["can_reset_unused"] is True
    r_reset_ok = c.post(
        f"/api/v1/admin/codes/{zero_code}/reset-unused",
        headers=ADMIN,
        json={"reason": "零成本缺货重置"},
    )
    assert r_reset_ok.status_code == 200, r_reset_ok.text
    assert app.state.ledger.get_code(zero_code)["status"] == "unused"
    assert app.state.ledger.get_code(zero_code)["dot_fulfillment_json"] is None

    paid_code = _issue_exclusive(c)
    assert _redeem_exclusive(c, paid_code, "paidcost@gmail.com").status_code == 200
    assert (
        c.post(
            "/api/v1/webhooks/dot",
            headers={"X-Dot-Token": "test-dot-webhook-token"},
            json={
                "code": paid_code,
                "status": "payment_profile_open",
                "upstream_order_code": "ORD-PAID-77",
                "cost_usd": 65.0,
                "event_id": "evt-paid-fail",
            },
        ).status_code
        == 200
    )
    paid_detail = c.get(f"/api/v1/admin/codes/{paid_code}", headers=ADMIN).json()
    assert paid_detail["can_reset_unused"] is False
    r_reset_block = c.post(
        f"/api/v1/admin/codes/{paid_code}/reset-unused",
        headers=ADMIN,
        json={"reason": "不应允许重置"},
    )
    assert r_reset_block.status_code == 409

    # 5. IMAP test_matched separated from ignored + public_refresh recent needs_manual_review recovery + cooldown
    assert (
        c.patch(
            "/api/v1/admin/settings/exclusive",
            headers=ADMIN,
            json={"dot_imap_enabled": True},
        ).status_code
        == 200
    )
    imap.push_reply(
        from_header="Dot Bot <dot-bot@example.com>",
        subject="Re: [PLAN2-DOT-TEST][PING]",
        in_reply_to="<test-mid@example.com>",
        message_id="<test-reply-1@example.com>",
        body='PLAN2_DOT_RESULT_BEGIN\n{"status": "test_ok", "note": "ok"}\nPLAN2_DOT_RESULT_END',
    )
    sync_test = c.post("/api/v1/admin/dot/sync-replies", headers=ADMIN)
    assert sync_test.status_code == 200
    assert sync_test.json()["test_matched"] == 1
    assert sync_test.json()["ignored"] == 0

    # Waiting order refresh returns non-zero cooldown without touching Canboso
    wait_code = _issue_exclusive(c)
    assert _redeem_exclusive(c, wait_code, "refresh.wait@gmail.com").status_code == 200
    app.state.service._public_dot_sync_at = None
    r_wait_ref = c.post(f"/api/v1/public/codes/{wait_code}/refresh")
    assert r_wait_ref.status_code == 200
    assert r_wait_ref.json()["status"] == "waiting_fulfillment"
    assert r_wait_ref.json()["cooldown_seconds"] >= 15

    # Recent needs_manual_review order recovers to completed on public_refresh via IMAP sync
    app.state.service._public_dot_sync_at = None
    imap.push_reply(
        from_header="Dot Bot <dot-bot@example.com>",
        subject=f"Re: [PLAN2-DOT][{paid_code}]",
        in_reply_to=None,
        message_id="<recover-paid-1@example.com>",
        body=(
            "PLAN2_DOT_RESULT_BEGIN\n"
            f'{{"code": "{paid_code}", "status": "completed", "upstream_order_code": "ORD-PAID-77", "event_id": "evt-recover-paid"}}\n'
            "PLAN2_DOT_RESULT_END"
        ),
    )
    r_mr_ref = c.post(f"/api/v1/public/codes/{paid_code}/refresh")
    assert r_mr_ref.status_code == 200, r_mr_ref.text
    assert r_mr_ref.json()["status"] == "completed"
    assert r_mr_ref.json()["cooldown_seconds"] == 0


def test_p0_1_dot_update_blocks_canboso_hijack_and_silent_upstream_overwrite(tmp_path):
    settings = _make_settings(tmp_path, exclusive_admin_fulfillment_provider="canboso")
    canboso = DryRunCanboso()
    imap = DryRunImapMailClient(configured=True)
    app = create_app(settings=settings, canboso=canboso, channel=DryRun16688(), imap_client=imap)
    c = TestClient(app)

    # 1. Existing Canboso exclusive order rejects Dot webhook and admin dot-update with 409
    canboso_code = _issue_exclusive(c)
    r_redeem = _redeem_exclusive(c, canboso_code, "canboso.owner@gmail.com")
    assert r_redeem.status_code == 200, r_redeem.text
    before_row = app.state.ledger.get_code(canboso_code)
    assert before_row["status"] == "waiting_fulfillment"
    assert before_row["upstream_order_code"]
    assert before_row["dot_fulfillment_json"] is None

    r_wh_hijack = c.post(
        "/api/v1/webhooks/dot",
        headers={"X-Dot-Token": "test-dot-webhook-token"},
        json={
            "code": canboso_code,
            "status": "completed",
            "upstream_order_code": "ORD-DOT-HIJACK",
            "event_id": "evt-hijack-wh",
        },
    )
    assert r_wh_hijack.status_code == 409, r_wh_hijack.text
    assert r_wh_hijack.json()["error_code"] == "DOT_CONFLICT_EXISTING_UPSTREAM"

    r_admin_hijack = c.post(
        f"/api/v1/admin/codes/{canboso_code}/dot-update",
        headers=ADMIN,
        json={"status": "completed", "upstream_order_code": "ORD-DOT-HIJACK", "poll_now": False},
    )
    assert r_admin_hijack.status_code == 409, r_admin_hijack.text
    assert r_admin_hijack.json()["error_code"] == "DOT_CONFLICT_EXISTING_UPSTREAM"

    after_row = app.state.ledger.get_code(canboso_code)
    assert after_row["status"] == "waiting_fulfillment"
    assert after_row["upstream_order_code"] == before_row["upstream_order_code"]
    assert after_row["dot_fulfillment_json"] is None

    # Non-Dot row with only cost_usd/upstream_status (no upstream_order_code) is also guarded
    partial_code = _issue_exclusive(c)
    with app.state.ledger.transaction(immediate=True) as conn:
        conn.execute(
            "UPDATE codes SET status='needs_manual_review', buyer_email='partial@gmail.com', upstream_status='pending', cost_usd=49.5 WHERE code=?",
            (partial_code,),
        )
    r_partial = c.post(
        "/api/v1/webhooks/dot",
        headers={"X-Dot-Token": "test-dot-webhook-token"},
        json={"code": partial_code, "status": "ordered", "event_id": "evt-partial-hijack"},
    )
    assert r_partial.status_code == 409, r_partial.text
    assert r_partial.json()["error_code"] == "DOT_CONFLICT_EXISTING_UPSTREAM"

    # 2. Bound Dot order blocks non-admin silent upstream_order_code overwrite (webhook & IMAP)
    assert (
        c.patch(
            "/api/v1/admin/settings/exclusive",
            headers=ADMIN,
            json={"exclusive_admin_fulfillment_provider": "dot_email", "dot_imap_enabled": True},
        ).status_code
        == 200
    )
    dot_code = _issue_exclusive(c)
    assert _redeem_exclusive(c, dot_code, "dot.bound@gmail.com").status_code == 200
    r_bind = c.post(
        "/api/v1/webhooks/dot",
        headers={"X-Dot-Token": "test-dot-webhook-token"},
        json={
            "code": dot_code,
            "status": "ordered",
            "upstream_order_code": "ORD-DOT-ORIG-1",
            "event_id": "evt-bind-orig",
        },
    )
    assert r_bind.status_code == 200, r_bind.text
    assert app.state.ledger.get_code(dot_code)["upstream_order_code"] == "ORD-DOT-ORIG-1"

    r_overwrite_wh = c.post(
        "/api/v1/webhooks/dot",
        headers={"X-Dot-Token": "test-dot-webhook-token"},
        json={
            "code": dot_code,
            "status": "pm_sent",
            "upstream_order_code": "ORD-DOT-DIFFERENT-2",
            "event_id": "evt-overwrite-wh",
        },
    )
    assert r_overwrite_wh.status_code == 409, r_overwrite_wh.text
    assert r_overwrite_wh.json()["error_code"] == "DOT_CONFLICT_EXISTING_UPSTREAM"
    assert app.state.ledger.get_code(dot_code)["upstream_order_code"] == "ORD-DOT-ORIG-1"

    imap.push_reply(
        from_header="Dot Bot <dot-bot@example.com>",
        subject=f"Re: [PLAN2-DOT][{dot_code}]",
        in_reply_to=None,
        message_id="<overwrite-imap-1@example.com>",
        body=(
            "PLAN2_DOT_RESULT_BEGIN\n"
            f'{{"code": "{dot_code}", "status": "pm_sent", "upstream_order_code": "ORD-DOT-DIFFERENT-3", "event_id": "evt-overwrite-imap"}}\n'
            "PLAN2_DOT_RESULT_END"
        ),
    )
    sync_res = c.post("/api/v1/admin/dot/sync-replies", headers=ADMIN)
    assert sync_res.status_code == 200, sync_res.text
    sync_body = sync_res.json()
    assert sync_body["ignored"] >= 1
    assert any("DOT_CONFLICT_EXISTING_UPSTREAM" in err for err in sync_body["errors"])
    assert app.state.ledger.get_code(dot_code)["upstream_order_code"] == "ORD-DOT-ORIG-1"

    # Same upstream_order_code via webhook succeeds, and admin dot-update can intentionally correct it
    r_same = c.post(
        "/api/v1/webhooks/dot",
        headers={"X-Dot-Token": "test-dot-webhook-token"},
        json={
            "code": dot_code,
            "status": "pm_sent",
            "upstream_order_code": "ORD-DOT-ORIG-1",
            "event_id": "evt-same-upstream",
        },
    )
    assert r_same.status_code == 200, r_same.text
    r_admin_fix = c.post(
        f"/api/v1/admin/codes/{dot_code}/dot-update",
        headers=ADMIN,
        json={"status": "pm_sent", "upstream_order_code": "ORD-DOT-ADMIN-FIX", "poll_now": False},
    )
    assert r_admin_fix.status_code == 200, r_admin_fix.text
    assert app.state.ledger.get_code(dot_code)["upstream_order_code"] == "ORD-DOT-ADMIN-FIX"


def test_p0_2_ordered_stage_irreversible_lock_blocks_reset_unused(tmp_path):
    settings = _make_settings(tmp_path)
    app = create_app(
        settings=settings,
        canboso=DryRunCanboso(),
        channel=DryRun16688(),
        imap_client=DryRunImapMailClient(configured=True),
    )
    c = TestClient(app)

    code = _issue_exclusive(c)
    assert _redeem_exclusive(c, code, "ordered.lock@gmail.com").status_code == 200

    # ordered without upstream_order_code or cost_usd still locks irreversibly
    r_ord = c.post(
        "/api/v1/webhooks/dot",
        headers={"X-Dot-Token": "test-dot-webhook-token"},
        json={"code": code, "status": "ordered", "event_id": "evt-ordered-only"},
    )
    assert r_ord.status_code == 200, r_ord.text
    assert r_ord.json()["dot_stage"] == "ordered"

    row = app.state.ledger.get_code(code)
    assert row["upstream_order_code"] is None
    assert row["cost_usd"] is None
    state = json.loads(row["dot_fulfillment_json"])
    assert state["stage"] == "ordered"
    assert state["ordered_seen"] is True

    audits = c.get(f"/api/v1/admin/codes/{code}", headers=ADMIN).json()["audit_events"]
    assert any(ev["reason"] == "dot_reply_ordered" for ev in audits)

    pub = c.get(f"/api/v1/public/codes/{code}").json()
    assert pub["fulfillment"]["progress_stage"] == "processing"
    assert "开通" in (pub["fulfillment"]["progress_label"] or "")
    _assert_no_public_leak(pub)

    # Subsequent zero-cost failure replies cannot clear ordered_seen or allow reset-unused
    for idx, fail_status in enumerate(("low_balance", "payment_profile_open", "out_of_stock"), start=1):
        r_fail = c.post(
            "/api/v1/webhooks/dot",
            headers={"X-Dot-Token": "test-dot-webhook-token"},
            json={"code": code, "status": fail_status, "event_id": f"evt-after-ordered-{idx}"},
        )
        assert r_fail.status_code == 200, r_fail.text
        row_after = app.state.ledger.get_code(code)
        assert row_after["status"] == "needs_manual_review"
        state_after = json.loads(row_after["dot_fulfillment_json"])
        assert state_after["ordered_seen"] is True

        detail = c.get(f"/api/v1/admin/codes/{code}", headers=ADMIN).json()
        assert detail["can_reset_unused"] is False
        r_reset = c.post(
            f"/api/v1/admin/codes/{code}/reset-unused",
            headers=ADMIN,
            json={"reason": f"不应重置-{fail_status}"},
        )
        assert r_reset.status_code == 409, r_reset.text

    # Defense-in-depth: even if ordered_seen were cleared from JSON, dot_reply_ordered audit still blocks reset
    stripped_state = json.loads(app.state.ledger.get_code(code)["dot_fulfillment_json"])
    stripped_state["ordered_seen"] = False
    with app.state.ledger.transaction(immediate=True) as conn:
        conn.execute(
            "UPDATE codes SET dot_fulfillment_json=? WHERE code=?",
            (json.dumps(stripped_state, ensure_ascii=False), code),
        )
    assert c.get(f"/api/v1/admin/codes/{code}", headers=ADMIN).json()["can_reset_unused"] is False
    assert c.post(f"/api/v1/admin/codes/{code}/reset-unused", headers=ADMIN, json={"reason": "审计防线"}).status_code == 409


def test_p0_3_pre_smtp_placeholder_initial_failure_crash_recovery_and_recheck_rollback(tmp_path):
    settings = _make_settings(tmp_path)
    canboso = DryRunCanboso()
    app = create_app(
        settings=settings,
        canboso=canboso,
        channel=DryRun16688(),
        imap_client=DryRunImapMailClient(configured=True),
    )
    c = TestClient(app)
    orig_send = app.state.mailer.send

    # 1. Verify pre-SMTP placeholder persistence before send() and safe handling of initial SMTP sync error
    code_fail = _issue_exclusive(c)
    observed_pre_smtp: list[dict] = []

    def _fail_first_send(*args, **kwargs):
        if kwargs.get("to_email") == "dot-bot@example.com":
            row_during = app.state.ledger.get_code(code_fail)
            observed_pre_smtp.append(json.loads(row_during["dot_fulfillment_json"]))
        raise RuntimeError("simulated smtp connection error")

    app.state.mailer.send = _fail_first_send
    try:
        r_first = _redeem_exclusive(c, code_fail, "smtp.fail@gmail.com")
        assert r_first.status_code == 200, r_first.text
    finally:
        app.state.mailer.send = orig_send

    assert len(observed_pre_smtp) == 1
    pre_state = observed_pre_smtp[0]
    assert pre_state["provider"] == "dot_email"
    assert pre_state["stage"] == "dispatching"
    assert pre_state["pending_dispatch_seq"] == 1
    assert pre_state["dispatch_message_id"]
    assert pre_state["dispatching_at"]

    failed_row = app.state.ledger.get_code(code_fail)
    assert failed_row["status"] == "needs_manual_review"
    assert failed_row["last_error_code"] == "DOT_EMAIL_SEND_FAILED"
    failed_state = json.loads(failed_row["dot_fulfillment_json"])
    assert failed_state["provider"] == "dot_email"
    assert failed_state["stage"] == "dispatch_failed"
    assert failed_state["dispatch_count"] == 0
    assert not failed_state.get("dispatch_message_id")
    assert "pending_dispatch_seq" not in failed_state

    # Canboso retry is strictly blocked; admin initial dispatch without force succeeds as ORDER_AND_PM
    r_canboso_retry = c.post(f"/api/v1/admin/codes/{code_fail}/retry", headers=ADMIN, json={"override_price_limit": False})
    assert r_canboso_retry.status_code == 409, r_canboso_retry.text
    assert r_canboso_retry.json()["error_code"] == "RETRY_NOT_AVAILABLE"
    assert canboso.charge_count == 0

    r_admin_first = c.post(f"/api/v1/admin/codes/{code_fail}/dot-dispatch", headers=ADMIN, json={"force": False})
    assert r_admin_first.status_code == 200, r_admin_first.text
    assert r_admin_first.json()["status"] == "waiting_fulfillment"
    assert "ACTION: ORDER_AND_PM" in app.state.mailer.sent[-1]["body"]
    assert "DISPATCH_SEQ: 1" in app.state.mailer.sent[-1]["body"]
    dispatched_state = json.loads(app.state.ledger.get_code(code_fail)["dot_fulfillment_json"])
    assert dispatched_state["stage"] == "dispatched"
    assert dispatched_state["dispatch_count"] == 1

    # 2. Simulated process crash mid-SMTP -> recover_stuck_purchasing keeps placeholder, blocks Canboso & non-force ORDER_AND_PM
    class _SimulatedProcessCrash(BaseException):
        pass

    code_crash = _issue_exclusive(c)

    def _crash_mid_smtp(*args, **kwargs):
        raise _SimulatedProcessCrash("process killed mid-SMTP")

    app.state.mailer.send = _crash_mid_smtp
    try:
        with pytest.raises(_SimulatedProcessCrash):
            app.state.service.redeem(code_crash, "smtp.crash@gmail.com", "smtp.crash@gmail.com", True)
    finally:
        app.state.mailer.send = orig_send

    crashed_row = app.state.ledger.get_code(code_crash)
    assert crashed_row["status"] == "purchasing"
    crashed_state = json.loads(crashed_row["dot_fulfillment_json"])
    assert crashed_state["provider"] == "dot_email"
    assert crashed_state["stage"] == "dispatching"
    assert crashed_state["pending_dispatch_seq"] == 1
    crashed_mid = crashed_state["dispatch_message_id"]
    assert crashed_mid

    stale_ts = (datetime.now(timezone.utc).astimezone() - timedelta(minutes=10)).isoformat(timespec="seconds")
    with app.state.ledger.transaction(immediate=True) as conn:
        conn.execute("UPDATE codes SET updated_at=? WHERE code=?", (stale_ts, code_crash))

    recovered = app.state.service.recover_stuck_purchasing()
    assert code_crash in recovered
    rec_row = app.state.ledger.get_code(code_crash)
    assert rec_row["status"] == "needs_manual_review"
    assert rec_row["last_error_code"] == "PURCHASING_STUCK_RECOVERY"
    rec_state = json.loads(rec_row["dot_fulfillment_json"])
    assert rec_state["provider"] == "dot_email"
    assert rec_state["stage"] == "dispatching"
    assert rec_state["dispatch_message_id"] == crashed_mid

    # Canboso retry and reset-unused are both blocked
    r_crash_retry = c.post(f"/api/v1/admin/codes/{code_crash}/retry", headers=ADMIN, json={"override_price_limit": False})
    assert r_crash_retry.status_code == 409
    assert r_crash_retry.json()["error_code"] == "RETRY_NOT_AVAILABLE"
    assert canboso.charge_count == 0
    assert c.get(f"/api/v1/admin/codes/{code_crash}", headers=ADMIN).json()["can_reset_unused"] is False
    assert c.post(f"/api/v1/admin/codes/{code_crash}/reset-unused", headers=ADMIN, json={"reason": "crash"}).status_code == 409

    # admin_dot_dispatch(force=False) returns 409 DOT_ALREADY_DISPATCHED; force=True sends RECHECK_ONLY (#2)
    r_no_force = c.post(f"/api/v1/admin/codes/{code_crash}/dot-dispatch", headers=ADMIN, json={"force": False})
    assert r_no_force.status_code == 409, r_no_force.text
    assert r_no_force.json()["error_code"] == "DOT_ALREADY_DISPATCHED"

    r_force = c.post(f"/api/v1/admin/codes/{code_crash}/dot-dispatch", headers=ADMIN, json={"force": True})
    assert r_force.status_code == 200, r_force.text
    recheck_mail = app.state.mailer.sent[-1]
    assert "ACTION: RECHECK_ONLY" in recheck_mail["body"]
    assert "ACTION: ORDER_AND_PM" not in recheck_mail["body"]
    assert "DISPATCH_SEQ: 2" in recheck_mail["body"]
    final_crash_state = json.loads(app.state.ledger.get_code(code_crash)["dot_fulfillment_json"])
    assert final_crash_state["stage"] == "rechecking"
    assert final_crash_state["dispatch_count"] == 2
    assert "pending_dispatch_seq" not in final_crash_state
    assert crashed_mid in final_crash_state["dispatch_message_ids"]

    # 3. Buyer recheck SMTP failure rolls back state and preserves buyer_recheck_count
    code_rb = _issue_exclusive(c)
    assert _redeem_exclusive(c, code_rb, "recheck.rollback@gmail.com").status_code == 200
    assert (
        c.post(
            "/api/v1/webhooks/dot",
            headers={"X-Dot-Token": "test-dot-webhook-token"},
            json={"code": code_rb, "status": "payment_profile_open", "event_id": "evt-rb-pp"},
        ).status_code
        == 200
    )

    def _fail_recheck_send(*args, **kwargs):
        raise RuntimeError("recheck smtp down")

    app.state.mailer.send = _fail_recheck_send
    try:
        r_rb = c.post(f"/api/v1/public/codes/{code_rb}/recheck", json={"confirmed": True, "note": "已关闭"})
        assert r_rb.status_code == 503, r_rb.text
    finally:
        app.state.mailer.send = orig_send

    rb_row = app.state.ledger.get_code(code_rb)
    assert rb_row["status"] == "needs_manual_review"
    assert rb_row["last_error_code"] == "DOT_PAYMENT_PROFILE_OPEN"
    rb_state = json.loads(rb_row["dot_fulfillment_json"])
    assert int(rb_state.get("buyer_recheck_count") or 0) == 0


def test_p1_1_sanitize_buyer_hint_blocks_urls_prices_contacts_and_internal_fields():
    fallback = "请按页面提示核对后重试"
    blocked_samples = [
        "请点击 https://evil.example/pay 完成认证",
        "请打开 http://phish.test 登录验证",
        "访问 www.example-phish.com 查看",
        "采购成本 $49.38 超过阈值",
        "采购成本 ＄65.00",
        "请补差价 49.38 USD",
        "请转账 50 usdt 到指定地址",
        "请联系 QQ 协助处理",
        "请加 QQ123456 处理",
        "请加 wechat 客服",
        "请加 wx8888 核验",
        "请联系微信客服处理",
        "处理端暂时忙碌，请稍候",
        "请检查 upstream_order_code 绑定情况",
        "通道 dot_email 已提交",
        "消息已发给 dot_trigger",
    ]
    for sample in blocked_samples:
        assert sanitize_buyer_hint(sample, fallback=fallback) == fallback, f"Should have blocked: {sample!r}"

    allowed_samples = [
        "检测到您的 Google 付款资料尚未关闭，请按图示仅关闭付款资料后点击重新核对",
        "暂未检测到家庭组邀请，请打开家庭组页面发送邀请后点击重新核对",
        "请核对账号与家庭组状态，完成后点击重新核验",
    ]
    for sample in allowed_samples:
        assert sanitize_buyer_hint(sample, fallback=fallback) == sample


def test_p1_2_dot_update_monotonic_stage_protection(tmp_path):
    settings = _make_settings(tmp_path)
    app = create_app(
        settings=settings,
        canboso=DryRunCanboso(),
        channel=DryRun16688(),
        imap_client=DryRunImapMailClient(configured=True),
    )
    c = TestClient(app)

    # A. pm_sent must not regress on late accepted/processing/ordered (but can backfill missing upstream_order_code and advance to completed)
    code_pm = _issue_exclusive(c)
    assert _redeem_exclusive(c, code_pm, "mono.pm@gmail.com").status_code == 200
    assert (
        c.post(
            "/api/v1/webhooks/dot",
            headers={"X-Dot-Token": "test-dot-webhook-token"},
            json={"code": code_pm, "status": "pm_sent", "event_id": "evt-pm-1"},
        ).status_code
        == 200
    )
    for idx, stale_status in enumerate(("accepted", "processing", "ordered"), start=1):
        payload = {"code": code_pm, "status": stale_status, "event_id": f"evt-pm-stale-{idx}"}
        if stale_status == "ordered":
            payload["upstream_order_code"] = "ORD-BACKFILL-PM"
        r_stale = c.post("/api/v1/webhooks/dot", headers={"X-Dot-Token": "test-dot-webhook-token"}, json=payload)
        assert r_stale.status_code == 200, r_stale.text
        assert r_stale.json()["dot_stage"] == "pm_sent"
        assert app.state.ledger.get_code(code_pm)["status"] == "waiting_fulfillment"
    assert app.state.ledger.get_code(code_pm)["upstream_order_code"] == "ORD-BACKFILL-PM"
    r_pm_done = c.post(
        "/api/v1/webhooks/dot",
        headers={"X-Dot-Token": "test-dot-webhook-token"},
        json={"code": code_pm, "status": "completed", "event_id": "evt-pm-done"},
    )
    assert r_pm_done.status_code == 200
    assert app.state.ledger.get_code(code_pm)["status"] == "completed"

    # B. ordered must not regress on late accepted/processing, and can advance to pm_sent
    code_ord = _issue_exclusive(c)
    assert _redeem_exclusive(c, code_ord, "mono.ord@gmail.com").status_code == 200
    assert (
        c.post(
            "/api/v1/webhooks/dot",
            headers={"X-Dot-Token": "test-dot-webhook-token"},
            json={"code": code_ord, "status": "ordered", "event_id": "evt-ord-1"},
        ).status_code
        == 200
    )
    for idx, stale_status in enumerate(("accepted", "processing"), start=1):
        r_stale = c.post(
            "/api/v1/webhooks/dot",
            headers={"X-Dot-Token": "test-dot-webhook-token"},
            json={"code": code_ord, "status": stale_status, "event_id": f"evt-ord-stale-{idx}"},
        )
        assert r_stale.status_code == 200
        assert r_stale.json()["dot_stage"] == "ordered"
    r_ord_pm = c.post(
        "/api/v1/webhooks/dot",
        headers={"X-Dot-Token": "test-dot-webhook-token"},
        json={"code": code_ord, "status": "pm_sent", "event_id": "evt-ord-to-pm"},
    )
    assert r_ord_pm.status_code == 200
    assert r_ord_pm.json()["dot_stage"] == "pm_sent"

    # C. needs_manual_review (action_required / failed, not rechecking) blocks late accepted/processing, allows ordered/pm_sent/completed
    code_act = _issue_exclusive(c)
    assert _redeem_exclusive(c, code_act, "mono.action@gmail.com").status_code == 200
    assert (
        c.post(
            "/api/v1/webhooks/dot",
            headers={"X-Dot-Token": "test-dot-webhook-token"},
            json={"code": code_act, "status": "payment_profile_open", "event_id": "evt-act-1"},
        ).status_code
        == 200
    )
    for idx, stale_status in enumerate(("accepted", "processing"), start=1):
        r_stale = c.post(
            "/api/v1/webhooks/dot",
            headers={"X-Dot-Token": "test-dot-webhook-token"},
            json={"code": code_act, "status": stale_status, "event_id": f"evt-act-stale-{idx}"},
        )
        assert r_stale.status_code == 200
        row_act = app.state.ledger.get_code(code_act)
        assert row_act["status"] == "needs_manual_review"
        assert row_act["last_error_code"] == "DOT_PAYMENT_PROFILE_OPEN"
        assert json.loads(row_act["dot_fulfillment_json"])["stage"] == "action_required"

    r_act_forward = c.post(
        "/api/v1/webhooks/dot",
        headers={"X-Dot-Token": "test-dot-webhook-token"},
        json={"code": code_act, "status": "ordered", "event_id": "evt-act-ordered"},
    )
    assert r_act_forward.status_code == 200
    assert app.state.ledger.get_code(code_act)["status"] == "waiting_fulfillment"
    assert r_act_forward.json()["dot_stage"] == "ordered"

    code_failed = _issue_exclusive(c)
    assert _redeem_exclusive(c, code_failed, "mono.failed@gmail.com").status_code == 200
    assert (
        c.post(
            "/api/v1/webhooks/dot",
            headers={"X-Dot-Token": "test-dot-webhook-token"},
            json={"code": code_failed, "status": "failed", "event_id": "evt-failed-1"},
        ).status_code
        == 200
    )
    r_failed_stale = c.post(
        "/api/v1/webhooks/dot",
        headers={"X-Dot-Token": "test-dot-webhook-token"},
        json={"code": code_failed, "status": "processing", "event_id": "evt-failed-stale"},
    )
    assert r_failed_stale.status_code == 200
    assert app.state.ledger.get_code(code_failed)["status"] == "needs_manual_review"
    assert json.loads(app.state.ledger.get_code(code_failed)["dot_fulfillment_json"])["stage"] == "failed"
    r_failed_pm = c.post(
        "/api/v1/webhooks/dot",
        headers={"X-Dot-Token": "test-dot-webhook-token"},
        json={"code": code_failed, "status": "pm_sent", "event_id": "evt-failed-pm"},
    )
    assert r_failed_pm.status_code == 200
    assert app.state.ledger.get_code(code_failed)["status"] == "waiting_fulfillment"
    assert r_failed_pm.json()["dot_stage"] == "pm_sent"


def test_p1_3_public_refresh_dot_low_balance_runs_imap_instead_of_canboso(tmp_path):
    settings = _make_settings(
        tmp_path,
        low_balance_auto_recovery_enabled=True,
        dot_imap_enabled=True,
    )
    canboso = DryRunCanboso()
    imap = DryRunImapMailClient(configured=True)
    app = create_app(settings=settings, canboso=canboso, channel=DryRun16688(), imap_client=imap)
    c = TestClient(app)

    code = _issue_exclusive(c)
    assert _redeem_exclusive(c, code, "dot.lowbal@gmail.com").status_code == 200
    assert (
        c.post(
            "/api/v1/webhooks/dot",
            headers={"X-Dot-Token": "test-dot-webhook-token"},
            json={"code": code, "status": "low_balance", "event_id": "evt-dot-lowbal"},
        ).status_code
        == 200
    )
    row = app.state.ledger.get_code(code)
    assert row["status"] == "needs_manual_review"
    assert row["last_error_code"] == "LOW_BALANCE"

    imap.push_reply(
        from_header="Dot Bot <dot-bot@example.com>",
        subject=f"Re: [PLAN2-DOT][{code}]",
        in_reply_to=None,
        message_id="<lowbal-recover-1@example.com>",
        body=(
            "PLAN2_DOT_RESULT_BEGIN\n"
            f'{{"code": "{code}", "status": "completed", "upstream_order_code": "ORD-DOT-RECOVERED", "event_id": "evt-dot-lowbal-ok"}}\n'
            "PLAN2_DOT_RESULT_END"
        ),
    )
    app.state.service._public_dot_sync_at = None
    r_ref = c.post(f"/api/v1/public/codes/{code}/refresh")
    assert r_ref.status_code == 200, r_ref.text
    assert r_ref.json()["status"] == "completed"
    assert canboso.charge_count == 0


def test_p1_4_was_consumed_covers_admin_dot_dispatched(tmp_path):
    settings = _make_settings(tmp_path)
    app = create_app(
        settings=settings,
        canboso=DryRunCanboso(),
        channel=DryRun16688(),
        imap_client=DryRunImapMailClient(configured=True),
    )
    c = TestClient(app)
    code = _issue_exclusive(c)
    ledger = app.state.ledger

    with ledger.connect() as conn:
        assert ledger._was_consumed(conn, code, None) is False

    with ledger.transaction(immediate=True) as conn:
        conn.execute(
            "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
            (code, "needs_manual_review", "waiting_fulfillment", "admin_dot_dispatched", now_iso()),
        )
    with ledger.connect() as conn:
        assert ledger._was_consumed(conn, code, None) is True

    with ledger.transaction(immediate=True) as conn:
        conn.execute(
            "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
            (code, "needs_manual_review", "unused", "admin_reset_unused:zero_cost", now_iso()),
        )
    with ledger.connect() as conn:
        assert ledger._was_consumed(conn, code, None) is False

    with ledger.transaction(immediate=True) as conn:
        conn.execute(
            "INSERT INTO audit_events(code,from_status,to_status,reason,created_at) VALUES(?,?,?,?,?)",
            (code, "needs_manual_review", "waiting_fulfillment", "admin_dot_dispatched", now_iso()),
        )
    with ledger.connect() as conn:
        assert ledger._was_consumed(conn, code, None) is True


def test_p1_5_buyer_recheck_meta_returns_zero_for_disallowed_error_even_with_cooldown(tmp_path):
    settings = _make_settings(tmp_path)
    app = create_app(
        settings=settings,
        canboso=DryRunCanboso(),
        channel=DryRun16688(),
        imap_client=DryRunImapMailClient(configured=True),
    )
    c = TestClient(app)

    code = _issue_exclusive(c)
    assert _redeem_exclusive(c, code, "recheck.meta@gmail.com").status_code == 200
    assert (
        c.post(
            "/api/v1/webhooks/dot",
            headers={"X-Dot-Token": "test-dot-webhook-token"},
            json={"code": code, "status": "payment_profile_open", "event_id": "evt-meta-pp"},
        ).status_code
        == 200
    )
    # Trigger one self-recheck so last_buyer_recheck_at creates an active 600s cooldown
    r_recheck = c.post(f"/api/v1/public/codes/{code}/recheck", json={"confirmed": True, "note": "已关闭"})
    assert r_recheck.status_code == 200, r_recheck.text
    assert r_recheck.json()["fulfillment"]["buyer_recheck_cooldown_seconds"] > 0

    # Transition to need_buyer_action (not in BUYER_RECHECK_ALLOWED_ERRORS)
    r_action = c.post(
        "/api/v1/webhooks/dot",
        headers={"X-Dot-Token": "test-dot-webhook-token"},
        json={"code": code, "status": "need_buyer_action", "event_id": "evt-meta-need-action"},
    )
    assert r_action.status_code == 200, r_action.text

    pub = c.get(f"/api/v1/public/codes/{code}").json()
    assert pub["status"] == "needs_manual_review"
    fulfillment = pub["fulfillment"]
    assert fulfillment["progress_stage"] == "action_required"
    assert fulfillment["action_reason"] == "buyer_action_required"
    assert fulfillment["buyer_recheck_eligible"] is False
    assert fulfillment["buyer_recheck_remaining"] == 0
    assert fulfillment["buyer_recheck_cooldown_seconds"] == 0


def test_unlimited_max_cost_usd_sku_patch_preflight_and_dot_email(tmp_path):
    settings = _make_settings(tmp_path)
    canboso = DryRunCanboso()
    imap = DryRunImapMailClient(configured=True)
    app = create_app(settings=settings, canboso=canboso, channel=DryRun16688(), imap_client=imap)
    c = TestClient(app)

    bad_neg = c.patch(
        "/api/v1/admin/settings/skus/ultra_exclusive_admin",
        headers=ADMIN,
        json={"max_cost_usd": -1},
    )
    assert bad_neg.status_code == 422

    ok_zero = c.patch(
        "/api/v1/admin/settings/skus/ultra_exclusive_admin",
        headers=ADMIN,
        json={"max_cost_usd": 0},
    )
    assert ok_zero.status_code == 200, ok_zero.text
    sku_status = ok_zero.json()
    assert sku_status["max_cost_usd"] == 0.0
    assert sku_status["price_exceeded"] is False

    # Upstream preflight allows arbitrary positive price when max_cost_usd == 0
    sku_row = app.state.ledger.get_sku("ultra_exclusive_admin")
    assert sku_row is not None
    orig_list_products = canboso.list_products
    canboso.list_products = lambda: {
        "products": [
            {
                "productId": sku_row["product_id"],
                "price": {"amount": 199.99},
                "availability": {"available": 5},
            }
        ]
    }
    try:
        canboso.balance = 500.0
        ok, reason, price = app.state.service.upstream_preflight(sku_row)
        assert ok is True and reason == "OK" and price == pytest.approx(199.99)
        status_high = app.state.service.sku_status("ultra_exclusive_admin")
        assert status_high["price_exceeded"] is False
    finally:
        canboso.list_products = orig_list_products

    # Dispatching Dot email emits MAX_COST_USD: UNLIMITED without numeric ceiling text
    code = _issue_exclusive(c)
    r_redeem = _redeem_exclusive(c, code, "unlimited.buyer@gmail.com")
    assert r_redeem.status_code == 200, r_redeem.text
    sent_mail = app.state.mailer.sent[-1]
    assert "MAX_COST_USD: UNLIMITED" in sent_mail["body"]
    assert "且实时售价须 <= MAX_COST_USD" not in sent_mail["body"]
    assert "严禁自动升档" in sent_mail["body"]


def test_parse_kv_or_json_block_handles_gmail_hard_wrapped_json():
    wrapped_crlf = (
        '{"code": "P2-GMAIL01", "status": "pm_sent", '
        '"upstream_order_code": "ORDER-20261216-0001", '
        '"cost_usd": 68.6, "pm_sent": true, '
        '"event_id": "P2-GMAIL01-seq1-pm_sent", '
        '"note": "已在4号平台成功下单，等待管理员发送家庭组邀请，\r\n如买家未收到邮件请核对垃圾箱。"}'
    )
    parsed = _parse_kv_or_json_block(wrapped_crlf)
    assert parsed is not None
    assert parsed["code"] == "P2-GMAIL01"
    assert parsed["status"] == "pm_sent"
    assert parsed["upstream_order_code"] == "ORDER-20261216-0001"
    assert parsed["cost_usd"] == pytest.approx(68.6)
    assert parsed["pm_sent"] is True
    assert parsed["event_id"] == "P2-GMAIL01-seq1-pm_sent"
    assert "已在4号平台成功下单" in parsed["note"]
    assert "核对垃圾箱" in parsed["note"]

    wrapped_with_surrounding_text = (
        "回执如下：\n"
        '{"code": "P2-GMAIL02", "status": "completed", "note": "已完成交付，\n买家已确认可用"}\n'
        "以上"
    )
    parsed_embedded = _parse_kv_or_json_block(wrapped_with_surrounding_text)
    assert parsed_embedded is not None
    assert parsed_embedded["code"] == "P2-GMAIL02"
    assert parsed_embedded["status"] == "completed"
    assert "已完成交付" in parsed_embedded["note"]
    assert "买家已确认可用" in parsed_embedded["note"]

    normal_json = _parse_kv_or_json_block('{"code": "P2-NORM01", "status": "ordered", "note": "line1\\nline2"}')
    assert normal_json == {"code": "P2-NORM01", "status": "ordered", "note": "line1\nline2"}

    kv_block = _parse_kv_or_json_block(
        "REDEEM_CODE: P2-KV01\nSTATUS: processing\nNOTE: detail {raw: brace}\n"
    )
    assert kv_block == {
        "redeem_code": "P2-KV01",
        "status": "processing",
        "note": "detail {raw: brace}",
    }


def test_parse_dot_reply_handles_gmail_hard_wrapped_json_result_and_fence():
    wrapped_block_body = (
        "PLAN2_DOT_RESULT_BEGIN\r\n"
        '{"code": "P2-GMAIL01", "status": "payment_profile_\r\nopen", '
        '"upstream_order_code": "ORDER-20261216-\r\n9988", '
        '"cost_usd": 68.6, "pm_sent": true, '
        '"event_id": "P2-GMAIL01-seq1-\r\naction", '
        '"note": "上游反馈买家账号仍有未关闭付款资料，\r\n已提醒处理后可自助发起复核。", '
        '"buyer_hint": "请先关闭旧的 Google 付款资料，\r\n完成后点击页面复核按钮。"}\r\n'
        "PLAN2_DOT_RESULT_END\r\n"
    )
    parsed = parse_dot_reply(
        from_header="Dot Bot <dot-bot@example.com>",
        subject="Re: [PLAN2-DOT][P2-GMAIL01] 独享整车管理员自动派单 #1",
        body=wrapped_block_body,
        allowed_senders={"dot-bot@example.com"},
    )
    assert parsed.ignored is False
    assert parsed.parse_mode == "structured_block"
    assert parsed.code == "P2-GMAIL01"
    assert parsed.status == "payment_profile_open"
    assert parsed.upstream_order_code == "ORDER-20261216-9988"
    assert parsed.cost_usd == pytest.approx(68.6)
    assert parsed.pm_sent is True
    assert parsed.event_id == "P2-GMAIL01-seq1-action"
    assert parsed.note == "上游反馈买家账号仍有未关闭付款资料， 已提醒处理后可自助发起复核。"
    assert parsed.buyer_hint == "请先关闭旧的 Google 付款资料， 完成后点击页面复核按钮。"

    wrapped_fence_body = (
        "处理完成，回执如下：\n"
        "```json\n"
        '{"code": "P2-GMAIL03", "status": "pm_sent", '
        '"upstream_order_code": "ORDER-20261216-7766", '
        '"cost_usd": 74.0, "pm_sent": true, '
        '"note": "Order placed on platform and\nDM sent to upstream admin."}\n'
        "```\n"
    )
    parsed_fence = parse_dot_reply(
        from_header="dot-bot@example.com",
        subject="Re: [PLAN2-DOT][P2-GMAIL03] 独享整车管理员自动派单 #1",
        body=wrapped_fence_body,
        allowed_senders={"dot-bot@example.com"},
    )
    assert parsed_fence.ignored is False
    assert parsed_fence.parse_mode == "json_fence"
    assert parsed_fence.code == "P2-GMAIL03"
    assert parsed_fence.status == "pm_sent"
    assert parsed_fence.upstream_order_code == "ORDER-20261216-7766"
    assert parsed_fence.cost_usd == pytest.approx(74.0)
    assert parsed_fence.pm_sent is True
    assert parsed_fence.note == "Order placed on platform and DM sent to upstream admin."
