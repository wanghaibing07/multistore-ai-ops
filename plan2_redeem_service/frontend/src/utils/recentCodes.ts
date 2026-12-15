export const RECENT_CODES_STORAGE_KEY = "plan2_recent_redeem_codes_v1";
const MAX_RECENT_CODES = 5;

export function readRecentCodes(): string[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(RECENT_CODES_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((item): item is string => typeof item === "string" && item.trim().length >= 4)
      .slice(0, MAX_RECENT_CODES);
  } catch {
    return [];
  }
}

export function saveRecentCode(code: string): string[] {
  const normalized = code.trim();
  if (!normalized || typeof window === "undefined") return readRecentCodes();
  const next = [normalized, ...readRecentCodes().filter((item) => item !== normalized)].slice(
    0,
    MAX_RECENT_CODES
  );
  try {
    window.localStorage.setItem(RECENT_CODES_STORAGE_KEY, JSON.stringify(next));
  } catch {
    return next;
  }
  return next;
}

export function clearRecentCodes(): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.removeItem(RECENT_CODES_STORAGE_KEY);
  } catch {
    return;
  }
}
