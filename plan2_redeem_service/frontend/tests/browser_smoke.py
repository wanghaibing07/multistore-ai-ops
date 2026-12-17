"""Run against a built Plan 2 frontend with synthetic, browser-local API fixtures only.

Requires Playwright's Python package and headless Chromium. See tests/README.md.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
from threading import Thread
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

CODE = "U20E-T3ST-8888"
WAIT_CODE = "U20E-T3ST-7777"
SLOT_CODE = "U20S-T3ST-6666"
OTHER_CODE = "U20E-T3ST-9999"
LEGACY_CODE = "U20E-T3ST-4444"
DONE_CODE = "U20E-T3ST-3333"
RECHECK_CODE = "U20E-T3ST-5555"
OLD_ADDRESS = "plan2.fixture.old.8888@gmail.com"
NEW_ADDRESS = "plan2.fixture.new.8888@gmail.com"
SHOP_ADDRESS = "plan2.fixture.shop.8888@gmail.com"
NOW = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
SUBMITTED = (datetime.now(timezone.utc) - timedelta(minutes=12)).replace(microsecond=0).isoformat()

ADMIN_COUNTS = dict.fromkeys(
    (
        "total", "unused", "in_stock", "dispatched_unused", "waiting_fulfillment",
        "delivered_pending_warranty", "pending_warranty_ack", "manual_attention",
        "completed", "needs_manual_review", "revoked", "overdue_24h",
    ),
    0,
)
OVERVIEW = {
    "public_base_url": "https://example.invalid",
    "counts": ADMIN_COUNTS,
    "canboso": {
        "balance_usd": None, "low_balance_threshold_usd": 0,
        "is_low_balance": False, "checked_at": None, "error": None,
    },
    "skus": [{
        "sku_key": "ultra_shared_slot", "title": "隔离测试商品", "product_type": "slot",
        "fulfillment_flow": "google_ultra_slot", "delivery_format": "slot_invite",
        "canboso_product_id": "fixture-product", "goods_no": None, "current_price_usd": None,
        "max_cost_usd": 0, "available": None, "is_available": False, "price_exceeded": False,
        "unused_codes_16688": 8, "unused_codes_taobao": 0,
        "unused_codes_ldxp": 0, "unused_codes_agent": 0,
        "in_stock_codes_16688": 0, "in_stock_codes_taobao": 0,
        "in_stock_codes_ldxp": 0, "in_stock_codes_agent": 0,
        "dispatched_unused_codes_16688": 8, "dispatched_unused_codes_taobao": 0,
        "dispatched_unused_codes_ldxp": 0, "dispatched_unused_codes_agent": 0,
    }],
}


def buyer(code, waiting=False):
    data = {
        "code": code, "sku_key": "ultra_exclusive_admin", "sku_title": "Ultra 整组独享（测试）",
        "product_type": "account", "fulfillment_flow": "exclusive_admin", "delivery_format": "store_email",
        "channel": "16688", "status": "waiting_fulfillment" if waiting else "unused",
        "buyer_email_masked": "pla***@gmail.com" if waiting else None,
        "exclusive_invite_email": SHOP_ADDRESS, "delivery": None, "warranty": None,
        "fulfillment": {
            "eta_text": "预计等待", "submitted_at": SUBMITTED if waiting else None,
            "completed_at": None, "last_polled_at": None, "elapsed_minutes": 12 if waiting else None,
            "progress_stage": "queued" if waiting else None,
            "progress_label": "排队进组中" if waiting else None,
            "progress_updated_at": SUBMITTED if waiting else None,
        },
        "support_hint": "测试客服提示", "buyer_notice": None, "created_at": SUBMITTED, "updated_at": NOW,
    }
    if code == OTHER_CODE:
        data.update(exclusive_invite_email=None, channel="agent")
    if code == LEGACY_CODE:
        data.update(status="completed", warranty={"status": "registered_upstream", "submitted_at": SUBMITTED})
        data["fulfillment"].update(warranty_elapsed_minutes=12, warranty_submitted_at=SUBMITTED)
    if code == DONE_CODE:
        data.update(status="completed")
        data["fulfillment"].update(completed_at=NOW, exclusive_activated_at=NOW)
    if code == SLOT_CODE:
        data.update(sku_key="ultra_shared_slot", sku_title="Ultra 席位（测试）", product_type="slot",
                    fulfillment_flow="google_ultra_slot", delivery_format="slot_invite")
    return data


def merchant_row(code):
    return {
        "code": code, "sku_key": "gpt_plus_apple", "sku_title": "隔离测试商品",
        "product_type": "account", "channel": "16688", "status": "waiting_fulfillment",
        "is_overdue_24h": False, "elapsed_minutes": 12, "can_poll_upstream": True,
        "can_reorder": True, "created_at": SUBMITTED, "updated_at": NOW,
        "submitted_at": SUBMITTED, "is_dispatched": True,
    }


class FixtureOnlySite(SimpleHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        if path.startswith("/api/"):
            self.send_error(403, "Only the browser-local fixture may answer API requests")
            return
        if path == "/" or path.startswith(("/r/", "/admin")):
            self.path = "/index.html"
        try:
            super().do_GET()
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            # Navigation cancels outstanding static asset downloads.
            return

    def log_message(self, _format, *_args):
        pass


def run(dist, screenshot_dir):
    report = {}
    held_admin_queries = []
    held_writes = []
    held_polls = []
    unexpected_writes = []
    buyer_calls = []
    fixture_redemptions = []
    state = {"fail_wait_refresh": False, "mutable_overview": OVERVIEW}

    with ThreadingHTTPServer(("127.0.0.1", 0), lambda *a: FixtureOnlySite(*a, directory=dist)) as server:
        server.daemon_threads = True
        serving = Thread(target=server.serve_forever, daemon=True)
        serving.start()
        origin = f"http://127.0.0.1:{server.server_address[1]}"

        def serve_fixture(route):
            request = route.request
            url = urlsplit(request.url)
            if not request.url.startswith(origin + "/"):
                route.abort()
                return
            if not url.path.startswith("/api/"):
                route.continue_()
                return
            path = url.path
            public = re.fullmatch(r"/api/v1/public/codes/([A-Z0-9-]+)(?:/(redeem|refresh))?", path)
            if public:
                code, action = public.groups()
                buyer_calls.append((request.method, code, action))
                if code == WAIT_CODE and state["fail_wait_refresh"]:
                    route.fulfill(status=503, json={"error_code": "TEST_NETWORK_ERROR", "message": "测试：暂不可用"})
                elif request.method == "GET" and not action:
                    if code == RECHECK_CODE:
                        attempt = buyer_calls.count(("GET", code, None))
                        if attempt == 2:
                            held_polls.append(route)
                            return
                        data = buyer(code, waiting=True)
                        data["status"] = "needs_manual_review"
                        data["fulfillment"].update(
                            progress_stage="action_required", action_reason="invite_missing",
                            buyer_recheck_eligible=attempt > 2, buyer_recheck_remaining=1,
                            buyer_recheck_cooldown_seconds=2 if attempt == 1 else 0,
                        )
                        route.fulfill(json=data)
                    else:
                        waiting = code == WAIT_CODE or (code == CODE and bool(state.get("redeemed")))
                        route.fulfill(json=buyer(code, waiting=waiting))
                elif request.method == "POST" and action == "refresh":
                    route.fulfill(json=buyer(code, waiting=True))
                elif request.method == "POST" and action == "redeem":
                    fixture_redemptions.append(request.post_data_json)
                    held_writes.append(route)
                else:
                    route.fulfill(status=403, json={"error_code": "UNRECOGNIZED_FIXTURE"})
                return
            if path == "/api/v1/admin/overview" and request.method == "GET":
                route.fulfill(json=state["mutable_overview"])
                return
            if path == "/api/v1/admin/codes" and request.method == "GET":
                q = parse_qs(url.query).get("q", [""])[0]
                if q == "FILTER-FIXTURE":
                    held_admin_queries.append(route)
                    return
                route.fulfill(json={"items": [merchant_row(CODE), merchant_row(OTHER_CODE)],
                                    "total": 2, "page": 1, "page_size": 20})
                return
            if request.method != "GET":
                unexpected_writes.append((request.method, path))
            route.fulfill(status=404, json={"error_code": "UNRECOGNIZED_FIXTURE"})

        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    executable_path=os.environ.get("PLAN2_SMOKE_CHROMIUM"),
                    args=["--disable-background-networking"],
                )
                try:
                    mobile = browser.new_context(viewport={"width": 390, "height": 844},
                                                 is_mobile=True, has_touch=True, device_scale_factor=1,
                                                 reduced_motion="reduce", service_workers="block")
                    mobile.route("**/*", serve_fixture)
                    page = mobile.new_page()
                    page.goto(origin + "/")
                    home = page.locator("#redeem-code-input")
                    expect(home).to_be_visible()
                    calls_before = len(buyer_calls)
                    home.fill(f"{CODE}\n{OTHER_CODE}")
                    home.press("Enter")
                    try:
                        expect(page.get_by_text(re.compile("多个兑换码"))).to_be_visible(timeout=1300)
                        report["buyer_ambiguous_paste_stays_put"] = (
                            page.url == origin + "/" and len(buyer_calls) == calls_before
                        )
                    except AssertionError:
                        report["buyer_ambiguous_paste_stays_put"] = False
                    page.goto(origin + "/")
                    home.fill(f"提货链接：https://example.invalid/r/{CODE}\n兑换码：{CODE}")
                    home.press("Enter")
                    page.wait_for_url(origin + "/r/" + CODE)
                    report["buyer_link_plus_same_code"] = True
                    email = page.get_by_role("textbox", name=re.compile("你用来建组的 Gmail"))
                    expect(email).to_be_visible()
                    report["buyer_history_holds_no_record"] = page.evaluate(
                        "() => Object.keys(history.state?.usr ?? {}).every(key => key === 'lookupId')"
                    )
                    def fits_viewport(node):
                        return node.evaluate("""el => {
                          const box = el.getBoundingClientRect()
                          return box.top >= 0 && box.bottom <= innerHeight && box.left >= 0 && box.right <= innerWidth
                            && document.documentElement.scrollWidth <= innerWidth
                        }""")

                    report["buyer_email_in_first_screen"] = fits_viewport(email)
                    payment_link = page.get_by_role("link", name="查看付款设置")
                    for wrong in (SHOP_ADDRESS, "fixture@qq.com"):
                        email.fill(wrong)
                        expect(page.locator(".family-error")).to_be_visible()
                        expect(payment_link).to_have_count(0)
                    report["buyer_wrong_email_cannot_start_payment"] = True
                    email.fill("plan2-buyer@example.invalid")
                    expect(payment_link).to_have_count(0)
                    page.get_by_role("checkbox", name=re.compile("个人 Google 账号")).check()
                    expect(payment_link).to_be_visible()
                    report["buyer_no_false_workspace_claim"] = (
                        "只有已开通 Google Workspace" not in page.locator("body").inner_text()
                    )
                    email.fill(OLD_ADDRESS)
                    payment_step = page.locator(".exclusive-step-card").first
                    report["buyer_sees_irreversible_payment_warning"] = (
                        "关闭付款资料不可撤销" in payment_step.inner_text()
                    )
                    payment = page.get_by_role("checkbox", name=re.compile("付款资料已关闭或未开通"))
                    group = page.get_by_role("checkbox", name=re.compile("建好家庭组"))
                    invite = page.get_by_test_id("exclusive-invite-confirm")
                    terms = page.get_by_role("checkbox", name=re.compile("知晓生效与售后规则"))
                    submit = page.get_by_role("button", name="核对邮箱并提交")
                    expect(invite).to_have_count(0)
                    payment.check()
                    group.check()
                    invite.check()
                    terms.check()
                    expect(submit).to_be_enabled()
                    email.fill(NEW_ADDRESS)
                    expect(payment).not_to_be_checked()
                    expect(invite).to_have_count(0)
                    payment.check()
                    for check in (group, invite, terms):
                        expect(check).not_to_be_checked()
                        expect(submit).to_be_disabled()
                        check.check()
                    report["buyer_changed_email_rechecks_invitation"] = True
                    expect(submit).to_be_enabled()
                    submit.click()
                    dialog = page.get_by_role("dialog", name="核对两个邮箱")
                    expect(dialog).to_be_visible()
                    expect(dialog.get_by_text(NEW_ADDRESS, exact=True)).to_be_visible()
                    expect(dialog.get_by_text(SHOP_ADDRESS, exact=True)).to_be_visible()
                    report["buyer_confirmation_fits_mobile"] = fits_viewport(
                        dialog.get_by_role("button", name=re.compile("提交排队"))
                    )
                    if screenshot_dir:
                        page.screenshot(path=screenshot_dir / "buyer-confirm.png", animations="disabled")
                    with page.expect_request_finished(lambda req: req.url.endswith("/redeem")):
                        with page.expect_request(lambda req: req.url.endswith("/redeem")):
                            dialog.get_by_role("button", name=re.compile("提交排队"), exact=False).click()
                        page.go_back()
                        expect(home).to_be_visible()
                        before_return = len(buyer_calls)
                        page.go_forward()
                        try:
                            expect(page.get_by_role("region", name="正在加载兑换码信息")).to_be_visible(timeout=1500)
                            report["buyer_return_waits_for_pending_submit"] = len(buyer_calls) == before_return
                        except AssertionError:
                            report["buyer_return_waits_for_pending_submit"] = False
                        state["redeemed"] = True
                        held_writes.pop().fulfill(json=buyer(CODE, waiting=True))
                    progress = page.get_by_role("button", name="手动查一下进度")
                    try:
                        expect(progress).to_be_visible()
                        report["buyer_return_checks_fresh_status"] = buyer_calls[before_return:] == [("GET", CODE, None)]
                    except AssertionError:
                        report["buyer_return_checks_fresh_status"] = False
                        page.reload()
                        expect(progress).to_be_visible()
                    good_submit = len(fixture_redemptions) == 1 and (
                        fixture_redemptions[0].get("buyer_email") == NEW_ADDRESS
                    )
                    assert good_submit, fixture_redemptions
                    report["buyer_no_unsourced_vip_claim"] = (
                        "已接入极速直连优先通道" not in page.locator("body").inner_text()
                    )
                    if screenshot_dir:
                        page.screenshot(path=screenshot_dir / "buyer-mobile-waiting.png", animations="disabled")
                    page.goto(origin + "/r/" + WAIT_CODE)
                    refresh = page.get_by_role("button", name="手动查一下进度")
                    expect(refresh).to_be_visible()
                    report["buyer_progress_in_first_screen"] = fits_viewport(refresh)
                    state["fail_wait_refresh"] = True
                    refresh.click()
                    error = page.get_by_test_id("exclusive-progress-refresh-error")
                    try:
                        expect(error).to_be_visible(timeout=1300)
                        report["buyer_stale_is_visible_and_recovers"] = True
                    except AssertionError:
                        report["buyer_stale_is_visible_and_recovers"] = False
                    state["fail_wait_refresh"] = False
                    if report["buyer_stale_is_visible_and_recovers"]:
                        refresh.click()
                        expect(error).to_have_count(0)
                        expect(page.get_by_test_id("exclusive-last-status-check")).to_be_visible()
                    page.goto(origin + "/r/" + RECHECK_CODE)
                    recheck = page.get_by_test_id("buyer-recheck-form")
                    expect(recheck.locator(".recheck-cooldown-hint")).to_be_visible()
                    recheck.get_by_role("checkbox").check()
                    with page.expect_request(lambda req: req.url.endswith("/" + RECHECK_CODE)):
                        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
                    try:
                        expect(recheck.get_by_role("button")).to_be_enabled(timeout=6000)
                        report["buyer_cooldown_supersedes_old_poll"] = buyer_calls.count(("GET", RECHECK_CODE, None)) == 3
                    except AssertionError:
                        report["buyer_cooldown_supersedes_old_poll"] = False
                    with page.expect_request_finished(lambda req: req.url.endswith("/" + RECHECK_CODE)):
                        held_polls.pop().fulfill(json=buyer(RECHECK_CODE, waiting=True))
                    if report["buyer_cooldown_supersedes_old_poll"]:
                        expect(recheck.get_by_role("button")).to_be_enabled()
                    page.goto(origin + "/r/" + SLOT_CODE)
                    expect(page.get_by_role("heading", name=re.compile("店铺邀请你"))).to_be_visible()
                    slot_email = page.get_by_role("textbox", name=re.compile("收邀请的 Gmail"))
                    slot_email.fill(OLD_ADDRESS)
                    expect(payment_link).to_have_count(0)
                    page.get_by_role("checkbox", name=re.compile("目前不在家庭组")).check()
                    slot_text = page.locator("body").inner_text()
                    report["buyer_slot_warns_about_payment_information"] = (
                        "关闭付款资料不可撤销" in slot_text
                        and "不会删除绑定的银行卡" not in slot_text
                    )
                    payment.check()
                    page.get_by_role("checkbox", name=re.compile("同意以上规则")).check()
                    expect(page.get_by_role("button", name=re.compile("等待店铺发邀请"))).to_be_enabled()
                    slot_email.fill(NEW_ADDRESS)
                    expect(payment).to_have_count(0)
                    expect(page.get_by_role("checkbox", name=re.compile("目前不在家庭组"))).not_to_be_checked()
                    report["buyer_slot_confirmations_bound_to_email"] = True

                    page.goto(origin + "/r/" + LEGACY_CODE)
                    page.get_by_test_id("exclusive-dismiss-wait-btn").click()
                    expect(page.get_by_test_id("exclusive-restore-wait-bar")).to_be_visible()
                    expect(page.get_by_test_id("exclusive-activated-card")).to_have_count(0)
                    expect(page.get_by_text("等待会员邮箱进组", exact=True)).to_be_visible()
                    with page.expect_request_finished(lambda req: req.url.endswith("/" + LEGACY_CODE)):
                        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
                    report["buyer_collapse_keeps_polling"] = True
                    page.goto(origin + "/r/" + DONE_CODE)
                    expect(page.get_by_test_id("exclusive-activated-card")).to_be_visible()
                    expect(page.get_by_test_id("exclusive-waiting-action-card")).to_have_count(0)
                    report["buyer_activation_card_only_on_completion"] = True

                    page.set_viewport_size({"width": 320, "height": 740})
                    page.goto(origin + "/r/" + OTHER_CODE)
                    retry = page.get_by_role("button", name="重新检查")
                    expect(retry).to_be_visible()
                    visible_setup = page.locator(
                        'a[href*="google.com"], a[href*="yourfamily"], form'
                    ).evaluate_all(
                        "(nodes) => nodes.filter((node) => { const r = node.getBoundingClientRect(); return getComputedStyle(node).display !== 'none' && r.width > 0 && r.height > 0; }).length"
                    )
                    report["buyer_missing_shop_stops_before_google"] = (
                        fits_viewport(retry) and visible_setup == 0
                    )
                    mobile.close()

                    desktop = browser.new_context(viewport={"width": 1440, "height": 960},
                                                  reduced_motion="reduce", service_workers="block")
                    desktop.add_init_script(
                        "window.sessionStorage.setItem('plan2_admin_token', 'local-fixture-only');"
                    )
                    desktop.route("**/*", serve_fixture)
                    admin = desktop.new_page()
                    admin.goto(origin + "/admin/orders")
                    row = admin.get_by_role("checkbox", name=f"勾选订单 {CODE}").first
                    expect(row).to_be_visible()
                    family = admin.get_by_role("group", name="家庭组规格").get_by_role("button")
                    expect(family).to_have_count(4)
                    row.check()
                    with admin.expect_request_finished(lambda req: "/admin/codes?" in req.url and "sku_key=" in req.url):
                        family.first.click()
                    expect(row).not_to_be_checked()
                    expect(family.first).to_have_attribute("aria-pressed", "true")
                    report["merchant_family_filter_resets_selection"] = True
                    row.check()
                    destructive = admin.get_by_role("button", name="批量重试")
                    expect(destructive).to_be_enabled()
                    search = admin.get_by_role("searchbox", name="搜索订单关键词")
                    search.fill("FILTER-FIXTURE")
                    with admin.expect_request(lambda req: "q=FILTER-FIXTURE" in req.url):
                        search.press("Enter")
                    report["merchant_blocks_pending_selection"] = (
                        not destructive.is_visible() or destructive.is_disabled()
                    )
                    expect(admin.get_by_role("searchbox", name="搜索订单关键词")).to_be_visible()
                    if not held_admin_queries:
                        admin.wait_for_timeout(60)
                    assert len(held_admin_queries) >= 1
                    for query in held_admin_queries:
                        query.fulfill(status=503, json={"error_code": "TEST_QUERY_FAILED", "message": "测试查询失败"})
                    admin.get_by_text("测试查询失败", exact=False).first.wait_for(timeout=3000)
                    report["merchant_blocks_failed_selection"] = (
                        not destructive.is_visible() or destructive.is_disabled()
                    )
                    if screenshot_dir:
                        admin.screenshot(path=screenshot_dir / "merchant-filter-failed.png", animations="disabled")
                    admin.goto(origin + "/admin/issue")
                    existing_stock = admin.get_by_text("当前在库余量", exact=True).first
                    new_stock = admin.get_by_text("本地在库未发", exact=True).first
                    expect(existing_stock.or_(new_stock)).to_be_visible()
                    stock_pill = existing_stock.or_(new_stock).locator("xpath=..")
                    stock_text = stock_pill.inner_text()
                    report["merchant_zero_in_stock_is_zero"] = bool(re.search(r"\b0\s*码", stock_text))
                    report["merchant_dispatched_stock_is_separate"] = (
                        admin.get_by_text("已发出待提货", exact=True).first.is_visible()
                    )
                    if screenshot_dir:
                        admin.screenshot(path=screenshot_dir / "merchant-stock.png", animations="disabled")
                finally:
                    browser.close()
        finally:
            server.shutdown()
            serving.join(timeout=5)

    assert not unexpected_writes, f"unexpected API writes: {unexpected_writes}"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=Path(__file__).resolve().parents[1] / "dist")
    parser.add_argument("--observe-baseline", action="store_true", help="Report failures rather than fail on known pre-fix behavior")
    parser.add_argument("--screenshots", type=Path)
    options = parser.parse_args()
    dist = options.dist.resolve()
    if not (dist / "index.html").is_file():
        parser.error("build the frontend first (npm run build) or provide --dist")
    if options.screenshots:
        options.screenshots.mkdir(parents=True, exist_ok=True)
    observations = run(dist, options.screenshots)
    print(json.dumps(observations, ensure_ascii=False, indent=2, sort_keys=True))
    if not options.observe_baseline and not all(observations.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
