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

export async function getPublicCode(code: string): Promise<PublicCodeResponse> {
  return requestJson<PublicCodeResponse>(`/api/v1/public/codes/${encodeURIComponent(code)}`);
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
  return requestJson<PublicCodeResponse>(
    `/api/v1/public/codes/${encodeURIComponent(code)}/refresh`,
    { method: "POST" }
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
