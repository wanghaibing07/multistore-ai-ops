import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ApiError,
  getAdminRetentionCandidates,
  sendAdminRetentionReminder,
} from "../../api/client";
import { CastoriceIcon } from "../../components/CastoriceIcon";
import { CopyButton } from "../../components/CopyButton";
import { ToneBadge } from "../../components/StatusBadge";
import { useToast } from "../../components/ToastProvider";
import type {
  AdminExclusiveRenewalItem,
  AdminRetentionCandidatesResponse,
  AdminSharedUpgradeTargetItem,
  RetentionReminderKind,
} from "../../types/api";
import { formatDateTime, getChannelLabel } from "../../utils/format";

interface AdminRetentionPageProps {
  token: string;
  onUnauthorized: () => void;
  onMutated: () => void;
  onSelectCode: (code: string) => void;
}

type RetentionSubTab = "renewal" | "upgrade";

interface PendingReminderAction {
  code: string;
  kind: RetentionReminderKind;
  buyerEmail: string;
  copyText: string;
  alreadySent: boolean;
}

function formatRemainingBadge(daysRemaining: number): { label: string; tone: "danger" | "warning" | "neutral" } {
  if (daysRemaining <= 0) {
    return { label: `已到期 ${Math.abs(daysRemaining)} 天`, tone: "danger" };
  }
  if (daysRemaining <= 5) {
    return { label: `剩 ${daysRemaining} 天到期`, tone: "warning" };
  }
  return { label: `剩 ${daysRemaining} 天`, tone: "neutral" };
}

export function AdminRetentionPage({
  token,
  onUnauthorized,
  onMutated,
  onSelectCode,
}: AdminRetentionPageProps) {
  const { pushToast } = useToast();
  const [data, setData] = useState<AdminRetentionCandidatesResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [subTab, setSubTab] = useState<RetentionSubTab>("renewal");
  const [onlyDueSoon, setOnlyDueSoon] = useState(false);
  const [searchText, setSearchText] = useState("");
  const [pendingAction, setPendingAction] = useState<PendingReminderAction | null>(null);
  const [sending, setSending] = useState(false);

  const fetchCandidates = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await getAdminRetentionCandidates(token);
      setData(response);
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      setError(caught instanceof ApiError ? caught.message : "加载老客运营名单失败，请重试");
    } finally {
      setLoading(false);
    }
  }, [token, onUnauthorized]);

  useEffect(() => {
    void fetchCandidates();
  }, [fetchCandidates]);

  const normalizedQuery = searchText.trim().toLowerCase();

  const filteredRenewals = useMemo<AdminExclusiveRenewalItem[]>(() => {
    const list = data?.exclusive_renewals ?? [];
    return list.filter((item) => {
      if (onlyDueSoon && !item.due_soon) {
        return false;
      }
      if (!normalizedQuery) {
        return true;
      }
      return (
        item.code.toLowerCase().includes(normalizedQuery) ||
        item.buyer_email.toLowerCase().includes(normalizedQuery) ||
        (item.goods_no || "").toLowerCase().includes(normalizedQuery)
      );
    });
  }, [data, onlyDueSoon, normalizedQuery]);

  const filteredUpgrades = useMemo<AdminSharedUpgradeTargetItem[]>(() => {
    const list = data?.shared_upgrade_targets ?? [];
    return list.filter((item) => {
      if (!normalizedQuery) {
        return true;
      }
      return (
        item.latest_code.toLowerCase().includes(normalizedQuery) ||
        item.buyer_email.toLowerCase().includes(normalizedQuery)
      );
    });
  }, [data, normalizedQuery]);

  const handleConfirmSend = async () => {
    if (!pendingAction) return;
    setSending(true);
    try {
      const result = await sendAdminRetentionReminder(token, {
        code: pendingAction.code,
        kind: pendingAction.kind,
        force: pendingAction.alreadySent,
      });
      pushToast(result.message, result.already_sent ? "info" : "success");
      setPendingAction(null);
      await fetchCandidates();
      onMutated();
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      pushToast(caught instanceof ApiError ? caught.message : "发送提醒邮件失败", "error");
    } finally {
      setSending(false);
    }
  };

  const isDryRun = data?.execution_mode === "dry_run";
  const canAttemptSend = Boolean(data && (isDryRun || data.smtp_configured));
  const promo = data?.promo;

  return (
    <div className="stack-lg">
      <header className="admin-header">
        <div>
          <h1 className="admin-page-title">老客续费与升级</h1>
          <p className="admin-page-sub">
            自动筛出已完成独享整组（按 30 天到期升序）与可升级的拼车老客；仅支持人工逐条确认发送或复制话术，不自动群发。
          </p>
        </div>
        <div className="row" style={{ flexWrap: "wrap", justifyContent: "flex-end" }}>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={loading}
            onClick={() => void fetchCandidates()}
          >
            <CastoriceIcon name="refresh" size={15} spin={loading} />
            <span>刷新名单</span>
          </button>
        </div>
      </header>

      {error ? (
        <div className="callout callout-danger" role="alert">
          <CastoriceIcon name="alert" size={18} className="callout-icon" />
          <div>{error}</div>
        </div>
      ) : null}

      {data ? (
        <>
          <section className="retention-kpi-grid" aria-label="老客运营指标">
            <div className="card stack-sm">
              <div className="kv-label">已完成独享老客</div>
              <div className="retention-kpi-num tabular">{data.summary.exclusive_completed_count}</div>
            </div>
            <div className="card stack-sm">
              <div className="kv-label">5 天内临期 / 已到期</div>
              <div className="retention-kpi-num tabular">{data.summary.exclusive_due_soon_count}</div>
            </div>
            <div className="card stack-sm">
              <div className="kv-label">可推升级拼车老客</div>
              <div className="retention-kpi-num tabular">{data.summary.shared_upgrade_count}</div>
            </div>
            <div className="card stack-sm">
              <div className="kv-label">已发提醒记录</div>
              <div className="retention-kpi-num tabular">{data.summary.reminders_sent_count}</div>
            </div>
          </section>

          <section className="card stack-sm">
            <div className="row-between" style={{ flexWrap: "wrap", gap: 10 }}>
              <div className="row" style={{ flexWrap: "wrap", gap: 8 }}>
                <ToneBadge
                  label={isDryRun ? "演练模式（dry_run 仅模拟发信）" : "线上实盘（live 真实 SMTP）"}
                  tone={isDryRun ? "warning" : "success"}
                />
                <ToneBadge
                  label={data.smtp_configured ? "SMTP 已配置" : "SMTP 未配置"}
                  tone={data.smtp_configured ? "success" : "danger"}
                />
                {promo ? (
                  <ToneBadge
                    label={`独享价 ¥${promo.exclusive_promo_price_cny} · 续费减 ¥${promo.renewal_discount_cny} · 推荐返 ¥${promo.referral_reward_cny}`}
                    tone="neutral"
                  />
                ) : null}
              </div>
              {promo ? (
                <div className="field-hint">
                  {promo.public_shop_url ? `店铺链接已配置` : "未配 PLAN2_PUBLIC_SHOP_URL"} ·{" "}
                  {promo.public_support_wechat
                    ? `客服微信：${promo.public_support_wechat}`
                    : "未配 PLAN2_PUBLIC_SUPPORT_WECHAT"}
                </div>
              ) : null}
            </div>

            {!isDryRun && !data.smtp_configured ? (
              <div className="callout callout-warning">
                <CastoriceIcon name="alert" size={18} className="callout-icon" />
                <div>
                  当前为实盘模式且未配置 SMTP，不能直接发邮件；你仍可直接点「复制话术」去微信/旺旺/邮箱手动跟进。
                </div>
              </div>
            ) : null}
          </section>

          <section className="card stack">
            <div className="row-between" style={{ flexWrap: "wrap", gap: 12 }}>
              <div className="row" style={{ flexWrap: "wrap", gap: 8 }} role="tablist" aria-label="老客名单切换">
                <button
                  type="button"
                  role="tab"
                  aria-selected={subTab === "renewal"}
                  className={`btn btn-sm ${subTab === "renewal" ? "btn-primary" : "btn-secondary"}`}
                  onClick={() => setSubTab("renewal")}
                >
                  独享续费雷达 ({data.exclusive_renewals.length})
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={subTab === "upgrade"}
                  className={`btn btn-sm ${subTab === "upgrade" ? "btn-primary" : "btn-secondary"}`}
                  onClick={() => setSubTab("upgrade")}
                >
                  拼车升独享名单 ({data.shared_upgrade_targets.length})
                </button>
              </div>

              <div className="row" style={{ flexWrap: "wrap", gap: 10 }}>
                {subTab === "renewal" ? (
                  <label className="row" style={{ gap: 6, fontSize: 13, cursor: "pointer" }}>
                    <input
                      type="checkbox"
                      checked={onlyDueSoon}
                      onChange={(event) => setOnlyDueSoon(event.target.checked)}
                    />
                    <span>只看 5 天内临期/已到期</span>
                  </label>
                ) : null}
                <input
                  type="search"
                  className="input"
                  style={{ minWidth: 220 }}
                  placeholder="搜兑换码或买家邮箱..."
                  value={searchText}
                  onChange={(event) => setSearchText(event.target.value)}
                />
              </div>
            </div>

            {subTab === "renewal" ? (
              filteredRenewals.length === 0 ? (
                <div className="field-hint" style={{ padding: "18px 0", textAlign: "center" }}>
                  当前筛选下暂无独享续费候选订单。
                </div>
              ) : (
                <div className="stack-sm">
                  {filteredRenewals.map((item) => {
                    const remainingBadge = formatRemainingBadge(item.days_remaining);
                    return (
                      <article key={item.code} className="inset-panel stack-sm retention-item-card">
                        <div className="row-between" style={{ flexWrap: "wrap", gap: 10 }}>
                          <div className="row" style={{ flexWrap: "wrap", gap: 8 }}>
                            <button
                              type="button"
                              className="btn btn-secondary btn-sm mono"
                              onClick={() => onSelectCode(item.code)}
                            >
                              {item.code}
                            </button>
                            <ToneBadge label={getChannelLabel(item.channel)} tone="neutral" />
                            <ToneBadge label={remainingBadge.label} tone={remainingBadge.tone} />
                            <ToneBadge
                              label={item.reminder_sent ? "已发提醒" : "未发提醒"}
                              tone={item.reminder_sent ? "success" : "neutral"}
                            />
                          </div>
                          <div className="row" style={{ flexWrap: "wrap", gap: 8 }}>
                            <CopyButton
                              text={item.copy_text}
                              label="复制续费话术"
                              copiedLabel="✓ 已复制话术"
                              toastMessage="续费与推荐返现话术已复制"
                              variant="secondary"
                              size="sm"
                            />
                            <button
                              type="button"
                              className={`btn btn-sm ${item.reminder_sent ? "btn-secondary" : "btn-primary"}`}
                              disabled={!canAttemptSend}
                              onClick={() =>
                                setPendingAction({
                                  code: item.code,
                                  kind: "renewal",
                                  buyerEmail: item.buyer_email,
                                  copyText: item.copy_text,
                                  alreadySent: item.reminder_sent,
                                })
                              }
                            >
                              <CastoriceIcon name="mail" size={14} />
                              <span>{item.reminder_sent ? "重新发送邮件" : "发续费提醒邮件"}</span>
                            </button>
                          </div>
                        </div>

                        <div className="retention-meta-row">
                          <div>
                            <span className="kv-label">买家邮箱：</span>
                            <span className="mono">{item.buyer_email}</span>
                          </div>
                          <div>
                            <span className="kv-label">完成时间：</span>
                            <span className="tabular">{formatDateTime(item.completed_at)}</span>
                          </div>
                          <div>
                            <span className="kv-label">预计到期：</span>
                            <span className="tabular">{formatDateTime(item.expires_at)}</span>
                          </div>
                        </div>

                        <details className="retention-copy-details">
                          <summary>预览提醒话术</summary>
                          <pre className="retention-copy-preview">{item.copy_text}</pre>
                        </details>
                      </article>
                    );
                  })}
                </div>
              )
            ) : filteredUpgrades.length === 0 ? (
              <div className="field-hint" style={{ padding: "18px 0", textAlign: "center" }}>
                当前筛选下暂无未升级独享的拼车老客。
              </div>
            ) : (
              <div className="stack-sm">
                {filteredUpgrades.map((item) => (
                  <article key={item.latest_code} className="inset-panel stack-sm retention-item-card">
                    <div className="row-between" style={{ flexWrap: "wrap", gap: 10 }}>
                      <div className="row" style={{ flexWrap: "wrap", gap: 8 }}>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm mono"
                          onClick={() => onSelectCode(item.latest_code)}
                        >
                          {item.latest_code}
                        </button>
                        <ToneBadge label={getChannelLabel(item.channel)} tone="neutral" />
                        <ToneBadge label={`拼车 ${item.order_count} 单`} tone="neutral" />
                        <ToneBadge
                          label={item.reminder_sent ? "已发升级提醒" : "未发提醒"}
                          tone={item.reminder_sent ? "success" : "neutral"}
                        />
                      </div>
                      <div className="row" style={{ flexWrap: "wrap", gap: 8 }}>
                        <CopyButton
                          text={item.copy_text}
                          label="复制升级话术"
                          copiedLabel="✓ 已复制话术"
                          toastMessage="拼车升独享话术已复制"
                          variant="secondary"
                          size="sm"
                        />
                        <button
                          type="button"
                          className={`btn btn-sm ${item.reminder_sent ? "btn-secondary" : "btn-primary"}`}
                          disabled={!canAttemptSend}
                          onClick={() =>
                            setPendingAction({
                              code: item.latest_code,
                              kind: "upgrade",
                              buyerEmail: item.buyer_email,
                              copyText: item.copy_text,
                              alreadySent: item.reminder_sent,
                            })
                          }
                        >
                          <CastoriceIcon name="mail" size={14} />
                          <span>{item.reminder_sent ? "重新发送邮件" : "发升独享邮件"}</span>
                        </button>
                      </div>
                    </div>

                    <div className="retention-meta-row">
                      <div>
                        <span className="kv-label">买家邮箱：</span>
                        <span className="mono">{item.buyer_email}</span>
                      </div>
                      <div>
                        <span className="kv-label">最近拼车完成：</span>
                        <span className="tabular">{formatDateTime(item.last_completed_at)}</span>
                      </div>
                    </div>

                    <details className="retention-copy-details">
                      <summary>预览升级话术</summary>
                      <pre className="retention-copy-preview">{item.copy_text}</pre>
                    </details>
                  </article>
                ))}
              </div>
            )}
          </section>
        </>
      ) : loading ? (
        <div className="card stack">
          <div className="skeleton" style={{ height: 22, width: "35%" }} />
          <div className="skeleton" style={{ height: 72, width: "100%" }} />
          <div className="skeleton" style={{ height: 72, width: "100%" }} />
        </div>
      ) : null}

      {pendingAction ? (
        <div
          className="retention-modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="确认发送老客提醒邮件"
        >
          <div className="card stack retention-modal-card">
            <div className="row-between">
              <h2 className="card-title" style={{ fontSize: 18 }}>
                {pendingAction.alreadySent ? "确认强制重发提醒邮件" : "确认发送单条提醒邮件"}
              </h2>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={sending}
                onClick={() => setPendingAction(null)}
              >
                <CastoriceIcon name="close" size={14} />
              </button>
            </div>

            <div className="inset-panel stack-sm">
              <div>
                <strong>收件人：</strong>
                <span className="mono">{pendingAction.buyerEmail}</span>
              </div>
              <div>
                <strong>兑换码：</strong>
                <span className="mono">{pendingAction.code}</span> ·{" "}
                {pendingAction.kind === "renewal" ? "独享到期续费提醒" : "拼车老客升级独享提醒"}
              </div>
              <div>
                <strong>执行模式：</strong>
                {isDryRun ? "dry_run（仅演练记录，不连接真实 SMTP）" : "live（通过已配置 SMTP 实发邮件）"}
              </div>
            </div>

            <pre className="retention-copy-preview">{pendingAction.copyText}</pre>

            <div className="row" style={{ justifyContent: "flex-end", gap: 10 }}>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={sending}
                onClick={() => setPendingAction(null)}
              >
                取消
              </button>
              <button
                type="button"
                className={`btn btn-primary ${sending ? "is-loading" : ""}`}
                disabled={sending}
                onClick={() => void handleConfirmSend()}
              >
                <CastoriceIcon name={sending ? "refresh" : "mail"} size={15} spin={sending} />
                <span>{sending ? "发送中..." : pendingAction.alreadySent ? "确认重发" : "确认发送"}</span>
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
