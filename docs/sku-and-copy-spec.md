# 商品矩阵、SKU 映射与多端文案规范

> 返回 [仓库首页](../README.md) · 架构说明见 [架构与数据流](architecture.md) · 运维手册见 [维护手册](maintenance.md) · 对账与风控见 [多渠道对账与风控规范](reconciliation-and-risk-ops.md)

本文档是 `plan2_redeem_service` 全部 **31 个在售 SKU** 的配置、交付模式、库存防超卖与买家端文案单一事实源（与 `plan2_redeem_service/backend/service.py` 保持同步）。新增 SKU、调整限价或改写多端商品文案前，先更新本表，再同步后台配置、接口契约与上架渠道。

## 1. Plan 2 在售 31 SKU 矩阵

以下 31 个 SKU 与 `plan2_redeem_service/backend/service.py` 的 `SKUS` 及 `_new_code()`（严格读取 `code_prefix`，不再静默回退）一一对应；`plan2_redeem_service/backend/agiso.py` 中的 `PLAN2_CODE_RE` 由注册表前缀动态编译生成：

| `sku_key` | 兑换码前缀 | 展示名称 | 履约链路 (`fulfillment_flow`) | 交付格式 (`delivery_format`) | 上游 `product_type` | Canboso `product_id` | 默认 16688 `goods_no` | 参考进价 (USD) | 默认熔断上限 (USD) | 买家端 SLA 说明 (`eta_text`) |
| --- | --- | --- | --- | --- | --- | --- | --- | ---: | ---: | --- |
| `ultra_shared_slot` | `U20S` | Google Ultra x20 共享车位 | `google_ultra_slot` | `slot_invite` | `slot` | `6ac26aaeec73a42d6430a837` | 后台配置 | `$13.47` | `$16.00` | 一般 3-7 小时内发家庭组邀请，最晚 24 小时 |
| `ultra_shared_slot_random` | `U20R` | Google Ultra x20 共享车位（随机积分） | `google_ultra_slot` | `slot_invite` | `slot` | `6aa13981fcf511ee841365b2` | 后台配置 | `$17.02` | `$20.00` | 一般 3-7 小时内发家庭组邀请，最晚 24 小时 |
| `ultra_exclusive_slot` | `U20F` | Google Ultra x20 全额独享席位（Antigravity专用·30天保） | `google_ultra_slot` | `slot_invite` | `slot` | `6b1103e116018071fe89a263` | 后台配置 | `$49.38` | `$55.00` | 一般 3-7 小时内发家庭组邀请，最晚 24 小时 |
| `ultra_exclusive_admin` | `U20E` | Google Ultra x20 独享整组（管理员版） | `exclusive_admin` | `store_email` | `account` | `6b1698e604feb2c14e743f59` | 后台配置 | `$68.24` | `$72.00` | 按步骤关闭付款资料并邀请店铺会员邮箱后，提交常用管理员 Gmail 排队进组；一般 3-7 小时内完成交付，最晚 24 小时 |
| `gpt_plus_apple` | `GPTA` | ChatGPT Plus 独享成品号（VIP PRO精选版·30天全保） | `direct_account` | `email_pass` | `account` | `6ac74ac2247ad165e50456de` | `G92514493` | `$5.75` | `$7.00` | 现货秒发，确认后数秒内显示账密与 2FA 密钥（支持本页实时取 6 位验证码） |
| `gpt_plus_ggpay` | `GPTG` | ChatGPT Plus 独享成品号（VIP标准版·30天全保） | `direct_account` | `email_pass` | `account` | `6ae0c5f5c0080f9e151d5c21` | `G81569337` | `$5.32` | `$6.50` | 现货秒发，确认后数秒内显示账密与 2FA 密钥（支持本页实时取 6 位验证码） |
| `gpt_pro_100` | `GPTP` | ChatGPT Pro 100 独享成品号（10x升级版·24h配号·7天双保） | `direct_account` | `email_pass` | `account` | `6ae9c726ed6738dee170886e` | `G43648209` | `$65.11` | `$74.00` | 下单确认后 24 小时内人工现配交付（排单处理中不支持取消，缺货自动全额退），请收藏本页查收账密 |
| `gpt_pro_200` | `GP2H` | ChatGPT Pro 200 独享成品号（20x进阶旗舰·24h配号·1天掉包保） | `direct_account` | `email_pass` | `account` | `6af5b74797bebbcda854bbac` | 后台配置 | `$87.39` | `$98.00` | 下单确认后 24 小时内人工现配交付（排单处理中不支持取消，缺货自动全额退；交付起 1 天质保仅保掉包、不保封号），请收藏本页查收账密 |
| `gpt_pro_500` | `GP5H` | ChatGPT Pro 500 独享成品号（50x满血顶配·24h配号·1天掉包保） | `direct_account` | `email_pass` | `account` | `6af5b78c97bebbcda854db3f` | 后台配置 | `$141.71` | `$158.00` | 下单确认后 24 小时内人工现配交付（排单处理中不支持取消，缺货自动全额退；交付起 1 天质保仅保掉包、不保封号），请收藏本页查收账密 |
| `gmail_ytb_trial` | `GMLY` | Gmail 稳定号（含YTB试用·24h首登保） | `direct_account` | `email_pass` | `account` | `6b105c82466cf27600359526` | `G73725925` | `$0.96` | `$1.20` | 现货秒发，一般数秒内自动显示账号密码 |
| `gmail_new_recovery` | `GMLR` | Gmail 独立新号（全设备可登·24h首登保） | `direct_account` | `email_pass` | `account` | `6b105c82466cf27600359526` | `G89861239` | `$0.96` | `$1.20` | 现货秒发，一般数秒内自动显示邮箱与密码（手工精养 7-15 天·全设备可登·24h 首登保） |
| `gmail_multi_trial` | `GMLM` | Gmail 稳定号（多订阅试用·24h首登保） | `direct_account` | `email_pass` | `account` | `6b05b9119363e03673ecb940` | `G77693778` | `$1.22` | `$1.60` | 现货秒发，一般数秒内自动显示账号密码 |
| `gmail_old_ytb_trial` | `GMLO` | Gmail 老号 201X-202X（含YTB试用·24h首登保） | `direct_account` | `email_pass` | `account` | `6b17111e3c147a05e8ec655d` | `G90854840` | `$1.82` | `$2.50` | 现货秒发，一般数秒内自动显示账号密码 |
| `capcut_pro_30d` | `CC30` | CapCut Pro 成品号（30天全保·个人版） | `direct_account` | `email_pass` | `account` | `6b09c6c75141b688825cf975` | `G14859982` | `$1.33` | `$1.80` | 现货秒发，一般数秒内自动显示账号密码（限 1 台手机 + 1 台电脑登录） |
| `canva_pro_1m` | `CNVA` | Canva Pro 可画团队席位（1个月全保·秒发链接） | `direct_account` | `invite_link` | `account` | `6b1708b83c147a05e8ea2e75` | 后台配置 | `$0.38` | `$0.70` | 现货秒发，一般数秒内自动显示一次性加入链接，点击即可开通 Pro |
| `gpt_business_slot_1m` | `GPTB` | ChatGPT Business 独享席位（自己邮箱·自动开通·30天全保） | `generic_slot` | `slot_invite` | `slot` | `6b170a063c147a05e8ea8096` | `G53821208` | `$11.37` | `$13.50` | 提交邮箱后系统自动发起官方邀请，通常数分钟内送达、最晚 24 小时；请核对邮箱无误后再提交 |
| `gpt_business_slot_renewable` | `GPTR` | ChatGPT Business 旗舰可续费席位（自己邮箱·可延月·30天全保） | `generic_slot` | `slot_invite` | `slot` | `6b1d8b03160111bfb6917e0c` | 后台配置 | `$17.05` | `$20.00` | 提交邮箱后排队开通官方可续费席位，最晚 24 小时内发邀请邮件；到期前可联系客服续费保留工作区 |
| `adobe_cc_account_1m` | `ADBA` | Adobe Creative Cloud 全套成品号（1个月全保·100GB） | `direct_account` | `adobe_3field` | `account` | `6b02b72a50b74633a57b789c` | 后台配置 | `$11.37` | `$12.50` | 现货秒发，一般数秒内自动显示邮箱与 Adobe 登录凭据（限 2 设备） |
| `adobe_cc_slot_1m` | `ADBS` | Adobe Creative Cloud 全套席位（1个月全保·自己邮箱直充） | `generic_slot` | `slot_invite` | `slot` | `6b0908ffdd968f5f7c7f040d` | 后台配置 | `$10.10` | `$12.00` | 提交您的 Adobe 邮箱后排队拉入官方团队，最晚 24 小时内发邀请邮件 |
| `claude_api_10m` | `CL10` | Claude API 10M 额度（1个月全保·VIP2秒发） | `direct_account` | `api_relay` | `account` | `6b170a7c3c147a05e8ea96f8` | 后台配置 | `$1.48` | `$1.90` | 现货秒发，一般数秒内自动显示 API 兑换码 / 密钥（api.nghimmo.com） |
| `claude_api_50m` | `CL50` | Claude API 50M 额度（1个月全保·VIP2秒发） | `direct_account` | `api_relay` | `account` | `6b170ac03c147a05e8eaa86e` | 后台配置 | `$3.22` | `$3.80` | 现货秒发，一般数秒内自动显示 API 兑换码 / 密钥（api.nghimmo.com） |
| `claude_api_100m` | `CL1H` | Claude API 100M 额度（1个月全保·VIP3秒发） | `direct_account` | `api_relay` | `account` | `6b170be03c147a05e8eaee37` | 后台配置 | `$6.63` | `$8.00` | 现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site） |
| `claude_api_200m` | `CL2H` | Claude API 200M 额度（1个月全保·VIP3秒发） | `direct_account` | `api_relay` | `account` | `6b170c0b3c147a05e8eaf8c9` | 后台配置 | `$10.95` | `$12.00` | 现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site） |
| `codex_api_10m` | `CX10` | Codex API 10M 开发者额度（30天全保·VIP2秒发） | `direct_account` | `api_relay` | `account` | `6b1704f03c147a05e8e93f7c` | 后台配置 | `$1.71` | `$2.20` | 现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site 兑换 · gpt.teamsoclo.site/v1） |
| `codex_api_50m` | `CX50` | Codex API 50M 开发者额度（30天全保·VIP2秒发） | `direct_account` | `api_relay` | `account` | `6b17054e3c147a05e8e95a20` | 后台配置 | `$3.22` | `$4.00` | 现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site 兑换 · gpt.teamsoclo.site/v1） |
| `codex_api_100m` | `CX1H` | Codex API 100M 高阶额度（30天全保·VIP2秒发） | `direct_account` | `api_relay` | `account` | `6b1705763c147a05e8e96639` | 后台配置 | `$5.12` | `$6.20` | 现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site 兑换 · gpt.teamsoclo.site/v1） |
| `codex_api_200m` | `CX2H` | Codex API 200M 重度开发额度（30天全保·VIP2秒发） | `direct_account` | `api_relay` | `account` | `6b1705f63c147a05e8e98764` | 后台配置 | `$9.66` | `$11.50` | 现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site 兑换 · gpt.teamsoclo.site/v1） |
| `codex_api_500m` | `CX5H` | Codex API 500M 旗舰开发额度（30天全保·VIP2秒发） | `direct_account` | `api_relay` | `account` | `6b17066e3c147a05e8e99f05` | 后台配置 | `$16.25` | `$19.00` | 现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site 兑换 · gpt.teamsoclo.site/v1） |
| `elevenlabs_131k` | `EL13` | ElevenLabs 语音 131K 积分（Vibi.Pro兑换·永不过期） | `direct_account` | `voucher` | `account` | `6b170f473c147a05e8ebc886` | 后台配置 | `$2.66` | `$2.90` | 现货秒发，一般数秒内自动显示 Vibi.Pro 激活码（积分永久不过期） |
| `elevenlabs_300k` | `EL30` | ElevenLabs 语音 300K 积分（Vibi.Pro兑换·永不过期） | `direct_account` | `voucher` | `account` | `6b170f513c147a05e8ebcbda` | 后台配置 | `$5.65` | `$6.30` | 现货秒发，一般数秒内自动显示 Vibi.Pro 激活码（积分永久不过期） |
| `elevenlabs_1m` | `EL1M` | ElevenLabs 语音 1M 积分（Vibi.Pro兑换·永不过期） | `direct_account` | `voucher` | `account` | `6ab51740675d4138eb8764a5` | 后台配置 | `$10.25` | `$12.20` | 现货秒发，一般数秒内自动显示 Vibi.Pro 激活码（积分永久不过期） |

### 四类履约链路与多格式交付边界

- **`google_ultra_slot`（Google 家庭组席位，3 款：2 款共享车位 + 1 款 Antigravity 专用全额独享席位）**：买家输入自用 Gmail 并确认后原子扣款；上游受理进入 `waiting_fulfillment`（后台每 20 分钟自动轮询，买家页可手动刷新）；超时 24 小时或上游终止转 `needs_manual_review`。
  - 共享车位（`ultra_shared_slot` / `ultra_shared_slot_random`）：`retention_upgrade_eligible=true`，可纳入老客拼车升独享名单；
  - Antigravity 专用全额独享席位（`ultra_exclusive_slot`，前缀 `U20F`，`agiso_guide_key=google_ultra_antigravity_slot`）：`retention_upgrade_eligible=false`（不纳入老客拼车升独享名单，也不进入独享管理员续费名单）；买家端与发货文案须明确 **100% 独享完整 Family x20 Ultra 额度（不与其他买家共享额度）**、**仅限 Antigravity（反重力）使用、严禁使用 VEO3 / Google Flow（一旦系统检测到违规使用将直接移除席位且不予质保或退款）**、**质保 30 天（店铺原因丢失报障后 24 小时内修复，超过 24 小时无法修复则退款）**，以及**买家自身 Gmail 异常可换绑其他符合条件的 Gmail 时收取换绑服务费 38 元/次；若因频繁换绑触发主号邀请次数上限导致无法再换绑，因属于买家自身账号原因不予质保或退款**，且严禁在买家可见文案中出现“上游”“$5”等内部口径。
- **`generic_slot`（通用邮箱邀请席位，3 款：`gpt_business_slot_1m`、`gpt_business_slot_renewable`、`adobe_cc_slot_1m`）**：接受任意合法域名邮箱（不限 `@gmail.com`），买家端强制开启「手动二次输入确认邮箱（禁止确认框粘贴）+ 提交前二次核对弹窗」。提交后原子扣款：若上游 `create_order` 即时返回已完成态（`completed`/`delivered` 或含 `deliveredAt`，如 ChatGPT Business 自动开通席位）则立即置为 `completed` 并写入 `completed_at`；仍处于排队/处理中则进入 `waiting_fulfillment` 轮询直至 `completed`。`retention_upgrade_eligible=false`，**严禁**进入 Google Ultra 升独享名单或发送 Google 升级邮件；阿奇索发货文案按独立 `agiso_guide_key`（`gpt_business_slot`、`gpt_business_slot_renewable`、`adobe_slot`）渲染，严禁跨品类串台词。
  - **ChatGPT Business 标准自动开通版（`gpt_business_slot_1m` / `GPTB`）**：单月独立工作区（数据默认不用于模型训练、不含 API Credits、不支持延月）；提交即自动占座发邀请，严禁再向买家承诺「24 小时内错填邮箱可修改或退款」；多端统一提醒接受官方邀请后**切勿点击「合并个人空间（Merge）」**（官方机制不可撤销），且到期前自行备份重要对话。
  - **ChatGPT Business 旗舰可续费版（`gpt_business_slot_renewable` / `GPTR`）**：支持到期前联系客服按月续费保留同一工作区与对话记录；最晚 24 小时内发官方邀请，若不慎错填邮箱需在提交后尽快联系客服核查；同样提醒切勿点击「合并个人空间」、不含 API Credits。
- **`exclusive_admin`（Google Ultra 独享整组管理员版，`U20E`）**：
  - **新机制（前置建组 + 前置邀请店铺邮箱 + 直连提交管理员 Gmail）**：提货页展示配置的店铺会员邮箱（`exclusive_invite_email`，由 `PLAN2_EXCLUSIVE_ADMIN_INVITE_EMAIL` / `Settings.exclusive_admin_invite_email` 驱动，文档与本地演练示例为 `store-ultra@example.com`，`delivery_on_hold` 时隐藏）。买家按 **4 步流程**提货：① 关闭常用管理员 Gmail 的 Google 付款资料（**只关闭付款资料，不要删卡**）；② 确认近 12 个月未换过家庭组并创建 Google 家庭组；③ 复制店铺会员邮箱并在家庭组内发送成员邀请；④ 勾选 4 项提货前确认（首条保持为「我已经建好家庭组了」，其余 3 项为已关闭付款资料且不删卡、已向店铺会员邮箱发送邀请、已知晓使用与售后规则）后，提交自己的常用管理员 Gmail（后端强制校验不能等于店铺邀请邮箱，否则返回 `400 WARRANTY_SAME_AS_STORE_EMAIL`）。
  - **默认直传邮箱与即时完成回退**：后端下单默认直接传 `customer_email`（即使 Canboso `/products` 仍返回 `productType: "account"` 与空 `purchaseRequirements`），仅在实时商品显式声明 `upgrade_account` / `purchaseRequirements.customerAccounts` 时改传 `customer_accounts: [email]`；受理后进入 `waiting_fulfillment`（前端显示「排队进组中」），完成后落为 `completed`（审计原因 `exclusive_fulfillment_completed`，无单独店铺凭据且无需再手工登记保修）；若直传下单 0 秒即时返回 `completed` 且带店铺凭据，则自动用 `buyer_email` 登记保修并触发 Telegram 转发（审计原因 `exclusive_auto_warranty_submitted`）直接进入 `completed`（0 秒无凭据则落 `needs_manual_review` / `UPSTREAM_EMPTY_DELIVERY`）。
  - **历史旧单兼容与发货文案同步**：存量已完成旧单（含 `delivery` + `warranty`，支持后台 `exclusive-activated` 标记生效）及存量 `delivered_pending_warranty` 旧单（支持继续提交保修登记）保持向后兼容，质保统一按 30 天周期计算；管理端订单抽屉 `retry` 在 `force_new_order=true` 时支持修改 `new_buyer_email`。阿奇索默认发货模板（`agiso_guide_key="ultra_exclusive"`，`EXCLUSIVE_DELIVERY_GUIDE`）同步为 4 步开通与 30 天质保（自成功开通日起算）指引，`link_label` 更新为「`点链接查店铺邮箱并填管理员 Gmail 提货：`」。
- **`direct_account`（直发成品/链接/API/兑换券，24 款）**：采用**按需核销、零预购囤货**模式——买家未打开兑换码核销前不向上游扣款；提交后若上游立即返回非空交付信息则直接进入 `completed`（异步配号如 `gpt_pro_100` / `gpt_pro_200` / `gpt_pro_500` 进入 `waiting_fulfillment` 轮询并支持 TG 机器人自动取号；上游已出单但内容为空转 `needs_manual_review` / `UPSTREAM_EMPTY_DELIVERY`）。按 `delivery_format` 无损结构化解析：
  - `email_pass`：ChatGPT（第 3 字段统一标注为「2FA 密钥」，前端内置纯本地 WebCrypto TOTP 实时 6 位动态码生成器并保留 `2fa.live` 备用）、Gmail（含辅助邮箱/2FA）、CapCut（限 1 台手机 + 1 台电脑）账号密码逐行标注；
    - **ChatGPT Plus 成品号（`gpt_plus_ggpay` VIP标准版 / `gpt_plus_apple` VIP PRO精选版）**：现货秒发 + 30 天全保；统一引导使用「Continue with password」（勿点 Google / Apple），遇 `Device Limit Reached` 换设备重登勿点 `Cancel Subscription`，独立使用不含原邮箱收信（勿改密/改 2FA/多人共享/接入第三方中转或 9Router），Codex 如遇短信验证可自行解决或联系客服包过（5元）；彻底弃用历史 `iOS直充`/`GGPay直充` 命名。
    - **ChatGPT Pro 100 成品号（`gpt_pro_100` / `GPTP`）**：升级为 **10x 升级版**（Work/Codex 无 5 小时窗口限额、GPT-6.3 Astra & GPT-6 Pro，实际额度以官方实时动态政策为准）；24 小时内人工现配交付（排单处理中不支持中途取消、缺货自动全额退）、交付起 7 天双保、不含 Ultrafast 与 API Credits，Codex 如遇短信验证可自行解决或联系客服包过（5元）；使用独立 `agiso_guide_key="gpt_pro_direct"`。
    - **ChatGPT Pro 200 成品号（`gpt_pro_200` / `GP2H`）**：**20x 进阶旗舰**（Work/Codex 无 5 小时窗口限额，部分模型支持 Ultrafast 极速模式，不含 API Credits，实际额度以官方实时动态政策为准）；24 小时内人工现配交付（排单处理中不支持中途取消、缺货自动全额退）；**交付起 1 天质保：仅保掉包/掉订阅，不保账户封禁或死亡**；使用独立 `agiso_guide_key="gpt_pro_200_direct"`。
    - **ChatGPT Pro 500 成品号（`gpt_pro_500` / `GP5H`）**：**50x 满血顶配**（Work/Codex 个人顶级周配额且无 5 小时窗口限额，原生全量支持 Ultrafast 极速模式，不含 API Credits，实际额度以官方实时动态政策为准）；24 小时内人工现配交付（排单处理中不支持中途取消、缺货自动全额退）；**交付起 1 天质保：仅保掉包/掉订阅，不保账户封禁或死亡**；使用独立 `agiso_guide_key="gpt_pro_500_direct"`。
  - `invite_link`（Canva Pro）：识别 URL 标注为「邀请链接」，多段信息保底保留不丢字段；
  - `adobe_3field`（Adobe 成品号）：3 段及以上按「账号邮箱 / 邮箱密码 / Adobe 登录密码」标注（多余段保留为「附加信息」），2 段退化为「账号邮箱 / 登录密码」；
  - `api_relay`（Claude API VIP2 / VIP3 与 Codex API VIP2 5 档）：自动识别 `http(s)` 网址为「接口/兑换地址」、`sk-` 或长串为「API Key / 兑换码」，带键值格式清晰标注且保底保留原文；其中 **Codex API VIP2（10M/50M/100M/200M/500M，前缀 `CX10`/`CX50`/`CX1H`/`CX2H`/`CX5H`）** 统一通过 `redeem.teamsoclo.site/` 将 CDK 兑换成 API Key，Base URL 为 `https://gpt.teamsoclo.site/v1`，余量查询 `https://gpt.teamsoclo.site/check`，接入文档 `https://docs.teamsoclo.site/`，支持 `gpt-6.1-sol / gpt-6-sol / gpt-6-luna / gpt-5.6-sol`，30 天质保期内异常按未用额度比例保障。
  - `voucher`（ElevenLabs / Vibi.Pro）：URL 标为「兑换链接」，卡密标为「Vibi.Pro 激活码」，且多端文案必须如实说明在官方合作平台 Vibi.Pro（`vibi.pro`）兑换使用，不误导为 ElevenLabs 官网直充。

## 2. 紧库存防超卖与补码上限策略

- **禁止对所有 SKU 套用统一固定补码数**（例如不管上游现货余量一律按 30 枚批量上架）。当上游可售库存处于低位（尤其是高客单或紧俏 `direct_account` 商品）时，一次挂出远高于上游余量的待售兑换码会在短时集中下单时直接引发超卖和 `UPSTREAM_OUT_OF_STOCK` 客诉。
- **补码前硬核对**：
  1. 先查 Canboso 实时现货余量与当前单价，确认未触发 `max_cost_usd` 熔断；
  2. **待售码上限 <= 上游已核实可售库存**（紧库存高客单商品建议保留安全缓冲，按小批次 3–10 枚滚动补码）；
  3. 同步核对零售价、分销/代理价与上游实时美元成本（按实测加权汇率折算人民币），严禁因上游涨价导致零售或代理通道价格倒挂；
  4. 启用 16688 / 阿奇索补码前先跑 `dry_check=true` 预览，存在重复码或冲突码时按系统守卫先处理冲突再推卡。

## 3. 渠道上架合规与违禁词巡检清单

不同电商与发卡渠道（淘宝、16688、卡密分销页）对商品标题、SKU 名称与详情页有严格的内容审核要求。上架或批量改稿前必须完成以下自检：

- **品牌与商标高危词**：避免在受限类目标题中直接堆砌平台敏感品牌词、完整外文品牌缩写或平台系统明确拦截的商标词，按渠道规则使用合规中性描述。
- **网络环境与绕过类禁用词**：严禁出现涉及代理、节点、翻墙、接码、海外网络工具或绕过地区限制等违规表述。
- **账号交易与灰产触发词**：避免在审核严格渠道的标题与首图直接出现易触发系统自动下架的账号交易敏感词，改为清晰的功能说明与服务交付口径。
- **四端口径一致性**：修改任一 SKU 的交付时效（秒发 / 3-7 小时最晚 24 小时 / 24 小时配号）、保修范围或补费/售后政策时，必须一次性同步核对以下四处，避免买家在不同页面看到冲突承诺：
  1. 本文档（`docs/sku-and-copy-spec.md`）；
  2. 渠道商品标题与详情页（淘宝 / 16688）；
  3. 自动发货消息模板（阿奇索按 `agiso_guide_key` 独立模板，严禁跨品类串台词 / 16688 卡密附言）；
  4. 买家提货页（`plan2_redeem_service/frontend/`）与后台 `eta_text`。

## 4. 买家端文案与 UX 红线

买家端（`/` 与 `/r/:code`）面向真实消费者，必须严格区分**给买家看的操作指引**和**商家内部留证/风控逻辑**：

- **只讲人话和下一步动作**：告诉买家“现在处于哪一步、大概等多久、接下来要做什么”，不在首屏堆砌防御性或对抗性措辞（禁止出现“防呆”“防扯皮”“违者不保”“后果自负”等商家视角用语）。
- **严禁泄露内部实现与上游信息**：买家端界面、自动发货指引、错误提示与通知文案中绝不暴露“上游”字样、上游美元采购/换绑成本（如“$5”）、供应商或地区标识（如 Canboso、FatBunny、越南）、真实店铺邮箱明文（文档与示例一律用 `store-ultra@example.com` 等占位符）、内部 `product_id`、余额不足、限价熔断、OpenAPI 降级等内部状态码；统一转为清晰友好的引导（如“订单正在人工处理，请带兑换码联系客服”）。
- **诚实展示异步进度**：仍在排队拉人、人工配号或待保修确认的订单，必须使用明确的等待态文案与视觉状态，禁止用容易误导的绿色“已完成”角标掩盖未交付状态。
- **直登成品号新手友好**：成品号交付后优先展示清晰的账号/密码/辅助信息分区（逐行纵向排版，配合一键复制），附简洁官方登录入口与首登注意事项，不堆砌冗长说明。
- **隐私与引流克制**：买家端不默认展示未配置的个人微信或外部促销卡片；只有显式配置合法 `http://`/`https://` 店铺链接时才按需用于老客运营话术。
