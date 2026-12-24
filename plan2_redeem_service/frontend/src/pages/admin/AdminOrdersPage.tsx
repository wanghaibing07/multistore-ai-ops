import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import {
  FloatingFocusManager,
  FloatingPortal,
  autoUpdate,
  flip,
  offset,
  shift,
  useClick,
  useDismiss,
  useFloating,
  useInteractions,
  useRole,
  useTransitionStyles,
} from "@floating-ui/react";
import {
  columnVisibilityFeature,
  createColumnHelper,
  createSortedRowModel,
  rowSortingFeature,
  sortFn_alphanumeric,
  sortFn_basic,
  tableFeatures,
  useTable,
  type ColumnVisibilityState,
  type SortingState,
} from "@tanstack/react-table";
import {
  AlertCircle,
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  ChevronLeft,
  ChevronRight,
  Download,
  Filter,
  Inbox,
  RefreshCw,
  Search,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { useSearchParams } from "react-router-dom";
import {
  ApiError,
  batchActionAdminCodes,
  exportAdminReconciliationCsv,
  listAdminCodes,
} from "../../api/adminClient";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { DateRangePicker } from "../../components/DateRangePicker";
import { GlassTooltip } from "../../components/GlassTooltip";
import { useToast } from "../../components/ToastProvider";
import type {
  AdminBatchActionResultItem,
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
  getSkuCategory,
  getSkuShortLabel,
  groupBySkuCategory,
  isDirectAccountSku,
  isExclusiveUltraSku,
} from "../../utils/format";
import {
  formatOrderErrorMessage,
  getDotStageLabel,
  getErrorCodeShortLabel,
  getExclusiveTierMeta,
  getRawStatusLabel,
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
  { value: "in_stock", label: "在库待发", countKey: "in_stock" },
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
  { code: "PURCHASING_STUCK_RECOVERY", label: "下单卡住自动恢复" },
  { code: "FULFILLMENT_TIMEOUT", label: "排队超 24 小时" },
  { code: "TG_BOT_DELIVERY_PENDING", label: "等 TG 机器人回传" },
  { code: "CHANNEL16688_OPENAPI_PAUSED", label: "16688 OpenAPI 暂停" },
  { code: "CHANNEL16688_RECIPIENT_DISPUTED", label: "16688 收件邮箱争议" },
  { code: "ORDER_NOT_ELIGIBLE", label: "16688 订单不符合条件" },
  { code: "DOT_EMAIL_SEND_FAILED", label: "Dot 派单邮件发送失败" },
  { code: "DOT_PAYMENT_PROFILE_OPEN", label: "付款资料尚未关闭" },
  { code: "DOT_INVITE_MISSING", label: "未收到家庭组邀请" },
  { code: "DOT_REPLY_TIMEOUT", label: "Dot 回信超时" },
  { code: "DOT_BUYER_ACTION_REQUIRED", label: "需买家补充配合" },
  { code: "DOT_FULFILLMENT_FAILED", label: "Dot 自动发货失败" },
];

const FAMILY_OPTIONS = ALL_SKU_OPTIONS.filter(({ value }) => getSkuCategory(value) === "google_ultra");

function OrderErrorBadge({ item }: { item: AdminCodeSummary }) {
  const code = item.last_error_code;
  if (!code || (code === "DOT_REPLY_TIMEOUT" && isDotTimeoutOrder(item))) return null;
  return (
    <GlassTooltip content={`${code} · ${formatOrderErrorMessage(code, null)}`}>
      <span className="badge badge-danger order-error-badge" title={code}>
        {getErrorCodeShortLabel(code)}
      </span>
    </GlassTooltip>
  );
}

type QuickFilterValue = "" | AdminQuickFilter;

const QUICK_FILTER_OPTIONS: Array<{
  value: AdminQuickFilter;
  label: string;
  title: string;
  tone: "danger" | "warning";
}> = [
  {
    value: "overdue_24h",
    label: "超 24h 未完成",
    title: "提交后排队超过 24 小时",
    tone: "danger",
  },
  {
    value: "dot_timeout",
    label: "Dot 回信超时",
    title: "排队或待复核的 Dot 超时订单",
    tone: "danger",
  },
  {
    value: "stuck_purchasing",
    label: "下单卡住",
    title: "下单中超过 5 分钟未更新",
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
    label: "需人工处理",
    title: "筛选需商家人工介入处理的异常订单",
    tone: "warning",
  },
  {
    value: "exclusive_vip",
    label: "整组 VIP 专线",
    title: "独享整组中锁定或实际使用 VIP、VIP Pro 的订单",
    tone: "warning",
  },
];

const ALLOWED_QUICK_FILTERS = new Set<string>(QUICK_FILTER_OPTIONS.map((opt) => opt.value));

const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

const PAGE_SIZE = 20;
const EMPTY_ORDERS: AdminCodeSummary[] = [];

type BatchTarget = { snapshot: AdminCodeListResponse; codes: string[] };
type ConfirmedBatchAction = Exclude<AdminBatchActionType, "recheck">;
type BatchResults = {
  action: AdminBatchActionType;
  rows: Array<AdminBatchActionResultItem & { unconfirmed?: boolean }>;
};

function isDotTimeoutOrder(item: AdminCodeSummary): boolean {
  return (item.status === "waiting_fulfillment" || item.status === "needs_manual_review") &&
    Boolean(item.dot_timeout_alerted_at);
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
  retry: "重新发起发货",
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
        <GlassTooltip content={`发码锁定档位：${lockedMeta.label}`}>
          <span className={`tier-mini-badge tier-mini-badge--${lockedMeta.tone}`}>
            锁·{lockedMeta.shortLabel}
          </span>
        </GlassTooltip>
      )}
      {showSelected && selectedMeta && (
        <GlassTooltip content={`实际路由档位：${selectedMeta.label}`}>
          <span className={`tier-mini-badge tier-mini-badge--${selectedMeta.tone}`}>
            走·{selectedMeta.shortLabel}
          </span>
        </GlassTooltip>
      )}
    </>
  );
}

function renderOrderEmails(item: AdminCodeSummary) {
  const buyerEmail = item.buyer_email_masked || item.buyer_email;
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
          {isInStock ? "在库未发" : "还没提货"}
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
          {isInStock ? "在库未发" : item.status === "waiting_fulfillment" ? "等待上游出货" : "还没提货"}
        </span>
      );
    }
    return (
      <div className="email-line">
        <span className="email-role-tag email-role-tag-store">{adminMeta.adminOrderTagLabel}</span>
        <GlassTooltip content={storeEmail}>
          <span
            className="mono"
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
        </GlassTooltip>
      </div>
    );
  }

  if (!buyerEmail) {
    return (
      <span className="muted" style={{ color: "var(--ink-3)", fontSize: 12.5 }}>
        {isInStock ? "在库未发" : "还没提货"}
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

const ORDERS_COL_VIS_STORAGE_KEY = "plan2_admin_orders_col_vis_v1";

const ORDER_STATUS_SORT_RANK: Record<string, number> = {
  needs_manual_review: 1,
  waiting_fulfillment: 2,
  purchasing: 3,
  delivered_pending_warranty: 4,
  pending_warranty_ack: 5,
  completed: 6,
  unused: 7,
  revoked: 8,
};

const ordersTableFeatures = tableFeatures({
  rowSortingFeature,
  columnVisibilityFeature,
  sortedRowModel: createSortedRowModel(),
  sortFns: {
    alphanumeric: sortFn_alphanumeric,
    basic: sortFn_basic,
  },
});

const ordersColumnHelper = createColumnHelper<typeof ordersTableFeatures, AdminCodeSummary>();

function loadOrderColumnVisibility(): ColumnVisibilityState {
  if (typeof window === "undefined") return {};
  try {
    const raw = window.localStorage.getItem(ORDERS_COL_VIS_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return {};
    const next: ColumnVisibilityState = {};
    for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
      if (typeof value === "boolean") {
        next[key] = value;
      }
    }
    return next;
  } catch {
    return {};
  }
}

function saveOrderColumnVisibility(visibility: ColumnVisibilityState): void {
  if (typeof window === "undefined") return;
  try {
    if (Object.keys(visibility).length === 0) {
      window.localStorage.removeItem(ORDERS_COL_VIS_STORAGE_KEY);
    } else {
      window.localStorage.setItem(ORDERS_COL_VIS_STORAGE_KEY, JSON.stringify(visibility));
    }
  } catch {
    // Ignore storage quota or private browsing errors.
  }
}

function parseOrderTimeMs(raw: string | null | undefined): number {
  if (!raw) return 0;
  const parsed = Date.parse(raw);
  return Number.isFinite(parsed) ? parsed : 0;
}

function getOrderSortTimestamp(
  item: AdminCodeSummary,
  statusFilter: AdminOrderStatusFilter | ""
): number {
  if (statusFilter === "in_stock") return parseOrderTimeMs(item.created_at);
  if (statusFilter === "dispatched_unused") return parseOrderTimeMs(item.updated_at);
  if (item.submitted_at) return parseOrderTimeMs(item.submitted_at);
  return parseOrderTimeMs(item.updated_at);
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
  const isSecondarySkuFilter =
    Boolean(skuFilter) && !FAMILY_OPTIONS.some((option) => option.value === skuFilter);

  const [searchDraft, setSearchDraft] = useState(searchQuery);
  const [errorCodeDraft, setErrorCodeDraft] = useState(errorCodeFilter);
  const [moreFiltersOpen, setMoreFiltersOpen] = useState(
    () => Boolean(channelFilter || isSecondarySkuFilter || errorCodeFilter)
  );
  const [excludeInactiveExport, setExcludeInactiveExport] = useState(false);
  const [exportingCsv, setExportingCsv] = useState(false);
  const [sorting, setSorting] = useState<SortingState>([]);
  const [columnVisibility, setColumnVisibility] = useState<ColumnVisibilityState>(() =>
    loadOrderColumnVisibility()
  );
  const [colVisOpen, setColVisOpen] = useState(false);

  useEffect(() => {
    saveOrderColumnVisibility(columnVisibility);
  }, [columnVisibility]);

  const {
    refs: colVisRefs,
    floatingStyles: colVisFloatingStyles,
    context: colVisContext,
  } = useFloating({
    open: colVisOpen,
    onOpenChange: setColVisOpen,
    placement: "bottom-end",
    whileElementsMounted: autoUpdate,
    middleware: [offset(8), flip({ padding: 12 }), shift({ padding: 12 })],
  });
  const colVisClick = useClick(colVisContext);
  const colVisDismiss = useDismiss(colVisContext);
  const colVisRole = useRole(colVisContext, { role: "dialog" });
  const {
    getReferenceProps: getColVisReferenceProps,
    getFloatingProps: getColVisFloatingProps,
  } = useInteractions([colVisClick, colVisDismiss, colVisRole]);
  const { isMounted: colVisMounted, styles: colVisTransitionStyles } = useTransitionStyles(
    colVisContext,
    {
      duration: { open: 160, close: 110 },
      initial: { opacity: 0, transform: "translateY(-6px) scale(0.97)" },
      open: { opacity: 1, transform: "translateY(0px) scale(1)" },
      close: { opacity: 0, transform: "translateY(-4px) scale(0.98)" },
    }
  );

  // Scope is the exact current page/filter set. A refresh creates a new request for that same scope.
  const listScope = useMemo(
    () => ({
      token,
      params: {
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
      },
    }),
    [token, statusFilter, quickFilter, channelFilter, skuFilter, batchIdFilter,
      errorCodeFilter, startDateFilter, endDateFilter, searchQuery, page]
  );
  const [reloadKey, setReloadKey] = useState(0);
  const listRequest = useMemo(() => ({ listScope, refreshKey, reloadKey }), [listScope, refreshKey, reloadKey]);
  const [loaded, setLoaded] = useState<{
    request: typeof listRequest;
    data?: AdminCodeListResponse;
    error?: string;
  } | null>(null);
  const [selection, setSelection] = useState<{ scope: typeof listScope; codes: string[] } | null>(null);
  const [batchBusy, setBatchBusy] = useState<AdminBatchActionType | null>(null);
  const [batchConfirm, setBatchConfirm] = useState<{
    action: ConfirmedBatchAction;
    target: BatchTarget;
  } | null>(null);
  const [batchRevokeReason, setBatchRevokeReason] = useState("后台批量作废");
  const [batchResults, setBatchResults] = useState<BatchResults | null>(null);
  const batchInFlight = useRef(false);
  const batchResultHeading = useRef<HTMLHeadingElement>(null);
  const exportScopeId = useId();

  useEffect(() => {
    if (!batchResults) return;
    // Restore meaningful focus after the native dialog closes; on mobile the
    // sticky action bar can otherwise leave the result off-screen.
    const frame = window.requestAnimationFrame(() => {
      const heading = batchResultHeading.current;
      heading?.focus({ preventScroll: true });
      heading?.scrollIntoView({ block: "center" });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [batchResults]);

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

  const currentList = !dateRangeInvalid && loaded?.request === listRequest ? loaded : null;
  const data = currentList?.data ?? null;
  const loading = !dateRangeInvalid && !currentList;
  const error = dateRangeInvalid
    ? "开始日期不能晚于结束日期，请调整后再查。"
    : currentList?.error;

  useEffect(() => {
    if (dateRangeInvalid) return;
    let ignored = false;
    const loadList = async () => {
      try {
        const result = await listAdminCodes(listRequest.listScope.token, listRequest.listScope.params);
        if (!Array.isArray(result?.items) || result.page !== listRequest.listScope.params.page) {
          throw new Error("Unexpected order list response");
        }
        if (!ignored) setLoaded({ request: listRequest, data: result });
      } catch (caught) {
        if (ignored) return;
        if (caught instanceof ApiError && caught.status === 401) {
          onUnauthorized();
        }
        setLoaded({
          request: listRequest,
          error: caught instanceof ApiError ? caught.message : "加载订单列表失败，请重试",
        });
      }
    };
    void loadList();
    return () => { ignored = true; };
  }, [listRequest, dateRangeInvalid, onUnauthorized]);

  const refreshList = () => setReloadKey((prev) => prev + 1);

  const changeSkuFilter = (sku: string) => {
    // VIP 专线自带整组限制，换到其他规格时不能保留这个互斥条件。
    const clearVip = quickFilter === "exclusive_vip" && !isExclusiveUltraSku(sku);
    updateParams({ sku_key: sku, ...(clearVip ? { quick_filter: "", quick: "" } : {}) });
  };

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
  const secondaryFilterCount =
    (channelFilter ? 1 : 0) +
    (isSecondarySkuFilter ? 1 : 0) +
    (errorCodeFilter ? 1 : 0);

  const handleResetFilters = () => {
    setSearchDraft("");
    setErrorCodeDraft("");
    setSearchParams(new URLSearchParams(), { replace: true });
  };

  const total = data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const currentPage = Math.min(data?.page ?? page, totalPages);
  const items = data?.items ?? EMPTY_ORDERS;
  const draftFiltersChanged = searchDraft.trim() !== searchQuery || errorCodeDraft.trim() !== errorCodeFilter;
  const batchEnabled = data !== null && !draftFiltersChanged && batchBusy === null;
  const selectedCodes = useMemo(() => {
    if (!data || selection?.scope !== listScope) return [];
    const visible = new Set(data.items.map((item) => item.code));
    return selection.codes.filter((code) => visible.has(code));
  }, [data, selection, listScope]);

  useEffect(() => {
    const visibleCodes = items.map((item) => item.code);
    setSelection((prev) => {
      if (!prev || prev.scope !== listScope) return null;
      if (!data) return prev; // Same-scope refresh preserves only the tentative selection.
      const visible = new Set(visibleCodes);
      const keptCodes = prev.codes.filter((code) => visible.has(code));
      return keptCodes.length === prev.codes.length ? prev : { scope: listScope, codes: keptCodes };
    });
  }, [data, items, listScope]);

  const selectedSet = useMemo(() => new Set(selectedCodes), [selectedCodes]);
  const allVisibleSelected = items.length > 0 && items.every((item) => selectedSet.has(item.code));

  const toggleSelectCode = useCallback(
    (code: string) => {
      if (!batchEnabled || !items.some((item) => item.code === code)) return;
      const next = selectedSet.has(code)
        ? selectedCodes.filter((item) => item !== code)
        : [...selectedCodes, code];
      setSelection({ scope: listScope, codes: next });
    },
    [batchEnabled, items, selectedSet, selectedCodes, listScope]
  );

  const toggleSelectAllVisible = useCallback(() => {
    if (!batchEnabled) return;
    setSelection(
      allVisibleSelected ? null : { scope: listScope, codes: items.map((item) => item.code) }
    );
  }, [batchEnabled, allVisibleSelected, listScope, items]);

  const timeColumnLabel = getTimeColumnLabel(statusFilter);

  const orderColumns = useMemo(
    () =>
      ordersColumnHelper.columns([
      ordersColumnHelper.display({
        id: "select",
        enableSorting: false,
        enableHiding: false,
        header: () => (
          <input
            type="checkbox"
            aria-label="全选当前页订单"
            checked={allVisibleSelected}
            disabled={!batchEnabled}
            onChange={toggleSelectAllVisible}
          />
        ),
        cell: ({ row }) => {
          const item = row.original;
          const isSelected = selectedSet.has(item.code);
          return (
            <input
              type="checkbox"
              aria-label={`勾选订单 ${item.code}`}
              checked={isSelected}
              disabled={!batchEnabled}
              onKeyDown={(event) => event.stopPropagation()}
              onChange={() => toggleSelectCode(item.code)}
            />
          );
        },
      }),
      ordersColumnHelper.accessor((item) => item.code, {
        id: "code",
        header: "兑换码 / 外部单号",
        enableHiding: false,
        sortFn: "alphanumeric",
        cell: ({ row }) => {
          const item = row.original;
          return (
            <div className="stack-sm" style={{ gap: 3 }}>
              <strong className="mono" style={{ color: "var(--ink-1)", whiteSpace: "nowrap" }}>
                {item.code}
              </strong>
              <span style={{ fontSize: 12, color: "var(--ink-3)" }}>
                {item.external_order_id ||
                  item.remark ||
                  (item.status === "unused" ? "在库待发（未绑定订单）" : "未绑定外部单号")}
              </span>
            </div>
          );
        },
      }),
      ordersColumnHelper.accessor(
        (item) => `${getSkuShortLabel(item.sku_key)} ${getChannelLabel(item.channel)}`,
        {
          id: "sku_channel",
          header: "规格与渠道",
          enableHiding: true,
          sortFn: "alphanumeric",
          cell: ({ row }) => {
            const item = row.original;
            return (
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
            );
          },
        }
      ),
      ordersColumnHelper.accessor((item) => ORDER_STATUS_SORT_RANK[item.status] ?? 99, {
        id: "status",
        header: "当前状态",
        enableHiding: false,
        sortFn: "basic",
        cell: ({ row }) => {
          const item = row.original;
          const slaTone = getSlaBadgeTone(item);
          return (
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
                  <AlertTriangle size={13} aria-hidden="true" />
                  <span>超 24 小时</span>
                </span>
              )}
              {isDotTimeoutOrder(item) && (
                <GlassTooltip
                  content={
                    item.dot_timeout_alerted_at
                      ? `回信超时告警：${formatDateTime(item.dot_timeout_alerted_at)}`
                      : "Dot 回信已超时"
                  }
                >
                  <span className="badge badge-danger">
                    <AlertTriangle size={13} aria-hidden="true" />
                    <span>Dot 回信超时</span>
                  </span>
                </GlassTooltip>
              )}
              {item.dot_stage && (
                <span className={getDotStageBadgeClass(item.dot_stage)}>
                  Dot: {getDotStageLabel(item.dot_stage)}
                </span>
              )}
              <OrderErrorBadge item={item} />
            </div>
          );
        },
      }),
      ordersColumnHelper.accessor(
        (item) => item.buyer_email_masked || item.buyer_email || item.store_email || "",
        {
          id: "emails",
          header: "买家 / 商店邮箱",
          enableHiding: true,
          sortFn: "alphanumeric",
          cell: ({ row }) => renderOrderEmails(row.original),
        }
      ),
      ordersColumnHelper.accessor((item) => item.cost_usd ?? -1, {
        id: "upstream",
        header: "上游单号与成本",
        enableHiding: true,
        sortFn: "basic",
        sortDescFirst: true,
        cell: ({ row }) => {
          const item = row.original;
          return (
            <div className="stack-sm" style={{ gap: 3 }}>
              <span className="mono" style={{ fontSize: 12.5 }}>
                {item.upstream_order_code || "-"}
              </span>
              <span className="mono" style={{ fontSize: 12, color: "var(--ink-3)" }}>
                {formatUsd(item.cost_usd)}
              </span>
              {item.upstream_refund_usd !== null && item.upstream_refund_usd !== undefined && (
                <span className="mono admin-refund-tag">
                  实退 {formatUsd(item.upstream_refund_usd)}
                </span>
              )}
            </div>
          );
        },
      }),
      ordersColumnHelper.accessor((item) => getOrderSortTimestamp(item, statusFilter), {
        id: "time",
        header: timeColumnLabel,
        enableHiding: true,
        sortFn: "basic",
        sortDescFirst: true,
        cell: ({ row }) => renderOrderTimeCell(row.original, statusFilter),
      }),
    ]),
    [
      allVisibleSelected,
      batchEnabled,
      selectedSet,
      statusFilter,
      timeColumnLabel,
      toggleSelectAllVisible,
      toggleSelectCode,
    ]
  );

  const ordersTable = useTable({
    features: ordersTableFeatures,
    data: items,
    columns: orderColumns,
    getRowId: (item) => item.code,
    state: {
      sorting,
      columnVisibility,
    },
    onSortingChange: setSorting,
    onColumnVisibilityChange: setColumnVisibility,
  });

  const tableRows = ordersTable.getRowModel().rows;
  const sortedVisibleCodesKey = tableRows.map((row) => row.original.code).join("\n");

  useEffect(() => {
    onVisibleCodesChange?.(sortedVisibleCodesKey ? sortedVisibleCodesKey.split("\n") : []);
  }, [sortedVisibleCodesKey, onVisibleCodesChange]);

  const hideableColumns = ordersTable
    .getAllLeafColumns()
    .filter((column) => column.getCanHide());
  const hiddenColumnCount = hideableColumns.filter((column) => !column.getIsVisible()).length;

  const captureBatchTarget = (): BatchTarget | null =>
    batchEnabled && data && selectedCodes.length > 0 ? { snapshot: data, codes: [...selectedCodes] } : null;

  const isCurrentBatchTarget = (target: BatchTarget) =>
    batchEnabled && target.snapshot === data && target.codes.length > 0 &&
    target.codes.length === selectedSet.size && target.codes.every((code) => selectedSet.has(code));

  const openBatchConfirm = (action: ConfirmedBatchAction) => {
    const target = captureBatchTarget();
    if (!target) return;
    if (action === "revoke") setBatchRevokeReason("后台批量作废");
    setBatchConfirm({ action, target });
  };

  const runBatchAction = async (action: AdminBatchActionType, target: BatchTarget | null) => {
    // Recheck inside the submission handler as well as disabling the rendered controls.
    if (batchInFlight.current || !target || !isCurrentBatchTarget(target)) return;
    batchInFlight.current = true;
    setBatchBusy(action);
    setBatchResults(null);
    const actionLabel = BATCH_ACTION_LABELS[action];
    let refreshAfter = true;
    try {
      const resp = await batchActionAdminCodes(token, {
        codes: target.codes,
        action,
        reason: action === "revoke" ? batchRevokeReason.trim() || "后台批量作废" : undefined,
      });
      const rowsByCode = new Map(resp.results.map((item) => [item.code, item]));
      const rows = target.codes.map((code) => rowsByCode.get(code) ?? {
        code,
        ok: false,
        unconfirmed: true,
        message: "未返回处理结果，请先核对订单。",
      });
      const succeeded = rows.filter((item) => item.ok).length;
      setBatchResults({ action, rows });
      pushToast(
        `批量${actionLabel}：${succeeded} 单处理成功，${rows.length - succeeded} 单需查看明细`,
        succeeded === rows.length ? "success" : succeeded > 0 ? "info" : "error"
      );
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        refreshAfter = false;
        onUnauthorized();
        return;
      }
      // A connection or gateway failure does not prove that the server did nothing.
      setBatchResults({
        action,
        rows: target.codes.map((code) => ({
          code,
          ok: false,
          unconfirmed: true,
          message: "未确认执行结果，请先核对订单，再决定是否重试。",
        })),
      });
      pushToast("批量操作结果未确认，请查看明细，不要直接重试。", "error");
    } finally {
      setBatchConfirm(null);
      setSelection(null);
      if (refreshAfter) {
        refreshList();
        onMutated?.();
      }
      batchInFlight.current = false;
      setBatchBusy(null);
    }
  };

  const confirmationStale = batchConfirm !== null && batchBusy === null && !isCurrentBatchTarget(batchConfirm.target);
  const batchSucceeded = batchResults?.rows.filter((item) => item.ok).length ?? 0;
  const batchUnknown = batchResults?.rows.filter((item) => item.unconfirmed).length ?? 0;

  return (
    <div className="stack-lg admin-orders-page">
      <header className="admin-header ops-section-head">
        <div className="admin-header-copy">
          <h1 className="admin-page-title">订单</h1>
          <p className="admin-page-sub">
            点开订单看发货进度，重试前先确认上游没重复扣款。
          </p>
        </div>
        <div className="orders-header-meta">
          <span className="badge badge-neutral tabular" aria-live="polite">
            {loading ? "正在更新订单" : error ? "订单列表未确认" : `共 ${total} 条`}
          </span>
          <GlassTooltip content="排除已作废以及上游状态为 cancelled/refunded 的订单">
            <label className="admin-inline-check">
              <input
                type="checkbox"
                checked={excludeInactiveExport}
                onChange={(event) => setExcludeInactiveExport(event.target.checked)}
              />
              <span>排除作废、取消和退款</span>
            </label>
          </GlassTooltip>
          <div className="orders-toolbar-actions">
            <GlassTooltip content="仅按日期和渠道导出有上游单号的记录，忽略其他筛选和分页">
              <button
                type="button"
                className={`btn btn-secondary btn-sm ${exportingCsv ? "is-loading" : ""}`}
                disabled={exportingCsv || dateRangeInvalid}
                aria-busy={exportingCsv}
                aria-describedby={exportScopeId}
                onClick={() => void handleExportCsv()}
              >
                {exportingCsv ? (
                  <RefreshCw size={14} className="icon-spin" aria-hidden="true" />
                ) : (
                  <Download size={14} aria-hidden="true" />
                )}
                <span>{exportingCsv ? "导出中..." : "导出 CSV"}</span>
              </button>
            </GlassTooltip>
            <button
              ref={colVisRefs.setReference}
              type="button"
              className={`btn btn-secondary btn-sm admin-col-vis-trigger ${
                colVisOpen || hiddenColumnCount > 0 ? "is-active" : ""
              }`}
              aria-expanded={colVisOpen}
              aria-haspopup="dialog"
              aria-label="配置表格显示列"
              {...getColVisReferenceProps()}
            >
              <SlidersHorizontal size={14} aria-hidden="true" />
              <span>列显示</span>
              {hiddenColumnCount > 0 ? (
                <span className="col-vis-trigger-badge tabular" aria-label={`已隐藏 ${hiddenColumnCount} 列`}>
                  -{hiddenColumnCount}
                </span>
              ) : null}
            </button>
            {colVisMounted ? (
              <FloatingPortal>
                <FloatingFocusManager context={colVisContext} modal={false} initialFocus={-1}>
                  <div
                    ref={colVisRefs.setFloating}
                    style={colVisFloatingStyles}
                    className="glass-popover-positioner"
                    {...getColVisFloatingProps()}
                  >
                    <div
                      style={colVisTransitionStyles}
                      className="glass-popover"
                      aria-label="表格列显示设置"
                    >
                      <div className="glass-popover-heading">
                        <span>显示列</span>
                        <span className="tabular">
                          {hideableColumns.length - hiddenColumnCount}/{hideableColumns.length}
                        </span>
                      </div>
                      {hideableColumns.map((column) => {
                        const label =
                          typeof column.columnDef.header === "string"
                            ? column.columnDef.header
                            : column.id;
                        return (
                          <label key={column.id} className="col-vis-item">
                            <input
                              type="checkbox"
                              checked={column.getIsVisible()}
                              onChange={column.getToggleVisibilityHandler()}
                            />
                            <span>{label}</span>
                          </label>
                        );
                      })}
                      {hiddenColumnCount > 0 ? (
                        <div className="col-vis-footer">
                          <button
                            type="button"
                            className="col-vis-reset-btn"
                            onClick={() => setColumnVisibility({})}
                          >
                            恢复默认
                          </button>
                        </div>
                      ) : null}
                    </div>
                  </div>
                </FloatingFocusManager>
              </FloatingPortal>
            ) : null}
            <button
              type="button"
              className={`btn btn-secondary btn-sm ${loading ? "is-loading" : ""}`}
              disabled={loading}
              aria-busy={loading}
              onClick={refreshList}
            >
              <RefreshCw size={14} className={loading ? "icon-spin" : undefined} aria-hidden="true" />
              <span>刷新</span>
            </button>
          </div>
        </div>
      </header>
      <p id={exportScopeId} className="sr-only">
        对账 CSV 仅按日期和渠道导出有上游单号的记录，忽略其他筛选和分页，仅供对账。
      </p>

      {batchResults && (
        <section className="ops-card stack-sm" aria-label="批量操作结果">
          <div className="row-between" style={{ gap: 8, flexWrap: "wrap" }}>
            <h2 className="card-title" tabIndex={-1} ref={batchResultHeading}>
              批量操作结果 · {BATCH_ACTION_LABELS[batchResults.action]}
            </h2>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setBatchResults(null)}>
              关闭结果
            </button>
          </div>
          <p className="card-subtitle" role="status">
            {[
              batchSucceeded > 0 ? `处理成功 ${batchSucceeded} 单` : "",
              batchResults.rows.length > batchSucceeded + batchUnknown
                ? `未成功 ${batchResults.rows.length - batchSucceeded - batchUnknown} 单`
                : "",
              batchUnknown > 0 ? `未确认 ${batchUnknown} 单` : "",
            ].filter(Boolean).join("，")}。
            {batchSucceeded > 0 ? "处理成功不等于已经交付。" : ""}
          </p>
          <ul className="stack-xs" style={{ listStyle: "none", padding: 0, margin: 0 }}>
            {batchResults.rows.map((item) => (
              <li className="row" style={{ gap: 8, flexWrap: "wrap" }} key={item.code}>
                <button type="button" className="btn btn-ghost btn-sm mono" onClick={() => onSelectCode(item.code)}>
                  {item.code}
                </button>
                <span className={item.ok ? "badge badge-success" : "badge badge-neutral"}>
                  {item.ok ? "处理成功" : item.unconfirmed ? "结果未确认" : "未成功"}
                </span>
                <span style={{ overflowWrap: "anywhere" }}>
                  {item.ok ? item.status && getRawStatusLabel(item.status) : formatOrderErrorMessage(item.error_code, item.message || item.error)}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="admin-toolbar-glass ops-card" aria-label="订单筛选工具栏">
        <div className="orders-toolbar-row1">
          <div className="pill-scroller orders-status-tabs" role="tablist" aria-label="按订单状态筛选">
            {STATUS_TABS.map((tab) => {
              const tabCount =
                tab.countKey &&
                counts &&
                !statusFilter &&
                !quickFilter &&
                !skuFilter &&
                !channelFilter &&
                !batchIdFilter &&
                !errorCodeFilter &&
                !searchQuery &&
                !startDateFilter &&
                !endDateFilter
                  ? counts[tab.countKey]
                  : undefined;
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
                      className={`filter-pill-count tabular ${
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
        </div>

        <form className="orders-toolbar-form" onSubmit={handleSearchSubmit}>
          <div className="orders-toolbar-row2">
            <div className="orders-search-box">
              <Search size={14} className="orders-search-icon" aria-hidden="true" />
              <input
                type="search"
                className="input orders-search-input"
                placeholder="搜兑换码、单号、邮箱或备注…"
                aria-label="搜索订单关键词"
                enterKeyHint="search"
                value={searchDraft}
                onChange={(event) => setSearchDraft(event.target.value)}
                onKeyDown={handleSearchKeyDown}
              />
              <button type="submit" className="btn btn-primary btn-sm orders-search-submit">
                查询
              </button>
            </div>

            <DateRangePicker
              startDate={startDateFilter}
              endDate={endDateFilter}
              invalid={dateRangeInvalid}
              onChange={({ startDate, endDate }) =>
                updateParams({ start_date: startDate, end_date: endDate })
              }
            />

            <div
              className="admin-quick-filters order-family"
              role="group"
              aria-label="Google / Gemini 规格"
            >
              <span className="admin-quick-filter-label">Google / Gemini</span>
              {FAMILY_OPTIONS.map(({ value, shortLabel }) => (
                <button
                  key={value}
                  type="button"
                  className={`filter-pill ${skuFilter === value ? "is-active" : ""}`}
                  aria-pressed={skuFilter === value}
                  onClick={() => changeSkuFilter(skuFilter === value ? "" : value)}
                >
                  {shortLabel}
                </button>
              ))}
            </div>

            <div className="admin-quick-filters" role="group" aria-label="异常快捷筛选">
              <span className="admin-quick-filter-label">异常</span>
              {QUICK_FILTER_OPTIONS.map((option) => {
                const isActiveQuick = quickFilter === option.value;
                return (
                  <GlassTooltip key={option.value} content={option.title}>
                    <button
                      type="button"
                      aria-pressed={isActiveQuick}
                      className={`filter-pill admin-quick-pill is-tone-${option.tone} ${
                        isActiveQuick ? "is-active" : ""
                      }`}
                      onClick={() =>
                        updateParams({
                          quick_filter: isActiveQuick ? "" : option.value,
                          quick: "",
                          status: "",
                          ...(option.value === "exclusive_vip" && !isActiveQuick
                            ? { sku_key: "ultra_exclusive_admin" } : {}),
                        })
                      }
                    >
                      <span>{option.label}</span>
                    </button>
                  </GlassTooltip>
                );
              })}
              {batchIdFilter && (
                <GlassTooltip content="点击清除批次筛选">
                  <button
                    type="button"
                    className="filter-pill is-active"
                    onClick={() => updateParams({ batch_id: "" })}
                  >
                    <span className="mono">批次：{batchIdFilter}</span>
                    <X size={13} aria-hidden="true" />
                  </button>
                </GlassTooltip>
              )}
            </div>

            <div className="orders-row2-tail">
              <button
                type="button"
                className={`btn btn-secondary btn-sm orders-more-toggle ${
                  moreFiltersOpen || secondaryFilterCount > 0 ? "is-active" : ""
                }`}
                aria-expanded={moreFiltersOpen}
                onClick={() => setMoreFiltersOpen((open) => !open)}
              >
                <Filter size={14} aria-hidden="true" />
                <span>更多筛选</span>
                {secondaryFilterCount > 0 && (
                  <span className="orders-more-badge tabular">{secondaryFilterCount}</span>
                )}
              </button>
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
          </div>

          {moreFiltersOpen && (
            <div className="orders-more-filters">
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
                onChange={(event) => changeSkuFilter(event.target.value)}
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

              <div className="input-wrap">
                <input
                  type="text"
                  list="admin-error-code-options"
                  className="input mono"
                  placeholder="错误码（可选常见异常）"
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

              <button type="submit" className="btn btn-primary btn-sm">
                应用筛选
              </button>
            </div>
          )}
        </form>
      </section>

      {error && (
        <div className="callout callout-danger" role="alert">
          <AlertCircle size={18} className="callout-icon" aria-hidden="true" />
          <div>{error}</div>
        </div>
      )}

      {error ? null : loading ? (
        <div className="ops-card stack" aria-busy="true" aria-label="正在加载订单">
          <div className="skeleton" style={{ height: 22, width: "42%" }} />
          <div className="skeleton" style={{ height: 48, width: "100%" }} />
          <div className="skeleton" style={{ height: 48, width: "100%" }} />
          <div className="skeleton" style={{ height: 48, width: "100%" }} />
        </div>
      ) : items.length === 0 ? (
        <div className="ops-card stack orders-empty-state">
          <span className="orders-empty-icon" aria-hidden="true">
            <Inbox size={26} />
          </span>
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
                    ? "目前没有卡在下单中的订单。"
                    : quickFilter === "needs_review"
                      ? "目前没有需人工处理的异常订单。"
                      : quickFilter === "exclusive_vip"
                        ? "当前筛选条件下没有独享整组专线订单。"
                : statusFilter === ""
              ? "「全部」里不含未发出的库存码；可清空搜索，或切到「在库待发」查看。"
              : "可尝试清空搜索词或切换上方状态标签页查看其他记录。"}
          </p>
          {page > 1 && (
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => updateParams({ page: 1 }, false)}>
              回到第一页
            </button>
          )}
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
          <div className="ops-table-wrap table-wrap">
            <table className="ops-table data-table">
              <thead>
                {ordersTable.getHeaderGroups().map((headerGroup) => (
                  <tr key={headerGroup.id}>
                    {headerGroup.headers.map((header) => {
                      const isSelectCol = header.column.id === "select";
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
                        <th
                          key={header.id}
                          className={isSelectCol ? "admin-check-col" : undefined}
                          aria-sort={ariaSort}
                        >
                          {header.isPlaceholder ? null : canSort ? (
                            <button
                              type="button"
                              className={`table-sort-btn ${sorted ? "is-sorted" : ""}`}
                              onClick={header.column.getToggleSortingHandler()}
                            >
                              <span>
                                <ordersTable.FlexRender header={header} />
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
                            <ordersTable.FlexRender header={header} />
                          )}
                        </th>
                      );
                    })}
                  </tr>
                ))}
              </thead>
              <tbody>
                {tableRows.map((row) => {
                  const item = row.original;
                  const isSelected = selectedSet.has(item.code);
                  return (
                    <tr
                      key={row.id}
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
                      {row.getVisibleCells().map((cell) => {
                        const isSelectCol = cell.column.id === "select";
                        return (
                          <td
                            key={cell.id}
                            className={isSelectCol ? "admin-check-col" : undefined}
                            onClick={
                              isSelectCol ? (event) => event.stopPropagation() : undefined
                            }
                          >
                            <ordersTable.FlexRender cell={cell} />
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="mobile-order-list">
            {tableRows.map((row) => {
              const item = row.original;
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
                        disabled={!batchEnabled}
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
                      <GlassTooltip
                        content={
                          item.dot_timeout_alerted_at
                            ? `回信超时告警：${formatDateTime(item.dot_timeout_alerted_at)}`
                            : "Dot 回信已超时"
                        }
                      >
                        <span className="badge badge-danger">Dot 回信超时</span>
                      </GlassTooltip>
                    )}
                    {item.dot_stage && (
                      <span className={getDotStageBadgeClass(item.dot_stage)}>
                        Dot: {getDotStageLabel(item.dot_stage)}
                      </span>
                    )}
                    <OrderErrorBadge item={item} />
                  </div>
                  <span className="mono">{formatMobileOrderTime(item, statusFilter)}</span>
                </div>
              </div>
              );
            })}
          </div>

          {totalPages > 1 && (
            <div className="row-between admin-pagination-bar">
              <span className="tabular" style={{ fontSize: 13, color: "var(--ink-3)" }}>
                第 {currentPage} / {totalPages} 页 · 共 {total} 条
              </span>
              <div className="row">
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={currentPage <= 1 || loading}
                  onClick={() => updateParams({ page: Math.max(1, currentPage - 1) }, false)}
                >
                  <ChevronLeft size={15} aria-hidden="true" />
                  <span>上一页</span>
                </button>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={currentPage >= totalPages || loading}
                  onClick={() => updateParams({ page: Math.min(totalPages, currentPage + 1) }, false)}
                >
                  <span>下一页</span>
                  <ChevronRight size={15} aria-hidden="true" />
                </button>
              </div>
            </div>
          )}
        </>
      )}

      {selectedCodes.length > 0 && (
        <div className="admin-batch-bar ops-sticky-bar" role="region" aria-label="批量订单操作栏">
          <div className="admin-batch-bar-meta">
            <strong>当前页已选 {selectedCodes.length} 单</strong>
            {draftFiltersChanged && <span role="status">筛选条件已修改，请先查询再操作。</span>}
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              disabled={batchBusy !== null}
              onClick={() => setSelection(null)}
            >
              取消全选
            </button>
          </div>
          <div className="admin-batch-bar-actions">
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={!batchEnabled}
              onClick={() => void runBatchAction("recheck", captureBatchTarget())}
            >
              {batchBusy === "recheck" ? "重查中…" : "批量重查"}
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={!batchEnabled}
              onClick={() => openBatchConfirm("retry")}
            >
              {batchBusy === "retry" ? "重试中…" : "批量重试"}
            </button>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={!batchEnabled}
              onClick={() => openBatchConfirm("switch_to_canboso")}
            >
              {batchBusy === "switch_to_canboso" ? "切换中…" : "批量转 Canboso 直连"}
            </button>
            <button
              type="button"
              className="btn btn-danger-outline btn-sm"
              disabled={!batchEnabled}
              onClick={() => openBatchConfirm("revoke")}
            >
              批量作废
            </button>
          </div>
        </div>
      )}

      <ConfirmDialog
        open={batchConfirm !== null}
        title={`确认批量${batchConfirm ? BATCH_ACTION_LABELS[batchConfirm.action] : ""}（共 ${batchConfirm?.target.codes.length ?? 0} 单）？`}
        confirmLabel={`确认批量${batchConfirm ? BATCH_ACTION_LABELS[batchConfirm.action] : ""}`}
        confirmVariant={batchConfirm?.action === "revoke" ? "danger" : "primary"}
        busy={batchBusy !== null && batchBusy === batchConfirm?.action}
        confirmDisabled={confirmationStale}
        errorMessage={confirmationStale ? "清单已更新，请关闭后重新核对。" : null}
        onConfirm={() => {
          if (batchConfirm) void runBatchAction(batchConfirm.action, batchConfirm.target);
        }}
        onClose={() => {
          if (!batchInFlight.current) setBatchConfirm(null);
        }}
      >
        {batchConfirm && (
          <>
            <p style={{ fontSize: 13.5, color: "var(--ink-2)" }}>
              {batchConfirm.action === "revoke"
                ? "作废后买家就不能再领这些码了；已经发货完成的订单会自动跳过保护。"
                : batchConfirm.action === "switch_to_canboso"
                  ? "切换至 Canboso 直连可能会重新向上游下单扣款，操作前请先确认这些单上游还没扣过钱。"
                  : "重新发起发货可能会立刻向上游下单扣款，操作前请先确认这些单上游还没扣过钱。"}
            </p>
            <ul aria-label="本次操作的兑换码" style={{ maxHeight: "9rem", overflowY: "auto", margin: 0, paddingInlineStart: 24 }}>
              {batchConfirm.target.codes.map((code) => <li key={code} className="mono">{code}</li>)}
            </ul>
            {batchConfirm.action === "revoke" && (
              <div className="field-group">
                <label className="field-label" htmlFor="batch-revoke-reason"><span>作废原因</span></label>
                <input
                  id="batch-revoke-reason"
                  type="text"
                  className="input"
                  value={batchRevokeReason}
                  onChange={(event) => setBatchRevokeReason(event.target.value)}
                  disabled={batchBusy !== null || confirmationStale}
                  placeholder="例如：买家已退款 / 重复发码"
                />
              </div>
            )}
          </>
        )}
      </ConfirmDialog>
    </div>
  );
}
