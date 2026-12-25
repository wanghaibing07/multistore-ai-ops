import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { AdminOverviewResponse } from "../types/api";
import {
  APPLE_TOUCH_ICON_CASTORICE_URL,
  FAVICON_AGENT_URL,
  FAVICON_CASTORICE_URL,
  FAVICON_WHITELABEL_URL,
  setDocumentFavicon,
} from "../utils/favicon";
import { ALL_SKU_OPTIONS } from "../utils/format";
import {
  AGENT_WHITELABEL_NAME,
  SELF_BRAND_NAME,
  SELF_BRAND_SHORT,
  resolveBuyerBrand,
} from "../utils/brand";
import { AdminCommandPalette, isLikelyVoucherCode } from "../pages/admin/AdminCommandPalette";
import {
  WALLPAPER_VIDEO_URL,
  WallpaperMotionToggle,
  WorkspaceSurfaceToggle,
} from "./BuyerWallpaper";
import {
  DATE_PRESETS,
  DateRangePicker,
  formatIsoDate,
  getRangeDayCount,
  parseIsoDate,
  resolveDatePreset,
} from "./DateRangePicker";
import { GlassTooltip } from "./GlassTooltip";
import { RollingNumber, RollingNumberGroup, formatRollingFallback } from "./RollingNumber";
import { ToastProvider, useToast } from "./ToastProvider";

const fixtureOverview: AdminOverviewResponse = {
  public_base_url: "https://example.com",
  canboso: {
    balance_usd: 128.5,
    low_balance_threshold_usd: 30,
    is_low_balance: false,
    checked_at: "2026-12-24T08:00:00Z",
    error: null,
  },
  counts: {
    total: 42,
    unused: 12,
    in_stock: 8,
    dispatched_unused: 4,
    waiting_fulfillment: 5,
    delivered_pending_warranty: 2,
    pending_warranty_ack: 1,
    completed: 20,
    needs_manual_review: 2,
    revoked: 0,
    manual_attention: 5,
    overdue_24h: 1,
  },
  skus: [
    {
      sku_key: ALL_SKU_OPTIONS[0].value,
      title: "Google Ultra 家庭组",
      product_type: "slot",
      canboso_product_id: "prod-1",
      goods_no: "16688-001",
      max_cost_usd: 15,
      current_price_usd: 12.5,
      available: 0,
      is_available: false,
      price_exceeded: false,
      unused_codes_taobao: 2,
      unused_codes_16688: 2,
      in_stock_codes_taobao: 2,
      in_stock_codes_16688: 2,
      in_stock_codes_ldxp: 0,
      in_stock_codes_agent: 0,
    },
  ],
};

describe("ToastProvider", () => {
  it("在 SSR 环境下正常渲染子节点并提供 useToast 上下文", () => {
    function Probe() {
      const { pushToast } = useToast();
      return <span data-ready={typeof pushToast === "function" ? "yes" : "no"}>toast-ok</span>;
    }

    const html = renderToStaticMarkup(
      <ToastProvider>
        <Probe />
      </ToastProvider>
    );
    expect(html).toContain('data-ready="yes"');
    expect(html).toContain("toast-ok");
  });
});

describe("RollingNumber", () => {
  it("支持格式化回退、前后缀与非数字兜底", () => {
    expect(
      formatRollingFallback(
        1234.5,
        { minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: false },
        "en-US",
        "$",
        " USD"
      )
    ).toBe("$1234.50 USD");

    const html = renderToStaticMarkup(
      <RollingNumberGroup>
        <RollingNumber
          value={128.5}
          prefix="$"
          format={{ minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: false }}
        />
        <RollingNumber value={null} fallback="—" />
        <RollingNumber value={Number.NaN} fallback="N/A" />
      </RollingNumberGroup>
    );
    expect(html).toContain("$128.50");
    expect(html).toContain("—");
    expect(html).toContain("N/A");
  });
});

describe("GlassTooltip", () => {
  it("启用态按钮保持零包裹克隆，禁用态自动包一层聚焦容器，空内容直通", () => {
    const enabledHtml = renderToStaticMarkup(
      <GlassTooltip content="导出当前筛选">
        <button type="button" className="btn-probe" aria-pressed="false">
          <span>导出</span>
        </button>
      </GlassTooltip>
    );
    expect(enabledHtml).not.toContain("glass-tooltip-disabled-wrap");
    expect(enabledHtml).toMatch(/^<button[^>]*class="btn-probe"[^>]*aria-pressed="false"/);

    const disabledHtml = renderToStaticMarkup(
      <GlassTooltip content="请先保存配置后再发送">
        <button type="button" disabled>
          发送
        </button>
      </GlassTooltip>
    );
    expect(disabledHtml).toContain("glass-tooltip-disabled-wrap");
    expect(disabledHtml).toContain("disabled");

    const emptyHtml = renderToStaticMarkup(
      <GlassTooltip content={null}>
        <span className="raw-child">纯文本</span>
      </GlassTooltip>
    );
    expect(emptyHtml).toBe('<span class="raw-child">纯文本</span>');
  });
});

describe("DateRangePicker", () => {
  it("正确解析/格式化日期、计算预设范围和天数并渲染触发按钮", () => {
    const parsed = parseIsoDate("2026-12-24");
    expect(parsed).toBeInstanceOf(Date);
    expect(formatIsoDate(parsed)).toBe("2026-12-24");
    expect(parseIsoDate("2026-02-30")).toBeUndefined();
    expect(parseIsoDate("bad-date")).toBeUndefined();

    const anchor = new Date(2026, 11, 24);
    expect(resolveDatePreset("today", anchor)).toEqual({
      start: "2026-12-24",
      end: "2026-12-24",
    });
    expect(resolveDatePreset("last_7", anchor)).toEqual({
      start: "2026-12-18",
      end: "2026-12-24",
    });
    expect(resolveDatePreset("this_month", anchor)).toEqual({
      start: "2026-12-01",
      end: "2026-12-24",
    });
    expect(resolveDatePreset("last_month", anchor)).toEqual({
      start: "2026-11-01",
      end: "2026-11-30",
    });
    expect(DATE_PRESETS.length).toBe(5);

    expect(getRangeDayCount("2026-12-20", "2026-12-24")).toBe(5);
    expect(getRangeDayCount("2026-12-24", "2026-12-24")).toBe(1);
    expect(getRangeDayCount("2026-12-25", "2026-12-24")).toBeNull();
    expect(getRangeDayCount("", "")).toBeNull();

    const html = renderToStaticMarkup(
      <DateRangePicker
        startDate="2026-12-20"
        endDate="2026-12-24"
        onChange={() => {}}
      />
    );
    expect(html).toContain("2026-12-20 → 2026-12-24");
    expect(html).toContain("5天");
    expect(html).toContain('aria-label="清空日期范围"');
  });
});

describe("AdminCommandPalette", () => {
  it("准确识别兑换码并在开启/关闭态下正确渲染", () => {
    expect(isLikelyVoucherCode("ULT-2026ABCD")).toBe(true);
    expect(isLikelyVoucherCode("abc_123456")).toBe(true);
    expect(isLikelyVoucherCode("buyer@gmail.com")).toBe(false);
    expect(isLikelyVoucherCode("short")).toBe(false);
    expect(isLikelyVoucherCode("订单 筛选")).toBe(false);

    const closedHtml = renderToStaticMarkup(
      <AdminCommandPalette
        open={false}
        overview={fixtureOverview}
        activeTab="overview"
        counts={{ manualAttention: 5, automationAlert: 1, settingsIssue: 1 }}
        onClose={() => {}}
        onSwitchTab={() => {}}
        onJumpToOrders={() => {}}
        onSelectCode={() => {}}
      />
    );
    expect(closedHtml).toBe("");

    const openHtml = renderToStaticMarkup(
      <AdminCommandPalette
        open={true}
        overview={fixtureOverview}
        activeTab="overview"
        counts={{ manualAttention: 5, automationAlert: 1, settingsIssue: 1 }}
        onClose={() => {}}
        onSwitchTab={() => {}}
        onJumpToOrders={() => {}}
        onSelectCode={() => {}}
      />
    );
    expect(openHtml).toContain("porcelain-cmd-dialog");
    expect(openHtml).toContain("经营概览");
    expect(openHtml).toContain("异常商品规格");
    expect(openHtml).toContain("上游无货");
  });
});

describe("Document Favicon & Wallpaper Controls", () => {
  it("按品牌边界切换瑕蝶、白标和代理端标签页图标与 theme-color", () => {
    const prevDocument = globalThis.document;
    const linkAttrs = new Map<string, string>();
    const themeAttrs = new Map<string, string>();
    let touchRemoved = false;
    const mockLink = {
      id: "app-favicon",
      rel: "icon",
      type: "",
      href: "",
      getAttribute: (k: string) => (k === "href" ? mockLink.href : linkAttrs.get(k) ?? null),
      setAttribute: (k: string, v: string) => linkAttrs.set(k, v),
      removeAttribute: (k: string) => linkAttrs.delete(k),
    };
    const mockTouchLink = {
      id: "app-apple-touch-icon",
      rel: "apple-touch-icon",
      href: APPLE_TOUCH_ICON_CASTORICE_URL,
      setAttribute: (_k: string, _v: string) => {},
      remove: () => {
        touchRemoved = true;
      },
    };
    const mockMeta = {
      setAttribute: (k: string, v: string) => themeAttrs.set(k, v),
    };
    Object.defineProperty(globalThis, "document", {
      configurable: true,
      value: {
        getElementById: (id: string) => {
          if (id === "app-favicon") return mockLink;
          if (id === "app-apple-touch-icon") return touchRemoved ? null : mockTouchLink;
          return null;
        },
        querySelector: (selector: string) =>
          selector.includes("theme-color") ? mockMeta : null,
      },
    });

    try {
      setDocumentFavicon("castorice");
      expect(mockLink.type).toBe("image/png");
      expect(mockLink.href).toBe(FAVICON_CASTORICE_URL);
      expect(linkAttrs.get("sizes")).toBe("64x64");
      expect(touchRemoved).toBe(false);
      expect(themeAttrs.get("content")).toBe("#F4EEF9");

      setDocumentFavicon("whitelabel");
      expect(mockLink.type).toBe("image/svg+xml");
      expect(mockLink.href).toBe(FAVICON_WHITELABEL_URL);
      expect(linkAttrs.has("sizes")).toBe(false);
      expect(touchRemoved).toBe(true);
      expect(themeAttrs.get("content")).toBe("#F6F7F8");

      setDocumentFavicon("agent");
      expect(mockLink.type).toBe("image/svg+xml");
      expect(mockLink.href).toBe(FAVICON_AGENT_URL);
      expect(linkAttrs.has("sizes")).toBe(false);
      expect(themeAttrs.get("content")).toBe("#F5F7FA");
    } finally {
      Object.defineProperty(globalThis, "document", {
        configurable: true,
        value: prevDocument,
      });
    }
  });

  it("自营品牌名与壁纸资源统一使用瑕蝶且保持代理白标隔离", () => {
    expect(SELF_BRAND_NAME).toBe("瑕蝶 AI 自助提货");
    expect(SELF_BRAND_SHORT).toBe("瑕蝶 AI");
    expect(WALLPAPER_VIDEO_URL).toBe("/media/%E7%91%95%E8%9D%B6.mp4");
    expect(resolveBuyerBrand("taobao").brandName).toBe("瑕蝶 AI 自助提货");
    expect(resolveBuyerBrand("ldxp").shortName).toBe("瑕蝶 AI");
    expect(resolveBuyerBrand("agent").brandName).toBe(AGENT_WHITELABEL_NAME);
    expect(resolveBuyerBrand("agent").allowSelfWechat).toBe(false);
  });

  it("商家后台壁纸切换默认启用晨光动态壁纸并支持三档与紧凑态渲染", () => {
    const segmentedHtml = renderToStaticMarkup(
      <WorkspaceSurfaceToggle surface="light" variant="segmented" />
    );
    expect(segmentedHtml).toContain("surface-segmented");
    expect(segmentedHtml).toContain("动态");
    expect(segmentedHtml).toContain("静态");
    expect(segmentedHtml).toContain("纯白");
    expect(segmentedHtml).toContain('aria-pressed="true"');

    const compactHtml = renderToStaticMarkup(
      <WorkspaceSurfaceToggle surface="light" variant="compact" />
    );
    expect(compactHtml).toContain("动态壁纸");
    expect(compactHtml).toContain("is-dynamic");

    const inlineHtml = renderToStaticMarkup(<WallpaperMotionToggle variant="inline" />);
    expect(inlineHtml).toContain("wallpaper-inline-btn");
  });
});
