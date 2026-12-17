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
    ["submitted", "等待核对家庭组邀请与付款资料"],
    ["accepted", "申请已受理"],
    ["processing", "正在安排开通"],
  ] as const)("renders facts only in the %s stage", (progressStage, expectedText) => {
    const record = {
      ...waitingRecord,
      fulfillment: { ...waitingRecord.fulfillment, progress_stage: progressStage },
    };
    const html = renderToStaticMarkup(<CastoriceWaitingStage record={record} />);
    expect(html).toContain(expectedText);
    expect(html).not.toMatch(/极速|优先通道|核验通过/);
  });
});
