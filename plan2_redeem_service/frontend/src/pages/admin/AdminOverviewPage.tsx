import { useState } from "react";
import { CastoriceIcon } from "../../components/CastoriceIcon";
import type { AdminOrderStatusFilter, AdminOverviewResponse } from "../../types/api";
import {
  formatDateTime,
  formatUsd,
  getSkuShortLabel,
  isExclusiveUltraSku,
} from "../../utils/format";
import { getAdminSkuMeta } from "../../utils/adminSkuMeta";

interface AdminOverviewPageProps {
  overview: AdminOverviewResponse;
  onRefreshUpstream: () => Promise<void>;
  onJumpToOrders: (statusFilter?: AdminOrderStatusFilter | "") => void;
  onJumpToSettings: () => void;
}

export function AdminOverviewPage({
  overview,
  onRefreshUpstream,
  onJumpToOrders,
  onJumpToSettings,
}: AdminOverviewPageProps) {
  const [refreshing, setRefreshing] = useState(false);

  const handleRefresh = async () => {
    setRefreshing(true);
    try {
      await onRefreshUpstream();
    } finally {
      setRefreshing(false);
    }
  };

  const { canboso, counts, skus } = overview;
  const todayPurchases = canboso.today_purchases;
  const manualAttentionCount =
    counts.manual_attention ??
    counts.needs_manual_review +
      counts.delivered_pending_warranty +
      (counts.pending_warranty_ack ?? 0);

  const priorityItems: Array<{
    key: string;
    label: string;
    value: number;
    meta: string;
    status?: AdminOrderStatusFilter | "";
    highlight: "idle" | "purple" | "amber" | "alert";
  }> = [
    {
      key: "dispatched_unused",
      label: "已发出待提货",
      value: counts.dispatched_unused ?? 0,
      meta: "已发给买家，等买家自助提货",
      status: "dispatched_unused",
      highlight: (counts.dispatched_unused ?? 0) > 0 ? "purple" : "idle",
    },
    {
      key: "waiting",
      label: "排队处理中",
      value: counts.waiting_fulfillment,
      meta: "系统自动轮询上游进度（席位开通 / 人工配号队列）",
      status: "waiting_fulfillment",
      highlight: counts.waiting_fulfillment > 0 ? "amber" : "idle",
    },
    {
      key: "review",
      label: "需人工处理",
      value: manualAttentionCount,
      meta: "异常停单、独享待交保修与待你报备",
      status: "manual_attention",
      highlight: manualAttentionCount > 0 ? "alert" : "idle",
    },
    {
      key: "overdue",
      label: "超 24 小时未完",
      value: counts.overdue_24h,
      meta: "点这里排查超时排队单",
      status: "waiting_fulfillment",
      highlight: counts.overdue_24h > 0 ? "amber" : "idle",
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

  return (
    <div className="admin-overview-flow">
      <header className="admin-header admin-header--minimal">
        <div className="admin-header-copy">
          <h1 className="admin-page-title">总览</h1>
          <p className="admin-page-sub">
            实时监控 Canboso 余额与全渠道各规格进价库存，每 20 分钟自动查排队进度。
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

      {canboso.is_low_balance && (
        <div className="callout callout-danger" role="alert">
          <CastoriceIcon name="admin-alert" size={26} className="callout-icon" />
          <div>
            <strong>上游余额偏低：</strong>当前余额 {formatUsd(canboso.balance_usd)}，低于提醒线{" "}
            {formatUsd(canboso.low_balance_threshold_usd)}。余额不够时新单会自动转到「需人工处理」并给你发邮件。
          </div>
        </div>
      )}

      {canboso.error && (
        <div className="callout callout-warning" role="alert">
          <CastoriceIcon name="alert" size={20} className="callout-icon" />
          <div>
            <strong>查上游进价失败：</strong>
            {canboso.error}
          </div>
        </div>
      )}

      <section className="ops-strip" aria-label="上游余额与双规格进价监控">
        <article className="sku-monitor-card sku-monitor-card--balance">
          <div className="row-between">
            <div className="row" style={{ gap: 8 }}>
              <span className="ops-icon-badge" aria-hidden="true">
                <CastoriceIcon name="admin-wallet" size={28} />
              </span>
              <h2 className="card-title" style={{ fontSize: 15 }}>
                Canboso 账户余额
              </h2>
            </div>
            <span className={`badge ${canboso.is_low_balance ? "badge-danger" : "badge-success"}`}>
              {canboso.is_low_balance ? "余额偏低" : "余额充足"}
            </span>
          </div>

          <div
            className="kpi-value ops-balance-figure"
            style={{ color: canboso.is_low_balance ? "var(--down)" : "var(--ink-1)" }}
          >
            {formatUsd(canboso.balance_usd)}
          </div>

          <div className="ops-meta-list">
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
            <div className="ops-meta-row">
              <span className="ops-meta-key">买家提货网址</span>
              <span
                className="mono ops-meta-val ops-meta-url"
                title={overview.public_base_url}
              >
                {overview.public_base_url}
              </span>
            </div>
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
                  style={{ fontSize: 11.5, padding: "2px 8px" }}
                >
                  {overview.telegram_warranty.enabled && overview.telegram_warranty.ready
                    ? "已开启 · 就绪"
                    : overview.telegram_warranty.enabled
                    ? "已开启 · 凭证待补"
                    : "未开启（人工报备模式）"}
                </span>
              </div>
            )}
            {overview.telegram_bot_delivery && (
              <div className="ops-meta-row">
                <span className="ops-meta-key">TG 机器人自动取号</span>
                <span
                  className={`badge ${
                    overview.telegram_bot_delivery.enabled && overview.telegram_bot_delivery.ready
                      ? "badge-success"
                      : overview.telegram_bot_delivery.enabled
                      ? "badge-warning"
                      : "badge-neutral"
                  }`}
                  style={{ fontSize: 11.5, padding: "2px 8px" }}
                >
                  {overview.telegram_bot_delivery.enabled && overview.telegram_bot_delivery.ready
                    ? "已开启 · 就绪"
                    : overview.telegram_bot_delivery.enabled
                    ? "已开启 · 配置待补"
                    : "未开启（手动查单/补录）"}
                </span>
              </div>
            )}
          </div>

          {todayPurchases && (
            <section className="ops-meta-list" aria-labelledby="canboso-today-purchases">
              <h3 id="canboso-today-purchases" className="ops-price-label" style={{ margin: 0 }}>
                今日采购（上海时间）
              </h3>
              <div className="ops-meta-row">
                <span className="ops-meta-key">采购记录合计</span>
                <span className="mono tabular ops-meta-val">
                  {todayPurchases.order_count} 单 · {formatUsd(todayPurchases.gross_usd)}
                </span>
              </div>
              <div className="ops-meta-row">
                <span className="ops-meta-key">其中上游已取消</span>
                <span className="mono tabular ops-meta-val">
                  {todayPurchases.cancelled_count} 单 · {formatUsd(todayPurchases.cancelled_gross_usd)}
                </span>
              </div>
              <p className="ops-price-label" style={{ margin: 0 }}>
                合计包含已取消订单和按报价记账的金额，退款以钱包到账为准。
              </p>
            </section>
          )}
        </article>

        {skus.map((sku) => {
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
            <article key={sku.sku_key} className="sku-monitor-card">
              <div className="row-between">
                <div className="row" style={{ gap: 8 }}>
                  <span
                    className={`sku-tag ${
                      isExclusive ? "sku-tag-exclusive" : "sku-tag-shared"
                    }`}
                  >
                    {getSkuShortLabel(sku.sku_key)}
                  </span>
                  <h2 className="card-title" style={{ fontSize: 14.5 }}>
                    {deliveryModeTitle}
                  </h2>
                </div>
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
                    {sku.price_exceeded ? "超价自动停单" : !sku.is_available ? "上游没货" : "正常可买"}
                  </span>
                  {isNearPriceCap ? (
                    <span className="badge badge-warning">接近熔断</span>
                  ) : null}
                  {isLowStock ? (
                    <span className="badge badge-warning">低库存</span>
                  ) : null}
                </div>
              </div>

              <div className="ops-price-row">
                <div>
                  <div className="ops-price-label">当前进价</div>
                  <span className="kpi-value ops-price-figure">
                    {formatUsd(sku.current_price_usd)}
                  </span>
                </div>
                <span className="ops-price-cap">
                  最高进价上限{" "}
                  <strong className="mono tabular">
                    {sku.max_cost_usd > 0 ? formatUsd(sku.max_cost_usd) : "无上限"}
                  </strong>
                </span>
              </div>

              <div className="price-bar-track" aria-hidden="true">
                <div
                  className={`price-bar-fill ${
                    sku.price_exceeded ? "is-danger" : isNearPriceCap ? "is-warning" : ""
                  }`}
                  style={{ width: `${ratio}%` }}
                />
              </div>

              <div className="ops-meta-list">
                <div className="ops-meta-row">
                  <span className="ops-meta-key">上游库存</span>
                  <span className={`mono tabular ops-meta-val ${isLowStock ? "is-warning" : ""}`}>
                    {sku.available === null ? "充足（不限量）" : `${sku.available} 件`}
                  </span>
                </div>
                <div className="ops-meta-row">
                  <span className="ops-meta-key">在库存余量</span>
                  <span className="mono tabular ops-meta-val">
                    淘宝 {sku.in_stock_codes_taobao ?? sku.unused_codes_taobao} · 16688 {sku.in_stock_codes_16688 ?? sku.unused_codes_16688} · 链动小铺 {sku.in_stock_codes_ldxp ?? sku.unused_codes_ldxp ?? 0}
                  </span>
                </div>
                <div className="ops-meta-row">
                  <span className="ops-meta-key">已发出待提货</span>
                  <span className="mono tabular ops-meta-val">
                    淘宝 {sku.dispatched_unused_codes_taobao ?? 0} · 16688 {sku.dispatched_unused_codes_16688 ?? 0} · 链动小铺 {sku.dispatched_unused_codes_ldxp ?? 0}
                  </span>
                </div>
                <div className="ops-meta-row">
                  <span className="ops-meta-key">16688 商品编号</span>
                  <button
                    type="button"
                    className="ops-inline-link"
                    onClick={onJumpToSettings}
                  >
                    <span className="mono tabular">{sku.goods_no || "还没填 · 去设置"}</span>
                  </button>
                </div>
              </div>
            </article>
          );
        })}
      </section>

      <section className="ops-orders-section" aria-label="订单状态统计">
        <div className="admin-section-bar">
          <h2 className="admin-section-title">订单处理进度</h2>
          <span className="admin-section-hint">
            <CastoriceIcon name="admin-wait" size={19} />
            <span>每 20 分钟自动查进度 · 点卡片看明细</span>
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
              onClick={() => onJumpToOrders(item.status)}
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
    </div>
  );
}
