import type { CSSProperties } from "react";
import type { PublicPromoConfig } from "../types/api";
import { CastoriceIcon } from "./CastoriceIcon";
import { CopyButton } from "./CopyButton";

interface BuyerGrowthPromoCardProps {
  variant: "shared-upgrade" | "exclusive-renewal";
  code: string;
  promo?: PublicPromoConfig;
  style?: CSSProperties;
}

function sanitizeSafeHttpUrl(raw?: string | null): string {
  const value = (raw || "").trim();
  return /^https?:\/\//i.test(value) ? value : "";
}

export function BuyerGrowthPromoCard({
  variant,
  code,
  promo,
  style,
}: BuyerGrowthPromoCardProps) {
  if (!promo) {
    return null;
  }

  const shopUrl = sanitizeSafeHttpUrl(promo.public_shop_url);
  const supportWechat = (promo.public_support_wechat || "").trim();
  if (!shopUrl && !supportWechat) {
    return null;
  }

  const exclusivePrice = Math.max(0, Number(promo.exclusive_promo_price_cny) || 0);
  const perSeatPrice = exclusivePrice > 0 ? Math.round(exclusivePrice / 5) : 0;
  const referralReward = Math.max(0, Number(promo.referral_reward_cny) || 0);
  const renewalDiscount = Math.max(0, Number(promo.renewal_discount_cny) || 0);

  if (variant === "shared-upgrade") {
    return (
      <section
        className="card stack promo-growth-card redeem-stagger-block"
        style={style}
        data-testid="buyer-upgrade-promo-card"
      >
        <div className="promo-growth-head">
          <span className="promo-growth-pill">5 人合用更划算</span>
          <h2 className="promo-growth-title">
            想独占 25,000 积分或和朋友合用？可升级「独享整组」
          </h2>
        </div>

        <ul className="promo-growth-list">
          <li>
            <strong>自有 Gmail 当管理员 + 可拉 4 个成员</strong>（共 5 席位
            {exclusivePrice > 0 ? `，整组 ¥${exclusivePrice}/月，人均约 ¥${perSeatPrice}` : ""}），无陌生人拼车。
          </li>
          <li>
            <strong>独占 25,000 Flow 积分与 30TB 云存储</strong>，Antigravity 反重力独立用满不抢额度，质保 30 天。
          </li>
        </ul>

        <div className="row promo-growth-actions">
          {shopUrl ? (
            <a
              href={shopUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="btn btn-primary btn-sm"
            >
              <span>去店铺看独享整组</span>
              <CastoriceIcon name="external" size={14} />
            </a>
          ) : null}
          {supportWechat ? (
            <CopyButton
              text={supportWechat}
              label={`复制客服微信：${supportWechat}`}
              copiedLabel="✓ 已复制微信号"
              toastMessage="客服微信号已复制，备注「拼车升独享」可咨询老客价"
              variant={shopUrl ? "secondary" : "primary"}
              size="sm"
            />
          ) : null}
        </div>
      </section>
    );
  }

  const referralShareLines = [
    `我在用的 Google AI Ultra 20x 独享整组（自有 Gmail 当管理员可拉 4 人，共 5 席位，独占 25,000 积分 + 30TB，支持 Antigravity，质保 30 天${exclusivePrice > 0 ? `，整组 ¥${exclusivePrice}/月，人均约 ¥${perSeatPrice}` : ""}）。`,
  ];
  if (shopUrl) {
    referralShareLines.push(`自助下单链接：${shopUrl}`);
  }
  if (supportWechat) {
    referralShareLines.push(`客服微信：${supportWechat}（报老客码 ${code} 登记）`);
  }
  const referralShareText = referralShareLines.join("\n");

  return (
    <section
      className="card stack promo-growth-card redeem-stagger-block"
      style={style}
      data-testid="buyer-renewal-promo-card"
    >
      <div className="promo-growth-head">
        <span className="promo-growth-pill">独享老客专属礼遇</span>
        <h2 className="promo-growth-title">次月续费直减 & 推荐返现</h2>
      </div>

      <ul className="promo-growth-list">
        {renewalDiscount > 0 ? (
          <li>
            <strong>老客次月续费直减 ¥{renewalDiscount}</strong>：到期前携带本单兑换码{" "}
            <span className="mono">{code}</span> 联系客服即可享受老客续费价。
          </li>
        ) : null}
        {referralReward > 0 ? (
          <li>
            <strong>推荐好友 / 工作室下单独享返 ¥{referralReward}</strong>：推荐成交即返现，也可直接抵扣你的次月续费。
          </li>
        ) : null}
        {renewalDiscount <= 0 && referralReward <= 0 ? (
          <li>
            如需次月续费或为团队加开独享整组，携带兑换码 <span className="mono">{code}</span> 联系客服即可优先安排。
          </li>
        ) : null}
      </ul>

      <div className="row promo-growth-actions">
        {supportWechat ? (
          <CopyButton
            text={supportWechat}
            label={`复制客服微信：${supportWechat}`}
            copiedLabel="✓ 已复制微信号"
            toastMessage="客服微信号已复制，联系时带上兑换码即可享受老客优惠"
            variant="primary"
            size="sm"
          />
        ) : null}
        <CopyButton
          text={referralShareText}
          label="一键复制推荐文案"
          copiedLabel="✓ 已复制推荐文案"
          toastMessage="推荐文案已复制，发给朋友或团队即可"
          variant={supportWechat ? "secondary" : "primary"}
          size="sm"
        />
        {shopUrl ? (
          <a
            href={shopUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="btn btn-secondary btn-sm"
          >
            <span>打开店铺页</span>
            <CastoriceIcon name="external" size={14} />
          </a>
        ) : null}
      </div>
    </section>
  );
}
