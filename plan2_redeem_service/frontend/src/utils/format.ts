import type { AuditEventItem, Channel, CodeStatus, ProductType, SkuKey, WarrantyStatus } from "../types/api";

export type Tone = "neutral" | "info" | "warning" | "success" | "danger";

export const ALL_SKU_OPTIONS: Array<{ value: SkuKey; label: string; shortLabel: string }> = [
  { value: "ultra_shared_slot", label: "Google Ultra x20 共享车位", shortLabel: "共享车位" },
  {
    value: "ultra_shared_slot_random",
    label: "Google Ultra x20 共享车位（随机积分）",
    shortLabel: "共享车位（随机积分）",
  },
  { value: "ultra_exclusive_admin", label: "Google Ultra x20 独享整组（管理员版）", shortLabel: "独享整组" },
  { value: "ultra_exclusive_admin_2m", label: "Google Ultra x20 独享整组（2个月管理员版）", shortLabel: "独享整组（2个月）" },
  { value: "gpt_plus_apple", label: "ChatGPT Plus 成品号（iOS直充·30天双保）", shortLabel: "GPT Plus（iOS）" },
  { value: "gpt_plus_ggpay", label: "ChatGPT Plus 成品号（GGPay直充·30天双保）", shortLabel: "GPT Plus（GGPay）" },
  { value: "gpt_pro_100", label: "ChatGPT Pro 100 成品号（24h配号·7天双保）", shortLabel: "GPT Pro 100" },
  { value: "gmail_ytb_trial", label: "Gmail 稳定号（含YTB试用·24h首登保）", shortLabel: "Gmail（含YTB试用）" },
  { value: "gmail_new_recovery", label: "Gmail 独立新号（全设备可登·24h首登保）", shortLabel: "Gmail（独立新号）" },
  { value: "gmail_multi_trial", label: "Gmail 稳定号（多订阅试用·24h首登保）", shortLabel: "Gmail（多试用）" },
  { value: "gmail_old_ytb_trial", label: "Gmail 老号 201X-202X（含YTB试用·24h首登保）", shortLabel: "Gmail（老号YTB）" },
  { value: "capcut_pro_30d", label: "CapCut Pro 成品号（30天全保·个人版）", shortLabel: "CapCut Pro 30天" },
];

export function isExclusiveUltraSku(skuKey: SkuKey | string | null | undefined): boolean {
  return skuKey === "ultra_exclusive_admin" || skuKey === "ultra_exclusive_admin_2m";
}

export function isExclusiveUltra2mSku(skuKey: SkuKey | string | null | undefined): boolean {
  return skuKey === "ultra_exclusive_admin_2m";
}

export function isChatGptSku(skuKey: SkuKey | string | null | undefined): boolean {
  return typeof skuKey === "string" && skuKey.startsWith("gpt_");
}

export function isGmailSku(skuKey: SkuKey | string | null | undefined): boolean {
  return typeof skuKey === "string" && skuKey.startsWith("gmail_");
}

export function isCapCutSku(skuKey: SkuKey | string | null | undefined): boolean {
  return typeof skuKey === "string" && skuKey.startsWith("capcut_");
}

export function isDirectAccountSku(
  skuKey: SkuKey | string | null | undefined,
  productType?: ProductType | null
): boolean {
  if (!skuKey) return false;
  if (isExclusiveUltraSku(skuKey)) return false;
  if (skuKey.startsWith("gpt_") || skuKey.startsWith("gmail_") || skuKey.startsWith("capcut_")) return true;
  return productType === "account";
}

export interface StatusMeta {
  label: string;
  tone: Tone;
}

export function getCodeStatusMeta(status: CodeStatus): StatusMeta {
  switch (status) {
    case "unused":
      return { label: "待提货", tone: "neutral" };
    case "validating":
      return { label: "核对中", tone: "info" };
    case "purchasing":
      return { label: "正在下单", tone: "info" };
    case "waiting_fulfillment":
      return { label: "排队拉人中", tone: "warning" };
    case "delivered_pending_warranty":
      return { label: "已发商店邮箱 · 待交保修", tone: "info" };
    case "completed":
      return { label: "已完成", tone: "success" };
    case "needs_manual_review":
      return { label: "需人工处理", tone: "danger" };
    case "revoked":
      return { label: "已作废", tone: "neutral" };
  }
}

export function getWarrantyStatusMeta(status: WarrantyStatus | null): StatusMeta {
  switch (status) {
    case "pending":
      return { label: "待交保修", tone: "warning" };
    case "submitted":
      return { label: "已交保修 · 待你报备", tone: "warning" };
    case "registered_upstream":
      return { label: "已向官方报备", tone: "success" };
    default:
      return { label: "-", tone: "neutral" };
  }
}

export function getOrderDisplayStatusMeta(item: {
  sku_key: SkuKey;
  status: CodeStatus;
  warranty_status?: WarrantyStatus | null;
  external_order_id?: string | null;
  is_dispatched?: boolean;
}): StatusMeta {
  if (item.status === "unused") {
    const isDispatched =
      typeof item.is_dispatched === "boolean"
        ? item.is_dispatched
        : Boolean(item.external_order_id && item.external_order_id.trim());
    if (!isDispatched) {
      return { label: "在库存", tone: "neutral" };
    }
    return { label: "已发出待提货", tone: "info" };
  }
  if (isExclusiveUltraSku(item.sku_key)) {
    if (item.status === "validating" || item.status === "purchasing") {
      return { label: "正在出货", tone: "info" };
    }
    if (item.status === "delivered_pending_warranty") {
      return { label: "已发商店邮箱 · 待交保修", tone: "info" };
    }
    if (item.status === "completed") {
      if (item.warranty_status === "registered_upstream") {
        return { label: "已完成 · 已报备", tone: "success" };
      }
      if (item.warranty_status === "submitted") {
        return { label: "买家已交保修 · 待你报备", tone: "warning" };
      }
      return { label: "已完成", tone: "success" };
    }
  }
  if (isDirectAccountSku(item.sku_key)) {
    if (item.status === "validating" || item.status === "purchasing") {
      return { label: "正在出号", tone: "info" };
    }
    if (item.status === "waiting_fulfillment") {
      return { label: "等待配号出货", tone: "warning" };
    }
    if (item.status === "completed") {
      return { label: "已出号完成", tone: "success" };
    }
  }
  return getCodeStatusMeta(item.status);
}

export function getUpstreamStatusLabel(status: string | null | undefined): string {
  if (!status) return "未下单";
  switch (status.trim().toLowerCase()) {
    case "paid":
      return "上游已收款";
    case "waiting_seller":
    case "pending":
    case "processing":
      return "等上游交付";
    case "delivered":
      return "上游已发货";
    case "completed":
      return "上游已完成";
    case "cancelled":
    case "canceled":
      return "上游已取消";
    case "refunded":
      return "上游已退款";
    default:
      return status;
  }
}

const STATUS_LABELS: Record<string, string> = {
  unused: "待提货",
  in_stock: "在库存",
  dispatched_unused: "已发出待提货",
  validating: "核对中",
  purchasing: "正在下单",
  waiting_fulfillment: "排队拉人中",
  delivered_pending_warranty: "已发商店邮箱 · 待交保修",
  pending_warranty_ack: "买家已交保修 · 待你报备",
  manual_attention: "需人工处理",
  completed: "已完成",
  needs_manual_review: "需人工处理",
  revoked: "已作废",
};

export function getRawStatusLabel(status: string | null | undefined): string {
  if (!status) return "";
  return STATUS_LABELS[status] || status;
}

function translateAuditReason(rawReason: string): { title?: string; detail: string } {
  const reason = (rawReason || "").trim();
  if (!reason) return { detail: "状态已更新" };

  if (reason.startsWith("admin_retry:")) {
    const note = reason.slice("admin_retry:".length).trim();
    return { title: "商家手动重试", detail: note ? `重新向上游下单（备注：${note}）` : "重新向上游下单" };
  }
  if (reason === "admin_retry_16688_merchant_verified" || reason.startsWith("admin_retry_16688_merchant_verified:")) {
    const note = reason.slice("admin_retry_16688_merchant_verified".length + 1).trim();
    return { title: "商家人工核验后重试", detail: note || "16688 OpenAPI 暂停，商家在后台核验订单后续单" };
  }
  if (reason.startsWith("admin_retry_failed:")) {
    const sub = reason.slice("admin_retry_failed:".length).trim();
    const mapped = translateAuditReason(sub).detail;
    return { title: "重试没通过", detail: `重新下单被拦下：${mapped}` };
  }
  if (reason === "admin_reset_unused" || reason.startsWith("admin_reset_unused:")) {
    const note = reason.startsWith("admin_reset_unused:")
      ? reason.slice("admin_reset_unused:".length).trim()
      : "";
    return {
      title: "商家已退回待提货",
      detail: note
        ? `已重置为未使用，买家可用原码重新提交（备注：${note}）`
        : "已重置为未使用，买家可用原兑换码重新提交",
    };
  }
  if (reason === "auto_reset_low_balance" || reason.startsWith("auto_reset_low_balance:")) {
    const note = reason.startsWith("auto_reset_low_balance:")
      ? reason.slice("auto_reset_low_balance:".length).trim()
      : "";
    return {
      title: "余额恢复自动退回待提货",
      detail: note
        ? `检测到钱包余额充足，已自动重置为未使用让买家原码重交（${note}）`
        : "检测到钱包余额充足，已自动重置为未使用，买家可用原兑换码重新提交",
    };
  }
  if (reason === "exclusive_activated" || reason.startsWith("exclusive_activated:")) {
    const note = reason.startsWith("exclusive_activated:")
      ? reason.slice("exclusive_activated:".length).trim()
      : "";
    return {
      title: "商家已标记进组生效",
      detail: note
        ? `已确认独享家庭组进组生效，买家端等待页已收起（备注：${note}）`
        : "已确认独享家庭组进组生效，买家端等待页已自动收起",
    };
  }
  if (
    reason === "exclusive_activation_reverted" ||
    reason.startsWith("exclusive_activation_reverted:")
  ) {
    const note = reason.startsWith("exclusive_activation_reverted:")
      ? reason.slice("exclusive_activation_reverted:".length).trim()
      : "";
    return {
      title: "已撤销进组生效标记",
      detail: note
        ? `已撤销独享进组生效标记，买家端恢复展示等待引导（备注：${note}）`
        : "已撤销独享进组生效标记，买家端恢复展示等待引导",
    };
  }

  switch (reason) {
    case "canboso_order_cancelled":
    case "canboso_purchase_cancelled":
      return { title: "上游订单已终止", detail: "请核对钱包是否收到退款，并跟进买家交付" };
    case "CHANNEL16688_OPENAPI_PAUSED":
      return { detail: "16688 暂停 OpenAPI，待商家核验" };
    case "upstream_purchase_unconfirmed":
      return { title: "上游下单待核对", detail: "Canboso 没有返回订单号，原请求已保留" };
    case "issued":
      return { title: "生成兑换码", detail: "已建好兑换码，等买家打开链接提货" };
    case "issued_16688_import_uncertain":
      return { title: "16688 库存导入待核对", detail: "兑换码已生成，待确认 16688 是否已完整导入本批库存" };
    case "agiso_card_pool_push":
      return { title: "推送至阿奇索库存", detail: "已入库等待自动发卡" };
    case "agiso_card_bound":
      return { title: "阿奇索自动发卡", detail: "已绑定淘宝订单号，等待买家提货" };
    case "qianniu_agiso_backfill":
      return { title: "补录淘宝订单号", detail: "已根据千牛与阿奇索核对结果补齐外部单号" };
    case "redeem_claimed":
      return { title: "买家发起提货", detail: "买家点了确认提货，系统开始向上游下单" };
    case "exclusive_delivered":
      return { title: "发出商店邮箱", detail: "上游已秒发商店套餐邮箱，等买家建家庭组并交保修" };
    case "exclusive_order_accepted":
      return {
        title: "上游已接单（独享）",
        detail: "正在排队出号，一般 3-7 小时最晚 24 小时",
      };
    case "shared_order_accepted":
      return { title: "上游已接单", detail: "开始排队拉买家进家庭组（一般 3-7 小时，最晚 24 小时）" };
    case "shared_poll":
      return { title: "刷新过一次进度", detail: "上游还在排队拉人中，继续等就行" };
    case "exclusive_poll":
      return { title: "刷新过一次进度", detail: "上游还在排队分配独立会员邮箱中，继续等就行" };
    case "shared_fulfillment_completed":
      return { title: "拉人完成", detail: "上游确认已发出家庭组邀请，这单完成了" };
    case "direct_account_delivered":
      return { title: "成品号已出货", detail: "上游已交付完整登录信息，订单自动完成" };
    case "direct_account_order_accepted":
      return { title: "上游已接单配号", detail: "上游已收款受理，正在等待配号交付" };
    case "direct_account_poll":
      return { title: "刷新过一次配号进度", detail: "上游还在配号中，系统会继续自动轮询" };
    case "UPSTREAM_EMPTY_DELIVERY":
    case "direct_account_empty_delivery":
    case "admin_poll_empty_delivery":
      return { title: "上游返回空交付", detail: "上游标记完成但未返回账密信息，已暂停待人工核对" };
    case "warranty_submitted":
      return { title: "买家交了保修", detail: "已收到买家家庭组主邮箱" };
    case "warranty_auto_forwarded":
      return {
        title: "TG 自动报备成功",
        detail: "系统已通过 Telegram 私聊向官方发送越南语报备并标记完成",
      };
    case "warranty_tg_forward_failed":
      return {
        title: "TG 自动报备失败",
        detail: "Telegram 自动发送失败，已发邮件告警并转入待人工处理",
      };
    case "warranty_ack":
      return { title: "已向官方报备", detail: "你已把买家保修信息发给上游并标记完成" };
    case "16688_goods_missing":
      return { title: "缺 16688 商品号", detail: "还没填 16688 商品编号，已退回待提货" };
    case "16688_unavailable":
      return { title: "16688 连不上", detail: "校验订单时 16688 接口异常，先转人工处理" };
    case "16688_openapi_paused_auto_purchase":
      return {
        title: "16688 暂停期间进入采购检查（旧流程）",
        detail: "OpenAPI 暂停时按旧流程继续检查 Canboso 价格、库存和余额，订单与兑换码的归属核验情况未明确记录。",
      };
    case "16688_openapi_paused_verified_sale":
      return {
        title: "16688 售出记录已匹配",
        detail: "OpenAPI 暂停时，系统确认此兑换码与已核验的 16688 售出订单匹配，随后继续检查 Canboso 价格、库存和余额。",
      };
    case "16688_openapi_unavailable_code_purchase":
      return { title: "16688 接口不可用，已通过兑换码核验", detail: "根据系统中的有效未使用兑换码继续检查 Canboso 价格、库存和余额。" };
    case "16688_platform_sale_rejected":
      return { title: "16688 交易暂不可提货", detail: "平台返回交易已关闭、退款或存在投诉，暂缓提货。" };
    case "16688_confirmed_sale_replacement_issued":
      return { title: "已签发补发码", detail: "补发码已绑定商家核实的原交易，由买家首次提交后履约。" };
    case "channel16688_sold_sync":
      return { title: "已同步 16688 售出订单", detail: "已根据 16688 售出记录将订单号绑定到兑换码" };
    case "channel16688_order_verified":
      return { title: "16688 订单实时核验通过", detail: "已将核验通过的订单号绑定到兑换码" };
    case "16688_order_rejected_live":
      return { title: "16688 订单实时核验未通过", detail: "16688 接口返回订单不符合提货条件，已拦下这次提货" };
    case "16688_verification_pending":
      return { title: "16688 暂无法核对", detail: "当时未能完成订单核验，兑换码已退回待提货" };
    case "admin_manual_canboso_purchase_16688_api_paused":
      return { title: "16688 暂停期间商家手动采购", detail: "OpenAPI 暂停时，商家手动发起 Canboso 采购。请结合售出记录核对订单归属。" };
    case "16688_platform_resold_redeemed_code":
      return { title: "16688 售出记录与已有履约冲突", detail: "平台售出的兑换码已有履约记录，需核对历史交付" };
    case "16688_consumed_unsold_stock":
      return { title: "16688 未售库存出现提货记录", detail: "未售库存中的兑换码已有提货记录，需核对历史交付" };
    case "16688_recipient_disputed":
    case "CHANNEL16688_RECIPIENT_DISPUTED":
      return { title: "收邀请邮箱有争议", detail: "原链接已隐藏收件信息，保留原 Canboso 订单和采购记录" };
    case "16688_order_not_eligible":
      return { title: "订单不能提货", detail: "16688 订单与兑换码的匹配或订单状态未通过核对，兑换码已退回待提货" };
    case "PRICE_LIMIT_EXCEEDED":
      return { title: "进价超上限了", detail: "上游涨价超过你设的最高成本，已自动暂停下单" };
    case "LOW_BALANCE":
    case "INSUFFICIENT_BALANCE":
      return { title: "上游余额不够", detail: "Canboso 账户余额不足，请充值后再点重试" };
    case "OUT_OF_STOCK":
    case "UPSTREAM_OUT_OF_STOCK":
      return { title: "上游暂时没货", detail: "Canboso 当前断货，已转人工等补货" };
    case "upstream_timeout":
    case "UPSTREAM_TIMEOUT":
      return { title: "上游响应超时", detail: "下单时没收到回执，请先去上游核实别重复扣款" };
    case "upstream_error":
    case "UPSTREAM_ERROR":
      return { title: "上游接口报错", detail: "调上游接口出错，已转人工核查" };
    case "poll_upstream_error":
      return { title: "查进度暂时失败", detail: "本次查上游出错，稍后会自动再查" };
    case "fulfillment_over_24h":
    case "FULFILLMENT_TIMEOUT":
      return { title: "超 24 小时未完成", detail: "排队超 24 小时还没拉人，已转人工跟进" };
    case "admin_retry":
      return { title: "商家手动重试", detail: "重新向上游发起下单" };
    case "retention_reminder_renewal":
      return {
        title: "已发续费提醒邮件",
        detail: "商家已向该独享老客发送到期续费与推荐返现提醒邮件",
      };
    case "retention_reminder_renewal:forced":
      return {
        title: "已重发续费提醒邮件",
        detail: "商家强制重发了独享到期续费与推荐返现提醒邮件",
      };
    case "retention_reminder_renewal:dry_run":
      return {
        title: "已模拟续费提醒（dry_run）",
        detail: "演练模式记录了独享续费提醒邮件，未连接真实 SMTP",
      };
    case "retention_reminder_renewal_forced:dry_run":
      return {
        title: "已模拟重发续费提醒（dry_run）",
        detail: "演练模式记录了强制重发续费提醒邮件，未连接真实 SMTP",
      };
    case "retention_reminder_upgrade":
      return {
        title: "已发升独享提醒邮件",
        detail: "商家已向该拼车老客发送升级独享整组说明邮件",
      };
    case "retention_reminder_upgrade:forced":
      return {
        title: "已重发升独享提醒邮件",
        detail: "商家强制重发了升级独享整组提醒邮件",
      };
    case "retention_reminder_upgrade:dry_run":
      return {
        title: "已模拟升独享提醒（dry_run）",
        detail: "演练模式记录了拼车升独享提醒邮件，未连接真实 SMTP",
      };
    case "retention_reminder_upgrade_forced:dry_run":
      return {
        title: "已模拟重发升独享提醒（dry_run）",
        detail: "演练模式记录了强制重发升独享提醒邮件，未连接真实 SMTP",
      };
    default:
      return { detail: reason };
  }
}

export function formatAuditEvent(event: AuditEventItem): { title: string; detail: string } {
  const translated = translateAuditReason(event.reason);
  if (translated.title) {
    return { title: translated.title, detail: translated.detail };
  }
  if (event.to_status === "revoked") {
    return { title: "已作废兑换码", detail: translated.detail };
  }
  const fromLabel = getRawStatusLabel(event.from_status);
  const toLabel = getRawStatusLabel(event.to_status);
  if (!fromLabel || fromLabel === toLabel) {
    return { title: toLabel || "状态更新", detail: translated.detail };
  }
  return { title: `${fromLabel} → ${toLabel}`, detail: translated.detail };
}

export function formatOrderErrorMessage(
  errorCode: string | null | undefined,
  errorMessage: string | null | undefined
): string {
  const message = (errorMessage || "").trim();
  const code = (errorCode || "").trim();
  if (message) {
    const translated = translateAuditReason(message);
    if (translated.title) {
      return translated.detail;
    }
    return message;
  }
  if (code) {
    const translated = translateAuditReason(code);
    if (translated.title) {
      return translated.detail;
    }
  }
  return "这笔订单遇到问题暂停了，请核对后再处理";
}

export function getChannelLabel(channel: Channel | string): string {
  if (channel === "16688") return "16688";
  if (channel === "ldxp") return "链动小铺";
  if (channel === "taobao") return "淘宝";
  return channel;
}

export function getSkuShortLabel(skuKey: SkuKey | string): string {
  switch (skuKey) {
    case "ultra_exclusive_admin":
      return "独享整组";
    case "ultra_exclusive_admin_2m":
      return "独享整组（2个月）";
    case "ultra_shared_slot_random":
      return "共享车位（随机积分）";
    case "ultra_shared_slot":
      return "共享车位";
    case "gpt_plus_apple":
      return "GPT Plus（iOS）";
    case "gpt_plus_ggpay":
      return "GPT Plus（GGPay）";
    case "gpt_pro_100":
      return "GPT Pro 100";
    case "gmail_ytb_trial":
      return "Gmail（含YTB试用）";
    case "gmail_new_recovery":
      return "Gmail（独立新号）";
    case "gmail_multi_trial":
      return "Gmail（多试用）";
    case "gmail_old_ytb_trial":
      return "Gmail（老号YTB）";
    case "capcut_pro_30d":
      return "CapCut Pro 30天";
    default:
      return skuKey;
  }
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
    textarea.setAttribute("readonly", "true");
    textarea.style.position = "fixed";
    textarea.style.left = "-9999px";
    textarea.style.top = "0";
    document.body.appendChild(textarea);
    textarea.select();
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
