import { renderToStaticMarkup } from "react-dom/server";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { expect, it, vi } from "vitest";
import { ApiError } from "../api/publicClient";
import type { PublicCodeResponse } from "../types/api";
import { RedeemPage } from "./RedeemPage";
import { createRedeemRequests, readRedeemLookup, stageRedeemLookup } from "./redeemRequests";

const unused: PublicCodeResponse = {
  code: "TEST-ROUTE",
  sku_key: "gmail_new_recovery",
  sku_title: "测试商品",
  product_type: "account",
  channel: "taobao",
  status: "unused",
  buyer_email_masked: null,
  delivery: null,
  warranty: null,
  fulfillment: {
    eta_text: null,
    submitted_at: null,
    completed_at: null,
    last_polled_at: null,
    elapsed_minutes: null,
  },
  buyer_notice: null,
  support_hint: "",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

function redeemRoute() {
  const router = createMemoryRouter([
    { path: "/", element: null },
    { path: "/r/:code", element: <RedeemPage /> },
  ]);
  const render = () => renderToStaticMarkup(<RouterProvider router={router} />);
  return { router, render };
}

it("首页预取可直接提货，返回首页再后退时先重新加载，不能重放待提货表单", async () => {
  const { router, render } = redeemRoute();
  await router.navigate("/r/test-route", { state: stageRedeemLookup(unused) });
  expect(render().includes("提货与质保须知")).toBe(true);

  await router.navigate("/");
  await router.navigate(-1);
  const restored = render();
  expect(restored.includes("提货与质保须知")).toBe(false);
  expect(restored.includes("正在加载兑换码信息")).toBe(true);
  router.dispose();
});

it("旧格式的交付内容只在本次匹配的查询中显示，后退和换码都不闪现", async () => {
  const { router, render } = redeemRoute();
  const marker = "测试交付占位";
  const prefetchedRecord: PublicCodeResponse = {
    ...unused,
    status: "completed",
    delivery: { account_text: marker, credentials: [], raw_lines: [], delivered_at: unused.updated_at },
  };
  const state = stageRedeemLookup(prefetchedRecord);
  await router.navigate("/r/test-route", { state });
  expect(router.state.location.state).toEqual({ lookupId: expect.any(Number) });
  expect(render().includes(marker)).toBe(true);
  await router.navigate("/r/test-other", { state });
  expect(render().includes(marker)).toBe(false);
  await router.navigate(-1);
  expect(render().includes(marker)).toBe(false);
  await router.navigate("/r/test-route", { state: { prefetchedRecord } });
  expect(render().includes(marker)).toBe(false);
  router.dispose();
});

it("新查询覆盖旧预取，预取超时后必须重新获取", () => {
  vi.useFakeTimers();
  try {
    const first = stageRedeemLookup(unused);
    const second = stageRedeemLookup(unused);
    expect(readRedeemLookup(unused.code, first?.lookupId)).toBeNull();
    expect(readRedeemLookup(unused.code, second?.lookupId)).toBe(unused);
    vi.advanceTimersByTime(5000);
    expect(readRedeemLookup(unused.code, second?.lookupId)).toBeNull();
  } finally {
    vi.useRealTimers();
  }
});

it.each([
  ["waiting_fulfillment", "processing", "上游已发货，正在同步"],
  ["needs_manual_review", "manual_review", "上游已发货，交付信息待核对"],
] as const)("直发商品 %s 如实显示上游进度，不显示提货成功", async (status, stage, label) => {
  const { router, render } = redeemRoute();
  const record: PublicCodeResponse = {
    ...unused,
    sku_key: "gpt_pro_200",
    status,
    fulfillment: {
      ...unused.fulfillment,
      progress_stage: stage,
      progress_label: label,
      progress_hint: "无需重复提货",
      eta_text: "旧的排队提示",
    },
  };
  await router.navigate("/r/test-route", { state: stageRedeemLookup(record) });
  const html = render();
  expect(html).toContain(label);
  expect(html).toContain("无需重复提货");
  expect(html).not.toContain("旧的排队提示");
  expect(html).not.toContain("已出货，如未显示明细");
  router.dispose();
});

function deferredRecord() {
  let resolve!: (value: PublicCodeResponse) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<PublicCodeResponse>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}

it("手动刷新恢复可用后，迟到的轮询不能再覆盖状态或触发旧提示", async () => {
  const commit = vi.fn();
  const requests = createRedeemRequests(unused.code, commit, vi.fn());
  const old = deferredRecord();
  const staleEffect = vi.fn();
  const poll = requests.run("poll", () => old.promise, staleEffect, staleEffect);
  await requests.run("refresh", async () => unused, vi.fn(), vi.fn());
  old.resolve({ ...unused, status: "needs_manual_review" });
  await poll;

  expect(commit.mock.calls.map(([record]) => record.status)).toEqual(["unused"]);
  expect(staleEffect).not.toHaveBeenCalled();
});

it("慢轮询超过多个定时间隔也能更新状态，期间不会重复请求", async () => {
  const commit = vi.fn();
  const requests = createRedeemRequests(unused.code, commit, vi.fn());
  const slow = deferredRecord();
  const poll = requests.run("poll", () => slow.promise, undefined, vi.fn());
  const duplicate = vi.fn(async () => unused);
  for (let i = 0; i < 6; i++) await requests.run("poll", duplicate, undefined, vi.fn());
  expect(duplicate).not.toHaveBeenCalled();
  slow.resolve({ ...unused, status: "completed" });
  await poll;
  expect(commit.mock.calls.map(([record]) => record.status)).toEqual(["completed"]);
});

it("恢复可见后的新查询已完成，旧轮询的 404 不能清空交付状态", async () => {
  const commit = vi.fn();
  const notFound = vi.fn();
  const requests = createRedeemRequests(unused.code, commit, vi.fn());
  const old = deferredRecord();
  const poll = requests.run("poll", () => old.promise, undefined, notFound);
  await requests.run("poll", async () => ({ ...unused, status: "completed" }), undefined, notFound, true);
  old.reject(new ApiError(404, "CODE_NOT_FOUND", "测试未找到"));
  await poll;
  expect(notFound).not.toHaveBeenCalled();
  expect(commit.mock.calls.map(([record]) => record.status)).toEqual(["completed"]);
});

it.each(["refresh", "redeem", "recheck", "warranty"] as const)(
  "%s 处理中，页面恢复可见、定时轮询或二次点击均不能抢占提交",
  async (action) => {
    const commit = vi.fn();
    const busy = vi.fn();
    const requests = createRedeemRequests(unused.code, commit, busy);
    const response = deferredRecord();
    const submit = requests.run(action, () => response.promise, vi.fn(), vi.fn());
    const overlap = vi.fn(async () => unused);
    await requests.run("poll", overlap, vi.fn(), vi.fn());
    await requests.run(action === "refresh" ? "recheck" : "refresh", overlap, vi.fn(), vi.fn());
    await requests.run(action, overlap, vi.fn(), vi.fn());
    response.resolve({ ...unused, status: "completed" });
    await submit;

    expect(overlap).not.toHaveBeenCalled();
    expect(commit.mock.calls.map(([record]) => record.status)).toEqual(["completed"]);
    expect(busy.mock.calls).toEqual([[action], [null]]);
  }
);

it("错误兑换码的响应不能展示、缓存或出现在提示里，下一次加载仍能恢复", async () => {
  const commit = vi.fn();
  const error = vi.fn();
  const success = vi.fn();
  const requests = createRedeemRequests(unused.code, commit, vi.fn());
  const wrong = { ...unused, code: "TEST-OTHER" };
  await requests.run("load", async () => wrong, success, error);
  expect(commit).not.toHaveBeenCalled();
  expect(success).not.toHaveBeenCalled();
  expect(error).toHaveBeenCalledOnce();
  expect(String(error.mock.calls[0][0])).not.toContain(wrong.code);

  await requests.run("load", async () => unused, success, error);
  expect(commit).toHaveBeenCalledOnce();
  expect(success).toHaveBeenCalledOnce();
});

it("旧服务返回已提货冲突后可立即重新查询，不会被提交锁拦住", async () => {
  const commit = vi.fn();
  const requests = createRedeemRequests(unused.code, commit, vi.fn());
  const conflict = new ApiError(409, "CODE_ALREADY_REDEEMED", "测试冲突");
  await requests.run("redeem", () => Promise.reject(conflict), undefined, (err) => {
    expect(err).toBe(conflict);
    return requests.run("load", async () => ({ ...unused, status: "completed" }), undefined, vi.fn());
  });
  expect(commit.mock.calls.map(([record]) => record.status)).toEqual(["completed"]);
});

it("卸载后的旧提交报错不能弹提示或结束新请求的加载状态", async () => {
  const busy = vi.fn();
  const stale = vi.fn();
  const requests = createRedeemRequests(unused.code, vi.fn(), busy);
  const old = deferredRecord();
  const submit = requests.run("warranty", () => old.promise, stale, stale);
  requests.invalidate();
  const next = deferredRecord();
  const reload = requests.run("load", () => next.promise, vi.fn(), vi.fn());
  old.reject(new Error("过期请求"));
  await submit;
  expect(stale).not.toHaveBeenCalled();
  expect(busy.mock.lastCall).toEqual(["load"]);
  next.resolve(unused);
  await reload;
  expect(busy.mock.lastCall).toEqual([null]);
});

it("离开页面后返回的登记结果不更新记录或触发本地写入", async () => {
  const stale = vi.fn();
  const requests = createRedeemRequests(unused.code, stale, vi.fn());
  const old = deferredRecord();
  const submit = requests.run("warranty", () => old.promise, stale, stale);
  requests.invalidate();
  old.resolve({ ...unused, status: "completed" });
  await submit;
  expect(stale).not.toHaveBeenCalled();
});

it.each(["refresh", "redeem", "warranty", "recheck"] as const)(
  "%s 提交中离开再返回，须等同一码的提交结束后重新查询，其他码不受影响",
  async (kind) => {
    const stale = vi.fn();
    const old = createRedeemRequests(unused.code, stale, vi.fn());
    const response = deferredRecord();
    const submit = old.run(kind, () => response.promise, stale, stale);
    old.invalidate();
    const commit = vi.fn();
    const page = createRedeemRequests(unused.code, commit, vi.fn());
    let current = unused;
    const read = vi.fn(async () => current);
    const loading = page.run("load", read, undefined, vi.fn());
    const other = { ...unused, code: "TEST-OTHER" };
    const independent = vi.fn();
    await createRedeemRequests(other.code, independent, vi.fn()).run("load", async () => other, undefined, vi.fn());
    const earlyCalls = read.mock.calls.length;
    const prefetch = stageRedeemLookup(unused);
    current = { ...unused, status: "waiting_fulfillment" };
    response.resolve(current);
    await Promise.all([loading, submit]);
    expect(independent).toHaveBeenCalledOnce();
    expect(earlyCalls).toBe(0);
    expect(prefetch).toBeUndefined();
    expect(stale).not.toHaveBeenCalled();
    expect(read).toHaveBeenCalledOnce();
    expect(commit).toHaveBeenCalledWith(current, "load");
  }
);

it("跨页等待中的提交失败也会解锁，已离开的页面不再发起查询", async () => {
  const stale = vi.fn();
  const old = createRedeemRequests(unused.code, stale, vi.fn());
  const response = deferredRecord();
  const submit = old.run("redeem", () => response.promise, stale, stale);
  old.invalidate();
  const page = createRedeemRequests(unused.code, stale, vi.fn());
  const loading = page.run("load", stale, undefined, stale);
  page.invalidate();
  response.reject(new Error("提交失败"));
  await Promise.all([submit, loading]);
  expect(stale).not.toHaveBeenCalled();
  const read = vi.fn(async () => unused);
  await page.run("load", read, undefined, vi.fn());
  expect(read).toHaveBeenCalledOnce();
});

it("提交迟迟未完成时让返回的页面提示重试，不提前展示旧表单", async () => {
  vi.useFakeTimers();
  const response = deferredRecord();
  const original = createRedeemRequests(unused.code, vi.fn(), vi.fn());
  const submit = original.run("redeem", () => response.promise, undefined, vi.fn());
  original.invalidate();
  try {
    const read = vi.fn(async () => unused);
    const error = vi.fn();
    const page = createRedeemRequests(unused.code, vi.fn(), vi.fn());
    const loading = page.run("load", read, undefined, error);
    await vi.advanceTimersByTimeAsync(30_000);
    await loading;
    expect(error).toHaveBeenCalledWith(expect.objectContaining({ message: expect.stringContaining("稍后") }));
    expect(read).not.toHaveBeenCalled();
  } finally {
    response.resolve(unused);
    await submit;
    vi.useRealTimers();
  }
});
