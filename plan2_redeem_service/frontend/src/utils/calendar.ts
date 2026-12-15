import type { SkuKey } from "../types/api";
import { downloadTextFile } from "./format";

const VALIDITY_DAYS_BY_PREFIX: Array<[RegExp, number]> = [
  [/^ultra_/, 30],
  [/^gpt_plus_/, 30],
  [/^gpt_pro_/, 30],
  [/^gpt_business_slot_/, 30],
  [/^adobe_cc_/, 30],
  [/^canva_pro_/, 30],
  [/^capcut_pro_/, 30],
  [/^elevenlabs_/, 30],
  [/^claude_api_/, 30],
  [/^codex_api_/, 30],
];

export function inferSkuValidityDays(skuKey: SkuKey | string): number | null {
  if (typeof skuKey === "string" && skuKey.startsWith("gmail_")) {
    return null;
  }
  for (const [pattern, days] of VALIDITY_DAYS_BY_PREFIX) {
    if (pattern.test(skuKey)) return days;
  }
  return 30;
}

function formatIcsUtc(date: Date): string {
  const pad = (value: number) => String(value).padStart(2, "0");
  return (
    `${date.getUTCFullYear()}${pad(date.getUTCMonth() + 1)}${pad(date.getUTCDate())}` +
    `T${pad(date.getUTCHours())}${pad(date.getUTCMinutes())}${pad(date.getUTCSeconds())}Z`
  );
}

function escapeIcsText(raw: string): string {
  return raw
    .replace(/\\/g, "\\\\")
    .replace(/\r?\n/g, "\\n")
    .replace(/,/g, "\\,")
    .replace(/;/g, "\\;");
}

export interface RenewalIcsOptions {
  code: string;
  skuKey: SkuKey | string;
  skuTitle: string;
  deliveredAt?: string | null;
  brandName?: string;
  redeemUrl?: string;
  validityDays?: number;
  remindBeforeDays?: number;
}

export function buildRenewalIcsContent(options: RenewalIcsOptions): string | null {
  const validityDays = options.validityDays ?? inferSkuValidityDays(options.skuKey);
  if (!validityDays || validityDays <= 0) return null;

  const remindBeforeDays = Math.min(options.remindBeforeDays ?? 3, Math.max(1, validityDays - 1));
  const baseDate = options.deliveredAt ? new Date(options.deliveredAt) : new Date();
  const startAnchor = Number.isNaN(baseDate.getTime()) ? new Date() : baseDate;

  const expiryDate = new Date(startAnchor.getTime() + validityDays * 24 * 60 * 60 * 1000);
  const reminderStart = new Date(expiryDate.getTime() - remindBeforeDays * 24 * 60 * 60 * 1000);
  reminderStart.setHours(10, 0, 0, 0);
  const reminderEnd = new Date(reminderStart.getTime() + 30 * 60 * 1000);

  const now = new Date();
  const expiryDateLabel = `${expiryDate.getFullYear()}-${String(expiryDate.getMonth() + 1).padStart(2, "0")}-${String(expiryDate.getDate()).padStart(2, "0")}`;
  const summary = `【到期续费提醒】${options.skuTitle}`;
  const descLines = [
    `商品：${options.skuTitle}`,
    `兑换码：${options.code}`,
    `预计到期日：${expiryDateLabel}（提前 ${remindBeforeDays} 天提醒）`,
    options.redeemUrl ? `提货详情页：${options.redeemUrl}` : "",
    options.brandName ? `来源：${options.brandName}` : "",
    "温馨提示：请按需提前备份重要会话/资料并决定是否续费。",
  ].filter(Boolean);

  const uid = `renewal-${options.code.replace(/[^A-Za-z0-9_-]/g, "")}@redeem.local`;
  return [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//AI Self-Service Redeem//Renewal Reminder//ZH",
    "CALSCALE:GREGORIAN",
    "METHOD:PUBLISH",
    "BEGIN:VEVENT",
    `UID:${uid}`,
    `DTSTAMP:${formatIcsUtc(now)}`,
    `DTSTART:${formatIcsUtc(reminderStart)}`,
    `DTEND:${formatIcsUtc(reminderEnd)}`,
    `SUMMARY:${escapeIcsText(summary)}`,
    `DESCRIPTION:${escapeIcsText(descLines.join("\n"))}`,
    "BEGIN:VALARM",
    "ACTION:DISPLAY",
    `DESCRIPTION:${escapeIcsText(`${options.skuTitle} 预计于 ${expiryDateLabel} 到期`)}`,
    "TRIGGER:-PT0M",
    "END:VALARM",
    "END:VEVENT",
    "END:VCALENDAR",
    "",
  ].join("\r\n");
}

export function downloadRenewalIcs(options: RenewalIcsOptions): boolean {
  const content = buildRenewalIcsContent(options);
  if (!content) return false;
  const safeCode = options.code.replace(/[^A-Za-z0-9_-]/g, "").slice(0, 32) || "order";
  downloadTextFile(`renewal-reminder-${safeCode}.ics`, content, "text/calendar;charset=utf-8");
  return true;
}
