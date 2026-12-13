import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  ApiError,
  getAdminExclusiveSettings,
  sendAdminDotTestEmail,
  sendAdminTestEmail,
  syncAdminDotReplies,
  updateAdminExclusiveSettings,
  updateAdminSku,
} from "../../api/adminClient";
import { CastoriceIcon } from "../../components/CastoriceIcon";
import { useToast } from "../../components/ToastProvider";
import type {
  AdminExclusiveSettingsResponse,
  AdminOverviewResponse,
  AdminSkuStatus,
  ExclusiveFulfillmentProvider,
  SkuKey,
} from "../../types/api";
import { formatUsd, getSkuShortLabel, isExclusiveUltraSku } from "../../utils/format";
import { getAdminSkuMeta } from "../../utils/adminSkuMeta";
import { getSkuProfile } from "../../utils/skuProfiles";

interface AdminSettingsPageProps {
  token: string;
  overview: AdminOverviewResponse;
  onUnauthorized: () => void;
  onUpdated: () => Promise<void>;
}

interface SkuDraft {
  maxCost: string;
  goodsNo: string;
}

interface ExclusiveDraft {
  provider: ExclusiveFulfillmentProvider;
  inviteEmail: string;
  dotTriggerEmail: string;
  dotReplyAllowedSenders: string;
  dotImapEnabled: boolean;
  dotReplyTimeoutMinutes: string;
}

function buildExclusiveDraft(settings: AdminExclusiveSettingsResponse): ExclusiveDraft {
  return {
    provider: settings.exclusive_admin_fulfillment_provider,
    inviteEmail: settings.exclusive_admin_invite_email || "",
    dotTriggerEmail: settings.dot_trigger_email || "",
    dotReplyAllowedSenders: settings.dot_reply_allowed_senders || "",
    dotImapEnabled: Boolean(settings.dot_imap_enabled),
    dotReplyTimeoutMinutes: String(settings.dot_reply_timeout_minutes ?? 20),
  };
}

function buildDrafts(skus: AdminSkuStatus[]): Record<string, SkuDraft> {
  const result: Record<string, SkuDraft> = {};
  for (const sku of skus) {
    result[sku.sku_key] = {
      maxCost: String(sku.max_cost_usd),
      goodsNo: sku.goods_no || "",
    };
  }
  return result;
}

export function AdminSettingsPage({
  token,
  overview,
  onUnauthorized,
  onUpdated,
}: AdminSettingsPageProps) {
  const { pushToast } = useToast();
  const [drafts, setDrafts] = useState<Record<string, SkuDraft>>(() =>
    buildDrafts(overview.skus)
  );
  const [savingSku, setSavingSku] = useState<SkuKey | null>(null);
  const [sendingEmail, setSendingEmail] = useState(false);
  const [emailResult, setEmailResult] = useState<string | null>(null);
  const [exclusiveSettings, setExclusiveSettings] =
    useState<AdminExclusiveSettingsResponse | null>(null);
  const [exclusiveDraft, setExclusiveDraft] = useState<ExclusiveDraft | null>(null);
  const [exclusiveLoading, setExclusiveLoading] = useState(true);
  const [exclusiveError, setExclusiveError] = useState<string | null>(null);
  const [savingExclusive, setSavingExclusive] = useState(false);
  const [syncingDotReplies, setSyncingDotReplies] = useState(false);
  const [sendingDotTestEmail, setSendingDotTestEmail] = useState(false);
  const [dotOpMessage, setDotOpMessage] = useState<{
    tone: "success" | "warning" | "danger";
    text: string;
  } | null>(null);

  const loadExclusiveSettings = useCallback(async () => {
    setExclusiveLoading(true);
    setExclusiveError(null);
    try {
      const loaded = await getAdminExclusiveSettings(token);
      setExclusiveSettings(loaded);
      setExclusiveDraft(buildExclusiveDraft(loaded));
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      setExclusiveError(
        caught instanceof ApiError ? caught.message : "加载独享与 Dot 自动化配置失败"
      );
    } finally {
      setExclusiveLoading(false);
    }
  }, [token, onUnauthorized]);

  useEffect(() => {
    void loadExclusiveSettings();
  }, [loadExclusiveSettings]);

  useEffect(() => {
    setDrafts(buildDrafts(overview.skus));
  }, [overview.skus]);

  const handleSaveSku = async (event: FormEvent, skuKey: SkuKey) => {
    event.preventDefault();
    const draft = drafts[skuKey];
    if (!draft) return;
    const parsedCost = Number(draft.maxCost);
    if (!Number.isFinite(parsedCost) || parsedCost < 0) {
      pushToast("单笔最高进价必须是大于等于 0 的数字（0 表示无上限）", "error");
      return;
    }

    setSavingSku(skuKey);
    try {
      await updateAdminSku(token, skuKey, {
        max_cost_usd: parsedCost,
        goods_no: draft.goodsNo.trim() || null,
      });
      await onUpdated();
      pushToast("价格上限和 16688 商品编号已保存", "success");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      pushToast(caught instanceof ApiError ? caught.message : "保存设置失败", "error");
    } finally {
      setSavingSku(null);
    }
  };

  const handleSendTestEmail = async () => {
    setSendingEmail(true);
    setEmailResult(null);
    try {
      const response = await sendAdminTestEmail(token);
      setEmailResult(response.message);
      pushToast(response.ok ? "测试邮件已发送" : response.message, response.ok ? "success" : "error");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      const message = caught instanceof ApiError ? caught.message : "发送测试邮件失败";
      setEmailResult(message);
      pushToast(message, "error");
    } finally {
      setSendingEmail(false);
    }
  };

  const handleSaveExclusiveSettings = async (event: FormEvent) => {
    event.preventDefault();
    if (!exclusiveDraft) return;
    const rawTimeout = exclusiveDraft.dotReplyTimeoutMinutes.trim();
    const parsedTimeout = Number(rawTimeout);
    if (!rawTimeout || !Number.isInteger(parsedTimeout) || parsedTimeout < 5 || parsedTimeout > 1440) {
      pushToast("Dot 回信超时阈值必须是 5 至 1440 之间的整数分钟", "error");
      return;
    }

    setSavingExclusive(true);
    setDotOpMessage(null);
    try {
      const updated = await updateAdminExclusiveSettings(token, {
        exclusive_admin_fulfillment_provider: exclusiveDraft.provider,
        exclusive_admin_invite_email: exclusiveDraft.inviteEmail.trim(),
        dot_trigger_email: exclusiveDraft.dotTriggerEmail.trim(),
        dot_reply_allowed_senders: exclusiveDraft.dotReplyAllowedSenders.trim(),
        dot_imap_enabled: exclusiveDraft.dotImapEnabled,
        dot_reply_timeout_minutes: parsedTimeout,
      });
      setExclusiveSettings(updated);
      setExclusiveDraft(buildExclusiveDraft(updated));
      await onUpdated();
      setDotOpMessage({
        tone: "success",
        text: "独享管理员与 Dot 自动化配置已保存并立即生效。",
      });
      pushToast("独享管理员与 Dot 自动化配置已保存并立即生效", "success");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      const message =
        caught instanceof ApiError ? caught.message : "保存独享与 Dot 配置失败";
      setDotOpMessage({
        tone: "danger",
        text:
          caught instanceof ApiError && caught.errorCode === "DOT_CONFIG_INCOMPLETE"
            ? `保存被拦截（Dot 配置不完整）：${message}`
            : message,
      });
      pushToast(message, "error");
    } finally {
      setSavingExclusive(false);
    }
  };

  const handleSyncDotReplies = async () => {
    setSyncingDotReplies(true);
    setDotOpMessage(null);
    try {
      const result = await syncAdminDotReplies(token);
      const testMatchedCount =
        typeof result.test_matched === "number" ? result.test_matched : 0;
      const codesSuffix =
        result.updated_codes.length > 0
          ? `（更新兑换码：${result.updated_codes.join(", ")}）`
          : "";
      const errorSuffix =
        result.errors.length > 0 ? `；异常：${result.errors.join(" / ")}` : "";
      const summary = `回信拉取完成：检查 ${result.checked} 封，匹配 ${result.matched} 封，测试回信命中 ${testMatchedCount} 封，更新 ${result.updated_codes.length} 笔，忽略 ${result.ignored} 封${codesSuffix}${errorSuffix}`;
      setDotOpMessage({
        tone: !result.ok || result.errors.length > 0 ? "warning" : "success",
        text: summary,
      });
      if (result.updated_codes.length > 0) {
        await onUpdated();
      }
      pushToast(
        result.ok
          ? `Dot 回信拉取完成：匹配 ${result.matched} 封，测试回信命中 ${testMatchedCount} 封，更新 ${result.updated_codes.length} 笔订单`
          : summary,
        result.ok && result.errors.length === 0 ? "success" : "info"
      );
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      const message = caught instanceof ApiError ? caught.message : "拉取 Dot 回信失败";
      setDotOpMessage({ tone: "danger", text: message });
      pushToast(message, "error");
    } finally {
      setSyncingDotReplies(false);
    }
  };

  const handleSendDotTestEmail = async () => {
    setSendingDotTestEmail(true);
    setDotOpMessage(null);
    try {
      const result = await sendAdminDotTestEmail(token);
      const summary = `Dot 联调测试邮件已发送至 ${result.recipient}（模式：${result.mode}${
        result.message_id ? `，Message-ID：${result.message_id}` : ""
      }）`;
      setDotOpMessage({ tone: result.ok ? "success" : "warning", text: summary });
      pushToast(result.ok ? summary : "Dot 测试邮件发送未确认成功", result.ok ? "success" : "error");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        onUnauthorized();
        return;
      }
      const message = caught instanceof ApiError ? caught.message : "发送 Dot 联调测试邮件失败";
      setDotOpMessage({ tone: "danger", text: message });
      pushToast(message, "error");
    } finally {
      setSendingDotTestEmail(false);
    }
  };

  const savedExclusiveDraft = exclusiveSettings
    ? buildExclusiveDraft(exclusiveSettings)
    : null;
  const isExclusiveDirty = Boolean(
    exclusiveDraft &&
      savedExclusiveDraft &&
      (exclusiveDraft.provider !== savedExclusiveDraft.provider ||
        exclusiveDraft.inviteEmail.trim() !== savedExclusiveDraft.inviteEmail.trim() ||
        exclusiveDraft.dotTriggerEmail.trim() !== savedExclusiveDraft.dotTriggerEmail.trim() ||
        exclusiveDraft.dotReplyAllowedSenders.trim() !==
          savedExclusiveDraft.dotReplyAllowedSenders.trim() ||
        exclusiveDraft.dotImapEnabled !== savedExclusiveDraft.dotImapEnabled ||
        exclusiveDraft.dotReplyTimeoutMinutes.trim() !==
          savedExclusiveDraft.dotReplyTimeoutMinutes.trim())
  );
  const isDotProviderSelected = exclusiveDraft?.provider === "dot_email";
  const inviteEmailNorm = (exclusiveDraft?.inviteEmail || "").trim().toLowerCase();
  const dotTriggerEmailNorm = (exclusiveDraft?.dotTriggerEmail || "").trim().toLowerCase();
  const dotMissingInvite = Boolean(isDotProviderSelected && !inviteEmailNorm);
  const dotMissingTrigger = Boolean(isDotProviderSelected && !dotTriggerEmailNorm);
  const dotEmailsConflict = Boolean(
    isDotProviderSelected &&
      inviteEmailNorm &&
      dotTriggerEmailNorm &&
      inviteEmailNorm === dotTriggerEmailNorm
  );
  const dotSmtpUnconfigured = Boolean(
    isDotProviderSelected &&
      exclusiveSettings &&
      !exclusiveSettings.capabilities.smtp_configured
  );
  const dotValidationIssues: string[] = [];
  if (dotMissingInvite) {
    dotValidationIssues.push("缺少「店铺会员邮箱」");
  }
  if (dotMissingTrigger) {
    dotValidationIssues.push("缺少「Dot 触发派单邮箱」");
  }
  if (dotEmailsConflict) {
    dotValidationIssues.push("「Dot 触发派单邮箱」不能与「店铺会员邮箱」相同");
  }
  if (dotSmtpUnconfigured) {
    dotValidationIssues.push(
      "服务端 SMTP 发信未配置（非 dry_run 环境下开启 Dot 模式会被服务端拦截，请先在 .env 配置 SMTP）"
    );
  }

  return (
    <div className="stack-lg">
      <header className="admin-header">
        <div>
          <h1 className="admin-page-title">价格与设置</h1>
          <p className="admin-page-sub">
            设置各规格的单笔最高进价与 16688 商品编号，超过上限会自动暂停下单，防止上游突然涨价亏钱。
          </p>
        </div>
      </header>

      <div className="admin-two-col">
        {overview.skus.map((sku) => {
          const draft = drafts[sku.sku_key] || {
            maxCost: String(sku.max_cost_usd),
            goodsNo: sku.goods_no || "",
          };
          const saving = savingSku === sku.sku_key;
          const isExclusive = isExclusiveUltraSku(sku.sku_key);
          const profile = getSkuProfile(sku.sku_key, sku.product_type, sku.fulfillment_flow);
          const adminMeta = getAdminSkuMeta(sku.sku_key, sku.product_type, sku.fulfillment_flow);
          const isDirect = profile.fulfillmentFlow === "direct_account";
          return (
            <form
              key={sku.sku_key}
              className="card stack"
              onSubmit={(event) => void handleSaveSku(event, sku.sku_key)}
            >
              <div className="row-between">
                <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                  <CastoriceIcon name="admin-settings" size={24} />
                  <span
                    className={`sku-tag ${
                      isExclusive || isDirect ? "sku-tag-exclusive" : "sku-tag-shared"
                    }`}
                  >
                    {getSkuShortLabel(sku.sku_key)}
                  </span>
                  <h2 className="card-title" style={{ fontSize: 15.5 }}>
                    {sku.title}
                  </h2>
                </div>
                <span className={`badge ${sku.price_exceeded ? "badge-danger" : "badge-success"}`}>
                  {sku.price_exceeded
                    ? `超价停单 · 现价 ${formatUsd(sku.current_price_usd)}`
                    : `当前进价 ${formatUsd(sku.current_price_usd)}`}
                </span>
              </div>

              <div className="kv-grid">
                <div className="kv-item">
                  <span className="kv-label">Canboso 商品编号</span>
                  <span className="kv-value mono">{sku.canboso_product_id}</span>
                </div>
                <div className="kv-item">
                  <span className="kv-label">发货方式</span>
                  <span className="kv-value">{adminMeta.adminDeliveryModeTitle}</span>
                </div>
              </div>

              <div className="field-group">
                <label className="field-label" htmlFor={`cost-${sku.sku_key}`}>
                  <span>单笔最高进价（USD）</span>
                  <span className="field-hint">填 0 表示不设成本上限；大于 0 时超过自动暂停下单</span>
                </label>
                <input
                  id={`cost-${sku.sku_key}`}
                  type="number"
                  step="0.01"
                  min="0"
                  className="input"
                  value={draft.maxCost}
                  onChange={(event) =>
                    setDrafts((prev) => ({
                      ...prev,
                      [sku.sku_key]: { ...prev[sku.sku_key], maxCost: event.target.value },
                    }))
                  }
                />
              </div>

              <div className="field-group">
                <label className="field-label" htmlFor={`goods-${sku.sku_key}`}>
                  <span>16688 商品编号</span>
                  <span className="field-hint">可选，填了之后 16688 提货会自动核对防串货</span>
                </label>
                <input
                  id={`goods-${sku.sku_key}`}
                  type="text"
                  className="input"
                  placeholder="例如：G16688-SLOT-01"
                  value={draft.goodsNo}
                  onChange={(event) =>
                    setDrafts((prev) => ({
                      ...prev,
                      [sku.sku_key]: { ...prev[sku.sku_key], goodsNo: event.target.value },
                    }))
                  }
                />
              </div>

              <button
                type="submit"
                className={`btn btn-primary btn-block ${saving ? "is-loading" : ""}`}
                disabled={saving}
                aria-busy={saving}
              >
                {saving ? (
                  <>
                    <CastoriceIcon name="refresh" size={17} spin />
                    <span>保存中...</span>
                  </>
                ) : (
                  <>
                    <CastoriceIcon name="admin-happy" size={19} />
                    <span>保存这项设置</span>
                  </>
                )}
              </button>
            </form>
          );
        })}
      </div>

      <section className="card stack" aria-label="独享管理员与 Dot 自动化配置">
        <div className="row-between" style={{ gap: 12, flexWrap: "wrap" }}>
          <div className="row">
            <CastoriceIcon name="admin-settings" size={28} />
            <div>
              <h2 className="card-title">独享管理员 &amp; Dot 自动化配置</h2>
              <p className="card-subtitle">
                支持热切换独享履约通道（Canboso 直连 API / Dot 邮件自动派单）、动态修改店铺邀请邮箱与 Dot 收发信参数，保存后立即生效。
              </p>
            </div>
          </div>
          <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
            <button
              type="button"
              className={`btn btn-secondary btn-sm ${syncingDotReplies ? "is-loading" : ""}`}
              disabled={syncingDotReplies || exclusiveLoading || isExclusiveDirty || !exclusiveSettings}
              aria-busy={syncingDotReplies}
              title={isExclusiveDirty ? "请先保存配置后再测试/拉取" : undefined}
              onClick={() => void handleSyncDotReplies()}
            >
              <CastoriceIcon name="refresh" size={15} spin={syncingDotReplies} />
              <span>{syncingDotReplies ? "拉取中..." : "立即拉取 Dot 回信（IMAP）"}</span>
            </button>
            <button
              type="button"
              className={`btn btn-secondary btn-sm ${sendingDotTestEmail ? "is-loading" : ""}`}
              disabled={sendingDotTestEmail || exclusiveLoading || isExclusiveDirty || !exclusiveSettings}
              aria-busy={sendingDotTestEmail}
              title={isExclusiveDirty ? "请先保存配置后再测试/拉取" : undefined}
              onClick={() => void handleSendDotTestEmail()}
            >
              <CastoriceIcon
                name={sendingDotTestEmail ? "refresh" : "mail"}
                size={15}
                spin={sendingDotTestEmail}
              />
              <span>{sendingDotTestEmail ? "发送中..." : "发送 Dot 联调测试邮件"}</span>
            </button>
          </div>
        </div>

        {isExclusiveDirty && (
          <div className="callout callout-warning" role="status">
            <CastoriceIcon name="admin-alert" size={18} className="callout-icon" />
            <div>
              <strong>表单有未保存的修改：</strong>
              请先点击下方「保存独享与 Dot 配置」保存生效后，再发送联调测试邮件或立即拉取回信。
            </div>
          </div>
        )}

        {exclusiveLoading && !exclusiveSettings ? (
          <div className="inset-panel" style={{ fontSize: 13, color: "var(--ink-3)" }}>
            正在加载独享与 Dot 自动化配置...
          </div>
        ) : exclusiveError && !exclusiveSettings ? (
          <div className="callout callout-danger" role="alert">
            <CastoriceIcon name="admin-alert" size={18} className="callout-icon" />
            <div className="row-between grow" style={{ gap: 10, flexWrap: "wrap" }}>
              <span>{exclusiveError}</span>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => void loadExclusiveSettings()}
              >
                重试加载
              </button>
            </div>
          </div>
        ) : exclusiveSettings && exclusiveDraft ? (
          <>
            <div className="stack-sm">
              <div className="row-between" style={{ gap: 8, flexWrap: "wrap" }}>
                <span style={{ fontSize: 12.5, fontWeight: 700, color: "var(--ink-2)" }}>
                  运行基础设施就绪状态（只读自 .env，不展示任何密钥）
                </span>
                {exclusiveSettings.overrides.length > 0 && (
                  <span className="badge badge-info">
                    热更新覆盖中（{exclusiveSettings.overrides.length} 项）
                  </span>
                )}
              </div>
              <div className="automation-chip-grid">
                {[
                  {
                    label: "Dot 总就绪",
                    ready: exclusiveSettings.capabilities.dot_ready,
                    onText: "已就绪",
                    offText: "未就绪",
                  },
                  {
                    label: "SMTP 发信",
                    ready: exclusiveSettings.capabilities.smtp_configured,
                    onText: "已配置",
                    offText: "未配置",
                  },
                  {
                    label: "IMAP 回信拉取",
                    ready: exclusiveSettings.capabilities.imap_configured,
                    onText: "已配置",
                    offText: "未配置",
                  },
                  {
                    label: "Webhook 回信",
                    ready: exclusiveSettings.capabilities.webhook_configured,
                    onText: "已配置",
                    offText: "未配置",
                  },
                  {
                    label: "外部查单 API",
                    ready: exclusiveSettings.capabilities.status_api_configured,
                    onText: "已配置",
                    offText: "未配置",
                  },
                ].map((cap) => (
                  <span
                    key={cap.label}
                    className={`automation-flag-chip ${cap.ready ? "is-on" : "is-off"}`}
                  >
                    <span className="automation-flag-dot" aria-hidden="true" />
                    <span>
                      {cap.label}：{cap.ready ? cap.onText : cap.offText}
                    </span>
                  </span>
                ))}
              </div>
            </div>

            {dotOpMessage && (
              <div
                className={`callout ${
                  dotOpMessage.tone === "success"
                    ? "callout-success"
                    : dotOpMessage.tone === "warning"
                    ? "callout-warning"
                    : "callout-danger"
                }`}
                role="status"
              >
                <CastoriceIcon
                  name={dotOpMessage.tone === "success" ? "check" : "admin-alert"}
                  size={18}
                  className="callout-icon"
                />
                <div style={{ wordBreak: "break-word" }}>{dotOpMessage.text}</div>
              </div>
            )}

            <form onSubmit={(event) => void handleSaveExclusiveSettings(event)} className="stack">
              {isDotProviderSelected && dotValidationIssues.length > 0 && (
                <div
                  className={`callout ${
                    dotMissingInvite || dotMissingTrigger || dotEmailsConflict
                      ? "callout-danger"
                      : "callout-warning"
                  }`}
                  role="alert"
                >
                  <CastoriceIcon name="admin-alert" size={18} className="callout-icon" />
                  <div>
                    <strong>启用 Dot 自动派单前需先处理以下项：</strong>
                    <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                      {dotValidationIssues.map((issue) => (
                        <li key={issue}>{issue}</li>
                      ))}
                    </ul>
                  </div>
                </div>
              )}

              <div className="admin-dot-settings-grid">
                <div className="field-group">
                  <label className="field-label" htmlFor="exclusive-provider-select">
                    <span>独享履约通道</span>
                    <span className="field-hint">切换新提交的独享单走 Canboso API 还是 Dot 邮件自动派单</span>
                  </label>
                  <select
                    id="exclusive-provider-select"
                    className="input"
                    value={exclusiveDraft.provider}
                    onChange={(event) =>
                      setExclusiveDraft((prev) =>
                        prev
                          ? {
                              ...prev,
                              provider: event.target.value as ExclusiveFulfillmentProvider,
                            }
                          : prev
                      )
                    }
                  >
                    <option value="canboso">Canboso 直连 API（canboso）</option>
                    <option value="dot_email">QQ 邮件触发 Dot 机器人自动派单（dot_email）</option>
                  </select>
                </div>

                <div className="field-group">
                  <label className="field-label" htmlFor="exclusive-invite-email-input">
                    <span>店铺邀请邮箱</span>
                    <span className="field-hint">展示给买家建家庭组并发送成员邀请的目标邮箱</span>
                  </label>
                  <input
                    id="exclusive-invite-email-input"
                    type="email"
                    className="input mono"
                    aria-invalid={dotMissingInvite || dotEmailsConflict}
                    placeholder="例如：family-invite@example.com"
                    value={exclusiveDraft.inviteEmail}
                    onChange={(event) =>
                      setExclusiveDraft((prev) =>
                        prev ? { ...prev, inviteEmail: event.target.value } : prev
                      )
                    }
                  />
                  {dotMissingInvite && (
                    <span className="field-error">Dot 模式下必须填写店铺会员邮箱</span>
                  )}
                  {dotEmailsConflict && (
                    <span className="field-error">不能与 Dot 触发派单邮箱相同</span>
                  )}
                </div>

                <div className="field-group">
                  <label className="field-label" htmlFor="dot-trigger-email-input">
                    <span>Dot 触发派单邮箱</span>
                    <span className="field-hint">系统自动发送 Dot 派单指令邮件的收件地址</span>
                  </label>
                  <input
                    id="dot-trigger-email-input"
                    type="email"
                    className="input mono"
                    aria-invalid={dotMissingTrigger || dotEmailsConflict}
                    placeholder="例如：dot-trigger@example.com"
                    value={exclusiveDraft.dotTriggerEmail}
                    onChange={(event) =>
                      setExclusiveDraft((prev) =>
                        prev ? { ...prev, dotTriggerEmail: event.target.value } : prev
                      )
                    }
                  />
                  {dotMissingTrigger && (
                    <span className="field-error">Dot 模式下必须填写 Dot 触发派单邮箱</span>
                  )}
                  {dotEmailsConflict && (
                    <span className="field-error">不能与店铺会员邮箱相同</span>
                  )}
                </div>

                <div className="field-group">
                  <label className="field-label" htmlFor="dot-reply-senders-input">
                    <span>允许的 Dot 回信发件人白名单</span>
                    <span className="field-hint">多个地址用英文逗号分隔，仅解析白名单回信</span>
                  </label>
                  <input
                    id="dot-reply-senders-input"
                    type="text"
                    className="input mono"
                    placeholder="例如：bot@example.com, reply@example.com"
                    value={exclusiveDraft.dotReplyAllowedSenders}
                    onChange={(event) =>
                      setExclusiveDraft((prev) =>
                        prev ? { ...prev, dotReplyAllowedSenders: event.target.value } : prev
                      )
                    }
                  />
                </div>

                <div className="field-group">
                  <label className="field-label" htmlFor="dot-timeout-minutes-input">
                    <span>Dot 回信超时提醒（分钟）</span>
                    <span className="field-hint">
                      发出派单邮件后超过该时长无回信即触发超时告警（范围 5–1440 分钟，默认 20）
                    </span>
                  </label>
                  <input
                    id="dot-timeout-minutes-input"
                    type="number"
                    min={5}
                    max={1440}
                    step={1}
                    className="input"
                    value={exclusiveDraft.dotReplyTimeoutMinutes}
                    onChange={(event) =>
                      setExclusiveDraft((prev) =>
                        prev ? { ...prev, dotReplyTimeoutMinutes: event.target.value } : prev
                      )
                    }
                  />
                </div>

                <div className="field-group" style={{ justifyContent: "flex-end" }}>
                  <label
                    className={`check-card ${exclusiveDraft.dotImapEnabled ? "is-checked" : ""}`}
                  >
                    <input
                      type="checkbox"
                      checked={exclusiveDraft.dotImapEnabled}
                      onChange={(event) =>
                        setExclusiveDraft((prev) =>
                          prev ? { ...prev, dotImapEnabled: event.target.checked } : prev
                        )
                      }
                    />
                    <span className="check-card-body">
                      <strong>启用 IMAP 自动拉取 Dot 回信</strong>
                      <span>后台定时轮询邮箱解析 Dot 回执状态（需 .env 已配置 IMAP）。</span>
                    </span>
                  </label>
                </div>
              </div>

              <div className="row-between" style={{ gap: 10, flexWrap: "wrap" }}>
                <span style={{ fontSize: 12.5, color: "var(--ink-3)" }}>
                  说明：保存后仅写入运行期覆盖配置，不改动服务器 `.env` 中的凭据密钥。
                </span>
                <button
                  type="submit"
                  className={`btn btn-primary ${savingExclusive ? "is-loading" : ""}`}
                  disabled={savingExclusive}
                  aria-busy={savingExclusive}
                >
                  {savingExclusive ? (
                    <>
                      <CastoriceIcon name="refresh" size={16} spin />
                      <span>保存中...</span>
                    </>
                  ) : (
                    <>
                      <CastoriceIcon name="check" size={16} />
                      <span>保存独享与 Dot 配置</span>
                    </>
                  )}
                </button>
              </div>
            </form>
          </>
        ) : null}
      </section>

      <section className="card stack" aria-label="异常提醒邮件测试">
        <div className="row-between">
          <div className="row">
            <CastoriceIcon name="chibi-mail" size={28} />
            <div>
              <h2 className="card-title">商家邮件通知测试</h2>
              <p className="card-subtitle">
                只在余额偏低、超价停单、上游出错、超 24 小时未完成交付，或者独享买家提交保修时发邮件提醒，平常不打扰。
              </p>
            </div>
          </div>
          <button
            type="button"
            className={`btn btn-secondary ${sendingEmail ? "is-loading" : ""}`}
            disabled={sendingEmail}
            aria-busy={sendingEmail}
            onClick={() => void handleSendTestEmail()}
          >
            <CastoriceIcon name={sendingEmail ? "refresh" : "mail"} size={17} spin={sendingEmail} />
            <span>发送测试邮件</span>
          </button>
        </div>

        {emailResult && (
          <div className="callout callout-success" role="status">
            <CastoriceIcon name="check" size={19} className="callout-icon" />
            <div>{emailResult}</div>
          </div>
        )}
      </section>
    </div>
  );
}
