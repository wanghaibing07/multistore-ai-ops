from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import Settings
from backend.gateways import DryRunCanboso
from backend.service import Mailer

from tests.conftest import Fake16688

ADMIN = {"Authorization": "Bearer test-admin"}


def _make_app(tmp_path: Path, **setting_overrides):
    defaults = dict(
        db_path=str(tmp_path / "redeem.sqlite3"),
        storage_dir=str(tmp_path / "private"),
        admin_token="test-admin",
        public_base_url="http://testserver",
        execution_mode="dry_run",
        merchant_email="merchant@example.com",
        public_shop_url="https://shop.example.com/demo",
        public_support_wechat="demo_wechat_id",
        exclusive_promo_price_cny=699,
        referral_reward_cny=30,
        renewal_discount_cny=30,
    )
    defaults.update(setting_overrides)
    settings = Settings(**defaults)
    canboso = DryRunCanboso(initial_balance=1000)
    channel = Fake16688()
    mailer = Mailer(settings)
    app = create_app(settings, canboso=canboso, channel=channel, mailer=mailer)
    return app, settings, mailer


def _issue_code(c: TestClient, sku_key: str, channel: str = "16688", goods_no: str | None = "G900") -> str:
    payload = {"sku_key": sku_key, "channel": channel}
    if goods_no:
        payload["goods_no"] = goods_no
    resp = c.post("/api/v1/admin/codes/issue", headers=ADMIN, json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()["code"]


def _mark_code(app, code: str, **fields) -> None:
    cols = ", ".join(f"{key}=?" for key in fields)
    params = list(fields.values()) + [code]
    with app.state.ledger.transaction(immediate=True) as conn:
        conn.execute(f"UPDATE codes SET {cols} WHERE code=?", params)


def test_buyer_public_api_hides_promo_and_admin_sanitizes_config(tmp_path: Path):
    app, _, _ = _make_app(
        tmp_path,
        public_shop_url="javascript:alert(1)",
        public_support_wechat="  support_demo  ",
        exclusive_promo_price_cny=-10,
        referral_reward_cny=30,
        renewal_discount_cny=30,
    )
    with TestClient(app) as c:
        assert c.get("/api/v1/public/promo-config").status_code == 404

        code = _issue_code(c, "ultra_exclusive_admin")
        public_resp = c.get(f"/api/v1/public/codes/{code}")
        assert public_resp.status_code == 200
        public_body = public_resp.json()
        assert "promo" not in public_body
        assert "support_demo" not in json.dumps(public_body, ensure_ascii=False)

        admin_resp = c.get("/api/v1/admin/retention/candidates", headers=ADMIN)
        assert admin_resp.status_code == 200
        assert admin_resp.json()["promo"] == {
            "public_shop_url": "",
            "public_support_wechat": "support_demo",
            "exclusive_promo_price_cny": 0,
            "referral_reward_cny": 30,
            "renewal_discount_cny": 30,
        }


def test_retention_candidates_sorting_dedup_exclusions_and_warranty_fallback(tmp_path: Path):
    app, _, _ = _make_app(tmp_path)
    now = datetime.now(timezone.utc).astimezone()
    iso = lambda days_ago: (now - timedelta(days=days_ago)).isoformat(timespec="seconds")

    with TestClient(app) as c:
        assert c.get("/api/v1/admin/retention/candidates").status_code == 401

        # Exclusive order 1: due soon (27 days ago -> ~3 days remaining)
        exc_soon = _issue_code(c, "ultra_exclusive_admin")
        _mark_code(app, exc_soon, status="completed", buyer_email="SoonBuyer@gmail.com", completed_at=iso(27))

        # Exclusive order 2: buyer_email empty, email only in warranty_json.admin_email (10 days ago)
        exc_warranty_only = _issue_code(c, "ultra_exclusive_admin")
        _mark_code(
            app,
            exc_warranty_only,
            status="completed",
            buyer_email=None,
            warranty_json=json.dumps({"admin_email": "WarrantyOnly@gmail.com", "status": "acknowledged"}),
            completed_at=iso(10),
        )

        # Exclusive order 3: 16688 on-hold dispute -> must be excluded
        exc_hold = _issue_code(c, "ultra_exclusive_admin")
        _mark_code(
            app,
            exc_hold,
            status="completed",
            buyer_email="disputed@gmail.com",
            last_error_code="CHANNEL16688_RECIPIENT_DISPUTED",
            completed_at=iso(28),
        )

        # Shared slot orders for same buyer (mixed case) -> deduped with order_count=2 and newest latest_code
        slot_old = _issue_code(c, "ultra_shared_slot", channel="taobao", goods_no=None)
        _mark_code(app, slot_old, status="completed", buyer_email="repeat.slot@gmail.com", completed_at=iso(15))
        slot_new = _issue_code(c, "ultra_shared_slot_random", channel="16688", goods_no="G584")
        _mark_code(app, slot_new, status="completed", buyer_email="REPEAT.SLOT@gmail.com", completed_at=iso(2))

        # Shared slot buyer who already bought exclusive -> must be excluded from shared upgrade list
        slot_already_upgraded = _issue_code(c, "ultra_shared_slot")
        _mark_code(app, slot_already_upgraded, status="completed", buyer_email="soonbuyer@gmail.com", completed_at=iso(29))

        # Unused code -> must be excluded
        _issue_code(c, "ultra_exclusive_admin")

        resp = c.get("/api/v1/admin/retention/candidates", headers=ADMIN)
        assert resp.status_code == 200, resp.text
        data = resp.json()

        assert data["execution_mode"] == "dry_run"
        assert data["summary"] == {
            "exclusive_completed_count": 2,
            "exclusive_due_soon_count": 1,
            "shared_upgrade_count": 1,
            "reminders_sent_count": 0,
        }

        renewals = data["exclusive_renewals"]
        assert [item["code"] for item in renewals] == [exc_soon, exc_warranty_only]
        assert renewals[0]["due_soon"] is True
        assert renewals[0]["buyer_email"] == "soonbuyer@gmail.com"
        assert renewals[1]["due_soon"] is False
        assert renewals[1]["buyer_email"] == "warrantyonly@gmail.com"
        assert "https://shop.example.com/demo" in renewals[0]["copy_text"]
        assert "demo_wechat_id" in renewals[0]["copy_text"]
        assert "直减 ¥30" in renewals[0]["copy_text"]
        assert "即返 ¥30" in renewals[0]["copy_text"]

        upgrades = data["shared_upgrade_targets"]
        assert len(upgrades) == 1
        assert upgrades[0]["latest_code"] == slot_new
        assert upgrades[0]["buyer_email"] == "repeat.slot@gmail.com"
        assert upgrades[0]["order_count"] == 2
        assert "¥699" in upgrades[0]["copy_text"]


def test_send_retention_reminder_dry_run_dedup_force_and_validation(tmp_path: Path):
    app, _, mailer = _make_app(tmp_path)
    now_str = (datetime.now(timezone.utc).astimezone() - timedelta(days=26)).isoformat(timespec="seconds")

    with TestClient(app) as c:
        exc_code = _issue_code(c, "ultra_exclusive_admin")
        _mark_code(
            app,
            exc_code,
            status="completed",
            buyer_email=None,
            warranty_json=json.dumps({"admin_email": "admin.buyer@gmail.com", "status": "acknowledged"}),
            completed_at=now_str,
        )
        slot_code = _issue_code(c, "ultra_shared_slot_random")
        _mark_code(app, slot_code, status="completed", buyer_email="slot.buyer@gmail.com", completed_at=now_str)
        unused_code = _issue_code(c, "ultra_exclusive_admin")

        # Validation errors
        assert c.post(
            "/api/v1/admin/retention/send-reminder",
            headers=ADMIN,
            json={"code": unused_code, "kind": "renewal"},
        ).status_code == 409
        assert c.post(
            "/api/v1/admin/retention/send-reminder",
            headers=ADMIN,
            json={"code": exc_code, "kind": "upgrade"},
        ).status_code == 409
        assert c.post(
            "/api/v1/admin/retention/send-reminder",
            headers=ADMIN,
            json={"code": slot_code, "kind": "renewal"},
        ).status_code == 409

        # First dry_run send on warranty-fallback exclusive order
        first = c.post(
            "/api/v1/admin/retention/send-reminder",
            headers=ADMIN,
            json={"code": exc_code, "kind": "renewal"},
        )
        assert first.status_code == 200, first.text
        body = first.json()
        assert body["status"] == "simulated"
        assert body["simulated"] is True
        assert body["already_sent"] is False
        assert body["recipient"] == "admin.buyer@gmail.com"
        assert len(mailer.sent) == 1
        assert mailer.sent[0]["to"] == "admin.buyer@gmail.com"

        # Second send without force -> idempotent already_sent
        second = c.post(
            "/api/v1/admin/retention/send-reminder",
            headers=ADMIN,
            json={"code": exc_code, "kind": "renewal"},
        )
        assert second.status_code == 200
        assert second.json()["status"] == "already_sent"
        assert second.json()["already_sent"] is True
        assert len(mailer.sent) == 1

        # Forced resend -> sends again
        forced = c.post(
            "/api/v1/admin/retention/send-reminder",
            headers=ADMIN,
            json={"code": exc_code, "kind": "renewal", "force": True},
        )
        assert forced.status_code == 200
        assert forced.json()["status"] == "simulated"
        assert len(mailer.sent) == 2

        # Shared slot upgrade reminder
        upg = c.post(
            "/api/v1/admin/retention/send-reminder",
            headers=ADMIN,
            json={"code": slot_code, "kind": "upgrade"},
        )
        assert upg.status_code == 200
        assert upg.json()["recipient"] == "slot.buyer@gmail.com"
        assert len(mailer.sent) == 3

        # Verify candidates now reflect reminder_sent=True and summary count
        summary = c.get("/api/v1/admin/retention/candidates", headers=ADMIN).json()
        assert summary["summary"]["reminders_sent_count"] == 2
        assert summary["exclusive_renewals"][0]["reminder_sent"] is True
        assert summary["shared_upgrade_targets"][0]["reminder_sent"] is True

        # Verify audit events recorded
        detail = c.get(f"/api/v1/admin/codes/{exc_code}", headers=ADMIN).json()
        reasons = [ev["reason"] for ev in detail["audit_events"]]
        assert "retention_reminder_renewal:dry_run" in reasons
        assert "retention_reminder_renewal_forced:dry_run" in reasons


def test_send_retention_reminder_live_smtp_errors_release_dedupe_key(tmp_path: Path, monkeypatch):
    # Live mode without SMTP configured -> 503 SMTP_NOT_CONFIGURED and key released
    app, _, _ = _make_app(tmp_path, execution_mode="live", smtp_host="", smtp_from="", smtp_username="")
    now_str = (datetime.now(timezone.utc).astimezone() - timedelta(days=27)).isoformat(timespec="seconds")

    with TestClient(app) as c:
        exc_code = _issue_code(c, "ultra_exclusive_admin")
        _mark_code(app, exc_code, status="completed", buyer_email="live.buyer@gmail.com", completed_at=now_str)

        resp = c.post(
            "/api/v1/admin/retention/send-reminder",
            headers=ADMIN,
            json={"code": exc_code, "kind": "renewal"},
        )
        assert resp.status_code == 503
        assert resp.json()["error_code"] == "SMTP_NOT_CONFIGURED"
        assert not app.state.ledger.has_notification(f"retention:renewal:{exc_code}")

    # Live mode with SMTP configured but failing -> 503 SMTP_ERROR and key released
    app2, _, mailer2 = _make_app(
        tmp_path / "live2",
        execution_mode="live",
        smtp_host="smtp.example.com",
        smtp_from="noreply@example.com",
    )
    def _boom(*args, **kwargs):
        raise RuntimeError("smtp timeout")

    monkeypatch.setattr(mailer2, "send", _boom)
    with TestClient(app2) as c2:
        exc_code2 = _issue_code(c2, "ultra_exclusive_admin")
        _mark_code(app2, exc_code2, status="completed", buyer_email="live2.buyer@gmail.com", completed_at=now_str)

        resp2 = c2.post(
            "/api/v1/admin/retention/send-reminder",
            headers=ADMIN,
            json={"code": exc_code2, "kind": "renewal"},
        )
        assert resp2.status_code == 503
        assert resp2.json()["error_code"] == "SMTP_ERROR"
        assert not app2.state.ledger.has_notification(f"retention:renewal:{exc_code2}")


def test_public_endpoints_never_leak_valid_promo_and_empty_config_degrades_cleanly(tmp_path: Path):
    app, _, _ = _make_app(
        tmp_path / "with_valid_promo",
        public_shop_url="https://shop.example.com/demo",
        public_support_wechat="wechat_secret_demo",
    )
    with TestClient(app) as client:
        code = _issue_code(client, "ultra_shared_slot", channel="taobao", goods_no=None)
        redeem_resp = client.post(
            f"/api/v1/public/codes/{code}/redeem",
            json={
                "buyer_email": "clean.buyer@gmail.com",
                "buyer_email_confirm": "clean.buyer@gmail.com",
                "preflight_confirmed": True,
            },
        )
        assert redeem_resp.status_code == 200
        refresh_resp = client.post(f"/api/v1/public/codes/{code}/refresh")
        assert refresh_resp.status_code == 200
        for resp in (client.get(f"/api/v1/public/codes/{code}"), redeem_resp, refresh_resp):
            assert resp.status_code == 200
            body = resp.json()
            assert "promo" not in body
            dumped = json.dumps(body, ensure_ascii=False)
            assert "wechat_secret_demo" not in dumped
            assert "https://shop.example.com/demo" not in dumped

        exc_public = _issue_code(client, "ultra_exclusive_admin", channel="taobao", goods_no=None)
        exc_redeem = client.post(
            f"/api/v1/public/codes/{exc_public}/redeem",
            json={
                "buyer_email": "clean.admin@gmail.com",
                "buyer_email_confirm": "clean.admin@gmail.com",
                "preflight_confirmed": True,
            },
        )
        assert exc_redeem.status_code == 200
        assert exc_redeem.json()["status"] == "waiting_fulfillment"
        exc_refresh = client.post(f"/api/v1/public/codes/{exc_public}/refresh")
        assert exc_refresh.status_code == 200
        for resp in (client.get(f"/api/v1/public/codes/{exc_public}"), exc_redeem, exc_refresh):
            body = resp.json()
            assert "promo" not in body
            dumped = json.dumps(body, ensure_ascii=False)
            assert "wechat_secret_demo" not in dumped
            assert "https://shop.example.com/demo" not in dumped

    app_empty, _, mailer_empty = _make_app(
        tmp_path / "empty_promo",
        public_shop_url="",
        public_support_wechat="",
    )
    now_str = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    with TestClient(app_empty) as client_empty:
        exc_code = _issue_code(client_empty, "ultra_exclusive_admin")
        _mark_code(app_empty, exc_code, status="completed", buyer_email="empty.exc@gmail.com", completed_at=now_str)
        shared_code = _issue_code(client_empty, "ultra_shared_slot")
        _mark_code(app_empty, shared_code, status="completed", buyer_email="empty.shared@gmail.com", completed_at=now_str)

        cand = client_empty.get("/api/v1/admin/retention/candidates", headers=ADMIN)
        assert cand.status_code == 200
        payload = cand.json()
        assert payload["promo"]["public_shop_url"] == ""
        assert payload["promo"]["public_support_wechat"] == ""
        for text in (
            payload["exclusive_renewals"][0]["copy_text"],
            payload["shared_upgrade_targets"][0]["copy_text"],
        ):
            assert "微信" not in text
            assert "链接" not in text
            assert "http" not in text

        for code_val, kind in ((exc_code, "renewal"), (shared_code, "upgrade")):
            send_resp = client_empty.post(
                "/api/v1/admin/retention/send-reminder",
                headers=ADMIN,
                json={"code": code_val, "kind": kind},
            )
            assert send_resp.status_code == 200
            assert "微信" not in mailer_empty.sent[-1]["body"]
            assert "http" not in mailer_empty.sent[-1]["body"]


def test_generic_slot_skus_never_enter_retention_or_receive_upgrade_email(tmp_path):
    app, _, mailer = _make_app(tmp_path / "generic_slot_retention")
    canboso = app.state.service.canboso
    with TestClient(app) as client:
        gptb_code = _issue_code(client, "gpt_business_slot_1m", channel="taobao", goods_no=None)
        adbs_code = _issue_code(client, "adobe_cc_slot_1m", channel="taobao", goods_no=None)
        ultra_code = _issue_code(client, "ultra_shared_slot", channel="taobao", goods_no=None)

        for code_val, non_gmail in (
            (gptb_code, "engineer@acme-corp.org"),
            (adbs_code, "designer@creative-studio.io"),
        ):
            redeem_resp = client.post(
                f"/api/v1/public/codes/{code_val}/redeem",
                json={
                    "buyer_email": non_gmail,
                    "buyer_email_confirm": non_gmail,
                    "preflight_confirmed": True,
                },
            )
            assert redeem_resp.status_code == 200, redeem_resp.text
            body = redeem_resp.json()
            assert body["status"] == "waiting_fulfillment"
            assert body["fulfillment_flow"] == "generic_slot"
            assert body["delivery_format"] == "slot_invite"
            assert body["buyer_email_masked"] == non_gmail

            order_code = app.state.ledger.get_code(code_val)["upstream_order_code"]
            canboso.orders[order_code]["status"] = "completed"
            canboso.orders[order_code]["deliveredAt"] = datetime.now(timezone.utc).isoformat()
            poll_resp = client.post(f"/api/v1/admin/codes/{code_val}/poll", headers=ADMIN)
            assert poll_resp.status_code == 200, poll_resp.text
            assert poll_resp.json()["status"] == "completed"

        now_str = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
        _mark_code(app, ultra_code, status="completed", buyer_email="ultra.only@gmail.com", completed_at=now_str)

        cand_resp = client.get("/api/v1/admin/retention/candidates", headers=ADMIN)
        assert cand_resp.status_code == 200, cand_resp.text
        payload = cand_resp.json()
        shared_codes = {item["latest_code"] for item in payload["shared_upgrade_targets"]}
        shared_emails = {item["buyer_email"] for item in payload["shared_upgrade_targets"]}
        assert shared_codes == {ultra_code}
        assert shared_emails == {"ultra.only@gmail.com"}
        assert gptb_code not in shared_codes
        assert adbs_code not in shared_codes
        assert payload["exclusive_renewals"] == []

        for code_val in (gptb_code, adbs_code):
            for kind in ("upgrade", "renewal"):
                resp = client.post(
                    "/api/v1/admin/retention/send-reminder",
                    headers=ADMIN,
                    json={"code": code_val, "kind": kind},
                )
                assert resp.status_code == 409, resp.text
                assert resp.json()["error_code"] == "RETENTION_KIND_MISMATCH"
        assert mailer.sent == []
