from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import time
from typing import Any, Iterable, Optional

import httpx


logger = logging.getLogger(__name__)

LEGACY_CODE_PREFIXES = frozenset(
    {
        "U20S",
        "U20R",
        "U20E",
        "GPTA",
        "GPTG",
        "GPTP",
        "GMLY",
        "GMLR",
        "GMLM",
        "GMLO",
        "CC30",
    }
)
ACTIVE_CODE_PREFIXES = frozenset(
    {
        "U20F",
        "CNVA",
        "GPTB",
        "GPTR",
        "GP2H",
        "GP5H",
        "ADBA",
        "ADBS",
        "CL10",
        "CL50",
        "CL1H",
        "CL2H",
        "CX10",
        "CX50",
        "CX1H",
        "CX2H",
        "CX5H",
        "EL13",
        "EL30",
        "EL1M",
        "GP1M",
        "GP3M",
        "GP12",
        "GMVP",
        "GMKR",
        "GPAN",
        "CC1M",
        "CC6M",
        "DS30",
        "GV10",
        "MM30",
        "O365",
        "MTVP",
        "SUNO",
        "PPLX",
        "GP24",
        "GPK3",
        "GPS4",
        "GPGO",
        "GMLA",
        "GMLC",
    }
)


def compile_plan2_code_re(prefixes: Iterable[str]) -> re.Pattern[str]:
    normalized = sorted(
        {str(prefix).strip().upper() for prefix in prefixes if str(prefix or "").strip()},
        key=lambda value: (-len(value), value),
    )
    if not normalized:
        raise ValueError("PLAN2_CODE_PREFIXES_EMPTY")
    joined = "|".join(re.escape(prefix) for prefix in normalized)
    return re.compile(rf"(?<![A-Za-z0-9-])(?:{joined})-[A-Z0-9]{{4}}-[A-Z0-9]{{4}}(?![A-Za-z0-9-])")


PLAN2_CODE_RE = compile_plan2_code_re(LEGACY_CODE_PREFIXES | ACTIVE_CODE_PREFIXES)
EXCLUSIVE_ADMIN_SKU_KEYS = frozenset({"ultra_exclusive_admin"})


def is_exclusive_admin_sku(sku_key: Optional[str]) -> bool:
    return bool(sku_key and sku_key in EXCLUSIVE_ADMIN_SKU_KEYS)

AOPIC_BUYER_CREATE = 1
AOPIC_BUYER_PAY = 2
AOPIC_BUYER_CONFIRM = 4
AOPIC_REFUND_CREATED = 256
AOPIC_AUTO_SEND_SUCCESS = 2048
AOPIC_REFUND_CLOSED = 32768
AOPIC_REFUND_SUCCESS = 65536
AOPIC_SELLER_SHIP = 1048576
AOPIC_BUYER_PAY_SIMPLE = 2097152

DEFAULT_SKUS_FIELDS = "sku_id,iid,num_iid,properties,properties_name,quantity,price,outer_id,status"


def build_redeem_url(public_base_url: str, code: str) -> str:
    return f"{public_base_url.rstrip('/')}/r/{code}"


SLOT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "淘宝显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接去填 Gmail 就行。\n"
    "\n"
    "【填邮箱前先查这 3 件事（都要满足）】\n"
    "1. 先关掉 Google 付款资料：https://payments.google.com/gp/w/home/settings\n"
    "2. 先退出原来的 Google 家庭组：https://g.co/yourfamily\n"
    "3. 这个 Gmail 最近 12 个月里没加过、没退过、也没被重拉过任何 Google 家庭组（Google 规定每 12 个月只能换 1 次家庭组，哪怕只进出过 1 次也会被限制加不进新组）。\n"
    "\n"
    "【提交后等多久】\n"
    "提交 Gmail 后就会马上给你占好名额并开始排队，一般 3-7 小时内发家庭组邀请，最晚 24 小时，没超过 24 小时不用催；随时点提货链接都能看进度，收到 Google 邮件点“接受邀请”就开通了。\n"
    "\n"
    "【质保和退换说明】\n"
    "1. 质保 30 天会员，不保你的 Google 账号本身；自己违规使用或反代导致封号没法保修。\n"
    "2. 本款是 0 积分/点数车位，请不要使用积分或点数，用了会被系统自动踢出家庭组且不退款。\n"
    "3. 提交邮箱后就占用了名额，如果不是商品本身问题（比如 12 个月内换过组加不进、没退旧家庭组、没关付款资料、填错邮箱等），不支持全额退款；可以补 49.9 元手续费换新 Gmail 重新拉人，或扣除 49.9 元名额成本后退还余款。"
)

SLOT_RANDOM_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "淘宝显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接去填 Gmail 就行。\n"
    "\n"
    "【填邮箱前先查这 3 件事（都要满足）】\n"
    "1. 先关掉 Google 付款资料：https://payments.google.com/gp/w/home/settings\n"
    "2. 先退出原来的 Google 家庭组：https://g.co/yourfamily\n"
    "3. 这个 Gmail 最近 12 个月里没加过、没退过、也没被重拉过任何 Google 家庭组（Google 规定每 12 个月只能换 1 次家庭组，哪怕只进出过 1 次也会被限制加不进新组）。\n"
    "\n"
    "【提交后等多久】\n"
    "提交 Gmail 后就会马上给你占好名额并开始排队，一般 3-7 小时内发家庭组邀请，最晚 24 小时，没超过 24 小时不用催；随时点提货链接都能看进度，收到 Google 邮件点“接受邀请”就开通了。\n"
    "\n"
    "【质保和退换说明】\n"
    "1. 质保 30 天会员，不保你的 Google 账号本身；自己违规使用或反代导致封号没法保修。\n"
    "2. 本款为随机积分车位（整组共用，随机 0-25,000 积分）；仅质保 30 天 Ultra 会员，积分不保修（积分耗尽、加入延迟或 Google 停止 Veo 3 低优先模式均不保修不退款）。\n"
    "3. 提交邮箱后就占用了名额，如果不是商品本身问题（比如 12 个月内换过组加不进、没退旧家庭组、没关付款资料、填错邮箱等），不支持全额退款；可以补 49.9 元手续费换新 Gmail 重新拉人，或扣除 49.9 元名额成本后退还余款。"
)

SLOT_ANTIGRAVITY_EXCLUSIVE_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "付款后即可点上方提货链接提交你自己的 Gmail，排队接收 Google 家庭组邀请（100% 独享完整 Family x20 Ultra 额度，不与其他买家共享额度）。\n"
    "\n"
    "【填邮箱前先查这 3 件事（都要满足）】\n"
    "1. 先关掉 Google 付款资料：https://payments.google.com/gp/w/home/settings （确保满足地区与付款资料要求，避免接受邀请时提示地区不符）\n"
    "2. 先退出原来的 Google 家庭组：https://g.co/yourfamily\n"
    "3. 这个 Gmail 最近 12 个月里没加过、没退过、也没被重拉过任何 Google 家庭组（Google 规定每 12 个月只能换 1 次家庭组）。\n"
    "\n"
    "【提交后等多久】\n"
    "提交 Gmail 后开始排队发邀请，一般 3-7 小时内发出，最晚 24 小时，没超过 24 小时不用催；随时点提货链接都能看进度，收到 Google 邮件点“接受邀请”即可生效。\n"
    "\n"
    "【使用边界与 30 天质保说明】\n"
    "1. 本席位 100% 独享完整 Family x20 Ultra 额度（不与其他买家共享额度），仅限 Antigravity（反重力）使用；严禁使用 VEO3 / Google Flow，一旦系统检测到违规使用将直接移除席位，且不予质保或退款。\n"
    "2. 质保 30 天（1 个月）Ultra 会员：如因店铺原因导致 Ultra 席位丢失，报障后 24 小时内修复；超过 24 小时无法修复则退款。\n"
    "3. 若因买家自身 Gmail 异常/受限需要处理：可换绑其他符合条件的 Gmail 时，收取换绑服务费 38 元/次；若因频繁换绑触发主号邀请次数上限导致无法再换绑，因属于买家自身账号原因，不予质保或退款。"
)

EXCLUSIVE_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "淘宝显示已发货，就是兑换码和提货链接已经发给你了，点上面的链接就能查看店铺会员邮箱并提交管理员 Gmail 排队。\n"
    "\n"
    "【4 步开通（很简单）】\n"
    "1. 准备你常用的稳定 Gmail 当管理员，先关掉 Google 付款资料（只关闭付款资料，不要删卡）：https://payments.google.com/gp/w/home/settings\n"
    "2. 确认近 12 个月未换过家庭组，并创建你的 Google 家庭组：https://g.co/yourfamily\n"
    "3. 点上面的提货链接复制店铺会员邮箱，在你的家庭组里向该邮箱发送邀请。\n"
    "4. 回到提货页填写你自己的常用管理员 Gmail 提交排队（一般 3-7 小时内进组生效，最晚 24 小时，无需二次登记；生效后自己还能再拉 4 个人一起用）。\n"
    "\n"
    "【质保和退换说明】\n"
    "1. 千万别踢掉我们给的会员邮箱！踢掉就会立刻掉会员，而且没法保修。\n"
    "2. 质保 30 天（从成功开通那天开始算），如果不是你自己的原因掉会员，免费给你保修；提交排队后，不是商品本身问题不支持全额退款。\n"
    "3. 如果是你自己的 Gmail 被封或登不上，没法保修。\n"
    "4. 如果因为自己的号被封、登不上、12 个月换组限制，或不小心踢掉了我们给的会员邮箱导致用不了/掉会员，补救或换号要收 79.9 元手续费，而且不保证一定能恢复。"
)

DIRECT_ACCOUNT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接就能自助提取账号信息。\n"
    "\n"
    "【提货与使用说明】\n"
    "1. 点开提货链接，确认页面须知后点“立即提货”。现货款数秒内显示完整账号密码，24 小时人工配号款请收藏本页随时回看进度。\n"
    "2. ChatGPT 成品号请按页面提示使用「账号邮箱 + 密码 + 2FA 验证码」登录（选 Continue with password，勿点 Continue with Google），切勿取消订阅或违规反代。\n"
    "3. Gmail 成品号支持 24 小时首登质保（首登成功即质保结束），请使用干净独立 IP 在 24 小时内首登，稳定使用 24 小时～7 天后再修改密码并绑定自己的辅助邮箱与两步验证。\n"
    "4. CapCut Pro 成品号请先将 App 更新至最新版本再登录，仅限 1 台手机 + 1 台电脑登录，仅质保 30 天 Pro 订阅权限，请勿修改账号邮箱或资料。"
)

GPT_PLUS_DIRECT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接即可自助提取 ChatGPT Plus 独享成品号（现货秒发·30天全保）。\n"
    "\n"
    "【提货与使用说明】\n"
    "1. 点开提货链接，确认页面须知后点“立即提货”，数秒内自动显示账号邮箱、密码与 2FA 密钥。\n"
    "2. 登录时请用邮箱+密码方式（选 Continue with password，勿点 Continue with Google / Apple）；提货页已内置 2FA 6 位动态验证码，点复制即可填入（也提供原始密钥与 2fa.live 备用）。\n"
    "3. 【重要】首登成功后，请立即前往官网设置将登录邮箱改绑为你自己的个人常用邮箱（防止后续新设备或 Codex 触发邮箱验证码收不到）；但请勿修改密码与 2FA 密钥（2FA 用于核验保修归属，修改密码或 2FA 将自动失去 30 天全保）。\n"
    "4. 如遇 Device Limit Reached，切换设备或浏览器重新登录即可，切勿点击取消订阅（Cancel Subscription）；账号为单人独享，勿多人共享或接入第三方中转/自动化工具；如使用 Codex 触发短信验证，可自行解决或联系客服包过（5元）；非个人原因异常凭兑换码享 30 天全保。"
)

GPT_PLUS_24H_DIRECT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接即可自助提取 ChatGPT Plus 独享成品号（现货秒发·24小时首登保·支持Codex）。\n"
    "\n"
    "【提货与使用说明】\n"
    "1. 点开提货链接，确认页面须知后点“立即提货”，数秒内自动显示账号邮箱、密码与 2FA 密钥。\n"
    "2. 登录时请用邮箱+密码方式（选 Continue with password，勿点 Continue with Google / Apple）；提货页已内置 2FA 6 位动态验证码，点复制即可填入。\n"
    "3. 【务必立即改邮】首登成功后请第一时间在官网将登录邮箱改绑为你自己的个人邮箱，避免后续登录或 Codex 触发邮箱 OTP 收不到；如遇 Codex 短信验证请自行完成。\n"
    "4. 【售后边界】本款为特惠短保款，仅享提货后 24 小时首登质保；超过 24 小时后的邮箱收码/OTP 异常、掉订阅或封号均不在售后范围。如遇 Device Limit Reached 请换浏览器重登，切勿点 Cancel Subscription。"
)

GPT_PLUS_KING_DIRECT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接即可自助提取 ChatGPT Plus 独享成品号（现货秒发·Gmail一号一卡·30天全保）。\n"
    "\n"
    "【提货与使用说明】\n"
    "1. 点开提货链接，确认页面须知后点“立即提货”，数秒内自动显示账号邮箱、密码与 2FA 密钥。\n"
    "2. 登录时请用邮箱+密码方式（选 Continue with password，勿点 Continue with Google / Apple）；提货页已内置纯本地 2FA 6 位动态验证码，点复制即可填入。\n"
    "3. 【重要红线】首登成功后请立即在官网将登录邮箱改绑为你自己的个人常用邮箱，但严禁修改登录密码与 2FA 密钥（否则自动失去质保）；本款严禁使用 Codex，如违规使用 Codex 导致异常将直接拒绝保修。\n"
    "4. 【30天全保规则】30 天内非个人原因掉订阅或账号失效，按未使用天数比例折算退款（实付金额 ÷ 30 × 剩余天数）或按库存安排补号；如遇 Device Limit Reached 请换设备重登，切勿点 Cancel Subscription。"
)

GPT_PLUS_STUDENT_4M_DIRECT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接即可提交配号并自助查收 ChatGPT Plus 学生版成品号（4个月套餐·24小时内现配·交付起30天保）。\n"
    "\n"
    "【提货与使用说明】\n"
    "1. 点开提货链接，确认须知后点“确认提交配号”，订单进入 24 小时人工现配队列（排单处理中不支持取消，如遇缺货自动全额退），配好后回到同一链接即可查看完整账号信息。\n"
    "2. 登录时请用邮箱+密码方式（选 Continue with password，勿点 Continue with Google / Apple）；如含 2FA 密钥，提货页已内置 6 位动态验证码，点复制即可填入。\n"
    "3. 【收号后权限】验号确认 4 个月套餐状态正常后，你可以自行修改密码、邮箱、2FA 等全部资料并妥善保管，后续遗忘或个人原因丢失无法找回。\n"
    "4. 【售后边界】交付起享 30 天质保（仅保非个人原因导致的账号失效或掉订阅），不含原邮箱收信保障；请单人干净网络使用，切勿多人共享、点 Cancel Subscription 或接入违规自动化工具。"
)

GPT_GO_DIRECT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接即可自助提取 ChatGPT Go 独享成品号（1个月套餐·30天全保·支持Codex）。\n"
    "\n"
    "【提货与使用说明】\n"
    "1. 点开提货链接，确认页面须知后点“立即提货”，数秒内自动显示账号邮箱、密码、2FA 密钥与辅助邮箱。\n"
    "2. 登录时请用邮箱+密码方式（选 Continue with password，勿点 Continue with Google / Apple）；提货页已内置纯本地 2FA 6 位动态验证码，点复制即可填入。\n"
    "3. 【重要规则】首登成功后请立即在官网将登录邮箱改绑为你自己的个人常用邮箱，但请勿修改登录密码与 2FA 密钥（修改密码或 2FA 将自动失去 30 天全保）；本款支持 Codex，如需短信验证请自行完成。\n"
    "4. 【30天全保规则】30 天内非个人原因掉订阅或账号失效，凭兑换码与完整截图联系客服核实处理；遇 Device Limit Reached 请换浏览器重登，切勿点 Cancel Subscription。"
)

GPT_PRO_DIRECT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接即可提交配号并自助查看 ChatGPT Pro 100（10x升级版）交付进度。\n"
    "\n"
    "【交付与使用说明】\n"
    "1. 本款为 10x 升级版（Work / Codex 无 5 小时限额，支持 GPT-6.3 Astra & GPT-6 Pro）；点开链接确认须知后点“立即提货”，下单后 24 小时内人工现配交付，请收藏本页随时查看账密。\n"
    "2. 排单配号期间不支持中途取消，如遇缺货将自动全额退款；交付起享 7 天双保（不含 Ultrafast 与 API Credits，实际额度以官方实时动态政策为准）。\n"
    "3. 交付后请使用邮箱+密码登录（选 Continue with password，勿点 Continue with Google / Apple），提货页内置 2FA 6 位动态验证码（也提供原始密钥与 2fa.live 备用）。\n"
    "4. 请勿点击取消订阅（Cancel Subscription）、勿修改密码或 2FA、勿多人共享或接入第三方中转或自动化工具；账号不含原邮箱收信权限，Codex 如遇短信验证，可自行解决或联系客服包过（5元）。"
)

GPT_PRO_200_DIRECT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接即可提交配号并自助查看 ChatGPT Pro 200（20x进阶旗舰）交付进度。\n"
    "\n"
    "【交付与使用说明】\n"
    "1. 本款为 20x 进阶旗舰（Work / Codex 无 5 小时窗口限额，部分模型支持 Ultrafast 极速模式，不含 API Credits，实际额度与可用模型以官方实时动态政策为准）；点开链接确认须知后点“立即提货”，下单后 24 小时内人工现配交付，请收藏本页随时查看账密。\n"
    "2. 排单配号期间不支持中途取消，如遇缺货将自动全额退款；交付起享 1 天质保：仅保掉订阅，不保账户封禁或异常停用，下单即代表知晓并认可该质保规则。\n"
    "3. 交付后请使用邮箱+密码登录（选 Continue with password，勿点 Continue with Google / Apple），提货页内置 2FA 6 位动态验证码（也提供原始密钥与 2fa.live 备用）。\n"
    "4. 建议固定干净网络环境单人使用，请勿点击取消订阅（Cancel Subscription）、勿修改密码或 2FA、勿多人共享或接入第三方中转或自动化工具；账号不含原邮箱收信权限，Codex 如遇短信验证，可自行解决或联系客服包过（5元）。"
)

GPT_PRO_100_X5_DIRECT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接即可提交配号并自助查看 ChatGPT Pro 100（经典5X档）交付进度。\n"
    "\n"
    "【交付与使用说明】\n"
    "1. 本款为经典 5X 档位（非 10X 版，请确认档位后再拍）；提交后 24 小时内人工现配交付（非现货秒发），排单处理中不支持中途取消，如遇缺货全额退款。\n"
    "2. 质保边界（请知悉）：交付起 7 天内仅保套餐掉订阅或包裹丢失，不保账号封禁、密钥异常或平台风控导致的不可用；下单即代表认可该质保范围。\n"
    "3. 登录与资料保护：请按提货页展示的原账号密码登录（选 Continue with password），请勿修改登录邮箱、密码或 2FA 二次验证，资料一经更改将无法提供质保；如提货页附 2FA 密钥，可直接在页面获取 6 位动态验证码。\n"
    "4. 稳用提醒：请勿点击“取消订阅并请求退款”（Cancel Subscription），因此操作造成的套餐丢失不在质保范围内；若提示“已达到设备限制”（Device Limit Reached），请更换浏览器或设备重试。"
)

GPT_PRO_500_DIRECT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接即可提交配号并自助查看 ChatGPT Pro 500（50x满血顶配）交付进度。\n"
    "\n"
    "【交付与使用说明】\n"
    "1. 本款为 50x 满血顶配（Work / Codex 旗舰级个人周配额且无 5 小时窗口限额，原生全量支持 Ultrafast 极速模式，不含 API Credits，实际额度以官方实时动态政策为准）；点开链接确认须知后点“立即提货”，下单后 24 小时内人工现配交付，请收藏本页随时查看账密。\n"
    "2. 排单配号期间不支持中途取消，如遇缺货将自动全额退款；交付起享 1 天质保：仅保掉订阅，不保账户封禁或异常停用，下单即代表知晓并认可该质保规则。\n"
    "3. 交付后请使用邮箱+密码登录（选 Continue with password，勿点 Continue with Google / Apple），提货页内置 2FA 6 位动态验证码（也提供原始密钥与 2fa.live 备用）。\n"
    "4. 建议固定干净网络环境单人使用，请勿点击取消订阅（Cancel Subscription）、勿修改密码或 2FA、勿多人共享或接入第三方中转或自动化工具；账号不含原邮箱收信权限，Codex 如遇短信验证，可自行解决或联系客服包过（5元）。"
)

GPT_DIRECT_DELIVERY_GUIDE = GPT_PLUS_DIRECT_DELIVERY_GUIDE

GMAIL_DIRECT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接就能秒出 Gmail 账号信息。\n"
    "\n"
    "【提货与使用说明】\n"
    "1. 点开提货链接，确认页面须知后点“立即提货”，现货数秒内自动显示账号信息（老号会同步显示 2FA 密钥，部分批次含辅助邮箱）。\n"
    "2. 可选先用 gmailcheck.com 仅输入邮箱验活（无需密码），再在 24 小时内用固定地区干净网络登录 mail.google.com 首登验号；本商品享 24 小时首登质保，首登成功即质保结束。\n"
    "3. 首登后请先固定网络与设备稳用 3–7 天，满 3–7 天后再按序改安全项：登出陌生设备 → 绑定/更换辅助邮箱 → 开启或更换 2FA（已有 2FA 点「更改身份验证器应用」勿先删旧）→ 绑手机 → 最后改密码，避免刚首登就改动资料触发 Google 风控。"
)

CAPCUT_DIRECT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接就能自助提取 CapCut Pro 账号信息。\n"
    "\n"
    "【提货与使用说明】\n"
    "1. 点开提货链接，确认页面须知后点“立即提货”，现货数秒内显示账号邮箱与登录密码。\n"
    "2. 请先将 CapCut 更新至最新版本再登录，最多限 1 台手机 + 1 台电脑同时使用，切勿多人共用或频繁换设备。\n"
    "3. 质保 30 天 Pro 订阅权限，请勿修改账号邮箱或安全资料；如非个人违规导致掉会员请联系客服处理。"
)

CANVA_INVITE_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接就能秒领 Canva Pro 团队加入链接。\n"
    "\n"
    "【开通与使用说明】\n"
    "1. 点开提货链接，确认页面须知后点“立即提货”，现货数秒内自动显示一次性加入链接。\n"
    "2. 建议先在浏览器登录你自己的 Canva 账号，再打开领取到的加入链接，一键加入 Canva Pro 团队即可开通。\n"
    "3. 每条链接为一次性使用，请勿分享给他人；开通后享 1 个月全保，非个人违规掉队请联系客服补发。"
)

GPT_BUSINESS_SLOT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接提交你自己的邮箱即可，不用在旺旺发邮箱。\n"
    "\n"
    "【开通与时效说明】\n"
    "1. 点开提货链接，填写你本人可正常收件的常用邮箱并再次确认无误后提交（支持任意正常邮箱）。提交后系统即自动占座并发起官方邀请，错填邮箱可能无法修改或退换。\n"
    "2. 通常数分钟内送达、最晚 24 小时内向你的邮箱发送官方 ChatGPT Business 独享 Workspace 邀请邮件（标题含 Invitation to join ChatGPT Business），点击 Join 即可进入独立工作区（数据默认不用于模型训练）。\n"
    "3. 接受邀请后切勿点击「合并个人空间」（官方机制不可撤销）；本商品不含 API Credits；单月席位到期后不支持续费，到期前请自行备份重要对话，开通后享 30 天全保。"
)

GPT_BUSINESS_SLOT_RENEWABLE_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接提交你自己的邮箱即可，不用在旺旺发邮箱。\n"
    "\n"
    "【开通与续费说明】\n"
    "1. 点开提货链接，填写你本人可正常收件的常用邮箱并核对无误后提交；最晚 24 小时内发送官方 ChatGPT Business 独享 Workspace 邀请邮件（标题含 Invitation to join ChatGPT Business），点击 Join 即可开通。\n"
    "2. 本款为旗舰可续费席位，支持到期前联系客服按月续费并保留工作区及历史对话，开通后享 30 天全保；若不慎错填邮箱请在提交后尽快联系客服核查。\n"
    "3. 独立工作区数据默认不用于模型训练；接受邀请后切勿点击「合并个人空间」（官方机制不可撤销）；本商品不含 API Credits。"
)

ADOBE_ACCOUNT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接就能秒领 Adobe Creative Cloud 成品号。\n"
    "\n"
    "【提货与使用说明】\n"
    "1. 点开提货链接，确认页面须知后点“立即提货”，现货数秒内自动显示「账号邮箱」「邮箱密码」「Adobe 登录密码」。\n"
    "2. 正版个人号含 Creative Cloud 全套应用与 100GB 云空间，最多限 2 台设备登录使用。\n"
    "3. 请勿修改账号邮箱或安全设置；享 30 天全保，非个人原因异常请带兑换码联系客服。"
)

ADOBE_SLOT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接提交你自己的 Adobe 账号邮箱即可，不用在旺旺发邮箱。\n"
    "\n"
    "【开通与时效说明】\n"
    "1. 点开提货链接，填写你要开通的 Adobe 账号邮箱并提交（确保该邮箱可正常收件）。\n"
    "2. 提交后进入排队，最晚 24 小时内发送官方 Adobe Creative Cloud 团队邀请邮件，含全套应用与 AI 积分、支持续费。\n"
    "3. 享 30 天全保，如遇团队状态变动还可通过 reseller.ado-besoft.com/status 自助查询与切队。"
)

CLAUDE_API_VIP2_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接就能秒领 Claude API (VIP2) 额度凭证。\n"
    "\n"
    "【兑换与使用说明】\n"
    "1. 点开提货链接，确认页面须知后点“立即提货”，现货数秒内自动显示 API 兑换码 / 密钥信息。\n"
    "2. 本款为 VIP2 中转额度，调用接口 Base URL 为 https://api.nghimmo.com ，可前往 https://api.nghimmo.com/redeem 完成充值/兑换，余额查询入口：https://api.nghimmo.com/check ，支持 Claude Opus / Sonnet / Haiku 全系模型。\n"
    "3. 享 30 天全保，请妥善保管兑换码与 API Key 勿泄露；如遇非个人原因失效将按剩余额度比例售后处理。"
)

CLAUDE_API_VIP3_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接就能秒领 Claude API (VIP3) 额度凭证。\n"
    "\n"
    "【兑换与使用说明】\n"
    "1. 点开提货链接，确认页面须知后点“立即提货”，现货数秒内自动显示 CDK / API 密钥信息。\n"
    "2. 本款为 VIP3 中转额度，请前往 https://redeem.teamsoclo.site 将 CDK 兑换为 API Key，调用接口 Base URL 为 https://gpt.teamsoclo.site/ ，支持 Claude Opus / Sonnet / Haiku 全系模型。\n"
    "3. 享 30 天全保，请妥善保管兑换码与 API Key 勿泄露；如遇非个人原因异常请带兑换码联系客服。"
)

CODEX_API_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接即可秒领 Codex API（VIP2）额度凭证。\n"
    "\n"
    "【兑换与使用说明】\n"
    "1. 点开提货链接，确认页面须知后点“立即提货”，现货数秒内自动显示 CDK / API 密钥信息。\n"
    "2. 请前往 https://redeem.teamsoclo.site/ 将 CDK 兑换为 API Key，调用接口 Base URL 为 https://gpt.teamsoclo.site/v1 ，支持 gpt-6.1-sol / gpt-6-sol / gpt-6-luna / gpt-5.6-sol 等模型。\n"
    "3. 余额查询入口：https://gpt.teamsoclo.site/check ，接入与使用文档：https://docs.teamsoclo.site/ 。\n"
    "4. 享 30 天全保，请妥善保管 CDK 与 API Key 勿泄露；质保期内如遇非个人原因异常，按未用额度比例保障处理。"
)

VIBI_ELEVENLABS_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接就能秒领 ElevenLabs 语音积分激活码。\n"
    "\n"
    "【兑换与使用说明】\n"
    "1. 点开提货链接，确认页面须知后点“立即提货”，现货数秒内自动显示 Vibi.Pro 激活码。\n"
    "2. 请注意：本商品是在官方合作平台 Vibi.Pro（https://vibi.pro）兑换使用，直连 ElevenLabs 与 MiniMax 语音模型，并非 ElevenLabs 官网直充。\n"
    "3. 兑换后的语音积分长期有效（月底不清零）；激活码属于一次性消耗凭证，激活后不支持退换，兑换前请确认在 Vibi.Pro 使用。"
)

GEMINI_PRO_1M_SLOT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接自助填写你自己的 Gmail 邮箱即可，不用在旺旺发邮箱。\n"
    "\n"
    "【开通与使用须知】\n"
    "1. 请先确认你的 Gmail 未加入其他家庭组（可打开 g.co/yourfamily 查看），并关闭付款资料（无需删卡）。\n"
    "2. 点开提货链接提交个人 Gmail 后，一般 3-7 小时内发出家庭组邀请（最晚 24 小时），收到邮件后请及时点击加入。\n"
    "3. 含 Gemini Pro、Deep Research、AI 图像编辑、Google Flow、NotebookLM、Gmail/Docs/Drive 集成、5TB 共享空间、Google Meet 24h 与反重力权益，享 1 个月全保。\n"
    "4. 家庭组内共享每周反重力（Antigravity）配额，不保证后加入用户配额充足或未用尽；加入家庭组后如需更换 Gmail，需收取订单价值 50% 的费用，提交前请核对邮箱拼写并勿自行退组。"
)

GEMINI_PRO_3M_SLOT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接自助填写你自己的 Gmail 邮箱即可，不用在旺旺发邮箱。\n"
    "\n"
    "【开通与使用须知】\n"
    "1. 提交个人 Gmail 后，一般 30-60 分钟内发出家庭组邀请（最晚 24 小时），收到邮件后请务必及时接受，邀请过期未加入将无法补发。\n"
    "2. 含 Gemini Pro 高级模型与每月共享 1k 积分，享 3 个月全保；请注意：本款不对反重力（Antigravity）单独提供保修承诺。\n"
    "3. 请确认你的 Gmail 未加入其他家庭组，加入后请勿随意退组。"
)

GEMINI_PLUS_LINK_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接即可秒领 Gemini Plus 12个月一次性开通链接。\n"
    "\n"
    "【重要前置条件与售后边界】\n"
    "1. 打开链接前务必先前往 payments.google.com/gp/w/home/settings 关闭现有付款资料（不用删卡，无需换 IP），并确认目标账号从未领取过同类试用资格。\n"
    "2. 打开领取到的一次性链接，须自备海外外币卡或 MOMO 完成订阅绑定；若页面提示「您不符合免费试用条件」或直接显示原价，请立刻停手切勿继续点击订阅（一旦点击即绑定并消耗链接）。\n"
    "3. 仅在下单后 6 小时内保障链接本身有效性；已点击使用、账号自身不符合试用资格、未先关闭付款资料、多号尝试或超过 6 小时均不支持退换。"
)

CAPCUT_LONG_DIRECT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接就能自助提取 CapCut Pro（6-7个月）账号信息。\n"
    "\n"
    "【提货与使用说明】\n"
    "1. 点开提货链接，确认页面须知后点“立即提货”，现货数秒内显示账号邮箱与登录密码。\n"
    "2. 请先将 CapCut 更新至最新版本再登录，建议固定单台设备与稳定网络使用，避免多人共用或频繁退出重登。\n"
    "3. 质保 6-7 个月 Pro 订阅权限，请勿修改账号邮箱或安全资料；非个人违规异常请联系客服处理。"
)

VIBI_DEEPSEEK_API_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接即可秒领 DeepSeek API $30 额度兑换码。\n"
    "\n"
    "【兑换与使用说明】\n"
    "1. 本商品为 Vibi API 聚合分发平台（https://vibi.top）一次性兑换码，并非 DeepSeek 官网直充。\n"
    "2. 接入文档见 https://api.vibi.top/docs ，余额与限额查询见 https://api.vibi.top/wallet ；高峰忙线时可能切换备用模型（如 Qwen）。\n"
    "3. 享 1 个月全保；兑换码一旦激活不支持退换，请确认在 Vibi 平台使用。"
)

VIBI_GEMINI_API_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接即可秒领 Gemini API $10 额度兑换码。\n"
    "\n"
    "【兑换与使用说明】\n"
    "1. 本商品为 Vibi API 聚合分发平台（https://vibi.top）一次性兑换码，并非 Google 官方 API Key。\n"
    "2. 接入文档见 https://api.vibi.top/docs ，余额与限额查询见 https://api.vibi.top/wallet ；高峰忙线时可能切换备用版本。\n"
    "3. 享 1 个月全保；兑换码一旦激活不支持退换，请确认在 Vibi 平台使用。"
)

VIBI_MINIMAX_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接就能秒领 MiniMax 300K 语音积分激活码。\n"
    "\n"
    "【兑换与使用说明】\n"
    "1. 本商品在合作平台 Vibi.Pro（https://vibi.pro）兑换使用，直连 MiniMax 与 ElevenLabs 官方语音模型，并非 MiniMax 官网直充。\n"
    "2. 兑换入账的语音积分长期有效、月底不清零；激活码为一次性凭证，激活后不支持退换或转移。"
)

OFFICE_365_DIRECT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接即可秒领 Office 365 成品账号。\n"
    "\n"
    "【提货与使用须知】\n"
    "1. 支持在最多 5 台设备（Windows / macOS / iOS / Android / 平板）使用 Word、Excel、PowerPoint 等组件，享 2 年质保。\n"
    "2. 请务必妥善保管密码——忘记密码不在保修范围内。\n"
    "3. 不建议依赖自带的 100GB OneDrive 云盘存放重要资料（可能出现地区/国家提示异常）。"
)

MEITU_DIRECT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接即可秒领 Meitu Vip+ 美图账号。\n"
    "\n"
    "【登录与保修须知】\n"
    "1. 收到后请立即用手机号与密码登录，注意将默认区号（+86/+852）改为页面给出的正确区号，如密码报错请去除首尾空格手输。\n"
    "2. 每个账号仅限在 1 台固定设备登录一次——切勿更换设备或重复退出重登，否则失去权限且不予保修。"
)

PERPLEXITY_CDK_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接即可秒领 Perplexity Pro 1个月 CDK 激活码。\n"
    "\n"
    "【激活条件与售后须知】\n"
    "1. 激活入口：https://aizugo.com （打开后输入页面显示的 CDK 激活码）。\n"
    "2. 仅限新创建的 Perplexity 账号激活：Gmail 邮箱必须通过欧洲地区 VPN 注册，曾被平台撤销过订阅的账号不适用，请勿直接用于老号或已有订阅的账号。\n"
    "3. 本商品仅保修套餐激活服务（确保 CDK 可正常激活 1 个月 Pro），不保修账号附赠 Credit 数量、后续账号封禁或个人网络环境异常。\n"
    "4. 卡密为一次性凭证，请确认账号符合上述条件后再激活，非激活失败问题不支持退换。"
)

SUNO_DIRECT_DELIVERY_GUIDE = (
    "【先看这里】\n"
    "平台显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接即可秒领 Suno Pro 成品账号。\n"
    "\n"
    "【提货与使用须知】\n"
    "1. 提货后显示邮箱与密码（部分批次附辅助邮箱），请在收货后第一时间登录核验 Pro 订阅状态。\n"
    "2. 本商品仅享 24 小时首登质保，首登成功即质保结束；请妥善保管并固定干净网络使用。"
)

_AGISO_GUIDE_ALIASES = {
    "adobe_direct": "adobe_account",
    "elevenlabs_vibi": "vibi_elevenlabs",
    "gpt_direct": "gpt_plus_direct",
}

AGISO_GUIDE_TEMPLATES: dict[str, dict[str, str]] = {
    "google_ultra_slot": {
        "link_label": "点链接自助填 Gmail 提货（不用在旺旺发邮箱）：",
        "section_title": "【共享车位·提货与使用须知】",
        "guide": SLOT_DELIVERY_GUIDE,
    },
    "google_ultra_slot_random": {
        "link_label": "点链接自助填 Gmail 提货（不用在旺旺发邮箱）：",
        "section_title": "【共享车位（随机积分）·提货与使用须知】",
        "guide": SLOT_RANDOM_DELIVERY_GUIDE,
    },
    "google_ultra_antigravity_slot": {
        "link_label": "点链接自助填 Gmail 提货（独享全额配额·Antigravity专用）：",
        "section_title": "【Ultra 全额独享席位（Antigravity专用）·提货与使用须知】",
        "guide": SLOT_ANTIGRAVITY_EXCLUSIVE_DELIVERY_GUIDE,
    },
    "ultra_exclusive": {
        "link_label": "点链接查店铺邮箱并填管理员 Gmail 提货：",
        "section_title": "【独享整组·开通与质保须知】",
        "guide": EXCLUSIVE_DELIVERY_GUIDE,
    },
    "gpt_plus_direct": {
        "link_label": "点链接自助提取账号信息：",
        "section_title": "【ChatGPT Plus 独享成品号·自助提货与使用须知】",
        "guide": GPT_PLUS_DIRECT_DELIVERY_GUIDE,
    },
    "gpt_plus_24h_direct": {
        "link_label": "点链接自助提取账号信息：",
        "section_title": "【ChatGPT Plus 独享成品号（24h首登保）·提货与使用须知】",
        "guide": GPT_PLUS_24H_DIRECT_DELIVERY_GUIDE,
    },
    "gpt_plus_king_direct": {
        "link_label": "点链接自助提取账号信息：",
        "section_title": "【ChatGPT Plus 独享成品号（30天全保·禁Codex）·提货与使用须知】",
        "guide": GPT_PLUS_KING_DIRECT_DELIVERY_GUIDE,
    },
    "gpt_plus_student_4m_direct": {
        "link_label": "点链接自助提交配号与查收账密：",
        "section_title": "【ChatGPT Plus 学生版成品号（4个月套餐）·交付与使用须知】",
        "guide": GPT_PLUS_STUDENT_4M_DIRECT_DELIVERY_GUIDE,
    },
    "gpt_go_direct": {
        "link_label": "点链接自助提取账号信息：",
        "section_title": "【ChatGPT Go 独享成品号（30天全保）·提货与使用须知】",
        "guide": GPT_GO_DIRECT_DELIVERY_GUIDE,
    },
    "gpt_pro_direct": {
        "link_label": "点链接自助提交配号与查收账密：",
        "section_title": "【ChatGPT Pro 100（10x升级版）·交付与使用须知】",
        "guide": GPT_PRO_DIRECT_DELIVERY_GUIDE,
    },
    "gpt_pro_100_x5_direct": {
        "link_label": "点链接自助提交配号与查收账密：",
        "section_title": "【ChatGPT Pro 100（经典5X档）·交付与使用须知】",
        "guide": GPT_PRO_100_X5_DIRECT_DELIVERY_GUIDE,
    },
    "gpt_pro_200_direct": {
        "link_label": "点链接自助提交配号与查收账密：",
        "section_title": "【ChatGPT Pro 200（20x进阶旗舰）·交付与使用须知】",
        "guide": GPT_PRO_200_DIRECT_DELIVERY_GUIDE,
    },
    "gpt_pro_500_direct": {
        "link_label": "点链接自助提交配号与查收账密：",
        "section_title": "【ChatGPT Pro 500（50x满血顶配）·交付与使用须知】",
        "guide": GPT_PRO_500_DIRECT_DELIVERY_GUIDE,
    },
    "gmail_direct": {
        "link_label": "点链接自助提取账号信息：",
        "section_title": "【Gmail 成品号·自助提货与使用须知】",
        "guide": GMAIL_DIRECT_DELIVERY_GUIDE,
    },
    "capcut_direct": {
        "link_label": "点链接自助提取账号信息：",
        "section_title": "【CapCut Pro 成品号·自助提货与使用须知】",
        "guide": CAPCUT_DIRECT_DELIVERY_GUIDE,
    },
    "canva_invite": {
        "link_label": "点链接自助领取 Canva Pro 加入链接：",
        "section_title": "【Canva Pro 邀请链接·提货与使用须知】",
        "guide": CANVA_INVITE_DELIVERY_GUIDE,
    },
    "gpt_business_slot": {
        "link_label": "点链接自助填邮箱提货（不用在旺旺发邮箱）：",
        "section_title": "【ChatGPT Business 独享席位·提货与使用须知】",
        "guide": GPT_BUSINESS_SLOT_DELIVERY_GUIDE,
    },
    "gpt_business_slot_renewable": {
        "link_label": "点链接自助填邮箱提货（旗舰可续费·不用在旺旺发邮箱）：",
        "section_title": "【ChatGPT Business 旗舰可续费席位·提货与使用须知】",
        "guide": GPT_BUSINESS_SLOT_RENEWABLE_DELIVERY_GUIDE,
    },
    "adobe_account": {
        "link_label": "点链接自助提取 Adobe 登录信息：",
        "section_title": "【Adobe CC 全套成品号·提货与使用须知】",
        "guide": ADOBE_ACCOUNT_DELIVERY_GUIDE,
    },
    "adobe_slot": {
        "link_label": "点链接自助填 Adobe 邮箱提货（不用在旺旺发邮箱）：",
        "section_title": "【Adobe CC 全套席位·提货与使用须知】",
        "guide": ADOBE_SLOT_DELIVERY_GUIDE,
    },
    "claude_api_vip2": {
        "link_label": "点链接自助提取 Claude API 额度信息：",
        "section_title": "【Claude API (VIP2)·提货与使用须知】",
        "guide": CLAUDE_API_VIP2_DELIVERY_GUIDE,
    },
    "claude_api_vip3": {
        "link_label": "点链接自助提取 Claude API 额度信息：",
        "section_title": "【Claude API (VIP3)·提货与使用须知】",
        "guide": CLAUDE_API_VIP3_DELIVERY_GUIDE,
    },
    "codex_api": {
        "link_label": "点链接自助提取 Codex API 额度信息：",
        "section_title": "【Codex API (VIP2)·兑换与使用须知】",
        "guide": CODEX_API_DELIVERY_GUIDE,
    },
    "vibi_elevenlabs": {
        "link_label": "点链接自助提取 Vibi.Pro 激活码：",
        "section_title": "【ElevenLabs 语音积分（Vibi.Pro 兑换）·提货与使用须知】",
        "guide": VIBI_ELEVENLABS_DELIVERY_GUIDE,
    },
    "gemini_pro_1m_slot": {
        "link_label": "点链接自助填 Gmail 提货（不用在旺旺发邮箱）：",
        "section_title": "【Gemini Pro 1个月家庭组席位（5TB）·提货与使用须知】",
        "guide": GEMINI_PRO_1M_SLOT_DELIVERY_GUIDE,
    },
    "gemini_pro_3m_slot": {
        "link_label": "点链接自助填 Gmail 提货（不用在旺旺发邮箱）：",
        "section_title": "【Gemini Pro 3个月家庭组席位·提货与使用须知】",
        "guide": GEMINI_PRO_3M_SLOT_DELIVERY_GUIDE,
    },
    "gemini_plus_link": {
        "link_label": "点链接自助领取 Gemini Plus 12个月开通链接：",
        "section_title": "【Gemini Plus 12个月开通链接·前置条件与6h售后】",
        "guide": GEMINI_PLUS_LINK_DELIVERY_GUIDE,
    },
    "capcut_long_direct": {
        "link_label": "点链接自助提取 CapCut Pro（6-7个月）账号信息：",
        "section_title": "【CapCut Pro 6-7个月成品号·提货与使用须知】",
        "guide": CAPCUT_LONG_DIRECT_DELIVERY_GUIDE,
    },
    "vibi_deepseek_api": {
        "link_label": "点链接自助提取 DeepSeek API（Vibi兑换码）：",
        "section_title": "【DeepSeek API $30（Vibi平台兑换）·使用须知】",
        "guide": VIBI_DEEPSEEK_API_DELIVERY_GUIDE,
    },
    "vibi_gemini_api": {
        "link_label": "点链接自助提取 Gemini API（Vibi兑换码）：",
        "section_title": "【Gemini API $10（Vibi平台兑换）·使用须知】",
        "guide": VIBI_GEMINI_API_DELIVERY_GUIDE,
    },
    "vibi_minimax": {
        "link_label": "点链接自助提取 Vibi.Pro 激活码：",
        "section_title": "【MiniMax 语音 300K（Vibi.Pro兑换）·使用须知】",
        "guide": VIBI_MINIMAX_DELIVERY_GUIDE,
    },
    "office_365_direct": {
        "link_label": "点链接自助提取 Office 365 成品账号：",
        "section_title": "【Office 365 成品号（5设备·2年保）·使用须知】",
        "guide": OFFICE_365_DIRECT_DELIVERY_GUIDE,
    },
    "meitu_direct": {
        "link_label": "点链接自助提取 Meitu Vip+ 账号信息：",
        "section_title": "【Meitu Vip+ 美图成品号·登录与单设备须知】",
        "guide": MEITU_DIRECT_DELIVERY_GUIDE,
    },
    "suno_direct": {
        "link_label": "点链接自助提取 Suno Pro 账号信息：",
        "section_title": "【Suno Pro 成品号·首登验号须知】",
        "guide": SUNO_DIRECT_DELIVERY_GUIDE,
    },
    "perplexity_cdk": {
        "link_label": "点链接自助提取 Perplexity Pro CDK 激活码：",
        "section_title": "【Perplexity Pro CDK·激活条件与须知】",
        "guide": PERPLEXITY_CDK_DELIVERY_GUIDE,
    },
    "direct_account": {
        "link_label": "点链接自助提取账号信息：",
        "section_title": "【成品号·自助提货与使用须知】",
        "guide": DIRECT_ACCOUNT_DELIVERY_GUIDE,
    },
}

_DEFAULT_SKU_GUIDES: dict[str, str] = {
    "ultra_shared_slot": "google_ultra_slot",
    "ultra_shared_slot_random": "google_ultra_slot_random",
    "ultra_exclusive_slot": "google_ultra_antigravity_slot",
    "ultra_exclusive_admin": "ultra_exclusive",
    "ultra_admin_mother": "direct_account",
    "gpt_plus_apple": "gpt_plus_direct",
    "gpt_plus_ggpay": "gpt_plus_direct",
    "gpt_pro_100": "gpt_pro_direct",
    "gpt_pro_100_x5": "gpt_pro_100_x5_direct",
    "gpt_pro_200": "gpt_pro_200_direct",
    "gpt_pro_500": "gpt_pro_500_direct",
    "gmail_ytb_trial": "gmail_direct",
    "gmail_new_recovery": "gmail_direct",
    "gmail_multi_trial": "gmail_direct",
    "gmail_old_ytb_trial": "gmail_direct",
    "capcut_pro_30d": "capcut_direct",
    "canva_pro_1m": "canva_invite",
    "gpt_business_slot_1m": "gpt_business_slot",
    "gpt_business_slot_renewable": "gpt_business_slot_renewable",
    "adobe_cc_account_1m": "adobe_account",
    "adobe_cc_slot_1m": "adobe_slot",
    "claude_api_10m": "claude_api_vip2",
    "claude_api_50m": "claude_api_vip2",
    "claude_api_100m": "claude_api_vip3",
    "claude_api_200m": "claude_api_vip3",
    "codex_api_10m": "codex_api",
    "codex_api_50m": "codex_api",
    "codex_api_100m": "codex_api",
    "codex_api_200m": "codex_api",
    "codex_api_500m": "codex_api",
    "elevenlabs_131k": "vibi_elevenlabs",
    "elevenlabs_300k": "vibi_elevenlabs",
    "elevenlabs_1m": "vibi_elevenlabs",
    "gemini_pro_1m_slot_5tb": "gemini_pro_1m_slot",
    "gemini_pro_3m_slot": "gemini_pro_3m_slot",
    "gemini_plus_12m_link": "gemini_plus_link",
    "gmail_vip_2fa": "gmail_direct",
    "gmail_kr_aged_2fa": "gmail_direct",
    "gpt_plus_apple_new": "gpt_plus_direct",
    "capcut_pro_1m_new": "capcut_direct",
    "capcut_pro_6_7m": "capcut_long_direct",
    "deepseek_api_30": "vibi_deepseek_api",
    "gemini_api_vibi_10": "vibi_gemini_api",
    "minimax_300k": "vibi_minimax",
    "office_365_2y": "office_365_direct",
    "meitu_vip_plus_30d": "meitu_direct",
    "suno_pro_1m": "suno_direct",
    "perplexity_pro_1m": "perplexity_cdk",
    "gpt_plus_24h": "gpt_plus_24h_direct",
    "gpt_plus_king_30d": "gpt_plus_king_direct",
    "gpt_plus_student_4m": "gpt_plus_student_4m_direct",
    "gpt_go_1m": "gpt_go_direct",
    "gmail_aged_2010_2022": "gmail_direct",
    "gmail_clean_aged_2fa": "gmail_direct",
}
_REGISTERED_SKU_GUIDES: dict[str, str] = dict(_DEFAULT_SKU_GUIDES)


def canonicalize_agiso_guide_key(guide_key: Optional[str]) -> Optional[str]:
    cleaned = str(guide_key or "").strip()
    if not cleaned:
        return None
    canonical = _AGISO_GUIDE_ALIASES.get(cleaned, cleaned)
    return canonical if canonical in AGISO_GUIDE_TEMPLATES else None


def sync_sku_registry(skus: dict[str, dict[str, Any]]) -> re.Pattern[str]:
    global PLAN2_CODE_RE
    prefixes = set(LEGACY_CODE_PREFIXES) | set(ACTIVE_CODE_PREFIXES)
    for sku_key, meta in skus.items():
        prefix = str(meta.get("code_prefix") or "").strip().upper()
        if prefix:
            prefixes.add(prefix)
        canonical_guide = canonicalize_agiso_guide_key(meta.get("agiso_guide_key"))
        if canonical_guide:
            _REGISTERED_SKU_GUIDES[sku_key] = canonical_guide
    PLAN2_CODE_RE = compile_plan2_code_re(prefixes)
    return PLAN2_CODE_RE


def resolve_agiso_guide_key(
    sku_key: Optional[str] = None,
    product_type: Optional[str] = None,
    agiso_guide_key: Optional[str] = None,
    sku_meta: Optional[dict[str, Any]] = None,
) -> str:
    for candidate in (
        agiso_guide_key,
        (sku_meta or {}).get("agiso_guide_key"),
        _REGISTERED_SKU_GUIDES.get(sku_key or ""),
    ):
        canonical = canonicalize_agiso_guide_key(candidate)
        if canonical:
            return canonical
    if sku_key == "ultra_shared_slot_random":
        return "google_ultra_slot_random"
    if sku_key == "ultra_exclusive_slot":
        return "google_ultra_antigravity_slot"
    if sku_key == "ultra_exclusive_admin":
        return "ultra_exclusive"
    if product_type == "slot":
        return "google_ultra_slot"
    if sku_key and not is_exclusive_admin_sku(sku_key):
        return "direct_account"
    return "ultra_exclusive"


def _adapt_delivery_text_for_channel(
    text: str,
    *,
    channel: str = "taobao",
    custom_aftersales_tip: str = "",
) -> str:
    normalized_channel = (channel or "taobao").strip().lower()
    adapted = text
    if normalized_channel != "taobao":
        adapted = (
            adapted.replace("不用在旺旺发邮箱", "不用在聊天窗口发邮箱")
            .replace("联系旺旺客服", "联系客服")
            .replace("旺旺客服", "客服")
            .replace("在旺旺", "在聊天窗口")
            .replace("旺旺", "客服")
            .replace("淘宝显示已发货", "平台显示已发货")
            .replace("淘宝订单", "平台订单")
            .replace("淘宝客服", "客服")
            .replace("在淘宝", "在平台")
            .replace("淘宝", "平台")
        )
    tip = (custom_aftersales_tip or "").strip()
    if tip:
        adapted = f"{adapted}\n售后支持：{tip}"
    return adapted


def format_delivery_message(
    sku_title: str,
    product_type: str,
    code: str,
    redeem_url: str,
    sku_key: Optional[str] = None,
    agiso_guide_key: Optional[str] = None,
    channel: str = "taobao",
    custom_aftersales_tip: str = "",
) -> str:
    resolved_key = resolve_agiso_guide_key(
        sku_key=sku_key,
        product_type=product_type,
        agiso_guide_key=agiso_guide_key,
    )
    template = AGISO_GUIDE_TEMPLATES[resolved_key]
    raw = (
        f"感谢下单 {sku_title}！\n"
        f"{template['link_label']}{redeem_url}\n"
        f"兑换码：{code}\n"
        "\n"
        f"{template['guide']}"
    )
    return _adapt_delivery_text_for_channel(
        raw,
        channel=channel,
        custom_aftersales_tip=custom_aftersales_tip,
    )


def format_trade_delivery_message(
    deliveries: list[dict[str, Any]],
    skus: dict[str, dict[str, Any]],
    public_base_url: str,
    *,
    channel: str = "taobao",
    custom_aftersales_tip: str = "",
) -> str:
    if not deliveries:
        return ""
    if len(deliveries) == 1:
        item = deliveries[0]
        sku = skus[item["sku_key"]]
        url = build_redeem_url(public_base_url, item["code"])
        return format_delivery_message(
            sku["title"],
            sku["product_type"],
            item["code"],
            url,
            sku_key=item["sku_key"],
            agiso_guide_key=sku.get("agiso_guide_key"),
            channel=channel,
            custom_aftersales_tip=custom_aftersales_tip,
        )
    blocks: list[str] = []
    ordered_guide_keys: list[str] = []
    for index, item in enumerate(deliveries, start=1):
        sku = skus[item["sku_key"]]
        url = build_redeem_url(public_base_url, item["code"])
        guide_key = resolve_agiso_guide_key(
            sku_key=item["sku_key"],
            product_type=sku.get("product_type"),
            sku_meta=sku,
        )
        if guide_key not in ordered_guide_keys:
            ordered_guide_keys.append(guide_key)
        template = AGISO_GUIDE_TEMPLATES[guide_key]
        blocks.append(
            f"【第 {index} 份】{sku['title']}\n"
            f"{template['link_label']}{url}\n"
            f"兑换码：{item['code']}"
        )
    guides: list[str] = []
    if len(ordered_guide_keys) > 1:
        for guide_key in ordered_guide_keys:
            template = AGISO_GUIDE_TEMPLATES[guide_key]
            guides.append(f"{template['section_title']}\n{template['guide']}")
    elif ordered_guide_keys:
        guides.append(AGISO_GUIDE_TEMPLATES[ordered_guide_keys[0]]["guide"])
    header = f"感谢下单！本次共为您发出 {len(deliveries)} 份提货码："
    text = "\n\n".join([header, *blocks, *guides])
    text = _adapt_delivery_text_for_channel(
        text,
        channel=channel,
        custom_aftersales_tip=custom_aftersales_tip,
    )
    return text[:4950]


def build_create_order_result_content(
    deliveries: list[dict[str, Any]],
    skus: dict[str, dict[str, Any]],
    public_base_url: str,
) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in deliveries:
        oid_key = str(item["oid"])
        grouped.setdefault(oid_key, []).append(item)

    content: list[dict[str, Any]] = []
    for oid_str, group_items in grouped.items():
        oid_value: Any = int(oid_str) if oid_str.isdigit() else oid_str
        by_sku: dict[str, list[dict[str, Any]]] = {}
        for item in group_items:
            by_sku.setdefault(item["sku_key"], []).append(item)
        card_pwd_content: list[dict[str, Any]] = []
        for sku_key, sku_items in by_sku.items():
            sku = skus[sku_key]
            card_pwd_content.append(
                {
                    "CardNoShowType": 0,
                    "PwdShowType": 0,
                    "Title": sku["title"],
                    "PrefixCardNo": "提货链接：",
                    "PrefixPwd": "兑换码：",
                    "CardPwdArr": [
                        {
                            "c": build_redeem_url(public_base_url, entry["code"]),
                            "p": entry["code"],
                            "d": "",
                        }
                        for entry in sku_items
                    ],
                }
            )
        additional = format_trade_delivery_message(group_items, skus, public_base_url)
        content.append(
            {
                "Oid": oid_value,
                "Additional": additional,
                "CardPwdContent": card_pwd_content,
            }
        )
    return content


def _redact(text: str, secrets_to_hide: list[str]) -> str:
    cleaned = (text or "").strip()
    for secret in secrets_to_hide:
        if secret:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = " ".join(cleaned.split())
    return cleaned[:240]


def sign_agiso_api_params(params: dict[str, Any], app_secret: str) -> str:
    items: dict[str, str] = {}
    for key, value in params.items():
        if key == "sign" or value is None or isinstance(value, (bytes, bytearray)):
            continue
        if isinstance(value, bool):
            items[key] = "1" if value else "0"
        else:
            items[key] = str(value)
    ordered_keys = sorted(items.keys())
    raw = app_secret + "".join(f"{key}{items[key]}" for key in ordered_keys) + app_secret
    return hashlib.md5(raw.encode("utf-8")).hexdigest().lower()


def verify_agiso_push_signature(raw_json: str, timestamp: str, sign: str, app_secret: str) -> bool:
    if not app_secret or not timestamp or not sign:
        return False
    payload = f"{app_secret}json{raw_json}timestamp{timestamp}{app_secret}"
    expected = hashlib.md5(payload.encode("utf-8")).hexdigest().lower()
    return hmac.compare_digest(expected, sign.strip().lower())


def _norm_id(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _parse_int_field(entry: dict[str, Any], key: str, *, default: Optional[int] = None, minimum: Optional[int] = None, maximum: Optional[int] = None, idx: int = 0) -> int:
    raw = entry.get(key, default)
    if raw is None or isinstance(raw, bool):
        raise ValueError(f"Restock rule at index {idx} has invalid integer field {key!r}")
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Restock rule at index {idx} has invalid integer field {key!r}") from exc
    if minimum is not None and value < minimum:
        raise ValueError(f"Restock rule at index {idx} field {key!r} must be >= {minimum}")
    if maximum is not None and value > maximum:
        raise ValueError(f"Restock rule at index {idx} field {key!r} must be <= {maximum}")
    return value


def parse_env_restock_rules(raw_json: str) -> list[dict[str, Any]]:
    text = (raw_json or "").strip()
    if not text:
        return []
    parsed = json.loads(text)
    if not isinstance(parsed, list):
        raise ValueError("PLAN2_AGISO_RESTOCK_RULES_JSON must be a JSON array")
    normalized: list[dict[str, Any]] = []
    for idx, entry in enumerate(parsed):
        if not isinstance(entry, dict):
            raise ValueError(f"Restock rule at index {idx} must be an object")
        sku_key = _norm_id(entry.get("sku_key"))
        if not sku_key:
            raise ValueError(f"Restock rule at index {idx} requires sku_key")
        cpc_id = _parse_int_field(entry, "cpc_id", minimum=1, idx=idx)
        min_stock = _parse_int_field(entry, "min_stock", default=0, minimum=0, idx=idx)
        target_stock = _parse_int_field(entry, "target_stock", minimum=max(1, min_stock), idx=idx)
        max_push = _parse_int_field(entry, "max_push", default=20, minimum=1, maximum=500, idx=idx)
        normalized.append(
            {
                "sku_key": sku_key,
                "cpc_id": cpc_id,
                "min_stock": min_stock,
                "target_stock": target_stock,
                "max_push": max_push,
                "enabled": bool(entry.get("enabled", True)),
                "is_use_first": bool(entry.get("is_use_first", False)),
                "allow_replace": bool(entry.get("allow_replace", False)),
                "note": _norm_id(entry.get("note")),
            }
        )
    return normalized


def parse_env_sku_rules(raw_json: str) -> list[dict[str, Any]]:
    text = (raw_json or "").strip()
    if not text:
        return []
    parsed = json.loads(text)
    if not isinstance(parsed, list):
        raise ValueError("PLAN2_AGISO_SKU_RULES_JSON must be a JSON array")
    normalized: list[dict[str, Any]] = []
    for idx, entry in enumerate(parsed):
        if not isinstance(entry, dict):
            raise ValueError(f"SKU rule at index {idx} must be an object")
        normalized.append(
            {
                "mapping_id": None,
                "source": "env",
                "num_iid": _norm_id(entry.get("num_iid")),
                "sku_id": _norm_id(entry.get("sku_id")),
                "outer_iid": _norm_id(entry.get("outer_iid")),
                "outer_sku_id": _norm_id(entry.get("outer_sku_id")),
                "sku_props_contains": _norm_id(entry.get("sku_props_contains")),
                "sku_key": _norm_id(entry.get("sku_key")),
                "enabled": bool(entry.get("enabled", True)),
                "note": _norm_id(entry.get("note")),
            }
        )
    return normalized


def rule_has_matcher(rule: dict[str, Any]) -> bool:
    return any(
        _norm_id(rule.get(field))
        for field in ("outer_sku_id", "sku_id", "num_iid", "outer_iid", "sku_props_contains")
    )


def _rule_priority(rule: dict[str, Any]) -> int:
    if _norm_id(rule.get("outer_sku_id")):
        return 50
    if _norm_id(rule.get("sku_id")):
        return 40
    if _norm_id(rule.get("num_iid")) and _norm_id(rule.get("sku_props_contains")):
        return 30
    if _norm_id(rule.get("outer_iid")):
        return 20
    if _norm_id(rule.get("sku_props_contains")):
        return 15
    if _norm_id(rule.get("num_iid")):
        return 10
    return 0


def match_agiso_sku(
    order: dict[str, Any],
    rules: list[dict[str, Any]],
    valid_sku_keys: Optional[set[str]] = None,
) -> Optional[dict[str, Any]]:
    num_iid = _norm_id(order.get("NumIid") if "NumIid" in order else order.get("num_iid"))
    sku_id = _norm_id(order.get("SkuId") if "SkuId" in order else order.get("sku_id"))
    outer_iid = _norm_id(order.get("OuterIid") if "OuterIid" in order else order.get("outer_iid"))
    outer_sku_id = _norm_id(order.get("OuterSkuId") if "OuterSkuId" in order else order.get("outer_sku_id"))
    sku_props = str(
        order.get("SkuPropertiesName")
        if order.get("SkuPropertiesName") is not None
        else (order.get("sku_properties_name") or "")
    ).lower()

    best_rule: Optional[dict[str, Any]] = None
    best_rank: tuple[int, int] = (-1, 0)

    for index, rule in enumerate(rules):
        if not rule.get("enabled", True):
            continue
        sku_key = _norm_id(rule.get("sku_key"))
        if not sku_key:
            continue
        if valid_sku_keys is not None and sku_key not in valid_sku_keys:
            continue
        if not rule_has_matcher(rule):
            continue

        rule_outer_sku_id = _norm_id(rule.get("outer_sku_id"))
        rule_sku_id = _norm_id(rule.get("sku_id"))
        rule_outer_iid = _norm_id(rule.get("outer_iid"))
        rule_num_iid = _norm_id(rule.get("num_iid"))
        rule_props = _norm_id(rule.get("sku_props_contains")).lower()

        if rule_outer_sku_id and rule_outer_sku_id != outer_sku_id:
            continue
        if rule_sku_id and rule_sku_id != sku_id:
            continue
        if rule_outer_iid and rule_outer_iid != outer_iid:
            continue
        if rule_num_iid and rule_num_iid != num_iid:
            continue
        if rule_props and rule_props not in sku_props:
            continue

        priority = _rule_priority(rule)
        rank = (priority, -index)
        if rank > best_rank:
            best_rank = rank
            best_rule = rule

    return best_rule


def extract_sent_card_entries(payload: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    orders = payload.get("Orders")
    if not isinstance(orders, list):
        return found
    for order in orders:
        if not isinstance(order, dict):
            continue
        oid = _norm_id(order.get("Oid"))
        num_iid = _norm_id(order.get("NumIid"))
        sku_id = _norm_id(order.get("SkuId"))
        send_cards = order.get("SendCards")
        if not isinstance(send_cards, list):
            continue
        for group in send_cards:
            if not isinstance(group, dict):
                continue
            cpc_id = _norm_id(group.get("CpcId"))
            cards = group.get("Cards")
            if not isinstance(cards, list):
                continue
            for card in cards:
                if not isinstance(card, dict):
                    continue
                for field in ("Pwd", "Card"):
                    text = str(card.get(field) or "")
                    for match in PLAN2_CODE_RE.findall(text):
                        if match not in seen:
                            seen.add(match)
                            found.append(
                                {
                                    "oid": oid,
                                    "num_iid": num_iid,
                                    "sku_id": sku_id,
                                    "cpc_id": cpc_id,
                                    "code": match,
                                }
                            )
    return found


def extract_plan2_codes_from_sent_cards(payload: dict[str, Any]) -> list[tuple[str, str]]:
    return [(entry["oid"], entry["code"]) for entry in extract_sent_card_entries(payload)]


class AgisoError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        error_code: Optional[int] = None,
        status_code: Optional[int] = None,
        allow_retry: Optional[bool] = None,
        transient: bool = False,
        data: Any = None,
    ):
        self.message = message
        self.error_code = error_code
        self.status_code = status_code
        self.allow_retry = allow_retry
        self.transient = transient
        self.data = data
        super().__init__(message)


class AgisoClient:
    def __init__(
        self,
        base_url: str,
        app_secret: str,
        access_token: str,
        timeout: float = 15.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.app_secret = app_secret.strip()
        self.access_token = access_token.strip()
        self.timeout = timeout

    @property
    def is_ready(self) -> bool:
        return bool(self.app_secret and self.access_token)

    def _post(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        if not self.app_secret or not self.access_token:
            raise AgisoError("Agiso API credentials are not configured", status_code=503, transient=False)
        payload: dict[str, str] = {}
        for key, value in params.items():
            if value is None:
                continue
            if isinstance(value, bool):
                payload[key] = "1" if value else "0"
            else:
                payload[key] = str(value)
        payload["timestamp"] = str(int(time.time()))
        payload["sign"] = sign_agiso_api_params(payload, self.app_secret)
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "ApiVersion": "1",
            "Content-Type": "application/x-www-form-urlencoded",
        }
        secrets_to_hide = [self.app_secret, self.access_token]
        try:
            response = httpx.post(
                f"{self.base_url}{path}",
                data=payload,
                headers=headers,
                timeout=self.timeout,
            )
        except httpx.TimeoutException as exc:
            raise AgisoError(
                f"Agiso {path} timed out after {self.timeout:g}s",
                status_code=504,
                transient=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise AgisoError(
                _redact(f"Agiso {path} network error ({type(exc).__name__})", secrets_to_hide),
                status_code=503,
                transient=True,
            ) from exc

        if response.status_code >= 400:
            detail = _redact(response.text, secrets_to_hide)
            raise AgisoError(
                f"Agiso HTTP {response.status_code}: {detail}" if detail else f"Agiso HTTP {response.status_code}",
                status_code=response.status_code,
                transient=response.status_code in {429, 500, 502, 503, 504},
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise AgisoError(
                f"Agiso {path} returned invalid JSON",
                status_code=502,
                transient=True,
            ) from exc
        if not isinstance(body, dict):
            raise AgisoError(f"Agiso {path} returned unexpected payload", status_code=502, transient=True)
        if not body.get("IsSuccess"):
            error_code = body.get("Error_Code")
            error_msg = _redact(str(body.get("Error_Msg") or "Agiso API error"), secrets_to_hide)
            allow_retry = body.get("AllowRetry")
            transient = bool(allow_retry) or error_code in {2, 10, 13}
            raise AgisoError(
                f"Agiso error {error_code}: {error_msg}",
                error_code=error_code if isinstance(error_code, int) else None,
                status_code=200,
                allow_retry=allow_retry if isinstance(allow_retry, bool) else None,
                transient=transient,
                data=body.get("Data"),
            )
        return body

    def trade_info(self, tid: str) -> dict[str, Any]:
        body = self._post("/alds/Trade/TradeInfo", {"tid": str(tid)})
        data = body.get("Data")
        if not isinstance(data, dict):
            raise AgisoError("Agiso TradeInfo returned empty data", status_code=502, transient=True)
        return data

    def trades_buyer_pay(self, modify_time_start: str, page_no: int = 1, page_size: int = 20) -> list[dict[str, Any]]:
        body = self._post(
            "/alds/Trade/TradesBuyerPay",
            {
                "modifyTimeStart": modify_time_start,
                "pageNo": page_no,
                "pageSize": min(max(1, page_size), 100),
            },
        )
        data = body.get("Data")
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        if isinstance(data, dict):
            for key in ("List", "Trades", "Items"):
                nested = data.get(key)
                if isinstance(nested, list):
                    return [item for item in nested if isinstance(item, dict)]
            if "Tid" in data:
                return [data]
        return []

    def create_order_result(self, tid: str, content: list[dict[str, Any]], alds_type: int = 1) -> dict[str, Any]:
        return self._post(
            "/alds/Trade/CreateOrderResult",
            {
                "tid": str(tid),
                "aldsType": alds_type,
                "content": json.dumps(content, ensure_ascii=False, separators=(",", ":")),
            },
        )

    def logistics_dummy_send(self, tids: list[str]) -> dict[str, Any]:
        return self._post("/alds/Trade/LogisticsDummySend", {"tids": ",".join(str(t) for t in tids)})

    def send_tb_app_card(self, tid: str) -> dict[str, Any]:
        return self._post("/alds/Trade/SendTbAppCard", {"tid": str(tid)})

    def send_ww_msg(self, tid: str, msg: str) -> dict[str, Any]:
        return self._post("/alds/WwMsg/Send", {"tid": str(tid), "msg": msg[:5000]})

    def item_skus_get(self, num_iids: list[str], fields: str = DEFAULT_SKUS_FIELDS) -> list[dict[str, Any]]:
        body = self._post(
            "/alds/Item/SkusGet",
            {
                "numIids": ",".join(str(item).strip() for item in num_iids[:40] if str(item).strip()),
                "fields": fields,
            },
        )
        data = body.get("Data")
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        return []

    def card_pwd_category_get_list(self, page_no: int = 1, page_size: int = 100) -> dict[str, Any]:
        body = self._post(
            "/alds/CardPwdCategory/GetList",
            {"pageNo": page_no, "pageSize": min(max(1, page_size), 100)},
        )
        data = body.get("Data")
        return data if isinstance(data, dict) else {"List": [], "HasNext": False}

    def card_pwd_category_get_storage(self, id_nos: list[int | str]) -> list[dict[str, Any]]:
        params = {"idNos": ",".join(str(item) for item in id_nos)}
        try:
            body = self._post("/alds/CardPwdCategory/GetStorage", params)
        except AgisoError as exc:
            if not exc.transient or exc.status_code not in {503, 504}:
                raise
            logger.warning("Agiso GetStorage transient error (%s), retrying once", exc)
            time.sleep(0.5)
            body = self._post("/alds/CardPwdCategory/GetStorage", params)
        data = body.get("Data")
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    def card_pwd_add(
        self,
        cpc_id: int | str,
        lines: list[str],
        *,
        is_use_first: bool = False,
        allow_replace: bool = False,
        summary: str = "",
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "cpcId": str(cpc_id),
            "data": "\n".join(lines),
            "isUseFirst": 1 if is_use_first else 0,
            "allowReplace": 1 if allow_replace else 0,
        }
        if summary:
            params["summary"] = summary
        body = self._post("/alds/CardPwd/Add", params)
        return body.get("Data") if isinstance(body.get("Data"), dict) else body


class DryRunAgisoClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.trades: dict[str, dict[str, Any]] = {}
        self.pending_trades: list[dict[str, Any]] = []
        self.remote_skus: list[dict[str, Any]] = []
        self.categories: list[dict[str, Any]] = []
        self.storage: dict[int, int] = {}
        self.card_pwd_add_response: Optional[dict[str, Any]] = None
        self.fail_methods: dict[str, Exception] = {}

    @property
    def is_ready(self) -> bool:
        return True

    def _record(self, method: str, **kwargs: Any) -> None:
        self.calls.append({"method": method, **kwargs})
        exc = self.fail_methods.get(method)
        if exc is not None:
            raise exc

    def trade_info(self, tid: str) -> dict[str, Any]:
        self._record("trade_info", tid=str(tid))
        trade = self.trades.get(str(tid))
        if not trade:
            raise AgisoError(f"Agiso error 9: 交易不存在 ({tid})", error_code=9, status_code=200)
        return trade

    def trades_buyer_pay(self, modify_time_start: str, page_no: int = 1, page_size: int = 20) -> list[dict[str, Any]]:
        self._record("trades_buyer_pay", modify_time_start=modify_time_start, page_no=page_no, page_size=page_size)
        start = (page_no - 1) * page_size
        return self.pending_trades[start : start + page_size]

    def create_order_result(self, tid: str, content: list[dict[str, Any]], alds_type: int = 1) -> dict[str, Any]:
        self._record("create_order_result", tid=str(tid), content=content, alds_type=alds_type)
        return {"IsSuccess": True, "Data": "", "Error_Code": 0, "Error_Msg": ""}

    def logistics_dummy_send(self, tids: list[str]) -> dict[str, Any]:
        self._record("logistics_dummy_send", tids=[str(t) for t in tids])
        return {"IsSuccess": True, "Data": {}, "Error_Code": 0, "Error_Msg": ""}

    def send_tb_app_card(self, tid: str) -> dict[str, Any]:
        self._record("send_tb_app_card", tid=str(tid))
        return {"IsSuccess": True, "Data": "发卡接口调用成功", "Error_Code": 0, "Error_Msg": ""}

    def send_ww_msg(self, tid: str, msg: str) -> dict[str, Any]:
        self._record("send_ww_msg", tid=str(tid), msg=msg)
        return {"IsSuccess": True, "Data": None, "Error_Code": 0, "Error_Msg": ""}

    def item_skus_get(self, num_iids: list[str], fields: str = DEFAULT_SKUS_FIELDS) -> list[dict[str, Any]]:
        self._record("item_skus_get", num_iids=list(num_iids), fields=fields)
        wanted = {str(item) for item in num_iids}
        if not wanted:
            return list(self.remote_skus)
        return [sku for sku in self.remote_skus if str(sku.get("NumIid", "")) in wanted]

    def card_pwd_category_get_list(self, page_no: int = 1, page_size: int = 100) -> dict[str, Any]:
        self._record("card_pwd_category_get_list", page_no=page_no, page_size=page_size)
        return {"List": list(self.categories), "HasNext": False}

    def card_pwd_category_get_storage(self, id_nos: list[int | str]) -> list[dict[str, Any]]:
        self._record("card_pwd_category_get_storage", id_nos=[str(i) for i in id_nos])
        rows: list[dict[str, Any]] = []
        for item in id_nos:
            if str(item).isdigit():
                cpc_id = int(item)
                rows.append({"IdNo": cpc_id, "Qty": int(self.storage.get(cpc_id, 0))})
            else:
                rows.append({"IdNo": item, "Qty": 0})
        return rows

    def card_pwd_add(
        self,
        cpc_id: int | str,
        lines: list[str],
        *,
        is_use_first: bool = False,
        allow_replace: bool = False,
        summary: str = "",
    ) -> dict[str, Any]:
        self._record(
            "card_pwd_add",
            cpc_id=str(cpc_id),
            lines=list(lines),
            is_use_first=is_use_first,
            allow_replace=allow_replace,
            summary=summary,
        )
        if self.card_pwd_add_response is not None:
            response = dict(self.card_pwd_add_response)
        else:
            response = {
                "AddSuccessCount": len(lines),
                "AddFailCount": 0,
                "ReplaceUnSoldSuccessCount": 0,
                "ReplaceSoldSuccessCount": 0,
                "ReplaceFailCount": 0,
            }
        if str(cpc_id).isdigit():
            key = int(cpc_id)
            added = int(response.get("AddSuccessCount") or 0)
            if added > 0:
                self.storage[key] = int(self.storage.get(key, 0)) + added
        return response
