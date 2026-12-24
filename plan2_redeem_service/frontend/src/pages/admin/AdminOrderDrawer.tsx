import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";
import {
  AlertCircle,
  AlertTriangle,
  ChevronLeft,
  ChevronRight,
  ShieldCheck,
  X,
} from "lucide-react";
import {
  ackAdminWarranty,
  ApiError,
  dispatchAdminDotEmail,
  fetchAdminWarrantyScreenshot,
  forwardAdminWarranty,
  getAdminCodeDetail,
  manualDeliverAdminCode,
  markAdminExclusiveActivated,
  pollAdminCode,
  recordAdminUpstreamRefund,
  resetAdminCodeToUnused,
  retryAdminCode,
  revokeAdminCode,
  updateAdminDotStatus,
} from "../../api/adminClient";
import { CastoriceIcon } from "../../components/CastoriceIcon";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { CopyButton } from "../../components/CopyButton";
import { GlassTooltip } from "../../components/GlassTooltip";
import { useToast } from "../../components/ToastProvider";
import type {
  AdminCodeDetail,
  AdminDotUpdateRequest,
  ExclusiveTierOverride,
} from "../../types/api";
import {
  formatDateTime,
  formatElapsedMinutes,
  formatUsd,
  getChannelLabel,
  getSkuShortLabel,
  isDirectAccountSku,
  isExclusiveUltraSku,
} from "../../utils/format";
import {
  formatAuditEvent,
  formatOrderErrorMessage,
  getDotStageLabel,
  getExclusiveTierMeta,
  getFulfillmentProviderLabel,
  getOrderDisplayStatusMeta,
  getUpstreamStatusLabel,
} from "../../utils/adminFormat";
import { getAdminSkuMeta } from "../../utils/adminSkuMeta";
import { getSkuProfile, isHttpUrl } from "../../utils/skuProfiles";
import { validateGmailInput } from "../../utils/validation";
import { OrderDisplayStatusBadge, WarrantyStatusBadge } from "./AdminStatusBadge";

function buildDisputeEvidenceSummary(detail: AdminCodeDetail): string {
  const isExclusive = isExclusiveUltraSku(detail.sku_key);
  const isDirectAccount = isDirectAccountSku(detail.sku_key, detail.product_type);
  const adminMeta = getAdminSkuMeta(detail.sku_key, detail.product_type, detail.fulfillment_flow);
  const statusLabel = getOrderDisplayStatusMeta({
    sku_key: detail.sku_key,
    product_type: detail.product_type,
    fulfillment_flow: detail.fulfillment_flow,
    status: detail.status,
    warranty_status: detail.warranty_status,
    external_order_id: detail.external_order_id,
    is_dispatched: detail.is_dispatched,
  }).label;
  const buyerEmail =
    (isExclusive ? detail.warranty?.admin_email : null) ||
    detail.buyer_email ||
    detail.buyer_email_masked ||
    "未填写";
  const storeEmail = detail.store_email || detail.delivery?.account_text?.trim() || "";
  const lines: string[] = [
    "【售后核验举证摘要】",
    `兑换码：${detail.code}`,
    `销售渠道：${getChannelLabel(detail.channel)}${detail.goods_no ? `（商品编号 ${detail.goods_no}）` : ""}`,
    `外部订单号：${detail.external_order_id || "未绑定"}`,
    `商品规格：${detail.sku_title || getSkuShortLabel(detail.sku_key)}`,
    `当前状态：${statusLabel}`,
    ...(isDirectAccount
      ? [`${adminMeta.adminDeliveryLabel}：${storeEmail || "尚未出货"}`]
      : [`买家邮箱：${buyerEmail}`]),
  ];
  if (isExclusive && storeEmail) {
    lines.push(`商店套餐邮箱：${storeEmail}`);
  }
  lines.push(
    `上游单号：${detail.upstream_order_code || "未下单"}（上游状态：${getUpstreamStatusLabel(detail.upstream_status)}）`
  );
  lines.push(
    `采购成本：${formatUsd(detail.cost_usd)}${
      detail.upstream_refund_usd !== null && detail.upstream_refund_usd !== undefined
        ? ` ｜ 上游实退：${formatUsd(detail.upstream_refund_usd)}`
        : ""
    }`
  );
  lines.push(`制码时间：${formatDateTime(detail.created_at)}`);
  lines.push(`提货提交时间：${detail.submitted_at ? formatDateTime(detail.submitted_at) : "尚未使用"}`);
  if (detail.completed_at) {
    lines.push(`完成时间：${formatDateTime(detail.completed_at)}`);
  }
  if (detail.warranty) {
    lines.push(
      `质保登记：${detail.warranty.status}${
        detail.warranty.registered_at ? `（报备于 ${formatDateTime(detail.warranty.registered_at)}）` : ""
      }`
    );
    if (detail.warranty.activated_at) {
      lines.push(`独享进组生效：${formatDateTime(detail.warranty.activated_at)}`);
    }
  }
  if (detail.last_error_code || detail.last_error_message) {
    lines.push(
      `异常记录：${detail.last_error_code || "UNKNOWN"} - ${formatOrderErrorMessage(
        detail.last_error_code,
        detail.last_error_message
      )}`
    );
  }
  if (detail.audit_events.length > 0) {
    lines.push("关键节点：");
    for (const item of detail.audit_events.slice(-6)) {
      const ev = formatAuditEvent(item);
      lines.push(`- ${formatDateTime(item.created_at)} ${ev.title}${ev.detail && ev.detail !== ev.title ? `（${ev.detail}）` : ""}`);
    }
  }
  return lines.join("\n");
}

function buildBuyerReassuranceCopy(detail: AdminCodeDetail): string {
  const skuLabel = detail.sku_title || getSkuShortLabel(detail.sku_key);
  const isExclusive = isExclusiveUltraSku(detail.sku_key);
  const isDirectAccount = isDirectAccountSku(detail.sku_key, detail.product_type);
  const dotStage = (detail.dot_stage || "").toLowerCase();
  const errCode = (detail.last_error_code || "").toUpperCase();

  if (detail.status === "completed") {
    return `您好，您的「${skuLabel}」（兑换码 ${detail.code}）已处理完成。请重新打开提货链接 ${detail.redeem_url} 查看最新状态与使用说明，如有任何使用疑问随时联系我们。`;
  }
  if (detail.status === "revoked") {
    return `您好，兑换码 ${detail.code} 当前已作废失效，无法继续提货。如您正在办理退款或换码，请通过购买平台订单联系客服核对。`;
  }
  if (detail.status === "unused") {
    return `您好，您的「${skuLabel}」兑换码 ${detail.code} 尚未提交使用。请打开自助提货页 ${detail.redeem_url} 按页面指引填写信息提交，系统会自动为您安排开通。`;
  }
  if (detail.status === "delivered_pending_warranty") {
    return `您好，您的「${skuLabel}」（兑换码 ${detail.code}）已下发核心交付信息，请打开提货页 ${detail.redeem_url} 按页面步骤完成后续激活与质保登记，登记后即可同步生效完整质保。`;
  }
  if (errCode === "DOT_PAYMENT_PROFILE_OPEN" || dotStage === "payment_profile_open") {
    return `您好，您的「${skuLabel}」（兑换码 ${detail.code}）目前检测到账号仍有未关闭的 Google 付款资料，导致无法加入套餐。请先前往 pay.google.com 的「设置」底部关闭付款资料，完成后告诉我们，我们立刻重新为您安排处理。`;
  }
  if (errCode === "DOT_INVITE_MISSING" || dotStage === "invite_missing") {
    return `您好，您的「${skuLabel}」（兑换码 ${detail.code}）暂未检测到家庭组邀请邮件。请打开提货页 ${detail.redeem_url} 核对接收邮箱是否拼写完全一致，重新发送家庭组邀请后回复我们，我们第一时间为您跟进开通。`;
  }
  if (detail.status === "needs_manual_review") {
    return `您好，您的「${skuLabel}」（兑换码 ${detail.code}）已进入人工优先排查通道，客服正在为您核对并重新安排开通，无需重复提交。进度更新后提货页 ${detail.redeem_url} 会同步展示，感谢耐心等待！`;
  }
  if (isExclusive) {
    return `您好，您的「${skuLabel}」（兑换码 ${detail.code}）已进入独享整组极速通道排队处理中，系统会自动跟进开通进度。请稍候片刻并留意提货页 ${detail.redeem_url} 的实时更新。`;
  }
  if (isDirectAccount) {
    return `您好，您的「${skuLabel}」（兑换码 ${detail.code}）正在自动给您准备账号密码，完成后会直接显示在提货页 ${detail.redeem_url}，请稍候刷新查看。`;
  }
  return `您好，您的「${skuLabel}」（兑换码 ${detail.code}）正在自动开通席位中，开通后邀请邮件会发往您提交的邮箱（请注意查看收件箱及垃圾邮件），也可随时刷新提货页 ${detail.redeem_url} 查看最新进度。`;
}

interface AdminOrderDrawerProps {
  token: string;
  code: string | null;
  orderCodes?: string[];
  onSelectCode?: (code: string) => void;
  onClose: () => void;
  onUnauthorized: () => void;
  onMutated: () => void;
}

type DrawerWorkspaceTab = "fulfillment" | "aftersales" | "logs";

export function AdminOrderDrawer({
  token,
  code,
  orderCodes,
  onSelectCode,
  onClose,
  onUnauthorized,
  onMutated,
}: AdminOrderDrawerProps) {
  const { pushToast } = useToast();
  const titleId = useId();

  const [detail, setDetail] = useState<AdminCodeDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [drawerTab, setDrawerTab] = useState<DrawerWorkspaceTab>("fulfillment");

  // Screenshot blob state
  const [screenshotUrl, setScreenshotUrl] = useState<string | null>(null);
  const [screenshotLoading, setScreenshotLoading] = useState(false);
  const [screenshotError, setScreenshotError] = useState<string | null>(null);
  const [screenshotZoomOpen, setScreenshotZoomOpen] = useState(false);

  // Mutation states
  const [polling, setPolling] = useState(false);
  const [ackNote, setAckNote] = useState("");
  const [acking, setAcking] = useState(false);
  const [forwarding, setForwarding] = useState(false);
  const [togglingActivation, setTogglingActivation] = useState(false);
  const [activationNote, setActivationNote] = useState("");

  const [overridePriceLimit, setOverridePriceLimit] = useState(false);
  const [forceNewOrder, setForceNewOrder] = useState(false);
  const [newBuyerEmail, setNewBuyerEmail] = useState("");
  const [retryTierOverride, setRetryTierOverride] = useState<ExclusiveTierOverride | "">("");
  const [retryNote, setRetryNote] = useState("");
  const [merchantVerifiedOrderNo, setMerchantVerifiedOrderNo] = useState("");
  const [merchantVerifiedRecipientEmail, setMerchantVerifiedRecipientEmail] = useState("");
  const [retryConfirmOpen, setRetryConfirmOpen] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [resetNote, setResetNote] = useState("");
  const [resetConfirmOpen, setResetConfirmOpen] = useState(false);
  const [resetting, setResetting] = useState(false);

  const [manualDeliveryText, setManualDeliveryText] = useState("");
  const [manualDeliveryNote, setManualDeliveryNote] = useState("");
  const [manualDeliveryConfirmOpen, setManualDeliveryConfirmOpen] = useState(false);
  const [manualDelivering, setManualDelivering] = useState(false);

  const [revokeReason, setRevokeReason] = useState("买家退款或手动作废");
  const [revokeConfirmOpen, setRevokeConfirmOpen] = useState(false);
  const [revoking, setRevoking] = useState(false);
  const [revokeForceRequired, setRevokeForceRequired] = useState(false);
  const [revokeForceConfirmed, setRevokeForceConfirmed] = useState(false);
  const [revokeForceMessage, setRevokeForceMessage] = useState<string | null>(null);

  const [refundAmountInput, setRefundAmountInput] = useState("");
  const [refundNoteInput, setRefundNoteInput] = useState("");
  const [savingRefund, setSavingRefund] = useState(false);

  // Dot automation ops states
  const [dotDispatching, setDotDispatching] = useState(false);
  const [dotDispatchConfirmOpen, setDotDispatchConfirmOpen] = useState(false);
  const [dotCompleteConfirmOpen, setDotCompleteConfirmOpen] = useState(false);
  const [dotUpdating, setDotUpdating] = useState(false);
  const [dotUpdateStatus, setDotUpdateStatus] = useState("");
  const [dotUpstreamOrderCode, setDotUpstreamOrderCode] = useState("");
  const [dotCostUsd, setDotCostUsd] = useState("");
  const [dotPmSent, setDotPmSent] = useState(false);
  const [dotPollNow, setDotPollNow] = useState(false);
  const [dotUpdateNote, setDotUpdateNote] = useState("");
  const [dotBuyerHint, setDotBuyerHint] = useState("");
  const [switchCanbosoTier, setSwitchCanbosoTier] = useState<ExclusiveTierOverride | "">("");
  const [switchCanbosoConfirmOpen, setSwitchCanbosoConfirmOpen] = useState(false);
  const [switchingCanboso, setSwitchingCanboso] = useState(false);
  const activeCodeRef = useRef(code);
  activeCodeRef.current = code;

  const currentOrderIndex =
    code && orderCodes && orderCodes.length > 0 ? orderCodes.indexOf(code) : -1;
  const prevOrderCode =
    currentOrderIndex > 0 && orderCodes ? orderCodes[currentOrderIndex - 1] ?? null : null;
  const nextOrderCode =
    currentOrderIndex >= 0 && orderCodes && currentOrderIndex < orderCodes.length - 1
      ? orderCodes[currentOrderIndex + 1] ?? null
      : null;

  const loadDetail = useCallback(async () => {
    if (!code) return;
    const targetCode = code;
    setLoading(true);
    setError(null);
    try {
      const loaded = await getAdminCodeDetail(token, targetCode);
      if (activeCodeRef.current !== targetCode) return;
      setDetail(loaded);
    } catch (caught) {
      if (activeCodeRef.current !== targetCode) return;
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      setError(caught instanceof ApiError ? caught.message : "加载订单详情失败");
    } finally {
      if (activeCodeRef.current === targetCode) {
        setLoading(false);
      }
    }
  }, [token, code, onUnauthorized]);

  useEffect(() => {
    setDetail(null);
    setError(null);
    setDrawerTab("fulfillment");
    setScreenshotZoomOpen(false);
    setPolling(false);
    setAcking(false);
    setForwarding(false);
    setTogglingActivation(false);
    setOverridePriceLimit(false);
    setForceNewOrder(false);
    setNewBuyerEmail("");
    setRetryTierOverride("");
    setRetryNote("");
    setMerchantVerifiedOrderNo("");
    setMerchantVerifiedRecipientEmail("");
    setRetryConfirmOpen(false);
    setRetrying(false);
    setResetNote("");
    setResetConfirmOpen(false);
    setResetting(false);
    setManualDeliveryText("");
    setManualDeliveryNote("");
    setManualDeliveryConfirmOpen(false);
    setManualDelivering(false);
    setAckNote("");
    setActivationNote("");
    setRevokeReason("买家退款或手动作废");
    setRevokeConfirmOpen(false);
    setRevoking(false);
    setRevokeForceRequired(false);
    setRevokeForceConfirmed(false);
    setRevokeForceMessage(null);
    setRefundAmountInput("");
    setRefundNoteInput("");
    setSavingRefund(false);
    setDotDispatching(false);
    setDotDispatchConfirmOpen(false);
    setDotCompleteConfirmOpen(false);
    setDotUpdating(false);
    setDotUpdateStatus("");
    setDotUpstreamOrderCode("");
    setDotCostUsd("");
    setDotPmSent(false);
    setDotPollNow(false);
    setDotUpdateNote("");
    setDotBuyerHint("");
    setSwitchCanbosoTier("");
    setSwitchCanbosoConfirmOpen(false);
    setSwitchingCanboso(false);
    if (code) {
      void loadDetail();
    }
  }, [code, loadDetail]);

  useEffect(() => {
    if (!detail) return;
    setRefundAmountInput(
      detail.upstream_refund_usd !== null && detail.upstream_refund_usd !== undefined
        ? String(detail.upstream_refund_usd)
        : ""
    );
    setRefundNoteInput(detail.upstream_refund_note ?? "");
    setDotPmSent(Boolean(detail.dot_fulfillment?.pm_sent));
  }, [
    detail?.code,
    detail?.upstream_refund_usd,
    detail?.upstream_refund_note,
    detail?.dot_fulfillment?.pm_sent,
  ]);

  useEffect(() => {
    if (!code || !detail?.warranty?.has_screenshot) {
      setScreenshotUrl(null);
      setScreenshotError(null);
      setScreenshotZoomOpen(false);
      return;
    }
    let cancelled = false;
    let revokeObjectUrl: (() => void) | null = null;

    const loadShot = async () => {
      setScreenshotLoading(true);
      setScreenshotError(null);
      try {
        const result = await fetchAdminWarrantyScreenshot(token, code);
        if (cancelled) {
          result.revoke();
          return;
        }
        revokeObjectUrl = result.revoke;
        setScreenshotUrl(result.url);
      } catch (caught) {
        if (cancelled) return;
        if (caught instanceof ApiError && caught.status === 401) {
          onUnauthorized();
          return;
        }
        setScreenshotError(caught instanceof ApiError ? caught.message : "加载历史保修截图失败");
      } finally {
        if (!cancelled) {
          setScreenshotLoading(false);
        }
      }
    };

    void loadShot();
    return () => {
      cancelled = true;
      if (revokeObjectUrl) {
        revokeObjectUrl();
      }
    };
  }, [token, code, detail?.warranty?.has_screenshot, onUnauthorized]);

  useEffect(() => {
    if (!code) return;
    const handleKeyDown = (event: globalThis.KeyboardEvent) => {
      if (document.body.dataset.commandPaletteOpen === "1") {
        return;
      }
      const hasModalOpen =
        retryConfirmOpen ||
        resetConfirmOpen ||
        manualDeliveryConfirmOpen ||
        revokeConfirmOpen ||
        dotDispatchConfirmOpen ||
        dotCompleteConfirmOpen ||
        switchCanbosoConfirmOpen;

      if (event.key === "Escape") {
        if (screenshotZoomOpen) {
          setScreenshotZoomOpen(false);
          return;
        }
        if (!hasModalOpen) {
          onClose();
        }
        return;
      }

      if (screenshotZoomOpen || hasModalOpen || event.isComposing) return;
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      ) {
        return;
      }

      if ((event.key === "j" || event.key === "J") && nextOrderCode && onSelectCode) {
        event.preventDefault();
        onSelectCode(nextOrderCode);
      } else if ((event.key === "k" || event.key === "K") && prevOrderCode && onSelectCode) {
        event.preventDefault();
        onSelectCode(prevOrderCode);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [
    code,
    dotCompleteConfirmOpen,
    dotDispatchConfirmOpen,
    manualDeliveryConfirmOpen,
    nextOrderCode,
    onClose,
    onSelectCode,
    prevOrderCode,
    resetConfirmOpen,
    retryConfirmOpen,
    revokeConfirmOpen,
    screenshotZoomOpen,
    switchCanbosoConfirmOpen,
  ]);

  if (!code) {
    return null;
  }

  const handleSwitchToCanbosoConfirm = async () => {
    const targetCode = code;
    setSwitchingCanboso(true);
    try {
      const updated = await retryAdminCode(token, targetCode, {
        force_provider: "canboso",
        ...(switchCanbosoTier ? { tier_override: switchCanbosoTier } : {}),
        force_new_order: true,
        note: `抽屉一键转 Canboso（${switchCanbosoTier || "auto"}）极速直连重下`,
      });
      if (activeCodeRef.current !== targetCode) {
        return;
      }
      setDetail(updated);
      setSwitchCanbosoConfirmOpen(false);
      pushToast(`已将 ${targetCode} 切至 Canboso 极速直连重下`, "success");
      onMutated();
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      if (activeCodeRef.current !== targetCode) {
        return;
      }
      pushToast(
        caught instanceof ApiError ? caught.message : "切换 Canboso 极速直连失败",
        "error"
      );
    } finally {
      if (activeCodeRef.current === targetCode) {
        setSwitchingCanboso(false);
      }
    }
  };

  const handlePoll = async () => {
    const targetCode = code;
    setPolling(true);
    try {
      const updated = await pollAdminCode(token, targetCode);
      if (activeCodeRef.current === targetCode) {
        setDetail(updated);
      }
      onMutated();
      pushToast("已刷新上游最新进度", "success");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      pushToast(caught instanceof ApiError ? caught.message : "查上游进度失败，请稍后重试", "error");
    } finally {
      if (activeCodeRef.current === targetCode) {
        setPolling(false);
      }
    }
  };

  const handleAckWarranty = async () => {
    const targetCode = code;
    setAcking(true);
    try {
      const updated = await ackAdminWarranty(token, targetCode, ackNote.trim());
      if (activeCodeRef.current === targetCode) {
        setDetail(updated);
        setAckNote("");
      }
      onMutated();
      pushToast("已标记发给官方报备", "success");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      pushToast(caught instanceof ApiError ? caught.message : "标记保修报备失败", "error");
    } finally {
      if (activeCodeRef.current === targetCode) {
        setAcking(false);
      }
    }
  };

  const handleForwardWarranty = async () => {
    const targetCode = code;
    setForwarding(true);
    try {
      const updated = await forwardAdminWarranty(token, targetCode);
      if (activeCodeRef.current === targetCode) {
        setDetail(updated);
      }
      onMutated();
      if (
        updated.warranty?.status === "registered_upstream" ||
        updated.warranty?.tg_forward_status === "sent"
      ) {
        pushToast("已通过 Telegram 完成官方报备", "success");
      } else if (updated.warranty?.tg_forward_status === "failed") {
        pushToast(
          updated.warranty.tg_error
            ? `Telegram 自动报备失败：${updated.warranty.tg_error}`
            : "Telegram 自动报备失败，请查看失败原因",
          "error"
        );
      } else {
        pushToast("已重新发起 Telegram 报备", "success");
      }
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      pushToast(caught instanceof ApiError ? caught.message : "重发 TG 报备失败", "error");
      try {
        const refreshed = await getAdminCodeDetail(token, targetCode);
        if (activeCodeRef.current === targetCode) {
          setDetail(refreshed);
        }
        onMutated();
      } catch (refreshError) {
        if (refreshError instanceof ApiError && refreshError.status === 401) {
          onUnauthorized();
          return;
        }
      }
    } finally {
      if (activeCodeRef.current === targetCode) {
        setForwarding(false);
      }
    }
  };

  const handleToggleExclusiveActivated = async (activated: boolean) => {
    const targetCode = code;
    setTogglingActivation(true);
    try {
      const updated = await markAdminExclusiveActivated(
        token,
        targetCode,
        activated,
        activationNote.trim()
      );
      if (activeCodeRef.current === targetCode) {
        setDetail(updated);
        setActivationNote("");
      }
      onMutated();
      pushToast(
        activated
          ? "已标记为进组生效，买家页将退出等待状态"
          : "已撤销进组生效标记，买家页将重新显示等待引导",
        "success"
      );
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      pushToast(
        caught instanceof ApiError ? caught.message : "更新独享进组生效状态失败",
        "error"
      );
    } finally {
      if (activeCodeRef.current === targetCode) {
        setTogglingActivation(false);
      }
    }
  };

  const handleRetryConfirm = async () => {
    const targetCode = code;
    if (retrying || !canRetry || !newBuyerEmailReady || detail?.code !== targetCode) return;
    setRetrying(true);
    try {
      const updated = await retryAdminCode(token, targetCode, {
        override_price_limit: overridePriceLimit,
        note: retryNote.trim() || undefined,
        merchant_verified_order_no: merchantVerifiedOrderNo.trim() || undefined,
        merchant_verified_recipient_email: merchantVerifiedRecipientEmail.trim() || undefined,
        force_new_order: effectiveForceNewOrder || undefined,
        new_buyer_email:
          canEditNewBuyerEmail && newBuyerEmailValidation?.valid
            ? newBuyerEmailValidation.normalized
            : undefined,
        tier_override:
          canOverrideTierOnRetry && retryTierOverride ? retryTierOverride : undefined,
      });
      if (activeCodeRef.current === targetCode) {
        setDetail(updated);
        setRetryConfirmOpen(false);
        setOverridePriceLimit(false);
        setForceNewOrder(false);
        setNewBuyerEmail("");
        setRetryTierOverride("");
        setRetryNote("");
        setMerchantVerifiedOrderNo("");
        setMerchantVerifiedRecipientEmail("");
      }
      onMutated();
      if (updated.upstream_order_code) {
        pushToast("已取得上游订单号", "success");
      }
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      if (activeCodeRef.current === targetCode) {
        void loadDetail();
      }
      pushToast(caught instanceof ApiError ? caught.message : "重新下单失败，请稍后排查", "error");
    } finally {
      if (activeCodeRef.current === targetCode) {
        setRetrying(false);
      }
    }
  };

  const handleResetUnusedConfirm = async () => {
    const targetCode = code;
    if (resetting || !canResetUnused || detail?.code !== targetCode) return;
    setResetting(true);
    try {
      const updated = await resetAdminCodeToUnused(token, targetCode, resetNote.trim());
      if (activeCodeRef.current === targetCode) {
        setDetail(updated);
        setResetConfirmOpen(false);
        setResetNote("");
      }
      onMutated();
      pushToast(`兑换码 ${targetCode} 已退回待提货，买家可用原码重新提交`, "success");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      if (activeCodeRef.current === targetCode) {
        setResetConfirmOpen(false);
        void loadDetail();
      }
      pushToast(caught instanceof ApiError ? caught.message : "退回待提货失败", "error");
    } finally {
      if (activeCodeRef.current === targetCode) {
        setResetting(false);
      }
    }
  };

  const handleManualDeliverConfirm = async () => {
    const targetCode = code;
    const cleanedPayload = manualDeliveryText.trim();
    if (!targetCode || manualDelivering || !canManualDeliver || !cleanedPayload || detail?.code !== targetCode) return;
    setManualDelivering(true);
    try {
      const updated = await manualDeliverAdminCode(token, targetCode, {
        delivery_text: cleanedPayload,
        note: manualDeliveryNote.trim(),
      });
      if (activeCodeRef.current === targetCode) {
        setDetail(updated);
        setManualDeliveryConfirmOpen(false);
        setManualDeliveryText("");
        setManualDeliveryNote("");
      }
      onMutated();
      pushToast(`兑换码 ${targetCode} 已手动填入账号并标为完成，买家刷新即可查看`, "success");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      if (activeCodeRef.current === targetCode) {
        setManualDeliveryConfirmOpen(false);
        void loadDetail();
      }
      pushToast(caught instanceof ApiError ? caught.message : "手动填账号失败", "error");
    } finally {
      if (activeCodeRef.current === targetCode) {
        setManualDelivering(false);
      }
    }
  };

  const closeRevokeDialog = () => {
    setRevokeConfirmOpen(false);
    setRevokeForceRequired(false);
    setRevokeForceConfirmed(false);
    setRevokeForceMessage(null);
  };

  const handleRevokeConfirm = async () => {
    if (revokeForceRequired && !revokeForceConfirmed) {
      return;
    }
    const targetCode = code;
    setRevoking(true);
    try {
      const updated = await revokeAdminCode(
        token,
        targetCode,
        revokeReason.trim() || "商家手动作废",
        revokeForceRequired && revokeForceConfirmed
      );
      if (activeCodeRef.current === targetCode) {
        setDetail(updated);
        closeRevokeDialog();
      }
      onMutated();
      pushToast(`兑换码 ${targetCode} 已作废`, "success");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      if (caught instanceof ApiError && caught.status === 409 && caught.errorCode === "UPSTREAM_ORDER_ACTIVE") {
        if (activeCodeRef.current === targetCode) {
          setRevokeForceRequired(true);
          setRevokeForceConfirmed(false);
          setRevokeForceMessage(caught.message);
        }
        pushToast("上游订单仍活跃，如需强制本地作废请勾选二次确认", "error");
        return;
      }
      pushToast(caught instanceof ApiError ? caught.message : "作废操作失败", "error");
    } finally {
      if (activeCodeRef.current === targetCode) {
        setRevoking(false);
      }
    }
  };

  const handleSaveUpstreamRefund = async () => {
    const targetCode = code;
    const rawText = refundAmountInput.trim();
    if (!rawText) {
      pushToast("请填写上游实退金额（USD），无退款可填 0", "error");
      return;
    }
    const parsedAmount = Number(rawText);
    if (!Number.isFinite(parsedAmount) || parsedAmount < 0) {
      pushToast("实退金额必须是大于等于 0 的有效数字", "error");
      return;
    }
    setSavingRefund(true);
    try {
      const updated = await recordAdminUpstreamRefund(token, targetCode, {
        upstream_refund_usd: parsedAmount,
        note: refundNoteInput.trim(),
      });
      if (activeCodeRef.current === targetCode) {
        setDetail(updated);
      }
      onMutated();
      pushToast(`已登记上游实退 ${formatUsd(parsedAmount)}`, "success");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      pushToast(caught instanceof ApiError ? caught.message : "保存上游实退登记失败", "error");
    } finally {
      if (activeCodeRef.current === targetCode) {
        setSavingRefund(false);
      }
    }
  };

  const handleDotDispatch = async (force: boolean) => {
    const targetCode = code;
    setDotDispatching(true);
    try {
      const updated = await dispatchAdminDotEmail(token, targetCode, { force });
      if (activeCodeRef.current !== targetCode) return;
      setDetail(updated);
      setDotDispatchConfirmOpen(false);
      onMutated();
      pushToast(force ? "已重新发送 Dot 派单邮件" : "已发送 Dot 派单邮件", "success");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      pushToast(caught instanceof ApiError ? caught.message : "发送 Dot 派单邮件失败", "error");
    } finally {
      if (activeCodeRef.current === targetCode) {
        setDotDispatching(false);
      }
    }
  };

  const buildDotManualUpdatePayload = (): AdminDotUpdateRequest | null => {
    if (!dotUpdateStatus) {
      pushToast("请先选择目标状态后再提交", "error");
      return null;
    }
    const targetCode = code;
    if (!targetCode) return null;
    const payload: AdminDotUpdateRequest = {
      status: dotUpdateStatus,
    };
    if (dotUpstreamOrderCode.trim()) {
      payload.upstream_order_code = dotUpstreamOrderCode.trim();
    }
    if (dotCostUsd.trim()) {
      const parsedCost = Number(dotCostUsd.trim());
      if (!Number.isFinite(parsedCost) || parsedCost < 0) {
        pushToast("采购成本必须是大于等于 0 的有效数字", "error");
        return null;
      }
      payload.cost_usd = parsedCost;
    }
    const currentPmSent = Boolean(detail?.dot_fulfillment?.pm_sent);
    if (dotUpdateStatus === "pm_sent") {
      payload.pm_sent = true;
    } else if (!currentPmSent && dotPmSent) {
      payload.pm_sent = true;
    }
    if (dotUpdateNote.trim()) {
      payload.note = dotUpdateNote.trim();
    }
    if (dotBuyerHint.trim()) {
      payload.buyer_hint = dotBuyerHint.trim();
    }
    payload.poll_now = dotPollNow;
    return payload;
  };

  const executeDotManualUpdate = async () => {
    const payload = buildDotManualUpdatePayload();
    if (!payload) return;
    const targetCode = code;
    setDotUpdating(true);
    try {
      const updated = await updateAdminDotStatus(token, targetCode, payload);
      if (activeCodeRef.current !== targetCode) return;
      setDetail(updated);
      setDotCompleteConfirmOpen(false);
      setDotUpdateStatus("");
      setDotUpstreamOrderCode("");
      setDotCostUsd("");
      setDotUpdateNote("");
      setDotBuyerHint("");
      setDotPollNow(false);
      onMutated();
      pushToast(`已更新 Dot 状态为「${getDotStageLabel(payload.status)}」`, "success");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      pushToast(caught instanceof ApiError ? caught.message : "更新 Dot 发货状态失败", "error");
    } finally {
      if (activeCodeRef.current === targetCode) {
        setDotUpdating(false);
      }
    }
  };

  const handleDotManualUpdate = async (event: FormEvent) => {
    event.preventDefault();
    const payload = buildDotManualUpdatePayload();
    if (!payload) return;
    if (payload.status === "completed") {
      setDotCompleteConfirmOpen(true);
      return;
    }
    await executeDotManualUpdate();
  };

  const isExclusive = isExclusiveUltraSku(detail?.sku_key);
  const showDotSection = Boolean(
    detail && (detail.sku_key === "ultra_exclusive_admin" || detail.dot_fulfillment)
  );
  const dotFulfillment = detail?.dot_fulfillment ?? null;
  const isDotFulfilledOrder = Boolean(
    dotFulfillment && (dotFulfillment.provider === "dot_email" || !dotFulfillment.provider)
  );
  const dotDispatchCount = dotFulfillment?.dispatch_count ?? 0;
  const dotStageNormalized = (dotFulfillment?.stage || "").trim().toLowerCase();
  const dotWasDispatching = dotStageNormalized === "dispatching";
  const dotAlreadyDispatched = Boolean(
    dotDispatchCount > 0 || dotFulfillment?.dispatch_message_id || dotWasDispatching
  );
  const dotIsRecheckAction = Boolean(
    dotDispatchCount > 0 ||
      dotWasDispatching ||
      Boolean(dotFulfillment?.dispatch_message_id) ||
      (isDotFulfilledOrder && Boolean(detail?.upstream_order_code))
  );
  const normalizedUpstreamStatus = (detail?.upstream_status || "").trim().toLowerCase();
  const isCancelledOrRefundedUpstream =
    normalizedUpstreamStatus === "cancelled" ||
    normalizedUpstreamStatus === "canceled" ||
    normalizedUpstreamStatus === "refunded";
  const dotBlockedByExistingUpstream = Boolean(
    detail &&
      !isDotFulfilledOrder &&
      Boolean(detail.upstream_order_code) &&
      !isCancelledOrRefundedUpstream
  );
  const dotPmSentLocked = Boolean(detail?.dot_fulfillment?.pm_sent);
  const canDispatchDot = Boolean(
    detail &&
      !dotBlockedByExistingUpstream &&
      detail.status !== "unused" &&
      detail.status !== "purchasing" &&
      detail.status !== "revoked" &&
      detail.status !== "completed" &&
      detail.status !== "delivered_pending_warranty"
  );
  const canUpdateDot = Boolean(
    detail &&
      !dotBlockedByExistingUpstream &&
      detail.status !== "unused" &&
      detail.status !== "purchasing" &&
      detail.status !== "revoked" &&
      detail.status !== "completed" &&
      detail.status !== "delivered_pending_warranty"
  );
  const isDirectAccount = Boolean(
    detail && isDirectAccountSku(detail.sku_key, detail.product_type)
  );
  const skuProfile = detail
    ? getSkuProfile(detail.sku_key, detail.product_type, detail.fulfillment_flow)
    : null;
  const adminSkuMeta = detail
    ? getAdminSkuMeta(detail.sku_key, detail.product_type, detail.fulfillment_flow)
    : null;
  const exclusiveBuyerEmail =
    detail?.warranty?.admin_email || detail?.buyer_email || detail?.buyer_email_masked || null;
  const exclusiveBuyerCopyText = detail?.warranty?.admin_email || detail?.buyer_email || null;
  const exclusiveStoreEmail = detail?.store_email || detail?.delivery?.account_text?.trim() || null;
  const sharedBuyerEmail = detail?.buyer_email || detail?.buyer_email_masked || null;
  const sharedBuyerCopyText = detail?.buyer_email || null;

  const canPoll = Boolean(
    detail &&
      (detail.can_poll_upstream ??
        ((detail.status === "waiting_fulfillment" || detail.status === "needs_manual_review") &&
          Boolean(detail.upstream_order_code)))
  );
  const canIdempotentRetry = Boolean(
    detail &&
      !isDotFulfilledOrder &&
      detail.status === "needs_manual_review" &&
      detail.idempotency_key &&
      !detail.upstream_order_code
  );
  const canReorder = Boolean(!isDotFulfilledOrder && detail?.can_reorder);
  const showDotRetryGuard = Boolean(
    detail && isDotFulfilledOrder && detail.status === "needs_manual_review"
  );
  const canResetUnused = Boolean(detail?.can_reset_unused);
  const canManualDeliver = Boolean(detail?.can_manual_deliver);
  const canRetry = canIdempotentRetry || canReorder;
  const forceNewOrderRequired = canReorder && !canIdempotentRetry;
  const effectiveForceNewOrder = forceNewOrderRequired || (canReorder && forceNewOrder);
  const canEditNewBuyerEmail = Boolean(
    detail && effectiveForceNewOrder && (detail.product_type === "slot" || isExclusive)
  );
  const canOverrideTierOnRetry = Boolean(
    isExclusive && (effectiveForceNewOrder || detail?.can_override_tier_before_purchase)
  );
  const lockedTierMeta = getExclusiveTierMeta(detail?.exclusive_tier);
  const selectedTierMeta = getExclusiveTierMeta(detail?.selected_tier);
  const retryTierOverrideMeta = getExclusiveTierMeta(retryTierOverride);
  const trimmedNewBuyerEmail = newBuyerEmail.trim();
  const newBuyerEmailValidation =
    canEditNewBuyerEmail && trimmedNewBuyerEmail ? validateGmailInput(trimmedNewBuyerEmail) : null;
  const newBuyerEmailReady = !newBuyerEmailValidation || newBuyerEmailValidation.valid;
  const showActiveUpstreamGuard = Boolean(
    detail &&
      detail.status === "needs_manual_review" &&
      detail.upstream_order_code &&
      !canReorder
  );
  const canRevoke = Boolean(
    detail && detail.status !== "completed" && detail.status !== "revoked" && detail.status !== "purchasing"
  );
  const canRecordRefund = Boolean(detail && detail.upstream_order_code);
  const netLossUsd =
    detail && detail.cost_usd !== null && detail.cost_usd !== undefined
      ? Math.max(0, detail.cost_usd - (detail.upstream_refund_usd ?? 0))
      : null;
  const hasActions =
    canPoll ||
    canResetUnused ||
    canManualDeliver ||
    canRetry ||
    canRevoke ||
    showActiveUpstreamGuard ||
    showDotRetryGuard;
  const warrantyNeedsAck = Boolean(
    detail?.warranty &&
      (detail.warranty.status === "submitted" ||
        (detail.warranty.status !== "registered_upstream" &&
          detail.warranty.tg_forward_status === "failed"))
  );
  const aftersalesCount =
    (detail?.warranty ? 1 : 0) +
    (detail?.upstream_refund_usd !== null && detail?.upstream_refund_usd !== undefined ? 1 : 0);

  return (
    <>
      <div
        className="drawer-backdrop"
        role="presentation"
        onClick={(event) => {
          if (event.target === event.currentTarget) {
            onClose();
          }
        }}
      >
        <aside
          className="drawer-panel"
          role="dialog"
          aria-modal="true"
          aria-labelledby={titleId}
        >
          <header className="drawer-header">
            <div className="drawer-header-summary">
              <div className="drawer-code-row">
                <h2 id={titleId} className="card-title mono drawer-code-heading">
                  {code}
                </h2>
                <CopyButton
                  text={code}
                  label="复制"
                  toastMessage="已复制兑换码"
                  variant="ghost"
                />
              </div>
              {detail && (
                <div className="drawer-header-badges">
                  <span
                    className={`sku-tag ${
                      isExclusive ? "sku-tag-exclusive" : "sku-tag-shared"
                    }`}
                  >
                    {getSkuShortLabel(detail.sku_key)}
                  </span>
                  <OrderDisplayStatusBadge
                    skuKey={detail.sku_key}
                    productType={detail.product_type}
                    fulfillmentFlow={detail.fulfillment_flow}
                    status={detail.status}
                    warrantyStatus={detail.warranty_status}
                    externalOrderId={detail.external_order_id}
                    isDispatched={detail.is_dispatched}
                  />
                </div>
              )}
            </div>
            <div className="drawer-header-actions">
              {orderCodes && orderCodes.length > 1 && currentOrderIndex >= 0 && onSelectCode ? (
                <div className="drawer-nav-group" role="group" aria-label="上下单连审导航">
                  <GlassTooltip
                    content={prevOrderCode ? "上一单" : "已是列表第一单"}
                    shortcut={prevOrderCode ? "K" : undefined}
                    placement="bottom"
                  >
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      disabled={!prevOrderCode}
                      aria-label="上一单（快捷键 K）"
                      onClick={() => prevOrderCode && onSelectCode(prevOrderCode)}
                    >
                      <ChevronLeft size={15} aria-hidden="true" />
                      <span>K</span>
                    </button>
                  </GlassTooltip>
                  <span className="drawer-nav-counter mono tabular">
                    {currentOrderIndex + 1}/{orderCodes.length}
                  </span>
                  <GlassTooltip
                    content={nextOrderCode ? "下一单" : "已是列表最后一单"}
                    shortcut={nextOrderCode ? "J" : undefined}
                    placement="bottom"
                  >
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      disabled={!nextOrderCode}
                      aria-label="下一单（快捷键 J）"
                      onClick={() => nextOrderCode && onSelectCode(nextOrderCode)}
                    >
                      <span>J</span>
                      <ChevronRight size={15} aria-hidden="true" />
                    </button>
                  </GlassTooltip>
                </div>
              ) : null}
              <button
                type="button"
                className="btn btn-ghost btn-icon"
                aria-label="关闭订单详情"
                onClick={onClose}
              >
                <X size={18} aria-hidden="true" />
              </button>
            </div>
          </header>

          {detail && (
            <div className="drawer-tabs-bar">
              <div className="ops-subtabs drawer-subtabs" role="tablist" aria-label="订单详情工作区">
                <button
                  type="button"
                  role="tab"
                  aria-selected={drawerTab === "fulfillment"}
                  className={`ops-subtab-btn ${drawerTab === "fulfillment" ? "is-active" : ""}`}
                  onClick={() => setDrawerTab("fulfillment")}
                >
                  <span>发货与操作</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={drawerTab === "aftersales"}
                  className={`ops-subtab-btn ${drawerTab === "aftersales" ? "is-active" : ""}`}
                  onClick={() => setDrawerTab("aftersales")}
                >
                  <span>售后与保修</span>
                  {aftersalesCount > 0 && (
                    <span
                      className={`ops-subtab-badge tabular ${warrantyNeedsAck ? "is-warn" : ""}`}
                    >
                      {warrantyNeedsAck ? "待处理" : aftersalesCount}
                    </span>
                  )}
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={drawerTab === "logs"}
                  className={`ops-subtab-btn ${drawerTab === "logs" ? "is-active" : ""}`}
                  onClick={() => setDrawerTab("logs")}
                >
                  <span>日志与上游</span>
                  {showDotSection ? (
                    <span className="ops-subtab-badge is-dot">Dot</span>
                  ) : detail.audit_events.length > 0 ? (
                    <span className="ops-subtab-badge tabular">{detail.audit_events.length}</span>
                  ) : null}
                </button>
              </div>
            </div>
          )}

          <div className="drawer-body">
            {loading && !detail ? (
              <div className="stack">
                <div className="skeleton" style={{ height: 22, width: "50%" }} />
                <div className="skeleton" style={{ height: 110, width: "100%" }} />
                <div className="skeleton" style={{ height: 140, width: "100%" }} />
              </div>
            ) : error ? (
              <div className="callout callout-danger" role="alert">
                <AlertCircle size={18} className="callout-icon" aria-hidden="true" />
                <div className="stack-sm">
                  <span>{error}</span>
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => void loadDetail()}>
                    重新加载
                  </button>
                </div>
              </div>
            ) : detail ? (
              <>
                {(detail.last_error_code || detail.last_error_message) && (
                  <div className="callout callout-danger" role="alert">
                    <AlertTriangle size={18} className="callout-icon" aria-hidden="true" />
                    <div>
                      <strong>异常提醒：</strong>
                      {formatOrderErrorMessage(detail.last_error_code, detail.last_error_message)}
                    </div>
                  </div>
                )}

                {drawerTab === "fulfillment" && (
                <section className="stack-sm" aria-label="订单基础信息">
                  <div className="row-between" style={{ flexWrap: "wrap", gap: 8 }}>
                    <strong style={{ fontSize: 14 }}>基础信息</strong>
                    <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
                      <CopyButton
                        text={buildBuyerReassuranceCopy(detail)}
                        label="复制买家安抚话术"
                        toastMessage="已复制买家安抚话术，可直接发送给买家"
                        variant="primary"
                      />
                      <CopyButton
                        text={buildDisputeEvidenceSummary(detail)}
                        label="复制举证摘要"
                        toastMessage="已复制售后举证摘要，可直接发给平台客服"
                        variant="secondary"
                      />
                      <CopyButton text={detail.redeem_url} label="复制提货链接" variant="secondary" />
                    </div>
                  </div>
                  <div className="kv-grid">
                    <div className="kv-item">
                      <span className="kv-label">商品规格</span>
                      <span className="kv-value">
                        <span
                          className={`sku-tag ${
                            isExclusive ? "sku-tag-exclusive" : "sku-tag-shared"
                          }`}
                        >
                          {getSkuShortLabel(detail.sku_key)}
                        </span>
                      </span>
                    </div>
                    <div className="kv-item">
                      <span className="kv-label">销售渠道</span>
                      <span className="kv-value">
                        {getChannelLabel(detail.channel)}
                        {detail.goods_no ? ` · ${detail.goods_no}` : ""}
                      </span>
                    </div>
                    <div className="kv-item">
                      <span className="kv-label">外部订单号</span>
                      <span className="kv-value mono">{detail.external_order_id || "-"}</span>
                    </div>
                    <div className="kv-item">
                      <span className="kv-label">批次编号</span>
                      <span className="kv-value mono">{detail.batch_id || "-"}</span>
                    </div>
                    {isExclusive ? (
                      <>
                        <div className="kv-item">
                          <span className="kv-label">买家主邮箱</span>
                          <div className="row-between" style={{ gap: 6 }}>
                            <span
                              className={`kv-value ${exclusiveBuyerEmail ? "mono" : "muted"}`}
                              style={exclusiveBuyerEmail ? undefined : { color: "var(--ink-3)" }}
                            >
                              {exclusiveBuyerEmail || "待买家提交"}
                            </span>
                            {exclusiveBuyerCopyText && (
                              <CopyButton
                                text={exclusiveBuyerCopyText}
                                label="复制"
                                toastMessage="已复制买家主邮箱"
                                variant="ghost"
                              />
                            )}
                          </div>
                        </div>
                        <div className="kv-item">
                          <span className="kv-label">商店套餐邮箱</span>
                          <div className="row-between" style={{ gap: 6 }}>
                            <span
                              className={`kv-value ${exclusiveStoreEmail ? "mono" : "muted"}`}
                              style={exclusiveStoreEmail ? undefined : { color: "var(--ink-3)" }}
                            >
                              {exclusiveStoreEmail ||
                                (detail.status === "completed"
                                  ? "已按直连队列进组（无单独号密）"
                                  : "待进组（邀请店铺统一邮箱）")}
                            </span>
                            {exclusiveStoreEmail && (
                              <CopyButton
                                text={exclusiveStoreEmail}
                                label="复制"
                                toastMessage="已复制商店套餐邮箱"
                                variant="ghost"
                              />
                            )}
                          </div>
                        </div>
                        <div className="kv-item">
                          <span className="kv-label">发码锁定档位</span>
                          <span className="kv-value">
                            {lockedTierMeta ? (
                              <span
                                className={`tier-mini-badge tier-mini-badge--${lockedTierMeta.tone}`}
                              >
                                {lockedTierMeta.label}
                              </span>
                            ) : (
                              <span className="muted" style={{ color: "var(--ink-3)" }}>
                                跟随全局策略
                              </span>
                            )}
                          </span>
                        </div>
                        <div className="kv-item">
                          <span className="kv-label">实际路由档位</span>
                          <span className="kv-value">
                            {selectedTierMeta ? (
                              <span
                                className={`tier-mini-badge tier-mini-badge--${selectedTierMeta.tone}`}
                              >
                                {selectedTierMeta.label}
                              </span>
                            ) : (
                              <span className="muted" style={{ color: "var(--ink-3)" }}>
                                待发货
                              </span>
                            )}
                          </span>
                        </div>
                      </>
                    ) : isDirectAccount ? (
                      <div className="kv-item">
                        <span className="kv-label">{adminSkuMeta?.adminDeliveryLabel || "交付信息"}</span>
                        <div className="row-between" style={{ gap: 6 }}>
                          <span
                            className={`kv-value ${exclusiveStoreEmail ? "mono" : "muted"}`}
                            style={exclusiveStoreEmail ? undefined : { color: "var(--ink-3)" }}
                          >
                            {exclusiveStoreEmail || "尚未出货"}
                          </span>
                          {exclusiveStoreEmail && (
                            <CopyButton
                              text={exclusiveStoreEmail}
                              label="复制"
                              toastMessage={`已复制${adminSkuMeta?.adminDeliveryLabel || "交付信息"}`}
                              variant="ghost"
                            />
                          )}
                        </div>
                      </div>
                    ) : (
                      <div className="kv-item">
                        <span className="kv-label">买家邮箱</span>
                        <div className="row-between" style={{ gap: 6 }}>
                          <span
                            className={`kv-value ${sharedBuyerEmail ? "mono" : "muted"}`}
                            style={sharedBuyerEmail ? undefined : { color: "var(--ink-3)" }}
                          >
                            {sharedBuyerEmail || "还没提货"}
                          </span>
                          {sharedBuyerCopyText && (
                            <CopyButton
                              text={sharedBuyerCopyText}
                              label="复制"
                              toastMessage="已复制买家邮箱"
                              variant="ghost"
                            />
                          )}
                        </div>
                      </div>
                    )}
                    <div className="kv-item">
                      <span className="kv-label">上游订单与成本</span>
                      <span className="kv-value mono">
                        {detail.upstream_order_code || "-"} · {formatUsd(detail.cost_usd)}
                      </span>
                    </div>
                    <div className="kv-item">
                      <span className="kv-label">上游状态 / 耗时</span>
                      <span className="kv-value">
                        {getUpstreamStatusLabel(detail.upstream_status)}
                        {detail.elapsed_minutes !== null && detail.elapsed_minutes !== undefined
                          ? ` · ${formatElapsedMinutes(detail.elapsed_minutes)}`
                          : ""}
                      </span>
                    </div>
                    <div className="kv-item">
                      <span className="kv-label">兑换码生成时间</span>
                      <span className="kv-value mono">{formatDateTime(detail.created_at)}</span>
                    </div>
                    <div className="kv-item">
                      <span className="kv-label">使用时间</span>
                      <span className="kv-value mono">
                        {detail.submitted_at ? formatDateTime(detail.submitted_at) : "尚未使用"}
                      </span>
                    </div>
                    <div className="kv-item">
                      <span className="kv-label">最近更新</span>
                      <span className="kv-value mono">{formatDateTime(detail.updated_at)}</span>
                    </div>
                  </div>
                  {detail.remark && (
                    <div className="inset-panel" style={{ fontSize: 13 }}>
                      <strong>商家备注：</strong>
                      {detail.remark}
                    </div>
                  )}
                </section>
                )}

                {drawerTab === "fulfillment" && isExclusive && exclusiveStoreEmail && (() => {
                  const extraCredentials = Array.isArray(detail.delivery?.credentials)
                    ? detail.delivery.credentials.filter(
                        (item) => item.value && item.value.trim() !== exclusiveStoreEmail
                      )
                    : [];
                  return (
                    <section className="store-email-box stack-sm" aria-label="独享商店套餐邮箱">
                      <div className="row-between" style={{ gap: 8 }}>
                        <strong style={{ fontSize: 13.5 }}>
                          商店套餐邮箱（给买家拉进家庭组用）
                        </strong>
                        <CopyButton
                          text={exclusiveStoreEmail}
                          label="复制商店邮箱"
                          toastMessage="已复制商店套餐邮箱"
                          variant="primary"
                        />
                      </div>
                      <div className="credential-value">{exclusiveStoreEmail}</div>
                      {extraCredentials.length > 0 && (
                        <div className="stack-sm" style={{ paddingTop: 4 }}>
                          {extraCredentials.map((credential) => (
                            <div key={credential.label} className="row-between">
                              <span className="credential-label">{credential.label}</span>
                              <span className="credential-value" style={{ fontSize: 13 }}>
                                {credential.value}
                              </span>
                            </div>
                          ))}
                        </div>
                      )}
                    </section>
                  );
                })()}

                {drawerTab === "fulfillment" && !isExclusive && detail.delivery && (() => {
                  const credentials = Array.isArray(detail.delivery.credentials)
                    ? detail.delivery.credentials
                    : [];
                  const rawLines = Array.isArray(detail.delivery.raw_lines)
                    ? detail.delivery.raw_lines.filter((line) => typeof line === "string" && line.trim().length > 0)
                    : [];
                  const fallbackText =
                    rawLines.length > 0
                      ? rawLines.join("\n")
                      : credentials.length > 0
                      ? credentials.map((item) => `${item.label}：${item.value}`).join("\n")
                      : typeof detail.delivery.account_text === "string" &&
                    detail.delivery.account_text.trim().length > 0
                      ? detail.delivery.account_text
                      : JSON.stringify(detail.delivery);
                  return (
                    <section className="stack-sm" aria-label="已发出货信息">
                      <div className="row-between">
                        <strong style={{ fontSize: 14 }}>已发出货信息</strong>
                        <CopyButton
                          text={fallbackText}
                          label="复制出货内容"
                          variant="secondary"
                        />
                      </div>
                      <div className="credential-box">
                        {credentials.length > 0 ? (
                          credentials.map((credential, idx) => (
                            <div
                              key={`${credential.label}-${idx}`}
                              className="row-between"
                              style={{ gap: 8, alignItems: "center" }}
                            >
                              <span className="credential-label">{credential.label}</span>
                              <div
                                className="row"
                                style={{ gap: 6, flexWrap: "wrap", justifyContent: "flex-end" }}
                              >
                                <span
                                  className="credential-value"
                                  style={{ fontSize: 13.5, wordBreak: "break-all" }}
                                >
                                  {credential.value}
                                </span>
                                {isHttpUrl(credential.value) && (
                                  <a
                                    href={credential.value.trim()}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="btn btn-secondary btn-sm"
                                  >
                                    打开链接
                                  </a>
                                )}
                              </div>
                            </div>
                          ))
                        ) : (
                          <div className="credential-value">{fallbackText}</div>
                        )}
                      </div>
                    </section>
                  );
                })()}

                {drawerTab === "fulfillment" && (warrantyNeedsAck || showDotSection) && (
                  <div className="drawer-tab-shortcuts">
                    {warrantyNeedsAck && (
                      <button
                        type="button"
                        className="drawer-shortcut-pill is-warn"
                        onClick={() => setDrawerTab("aftersales")}
                      >
                        <ShieldCheck size={14} aria-hidden="true" />
                        <span>有待处理保修报备 · 前往「售后与保修」</span>
                      </button>
                    )}
                    {showDotSection && (
                      <button
                        type="button"
                        className="drawer-shortcut-pill is-info"
                        onClick={() => setDrawerTab("logs")}
                      >
                        <span>Dot 专线运维 · 前往「日志与上游」</span>
                      </button>
                    )}
                  </div>
                )}

                {drawerTab === "aftersales" && detail.warranty && (() => {
                  const warranty = detail.warranty;
                  const isTgAutoForwarded =
                    warranty.status === "registered_upstream" &&
                    (warranty.tg_forward_status === "sent" || warranty.auto_forwarded === true);
                  const isTgForwardFailed =
                    warranty.status !== "registered_upstream" &&
                    warranty.tg_forward_status === "failed";
                  const hasTgMessageId =
                    warranty.tg_message_id !== null &&
                    warranty.tg_message_id !== undefined &&
                    String(warranty.tg_message_id).trim() !== "";
                  const canForwardTg =
                    warranty.status !== "registered_upstream" &&
                    Boolean(warranty.admin_email && warranty.admin_email.trim());
                  return (
                  <section className="inset-panel stack-sm" aria-label="保修登记与官方报备">
                    <div className="row-between">
                      <div className="row" style={{ gap: 8 }}>
                        <CastoriceIcon name="admin-brand" size={22} />
                        <strong style={{ fontSize: 14 }}>保修登记与官方报备</strong>
                      </div>
                      <WarrantyStatusBadge status={warranty.status} />
                    </div>

                    <div className="kv-grid">
                      <div className="kv-item">
                        <span className="kv-label">买家主邮箱</span>
                        <span className="kv-value mono">
                          {warranty.admin_email || "待买家提交"}
                        </span>
                      </div>
                      <div className="kv-item">
                        <span className="kv-label">提交 / 报备时间</span>
                        <span className="kv-value mono">
                          {formatDateTime(warranty.submitted_at)} /{" "}
                          {formatDateTime(warranty.registered_at)}
                        </span>
                      </div>
                    </div>

                    {warranty.status === "registered_upstream" ? (
                      <div className="callout callout-success" role="status">
                        <CastoriceIcon name="check" size={19} className="callout-icon" />
                        <div>
                          <div>
                            已于{" "}
                            <strong className="mono">
                              {formatDateTime(
                                isTgAutoForwarded
                                  ? warranty.tg_sent_at || warranty.registered_at
                                  : warranty.registered_at
                              )}
                            </strong>{" "}
                            {isTgAutoForwarded ? (
                              <>
                                通过 <strong>TG 自动报备</strong> 完成官方报备
                              </>
                            ) : (
                              "完成官方报备"
                            )}
                          </div>
                          {isTgAutoForwarded && hasTgMessageId && (
                            <div style={{ marginTop: 4, fontSize: 12.5 }}>
                              TG 消息 ID：<span className="mono">{String(warranty.tg_message_id)}</span>
                            </div>
                          )}
                          {warranty.note && (
                            <div style={{ marginTop: 4, fontSize: 12.5 }}>
                              备注：{warranty.note}
                            </div>
                          )}
                        </div>
                      </div>
                    ) : (
                      <>
                        {isTgForwardFailed && (
                          <div className="callout callout-danger" role="alert">
                            <CastoriceIcon name="admin-alert" size={24} className="callout-icon" />
                            <div>
                              <strong>Telegram 自动报备失败</strong>
                              <div style={{ marginTop: 4, fontSize: 12.5, wordBreak: "break-word" }}>
                                {warranty.tg_error ||
                                  "未能自动发送给官方客服，可点击下方「重发 TG 报备」重试或改用人工报备。"}
                              </div>
                            </div>
                          </div>
                        )}
                        {warranty.note && (
                          <div style={{ fontSize: 13, color: "var(--ink-2)" }}>
                            <strong>买家备注：</strong>
                            {warranty.note}
                          </div>
                        )}
                      </>
                    )}

                    {warranty.has_screenshot && (
                      <div className="stack-sm">
                        <div className="row-between" style={{ fontSize: 13, color: "var(--ink-3)" }}>
                          <span className="row" style={{ gap: 6 }}>
                            <CastoriceIcon name="admin-ledger" size={18} />
                            <span>历史保修截图</span>
                          </span>
                          {screenshotUrl && (
                            <button
                              type="button"
                              className="btn btn-ghost btn-sm"
                              onClick={() => setScreenshotZoomOpen(true)}
                            >
                              <CastoriceIcon name="external" size={15} />
                              <span>点击放大</span>
                            </button>
                          )}
                        </div>
                        {screenshotLoading ? (
                          <div className="skeleton" style={{ height: 140, width: "100%" }} />
                        ) : screenshotError ? (
                          <p className="field-error" role="alert">
                            {screenshotError}
                          </p>
                        ) : screenshotUrl ? (
                          <button
                            type="button"
                            onClick={() => setScreenshotZoomOpen(true)}
                            aria-label="放大查看历史保修截图"
                            style={{
                              padding: 0,
                              border: 0,
                              background: "transparent",
                              cursor: "zoom-in",
                              width: "100%",
                              textAlign: "left",
                            }}
                          >
                            <img
                              src={screenshotUrl}
                              alt="历史订单保留的保修确认截图"
                              className="upload-preview-img"
                              style={{ maxHeight: 240 }}
                            />
                          </button>
                        ) : null}
                      </div>
                    )}

                    {warranty.forward_template && (
                      <div className="stack-sm">
                        <div className="row-between">
                          <span style={{ fontSize: 13, fontWeight: 600 }}>
                            发给官方的越南语报备话术
                          </span>
                          <CopyButton
                            text={warranty.forward_template}
                            label="复制越南语话术"
                            toastMessage="已复制越南语报备话术，可直接发给 Canboso 客服"
                            variant="primary"
                          />
                        </div>
                        <pre className="code-output">{warranty.forward_template}</pre>
                      </div>
                    )}

                    {warranty.status !== "registered_upstream" && (
                      <div className="stack-sm" style={{ paddingTop: 6 }}>
                        {canForwardTg && (
                          <button
                            type="button"
                            className={`btn ${isTgForwardFailed ? "btn-warm" : "btn-secondary"} btn-block ${
                              forwarding ? "is-loading" : ""
                            }`}
                            disabled={forwarding || acking}
                            aria-busy={forwarding}
                            onClick={() => void handleForwardWarranty()}
                          >
                            {forwarding ? (
                              <>
                                <CastoriceIcon name="refresh" size={17} spin />
                                <span>正在重发 TG 报备...</span>
                              </>
                            ) : (
                              <>
                                <CastoriceIcon name="mail" size={17} />
                                <span>重发 TG 报备</span>
                              </>
                            )}
                          </button>
                        )}
                        <input
                          type="text"
                          className="input"
                          placeholder="报备备注（可选，例如：已发 Telegram 客服确认）"
                          value={ackNote}
                          onChange={(event) => setAckNote(event.target.value)}
                          disabled={acking || forwarding}
                        />
                        <button
                          type="button"
                          className={`btn btn-primary btn-block ${acking ? "is-loading" : ""}`}
                          disabled={acking || forwarding}
                          aria-busy={acking}
                          onClick={() => void handleAckWarranty()}
                        >
                          {acking ? (
                            <>
                              <CastoriceIcon name="refresh" size={17} spin />
                              <span>保存中...</span>
                            </>
                          ) : (
                            <>
                              <CastoriceIcon name="check" size={17} />
                              <span>我已发给官方报备</span>
                            </>
                          )}
                        </button>
                      </div>
                    )}

                    {isExclusive &&
                      detail.status === "completed" &&
                      Boolean(warranty.admin_email?.trim()) && (
                        <div
                          className="stack-sm"
                          style={{
                            paddingTop: 12,
                            marginTop: 10,
                            borderTop: "1px solid var(--border)",
                          }}
                        >
                          <div className="row-between">
                            <strong style={{ fontSize: 13.5 }}>独享进组生效状态</strong>
                            <span
                              className={`badge ${
                                warranty.activated_at ? "badge-success" : "badge-warning"
                              }`}
                            >
                              {warranty.activated_at ? "已进组生效" : "买家等待进组中"}
                            </span>
                          </div>
                          <p style={{ margin: 0, fontSize: 12.5, color: "var(--ink-3)" }}>
                            {warranty.activated_at
                              ? `已于 ${formatDateTime(warranty.activated_at)} 标记进组生效，买家提货页已切换为已生效完成态。`
                              : "确认源头已登录商店邮箱同意家庭组邀请且会员生效后，点此可立即结束买家页面的等待状态。"}
                          </p>
                          <input
                            type="text"
                            className="input"
                            maxLength={200}
                            placeholder={
                              warranty.activated_at
                                ? "撤销备注（可选，例如：误点需重新核查）"
                                : "生效备注（可选，例如：源头已点同意进组）"
                            }
                            value={activationNote}
                            onChange={(event) => setActivationNote(event.target.value)}
                            disabled={togglingActivation}
                          />
                          <button
                            type="button"
                            className={`btn ${
                              warranty.activated_at ? "btn-secondary" : "btn-primary"
                            } btn-block ${togglingActivation ? "is-loading" : ""}`}
                            disabled={togglingActivation}
                            aria-busy={togglingActivation}
                            onClick={() =>
                              void handleToggleExclusiveActivated(!Boolean(warranty.activated_at))
                            }
                          >
                            {togglingActivation ? (
                              <>
                                <CastoriceIcon name="refresh" size={17} spin />
                                <span>保存中...</span>
                              </>
                            ) : warranty.activated_at ? (
                              <>
                                <CastoriceIcon name="retry" size={16} />
                                <span>撤销生效标记</span>
                              </>
                            ) : (
                              <>
                                <CastoriceIcon name="check" size={17} />
                                <span>标记已进组生效</span>
                              </>
                            )}
                          </button>
                        </div>
                      )}
                  </section>
                  );
                })()}

                {drawerTab === "logs" && showDotSection && (() => {
                  const dotStage = dotFulfillment?.stage || detail.dot_stage || "";
                  const dotStageBadgeClass =
                    dotStage === "completed"
                      ? "badge badge-success"
                      : dotStage === "action_required" ||
                        dotStage === "payment_profile_open" ||
                        dotStage === "invite_missing" ||
                        dotStage === "failed" ||
                        dotStage === "timeout"
                      ? "badge badge-danger"
                      : "badge badge-info";
                  return (
                    <section
                      className="admin-dot-panel stack"
                      aria-label="Dot 自动发货运维"
                    >
                      <div className="row-between" style={{ gap: 10, flexWrap: "wrap" }}>
                        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                          <strong style={{ fontSize: 14.5 }}>Dot 自动发货</strong>
                          {dotStage ? (
                            <span className={dotStageBadgeClass}>
                              {getDotStageLabel(dotStage)}
                            </span>
                          ) : (
                            <span className="badge badge-neutral">未触发 Dot</span>
                          )}
                        </div>
                        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                          {detail.status !== "completed" && detail.status !== "revoked" ? (
                            <button
                              type="button"
                              className={`btn btn-primary btn-sm ${switchingCanboso ? "is-loading" : ""}`}
                              disabled={switchingCanboso}
                              onClick={() => setSwitchCanbosoConfirmOpen(true)}
                            >
                              <CastoriceIcon name="zap" size={15} />
                              <span>一键转 Canboso 极速直连重下</span>
                            </button>
                          ) : null}
                          <GlassTooltip
                            content={
                              dotBlockedByExistingUpstream
                                ? "该非 Dot 订单已有有效上游单号，已禁止发 Dot 派单邮件以防双渠道重复扣费"
                                : null
                            }
                            placement="top"
                          >
                            <button
                              type="button"
                              className={`btn btn-secondary btn-sm ${dotDispatching ? "is-loading" : ""}`}
                              disabled={!canDispatchDot || dotDispatching}
                              aria-busy={dotDispatching}
                              onClick={() => {
                                setDotDispatchConfirmOpen(true);
                              }}
                            >
                              <CastoriceIcon
                                name={dotDispatching ? "refresh" : "mail"}
                                size={15}
                                spin={dotDispatching}
                              />
                              <span>
                                {dotDispatching
                                  ? "发送中..."
                                  : dotAlreadyDispatched
                                  ? "重发 Dot 派单邮件"
                                  : "发送 Dot 派单邮件"}
                              </span>
                            </button>
                          </GlassTooltip>
                        </div>
                      </div>

                      {dotBlockedByExistingUpstream && (
                        <div className="callout callout-warning" role="alert">
                          <CastoriceIcon name="admin-alert" size={18} className="callout-icon" />
                          <div>
                            <strong>防双渠道重复扣费拦截：</strong>
                            该非 Dot 订单已有上游单号{" "}
                            <span className="mono">{detail.upstream_order_code}</span>
                            ，已禁用「发送/重发 Dot 派单邮件」，避免旧渠道与 Dot 双重下单扣费。
                          </div>
                        </div>
                      )}

                      {dotFulfillment ? (
                        <>
                          <div className="kv-grid">
                            <div className="kv-item">
                              <span className="kv-label">发货通道</span>
                              <span className="kv-value">
                                {getFulfillmentProviderLabel(
                                  dotFulfillment.provider || detail.fulfillment_provider
                                )}
                              </span>
                            </div>
                            <div className="kv-item">
                              <span className="kv-label">派单次数 / 最近派单</span>
                              <span className="kv-value mono">
                                {dotFulfillment.dispatch_count} 次 ·{" "}
                                {formatDateTime(
                                  dotFulfillment.last_dispatched_at ||
                                    dotFulfillment.dispatched_at
                                )}
                              </span>
                            </div>
                            <div className="kv-item">
                              <span className="kv-label">已发私信 (pm_sent)</span>
                              <span className="kv-value">
                                {dotFulfillment.pm_sent ? "已发私信" : "未确认"}
                              </span>
                            </div>
                            <div className="kv-item">
                              <span className="kv-label">回信次数 / 最近回信</span>
                              <span className="kv-value mono">
                                {dotFulfillment.reply_count} 次 ·{" "}
                                {formatDateTime(dotFulfillment.last_reply_at)}
                              </span>
                            </div>
                            <div className="kv-item">
                              <span className="kv-label">最近回信来源 / 状态</span>
                              <span className="kv-value">
                                {dotFulfillment.last_reply_source || "-"} /{" "}
                                {dotFulfillment.last_reply_status
                                  ? getDotStageLabel(dotFulfillment.last_reply_status)
                                  : "-"}
                              </span>
                            </div>
                            <div className="kv-item">
                              <span className="kv-label">最近 API 查单</span>
                              <span className="kv-value mono">
                                {dotFulfillment.api_last_status
                                  ? `${dotFulfillment.api_last_status} · ${formatDateTime(
                                      dotFulfillment.api_last_checked_at
                                    )}`
                                  : "-"}
                              </span>
                            </div>
                            {dotFulfillment.dispatch_message_id && (
                              <div className="kv-item">
                                <span className="kv-label">派单 Message-ID</span>
                                <span
                                  className="kv-value mono"
                                  style={{ fontSize: 11.5, wordBreak: "break-all" }}
                                >
                                  {dotFulfillment.dispatch_message_id}
                                </span>
                              </div>
                            )}
                            {dotFulfillment.error_code && (
                              <div className="kv-item">
                                <span className="kv-label">Dot 错误码</span>
                                <span className="kv-value mono" style={{ color: "#b91c1c" }}>
                                  {dotFulfillment.error_code}
                                </span>
                              </div>
                            )}
                            <div className="kv-item">
                              <span className="kv-label">买家自助重核</span>
                              <span className="kv-value mono">
                                {dotFulfillment.buyer_recheck_count ?? 0} 次 ·{" "}
                                {dotFulfillment.last_buyer_recheck_at
                                  ? formatDateTime(dotFulfillment.last_buyer_recheck_at)
                                  : "未发起"}
                              </span>
                            </div>
                            <div className="kv-item">
                              <span className="kv-label">回信超时告警</span>
                              <span
                                className="kv-value mono"
                                style={
                                  dotFulfillment.timeout_alerted_at || detail.dot_timeout_alerted_at
                                    ? { color: "#b91c1c", fontWeight: 700 }
                                    : undefined
                                }
                              >
                                {dotFulfillment.timeout_alerted_at || detail.dot_timeout_alerted_at
                                  ? formatDateTime(
                                      dotFulfillment.timeout_alerted_at ||
                                        detail.dot_timeout_alerted_at
                                    )
                                  : "无"}
                              </span>
                            </div>
                          </div>

                          {dotFulfillment.last_reply_summary && (
                            <div className="admin-dot-summary-box">
                              <strong>最近回信摘要：</strong>
                              {dotFulfillment.last_reply_summary}
                            </div>
                          )}

                          {dotFulfillment.buyer_action_hint && (
                            <div className="callout callout-warning">
                              <CastoriceIcon name="admin-alert" size={18} className="callout-icon" />
                              <div>
                                <strong>
                                  当前买家提示
                                  {dotFulfillment.buyer_action_code
                                    ? `（${dotFulfillment.buyer_action_code}）`
                                    : ""}
                                  ：
                                </strong>
                                {dotFulfillment.buyer_action_hint}
                              </div>
                            </div>
                          )}
                        </>
                      ) : (
                        <div className="inset-panel" style={{ fontSize: 12.5, color: "var(--ink-3)" }}>
                          当前发货通道：
                          <strong>
                            {getFulfillmentProviderLabel(detail.fulfillment_provider)}
                          </strong>
                          ，暂未产生 Dot 邮件派单记录；若需改为 Dot 处理或人工补录完结，可直接使用上方发信或下方补录表单。
                        </div>
                      )}

                      {canUpdateDot ? (
                        <form
                          onSubmit={(event) => void handleDotManualUpdate(event)}
                          className="inset-panel stack-sm"
                        >
                          <strong style={{ fontSize: 13 }}>
                            人工补录回执 / 绑定上游单号 / 直接标记完成
                          </strong>
                          <div className="admin-dot-form-grid">
                          <div className="field-group">
                            <label className="field-label" htmlFor="dot-status-select">
                              <span>目标状态</span>
                            </label>
                            <select
                              id="dot-status-select"
                              className="input"
                              value={dotUpdateStatus}
                              onChange={(event) => {
                                const nextStatus = event.target.value;
                                setDotUpdateStatus(nextStatus);
                                if (nextStatus === "pm_sent") {
                                  setDotPmSent(true);
                                }
                              }}
                            >
                              <option value="">请选择目标状态...</option>
                              <option value="pm_sent">已发私信 / 已受理 (pm_sent)</option>
                              <option value="processing">家庭组开通处理中 (processing)</option>
                              <option value="completed">直接标记已完成进组 (completed)</option>
                              <option value="payment_profile_open">
                                付款资料未关闭 (payment_profile_open)
                              </option>
                              <option value="invite_missing">
                                未收到家庭组邀请 (invite_missing)
                              </option>
                              <option value="failed">发货失败转人工 (failed)</option>
                            </select>
                          </div>

                          <div className="field-group">
                            <label className="field-label" htmlFor="dot-upstream-order-input">
                              <span>绑定上游单号（可选）</span>
                            </label>
                            <input
                              id="dot-upstream-order-input"
                              type="text"
                              className="input mono"
                              placeholder={detail.upstream_order_code || "输入上游单号以关联追踪"}
                              value={dotUpstreamOrderCode}
                              onChange={(event) => setDotUpstreamOrderCode(event.target.value)}
                            />
                          </div>

                          <div className="field-group">
                            <label className="field-label" htmlFor="dot-cost-usd-input">
                              <span>采购成本 USD（可选）</span>
                            </label>
                            <input
                              id="dot-cost-usd-input"
                              type="number"
                              step="0.01"
                              min="0"
                              className="input mono"
                              placeholder={
                                detail.cost_usd !== null && detail.cost_usd !== undefined
                                  ? String(detail.cost_usd)
                                  : "例如：12.50"
                              }
                              value={dotCostUsd}
                              onChange={(event) => setDotCostUsd(event.target.value)}
                            />
                          </div>

                          <div className="field-group">
                            <label className="field-label" htmlFor="dot-note-input">
                              <span>内部备注（可选）</span>
                            </label>
                            <input
                              id="dot-note-input"
                              type="text"
                              className="input"
                              maxLength={240}
                              placeholder="例如：Dot 已确认进组，手动完结"
                              value={dotUpdateNote}
                              onChange={(event) => setDotUpdateNote(event.target.value)}
                            />
                          </div>
                        </div>

                        <div className="field-group">
                          <label className="field-label" htmlFor="dot-buyer-hint-input">
                            <span>买家端提示语（可选）</span>
                            <span className="field-hint">
                              留空则按目标状态自动处理；填了之后会直接展示给买家（勿写内部渠道名或单号）
                            </span>
                          </label>
                          <input
                            id="dot-buyer-hint-input"
                            type="text"
                            className="input"
                            maxLength={240}
                            placeholder={
                              dotFulfillment?.buyer_action_hint ||
                              "例如：请先关闭 Google 付款资料（只关资料不要删卡）后联系客服重试"
                            }
                            value={dotBuyerHint}
                            onChange={(event) => setDotBuyerHint(event.target.value)}
                          />
                        </div>

                        <div className="row-between" style={{ gap: 10, flexWrap: "wrap" }}>
                          <div className="row" style={{ gap: 14, flexWrap: "wrap", fontSize: 12.5 }}>
                            <label
                              className="row"
                              style={{
                                gap: 6,
                                cursor: dotPmSentLocked ? "not-allowed" : "pointer",
                                opacity: dotPmSentLocked ? 0.75 : 1,
                              }}
                            >
                              <input
                                type="checkbox"
                                checked={dotPmSentLocked || dotPmSent}
                                disabled={dotPmSentLocked}
                                onChange={(event) => {
                                  if (dotPmSentLocked) return;
                                  setDotPmSent(event.target.checked);
                                }}
                              />
                              <span>
                                {dotPmSentLocked
                                  ? "标记已发私信 (pm_sent，已发送不可取消)"
                                  : "标记已发私信 (pm_sent)"}
                              </span>
                            </label>
                            <label className="row" style={{ gap: 6, cursor: "pointer" }}>
                              <input
                                type="checkbox"
                                checked={dotPollNow}
                                onChange={(event) => setDotPollNow(event.target.checked)}
                              />
                              <span>绑定后立即查上游 API (poll_now)</span>
                            </label>
                          </div>
                          <button
                            type="submit"
                            className={`btn btn-primary btn-sm ${dotUpdating ? "is-loading" : ""}`}
                            disabled={dotUpdating || !dotUpdateStatus}
                            aria-busy={dotUpdating}
                          >
                            {dotUpdating ? (
                              <>
                                <CastoriceIcon name="refresh" size={15} spin />
                                <span>提交中...</span>
                              </>
                            ) : (
                              <>
                                <CastoriceIcon name="check" size={15} />
                                <span>提交状态更新</span>
                              </>
                            )}
                          </button>
                        </div>
                        </form>
                      ) : (
                        <div className="inset-panel" style={{ fontSize: 12.5, color: "var(--ink-3)" }}>
                          {detail.status === "unused"
                            ? "买家尚未提交家庭组管理员邮箱，提交后即可在此操作 Dot 派单或人工补录状态。"
                            : detail.status === "revoked"
                            ? "该兑换码已作废，不再支持 Dot 派单或状态补录。"
                            : "该订单已处于终态，不再支持 Dot 派单或状态补录。"}
                        </div>
                      )}
                    </section>
                  );
                })()}

                {drawerTab === "fulfillment" && hasActions && (
                  <section className="stack-sm" aria-label="订单操作">
                    <strong style={{ fontSize: 14 }}>订单操作</strong>

                    {(canPoll || canResetUnused || canRevoke) && (
                      <div className="row" style={{ flexWrap: "wrap" }}>
                        {canPoll && (
                          <button
                            type="button"
                            className={`btn btn-secondary ${polling ? "is-loading" : ""}`}
                            disabled={polling}
                            aria-busy={polling}
                            onClick={() => void handlePoll()}
                          >
                            <CastoriceIcon name="refresh" size={17} spin={polling} />
                            <span>立即查一次上游进度</span>
                          </button>
                        )}

                        {canResetUnused && (
                          <button
                            type="button"
                            className={`btn btn-primary ${resetting ? "is-loading" : ""}`}
                            disabled={resetting}
                            aria-busy={resetting}
                            onClick={() => setResetConfirmOpen(true)}
                          >
                            <CastoriceIcon name="refresh" size={17} spin={resetting} />
                            <span>退回待提货（让买家重交）</span>
                          </button>
                        )}

                        {canRevoke && (
                          <button
                            type="button"
                            className="btn btn-danger"
                            onClick={() => {
                              setRevokeForceRequired(false);
                              setRevokeForceConfirmed(false);
                              setRevokeForceMessage(null);
                              setRevokeConfirmOpen(true);
                            }}
                          >
                            <CastoriceIcon name="admin-alert" size={19} />
                            <span>作废这个兑换码</span>
                          </button>
                        )}
                      </div>
                    )}

                    {showActiveUpstreamGuard && (
                      <div className="callout callout-warning" role="note">
                        <CastoriceIcon name="alert" size={20} className="callout-icon" />
                        <div>
                          <strong>防重复扣款保护：</strong>
                          原上游订单 <span className="mono">{detail.upstream_order_code}</span> 尚未确认取消/退款，暂不允许重下新单。请先点上方「立即查一次上游进度」同步终态。
                        </div>
                      </div>
                    )}

                    {showDotRetryGuard && (
                      <div className="callout callout-info" role="note">
                        <CastoriceIcon name="alert" size={20} className="callout-icon" />
                        <div className="stack-sm" style={{ gap: 8 }}>
                          <div>
                            <strong>Dot 遗留通道已超时或卡单？</strong>
                            默认屏蔽普通重试以防双扣费；若确认需要改走更稳定的 Canboso 极速直连通道，可点下方按钮强制切换并重下。
                          </div>
                          <div>
                            <button
                              type="button"
                              className="btn btn-primary btn-sm"
                              disabled={switchingCanboso}
                              onClick={() => setSwitchCanbosoConfirmOpen(true)}
                            >
                              <CastoriceIcon name="zap" size={15} />
                              <span>一键转 Canboso 极速直连重下</span>
                            </button>
                          </div>
                        </div>
                      </div>
                    )}

                    {canManualDeliver && (
                      <form
                        className="inset-panel stack-sm"
                        onSubmit={(event) => {
                          event.preventDefault();
                          if (manualDeliveryText.trim()) {
                            setManualDeliveryConfirmOpen(true);
                          }
                        }}
                      >
                        <strong style={{ fontSize: 13.5 }}>手动填账号并标记完成（备用）</strong>
                        <p className="ops-price-label" style={{ margin: 0 }}>
                          上游没自动回传、TG 也没抓到号时，可直接粘贴机器人发来的账号（支持{" "}
                          <span className="mono">邮箱|密码|2FA</span> 或多行原始格式），系统解析后立即向买家展示。
                        </p>
                        <div className="field-group">
                          <label className="field-label" htmlFor="manual-delivery-text-input">
                            <span>账号密码原文</span>
                          </label>
                          <textarea
                            id="manual-delivery-text-input"
                            className="input mono"
                            rows={3}
                            maxLength={4000}
                            placeholder="例如：example@domain.com | password | 2FA_SECRET"
                            value={manualDeliveryText}
                            onChange={(event) => setManualDeliveryText(event.target.value)}
                            required
                          />
                        </div>
                        <div className="field-group">
                          <label className="field-label" htmlFor="manual-delivery-note-input">
                            <span>操作备注（可选，勿填密码）</span>
                          </label>
                          <input
                            id="manual-delivery-note-input"
                            type="text"
                            className="input"
                            maxLength={200}
                            placeholder="例如：从上游 TG 机器人人工核对后补录"
                            value={manualDeliveryNote}
                            onChange={(event) => setManualDeliveryNote(event.target.value)}
                          />
                        </div>
                        <div className="row" style={{ justifyContent: "flex-end" }}>
                          <button
                            type="submit"
                            className={`btn btn-primary ${manualDelivering ? "is-loading" : ""}`}
                            disabled={manualDelivering || !manualDeliveryText.trim()}
                            aria-busy={manualDelivering}
                          >
                            <span>填入账号并标为完成</span>
                          </button>
                        </div>
                      </form>
                    )}

                    {canRetry && (
                      <form
                        className="inset-panel stack-sm"
                        onSubmit={(event) => {
                          event.preventDefault();
                          if (newBuyerEmailReady) setRetryConfirmOpen(true);
                        }}
                      >
                        <strong style={{ fontSize: 13.5 }}>
                          {effectiveForceNewOrder ? "换新单号重下（重新扣款）" : "重新向上游下单"}
                        </strong>
                        {forceNewOrderRequired ? (
                          <div className="callout callout-info" role="note">
                            <CastoriceIcon name="alert" size={18} className="callout-icon" />
                            <div>
                              原上游订单已取消/退款，本次将按新单号重新向 Canboso 下单（会按现价重新扣款）。
                            </div>
                          </div>
                        ) : canReorder ? (
                          <label className={`check-card ${forceNewOrder ? "is-checked" : ""}`}>
                            <input
                              type="checkbox"
                              checked={forceNewOrder}
                              onChange={(event) => setForceNewOrder(event.target.checked)}
                            />
                            <span className="check-card-body">
                              <strong>换新单号重新下单</strong>
                              <span>
                                仅当确认原请求无法沿用或需要更换买家收件邮箱时再勾选。
                              </span>
                            </span>
                          </label>
                        ) : null}
                        {canEditNewBuyerEmail && (
                          <div className="field-group">
                            <label className="field-label" htmlFor={`${titleId}-new-buyer-email`}>
                              改发新买家邮箱（可选，留空沿用原邮箱）
                            </label>
                            <input
                              id={`${titleId}-new-buyer-email`}
                              name="new_buyer_email"
                              type="email"
                              className="input mono"
                              autoComplete="off"
                              autoCapitalize="none"
                              spellCheck={false}
                              maxLength={254}
                              placeholder={
                                detail.buyer_email ||
                                skuProfile?.slotConfig?.emailPlaceholder ||
                                "name@example.com"
                              }
                              value={newBuyerEmail}
                              onChange={(event) => setNewBuyerEmail(event.target.value)}
                            />
                            {newBuyerEmailValidation && !newBuyerEmailValidation.valid && (
                              <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                                <span className="field-error">{newBuyerEmailValidation.error}</span>
                                {newBuyerEmailValidation.suggestion && (
                                  <button
                                    type="button"
                                    className="btn btn-ghost btn-sm"
                                    onClick={() => setNewBuyerEmail(newBuyerEmailValidation.suggestion || "")}
                                  >
                                    改为 {newBuyerEmailValidation.suggestion}
                                  </button>
                                )}
                              </div>
                            )}
                            <small className="field-hint">
                              原单已取消/退款且买家需换邮箱重发时填写；留空则沿用原邮箱 <span className="mono">{detail.buyer_email || "-"}</span>。
                            </small>
                          </div>
                        )}
                        {canOverrideTierOnRetry && (
                          <div className="field-group">
                            <label
                              className="field-label"
                              htmlFor={`${titleId}-retry-tier-override`}
                            >
                              <span>本次重试加急档位</span>
                            </label>
                            <select
                              id={`${titleId}-retry-tier-override`}
                              className="select"
                              value={retryTierOverride}
                              onChange={(event) =>
                                setRetryTierOverride(
                                  event.target.value as ExclusiveTierOverride | ""
                                )
                              }
                            >
                              <option value="">
                                {lockedTierMeta
                                  ? `沿用发码锁定（${lockedTierMeta.label}）`
                                  : "跟随全局策略"}
                              </option>
                              <option value="standard">标准档（Standard）</option>
                              <option value="vip">VIP 加急档（VIP）</option>
                              <option value="vip_pro">VIP Pro 极速档（VIP Pro）</option>
                            </select>
                            <small className="field-hint">
                              仅影响本次重新下单向 Canboso 路由的商品档位；留空则沿用原发码锁定或全局策略。
                            </small>
                          </div>
                        )}
                        {detail.channel === "16688" && (
                          <div className="stack-sm">
                            <label className="stack-sm">
                              <span>人工核验的 16688 订单号（OpenAPI 暂停时使用）</span>
                              <input
                                type="text"
                                className="input mono"
                                maxLength={100}
                                value={merchantVerifiedOrderNo}
                                onChange={(event) => setMerchantVerifiedOrderNo(event.target.value)}
                              />
                              <small>请先在 16688 商家后台确认该订单已付款、兑换码和商品相符，且没有退款或投诉。</small>
                            </label>
                            <label className="stack-sm">
                              <span>人工核验的买家收件邮箱（16688 降级补验 / 改邮箱核对，可选）</span>
                              <input
                                type="email"
                                className="input mono"
                                autoComplete="off"
                                autoCapitalize="none"
                                spellCheck={false}
                                maxLength={254}
                                placeholder={detail.buyer_email || "buyer@example.com"}
                                value={merchantVerifiedRecipientEmail}
                                onChange={(event) =>
                                  setMerchantVerifiedRecipientEmail(event.target.value)
                                }
                              />
                              <small>
                                若 16688 降级待补验且涉及收件邮箱复核，请填写与买家核实无误的邮箱。
                              </small>
                            </label>
                          </div>
                        )}
                        <label className={`check-card ${overridePriceLimit ? "is-checked" : ""}`}>
                          <input
                            type="checkbox"
                            checked={overridePriceLimit}
                            onChange={(event) => setOverridePriceLimit(event.target.checked)}
                          />
                          <span className="check-card-body">
                            <strong>按当前进价放行并重下</strong>
                            <span>
                              确认上游涨价仍能接受时再勾选；不勾会继续按单笔最高进价检查。
                            </span>
                          </span>
                        </label>
                        <input
                          type="text"
                          className="input"
                          placeholder="操作备注（可选，例如：已充余额重新下单）"
                          value={retryNote}
                          onChange={(event) => setRetryNote(event.target.value)}
                        />
                        <button
                          type="submit"
                          className="btn btn-warm btn-block"
                          disabled={!newBuyerEmailReady || retrying}
                        >
                          <CastoriceIcon name="retry" size={17} />
                          <span>
                            {effectiveForceNewOrder
                              ? overridePriceLimit
                                ? "按当前进价放行并重下新单"
                                : "启用新单号重新下单"
                              : overridePriceLimit
                                ? "按当前进价放行并重下"
                                : "重新向上游下单"}
                          </span>
                        </button>
                      </form>
                    )}
                  </section>
                )}

                {drawerTab === "aftersales" && canRecordRefund && (
                  <section className="inset-panel stack-sm" aria-label="上游实退登记">
                    <div className="row-between" style={{ gap: 8, flexWrap: "wrap" }}>
                      <strong style={{ fontSize: 13.5 }}>上游实退登记（USD）</strong>
                      <span className="mono" style={{ fontSize: 12, color: "var(--ink-3)" }}>
                        上游单号 {detail.upstream_order_code}
                      </span>
                    </div>
                    <div className="admin-refund-metrics">
                      <div className="kv-item">
                        <span className="kv-label">采购成本</span>
                        <span className="kv-value mono">{formatUsd(detail.cost_usd)}</span>
                      </div>
                      <div className="kv-item">
                        <span className="kv-label">已登记实退</span>
                        <span className="kv-value mono">
                          {detail.upstream_refund_usd !== null && detail.upstream_refund_usd !== undefined
                            ? formatUsd(detail.upstream_refund_usd)
                            : "未登记"}
                        </span>
                      </div>
                      <div className="kv-item">
                        <span className="kv-label">净成本 / 损耗</span>
                        <span className="kv-value mono">
                          {netLossUsd !== null ? formatUsd(netLossUsd) : "-"}
                        </span>
                      </div>
                    </div>
                    <form
                      className="stack-sm"
                      onSubmit={(event) => {
                        event.preventDefault();
                        void handleSaveUpstreamRefund();
                      }}
                    >
                      <div className="admin-refund-form-row">
                        <input
                          type="number"
                          min="0"
                          step="0.01"
                          inputMode="decimal"
                          className="input mono"
                          aria-label="上游实退金额（USD）"
                          placeholder="实退金额，如 12.50"
                          value={refundAmountInput}
                          onChange={(event) => setRefundAmountInput(event.target.value)}
                          disabled={savingRefund}
                        />
                        <input
                          type="text"
                          className="input"
                          maxLength={300}
                          aria-label="实退备注"
                          placeholder="退款备注（可选，如：Canboso 钱包已原路退回）"
                          value={refundNoteInput}
                          onChange={(event) => setRefundNoteInput(event.target.value)}
                          disabled={savingRefund}
                        />
                        <button
                          type="submit"
                          className={`btn btn-secondary ${savingRefund ? "is-loading" : ""}`}
                          disabled={savingRefund}
                          aria-busy={savingRefund}
                        >
                          <span>{savingRefund ? "保存中..." : "保存实退"}</span>
                        </button>
                      </div>
                    </form>
                  </section>
                )}

                {drawerTab === "aftersales" && !detail.warranty && !canRecordRefund && (
                  <section className="inset-panel drawer-empty-tab" aria-label="售后与保修空状态">
                    <ShieldCheck size={20} className="drawer-empty-tab-icon" aria-hidden="true" />
                    <div>
                      <strong>暂无保修或实退记录</strong>
                      <p className="field-hint">
                        当前订单尚未产生买家保修登记，且没有可登记上游实退的采购单号。
                      </p>
                    </div>
                  </section>
                )}

                {drawerTab === "logs" && (
                  <section className="inset-panel stack-sm" aria-label="上游通道与状态遥测">
                    <div className="row-between" style={{ gap: 8, flexWrap: "wrap" }}>
                      <strong style={{ fontSize: 13.5 }}>上游通道遥测</strong>
                      <span className="badge badge-neutral">
                        {getFulfillmentProviderLabel(detail.fulfillment_provider)}
                      </span>
                    </div>
                    <div className="kv-grid">
                      <div className="kv-item">
                        <span className="kv-label">上游单号</span>
                        <span className="kv-value mono">{detail.upstream_order_code || "-"}</span>
                      </div>
                      <div className="kv-item">
                        <span className="kv-label">上游状态</span>
                        <span className="kv-value">
                          {getUpstreamStatusLabel(detail.upstream_status)}
                        </span>
                      </div>
                      <div className="kv-item">
                        <span className="kv-label">采购成本 / 实退</span>
                        <span className="kv-value mono tabular">
                          {formatUsd(detail.cost_usd)}
                          {detail.upstream_refund_usd !== null &&
                          detail.upstream_refund_usd !== undefined
                            ? ` / 实退 ${formatUsd(detail.upstream_refund_usd)}`
                            : ""}
                        </span>
                      </div>
                      <div className="kv-item">
                        <span className="kv-label">Dot 阶段 / 耗时</span>
                        <span className="kv-value tabular">
                          {detail.dot_stage ? getDotStageLabel(detail.dot_stage) : "-"}
                          {detail.elapsed_minutes !== null && detail.elapsed_minutes !== undefined
                            ? ` · ${formatElapsedMinutes(detail.elapsed_minutes)}`
                            : ""}
                        </span>
                      </div>
                      {detail.last_error_code && (
                        <div className="kv-item">
                          <span className="kv-label">最近错误码</span>
                          <span className="kv-value mono">{detail.last_error_code}</span>
                        </div>
                      )}
                    </div>
                  </section>
                )}

                {drawerTab === "logs" && (
                <section className="stack-sm" aria-label="订单动态">
                  <strong style={{ fontSize: 14 }}>订单动态</strong>
                  {detail.audit_events.length === 0 ? (
                    <p className="field-hint">暂无订单动态</p>
                  ) : (
                    <ol className="timeline">
                      {detail.audit_events.map((auditItem) => {
                        const ev = formatAuditEvent(auditItem);
                        return (
                          <li key={auditItem.event_id} className="timeline-item">
                            <span className="timeline-dot" aria-hidden="true" />
                            <div className="stack-sm" style={{ gap: 2 }}>
                              <div className="row-between">
                                <strong style={{ fontSize: 13, color: "var(--ink-1)" }}>
                                  {ev.title}
                                </strong>
                                <span className="mono" style={{ fontSize: 12, color: "var(--ink-3)" }}>
                                  {formatDateTime(auditItem.created_at)}
                                </span>
                              </div>
                              {ev.detail && ev.detail !== ev.title && (
                                <span style={{ color: "var(--ink-2)" }}>{ev.detail}</span>
                              )}
                            </div>
                          </li>
                        );
                      })}
                    </ol>
                  )}
                </section>
                )}
              </>
            ) : null}
          </div>
        </aside>
      </div>

      {detail?.warranty?.has_screenshot && screenshotZoomOpen && screenshotUrl && (
        <div
          role="dialog"
          className="admin-screenshot-lightbox"
          aria-modal="true"
          aria-label="放大查看历史保修截图"
          onClick={() => setScreenshotZoomOpen(false)}
        >
          <div
            onClick={(event) => event.stopPropagation()}
            style={{
              position: "relative",
              maxWidth: "92vw",
              maxHeight: "90vh",
              display: "flex",
              flexDirection: "column",
              gap: 10,
              alignItems: "flex-end",
            }}
          >
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => setScreenshotZoomOpen(false)}
            >
              <CastoriceIcon name="close" size={16} />
              <span>关闭大图</span>
            </button>
            <img
              src={screenshotUrl}
              alt="历史订单保留的保修确认截图大图"
              style={{
                maxWidth: "92vw",
                maxHeight: "calc(90vh - 48px)",
                borderRadius: 12,
                background: "#fff",
                objectFit: "contain",
              }}
            />
          </div>
        </div>
      )}

      <ConfirmDialog
        open={retryConfirmOpen && canRetry && detail?.code === code}
        title={effectiveForceNewOrder ? "确认启用新单号重新下单" : "确认重新向上游下单"}
        confirmLabel={
          effectiveForceNewOrder
            ? overridePriceLimit
              ? "确认放行并重下新单"
              : "确认重下新单"
            : overridePriceLimit
              ? "确认放行并重下"
              : "确认重新下单"
        }
        busy={retrying}
        onConfirm={() => void handleRetryConfirm()}
        onClose={() => setRetryConfirmOpen(false)}
      >
        <p>
          即将为兑换码 <strong className="mono">{code}</strong> 重新向上游发起下单。
          {effectiveForceNewOrder
            ? "这次会用新单号向 Canboso 重新下单扣款。"
            : "系统会沿用原单号，防止重复扣款。"}
          {overridePriceLimit
            ? "你已勾选按当前进价放行，生产模式下会直接按上游现价下单。"
            : "系统会继续检查单笔最高进价限制。"}
        </p>
        {canEditNewBuyerEmail && newBuyerEmailValidation?.valid && (
          <p>
            目标收件邮箱将更新为 <strong className="mono">{newBuyerEmailValidation.normalized}</strong>。
          </p>
        )}
        {canOverrideTierOnRetry && retryTierOverrideMeta && (
          <p>
            本次重试将指定使用 <strong>{retryTierOverrideMeta.label}</strong> 向 Canboso 下单。
          </p>
        )}
        {merchantVerifiedOrderNo.trim() && (
          <p>确认你已在 16688 商家后台核验订单 <strong className="mono">{merchantVerifiedOrderNo.trim()}</strong>。</p>
        )}
        {merchantVerifiedRecipientEmail.trim() && (
          <p>
            人工核验的买家收件邮箱为{" "}
            <strong className="mono">{merchantVerifiedRecipientEmail.trim()}</strong>。
          </p>
        )}
      </ConfirmDialog>

      <ConfirmDialog
        open={resetConfirmOpen && canResetUnused && detail?.code === code}
        title="确认退回待提货（让买家重交）"
        confirmLabel="确认退回待提货"
        busy={resetting}
        onConfirm={() => void handleResetUnusedConfirm()}
        onClose={() => setResetConfirmOpen(false)}
      >
        <p>
          即将把兑换码 <strong className="mono">{code}</strong> 重置为未使用（待提货），并清空本次失败记录。
        </p>
        <p>
          {isDotFulfilledOrder
            ? "原发码渠道和外部订单号会保留；确认该零成本 Dot 失败单未产生实际扣费后，让买家刷新原提货链接重新提交即可，本操作不会直接扣款。"
            : "原发码渠道和外部订单号会保留，确认 Canboso 钱包已充值后，让买家刷新原提货链接重新提交即可；本操作不会直接扣款。"}
        </p>
        <div className="field-group">
          <label className="field-label" htmlFor="reset-unused-note-input">
            <span>操作备注（可选）</span>
          </label>
          <input
            id="reset-unused-note-input"
            type="text"
            className="input"
            maxLength={200}
            placeholder="例如：钱包已充值，请买家重新提交"
            value={resetNote}
            onChange={(event) => setResetNote(event.target.value)}
          />
        </div>
      </ConfirmDialog>

      <ConfirmDialog
        open={manualDeliveryConfirmOpen && canManualDeliver && detail?.code === code}
        title="确认手动填账号并完成订单"
        confirmLabel="确认写入并完成"
        busy={manualDelivering}
        onConfirm={() => void handleManualDeliverConfirm()}
        onClose={() => setManualDeliveryConfirmOpen(false)}
      >
        <p>
          即将把已填写的账号信息（共{" "}
          <strong>
            {manualDeliveryText
              .trim()
              .split(/\r?\n/)
              .filter((line) => line.trim()).length}
          </strong>{" "}
          行）写入兑换码 <strong className="mono">{code}</strong>
          {detail?.upstream_order_code ? (
            <>
              （上游单号 <strong className="mono">{detail.upstream_order_code}</strong>）
            </>
          ) : null}
          并标记为已完成。
        </p>
        <p>
          请确认账号信息与本笔上游订单一一对应；写入后买家刷新原提货链接即可直接看到账号信息，不会向上游重复扣款。
        </p>
      </ConfirmDialog>

      <ConfirmDialog
        open={dotDispatchConfirmOpen && canDispatchDot && detail?.code === code}
        title={dotAlreadyDispatched ? "确认重新发送 Dot 派单邮件" : "确认首次发送 Dot 派单邮件"}
        confirmLabel={dotAlreadyDispatched ? "确认重发派单邮件" : "确认发送派单邮件"}
        busy={dotDispatching}
        onConfirm={() => void handleDotDispatch(dotAlreadyDispatched)}
        onClose={() => setDotDispatchConfirmOpen(false)}
      >
        <div className="inset-panel stack-sm" style={{ fontSize: 13 }}>
          <div>
            <strong>兑换码：</strong>
            <span className="mono">{code}</span>
          </div>
          <div>
            <strong>买家管理员邮箱：</strong>
            <span className="mono">{exclusiveBuyerEmail || detail?.buyer_email || "未填写"}</span>
          </div>
          <div>
            <strong>本次派单动作：</strong>
            <strong>
              {dotIsRecheckAction
                ? "仅重核（RECHECK_ONLY，不重复新下上游订单）"
                : "首次派单（ORDER_AND_PM，将触发下单与进组流程）"}
            </strong>
          </div>
          <div>
            <strong>已有上游单号：</strong>
            <span className="mono">{detail?.upstream_order_code || "无"}</span>
          </div>
        </div>
        <p>
          {dotAlreadyDispatched ? (
            <>
              该订单已发送过 <strong>{dotDispatchCount}</strong> 次 Dot 派单邮件
              {dotFulfillment?.last_dispatched_at
                ? `（最近一次：${formatDateTime(dotFulfillment.last_dispatched_at)}）`
                : ""}
              ，本次将以 <span className="mono">force=true</span> 重新发信。请确认买家已关闭付款资料且发出家庭组邀请，避免重复触发造成干扰。
            </>
          ) : (
            <>
              请核对买家管理员邮箱与家庭组邀请状态无误后再发送首次 Dot 派单邮件，避免误触发扣费或重复发货。
            </>
          )}
        </p>
      </ConfirmDialog>

      <ConfirmDialog
        open={dotCompleteConfirmOpen && canUpdateDot && detail?.code === code}
        title="确认直接标记订单已完成（终态）"
        confirmLabel="确认标记已完成"
        confirmVariant="danger"
        busy={dotUpdating}
        onConfirm={() => void executeDotManualUpdate()}
        onClose={() => setDotCompleteConfirmOpen(false)}
      >
        <p>
          即将把兑换码 <strong className="mono">{code}</strong>（买家邮箱{" "}
          <strong className="mono">{exclusiveBuyerEmail || detail?.buyer_email || "-"}</strong>
          ）手动更新为终态 <strong>已完成进组 (completed)</strong>。
        </p>
        <p>
          标记完成后，买家端将立即显示「开通完成」，且不可再通过常规流程重派或回填。请确认店铺会员邮箱确实已进入买家家庭组后再继续。
        </p>
      </ConfirmDialog>

      <ConfirmDialog
        open={switchCanbosoConfirmOpen}
        title="确认切至 Canboso 极速直连重下？"
        confirmLabel="确认切换并重下"
        confirmVariant="primary"
        busy={switchingCanboso}
        onConfirm={() => void handleSwitchToCanbosoConfirm()}
        onClose={() => {
          if (!switchingCanboso) setSwitchCanbosoConfirmOpen(false);
        }}
      >
        <p>
          将为兑换码 <strong className="mono">{code}</strong> 强制改走{" "}
          <strong>Canboso 极速直连</strong> 通道重新下单，不再继续等待遗留 Dot 邮件回信。
        </p>
        <div className="field-group">
          <label className="field-label" htmlFor="drawer-switch-canboso-tier">
            <span>指定优先梯队档位</span>
          </label>
          <select
            id="drawer-switch-canboso-tier"
            className="select"
            value={switchCanbosoTier}
            onChange={(event) =>
              setSwitchCanbosoTier(event.target.value as ExclusiveTierOverride | "")
            }
          >
            <option value="">
              {lockedTierMeta
                ? `沿用发码锁定（${lockedTierMeta.label}）`
                : "跟随全局策略"}
            </option>
            <option value="vip">仅走 VIP 优先档（稳定性高）</option>
            <option value="standard">仅走 Standard 标准档（性价比优先）</option>
            <option value="vip_pro">仅走 VIP Pro 高配档</option>
          </select>
        </div>
      </ConfirmDialog>

      <ConfirmDialog
        open={revokeConfirmOpen}
        title={revokeForceRequired ? "上游订单仍活跃 · 确认强制本地作废" : "确认作废这个兑换码"}
        confirmLabel={revokeForceRequired ? "确认强制本地作废" : "确认作废"}
        confirmVariant="danger"
        busy={revoking}
        confirmDisabled={revokeForceRequired && !revokeForceConfirmed}
        onConfirm={() => void handleRevokeConfirm()}
        onClose={closeRevokeDialog}
      >
        <p>
          作废后买家就无法再用 <strong className="mono">{code}</strong> 提货，适合买家退款或取消订单后防止重复领取。
        </p>
        {revokeForceRequired && (
          <div className="stack-sm">
            <div className="callout callout-danger" role="alert">
              <CastoriceIcon name="admin-alert" size={20} className="callout-icon" />
              <div>
                <strong>上游订单仍处于活跃状态：</strong>
                {revokeForceMessage || "该兑换码已在上游扣款下单且未确认取消，强制本地作废不会自动退回上游款项。"}
              </div>
            </div>
            <label className={`check-card ${revokeForceConfirmed ? "is-checked" : ""}`}>
              <input
                type="checkbox"
                checked={revokeForceConfirmed}
                onChange={(event) => setRevokeForceConfirmed(event.target.checked)}
              />
              <span className="check-card-body">
                <strong>我已核对上游退款或已知晓扣款风险，强制本地作废</strong>
                <span>勾选后将携带 force=true 强制将此兑换码置为已作废。</span>
              </span>
            </label>
          </div>
        )}
        <div className="field-group">
          <label className="field-label" htmlFor="revoke-reason-input">
            <span>作废原因</span>
          </label>
          <input
            id="revoke-reason-input"
            type="text"
            className="input"
            value={revokeReason}
            onChange={(event) => setRevokeReason(event.target.value)}
          />
        </div>
      </ConfirmDialog>
    </>
  );
}
