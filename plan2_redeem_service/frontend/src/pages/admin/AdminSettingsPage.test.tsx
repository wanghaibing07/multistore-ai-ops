import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { LdxpUltraSummary } from "./AdminSettingsPage";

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
