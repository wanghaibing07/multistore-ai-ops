import { type CSSProperties, useEffect, useRef, useState } from "react";
import type { PublicCodeResponse, PublicProgressStage } from "../types/api";
import { resolveBuyerBrand } from "../utils/brand";
import { formatDateTime, formatElapsedMinutes, isExclusiveUltraSku } from "../utils/format";
import { getSkuProfile } from "../utils/skuProfiles";
import { CopyButton } from "./CopyButton";
import "../styles/waiting-stage.css";

export const EXCLUSIVE_WAIT_MAX_MINUTES = 36 * 60;

interface CastoriceWaitingStageProps {
  record: PublicCodeResponse;
  autoPollIntervalMs?: number;
  countdownSeconds?: number;
  refreshing?: boolean;
  exclusiveDismissed?: boolean;
  whiteLabel?: boolean;
}

type WaitingStageMode = "tea" | "courier" | "exclusive_wait" | "none";
type ExclusiveWaitPhase = "golden" | "peak" | "overdue";

interface BurstItem {
  id: number;
  kind: "butterfly" | "star";
  originX: string;
  originY: string;
  deltaX: number;
  deltaY: number;
  rotation: number;
}

interface MilestoneStep {
  title: string;
  detail: string;
  state: "done" | "active" | "pending";
  meta?: string;
}

const TEA_WAIT_ASSET = "/assets/waiting/castorice-tea-wait.png";
const COURIER_RUN_ASSET = "/assets/waiting/castorice-courier-run.png";
const EXCLUSIVE_WAIT_ASSET = "/assets/waiting/castorice-exclusive-wait.webp";
const EXCLUSIVE_CHECK_ASSET = "/assets/waiting/castorice-exclusive-check.webp";
const MINI_BUTTERFLY_ASSET = "/assets/waiting/mini-butterfly-glow.png";

const TEA_REASSURANCE_TIPS = [
  "邮箱已提交，正在排队拉进家庭组，不用重复操作",
  "一般 3-7 小时发邀请，最晚 24 小时；关掉页面也会继续排",
  "发出邀请后页面会自动变绿，记得看收件箱和垃圾箱",
] as const;

const WHITELABEL_BRAND_TERM_RE = /小蝶|紫蝶|瑕蝶|小猫/;

const POKE_HEALING_LINES = [
  "别急呀，小蝶正替你盯着队列进度呢",
  "去喝口水歇会儿，进度到了会自动刷新",
  "紫蝶信使正在穿梭加速中，很快就好",
  "关掉页面也不会掉队，忙完回来看就可以",
  "收到你的戳戳啦，好运和进组通知都在路上",
] as const;

const EXCLUSIVE_POKE_LINES = [
  "你的独享交付排队已登记在案，系统正在按序安排进组",
  "一般 3-7 小时就会同意进组，去忙别的不用一直盯屏",
  "对方一点同意，你就能立马再拉 4 位家人一起用",
  "关掉本页也不会丢进度，随时回来点去家庭组看一眼就行",
  "收到戳戳，紫蝶正在替你守着进组进度",
] as const;

const BLOOM_VECTORS = [
  { dx: -96, dy: -56, rot: -24 },
  { dx: -48, dy: -76, rot: -12 },
  { dx: 0, dy: -84, rot: 4 },
  { dx: 52, dy: -74, rot: 16 },
  { dx: 96, dy: -52, rot: 28 },
  { dx: -72, dy: -22, rot: -18 },
] as const;

function parseFallbackElapsedMinutes(isoText: string | null | undefined): number | null {
  const raw = (isoText || "").trim();
  if (!raw) return null;
  const parsedMs = Date.parse(raw);
  if (Number.isNaN(parsedMs)) return null;
  return Math.max(0, Math.floor((Date.now() - parsedMs) / 60_000));
}

function resolveBaseWarrantyElapsedMinutes(record: PublicCodeResponse): number {
  if (
    typeof record.fulfillment.warranty_elapsed_minutes === "number" &&
    Number.isFinite(record.fulfillment.warranty_elapsed_minutes)
  ) {
    return Math.max(0, Math.floor(record.fulfillment.warranty_elapsed_minutes));
  }
  const fallback = parseFallbackElapsedMinutes(
    record.fulfillment.warranty_submitted_at ?? record.warranty?.submitted_at
  );
  return fallback ?? 0;
}

export function isExclusiveAwaitingActivation(
  record: PublicCodeResponse,
  dismissed = false
): boolean {
  if (dismissed) return false;
  if (!isExclusiveUltraSku(record.sku_key)) return false;
  if (record.status !== "completed") return false;
  const warrantyStatus = record.warranty?.status;
  if (warrantyStatus !== "submitted" && warrantyStatus !== "registered_upstream") {
    return false;
  }
  if (record.fulfillment.exclusive_activated_at) return false;
  const elapsedMinutes = resolveBaseWarrantyElapsedMinutes(record);
  return elapsedMinutes < EXCLUSIVE_WAIT_MAX_MINUTES;
}

function resolveWaitingStageMode(
  record: PublicCodeResponse,
  exclusiveDismissed: boolean
): WaitingStageMode {
  const profile = getSkuProfile(
    record.sku_key,
    record.product_type,
    record.fulfillment_flow,
    record.delivery_format
  );
  const flow = profile.fulfillmentFlow;
  if (
    record.status === "unused" ||
    record.status === "revoked" ||
    record.status === "needs_manual_review"
  ) {
    return "none";
  }

  if (flow === "direct_account") {
    if (
      record.status === "validating" ||
      record.status === "purchasing" ||
      record.status === "waiting_fulfillment"
    ) {
      return "courier";
    }
    return "none";
  }

  if (flow === "google_ultra_slot" || flow === "generic_slot") {
    if (record.status === "waiting_fulfillment") {
      return "tea";
    }
    if (record.status === "validating" || record.status === "purchasing") {
      return "courier";
    }
    return "none";
  }

  if (flow === "exclusive_admin" && record.status === "waiting_fulfillment") {
    return "tea";
  }

  if (isExclusiveAwaitingActivation(record, exclusiveDismissed)) {
    return "exclusive_wait";
  }

  if (
    record.status === "validating" ||
    record.status === "purchasing" ||
    record.status === "waiting_fulfillment" ||
    record.status === "delivered_pending_warranty"
  ) {
    return "courier";
  }

  return "none";
}

function isTerminalCompletedRecord(record: PublicCodeResponse): boolean {
  if (record.status !== "completed") {
    return false;
  }
  if (isExclusiveUltraSku(record.sku_key)) {
    return (
      Boolean(record.fulfillment.exclusive_activated_at) ||
      (!record.warranty && !record.delivery)
    );
  }
  return true;
}

function resolveExclusivePhase(elapsedMinutes: number): ExclusiveWaitPhase {
  if (elapsedMinutes >= 24 * 60) return "overdue";
  if (elapsedMinutes >= 7 * 60) return "peak";
  return "golden";
}

function computeExclusiveSlaPercent(elapsedMinutes: number): number {
  const clamped = Math.max(0, elapsedMinutes);
  if (clamped <= 180) {
    return Math.max(4, Math.round((clamped / 180) * 28));
  }
  if (clamped <= 420) {
    return Math.round(28 + ((clamped - 180) / 240) * 38);
  }
  if (clamped < 1440) {
    return Math.min(98, Math.round(66 + ((clamped - 420) / 1020) * 34));
  }
  return 100;
}

function formatCountdownClock(totalSeconds: number): string {
  const clamped = Math.max(0, Math.floor(totalSeconds));
  const minutes = String(Math.floor(clamped / 60)).padStart(2, "0");
  const seconds = String(clamped % 60).padStart(2, "0");
  return `${minutes}:${seconds}`;
}

function buildDirectExclusiveMilestones(record: PublicCodeResponse): MilestoneStep[] {
  const supportLabel = resolveBuyerBrand(record.channel).supportRoleLabel;
  const stage: PublicProgressStage = record.fulfillment.progress_stage ?? "queued";
  const submittedAt = record.fulfillment.submitted_at;
  const updatedAt =
    record.fulfillment.progress_updated_at || record.fulfillment.last_polled_at || null;

  const step2State: MilestoneStep["state"] =
    stage === "accepted" || stage === "processing" || stage === "completed"
      ? "done"
      : "active";
  const step2Meta =
    stage === "queued" || stage === "submitted"
      ? "排队核验中"
      : stage === "dispatched"
      ? "核验进行中"
      : stage === "action_required"
      ? "需你配合处理"
      : stage === "manual_review"
      ? "人工复核中"
      : "核验通过";
  const step2Detail =
    stage === "queued" || stage === "submitted"
      ? "已接入极速直连优先通道，正在自动核验家庭组邀请与付款资料状态"
      : stage === "dispatched"
      ? "正在核验你的家庭组邀请与付款资料状态，请稍候，无需重复操作"
      : stage === "action_required"
      ? "检测到有前置步骤尚未完成，请按页面指引处理后点击重新核对"
      : stage === "manual_review"
      ? `当前由${supportLabel}人工核对中，请耐心等待本页自动更新`
      : "家庭组邀请与付款资料已核验通过，正在通过优先通道安排开通";

  const step3State: MilestoneStep["state"] =
    stage === "completed"
      ? "done"
      : stage === "accepted" || stage === "processing"
      ? "active"
      : "pending";
  const step3Meta =
    stage === "completed"
      ? "已完成"
      : stage === "processing"
      ? "开通中"
      : stage === "accepted"
      ? "排队开通中"
      : stage === "manual_review"
      ? "等待复核"
      : "待开始";
  const step3Detail =
    stage === "completed"
      ? "管理员权限开通已完成，正在同步最终生效状态"
      : stage === "processing"
      ? "极速直连优先通道正在为你开通管理员权限，请保持家庭组邀请有效，无需重复操作"
      : stage === "accepted"
      ? "已核验通过，正在通过优先通道自动为你开通管理员权限（高峰期最晚 24 小时内）"
      : stage === "manual_review"
      ? `${supportLabel}人工核对完成后，会第一时间继续为你开通管理员权限`
      : "核验通过后由优先通道自动开通管理员权限（高峰期最晚 24 小时内）";

  const step4State: MilestoneStep["state"] = stage === "completed" ? "done" : "pending";

  return [
    {
      title: "已提交申请",
      detail: record.buyer_email_masked
        ? `你提交的管理员 Gmail：${record.buyer_email_masked}，已登记排队`
        : "已收到你提交的管理员 Gmail，正在按顺序安排",
      state: "done",
      meta: submittedAt ? formatDateTime(submittedAt) : "已完成",
    },
    {
      title: "等待核验家庭组与付款资料",
      detail: step2Detail,
      state: step2State,
      meta: step2State === "active" && updatedAt ? formatDateTime(updatedAt) : step2Meta,
    },
    {
      title: "正在为你开通管理员权限",
      detail: step3Detail,
      state: step3State,
      meta: step3State === "active" && updatedAt ? formatDateTime(updatedAt) : step3Meta,
    },
    {
      title: "开通完成",
      detail:
        step4State === "done"
          ? "家庭组会员已生效，现在可以再邀请 4 位家人共享会员"
          : "开通完成后本页会自动更新状态，关掉页面也不会影响进度",
      state: step4State,
      meta: step4State === "done" ? "已开通" : "待完成",
    },
  ];
}

function resolveCourierTrackMeta(record: PublicCodeResponse): {
  nodes: [string, string, string];
  activeNode: 0 | 1 | 2;
  progressPct: number;
  caption: string;
  statusPill: string | null;
  spriteSrc: string;
  spriteAlt: string;
  isExclusiveCheckSprite: boolean;
} {
  const profile = getSkuProfile(
    record.sku_key,
    record.product_type,
    record.fulfillment_flow,
    record.delivery_format
  );
  const flow = profile.fulfillmentFlow;
  if (flow === "direct_account") {
    if (record.status === "validating") {
      return {
        nodes: profile.courierNodes,
        activeNode: 0,
        progressPct: 20,
        caption: profile.courierValidatingCaption,
        statusPill: null,
        spriteSrc: COURIER_RUN_ASSET,
        spriteAlt: "Q 版瑕蝶捧信火速派送",
        isExclusiveCheckSprite: false,
      };
    }
    if (record.status === "waiting_fulfillment") {
      return {
        nodes: profile.courierNodes,
        activeNode: 1,
        progressPct: 58,
        caption: profile.courierWaitingCaption,
        statusPill: profile.courierWaitingPill,
        spriteSrc: EXCLUSIVE_CHECK_ASSET,
        spriteAlt: "Q 版瑕蝶核对出号进度",
        isExclusiveCheckSprite: true,
      };
    }
    return {
      nodes: profile.courierNodes,
      activeNode: 1,
      progressPct: 54,
      caption: profile.courierPurchasingCaption,
      statusPill: null,
      spriteSrc: COURIER_RUN_ASSET,
      spriteAlt: "Q 版瑕蝶捧信火速派送",
      isExclusiveCheckSprite: false,
    };
  }
  if (flow === "google_ultra_slot" || flow === "generic_slot") {
    const activeNode: 0 | 1 = record.status === "validating" ? 0 : 1;
    return {
      nodes: profile.courierNodes,
      activeNode,
      progressPct: activeNode === 0 ? 22 : 56,
      caption: activeNode === 0 ? profile.courierValidatingCaption : profile.courierPurchasingCaption,
      statusPill: null,
      spriteSrc: COURIER_RUN_ASSET,
      spriteAlt: "Q 版瑕蝶捧信火速派送",
      isExclusiveCheckSprite: false,
    };
  }

  if (record.status === "validating") {
    return {
      nodes: ["核对兑换码", "提交管理员 Gmail", "排队开通生效"],
      activeNode: 0,
      progressPct: 18,
      caption: "正在核对兑换码，马上提交你填写的管理员 Gmail 进入队列…",
      statusPill: null,
      spriteSrc: COURIER_RUN_ASSET,
      spriteAlt: "Q 版瑕蝶捧信火速派送",
      isExclusiveCheckSprite: false,
    };
  }

  if (record.status === "purchasing") {
    return {
      nodes: ["核对兑换码", "提交管理员 Gmail", "排队开通生效"],
      activeNode: 1,
      progressPct: 50,
      caption: "正在提交你填写的管理员 Gmail 进入进组队列，请稍等片刻",
      statusPill: null,
      spriteSrc: COURIER_RUN_ASSET,
      spriteAlt: "Q 版瑕蝶捧信火速派送",
      isExclusiveCheckSprite: false,
    };
  }

  if (record.status === "waiting_fulfillment") {
    return {
      nodes: ["核对兑换码", "提交管理员 Gmail", "排队开通生效"],
      activeNode: 1,
      progressPct: 56,
      caption: "已进入进组队列，一般 3-7 小时进组生效，最晚 24 小时",
      statusPill: "排队进组中",
      spriteSrc: EXCLUSIVE_CHECK_ASSET,
      spriteAlt: "Q 版瑕蝶核对排队出号进度",
      isExclusiveCheckSprite: true,
    };
  }

  return {
    nodes: ["领取会员邮箱", "建组拉它入组", "登记交付排队"],
    activeNode: 2,
    progressPct: 82,
    caption: "会员邮箱领到了！拉它进家庭组后提交主邮箱登记排队，即进入进组等待",
    statusPill: "第 2/4 步 · 待登记排队",
    spriteSrc: COURIER_RUN_ASSET,
    spriteAlt: "Q 版瑕蝶捧信火速派送",
    isExclusiveCheckSprite: false,
  };
}

function resolveExclusivePhaseMeta(phase: ExclusiveWaitPhase): {
  badgeTitle: string;
  badgeSub: string;
  slaTag: string;
  captionDone: string;
  etaHeadline: string;
  etaSub: string;
  stickerSrc: string;
  stickerAlt: string;
  step3Detail: string;
  footerHint: string;
} {
  if (phase === "overdue") {
    return {
      badgeTitle: "等待会员邮箱进组",
      badgeSub: "已超 24 小时",
      slaTag: "已超 24 小时",
      captionDone: "已超 24h · 建议联系客服",
      etaHeadline: "优先加急",
      etaSub: "超 24 小时，建议带凭证加急",
      stickerSrc: EXCLUSIVE_CHECK_ASSET,
      stickerAlt: "Q 版瑕蝶核对超时加急进度",
      step3Detail: "等待已超 24 小时，请先打开家庭组确认是否已入组，未入组请带凭证找客服加急",
      footerHint: "超 24 小时未入组可点击下方凭证按钮，发客服优先人工处理",
    };
  }
  if (phase === "peak") {
    return {
      badgeTitle: "等待会员邮箱进组",
      badgeSub: "高峰排队中",
      slaTag: "高峰排队 · 24h 内",
      captionDone: "高峰排队处理中",
      etaHeadline: "24 小时内",
      etaSub: "高峰排队中，24 小时内完成",
      stickerSrc: EXCLUSIVE_CHECK_ASSET,
      stickerAlt: "Q 版瑕蝶核对高峰排队进度",
      step3Detail: "当前处于高峰排队时段，仍在 24 小时内，会员邮箱同意后即刻生效",
      footerHint: "系统正在按序安排进组，关掉页面不影响排队进度",
    };
  }
  return {
    badgeTitle: "等待会员邮箱进组",
    badgeSub: "",
    slaTag: "常规 3-7 小时",
    captionDone: "等待会员邮箱进组",
    etaHeadline: "3-7 小时",
    etaSub: "最晚不超过 24 小时",
    stickerSrc: EXCLUSIVE_WAIT_ASSET,
    stickerAlt: "Q 版瑕蝶守护独享家庭组等待",
    step3Detail: "系统已排入交付队列，会员邮箱将按序同意你的家庭组邀请（一般 3-7 小时，最晚 24 小时）",
    footerHint: "关闭页面也不会影响进组进度，随时回来查看即可",
  };
}

function SparkleStarSvg({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      aria-hidden="true"
      className={className}
    >
      <path
        d="M8 1L9.65 6.35L15 8L9.65 9.65L8 15L6.35 9.65L1 8L6.35 6.35L8 1Z"
        fill="currentColor"
      />
    </svg>
  );
}

function MilestoneCheckSvg() {
  return (
    <svg viewBox="0 0 12 12" fill="none" aria-hidden="true" className="cws-ms-check-svg">
      <path
        d="M2.5 6.2L4.9 8.6L9.6 3.5"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function ExclusiveHaloRing() {
  return (
    <svg
      viewBox="0 0 220 220"
      className="cws-constellation-svg"
      aria-hidden="true"
    >
      <circle
        cx="110"
        cy="110"
        r="90"
        className="cws-constellation-ring"
      />
      <circle
        cx="110"
        cy="110"
        r="69"
        className="cws-constellation-inner"
      />
    </svg>
  );
}

export function CastoriceWaitingStage({
  record,
  autoPollIntervalMs = 30_000,
  countdownSeconds,
  refreshing = false,
  exclusiveDismissed = false,
  whiteLabel = false,
}: CastoriceWaitingStageProps) {
  const isWhiteLabel = Boolean(whiteLabel || record.channel === "agent");
  const pollCycleSeconds = Math.max(5, Math.round(autoPollIntervalMs / 1000));
  const hasExternalCountdown =
    typeof countdownSeconds === "number" && Number.isFinite(countdownSeconds);
  const profile = getSkuProfile(
    record.sku_key,
    record.product_type,
    record.fulfillment_flow,
    record.delivery_format
  );
  const rawTeaTips = profile.waitingTips.length > 0 ? profile.waitingTips : [...TEA_REASSURANCE_TIPS];
  const filteredWhiteLabelTips = rawTeaTips.filter((tip) => !WHITELABEL_BRAND_TERM_RE.test(tip));
  const teaTips = isWhiteLabel
    ? filteredWhiteLabelTips.length > 0
      ? filteredWhiteLabelTips
      : [...TEA_REASSURANCE_TIPS]
    : rawTeaTips;
  const currentMode = resolveWaitingStageMode(record, exclusiveDismissed);
  const autoPollingActive =
    currentMode === "exclusive_wait" ||
    record.status === "waiting_fulfillment" ||
    record.status === "validating" ||
    record.status === "purchasing";

  const [secondsLeft, setSecondsLeft] = useState<number>(pollCycleSeconds);
  const [extraElapsedMin, setExtraElapsedMin] = useState<number>(0);
  const [tipIndex, setTipIndex] = useState<number>(0);
  const safeTipIndex = teaTips.length > 0 ? tipIndex % teaTips.length : 0;
  const [companionCount, setCompanionCount] = useState<number>(0);
  const [speechLine, setSpeechLine] = useState<string | null>(null);
  const [bouncing, setBouncing] = useState<boolean>(false);
  const [burstItems, setBurstItems] = useState<BurstItem[]>([]);
  const [isBlooming, setIsBlooming] = useState<boolean>(false);

  const prevCodeRef = useRef<string>(record.code);
  const prevModeRef = useRef<WaitingStageMode>(currentMode);
  const prevDismissedRef = useRef<boolean>(exclusiveDismissed);
  const lastSpeechIdxRef = useRef<number>(-1);
  const burstSeqRef = useRef<number>(1);
  const speechTimerRef = useRef<number | null>(null);
  const bounceTimerRef = useRef<number | null>(null);
  const bounceRafRef = useRef<number | null>(null);
  const burstTimersRef = useRef<Set<number>>(new Set());

  const clearTransientTimers = () => {
    if (speechTimerRef.current !== null) {
      window.clearTimeout(speechTimerRef.current);
      speechTimerRef.current = null;
    }
    if (bounceTimerRef.current !== null) {
      window.clearTimeout(bounceTimerRef.current);
      bounceTimerRef.current = null;
    }
    if (bounceRafRef.current !== null) {
      window.cancelAnimationFrame(bounceRafRef.current);
      bounceRafRef.current = null;
    }
    burstTimersRef.current.forEach((timerHandle) => {
      window.clearTimeout(timerHandle);
    });
    burstTimersRef.current.clear();
  };

  useEffect(() => {
    if (prevCodeRef.current !== record.code) {
      prevCodeRef.current = record.code;
      prevModeRef.current = currentMode;
      prevDismissedRef.current = exclusiveDismissed;
      lastSpeechIdxRef.current = -1;
      clearTransientTimers();
      setIsBlooming(false);
      setSpeechLine(null);
      setCompanionCount(0);
      setBurstItems([]);
      setBouncing(false);
      setTipIndex(0);
      setExtraElapsedMin(0);
      setSecondsLeft(pollCycleSeconds);
      return;
    }

    const wasWaiting =
      prevModeRef.current === "tea" ||
      prevModeRef.current === "courier" ||
      prevModeRef.current === "exclusive_wait";
    const manuallyDismissedNow = !prevDismissedRef.current && exclusiveDismissed;

    prevModeRef.current = currentMode;
    prevDismissedRef.current = exclusiveDismissed;

    if (
      wasWaiting &&
      currentMode === "none" &&
      !manuallyDismissedNow &&
      isTerminalCompletedRecord(record)
    ) {
      setIsBlooming(true);
    }
  }, [currentMode, exclusiveDismissed, pollCycleSeconds, record]);

  useEffect(() => {
    setExtraElapsedMin(0);
  }, [record.code, record.updated_at, record.fulfillment.warranty_elapsed_minutes]);

  useEffect(() => {
    if (currentMode !== "exclusive_wait") return;
    const minuteTimer = window.setInterval(() => {
      setExtraElapsedMin((prevMinutes) => prevMinutes + 1);
    }, 60_000);
    return () => window.clearInterval(minuteTimer);
  }, [currentMode]);

  useEffect(() => {
    if (!isBlooming) return;
    const bloomTimer = window.setTimeout(() => {
      setIsBlooming(false);
    }, 1500);
    return () => window.clearTimeout(bloomTimer);
  }, [isBlooming]);

  useEffect(() => {
    setSecondsLeft(pollCycleSeconds);
  }, [pollCycleSeconds, record.updated_at, record.fulfillment.last_polled_at]);

  useEffect(() => {
    if (!refreshing) return;
    setSecondsLeft(pollCycleSeconds);
  }, [pollCycleSeconds, refreshing]);

  useEffect(() => {
    if (hasExternalCountdown || currentMode === "none" || !autoPollingActive) return;
    const intervalId = window.setInterval(() => {
      setSecondsLeft((prevSeconds) => (prevSeconds <= 1 ? pollCycleSeconds : prevSeconds - 1));
    }, 1000);
    return () => window.clearInterval(intervalId);
  }, [autoPollingActive, currentMode, hasExternalCountdown, pollCycleSeconds]);

  useEffect(() => {
    if (currentMode !== "tea") return;
    const tipCount = Math.max(1, teaTips.length);
    const tipTimer = window.setInterval(() => {
      setTipIndex((prevTip) => (prevTip + 1) % tipCount);
    }, 6000);
    return () => window.clearInterval(tipTimer);
  }, [currentMode, teaTips.length]);

  useEffect(() => {
    return () => {
      clearTransientTimers();
    };
  }, []);

  if (currentMode === "none" && !isBlooming) {
    return null;
  }

  const courierMeta = resolveCourierTrackMeta(record);
  const baseWarrantyElapsed = resolveBaseWarrantyElapsedMinutes(record);
  const displayElapsedMinutes = Math.max(0, baseWarrantyElapsed + extraElapsedMin);
  const exclusivePhase = resolveExclusivePhase(displayElapsedMinutes);
  const exclusiveMeta = resolveExclusivePhaseMeta(exclusivePhase);
  const slaPercent = computeExclusiveSlaPercent(displayElapsedMinutes);

  const handlePokeCastorice = () => {
    if (isWhiteLabel) return;
    setCompanionCount((prevCount) => prevCount + 1);

    const linePool =
      currentMode === "exclusive_wait"
        ? EXCLUSIVE_POKE_LINES
        : profile.pokeLines.length > 0
        ? profile.pokeLines
        : POKE_HEALING_LINES;
    let nextLineIdx = Math.floor(Math.random() * linePool.length);
    if (linePool.length > 1 && nextLineIdx === lastSpeechIdxRef.current) {
      nextLineIdx = (nextLineIdx + 1) % linePool.length;
    }
    lastSpeechIdxRef.current = nextLineIdx;
    setSpeechLine(linePool[nextLineIdx]);

    if (speechTimerRef.current !== null) {
      window.clearTimeout(speechTimerRef.current);
    }
    speechTimerRef.current = window.setTimeout(() => {
      setSpeechLine(null);
    }, 4200);

    setBouncing(false);
    if (bounceRafRef.current !== null) {
      window.cancelAnimationFrame(bounceRafRef.current);
    }
    bounceRafRef.current = window.requestAnimationFrame(() => {
      bounceRafRef.current = null;
      setBouncing(true);
    });
    if (bounceTimerRef.current !== null) {
      window.clearTimeout(bounceTimerRef.current);
    }
    bounceTimerRef.current = window.setTimeout(() => {
      setBouncing(false);
    }, 580);

    const spawnCount = 5 + (burstSeqRef.current % 2);
    const originX =
      currentMode === "exclusive_wait"
        ? "122px"
        : currentMode === "tea"
        ? "76px"
        : `${courierMeta.progressPct}%`;
    const originY = currentMode === "exclusive_wait" ? "138px" : currentMode === "tea" ? "76px" : "68px";
    const createdBatch: BurstItem[] = [];

    for (let itemIndex = 0; itemIndex < spawnCount; itemIndex += 1) {
      const nextId = burstSeqRef.current;
      burstSeqRef.current += 1;
      const spreadAngle = -Math.PI * (0.18 + (itemIndex / Math.max(1, spawnCount - 1)) * 0.64);
      const travel = 42 + Math.random() * 28;
      createdBatch.push({
        id: nextId,
        kind: itemIndex % 2 === 0 ? "butterfly" : "star",
        originX,
        originY,
        deltaX: Math.round(Math.cos(spreadAngle) * travel),
        deltaY: Math.round(Math.sin(spreadAngle) * travel - 14),
        rotation: Math.round((Math.random() - 0.5) * 48),
      });
    }

    const createdIds = new Set(createdBatch.map((entry) => entry.id));
    setBurstItems((prevItems) => [...prevItems.slice(-10), ...createdBatch]);
    const burstCleanupTimer = window.setTimeout(() => {
      burstTimersRef.current.delete(burstCleanupTimer);
      setBurstItems((prevItems) => prevItems.filter((entry) => !createdIds.has(entry.id)));
    }, 980);
    burstTimersRef.current.add(burstCleanupTimer);
  };

  if (isBlooming) {
    return (
      <section
        className={`cws-stage is-blooming ${isWhiteLabel ? "cws-stage--whitelabel" : ""}`}
        data-testid="castorice-waiting-stage"
        data-stage-mode="bloom"
        aria-live="polite"
      >
        <div className="cws-bloom-wrap">
          {!isWhiteLabel
            ? BLOOM_VECTORS.map((vec, vecIdx) => {
                const bloomStyle = {
                  "--cws-bx": `${vec.dx}px`,
                  "--cws-by": `${vec.dy}px`,
                  "--cws-brot": `${vec.rot}deg`,
                } as CSSProperties;
                return (
                  <img
                    key={vecIdx}
                    src={MINI_BUTTERFLY_ASSET}
                    alt=""
                    aria-hidden="true"
                    className="cws-bloom-butterfly"
                    style={bloomStyle}
                  />
                );
              })
            : null}
          <div className="cws-bloom-badge" aria-hidden="true">
            <MilestoneCheckSvg />
          </div>
          <div className="cws-bloom-title">{profile.bloomTitle}</div>
          <div className="cws-bloom-sub">{profile.bloomSub}</div>
        </div>
      </section>
    );
  }

  const effectiveSecondsLeft = hasExternalCountdown
    ? Math.max(0, Math.floor(countdownSeconds))
    : secondsLeft;
  const cycleProgressPct = Math.min(
    100,
    Math.max(12, Math.round(((pollCycleSeconds - effectiveSecondsLeft) / pollCycleSeconds) * 88 + 12))
  );
  const courierBubbleSideClass =
    courierMeta.progressPct >= 48 ? "is-side-left" : "is-side-right";

  const warrantySubmittedTime =
    record.fulfillment.warranty_submitted_at ?? record.warranty?.submitted_at ?? null;
  const isDirectExclusiveTea =
    currentMode === "tea" &&
    profile.fulfillmentFlow === "exclusive_admin" &&
    record.status === "waiting_fulfillment";
  const directProgressLabel = (record.fulfillment.progress_label || "").trim();
  const directProgressHint = (record.fulfillment.progress_hint || "").trim();
  const directProgressUpdatedAt =
    record.fulfillment.progress_updated_at || record.fulfillment.last_polled_at || null;
  const directExclusiveMilestones = isDirectExclusiveTea
    ? buildDirectExclusiveMilestones(record)
    : [];
  const progressPageUrl =
    typeof window !== "undefined" ? window.location.href : `/r/${encodeURIComponent(record.code)}`;
  const exclusiveMilestones: MilestoneStep[] = [
    {
      title: "领取独立会员邮箱",
      detail: "商店套餐会员邮箱已发放，可随时在下方复制核对",
      state: "done",
      meta: record.delivery?.delivered_at ? formatDateTime(record.delivery.delivered_at) : "已完成",
    },
    {
      title: "建组邀请并登记交付排队",
      detail:
        record.warranty?.status === "registered_upstream"
          ? "主邮箱已完成系统登记，已排入独享套餐交付队列"
          : "主邮箱已提交系统登记，已排入独享套餐交付队列",
      state: "done",
      meta: warrantySubmittedTime ? formatDateTime(warrantySubmittedTime) : "已提交",
    },
    {
      title: "等待会员邮箱进组",
      detail: exclusiveMeta.step3Detail,
      state: "active",
      meta: exclusiveMeta.slaTag,
    },
    {
      title: "家庭组会员生效",
      detail: "对方同意后立即开启会员，作为组长还能再邀请 4 位家人共享",
      state: "pending",
      meta: "待生效",
    },
  ];

  const stagePhaseClass =
    currentMode === "exclusive_wait" ? `cws-phase--${exclusivePhase}` : "cws-phase--golden";
  const stageAriaLabel =
    isWhiteLabel
      ? "订单履约进度等待状态"
      : currentMode === "exclusive_wait"
      ? "独享家庭组交付等待舞台"
      : currentMode === "tea"
      ? "瑕蝶花园茶歇等待舞台"
      : "瑕蝶信使派送等待舞台";
  const sceneTitle =
    currentMode === "exclusive_wait"
      ? exclusiveMeta.badgeTitle
      : isDirectExclusiveTea
      ? directProgressLabel || "独享进组排队中"
      : isWhiteLabel
      ? currentMode === "tea"
        ? "自动排队处理中"
        : "实时履约处理中"
      : currentMode === "tea"
      ? "花园茶歇陪伴"
      : "信使火速派送";
  const sceneSub =
    currentMode === "exclusive_wait"
      ? exclusiveMeta.badgeSub
        ? ` · ${exclusiveMeta.badgeSub}`
        : ""
      : isDirectExclusiveTea
      ? directProgressUpdatedAt
        ? ` · 更新于 ${formatDateTime(directProgressUpdatedAt)}`
        : " · 系统持续自动追踪进度"
      : currentMode === "tea"
      ? " · 后台会自动帮你查进度"
      : " · 实时更新进度";

  return (
    <section
      className={`cws-stage cws-stage--${currentMode} ${stagePhaseClass} ${
        isWhiteLabel ? "cws-stage--whitelabel" : ""
      }`}
      data-testid="castorice-waiting-stage"
      data-stage-mode={currentMode}
      data-exclusive-phase={currentMode === "exclusive_wait" ? exclusivePhase : undefined}
      aria-label={stageAriaLabel}
    >
      <div className="cws-header">
        <div className="cws-scene-badge" data-testid="cws-exclusive-phase">
          <span className="cws-scene-dot" aria-hidden="true" />
          <span>
            {sceneTitle}
            {sceneSub ? <span className="cws-scene-sub">{sceneSub}</span> : null}
          </span>
        </div>

        <div className="cws-header-right">
          {!isWhiteLabel && companionCount > 0 ? (
            <span className="cws-companion-pill" data-testid="cws-companion-pill">
              <SparkleStarSvg className="cws-companion-star" />
              <span>{`陪伴值 +${companionCount}`}</span>
            </span>
          ) : null}

          {autoPollingActive ? (
            <span className="cws-countdown-pill" data-testid="cws-countdown-pill">
              <span>
                {refreshing ? (
                  "正在同步进度"
                ) : (
                  <>
                    <span className="cws-countdown-prefix">下次</span>自动同步
                  </>
                )}
              </span>
              {!refreshing ? (
                <span className="cws-countdown-time">
                  {formatCountdownClock(effectiveSecondsLeft)}
                </span>
              ) : null}
            </span>
          ) : courierMeta.statusPill ? (
            <span className="cws-countdown-pill" data-testid="cws-status-pill">
              <span>{courierMeta.statusPill}</span>
            </span>
          ) : null}
        </div>
      </div>

      {!isWhiteLabel && currentMode === "courier" && speechLine ? (
        <div
          className={`cws-speech-bubble is-courier ${courierBubbleSideClass}`}
          data-testid="cws-speech-bubble"
          role="status"
          aria-live="polite"
        >
          {speechLine}
        </div>
      ) : null}

      {!isWhiteLabel ? (
        <div className="cws-burst-layer" aria-hidden="true">
          {burstItems.map((item) => {
            const particleStyle = {
              left: item.originX,
              top: item.originY,
              "--cws-dx": `${item.deltaX}px`,
              "--cws-dy": `${item.deltaY}px`,
              "--cws-rot": `${item.rotation}deg`,
            } as CSSProperties;
            return (
              <span key={item.id} className="cws-burst-particle" style={particleStyle}>
                {item.kind === "butterfly" ? (
                  <img
                    src={MINI_BUTTERFLY_ASSET}
                    alt=""
                    className="cws-burst-butterfly"
                    draggable={false}
                  />
                ) : (
                  <SparkleStarSvg className="cws-burst-star" />
                )}
              </span>
            );
          })}
        </div>
      ) : null}

      {currentMode === "exclusive_wait" ? (
        <div className="cws-ex-grid">
          {!isWhiteLabel ? (
            <div className="cws-ex-hero">
              <div className="cws-constellation-stage">
                <div className="cws-ex-spotlight" aria-hidden="true" />
                <ExclusiveHaloRing />
                <button
                  type="button"
                  className="cws-chibi-btn cws-chibi-btn--exclusive"
                  data-testid="cws-poke-btn"
                  onClick={handlePokeCastorice}
                  aria-label="轻触小蝶互动解压"
                >
                  <span className={`cws-chibi-spring ${bouncing ? "is-bouncing" : ""}`}>
                    <img
                      src={exclusiveMeta.stickerSrc}
                      alt={exclusiveMeta.stickerAlt}
                      className="cws-ex-sticker"
                      draggable={false}
                    />
                  </span>
                </button>
              </div>

              {speechLine ? (
                <div
                  className="cws-speech-bubble is-exclusive"
                  data-testid="cws-speech-bubble"
                  role="status"
                  aria-live="polite"
                >
                  {speechLine}
                </div>
              ) : (
                <span className="cws-ex-poke-caption">
                  {companionCount === 0
                    ? "轻触小蝶互动 · 正在等待进组"
                    : exclusiveMeta.captionDone}
                </span>
              )}
            </div>
          ) : null}

          <div className="cws-ex-right">
            <div className="cws-bento-metrics">
              <div className="cws-bento-card">
                <span className="cws-bento-label">已等待时长</span>
                <strong className="cws-bento-value tabular">
                  {formatElapsedMinutes(displayElapsedMinutes)}
                </strong>
                <span className="cws-bento-sub tabular">
                  {warrantySubmittedTime
                    ? `提交于 ${formatDateTime(warrantySubmittedTime)}`
                    : "已进入交付队列"}
                </span>
              </div>
              <div className="cws-bento-card">
                <span className="cws-bento-label">预计交付时效</span>
                <strong className="cws-bento-value cws-bento-value--accent">
                  {exclusiveMeta.etaHeadline}
                </strong>
                <span className="cws-bento-sub">
                  {exclusiveMeta.etaSub}
                </span>
              </div>
            </div>

            <div className="cws-sla-card" data-testid="cws-sla-progress">
              <div className="cws-sla-head">
                <span className="cws-sla-title">预计交付进度</span>
                <span className="cws-sla-pill">{exclusiveMeta.slaTag}</span>
              </div>
              <div
                className="cws-sla-track"
                role="progressbar"
                aria-label="独享交付等待进度"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={slaPercent}
              >
                <div className="cws-sla-golden-zone" aria-hidden="true" />
                <div className="cws-sla-fill" style={{ width: `${slaPercent}%` }}>
                  <span className="cws-sla-knob" aria-hidden="true" />
                </div>
              </div>
              <div className="cws-sla-ticks" aria-hidden="true">
                <span className="cws-sla-tick is-start">0h</span>
                <span className="cws-sla-tick is-golden-start">3h</span>
                <span className="cws-sla-tick is-golden-end">7h</span>
                <span className="cws-sla-tick is-end">24h</span>
              </div>
            </div>

            <div className="cws-milestone-card" data-testid="cws-milestones">
              <ol className="cws-ms-list" aria-label="独享交付里程碑">
                {exclusiveMilestones.map((step) => (
                  <li key={step.title} className={`cws-ms-item is-${step.state}`}>
                    <span className="cws-ms-node" aria-hidden="true">
                      {step.state === "done" ? (
                        <MilestoneCheckSvg />
                      ) : step.state === "active" ? (
                        <span className="cws-ms-active-core" />
                      ) : (
                        <span className="cws-ms-pending-core" />
                      )}
                    </span>
                    <div className="cws-ms-body">
                      <div className="cws-ms-head">
                        <span className="cws-ms-title">{step.title}</span>
                        {step.meta ? <span className="cws-ms-meta tabular">{step.meta}</span> : null}
                      </div>
                      <p className="cws-ms-detail">{step.detail}</p>
                    </div>
                  </li>
                ))}
              </ol>
            </div>
          </div>
        </div>
      ) : currentMode === "tea" ? (
        <div className="cws-tea-stack">
          <div className="cws-tea-grid">
            {!isWhiteLabel ? (
              <div className="cws-avatar-zone">
                <div className="cws-avatar-halo" aria-hidden="true" />
                <div className="cws-orbit-ring" aria-hidden="true">
                  <img
                    src={MINI_BUTTERFLY_ASSET}
                    alt=""
                    className="cws-orbit-butterfly"
                    draggable={false}
                  />
                </div>
                <button
                  type="button"
                  className="cws-chibi-btn"
                  data-testid="cws-poke-btn"
                  onClick={handlePokeCastorice}
                  aria-label="轻触小蝶互动解压"
                >
                  <span className={`cws-chibi-spring ${bouncing ? "is-bouncing" : ""}`}>
                    <img
                      src={TEA_WAIT_ASSET}
                      alt="Q 版瑕蝶茶歇等待陪伴"
                      className="cws-tea-img"
                      draggable={false}
                    />
                  </span>
                  {companionCount === 0 ? <span className="cws-poke-hint">戳一戳小蝶</span> : null}
                </button>
              </div>
            ) : null}

            <div className="cws-info-col">
              <div className="cws-pulse-meta">
                {!isWhiteLabel && speechLine ? (
                  <div
                    className="cws-speech-bubble is-inline"
                    data-testid="cws-speech-bubble"
                    role="status"
                    aria-live="polite"
                  >
                    {speechLine}
                  </div>
                ) : (
                  <>
                    <span>
                      {isDirectExclusiveTea
                        ? directProgressLabel || "正在自动排队中"
                        : "正在自动排队中"}
                    </span>
                    <span>
                      {isDirectExclusiveTea && directProgressUpdatedAt
                        ? `最近同步 ${formatDateTime(directProgressUpdatedAt)}`
                        : "关掉页面也不会掉队"}
                    </span>
                  </>
                )}
              </div>
              <div
                className="cws-pulse-track"
                role="progressbar"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={cycleProgressPct}
              >
                <div className="cws-pulse-fill" style={{ width: `${cycleProgressPct}%` }} />
              </div>
              <div className="cws-tip-box">
                <p key={safeTipIndex} className="cws-tip-text" data-testid="cws-rotating-tip">
                  {teaTips[safeTipIndex]}
                </p>
                <div className="cws-tip-dots" role="tablist" aria-label="排队定心提示切换">
                  {teaTips.map((tipText, dotIdx) => (
                    <button
                      key={tipText}
                      type="button"
                      role="tab"
                      aria-selected={dotIdx === safeTipIndex}
                      aria-label={`查看第 ${dotIdx + 1} 条提示`}
                      className={`cws-tip-dot ${dotIdx === safeTipIndex ? "is-active" : ""}`}
                      onClick={() => setTipIndex(dotIdx)}
                    />
                  ))}
                </div>
              </div>
            </div>
          </div>

          {isDirectExclusiveTea ? (
            <div
              className="cws-milestone-card cws-tea-milestone-card"
              data-testid="cws-direct-exclusive-milestones"
            >
              {directProgressHint ? (
                <div className="cws-tea-ms-hint" role="status">
                  <span className="cws-tea-ms-hint-tag">当前进度</span>
                  <span>{directProgressHint}</span>
                </div>
              ) : null}
              <ol className="cws-ms-list" aria-label="独享进组实时进度">
                {directExclusiveMilestones.map((step) => (
                  <li key={step.title} className={`cws-ms-item is-${step.state}`}>
                    <span className="cws-ms-node" aria-hidden="true">
                      {step.state === "done" ? (
                        <MilestoneCheckSvg />
                      ) : step.state === "active" ? (
                        <span className="cws-ms-active-core" />
                      ) : (
                        <span className="cws-ms-pending-core" />
                      )}
                    </span>
                    <div className="cws-ms-body">
                      <div className="cws-ms-head">
                        <span className="cws-ms-title">{step.title}</span>
                        {step.meta ? <span className="cws-ms-meta tabular">{step.meta}</span> : null}
                      </div>
                      <p className="cws-ms-detail">{step.detail}</p>
                    </div>
                  </li>
                ))}
              </ol>
            </div>
          ) : null}
        </div>
      ) : (
        <div className="cws-courier-body">
          <div className="cws-courier-track-area">
            <div className="cws-courier-rail">
              <div
                className="cws-courier-rail-fill"
                style={{ width: `${courierMeta.progressPct}%` }}
              >
                {isWhiteLabel ? (
                  <span className="cws-courier-neutral-knob" aria-hidden="true" />
                ) : null}
              </div>
            </div>

            {!isWhiteLabel ? (
              <div
                className="cws-courier-runner-anchor"
                style={{ left: `${courierMeta.progressPct}%` }}
              >
                <div className="cws-stardust-trail" aria-hidden="true">
                  <span className="cws-stardust-dot" />
                  <span className="cws-stardust-dot" />
                  <span className="cws-stardust-dot" />
                </div>
                <button
                  type="button"
                  className="cws-chibi-btn is-courier"
                  data-testid="cws-poke-btn"
                  onClick={handlePokeCastorice}
                  aria-label="轻触奔跑小蝶互动解压"
                >
                  <span className={`cws-chibi-spring ${bouncing ? "is-bouncing" : ""}`}>
                    <img
                      src={courierMeta.spriteSrc}
                      alt={courierMeta.spriteAlt}
                      className={`cws-courier-img ${
                        courierMeta.isExclusiveCheckSprite ? "is-exclusive-check" : ""
                      }`}
                      draggable={false}
                    />
                  </span>
                </button>
              </div>
            ) : null}
          </div>

          <ol className="cws-node-list" aria-label="派送节点进度">
            {courierMeta.nodes.map((nodeLabel, nodeIdx) => {
              const isDone = nodeIdx < courierMeta.activeNode;
              const isActive = nodeIdx === courierMeta.activeNode;
              return (
                <li
                  key={nodeLabel}
                  className={`cws-node-item ${isDone ? "is-done" : ""} ${isActive ? "is-active" : ""}`}
                >
                  <span className="cws-node-pip" aria-hidden="true" />
                  <span>{nodeLabel}</span>
                </li>
              );
            })}
          </ol>

          <p className="cws-courier-caption">{courierMeta.caption}</p>
        </div>
      )}

      <div className="cws-link-bar" data-testid="cws-progress-link-bar">
        <div className="cws-link-copy">
          <strong>不怕退出页面丢失进度</strong>
          <span>复制本页链接保存，退出微信或购买平台后随时打开就能回看最新进度</span>
        </div>
        <CopyButton
          text={progressPageUrl}
          label="复制本页进度链接"
          copiedLabel="已复制进度链接"
          toastMessage="本页进度链接已复制，随时回来查看进度"
          variant="secondary"
          size="sm"
        />
      </div>
    </section>
  );
}
