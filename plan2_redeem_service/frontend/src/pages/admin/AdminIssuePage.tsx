import { useCallback, useEffect, useId, useMemo, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  ApiError,
  batchAdminCodes,
  issueAdminCode,
  listAdminBatches,
} from "../../api/adminClient";
import { CastoriceIcon } from "../../components/CastoriceIcon";
import { CopyButton } from "../../components/CopyButton";
import { ToneBadge } from "../../components/StatusBadge";
import { useToast } from "../../components/ToastProvider";
import "../../styles/admin-ops-pages.css";
import type {
  AdminBatchCodeResponse,
  AdminBatchSummary,
  AdminExclusiveTierStatus,
  AdminIssueCodeResponse,
  AdminOverviewResponse,
  AdminSkuStatus,
  Channel,
  ExclusiveTierOverride,
  SkuKey,
} from "../../types/api";
import {
  ALL_SKU_OPTIONS,
  MAINTENANCE_SKU_KEYS,
  downloadTextFile,
  formatDateTime,
  formatUsd,
  getChannelLabel,
  getSkuCategory,
  getSkuCategoryLabel,
  getSkuCategoryShortLabel,
  getSkuShortLabel,
  getSkuSpecSummary,
  groupBySkuCategory,
  isExclusiveUltraSku,
} from "../../utils/format";
import {
  getExclusiveTierMeta,
  getExclusiveTierStrategyLabel,
  getPrimaryExclusiveTierForStrategy,
} from "../../utils/adminFormat";
import { getAdminSkuMeta } from "../../utils/adminSkuMeta";
import { isKnownSkuKey } from "../../utils/skuProfiles";

interface AdminIssuePageProps {
  token: string;
  overview: AdminOverviewResponse;
  onUnauthorized: () => void;
  onIssued: () => void;
  onOpenCode: (code: string) => void;
}

type BatchExportFormat = "with_url" | "code_only" | "multiline_16688";

const VALID_CHANNELS = new Set<Channel>(["taobao", "16688", "ldxp", "agent"]);
const EXCLUSIVE_TIER_ORDER: ExclusiveTierOverride[] = ["standard", "vip", "vip_pro"];
const VALID_EXCLUSIVE_TIERS = new Set<ExclusiveTierOverride>(EXCLUSIVE_TIER_ORDER);
const BATCH_QTY_PRESETS = [5, 10, 20, 50] as const;
const HIGH_TICKET_CONTROL_SKUS = new Set<SkuKey>(["gpt_pro_100", "gpt_pro_100_x5", "gpt_pro_200", "gpt_pro_500"]);

function formatCapUsd(maxCostUsd: number | null | undefined): string {
  if (maxCostUsd === null || maxCostUsd === undefined) return "-";
  if (maxCostUsd <= 0) return "不限";
  return formatUsd(maxCostUsd);
}

function getIssueStock(available: number | null, listed: boolean) {
  if (available === 0) return { label: "缺货", tone: "danger" } as const;
  if (available === null) {
    return listed
      ? ({ label: "数量未返回", tone: "neutral" } as const)
      : ({ label: "未查到", tone: "neutral" } as const);
  }
  return { label: `${available} 件`, tone: available <= 5 ? "warning" : "success" } as const;
}

function getOrderedExclusiveTiers(
  skuStatus: AdminSkuStatus | undefined
): AdminExclusiveTierStatus[] {
  const raw = skuStatus?.exclusive_tiers;
  if (!raw || raw.length === 0) return [];
  const byTier = new Map<ExclusiveTierOverride, AdminExclusiveTierStatus>();
  for (const item of raw) {
    byTier.set(item.tier, item);
  }
  const ordered: AdminExclusiveTierStatus[] = [];
  for (const tier of EXCLUSIVE_TIER_ORDER) {
    const found = byTier.get(tier);
    if (found) ordered.push(found);
  }
  return ordered;
}

function ExclusiveTierSelector({
  skuStatus,
  value,
  onChange,
  name,
}: {
  skuStatus: AdminSkuStatus | undefined;
  value: ExclusiveTierOverride | "";
  onChange: (nextTier: ExclusiveTierOverride | "") => void;
  name: string;
}) {
  const labelId = useId();
  const orderedTiers = getOrderedExclusiveTiers(skuStatus);
  const tierMap = new Map<ExclusiveTierOverride, AdminExclusiveTierStatus>(
    orderedTiers.map((item) => [item.tier, item])
  );
  const primaryTier = getPrimaryExclusiveTierForStrategy(skuStatus?.exclusive_tier_strategy);
  const primaryMeta = getExclusiveTierMeta(primaryTier);
  const selectedMeta = getExclusiveTierMeta(value);
  const strategyLabel = getExclusiveTierStrategyLabel(skuStatus?.exclusive_tier_strategy);

  return (
    <div className="field-group exclusive-tier-panel">
      <div className="field-label">
        <span id={labelId}>独享整组 · 加急档位</span>
        <span className="field-hint">
          {selectedMeta ? `发码锁定：${selectedMeta.label}` : "默认跟随全局策略"}
        </span>
      </div>

      <div className="exclusive-tier-grid" role="radiogroup" aria-labelledby={labelId}>
        <label className={`exclusive-tier-option${value === "" ? " is-selected" : ""}`}>
          <input
            type="radio"
            className="sr-only"
            name={name}
            value=""
            checked={value === ""}
            onChange={() => onChange("")}
          />
          <div className="exclusive-tier-option-head">
            <span className="exclusive-tier-option-title">跟随全局策略</span>
            {primaryMeta && (
              <span className={`tier-mini-badge tier-mini-badge--${primaryMeta.tone}`}>
                首选 {primaryMeta.shortLabel}
              </span>
            )}
          </div>
          <div className="exclusive-tier-option-meta">当前全局：{strategyLabel}</div>
        </label>

        {EXCLUSIVE_TIER_ORDER.map((tierKey) => {
          const meta = getExclusiveTierMeta(tierKey);
          if (!meta) return null;
          const tierStatus = tierMap.get(tierKey);
          const isSelected = value === tierKey;
          const stock = getIssueStock(tierStatus?.available ?? null, !!tierStatus?.is_available);
          const isConfirmedOos = tierStatus?.available === 0;
          const isOverCap = Boolean(tierStatus?.price_exceeded);

          return (
            <label
              key={tierKey}
              className={`exclusive-tier-option${isSelected ? " is-selected" : ""}${
                isOverCap ? " is-warn" : ""
              }${isConfirmedOos ? " is-oos" : ""}`}
            >
              <input
                type="radio"
                className="sr-only"
                name={name}
                value={tierKey}
                checked={isSelected}
                onChange={() => onChange(tierKey)}
              />
              <div className="exclusive-tier-option-head">
                <span className="exclusive-tier-option-title">{meta.label}</span>
                <span className="exclusive-tier-option-badges">
                  {isOverCap && (
                    <span className="tier-mini-badge tier-mini-badge--warning">超熔断</span>
                  )}
                  <span className={`tier-mini-badge tier-mini-badge--${stock.tone}`}>
                    {stock.label}
                  </span>
                </span>
              </div>
              <div className="exclusive-tier-option-meta tabular">
                {tierStatus ? (
                  <>
                    进价 <strong>{formatUsd(tierStatus.current_price_usd)}</strong> · 上限{" "}
                    {formatCapUsd(tierStatus.max_cost_usd)}
                  </>
                ) : (
                  "暂未同步实时价格与库存"
                )}
              </div>
            </label>
          );
        })}
      </div>

      {selectedMeta && (
        <small className="field-hint">
          仅锁定档位，按提货时的进价采购。缺货或超出上限时转人工处理，不自动换档。
        </small>
      )}
      {skuStatus?.exclusive_fulfillment_provider === "dot_email" && (
        <div className="exclusive-tier-dot-note" role="note">
          当前全局发货通道为 Dot 邮箱，发码锁定档位将在切回 Canboso 或人工改走 Canboso 时生效。
        </div>
      )}
    </div>
  );
}

function getSkuIssueHint(skuKey: SkuKey): string {
  return getAdminSkuMeta(skuKey).adminIssueHint;
}

function sumChannelCounts(counts: Array<number | undefined>): number | null {
  if (!counts.every((count): count is number => typeof count === "number" && Number.isInteger(count) && count >= 0)) {
    return null;
  }
  return counts.reduce((sum, count) => sum + count, 0);
}

function formatCodeCount(count: number | null): string {
  return count === null ? "待核实" : `${count} 码`;
}

function buildTempOrderNo(channel: Channel): string {
  const now = new Date();
  const pad = (value: number) => String(value).padStart(2, "0");
  const stamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}${pad(
    now.getHours()
  )}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
  const suffix = Math.random().toString(36).slice(2, 6).toUpperCase();
  const prefixMap: Record<Channel, string> = {
    ldxp: "LDXP",
    taobao: "TB",
    agent: "AGT",
    "16688": "16688M",
  };
  return `${prefixMap[channel]}-${stamp}-${suffix}`;
}

function SkuIntelStrip({
  skuKey,
  skuStatus,
  requestedQty,
  exclusiveTier,
}: {
  skuKey: SkuKey;
  skuStatus: AdminSkuStatus | undefined;
  requestedQty?: number;
  exclusiveTier?: ExclusiveTierOverride | "";
}) {
  const orderedTiers = isExclusiveUltraSku(skuKey) ? getOrderedExclusiveTiers(skuStatus) : [];
  const effectiveTierKey = isExclusiveUltraSku(skuKey)
    ? exclusiveTier || getPrimaryExclusiveTierForStrategy(skuStatus?.exclusive_tier_strategy)
    : null;
  const effectiveTierStatus = orderedTiers.find((item) => item.tier === effectiveTierKey);
  const effectiveTierMeta = getExclusiveTierMeta(effectiveTierKey);
  // 未同步的档位不能借用其他档位的价格或余量。
  const source = effectiveTierKey ? effectiveTierStatus : skuStatus;
  const upstreamAvailable = source?.available ?? null;
  const currentPriceUsd = source?.current_price_usd;
  const maxCostUsd = source?.max_cost_usd;
  const isPriceExceeded = Boolean(source?.price_exceeded);
  const stock = getIssueStock(
    upstreamAvailable,
    source?.is_available ?? false
  );
  const strategyHasFallback =
    !skuStatus?.exclusive_tier_strategy ||
    !skuStatus.exclusive_tier_strategy.endsWith("_only");
  // 已发出的未核销兑换码不能再算作可发给另一位买家的库存。
  const localInStock = sumChannelCounts([
    skuStatus?.in_stock_codes_16688,
    skuStatus?.in_stock_codes_taobao,
    skuStatus?.in_stock_codes_ldxp,
    skuStatus?.in_stock_codes_agent,
  ]);
  const dispatchedUnused = sumChannelCounts([
    skuStatus?.dispatched_unused_codes_16688,
    skuStatus?.dispatched_unused_codes_taobao,
    skuStatus?.dispatched_unused_codes_ldxp,
    skuStatus?.dispatched_unused_codes_agent,
  ]);
  const warnings: string[] = [];

  if (HIGH_TICKET_CONTROL_SKUS.has(skuKey)) {
    warnings.push(`高客单人工控库规格（${skuKey}）：请先核对上游货源与资金余额，谨慎批量出码防超卖。`);
  }
  if (upstreamAvailable === 0) {
    if (effectiveTierMeta) {
      warnings.push(
        `当前${exclusiveTier ? "锁定" : "首选"}档位（${effectiveTierMeta.label}）上游实时库存为 0，买家提货时可能暂时发不出去${
          !exclusiveTier && strategyHasFallback ? "（将按全局策略尝试回退）" : ""
        }。`
      );
    } else {
      warnings.push("上游实时库存为 0，买家提货时可能暂时发不出去。");
    }
  } else if (effectiveTierMeta && !effectiveTierStatus?.is_available) {
    warnings.push(
      `当前${exclusiveTier ? "锁定" : "首选"}档位（${effectiveTierMeta.label}）暂未从上游目录查到实时报价/库存，可刷新后再核对${
        !exclusiveTier && strategyHasFallback ? "（提货时将按全局策略尝试回退）" : ""
      }。`
    );
  } else if (
    requestedQty !== undefined &&
    requestedQty > 0 &&
    upstreamAvailable !== null &&
    requestedQty > upstreamAvailable
  ) {
    warnings.push(
      effectiveTierMeta
        ? `本次批量数量（${requestedQty}）大于 ${effectiveTierMeta.label} 上游实时余量（${upstreamAvailable}），请注意控制上货节奏防超卖！`
        : `本次批量数量（${requestedQty}）大于上游实时余量（${upstreamAvailable}），请注意控制上货节奏防超卖！`
    );
  }
  if (isPriceExceeded) {
    warnings.push(
      `${effectiveTierMeta ? `${effectiveTierMeta.label}当前` : "当前"}上游进价 ${formatUsd(
        currentPriceUsd
      )} 已超过熔断上限 ${formatCapUsd(
        maxCostUsd
      )}，${!exclusiveTier && effectiveTierMeta && strategyHasFallback ? "提货时将尝试其他可用档位" : "买家提货将触发熔断保护"}。`
    );
  }
  if (MAINTENANCE_SKU_KEYS.has(skuKey)) {
    warnings.push("该规格属于已停售/维护规格，仅建议用于定向补发或测试排查。");
  }

  return (
    <div className="issue-intel-strip stack-xs">
      <div className="issue-intel-metrics">
        <span className="issue-intel-pill">
          <span>{effectiveTierMeta ? `上游库存（${effectiveTierMeta.shortLabel}）` : "上游实时库存"}</span>
          <ToneBadge
            label={upstreamAvailable === 0 ? "0 件" : stock.label}
            tone={stock.tone}
          />
        </span>
        <span className="issue-intel-pill">
          <span>{effectiveTierMeta ? `进价 / 熔断（${effectiveTierMeta.shortLabel}）` : "进价 / 熔断"}</span>
          <strong>
            {formatUsd(currentPriceUsd)} / {formatCapUsd(maxCostUsd)}
          </strong>
        </span>
        <span className="issue-intel-pill">
          <span>本地在库未发</span>
          <strong>{formatCodeCount(localInStock)}</strong>
        </span>
        <span className="issue-intel-pill">
          <span>已发出待提货</span>
          <strong>{formatCodeCount(dispatchedUnused)}</strong>
        </span>
      </div>
      <div className="issue-intel-hint">{getSkuIssueHint(skuKey)}</div>
      {warnings.map((warning) => (
        <div key={warning} className="issue-intel-warning" role="status">
          <CastoriceIcon name="admin-alert" size={16} />
          <span>{warning}</span>
        </div>
      ))}
    </div>
  );
}

export function AdminIssuePage({
  token,
  overview,
  onUnauthorized,
  onIssued,
  onOpenCode,
}: AdminIssuePageProps) {
  const { pushToast } = useToast();
  const [searchParams] = useSearchParams();

  const skuStatusMap = useMemo(() => {
    const map = new Map<SkuKey, AdminSkuStatus>();
    for (const sku of overview.skus) {
      map.set(sku.sku_key, sku);
    }
    return map;
  }, [overview.skus]);

  const allSkuOptions = useMemo(() => {
    const seen = new Set<SkuKey>();
    const merged: Array<{ value: SkuKey; label: string; shortLabel: string }> = [];
    for (const option of ALL_SKU_OPTIONS) {
      const live = skuStatusMap.get(option.value);
      merged.push({
        value: option.value,
        label: live?.title || option.label,
        shortLabel: option.shortLabel,
      });
      seen.add(option.value);
    }
    for (const live of overview.skus) {
      if (!seen.has(live.sku_key)) {
        merged.push({
          value: live.sku_key,
          label: live.title,
          shortLabel: getSkuShortLabel(live.sku_key),
        });
      }
    }
    return merged;
  }, [overview.skus, skuStatusMap]);

  const defaultSku: SkuKey = allSkuOptions[0]?.value ?? "gpt_plus_apple";

  // 筛选只改变候选项，单笔和批量分别选定规格。
  const [skuKeyword, setSkuKeyword] = useState("");
  const [showMaintenanceSkus, setShowMaintenanceSkus] = useState(false);
  const [focusedMode, setFocusedMode] = useState<"single" | "batch" | null>(null);

  // Single issue state
  const [singleSku, setSingleSku] = useState<SkuKey>(defaultSku);
  const [singleExclusiveTier, setSingleExclusiveTier] = useState<ExclusiveTierOverride | "">("");
  const [singleChannel, setSingleChannel] = useState<Channel>("ldxp");
  const [externalOrderId, setExternalOrderId] = useState("");
  const [remark, setRemark] = useState("");
  const [singleLoading, setSingleLoading] = useState(false);
  const [singleError, setSingleError] = useState<string | null>(null);
  const [singleResult, setSingleResult] = useState<AdminIssueCodeResponse | null>(null);

  // Batch issue state
  const [batchSku, setBatchSku] = useState<SkuKey>(defaultSku);
  const [batchExclusiveTier, setBatchExclusiveTier] = useState<ExclusiveTierOverride | "">("");
  const [batchChannel, setBatchChannel] = useState<Channel>("16688");
  const [batchCount, setBatchCount] = useState("10");
  const [batchGoodsNo, setBatchGoodsNo] = useState(() => {
    const matched = overview.skus.find((sku) => sku.sku_key === defaultSku);
    return matched?.goods_no || "";
  });
  const [batchLabel, setBatchLabel] = useState("");
  const [skipChannelPush, setSkipChannelPush] = useState(false);
  const [batchLoading, setBatchLoading] = useState(false);
  const [batchError, setBatchError] = useState<string | null>(null);
  const [batchResult, setBatchResult] = useState<AdminBatchCodeResponse | null>(null);
  const [exportFormat, setExportFormat] = useState<BatchExportFormat>("with_url");

  // Recent batches state
  const [recentBatches, setRecentBatches] = useState<AdminBatchSummary[]>([]);
  const [batchesLoading, setBatchesLoading] = useState(false);
  const [batchesError, setBatchesError] = useState<string | null>(null);

  const skuSearchId = useId();
  const singleSkuId = useId();
  const singleChannelId = useId();
  const singleOrderId = useId();
  const singleRemarkId = useId();
  const singleTierGroupName = useId();
  const batchSkuId = useId();
  const batchChannelId = useId();
  const batchCountId = useId();
  const batchGoodsId = useId();
  const batchLabelId = useId();
  const batchTierGroupName = useId();

  const singleSkuRef = useRef<SkuKey>(singleSku);
  const batchSkuRef = useRef<SkuKey>(batchSku);
  const appliedQuery = useRef<string | null>(null);
  singleSkuRef.current = singleSku;
  batchSkuRef.current = batchSku;

  // URL Query prefill: /admin/issue?sku_key=...&channel=...&goods_no=...&count=...&mode=single|batch&tier=...
  useEffect(() => {
    const query = searchParams.toString();
    if (appliedQuery.current === query) return;
    appliedQuery.current = query;
    const qSku = searchParams.get("sku_key")?.trim() || "";
    const qChannel = searchParams.get("channel")?.trim() || "";
    const qGoodsNo = searchParams.get("goods_no")?.trim() || "";
    const qCount = searchParams.get("count")?.trim() || "";
    const qMode = searchParams.get("mode")?.trim().toLowerCase() || "";
    const qTier = (
      searchParams.get("exclusive_tier") ??
      searchParams.get("tier") ??
      ""
    )
      .trim()
      .toLowerCase();

    if (!qSku && !qChannel && !qGoodsNo && !qCount && !qMode && !qTier) return;

    const validSku = qSku && isKnownSkuKey(qSku) ? qSku : null;
    const validChannel =
      qChannel && VALID_CHANNELS.has(qChannel as Channel) ? (qChannel as Channel) : null;
    const validTier =
      qTier && VALID_EXCLUSIVE_TIERS.has(qTier as ExclusiveTierOverride)
        ? (qTier as ExclusiveTierOverride)
        : null;

    if (validSku && MAINTENANCE_SKU_KEYS.has(validSku)) {
      setShowMaintenanceSkus(true);
    }

    if (qMode === "single") {
      setFocusedMode("single");
      const targetSingleSku = validSku ?? singleSkuRef.current;
      if (validSku) setSingleSku(validSku);
      if (isExclusiveUltraSku(targetSingleSku)) {
        if (validTier) setSingleExclusiveTier(validTier);
      } else if (validSku) {
        setSingleExclusiveTier("");
      }
      if (validChannel) setSingleChannel(validChannel);
    } else if (qMode === "batch") {
      setFocusedMode("batch");
      const targetBatchSku = validSku ?? batchSkuRef.current;
      if (validSku) {
        setBatchSku(validSku);
        const matched = skuStatusMap.get(validSku);
        setBatchGoodsNo(qGoodsNo || matched?.goods_no || "");
      } else if (qGoodsNo) {
        setBatchGoodsNo(qGoodsNo);
      }
      if (isExclusiveUltraSku(targetBatchSku)) {
        if (validTier) setBatchExclusiveTier(validTier);
      } else if (validSku) {
        setBatchExclusiveTier("");
      }
      if (validChannel) setBatchChannel(validChannel);
      if (qCount) {
        const parsed = Number(qCount);
        if (Number.isInteger(parsed) && parsed >= 1 && parsed <= 500) {
          setBatchCount(String(parsed));
        }
      }
    } else {
      setFocusedMode(null);
      const targetSingleSku = validSku ?? singleSkuRef.current;
      const targetBatchSku = validSku ?? batchSkuRef.current;
      if (validSku) {
        setSingleSku(validSku);
        setBatchSku(validSku);
        const matched = skuStatusMap.get(validSku);
        setBatchGoodsNo(qGoodsNo || matched?.goods_no || "");
      } else if (qGoodsNo) {
        setBatchGoodsNo(qGoodsNo);
      }
      if (isExclusiveUltraSku(targetSingleSku)) {
        if (validTier) setSingleExclusiveTier(validTier);
      } else if (validSku) {
        setSingleExclusiveTier("");
      }
      if (isExclusiveUltraSku(targetBatchSku)) {
        if (validTier) setBatchExclusiveTier(validTier);
      } else if (validSku) {
        setBatchExclusiveTier("");
      }
      if (validChannel) {
        setSingleChannel(validChannel);
        setBatchChannel(validChannel);
      }
      if (qCount) {
        const parsed = Number(qCount);
        if (Number.isInteger(parsed) && parsed >= 1 && parsed <= 500) {
          setBatchCount(String(parsed));
        }
      }
    }
  }, [searchParams, skuStatusMap]);

  const loadRecentBatches = useCallback(async () => {
    setBatchesLoading(true);
    setBatchesError(null);
    try {
      const res = await listAdminBatches(token, { limit: 12 });
      setRecentBatches(res.items || []);
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      setBatchesError(caught instanceof ApiError ? caught.message : "加载最近制码批次失败");
    } finally {
      setBatchesLoading(false);
    }
  }, [token, onUnauthorized]);

  useEffect(() => {
    void loadRecentBatches();
  }, [loadRecentBatches]);

  const matchingOptions = useMemo(() => {
    const kw = skuKeyword.trim().toLowerCase();
    return allSkuOptions.filter(({ value, label, shortLabel }) => {
      if (!showMaintenanceSkus && MAINTENANCE_SKU_KEYS.has(value)) return false;
      const category = getSkuCategory(value);
      const family = category === "google_ultra" ? "家庭组" : "";
      const catLabel = getSkuCategoryLabel(category);
      const catShort = getSkuCategoryShortLabel(category);
      return (
        !kw ||
        [label, shortLabel, value, family, catLabel, catShort].some((text) =>
          text.toLowerCase().includes(kw)
        )
      );
    });
  }, [allSkuOptions, showMaintenanceSkus, skuKeyword]);

  const renderSkuSelect = (id: string, selected: SkuKey, change: (sku: SkuKey) => void, busy: boolean) => {
    const matches = matchingOptions.some(({ value }) => value === selected);
    const options = matches ? matchingOptions : allSkuOptions.filter(
      (option) => option.value === selected || matchingOptions.includes(option)
    );
    const shortcuts = skuKeyword.trim()
      ? matchingOptions.length <= 4 ? matchingOptions : []
      : matchingOptions.filter(({ value }) => getSkuCategory(value) === "google_ultra");
    return (
      <>
        {shortcuts.length > 0 && (
          <div
            className="issue-sku-options"
            role="group"
            aria-label={skuKeyword.trim() ? "匹配规格" : "Google / Gemini 规格"}
          >
            {shortcuts.map(({ value, shortLabel }) => (
              <button
                key={value}
                type="button"
                className={`filter-pill ${value === selected ? "is-active" : ""}`}
                aria-pressed={value === selected}
                disabled={busy}
                onClick={() => { if (value !== selected) change(value); }}
              >
                {shortLabel}
              </button>
            ))}
          </div>
        )}
        <select
          id={id}
          className="select"
          value={selected}
          disabled={busy}
          onChange={(event) => change(event.target.value as SkuKey)}
        >
          {groupBySkuCategory(options, (option) => option.value).map((group) => (
            <optgroup key={group.category} label={group.label}>
              {group.items.map((option) => {
                const spec = getSkuSpecSummary(option.value, option.label);
                return (
                  <option key={option.value} value={option.value}>
                    {option.shortLabel}
                    {spec ? ` · ${spec}` : ""}
                    {MAINTENANCE_SKU_KEYS.has(option.value) ? " [维护]" : ""}
                  </option>
                );
              })}
            </optgroup>
          ))}
        </select>
        {!matches && (
          <small className="field-hint" role="status">
            当前仍选中「{getSkuShortLabel(selected)}」，不在筛选结果中。请重新选择或清空筛选。
          </small>
        )}
      </>
    );
  };

  const handleSingleSkuChange = (nextSku: SkuKey) => {
    setSingleSku(nextSku);
    if (!isExclusiveUltraSku(nextSku)) {
      setSingleExclusiveTier("");
    }
    if (singleError) setSingleError(null);
  };

  const handleBatchSkuChange = (nextSku: SkuKey) => {
    setBatchSku(nextSku);
    if (!isExclusiveUltraSku(nextSku)) {
      setBatchExclusiveTier("");
    }
    const matched = skuStatusMap.get(nextSku);
    setBatchGoodsNo(matched?.goods_no || "");
    if (batchError) setBatchError(null);
  };

  const handleBatchChannelChange = (nextChannel: Channel) => {
    setBatchChannel(nextChannel);
    if (nextChannel === "16688" && !batchGoodsNo.trim()) {
      const matched = skuStatusMap.get(batchSku);
      if (matched?.goods_no) {
        setBatchGoodsNo(matched.goods_no);
      }
    }
    if (batchError) setBatchError(null);
  };

  const handleSingleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const trimmedOrder = externalOrderId.trim();
    if (!trimmedOrder) {
      setSingleError("请填写平台或外部订单号，方便以后核对售后");
      return;
    }

    setSingleLoading(true);
    setSingleError(null);
    try {
      const response = await issueAdminCode(token, {
        sku_key: singleSku,
        channel: singleChannel,
        external_order_id: trimmedOrder,
        remark: remark.trim() || undefined,
        exclusive_tier:
          isExclusiveUltraSku(singleSku) && singleExclusiveTier
            ? singleExclusiveTier
            : undefined,
      });
      setSingleResult(response);
      setExternalOrderId("");
      setRemark("");
      pushToast("已生成兑换码，请在结果中复制", "success");
      onIssued();
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      const message = caught instanceof ApiError ? caught.message : "生成兑换码失败，请重试";
      setSingleError(message);
      pushToast(message, "error");
    } finally {
      setSingleLoading(false);
    }
  };

  const handleBatchSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const parsedCount = Number(batchCount);
    if (!Number.isInteger(parsedCount) || parsedCount < 1 || parsedCount > 500) {
      setBatchError("批量生成数量请填 1 到 500 之间的整数");
      return;
    }
    const trimmedGoodsNo = batchGoodsNo.trim();
    if (batchChannel === "16688" && !trimmedGoodsNo) {
      setBatchError("16688 上货必须填写 16688 商品编号（goods_no），避免提交失败或串货");
      return;
    }

    setBatchLoading(true);
    setBatchError(null);
    try {
      const response = await batchAdminCodes(token, {
        sku_key: batchSku,
        channel: batchChannel,
        count: parsedCount,
        goods_no: batchChannel === "16688" ? trimmedGoodsNo : undefined,
        batch_label: batchLabel.trim() || undefined,
        skip_channel_push: batchChannel === "16688" ? skipChannelPush : undefined,
        exclusive_tier:
          isExclusiveUltraSku(batchSku) && batchExclusiveTier
            ? batchExclusiveTier
            : undefined,
      });
      setBatchResult(response);
      if (
        response.channel === "16688" &&
        response.export_lines_16688_multiline &&
        response.export_lines_16688_multiline.trim()
      ) {
        setExportFormat("multiline_16688");
      } else {
        setExportFormat("with_url");
      }
      pushToast(`批量生成成功：共 ${response.count} 个兑换码`, "success");
      onIssued();
      void loadRecentBatches();
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      const message = caught instanceof ApiError ? caught.message : "批量制码失败，请重试";
      setBatchError(message);
      pushToast(message, "error");
    } finally {
      setBatchLoading(false);
    }
  };

  const activeBatchText = batchResult
    ? exportFormat === "with_url"
      ? batchResult.export_lines_with_url
      : exportFormat === "multiline_16688" && batchResult.export_lines_16688_multiline
        ? batchResult.export_lines_16688_multiline
        : batchResult.export_lines_code_only
    : "";

  const parsedBatchQty = Number(batchCount);
  const validBatchQty =
    Number.isInteger(parsedBatchQty) && parsedBatchQty > 0 ? parsedBatchQty : undefined;
  const singleResultChannel: Channel = singleResult?.item?.channel ?? singleChannel;
  const isTaobaoResult = singleResultChannel === "taobao";
  const singleResultTierMeta = getExclusiveTierMeta(singleResult?.item?.exclusive_tier);
  const batchResultTierMeta = getExclusiveTierMeta(batchResult?.exclusive_tier);

  return (
    <div className="stack-lg admin-issue-page">
      <header className="admin-header admin-header--minimal ops-page-header">
        <div>
          <h1 className="admin-title admin-page-title">发码工作台</h1>
          <p className="admin-sub admin-page-sub">
            单笔发给买家，批量用于备货。买家提货时才向上游下单。
          </p>
        </div>
        <div className="ops-header-actions">
          <span className="badge badge-neutral ops-tabular">
            可用规格 {matchingOptions.length} / {allSkuOptions.length}
          </span>
          <Link to="/admin/orders" className="btn btn-secondary btn-sm">
            查看订单台账
          </Link>
        </div>
      </header>

      <section className="ops-card ops-card--compact ops-issue-filter-bar issue-filter-bar" aria-label="SKU 快速筛选">
        <div className="issue-filter-search ops-issue-filter-input">
          <label htmlFor={skuSearchId} className="sr-only">
            按关键词筛选规格
          </label>
          <input
            id={skuSearchId}
            type="search"
            className="input"
            placeholder="搜家庭组、商品名或规格编号"
            value={skuKeyword}
            onChange={(event) => setSkuKeyword(event.target.value)}
          />
          {skuKeyword && (
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => setSkuKeyword("")}
            >
              清空
            </button>
          )}
        </div>

        <label className="issue-toggle-label">
          <input
            type="checkbox"
            checked={showMaintenanceSkus}
            onChange={(event) => setShowMaintenanceSkus(event.target.checked)}
          />
          <span>显示停售或维护规格</span>
        </label>

        <span className="issue-filter-count ops-issue-filter-meta">
          匹配 {matchingOptions.length} / {allSkuOptions.length} 款
        </span>
      </section>

      <div className="admin-two-col ops-issue-grid">
        <section
          className={`ops-card ops-card--primary ops-issue-card ${focusedMode === "single" ? "issue-card-focused" : ""}`}
          aria-label="单笔发码"
        >
          <div className="ops-section-head">
            <div>
              <h2 className="ops-section-title">
                <CastoriceIcon name="admin-craft" size={20} />
                <span>单笔即时发码</span>
              </h2>
              <p className="ops-section-sub">生成 1 个兑换码和发货话术，适合成交后立即发给买家</p>
            </div>
            <ToneBadge label="常用主路径" tone="info" />
          </div>

          <form className="ops-issue-form" onSubmit={handleSingleSubmit} noValidate>
            <div className="field-group">
              <label htmlFor={singleSkuId} className="field-label">商品规格</label>
              {renderSkuSelect(singleSkuId, singleSku, handleSingleSkuChange, singleLoading)}
              <SkuIntelStrip
                skuKey={singleSku}
                skuStatus={skuStatusMap.get(singleSku)}
                exclusiveTier={singleExclusiveTier}
              />
            </div>

            {isExclusiveUltraSku(singleSku) && (
              <ExclusiveTierSelector
                skuStatus={skuStatusMap.get(singleSku)}
                value={singleExclusiveTier}
                onChange={setSingleExclusiveTier}
                name={singleTierGroupName}
              />
            )}

            <div className="field-group">
              <label htmlFor={singleChannelId} className="field-label">
                <span>销售渠道</span>
              </label>
              <select
                id={singleChannelId}
                className="select"
                value={singleChannel}
                onChange={(event) => setSingleChannel(event.target.value as Channel)}
              >
                <option value="ldxp">链动小铺（直接发码，不查 16688 订单）</option>
                <option value="taobao">淘宝（直接发码，附旺旺话术）</option>
                <option value="agent">自有代理（线下 / 微信代理直发）</option>
                <option value="16688">16688（仅限已成交补发，正常上货请用批量制码）</option>
              </select>
              {singleChannel === "16688" && (
                <span className="field-hint" style={{ color: "#b45309" }}>
                  16688 单笔仅用于已成交补发，正常上货请用「批量制码」。
                </span>
              )}
            </div>

            <div className="field-group">
              <label htmlFor={singleOrderId} className="field-label">
                <span>平台 / 外部订单号</span>
                <span className="field-hint">必填</span>
              </label>
              <div className="issue-inline-action">
                <input
                  id={singleOrderId}
                  type="text"
                  className={`input ${singleError ? "input-error" : ""}`}
                  placeholder="例如：TB202612140001、链动单号或微信交易单号"
                  value={externalOrderId}
                  onChange={(event) => {
                    setExternalOrderId(event.target.value);
                    if (singleError) setSingleError(null);
                  }}
                />
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => {
                    setExternalOrderId(buildTempOrderNo(singleChannel));
                    if (singleError) setSingleError(null);
                  }}
                >
                  一键生成临时单号
                </button>
              </div>
            </div>

            <div className="field-group">
              <label htmlFor={singleRemarkId} className="field-label">
                <span>备注（可选）</span>
              </label>
              <input
                id={singleRemarkId}
                type="text"
                className="input"
                placeholder="例如：买家昵称、代理名称或售后备注"
                value={remark}
                onChange={(event) => setRemark(event.target.value)}
              />
            </div>

            {singleError && (
              <p className="field-error" role="alert">
                <CastoriceIcon name="alert" size={16} />
                <span>{singleError}</span>
              </p>
            )}

            <div className="ops-issue-footer">
              <span className="ops-issue-footer-note">
                {getSkuShortLabel(singleSku)} · {getChannelLabel(singleChannel)}
              </span>
              <button
                type="submit"
                className={`btn btn-primary ${singleLoading ? "is-loading" : ""}`}
                disabled={singleLoading}
                aria-busy={singleLoading}
              >
                {singleLoading ? (
                  <>
                    <CastoriceIcon name="refresh" size={17} spin />
                    <span>生成中...</span>
                  </>
                ) : (
                  <>
                    <CastoriceIcon name="voucher" size={17} />
                    <span>
                      {singleChannel === "taobao" ? "生成兑换码和旺旺话术" : "生成兑换码和发货话术"}
                    </span>
                  </>
                )}
              </button>
            </div>
          </form>

          {singleResult && (
            <div className="ops-issue-result stack-sm">
              <div className="row-between">
                <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                  <strong style={{ fontSize: 14 }}>已生成 · {getSkuShortLabel(singleResult.item.sku_key)} · {getChannelLabel(singleResultChannel)}</strong>
                  {singleResultTierMeta && (
                    <ToneBadge
                      label={`锁定 ${singleResultTierMeta.label}`}
                      tone={singleResultTierMeta.tone}
                    />
                  )}
                </div>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => onOpenCode(singleResult.code)}
                >
                  查看详情
                </button>
              </div>

              <div className="credential-box">
                <div className="credential-label">提货码与直达链接</div>
                <div className="credential-value">{singleResult.code}</div>
                <div style={{ fontSize: 12.5, color: "var(--ink-3)", wordBreak: "break-all" }}>
                  {singleResult.redeem_url}
                </div>
                <div className="row">
                  <CopyButton text={singleResult.redeem_url} label="复制提货链接" variant="secondary" />
                  <CopyButton text={singleResult.code} label="仅复制兑换码" variant="ghost" />
                </div>
              </div>

              <div className="stack-sm">
                <div className="row-between">
                  <span className="field-label">
                    {isTaobaoResult ? "旺旺发货话术" : "发货话术"}
                  </span>
                  <CopyButton
                    text={singleResult.wangwang_message}
                    label={isTaobaoResult ? "复制旺旺话术" : "复制发货话术"}
                    toastMessage={
                      isTaobaoResult
                        ? "已复制旺旺话术，可直接发给买家"
                        : "已复制发货话术，可直接发给买家"
                    }
                    variant="primary"
                  />
                </div>
                <pre className="code-output">{singleResult.wangwang_message}</pre>
              </div>
            </div>
          )}
        </section>

        <section
          className={`ops-card ops-issue-card ${focusedMode === "batch" ? "issue-card-focused" : ""}`}
          aria-label="批量制码"
        >
          <div className="ops-section-head">
            <div>
              <h2 className="ops-section-title">
                <CastoriceIcon name="admin-settings" size={20} />
                <span>批量制码</span>
              </h2>
              <p className="ops-section-sub">每批最多 500 个，支持直推 16688 或导出 TXT</p>
            </div>
            <span className="badge badge-neutral ops-tabular">上限 500 码/批</span>
          </div>

          <form className="ops-issue-form" onSubmit={handleBatchSubmit} noValidate>
            <div className="field-group">
              <label htmlFor={batchSkuId} className="field-label">商品规格</label>
              {renderSkuSelect(batchSkuId, batchSku, handleBatchSkuChange, batchLoading)}
              <SkuIntelStrip
                skuKey={batchSku}
                skuStatus={skuStatusMap.get(batchSku)}
                requestedQty={validBatchQty}
                exclusiveTier={batchExclusiveTier}
              />
            </div>

            {isExclusiveUltraSku(batchSku) && (
              <ExclusiveTierSelector
                skuStatus={skuStatusMap.get(batchSku)}
                value={batchExclusiveTier}
                onChange={setBatchExclusiveTier}
                name={batchTierGroupName}
              />
            )}

            <div className="field-group">
              <label htmlFor={batchChannelId} className="field-label">
                <span>上架渠道</span>
              </label>
              <select
                id={batchChannelId}
                className="select"
                value={batchChannel}
                onChange={(event) => handleBatchChannelChange(event.target.value as Channel)}
              >
                <option value="16688">16688 自动发卡上货</option>
                <option value="ldxp">链动小铺（批量生成导出上货）</option>
                <option value="taobao">淘宝 / 手动发货备码</option>
                <option value="agent">自有代理（大宗线下备码）</option>
              </select>
              <span className="field-hint">
                {batchChannel === "16688"
                  ? "默认直推 16688 库存；若 16688 OpenAPI 波动，可勾选下方“仅本地生成导出”后手动导卡。"
                  : batchChannel === "ldxp"
                    ? "生成后可导出上货到链动小铺或手动发给买家，提货时无需 16688 订单。"
                    : batchChannel === "agent"
                      ? "生成后可交付给线下代理（线上代理建议走「代理分销」钱包自动扣款下单）。"
                      : "生成后可手动发给买家，提货时无需 16688 订单。"}
              </span>
            </div>

            <div className="field-group">
              <label htmlFor={batchCountId} className="field-label">
                <span>生成数量（1 至 500）</span>
              </label>
              <input
                id={batchCountId}
                type="number"
                min={1}
                max={500}
                className={`input ${batchError ? "input-error" : ""}`}
                value={batchCount}
                onChange={(event) => {
                  setBatchCount(event.target.value);
                  if (batchError) setBatchError(null);
                }}
              />
              <div className="issue-qty-pills">
                {BATCH_QTY_PRESETS.map((preset) => (
                  <button
                    key={preset}
                    type="button"
                    className={`filter-pill ${batchCount === String(preset) ? "is-active" : ""}`}
                    aria-pressed={batchCount === String(preset)}
                    onClick={() => {
                      setBatchCount(String(preset));
                      if (batchError) setBatchError(null);
                    }}
                  >
                    {preset} 个
                  </button>
                ))}
              </div>
            </div>

            {batchChannel === "16688" && (
              <>
                <div className="field-group">
                  <label htmlFor={batchGoodsId} className="field-label">
                    <span>16688 商品编号（必填）</span>
                    <span className="field-hint">提货前自动核对，防止不同规格串货</span>
                  </label>
                  <input
                    id={batchGoodsId}
                    type="text"
                    className={`input ${!batchGoodsNo.trim() && batchError ? "input-error" : ""}`}
                    placeholder="例如：G16688-GPT-01（切换规格时自动回填）"
                    value={batchGoodsNo}
                    onChange={(event) => {
                      setBatchGoodsNo(event.target.value);
                      if (batchError) setBatchError(null);
                    }}
                  />
                </div>

                <label className="issue-checkbox-card">
                  <input
                    type="checkbox"
                    checked={skipChannelPush}
                    onChange={(event) => setSkipChannelPush(event.target.checked)}
                  />
                  <div className="stack-xs">
                    <strong>仅本地生成卡密导出，暂不直推 16688 库存</strong>
                    <span>
                      适合 16688 OpenAPI 临时维护或限流时，先按 16688 多行卡密格式导出并人工导入卡池。
                    </span>
                  </div>
                </label>
              </>
            )}

            <div className="field-group">
              <label htmlFor={batchLabelId} className="field-label">
                <span>批次标签（可选）</span>
              </label>
              <input
                id={batchLabelId}
                type="text"
                className="input"
                placeholder="例如：11月23日首批补货"
                value={batchLabel}
                onChange={(event) => setBatchLabel(event.target.value)}
              />
            </div>

            <div className="issue-batch-summary" role="status">
              <strong>{getSkuShortLabel(batchSku)} · {validBatchQty && validBatchQty <= 500 ? `${validBatchQty} 个` : "请核对数量"}</strong>
              <span>
                {isExclusiveUltraSku(batchSku) && `${getExclusiveTierMeta(batchExclusiveTier)?.label ?? "跟随全局策略"} · `}
                {batchChannel === "16688"
                  ? skipChannelPush ? "仅本地导出，不推送 16688" : "生成后直推 16688 库存"
                  : `${getChannelLabel(batchChannel)} · 本地导出`}
              </span>
            </div>

            {batchError && (
              <p className="field-error" role="alert">
                <CastoriceIcon name="alert" size={16} />
                <span>{batchError}</span>
              </p>
            )}

            <div className="ops-issue-footer">
              <span className="ops-issue-footer-note">
                预计生成 {validBatchQty && validBatchQty <= 500 ? `${validBatchQty} 码` : "待核对"}
              </span>
              <button
                type="submit"
                className={`btn btn-warm ${batchLoading ? "is-loading" : ""}`}
                disabled={batchLoading}
                aria-busy={batchLoading}
              >
                {batchLoading ? (
                  <>
                    <CastoriceIcon name="refresh" size={17} spin />
                    <span>批量生成中...</span>
                  </>
                ) : (
                  <>
                    <CastoriceIcon name="admin-settings" size={17} />
                    <span>批量生成兑换码</span>
                  </>
                )}
              </button>
            </div>
          </form>

          {batchResult && (
            <div className="ops-issue-result stack-sm">
              <div className="row-between" style={{ flexWrap: "wrap", gap: 8 }}>
                <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                  <strong style={{ fontSize: 14 }}>批次 {batchResult.batch_id}</strong>
                  <span style={{ fontSize: 12.5, color: "var(--ink-3)" }}>
                    {getSkuShortLabel(batchResult.sku_key)} · {getChannelLabel(batchResult.channel)} · {batchResult.count} 个
                  </span>
                  {batchResultTierMeta && (
                    <ToneBadge
                      label={`锁定 ${batchResultTierMeta.label}`}
                      tone={batchResultTierMeta.tone}
                    />
                  )}
                  {batchResult.channel === "16688" &&
                    batchResult.import_confirmed &&
                    !batchResult.channel_push_skipped && (
                    <ToneBadge label="已直推 16688" tone="success" />
                  )}
                  {batchResult.channel_push_skipped && (
                    <ToneBadge label="仅本地导出" tone="warning" />
                  )}
                  <Link
                    to={`/admin/orders?batch_id=${encodeURIComponent(batchResult.batch_id)}`}
                    className="btn btn-ghost btn-sm"
                  >
                    去订单明细查看
                  </Link>
                </div>
                {activeBatchText && (
                  <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
                    <button
                      type="button"
                      className={`filter-pill ${exportFormat === "with_url" ? "is-active" : ""}`}
                      style={{ minHeight: 32, padding: "0 11px" }}
                      onClick={() => setExportFormat("with_url")}
                    >
                      码 + 链接
                    </button>
                    <button
                      type="button"
                      className={`filter-pill ${exportFormat === "code_only" ? "is-active" : ""}`}
                      style={{ minHeight: 32, padding: "0 11px" }}
                      onClick={() => setExportFormat("code_only")}
                    >
                      仅兑换码
                    </button>
                    {batchResult.export_lines_16688_multiline && (
                      <button
                        type="button"
                        className={`filter-pill ${
                          exportFormat === "multiline_16688" ? "is-active" : ""
                        }`}
                        style={{ minHeight: 32, padding: "0 11px" }}
                        onClick={() => setExportFormat("multiline_16688")}
                      >
                        16688 多行卡密格式
                      </button>
                    )}
                  </div>
                )}
              </div>

              {activeBatchText ? <>
                <pre className="code-output">{activeBatchText}</pre>

                <div className="row">
                <CopyButton
                  text={activeBatchText}
                  label="复制全部导出行"
                  toastMessage="已复制本批次全部兑换码"
                  variant="primary"
                />
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => {
                    downloadTextFile(
                      `${batchResult.batch_id}-${exportFormat}.txt`,
                      `${activeBatchText}\n`
                    );
                    pushToast("已导出 TXT 文件", "success");
                  }}
                >
                  <CastoriceIcon name="download" size={16} />
                  <span>下载 TXT</span>
                </button>
                </div>
              </> : (
                <p>兑换码已导入 16688 库存，由平台统一自动发货。</p>
              )}
            </div>
          )}
        </section>
      </div>

      <section className="ops-card stack" aria-label="最近手动制码批次">
        <div className="ops-section-head">
          <div>
            <h2 className="ops-section-title">最近手动制码批次</h2>
            <p className="ops-section-sub">
              展示最近 12 个批次的消耗与作废进度，点击可一键跳转订单页按批次号筛选明细
            </p>
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={batchesLoading}
            onClick={() => void loadRecentBatches()}
          >
            <CastoriceIcon name="refresh" size={15} spin={batchesLoading} />
            <span>刷新批次</span>
          </button>
        </div>

        {batchesError && (
          <p className="field-error" role="alert">
            <CastoriceIcon name="alert" size={16} />
            <span>{batchesError}</span>
          </p>
        )}

        {batchesLoading && recentBatches.length === 0 ? (
          <div className="stack-xs">
            <div className="skeleton" style={{ height: 38, width: "100%" }} />
            <div className="skeleton" style={{ height: 38, width: "100%" }} />
          </div>
        ) : recentBatches.length === 0 ? (
          <div className="ops-table-empty">暂无手动批量制码记录。</div>
        ) : (
          <div className="ops-table-wrap">
            <table className="ops-table">
              <thead>
                <tr>
                  <th>批次号 / 标签</th>
                  <th>商品规格</th>
                  <th>渠道</th>
                  <th className="ops-col-num">总数</th>
                  <th>未用 / 已领 / 已作废</th>
                  <th>创建时间</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {recentBatches.map((batch) => {
                  const total = batch.count ?? batch.total_count ?? 0;
                  const redeemed = batch.completed_count ?? batch.redeemed_count ?? 0;
                  const batchTierMeta = getExclusiveTierMeta(batch.exclusive_tier);
                  return (
                    <tr key={batch.batch_id}>
                      <td>
                        <div className="ops-mono" style={{ fontWeight: 600 }}>
                          {batch.batch_id}
                        </div>
                        {batch.batch_label && (
                          <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                            {batch.batch_label}
                          </div>
                        )}
                      </td>
                      <td>
                        <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
                          <span>{batch.sku_title || getSkuShortLabel(batch.sku_key)}</span>
                          {batchTierMeta && (
                            <span
                              className={`tier-mini-badge tier-mini-badge--${batchTierMeta.tone}`}
                            >
                              锁·{batchTierMeta.shortLabel}
                            </span>
                          )}
                        </div>
                        {batch.goods_no && (
                          <div className="ops-mono" style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                            商品号：{batch.goods_no}
                          </div>
                        )}
                      </td>
                      <td>
                        <ToneBadge label={getChannelLabel(batch.channel)} tone="info" />
                      </td>
                      <td className="ops-col-num">
                        <strong>{total}</strong>
                      </td>
                      <td className="ops-tabular">
                        <span style={{ color: "var(--tone-success)", fontWeight: 600 }}>
                          {batch.unused_count}
                        </span>
                        {" / "}
                        <span style={{ color: "var(--brand-iris)", fontWeight: 600 }}>{redeemed}</span>
                        {" / "}
                        <span style={{ color: "var(--tone-danger)" }}>{batch.revoked_count}</span>
                      </td>
                      <td className="ops-tabular" style={{ whiteSpace: "nowrap", fontSize: 12.5, color: "var(--text-muted)" }}>
                        {formatDateTime(batch.created_at)}
                      </td>
                      <td>
                        <Link
                          to={`/admin/orders?batch_id=${encodeURIComponent(batch.batch_id)}`}
                          className="btn btn-secondary btn-sm"
                        >
                          查明细
                        </Link>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
