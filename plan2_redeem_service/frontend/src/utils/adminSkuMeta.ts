import type { FulfillmentFlow, ProductType, SkuKey } from "../types/api";
import { isKnownSkuKey, resolveFulfillmentFlow } from "./skuProfiles";

export interface AdminSkuMeta {
  adminDeliveryModeTitle: string;
  adminIssueHint: string;
  adminDeliveryLabel: string;
  adminOrderTagLabel: string;
  adminWaitingStatusLabel: string;
  adminCompletedStatusLabel: string;
}

function makeClaudeVip2AdminMeta(quota: "10M" | "50M"): AdminSkuMeta {
  return {
    adminDeliveryModeTitle: "API 额度秒发（VIP2）",
    adminIssueHint: `Claude API ${quota} 额度（VIP2 线路，api.nghimmo.com，30 天全保），买家打开链接点确认即可秒发 API 兑换码 / 密钥。`,
    adminDeliveryLabel: "交付 API 凭据",
    adminOrderTagLabel: "API",
    adminWaitingStatusLabel: "等待发放 API",
    adminCompletedStatusLabel: "已发 API 完成",
  };
}

function makeClaudeVip3AdminMeta(quota: "100M" | "200M"): AdminSkuMeta {
  return {
    adminDeliveryModeTitle: "API 额度秒发（VIP3）",
    adminIssueHint: `Claude API ${quota} 额度（VIP3 线路，redeem.teamsoclo.site 换 Key，Base URL gpt.teamsoclo.site，30 天全保），买家点确认秒发 CDK。`,
    adminDeliveryLabel: "交付 API 凭据",
    adminOrderTagLabel: "API",
    adminWaitingStatusLabel: "等待发放 API",
    adminCompletedStatusLabel: "已发 API 完成",
  };
}

function makeCodexVip2AdminMeta(quota: "10M" | "50M" | "100M" | "200M" | "500M"): AdminSkuMeta {
  return {
    adminDeliveryModeTitle: "Codex API 秒发（VIP2）",
    adminIssueHint: `Codex API ${quota} 额度（VIP2 线路，redeem.teamsoclo.site 换 Key，Base URL gpt.teamsoclo.site/v1，支持 gpt-6.1-sol / gpt-6-sol / gpt-6-luna / gpt-5.6-sol，30 天全保），买家点确认秒发 CDK。`,
    adminDeliveryLabel: "交付 API 凭据",
    adminOrderTagLabel: "Codex API",
    adminWaitingStatusLabel: "等待发放 API",
    adminCompletedStatusLabel: "已发 API 完成",
  };
}

function makeElevenLabsAdminMeta(credits: "131K" | "300K" | "1M"): AdminSkuMeta {
  return {
    adminDeliveryModeTitle: "Vibi.Pro 激活码秒发",
    adminIssueHint: `ElevenLabs ${credits} 语音积分（Vibi.Pro 合作平台激活码，非官网直充，积分长期有效，激活后不支持退换），买家点确认即可秒发。`,
    adminDeliveryLabel: "交付激活码",
    adminOrderTagLabel: "券码",
    adminWaitingStatusLabel: "等待发激活码",
    adminCompletedStatusLabel: "已发激活码完成",
  };
}

export const ADMIN_SKU_META: Record<SkuKey, AdminSkuMeta> = {
  ultra_shared_slot: {
    adminDeliveryModeTitle: "共享车位（排队拉进家庭组）",
    adminIssueHint:
      "买家打开提货链接后填写自己的 Gmail，系统自动校验并排队发 Google 家庭组邀请（一般 3-7 小时，最晚 24 小时）。",
    adminDeliveryLabel: "收邀请邮箱",
    adminOrderTagLabel: "车位",
    adminWaitingStatusLabel: "排队拉人中",
    adminCompletedStatusLabel: "已完成",
  },
  ultra_shared_slot_random: {
    adminDeliveryModeTitle: "共享车位 · 随机积分（排队拉进家庭组）",
    adminIssueHint:
      "买家填写 Gmail 排队拉入 Google 家庭组（随机积分版本，与 0 积分版本各自独立配额）。",
    adminDeliveryLabel: "收邀请邮箱",
    adminOrderTagLabel: "车位",
    adminWaitingStatusLabel: "排队拉人中",
    adminCompletedStatusLabel: "已完成",
  },
  ultra_exclusive_slot: {
    adminDeliveryModeTitle: "全额独享席位 · Antigravity专用（排队发家庭组邀请）",
    adminIssueHint:
      "买家填写自己的 Gmail 排队接收家庭组邀请，100% 独享整组 Ultra x20 满血配额（仅限 Antigravity 使用，请勿启动 VEO3 / Google Flow；个人 Gmail 换绑支持费 38 元/次）。",
    adminDeliveryLabel: "收邀请邮箱",
    adminOrderTagLabel: "独享席位",
    adminWaitingStatusLabel: "排队发邀请中",
    adminCompletedStatusLabel: "已完成",
  },
  ultra_exclusive_admin: {
    adminDeliveryModeTitle: "独享整组（先邀店邮·直连排队）",
    adminIssueHint:
      "买家需先关闭付款资料并建家庭组、向店铺会员邮箱发邀请，再提交常用管理员 Gmail 排队进组（兼容历史先领号后登记单）。",
    adminDeliveryLabel: "商店套餐邮箱",
    adminOrderTagLabel: "商店号",
    adminWaitingStatusLabel: "排队进组中",
    adminCompletedStatusLabel: "已完成",
  },
  ultra_admin_mother: {
    adminDeliveryModeTitle: "成品母号 · 管理员主号 · 24h 配号 · 无月保",
    adminIssueHint:
      "Google AI Ultra 20X 独享成品母号（管理员主号，24 小时内人工现配，交付后 30 分钟内仅核验 Ultra 20X 订阅状态），提交后系统自动轮询上游并回显管理员邮箱、密码与 2FA 密钥。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "24h 人工配号中",
    adminCompletedStatusLabel: "已出号完成",
  },
  gpt_plus_apple: {
    adminDeliveryModeTitle: "成品号秒发（VIP PRO精选版）",
    adminIssueHint:
      "ChatGPT Plus 独享成品号（VIP PRO精选版·30 天全保），买家打开链接点确认后秒发账密与 2FA 密钥（前端内置 6 位动态取码）。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
  },
  gpt_plus_ggpay: {
    adminDeliveryModeTitle: "成品号秒发（VIP标准版）",
    adminIssueHint:
      "ChatGPT Plus 独享成品号（VIP标准版·30 天全保），买家打开链接点确认后秒发账密与 2FA 密钥（前端内置 6 位动态取码）。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
  },
  gpt_pro_100: {
    adminDeliveryModeTitle: "成品号 · 10x升级版 · 24h配号",
    adminIssueHint:
      "ChatGPT Pro 100 独享成品号（10x升级版·24 小时内人工现配·排单不可取消·7 天双保），提交后系统自动轮询上游并回显账密与 2FA。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "24h 人工配号中",
    adminCompletedStatusLabel: "已出号完成",
  },
  gpt_pro_100_x5: {
    adminDeliveryModeTitle: "成品号 · 经典5X档 · 24h配号",
    adminIssueHint:
      "ChatGPT Pro 100 独享成品号（经典5X档·24 小时内人工现配·排单不可取消·7 天仅保掉订阅不保封号·勿改邮箱/2FA），提交后系统自动轮询上游并回显账密与 2FA。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "24h 人工配号中",
    adminCompletedStatusLabel: "已出号完成",
  },
  gpt_pro_200: {
    adminDeliveryModeTitle: "成品号 · 20x进阶旗舰 · 24h配号",
    adminIssueHint:
      "ChatGPT Pro 200 独享成品号（20x进阶旗舰·24 小时内人工现配·排单不可取消·1 天质保仅保掉订阅不保封号），提交后系统自动轮询上游并支持 TG 极速取号回显账密与 2FA。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "24h 人工配号中",
    adminCompletedStatusLabel: "已出号完成",
  },
  gpt_pro_500: {
    adminDeliveryModeTitle: "成品号 · 50x满血顶配 · 24h配号",
    adminIssueHint:
      "ChatGPT Pro 500 独享成品号（50x满血顶配·原生 Ultrafast·24 小时内人工现配·排单不可取消·1 天质保仅保掉订阅不保封号），提交后系统自动轮询上游并支持 TG 极速取号回显账密与 2FA。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "24h 人工配号中",
    adminCompletedStatusLabel: "已出号完成",
  },
  gmail_ytb_trial: {
    adminDeliveryModeTitle: "成品号秒发（账号密码）",
    adminIssueHint:
      "Gmail 稳定号（含 YouTube 试用资格，纯 邮箱|密码，24h 首登保），买家点击确认即可秒发邮箱与密码。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
  },
  gmail_new_recovery: {
    adminDeliveryModeTitle: "成品号秒发（账号密码）",
    adminIssueHint:
      "Gmail 独立新号（手工精养 7-15 天·全设备可登·格式 邮箱|密码·24h 首登保），买家点确认秒发。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
  },
  gmail_multi_trial: {
    adminDeliveryModeTitle: "成品号秒发（账号密码）",
    adminIssueHint:
      "Gmail 稳定号（无隐藏手机号·多订阅试用资格·纯 邮箱|密码·24h 首登保），买家点确认后秒发邮箱与密码。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
  },
  gmail_old_ytb_trial: {
    adminDeliveryModeTitle: "成品号秒发（账密 + 2FA）",
    adminIssueHint:
      "Gmail 老号（201X-202X 年份，含 YouTube 试用与 32 位 2FA 密钥，部分批次含辅助邮箱，24h 首登保），买家点确认后秒发。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
  },
  capcut_pro_30d: {
    adminDeliveryModeTitle: "成品号秒发（账号密码）",
    adminIssueHint:
      "CapCut Pro 30 天个人版成品号（限 1 台手机 + 1 台电脑登录，30 天全保），买家点确认后秒发账号密码。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
  },
  canva_pro_1m: {
    adminDeliveryModeTitle: "一次性邀请链接秒发",
    adminIssueHint:
      "Canva Pro 1 个月全保（一次性团队加入链接），买家点确认后秒发链接，先登自己 Canva 账号再点击即可开通。",
    adminDeliveryLabel: "交付加入链接",
    adminOrderTagLabel: "链接",
    adminWaitingStatusLabel: "等待发链接",
    adminCompletedStatusLabel: "已发链接完成",
  },
  gpt_business_slot_1m: {
    adminDeliveryModeTitle: "官方邮箱邀请席位（自动开通·单月）",
    adminIssueHint:
      "ChatGPT Business 独享席位（自己邮箱·自动开通·30 天全保·单月不可续，提交即自动占座，前端已启用邮箱二次输入与弹窗确认）。",
    adminDeliveryLabel: "收邀请邮箱",
    adminOrderTagLabel: "席位",
    adminWaitingStatusLabel: "排队发邀请中",
    adminCompletedStatusLabel: "已完成",
  },
  gpt_business_slot_renewable: {
    adminDeliveryModeTitle: "官方邮箱邀请席位（旗舰可续费）",
    adminIssueHint:
      "ChatGPT Business 旗舰可续费席位（自己邮箱·可按月续费保留工作区·最晚 24h 发邀请·30 天全保，前端已启用邮箱二次输入与弹窗确认）。",
    adminDeliveryLabel: "收邀请邮箱",
    adminOrderTagLabel: "可续席位",
    adminWaitingStatusLabel: "排队发邀请中",
    adminCompletedStatusLabel: "已完成",
  },
  adobe_cc_account_1m: {
    adminDeliveryModeTitle: "成品号秒发（3 段 Adobe 凭据）",
    adminIssueHint:
      "Adobe CC 全套 1 个月成品号（100GB 云存储，交付 账号邮箱|邮箱密码|Adobe密码，限 2 台设备，请勿改绑定邮箱，30 天全保）。",
    adminDeliveryLabel: "交付 Adobe 账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
  },
  adobe_cc_slot_1m: {
    adminDeliveryModeTitle: "官方团队邀请席位（支持自助换组）",
    adminIssueHint:
      "Adobe CC 全套官方团队席位（买家填自己的 Adobe 账号邮箱，不限 Gmail，含 AI 积分，支持 reseller.ado-besoft.com/status 自助状态/换组，30 天全保）。",
    adminDeliveryLabel: "Adobe 邮箱",
    adminOrderTagLabel: "席位",
    adminWaitingStatusLabel: "排队发邀请中",
    adminCompletedStatusLabel: "已完成",
  },
  claude_api_10m: makeClaudeVip2AdminMeta("10M"),
  claude_api_50m: makeClaudeVip2AdminMeta("50M"),
  claude_api_100m: makeClaudeVip3AdminMeta("100M"),
  claude_api_200m: makeClaudeVip3AdminMeta("200M"),
  codex_api_10m: makeCodexVip2AdminMeta("10M"),
  codex_api_50m: makeCodexVip2AdminMeta("50M"),
  codex_api_100m: makeCodexVip2AdminMeta("100M"),
  codex_api_200m: makeCodexVip2AdminMeta("200M"),
  codex_api_500m: makeCodexVip2AdminMeta("500M"),
  elevenlabs_131k: makeElevenLabsAdminMeta("131K"),
  elevenlabs_300k: makeElevenLabsAdminMeta("300K"),
  elevenlabs_1m: makeElevenLabsAdminMeta("1M"),
  gemini_pro_1m_slot_5tb: {
    adminDeliveryModeTitle: "家庭组席位邀请（5TB+Flow+反重力）",
    adminIssueHint:
      "Gemini Pro 1个月家庭组席位（含 5TB 云盘、Flow、Antigravity，1 个月全保；家庭组共享每周反重力配额不保后入用户充足，入组后换 Gmail 收 50% 费用）。买家提交未进家庭组的个人 Gmail 后排队发邀请。",
    adminDeliveryLabel: "买家 Gmail",
    adminOrderTagLabel: "席位",
    adminWaitingStatusLabel: "排队发邀请中",
    adminCompletedStatusLabel: "邀请已发出",
  },
  gemini_pro_3m_slot: {
    adminDeliveryModeTitle: "家庭组席位邀请（3个月·高级模型）",
    adminIssueHint:
      "Gemini Pro 3个月家庭组席位（每月共享 1k 积分，30-60 分钟发邀请，过期未加入不补发，不含反重力保修承诺）。",
    adminDeliveryLabel: "买家 Gmail",
    adminOrderTagLabel: "席位",
    adminWaitingStatusLabel: "排队发邀请中",
    adminCompletedStatusLabel: "邀请已发出",
  },
  gemini_plus_12m_link: {
    adminDeliveryModeTitle: "一次性开通链接秒发（自备卡·6h售后）",
    adminIssueHint:
      "Gemini Plus 12个月开通链接，买家须先关闭付款资料并自备银行卡或 MOMO，仅下单后 6 小时内提供售后支持。",
    adminDeliveryLabel: "开通链接",
    adminOrderTagLabel: "链接",
    adminWaitingStatusLabel: "等待发放链接",
    adminCompletedStatusLabel: "链接已发出",
  },
  gmail_vip_2fa: {
    adminDeliveryModeTitle: "成品号秒发（账密 + 2FA）",
    adminIssueHint:
      "Gmail VIP 精养号（带 32 位 2FA 密钥，内置 6 位动态取码，24h 首登保），买家点确认后秒发。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
  },
  gmail_kr_aged_2fa: {
    adminDeliveryModeTitle: "成品号秒发（账密 + 2FA）",
    adminIssueHint:
      "韩国 Gmail 老号 2009-2023（带 32 位 2FA 密钥，内置 6 位动态取码，24h 首登保），买家点确认后秒发。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
  },
  gpt_plus_apple_new: {
    adminDeliveryModeTitle: "成品号秒发（VIP PRO通道·30天全保）",
    adminIssueHint:
      "ChatGPT Plus 独享成品号（VIP PRO通道，30 天全保；首登需改绑个人登录邮箱，勿改密码与 2FA），买家点确认后秒发账密与 2FA 密钥。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
  },
  capcut_pro_1m_new: {
    adminDeliveryModeTitle: "成品号秒发（账号密码）",
    adminIssueHint:
      "CapCut Pro 1个月个人版成品号（新版通道，限 1 台手机 + 1 台电脑登录，30 天全保）。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
  },
  capcut_pro_6_7m: {
    adminDeliveryModeTitle: "成品号秒发（6-7个月全保）",
    adminIssueHint:
      "CapCut Pro 6-7个月个人版成品号（建议固定单设备与稳定网络，6-7 个月全保）。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
  },
  deepseek_api_30: {
    adminDeliveryModeTitle: "Vibi API 兑换码秒发（$30·1个月全保）",
    adminIssueHint:
      "DeepSeek API $30 额度（Vibi.top 聚合平台兑换，非 DeepSeek 官网直充，忙线可切备用模型），激活后不退换。",
    adminDeliveryLabel: "交付兑换码",
    adminOrderTagLabel: "API",
    adminWaitingStatusLabel: "等待发码中",
    adminCompletedStatusLabel: "已发码完成",
  },
  gemini_api_vibi_10: {
    adminDeliveryModeTitle: "Vibi API 兑换码秒发（$10·1个月全保）",
    adminIssueHint:
      "Gemini API $10 额度（Vibi.top 聚合平台兑换，非 Google 官方 API Key，忙线可切备用版本），激活后不退换。",
    adminDeliveryLabel: "交付兑换码",
    adminOrderTagLabel: "API",
    adminWaitingStatusLabel: "等待发码中",
    adminCompletedStatusLabel: "已发码完成",
  },
  minimax_300k: {
    adminDeliveryModeTitle: "Vibi.Pro 激活码秒发（300K 长期积分）",
    adminIssueHint:
      "MiniMax 语音 300K 积分（在 Vibi.Pro 兑换，积分长期有效，激活后不可退换）。",
    adminDeliveryLabel: "交付激活码",
    adminOrderTagLabel: "语音",
    adminWaitingStatusLabel: "等待发码中",
    adminCompletedStatusLabel: "已发码完成",
  },
  office_365_2y: {
    adminDeliveryModeTitle: "成品号秒发（5设备·2年保）",
    adminIssueHint:
      "Office 365 家庭版成品号（支持 5 台设备，2 年保；忘记密码不保，不建议依赖 OneDrive）。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
  },
  meitu_vip_plus_30d: {
    adminDeliveryModeTitle: "成品号秒发（手机号+密码·单设备）",
    adminIssueHint:
      "Meitu Vip+ 美图 30 天成品号（登录需改默认区号，严格单台固定设备登录一次）。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
  },
  suno_pro_1m: {
    adminDeliveryModeTitle: "成品号秒发（24h 首登保）",
    adminIssueHint:
      "Suno Pro 1 个月套餐成品号（邮箱|密码，部分含辅助邮箱，仅享 24 小时首登质保）。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
  },
  perplexity_pro_1m: {
    adminDeliveryModeTitle: "CDK 激活码秒发（限欧区条件新号）",
    adminIssueHint:
      "Perplexity Pro 1个月 CDK（在 aizugo.com 激活；仅限欧洲 VPN 注册的 Gmail 新账号，仅保套餐激活，上游低库存限 2 件/单）。",
    adminDeliveryLabel: "交付 CDK",
    adminOrderTagLabel: "CDK",
    adminWaitingStatusLabel: "等待发放 CDK",
    adminCompletedStatusLabel: "已发 CDK",
  },
  gpt_plus_24h: {
    adminDeliveryModeTitle: "成品号秒发（24h首登保·支持Codex）",
    adminIssueHint:
      "ChatGPT Plus 独享成品号（特惠短保款，仅享 24 小时首登质保；首登后须立即改绑个人登录邮箱），买家点确认后秒发账密与 2FA 密钥。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
  },
  gpt_plus_king_30d: {
    adminDeliveryModeTitle: "成品号秒发（30天全保·Gmail一号一卡·禁Codex）",
    adminIssueHint:
      "ChatGPT Plus 独享成品号（Gmail 一号一卡一 IP，30 天全保按未使用天数比例退款；首登须立即改绑个人邮箱，禁改密/2FA，严禁使用 Codex）。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
  },
  gpt_plus_student_4m: {
    adminDeliveryModeTitle: "学生版 4 个月成品号（24h现配·30天保）",
    adminIssueHint:
      "ChatGPT Plus 学生版 4 个月成品号（24 小时内人工现配，排单中不可取消；交付起 30 天保，验号正常后可自行修改全部资料）。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "24h 人工配号中",
    adminCompletedStatusLabel: "已出号完成",
  },
  gpt_go_1m: {
    adminDeliveryModeTitle: "Go 独享成品号秒发（30天全保·支持Codex）",
    adminIssueHint:
      "ChatGPT Go 1 个月独享成品号（含账密、2FA 与辅助邮箱，支持 Codex；首登须立即改绑个人邮箱，禁改密/2FA，30 天全保）。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
  },
  gmail_aged_2010_2022: {
    adminDeliveryModeTitle: "成品号秒发（2010-2022随机老号·带辅邮/2FA）",
    adminIssueHint:
      "Gmail 2010-2022 随机老号（带辅助邮箱或 2FA 密钥，内置 6 位动态取码，24h 首登保），买家点确认后秒发。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
  },
  gmail_clean_aged_2fa: {
    adminDeliveryModeTitle: "成品号秒发（2009-2022纯净老号·带辅邮2FA）",
    adminIssueHint:
      "Gmail 2009-2022 纯净未过服务老号（带辅助邮箱 + 2FA 密钥，内置 6 位动态取码，24h 首登保），买家点确认后秒发。",
    adminDeliveryLabel: "交付账号",
    adminOrderTagLabel: "成品",
    adminWaitingStatusLabel: "等待配号出货",
    adminCompletedStatusLabel: "已出号完成",
  },
};

export function getAdminSkuMeta(
  skuKey: SkuKey | string | null | undefined,
  productType?: ProductType | null,
  backendFlow?: FulfillmentFlow | null
): AdminSkuMeta {
  if (isKnownSkuKey(skuKey)) {
    return ADMIN_SKU_META[skuKey];
  }
  const fallbackFlow = resolveFulfillmentFlow(skuKey, productType, backendFlow);
  return {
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
    adminWaitingStatusLabel: fallbackFlow === "google_ultra_slot" ? "排队拉人中" : "排队处理中",
    adminCompletedStatusLabel: "已完成",
  };
}
