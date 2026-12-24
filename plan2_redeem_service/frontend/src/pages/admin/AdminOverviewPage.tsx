import type { Format } from "@number-flow/react";
import {
  createColumnHelper,
  createSortedRowModel,
  rowSortingFeature,
  sortFn_alphanumeric,
  sortFn_basic,
  tableFeatures,
  useTable,
  type SortingState,
} from "@tanstack/react-table";
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  ArrowDown,
  ArrowRight,
  ArrowUp,
  ArrowUpDown,
  RefreshCw,
  Search,
  Server,
  ShieldAlert,
  SlidersHorizontal,
  Wallet,
} from "lucide-react";
import { useMemo, useState } from "react";
import { ApiError, retryAdminCode } from "../../api/adminClient";
import { CastoriceIcon } from "../../components/CastoriceIcon";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { GlassTooltip } from "../../components/GlassTooltip";
import { RollingNumber, RollingNumberGroup } from "../../components/RollingNumber";
import { useToast } from "../../components/ToastProvider";
import type {
  AdminOrderStatusFilter,
  AdminOverviewResponse,
  AdminQuickFilter,
  AdminSkuStatus,
  AdminUrgentOrderItem,
} from "../../types/api";
import {
  SKU_CATEGORY_ORDER,
  compareSkuOrder,
  formatDateTime,
  formatElapsedMinutes,
  formatUsd,
  getChannelLabel,
  getSkuCategory,
  getSkuCategoryLabel,
  getSkuCategoryShortLabel,
  getSkuShortLabel,
  isExclusiveUltraSku,
} from "../../utils/format";
import { getErrorCodeShortLabel, getRawStatusLabel } from "../../utils/adminFormat";
import { getAdminSkuMeta } from "../../utils/adminSkuMeta";
import type { SkuCategory } from "../../utils/skuProfiles";

export interface AdminOrdersJumpTarget {
  status?: AdminOrderStatusFilter | "";
  quick_filter?: AdminQuickFilter | "";
  sku_key?: string;
  error_code?: string;
  q?: string;
}

interface AdminOverviewPageProps {
  token: string;
  overview: AdminOverviewResponse;
  onRefreshUpstream: () => Promise<void>;
  onJumpToOrders: (target?: AdminOrdersJumpTarget | AdminOrderStatusFilter | "") => void;
  onJumpToSettings: () => void;
  onSelectCode: (code: string) => void;
  onUnauthorized: () => void;
  onMutated: () => void;
}

function getSlaTone(elapsedMinutes: number | null | undefined): "ok" | "warn" | "danger" {
  if (elapsedMinutes === null || elapsedMinutes === undefined) return "ok";
  if (elapsedMinutes >= 120) return "danger";
  if (elapsedMinutes >= 30) return "warn";
  return "ok";
}

function isSkuAbnormal(sku: AdminSkuStatus): boolean {
  const isNearPriceCap =
    !sku.price_exceeded &&
    sku.current_price_usd !== null &&
    sku.max_cost_usd > 0 &&
    sku.current_price_usd >= sku.max_cost_usd * 0.85;
  const isLowStock =
    sku.is_available && sku.available !== null && sku.available > 0 && sku.available <= 10;
  return Boolean(sku.price_exceeded || !sku.is_available || sku.available == null || sku.available === 0 || isLowStock || isNearPriceCap);
}

const USD_FORMAT: Format = {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
  useGrouping: false,
};

const YUAN_FORMAT: Format = {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
  useGrouping: false,
};

const INT_FORMAT: Format = {
  maximumFractionDigits: 0,
  useGrouping: false,
};

const RATE_FORMAT: Format = {
  minimumFractionDigits: 0,
  maximumFractionDigits: 1,
  useGrouping: false,
};

const skuTableFeatures = tableFeatures({
  rowSortingFeature,
  sortedRowModel: createSortedRowModel(),
  sortFns: {
    alphanumeric: sortFn_alphanumeric,
    basic: sortFn_basic,
  },
});

const skuColumnHelper = createColumnHelper<typeof skuTableFeatures, AdminSkuStatus>();

function getSkuHealthSeverity(sku: AdminSkuStatus): number {
  if (sku.price_exceeded) return 5;
  if (!sku.is_available || sku.available === 0) return 4;
  if (sku.available == null) return 3;
  const isNearPriceCap =
    sku.current_price_usd !== null &&
    sku.max_cost_usd > 0 &&
    sku.current_price_usd >= sku.max_cost_usd * 0.85;
  const isLowStock = sku.available > 0 && sku.available <= 10;
  if (isNearPriceCap && isLowStock) return 2.5;
  if (isNearPriceCap || isLowStock) return 2;
  return 1;
}

function getSkuTotalInStock(sku: AdminSkuStatus): number {
  const counts = [
    sku.in_stock_codes_taobao,
    sku.in_stock_codes_16688,
    sku.in_stock_codes_ldxp,
    sku.in_stock_codes_agent,
  ];
  if (counts.every((count) => count === null || count === undefined)) {
    return -1;
  }
  return counts.reduce<number>((sum, count) => sum + (count ?? 0), 0);
}

export function AdminOverviewPage({
  token,
  overview,
  onRefreshUpstream,
  onJumpToOrders,
  onJumpToSettings,
  onSelectCode,
  onUnauthorized,
  onMutated,
}: AdminOverviewPageProps) {
  const { pushToast } = useToast();
  const [refreshing, setRefreshing] = useState(false);
  const [actingKey, setActingKey] = useState<string | null>(null);
  const [skuSearch, setSkuSearch] = useState("");
  const [skuCategory, setSkuCategory] = useState<"all" | SkuCategory>("all");
  const [showHealthySkus, setShowHealthySkus] = useState(false);
  const [onlyAbnormalSkus, setOnlyAbnormalSkus] = useState(false);
  const [skuSorting, setSkuSorting] = useState<SortingState>([]);
  const [canbosoConfirmItem, setCanbosoConfirmItem] = useState<AdminUrgentOrderItem | null>(null);
  const [canbosoConfirmError, setCanbosoConfirmError] = useState<string | null>(null);

  const handleRefresh = async () => {
    setRefreshing(true);
    try {
      await onRefreshUpstream();
    } finally {
      setRefreshing(false);
    }
  };

  const handleUrgentRetry = async (item: AdminUrgentOrderItem, switchToCanboso: boolean) => {
    const key = `${item.code}:${switchToCanboso ? "canboso" : "retry"}`;
    setActingKey(key);
    if (switchToCanboso) {
      setCanbosoConfirmError(null);
    }
    try {
      await retryAdminCode(
        token,
        item.code,
        switchToCanboso
          ? {
              force_provider: "canboso",
              force_new_order: true,
              note: "总览队列一键转 Canboso 极速直连（按 VIP 优先策略自动路由）",
            }
          : { note: "总览队列快捷重试" }
      );
      pushToast(
        switchToCanboso
          ? `已将 ${item.code} 切至 Canboso 极速直连重下`
          : `已重新给 ${item.code} 发起发货`,
        "success"
      );
      if (switchToCanboso) {
        setCanbosoConfirmItem(null);
        setCanbosoConfirmError(null);
      }
      onMutated();
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      const errorMessage =
        caught instanceof ApiError
          ? caught.message
          : switchToCanboso
          ? "切换 Canboso 极速直连失败，请打开抽屉查看详情"
          : "触发重试失败，请打开抽屉查看详情";
      if (switchToCanboso) {
        setCanbosoConfirmError(errorMessage);
      }
      pushToast(errorMessage, "error");
    } finally {
      setActingKey(null);
    }
  };

  const { canboso, counts, skus } = overview;
  const todayPurchases = canboso.today_purchases;
  const finance = overview.finance_summary;
  const sla = overview.sla_metrics;
  const poller = overview.poller_health;
  const upstreamSummary = overview.upstream_health_summary;
  const urgentOrders = (overview.urgent_orders ?? []).slice(0, 8);
  const errorTop = (overview.error_top ?? []).slice(0, 5);
  const manualAttentionCount =
    counts.manual_attention ??
    counts.needs_manual_review +
      counts.delivered_pending_warranty +
      (counts.pending_warranty_ack ?? 0);
  const overdue24hCount = sla?.overdue_24h_count ?? counts.overdue_24h ?? 0;
  const dotTimeoutCount = sla?.dot_timeout_count ?? 0;
  const stuckPurchasingCount = sla?.stuck_purchasing_count ?? 0;
  const degradedMessage = overview.canboso_error || canboso.error || null;
  const isDegraded = Boolean(overview.canboso_degraded || degradedMessage);

  const abnormalSkusAll = useMemo(() => skus.filter(isSkuAbnormal), [skus]);
  const brokenSkuCount =
    upstreamSummary?.broken_skus ??
    skus.filter((sku) => !sku.is_available || sku.price_exceeded).length;

  const presentCategories = useMemo(() => {
    const set = new Set<SkuCategory>(skus.map((sku) => getSkuCategory(sku.sku_key)));
    return SKU_CATEGORY_ORDER.filter((meta) => set.has(meta.category));
  }, [skus]);

  const filteredSkus = useMemo(() => {
    const q = skuSearch.trim().toLowerCase();
    return skus
      .filter((sku) => {
        if (skuCategory !== "all" && getSkuCategory(sku.sku_key) !== skuCategory) {
          return false;
        }
        if (onlyAbnormalSkus && !isSkuAbnormal(sku)) {
          return false;
        }
        if (!q) return true;
        const category = getSkuCategory(sku.sku_key);
        return (
          (category === "google_ultra" && "家庭组".includes(q)) ||
          getSkuCategoryLabel(category).toLowerCase().includes(q) ||
          getSkuCategoryShortLabel(category).toLowerCase().includes(q) ||
          sku.sku_key.toLowerCase().includes(q) ||
          sku.title.toLowerCase().includes(q) ||
          getSkuShortLabel(sku.sku_key).toLowerCase().includes(q) ||
          (sku.goods_no || "").toLowerCase().includes(q)
        );
      })
      .sort((a, b) => {
        const abnormalDiff = Number(isSkuAbnormal(b)) - Number(isSkuAbnormal(a));
        return abnormalDiff !== 0 ? abnormalDiff : compareSkuOrder(a.sku_key, b.sku_key);
      });
  }, [skus, skuCategory, skuSearch, onlyAbnormalSkus]);

  const filteredAbnormalSkus = useMemo(
    () => filteredSkus.filter(isSkuAbnormal),
    [filteredSkus]
  );
  const filteredHealthySkus = useMemo(
    () => filteredSkus.filter((sku) => !isSkuAbnormal(sku)),
    [filteredSkus]
  );
  const isSearchingOrFiltered = Boolean(
    skuSearch.trim() || skuCategory !== "all" || onlyAbnormalSkus
  );
  const visibleHealthySkus =
    isSearchingOrFiltered || showHealthySkus || filteredAbnormalSkus.length === 0
      ? filteredHealthySkus
      : [];

  const visibleSkus = useMemo(
    () => [...filteredAbnormalSkus, ...visibleHealthySkus],
    [filteredAbnormalSkus, visibleHealthySkus]
  );

  const skuColumns = useMemo(
    () =>
      skuColumnHelper.columns([
      skuColumnHelper.accessor((sku) => getSkuShortLabel(sku.sku_key), {
        id: "sku_name",
        header: "规格与交付模式",
        sortFn: "alphanumeric",
        cell: ({ row }) => {
          const sku = row.original;
          const isExclusive = isExclusiveUltraSku(sku.sku_key);
          const deliveryModeTitle = getAdminSkuMeta(
            sku.sku_key,
            sku.product_type,
            sku.fulfillment_flow
          ).adminDeliveryModeTitle;
          return (
            <div className="exec-sku-cell-name">
              <span
                className={`sku-tag ${
                  isExclusive ? "sku-tag-exclusive" : "sku-tag-shared"
                }`}
              >
                {getSkuShortLabel(sku.sku_key)}
              </span>
              <span className="exec-sku-mode">
                {getSkuCategoryShortLabel(getSkuCategory(sku.sku_key))} · {deliveryModeTitle}
              </span>
            </div>
          );
        },
      }),
      skuColumnHelper.accessor((sku) => getSkuHealthSeverity(sku), {
        id: "health",
        header: "健康状态",
        sortFn: "basic",
        sortDescFirst: true,
        cell: ({ row }) => {
          const sku = row.original;
          const isNearPriceCap = Boolean(
            !sku.price_exceeded &&
              sku.current_price_usd !== null &&
              sku.max_cost_usd > 0 &&
              sku.current_price_usd >= sku.max_cost_usd * 0.85
          );
          const isLowStock = Boolean(
            sku.is_available &&
              sku.available !== null &&
              sku.available > 0 &&
              sku.available <= 10
          );
          return (
            <div className="ops-status-badges">
              {sku.price_exceeded && <span className="badge badge-danger">超价停单</span>}
              {(!sku.is_available || sku.available === 0) && (
                <span className="badge badge-warning">
                  {sku.available === 0 ? "上游无货" : "上游不可用"}
                </span>
              )}
              {sku.is_available && sku.available == null && (
                <span className="badge badge-neutral">余量待核实</span>
              )}
              {!isSkuAbnormal(sku) && <span className="badge badge-success">正常</span>}
              {isNearPriceCap ? <span className="badge badge-warning">接近限价</span> : null}
              {isLowStock ? <span className="badge badge-warning">低库存</span> : null}
            </div>
          );
        },
      }),
      skuColumnHelper.accessor((sku) => sku.current_price_usd ?? Number.POSITIVE_INFINITY, {
        id: "price",
        header: "实时进价 / 上限",
        sortFn: "basic",
        cell: ({ row }) => {
          const sku = row.original;
          const ratio =
            sku.current_price_usd !== null && sku.max_cost_usd > 0
              ? Math.min(100, Math.round((sku.current_price_usd / sku.max_cost_usd) * 100))
              : 0;
          const isNearPriceCap = Boolean(
            !sku.price_exceeded &&
              sku.current_price_usd !== null &&
              sku.max_cost_usd > 0 &&
              sku.current_price_usd >= sku.max_cost_usd * 0.85
          );
          return (
            <>
              <div className="mono tabular">
                {formatUsd(sku.current_price_usd)} /{" "}
                {sku.max_cost_usd > 0 ? formatUsd(sku.max_cost_usd) : "不限"}
              </div>
              <div className="price-bar-track exec-mini-bar" aria-hidden="true">
                <div
                  className={`price-bar-fill ${
                    sku.price_exceeded ? "is-danger" : isNearPriceCap ? "is-warning" : ""
                  }`}
                  style={{ width: `${ratio}%` }}
                />
              </div>
            </>
          );
        },
      }),
      skuColumnHelper.accessor((sku) => sku.available ?? -1, {
        id: "available",
        header: "上游库存",
        sortFn: "basic",
        sortDescFirst: true,
        cell: ({ row }) => row.original.available ?? "待核实",
      }),
      skuColumnHelper.accessor((sku) => getSkuTotalInStock(sku), {
        id: "in_stock",
        header: "在库未发（淘 / 16688 / 链动 / 代理）",
        sortFn: "basic",
        sortDescFirst: true,
        cell: ({ row }) => {
          const sku = row.original;
          return [
            sku.in_stock_codes_taobao,
            sku.in_stock_codes_16688,
            sku.in_stock_codes_ldxp,
            sku.in_stock_codes_agent,
          ]
            .map((count) => count ?? "待核实")
            .join(" / ");
        },
      }),
      skuColumnHelper.accessor((sku) => sku.goods_no ?? "", {
        id: "goods_no",
        header: "16688 编号",
        sortFn: "alphanumeric",
        cell: ({ row }) => (
          <button
            type="button"
            className="ops-inline-link mono tabular"
            onClick={onJumpToSettings}
          >
            {row.original.goods_no || "去设置"}
          </button>
        ),
      }),
      skuColumnHelper.display({
        id: "actions",
        header: "操作",
        enableSorting: false,
        cell: ({ row }) => (
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => onJumpToOrders({ sku_key: row.original.sku_key })}
          >
            看订单
          </button>
        ),
      }),
    ]),
    [onJumpToOrders, onJumpToSettings]
  );

  const skuTable = useTable({
    features: skuTableFeatures,
    data: visibleSkus,
    columns: skuColumns,
    getRowId: (sku, index) => sku.sku_key || String(index),
    state: {
      sorting: skuSorting,
    },
    onSortingChange: setSkuSorting,
  });


  const summaryItems: Array<{
    key: string;
    label: string;
    value: number;
    meta: string;
    status?: AdminOrderStatusFilter | "";
    highlight: "idle" | "amber" | "success";
  }> = [
    {
      key: "dispatched_unused",
      label: "已发出待提货",
      value: counts.dispatched_unused ?? 0,
      meta: "已发给买家，不能重复发放",
      status: "dispatched_unused",
      highlight: "idle",
    },
    {
      key: "waiting",
      label: "排队处理中",
      value: counts.waiting_fulfillment,
      meta: "等上游发货",
      status: "waiting_fulfillment",
      highlight: counts.waiting_fulfillment > 0 ? "amber" : "idle",
    },
    {
      key: "in_stock",
      label: "在库待发",
      value: counts.in_stock ?? 0,
      meta: "还在库存里，还没发给买家",
      status: "in_stock",
      highlight: "idle",
    },
    {
      key: "total",
      label: "总发码量",
      value: counts.total,
      meta: "全渠道全部订单",
      status: "",
      highlight: "idle",
    },
    {
      key: "completed",
      label: "已完成",
      value: counts.completed,
      meta: "已发邀请、已出账号或已报备",
      status: "completed",
      highlight: counts.completed > 0 ? "success" : "idle",
    },
    {
      key: "revoked",
      label: "已作废",
      value: counts.revoked,
      meta: "退款或手动作废，买家不能再领",
      status: "revoked",
      highlight: "idle",
    },
  ];

  const pollerHealthy = poller
    ? poller.healthy !== undefined
      ? poller.healthy
      : poller.status === "healthy"
      ? true
      : poller.status === "degraded" || poller.status === "stopped"
      ? false
      : null
    : null;
  const successRate24h = sla?.success_rate_24h ?? null;
  const successRateBadgeClass =
    successRate24h === null
      ? "badge-neutral"
      : successRate24h >= 95
      ? "badge-success"
      : successRate24h >= 80
      ? "badge-warning"
      : "badge-danger";
  const spend24hUsd = finance?.spend_24h_usd ?? todayPurchases?.gross_usd ?? null;
  const orders24h = finance?.orders_24h ?? sla?.completed_24h ?? todayPurchases?.order_count ?? null;
  const spend7dUsd = finance?.spend_7d_usd ?? null;
  const orders7d = finance?.orders_7d ?? sla?.completed_7d ?? null;

  return (
    <div className="admin-overview-flow">
      <header className="admin-header admin-header--minimal ops-section-head">
        <div className="admin-header-copy">
          <h1 className="admin-page-title">经营概览</h1>
        </div>
        <div className="row">
          <button
            type="button"
            className={`btn btn-secondary btn-sm admin-refresh-btn ${refreshing ? "is-loading" : ""}`}
            disabled={refreshing}
            aria-busy={refreshing}
            onClick={handleRefresh}
          >
            <RefreshCw
              size={15}
              strokeWidth={1.9}
              className={refreshing ? "icon-spin" : undefined}
              aria-hidden="true"
            />
            <span>刷新余额与进价</span>
          </button>
        </div>
      </header>

      {isDegraded && (
        <div className="callout callout-warning" role="alert">
          <AlertTriangle size={18} strokeWidth={1.9} className="callout-icon" aria-hidden="true" />
          <div>
            <strong>上游实时查询已降级：</strong>
            {degradedMessage ||
              "Canboso 接口响应缓慢或暂时不可用，当前展示本地缓存数据，订单管理不受影响。"}
          </div>
        </div>
      )}

      {canboso.is_low_balance && (
        <div className="callout callout-danger" role="alert">
          <AlertCircle size={18} strokeWidth={1.9} className="callout-icon" aria-hidden="true" />
          <div>
            <strong>上游余额偏低：</strong>当前余额 {formatUsd(canboso.balance_usd)}，低于提醒线{" "}
            {formatUsd(canboso.low_balance_threshold_usd)}。余额不够时新单会自动转到「需人工处理」并给你发邮件。
          </div>
        </div>
      )}

      <RollingNumberGroup>
        <section className="exec-pulse-grid" aria-label="待办与经营数据">
        <article className="exec-pulse-card ops-card">
          <div className="exec-pulse-head">
            <div className="exec-pulse-title-wrap">
              <span className="ops-icon-badge" aria-hidden="true">
                <ShieldAlert size={16} strokeWidth={1.85} />
              </span>
              <h2 className="exec-pulse-title">订单异常</h2>
            </div>
            <span
              className={`badge ${
                overdue24hCount + manualAttentionCount + dotTimeoutCount + stuckPurchasingCount > 0
                  ? "badge-danger"
                  : "badge-success"
              }`}
            >
              {overdue24hCount + manualAttentionCount + dotTimeoutCount + stuckPurchasingCount > 0
                ? "有待处理"
                : "暂无待办"}
            </span>
          </div>

          <div className="exec-redlight-grid">
            <button
              type="button"
              className={`exec-redlight-pill ${overdue24hCount > 0 ? "is-danger" : ""}`}
              onClick={() => onJumpToOrders({ quick_filter: "overdue_24h" })}
            >
              <span>超 24h 未完成</span>
              <strong className="tabular">
                <RollingNumber value={overdue24hCount} format={INT_FORMAT} />
              </strong>
            </button>
            <button
              type="button"
              className={`exec-redlight-pill ${manualAttentionCount > 0 ? "is-danger" : ""}`}
              onClick={() => onJumpToOrders({ status: "manual_attention" })}
            >
              <span>需人工处理</span>
              <strong className="tabular">
                <RollingNumber value={manualAttentionCount} format={INT_FORMAT} />
              </strong>
            </button>
            <button
              type="button"
              className={`exec-redlight-pill ${dotTimeoutCount > 0 ? "is-warn" : ""}`}
              onClick={() => onJumpToOrders({ quick_filter: "dot_timeout" })}
            >
              <span>Dot 超时</span>
              <strong className="tabular">
                <RollingNumber value={dotTimeoutCount} format={INT_FORMAT} />
              </strong>
            </button>
            <button
              type="button"
              className={`exec-redlight-pill ${stuckPurchasingCount > 0 ? "is-warn" : ""}`}
              onClick={() => onJumpToOrders({ quick_filter: "stuck_purchasing" })}
            >
              <span>下单卡住</span>
              <strong className="tabular">
                <RollingNumber value={stuckPurchasingCount} format={INT_FORMAT} />
              </strong>
            </button>
          </div>
        </article>

        <article className="exec-pulse-card ops-card">
          <div className="exec-pulse-head">
            <div className="exec-pulse-title-wrap">
              <span className="ops-icon-badge" aria-hidden="true">
                <Wallet size={16} strokeWidth={1.85} />
              </span>
              <h2 className="exec-pulse-title">Canboso 余额</h2>
            </div>
            <span className={`badge ${canboso.is_low_balance ? "badge-danger" : canboso.balance_usd == null ? "badge-neutral" : "badge-success"}`}>
              {canboso.is_low_balance ? "余额偏低" : canboso.balance_usd == null ? "待核实" : "余额充足"}
            </span>
          </div>

          <div
            className="kpi-value ops-balance-figure tabular"
            style={{ color: canboso.is_low_balance ? "var(--down)" : "var(--ink-1)" }}
          >
            <RollingNumber
              value={canboso.balance_usd}
              prefix="$"
              format={USD_FORMAT}
              fallback="-"
            />
          </div>

          <div className="ops-meta-list">
            <div className="ops-meta-row">
              <span className="ops-meta-key">预计可用</span>
              <span className="mono tabular ops-meta-val">
                {finance?.estimated_runway_days !== null &&
                finance?.estimated_runway_days !== undefined
                  ? (
                      <>
                        约{" "}
                        <RollingNumber
                          value={Math.max(0, Math.round(finance.estimated_runway_days))}
                          format={INT_FORMAT}
                        />{" "}
                        天
                      </>
                    )
                  : "按近 7 天消耗估算"}
              </span>
            </div>
            <div className="ops-meta-row">
              <span className="ops-meta-key">低余额提醒线</span>
              <span className="mono tabular ops-meta-val">
                <RollingNumber
                  value={canboso.low_balance_threshold_usd}
                  prefix="$"
                  format={USD_FORMAT}
                  fallback="-"
                />
              </span>
            </div>
            <div className="ops-meta-row">
              <span className="ops-meta-key">上次检查时间</span>
              <span className="mono tabular ops-meta-val">{formatDateTime(canboso.checked_at)}</span>
            </div>
          </div>
        </article>

        <article className="exec-pulse-card ops-card">
          <div className="exec-pulse-head">
            <div className="exec-pulse-title-wrap">
              <span className="ops-icon-badge" aria-hidden="true">
                <Activity size={16} strokeWidth={1.85} />
              </span>
              <h2 className="exec-pulse-title">24h 出货</h2>
            </div>
            {successRate24h !== null ? (
              <span className={`badge ${successRateBadgeClass} tabular`}>
                24h 成功率{" "}
                <RollingNumber
                  value={Number(successRate24h.toFixed(1))}
                  format={RATE_FORMAT}
                  suffix="%"
                />
              </span>
            ) : null}
          </div>

          <div className="exec-metric-pair">
            <div>
              <div className="ops-price-label">24h 出货 / 采购成本</div>
              <div className="exec-metric-val exec-metric-val-stacked tabular">
                <span className="exec-metric-primary">
                  {orders24h !== null ? (
                    <>
                      <RollingNumber value={orders24h} format={INT_FORMAT} />
                      <span className="exec-metric-unit">单</span>
                    </>
                  ) : (
                    "—"
                  )}
                </span>
                <span className="exec-metric-money">
                  <RollingNumber
                    value={spend24hUsd}
                    prefix="$"
                    format={USD_FORMAT}
                    fallback="—"
                  />
                </span>
              </div>
              {finance?.spend_24h_rmb !== null && finance?.spend_24h_rmb !== undefined ? (
                <div className="ops-price-label tabular">
                  约{" "}
                  <RollingNumber
                    value={finance.spend_24h_rmb}
                    prefix="¥"
                    format={YUAN_FORMAT}
                    fallback="—"
                  />
                </div>
              ) : null}
            </div>
            <div>
              <div className="ops-price-label">近 7 天累计</div>
              <div className="exec-metric-val exec-metric-val-stacked tabular">
                <span className="exec-metric-primary">
                  {orders7d !== null ? (
                    <>
                      <RollingNumber value={orders7d} format={INT_FORMAT} />
                      <span className="exec-metric-unit">单</span>
                    </>
                  ) : (
                    "—"
                  )}
                </span>
                <span className="exec-metric-money">
                  <RollingNumber
                    value={spend7dUsd}
                    prefix="$"
                    format={USD_FORMAT}
                    fallback="—"
                  />
                </span>
              </div>
              {finance?.spend_7d_rmb !== null && finance?.spend_7d_rmb !== undefined ? (
                <div className="ops-price-label tabular">
                  约{" "}
                  <RollingNumber
                    value={finance.spend_7d_rmb}
                    prefix="¥"
                    format={YUAN_FORMAT}
                    fallback="—"
                  />
                </div>
              ) : null}
            </div>
          </div>

          <div className="ops-meta-list">
            {todayPurchases ? (
              <div className="ops-meta-row">
                <span className="ops-meta-key">今日上游已取消</span>
                <span className="mono tabular ops-meta-val">
                  <RollingNumber value={todayPurchases.cancelled_count} format={INT_FORMAT} /> 单 ·{" "}
                  <RollingNumber
                    value={todayPurchases.cancelled_gross_usd}
                    prefix="$"
                    format={USD_FORMAT}
                    fallback="-"
                  />
                </span>
              </div>
            ) : null}
            <div className="ops-meta-row">
              <span className="ops-meta-key">24h 平均出货耗时</span>
              <span className="mono tabular ops-meta-val">
                {sla?.avg_fulfill_minutes_24h !== null && sla?.avg_fulfill_minutes_24h !== undefined
                  ? formatElapsedMinutes(Math.round(sla.avg_fulfill_minutes_24h))
                  : "—"}
              </span>
            </div>
          </div>
        </article>

        <article className="exec-pulse-card ops-card">
          <div className="exec-pulse-head">
            <div className="exec-pulse-title-wrap">
              <span className="ops-icon-badge" aria-hidden="true">
                <Server size={16} strokeWidth={1.85} />
              </span>
              <h2 className="exec-pulse-title">上游与监控</h2>
            </div>
            <button
              type="button"
              className={`exec-health-pill ${brokenSkuCount > 0 ? "is-warn" : "is-ok"}`}
              onClick={onJumpToSettings}
            >
              {brokenSkuCount > 0 ? (
                <>
                  <RollingNumber value={brokenSkuCount} format={INT_FORMAT} /> 款需关注
                </>
              ) : (
                "未发现停单"
              )}
            </button>
          </div>

          <div className="ops-meta-list">
            <div className="ops-meta-row">
              <span className="ops-meta-key">后台自动巡检</span>
              <span
                className={`badge ${
                  pollerHealthy === false
                    ? "badge-danger"
                    : pollerHealthy === true
                    ? "badge-success"
                    : "badge-neutral"
                }`}
              >
                {pollerHealthy === false
                  ? "巡检异常"
                  : pollerHealthy === true
                  ? "运行正常"
                  : "后台轮询中"}
              </span>
            </div>
            {poller?.last_heartbeat_at || poller?.last_run_at ? (
              <div className="ops-meta-row">
                <span className="ops-meta-key">最近巡检时间</span>
                <span className="mono tabular ops-meta-val">
                  {formatDateTime(poller.last_heartbeat_at || poller.last_run_at)}
                </span>
              </div>
            ) : null}
            {overview.telegram_warranty && (
              <div className="ops-meta-row">
                <span className="ops-meta-key">TG 自动报备</span>
                <span
                  className={`badge ${
                    overview.telegram_warranty.enabled && overview.telegram_warranty.ready
                      ? "badge-success"
                      : overview.telegram_warranty.enabled
                      ? "badge-warning"
                      : "badge-neutral"
                  }`}
                >
                  {overview.telegram_warranty.enabled && overview.telegram_warranty.ready
                    ? "已开启 · 就绪"
                    : overview.telegram_warranty.enabled
                    ? "已开启 · 缺配置"
                    : "人工报备模式"}
                </span>
              </div>
            )}
            {overview.telegram_bot_delivery && (
              <div className="ops-meta-row">
                <span className="ops-meta-key">TG 自动取号</span>
                <span
                  className={`badge ${
                    overview.telegram_bot_delivery.enabled && overview.telegram_bot_delivery.ready
                      ? "badge-success"
                      : overview.telegram_bot_delivery.enabled
                      ? "badge-warning"
                      : "badge-neutral"
                  }`}
                >
                  {overview.telegram_bot_delivery.enabled && overview.telegram_bot_delivery.ready
                    ? "已开启 · 就绪"
                    : overview.telegram_bot_delivery.enabled
                    ? "已开启 · 缺配置"
                    : "手动补录模式"}
                </span>
              </div>
            )}
          </div>
        </article>
        </section>
      </RollingNumberGroup>

      {errorTop.length > 0 && (
        <div className="exec-error-strip" aria-label="高频异常错误码">
          <span className="exec-error-strip-title">高频异常：</span>
          {errorTop.map((err) => (
            <GlassTooltip
              key={err.error_code}
              content={`点击按「${getErrorCodeShortLabel(err.error_code)}」（${err.error_code}）筛选订单`}
            >
              <button
                type="button"
                className="exec-error-chip"
                onClick={() => onJumpToOrders({ error_code: err.error_code })}
              >
                <span>{getErrorCodeShortLabel(err.error_code)}</span>
                <strong className="tabular">
                  <RollingNumber value={err.count} format={INT_FORMAT} />
                </strong>
              </button>
            </GlassTooltip>
          ))}
        </div>
      )}

      <section className="exec-urgent-section" aria-label="紧急异常直达处理队列">
        <div className="admin-section-bar ops-section-head">
          <h2 className="admin-section-title">
            紧急订单 {urgentOrders.length > 0 ? `（前 ${urgentOrders.length} 笔）` : ""}
          </h2>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => onJumpToOrders({ status: "manual_attention" })}
          >
            <span>全部待处理订单</span>
            <ArrowRight size={14} strokeWidth={1.9} aria-hidden="true" />
          </button>
        </div>

        {urgentOrders.length === 0 ? (
          <div className="exec-urgent-empty">
            <div className="exec-urgent-empty-main">
              <CastoriceIcon name="chibi-celebrate" size={28} />
              <span className="exec-status-dot is-healthy" aria-hidden="true" />
              <span>目前没有卡单或超时订单，队列一切正常。</span>
            </div>
            {manualAttentionCount > 0 || overdue24hCount > 0 ? (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() =>
                  onJumpToOrders(
                    overdue24hCount > 0
                      ? { quick_filter: "overdue_24h" }
                      : { status: "manual_attention" }
                  )
                }
              >
                查看{" "}
                {overdue24hCount > 0
                  ? `${overdue24hCount} 笔超时单`
                  : `${manualAttentionCount} 笔待人工单`}
              </button>
            ) : (
              <button
                type="button"
                className="ops-inline-link"
                onClick={() => onJumpToOrders({})}
              >
                查看订单监控
              </button>
            )}
          </div>
        ) : (
          <div className="exec-urgent-list">
            {urgentOrders.map((item) => {
              const slaTone = getSlaTone(item.elapsed_minutes);
              const canRetry =
                item.status === "needs_manual_review" &&
                item.fulfillment_provider !== "dot_email";
              const canSwitchCanboso =
                isExclusiveUltraSku(item.sku_key) &&
                item.fulfillment_provider === "dot_email" &&
                !item.upstream_order_code &&
                !item.dot_ordered_seen &&
                item.status !== "purchasing" &&
                item.status !== "completed" &&
                item.status !== "revoked" &&
                !["ordered", "pm_sent", "completed"].includes(String(item.dot_stage || ""));
              const retrying = actingKey === `${item.code}:retry`;
              const switching = actingKey === `${item.code}:canboso`;
              return (
                <div key={item.code} className="exec-urgent-row">
                  <div className="exec-urgent-main">
                    <div className="exec-urgent-top">
                      <button
                        type="button"
                        className="ops-inline-link mono"
                        onClick={() => onSelectCode(item.code)}
                      >
                        {item.code}
                      </button>
                      <span className="badge badge-neutral">
                        {item.sku_title || getSkuShortLabel(item.sku_key)}
                      </span>
                      <span className="badge badge-neutral">{getChannelLabel(item.channel)}</span>
                      <span className={`sla-pill sla-pill--${slaTone} tabular`}>
                        {formatElapsedMinutes(item.elapsed_minutes)}
                      </span>
                    </div>
                    <div className="exec-urgent-sub">
                      {item.buyer_email_masked && <span className="mono">{item.buyer_email_masked}</span>}
                      <span>
                        {item.urgent_reason ||
                          getErrorCodeShortLabel(item.last_error_code) ||
                          getRawStatusLabel(item.status)}
                      </span>
                    </div>
                  </div>
                  <div className="exec-urgent-actions">
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => onSelectCode(item.code)}
                    >
                      查看详情
                    </button>
                    {canRetry ? (
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        disabled={Boolean(actingKey)}
                        onClick={() => handleUrgentRetry(item, false)}
                      >
                        {retrying ? "重试中…" : "一键重试"}
                      </button>
                    ) : null}
                    {canSwitchCanboso ? (
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        disabled={Boolean(actingKey)}
                        onClick={() => {
                          setCanbosoConfirmError(null);
                          setCanbosoConfirmItem(item);
                        }}
                      >
                        {switching ? "切换中…" : "转 Canboso 直连"}
                      </button>
                    ) : null}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      <section className="ops-orders-section" aria-label="订单状态统计">
        <div className="admin-section-bar ops-section-head">
          <h2 className="admin-section-title">订单处理进度</h2>
        </div>

        <RollingNumberGroup>
          <div className="kpi-summary-strip" aria-label="订单汇总胶囊">
            {summaryItems.map((item) => (
              <GlassTooltip key={item.key} content={item.meta}>
                <button
                  type="button"
                  className={`kpi-summary-pill ${
                    item.highlight === "amber"
                      ? "is-amber"
                      : item.highlight === "success"
                      ? "is-success"
                      : ""
                  }`}
                  onClick={() => onJumpToOrders(item.status)}
                >
                  <span className="kpi-summary-label">{item.label}</span>
                  <span className="kpi-summary-value tabular">
                    <RollingNumber value={item.value} format={INT_FORMAT} />
                  </span>
                </button>
              </GlassTooltip>
            ))}
          </div>
        </RollingNumberGroup>
      </section>

      <section className="exec-sku-section" aria-label="全品类库存与健康表">
        <div className="admin-section-bar ops-section-head">
          <h2 className="admin-section-title">
            库存与进价（{skus.length} 款 · {abnormalSkusAll.length} 款需关注）
          </h2>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={onJumpToSettings}
          >
            <SlidersHorizontal size={14} strokeWidth={1.85} aria-hidden="true" />
            <span>批量改限价 / 换绑</span>
          </button>
        </div>

        <div className="exec-sku-toolbar">
          <div className="exec-sku-tabs" role="tablist" aria-label="按品牌分类筛选规格">
            <button
              type="button"
              role="tab"
              aria-selected={skuCategory === "all"}
              className={`exec-sku-tab ${skuCategory === "all" ? "is-active" : ""}`}
              onClick={() => setSkuCategory("all")}
            >
              全部 ({skus.length})
            </button>
            {presentCategories.map((cat) => {
              const count = skus.filter((s) => getSkuCategory(s.sku_key) === cat.category).length;
              return (
                <button
                  key={cat.category}
                  type="button"
                  role="tab"
                  aria-selected={skuCategory === cat.category}
                  className={`exec-sku-tab ${skuCategory === cat.category ? "is-active" : ""}`}
                  onClick={() => setSkuCategory(cat.category)}
                >
                  {cat.shortLabel} ({count})
                </button>
              );
            })}
          </div>

          <div className="exec-sku-tools">
            <div className="exec-sku-search-wrap">
              <Search size={14} className="exec-sku-search-icon" aria-hidden="true" />
              <input
                type="search"
                className="input exec-sku-search"
                aria-label="搜索库存规格"
                placeholder="搜索品名、类目、sku_key 或 16688 编号"
                value={skuSearch}
                onChange={(event) => setSkuSearch(event.target.value)}
              />
            </div>
            <button
              type="button"
              aria-pressed={onlyAbnormalSkus}
              className={`exec-sku-filter-toggle ${onlyAbnormalSkus ? "is-active" : ""}`}
              onClick={() => setOnlyAbnormalSkus((prev) => !prev)}
            >
              <span>仅看异常</span>
              <span className="exec-sku-filter-count tabular">{abnormalSkusAll.length}</span>
            </button>
          </div>
        </div>

        <div className="ops-table-wrap exec-sku-table-wrap">
          <table className="ops-table exec-sku-table">
            <thead>
              {skuTable.getHeaderGroups().map((headerGroup) => (
                <tr key={headerGroup.id}>
                  {headerGroup.headers.map((header) => {
                    const canSort = header.column.getCanSort();
                    const sorted = header.column.getIsSorted();
                    const ariaSort = !canSort
                      ? undefined
                      : sorted === "asc"
                      ? "ascending"
                      : sorted === "desc"
                      ? "descending"
                      : "none";
                    return (
                      <th key={header.id} aria-sort={ariaSort}>
                        {header.isPlaceholder ? null : canSort ? (
                          <button
                            type="button"
                            className={`table-sort-btn ${sorted ? "is-sorted" : ""}`}
                            onClick={header.column.getToggleSortingHandler()}
                          >
                            <span>
                              <skuTable.FlexRender header={header} />
                            </span>
                            {sorted === "asc" ? (
                              <ArrowUp size={13} className="table-sort-icon" aria-hidden="true" />
                            ) : sorted === "desc" ? (
                              <ArrowDown size={13} className="table-sort-icon" aria-hidden="true" />
                            ) : (
                              <ArrowUpDown
                                size={13}
                                className="table-sort-icon"
                                aria-hidden="true"
                              />
                            )}
                          </button>
                        ) : (
                          <skuTable.FlexRender header={header} />
                        )}
                      </th>
                    );
                  })}
                </tr>
              ))}
            </thead>
            <tbody>
              {skuTable.getRowModel().rows.map((row) => {
                const sku = row.original;
                const isLowStock = Boolean(
                  sku.is_available &&
                    sku.available !== null &&
                    sku.available > 0 &&
                    sku.available <= 10
                );
                return (
                  <tr
                    key={row.id}
                    className={isSkuAbnormal(sku) ? "is-abnormal" : ""}
                  >
                    {row.getAllCells().map((cell) => {
                      const tdClass =
                        cell.column.id === "available"
                          ? `mono tabular ${isLowStock ? "is-warning" : ""}`
                          : cell.column.id === "in_stock"
                          ? "mono tabular"
                          : undefined;
                      return (
                        <td key={cell.id} className={tdClass}>
                          <skuTable.FlexRender cell={cell} />
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
              {visibleSkus.length === 0 ? (
                <tr>
                  <td colSpan={7} className="exec-sku-empty">
                    没有匹配当前筛选条件的商品规格。
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>

        {!isSearchingOrFiltered &&
        filteredAbnormalSkus.length > 0 &&
        filteredHealthySkus.length > 0 ? (
          <div className="exec-sku-collapse-bar">
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => setShowHealthySkus((prev) => !prev)}
            >
              {showHealthySkus
                ? `收起 ${filteredHealthySkus.length} 个正常规格`
                : `展开其余 ${filteredHealthySkus.length} 个规格`}
            </button>
          </div>
        ) : null}
      </section>

      <ConfirmDialog
        open={canbosoConfirmItem !== null}
        title="确认转 Canboso 极速直连重下？"
        confirmLabel="确认转 Canboso 直连"
        confirmVariant="primary"
        busy={Boolean(
          canbosoConfirmItem && actingKey === `${canbosoConfirmItem.code}:canboso`
        )}
        errorMessage={canbosoConfirmError}
        onConfirm={() => {
          if (canbosoConfirmItem) {
            void handleUrgentRetry(canbosoConfirmItem, true);
          }
        }}
        onClose={() => {
          if (!actingKey) {
            setCanbosoConfirmItem(null);
            setCanbosoConfirmError(null);
          }
        }}
      >
        {canbosoConfirmItem ? (
          <div className="stack-sm">
            <p style={{ fontSize: 13.5, color: "var(--ink-2)" }}>
              兑换码：<strong className="mono">{canbosoConfirmItem.code}</strong>
              （{canbosoConfirmItem.sku_title || getSkuShortLabel(canbosoConfirmItem.sku_key)}）
            </p>
            <p style={{ fontSize: 13.5, color: "var(--ink-2)" }}>
              目标通道：<strong>Canboso 极速直连（按 VIP 优先策略自动路由）</strong>
            </p>
            <p style={{ fontSize: 13, color: "var(--danger, #c62828)" }}>
              注意：确认后将立即发起真实上游采购并从 Canboso 余额扣费，请先确认原 Dot 通道尚未出单且无需重复下单。
            </p>
          </div>
        ) : null}
      </ConfirmDialog>
    </div>
  );
}
