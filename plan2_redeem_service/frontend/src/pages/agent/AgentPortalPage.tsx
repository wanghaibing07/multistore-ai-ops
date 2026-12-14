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
import { ToneBadge } from "../../components/StatusBadge";
import { useToast } from "../../components/ToastProvider";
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
  getSkuShortLabel,
} from "../../utils/format";
import { isImeComposing } from "../../utils/ime";
import { SKU_PROFILES } from "../../utils/skuProfiles";
import "../../styles/admin-glass.css";
import { AdminWallpaperBackdrop } from "../admin/AdminWallpaperBackdrop";
import { AgentApiHubSection } from "./AgentApiHubSection";
import { AgentOrdersSection, type OrdersSubView } from "./AgentOrdersSection";

type AgentTab = "overview" | "order" | "orders" | "api";
type DeliveryPreviewFormat = "speech" | "with_url" | "code_only" | "ldxp";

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
      writeAgentToken(loginRes.token);
      setToken(loginRes.token);
      const profile = await getAgentMe(loginRes.token);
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

  const availableCategories = useMemo(() => {
    const present = new Set(catalog.map((item) => getSkuCategory(item.sku_key)));
    return SKU_CATEGORY_ORDER.filter((cat) => present.has(cat.category));
  }, [catalog]);

  const filteredCatalog = useMemo(() => {
    const keyword = orderKeyword.trim().toLowerCase();
    return catalog.filter((item) => {
      if (orderCategory !== "all" && getSkuCategory(item.sku_key) !== orderCategory) {
        return false;
      }
      if (!keyword) return true;
      const title = (item.sku_title || item.title || getSkuShortLabel(item.sku_key)).toLowerCase();
      return title.includes(keyword) || item.sku_key.toLowerCase().includes(keyword);
    });
  }, [catalog, orderCategory, orderKeyword]);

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
          ? "命中相同外部单号幂等回放，已展示原订单发货信息"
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
        <AdminWallpaperBackdrop variant="login" />
        {checkingSession ? (
          <div className="login-shell">
            <div className="login-card card admin-login-panel stack">
              <div className="skeleton" style={{ height: 26, width: "55%" }} />
              <div className="skeleton" style={{ height: 18, width: "80%" }} />
              <div className="skeleton" style={{ height: 48, width: "100%" }} />
            </div>
          </div>
        ) : (
          <div className="login-shell">
            <div className="login-card stack">
              <div className="row-between">
                <Link to="/" className="btn btn-ghost btn-sm">
                  <CastoriceIcon name="arrow-left" size={17} />
                  <span>返回自助提货首页</span>
                </Link>
                <span className="agent-portal-identity-badge">Partner Portal</span>
              </div>

              <form
                className="card admin-login-panel stack"
                onSubmit={handleLoginSubmit}
                noValidate
              >
                <div className="admin-login-head">
                  <span className="admin-login-emblem agent-portal-emblem" aria-hidden="true">
                    <CastoriceIcon name="admin-wallet" size={38} />
                  </span>
                  <div>
                    <h1 className="card-title">小猫 AI 代理分销工作台</h1>
                    <p className="card-subtitle">
                      登录专属代理账号，自助秒提货、对账与配置自动发货 API
                    </p>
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
                    <button
                      type="button"
                      className="input-action-btn"
                      aria-label={showLoginPassword ? "隐藏密码" : "显示密码"}
                      title={showLoginPassword ? "隐藏密码" : "显示密码"}
                      onClick={() => setShowLoginPassword((prev) => !prev)}
                    >
                      <CastoriceIcon
                        name={showLoginPassword ? "admin-happy" : "chibi-peek"}
                        size={24}
                      />
                    </button>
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

                <p className="field-hint">
                  忘记密码或需要开通代理账户，请联系渠道管理员协助重置。关闭标签页将自动登出。
                </p>
              </form>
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
      <AdminWallpaperBackdrop variant="workspace" />
      <div className="admin-shell">
        <aside className="admin-rail" aria-label="代理工作台侧栏">
          <div className="admin-rail-top-mobile">
            <Link
              to="/agent/overview"
              className="admin-rail-brand"
              onClick={() => setActiveTab("overview")}
            >
              <span className="admin-rail-mark agent-portal-mark" aria-hidden="true">
                <CastoriceIcon name="admin-wallet" size={30} />
              </span>
              <div>
                <div className="admin-rail-title">小猫 AI 代理台</div>
                <div className="admin-rail-sub">
                  {agentName} · {getAgentTierLabel(agent.tier)}
                </div>
              </div>
            </Link>

            <div className="admin-mobile-actions">
              <span className="agent-mobile-balance">{formatFen(agent.balance_fen)}</span>
              <button
                type="button"
                className="rail-nav-btn"
                style={{ minHeight: 36, padding: "0 10px" }}
                aria-label="退出代理工作台"
                onClick={() => clearSession("已退出代理工作台")}
              >
                <CastoriceIcon name="admin-bye" size={20} />
              </button>
            </div>
          </div>

          <div className="agent-rail-wallet-pill">
            <div className="row-between">
              <span className="agent-rail-wallet-label">可用余额</span>
              <span className="agent-portal-identity-badge">{getAgentTierLabel(agent.tier)}</span>
            </div>
            <div className="agent-rail-wallet-amount">{formatFen(agent.balance_fen)}</div>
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
              <div className="row-between">
                <div>
                  <h1 className="admin-page-title">工作台与钱包</h1>
                  <p className="admin-page-sub">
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
              </div>

              <section className="card agent-portal-hero">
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
                  <div className="agent-hero-balance-value">{formatFen(agent.balance_fen)}</div>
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

                <div className="agent-hero-stats">
                  <div className="inset-panel stack-xs">
                    <span className="agent-kpi-label">累计充值</span>
                    <strong className="agent-kpi-value is-success">
                      {formatFen(agent.total_recharged_fen)}
                    </strong>
                    <span className="agent-kpi-sub">支付宝/人工入账总额</span>
                  </div>
                  <div className="inset-panel stack-xs">
                    <span className="agent-kpi-label">累计提货</span>
                    <strong className="agent-kpi-value">
                      {formatFen(agent.total_spent_fen)}
                    </strong>
                    <span className="agent-kpi-sub">
                      历史总单数 {agent.orders_count ?? recentOrders.length} 单
                    </span>
                  </div>
                  <div className="inset-panel stack-xs">
                    <span className="agent-kpi-label">今日消耗</span>
                    <strong className="agent-kpi-value is-highlight">
                      {formatFen(me.today_spent_fen)}
                    </strong>
                    <span className="agent-kpi-sub">今日提货 {me.today_orders_count} 单</span>
                  </div>
                  <div className="inset-panel stack-xs">
                    <span className="agent-kpi-label">开放商品</span>
                    <strong className="agent-kpi-value">{catalog.length} 款</strong>
                    <span className="agent-kpi-sub">
                      实时现货{" "}
                      {catalog.filter((item) => resolveCatalogStockMeta(item).orderable).length} 款
                    </span>
                  </div>
                </div>
              </section>

              <section ref={rechargeCardRef} className="card agent-recharge-card stack-sm">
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
                <section className="card stack-sm">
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

                <section className="card stack-sm">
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
              <div className="row-between">
                <div>
                  <h1 className="admin-page-title">手动提货台</h1>
                  <p className="admin-page-sub">
                    按代理专属拿货价实时秒出兑换码与成品发货话术，支持链动小铺直粘格式与 TXT 批量导出
                  </p>
                </div>
                <div className="row">
                  <span className="agent-balance-pill">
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
              </div>

              {orderResult && (
                <section
                  ref={deliveryResultRef}
                  className="card agent-delivery-result stack-sm"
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
                        <ToneBadge tone="warning" label="幂等回放 · 未重复扣款" />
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

                  <div className="agent-subtabs" role="tablist" aria-label="交付格式预览切换">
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
                        className={`filter-pill ${deliveryPreviewTab === key ? "is-active" : ""}`}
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
                <section className="card stack-sm">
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
                        {cat.shortLabel}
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
                  ) : (
                    <div className="agent-catalog-grid">
                      {filteredCatalog.map((item) => {
                        const stockMeta = resolveCatalogStockMeta(item);
                        const isSelected = selectedSku === item.sku_key;
                        const title =
                          item.sku_title || item.title || getSkuShortLabel(item.sku_key);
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
                              <div className="agent-catalog-title">{title}</div>
                              <ToneBadge tone={stockMeta.tone} label={stockMeta.label} />
                            </div>
                            <div className="agent-catalog-badges">
                              <span className="agent-mini-chip">{getDeliveryModeLabel(item)}</span>
                              <code className="agent-catalog-code mono">{item.sku_key}</code>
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

                <aside className="card agent-checkout-card stack-sm">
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
                        <div className="row-between">
                          <strong>
                            {selectedCatalogItem.sku_title ||
                              selectedCatalogItem.title ||
                              getSkuShortLabel(selectedCatalogItem.sku_key)}
                          </strong>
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
                          <span>外部订单号（可选，幂等防重）</span>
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
                          ? "本账户已开启未用码退回：买家若取消订单，未核销的兑换码可随时在「订单与账单」一键退回钱包余额。"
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
