import {
  Suspense,
  lazy,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import {
  ArrowLeft,
  ClipboardList,
  Copy,
  ExternalLink,
  LayoutDashboard,
  LogOut,
  Search,
  Settings,
  TicketPlus,
  Users,
  Workflow,
  type LucideIcon,
} from "lucide-react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import {
  ApiError,
  getAdminOverview,
  refreshAdminUpstream,
} from "../../api/adminClient";
import { WorkspaceSurfaceToggle, useWorkspaceSurfaceMode } from "../../components/BuyerWallpaper";
import { CastoriceIcon } from "../../components/CastoriceIcon";
import { GlassTooltip } from "../../components/GlassTooltip";
import { useToast } from "../../components/ToastProvider";
import type {
  AdminOrderStatusFilter,
  AdminOverviewResponse,
} from "../../types/api";
import { ADMIN_WORKSPACE_NAME } from "../../utils/brand";
import { useDocumentFavicon } from "../../utils/favicon";
import { copyToClipboard } from "../../utils/format";
import "../../styles/admin-glass.css";
import "../../styles/admin-ui-primitives.css";
import { AdminCommandPalette } from "./AdminCommandPalette";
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
  useDocumentFavicon("castorice");
  const { isVivid } = useWorkspaceSurfaceMode();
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
        setCommandOpen((prev) => !prev);
      } else if (event.key === "Escape" && commandOpen) {
        event.preventDefault();
        setCommandOpen(false);
      }
    };
    window.addEventListener("keydown", onGlobalKeyDown);
    return () => window.removeEventListener("keydown", onGlobalKeyDown);
  }, [isAuthenticated, commandOpen]);

  const openCommandPalette = useCallback(() => {
    setCommandOpen(true);
  }, []);

  if (!isAuthenticated || !token || !overview) {
    return (
      <div className="admin-glass-stage" data-surface-mode={isVivid ? "vivid" : "clean"}>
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
    icon: LucideIcon;
    count?: number;
    tone?: "danger" | "warn";
  }> = [
    { id: "overview", label: "总览", icon: LayoutDashboard },
    { id: "issue", label: "发兑换码", icon: TicketPlus },
    {
      id: "orders",
      label: "订单监控",
      icon: ClipboardList,
      count: manualAttentionCount,
      tone: "danger",
    },
    {
      id: "automation",
      label: "渠道自动化",
      icon: Workflow,
      count: automationAlertCount > 0 ? automationAlertCount : undefined,
      tone: "warn",
    },
    { id: "agents", label: "代理分销", icon: Users },
    {
      id: "settings",
      label: "系统配置",
      icon: Settings,
      count: settingsIssueCount > 0 ? settingsIssueCount : undefined,
      tone: "warn",
    },
  ];

  const agentPortalUrl =
    typeof window !== "undefined" ? `${window.location.origin}/agent` : "/agent";

  const handleCopyAgentPortalUrl = async () => {
    const ok = await copyToClipboard(agentPortalUrl);
    if (ok) {
      pushToast(`已复制代理端登录链接：${agentPortalUrl}`, "success");
    } else {
      pushToast("复制失败，请手动复制 /agent 地址", "error");
    }
  };

  return (
    <div className="admin-glass-stage" data-surface-mode={isVivid ? "vivid" : "clean"}>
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
              <CastoriceIcon name="admin-brand" size={30} />
            </span>
            <div className="admin-rail-brand-copy">
              <div className="admin-rail-title">运营工作台</div>
              <GlassTooltip content={ADMIN_WORKSPACE_NAME} placement="right">
                <div className="admin-rail-sub">全品类自助提货</div>
              </GlassTooltip>
            </div>
          </Link>

          <div className="admin-mobile-actions">
            <button
              type="button"
              className="admin-mobile-icon-btn"
              aria-label="快捷搜索与跳转"
              onClick={openCommandPalette}
            >
              <Search size={16} />
            </button>
            <WorkspaceSurfaceToggle surface="light" variant="compact" />
            <a
              href="/agent"
              target="_blank"
              rel="noopener noreferrer"
              className="admin-mobile-icon-btn"
              aria-label="打开代理端入口"
              title="代理端入口 (/agent)"
            >
              <ExternalLink size={16} />
            </a>
            <Link
              to="/"
              className="admin-mobile-icon-btn"
              aria-label="返回买家提货页"
              title="返回买家提货页"
            >
              <ArrowLeft size={16} />
            </Link>
            <button
              type="button"
              className="admin-mobile-icon-btn is-danger"
              aria-label="退出后台登录"
              title="退出登录"
              onClick={() => clearSession("已退出商家后台")}
            >
              <LogOut size={16} />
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
            <Search size={14} strokeWidth={2.2} />
            <span>快速搜索</span>
          </span>
          <kbd className="admin-cmd-kbd">⌘K</kbd>
        </button>

        <nav className="admin-rail-nav" aria-label="商家后台导航">
          {navItems.map((navItem) => {
            const isActive = activeTab === navItem.id;
            const NavIcon = navItem.icon;
            return (
              <button
                key={navItem.id}
                type="button"
                className={`rail-nav-btn ${isActive ? "is-active" : ""}`}
                aria-current={isActive ? "page" : undefined}
                onClick={() => switchTab(navItem.id)}
              >
                <span className="rail-nav-left">
                  <NavIcon size={16} strokeWidth={isActive ? 2.2 : 1.9} className="rail-nav-icon" />
                  <span>{navItem.label}</span>
                </span>
                {navItem.count !== undefined && navItem.count > 0 && (
                  <span
                    className={`rail-count tabular ${navItem.tone === "warn" ? "rail-count--warn" : ""}`}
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
            <WorkspaceSurfaceToggle surface="light" variant="segmented" />
          </div>
          <div className="admin-rail-portal-row">
            <GlassTooltip content="在新窗口打开独立代理工作台 (/agent)" placement="right">
              <a
                href="/agent"
                target="_blank"
                rel="noopener noreferrer"
                className="rail-nav-btn admin-rail-portal-link"
              >
                <span className="rail-nav-left">
                  <ExternalLink size={15} strokeWidth={1.9} className="rail-nav-icon" />
                  <span>代理端入口</span>
                </span>
              </a>
            </GlassTooltip>
            <GlassTooltip content="一键复制代理端登录链接" placement="top">
              <button
                type="button"
                className="rail-nav-btn admin-rail-portal-copy"
                aria-label="一键复制代理端登录链接"
                onClick={handleCopyAgentPortalUrl}
              >
                <Copy size={14} strokeWidth={2} />
              </button>
            </GlassTooltip>
          </div>
          <Link to="/" className="rail-nav-btn">
            <span className="rail-nav-left">
              <ArrowLeft size={15} strokeWidth={1.9} className="rail-nav-icon" />
              <span>返回买家页</span>
            </span>
          </Link>
          <button
            type="button"
            className="rail-nav-btn rail-nav-btn--logout"
            onClick={() => clearSession("已退出商家后台")}
          >
            <span className="rail-nav-left">
              <LogOut size={15} strokeWidth={1.9} className="rail-nav-icon" />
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

      <AdminCommandPalette
        open={commandOpen}
        overview={overview}
        activeTab={activeTab}
        counts={{
          manualAttention: manualAttentionCount,
          automationAlert: automationAlertCount,
          settingsIssue: settingsIssueCount,
        }}
        onClose={() => setCommandOpen(false)}
        onSwitchTab={switchTab}
        onJumpToOrders={handleJumpToOrders}
        onSelectCode={(targetCode) => setSelectedCode(targetCode)}
      />
      </div>
    </div>
  );
}
