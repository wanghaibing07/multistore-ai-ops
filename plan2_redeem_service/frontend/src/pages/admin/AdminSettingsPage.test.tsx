import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  LdxpUltraSummary,
  mergeSkuDraftsOnRefresh,
  parseMaxCostDraft,
} from "./AdminSettingsPage";

it("shows supplier stock separately from the shop, preserving zero and unknown", () => {
  const product = { product_id: "sample", item_code: "demo", price_usd: 34.19 };
  const empty = renderToStaticMarkup(
    <LdxpUltraSummary listing={{ ...product, available: 0, status: "out_of_stock" }} />
  );
  expect(empty).toContain("上游库存 0");
  expect(empty).toContain("上游单价 $34.19");
  expect(empty).toContain("https://wzyp.cn/item/demo");
  expect(empty).toContain("店铺可售库存需在链动确认");
  const missing = renderToStaticMarkup(
    <LdxpUltraSummary listing={{ ...product, price_usd: null, available: null, status: "missing" }} />
  );
  expect(missing).toContain("目录中未找到");
  expect(missing).toContain("上游库存 未知");
  expect(missing).toContain("上游单价 未知");
});

describe("parseMaxCostDraft", () => {
  it("rejects empty or whitespace-only maxCost instead of coercing to zero", () => {
    expect(parseMaxCostDraft("")).toEqual({ ok: false, reason: "empty" });
    expect(parseMaxCostDraft("   \t ")).toEqual({ ok: false, reason: "empty" });
  });

  it("rejects negative or non-numeric maxCost values", () => {
    expect(parseMaxCostDraft("-1")).toEqual({ ok: false, reason: "invalid" });
    expect(parseMaxCostDraft("abc")).toEqual({ ok: false, reason: "invalid" });
    expect(parseMaxCostDraft("Infinity")).toEqual({ ok: false, reason: "invalid" });
  });

  it("accepts zero and positive decimal numbers", () => {
    expect(parseMaxCostDraft("0")).toEqual({ ok: true, value: 0 });
    expect(parseMaxCostDraft(" 12.50 ")).toEqual({ ok: true, value: 12.5 });
  });
});

describe("mergeSkuDraftsOnRefresh", () => {
  it("adopts server values for justSaved and untouched SKUs while preserving dirty sibling drafts", () => {
    const prevServer = {
      sku_a: { maxCost: "10", goodsNo: "G-1" },
      sku_b: { maxCost: "20", goodsNo: "G-2" },
      sku_c: { maxCost: "30", goodsNo: "G-3" },
    };
    const current = {
      sku_a: { maxCost: "12", goodsNo: "G-1-NEW" },
      sku_b: { maxCost: "25", goodsNo: "G-2-UNSAVED" },
      sku_c: { maxCost: "30", goodsNo: "G-3" },
    };
    const nextServer = {
      sku_a: { maxCost: "12", goodsNo: "G-1-NEW" },
      sku_b: { maxCost: "20", goodsNo: "G-2" },
      sku_c: { maxCost: "32", goodsNo: "G-3-REMOTE" },
    };
    const merged = mergeSkuDraftsOnRefresh(current, prevServer, nextServer, new Set(["sku_a"]));
    expect(merged).toEqual({
      sku_a: { maxCost: "12", goodsNo: "G-1-NEW" },
      sku_b: { maxCost: "25", goodsNo: "G-2-UNSAVED" },
      sku_c: { maxCost: "32", goodsNo: "G-3-REMOTE" },
    });
  });
});
