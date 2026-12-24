import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { PublicCodeResponse } from "../types/api";
import { CastoriceWaitingStage } from "./CastoriceWaitingStage";

const waitingRecord: PublicCodeResponse = {
  code: "U20E-T3ST-8888",
  sku_key: "ultra_exclusive_admin",
  sku_title: "独享管理员测试套餐",
  product_type: "account",
  fulfillment_flow: "exclusive_admin",
  delivery_format: "store_email",
  channel: "16688",
  status: "waiting_fulfillment",
  buyer_email_masked: "b***@example.invalid",
  delivery: null,
  warranty: null,
  fulfillment: {
    eta_text: null,
    submitted_at: "2026-01-01T10:00:00Z",
    completed_at: null,
    last_polled_at: null,
    elapsed_minutes: 10,
  },
  buyer_notice: null,
  support_hint: "测试提示",
  created_at: "2026-01-01T09:30:00Z",
  updated_at: "2026-01-01T10:00:00Z",
};

describe("exclusive buyer waiting card", () => {
  it.each([
    ["submitted", "已提交，等待店铺接受邀请"],
    ["accepted", "店铺已接受申请，等待加入"],
    ["processing", "正在安排加入家庭组"],
  ] as const)("renders facts only in the %s stage", (progressStage, expectedText) => {
    const record = {
      ...waitingRecord,
      fulfillment: { ...waitingRecord.fulfillment, progress_stage: progressStage },
    };
    const html = renderToStaticMarkup(<CastoriceWaitingStage record={record} />);
    expect(html).toContain(expectedText);
    expect(html).toContain("chibi-wait.png");
    expect(html).not.toMatch(/极速|优先通道|核验通过/);
  });

  it("keeps white-label waiting card free of brand stickers", () => {
    const record = {
      ...waitingRecord,
      fulfillment: { ...waitingRecord.fulfillment, progress_stage: "submitted" as const },
    };
    const html = renderToStaticMarkup(<CastoriceWaitingStage record={record} isWhiteLabel />);
    expect(html).toContain("已提交，等待店铺接受邀请");
    expect(html).not.toContain("/assets/stickers/");
  });
});
