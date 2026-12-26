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
import { Link, useLocation, useNavigate } from "react-router-dom";
import {
  ApiError,
  clearAgentToken,
  createAgentOrder,
  getAgentCatalog,
  getAgentMe,
  listAgentLedger,
  listAgentOrders,
  loginAgent,
  readAgentToken,
  writeAgentToken,
} from "../../api/agentClient";
import { CastoriceIcon, type CastoriceIconName } from "../../components/CastoriceIcon";
import { CopyButton } from "../../components/CopyButton";
import { GlassTooltip } from "../../components/GlassTooltip";
import { RollingNumber, RollingNumberGroup } from "../../components/RollingNumber";
import { ToneBadge } from "../../components/StatusBadge";
import { useToast } from "../../components/ToastProvider";
import type { Format } from "@number-flow/react";
import type {
  AgentAccount,
  AgentCatalogItem,
  AgentCreateOrderResponse,
  AgentMeResponse,
  AgentOrderItem,
  AgentWalletLedgerItem,
  SkuKey,
} from "../../types/api";
import {
  SKU_CATEGORY_ORDER,
  downloadTextFile,
  formatDateTime,
  formatFen,
  formatSignedFen,
  getAgentSourceLabel,
  getAgentTierLabel,
  getLedgerEntryLabel,
  getSkuCategory,
  getSkuCategoryLabel,
  getSkuCategoryShortLabel,
  getSkuShortLabel,
  getSkuSpecSummary,
  groupBySkuCategory,
  sortBySkuCategory,
} from "../../utils/format";
import { isImeComposing } from "../../utils/ime";
import { useDocumentFavicon } from "../../utils/favicon";
import { SKU_PROFILES } from "../../utils/skuProfiles";
import "../../styles/admin-glass.css";
import "../../styles/admin-ui-primitives.css";
import "../../styles/agent-portal.css";
import { AdminWallpaperBackdrop } from "../admin/AdminWallpaperBackdrop";
import { AgentApiHubSection } from "./AgentApiHubSection";
import { AgentOrdersSection, type OrdersSubView } from "./AgentOrdersSection";

type AgentTab = "overview" | "order" | "orders" | "api";
type DeliveryPreviewFormat = "speech" | "with_url" | "code_only" | "ldxp";

const YUAN_ROLL_FORMAT: Format = {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
  useGrouping: false,
};

const COUNT_ROLL_FORMAT: Format = {
  maximumFractionDigits: 0,
  useGrouping: false,
};

const DELIVERY_FORMAT_LABELS: Record<DeliveryPreviewFormat, string> = {
  speech: "成品发货话术",
  with_url: "码 + 提货链接",
  code_only: "纯兑换码",
  ldxp: "链动小铺直粘格式",
};

const AGENT_TAB_PATHS: Record<AgentTab, string> = {
  overview: "/agent/overview",
  order: "/agent/order",
  orders: "/agent/orders",
  api: "/agent/api",
};

function resolveAgentTab(pathname: string): AgentTab {
  const normalized = pathname.replace(/\/+$/, "").toLowerCase();
  if (normalized === "/agent/order" || normalized.startsWith("/agent/order/")) {
    return "order";
  }
  if (normalized === "/agent/orders" || normalized.startsWith("/agent/orders/")) {
    return "orders";
  }
  if (normalized === "/agent/api" || normalized.startsWith("/agent/api/")) {
    return "api";
  }
  return "overview";
}

function getAgentDisplayName(agent: AgentAccount): string {
  return (agent.display_name || agent.name || agent.username || "代理伙伴").trim();
}

function getDeliveryModeLabel(item: AgentCatalogItem): string {
  if (item.delivery_summary && item.delivery_summary.trim()) {
    return item.delivery_summary.trim();
  }
  const profile = SKU_PROFILES[item.sku_key];
  const format = item.delivery_format || profile?.deliveryFormat;
  const productType = item.product_type || profile?.productType;
  if (format === "api_relay") return "自动发码 · API 密钥";
  if (format === "voucher") return "自动发码 · 兑换券码";
  if (productType === "slot") return "自动发码 · 邮箱直充席位";
  if (productType === "account") return "自动发码 · 成品账号";
  return "自动发码 · 自助提货";
}

function getDeliveryModeChip(item: AgentCatalogItem): string {
  const profile = SKU_PROFILES[item.sku_key];
  const format = item.delivery_format || profile?.deliveryFormat;
  const productType = item.product_type || profile?.productType;
  const flow = profile?.fulfillmentFlow;
  if (format === "api_relay") return "API 秒发";
  if (format === "voucher" || format === "invite_link") return "券码秒发";
  if (productType === "slot" || flow === "exclusive_admin") return "邮箱拉组";
  if (
    item.sku_key === "gpt_pro_100" ||
    item.sku_key === "gpt_pro_100_x5" ||
    item.sku_key === "gpt_pro_200" ||
    item.sku_key === "gpt_pro_500" ||
    item.sku_key === "gpt_plus_student_4m" ||
    item.sku_key === "ultra_admin_mother"
  ) {
    return "24h 现配";
  }
  if (productType === "account") return "成品秒发";
  return "自助提货";
}

function getSkuReferenceSla(item: AgentCatalogItem): string {
  if (item.sku_key === "ultra_exclusive_admin") {
    return "极速直连通道 · 通常 10~30 分钟（最晚 24h）";
  }
  const profile = SKU_PROFILES[item.sku_key];
  const fallbackEta =
    profile?.slotConfig?.waitingFallbackEta || profile?.directConfig?.waitingFallbackEta;
  if (fallbackEta) return fallbackEta;
  const format = item.delivery_format || profile?.deliveryFormat;
  const productType = item.product_type || profile?.productType;
  if (format === "api_relay") return "现货秒出 API Key · 1 分钟内";
  if (format === "voucher") return "现货秒出券码 · 1 分钟内";
  if (productType === "account") return "成品号现货秒发 · 1 分钟内";
  return "自动排队发货 · 实时更新进度";
}

const PUBLIC_SHOWCASE_BENEFITS: Array<{
  icon: CastoriceIconName;
  title: string;
  desc: string;
}> = [
  {
    icon: "zap",
    title: "零压货按需开码",
    desc: "预存钱包按单扣费，现货与直连渠道秒出可发买家兑换码与标准话术，免去囤货资金占用。",
  },
  {
    icon: "refresh",
    title: "未用码原路退款",
    desc: "买家取消订单或平台调价时，未使用的兑换码可一键作废，按原单拿货价即时退回钱包余额。",
  },
  {
    icon: "shield",
    title: "独立白标提货页",
    desc: "代理订单全程展示中性无品牌自助提货页，支持自定义售后提示语，不透出主站品牌与私人引流。",
  },
  {
    icon: "terminal",
    title: "全套 OpenAPI 对接",
    desc: "原生适配阿奇索 91 卡券、链动小铺直粘格式、REST OpenAPI 及免费 Dry-Run 沙箱联调。",
  },
];

const PUBLIC_CATEGORY_SLA: Array<{
  category: string;
  mode: string;
  sla: string;
}> = [
  {
    category: "Google / Gemini 会员（Ultra · Pro · Plus）",
    mode: "邮箱拉组 / 开通链接 / 独享整组",
    sla: "链接秒发 · 独享优先 10~30 分钟 · 家庭组常规 24h 内",
  },
  {
    category: "ChatGPT 会员与席位（Plus · Pro · Go · Business）",
    mode: "独享成品号 / 24h 现配 / 商业版席位",
    sla: "Plus / Go 现货秒发 · Pro / 学生版 24h 内 · 席位约 30 分钟",
  },
  {
    category: "AI 开发 API（Claude · Codex · DeepSeek · Gemini）",
    mode: "自动发码 · 即取 CDK / API Key",
    sla: "现货秒发 · 1 分钟内完成兑换接入",
  },
  {
    category: "Gmail 邮箱 · 语音音乐搜索 · 创意与办公",
    mode: "直登成品号 / 激活 CDK / 团队席位",
    sla: "现货秒发 · 覆盖 ElevenLabs / Suno / Perplexity / CapCut / Office",
  },
];

const PUBLIC_ONBOARD_STEPS: Array<{
  step: string;
  title: string;
  desc: string;
}> = [
  {
    step: "1",
    title: "联系渠道开户",
    desc: "确认主营品类与代理等级，开通专属分销账号与开放目录。",
  },
  {
    step: "2",
    title: "小额预存试单",
    desc: "支持按需预存备用金，钱包流水与未用码退款全程透明可查。",
  },
  {
    step: "3",
    title: "秒提货或接 API",
    desc: "手动提货秒出成品话术，或接入阿奇索、链动小铺与自建机器人。",
  },
];

function resolveCatalogStockMeta(item: AgentCatalogItem): {
  label: string;
  tone: "success" | "warning" | "danger";
  orderable: boolean;
} {
  if (item.stock_state === "out_of_stock" || item.can_order === false) {
    return { label: item.stock_label || "暂缺", tone: "danger", orderable: false };
  }
  if (item.stock_state === "low_stock") {
    return { label: item.stock_label || "余量偏紧", tone: "warning", orderable: true };
  }
  return { label: item.stock_label || "现货", tone: "success", orderable: true };
}

function makeTempExternalOrderId(): string {
  const now = new Date();
  const stamp = [
    now.getFullYear(),
    String(now.getMonth() + 1).padStart(2, "0"),
    String(now.getDate()).padStart(2, "0"),
    String(now.getHours()).padStart(2, "0"),
    String(now.getMinutes()).padStart(2, "0"),
    String(now.getSeconds()).padStart(2, "0"),
  ].join("");
  const rand = Math.random().toString(36).slice(2, 6).toUpperCase();
  return `AG-${stamp}-${rand}`;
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

export function AgentPortalPage() {
  useDocumentFavicon("agent");
  const { pushToast } = useToast();
  const location = useLocation();
  const navigate = useNavigate();

  const [token, setToken] = useState<string | null>(() => readAgentToken());
  const [me, setMe] = useState<AgentMeResponse | null>(null);
  const [checkingSession, setCheckingSession] = useState<boolean>(() => Boolean(token));
  const [activeTab, setActiveTab] = useState<AgentTab>(() => resolveAgentTab(location.pathname));
  const [ordersInitialView, setOrdersInitialView] = useState<OrdersSubView>("orders");
  const [ordersViewVersion, setOrdersViewVersion] = useState(0);
  const [scrollToRechargeTick, setScrollToRechargeTick] = useState(0);
  const deliveryResultRef = useRef<HTMLElement | null>(null);
  const rechargeCardRef = useRef<HTMLElement | null>(null);
  const pendingScrollToRechargeRef = useRef(false);

  const [loginUsername, setLoginUsername] = useState("");
  const [loginPassword, setLoginPassword] = useState("");
  const [showLoginPassword, setShowLoginPassword] = useState(false);
  const [loggingIn, setLoggingIn] = useState(false);
  const [loginError, setLoginError] = useState<string | null>(null);
  const usernameId = useId();
  const passwordId = useId();
  const loginErrorId = useId();

  const [catalog, setCatalog] = useState<AgentCatalogItem[]>([]);
  const [catalogLoading, setCatalogLoading] = useState(false);
  const [recentOrders, setRecentOrders] = useState<AgentOrderItem[]>([]);
  const [recentLedger, setRecentLedger] = useState<AgentWalletLedgerItem[]>([]);

  const [orderCategory, setOrderCategory] = useState<string>("all");
  const [orderKeyword, setOrderKeyword] = useState("");
  const [selectedSku, setSelectedSku] = useState<SkuKey | null>(null);
  const [orderQtyInput, setOrderQtyInput] = useState("1");
  const [externalOrderId, setExternalOrderId] = useState("");
  const [orderNote, setOrderNote] = useState("");
  const [placingOrder, setPlacingOrder] = useState(false);
  const [orderResult, setOrderResult] = useState<AgentCreateOrderResponse | null>(null);
  const [deliveryPreviewTab, setDeliveryPreviewTab] = useState<DeliveryPreviewFormat>("speech");
  const [calcRetailYuan, setCalcRetailYuan] = useState("");
  const [calcFeeRatePct, setCalcFeeRatePct] = useState("3");

  useEffect(() => {
    setActiveTab(resolveAgentTab(location.pathname));
  }, [location.pathname]);

  const switchTab = useCallback(
    (nextTab: AgentTab) => {
      setActiveTab(nextTab);
      const targetPath = AGENT_TAB_PATHS[nextTab];
      if (location.pathname !== targetPath) {
        navigate(targetPath);
      }
    },
    [location.pathname, navigate]
  );

  const openOrdersSection = useCallback(
    (view: OrdersSubView = "orders") => {
      setOrdersInitialView(view);
      setOrdersViewVersion((prev) => prev + 1);
      switchTab("orders");
    },
    [switchTab]
  );

  const handleJumpToRechargeGuide = useCallback(() => {
    pendingScrollToRechargeRef.current = true;
    setScrollToRechargeTick((prev) => prev + 1);
    switchTab("overview");
  }, [switchTab]);

  const clearSession = useCallback(
    (reason?: string) => {
      clearAgentToken();
      setToken(null);
      setMe(null);
      setCatalog([]);
      setRecentOrders([]);
      setRecentLedger([]);
      setOrderResult(null);
      if (reason) {
        pushToast(reason, "error");
      }
    },
    [pushToast]
  );

  const handleUnauthorized = useCallback(() => {
    clearSession("代理登录状态已失效，请重新登录");
  }, [clearSession]);

  const loadMe = useCallback(async (activeToken: string) => {
    const data = await getAgentMe(activeToken);
    setMe(data);
    return data;
  }, []);

  const loadCatalog = useCallback(
    async (activeToken: string) => {
      setCatalogLoading(true);
      try {
        const res = await getAgentCatalog(activeToken);
        setCatalog(res.items ?? []);
      } catch (caught) {
        if (caught instanceof ApiError && caught.status === 401) {
          handleUnauthorized();
          return;
        }
        pushToast(caught instanceof ApiError ? caught.message : "加载商品目录失败", "error");
      } finally {
        setCatalogLoading(false);
      }
    },
    [handleUnauthorized, pushToast]
  );

  const loadOverviewActivity = useCallback(
    async (activeToken: string) => {
      try {
        const [ordersRes, ledgerRes] = await Promise.all([
          listAgentOrders(activeToken, { limit: 5, offset: 0 }),
          listAgentLedger(activeToken, { limit: 5, offset: 0 }),
        ]);
        setRecentOrders(ordersRes.items ?? []);
        setRecentLedger(ledgerRes.items ?? []);
      } catch (caught) {
        if (caught instanceof ApiError && caught.status === 401) {
          handleUnauthorized();
          return;
        }
        pushToast(
          caught instanceof ApiError ? caught.message : "加载最近订单与账单动态失败",
          "error"
        );
      }
    },
    [handleUnauthorized, pushToast]
  );

  useEffect(() => {
    if (!token || me) {
      setCheckingSession(false);
      return;
    }
    let cancelled = false;
    setCheckingSession(true);
    getAgentMe(token)
      .then((data) => {
        if (!cancelled) {
          setMe(data);
        }
      })
      .catch((caught) => {
        if (cancelled) return;
        if (caught instanceof ApiError && caught.status === 401) {
          handleUnauthorized();
        } else {
          clearSession("连不上代理服务，请稍后重试");
        }
      })
      .finally(() => {
        if (!cancelled) {
          setCheckingSession(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [token, me, handleUnauthorized, clearSession]);

  useEffect(() => {
    if (!token || !me) return;
    void loadCatalog(token);
    void loadOverviewActivity(token);
  }, [token, me?.agent.agent_id, loadCatalog, loadOverviewActivity]);

  useEffect(() => {
    if (catalog.length === 0) return;
    if (!selectedSku || !catalog.some((item) => item.sku_key === selectedSku)) {
      const firstOrderable = catalog.find((item) => resolveCatalogStockMeta(item).orderable);
      setSelectedSku((firstOrderable ?? catalog[0]).sku_key);
    }
  }, [catalog, selectedSku]);

  const handleRefreshAll = async () => {
    if (!token) return;
    try {
      await Promise.all([
        loadMe(token),
        loadCatalog(token),
        loadOverviewActivity(token),
      ]);
      pushToast("已刷新账户余额与最新库存", "success");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        handleUnauthorized();
        return;
      }
      pushToast(caught instanceof ApiError ? caught.message : "刷新失败", "error");
    }
  };

  const handleLoginSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const usernameTrimmed = loginUsername.trim();
    if (!usernameTrimmed) {
      setLoginError("请输入代理账号");
      return;
    }
    if (!loginPassword) {
      setLoginError("请输入登录密码");
      return;
    }

    setLoggingIn(true);
    setLoginError(null);
    try {
      const loginRes = await loginAgent({
        username: usernameTrimmed,
        password: loginPassword,
      });
      const profile = await getAgentMe(loginRes.token);
      writeAgentToken(loginRes.token);
      setToken(loginRes.token);
      setMe(profile);
      setLoginPassword("");
      pushToast(`欢迎回来，${getAgentDisplayName(profile.agent)}`, "success");
      if (location.pathname.replace(/\/+$/, "") === "/agent") {
        navigate("/agent/overview", { replace: true });
      }
    } catch (caught) {
      clearAgentToken();
      setToken(null);
      if (caught instanceof ApiError) {
        setLoginError(caught.message || "账号或密码不正确，请核对后重试");
      } else {
        setLoginError("无法连接服务，请稍后重试");
      }
    } finally {
      setLoggingIn(false);
    }
  };

  const handleLoginKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter" && isImeComposing(event)) {
      event.preventDefault();
    }
  };

  const selectedCatalogItem = useMemo(
    () => catalog.find((item) => item.sku_key === selectedSku) ?? null,
    [catalog, selectedSku]
  );

  const categoryCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const item of catalog) {
      const cat = getSkuCategory(item.sku_key);
      counts.set(cat, (counts.get(cat) ?? 0) + 1);
    }
    return counts;
  }, [catalog]);

  const availableCategories = useMemo(
    () => SKU_CATEGORY_ORDER.filter((cat) => (categoryCounts.get(cat.category) ?? 0) > 0),
    [categoryCounts]
  );

  const filteredCatalog = useMemo(() => {
    const keyword = orderKeyword.trim().toLowerCase();
    const matched = catalog.filter((item) => {
      const category = getSkuCategory(item.sku_key);
      if (orderCategory !== "all" && category !== orderCategory) {
        return false;
      }
      if (!keyword) return true;
      const fullTitle = (item.sku_title || item.title || "").toLowerCase();
      const shortLabel = getSkuShortLabel(item.sku_key).toLowerCase();
      const catLabel = getSkuCategoryLabel(category).toLowerCase();
      const catShort = getSkuCategoryShortLabel(category).toLowerCase();
      return (
        fullTitle.includes(keyword) ||
        shortLabel.includes(keyword) ||
        catLabel.includes(keyword) ||
        catShort.includes(keyword) ||
        item.sku_key.toLowerCase().includes(keyword)
      );
    });
    return sortBySkuCategory(matched, (item) => item.sku_key);
  }, [catalog, orderCategory, orderKeyword]);

  const groupedFilteredCatalog = useMemo(
    () => groupBySkuCategory(filteredCatalog, (item) => item.sku_key),
    [filteredCatalog]
  );

  const maxOrderQty = Math.max(1, selectedCatalogItem?.max_qty_per_order ?? 20);
  const trimmedQtyDraft = orderQtyInput.trim();
  const parsedDraftQty = /^\d+$/.test(trimmedQtyDraft) ? Number(trimmedQtyDraft) : null;
  const clampedQty =
    parsedDraftQty !== null && parsedDraftQty >= 1 ? Math.min(maxOrderQty, parsedDraftQty) : 1;
  const totalOrderFen = selectedCatalogItem ? selectedCatalogItem.price_fen * clampedQty : 0;
  const currentBalanceFen = me?.agent.balance_fen ?? 0;
  const remainingBalanceFen = currentBalanceFen - totalOrderFen;
  const isBalanceInsufficient = Boolean(selectedCatalogItem && remainingBalanceFen < 0);
  const selectedStockMeta = selectedCatalogItem
    ? resolveCatalogStockMeta(selectedCatalogItem)
    : null;

  useEffect(() => {
    if (!selectedCatalogItem) {
      setCalcRetailYuan("");
      return;
    }
    const suggested =
      selectedCatalogItem.suggested_retail_fen > 0
        ? selectedCatalogItem.suggested_retail_fen
        : Math.round(selectedCatalogItem.price_fen * 1.25);
    setCalcRetailYuan((suggested / 100).toFixed(2));
  }, [selectedCatalogItem?.sku_key]);

  const profitCalc = useMemo(() => {
    if (!selectedCatalogItem) return null;
    const unitCostYuan = selectedCatalogItem.price_fen / 100;
    const retailYuan = Number.parseFloat(calcRetailYuan);
    const parsedFeePct = Number.parseFloat(calcFeeRatePct);
    const safeFeePct = Number.isFinite(parsedFeePct)
      ? Math.max(0, Math.min(50, parsedFeePct))
      : 0;
    const validRetail = Number.isFinite(retailYuan) && retailYuan > 0;
    const feeYuan = validRetail ? retailYuan * (safeFeePct / 100) : 0;
    const unitNetYuan = validRetail ? retailYuan - feeYuan - unitCostYuan : 0;
    const marginPct = validRetail && retailYuan > 0 ? (unitNetYuan / retailYuan) * 100 : 0;
    const batchNetYuan = unitNetYuan * clampedQty;
    return {
      validRetail,
      unitCostYuan,
      feeYuan,
      unitNetYuan,
      marginPct,
      batchNetYuan,
      safeFeePct,
    };
  }, [selectedCatalogItem, calcRetailYuan, calcFeeRatePct, clampedQty]);

  useEffect(() => {
    if (parsedDraftQty !== null && parsedDraftQty > maxOrderQty) {
      setOrderQtyInput(String(maxOrderQty));
    }
  }, [maxOrderQty, parsedDraftQty]);

  useEffect(() => {
    if (activeTab !== "order" || !orderResult) return;
    deliveryResultRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [activeTab, orderResult]);

  useEffect(() => {
    if (activeTab !== "overview" || !pendingScrollToRechargeRef.current) return;
    pendingScrollToRechargeRef.current = false;
    rechargeCardRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [activeTab, scrollToRechargeTick]);

  const handlePlaceOrder = async (event: FormEvent) => {
    event.preventDefault();
    if (!token || !selectedCatalogItem) return;
    setOrderQtyInput(String(clampedQty));
    if (!selectedStockMeta?.orderable) {
      pushToast("当前规格暂缺，请选择其他现货规格", "error");
      return;
    }
    if (isBalanceInsufficient) {
      pushToast("可用余额不足，请先按指引支付宝充值后再提货", "error");
      return;
    }

    const outTrade = externalOrderId.trim() || makeTempExternalOrderId();
    const noteTrimmed = orderNote.trim();
    setPlacingOrder(true);
    try {
      const res = await createAgentOrder(token, {
        sku_key: selectedCatalogItem.sku_key,
        qty: clampedQty,
        quantity: clampedQty,
        out_trade_no: outTrade,
        external_order_id: outTrade,
        note: noteTrimmed || undefined,
        remark: noteTrimmed || undefined,
      });
      setOrderResult(res);
      setDeliveryPreviewTab("speech");
      setExternalOrderId("");
      setOrderNote("");
      setMe((prev) =>
        prev
          ? {
              ...prev,
              agent: {
                ...prev.agent,
                balance_fen: res.balance_after_fen,
              },
            }
          : prev
      );
      pushToast(
        res.idempotent_replay
          ? "同单号防重命中，已直接显示原订单发货信息（未重复扣款）"
          : `提货成功，共出码 ${res.order.codes.length} 张`,
        "success"
      );
      void loadMe(token);
      void loadCatalog(token);
      void loadOverviewActivity(token);
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        handleUnauthorized();
        return;
      }
      pushToast(caught instanceof ApiError ? caught.message : "下单提货失败", "error");
    } finally {
      setPlacingOrder(false);
    }
  };

  const isAuthenticated = Boolean(!checkingSession && token && me);

  if (!isAuthenticated || !token || !me) {
    return (
      <div className="admin-glass-stage agent-portal-stage">
        <AdminWallpaperBackdrop variant="agent-login" />
        {checkingSession ? (
          <div className="login-shell">
            <div className="login-card agent-login-porcelain stack">
              <div className="skeleton" style={{ height: 26, width: "55%" }} />
              <div className="skeleton" style={{ height: 18, width: "80%" }} />
              <div className="skeleton" style={{ height: 48, width: "100%" }} />
            </div>
          </div>
        ) : (
          <div className="agent-public-shell">
            <div className="agent-public-topbar">
              <div className="agent-public-brand">
                <span className="agent-public-brand-icon" aria-hidden="true">
                  <CastoriceIcon name="admin-wallet" size={18} />
                </span>
                <div>
                  <div className="agent-public-brand-name">AI 货源分销云台</div>
                  <div className="agent-public-brand-tag">B2B 货源直供 · 自动化发卡门户</div>
                </div>
              </div>
              <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                <span className="agent-portal-identity-badge">B2B 合作通道</span>
                <Link to="/" className="btn btn-secondary btn-sm">
                  <CastoriceIcon name="arrow-left" size={15} />
                  <span>返回自助提货首页</span>
                </Link>
              </div>
            </div>

            <div className="agent-public-grid">
              <section className="agent-showcase-panel" aria-label="分销合作优势与品类一览">
                <div className="agent-hero-card stack-sm">
                  <span className="agent-hero-eyebrow">
                    <CastoriceIcon name="zap" size={13} />
                    <span>按需预存秒出码 · 独立无品牌提货页</span>
                  </span>
                  <h1 className="agent-hero-heading">全品类 AI 货源分销合作工作台</h1>
                  <p className="agent-hero-desc">
                    面向电商卖家、闲鱼/链动小铺商家与自动化发卡团队：预存按单秒出码、独立无品牌提货页，支持阿奇索与全套 OpenAPI。
                  </p>

                  <div className="agent-hero-metrics">
                    {PUBLIC_SHOWCASE_BENEFITS.map((item) => (
                      <div key={item.title} className="agent-hero-metric">
                        <div className="row" style={{ gap: 6, marginBottom: 4 }}>
                          <CastoriceIcon name={item.icon} size={15} />
                          <span className="agent-hero-metric-title">{item.title}</span>
                        </div>
                        <p className="agent-hero-metric-sub">{item.desc}</p>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="ops-card stack-sm">
                  <div className="ops-section-head">
                    <div>
                      <h2 className="ops-section-title">热门供货品类与参考交付时效</h2>
                      <p className="ops-section-sub">
                        登录后按代理等级查看实时拿货价、建议零售价与单笔上限
                      </p>
                    </div>
                    <ToneBadge tone="success" label="全品类现货直供" />
                  </div>
                  <div className="ops-table-wrap">
                    <table className="ops-table">
                      <thead>
                        <tr>
                          <th>主营品类</th>
                          <th>发货方式</th>
                          <th>参考交付时效</th>
                        </tr>
                      </thead>
                      <tbody>
                        {PUBLIC_CATEGORY_SLA.map((row) => (
                          <tr key={row.category}>
                            <td>
                              <strong>{row.category}</strong>
                            </td>
                            <td>{row.mode}</td>
                            <td className="ops-tabular">{row.sla}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>

                <div className="ops-card stack-sm">
                  <div className="ops-section-head" style={{ marginBottom: 4 }}>
                    <h2 className="ops-section-title">3 步开启自动化分销</h2>
                  </div>
                  <div className="agent-onboard-strip">
                    {PUBLIC_ONBOARD_STEPS.map((step) => (
                      <div key={step.step} className="agent-onboard-item">
                        <span className="agent-onboard-num" aria-hidden="true">
                          {step.step}
                        </span>
                        <div style={{ fontWeight: 600, fontSize: 13.5, marginBottom: 3 }}>
                          {step.title}
                        </div>
                        <p className="field-hint" style={{ margin: 0 }}>
                          {step.desc}
                        </p>
                      </div>
                    ))}
                  </div>
                </div>
              </section>

              <div className="agent-login-column">
                <form
                  className="agent-login-porcelain stack"
                  onSubmit={handleLoginSubmit}
                  noValidate
                >
                  <div className="agent-login-header">
                    <div className="row" style={{ gap: 10 }}>
                      <span className="agent-public-brand-icon" aria-hidden="true">
                        <CastoriceIcon name="admin-wallet" size={18} />
                      </span>
                      <div>
                        <h2 className="agent-login-title">登录代理分销工作台</h2>
                        <p className="agent-login-sub">
                          输入专属代理账号，自助秒提货、对账与联调自动发货 API
                        </p>
                      </div>
                    </div>
                  </div>

                  <div className="field-group">
                    <label htmlFor={usernameId} className="field-label">
                      <span>代理账号</span>
                      <span className="field-hint">由渠道管理员开户发放</span>
                    </label>
                    <input
                      id={usernameId}
                      type="text"
                      className={`input ${loginError ? "input-error" : ""}`}
                      placeholder="请输入代理登录账号"
                      autoComplete="username"
                      enterKeyHint="next"
                      value={loginUsername}
                      disabled={loggingIn}
                      onChange={(event) => {
                        setLoginUsername(event.target.value);
                        if (loginError) setLoginError(null);
                      }}
                      onKeyDown={handleLoginKeyDown}
                    />
                  </div>

                  <div className="field-group">
                    <label htmlFor={passwordId} className="field-label">
                      <span>登录密码</span>
                      <span className="field-hint">仅当前浏览器会话有效</span>
                    </label>
                    <div className="input-wrap">
                      <input
                        id={passwordId}
                        type={showLoginPassword ? "text" : "password"}
                        className={`input input-with-action ${loginError ? "input-error" : ""}`}
                        placeholder="请输入代理登录密码"
                        autoComplete="current-password"
                        enterKeyHint="go"
                        value={loginPassword}
                        disabled={loggingIn}
                        aria-invalid={Boolean(loginError)}
                        aria-describedby={loginError ? loginErrorId : undefined}
                        onChange={(event) => {
                          setLoginPassword(event.target.value);
                          if (loginError) setLoginError(null);
                        }}
                        onKeyDown={handleLoginKeyDown}
                      />
                      <GlassTooltip
                        content={showLoginPassword ? "隐藏密码" : "显示密码"}
                        placement="top"
                      >
                        <button
                          type="button"
                          className="input-action-btn"
                          aria-label={showLoginPassword ? "隐藏密码" : "显示密码"}
                          onClick={() => setShowLoginPassword((prev) => !prev)}
                        >
                          <CastoriceIcon
                            name={showLoginPassword ? "eye-off" : "eye"}
                            size={17}
                          />
                        </button>
                      </GlassTooltip>
                    </div>
                    {loginError && (
                      <p id={loginErrorId} className="field-error" role="alert">
                        <CastoriceIcon name="alert" size={16} />
                        <span>{loginError}</span>
                      </p>
                    )}
                  </div>

                  <button
                    type="submit"
                    className={`btn btn-primary btn-lg btn-block ${loggingIn ? "is-loading" : ""}`}
                    disabled={loggingIn}
                    aria-busy={loggingIn}
                  >
                    {loggingIn ? (
                      <>
                        <CastoriceIcon name="refresh" size={17} spin />
                        <span>正在验证账号...</span>
                      </>
                    ) : (
                      <span>进入代理工作台</span>
                    )}
                  </button>

                  <div className="agent-login-foot-note">
                    <p className="field-hint">
                      需要开通代理合作账号、获取最新拿货价表或重置密码，请联系渠道管理员处理。
                    </p>
                    <p className="field-hint">
                      安全提示：登录凭证仅保留在当前标签页会话，关闭页面自动登出。
                    </p>
                  </div>
                </form>
              </div>
            </div>
          </div>
        )}
      </div>
    );
  }

  const { agent } = me;
  const agentName = getAgentDisplayName(agent);
  const rechargeMemo = `代理充值 ${agent.username}`;
  const rechargeGuideCopyText =
    me.recharge_guide && me.recharge_guide.trim()
      ? me.recharge_guide.trim()
      : `请联系渠道管理员获取最新支付宝收款方式，打款时在备注栏填写你的代理账号 ${agent.username}，提供支付宝交易流水号后 1 分钟内人工核验入账。`;

  const navItems: Array<{
    id: AgentTab;
    label: string;
    icon: CastoriceIconName;
  }> = [
    { id: "overview", label: "工作台与钱包", icon: "admin-overview" },
    { id: "order", label: "手动提货台", icon: "admin-craft" },
    { id: "orders", label: "订单与账单", icon: "admin-ledger" },
    { id: "api", label: "API 自动发货", icon: "admin-settings" },
  ];

  const deliveryPreviewContent = orderResult
    ? deliveryPreviewTab === "speech"
      ? orderResult.delivery_message
      : deliveryPreviewTab === "with_url"
      ? orderResult.export_lines_with_url
      : deliveryPreviewTab === "code_only"
      ? orderResult.export_lines_code_only
      : orderResult.export_lines_ldxp
    : "";

  return (
    <div className="admin-glass-stage agent-portal-stage">
      <AdminWallpaperBackdrop variant="agent-workspace" />
      <div className="admin-shell">
        <aside className="admin-rail" aria-label="代理工作台侧栏">
          <div className="admin-rail-top-mobile">
            <Link
              to="/agent/overview"
              className="admin-rail-brand"
              onClick={() => setActiveTab("overview")}
            >
              <span className="agent-brand-mark" aria-hidden="true">
                <CastoriceIcon name="admin-wallet" size={20} />
              </span>
              <div>
                <div className="admin-rail-title">AI 分销代理台</div>
                <div className="admin-rail-sub">
                  {agentName} · {getAgentTierLabel(agent.tier)}
                </div>
              </div>
            </Link>

            <div className="admin-mobile-actions">
              <span className="agent-mobile-wallet-chip" aria-label="当前可用余额">
                <RollingNumber value={agent.balance_fen / 100} prefix="¥" format={YUAN_ROLL_FORMAT} />
              </span>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                aria-label="刷新余额与库存"
                title="刷新余额与库存"
                onClick={handleRefreshAll}
              >
                <CastoriceIcon name="refresh" size={15} spin={catalogLoading} />
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                aria-label="退出代理工作台"
                title="退出代理工作台"
                onClick={() => clearSession("已退出代理工作台")}
              >
                <CastoriceIcon name="admin-bye" size={18} />
              </button>
            </div>
          </div>

          <div className="agent-rail-wallet-pill">
            <div className="row-between">
              <span className="agent-rail-wallet-label">可用余额</span>
              <span className="agent-portal-identity-badge">{getAgentTierLabel(agent.tier)}</span>
            </div>
            <div className="agent-rail-wallet-amount">
              <RollingNumber value={agent.balance_fen / 100} prefix="¥" format={YUAN_ROLL_FORMAT} />
            </div>
            <div className="agent-rail-wallet-meta">
              <span>账号：{agent.username}</span>
              <button type="button" className="issue-inline-action" onClick={handleRefreshAll}>
                刷新
              </button>
            </div>
          </div>

          <nav className="admin-rail-nav" aria-label="代理工作台导航">
            {navItems.map((navItem) => {
              const isActive = activeTab === navItem.id;
              return (
                <button
                  key={navItem.id}
                  type="button"
                  className={`rail-nav-btn ${isActive ? "is-active" : ""}`}
                  aria-current={isActive ? "page" : undefined}
                  onClick={() => {
                    if (navItem.id === "orders") {
                      openOrdersSection("orders");
                    } else {
                      switchTab(navItem.id);
                    }
                  }}
                >
                  <span className="rail-nav-left">
                    <CastoriceIcon name={navItem.icon} size={22} />
                    <span>{navItem.label}</span>
                  </span>
                </button>
              );
            })}
          </nav>

          <div className="admin-rail-footer">
            <button type="button" className="rail-nav-btn" onClick={handleRefreshAll}>
              <span className="rail-nav-left">
                <CastoriceIcon name="refresh" size={18} />
                <span>同步余额与库存</span>
              </span>
            </button>
            <button
              type="button"
              className="rail-nav-btn"
              onClick={() => clearSession("已退出代理工作台")}
            >
              <span className="rail-nav-left">
                <CastoriceIcon name="admin-bye" size={20} />
                <span>退出登录</span>
              </span>
            </button>
          </div>
        </aside>

        <main className="admin-workspace">
          {activeTab === "overview" && (
            <div className="stack">
              <header className="admin-header admin-header--minimal ops-page-header">
                <div>
                  <h1 className="admin-title">工作台与钱包</h1>
                  <p className="admin-sub">
                    {agentName}（<code className="mono">{agent.username}</code>）· 随时查看预存余额、支付宝充值与实时动态
                  </p>
                </div>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={handleRefreshAll}
                >
                  <CastoriceIcon name="refresh" size={15} />
                  <span>刷新数据</span>
                </button>
              </header>

              <section className="card ops-card agent-portal-hero">
                <div className="agent-portal-hero-main">
                  <div className="row" style={{ gap: 8 }}>
                    <span className="agent-portal-identity-badge">
                      {getAgentTierLabel(agent.tier)}
                    </span>
                    <ToneBadge
                      tone={agent.status === "active" ? "success" : "danger"}
                      label={agent.status === "active" ? "账户正常" : "账户已冻结"}
                    />
                    {agent.allow_self_refund_unused && (
                      <ToneBadge tone="info" label="支持未用码自助退余额" />
                    )}
                  </div>
                  <div className="agent-hero-balance-label">可用预存余额</div>
                  <div className="agent-hero-balance-value">
                    <RollingNumber value={agent.balance_fen / 100} prefix="¥" format={YUAN_ROLL_FORMAT} />
                  </div>
                  <div className="agent-hero-actions">
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() => switchTab("order")}
                    >
                      <CastoriceIcon name="admin-craft" size={18} />
                      <span>立即手动提货</span>
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => switchTab("api")}
                    >
                      <CastoriceIcon name="admin-settings" size={18} />
                      <span>配置闲鱼 / 淘宝 / 链动小铺自动发货</span>
                    </button>
                  </div>
                </div>

                <RollingNumberGroup>
                  <div className="agent-hero-stats">
                    <div className="inset-panel stack-xs">
                      <span className="agent-kpi-label">累计充值</span>
                      <strong className="agent-kpi-value is-success">
                        <RollingNumber
                          value={agent.total_recharged_fen / 100}
                          prefix="¥"
                          format={YUAN_ROLL_FORMAT}
                        />
                      </strong>
                      <span className="agent-kpi-sub">支付宝/人工入账总额</span>
                    </div>
                    <div className="inset-panel stack-xs">
                      <span className="agent-kpi-label">累计提货</span>
                      <strong className="agent-kpi-value">
                        <RollingNumber
                          value={agent.total_spent_fen / 100}
                          prefix="¥"
                          format={YUAN_ROLL_FORMAT}
                        />
                      </strong>
                      <span className="agent-kpi-sub">
                        历史总单数{" "}
                        <RollingNumber
                          value={agent.orders_count ?? recentOrders.length}
                          format={COUNT_ROLL_FORMAT}
                        />{" "}
                        单
                      </span>
                    </div>
                    <div className="inset-panel stack-xs">
                      <span className="agent-kpi-label">今日消耗</span>
                      <strong className="agent-kpi-value is-highlight">
                        <RollingNumber
                          value={me.today_spent_fen / 100}
                          prefix="¥"
                          format={YUAN_ROLL_FORMAT}
                        />
                      </strong>
                      <span className="agent-kpi-sub">
                        今日提货{" "}
                        <RollingNumber value={me.today_orders_count} format={COUNT_ROLL_FORMAT} /> 单
                      </span>
                    </div>
                    <div className="inset-panel stack-xs">
                      <span className="agent-kpi-label">开放商品</span>
                      <strong className="agent-kpi-value">
                        <RollingNumber value={catalog.length} format={COUNT_ROLL_FORMAT} suffix=" 款" />
                      </strong>
                      <span className="agent-kpi-sub">
                        实时现货{" "}
                        <RollingNumber
                          value={catalog.filter((item) => resolveCatalogStockMeta(item).orderable).length}
                          format={COUNT_ROLL_FORMAT}
                        />{" "}
                        款
                      </span>
                    </div>
                  </div>
                </RollingNumberGroup>
              </section>

              <section ref={rechargeCardRef} className="card ops-card agent-recharge-card stack-sm">
                <div className="row-between">
                  <div>
                    <h2 className="card-title">支付宝人工充值入账指引</h2>
                    <p className="card-subtitle">
                      转账时请务必备注你的代理账号，发送转账截图或支付宝订单号给渠道管理员即可秒入账
                    </p>
                  </div>
                  <div className="row" style={{ flexWrap: "wrap" }}>
                    <CopyButton
                      text={agent.username}
                      label={`复制账号 ${agent.username}`}
                      toastMessage={`已复制代理账号 ${agent.username}`}
                    />
                    <CopyButton
                      text={rechargeMemo}
                      label="复制转账备注"
                      variant="primary"
                      toastMessage={`已复制备注：${rechargeMemo}`}
                    />
                    <CopyButton
                      text={rechargeGuideCopyText}
                      label="复制收款指引"
                      toastMessage="已复制支付宝人工充值收款指引"
                    />
                  </div>
                </div>

                <div className="inset-panel agent-recharge-guide-box">
                  {me.recharge_guide && me.recharge_guide.trim() ? (
                    <pre className="agent-guide-prose">{me.recharge_guide.trim()}</pre>
                  ) : (
                    <p className="agent-guide-prose">
                      请联系渠道管理员获取最新支付宝收款方式，打款时在备注栏填写你的代理账号{" "}
                      <strong className="mono">{agent.username}</strong>，提供支付宝交易流水号后 1 分钟内人工核验入账。
                    </p>
                  )}
                </div>
              </section>

              <div className="agent-portal-two-col">
                <section className="card ops-card stack-sm">
                  <div className="row-between">
                    <h2 className="card-title">最近 5 笔提货动态</h2>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() => openOrdersSection("orders")}
                    >
                      <span>查看全部</span>
                      <CastoriceIcon name="arrow-right" size={14} />
                    </button>
                  </div>
                  {recentOrders.length === 0 ? (
                    <div className="inset-panel field-hint">
                      暂无提货记录，去「手动提货台」体验第一笔出码吧。
                    </div>
                  ) : (
                    <div className="stack-xs">
                      {recentOrders.map((order) => {
                        const qty = order.qty ?? order.quantity ?? order.codes.length;
                        const statusMeta = getOrderStatusMeta(order.status);
                        return (
                          <div key={order.agent_order_id} className="inset-panel agent-recent-row">
                            <div className="stack-xs" style={{ minWidth: 0 }}>
                              <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
                                <strong>
                                  {order.sku_title || getSkuShortLabel(order.sku_key)} × {qty}
                                </strong>
                                <ToneBadge tone={statusMeta.tone} label={statusMeta.label} />
                              </div>
                              <div className="field-hint">
                                {formatDateTime(order.created_at)} ·{" "}
                                {getAgentSourceLabel(order.source)} ·{" "}
                                <code className="mono">
                                  {order.order_no || order.agent_order_id}
                                </code>
                              </div>
                            </div>
                            <strong className="agent-price-ink">{formatFen(order.total_fen)}</strong>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </section>

                <section className="card ops-card stack-sm">
                  <div className="row-between">
                    <h2 className="card-title">最近 5 笔钱包账单</h2>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() => openOrdersSection("ledger")}
                    >
                      <span>查看流水</span>
                      <CastoriceIcon name="arrow-right" size={14} />
                    </button>
                  </div>
                  {recentLedger.length === 0 ? (
                    <div className="inset-panel field-hint">暂无钱包收支流水。</div>
                  ) : (
                    <div className="stack-xs">
                      {recentLedger.map((entry) => {
                        const meta = getLedgerEntryLabel(entry.entry_type);
                        return (
                          <div key={entry.ledger_id} className="inset-panel agent-recent-row">
                            <div className="stack-xs" style={{ minWidth: 0 }}>
                              <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
                                <ToneBadge tone={meta.tone} label={meta.label} />
                                <span className="field-hint">
                                  {formatDateTime(entry.created_at)}
                                </span>
                              </div>
                              <div className="field-hint">
                                余额 {formatFen(entry.balance_after_fen)}
                                {entry.note ? ` · ${entry.note}` : ""}
                              </div>
                            </div>
                            <strong
                              className={
                                entry.delta_fen >= 0 ? "agent-delta-pos" : "agent-delta-neg"
                              }
                            >
                              {formatSignedFen(entry.delta_fen)}
                            </strong>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </section>
              </div>
            </div>
          )}

          {activeTab === "order" && (
            <div className="stack">
              <header className="admin-header admin-header--minimal ops-page-header">
                <div>
                  <h1 className="admin-title">手动提货台</h1>
                  <p className="admin-sub">
                    按代理专属拿货价实时秒出兑换码与成品发货话术，支持链动小铺直粘格式与 TXT 批量导出
                  </p>
                </div>
                <div className="row">
                  <span className="agent-mobile-wallet-chip">
                    当前可用余额 <strong>{formatFen(agent.balance_fen)}</strong>
                  </span>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    disabled={catalogLoading}
                    onClick={() => void loadCatalog(token)}
                  >
                    <CastoriceIcon name="refresh" size={15} spin={catalogLoading} />
                    <span>刷新现货</span>
                  </button>
                </div>
              </header>

              {orderResult && (
                <section
                  ref={deliveryResultRef}
                  className="card ops-card agent-delivery-result stack-sm"
                  aria-live="polite"
                >
                  <div className="row-between">
                    <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                      <CastoriceIcon name="check" size={22} />
                      <strong>
                        提货成功：
                        {orderResult.order.sku_title || getSkuShortLabel(orderResult.order.sku_key)}{" "}
                        × {orderResult.order.codes.length} 张
                      </strong>
                      {orderResult.idempotent_replay && (
                        <ToneBadge tone="warning" label="同单号防重 · 未重复扣款" />
                      )}
                      <ToneBadge
                        tone="info"
                        label={`订单 ${orderResult.order.order_no || orderResult.order.agent_order_id}`}
                      />
                    </div>
                    <div className="row">
                      <span className="field-hint">
                        实扣 {formatFen(orderResult.order.total_fen)} · 剩余{" "}
                        <strong>{formatFen(orderResult.balance_after_fen)}</strong>
                      </span>
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        onClick={() => setOrderResult(null)}
                      >
                        收起
                      </button>
                    </div>
                  </div>

                  <div className="agent-delivery-quick-actions">
                    <CopyButton
                      text={orderResult.delivery_message}
                      label="一键复制给买家发货话术"
                      variant="primary"
                      size="md"
                      toastMessage="已复制成品发货话术，可直接发送给买家"
                    />
                    <CopyButton
                      text={orderResult.export_lines_with_url}
                      label="复制直达提货链接"
                      size="sm"
                      toastMessage="已复制兑换码与提货链接"
                    />
                    <CopyButton
                      text={orderResult.export_lines_code_only}
                      label="复制纯兑换码"
                      size="sm"
                      toastMessage="已复制纯兑换码"
                    />
                    <CopyButton
                      text={orderResult.export_lines_ldxp}
                      label="复制链动小铺直粘格式"
                      size="sm"
                      toastMessage="已复制链动小铺卡密直粘格式"
                    />
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => {
                        const orderNo =
                          orderResult.order.order_no || orderResult.order.agent_order_id;
                        downloadTextFile(
                          `${orderResult.order.sku_key}-${orderNo}.txt`,
                          deliveryPreviewContent
                        );
                        pushToast(
                          `已下载「${DELIVERY_FORMAT_LABELS[deliveryPreviewTab]}」TXT 文件`,
                          "success"
                        );
                      }}
                    >
                      <CastoriceIcon name="download" size={15} />
                      <span>下载 TXT（{DELIVERY_FORMAT_LABELS[deliveryPreviewTab]}）</span>
                    </button>
                  </div>

                  <div className="ops-subtabs" role="tablist" aria-label="交付格式预览切换">
                    {(
                      [
                        ["speech", "成品发货话术"],
                        ["with_url", "码 + 提货链接"],
                        ["code_only", "纯兑换码"],
                        ["ldxp", "链动小铺直粘格式"],
                      ] as Array<[DeliveryPreviewFormat, string]>
                    ).map(([key, label]) => (
                      <button
                        key={key}
                        type="button"
                        role="tab"
                        aria-selected={deliveryPreviewTab === key}
                        className={`ops-subtab ${deliveryPreviewTab === key ? "is-active" : ""}`}
                        onClick={() => setDeliveryPreviewTab(key)}
                      >
                        {label}
                      </button>
                    ))}
                  </div>

                  <pre className="code-output">{deliveryPreviewContent}</pre>
                </section>
              )}

              <div className="agent-order-layout">
                <section className="card ops-card stack-sm">
                  <div className="row-between">
                    <h2 className="card-title">选择商品规格</h2>
                    <span className="issue-filter-count">
                      {filteredCatalog.length} / {catalog.length} 款
                    </span>
                  </div>

                  <div className="issue-filter-bar">
                    <input
                      type="search"
                      className="input issue-filter-search"
                      placeholder="按商品名或编码快筛（如 ChatGPT / Codex / Ultra / Claude）..."
                      value={orderKeyword}
                      onChange={(event) => setOrderKeyword(event.target.value)}
                    />
                  </div>

                  <div className="row" style={{ flexWrap: "wrap", gap: 6 }}>
                    <button
                      type="button"
                      className={`filter-pill ${orderCategory === "all" ? "is-active" : ""}`}
                      onClick={() => setOrderCategory("all")}
                    >
                      全部 ({catalog.length})
                    </button>
                    {availableCategories.map((cat) => (
                      <button
                        key={cat.category}
                        type="button"
                        className={`filter-pill ${orderCategory === cat.category ? "is-active" : ""}`}
                        onClick={() => setOrderCategory(cat.category)}
                      >
                        {cat.shortLabel} ({categoryCounts.get(cat.category) ?? 0})
                      </button>
                    ))}
                  </div>

                  {catalogLoading && catalog.length === 0 ? (
                    <div className="stack-xs">
                      <div className="skeleton" style={{ height: 74 }} />
                      <div className="skeleton" style={{ height: 74 }} />
                      <div className="skeleton" style={{ height: 74 }} />
                    </div>
                  ) : filteredCatalog.length === 0 ? (
                    <div className="inset-panel field-hint">
                      没有找到匹配的开放商品，请尝试切换品类或清空搜索关键词。
                    </div>
                  ) : orderCategory === "all" && !orderKeyword.trim() ? (
                    <div className="agent-catalog-groups">
                      {groupedFilteredCatalog.map((group) => (
                        <div key={group.category} className="agent-catalog-group">
                          <div className="agent-catalog-group-header">
                            <span className="agent-catalog-group-title">{group.label}</span>
                            <span className="agent-catalog-group-count">{group.items.length} 款</span>
                          </div>
                          <div className="agent-catalog-grid">
                            {group.items.map((item) => {
                              const stockMeta = resolveCatalogStockMeta(item);
                              const isSelected = selectedSku === item.sku_key;
                              const fullTitle = item.sku_title || item.title || "";
                              const shortLabel = getSkuShortLabel(item.sku_key);
                              const specSummary = getSkuSpecSummary(item.sku_key, fullTitle);
                              const profitSpaceFen =
                                item.suggested_retail_fen > item.price_fen
                                  ? item.suggested_retail_fen - item.price_fen
                                  : 0;
                              return (
                                <button
                                  key={item.sku_key}
                                  type="button"
                                  className={`agent-catalog-card ${isSelected ? "is-selected" : ""} ${
                                    !stockMeta.orderable ? "is-out" : ""
                                  }`}
                                  onClick={() => {
                                    setSelectedSku(item.sku_key);
                                    setOrderQtyInput((prev) => {
                                      const trimmed = prev.trim();
                                      if (!trimmed || !/^\d+$/.test(trimmed)) return "1";
                                      const parsed = Number(trimmed);
                                      return String(
                                        Math.max(1, Math.min(item.max_qty_per_order, parsed))
                                      );
                                    });
                                  }}
                                >
                                  <div className="row-between" style={{ alignItems: "flex-start" }}>
                                    <div className="agent-catalog-title">{shortLabel}</div>
                                    <ToneBadge tone={stockMeta.tone} label={stockMeta.label} />
                                  </div>
                                  {specSummary && (
                                    <div className="agent-catalog-spec">{specSummary}</div>
                                  )}
                                  <div className="agent-catalog-badges">
                                    <span className="agent-mini-chip">
                                      {getSkuCategoryShortLabel(getSkuCategory(item.sku_key))}
                                    </span>
                                    <span className="agent-mini-chip">
                                      {getDeliveryModeChip(item)}
                                    </span>
                                    <code className="agent-catalog-code mono">{item.sku_key}</code>
                                  </div>
                                  <div className="agent-catalog-sla">
                                    参考时效：{getSkuReferenceSla(item)}
                                  </div>
                                  <div className="agent-catalog-pricing">
                                    <div>
                                      <span className="agent-catalog-price-label">代理拿货价</span>
                                      <strong className="agent-catalog-price">
                                        {formatFen(item.price_fen)}
                                      </strong>
                                    </div>
                                    <div style={{ textAlign: "right" }}>
                                      <div className="field-hint">
                                        建议零售 {formatFen(item.suggested_retail_fen)}
                                      </div>
                                      {profitSpaceFen > 0 && (
                                        <div className="agent-profit-space">
                                          参考单利 +{formatFen(profitSpaceFen)}
                                        </div>
                                      )}
                                    </div>
                                  </div>
                                </button>
                              );
                            })}
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="agent-catalog-grid">
                      {filteredCatalog.map((item) => {
                        const stockMeta = resolveCatalogStockMeta(item);
                        const isSelected = selectedSku === item.sku_key;
                        const fullTitle = item.sku_title || item.title || "";
                        const shortLabel = getSkuShortLabel(item.sku_key);
                        const specSummary = getSkuSpecSummary(item.sku_key, fullTitle);
                        const profitSpaceFen =
                          item.suggested_retail_fen > item.price_fen
                            ? item.suggested_retail_fen - item.price_fen
                            : 0;
                        return (
                          <button
                            key={item.sku_key}
                            type="button"
                            className={`agent-catalog-card ${isSelected ? "is-selected" : ""} ${
                              !stockMeta.orderable ? "is-out" : ""
                            }`}
                            onClick={() => {
                              setSelectedSku(item.sku_key);
                              setOrderQtyInput((prev) => {
                                const trimmed = prev.trim();
                                if (!trimmed || !/^\d+$/.test(trimmed)) return "1";
                                const parsed = Number(trimmed);
                                return String(
                                  Math.max(1, Math.min(item.max_qty_per_order, parsed))
                                );
                              });
                            }}
                          >
                            <div className="row-between" style={{ alignItems: "flex-start" }}>
                              <div className="agent-catalog-title">{shortLabel}</div>
                              <ToneBadge tone={stockMeta.tone} label={stockMeta.label} />
                            </div>
                            {specSummary && (
                              <div className="agent-catalog-spec">{specSummary}</div>
                            )}
                            <div className="agent-catalog-badges">
                              <span className="agent-mini-chip">
                                {getSkuCategoryShortLabel(getSkuCategory(item.sku_key))}
                              </span>
                              <span className="agent-mini-chip">
                                {getDeliveryModeChip(item)}
                              </span>
                              <code className="agent-catalog-code mono">{item.sku_key}</code>
                            </div>
                            <div className="agent-catalog-sla">
                              参考时效：{getSkuReferenceSla(item)}
                            </div>
                            <div className="agent-catalog-pricing">
                              <div>
                                <span className="agent-catalog-price-label">代理拿货价</span>
                                <strong className="agent-catalog-price">
                                  {formatFen(item.price_fen)}
                                </strong>
                              </div>
                              <div style={{ textAlign: "right" }}>
                                <div className="field-hint">
                                  建议零售 {formatFen(item.suggested_retail_fen)}
                                </div>
                                {profitSpaceFen > 0 && (
                                  <div className="agent-profit-space">
                                    参考单利 +{formatFen(profitSpaceFen)}
                                  </div>
                                )}
                              </div>
                            </div>
                          </button>
                        );
                      })}
                    </div>
                  )}
                </section>

                <aside className="card ops-card agent-checkout-card stack-sm">
                  <div>
                    <h2 className="card-title">确认提货单</h2>
                    <p className="card-subtitle">
                      下单后从预存钱包实时扣款，立即生成可发买家的提货码与话术
                    </p>
                  </div>

                  {!selectedCatalogItem ? (
                    <div className="inset-panel field-hint">请先在左侧选择一款商品规格</div>
                  ) : (
                    <form className="stack-sm" onSubmit={handlePlaceOrder}>
                      <div className="inset-panel stack-xs">
                        <div className="row-between" style={{ alignItems: "flex-start" }}>
                          <div className="stack-xs" style={{ gap: 2 }}>
                            <strong>{getSkuShortLabel(selectedCatalogItem.sku_key)}</strong>
                            {(() => {
                              const spec = getSkuSpecSummary(
                                selectedCatalogItem.sku_key,
                                selectedCatalogItem.sku_title || selectedCatalogItem.title
                              );
                              return spec ? <span className="field-hint">{spec}</span> : null;
                            })()}
                          </div>
                          {selectedStockMeta && (
                            <ToneBadge
                              tone={selectedStockMeta.tone}
                              label={selectedStockMeta.label}
                            />
                          )}
                        </div>
                        <div className="row-between field-hint">
                          <span>{getDeliveryModeLabel(selectedCatalogItem)}</span>
                          <code className="mono">{selectedCatalogItem.sku_key}</code>
                        </div>
                        <div className="row-between field-hint">
                          <span>参考交付时效</span>
                          <span>{getSkuReferenceSla(selectedCatalogItem)}</span>
                        </div>
                        <div className="row-between">
                          <span className="field-hint">单张拿货价</span>
                          <strong className="agent-price-ink">
                            {formatFen(selectedCatalogItem.price_fen)}
                          </strong>
                        </div>
                      </div>

                      <div className="field-group">
                        <label className="field-label" htmlFor="agent-order-qty">
                          <span>提货数量</span>
                          <span className="field-hint">单笔上限 {maxOrderQty} 张</span>
                        </label>
                        <input
                          id="agent-order-qty"
                          type="number"
                          className="input"
                          min={1}
                          max={maxOrderQty}
                          value={orderQtyInput}
                          onChange={(event) => {
                            const raw = event.target.value;
                            if (raw === "" || /^\d+$/.test(raw)) {
                              setOrderQtyInput(raw);
                            }
                          }}
                          onBlur={() => setOrderQtyInput(String(clampedQty))}
                        />
                        <div className="issue-qty-pills">
                          {[1, 5, 10, 20]
                            .filter((preset) => preset <= maxOrderQty)
                            .map((preset) => (
                              <button
                                key={preset}
                                type="button"
                                className={`filter-pill ${clampedQty === preset ? "is-active" : ""}`}
                                onClick={() => setOrderQtyInput(String(preset))}
                              >
                                {preset} 张
                              </button>
                            ))}
                        </div>
                      </div>

                      <div className="field-group">
                        <label className="field-label" htmlFor="agent-ext-order">
                          <span>外部订单号（可选，防重复扣款）</span>
                          <button
                            type="button"
                            className="issue-inline-action"
                            onClick={() => setExternalOrderId(makeTempExternalOrderId())}
                          >
                            生成单号
                          </button>
                        </label>
                        <input
                          id="agent-ext-order"
                          type="text"
                          className="input mono"
                          placeholder="如闲鱼/淘宝/微信单号，留空自动生成"
                          value={externalOrderId}
                          onChange={(event) => setExternalOrderId(event.target.value)}
                        />
                      </div>

                      <div className="field-group">
                        <label className="field-label" htmlFor="agent-order-note">
                          <span>备注（可选）</span>
                        </label>
                        <input
                          id="agent-order-note"
                          type="text"
                          className="input"
                          placeholder="如买家昵称、链动小铺补货批次等"
                          value={orderNote}
                          onChange={(event) => setOrderNote(event.target.value)}
                        />
                      </div>

                      {profitCalc && (
                        <div className="agent-profit-calc stack-xs">
                          <div className="row-between">
                            <strong className="agent-profit-calc-title">利润试算器</strong>
                            <span className="field-hint">
                              拿货成本 ¥{profitCalc.unitCostYuan.toFixed(2)}/张
                            </span>
                          </div>
                          <div className="agent-profit-calc-inputs">
                            <label className="field-group" htmlFor="agent-calc-retail">
                              <span className="field-hint">预计零售价 (元)</span>
                              <input
                                id="agent-calc-retail"
                                type="number"
                                step="0.01"
                                min="0"
                                className="input"
                                value={calcRetailYuan}
                                onChange={(event) => setCalcRetailYuan(event.target.value)}
                              />
                            </label>
                            <label className="field-group" htmlFor="agent-calc-fee">
                              <span className="field-hint">平台费率 (%)</span>
                              <input
                                id="agent-calc-fee"
                                type="number"
                                step="0.1"
                                min="0"
                                max="50"
                                className="input"
                                value={calcFeeRatePct}
                                onChange={(event) => setCalcFeeRatePct(event.target.value)}
                              />
                            </label>
                          </div>
                          <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
                            {["0", "2", "3", "5"].map((rate) => (
                              <button
                                key={rate}
                                type="button"
                                className={`filter-pill ${calcFeeRatePct === rate ? "is-active" : ""}`}
                                onClick={() => setCalcFeeRatePct(rate)}
                              >
                                费率 {rate}%
                              </button>
                            ))}
                          </div>
                          {profitCalc.validRetail ? (
                            <div className="agent-profit-calc-summary">
                              <div className="row-between">
                                <span className="field-hint">
                                  预计单笔净利（扣费 ¥{profitCalc.feeYuan.toFixed(2)}）
                                </span>
                                <strong
                                  className={
                                    profitCalc.unitNetYuan >= 0
                                      ? "agent-delta-pos"
                                      : "agent-delta-neg"
                                  }
                                >
                                  {profitCalc.unitNetYuan >= 0 ? "+" : ""}¥
                                  {profitCalc.unitNetYuan.toFixed(2)}
                                </strong>
                              </div>
                              <div className="row-between field-hint">
                                <span>预估毛利率</span>
                                <strong
                                  className={
                                    profitCalc.marginPct >= 15
                                      ? "agent-delta-pos"
                                      : profitCalc.marginPct < 0
                                        ? "agent-delta-neg"
                                        : ""
                                  }
                                >
                                  {profitCalc.marginPct.toFixed(1)}%
                                </strong>
                              </div>
                              {clampedQty > 1 && (
                                <div className="row-between field-hint">
                                  <span>本单 {clampedQty} 张预计总净利</span>
                                  <strong
                                    className={
                                      profitCalc.batchNetYuan >= 0
                                        ? "agent-delta-pos"
                                        : "agent-delta-neg"
                                    }
                                  >
                                    {profitCalc.batchNetYuan >= 0 ? "+" : ""}¥
                                    {profitCalc.batchNetYuan.toFixed(2)}
                                  </strong>
                                </div>
                              )}
                            </div>
                          ) : (
                            <div className="field-hint">输入有效零售价后自动计算净利与毛利率</div>
                          )}
                        </div>
                      )}

                      <div
                        className={`agent-balance-preview ${
                          isBalanceInsufficient ? "is-negative" : ""
                        }`}
                      >
                        <div className="row-between">
                          <span>应付总额（{clampedQty} 张）</span>
                          <strong style={{ fontSize: 17 }}>{formatFen(totalOrderFen)}</strong>
                        </div>
                        <div className="row-between field-hint" style={{ marginTop: 4 }}>
                          <span>当前余额 → 下单后剩余</span>
                          <strong>
                            {formatFen(currentBalanceFen)} → {formatFen(remainingBalanceFen)}
                          </strong>
                        </div>
                      </div>

                      {isBalanceInsufficient && (
                        <div
                          className="issue-intel-warning"
                          role="alert"
                          style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}
                        >
                          <div className="row" style={{ gap: 8, flex: "1 1 200px" }}>
                            <CastoriceIcon name="alert" size={16} style={{ flex: "0 0 auto" }} />
                            <span>
                              可用余额不足，还差{" "}
                              <strong>{formatFen(Math.abs(remainingBalanceFen))}</strong>
                              。请先回到「工作台与钱包」按支付宝指引充值入账。
                            </span>
                          </div>
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            onClick={handleJumpToRechargeGuide}
                          >
                            去查看充值指引
                          </button>
                        </div>
                      )}

                      {selectedStockMeta && !selectedStockMeta.orderable && (
                        <div className="issue-intel-warning" role="alert">
                          <CastoriceIcon name="alert" size={16} />
                          <span>当前规格暂缺库存，请更换其他现货规格或稍后刷新。</span>
                        </div>
                      )}

                      {agent.status !== "active" && (
                        <div className="issue-intel-warning" role="alert">
                          <CastoriceIcon name="alert" size={16} />
                          <span>当前账户已冻结，暂不可下单提货，请联系渠道管理员。</span>
                        </div>
                      )}

                      <button
                        type="submit"
                        className={`btn btn-primary btn-lg btn-block ${
                          placingOrder ? "is-loading" : ""
                        }`}
                        disabled={
                          placingOrder ||
                          isBalanceInsufficient ||
                          !selectedStockMeta?.orderable ||
                          agent.status !== "active"
                        }
                      >
                        {placingOrder ? (
                          <>
                            <CastoriceIcon name="refresh" size={17} spin />
                            <span>正在扣款并生成卡密...</span>
                          </>
                        ) : (
                          <span>确认提货 · 实付 {formatFen(totalOrderFen)}</span>
                        )}
                      </button>

                      <p className="field-hint">
                        {agent.allow_self_refund_unused
                          ? "本账户已开启未用码退回：买家若取消订单，未使用的兑换码可随时在「订单与账单」一键退回钱包余额。"
                          : "提货后将直接生成专属自助提货码与完整买家话术。"}
                      </p>
                    </form>
                  )}
                </aside>
              </div>
            </div>
          )}

          {activeTab === "orders" && (
            <AgentOrdersSection
              token={token}
              agent={agent}
              catalog={catalog}
              initialView={ordersInitialView}
              initialViewVersion={ordersViewVersion}
              onUnauthorized={handleUnauthorized}
              onBalanceChanged={(nextBalanceFen) => {
                setMe((prev) =>
                  prev
                    ? {
                        ...prev,
                        agent: {
                          ...prev.agent,
                          balance_fen: nextBalanceFen,
                        },
                      }
                    : prev
                );
                void loadMe(token);
                void loadOverviewActivity(token);
              }}
            />
          )}

          {activeTab === "api" && (
            <AgentApiHubSection
              token={token}
              me={me}
              catalog={catalog}
              onUnauthorized={handleUnauthorized}
              onAgentUpdated={(updatedAgent, nextToken) => {
                if (nextToken) {
                  writeAgentToken(nextToken);
                  setToken(nextToken);
                }
                setMe((prev) => (prev ? { ...prev, agent: updatedAgent } : prev));
              }}
              onJumpToOrder={() => switchTab("order")}
            />
          )}
        </main>
      </div>
    </div>
  );
}
