import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import { useSearchParams } from "react-router-dom";
import {
  ApiError,
  batchActionAdminCodes,
  exportAdminReconciliationCsv,
  listAdminCodes,
} from "../../api/adminClient";
import { CastoriceIcon } from "../../components/CastoriceIcon";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { useToast } from "../../components/ToastProvider";
import type {
  AdminBatchActionType,
  AdminCodeListResponse,
  AdminCodeSummary,
  AdminOrderStatusFilter,
  AdminOverviewCounts,
  AdminQuickFilter,
} from "../../types/api";
import {
  ALL_SKU_OPTIONS,
  formatDateTime,
  formatElapsedMinutes,
  formatUsd,
  getChannelLabel,
  getSkuShortLabel,
  groupBySkuCategory,
  isDirectAccountSku,
  isExclusiveUltraSku,
} from "../../utils/format";
import {
  formatOrderErrorMessage,
  getDotStageLabel,
  getExclusiveTierMeta,
} from "../../utils/adminFormat";
import { getAdminSkuMeta } from "../../utils/adminSkuMeta";
import { isImeComposing } from "../../utils/ime";
import { OrderDisplayStatusBadge } from "./AdminStatusBadge";

interface AdminOrdersPageProps {
  token: string;
  counts?: AdminOverviewCounts;
  refreshKey: number;
  onUnauthorized: () => void;
  onSelectCode: (code: string) => void;
  onMutated?: () => void;
  onVisibleCodesChange?: (codes: string[]) => void;
}

const STATUS_TABS: Array<{
  value: AdminOrderStatusFilter | "";
  label: string;
  countKey?: keyof AdminOverviewCounts;
  alertTone?: "danger" | "warning";
}> = [
  {
    value: "manual_attention",
    label: "需人工处理",
    countKey: "manual_attention",
    alertTone: "danger",
  },
  {
    value: "pending_warranty_ack",
    label: "待质保登记",
    countKey: "pending_warranty_ack",
    alertTone: "warning",
  },
  {
    value: "waiting_fulfillment",
    label: "排队处理中",
    countKey: "waiting_fulfillment",
  },
  {
    value: "dispatched_unused",
    label: "已发出待提货",
    countKey: "dispatched_unused",
  },
  { value: "in_stock", label: "在库存", countKey: "in_stock" },
  { value: "completed", label: "已完成", countKey: "completed" },
  { value: "revoked", label: "已作废", countKey: "revoked" },
  { value: "", label: "全部" },
];

const ALLOWED_STATUS_VALUES = new Set<string>(
  STATUS_TABS.map((item) => item.value).filter(Boolean)
);

const COMMON_ERROR_CODES: Array<{ code: string; label: string }> = [
  { code: "PRICE_LIMIT_EXCEEDED", label: "进价超上限" },
  { code: "LOW_BALANCE", label: "上游余额不足" },
  { code: "UPSTREAM_OUT_OF_STOCK", label: "上游暂时没货" },
  { code: "UPSTREAM_TIMEOUT", label: "上游响应超时" },
  { code: "UPSTREAM_ERROR", label: "上游接口报错" },
  { code: "CANBOSO_ORDER_CANCELLED", label: "上游订单已取消/退款" },
  { code: "CANBOSO_PURCHASE_UNCONFIRMED", label: "上游下单未确认" },
  { code: "PURCHASING_STUCK_RECOVERY", label: "下单卡死自动恢复" },
  { code: "FULFILLMENT_TIMEOUT", label: "排队超 24 小时" },
  { code: "CHANNEL16688_OPENAPI_PAUSED", label: "16688 OpenAPI 暂停" },
  { code: "CHANNEL16688_RECIPIENT_DISPUTED", label: "16688 收件邮箱争议" },
  { code: "ORDER_NOT_ELIGIBLE", label: "16688 订单不符合条件" },
  { code: "DOT_EMAIL_SEND_FAILED", label: "Dot 派单邮件发送失败" },
  { code: "DOT_PAYMENT_PROFILE_OPEN", label: "付款资料尚未关闭" },
  { code: "DOT_INVITE_MISSING", label: "未收到家庭组邀请" },
  { code: "DOT_BUYER_ACTION_REQUIRED", label: "需买家补充配合" },
  { code: "DOT_FULFILLMENT_FAILED", label: "Dot 自动履约失败" },
];

type QuickFilterValue = "" | AdminQuickFilter;

const QUICK_FILTER_OPTIONS: Array<{
  value: AdminQuickFilter;
  label: string;
  title: string;
  tone: "danger" | "warning";
}> = [
  {
    value: "overdue_24h",
    label: "超 24h 未完",
    title: "服务端精准筛选排队或处理超过 24 小时的订单",
    tone: "danger",
  },
  {
    value: "dot_timeout",
    label: "Dot 回信超时",
    title: "筛选排队中且已触发 Dot 回信超时告警的订单",
    tone: "danger",
  },
  {
    value: "stuck_purchasing",
    label: "下单卡死",
    title: "筛选停留在 purchasing 状态的异常单",
    tone: "danger",
  },
  {
    value: "buyer_action",
    label: "需买家核对",
    title: "筛选需买家关闭付款资料、补发邀请或配合核对的异常订单",
    tone: "warning",
  },
  {
    value: "needs_review",
    label: "需人工复核",
    title: "筛选需商家人工介入处理的异常订单",
    tone: "warning",
  },
  {
    value: "exclusive_vip",
    label: "独享整组专线",
    title: "筛选 ultra_exclusive_admin 独享整组订单",
    tone: "warning",
  },
];

const ALLOWED_QUICK_FILTERS = new Set<string>(QUICK_FILTER_OPTIONS.map((opt) => opt.value));

const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

const PAGE_SIZE = 20;

function isDotTimeoutOrder(item: AdminCodeSummary): boolean {
  return item.status === "waiting_fulfillment" && Boolean(item.dot_timeout_alerted_at);
}

function parseQuickFilterParam(raw: string | null): QuickFilterValue {
  const trimmed = (raw || "").trim();
  if (trimmed && ALLOWED_QUICK_FILTERS.has(trimmed)) {
    return trimmed as AdminQuickFilter;
  }
  return "";
}

function getSlaBadgeTone(item: AdminCodeSummary): "ok" | "warn" | "danger" | null {
  if (item.elapsed_minutes === null || item.elapsed_minutes === undefined) return null;
  if (item.status === "unused" || item.status === "revoked") return null;
  if (item.is_overdue_24h || item.elapsed_minutes >= 120) return "danger";
  if (item.elapsed_minutes >= 30) return "warn";
  return "ok";
}

const BATCH_ACTION_LABELS: Record<AdminBatchActionType, string> = {
  recheck: "重查上游进度",
  retry: "重新触发履约",
  switch_to_canboso: "切至 Canboso 极速直连",
  revoke: "作废兑换码",
};

function getDotStageBadgeClass(stage: string): string {
  if (stage === "completed") return "badge badge-success";
  if (
    stage === "action_required" ||
    stage === "payment_profile_open" ||
    stage === "invite_missing" ||
    stage === "failed" ||
    stage === "timeout"
  ) {
    return "badge badge-danger";
  }
  return "badge badge-info";
}

function parseStatusParam(raw: string | null): AdminOrderStatusFilter | "" {
  const trimmed = (raw || "").trim();
  if (trimmed && ALLOWED_STATUS_VALUES.has(trimmed)) {
    return trimmed as AdminOrderStatusFilter;
  }
  return "";
}

function parseDateParam(raw: string | null): string {
  const trimmed = (raw || "").trim();
  return ISO_DATE_RE.test(trimmed) ? trimmed : "";
}

function parsePageParam(raw: string | null): number {
  const num = Number.parseInt(raw || "1", 10);
  return Number.isFinite(num) && num >= 1 ? num : 1;
}

function renderSkuTag(skuKey: AdminCodeSummary["sku_key"]) {
  const isExclusive = isExclusiveUltraSku(skuKey);
  return (
    <span className={`sku-tag ${isExclusive ? "sku-tag-exclusive" : "sku-tag-shared"}`}>
      {getSkuShortLabel(skuKey)}
    </span>
  );
}

function renderExclusiveTierBadges(item: AdminCodeSummary) {
  if (!isExclusiveUltraSku(item.sku_key)) return null;
  const lockedMeta = getExclusiveTierMeta(item.exclusive_tier);
  const selectedMeta = getExclusiveTierMeta(item.selected_tier);
  if (!lockedMeta && !selectedMeta) return null;
  const showSelected =
    selectedMeta !== null && (!lockedMeta || selectedMeta.tier !== lockedMeta.tier);
  return (
    <>
      {lockedMeta && (
        <span
          className={`tier-mini-badge tier-mini-badge--${lockedMeta.tone}`}
          title={`发码锁定档位：${lockedMeta.label}`}
        >
          锁·{lockedMeta.shortLabel}
        </span>
      )}
      {showSelected && selectedMeta && (
        <span
          className={`tier-mini-badge tier-mini-badge--${selectedMeta.tone}`}
          title={`实际路由档位：${selectedMeta.label}`}
        >
          走·{selectedMeta.shortLabel}
        </span>
      )}
    </>
  );
}

function renderOrderEmails(item: AdminCodeSummary) {
  const buyerEmail = item.buyer_email || item.buyer_email_masked;
  const storeEmail = item.store_email;
  const isInStock =
    item.status === "unused" &&
    !(typeof item.is_dispatched === "boolean"
      ? item.is_dispatched
      : Boolean(item.external_order_id && item.external_order_id.trim()));

  if (isExclusiveUltraSku(item.sku_key)) {
    if (!buyerEmail && !storeEmail) {
      return (
        <span className="muted" style={{ color: "var(--ink-3)", fontSize: 12.5 }}>
          {isInStock ? "在库存未发出" : "还没提货"}
        </span>
      );
    }

    return (
      <div className="email-stack">
        <div className="email-line">
          <span className="email-role-tag email-role-tag-buyer">主邮</span>
          {buyerEmail ? (
            <span className="mono">{buyerEmail}</span>
          ) : (
            <span className="muted" style={{ color: "var(--ink-3)" }}>
              待买家提交
            </span>
          )}
        </div>
        {storeEmail && (
          <div className="email-line">
            <span className="email-role-tag email-role-tag-store">商店</span>
            <span className="mono">{storeEmail}</span>
          </div>
        )}
      </div>
    );
  }

  if (isDirectAccountSku(item.sku_key, item.product_type)) {
    const adminMeta = getAdminSkuMeta(item.sku_key, item.product_type, item.fulfillment_flow);
    if (!storeEmail) {
      return (
        <span className="muted" style={{ color: "var(--ink-3)", fontSize: 12.5 }}>
          {isInStock ? "在库存未发出" : item.status === "waiting_fulfillment" ? "等待上游出货" : "还没提货"}
        </span>
      );
    }
    return (
      <div className="email-line">
        <span className="email-role-tag email-role-tag-store">{adminMeta.adminOrderTagLabel}</span>
        <span
          className="mono"
          title={storeEmail}
          style={{
            maxWidth: 240,
            overflow: "hidden",
            textOverflow: "ellipsis",
            whiteSpace: "nowrap",
            display: "inline-block",
            verticalAlign: "bottom",
          }}
        >
          {storeEmail}
        </span>
      </div>
    );
  }

  if (!buyerEmail) {
    return (
      <span className="muted" style={{ color: "var(--ink-3)", fontSize: 12.5 }}>
        {isInStock ? "在库存未发出" : "还没提货"}
      </span>
    );
  }

  return (
    <span className="mono" style={{ fontSize: 12.5 }}>
      {buyerEmail}
    </span>
  );
}

function getTimeColumnLabel(statusFilter: AdminOrderStatusFilter | ""): string {
  if (statusFilter === "in_stock") {
    return "生成时间";
  }
  if (statusFilter === "dispatched_unused") {
    return "发出时间";
  }
  return "使用时间";
}

function renderOrderTimeCell(
  item: AdminCodeSummary,
  statusFilter: AdminOrderStatusFilter | ""
) {
  if (statusFilter === "in_stock") {
    return (
      <span className="mono" style={{ fontSize: 12.5 }}>
        {formatDateTime(item.created_at)}
      </span>
    );
  }
  if (statusFilter === "dispatched_unused") {
    return (
      <div className="stack-sm" style={{ gap: 3 }}>
        <span className="mono" style={{ fontSize: 12.5 }}>
          {formatDateTime(item.updated_at)}
        </span>
        <span style={{ fontSize: 12, color: "var(--ink-3)" }}>尚未提货</span>
      </div>
    );
  }
  if (item.submitted_at) {
    return (
      <span className="mono" style={{ fontSize: 12.5 }}>
        {formatDateTime(item.submitted_at)}
      </span>
    );
  }
  const fallbackLabel = item.status === "revoked" ? "作废" : "发出";
  return (
    <div className="stack-sm" style={{ gap: 3 }}>
      <span style={{ fontSize: 12.5, color: "var(--ink-3)" }}>未使用</span>
      <span className="mono" style={{ fontSize: 12, color: "var(--ink-3)" }}>
        {fallbackLabel} {formatDateTime(item.updated_at)}
      </span>
    </div>
  );
}

function formatMobileOrderTime(
  item: AdminCodeSummary,
  statusFilter: AdminOrderStatusFilter | ""
): string {
  if (statusFilter === "in_stock") {
    return `生成 ${formatDateTime(item.created_at)}`;
  }
  if (statusFilter === "dispatched_unused") {
    return `发出 ${formatDateTime(item.updated_at)}`;
  }
  if (item.submitted_at) {
    return `使用 ${formatDateTime(item.submitted_at)}`;
  }
  const fallbackLabel = item.status === "revoked" ? "作废" : "发出";
  return `未使用 · ${fallbackLabel} ${formatDateTime(item.updated_at)}`;
}

export function AdminOrdersPage({
  token,
  counts,
  refreshKey,
  onUnauthorized,
  onSelectCode,
  onMutated,
  onVisibleCodesChange,
}: AdminOrdersPageProps) {
  const { pushToast } = useToast();
  const [searchParams, setSearchParams] = useSearchParams();

  const statusFilter = parseStatusParam(searchParams.get("status"));
  const quickFilter = parseQuickFilterParam(
    searchParams.get("quick_filter") || searchParams.get("quick")
  );
  const channelFilter = (searchParams.get("channel") || "").trim();
  const skuFilter = (searchParams.get("sku_key") || "").trim();
  const batchIdFilter = (searchParams.get("batch_id") || "").trim();
  const errorCodeFilter = (searchParams.get("error_code") || "").trim();
  const startDateFilter = parseDateParam(searchParams.get("start_date"));
  const endDateFilter = parseDateParam(searchParams.get("end_date"));
  const searchQuery = (searchParams.get("q") || "").trim();
  const page = parsePageParam(searchParams.get("page"));

  const groupedSkuOptions = groupBySkuCategory(ALL_SKU_OPTIONS, (option) => option.value);

  const [searchDraft, setSearchDraft] = useState(searchQuery);
  const [errorCodeDraft, setErrorCodeDraft] = useState(errorCodeFilter);
  const [excludeInactiveExport, setExcludeInactiveExport] = useState(false);
  const [exportingCsv, setExportingCsv] = useState(false);

  const [data, setData] = useState<AdminCodeListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedCodes, setSelectedCodes] = useState<string[]>([]);
  const [batchBusy, setBatchBusy] = useState<AdminBatchActionType | null>(null);
  const [batchRevokeOpen, setBatchRevokeOpen] = useState(false);
  const [batchRevokeReason, setBatchRevokeReason] = useState("后台批量作废");
  const [batchRevokeError, setBatchRevokeError] = useState<string | null>(null);
  const [batchConfirmAction, setBatchConfirmAction] = useState<
    "retry" | "switch_to_canboso" | null
  >(null);
  const [batchConfirmError, setBatchConfirmError] = useState<string | null>(null);
  const fetchSeqRef = useRef(0);

  useEffect(() => {
    setSearchDraft(searchQuery);
  }, [searchQuery]);

  useEffect(() => {
    setErrorCodeDraft(errorCodeFilter);
  }, [errorCodeFilter]);

  const dateRangeInvalid = Boolean(
    startDateFilter && endDateFilter && startDateFilter > endDateFilter
  );

  const updateParams = useCallback(
    (patch: Record<string, string | number | null | undefined>, resetPage = true) => {
      const next = new URLSearchParams(searchParams);
      for (const [key, value] of Object.entries(patch)) {
        if (value === null || value === undefined || value === "") {
          next.delete(key);
        } else {
          next.set(key, String(value));
        }
      }
      if (resetPage && !("page" in patch)) {
        next.delete("page");
      } else if (next.get("page") === "1") {
        next.delete("page");
      }
      setSearchParams(next, { replace: true });
    },
    [searchParams, setSearchParams]
  );

  const fetchList = useCallback(async () => {
    if (dateRangeInvalid) {
      fetchSeqRef.current += 1;
      setLoading(false);
      setError("开始日期不能晚于结束日期，请调整后再查。");
      return;
    }
    const requestSeq = ++fetchSeqRef.current;
    setLoading(true);
    setError(null);
    try {
      const result = await listAdminCodes(token, {
        status: statusFilter || undefined,
        quick_filter: quickFilter || undefined,
        channel: channelFilter || undefined,
        sku_key: skuFilter || undefined,
        batch_id: batchIdFilter || undefined,
        error_code: errorCodeFilter || undefined,
        start_date: startDateFilter || undefined,
        end_date: endDateFilter || undefined,
        q: searchQuery || undefined,
        page,
        page_size: PAGE_SIZE,
      });
      if (requestSeq !== fetchSeqRef.current) return;
      setData(result);
    } catch (caught) {
      if (requestSeq !== fetchSeqRef.current) return;
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      setError(caught instanceof ApiError ? caught.message : "加载订单列表失败，请重试");
    } finally {
      if (requestSeq === fetchSeqRef.current) {
        setLoading(false);
      }
    }
  }, [
    token,
    statusFilter,
    quickFilter,
    channelFilter,
    skuFilter,
    batchIdFilter,
    errorCodeFilter,
    startDateFilter,
    endDateFilter,
    searchQuery,
    page,
    dateRangeInvalid,
    onUnauthorized,
  ]);

  useEffect(() => {
    void fetchList();
  }, [fetchList, refreshKey]);

  const handleSearchSubmit = (event: FormEvent) => {
    event.preventDefault();
    updateParams({
      q: searchDraft.trim(),
      error_code: errorCodeDraft.trim(),
    });
  };

  const handleSearchKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter" && isImeComposing(event)) {
      event.preventDefault();
    }
  };

  const handleExportCsv = async () => {
    if (dateRangeInvalid) {
      pushToast("开始日期不能晚于结束日期，请先调整日期范围", "error");
      return;
    }
    setExportingCsv(true);
    try {
      const filename = await exportAdminReconciliationCsv(token, {
        start_date: startDateFilter || undefined,
        end_date: endDateFilter || undefined,
        channel: channelFilter || undefined,
        exclude_inactive: excludeInactiveExport,
      });
      pushToast(`已导出对账表 ${filename}`, "success");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      pushToast(caught instanceof ApiError ? caught.message : "导出对账 CSV 失败", "error");
    } finally {
      setExportingCsv(false);
    }
  };

  const hasActiveFilters = Boolean(
    statusFilter ||
      quickFilter ||
      channelFilter ||
      skuFilter ||
      batchIdFilter ||
      errorCodeFilter ||
      startDateFilter ||
      endDateFilter ||
      searchQuery
  );

  const handleResetFilters = () => {
    setSearchDraft("");
    setErrorCodeDraft("");
    setSearchParams(new URLSearchParams(), { replace: true });
  };

  const total = data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const currentPage = Math.min(data?.page ?? page, totalPages);
  const items = useMemo(() => data?.items ?? [], [data]);

  useEffect(() => {
    const visibleCodes = items.map((item) => item.code);
    onVisibleCodesChange?.(visibleCodes);
    const visibleSet = new Set(visibleCodes);
    setSelectedCodes((prev) => prev.filter((code) => visibleSet.has(code)));
  }, [items, onVisibleCodesChange]);

  const selectedSet = useMemo(() => new Set(selectedCodes), [selectedCodes]);
  const allVisibleSelected = items.length > 0 && items.every((item) => selectedSet.has(item.code));

  const toggleSelectCode = (code: string) => {
    setSelectedCodes((prev) =>
      prev.includes(code) ? prev.filter((item) => item !== code) : [...prev, code]
    );
  };

  const toggleSelectAllVisible = () => {
    if (allVisibleSelected) {
      setSelectedCodes([]);
    } else {
      setSelectedCodes(items.map((item) => item.code));
    }
  };

  const runBatchAction = async (
    action: AdminBatchActionType,
    options?: { reason?: string; tier_override?: "vip" | "standard" | "vip_pro" }
  ) => {
    if (selectedCodes.length === 0) return;
    setBatchBusy(action);
    setBatchRevokeError(null);
    setBatchConfirmError(null);
    try {
      const resp = await batchActionAdminCodes(token, {
        codes: selectedCodes,
        action,
        tier_override: options?.tier_override,
        reason: options?.reason,
      });
      const failedSamples = resp.results
        .filter((item) => !item.ok)
        .slice(0, 2)
        .map((item) => `${item.code}: ${item.message || item.error || item.error_code || "失败"}`);
      const actionLabel = BATCH_ACTION_LABELS[action];
      if (resp.failed === 0) {
        pushToast(`批量${actionLabel}成功（共 ${resp.succeeded} 单）`, "success");
      } else {
        pushToast(
          `批量${actionLabel}完成：成功 ${resp.succeeded}，失败 ${resp.failed}${
            failedSamples.length > 0 ? `（${failedSamples.join("；")}）` : ""
          }`,
          resp.succeeded > 0 ? "info" : "error"
        );
      }
      setBatchRevokeOpen(false);
      setBatchConfirmAction(null);
      setSelectedCodes([]);
      await fetchList();
      onMutated?.();
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      const message =
        caught instanceof ApiError ? caught.message : "批量操作失败，请检查后端版本或稍后重试";
      if (action === "revoke") {
        setBatchRevokeError(message);
      } else if (action === "retry" || action === "switch_to_canboso") {
        setBatchConfirmError(message);
      } else {
        pushToast(message, "error");
      }
    } finally {
      setBatchBusy(null);
    }
  };

  return (
    <div className="stack-lg">
      <header className="admin-header">
        <div>
          <h1 className="admin-page-title">订单</h1>
          <p className="admin-page-sub">
            点开任意订单可查看买家与商店邮箱、保修主邮箱、TG 自动报备状态与越南语话术，以及查进度、退回待提货、重下或作废。
          </p>
        </div>
        <div className="row" style={{ flexWrap: "wrap", justifyContent: "flex-end" }}>
          <span className="badge badge-neutral">共 {total} 条</span>
          <label
            className="admin-inline-check"
            title="排除已作废以及上游状态为 cancelled/refunded 的订单"
          >
            <input
              type="checkbox"
              checked={excludeInactiveExport}
              onChange={(event) => setExcludeInactiveExport(event.target.checked)}
            />
            <span>仅导出有效单</span>
          </label>
          <button
            type="button"
            className={`btn btn-secondary btn-sm ${exportingCsv ? "is-loading" : ""}`}
            disabled={exportingCsv || dateRangeInvalid}
            aria-busy={exportingCsv}
            onClick={() => void handleExportCsv()}
          >
            <CastoriceIcon name={exportingCsv ? "refresh" : "download"} size={16} spin={exportingCsv} />
            <span>{exportingCsv ? "导出中..." : "导出对账 CSV"}</span>
          </button>
          <button
            type="button"
            className={`btn btn-secondary btn-sm ${loading ? "is-loading" : ""}`}
            disabled={loading}
            aria-busy={loading}
            onClick={() => void fetchList()}
          >
            <CastoriceIcon name="refresh" size={16} spin={loading} />
            <span>刷新</span>
          </button>
        </div>
      </header>

      <section className="admin-toolbar-glass stack-sm" aria-label="订单筛选工具栏">
        <div className="pill-scroller" role="tablist" aria-label="按订单状态筛选">
          {STATUS_TABS.map((tab) => {
            const tabCount = tab.countKey && counts ? counts[tab.countKey] : undefined;
            const isActiveTab = !quickFilter && statusFilter === tab.value;
            return (
              <button
                key={tab.value || "all"}
                type="button"
                role="tab"
                aria-selected={isActiveTab}
                className={`filter-pill ${isActiveTab ? "is-active" : ""}`}
                onClick={() => updateParams({ status: tab.value, quick_filter: "", quick: "" })}
              >
                <span>{tab.label}</span>
                {tabCount !== undefined && tabCount > 0 && (
                  <span
                    className={`filter-pill-count ${
                      tab.alertTone === "danger"
                        ? "is-danger"
                        : tab.alertTone === "warning"
                          ? "is-warning"
                          : ""
                    }`}
                  >
                    {tabCount}
                  </span>
                )}
              </button>
            );
          })}
        </div>

        <div className="admin-quick-filters" role="group" aria-label="异常快捷筛选">
          <span className="admin-quick-filter-label">快捷筛选：</span>
          {QUICK_FILTER_OPTIONS.map((option) => {
            const isActiveQuick = quickFilter === option.value;
            return (
              <button
                key={option.value}
                type="button"
                title={option.title}
                aria-pressed={isActiveQuick}
                className={`filter-pill admin-quick-pill is-tone-${option.tone} ${
                  isActiveQuick ? "is-active" : ""
                }`}
                onClick={() =>
                  updateParams({
                    quick_filter: isActiveQuick ? "" : option.value,
                    quick: "",
                    status: "",
                  })
                }
              >
                <CastoriceIcon name="admin-alert" size={14} />
                <span>{option.label}</span>
              </button>
            );
          })}
          {batchIdFilter && (
            <button
              type="button"
              className="filter-pill is-active"
              style={{ minHeight: 30, padding: "0 10px", fontSize: 12 }}
              title="点击清除批次筛选"
              onClick={() => updateParams({ batch_id: "" })}
            >
              <span className="mono">批次：{batchIdFilter}</span>
              <CastoriceIcon name="close" size={13} />
            </button>
          )}
        </div>

        <form className="stack-sm" onSubmit={handleSearchSubmit}>
          <div className="filter-bar">
            <div className="input-wrap">
              <input
                type="search"
                className="input"
                placeholder="搜兑换码 / 平台单号 / 上游单号 / 买家或商店邮箱 / 备注"
                aria-label="搜索订单关键词"
                enterKeyHint="search"
                value={searchDraft}
                onChange={(event) => setSearchDraft(event.target.value)}
                onKeyDown={handleSearchKeyDown}
              />
            </div>

            <select
              className="select"
              aria-label="按销售渠道筛选"
              value={channelFilter}
              onChange={(event) => updateParams({ channel: event.target.value })}
            >
              <option value="">全部渠道</option>
              <option value="taobao">淘宝</option>
              <option value="16688">16688</option>
              <option value="ldxp">链动小铺</option>
              <option value="agent">合作渠道（代理）</option>
            </select>

            <select
              className="select"
              aria-label="按商品规格筛选"
              value={skuFilter}
              onChange={(event) => updateParams({ sku_key: event.target.value })}
            >
              <option value="">全部规格</option>
              {groupedSkuOptions.map((group) => (
                <optgroup key={group.category} label={group.label}>
                  {group.items.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.shortLabel}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>

            <button type="submit" className="btn btn-primary">
              <CastoriceIcon name="admin-ledger" size={19} />
              <span>筛选</span>
            </button>
          </div>

          <div className="admin-filter-secondary">
            <div className="input-wrap">
              <input
                type="text"
                list="admin-error-code-options"
                className="input mono"
                placeholder="按错误码筛选（如 LOW_BALANCE / CANBOSO_ORDER_CANCELLED）"
                aria-label="按错误码筛选"
                value={errorCodeDraft}
                onChange={(event) => setErrorCodeDraft(event.target.value)}
                onKeyDown={handleSearchKeyDown}
              />
              <datalist id="admin-error-code-options">
                {COMMON_ERROR_CODES.map((entry) => (
                  <option key={entry.code} value={entry.code}>
                    {entry.label}
                  </option>
                ))}
              </datalist>
            </div>

            <div className="admin-date-range">
              <input
                type="date"
                className="input mono"
                aria-label="开始日期"
                value={startDateFilter}
                onChange={(event) => updateParams({ start_date: event.target.value })}
              />
              <span className="admin-date-sep" aria-hidden="true">
                至
              </span>
              <input
                type="date"
                className="input mono"
                aria-label="结束日期"
                value={endDateFilter}
                onChange={(event) => updateParams({ end_date: event.target.value })}
              />
            </div>

            {hasActiveFilters && (
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={handleResetFilters}
              >
                清空条件
              </button>
            )}
          </div>
        </form>
      </section>

      {error && (
        <div className="callout callout-danger" role="alert">
          <CastoriceIcon name="alert" size={20} className="callout-icon" />
          <div>{error}</div>
        </div>
      )}

      {loading && !data ? (
        <div className="card stack">
          <div className="skeleton" style={{ height: 22, width: "42%" }} />
          <div className="skeleton" style={{ height: 48, width: "100%" }} />
          <div className="skeleton" style={{ height: 48, width: "100%" }} />
          <div className="skeleton" style={{ height: 48, width: "100%" }} />
        </div>
      ) : items.length === 0 ? (
        <div className="card stack" style={{ alignItems: "center", textAlign: "center", padding: "36px 20px" }}>
          <CastoriceIcon name="admin-wait" size={64} />
          <h2 className="card-title" style={{ fontSize: 16 }}>
            当前条件下暂无订单记录
          </h2>
          <p className="card-subtitle">
            {quickFilter === "dot_timeout"
              ? "当前没有触发 Dot 回信超时告警的排队订单。"
              : quickFilter === "buyer_action"
                ? "当前没有待买家配合核对的异常订单。"
                : quickFilter === "overdue_24h"
                  ? "当前没有超过 24 小时未完成的订单。"
                  : quickFilter === "stuck_purchasing"
                    ? "当前没有停留在下单中卡死的订单。"
                    : quickFilter === "needs_review"
                      ? "当前没有待人工复核的异常订单。"
                      : quickFilter === "exclusive_vip"
                        ? "当前筛选条件下没有独享整组专线订单。"
                : statusFilter === ""
              ? "「全部」不包含在库存码；可清空搜索词或切到「在库存」查看库存码。"
              : "可尝试清空搜索词或切换上方状态标签页查看其他记录。"}
          </p>
          {hasActiveFilters && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={handleResetFilters}
            >
              重置筛选条件
            </button>
          )}
        </div>
      ) : (
        <>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th className="admin-check-col">
                    <input
                      type="checkbox"
                      aria-label="全选当前页订单"
                      checked={allVisibleSelected}
                      onChange={toggleSelectAllVisible}
                    />
                  </th>
                  <th>兑换码 / 外部单号</th>
                  <th>规格与渠道</th>
                  <th>当前状态</th>
                  <th>买家 / 商店邮箱</th>
                  <th>上游单号与成本</th>
                  <th>{getTimeColumnLabel(statusFilter)}</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => {
                  const isSelected = selectedSet.has(item.code);
                  const slaTone = getSlaBadgeTone(item);
                  return (
                  <tr
                    key={item.code}
                    tabIndex={0}
                    className={isSelected ? "is-row-selected" : undefined}
                    aria-label={`查看兑换码 ${item.code} 详情`}
                    onClick={() => onSelectCode(item.code)}
                    onKeyDown={(event) => {
                      if (
                        (event.target as HTMLElement | null)?.closest(
                          "input, button, a, select, textarea, label"
                        )
                      ) {
                        return;
                      }
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        onSelectCode(item.code);
                      }
                    }}
                  >
                    <td
                      className="admin-check-col"
                      onClick={(event) => event.stopPropagation()}
                    >
                      <input
                        type="checkbox"
                        aria-label={`勾选订单 ${item.code}`}
                        checked={isSelected}
                        onKeyDown={(event) => event.stopPropagation()}
                        onChange={() => toggleSelectCode(item.code)}
                      />
                    </td>
                    <td>
                      <div className="stack-sm" style={{ gap: 3 }}>
                        <strong className="mono" style={{ color: "var(--ink-1)" }}>
                          {item.code}
                        </strong>
                        <span style={{ fontSize: 12, color: "var(--ink-3)" }}>
                          {item.external_order_id ||
                            item.remark ||
                            (item.status === "unused" ? "在库存（未绑定订单）" : "未绑定外部单号")}
                        </span>
                      </div>
                    </td>
                    <td>
                      <div className="stack-sm" style={{ gap: 4, alignItems: "flex-start" }}>
                        <div className="row" style={{ gap: 4, flexWrap: "wrap" }}>
                          {renderSkuTag(item.sku_key)}
                          {renderExclusiveTierBadges(item)}
                        </div>
                        <span style={{ fontSize: 12, color: "var(--ink-3)" }}>
                          {getChannelLabel(item.channel)}
                          {item.goods_no ? ` · ${item.goods_no}` : ""}
                        </span>
                      </div>
                    </td>
                    <td>
                      <div className="stack-sm" style={{ gap: 4, alignItems: "flex-start" }}>
                        <OrderDisplayStatusBadge
                          skuKey={item.sku_key}
                          productType={item.product_type}
                          fulfillmentFlow={item.fulfillment_flow}
                          status={item.status}
                          warrantyStatus={item.warranty_status}
                          externalOrderId={item.external_order_id}
                          isDispatched={item.is_dispatched}
                        />
                        {slaTone ? (
                          <span className={`sla-pill sla-pill--${slaTone} tabular`}>
                            耗时 {formatElapsedMinutes(item.elapsed_minutes)}
                          </span>
                        ) : null}
                        {item.is_overdue_24h && (
                          <span className="badge badge-danger">
                            <CastoriceIcon name="admin-alert" size={16} />
                            <span>超 24 小时</span>
                          </span>
                        )}
                        {isDotTimeoutOrder(item) && (
                          <span
                            className="badge badge-danger"
                            title={
                              item.dot_timeout_alerted_at
                                ? `回信超时告警：${formatDateTime(item.dot_timeout_alerted_at)}`
                                : "Dot 回信已超时"
                            }
                          >
                            <CastoriceIcon name="admin-alert" size={14} />
                            <span>Dot 回信超时</span>
                          </span>
                        )}
                        {item.dot_stage && (
                          <span className={getDotStageBadgeClass(item.dot_stage)}>
                            Dot: {getDotStageLabel(item.dot_stage)}
                          </span>
                        )}
                        {item.last_error_code && (
                          <span
                            className="badge badge-danger mono"
                            style={{ fontSize: 11 }}
                            title={formatOrderErrorMessage(
                              item.last_error_code,
                              item.last_error_message
                            )}
                          >
                            {item.last_error_code}
                          </span>
                        )}
                      </div>
                    </td>
                    <td>{renderOrderEmails(item)}</td>
                    <td>
                      <div className="stack-sm" style={{ gap: 3 }}>
                        <span className="mono" style={{ fontSize: 12.5 }}>
                          {item.upstream_order_code || "-"}
                        </span>
                        <span className="mono" style={{ fontSize: 12, color: "var(--ink-3)" }}>
                          {formatUsd(item.cost_usd)}
                        </span>
                        {item.upstream_refund_usd !== null &&
                          item.upstream_refund_usd !== undefined && (
                            <span className="mono admin-refund-tag">
                              实退 {formatUsd(item.upstream_refund_usd)}
                            </span>
                          )}
                      </div>
                    </td>
                    <td>{renderOrderTimeCell(item, statusFilter)}</td>
                  </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="mobile-order-list">
            {items.map((item) => {
              const isSelected = selectedSet.has(item.code);
              const slaTone = getSlaBadgeTone(item);
              return (
              <div
                key={item.code}
                role="button"
                tabIndex={0}
                className={`mobile-order-card ${isSelected ? "is-row-selected" : ""}`}
                onClick={() => onSelectCode(item.code)}
                onKeyDown={(event) => {
                  if (
                    (event.target as HTMLElement | null)?.closest(
                      "input, button, a, select, textarea, label"
                    )
                  ) {
                    return;
                  }
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    onSelectCode(item.code);
                  }
                }}
              >
                <div className="row-between">
                  <div className="row" style={{ gap: 8 }}>
                    <input
                      type="checkbox"
                      aria-label={`勾选订单 ${item.code}`}
                      checked={isSelected}
                      onClick={(event) => event.stopPropagation()}
                      onKeyDown={(event) => event.stopPropagation()}
                      onChange={() => toggleSelectCode(item.code)}
                    />
                    <strong className="mono" style={{ fontSize: 14, color: "var(--ink-1)" }}>
                      {item.code}
                    </strong>
                  </div>
                  <OrderDisplayStatusBadge
                    skuKey={item.sku_key}
                    productType={item.product_type}
                    fulfillmentFlow={item.fulfillment_flow}
                    status={item.status}
                    warrantyStatus={item.warranty_status}
                    externalOrderId={item.external_order_id}
                    isDispatched={item.is_dispatched}
                  />
                </div>

                <div className="row-between" style={{ fontSize: 12.5, color: "var(--ink-3)" }}>
                  <span className="row" style={{ gap: 6, flexWrap: "wrap" }}>
                    {renderSkuTag(item.sku_key)}
                    {renderExclusiveTierBadges(item)}
                    <span>{getChannelLabel(item.channel)}</span>
                  </span>
                  <span className="mono">
                    {formatUsd(item.cost_usd)}
                    {item.upstream_refund_usd !== null && item.upstream_refund_usd !== undefined
                      ? ` · 实退 ${formatUsd(item.upstream_refund_usd)}`
                      : ""}
                  </span>
                </div>

                <div style={{ fontSize: 12.5, color: "var(--ink-2)", textAlign: "left" }}>
                  {renderOrderEmails(item)}
                </div>

                {item.external_order_id && (
                  <div style={{ fontSize: 12, color: "var(--ink-3)", textAlign: "left" }}>
                    外部单号：{item.external_order_id}
                  </div>
                )}

                <div className="row-between" style={{ fontSize: 12, color: "var(--ink-3)" }}>
                  <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
                    {slaTone ? (
                      <span className={`sla-pill sla-pill--${slaTone} tabular`}>
                        耗时 {formatElapsedMinutes(item.elapsed_minutes)}
                      </span>
                    ) : null}
                    {item.is_overdue_24h && <span className="badge badge-danger">超 24 小时</span>}
                    {isDotTimeoutOrder(item) && (
                      <span
                        className="badge badge-danger"
                        title={
                          item.dot_timeout_alerted_at
                            ? `回信超时告警：${formatDateTime(item.dot_timeout_alerted_at)}`
                            : "Dot 回信已超时"
                        }
                      >
                        Dot 回信超时
                      </span>
                    )}
                    {item.dot_stage && (
                      <span className={getDotStageBadgeClass(item.dot_stage)}>
                        Dot: {getDotStageLabel(item.dot_stage)}
                      </span>
                    )}
                    {item.last_error_code && (
                      <span className="badge badge-danger mono" style={{ fontSize: 11 }}>
                        {item.last_error_code}
                      </span>
                    )}
                  </div>
                  <span className="mono">{formatMobileOrderTime(item, statusFilter)}</span>
                </div>
              </div>
              );
            })}
          </div>

          {totalPages > 1 && (
            <div className="row-between admin-pagination-bar">
              <span style={{ fontSize: 13, color: "var(--ink-3)" }}>
                第 {currentPage} / {totalPages} 页 · 共 {total} 条
              </span>
              <div className="row">
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={currentPage <= 1 || loading}
                  onClick={() => updateParams({ page: Math.max(1, currentPage - 1) }, false)}
                >
                  <CastoriceIcon name="arrow-left" size={16} />
                  <span>上一页</span>
                </button>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={currentPage >= totalPages || loading}
                  onClick={() => updateParams({ page: Math.min(totalPages, currentPage + 1) }, false)}
                >
                  <span>下一页</span>
                  <CastoriceIcon name="arrow-right" size={16} />
                </button>
              </div>
            </div>
          )}
        </>
      )}

      {selectedCodes.length > 0 ? (
        <div className="admin-batch-bar" role="region" aria-label="批量订单操作栏">
          <div className="admin-batch-bar-meta">
            <strong>已选 {selectedCodes.length} 单</strong>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              disabled={Boolean(batchBusy)}
              onClick={() => setSelectedCodes([])}
            >
              取消全选
            </button>
          </div>
          <div className="admin-batch-bar-actions">
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={Boolean(batchBusy)}
              onClick={() => void runBatchAction("recheck")}
            >
              {batchBusy === "recheck" ? "重查中…" : "批量重查"}
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={Boolean(batchBusy)}
              onClick={() => {
                setBatchConfirmError(null);
                setBatchConfirmAction("retry");
              }}
            >
              {batchBusy === "retry" ? "重试中…" : "批量重试"}
            </button>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={Boolean(batchBusy)}
              onClick={() => {
                setBatchConfirmError(null);
                setBatchConfirmAction("switch_to_canboso");
              }}
            >
              {batchBusy === "switch_to_canboso" ? "切换中…" : "批量转 Canboso 直连"}
            </button>
            <button
              type="button"
              className="btn btn-danger-outline btn-sm"
              disabled={Boolean(batchBusy)}
              onClick={() => {
                setBatchRevokeError(null);
                setBatchRevokeOpen(true);
              }}
            >
              批量作废
            </button>
          </div>
        </div>
      ) : null}

      <ConfirmDialog
        open={batchRevokeOpen}
        title={`确认批量作废 ${selectedCodes.length} 个兑换码？`}
        confirmLabel="确认批量作废"
        confirmVariant="danger"
        busy={batchBusy === "revoke"}
        errorMessage={batchRevokeError}
        onConfirm={() => void runBatchAction("revoke", { reason: batchRevokeReason.trim() || "后台批量作废" })}
        onClose={() => {
          if (batchBusy !== "revoke") {
            setBatchRevokeOpen(false);
          }
        }}
      >
        <p style={{ fontSize: 13.5, color: "var(--ink-2)" }}>
          作废后买家将无法继续提货或使用对应兑换码。已完成履约的订单会被后端自动跳过保护。
        </p>
        <div className="field-group">
          <label className="field-label" htmlFor="batch-revoke-reason">
            <span>作废原因</span>
          </label>
          <input
            id="batch-revoke-reason"
            type="text"
            className="input"
            value={batchRevokeReason}
            onChange={(event) => setBatchRevokeReason(event.target.value)}
            placeholder="例如：买家已退款 / 重复发码"
          />
        </div>
      </ConfirmDialog>

      <ConfirmDialog
        open={batchConfirmAction !== null}
        title={
          batchConfirmAction === "switch_to_canboso"
            ? `确认批量转 Canboso 直连（共 ${selectedCodes.length} 单）？`
            : `确认批量重试履约（共 ${selectedCodes.length} 单）？`
        }
        confirmLabel={
          batchConfirmAction === "switch_to_canboso"
            ? "确认批量转 Canboso 直连"
            : "确认批量重试"
        }
        confirmVariant="primary"
        busy={Boolean(batchConfirmAction && batchBusy === batchConfirmAction)}
        errorMessage={batchConfirmError}
        onConfirm={() => {
          if (batchConfirmAction) {
            void runBatchAction(batchConfirmAction);
          }
        }}
        onClose={() => {
          if (!batchBusy) {
            setBatchConfirmAction(null);
            setBatchConfirmError(null);
          }
        }}
      >
        <div className="stack-sm">
          <p style={{ fontSize: 13.5, color: "var(--ink-2)" }}>
            已选中 <strong>{selectedCodes.length}</strong> 个兑换码。
            {batchConfirmAction === "switch_to_canboso"
              ? "目标动作：强制切换至 Canboso 极速直连通道重新下单。"
              : "目标动作：重新触发所选订单的上游履约流程。"}
          </p>
          <p style={{ fontSize: 13, color: "var(--danger, #c62828)" }}>
            风险提醒：该操作可能立即向真实上游发起采购并产生账户扣费，请确认所选订单均允许重新下单。不可操作的订单将由后端校验跳过并返回明细。
          </p>
        </div>
      </ConfirmDialog>
    </div>
  );
}
