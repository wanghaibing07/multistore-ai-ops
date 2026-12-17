import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type FormEvent,
  type MouseEvent,
} from "react";
import { CalendarPlus, Download, Image as ImageIcon, QrCode } from "lucide-react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import {
  ApiError,
  getPublicCode,
  recheckPublicCode,
  redeemPublicCode,
  refreshPublicCode,
  submitPublicWarranty,
} from "../api/publicClient";
import { BuyerWallpaper, WallpaperMotionToggle } from "../components/BuyerWallpaper";
import { CastoriceIcon } from "../components/CastoriceIcon";
import {
  CastoriceWaitingStage,
  isExclusiveAwaitingActivation,
} from "../components/CastoriceWaitingStage";
import { ChibiSticker } from "../components/ChibiSticker";
import { CopyButton } from "../components/CopyButton";
import {
  DeveloperApiSnippets,
  isDeveloperApiSku,
} from "../components/DeveloperApiSnippets";
import { GmailDoubleInput } from "../components/GmailDoubleInput";
import { ToneBadge } from "../components/StatusBadge";
import { useToast } from "../components/ToastProvider";
import type {
  CodeStatus,
  FulfillmentFlow,
  PublicCodeResponse,
  WarrantyStatus,
} from "../types/api";
import {
  AGENT_WHITELABEL_NAME,
  resolveBuyerBrand,
  sanitizeBuyerSupportWechat,
} from "../utils/brand";
import { downloadRenewalIcs, inferSkuValidityDays } from "../utils/calendar";
import {
  EXCLUSIVE_PROGRESS_REFRESH_FAILURE,
  EXCLUSIVE_QUEUE_ACCEPTED_MESSAGE,
  getExclusiveInviteKey,
} from "../utils/exclusiveBuyer";
import {
  downloadTextFile,
  formatDateTime,
  formatElapsedMinutes,
  getChannelLabel,
  getSkuShortLabel,
  type Tone,
} from "../utils/format";
import { buildOtpAuthUri, generateQrSvgData, resolveTotpIssuer } from "../utils/qrSvg";
import { saveRecentCode } from "../utils/recentCodes";
import {
  getSkuProfile,
  isHttpUrl,
  resolveFulfillmentFlow,
  type DirectAccountUiConfig,
  type RichTextLine,
} from "../utils/skuProfiles";
import {
  isGoogleConsumerEmail,
  isNonGoogleConsumerEmail,
  normalizeEmailInput,
  normalizeRedeemCode,
  validateGmailInput,
} from "../utils/validation";
import {
  extractTotpSecret,
  generateTotpSnapshot,
  isTwoFactorCredentialLabel,
  isWebCryptoTotpSupported,
  type TotpSnapshot,
} from "../utils/totp";
import { runRedeemViewTransition } from "../utils/viewTransition";
import paymentClosedExampleUrl from "../assets/guides/google-payments-closed-example.png?inline";

const AUTO_POLL_INTERVAL_MS = 30_000;

function formatCooldownClockLabel(seconds: number): string {
  const safe = Math.max(0, Math.ceil(seconds));
  if (safe >= 60) {
    const mins = Math.floor(safe / 60);
    const secs = safe % 60;
    return secs > 0 ? `${mins} 分 ${secs} 秒` : `${mins} 分钟`;
  }
  return `${safe} 秒`;
}
const MANUAL_REVIEW_POLL_INTERVAL_MS = 60_000;
const EXCLUSIVE_WAIT_POLL_INTERVAL_MS = 60_000;

const FALLBACK_DIRECT_CONFIG: DirectAccountUiConfig = {
  unusedTitle: "确认须知并立即提货",
  unusedSubtitle: "勾选下方须知后点击提货按钮，系统将自动为你获取交付内容。",
  noticeItems: [
    {
      lead: "自助提货说明：",
      text: "确认提货后系统将自动获取对应交付凭据，请妥善保存页面展示的内容。",
    },
  ],
  checkboxText: "已阅读并确认以上提货与售后说明。",
  submitLabel: "确认须知，立即提货",
  submittingLabel: "正在提货...",
  submitCompletedToast: "提货内容已出货，请妥善保存",
  submitWaitingToast: "已受理订单，正在等待自动发货",
  waitingTitle: "已受理订单，正在为你获取交付内容",
  waitingFallbackEta: "完成后本页将自动展示最新内容，可收藏本页随时查看。",
  waitingNote: "可随时点击右侧按钮手动刷新状态。",
  completedBannerTitle: "交付内容已就绪，请妥善保存",
  credentialsHeading: "交付凭据明细",
  copyAllToast: "已复制全部交付内容",
  credentialHint: "提示：请直接点击每行右侧按钮复制或打开，避免手动输入出错。",
  primaryCtas: [],
  guideTitle: "使用与售后指引",
  guideSteps: [
    {
      lead: "保存凭据：",
      text: "随时可使用原兑换码重新打开本页查看已交付内容；如有疑问请复制下方排查凭证联系客服。",
    },
  ],
};

function RichTextLineView({ item }: { item: RichTextLine }) {
  return (
    <>
      {item.lead ? <strong>{item.lead}</strong> : null}
      {item.text}
      {item.linkLabel && item.linkUrl ? (
        <>
          {item.text && !/\s$/.test(item.text) ? " " : null}
          <a href={item.linkUrl} target="_blank" rel="noopener noreferrer">
            {item.linkLabel} <CastoriceIcon name="external" size={13} className="inline-ext-icon" />
          </a>
        </>
      ) : null}
      {item.tail || null}
    </>
  );
}

interface RedeemRouteState {
  prefetchedRecord?: PublicCodeResponse;
}

function staggerStyle(index: number): CSSProperties {
  return { "--stagger-idx": index } as CSSProperties;
}

function resolveStepIndex(
  flow: FulfillmentFlow,
  status: CodeStatus,
  warrantySubmitted: boolean,
  exclusiveAwaiting: boolean
): number {
  if (flow === "google_ultra_slot" || flow === "generic_slot" || flow === "direct_account") {
    if (status === "completed") return 2;
    if (status === "waiting_fulfillment" || status === "purchasing" || status === "validating") return 1;
    return 0;
  }
  if (status === "completed") {
    return exclusiveAwaiting ? 2 : 3;
  }
  if (status === "waiting_fulfillment" || status === "purchasing" || status === "validating") {
    return 2;
  }
  if (status === "delivered_pending_warranty") return 1;
  if (warrantySubmitted) return 2;
  return 0;
}

function resolveExclusiveElapsedMinutes(record: PublicCodeResponse): number {
  if (
    typeof record.fulfillment.warranty_elapsed_minutes === "number" &&
    Number.isFinite(record.fulfillment.warranty_elapsed_minutes)
  ) {
    return Math.max(0, Math.floor(record.fulfillment.warranty_elapsed_minutes));
  }
  const submittedIso = record.fulfillment.warranty_submitted_at ?? record.warranty?.submitted_at ?? "";
  const parsedMs = submittedIso ? Date.parse(submittedIso) : Number.NaN;
  if (Number.isNaN(parsedMs)) return 0;
  return Math.max(0, Math.floor((Date.now() - parsedMs) / 60_000));
}

function resolveExclusivePhase(elapsedMinutes: number): "golden" | "peak" | "overdue" {
  if (elapsedMinutes >= 24 * 60) return "overdue";
  if (elapsedMinutes >= 7 * 60) return "peak";
  return "golden";
}

function readExclusiveDismissedFlag(code: string): boolean {
  if (!code) return false;
  try {
    return window.localStorage.getItem(`plan2_exclusive_wait_dismissed_${code}`) === "1";
  } catch {
    return false;
  }
}

function writeExclusiveDismissedFlag(code: string, dismissed: boolean): void {
  if (!code) return;
  try {
    const storageKey = `plan2_exclusive_wait_dismissed_${code}`;
    if (dismissed) {
      window.localStorage.setItem(storageKey, "1");
    } else {
      window.localStorage.removeItem(storageKey);
    }
  } catch {
    // Ignore storage write failures in restricted browsing contexts.
  }
}

function getBuyerStatusMeta(
  record: PublicCodeResponse,
  exclusiveAwaiting: boolean,
  exclusivePhase: "golden" | "peak" | "overdue"
): { label: string; tone: Tone; pulse?: boolean } {
  const profile = getSkuProfile(
    record.sku_key,
    record.product_type,
    record.fulfillment_flow,
    record.delivery_format
  );
  const flow = profile.fulfillmentFlow;
  if (flow === "direct_account") {
    switch (record.status) {
      case "unused":
        return { label: "待提货", tone: "neutral" };
      case "validating":
      case "purchasing":
        return { label: profile.buyerProcessingStatusLabel, tone: "info", pulse: true };
      case "waiting_fulfillment":
        return {
          label: profile.buyerWaitingStatusLabel,
          tone: "warning",
          pulse: true,
        };
      case "completed":
        return { label: profile.buyerCompletedStatusLabel, tone: "success" };
      case "needs_manual_review":
        return { label: "人工处理中", tone: "warning" };
      case "revoked":
        return { label: "已作废", tone: "neutral" };
      default:
        return { label: "处理中", tone: "info" };
    }
  }
  if (flow === "exclusive_admin") {
    if (record.status === "unused") {
      return { label: "待提交管理员邮箱", tone: "neutral" };
    }
    if (record.status === "validating" || record.status === "purchasing") {
      return { label: "正在提交排队", tone: "info", pulse: true };
    }
    if (record.status === "waiting_fulfillment") {
      return {
        label: record.fulfillment.progress_label?.trim() || "排队进组中",
        tone: "warning",
        pulse: true,
      };
    }
    if (
      record.status === "needs_manual_review" &&
      record.fulfillment.progress_stage === "action_required"
    ) {
      return {
        label: record.fulfillment.progress_label?.trim() || "待你核对后继续",
        tone: "danger",
        pulse: true,
      };
    }
    if (
      record.status === "needs_manual_review" &&
      record.fulfillment.progress_stage === "manual_review"
    ) {
      return {
        label: record.fulfillment.progress_label?.trim() || "客服人工核对中",
        tone: "info",
      };
    }
    if (record.status === "delivered_pending_warranty") {
      return { label: "已领邮箱 · 待登记交付排队", tone: "info" };
    }
    if (record.status === "completed") {
      if (
        record.fulfillment.exclusive_activated_at ||
        (!record.warranty && !record.delivery)
      ) {
        return { label: "已进组生效", tone: "success" };
      }
      if (exclusiveAwaiting) {
        if (exclusivePhase === "overdue") {
          return { label: "等待超 24h · 建议联系客服加急", tone: "danger", pulse: true };
        }
        if (exclusivePhase === "peak") {
          return { label: "等待会员邮箱进组 · 高峰排队", tone: "warning", pulse: true };
        }
        return { label: "等待会员邮箱进组", tone: "info", pulse: true };
      }
      if (record.warranty?.status === "registered_upstream") {
        return { label: "已完成 · 排队已登记", tone: "success" };
      }
      if (record.warranty?.status === "submitted") {
        return { label: "主邮箱已登记 · 排队中", tone: "warning" };
      }
      return { label: "已完成", tone: "success" };
    }
  }
  switch (record.status) {
    case "unused":
      return { label: "待填邮箱", tone: "neutral" };
    case "validating":
      return { label: "核对中", tone: "info", pulse: true };
    case "purchasing":
      return { label: profile.buyerProcessingStatusLabel, tone: "info", pulse: true };
    case "waiting_fulfillment":
      return { label: profile.buyerWaitingStatusLabel, tone: "warning", pulse: true };
    case "delivered_pending_warranty":
      return { label: "已领邮箱 · 待登记交付排队", tone: "info" };
    case "completed":
      return { label: profile.buyerCompletedStatusLabel, tone: "success" };
    case "needs_manual_review":
      if (record.fulfillment.progress_stage === "manual_review") {
        return {
          label: record.fulfillment.progress_label?.trim() || "客服人工核对中",
          tone: "info",
        };
      }
      return { label: "人工处理中", tone: "warning" };
    case "revoked":
      return { label: "已作废", tone: "neutral" };
  }
}

function getBuyerWarrantyBadgeMeta(
  status: WarrantyStatus | undefined,
  exclusiveActivated = false
): { label: string; tone: Tone } {
  if (exclusiveActivated) {
    return { label: "已进组生效", tone: "success" };
  }
  switch (status) {
    case "submitted":
      return { label: "已登记排队", tone: "info" };
    case "registered_upstream":
      return { label: "已登记 · 已入交付队列", tone: "success" };
    default:
      return { label: "待登记交付排队", tone: "warning" };
  }
}

function PaymentProfileClosureNotice() {
  return (
    <p className="field-hint">
      关闭付款资料不可撤销，原交易记录和付款信息将无法再查。若有在用订阅、余额或待处理付款，请先核对影响。
      {" "}
      <a href="https://support.google.com/googleplay/answer/7688666?hl=zh-Hans" target="_blank" rel="noreferrer">
        查看 Google 官方说明
      </a>
    </p>
  );
}

export function RedeemPage() {
  const { code: rawCode } = useParams<{ code: string }>();
  const location = useLocation();
  const code = normalizeRedeemCode(rawCode || "");

  const routeState = (location.state as RedeemRouteState | null) ?? null;
  const prefetchedForCode =
    routeState?.prefetchedRecord &&
    normalizeRedeemCode(routeState.prefetchedRecord.code) === code
      ? routeState.prefetchedRecord
      : null;

  return <RedeemOrder key={`${location.key}:${code}`} code={code} prefetchedForCode={prefetchedForCode} />;
}

function RedeemOrder({ code, prefetchedForCode }: { code: string; prefetchedForCode: PublicCodeResponse | null }) {
  const navigate = useNavigate();
  const { pushToast } = useToast();

  const [record, setRecord] = useState<PublicCodeResponse | null>(() => prefetchedForCode);
  const [loading, setLoading] = useState(() => !prefetchedForCode);
  const [notFoundMessage, setNotFoundMessage] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [checkFamily, setCheckFamily] = useState(false);
  const [checkPayment, setCheckPayment] = useState(false);
  const [checkSlotRule, setCheckSlotRule] = useState(false);
  const [genericSlotChecks, setGenericSlotChecks] = useState<Record<string, boolean>>({});
  const [confirmedExclusiveInviteKey, setConfirmedExclusiveInviteKey] = useState<string | null>(null);
  const [checkExclusiveRule, setCheckExclusiveRule] = useState(false);
  const [checkPersonalGoogleAccount, setCheckPersonalGoogleAccount] = useState(false);
  const [checkDirectRule, setCheckDirectRule] = useState(false);

  const [buyerEmail, setBuyerEmail] = useState("");
  const [buyerEmailConfirm, setBuyerEmailConfirm] = useState("");
  const [submittingRedeem, setSubmittingRedeem] = useState(false);
  const [redeemError, setRedeemError] = useState<string | null>(null);
  const [totpSnapshot, setTotpSnapshot] = useState<TotpSnapshot | null>(null);

  const [refreshing, setRefreshing] = useState(false);
  const [lastSuccessfulStatusCheck, setLastSuccessfulStatusCheck] = useState<string | null>(() =>
    prefetchedForCode ? new Date().toISOString() : null
  );
  const [statusRefreshFailed, setStatusRefreshFailed] = useState(false);
  const [cooldownLeft, setCooldownLeft] = useState(0);
  const [autoPollCountdown, setAutoPollCountdown] = useState(Math.round(AUTO_POLL_INTERVAL_MS / 1000));

  const [recheckConfirmed, setRecheckConfirmed] = useState(false);
  const [recheckNote, setRecheckNote] = useState("");
  const [submittingRecheck, setSubmittingRecheck] = useState(false);
  const [recheckError, setRecheckError] = useState<string | null>(null);
  const [recheckCooldownLeft, setRecheckCooldownLeft] = useState(0);

  const [editingWarranty, setEditingWarranty] = useState(false);
  const [adminEmail, setAdminEmail] = useState("");
  const [warrantyNote, setWarrantyNote] = useState("");
  const [warrantyError, setWarrantyError] = useState<string | null>(null);
  const [submittingWarranty, setSubmittingWarranty] = useState(false);
  const [exclusiveWaitDismissed, setExclusiveWaitDismissed] = useState<boolean>(() =>
    readExclusiveDismissedFlag(code)
  );
  const [paymentExampleOpen, setPaymentExampleOpen] = useState(false);
  const paymentExampleDialogRef = useRef<HTMLDialogElement | null>(null);
  const [paymentConfirmOpen, setPaymentConfirmOpen] = useState(false);
  const paymentConfirmDialogRef = useRef<HTMLDialogElement | null>(null);
  const [genericSlotConfirmOpen, setGenericSlotConfirmOpen] = useState(false);
  const genericSlotConfirmDialogRef = useRef<HTMLDialogElement | null>(null);
  const [warrantyConfirmOpen, setWarrantyConfirmOpen] = useState(false);
  const [warrantyConfirmPaymentChecked, setWarrantyConfirmPaymentChecked] = useState(false);
  const [warrantyConfirmInviteChecked, setWarrantyConfirmInviteChecked] = useState(false);
  const warrantyConfirmDialogRef = useRef<HTMLDialogElement | null>(null);
  const previousStatusRef = useRef<CodeStatus | null>(prefetchedForCode?.status ?? null);
  const statusReadSeq = useRef(0);
  const foregroundStatusReadSeq = useRef<number | null>(null);
  const manualRefreshInFlight = useRef(false);

  const applyVerifiedRecord = useCallback((data: PublicCodeResponse) => {
    previousStatusRef.current = data.status;
    setRecord(data);
    setLastSuccessfulStatusCheck(new Date().toISOString());
    setStatusRefreshFailed(false);
  }, []);

  const fetchRecord = useCallback(
    async (silent = false) => {
      if (silent && (manualRefreshInFlight.current || foregroundStatusReadSeq.current !== null)) return;
      if (!code) {
        setNotFoundMessage("兑换码为空，请返回重新输入。");
        setLoading(false);
        return;
      }
      if (!silent) {
        setLoading(true);
        setLoadError(null);
        setNotFoundMessage(null);
      }
      const sequence = ++statusReadSeq.current;
      if (!silent) foregroundStatusReadSeq.current = sequence;
      try {
        const data = await getPublicCode(code);
        if (sequence !== statusReadSeq.current) return;
        const prevStatus = previousStatusRef.current;
        applyVerifiedRecord(data);
        setLoadError(null);
        setNotFoundMessage(null);
        if (silent && prevStatus === "needs_manual_review" && data.status === "unused") {
          setCooldownLeft(0);
          const exclusive = resolveFulfillmentFlow(data.sku_key, data.product_type, data.fulfillment_flow) ===
            "exclusive_admin";
          pushToast(
            exclusive ? "订单状态已更新，请查看本页。" : "兑换码已恢复可用，直接重新提交提货即可",
            exclusive ? "info" : "success"
          );
        }
      } catch (err) {
        if (sequence !== statusReadSeq.current) return;
        if (err instanceof ApiError && err.status === 404) {
          setNotFoundMessage(err.message || "没找到这个兑换码，请核对一下拼写。");
          setRecord(null);
        } else if (!silent) {
          setLoadError(err instanceof Error ? err.message : "订单加载失败，请稍后再试。");
        } else {
          setStatusRefreshFailed(true);
        }
      } finally {
        if (!silent && sequence === foregroundStatusReadSeq.current) {
          foregroundStatusReadSeq.current = null;
          setLoading(false);
        }
      }
    },
    [applyVerifiedRecord, code, pushToast]
  );

  useEffect(() => {
    previousStatusRef.current = record?.status ?? null;
  }, [record?.status]);

  useEffect(() => {
    setPaymentExampleOpen(false);
    setPaymentConfirmOpen(false);
    setGenericSlotConfirmOpen(false);
    setWarrantyConfirmOpen(false);
    setWarrantyConfirmPaymentChecked(false);
    setWarrantyConfirmInviteChecked(false);
    setConfirmedExclusiveInviteKey(null);
    setGenericSlotChecks({});
    setBuyerEmail("");
    setBuyerEmailConfirm("");
    setTotpSnapshot(null);
  }, [code]);

  useEffect(() => {
    const dialog = paymentExampleDialogRef.current;
    if (!dialog) return;
    if (paymentExampleOpen) {
      if (!dialog.open) {
        dialog.showModal();
      }
    } else if (dialog.open) {
      dialog.close();
    }
  }, [paymentExampleOpen]);

  useEffect(() => {
    const dialog = paymentExampleDialogRef.current;
    if (!dialog) return;
    const handleClose = () => {
      setPaymentExampleOpen(false);
    };
    dialog.addEventListener("close", handleClose);
    return () => {
      dialog.removeEventListener("close", handleClose);
    };
  }, []);

  const handleOpenPaymentExample = (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    event.stopPropagation();
    setPaymentExampleOpen(true);
  };

  const handlePaymentDialogBackdropClick = (event: MouseEvent<HTMLDialogElement>) => {
    const dialog = paymentExampleDialogRef.current;
    if (!dialog || event.target !== dialog) return;
    const rect = dialog.getBoundingClientRect();
    const clickedOutside =
      event.clientX < rect.left ||
      event.clientX > rect.right ||
      event.clientY < rect.top ||
      event.clientY > rect.bottom;
    if (clickedOutside) {
      dialog.close();
    }
  };

  const paymentConfirmBusy = submittingRedeem;
  const warrantyConfirmBusy = submittingWarranty;
  const warrantyConfirmReady = warrantyConfirmPaymentChecked && warrantyConfirmInviteChecked;

  useEffect(() => {
    const dialog = paymentConfirmDialogRef.current;
    if (!dialog) return;
    if (paymentConfirmOpen) {
      if (!dialog.open) {
        dialog.showModal();
      }
    } else if (dialog.open) {
      dialog.close();
    }
  }, [paymentConfirmOpen]);

  useEffect(() => {
    const dialog = paymentConfirmDialogRef.current;
    if (!dialog) return;
    const handleCancel = (event: Event) => {
      if (paymentConfirmBusy) {
        event.preventDefault();
      }
    };
    const handleClose = () => {
      setPaymentConfirmOpen(false);
    };
    dialog.addEventListener("cancel", handleCancel);
    dialog.addEventListener("close", handleClose);
    return () => {
      dialog.removeEventListener("cancel", handleCancel);
      dialog.removeEventListener("close", handleClose);
    };
  }, [paymentConfirmBusy]);

  useEffect(() => {
    if (!paymentConfirmOpen || paymentConfirmBusy) return;
    if (record?.status !== "unused") {
      setPaymentConfirmOpen(false);
    }
  }, [paymentConfirmBusy, paymentConfirmOpen, record?.status]);

  const handleClosePaymentConfirm = () => {
    if (paymentConfirmBusy) return;
    paymentConfirmDialogRef.current?.close();
  };

  const handlePaymentConfirmBackdropClick = (event: MouseEvent<HTMLDialogElement>) => {
    if (paymentConfirmBusy) return;
    const dialog = paymentConfirmDialogRef.current;
    if (!dialog || event.target !== dialog) return;
    const rect = dialog.getBoundingClientRect();
    const clickedOutside =
      event.clientX < rect.left ||
      event.clientX > rect.right ||
      event.clientY < rect.top ||
      event.clientY > rect.bottom;
    if (clickedOutside) {
      dialog.close();
    }
  };

  useEffect(() => {
    const dialog = genericSlotConfirmDialogRef.current;
    if (!dialog) return;
    if (genericSlotConfirmOpen) {
      if (!dialog.open) {
        dialog.showModal();
      }
    } else if (dialog.open) {
      dialog.close();
    }
  }, [genericSlotConfirmOpen]);

  useEffect(() => {
    const dialog = genericSlotConfirmDialogRef.current;
    if (!dialog) return;
    const handleCancel = (event: Event) => {
      if (submittingRedeem) {
        event.preventDefault();
      }
    };
    const handleClose = () => {
      setGenericSlotConfirmOpen(false);
    };
    dialog.addEventListener("cancel", handleCancel);
    dialog.addEventListener("close", handleClose);
    return () => {
      dialog.removeEventListener("cancel", handleCancel);
      dialog.removeEventListener("close", handleClose);
    };
  }, [submittingRedeem]);

  useEffect(() => {
    if (!genericSlotConfirmOpen || submittingRedeem) return;
    if (record?.status !== "unused") {
      setGenericSlotConfirmOpen(false);
    }
  }, [genericSlotConfirmOpen, record?.status, submittingRedeem]);

  const handleCloseGenericSlotConfirm = () => {
    if (submittingRedeem) return;
    genericSlotConfirmDialogRef.current?.close();
  };

  const handleGenericSlotConfirmBackdropClick = (event: MouseEvent<HTMLDialogElement>) => {
    if (submittingRedeem) return;
    const dialog = genericSlotConfirmDialogRef.current;
    if (!dialog || event.target !== dialog) return;
    const rect = dialog.getBoundingClientRect();
    const clickedOutside =
      event.clientX < rect.left ||
      event.clientX > rect.right ||
      event.clientY < rect.top ||
      event.clientY > rect.bottom;
    if (clickedOutside) {
      dialog.close();
    }
  };

  useEffect(() => {
    const dialog = warrantyConfirmDialogRef.current;
    if (!dialog) return;
    if (warrantyConfirmOpen) {
      if (!dialog.open) {
        dialog.showModal();
      }
    } else if (dialog.open) {
      dialog.close();
    }
  }, [warrantyConfirmOpen]);

  useEffect(() => {
    const dialog = warrantyConfirmDialogRef.current;
    if (!dialog) return;
    const handleCancel = (event: Event) => {
      if (warrantyConfirmBusy) {
        event.preventDefault();
      }
    };
    const handleClose = () => {
      setWarrantyConfirmOpen(false);
      setWarrantyConfirmPaymentChecked(false);
      setWarrantyConfirmInviteChecked(false);
    };
    dialog.addEventListener("cancel", handleCancel);
    dialog.addEventListener("close", handleClose);
    return () => {
      dialog.removeEventListener("cancel", handleCancel);
      dialog.removeEventListener("close", handleClose);
    };
  }, [warrantyConfirmBusy]);

  useEffect(() => {
    if (!warrantyConfirmOpen || warrantyConfirmBusy) return;
    const canSubmitWarranty =
      record?.status === "delivered_pending_warranty" ||
      (record?.status === "completed" && editingWarranty);
    if (!canSubmitWarranty) {
      setWarrantyConfirmOpen(false);
    }
  }, [editingWarranty, record?.status, warrantyConfirmBusy, warrantyConfirmOpen]);

  const handleCloseWarrantyConfirm = () => {
    if (warrantyConfirmBusy) return;
    warrantyConfirmDialogRef.current?.close();
  };

  const handleWarrantyConfirmBackdropClick = (event: MouseEvent<HTMLDialogElement>) => {
    if (warrantyConfirmBusy) return;
    const dialog = warrantyConfirmDialogRef.current;
    if (!dialog || event.target !== dialog) return;
    const rect = dialog.getBoundingClientRect();
    const clickedOutside =
      event.clientX < rect.left ||
      event.clientX > rect.right ||
      event.clientY < rect.top ||
      event.clientY > rect.bottom;
    if (clickedOutside) {
      dialog.close();
    }
  };

  useEffect(() => {
    if (!prefetchedForCode) {
      void fetchRecord(false);
    }
  }, [fetchRecord, prefetchedForCode]);

  const handleBackHome = (event: MouseEvent<HTMLAnchorElement>) => {
    if (
      event.defaultPrevented ||
      event.button !== 0 ||
      event.metaKey ||
      event.altKey ||
      event.ctrlKey ||
      event.shiftKey
    ) {
      return;
    }
    event.preventDefault();
    runRedeemViewTransition(() => navigate("/"), "back");
  };

  const flow = record
    ? resolveFulfillmentFlow(record.sku_key, record.product_type, record.fulfillment_flow)
    : null;
  const profile = record
    ? getSkuProfile(
        record.sku_key,
        record.product_type,
        record.fulfillment_flow,
        record.delivery_format
      )
    : null;
  const isGoogleUltraSlot = flow === "google_ultra_slot";
  const isGenericSlot = flow === "generic_slot";
  const isExclusive = flow === "exclusive_admin";
  const isDirectAccount = flow === "direct_account";
  const isRandomCreditSlot = record?.sku_key === "ultra_shared_slot_random";
  const isAntigravityExclusiveSlot = record?.sku_key === "ultra_exclusive_slot";
  const genericSlotConfig = isGenericSlot ? profile?.slotConfig ?? null : null;
  const directConfig = isDirectAccount ? profile?.directConfig ?? FALLBACK_DIRECT_CONFIG : null;
  const exclusiveAwaitingRaw = Boolean(record && isExclusiveAwaitingActivation(record, false));
  const exclusiveAwaiting = Boolean(
    record && isExclusiveAwaitingActivation(record, exclusiveWaitDismissed)
  );
  const isDirectSlotExclusiveCompleted = Boolean(
    record && isExclusive && record.status === "completed" && !record.warranty && !record.delivery
  );
  const exclusiveActivated = Boolean(
    record &&
      isExclusive &&
      (record.fulfillment.exclusive_activated_at || isDirectSlotExclusiveCompleted)
  );
  const exclusiveActivatedAt =
    record?.fulfillment.exclusive_activated_at ??
    (isDirectSlotExclusiveCompleted ? record?.fulfillment.completed_at ?? null : null);
  const exclusiveInviteEmail = (record?.exclusive_invite_email || "").trim();
  const exclusiveElapsedMin = record ? resolveExclusiveElapsedMinutes(record) : 0;
  const exclusivePhase = resolveExclusivePhase(exclusiveElapsedMin);
  const fulfillmentProgressStage = record?.fulfillment.progress_stage ?? null;
  const fulfillmentProgressLabel = (record?.fulfillment.progress_label || "").trim();
  const fulfillmentProgressHint = (record?.fulfillment.progress_hint || "").trim();
  const fulfillmentProgressUpdatedAt = record?.fulfillment.progress_updated_at ?? null;
  const actionReason = record?.fulfillment.action_reason ?? null;
  const isActionRequiredReview = Boolean(
    record?.status === "needs_manual_review" && fulfillmentProgressStage === "action_required"
  );
  const isManualReviewCalm = Boolean(
    record?.status === "needs_manual_review" && fulfillmentProgressStage === "manual_review"
  );
  const actionHintMentionsPayment =
    actionReason === "payment_profile_open" ||
    (!actionReason && /付款|支付|payment|账单/i.test(fulfillmentProgressHint));
  const actionHintMentionsFamily =
    actionReason === "invite_missing" ||
    (!actionReason && /家庭组|邀请|family|成员/i.test(fulfillmentProgressHint));
  const hasCompletedExclusiveBefore = Boolean(
    record &&
      isExclusive &&
      (record.delivery ||
        record.fulfillment.completed_at ||
        record.fulfillment.exclusive_activated_at)
  );
  const buyerRecheckEligible = Boolean(record?.fulfillment.buyer_recheck_eligible);
  const buyerRecheckRemaining =
    typeof record?.fulfillment.buyer_recheck_remaining === "number"
      ? Math.max(0, record.fulfillment.buyer_recheck_remaining)
      : 0;
  const isRecheckableActionReason =
    actionReason === "payment_profile_open" || actionReason === "invite_missing";
  const showBuyerRecheckPanel = Boolean(
    isRecheckableActionReason &&
      (buyerRecheckEligible || (buyerRecheckRemaining > 0 && recheckCooldownLeft > 0))
  );
  const hasCooldown = cooldownLeft > 0;
  const hasRecheckCooldown = recheckCooldownLeft > 0;
  const recheckCooldownCodeRef = useRef(code);
  const prevHasRecheckCooldownRef = useRef(false);
  const skipNextRecheckSyncRef = useRef(false);

  const handleDismissExclusiveWait = () => {
    setExclusiveWaitDismissed(true);
    writeExclusiveDismissedFlag(code, true);
    pushToast("已收起等待页，如还没生效可随时重新展开", "info");
  };

  const handleRestoreExclusiveWait = () => {
    setExclusiveWaitDismissed(false);
    writeExclusiveDismissedFlag(code, false);
    pushToast("已重新展开独享交付等待页", "info");
  };

  useEffect(() => {
    if (!record) return;
    const isWaitingState =
      record.status === "waiting_fulfillment" ||
      record.status === "validating" ||
      record.status === "purchasing";
    const isManualReview = record.status === "needs_manual_review";
    if (!isWaitingState && !isManualReview && !exclusiveAwaiting) {
      return;
    }
    const intervalMs = isManualReview
      ? MANUAL_REVIEW_POLL_INTERVAL_MS
      : exclusiveAwaiting
      ? EXCLUSIVE_WAIT_POLL_INTERVAL_MS
      : AUTO_POLL_INTERVAL_MS;
    const intervalSec = Math.round(intervalMs / 1000);
    setAutoPollCountdown(intervalSec);

    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        void fetchRecord(true);
        setAutoPollCountdown(intervalSec);
      }
    }, intervalMs);

    const tickTimer = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        setAutoPollCountdown((prev) => (prev <= 1 ? intervalSec : prev - 1));
      }
    }, 1000);

    const onVisibility = () => {
      if (document.visibilityState === "visible") {
        void fetchRecord(true);
        setAutoPollCountdown(intervalSec);
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.clearInterval(timer);
      window.clearInterval(tickTimer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [record?.status, record?.code, exclusiveAwaiting, fetchRecord]);

  useEffect(() => {
    if (!hasCooldown) return;
    const timer = window.setInterval(() => {
      setCooldownLeft((prev) => (prev <= 1 ? 0 : prev - 1));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [hasCooldown]);

  useEffect(() => {
    const serverCooldown = Math.max(
      0,
      Math.floor(record?.fulfillment.buyer_recheck_cooldown_seconds ?? 0)
    );
    skipNextRecheckSyncRef.current = serverCooldown <= 0;
    setRecheckCooldownLeft(serverCooldown);
  }, [record?.fulfillment.buyer_recheck_cooldown_seconds, record?.updated_at]);

  useEffect(() => {
    const codeChanged = recheckCooldownCodeRef.current !== code;
    if (codeChanged) {
      recheckCooldownCodeRef.current = code;
      prevHasRecheckCooldownRef.current = false;
      skipNextRecheckSyncRef.current = false;
    }
    if (!hasRecheckCooldown) {
      const shouldSync =
        !codeChanged && prevHasRecheckCooldownRef.current && !skipNextRecheckSyncRef.current;
      prevHasRecheckCooldownRef.current = false;
      skipNextRecheckSyncRef.current = false;
      if (shouldSync) {
        void fetchRecord(true);
      }
      return;
    }
    prevHasRecheckCooldownRef.current = true;
    skipNextRecheckSyncRef.current = false;
    const timer = window.setInterval(() => {
      setRecheckCooldownLeft((prev) => (prev <= 1 ? 0 : prev - 1));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [hasRecheckCooldown, code, fetchRecord]);

  const is16688 = record?.channel === "16688";
  const sharedRecipientLabel = is16688 ? "收邀请的邮箱（部分隐藏）" : "收邀请的邮箱";
  const isConfirmedSelfBrand = Boolean(record && record.channel !== "agent");
  const isWhiteLabel = !isConfirmedSelfBrand;
  const buyerBrand = resolveBuyerBrand(record?.channel);
  const supportWechat = sanitizeBuyerSupportWechat(record?.channel, record?.support_wechat);
  const buyerStatusMeta = record
    ? getBuyerStatusMeta(record, exclusiveAwaiting, exclusivePhase)
    : null;

  useEffect(() => {
    if (!record) {
      document.title = AGENT_WHITELABEL_NAME;
      return;
    }
    const statusPrefix = buyerStatusMeta ? buyerStatusMeta.label : record.status;
    document.title = `${statusPrefix} · ${getSkuShortLabel(record.sku_key)} — ${buyerBrand.brandName}`;
  }, [record, buyerStatusMeta, buyerBrand.brandName]);

  useEffect(() => {
    if (record && record.channel !== "agent") {
      saveRecentCode(record.code);
    }
  }, [record?.code, record?.channel]);

  const supportTicketText = record
    ? [
        "【提货排查凭证（已自动脱敏）】",
        `兑换码：${record.code}`,
        `渠道：${getChannelLabel(record.channel)}`,
        `商品：${record.sku_title}`,
        `当前状态：${buyerStatusMeta ? buyerStatusMeta.label : record.status} (${record.status})`,
        ...(isDirectAccount
          ? [
              `交付状态：${
                record.delivery ? "已出货（密码与密钥已自动脱敏隐藏）" : "尚未出货"
              }`,
            ]
          : [
              `脱敏邮箱：${
                record.buyer_email_masked || record.warranty?.admin_email_masked || "未填写"
              }`,
            ]),
        ...(record.fulfillment.progress_stage
          ? [`进度阶段：${record.fulfillment.progress_stage}`]
          : []),
        ...(record.fulfillment.action_reason
          ? [`异常提示码：${record.fulfillment.action_reason}`]
          : []),
        ...(isExclusive && exclusiveAwaitingRaw
          ? [`独享已等待：${formatElapsedMinutes(exclusiveElapsedMin)}`]
          : []),
        `更新时间：${formatDateTime(record.updated_at)}`,
      ].join("\n")
    : "";
  const slotEmailCheck = validateGmailInput(buyerEmail);
  const exclusiveUsesStoreEmail = Boolean(
    exclusiveInviteEmail &&
      slotEmailCheck.normalized &&
      slotEmailCheck.normalized.toLowerCase() === exclusiveInviteEmail.trim().toLowerCase()
  );
  const exclusiveBlockedNonGoogle = Boolean(
    isExclusive &&
      slotEmailCheck.valid &&
      !exclusiveUsesStoreEmail &&
      isNonGoogleConsumerEmail(slotEmailCheck.normalized)
  );
  const exclusiveCustomDomain = Boolean(
    isExclusive &&
      slotEmailCheck.valid &&
      !exclusiveUsesStoreEmail &&
      !isGoogleConsumerEmail(slotEmailCheck.normalized) &&
      !exclusiveBlockedNonGoogle
  );
  const slotBlockedNonGoogle = Boolean(
    isGoogleUltraSlot &&
      slotEmailCheck.valid &&
      isNonGoogleConsumerEmail(slotEmailCheck.normalized)
  );
  const normalizedSlotEmail = slotEmailCheck.valid
    ? normalizeEmailInput(slotEmailCheck.normalized)
    : "";
  const exclusiveInviteKey = exclusiveBlockedNonGoogle || exclusiveUsesStoreEmail
    ? null
    : getExclusiveInviteKey(normalizedSlotEmail, exclusiveInviteEmail || null);
  const checkExclusiveInvited = exclusiveInviteKey !== null &&
    confirmedExclusiveInviteKey === exclusiveInviteKey;
  const handleExclusiveEmailChange = (next: string) => {
    if (normalizeEmailInput(next) !== normalizeEmailInput(buyerEmail)) {
      setConfirmedExclusiveInviteKey(null);
      setCheckPersonalGoogleAccount(false);
    }
    setBuyerEmail(next);
  };
  const normalizedBuyerEmailConfirm = normalizeEmailInput(buyerEmailConfirm);
  const genericSlotEmailMatched = Boolean(
    slotEmailCheck.valid &&
      normalizedBuyerEmailConfirm.length > 0 &&
      normalizedBuyerEmailConfirm === normalizedSlotEmail
  );

  useEffect(() => {
    if (!exclusiveCustomDomain) {
      setCheckPersonalGoogleAccount(false);
    }
  }, [exclusiveCustomDomain, slotEmailCheck.normalized]);

  const exclusiveMissingItems: string[] = [];
  if (isExclusive) {
    if (!exclusiveInviteEmail) {
      exclusiveMissingItems.push("等待客服配置店铺会员邮箱");
    }
    if (!checkPayment) {
      exclusiveMissingItems.push("第 1 步关闭 Google 付款资料");
    }
    if (!checkFamily) {
      exclusiveMissingItems.push("第 2 步创建 Google 家庭组");
    }
    if (!buyerEmail.trim()) {
      exclusiveMissingItems.push("第 4 步填写你的管理员 Gmail");
    } else if (!slotEmailCheck.valid) {
      exclusiveMissingItems.push("第 4 步修正管理员 Gmail 格式");
    } else if (exclusiveUsesStoreEmail) {
      exclusiveMissingItems.push("第 4 步改填你自己的管理员 Gmail");
    } else if (exclusiveBlockedNonGoogle) {
      exclusiveMissingItems.push("第 4 步改用 Google 邮箱（不支持 QQ/163/Outlook 等）");
    } else if (exclusiveCustomDomain && !checkPersonalGoogleAccount) {
      exclusiveMissingItems.push("第 4 步确认个人 Google 账号资格");
    }
    if (!checkExclusiveInvited) {
      exclusiveMissingItems.push("第 4 步核对管理员 Gmail 发出的邀请");
    }
    if (!checkExclusiveRule) {
      exclusiveMissingItems.push("勾选确认生效与售后规则");
    }
  }
  const preflightReady = isExclusive
    ? checkFamily && checkPayment && checkExclusiveInvited && checkExclusiveRule
    : isDirectAccount
    ? checkDirectRule
    : isGenericSlot
    ? Boolean(
        genericSlotConfig &&
          genericSlotConfig.checks.every((checkItem) => Boolean(genericSlotChecks[checkItem.id]))
      )
    : checkFamily && checkPayment && checkSlotRule;

  const handleSlotSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setRedeemError(null);
    if (!preflightReady) {
      setRedeemError(
        isGenericSlot ? "请先勾选上方的提货前确认项。" : "请先勾选上面的三项提货前确认。"
      );
      return;
    }
    if (!slotEmailCheck.valid) {
      setRedeemError(slotEmailCheck.error || "请检查一下邮箱拼写对不对。");
      return;
    }
    if (slotBlockedNonGoogle) {
      setRedeemError("暂不支持 QQ、163、126、Outlook、iCloud、Yahoo 等非 Google 邮箱，请改填你的 @gmail.com。");
      return;
    }
    if (isGenericSlot) {
      if (!genericSlotEmailMatched) {
        setRedeemError("请先在下方确认框中手动再次输入相同邮箱，确保两次拼写完全一致。");
        return;
      }
      setGenericSlotConfirmOpen(true);
      return;
    }
    setSubmittingRedeem(true);
    try {
      const updated = await redeemPublicCode(code, {
        buyer_email: slotEmailCheck.normalized,
        preflight_confirmed: true,
      });
      setRecord(updated);
      if (updated.status === "needs_manual_review") {
        const nextWechat = sanitizeBuyerSupportWechat(updated.channel, updated.support_wechat);
        pushToast(
          nextWechat ? `已转人工处理，请加微信 ${nextWechat} 联系处理` : "已转人工处理，收藏本页随时看进度",
          "info"
        );
      } else {
        pushToast(
          genericSlotConfig?.submitSuccessToast || "提交成功，已经开始排队拉人",
          "success"
        );
      }
    } catch (err) {
      if (err instanceof ApiError && err.errorCode === "CODE_ALREADY_REDEEMED") {
        pushToast("这个码已经提过货了，已帮你刷新进度", "info");
        await fetchRecord(false);
      } else {
        const message = err instanceof Error ? err.message : "提交没成功，请稍后再试。";
        setRedeemError(message);
        pushToast(message, "error");
      }
    } finally {
      setSubmittingRedeem(false);
    }
  };

  const executeGenericSlotRedeem = async () => {
    if (submittingRedeem) return;
    setRedeemError(null);
    if (!preflightReady) {
      setGenericSlotConfirmOpen(false);
      setRedeemError("请先勾选上方的提货前确认项。");
      return;
    }
    if (!slotEmailCheck.valid || !genericSlotEmailMatched) {
      setGenericSlotConfirmOpen(false);
      setRedeemError("两次输入的邮箱不一致，请核对拼写后再提交。");
      return;
    }
    setSubmittingRedeem(true);
    try {
      const updated = await redeemPublicCode(code, {
        buyer_email: normalizedSlotEmail,
        buyer_email_confirm: normalizedBuyerEmailConfirm,
        preflight_confirmed: true,
      });
      setGenericSlotConfirmOpen(false);
      setRecord(updated);
      if (updated.status === "needs_manual_review") {
        const nextWechat = sanitizeBuyerSupportWechat(updated.channel, updated.support_wechat);
        pushToast(
          nextWechat ? `已转人工处理，请加微信 ${nextWechat} 联系处理` : "已转人工处理，收藏本页随时看进度",
          "info"
        );
      } else if (updated.status === "completed") {
        pushToast(
          profile?.manualRefreshCompletedToast || "官方邀请已发出！快去邮箱查收吧。",
          "success"
        );
      } else {
        pushToast(
          genericSlotConfig?.submitSuccessToast || "提交成功，已为你安排开通",
          "success"
        );
      }
    } catch (err) {
      setGenericSlotConfirmOpen(false);
      if (err instanceof ApiError && err.errorCode === "CODE_ALREADY_REDEEMED") {
        pushToast("这个码已经提过货了，已帮你刷新进度", "info");
        await fetchRecord(false);
      } else {
        const message = err instanceof Error ? err.message : "提交没成功，请稍后再试。";
        setRedeemError(message);
        pushToast(message, "error");
      }
    } finally {
      setSubmittingRedeem(false);
    }
  };

  const executeExclusiveRedeem = async () => {
    if (submittingRedeem) return;
    setRedeemError(null);
    if (!preflightReady) {
      setPaymentConfirmOpen(false);
      setRedeemError("请先勾选上面的四项提货前确认。");
      return;
    }
    if (!slotEmailCheck.valid) {
      setPaymentConfirmOpen(false);
      setRedeemError(slotEmailCheck.error || "请检查一下管理员 Gmail 拼写对不对。");
      return;
    }
    if (exclusiveUsesStoreEmail) {
      setPaymentConfirmOpen(false);
      setRedeemError("请填写你自己的常用管理员 Gmail，不要填成店铺会员邮箱。");
      return;
    }
    if (exclusiveBlockedNonGoogle) {
      setPaymentConfirmOpen(false);
      setRedeemError(
        "暂不支持 QQ、163、126、Outlook、iCloud、Yahoo 等非 Google 邮箱，请改填你建家庭组用的 @gmail.com。"
      );
      return;
    }
    if (exclusiveCustomDomain && !checkPersonalGoogleAccount) {
      setPaymentConfirmOpen(false);
      setRedeemError("请先确认该邮箱是个人 Google 账号，并能创建家庭组。");
      return;
    }
    if (!exclusiveInviteEmail) {
      setPaymentConfirmOpen(false);
      setRedeemError("店铺会员邮箱暂未就绪，请先联系客服确认后再提交。");
      return;
    }
    setSubmittingRedeem(true);
    try {
      const updated = await redeemPublicCode(code, {
        buyer_email: slotEmailCheck.normalized,
        buyer_email_confirm: slotEmailCheck.normalized,
        preflight_confirmed: true,
      });
      setPaymentConfirmOpen(false);
      ++statusReadSeq.current;
      applyVerifiedRecord(updated);
      if (updated.status === "needs_manual_review") {
        const nextWechat = sanitizeBuyerSupportWechat(updated.channel, updated.support_wechat);
        pushToast(
          nextWechat ? `已转人工处理，请加微信 ${nextWechat} 联系处理` : "已转人工处理，收藏本页随时看进度",
          "info"
        );
      } else if (updated.status === "waiting_fulfillment") {
        pushToast(EXCLUSIVE_QUEUE_ACCEPTED_MESSAGE, "info");
      } else if (updated.status === "completed") {
        if (!updated.warranty && !updated.delivery) {
          pushToast("独享家庭组已进组生效，现在可以拉家人一起用", "success");
        } else {
          pushToast("管理员邮箱已提交并自动登记排队，请等待进组生效", "success");
        }
      } else {
        pushToast("商店套餐邮箱领好了，按下面步骤建组就行", "success");
      }
    } catch (err) {
      setPaymentConfirmOpen(false);
      if (err instanceof ApiError && err.errorCode === "CODE_ALREADY_REDEEMED") {
        await fetchRecord(false);
      } else {
        const message = err instanceof Error ? err.message : "提交没成功，请稍后再试。";
        setRedeemError(message);
        pushToast(message, "error");
      }
    } finally {
      setSubmittingRedeem(false);
    }
  };

  const handleExclusiveRedeem = (event: FormEvent) => {
    event.preventDefault();
    setRedeemError(null);
    if (!exclusiveInviteEmail) {
      setRedeemError("店铺会员邮箱暂未就绪，请先联系客服确认后再提交。");
      return;
    }
    if (!preflightReady) {
      setRedeemError("请先勾选上面的四项提货前确认。");
      return;
    }
    if (!slotEmailCheck.valid) {
      setRedeemError(slotEmailCheck.error || "请检查一下管理员 Gmail 拼写对不对。");
      return;
    }
    if (exclusiveUsesStoreEmail) {
      setRedeemError("请填写你自己的常用管理员 Gmail，不要填成店铺会员邮箱。");
      return;
    }
    if (exclusiveBlockedNonGoogle) {
      setRedeemError(
        "暂不支持 QQ、163、126、Outlook、iCloud、Yahoo 等非 Google 邮箱，请改填你建家庭组用的 @gmail.com。"
      );
      return;
    }
    if (exclusiveCustomDomain && !checkPersonalGoogleAccount) {
      setRedeemError("请先确认该邮箱是个人 Google 账号，并能创建家庭组。");
      return;
    }
    setPaymentConfirmOpen(true);
  };

  const handleConfirmPaymentSubmit = () => {
    if (!paymentConfirmOpen) return;
    void executeExclusiveRedeem();
  };

  const handleDirectAccountRedeem = async (event: FormEvent) => {
    event.preventDefault();
    setRedeemError(null);
    if (!checkDirectRule) {
      setRedeemError("请先勾选上方提货与质保须知确认。");
      return;
    }
    setSubmittingRedeem(true);
    try {
      const updated = await redeemPublicCode(code, {
        preflight_confirmed: true,
      });
      setRecord(updated);
      const updatedProfile = getSkuProfile(
        updated.sku_key,
        updated.product_type,
        updated.fulfillment_flow,
        updated.delivery_format
      );
      if (updated.status === "needs_manual_review") {
        const nextWechat = sanitizeBuyerSupportWechat(updated.channel, updated.support_wechat);
        pushToast(
          nextWechat ? `已转人工处理，请加微信 ${nextWechat} 联系处理` : "已转人工处理，收藏本页随时看进度",
          "info"
        );
      } else if (updated.status === "waiting_fulfillment") {
        pushToast(
          updatedProfile.directConfig?.submitWaitingToast || "已受理订单，正在等待自动发货",
          "info"
        );
      } else if (updated.status === "completed") {
        pushToast(
          updatedProfile.directConfig?.submitCompletedToast || "提货内容已出货，请妥善保存",
          "success"
        );
      } else {
        pushToast("提货请求已提交，正在为你处理", "info");
      }
    } catch (err) {
      if (err instanceof ApiError && err.errorCode === "CODE_ALREADY_REDEEMED") {
        pushToast("这个码已经提过货了，已帮你刷新状态", "info");
        await fetchRecord(false);
      } else {
        const message = err instanceof Error ? err.message : "提货没成功，请稍后再试。";
        setRedeemError(message);
        pushToast(message, "error");
      }
    } finally {
      setSubmittingRedeem(false);
    }
  };

  const handleManualRefresh = async () => {
    if (manualRefreshInFlight.current || refreshing || cooldownLeft > 0) return;
    manualRefreshInFlight.current = true;
    // A GET started before this manual check must not overwrite its result.
    const sequence = ++statusReadSeq.current;
    setRefreshing(true);
    try {
      const updated = await refreshPublicCode(code);
      if (sequence !== statusReadSeq.current) return;
      applyVerifiedRecord(updated);
      if (updated.status === "unused") {
        setCooldownLeft(0);
        pushToast(
          isExclusive ? "订单状态已更新，请查看本页。" : "兑换码已恢复可用，直接重新提交提货即可",
          isExclusive ? "info" : "success"
        );
      } else {
        setCooldownLeft(
          updated.cooldown_seconds && updated.cooldown_seconds > 0
            ? updated.cooldown_seconds
            : 15
        );
        const updatedProfile = getSkuProfile(
          updated.sku_key,
          updated.product_type,
          updated.fulfillment_flow,
          updated.delivery_format
        );
        const updatedFlow = updatedProfile.fulfillmentFlow;
        if (updatedFlow === "direct_account") {
          if (updated.status === "completed") {
            pushToast(updatedProfile.manualRefreshCompletedToast, "success");
          } else if (updated.status === "waiting_fulfillment") {
            pushToast(
              `进度已同步，当前状态：${updatedProfile.buyerWaitingStatusLabel}`,
              "info"
            );
          } else {
            pushToast("进度已刷新", "info");
          }
        } else if (updatedFlow === "exclusive_admin") {
          const latestProgressLabel = (updated.fulfillment.progress_label || "").trim();
          if (
            updated.fulfillment.exclusive_activated_at ||
            (updated.status === "completed" && !updated.warranty && !updated.delivery)
          ) {
            pushToast("独享家庭组已确认生效，现在可以拉家人一起用", "success");
          } else if (updated.status === "waiting_fulfillment") {
            pushToast(
              latestProgressLabel
                ? `进度已同步：${latestProgressLabel}`
                : "进度已同步，仍在排队安排进组，无需重复提交",
              "info"
            );
          } else if (
            updated.status === "needs_manual_review" &&
            updated.fulfillment.progress_stage === "action_required"
          ) {
            pushToast(
              latestProgressLabel
                ? `进度已同步：${latestProgressLabel}，请按页面顶部提示核对`
                : "进度已同步，有需要你配合核对的事项，请查看页面顶部提示",
              "info"
            );
          } else if (updated.status === "delivered_pending_warranty") {
            pushToast("会员邮箱已分配好，按下方步骤建组即可", "success");
          } else if (isExclusiveAwaitingActivation(updated, false)) {
            pushToast("进度已同步，仍在等待进组，无需重复提交", "info");
          } else {
            pushToast(latestProgressLabel ? `进度已同步：${latestProgressLabel}` : "进度已刷新", "info");
          }
        } else if (updated.status === "completed") {
          pushToast(updatedProfile.manualRefreshCompletedToast, "success");
        } else {
          pushToast("进度已刷新", "info");
        }
      }
    } catch (err) {
      if (sequence === statusReadSeq.current) {
        setStatusRefreshFailed(true);
        pushToast(
          isExclusive ? "这次没查到最新进度，稍后可再查" : err instanceof Error ? err.message : "刷新没成功，稍后再试",
          "error"
        );
      }
    } finally {
      manualRefreshInFlight.current = false;
      setRefreshing(false);
    }
  };

  const handleBuyerRecheck = async (event: FormEvent) => {
    event.preventDefault();
    if (submittingRecheck) return;
    setRecheckError(null);
    if (!recheckConfirmed) {
      setRecheckError("请先勾选“我已按上面步骤处理完成”。");
      return;
    }
    if (recheckCooldownLeft > 0) {
      setRecheckError(
        `冷却中，请等待 ${formatCooldownClockLabel(recheckCooldownLeft)} 后再发起重新核对。`
      );
      return;
    }
    setSubmittingRecheck(true);
    try {
      const trimmedNote = recheckNote.trim();
      const updated = await recheckPublicCode(code, {
        confirmed: true,
        ...(trimmedNote ? { note: trimmedNote } : {}),
      });
      ++statusReadSeq.current;
      applyVerifiedRecord(updated);
      setRecheckConfirmed(false);
      setRecheckNote("");
      setRecheckError(null);
      pushToast("已收到你的重新核对申请，正在为你重新检查进度", "success");
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.retryAfterSeconds && err.retryAfterSeconds > 0) {
          setRecheckCooldownLeft(err.retryAfterSeconds);
        }
        setRecheckError(err.message);
        pushToast(err.message, "error");
      } else {
        const message = err instanceof Error ? err.message : "重新核对申请未成功，请稍后再试。";
        setRecheckError(message);
        pushToast(message, "error");
      }
    } finally {
      setSubmittingRecheck(false);
    }
  };

  const warrantyEmailCheck = validateGmailInput(adminEmail);
  const storeEmail =
    record && isExclusive && record.delivery
      ? record.delivery.account_text ||
        record.delivery.credentials?.find((item) => item.value)?.value ||
        ""
      : "";
  const warrantyUsesStoreEmail =
    adminEmail.trim().length > 0 &&
    ((Boolean(storeEmail) &&
      adminEmail.trim().toLowerCase() === storeEmail.trim().toLowerCase()) ||
      (Boolean(exclusiveInviteEmail) &&
        adminEmail.trim().toLowerCase() === exclusiveInviteEmail.trim().toLowerCase()));
  const warrantyBlockedNonGoogle = Boolean(
    isExclusive &&
      warrantyEmailCheck.valid &&
      !warrantyUsesStoreEmail &&
      isNonGoogleConsumerEmail(warrantyEmailCheck.normalized)
  );

  const executeWarrantySubmit = async () => {
    if (submittingWarranty) return;
    setWarrantyError(null);
    if (warrantyUsesStoreEmail) {
      setWarrantyConfirmOpen(false);
      setWarrantyError("你填成了商店套餐邮箱，这里要填你自己建家庭组用的常用邮箱。");
      return;
    }
    if (warrantyBlockedNonGoogle) {
      setWarrantyConfirmOpen(false);
      setWarrantyError(
        "暂不支持 QQ、163、126、Outlook、iCloud、Yahoo 等非 Google 邮箱，请改填你的 @gmail.com。"
      );
      return;
    }
    if (!warrantyEmailCheck.valid) {
      setWarrantyConfirmOpen(false);
      setWarrantyError(warrantyEmailCheck.error || "请检查一下常用邮箱拼写对不对。");
      return;
    }
    if (!warrantyConfirmReady) return;

    setSubmittingWarranty(true);
    try {
      const trimmedNote = warrantyNote.trim();
      const updated = await submitPublicWarranty(code, {
        admin_email: warrantyEmailCheck.normalized,
        admin_email_confirm: warrantyEmailCheck.normalized,
        ...(trimmedNote ? { note: trimmedNote } : {}),
      });
      setWarrantyConfirmOpen(false);
      ++statusReadSeq.current;
      applyVerifiedRecord(updated);
      setEditingWarranty(false);
      if (isExclusiveAwaitingActivation(updated, false)) {
        setExclusiveWaitDismissed(false);
        writeExclusiveDismissedFlag(code, false);
        pushToast("主邮箱已提交登记，已排入独享套餐交付队列（一般 3-7 小时，最晚 24 小时）", "success");
      } else if (updated.warranty?.status === "registered_upstream") {
        pushToast("主邮箱已完成系统登记，已排入交付队列", "success");
      } else {
        pushToast("主邮箱已提交登记，系统正在为你排入交付队列", "success");
      }
    } catch (err) {
      setWarrantyConfirmOpen(false);
      const message = err instanceof Error ? err.message : "提交登记没成功，请稍后再试。";
      setWarrantyError(message);
      pushToast(message, "error");
    } finally {
      setSubmittingWarranty(false);
    }
  };

  const handleWarrantySubmit = (event: FormEvent) => {
    event.preventDefault();
    if (submittingWarranty) return;
    setWarrantyError(null);
    if (warrantyUsesStoreEmail) {
      setWarrantyError("你填成了商店套餐邮箱，这里要填你自己建家庭组用的常用邮箱。");
      return;
    }
    if (warrantyBlockedNonGoogle) {
      setWarrantyError(
        "暂不支持 QQ、163、126、Outlook、iCloud、Yahoo 等非 Google 邮箱，请改填你的 @gmail.com。"
      );
      return;
    }
    if (!warrantyEmailCheck.valid) {
      setWarrantyError(warrantyEmailCheck.error || "请检查一下常用邮箱拼写对不对。");
      return;
    }
    setWarrantyConfirmPaymentChecked(false);
    setWarrantyConfirmInviteChecked(false);
    setWarrantyConfirmOpen(true);
  };

  const handleConfirmWarrantySubmit = () => {
    if (!warrantyConfirmOpen || !warrantyConfirmReady) return;
    void executeWarrantySubmit();
  };

  const warrantySubmitted =
    record?.warranty?.status === "submitted" || record?.warranty?.status === "registered_upstream";
  const warrantyLocked =
    record?.warranty?.status === "registered_upstream" ||
    Boolean(record?.fulfillment?.exclusive_activated_at);
  const isFullyCompleted = Boolean(record && record.status === "completed" && !exclusiveAwaiting);
  const activeStep = record && flow
    ? resolveStepIndex(flow, record.status, warrantySubmitted, exclusiveAwaiting)
    : 0;
  const steps = profile ? profile.stepperSteps : ["填邮箱", "排队拉人", "收邀请"];

  const accountCredentials =
    record && isExclusive && record.delivery
      ? record.delivery.credentials && record.delivery.credentials.length > 0
        ? record.delivery.credentials
        : record.delivery.account_text
        ? [{ label: "商店套餐邮箱", value: record.delivery.account_text }]
        : []
      : [];
  const extraCredentials = accountCredentials.filter(
    (item) => item.value.trim().toLowerCase() !== storeEmail.trim().toLowerCase()
  );
  const directCredentials =
    record && isDirectAccount && record.delivery
      ? record.delivery.credentials && record.delivery.credentials.length > 0
        ? record.delivery.credentials
        : record.delivery.account_text
        ? [{ label: "账号信息", value: record.delivery.account_text }]
        : []
      : [];
  const directRawText =
    record && isDirectAccount && record.delivery
      ? record.delivery.raw_lines && record.delivery.raw_lines.length > 0
        ? record.delivery.raw_lines.join("\n")
        : directCredentials.map((item) => `${item.label}：${item.value}`).join("\n") ||
          record.delivery.account_text ||
          ""
      : "";
  const directTotpEntry =
    record?.status === "completed" && isDirectAccount
      ? directCredentials.find(
          (cred) => isTwoFactorCredentialLabel(cred.label) && Boolean(extractTotpSecret(cred.value))
        ) ?? null
      : null;
  const directTotpRawValue = directTotpEntry ? directTotpEntry.value : null;
  const directTotpSecret = directTotpRawValue ? extractTotpSecret(directTotpRawValue) : null;
  const directAccountLabel =
    directCredentials.find((cred) => /邮箱|账号|email|account/i.test(cred.label))?.value ||
    record?.code ||
    "account";
  const totpSkuKey = record?.sku_key ?? null;
  const totpPeriodSeconds = totpSnapshot?.periodSeconds ?? 30;
  const totpDigits = totpSnapshot?.code.length ?? 6;
  const totpOtpAuthUri = useMemo(() => {
    if (!directTotpSecret || !totpSkuKey) return null;
    return buildOtpAuthUri({
      secret: directTotpSecret,
      accountName: directAccountLabel,
      issuer: resolveTotpIssuer(totpSkuKey),
      periodSeconds: totpPeriodSeconds,
      digits: totpDigits,
    });
  }, [directTotpSecret, directAccountLabel, totpSkuKey, totpPeriodSeconds, totpDigits]);
  const totpQrData = useMemo(
    () => (totpOtpAuthUri ? generateQrSvgData(totpOtpAuthUri) : null),
    [totpOtpAuthUri]
  );
  const canDownloadRenewalIcs = Boolean(record && inferSkuValidityDays(record.sku_key));

  const handleDownloadCredentialBackup = () => {
    if (!record || !directRawText) return;
    const backupLines = [
      `【${buyerBrand.brandName} · 提货凭据备份】`,
      `兑换码：${record.code}`,
      `商品：${record.sku_title}`,
      `出货时间：${formatDateTime(record.delivery?.delivered_at || record.updated_at)}`,
      "",
      "--- 账号 / 密钥明细 ---",
      directRawText,
      "",
      "安全提示：请妥善保管本文件，切勿发送给无关人员。",
    ].join("\n");
    downloadTextFile(`redeem-${record.code}-credentials.txt`, backupLines);
    pushToast("已导出 .txt 凭据备份文件，请妥善保存", "success");
  };

  const handleDownloadRenewalReminder = () => {
    if (!record) return;
    const ok = downloadRenewalIcs({
      code: record.code,
      skuKey: record.sku_key,
      skuTitle: record.sku_title,
      deliveredAt:
        record.fulfillment.exclusive_activated_at ||
        record.delivery?.delivered_at ||
        record.fulfillment.completed_at ||
        record.updated_at,
      brandName: buyerBrand.brandName,
      redeemUrl: typeof window !== "undefined" ? window.location.href : undefined,
    });
    if (ok) {
      pushToast("已生成 .ics 到期续费提醒日历（提前 3 天提醒）", "success");
    }
  };

  useEffect(() => {
    if (!directTotpRawValue || !isWebCryptoTotpSupported()) {
      setTotpSnapshot(null);
      return;
    }
    let cancelled = false;
    const refreshTotp = async () => {
      const next = await generateTotpSnapshot(directTotpRawValue, Date.now());
      if (!cancelled) {
        setTotpSnapshot(next);
      }
    };
    void refreshTotp();
    const timerId = window.setInterval(() => {
      void refreshTotp();
    }, 1000);
    return () => {
      cancelled = true;
      window.clearInterval(timerId);
    };
  }, [directTotpRawValue]);
  const buyerWarrantyBadge = getBuyerWarrantyBadgeMeta(
    record?.warranty?.status,
    Boolean(record?.fulfillment.exclusive_activated_at)
  );
  const isBuyerGmail =
    Boolean(
      record?.buyer_email_masked && /@(gmail|googlemail)\.com$/i.test(record.buyer_email_masked)
    ) || (isGoogleUltraSlot && !record?.buyer_email_masked);
  const hasMobileGmailDock = Boolean(
    record && isGoogleUltraSlot && record.status === "completed" && isBuyerGmail
  );
  const chibiBubbleText =
    record?.status === "needs_manual_review"
      ? supportWechat
        ? `已转人工处理，加微信 ${supportWechat} 让我帮你跟进`
        : "订单正在人工处理，带兑换码联系客服即可"
      : isExclusive
    ? record?.status === "waiting_fulfillment" ||
      record?.status === "validating" ||
      record?.status === "purchasing"
      ? "管理员邮箱已进入队列，关掉本页也不掉队"
      : exclusiveAwaiting
      ? "一般 3-7 小时进组，关掉本页也不掉队"
      : exclusiveActivated
      ? "家庭组已生效，快去拉 4 位家人共享吧"
      : record?.status === "delivered_pending_warranty"
      ? "发完家庭组邀请记得回来填你的常用主邮箱"
      : "关好付款资料并邀请店铺邮箱后，填管理员 Gmail 就能排队"
    : profile
    ? record?.status === "completed"
      ? profile.chibiCompletedBubble
      : record?.status === "waiting_fulfillment" ||
        record?.status === "validating" ||
        record?.status === "purchasing"
      ? profile.chibiWaitingBubble
      : profile.chibiUnusedBubble
    : "没看到邀请邮件记得翻垃圾箱";
  const renderSubmitError = (message: string) => (
    <div className="callout callout-danger" role="alert">
      <CastoriceIcon name="alert" size={18} className="callout-icon" />
      <div className="stack-sm">
        <div>{message}</div>
        {supportWechat ? (
          <div className="support-wechat-inline">
            <span>
              需要人工处理请加微信 <strong className="mono">{supportWechat}</strong> 让我帮你处理
            </span>
            <CopyButton
              text={supportWechat}
              label="复制微信号"
              copiedLabel="✓ 已复制微信号"
              toastMessage={`已复制微信号 ${supportWechat}，去微信添加即可`}
              variant="secondary"
              size="sm"
            />
          </div>
        ) : null}
      </div>
    </div>
  );
  const exclusiveWarrantyNotice = (
    <div className="inset-panel stack-sm">
      <strong style={{ fontSize: 13.5 }}>使用与售后须知</strong>
      <ol className="guide-steps">
        <li>
          <strong>千万别把会员邮箱踢出家庭组</strong>，踢掉立刻掉会员且不保修。
        </li>
        <li>
          <strong>质保 30 天</strong>（从开通生效起算），非个人原因掉会员免费保修；提交排队后非商品问题不支持全额退款。
        </li>
        <li>自己账号被封、登不上不保修。</li>
        <li>
          个人原因（封号、12 个月换组限制、误踢会员邮箱）导致用不了，补救或换号收{" "}
          <strong>79.9 元</strong>（不保证一定恢复）。
        </li>
      </ol>
    </div>
  );

  return (
    <div className={`buyer-page ${hasMobileGmailDock ? "buyer-page--has-sticky-cta" : ""}`}>
      {!isWhiteLabel ? <BuyerWallpaper variant="detail" /> : null}
      <div className="buyer-container">
        <header className="buyer-topbar">
          {isWhiteLabel ? (
            <div className="brand-lockup">
              <span className="brand-mark" aria-hidden="true">
                <CastoriceIcon name="shield" size={24} />
              </span>
              <span className="brand-lockup-title">{buyerBrand.brandName}</span>
            </div>
          ) : (
            <>
              <Link to="/" className="brand-lockup" onClick={handleBackHome}>
                <span className="brand-mark" aria-hidden="true">
                  <CastoriceIcon name="emblem" size={30} />
                </span>
                <span className="brand-lockup-title">{buyerBrand.brandName}</span>
              </Link>
              <div className="buyer-topbar-actions">
                <WallpaperMotionToggle surface="light" />
                <Link to="/" className="btn btn-ghost btn-sm buyer-back-btn" onClick={handleBackHome}>
                  <CastoriceIcon name="arrow-left" size={15} />
                  <span>换个兑换码</span>
                </Link>
              </div>
            </>
          )}
        </header>

        {loading ? (
          <section className="card stack redeem-card-morph" aria-label="正在加载兑换码信息">
            <div className="row-between">
              <div className="skeleton" style={{ width: 96, height: 26 }} />
              <div className="skeleton" style={{ width: 84, height: 26 }} />
            </div>
            <div className="skeleton" style={{ width: "78%", height: 28 }} />
            <div className="skeleton" style={{ width: "100%", height: 50 }} />
            <div className="skeleton" style={{ width: "100%", height: 140 }} />
          </section>
        ) : notFoundMessage ? (
          <section
            className="card stack redeem-card-morph"
            style={{ textAlign: "center", padding: "36px 24px" }}
          >
            <CastoriceIcon name="alert" size={40} style={{ margin: "0 auto" }} />
            <div>
              <h1 className="card-title">未找到该兑换码</h1>
              <p className="card-subtitle">{notFoundMessage}</p>
            </div>
            {!isWhiteLabel ? (
              <div className="row" style={{ justifyContent: "center" }}>
                <Link to="/" className="btn btn-primary" onClick={handleBackHome}>
                  <CastoriceIcon name="arrow-left" size={16} />
                  返回重新输入
                </Link>
              </div>
            ) : null}
          </section>
        ) : loadError ? (
          <section
            className="card stack redeem-card-morph"
            style={{ textAlign: "center", padding: "36px 24px" }}
          >
            <CastoriceIcon name="alert" size={40} style={{ margin: "0 auto" }} />
            <div>
              <h1 className="card-title">暂时无法加载订单</h1>
              <p className="card-subtitle">{loadError}</p>
            </div>
            <div className="row" style={{ justifyContent: "center" }}>
              <button type="button" className="btn btn-primary" onClick={() => void fetchRecord(false)}>
                <CastoriceIcon name="refresh" size={15} />
                <span>重新加载</span>
              </button>
              {!isWhiteLabel ? (
                <Link to="/" className="btn btn-secondary" onClick={handleBackHome}>
                  返回首页
                </Link>
              ) : null}
            </div>
          </section>
        ) : record ? (
          <>
            {/* Voucher Summary Card */}
            <section className="card stack voucher-summary-card redeem-card-morph">
              <ChibiSticker
                variant="mail"
                springEntrance
                bubbleText={chibiBubbleText}
                whiteLabel={isWhiteLabel}
              />

              <div
                className={`voucher-head ${isWhiteLabel ? "" : "voucher-head--with-sticker"} redeem-stagger-block`}
                style={staggerStyle(0)}
              >
                <div className="row-between">
                  <div className="row" style={{ gap: 8 }}>
                    <span
                      className={`sku-tag ${
                        isExclusive ? "sku-tag-exclusive" : "sku-tag-shared"
                      }`}
                    >
                      {getSkuShortLabel(record.sku_key)}
                    </span>
                    {buyerStatusMeta ? (
                      <ToneBadge
                        label={buyerStatusMeta.label}
                        tone={buyerStatusMeta.tone}
                        pulse={Boolean(buyerStatusMeta.pulse)}
                        shimmer={isFullyCompleted}
                      />
                    ) : null}
                  </div>
                </div>
                <h1 className="card-title" style={{ fontSize: 20 }}>
                  {record.sku_title}
                </h1>
              </div>

              <div className="voucher-meta-bar redeem-stagger-block" style={staggerStyle(1)}>
                <div className="voucher-code-pill">
                  <span className="voucher-code-label">兑换码</span>
                  <span className="voucher-code-value">{record.code}</span>
                </div>
                <CopyButton
                  text={record.code}
                  label="复制兑换码"
                  copiedLabel="✓ 已复制"
                  toastMessage="兑换码已复制"
                />
              </div>

              {record.status !== "revoked" && record.status !== "needs_manual_review" ? (
                <ol
                  className={`stepper ${isExclusive ? "stepper--four" : ""} redeem-stagger-block`}
                  style={staggerStyle(2)}
                  aria-label="提货进度"
                >
                  {steps.map((label, idx) => {
                    const isDone = idx < activeStep || (isFullyCompleted && idx <= activeStep);
                    const isCurrent = !isDone && idx === activeStep;
                    const showSprite = !isWhiteLabel && idx === activeStep;
                    return (
                      <li
                        key={label}
                        className={`stepper-item ${isDone ? "is-done" : ""} ${showSprite ? "has-sprite" : ""}`}
                        aria-current={isCurrent ? "step" : undefined}
                      >
                        <span className="stepper-num" aria-hidden="true">
                          {isDone ? <CastoriceIcon name="check" size={13} /> : idx + 1}
                        </span>
                        <span className="stepper-label">{label}</span>
                        {showSprite ? (
                          <img
                            src="/assets/stickers/pixel-sprite.png"
                            alt=""
                            aria-hidden="true"
                            decoding="async"
                            draggable={false}
                            className="stepper-sprite"
                          />
                        ) : null}
                      </li>
                    );
                  })}
                </ol>
              ) : null}
            </section>

            <CastoriceWaitingStage
              record={record}
              autoPollIntervalMs={
                exclusiveAwaiting ? EXCLUSIVE_WAIT_POLL_INTERVAL_MS : AUTO_POLL_INTERVAL_MS
              }
              countdownSeconds={autoPollCountdown}
              refreshing={refreshing}
              exclusiveDismissed={exclusiveWaitDismissed}
              whiteLabel={isWhiteLabel}
            />

            {isExclusive &&
            (exclusiveAwaiting ||
              record.status === "waiting_fulfillment" ||
              record.status === "validating" ||
              record.status === "purchasing" ||
              record.status === "needs_manual_review") ? (
              <div className="stack-xs">
                {statusRefreshFailed ? (
                  <div className="callout callout-warning" role="status" data-testid="exclusive-progress-refresh-error">
                    <CastoriceIcon name="alert" size={18} className="callout-icon" />
                    <div>{EXCLUSIVE_PROGRESS_REFRESH_FAILURE}</div>
                  </div>
                ) : null}
                {lastSuccessfulStatusCheck ? (
                  <p className="card-subtitle" data-testid="exclusive-last-status-check">
                    上次成功查进度：<time dateTime={lastSuccessfulStatusCheck}>
                      {formatDateTime(lastSuccessfulStatusCheck)}
                    </time>
                  </p>
                ) : null}
              </div>
            ) : null}

            {/* Revoked */}
            {record.status === "revoked" ? (
              <section className="card stack redeem-stagger-block" style={staggerStyle(3)}>
                <div className="callout callout-danger">
                  <CastoriceIcon name="alert" size={19} className="callout-icon" />
                  <div>
                    <strong>兑换码已作废</strong>
                    <div style={{ marginTop: 4 }}>
                      {record.buyer_notice || "该码已失效或订单已关闭。"}
                    </div>
                  </div>
                </div>
                <p style={{ fontSize: 13.5, color: "var(--ink-3)" }}>{record.support_hint}</p>
              </section>
            ) : null}

            {/* Needs Manual Review (never leaks internal USD/balance details) */}
            {record.status === "needs_manual_review" ? (
              <section className="card stack redeem-stagger-block" style={staggerStyle(3)}>
                {isActionRequiredReview ? (
                  <div
                    className="action-required-banner"
                    data-testid="action-required-banner"
                    role="alert"
                  >
                    <div className="action-required-head">
                      <span className="action-required-pill">需要你配合核对</span>
                      {fulfillmentProgressLabel ? (
                        <strong className="action-required-title">{fulfillmentProgressLabel}</strong>
                      ) : null}
                    </div>

                    {actionReason === "payment_profile_open" ? (
                      <div className="action-required-guide stack-sm">
                        <p className="action-required-body">
                          {fulfillmentProgressHint ||
                            "检测到你提交的谷歌账号还有未关闭的付款资料，所以暂时无法进组。"}
                        </p>
                        <p className="action-required-subhint">
                          请用你提交的管理员 Gmail 核对付款资料。若页面显示已关闭或未开通，直接点下方重新核对。
                        </p>
                        <PaymentProfileClosureNotice />
                        <div className="action-required-actions">
                          <a
                            href="https://payments.google.com/gp/w/home/settings"
                            target="_blank"
                            rel="noreferrer"
                            className="btn btn-primary btn-sm"
                          >
                            <span>去关闭 Google 付款资料</span>
                            <CastoriceIcon name="external" size={13} />
                          </a>
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            onClick={handleOpenPaymentExample}
                          >
                            <ImageIcon size={14} aria-hidden="true" />
                            <span>查看已关闭示例图</span>
                          </button>
                        </div>
                      </div>
                    ) : actionReason === "invite_missing" ? (
                      <div className="action-required-guide stack-sm">
                        <p className="action-required-body">
                          {fulfillmentProgressHint ||
                            "暂未收到你发出的家庭组邀请，请先检查并向店铺会员邮箱发送邀请。"}
                        </p>
                        <p className="action-required-subhint">
                          打开家庭组页面后，先看右上角头像，确认当前登录的账号与你提交的管理员 Gmail
                          {record.buyer_email_masked ? (
                            <>
                              （<strong className="mono">{record.buyer_email_masked}</strong>）
                            </>
                          ) : null}
                          一致，再向下方店铺会员邮箱发出邀请。
                        </p>
                        {exclusiveInviteEmail ? (
                          <div className="store-email-box store-email-box--compact">
                            <div className="stack-sm grow">
                              <div className="email-line">
                                <span className="email-role-tag email-role-tag-store">
                                  店铺会员邮箱
                                </span>
                                <span className="field-hint">在家庭组里向这个邮箱发送邀请</span>
                              </div>
                              <div className="credential-value">{exclusiveInviteEmail}</div>
                            </div>
                            <CopyButton
                              text={exclusiveInviteEmail}
                              label="复制店铺邮箱"
                              copiedLabel="✓ 已复制邮箱"
                              toastMessage="店铺会员邮箱已复制，去家庭组重新发邀请即可"
                              variant="primary"
                              size="sm"
                            />
                          </div>
                        ) : null}
                        <div className="action-required-actions">
                          <a
                            href="https://g.co/yourfamily"
                            target="_blank"
                            rel="noreferrer"
                            className="btn btn-primary btn-sm"
                          >
                            <span>打开 Google 家庭组页面</span>
                            <CastoriceIcon name="external" size={13} />
                          </a>
                        </div>
                      </div>
                    ) : (
                      <div className="action-required-guide stack-sm">
                        <p className="action-required-body">
                          {fulfillmentProgressHint ||
                            record.buyer_notice ||
                            (showBuyerRecheckPanel
                              ? "请先按提示核对付款资料与家庭组邀请状态，处理完成后可直接发起重新核对。"
                              : "请先按提示核对处理，完成后请带上兑换码联系客服核对。")}
                        </p>
                        {actionHintMentionsPayment || actionHintMentionsFamily ? (
                          <div className="action-required-actions">
                            {actionHintMentionsPayment ? (
                              <>
                                <a
                                  href="https://payments.google.com/gp/w/home/settings"
                                  target="_blank"
                                  rel="noreferrer"
                                  className="btn btn-primary btn-sm"
                                >
                                  <span>去关闭 Google 付款资料</span>
                                  <CastoriceIcon name="external" size={13} />
                                </a>
                                <button
                                  type="button"
                                  className="btn btn-secondary btn-sm"
                                  onClick={handleOpenPaymentExample}
                                >
                                  <ImageIcon size={14} aria-hidden="true" />
                                  <span>查看已关闭示例图</span>
                                </button>
                              </>
                            ) : null}
                            {actionHintMentionsFamily ? (
                              <>
                                <a
                                  href="https://g.co/yourfamily"
                                  target="_blank"
                                  rel="noreferrer"
                                  className="btn btn-secondary btn-sm"
                                >
                                  <span>打开 Google 家庭组页面</span>
                                  <CastoriceIcon name="external" size={13} />
                                </a>
                                {exclusiveInviteEmail ? (
                                  <CopyButton
                                    text={exclusiveInviteEmail}
                                    label="复制店铺邮箱"
                                    copiedLabel="✓ 已复制邮箱"
                                    toastMessage="店铺会员邮箱已复制，去家庭组重新发邀请即可"
                                    variant="secondary"
                                    size="sm"
                                  />
                                ) : null}
                              </>
                            ) : null}
                          </div>
                        ) : null}
                      </div>
                    )}

                    {showBuyerRecheckPanel ? (
                      <form
                        onSubmit={handleBuyerRecheck}
                        className="recheck-panel stack-sm"
                        data-testid="buyer-recheck-form"
                      >
                        <div className="recheck-panel-head">
                          <strong>处理好后，可以直接点这里重新核对</strong>
                          <span className="recheck-remaining-pill">
                            还可自助核对 {buyerRecheckRemaining} 次
                          </span>
                        </div>

                        <label className={`check-card ${recheckConfirmed ? "is-checked" : ""}`}>
                          <input
                            type="checkbox"
                            checked={recheckConfirmed}
                            disabled={submittingRecheck}
                            onChange={(event) => {
                              setRecheckConfirmed(event.target.checked);
                              if (recheckError) setRecheckError(null);
                            }}
                          />
                          <div className="check-card-body">
                            <strong>我已按上面步骤处理完成</strong>
                          </div>
                        </label>

                        <div className="field">
                          <label className="field-label" htmlFor="buyer-recheck-note">
                            补充说明（选填，最多 200 字）
                          </label>
                          <textarea
                            id="buyer-recheck-note"
                            className="textarea"
                            rows={2}
                            maxLength={200}
                            value={recheckNote}
                            disabled={submittingRecheck}
                            onChange={(event) => setRecheckNote(event.target.value)}
                            placeholder="例如：已关闭旧付款资料，并重新向店铺邮箱发出了家庭组邀请"
                          />
                          <span className="field-hint">{recheckNote.length}/200 字</span>
                        </div>

                        {recheckCooldownLeft > 0 ? (
                          <div className="recheck-cooldown-hint" role="status">
                            冷却倒计时 {formatCooldownClockLabel(recheckCooldownLeft)}
                            ，倒计时结束后可再次发起重新核对。
                          </div>
                        ) : null}

                        {recheckError ? (
                          <div className="recheck-error-msg" role="alert">
                            {recheckError}
                          </div>
                        ) : null}

                        <button
                          type="submit"
                          className={`btn btn-primary btn-block ${
                            submittingRecheck ? "is-loading" : ""
                          }`}
                          disabled={
                            !recheckConfirmed ||
                            submittingRecheck ||
                            recheckCooldownLeft > 0 ||
                            !buyerRecheckEligible
                          }
                          aria-busy={submittingRecheck}
                        >
                          {submittingRecheck ? (
                            <>
                              <CastoriceIcon name="refresh" size={16} spin />
                              <span>正在提交重新核对...</span>
                            </>
                          ) : recheckCooldownLeft > 0 ? (
                            <span>
                              冷却中（{formatCooldownClockLabel(recheckCooldownLeft)} 后可重核）
                            </span>
                          ) : (
                            <>
                              <CastoriceIcon name="check" size={16} />
                              <span>我已处理好，立即重新核对</span>
                            </>
                          )}
                        </button>
                      </form>
                    ) : (
                      <div className="recheck-exhausted-box">
                        <div className="recheck-exhausted-text">
                          <strong>
                            {isRecheckableActionReason && buyerRecheckRemaining === 0
                              ? "自助重新核对次数已用完，交由客服人工帮你处理"
                              : "处理完成后请带上兑换码联系客服帮你复核"}
                          </strong>
                          <span>复制下方兑换码发给客服，我们会第一时间核对并推进开通。</span>
                        </div>
                        <CopyButton
                          text={record.code}
                          label="复制兑换码"
                          copiedLabel="✓ 已复制兑换码"
                          toastMessage="兑换码已复制，发给客服即可快速定位处理"
                          variant="primary"
                          size="sm"
                        />
                      </div>
                    )}
                  </div>
                ) : isManualReviewCalm ? (
                  <div
                    className="manual-review-calm-card"
                    data-testid="manual-review-calm-card"
                    role="status"
                  >
                    <div className="manual-review-calm-head">
                      <CastoriceIcon name="refresh" size={18} className="callout-icon" />
                      <div>
                        <strong>{fulfillmentProgressLabel || "客服人工核对中"}</strong>
                        <div style={{ marginTop: 4 }}>
                          {record.buyer_notice ||
                            fulfillmentProgressHint ||
                            "订单正在由客服人工跟进核对，你的排队顺序不会丢失。收藏本页即可随时查看最新进度。"}
                        </div>
                      </div>
                    </div>
                    <div className="manual-review-calm-actions">
                      <CopyButton
                        text={record.code}
                        label="复制兑换码"
                        copiedLabel="✓ 已复制兑换码"
                        toastMessage="兑换码已复制，发给客服即可快速查询"
                        variant="primary"
                        size="sm"
                      />
                    </div>
                  </div>
                ) : (
                  <div className="callout callout-warning">
                    <CastoriceIcon name="refresh" size={18} className="callout-icon" />
                    <div>
                      <strong>客服人工处理中</strong>
                      <div style={{ marginTop: 4 }}>
                        {record.buyer_notice ||
                          (supportWechat
                            ? `订单提交遇到异常，需要人工处理。请加微信 ${supportWechat}，发送兑换码让我帮你处理。`
                            : "已通知客服跟进，收藏本页等自动更新。")}
                      </div>
                    </div>
                  </div>
                )}
                {supportWechat && (!isActionRequiredReview || !showBuyerRecheckPanel) ? (
                  <div className="support-wechat-card">
                    <div className="support-wechat-copy">
                      <span className="support-wechat-label">添加客服微信 · 人工处理</span>
                      <div className="support-wechat-value mono">{supportWechat}</div>
                      <div className="support-wechat-tip">
                        请加微信并发送下方排查凭证或兑换码，我会第一时间帮你处理。
                      </div>
                    </div>
                    <CopyButton
                      text={supportWechat}
                      label="复制微信号"
                      copiedLabel="✓ 已复制微信号"
                      toastMessage={`已复制微信号 ${supportWechat}，去微信添加即可`}
                      variant="primary"
                      size="sm"
                    />
                  </div>
                ) : null}
                {!isActionRequiredReview &&
                !isManualReviewCalm &&
                (isGoogleUltraSlot || hasCompletedExclusiveBefore) ? (
                  <div className="callout callout-danger">
                    <CastoriceIcon name="alert" size={18} className="callout-icon" />
                    <div>
                      <strong>掉组或维护处理中，请勿自行退出家庭组</strong>
                      <div style={{ marginTop: 4 }}>
                        主动退组可能触发 Google 12 个月换组冷却限制，耐心等客服补发或修复即可。
                      </div>
                    </div>
                  </div>
                ) : null}
                <div className="kv-grid">
                  <div className="kv-item">
                    <div className="kv-label">当前状态</div>
                    <div className="kv-value">{fulfillmentProgressLabel || "人工跟进中"}</div>
                  </div>
                  <div className="kv-item">
                    <div className="kv-label">最近更新</div>
                    <div className="kv-value tabular">
                      {formatDateTime(fulfillmentProgressUpdatedAt || record.updated_at)}
                    </div>
                  </div>
                  <div className="kv-item">
                    <div className="kv-label">自动刷新</div>
                    <div className="kv-value tabular">{autoPollCountdown}s 后自动检查</div>
                  </div>
                </div>
                <div className="row-between" style={{ gap: 10, flexWrap: "wrap" }}>
                  <span style={{ fontSize: 13, color: "var(--ink-3)" }}>{record.support_hint}</span>
                  <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                    <CopyButton
                      text={supportTicketText}
                      label="复制客服排查凭证"
                      copiedLabel="✓ 已复制凭证"
                      toastMessage="已复制排查凭证，直接发给客服即可快速定位"
                      variant="primary"
                      size="sm"
                    />
                    <button
                      type="button"
                      className={`btn btn-secondary btn-sm ${refreshing ? "is-loading" : ""}`}
                      disabled={refreshing || cooldownLeft > 0}
                      aria-busy={refreshing}
                      onClick={() => void handleManualRefresh()}
                    >
                      <CastoriceIcon name="refresh" size={15} spin={refreshing} />
                      <span>
                        {refreshing
                          ? "正在查..."
                          : cooldownLeft > 0
                          ? `稍后再查 (${cooldownLeft}s)`
                          : "刷一下状态"}
                      </span>
                    </button>
                  </div>
                </div>
              </section>
            ) : null}

            {/* ===============================================================
                FLOW A1: GOOGLE ULTRA SHARED SLOT (google_ultra_slot)
               =============================================================== */}
            {isGoogleUltraSlot && record.status === "unused" ? (
              <section className="card stack redeem-stagger-block" style={staggerStyle(3)}>
                <div>
                  <h2 className="card-title">填开通会员的邮箱</h2>
                  <p className="card-subtitle">
                    先勾选下面 3 项再填邮箱。提交后一般 3-7 小时发邀请，最晚 24 小时，未超时不用催。
                  </p>
                </div>

                <div className="stack-sm">
                  <label className={`check-card ${checkFamily ? "is-checked" : ""}`}>
                    <input
                      type="checkbox"
                      checked={checkFamily}
                      disabled={submittingRedeem}
                      onChange={(event) => setCheckFamily(event.target.checked)}
                    />
                    <div className="check-card-body">
                      <strong>账号没在家庭组，且 12 个月内没进出过家庭组</strong>（Google 规则：<strong>12 个月内仅能换 1 次家庭组</strong>；点{" "}
                      <a href="https://g.co/yourfamily" target="_blank" rel="noreferrer">
                        g.co/yourfamily <CastoriceIcon name="external" size={13} className="inline-ext-icon" />
                      </a>{" "}
                      检查并退旧组）。
                    </div>
                  </label>

                  <label className={`check-card ${checkPayment ? "is-checked" : ""}`}>
                    <input
                      type="checkbox"
                      checked={checkPayment}
                      disabled={submittingRedeem}
                      onChange={(event) => setCheckPayment(event.target.checked)}
                    />
                    <div className="check-card-body">
                      <strong>已关掉 Google 付款资料</strong>（如页面明确显示未开通或已关闭，可直接勾选。否则先核对下方影响，再到{" "}
                      <a
                        href="https://payments.google.com/gp/w/home/settings"
                        target="_blank"
                        rel="noreferrer"
                      >
                        payments.google.com/gp/w/home/settings{" "}
                        <CastoriceIcon name="external" size={13} className="inline-ext-icon" />
                      </a>{" "}
                      查看设置）。
                      <PaymentProfileClosureNotice />
                      <button
                        type="button"
                        className="payment-example-trigger"
                        onClick={handleOpenPaymentExample}
                      >
                        <ImageIcon size={13} aria-hidden="true" />
                        <span>点击查看关闭完成示例图</span>
                      </button>
                    </div>
                  </label>

                  <label className={`check-card ${checkSlotRule ? "is-checked" : ""}`}>
                    <input
                      type="checkbox"
                      checked={checkSlotRule}
                      disabled={submittingRedeem}
                      onChange={(event) => setCheckSlotRule(event.target.checked)}
                    />
                    <div className="check-card-body">
                      {isAntigravityExclusiveSlot ? (
                        <>
                          <strong>已阅读并同意下方「购买和使用须知」</strong>（含 Antigravity 专用边界、24h 内发邀请排期与换绑服务费说明）。
                        </>
                      ) : isRandomCreditSlot ? (
                        <>
                          <strong>已阅读并同意下方「购买和使用须知」</strong>（含随机积分规则、24h 内发邀请排期与退换说明）。
                        </>
                      ) : (
                        <>
                          <strong>已阅读并同意下方「购买和使用须知」</strong>（含 0 积分车位规则、24h 内发邀请排期与退换说明）。
                        </>
                      )}
                    </div>
                  </label>
                </div>

                <div className="inset-panel stack-sm">
                  <strong style={{ fontSize: 13.5 }}>购买和使用须知</strong>
                  <ol className="guide-steps">
                    <li>
                      {isAntigravityExclusiveSlot ? (
                        <>
                          <strong>100% 独享完整额度 · 30 天质保</strong>：100% 独享完整 Family x20 Ultra 额度（不与其他买家共享额度）；如因店铺原因导致 Ultra 席位丢失，报障后{" "}
                          <strong>24 小时内修复</strong>，超过 24 小时无法修复则退款。
                        </>
                      ) : (
                        <>
                          <strong>质保 30 天会员</strong>，不保个人账号；违规或反代封号不保。
                        </>
                      )}
                    </li>
                    <li>
                      {isAntigravityExclusiveSlot ? (
                        <>
                          <strong>仅限 Antigravity（反重力）使用</strong>：严禁使用{" "}
                          <strong>VEO3 / Google Flow</strong>；一旦系统检测到违规使用将直接移除席位，且不予质保或退款。
                        </>
                      ) : isRandomCreditSlot ? (
                        <>
                          <strong>积分整组共用，随机 0–25,000</strong>
                          ，仅质保 30 天 Ultra 会员，积分不保修；积分被用完、加入延迟或 Google 已停止部署 Veo 3 低优先模式均不保修不退款。
                        </>
                      ) : (
                        <>
                          <strong>0 积分车位禁点 Veo / Flow 等耗积分功能</strong>，误耗积分或点数会被踢且不退款。
                        </>
                      )}
                    </li>
                    <li>
                      {isAntigravityExclusiveSlot ? (
                        <>
                          买家 Gmail 自身异常、受 12 个月限制或填错邮箱等自身账号原因：可换绑其他符合条件的 Gmail 时，收取换绑服务费{" "}
                          <strong>38 元/次</strong>；若因频繁换绑触发主号邀请次数上限导致无法再换绑，因属于买家自身账号原因，不予质保或退款。
                        </>
                      ) : (
                        <>
                          账号受 12 个月限制、没退旧组、没关付款资料或填错邮箱等个人原因，按{" "}
                          <strong>49.9 元</strong>换邮箱或扣 <strong>49.9 元</strong>退余款处理。
                        </>
                      )}
                    </li>
                  </ol>
                </div>

                <form onSubmit={(event) => void handleSlotSubmit(event)} className="stack">
                  <GmailDoubleInput
                    email={buyerEmail}
                    onEmailChange={setBuyerEmail}
                    disabled={submittingRedeem}
                    suppressValidBadge={slotBlockedNonGoogle}
                    primaryLabel="收邀请的邮箱（填你自己的 Gmail）"
                    helperText="邀请将发往你下面填写的这个邮箱（不是店家提供的成品号），提交前请逐字核对拼写。"
                    warningText={
                      isAntigravityExclusiveSlot
                        ? "请填稳定且未受限的自用 Gmail！个人邮箱自身异常换绑需收取换绑服务费 38 元/次，若因频繁换绑触发主号邀请次数上限将无法继续换绑。"
                        : "别填错邮箱！提交就占名额，换邮箱需补 49.9 元手续费。"
                    }
                  />

                  {slotBlockedNonGoogle ? (
                    <div className="callout callout-danger" role="alert">
                      <CastoriceIcon name="alert" size={18} className="callout-icon" />
                      <div>
                        暂不支持 QQ、163、126、Outlook、iCloud、Yahoo 等非 Google 邮箱，请改填你自己的 @gmail.com。
                      </div>
                    </div>
                  ) : null}

                  <div className="presubmit-card" aria-live="polite">
                    <div className="presubmit-title">提交前看一眼</div>
                    <ul className="presubmit-list">
                      <li className={`presubmit-item ${preflightReady ? "is-pass" : ""}`}>
                        {preflightReady ? (
                          <CastoriceIcon name="check" size={15} />
                        ) : (
                          <span className="presubmit-dot" aria-hidden="true" />
                        )}
                        <span>三项确认已勾选</span>
                      </li>
                      <li className={`presubmit-item ${checkSlotRule ? "is-pass" : ""}`}>
                        {checkSlotRule ? (
                          <CastoriceIcon name="check" size={15} />
                        ) : (
                          <span className="presubmit-dot" aria-hidden="true" />
                        )}
                        <span>知晓一旦提交换邮箱需要手续费</span>
                      </li>
                    </ul>
                  </div>

                  {redeemError ? renderSubmitError(redeemError) : null}

                  <button
                    type="submit"
                    className={`btn btn-primary btn-lg btn-block ${submittingRedeem ? "is-loading" : ""}`}
                    disabled={
                      !preflightReady ||
                      !slotEmailCheck.valid ||
                      slotBlockedNonGoogle ||
                      submittingRedeem
                    }
                    aria-busy={submittingRedeem}
                  >
                    {submittingRedeem ? (
                      <>
                        <CastoriceIcon name="refresh" size={17} spin />
                        <span>正在提交...</span>
                      </>
                    ) : (
                      <span>核对好了，提交提货</span>
                    )}
                  </button>
                </form>
              </section>
            ) : null}

            {/* Shared Slot: Waiting / Processing */}
            {isGoogleUltraSlot &&
            (record.status === "waiting_fulfillment" ||
              record.status === "validating" ||
              record.status === "purchasing") ? (
              <section className="card stack redeem-stagger-block" style={staggerStyle(3)}>
                <div className="callout callout-info">
                  <CastoriceIcon name="refresh" size={18} className="callout-icon" />
                  <div>
                    <strong>已排队，等邮件就行</strong>
                    <div style={{ marginTop: 4 }}>
                      一般 3-7 小时发邀请，最晚 24 小时，未超时不用催。收藏本页会自动更新进度。
                    </div>
                  </div>
                </div>

                <div className="kv-grid">
                  <div className="kv-item">
                    <div className="kv-label">{sharedRecipientLabel}</div>
                    <div className="kv-value mono">{record.buyer_email_masked || "-"}</div>
                  </div>
                  <div className="kv-item">
                    <div className="kv-label">已经等了</div>
                    <div className="kv-value tabular">{formatElapsedMinutes(record.fulfillment.elapsed_minutes)}</div>
                  </div>
                  <div className="kv-item">
                    <div className="kv-label">提交时间</div>
                    <div className="kv-value tabular">{formatDateTime(record.fulfillment.submitted_at)}</div>
                  </div>
                  <div className="kv-item">
                    <div className="kv-label">上次查进度</div>
                    <div className="kv-value tabular">{formatDateTime(record.fulfillment.last_polled_at)}</div>
                  </div>
                </div>

                <div className="auto-refresh-pill" aria-live="polite">
                  <CastoriceIcon name="refresh" size={14} />
                  <span>
                    页面可见时每 30 秒自动查一次，下次自动刷新倒计时：
                    <strong className="tabular"> {autoPollCountdown}s</strong>
                  </span>
                </div>

                <div className="row-between">
                  <span style={{ fontSize: 13, color: "var(--ink-3)" }}>{record.support_hint}</span>
                  <button
                    type="button"
                    className={`btn btn-secondary ${refreshing ? "is-loading" : ""}`}
                    disabled={refreshing || cooldownLeft > 0}
                    aria-busy={refreshing}
                    onClick={() => void handleManualRefresh()}
                  >
                    <CastoriceIcon name="refresh" size={15} spin={refreshing} />
                    <span>
                      {refreshing
                        ? "正在查..."
                        : cooldownLeft > 0
                        ? `稍后再查 (${cooldownLeft}s)`
                        : "手动查一下进度"}
                    </span>
                  </button>
                </div>
              </section>
            ) : null}

            {/* Shared Slot: Completed */}
            {isGoogleUltraSlot && record.status === "completed" ? (
              <section className="card stack redeem-stagger-block" style={staggerStyle(3)}>
                <div className="callout callout-success">
                  <CastoriceIcon name="mail" size={20} className="callout-icon" />
                  <div>
                    <strong>邀请已发出，去邮箱查收</strong>
                    <div style={{ marginTop: 4 }}>
                      打开 {is16688 ? "提货时填写的邮箱" : (
                        <span className="mono">{record.buyer_email_masked || "你填的邮箱"}</span>
                      )}，找 Google 家庭组邀请邮件（没看到就翻垃圾箱或推广）。
                    </div>
                  </div>
                </div>

                <div className="kv-grid">
                  <div className="kv-item">
                    <div className="kv-label">{sharedRecipientLabel}</div>
                    <div className="kv-value mono kv-value-email">{record.buyer_email_masked || "-"}</div>
                  </div>
                  <div className="kv-item">
                    <div className="kv-label">发邀请时间</div>
                    <div className="kv-value tabular">{formatDateTime(record.fulfillment.completed_at)}</div>
                  </div>
                </div>

                <div className="inset-panel stack-sm">
                  <strong style={{ fontSize: 13.5 }}>怎么点接受邀请</strong>
                  <ol className="guide-steps">
                    <li>打开邮箱，找标题带 “Google 家庭组” 或 “Join family group” 的邮件。</li>
                    <li>点 <strong>接受邀请</strong>，确认加入即可生效。</li>
                    <li>
                      提示「不在同一国家/地区」：先去付款资料设置页{" "}
                      <a
                        href="https://payments.google.com/gp/w/home/settings"
                        target="_blank"
                        rel="noreferrer"
                      >
                        payments.google.com/gp/w/home/settings{" "}
                        <CastoriceIcon name="external" size={13} className="inline-ext-icon" />
                      </a>{" "}
                      关掉付款资料，再点接受邀请。
                      <button
                        type="button"
                        className="payment-example-trigger"
                        onClick={handleOpenPaymentExample}
                      >
                        <ImageIcon size={13} aria-hidden="true" />
                        <span>点击查看关闭完成示例图</span>
                      </button>{" "}
                      {isAntigravityExclusiveSlot ? (
                        <>
                          提示「12 个月内家庭组限制」或个人邮箱自身异常：可换绑其他符合条件的 Gmail 时收取换绑服务费{" "}
                          <strong>38 元/次</strong>；若因频繁换绑触发主号邀请次数上限导致无法再换绑，因属于买家自身账号原因，不予质保或退款。
                        </>
                      ) : (
                        <>
                          提示「12 个月内家庭组限制」：需补{" "}
                          <strong>49.9 元</strong>换邮箱，或扣 <strong>49.9 元</strong>退款。
                        </>
                      )}
                    </li>
                    {isAntigravityExclusiveSlot ? (
                      <li>
                        <strong>温馨提示</strong>：加入后仅限在 <strong>Antigravity（反重力）</strong>中使用，严禁使用 VEO3 / Google Flow，一旦系统检测到违规使用将直接移除席位且不予质保或退款。
                      </li>
                    ) : null}
                  </ol>
                </div>

                {isBuyerGmail ? (
                  <div className="row redeem-desktop-gmail-cta">
                    <a
                      href="https://mail.google.com"
                      target="_blank"
                      rel="noreferrer"
                      className="btn btn-primary btn-block"
                    >
                      <CastoriceIcon name="mail" size={17} />
                      <span>去 Gmail 收邀请</span>
                      <CastoriceIcon name="external" size={15} />
                    </a>
                  </div>
                ) : null}
                {canDownloadRenewalIcs ? (
                  <div className="buyer-selfserve-bar">
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={handleDownloadRenewalReminder}
                    >
                      <CalendarPlus size={15} aria-hidden="true" />
                      <span>下载到期提醒 (.ics)</span>
                    </button>
                  </div>
                ) : null}
              </section>
            ) : null}

            {/* ===============================================================
                FLOW A2: GENERIC BRAND SLOT (ChatGPT Business / Adobe CC Slot)
               =============================================================== */}
            {isGenericSlot && genericSlotConfig && record.status === "unused" ? (
              <section className="card stack redeem-stagger-block" style={staggerStyle(3)}>
                <div>
                  <h2 className="card-title">{genericSlotConfig.heading}</h2>
                  <p className="card-subtitle">{genericSlotConfig.subtitle}</p>
                </div>

                <div className="stack-sm">
                  {genericSlotConfig.checks.map((checkItem) => {
                    const checked = Boolean(genericSlotChecks[checkItem.id]);
                    return (
                      <label
                        key={checkItem.id}
                        className={`check-card ${checked ? "is-checked" : ""}`}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          disabled={submittingRedeem}
                          onChange={(event) =>
                            setGenericSlotChecks((prev) => ({
                              ...prev,
                              [checkItem.id]: event.target.checked,
                            }))
                          }
                        />
                        <div className="check-card-body">
                          <RichTextLineView item={checkItem} />
                        </div>
                      </label>
                    );
                  })}
                </div>

                {genericSlotConfig.rules.length > 0 ? (
                  <div className="inset-panel stack-sm">
                    <strong style={{ fontSize: 13.5 }}>提货与质保须知</strong>
                    <ol className="guide-steps">
                      {genericSlotConfig.rules.map((ruleItem, idx) => (
                        <li key={idx}>
                          <RichTextLineView item={ruleItem} />
                        </li>
                      ))}
                    </ol>
                  </div>
                ) : null}

                <form onSubmit={(event) => void handleSlotSubmit(event)} className="stack">
                  <GmailDoubleInput
                    email={buyerEmail}
                    onEmailChange={setBuyerEmail}
                    confirmEmail={buyerEmailConfirm}
                    onConfirmEmailChange={setBuyerEmailConfirm}
                    requireConfirmInput
                    primaryLabel={genericSlotConfig.emailLabel}
                    confirmLabel="再次输入确认邮箱（防错填）"
                    confirmPlaceholder="请手动再次输入上方邮箱核对"
                    placeholder={genericSlotConfig.emailPlaceholder}
                    helperText={genericSlotConfig.emailHelper}
                    warningText={genericSlotConfig.emailWarning}
                    disabled={submittingRedeem}
                  />

                  <div className="presubmit-box">
                    <ul className="presubmit-list">
                      <li className={`presubmit-item ${slotEmailCheck.valid ? "is-pass" : ""}`}>
                        {slotEmailCheck.valid ? (
                          <CastoriceIcon name="check" size={15} />
                        ) : (
                          <span className="presubmit-dot" aria-hidden="true" />
                        )}
                        <span>已填好并核对接收邀请的邮箱格式</span>
                      </li>
                      <li className={`presubmit-item ${genericSlotEmailMatched ? "is-pass" : ""}`}>
                        {genericSlotEmailMatched ? (
                          <CastoriceIcon name="check" size={15} />
                        ) : (
                          <span className="presubmit-dot" aria-hidden="true" />
                        )}
                        <span>已手动再次输入确认邮箱且两次一致</span>
                      </li>
                      <li className={`presubmit-item ${preflightReady ? "is-pass" : ""}`}>
                        {preflightReady ? (
                          <CastoriceIcon name="check" size={15} />
                        ) : (
                          <span className="presubmit-dot" aria-hidden="true" />
                        )}
                        <span>已勾选上方全部提货前确认项</span>
                      </li>
                    </ul>
                  </div>

                  {redeemError ? renderSubmitError(redeemError) : null}

                  <button
                    type="submit"
                    className={`btn btn-primary btn-lg btn-block ${submittingRedeem ? "is-loading" : ""}`}
                    disabled={!preflightReady || !genericSlotEmailMatched || submittingRedeem}
                    aria-busy={submittingRedeem}
                  >
                    {submittingRedeem ? (
                      <>
                        <CastoriceIcon name="refresh" size={17} spin />
                        <span>{genericSlotConfig.submittingLabel}</span>
                      </>
                    ) : (
                      <span>{genericSlotConfig.submitLabel}</span>
                    )}
                  </button>
                </form>
              </section>
            ) : null}

            {isGenericSlot &&
            genericSlotConfig &&
            (record.status === "waiting_fulfillment" ||
              record.status === "validating" ||
              record.status === "purchasing") ? (
              <section className="card stack redeem-stagger-block" style={staggerStyle(3)}>
                <div className="callout callout-info">
                  <CastoriceIcon name="refresh" size={18} className="callout-icon" />
                  <div>
                    <strong>{genericSlotConfig.waitingTitle}</strong>
                    <div style={{ marginTop: 4 }}>
                      {record.fulfillment.eta_text || genericSlotConfig.waitingFallbackEta}
                    </div>
                  </div>
                </div>

                <div className="kv-grid">
                  <div className="kv-item">
                    <div className="kv-label">{sharedRecipientLabel}</div>
                    <div className="kv-value mono">{record.buyer_email_masked || "-"}</div>
                  </div>
                  <div className="kv-item">
                    <div className="kv-label">已经等了</div>
                    <div className="kv-value tabular">
                      {formatElapsedMinutes(record.fulfillment.elapsed_minutes)}
                    </div>
                  </div>
                  <div className="kv-item">
                    <div className="kv-label">提交时间</div>
                    <div className="kv-value tabular">
                      {formatDateTime(record.fulfillment.submitted_at)}
                    </div>
                  </div>
                  <div className="kv-item">
                    <div className="kv-label">上次查进度</div>
                    <div className="kv-value tabular">
                      {formatDateTime(record.fulfillment.last_polled_at)}
                    </div>
                  </div>
                </div>

                <div className="auto-refresh-pill" aria-live="polite">
                  <CastoriceIcon name="refresh" size={14} />
                  <span>
                    页面可见时每 30 秒自动查一次，下次自动刷新倒计时：
                    <strong className="tabular"> {autoPollCountdown}s</strong>
                  </span>
                </div>

                <div className="row-between" style={{ gap: 10, flexWrap: "wrap" }}>
                  <span style={{ fontSize: 13, color: "var(--ink-3)" }}>
                    {genericSlotConfig.waitingNote || record.support_hint}
                  </span>
                  <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                    <CopyButton
                      text={supportTicketText}
                      label="复制排查凭证"
                      copiedLabel="✓ 已复制"
                      toastMessage="已复制排查凭证"
                      variant="secondary"
                      size="sm"
                    />
                    <button
                      type="button"
                      className={`btn btn-secondary btn-sm ${refreshing ? "is-loading" : ""}`}
                      disabled={refreshing || cooldownLeft > 0}
                      aria-busy={refreshing}
                      onClick={() => void handleManualRefresh()}
                    >
                      <CastoriceIcon name="refresh" size={15} spin={refreshing} />
                      <span>
                        {refreshing
                          ? "正在查..."
                          : cooldownLeft > 0
                          ? `稍后再查 (${cooldownLeft}s)`
                          : "手动查一下进度"}
                      </span>
                    </button>
                  </div>
                </div>
              </section>
            ) : null}

            {isGenericSlot && genericSlotConfig && record.status === "completed" ? (
              <section className="card stack redeem-stagger-block" style={staggerStyle(3)}>
                <div className="callout callout-success">
                  <CastoriceIcon name="mail" size={20} className="callout-icon" />
                  <div>
                    <strong>{genericSlotConfig.completedBannerTitle}</strong>
                    <div style={{ marginTop: 4 }}>
                      {genericSlotConfig.completedSubtitle}
                    </div>
                  </div>
                </div>

                <div className="kv-grid">
                  <div className="kv-item">
                    <div className="kv-label">{sharedRecipientLabel}</div>
                    <div className="kv-value mono kv-value-email">
                      {record.buyer_email_masked || "-"}
                    </div>
                  </div>
                  <div className="kv-item">
                    <div className="kv-label">发邀请时间</div>
                    <div className="kv-value tabular">
                      {formatDateTime(record.fulfillment.completed_at)}
                    </div>
                  </div>
                </div>

                <div className="inset-panel stack-sm">
                  <strong style={{ fontSize: 13.5 }}>{genericSlotConfig.completedHeading}</strong>
                  <ol className="guide-steps">
                    {genericSlotConfig.completedSteps.map((stepItem, idx) => (
                      <li key={idx}>
                        <RichTextLineView item={stepItem} />
                      </li>
                    ))}
                  </ol>
                </div>

                {genericSlotConfig.completedCtas.length > 0 || isBuyerGmail ? (
                  <div className="row" style={{ gap: 10, flexWrap: "wrap" }}>
                    {genericSlotConfig.completedCtas.map((cta) => (
                      <a
                        key={cta.url}
                        href={cta.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className={`btn ${cta.variant === "primary" ? "btn-primary" : "btn-secondary"}`}
                      >
                        <CastoriceIcon
                          name={cta.variant === "primary" ? "check" : isWhiteLabel ? "shield" : "emblem"}
                          size={16}
                        />
                        <span>{cta.label}</span>
                        <CastoriceIcon name="external" size={14} />
                      </a>
                    ))}
                    {isBuyerGmail ? (
                      <a
                        href="https://mail.google.com"
                        target="_blank"
                        rel="noopener noreferrer"
                        className="btn btn-secondary"
                      >
                        <CastoriceIcon name="mail" size={16} />
                        <span>打开 Gmail 查收邀请</span>
                        <CastoriceIcon name="external" size={14} />
                      </a>
                    ) : null}
                    {canDownloadRenewalIcs ? (
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={handleDownloadRenewalReminder}
                      >
                        <CalendarPlus size={16} aria-hidden="true" />
                        <span>下载到期提醒 (.ics)</span>
                      </button>
                    ) : null}
                  </div>
                ) : null}

                <div className="row-between" style={{ gap: 10, flexWrap: "wrap" }}>
                  <span style={{ fontSize: 13, color: "var(--ink-3)" }}>{record.support_hint}</span>
                  <CopyButton
                    text={supportTicketText}
                    label="复制排查凭证"
                    copiedLabel="✓ 已复制"
                    toastMessage="已复制排查凭证"
                    variant="ghost"
                    size="sm"
                  />
                </div>
              </section>
            ) : null}

            {/* ===============================================================
                FLOW B: EXCLUSIVE ADMIN (ultra_exclusive_admin)
               =============================================================== */}
            {isExclusive && record.status === "unused" ? (
              <section className="card stack redeem-stagger-block" style={staggerStyle(3)}>
                <div>
                  <h2 className="card-title">提交管理员 Gmail 排队开通</h2>
                  <p className="card-subtitle">
                    你自己当组长。按下面 4 步操作，最后核对发邀请的管理员 Gmail，再提交排队。
                  </p>
                </div>

                <form onSubmit={handleExclusiveRedeem} className="stack">
                  <div className="exclusive-checklist">
                    {/* Step 1: Close Google Payments Profile */}
                    <div className={`exclusive-step-card ${checkPayment ? "is-done" : ""}`}>
                      <div className="exclusive-step-head">
                        <span className="exclusive-step-num">1</span>
                        <div className="exclusive-step-title-group">
                          <strong>关闭 Google 付款资料</strong>
                          <span className="exclusive-step-badge">未关会进组失败</span>
                        </div>
                      </div>
                      <p className="exclusive-step-desc">
                        用打算建家庭组的个人 Gmail 核对。若页面明确显示未开通或已关闭，直接勾选进入下一步。
                      </p>
                      <PaymentProfileClosureNotice />
                      <div className="exclusive-step-links">
                        <a
                          href="https://payments.google.com/gp/w/home/settings"
                          target="_blank"
                          rel="noreferrer"
                          className="btn btn-secondary btn-sm"
                        >
                          <span>打开 Google 付款设置</span>
                          <CastoriceIcon name="external" size={13} />
                        </a>
                        <button
                          type="button"
                          className="payment-example-trigger"
                          onClick={handleOpenPaymentExample}
                        >
                          <ImageIcon size={13} aria-hidden="true" />
                          <span>查看关闭完成示例图</span>
                        </button>
                      </div>
                      <label className={`check-card ${checkPayment ? "is-checked" : ""}`}>
                        <input
                          type="checkbox"
                          checked={checkPayment}
                          disabled={submittingRedeem}
                          onChange={(event) => setCheckPayment(event.target.checked)}
                        />
                        <div className="check-card-body">
                          <strong>我已关闭 Google 付款资料（或页面显示未开通/已关闭）</strong>
                        </div>
                      </label>
                    </div>

                    {/* Step 2: Create Google Family Group */}
                    <div className={`exclusive-step-card ${checkFamily ? "is-done" : ""}`}>
                      <div className="exclusive-step-head">
                        <span className="exclusive-step-num">2</span>
                        <div className="exclusive-step-title-group">
                          <strong>创建 Google 家庭组</strong>
                        </div>
                      </div>
                      <p className="exclusive-step-desc">
                        <strong>打开后先看右上角头像，确认登录的是你下面第 4 步要填的管理员 Gmail</strong>
                        （近 12 个月未换过家庭组），再创建家庭组。
                      </p>
                      <div className="exclusive-step-links">
                        <a
                          href="https://g.co/yourfamily"
                          target="_blank"
                          rel="noreferrer"
                          className="btn btn-secondary btn-sm"
                        >
                          <span>打开 Google 家庭组页面</span>
                          <CastoriceIcon name="external" size={13} />
                        </a>
                      </div>
                      <label className={`check-card ${checkFamily ? "is-checked" : ""}`}>
                        <input
                          type="checkbox"
                          checked={checkFamily}
                          disabled={submittingRedeem}
                          onChange={(event) => setCheckFamily(event.target.checked)}
                        />
                        <div className="check-card-body">
                          <strong>我已确认右上角账号无误并创建好 Google 家庭组</strong>
                        </div>
                      </label>
                    </div>

                    {/* Step 3: Invite Store Member Email */}
                    <div
                      className={`exclusive-step-card ${
                        checkExclusiveInvited && Boolean(exclusiveInviteEmail) ? "is-done" : ""
                      }`}
                    >
                      <div className="exclusive-step-head">
                        <span className="exclusive-step-num">3</span>
                        <div className="exclusive-step-title-group">
                          <strong>邀请店铺会员邮箱加入家庭组</strong>
                        </div>
                      </div>
                      <p className="exclusive-step-desc">
                        复制下面的店铺会员邮箱，在家庭组里向它发送成员邀请（进组生效后你还能再拉 4 位家人共享）。
                      </p>
                      {exclusiveInviteEmail ? (
                        <div className="store-email-box" data-testid="exclusive-invite-email-box">
                          <div className="stack-sm grow">
                            <div className="email-line">
                              <span className="email-role-tag email-role-tag-store">
                                店铺会员邮箱
                              </span>
                              <span className="field-hint">
                                去家庭组邀请这个邮箱，别填到下面第 4 步
                              </span>
                            </div>
                            <div className="credential-value">{exclusiveInviteEmail}</div>
                          </div>
                          <CopyButton
                            text={exclusiveInviteEmail}
                            label="复制店铺邮箱"
                            copiedLabel="✓ 已复制邮箱"
                            toastMessage="店铺会员邮箱已复制，去家庭组发邀请即可"
                            variant="primary"
                          />
                        </div>
                      ) : (
                        <div className="callout callout-warning">
                          <CastoriceIcon name="alert" size={18} className="callout-icon" />
                          <div>店铺会员邮箱暂未配置，请联系客服获取后再提交排队。</div>
                        </div>
                      )}
                    </div>

                    {/* Step 4: Enter Admin Gmail */}
                    <div
                      className={`exclusive-step-card ${
                        checkExclusiveInvited &&
                        (!exclusiveCustomDomain || checkPersonalGoogleAccount)
                          ? "is-done"
                          : ""
                      }`}
                    >
                      <div className="exclusive-step-head">
                        <span className="exclusive-step-num">4</span>
                        <div className="exclusive-step-title-group">
                          <strong>填写你发邀请的管理员 Gmail</strong>
                        </div>
                      </div>
                      <GmailDoubleInput
                        email={buyerEmail}
                        onEmailChange={handleExclusiveEmailChange}
                        primaryLabel="你建家庭组并发邀请的管理员 Gmail"
                        warningText="填你自己的管理员 Gmail（别填成第 3 步的店铺会员邮箱，也不支持 QQ/163/Outlook 等非 Google 邮箱）。"
                        disabled={submittingRedeem}
                        suppressValidBadge={
                          exclusiveUsesStoreEmail ||
                          exclusiveBlockedNonGoogle ||
                          exclusiveCustomDomain
                        }
                      />

                      {exclusiveUsesStoreEmail ? (
                        <div className="callout callout-danger" role="alert">
                          <CastoriceIcon name="alert" size={18} className="callout-icon" />
                          <div>
                            你填成了第 3 步的店铺会员邮箱，请改成你自己建家庭组、发邀请的管理员 Gmail。
                          </div>
                        </div>
                      ) : null}

                      {exclusiveBlockedNonGoogle ? (
                        <div className="callout callout-danger" role="alert">
                          <CastoriceIcon name="alert" size={18} className="callout-icon" />
                          <div>
                            暂不支持 QQ、163、Outlook、iCloud、Yahoo 等非 Google 消费邮箱，请改填你在 Google 家庭组里发邀请的{" "}
                            个人 <strong>@gmail.com</strong> 邮箱。
                          </div>
                        </div>
                      ) : null}

                      {exclusiveCustomDomain ? (
                        <div className="workspace-confirm-box">
                          <div className="callout callout-warning" role="status">
                            <CastoriceIcon name="alert" size={18} className="callout-icon" />
                            <div>
                              这个地址不是 <strong>@gmail.com</strong>。工作、学校或组织提供的 Google 账号不能创建家庭组。
                              不确定账号类型时，建议用个人 Gmail，或先联系购买渠道客服确认。
                            </div>
                          </div>
                          <label className={`check-card ${checkPersonalGoogleAccount ? "is-checked" : ""}`}>
                            <input
                              type="checkbox"
                              checked={checkPersonalGoogleAccount}
                              disabled={submittingRedeem}
                              onChange={(event) => setCheckPersonalGoogleAccount(event.target.checked)}
                            />
                            <div className="check-card-body">
                              <strong>
                                我确认这是个人 Google 账号，且已用它成功创建家庭组
                              </strong>
                            </div>
                          </label>
                        </div>
                      ) : null}
                      {exclusiveInviteEmail ? (
                        <>
                          <label className={`check-card ${checkExclusiveInvited ? "is-checked" : ""}`}>
                            <input
                              type="checkbox"
                              checked={checkExclusiveInvited}
                              disabled={submittingRedeem || !exclusiveInviteKey ||
                                (exclusiveCustomDomain && !checkPersonalGoogleAccount)}
                              onChange={(event) =>
                                setConfirmedExclusiveInviteKey(event.target.checked ? exclusiveInviteKey : null)
                              }
                              data-testid="exclusive-invite-confirm"
                            />
                            <div className="check-card-body">
                              <strong>我已用上面填的管理员 Gmail 发出家庭组邀请</strong>
                              <div>邀请发给 <span className="mono">{exclusiveInviteEmail}</span></div>
                            </div>
                          </label>
                          <p className="field-hint">换了管理员邮箱，需要用新邮箱重新核对是否已发邀请。</p>
                        </>
                      ) : null}
                    </div>
                  </div>

                  <label className={`check-card ${checkExclusiveRule ? "is-checked" : ""}`}>
                    <input
                      type="checkbox"
                      checked={checkExclusiveRule}
                      disabled={submittingRedeem}
                      onChange={(event) => setCheckExclusiveRule(event.target.checked)}
                    />
                    <div className="check-card-body">
                      <strong>知晓生效与售后规则</strong>：独享整组含 25,000 Flow 积分（全组共享），请保持家庭组邀请有效且别把店铺邮箱踢出家庭组；提交排队后非商品问题不支持全额退款，个人原因换号或补救收{" "}
                      <strong>79.9 元</strong>（不保证一定恢复）。
                    </div>
                  </label>

                  {exclusiveWarrantyNotice}

                  {redeemError ? renderSubmitError(redeemError) : null}

                  <div
                    className={`exclusive-missing-banner ${
                      exclusiveMissingItems.length === 0 ? "is-ready" : ""
                    }`}
                    role="status"
                    data-testid="exclusive-missing-banner"
                  >
                    {exclusiveMissingItems.length > 0 ? (
                      <>
                        还差 <strong>{exclusiveMissingItems.length}</strong> 项就能提交：
                        {exclusiveMissingItems.join("、")}
                      </>
                    ) : (
                      <>全部准备项已核对完成，点击下方按钮即可提交管理员 Gmail 开始排队。</>
                    )}
                  </div>

                  <button
                    type="submit"
                    className={`btn btn-primary btn-lg btn-block ${submittingRedeem ? "is-loading" : ""}`}
                    disabled={exclusiveMissingItems.length > 0 || submittingRedeem}
                    aria-busy={submittingRedeem}
                  >
                    {submittingRedeem ? (
                      <>
                        <CastoriceIcon name="refresh" size={17} spin />
                        <span>正在提交排队...</span>
                      </>
                    ) : (
                      <>
                        <CastoriceIcon name="check" size={18} />
                        <span>提交管理员 Gmail，开始排队</span>
                      </>
                    )}
                  </button>
                </form>
              </section>
            ) : null}

            {/* Exclusive: Provisioning / Waiting Fulfillment Queue */}
            {isExclusive &&
            (record.status === "validating" ||
              record.status === "purchasing" ||
              record.status === "waiting_fulfillment") ? (
              <section className="card stack redeem-stagger-block" style={staggerStyle(3)}>
                <div className="callout callout-info">
                  <CastoriceIcon name="refresh" size={18} className="callout-icon" />
                  <div>
                    <strong>
                      {record.status === "waiting_fulfillment"
                        ? fulfillmentProgressLabel || "管理员 Gmail 已提交，正在排队安排店铺邮箱进组"
                        : "正在为你提交管理员 Gmail 进入进组队列"}
                    </strong>
                    <div style={{ marginTop: 4 }}>
                      {fulfillmentProgressHint
                        ? `${fulfillmentProgressHint} `
                        : ""}
                      {record.fulfillment.eta_text || "开通时间以本页进度为准"}
                      。无需重复提交，关闭页面不影响排队。
                    </div>
                  </div>
                </div>

                {exclusiveInviteEmail ? (
                  <div className="store-email-box">
                    <div className="stack-sm grow">
                      <div className="email-line">
                        <span className="email-role-tag email-role-tag-store">店铺会员邮箱</span>
                        <span className="field-hint">
                          如还未发送邀请，请立即去{" "}
                          <a href="https://g.co/yourfamily" target="_blank" rel="noreferrer">
                            家庭组页面
                          </a>{" "}
                          邀请此邮箱
                        </span>
                      </div>
                      <div className="credential-value">{exclusiveInviteEmail}</div>
                    </div>
                    <CopyButton
                      text={exclusiveInviteEmail}
                      label="复制店铺邮箱"
                      copiedLabel="✓ 已复制邮箱"
                      toastMessage="店铺会员邮箱已复制"
                      variant="secondary"
                    />
                  </div>
                ) : null}

                <div className="kv-grid">
                  {record.buyer_email_masked ? (
                    <div className="kv-item">
                      <div className="kv-label">你提交的管理员 Gmail</div>
                      <div className="kv-value mono">{record.buyer_email_masked}</div>
                    </div>
                  ) : null}
                  <div className="kv-item">
                    <div className="kv-label">当前阶段</div>
                    <div className="kv-value">
                      {record.status === "waiting_fulfillment"
                        ? fulfillmentProgressLabel || "排队进组中"
                        : "正在提交排队"}
                    </div>
                  </div>
                  <div className="kv-item">
                    <div className="kv-label">已经等了</div>
                    <div className="kv-value tabular">
                      {formatElapsedMinutes(record.fulfillment.elapsed_minutes)}
                    </div>
                  </div>
                  <div className="kv-item">
                    <div className="kv-label">提交时间</div>
                    <div className="kv-value tabular">
                      {formatDateTime(record.fulfillment.submitted_at)}
                    </div>
                  </div>
                  <div className="kv-item">
                    <div className="kv-label">状态更新时间</div>
                    <div className="kv-value tabular">
                      {formatDateTime(
                        fulfillmentProgressUpdatedAt || record.fulfillment.last_polled_at
                      )}
                    </div>
                  </div>
                </div>

                <div className="auto-refresh-pill">
                  <CastoriceIcon name="refresh" size={14} />
                  <span>
                    页面可见时每 30 秒自动查一次，下次自动刷新倒计时：
                    <strong className="tabular"> {autoPollCountdown}s</strong>
                  </span>
                </div>

                <div className="row-between" style={{ gap: 10, flexWrap: "wrap" }}>
                  <span style={{ fontSize: 13, color: "var(--ink-3)" }}>{record.support_hint}</span>
                  <button
                    type="button"
                    className={`btn btn-secondary ${refreshing ? "is-loading" : ""}`}
                    disabled={refreshing || cooldownLeft > 0}
                    aria-busy={refreshing}
                    onClick={() => void handleManualRefresh()}
                  >
                    <CastoriceIcon name="refresh" size={15} spin={refreshing} />
                    <span>
                      {refreshing
                        ? "正在查..."
                        : cooldownLeft > 0
                        ? `稍后再查 (${cooldownLeft}s)`
                        : "手动查一下进度"}
                    </span>
                  </button>
                </div>
              </section>
            ) : null}

            {/* Exclusive: Post-Warranty Delivery Waiting Action Card */}
            {isExclusive && exclusiveAwaiting ? (
              <section
                className={`card stack ewc-card ewc-card--${exclusivePhase} redeem-stagger-block`}
                style={staggerStyle(3)}
                data-testid="exclusive-waiting-action-card"
              >
                {exclusivePhase === "overdue" ? (
                  <div className="ewc-overdue-bar" role="alert">
                    <div className="ewc-overdue-text">
                      <strong>等待已超过 24 小时</strong>
                      <span>
                        请先点下方「去 Google 家庭组看进度」确认是否已入组；若仍显示待接受，请一键复制凭证发客服优先加急。
                      </span>
                    </div>
                    <CopyButton
                      text={supportTicketText}
                      label="复制客服加急凭证"
                      copiedLabel="✓ 已复制凭证"
                      toastMessage="已复制加急排查凭证，直接发给客服即可优先处理"
                      variant="primary"
                      size="sm"
                    />
                  </div>
                ) : null}

                <div className="ewc-cta-grid">
                  <a
                    href="https://g.co/yourfamily"
                    target="_blank"
                    rel="noreferrer"
                    className="btn btn-primary"
                  >
                    <CastoriceIcon name="check" size={16} />
                    <span>去 Google 家庭组看进度</span>
                    <CastoriceIcon name="external" size={14} />
                  </a>
                  <a
                    href="https://gemini.google.com"
                    target="_blank"
                    rel="noreferrer"
                    className="btn btn-secondary"
                  >
                    <CastoriceIcon name={isWhiteLabel ? "shield" : "emblem"} size={16} />
                    <span>去 Gemini 看会员状态</span>
                    <CastoriceIcon name="external" size={14} />
                  </a>
                </div>

                <div className="ewc-footer-bar">
                  <span className="ewc-footer-sync" aria-live="polite">
                    <CastoriceIcon name="refresh" size={14} />
                    <span>
                      关掉页面不影响排队，系统每 60 秒自动同步
                    </span>
                  </span>
                  <div className="ewc-footer-actions">
                    <button
                      type="button"
                      className={`btn btn-secondary btn-sm ${refreshing ? "is-loading" : ""}`}
                      disabled={refreshing || cooldownLeft > 0}
                      aria-busy={refreshing}
                      onClick={() => void handleManualRefresh()}
                    >
                      <CastoriceIcon name="refresh" size={14} spin={refreshing} />
                      <span>
                        {refreshing
                          ? "同步中..."
                          : cooldownLeft > 0
                          ? `稍后再刷 (${cooldownLeft}s)`
                          : "手动刷一下"}
                      </span>
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      data-testid="exclusive-dismiss-wait-btn"
                      onClick={handleDismissExclusiveWait}
                    >
                      我已看到进组生效，收起等待
                    </button>
                  </div>
                </div>
              </section>
            ) : null}

            {/* Exclusive: Reversible Restore Bar When Buyer Dismissed Waiting View */}
            {isExclusive && exclusiveAwaitingRaw && exclusiveWaitDismissed && !exclusiveActivated ? (
              <div
                className="ewc-restore-bar redeem-stagger-block"
                style={staggerStyle(3)}
                data-testid="exclusive-restore-wait-bar"
              >
                <span>已收起等待进度视图 · 如家庭组尚未显示生效，可随时重新展开</span>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  data-testid="exclusive-restore-wait-btn"
                  onClick={handleRestoreExclusiveWait}
                >
                  重新展开进度
                </button>
              </div>
            ) : null}

            {/* Exclusive: Confirmed Activated Card */}
            {isExclusive && exclusiveActivated ? (
              <section
                className="card stack ewc-activated-card redeem-stagger-block"
                style={staggerStyle(3)}
                data-testid="exclusive-activated-card"
              >
                <div className="callout callout-success">
                  <CastoriceIcon name="check" size={20} className="callout-icon" />
                  <div>
                    <strong>独享家庭组已进组生效</strong>
                    <div style={{ marginTop: 4 }}>
                      店铺会员邮箱已加入你的家庭组（确认时间：
                      <span className="tabular">
                        {formatDateTime(exclusiveActivatedAt)}
                      </span>
                      ）。你现在可以直接使用会员，并还能再拉入最多 4 位家人共享。
                    </div>
                  </div>
                </div>
                <div className="ewc-cta-grid">
                  <a
                    href="https://g.co/yourfamily"
                    target="_blank"
                    rel="noreferrer"
                    className="btn btn-primary"
                  >
                    <CastoriceIcon name="check" size={16} />
                    <span>去家庭组管理 / 拉家人</span>
                    <CastoriceIcon name="external" size={14} />
                  </a>
                  <a
                    href="https://gemini.google.com"
                    target="_blank"
                    rel="noreferrer"
                    className="btn btn-secondary"
                  >
                    <CastoriceIcon name={isWhiteLabel ? "shield" : "emblem"} size={16} />
                    <span>去打开 Gemini</span>
                    <CastoriceIcon name="external" size={14} />
                  </a>
                  {canDownloadRenewalIcs ? (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={handleDownloadRenewalReminder}
                    >
                      <CalendarPlus size={16} aria-hidden="true" />
                      <span>添加续费日历 (.ics)</span>
                    </button>
                  ) : null}
                </div>
              </section>
            ) : null}

            {/* Exclusive: Delivered (Pending Warranty or Completed) */}
            {isExclusive && record.status === "delivered_pending_warranty" ? (
              <>
                <section className="card stack redeem-stagger-block" style={staggerStyle(3)}>
                  <div className="row-between">
                    <h2 className="card-title">第 1 步：复制会员邮箱</h2>
                    {record.delivery?.delivered_at ? (
                      <span className="field-hint tabular">
                        领号时间：{formatDateTime(record.delivery.delivered_at)}
                      </span>
                    ) : null}
                  </div>

                  {storeEmail ? (
                    <div className="store-email-box">
                      <div className="stack-sm grow">
                        <div className="email-line">
                          <span className="email-role-tag email-role-tag-store">会员邮箱（商店邮箱）</span>
                          <span className="field-hint">用来拉进家庭组，别填到下面登记框</span>
                        </div>
                        <div className="credential-value">{storeEmail}</div>
                      </div>
                      <CopyButton
                        text={storeEmail}
                        label="复制会员邮箱"
                        toastMessage="会员邮箱已复制"
                        variant="primary"
                      />
                    </div>
                  ) : (
                    <div className="callout callout-info">
                      <CastoriceIcon name="check" size={18} className="callout-icon" />
                      <div>会员邮箱已发出，如果没显示出来请刷新页面或联系客服。</div>
                    </div>
                  )}

                  {extraCredentials.length > 0 ? (
                    <div className="stack-sm">
                      {extraCredentials.map((cred) => (
                        <div key={`${cred.label}-${cred.value}`} className="credential-box">
                          <div className="grow">
                            <div className="credential-label">{cred.label}</div>
                            <div className="credential-value">{cred.value}</div>
                          </div>
                          <CopyButton
                            text={cred.value}
                            label="复制"
                            toastMessage={`已复制${cred.label}`}
                            variant="secondary"
                          />
                        </div>
                      ))}
                    </div>
                  ) : null}
                </section>

                <section className="card stack redeem-stagger-block" style={staggerStyle(4)}>
                  <div>
                    <h2 className="card-title">第 2 步：用常用邮箱建组并邀请它</h2>
                    <p className="card-subtitle">
                      先在自己的常用 Google 账号下建家庭组，再把第 1 步复制的会员邮箱拉进家庭组。
                    </p>
                  </div>
                  <ol className="guide-steps">
                    <li>
                      用你的<strong>常用邮箱</strong>打开{" "}
                      <a href="https://g.co/yourfamily" target="_blank" rel="noreferrer">
                        g.co/yourfamily <CastoriceIcon name="external" size={13} className="inline-ext-icon" />
                      </a>{" "}
                      创建 Google 家庭组。
                    </li>
                    <li>
                      点「发送邀请」，把第 1 步的<strong>会员邮箱</strong>粘进去；对方同意后生效，<strong>还能再拉 4 个人</strong>。
                    </li>
                    <li>
                      发完邀请后完成下方第 3 步，提交<strong>你发邀请的主邮箱</strong>，系统登记后安排进组。
                    </li>
                  </ol>
                </section>

                {/* Delivery Queue Registration Section */}
                <section className="card stack redeem-stagger-block" style={staggerStyle(5)}>
                  <div className="row-between">
                    <div style={{ flex: "1 1 240px", minWidth: 0 }}>
                      <h2 className="card-title">第 3 步：提交主邮箱，登记交付排队</h2>
                      <p className="card-subtitle">
                        填你建家庭组的常用主邮箱（免截图），提交后自动登记独享套餐交付排队。
                      </p>
                    </div>
                    <ToneBadge label={buyerWarrantyBadge.label} tone={buyerWarrantyBadge.tone} />
                  </div>

                  <form onSubmit={handleWarrantySubmit} className="stack">
                    <GmailDoubleInput
                      email={adminEmail}
                      onEmailChange={setAdminEmail}
                      primaryLabel="建家庭组的常用主邮箱"
                      warningText="填你自己建组的常用邮箱，别填成上面的会员邮箱。"
                      disabled={submittingWarranty}
                      suppressValidBadge={warrantyUsesStoreEmail || warrantyBlockedNonGoogle}
                    />

                    {warrantyUsesStoreEmail ? (
                      <div className="callout callout-danger" role="alert">
                        <CastoriceIcon name="alert" size={18} className="callout-icon" />
                        <div>你填成了上面的会员邮箱，请改成你自己的常用邮箱。</div>
                      </div>
                    ) : null}

                    {warrantyBlockedNonGoogle ? (
                      <div className="callout callout-danger" role="alert">
                        <CastoriceIcon name="alert" size={18} className="callout-icon" />
                        <div>
                          暂不支持 QQ、163、126、Outlook、iCloud、Yahoo 等非 Google 邮箱，请改填你建家庭组用的 @gmail.com。
                        </div>
                      </div>
                    ) : null}

                    <div className="field-group">
                      <label className="field-label" htmlFor="warranty-note-input">
                        <span>补充备注（选填）</span>
                        <span className="field-hint tabular">{warrantyNote.length}/300</span>
                      </label>
                      <input
                        id="warranty-note-input"
                        type="text"
                        maxLength={300}
                        enterKeyHint="done"
                        className="input"
                        placeholder="已发家庭组邀请，请帮忙安排进组"
                        value={warrantyNote}
                        onChange={(event) => setWarrantyNote(event.target.value)}
                        disabled={submittingWarranty}
                      />
                    </div>

                    {warrantyError ? renderSubmitError(warrantyError) : null}

                    <button
                      type="submit"
                      className={`btn btn-primary btn-lg btn-block ${submittingWarranty ? "is-loading" : ""}`}
                      disabled={
                        !warrantyEmailCheck.valid ||
                        warrantyUsesStoreEmail ||
                        warrantyBlockedNonGoogle ||
                        submittingWarranty
                      }
                      aria-busy={submittingWarranty}
                    >
                      {submittingWarranty ? (
                        <>
                          <CastoriceIcon name="refresh" size={17} spin />
                          <span>正在提交登记...</span>
                        </>
                      ) : (
                        <>
                          <CastoriceIcon name="check" size={18} />
                          <span>提交主邮箱，进入交付排队</span>
                        </>
                      )}
                    </button>
                  </form>

                  {exclusiveWarrantyNotice}
                </section>
              </>
            ) : null}

            {/* Exclusive: Compact Registered Delivery Summary (Completed / Waiting / Activated) */}
            {isExclusive && record.status === "completed" && isDirectSlotExclusiveCompleted ? (
              <section
                className="card stack redeem-stagger-block"
                style={staggerStyle(4)}
                data-testid="exclusive-delivery-summary"
              >
                <div className="row-between">
                  <h2 className="card-title">交付信息</h2>
                  <ToneBadge label="已进组生效" tone="success" />
                </div>

                {exclusiveInviteEmail ? (
                  <div className="store-email-box">
                    <div className="stack-sm grow">
                      <div className="email-line">
                        <span className="email-role-tag email-role-tag-store">店铺会员邮箱</span>
                        <span className="field-hint">可随时核对家庭组成员，请勿移出家庭组</span>
                      </div>
                      <div className="credential-value">{exclusiveInviteEmail}</div>
                    </div>
                    <CopyButton
                      text={exclusiveInviteEmail}
                      label="复制店铺邮箱"
                      toastMessage="店铺会员邮箱已复制"
                      variant="secondary"
                    />
                  </div>
                ) : null}

                <div className="kv-grid">
                  <div className="kv-item">
                    <div className="kv-label">管理员 Gmail</div>
                    <div className="kv-value mono">{record.buyer_email_masked || "-"}</div>
                  </div>
                  <div className="kv-item">
                    <div className="kv-label">当前状态</div>
                    <div className="kv-value">已进组生效</div>
                  </div>
                  <div className="kv-item">
                    <div className="kv-label">提交时间</div>
                    <div className="kv-value tabular">{formatDateTime(record.fulfillment.submitted_at)}</div>
                  </div>
                  <div className="kv-item">
                    <div className="kv-label">完成时间</div>
                    <div className="kv-value tabular">{formatDateTime(record.fulfillment.completed_at)}</div>
                  </div>
                </div>

                <details className="ewc-notice-details">
                  <summary className="ewc-notice-summary">使用与售后须知</summary>
                  <div className="ewc-notice-body">
                    <ol className="guide-steps">
                      <li>
                        <strong>千万别把店铺会员邮箱踢出家庭组</strong>，踢掉立刻掉会员且不保修。
                      </li>
                      <li>
                        <strong>质保 30 天</strong>（从开通生效起算），非个人原因掉会员免费保修；提交排队后非商品问题不支持全额退款。
                      </li>
                      <li>自己账号被封、登不上不保修。</li>
                      <li>
                        个人原因（封号、12 个月换组限制、误踢会员邮箱）导致用不了，补救或换号收{" "}
                        <strong>79.9 元</strong>（不保证一定恢复）。
                      </li>
                    </ol>
                  </div>
                </details>
              </section>
            ) : null}

            {isExclusive && record.status === "completed" && !isDirectSlotExclusiveCompleted ? (
              <section
                className="card stack redeem-stagger-block"
                style={staggerStyle(4)}
                data-testid="exclusive-delivery-summary"
              >
                <div className="row-between">
                  <h2 className="card-title">已登记的交付信息</h2>
                  <ToneBadge label={buyerWarrantyBadge.label} tone={buyerWarrantyBadge.tone} />
                </div>

                {storeEmail ? (
                  <div className="store-email-box">
                    <div className="stack-sm grow">
                      <div className="email-line">
                        <span className="email-role-tag email-role-tag-store">会员邮箱（商店邮箱）</span>
                        <span className="field-hint">已发放的会员邮箱，可随时核对家庭组成员</span>
                      </div>
                      <div className="credential-value">{storeEmail}</div>
                    </div>
                    <CopyButton
                      text={storeEmail}
                      label="复制会员邮箱"
                      toastMessage="会员邮箱已复制"
                      variant="secondary"
                    />
                  </div>
                ) : null}

                {extraCredentials.length > 0 ? (
                  <div className="stack-sm">
                    {extraCredentials.map((cred) => (
                      <div key={`${cred.label}-${cred.value}`} className="credential-box">
                        <div className="grow">
                          <div className="credential-label">{cred.label}</div>
                          <div className="credential-value">{cred.value}</div>
                        </div>
                        <CopyButton
                          text={cred.value}
                          label="复制"
                          toastMessage={`已复制${cred.label}`}
                          variant="secondary"
                        />
                      </div>
                    ))}
                  </div>
                ) : null}

                {warrantySubmitted && (!editingWarranty || warrantyLocked) ? (
                  <div className="stack-sm">
                    <div className="kv-grid">
                      <div className="kv-item">
                        <div className="kv-label">你的常用主邮箱</div>
                        <div className="kv-value mono">{record.warranty?.admin_email_masked || "-"}</div>
                      </div>
                      <div className="kv-item">
                        <div className="kv-label">登记状态</div>
                        <div className="kv-value">
                          {exclusiveActivated
                            ? "已进组生效"
                            : warrantyLocked
                            ? "已完成系统登记"
                            : "已进入交付排队"}
                        </div>
                      </div>
                      <div className="kv-item">
                        <div className="kv-label">提交时间</div>
                        <div className="kv-value tabular">{formatDateTime(record.warranty?.submitted_at)}</div>
                      </div>
                      <div className="kv-item">
                        <div className="kv-label">领号时间</div>
                        <div className="kv-value tabular">{formatDateTime(record.delivery?.delivered_at)}</div>
                      </div>
                    </div>

                    {record.warranty?.note ? (
                      <div className="inset-panel" style={{ fontSize: 13.5, color: "var(--ink-2)" }}>
                        <span style={{ color: "var(--ink-3)" }}>备注：</span>
                        {record.warranty.note}
                      </div>
                    ) : null}

                    {!warrantyLocked ? (
                      <div className="ewc-edit-bar">
                        <span className="ewc-edit-hint">填错了主邮箱？进组前可随时修改</span>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={() => {
                            setWarrantyError(null);
                            setEditingWarranty(true);
                          }}
                        >
                          修改主邮箱
                        </button>
                      </div>
                    ) : null}
                  </div>
                ) : (
                  <form onSubmit={handleWarrantySubmit} className="stack">
                    <GmailDoubleInput
                      email={adminEmail}
                      onEmailChange={setAdminEmail}
                      primaryLabel="建家庭组的常用主邮箱"
                      warningText="填你自己建组的常用邮箱，别填成上面的会员邮箱。"
                      disabled={submittingWarranty}
                      suppressValidBadge={warrantyUsesStoreEmail || warrantyBlockedNonGoogle}
                    />

                    {warrantyUsesStoreEmail ? (
                      <div className="callout callout-danger" role="alert">
                        <CastoriceIcon name="alert" size={18} className="callout-icon" />
                        <div>你填成了上面的会员邮箱，请改成你自己的常用邮箱。</div>
                      </div>
                    ) : null}

                    {warrantyBlockedNonGoogle ? (
                      <div className="callout callout-danger" role="alert">
                        <CastoriceIcon name="alert" size={18} className="callout-icon" />
                        <div>
                          暂不支持 QQ、163、126、Outlook、iCloud、Yahoo 等非 Google 邮箱，请改填你建家庭组用的 @gmail.com。
                        </div>
                      </div>
                    ) : null}

                    <div className="field-group">
                      <label className="field-label" htmlFor="warranty-note-input">
                        <span>补充备注（选填）</span>
                        <span className="field-hint tabular">{warrantyNote.length}/300</span>
                      </label>
                      <input
                        id="warranty-note-input"
                        type="text"
                        maxLength={300}
                        enterKeyHint="done"
                        className="input"
                        placeholder="已发家庭组邀请，请帮忙安排进组"
                        value={warrantyNote}
                        onChange={(event) => setWarrantyNote(event.target.value)}
                        disabled={submittingWarranty}
                      />
                    </div>

                    {warrantyError ? renderSubmitError(warrantyError) : null}

                    <div className="row">
                      {editingWarranty ? (
                        <button
                          type="button"
                          className="btn btn-secondary"
                          onClick={() => setEditingWarranty(false)}
                          disabled={submittingWarranty}
                        >
                          取消修改
                        </button>
                      ) : null}
                      <button
                        type="submit"
                        className={`btn btn-primary btn-lg grow ${submittingWarranty ? "is-loading" : ""}`}
                        disabled={
                          !warrantyEmailCheck.valid ||
                          warrantyUsesStoreEmail ||
                          warrantyBlockedNonGoogle ||
                          submittingWarranty
                        }
                        aria-busy={submittingWarranty}
                      >
                        {submittingWarranty ? (
                          <>
                            <CastoriceIcon name="refresh" size={17} spin />
                            <span>正在保存登记...</span>
                          </>
                        ) : (
                          <>
                            <CastoriceIcon name="check" size={18} />
                            <span>保存主邮箱登记</span>
                          </>
                        )}
                      </button>
                    </div>
                  </form>
                )}

                <details className="ewc-notice-details">
                  <summary className="ewc-notice-summary">使用与售后须知</summary>
                  <div className="ewc-notice-body">
                    <ol className="guide-steps">
                      <li>
                        <strong>千万别把会员邮箱踢出家庭组</strong>，踢掉立刻掉会员且不保修。
                      </li>
                      <li>
                        <strong>质保 30 天</strong>（从领号起算），非个人原因掉会员免费保修；领号后非商品问题不支持全额退款。
                      </li>
                      <li>自己账号被封、登不上不保修。</li>
                      <li>
                        个人原因（封号、12 个月换组限制、误踢会员邮箱）导致用不了，补救或换号收{" "}
                        <strong>79.9 元</strong>（不保证一定恢复）。
                      </li>
                    </ol>
                  </div>
                </details>
              </section>
            ) : null}

            {/* ===============================================================
                FLOW C: DIRECT DELIVERY (Accounts / Invite Links / API Relay / Vouchers)
               =============================================================== */}
            {isDirectAccount && directConfig && record.status === "unused" ? (
              <section className="card stack redeem-stagger-block" style={staggerStyle(3)}>
                <div>
                  <h2 className="card-title">{directConfig.unusedTitle}</h2>
                  <p className="card-subtitle">{directConfig.unusedSubtitle}</p>
                </div>

                <div className="inset-panel stack-sm">
                  <strong style={{ fontSize: 13.5 }}>提货与质保须知</strong>
                  <ol className="guide-steps">
                    {directConfig.noticeItems.map((noticeItem, idx) => (
                      <li key={idx}>
                        <RichTextLineView item={noticeItem} />
                      </li>
                    ))}
                  </ol>
                </div>

                <label className={`check-card ${checkDirectRule ? "is-checked" : ""}`}>
                  <input
                    type="checkbox"
                    checked={checkDirectRule}
                    disabled={submittingRedeem}
                    onChange={(event) => setCheckDirectRule(event.target.checked)}
                  />
                  <div className="check-card-body">
                    <strong>{directConfig.checkboxText}</strong>
                  </div>
                </label>

                {redeemError ? renderSubmitError(redeemError) : null}

                <form onSubmit={handleDirectAccountRedeem}>
                  <button
                    type="submit"
                    className={`btn btn-primary btn-lg btn-block ${submittingRedeem ? "is-loading" : ""}`}
                    disabled={!preflightReady || submittingRedeem}
                    aria-busy={submittingRedeem}
                  >
                    {submittingRedeem ? (
                      <>
                        <CastoriceIcon name="refresh" size={17} spin />
                        <span>{directConfig.submittingLabel}</span>
                      </>
                    ) : (
                      <>
                        <CastoriceIcon name="check" size={18} />
                        <span>{directConfig.submitLabel}</span>
                      </>
                    )}
                  </button>
                </form>
              </section>
            ) : null}

            {isDirectAccount &&
            directConfig &&
            (record.status === "validating" ||
              record.status === "purchasing" ||
              record.status === "waiting_fulfillment") ? (
              <section className="card stack redeem-stagger-block" style={staggerStyle(3)}>
                <div className="callout callout-info">
                  <CastoriceIcon name="refresh" size={18} className="callout-icon" />
                  <div>
                    <strong>
                      {record.status === "waiting_fulfillment"
                        ? directConfig.waitingTitle
                        : profile?.buyerProcessingStatusLabel || "正在为你自动获取交付内容"}
                    </strong>
                    <div style={{ marginTop: 4 }}>
                      {record.fulfillment.eta_text || directConfig.waitingFallbackEta}
                    </div>
                  </div>
                </div>

                <div className="kv-grid">
                  <div className="kv-item">
                    <div className="kv-label">当前状态</div>
                    <div className="kv-value">
                      {buyerStatusMeta ? buyerStatusMeta.label : "等待处理"}
                    </div>
                  </div>
                  <div className="kv-item">
                    <div className="kv-label">自动刷新</div>
                    <div className="kv-value tabular">{autoPollCountdown}s 后自动检查</div>
                  </div>
                  {record.fulfillment.submitted_at ? (
                    <div className="kv-item">
                      <div className="kv-label">提货时间</div>
                      <div className="kv-value tabular">
                        {formatDateTime(record.fulfillment.submitted_at)}
                      </div>
                    </div>
                  ) : null}
                  {record.fulfillment.elapsed_minutes !== null ? (
                    <div className="kv-item">
                      <div className="kv-label">已等待</div>
                      <div className="kv-value tabular">
                        {formatElapsedMinutes(record.fulfillment.elapsed_minutes)}
                      </div>
                    </div>
                  ) : null}
                </div>

                <div className="row-between" style={{ gap: 10, flexWrap: "wrap" }}>
                  <span style={{ fontSize: 13, color: "var(--ink-3)" }}>
                    {directConfig.waitingNote}
                  </span>
                  <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                    <CopyButton
                      text={supportTicketText}
                      label="复制排查凭证"
                      copiedLabel="✓ 已复制"
                      toastMessage="已复制排查凭证"
                      variant="secondary"
                      size="sm"
                    />
                    <button
                      type="button"
                      className={`btn btn-secondary btn-sm ${refreshing ? "is-loading" : ""}`}
                      disabled={refreshing || cooldownLeft > 0}
                      aria-busy={refreshing}
                      onClick={() => void handleManualRefresh()}
                    >
                      <CastoriceIcon name="refresh" size={15} spin={refreshing} />
                      <span>
                        {refreshing
                          ? "正在查..."
                          : cooldownLeft > 0
                          ? `稍后再查 (${cooldownLeft}s)`
                          : "刷一下状态"}
                      </span>
                    </button>
                  </div>
                </div>
              </section>
            ) : null}

            {isDirectAccount && directConfig && record.status === "completed" ? (
              <section className="card stack redeem-stagger-block" style={staggerStyle(3)}>
                <div className="callout callout-success">
                  <CastoriceIcon name="check" size={19} className="callout-icon" />
                  <div>
                    <strong>{directConfig.completedBannerTitle}</strong>
                    <div style={{ marginTop: 4 }}>
                      {record.fulfillment.completed_at
                        ? `出货时间：${formatDateTime(record.fulfillment.completed_at)}，随时可凭兑换码重新打开本页查看。`
                        : "随时可凭兑换码重新打开本页查看。"}
                    </div>
                  </div>
                </div>

                <div className="stack-sm">
                  <div className="row-between" style={{ gap: 8, flexWrap: "wrap" }}>
                    <strong style={{ fontSize: 14.5 }}>{directConfig.credentialsHeading}</strong>
                    {directRawText ? (
                      <CopyButton
                        text={directRawText}
                        label={directRawText.includes("\n") ? "复制全部信息" : "复制完整一行"}
                        copiedLabel="✓ 已复制全部"
                        toastMessage={directConfig.copyAllToast}
                        variant="primary"
                        size="sm"
                      />
                    ) : null}
                  </div>

                  <div className="credential-box stack-sm">
                    {directCredentials.length > 0 ? (
                      directCredentials.map((cred, idx) => (
                        <div
                          key={`${cred.label}-${idx}`}
                          className="row-between"
                          style={{ gap: 10, alignItems: "center", flexWrap: "wrap" }}
                        >
                          <div style={{ minWidth: 0, flex: 1 }}>
                            <div className="credential-label">{cred.label}</div>
                            <div
                              className="credential-value mono"
                              style={{ fontSize: 14, wordBreak: "break-all" }}
                            >
                              {cred.value}
                            </div>
                          </div>
                          <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                            {isHttpUrl(cred.value) ? (
                              <a
                                href={cred.value.trim()}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="btn btn-secondary btn-sm"
                              >
                                <span>打开链接</span>
                                <CastoriceIcon name="external" size={14} />
                              </a>
                            ) : null}
                            <CopyButton
                              text={cred.value}
                              label="复制"
                              copiedLabel="✓ 已复制"
                              toastMessage={`已复制${cred.label}`}
                              variant="secondary"
                              size="sm"
                            />
                          </div>
                        </div>
                      ))
                    ) : (
                      <div className="credential-value mono" style={{ wordBreak: "break-all" }}>
                        {directRawText || "已出货，如未显示明细请带兑换码联系客服核对"}
                      </div>
                    )}
                  </div>

                  {totpSnapshot ? (
                    <div className="totp-live-card" data-testid="totp-live-card">
                      <div className="totp-live-header">
                        <div className="totp-live-title-group">
                          <span className="totp-live-eyebrow">实时 2FA 动态验证码</span>
                          <span
                            className={`totp-live-countdown ${
                              totpSnapshot.remainingSeconds <= 5 ? "is-expiring" : ""
                            }`}
                          >
                            剩余 {totpSnapshot.remainingSeconds} 秒
                          </span>
                        </div>
                        <CopyButton
                          text={totpSnapshot.code}
                          label={`一键复制 ${totpSnapshot.code.length} 位码`}
                          copiedLabel={`✓ 已复制 ${totpSnapshot.code.length} 位码`}
                          toastMessage={`已复制 ${totpSnapshot.code.length} 位验证码 ${totpSnapshot.code}`}
                          variant="primary"
                          size="sm"
                        />
                      </div>
                      <div className="totp-progress-track" aria-hidden="true">
                        <div
                          className={`totp-progress-fill ${
                            totpSnapshot.remainingSeconds <= 5 ? "is-expiring" : ""
                          }`}
                          style={{
                            width: `${Math.max(
                              4,
                              Math.min(
                                100,
                                Math.round(
                                  (totpSnapshot.remainingSeconds /
                                    Math.max(1, totpSnapshot.periodSeconds)) *
                                    100
                                )
                              )
                            )}%`,
                          }}
                        />
                      </div>
                      <div className="totp-live-body">
                        <div className="stack-sm" style={{ flex: "1 1 200px", minWidth: 0 }}>
                          <div className="totp-live-code mono" aria-live="polite">
                            {totpSnapshot.code.length === 6
                              ? `${totpSnapshot.code.slice(0, 3)} ${totpSnapshot.code.slice(3)}`
                              : totpSnapshot.code}
                          </div>
                          <div className="totp-live-note">
                            纯浏览器本地计算，密钥不上传任何第三方；每 {totpSnapshot.periodSeconds} 秒自动刷新
                            {totpQrData
                              ? "，也可扫描右侧二维码导入 Google / Microsoft Authenticator。"
                              : "。"}
                          </div>
                        </div>
                        {totpQrData ? (
                          <div className="totp-qr-panel" title="使用身份验证器 App 扫描绑定">
                            <svg
                              width="116"
                              height="116"
                              viewBox={`0 0 ${totpQrData.viewBoxSize} ${totpQrData.viewBoxSize}`}
                              shapeRendering="crispEdges"
                              role="img"
                              aria-label="2FA 身份验证器绑定二维码"
                            >
                              <rect
                                width={totpQrData.viewBoxSize}
                                height={totpQrData.viewBoxSize}
                                fill="#FFFFFF"
                              />
                              <path d={totpQrData.pathData} fill="#1E182B" />
                            </svg>
                            <span className="totp-qr-caption">
                              <QrCode
                                size={12}
                                aria-hidden="true"
                                style={{ verticalAlign: "-2px", marginRight: 4 }}
                              />
                              扫码导入验证器
                            </span>
                          </div>
                        ) : null}
                      </div>
                    </div>
                  ) : null}

                  <div className="field-hint">{directConfig.credentialHint}</div>

                  <div className="buyer-selfserve-bar">
                    {directRawText ? (
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={handleDownloadCredentialBackup}
                      >
                        <Download size={15} aria-hidden="true" />
                        <span>导出凭据备份 (.txt)</span>
                      </button>
                    ) : null}
                    {canDownloadRenewalIcs ? (
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={handleDownloadRenewalReminder}
                      >
                        <CalendarPlus size={15} aria-hidden="true" />
                        <span>下载续费提醒 (.ics)</span>
                      </button>
                    ) : null}
                  </div>

                  {isDeveloperApiSku(record.sku_key) ? (
                    <DeveloperApiSnippets
                      skuKey={record.sku_key}
                      rawCredentialText={directRawText}
                    />
                  ) : null}
                </div>

                {directConfig.primaryCtas.length > 0 ? (
                  <div className="row" style={{ gap: 10, flexWrap: "wrap" }}>
                    {directConfig.primaryCtas.map((cta) => (
                      <a
                        key={cta.url}
                        href={cta.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className={`btn ${cta.variant === "primary" ? "btn-primary" : "btn-secondary"}`}
                      >
                        <CastoriceIcon
                          name={cta.variant === "primary" ? "check" : isWhiteLabel ? "shield" : "emblem"}
                          size={16}
                        />
                        <span>{cta.label}</span>
                        <CastoriceIcon name="external" size={14} />
                      </a>
                    ))}
                  </div>
                ) : null}

                <div className="inset-panel stack-sm">
                  <strong style={{ fontSize: 13.5 }}>{directConfig.guideTitle}</strong>
                  <ol className="guide-steps">
                    {directConfig.guideSteps.map((stepItem, idx) => (
                      <li key={idx}>
                        <RichTextLineView item={stepItem} />
                      </li>
                    ))}
                  </ol>
                </div>

                <div className="row-between" style={{ gap: 10, flexWrap: "wrap" }}>
                  <span style={{ fontSize: 13, color: "var(--ink-3)" }}>{record.support_hint}</span>
                  <CopyButton
                    text={supportTicketText}
                    label="复制排查凭证"
                    copiedLabel="✓ 已复制"
                    toastMessage="已复制排查凭证"
                    variant="ghost"
                    size="sm"
                  />
                </div>
              </section>
            ) : null}
          </>
        ) : null}

        <footer className="footer-links">
          <span>{buyerBrand.brandName}</span>
          {!isWhiteLabel ? (
            <>
              <span aria-hidden="true">·</span>
              <Link to="/" onClick={handleBackHome}>
                返回首页
              </Link>
            </>
          ) : null}
        </footer>
      </div>

      {hasMobileGmailDock ? (
        <div className="redeem-mobile-sticky-dock">
          <a
            href="https://mail.google.com"
            target="_blank"
            rel="noreferrer"
            className="btn btn-primary btn-lg btn-block"
          >
            <CastoriceIcon name="mail" size={18} />
            <span>去 Gmail 收邀请</span>
            <CastoriceIcon name="external" size={15} />
          </a>
        </div>
      ) : null}

      <dialog
        ref={paymentExampleDialogRef}
        className="native-dialog payment-example-dialog"
        aria-labelledby="payment-example-dialog-title"
        onClick={handlePaymentDialogBackdropClick}
      >
        <div className="dialog-body">
          <div className="dialog-header">
            <div className="dialog-title-row">
              <h3 id="payment-example-dialog-title" className="card-title" style={{ fontSize: 16.5 }}>
                关闭付款资料完成示例图
              </h3>
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-icon"
              aria-label="关闭示例图"
              onClick={() => paymentExampleDialogRef.current?.close()}
            >
              <CastoriceIcon name="close" size={19} />
            </button>
          </div>

          <p className="payment-example-caption">
            这是设置页面示例。仅看到「添加支付方式」不代表付款资料已关闭，请以 Google 设置页的状态为准。
          </p>
          <PaymentProfileClosureNotice />

          <div className="payment-example-frame">
            {paymentExampleOpen ? (
              <img
                src={paymentClosedExampleUrl}
                alt="Google 付款资料关闭完成后显示的添加支付方式页面示例"
                width={532}
                height={477}
                decoding="sync"
                className="payment-example-img"
              />
            ) : null}
          </div>

          <div className="dialog-actions">
            <a
              href="https://payments.google.com/gp/w/home/settings"
              target="_blank"
              rel="noreferrer"
              className="btn btn-secondary btn-sm"
            >
              <span>去关闭付款资料</span>
              <CastoriceIcon name="external" size={13} />
            </a>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => paymentExampleDialogRef.current?.close()}
            >
              我知道了
            </button>
          </div>
        </div>
      </dialog>

      <dialog
        ref={genericSlotConfirmDialogRef}
        className="native-dialog payment-confirm-dialog generic-slot-confirm-dialog"
        aria-labelledby="generic-slot-confirm-dialog-title"
        aria-describedby="generic-slot-confirm-dialog-desc"
        onClick={handleGenericSlotConfirmBackdropClick}
      >
        <div className="payment-confirm-accent-bar" aria-hidden="true" />
        <div className="dialog-body payment-confirm-body">
          <div className="dialog-header payment-confirm-header">
            <div className="payment-confirm-title-wrap">
              <span className="payment-confirm-badge-icon" aria-hidden="true">
                <CastoriceIcon name="alert" size={22} />
              </span>
              <div className="payment-confirm-heading-group">
                <span className="payment-confirm-eyebrow">
                  {profile?.shortLabel || "席位开通"} · 提交前二次核对
                </span>
                <h3 id="generic-slot-confirm-dialog-title" className="card-title payment-confirm-title">
                  请再次确认接收邀请的邮箱
                </h3>
              </div>
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-icon payment-confirm-close"
              aria-label="关闭确认弹窗"
              disabled={submittingRedeem}
              onClick={handleCloseGenericSlotConfirm}
            >
              <CastoriceIcon name="close" size={18} />
            </button>
          </div>

          <p id="generic-slot-confirm-dialog-desc" className="payment-confirm-desc">
            请确认邮箱拼写无误，提交后系统将立即发起官方席位开通，错填邮箱可能导致无法修改或退换。
          </p>

          <div className="payment-confirm-email-highlight">
            <div className="payment-confirm-email-label">即将提交的接收邀请邮箱</div>
            <div className="payment-confirm-email-value mono">
              {slotEmailCheck.normalized || buyerEmail.trim() || "-"}
            </div>
          </div>

          <div className="dialog-actions payment-confirm-actions">
            <button
              type="button"
              className="btn btn-secondary payment-confirm-cancel"
              disabled={submittingRedeem}
              onClick={handleCloseGenericSlotConfirm}
            >
              返回检查
            </button>
            <button
              type="button"
              className={`btn btn-primary payment-confirm-submit ${submittingRedeem ? "is-loading" : ""}`}
              disabled={submittingRedeem}
              aria-busy={submittingRedeem}
              onClick={() => void executeGenericSlotRedeem()}
            >
              {submittingRedeem ? (
                <>
                  <CastoriceIcon name="refresh" size={16} spin />
                  <span>正在提交开通...</span>
                </>
              ) : (
                <>
                  <CastoriceIcon name="check" size={17} />
                  <span>确认无误，立即提交</span>
                </>
              )}
            </button>
          </div>
        </div>
      </dialog>

      <dialog
        ref={paymentConfirmDialogRef}
        className="native-dialog payment-confirm-dialog"
        aria-labelledby="payment-confirm-dialog-title"
        aria-describedby="payment-confirm-dialog-desc"
        onClick={handlePaymentConfirmBackdropClick}
      >
        <div className="payment-confirm-accent-bar" aria-hidden="true" />
        <div className="dialog-body payment-confirm-body">
          <div className="dialog-header payment-confirm-header">
            <div className="payment-confirm-title-wrap">
              <span className="payment-confirm-badge-icon" aria-hidden="true">
                <CastoriceIcon name="alert" size={22} />
              </span>
              <div className="payment-confirm-heading-group">
                <span className="payment-confirm-eyebrow">整组独享 · 提交前核对</span>
                <h3 id="payment-confirm-dialog-title" className="card-title payment-confirm-title">
                  确认已关付款资料并已邀请店铺邮箱
                </h3>
              </div>
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-icon payment-confirm-close"
              aria-label="关闭确认弹窗"
              disabled={paymentConfirmBusy}
              onClick={handleClosePaymentConfirm}
            >
              <CastoriceIcon name="close" size={18} />
            </button>
          </div>

          <p id="payment-confirm-dialog-desc" className="payment-confirm-desc">
            提交前请用上面填写的同一 Google 账号确认付款资料未开通或已关闭，并核对发给店铺会员邮箱的邀请。
            提交后请保持邀请有效。
          </p>

          <div className="payment-confirm-email-highlight" data-testid="payment-confirm-email-highlight">
            <div className="payment-confirm-email-label">请逐字核对你的管理员 Gmail</div>
            <div className="payment-confirm-email-value mono">
              {slotEmailCheck.normalized || buyerEmail.trim() || "-"}
            </div>
            {exclusiveInviteEmail ? (
              <div className="payment-confirm-email-sub">
                <span>请核对邀请收件人：</span>
                <strong className="mono">{exclusiveInviteEmail}</strong>
              </div>
            ) : null}
          </div>

          <PaymentProfileClosureNotice />
          <div className="payment-confirm-visual">
            <div className="payment-confirm-visual-head">
              <div className="payment-confirm-visual-label">
                <span className="payment-confirm-status-pill">关闭完成示例</span>
                <span>请以 Google 设置页的状态为准</span>
              </div>
              <a
                href="https://payments.google.com/gp/w/home/settings"
                target="_blank"
                rel="noreferrer"
                className="payment-confirm-ext-link"
              >
                <span>去关闭付款资料</span>
                <CastoriceIcon name="external" size={12} />
              </a>
            </div>
            <div className="payment-confirm-image-stage">
              {paymentConfirmOpen ? (
                <img
                  src={paymentClosedExampleUrl}
                  alt="Google 付款资料关闭完成后显示的添加支付方式页面示例"
                  width={532}
                  height={477}
                  decoding="sync"
                  className="payment-confirm-img"
                />
              ) : null}
            </div>
          </div>

          <div className="payment-confirm-tip">
            若有现用订阅、账单或不确定资料状态，先别关闭；请先自行核对或联系购买渠道客服。
          </div>

          <div className="dialog-actions payment-confirm-actions">
            <button
              type="button"
              className="btn btn-secondary payment-confirm-cancel"
              disabled={paymentConfirmBusy}
              onClick={handleClosePaymentConfirm}
            >
              返回检查
            </button>
            <button
              type="button"
              className={`btn btn-primary payment-confirm-submit ${paymentConfirmBusy ? "is-loading" : ""}`}
              disabled={paymentConfirmBusy}
              aria-busy={paymentConfirmBusy}
              onClick={handleConfirmPaymentSubmit}
            >
              {paymentConfirmBusy ? (
                <>
                  <CastoriceIcon name="refresh" size={16} spin />
                  <span>正在提交排队...</span>
                </>
              ) : (
                <>
                  <CastoriceIcon name="check" size={17} />
                  <span>已确认，提交排队</span>
                </>
              )}
            </button>
          </div>
        </div>
      </dialog>

      <dialog
        ref={warrantyConfirmDialogRef}
        className="native-dialog payment-confirm-dialog warranty-confirm-dialog"
        aria-labelledby="warranty-confirm-dialog-title"
        aria-describedby="warranty-confirm-dialog-desc"
        onClick={handleWarrantyConfirmBackdropClick}
      >
        <div className="payment-confirm-accent-bar" aria-hidden="true" />
        <div className="dialog-body payment-confirm-body warranty-confirm-body">
          <div className="dialog-header payment-confirm-header">
            <div className="payment-confirm-title-wrap">
              <span className="payment-confirm-badge-icon" aria-hidden="true">
                <CastoriceIcon name="alert" size={22} />
              </span>
              <div className="payment-confirm-heading-group">
                <span className="payment-confirm-eyebrow">整组独享 · 提交前核对</span>
                <h3 id="warranty-confirm-dialog-title" className="card-title payment-confirm-title">
                  提交前请确认以下两项
                </h3>
              </div>
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-icon payment-confirm-close"
              aria-label="关闭提交确认弹窗"
              disabled={warrantyConfirmBusy}
              onClick={handleCloseWarrantyConfirm}
            >
              <CastoriceIcon name="close" size={18} />
            </button>
          </div>

          <p id="warranty-confirm-dialog-desc" className="payment-confirm-desc">
            未关闭付款资料或还没发出家庭组邀请，都会导致会员邮箱无法进组、需要重新排队。请逐项核对并勾选后再提交。
          </p>

          <PaymentProfileClosureNotice />
          <div className="payment-confirm-visual">
            <div className="payment-confirm-visual-head">
              <div className="payment-confirm-visual-label">
                <span className="payment-confirm-status-pill">关闭完成示例</span>
                <span>请以 Google 设置页的状态为准</span>
              </div>
              <a
                href="https://payments.google.com/gp/w/home/settings"
                target="_blank"
                rel="noreferrer"
                className="payment-confirm-ext-link"
              >
                <span>去关闭付款资料</span>
                <CastoriceIcon name="external" size={12} />
              </a>
            </div>
            <div className="payment-confirm-image-stage">
              {warrantyConfirmOpen ? (
                <img
                  src={paymentClosedExampleUrl}
                  alt="Google 付款资料关闭完成后显示的添加支付方式页面示例"
                  width={532}
                  height={477}
                  decoding="sync"
                  className="payment-confirm-img warranty-confirm-img"
                />
              ) : null}
            </div>
          </div>

          <div className="warranty-confirm-checklist">
            <label
              className={`check-card warranty-confirm-check ${warrantyConfirmPaymentChecked ? "is-checked" : ""}`}
            >
              <input
                type="checkbox"
                checked={warrantyConfirmPaymentChecked}
                disabled={warrantyConfirmBusy}
                onChange={(event) => setWarrantyConfirmPaymentChecked(event.target.checked)}
              />
              <div className="check-card-body">
                <strong>我已确认主邮箱的 Google 付款资料未开通或已关闭</strong>
                <div className="warranty-confirm-check-detail">
                  常用主邮箱{" "}
                  <code className="warranty-confirm-email-pill">{warrantyEmailCheck.normalized}</code>{" "}
                  请以 Google 设置页显示的状态为准。
                </div>
              </div>
            </label>

            <label
              className={`check-card warranty-confirm-check ${warrantyConfirmInviteChecked ? "is-checked" : ""}`}
            >
              <input
                type="checkbox"
                checked={warrantyConfirmInviteChecked}
                disabled={warrantyConfirmBusy}
                onChange={(event) => setWarrantyConfirmInviteChecked(event.target.checked)}
              />
              <div className="check-card-body">
                <strong>我已建好家庭组，并已向会员邮箱发送邀请</strong>
                <div className="warranty-confirm-check-detail">
                  {storeEmail ? (
                    <>
                      已邀请会员邮箱{" "}
                      <code className="warranty-confirm-email-pill">{storeEmail}</code>{" "}
                      加入家庭组。
                    </>
                  ) : (
                    <>已邀请本页领取的会员邮箱加入 Google 家庭组。</>
                  )}{" "}
                  <a
                    href="https://g.co/yourfamily"
                    target="_blank"
                    rel="noreferrer"
                    className="warranty-confirm-inline-link"
                    onClick={(event) => event.stopPropagation()}
                  >
                    <span>去家庭组检查</span>
                    <CastoriceIcon name="external" size={12} />
                  </a>
                </div>
              </div>
            </label>
          </div>

          <div className="dialog-actions payment-confirm-actions">
            <button
              type="button"
              className="btn btn-secondary payment-confirm-cancel"
              disabled={warrantyConfirmBusy}
              onClick={handleCloseWarrantyConfirm}
            >
              返回检查
            </button>
            <button
              type="button"
              className={`btn btn-primary payment-confirm-submit ${warrantyConfirmBusy ? "is-loading" : ""}`}
              disabled={!warrantyConfirmReady || warrantyConfirmBusy}
              aria-busy={warrantyConfirmBusy}
              onClick={handleConfirmWarrantySubmit}
            >
              {warrantyConfirmBusy ? (
                <>
                  <CastoriceIcon name="refresh" size={16} spin />
                  <span>{editingWarranty ? "正在保存登记..." : "正在提交登记..."}</span>
                </>
              ) : (
                <>
                  <CastoriceIcon name="check" size={17} />
                  <span>
                    {editingWarranty ? "确认已关闭并已邀请，保存登记" : "确认已关闭并已邀请，立即提交"}
                  </span>
                </>
              )}
            </button>
          </div>
        </div>
      </dialog>
    </div>
  );
}
