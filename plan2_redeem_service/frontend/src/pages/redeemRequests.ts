import type { PublicCodeResponse } from "../types/api";
import { normalizeRedeemCode } from "../utils/validation";

export type RedeemAction = "load" | "refresh" | "redeem" | "recheck" | "warranty";
type RequestKind = RedeemAction | "poll";

// Keep delivery data out of browser history. A slow navigation can always reload from the API.
let sequence = 0;
let prefetch: { id: number; record: PublicCodeResponse; expires: number } | null = null;

export function stageRedeemLookup(record: PublicCodeResponse | null) {
  prefetch = null;
  if (!record) return undefined;
  const id = ++sequence;
  prefetch = { id, record, expires: Date.now() + 5000 };
  setTimeout(() => {
    if (prefetch?.id === id) prefetch = null;
  }, 5000);
  return { lookupId: id };
}

export function readRedeemLookup(code: string, id: unknown) {
  return prefetch && prefetch.id === id && Date.now() < prefetch.expires &&
    isRecordForCode(code, prefetch.record) ? prefetch.record : null;
}

export function isRecordForCode(
  code: string,
  record: PublicCodeResponse | null | undefined
): record is PublicCodeResponse {
  return Boolean(
    code &&
      typeof record?.code === "string" &&
      normalizeRedeemCode(record.code) === code &&
      record.fulfillment
  );
}

export function createRedeemRequests(
  code: string,
  commit: (record: PublicCodeResponse, kind: RequestKind) => void,
  setPending: (action: RedeemAction | null) => void
) {
  let current: { kind: RequestKind } | null = null;

  async function run(
    kind: RequestKind,
    request: () => Promise<PublicCodeResponse>,
    onSuccess: ((record: PublicCodeResponse) => void) | undefined,
    onError: (error: unknown) => void | Promise<void>,
    replacePoll = false
  ) {
    // Only background reads can be superseded. In particular /refresh is a POST.
    if (current && (current.kind !== "poll" || (kind === "poll" && !replacePoll))) return;
    const token = { kind };
    current = token;
    if (kind !== "poll") setPending(kind);

    // Release before invoking callbacks so a conflict can immediately reload the code.
    function finish() {
      if (current !== token) return false;
      current = null;
      if (kind !== "poll") setPending(null);
      return true;
    }

    let record: PublicCodeResponse;
    try {
      record = await request();
      if (!isRecordForCode(code, record)) {
        throw new Error("未能核对兑换码信息，请重新加载。");
      }
    } catch (error) {
      if (finish()) return onError(error);
      return;
    }
    if (!finish()) return;
    commit(record, kind);
    onSuccess?.(record);
  }

  function invalidate() {
    current = null;
  }

  return { run, invalidate };
}
