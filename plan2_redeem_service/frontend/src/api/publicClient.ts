import type {
  ApiErrorEnvelope,
  PublicCodeResponse,
  RecheckPublicCodeRequest,
  RedeemDirectAccountRequest,
  RedeemExclusiveRequest,
  RedeemSlotRequest,
  SubmitPublicWarrantyRequest,
} from "../types/api";

export class ApiError extends Error {
  status: number;
  errorCode: string;
  retryAfterSeconds?: number;

  constructor(status: number, errorCode: string, message: string, retryAfterSeconds?: number) {
    super(message);
    this.status = status;
    this.errorCode = errorCode;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

export async function requestJson<T>(url: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, init);
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", "无法连接服务器，请检查网络或确认后端服务已启动");
  }

  const contentType = response.headers.get("content-type") || "";
  const isJson = contentType.includes("application/json");
  const body = isJson ? ((await response.json()) as unknown) : null;

  if (!response.ok) {
    const raw = body as
      | (Partial<ApiErrorEnvelope> & {
          detail?: Partial<ApiErrorEnvelope> | string | Array<{ msg?: string }>;
        })
      | null;
    let errorCode = raw?.error_code;
    let message = raw?.message;
    let retryAfterRaw: unknown = raw?.retry_after_seconds;

    if ((!errorCode || !message) && raw?.detail) {
      if (typeof raw.detail === "string") {
        message = message || raw.detail;
      } else if (Array.isArray(raw.detail)) {
        const firstMsg = raw.detail.find((item) => item?.msg)?.msg;
        if (firstMsg) message = message || firstMsg;
        errorCode = errorCode || "VALIDATION_ERROR";
      } else {
        errorCode = errorCode || raw.detail.error_code;
        message = message || raw.detail.message;
        if (retryAfterRaw === undefined) {
          retryAfterRaw = raw.detail.retry_after_seconds;
        }
      }
    } else if (
      retryAfterRaw === undefined &&
      raw?.detail &&
      typeof raw.detail === "object" &&
      !Array.isArray(raw.detail)
    ) {
      retryAfterRaw = raw.detail.retry_after_seconds;
    }

    const retryAfterSeconds =
      typeof retryAfterRaw === "number" && Number.isFinite(retryAfterRaw) && retryAfterRaw > 0
        ? retryAfterRaw
        : undefined;

    throw new ApiError(
      response.status,
      errorCode || `HTTP_${response.status}`,
      message || `请求失败（HTTP ${response.status}）`,
      retryAfterSeconds
    );
  }

  return body as T;
}

const PUBLIC_CODE_TIMEOUT_MS = 15_000;
const REFRESH_PUBLIC_CODE_TIMEOUT_MS = 45_000;

async function requestPublicCodeWithTimeout(
  url: string,
  init: RequestInit,
  timeoutMs: number,
  timeoutMessage: string
): Promise<PublicCodeResponse> {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<never>((_, reject) => {
    timer = setTimeout(() => {
      reject(new ApiError(0, "REQUEST_TIMEOUT", timeoutMessage));
      controller.abort();
    }, timeoutMs);
  });

  try {
    // 等待响应和读取响应体共用一个期限，即使底层忽略取消信号也能结束等待。
    return await Promise.race([
      requestJson<PublicCodeResponse>(url, { ...init, signal: controller.signal }),
      timeout,
    ]);
  } finally {
    clearTimeout(timer);
  }
}

export async function getPublicCode(code: string): Promise<PublicCodeResponse> {
  return requestPublicCodeWithTimeout(
    `/api/v1/public/codes/${encodeURIComponent(code)}`,
    { cache: "no-store" },
    PUBLIC_CODE_TIMEOUT_MS,
    "兑换码查询超时，请稍后重试"
  );
}

export async function redeemPublicCode(
  code: string,
  payload: RedeemSlotRequest | RedeemExclusiveRequest | RedeemDirectAccountRequest
): Promise<PublicCodeResponse> {
  return requestJson<PublicCodeResponse>(
    `/api/v1/public/codes/${encodeURIComponent(code)}/redeem`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
}

export async function refreshPublicCode(code: string): Promise<PublicCodeResponse> {
  return requestPublicCodeWithTimeout(
    `/api/v1/public/codes/${encodeURIComponent(code)}/refresh`,
    { method: "POST" },
    REFRESH_PUBLIC_CODE_TIMEOUT_MS,
    "刷新超时，请稍后查询"
  );
}

export async function recheckPublicCode(
  code: string,
  payload: RecheckPublicCodeRequest
): Promise<PublicCodeResponse> {
  return requestJson<PublicCodeResponse>(
    `/api/v1/public/codes/${encodeURIComponent(code)}/recheck`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
}

export async function submitPublicWarranty(
  code: string,
  payload: SubmitPublicWarrantyRequest
): Promise<PublicCodeResponse> {
  return requestJson<PublicCodeResponse>(
    `/api/v1/public/codes/${encodeURIComponent(code)}/warranty`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
}
