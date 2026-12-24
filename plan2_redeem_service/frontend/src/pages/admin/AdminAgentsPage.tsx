import {
  Fragment,
  useCallback,
  useEffect,
  useMemo,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import { useSearchParams } from "react-router-dom";
import {
  ApiError,
  adjustAdminAgentWallet,
  createAdminAgent,
  getAdminAgentOverridePrices,
  getAdminAgentPricing,
  listAdminAgentApiLogs,
  listAdminAgentLedger,
  listAdminAgentOrders,
  listAdminAgents,
  refundAdminAgentOrderUnused,
  resetAdminAgentCredentials,
  updateAdminAgent,
  updateAdminAgentOverridePrices,
  updateAdminAgentPricing,
  type AdminAgentOverridePriceItemCompat,
  type AdminAgentsSummaryCompat,
} from "../../api/adminClient";
import { CastoriceIcon } from "../../components/CastoriceIcon";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { CopyButton } from "../../components/CopyButton";
import { GlassTooltip } from "../../components/GlassTooltip";
import { ToneBadge } from "../../components/StatusBadge";
import { useToast } from "../../components/ToastProvider";
import { useNativeDialog } from "../../components/useNativeDialog";
import "../../styles/admin-ops-pages.css";
import type {
  AdminAgentApiLogItem,
  AdminAgentCredentials,
  AdminAgentPricingItem,
  AdminUpdateAgentPricingRequest,
  AgentAccount,
  AgentOrderCodeItem,
  AgentOrderItem,
  AgentTier,
  AgentWalletLedgerItem,
  SkuKey,
} from "../../types/api";
import {
  MAINTENANCE_SKU_KEYS,
  SKU_CATEGORY_ORDER,
  compareSkuOrder,
  formatDateTime,
  formatFen,
  formatSignedFen,
  formatUsd,
  getAgentSourceLabel,
  getAgentTierLabel,
  getLedgerEntryLabel,
  getSkuCategory,
  getSkuCategoryLabel,
  getSkuCategoryShortLabel,
  getSkuShortLabel,
  getSkuSpecSummary,
} from "../../utils/format";
import { getCodeStatusMeta } from "../../utils/adminFormat";

interface AdminAgentsPageProps {
  token: string;
  onUnauthorized: () => void;
  onMutated: () => void;
  onOpenCode: (code: string) => void;
}

type AgentsSubTab = "accounts" | "pricing" | "ledger" | "logs";
type LedgerSubView = "orders" | "wallet";

interface PricingDraftRow {
  sku_key: SkuKey;
  title: string;
  enabled: boolean;
  priceYuan: string;
  retailYuan: string;
  maxQty: string;
  reserveMin: string;
  upstreamCostUsd: number | null;
  maxCostUsd: number | null;
  upstreamAvailable: number | null;
  dirty: boolean;
}

interface OverrideDraftRow {
  sku_key: SkuKey;
  title: string;
  globalEnabled: boolean;
  defaultPriceFen: number;
  overrideMode: "inherit" | "force_on" | "force_off";
  overridePriceYuan: string;
  initialPriceYuan: string;
  upstreamCostUsd: number | null;
  costRmbFen: number | null;
  estCostFen: number | null;
  estProfitFen: number | null;
  backendIsInverted?: boolean;
}

const VALID_SUB_TABS = new Set<AgentsSubTab>(["accounts", "pricing", "ledger", "logs"]);
const QUICK_RECHARGE_AMOUNTS = [100, 500, 1000, 2000, 5000] as const;
const QUICK_DEBIT_AMOUNTS = [50, 100, 500, 1000] as const;

function useDebouncedValue<T>(value: T, delayMs = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), delayMs);
    return () => window.clearTimeout(timer);
  }, [value, delayMs]);
  return debounced;
}

function getPaymentMethodLabel(method?: string | null): string {
  switch ((method || "").toLowerCase()) {
    case "alipay":
      return "支付宝";
    case "wechat":
      return "微信转账";
    case "bank":
      return "银行卡";
    case "manual":
      return "手工记账";
    default:
      return method || "-";
  }
}

function parseBoundedInt(raw: string, min: number, max: number): number | null {
  const trimmed = raw.trim();
  if (!/^\d+$/.test(trimmed)) return null;
  const num = Number(trimmed);
  if (!Number.isSafeInteger(num) || num < min || num > max) return null;
  return num;
}

function getAgentName(agent: { display_name?: string; name?: string; username?: string }): string {
  return agent.display_name || agent.name || agent.username || "-";
}

function getAgentTip(agent: AgentAccount): string {
  return agent.custom_aftersales_tip ?? agent.custom_aftersale_hint ?? "";
}

const MAX_AGENT_AMOUNT_FEN = 100_000_000;

function fenToYuanInput(fen: number | null | undefined): string {
  if (fen === null || fen === undefined || !Number.isFinite(fen)) return "";
  return (fen / 100).toFixed(2);
}

function parseYuanToFen(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const match = /^(\d+)(?:\.(\d{1,2}))?$/.exec(trimmed);
  if (!match) return null;
  const whole = Number(match[1]);
  const frac = Number((match[2] ?? "").padEnd(2, "0"));
  if (!Number.isSafeInteger(whole) || !Number.isSafeInteger(frac)) return null;
  const fen = whole * 100 + frac;
  if (!Number.isSafeInteger(fen) || fen < 0 || fen > MAX_AGENT_AMOUNT_FEN) return null;
  return fen;
}

function buildUniqueRefNo(entryType: string, paymentMethod: string): string {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  const stamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}${pad(
    now.getHours()
  )}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
  const rand = Math.random().toString(36).slice(2, 6).toUpperCase();
  const prefix =
    entryType === "recharge"
      ? paymentMethod.toUpperCase()
      : entryType === "adjust_plus"
        ? "ADJPLUS"
        : "ADJMINUS";
  return `${prefix}-${stamp}-${rand}`;
}

function getTierTone(tier: string): "neutral" | "info" | "warning" | "success" {
  switch (tier) {
    case "vip":
      return "warning";
    case "gold":
      return "success";
    case "silver":
      return "info";
    default:
      return "neutral";
  }
}

function getPricingEnabled(item: AdminAgentPricingItem): boolean {
  return Boolean(item.agent_enabled ?? item.enabled ?? false);
}

function getPricingDefaultFen(item: AdminAgentPricingItem): number {
  return item.default_price_fen ?? item.price_fen ?? 0;
}

function getPricingReserveMin(item: AdminAgentPricingItem): number {
  return item.min_upstream_reserve ?? item.upstream_reserve_min ?? 2;
}

function getOrderQty(order: AgentOrderItem): number {
  return order.quantity ?? order.qty ?? order.codes?.length ?? 0;
}

function getOrderExternalId(order: AgentOrderItem): string {
  return order.external_order_id || order.out_trade_no || "";
}

function getOrderCodeItems(order: AgentOrderItem): AgentOrderCodeItem[] {
  const detailed = order.code_items ?? order.items;
  if (detailed && detailed.length > 0) return detailed;
  return (order.codes || []).map((code) => ({ code, status: "unused" }));
}

function getOrderUnusedCount(order: AgentOrderItem): number {
  if (typeof order.unused_count === "number") return order.unused_count;
  const detailed = order.code_items ?? order.items;
  if (detailed && detailed.length > 0) {
    return detailed.filter((item) => item.status === "unused").length;
  }
  return order.status === "refunded" ? 0 : order.codes?.length ?? 0;
}

function buildWechatHandoffText(
  agent: AgentAccount,
  credentials: AdminAgentCredentials,
  fallbackOrigin: string
): string {
  const portalUrl = credentials.portal_url || `${fallbackOrigin}/agent`;
  const lines = [
    `【代理入驻凭证｜请妥善保管】`,
    `代理名称：${getAgentName(agent)}`,
    `代理工作台：${portalUrl}`,
    `登录账号：${credentials.username}`,
  ];
  if (credentials.password) {
    lines.push(`初始密码：${credentials.password}`);
  }
  if (credentials.api_key) {
    lines.push(`API Key：${credentials.api_key}`);
  }
  if (credentials.api_secret) {
    lines.push(`API Secret：${credentials.api_secret}`);
  }
  lines.push(
    `使用说明：登录后可在「工作台与钱包」查看余额与收款指引，「手动提货台」随时拿货，「订单与账单」导出未用兑换码与对账，「API 自动发货」内含闲鱼/淘宝阿奇索、链动小铺与通用 OpenAPI 一键抄作业模板。`
  );
  lines.push(
    `充值提示：请按工作台收款指引转账，转账备注「代理充值 ${credentials.username}」并联系管理员核账入池。`
  );
  return lines.join("\n");
}

interface OpsModalDialogProps {
  open: boolean;
  ariaLabel: string;
  title: string;
  subtitle?: string;
  wide?: boolean;
  busy?: boolean;
  footerSplit?: boolean;
  footer?: ReactNode;
  onRequestClose: () => void;
  children: ReactNode;
}

function OpsModalDialog({
  open,
  ariaLabel,
  title,
  subtitle,
  wide = false,
  busy = false,
  footerSplit = false,
  footer,
  onRequestClose,
  children,
}: OpsModalDialogProps) {
  const { dialogRef, handlePointerDown, handleClick, requestClose } = useNativeDialog({
    open,
    busy,
    onClose: onRequestClose,
  });

  return (
    <dialog
      ref={dialogRef}
      className={`native-dialog ops-modal-dialog ${wide ? "is-wide" : ""}`}
      aria-label={ariaLabel}
      onPointerDown={handlePointerDown}
      onClick={handleClick}
    >
      {open && (
        <>
          <div className="ops-modal-header">
            <div>
              <h3 className="ops-modal-title">{title}</h3>
              {subtitle && <p className="ops-modal-sub">{subtitle}</p>}
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              aria-label="关闭弹窗"
              disabled={busy}
              onClick={requestClose}
            >
              <CastoriceIcon name="close" size={18} />
            </button>
          </div>
          <div className="ops-modal-body stack">{children}</div>
          {footer && (
            <div className={`ops-modal-footer ${footerSplit ? "ops-modal-footer--split" : ""}`}>
              {footer}
            </div>
          )}
        </>
      )}
    </dialog>
  );
}

export function AdminAgentsPage({
  token,
  onUnauthorized,
  onMutated,
  onOpenCode,
}: AdminAgentsPageProps) {
  const { pushToast } = useToast();
  const [searchParams, setSearchParams] = useSearchParams();

  const activeSubTab: AgentsSubTab = useMemo(() => {
    const raw = (searchParams.get("tab") || "accounts").toLowerCase() as AgentsSubTab;
    return VALID_SUB_TABS.has(raw) ? raw : "accounts";
  }, [searchParams]);

  const switchSubTab = useCallback(
    (next: AgentsSubTab) => {
      const nextParams = new URLSearchParams(searchParams);
      nextParams.set("tab", next);
      setSearchParams(nextParams, { replace: true });
    },
    [searchParams, setSearchParams]
  );

  // Core summary & agents list
  const [summary, setSummary] = useState<AdminAgentsSummaryCompat | null>(null);
  const [agents, setAgents] = useState<AgentAccount[]>([]);
  const [allAgentOptions, setAllAgentOptions] = useState<AgentAccount[]>([]);
  const [agentsLoading, setAgentsLoading] = useState(false);
  const [agentsError, setAgentsError] = useState<string | null>(null);
  const [accountStatusFilter, setAccountStatusFilter] = useState<"" | "active" | "frozen">("");
  const [accountSearch, setAccountSearch] = useState("");
  const debouncedAccountSearch = useDebouncedValue(accountSearch, 300);

  // Modals: Create / Credentials Handoff
  const [createOpen, setCreateOpen] = useState(false);
  const [createBusy, setCreateBusy] = useState(false);
  const [createForm, setCreateForm] = useState({
    display_name: "",
    username: "",
    password: "",
    tier: "gold" as AgentTier,
    discountPct: "100",
    contact: "",
    custom_aftersales_tip: "",
    note: "",
    allow_self_refund_unused: true,
    require_api_signature: false,
  });
  const [handoffModal, setHandoffModal] = useState<{
    title: string;
    agent: AgentAccount;
    credentials: AdminAgentCredentials;
  } | null>(null);
  const [handoffCopied, setHandoffCopied] = useState(false);
  const [handoffCloseConfirmOpen, setHandoffCloseConfirmOpen] = useState(false);

  // Modal: Wallet Adjust + ConfirmDialog two-step
  const [walletAgent, setWalletAgent] = useState<AgentAccount | null>(null);
  const [walletForm, setWalletForm] = useState({
    entry_type: "recharge" as "recharge" | "adjust_plus" | "adjust_minus",
    amount_yuan: "",
    payment_method: "alipay",
    ref_no: "",
    note: "",
  });
  const [walletError, setWalletError] = useState<string | null>(null);
  const [walletConfirmOpen, setWalletConfirmOpen] = useState(false);
  const [walletConfirmError, setWalletConfirmError] = useState<string | null>(null);
  const [walletBusy, setWalletBusy] = useState(false);

  // Modal: Edit Agent + Reset Credentials
  const [editAgent, setEditAgent] = useState<AgentAccount | null>(null);
  const [editForm, setEditForm] = useState({
    display_name: "",
    tier: "gold",
    discountPct: "100",
    contact: "",
    note: "",
    ip_whitelist: "",
    rate_limit_rpm: "120",
    custom_aftersales_tip: "",
    allow_self_refund_unused: true,
    require_api_signature: false,
    api_enabled: true,
  });
  const [editBusy, setEditBusy] = useState(false);
  const [resetMode, setResetMode] = useState<{
    agent: AgentAccount;
    reset_password: boolean;
    reset_api_keys: boolean;
    new_password: string;
  } | null>(null);
  const [resetBusy, setResetBusy] = useState(false);
  const [resetError, setResetError] = useState<string | null>(null);

  // ConfirmDialog: Freeze / Unfreeze Agent
  const [toggleStatusAgent, setToggleStatusAgent] = useState<AgentAccount | null>(null);
  const [toggleStatusBusy, setToggleStatusBusy] = useState(false);
  const [toggleStatusError, setToggleStatusError] = useState<string | null>(null);

  // Modal: Per-agent Override Prices
  const [overrideAgent, setOverrideAgent] = useState<AgentAccount | null>(null);
  const [overrideRows, setOverrideRows] = useState<OverrideDraftRow[]>([]);
  const [overrideFxRate, setOverrideFxRate] = useState(7.3);
  const [overrideDiscountPct, setOverrideDiscountPct] = useState("100");
  const [initialOverrideDiscountPct, setInitialOverrideDiscountPct] = useState("100");
  const [overrideSearch, setOverrideSearch] = useState("");
  const [overrideLoading, setOverrideLoading] = useState(false);
  const [overrideSaving, setOverrideSaving] = useState(false);

  // Sub-tab 2: Global Pricing
  const [fxRateInput, setFxRateInput] = useState("7.30");
  const [baselineFxRate, setBaselineFxRate] = useState("7.30");
  const [rechargeGuideInput, setRechargeGuideInput] = useState("");
  const [baselineRechargeGuide, setBaselineRechargeGuide] = useState("");
  const [pricingRows, setPricingRows] = useState<PricingDraftRow[]>([]);
  const [pricingLoaded, setPricingLoaded] = useState(false);
  const [pricingLoading, setPricingLoading] = useState(false);
  const [pricingSaving, setPricingSaving] = useState(false);
  const [pricingRiskConfirm, setPricingRiskConfirm] = useState<{
    zeroCount: number;
    invertedCount: number;
    affectedTitles: string[];
    payload: AdminUpdateAgentPricingRequest;
  } | null>(null);
  const [pricingRiskError, setPricingRiskError] = useState<string | null>(null);
  const [pricingCategory, setPricingCategory] = useState<string>("all");
  const [pricingSearch, setPricingSearch] = useState("");
  const [pricingOnlyEnabled, setPricingOnlyEnabled] = useState(false);
  const [pricingOnlyInverted, setPricingOnlyInverted] = useState(false);

  // Sub-tab 3: Orders & Ledger
  const [ledgerSubView, setLedgerSubView] = useState<LedgerSubView>("orders");
  const [ledgerAgentFilter, setLedgerAgentFilter] = useState("");
  const [orderSourceFilter, setOrderSourceFilter] = useState("");
  const [orderStatusFilter, setOrderStatusFilter] = useState("");
  const [orderSearch, setOrderSearch] = useState("");
  const debouncedOrderSearch = useDebouncedValue(orderSearch, 300);
  const [agentOrders, setAgentOrders] = useState<AgentOrderItem[]>([]);
  const [agentOrdersTotal, setAgentOrdersTotal] = useState(0);
  const [ordersLoading, setOrdersLoading] = useState(false);
  const [expandedOrderIds, setExpandedOrderIds] = useState<Set<string>>(() => new Set());
  const [refundTargetOrder, setRefundTargetOrder] = useState<AgentOrderItem | null>(null);
  const [refundNote, setRefundNote] = useState("");
  const [refundBusy, setRefundBusy] = useState(false);
  const [refundError, setRefundError] = useState<string | null>(null);

  const [ledgerTypeFilter, setLedgerTypeFilter] = useState("");
  const [ledgerSearch, setLedgerSearch] = useState("");
  const debouncedLedgerSearch = useDebouncedValue(ledgerSearch, 300);
  const [walletLedger, setWalletLedger] = useState<AgentWalletLedgerItem[]>([]);
  const [walletLedgerTotal, setWalletLedgerTotal] = useState(0);
  const [ledgerLoading, setLedgerLoading] = useState(false);

  // Sub-tab 4: API Logs
  const [logsAgentFilter, setLogsAgentFilter] = useState("");
  const [logsOkFilter, setLogsOkFilter] = useState<"" | "true" | "false">("");
  const [logsSearch, setLogsSearch] = useState("");
  const debouncedLogsSearch = useDebouncedValue(logsSearch, 300);
  const [logsLimit, setLogsLimit] = useState(100);
  const [apiLogs, setApiLogs] = useState<AdminAgentApiLogItem[]>([]);
  const [logsLoading, setLogsLoading] = useState(false);
  const [expandedLogIds, setExpandedLogIds] = useState<Set<number>>(() => new Set());

  const portalOrigin = typeof window !== "undefined" ? window.location.origin : "";
  const portalUrl = `${portalOrigin}/agent`;

  const handleApiError = useCallback(
    (caught: unknown, fallbackMessage: string) => {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      const message = caught instanceof ApiError ? caught.message : fallbackMessage;
      pushToast(message, "error");
    },
    [onUnauthorized, pushToast]
  );

  const fetchAllAgentOptions = useCallback(async () => {
    try {
      const res = await listAdminAgents(token, {});
      setAllAgentOptions(res.items || []);
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
      }
    }
  }, [token, onUnauthorized]);

  const fetchAgents = useCallback(async () => {
    setAgentsLoading(true);
    setAgentsError(null);
    try {
      const res = await listAdminAgents(token, {
        status: accountStatusFilter || undefined,
        q: debouncedAccountSearch.trim() || undefined,
      });
      setSummary(res.summary);
      setAgents(res.items || []);
      if (!accountStatusFilter && !debouncedAccountSearch.trim()) {
        setAllAgentOptions(res.items || []);
      }
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      const msg = caught instanceof ApiError ? caught.message : "加载代理档案失败";
      setAgentsError(msg);
    } finally {
      setAgentsLoading(false);
    }
  }, [token, accountStatusFilter, debouncedAccountSearch, onUnauthorized]);

  const fetchPricing = useCallback(async () => {
    setPricingLoading(true);
    try {
      const res = await getAdminAgentPricing(token);
      const nextFx = Number.isFinite(res.fx_rate) ? res.fx_rate.toFixed(2) : "7.30";
      const nextGuide = res.recharge_guide || "";
      setFxRateInput(nextFx);
      setBaselineFxRate(nextFx);
      setRechargeGuideInput(nextGuide);
      setBaselineRechargeGuide(nextGuide);
      setPricingRows(
        (res.items || []).map((item) => ({
          sku_key: item.sku_key,
          title: item.sku_title || item.title || getSkuShortLabel(item.sku_key),
          enabled: getPricingEnabled(item),
          priceYuan: fenToYuanInput(getPricingDefaultFen(item)),
          retailYuan: fenToYuanInput(item.suggested_retail_fen),
          maxQty: String(item.max_qty_per_order ?? 20),
          reserveMin: String(getPricingReserveMin(item)),
          upstreamCostUsd: item.upstream_cost_usd ?? item.current_price_usd ?? null,
          maxCostUsd: item.max_cost_usd ?? null,
          upstreamAvailable: item.upstream_available ?? null,
          dirty: false,
        }))
      );
      setPricingLoaded(true);
    } catch (caught) {
      handleApiError(caught, "加载全局代理定价失败");
    } finally {
      setPricingLoading(false);
    }
  }, [token, handleApiError]);

  const fetchOrders = useCallback(async () => {
    setOrdersLoading(true);
    try {
      const res = await listAdminAgentOrders(token, {
        agent_id: ledgerAgentFilter || undefined,
        source: orderSourceFilter || undefined,
        status: orderStatusFilter || undefined,
        q: debouncedOrderSearch.trim() || undefined,
        limit: 80,
      });
      setAgentOrders(res.items || []);
      setAgentOrdersTotal(res.total ?? (res.items || []).length);
    } catch (caught) {
      handleApiError(caught, "加载代理提货订单失败");
    } finally {
      setOrdersLoading(false);
    }
  }, [
    token,
    ledgerAgentFilter,
    orderSourceFilter,
    orderStatusFilter,
    debouncedOrderSearch,
    handleApiError,
  ]);

  const fetchWalletLedger = useCallback(async () => {
    setLedgerLoading(true);
    try {
      const res = await listAdminAgentLedger(token, {
        agent_id: ledgerAgentFilter || undefined,
        entry_type: ledgerTypeFilter || undefined,
        q: debouncedLedgerSearch.trim() || undefined,
        limit: 100,
      });
      setWalletLedger(res.items || []);
      setWalletLedgerTotal(res.total ?? (res.items || []).length);
    } catch (caught) {
      handleApiError(caught, "加载钱包资金流水失败");
    } finally {
      setLedgerLoading(false);
    }
  }, [token, ledgerAgentFilter, ledgerTypeFilter, debouncedLedgerSearch, handleApiError]);

  const fetchApiLogs = useCallback(async () => {
    setLogsLoading(true);
    try {
      const res = await listAdminAgentApiLogs(token, {
        agent_id: logsAgentFilter || undefined,
        ok: logsOkFilter === "" ? undefined : logsOkFilter === "true",
        q: debouncedLogsSearch.trim() || undefined,
        limit: logsLimit,
      });
      setApiLogs(res.items || []);
    } catch (caught) {
      handleApiError(caught, "加载代理 API 调用日志失败");
    } finally {
      setLogsLoading(false);
    }
  }, [token, logsAgentFilter, logsOkFilter, debouncedLogsSearch, logsLimit, handleApiError]);

  useEffect(() => {
    void fetchAgents();
  }, [fetchAgents]);

  useEffect(() => {
    void fetchAllAgentOptions();
  }, [fetchAllAgentOptions]);

  useEffect(() => {
    if (activeSubTab === "pricing") {
      void fetchPricing();
    } else if (activeSubTab === "ledger") {
      if (ledgerSubView === "orders") {
        void fetchOrders();
      } else {
        void fetchWalletLedger();
      }
    } else if (activeSubTab === "logs") {
      void fetchApiLogs();
    }
  }, [activeSubTab, ledgerSubView, fetchPricing, fetchOrders, fetchWalletLedger, fetchApiLogs]);

  // Handlers: Create Agent
  const handleCreateAgent = async (event: FormEvent) => {
    event.preventDefault();
    const displayName = createForm.display_name.trim();
    const username = createForm.username.trim();
    if (!displayName || !username) {
      pushToast("请填写代理名称和登录账号", "error");
      return;
    }
    const discountPctNum = Number(createForm.discountPct);
    if (!Number.isFinite(discountPctNum) || discountPctNum < 50 || discountPctNum > 150) {
      pushToast("默认折扣请填 50% 至 150% 之间的数值（100% 即无额外折上折）", "error");
      return;
    }
    setCreateBusy(true);
    try {
      const tip = createForm.custom_aftersales_tip.trim();
      const res = await createAdminAgent(token, {
        display_name: displayName,
        name: displayName,
        username,
        password: createForm.password.trim() || undefined,
        tier: createForm.tier,
        discount_bps: Math.round(discountPctNum * 100),
        contact: createForm.contact.trim(),
        note: createForm.note.trim(),
        allow_self_refund_unused: createForm.allow_self_refund_unused,
        require_api_signature: createForm.require_api_signature,
        custom_aftersales_tip: tip || undefined,
        custom_aftersale_hint: tip || undefined,
      });
      setCreateOpen(false);
      setCreateForm({
        display_name: "",
        username: "",
        password: "",
        tier: "gold",
        discountPct: "100",
        contact: "",
        custom_aftersales_tip: "",
        note: "",
        allow_self_refund_unused: true,
        require_api_signature: false,
      });
      setHandoffCopied(false);
      setHandoffCloseConfirmOpen(false);
      setHandoffModal({
        title: "新代理创建成功 · 入驻交接卡",
        agent: res.agent,
        credentials: res.credentials,
      });
      pushToast(`已创建代理 ${getAgentName(res.agent)}`, "success");
      void fetchAgents();
      void fetchAllAgentOptions();
      onMutated();
    } catch (caught) {
      handleApiError(caught, "创建代理失败");
    } finally {
      setCreateBusy(false);
    }
  };

  const requestCloseHandoffModal = () => {
    if (handoffCopied) {
      setHandoffModal(null);
      setHandoffCloseConfirmOpen(false);
      return;
    }
    setHandoffCloseConfirmOpen(true);
  };

  // Handlers: Wallet Adjust
  const openWalletModal = (agent: AgentAccount) => {
    setWalletAgent(agent);
    setWalletError(null);
    setWalletConfirmError(null);
    setWalletForm({
      entry_type: "recharge",
      amount_yuan: "",
      payment_method: "alipay",
      ref_no: "",
      note: "",
    });
  };

  const walletPreview = useMemo(() => {
    if (!walletAgent) return null;
    const fen = parseYuanToFen(walletForm.amount_yuan);
    if (fen === null || fen <= 0) {
      return { hasAmount: false, valid: true, deltaFen: 0, afterFen: walletAgent.balance_fen };
    }
    const deltaFen = walletForm.entry_type === "adjust_minus" ? -fen : fen;
    const afterFen = walletAgent.balance_fen + deltaFen;
    return { hasAmount: true, valid: afterFen >= 0, deltaFen, afterFen };
  }, [walletAgent, walletForm.amount_yuan, walletForm.entry_type]);

  const handleWalletPrepareConfirm = (event: FormEvent) => {
    event.preventDefault();
    if (!walletAgent) return;
    const fen = parseYuanToFen(walletForm.amount_yuan);
    if (fen === null || fen <= 0) {
      setWalletError("请输入 0.01 至 1,000,000.00 元之间的有效金额（最多 2 位小数）");
      return;
    }
    if (!walletForm.ref_no.trim()) {
      setWalletError("请填写支付宝交易流水号或防重凭证号（ref_no）");
      return;
    }
    if (walletPreview && !walletPreview.valid) {
      setWalletError("扣减后余额不能为负数，请核对扣减金额");
      return;
    }
    setWalletError(null);
    setWalletConfirmError(null);
    setWalletConfirmOpen(true);
  };

  const handleWalletConfirmSubmit = async () => {
    if (!walletAgent) return;
    const fen = parseYuanToFen(walletForm.amount_yuan);
    if (fen === null || fen <= 0) {
      setWalletConfirmOpen(false);
      setWalletError("请输入 0.01 至 1,000,000.00 元之间的有效金额（最多 2 位小数）");
      return;
    }
    setWalletBusy(true);
    setWalletConfirmError(null);
    try {
      const res = await adjustAdminAgentWallet(token, walletAgent.agent_id, {
        entry_type: walletForm.entry_type,
        amount_fen: fen,
        ref_no: walletForm.ref_no.trim(),
        payment_method: walletForm.payment_method,
        note: walletForm.note.trim(),
      });
      setWalletConfirmOpen(false);
      setWalletConfirmError(null);
      setWalletAgent(null);
      pushToast(
        `调账成功：${getAgentName(res.agent)} 最新余额 ${formatFen(res.agent.balance_fen)}`,
        "success"
      );
      void fetchAgents();
      void fetchAllAgentOptions();
      if (activeSubTab === "ledger" && ledgerSubView === "wallet") {
        void fetchWalletLedger();
      }
      onMutated();
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        setWalletConfirmOpen(false);
        onUnauthorized();
        return;
      }
      if (caught instanceof ApiError && caught.status === 409) {
        const dupMsg =
          (caught.message || "").trim() ||
          "该交易流水号已入账过（409 防重拦截），请核对勿重复充值！";
        setWalletError(dupMsg);
        setWalletConfirmError(dupMsg);
      } else {
        const msg = caught instanceof ApiError ? caught.message : "钱包充值/调账失败";
        setWalletError(msg);
        setWalletConfirmError(msg);
      }
    } finally {
      setWalletBusy(false);
    }
  };

  // Handlers: Edit & Reset Credentials
  const openEditModal = (agent: AgentAccount) => {
    setEditAgent(agent);
    setEditForm({
      display_name: getAgentName(agent),
      tier: agent.tier || "silver",
      discountPct: ((agent.discount_bps ?? 10000) / 100).toFixed(0),
      contact: agent.contact || "",
      note: agent.note || "",
      ip_whitelist: agent.ip_whitelist || "",
      rate_limit_rpm: String(agent.rate_limit_rpm ?? 120),
      custom_aftersales_tip: getAgentTip(agent),
      allow_self_refund_unused: Boolean(agent.allow_self_refund_unused),
      require_api_signature: Boolean(agent.require_api_signature),
      api_enabled: agent.api_enabled ?? true,
    });
  };

  const handleSaveEditAgent = async (event: FormEvent) => {
    event.preventDefault();
    if (!editAgent) return;
    const discountPctNum = Number(editForm.discountPct);
    const rpmNum = Number(editForm.rate_limit_rpm);
    if (!Number.isFinite(discountPctNum) || discountPctNum < 50 || discountPctNum > 150) {
      pushToast("折扣比例需在 50% 至 150% 之间", "error");
      return;
    }
    setEditBusy(true);
    try {
      const displayName = editForm.display_name.trim();
      const tip = editForm.custom_aftersales_tip.trim();
      await updateAdminAgent(token, editAgent.agent_id, {
        display_name: displayName,
        name: displayName,
        tier: editForm.tier,
        discount_bps: Math.round(discountPctNum * 100),
        contact: editForm.contact.trim(),
        note: editForm.note.trim(),
        ip_whitelist: editForm.ip_whitelist.trim(),
        rate_limit_rpm: Number.isFinite(rpmNum) && rpmNum > 0 ? Math.round(rpmNum) : 120,
        custom_aftersales_tip: tip,
        custom_aftersale_hint: tip,
        allow_self_refund_unused: editForm.allow_self_refund_unused,
        require_api_signature: editForm.require_api_signature,
        api_enabled: editForm.api_enabled,
      });
      pushToast("已保存代理配置", "success");
      setEditAgent(null);
      void fetchAgents();
      void fetchAllAgentOptions();
    } catch (caught) {
      handleApiError(caught, "更新代理配置失败");
    } finally {
      setEditBusy(false);
    }
  };

  const handleConfirmResetCredentials = async () => {
    if (!resetMode) return;
    setResetBusy(true);
    setResetError(null);
    try {
      const res = await resetAdminAgentCredentials(token, resetMode.agent.agent_id, {
        reset_password: resetMode.reset_password,
        new_password: resetMode.new_password.trim() || undefined,
        reset_api_keys: resetMode.reset_api_keys,
      });
      setResetMode(null);
      setResetError(null);
      setEditAgent(null);
      setHandoffCopied(false);
      setHandoffCloseConfirmOpen(false);
      setHandoffModal({
        title: "凭证已重置 · 请及时发给代理",
        agent: res.agent,
        credentials: res.credentials,
      });
      pushToast("凭证重置成功，旧登录态或旧密钥已立即失效", "success");
      void fetchAgents();
      void fetchAllAgentOptions();
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        setResetMode(null);
        onUnauthorized();
        return;
      }
      setResetError(caught instanceof ApiError ? caught.message : "重置代理凭证失败");
    } finally {
      setResetBusy(false);
    }
  };

  const handleConfirmToggleStatus = async () => {
    if (!toggleStatusAgent) return;
    const nextStatus = toggleStatusAgent.status === "active" ? "frozen" : "active";
    setToggleStatusBusy(true);
    setToggleStatusError(null);
    try {
      await updateAdminAgent(token, toggleStatusAgent.agent_id, { status: nextStatus });
      pushToast(
        nextStatus === "frozen"
          ? `已冻结代理 ${getAgentName(toggleStatusAgent)}（登录与 API 均已拦截）`
          : `已解冻代理 ${getAgentName(toggleStatusAgent)}`,
        "success"
      );
      setToggleStatusAgent(null);
      setToggleStatusError(null);
      void fetchAgents();
      void fetchAllAgentOptions();
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        setToggleStatusAgent(null);
        onUnauthorized();
        return;
      }
      setToggleStatusError(caught instanceof ApiError ? caught.message : "更新代理状态失败");
    } finally {
      setToggleStatusBusy(false);
    }
  };

  // Handlers: Per-agent Override Prices
  const openOverrideModal = async (agent: AgentAccount) => {
    setOverrideAgent(agent);
    setOverrideSearch("");
    setOverrideLoading(true);
    const initDiscount = ((agent.discount_bps ?? 10000) / 100).toFixed(0);
    setOverrideDiscountPct(initDiscount);
    setInitialOverrideDiscountPct(initDiscount);
    try {
      const res = await getAdminAgentOverridePrices(token, agent.agent_id);
      setOverrideFxRate(res.fx_rate || summary?.fx_rate || 7.3);
      setOverrideRows(
        (res.items || []).map((item: AdminAgentOverridePriceItemCompat) => {
          const priceStr =
            item.override_price_fen !== null && item.override_price_fen !== undefined
              ? fenToYuanInput(item.override_price_fen)
              : "";
          return {
            sku_key: item.sku_key,
            title: item.sku_title || item.title || getSkuShortLabel(item.sku_key),
            globalEnabled: Boolean(item.global_enabled),
            defaultPriceFen: item.default_price_fen ?? 0,
            overrideMode:
              item.override_enabled === null || item.override_enabled === undefined
                ? "inherit"
                : item.override_enabled
                  ? "force_on"
                  : "force_off",
            overridePriceYuan: priceStr,
            initialPriceYuan: priceStr,
            upstreamCostUsd: item.upstream_cost_usd ?? null,
            costRmbFen: item.cost_rmb_fen ?? null,
            estCostFen: item.est_cost_fen ?? item.cost_rmb_fen ?? null,
            estProfitFen: item.est_profit_fen ?? null,
            backendIsInverted: item.is_inverted,
          };
        })
      );
    } catch (caught) {
      handleApiError(caught, "加载专属密价失败");
      setOverrideAgent(null);
    } finally {
      setOverrideLoading(false);
    }
  };

  const handleSaveOverrides = async () => {
    if (!overrideAgent) return;
    const discountTrimmed = overrideDiscountPct.trim();
    const discountPctNum = discountTrimmed ? Number(discountTrimmed) : Number.NaN;
    if (!Number.isFinite(discountPctNum) || discountPctNum < 50 || discountPctNum > 150) {
      pushToast("折扣比例需在 50% 至 150% 之间", "error");
      return;
    }
    const invalidRows: string[] = [];
    const items = overrideRows.map((row) => {
      const trimmed = row.overridePriceYuan.trim();
      let overridePriceFen: number | null = null;
      if (trimmed !== "") {
        const parsed = parseYuanToFen(trimmed);
        if (parsed === null) {
          invalidRows.push(row.title);
        } else {
          overridePriceFen = parsed;
        }
      }
      return {
        sku_key: row.sku_key,
        override_price_fen: overridePriceFen,
        override_enabled:
          row.overrideMode === "inherit" ? null : row.overrideMode === "force_on",
      };
    });
    if (invalidRows.length > 0) {
      const sample = invalidRows.slice(0, 3).join("、");
      pushToast(
        `有 ${invalidRows.length} 项专属密价格式非法（如：${sample}），请填写非负金额且最多两位小数（或留空继承折扣）`,
        "error"
      );
      return;
    }
    setOverrideSaving(true);
    try {
      await updateAdminAgentOverridePrices(token, overrideAgent.agent_id, {
        discount_bps: Math.round(discountPctNum * 100),
        items,
      });
      pushToast(`已保存 ${getAgentName(overrideAgent)} 的专属密价配置`, "success");
      setOverrideAgent(null);
      void fetchAgents();
    } catch (caught) {
      handleApiError(caught, "保存专属密价失败");
    } finally {
      setOverrideSaving(false);
    }
  };

  // Handlers: Global Pricing
  const fxRateValid = useMemo(() => {
    const trimmed = fxRateInput.trim();
    if (!trimmed) return false;
    const parsed = Number(trimmed);
    return Number.isFinite(parsed) && parsed > 0 && parsed <= 50;
  }, [fxRateInput]);

  const activeFxRate = useMemo(() => {
    const parsed = Number(fxRateInput);
    return Number.isFinite(parsed) && parsed > 0 ? parsed : 7.3;
  }, [fxRateInput]);

  const updatePricingRow = (skuKey: SkuKey, patch: Partial<PricingDraftRow>) => {
    setPricingRows((prev) =>
      prev.map((row) => (row.sku_key === skuKey ? { ...row, ...patch, dirty: true } : row))
    );
  };

  const pricingCategoryCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const row of pricingRows) {
      const cat = getSkuCategory(row.sku_key);
      counts.set(cat, (counts.get(cat) ?? 0) + 1);
    }
    return counts;
  }, [pricingRows]);

  const activePricingCategories = useMemo(() => {
    if (pricingRows.length === 0) return SKU_CATEGORY_ORDER;
    return SKU_CATEGORY_ORDER.filter((meta) => (pricingCategoryCounts.get(meta.category) ?? 0) > 0);
  }, [pricingRows.length, pricingCategoryCounts]);

  const computedPricingRows = useMemo(() => {
    const kw = pricingSearch.trim().toLowerCase();
    return pricingRows
      .map((row) => {
        const parsedPriceFen = parseYuanToFen(row.priceYuan);
        const priceInvalid = parsedPriceFen === null;
        const retailInvalid =
          row.retailYuan.trim() !== "" && parseYuanToFen(row.retailYuan) === null;
        const maxQtyInvalid = parseBoundedInt(row.maxQty, 1, 100) === null;
        const reserveMinInvalid = parseBoundedInt(row.reserveMin, 0, 1000) === null;
        const priceFen = parsedPriceFen;
        const refUsd = row.upstreamCostUsd ?? row.maxCostUsd;
        const costRmbFen = refUsd !== null ? Math.round(refUsd * activeFxRate * 100) : null;
        const profitFen =
          priceFen !== null && costRmbFen !== null ? priceFen - costRmbFen : null;
        const marginPct =
          profitFen !== null && priceFen !== null && priceFen > 0
            ? (profitFen / priceFen) * 100
            : null;
        const isInverted = profitFen !== null && profitFen < 0;
        return {
          ...row,
          priceFen,
          priceInvalid,
          retailInvalid,
          maxQtyInvalid,
          reserveMinInvalid,
          refUsd,
          costRmbFen,
          profitFen,
          marginPct,
          isInverted,
        };
      })
      .filter((row) => {
        if (pricingCategory !== "all" && getSkuCategory(row.sku_key) !== pricingCategory) {
          return false;
        }
        if (pricingOnlyEnabled && !row.enabled) return false;
        if (pricingOnlyInverted && !row.isInverted) return false;
        if (!kw) return true;
        const category = getSkuCategory(row.sku_key);
        return (
          row.title.toLowerCase().includes(kw) ||
          getSkuShortLabel(row.sku_key).toLowerCase().includes(kw) ||
          getSkuCategoryLabel(category).toLowerCase().includes(kw) ||
          getSkuCategoryShortLabel(category).toLowerCase().includes(kw) ||
          row.sku_key.toLowerCase().includes(kw)
        );
      })
      .sort((a, b) => compareSkuOrder(a.sku_key, b.sku_key));
  }, [
    pricingRows,
    activeFxRate,
    pricingCategory,
    pricingOnlyEnabled,
    pricingOnlyInverted,
    pricingSearch,
  ]);

  const invertedEnabledCount = useMemo(() => {
    return pricingRows.filter((row) => {
      if (!row.enabled) return false;
      const priceFen = parseYuanToFen(row.priceYuan);
      if (priceFen === null) return false;
      const refUsd = row.upstreamCostUsd ?? row.maxCostUsd;
      if (refUsd === null) return false;
      return priceFen < Math.round(refUsd * activeFxRate * 100);
    }).length;
  }, [pricingRows, activeFxRate]);

  const displayInvertedCount = pricingLoaded
    ? invertedEnabledCount
    : (summary?.inverted_enabled_count ?? 0);

  const dirtyPricingCount = useMemo(
    () => pricingRows.filter((row) => row.dirty).length,
    [pricingRows]
  );

  const globalsPricingDirty =
    pricingLoaded &&
    (fxRateInput !== baselineFxRate || rechargeGuideInput !== baselineRechargeGuide);

  const hasUnsavedPricingChanges = dirtyPricingCount > 0 || globalsPricingDirty;

  const executeSaveGlobalPricing = async (
    payload: AdminUpdateAgentPricingRequest,
    fromRiskDialog = false
  ) => {
    setPricingSaving(true);
    if (fromRiskDialog) {
      setPricingRiskError(null);
    }
    try {
      await updateAdminAgentPricing(token, payload);
      setPricingRiskConfirm(null);
      setPricingRiskError(null);
      pushToast("已保存全局代理参数与全量 SKU 定价", "success");
      void fetchPricing();
      void fetchAgents();
    } catch (caught) {
      if (fromRiskDialog) {
        if (caught instanceof ApiError && caught.status === 401) {
          setPricingRiskConfirm(null);
          onUnauthorized();
          return;
        }
        setPricingRiskError(
          caught instanceof ApiError ? caught.message : "保存全局代理定价失败"
        );
      } else {
        handleApiError(caught, "保存全局代理定价失败");
      }
    } finally {
      setPricingSaving(false);
    }
  };

  const handleSaveGlobalPricing = async () => {
    if (!fxRateValid) {
      pushToast("请输入合理的汇率数值（0.01 至 50，例如 7.30）", "error");
      return;
    }
    const fxNum = Number(fxRateInput.trim());
    const invalidTitles: string[] = [];
    const zeroEnabledTitles: string[] = [];
    const invertedEnabledTitles: string[] = [];
    const payloadItems: AdminUpdateAgentPricingRequest["items"] = [];

    for (const row of pricingRows) {
      const defaultPriceFen = parseYuanToFen(row.priceYuan);
      const retailTrimmed = row.retailYuan.trim();
      const retailFen = retailTrimmed === "" ? 0 : parseYuanToFen(retailTrimmed);
      const maxQty = parseBoundedInt(row.maxQty, 1, 100);
      const reserveMin = parseBoundedInt(row.reserveMin, 0, 1000);

      if (
        defaultPriceFen === null ||
        retailFen === null ||
        maxQty === null ||
        reserveMin === null
      ) {
        invalidTitles.push(row.title);
        continue;
      }

      if (row.enabled) {
        if (defaultPriceFen <= 0) {
          zeroEnabledTitles.push(row.title);
        }
        const refUsd = row.upstreamCostUsd ?? row.maxCostUsd;
        if (refUsd !== null && defaultPriceFen < Math.round(refUsd * fxNum * 100)) {
          invertedEnabledTitles.push(row.title);
        }
      }

      payloadItems.push({
        sku_key: row.sku_key,
        agent_enabled: row.enabled,
        enabled: row.enabled,
        default_price_fen: defaultPriceFen,
        price_fen: defaultPriceFen,
        suggested_retail_fen: retailFen,
        max_qty_per_order: maxQty,
        min_upstream_reserve: reserveMin,
        upstream_reserve_min: reserveMin,
      });
    }

    if (invalidTitles.length > 0) {
      const sample = invalidTitles.slice(0, 3).join("、");
      pushToast(
        `有 ${invalidTitles.length} 款商品价格或参数格式非法（如：${sample}），已标红，请修正后再保存`,
        "error"
      );
      return;
    }

    const payload: AdminUpdateAgentPricingRequest = {
      fx_rate: fxNum,
      recharge_guide: rechargeGuideInput.trim(),
      items: payloadItems,
    };

    if (zeroEnabledTitles.length > 0 || invertedEnabledTitles.length > 0) {
      const affectedTitles = Array.from(new Set([...zeroEnabledTitles, ...invertedEnabledTitles]));
      setPricingRiskError(null);
      setPricingRiskConfirm({
        zeroCount: zeroEnabledTitles.length,
        invertedCount: invertedEnabledTitles.length,
        affectedTitles,
        payload,
      });
      return;
    }

    await executeSaveGlobalPricing(payload, false);
  };

  // Handlers: Order Refund Unused
  const toggleOrderExpand = (orderId: string) => {
    setExpandedOrderIds((prev) => {
      const next = new Set(prev);
      if (next.has(orderId)) next.delete(orderId);
      else next.add(orderId);
      return next;
    });
  };

  const handleConfirmRefundUnused = async () => {
    if (!refundTargetOrder) return;
    setRefundBusy(true);
    setRefundError(null);
    try {
      const res = await refundAdminAgentOrderUnused(
        token,
        refundTargetOrder.agent_order_id,
        refundNote.trim() || "管理员作废未用码并原路退回钱包"
      );
      pushToast(
        `已作废 ${res.refunded_codes.length} 个未用码，退回 ${formatFen(res.refunded_fen)}`,
        "success"
      );
      setRefundTargetOrder(null);
      setRefundError(null);
      setRefundNote("");
      void fetchOrders();
      void fetchAgents();
      onMutated();
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        setRefundTargetOrder(null);
        onUnauthorized();
        return;
      }
      setRefundError(caught instanceof ApiError ? caught.message : "作废退回失败");
    } finally {
      setRefundBusy(false);
    }
  };

  const toggleLogErrorExpand = (logId: number) => {
    setExpandedLogIds((prev) => {
      const next = new Set(prev);
      if (next.has(logId)) next.delete(logId);
      else next.add(logId);
      return next;
    });
  };

  const filteredOverrideRows = useMemo(() => {
    const kw = overrideSearch.trim().toLowerCase();
    const matched = kw
      ? overrideRows.filter((row) => {
          const category = getSkuCategory(row.sku_key);
          return (
            row.title.toLowerCase().includes(kw) ||
            getSkuShortLabel(row.sku_key).toLowerCase().includes(kw) ||
            getSkuCategoryLabel(category).toLowerCase().includes(kw) ||
            getSkuCategoryShortLabel(category).toLowerCase().includes(kw) ||
            row.sku_key.toLowerCase().includes(kw)
          );
        })
      : overrideRows;
    return [...matched].sort((a, b) => compareSkuOrder(a.sku_key, b.sku_key));
  }, [overrideRows, overrideSearch]);

  const overrideRiskStats = useMemo(() => {
    const discountTrimmed = overrideDiscountPct.trim();
    const discountNum = discountTrimmed ? Number(discountTrimmed) : Number.NaN;
    const discountFactor =
      Number.isFinite(discountNum) && discountNum >= 50 && discountNum <= 150
        ? discountNum / 100
        : 1;
    let invalidCount = 0;
    let invertedCount = 0;
    for (const row of overrideRows) {
      const trimmed = row.overridePriceYuan.trim();
      const customFen = trimmed ? parseYuanToFen(trimmed) : null;
      if (trimmed !== "" && customFen === null) {
        invalidCount += 1;
        continue;
      }
      const effectiveFen =
        customFen !== null ? customFen : Math.round(row.defaultPriceFen * discountFactor);
      const costFen =
        row.estCostFen ??
        (row.upstreamCostUsd !== null
          ? Math.round(row.upstreamCostUsd * overrideFxRate * 100)
          : null);
      const untouched =
        trimmed === row.initialPriceYuan && overrideDiscountPct === initialOverrideDiscountPct;
      const profitFen =
        costFen !== null ? effectiveFen - costFen : untouched ? row.estProfitFen : null;
      const isInverted =
        profitFen !== null ? profitFen < 0 : untouched && Boolean(row.backendIsInverted);
      const rowEnabled =
        row.overrideMode === "force_on" || (row.overrideMode === "inherit" && row.globalEnabled);
      if (rowEnabled && isInverted) {
        invertedCount += 1;
      }
    }
    return { invalidCount, invertedCount };
  }, [overrideRows, overrideDiscountPct, initialOverrideDiscountPct, overrideFxRate]);

  const coldStartStep1Done =
    summary?.recharge_guide_configured === true ||
    (pricingLoaded && baselineRechargeGuide.trim().length > 0);
  const coldStartStep2Done = (summary?.enabled_skus_count ?? 0) > 0 && displayInvertedCount === 0;
  const coldStartStep3Done = (summary?.total_agents ?? 0) > 0;
  const showColdStartBanner = Boolean(
    summary &&
      ((summary.total_agents ?? 0) === 0 || summary.recharge_guide_configured === false)
  );

  const agentFilterOptions = allAgentOptions.length > 0 ? allAgentOptions : agents;

  return (
    <div className="stack-lg">
      <header className="admin-header admin-header--minimal ops-page-header">
        <div>
          <h1 className="admin-title">代理分销管理</h1>
          <p className="admin-sub">
            管理自有代理账户、支付宝手工入账防重、
            {pricingLoaded && pricingRows.length > 0 ? `${pricingRows.length} 款` : "全量"}
            防倒挂拿货价、大代专属密价及 API 自动发货监控。
          </p>
        </div>
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          <CopyButton
            text={portalUrl}
            label="复制代理门户链接"
            toastMessage={`已复制代理门户链接：${portalUrl}`}
            variant="secondary"
          />
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => {
              void fetchAgents();
              void fetchAllAgentOptions();
              if (activeSubTab === "pricing") void fetchPricing();
              if (activeSubTab === "ledger") {
                if (ledgerSubView === "orders") void fetchOrders();
                else void fetchWalletLedger();
              }
              if (activeSubTab === "logs") void fetchApiLogs();
            }}
          >
            <CastoriceIcon name="refresh" size={15} spin={agentsLoading} />
            <span>刷新</span>
          </button>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() => {
              switchSubTab("accounts");
              setCreateOpen(true);
            }}
          >
            <CastoriceIcon name="admin-craft" size={16} />
            <span>新建代理</span>
          </button>
        </div>
      </header>

      {/* KPI Strip */}
      <section className="agent-kpi-grid ops-agent-kpi-grid" aria-label="代理分销核心指标">
        <div className="ops-agent-kpi-card">
          <span className="ops-agent-kpi-label">代理总数（活跃 / 冻结）</span>
          <strong className="ops-agent-kpi-value">{summary?.total_agents ?? 0}</strong>
          <span className="ops-agent-kpi-sub">
            活跃 {summary?.active_agents ?? 0} · 冻结 {summary?.frozen_agents ?? 0}
          </span>
        </div>

        <div className="ops-agent-kpi-card">
          <span className="ops-agent-kpi-label">代理预存总余额</span>
          <strong className="ops-agent-kpi-value" style={{ color: "var(--brand-iris)" }}>
            {formatFen(summary?.total_balance_fen ?? 0)}
          </strong>
          <span className="ops-agent-kpi-sub">支付宝 / 微信手工核账入池</span>
        </div>

        <div className="ops-agent-kpi-card">
          <span className="ops-agent-kpi-label">今日代理提货</span>
          <strong className="ops-agent-kpi-value">{summary?.today_orders_count ?? 0} 单</strong>
          <span className="ops-agent-kpi-sub">
            今日流水 {formatFen(summary?.today_revenue_fen ?? 0)}
          </span>
        </div>

        <div className="ops-agent-kpi-card">
          <span className="ops-agent-kpi-label">今日预估毛利</span>
          <strong
            className="ops-agent-kpi-value"
            style={{
              color: (summary?.today_profit_fen ?? 0) < 0 ? "var(--down)" : "var(--up)",
            }}
          >
            {formatFen(summary?.today_profit_fen ?? 0)}
          </strong>
          <span className="ops-agent-kpi-sub">
            按汇率 {(summary?.fx_rate ?? activeFxRate).toFixed(2)} 实时折算
          </span>
        </div>

        <div className={`ops-agent-kpi-card ${displayInvertedCount > 0 ? "is-warn" : ""}`}>
          <span className="ops-agent-kpi-label">对代理开放规格</span>
          <strong className="ops-agent-kpi-value">{summary?.enabled_skus_count ?? 0} 款</strong>
          {displayInvertedCount > 0 ? (
            <button
              type="button"
              className="agent-kpi-link-btn"
              onClick={() => {
                setPricingOnlyEnabled(true);
                setPricingOnlyInverted(true);
                switchSubTab("pricing");
              }}
            >
              {displayInvertedCount} 款倒挂风险，立即排查 →
            </button>
          ) : (
            <span className="ops-agent-kpi-sub">可在定价表按品类微调</span>
          )}
        </div>
      </section>

      {/* Cold-Start 3-Step Checklist */}
      {showColdStartBanner && (
        <section className="card ops-card agent-coldstart-card stack-sm" aria-label="开张 3 步冷启动清单">
          <div className="row-between" style={{ flexWrap: "wrap", gap: 8 }}>
            <div>
              <strong style={{ fontSize: 14 }}>开张 3 步冷启动清单</strong>
              <span className="card-subtitle" style={{ marginLeft: 8 }}>
                配齐收款指引、代理价并建好首个代理后自动收起
              </span>
            </div>
            <ToneBadge
              label={`已完成 ${
                [coldStartStep1Done, coldStartStep2Done, coldStartStep3Done].filter(Boolean).length
              } / 3`}
              tone="info"
            />
          </div>
          <div className="agent-coldstart-steps">
            <button
              type="button"
              className={`agent-coldstart-step ${coldStartStep1Done ? "is-done" : ""}`}
              onClick={() => switchSubTab("pricing")}
            >
              <div className="row-between" style={{ gap: 8 }}>
                <strong style={{ fontSize: 13 }}>① 填收款指引与汇率</strong>
                <ToneBadge
                  label={coldStartStep1Done ? "已配置" : "去配置"}
                  tone={coldStartStep1Done ? "success" : "warning"}
                />
              </div>
              <span style={{ fontSize: 12, color: "var(--ink-3)" }}>
                让代理登录后可见支付宝/微信转账与核账说明
              </span>
            </button>
            <button
              type="button"
              className={`agent-coldstart-step ${coldStartStep2Done ? "is-done" : ""}`}
              onClick={() => switchSubTab("pricing")}
            >
              <div className="row-between" style={{ gap: 8 }}>
                <strong style={{ fontSize: 13 }}>② 核对开放商品与代理价</strong>
                <ToneBadge
                  label={
                    displayInvertedCount > 0
                      ? `${displayInvertedCount} 款倒挂`
                      : coldStartStep2Done
                        ? `已开 ${summary?.enabled_skus_count ?? 0} 款`
                        : "去核对"
                  }
                  tone={
                    displayInvertedCount > 0
                      ? "danger"
                      : coldStartStep2Done
                        ? "success"
                        : "warning"
                  }
                />
              </div>
              <span style={{ fontSize: 12, color: "var(--ink-3)" }}>
                确认开放规格与防倒挂拿货价，避免零元或亏本出货
              </span>
            </button>
            <button
              type="button"
              className={`agent-coldstart-step ${coldStartStep3Done ? "is-done" : ""}`}
              onClick={() => {
                switchSubTab("accounts");
                setCreateOpen(true);
              }}
            >
              <div className="row-between" style={{ gap: 8 }}>
                <strong style={{ fontSize: 13 }}>③ 建首个代理并复制交接卡</strong>
                <ToneBadge
                  label={coldStartStep3Done ? "已创建" : "去新建"}
                  tone={coldStartStep3Done ? "success" : "info"}
                />
              </div>
              <span style={{ fontSize: 12, color: "var(--ink-3)" }}>
                生成登录密码、API 密钥与一键微信入驻交接文案
              </span>
            </button>
          </div>
        </section>
      )}

      {/* Sub Tabs */}
      <nav className="ops-subtabs" role="tablist" aria-label="代理分销功能切换">
        <button
          type="button"
          role="tab"
          aria-selected={activeSubTab === "accounts"}
          className={`ops-subtab ${activeSubTab === "accounts" ? "is-active" : ""}`}
          onClick={() => switchSubTab("accounts")}
        >
          <span>代理档案与支付宝充值</span>
          <span className="ops-subtab-count">{summary?.total_agents ?? agents.length}</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeSubTab === "pricing"}
          className={`ops-subtab ${activeSubTab === "pricing" ? "is-active" : ""}`}
          onClick={() => switchSubTab("pricing")}
        >
          <span>全局代理定价与防倒挂</span>
          {displayInvertedCount > 0 && (
            <span className="agent-tab-alert-dot">{displayInvertedCount}</span>
          )}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeSubTab === "ledger"}
          className={`ops-subtab ${activeSubTab === "ledger" ? "is-active" : ""}`}
          onClick={() => switchSubTab("ledger")}
        >
          <span>资金流水 & 提货订单</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeSubTab === "logs"}
          className={`ops-subtab ${activeSubTab === "logs" ? "is-active" : ""}`}
          onClick={() => switchSubTab("logs")}
        >
          <span>代理 API 调用监控</span>
        </button>
      </nav>

      {/* ==================== TAB 1: ACCOUNTS ==================== */}
      {activeSubTab === "accounts" && (
        <section className="card ops-card stack">
          <div className="agent-toolbar">
            <div className="row" style={{ gap: 8, flexWrap: "wrap", flex: 1 }}>
              <input
                type="search"
                className="input"
                style={{ maxWidth: 280 }}
                placeholder="搜索代理名 / 登录账号 / 联系方式..."
                value={accountSearch}
                onChange={(event) => setAccountSearch(event.target.value)}
              />
              {(["", "active", "frozen"] as const).map((status) => (
                <button
                  key={status || "all"}
                  type="button"
                  className={`filter-pill ${accountStatusFilter === status ? "is-active" : ""}`}
                  style={{ minHeight: 34, padding: "0 12px" }}
                  onClick={() => setAccountStatusFilter(status)}
                >
                  {status === "" ? "全部" : status === "active" ? "活跃" : "已冻结"}
                </button>
              ))}
            </div>
          </div>

          {agentsError && (
            <p className="field-error" role="alert">
              <CastoriceIcon name="alert" size={16} />
              <span>{agentsError}</span>
            </p>
          )}

          {agentsLoading && agents.length === 0 ? (
            <div className="stack-xs">
              <div className="skeleton" style={{ height: 42, width: "100%" }} />
              <div className="skeleton" style={{ height: 42, width: "100%" }} />
            </div>
          ) : agents.length === 0 ? (
            <div className="inset-panel stack-sm" style={{ textAlign: "center", padding: 28 }}>
              <strong>还没有代理账号</strong>
              <p className="card-subtitle">
                点击右上角「新建代理」创建首批代理，自动生成登录凭证、API Key 与微信交接文案。
              </p>
            </div>
          ) : (
            <div className="ops-table-wrap">
              <table className="ops-table">
                <thead>
                  <tr>
                    <th>代理名称 / 账号</th>
                    <th>等级与折扣</th>
                    <th>可用余额</th>
                    <th>累计充值 / 消费</th>
                    <th>提货单数</th>
                    <th>API 状态</th>
                    <th>最近活跃</th>
                    <th>状态</th>
                    <th>快捷操作</th>
                  </tr>
                </thead>
                <tbody>
                  {agents.map((agent) => {
                    const discountPct = (agent.discount_bps ?? 10000) / 100;
                    return (
                      <tr key={agent.agent_id}>
                        <td>
                          <div style={{ fontWeight: 600 }}>{getAgentName(agent)}</div>
                          <div style={{ fontSize: 12, color: "var(--ink-3)" }}>
                            @{agent.username}
                            {agent.contact ? ` · ${agent.contact}` : ""}
                          </div>
                        </td>
                        <td>
                          <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
                            <ToneBadge
                              label={getAgentTierLabel(agent.tier)}
                              tone={getTierTone(agent.tier)}
                            />
                            {discountPct !== 100 && (
                              <span className="agent-mini-chip">{discountPct.toFixed(0)}%</span>
                            )}
                          </div>
                        </td>
                        <td>
                          <strong className="agent-balance-cell">
                            {formatFen(agent.balance_fen)}
                          </strong>
                        </td>
                        <td style={{ fontSize: 12.5 }}>
                          <div style={{ color: "var(--up)" }}>
                            充 {formatFen(agent.total_recharged_fen)}
                          </div>
                          <div style={{ color: "var(--ink-3)" }}>
                            耗 {formatFen(agent.total_spent_fen)}
                          </div>
                        </td>
                        <td>
                          <strong>{agent.orders_count ?? 0}</strong>
                        </td>
                        <td style={{ fontSize: 12 }}>
                          <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
                            <ToneBadge
                              label={agent.api_enabled === false ? "已关闭" : "已启用"}
                              tone={agent.api_enabled === false ? "neutral" : "success"}
                            />
                            {agent.require_api_signature && (
                              <span className="agent-mini-chip">强制签名</span>
                            )}
                          </div>
                          {agent.api_key_masked && (
                            <div
                              style={{
                                fontFamily: "var(--font-mono)",
                                color: "var(--ink-3)",
                                marginTop: 2,
                              }}
                            >
                              {agent.api_key_masked}
                            </div>
                          )}
                        </td>
                        <td style={{ whiteSpace: "nowrap", fontSize: 12, color: "var(--ink-3)" }}>
                          {formatDateTime(agent.last_active_at || agent.last_login_at)}
                        </td>
                        <td>
                          <ToneBadge
                            label={agent.status === "active" ? "活跃" : "已冻结"}
                            tone={agent.status === "active" ? "success" : "danger"}
                          />
                        </td>
                        <td>
                          <div className="agent-action-group">
                            <button
                              type="button"
                              className="btn btn-secondary btn-sm"
                              onClick={() => openWalletModal(agent)}
                            >
                              充值 / 调账
                            </button>
                            <button
                              type="button"
                              className="btn btn-secondary btn-sm"
                              onClick={() => void openOverrideModal(agent)}
                            >
                              专属密价
                            </button>
                            <button
                              type="button"
                              className="btn btn-ghost btn-sm"
                              onClick={() => openEditModal(agent)}
                            >
                              编辑 / 密钥
                            </button>
                            <button
                              type="button"
                              className={`btn btn-sm ${
                                agent.status === "active" ? "btn-danger" : "btn-secondary"
                              }`}
                              onClick={() => {
                                setToggleStatusError(null);
                                setToggleStatusAgent(agent);
                              }}
                            >
                              {agent.status === "active" ? "冻结" : "解冻"}
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {/* ==================== TAB 2: GLOBAL PRICING ==================== */}
      {activeSubTab === "pricing" && (
        <div className="stack-lg">
          <section className="card ops-card stack">
            <div className="row-between" style={{ flexWrap: "wrap", gap: 10 }}>
              <div>
                <h2 className="card-title">全局汇率与代理端充值指引</h2>
                <p className="card-subtitle">
                  汇率仅用于商家端利润核对与防倒挂预警；充值指引会直接展示在所有代理的工作台首页。
                </p>
              </div>
              <button
                type="button"
                className={`btn btn-primary ${pricingSaving ? "is-loading" : ""}`}
                disabled={pricingSaving || pricingLoading}
                onClick={() => void handleSaveGlobalPricing()}
              >
                {pricingSaving ? (
                  <>
                    <CastoriceIcon name="refresh" size={16} spin />
                    <span>保存中...</span>
                  </>
                ) : (
                  <span>
                    一键保存参数与定价{dirtyPricingCount > 0 ? `（${dirtyPricingCount} 项已改）` : ""}
                  </span>
                )}
              </button>
            </div>

            <div className="agent-pricing-globals">
              <div className="field-group">
                <label className="field-label">
                  <span>加权汇率（USD → RMB）</span>
                  <span className="field-hint">默认 7.30</span>
                </label>
                <input
                  type="number"
                  step="0.01"
                  min="1"
                  max="50"
                  className={`input ${!fxRateValid ? "is-invalid" : ""}`}
                  value={fxRateInput}
                  onChange={(event) => setFxRateInput(event.target.value)}
                />
              </div>
              <div className="field-group">
                <label className="field-label">
                  <span>代理端支付宝充值指引文案</span>
                  <span className="field-hint">提示代理打款备注登录账号并联系你核账入池</span>
                </label>
                <textarea
                  className="textarea"
                  rows={2}
                  placeholder="例如：请支付宝转账至 xxx，备注代理账号，截图发微信 xxx，3 分钟内人工核账入余额。"
                  value={rechargeGuideInput}
                  onChange={(event) => setRechargeGuideInput(event.target.value)}
                />
              </div>
            </div>

            {hasUnsavedPricingChanges && (
              <div className="agent-unsaved-banner" role="status">
                <span>
                  有未保存的更改（
                  {[
                    globalsPricingDirty ? "汇率/充值指引已修改" : null,
                    dirtyPricingCount > 0 ? `${dirtyPricingCount} 款商品定价已修改` : null,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                  ），请点击保存使其生效。
                </span>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={pricingSaving || pricingLoading}
                  onClick={() => void handleSaveGlobalPricing()}
                >
                  立即保存
                </button>
              </div>
            )}
          </section>

          <section className="card ops-card stack">
            <div className="agent-toolbar">
              <div className="row" style={{ gap: 8, flexWrap: "wrap", flex: 1 }}>
                <select
                  className="select"
                  style={{ maxWidth: 220 }}
                  value={pricingCategory}
                  onChange={(event) => setPricingCategory(event.target.value)}
                >
                  <option value="all">
                    {pricingRows.length > 0
                      ? `全部 ${activePricingCategories.length} 大品类（${pricingRows.length} 款）`
                      : "全部品类"}
                  </option>
                  {activePricingCategories.map((meta) => (
                    <option key={meta.category} value={meta.category}>
                      {meta.label}
                      {pricingRows.length > 0
                        ? `（${pricingCategoryCounts.get(meta.category) ?? 0}）`
                        : ""}
                    </option>
                  ))}
                </select>
                <input
                  type="search"
                  className="input"
                  style={{ maxWidth: 240 }}
                  placeholder="筛选 SKU 名称或编码..."
                  value={pricingSearch}
                  onChange={(event) => setPricingSearch(event.target.value)}
                />
                <label className="issue-toggle-label">
                  <input
                    type="checkbox"
                    checked={pricingOnlyEnabled}
                    onChange={(event) => setPricingOnlyEnabled(event.target.checked)}
                  />
                  <span>仅看已开放</span>
                </label>
                <label className="issue-toggle-label">
                  <input
                    type="checkbox"
                    checked={pricingOnlyInverted}
                    onChange={(event) => setPricingOnlyInverted(event.target.checked)}
                  />
                  <span>仅看倒挂风险</span>
                </label>
              </div>
              {invertedEnabledCount > 0 && (
                <ToneBadge label={`${invertedEnabledCount} 款已开放 SKU 存在倒挂风险`} tone="danger" />
              )}
            </div>

            {pricingLoading ? (
              <div className="stack-xs">
                <div className="skeleton" style={{ height: 40, width: "100%" }} />
                <div className="skeleton" style={{ height: 40, width: "100%" }} />
              </div>
            ) : (
              <div className="ops-table-wrap">
                <table className="ops-table agent-pricing-table">
                  <thead>
                    <tr>
                      <th>商品规格</th>
                      <th>上游参考成本</th>
                      <th>上游余量</th>
                      <th>对代理开放</th>
                      <th>默认拿货价 (¥)</th>
                      <th>建议零售价 (¥)</th>
                      <th>单笔上限</th>
                      <th>保底预留</th>
                      <th>实时毛利 / 毛利率</th>
                    </tr>
                  </thead>
                  <tbody>
                    {computedPricingRows.map((row) => (
                      <tr
                        key={row.sku_key}
                        className={row.isInverted && row.enabled ? "agent-row-inverted" : ""}
                      >
                        <td>
                          <div style={{ fontWeight: 600 }}>
                            {getSkuShortLabel(row.sku_key)}
                            {MAINTENANCE_SKU_KEYS.has(row.sku_key) && (
                              <span className="agent-mini-chip" style={{ marginLeft: 6 }}>
                                维护
                              </span>
                            )}
                          </div>
                          {(() => {
                            const spec = getSkuSpecSummary(row.sku_key, row.title);
                            return spec ? (
                              <div style={{ fontSize: 11.5, color: "var(--ink-3)" }}>{spec}</div>
                            ) : null;
                          })()}
                          <div
                            style={{
                              fontSize: 11.5,
                              color: "var(--ink-3)",
                            }}
                          >
                            {getSkuCategoryShortLabel(getSkuCategory(row.sku_key))} ·{" "}
                            <span className="mono">{row.sku_key}</span>
                          </div>
                        </td>
                        <td style={{ whiteSpace: "nowrap", fontSize: 12.5 }}>
                          <div>{formatUsd(row.refUsd)}</div>
                          <div style={{ color: "var(--ink-3)" }}>
                            ≈ {formatFen(row.costRmbFen)}
                          </div>
                        </td>
                        <td>
                          <ToneBadge
                            label={
                              row.upstreamAvailable === null ? "-" : `${row.upstreamAvailable}`
                            }
                            tone={
                              row.upstreamAvailable === null
                                ? "neutral"
                                : row.upstreamAvailable === 0
                                  ? "danger"
                                  : row.upstreamAvailable <= 5
                                    ? "warning"
                                    : "success"
                            }
                          />
                        </td>
                        <td>
                          <label className="agent-switch-cell">
                            <input
                              type="checkbox"
                              checked={row.enabled}
                              onChange={(event) =>
                                updatePricingRow(row.sku_key, { enabled: event.target.checked })
                              }
                            />
                            <span>{row.enabled ? "已开放" : "关闭"}</span>
                          </label>
                        </td>
                        <td>
                          <input
                            type="text"
                            inputMode="decimal"
                            className={`input agent-cell-input ${row.priceInvalid ? "is-invalid" : ""}`}
                            value={row.priceYuan}
                            onChange={(event) =>
                              updatePricingRow(row.sku_key, { priceYuan: event.target.value })
                            }
                          />
                        </td>
                        <td>
                          <input
                            type="text"
                            inputMode="decimal"
                            className={`input agent-cell-input ${row.retailInvalid ? "is-invalid" : ""}`}
                            value={row.retailYuan}
                            onChange={(event) =>
                              updatePricingRow(row.sku_key, { retailYuan: event.target.value })
                            }
                          />
                        </td>
                        <td>
                          <input
                            type="text"
                            inputMode="numeric"
                            className={`input agent-cell-input is-narrow ${
                              row.maxQtyInvalid ? "is-invalid" : ""
                            }`}
                            value={row.maxQty}
                            onChange={(event) =>
                              updatePricingRow(row.sku_key, { maxQty: event.target.value })
                            }
                          />
                        </td>
                        <td>
                          <input
                            type="text"
                            inputMode="numeric"
                            className={`input agent-cell-input is-narrow ${
                              row.reserveMinInvalid ? "is-invalid" : ""
                            }`}
                            value={row.reserveMin}
                            onChange={(event) =>
                              updatePricingRow(row.sku_key, { reserveMin: event.target.value })
                            }
                          />
                        </td>
                        <td style={{ whiteSpace: "nowrap" }}>
                          {row.priceInvalid ? (
                            <ToneBadge label="价格格式非法" tone="danger" />
                          ) : row.profitFen === null ? (
                            <span style={{ color: "var(--ink-3)" }}>待查成本</span>
                          ) : (
                            <div className="stack-xs">
                              <strong
                                style={{
                                  color: row.isInverted ? "var(--down)" : "var(--up)",
                                }}
                              >
                                {formatSignedFen(row.profitFen)}
                                {row.marginPct !== null ? ` (${row.marginPct.toFixed(1)}%)` : ""}
                              </strong>
                              {row.isInverted && (
                                <ToneBadge label="倒挂预警" tone="danger" />
                              )}
                            </div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {hasUnsavedPricingChanges && (
            <div className="ops-sticky-bar" role="status" aria-live="polite">
              <div className="ops-sticky-bar-copy">
                <span className="ops-sticky-bar-pill">
                  未保存{" "}
                  {dirtyPricingCount + (globalsPricingDirty ? 1 : 0)} 项
                </span>
                <span>
                  {[
                    globalsPricingDirty ? "汇率 / 充值指引已修改" : null,
                    dirtyPricingCount > 0 ? `${dirtyPricingCount} 款商品定价已修改` : null,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              </div>
              <div className="ops-sticky-bar-actions">
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={pricingSaving || pricingLoading}
                  onClick={() => {
                    setFxRateInput(baselineFxRate);
                    setRechargeGuideInput(baselineRechargeGuide);
                    void fetchPricing();
                    pushToast("已放弃未保存的定价修改", "info");
                  }}
                >
                  放弃修改
                </button>
                <button
                  type="button"
                  className={`btn btn-primary btn-sm ${pricingSaving ? "is-loading" : ""}`}
                  disabled={pricingSaving || pricingLoading}
                  onClick={() => void handleSaveGlobalPricing()}
                >
                  {pricingSaving ? "保存中..." : "保存全部修改"}
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {/* ==================== TAB 3: LEDGER & ORDERS ==================== */}
      {activeSubTab === "ledger" && (
        <section className="card ops-card stack">
          <div className="row-between" style={{ flexWrap: "wrap", gap: 10 }}>
            <div className="ops-subtabs" role="tablist" aria-label="订单与资金流水切换">
              <button
                type="button"
                role="tab"
                aria-selected={ledgerSubView === "orders"}
                className={`ops-subtab ${ledgerSubView === "orders" ? "is-active" : ""}`}
                onClick={() => setLedgerSubView("orders")}
              >
                <span>代理提货订单</span>
                <span className="ops-subtab-count">{agentOrdersTotal}</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={ledgerSubView === "wallet"}
                className={`ops-subtab ${ledgerSubView === "wallet" ? "is-active" : ""}`}
                onClick={() => setLedgerSubView("wallet")}
              >
                <span>钱包资金流水</span>
                <span className="ops-subtab-count">{walletLedgerTotal}</span>
              </button>
            </div>

            <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
              <select
                className="select"
                style={{ maxWidth: 200 }}
                value={ledgerAgentFilter}
                onChange={(event) => setLedgerAgentFilter(event.target.value)}
              >
                <option value="">全部代理</option>
                {agentFilterOptions.map((agent) => (
                  <option key={agent.agent_id} value={agent.agent_id}>
                    {getAgentName(agent)} (@{agent.username})
                  </option>
                ))}
              </select>

              {ledgerSubView === "orders" ? (
                <>
                  <select
                    className="select"
                    style={{ maxWidth: 160 }}
                    value={orderSourceFilter}
                    onChange={(event) => setOrderSourceFilter(event.target.value)}
                  >
                    <option value="">全部来源</option>
                    <option value="portal">代理后台手动</option>
                    <option value="api_agiso">阿奇索·闲鱼淘宝</option>
                    <option value="api_generic">通用 API</option>
                    <option value="api_ldxp">链动小铺</option>
                  </select>
                  <select
                    className="select"
                    style={{ maxWidth: 140 }}
                    value={orderStatusFilter}
                    onChange={(event) => setOrderStatusFilter(event.target.value)}
                  >
                    <option value="">全部状态</option>
                    <option value="fulfilled">已出码</option>
                    <option value="partial_refunded">部分退回</option>
                    <option value="refunded">已全退</option>
                  </select>
                  <input
                    type="search"
                    className="input"
                    style={{ maxWidth: 200 }}
                    placeholder="单号 / 外部单号 / 兑换码"
                    value={orderSearch}
                    onChange={(event) => setOrderSearch(event.target.value)}
                  />
                </>
              ) : (
                <>
                  <select
                    className="select"
                    style={{ maxWidth: 150 }}
                    value={ledgerTypeFilter}
                    onChange={(event) => setLedgerTypeFilter(event.target.value)}
                  >
                    <option value="">全部流水类型</option>
                    <option value="recharge">收款充值</option>
                    <option value="debit">提货扣款</option>
                    <option value="refund">未用退回</option>
                    <option value="adjust_credit">人工补差</option>
                    <option value="adjust_debit">人工扣减</option>
                  </select>
                  <input
                    type="search"
                    className="input"
                    style={{ maxWidth: 200 }}
                    placeholder="搜索流水号 ref_no / 备注"
                    value={ledgerSearch}
                    onChange={(event) => setLedgerSearch(event.target.value)}
                  />
                </>
              )}
            </div>
          </div>

          {ledgerSubView === "orders" ? (
            ordersLoading && agentOrders.length === 0 ? (
              <div className="skeleton" style={{ height: 120, width: "100%" }} />
            ) : agentOrders.length === 0 ? (
              <p className="card-subtitle">暂无符合条件的代理提货订单。</p>
            ) : (
              <div className="ops-table-wrap">
                <table className="ops-table">
                  <thead>
                    <tr>
                      <th>代理单号 / 外部单号</th>
                      <th>代理</th>
                      <th>商品规格</th>
                      <th>数量 / 金额</th>
                      <th>来源</th>
                      <th>状态</th>
                      <th>时间</th>
                      <th>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {agentOrders.map((order) => {
                      const isExpanded = expandedOrderIds.has(order.agent_order_id);
                      const unusedCount = getOrderUnusedCount(order);
                      const codeItems = getOrderCodeItems(order);
                      const extId = getOrderExternalId(order);
                      return (
                        <Fragment key={order.agent_order_id}>
                          <tr>
                            <td>
                              <div style={{ fontWeight: 600, fontFamily: "var(--font-mono)" }}>
                                {order.order_no || order.agent_order_id}
                              </div>
                              {extId && (
                                <div style={{ fontSize: 12, color: "var(--ink-3)" }}>
                                  外部：{extId}
                                </div>
                              )}
                            </td>
                            <td>
                              <div>{order.agent_display_name || order.agent_name || order.agent_id}</div>
                              {order.agent_username && (
                                <div style={{ fontSize: 12, color: "var(--ink-3)" }}>
                                  @{order.agent_username}
                                </div>
                              )}
                            </td>
                            <td>{order.sku_title || getSkuShortLabel(order.sku_key)}</td>
                            <td style={{ whiteSpace: "nowrap" }}>
                              <div>
                                <strong>{getOrderQty(order)} 张</strong> · {formatFen(order.total_fen)}
                              </div>
                              {(order.refunded_fen ?? 0) > 0 && (
                                <div style={{ fontSize: 12, color: "var(--warn)" }}>
                                  已退 {formatFen(order.refunded_fen)}
                                </div>
                              )}
                            </td>
                            <td>
                              <ToneBadge label={getAgentSourceLabel(order.source)} tone="info" />
                            </td>
                            <td>
                              <ToneBadge
                                label={
                                  order.status === "refunded"
                                    ? "已全退"
                                    : order.status === "partial_refunded"
                                      ? "部分退回"
                                      : "已出码"
                                }
                                tone={
                                  order.status === "refunded"
                                    ? "neutral"
                                    : order.status === "partial_refunded"
                                      ? "warning"
                                      : "success"
                                }
                              />
                            </td>
                            <td style={{ whiteSpace: "nowrap", fontSize: 12, color: "var(--ink-3)" }}>
                              {formatDateTime(order.created_at)}
                            </td>
                            <td>
                              <div className="agent-action-group">
                                <button
                                  type="button"
                                  className="btn btn-secondary btn-sm"
                                  onClick={() => toggleOrderExpand(order.agent_order_id)}
                                >
                                  {isExpanded ? "收起卡密" : `展开卡密 (${codeItems.length})`}
                                </button>
                                {unusedCount > 0 && (
                                  <button
                                    type="button"
                                    className="btn btn-danger btn-sm"
                                    onClick={() => {
                                      setRefundError(null);
                                      setRefundTargetOrder(order);
                                      setRefundNote("");
                                    }}
                                  >
                                    退未用码 ({unusedCount})
                                  </button>
                                )}
                              </div>
                            </td>
                          </tr>
                          {isExpanded && (
                            <tr className="agent-expand-row">
                              <td colSpan={8}>
                                <div className="agent-code-chip-list">
                                  {codeItems.map((entry) => {
                                    const statusMeta = getCodeStatusMeta(entry.status);
                                    return (
                                      <GlassTooltip key={entry.code} content="点击打开订单抽屉查看详情">
                                        <button
                                          type="button"
                                          className="agent-code-chip"
                                          onClick={() => onOpenCode(entry.code)}
                                        >
                                          <span className="agent-code-chip-mono">{entry.code}</span>
                                          <ToneBadge label={statusMeta.label} tone={statusMeta.tone} />
                                        </button>
                                      </GlassTooltip>
                                    );
                                  })}
                                </div>
                              </td>
                            </tr>
                          )}
                        </Fragment>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )
          ) : ledgerLoading && walletLedger.length === 0 ? (
            <div className="skeleton" style={{ height: 120, width: "100%" }} />
          ) : walletLedger.length === 0 ? (
            <p className="card-subtitle">暂无符合条件的钱包资金流水。</p>
          ) : (
            <div className="ops-table-wrap">
              <table className="ops-table">
                <thead>
                  <tr>
                    <th>时间</th>
                    <th>代理</th>
                    <th>类型</th>
                    <th>变动金额</th>
                    <th>变动前 → 变动后</th>
                    <th>交易流水号 / 方式</th>
                    <th>操作人</th>
                    <th>备注</th>
                  </tr>
                </thead>
                <tbody>
                  {walletLedger.map((entry) => {
                    const meta = getLedgerEntryLabel(entry.entry_type);
                    const isPositive = entry.delta_fen >= 0;
                    return (
                      <tr key={entry.ledger_id}>
                        <td style={{ whiteSpace: "nowrap", fontSize: 12, color: "var(--ink-3)" }}>
                          {formatDateTime(entry.created_at)}
                        </td>
                        <td>
                          <div>
                            {entry.agent_display_name || entry.agent_name || entry.agent_id}
                          </div>
                          {entry.agent_username && (
                            <div style={{ fontSize: 12, color: "var(--ink-3)" }}>
                              @{entry.agent_username}
                            </div>
                          )}
                        </td>
                        <td>
                          <ToneBadge label={meta.label} tone={meta.tone} />
                        </td>
                        <td>
                          <strong style={{ color: isPositive ? "var(--up)" : "var(--down)" }}>
                            {formatSignedFen(entry.delta_fen)}
                          </strong>
                        </td>
                        <td style={{ whiteSpace: "nowrap", fontSize: 12.5 }}>
                          {formatFen(entry.balance_before_fen)} →{" "}
                          <strong>{formatFen(entry.balance_after_fen)}</strong>
                        </td>
                        <td>
                          <div style={{ fontFamily: "var(--font-mono)", fontSize: 12 }}>
                            {entry.ref_no || "-"}
                          </div>
                          {(entry.payment_method || entry.related_order_id || entry.related_order_no) && (
                            <div style={{ fontSize: 11.5, color: "var(--ink-3)" }}>
                              {[
                                entry.payment_method
                                  ? getPaymentMethodLabel(entry.payment_method)
                                  : null,
                                entry.related_order_id || entry.related_order_no,
                              ]
                                .filter(Boolean)
                                .join(" · ")}
                            </div>
                          )}
                        </td>
                        <td style={{ fontSize: 12.5 }}>{entry.operator || "system"}</td>
                        <td style={{ fontSize: 12.5, maxWidth: 220 }}>{entry.note || "-"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {/* ==================== TAB 4: API LOGS ==================== */}
      {activeSubTab === "logs" && (
        <section className="card ops-card stack">
          <div className="agent-toolbar">
            <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
              <select
                className="select"
                style={{ maxWidth: 200 }}
                value={logsAgentFilter}
                onChange={(event) => setLogsAgentFilter(event.target.value)}
              >
                <option value="">全部代理</option>
                {agentFilterOptions.map((agent) => (
                  <option key={agent.agent_id} value={agent.agent_id}>
                    {getAgentName(agent)} (@{agent.username})
                  </option>
                ))}
              </select>
              <select
                className="select"
                style={{ maxWidth: 140 }}
                value={logsOkFilter}
                onChange={(event) => setLogsOkFilter(event.target.value as "" | "true" | "false")}
              >
                <option value="">全部结果</option>
                <option value="true">仅成功</option>
                <option value="false">仅失败排障</option>
              </select>
              <input
                type="search"
                className="input"
                style={{ maxWidth: 240 }}
                placeholder="搜索外部单号 / 接口 / 错误原因..."
                value={logsSearch}
                onChange={(event) => setLogsSearch(event.target.value)}
              />
              <select
                className="select"
                style={{ maxWidth: 120 }}
                value={logsLimit}
                onChange={(event) => setLogsLimit(Number(event.target.value))}
              >
                <option value={50}>最近 50 条</option>
                <option value={100}>最近 100 条</option>
                <option value={200}>最近 200 条</option>
              </select>
            </div>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={logsLoading}
              onClick={() => void fetchApiLogs()}
            >
              <CastoriceIcon name="refresh" size={15} spin={logsLoading} />
              <span>刷新日志</span>
            </button>
          </div>

          {logsLoading && apiLogs.length === 0 ? (
            <div className="skeleton" style={{ height: 120, width: "100%" }} />
          ) : apiLogs.length === 0 ? (
            <p className="card-subtitle">暂无代理 API 调用记录。</p>
          ) : (
            <div className="ops-table-wrap">
              <table className="ops-table">
                <thead>
                  <tr>
                    <th>时间</th>
                    <th>代理</th>
                    <th>来源 / 端点</th>
                    <th>外部订单号</th>
                    <th>SKU / 数量</th>
                    <th>状态码</th>
                    <th>结果</th>
                    <th>错误原因</th>
                    <th>来源 IP / 耗时</th>
                  </tr>
                </thead>
                <tbody>
                  {apiLogs.map((log) => {
                    const code = log.http_status ?? log.status_code ?? 0;
                    const extNo = log.external_order_id || log.out_trade_no || "-";
                    const qty = log.quantity ?? log.qty;
                    const errorText = log.ok
                      ? "-"
                      : [log.error_code, log.error_message].filter(Boolean).join("：") ||
                        "请求失败";
                    const isLongError = !log.ok && errorText.length > 60;
                    const isErrorExpanded = expandedLogIds.has(log.log_id);
                    return (
                      <tr key={log.log_id}>
                        <td style={{ whiteSpace: "nowrap", fontSize: 12, color: "var(--ink-3)" }}>
                          {formatDateTime(log.created_at)}
                        </td>
                        <td style={{ fontSize: 12.5 }}>
                          {log.agent_display_name || log.agent_name || log.agent_id || "-"}
                        </td>
                        <td>
                          <div style={{ fontFamily: "var(--font-mono)", fontSize: 12 }}>
                            {log.endpoint}
                          </div>
                          {log.source && (
                            <div style={{ fontSize: 11.5, color: "var(--ink-3)" }}>
                              {getAgentSourceLabel(log.source)}
                            </div>
                          )}
                        </td>
                        <td style={{ fontFamily: "var(--font-mono)", fontSize: 12 }}>{extNo}</td>
                        <td style={{ fontSize: 12.5 }}>
                          {log.sku_key ? `${log.sku_key}${qty ? ` × ${qty}` : ""}` : "-"}
                        </td>
                        <td style={{ fontFamily: "var(--font-mono)", fontWeight: 600 }}>{code}</td>
                        <td>
                          <ToneBadge
                            label={log.ok ? "成功" : "失败"}
                            tone={log.ok ? "success" : "danger"}
                          />
                        </td>
                        <td style={{ fontSize: 12, color: log.ok ? "var(--ink-3)" : "var(--down)" }}>
                          <div className="agent-log-error-cell">
                            <GlassTooltip content={!log.ok ? errorText : null}>
                              <span
                                className={`agent-log-error-text ${
                                  isLongError && !isErrorExpanded ? "is-clamped" : ""
                                }`}
                              >
                                {errorText}
                              </span>
                            </GlassTooltip>
                            {isLongError && (
                              <button
                                type="button"
                                className="agent-log-error-toggle"
                                onClick={() => toggleLogErrorExpand(log.log_id)}
                              >
                                {isErrorExpanded ? "收起" : "展开详情"}
                              </button>
                            )}
                          </div>
                        </td>
                        <td style={{ whiteSpace: "nowrap", fontSize: 12, color: "var(--ink-3)" }}>
                          <div>{log.client_ip || "-"}</div>
                          <div>{log.duration_ms !== null && log.duration_ms !== undefined ? `${log.duration_ms} ms` : "-"}</div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {/* ==================== MODAL: CREATE AGENT ==================== */}
      <OpsModalDialog
        open={createOpen}
        ariaLabel="新建代理"
        title="新建自有代理账号"
        busy={createBusy}
        onRequestClose={() => setCreateOpen(false)}
        footer={
          <>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={createBusy}
              onClick={() => setCreateOpen(false)}
            >
              取消
            </button>
            <button
              type="submit"
              form="agent-create-form"
              className="btn btn-primary"
              disabled={createBusy}
            >
              {createBusy ? "创建中..." : "创建并生成入驻交接卡"}
            </button>
          </>
        }
      >
        <form id="agent-create-form" className="stack" onSubmit={handleCreateAgent}>
              <div className="agent-modal-grid">
                <div className="field-group">
                  <label className="field-label">
                    <span>代理名称 *</span>
                  </label>
                  <input
                    type="text"
                    className="input"
                    placeholder="例如：杭州闲鱼大代-小李"
                    value={createForm.display_name}
                    onChange={(event) =>
                      setCreateForm((prev) => ({ ...prev, display_name: event.target.value }))
                    }
                  />
                </div>
                <div className="field-group">
                  <label className="field-label">
                    <span>登录账号 *</span>
                  </label>
                  <input
                    type="text"
                    className="input"
                    placeholder="仅字母数字下划线，如 agent_li"
                    value={createForm.username}
                    onChange={(event) =>
                      setCreateForm((prev) => ({ ...prev, username: event.target.value }))
                    }
                  />
                </div>
                <div className="field-group">
                  <label className="field-label">
                    <span>初始密码（留空自动生成强密码）</span>
                  </label>
                  <input
                    type="text"
                    className="input"
                    placeholder="留空则由后端生成随机强密码"
                    value={createForm.password}
                    onChange={(event) =>
                      setCreateForm((prev) => ({ ...prev, password: event.target.value }))
                    }
                  />
                </div>
                <div className="field-group">
                  <label className="field-label">
                    <span>代理等级</span>
                  </label>
                  <select
                    className="select"
                    value={createForm.tier}
                    onChange={(event) =>
                      setCreateForm((prev) => ({ ...prev, tier: event.target.value as AgentTier }))
                    }
                  >
                    <option value="bronze">铜牌代理</option>
                    <option value="silver">银牌代理</option>
                    <option value="gold">金牌代理</option>
                    <option value="vip">顶级代理</option>
                  </select>
                </div>
                <div className="field-group">
                  <label className="field-label">
                    <span>默认折扣（% ，100=原代理价）</span>
                  </label>
                  <input
                    type="number"
                    min={50}
                    max={150}
                    className="input"
                    value={createForm.discountPct}
                    onChange={(event) =>
                      setCreateForm((prev) => ({ ...prev, discountPct: event.target.value }))
                    }
                  />
                </div>
                <div className="field-group">
                  <label className="field-label">
                    <span>联系方式（微信 / 支付宝实名）</span>
                  </label>
                  <input
                    type="text"
                    className="input"
                    placeholder="方便对账与通知"
                    value={createForm.contact}
                    onChange={(event) =>
                      setCreateForm((prev) => ({ ...prev, contact: event.target.value }))
                    }
                  />
                </div>
              </div>

              <div className="field-group">
                <label className="field-label">
                  <span>代理自定义买家售后提示（可选）</span>
                  <span className="field-hint">
                    终端买家打开兑换页时将展示此提示，自动隐藏主站自营微信
                  </span>
                </label>
                <input
                  type="text"
                  className="input"
                  placeholder="例如：售后问题请联系闲鱼旺旺或微信 xxx"
                  value={createForm.custom_aftersales_tip}
                  onChange={(event) =>
                    setCreateForm((prev) => ({
                      ...prev,
                      custom_aftersales_tip: event.target.value,
                    }))
                  }
                />
              </div>

              <div className="field-group">
                <label className="field-label">
                  <span>备注</span>
                </label>
                <input
                  type="text"
                  className="input"
                  placeholder="例如：主做闲鱼与链动小铺，结算周期预存"
                  value={createForm.note}
                  onChange={(event) =>
                    setCreateForm((prev) => ({ ...prev, note: event.target.value }))
                  }
                />
              </div>

              <div className="row" style={{ gap: 16, flexWrap: "wrap" }}>
                <label className="issue-toggle-label">
                  <input
                    type="checkbox"
                    checked={createForm.allow_self_refund_unused}
                    onChange={(event) =>
                      setCreateForm((prev) => ({
                        ...prev,
                        allow_self_refund_unused: event.target.checked,
                      }))
                    }
                  />
                  <span>允许代理自助作废未用码退回余额</span>
                </label>
                <label className="issue-toggle-label">
                  <input
                    type="checkbox"
                    checked={createForm.require_api_signature}
                    onChange={(event) =>
                      setCreateForm((prev) => ({
                        ...prev,
                        require_api_signature: event.target.checked,
                      }))
                    }
                  />
                  <span>强制 API HMAC 签名校验</span>
                </label>
              </div>

            </form>
      </OpsModalDialog>

      {/* ==================== MODAL: CREDENTIALS HANDOFF ==================== */}
      <OpsModalDialog
        open={Boolean(handoffModal)}
        ariaLabel="代理凭证交接卡"
        title={handoffModal?.title ?? "代理凭证交接卡"}
        footerSplit
        onRequestClose={requestCloseHandoffModal}
        footer={
          handoffModal ? (
            <>
              <span onClickCapture={() => setHandoffCopied(true)}>
                <CopyButton
                  text={buildWechatHandoffText(
                    handoffModal.agent,
                    handoffModal.credentials,
                    portalOrigin
                  )}
                  label="一键复制整段微信交接文案"
                  toastMessage="已复制代理入驻交接文案"
                  variant="primary"
                  size="md"
                />
              </span>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={requestCloseHandoffModal}
              >
                {handoffCopied ? "我已保存，关闭" : "关闭"}
              </button>
            </>
          ) : null
        }
      >
        {handoffModal && (
          <>
            <div className="issue-intel-warning">
              <CastoriceIcon name="admin-alert" size={16} />
              <span>初始密码与 API Secret 仅在此刻展示一次，关闭后无法找回明文，请立即复制发给代理。</span>
            </div>

            {handoffCopied && (
              <div className="callout callout-success" role="status" aria-live="polite">
                <CastoriceIcon name="check" size={16} className="callout-icon" />
                <span>已复制到剪贴板，可直接粘贴发给代理。</span>
              </div>
            )}

            <div className="credential-box stack-xs">
              <div className="row-between">
                <span>专属登录网址</span>
                <span onClickCapture={() => setHandoffCopied(true)}>
                  <CopyButton text={handoffModal.credentials.portal_url || portalUrl} label="复制网址" />
                </span>
              </div>
              <div className="credential-value" style={{ fontSize: 13.5 }}>
                {handoffModal.credentials.portal_url || portalUrl}
              </div>
              <div className="agent-handoff-kv">
                <span>登录账号：</span>
                <code>{handoffModal.credentials.username}</code>
              </div>
              {handoffModal.credentials.password && (
                <div className="agent-handoff-kv">
                  <span>登录密码：</span>
                  <code>{handoffModal.credentials.password}</code>
                </div>
              )}
              {handoffModal.credentials.api_key && (
                <div className="agent-handoff-kv">
                  <span>API Key：</span>
                  <code>{handoffModal.credentials.api_key}</code>
                </div>
              )}
              {handoffModal.credentials.api_secret && (
                <div className="agent-handoff-kv">
                  <span>API Secret：</span>
                  <code>{handoffModal.credentials.api_secret}</code>
                </div>
              )}
            </div>
          </>
        )}
      </OpsModalDialog>

      {/* ==================== MODAL: WALLET ADJUST ==================== */}
      <OpsModalDialog
        open={Boolean(walletAgent)}
        ariaLabel="代理充值调账"
        title="支付宝收款充值 / 人工调账"
        subtitle={
          walletAgent ? `代理：${getAgentName(walletAgent)}（@${walletAgent.username}）` : undefined
        }
        busy={walletBusy}
        onRequestClose={() => setWalletAgent(null)}
        footer={
          <>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => setWalletAgent(null)}
            >
              取消
            </button>
            <button
              type="submit"
              form="agent-wallet-form"
              className={`btn ${
                walletForm.entry_type === "adjust_minus" ? "btn-danger-solid" : "btn-primary"
              }`}
            >
              下一步：二次核对入账
            </button>
          </>
        }
      >
        {walletAgent && (
          <form id="agent-wallet-form" className="stack" onSubmit={handleWalletPrepareConfirm}>
              <div className="field-group">
                <label className="field-label">
                  <span>变动类型</span>
                </label>
                <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                  {(
                    [
                      { id: "recharge", label: "支付宝 / 微信收款充值 (+)" },
                      { id: "adjust_plus", label: "人工补差 (+)" },
                      { id: "adjust_minus", label: "人工扣减 (-)" },
                    ] as const
                  ).map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      className={`filter-pill ${
                        item.id === "adjust_minus" ? "is-negative " : ""
                      }${
                        walletForm.entry_type === item.id ? "is-active" : ""
                      }`}
                      onClick={() =>
                        {
                          setWalletForm((prev) => ({
                            ...prev,
                            entry_type: item.id,
                            ref_no: prev.ref_no.trim() ? prev.ref_no : "",
                          }));
                          setWalletError(null);
                          setWalletConfirmError(null);
                        }
                      }
                    >
                      {item.label}
                    </button>
                  ))}
                </div>
              </div>

              <div className="agent-modal-grid">
                <div className="field-group">
                  <label className="field-label">
                    <span>金额（元）*</span>
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    className="input"
                    placeholder={
                      walletForm.entry_type === "adjust_minus"
                        ? "请输入扣减金额，如 100"
                        : "请输入实收金额，如 500"
                    }
                    value={walletForm.amount_yuan}
                    onChange={(event) => {
                      setWalletForm((prev) => ({ ...prev, amount_yuan: event.target.value }));
                      setWalletError(null);
                    }}
                  />
                  <div className="issue-qty-pills">
                    {(walletForm.entry_type === "adjust_minus"
                      ? QUICK_DEBIT_AMOUNTS
                      : QUICK_RECHARGE_AMOUNTS
                    ).map((amt) => {
                      const isDebit = walletForm.entry_type === "adjust_minus";
                      return (
                        <button
                          key={`${isDebit ? "debit" : "credit"}-${amt}`}
                          type="button"
                          className={`filter-pill ${isDebit ? "is-negative " : ""}${
                            walletForm.amount_yuan === String(amt) ? "is-active" : ""
                          }`}
                          style={{ minHeight: 28, padding: "0 10px" }}
                          onClick={() => {
                            setWalletForm((prev) => ({ ...prev, amount_yuan: String(amt) }));
                            setWalletError(null);
                          }}
                        >
                          {isDebit ? `-¥${amt}` : `+¥${amt}`}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div className="field-group">
                  <label className="field-label">
                    <span>收款方式</span>
                  </label>
                  <select
                    className="select"
                    value={walletForm.payment_method}
                    onChange={(event) =>
                      setWalletForm((prev) => ({ ...prev, payment_method: event.target.value }))
                    }
                  >
                    <option value="alipay">支付宝</option>
                    <option value="wechat">微信转账</option>
                    <option value="bank">银行卡</option>
                    <option value="manual">手工记账</option>
                  </select>
                </div>
              </div>

              <div className="field-group">
                <label className="field-label">
                  <span>支付宝交易流水号 / 凭证号 (ref_no) *</span>
                  <span className="field-hint">
                    直接粘贴支付宝/微信交易订单号（系统跨代理唯一防重充）
                  </span>
                </label>
                <div className="issue-inline-action">
                  <input
                    type="text"
                    className="input"
                    placeholder="直接粘贴支付宝/微信交易订单号（系统跨代理唯一防重充）"
                    value={walletForm.ref_no}
                    onChange={(event) => {
                      setWalletForm((prev) => ({ ...prev, ref_no: event.target.value }));
                      setWalletError(null);
                    }}
                  />
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => {
                      setWalletForm((prev) => ({
                        ...prev,
                        ref_no: buildUniqueRefNo(prev.entry_type, prev.payment_method),
                      }));
                      setWalletError(null);
                    }}
                  >
                    无单号？生成临时凭证
                  </button>
                </div>
              </div>

              <div className="field-group">
                <label className="field-label">
                  <span>备注（可选）</span>
                </label>
                <input
                  type="text"
                  className="input"
                  placeholder="例如：支付宝实名张三打款截图已核"
                  value={walletForm.note}
                  onChange={(event) =>
                    setWalletForm((prev) => ({ ...prev, note: event.target.value }))
                  }
                />
              </div>

              {walletPreview && (
                <div
                  className={`agent-balance-preview ${
                    walletPreview.hasAmount &&
                    (walletForm.entry_type === "adjust_minus" || !walletPreview.valid)
                      ? "is-negative"
                      : ""
                  }`}
                >
                  <span>
                    当前余额 <strong>{formatFen(walletAgent.balance_fen)}</strong>
                  </span>
                  <span>→</span>
                  {walletPreview.hasAmount ? (
                    <span
                      style={{
                        color:
                          !walletPreview.valid || walletForm.entry_type === "adjust_minus"
                            ? "var(--down)"
                            : "var(--up)",
                      }}
                    >
                      变动后余额 <strong>{formatFen(walletPreview.afterFen)}</strong>（
                      {formatSignedFen(walletPreview.deltaFen)}）
                    </span>
                  ) : (
                    <span style={{ color: "var(--ink-3)" }}>请输入有效金额后预览变动余额</span>
                  )}
                </div>
              )}

              {walletError && (
                <p className="field-error" role="alert">
                  <CastoriceIcon name="alert" size={16} />
                  <span>{walletError}</span>
                </p>
              )}
            </form>
        )}
      </OpsModalDialog>

      {/* ==================== MODAL: EDIT & RESET CREDENTIALS ==================== */}
      <OpsModalDialog
        open={Boolean(editAgent)}
        ariaLabel="编辑代理配置"
        title="编辑代理与凭证安全"
        subtitle={editAgent ? `账号：@${editAgent.username}` : undefined}
        busy={editBusy}
        onRequestClose={() => setEditAgent(null)}
        footer={
          <>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={editBusy}
              onClick={() => setEditAgent(null)}
            >
              取消
            </button>
            <button
              type="submit"
              form="agent-edit-form"
              className="btn btn-primary"
              disabled={editBusy}
            >
              {editBusy ? "保存中..." : "保存配置"}
            </button>
          </>
        }
      >
        {editAgent && (
          <form id="agent-edit-form" className="stack" onSubmit={handleSaveEditAgent}>
              <div className="agent-modal-grid">
                <div className="field-group">
                  <label className="field-label">
                    <span>代理名称</span>
                  </label>
                  <input
                    type="text"
                    className="input"
                    value={editForm.display_name}
                    onChange={(event) =>
                      setEditForm((prev) => ({ ...prev, display_name: event.target.value }))
                    }
                  />
                </div>
                <div className="field-group">
                  <label className="field-label">
                    <span>代理等级</span>
                  </label>
                  <select
                    className="select"
                    value={editForm.tier}
                    onChange={(event) =>
                      setEditForm((prev) => ({ ...prev, tier: event.target.value }))
                    }
                  >
                    <option value="bronze">铜牌代理</option>
                    <option value="silver">银牌代理</option>
                    <option value="gold">金牌代理</option>
                    <option value="vip">顶级代理</option>
                  </select>
                </div>
                <div className="field-group">
                  <label className="field-label">
                    <span>默认折扣（%）</span>
                  </label>
                  <input
                    type="number"
                    min={50}
                    max={150}
                    className="input"
                    value={editForm.discountPct}
                    onChange={(event) =>
                      setEditForm((prev) => ({ ...prev, discountPct: event.target.value }))
                    }
                  />
                </div>
                <div className="field-group">
                  <label className="field-label">
                    <span>API 限流（次/分钟）</span>
                  </label>
                  <input
                    type="number"
                    min={1}
                    max={6000}
                    className="input"
                    value={editForm.rate_limit_rpm}
                    onChange={(event) =>
                      setEditForm((prev) => ({ ...prev, rate_limit_rpm: event.target.value }))
                    }
                  />
                </div>
              </div>

              <div className="agent-modal-grid">
                <div className="field-group">
                  <label className="field-label">
                    <span>联系方式</span>
                  </label>
                  <input
                    type="text"
                    className="input"
                    value={editForm.contact}
                    onChange={(event) =>
                      setEditForm((prev) => ({ ...prev, contact: event.target.value }))
                    }
                  />
                </div>
                <div className="field-group">
                  <label className="field-label">
                    <span>API IP 白名单（逗号分隔，留空不限）</span>
                  </label>
                  <input
                    type="text"
                    className="input"
                    value={editForm.ip_whitelist}
                    onChange={(event) =>
                      setEditForm((prev) => ({ ...prev, ip_whitelist: event.target.value }))
                    }
                  />
                </div>
              </div>

              <div className="field-group">
                <label className="field-label">
                  <span>代理自定义买家售后提示</span>
                </label>
                <input
                  type="text"
                  className="input"
                  value={editForm.custom_aftersales_tip}
                  onChange={(event) =>
                    setEditForm((prev) => ({
                      ...prev,
                      custom_aftersales_tip: event.target.value,
                    }))
                  }
                />
              </div>

              <div className="field-group">
                <label className="field-label">
                  <span>备注</span>
                </label>
                <input
                  type="text"
                  className="input"
                  value={editForm.note}
                  onChange={(event) =>
                    setEditForm((prev) => ({ ...prev, note: event.target.value }))
                  }
                />
              </div>

              <div className="row" style={{ gap: 16, flexWrap: "wrap" }}>
                <label className="issue-toggle-label">
                  <input
                    type="checkbox"
                    checked={editForm.allow_self_refund_unused}
                    onChange={(event) =>
                      setEditForm((prev) => ({
                        ...prev,
                        allow_self_refund_unused: event.target.checked,
                      }))
                    }
                  />
                  <span>允许自助退未用码</span>
                </label>
                <label className="issue-toggle-label">
                  <input
                    type="checkbox"
                    checked={editForm.api_enabled}
                    onChange={(event) =>
                      setEditForm((prev) => ({ ...prev, api_enabled: event.target.checked }))
                    }
                  />
                  <span>启用外部 API</span>
                </label>
                <label className="issue-toggle-label">
                  <input
                    type="checkbox"
                    checked={editForm.require_api_signature}
                    onChange={(event) =>
                      setEditForm((prev) => ({
                        ...prev,
                        require_api_signature: event.target.checked,
                      }))
                    }
                  />
                  <span>强制 API 签名</span>
                </label>
              </div>

              <div className="inset-panel stack-xs">
                <strong style={{ fontSize: 13 }}>凭证重置（敏感操作）</strong>
                <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    onClick={() => {
                      setResetError(null);
                      setResetMode({
                        agent: editAgent,
                        reset_password: true,
                        reset_api_keys: false,
                        new_password: "",
                      });
                    }}
                  >
                    重置登录密码
                  </button>
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    onClick={() => {
                      setResetError(null);
                      setResetMode({
                        agent: editAgent,
                        reset_password: false,
                        reset_api_keys: true,
                        new_password: "",
                      });
                    }}
                  >
                    重置 API Key & Secret
                  </button>
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    onClick={() => {
                      setResetError(null);
                      setResetMode({
                        agent: editAgent,
                        reset_password: true,
                        reset_api_keys: true,
                        new_password: "",
                      });
                    }}
                  >
                    同时全部重置
                  </button>
                </div>
              </div>
            </form>
        )}
      </OpsModalDialog>

      {/* ==================== MODAL: PER-AGENT OVERRIDE PRICES ==================== */}
      <OpsModalDialog
        open={Boolean(overrideAgent)}
        ariaLabel="专属密价设置"
        title={overrideAgent ? `专属密价配置 · ${getAgentName(overrideAgent)}` : "专属密价配置"}
        subtitle="可针对单个 SKU 给大代设专属密价或单独开关；留空密价则按「全局默认价 × 代理折扣」自动折算。"
        wide
        busy={overrideSaving}
        onRequestClose={() => setOverrideAgent(null)}
        footer={
          <>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={overrideSaving}
              onClick={() => setOverrideAgent(null)}
            >
              取消
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={overrideSaving || overrideLoading}
              onClick={() => void handleSaveOverrides()}
            >
              {overrideSaving ? "保存中..." : "保存专属密价"}
            </button>
          </>
        }
      >
        {overrideAgent && (
          <>
            <div className="agent-toolbar">
              <input
                type="search"
                className="input"
                style={{ maxWidth: 260 }}
                placeholder="搜索 SKU 名称或编码..."
                value={overrideSearch}
                onChange={(event) => setOverrideSearch(event.target.value)}
              />
              <div className="row" style={{ gap: 8, alignItems: "center" }}>
                {overrideRiskStats.invalidCount > 0 && (
                  <ToneBadge
                    label={`${overrideRiskStats.invalidCount} 项格式非法`}
                    tone="danger"
                  />
                )}
                {overrideRiskStats.invertedCount > 0 && (
                  <ToneBadge
                    label={`${overrideRiskStats.invertedCount} 款已开放 SKU 倒挂预警`}
                    tone="danger"
                  />
                )}
                <span style={{ fontSize: 13 }}>全局折上折（%）：</span>
                <input
                  type="number"
                  min={50}
                  max={150}
                  className="input agent-cell-input is-narrow"
                  value={overrideDiscountPct}
                  onChange={(event) => setOverrideDiscountPct(event.target.value)}
                />
              </div>
            </div>

            {overrideLoading ? (
              <div className="skeleton" style={{ height: 180, width: "100%" }} />
            ) : (
              <div className="ops-table-wrap" style={{ maxHeight: "52vh" }}>
                <table className="ops-table">
                  <thead>
                    <tr>
                      <th>商品规格</th>
                      <th>参考成本</th>
                      <th>默认拿货价</th>
                      <th>专属开关</th>
                      <th>专属密价 (¥)</th>
                      <th>生效价与毛利</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredOverrideRows.map((row) => {
                      const discountTrimmed = overrideDiscountPct.trim();
                      const discountNum = discountTrimmed ? Number(discountTrimmed) : Number.NaN;
                      const discountFactor =
                        Number.isFinite(discountNum) && discountNum >= 50 && discountNum <= 150
                          ? discountNum / 100
                          : 1;
                      const trimmedPrice = row.overridePriceYuan.trim();
                      const customFen = trimmedPrice ? parseYuanToFen(trimmedPrice) : null;
                      const priceInvalid = trimmedPrice !== "" && customFen === null;
                      const effectiveFen =
                        priceInvalid
                          ? null
                          : customFen !== null
                            ? customFen
                            : Math.round(row.defaultPriceFen * discountFactor);
                      const costFen =
                        row.estCostFen ??
                        row.costRmbFen ??
                        (row.upstreamCostUsd !== null
                          ? Math.round(row.upstreamCostUsd * overrideFxRate * 100)
                          : null);
                      const untouched =
                        trimmedPrice === row.initialPriceYuan &&
                        overrideDiscountPct === initialOverrideDiscountPct;
                      const profitFen =
                        effectiveFen === null
                          ? null
                          : costFen !== null
                            ? effectiveFen - costFen
                            : untouched
                              ? row.estProfitFen
                              : null;
                      const isInverted =
                        profitFen !== null
                          ? profitFen < 0
                          : untouched && Boolean(row.backendIsInverted);
                      return (
                        <tr
                          key={row.sku_key}
                          className={isInverted || priceInvalid ? "agent-row-inverted" : ""}
                        >
                          <td>
                            <div style={{ fontWeight: 600 }}>{getSkuShortLabel(row.sku_key)}</div>
                            {(() => {
                              const spec = getSkuSpecSummary(row.sku_key, row.title);
                              return spec ? (
                                <div style={{ fontSize: 11.5, color: "var(--ink-3)" }}>{spec}</div>
                              ) : null;
                            })()}
                            <div style={{ fontSize: 11.5, color: "var(--ink-3)" }}>
                              {getSkuCategoryShortLabel(getSkuCategory(row.sku_key))} ·{" "}
                              <span className="mono">{row.sku_key}</span> · 全局
                              {row.globalEnabled ? "开放" : "关闭"}
                            </div>
                          </td>
                          <td style={{ whiteSpace: "nowrap", fontSize: 12.5 }}>
                            {costFen !== null ? formatFen(costFen) : "-"}
                          </td>
                          <td style={{ whiteSpace: "nowrap" }}>
                            {formatFen(row.defaultPriceFen)}
                          </td>
                          <td>
                            <select
                              className="select"
                              style={{ minWidth: 112 }}
                              value={row.overrideMode}
                              onChange={(event) => {
                                const nextMode = event.target.value as OverrideDraftRow["overrideMode"];
                                setOverrideRows((prev) =>
                                  prev.map((item) =>
                                    item.sku_key === row.sku_key
                                      ? { ...item, overrideMode: nextMode }
                                      : item
                                  )
                                );
                              }}
                            >
                              <option value="inherit">继承全局</option>
                              <option value="force_on">强制开放</option>
                              <option value="force_off">强制关闭</option>
                            </select>
                          </td>
                          <td>
                            <input
                              type="text"
                              inputMode="decimal"
                              className={`input agent-cell-input ${priceInvalid ? "is-invalid" : ""}`}
                              placeholder="留空按折扣"
                              value={row.overridePriceYuan}
                              onChange={(event) => {
                                const nextVal = event.target.value;
                                setOverrideRows((prev) =>
                                  prev.map((item) =>
                                    item.sku_key === row.sku_key
                                      ? { ...item, overridePriceYuan: nextVal }
                                      : item
                                  )
                                );
                              }}
                            />
                          </td>
                          <td style={{ whiteSpace: "nowrap", fontSize: 12.5 }}>
                            {priceInvalid || effectiveFen === null ? (
                              <ToneBadge label="密价格式非法" tone="danger" />
                            ) : (
                              <div className="stack-xs">
                                <div>
                                  <strong>{formatFen(effectiveFen)}</strong>
                                </div>
                                {profitFen !== null && (
                                  <div style={{ color: isInverted ? "var(--down)" : "var(--up)" }}>
                                    毛利 {formatSignedFen(profitFen)}
                                  </div>
                                )}
                                {isInverted && <ToneBadge label="倒挂预警" tone="danger" />}
                              </div>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </OpsModalDialog>

      {/* ==================== CONFIRM DIALOGS ==================== */}
      <ConfirmDialog
        open={walletConfirmOpen && Boolean(walletAgent)}
        title="二次核对 · 确认代理余额入账"
        confirmLabel={walletForm.entry_type === "adjust_minus" ? "确认扣减余额" : "确认入账"}
        confirmVariant={walletForm.entry_type === "adjust_minus" ? "danger" : "primary"}
        busy={walletBusy}
        errorMessage={walletConfirmError}
        onConfirm={() => void handleWalletConfirmSubmit()}
        onClose={() => {
          setWalletConfirmOpen(false);
          setWalletConfirmError(null);
        }}
      >
        {walletAgent && walletPreview && (
          <div className="stack-xs" style={{ fontSize: 13.5 }}>
            <p>
              代理：<strong>{getAgentName(walletAgent)}</strong>（@{walletAgent.username}）
            </p>
            <p>
              类型：<strong>{getLedgerEntryLabel(walletForm.entry_type).label}</strong> · 收款方式：
              <strong>{getPaymentMethodLabel(walletForm.payment_method)}</strong>
            </p>
            <p>
              变动金额：
              <strong style={{ color: walletPreview.deltaFen >= 0 ? "var(--up)" : "var(--down)" }}>
                {formatSignedFen(walletPreview.deltaFen)}
              </strong>
            </p>
            <p>
              余额变化：{formatFen(walletAgent.balance_fen)} →{" "}
              <strong>{formatFen(walletPreview.afterFen)}</strong>
            </p>
            <p>
              防重流水号：<code>{walletForm.ref_no}</code>
            </p>
          </div>
        )}
      </ConfirmDialog>

      <ConfirmDialog
        open={Boolean(toggleStatusAgent)}
        title={toggleStatusAgent?.status === "active" ? "确认冻结代理账号" : "确认解冻代理账号"}
        confirmLabel={toggleStatusAgent?.status === "active" ? "确认冻结" : "确认解冻"}
        confirmVariant={toggleStatusAgent?.status === "active" ? "danger" : "primary"}
        busy={toggleStatusBusy}
        errorMessage={toggleStatusError}
        onConfirm={() => void handleConfirmToggleStatus()}
        onClose={() => {
          setToggleStatusAgent(null);
          setToggleStatusError(null);
        }}
      >
        {toggleStatusAgent && (
          <p style={{ fontSize: 13.5 }}>
            {toggleStatusAgent.status === "active"
              ? `冻结后，代理「${getAgentName(toggleStatusAgent)}」将立即无法登录代理工作台，且所有 API 自动发货请求都会被拒绝。`
              : `解冻后，代理「${getAgentName(toggleStatusAgent)}」将恢复登录与 API 自动发货权限。`}
          </p>
        )}
      </ConfirmDialog>

      <ConfirmDialog
        open={Boolean(resetMode)}
        title="确认重置代理凭证"
        confirmLabel="确认重置并生成新凭证"
        confirmVariant="danger"
        busy={resetBusy}
        errorMessage={resetError}
        onConfirm={() => void handleConfirmResetCredentials()}
        onClose={() => {
          setResetMode(null);
          setResetError(null);
        }}
      >
        {resetMode && (
          <div className="stack-sm">
            <p style={{ fontSize: 13.5 }}>
              即将为代理 <strong>{getAgentName(resetMode.agent)}</strong> 执行：
              {resetMode.reset_password ? " 重置登录密码（旧登录立即失效）" : ""}
              {resetMode.reset_api_keys ? " 重置 API Key & Secret（旧对接立即失效）" : ""}。
            </p>
            {resetMode.reset_password && (
              <div className="field-group">
                <label className="field-label">
                  <span>指定新密码（留空则自动生成强密码）</span>
                </label>
                <input
                  type="text"
                  className="input"
                  placeholder="留空随机生成"
                  value={resetMode.new_password}
                  onChange={(event) =>
                    setResetMode((prev) =>
                      prev ? { ...prev, new_password: event.target.value } : null
                    )
                  }
                />
              </div>
            )}
          </div>
        )}
      </ConfirmDialog>

      <ConfirmDialog
        open={Boolean(refundTargetOrder)}
        title="作废未用码并原路退回代理钱包"
        confirmLabel="确认作废并退款"
        confirmVariant="danger"
        busy={refundBusy}
        errorMessage={refundError}
        onConfirm={() => void handleConfirmRefundUnused()}
        onClose={() => {
          setRefundTargetOrder(null);
          setRefundError(null);
        }}
      >
        {refundTargetOrder && (
          <div className="stack-sm">
            <p style={{ fontSize: 13.5 }}>
              将把订单 <code>{refundTargetOrder.order_no || refundTargetOrder.agent_order_id}</code>{" "}
              中还没用过的 <strong>{getOrderUnusedCount(refundTargetOrder)}</strong>{" "}
              个兑换码全部作废，并按单价 {formatFen(refundTargetOrder.unit_price_fen)} 原路退回代理余额（已经领走或正在发货的码会自动跳过）。
            </p>
            <div className="field-group">
              <label className="field-label">
                <span>退款备注（可选）</span>
              </label>
              <input
                type="text"
                className="input"
                placeholder="例如：代理闲鱼买家拍错退单"
                value={refundNote}
                onChange={(event) => setRefundNote(event.target.value)}
              />
            </div>
          </div>
        )}
      </ConfirmDialog>

      <ConfirmDialog
        open={Boolean(pricingRiskConfirm)}
        title="检测到 0 元或倒挂定价 · 确认仍要保存？"
        confirmLabel="确认风险并保存"
        confirmVariant="danger"
        busy={pricingSaving}
        errorMessage={pricingRiskError}
        onConfirm={() => {
          if (pricingRiskConfirm) {
            void executeSaveGlobalPricing(pricingRiskConfirm.payload, true);
          }
        }}
        onClose={() => {
          setPricingRiskConfirm(null);
          setPricingRiskError(null);
        }}
      >
        {pricingRiskConfirm && (
          <div className="stack-xs" style={{ fontSize: 13.5 }}>
            <p>
              当前已开放的商品规格中，检测到
              {pricingRiskConfirm.zeroCount > 0 ? (
                <>
                  {" "}
                  <strong style={{ color: "var(--down)" }}>
                    {pricingRiskConfirm.zeroCount} 款单价 ≤ 0 元
                  </strong>
                </>
              ) : null}
              {pricingRiskConfirm.zeroCount > 0 && pricingRiskConfirm.invertedCount > 0
                ? "、"
                : ""}
              {pricingRiskConfirm.invertedCount > 0 ? (
                <>
                  {" "}
                  <strong style={{ color: "var(--down)" }}>
                    {pricingRiskConfirm.invertedCount} 款存在倒挂亏损风险
                  </strong>
                </>
              ) : null}
              ，保存后代理将按此价格实时拿货。
            </p>
            <p style={{ fontSize: 12.5, color: "var(--ink-3)" }}>
              涉及规格：
              {pricingRiskConfirm.affectedTitles.slice(0, 6).join("、")}
              {pricingRiskConfirm.affectedTitles.length > 6
                ? ` 等共 ${pricingRiskConfirm.affectedTitles.length} 款`
                : ""}
            </p>
          </div>
        )}
      </ConfirmDialog>

      <ConfirmDialog
        open={handoffCloseConfirmOpen && Boolean(handoffModal)}
        title="尚未复制代理凭证，确认关闭？"
        confirmLabel="确认直接关闭"
        confirmVariant="danger"
        onConfirm={() => {
          setHandoffCloseConfirmOpen(false);
          setHandoffModal(null);
        }}
        onClose={() => setHandoffCloseConfirmOpen(false)}
      >
        <p style={{ fontSize: 13.5 }}>
          你尚未点击任何复制按钮。初始密码与 API Secret 仅本次展示明文，关闭后将永久无法再次查看，只能重新重置。
        </p>
      </ConfirmDialog>
    </div>
  );
}
