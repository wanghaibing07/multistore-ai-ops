import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError, getPublicCode, redeemPublicCode, refreshPublicCode } from "./publicClient";

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("fetch", fetchMock.mockReset());
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it("查询绕过缓存，成功后清除计时器", async () => {
  const record = { status: "unused" };
  fetchMock.mockResolvedValueOnce(Response.json(record));

  await expect(getPublicCode("TEST/A")).resolves.toEqual(record);
  expect(fetchMock).toHaveBeenCalledWith(
    "/api/v1/public/codes/TEST%2FA",
    expect.objectContaining({ cache: "no-store" })
  );
  expect(vi.getTimerCount()).toBe(0);
});

it.each([
  ["等待响应", 15_000, getPublicCode, "兑换码查询超时，请稍后重试"],
  ["读取 JSON", 15_000, getPublicCode, "兑换码查询超时，请稍后重试"],
  ["等待响应", 45_000, refreshPublicCode, "刷新超时，请稍后查询"],
  ["读取 JSON", 45_000, refreshPublicCode, "刷新超时，请稍后查询"],
])("%s 卡住时，%i 毫秒后取消且不重试，后续可查询", async (stage, timeoutMs, request, message) => {
  // 即便底层操作不响应 abort，调用方也应按时结束等待。
  if (stage === "等待响应") {
    fetchMock.mockReturnValueOnce(new Promise(() => {}));
  } else {
    const response = Response.json({});
    vi.spyOn(response, "json").mockReturnValue(new Promise(() => {}));
    fetchMock.mockImplementationOnce(
      () => new Promise((resolve) => setTimeout(() => resolve(response), 10_000))
    );
  }

  const settled = vi.fn();
  void request("TEST").then(settled, settled);
  const signal = fetchMock.mock.calls[0][1]?.signal;
  await vi.advanceTimersByTimeAsync(timeoutMs - 1);
  expect(settled).not.toHaveBeenCalled();
  expect(signal?.aborted).toBe(false);

  await vi.advanceTimersByTimeAsync(1);
  expect(signal?.aborted).toBe(true);
  expect(settled).toHaveBeenCalledTimes(1);
  const error = settled.mock.calls[0][0];
  expect(error).toBeInstanceOf(ApiError);
  expect(error).toMatchObject({
    status: 0,
    errorCode: "REQUEST_TIMEOUT",
    message,
  });
  expect(fetchMock).toHaveBeenCalledTimes(1);
  expect(vi.getTimerCount()).toBe(0);

  fetchMock.mockResolvedValueOnce(Response.json({ status: "unused" }));
  await expect(getPublicCode("TEST")).resolves.toEqual({ status: "unused" });
  expect(fetchMock).toHaveBeenCalledTimes(2);
  expect(fetchMock).toHaveBeenLastCalledWith(
    "/api/v1/public/codes/TEST",
    expect.objectContaining({ cache: "no-store" })
  );
});

it("保留网络错误和服务端重试提示，失败后清除计时器", async () => {
  fetchMock.mockRejectedValueOnce(new TypeError("offline")).mockResolvedValueOnce(
    Response.json(
      { error_code: "RATE_LIMITED", message: "稍后再试", retry_after_seconds: 5 },
      { status: 429 }
    )
  );
  await expect(getPublicCode("TEST")).rejects.toMatchObject({ errorCode: "NETWORK_ERROR" });
  await expect(getPublicCode("TEST")).rejects.toMatchObject({
    status: 429,
    errorCode: "RATE_LIMITED",
    retryAfterSeconds: 5,
  });
  expect(vi.getTimerCount()).toBe(0);
});

it("刷新 POST 不应用查询的超时和缓存选项", async () => {
  fetchMock.mockImplementationOnce(
    () => new Promise((resolve) => setTimeout(() => resolve(Response.json({})), 16_000))
  );
  const result = refreshPublicCode("TEST");
  expect(fetchMock).toHaveBeenCalledWith("/api/v1/public/codes/TEST/refresh", {
    method: "POST",
    signal: expect.any(AbortSignal),
  });
  await vi.advanceTimersByTimeAsync(16_000);
  await expect(result).resolves.toEqual({});
  expect(vi.getTimerCount()).toBe(0);
});

it("普通兑换 POST 超过 45 秒仍能完成，不应用刷新超时", async () => {
  const payload = { preflight_confirmed: true } as const;
  fetchMock.mockImplementationOnce(
    () => new Promise((resolve) => setTimeout(() => resolve(Response.json({})), 46_000))
  );
  const result = redeemPublicCode("TEST", payload);
  expect(fetchMock).toHaveBeenCalledWith("/api/v1/public/codes/TEST/redeem", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  await vi.advanceTimersByTimeAsync(46_000);
  await expect(result).resolves.toEqual({});
  expect(fetchMock).toHaveBeenCalledTimes(1);
});
