import type { PublicCodeResponse, PublicProgressStage } from "../types/api";
import { formatElapsedMinutes, isExclusiveUltraSku } from "../utils/format";
import { CastoriceIcon } from "./CastoriceIcon";
import "../styles/waiting-stage.css";

export const EXCLUSIVE_WAIT_MAX_MINUTES = 36 * 60;

function parseFallbackElapsedMinutes(isoText: string | null | undefined): number | null {
  const raw = (isoText || "").trim();
  if (!raw) return null;
  const parsedMs = Date.parse(raw);
  if (Number.isNaN(parsedMs)) return null;
  return Math.max(0, Math.floor((Date.now() - parsedMs) / 60_000));
}

function resolveBaseWarrantyElapsedMinutes(record: PublicCodeResponse): number {
  if (
    typeof record.fulfillment.warranty_elapsed_minutes === "number" &&
    Number.isFinite(record.fulfillment.warranty_elapsed_minutes)
  ) {
    return Math.max(0, Math.floor(record.fulfillment.warranty_elapsed_minutes));
  }
  const fallback = parseFallbackElapsedMinutes(
    record.fulfillment.warranty_submitted_at ?? record.warranty?.submitted_at
  );
  return fallback ?? 0;
}

export function isExclusiveAwaitingActivation(
  record: PublicCodeResponse
): boolean {
  if (!isExclusiveUltraSku(record.sku_key)) return false;
  if (record.status !== "completed") return false;
  const warrantyStatus = record.warranty?.status;
  if (warrantyStatus !== "submitted" && warrantyStatus !== "registered_upstream") {
    return false;
  }
  if (record.fulfillment.exclusive_activated_at) return false;
  const elapsedMinutes = resolveBaseWarrantyElapsedMinutes(record);
  return elapsedMinutes < EXCLUSIVE_WAIT_MAX_MINUTES;
}

const stageText: Record<PublicProgressStage, string> = {
  queued: "已提交，等待店铺接受邀请",
  submitted: "已提交，等待店铺接受邀请",
  dispatched: "店铺正在处理邀请",
  accepted: "店铺已接受申请，等待加入",
  processing: "正在安排加入家庭组",
  completed: "正在同步开通结果",
  action_required: "请按提示核对账号",
  manual_review: "客服正在核对申请",
};

export function CastoriceWaitingStage({
  record,
  isWhiteLabel = false,
}: {
  record: PublicCodeResponse;
  isWhiteLabel?: boolean;
}) {
  const progress = record.fulfillment;
  const hint = progress.progress_hint?.trim();
  const waiting = record.status === "waiting_fulfillment";
  const stage = progress.progress_stage ?? "queued";
  const title = !waiting ? "正在提交申请" : stageText[stage];
  const needsAction = stage === "action_required" || stage === "manual_review";
  const isOverdue = (progress.elapsed_minutes ?? 0) >= 1440;
  const statusCaption = needsAction
    ? "等待进一步核对"
    : waiting
    ? "进度自动同步中"
    : "正在提交处理";
  return (
    <div
      className={`family-wait${needsAction ? " family-wait--attention" : ""}${
        isOverdue ? " family-wait--overdue" : ""
      }`}
      role="status"
    >
      <div className="family-wait__header">
        <div className="family-wait__header-copy">
          <div className="family-wait__eyebrow">
            <span
              className={`family-wait__pulse${needsAction ? " is-warn" : ""}`}
              aria-hidden="true"
            />
            <span>{statusCaption}</span>
          </div>
          <h2>{title}</h2>
        </div>
        {!isWhiteLabel ? (
          <span className="family-wait__chibi-wrap" aria-hidden="true">
            <CastoriceIcon name="chibi-wait" size={46} className="family-wait__chibi" />
          </span>
        ) : null}
      </div>
      {hint && hint !== title && hint !== progress.progress_label ? (
        <p className="family-wait__hint">{hint}</p>
      ) : null}
      {!needsAction ? (
        <p className="family-wait__reassure">
          请保留邀请，等店铺加入。可以关闭本页，无需重复提交。
        </p>
      ) : null}
      <div className="family-wait__meta">
        <p className="family-wait__eta">
          {isOverdue
            ? "已等待超过 24 小时，请带上兑换码联系购买渠道客服。"
            : progress.eta_text || "开通时间以本页更新为准。"}
        </p>
        {progress.elapsed_minutes != null ? (
          <p className="family-wait__elapsed">
            已等待 {formatElapsedMinutes(progress.elapsed_minutes)}
          </p>
        ) : null}
      </div>
    </div>
  );
}
