import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import type { AdminOverviewResponse, AdminSkuStatus } from "../../types/api";
import { ALL_SKU_OPTIONS } from "../../utils/format";
import { AdminIssuePage } from "./AdminIssuePage";
import { AdminOrdersPage } from "./AdminOrdersPage";
import { AdminOverviewPage } from "./AdminOverviewPage";

const sku = {
  sku_key: ALL_SKU_OPTIONS[0].value,
  title: "测试商品",
  product_type: "account",
  canboso_product_id: "fixture",
  goods_no: null,
  current_price_usd: 6,
  max_cost_usd: 8,
  available: 5,
  is_available: true,
  price_exceeded: false,
  unused_codes_taobao: 19,
  unused_codes_16688: 11,
  in_stock_codes_taobao: 0,
  in_stock_codes_16688: 0,
  in_stock_codes_ldxp: 0,
  in_stock_codes_agent: 0,
  dispatched_unused_codes_taobao: 19,
  dispatched_unused_codes_16688: 11,
  dispatched_unused_codes_ldxp: 0,
  dispatched_unused_codes_agent: 0,
} satisfies AdminSkuStatus;

function issuePage(override: Partial<AdminSkuStatus> = {}) {
  const overview = { skus: [{ ...sku, ...override }] } as AdminOverviewResponse;
  return renderToStaticMarkup(
    <MemoryRouter>
      <AdminIssuePage token="fixture" overview={overview} onUnauthorized={() => {}} onIssued={() => {}} onOpenCode={() => {}} />
    </MemoryRouter>
  );
}

describe("商家发码页的库存口径", () => {
  it("单笔和批量各自提供家庭组选择，按钮不会提交表单", () => {
    const html = issuePage();
    expect(html.match(/aria-label="家庭组规格"/g)).toHaveLength(2);
    for (const option of ALL_SKU_OPTIONS.filter(({ value }) => value.startsWith("ultra_"))) {
      const buttons = html.match(/<button type="button"[^>]*aria-pressed="(true|false)"[^>]*>[^<]+<\/button>/g);
      expect(buttons?.filter((button) => button.includes(option.shortLabel + "</button>"))).toHaveLength(2);
    }
    expect(html).toContain("生成后直推 16688 库存");
  });

  it("有已发出待提货码时，未发出的实际库存仍显示 0", () => {
    const html = issuePage();
    expect(html).toContain("本地在库未发");
    expect(html).toMatch(/本地在库未发<\/span><strong>0 码<\/strong>/);
    expect(html).toMatch(/已发出待提货<\/span><strong>30 码<\/strong>/);
  });

  it("部分库存字段缺失时，不将未核销总数冒充库存", () => {
    const html = issuePage({ in_stock_codes_agent: undefined });
    expect(html).toMatch(/本地在库未发<\/span><strong>待核实<\/strong>/);
    expect(html).toMatch(/已发出待提货<\/span><strong>30 码<\/strong>/);
  });

  it("上游未返回数量时，不显示库存充足", () => {
    const html = issuePage({ available: null });
    expect(html).toContain("数量未返回");
    expect(html).not.toContain("充足");
  });
});

describe("商家订单和概览", () => {
  it("普通整组与 VIP 快筛独立，筛选后不显示全店数量", () => {
    const html = renderToStaticMarkup(
      <MemoryRouter initialEntries={["/admin/orders?sku_key=ultra_exclusive_admin&status=waiting_fulfillment"]}>
        <AdminOrdersPage token="fixture" refreshKey={0} onUnauthorized={() => {}} onSelectCode={() => {}}
          counts={{ waiting_fulfillment: 92 } as AdminOverviewResponse["counts"]} />
      </MemoryRouter>
    );
    expect(html).toMatch(/aria-pressed="true"[^>]*>独享整组<\/button>/);
    expect(html).toMatch(/aria-pressed="false"[^>]*>\s*<span>整组 VIP 专线/);
    expect(html).not.toContain("filter-pill-count");
  });

  it("缺少本地在库数据时，不用未核销数量代替，零库存保持可见", () => {
    const overview: AdminOverviewResponse = {
      public_base_url: "",
      canboso: { balance_usd: null, low_balance_threshold_usd: 0, is_low_balance: false, checked_at: null, error: null },
      counts: {
        total: 0, unused: 0, in_stock: 0, dispatched_unused: 0, waiting_fulfillment: 0,
        delivered_pending_warranty: 0, pending_warranty_ack: 0, manual_attention: 0,
        completed: 0, needs_manual_review: 0, revoked: 0, overdue_24h: 0,
      },
      skus: [
        { ...sku, available: null, in_stock_codes_taobao: undefined },
        { ...sku, sku_key: "ultra_exclusive_admin", available: 0 },
      ],
    };
    const html = renderToStaticMarkup(
      <AdminOverviewPage token="fixture" overview={overview} onRefreshUpstream={async () => {}}
        onJumpToOrders={() => {}} onJumpToSettings={() => {}} onSelectCode={() => {}}
        onUnauthorized={() => {}} onMutated={() => {}} />
    );
    expect(html).toContain("上游无货");
    expect(html).toContain("余量待核实");
    expect(html).toContain("待核实 / 0 / 0 / 0");
    expect(html).not.toContain("19 / 0 / 0 / 0");
  });
});
