import type { DeliveryFormat, FulfillmentFlow, ProductType, SkuKey } from "../types/api";

export type SkuCategory =
  | "google_ultra"
  | "chatgpt"
  | "ai_api"
  | "gmail"
  | "voice_ai"
  | "creative";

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
  buyerProcessingStatusLabel: string;
  buyerWaitingStatusLabel: string;
  buyerCompletedStatusLabel: string;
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

const EXCLUSIVE_ADMIN_TEA_TIPS = [
  "管理员邮箱已提交，正在安排店铺会员邮箱进组，无需重复提交",
  "关闭页面不影响排队，保存提货链接，方便回来查进度",
  "进组生效后会显示完成，也能在 Google 家庭组页面确认",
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
              text: "本款老号附带 32 位 2FA 密钥（部分批次含辅助邮箱）。若提示双重验证，请选「Google 身份验证器应用」，直接使用本页内置的实时 6 位动态码或扫码导入验证器（勿点 g.co/sc）；若提示辅助邮箱验证，选「确认辅助邮箱」直接填入（无需辅邮密码）。",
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
              text: "若提示双重验证，请选「Google 身份验证器应用」，直接点击上方本页内置的「复制 6 位验证码」或用手机身份验证器扫描本页二维码导入（勿点 g.co/sc）；若提示辅助邮箱验证，选「确认辅助邮箱」直接填入（无需辅邮密码）。",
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

function makeUltraMotherDirectConfig(): DirectAccountUiConfig {
  return {
    unusedTitle: "确认提货获取 Ultra 20X 成品母号",
    unusedSubtitle:
      "直接交付已开通 Google AI Ultra 20X 的管理员成品号，无需自备邮箱，也不用等别人发家庭组邀请。交付含管理员邮箱、密码与 2FA 密钥。",
    noticeItems: [
      {
        lead: "独享母号 · 你自己管理：",
        text: "登录母号即可查看订阅、管理家庭成员、发送邀请。独享指母号由你单独登录，不含空余席位或新增成员承诺，家庭组按当前人数交付。",
      },
      {
        lead: "交付内容与验证方式：",
        text: "上游人工现配，一般 24 小时内交付，交付格式为 管理员邮箱 | 登录密码 | 2FA 密钥。收到后请立即登录并打开 Google One 查看 Ultra 20X 套餐名称与到期时间。",
      },
      {
        lead: "30 分钟验收 · 时长与额度边界：",
        text: "交付后 30 分钟内仅核验 Ultra 20X 订阅状态；剩余订阅天数、Antigravity 额度、Veo 与 Flow 积分均以账号实时显示为准，不保证从收货日起满 30 天。",
      },
      {
        lead: "首登与账号安全：",
        text: "若提示双重验证，请选「Google 身份验证器应用」，直接使用本页内置的实时 6 位动态码或扫码导入验证器；核验通过后请尽快更改密码、2FA 与账号恢复信息。",
      },
    ],
    checkboxText:
      "我已了解交付内容、30 分钟仅核验订阅状态以及时长与额度不保的边界，确认提交配号",
    submitLabel: "确认提货 · 申请配号",
    submittingLabel: "正在提交配号申请，请稍候…",
    submitCompletedToast: "提货成功，管理员邮箱、密码与 2FA 密钥已在页面显示！",
    submitWaitingToast: "订单已受理，正在排队配号，完成后本页自动显示完整登录信息。",
    waitingTitle: "正在等待母号出货",
    waitingFallbackEta: "上游人工现配，一般 24 小时内交付账号密码与 2FA 密钥。",
    waitingNote: "如果长时间未刷新，可以点下方按钮手动查一次最新状态。",
    completedBannerTitle: "已出号，请立即登录核验 Ultra 20X 订阅",
    credentialsHeading: "你的管理员账号信息",
    copyAllToast: "已复制全部账号信息",
    credentialHint:
      "交付格式：管理员邮箱 | 登录密码 | 2FA 密钥。请在收到后 30 分钟内核对 Google One 的 Ultra 20X 套餐状态，并及时更新密码与 2FA。",
    primaryCtas: [
      {
        label: "去 Google One 查看订阅",
        url: "https://one.google.com",
        variant: "primary",
      },
    ],
    guideTitle: "接下来怎么登录与核验？",
    guideSteps: [
      {
        lead: "先核对套餐状态：",
        text: "登录后打开 ",
        linkLabel: "one.google.com",
        linkUrl: "https://one.google.com",
        tail: "，确认套餐名称为 Ultra 20X 并记录到期时间；如与描述不符，请在收到后 30 分钟内联系店铺。",
      },
      {
        lead: "双重验证怎么过：",
        text: "若提示双重验证，请选「Google 身份验证器应用」，直接点击本页内置的「复制 6 位验证码」，或用手机身份验证器扫描本页二维码导入。",
      },
      {
        lead: "核验通过后改安全项：",
        text: "确认订阅正常后，请依次执行：更换密码 → 用「更改身份验证器应用」更换 2FA → 更换账号恢复信息 → 最后绑定手机，切勿先删旧 2FA 或关闭验证。",
      },
      {
        lead: "独享使用提醒：",
        text: "母号由你单独登录使用，家庭组按当前人数交付，如需新增成员取决于空位与 Google 的邀请规则。",
      },
    ],
  };
}

type ChatGptDirectTier =
  | "plus"
  | "plus_24h"
  | "plus_king"
  | "plus_student_4m"
  | "go"
  | "pro_100"
  | "pro_100_x5"
  | "pro_200"
  | "pro_500";

function makeChatGptDirectConfig(tier: ChatGptDirectTier): DirectAccountUiConfig {
  const isPro = tier === "pro_100" || tier === "pro_100_x5" || tier === "pro_200" || tier === "pro_500";
  const isPlus24h = tier === "plus_24h";
  const isPlusKing = tier === "plus_king";
  const isPlusStudent4m = tier === "plus_student_4m";
  const isGo = tier === "go";
  const isAsync24h = isPro || isPlusStudent4m;
  const isPro100 = tier === "pro_100";
  const isPro100X5 = tier === "pro_100_x5";
  const isPro200 = tier === "pro_200";
  const isPro500 = tier === "pro_500";

  const unusedSubtitle = isPro100X5
    ? "Pro 100 经典 5X 档独享成品号（非 10X 版 · 支持常规 Codex 使用），下单确认后 24 小时内人工现配交付；交付起 7 天仅保掉订阅/包裹丢失、不保账号封禁，提交前请确认。"
    : isPro100
    ? "Pro 100 10x 升级版（额度大幅提升 · Work/Codex 无 5h 限额 · GPT-6.3 Astra & GPT-6 Pro），下单确认后 24 小时内人工现配交付，请收藏本页查收账密。"
    : isPro200
      ? "Pro 200 20x 进阶旗舰（Work/Codex 无 5h 限额 · 部分模型支持 Ultrafast 极速模式），下单确认后 24 小时内人工现配交付，请先确认 24h 套餐首登保规则再提交。"
      : isPro500
        ? "Pro 500 50x 满血顶配（个人最高周配额 · 原生全量 Ultrafast 极速模式），下单确认后 24 小时内人工现配交付，请先确认 24h 套餐首登保规则再提交。"
        : isPlus24h
          ? "特惠短保款现货秒发（支持 Codex），确认后数秒内展示账密与 2FA 密钥；首登后请立刻改绑个人登录邮箱，仅享 24 小时首登质保。"
          : isPlusKing
            ? "Gmail 一号一卡独享主力款现货秒发（30 天全保按未使用天数退款）；首登后请立即改绑个人邮箱，勿改密码与 2FA，严禁使用 Codex。"
            : isPlusStudent4m
              ? "ChatGPT Plus 学生版 4 个月套餐，下单确认后 24 小时内人工现配交付（排单中不可取消）；交付起 30 天质保，验号正常后可自行修改全部资料。"
              : isGo
                ? "ChatGPT Go 1 个月独享成品号现货秒发（支持 Codex · 30 天全保），确认后数秒内展示账密、2FA 与辅助邮箱；首登请立即改绑个人邮箱，勿改密码与 2FA。"
                : "现货秒发，点击确认后数秒内自动展示完整账号密码与 2FA 密钥，并支持在本页直接实时生成 6 位动态验证码（首登后请立即改绑个人登录邮箱，勿改密码与 2FA）。";

  const noticeItems = isPro100X5
    ? [
        {
          lead: "经典 5X 档位说明（非 10X）：",
          text: "本款为 Pro 100 应用内购买经典 5X 档，请勿与 10X 版本混淆；可用于常规 Codex 与对话功能（具体额度与可用模型以官方实时动态政策为准），不含 Ultrafast 与 API Credits。",
        },
        {
          lead: "24 小时人工现配 · 排单规则：",
          text: "提交后进入 24 小时人工现配队列（非现货秒发），排单处理中不支持中途取消，如遇缺货系统会自动全额退款。",
        },
        {
          lead: "7 天质保边界（仅保掉订阅）：",
          text: "交付起 7 天内仅保套餐掉订阅或包裹丢失，不保账号封禁、密钥异常或平台风控导致的不可用；请固定干净网络单人使用。",
        },
        {
          lead: "原资料登录 · 勿改邮箱与 2FA：",
          text: "请用提货页邮箱+密码登录（Continue with password），如附 2FA 密钥可用本页实时 6 位验证码；请勿修改登录邮箱、密码或 2FA（一经更改不再提供质保），切勿点击取消订阅并请求退款（Cancel Subscription），遇“已达到设备限制”请换浏览器重登。",
        },
      ]
    : isPro100
    ? [
        {
          lead: "10x 升级版规格说明：",
          text: "支持 GPT-6.3 Astra & GPT-6 Pro，Work / Codex 无 5 小时窗口限额（具体限额以官方实时动态政策为准）；不含 Ultrafast 及 API Credits。",
        },
        {
          lead: "24 小时人工现配 · 排单规则：",
          text: "提交后进入 24 小时人工现配队列，排单处理中不支持中途取消，如遇缺货系统会自动全额退；交付起享 7 天双保（掉订阅或账号不可用可带截图核实）。",
        },
        {
          lead: "登录方式与本页内置 2FA：",
          text: "请使用邮箱+密码登录（Continue with password），切勿点击 Continue with Google / Apple；本页内置纯本地 2FA 实时 6 位动态码与身份验证器二维码，出号后直接复制或扫码即可。",
        },
        {
          lead: "独立使用与设备提醒：",
          text: "账号仅限单人独立使用（不含原邮箱收信权限，请勿修改密码/2FA、多人共享或接入第三方中转/自动化工具）；遇 Device Limit Reached 换设备重登即可，请勿点 Cancel Subscription；Codex 如遇短信验证，可自行解决或联系客服包过（5元）。",
        },
      ]
    : isPro200 || isPro500
      ? [
          {
            lead: isPro500 ? "50x 满血顶配规格说明：" : "20x 进阶旗舰规格说明：",
            text: isPro500
              ? "个人顶配超高额度（Work / Codex 无 5 小时窗口限额，原生全量支持 Ultrafast 极速响应模式，不含 API Credits；具体限额与模型权益以官方实时动态政策为准）。"
              : "20x 高频进阶额度（Work / Codex 无 5 小时窗口限额，部分模型支持 Ultrafast 极速模式，不含 API Credits；具体限额与可用模型以官方实时动态政策为准）。",
          },
          {
            lead: "24 小时现配 · 1 天质保边界（必看）：",
            text: "提交后进入 24 小时人工现配队列，排单处理中不支持中途取消，如遇缺货系统会自动全额退；交付起享 1 天质保，仅保掉订阅，不保风控封号或账号异常不可用。",
          },
          {
            lead: "登录方式与本页内置 2FA：",
            text: "请使用邮箱+密码登录（Continue with password），切勿点击 Continue with Google / Apple；本页内置纯本地 2FA 实时 6 位动态码与身份验证器二维码，出号后直接复制或扫码即可。",
          },
          {
            lead: "高客单防风控稳用提醒：",
            text: "强烈建议固定干净网络环境单人独用（不含原邮箱收信权限，请勿改密、改 2FA、多人共享或接入第三方代理/中转/自动化工具）；遇 Device Limit Reached 换设备重登即可，请勿点 Cancel Subscription；Codex 短信验证可自行解决或联系客服包过（5元）。",
          },
        ]
      : isPlus24h
        ? [
            {
              lead: "24 小时首登保 · 现货秒发：",
              text: "本款为特惠短保款（支持 Codex），确认后数秒内展示账密与 2FA 密钥；仅享提货起 24 小时内首登质保，超 24 小时后不保 OTP 异常、掉订阅或封号。",
            },
            {
              lead: "首登后务必立刻改绑个人登录邮箱：",
              text: "登录请选择邮箱+密码（Continue with password，勿点 Google / Apple），填入本页内置 2FA 6 位动态码；首登成功后请第一时间在官网将登录邮箱改绑为个人邮箱，防止后续登录或 Codex 触发邮箱验证码收不到。",
            },
            {
              lead: "设备提醒与使用边界：",
              text: "如遇 Device Limit Reached，切换设备或浏览器重新登录即可，切勿点 Cancel Subscription；Codex 短信验证需自行完成，勿多人共享或接入第三方中转/自动化工具。",
            },
          ]
        : isPlusKing
          ? [
              {
                lead: "30 天全保 · Gmail 一号一卡现货秒发：",
                text: "100% Gmail 独立开卡账号，确认后数秒内展示账密与 2FA 密钥；30 天内非个人原因掉订阅或账号失效，按未使用天数比例折算退款或按库存补号。",
              },
              {
                lead: "严禁使用 Codex（否则拒保）：",
                text: "本款仅限 ChatGPT 常规对话与 Plus 功能使用，严禁在账号上使用 Codex；如违规使用 Codex 导致异常，将直接失去全部质保（需要 Codex 请选购明确标明支持 Codex 的款式）。",
              },
              {
                lead: "首登改绑邮箱 · 禁改密码与 2FA：",
                text: "请用邮箱+密码登录（Continue with password，勿点 Google / Apple），填入本页内置 2FA 6 位码；首登后请立即改绑个人常用邮箱，但严禁修改密码与 2FA（改密或改 2FA 自动失保）；遇 Device Limit Reached 换设备重登，切勿点 Cancel Subscription。",
              },
            ]
          : isPlusStudent4m
            ? [
                {
                  lead: "4 个月学生版套餐 · 24 小时人工现配：",
                  text: "已付款 4 个月学生版成品号，提交后进入 24 小时人工现配队列；排单处理中不支持中途取消，如遇缺货系统自动全额退。",
                },
                {
                  lead: "验号正常后可自行修改全部资料：",
                  text: "请使用邮箱+密码登录（Continue with password，勿点 Google / Apple）；确认 4 个月套餐状态正常后，请自行修改密码、邮箱与 2FA 等全部资料并妥善保管，个人修改后遗忘无法找回。",
                },
                {
                  lead: "交付起 30 天质保边界：",
                  text: "交付起 30 天内如遇非个人原因导致的账号失效或掉订阅，请带兑换码与完整截图联系客服核实处理；请单人干净网络使用，切勿多人共享、点 Cancel Subscription 或接入第三方违规工具。",
                },
              ]
            : isGo
              ? [
                  {
                    lead: "1 个月套餐 · 30 天全保 · 支持 Codex：",
                    text: "ChatGPT Go 独享成品号现货秒发，确认后数秒内展示账密、2FA 与辅助邮箱；支持 Codex（如需短信验证请自行完成），30 天内非个人原因掉订阅或账号失效可带截图联系客服处理。",
                  },
                  {
                    lead: "首登改绑个人邮箱 · 禁改密与 2FA：",
                    text: "请用邮箱+密码登录（Continue with password，勿点 Google / Apple），填入本页内置 2FA 6 位动态码；首登后请立即改绑个人常用邮箱，但严禁修改密码与 2FA 密钥（修改将自动失去 30 天全保）。",
                  },
                  {
                    lead: "设备提醒与独享边界：",
                    text: "如遇 Device Limit Reached 请换设备或浏览器重登，切勿点 Cancel Subscription；仅限单人独享使用，勿多人共享或接入第三方中转/自动化工具。",
                  },
                ]
        : [
            {
              lead: "30 天全保 · 现货秒发：",
              text: "确认后数秒内展示账密与 2FA 密钥；30 天内如出现掉订阅或账号不可用，请带截图联系客服核实处理。",
            },
            {
              lead: "请用密码登录 + 首登立即改绑个人登录邮箱：",
              text: "登录时请选择邮箱+密码（Continue with password，勿点 Google / Apple），用本页内置 2FA 6 位码登录；首登成功后请立即在官网将登录邮箱改绑为个人常用邮箱（防止后续新设备/Codex 邮箱验证码收不到）。",
            },
            {
              lead: "请勿改密与改 2FA（否则失保）：",
              text: "仅改绑登录邮箱，请勿修改登录密码与 2FA 密钥（2FA 用于核验保修归属，修改密码或 2FA 将自动失去 30 天全保）；勿多人共享或接入第三方中转/自动化工具；遇 Device Limit Reached 换设备重登即可，切勿点 Cancel Subscription；Codex 短信验证可自行解决或联系客服包过（5元）。",
            },
          ];

  const checkboxText = isPro100X5
    ? "我已确认本款为经典 5X 档（非 10X），知晓 24h 现配、7 天仅保掉订阅不保封号及勿改邮箱/2FA 规则，确认提交配号"
    : isPro100
    ? "我已了解 10x 升级版规则、24 小时现配（排单中不可取消）与 7 天双保说明，确认提交配号"
    : isPro200
      ? "我已了解 Pro 200（20x进阶旗舰）、24 小时现配（排单中不可取消）及 1 天质保（仅保掉订阅、不保封号），确认提交配号"
      : isPro500
        ? "我已了解 Pro 500（50x满血顶配）、24 小时现配（排单中不可取消）及 1 天质保（仅保掉订阅、不保封号），确认提交配号"
        : isPlus24h
          ? "我已了解首登后须立即改绑个人邮箱及 24 小时首登质保边界（超 24h 不保），确认立即提货"
          : isPlusKing
            ? "我已了解本款严禁使用 Codex、首登改绑个人邮箱（禁改密/2FA）及 30 天全保按天折算规则，确认立即提货"
            : isPlusStudent4m
              ? "我已了解 4 个月学生版需 24 小时人工现配（排单中不可取消）、验号后自改全部资料及交付起 30 天质保，确认提交配号"
              : isGo
                ? "我已了解 Go 独享成品号支持 Codex、首登改绑个人邮箱（禁改密/2FA）及 30 天全保规则，确认立即提货"
          : "我已了解密码登录、首登改绑个人登录邮箱（请勿改密/改 2FA）与 30 天全保规则，确认立即提货（一经出号不支持无理由退换）";

  const warrantyStep = isPro100X5
    ? {
        lead: "7 天掉订阅保与禁改资料：",
        text: "交付起 7 天内仅保套餐掉订阅或包裹丢失，不保账号封禁；请使用原账号资料登录，切勿更改邮箱、密码或 2FA，切勿点击取消订阅并请求退款。",
      }
    : isPro100
    ? {
        lead: "7 天双保与规格边界：",
        text: "交付起 7 天内如遇掉订阅或账号异常，请截图联系客服核实处理；不含 Ultrafast 与 API Credits，实际额度以官方实时动态政策为准。",
      }
      : isPro200 || isPro500
      ? {
          lead: "1 天订阅质保与防风控说明：",
          text: "交付起 1 天内如遇掉订阅，请带兑换码与完整截图联系客服核实；本款不保风控封号或账号异常不可用，请务必固定干净网络单人使用，不含 API Credits。",
        }
      : isPlus24h
        ? {
            lead: "24 小时首登保：",
            text: "仅享提货后 24 小时内首登质保；请首登后立刻改绑个人登录邮箱，超 24 小时后 OTP 异常、掉订阅或封号均不在售后范围。",
          }
        : isPlusKing
          ? {
              lead: "30 天全保与严禁 Codex：",
              text: "首登后请立即改绑个人邮箱、切勿改密/改 2FA，且严禁使用 Codex（违规使用 Codex 将拒保）；30 天内非个人原因掉订阅或失效按剩余天数比例退款或补号。",
            }
          : isPlusStudent4m
            ? {
                lead: "交付起 30 天质保与自改资料：",
                text: "验号正常后请立即自行修改密码、邮箱与 2FA 并保存；交付起 30 天内非个人原因掉订阅或账号失效，请带兑换码与完整截图联系客服核实处理。",
              }
            : isGo
              ? {
                  lead: "首登改绑邮箱与 30 天全保：",
                  text: "首登成功后请立即改绑个人邮箱，切勿修改密码与 2FA（修改自动失保）；支持 Codex（短信验证需自行完成），30 天内非个人原因异常请带截图联系客服处理。",
                }
        : {
            lead: "首登改绑邮箱与 30 天全保：",
            text: "首登成功后请立即将登录邮箱改绑为个人邮箱，但请勿修改密码和 2FA（修改将失去质保）；30 天内非个人原因掉订阅或账号异常，请截图并复制下方信息联系客服核实处理。",
          };

  return {
    unusedTitle: isAsync24h ? "确认提货 · 进入 24h 配号" : "确认提货获取成品账号",
    unusedSubtitle,
    noticeItems,
    checkboxText,
    submitLabel: isAsync24h ? "确认提交 · 进入 24h 配号" : "确认提货 · 立即获取账号",
    submittingLabel: isAsync24h ? "正在提交配号，请稍等…" : "正在秒发出号，请稍等…",
    submitCompletedToast: "提货成功，完整账号密码已在页面显示！",
    submitWaitingToast: "配号申请已提交，预计 24 小时内人工现配交付，请收藏本页链接。",
    waitingTitle: isAsync24h ? "正在 24 小时人工配号中" : "正在等待账号出货",
    waitingFallbackEta: isPro100X5
      ? "下单确认后 24 小时内人工现配交付（排单处理中不支持取消，缺货自动全额退；7 天质保仅保掉订阅、不保封号，请勿修改邮箱或 2FA），配好后本页自动展示账密与 2FA 密钥。"
      : isPro100
        ? "下单确认后 24 小时内人工现配交付（排单处理中不支持取消，缺货自动全额退），配好后本页自动展示账密与 2FA 密钥。"
        : isPro
        ? "下单确认后 24 小时内人工现配交付（排单处理中不支持取消，缺货自动全额退；交付起 1 天质保仅保掉订阅、不保封号），配好后本页自动展示账密与 2FA 密钥。"
        : isPlusStudent4m
          ? "下单确认后 24 小时内人工现配交付（排单处理中不支持取消，缺货自动全额退；4 个月套餐，交付起 30 天质保），配好后本页自动展示账密。"
        : "现货秒发，确认后数秒内显示账密与 2FA 密钥（支持本页实时取 6 位验证码）。",
    waitingNote: "关掉页面也不会掉队，随时回到本页都能查到最新状态。",
    completedBannerTitle: "已出号，请按下方指引登录",
    credentialsHeading: "你的专属账号信息",
    copyAllToast: "已复制全部账号信息",
    credentialHint:
      "点击右侧按钮可逐项复制，建议妥善保存本页信息；若含 2FA 密钥，下方已内置实时 6 位动态验证码生成器（纯本地计算，不上传密钥）。",
    primaryCtas: [
      { label: "去 ChatGPT 官网登录", url: "https://chatgpt.com", variant: "primary" },
    ],
    guideTitle: "接下来怎么登录？",
    guideSteps: [
      {
        lead: "使用邮箱 + 密码登录：",
        text: "打开 ",
        linkLabel: "chatgpt.com",
        linkUrl: "https://chatgpt.com",
        tail: "，输入上方邮箱后点击「Continue with password」粘贴密码登录，请勿点击 Continue with Google / Apple（邮箱含「+」号请原样复制）。",
      },
      {
        lead: "填入 6 位动态验证码：",
        text: "如提示双重验证（2FA），直接点击上方本页内置的「复制 6 位验证码」填入即可；也可扫描本页二维码导入任意 Authenticator 身份验证器应用长期保存。",
      },
      {
        lead: "设备与账号保护：",
        text: isPlus24h
          ? "首登后请第一时间改绑个人登录邮箱；如遇 Device Limit Reached，切换设备或浏览器重新登录即可，切勿点 Cancel Subscription；Codex 短信验证需自行完成，勿多人共享或接入第三方中转/自动化工具。"
          : isPro100X5
            ? "请保持原登录邮箱、密码与 2FA 不变（更改资料将失去质保）；请勿点击取消订阅并请求退款（Cancel Subscription），遇“已达到设备限制”请换浏览器重登。"
          : isPlusKing
            ? "首登后请立即改绑个人登录邮箱，严禁改密与改 2FA，且严禁在账号上使用 Codex（否则整单失保）；遇 Device Limit Reached 请换设备重登，切勿点 Cancel Subscription。"
            : isPlusStudent4m
              ? "验号确认 4 个月套餐无误后请自行修改全部资料并妥善保管；建议固定干净网络单人独用，遇 Device Limit Reached 换设备重登，切勿点 Cancel Subscription。"
              : isGo
                ? "首登后请立即改绑个人登录邮箱，切勿修改密码与 2FA；支持 Codex（短信验证请自行完成）；遇 Device Limit Reached 请换浏览器重登，切勿点 Cancel Subscription。"
          : "如遇 Device Limit Reached，切换设备重新登录即可，请勿点击 Cancel Subscription；账号为独立使用（首登后建议仅改绑登录邮箱，请勿改密、改 2FA、多人共享或接入第三方中转/自动化工具）；Codex 如遇短信验证，可自行解决或联系客服包过（5元）。",
      },
      warrantyStep,
    ],
  };
}

function makeCodexVip2Profile(
  skuKey: "codex_api_10m" | "codex_api_50m" | "codex_api_100m" | "codex_api_200m" | "codex_api_500m",
  quota: "10M" | "50M" | "100M" | "200M" | "500M",
  tierTitle: string
): SkuUiProfile {
  return {
    skuKey,
    title: `Codex API ${quota} ${tierTitle}（30天全保·VIP2秒发）`,
    shortLabel: `Codex API ${quota}`,
    category: "ai_api",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "api_relay",
    buyerProcessingStatusLabel: "正在发放 Codex API 凭据",
    buyerWaitingStatusLabel: "等待发放 Codex API 凭据",
    buyerCompletedStatusLabel: "API 凭据已发出",
    stepperSteps: ["核对兑换码", "获取 CDK", "换 Key 接入"],
    chibiUnusedBubble: `点一下确认就能秒领 Codex API ${quota} 开发者额度哦`,
    chibiWaitingBubble: "正在为你自动提取 Codex API CDK，稍等几秒就好",
    chibiCompletedBubble: "CDK 已经领好啦，换取 API Key 就能配置使用！",
    courierNodes: ["核对兑换码", "自动发码", "提取 CDK 凭据"],
    courierValidatingCaption: "正在核对兑换码，马上发放 CDK 凭据…",
    courierPurchasingCaption: "正在自动提取 Codex API CDK / 密钥，一般数秒内完成…",
    courierWaitingCaption: "系统已受理订单，正在等待 CDK 返回，完成后本页自动展示",
    courierWaitingPill: "等待发放中",
    waitingTips: [
      "正在自动提取 Codex API VIP2 凭据，请稍候片刻",
      "完成后页面会自动展示 CDK、换 Key 入口与 Base URL",
      "关掉页面也不会丢进度，随时回来都能看到",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "Codex API 凭据已就绪！",
    bloomSub: "已自动发放，正在为你展开 CDK 与换 Key 入口…",
    manualRefreshCompletedToast: "Codex API 凭据已就绪，请前往兑换页换取 API Key！",
    directConfig: {
      unusedTitle: `确认提货获取 Codex API ${quota} 额度`,
      unusedSubtitle: "VIP2 线路现货秒发，提货获得 CDK 后在兑换页换取 API Key，即可配置 Base URL 使用。",
      noticeItems: [
        {
          lead: "先换 Key 再配置 Base URL：",
          text: "拿到 CDK 后请打开 ",
          linkLabel: "redeem.teamsoclo.site",
          linkUrl: "https://redeem.teamsoclo.site/",
          tail: " 将 CDK 兑换成 API Key，接口地址（Base URL）填写 https://gpt.teamsoclo.site/v1。",
        },
        {
          lead: "支持模型列表：",
          text: "支持 gpt-6.1-sol / gpt-6-sol / gpt-6-luna / gpt-5.6-sol，支持标准 Codex CLI 与兼容客户端接入，有效期 30 天。",
        },
        {
          lead: "余量查询与接入文档：",
          text: "可随时在 ",
          linkLabel: "gpt.teamsoclo.site/check",
          linkUrl: "https://gpt.teamsoclo.site/check",
          tail: " 查询剩余额度，配置方法见 docs.teamsoclo.site/。",
        },
        {
          lead: "30 天按未用额度比例质保：",
          text: "30 天质保期内如遇线路或密钥异常无法使用，将按剩余未使用额度比例为您核实保障。",
        },
      ],
      checkboxText: "我已了解 CDK 换 Key 步骤、Base URL 与 30 天未用额度按比例质保说明，确认立即提货",
      submitLabel: "确认提货 · 立即获取凭据",
      submittingLabel: "正在秒发 CDK 凭据，请稍等…",
      submitCompletedToast: "提货成功，Codex API CDK 凭据已在页面显示！",
      submitWaitingToast: "订单已受理，请稍候自动发放凭据。",
      waitingTitle: "正在等待 Codex API 凭据发放",
      waitingFallbackEta:
        "现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site 兑换 · gpt.teamsoclo.site/v1）。",
      waitingNote: "如果长时间未刷新，可以点下方按钮手动刷新一次状态。",
      completedBannerTitle: "CDK 已发出，请按下方步骤兑换并配置接入",
      credentialsHeading: `你的 Codex API ${quota} 凭据（VIP2）`,
      copyAllToast: "已复制全部 Codex API 凭据",
      credentialHint:
        "点击右侧按钮可逐项复制；Base URL 固定为 https://gpt.teamsoclo.site/v1，请妥善保存兑换后的 API Key。",
      primaryCtas: [
        {
          label: "去把 CDK 换成 API Key (redeem.teamsoclo.site)",
          url: "https://redeem.teamsoclo.site/",
          variant: "primary",
        },
        {
          label: "查询额度余额 (gpt.teamsoclo.site/check)",
          url: "https://gpt.teamsoclo.site/check",
          variant: "secondary",
        },
        {
          label: "查看接入文档 (docs.teamsoclo.site)",
          url: "https://docs.teamsoclo.site/",
          variant: "secondary",
        },
      ],
      guideTitle: "接下来怎么兑换与配置？",
      guideSteps: [
        {
          lead: "第 1 步（CDK 兑换 API Key）：",
          text: "打开 ",
          linkLabel: "redeem.teamsoclo.site",
          linkUrl: "https://redeem.teamsoclo.site/",
          tail: "，粘贴上方 CDK 生成专属 API Key，请妥善保存。",
        },
        {
          lead: "第 2 步（配置 Base URL）：",
          text: "在 Codex CLI 或兼容客户端中将 Base URL 设为 https://gpt.teamsoclo.site/v1，填入刚兑换的 API Key（支持 gpt-6.1-sol / gpt-6-sol / gpt-6-luna / gpt-5.6-sol）；详细配置可参考 ",
          linkLabel: "docs.teamsoclo.site",
          linkUrl: "https://docs.teamsoclo.site/",
          tail: "。",
        },
        {
          lead: "第 3 步（查余量与 30 天质保）：",
          text: "随时前往 ",
          linkLabel: "gpt.teamsoclo.site/check",
          linkUrl: "https://gpt.teamsoclo.site/check",
          tail: " 查看剩余额度；30 天质保期内如遇异常，请带截图联系客服按剩余未使用额度比例核实保障。",
        },
      ],
    },
  };
}

function makeChatGptBusinessSlotProfile(renewable: boolean): SkuUiProfile {
  const skuKey = renewable ? "gpt_business_slot_renewable" : "gpt_business_slot_1m";
  return {
    skuKey,
    title: renewable
      ? "ChatGPT Business 旗舰可续费席位（自己邮箱·可延月·30天全保）"
      : "ChatGPT Business 独享席位（自己邮箱·自动开通·30天全保）",
    shortLabel: renewable ? "GPT Business 可续费" : "GPT Business 席位",
    category: "chatgpt",
    productType: "slot",
    fulfillmentFlow: "generic_slot",
    deliveryFormat: "slot_invite",
    buyerProcessingStatusLabel: renewable ? "正在提交可续费席位申请" : "正在提交开通申请",
    buyerWaitingStatusLabel: renewable ? "排队开通可续费席位中" : "自动开通发邀请中",
    buyerCompletedStatusLabel: "官方邀请已发出",
    stepperSteps: ["核对并填写邮箱", renewable ? "排队开通席位" : "自动发邀请", "接受邀请使用"],
    chibiUnusedBubble: renewable
      ? "填写你常用的 ChatGPT 邮箱，支持到期前按月续费保留同一工作区！"
      : "填写你平时登 ChatGPT 的邮箱（不限 Gmail），系统自动发官方邀请！",
    chibiWaitingBubble: renewable
      ? "正在排队开通可续费 ChatGPT Business 席位，关掉页面也会继续处理"
      : "正在自动发送 ChatGPT Business 官方邀请，关掉页面也会继续处理",
    chibiCompletedBubble: "官方邀请发出去啦，快去邮箱点 Join 就能进入独立工作区！",
    courierNodes: ["核对兑换码", "提交邮箱", renewable ? "排队发邀请" : "自动发邀请"],
    courierValidatingCaption: "正在核对兑换码与邮箱信息，马上为你提交…",
    courierPurchasingCaption: renewable
      ? "正在提交 ChatGPT Business 旗舰可续费席位申请…"
      : "正在自动发起 ChatGPT Business 官方席位邀请…",
    courierWaitingCaption: renewable
      ? "已进入可续费席位开通队列，最晚 24 小时内发送官方 Workspace 邀请邮件到你的邮箱"
      : "已提交自动开通请求，通常数分钟内送达、最晚 24 小时内发送官方 Workspace 邀请邮件",
    courierWaitingPill: renewable ? "排队发邀请中" : "自动开通中",
    waitingTips: [
      renewable
        ? "你的邮箱已提交，正在排队开通可续费 ChatGPT Business 席位"
        : "你的邮箱已提交，系统正在自动发起 ChatGPT Business 官方邀请邮件",
      renewable
        ? "最晚 24 小时内发送官方邀请，到期前可联系客服按月续费保留工作区"
        : "通常数分钟内送达、最晚 24 小时，关掉页面也会继续处理",
      "邀请发出后页面会自动变绿，记得同时留意收件箱与垃圾箱",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "官方邀请已发出！",
    bloomSub: "请打开邮箱查收 ChatGPT Business 邀请邮件并点击 Join 加入…",
    manualRefreshCompletedToast: "ChatGPT Business 官方邀请已发出！快去邮箱查收吧。",
    slotConfig: {
      heading: renewable
        ? "填写要开通旗舰可续费 ChatGPT Business 的邮箱"
        : "填写要开通 ChatGPT Business 的邮箱",
      subtitle: renewable
        ? "支持任意常用邮箱（不限 Gmail），独立工作区数据默认不用于模型训练，到期前可联系客服续月保留历史工作区。"
        : "支持任意常用邮箱（不限 Gmail），提交后系统自动向该邮箱发送官方独立工作区邀请（数据默认不用于模型训练）。",
      emailLabel: "接收邀请的 ChatGPT 邮箱（任意常用邮箱均可）",
      emailPlaceholder: "例如：yourname@example.com",
      emailHelper: "请填写你可以正常收邮件、用于登录 chatgpt.com 的个人邮箱，并在下方手动再次输入核对。",
      emailWarning: renewable
        ? "请务必两次核对邮箱拼写无误后再提交！若不慎错填邮箱，提交后 2 小时内可联系客服核查纠错，逾期可能无法更改。"
        : "请务必两次核对邮箱拼写无误后再提交！提交后将自动占座发邀请，如不慎错填请在 2 小时内联系客服核查纠错。",
      submitLabel: "核对无误 · 提交开通申请",
      submittingLabel: "正在提交开通申请，请稍等…",
      submitSuccessToast: renewable
        ? "邮箱已提交！最晚 24 小时内将发送可续费席位官方邀请到你的邮箱。"
        : "邮箱已提交！系统正在自动发送官方邀请，请留意邮箱查收。",
      checks: [
        {
          id: "valid_email",
          lead: "已核对邮箱拼写且可正常收信（2 小时错邮纠错）：",
          text: renewable
            ? "任意常用邮箱均可使用（不限 Gmail）；请仔细核对拼写，若不慎填错邮箱请在提交后 2 小时内联系客服核查纠错。"
            : "任意常用邮箱均可使用（不限 Gmail）；提交后自动发邀请，若不慎填错邮箱请在提交后 2 小时内联系客服核查纠错。",
        },
        {
          id: "no_merge_workspace",
          lead: "接受邀请后切勿点击「合并个人空间」：",
          text: "收到官方邀请邮件点 Join 加入独立工作区即可，弹窗询问时请勿点击「合并个人空间（Merge）」，该操作为官方不可逆机制。",
        },
        {
          id: "warranty_and_backup",
          lead: renewable ? "可续费说明、手动备份与 30 天全保：" : "单月席位边界、手动备份与 30 天全保：",
          text: renewable
            ? "本款支持到期前联系客服按月续费保留工作区；不含 API Credits，且官方工作区不支持一键导出聊天记录，不续费时请提前手动备份重要对话；30 天内账号实际异常或封禁可带截图核实保障。"
            : "本款为单月席位（不支持延月），不含 API Credits，且官方工作区不支持一键导出聊天记录，到期前请提前手动备份重要对话；30 天内如遇账号实际异常或封禁请带截图核实保障，触及官方速率上限时需等待重置。",
        },
      ],
      rules: [
        {
          lead: "独立工作区隐私保护：",
          text: "在你自己的 ChatGPT 账号下启用独立 Business 工作区，对话数据默认不用于模型训练。",
        },
        {
          lead: "查收官方邀请邮件（2 小时错邮纠错）：",
          text: "留意主题包含「Invitation to join ChatGPT Business」的邮件，点 Join 加入即可（记得检查垃圾箱/推广邮件）；如误填邮箱请于提交后 2 小时内联系客服纠错。",
        },
        {
          lead: "重要使用提醒（不支持一键导出记录）：",
          text: renewable
            ? "请勿点击「合并个人空间」，请勿自行退出工作区或多人共享；官方工作区不支持一键导出聊天记录且不含 API Credits，到期前可联系客服续月或提前手动备份重要对话。"
            : "请勿点击「合并个人空间」，请勿自行退出工作区或多人共享；官方工作区不支持一键导出聊天记录且不含 API Credits，单月到期前请提前手动备份重要对话。",
        },
      ],
      waitingTitle: renewable
        ? "正在排队发送可续费 ChatGPT Business 邀请"
        : "正在自动发送 ChatGPT Business 官方邀请",
      waitingFallbackEta: renewable
        ? "提交邮箱后排队开通官方可续费席位，最晚 24 小时内发邀请邮件；到期前可联系客服续费保留工作区。"
        : "提交邮箱后系统自动发起官方邀请，通常数分钟内送达、最晚 24 小时；请留意邮箱查收。",
      waitingNote: "关掉页面也不会掉队，开通后本页会自动变绿提示，您也可以随时回来刷新查看。",
      completedBannerTitle: "ChatGPT Business 官方邀请已发出",
      completedHeading: "去邮箱点一下 Join，马上启用独立工作区",
      completedSubtitle: "邀请邮件已发送到你刚才提交的邮箱，请按下面 3 步完成激活：",
      completedSteps: [
        {
          lead: "第 1 步（查收邮件）：",
          text: "打开你提交的邮箱（收件箱、垃圾箱或推广分类都看一眼），找到主题含「Invitation to join ChatGPT Business」的官方邮件。",
        },
        {
          lead: "第 2 步（点击 Join 加入）：",
          text: "点击邮件里的 Join 按钮，用同一个邮箱登录 ",
          linkLabel: "chatgpt.com",
          linkUrl: "https://chatgpt.com",
          tail: "；如页面弹出提示，切勿点击「合并个人空间（Merge）」（官方机制不可撤销）。",
        },
        {
          lead: "第 3 步（切换独立工作区）：",
          text: renewable
            ? "登录后切换到新的 Business 工作区即可使用（数据默认不用于训练，不含 API Credits）；到期前可联系客服续费延月，不续费请提前备份重要对话。"
            : "登录后切换到新的 Business 工作区即可使用（数据默认不用于训练，不含 API Credits）；到期前请自行备份重要对话，30 天内如遇账号异常请带截图联系客服。",
        },
      ],
      completedCtas: [
        { label: "打开 ChatGPT 官网 (chatgpt.com)", url: "https://chatgpt.com", variant: "primary" },
      ],
    },
  };
}

function makeClaudeVip2Profile(skuKey: "claude_api_10m" | "claude_api_50m", quota: "10M" | "50M"): SkuUiProfile {
  return {
    skuKey,
    title: `Claude API ${quota} 额度（1个月全保·VIP2秒发）`,
    shortLabel: `Claude API ${quota}`,
    category: "ai_api",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "api_relay",
    buyerProcessingStatusLabel: "正在发放 API 凭据",
    buyerWaitingStatusLabel: "等待发放 API 凭据",
    buyerCompletedStatusLabel: "API 凭据已发出",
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
    category: "ai_api",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "api_relay",
    buyerProcessingStatusLabel: "正在发放 API 凭据",
    buyerWaitingStatusLabel: "等待发放 API 凭据",
    buyerCompletedStatusLabel: "API 凭据已发出",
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
    title: `ElevenLabs 语音 ${credits} 积分（Vibi.Pro兑换·长期有效）`,
    shortLabel: `ElevenLabs ${credits}`,
    category: "voice_ai",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "voucher",
    buyerProcessingStatusLabel: "正在发放激活码",
    buyerWaitingStatusLabel: "等待发放激活码",
    buyerCompletedStatusLabel: "激活码已发出",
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
      "积分兑换到账户后长期有效，月底不会清零",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "Vibi.Pro 激活码已就绪！",
    bloomSub: "已自动发放，请前往 vibi.pro 兑换您的语音积分…",
    manualRefreshCompletedToast: "激活码已就绪，请前往 Vibi.Pro 完成兑换！",
    directConfig: {
      unusedTitle: `确认提货获取 ${credits} 语音积分激活码`,
      unusedSubtitle: "现货秒发 Vibi.Pro 平台一次性积分激活码，兑换后积分长期有效、月底不清零。",
      noticeItems: [
        {
          lead: "使用平台说明（请先确认）：",
          text: "本商品为合作聚合平台 ",
          linkLabel: "Vibi.Pro (vibi.pro)",
          linkUrl: "https://vibi.pro",
          tail: " 的语音积分激活码，平台直连 ElevenLabs 与 MiniMax 官方语音模型，并非 ElevenLabs 官网（elevenlabs.io）直充。",
        },
        {
          lead: "积分长期有效：",
          text: "兑换入账后的剩余积分长期保存在你的 Vibi.Pro 账户中，月底不清零，按需随时使用。",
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
      waitingFallbackEta: "现货秒发，一般数秒内自动显示 Vibi.Pro 激活码（积分长期有效、月底不清零）。",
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
          text: "入账积分长期有效、月底不清零；激活成功后不支持退换或转移。若遇到无法激活、积分数量有误或系统故障，请截图联系客服协助处理。",
        },
      ],
    },
  };
}

export const SKU_PROFILES: Record<SkuKey, SkuUiProfile> = {
  ultra_shared_slot: {
    skuKey: "ultra_shared_slot",
    title: "Google Ultra x20 共享车位",
    shortLabel: "Ultra 共享车位",
    category: "google_ultra",
    productType: "slot",
    fulfillmentFlow: "google_ultra_slot",
    deliveryFormat: "slot_invite",
    buyerProcessingStatusLabel: "正在核对并排队",
    buyerWaitingStatusLabel: "排队拉人中",
    buyerCompletedStatusLabel: "已发邀请，去邮箱点加入",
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
    shortLabel: "Ultra 随机车位",
    category: "google_ultra",
    productType: "slot",
    fulfillmentFlow: "google_ultra_slot",
    deliveryFormat: "slot_invite",
    buyerProcessingStatusLabel: "正在核对并排队",
    buyerWaitingStatusLabel: "排队拉人中",
    buyerCompletedStatusLabel: "已发邀请，去邮箱点加入",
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
    shortLabel: "Ultra 独享席位",
    category: "google_ultra",
    productType: "slot",
    fulfillmentFlow: "google_ultra_slot",
    deliveryFormat: "slot_invite",
    buyerProcessingStatusLabel: "正在核对并排队",
    buyerWaitingStatusLabel: "排队发邀请中",
    buyerCompletedStatusLabel: "已发邀请，去邮箱点加入",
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
    shortLabel: "Ultra 独享整组",
    category: "google_ultra",
    productType: "account",
    fulfillmentFlow: "exclusive_admin",
    deliveryFormat: "store_email",
    buyerProcessingStatusLabel: "正在提交进组申请",
    buyerWaitingStatusLabel: "正在排队安排进组",
    buyerCompletedStatusLabel: "已完成",
    stepperSteps: ["关资料建组", "邀店铺邮箱", "填邮箱排队", "进组生效"],
    chibiUnusedBubble: "按页面步骤核对付款资料、建组并发邀请，最后提交你发邀请的管理员 Gmail。",
    chibiWaitingBubble: "申请已提交，关掉页面也不影响排队。",
    chibiCompletedBubble: "独享家庭组已进组生效，还能再拉 4 位家人一起用！",
    courierNodes: ["核对兑换码", "提交进组申请", "进组生效"],
    courierValidatingCaption: "正在核对兑换码，请稍候",
    courierPurchasingCaption: "正在提交管理员 Gmail，请稍候",
    courierWaitingCaption: "管理员邮箱已提交，正在安排进组",
    courierWaitingPill: "排队进组中",
    waitingTips: EXCLUSIVE_ADMIN_TEA_TIPS,
    pokeLines: GOOGLE_ULTRA_POKE_LINES,
    bloomTitle: "独享家庭组已生效！",
    bloomSub: "会员邮箱已成功入组，现在可以正常使用会员了",
    manualRefreshCompletedToast: "状态已更新完成！",
  },

  ultra_admin_mother: {
    skuKey: "ultra_admin_mother",
    title: "Google AI Ultra 20X 独享成品母号（管理员主号·无月保）",
    shortLabel: "Ultra 成品母号",
    category: "google_ultra",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在提交配号",
    buyerWaitingStatusLabel: "24h 人工配号中",
    buyerCompletedStatusLabel: "已出号，直接登录",
    stepperSteps: ["确认须知", "24h 人工配号", "登录核验"],
    chibiUnusedBubble: "这款直接给你管理员成品母号，不用自备邮箱，也不用等别人发邀请哦",
    chibiWaitingBubble: "已进入 24 小时人工配号队列，配好后本页自动显示账号密码与 2FA",
    chibiCompletedBubble: "母号配好啦，先去 Google One 核对 Ultra 20X 套餐再登录使用！",
    courierNodes: ["核对兑换码", "24h 人工配号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码，马上提交配号…",
    courierPurchasingCaption: "正在提交配号订单，请稍候片刻…",
    courierWaitingCaption: "已进入 24 小时人工配号队列，配好后本页自动显示完整账密",
    courierWaitingPill: "24h 配号中",
    waitingTips: [
      "已进入 24 小时人工配号队列，配好后本页自动刷新展示账密与 2FA 密钥",
      "收到后请在 30 分钟内核对 Google One 的 Ultra 20X 订阅状态",
      "关掉页面也不会丢进度，随时回来都能看到",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已就绪！",
    bloomSub: "已配号完成，正在为你展开完整登录信息…",
    manualRefreshCompletedToast: "成品母号已出货，完整登录信息已展示在页面中！",
    directConfig: makeUltraMotherDirectConfig(),
  },

  gpt_plus_apple: {
    skuKey: "gpt_plus_apple",
    title: "ChatGPT Plus 独享成品号（VIP PRO精选版·30天全保）",
    shortLabel: "GPT Plus 精选30天(旧)",
    category: "chatgpt",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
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
      "完成后页面会自动展示账号密码与本页内置 2FA 6 位动态码",
      "关掉页面也不会丢进度，随时回来都能看到",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已就绪！",
    bloomSub: "已出号，正在为你展开完整登录信息…",
    manualRefreshCompletedToast: "成品号已出货，完整登录信息已展示在页面中！",
    directConfig: makeChatGptDirectConfig("plus"),
  },

  gpt_plus_ggpay: {
    skuKey: "gpt_plus_ggpay",
    title: "ChatGPT Plus 独享成品号（VIP标准版·30天全保）",
    shortLabel: "GPT Plus 标准30天(旧)",
    category: "chatgpt",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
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
      "完成后页面会自动展示账号密码与本页内置 2FA 6 位动态码",
      "关掉页面也不会丢进度，随时回来都能看到",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已就绪！",
    bloomSub: "已出号，正在为你展开完整登录信息…",
    manualRefreshCompletedToast: "成品号已出货，完整登录信息已展示在页面中！",
    directConfig: makeChatGptDirectConfig("plus"),
  },

  gpt_pro_100: {
    skuKey: "gpt_pro_100",
    title: "ChatGPT Pro 100 独享成品号（10x升级版·24h配号·7天双保）",
    shortLabel: "GPT Pro 100 (10x)",
    category: "chatgpt",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在提交配号",
    buyerWaitingStatusLabel: "24h 人工配号中",
    buyerCompletedStatusLabel: "已出号，直接登录",
    stepperSteps: ["确认须知", "24h 人工配号", "登录使用"],
    chibiUnusedBubble: "ChatGPT Pro 100（10x升级版）提交后 24 小时内人工现配交付哦",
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
      "配号完成后本页将直接展示账密与内置 2FA 6 位动态码",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已就绪！",
    bloomSub: "已配号完成，正在为你展开完整登录信息…",
    manualRefreshCompletedToast: "成品号已出货，完整登录信息已展示在页面中！",
    directConfig: makeChatGptDirectConfig("pro_100"),
  },

  gpt_pro_100_x5: {
    skuKey: "gpt_pro_100_x5",
    title: "ChatGPT Pro 100 独享成品号（经典5X档·24h配号·7天掉订阅保）",
    shortLabel: "GPT Pro 100 (5X)",
    category: "chatgpt",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在提交配号",
    buyerWaitingStatusLabel: "24h 人工配号中",
    buyerCompletedStatusLabel: "已出号，直接登录",
    stepperSteps: ["确认须知", "24h 人工配号", "登录使用"],
    chibiUnusedBubble: "Pro 100 经典 5X 档提交后 24 小时内人工现配，7 天仅保掉订阅哦",
    chibiWaitingBubble: "已进入 24 小时人工配号队列，配好后本页自动显示账密",
    chibiCompletedBubble: "Pro 100 账号配好啦，用原账号资料登录、勿改邮箱和 2FA！",
    courierNodes: ["核对兑换码", "24h人工配号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码，马上提交配号…",
    courierPurchasingCaption: "正在提交配号订单，请稍候片刻…",
    courierWaitingCaption: "已进入 24 小时人工配号队列，配好后本页自动显示完整账密，关掉页面也不掉队",
    courierWaitingPill: "24h 配号中",
    waitingTips: [
      "已进入 24 小时人工配号队列，配好后本页自动刷新展示账密",
      "关掉页面也不会掉队，随时重新打开本链接就能查看",
      "配号完成后请使用原账号资料登录，勿修改邮箱或 2FA",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已就绪！",
    bloomSub: "已配号完成，正在为你展开完整登录信息…",
    manualRefreshCompletedToast: "成品号已出货，完整登录信息已展示在页面中！",
    directConfig: makeChatGptDirectConfig("pro_100_x5"),
  },

  gpt_pro_200: {
    skuKey: "gpt_pro_200",
    title: "ChatGPT Pro 200 独享成品号（20x进阶旗舰·24h配号·24h套餐首登保）",
    shortLabel: "GPT Pro 200 (20x)",
    category: "chatgpt",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在提交配号",
    buyerWaitingStatusLabel: "24h 人工配号中",
    buyerCompletedStatusLabel: "已出号，直接登录",
    stepperSteps: ["确认须知", "24h 人工配号", "登录使用"],
    chibiUnusedBubble: "ChatGPT Pro 200（20x进阶旗舰）24 小时内人工现配，请先看 24h 套餐首登保说明哦",
    chibiWaitingBubble: "已进入 24 小时人工配号队列，配好后本页自动显示账密",
    chibiCompletedBubble: "Pro 200 账号配好啦，固定干净网络按下方步骤登录就行！",
    courierNodes: ["核对兑换码", "24h人工配号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码，马上提交配号…",
    courierPurchasingCaption: "正在提交配号订单，请稍候片刻…",
    courierWaitingCaption: "已进入 24 小时人工配号队列，配好后本页自动显示完整账密，关掉页面也不掉队",
    courierWaitingPill: "24h 配号中",
    waitingTips: [
      "已进入 24 小时人工配号队列，配好后本页自动刷新展示账密",
      "关掉页面也不会掉队，随时重新打开本链接就能查看",
      "配号完成后本页将直接展示账密与内置 2FA 6 位动态码（24h 套餐首登保，请固定干净环境独用）",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已就绪！",
    bloomSub: "已配号完成，正在为你展开完整登录信息…",
    manualRefreshCompletedToast: "成品号已出货，完整登录信息已展示在页面中！",
    directConfig: makeChatGptDirectConfig("pro_200"),
  },

  gpt_pro_500: {
    skuKey: "gpt_pro_500",
    title: "ChatGPT Pro 500 独享成品号（50x满血顶配·24h配号·24h套餐首登保）",
    shortLabel: "GPT Pro 500 (50x)",
    category: "chatgpt",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在提交配号",
    buyerWaitingStatusLabel: "24h 人工配号中",
    buyerCompletedStatusLabel: "已出号，直接登录",
    stepperSteps: ["确认须知", "24h 人工配号", "登录使用"],
    chibiUnusedBubble: "ChatGPT Pro 500（50x满血顶配）24 小时内人工现配，请先看 24h 套餐首登保说明哦",
    chibiWaitingBubble: "已进入 24 小时人工配号队列，配好后本页自动显示账密",
    chibiCompletedBubble: "Pro 500 顶配账号配好啦，固定干净网络按下方步骤登录就行！",
    courierNodes: ["核对兑换码", "24h人工配号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码，马上提交配号…",
    courierPurchasingCaption: "正在提交配号订单，请稍候片刻…",
    courierWaitingCaption: "已进入 24 小时人工配号队列，配好后本页自动显示完整账密，关掉页面也不掉队",
    courierWaitingPill: "24h 配号中",
    waitingTips: [
      "已进入 24 小时人工配号队列，配好后本页自动刷新展示账密",
      "关掉页面也不会掉队，随时重新打开本链接就能查看",
      "配号完成后本页将直接展示账密与内置 2FA 6 位动态码（24h 套餐首登保，请固定干净环境独用）",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已就绪！",
    bloomSub: "已配号完成，正在为你展开完整登录信息…",
    manualRefreshCompletedToast: "成品号已出货，完整登录信息已展示在页面中！",
    directConfig: makeChatGptDirectConfig("pro_500"),
  },

  gmail_ytb_trial: {
    skuKey: "gmail_ytb_trial",
    title: "Gmail 稳定号（含YTB试用·24h首登保）",
    shortLabel: "Gmail 含YTB试用",
    category: "gmail",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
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
    shortLabel: "Gmail 独立新号",
    category: "gmail",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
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
    shortLabel: "Gmail 多试用",
    category: "gmail",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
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
    shortLabel: "Gmail 老号YTB",
    category: "gmail",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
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
    shortLabel: "CapCut Pro 30天(旧)",
    category: "creative",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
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
    buyerProcessingStatusLabel: "正在生成加入链接",
    buyerWaitingStatusLabel: "等待发放加入链接",
    buyerCompletedStatusLabel: "加入链接已发出",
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

  gpt_business_slot_1m: makeChatGptBusinessSlotProfile(false),
  gpt_business_slot_renewable: makeChatGptBusinessSlotProfile(true),

  codex_api_10m: makeCodexVip2Profile("codex_api_10m", "10M", "开发者额度"),
  codex_api_50m: makeCodexVip2Profile("codex_api_50m", "50M", "开发者额度"),
  codex_api_100m: makeCodexVip2Profile("codex_api_100m", "100M", "高阶额度"),
  codex_api_200m: makeCodexVip2Profile("codex_api_200m", "200M", "重度开发额度"),
  codex_api_500m: makeCodexVip2Profile("codex_api_500m", "500M", "旗舰开发额度"),

  adobe_cc_account_1m: {
    skuKey: "adobe_cc_account_1m",
    title: "Adobe Creative Cloud 全套成品号（1个月全保·100GB）",
    shortLabel: "Adobe 全套成品",
    category: "creative",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "adobe_3field",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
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
    buyerProcessingStatusLabel: "正在提交开通申请",
    buyerWaitingStatusLabel: "排队拉入团队中",
    buyerCompletedStatusLabel: "团队邀请已发出",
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

  gemini_pro_1m_slot_5tb: {
    skuKey: "gemini_pro_1m_slot_5tb",
    title: "Gemini Pro 1个月家庭组席位（5TB+Flow+反重力·全保）",
    shortLabel: "Gemini Pro 1月 5TB",
    category: "google_ultra",
    productType: "slot",
    fulfillmentFlow: "generic_slot",
    deliveryFormat: "slot_invite",
    buyerProcessingStatusLabel: "正在提交进组申请",
    buyerWaitingStatusLabel: "排队发家庭组邀请中",
    buyerCompletedStatusLabel: "家庭组邀请已发出",
    stepperSteps: ["核对并填写 Gmail", "排队发邀请", "接受邀请使用"],
    chibiUnusedBubble: "填写未加入其他家庭组的个人 Gmail，就能开通 Gemini Pro + 5TB 啦！",
    chibiWaitingBubble: "正在排队发出家庭组邀请，一般 3-7 小时内送达，关掉页面也不掉队",
    chibiCompletedBubble: "家庭组邀请已发出啦，快打开 Gmail 点接受邀请即可生效！",
    courierNodes: ["核对兑换码", "提交 Gmail", "发家庭组邀请"],
    courierValidatingCaption: "正在核对兑换码与 Gmail 邮箱…",
    courierPurchasingCaption: "正在提交 Gemini Pro 1个月家庭组席位申请…",
    courierWaitingCaption: "已受理订单，一般 3-7 小时内发送家庭组邀请（最晚 24 小时）",
    courierWaitingPill: "排队发邀请中",
    waitingTips: [
      "你的 Gmail 已提交，正在排队发送家庭组邀请",
      "一般 3-7 小时内发出，最晚 24 小时，收到后请及时接受",
      "请同时留意 Gmail 收件箱、垃圾箱与推广邮件",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "家庭组邀请已发出！",
    bloomSub: "请打开 Gmail 查收 Google 家庭组邀请邮件并点击加入…",
    manualRefreshCompletedToast: "家庭组邀请已发出，快去 Gmail 查收吧！",
    slotConfig: {
      heading: "填写要开通 Gemini Pro（5TB）的个人 Gmail",
      subtitle: "含 Gemini Pro、5TB Google One 共享空间、Flow 与反重力权益，1 个月全保。",
      emailLabel: "接收邀请的个人 Gmail 邮箱",
      emailPlaceholder: "例如：yourname@gmail.com",
      emailHelper: "请先确认该 Gmail 未加入其他家庭组，并关闭付款资料（无需删卡）。",
      emailWarning: "提交后将自动占座排单，请务必两次核对 Gmail 拼写无误！",
      submitLabel: "核对无误 · 提交进组申请",
      submittingLabel: "正在提交进组申请，请稍等…",
      submitSuccessToast: "Gmail 已提交！一般 3-7 小时内发送家庭组邀请。",
      checks: [
        {
          id: "not_in_family",
          lead: "确认未加入其他家庭组：",
          text: "已访问 ",
          linkLabel: "g.co/yourfamily",
          linkUrl: "https://g.co/yourfamily",
          tail: " 核实当前账号不在其他 Google 家庭组中。",
        },
        {
          id: "close_payments",
          lead: "已关闭付款资料（无需删卡）：",
          text: "已前往 ",
          linkLabel: "Google 付款设置",
          linkUrl: "https://payments.google.com/gp/w/home/settings",
          tail: " 确认关闭现有付款资料，避免跨区加入失败。",
        },
      ],
      rules: [
        {
          lead: "1 个月全保范围：",
          text: "质保期内如非个人原因掉组或权益失效，请带截图联系客服处理；请勿随意退组或频繁换绑。",
        },
        {
          lead: "包含权益：",
          text: "Gemini Pro、Deep Research、AI 图像编辑、Google Flow、NotebookLM、Gmail/Docs/Drive 集成、5TB Google One 共享存储、Google Meet 24h 与反重力（Antigravity）。",
        },
        {
          lead: "反重力共享配额：",
          text: "家庭组内共享每周反重力（Antigravity）配额，不保证后加入用户配额充足或未用尽。",
        },
        {
          lead: "入组后换邮规则：",
          text: "加入家庭组后如需更换 Gmail，需收取订单价值 50% 的费用；提交前请务必核对邮箱拼写，入组后勿自行退组。",
        },
      ],
      waitingTitle: "正在排队发送家庭组邀请",
      waitingFallbackEta: "一般 3-7 小时内发出家庭组邀请，最晚 24 小时；请及时查收并接受。",
      waitingNote: "关掉页面也不会掉队，完成后本页会自动更新。",
      completedBannerTitle: "家庭组邀请已发出",
      completedHeading: "去 Gmail 查收邀请并点击加入",
      completedSubtitle: "按以下 3 步完成激活：",
      completedSteps: [
        { lead: "第 1 步：", text: "打开刚刚提交的 Gmail（收件箱与垃圾箱均查看），找到 Google 家庭组邀请邮件。" },
        { lead: "第 2 步：", text: "点击接受邀请加入家庭组，确认生效。" },
        { lead: "第 3 步：", text: "前往 Gemini 或 Google One 核验 Pro 与 5TB 空间状态。" },
      ],
      completedCtas: [
        { label: "打开 Gmail 收件箱", url: "https://mail.google.com", variant: "primary" },
        { label: "检查家庭组状态", url: "https://g.co/yourfamily", variant: "secondary" },
      ],
    },
  },

  gemini_pro_3m_slot: {
    skuKey: "gemini_pro_3m_slot",
    title: "Gemini Pro 3个月家庭组席位（高级模型·全保）",
    shortLabel: "Gemini Pro 3月席位",
    category: "google_ultra",
    productType: "slot",
    fulfillmentFlow: "generic_slot",
    deliveryFormat: "slot_invite",
    buyerProcessingStatusLabel: "正在提交进组申请",
    buyerWaitingStatusLabel: "排队发家庭组邀请中",
    buyerCompletedStatusLabel: "家庭组邀请已发出",
    stepperSteps: ["核对并填写 Gmail", "排队发邀请", "及时接受邀请"],
    chibiUnusedBubble: "一般 30-60 分钟内就发邀请啦，记得收到后立刻点加入防过期！",
    chibiWaitingBubble: "正在为你发送 3 个月家庭组邀请，请留意 Gmail 邮件哦",
    chibiCompletedBubble: "邀请已发出！请尽快点击加入，过期未加入无法补发哦",
    courierNodes: ["核对兑换码", "提交 Gmail", "发家庭组邀请"],
    courierValidatingCaption: "正在核对兑换码与 Gmail 邮箱…",
    courierPurchasingCaption: "正在提交 Gemini Pro 3个月家庭组席位申请…",
    courierWaitingCaption: "已受理订单，一般 30-60 分钟内发出家庭组邀请（最晚 24 小时）",
    courierWaitingPill: "排队发邀请中",
    waitingTips: [
      "一般 30-60 分钟内发出邀请，收到后请立刻点击接受防过期",
      "本款含每月共享 1k 积分，不对反重力（Antigravity）提供单独保修承诺",
      "请同时留意 Gmail 收件箱与垃圾箱",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "家庭组邀请已发出！",
    bloomSub: "请立即打开 Gmail 接受邀请，以免邀请过期作废…",
    manualRefreshCompletedToast: "家庭组邀请已发出，请及时打开 Gmail 接受！",
    slotConfig: {
      heading: "填写要开通 Gemini Pro（3个月）的个人 Gmail",
      subtitle: "享 3 个月 Gemini Pro 高级模型与每月共享 1k 积分；不对反重力提供保修承诺。",
      emailLabel: "接收邀请的个人 Gmail 邮箱",
      emailPlaceholder: "例如：yourname@gmail.com",
      emailHelper: "请先确认未加入其他家庭组，并在收到邀请邮件后及时加入。",
      emailWarning: "邀请发出后若逾期未接受将视作自动放弃且无法补发，请务必盯紧邮箱！",
      submitLabel: "核对无误 · 提交进组申请",
      submittingLabel: "正在提交进组申请，请稍等…",
      submitSuccessToast: "Gmail 已提交！请留意 30-60 分钟内的家庭组邀请邮件。",
      checks: [
        {
          id: "not_in_family",
          lead: "确认未加入其他家庭组：",
          text: "已访问 ",
          linkLabel: "g.co/yourfamily",
          linkUrl: "https://g.co/yourfamily",
          tail: " 核实账号不在其他家庭组中。",
        },
        {
          id: "accept_timely_no_ag",
          lead: "已知晓两项边界：",
          text: "收到邀请后需及时接受（过期不补发），且本款不对反重力（Antigravity）提供单独保修承诺。",
        },
      ],
      rules: [
        { lead: "邀请时效：", text: "通常 30-60 分钟内发出家庭组邀请（最晚 24 小时），请及时接受。" },
        { lead: "积分与质保：", text: "每月共享 1k 积分，享 3 个月全保；请勿随意退组或违规共享。" },
      ],
      waitingTitle: "正在排队发送 3 个月家庭组邀请",
      waitingFallbackEta: "一般 30-60 分钟内发出（最晚 24 小时），收到后请第一时间接受。",
      waitingNote: "关掉页面也不会掉队，完成后本页会自动更新。",
      completedBannerTitle: "家庭组邀请已发出，请立即接受",
      completedHeading: "请尽快前往 Gmail 接受家庭组邀请",
      completedSubtitle: "逾期未加入将导致席位作废，请按以下 2 步立即完成：",
      completedSteps: [
        { lead: "第 1 步：", text: "打开 Gmail（含垃圾箱），找到 Google 家庭组邀请邮件并立即点击加入。" },
        { lead: "第 2 步：", text: "前往 Gemini 页面确认 Pro 权益已生效。" },
      ],
      completedCtas: [
        { label: "立即打开 Gmail 接收邀请", url: "https://mail.google.com", variant: "primary" },
        { label: "检查家庭组状态", url: "https://g.co/yourfamily", variant: "secondary" },
      ],
    },
  },

  gemini_plus_12m_link: {
    skuKey: "gemini_plus_12m_link",
    title: "Gemini Plus 12个月开通链接（自备卡·6h售后）",
    shortLabel: "Gemini Plus 12月链",
    category: "google_ultra",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "invite_link",
    buyerProcessingStatusLabel: "正在发放开通链接",
    buyerWaitingStatusLabel: "等待发放链接",
    buyerCompletedStatusLabel: "链接已发出",
    stepperSteps: ["确认前置条件", "秒发链接", "自备卡开通"],
    chibiUnusedBubble: "务必先关闭付款资料并自备银行卡或 MOMO，只有 6 小时售后哦！",
    chibiWaitingBubble: "正在提取 Gemini Plus 12个月一次性开通链接…",
    chibiCompletedBubble: "链接已发出！记得仅在目标账号使用一次，不要多号尝试哦",
    courierNodes: ["核对兑换码", "秒发链接", "提取开通链接"],
    courierValidatingCaption: "正在核对兑换码…",
    courierPurchasingCaption: "正在提取一次性开通链接，一般数秒内完成…",
    courierWaitingCaption: "系统已受理订单，正在等待链接返回",
    courierWaitingPill: "等待发链接中",
    waitingTips: [
      "提货前确认已自备可支付的银行卡或 MOMO",
      "使用前无需更换 IP，但需先关闭 Google 付款资料",
      "仅限下单后 6 小时内提供售后支持",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "一次性开通链接已就绪！",
    bloomSub: "请先确认已关闭付款资料，再打开链接绑定银行卡/MOMO…",
    manualRefreshCompletedToast: "开通链接已就绪，请按步骤谨慎操作！",
    directConfig: {
      unusedTitle: "确认前置条件并领取开通链接",
      unusedSubtitle: "现货秒发一次性开通链接，须自备海外外币卡/MOMO 且目标账号具备试用资格，仅保下单后 6 小时内链接有效。",
      noticeItems: [
        {
          lead: "先关闭付款资料（无需删卡）：",
          text: "打开链接前，请先访问 ",
          linkLabel: "Google 付款设置",
          linkUrl: "https://payments.google.com/gp/w/home/settings",
          tail: " 关闭现有付款资料（不用删卡，无需换 IP），并确认目标 Google 账号从未领取过同类试用资格。",
        },
        {
          lead: "遇「不符合免费试用条件」或原价请立刻停手：",
          text: "须自备海外外币卡或 MOMO 完成绑定；若页面提示「您不符合免费试用条件」或显示正价月费（如 JP¥725/month），请立刻停手切勿继续点击订阅（一旦点击即绑定并消耗链接）。",
        },
        {
          lead: "严格 6 小时售后边界：",
          text: "仅在下单后 6 小时内保障链接本身有效性；已点击使用、账号自身无试用资格、未先关闭付款资料、多号尝试或超过 6 小时均不支持退换。",
        },
      ],
      checkboxText: "我已确认账号具备试用资格、自备海外卡/MOMO、先关付款资料，遇「不符合条件」立刻停手且知晓 6h 售后边界",
      submitLabel: "确认提货 · 立即获取链接",
      submittingLabel: "正在秒发链接，请稍等…",
      submitCompletedToast: "提货成功，开通链接已在页面显示！",
      submitWaitingToast: "订单已受理，请稍候自动发放链接。",
      waitingTitle: "正在等待开通链接发放",
      waitingFallbackEta: "现货秒发，一般数秒内自动显示一次性链接。",
      waitingNote: "如果长时间未刷新，请手动刷新一次状态。",
      completedBannerTitle: "链接已发出，请在 6 小时内谨慎操作完成开通",
      credentialsHeading: "你的 Gemini Plus 12个月一次性开通链接",
      copyAllToast: "已复制开通链接",
      credentialHint: "仅限目标账号打开一次，切勿分享给他人或在多个账号尝试。",
      primaryCtas: [
        { label: "先关闭 Google 付款资料", url: "https://payments.google.com/gp/w/home/settings", variant: "secondary" },
      ],
      guideTitle: "激活步骤",
      guideSteps: [
        { lead: "第 1 步：", text: "先关闭 Google 付款资料（不用删卡，无需换 IP），并确认目标账号从未用过同类试用资格。" },
        { lead: "第 2 步：", text: "在已登录目标 Gmail 的浏览器打开上方链接，绑定海外外币卡或 MOMO 完成开通。" },
        { lead: "第 3 步：", text: "若页面提示「您不符合免费试用条件」或显示原价，请立刻停止切勿点击订阅（账号自身无试用资格不在售后范围内；仅链接本身异常限 6 小时内联系客服）。" },
      ],
    },
  },

  gmail_vip_2fa: {
    skuKey: "gmail_vip_2fa",
    title: "Gmail VIP 精养号（带2FA·24h首登保）",
    shortLabel: "Gmail VIP 2FA",
    category: "gmail",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
    stepperSteps: ["确认须知", "自动出号", "首登验号"],
    chibiUnusedBubble: "VIP 精养号带 2FA 密钥，本页直接取 6 位动态码，24h 首登保哦！",
    chibiWaitingBubble: "正在为你自动提取 Gmail VIP 精养号信息…",
    chibiCompletedBubble: "账号已出好啦，首登后先稳用 3-7 天再改资料哦！",
    courierNodes: ["核对兑换码", "自动出号", "提取账密与2FA"],
    courierValidatingCaption: "正在核对兑换码，马上出号…",
    courierPurchasingCaption: "正在提取 Gmail VIP 账号与 2FA 密钥…",
    courierWaitingCaption: "系统已受理订单，完成后本页自动展示账密与 2FA",
    courierWaitingPill: "等待出号中",
    waitingTips: [
      "正在自动提取账号、密码与 32 位 2FA 密钥",
      "支持本页内置 6 位动态验证码获取器",
      "享 24 小时首登质保，首登成功即质保结束",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "Gmail 账号已就绪！",
    bloomSub: "已出号，正在为你展开账密与 2FA 动态码…",
    manualRefreshCompletedToast: "Gmail 账号已出货，请按指引首登验号！",
    directConfig: makeGmailDirectConfig({
      subtitle: "VIP 精养高权重 Gmail（带 2FA 密钥），支持本页实时生成 6 位动态码，24 小时首登质保。",
      has2fa: true,
      detailNotice: {
        lead: "VIP 精养批次：",
        text: "固定干净网络首登后建议稳用 3-7 天再按顺序更换安全项，切勿刚首登就改密触发风控。",
      },
    }),
  },

  gmail_kr_aged_2fa: {
    skuKey: "gmail_kr_aged_2fa",
    title: "韩国 Gmail 老号 2009-2023（带2FA·24h首登保）",
    shortLabel: "Gmail 韩国老号",
    category: "gmail",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
    stepperSteps: ["确认须知", "自动出号", "首登验号"],
    chibiUnusedBubble: "韩国老号（2009-2023）带 2FA，本页直接取 6 位验证码，24h 首登保！",
    chibiWaitingBubble: "正在为你自动提取韩国 Gmail 老号信息…",
    chibiCompletedBubble: "老号已出好啦，首登后记得先稳用 3-7 天再改安全项哦！",
    courierNodes: ["核对兑换码", "自动出号", "提取账密与2FA"],
    courierValidatingCaption: "正在核对兑换码，马上出号…",
    courierPurchasingCaption: "正在提取韩国 Gmail 老号与 2FA 密钥…",
    courierWaitingCaption: "系统已受理订单，完成后本页自动展示账密与 2FA",
    courierWaitingPill: "等待出号中",
    waitingTips: [
      "正在自动提取 2009-2023 年份韩国老号账密与 2FA 密钥",
      "支持本页内置 6 位动态验证码获取器",
      "享 24 小时首登质保，首登成功即质保结束",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "韩国 Gmail 老号已就绪！",
    bloomSub: "已出号，正在为你展开账密与 2FA 动态码…",
    manualRefreshCompletedToast: "韩国 Gmail 老号已出货，请按指引首登验号！",
    directConfig: makeGmailDirectConfig({
      subtitle: "2009-2023 年份韩国老号 Gmail（带 2FA 密钥），支持本页实时生成 6 位动态码，24 小时首登质保。",
      has2fa: true,
      detailNotice: {
        lead: "老号养护提示：",
        text: "固定地区干净网络首登，稳用 3-7 天后再按序更换辅助邮箱、2FA 与密码。",
      },
    }),
  },

  gpt_plus_apple_new: {
    skuKey: "gpt_plus_apple_new",
    title: "ChatGPT Plus 独享成品号（VIP PRO通道·30天全保）",
    shortLabel: "GPT Plus VIP 30天",
    category: "chatgpt",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
    stepperSteps: ["确认须知", "自动出号", "登录使用"],
    chibiUnusedBubble: "VIP PRO 通道独享成品号，30 天全保，首登记得改绑个人邮箱（勿改密/2FA）！",
    chibiWaitingBubble: "正在为你自动提取 ChatGPT Plus 账号信息…",
    chibiCompletedBubble: "账号已经出好啦，照着下方步骤登录就行！",
    courierNodes: ["核对兑换码", "自动出号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码，马上安排出号…",
    courierPurchasingCaption: "正在自动提取成品账号信息，一般数秒内完成…",
    courierWaitingCaption: "系统已受理订单，正在等待账号交付，完成后本页自动展示账密",
    courierWaitingPill: "等待出号中",
    waitingTips: [
      "正在自动提取 ChatGPT Plus 账号密码，请稍候片刻",
      "完成后页面会自动展示账号密码与本页内置 2FA 6 位动态码",
      "关掉页面也不会丢进度，随时回来都能看到",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已就绪！",
    bloomSub: "已出号，正在为你展开完整登录信息…",
    manualRefreshCompletedToast: "成品号已出货，完整登录信息已展示在页面中！",
    directConfig: makeChatGptDirectConfig("plus"),
  },

  capcut_pro_1m_new: {
    skuKey: "capcut_pro_1m_new",
    title: "CapCut Pro 个人成品号（1个月全保·新版）",
    shortLabel: "CapCut Pro 1月",
    category: "creative",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
    stepperSteps: ["确认须知", "自动出号", "登录使用"],
    chibiUnusedBubble: "记得仅限 1 台手机 + 1 台电脑登录哦，点确认即可秒发！",
    chibiWaitingBubble: "正在为你自动提取 CapCut Pro 成品号，稍等几秒就好",
    chibiCompletedBubble: "CapCut Pro 账号出好啦，打开新版客户端就能登！",
    courierNodes: ["核对兑换码", "自动出号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码，马上安排出号…",
    courierPurchasingCaption: "正在自动提取 CapCut Pro 成品账号…",
    courierWaitingCaption: "系统已受理订单，完成后本页自动展示账密",
    courierWaitingPill: "等待出号中",
    waitingTips: [
      "请先将 CapCut 国际版更新到最新版本再登录",
      "仅限 1 台手机 + 1 台电脑登录，避免频繁换设备",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已就绪！",
    bloomSub: "已出号，正在为你展开 CapCut Pro 登录信息…",
    manualRefreshCompletedToast: "CapCut Pro 账号已出货，请按页面指引登录！",
    directConfig: {
      unusedTitle: "确认提货获取 CapCut Pro 账号",
      unusedSubtitle: "现货秒发个人版成品号，仅限 1 台手机 + 1 台电脑登录，30 天全保。",
      noticeItems: [
        { lead: "设备数量限制：", text: "仅限 1 台手机 + 1 台电脑同时使用，切勿多人共用或频繁退出重登。" },
        { lead: "客户端要求：", text: "请使用海外版 CapCut 并更新到最新版再登录（", linkLabel: "capcut.com", linkUrl: "https://www.capcut.com", tail: "）。" },
        { lead: "30 天全保：", text: "质保期内非违规掉会员请联系客服处理。" },
      ],
      checkboxText: "我已了解仅限 1 台手机 + 1 台电脑登录及 30 天保修规则，确认立即提货",
      submitLabel: "确认提货 · 立即获取账号",
      submittingLabel: "正在秒发出号，请稍等…",
      submitCompletedToast: "提货成功，CapCut Pro 账号密码已在页面显示！",
      submitWaitingToast: "订单已受理，请稍候自动出号。",
      waitingTitle: "正在等待 CapCut Pro 账号出货",
      waitingFallbackEta: "现货秒发，一般数秒内自动显示账号密码。",
      waitingNote: "如果长时间未刷新，可以点下方按钮手动刷新一次状态。",
      completedBannerTitle: "已出号，请使用最新版 CapCut 登录",
      credentialsHeading: "你的 CapCut Pro 个人版账号",
      copyAllToast: "已复制全部账号信息",
      credentialHint: "点击右侧按钮可逐项复制，请固定在 1 台手机 + 1 台电脑上登录。",
      primaryCtas: [{ label: "去 CapCut 官网 (capcut.com)", url: "https://www.capcut.com", variant: "primary" }],
      guideTitle: "登录步骤",
      guideSteps: [
        { lead: "先更新至最新版：", text: "打开海外版 CapCut，选择「邮箱登录」，粘贴上方邮箱与密码即可使用。" },
        { lead: "30 天全保：", text: "非超设备数或频繁登录异常导致掉会员，请截图联系客服处理。" },
      ],
    },
  },

  capcut_pro_6_7m: {
    skuKey: "capcut_pro_6_7m",
    title: "CapCut Pro 个人成品号（6-7个月全保）",
    shortLabel: "CapCut Pro 6-7月",
    category: "creative",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
    stepperSteps: ["确认须知", "自动出号", "登录使用"],
    chibiUnusedBubble: "长周期 6-7 个月全保版，建议固定单设备稳定网络使用哦！",
    chibiWaitingBubble: "正在为你自动提取 CapCut Pro 长周期成品号…",
    chibiCompletedBubble: "账号出好啦，请固定设备安心创作！",
    courierNodes: ["核对兑换码", "自动出号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码…",
    courierPurchasingCaption: "正在提取 CapCut Pro 6-7个月成品号…",
    courierWaitingCaption: "系统已受理订单，完成后本页自动展示账密",
    courierWaitingPill: "等待出号中",
    waitingTips: [
      "建议固定单台设备与稳定网络登录，避免频繁退出重登",
      "享 6-7 个月 Pro 订阅全保",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已就绪！",
    bloomSub: "已出号，正在为你展开 CapCut Pro 6-7个月登录信息…",
    manualRefreshCompletedToast: "CapCut Pro 账号已出货，请按页面指引登录！",
    directConfig: {
      unusedTitle: "确认提货获取 CapCut Pro（6-7个月）账号",
      unusedSubtitle: "长周期个人版成品号，建议固定单设备使用，6-7 个月全保。",
      noticeItems: [
        { lead: "固定设备使用：", text: "建议固定单台设备与稳定网络登录，避免多人共用或频繁退出重登。" },
        { lead: "客户端要求：", text: "请使用海外版 CapCut 并更新至最新版再登录（", linkLabel: "capcut.com", linkUrl: "https://www.capcut.com", tail: "）。" },
        { lead: "6-7 个月全保：", text: "请勿修改邮箱或安全资料，非违规异常请联系客服核实处理。" },
      ],
      checkboxText: "我已了解固定设备使用与 6-7 个月保修规则，确认立即提货",
      submitLabel: "确认提货 · 立即获取账号",
      submittingLabel: "正在秒发出号，请稍等…",
      submitCompletedToast: "提货成功，CapCut Pro 账号密码已在页面显示！",
      submitWaitingToast: "订单已受理，请稍候自动出号。",
      waitingTitle: "正在等待 CapCut Pro 账号出货",
      waitingFallbackEta: "现货秒发，一般数秒内自动显示账号密码。",
      waitingNote: "如果长时间未刷新，可以点下方按钮手动刷新一次状态。",
      completedBannerTitle: "已出号，请使用最新版 CapCut 登录",
      credentialsHeading: "你的 CapCut Pro（6-7个月）账号",
      copyAllToast: "已复制全部账号信息",
      credentialHint: "请固定设备登录使用，勿修改账号资料。",
      primaryCtas: [{ label: "去 CapCut 官网 (capcut.com)", url: "https://www.capcut.com", variant: "primary" }],
      guideTitle: "登录步骤",
      guideSteps: [
        { lead: "更新客户端：", text: "打开最新版海外版 CapCut，选择邮箱登录并粘贴上方账密。" },
        { lead: "质保售后：", text: "6-7 个月内如非个人违规掉会员，请带截图联系客服处理。" },
      ],
    },
  },

  deepseek_api_30: {
    skuKey: "deepseek_api_30",
    title: "DeepSeek API $30 额度（Vibi兑换·1个月全保）",
    shortLabel: "DeepSeek API $30",
    category: "ai_api",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "voucher",
    buyerProcessingStatusLabel: "正在发放兑换码",
    buyerWaitingStatusLabel: "等待发放兑换码",
    buyerCompletedStatusLabel: "兑换码已发出",
    stepperSteps: ["确认须知", "自动发码", "前往 Vibi 兑换"],
    chibiUnusedBubble: "本品为 Vibi API 聚合平台兑换码（非 DeepSeek 官网），确认后秒发！",
    chibiWaitingBubble: "正在提取 DeepSeek API $30 兑换码…",
    chibiCompletedBubble: "兑换码已就绪，前往 vibi.top 兑换即可调用！",
    courierNodes: ["核对兑换码", "自动发码", "提取兑换码"],
    courierValidatingCaption: "正在核对兑换码…",
    courierPurchasingCaption: "正在提取 Vibi 平台兑换码…",
    courierWaitingCaption: "系统已受理订单，完成后本页自动展示兑换码",
    courierWaitingPill: "等待发码中",
    waitingTips: [
      "在合作平台 vibi.top 兑换使用，非 DeepSeek 官网直充",
      "高峰忙线时可能切换备用模型（如 Qwen）",
      "兑换码激活后不支持退换",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "Vibi 兑换码已就绪！",
    bloomSub: "请前往 vibi.top 兑换并查看接入文档…",
    manualRefreshCompletedToast: "兑换码已发出，请前往 Vibi 平台兑换！",
    directConfig: {
      unusedTitle: "确认提货获取 DeepSeek API $30 兑换码",
      unusedSubtitle: "Vibi API 聚合平台一次性兑换码，1 个月全保。",
      noticeItems: [
        {
          lead: "平台说明：",
          text: "本商品在合作平台 ",
          linkLabel: "Vibi (vibi.top)",
          linkUrl: "https://vibi.top",
          tail: " 兑换调用，并非 DeepSeek 官网直充；高峰忙线时可能切换备用模型（如 Qwen）。",
        },
        {
          lead: "文档与余额：",
          text: "接入文档 ",
          linkLabel: "api.vibi.top/docs",
          linkUrl: "https://api.vibi.top/docs",
          tail: "，额度查询可前往 api.vibi.top/wallet。",
        },
        { lead: "售后提醒：", text: "一次性兑换码激活后不可退换，享 1 个月全保。" },
      ],
      checkboxText: "我已知晓本商品在 Vibi 平台兑换（非 DeepSeek 官网直充），确认立即提货",
      submitLabel: "确认提货 · 立即获取兑换码",
      submittingLabel: "正在秒发兑换码，请稍等…",
      submitCompletedToast: "提货成功，兑换码已在页面显示！",
      submitWaitingToast: "订单已受理，请稍候自动发码。",
      waitingTitle: "正在等待兑换码发放",
      waitingFallbackEta: "现货秒发，一般数秒内自动显示 Vibi 兑换码。",
      waitingNote: "如未刷新请手动点一次刷新。",
      completedBannerTitle: "兑换码已发出，请前往 Vibi 平台使用",
      credentialsHeading: "你的 DeepSeek API $30（Vibi）兑换码",
      copyAllToast: "已复制兑换码信息",
      credentialHint: "每枚兑换码仅可使用一次，请在正确的 Vibi 账号兑换。",
      primaryCtas: [
        { label: "前往 Vibi 兑换 (vibi.top)", url: "https://vibi.top", variant: "primary" },
        { label: "查看接入文档", url: "https://api.vibi.top/docs", variant: "secondary" },
      ],
      guideTitle: "兑换与查询",
      guideSteps: [
        { lead: "第 1 步：", text: "登录 vibi.top，输入上方兑换码激活 $30 额度。" },
        { lead: "第 2 步：", text: "按 api.vibi.top/docs 配置调用，在 api.vibi.top/wallet 查看剩余额度。" },
      ],
    },
  },

  gemini_api_vibi_10: {
    skuKey: "gemini_api_vibi_10",
    title: "Gemini API $10 额度（Vibi兑换·1个月全保）",
    shortLabel: "Gemini API $10",
    category: "ai_api",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "voucher",
    buyerProcessingStatusLabel: "正在发放兑换码",
    buyerWaitingStatusLabel: "等待发放兑换码",
    buyerCompletedStatusLabel: "兑换码已发出",
    stepperSteps: ["确认须知", "自动发码", "前往 Vibi 兑换"],
    chibiUnusedBubble: "本品为 Vibi 聚合平台兑换码（非 Google 官方 API Key），确认后秒发！",
    chibiWaitingBubble: "正在提取 Gemini API $10 兑换码…",
    chibiCompletedBubble: "兑换码已就绪，前往 vibi.top 兑换即可使用！",
    courierNodes: ["核对兑换码", "自动发码", "提取兑换码"],
    courierValidatingCaption: "正在核对兑换码…",
    courierPurchasingCaption: "正在提取 Vibi 平台兑换码…",
    courierWaitingCaption: "系统已受理订单，完成后本页自动展示兑换码",
    courierWaitingPill: "等待发码中",
    waitingTips: [
      "在合作平台 vibi.top 兑换调用，非 Google 官方 API Key",
      "高峰忙线时可能切换备用版本",
      "兑换码激活后不支持退换",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "Vibi 兑换码已就绪！",
    bloomSub: "请前往 vibi.top 兑换并查看接入文档…",
    manualRefreshCompletedToast: "兑换码已发出，请前往 Vibi 平台兑换！",
    directConfig: {
      unusedTitle: "确认提货获取 Gemini API $10 兑换码",
      unusedSubtitle: "Vibi API 聚合平台一次性兑换码，1 个月全保。",
      noticeItems: [
        {
          lead: "平台说明：",
          text: "本商品在合作平台 ",
          linkLabel: "Vibi (vibi.top)",
          linkUrl: "https://vibi.top",
          tail: " 兑换调用，并非 Google 官方 API Key；高峰忙线时可能切换备用版本。",
        },
        {
          lead: "文档与余额：",
          text: "接入文档 ",
          linkLabel: "api.vibi.top/docs",
          linkUrl: "https://api.vibi.top/docs",
          tail: "，额度查询可前往 api.vibi.top/wallet。",
        },
        { lead: "售后提醒：", text: "一次性兑换码激活后不可退换，享 1 个月全保。" },
      ],
      checkboxText: "我已知晓本商品在 Vibi 平台兑换（非 Google 官方 API Key），确认立即提货",
      submitLabel: "确认提货 · 立即获取兑换码",
      submittingLabel: "正在秒发兑换码，请稍等…",
      submitCompletedToast: "提货成功，兑换码已在页面显示！",
      submitWaitingToast: "订单已受理，请稍候自动发码。",
      waitingTitle: "正在等待兑换码发放",
      waitingFallbackEta: "现货秒发，一般数秒内自动显示 Vibi 兑换码。",
      waitingNote: "如未刷新请手动点一次刷新。",
      completedBannerTitle: "兑换码已发出，请前往 Vibi 平台使用",
      credentialsHeading: "你的 Gemini API $10（Vibi）兑换码",
      copyAllToast: "已复制兑换码信息",
      credentialHint: "每枚兑换码仅可使用一次，请在正确的 Vibi 账号兑换。",
      primaryCtas: [
        { label: "前往 Vibi 兑换 (vibi.top)", url: "https://vibi.top", variant: "primary" },
        { label: "查看接入文档", url: "https://api.vibi.top/docs", variant: "secondary" },
      ],
      guideTitle: "兑换与查询",
      guideSteps: [
        { lead: "第 1 步：", text: "登录 vibi.top，输入上方兑换码激活 $10 额度。" },
        { lead: "第 2 步：", text: "按 api.vibi.top/docs 配置调用，在 api.vibi.top/wallet 查看剩余额度。" },
      ],
    },
  },

  minimax_300k: {
    skuKey: "minimax_300k",
    title: "MiniMax 语音 300K 积分（Vibi.Pro兑换·长期有效）",
    shortLabel: "MiniMax 300K",
    category: "voice_ai",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "voucher",
    buyerProcessingStatusLabel: "正在发放激活码",
    buyerWaitingStatusLabel: "等待发放激活码",
    buyerCompletedStatusLabel: "激活码已发出",
    stepperSteps: ["核对兑换码", "获取激活码", "前往 Vibi.Pro 兑换"],
    chibiUnusedBubble: "在 Vibi.Pro 兑换 MiniMax 300K 语音积分，长期有效月底不清零！",
    chibiWaitingBubble: "正在提取 Vibi.Pro MiniMax 激活码…",
    chibiCompletedBubble: "激活码已就绪！登录 vibi.pro 即可兑换长期积分",
    courierNodes: ["核对兑换码", "自动发码", "提取激活码"],
    courierValidatingCaption: "正在核对兑换码…",
    courierPurchasingCaption: "正在提取 Vibi.Pro 激活码…",
    courierWaitingCaption: "系统已受理订单，完成后本页自动展示激活码",
    courierWaitingPill: "等待发码中",
    waitingTips: [
      "在合作平台 vibi.pro 兑换，直连 MiniMax 与 ElevenLabs 官方语音模型",
      "入账后积分长期有效、月底不清零",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "Vibi.Pro 激活码已就绪！",
    bloomSub: "请前往 vibi.pro 兑换 MiniMax 300K 语音积分…",
    manualRefreshCompletedToast: "激活码已就绪，请前往 Vibi.Pro 完成兑换！",
    directConfig: {
      unusedTitle: "确认提货获取 MiniMax 300K 语音积分激活码",
      unusedSubtitle: "现货秒发 Vibi.Pro 一次性积分激活码，积分长期有效。",
      noticeItems: [
        {
          lead: "平台说明：",
          text: "在合作平台 ",
          linkLabel: "Vibi.Pro (vibi.pro)",
          linkUrl: "https://vibi.pro",
          tail: " 兑换使用（直连 MiniMax 与 ElevenLabs 语音模型），并非 MiniMax 官网直充。",
        },
        { lead: "积分长期有效：", text: "兑换入账后的剩余积分长期保存在你的账户中，月底不清零。" },
        { lead: "一次性激活提醒：", text: "每枚激活码仅可使用一次，激活后不可退换或转移。" },
      ],
      checkboxText: "我已知晓本商品在 Vibi.Pro 兑换而非 MiniMax 官网直充，且激活后不可退换",
      submitLabel: "确认提货 · 立即获取激活码",
      submittingLabel: "正在秒发激活码，请稍等…",
      submitCompletedToast: "提货成功，Vibi.Pro 激活码已在页面显示！",
      submitWaitingToast: "订单已受理，请稍候自动发码。",
      waitingTitle: "正在等待激活码发放",
      waitingFallbackEta: "现货秒发，一般数秒内自动显示 Vibi.Pro 激活码。",
      waitingNote: "如未刷新请手动点一次刷新。",
      completedBannerTitle: "激活码已发出，请前往 Vibi.Pro 兑换",
      credentialsHeading: "你的 Vibi.Pro（MiniMax 300K）激活码",
      copyAllToast: "已复制激活码信息",
      credentialHint: "兑换前请确认已登录正确的 Vibi.Pro 账号。",
      primaryCtas: [{ label: "前往 Vibi.Pro 兑换 (vibi.pro)", url: "https://vibi.pro", variant: "primary" }],
      guideTitle: "兑换步骤",
      guideSteps: [
        { lead: "第 1 步：", text: "打开 vibi.pro 登录你的账号。" },
        { lead: "第 2 步：", text: "输入上方激活码领取 300K 长期语音积分。" },
      ],
    },
  },

  office_365_2y: {
    skuKey: "office_365_2y",
    title: "Office 365 家庭版成品号（5设备·2年保）",
    shortLabel: "Office 365 2年",
    category: "creative",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
    stepperSteps: ["确认须知", "自动出号", "登录激活"],
    chibiUnusedBubble: "最多 5 台设备可用，2 年保！记得牢记密码，别依赖 OneDrive 存重要资料",
    chibiWaitingBubble: "正在为你自动提取 Office 365 成品账号…",
    chibiCompletedBubble: "账号出好啦，Word / Excel / PPT 登录即用！",
    courierNodes: ["核对兑换码", "自动出号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码…",
    courierPurchasingCaption: "正在提取 Office 365 账号信息…",
    courierWaitingCaption: "系统已受理订单，完成后本页自动展示账密",
    courierWaitingPill: "等待出号中",
    waitingTips: [
      "支持 Windows / macOS / iOS / Android / 平板共 5 台设备",
      "请妥善保存密码，忘记密码不在保修范围内",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "Office 365 账号已就绪！",
    bloomSub: "已出号，正在为你展开登录信息…",
    manualRefreshCompletedToast: "Office 365 账号已出货，请妥善保存密码！",
    directConfig: {
      unusedTitle: "确认提货获取 Office 365 成品号",
      unusedSubtitle: "支持 5 台设备使用 Word/Excel/PowerPoint，享 2 年质保。",
      noticeItems: [
        { lead: "忘记密码不保：", text: "收到账号后请立即妥善备份密码，忘记密码不在 2 年质保范围内。" },
        { lead: "OneDrive 提醒：", text: "不建议依赖自带 100GB OneDrive 存放重要资料（可能出现地区/国家报错）。" },
        { lead: "多端支持：", text: "支持 Windows / macOS / Android / iOS / 平板，最多 5 台设备同时激活。" },
      ],
      checkboxText: "我已了解忘记密码不保修且不依赖 OneDrive，确认立即提货",
      submitLabel: "确认提货 · 立即获取账号",
      submittingLabel: "正在秒发出号，请稍等…",
      submitCompletedToast: "提货成功，Office 365 账号已在页面显示！",
      submitWaitingToast: "订单已受理，请稍候自动出号。",
      waitingTitle: "正在等待 Office 365 账号出货",
      waitingFallbackEta: "现货秒发，一般数秒内自动显示账号密码。",
      waitingNote: "如未刷新请手动点一次刷新。",
      completedBannerTitle: "已出号，请妥善备份密码",
      credentialsHeading: "你的 Office 365 成品账号",
      copyAllToast: "已复制全部账号信息",
      credentialHint: "最多 5 台设备使用，请勿将重要文件仅存放在 OneDrive。",
      primaryCtas: [{ label: "打开 Office 官网登录", url: "https://www.office.com", variant: "primary" }],
      guideTitle: "登录步骤",
      guideSteps: [
        { lead: "第 1 步：", text: "前往 office.com 或在客户端使用上方账号密码登录激活。" },
        { lead: "第 2 步：", text: "保存好密码以便日后重装，享 2 年非忘记密码类异常质保。" },
      ],
    },
  },

  meitu_vip_plus_30d: {
    skuKey: "meitu_vip_plus_30d",
    title: "Meitu Vip+ 美图成品号（30天全保·单设备）",
    shortLabel: "Meitu Vip+ 30天",
    category: "creative",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，立即登录",
    stepperSteps: ["确认须知", "自动出号", "单设备登录"],
    chibiUnusedBubble: "登录记得把默认区号改成提供的区号，且严格限 1 台固定设备登录一次！",
    chibiWaitingBubble: "正在为你自动提取 Meitu Vip+ 账号…",
    chibiCompletedBubble: "账号出好啦，请立刻在固定设备登录一次，勿换设备！",
    courierNodes: ["核对兑换码", "自动出号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码…",
    courierPurchasingCaption: "正在提取 Meitu Vip+ 账号…",
    courierWaitingCaption: "系统已受理订单，完成后本页自动展示账密",
    courierWaitingPill: "等待出号中",
    waitingTips: [
      "收到后请立即登录，注意修改默认手机区号",
      "每个账号仅限 1 台固定设备登录一次，换设备即失保",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "Meitu Vip+ 账号已就绪！",
    bloomSub: "请修改默认区号并在单台固定设备立即登录…",
    manualRefreshCompletedToast: "Meitu Vip+ 账号已出货，请立即登录！",
    directConfig: {
      unusedTitle: "确认提货获取 Meitu Vip+ 账号",
      unusedSubtitle: "解锁 VIP 滤镜、AI 工具、消除物体与 HD/4K 无水印导出。",
      noticeItems: [
        { lead: "登录改区号提醒：", text: "请使用手机号与密码登录，将默认 +86/+852 区号改为页面显示的对应区号；如密码报错请去空格后手输。" },
        { lead: "严格单设备登录一次：", text: "仅限在 1 台固定设备登录一次，切勿更换设备或重复退出重登，否则失去权限且不保修。" },
        { lead: "立即登录：", text: "收到后请尽快完成首次登录，逾期可能无法登录。" },
      ],
      checkboxText: "我已知晓需修改默认区号且严格限 1 台固定设备登录一次，确认立即提货",
      submitLabel: "确认提货 · 立即获取账号",
      submittingLabel: "正在秒发出号，请稍等…",
      submitCompletedToast: "提货成功，Meitu Vip+ 账号已在页面显示！",
      submitWaitingToast: "订单已受理，请稍候自动出号。",
      waitingTitle: "正在等待 Meitu Vip+ 账号出货",
      waitingFallbackEta: "现货秒发，一般数秒内自动显示手机号与密码。",
      waitingNote: "如未刷新请手动点一次刷新。",
      completedBannerTitle: "已出号，请立即修改区号并在单台设备登录",
      credentialsHeading: "你的 Meitu Vip+ 账号信息",
      copyAllToast: "已复制全部账号信息",
      credentialHint: "仅限 1 台固定设备登录一次，切勿换设备或重登。",
      primaryCtas: [],
      guideTitle: "登录步骤",
      guideSteps: [
        { lead: "第 1 步：", text: "打开 Meitu App 选择手机号密码登录，将默认区号改为账号对应的国家区号。" },
        { lead: "第 2 步：", text: "手动输入密码（去掉首尾空格），登录成功后切勿退出或切换设备。" },
      ],
    },
  },

  suno_pro_1m: {
    skuKey: "suno_pro_1m",
    title: "Suno Pro 成品号（1个月套餐·24h首登保）",
    shortLabel: "Suno Pro 1月",
    category: "voice_ai",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
    stepperSteps: ["确认须知", "自动出号", "首登验号"],
    chibiUnusedBubble: "Suno Pro 1个月套餐成品号，仅享 24 小时首登质保，收到请立刻验号！",
    chibiWaitingBubble: "正在为你自动提取 Suno Pro 账号…",
    chibiCompletedBubble: "账号出好啦，请第一时间登录核验 Pro 状态！",
    courierNodes: ["核对兑换码", "自动出号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码…",
    courierPurchasingCaption: "正在提取 Suno Pro 账号…",
    courierWaitingCaption: "系统已受理订单，完成后本页自动展示账密",
    courierWaitingPill: "等待出号中",
    waitingTips: [
      "提货后显示邮箱与密码（部分批次含辅助邮箱）",
      "仅享 24 小时首登质保，首登成功即质保结束",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "Suno Pro 账号已就绪！",
    bloomSub: "请尽快登录核验 Pro 订阅状态…",
    manualRefreshCompletedToast: "Suno Pro 账号已出货，请立即验号！",
    directConfig: {
      unusedTitle: "确认提货获取 Suno Pro 成品号",
      unusedSubtitle: "现货秒发邮箱与密码，享 24 小时首登质保。",
      noticeItems: [
        { lead: "24 小时首登质保：", text: "请在收货后 24 小时内完成首登并核验 Pro 套餐状态，首登成功即质保结束。" },
        { lead: "使用提醒：", text: "建议使用固定干净网络独用，勿多人共享。" },
      ],
      checkboxText: "我已知晓本商品仅享 24 小时首登质保，确认立即提货",
      submitLabel: "确认提货 · 立即获取账号",
      submittingLabel: "正在秒发出号，请稍等…",
      submitCompletedToast: "提货成功，Suno Pro 账号已在页面显示！",
      submitWaitingToast: "订单已受理，请稍候自动出号。",
      waitingTitle: "正在等待 Suno Pro 账号出货",
      waitingFallbackEta: "现货秒发，一般数秒内自动显示邮箱与密码。",
      waitingNote: "如未刷新请手动点一次刷新。",
      completedBannerTitle: "已出号，请立即登录核验 Pro 状态",
      credentialsHeading: "你的 Suno Pro 账号信息",
      copyAllToast: "已复制全部账号信息",
      credentialHint: "请固定网络登录使用，发现首登异常请在 24 小时内联系客服。",
      primaryCtas: [{ label: "打开 Suno 官网 (suno.com)", url: "https://suno.com", variant: "primary" }],
      guideTitle: "登录步骤",
      guideSteps: [
        { lead: "第 1 步：", text: "打开 suno.com 使用邮箱与密码登录。" },
        { lead: "第 2 步：", text: "确认 Pro 订阅状态正常后即可开始 AI 音乐创作。" },
      ],
    },
  },
  perplexity_pro_1m: {
    skuKey: "perplexity_pro_1m",
    title: "Perplexity Pro 1个月激活CDK（限欧区条件新号·仅保激活）",
    shortLabel: "Perplexity Pro 1月",
    category: "voice_ai",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "voucher",
    buyerProcessingStatusLabel: "正在发放 CDK",
    buyerWaitingStatusLabel: "等待发放 CDK",
    buyerCompletedStatusLabel: "CDK 已发出",
    stepperSteps: ["核对激活条件", "获取 CDK", "前往激活页开通"],
    chibiUnusedBubble: "仅限欧洲 VPN 注册 Gmail 的新 Perplexity 账号使用，仅保套餐激活哦！",
    chibiWaitingBubble: "正在提取 Perplexity Pro CDK 激活码…",
    chibiCompletedBubble: "CDK 已出好啦，请前往 aizugo.com 激活！",
    courierNodes: ["核对兑换码", "自动发码", "提取 CDK"],
    courierValidatingCaption: "正在核对兑换码…",
    courierPurchasingCaption: "正在提取 Perplexity Pro CDK…",
    courierWaitingCaption: "系统已受理订单，完成后本页自动展示 CDK",
    courierWaitingPill: "等待发码中",
    waitingTips: [
      "仅限新创建 Perplexity 账号，Gmail 须通过欧洲地区 VPN 注册",
      "仅保修套餐激活服务，不保修附赠 Credit 数量",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "Perplexity Pro CDK 已就绪！",
    bloomSub: "请核对账号条件后前往 aizugo.com 激活…",
    manualRefreshCompletedToast: "CDK 已就绪，请前往激活页完成开通！",
    directConfig: {
      unusedTitle: "确认提货获取 Perplexity Pro 激活 CDK",
      unusedSubtitle: "现货秒发 1 个月 Pro 激活码（aizugo.com 激活）。",
      noticeItems: [
        { lead: "严格新号限制：", text: "仅限新创建的 Perplexity 账号；Gmail 邮箱必须通过欧洲地区 VPN 注册，曾被平台撤销过订阅的账号不适用。" },
        {
          lead: "激活地址：",
          text: "请前往 ",
          linkLabel: "aizugo.com",
          linkUrl: "https://aizugo.com",
          tail: " 输入 CDK 激活，切勿直接用于老号。",
        },
        { lead: "保修边界：", text: "仅保修套餐激活成功（1 个月 Pro），不保修附赠 Credit 数量及个人账号后续状态；激活后不可退换。" },
      ],
      checkboxText: "我已确认账号为欧洲 VPN 注册 Gmail 的新 Perplexity 号，并知晓仅保激活",
      submitLabel: "确认提货 · 立即获取 CDK",
      submittingLabel: "正在发放 CDK，请稍等…",
      submitCompletedToast: "提货成功，CDK 已在页面显示！",
      submitWaitingToast: "订单已受理，请稍候自动发码。",
      waitingTitle: "正在等待 CDK 发放",
      waitingFallbackEta: "现货秒发，一般数秒内自动显示 CDK 激活码。",
      waitingNote: "如未刷新请手动点一次刷新。",
      completedBannerTitle: "CDK 已发出，请前往 aizugo.com 激活",
      credentialsHeading: "你的 Perplexity Pro CDK",
      copyAllToast: "已复制 CDK 信息",
      credentialHint: "激活前请再次确认新号与欧洲 VPN 注册条件。",
      primaryCtas: [{ label: "前往激活页 (aizugo.com)", url: "https://aizugo.com", variant: "primary" }],
      guideTitle: "激活步骤",
      guideSteps: [
        { lead: "第 1 步：", text: "确认当前 Perplexity 为符合条件的新账号（Gmail 为欧洲地区 VPN 注册）。" },
        { lead: "第 2 步：", text: "打开 aizugo.com 输入上方 CDK 激活码，按提示完成 1 个月 Pro 激活。" },
      ],
    },
  },

  gpt_plus_24h: {
    skuKey: "gpt_plus_24h",
    title: "ChatGPT Plus 独享成品号（24h首登保·支持Codex）",
    shortLabel: "GPT Plus 24h保",
    category: "chatgpt",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
    stepperSteps: ["确认须知", "自动出号", "登录改邮"],
    chibiUnusedBubble: "特惠短保款现货秒发，支持 Codex！首登后请立刻改绑个人邮箱（仅 24h 首登保）",
    chibiWaitingBubble: "正在为你自动提取 ChatGPT Plus 账号信息…",
    chibiCompletedBubble: "账号已经出好啦，首登后记得第一时间改绑个人登录邮箱！",
    courierNodes: ["核对兑换码", "自动出号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码，马上安排出号…",
    courierPurchasingCaption: "正在自动提取成品账号信息，一般数秒内完成…",
    courierWaitingCaption: "系统已受理订单，正在等待账号交付，完成后本页自动展示账密",
    courierWaitingPill: "等待出号中",
    waitingTips: [
      "正在自动提取 ChatGPT Plus 账号密码，请稍候片刻",
      "完成后页面会自动展示账密与本页内置 2FA 6 位动态码",
      "首登成功后请第一时间将登录邮箱改绑为自己的个人邮箱",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已就绪！",
    bloomSub: "已出号，正在为你展开完整登录信息…",
    manualRefreshCompletedToast: "成品号已出货，完整登录信息已展示在页面中！",
    directConfig: makeChatGptDirectConfig("plus_24h"),
  },

  gpt_plus_king_30d: {
    skuKey: "gpt_plus_king_30d",
    title: "ChatGPT Plus 独享成品号（30天全保·Gmail一号一卡·禁Codex）",
    shortLabel: "GPT Plus 一卡30天",
    category: "chatgpt",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
    stepperSteps: ["确认须知", "自动出号", "登录改邮"],
    chibiUnusedBubble: "Gmail 一号一卡 30 天全保现货秒发！注意本款严禁使用 Codex，首登立刻改绑个人邮箱",
    chibiWaitingBubble: "正在为你自动提取 ChatGPT Plus 独享账号信息…",
    chibiCompletedBubble: "账号已经出好啦，首登后立刻改绑个人邮箱，记得勿改密码和 2FA，也别用 Codex 哦！",
    courierNodes: ["核对兑换码", "自动出号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码，马上安排出号…",
    courierPurchasingCaption: "正在自动提取成品账号信息，一般数秒内完成…",
    courierWaitingCaption: "系统已受理订单，正在等待账号交付，完成后本页自动展示账密",
    courierWaitingPill: "等待出号中",
    waitingTips: [
      "正在自动提取 ChatGPT Plus 独享账号密码，请稍候片刻",
      "完成后页面会自动展示账密与本页内置 2FA 6 位动态码",
      "首登后请改绑个人邮箱、勿改密/2FA，且严禁使用 Codex",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已就绪！",
    bloomSub: "已出号，正在为你展开完整登录信息…",
    manualRefreshCompletedToast: "成品号已出货，完整登录信息已展示在页面中！",
    directConfig: makeChatGptDirectConfig("plus_king"),
  },

  gpt_plus_student_4m: {
    skuKey: "gpt_plus_student_4m",
    title: "ChatGPT Plus 学生版成品号（4个月套餐·24h现配·30天保）",
    shortLabel: "GPT Plus 学生4月",
    category: "chatgpt",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在提交 24h 配号",
    buyerWaitingStatusLabel: "24h 人工现配中",
    buyerCompletedStatusLabel: "已出号，验号后可改资料",
    stepperSteps: ["确认须知", "24h 现配", "验号改资料"],
    chibiUnusedBubble: "4 个月学生版套餐！确认后进入 24 小时人工现配，排单中不可取消，验号后可改全套资料",
    chibiWaitingBubble: "已进入 24 小时人工配号队列，配好后回本页就能看到完整账号哦！",
    chibiCompletedBubble: "4 个月学生版账号已出好！验号正常后记得自行修改全套资料并妥善保存！",
    courierNodes: ["核对兑换码", "24h 人工配号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码，准备提交配号队列…",
    courierPurchasingCaption: "正在提交 24 小时现配订单，请稍等…",
    courierWaitingCaption: "已受理订单，正在 24 小时人工现配中，配好后本页自动展示账密",
    courierWaitingPill: "24h 配号中",
    waitingTips: [
      "4 个月学生版为人工现配，预计 24 小时内出号，关掉页面也不会掉队",
      "排单处理中不支持中途取消，如遇缺货系统会自动全额退",
      "出号验号正常后，你可以自行修改密码、邮箱与 2FA 等全部资料",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已配好！",
    bloomSub: "4 个月学生版已出号，正在为你展开登录信息…",
    manualRefreshCompletedToast: "学生版成品号已出货，完整登录信息已展示在页面中！",
    directConfig: makeChatGptDirectConfig("plus_student_4m"),
  },

  gpt_go_1m: {
    skuKey: "gpt_go_1m",
    title: "ChatGPT Go 独享成品号（1个月套餐·30天全保·支持Codex）",
    shortLabel: "GPT Go 1月",
    category: "chatgpt",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
    stepperSteps: ["确认须知", "自动出号", "登录改邮"],
    chibiUnusedBubble: "高性价比 Go 独享月卡现货秒发！30 天全保且支持 Codex，首登立刻改绑个人邮箱",
    chibiWaitingBubble: "正在为你自动提取 ChatGPT Go 账号信息…",
    chibiCompletedBubble: "Go 账号已经出好啦，首登后记得第一时间改绑个人邮箱，勿改密码和 2FA！",
    courierNodes: ["核对兑换码", "自动出号", "提取账密"],
    courierValidatingCaption: "正在核对兑换码，马上安排出号…",
    courierPurchasingCaption: "正在自动提取成品账号信息，一般数秒内完成…",
    courierWaitingCaption: "系统已受理订单，正在等待账号交付，完成后本页自动展示账密",
    courierWaitingPill: "等待出号中",
    waitingTips: [
      "正在自动提取 ChatGPT Go 账号密码，请稍候片刻",
      "完成后页面会自动展示账密、辅助邮箱与本页内置 2FA 6 位动态码",
      "首登成功后请立即改绑个人邮箱，勿改密码与 2FA",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "账号已就绪！",
    bloomSub: "已出号，正在为你展开完整登录信息…",
    manualRefreshCompletedToast: "Go 成品号已出货，完整登录信息已展示在页面中！",
    directConfig: makeChatGptDirectConfig("go"),
  },

  gmail_aged_2010_2022: {
    skuKey: "gmail_aged_2010_2022",
    title: "Gmail 随机老号 2010-2022（带辅邮/2FA·24h首登保）",
    shortLabel: "Gmail 随机老号",
    category: "gmail",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
    stepperSteps: ["确认须知", "自动出号", "首登验号"],
    chibiUnusedBubble: "2010-2022 随机老号，带辅助邮箱或 2FA 密钥，24h 首登保！",
    chibiWaitingBubble: "正在为你自动提取随机年份 Gmail 老号…",
    chibiCompletedBubble: "老号已出好啦，独立干净节点首登，稳用 3-7 天再改安全项！",
    courierNodes: ["核对兑换码", "自动出号", "提取账密与辅邮"],
    courierValidatingCaption: "正在核对兑换码，马上出号…",
    courierPurchasingCaption: "正在提取 2010-2022 Gmail 老号信息…",
    courierWaitingCaption: "系统已受理订单，完成后本页自动展示账密与辅邮/2FA",
    courierWaitingPill: "等待出号中",
    waitingTips: [
      "正在自动提取 2010-2022 年份随机老号账密与辅助邮箱/2FA",
      "请使用独立干净网络节点首登，避免公共节点触发手机二次验证",
      "享 24 小时首登质保，首登成功即质保结束",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "Gmail 随机老号已就绪！",
    bloomSub: "已出号，正在为你展开账密与辅邮/2FA…",
    manualRefreshCompletedToast: "Gmail 随机老号已出货，请按指引首登验号！",
    directConfig: makeGmailDirectConfig({
      subtitle: "2010-2022 年份随机老号 Gmail（带辅助邮箱或 2FA 密钥），支持本页实时生成 6 位动态码，24 小时首登质保。",
      has2fa: true,
      detailNotice: {
        lead: "老号登录与质保边界：",
        text: "请使用独立干净节点首登，首登成功即质保结束（不保第三方业务或 Google 附加服务资格）；稳用 3-7 天后再按序修改安全项。",
      },
    }),
  },

  gmail_clean_aged_2fa: {
    skuKey: "gmail_clean_aged_2fa",
    title: "Gmail 纯净老号 2009-2022（未过服务·带辅邮2FA·24h首登保）",
    shortLabel: "Gmail 纯净老号",
    category: "gmail",
    productType: "account",
    fulfillmentFlow: "direct_account",
    deliveryFormat: "email_pass",
    buyerProcessingStatusLabel: "正在出号",
    buyerWaitingStatusLabel: "等待配号出货",
    buyerCompletedStatusLabel: "已出号，直接登录",
    stepperSteps: ["确认须知", "自动出号", "首登验号"],
    chibiUnusedBubble: "2009-2022 纯净老号（未过服务）带辅邮 + 2FA，本页直取 6 位码，24h 首登保！",
    chibiWaitingBubble: "正在为你自动提取纯净 Gmail 老号信息…",
    chibiCompletedBubble: "纯净老号已出好啦，首登后建议稳用 3-7 天再改安全项！",
    courierNodes: ["核对兑换码", "自动出号", "提取账密与2FA"],
    courierValidatingCaption: "正在核对兑换码，马上出号…",
    courierPurchasingCaption: "正在提取 2009-2022 纯净 Gmail 老号与辅邮/2FA…",
    courierWaitingCaption: "系统已受理订单，完成后本页自动展示账密、辅邮与 2FA",
    courierWaitingPill: "等待出号中",
    waitingTips: [
      "正在自动提取 2009-2022 纯净未过服务老号账密、辅助邮箱与 2FA 密钥",
      "支持本页内置 6 位动态验证码获取器",
      "享 24 小时首登质保，首登成功即质保结束",
    ],
    pokeLines: GENERIC_SLOT_POKE_LINES,
    bloomTitle: "Gmail 纯净老号已就绪！",
    bloomSub: "已出号，正在为你展开账密、辅邮与 2FA 动态码…",
    manualRefreshCompletedToast: "Gmail 纯净老号已出货，请按指引首登验号！",
    directConfig: makeGmailDirectConfig({
      subtitle: "2009-2022 年份纯净未过服务老号 Gmail（带辅助邮箱与 2FA 密钥），支持本页实时生成 6 位动态码，24 小时首登质保。",
      has2fa: true,
      detailNotice: {
        lead: "纯净老号稳用提醒：",
        text: "独立干净节点首登，不含预设试用订阅；首登成功即质保结束，稳用 3-7 天后再按序修改辅助邮箱、2FA 与密码。",
      },
    }),
  },
};

export const ALL_SKU_KEYS: SkuKey[] = [
  "ultra_shared_slot",
  "ultra_shared_slot_random",
  "ultra_exclusive_slot",
  "ultra_exclusive_admin",
  "ultra_admin_mother",
  "gemini_pro_1m_slot_5tb",
  "gemini_pro_3m_slot",
  "gemini_plus_12m_link",
  "gpt_plus_apple_new",
  "gpt_plus_king_30d",
  "gpt_plus_24h",
  "gpt_plus_student_4m",
  "gpt_go_1m",
  "gpt_pro_100",
  "gpt_pro_100_x5",
  "gpt_pro_200",
  "gpt_pro_500",
  "gpt_business_slot_1m",
  "gpt_business_slot_renewable",
  "gpt_plus_apple",
  "gpt_plus_ggpay",
  "claude_api_10m",
  "claude_api_50m",
  "claude_api_100m",
  "claude_api_200m",
  "codex_api_10m",
  "codex_api_50m",
  "codex_api_100m",
  "codex_api_200m",
  "codex_api_500m",
  "deepseek_api_30",
  "gemini_api_vibi_10",
  "gmail_vip_2fa",
  "gmail_kr_aged_2fa",
  "gmail_clean_aged_2fa",
  "gmail_aged_2010_2022",
  "gmail_ytb_trial",
  "gmail_new_recovery",
  "gmail_multi_trial",
  "gmail_old_ytb_trial",
  "elevenlabs_131k",
  "elevenlabs_300k",
  "elevenlabs_1m",
  "minimax_300k",
  "suno_pro_1m",
  "perplexity_pro_1m",
  "capcut_pro_1m_new",
  "capcut_pro_6_7m",
  "canva_pro_1m",
  "adobe_cc_account_1m",
  "adobe_cc_slot_1m",
  "office_365_2y",
  "meitu_vip_plus_30d",
  "capcut_pro_30d",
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
    buyerProcessingStatusLabel: "正在处理中",
    buyerWaitingStatusLabel: fallbackFlow === "google_ultra_slot" ? "排队拉人中" : "排队处理中",
    buyerCompletedStatusLabel: "已完成",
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
