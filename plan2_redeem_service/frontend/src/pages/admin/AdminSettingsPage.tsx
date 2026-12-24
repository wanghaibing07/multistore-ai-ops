import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import {
  ApiError,
  getAdminExclusiveSettings,
  getAdminUpstreamCatalogHealth,
  rebindAdminUpstreamSku,
  sendAdminDotTestEmail,
  sendAdminTestEmail,
  syncAdminDotReplies,
  updateAdminExclusiveSettings,
  updateAdminSku,
} from "../../api/adminClient";
import { CastoriceIcon } from "../../components/CastoriceIcon";
import { GlassTooltip } from "../../components/GlassTooltip";
import { useToast } from "../../components/ToastProvider";
import "../../styles/admin-ops-pages.css";
import type {
  AdminExclusiveSettingsResponse,
  AdminOverviewResponse,
  AdminSkuStatus,
  AdminUpstreamCandidateItem,
  AdminUpstreamCatalogHealthItem,
  AdminUpstreamCatalogHealthResponse,
  ExclusiveAdminTierStrategy,
  ExclusiveFulfillmentProvider,
  LdxpUltraListing,
  SkuKey,
} from "../../types/api";
import {
  SKU_CATEGORY_ORDER,
  compareSkuOrder,
  formatDateTime,
  formatUsd,
  getSkuCategory,
  getSkuCategoryLabel,
  getSkuCategoryShortLabel,
  getSkuShortLabel,
  getSkuSpecSummary,
  isExclusiveUltraSku,
} from "../../utils/format";
import { getAdminSkuMeta } from "../../utils/adminSkuMeta";
import type { SkuCategory } from "../../utils/skuProfiles";

interface AdminSettingsPageProps {
  token: string;
  overview: AdminOverviewResponse;
  onUnauthorized: () => void;
  onUpdated: () => Promise<void>;
}

export interface SkuDraft {
  maxCost: string;
  goodsNo: string;
}

interface ExclusiveDraft {
  provider: ExclusiveFulfillmentProvider;
  tierStrategy: ExclusiveAdminTierStrategy;
  inviteEmail: string;
  standardProductId: string;
  standardMaxCostUsd: string;
  vipProductId: string;
  vipMaxCostUsd: string;
  vipProProductId: string;
  vipProMaxCostUsd: string;
  dotTriggerEmail: string;
  dotReplyAllowedSenders: string;
  dotImapEnabled: boolean;
  dotReplyTimeoutMinutes: string;
}

interface RebindDraft {
  productId: string;
  maxCostUsd: string;
}

const TIER_STRATEGY_OPTIONS: Array<{
  value: ExclusiveAdminTierStrategy;
  label: string;
  hint: string;
}> = [
  {
    value: "vip_first",
    label: "VIP 优先（推荐）",
    hint: "优先命中 VIP 梯队，缺货或超价自动回退至标准梯队",
  },
  {
    value: "standard_then_vip",
    label: "标准优先，缺货升 VIP",
    hint: "先尝试低价标准梯队，缺货或不可用时自动升级 VIP",
  },
  {
    value: "vip_pro_first",
    label: "VIP Pro 优先",
    hint: "优先走最高稳定度的 VIP Pro 梯队，依次回退 VIP / 标准",
  },
  {
    value: "standard_only",
    label: "仅标准梯队",
    hint: "锁定标准商品 ID，不自动跨梯队升档",
  },
];

function numToDraft(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "";
  return String(value);
}

function parseOptionalNonNegativeNumber(raw: string): number | null | "invalid" {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed) || parsed < 0) return "invalid";
  return parsed;
}

export function parseMaxCostDraft(
  raw: string
): { ok: true; value: number } | { ok: false; reason: "empty" | "invalid" } {
  const trimmed = raw.trim();
  if (!trimmed) return { ok: false, reason: "empty" };
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed) || parsed < 0) return { ok: false, reason: "invalid" };
  return { ok: true, value: parsed };
}

export function mergeSkuDraftsOnRefresh(
  current: Record<string, SkuDraft>,
  prevServerDrafts: Record<string, SkuDraft>,
  nextServerDrafts: Record<string, SkuDraft>,
  justSavedSkus: ReadonlySet<string>
): Record<string, SkuDraft> {
  const merged: Record<string, SkuDraft> = { ...nextServerDrafts };
  for (const key of Object.keys(nextServerDrafts)) {
    if (justSavedSkus.has(key)) {
      merged[key] = nextServerDrafts[key];
      continue;
    }
    const prevServer = prevServerDrafts[key];
    const curDraft = current[key];
    if (
      curDraft &&
      prevServer &&
      (curDraft.maxCost !== prevServer.maxCost || curDraft.goodsNo !== prevServer.goodsNo)
    ) {
      merged[key] = curDraft;
    }
  }
  return merged;
}

function buildExclusiveDraft(settings: AdminExclusiveSettingsResponse): ExclusiveDraft {
  return {
    provider: settings.exclusive_admin_fulfillment_provider || "canboso",
    tierStrategy: settings.exclusive_admin_tier_strategy || "vip_first",
    inviteEmail: settings.exclusive_admin_invite_email || "",
    standardProductId: settings.exclusive_admin_standard_product_id || "",
    standardMaxCostUsd: numToDraft(settings.exclusive_admin_standard_max_cost_usd),
    vipProductId: settings.exclusive_admin_vip_product_id || "",
    vipMaxCostUsd: numToDraft(settings.exclusive_admin_vip_max_cost_usd),
    vipProProductId: settings.exclusive_admin_vip_pro_product_id || "",
    vipProMaxCostUsd: numToDraft(settings.exclusive_admin_vip_pro_max_cost_usd),
    dotTriggerEmail: settings.dot_trigger_email || "",
    dotReplyAllowedSenders: settings.dot_reply_allowed_senders || "",
    dotImapEnabled: Boolean(settings.dot_imap_enabled),
    dotReplyTimeoutMinutes: String(settings.dot_reply_timeout_minutes ?? 20),
  };
}

function buildDrafts(skus: AdminSkuStatus[]): Record<string, SkuDraft> {
  const result: Record<string, SkuDraft> = {};
  for (const sku of skus) {
    result[sku.sku_key] = {
      maxCost: String(sku.max_cost_usd),
      goodsNo: sku.goods_no || "",
    };
  }
  return result;
}

export function LdxpUltraSummary({ listing }: { listing: LdxpUltraListing }) {
  const label = {
    listed: "上游有货",
    out_of_stock: "上游缺货",
    unavailable: "目录不可用",
    missing: "目录中未找到",
    mismatch: "上游商品信息冲突",
    incomplete: "价格或库存待核实",
  }[listing.status];
  return (
    <div className="stack" style={{ gap: 6 }}>
      <div className="row-between" style={{ gap: 8, flexWrap: "wrap" }}>
        <strong>链动小铺 · Ultra 20X 成品母号（无月保）</strong>
        <a href={`https://wzyp.cn/item/${encodeURIComponent(listing.item_code)}`}
           target="_blank" rel="noopener noreferrer" className="btn btn-secondary btn-sm">
          查看店铺商品
        </a>
      </div>
      <div className="row" style={{ gap: 10, flexWrap: "wrap" }}>
        <span className={`badge ${listing.status === "listed" ? "badge-info" : "badge-warning"}`}>{label}</span>
        <span>上游单价 {listing.price_usd === null ? "未知" : formatUsd(listing.price_usd)}</span>
        <span>上游库存 {listing.available ?? "未知"}</span>
        <code>{listing.product_id}</code>
      </div>
      <p className="card-subtitle">仅核对上游目录。店铺可售库存需在链动确认，此处不发码、不采购。</p>
    </div>
  );
}

function isHealthItemBroken(item: AdminUpstreamCatalogHealthItem): boolean {
  if (item.healthy === false) return true;
  if (item.healthy === true) return false;
  const status = (item.status || "").toLowerCase();
  if (!status || status === "ok" || status === "healthy") return false;
  return true;
}

function getHealthStatusBadge(item: AdminUpstreamCatalogHealthItem): {
  label: string;
  className: string;
} {
  const status = (item.status || "").toLowerCase();
  if (!isHealthItemBroken(item)) {
    return { label: "绑定健康", className: "badge-success" };
  }
  if (status === "missing" || status === "not_found" || status === "invalid") {
    return { label: "ID 失效", className: "badge-danger" };
  }
  if (status === "out_of_stock") {
    return { label: "上游缺货", className: "badge-warning" };
  }
  if (status === "price_exceeded") {
    return { label: "超价停单", className: "badge-warning" };
  }
  return { label: status ? `异常(${status})` : "需检查", className: "badge-danger" };
}

function buildFallbackHealthFromOverview(skus: AdminSkuStatus[]): AdminUpstreamCatalogHealthResponse {
  const items: AdminUpstreamCatalogHealthItem[] = skus.map((sku) => {
    const status = !sku.is_available
      ? "out_of_stock"
      : sku.price_exceeded
      ? "price_exceeded"
      : "healthy";
    return {
      sku_key: sku.sku_key,
      sku_title: sku.title,
      canboso_product_id: sku.canboso_product_id,
      configured_product_id: sku.canboso_product_id,
      healthy: status === "healthy",
      status,
      current_price_usd: sku.current_price_usd,
      max_cost_usd: sku.max_cost_usd,
      available: sku.available,
      error: !sku.is_available
        ? "当前上游不可用或库存为 0"
        : sku.price_exceeded
        ? "现价高于本地设定的最高进价上限"
        : null,
    };
  });
  const brokenCount = items.filter(isHealthItemBroken).length;
  return {
    ok: brokenCount === 0,
    checked_at: null,
    total: items.length,
    healthy_count: items.length - brokenCount,
    broken_count: brokenCount,
    items,
  };
}

export function AdminSettingsPage({
  token,
  overview,
  onUnauthorized,
  onUpdated,
}: AdminSettingsPageProps) {
  const { pushToast } = useToast();
  const [drafts, setDrafts] = useState<Record<string, SkuDraft>>(() =>
    buildDrafts(overview.skus)
  );
  const prevServerDraftsRef = useRef<Record<string, SkuDraft>>(buildDrafts(overview.skus));
  const justSavedSkusRef = useRef<Set<string>>(new Set());
  const [savingSku, setSavingSku] = useState<SkuKey | null>(null);
  const [savingAllSkus, setSavingAllSkus] = useState(false);
  const [activeAnchor, setActiveAnchor] = useState<string>("settings-exclusive");
  const [skuSearch, setSkuSearch] = useState("");
  const [skuCategory, setSkuCategory] = useState<"all" | SkuCategory>("all");

  const [sendingEmail, setSendingEmail] = useState(false);
  const [emailResult, setEmailResult] = useState<string | null>(null);

  const [exclusiveSettings, setExclusiveSettings] =
    useState<AdminExclusiveSettingsResponse | null>(null);
  const [exclusiveDraft, setExclusiveDraft] = useState<ExclusiveDraft | null>(null);
  const [exclusiveLoading, setExclusiveLoading] = useState(true);
  const [exclusiveError, setExclusiveError] = useState<string | null>(null);
  const [savingExclusive, setSavingExclusive] = useState(false);
  const [legacyDotOpen, setLegacyDotOpen] = useState(false);

  const [syncingDotReplies, setSyncingDotReplies] = useState(false);
  const [sendingDotTestEmail, setSendingDotTestEmail] = useState(false);
  const [dotOpMessage, setDotOpMessage] = useState<{
    tone: "success" | "warning" | "danger";
    text: string;
  } | null>(null);

  const [catalogHealth, setCatalogHealth] =
    useState<AdminUpstreamCatalogHealthResponse | null>(null);
  const [catalogHealthLoading, setCatalogHealthLoading] = useState(false);
  const [catalogHealthError, setCatalogHealthError] = useState<string | null>(null);
  const [catalogHealthFallback, setCatalogHealthFallback] = useState(false);
  const [showHealthyCatalogRows, setShowHealthyCatalogRows] = useState(false);
  const [rebindDrafts, setRebindDrafts] = useState<Record<string, RebindDraft>>({});
  const [rebindingSku, setRebindingSku] = useState<string | null>(null);
  const [expandedRebindSku, setExpandedRebindSku] = useState<string | null>(null);

  const loadExclusiveSettings = useCallback(async () => {
    setExclusiveLoading(true);
    setExclusiveError(null);
    try {
      const loaded = await getAdminExclusiveSettings(token);
      setExclusiveSettings(loaded);
      const nextDraft = buildExclusiveDraft(loaded);
      setExclusiveDraft(nextDraft);
      if (nextDraft.provider === "dot_email") {
        setLegacyDotOpen(true);
      }
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      setExclusiveError(
        caught instanceof ApiError ? caught.message : "加载独享直连与路由配置失败"
      );
    } finally {
      setExclusiveLoading(false);
    }
  }, [token, onUnauthorized]);

  const loadCatalogHealth = useCallback(
    async (refresh = false) => {
      setCatalogHealthLoading(true);
      setCatalogHealthError(null);
      try {
        const response = await getAdminUpstreamCatalogHealth(token, refresh);
        setCatalogHealth(response);
        setCatalogHealthFallback(false);
        setRebindDrafts((prev) => {
          const next = { ...prev };
          for (const item of response.items || []) {
            const skuKey = String(item.sku_key);
            if (!next[skuKey]) {
              const suggested =
                item.suggested_product_id ||
                item.candidates?.[0]?.product_id ||
                item.canboso_product_id ||
                item.configured_product_id ||
                "";
              next[skuKey] = {
                productId: suggested,
                maxCostUsd: "",
              };
            }
          }
          return next;
        });
      } catch (caught) {
        if (caught instanceof ApiError && caught.status === 401) {
          onUnauthorized();
          return;
        }
        if (caught instanceof ApiError && (caught.status === 404 || caught.status === 405)) {
          const fallback = buildFallbackHealthFromOverview(overview.skus);
          setCatalogHealth(fallback);
          setCatalogHealthFallback(true);
          setCatalogHealthError(null);
        } else {
          setCatalogHealthError(
            caught instanceof ApiError ? caught.message : "同步上游 Canboso 商品健康巡检失败"
          );
        }
      } finally {
        setCatalogHealthLoading(false);
      }
    },
    [token, onUnauthorized, overview.skus]
  );

  useEffect(() => {
    void loadExclusiveSettings();
  }, [loadExclusiveSettings]);

  useEffect(() => {
    void loadCatalogHealth(false);
  }, [loadCatalogHealth]);

  useEffect(() => {
    const nextServerDrafts = buildDrafts(overview.skus);
    const prevServerDrafts = prevServerDraftsRef.current;
    const justSaved = new Set(justSavedSkusRef.current);
    justSavedSkusRef.current.clear();
    prevServerDraftsRef.current = nextServerDrafts;
    setDrafts((current) =>
      mergeSkuDraftsOnRefresh(current, prevServerDrafts, nextServerDrafts, justSaved)
    );
  }, [overview.skus]);

  const handleSaveSku = async (skuKey: SkuKey) => {
    if (savingAllSkus || savingSku !== null) return;
    const draft = drafts[skuKey];
    if (!draft) return;
    const parsed = parseMaxCostDraft(draft.maxCost);
    if (!parsed.ok) {
      pushToast(
        parsed.reason === "empty"
          ? "单笔最高进价不能为空（填 0 表示无上限）"
          : "单笔最高进价必须是大于等于 0 的数字（0 表示无上限）",
        "error"
      );
      return;
    }

    setSavingSku(skuKey);
    try {
      await updateAdminSku(token, skuKey, {
        max_cost_usd: parsed.value,
        goods_no: draft.goodsNo.trim() || null,
      });
      justSavedSkusRef.current.add(skuKey);
      await onUpdated();
      pushToast(`${getSkuShortLabel(skuKey)} 限价与 16688 编号已保存`, "success");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      pushToast(caught instanceof ApiError ? caught.message : "保存设置失败", "error");
    } finally {
      setSavingSku(null);
    }
  };

  const dirtySkus = useMemo(() => {
    return overview.skus.filter((sku) => {
      const draft = drafts[sku.sku_key];
      if (!draft) return false;
      return (
        draft.maxCost !== String(sku.max_cost_usd) ||
        draft.goodsNo.trim() !== (sku.goods_no || "").trim()
      );
    });
  }, [overview.skus, drafts]);

  const handleDiscardAllSkuDrafts = () => {
    const reset = buildDrafts(overview.skus);
    justSavedSkusRef.current.clear();
    prevServerDraftsRef.current = reset;
    setDrafts(reset);
    pushToast("已还原全部未保存的限价与编号修改", "info");
  };

  const handleSaveAllDirtySkus = async () => {
    if (dirtySkus.length === 0 || savingAllSkus || savingSku !== null) return;
    const parsedCosts = new Map<SkuKey, number>();
    for (const sku of dirtySkus) {
      const draft = drafts[sku.sku_key];
      const parsed = parseMaxCostDraft(draft?.maxCost ?? "");
      if (!parsed.ok) {
        pushToast(
          parsed.reason === "empty"
            ? `${getSkuShortLabel(sku.sku_key)} 单笔最高进价不能为空（填 0 表示无上限）`
            : `${getSkuShortLabel(sku.sku_key)} 单笔最高进价必须是大于等于 0 的数字`,
          "error"
        );
        return;
      }
      parsedCosts.set(sku.sku_key, parsed.value);
    }

    setSavingAllSkus(true);
    let savedCount = 0;
    try {
      for (const sku of dirtySkus) {
        const draft = drafts[sku.sku_key];
        await updateAdminSku(token, sku.sku_key, {
          max_cost_usd: parsedCosts.get(sku.sku_key)!,
          goods_no: draft.goodsNo.trim() || null,
        });
        justSavedSkusRef.current.add(sku.sku_key);
        savedCount += 1;
      }
      await onUpdated();
      pushToast(`已批量保存 ${savedCount} 个规格的限价与 16688 编号`, "success");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      if (savedCount > 0) {
        await onUpdated();
      }
      pushToast(
        caught instanceof ApiError
          ? `已保存 ${savedCount} 项，后续失败：${caught.message}`
          : "批量保存规格配置失败",
        "error"
      );
    } finally {
      setSavingAllSkus(false);
    }
  };

  const jumpToSection = (sectionId: string) => {
    setActiveAnchor(sectionId);
    if (typeof document !== "undefined") {
      const el = document.getElementById(sectionId);
      el?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  };

  const handleRebindSku = async (item: AdminUpstreamCatalogHealthItem) => {
    const skuKey = String(item.sku_key);
    const draft = rebindDrafts[skuKey] || {
      productId: item.suggested_product_id || "",
      maxCostUsd: "",
    };
    const productId = draft.productId.trim();
    if (!productId) {
      pushToast("请先选择或输入新的 Canboso 商品 ID", "error");
      return;
    }
    const parsedMaxCost = parseOptionalNonNegativeNumber(draft.maxCostUsd);
    if (parsedMaxCost === "invalid") {
      pushToast("最高进价必须是大于等于 0 的数字", "error");
      return;
    }

    setRebindingSku(skuKey);
    try {
      const res = await rebindAdminUpstreamSku(token, {
        sku_key: skuKey,
        canboso_product_id: productId,
        ...(parsedMaxCost !== null ? { max_cost_usd: parsedMaxCost } : {}),
      });
      pushToast(
        res.message || `${getSkuShortLabel(skuKey)} 已换绑至 Canboso ID ${productId}`,
        "success"
      );
      setExpandedRebindSku(null);
      await onUpdated();
      await loadCatalogHealth(true);
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      pushToast(caught instanceof ApiError ? caught.message : "换绑 Canboso 商品 ID 失败", "error");
    } finally {
      setRebindingSku(null);
    }
  };

  const handleSendTestEmail = async () => {
    setSendingEmail(true);
    setEmailResult(null);
    try {
      const response = await sendAdminTestEmail(token);
      setEmailResult(response.message);
      pushToast(response.ok ? "测试邮件已发送" : response.message, response.ok ? "success" : "error");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      const message = caught instanceof ApiError ? caught.message : "发送测试邮件失败";
      setEmailResult(message);
      pushToast(message, "error");
    } finally {
      setSendingEmail(false);
    }
  };

  const handleSaveExclusiveSettings = async (event: FormEvent) => {
    event.preventDefault();
    if (!exclusiveDraft) return;

    const standardMaxCost = parseOptionalNonNegativeNumber(exclusiveDraft.standardMaxCostUsd);
    const vipMaxCost = parseOptionalNonNegativeNumber(exclusiveDraft.vipMaxCostUsd);
    const vipProMaxCost = parseOptionalNonNegativeNumber(exclusiveDraft.vipProMaxCostUsd);
    if (
      standardMaxCost === "invalid" ||
      vipMaxCost === "invalid" ||
      vipProMaxCost === "invalid"
    ) {
      pushToast("各梯队限价上限必须为大于等于 0 的数字（留空沿用默认值）", "error");
      return;
    }

    const rawTimeout = exclusiveDraft.dotReplyTimeoutMinutes.trim();
    const parsedTimeout = Number(rawTimeout);
    if (!rawTimeout || !Number.isInteger(parsedTimeout) || parsedTimeout < 5 || parsedTimeout > 1440) {
      pushToast("Dot 回信超时阈值必须是 5 至 1440 之间的整数分钟", "error");
      return;
    }

    setSavingExclusive(true);
    setDotOpMessage(null);
    try {
      const updated = await updateAdminExclusiveSettings(token, {
        exclusive_admin_fulfillment_provider: exclusiveDraft.provider,
        exclusive_admin_tier_strategy: exclusiveDraft.tierStrategy,
        exclusive_admin_invite_email: exclusiveDraft.inviteEmail.trim(),
        exclusive_admin_standard_product_id: exclusiveDraft.standardProductId.trim() || null,
        exclusive_admin_standard_max_cost_usd: standardMaxCost,
        exclusive_admin_vip_product_id: exclusiveDraft.vipProductId.trim() || null,
        exclusive_admin_vip_max_cost_usd: vipMaxCost,
        exclusive_admin_vip_pro_product_id: exclusiveDraft.vipProProductId.trim() || null,
        exclusive_admin_vip_pro_max_cost_usd: vipProMaxCost,
        dot_trigger_email: exclusiveDraft.dotTriggerEmail.trim(),
        dot_reply_allowed_senders: exclusiveDraft.dotReplyAllowedSenders.trim(),
        dot_imap_enabled: exclusiveDraft.dotImapEnabled,
        dot_reply_timeout_minutes: parsedTimeout,
      });
      setExclusiveSettings(updated);
      setExclusiveDraft(buildExclusiveDraft(updated));
      await onUpdated();
      setDotOpMessage({
        tone: "success",
        text: "独享整组路由策略与梯队配置已保存并立即生效。",
      });
      pushToast("独享直连路由配置已保存并立即生效", "success");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      const message =
        caught instanceof ApiError ? caught.message : "保存独享路由与通道配置失败";
      setDotOpMessage({
        tone: "danger",
        text:
          caught instanceof ApiError && caught.errorCode === "DOT_CONFIG_INCOMPLETE"
            ? `保存被拦截（Dot 配置不完整）：${message}`
            : message,
      });
      pushToast(message, "error");
    } finally {
      setSavingExclusive(false);
    }
  };

  const handleSyncDotReplies = async () => {
    setSyncingDotReplies(true);
    setDotOpMessage(null);
    try {
      const result = await syncAdminDotReplies(token);
      const testMatchedCount =
        typeof result.test_matched === "number" ? result.test_matched : 0;
      const codesSuffix =
        result.updated_codes.length > 0
          ? `（更新兑换码：${result.updated_codes.join(", ")}）`
          : "";
      const errorSuffix =
        result.errors.length > 0 ? `；异常：${result.errors.join(" / ")}` : "";
      const summary = `收信完成：检查 ${result.checked} 封，匹配 ${result.matched} 封，测试回信命中 ${testMatchedCount} 封，更新 ${result.updated_codes.length} 笔，忽略 ${result.ignored} 封${codesSuffix}${errorSuffix}`;
      setDotOpMessage({
        tone: !result.ok || result.errors.length > 0 ? "warning" : "success",
        text: summary,
      });
      if (result.updated_codes.length > 0) {
        await onUpdated();
      }
      pushToast(
        result.ok
          ? `Dot 回信同步完成：匹配 ${result.matched} 封，更新 ${result.updated_codes.length} 笔订单`
          : summary,
        result.ok && result.errors.length === 0 ? "success" : "info"
      );
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      const message = caught instanceof ApiError ? caught.message : "收取 Dot 回信失败";
      setDotOpMessage({ tone: "danger", text: message });
      pushToast(message, "error");
    } finally {
      setSyncingDotReplies(false);
    }
  };

  const handleSendDotTestEmail = async () => {
    setSendingDotTestEmail(true);
    setDotOpMessage(null);
    try {
      const result = await sendAdminDotTestEmail(token);
      const summary = `Dot 联调测试邮件已发送至 ${result.recipient}（模式：${result.mode}${
        result.message_id ? `，Message-ID：${result.message_id}` : ""
      }）`;
      setDotOpMessage({ tone: result.ok ? "success" : "warning", text: summary });
      pushToast(result.ok ? summary : "Dot 测试邮件发送未确认成功", result.ok ? "success" : "error");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      const message = caught instanceof ApiError ? caught.message : "发送 Dot 联调测试邮件失败";
      setDotOpMessage({ tone: "danger", text: message });
      pushToast(message, "error");
    } finally {
      setSendingDotTestEmail(false);
    }
  };

  const savedExclusiveDraft = exclusiveSettings
    ? buildExclusiveDraft(exclusiveSettings)
    : null;
  const isExclusiveDirty = Boolean(
    exclusiveDraft &&
      savedExclusiveDraft &&
      (exclusiveDraft.provider !== savedExclusiveDraft.provider ||
        exclusiveDraft.tierStrategy !== savedExclusiveDraft.tierStrategy ||
        exclusiveDraft.inviteEmail.trim() !== savedExclusiveDraft.inviteEmail.trim() ||
        exclusiveDraft.standardProductId.trim() !== savedExclusiveDraft.standardProductId.trim() ||
        exclusiveDraft.standardMaxCostUsd.trim() !== savedExclusiveDraft.standardMaxCostUsd.trim() ||
        exclusiveDraft.vipProductId.trim() !== savedExclusiveDraft.vipProductId.trim() ||
        exclusiveDraft.vipMaxCostUsd.trim() !== savedExclusiveDraft.vipMaxCostUsd.trim() ||
        exclusiveDraft.vipProProductId.trim() !== savedExclusiveDraft.vipProProductId.trim() ||
        exclusiveDraft.vipProMaxCostUsd.trim() !== savedExclusiveDraft.vipProMaxCostUsd.trim() ||
        exclusiveDraft.dotTriggerEmail.trim() !== savedExclusiveDraft.dotTriggerEmail.trim() ||
        exclusiveDraft.dotReplyAllowedSenders.trim() !==
          savedExclusiveDraft.dotReplyAllowedSenders.trim() ||
        exclusiveDraft.dotImapEnabled !== savedExclusiveDraft.dotImapEnabled ||
        exclusiveDraft.dotReplyTimeoutMinutes.trim() !==
          savedExclusiveDraft.dotReplyTimeoutMinutes.trim())
  );

  const isDotProviderSelected = exclusiveDraft?.provider === "dot_email";
  const inviteEmailNorm = (exclusiveDraft?.inviteEmail || "").trim().toLowerCase();
  const dotTriggerEmailNorm = (exclusiveDraft?.dotTriggerEmail || "").trim().toLowerCase();
  const dotMissingInvite = Boolean(isDotProviderSelected && !inviteEmailNorm);
  const dotMissingTrigger = Boolean(isDotProviderSelected && !dotTriggerEmailNorm);
  const dotEmailsConflict = Boolean(
    isDotProviderSelected &&
      inviteEmailNorm &&
      dotTriggerEmailNorm &&
      inviteEmailNorm === dotTriggerEmailNorm
  );
  const dotSmtpUnconfigured = Boolean(
    isDotProviderSelected &&
      exclusiveSettings &&
      !exclusiveSettings.capabilities.smtp_configured
  );
  const dotValidationIssues: string[] = [];
  if (dotMissingInvite) dotValidationIssues.push("缺少「店铺邀请邮箱」");
  if (dotMissingTrigger) dotValidationIssues.push("缺少「Dot 触发派单邮箱」");
  if (dotEmailsConflict) dotValidationIssues.push("「Dot 触发派单邮箱」不能与「店铺邀请邮箱」相同");
  if (dotSmtpUnconfigured) {
    dotValidationIssues.push(
      "服务端 SMTP 发信未配置（非 dry_run 环境下开启 Dot 模式会被服务端拦截，请先在 .env 配置 SMTP）"
    );
  }

  const healthItems = catalogHealth?.items || [];
  const brokenHealthItems = useMemo(
    () => healthItems.filter(isHealthItemBroken),
    [healthItems]
  );
  const healthyHealthItems = useMemo(
    () => healthItems.filter((item) => !isHealthItemBroken(item)),
    [healthItems]
  );
  const visibleHealthItems = useMemo(() => {
    if (showHealthyCatalogRows || brokenHealthItems.length === 0) {
      return [...brokenHealthItems, ...healthyHealthItems];
    }
    return brokenHealthItems;
  }, [brokenHealthItems, healthyHealthItems, showHealthyCatalogRows]);

  const presentCategories = useMemo(() => {
    const set = new Set<SkuCategory>(overview.skus.map((sku) => getSkuCategory(sku.sku_key)));
    return SKU_CATEGORY_ORDER.filter((meta) => set.has(meta.category));
  }, [overview.skus]);

  const filteredSkus = useMemo(() => {
    const q = skuSearch.trim().toLowerCase();
    return overview.skus
      .filter((sku) => {
        if (skuCategory !== "all" && getSkuCategory(sku.sku_key) !== skuCategory) {
          return false;
        }
        if (!q) return true;
        const category = getSkuCategory(sku.sku_key);
        return (
          getSkuCategoryLabel(category).toLowerCase().includes(q) ||
          getSkuCategoryShortLabel(category).toLowerCase().includes(q) ||
          sku.sku_key.toLowerCase().includes(q) ||
          sku.title.toLowerCase().includes(q) ||
          getSkuShortLabel(sku.sku_key).toLowerCase().includes(q) ||
          (sku.canboso_product_id || "").toLowerCase().includes(q) ||
          (sku.goods_no || "").toLowerCase().includes(q)
        );
      })
      .sort((a, b) => {
        const aAbnormal = a.price_exceeded || !a.is_available ? 0 : 1;
        const bAbnormal = b.price_exceeded || !b.is_available ? 0 : 1;
        return aAbnormal !== bAbnormal ? aAbnormal - bAbnormal : compareSkuOrder(a.sku_key, b.sku_key);
      });
  }, [overview.skus, skuSearch, skuCategory]);

  const currentStrategyHint =
    TIER_STRATEGY_OPTIONS.find((opt) => opt.value === exclusiveDraft?.tierStrategy)?.hint || "";

  return (
    <div className="stack-lg">
      <header className="admin-header admin-header--minimal ops-page-header">
        <div>
          <h1 className="admin-title admin-page-title">系统设置与路由</h1>
          <p className="admin-sub admin-page-sub">
            集中管理独享整组 Canboso VIP 优先直连梯队、上游商品 ID 失联换绑，以及全部 {overview.skus.length} 个规格的进价上限与 16688 防串货编号。
          </p>
        </div>
        {dirtySkus.length > 0 && (
          <div className="ops-header-actions">
            <span className="badge badge-warning ops-tabular">
              待保存限价 {dirtySkus.length} 项
            </span>
            <button
              type="button"
              className={`btn btn-primary btn-sm ${savingAllSkus ? "is-loading" : ""}`}
              disabled={savingAllSkus || savingSku !== null}
              onClick={() => void handleSaveAllDirtySkus()}
            >
              {savingAllSkus ? "批量保存中..." : `保存全部修改 (${dirtySkus.length})`}
            </button>
          </div>
        )}
      </header>

      <nav className="ops-anchor-bar" aria-label="系统设置快速定位">
        <div className="ops-subtabs">
          {[
            { id: "settings-exclusive", label: "独享路由" },
            {
              id: "settings-upstream",
              label: "上游巡检",
              count: brokenHealthItems.length > 0 ? brokenHealthItems.length : undefined,
            },
            {
              id: "settings-pricing",
              label: "限价与编号",
              count: dirtySkus.length > 0 ? dirtySkus.length : overview.skus.length,
            },
            { id: "settings-email", label: "邮件测试" },
          ].map((item) => (
            <a
              key={item.id}
              href={`#${item.id}`}
              className={`ops-subtab ${activeAnchor === item.id ? "is-active" : ""}`}
              onClick={(event) => {
                event.preventDefault();
                jumpToSection(item.id);
              }}
            >
              <span>{item.label}</span>
              {item.count !== undefined && (
                <span className="ops-subtab-count">{item.count}</span>
              )}
            </a>
          ))}
        </div>
      </nav>

      <section id="settings-exclusive" className="ops-card ops-settings-section stack" aria-label="独享整组极速直连路由">
        <div className="row-between" style={{ gap: 12, flexWrap: "wrap" }}>
          <div className="row" style={{ gap: 10 }}>
            <CastoriceIcon name="zap" size={24} />
            <div>
              <h2 className="card-title">独享整组发货通道与档位设置（Canboso 优先）</h2>
              <p className="card-subtitle">
                默认通过 Canboso API 直连下单，缺货时按档位自动替补；保存后立刻对新单生效，不改动服务器 .env 密钥。
              </p>
            </div>
          </div>
          <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
            {exclusiveDraft && (
              <span
                className={`badge ${
                  exclusiveDraft.provider === "canboso" ? "badge-success" : "badge-warning"
                }`}
              >
                当前通道：{exclusiveDraft.provider === "canboso" ? "Canboso 极速直连" : "Dot 邮件（遗留）"}
              </span>
            )}
            {exclusiveSettings && exclusiveSettings.overrides.length > 0 && (
              <span className="badge badge-info">
                热更新覆盖 {exclusiveSettings.overrides.length} 项
              </span>
            )}
          </div>
        </div>

        {isExclusiveDirty && (
          <div className="callout callout-warning" role="status">
            <CastoriceIcon name="admin-alert" size={18} className="callout-icon" />
            <div>
              <strong>配置有未保存修改：</strong>
              请点击下方「保存路由与通道配置」使其立即生效。
            </div>
          </div>
        )}

        {dotOpMessage && (
          <div
            className={`callout ${
              dotOpMessage.tone === "success"
                ? "callout-success"
                : dotOpMessage.tone === "warning"
                ? "callout-warning"
                : "callout-danger"
            }`}
            role="status"
          >
            <CastoriceIcon
              name={dotOpMessage.tone === "success" ? "check" : "admin-alert"}
              size={18}
              className="callout-icon"
            />
            <div style={{ wordBreak: "break-word" }}>{dotOpMessage.text}</div>
          </div>
        )}

        {exclusiveLoading && !exclusiveSettings ? (
          <div className="inset-panel" style={{ fontSize: 13, color: "var(--ink-3)" }}>
            正在加载独享直连路由配置...
          </div>
        ) : exclusiveError && !exclusiveSettings ? (
          <div className="callout callout-danger" role="alert">
            <CastoriceIcon name="admin-alert" size={18} className="callout-icon" />
            <div className="row-between grow" style={{ gap: 10, flexWrap: "wrap" }}>
              <span>{exclusiveError}</span>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => void loadExclusiveSettings()}
              >
                重试加载
              </button>
            </div>
          </div>
        ) : exclusiveSettings && exclusiveDraft ? (
          <form onSubmit={(event) => void handleSaveExclusiveSettings(event)} className="stack">
            <div className="admin-dot-settings-grid">
              <div className="field-group">
                <label className="field-label" htmlFor="exclusive-provider-select">
                  <span>独享发货主通道</span>
                  <span className="field-hint">推荐保持 Canboso 极速直连，仅应急时切回遗留 Dot 邮件</span>
                </label>
                <select
                  id="exclusive-provider-select"
                  className="input"
                  value={exclusiveDraft.provider}
                  onChange={(event) => {
                    const nextProvider = event.target.value as ExclusiveFulfillmentProvider;
                    setExclusiveDraft((prev) =>
                      prev ? { ...prev, provider: nextProvider } : prev
                    );
                    if (nextProvider === "dot_email") {
                      setLegacyDotOpen(true);
                    }
                  }}
                >
                  <option value="canboso">Canboso 极速直连 API（推荐，默认）</option>
                  <option value="dot_email">Dot 邮件派单（遗留兼容，已降级）</option>
                </select>
              </div>

              <div className="field-group">
                <label className="field-label" htmlFor="exclusive-tier-strategy-select">
                  <span>Canboso 梯队优选策略</span>
                  <span className="field-hint">{currentStrategyHint}</span>
                </label>
                <select
                  id="exclusive-tier-strategy-select"
                  className="input"
                  value={exclusiveDraft.tierStrategy}
                  onChange={(event) =>
                    setExclusiveDraft((prev) =>
                      prev
                        ? {
                            ...prev,
                            tierStrategy: event.target.value as ExclusiveAdminTierStrategy,
                          }
                        : prev
                    )
                  }
                >
                  {TIER_STRATEGY_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="field-group">
                <label className="field-label" htmlFor="exclusive-invite-email-input">
                  <span>店铺邀请邮箱</span>
                  <span className="field-hint">展示给独享买家建家庭组时发送邀请的目标邮箱</span>
                </label>
                <input
                  id="exclusive-invite-email-input"
                  type="email"
                  className="input mono"
                  aria-invalid={dotMissingInvite || dotEmailsConflict}
                  placeholder="例如：family-invite@example.com"
                  value={exclusiveDraft.inviteEmail}
                  onChange={(event) =>
                    setExclusiveDraft((prev) =>
                      prev ? { ...prev, inviteEmail: event.target.value } : prev
                    )
                  }
                />
                {dotMissingInvite && (
                  <span className="field-error">Dot 模式下必须填写店铺邀请邮箱</span>
                )}
                {dotEmailsConflict && (
                  <span className="field-error">不能与 Dot 触发派单邮箱相同</span>
                )}
              </div>
            </div>

            <div className="settings-tier-grid" role="group" aria-label="Canboso 梯队商品 ID 与限价配置">
              <div className="settings-tier-box">
                <div className="settings-tier-head">
                  <strong>VIP 梯队（主推荐）</strong>
                  <span className="badge badge-info">vip</span>
                </div>
                <div className="field-group">
                  <label className="field-label" htmlFor="tier-vip-pid">
                    <span>Canboso Product ID</span>
                  </label>
                  <input
                    id="tier-vip-pid"
                    type="text"
                    className="input mono"
                    placeholder="留空沿用后端默认"
                    value={exclusiveDraft.vipProductId}
                    onChange={(event) =>
                      setExclusiveDraft((prev) =>
                        prev ? { ...prev, vipProductId: event.target.value } : prev
                      )
                    }
                  />
                </div>
                <div className="field-group">
                  <label className="field-label" htmlFor="tier-vip-cost">
                    <span>最高进价上限（USD）</span>
                  </label>
                  <input
                    id="tier-vip-cost"
                    type="number"
                    min="0"
                    step="0.01"
                    className="input mono"
                    placeholder="留空沿用默认，0=不限"
                    value={exclusiveDraft.vipMaxCostUsd}
                    onChange={(event) =>
                      setExclusiveDraft((prev) =>
                        prev ? { ...prev, vipMaxCostUsd: event.target.value } : prev
                      )
                    }
                  />
                </div>
              </div>

              <div className="settings-tier-box">
                <div className="settings-tier-head">
                  <strong>标准档（备用 / 性价比）</strong>
                  <span className="badge badge-neutral">standard</span>
                </div>
                <div className="field-group">
                  <label className="field-label" htmlFor="tier-std-pid">
                    <span>Canboso Product ID</span>
                  </label>
                  <input
                    id="tier-std-pid"
                    type="text"
                    className="input mono"
                    placeholder="留空沿用后端默认"
                    value={exclusiveDraft.standardProductId}
                    onChange={(event) =>
                      setExclusiveDraft((prev) =>
                        prev ? { ...prev, standardProductId: event.target.value } : prev
                      )
                    }
                  />
                </div>
                <div className="field-group">
                  <label className="field-label" htmlFor="tier-std-cost">
                    <span>最高进价上限（USD）</span>
                  </label>
                  <input
                    id="tier-std-cost"
                    type="number"
                    min="0"
                    step="0.01"
                    className="input mono"
                    placeholder="留空沿用默认，0=不限"
                    value={exclusiveDraft.standardMaxCostUsd}
                    onChange={(event) =>
                      setExclusiveDraft((prev) =>
                        prev ? { ...prev, standardMaxCostUsd: event.target.value } : prev
                      )
                    }
                  />
                </div>
              </div>

              <div className="settings-tier-box">
                <div className="settings-tier-head">
                  <strong>VIP Pro 梯队（高稳备选）</strong>
                  <span className="badge badge-success">vip_pro</span>
                </div>
                <div className="field-group">
                  <label className="field-label" htmlFor="tier-vippro-pid">
                    <span>Canboso Product ID</span>
                  </label>
                  <input
                    id="tier-vippro-pid"
                    type="text"
                    className="input mono"
                    placeholder="留空沿用后端默认"
                    value={exclusiveDraft.vipProProductId}
                    onChange={(event) =>
                      setExclusiveDraft((prev) =>
                        prev ? { ...prev, vipProProductId: event.target.value } : prev
                      )
                    }
                  />
                </div>
                <div className="field-group">
                  <label className="field-label" htmlFor="tier-vippro-cost">
                    <span>最高进价上限（USD）</span>
                  </label>
                  <input
                    id="tier-vippro-cost"
                    type="number"
                    min="0"
                    step="0.01"
                    className="input mono"
                    placeholder="留空沿用默认，0=不限"
                    value={exclusiveDraft.vipProMaxCostUsd}
                    onChange={(event) =>
                      setExclusiveDraft((prev) =>
                        prev ? { ...prev, vipProMaxCostUsd: event.target.value } : prev
                      )
                    }
                  />
                </div>
              </div>
            </div>

            <details
              className="settings-legacy-details"
              open={legacyDotOpen}
              onToggle={(event) => setLegacyDotOpen(event.currentTarget.open)}
            >
              <summary className="settings-legacy-summary">
                <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                  <strong>遗留兼容通道：Dot 邮件派单（已降级，不推荐）</strong>
                  <span className="badge badge-neutral">
                    {exclusiveSettings.capabilities.dot_ready ? "Dot 基础设施已配置" : "未启用/仅兼容历史单"}
                  </span>
                </div>
                <span className="settings-legacy-hint">展开查看 Dot 邮箱、白名单、IMAP 与联调工具</span>
              </summary>

              <div className="settings-legacy-body stack">
                <div className="automation-chip-grid">
                  {[
                    { label: "Dot 总就绪", ready: exclusiveSettings.capabilities.dot_ready },
                    { label: "SMTP 发信", ready: exclusiveSettings.capabilities.smtp_configured },
                    { label: "IMAP 自动收信", ready: exclusiveSettings.capabilities.imap_configured },
                    { label: "Webhook 回信", ready: exclusiveSettings.capabilities.webhook_configured },
                    { label: "外部查单 API", ready: exclusiveSettings.capabilities.status_api_configured },
                  ].map((cap) => (
                    <span
                      key={cap.label}
                      className={`automation-flag-chip ${cap.ready ? "is-on" : "is-off"}`}
                    >
                      <span className="automation-flag-dot" aria-hidden="true" />
                      <span>
                        {cap.label}：{cap.ready ? "已就绪" : "未配置"}
                      </span>
                    </span>
                  ))}
                </div>

                {isDotProviderSelected && dotValidationIssues.length > 0 && (
                  <div
                    className={`callout ${
                      dotMissingInvite || dotMissingTrigger || dotEmailsConflict
                        ? "callout-danger"
                        : "callout-warning"
                    }`}
                    role="alert"
                  >
                    <CastoriceIcon name="admin-alert" size={18} className="callout-icon" />
                    <div>
                      <strong>启用 Dot 自动派单前需先处理以下项：</strong>
                      <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                        {dotValidationIssues.map((issue) => (
                          <li key={issue}>{issue}</li>
                        ))}
                      </ul>
                    </div>
                  </div>
                )}

                <div className="admin-dot-settings-grid">
                  <div className="field-group">
                    <label className="field-label" htmlFor="dot-trigger-email-input">
                      <span>Dot 触发派单邮箱</span>
                      <span className="field-hint">发送 Dot 派单指令邮件的收件地址</span>
                    </label>
                    <input
                      id="dot-trigger-email-input"
                      type="email"
                      className="input mono"
                      aria-invalid={dotMissingTrigger || dotEmailsConflict}
                      placeholder="例如：dot-trigger@example.com"
                      value={exclusiveDraft.dotTriggerEmail}
                      onChange={(event) =>
                        setExclusiveDraft((prev) =>
                          prev ? { ...prev, dotTriggerEmail: event.target.value } : prev
                        )
                      }
                    />
                  </div>

                  <div className="field-group">
                    <label className="field-label" htmlFor="dot-reply-senders-input">
                      <span>允许的 Dot 回信发件人白名单</span>
                      <span className="field-hint">多个地址用英文逗号分隔</span>
                    </label>
                    <input
                      id="dot-reply-senders-input"
                      type="text"
                      className="input mono"
                      placeholder="例如：bot@example.com, reply@example.com"
                      value={exclusiveDraft.dotReplyAllowedSenders}
                      onChange={(event) =>
                        setExclusiveDraft((prev) =>
                          prev ? { ...prev, dotReplyAllowedSenders: event.target.value } : prev
                        )
                      }
                    />
                  </div>

                  <div className="field-group">
                    <label className="field-label" htmlFor="dot-timeout-minutes-input">
                      <span>Dot 回信超时提醒（分钟）</span>
                      <span className="field-hint">范围 5–1440 分钟，默认 20</span>
                    </label>
                    <input
                      id="dot-timeout-minutes-input"
                      type="number"
                      min={5}
                      max={1440}
                      step={1}
                      className="input"
                      value={exclusiveDraft.dotReplyTimeoutMinutes}
                      onChange={(event) =>
                        setExclusiveDraft((prev) =>
                          prev ? { ...prev, dotReplyTimeoutMinutes: event.target.value } : prev
                        )
                      }
                    />
                  </div>

                  <div className="field-group" style={{ justifyContent: "flex-end" }}>
                    <label
                      className={`check-card ${exclusiveDraft.dotImapEnabled ? "is-checked" : ""}`}
                    >
                      <input
                        type="checkbox"
                        checked={exclusiveDraft.dotImapEnabled}
                        onChange={(event) =>
                          setExclusiveDraft((prev) =>
                            prev ? { ...prev, dotImapEnabled: event.target.checked } : prev
                          )
                        }
                      />
                      <span className="check-card-body">
                        <strong>启用 IMAP 自动收 Dot 回信</strong>
                        <span>兼容存量 Dot 订单回执解析（需 .env 已配置 IMAP）。</span>
                      </span>
                    </label>
                  </div>
                </div>

                <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                  <GlassTooltip content={isExclusiveDirty ? "请先保存配置后再收信" : null}>
                    <button
                      type="button"
                      className={`btn btn-secondary btn-sm ${syncingDotReplies ? "is-loading" : ""}`}
                      disabled={syncingDotReplies || exclusiveLoading || isExclusiveDirty}
                      aria-busy={syncingDotReplies}
                      onClick={() => void handleSyncDotReplies()}
                    >
                      <CastoriceIcon name="refresh" size={15} spin={syncingDotReplies} />
                      <span>{syncingDotReplies ? "收信中..." : "立即收 Dot 回信（IMAP）"}</span>
                    </button>
                  </GlassTooltip>
                  <GlassTooltip content={isExclusiveDirty ? "请先保存配置后再发送" : null}>
                    <button
                      type="button"
                      className={`btn btn-secondary btn-sm ${sendingDotTestEmail ? "is-loading" : ""}`}
                      disabled={sendingDotTestEmail || exclusiveLoading || isExclusiveDirty}
                      aria-busy={sendingDotTestEmail}
                      onClick={() => void handleSendDotTestEmail()}
                    >
                      <CastoriceIcon
                        name={sendingDotTestEmail ? "refresh" : "mail"}
                        size={15}
                        spin={sendingDotTestEmail}
                      />
                      <span>{sendingDotTestEmail ? "发送中..." : "发送 Dot 联调测试邮件"}</span>
                    </button>
                  </GlassTooltip>
                </div>
              </div>
            </details>

            <div className="row-between" style={{ gap: 10, flexWrap: "wrap" }}>
              <span style={{ fontSize: 12.5, color: "var(--ink-3)" }}>
                保存后仅写入运行期配置，不改动服务器 .env 里的密钥。
              </span>
              <button
                type="submit"
                className={`btn btn-primary ${savingExclusive ? "is-loading" : ""}`}
                disabled={savingExclusive}
                aria-busy={savingExclusive}
              >
                <CastoriceIcon name={savingExclusive ? "refresh" : "check"} size={16} spin={savingExclusive} />
                <span>{savingExclusive ? "保存中..." : "保存路由与通道配置"}</span>
              </button>
            </div>
          </form>
        ) : null}
      </section>

      <section id="settings-upstream" className="ops-card ops-settings-section stack" aria-label="上游 Canboso 商品 ID 健康巡检">
        <div className="row-between" style={{ gap: 12, flexWrap: "wrap" }}>
          <div className="row" style={{ gap: 10 }}>
            <CastoriceIcon name="chibi-shield" size={32} />
            <div>
              <h2 className="card-title">上游 Canboso 商品 ID 健康巡检 &amp; 一键换绑</h2>
              <p className="card-subtitle">
                检测上游商品下架、换 ID、缺货或超价异常，支持直接从上游实时目录选取新 ID 一键换绑，无需手改配置。
              </p>
            </div>
          </div>
          <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
            <button
              type="button"
              className={`btn btn-secondary btn-sm ${catalogHealthLoading ? "is-loading" : ""}`}
              disabled={catalogHealthLoading}
              onClick={() => void loadCatalogHealth(false)}
            >
              <CastoriceIcon name="refresh" size={15} spin={catalogHealthLoading} />
              <span>刷新巡检</span>
            </button>
            <button
              type="button"
              className={`btn btn-primary btn-sm ${catalogHealthLoading ? "is-loading" : ""}`}
              disabled={catalogHealthLoading}
              onClick={() => void loadCatalogHealth(true)}
            >
              <CastoriceIcon name="zap" size={15} />
              <span>立刻刷新上游商品列表</span>
            </button>
          </div>
        </div>

        {!catalogHealthError && !catalogHealthLoading && catalogHealth?.ldxp_ultra_listing && (
          <LdxpUltraSummary listing={catalogHealth.ldxp_ultra_listing} />
        )}
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          <span className="badge badge-neutral">总规格 {healthItems.length}</span>
          <span className="badge badge-success">
            健康 {catalogHealth?.healthy_count ?? healthyHealthItems.length}
          </span>
          <span
            className={`badge ${brokenHealthItems.length > 0 ? "badge-danger" : "badge-success"}`}
          >
            待处理 {catalogHealth?.broken_count ?? brokenHealthItems.length}
          </span>
          {catalogHealth?.checked_at && (
            <span style={{ fontSize: 12, color: "var(--ink-3)" }}>
              巡检时间：{formatDateTime(catalogHealth.checked_at)}
            </span>
          )}
          {catalogHealthFallback && (
            <span className="badge badge-info">
              总览快照模式（等待上游巡检接口上线后自动展示候选推荐）
            </span>
          )}
        </div>

        {catalogHealthError && (
          <div className="callout callout-warning" role="alert">
            <CastoriceIcon name="admin-alert" size={18} className="callout-icon" />
            <div>{catalogHealthError}</div>
          </div>
        )}

        {catalogHealthLoading && healthItems.length === 0 ? (
          <div className="inset-panel" style={{ fontSize: 13, color: "var(--ink-3)" }}>
            正在巡检 Canboso 上游商品绑定状态...
          </div>
        ) : visibleHealthItems.length === 0 ? (
          <div className="inset-panel" style={{ fontSize: 13, color: "var(--ink-3)" }}>
            暂无上游巡检记录。
          </div>
        ) : (
          <div className="settings-health-list">
            {visibleHealthItems.map((item) => {
              const skuKey = String(item.sku_key);
              const broken = isHealthItemBroken(item);
              const statusBadge = getHealthStatusBadge(item);
              const currentPid = item.canboso_product_id || item.configured_product_id || "未绑定";
              const candidates: AdminUpstreamCandidateItem[] =
                item.candidates && item.candidates.length > 0
                  ? item.candidates
                  : catalogHealth?.catalog_items || [];
              const isEditing = broken || expandedRebindSku === skuKey;
              const rDraft = rebindDrafts[skuKey] || {
                productId: item.suggested_product_id || candidates[0]?.product_id || "",
                maxCostUsd: "",
              };
              const busy = rebindingSku === skuKey;

              return (
                <div
                  key={skuKey}
                  className={`settings-health-row ${broken ? "is-broken" : ""}`}
                >
                  <div className="settings-health-main">
                    <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                      <span className={`badge ${statusBadge.className}`}>{statusBadge.label}</span>
                      <strong>{item.sku_title || item.title || getSkuShortLabel(skuKey)}</strong>
                      <span className="mono" style={{ fontSize: 12, color: "var(--ink-3)" }}>
                        {skuKey}
                      </span>
                    </div>
                    <div className="settings-health-meta">
                      <span>
                        当前 ID：<code className="mono">{currentPid}</code>
                      </span>
                      {item.upstream_name && <span>上游名：{item.upstream_name}</span>}
                      <span>现价：{formatUsd(item.current_price_usd)}</span>
                      {item.available !== null && item.available !== undefined && (
                        <span>上游库存：{item.available}</span>
                      )}
                      {item.error && <span className="settings-health-err">{item.error}</span>}
                    </div>
                  </div>

                  {!isEditing ? (
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() => setExpandedRebindSku(skuKey)}
                    >
                      手动换绑
                    </button>
                  ) : (
                    <div className="settings-rebind-controls">
                      {candidates.length > 0 && (
                        <select
                          aria-label={`选择 ${skuKey} 候选 Canboso ID`}
                          className="input settings-rebind-select"
                          value={
                            candidates.some((c) => c.product_id === rDraft.productId)
                              ? rDraft.productId
                              : ""
                          }
                          onChange={(event) => {
                            const nextVal = event.target.value;
                            if (!nextVal) return;
                            setRebindDrafts((prev) => ({
                              ...prev,
                              [skuKey]: { ...rDraft, productId: nextVal },
                            }));
                          }}
                        >
                          <option value="">-- 从上游候选选择 --</option>
                          {candidates.slice(0, 120).map((cand) => (
                            <option key={cand.product_id} value={cand.product_id}>
                              {cand.product_id} · {cand.name || cand.title || "未命名"}
                              {cand.price_usd != null ? ` · ${formatUsd(cand.price_usd)}` : ""}
                              {cand.available != null ? ` · 余 ${cand.available}` : ""}
                            </option>
                          ))}
                        </select>
                      )}
                      <input
                        type="text"
                        aria-label={`${skuKey} 新 Canboso Product ID`}
                        className="input mono settings-rebind-pid"
                        placeholder="输入新 Product ID"
                        value={rDraft.productId}
                        onChange={(event) =>
                          setRebindDrafts((prev) => ({
                            ...prev,
                            [skuKey]: { ...rDraft, productId: event.target.value },
                          }))
                        }
                      />
                      <input
                        type="number"
                        min="0"
                        step="0.01"
                        aria-label={`${skuKey} 可选新限价 USD`}
                        className="input mono settings-rebind-cost"
                        placeholder="新限价 USD(可选)"
                        value={rDraft.maxCostUsd}
                        onChange={(event) =>
                          setRebindDrafts((prev) => ({
                            ...prev,
                            [skuKey]: { ...rDraft, maxCostUsd: event.target.value },
                          }))
                        }
                      />
                      <button
                        type="button"
                        className={`btn btn-primary btn-sm ${busy ? "is-loading" : ""}`}
                        disabled={busy || !rDraft.productId.trim()}
                        onClick={() => void handleRebindSku(item)}
                      >
                        <CastoriceIcon name={busy ? "refresh" : "check"} size={14} spin={busy} />
                        <span>{busy ? "换绑中..." : "一键换绑"}</span>
                      </button>
                      {!broken && (
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          onClick={() => setExpandedRebindSku(null)}
                        >
                          收起
                        </button>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {brokenHealthItems.length > 0 && healthyHealthItems.length > 0 && (
          <div className="exec-sku-collapse-bar">
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => setShowHealthyCatalogRows((prev) => !prev)}
            >
              {showHealthyCatalogRows
                ? "仅看异常项"
                : `展开其余 ${healthyHealthItems.length} 个健康规格（支持手动换绑）`}
            </button>
          </div>
        )}
      </section>

      <section id="settings-pricing" className="ops-card ops-settings-section stack" aria-label="全品类规格进价上限与 16688 编号设置">
        <div className="ops-section-head">
          <div className="row" style={{ gap: 10 }}>
            <CastoriceIcon name="admin-settings" size={20} />
            <div>
              <h2 className="ops-section-title">全品类进价上限与 16688 防串货编号</h2>
              <p className="ops-section-sub">
                单笔最高进价填 0 表示不设限；大于 0 时上游涨价超过上限会自动熔断停单，异常规格已自动置顶。
              </p>
            </div>
          </div>
          <div className="ops-section-meta">
            <input
              type="search"
              className="input exec-sku-search"
              placeholder="搜索规格名 / sku_key / 编号…"
              value={skuSearch}
              onChange={(event) => setSkuSearch(event.target.value)}
              aria-label="搜索规格"
            />
            {dirtySkus.length > 0 && (
              <button
                type="button"
                className={`btn btn-primary btn-sm ${savingAllSkus ? "is-loading" : ""}`}
                disabled={savingAllSkus || savingSku !== null}
                onClick={() => void handleSaveAllDirtySkus()}
              >
                <span>{savingAllSkus ? "保存中..." : `保存全部修改 (${dirtySkus.length})`}</span>
              </button>
            )}
          </div>
        </div>

        <div className="ops-subtabs" role="tablist" aria-label="按品牌分类筛选规格">
          <button
            type="button"
            role="tab"
            aria-selected={skuCategory === "all"}
            className={`ops-subtab ${skuCategory === "all" ? "is-active" : ""}`}
            onClick={() => setSkuCategory("all")}
          >
            <span>全部</span>
            <span className="ops-subtab-count">{overview.skus.length}</span>
          </button>
          {presentCategories.map((cat) => {
            const count = overview.skus.filter((s) => getSkuCategory(s.sku_key) === cat.category).length;
            return (
              <button
                key={cat.category}
                type="button"
                role="tab"
                aria-selected={skuCategory === cat.category}
                className={`ops-subtab ${skuCategory === cat.category ? "is-active" : ""}`}
                onClick={() => setSkuCategory(cat.category)}
              >
                <span>{cat.shortLabel}</span>
                <span className="ops-subtab-count">{count}</span>
              </button>
            );
          })}
        </div>

        <div className="ops-table-wrap">
          <table className="ops-table settings-sku-table">
            <thead>
              <tr>
                <th>规格与发货模式</th>
                <th>Canboso ID / 现价</th>
                <th className="ops-col-num">单笔最高进价 (USD)</th>
                <th>16688 商品编号</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {filteredSkus.length === 0 ? (
                <tr>
                  <td colSpan={5} className="ops-table-empty">
                    没有匹配当前筛选条件的规格。
                  </td>
                </tr>
              ) : (
                filteredSkus.map((sku) => {
                  const draft = drafts[sku.sku_key] || {
                    maxCost: String(sku.max_cost_usd),
                    goodsNo: sku.goods_no || "",
                  };
                  const saving = savingSku === sku.sku_key;
                  const isExclusive = isExclusiveUltraSku(sku.sku_key);
                  const adminMeta = getAdminSkuMeta(
                    sku.sku_key,
                    sku.product_type,
                    sku.fulfillment_flow
                  );
                  const isDirty =
                    draft.maxCost !== String(sku.max_cost_usd) ||
                    draft.goodsNo.trim() !== (sku.goods_no || "").trim();

                  return (
                    <tr
                      key={sku.sku_key}
                      className={[
                        sku.price_exceeded || !sku.is_available ? "settings-sku-row--warn" : "",
                        isDirty ? "is-dirty" : "",
                      ]
                        .filter(Boolean)
                        .join(" ")}
                    >
                      <td>
                        <div className="exec-sku-cell-name">
                          {isDirty && <span className="ops-dirty-dot" title="有未保存修改" />}
                          <span
                            className={`sku-tag ${
                              isExclusive ? "sku-tag-exclusive" : "sku-tag-shared"
                            }`}
                          >
                            {getSkuShortLabel(sku.sku_key)}
                          </span>
                          {(() => {
                            const spec = getSkuSpecSummary(sku.sku_key, sku.title);
                            return spec ? (
                              <span style={{ fontSize: 12, color: "var(--ink-3)" }}>{spec}</span>
                            ) : null;
                          })()}
                        </div>
                        <div className="exec-sku-mode">
                          {getSkuCategoryShortLabel(getSkuCategory(sku.sku_key))} ·{" "}
                          {adminMeta.adminDeliveryModeTitle} ·{" "}
                          <span className="mono">{sku.sku_key}</span>
                        </div>
                      </td>
                      <td>
                        <div className="mono" style={{ fontSize: 12.5 }}>
                          {sku.canboso_product_id || "未配置"}
                        </div>
                        <span
                          className={`badge ${
                            sku.price_exceeded
                              ? "badge-danger"
                              : !sku.is_available
                              ? "badge-warning"
                              : "badge-success"
                          }`}
                          style={{ marginTop: 4 }}
                        >
                          {sku.price_exceeded
                            ? `超价 ${formatUsd(sku.current_price_usd)}`
                            : !sku.is_available
                            ? `缺货 ${formatUsd(sku.current_price_usd)}`
                            : `现价 ${formatUsd(sku.current_price_usd)}`}
                        </span>
                      </td>
                      <td className="ops-col-num">
                        <input
                          type="number"
                          step="0.01"
                          min="0"
                          aria-label={`${sku.title} 单笔最高进价 USD`}
                          className="input mono settings-table-input settings-table-input--num ops-num-input"
                          value={draft.maxCost}
                          onChange={(event) =>
                            setDrafts((prev) => ({
                              ...prev,
                              [sku.sku_key]: { ...prev[sku.sku_key], maxCost: event.target.value },
                            }))
                          }
                          onKeyDown={(event) => {
                            if (event.key === "Enter") {
                              event.preventDefault();
                              if (saving || savingAllSkus || savingSku !== null) return;
                              void handleSaveSku(sku.sku_key);
                            }
                          }}
                        />
                      </td>
                      <td>
                        <input
                          type="text"
                          aria-label={`${sku.title} 16688 商品编号`}
                          className="input mono settings-table-input"
                          placeholder="可选，如 G16688-01"
                          value={draft.goodsNo}
                          onChange={(event) =>
                            setDrafts((prev) => ({
                              ...prev,
                              [sku.sku_key]: { ...prev[sku.sku_key], goodsNo: event.target.value },
                            }))
                          }
                          onKeyDown={(event) => {
                            if (event.key === "Enter") {
                              event.preventDefault();
                              if (saving || savingAllSkus || savingSku !== null) return;
                              void handleSaveSku(sku.sku_key);
                            }
                          }}
                        />
                      </td>
                      <td>
                        <button
                          type="button"
                          className={`btn btn-sm ${
                            isDirty ? "btn-primary" : "btn-secondary"
                          } ${saving ? "is-loading" : ""}`}
                          disabled={saving || savingAllSkus}
                          aria-busy={saving}
                          onClick={() => void handleSaveSku(sku.sku_key)}
                        >
                          <CastoriceIcon
                            name={saving ? "refresh" : "check"}
                            size={14}
                            spin={saving}
                          />
                          <span>{saving ? "保存中" : isDirty ? "保存修改" : "保存"}</span>
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {dirtySkus.length > 0 && (
          <div className="ops-sticky-bar" role="status" aria-live="polite">
            <div className="ops-sticky-bar-copy">
              <span className="ops-sticky-bar-pill">已修改 {dirtySkus.length} 项</span>
              <span>规格进价上限或 16688 编号有未保存更改</span>
            </div>
            <div className="ops-sticky-bar-actions">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={savingAllSkus || savingSku !== null}
                onClick={handleDiscardAllSkuDrafts}
              >
                放弃修改
              </button>
              <button
                type="button"
                className={`btn btn-primary btn-sm ${savingAllSkus ? "is-loading" : ""}`}
                disabled={savingAllSkus || savingSku !== null}
                aria-busy={savingAllSkus}
                onClick={() => void handleSaveAllDirtySkus()}
              >
                <span>{savingAllSkus ? "批量保存中..." : `保存全部修改 (${dirtySkus.length})`}</span>
              </button>
            </div>
          </div>
        )}
      </section>

      <section id="settings-email" className="ops-card ops-settings-section stack" aria-label="异常提醒邮件测试">
        <div className="row-between" style={{ gap: 12, flexWrap: "wrap" }}>
          <div className="row" style={{ gap: 10 }}>
            <CastoriceIcon name="chibi-mail" size={32} />
            <div>
              <h2 className="ops-section-title">商家邮件通知测试</h2>
              <p className="ops-section-sub">
                只在余额偏低、超价停单、上游出错、超 24 小时未完成交付，或者独享买家提交保修时发邮件提醒，平常不打扰。
              </p>
            </div>
          </div>
          <button
            type="button"
            className={`btn btn-secondary ${sendingEmail ? "is-loading" : ""}`}
            disabled={sendingEmail}
            aria-busy={sendingEmail}
            onClick={() => void handleSendTestEmail()}
          >
            <CastoriceIcon name={sendingEmail ? "refresh" : "mail"} size={17} spin={sendingEmail} />
            <span>发送测试邮件</span>
          </button>
        </div>

        {emailResult && (
          <div className="callout callout-success" role="status">
            <CastoriceIcon name="check" size={19} className="callout-icon" />
            <div>{emailResult}</div>
          </div>
        )}
      </section>
    </div>
  );
}
