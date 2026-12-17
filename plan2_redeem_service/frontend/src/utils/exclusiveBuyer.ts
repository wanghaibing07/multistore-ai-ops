import { normalizeEmailInput } from "./validation";

export const EXCLUSIVE_QUEUE_ACCEPTED_MESSAGE =
  "管理员邮箱已提交，正在排队安排进组，无需重复提交。";

export const EXCLUSIVE_PROGRESS_REFRESH_FAILURE =
  "这次没查到最新进度，页面仍显示上次查到的结果。无需重复提交，稍后可再查。";

// An invite confirmation is only valid for the specific sender and recipient
// the buyer reviewed, never for a new email on the same redemption page.
export function getExclusiveInviteKey(adminEmail: string, storeEmail: string | null): string | null {
  const admin = normalizeEmailInput(adminEmail);
  const store = normalizeEmailInput(storeEmail ?? "");
  return admin && store && admin !== store ? JSON.stringify([admin, store]) : null;
}
