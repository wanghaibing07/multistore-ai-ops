import { Suspense, lazy, useEffect, useState } from "react";
import { Route, Routes, useLocation } from "react-router-dom";
import { CastoriceIcon } from "./components/CastoriceIcon";
import { HomePage } from "./pages/HomePage";
import { AGENT_WHITELABEL_NAME } from "./utils/brand";

const ButterflyBurstFX = lazy(() =>
  import("./components/ButterflyBurstFX").then((mod) => ({
    default: mod.ButterflyBurstFX,
  }))
);

const RedeemPage = lazy(() =>
  import("./pages/RedeemPage").then((mod) => ({
    default: mod.RedeemPage,
  }))
);

const AdminPage = lazy(() =>
  import("./pages/admin/AdminPage").then((mod) => ({ default: mod.AdminPage }))
);

const AgentPortalPage = lazy(() =>
  import("./pages/agent/AgentPortalPage").then((mod) => ({
    default: mod.AgentPortalPage,
  }))
);

function DeferredButterflyBurst() {
  const [mounted, setMounted] = useState(false);
  useEffect(() => {
    let cancelled = false;
    const activate = () => {
      if (!cancelled) setMounted(true);
    };
    const idleWindow = window as Window & {
      requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => number;
      cancelIdleCallback?: (id: number) => void;
    };
    if (typeof idleWindow.requestIdleCallback === "function") {
      const id = idleWindow.requestIdleCallback(activate, { timeout: 1200 });
      return () => {
        cancelled = true;
        idleWindow.cancelIdleCallback?.(id);
      };
    }
    const timer = window.setTimeout(activate, 450);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, []);

  if (!mounted) return null;
  return (
    <Suspense fallback={null}>
      <ButterflyBurstFX />
    </Suspense>
  );
}

function PorcelainRouteFallback({ label }: { label: string }) {
  return (
    <div className="admin-loading-shell porcelain-route-fallback" role="status" aria-live="polite">
      <div className="porcelain-fallback-card">
        <div className="porcelain-fallback-row">
          <CastoriceIcon name="refresh" size={18} spin />
          <span>{label}</span>
        </div>
        <div className="porcelain-skeleton-line porcelain-skeleton-line--wide" aria-hidden="true" />
        <div className="porcelain-skeleton-line porcelain-skeleton-line--mid" aria-hidden="true" />
      </div>
    </div>
  );
}

function NotFoundPage() {
  useEffect(() => {
    document.title = AGENT_WHITELABEL_NAME;
  }, []);

  return (
    <div className="buyer-page">
      <div className="buyer-container">
        <header className="buyer-topbar">
          <div className="brand-lockup">
            <span className="brand-mark" aria-hidden="true">
              <CastoriceIcon name="shield" size={24} />
            </span>
            <span>{AGENT_WHITELABEL_NAME}</span>
          </div>
        </header>

        <main className="card stack redeem-card-morph">
          <div className="row">
            <CastoriceIcon name="alert" size={24} />
            <h1 className="card-title">找不到这个页面</h1>
          </div>
          <p className="card-subtitle">
            提货链接可能不完整或输入有误，请核对原始提货链接后重新打开，或联系购买渠道客服确认。
          </p>
        </main>
      </div>
    </div>
  );
}

export function App() {
  const location = useLocation();
  const showBrandBurst =
    location.pathname === "/" ||
    location.pathname === "/admin" ||
    location.pathname.startsWith("/admin/");

  return (
    <div className="app-shell">
      {showBrandBurst ? <DeferredButterflyBurst /> : null}
      <Routes>
        <Route path="/" element={<HomePage />} />
        <Route
          path="/r/:code"
          element={
            <Suspense fallback={<PorcelainRouteFallback label="正在加载提货进度..." />}>
              <RedeemPage />
            </Suspense>
          }
        />
        <Route
          path="/admin"
          element={
            <Suspense fallback={<PorcelainRouteFallback label="正在加载管理后台..." />}>
              <AdminPage />
            </Suspense>
          }
        />
        <Route
          path="/admin/*"
          element={
            <Suspense fallback={<PorcelainRouteFallback label="正在加载管理后台..." />}>
              <AdminPage />
            </Suspense>
          }
        />
        <Route
          path="/agent"
          element={
            <Suspense fallback={<PorcelainRouteFallback label="正在加载代理分销工作台..." />}>
              <AgentPortalPage />
            </Suspense>
          }
        />
        <Route
          path="/agent/*"
          element={
            <Suspense fallback={<PorcelainRouteFallback label="正在加载代理分销工作台..." />}>
              <AgentPortalPage />
            </Suspense>
          }
        />
        <Route path="*" element={<NotFoundPage />} />
      </Routes>
    </div>
  );
}
