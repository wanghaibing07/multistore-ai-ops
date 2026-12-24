import type {
  AuditEventItem,
  CodeStatus,
  ExclusiveTierOverride,
  FulfillmentFlow,
  ProductType,
  SkuKey,
  WarrantyStatus,
} from "../types/api";
import { getAdminSkuMeta } from "./adminSkuMeta";
import { isExclusiveUltraSku, type Tone } from "./format";
import { getSkuProfile } from "./skuProfiles";

export interface StatusMeta {
  label: string;
  tone: Tone;
}

export interface ExclusiveTierMeta {
  tier: ExclusiveTierOverride;
  label: string;
  shortLabel: string;
  tone: Tone;
}

export function getExclusiveTierMeta(
  tier: ExclusiveTierOverride | string | null | undefined
): ExclusiveTierMeta | null {
  const normalized = (tier || "").trim().toLowerCase();
  switch (normalized) {
    case "standard":
      return { tier: "standard", label: "标准档", shortLabel: "标准", tone: "neutral" };
    case "vip":
      return { tier: "vip", label: "VIP 加急档", shortLabel: "VIP 加急", tone: "info" };
    case "vip_pro":
      return { tier: "vip_pro", label: "VIP Pro 极速档", shortLabel: "VIP Pro", tone: "success" };
    default:
      return null;
  }
}

export function getExclusiveTierStrategyLabel(strategy: string | null | undefined): string {
  const normalized = (strategy || "").trim().toLowerCase();
  switch (normalized) {
    case "standard_only":
      return "仅标准档（不自动升档）";
    case "standard_then_vip":
      return "标准优先，缺货自动升 VIP 加急档";
    case "vip_first":
      return "VIP 优先，缺货自动降级标准档";
    case "vip_only":
      return "仅 VIP 加急档（不自动降级）";
    case "vip_pro_first":
      return "VIP Pro 优先，缺货依次回退 VIP / 标准档";
    case "vip_pro_only":
      return "仅 VIP Pro 极速档（不自动降级）";
    default:
      return strategy ? strategy : "VIP 优先，缺货自动降级标准档";
  }
}

export function getPrimaryExclusiveTierForStrategy(
  strategy: string | null | undefined
): ExclusiveTierOverride {
  const normalized = (strategy || "").trim().toLowerCase();
  switch (normalized) {
    case "standard_only":
    case "standard_then_vip":
      return "standard";
    case "vip_pro_first":
    case "vip_pro_only":
      return "vip_pro";
    default:
      return "vip";
  }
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
      return { label: "排队处理中", tone: "warning" };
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
  product_type?: ProductType | null;
  fulfillment_flow?: FulfillmentFlow | null;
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
      return { label: "在库待发", tone: "neutral" };
    }
    return { label: "已发出待提货", tone: "info" };
  }
  if (isExclusiveUltraSku(item.sku_key)) {
    if (item.status === "validating" || item.status === "purchasing") {
      return { label: "正在提交排队", tone: "info" };
    }
    if (item.status === "waiting_fulfillment") {
      return { label: "排队进组中", tone: "warning" };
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
  const profile = getSkuProfile(item.sku_key, item.product_type, item.fulfillment_flow);
  const adminMeta = getAdminSkuMeta(item.sku_key, item.product_type, item.fulfillment_flow);
  if (profile.fulfillmentFlow === "direct_account") {
    if (item.status === "validating" || item.status === "purchasing") {
      return { label: profile.buyerProcessingStatusLabel, tone: "info" };
    }
    if (item.status === "waiting_fulfillment") {
      return { label: adminMeta.adminWaitingStatusLabel, tone: "warning" };
    }
    if (item.status === "completed") {
      return { label: adminMeta.adminCompletedStatusLabel, tone: "success" };
    }
  }
  if (item.status === "waiting_fulfillment") {
    return { label: adminMeta.adminWaitingStatusLabel, tone: "warning" };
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
  in_stock: "在库待发",
  dispatched_unused: "已发出待提货",
  validating: "核对中",
  purchasing: "正在下单",
  waiting_fulfillment: "排队处理中",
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

const DOT_STAGE_LABELS: Record<string, string> = {
  submitted: "已提交待派单",
  queued: "已排队待处理",
  pending_dispatch: "待触发派单",
  dispatching: "发信中（待确认）",
  dispatch_failed: "首次发信失败",
  dispatched: "已发 Dot 派单邮件",
  email_dispatched: "已发 Dot 派单邮件",
  rechecking: "买家自助重核中",
  accepted: "Dot 已受理",
  pm_sent: "已发私信 / 已受理",
  ordered: "已下单，待发进组邀请",
  processing: "家庭组开通处理中",
  completed: "已完成进组",
  action_required: "待买家核对",
  manual_review: "转人工跟进中",
  payment_profile_open: "付款资料未关闭",
  invite_missing: "未收到家庭组邀请",
  failed: "发货失败",
  timeout: "等待回信超时",
};

export function getDotStageLabel(stage: string | null | undefined): string {
  const normalized = (stage || "").trim();
  if (!normalized) return "-";
  return DOT_STAGE_LABELS[normalized] ?? normalized;
}

const ERROR_CODE_SHORT_LABELS: Record<string, string> = {
  PRICE_LIMIT_EXCEEDED: "进价超上限",
  LOW_BALANCE: "上游余额不足",
  UPSTREAM_OUT_OF_STOCK: "上游暂时没货",
  UPSTREAM_STOCK_OUT: "上游暂时没货",
  UPSTREAM_TIMEOUT: "上游响应超时",
  UPSTREAM_ERROR: "上游接口报错",
  CANBOSO_ORDER_CANCELLED: "上游已取消/退款",
  CANBOSO_PURCHASE_UNCONFIRMED: "上游下单未确认",
  PURCHASING_STUCK_RECOVERY: "下单卡住自动恢复",
  FULFILLMENT_TIMEOUT: "排队超 24 小时",
  TG_BOT_DELIVERY_PENDING: "等 TG 机器人回传",
  CHANNEL16688_OPENAPI_PAUSED: "16688 接口暂停",
  CHANNEL16688_RECIPIENT_DISPUTED: "16688 收件邮箱争议",
  ORDER_NOT_ELIGIBLE: "16688 订单不符条件",
  DOT_EMAIL_SEND_FAILED: "Dot 派单发信失败",
  DOT_PAYMENT_PROFILE_OPEN: "付款资料未关闭",
  DOT_INVITE_MISSING: "未收到家庭组邀请",
  DOT_REPLY_TIMEOUT: "Dot 回信超时",
  DOT_BUYER_ACTION_REQUIRED: "需买家配合",
  DOT_FULFILLMENT_FAILED: "Dot 自动发货失败",
};

export function getErrorCodeShortLabel(code: string | null | undefined): string {
  const normalized = (code || "").trim();
  if (!normalized) return "";
  const direct = ERROR_CODE_SHORT_LABELS[normalized];
  if (direct) return direct;
  const upper = ERROR_CODE_SHORT_LABELS[normalized.toUpperCase()];
  if (upper) return upper;
  return translateAuditReason(normalized).title || normalized;
}

export function getFulfillmentProviderLabel(provider: string | null | undefined): string {
  const normalized = (provider || "").trim();
  if (normalized === "dot_email") return "Dot 邮件自动派单";
  if (normalized === "canboso") return "Canboso 直连 API";
  return normalized || "-";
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
  if (reason === "admin_dot_dispatched" || reason.startsWith("admin_dot_dispatched:")) {
    const note = reason.startsWith("admin_dot_dispatched:")
      ? reason.slice("admin_dot_dispatched:".length).trim()
      : "";
    return {
      title: "商家手动触发 Dot 派单",
      detail: note
        ? `商家手动发送/重发了 Dot 派单邮件（${note}）`
        : "商家手动发送/重发了 Dot 派单邮件，等待回执",
    };
  }
  if (reason === "admin_dot_updated" || reason.startsWith("admin_dot_updated:")) {
    const note = reason.startsWith("admin_dot_updated:")
      ? reason.slice("admin_dot_updated:".length).trim()
      : "";
    return {
      title: "商家更新 Dot 履约状态",
      detail: note
        ? `商家在后台手动补录/更新了 Dot 状态（${note}）`
        : "商家在后台手动补录/更新了 Dot 履约状态",
    };
  }
  if (reason === "dot_reply_action_required" || reason.startsWith("dot_reply_action_required:")) {
    const note = reason.startsWith("dot_reply_action_required:")
      ? reason.slice("dot_reply_action_required:".length).trim()
      : "";
    return {
      title: "Dot 回执提示需买家核对",
      detail: note
        ? `Dot 回信反馈需买家先修正后再开通（${note}）`
        : "Dot 回信提示付款资料未关闭或未收到家庭组邀请，已暂停并提示买家核对",
    };
  }
  if (reason === "dot_reply_failed" || reason.startsWith("dot_reply_failed:")) {
    const note = reason.startsWith("dot_reply_failed:")
      ? reason.slice("dot_reply_failed:".length).trim()
      : "";
    return {
      title: "Dot 自动派单失败",
      detail: note
        ? `Dot 回信反馈履约异常，已转人工跟进（${note}）`
        : "Dot 回信反馈履约失败，已转入人工核查处理",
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
  if (reason === "admin_manual_delivery" || reason.startsWith("admin_manual_delivery:")) {
    const note = reason.startsWith("admin_manual_delivery:")
      ? reason.slice("admin_manual_delivery:".length).trim()
      : "";
    return {
      title: "商家人工补录凭据完成",
      detail: note
        ? `商家在后台补录了交付凭据并标记完成（备注：${note}）`
        : "商家在后台补录了交付凭据并标记订单完成",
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
        title: "上游已接单（独享排队）",
        detail: "管理员邮箱已提交进入排队，一般 3-7 小时最晚 24 小时",
      };
    case "exclusive_fulfillment_completed":
      return {
        title: "独享进组已完成",
        detail: "上游确认已完成家庭组开通，订单已完成",
      };
    case "exclusive_auto_warranty_submitted":
      return {
        title: "已自动登记管理员邮箱",
        detail: "系统已用买家提交的管理员邮箱自动完成质保登记与报备",
      };
    case "shared_order_accepted":
      return { title: "上游已接单", detail: "已进入排队开通流程（通常数小时内完成，最晚 24 小时）" };
    case "shared_poll":
      return { title: "刷新过一次进度", detail: "上游仍在排队处理中，系统会继续自动跟踪" };
    case "exclusive_poll":
      return { title: "刷新过一次进度", detail: "上游仍在安排进组处理中，继续等就行" };
    case "shared_fulfillment_completed":
      return { title: "邀请已发出", detail: "上游确认已发送开通邀请，订单已完成" };
    case "direct_account_delivered":
      return { title: "凭据已出货", detail: "上游已交付完整提货内容，订单自动完成" };
    case "direct_account_delivered_via_tg":
      return { title: "TG 自动取号交付完成", detail: "系统已从上游 TG 机器人自动拉取账号凭据并完成交付" };
    case "admin_poll_completed_via_tg":
      return { title: "手动查询并从 TG 取号完成", detail: "商家触发上游查询后，系统自动从 TG 机器人取回凭据并完成交付" };
    case "direct_account_waiting_tg_delivery":
      return { title: "等待 TG 机器人自动取号", detail: "上游已完成但未返回凭据，系统将在后台轮询从 TG 机器人拉取凭据" };
    case "direct_account_order_accepted":
      return { title: "上游已接单处理", detail: "上游已受理订单，正在等待自动发货" };
    case "direct_account_poll":
      return { title: "刷新过一次出货进度", detail: "上游仍在出货处理中，系统会继续自动轮询" };
    case "UPSTREAM_EMPTY_DELIVERY":
    case "direct_account_empty_delivery":
    case "admin_poll_empty_delivery":
      return { title: "上游返回空交付", detail: "上游标记完成但未返回交付内容，已暂停待人工核对" };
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
      return { title: "超 24 小时未完成", detail: "排队超 24 小时仍未完成，已转人工跟进" };
    case "dot_email_dispatched":
      return {
        title: "已触发 Dot 自动派单",
        detail: "系统已发送 Dot 自动派单邮件，等待回执与安排进组",
      };
    case "dot_reply_accepted":
      return {
        title: "Dot 已受理开通申请",
        detail: "已收到 Dot 受理回信，正在排队安排店铺会员邮箱进组",
      };
    case "dot_reply_pm_sent":
      return {
        title: "Dot 已发送私信处理",
        detail: "Dot 回信确认已发私信安排家庭组进组，等待最终生效",
      };
    case "dot_reply_completed":
      return {
        title: "Dot 回执确认已完成",
        detail: "Dot 回信确认家庭组已进组生效，订单自动完成",
      };
    case "DOT_PAYMENT_PROFILE_OPEN":
      return {
        title: "付款资料尚未关闭",
        detail: "检测到买家管理员邮箱的 Google 付款资料未关闭，需关闭资料（不要删卡）后重试",
      };
    case "DOT_INVITE_MISSING":
      return {
        title: "未收到家庭组邀请",
        detail: "未检测到买家向店铺会员邮箱发送家庭组邀请，请补发邀请后再试",
      };
    case "DOT_EMAIL_SEND_FAILED":
      return {
        title: "Dot 派单邮件发送失败",
        detail: "向 Dot 触发邮箱发信失败，请检查 SMTP 配置或在订单抽屉手动重发",
      };
    case "DOT_FULFILLMENT_FAILED":
      return {
        title: "Dot 自动履约失败",
        detail: "Dot 自动化流程反馈异常，请在订单抽屉查看回信摘要并人工处理",
      };
    case "DOT_REPLY_TIMEOUT":
      return {
        title: "Dot 回信等待超时",
        detail: "发出派单邮件后超时未收到 Dot 回信，请检查收信箱或点击立即拉取回信",
      };
    case "buyer_recheck_requested":
      return {
        title: "买家发起自助重核",
        detail: "买家确认已处理完付款资料或家庭组邀请，系统已发送仅重核指令等待回执",
      };
    case "buyer_recheck_send_failed":
      return {
        title: "买家自助重核发信失败",
        detail: "买家触发自助重核时发信失败，订单已保持待核对状态，请检查 SMTP 后重试",
      };
    case "DOT_CONFLICT_EXISTING_UPSTREAM":
      return {
        title: "已有上游单号拦截 Dot 派单",
        detail: "该订单已有有效非 Dot 上游单号，已阻止触发 Dot 派单以防双渠道重复扣费",
      };
    case "DOT_CONFIG_INCOMPLETE":
      return {
        title: "Dot 派单配置不完整",
        detail: "请补全店铺会员邮箱、Dot 触发邮箱及 SMTP 配置后再启用 Dot 模式",
      };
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
