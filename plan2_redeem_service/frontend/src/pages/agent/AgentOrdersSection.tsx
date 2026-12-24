import { Fragment, useCallback, useEffect, useState } from "react";
import {
  ApiError,
  listAgentLedger,
  listAgentOrders,
  refundAgentOrderUnused,
} from "../../api/agentClient";
import { CastoriceIcon } from "../../components/CastoriceIcon";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { CopyButton } from "../../components/CopyButton";
import { GlassTooltip } from "../../components/GlassTooltip";
import { ToneBadge } from "../../components/StatusBadge";
import { useToast } from "../../components/ToastProvider";
import type {
  AgentAccount,
  AgentCatalogItem,
  AgentOrderCodeItem,
  AgentOrderItem,
  AgentWalletLedgerItem,
} from "../../types/api";
import {
  copyToClipboard,
  downloadTextFile,
  formatDateTime,
  formatFen,
  formatSignedFen,
  getAgentSourceLabel,
  getLedgerEntryLabel,
  getSkuShortLabel,
  getSkuSpecSummary,
  groupBySkuCategory,
} from "../../utils/format";
import { getCodeStatusMeta } from "../../utils/adminFormat";

export type OrdersSubView = "orders" | "ledger";

interface AgentOrdersSectionProps {
  token: string;
  agent: AgentAccount;
  catalog: AgentCatalogItem[];
  initialView: OrdersSubView;
  initialViewVersion?: number;
  onUnauthorized: () => void;
  onBalanceChanged: (nextBalanceFen: number) => void;
}

function buildRedeemUrl(code: string, explicitUrl?: string): string {
  if (explicitUrl && explicitUrl.trim()) return explicitUrl.trim();
  if (typeof window !== "undefined") {
    return `${window.location.origin}/r/${encodeURIComponent(code)}`;
  }
  return `/r/${encodeURIComponent(code)}`;
}

interface OrderCodeStats {
  codeItems: AgentOrderCodeItem[];
  unusedItems: AgentOrderCodeItem[];
  unusedCount: number;
  usedCount: number;
  revokedCount: number;
}

function getOrderCodeStats(order: AgentOrderItem): OrderCodeStats {
  const fallbackStatus =
    order.status === "refunded" || order.status === "revoked" ? "revoked" : "unused";
  const codeItems: AgentOrderCodeItem[] =
    order.code_items && order.code_items.length > 0
      ? order.code_items
      : order.items && order.items.length > 0
      ? order.items
      : order.codes.map((code) => ({
          code,
          status: fallbackStatus,
          redeem_url: buildRedeemUrl(code),
        }));
  const unusedItems = codeItems.filter((item) => item.status === "unused");
  const revokedCount = codeItems.filter((item) => item.status === "revoked").length;
  const usedCount = codeItems.filter(
    (item) => item.status !== "unused" && item.status !== "revoked"
  ).length;
  const unusedCount =
    codeItems.length > 0
      ? unusedItems.length
      : typeof order.unused_count === "number"
      ? order.unused_count
      : 0;
  return { codeItems, unusedItems, unusedCount, usedCount, revokedCount };
}

function buildOrderDeliverySpeech(order: AgentOrderItem, aftersaleTip: string): string {
  const { codeItems, unusedItems } = getOrderCodeStats(order);
  if (unusedItems.length === 0) {
    return "";
  }
  if (
    order.delivery_message &&
    order.delivery_message.trim() &&
    unusedItems.length === codeItems.length
  ) {
    return order.delivery_message.trim();
  }
  const title = order.sku_title || getSkuShortLabel(order.sku_key);
  const lines = unusedItems.map(
    (item) => `兑换码：${item.code}\n提货链接：${buildRedeemUrl(item.code, item.redeem_url)}`
  );
  const parts = [
    `【${title}】自助提货信息：`,
    lines.join("\n\n"),
    "打开上方提货链接即可按页面指引自助完成领取。",
  ];
  if (aftersaleTip.trim()) {
    parts.push(aftersaleTip.trim());
  }
  return parts.join("\n");
}

function buildOrderExportWithUrl(order: AgentOrderItem): string {
  const { unusedItems } = getOrderCodeStats(order);
  return unusedItems
    .map((item) => `提货链接：${buildRedeemUrl(item.code, item.redeem_url)} | 兑换码：${item.code}`)
    .join("\n");
}

function buildOrderExportCodeOnly(order: AgentOrderItem): string {
  const { unusedItems } = getOrderCodeStats(order);
  return unusedItems.map((item) => item.code).join("\n");
}

function buildOrderExportLdxp(order: AgentOrderItem): string {
  const { unusedItems } = getOrderCodeStats(order);
  return unusedItems
    .map((item) => `${item.code} ${buildRedeemUrl(item.code, item.redeem_url)}`)
    .join("\n");
}

function getOrderStatusMeta(status: string): {
  label: string;
  tone: "success" | "warning" | "danger" | "info" | "neutral";
} {
  switch (status) {
    case "completed":
    case "fulfilled":
    case "paid":
      return { label: "已出码", tone: "success" };
    case "partial_refunded":
      return { label: "部分退回", tone: "warning" };
    case "refunded":
    case "revoked":
      return { label: "已全额退回", tone: "neutral" };
    case "failed":
      return { label: "失败", tone: "danger" };
    default:
      return { label: status || "处理中", tone: "info" };
  }
}

const CSV_FORMULA_PREFIX_RE = /^[=+\-@\t\r]/;
const CSV_PLAIN_NEGATIVE_NUMBER_RE = /^-\d+(?:\.\d+)?$/;

function escapeCsvCell(value: unknown): string {
  const rawText = value === null || value === undefined ? "" : String(value);
  const safeText =
    CSV_FORMULA_PREFIX_RE.test(rawText) && !CSV_PLAIN_NEGATIVE_NUMBER_RE.test(rawText)
      ? `'${rawText}`
      : rawText;
  if (/[",\r\n]/.test(safeText)) {
    return `"${safeText.replace(/"/g, '""')}"`;
  }
  return safeText;
}

function buildCsvContent(headers: string[], rows: Array<Array<unknown>>): string {
  const lines = [
    headers.map(escapeCsvCell).join(","),
    ...rows.map((row) => row.map(escapeCsvCell).join(",")),
  ];
  return `\uFEFF${lines.join("\r\n")}\r\n`;
}

function formatExportStamp(): string {
  const now = new Date();
  return [
    now.getFullYear(),
    String(now.getMonth() + 1).padStart(2, "0"),
    String(now.getDate()).padStart(2, "0"),
    String(now.getHours()).padStart(2, "0"),
    String(now.getMinutes()).padStart(2, "0"),
  ].join("");
}

export function AgentOrdersSection({
  token,
  agent,
  catalog,
  initialView,
  initialViewVersion = 0,
  onUnauthorized,
  onBalanceChanged,
}: AgentOrdersSectionProps) {
  const { pushToast } = useToast();
  const [subView, setSubView] = useState<OrdersSubView>(initialView);

  const [ordersList, setOrdersList] = useState<AgentOrderItem[]>([]);
  const [ordersTotal, setOrdersTotal] = useState(0);
  const [ordersLoading, setOrdersLoading] = useState(false);
  const [ordersSearch, setOrdersSearch] = useState("");
  const [ordersStatusFilter, setOrdersStatusFilter] = useState("");
  const [ordersSkuFilter, setOrdersSkuFilter] = useState("");
  const [ordersPage, setOrdersPage] = useState(1);
  const [ordersPageSize, setOrdersPageSize] = useState(20);
  const [exportingOrdersCsv, setExportingOrdersCsv] = useState(false);
  const [expandedOrderId, setExpandedOrderId] = useState<string | null>(null);

  const [ledgerList, setLedgerList] = useState<AgentWalletLedgerItem[]>([]);
  const [ledgerTotal, setLedgerTotal] = useState(0);
  const [ledgerLoading, setLedgerLoading] = useState(false);
  const [ledgerTypeFilter, setLedgerTypeFilter] = useState("");
  const [ledgerPage, setLedgerPage] = useState(1);
  const [ledgerPageSize, setLedgerPageSize] = useState(25);
  const [exportingLedgerCsv, setExportingLedgerCsv] = useState(false);

  const [refundTarget, setRefundTarget] = useState<AgentOrderItem | null>(null);
  const [refundNote, setRefundNote] = useState("");
  const [refunding, setRefunding] = useState(false);
  const [refundError, setRefundError] = useState<string | null>(null);

  useEffect(() => {
    setSubView(initialView);
  }, [initialView, initialViewVersion]);

  useEffect(() => {
    setOrdersPage(1);
    setExpandedOrderId(null);
  }, [ordersSearch, ordersStatusFilter, ordersSkuFilter, ordersPageSize]);

  useEffect(() => {
    setLedgerPage(1);
  }, [ledgerTypeFilter, ledgerPageSize]);

  const loadOrders = useCallback(async () => {
    setOrdersLoading(true);
    try {
      const res = await listAgentOrders(token, {
        q: ordersSearch.trim() || undefined,
        status: ordersStatusFilter || undefined,
        sku_key: ordersSkuFilter || undefined,
        limit: ordersPageSize,
        offset: (ordersPage - 1) * ordersPageSize,
      });
      setOrdersList(res.items ?? []);
      setOrdersTotal(res.total ?? (res.items?.length ?? 0));
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      pushToast(caught instanceof ApiError ? caught.message : "加载提货订单失败", "error");
    } finally {
      setOrdersLoading(false);
    }
  }, [
    token,
    ordersSearch,
    ordersStatusFilter,
    ordersSkuFilter,
    ordersPage,
    ordersPageSize,
    onUnauthorized,
    pushToast,
  ]);

  const loadLedger = useCallback(async () => {
    setLedgerLoading(true);
    try {
      const res = await listAgentLedger(token, {
        entry_type: ledgerTypeFilter || undefined,
        limit: ledgerPageSize,
        offset: (ledgerPage - 1) * ledgerPageSize,
      });
      setLedgerList(res.items ?? []);
      setLedgerTotal(res.total ?? (res.items?.length ?? 0));
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      pushToast(caught instanceof ApiError ? caught.message : "加载钱包流水失败", "error");
    } finally {
      setLedgerLoading(false);
    }
  }, [token, ledgerTypeFilter, ledgerPage, ledgerPageSize, onUnauthorized, pushToast]);

  useEffect(() => {
    if (subView === "orders") {
      void loadOrders();
    } else {
      void loadLedger();
    }
  }, [subView, loadOrders, loadLedger]);

  const ordersTotalPages = Math.max(1, Math.ceil(ordersTotal / ordersPageSize));
  const ledgerTotalPages = Math.max(1, Math.ceil(ledgerTotal / ledgerPageSize));

  useEffect(() => {
    if (ordersPage > ordersTotalPages) {
      setOrdersPage(ordersTotalPages);
    }
  }, [ordersPage, ordersTotalPages]);

  useEffect(() => {
    if (ledgerPage > ledgerTotalPages) {
      setLedgerPage(ledgerTotalPages);
    }
  }, [ledgerPage, ledgerTotalPages]);

  const handleExportOrdersCsv = async () => {
    setExportingOrdersCsv(true);
    try {
      const maxExportRows = 500;
      const chunkSize = 100;
      const collected: AgentOrderItem[] = [];
      let totalExpected = ordersTotal;

      if (ordersTotal > 0 && ordersTotal <= ordersList.length && ordersPage === 1) {
        collected.push(...ordersList);
      } else {
        let offset = 0;
        while (collected.length < maxExportRows) {
          const res = await listAgentOrders(token, {
            q: ordersSearch.trim() || undefined,
            status: ordersStatusFilter || undefined,
            sku_key: ordersSkuFilter || undefined,
            limit: Math.min(chunkSize, maxExportRows - collected.length),
            offset,
          });
          const batch = res.items ?? [];
          totalExpected = res.total ?? collected.length + batch.length;
          collected.push(...batch);
          offset += batch.length;
          if (batch.length < chunkSize || collected.length >= totalExpected) {
            break;
          }
        }
      }

      if (collected.length === 0) {
        pushToast("当前筛选条件下暂无可导出的订单", "info");
        return;
      }

      const csv = buildCsvContent(
        [
          "创建时间",
          "订单号",
          "外部单号",
          "商品名称",
          "SKU编码",
          "数量",
          "来源",
          "单价(元)",
          "实付总额(元)",
          "已退总额(元)",
          "状态",
          "未使用数",
          "已领/处理中数",
          "已作废数",
          "兑换码列表",
          "备注",
        ],
        collected.map((order) => {
          const qty = order.qty ?? order.quantity ?? order.codes.length;
          const stats = getOrderCodeStats(order);
          return [
            formatDateTime(order.created_at),
            order.order_no || order.agent_order_id,
            order.out_trade_no || order.external_order_id || "",
            order.sku_title || getSkuShortLabel(order.sku_key),
            order.sku_key,
            qty,
            getAgentSourceLabel(order.source),
            (order.unit_price_fen / 100).toFixed(2),
            (order.total_fen / 100).toFixed(2),
            ((order.refunded_fen ?? 0) / 100).toFixed(2),
            getOrderStatusMeta(order.status).label,
            stats.unusedCount,
            stats.usedCount,
            stats.revokedCount,
            stats.codeItems.map((item) => item.code).join(" | "),
            order.note || order.remark || "",
          ];
        })
      );
      downloadTextFile(`agent-orders-${agent.username}-${formatExportStamp()}.csv`, csv);
      pushToast(
        totalExpected > maxExportRows
          ? `已导出前 ${collected.length} 条订单（单次导出上限 ${maxExportRows} 条，可加筛选条件分批导出）`
          : `已导出 ${collected.length} 条提货订单 CSV`,
        "success"
      );
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      pushToast(caught instanceof ApiError ? caught.message : "导出订单 CSV 失败", "error");
    } finally {
      setExportingOrdersCsv(false);
    }
  };

  const handleExportLedgerCsv = async () => {
    setExportingLedgerCsv(true);
    try {
      const maxExportRows = 500;
      const chunkSize = 100;
      const collected: AgentWalletLedgerItem[] = [];
      let totalExpected = ledgerTotal;

      if (ledgerTotal > 0 && ledgerTotal <= ledgerList.length && ledgerPage === 1) {
        collected.push(...ledgerList);
      } else {
        let offset = 0;
        while (collected.length < maxExportRows) {
          const res = await listAgentLedger(token, {
            entry_type: ledgerTypeFilter || undefined,
            limit: Math.min(chunkSize, maxExportRows - collected.length),
            offset,
          });
          const batch = res.items ?? [];
          totalExpected = res.total ?? collected.length + batch.length;
          collected.push(...batch);
          offset += batch.length;
          if (batch.length < chunkSize || collected.length >= totalExpected) {
            break;
          }
        }
      }

      if (collected.length === 0) {
        pushToast("当前筛选条件下暂无可导出的钱包流水", "info");
        return;
      }

      const csv = buildCsvContent(
        [
          "时间",
          "收支类型",
          "变动金额(元)",
          "变动前余额(元)",
          "变动后余额(元)",
          "流水号/关联单号",
          "备注",
        ],
        collected.map((entry) => [
          formatDateTime(entry.created_at),
          getLedgerEntryLabel(entry.entry_type).label,
          (entry.delta_fen / 100).toFixed(2),
          (entry.balance_before_fen / 100).toFixed(2),
          (entry.balance_after_fen / 100).toFixed(2),
          entry.ref_no || entry.related_order_no || entry.related_order_id || "",
          entry.note || "",
        ])
      );
      downloadTextFile(`agent-ledger-${agent.username}-${formatExportStamp()}.csv`, csv);
      pushToast(
        totalExpected > maxExportRows
          ? `已导出前 ${collected.length} 条流水（单次导出上限 ${maxExportRows} 条）`
          : `已导出 ${collected.length} 条钱包流水 CSV`,
        "success"
      );
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      pushToast(caught instanceof ApiError ? caught.message : "导出流水 CSV 失败", "error");
    } finally {
      setExportingLedgerCsv(false);
    }
  };

  const handleCopyText = async (text: string, successText: string) => {
    const ok = await copyToClipboard(text);
    pushToast(ok ? successText : "复制失败，请手动选中复制", ok ? "success" : "error");
  };

  const handleConfirmRefundUnused = async () => {
    if (!refundTarget) return;
    setRefunding(true);
    setRefundError(null);
    try {
      const res = await refundAgentOrderUnused(
        token,
        refundTarget.agent_order_id,
        refundNote.trim()
      );
      setRefundTarget(null);
      setRefundNote("");
      setRefundError(null);
      onBalanceChanged(res.balance_after_fen);
      pushToast(
        `已作废 ${res.refunded_codes.length} 张未使用兑换码，退回 ${formatFen(
          res.refunded_fen
        )} 至钱包`,
        "success"
      );
      await Promise.all([loadOrders(), loadLedger()]);
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      const message = caught instanceof ApiError ? caught.message : "退回未用码失败";
      setRefundError(message);
      pushToast(message, "error");
    } finally {
      setRefunding(false);
    }
  };

  const aftersaleTip = agent.custom_aftersales_tip ?? agent.custom_aftersale_hint ?? "";
  const refundTargetUnusedCount = refundTarget ? getOrderCodeStats(refundTarget).unusedCount : 0;
  const refundTargetEstFen = refundTarget
    ? refundTargetUnusedCount * refundTarget.unit_price_fen
    : 0;
  const activeOrderFilterCount =
    (ordersSearch.trim() ? 1 : 0) +
    (ordersStatusFilter ? 1 : 0) +
    (ordersSkuFilter ? 1 : 0);
  const resetOrderFilters = () => {
    setOrdersSearch("");
    setOrdersStatusFilter("");
    setOrdersSkuFilter("");
    setOrdersPage(1);
  };

  return (
    <div className="stack">
      <header className="admin-header admin-header--minimal ops-page-header">
        <div>
          <h1 className="admin-title">订单与钱包账单</h1>
          <p className="admin-sub">
            实时看每张兑换码有没有被领走、重复制发货话术、作废未用码原路退回钱包，每笔收支清清楚楚
          </p>
        </div>
        <div className="ops-subtabs" role="tablist" aria-label="订单与账单切换">
          <button
            type="button"
            role="tab"
            aria-selected={subView === "orders"}
            className={`ops-subtab ${subView === "orders" ? "is-active" : ""}`}
            onClick={() => setSubView("orders")}
          >
            <span>我的提货订单</span>
            <span className="ops-subtab-count">{ordersTotal}</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={subView === "ledger"}
            className={`ops-subtab ${subView === "ledger" ? "is-active" : ""}`}
            onClick={() => setSubView("ledger")}
          >
            <span>钱包收支流水</span>
            <span className="ops-subtab-count">{ledgerTotal}</span>
          </button>
        </div>
      </header>

      {subView === "orders" ? (
        <div className="stack-sm">
          <div className="ops-orders-filter-bar">
            <div className="ops-orders-filter-row ops-orders-filter-row--controls">
              <input
                type="search"
                className="input ops-orders-search"
                placeholder="搜索订单号、外部单号或兑换码..."
                value={ordersSearch}
                onChange={(event) => setOrdersSearch(event.target.value)}
              />
              <select
                className="select"
                aria-label="筛选订单状态"
                value={ordersStatusFilter}
                onChange={(event) => setOrdersStatusFilter(event.target.value)}
              >
                <option value="">全部状态</option>
                <option value="fulfilled">已出码</option>
                <option value="partial_refunded">部分退回</option>
                <option value="refunded">已全额退回</option>
              </select>
              <select
                className="select"
                aria-label="筛选商品规格"
                value={ordersSkuFilter}
                onChange={(event) => setOrdersSkuFilter(event.target.value)}
              >
                <option value="">全部商品</option>
                {groupBySkuCategory(catalog, (item) => item.sku_key).map((group) => (
                  <optgroup key={group.category} label={group.label}>
                    {group.items.map((item) => (
                      <option key={item.sku_key} value={item.sku_key}>
                        {getSkuShortLabel(item.sku_key)}
                      </option>
                    ))}
                  </optgroup>
                ))}
              </select>
            </div>
            <div className="ops-orders-filter-row ops-orders-filter-row--meta">
              <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                <span className="ops-tabular">
                  共 <strong>{ordersTotal}</strong> 笔提货订单
                </span>
                {activeOrderFilterCount > 0 && (
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={resetOrderFilters}
                  >
                    清除筛选 ({activeOrderFilterCount})
                  </button>
                )}
              </div>
              <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={ordersLoading}
                  onClick={() => void loadOrders()}
                >
                  <CastoriceIcon name="refresh" size={15} spin={ordersLoading} />
                  <span>刷新</span>
                </button>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={exportingOrdersCsv || ordersTotal === 0}
                  onClick={() => void handleExportOrdersCsv()}
                >
                  <CastoriceIcon name="download" size={15} />
                  <span>{exportingOrdersCsv ? "导出中..." : "导出 CSV"}</span>
                </button>
              </div>
            </div>
          </div>

          <section className="card ops-card stack-sm">
          <div className="ops-table-wrap">
            <table className="ops-table">
              <thead>
                <tr>
                  <th>时间 / 订单号</th>
                  <th>商品与数量</th>
                  <th>来源</th>
                  <th>实付 / 已退</th>
                  <th>状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {ordersLoading && ordersList.length === 0 ? (
                  <tr>
                    <td colSpan={6}>
                      <div className="ops-empty-state">
                        <CastoriceIcon name="refresh" size={20} spin />
                        <span>正在加载提货订单...</span>
                      </div>
                    </td>
                  </tr>
                ) : ordersList.length === 0 ? (
                  <tr>
                    <td colSpan={6}>
                      <div className="ops-empty-state">
                        <p className="ops-empty-state-title">暂无符合条件的提货订单</p>
                        <span>
                          {activeOrderFilterCount > 0
                            ? "尝试清空搜索词或调整筛选条件查看全部记录"
                            : "前往「手动提货台」或通过 OpenAPI 下单后，订单会实时同步到此列表"}
                        </span>
                        {activeOrderFilterCount > 0 && (
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            onClick={resetOrderFilters}
                          >
                            重置筛选条件
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ) : (
                  ordersList.map((order) => {
                    const isExpanded = expandedOrderId === order.agent_order_id;
                    const qty = order.qty ?? order.quantity ?? order.codes.length;
                    const statusMeta = getOrderStatusMeta(order.status);
                    const { codeItems, unusedCount, usedCount, revokedCount } =
                      getOrderCodeStats(order);
                    const canSelfRefund =
                      Boolean(agent.allow_self_refund_unused) && unusedCount > 0;
                    const extNo = order.out_trade_no || order.external_order_id;
                    const noUnusedTitle = "当前订单已没有未使用的有效码";
                    return (
                      <Fragment key={order.agent_order_id}>
                        <tr>
                          <td>
                            <div className="stack-xs">
                              <span className="ops-code-cell">
                                <code className="ops-code-pill">
                                  {order.order_no || order.agent_order_id}
                                </code>
                                <CopyButton
                                  text={order.order_no || order.agent_order_id}
                                  label="复制"
                                  variant="ghost"
                                  toastMessage={`已复制单号 ${order.order_no || order.agent_order_id}`}
                                />
                              </span>
                              <span className="field-hint">
                                {formatDateTime(order.created_at)}
                              </span>
                              {extNo && <span className="field-hint mono">外部：{extNo}</span>}
                            </div>
                          </td>
                          <td>
                            <div className="stack-xs">
                              <strong>{getSkuShortLabel(order.sku_key)}</strong>
                              {(() => {
                                const spec = getSkuSpecSummary(order.sku_key, order.sku_title);
                                return spec ? <span className="field-hint">{spec}</span> : null;
                              })()}
                              <span className="field-hint">
                                {qty} 张 · 单价 {formatFen(order.unit_price_fen)}
                              </span>
                              <span className="field-hint">
                                未用 {unusedCount} · 已领 {usedCount} · 已退 {revokedCount}
                              </span>
                            </div>
                          </td>
                          <td>
                            <span className="agent-mini-chip">
                              {getAgentSourceLabel(order.source)}
                            </span>
                          </td>
                          <td>
                            <div className="stack-xs">
                              <strong>{formatFen(order.total_fen)}</strong>
                              {(order.refunded_fen ?? 0) > 0 && (
                                <span className="field-hint">
                                  已退 {formatFen(order.refunded_fen)}
                                </span>
                              )}
                            </div>
                          </td>
                          <td>
                            <ToneBadge tone={statusMeta.tone} label={statusMeta.label} />
                          </td>
                          <td>
                            <div className="agent-action-group">
                              <button
                                type="button"
                                className="btn btn-secondary btn-sm"
                                onClick={() =>
                                  setExpandedOrderId(isExpanded ? null : order.agent_order_id)
                                }
                              >
                                <span>{isExpanded ? "收起明细" : "查看卡密"}</span>
                              </button>
                              <GlassTooltip
                                content={
                                  unusedCount === 0
                                    ? noUnusedTitle
                                    : `仅复制 ${unusedCount} 张未使用有效码话术`
                                }
                              >
                                <button
                                  type="button"
                                  className="btn btn-ghost btn-sm"
                                  disabled={unusedCount === 0}
                                  onClick={() =>
                                    void handleCopyText(
                                      buildOrderDeliverySpeech(order, aftersaleTip),
                                      `已复制 ${unusedCount} 张未使用有效码话术`
                                    )
                                  }
                                >
                                  <span>
                                    {unusedCount > 0 ? `复制话术 (${unusedCount})` : "无未用码"}
                                  </span>
                                </button>
                              </GlassTooltip>
                              {canSelfRefund && (
                                <button
                                  type="button"
                                  className="btn btn-warm btn-sm"
                                  onClick={() => {
                                    setRefundTarget(order);
                                    setRefundNote("");
                                    setRefundError(null);
                                  }}
                                >
                                  <span>退未用码 ({unusedCount})</span>
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                        {isExpanded && (
                          <tr className="agent-expand-row">
                            <td colSpan={6}>
                              <div className="stack-sm" style={{ padding: "8px 4px" }}>
                                <div className="row-between">
                                  <div className="stack-xs">
                                    <strong>
                                      本单兑换码实时状态（共 {codeItems.length} 张 · 未用{" "}
                                      {unusedCount} · 已领 {usedCount} · 已退 {revokedCount}）
                                    </strong>
                                    <span className="field-hint">
                                      {unusedCount === 0
                                        ? "当前订单已没有未使用的有效码，批量复制与 TXT 导出已禁用（防止误发已用/已退卡密）。"
                                        : unusedCount < codeItems.length
                                        ? `所有批量复制与 TXT 导出默认仅包含 ${unusedCount} 张未使用有效码，已自动过滤已领/已退卡密。`
                                        : `批量复制与 TXT 导出将包含全部 ${unusedCount} 张未使用有效码。`}
                                    </span>
                                  </div>
                                  <div className="row" style={{ flexWrap: "wrap", gap: 6 }}>
                                    <GlassTooltip content={unusedCount === 0 ? noUnusedTitle : null}>
                                      <button
                                        type="button"
                                        className="btn btn-primary btn-sm"
                                        disabled={unusedCount === 0}
                                        onClick={() =>
                                          void handleCopyText(
                                            buildOrderDeliverySpeech(order, aftersaleTip),
                                            `已复制 ${unusedCount} 张未使用有效码发货话术`
                                          )
                                        }
                                      >
                                        <span>复制发货话术 ({unusedCount})</span>
                                      </button>
                                    </GlassTooltip>
                                    <GlassTooltip content={unusedCount === 0 ? noUnusedTitle : null}>
                                      <button
                                        type="button"
                                        className="btn btn-secondary btn-sm"
                                        disabled={unusedCount === 0}
                                        onClick={() =>
                                          void handleCopyText(
                                            buildOrderExportWithUrl(order),
                                            `已复制 ${unusedCount} 张未使用兑换码和提货链接`
                                          )
                                        }
                                      >
                                        <span>复制码+链接 ({unusedCount})</span>
                                      </button>
                                    </GlassTooltip>
                                    <GlassTooltip content={unusedCount === 0 ? noUnusedTitle : null}>
                                      <button
                                        type="button"
                                        className="btn btn-secondary btn-sm"
                                        disabled={unusedCount === 0}
                                        onClick={() =>
                                          void handleCopyText(
                                            buildOrderExportCodeOnly(order),
                                            `已复制 ${unusedCount} 张未使用纯兑换码`
                                          )
                                        }
                                      >
                                        <span>仅复制兑换码 ({unusedCount})</span>
                                      </button>
                                    </GlassTooltip>
                                    <GlassTooltip content={unusedCount === 0 ? noUnusedTitle : null}>
                                      <button
                                        type="button"
                                        className="btn btn-secondary btn-sm"
                                        disabled={unusedCount === 0}
                                        onClick={() =>
                                          void handleCopyText(
                                            buildOrderExportLdxp(order),
                                            `已复制 ${unusedCount} 张链动小铺直粘格式`
                                          )
                                        }
                                      >
                                        <span>复制链动小铺直粘 ({unusedCount})</span>
                                      </button>
                                    </GlassTooltip>
                                    <GlassTooltip content={unusedCount === 0 ? noUnusedTitle : null}>
                                      <button
                                        type="button"
                                        className="btn btn-secondary btn-sm"
                                        disabled={unusedCount === 0}
                                        onClick={() => {
                                          const orderNo = order.order_no || order.agent_order_id;
                                          downloadTextFile(
                                            `${order.sku_key}-${orderNo}-unused.txt`,
                                            buildOrderDeliverySpeech(order, aftersaleTip)
                                          );
                                          pushToast(
                                            `已下载 ${unusedCount} 张未使用有效码 TXT`,
                                            "success"
                                          );
                                        }}
                                      >
                                        <CastoriceIcon name="download" size={14} />
                                        <span>下载 TXT ({unusedCount})</span>
                                      </button>
                                    </GlassTooltip>
                                  </div>
                                </div>

                                <div className="agent-order-codes-grid">
                                  {codeItems.map((codeItem) => {
                                    const codeMeta = getCodeStatusMeta(codeItem.status);
                                    const redeemUrl = buildRedeemUrl(
                                      codeItem.code,
                                      codeItem.redeem_url
                                    );
                                    return (
                                      <div
                                        key={codeItem.code}
                                        className="inset-panel agent-order-code-card"
                                      >
                                        <div className="row-between">
                                          <span className="ops-code-cell">
                                            <code className="ops-code-pill">{codeItem.code}</code>
                                            <CopyButton
                                              text={codeItem.code}
                                              label="复制码"
                                              variant="ghost"
                                              toastMessage={`已复制兑换码 ${codeItem.code}`}
                                            />
                                          </span>
                                          <ToneBadge
                                            tone={codeMeta.tone}
                                            label={codeMeta.label}
                                          />
                                        </div>
                                        <div className="row-between" style={{ marginTop: 6 }}>
                                          <span className="field-hint">
                                            {codeItem.buyer_email_masked
                                              ? `买家：${codeItem.buyer_email_masked}`
                                              : codeItem.updated_at
                                              ? `更新：${formatDateTime(codeItem.updated_at)}`
                                              : "等买家自助提货"}
                                          </span>
                                          <CopyButton
                                            text={redeemUrl}
                                            label="复制链接"
                                            variant="ghost"
                                            toastMessage={`已复制 ${codeItem.code} 提货链接`}
                                          />
                                        </div>
                                      </div>
                                    );
                                  })}
                                </div>

                                {(order.note || order.remark) && (
                                  <div className="field-hint">
                                    备注：{order.note || order.remark}
                                  </div>
                                )}
                              </div>
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          <div className="agent-pagination-bar">
            <div className="field-hint">
              第 <strong>{ordersPage}</strong> / {ordersTotalPages} 页 · 共{" "}
              <strong>{ordersTotal}</strong> 条订单
              {ordersTotal > 0 && (
                <span>
                  （当前显示 {(ordersPage - 1) * ordersPageSize + 1}–
                  {Math.min(ordersPage * ordersPageSize, ordersTotal)}）
                </span>
              )}
            </div>
            <div className="agent-pagination-controls">
              <select
                aria-label="每页显示订单条数"
                className="select agent-page-size-select"
                value={ordersPageSize}
                onChange={(event) => setOrdersPageSize(Number(event.target.value))}
              >
                <option value={20}>20 条/页</option>
                <option value={50}>50 条/页</option>
                <option value={100}>100 条/页</option>
              </select>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={ordersLoading || ordersPage <= 1}
                onClick={() => setOrdersPage((prev) => Math.max(1, prev - 1))}
              >
                上一页
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={ordersLoading || ordersPage >= ordersTotalPages}
                onClick={() => setOrdersPage((prev) => Math.min(ordersTotalPages, prev + 1))}
              >
                下一页
              </button>
            </div>
          </div>
        </section>
        </div>
      ) : (
        <div className="stack-sm">
          <div className="ops-orders-filter-bar">
            <div className="ops-orders-filter-row ops-orders-filter-row--controls">
              <select
                className="select"
                aria-label="筛选流水类型"
                style={{ maxWidth: 200 }}
                value={ledgerTypeFilter}
                onChange={(event) => setLedgerTypeFilter(event.target.value)}
              >
                <option value="">全部收支类型</option>
                <option value="recharge">收款充值</option>
                <option value="debit">提货扣款</option>
                <option value="refund">未用退回</option>
                <option value="adjust_credit">人工补差</option>
                <option value="adjust_debit">人工扣减</option>
              </select>
              <div className="row" style={{ gap: 8, marginLeft: "auto", flexWrap: "wrap" }}>
                <span className="field-hint ops-tabular">
                  共 <strong>{ledgerTotal}</strong> 条收支记录
                </span>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={ledgerLoading}
                  onClick={() => void loadLedger()}
                >
                  <CastoriceIcon name="refresh" size={15} spin={ledgerLoading} />
                  <span>刷新流水</span>
                </button>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={exportingLedgerCsv || ledgerTotal === 0}
                  onClick={() => void handleExportLedgerCsv()}
                >
                  <CastoriceIcon name="download" size={15} />
                  <span>{exportingLedgerCsv ? "导出中..." : "导出流水 CSV"}</span>
                </button>
              </div>
            </div>
          </div>

          <section className="card ops-card stack-sm">
          <div className="ops-table-wrap">
            <table className="ops-table">
              <thead>
                <tr>
                  <th>时间</th>
                  <th>类型</th>
                  <th>变动金额</th>
                  <th>变动前 → 变动后</th>
                  <th>流水号 / 关联单号</th>
                  <th>备注</th>
                </tr>
              </thead>
              <tbody>
                {ledgerLoading && ledgerList.length === 0 ? (
                  <tr>
                    <td colSpan={6}>
                      <div className="ops-empty-state">
                        <CastoriceIcon name="refresh" size={20} spin />
                        <span>正在加载钱包收支流水...</span>
                      </div>
                    </td>
                  </tr>
                ) : ledgerList.length === 0 ? (
                  <tr>
                    <td colSpan={6}>
                      <div className="ops-empty-state">
                        <p className="ops-empty-state-title">暂无钱包收支记录</p>
                        <span>充值入账、下单扣款与未用码退回记录将实时展示在此处</span>
                      </div>
                    </td>
                  </tr>
                ) : (
                  ledgerList.map((entry) => {
                    const meta = getLedgerEntryLabel(entry.entry_type);
                    return (
                      <tr key={entry.ledger_id}>
                        <td>{formatDateTime(entry.created_at)}</td>
                        <td>
                          <ToneBadge tone={meta.tone} label={meta.label} />
                        </td>
                        <td>
                          <strong
                            className={
                              entry.delta_fen >= 0 ? "agent-delta-pos" : "agent-delta-neg"
                            }
                          >
                            {formatSignedFen(entry.delta_fen)}
                          </strong>
                        </td>
                        <td className="mono">
                          {formatFen(entry.balance_before_fen)} →{" "}
                          <strong>{formatFen(entry.balance_after_fen)}</strong>
                        </td>
                        <td className="mono">
                          {entry.ref_no ||
                            entry.related_order_no ||
                            entry.related_order_id ||
                            "-"}
                        </td>
                        <td>{entry.note || "-"}</td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          <div className="agent-pagination-bar">
            <div className="field-hint">
              第 <strong>{ledgerPage}</strong> / {ledgerTotalPages} 页 · 共{" "}
              <strong>{ledgerTotal}</strong> 条流水
              {ledgerTotal > 0 && (
                <span>
                  （当前显示 {(ledgerPage - 1) * ledgerPageSize + 1}–
                  {Math.min(ledgerPage * ledgerPageSize, ledgerTotal)}）
                </span>
              )}
            </div>
            <div className="agent-pagination-controls">
              <select
                aria-label="每页显示流水条数"
                className="select agent-page-size-select"
                value={ledgerPageSize}
                onChange={(event) => setLedgerPageSize(Number(event.target.value))}
              >
                <option value={25}>25 条/页</option>
                <option value={50}>50 条/页</option>
                <option value={100}>100 条/页</option>
              </select>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={ledgerLoading || ledgerPage <= 1}
                onClick={() => setLedgerPage((prev) => Math.max(1, prev - 1))}
              >
                上一页
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={ledgerLoading || ledgerPage >= ledgerTotalPages}
                onClick={() => setLedgerPage((prev) => Math.min(ledgerTotalPages, prev + 1))}
              >
                下一页
              </button>
            </div>
          </div>
        </section>
        </div>
      )}

      <ConfirmDialog
        open={Boolean(refundTarget)}
        title="确认作废未使用兑换码并退回余额？"
        confirmLabel={`确认作废并退回 ${formatFen(refundTargetEstFen)}`}
        confirmVariant="danger"
        busy={refunding}
        errorMessage={refundError}
        onConfirm={handleConfirmRefundUnused}
        onClose={() => {
          if (!refunding) {
            setRefundTarget(null);
            setRefundNote("");
            setRefundError(null);
          }
        }}
      >
        {refundTarget && (
          <div className="stack-sm">
            <p>
              订单{" "}
              <code className="mono">
                {refundTarget.order_no || refundTarget.agent_order_id}
              </code>{" "}
              当前还有 <strong>{refundTargetUnusedCount} 张</strong> 未兑换（unused）卡密。
            </p>
            <p className="field-hint">
              确认后这些未用码将立刻作废不可再使用，按原单拿货价预计原路退回{" "}
              <strong>{formatFen(refundTargetEstFen)}</strong> 至你的代理钱包（已经领走或发货中的码会自动跳过）。
            </p>
            <div className="field-group">
              <label className="field-label" htmlFor="agent-refund-note">
                <span>退回原因（可选）</span>
              </label>
              <input
                id="agent-refund-note"
                type="text"
                className="input"
                placeholder="例如：买家取消订单 / 链动小铺调价退库"
                value={refundNote}
                onChange={(event) => setRefundNote(event.target.value)}
              />
            </div>
          </div>
        )}
      </ConfirmDialog>
    </div>
  );
}
