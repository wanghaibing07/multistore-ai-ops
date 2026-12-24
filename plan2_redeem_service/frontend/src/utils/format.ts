import type {
  Channel,
  FulfillmentFlow,
  ProductType,
  SkuKey,
} from "../types/api";
import { AGENT_CHANNEL_LABEL } from "./brand";
import {
  ALL_SKU_KEYS,
  SKU_PROFILES,
  isKnownSkuKey,
  resolveFulfillmentFlow,
  type SkuCategory,
} from "./skuProfiles";

export type Tone = "neutral" | "info" | "warning" | "success" | "danger";

export const MAINTENANCE_SKU_KEYS = new Set<SkuKey>(["capcut_pro_30d"]);

export interface SkuCategoryMeta {
  category: SkuCategory;
  label: string;
  shortLabel: string;
}

export const SKU_CATEGORY_ORDER: SkuCategoryMeta[] = [
  { category: "google_ultra", label: "Google / Gemini 会员", shortLabel: "Google / Gemini" },
  { category: "chatgpt", label: "ChatGPT 会员与席位", shortLabel: "ChatGPT" },
  { category: "ai_api", label: "AI 开发 API 额度", shortLabel: "开发 API" },
  { category: "gmail", label: "Gmail 稳定邮箱", shortLabel: "Gmail" },
  { category: "voice_ai", label: "AI 语音 / 音乐 / 搜索", shortLabel: "语音搜索" },
  { category: "creative", label: "创意剪辑与办公", shortLabel: "创意办公" },
];

const SKU_ORDER_INDEX = new Map<string, number>(
  ALL_SKU_KEYS.map((skuKey, index) => [skuKey, index])
);

export function getSkuCategory(skuKey: SkuKey | string): SkuCategory {
  return isKnownSkuKey(skuKey) ? SKU_PROFILES[skuKey].category : "chatgpt";
}

export function getSkuCategoryLabel(category: SkuCategory): string {
  return SKU_CATEGORY_ORDER.find((entry) => entry.category === category)?.label || category;
}

export function getSkuCategoryShortLabel(category: SkuCategory): string {
  return SKU_CATEGORY_ORDER.find((entry) => entry.category === category)?.shortLabel || category;
}

export function compareSkuOrder(aKey: SkuKey | string, bKey: SkuKey | string): number {
  const aIndex = SKU_ORDER_INDEX.get(aKey) ?? Number.MAX_SAFE_INTEGER;
  const bIndex = SKU_ORDER_INDEX.get(bKey) ?? Number.MAX_SAFE_INTEGER;
  if (aIndex !== bIndex) {
    return aIndex - bIndex;
  }
  return String(aKey).localeCompare(String(bKey));
}

export function sortBySkuCategory<T>(items: T[], getKey: (item: T) => SkuKey | string): T[] {
  return [...items].sort((a, b) => compareSkuOrder(getKey(a), getKey(b)));
}

export function getSkuSpecSummary(skuKey: SkuKey | string, fullTitle?: string | null): string {
  const source = (fullTitle || (isKnownSkuKey(skuKey) ? SKU_PROFILES[skuKey].title : "")).trim();
  if (!source) return "";
  const match = source.match(/[（(]([^）)]+)[）)]/);
  if (!match) return "";
  const spec = match[1].trim();
  if (!spec || spec === getSkuShortLabel(skuKey)) return "";
  return spec;
}

export function groupBySkuCategory<T>(
  items: T[],
  getKey: (item: T) => SkuKey | string
): Array<SkuCategoryMeta & { items: T[] }> {
  const buckets = new Map<SkuCategory, T[]>();
  for (const meta of SKU_CATEGORY_ORDER) {
    buckets.set(meta.category, []);
  }
  for (const item of items) {
    const category = getSkuCategory(getKey(item));
    const bucket = buckets.get(category);
    if (bucket) {
      bucket.push(item);
    } else {
      buckets.set(category, [item]);
    }
  }
  return SKU_CATEGORY_ORDER.map((meta) => ({
    ...meta,
    items: sortBySkuCategory(buckets.get(meta.category) || [], getKey),
  })).filter((group) => group.items.length > 0);
}

export const ALL_SKU_OPTIONS: Array<{ value: SkuKey; label: string; shortLabel: string }> = ALL_SKU_KEYS.map(
  (skuKey) => ({
    value: skuKey,
    label: SKU_PROFILES[skuKey].title,
    shortLabel: SKU_PROFILES[skuKey].shortLabel,
  })
);

export function isExclusiveUltraSku(skuKey: SkuKey | string | null | undefined): boolean {
  return skuKey === "ultra_exclusive_admin";
}

export function isGoogleUltraSlotSku(
  skuKey: SkuKey | string | null | undefined,
  productType?: ProductType | null,
  fulfillmentFlow?: FulfillmentFlow | null
): boolean {
  return resolveFulfillmentFlow(skuKey, productType, fulfillmentFlow) === "google_ultra_slot";
}

export function isGenericSlotSku(
  skuKey: SkuKey | string | null | undefined,
  productType?: ProductType | null,
  fulfillmentFlow?: FulfillmentFlow | null
): boolean {
  return resolveFulfillmentFlow(skuKey, productType, fulfillmentFlow) === "generic_slot";
}

export function isSlotSku(
  skuKey: SkuKey | string | null | undefined,
  productType?: ProductType | null,
  fulfillmentFlow?: FulfillmentFlow | null
): boolean {
  const flow = resolveFulfillmentFlow(skuKey, productType, fulfillmentFlow);
  return flow === "google_ultra_slot" || flow === "generic_slot";
}

export function isGmailSku(skuKey: SkuKey | string | null | undefined): boolean {
  return typeof skuKey === "string" && skuKey.startsWith("gmail_");
}

export function isCapCutSku(skuKey: SkuKey | string | null | undefined): boolean {
  return typeof skuKey === "string" && skuKey.startsWith("capcut_");
}

export function isDirectAccountSku(
  skuKey: SkuKey | string | null | undefined,
  productType?: ProductType | null,
  fulfillmentFlow?: FulfillmentFlow | null
): boolean {
  if (!skuKey) return false;
  return resolveFulfillmentFlow(skuKey, productType, fulfillmentFlow) === "direct_account";
}

export function getChannelLabel(channel: Channel | string): string {
  if (channel === "16688") return "16688";
  if (channel === "ldxp") return "链动小铺";
  if (channel === "taobao") return "淘宝";
  if (channel === "agent") return AGENT_CHANNEL_LABEL;
  return channel;
}

export function getSkuShortLabel(skuKey: SkuKey | string): string {
  return isKnownSkuKey(skuKey) ? SKU_PROFILES[skuKey].shortLabel : skuKey;
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "-";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
    date.getHours()
  )}:${pad(date.getMinutes())}`;
}

export function formatElapsedMinutes(minutes: number | null | undefined): string {
  if (minutes === null || minutes === undefined || minutes < 0) return "-";
  if (minutes < 1) return "不到 1 分钟";
  if (minutes < 60) return `${Math.floor(minutes)} 分钟`;
  const hours = Math.floor(minutes / 60);
  const remain = Math.floor(minutes % 60);
  return remain > 0 ? `${hours} 小时 ${remain} 分钟` : `${hours} 小时`;
}

export function formatUsd(amount: number | null | undefined): string {
  if (amount === null || amount === undefined || Number.isNaN(amount)) return "-";
  return `$${amount.toFixed(2)}`;
}

export function formatFen(fen: number | null | undefined, withSymbol = true): string {
  if (fen === null || fen === undefined || Number.isNaN(fen)) return "-";
  const yuan = fen / 100;
  const formatted = yuan.toFixed(2);
  return withSymbol ? `¥${formatted}` : formatted;
}

export function formatSignedFen(fen: number | null | undefined): string {
  if (fen === null || fen === undefined || Number.isNaN(fen)) return "-";
  const sign = fen > 0 ? "+" : fen < 0 ? "-" : "";
  return `${sign}¥${(Math.abs(fen) / 100).toFixed(2)}`;
}

export function formatYuan(yuan: number | null | undefined, withSymbol = true): string {
  if (yuan === null || yuan === undefined || Number.isNaN(yuan)) return "-";
  const formatted = yuan.toFixed(2);
  return withSymbol ? `¥${formatted}` : formatted;
}

export function getAgentTierLabel(tier: string | null | undefined): string {
  switch (tier) {
    case "bronze":
      return "铜牌代理";
    case "silver":
      return "银牌代理";
    case "gold":
      return "金牌代理";
    case "vip":
      return "顶级代理";
    default:
      return tier || "标准代理";
  }
}

export function getAgentSourceLabel(source: string | null | undefined): string {
  switch (source) {
    case "portal":
      return "代理后台手动";
    case "api_agiso":
    case "agiso_custom":
      return "阿奇索·闲鱼淘宝";
    case "api_generic":
    case "partner_api":
      return "通用 API";
    case "api_ldxp":
    case "ldxp":
      return "链动小铺";
    default:
      return source || "代理直出";
  }
}

export function getLedgerEntryLabel(entryType: string | null | undefined): {
  label: string;
  tone: Tone;
} {
  switch (entryType) {
    case "recharge":
      return { label: "收款充值", tone: "success" };
    case "debit":
    case "order_debit":
      return { label: "提货扣款", tone: "info" };
    case "refund":
    case "refund_unused":
      return { label: "未用退回", tone: "warning" };
    case "adjust_credit":
    case "adjust_plus":
      return { label: "人工补差", tone: "success" };
    case "adjust_debit":
    case "adjust_minus":
      return { label: "人工扣减", tone: "danger" };
    default:
      return { label: entryType || "调账", tone: "neutral" };
  }
}

export async function copyToClipboard(text: string): Promise<boolean> {
  if (!text) return false;
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fallback below for mobile WebViews or HTTP local preview
  }

  try {
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.setAttribute("readonly", "");
    textarea.style.position = "fixed";
    textarea.style.left = "-9999px";
    textarea.style.top = "0";
    textarea.style.fontSize = "16px";
    document.body.appendChild(textarea);
    try {
      textarea.focus({ preventScroll: true });
    } catch {
      textarea.focus();
    }
    textarea.select();
    textarea.setSelectionRange(0, text.length);
    const ok = document.execCommand("copy");
    document.body.removeChild(textarea);
    return ok;
  } catch {
    return false;
  }
}

export function downloadTextFile(
  filename: string,
  content: string,
  mimeType = "text/plain;charset=utf-8"
): void {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
