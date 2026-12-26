# 商品矩阵、SKU 映射与多端文案规范

> 返回 [仓库首页](../README.md) · [文档总索引](index.md) · 架构说明见 [架构与数据流](architecture.md) · 运维手册见 [维护手册](maintenance.md) · 对账与风控见 [多渠道对账与风控规范](reconciliation-and-risk-ops.md) · 长期口径见 [ADR-0003](adr/0003-plan2-cloud-prod-and-copy-redlines.md)

本文档记录 `plan2_redeem_service` 注册商品的配置、交付模式、防超卖规则与买家端文案，需与 `plan2_redeem_service/backend/service.py` 中的商品注册表保持同步。新增 SKU、调整限价或改写多端商品文案前，先更新本表，再同步后台配置、接口契约与上架渠道。

## 1. Plan 2 注册 SKU 矩阵

注册表说明代码支持的商品。实时在售状态、渠道映射和可售库存须以上架渠道及上游实查为准。

以下 54 个 SKU 与 `plan2_redeem_service/backend/service.py` 的 `SKUS` 及 `_new_code()`（严格读取 `code_prefix`，不再静默回退）一一对应；`plan2_redeem_service/backend/agiso.py` 中的 `PLAN2_CODE_RE` 由注册表前缀动态编译生成：

| `sku_key` | 兑换码前缀 | 展示名称 | 履约链路 (`fulfillment_flow`) | 交付格式 (`delivery_format`) | 上游 `product_type` | Canboso `product_id` | 默认 16688 `goods_no` | 参考进价 (USD) | 默认熔断上限 (USD) | 买家端 SLA 说明 (`eta_text`) |
| --- | --- | --- | --- | --- | --- | --- | --- | ---: | ---: | --- |
| `ultra_shared_slot` | `U20S` | Google Ultra x20 共享车位 | `google_ultra_slot` | `slot_invite` | `slot` | `6ac26aaeec73a42d6430a837` | 后台配置 | `$13.47` | `$16.00` | 一般 3-7 小时内发家庭组邀请，最晚 24 小时 |
| `ultra_shared_slot_random` | `U20R` | Google Ultra x20 共享车位（随机积分） | `google_ultra_slot` | `slot_invite` | `slot` | `6b20106bc3fc8a99a255b9e7` | 后台配置 | `$17.02` | `$20.00` | 一般 3-7 小时内发家庭组邀请，最晚 24 小时 |
| `ultra_exclusive_slot` | `U20F` | Google Ultra x20 全额独享席位（Antigravity专用·30天保） | `google_ultra_slot` | `slot_invite` | `slot` | `6b1103e116018071fe89a263` | 后台配置 | `$49.38` | `$55.00` | 一般 3-7 小时内发家庭组邀请，最晚 24 小时 |
| `ultra_exclusive_admin` | `U20E` | Google Ultra x20 独享整组（管理员版） | `exclusive_admin` | `store_email` | `account` | `6b1698e604feb2c14e743f59` | `G80111131` | `$68.60` | `$74.00` | VIP 优先通道直连：按 4 步关闭付款资料（不删卡）、建家庭组并邀请店铺会员邮箱后，提交管理员 Gmail 直连进组；30 天套餐全保，一般 3-7 小时内交付、最晚 24 小时 |
| `ultra_admin_mother` | `U20M` | Google AI Ultra 20X 独享成品母号（管理员主号·无月保） | `direct_account` | `email_pass` | `account` | `6b250ca5a4cec1f5ebde4ba6` | 后台配置 | `$34.19` | `$40.00` | 上游人工现配交付，一般 24 小时内发出管理员邮箱、密码与 2FA 密钥；交付后 30 分钟内仅核验 Ultra 20X 订阅状态，剩余时长与额度不保 |
| `gpt_plus_apple` | `GPTA` | ChatGPT Plus 独享成品号（VIP PRO精选版·30天全保） | `direct_account` | `email_pass` | `account` | `6ac74ac2247ad165e50456de` | `G92514493` | `$7.69` | `$9.50` | 现货秒发，确认后数秒内显示账密与 2FA 密钥（首登后请立即将登录邮箱改绑为个人邮箱，勿改密码与 2FA；支持本页实时取 6 位验证码） |
| `gpt_plus_ggpay` | `GPTG` | ChatGPT Plus 独享成品号（VIP标准版·30天全保） | `direct_account` | `email_pass` | `account` | `6ae0c5f5c0080f9e151d5c21` | `G81569337` | `$5.32` | `$6.50` | 现货秒发，确认后数秒内显示账密与 2FA 密钥（支持本页实时取 6 位验证码） |
| `gpt_pro_100` | `GPTP` | ChatGPT Pro 100 独享成品号（10x升级版·24h配号·7天双保） | `direct_account` | `email_pass` | `account` | `6ae9c726ed6738dee170886e` | `G43648209` | `$65.11` | `$74.00` | 下单确认后 24 小时内人工现配交付（排单处理中不支持取消，缺货自动全额退），请收藏本页查收账密 |
| `gpt_pro_100_x5` | `GPX5` | ChatGPT Pro 100 独享成品号（24h配号·7天掉订阅保） | `direct_account` | `email_pass` | `account` | `6b2f623968f8f7a5d539d5ec` | `G23423567` | `$68.19` | `$78.00` | 下单确认后 24 小时内人工现配交付（排单处理中不支持取消，缺货自动全额退；交付起 7 天质保仅保掉订阅或包裹丢失，不保账号封禁），请收藏本页查收账密 |
| `gpt_pro_200` | `GP2H` | ChatGPT Pro 200 独享成品号（20x进阶旗舰·24h配号·24h套餐首登保） | `direct_account` | `email_pass` | `account` | `6af5b74797bebbcda854bbac` | `G31635133` | `$87.39` | `$98.00` | 下单确认后 24 小时内人工现配交付（排单处理中不支持取消，缺货自动全额退；交付起 24 小时套餐订阅与首登保障，不含违规封号），请收藏本页查收账密与内置 2FA |
| `gpt_pro_500` | `GP5H` | ChatGPT Pro 500 独享成品号（50x满血顶配·24h配号·24h套餐首登保） | `direct_account` | `email_pass` | `account` | `6af5b78c97bebbcda854db3f` | `G51169465` | `$141.71` | `$158.00` | 下单确认后 24 小时内人工现配交付（排单处理中不支持取消，缺货自动全额退；交付起 24 小时套餐订阅与首登保障，不含违规封号），请收藏本页查收账密与内置 2FA |
| `gmail_ytb_trial` | `GMLY` | Gmail 稳定号（含YTB试用·24h首登保） | `direct_account` | `email_pass` | `account` | `6b105c82466cf27600359526` | `G73725925` | `$0.96` | `$1.20` | 现货秒发，一般数秒内自动显示账号密码 |
| `gmail_new_recovery` | `GMLR` | Gmail 独立新号（全设备可登·24h首登保） | `direct_account` | `email_pass` | `account` | `6b105c82466cf27600359526` | `G89861239` | `$0.96` | `$1.20` | 现货秒发，一般数秒内自动显示邮箱与密码（手工精养 7-15 天·全设备可登·24h 首登保） |
| `gmail_multi_trial` | `GMLM` | Gmail 稳定号（多订阅试用·24h首登保） | `direct_account` | `email_pass` | `account` | `6b1711233c147a05e8ec67b3` | `G77693778` | `$1.22` | `$1.60` | 现货秒发，一般数秒内自动显示账号密码 |
| `gmail_old_ytb_trial` | `GMLO` | Gmail 老号 201X-202X（含YTB试用·24h首登保） | `direct_account` | `email_pass` | `account` | `6b2df239ca9f7ae66cfc0eda` | `G90854840` | `$1.71` | `$2.30` | 现货秒发，一般数秒内自动显示邮箱、密码与 2FA 密钥（部分批次含辅助邮箱） |
| `capcut_pro_30d` | `CC30` | CapCut Pro 成品号（30天全保·个人版） | `direct_account` | `email_pass` | `account` | `6b202306c3fc8a99a25ed103` | `G14859982` | `$1.33` | `$1.80` | 现货秒发，一般数秒内自动显示账号密码（限 1 台手机 + 1 台电脑登录） |
| `canva_pro_1m` | `CNVA` | Canva Pro 可画团队席位（1个月全保·秒发链接） | `direct_account` | `invite_link` | `account` | `6b1708b83c147a05e8ea2e75` | 后台配置 | `$0.38` | `$0.70` | 现货秒发，一般数秒内自动显示一次性加入链接，点击即可开通 Pro |
| `gpt_business_slot_1m` | `GPTB` | ChatGPT Business 独享席位（自己邮箱·自动开通·30天全保） | `generic_slot` | `slot_invite` | `slot` | `6b170a063c147a05e8ea8096` | `G53821208` | `$11.37` | `$13.50` | 提交邮箱后系统自动发起官方邀请，通常数分钟内送达、最晚 24 小时；错填邮箱请于 2 小时内联系客服加急核查，工作区不支持一键导出聊天记录 |
| `gpt_business_slot_renewable` | `GPTR` | ChatGPT Business 旗舰可续费席位（自己邮箱·可延月·30天全保） | `generic_slot` | `slot_invite` | `slot` | `6b1d8b03160111bfb6917e0c` | `G91799825` | `$17.05` | `$20.00` | 提交邮箱后排队开通官方可续费席位，最晚 24 小时内发邀请邮件；错填邮箱请于 2 小时内联系客服加急核查，到期前可续费保留工作区（暂不支持一键导出聊天记录） |
| `adobe_cc_account_1m` | `ADBA` | Adobe Creative Cloud 全套成品号（1个月全保·100GB） | `direct_account` | `adobe_3field` | `account` | `6b02b72a50b74633a57b789c` | 后台配置 | `$11.37` | `$12.50` | 现货秒发，一般数秒内自动显示邮箱与 Adobe 登录凭据（限 2 设备） |
| `adobe_cc_slot_1m` | `ADBS` | Adobe Creative Cloud 全套席位（1个月全保·自己邮箱直充） | `generic_slot` | `slot_invite` | `slot` | `6b0908ffdd968f5f7c7f040d` | 后台配置 | `$10.10` | `$12.00` | 提交您的 Adobe 邮箱后排队拉入官方团队，最晚 24 小时内发邀请邮件 |
| `claude_api_10m` | `CL10` | Claude API 10M 额度（1个月全保·VIP2秒发） | `direct_account` | `api_relay` | `account` | `6b170a7c3c147a05e8ea96f8` | 后台配置 | `$1.48` | `$1.90` | 现货秒发，数秒内自动显示 API 兑换码 / 密钥（Base URL：`https://api.nghimmo.com`，兑换 `/redeem`、查额 `/check`） |
| `claude_api_50m` | `CL50` | Claude API 50M 额度（1个月全保·VIP2秒发） | `direct_account` | `api_relay` | `account` | `6b170ac03c147a05e8eaa86e` | 后台配置 | `$3.22` | `$3.80` | 现货秒发，数秒内自动显示 API 兑换码 / 密钥（Base URL：`https://api.nghimmo.com`，兑换 `/redeem`、查额 `/check`） |
| `claude_api_100m` | `CL1H` | Claude API 100M 额度（1个月全保·VIP3秒发） | `direct_account` | `api_relay` | `account` | `6b170be03c147a05e8eaee37` | 后台配置 | `$6.63` | `$8.00` | 现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site） |
| `claude_api_200m` | `CL2H` | Claude API 200M 额度（1个月全保·VIP3秒发） | `direct_account` | `api_relay` | `account` | `6b170c0b3c147a05e8eaf8c9` | 后台配置 | `$10.95` | `$12.00` | 现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site） |
| `codex_api_10m` | `CX10` | Codex API 10M 开发者额度（30天全保·VIP2秒发） | `direct_account` | `api_relay` | `account` | `6b1704f03c147a05e8e93f7c` | `G92798949` | `$1.71` | `$2.20` | 现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site 兑换 · gpt.teamsoclo.site/v1） |
| `codex_api_50m` | `CX50` | Codex API 50M 开发者额度（30天全保·VIP2秒发） | `direct_account` | `api_relay` | `account` | `6b17054e3c147a05e8e95a20` | `G38521433` | `$3.22` | `$4.00` | 现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site 兑换 · gpt.teamsoclo.site/v1） |
| `codex_api_100m` | `CX1H` | Codex API 100M 高阶额度（30天全保·VIP2秒发） | `direct_account` | `api_relay` | `account` | `6b1705763c147a05e8e96639` | `G85115512` | `$5.12` | `$6.20` | 现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site 兑换 · gpt.teamsoclo.site/v1） |
| `codex_api_200m` | `CX2H` | Codex API 200M 重度开发额度（30天全保·VIP2秒发） | `direct_account` | `api_relay` | `account` | `6b1705f63c147a05e8e98764` | `G21892203` | `$9.66` | `$11.50` | 现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site 兑换 · gpt.teamsoclo.site/v1） |
| `codex_api_500m` | `CX5H` | Codex API 500M 旗舰开发额度（30天全保·VIP2秒发） | `direct_account` | `api_relay` | `account` | `6b17066e3c147a05e8e99f05` | `G44342808` | `$16.25` | `$19.00` | 现货秒发，一般数秒内自动显示 CDK / API 密钥（redeem.teamsoclo.site 兑换 · gpt.teamsoclo.site/v1） |
| `elevenlabs_131k` | `EL13` | ElevenLabs 语音 131K 积分（Vibi.Pro兑换·长期有效） | `direct_account` | `voucher` | `account` | `6b1cbe27160111bfb64cde78` | 后台配置 | `$2.66` | `$2.90` | 现货秒发，一般数秒内自动显示 Vibi.Pro 激活码（积分长期有效） |
| `elevenlabs_300k` | `EL30` | ElevenLabs 语音 300K 积分（Vibi.Pro兑换·长期有效） | `direct_account` | `voucher` | `account` | `6b1cbde0160111bfb64cc517` | 后台配置 | `$5.65` | `$6.30` | 现货秒发，一般数秒内自动显示 Vibi.Pro 激活码（积分长期有效） |
| `elevenlabs_1m` | `EL1M` | ElevenLabs 语音 1M 积分（Vibi.Pro兑换·长期有效） | `direct_account` | `voucher` | `account` | `6b1cbf7d160111bfb64d4a64` | 后台配置 | `$15.12` | `$17.50` | 现货秒发，一般数秒内自动显示 Vibi.Pro 激活码（积分长期有效） |
| `gemini_pro_1m_slot_5tb` | `GP1M` | Gemini Pro 1个月家庭组席位（5TB+Flow+反重力·全保） | `generic_slot` | `slot_invite` | `slot` | `6af815664d43348b7c851c12` | 后台配置 | `$3.77` | `$4.50` | 填自用 Gmail 提交后自动占座，一般 3-7 小时内发家庭组邀请，最晚 24 小时 |
| `gemini_pro_3m_slot` | `GP3M` | Gemini Pro 3个月家庭组席位（高级模型·全保） | `generic_slot` | `slot_invite` | `slot` | `6b26cac64abacf639f92d123` | 后台配置 | `$13.26` | `$15.50` | 一般 30-60 分钟内发家庭组邀请（最晚 24 小时），收到后请及时接受防过期 |
| `gemini_plus_12m_link` | `GP12` | Gemini Plus 12个月开通链接（自备卡·6h售后） | `direct_account` | `invite_link` | `account` | `6ae99887ed6738dee1616ef4` | 后台配置 | `$2.85` | `$3.80` | 现货秒发一次性开通链接，须自备银行卡或 MOMO，仅限下单后 6 小时内售后支持 |
| `gmail_vip_2fa` | `GMVP` | Gmail VIP 精养号（带2FA·24h首登保） | `direct_account` | `email_pass` | `account` | `6b2df234ca9f7ae66cfc0df8` | 后台配置 | `$1.90` | `$2.50` | 现货秒发，确认后数秒内显示账密与 2FA 密钥（支持本页实时取 6 位验证码，24h 首登保） |
| `gmail_kr_aged_2fa` | `GMKR` | 韩国 Gmail 老号 2009-2023（带2FA·24h首登保） | `direct_account` | `email_pass` | `account` | `6b2df230ca9f7ae66cfc0cd0` | 后台配置 | `$1.90` | `$2.50` | 现货秒发，确认后数秒内显示账密与 2FA 密钥（支持本页实时取 6 位验证码，24h 首登保） |
| `gpt_plus_apple_new` | `GPAN` | ChatGPT Plus 独享成品号（VIP PRO通道·30天全保） | `direct_account` | `email_pass` | `account` | `6ac74ac2247ad165e50456de` | 后台配置 | `$7.69` | `$9.50` | 现货秒发，确认后数秒内显示账密与 2FA 密钥（首登后请立即将登录邮箱改绑为个人邮箱，勿改密码与 2FA，30 天全保） |
| `capcut_pro_1m_new` | `CC1M` | CapCut Pro 个人成品号（1个月全保·新版） | `direct_account` | `email_pass` | `account` | `6b09c6c75141b688825cf975` | 后台配置 | `$1.34` | `$1.90` | 现货秒发，一般数秒内显示账密（限 1 台手机 + 1 台电脑登录，30 天全保） |
| `capcut_pro_6_7m` | `CC6M` | CapCut Pro 个人成品号（6-7个月全保） | `direct_account` | `email_pass` | `account` | `6b2827164abacf639ff12c0d` | 后台配置 | `$9.60` | `$11.50` | 现货秒发，一般数秒内显示账密（建议固定单设备与网络，6-7 个月全保） |
| `deepseek_api_30` | `DS30` | DeepSeek API $30 额度（Vibi兑换·1个月全保） | `direct_account` | `voucher` | `account` | `6b22b7a4c8b23bd3888cf486` | 后台配置 | `$3.38` | `$4.30` | 现货秒发，一般数秒内显示 Vibi 平台兑换码（非 DeepSeek 官网直充，1 个月全保） |
| `gemini_api_vibi_10` | `GV10` | Gemini API $10 额度（Vibi兑换·1个月全保） | `direct_account` | `voucher` | `account` | `6b22acbfc8b23bd38888cb3f` | 后台配置 | `$1.86` | `$2.50` | 现货秒发，一般数秒内显示 Vibi 平台兑换码（非 Google 官网 API Key，1 个月全保） |
| `minimax_300k` | `MM30` | MiniMax 语音 300K 积分（Vibi.Pro兑换·长期有效） | `direct_account` | `voucher` | `account` | `6b24191fb8a94f2978802ac2` | 后台配置 | `$5.65` | `$6.60` | 现货秒发，一般数秒内自动显示 Vibi.Pro 激活码（积分长期有效，激活后不可退换） |
| `office_365_2y` | `O365` | Office 365 家庭版成品号（5设备·2年保） | `direct_account` | `email_pass` | `account` | `6b26d0f24abacf639f948522` | 后台配置 | `$3.79` | `$4.80` | 现货秒发，一般数秒内显示账密（5 设备 2 年保；忘记密码不保，不建议依赖 OneDrive） |
| `meitu_vip_plus_30d` | `MTVP` | Meitu Vip+ 美图成品号（30天全保·单设备） | `direct_account` | `email_pass` | `account` | `6b26d0c54abacf639f94791c` | 后台配置 | `$3.00` | `$3.90` | 现货秒发，一般数秒内显示手机号与密码（严格单台固定设备登录一次，30 天全保） |
| `suno_pro_1m` | `SUNO` | Suno Pro 成品号（1个月套餐·24h首登保） | `direct_account` | `email_pass` | `account` | `6b1bae7f160111bfb6028d22` | 后台配置 | `$5.69` | `$6.80` | 现货秒发，一般数秒内显示邮箱与密码（仅享 24 小时首登质保） |
| `perplexity_pro_1m` | `PPLX` | Perplexity Pro 1个月激活CDK（限欧区条件新号·仅保激活） | `direct_account` | `voucher` | `account` | `6b26d24b4abacf639f94e0e3` | 后台配置 | `$14.40` | `$16.50` | 现货秒发 CDK，仅限欧洲 VPN 注册 Gmail 的新 Perplexity 账号激活（仅保套餐激活） |
| `gpt_plus_24h` | `GP24` | ChatGPT Plus 独享成品号（24h首登保·支持Codex） | `direct_account` | `email_pass` | `account` | `6b0828113eee0b05f329a979` | 后台配置 | `$3.66` | `$4.60` | 现货秒发，确认后数秒内显示账密与 2FA 密钥（首登后请立即改绑个人邮箱，仅享 24 小时首登质保） |
| `gpt_plus_king_30d` | `GPK3` | ChatGPT Plus 独享成品号（30天全保·Gmail一号一卡·禁Codex） | `direct_account` | `email_pass` | `account` | `6b2975548e937af9c58c4a98` | 后台配置 | `$9.47` | `$11.00` | 现货秒发，确认后数秒内显示账密与 2FA 密钥（30 天全保按未使用天数退款；首登改绑个人邮箱、禁改密/2FA、严禁使用 Codex） |
| `gpt_plus_student_4m` | `GPS4` | ChatGPT Plus 学生版成品号（4个月套餐·24h现配·30天保） | `direct_account` | `email_pass` | `account` | `6acaf57afac01298227a1117` | 后台配置 | `$30.38` | `$34.00` | 下单确认后 24 小时内人工现配交付（排单处理中不支持取消；4 个月套餐，交付起 30 天质保，验号正常后可自行修改全部资料） |
| `gpt_go_1m` | `GPGO` | ChatGPT Go 独享成品号（1个月套餐·30天全保·支持Codex） | `direct_account` | `email_pass` | `account` | `6ad4cac8c548a1744baaf7fb` | 后台配置 | `$2.86` | `$3.80` | 现货秒发，确认后数秒内显示账密、2FA 与辅助邮箱（支持 Codex；首登立即改绑个人邮箱，禁改密/2FA，30 天全保） |
| `gmail_aged_2010_2022` | `GMLA` | Gmail 随机老号 2010-2022（带辅邮/2FA·24h首登保） | `direct_account` | `email_pass` | `account` | `6b2df22bca9f7ae66cfc0bb2` | 后台配置 | `$1.44` | `$1.90` | 现货秒发，确认后数秒内显示账密与辅助邮箱/2FA 密钥（独立干净节点首登，24h 首登保） |
| `gmail_clean_aged_2fa` | `GMLC` | Gmail 纯净老号 2009-2022（未过服务·带辅邮2FA·24h首登保） | `direct_account` | `email_pass` | `account` | `6b2df227ca9f7ae66cfc0ac0` | 后台配置 | `$1.71` | `$2.30` | 现货秒发，确认后数秒内显示账密、辅助邮箱与 2FA 密钥（支持本页实时取 6 位验证码，24h 首登保） |

### 四类履约链路与多格式交付边界

- **`google_ultra_slot`（Google 家庭组席位，3 款：2 款共享车位 + 1 款 Antigravity 专用全额独享席位）**：买家输入自用 Gmail 并确认后原子扣款；上游受理进入 `waiting_fulfillment`（后台每 20 分钟自动轮询，买家页可手动刷新）；超时 24 小时或上游终止转 `needs_manual_review`。
  - 共享车位（`ultra_shared_slot` / `ultra_shared_slot_random`）：`retention_upgrade_eligible=true`，可纳入老客拼车升独享名单；
  - Antigravity 专用全额独享席位（`ultra_exclusive_slot`，前缀 `U20F`，`agiso_guide_key=google_ultra_antigravity_slot`）：`retention_upgrade_eligible=false`（不纳入老客拼车升独享名单，也不进入独享管理员续费名单）；买家端与发货文案须明确 **100% 独享完整 Family x20 Ultra 额度（不与其他买家共享额度）**、**仅限 Antigravity（反重力）使用、严禁使用 VEO3 / Google Flow（一旦系统检测到违规使用将直接移除席位且不予质保或退款）**、**质保 30 天（店铺原因丢失报障后 24 小时内修复，超过 24 小时无法修复则退款）**，以及**买家自身 Gmail 异常可换绑其他符合条件的 Gmail 时收取换绑服务费 38 元/次；若因频繁换绑触发主号邀请次数上限导致无法再换绑，因属于买家自身账号原因不予质保或退款**，且严禁在买家可见文案中出现“上游”“$5”等内部口径。
- **`generic_slot`（通用邮箱邀请席位，5 款：`gpt_business_slot_1m`、`gpt_business_slot_renewable`、`adobe_cc_slot_1m`、`gemini_pro_1m_slot_5tb`、`gemini_pro_3m_slot`）**：其中 3 款非 Google 席位接受任意合法域名邮箱（不限 `@gmail.com`），2 款 Gemini Pro 席位按页面与发货指引提交自用 Gmail；买家端强制开启「手动二次输入确认邮箱（禁止确认框粘贴）+ 提交前二次核对弹窗」。提交后原子扣款：若上游 `create_order` 即时返回已完成态（`completed`/`delivered` 或含 `deliveredAt`，如 ChatGPT Business 自动开通席位）则立即置为 `completed` 并写入 `completed_at`；仍处于排队/处理中则进入 `waiting_fulfillment` 轮询直至 `completed`。`retention_upgrade_eligible=false`，**严禁**进入 Google Ultra 升独享名单或发送 Google 升级邮件；阿奇索发货文案按独立 `agiso_guide_key`（`gpt_business_slot`、`gpt_business_slot_renewable`、`adobe_slot`、`gemini_pro_1m_slot`、`gemini_pro_3m_slot`）渲染，严禁跨品类串台词。
  - **ChatGPT Business 标准自动开通版（`gpt_business_slot_1m` / `GPTB`）**：单月独立工作区（数据默认不用于模型训练、不含 API Credits、不支持延月）；**2 小时错邮纠错提醒**——若提交后不慎填错邮箱，请于 **2 小时内** 立即带兑换码联系客服加急核查纠错（超时或官方邀请已被接受后受官方席位机制限制无法退换，严禁向买家承诺 24 小时无条件改邮）；多端统一提醒：**接受官方邀请后切勿点击「合并个人空间（Merge）」**（官方机制不可撤销），且 **团队工作区不支持一键导出全部聊天记录**，到期前请自行备份重要对话。
  - **ChatGPT Business 旗舰可续费版（`gpt_business_slot_renewable` / `GPTR`）**：支持到期前联系客服按月续费保留同一工作区与对话记录；最晚 24 小时内发官方邀请；同样执行 **2 小时内错邮加急核查** 提醒，并明确提示 **切勿点击「合并个人空间」、不支持一键导出全部聊天记录、不含 API Credits**。
- **`exclusive_admin`（Google Ultra 独享整组管理员版，`U20E`）**：
  - **核心升级卖点（对外统一口径）**：**VIP 优先通道直连 · 5 席独立管理员 · 自己 Gmail 独立管理 · 30 天套餐全保**（已升级 Canboso VIP 优先直连极速通道，告别慢速邮箱中转等待；无需使用成品号或 2FA 验证码，直接由你本人 Gmail 担任家庭组管理员，除 1 席权益承载账号外可自由邀请 4 位成员共 5 个自有席位，整组共享 30TB 云存储 + 25,000 Flow 积分；提货页 4 步直通并实时展示排单进度，一般 3–7 小时内极速交付、最晚 24 小时）。
  - **直连履约机制（前置建组 + 前置邀请店铺邮箱 + VIP 优先通道直传管理员 Gmail）**：提货页展示配置的店铺会员邮箱（`exclusive_invite_email`，由 `PLAN2_EXCLUSIVE_ADMIN_INVITE_EMAIL` / `Settings.exclusive_admin_invite_email` 驱动，文档与本地演练示例为 `store-ultra@example.com`，`delivery_on_hold` 时隐藏）。买家按 **4 步流程**提货：① 关闭常用管理员 Gmail 的 Google 付款资料（**只关闭付款资料，不要删卡**）；② 确认近 12 个月未换过家庭组并创建 Google 家庭组；③ 复制店铺会员邮箱并在家庭组内发送成员邀请；④ 勾选 4 项提货前确认（首条保持为「我已经建好家庭组了」，其余 3 项为已关闭付款资料且不删卡、已向店铺会员邮箱发送邀请、已知晓使用与售后规则）后，提交自己的常用管理员 Gmail（后端强制校验不能等于店铺邀请邮箱，否则返回 `400 WARRANTY_SAME_AS_STORE_EMAIL`）。
  - **默认直传邮箱与即时完成回退**：后端下单默认直接传 `customer_email`（即使 Canboso `/products` 仍返回 `productType: "account"` 与空 `purchaseRequirements`），仅在实时商品显式声明 `upgrade_account` / `purchaseRequirements.customerAccounts` 时改传 `customer_accounts: [email]`；受理后进入 `waiting_fulfillment`（前端显示「排队进组中」），完成后落为 `completed`（审计原因 `exclusive_fulfillment_completed`，无单独店铺凭据且无需再手工登记保修）；若直传下单 0 秒即时返回 `completed` 且带店铺凭据，则自动用 `buyer_email` 登记保修并触发 Telegram 转发（审计原因 `exclusive_auto_warranty_submitted`）直接进入 `completed`（0 秒无凭据则落 `needs_manual_review` / `UPSTREAM_EMPTY_DELIVERY`）。
  - **历史旧单兼容与发货文案同步**：存量已完成旧单（含 `delivery` + `warranty`，支持后台 `exclusive-activated` 标记生效）及存量 `delivered_pending_warranty` 旧单（支持继续提交保修登记）保持向后兼容，质保统一按 30 天周期计算；管理端订单抽屉 `retry` 在 `force_new_order=true` 时支持修改 `new_buyer_email`。阿奇索默认发货模板（`agiso_guide_key="ultra_exclusive"`，`EXCLUSIVE_DELIVERY_GUIDE`）同步为 4 步开通与 30 天质保（自成功开通日起算）指引，`link_label` 更新为「`点链接查店铺邮箱并填管理员 Gmail 提货：`」。
- **`direct_account`（直发成品/链接/API/兑换券，45 款）**：采用**按需核销、零预购囤货**模式——买家未打开兑换码核销前不向上游扣款；提交后若上游立即返回非空交付信息则直接进入 `completed`（异步配号如 `gpt_pro_100` / `gpt_pro_100_x5` / `gpt_pro_200` / `gpt_pro_500` 进入 `waiting_fulfillment` 轮询并支持 TG 机器人自动取号；上游已出单但内容为空转 `needs_manual_review` / `UPSTREAM_EMPTY_DELIVERY`）。按 `delivery_format` 无损结构化解析：
  - `email_pass`：ChatGPT（第 3 字段统一标注为「2FA 密钥」，前端内置纯本地 WebCrypto TOTP 实时 6 位动态码生成器并保留 `2fa.live` 备用）、Gmail（含辅助邮箱/2FA）、CapCut（限 1 台手机 + 1 台电脑）账号密码逐行标注；
    - **ChatGPT Plus 成品号（`gpt_plus_ggpay` VIP标准版 / `gpt_plus_apple` VIP PRO精选版）**：现货秒发 + 30 天全保；统一引导使用「Continue with password」（勿点 Google / Apple），遇 `Device Limit Reached` 换设备重登勿点 `Cancel Subscription`，单人独立使用不含原邮箱收信（勿改密/改 2FA/多人共享/接入第三方转发或自动脚本工具），Codex 如遇短信验证可自行解决或联系客服协助处理（5元）；彻底弃用历史渠道直充旧命名。
    - **ChatGPT Pro 100 成品号（`gpt_pro_100` / `GPTP`）**：升级为 **10x 升级版**（Work/Codex 无 5 小时窗口限额、GPT-6.3 Astra & GPT-6 Pro，实际额度以官方实时动态政策为准）；24 小时内人工现配交付（排单处理中不支持中途取消、缺货自动全额退）、交付起 7 天双保、不含 Ultrafast 与 API Credits，Codex 如遇短信验证可自行解决或联系客服协助处理（5元）；使用独立 `agiso_guide_key="gpt_pro_direct"`。
    - **ChatGPT Pro 100 成品号（`gpt_pro_100_x5` / `GPX5`）**：独立于旧 `gpt_pro_100` 的新增 Pro 100 成品号 SKU，对应上游应用内购款（`$68.19`）；商品标题、文案与提货页统一只写 **Pro 100**，不提任何倍数；24 小时内人工现配交付（排单不可取消、缺货全额退），**交付起 7 天仅保套餐掉订阅/包裹丢失，不保账号封禁**；须用原账号资料登录，**勿改登录邮箱、密码或 2FA，勿点取消订阅并请求退款**，遇“已达到设备限制”换浏览器；零售 **¥569.99**，代理 ¥549.99（链动三档 ¥554.99/¥549.99/¥544.99）；16688 `G23423567` 与链动 `1529877`（`fobs08`）共用同标题；使用独立 `agiso_guide_key="gpt_pro_100_x5_direct"`。
    - **ChatGPT Pro 200 成品号（`gpt_pro_200` / `GP2H`）**：**20x 进阶旗舰**（Work/Codex 无 5 小时窗口限额，部分模型支持 Ultrafast 极速模式，不含 API Credits，实际额度以官方实时动态政策为准）；24 小时内人工现配交付（排单处理中不支持中途取消、缺货自动全额退）；**交付起 24 小时套餐订阅与首登保障**：保障首次正常登录及 24 小时内非人为原因导致的套餐降级/失效，不含因多人共享、违规脚本或高风险环境引发的账号风控封禁；使用独立 `agiso_guide_key="gpt_pro_200_direct"`。
    - **ChatGPT Pro 500 成品号（`gpt_pro_500` / `GP5H`）**：**50x 满血顶配**（Work/Codex 个人旗舰级周配额且无 5 小时窗口限额，原生全量支持 Ultrafast 极速模式，不含 API Credits，实际额度以官方实时动态政策为准）；24 小时内人工现配交付（排单处理中不支持中途取消、缺货自动全额退）；**交付起 24 小时套餐订阅与首登保障**：保障首次正常登录及 24 小时内非人为原因导致的套餐降级/失效，不含因多人共享、违规脚本或高风险环境引发的账号风控封禁；使用独立 `agiso_guide_key="gpt_pro_500_direct"`。
  - `invite_link`（Canva Pro）：识别 URL 标注为「邀请链接」，多段信息保底保留不丢字段；
  - `adobe_3field`（Adobe 成品号）：3 段及以上按「账号邮箱 / 邮箱密码 / Adobe 登录密码」标注（多余段保留为「附加信息」），2 段退化为「账号邮箱 / 登录密码」；
  - `api_relay`（Claude API VIP2 / VIP3 与 Codex API VIP2 5 档）：自动识别 `http(s)` 网址为「接口/兑换地址」、`sk-` 或长串为「API Key / 兑换码」，带键值格式清晰标注且保底保留原文：
    - **Claude API VIP2（10M / 50M，前缀 `CL10`/`CL50`）**：官方接口 Base URL 为 `https://api.nghimmo.com`，兑换页为 `https://api.nghimmo.com/redeem`，余量查询页为 `https://api.nghimmo.com/check`；支持 Claude Opus / Sonnet / Haiku 全系模型，适配 Claude Code / Cursor / Cline / Cherry Studio，30 天质保期内非个人泄露导致的通道异常按剩余未用额度比例保障。
    - **Claude API VIP3（100M / 200M，前缀 `CL1H`/`CL2H`）**：通过 `https://redeem.teamsoclo.site` 将 CDK 兑换为 API Key，调用 Base URL 为 `https://gpt.teamsoclo.site/`，支持 Claude Opus / Sonnet / Haiku 全系模型，30 天按剩余额度比例保障。
    - **Codex API VIP2（10M/50M/100M/200M/500M，前缀 `CX10`/`CX50`/`CX1H`/`CX2H`/`CX5H`）**：统一通过 `https://redeem.teamsoclo.site/` 将 CDK 兑换成 API Key，Base URL 为 `https://gpt.teamsoclo.site/v1`，余量查询 `https://gpt.teamsoclo.site/check`，接入文档 `https://docs.teamsoclo.site/`，支持 `gpt-6.1-sol / gpt-6-sol / gpt-6-luna / gpt-5.6-sol`，30 天质保期内异常按未用额度比例保障。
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
- **零黑话与零占位符硬检**：上架图片、公告、详情页与知识库中严禁出现以下六类硬伤：
  1. 未替换的设计占位符文本（如空白要点标签）；
  2. 劝退转化的消极下单警告（改为明确说明“现货数秒自动直出 · 排单款按队列 3–24h 履约、缺货自动全退”）；
  3. 容易引发消费误解的质保缩写黑话（统一写清“24 小时套餐订阅与首登保障，不含违规封号”）；
  4. 灰产账号状态术语、第三方路由聚合工具名称及海外本地支付渠道简称；
  5. AI 生图工具自带的角落星标水印与涂抹失真文字（统一改用程序化矢量排版渲染）；
  6. 冗长方括号前缀遮挡手机端商品名（严格遵循第 5 节手机端前 12 字命名规范）。
- **四端口径一致性**：修改任一 SKU 的交付时效（秒发 / 3-7 小时最晚 24 小时 / 24 小时配号）、保修范围或补费/售后政策时，必须一次性同步核对以下四处，避免买家在不同页面看到冲突承诺：
  1. 本文档（`docs/sku-and-copy-spec.md`）；
  2. 渠道商品标题与详情页（淘宝 / 16688 / 链动小铺）；
  3. 自动发货消息模板（阿奇索按 `agiso_guide_key` 独立模板，严禁跨品类串台词 / 16688 卡密附言）；
  4. 买家提货页（`plan2_redeem_service/frontend/`）与后台 `eta_text`。

## 4. 买家端文案与 UX 红线

买家端（`/` 与 `/r/:code`）面向真实消费者，必须严格区分**给买家看的操作指引**和**商家内部留证/风控逻辑**：

- **只讲人话和下一步动作**：告诉买家“现在处于哪一步、大概等多久、接下来要做什么”，用正向、透明的合作语气说明边界；严禁在首屏或详情页堆砌商家对抗式、推责式或威吓式措辞（如指责买家操作失误、单方面免责声明或生硬拒保警告）。
- **严禁泄露内部实现与上游信息**：买家端界面、自动发货指引、错误提示与通知文案中绝不暴露“上游”字样、上游美元采购/换绑成本（如“$5”）、供应商或地区标识（如 Canboso、FatBunny、越南）、真实店铺邮箱明文（文档与示例一律用 `store-ultra@example.com` 等占位符）、内部 `product_id`、余额不足、限价熔断、OpenAPI 降级等内部状态码；统一转为清晰友好的引导（如“订单正在人工处理，请带兑换码联系客服”）。
- **诚实展示异步进度**：仍在排队拉人、人工配号或待保修确认的订单，必须使用明确的等待态文案与视觉状态，禁止用容易误导的绿色“已完成”角标掩盖未交付状态。
- **直登成品号新手友好**：成品号交付后优先展示清晰的账号/密码/辅助信息分区（逐行纵向排版，配合一键复制），附简洁官方登录入口与首登注意事项，不堆砌冗长说明。
- **隐私与引流克制**：买家端不默认展示未配置的个人微信或外部促销卡片；只有显式配置合法 `http://`/`https://` 店铺链接时才按需用于老客运营话术。

## 5. 核心 SKU 手机端高点击短标题规范（前 12 字必出核心 SKU 名）

移动端列表与购物车通常只露出前 12–16 个中文字符。**严禁在标题开头堆叠 `【现货秒发】【全网低价】` 等冗长方括号前缀**，统一采用「`核心 SKU 名称` · `核心档位/卖点` · `履约与质保`」结构。完整注册清单始终以第 1 节 54-SKU 矩阵为准；下表列出 31 款代表 SKU 的通用高点击短标题（适用于链动/自营展示与提货页）及严格审核渠道合规版（适用于 16688 / 淘宝风控类目），后续新增的 Gemini Pro、GPT Go、Ultra 成品母号、扩展 Gmail 与扩展 API 档位一律沿用同一命名模板：

| `sku_key` | 通用短标题（前 12 字核心 SKU 名） | 严格审核渠道合规短标题（16688 / 淘宝） | 建议零售参考 (CNY) |
| --- | --- | --- | --- |
| `ultra_shared_slot` | `Google Ultra 共享稳车 · 20x家庭组 30天保` | `Ultra 20x 共享车位 · 家庭组邀请 30天保` | ¥239.9（淘宝基准） |
| `ultra_shared_slot_random` | `Google Ultra 随机积分 · 20x家庭组 30天保` | `Ultra 20x 随机积分 · 家庭组邀请 30天保` | ¥239.9（淘宝基准） |
| `ultra_exclusive_slot` | `Google Ultra 全额独享 · 反重力专席 30天保` | `Ultra 20x 全额独享席 · 反重力专用 30天保` | 后台/渠道核价 |
| `ultra_exclusive_admin` | `Google Ultra 独享整组 · VIP直连 5席管理员` | `Ultra 20x 独享整组 · VIP直连 5席30TB` | ¥859.9–¥899.9 |
| `gpt_plus_apple` | `ChatGPT Plus 精选版 · 独享月卡 内置2FA` | `G Plus 精选独享月卡 · 30天全保 内置2FA` | ¥62.9（16688）/ ¥63.9（链动） |
| `gpt_plus_ggpay` | `ChatGPT Plus 标准版 · 独享月卡 内置2FA` | `G Plus 标准独享月卡 · 30天全保 内置2FA` | ¥56.9（16688）/ ¥57.9（链动） |
| `gpt_pro_100` | `ChatGPT Pro 100 月卡 · 10x升级 7天双保` | `G Pro 100 独享月卡 · 10x升级 7天双保` | ¥549.99（全渠道统一） |
| `gpt_pro_100_x5` | `G Pro 100 月卡 · 正价独享 7天掉订阅保` | `G Pro 100 月卡成品号 · Pro100正价独享 支持Codex 24h现配` | ¥569.99 |
| `gpt_pro_200` | `ChatGPT Pro 200 月卡 · 20x旗舰 24h现配` | `G Pro 200 旗舰月卡 · 20x配额 24h现配` | ¥828（16688）/ ¥838（链动） |
| `gpt_pro_500` | `ChatGPT Pro 500 月卡 · 50x顶配 24h现配` | `G Pro 500 顶配月卡 · 50x满血 24h现配` | ¥1488（16688）/ ¥1498（链动） |
| `gmail_ytb_trial` | `Gmail 精养稳定号 · 含YTB试用 现货秒发` | `谷歌邮箱精养稳定版 · 含试用资格 24h首登保` | 按实盘/汇率浮动 |
| `gmail_new_recovery` | `Gmail 独立新号 · 全设备可登 24h首登保` | `谷歌邮箱独立新号 · 全设备可登 24h首登保` | ¥9.5 |
| `gmail_multi_trial` | `Gmail 多资格稳定号 · 多订阅试用 现货秒发` | `谷歌邮箱多资格版 · 手工精养 24h首登保` | 按实盘/汇率浮动 |
| `gmail_old_ytb_trial` | `Gmail 高权重老号 · 201X-202X 现货秒发` | `谷歌高权重老邮箱 · 含试用资格 24h首登保` | 按实盘/汇率浮动 |
| `capcut_pro_30d` | `CapCut Pro 个人月卡 · 30天全保 现货秒发` | `CapCut Pro 月卡 · 1手机1电脑 30天全保` | ¥28.9–¥29.9（当前下架） |
| `canva_pro_1m` | `Canva Pro 团队月卡 · 秒发链接 30天全保` | `Canva 可画 Pro 月卡 · 邀请直通 30天全保` | ¥8.9–¥9.9 |
| `gpt_business_slot_1m` | `ChatGPT Business 席位 · 自己邮箱 30天全保` | `G Business 独享席位 · 自己邮箱 30天全保` | ¥106.9（16688）/ ¥109.9（链动） |
| `gpt_business_slot_renewable` | `ChatGPT Business 可续费 · 自己邮箱 30天保` | `G Business 可续费席 · 自己邮箱 30天全保` | ¥149.9（16688）/ ¥154.9（链动） |
| `adobe_cc_account_1m` | `Adobe CC 全套成品号 · 100GB云盘 30天保` | `Adobe CC 创意全套月卡 · 100GB云盘 30天保` | ¥99.9–¥105.0 |
| `adobe_cc_slot_1m` | `Adobe CC 团队席位 · 自己邮箱直充 30天保` | `Adobe CC 团队直充席 · 自己邮箱 30天全保` | ¥108.0–¥112.0 |
| `claude_api_10m` | `Claude API 10M 额度 · VIP2直连 30天保` | `Claude 接口 10M 额度 · VIP2秒发 30天按余保` | ¥19.9–¥21.9 |
| `claude_api_50m` | `Claude API 50M 额度 · VIP2直连 30天保` | `Claude 接口 50M 额度 · VIP2秒发 30天按余保` | ¥39.9–¥42.9 |
| `claude_api_100m` | `Claude API 100M 额度 · VIP3高阶 30天保` | `Claude 接口 100M 额度 · VIP3秒发 30天按余保` | ¥79.9–¥83.9 |
| `claude_api_200m` | `Claude API 200M 额度 · VIP3高阶 30天保` | `Claude 接口 200M 额度 · VIP3秒发 30天按余保` | ¥109.0–¥115.0 |
| `codex_api_10m` | `Codex API 10M 额度 · VIP2直连 入门尝鲜` | `Codex 编程接口 10M · VIP2秒发 30天按余保` | ¥19.9–¥20.9 |
| `codex_api_50m` | `Codex API 50M 额度 · VIP2直连 日常开发` | `Codex 编程接口 50M · VIP2秒发 30天按余保` | ¥35.9–¥36.9 |
| `codex_api_100m` | `Codex API 100M 额度 · VIP2直连 高频主推` | `Codex 编程接口 100M · VIP2秒发 30天按余保` | ¥56.9–¥58.9 |
| `codex_api_200m` | `Codex API 200M 额度 · VIP2直连 重度工程` | `Codex 编程接口 200M · VIP2秒发 30天按余保` | ¥98.9–¥102.9 |
| `codex_api_500m` | `Codex API 500M 额度 · VIP2直连 团队旗舰` | `Codex 编程接口 500M · VIP2秒发 30天按余保` | ¥159.9–¥165.9 |
| `elevenlabs_131k` | `Vibi.Pro 131K 语音 · 长期积分 现货秒发` | `AI语音 Vibi.Pro 131K · 长期积分 现货秒发` | ¥29.9–¥31.9（当前下架） |
| `elevenlabs_300k` | `Vibi.Pro 300K 语音 · 长期积分 现货秒发` | `AI语音 Vibi.Pro 300K · 长期积分 现货秒发` | ¥55.9–¥58.9（当前下架） |
| `elevenlabs_1m` | `Vibi.Pro 1M 语音 · 长期积分 现货秒发` | `AI语音 Vibi.Pro 1M · 长期积分 现货秒发` | ¥119.0–¥125.0（当前下架） |

## 6. 买家 Top-5 高频场景话术库（千牛 / AI 店小蜜零摩擦标准答复）

基于历史 479 位千牛真实买家的咨询分布提炼，以下 5 套标准回复直接覆盖 80%+ 售前咨询；语气保持专业、直接、零说教，且不触发电商平台违禁词：

1. **场景一：共享车位 vs 全额独享席位 vs 独享整组有什么区别？（占比 34.9%）**
   > 您好，这三档核心区别在于「额度归属、是否带积分/云盘、能不能拉自己人」：
   > ① **共享车位（稳车 / 随机积分）**：加入店铺家庭组体验 Ultra 20x，高性价比之选，适合轻度日常体验（稳车 0 积分保底，随机款含组内随机 Flow 积分）；
   > ② **全额独享席位（Antigravity 专用）**：100% 独享完整 Family x20 额度，不与他人拼额度，专供 Antigravity 高频开发使用（请勿用于 VEO3 / Flow）；
   > ③ **独享整组（5 席管理员 · VIP 优先直连）**：用您自己的 Gmail 当家庭组管理员，除 1 席权益承载账号外还能再拉 4 位自己人，整组共享 30TB 云盘 + 25,000 Flow 积分，已升级 VIP 优先通道直连进组，体验更省心。
2. **场景二：质保多久？掉线、套餐失效、封号或退款怎么算？（占比 28.2%）**
   > 您好，我们每款商品的保障期限都是透明写明的：
   > • **30 天套餐全保**（Google Ultra 各档、ChatGPT Plus / Business、Adobe、Canva、Claude / Codex API）：质保期内非个人违规或泄露导致的权益失效，优先免费修复/补发；确实无法修复按剩余天数或未用额度比例退款（API 按未用额度比例保障）；
   > • **ChatGPT Pro 100**：享交付起 7 天双保；**ChatGPT Pro 200 / 500**：享交付起 24 小时套餐订阅与首登保障（保障首登可用与 24h 内套餐状态正常，不含因多人共享、改密或异常环境触发的账号封禁）；
   > • **履约保障**：排单/现配类商品如遇缺货自动全额退款，未核销的兑换码不产生扣费，您可放心下单。
3. **场景三：Antigravity（反重力）/ Claude / Gemini / Codex 额度与使用环境说明（占比 27.8%）**
   > 您好，核心配额与使用建议如下：
   > • **Antigravity / Gemini**：Google Ultra 20x 均支持对应高阶功能（实际额度与模型灰度以官方页面实时为准）；高频使用反重力强烈推荐「全额独享席位」或「独享整组 VIP」，避免共享波动；
   > • **ChatGPT / Codex 会员**：Pro 100 / 200 / 500 分别对应 10x / 20x / 50x 个人推理配额，Work 与 Codex 无 5 小时窗口限额（Pro 200 部分支持 Ultrafast，Pro 500 原生全量支持），均不含 API Credits；
   > • **开发者 API**：Claude API（VIP2 `api.nghimmo.com` / VIP3 `teamsoclo.site`）覆盖 Opus / Sonnet / Haiku 全系；Codex API（`gpt.teamsoclo.site/v1`）覆盖 `gpt-6.1-sol / gpt-6-sol / gpt-6-luna / gpt-5.6-sol`，现货秒发 CDK 自助兑换；
   > • **使用环境建议**：建议使用稳定、干净的常用个人网络环境单人登录，不频繁切换地区或多人共用，可有效保持账号长期稳定。
4. **场景四：下单前 Google 账号需要准备什么？（占比 18.8%）**
   > 您好，下单 Google Ultra 家庭组前只需花 10 秒核对两项即可一次顺利进组：
   > ① **12 个月家庭组冷却检查**：确认您用来进组（或当管理员）的 Gmail 近 12 个月内没有切换/退出过其他家庭组，且当前没有生效中的 Google 付费订阅；
   > ② **独享整组管理员必做**：请在 Google 付款中心「关闭付款资料」后再建家庭组——**特别提醒：只需关闭付款资料，千万不要删除绑定的银行卡**；完成后按提货页 4 步邀请店铺会员邮箱并提交管理员 Gmail，即可进入 VIP 优先直连队列。
5. **场景五：各主力档位价格参考与代理白标支持（占比 16.9%）**
   > 您好，目前店铺热销主力参考如下（实时售价以下单页为准）：
   > • **ChatGPT 系列**：Plus 独享月卡 ¥56.9 起（现货秒发+内置 2FA）｜Business 自己邮箱席位 ¥106.9 起（可续费版 ¥149.9 起）｜Pro 100 / 200 / 500 旗舰独享 ¥549.99 / ¥828 / ¥1488 档（24h 人工现配）；
   > • **Google Ultra 20x**：共享车位 ¥239.9 起｜独享整组（5 席管理员 · VIP 优先直连 · 30TB + 25K 积分）¥859.9–¥899.9 档；
   > • **开发者 API（现货秒发）**：Claude API 10M ¥19.9 起 / 50M ¥39.9 起 / 100M ¥79.9 起｜Codex API VIP2 10M ¥19.9 起 / 100M 高频主推 ¥56.9 起；
   > • **代理与白标合作**：全品类支持自助代理分销与白标 API 对接，享阶梯供货价与自动发卡提货系统，有合作意向可直接留言「代理对接」。

## 7. 跨平台目录精简、合规替换与待拍板事项（16688 / 淘宝 / 链动）

### 7.1 店铺目录精简方案（清理 0 商品空分类）

实盘巡检显示，16688 当前存在 `谷歌邮箱（0）`、`Google Ultra 直充（0）`、`未分类（0）` 等空分类，链动小铺同样存在多个 `共 0 种商品` 的空目录，容易稀释买家信任感并拉低移动端浏览效率。建议三端统一收敛为 **4 个高辨识度主分类**（下架品类隐藏对应空分类，复架时再恢复显示）：

1. **Google Ultra 20x & Gemini 专区**：收拢 `ultra_exclusive_admin`、`ultra_exclusive_slot`、`ultra_shared_slot`、`ultra_shared_slot_random`、`ultra_admin_mother` 与在售 `gemini_pro_*`；
2. **ChatGPT 旗舰会员专区**：收拢 `gpt_go_*`、`gpt_plus_ggpay`、`gpt_plus_apple`、`gpt_business_slot_1m`、`gpt_business_slot_renewable`、`gpt_pro_100`、`gpt_pro_200`、`gpt_pro_500`；
3. **开发者 API 专线（Claude / Codex）**：收拢全部在售 `claude_api_*` 与 `codex_api_*` 档位；
4. **效率设计 & 稳定邮箱**：收拢 `canva_pro_1m`、`adobe_cc_account_1m`、`adobe_cc_slot_1m` 及在售 `gmail_*`（`capcut_pro_30d` 与 `elevenlabs_*` 下架期间不单独占空栏）。

### 7.2 跨平台合规词替换速查

| 场景 | 禁用/高风险表述方向 | 推荐安全表述（三端通用） |
| --- | --- | --- |
| 网络环境提醒 | 涉及翻墙工具、代理节点、绕过地区限制等词 | 「建议使用稳定、干净的常用个人网络环境登录」 |
| 高阶套餐保障 | 含糊的缩写黑话、账号异常灰产术语、绝对化承诺 | 「交付起 24 小时套餐订阅与首登保障（不含违规使用触发的账号风控）」 |
| 排单履约预期 | 劝退式警示语、模糊的“尽快发” | 「下单后 24 小时内按队列现配交付，提货页实时查进度，缺货自动全额退」 |
| 严格审核平台标题 | 完整外文高敏商标词堆砌、冗长 `【】` 营销前缀 | 「核心简称前置（如 `G Pro 200` / `Ultra 20x`），前 12 字完整露出型号与档位」 |
| 公开主图与对比图 | 跨平台名称/他端低价/平台货号、站外域名 URL、内部运营占比、广告法极限词 | 「全部公开发布图保持渠道中性（仅标注起售价与实时价以下单页为准），不含外链域名与极限词；API 具体 Base URL / 兑换页仅在提货页与售后指引展示」 |

### 7.3 已拍板口径（2026-12-15 统一落地）

以下长期口径已同步固化为 [ADR-0003](adr/0003-plan2-cloud-prod-and-copy-redlines.md)：

1. **ChatGPT Pro 100（`gpt_pro_100` / `G43648209`）全渠道统一标价**：统一收口为 **¥549.99**（16688 / 链动小铺 / 代理建议零售价同步对齐）。
2. **跨端主品牌名统一**：全渠道主品牌统一为「**瑕蝶 AI 源头直供**」（简称「**瑕蝶 AI**」，自助提货页「**瑕蝶 AI 自助提货**」，代理端「**瑕蝶 AI 代理台**」；代理白标页保持纯中性「AI 自助提货中心」，既有提货域名 `xiaomaoai.me` 保持技术兼容不变）。

## 8. 程序化视觉资产与店铺文案包生成规范

所有店铺横幅、对比图、买前指南图与爆款主图均通过 `scripts/generate_storefront_pack.py` 由无头 Chromium（2x DPR 超采样）程序化渲染，彻底消除 AI 生图水印、文字糊边与手工改价易错问题：

- **统一视觉令牌（呼应 Plan 2 Porcelain Studio 浅色体系）**：浅瓷底色、实体纯白高对比卡片、克制的自营深鸢尾/紫粉强调色、高对比深墨字色与本地 `Noto Sans SC` 矢量中文字体（详细规范见 [DESIGN_REFERENCE.md](../plan2_redeem_service/frontend/DESIGN_REFERENCE.md)）。
- **公开发布图合规门禁**：`scripts/generate_storefront_pack.py` 在渲染每张 PNG 时自动扫描渲染文本（`document.body.innerText`），严禁出现跨平台名称（`淘宝` / `16688` / `链动`）、平台货号（`G80111131` 等）、上游通道名（`Canboso` / `FatBunny`）、站外域名（`nghimmo.com` / `teamsoclo.site`）、内部占比指标及广告法极限词（`最适合` / `最省心` / `最高` / `极限` / `顶级` 等），确保全部 9 张成品图可直接安全上架任意电商平台。API 接入地址统一收录于 `docs/sku-and-copy-spec.md` 与 `storefront_copy_pack.json` 的 `api_endpoints` / `post_purchase_api_guides`（仅用于提货页、发货卡片与客服售后指引）。
- **一键再生**：价格、套餐或公告调整后，更新配置并执行 `python -X utf8 scripts/generate_storefront_pack.py --out-dir .local_data/work/storefront-pack`，即可将 9 张高清 PNG（1920×600 / 1200×1200 / 1080×1080）与三端可复用文案载荷 `storefront_copy_pack.json` 输出到统一的本地忽略草稿目录。
