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
  const [expandedOrderId, setExpandedOrderId] = useState<string | null>(null);

  const [ledgerList, setLedgerList] = useState<AgentWalletLedgerItem[]>([]);
  const [ledgerTotal, setLedgerTotal] = useState(0);
  const [ledgerLoading, setLedgerLoading] = useState(false);
  const [ledgerTypeFilter, setLedgerTypeFilter] = useState("");

  const [refundTarget, setRefundTarget] = useState<AgentOrderItem | null>(null);
  const [refundNote, setRefundNote] = useState("");
  const [refunding, setRefunding] = useState(false);
  const [refundError, setRefundError] = useState<string | null>(null);

  useEffect(() => {
    setSubView(initialView);
  }, [initialView, initialViewVersion]);

  const loadOrders = useCallback(async () => {
    setOrdersLoading(true);
    try {
      const res = await listAgentOrders(token, {
        q: ordersSearch.trim() || undefined,
        status: ordersStatusFilter || undefined,
        sku_key: ordersSkuFilter || undefined,
        limit: 40,
        offset: 0,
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
  }, [token, ordersSearch, ordersStatusFilter, ordersSkuFilter, onUnauthorized, pushToast]);

  const loadLedger = useCallback(async () => {
    setLedgerLoading(true);
    try {
      const res = await listAgentLedger(token, {
        entry_type: ledgerTypeFilter || undefined,
        limit: 50,
        offset: 0,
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
  }, [token, ledgerTypeFilter, onUnauthorized, pushToast]);

  useEffect(() => {
    if (subView === "orders") {
      void loadOrders();
    } else {
      void loadLedger();
    }
  }, [subView, loadOrders, loadLedger]);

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
        `已作废 ${res.refunded_codes.length} 张未核销兑换码，退回 ${formatFen(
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

  return (
    <div className="stack">
      <div className="row-between">
        <div>
          <h1 className="admin-page-title">订单与钱包账单</h1>
          <p className="admin-page-sub">
            实时跟踪每张兑换码核销状态、重复制发货话术、作废未核销码原路退回钱包，透明核对每一笔收支
          </p>
        </div>
        <div className="agent-subtabs" role="tablist" aria-label="订单与账单切换">
          <button
            type="button"
            role="tab"
            aria-selected={subView === "orders"}
            className={`filter-pill ${subView === "orders" ? "is-active" : ""}`}
            onClick={() => setSubView("orders")}
          >
            我的提货订单 ({ordersTotal})
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={subView === "ledger"}
            className={`filter-pill ${subView === "ledger" ? "is-active" : ""}`}
            onClick={() => setSubView("ledger")}
          >
            钱包收支流水 ({ledgerTotal})
          </button>
        </div>
      </div>

      {subView === "orders" ? (
        <section className="card stack-sm">
          <div className="agent-toolbar">
            <input
              type="search"
              className="input"
              style={{ flex: "1 1 240px" }}
              placeholder="搜订单号、外部单号或兑换码..."
              value={ordersSearch}
              onChange={(event) => setOrdersSearch(event.target.value)}
            />
            <select
              className="select"
              style={{ width: "auto", minWidth: 145 }}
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
              style={{ width: "auto", minWidth: 180 }}
              value={ordersSkuFilter}
              onChange={(event) => setOrdersSkuFilter(event.target.value)}
            >
              <option value="">全部商品</option>
              {catalog.map((item) => (
                <option key={item.sku_key} value={item.sku_key}>
                  {item.sku_title || item.title || getSkuShortLabel(item.sku_key)}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={ordersLoading}
              onClick={() => void loadOrders()}
            >
              <CastoriceIcon name="refresh" size={15} spin={ordersLoading} />
              <span>刷新</span>
            </button>
          </div>

          <div className="automation-table-wrap">
            <table className="data-table">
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
                    <td colSpan={6} style={{ textAlign: "center", padding: "24px 12px" }}>
                      正在加载提货订单...
                    </td>
                  </tr>
                ) : ordersList.length === 0 ? (
                  <tr>
                    <td colSpan={6} style={{ textAlign: "center", padding: "24px 12px" }}>
                      暂无符合条件的提货订单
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
                    const noUnusedTitle = "当前订单已无未核销有效码";
                    return (
                      <Fragment key={order.agent_order_id}>
                        <tr>
                          <td>
                            <div className="stack-xs">
                              <code className="mono" style={{ fontWeight: 700 }}>
                                {order.order_no || order.agent_order_id}
                              </code>
                              <span className="field-hint">
                                {formatDateTime(order.created_at)}
                              </span>
                              {extNo && <span className="field-hint mono">外部：{extNo}</span>}
                            </div>
                          </td>
                          <td>
                            <div className="stack-xs">
                              <strong>{order.sku_title || getSkuShortLabel(order.sku_key)}</strong>
                              <span className="field-hint">
                                {qty} 张 · 单价 {formatFen(order.unit_price_fen)}
                              </span>
                              <span className="field-hint">
                                未用 {unusedCount} · 已核销 {usedCount} · 已退 {revokedCount}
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
                              <button
                                type="button"
                                className="btn btn-ghost btn-sm"
                                disabled={unusedCount === 0}
                                title={
                                  unusedCount === 0
                                    ? noUnusedTitle
                                    : `仅复制 ${unusedCount} 张未核销有效码话术`
                                }
                                onClick={() =>
                                  void handleCopyText(
                                    buildOrderDeliverySpeech(order, aftersaleTip),
                                    `已复制 ${unusedCount} 张未核销有效码话术`
                                  )
                                }
                              >
                                <span>
                                  {unusedCount > 0 ? `复制话术 (${unusedCount})` : "无未用码"}
                                </span>
                              </button>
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
                                      {unusedCount} · 已核销 {usedCount} · 已退 {revokedCount}）
                                    </strong>
                                    <span className="field-hint">
                                      {unusedCount === 0
                                        ? "当前订单已无未核销有效码，批量复制与 TXT 导出已禁用（防止误发已用/已退卡密）。"
                                        : unusedCount < codeItems.length
                                        ? `所有批量复制与 TXT 导出默认仅包含 ${unusedCount} 张未核销有效码，已自动过滤已核销/已退卡密。`
                                        : `批量复制与 TXT 导出将包含全部 ${unusedCount} 张未核销有效码。`}
                                    </span>
                                  </div>
                                  <div className="row" style={{ flexWrap: "wrap", gap: 6 }}>
                                    <button
                                      type="button"
                                      className="btn btn-primary btn-sm"
                                      disabled={unusedCount === 0}
                                      title={unusedCount === 0 ? noUnusedTitle : undefined}
                                      onClick={() =>
                                        void handleCopyText(
                                          buildOrderDeliverySpeech(order, aftersaleTip),
                                          `已复制 ${unusedCount} 张未核销有效码发货话术`
                                        )
                                      }
                                    >
                                      <span>复制发货话术 ({unusedCount})</span>
                                    </button>
                                    <button
                                      type="button"
                                      className="btn btn-secondary btn-sm"
                                      disabled={unusedCount === 0}
                                      title={unusedCount === 0 ? noUnusedTitle : undefined}
                                      onClick={() =>
                                        void handleCopyText(
                                          buildOrderExportWithUrl(order),
                                          `已复制 ${unusedCount} 张未核销兑换码和提货链接`
                                        )
                                      }
                                    >
                                      <span>复制码+链接 ({unusedCount})</span>
                                    </button>
                                    <button
                                      type="button"
                                      className="btn btn-secondary btn-sm"
                                      disabled={unusedCount === 0}
                                      title={unusedCount === 0 ? noUnusedTitle : undefined}
                                      onClick={() =>
                                        void handleCopyText(
                                          buildOrderExportCodeOnly(order),
                                          `已复制 ${unusedCount} 张未核销纯兑换码`
                                        )
                                      }
                                    >
                                      <span>仅复制兑换码 ({unusedCount})</span>
                                    </button>
                                    <button
                                      type="button"
                                      className="btn btn-secondary btn-sm"
                                      disabled={unusedCount === 0}
                                      title={unusedCount === 0 ? noUnusedTitle : undefined}
                                      onClick={() =>
                                        void handleCopyText(
                                          buildOrderExportLdxp(order),
                                          `已复制 ${unusedCount} 张链动小铺直粘格式`
                                        )
                                      }
                                    >
                                      <span>复制链动小铺直粘 ({unusedCount})</span>
                                    </button>
                                    <button
                                      type="button"
                                      className="btn btn-secondary btn-sm"
                                      disabled={unusedCount === 0}
                                      title={unusedCount === 0 ? noUnusedTitle : undefined}
                                      onClick={() => {
                                        const orderNo = order.order_no || order.agent_order_id;
                                        downloadTextFile(
                                          `${order.sku_key}-${orderNo}-unused.txt`,
                                          buildOrderDeliverySpeech(order, aftersaleTip)
                                        );
                                        pushToast(
                                          `已下载 ${unusedCount} 张未核销有效码 TXT`,
                                          "success"
                                        );
                                      }}
                                    >
                                      <CastoriceIcon name="download" size={14} />
                                      <span>下载 TXT ({unusedCount})</span>
                                    </button>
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
                                          <code className="mono" style={{ fontWeight: 700 }}>
                                            {codeItem.code}
                                          </code>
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
                                              : "等待买家自助核销"}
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
        </section>
      ) : (
        <section className="card stack-sm">
          <div className="agent-toolbar">
            <select
              className="select"
              style={{ width: "auto", minWidth: 160 }}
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
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={ledgerLoading}
              onClick={() => void loadLedger()}
            >
              <CastoriceIcon name="refresh" size={15} spin={ledgerLoading} />
              <span>刷新流水</span>
            </button>
          </div>

          <div className="automation-table-wrap">
            <table className="data-table">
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
                    <td colSpan={6} style={{ textAlign: "center", padding: "24px 12px" }}>
                      正在加载钱包收支流水...
                    </td>
                  </tr>
                ) : ledgerList.length === 0 ? (
                  <tr>
                    <td colSpan={6} style={{ textAlign: "center", padding: "24px 12px" }}>
                      暂无钱包收支记录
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
        </section>
      )}

      <ConfirmDialog
        open={Boolean(refundTarget)}
        title="确认作废未核销兑换码并退回余额？"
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
              确认后这些未核销码将立刻作废不可再使用，按原单拿货价预计原路退回{" "}
              <strong>{formatFen(refundTargetEstFen)}</strong> 至你的代理钱包（已兑换或履约中的码会自动跳过）。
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
