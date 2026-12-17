import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import type { AdminOverviewResponse, AdminSkuStatus } from "../../types/api";
import { ALL_SKU_OPTIONS } from "../../utils/format";
import { AdminIssuePage } from "./AdminIssuePage";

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
