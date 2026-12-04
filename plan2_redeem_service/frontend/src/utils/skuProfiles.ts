import type { DeliveryFormat, FulfillmentFlow, ProductType, SkuKey } from "../types/api";

export type SkuCategory =
  | "google_ultra"
  | "chatgpt"
  | "gmail"
  | "creative"
  | "claude_api"
  | "voice_ai";

export interface SkuCtaLink {
  label: string;
  url: string;
  variant: "primary" | "secondary";
}

export interface RichTextLine {
  lead?: string;
  text: string;
  linkLabel?: string;
  linkUrl?: string;
  tail?: string;
}

export interface SlotPreflightCheck {
  id: string;
  lead?: string;
  text: string;
  linkLabel?: string;
  linkUrl?: string;
  tail?: string;
}

export interface SlotUiConfig {
  heading: string;
  subtitle: string;
  emailLabel: string;
  emailPlaceholder: string;
  emailHelper: string;
  emailWarning: string;
  submitLabel: string;
  submittingLabel: string;
  submitSuccessToast: string;
  checks: SlotPreflightCheck[];
  rules: RichTextLine[];
  waitingTitle: string;
  waitingFallbackEta: string;
  waitingNote: string;
  completedBannerTitle: string;
  completedHeading: string;
  completedSubtitle: string;
  completedSteps: RichTextLine[];
  completedCtas: SkuCtaLink[];
}

export interface DirectAccountUiConfig {
  unusedTitle: string;
  unusedSubtitle: string;
  noticeItems: RichTextLine[];
  checkboxText: string;
  submitLabel: string;
  submittingLabel: string;
  submitCompletedToast: string;
  submitWaitingToast: string;
  waitingTitle: string;
  waitingFallbackEta: string;
  waitingNote: string;
  completedBannerTitle: string;
  credentialsHeading: string;
  copyAllToast: string;
  credentialHint: string;
  primaryCtas: SkuCtaLink[];
  guideTitle: string;
  guideSteps: RichTextLine[];
}

export interface SkuUiProfile {
  skuKey: SkuKey;
  title: string;
  shortLabel: string;
  category: SkuCategory;
  productType: ProductType;
  fulfillmentFlow: FulfillmentFlow;
  deliveryFormat: DeliveryFormat;
  adminDeliveryModeTitle: string;
  adminIssueHint: string;
  adminDeliveryLabel: string;
  adminOrderTagLabel: string;
  buyerProcessingStatusLabel: string;
  buyerWaitingStatusLabel: string;
  buyerCompletedStatusLabel: string;
  adminWaitingStatusLabel: string;
  adminCompletedStatusLabel: string;
  stepperSteps: string[];
  chibiUnusedBubble: string;
  chibiWaitingBubble: string;
  chibiCompletedBubble: string;
  courierNodes: [string, string, string];
  courierValidatingCaption: string;
  courierPurchasingCaption: string;
  courierWaitingCaption: string;
  courierWaitingPill: string;
  waitingTips: string[];
  pokeLines: string[];
  bloomTitle: string;
  bloomSub: string;
  manualRefreshCompletedToast: string;
  slotConfig?: SlotUiConfig;
  directConfig?: DirectAccountUiConfig;
}

const GOOGLE_ULTRA_TEA_TIPS = [
  "邮箱已提交，正在排队拉进家庭组，不用重复操作",
  "一般 3-7 小时发邀请，最晚 24 小时；关掉页面也会继续排",
  "发出邀请后页面会自动变绿，记得看收件箱和垃圾箱",
];

const GOOGLE_ULTRA_POKE_LINES = [
  "别急呀，小蝶正替你盯着队列进度呢",
  "去喝口水歇会儿，进度到了会自动刷新",
  "紫蝶信使正在穿梭加速中，很快就好",
  "关掉页面也不会掉队，忙完回来看就可以",
  "收到你的戳戳啦，好运和进组通知都在路上",
];

const GENERIC_SLOT_POKE_LINES = [
  "别急呀，小蝶正替你盯着开通进度呢",
  "去喝口水歇会儿，邀请发出后页面会自动刷新",
  "紫蝶信使正在穿梭跟进中，请耐心等待",
  "关掉页面也不会掉队，忙完回来看就可以",
  "收到你的戳戳啦，官方邀请邮件正在路上",
];

function makeGmailDirectConfig(opts: {
  subtitle: string;
  detailNotice: RichTextLine;
  has2fa?: boolean;
  formatText?: string;
  guideExtra?: RichTextLine;
}): DirectAccountUiConfig {
  const has2fa = Boolean(opts.has2fa);
  const formatText =
    opts.formatText ||
    (has2fa ? "账号邮箱 | 登录密码 | 32 位 2FA 密钥（部分批次含辅助邮箱）" : "账号邮箱 | 登录密码");

  const primaryCtas: SkuCtaLink[] = [
    {
      label: "去 Gmail 官方登录 (mail.google.com)",
      url: "https://mail.google.com",
      variant: "primary",
    },
    ...(has2fa
      ? [
          {
            label: "打开 2FA 取码工具 (2fa.live)",
            url: "https://2fa.live",
            variant: "secondary" as const,
          },
        ]
      : []),
  ];

  const securityOrderText = has2fa
    ? "登出陌生设备 → 换辅助邮箱 → 用「更改身份验证器应用」换 2FA（勿先删旧或关闭）→ 绑手机 → 最后改密码"
    : "登出陌生设备 → 绑定/换辅助邮箱 → 用「更改身份验证器应用」换或绑定 2FA（勿先删旧或关闭）→ 绑手机 → 最后改密码";

  return {
    unusedTitle: "确认提货获取 Gmail 账号",
    unusedSubtitle: opts.subtitle,
    noticeItems: [
      opts.detailNotice,
      ...(has2fa
        ? [
            {
              lead: "老号 2FA 与辅助邮箱验证：",
              text: "本款 201X–202X 老号附带 32 位 2FA 密钥（部分批次含辅助邮箱）。若提示双重验证，请选「Google 身份验证器应用」并用 ",
              linkLabel: "2fa.live",
              linkUrl: "https://2fa.live",
              tail: " 粘贴密钥取末 6 位数字（勿点 g.co/sc）；若提示辅助邮箱验证，选「确认辅助邮箱」直接填入（无需辅邮密码）。",
            },
          ]
        : []),
      {
        lead: "先稳用 3–7 天再改安全项：",
        text: "可选先去 ",
        linkLabel: "gmailcheck.com",
        linkUrl: "https://gmailcheck.com",
        tail: `（仅输邮箱无需密码）验活，再在 24 小时内用固定地区干净网络（推荐浏览器无痕窗口）登录 mail.google.com。固定同一地区网络与设备稳用（单环境建议 ≤3 个号），满 3–7 天后再按顺序操作：${securityOrderText}。`,
      },
      {
        lead: "24h 首登质保与风控区分：",
        text: "24 小时内未登录前验活异常、首登密码错或停用，请立刻停手截屏并复制排查凭证找客服换新；首登成功即质保结束。登录或使用中遇扫码/手机验证/尝试过多等谷歌风控切勿连点，可换干净网络或用手机 Google App 相机（Lens）扫码处理。",
      },
    ],
    checkboxText:
      "我已了解 24 小时首登质保与先稳用 3–7 天再改安全项规则，确认立即提货（一经出号不支持无理由退换）",
    submitLabel: "确认提货 · 立即获取账号",
    submittingLabel: "正在秒发出号，请稍等…",
    submitCompletedToast: has2fa
      ? "提货成功，账号密码与 2FA 密钥已在页面显示！"
      : "提货成功，完整账号密码已在页面显示！",
    submitWaitingToast: "订单已受理，请稍候自动出号。",
    waitingTitle: "正在等待账号出货",
    waitingFallbackEta: `现货秒发，一般数秒内自动显示（${formatText}）。`,
    waitingNote: "如果长时间未刷新，可以点下方按钮手动查一次最新状态。",
    completedBannerTitle: "已出号，请 24h 内首登验号（先稳用再改密）",
    credentialsHeading: "你的专属账号信息",
    copyAllToast: "已复制全部账号信息",
    credentialHint: `交付格式：${formatText}。点击右侧按钮可逐项复制，建议截图或妥善保存本页信息。`,
    primaryCtas,
    guideTitle: "接下来怎么首登与稳用？",
    guideSteps: [
      {
        lead: "可选先验活再首登：",
        text: "可先去 ",
        linkLabel: "gmailcheck.com",
        linkUrl: "https://gmailcheck.com",
        tail: "（仅输邮箱无需密码）验活，确认正常后再进入下一步登录。",
      },
      {
        lead: "固定干净网络首登：",
        text: "24 小时内用固定地区干净网络（推荐浏览器无痕窗口）打开 ",
        linkLabel: "mail.google.com",
        linkUrl: "https://mail.google.com",
        tail: "，依次粘贴上方账号邮箱与登录密码；如弹出「是否本人操作」请点「是的，是我」。",
      },
      ...(has2fa
        ? [
            {
              lead: "老号 2FA / 辅助邮箱验证：",
              text: "若提示双重验证，请选「Google 身份验证器应用」并将上方 32 位 2FA 密钥粘贴到 ",
              linkLabel: "2fa.live",
              linkUrl: "https://2fa.live",
              tail: " 取末 6 位数字（勿点 g.co/sc）；若提示辅助邮箱验证，选「确认辅助邮箱」直接填入（无需辅邮密码）。",
            },
          ]
        : []),
      ...(opts.guideExtra ? [opts.guideExtra] : []),
      {
        lead: "先稳用 3–7 天再改安全项：",
        text: `固定同一地区网络与设备（单环境建议 ≤3 个号），满 3–7 天后再按顺序操作：${securityOrderText}。`,
      },
      {
        lead: "24h 首登质保与风控区分：",
        text: "24 小时内未登录前验活异常、首登密码错或停用，请立刻停手截屏并复制下方排查凭证找客服换新；首登成功即质保结束；登录或使用中遇扫码/手机/尝试过多等谷歌风控切勿连点，可换干净网络或用手机 Google App 相机（Lens）扫码处理。",
      },
    ],
  };
}

function makeChatGptDirectConfig(isPro100: boolean): DirectAccountUiConfig {
  return {
    unusedTitle: isPro100 ? "确认提货 · 进入 24h 配号" : "确认提货获取成品账号",
    unusedSubtitle: isPro100
      ? "本商品为 24 小时内人工配号，提交后排队发货，配好后本页自动展示账号密码与登录方式。"
      : "现货秒发，点击确认后一般数秒内自动展示完整账号密码与登录指引。",
    noticeItems: [
      isPro100
        ? {
            lead: "24 小时人工配号 + 7 天双保：",
            text: "提交后预计 24 小时内配号完成；7 天内如出现掉订阅或账号不可用，支持联系客服核实处理。",
          }
        : {
            lead: "30 天双保：",
            text: "支持 30 天内掉订阅或账号不可用售后；使用过程中请遵守以下规则以保障账号稳定。",
          },
      {
        lead: "请勿在第三方中转/共享平台登录：",
        text: "请仅通过 ChatGPT 官网或官方 App 正常自用，避免接入 9Router 等聚合转发工具，同时不要随意更换账号绑定邮箱。",
      },
      {
        lead: "若页面返回含 2FA 密钥：",
        text: "可使用 ",
        linkLabel: "2fa.live",
        linkUrl: "https://2fa.live",
        tail: " 或任意 Authenticator 应用输入密钥获取 6 位一次性验证码。",
      },
    ],
    checkboxText: isPro100
      ? "我已了解 24 小时配号时效与 7 天保修规则，确认提交配号"
      : "我已了解账号使用与 30 天保修规则，确认立即提货（一经出号不支持无理由退换）",
    submitLabel: isPro100 ? "确认提交 · 进入 24h 配号" : "确认提货 · 立即获取账号",
    submittingLabel: isPro100 ? "正在提交配号，请稍等…" : "正在秒发出号，请稍等…",
    submitCompletedToast: "提货成功，完整账号密码已在页面显示！",
    submitWaitingToast: "配号申请已提交，预计 24 小时内出号，请保存本页链接。",
    waitingTitle: isPro100 ? "正在 24 小时人工配号中" : "正在等待账号出货",
    waitingFallbackEta: isPro100
      ? "正在 24 小时人工配号中，配好后本页将自动展示账号密码与 2FA 信息。"
      : "现货秒发，一般数秒内自动显示账号密码。",
    waitingNote: "关掉页面也不会掉队，随时回到本页都能查到最新状态。",
    completedBannerTitle: "已出号，请按下方指引登录",
    credentialsHeading: "你的专属账号信息",
    copyAllToast: "已复制全部账号信息",
    credentialHint:
      "点击右侧按钮可逐项复制，建议截图或妥善保存本页信息（若邮箱里带有「+」号，它是完整邮箱地址的一部分，请勿删改）。",
    primaryCtas: [
      { label: "去 ChatGPT 官网登录", url: "https://chatgpt.com", variant: "primary" },
      { label: "打开 2FA 取码工具 (2fa.live)", url: "https://2fa.live", variant: "secondary" },
    ],
    guideTitle: "接下来怎么登录？",
    guideSteps: [
      {
        text: "打开 ",
        linkLabel: "chatgpt.com",
        linkUrl: "https://chatgpt.com",
        tail: "，依次粘贴上方账号邮箱与登录密码（邮箱含「+」号时请原样完整复制）。",
      },
      {
        text: "如果提示输入 6 位双重验证码（2FA），把上方「双重验证 / 2FA 密钥」粘贴到 ",
        linkLabel: "2fa.live",
        linkUrl: "https://2fa.live",
        tail: " 即可立刻生成实时验证码。",
      },
      {
        lead: "使用提醒：",
        text: "请保持单人正常使用，不要修改账号绑定邮箱，不要接入第三方共享转发平台。",
      },
      {
        lead: isPro100 ? "7 天双保：" : "30 天双保：",
        text: "质保期内如遇掉订阅或账号异常，请截图并复制下方信息联系客服核实处理。",
      },
    ],
  };
}

function makeClaudeVip2Profile(skuKey: "claude_api_10m" | "claude_api_50m", quota: "10M" | "50M"): SkuUiProfile {
  return {
    skuKey,
    title: `Claude API ${quota} 额度（1个月全保·VIP2秒发）`,
    shortLabel: `Claude API ${quota}`,
    category: "claude_api",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "api_relay",
    adminDeliveryModeTitle: "API 额度秒发（VIP2）",
    adminIssueHint: `Claude API ${quota} 额度（VIP2 线路，api.nghimmo.com，30 天全保），买家打开链接点确认即可秒发 API 兑换码 / 密钥。`,
    adminDeliveryLabel: "交付 API 凭据",
    adminOrderTagLabel: "API",
    buyerProcessingStatusLabel: "正在发放 API 凭据",
    buyerWaitingStatusLabel: "等待发放 API 凭据",
    buyerCompletedStatusLabel: "API 凭据已发出",
    adminWaitingStatusLabel: "等待发放 API",
    adminCompletedStatusLabel: "已发 API 完成",
    stepperSteps: ["核对兑换码", "获取凭据", "兑换使用"],
    chibiUnusedBubble: "点一下确认就能秒领 Claude API 额度哦",
    chibiWaitingBubble: "正在为你自动提取 API 兑换凭据，稍等几秒就好",
    chibiCompletedBubble: "API 凭据已经领好啦，去兑换页启用吧",
    courierNodes: ["核对兑换码", "自动发码", "提取 API 凭据"],
    courierValidatingCaption: "正在核对兑换码，马上发放 API 凭据…",
    courierPurchasingCaption: "正在自动提取 API 兑换码与密钥，一般数秒内完成…",
    courierWaitingCaption: "系统已受理订单，正在等待 API 凭据返回，完成后本页自动展示",
    courierWaitingPill: "等待发放中",
    waitingTips: [
      "正在自动提取 Claude API 兑换凭据，请稍候片刻",
      "完成后页面会自动刷新并显示可一键复制的凭据",
      "关掉页面也不会丢进度，随时回来都能看到",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "API 额度凭据已就绪！",
    bloomSub: "已自动发放，正在为你展开兑换码与 VIP2 使用入口…",
    manualRefreshCompletedToast: "API 凭据已就绪，请按页面步骤兑换使用！",
    directConfig: {
      unusedTitle: `确认提货获取 Claude API ${quota} 额度`,
      unusedSubtitle: "VIP2 线路现货秒发，点击确认后一般数秒内自动展示兑换码或密钥。",
      noticeItems: [
        {
          lead: "VIP2 专属平台兑换：",
          text: "拿到凭据后请前往 ",
          linkLabel: "api.nghimmo.com/redeem",
          linkUrl: "https://api.nghimmo.com/redeem",
          tail: " 完成充值或兑换，并可在检测页查看剩余额度。",
        },
        {
          lead: "支持全系 Claude 模型：",
          text: "可用 Opus / Sonnet / Haiku 等常用 Claude 模型，额度有效期 30 天。",
        },
        {
          lead: "30 天全保说明：",
          text: "30 天内如遇密钥无法使用，将按剩余未使用的 Token 额度为您核实处理售后。",
        },
      ],
      checkboxText: "我已了解 VIP2 平台兑换方式与 30 天保修说明，确认立即提货",
      submitLabel: "确认提货 · 立即获取凭据",
      submittingLabel: "正在秒发 API 凭据，请稍等…",
      submitCompletedToast: "提货成功，Claude API 凭据已在页面显示！",
      submitWaitingToast: "订单已受理，请稍候自动发放凭据。",
      waitingTitle: "正在等待 API 凭据发放",
      waitingFallbackEta: "现货秒发，一般数秒内自动显示 API 兑换码 / 密钥（api.nghimmo.com）。",
      waitingNote: "如果长时间未刷新，可以点下方按钮手动刷新一次状态。",
      completedBannerTitle: "API 凭据已发出，请前往 VIP2 平台兑换使用",
      credentialsHeading: "你的 Claude API 凭据（VIP2）",
      copyAllToast: "已复制全部 API 凭据",
      credentialHint: "点击右侧按钮可逐项复制；如凭据包含网址，可直接点击「打开链接」。",
      primaryCtas: [
        {
          label: "去兑换 / 充值 (api.nghimmo.com/redeem)",
          url: "https://api.nghimmo.com/redeem",
          variant: "primary",
        },
        {
          label: "查询额度 / 检测 Key (api.nghimmo.com/check)",
          url: "https://api.nghimmo.com/check",
          variant: "secondary",
        },
      ],
      guideTitle: "接下来怎么兑换与配置？",
      guideSteps: [
        {
          text: "打开 VIP2 兑换页 ",
          linkLabel: "api.nghimmo.com/redeem",
          linkUrl: "https://api.nghimmo.com/redeem",
          tail: "，按页面提示输入上方兑换码 / Key 完成额度到账。",
        },
        {
          text: "随时可在 ",
          linkLabel: "api.nghimmo.com/check",
          linkUrl: "https://api.nghimmo.com/check",
          tail: " 检查当前 Key 状态与剩余 Token 额度。",
        },
        {
          lead: "30 天全保：",
          text: "质保期内如出现密钥异常或失效，请携带检测截图与下方订单信息联系客服，按未使用额度处理。",
        },
      ],
    },
  };
}

function makeClaudeVip3Profile(skuKey: "claude_api_100m" | "claude_api_200m", quota: "100M" | "200M"): SkuUiProfile {
  return {
    skuKey,
    title: `Claude API ${quota} 额度（1个月全保·VIP3秒发）`,
    shortLabel: `Claude API ${quota}`,
    category: "claude_api",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "api_relay",
    adminDeliveryModeTitle: "API 额度秒发（VIP3）",
    adminIssueHint: `Claude API ${quota} 额度（VIP3 线路，redeem.teamsoclo.site 换 Key，Base URL gpt.teamsoclo.site，30 天全保），买家点确认秒发 CDK。`,
    adminDeliveryLabel: "交付 API 凭据",
    adminOrderTagLabel: "API",
    buyerProcessingStatusLabel: "正在发放 API 凭据",
    buyerWaitingStatusLabel: "等待发放 API 凭据",
    buyerCompletedStatusLabel: "API 凭据已发出",
    adminWaitingStatusLabel: "等待发放 API",
    adminCompletedStatusLabel: "已发 API 完成",
    stepperSteps: ["核对兑换码", "获取 CDK", "换 Key 使用"],
    chibiUnusedBubble: "点一下确认就能秒领 VIP3 Claude API 额度哦",
    chibiWaitingBubble: "正在为你自动提取 API CDK，稍等几秒就好",
    chibiCompletedBubble: "CDK 已经领好啦，去换取 API Key 就能直接用",
    courierNodes: ["核对兑换码", "自动发码", "提取 CDK 凭据"],
    courierValidatingCaption: "正在核对兑换码，马上发放 CDK 凭据…",
    courierPurchasingCaption: "正在自动提取 VIP3 CDK / API 密钥，一般数秒内完成…",
    courierWaitingCaption: "系统已受理订单，正在等待 CDK 返回，完成后本页自动展示",
    courierWaitingPill: "等待发放中",
    waitingTips: [
      "正在自动提取 VIP3 Claude API 凭据，请稍候片刻",
      "完成后页面会自动刷新并显示兑换入口与 Base URL",
      "关掉页面也不会丢进度，随时回来都能看到",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "API 额度凭据已就绪！",
    bloomSub: "已自动发放，正在为你展开 CDK 与 VIP3 换 Key 入口…",
    manualRefreshCompletedToast: "API 凭据已就绪，请前往 VIP3 页面兑换 API Key！",
    directConfig: {
      unusedTitle: `确认提货获取 Claude API ${quota} 额度`,
      unusedSubtitle: "VIP3 线路现货秒发，提货后获得 CDK，在兑换页换成 API Key 即可配置使用。",
      noticeItems: [
        {
          lead: "先换 Key 再配置 Base URL：",
          text: "拿到 CDK 后请打开 ",
          linkLabel: "redeem.teamsoclo.site",
          linkUrl: "https://redeem.teamsoclo.site",
          tail: " 将 CDK 兑换成 API Key，接口地址（Base URL）填写 https://gpt.teamsoclo.site/。",
        },
        {
          lead: "支持全系 Claude 模型：",
          text: "支持 Opus / Sonnet / Haiku 全系模型，额度有效期 30 天。",
        },
        {
          lead: "30 天全保说明：",
          text: "30 天内如遇密钥无法使用，将按剩余未使用的额度为您核实处理售后。",
        },
      ],
      checkboxText: "我已了解 VIP3 换 Key 步骤与 30 天保修说明，确认立即提货",
      submitLabel: "确认提货 · 立即获取凭据",
      submittingLabel: "正在秒发 CDK 凭据，请稍等…",
      submitCompletedToast: "提货成功，VIP3 CDK 凭据已在页面显示！",
      submitWaitingToast: "订单已受理，请稍候自动发放凭据。",
      waitingTitle: "正在等待 API 凭据发放",
      waitingFallbackEta: "现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site）。",
      waitingNote: "如果长时间未刷新，可以点下方按钮手动刷新一次状态。",
      completedBannerTitle: "CDK 已发出，请按下方两步兑换并配置使用",
      credentialsHeading: "你的 Claude API 凭据（VIP3）",
      copyAllToast: "已复制全部 API 凭据",
      credentialHint: "点击右侧按钮可逐项复制；Base URL 固定为 https://gpt.teamsoclo.site/。",
      primaryCtas: [
        {
          label: "去把 CDK 换成 API Key (redeem.teamsoclo.site)",
          url: "https://redeem.teamsoclo.site",
          variant: "primary",
        },
        {
          label: "打开 VIP3 接口/查额页 (gpt.teamsoclo.site)",
          url: "https://gpt.teamsoclo.site/",
          variant: "secondary",
        },
      ],
      guideTitle: "接下来怎么兑换与配置？",
      guideSteps: [
        {
          lead: "第 1 步（换取 API Key）：",
          text: "打开 ",
          linkLabel: "redeem.teamsoclo.site",
          linkUrl: "https://redeem.teamsoclo.site",
          tail: "，粘贴上方 CDK 即可生成你的专属 API Key，请妥善保存。",
        },
        {
          lead: "第 2 步（配置接口地址）：",
          text: "在客户端中将 Base URL 设为 ",
          linkLabel: "https://gpt.teamsoclo.site/",
          linkUrl: "https://gpt.teamsoclo.site/",
          tail: "，填入刚换好的 API Key 即可调用 Claude 全系模型。",
        },
        {
          lead: "查询额度与售后：",
          text: "可在 ",
          linkLabel: "gpt.teamsoclo.site/check",
          linkUrl: "https://gpt.teamsoclo.site/check",
          tail: " 查询剩余额度；30 天内如遇异常，请带截图联系客服按剩余额度处理。",
        },
      ],
    },
  };
}

function makeElevenLabsProfile(
  skuKey: "elevenlabs_131k" | "elevenlabs_300k" | "elevenlabs_1m",
  credits: "131K" | "300K" | "1M"
): SkuUiProfile {
  return {
    skuKey,
    title: `ElevenLabs 语音 ${credits} 积分（Vibi.Pro兑换·永不过期）`,
    shortLabel: `ElevenLabs ${credits}`,
    category: "voice_ai",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "voucher",
    adminDeliveryModeTitle: "Vibi.Pro 激活码秒发",
    adminIssueHint: `ElevenLabs ${credits} 语音积分（Vibi.Pro 合作平台激活码，非官网直充，积分永久不过期，激活后不支持退换），买家点确认即可秒发。`,
    adminDeliveryLabel: "交付激活码",
    adminOrderTagLabel: "券码",
    buyerProcessingStatusLabel: "正在发放激活码",
    buyerWaitingStatusLabel: "等待发放激活码",
    buyerCompletedStatusLabel: "激活码已发出",
    adminWaitingStatusLabel: "等待发激活码",
    adminCompletedStatusLabel: "已发激活码完成",
    stepperSteps: ["核对兑换码", "获取激活码", "前往 Vibi.Pro 兑换"],
    chibiUnusedBubble: "先确认使用平台是 Vibi.Pro，点确认即可秒领激活码",
    chibiWaitingBubble: "正在为你提取 Vibi.Pro 语音积分激活码，稍等几秒就好",
    chibiCompletedBubble: "激活码已就绪！登录 Vibi.Pro 就能兑换永久积分",
    courierNodes: ["核对兑换码", "自动发码", "提取激活码"],
    courierValidatingCaption: "正在核对兑换码，马上发放 Vibi.Pro 激活码…",
    courierPurchasingCaption: "正在自动提取 Vibi.Pro 积分激活码，一般数秒内完成…",
    courierWaitingCaption: "系统已受理订单，正在等待激活码返回，完成后本页自动展示",
    courierWaitingPill: "等待发码中",
    waitingTips: [
      "正在自动提取 Vibi.Pro 积分激活码，请稍候片刻",
      "完成后页面会自动刷新并显示一键复制按钮与平台入口",
      "积分兑换到账户后永久不过期，月底不会清零",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "Vibi.Pro 激活码已就绪！",
    bloomSub: "已自动发放，请前往 vibi.pro 兑换您的永久语音积分…",
    manualRefreshCompletedToast: "激活码已就绪，请前往 Vibi.Pro 完成兑换！",
    directConfig: {
      unusedTitle: `确认提货获取 ${credits} 语音积分激活码`,
      unusedSubtitle: "现货秒发 Vibi.Pro 平台一次性积分激活码，兑换后积分永久不过期。",
      noticeItems: [
        {
          lead: "使用平台说明（请先确认）：",
          text: "本商品为合作聚合平台 ",
          linkLabel: "Vibi.Pro (vibi.pro)",
          linkUrl: "https://vibi.pro",
          tail: " 的语音积分激活码，平台直连 ElevenLabs 与 MiniMax 官方语音模型，并非 ElevenLabs 官网（elevenlabs.io）直充。",
        },
        {
          lead: "积分永久不过期：",
          text: "兑换入账后的剩余积分永久保存在你的 Vibi.Pro 账户中，月底不清零，按需随时使用。",
        },
        {
          lead: "一次性激活提醒：",
          text: "每枚激活码仅可使用一次，兑换前请先核对已登录的 Vibi.Pro 账号；激活成功后不支持退换或转移至其他账户。如遇无法激活、入账积分异常或平台故障，我们将全程协助处理。",
        },
      ],
      checkboxText:
        "我已知晓本商品在 Vibi.Pro（直连 ElevenLabs / MiniMax）兑换而非 ElevenLabs 官网直充，且激活后不可退换",
      submitLabel: "确认提货 · 立即获取激活码",
      submittingLabel: "正在秒发激活码，请稍等…",
      submitCompletedToast: "提货成功，Vibi.Pro 激活码已在页面显示！",
      submitWaitingToast: "订单已受理，请稍候自动发放激活码。",
      waitingTitle: "正在等待激活码发放",
      waitingFallbackEta: "现货秒发，一般数秒内自动显示 Vibi.Pro 激活码（积分永久不过期）。",
      waitingNote: "如果长时间未刷新，可以点下方按钮手动刷新一次状态。",
      completedBannerTitle: "激活码已发出，请前往 Vibi.Pro 兑换使用",
      credentialsHeading: "你的 Vibi.Pro 语音积分激活码",
      copyAllToast: "已复制激活码信息",
      credentialHint: "每枚激活码仅可使用一次，兑换前请确认已登录正确的 Vibi.Pro 账号。",
      primaryCtas: [
        {
          label: "前往 Vibi.Pro 兑换与生成语音 (vibi.pro)",
          url: "https://vibi.pro",
          variant: "primary",
        },
      ],
      guideTitle: "接下来怎么激活与使用？",
      guideSteps: [
        {
          lead: "第 1 步（登录平台）：",
          text: "打开合作平台 ",
          linkLabel: "https://vibi.pro",
          linkUrl: "https://vibi.pro",
          tail: " 并登录你自己的 Vibi.Pro 账号（请勿在 elevenlabs.io 官网输入）。",
        },
        {
          lead: "第 2 步（输入激活码）：",
          text: "在账户兑换入口粘贴上方激活码，确认兑换后积分立即到账，可直接调用 ElevenLabs 与 MiniMax 语音模型。",
        },
        {
          lead: "积分与售后保障：",
          text: "入账积分永久不过期；激活成功后不支持退换或转移。若遇到无法激活、积分数量有误或系统故障，请截图联系客服协助处理。",
        },
      ],
    },
  };
}

export const SKU_PROFILES: Record<SkuKey, SkuUiProfile> = {
  ultra_shared_slot: {
    skuKey: "ultra_shared_slot",
    title: "Google Ultra x20 共享车位",
    shortLabel: "共享车位",
    category: "google_ultra",
    productType: "slot",
    fulfillmentFlow: "google_ultra_slot",
    deliveryFormat: "slot_invite",
    adminDeliveryModeTitle: "共享车位（排队拉进家庭组）",
    adminIssueHint:
      "买家打开提货链接后填写自己的 Gmail，系统自动校验并排队发 Google 家庭组邀请（一般 3-7 小时，最晚 24 小时）。",
    adminDeliveryLabel: "收邀请邮箱",
    adminOrderTagLabel: "车位",
    buyerProcessingStatusLabel: "正在核对并排队",
    buyerWaitingStatusLabel: "排队拉人中",
    buyerCompletedStatusLabel: "已发邀请，去邮箱点加入",
    adminWaitingStatusLabel: "排队拉人中",
    adminCompletedStatusLabel: "已完成",
    stepperSteps: ["核对邮箱", "排队拉人", "进组完成"],
    chibiUnusedBubble: "核对好邮箱再提交，我会帮你紧盯进度",
    chibiWaitingBubble: "正在排队拉进家庭组，关掉页面也不会掉队哦",
    chibiCompletedBubble: "邀请发出来啦，快去邮箱点一下加入！",
    courierNodes: ["核对兑换码", "提交排队", "等待发邀请"],
    courierValidatingCaption: "正在核对兑换码并安排排队，马上就好",
    courierPurchasingCaption: "正在提交家庭组排队请求，马上就好",
    courierWaitingCaption: "已进入家庭组排队队列，一般 3-7 小时发邀请，最晚 24 小时",
    courierWaitingPill: "排队拉人中",
    waitingTips: GOOGLE_ULTRA_TEA_TIPS,
    pokeLines: GOOGLE_ULTRA_POKE_LINES,
    bloomTitle: "家庭组邀请已发出！",
    bloomSub: "已送到，马上为你打开查收操作说明…",
    manualRefreshCompletedToast: "家庭组邀请发出来了！快去邮箱查收吧。",
  },

  ultra_shared_slot_random: {
    skuKey: "ultra_shared_slot_random",
    title: "Google Ultra x20 共享车位（随机积分）",
    shortLabel: "共享车位（随机积分）",
    category: "google_ultra",
    productType: "slot",
    fulfillmentFlow: "google_ultra_slot",
    deliveryFormat: "slot_invite",
    adminDeliveryModeTitle: "共享车位 · 随机积分（排队拉进家庭组）",
    adminIssueHint:
      "买家填写 Gmail 排队拉入 Google 家庭组（随机积分版本，与 0 积分版本各自独立配额）。",
    adminDeliveryLabel: "收邀请邮箱",
    adminOrderTagLabel: "车位",
    buyerProcessingStatusLabel: "正在核对并排队",
    buyerWaitingStatusLabel: "排队拉人中",
    buyerCompletedStatusLabel: "已发邀请，去邮箱点加入",
    adminWaitingStatusLabel: "排队拉人中",
    adminCompletedStatusLabel: "已完成",
    stepperSteps: ["核对邮箱", "排队拉人", "进组完成"],
    chibiUnusedBubble: "核对好邮箱再提交，我会帮你紧盯进度",
    chibiWaitingBubble: "正在排队拉进家庭组，关掉页面也不会掉队哦",
    chibiCompletedBubble: "邀请发出来啦，快去邮箱点一下加入！",
    courierNodes: ["核对兑换码", "提交排队", "等待发邀请"],
    courierValidatingCaption: "正在核对兑换码并安排排队，马上就好",
    courierPurchasingCaption: "正在提交家庭组排队请求，马上就好",
    courierWaitingCaption: "已进入家庭组排队队列，一般 3-7 小时发邀请，最晚 24 小时",
    courierWaitingPill: "排队拉人中",
    waitingTips: GOOGLE_ULTRA_TEA_TIPS,
    pokeLines: GOOGLE_ULTRA_POKE_LINES,
    bloomTitle: "家庭组邀请已发出！",
    bloomSub: "已送到，马上为你打开查收操作说明…",
    manualRefreshCompletedToast: "家庭组邀请发出来了！快去邮箱查收吧。",
  },

  ultra_exclusive_slot: {
    skuKey: "ultra_exclusive_slot",
    title: "Google Ultra x20 全额独享席位（Antigravity专用·30天保）",
    shortLabel: "Ultra全额独享席位",
    category: "google_ultra",
    productType: "slot",
    fulfillmentFlow: "google_ultra_slot",
    deliveryFormat: "slot_invite",
    adminDeliveryModeTitle: "全额独享席位 · Antigravity专用（排队发家庭组邀请）",
    adminIssueHint:
      "买家填写自己的 Gmail 排队接收家庭组邀请，100% 独享整组 Ultra x20 满血配额（仅限 Antigravity 使用，请勿启动 VEO3 / Google Flow；个人 Gmail 换绑支持费 38 元/次）。",
    adminDeliveryLabel: "收邀请邮箱",
    adminOrderTagLabel: "独享席位",
    buyerProcessingStatusLabel: "正在核对并排队",
    buyerWaitingStatusLabel: "排队发邀请中",
    buyerCompletedStatusLabel: "已发邀请，去邮箱点加入",
    adminWaitingStatusLabel: "排队发邀请中",
    adminCompletedStatusLabel: "已完成",
    stepperSteps: ["核对邮箱", "排队发邀请", "进组完成"],
    chibiUnusedBubble: "100% 独享整组 Antigravity 配额，核对好规则和邮箱再提交哦",
    chibiWaitingBubble: "正在为你排队发家庭组邀请，关掉页面也不会掉队哦",
    chibiCompletedBubble: "邀请发出来啦，进组后记得只在 Antigravity 里用哦！",
    courierNodes: ["核对兑换码", "提交排队", "等待发邀请"],
    courierValidatingCaption: "正在核对兑换码并安排排队，马上就好",
    courierPurchasingCaption: "正在提交独享席位排队请求，马上就好",
    courierWaitingCaption: "已进入家庭组排队队列，一般 3-7 小时发邀请，最晚 24 小时",
    courierWaitingPill: "排队发邀请中",
    waitingTips: GOOGLE_ULTRA_TEA_TIPS,
    pokeLines: GOOGLE_ULTRA_POKE_LINES,
    bloomTitle: "家庭组邀请已发出！",
    bloomSub: "已送到，马上为你打开查收操作说明…",
    manualRefreshCompletedToast: "家庭组邀请发出来了！快去邮箱查收吧。",
  },

  ultra_exclusive_admin: {
    skuKey: "ultra_exclusive_admin",
    title: "Google Ultra x20 独享整组（管理员版）",
    shortLabel: "独享整组",
    category: "google_ultra",
    productType: "account",
    fulfillmentFlow: "exclusive_admin",
    deliveryFormat: "store_email",
    adminDeliveryModeTitle: "独享整组（秒发商店邮箱）",
    adminIssueHint:
      "买家点击提货后会获得独立会员邮箱，需建好 Google 家庭组拉入该邮箱，并回填主邮箱登记质保排队。",
    adminDeliveryLabel: "商店套餐邮箱",
    adminOrderTagLabel: "商店号",
    buyerProcessingStatusLabel: "正在获取商店邮箱",
    buyerWaitingStatusLabel: "等待分配商店邮箱",
    buyerCompletedStatusLabel: "已完成",
    adminWaitingStatusLabel: "等待分配商店邮箱",
    adminCompletedStatusLabel: "已完成",
    stepperSteps: ["核对准备", "拿会员邮箱", "建组登记排队", "生效享质保"],
    chibiUnusedBubble: "独享整组秒拿会员邮箱，还能再拉 4 位家人！",
    chibiWaitingBubble: "正在分配独立会员邮箱，关掉页面也不会掉队哦",
    chibiCompletedBubble: "独享保修已登记，可以安心使用啦！",
    courierNodes: ["核对兑换码", "分配会员邮箱", "建组登记排队"],
    courierValidatingCaption: "正在核对兑换码，马上分配独立会员邮箱…",
    courierPurchasingCaption: "正在申请独立会员邮箱，请稍等片刻",
    courierWaitingCaption: "已进入分配队列，正在排队分配独立会员邮箱 · 一般 3-7 小时，最晚 24 小时",
    courierWaitingPill: "排队出号中",
    waitingTips: GOOGLE_ULTRA_TEA_TIPS,
    pokeLines: GOOGLE_ULTRA_POKE_LINES,
    bloomTitle: "独享家庭组已生效！",
    bloomSub: "会员邮箱已成功入组，现在可以正常使用会员了",
    manualRefreshCompletedToast: "状态已更新完成！",
  },

  ultra_exclusive_admin_2m: {
    skuKey: "ultra_exclusive_admin_2m",
    title: "Google Ultra x20 独享整组（2个月管理员版）",
    shortLabel: "独享整组（2个月）",
    category: "google_ultra",
    productType: "account",
    fulfillmentFlow: "exclusive_admin",
    deliveryFormat: "store_email",
    adminDeliveryModeTitle: "独享整组 · 2个月（秒发商店邮箱）",
    adminIssueHint:
      "2 个月管理员版独享整组（含 30TB 空间与每月 25,000 Flow 积分，不含 YouTube Premium），流程与 1 个月独享版一致。",
    adminDeliveryLabel: "商店套餐邮箱",
    adminOrderTagLabel: "商店号",
    buyerProcessingStatusLabel: "正在获取商店邮箱",
    buyerWaitingStatusLabel: "等待分配商店邮箱",
    buyerCompletedStatusLabel: "已完成",
    adminWaitingStatusLabel: "等待分配商店邮箱",
    adminCompletedStatusLabel: "已完成",
    stepperSteps: ["核对准备", "拿会员邮箱", "建组登记排队", "生效享质保"],
    chibiUnusedBubble: "2 个月独享整组，秒拿会员邮箱、还能拉 4 位家人！",
    chibiWaitingBubble: "正在分配独立会员邮箱，关掉页面也不会掉队哦",
    chibiCompletedBubble: "2 个月独享保修已登记，可以安心使用啦！",
    courierNodes: ["核对兑换码", "分配会员邮箱", "建组登记排队"],
    courierValidatingCaption: "正在核对兑换码，马上分配独立会员邮箱…",
    courierPurchasingCaption: "正在申请独立会员邮箱，请稍等片刻",
    courierWaitingCaption: "已进入分配队列，正在排队分配独立会员邮箱 · 一般 3-7 小时，最晚 24 小时",
    courierWaitingPill: "排队出号中",
    waitingTips: GOOGLE_ULTRA_TEA_TIPS,
    pokeLines: GOOGLE_ULTRA_POKE_LINES,
    bloomTitle: "独享家庭组已生效！",
    bloomSub: "会员邮箱已成功入组，现在可以正常使用会员了",
    manualRefreshCompletedToast: "状态已更新完成！",
  },

  gpt_plus_apple: {
    skuKey: "gpt_plus_apple",
    title: "ChatGPT Plus 成品号（iOS直充·30天双保）",
    shortLabel: "GPT Plus（iOS）",
    category: "chatgpt",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    adminDeliveryModeTitle: "成品号秒发（账号密码）",
    adminIssueHint:
      "ChatGPT Plus iOS 直充成品号（30 天双保），买家打开链接点确认后秒发账号密码与 2FA 信息。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
    stepperSteps: ["确认须知", "自动出号", "登录使用"],
    chibiUnusedBubble: "点一下确认，成品号密码马上就会出现在页面上哦",
    chibiWaitingBubble: "正在为你自动提取成品号信息，稍等几秒就好",
    chibiCompletedBubble: "账号已经出好啦，照着下方步骤登录就行！",
    courierNodes: ["核对兑换码", "自动出号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码，马上安排出号…",
    courierPurchasingCaption: "正在自动提取成品账号信息，一般数秒内完成…",
    courierWaitingCaption: "系统已受理订单，正在等待账号交付，完成后本页自动展示账密",
    courierWaitingPill: "等待出号中",
    waitingTips: [
      "正在自动提取 ChatGPT Plus 账号密码，请稍候片刻",
      "完成后页面会自动展示账号密码与 2FA 取码入口",
      "关掉页面也不会丢进度，随时回来都能看到",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已就绪！",
    bloomSub: "已出号，正在为你展开完整登录信息…",
    manualRefreshCompletedToast: "成品号已出货，完整登录信息已展示在页面中！",
    directConfig: makeChatGptDirectConfig(false),
  },

  gpt_plus_ggpay: {
    skuKey: "gpt_plus_ggpay",
    title: "ChatGPT Plus 成品号（GGPay直充·30天双保）",
    shortLabel: "GPT Plus（GGPay）",
    category: "chatgpt",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    adminDeliveryModeTitle: "成品号秒发（账号密码）",
    adminIssueHint:
      "ChatGPT Plus GGPay 直充成品号（30 天双保），买家打开链接点确认后秒发账号密码与 2FA 信息。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
    stepperSteps: ["确认须知", "自动出号", "登录使用"],
    chibiUnusedBubble: "点一下确认，成品号密码马上就会出现在页面上哦",
    chibiWaitingBubble: "正在为你自动提取成品号信息，稍等几秒就好",
    chibiCompletedBubble: "账号已经出好啦，照着下方步骤登录就行！",
    courierNodes: ["核对兑换码", "自动出号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码，马上安排出号…",
    courierPurchasingCaption: "正在自动提取成品账号信息，一般数秒内完成…",
    courierWaitingCaption: "系统已受理订单，正在等待账号交付，完成后本页自动展示账密",
    courierWaitingPill: "等待出号中",
    waitingTips: [
      "正在自动提取 ChatGPT Plus 账号密码，请稍候片刻",
      "完成后页面会自动展示账号密码与 2FA 取码入口",
      "关掉页面也不会丢进度，随时回来都能看到",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已就绪！",
    bloomSub: "已出号，正在为你展开完整登录信息…",
    manualRefreshCompletedToast: "成品号已出货，完整登录信息已展示在页面中！",
    directConfig: makeChatGptDirectConfig(false),
  },

  gpt_pro_100: {
    skuKey: "gpt_pro_100",
    title: "ChatGPT Pro 100 成品号（24h配号·7天双保）",
    shortLabel: "GPT Pro 100",
    category: "chatgpt",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    adminDeliveryModeTitle: "成品号 · 24h 人工配号",
    adminIssueHint:
      "ChatGPT Pro 100 成品号（24 小时内人工配号，7 天双保），提交后由系统自动轮询上游并回显账密。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    buyerProcessingStatusLabel: "正在提交配号",
    buyerWaitingStatusLabel: "24h 人工配号中",
    buyerCompletedStatusLabel: "已出号，直接登录",
    adminWaitingStatusLabel: "24h 人工配号中",
    adminCompletedStatusLabel: "已出号完成",
    stepperSteps: ["确认须知", "24h 人工配号", "登录使用"],
    chibiUnusedBubble: "ChatGPT Pro 100 提交后 24 小时内完成配号哦",
    chibiWaitingBubble: "已进入 24 小时人工配号队列，配好后本页自动显示账密",
    chibiCompletedBubble: "Pro 100 账号配好啦，照着下方步骤登录就行！",
    courierNodes: ["核对兑换码", "24h人工配号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码，马上提交配号…",
    courierPurchasingCaption: "正在提交配号订单，请稍候片刻…",
    courierWaitingCaption: "已进入 24 小时人工配号队列，配好后本页自动显示完整账密，关掉页面也不掉队",
    courierWaitingPill: "24h 配号中",
    waitingTips: [
      "已进入 24 小时人工配号队列，配好后本页自动刷新展示账密",
      "关掉页面也不会掉队，随时重新打开本链接就能查看",
      "配号完成后记得及时保存登录信息与 2FA 密钥",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已就绪！",
    bloomSub: "已配号完成，正在为你展开完整登录信息…",
    manualRefreshCompletedToast: "成品号已出货，完整登录信息已展示在页面中！",
    directConfig: makeChatGptDirectConfig(true),
  },

  gmail_ytb_trial: {
    skuKey: "gmail_ytb_trial",
    title: "Gmail 稳定号（含YTB试用·24h首登保）",
    shortLabel: "Gmail（含YTB试用）",
    category: "gmail",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    adminDeliveryModeTitle: "成品号秒发（账号密码）",
    adminIssueHint:
      "Gmail 稳定号（含 YouTube 试用资格，纯 邮箱|密码，24h 首登保），买家点击确认即可秒发邮箱与密码。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
    stepperSteps: ["确认须知", "自动出号", "首登稳用"],
    chibiUnusedBubble: "点一下确认，马上秒发你的专属 Gmail 账号",
    chibiWaitingBubble: "正在为你自动提取 Gmail 账号信息，稍等几秒就好",
    chibiCompletedBubble: "Gmail 账号出好啦，24 小时内首登验号，先稳用 3–7 天再改安全项哦",
    courierNodes: ["核对兑换码", "自动出号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码，马上安排出号…",
    courierPurchasingCaption: "正在自动提取 Gmail 账号信息，一般数秒内完成…",
    courierWaitingCaption: "系统已受理订单，正在等待账号交付，完成后本页自动展示账密",
    courierWaitingPill: "等待出号中",
    waitingTips: [
      "正在自动提取 Gmail 账号信息（邮箱|密码），请稍候片刻",
      "拿到账号后请 24 小时内首登验号，先稳用 3–7 天再按序改安全项",
      "关掉页面也不会丢进度，随时回来都能看到",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已就绪！",
    bloomSub: "已出号，正在为你展开 Gmail 登录信息…",
    manualRefreshCompletedToast: "Gmail 账号已出货，请 24 小时内首登验号（先稳用再改密）！",
    directConfig: makeGmailDirectConfig({
      subtitle: "现货秒发含 YouTube 试用资格的 Gmail 稳定号（纯 邮箱|密码），24 小时首登保修。",
      formatText: "账号邮箱 | 登录密码",
      detailNotice: {
        lead: "账号特点：",
        text: "独立 Gmail 稳定号，含 YouTube 试用资格；交付格式为纯 账号邮箱 | 登录密码（不含辅助邮箱与 2FA，稳用 3–7 天后自行绑定）。",
      },
    }),
  },

  gmail_new_recovery: {
    skuKey: "gmail_new_recovery",
    title: "Gmail 独立新号（全设备可登·24h首登保）",
    shortLabel: "Gmail（独立新号）",
    category: "gmail",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    adminDeliveryModeTitle: "成品号秒发（账号密码）",
    adminIssueHint:
      "Gmail 独立新号（手工精养 7-15 天·全设备可登·格式 邮箱|密码·24h 首登保），买家点确认秒发。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
    stepperSteps: ["确认须知", "自动出号", "首登稳用"],
    chibiUnusedBubble: "手工精养 7-15 天·全设备可登，点确认立刻秒发",
    chibiWaitingBubble: "正在为你自动提取 Gmail 独立新号，稍等几秒就好",
    chibiCompletedBubble: "Gmail 新号出好啦，24 小时内首登验号，先稳用 3–7 天再改安全项哦",
    courierNodes: ["核对兑换码", "自动出号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码，马上安排出号…",
    courierPurchasingCaption: "正在自动提取 Gmail 独立新号，一般数秒内完成…",
    courierWaitingCaption: "系统已受理订单，正在等待账号交付，完成后本页自动展示账密",
    courierWaitingPill: "等待出号中",
    waitingTips: [
      "正在自动提取 Gmail 独立新号（邮箱|密码），请稍候片刻",
      "拿到账号后请 24 小时内首登验号，先稳用 3–7 天再按序改安全项",
      "关掉页面也不会丢进度，随时回来都能看到",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已就绪！",
    bloomSub: "已出号，正在为你展开 Gmail 登录信息…",
    manualRefreshCompletedToast: "Gmail 独立新号已出货，请 24 小时内首登验号（先稳用再改密）！",
    directConfig: makeGmailDirectConfig({
      subtitle: "手工精养 7-15 天 · 全设备可登 · 纯 账号邮箱 | 登录密码 · 24h 首登保。",
      formatText: "账号邮箱 | 登录密码",
      detailNotice: {
        lead: "手工精养 7-15 天 · 全设备可登：",
        text: "交付格式为纯 账号邮箱 | 登录密码（不含辅助邮箱与 2FA，稳用 3–7 天后自行绑定），支持手机与电脑全设备直接登录。",
      },
    }),
  },

  gmail_multi_trial: {
    skuKey: "gmail_multi_trial",
    title: "Gmail 稳定号（多订阅试用·24h首登保）",
    shortLabel: "Gmail（多试用）",
    category: "gmail",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    adminDeliveryModeTitle: "成品号秒发（账号密码）",
    adminIssueHint:
      "Gmail 稳定号（无隐藏手机号·多订阅试用资格·纯 邮箱|密码·24h 首登保），买家点确认后秒发邮箱与密码。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
    stepperSteps: ["确认须知", "自动出号", "首登稳用"],
    chibiUnusedBubble: "无隐藏手机号·多平台试用，点确认马上秒发",
    chibiWaitingBubble: "正在为你自动提取 Gmail 账号信息，稍等几秒就好",
    chibiCompletedBubble: "Gmail 账号出好啦，24 小时内首登验号，先稳用 3–7 天再改安全项哦",
    courierNodes: ["核对兑换码", "自动出号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码，马上安排出号…",
    courierPurchasingCaption: "正在自动提取 Gmail 账号信息，一般数秒内完成…",
    courierWaitingCaption: "系统已受理订单，正在等待账号交付，完成后本页自动展示账密",
    courierWaitingPill: "等待出号中",
    waitingTips: [
      "正在自动提取 Gmail 账号信息（邮箱|密码），请稍候片刻",
      "拿到账号后请 24 小时内首登验号，先稳用 3–7 天再按序改安全项",
      "关掉页面也不会丢进度，随时回来都能看到",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已就绪！",
    bloomSub: "已出号，正在为你展开 Gmail 登录信息…",
    manualRefreshCompletedToast: "Gmail 账号已出货，请 24 小时内首登验号（先稳用再改密）！",
    directConfig: makeGmailDirectConfig({
      subtitle: "现货秒发多平台订阅试用 Gmail 稳定号（无隐藏手机号 · 纯 邮箱|密码），24 小时首登保修。",
      formatText: "账号邮箱 | 登录密码",
      detailNotice: {
        lead: "无隐藏手机号 · 多平台试用：",
        text: "独立 Gmail 稳定号，无隐藏手机号、含多平台试用资格；交付格式为纯 账号邮箱 | 登录密码（不含辅助邮箱与 2FA，稳用 3–7 天后自行绑定）。",
      },
    }),
  },

  gmail_old_ytb_trial: {
    skuKey: "gmail_old_ytb_trial",
    title: "Gmail 老号 201X-202X（含YTB试用·24h首登保）",
    shortLabel: "Gmail（老号YTB）",
    category: "gmail",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    adminDeliveryModeTitle: "成品号秒发（账密 + 2FA）",
    adminIssueHint:
      "Gmail 老号（201X-202X 年份，含 YouTube 试用与 32 位 2FA 密钥，部分批次含辅助邮箱，24h 首登保），买家点确认后秒发。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
    stepperSteps: ["确认须知", "自动出号", "首登稳用"],
    chibiUnusedBubble: "201X–202X 年份老号附带 2FA，点确认马上秒发",
    chibiWaitingBubble: "正在为你自动提取 Gmail 老号与 2FA 密钥，稍等几秒就好",
    chibiCompletedBubble: "Gmail 老号出好啦，24 小时内首登验号，先稳用 3–7 天再改安全项哦",
    courierNodes: ["核对兑换码", "自动出号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码，马上安排出号…",
    courierPurchasingCaption: "正在自动提取 Gmail 老号信息，一般数秒内完成…",
    courierWaitingCaption: "系统已受理订单，正在等待账号交付，完成后本页自动展示账密",
    courierWaitingPill: "等待出号中",
    waitingTips: [
      "正在自动提取 Gmail 老号信息（含 2FA 密钥），请稍候片刻",
      "拿到账号后请 24 小时内首登验号，先稳用 3–7 天再按序改安全项",
      "关掉页面也不会丢进度，随时回来都能看到",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已就绪！",
    bloomSub: "已出号，正在为你展开 Gmail 老号登录信息…",
    manualRefreshCompletedToast: "Gmail 老号已出货，请 24 小时内首登验号（先稳用再改密）！",
    directConfig: makeGmailDirectConfig({
      has2fa: true,
      formatText: "账号邮箱 | 登录密码 | 32 位 2FA 密钥（部分批次含辅助邮箱）",
      subtitle: "现货秒发 201X–202X 年份 Gmail 老号（含 YouTube 试用与 2FA 密钥），24 小时首登保修。",
      detailNotice: {
        lead: "老号特点：",
        text: "201X–202X 年份注册老号，权重更稳、含 YouTube 试用资格，附带 32 位 2FA 密钥（部分批次含辅助邮箱）。",
      },
    }),
  },

  capcut_pro_30d: {
    skuKey: "capcut_pro_30d",
    title: "CapCut Pro 成品号（30天全保·个人版）",
    shortLabel: "CapCut Pro 30天",
    category: "creative",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    adminDeliveryModeTitle: "成品号秒发（账号密码）",
    adminIssueHint:
      "CapCut Pro 30 天个人版成品号（限 1 台手机 + 1 台电脑登录，30 天全保），买家点确认后秒发账号密码。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
    stepperSteps: ["确认须知", "自动出号", "登录使用"],
    chibiUnusedBubble: "记得仅限 1 台手机 + 1 台电脑登录哦，点确认即可秒发",
    chibiWaitingBubble: "正在为你自动提取 CapCut Pro 成品号，稍等几秒就好",
    chibiCompletedBubble: "CapCut Pro 账号出好啦，打开新版客户端就能登！",
    courierNodes: ["核对兑换码", "自动出号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码，马上安排出号…",
    courierPurchasingCaption: "正在自动提取 CapCut Pro 成品账号，一般数秒内完成…",
    courierWaitingCaption: "系统已受理订单，正在等待账号交付，完成后本页自动展示账密",
    courierWaitingPill: "等待出号中",
    waitingTips: [
      "正在自动提取 CapCut Pro 账号密码，请稍候片刻",
      "登录前建议先把 CapCut 国际版更新到最新版本",
      "请固定在 1 台手机 + 1 台电脑使用，避免频繁换设备登录",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已就绪！",
    bloomSub: "已出号，正在为你展开 CapCut Pro 登录信息…",
    manualRefreshCompletedToast: "CapCut Pro 账号已出货，请按页面指引登录！",
    directConfig: {
      unusedTitle: "确认提货获取 CapCut Pro 账号",
      unusedSubtitle: "现货秒发个人版成品号，仅限 1 台手机 + 1 台电脑登录，30 天全保。",
      noticeItems: [
        {
          lead: "设备数量限制（请务必留意）：",
          text: "本账号仅限 1 台手机 + 1 台电脑登录，不可两台手机或两台电脑同时登录，也请避免频繁退出重登，以免触发官方「登录过于频繁」限制。",
        },
        {
          lead: "登录前请更新客户端：",
          text: "请确认使用海外版 CapCut（非国内剪映），并在登录前更新至最新版客户端，或前往 ",
          linkLabel: "capcut.com",
          linkUrl: "https://www.capcut.com",
          tail: " 使用。",
        },
        {
          lead: "30 天全保范围：",
          text: "质保期内如 Pro 会员权益异常掉落，请截图联系客服核实处理；因超出设备数或频繁登录导致的提示不在保修范围内。",
        },
      ],
      checkboxText: "我已了解仅限 1 台手机 + 1 台电脑登录及 30 天保修规则，确认立即提货",
      submitLabel: "确认提货 · 立即获取账号",
      submittingLabel: "正在秒发出号，请稍等…",
      submitCompletedToast: "提货成功，CapCut Pro 账号密码已在页面显示！",
      submitWaitingToast: "订单已受理，请稍候自动出号。",
      waitingTitle: "正在等待 CapCut Pro 账号出货",
      waitingFallbackEta: "现货秒发，一般数秒内自动显示账号密码（限 1 台手机 + 1 台电脑登录）。",
      waitingNote: "如果长时间未刷新，可以点下方按钮手动刷新一次状态。",
      completedBannerTitle: "已出号，请使用最新版 CapCut 登录",
      credentialsHeading: "你的 CapCut Pro 个人版账号",
      copyAllToast: "已复制全部账号信息",
      credentialHint: "点击右侧按钮可逐项复制，请固定在 1 台手机 + 1 台电脑上登录使用。",
      primaryCtas: [
        {
          label: "去 CapCut 官网 / 网页版 (capcut.com)",
          url: "https://www.capcut.com",
          variant: "primary",
        },
      ],
      guideTitle: "接下来怎么登录？",
      guideSteps: [
        {
          lead: "先更新至最新版：",
          text: "打开海外版 CapCut 客户端或访问 ",
          linkLabel: "capcut.com",
          linkUrl: "https://www.capcut.com",
          tail: "，选择「邮箱登录」，粘贴上方邮箱与密码即可使用 Pro 功能。",
        },
        {
          lead: "限 1 手机 + 1 电脑：",
          text: "请保持仅在 1 台手机 + 1 台电脑登录，不要在两台手机或两台电脑同时登，也不要共享给他人。",
        },
        {
          lead: "30 天全保售后：",
          text: "使用期间如遇 Pro 套餐掉落，请截图并复制下方信息联系客服核实处理。",
        },
      ],
    },
  },

  canva_pro_1m: {
    skuKey: "canva_pro_1m",
    title: "Canva Pro 可画团队席位（1个月全保·秒发链接）",
    shortLabel: "Canva Pro 1月",
    category: "creative",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "invite_link",
    adminDeliveryModeTitle: "一次性邀请链接秒发",
    adminIssueHint:
      "Canva Pro 1 个月全保（一次性团队加入链接），买家点确认后秒发链接，先登自己 Canva 账号再点击即可开通。",
    adminDeliveryLabel: "交付加入链接",
    adminOrderTagLabel: "链接",
    buyerProcessingStatusLabel: "正在生成加入链接",
    buyerWaitingStatusLabel: "等待发放加入链接",
    buyerCompletedStatusLabel: "加入链接已发出",
    adminWaitingStatusLabel: "等待发链接",
    adminCompletedStatusLabel: "已发链接完成",
    stepperSteps: ["确认须知", "秒发链接", "点击开通 Pro"],
    chibiUnusedBubble: "提货后秒发一次性团队链接，用你自己的 Canva 账号就能开通！",
    chibiWaitingBubble: "正在为你自动提取 Canva Pro 团队加入链接，马上就好",
    chibiCompletedBubble: "加入链接已就绪，先登自己 Canva 再点一下即可变 Pro！",
    courierNodes: ["核对兑换码", "秒发链接", "提取加入链接"],
    courierValidatingCaption: "正在核对兑换码，马上生成 Canva 加入链接…",
    courierPurchasingCaption: "正在自动提取一次性团队加入链接，一般数秒内完成…",
    courierWaitingCaption: "系统已受理订单，正在等待加入链接返回，完成后本页自动展示",
    courierWaitingPill: "等待发链接",
    waitingTips: [
      "正在自动提取 Canva Pro 团队加入链接，请稍候片刻",
      "领取前可以先在浏览器里登录好你自己的 Canva 账号",
      "每条链接仅可使用一次，加入后立刻享有 Pro 权益",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "加入链接已就绪！",
    bloomSub: "先登录自己的 Canva 账号，再点「打开链接」即可开通 Pro…",
    manualRefreshCompletedToast: "Canva Pro 加入链接已就绪，点击即可开通！",
    directConfig: {
      unusedTitle: "确认提货获取 Canva Pro 加入链接",
      unusedSubtitle: "现货秒发一次性团队加入链接，直接开通在你自己的 Canva 账号上，30 天全保。",
      noticeItems: [
        {
          lead: "先登自己的 Canva 账号：",
          text: "请先在浏览器打开 ",
          linkLabel: "canva.com",
          linkUrl: "https://www.canva.com/",
          tail: " 登录你本人要开通的 Canva 账号，再点击本页发放的加入链接。",
        },
        {
          lead: "每条链接仅用一次：",
          text: "一次性团队链接点击加入后即绑定当前登录的 Canva 账号，请勿转发他人，避免误绑错账号。",
        },
        {
          lead: "30 天全保：",
          text: "1 个月内如遇团队掉 Pro，请截图联系客服协助补发新链接。",
        },
      ],
      checkboxText: "我已确认将先登录自己的 Canva 账号再使用一次性链接，确认立即提货",
      submitLabel: "确认提货 · 立即获取链接",
      submittingLabel: "正在秒发加入链接，请稍等…",
      submitCompletedToast: "提货成功，Canva Pro 团队加入链接已在页面显示！",
      submitWaitingToast: "订单已受理，请稍候自动发放链接。",
      waitingTitle: "正在等待 Canva Pro 链接发放",
      waitingFallbackEta: "现货秒发，一般数秒内自动显示一次性加入链接，点击即可开通 Pro。",
      waitingNote: "如果长时间未刷新，可以点下方按钮手动刷新一次状态。",
      completedBannerTitle: "加入链接已发出，点下方按钮直接开通 Pro",
      credentialsHeading: "你的 Canva Pro 一次性加入链接",
      copyAllToast: "已复制 Canva 加入链接",
      credentialHint: "点击右侧「打开链接」可直接跳转加入团队，也可复制链接到已登录 Canva 的浏览器中打开。",
      primaryCtas: [
        {
          label: "先去登录 Canva 官网 (canva.com)",
          url: "https://www.canva.com/",
          variant: "primary",
        },
      ],
      guideTitle: "接下来怎么开通 Pro？",
      guideSteps: [
        {
          lead: "第 1 步（先登录自己的账号）：",
          text: "在同一浏览器先打开 ",
          linkLabel: "www.canva.com",
          linkUrl: "https://www.canva.com/",
          tail: " 并确认已登录你准备开通 Pro 的 Canva 账号。",
        },
        {
          lead: "第 2 步（点击加入链接）：",
          text: "回到本页点击上方链接旁的「打开链接」（或复制粘贴到浏览器地址栏），确认加入团队即可立刻使用 Pro 功能。",
        },
        {
          lead: "使用提醒与售后：",
          text: "每条链接仅可使用一次；若 30 天内出现掉 Pro 或链接无法加入，请截图联系客服处理。",
        },
      ],
    },
  },

  gpt_business_slot_1m: {
    skuKey: "gpt_business_slot_1m",
    title: "ChatGPT Business 独享席位（1个月全保·自己邮箱）",
    shortLabel: "GPT Business 席位",
    category: "chatgpt",
    productType: "slot",
    fulfillmentFlow: "generic_slot",
    deliveryFormat: "slot_invite",
    adminDeliveryModeTitle: "官方邮箱邀请席位（24h 内开通）",
    adminIssueHint:
      "ChatGPT Business 独享席位（接受任意常用邮箱，提交后排队发官方 Workspace 邀请，最晚 24 小时开通，30 天全保）。",
    adminDeliveryLabel: "收邀请邮箱",
    adminOrderTagLabel: "席位",
    buyerProcessingStatusLabel: "正在提交开通申请",
    buyerWaitingStatusLabel: "排队发邀请中",
    buyerCompletedStatusLabel: "官方邀请已发出",
    adminWaitingStatusLabel: "排队发邀请中",
    adminCompletedStatusLabel: "已完成",
    stepperSteps: ["填写邮箱", "排队发邀请", "接受邀请使用"],
    chibiUnusedBubble: "填写你平时登 ChatGPT 的邮箱（不限 Gmail），最晚 24 小时开通！",
    chibiWaitingBubble: "正在排队发送 ChatGPT Business 官方邀请，关掉页面也会继续处理",
    chibiCompletedBubble: "官方邀请发出去啦，快去邮箱点 Join 就能用独享空间！",
    courierNodes: ["核对兑换码", "提交邮箱", "排队发邀请"],
    courierValidatingCaption: "正在核对兑换码与邮箱信息，马上安排排队…",
    courierPurchasingCaption: "正在向官方渠道提交 ChatGPT Business 席位申请…",
    courierWaitingCaption: "已进入开通队列，最晚 24 小时内发送官方 Workspace 邀请邮件到你的邮箱",
    courierWaitingPill: "排队发邀请中",
    waitingTips: [
      "你的邮箱已提交，正在排队发送 ChatGPT Business 官方邀请邮件",
      "最晚 24 小时内开通独享 Workspace，关掉页面也会继续处理",
      "邀请发出后页面会自动变绿，记得同时留意收件箱与垃圾箱",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "官方邀请已发出！",
    bloomSub: "请打开邮箱查收 ChatGPT Business 邀请邮件并点击加入…",
    manualRefreshCompletedToast: "ChatGPT Business 官方邀请已发出！快去邮箱查收吧。",
    slotConfig: {
      heading: "填写要开通 ChatGPT Business 的邮箱",
      subtitle: "支持任意常用邮箱（不限 Gmail），系统将向该邮箱发送官方独享 Workspace 邀请。",
      emailLabel: "接收邀请的 ChatGPT 邮箱（任意常用邮箱均可）",
      emailPlaceholder: "例如：yourname@example.com",
      emailHelper: "请填写你可以正常收邮件、用于登录 chatgpt.com 的个人邮箱，不要求必须是 Gmail。",
      emailWarning:
        "请仔细核对邮箱拼写！提交后将进入 24 小时开通队列；如不慎填错邮箱或遇到异常，请在提交后 24 小时内联系客服核实处理。",
      submitLabel: "确认邮箱 · 提交开通申请",
      submittingLabel: "正在提交开通申请，请稍等…",
      submitSuccessToast: "邮箱已提交！最晚 24 小时内将发送官方邀请到你的邮箱。",
      checks: [
        {
          id: "valid_email",
          lead: "邮箱可正常收信并登录 ChatGPT：",
          text: "任意常用邮箱均可使用（不限 Gmail），建议确保该邮箱收件正常，方便接收官方邀请邮件。",
        },
        {
          id: "sla_and_error",
          lead: "开通时效与错填处理：",
          text: "提交后排队向所填邮箱发送官方邀请，最晚 24 小时内开通独享 Workspace；若填错邮箱或未收到邀请，支持 24 小时内联系客服核实处理。",
        },
        {
          id: "warranty_scope",
          lead: "30 天全保说明：",
          text: "质保覆盖 30 天内账号实际异常或封禁（请带错误截图联系核实）；正常使用达到官方速率上限时需等待重置，不支持为绕过额度限制而随意更换账号。",
        },
      ],
      rules: [
        {
          lead: "独享私密空间：",
          text: "开通后在你自己的 ChatGPT 账号下启用全新独立的 Business Workspace，数据独立保存。",
        },
        {
          lead: "查收邀请邮件：",
          text: "开通完成后会收到主题包含「Invitation to join ChatGPT Business」的官方邮件，点 Join 即可加入。",
        },
        {
          lead: "使用提醒：",
          text: "加入后请勿自行退出工作区，也不要将账号分享给多人同时使用。",
        },
      ],
      waitingTitle: "正在排队发送 ChatGPT Business 官方邀请",
      waitingFallbackEta: "提交后排队发邀请到您的邮箱，最晚 24 小时内开通独享 Workspace。",
      waitingNote: "关掉页面也不会掉队，开通后本页会自动变绿提示，您也可以随时回来刷新查看。",
      completedBannerTitle: "ChatGPT Business 官方邀请已发出",
      completedHeading: "去邮箱点一下加入，马上开始使用",
      completedSubtitle: "邀请邮件已发送到你刚才提交的邮箱，请按下面 3 步完成激活：",
      completedSteps: [
        {
          lead: "第 1 步（查收邮件）：",
          text: "打开你提交的邮箱（收件箱、垃圾箱或推广分类都看一眼），找到来自 OpenAI / ChatGPT 的「Invitation to join ChatGPT Business」邮件。",
        },
        {
          lead: "第 2 步（点击加入）：",
          text: "点击邮件里的 Join 按钮，用同一个邮箱登录 ",
          linkLabel: "chatgpt.com",
          linkUrl: "https://chatgpt.com",
          tail: "。",
        },
        {
          lead: "第 3 步（切换工作区）：",
          text: "登录后在页面左上角或个人菜单中选择新加入的 Business 工作区，即可开始使用；如 30 天内出现账号实际异常，请带错误截图联系客服处理。",
        },
      ],
      completedCtas: [
        { label: "打开 ChatGPT 官网 (chatgpt.com)", url: "https://chatgpt.com", variant: "primary" },
      ],
    },
  },

  adobe_cc_account_1m: {
    skuKey: "adobe_cc_account_1m",
    title: "Adobe Creative Cloud 全套成品号（1个月全保·100GB）",
    shortLabel: "Adobe 全套成品号",
    category: "creative",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "adobe_3field",
    adminDeliveryModeTitle: "成品号秒发（3 段 Adobe 凭据）",
    adminIssueHint:
      "Adobe CC 全套 1 个月成品号（100GB 云存储，交付 账号邮箱|邮箱密码|Adobe密码，限 2 台设备，请勿改绑定邮箱，30 天全保）。",
    adminDeliveryLabel: "交付 Adobe 账号",
    adminOrderTagLabel: "成品",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
    stepperSteps: ["确认须知", "自动出号", "登录 Adobe"],
    chibiUnusedBubble: "现货秒发 3 段凭据（含 100GB 云空间），点确认立刻领取！",
    chibiWaitingBubble: "正在为你自动提取 Adobe Creative Cloud 凭据，稍等几秒就好",
    chibiCompletedBubble: "Adobe 账号出好啦，注意区分「邮箱密码」和「Adobe 登录密码」哦",
    courierNodes: ["核对兑换码", "自动出号", "提取 3 段凭据"],
    courierValidatingCaption: "正在核对兑换码，马上安排出号…",
    courierPurchasingCaption: "正在自动提取 Adobe 3 段凭据，一般数秒内完成…",
    courierWaitingCaption: "系统已受理订单，正在等待 Adobe 凭据交付，完成后本页自动展示",
    courierWaitingPill: "等待出号中",
    waitingTips: [
      "正在自动提取 Adobe Creative Cloud 3 段凭据，请稍候片刻",
      "交付包含：账号邮箱、邮箱密码与 Adobe 登录密码，请注意区分使用",
      "最多支持 2 台设备登录，含 100GB 云存储空间",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "Adobe 账号已就绪！",
    bloomSub: "已出号，正在为你展开 3 段登录凭据与使用指引…",
    manualRefreshCompletedToast: "Adobe 成品号已出货，请按页面指引登录！",
    directConfig: {
      unusedTitle: "确认提货获取 Adobe Creative Cloud 成品号",
      unusedSubtitle: "现货秒发正版个人号（含 100GB 云存储），交付 3 段凭据，限 2 台设备，30 天全保。",
      noticeItems: [
        {
          lead: "3 段凭据说明：",
          text: "提货后将展示「账号邮箱 / 邮箱密码 / Adobe 登录密码」3 段信息。登录 Creative Cloud 请使用「账号邮箱 + Adobe 登录密码」，如需收取验证码再用邮箱密码登录对应邮箱。",
        },
        {
          lead: "设备与云空间：",
          text: "包含 Creative Cloud 全套应用与 100GB 云存储，最多同时在 2 台设备上登录使用。",
        },
        {
          lead: "账号安全与 30 天全保：",
          text: "可以自行修改 Adobe 登录密码，但请勿修改账号绑定邮箱（更改绑定邮箱将无法核验售后）；30 天内如遇套餐异常掉落，支持联系客服换号补足剩余天数。",
        },
      ],
      checkboxText: "我已了解 3 段凭据用途、限 2 台设备及勿改绑定邮箱的保修说明，确认立即提货",
      submitLabel: "确认提货 · 立即获取账号",
      submittingLabel: "正在秒发出号，请稍等…",
      submitCompletedToast: "提货成功，Adobe 3 段凭据已在页面显示！",
      submitWaitingToast: "订单已受理，请稍候自动出号。",
      waitingTitle: "正在等待 Adobe 账号出货",
      waitingFallbackEta: "现货秒发，一般数秒内自动显示邮箱与 Adobe 登录凭据（限 2 设备）。",
      waitingNote: "如果长时间未刷新，可以点下方按钮手动刷新一次状态。",
      completedBannerTitle: "已出号，请使用「Adobe 登录密码」登录 Creative Cloud",
      credentialsHeading: "你的 Adobe Creative Cloud 3 段凭据",
      copyAllToast: "已复制全部 Adobe 凭据",
      credentialHint:
        "登录 Adobe 时请使用「账号邮箱 + Adobe 登录密码」；「邮箱密码」仅用于必要时登录邮箱查收验证码。",
      primaryCtas: [
        {
          label: "去 Adobe 账号中心登录 (account.adobe.com)",
          url: "https://account.adobe.com/",
          variant: "primary",
        },
      ],
      guideTitle: "接下来怎么登录与安装应用？",
      guideSteps: [
        {
          lead: "第 1 步（登录官网或桌面端）：",
          text: "打开 ",
          linkLabel: "account.adobe.com",
          linkUrl: "https://account.adobe.com/",
          tail: " 或 Adobe Creative Cloud 桌面客户端，输入上方「账号邮箱」与「Adobe 登录密码」。",
        },
        {
          lead: "第 2 步（下载全套应用）：",
          text: "登录后可正常安装使用 Photoshop、Premiere Pro、Illustrator、After Effects 等全套应用，并享有 100GB 云存储。",
        },
        {
          lead: "使用提醒与 30 天全保：",
          text: "最多在 2 台设备登录；可修改 Adobe 登录密码，请勿修改账号绑定邮箱。30 天内若套餐异常掉落，请截图联系客服为您补号续用剩余时间。",
        },
      ],
    },
  },

  adobe_cc_slot_1m: {
    skuKey: "adobe_cc_slot_1m",
    title: "Adobe Creative Cloud 全套席位（1个月全保·自己邮箱直充）",
    shortLabel: "Adobe 全套席位",
    category: "creative",
    productType: "slot",
    fulfillmentFlow: "generic_slot",
    deliveryFormat: "slot_invite",
    adminDeliveryModeTitle: "官方团队邀请席位（支持自助换组）",
    adminIssueHint:
      "Adobe CC 全套官方团队席位（买家填自己的 Adobe 账号邮箱，不限 Gmail，含 AI 积分，支持 reseller.ado-besoft.com/status 自助状态/换组，30 天全保）。",
    adminDeliveryLabel: "Adobe 邮箱",
    adminOrderTagLabel: "席位",
    buyerProcessingStatusLabel: "正在提交开通申请",
    buyerWaitingStatusLabel: "排队拉入团队中",
    buyerCompletedStatusLabel: "团队邀请已发出",
    adminWaitingStatusLabel: "排队发邀请中",
    adminCompletedStatusLabel: "已完成",
    stepperSteps: ["填写 Adobe 邮箱", "排队拉入团队", "接受邀请使用"],
    chibiUnusedBubble: "填你自己的 Adobe 邮箱（任意邮箱均可），含 AI 积分还支持自助换组！",
    chibiWaitingBubble: "正在排队拉入 Adobe 官方团队，关掉页面也会继续处理哦",
    chibiCompletedBubble: "官方团队邀请发出啦，去邮箱点加入后重登 Adobe 就能用！",
    courierNodes: ["核对兑换码", "提交邮箱", "排队拉入团队"],
    courierValidatingCaption: "正在核对兑换码与 Adobe 邮箱，马上安排排队…",
    courierPurchasingCaption: "正在提交 Adobe Creative Cloud 官方团队邀请申请…",
    courierWaitingCaption: "已进入拉队队列，最晚 24 小时内发送 Adobe 官方团队邀请到你的邮箱",
    courierWaitingPill: "排队拉队中",
    waitingTips: [
      "你的 Adobe 邮箱已提交，正在排队拉入官方团队",
      "最晚 24 小时内发送官方邀请邮件，关掉页面也会继续处理",
      "使用中如遇团队切换需求，可通过专属自助状态页一键切换",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "Adobe 团队邀请已发出！",
    bloomSub: "请打开邮箱接受官方团队邀请，或登录 Adobe 切换新团队…",
    manualRefreshCompletedToast: "Adobe 官方团队邀请已发出！请前往邮箱查收并登录使用。",
    slotConfig: {
      heading: "填写你的 Adobe 账号邮箱",
      subtitle: "支持任意常用邮箱（不限 Gmail），通过官方团队邀请开通 Creative Cloud 全套应用与 AI 积分。",
      emailLabel: "你的 Adobe 账号邮箱（任意邮箱均可）",
      emailPlaceholder: "例如：yourname@example.com",
      emailHelper: "请填写你登录 Adobe 官网 / Creative Cloud 客户端时使用的邮箱，不要求必须是 Gmail。",
      emailWarning: "请仔细核对 Adobe 账号邮箱拼写，提交后系统将按所填邮箱排队发起官方团队邀请。",
      submitLabel: "确认邮箱 · 提交开通申请",
      submittingLabel: "正在提交团队邀请申请，请稍等…",
      submitSuccessToast: "邮箱已提交！最晚 24 小时内将发送 Adobe 官方团队邀请。",
      checks: [
        {
          id: "adobe_email_ready",
          lead: "已确认填写自己的 Adobe 邮箱：",
          text: "任意常用邮箱均可（不限 Gmail），若尚未注册 Adobe 账号，可先用该邮箱前往 ",
          linkLabel: "account.adobe.com",
          linkUrl: "https://account.adobe.com/",
          tail: " 免费注册后再接受团队邀请。",
        },
        {
          id: "team_invite_eta",
          lead: "官方团队邀请时效：",
          text: "提交后排队拉入 Adobe 官方团队，最晚 24 小时内发出邀请邮件，支持后续续费，包含全套正版应用与 AI 积分。",
        },
        {
          id: "self_service_switch",
          lead: "30 天全保 · 支持自助换组：",
          text: "使用期间如果遇到团队状态异常，可随时访问 ",
          linkLabel: "reseller.ado-besoft.com/status",
          linkUrl: "https://reseller.ado-besoft.com/status",
          tail: " 输入邮箱自助切换至活跃组织，也随时可以联系客服协助。",
        },
      ],
      rules: [
        {
          lead: "正版全套 + AI 积分：",
          text: "直接开通在你自己的 Adobe 账号上，包含 Photoshop、Premiere、Illustrator 等全套应用与生成式 AI 积分。",
        },
        {
          lead: "查收邀请并切换档案：",
          text: "收到 Adobe 官方团队邀请邮件后点击接受，在客户端退出重新登录并选择对应的团队配置即可生效。",
        },
        {
          lead: "自助状态查询与换组：",
          text: "建议收藏 ",
          linkLabel: "reseller.ado-besoft.com/status",
          linkUrl: "https://reseller.ado-besoft.com/status",
          tail: "，如遇团队掉线可输入邮箱一键切换到活跃团队。",
        },
      ],
      waitingTitle: "正在排队拉入 Adobe 官方团队",
      waitingFallbackEta: "提交您的 Adobe 邮箱后排队拉入官方团队，最晚 24 小时内发邀请邮件。",
      waitingNote: "关掉页面也不会掉队，发出邀请后本页会自动变绿提示，随时回来刷新就能看到最新状态。",
      completedBannerTitle: "Adobe 官方团队邀请已发出",
      completedHeading: "去邮箱接受邀请，登录并选择新团队即可使用",
      completedSubtitle: "邀请邮件已发送到你提交的 Adobe 邮箱，请按下面步骤完成启用：",
      completedSteps: [
        {
          lead: "第 1 步（接受团队邀请）：",
          text: "打开你的邮箱（留意收件箱和垃圾箱），找到来自 Adobe 的团队邀请邮件并点击加入。",
        },
        {
          lead: "第 2 步（重新登录选团队）：",
          text: "打开 ",
          linkLabel: "account.adobe.com",
          linkUrl: "https://account.adobe.com/",
          tail: " 或 Creative Cloud 客户端，如之前已登录请先退出再重登，并在弹窗中选择新加入的团队配置。",
        },
        {
          lead: "第 3 步（30 天自助换组保障）：",
          text: "如后续出现团队状态异常，打开 ",
          linkLabel: "reseller.ado-besoft.com/status",
          linkUrl: "https://reseller.ado-besoft.com/status",
          tail: " 输入邮箱 → 点击「切换到活跃组织」→ 等待拉入新团队 → 退出重新登录并选择新团队即可恢复。",
        },
      ],
      completedCtas: [
        {
          label: "打开 Adobe 账号中心 (account.adobe.com)",
          url: "https://account.adobe.com/",
          variant: "primary",
        },
        {
          label: "自助查状态 / 换组 (reseller.ado-besoft.com/status)",
          url: "https://reseller.ado-besoft.com/status",
          variant: "secondary",
        },
      ],
    },
  },

  claude_api_10m: makeClaudeVip2Profile("claude_api_10m", "10M"),
  claude_api_50m: makeClaudeVip2Profile("claude_api_50m", "50M"),
  claude_api_100m: makeClaudeVip3Profile("claude_api_100m", "100M"),
  claude_api_200m: makeClaudeVip3Profile("claude_api_200m", "200M"),
  elevenlabs_131k: makeElevenLabsProfile("elevenlabs_131k", "131K"),
  elevenlabs_300k: makeElevenLabsProfile("elevenlabs_300k", "300K"),
  elevenlabs_1m: makeElevenLabsProfile("elevenlabs_1m", "1M"),
};

export const ALL_SKU_KEYS: SkuKey[] = [
  "ultra_shared_slot",
  "ultra_shared_slot_random",
  "ultra_exclusive_slot",
  "ultra_exclusive_admin",
  "ultra_exclusive_admin_2m",
  "gpt_plus_apple",
  "gpt_plus_ggpay",
  "gpt_pro_100",
  "gpt_business_slot_1m",
  "gmail_ytb_trial",
  "gmail_new_recovery",
  "gmail_multi_trial",
  "gmail_old_ytb_trial",
  "capcut_pro_30d",
  "canva_pro_1m",
  "adobe_cc_account_1m",
  "adobe_cc_slot_1m",
  "claude_api_10m",
  "claude_api_50m",
  "claude_api_100m",
  "claude_api_200m",
  "elevenlabs_131k",
  "elevenlabs_300k",
  "elevenlabs_1m",
];

export function isKnownSkuKey(skuKey: string | null | undefined): skuKey is SkuKey {
  return Boolean(skuKey && skuKey in SKU_PROFILES);
}

export function resolveFulfillmentFlow(
  skuKey: SkuKey | string | null | undefined,
  productType?: ProductType | null,
  backendFlow?: FulfillmentFlow | null
): FulfillmentFlow {
  if (backendFlow) return backendFlow;
  if (isKnownSkuKey(skuKey)) {
    return SKU_PROFILES[skuKey].fulfillmentFlow;
  }
  if (productType === "slot") return "generic_slot";
  return "direct_account";
}

export function resolveDeliveryFormat(
  skuKey: SkuKey | string | null | undefined,
  productType?: ProductType | null,
  backendFormat?: DeliveryFormat | null
): DeliveryFormat {
  if (backendFormat) return backendFormat;
  if (isKnownSkuKey(skuKey)) {
    return SKU_PROFILES[skuKey].deliveryFormat;
  }
  if (productType === "slot") return "slot_invite";
  return "email_pass";
}

export function getSkuProfile(
  skuKey: SkuKey | string | null | undefined,
  productType?: ProductType | null,
  backendFlow?: FulfillmentFlow | null,
  backendFormat?: DeliveryFormat | null
): SkuUiProfile {
  if (isKnownSkuKey(skuKey)) {
    const base = SKU_PROFILES[skuKey];
    if (
      (backendFlow && backendFlow !== base.fulfillmentFlow) ||
      (backendFormat && backendFormat !== base.deliveryFormat)
    ) {
      return {
        ...base,
        fulfillmentFlow: backendFlow || base.fulfillmentFlow,
        deliveryFormat: backendFormat || base.deliveryFormat,
      };
    }
    return base;
  }

  const fallbackFlow = resolveFulfillmentFlow(skuKey, productType, backendFlow);
  const fallbackFormat = resolveDeliveryFormat(skuKey, productType, backendFormat);
  const keyText = skuKey || "unknown_sku";

  return {
    skuKey: keyText as SkuKey,
    title: keyText,
    shortLabel: keyText,
    category: "chatgpt",
    productType: productType || (fallbackFlow === "direct_account" ? "account" : "slot"),
    fulfillmentFlow: fallbackFlow,
    deliveryFormat: fallbackFormat,
    adminDeliveryModeTitle:
      fallbackFlow === "google_ultra_slot"
        ? "共享车位（排队拉进家庭组）"
        : fallbackFlow === "generic_slot"
        ? "邮箱邀请席位（Slot）"
        : fallbackFlow === "exclusive_admin"
        ? "独享整组（秒发商店邮箱）"
        : "直发交付（秒发凭据）",
    adminIssueHint: "买家打开提货链接后按页面引导完成自助提货。",
    adminDeliveryLabel: "交付内容",
    adminOrderTagLabel: fallbackFlow === "direct_account" ? "直发" : "席位",
    buyerProcessingStatusLabel: "正在处理中",
    buyerWaitingStatusLabel: fallbackFlow === "google_ultra_slot" ? "排队拉人中" : "排队处理中",
    buyerCompletedStatusLabel: "已完成",
    adminWaitingStatusLabel: fallbackFlow === "google_ultra_slot" ? "排队拉人中" : "排队处理中",
    adminCompletedStatusLabel: "已完成",
    stepperSteps: ["核对兑换码", "提交处理", "完成使用"],
    chibiUnusedBubble: "请先核对下方说明，再点击确认提货哦",
    chibiWaitingBubble: "正在为你自动跟进进度，关掉页面也不会掉队",
    chibiCompletedBubble: "已经处理完成啦，快按页面指引使用吧！",
    courierNodes: ["核对兑换码", "提交处理", "获取交付信息"],
    courierValidatingCaption: "正在核对兑换码，马上为你处理…",
    courierPurchasingCaption: "正在自动获取交付信息，请稍候片刻…",
    courierWaitingCaption: "已受理订单，完成后本页将自动展示最新内容",
    courierWaitingPill: "处理中",
    waitingTips: [
      "请求已提交，正在排队处理中，无需重复操作",
      "关掉页面也不会掉队，随时回到本页都能查看最新进度",
      "完成后页面会自动变绿并展示后续操作说明",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "交付信息已就绪！",
    bloomSub: "已处理完成，正在为你展开详细说明…",
    manualRefreshCompletedToast: "状态已更新完成！",
  };
}

export function isHttpUrl(value: string | null | undefined): boolean {
  return Boolean(value && /^https?:\/\/\S+$/i.test(value.trim()));
}
