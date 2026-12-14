const BASE32_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
const TWO_FACTOR_LABEL_RE = /(?:2fa|totp|双重验证|二步验证|动态码|身份验证器)/i;

export interface TotpSnapshot {
  code: string;
  remainingSeconds: number;
  periodSeconds: number;
  secret: string;
}

interface ParsedTotpConfig {
  secret: string;
  periodSeconds: number;
  digits: number;
}

export function isTwoFactorCredentialLabel(label: string | null | undefined): boolean {
  return Boolean(label && TWO_FACTOR_LABEL_RE.test(label));
}

function safeDecodeURIComponent(value: string): string | null {
  try {
    return decodeURIComponent(value);
  } catch {
    return null;
  }
}

function parsePositiveIntInRange(raw: string | null, fallback: number, min: number, max: number): number | null {
  if (raw === null || raw === "") return fallback;
  if (!/^\d+$/.test(raw)) return null;
  const parsed = Number.parseInt(raw, 10);
  if (!Number.isFinite(parsed) || parsed < min || parsed > max) return null;
  return parsed;
}

function parseTotpConfig(
  rawValue: string | null | undefined,
  defaultPeriodSeconds: number = 30,
  defaultDigits: number = 6
): ParsedTotpConfig | null {
  const trimmed = (rawValue || "").trim();
  if (!trimmed) return null;

  if (/^otpauth:\/\//i.test(trimmed)) {
    if (!/^otpauth:\/\/totp\//i.test(trimmed)) {
      return null;
    }
    let secretParam: string | null = null;
    let algorithmParam: string | null = null;
    let digitsParam: string | null = null;
    let periodParam: string | null = null;
    try {
      const parsed = new URL(trimmed);
      secretParam = parsed.searchParams.get("secret");
      algorithmParam = parsed.searchParams.get("algorithm");
      digitsParam = parsed.searchParams.get("digits");
      periodParam = parsed.searchParams.get("period");
    } catch {
      const queryIndex = trimmed.indexOf("?");
      if (queryIndex < 0) return null;
      const queryPart = trimmed.slice(queryIndex + 1).split("#", 1)[0];
      for (const pair of queryPart.split("&")) {
        if (!pair) continue;
        const eqIndex = pair.indexOf("=");
        const rawKey = eqIndex >= 0 ? pair.slice(0, eqIndex) : pair;
        const rawVal = eqIndex >= 0 ? pair.slice(eqIndex + 1) : "";
        const decodedKey = safeDecodeURIComponent(rawKey);
        const decodedVal = safeDecodeURIComponent(rawVal);
        if (decodedKey === null || decodedVal === null) return null;
        const lowerKey = decodedKey.toLowerCase();
        if (lowerKey === "secret" && secretParam === null) secretParam = decodedVal;
        else if (lowerKey === "algorithm" && algorithmParam === null) algorithmParam = decodedVal;
        else if (lowerKey === "digits" && digitsParam === null) digitsParam = decodedVal;
        else if (lowerKey === "period" && periodParam === null) periodParam = decodedVal;
      }
    }

    if (algorithmParam) {
      const normalizedAlgo = algorithmParam.replace(/[\s_-]+/g, "").toUpperCase();
      if (normalizedAlgo !== "SHA1") {
        return null;
      }
    }
    const digits = parsePositiveIntInRange(digitsParam, defaultDigits, 6, 8);
    const periodSeconds = parsePositiveIntInRange(periodParam, defaultPeriodSeconds, 1, 300);
    if (digits === null || periodSeconds === null || !secretParam) {
      return null;
    }
    const cleaned = secretParam
      .replace(/[\s-]+/g, "")
      .replace(/=+$/g, "")
      .toUpperCase();
    if (cleaned.length < 8 || cleaned.length > 128 || !/^[A-Z2-7]+$/.test(cleaned)) {
      return null;
    }
    const decoded = decodeBase32(cleaned);
    if (!decoded || decoded.byteLength < 5) {
      return null;
    }
    return { secret: cleaned, periodSeconds, digits };
  }

  if (trimmed.includes("://") || trimmed.includes("@")) {
    return null;
  }

  const tokens = trimmed.split(/[\s-]+/).filter(Boolean);
  if (tokens.length > 1) {
    if (tokens.length < 4) return null;
    if (tokens.slice(0, -1).some((tok) => tok.length !== 4)) return null;
    const lastLen = tokens[tokens.length - 1].length;
    if (lastLen !== 2 && lastLen !== 4) return null;
  }

  const compact = tokens.join("");
  if (!/^[A-Za-z2-7]+=*$/.test(compact)) {
    return null;
  }
  const body = compact.replace(/=+$/g, "");
  if (body.length < 16 || body.length > 64) {
    return null;
  }
  if (/^[2-7]+$/.test(body)) {
    return null;
  }
  const isAllUpper = body === body.toUpperCase();
  const isAllLower = body === body.toLowerCase();
  if (!isAllUpper && !isAllLower) {
    return null;
  }
  if (isAllLower && !/[2-7]/.test(body)) {
    return null;
  }

  const cleaned = body.toUpperCase();
  const decoded = decodeBase32(cleaned);
  if (!decoded || decoded.byteLength < 10) {
    return null;
  }
  return {
    secret: cleaned,
    periodSeconds: defaultPeriodSeconds,
    digits: defaultDigits,
  };
}

export function extractTotpSecret(rawValue: string | null | undefined): string | null {
  return parseTotpConfig(rawValue)?.secret ?? null;
}

export function isWebCryptoTotpSupported(): boolean {
  return Boolean(
    typeof globalThis !== "undefined" &&
      globalThis.crypto &&
      globalThis.crypto.subtle &&
      typeof globalThis.crypto.subtle.importKey === "function" &&
      typeof globalThis.crypto.subtle.sign === "function"
  );
}

function decodeBase32(normalized: string): ArrayBuffer | null {
  let bits = 0;
  let value = 0;
  const bytes: number[] = [];

  for (let idx = 0; idx < normalized.length; idx += 1) {
    const charIndex = BASE32_ALPHABET.indexOf(normalized[idx]);
    if (charIndex < 0) return null;
    value = (value << 5) | charIndex;
    bits += 5;
    if (bits >= 8) {
      bytes.push((value >>> (bits - 8)) & 0xff);
      bits -= 8;
    }
  }

  if (bytes.length === 0) return null;
  const buffer = new ArrayBuffer(bytes.length);
  new Uint8Array(buffer).set(bytes);
  return buffer;
}

export async function generateTotpSnapshot(
  rawValue: string | null | undefined,
  nowMs: number = Date.now(),
  periodSeconds: number = 30,
  digits: number = 6
): Promise<TotpSnapshot | null> {
  if (!isWebCryptoTotpSupported()) return null;
  const config = parseTotpConfig(rawValue, periodSeconds, digits);
  if (!config) return null;

  const { secret, periodSeconds: effectivePeriod, digits: effectiveDigits } = config;
  const keyBuffer = decodeBase32(secret);
  if (!keyBuffer) return null;

  try {
    const epochSeconds = Math.floor(nowMs / 1000);
    const counter = Math.floor(epochSeconds / effectivePeriod);
    const remainingSeconds = effectivePeriod - (epochSeconds % effectivePeriod);

    const counterBuffer = new ArrayBuffer(8);
    const counterView = new DataView(counterBuffer);
    counterView.setUint32(0, Math.floor(counter / 0x100000000), false);
    counterView.setUint32(4, counter >>> 0, false);

    const cryptoKey = await globalThis.crypto.subtle.importKey(
      "raw",
      keyBuffer,
      { name: "HMAC", hash: "SHA-1" },
      false,
      ["sign"]
    );
    const signature = await globalThis.crypto.subtle.sign("HMAC", cryptoKey, counterBuffer);
    const hmac = new Uint8Array(signature);
    if (hmac.length < 20) return null;

    const offset = hmac[hmac.length - 1] & 0x0f;
    const binary =
      (((hmac[offset] & 0x7f) << 24) |
        ((hmac[offset + 1] & 0xff) << 16) |
        ((hmac[offset + 2] & 0xff) << 8) |
        (hmac[offset + 3] & 0xff)) >>>
      0;
    const modulo = 10 ** effectiveDigits;
    const code = String(binary % modulo).padStart(effectiveDigits, "0");

    return {
      code,
      remainingSeconds,
      periodSeconds: effectivePeriod,
      secret,
    };
  } catch {
    return null;
  }
}
