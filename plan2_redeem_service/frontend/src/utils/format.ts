import type {
  Channel,
  FulfillmentFlow,
  ProductType,
  SkuKey,
} from "../types/api";
import {
  ALL_SKU_KEYS,
  SKU_PROFILES,
  isKnownSkuKey,
  resolveFulfillmentFlow,
} from "./skuProfiles";

export type Tone = "neutral" | "info" | "warning" | "success" | "danger";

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

export function isChatGptSku(skuKey: SkuKey | string | null | undefined): boolean {
  return skuKey === "gpt_plus_apple" || skuKey === "gpt_plus_ggpay" || skuKey === "gpt_pro_100";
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

export function downloadTextFile(filename: string, content: string): void {
  const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  URL.revokeObjectURL(url);
}
