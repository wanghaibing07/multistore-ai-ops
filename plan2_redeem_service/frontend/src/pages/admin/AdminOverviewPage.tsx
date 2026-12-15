import { useMemo, useState } from "react";
import { ApiError, retryAdminCode } from "../../api/adminClient";
import { CastoriceIcon } from "../../components/CastoriceIcon";
import { ConfirmDialog } from "../../components/ConfirmDialog";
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
  formatDateTime,
  formatElapsedMinutes,
  formatUsd,
  formatYuan,
  getChannelLabel,
  getSkuCategory,
  getSkuShortLabel,
  isExclusiveUltraSku,
} from "../../utils/format";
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
  return Boolean(sku.price_exceeded || !sku.is_available || isLowStock || isNearPriceCap);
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
          : `已重新触发 ${item.code} 履约`,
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
        if (!q) return true;
        return (
          sku.sku_key.toLowerCase().includes(q) ||
          sku.title.toLowerCase().includes(q) ||
          getSkuShortLabel(sku.sku_key).toLowerCase().includes(q) ||
          (sku.goods_no || "").toLowerCase().includes(q)
        );
      })
      .sort((a, b) => Number(isSkuAbnormal(b)) - Number(isSkuAbnormal(a)));
  }, [skus, skuCategory, skuSearch]);

  const filteredAbnormalSkus = useMemo(
    () => filteredSkus.filter(isSkuAbnormal),
    [filteredSkus]
  );
  const filteredHealthySkus = useMemo(
    () => filteredSkus.filter((sku) => !isSkuAbnormal(sku)),
    [filteredSkus]
  );
  const isSearchingOrFiltered = Boolean(skuSearch.trim() || skuCategory !== "all");
  const visibleHealthySkus =
    isSearchingOrFiltered || showHealthySkus || filteredAbnormalSkus.length === 0
      ? filteredHealthySkus
      : [];

  const priorityItems: Array<{
    key: string;
    label: string;
    value: number;
    meta: string;
    target: AdminOrdersJumpTarget;
    highlight: "idle" | "purple" | "amber" | "alert";
  }> = [
    {
      key: "dispatched_unused",
      label: "已发出待提货",
      value: counts.dispatched_unused ?? 0,
      meta: "已发给买家，等买家自助提货",
      target: { status: "dispatched_unused" },
      highlight: (counts.dispatched_unused ?? 0) > 0 ? "purple" : "idle",
    },
    {
      key: "waiting",
      label: "排队处理中",
      value: counts.waiting_fulfillment,
      meta: "系统自动轮询上游进度（席位开通 / 人工配号队列）",
      target: { status: "waiting_fulfillment" },
      highlight: counts.waiting_fulfillment > 0 ? "amber" : "idle",
    },
    {
      key: "review",
      label: "需人工处理",
      value: manualAttentionCount,
      meta: "异常停单、独享待交保修与待你报备",
      target: { status: "manual_attention" },
      highlight: manualAttentionCount > 0 ? "alert" : "idle",
    },
    {
      key: "overdue",
      label: "超 24 小时未完",
      value: overdue24hCount,
      meta: "点这里精准筛选超时订单",
      target: { quick_filter: "overdue_24h" },
      highlight: overdue24hCount > 0 ? "alert" : "idle",
    },
  ];

  const summaryItems: Array<{
    key: string;
    label: string;
    value: number;
    meta: string;
    status?: AdminOrderStatusFilter | "";
    highlight: "idle" | "amber" | "success";
  }> = [
    {
      key: "in_stock",
      label: "在库存",
      value: counts.in_stock ?? 0,
      meta: "还在库存池里，尚未发给买家",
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
      meta: "已发邀请、已出凭据或已完成报备",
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
      <header className="admin-header admin-header--minimal">
        <div className="admin-header-copy">
          <h1 className="admin-page-title">经营驾驶舱</h1>
          <p className="admin-page-sub">
            先看经营脉搏与紧急异常单，再按分类核查全品类库存健康；支持 Ctrl+K 全局直达。
          </p>
        </div>
        <div className="row">
          <button
            type="button"
            className={`btn btn-secondary admin-refresh-btn ${refreshing ? "is-loading" : ""}`}
            disabled={refreshing}
            aria-busy={refreshing}
            onClick={handleRefresh}
          >
            <CastoriceIcon name="refresh" size={17} spin={refreshing} />
            <span>刷新余额与进价</span>
          </button>
        </div>
      </header>

      {isDegraded && (
        <div className="callout callout-warning" role="alert">
          <CastoriceIcon name="alert" size={20} className="callout-icon" />
          <div>
            <strong>上游实时查询已降级：</strong>
            {degradedMessage ||
              "Canboso 接口响应缓慢或暂时不可用，当前展示本地缓存数据，订单管理不受影响。"}
          </div>
        </div>
      )}

      {canboso.is_low_balance && (
        <div className="callout callout-danger" role="alert">
          <CastoriceIcon name="admin-alert" size={26} className="callout-icon" />
          <div>
            <strong>上游余额偏低：</strong>当前余额 {formatUsd(canboso.balance_usd)}，低于提醒线{" "}
            {formatUsd(canboso.low_balance_threshold_usd)}。余额不够时新单会自动转到「需人工处理」并给你发邮件。
          </div>
        </div>
      )}

      <section className="exec-pulse-grid" aria-label="经营脉搏与风控红灯">
        <article className="exec-pulse-card">
          <div className="row-between">
            <div className="row" style={{ gap: 8 }}>
              <span className="ops-icon-badge" aria-hidden="true">
                <CastoriceIcon name="admin-wallet" size={24} />
              </span>
              <h2 className="card-title" style={{ fontSize: 14.5 }}>
                Canboso 余额与续航
              </h2>
            </div>
            <span className={`badge ${canboso.is_low_balance ? "badge-danger" : "badge-success"}`}>
              {canboso.is_low_balance ? "余额偏低" : "余额充足"}
            </span>
          </div>

          <div
            className="kpi-value ops-balance-figure tabular"
            style={{ color: canboso.is_low_balance ? "var(--down)" : "var(--ink-1)" }}
          >
            {formatUsd(canboso.balance_usd)}
          </div>

          <div className="ops-meta-list">
            <div className="ops-meta-row">
              <span className="ops-meta-key">预计可续航</span>
              <span className="mono tabular ops-meta-val">
                {finance?.estimated_runway_days !== null &&
                finance?.estimated_runway_days !== undefined
                  ? `约 ${Math.max(0, Math.round(finance.estimated_runway_days))} 天`
                  : "按 7 日消耗估算中"}
              </span>
            </div>
            <div className="ops-meta-row">
              <span className="ops-meta-key">低余额提醒线</span>
              <span className="mono tabular ops-meta-val">
                {formatUsd(canboso.low_balance_threshold_usd)}
              </span>
            </div>
            <div className="ops-meta-row">
              <span className="ops-meta-key">上次检查时间</span>
              <span className="mono tabular ops-meta-val">{formatDateTime(canboso.checked_at)}</span>
            </div>
          </div>
        </article>

        <article className="exec-pulse-card">
          <div className="row-between">
            <h2 className="card-title" style={{ fontSize: 14.5 }}>24h / 7d 履约与支出</h2>
            {successRate24h !== null ? (
              <span className={`badge ${successRateBadgeClass} tabular`}>
                24h 成功率 {Number(successRate24h.toFixed(1))}%
              </span>
            ) : null}
          </div>

          <div className="exec-metric-pair">
            <div>
              <div className="ops-price-label">24h 履约 / 采购支出</div>
              <div className="exec-metric-val tabular">
                {orders24h !== null ? `${orders24h} 单` : "—"} · {formatUsd(spend24hUsd)}
              </div>
              {finance?.spend_24h_rmb !== null && finance?.spend_24h_rmb !== undefined ? (
                <div className="ops-price-label tabular">
                  约 {formatYuan(finance.spend_24h_rmb)}
                </div>
              ) : null}
            </div>
            <div>
              <div className="ops-price-label">近 7 天累计</div>
              <div className="exec-metric-val tabular">
                {orders7d !== null ? `${orders7d} 单` : "—"} · {formatUsd(spend7dUsd)}
              </div>
              {finance?.spend_7d_rmb !== null && finance?.spend_7d_rmb !== undefined ? (
                <div className="ops-price-label tabular">
                  约 {formatYuan(finance.spend_7d_rmb)}
                </div>
              ) : null}
            </div>
          </div>

          <div className="ops-meta-list">
            {todayPurchases ? (
              <div className="ops-meta-row">
                <span className="ops-meta-key">今日上游已取消</span>
                <span className="mono tabular ops-meta-val">
                  {todayPurchases.cancelled_count} 单 · {formatUsd(todayPurchases.cancelled_gross_usd)}
                </span>
              </div>
            ) : null}
            <div className="ops-meta-row">
              <span className="ops-meta-key">24h 平均履约耗时</span>
              <span className="mono tabular ops-meta-val">
                {sla?.avg_fulfill_minutes_24h !== null && sla?.avg_fulfill_minutes_24h !== undefined
                  ? formatElapsedMinutes(Math.round(sla.avg_fulfill_minutes_24h))
                  : "—"}
              </span>
            </div>
          </div>
        </article>

        <article className="exec-pulse-card">
          <div className="row-between">
            <h2 className="card-title" style={{ fontSize: 14.5 }}>风控红灯直达</h2>
            <span
              className={`badge ${
                overdue24hCount + manualAttentionCount + dotTimeoutCount + stuckPurchasingCount > 0
                  ? "badge-danger"
                  : "badge-success"
              }`}
            >
              {overdue24hCount + manualAttentionCount + dotTimeoutCount + stuckPurchasingCount > 0
                ? "有待处理项"
                : "全线平稳"}
            </span>
          </div>

          <div className="exec-redlight-grid">
            <button
              type="button"
              className={`exec-redlight-pill ${overdue24hCount > 0 ? "is-danger" : ""}`}
              onClick={() => onJumpToOrders({ quick_filter: "overdue_24h" })}
            >
              <span>超 24h 未完</span>
              <strong className="tabular">{overdue24hCount}</strong>
            </button>
            <button
              type="button"
              className={`exec-redlight-pill ${manualAttentionCount > 0 ? "is-danger" : ""}`}
              onClick={() => onJumpToOrders({ status: "manual_attention" })}
            >
              <span>需人工复核</span>
              <strong className="tabular">{manualAttentionCount}</strong>
            </button>
            <button
              type="button"
              className={`exec-redlight-pill ${dotTimeoutCount > 0 ? "is-warn" : ""}`}
              onClick={() => onJumpToOrders({ quick_filter: "dot_timeout" })}
            >
              <span>Dot 超时</span>
              <strong className="tabular">{dotTimeoutCount}</strong>
            </button>
            <button
              type="button"
              className={`exec-redlight-pill ${stuckPurchasingCount > 0 ? "is-warn" : ""}`}
              onClick={() => onJumpToOrders({ quick_filter: "stuck_purchasing" })}
            >
              <span>下单卡死</span>
              <strong className="tabular">{stuckPurchasingCount}</strong>
            </button>
          </div>
        </article>

        <article className="exec-pulse-card">
          <div className="row-between">
            <h2 className="card-title" style={{ fontSize: 14.5 }}>巡检心跳与上游健康</h2>
            <button
              type="button"
              className={`exec-health-pill ${brokenSkuCount > 0 ? "is-warn" : "is-ok"}`}
              onClick={onJumpToSettings}
            >
              {brokenSkuCount > 0 ? `${brokenSkuCount} 规格需关注 · 去处理` : "上游规格正常"}
            </button>
          </div>

          <div className="ops-meta-list">
            <div className="ops-meta-row">
              <span className="ops-meta-key">Poller 后台心跳</span>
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
                  ? "心跳异常"
                  : pollerHealthy === true
                  ? "运行正常"
                  : "后台轮询中"}
              </span>
            </div>
            {poller?.last_heartbeat_at || poller?.last_run_at ? (
              <div className="ops-meta-row">
                <span className="ops-meta-key">最近轮询时间</span>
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
                    ? "已开启 · 凭证待补"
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
                    ? "已开启 · 配置待补"
                    : "手动补录模式"}
                </span>
              </div>
            )}
          </div>
        </article>
      </section>

      {errorTop.length > 0 && (
        <div className="exec-error-strip" aria-label="高频异常错误码">
          <span className="exec-error-strip-title">高频异常：</span>
          {errorTop.map((err) => (
            <button
              key={err.error_code}
              type="button"
              className="exec-error-chip"
              title={err.sample_message || err.error_code}
              onClick={() => onJumpToOrders({ error_code: err.error_code })}
            >
              <span className="mono">{err.error_code}</span>
              <strong className="tabular">{err.count}</strong>
            </button>
          ))}
        </div>
      )}

      <section className="exec-urgent-section" aria-label="紧急异常直达处理队列">
        <div className="admin-section-bar">
          <h2 className="admin-section-title">
            紧急异常直达队列 {urgentOrders.length > 0 ? `（Top ${urgentOrders.length}）` : ""}
          </h2>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => onJumpToOrders({ status: "manual_attention" })}
          >
            <span>全部待处理订单</span>
            <CastoriceIcon name="arrow-right" size={15} />
          </button>
        </div>

        {urgentOrders.length === 0 ? (
          <div className="exec-urgent-empty">
            <span>当前没有卡死或高优超时订单。</span>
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
            ) : null}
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
                      {item.buyer_email_masked || item.buyer_email ? (
                        <span className="mono">{item.buyer_email_masked || item.buyer_email}</span>
                      ) : null}
                      <span>
                        {item.urgent_reason ||
                          item.last_error_message ||
                          item.last_error_code ||
                          item.status}
                      </span>
                    </div>
                  </div>
                  <div className="exec-urgent-actions">
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => onSelectCode(item.code)}
                    >
                      打开抽屉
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
        <div className="admin-section-bar">
          <h2 className="admin-section-title">订单处理进度</h2>
          <span className="admin-section-hint">
            <CastoriceIcon name="admin-wait" size={19} />
            <span>后台每 60 秒静默同步 · 点卡片直达订单明细</span>
          </span>
        </div>

        <div className="kpi-priority-grid" aria-label="重点待办订单">
          {priorityItems.map((item) => (
            <button
              key={item.key}
              type="button"
              className={`kpi-tile kpi-priority-card ${
                item.highlight === "alert"
                  ? "kpi-tile-alert"
                  : item.highlight === "amber"
                  ? "kpi-tile-warn"
                  : item.highlight === "purple"
                  ? "kpi-tile-accent"
                  : ""
              }`}
              onClick={() => onJumpToOrders(item.target)}
            >
              <div className="kpi-card-top">
                <span className="kpi-label">{item.label}</span>
                <CastoriceIcon name="external" size={16} className="kpi-arrow" />
              </div>
              <span className="kpi-value tabular">{item.value}</span>
              <span className="kpi-meta">{item.meta}</span>
            </button>
          ))}
        </div>

        <div className="kpi-summary-strip" aria-label="订单汇总胶囊">
          {summaryItems.map((item) => (
            <button
              key={item.key}
              type="button"
              title={item.meta}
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
              <span className="kpi-summary-value tabular">{item.value}</span>
            </button>
          ))}
        </div>
      </section>

      <section className="exec-sku-section" aria-label="全品类库存与健康表">
        <div className="admin-section-bar">
          <h2 className="admin-section-title">
            全品类库存与进价健康（{skus.length} 规格 · 异常置顶 {abnormalSkusAll.length}）
          </h2>
          <div className="row-nowrap" style={{ gap: 8, flexShrink: 0 }}>
            <input
              type="search"
              className="input exec-sku-search"
              placeholder="搜规格名 / sku_key / 16688 编号…"
              value={skuSearch}
              onChange={(event) => setSkuSearch(event.target.value)}
            />
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={onJumpToSettings}
            >
              批量改限价 / 换绑
            </button>
          </div>
        </div>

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
                {cat.label} ({count})
              </button>
            );
          })}
        </div>

        <div className="exec-sku-table-wrap">
          <table className="exec-sku-table">
            <thead>
              <tr>
                <th>规格与交付模式</th>
                <th>健康状态</th>
                <th>实时进价 / 上限</th>
                <th>上游库存</th>
                <th>在库（淘 / 16688 / 链动）</th>
                <th>16688 编号</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {[...filteredAbnormalSkus, ...visibleHealthySkus].map((sku) => {
                const isExclusive = isExclusiveUltraSku(sku.sku_key);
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
                const isLowStock = Boolean(
                  sku.is_available &&
                    sku.available !== null &&
                    sku.available > 0 &&
                    sku.available <= 10
                );
                const deliveryModeTitle = getAdminSkuMeta(
                  sku.sku_key,
                  sku.product_type,
                  sku.fulfillment_flow
                ).adminDeliveryModeTitle;
                return (
                  <tr
                    key={sku.sku_key}
                    className={isSkuAbnormal(sku) ? "is-abnormal" : ""}
                  >
                    <td>
                      <div className="exec-sku-cell-name">
                        <span
                          className={`sku-tag ${
                            isExclusive ? "sku-tag-exclusive" : "sku-tag-shared"
                          }`}
                        >
                          {getSkuShortLabel(sku.sku_key)}
                        </span>
                        <span className="exec-sku-mode">{deliveryModeTitle}</span>
                      </div>
                    </td>
                    <td>
                      <div className="ops-status-badges">
                        <span
                          className={`badge ${
                            sku.price_exceeded
                              ? "badge-danger"
                              : !sku.is_available
                              ? "badge-warning"
                              : "badge-success"
                          }`}
                        >
                          {sku.price_exceeded
                            ? "超价停单"
                            : !sku.is_available
                            ? "上游无货"
                            : "正常"}
                        </span>
                        {isNearPriceCap ? <span className="badge badge-warning">近熔断</span> : null}
                        {isLowStock ? <span className="badge badge-warning">低库存</span> : null}
                      </div>
                    </td>
                    <td>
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
                    </td>
                    <td className={`mono tabular ${isLowStock ? "is-warning" : ""}`}>
                      {sku.available === null ? "充足" : `${sku.available}`}
                    </td>
                    <td className="mono tabular">
                      {sku.in_stock_codes_taobao ?? sku.unused_codes_taobao} /{" "}
                      {sku.in_stock_codes_16688 ?? sku.unused_codes_16688} /{" "}
                      {sku.in_stock_codes_ldxp ?? sku.unused_codes_ldxp ?? 0}
                    </td>
                    <td>
                      <button
                        type="button"
                        className="ops-inline-link mono tabular"
                        onClick={onJumpToSettings}
                      >
                        {sku.goods_no || "去设置"}
                      </button>
                    </td>
                    <td>
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        onClick={() => onJumpToOrders({ sku_key: sku.sku_key })}
                      >
                        看订单
                      </button>
                    </td>
                  </tr>
                );
              })}
              {filteredAbnormalSkus.length === 0 && visibleHealthySkus.length === 0 ? (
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
                : `展开其余 ${filteredHealthySkus.length} 个正常规格`}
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
