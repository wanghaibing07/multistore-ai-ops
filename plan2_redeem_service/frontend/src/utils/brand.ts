import type { Channel } from "../types/api";

export const SELF_BRAND_NAME = "瑕蝶 AI 自助提货";
export const SELF_BRAND_SHORT = "瑕蝶 AI";
export const AGENT_WHITELABEL_NAME = "AI 自助提货中心";
export const AGENT_WHITELABEL_SHORT = "自助提货";
export const AGENT_CHANNEL_LABEL = "合作渠道";
export const ADMIN_WORKSPACE_NAME = "全品类自助提货运营工作台";

export interface BuyerBrandContext {
  isAgent: boolean;
  brandName: string;
  shortName: string;
  channelLabel: string;
  supportRoleLabel: string;
  allowSelfWechat: boolean;
}

export function isAgentChannel(channel: Channel | string | null | undefined): boolean {
  return channel === "agent";
}

export function resolveBuyerBrand(channel?: Channel | string | null): BuyerBrandContext {
  if (!channel || isAgentChannel(channel)) {
    return {
      isAgent: true,
      brandName: AGENT_WHITELABEL_NAME,
      shortName: AGENT_WHITELABEL_SHORT,
      channelLabel: AGENT_CHANNEL_LABEL,
      supportRoleLabel: "购买渠道客服",
      allowSelfWechat: false,
    };
  }
  return {
    isAgent: false,
    brandName: SELF_BRAND_NAME,
    shortName: SELF_BRAND_SHORT,
    channelLabel:
      channel === "16688"
        ? "16688"
        : channel === "ldxp"
          ? "链动小铺"
          : channel === "taobao"
            ? "淘宝"
            : "自营渠道",
    supportRoleLabel: "店铺客服",
    allowSelfWechat: true,
  };
}

export function sanitizeBuyerSupportWechat(
  channel: Channel | string | null | undefined,
  supportWechat?: string | null
): string {
  if (!channel || isAgentChannel(channel)) return "";
  return (supportWechat || "").trim();
}
