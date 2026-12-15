import {
  Suspense,
  lazy,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import {
  ApiError,
  getAdminOverview,
  refreshAdminUpstream,
} from "../../api/adminClient";
import { WallpaperMotionToggle } from "../../components/BuyerWallpaper";
import { CastoriceIcon, type CastoriceIconName } from "../../components/CastoriceIcon";
import { useToast } from "../../components/ToastProvider";
import type {
  AdminOrderStatusFilter,
  AdminOverviewResponse,
  AdminQuickFilter,
} from "../../types/api";
import { ADMIN_WORKSPACE_NAME } from "../../utils/brand";
import { copyToClipboard, getSkuShortLabel } from "../../utils/format";
import { isImeComposing } from "../../utils/ime";
import "../../styles/admin-glass.css";
import { AdminLoginPage } from "./AdminLoginPage";
import type { AdminOrdersJumpTarget } from "./AdminOverviewPage";
import { AdminWallpaperBackdrop } from "./AdminWallpaperBackdrop";

const AdminOverviewPage = lazy(() =>
  import("./AdminOverviewPage").then((m) => ({ default: m.AdminOverviewPage }))
);
const AdminIssuePage = lazy(() =>
  import("./AdminIssuePage").then((m) => ({ default: m.AdminIssuePage }))
);
const AdminOrdersPage = lazy(() =>
  import("./AdminOrdersPage").then((m) => ({ default: m.AdminOrdersPage }))
);
const AdminAutomationPage = lazy(() =>
  import("./AdminAutomationPage").then((m) => ({ default: m.AdminAutomationPage }))
);
const AdminAgentsPage = lazy(() =>
  import("./AdminAgentsPage").then((m) => ({ default: m.AdminAgentsPage }))
);
const AdminSettingsPage = lazy(() =>
  import("./AdminSettingsPage").then((m) => ({ default: m.AdminSettingsPage }))
);
const AdminOrderDrawer = lazy(() =>
  import("./AdminOrderDrawer").then((m) => ({ default: m.AdminOrderDrawer }))
);

function AdminSubpageFallback() {
  return (
    <div className="admin-subpage-fallback" role="status" aria-live="polite">
      <div className="skeleton" style={{ height: 28, width: "36%" }} />
      <div className="skeleton" style={{ height: 18, width: "62%" }} />
      <div className="skeleton" style={{ height: 140, width: "100%" }} />
      <div className="skeleton" style={{ height: 220, width: "100%" }} />
    </div>
  );
}

const ADMIN_TOKEN_STORAGE_KEY = "plan2_admin_token";
const OVERVIEW_POLL_INTERVAL_MS = 60_000;

interface CommandPaletteItem {
  id: string;
  group: string;
  label: string;
  hint?: string;
  icon: CastoriceIconName;
  action: () => void;
}

type AdminTab = "overview" | "issue" | "orders" | "automation" | "agents" | "settings";

const TAB_PATHS: Record<AdminTab, string> = {
  overview: "/admin",
  issue: "/admin/issue",
  orders: "/admin/orders",
  automation: "/admin/automation",
  agents: "/admin/agents",
  settings: "/admin/settings",
};

function resolveTabFromPath(pathname: string): AdminTab {
  const normalized = pathname.replace(/\/+$/, "").toLowerCase();
  if (normalized === "/admin/issue" || normalized.startsWith("/admin/issue/")) {
    return "issue";
  }
  if (
    normalized === "/admin/orders" ||
    normalized.startsWith("/admin/orders/") ||
    normalized === "/admin/codes" ||
    normalized.startsWith("/admin/codes/")
  ) {
    return "orders";
  }
  if (normalized === "/admin/automation" || normalized.startsWith("/admin/automation/")) {
    return "automation";
  }
  if (normalized === "/admin/agents" || normalized.startsWith("/admin/agents/")) {
    return "agents";
  }
  if (normalized === "/admin/settings" || normalized.startsWith("/admin/settings/")) {
    return "settings";
  }
  return "overview";
}

export function AdminPage() {
  const { pushToast } = useToast();
  const location = useLocation();
  const navigate = useNavigate();
  const [token, setToken] = useState<string | null>(() => {
    try {
      return sessionStorage.getItem(ADMIN_TOKEN_STORAGE_KEY);
    } catch {
      return null;
    }
  });
  const [overview, setOverview] = useState<AdminOverviewResponse | null>(null);
  const [checkingSession, setCheckingSession] = useState<boolean>(() => Boolean(token));
  const [activeTab, setActiveTab] = useState<AdminTab>(() =>
    resolveTabFromPath(location.pathname)
  );
  const [selectedCode, setSelectedCode] = useState<string | null>(null);
  const [ordersRefreshKey, setOrdersRefreshKey] = useState(0);
  const [visibleOrderCodes, setVisibleOrderCodes] = useState<string[]>([]);
  const [commandOpen, setCommandOpen] = useState(false);
  const [commandQuery, setCommandQuery] = useState("");
  const [commandActiveIdx, setCommandActiveIdx] = useState(0);
  const commandInputRef = useRef<HTMLInputElement | null>(null);
  const lastOrdersSearchRef = useRef<string>("");
  const lastOverviewFetchRef = useRef<number>(Date.now());

  useEffect(() => {
    const tab = resolveTabFromPath(location.pathname);
    setActiveTab(tab);
    if (tab === "orders") {
      lastOrdersSearchRef.current = location.search;
    }
  }, [location.pathname, location.search]);

  const switchTab = useCallback(
    (nextTab: AdminTab) => {
      setActiveTab(nextTab);
      const targetPath = TAB_PATHS[nextTab];
      const preservedSearch = nextTab === "orders" ? lastOrdersSearchRef.current : "";
      const targetUrl = `${targetPath}${preservedSearch}`;
      if (`${location.pathname}${location.search}` !== targetUrl) {
        navigate(targetUrl);
      }
    },
    [location.pathname, location.search, navigate]
  );

  const handleJumpToOrders = useCallback(
    (target?: AdminOrdersJumpTarget | AdminOrderStatusFilter | "") => {
      const params = new URLSearchParams();
      if (typeof target === "string") {
        if (target) params.set("status", target);
      } else if (target) {
        if (target.status) params.set("status", target.status);
        if (target.quick_filter) params.set("quick_filter", target.quick_filter);
        if (target.sku_key) params.set("sku_key", target.sku_key);
        if (target.error_code) params.set("error_code", target.error_code);
        if (target.q) params.set("q", target.q);
      }
      const qs = params.toString();
      const search = qs ? `?${qs}` : "";
      lastOrdersSearchRef.current = search;
      setActiveTab("orders");
      navigate(`/admin/orders${search}`);
    },
    [navigate]
  );

  const clearSession = useCallback(
    (reason?: string) => {
      try {
        sessionStorage.removeItem(ADMIN_TOKEN_STORAGE_KEY);
      } catch {
        // ignore storage errors
      }
      setToken(null);
      setOverview(null);
      setSelectedCode(null);
      if (reason) {
        pushToast(reason, "error");
      }
    },
    [pushToast]
  );

  const handleUnauthorized = useCallback(() => {
    clearSession("登录已过期，请重新输入管理口令");
  }, [clearSession]);

  const fetchOverview = useCallback(
    async (activeToken: string, silent = false) => {
      try {
        const data = await getAdminOverview(activeToken);
        setOverview(data);
        lastOverviewFetchRef.current = Date.now();
      } catch (caught) {
        if (caught instanceof ApiError && caught.status === 401) {
          handleUnauthorized();
          return;
        }
        if (!silent) {
          pushToast(
            caught instanceof ApiError ? caught.message : "刷新后台数据失败",
            "error"
          );
        }
      }
    },
    [handleUnauthorized, pushToast]
  );

  useEffect(() => {
    if (!token || overview) {
      setCheckingSession(false);
      return;
    }
    let cancelled = false;
    setCheckingSession(true);
    getAdminOverview(token)
      .then((data) => {
        if (!cancelled) {
          setOverview(data);
        }
      })
      .catch((caught) => {
        if (cancelled) return;
        if (caught instanceof ApiError && caught.status === 401) {
          handleUnauthorized();
        } else {
          clearSession("连不上后台服务，请重新登录");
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
  }, [token, overview, handleUnauthorized, clearSession]);

  const handleAuthenticated = (nextToken: string, initialOverview: AdminOverviewResponse) => {
    try {
      sessionStorage.setItem(ADMIN_TOKEN_STORAGE_KEY, nextToken);
    } catch {
      // ignore storage errors
    }
    setToken(nextToken);
    setOverview(initialOverview);
    setCheckingSession(false);
    pushToast("已登录商家后台", "success");
  };

  const handleRefreshUpstream = async () => {
    if (!token) return;
    try {
      const refreshed = await refreshAdminUpstream(token);
      setOverview(refreshed);
      const recoveredCount = refreshed.low_balance_recovery?.recovered_codes?.length ?? 0;
      if (recoveredCount > 0) {
        setOrdersRefreshKey((prev) => prev + 1);
        pushToast(
          `已刷新上游余额，并自动恢复 ${recoveredCount} 个余额不足兑换码为待提货`,
          "success"
        );
      } else {
        pushToast("已刷新上游余额和实时进价", "success");
      }
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        handleUnauthorized();
        return;
      }
      pushToast(
        caught instanceof ApiError ? caught.message : "刷新上游进价失败",
        "error"
      );
    }
  };

  const handleDataMutated = () => {
    setOrdersRefreshKey((prev) => prev + 1);
    if (token) {
      void fetchOverview(token);
    }
  };

  const isAuthenticated = Boolean(!checkingSession && token && overview);

  useEffect(() => {
    if (!isAuthenticated || !token) return;
    const pollIfVisible = () => {
      if (typeof document !== "undefined" && document.hidden) return;
      void fetchOverview(token, true);
    };
    const timer = window.setInterval(pollIfVisible, OVERVIEW_POLL_INTERVAL_MS);
    const onVisibilityChange = () => {
      if (!document.hidden && Date.now() - lastOverviewFetchRef.current >= OVERVIEW_POLL_INTERVAL_MS) {
        void fetchOverview(token, true);
      }
    };
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [isAuthenticated, token, fetchOverview]);

  useEffect(() => {
    if (!isAuthenticated) return;
    const onGlobalKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setCommandOpen((prev) => {
          const next = !prev;
          if (next) {
            setCommandQuery("");
            setCommandActiveIdx(0);
          }
          return next;
        });
      } else if (event.key === "Escape" && commandOpen) {
        event.preventDefault();
        setCommandOpen(false);
      }
    };
    window.addEventListener("keydown", onGlobalKeyDown);
    return () => window.removeEventListener("keydown", onGlobalKeyDown);
  }, [isAuthenticated, commandOpen]);

  useEffect(() => {
    if (commandOpen) {
      document.body.dataset.commandPaletteOpen = "1";
      window.setTimeout(() => commandInputRef.current?.focus(), 20);
    } else {
      delete document.body.dataset.commandPaletteOpen;
    }
    return () => {
      delete document.body.dataset.commandPaletteOpen;
    };
  }, [commandOpen]);

  const openCommandPalette = useCallback(() => {
    setCommandQuery("");
    setCommandActiveIdx(0);
    setCommandOpen(true);
  }, []);

  const commandItems = useMemo<CommandPaletteItem[]>(() => {
    if (!overview) return [];
    const rawQuery = commandQuery.trim();
    const q = rawQuery.toLowerCase();
    const items: CommandPaletteItem[] = [];

    if (rawQuery) {
      const normalizedCode = rawQuery.toUpperCase();
      if (!rawQuery.includes("@") && /^[A-Z0-9_-]{6,64}$/.test(normalizedCode)) {
        items.push({
          id: `open-code-${normalizedCode}`,
          group: "直达订单",
          label: `打开兑换码抽屉：${normalizedCode}`,
          hint: "直接查看详情与履约操作",
          icon: "voucher",
          action: () => {
            setCommandOpen(false);
            setSelectedCode(normalizedCode);
          },
        });
      }
      items.push({
        id: `search-orders-${rawQuery}`,
        group: "直达订单",
        label: `在订单列表搜索「${rawQuery}」`,
        hint: "按兑换码 / 买家邮箱 / 外部订单号检索",
        icon: "search",
        action: () => {
          setCommandOpen(false);
          handleJumpToOrders({ q: rawQuery });
        },
      });
    }

    const pageEntries: Array<{ id: AdminTab; label: string; hint: string; icon: CastoriceIconName; keywords: string }> = [
      { id: "overview", label: "总览驾驶舱", hint: "经营脉搏、紧急队列与库存总览", icon: "admin-overview", keywords: "overview zonglan 仪表盘 余额" },
      { id: "orders", label: "订单监控", hint: "筛选、批量处理与抽屉审核", icon: "admin-ledger", keywords: "orders codes dingdan 兑换码" },
      { id: "issue", label: "发兑换码", hint: "单发与批量制码", icon: "admin-craft", keywords: "issue batch fama 发码 制码" },
      { id: "automation", label: "渠道自动化", hint: "16688 与阿奇索自动补货监控", icon: "admin-wallet", keywords: "automation agiso 16688 自动补货" },
      { id: "agents", label: "代理分销", hint: "代理商、钱包流水与拿货价", icon: "admin-happy", keywords: "agents daili 分销 渠道" },
      { id: "settings", label: "系统配置与价格", hint: "Canboso 梯队路由、上游巡检与 SKU 上限", icon: "admin-settings", keywords: "settings canboso dot 价格 换绑" },
    ];

    for (const entry of pageEntries) {
      if (!q || entry.label.toLowerCase().includes(q) || entry.hint.toLowerCase().includes(q) || entry.keywords.includes(q)) {
        items.push({
          id: `page-${entry.id}`,
          group: "工作台页面",
          label: entry.label,
          hint: entry.hint,
          icon: entry.icon,
          action: () => {
            setCommandOpen(false);
            switchTab(entry.id);
          },
        });
      }
    }

    const quickEntries: Array<{ key: AdminQuickFilter; label: string; hint: string }> = [
      { key: "overdue_24h", label: "筛选：超 24 小时未完成订单", hint: "优先排查长时间排队订单" },
      { key: "dot_timeout", label: "筛选：Dot 邮件超时订单", hint: "可一键切换 Canboso 极速直连" },
      { key: "stuck_purchasing", label: "筛选：下单卡死订单", hint: "状态停留在 purchasing" },
      { key: "buyer_action", label: "筛选：等待买家处理订单", hint: "需买家关付款资料或发邀请" },
      { key: "needs_review", label: "筛选：需人工复核订单", hint: "异常停单或超价熔断" },
      { key: "exclusive_vip", label: "筛选：独享整组订单", hint: "ultra_exclusive_admin 专线" },
    ];
    for (const entry of quickEntries) {
      if (!q || entry.label.toLowerCase().includes(q) || entry.hint.toLowerCase().includes(q) || entry.key.includes(q)) {
        items.push({
          id: `qf-${entry.key}`,
          group: "快捷异常筛选",
          label: entry.label,
          hint: entry.hint,
          icon: "zap",
          action: () => {
            setCommandOpen(false);
            handleJumpToOrders({ quick_filter: entry.key });
          },
        });
      }
    }

    const matchedSkus = overview.skus
      .filter((sku) => {
        if (!q) return !sku.is_available || sku.price_exceeded;
        return (
          sku.sku_key.toLowerCase().includes(q) ||
          sku.title.toLowerCase().includes(q) ||
          getSkuShortLabel(sku.sku_key).toLowerCase().includes(q) ||
          (sku.goods_no || "").toLowerCase().includes(q)
        );
      })
      .slice(0, 8);

    for (const sku of matchedSkus) {
      items.push({
        id: `sku-${sku.sku_key}`,
        group: q ? "匹配商品规格" : "异常商品规格",
        label: `${getSkuShortLabel(sku.sku_key)}（${sku.sku_key}）`,
        hint: sku.price_exceeded
          ? "超价停单 · 点此看相关订单"
          : !sku.is_available
          ? "上游无货 · 点此看相关订单"
          : "按此规格筛选订单",
        icon: "admin-ledger",
        action: () => {
          setCommandOpen(false);
          handleJumpToOrders({ sku_key: sku.sku_key });
        },
      });
    }

    return items.slice(0, 18);
  }, [commandQuery, overview, handleJumpToOrders, switchTab]);

  useEffect(() => {
    if (commandActiveIdx >= commandItems.length) {
      setCommandActiveIdx(0);
    }
  }, [commandItems.length, commandActiveIdx]);

  if (!isAuthenticated || !token || !overview) {
    return (
      <div className="admin-glass-stage">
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
          <AdminLoginPage embeddedBackdrop onAuthenticated={handleAuthenticated} />
        )}
      </div>
    );
  }

  const manualAttentionCount =
    overview.counts.manual_attention ??
    overview.counts.needs_manual_review +
      overview.counts.delivered_pending_warranty +
      (overview.counts.pending_warranty_ack ?? 0);
  const automationAlertCount =
    (overview.counts.overdue_24h ?? 0) + (overview.sla_metrics?.dot_timeout_count ?? 0);
  const settingsIssueCount =
    overview.upstream_health_summary?.broken_skus ??
    overview.skus.filter((sku) => !sku.is_available || sku.price_exceeded).length;

  const navItems: Array<{
    id: AdminTab;
    label: string;
    icon: CastoriceIconName;
    count?: number;
    tone?: "danger" | "warn";
  }> = [
    { id: "overview", label: "总览", icon: "admin-overview" },
    { id: "issue", label: "发兑换码", icon: "admin-craft" },
    {
      id: "orders",
      label: "订单监控",
      icon: "admin-ledger",
      count: manualAttentionCount,
      tone: "danger",
    },
    {
      id: "automation",
      label: "渠道自动化",
      icon: "admin-wallet",
      count: automationAlertCount > 0 ? automationAlertCount : undefined,
      tone: "warn",
    },
    { id: "agents", label: "代理分销", icon: "admin-happy" },
    {
      id: "settings",
      label: "系统配置",
      icon: "admin-settings",
      count: settingsIssueCount > 0 ? settingsIssueCount : undefined,
      tone: "warn",
    },
  ];

  const agentPortalUrl =
    typeof window !== "undefined" ? `${window.location.origin}/agent` : "/agent";

  const handleCopyAgentPortalUrl = async () => {
    const ok = await copyToClipboard(agentPortalUrl);
    if (ok) {
      pushToast(`已复制代理门户链接：${agentPortalUrl}`, "success");
    } else {
      pushToast("复制失败，请手动复制 /agent 地址", "error");
    }
  };

  return (
    <div className="admin-glass-stage">
      <AdminWallpaperBackdrop variant="workspace" />
      <div className="admin-shell">
      <aside className="admin-rail" aria-label="商家后台侧栏">
        <div className="admin-rail-top-mobile">
          <Link
            to="/admin"
            className="admin-rail-brand"
            onClick={() => setActiveTab("overview")}
          >
            <span className="admin-rail-mark" aria-hidden="true">
              <CastoriceIcon name="admin-brand" size={32} />
            </span>
            <div>
              <div className="admin-rail-title">运营工作台</div>
              <div className="admin-rail-sub" title={ADMIN_WORKSPACE_NAME}>全品类自助提货</div>
            </div>
          </Link>

          <div className="admin-mobile-actions">
            <button
              type="button"
              className="rail-nav-btn"
              style={{ minHeight: 40, padding: "0 10px" }}
              aria-label="打开全局搜索命令面板"
              onClick={openCommandPalette}
            >
              <CastoriceIcon name="search" size={18} />
            </button>
            <button
              type="button"
              className="rail-nav-btn"
              style={{ minHeight: 36, padding: "0 10px" }}
              aria-label="退出后台登录"
              onClick={() => clearSession("已退出商家后台")}
            >
              <CastoriceIcon name="admin-bye" size={20} />
            </button>
          </div>
        </div>

        <button
          type="button"
          className="admin-cmd-trigger"
          onClick={openCommandPalette}
          aria-label="全局搜索页面、兑换码、邮箱或 SKU（Ctrl+K）"
        >
          <span className="admin-cmd-trigger-left">
            <CastoriceIcon name="search" size={15} />
            <span>快速搜索…</span>
          </span>
          <kbd className="admin-cmd-kbd">Ctrl K</kbd>
        </button>

        <nav className="admin-rail-nav" aria-label="商家后台导航">
          {navItems.map((navItem) => {
            const isActive = activeTab === navItem.id;
            return (
              <button
                key={navItem.id}
                type="button"
                className={`rail-nav-btn ${isActive ? "is-active" : ""}`}
                aria-current={isActive ? "page" : undefined}
                onClick={() => switchTab(navItem.id)}
              >
                <span className="rail-nav-left">
                  <CastoriceIcon name={navItem.icon} size={22} />
                  <span>{navItem.label}</span>
                </span>
                {navItem.count !== undefined && navItem.count > 0 && (
                  <span
                    className={`rail-count ${navItem.tone === "warn" ? "rail-count--warn" : ""}`}
                    aria-label={`待关注 ${navItem.count} 项`}
                  >
                    {navItem.count}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        <div className="admin-rail-footer">
          <div className="admin-rail-motion-row">
            <WallpaperMotionToggle surface="light" />
          </div>
          <div className="admin-rail-portal-row">
            <a
              href="/agent"
              target="_blank"
              rel="noopener noreferrer"
              className="rail-nav-btn admin-rail-portal-link"
              title="在新窗口打开独立代理工作台 (/agent)"
            >
              <span className="rail-nav-left">
                <CastoriceIcon name="external" size={17} />
                <span>代理端入口</span>
              </span>
            </a>
            <button
              type="button"
              className="rail-nav-btn admin-rail-portal-copy"
              title="一键复制代理端登录链接"
              aria-label="一键复制代理端登录链接"
              onClick={handleCopyAgentPortalUrl}
            >
              <CastoriceIcon name="paste" size={16} />
            </button>
          </div>
          <Link to="/" className="rail-nav-btn">
            <span className="rail-nav-left">
              <CastoriceIcon name="arrow-left" size={18} />
              <span>返回买家页</span>
            </span>
          </Link>
          <button
            type="button"
            className="rail-nav-btn"
            onClick={() => clearSession("已退出商家后台")}
          >
            <span className="rail-nav-left">
              <CastoriceIcon name="admin-bye" size={20} />
              <span>退出登录</span>
            </span>
          </button>
        </div>
      </aside>

      <main className="admin-workspace">
        <Suspense fallback={<AdminSubpageFallback />}>
          {activeTab === "overview" && (
            <AdminOverviewPage
              token={token}
              overview={overview}
              onRefreshUpstream={handleRefreshUpstream}
              onJumpToOrders={handleJumpToOrders}
              onJumpToSettings={() => switchTab("settings")}
              onSelectCode={(targetCode) => setSelectedCode(targetCode)}
              onUnauthorized={handleUnauthorized}
              onMutated={handleDataMutated}
            />
          )}

          {activeTab === "issue" && (
            <AdminIssuePage
              token={token}
              overview={overview}
              onUnauthorized={handleUnauthorized}
              onIssued={handleDataMutated}
              onOpenCode={(issuedCode) => setSelectedCode(issuedCode)}
            />
          )}

          {activeTab === "orders" && (
            <AdminOrdersPage
              token={token}
              counts={overview.counts}
              refreshKey={ordersRefreshKey}
              onUnauthorized={handleUnauthorized}
              onSelectCode={(targetCode) => setSelectedCode(targetCode)}
              onMutated={handleDataMutated}
              onVisibleCodesChange={setVisibleOrderCodes}
            />
          )}

          {activeTab === "automation" && (
            <AdminAutomationPage
              token={token}
              onUnauthorized={handleUnauthorized}
              onMutated={handleDataMutated}
              onSelectCode={(targetCode) => setSelectedCode(targetCode)}
            />
          )}

          {activeTab === "agents" && (
            <AdminAgentsPage
              token={token}
              onUnauthorized={handleUnauthorized}
              onMutated={handleDataMutated}
              onOpenCode={(targetCode) => setSelectedCode(targetCode)}
            />
          )}

          {activeTab === "settings" && (
            <AdminSettingsPage
              token={token}
              overview={overview}
              onUnauthorized={handleUnauthorized}
              onUpdated={async () => {
                await fetchOverview(token);
              }}
            />
          )}
        </Suspense>
      </main>

      {selectedCode ? (
        <Suspense fallback={null}>
          <AdminOrderDrawer
            token={token}
            code={selectedCode}
            orderCodes={visibleOrderCodes}
            onSelectCode={(nextCode) => setSelectedCode(nextCode)}
            onClose={() => setSelectedCode(null)}
            onUnauthorized={handleUnauthorized}
            onMutated={handleDataMutated}
          />
        </Suspense>
      ) : null}

      {commandOpen ? (
        <div
          className="admin-cmd-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="全局命令与订单搜索"
          onClick={() => setCommandOpen(false)}
        >
          <div
            className="admin-cmd-dialog"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="admin-cmd-input-row">
              <CastoriceIcon name="search" size={18} />
              <input
                ref={commandInputRef}
                type="text"
                className="admin-cmd-input"
                placeholder="输入兑换码直达、买家邮箱、SKU 名称或跳转页面…"
                value={commandQuery}
                onChange={(event) => {
                  setCommandQuery(event.target.value);
                  setCommandActiveIdx(0);
                }}
                onKeyDown={(event) => {
                  if (isImeComposing(event)) {
                    return;
                  }
                  if (event.key === "ArrowDown") {
                    event.preventDefault();
                    setCommandActiveIdx((prev) =>
                      commandItems.length > 0 ? (prev + 1) % commandItems.length : 0
                    );
                  } else if (event.key === "ArrowUp") {
                    event.preventDefault();
                    setCommandActiveIdx((prev) =>
                      commandItems.length > 0
                        ? (prev - 1 + commandItems.length) % commandItems.length
                        : 0
                    );
                  } else if (event.key === "Enter" && commandItems[commandActiveIdx]) {
                    if (event.nativeEvent.isComposing || event.keyCode === 229) {
                      return;
                    }
                    event.preventDefault();
                    commandItems[commandActiveIdx].action();
                  } else if (event.key === "Escape") {
                    event.preventDefault();
                    setCommandOpen(false);
                  }
                }}
              />
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => setCommandOpen(false)}
                aria-label="关闭命令面板"
              >
                Esc
              </button>
            </div>

            <div className="admin-cmd-list" role="listbox">
              {commandItems.length === 0 ? (
                <div className="admin-cmd-empty">没有匹配项，直接按回车可去订单页搜索。</div>
              ) : (
                commandItems.map((item, idx) => (
                  <button
                    key={item.id}
                    type="button"
                    role="option"
                    aria-selected={idx === commandActiveIdx}
                    className={`admin-cmd-item ${idx === commandActiveIdx ? "is-active" : ""}`}
                    onMouseEnter={() => setCommandActiveIdx(idx)}
                    onClick={item.action}
                  >
                    <span className="admin-cmd-item-main">
                      <CastoriceIcon name={item.icon} size={17} />
                      <span className="admin-cmd-item-text">
                        <span className="admin-cmd-item-label">{item.label}</span>
                        {item.hint ? <span className="admin-cmd-item-hint">{item.hint}</span> : null}
                      </span>
                    </span>
                    <span className="admin-cmd-group-tag">{item.group}</span>
                  </button>
                ))
              )}
            </div>

            <div className="admin-cmd-footer">
              <span>↑↓ 切换 · Enter 执行 · Esc 关闭</span>
              <span>支持兑换码直达抽屉</span>
            </div>
          </div>
        </div>
      ) : null}
      </div>
    </div>
  );
}
