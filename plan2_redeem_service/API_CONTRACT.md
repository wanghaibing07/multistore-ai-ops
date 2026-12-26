# Plan 2 自助提货与履约服务 — 前后端接口契约 (v1)

> 共享约定文件。前端 (`plan2_redeem_service/frontend/`) 与后端 (`plan2_redeem_service/backend/`) 严格以此契约对接 · [文档总索引](../docs/index.md)

## 快速导航

- [1. 目录与部署约定](#1-目录与部署约定) · [2. 业务常量与枚举（54 SKU / 状态机）](#2-业务常量与枚举) · [3. 通用约定](#3-通用约定)
- [4. 买家公开接口 (`/api/v1/public/*`)](#4-买家公开接口-apiv1public) · [5. 商家后台接口 (`/api/v1/admin/*`)](#5-商家后台接口-apiv1admin)
- [6. 阿奇索（Agiso）自动发货接口](#6-阿奇索agiso自动发货接口) · [7. 健康检查](#7-健康检查) · [8. 老客续费与升级运营接口](#8-老客续费与升级运营接口-apiv1adminretention需管理员鉴权)
- [9. 独享整组 Dot 自动化履约与运行期配置](#9-独享整组-dot-自动化履约与运行期配置) · [10. 10x 架构升级接口](#10-10x-架构升级接口梯队直连上游自检批量操作与安全护栏)
- [11. 代理管理接口 (`/api/v1/admin/agents/*`)](#11-代理管理接口-apiv1adminagents管理员鉴权) · [12. 代理工作台与 Partner API](#12-代理工作台-apiv1agent-与开放合作方接口-apiv1partner)

## 1. 目录与部署约定

- 模块目录：`plan2_redeem_service/`（相对仓库根目录）
- 前端目录：`plan2_redeem_service/frontend/`（React + TypeScript + Vite，构建产物输出到 `frontend/dist/`）
- 后端目录：`plan2_redeem_service/backend/`（Python 3.12 + FastAPI + Uvicorn + SQLite WAL + httpx + SMTP）
- 测试目录：`plan2_redeem_service/tests/`（后端单元测试与集成测试）
- 同源部署：
  - 开发期：Vite dev server 将 `/api` 代理到 `http://127.0.0.1:8000`。
  - 生产期：FastAPI 挂载 `/api/v1/*`，并在 `frontend/dist/` 存在时托管静态资源与 SPA fallback（`/`, `/r/{code}`, `/admin`, `/admin/*`, `/agent`, `/agent/*` 返回 `frontend/dist/index.html`）。

## 2. 业务常量与枚举

### 2.1 SKU 定义 (`sku_key`，共 54 个)

| `sku_key` | `code_prefix` | 展示名称 (`sku_title`) | `product_type` | `fulfillment_flow` | `delivery_format` | Canboso `productId` | 默认 `goods_no` | 参考进价 | 默认熔断上限 `max_cost_usd` | 留存升独享 (`retention_upgrade_eligible`) |
|---|---|---|---|---|---|---|---:|---:|---:|---|
| `ultra_shared_slot` | `U20S` | Google Ultra x20 共享车位 | `slot` | `google_ultra_slot` | `slot_invite` | `6ac26aaeec73a42d6430a837` | — | `$13.47` | `$16.00` | `true` |
| `ultra_shared_slot_random` | `U20R` | Google Ultra x20 共享车位（随机积分） | `slot` | `google_ultra_slot` | `slot_invite` | `6b20106bc3fc8a99a255b9e7` | — | `$17.02` | `$20.00` | `true` |
| `ultra_exclusive_slot` | `U20F` | Google Ultra x20 全额独享席位（Antigravity专用·30天保） | `slot` | `google_ultra_slot` | `slot_invite` | `6b1103e116018071fe89a263` | — | `$49.38` | `$55.00` | `false` |
| `ultra_exclusive_admin` | `U20E` | Google Ultra x20 独享整组（管理员版） | `account` | `exclusive_admin` | `store_email` | `6b1698e604feb2c14e743f59` | `G80111131` | `$68.60` | `$74.00` | `false` |
| `ultra_admin_mother` | `U20M` | Google AI Ultra 20X 独享成品母号（管理员主号·无月保） | `account` | `direct_account` | `email_pass` | `6b250ca5a4cec1f5ebde4ba6` | — | `$34.19` | `$40.00` | `false` |
| `gpt_plus_apple` | `GPTA` | ChatGPT Plus 独享成品号（VIP PRO精选版·30天全保） | `account` | `direct_account` | `email_pass` | `6ac74ac2247ad165e50456de` | `G92514493` | `$7.69` | `$9.50` | `false` |
| `gpt_plus_ggpay` | `GPTG` | ChatGPT Plus 独享成品号（VIP标准版·30天全保） | `account` | `direct_account` | `email_pass` | `6ae0c5f5c0080f9e151d5c21` | `G81569337` | `$5.32` | `$6.50` | `false` |
| `gpt_pro_100` | `GPTP` | ChatGPT Pro 100 独享成品号（10x升级版·24h配号·7天双保） | `account` | `direct_account` | `email_pass` | `6ae9c726ed6738dee170886e` | `G43648209` | `$65.11` | `$74.00` | `false` |
| `gpt_pro_100_x5` | `GPX5` | ChatGPT Pro 100 独享成品号（经典5X档·24h配号·7天掉订阅保） | `account` | `direct_account` | `email_pass` | `6b2f623968f8f7a5d539d5ec` | `G23423567` | `$68.19` | `$78.00` | `false` |
| `gpt_pro_200` | `GP2H` | ChatGPT Pro 200 独享成品号（20x进阶旗舰·24h配号·24h套餐首登保） | `account` | `direct_account` | `email_pass` | `6af5b74797bebbcda854bbac` | `G31635133` | `$87.39` | `$98.00` | `false` |
| `gpt_pro_500` | `GP5H` | ChatGPT Pro 500 独享成品号（50x满血顶配·24h配号·24h套餐首登保） | `account` | `direct_account` | `email_pass` | `6af5b78c97bebbcda854db3f` | `G51169465` | `$141.71` | `$158.00` | `false` |
| `gmail_ytb_trial` | `GMLY` | Gmail 稳定号（含YTB试用·24h首登保） | `account` | `direct_account` | `email_pass` | `6b105c82466cf27600359526` | `G73725925` | `$0.96` | `$1.20` | `false` |
| `gmail_new_recovery` | `GMLR` | Gmail 独立新号（全设备可登·24h首登保） | `account` | `direct_account` | `email_pass` | `6b105c82466cf27600359526` | `G89861239` | `$0.96` | `$1.20` | `false` |
| `gmail_multi_trial` | `GMLM` | Gmail 稳定号（多订阅试用·24h首登保） | `account` | `direct_account` | `email_pass` | `6b1711233c147a05e8ec67b3` | `G77693778` | `$1.22` | `$1.60` | `false` |
| `gmail_old_ytb_trial` | `GMLO` | Gmail 老号 201X-202X（含YTB试用·24h首登保） | `account` | `direct_account` | `email_pass` | `6b2df239ca9f7ae66cfc0eda` | `G90854840` | `$1.71` | `$2.30` | `false` |
| `capcut_pro_30d` | `CC30` | CapCut Pro 成品号（30天全保·个人版） | `account` | `direct_account` | `email_pass` | `6b202306c3fc8a99a25ed103` | `G14859982` | `$1.33` | `$1.80` | `false` |
| `canva_pro_1m` | `CNVA` | Canva Pro 可画团队席位（1个月全保·秒发链接） | `account` | `direct_account` | `invite_link` | `6b1708b83c147a05e8ea2e75` | — | `$0.38` | `$0.70` | `false` |
| `gpt_business_slot_1m` | `GPTB` | ChatGPT Business 独享席位（自己邮箱·自动开通·30天全保） | `slot` | `generic_slot` | `slot_invite` | `6b170a063c147a05e8ea8096` | `G53821208` | `$11.37` | `$13.50` | `false` |
| `gpt_business_slot_renewable` | `GPTR` | ChatGPT Business 旗舰可续费席位（自己邮箱·可延月·30天全保） | `slot` | `generic_slot` | `slot_invite` | `6b1d8b03160111bfb6917e0c` | `G91799825` | `$17.05` | `$20.00` | `false` |
| `adobe_cc_account_1m` | `ADBA` | Adobe Creative Cloud 全套成品号（1个月全保·100GB） | `account` | `direct_account` | `adobe_3field` | `6b02b72a50b74633a57b789c` | — | `$11.37` | `$12.50` | `false` |
| `adobe_cc_slot_1m` | `ADBS` | Adobe Creative Cloud 全套席位（1个月全保·自己邮箱直充） | `slot` | `generic_slot` | `slot_invite` | `6b0908ffdd968f5f7c7f040d` | — | `$10.10` | `$12.00` | `false` |
| `claude_api_10m` | `CL10` | Claude API 10M 额度（1个月全保·VIP2秒发） | `account` | `direct_account` | `api_relay` | `6b170a7c3c147a05e8ea96f8` | — | `$1.48` | `$1.90` | `false` |
| `claude_api_50m` | `CL50` | Claude API 50M 额度（1个月全保·VIP2秒发） | `account` | `direct_account` | `api_relay` | `6b170ac03c147a05e8eaa86e` | — | `$3.22` | `$3.80` | `false` |
| `claude_api_100m` | `CL1H` | Claude API 100M 额度（1个月全保·VIP3秒发） | `account` | `direct_account` | `api_relay` | `6b170be03c147a05e8eaee37` | — | `$6.63` | `$8.00` | `false` |
| `claude_api_200m` | `CL2H` | Claude API 200M 额度（1个月全保·VIP3秒发） | `account` | `direct_account` | `api_relay` | `6b170c0b3c147a05e8eaf8c9` | — | `$10.95` | `$12.00` | `false` |
| `codex_api_10m` | `CX10` | Codex API 10M 开发者额度（30天全保·VIP2秒发） | `account` | `direct_account` | `api_relay` | `6b1704f03c147a05e8e93f7c` | `G92798949` | `$1.71` | `$2.20` | `false` |
| `codex_api_50m` | `CX50` | Codex API 50M 开发者额度（30天全保·VIP2秒发） | `account` | `direct_account` | `api_relay` | `6b17054e3c147a05e8e95a20` | `G38521433` | `$3.22` | `$4.00` | `false` |
| `codex_api_100m` | `CX1H` | Codex API 100M 高阶额度（30天全保·VIP2秒发） | `account` | `direct_account` | `api_relay` | `6b1705763c147a05e8e96639` | `G85115512` | `$5.12` | `$6.20` | `false` |
| `codex_api_200m` | `CX2H` | Codex API 200M 重度开发额度（30天全保·VIP2秒发） | `account` | `direct_account` | `api_relay` | `6b1705f63c147a05e8e98764` | `G21892203` | `$9.66` | `$11.50` | `false` |
| `codex_api_500m` | `CX5H` | Codex API 500M 旗舰开发额度（30天全保·VIP2秒发） | `account` | `direct_account` | `api_relay` | `6b17066e3c147a05e8e99f05` | `G44342808` | `$16.25` | `$19.00` | `false` |
| `elevenlabs_131k` | `EL13` | ElevenLabs 语音 131K 积分（Vibi.Pro兑换·长期有效） | `account` | `direct_account` | `voucher` | `6b1cbe27160111bfb64cde78` | — | `$2.66` | `$2.90` | `false` |
| `elevenlabs_300k` | `EL30` | ElevenLabs 语音 300K 积分（Vibi.Pro兑换·长期有效） | `account` | `direct_account` | `voucher` | `6b1cbde0160111bfb64cc517` | — | `$5.65` | `$6.30` | `false` |
| `elevenlabs_1m` | `EL1M` | ElevenLabs 语音 1M 积分（Vibi.Pro兑换·长期有效） | `account` | `direct_account` | `voucher` | `6b1cbf7d160111bfb64d4a64` | — | `$15.12` | `$17.50` | `false` |
| `gemini_pro_1m_slot_5tb` | `GP1M` | Gemini Pro 1个月家庭组席位（5TB+Flow+反重力·全保） | `slot` | `generic_slot` | `slot_invite` | `6af815664d43348b7c851c12` | — | `$3.77` | `$4.50` | `false` |
| `gemini_pro_3m_slot` | `GP3M` | Gemini Pro 3个月家庭组席位（高级模型·全保） | `slot` | `generic_slot` | `slot_invite` | `6b26cac64abacf639f92d123` | — | `$13.26` | `$15.50` | `false` |
| `gemini_plus_12m_link` | `GP12` | Gemini Plus 12个月开通链接（自备卡·6h售后） | `account` | `direct_account` | `invite_link` | `6ae99887ed6738dee1616ef4` | — | `$2.85` | `$3.80` | `false` |
| `gmail_vip_2fa` | `GMVP` | Gmail VIP 精养号（带2FA·24h首登保） | `account` | `direct_account` | `email_pass` | `6b2df234ca9f7ae66cfc0df8` | — | `$1.90` | `$2.50` | `false` |
| `gmail_kr_aged_2fa` | `GMKR` | 韩国 Gmail 老号 2009-2023（带2FA·24h首登保） | `account` | `direct_account` | `email_pass` | `6b2df230ca9f7ae66cfc0cd0` | — | `$1.90` | `$2.50` | `false` |
| `gpt_plus_apple_new` | `GPAN` | ChatGPT Plus 独享成品号（VIP PRO通道·30天全保） | `account` | `direct_account` | `email_pass` | `6ac74ac2247ad165e50456de` | — | `$7.69` | `$9.50` | `false` |
| `capcut_pro_1m_new` | `CC1M` | CapCut Pro 个人成品号（1个月全保·新版） | `account` | `direct_account` | `email_pass` | `6b09c6c75141b688825cf975` | — | `$1.34` | `$1.90` | `false` |
| `capcut_pro_6_7m` | `CC6M` | CapCut Pro 个人成品号（6-7个月全保） | `account` | `direct_account` | `email_pass` | `6b2827164abacf639ff12c0d` | — | `$9.60` | `$11.50` | `false` |
| `deepseek_api_30` | `DS30` | DeepSeek API $30 额度（Vibi兑换·1个月全保） | `account` | `direct_account` | `voucher` | `6b22b7a4c8b23bd3888cf486` | — | `$3.38` | `$4.30` | `false` |
| `gemini_api_vibi_10` | `GV10` | Gemini API $10 额度（Vibi兑换·1个月全保） | `account` | `direct_account` | `voucher` | `6b22acbfc8b23bd38888cb3f` | — | `$1.86` | `$2.50` | `false` |
| `minimax_300k` | `MM30` | MiniMax 语音 300K 积分（Vibi.Pro兑换·长期有效） | `account` | `direct_account` | `voucher` | `6b24191fb8a94f2978802ac2` | — | `$5.65` | `$6.60` | `false` |
| `office_365_2y` | `O365` | Office 365 家庭版成品号（5设备·2年保） | `account` | `direct_account` | `email_pass` | `6b26d0f24abacf639f948522` | — | `$3.79` | `$4.80` | `false` |
| `meitu_vip_plus_30d` | `MTVP` | Meitu Vip+ 美图成品号（30天全保·单设备） | `account` | `direct_account` | `email_pass` | `6b26d0c54abacf639f94791c` | — | `$3.00` | `$3.90` | `false` |
| `suno_pro_1m` | `SUNO` | Suno Pro 成品号（1个月套餐·24h首登保） | `account` | `direct_account` | `email_pass` | `6b1bae7f160111bfb6028d22` | — | `$5.69` | `$6.80` | `false` |
| `perplexity_pro_1m` | `PPLX` | Perplexity Pro 1个月激活CDK（限欧区条件新号·仅保激活） | `account` | `direct_account` | `voucher` | `6b26d24b4abacf639f94e0e3` | — | `$14.40` | `$16.50` | `false` |
| `gpt_plus_24h` | `GP24` | ChatGPT Plus 独享成品号（24h首登保·支持Codex） | `account` | `direct_account` | `email_pass` | `6b0828113eee0b05f329a979` | — | `$3.66` | `$4.60` | `false` |
| `gpt_plus_king_30d` | `GPK3` | ChatGPT Plus 独享成品号（30天全保·Gmail一号一卡·禁Codex） | `account` | `direct_account` | `email_pass` | `6b2975548e937af9c58c4a98` | — | `$9.47` | `$11.00` | `false` |
| `gpt_plus_student_4m` | `GPS4` | ChatGPT Plus 学生版成品号（4个月套餐·24h现配·30天保） | `account` | `direct_account` | `email_pass` | `6acaf57afac01298227a1117` | — | `$30.38` | `$34.00` | `false` |
| `gpt_go_1m` | `GPGO` | ChatGPT Go 独享成品号（1个月套餐·30天全保·支持Codex） | `account` | `direct_account` | `email_pass` | `6ad4cac8c548a1744baaf7fb` | — | `$2.86` | `$3.80` | `false` |
| `gmail_aged_2010_2022` | `GMLA` | Gmail 随机老号 2010-2022（带辅邮/2FA·24h首登保） | `account` | `direct_account` | `email_pass` | `6b2df22bca9f7ae66cfc0bb2` | — | `$1.44` | `$1.90` | `false` |
| `gmail_clean_aged_2fa` | `GMLC` | Gmail 纯净老号 2009-2022（未过服务·带辅邮2FA·24h首登保） | `account` | `direct_account` | `email_pass` | `6b2df227ca9f7ae66cfc0ac0` | — | `$1.71` | `$2.30` | `false` |

- 4 类履约分流规则（由后端元数据 `fulfillment_flow` 驱动，免数据库表迁移）：
  1. `google_ultra_slot`（`ultra_shared_slot` / `ultra_shared_slot_random` / `ultra_exclusive_slot`）：Google 家庭组席位拉人链路，买家填自用 Gmail 并确认后进入 `waiting_fulfillment`；其中仅 `ultra_shared_slot` / `ultra_shared_slot_random` 的 `retention_upgrade_eligible=true`（可进入老客拼车升独享名单）。`ultra_exclusive_slot`（前缀 `U20F`，`agiso_guide_key="google_ultra_antigravity_slot"`）为 100% 独享完整 Family x20 Ultra 额度（仅限 Antigravity 使用，严禁使用 VEO3 / Google Flow），`retention_upgrade_eligible=false` 且不属于 `exclusive_admin`，不进入老客升独享或独享管理员续费名单；买家端与发货文案明确 30 天质保（店铺原因丢失报障后 24 小时内修复，超 24 小时无法修复则退款）及买家自身 Gmail 异常换绑服务费 38 元/次（频繁换绑触发主号邀请次数上限无法再换绑则不予质保或退款），且严禁暴露“上游”“$5”或供应商名称。
  2. `generic_slot`（共 5 款：`gpt_business_slot_1m` / `gpt_business_slot_renewable` / `adobe_cc_slot_1m` / `gemini_pro_1m_slot_5tb` / `gemini_pro_3m_slot`）：通用邮箱邀请席位链路（其中 3 款非 Google 席位接受任意合法域名邮箱，2 款 Gemini Pro 席位引导填写自用 Gmail），提交后若即时完成直落 `completed`，否则进入 `waiting_fulfillment` 轮询直至 `completed`；`retention_upgrade_eligible=false`，**严禁**进入 Google Ultra 拼车升独享名单或发送 Google 升级邮件，阿奇索文案按独立 `agiso_guide_key` 分流。
  3. `exclusive_admin`（`ultra_exclusive_admin`，前缀 `U20E`）：Google Ultra 独享整组管理员版。新机制采用“前置建组 + 前置邀请店铺邮箱 + 提货页直连提交管理员 Gmail”（4 步：关闭付款资料且不要删卡 -> 创建家庭组 -> 邀请店铺会员邮箱 -> 提交管理员 Gmail）：公开查询返回 `exclusive_invite_email`（来自 `PLAN2_EXCLUSIVE_ADMIN_INVITE_EMAIL` / `Settings.exclusive_admin_invite_email`，`delivery_on_hold` 时为 `null`）；核销要求传入 `buyer_email` 并校验不等于店铺邀请邮箱（否则返回 `400 WARRANTY_SAME_AS_STORE_EMAIL`）；下单默认直接传 `customer_email`（即使 Canboso `/products` 仍返回 `productType: "account"` 与空 `purchaseRequirements`），仅在实时商品显式声明 `upgrade_account` / `purchaseRequirements.customerAccounts` 时改传 `customer_accounts: [email]`；直传受理进入 `waiting_fulfillment`（前端显示「排队进组中」），完成后落为 `completed`（审计原因 `exclusive_fulfillment_completed`，无单独 `delivery`/`warranty` 且无需再手工登记保修）；若直传下单 0 秒即时返回 `completed` 且带店铺凭据，自动用 `buyer_email` 登记保修并触发 Telegram 转发（审计原因 `exclusive_auto_warranty_submitted`）直落 `completed`（无合法邮箱则落 `delivered_pending_warranty`）；若直传下单 0 秒即时返回 `completed` 且无凭据，则落 `needs_manual_review`（`UPSTREAM_EMPTY_DELIVERY`）并告警，人工轮询在仍无凭据时保持 `needs_manual_review`。存量已完成旧单（含 `delivery` + `warranty`，支持后台 `exclusive-activated` 标记）与存量 `delivered_pending_warranty` 旧单保持兼容。
  4. `direct_account`（其余 45 个 `product_type == "account"` SKU）：不要求买家填收件邮箱或保修表单，拿到非空凭据即直接进入 `completed`（异步现配成品号如 `gpt_pro_100` / `gpt_pro_100_x5` / `gpt_pro_200` / `gpt_pro_500` 先进入 `waiting_fulfillment` 轮询并支持 TG 机器人自动取号）。按 `delivery_format` 无损解析交付字段：`email_pass`（账密/辅助邮箱/2FA）、`invite_link`（Canva 一次性邀请链接）、`adobe_3field`（`账号邮箱 | 邮箱密码 | Adobe 登录密码`，2 段退化兼容，多余段保留 `附加信息`）、`api_relay`（Claude / Codex API 兑换/接口地址与密钥/CDK）、`voucher`（Vibi.Pro 兑换链接与激活码）。

### 2.2 渠道 (`channel`)
- `taobao`：淘宝订单（支持手动单笔发码、批量制码导出，以及阿奇索 Webhook 自动发码、退款作废/恢复与低水位补库）
- `16688`：16688 自营卡密单。买家持有效未使用的兑换码即可提货。16688 可用时，后台用卡密核对订单和商品，并检查付款、退款与投诉状态。OpenAPI 暂停时，已确认库存的有效兑换码通过本地一次性校验及 Canboso 价格、库存、余额检查后仍可下单。平台库存由 16688 自动发货。补货前会检查已使用、已分配或重复出现的待售码，发现冲突时暂停该商品补货并报告受影响的数量。
- `ldxp`：链动小铺订单（支持手动单笔发码与批量制码导出上货，走自主提货链路，不调用 16688 或阿奇索接口，且不会自动回退写入 SKU 的 16688 `goods_no`）

### 2.3 兑换码/订单生命周期状态 (`status`)
- `unused`：未使用，等待买家提交核销
- `validating`：枚举保留态（`backend/db.py` 已定义，当前运行期由 `claim_for_purchase()` 通过 CAS 从 `unused` 直接原子跃迁至 `purchasing`）
- `purchasing`：正在调用 Canboso 下单（`Idempotency-Key` 已落库，防双花）
- `waiting_fulfillment`：上游已受理（`paid` / `waiting_seller`），共享车位排队拉人中（3-7h，最晚 24h）、独享整组新机制直连进组排队中（前端显示「排队进组中」，3-7h，最晚 24h），或异步现配成品号（如 `gpt_pro_100` / `gpt_pro_100_x5` / `gpt_pro_200` / `gpt_pro_500`，其中 200/500 交付起 1 天质保仅保掉订阅、不保封号）等待配号交付
- `delivered_pending_warranty`：（历史与过渡兼容态）独享整组旧机制下已发商店套餐邮箱且未携带/未提交保修邮箱，待买家建家庭组邀请并回填保修信息
- `completed`：履约完成（共享车位上游状态变为 `completed`/`delivered`；独享整组新机制上游进组完成 `exclusive_fulfillment_completed`，或过渡期/旧单已完成保修登记含自动保修 `exclusive_auto_warranty_submitted`；成品号直发已返回非空交付凭据）
- `needs_manual_review`：触发异常需商家人工介入（价格熔断、余额不足、上游断货/报错、成品号空交付 `UPSTREAM_EMPTY_DELIVERY`、24h 超时等；对买家隐藏内部敏感原因）。其中尚未生成上游单号的 `LOW_BALANCE` 预检失败单，在 `PLAN2_LOW_BALANCE_AUTO_RECOVERY_ENABLED=true`（默认开启，后台每 60 秒轮询 + 买家刷新触发）且余额、价格与库存校验通过后，会自动退回 `unused`（待提货）并邮件通知商家，由买家凭原兑换码重新提交（不会自动重下单）；其它无上游单号的预检失败单也可手动通过 `reset-unused` 退回 `unused`。
- `revoked`：兑换码已作废（退款、投诉或商家手动作废）

### 2.4 保修状态 (`warranty.status`，仅独享整组 `ultra_exclusive_admin`)
- 新机制直连队列完成的独享整组单（`exclusive_fulfillment_completed`）无单独店铺凭据，`warranty` 返回 `null`（无需再手工登记保修）；以下状态适用于过渡期 `account` 回退自动保修单（`exclusive_auto_warranty_submitted`）与历史旧机制独享单：
- `pending`：等待买家提交家庭组组长邮箱（免截图）
- `submitted`：买家已提交保修信息，等待人工或后台重试向 Canboso 管理员报备（TG 未启用或自动发送失败兜底态）
- `registered_upstream`：已向 Canboso 管理员完成报备（Telegram 自动报备成功或商家在后台手工标记）

### 2.5 通知策略（硬性要求）
- 仅在需要商家人工介入时发送邮件通知（正常拉人完成、独享自动出货成功不发邮件打扰）：
  1. 共享车位或独享整组直连排队（`waiting_fulfillment`）**超过 24 小时**仍未完成（**严禁在 6 小时发送提醒邮件**）
  2. 独享整组保修登记（过渡期自动保修 `exclusive_auto_warranty_submitted` 或历史旧单手工提交）：未启用 TG 自动报备时发邮件通知人工转发；启用 TG 自动报备成功时发简洁结果通知，失败时立即发告警邮件兜底（附单号、买家邮箱、脱敏错误与转发模板）
  3. 异常报警：单笔价格超熔断上限、Canboso 余额低于阈值、上游断货/报错、订单进入 `needs_manual_review`

## 3. 通用约定

- 所有时间字段使用带时区的 ISO 8601 字符串，例如 `2026-11-23T06:00:00+08:00`。
- 错误统一返回 JSON：
  ```json
  {
    "error_code": "ERROR_CODE_HERE",
    "message": "面向当前调用方的中文说明"
  }
  ```
- 安全隔离：
  - 所有 `/api/v1/public/*` 接口严禁泄露 Canboso 余额、USD 成本、API Key、内部堆栈或未脱敏的敏感配置。
  - 所有 `/api/v1/admin/*` 接口必须校验请求头 `Authorization: Bearer <ADMIN_TOKEN>`，失败返回 `401`（`error_code: "UNAUTHORIZED"`）。

## 4. 买家公开接口 (`/api/v1/public/*`)

### 4.1 查询兑换码状态与进度
`GET /api/v1/public/codes/{code}`

- `200 OK` 返回 `PublicCodeResponse`：
```json
{
  "code": "U20S-8K3M-9P2Q",
  "sku_key": "ultra_shared_slot",
  "sku_title": "Google AI Ultra 20x 共享车位（1个月）",
  "product_type": "slot",
  "fulfillment_flow": "google_ultra_slot",
  "delivery_format": "slot_invite",
  "channel": "taobao",
  "status": "unused",
  "buyer_email_masked": null,
  "exclusive_invite_email": null,
  "delivery": null,
  "warranty": null,
  "fulfillment": {
    "eta_text": "一般 3-7 小时内发家庭组邀请，最晚 24 小时",
    "submitted_at": null,
    "completed_at": null,
    "last_polled_at": null,
    "elapsed_minutes": null
  },
  "buyer_notice": null,
  "support_hint": "如有疑问，请携带订单号与兑换码联系店铺客服处理。",
  "support_wechat": "",
  "created_at": "2026-11-23T06:00:00+08:00",
  "updated_at": "2026-11-23T06:00:00+08:00"
}
```
- `support_wechat` 由 `PLAN2_SUPPORT_WECHAT` 配置驱动（默认空串；字段名为历史兼容名称）；配置后，买家页提货提交报错以及 `needs_manual_review`（含 `buyer_notice`）会直接引导买家添加该客服 QQ 并提供一键复制，与内部运营 `promo.public_support_wechat` 隔离。
- 只读透传元数据：`PublicCodeResponse` 额外透传 `fulfillment_flow`（`google_ultra_slot | generic_slot | exclusive_admin | direct_account`）与 `delivery_format`（`slot_invite | store_email | email_pass | invite_link | adobe_3field | api_relay | voucher`），完全向后兼容原有全部字段；`fulfillment.eta_text` 优先取 SKU 元数据中的 `eta_text`（`google_ultra_slot` 与 `exclusive_admin` 保留读取后台动态 SLA 配置的覆盖行为）。
- `exclusive_invite_email`（`string | null`）：仅对 `ultra_exclusive_admin` 返回，读取配置项 `PLAN2_EXCLUSIVE_ADMIN_INVITE_EMAIL`（`Settings.exclusive_admin_invite_email`；`dry_run` 未显式配置时默认返回 `store-ultra@example.com`，`live` 未配置时返回 `null`）。当订单处于 `delivery_on_hold`（如 16688 历史争议挂起）或属于其他 SKU 时，一律返回 `null`。
- 提货查询和刷新响应使用 `Cache-Control: private, no-store`。直发订单收到上游发货信号后，交付信息尚在同步时显示 `processing`，转人工核对时显示 `manual_review`。此时 `delivery` 为空，买家无需重新提货。上游发货不代表买家交付已完成。
- `fulfillment` 脱敏进度扩展字段适用于 `exclusive_admin` 和上述直发订单。其余场景或 `delivery_on_hold` 时为 `null`。
  - `progress_stage`：`"submitted" | "dispatched" | "accepted" | "processing" | "completed" | "action_required" | "manual_review" | null`
  - `progress_label`：面向买家的脱敏中文阶段说明（严禁透出 Dot、Canboso、真实邮箱或上游单号）
  - `progress_hint`：可选买家可操作纠偏提示（例如付款资料未关闭或未收到家庭组邀请时给出明确引导）
  - `progress_updated_at`：最近一次派单、回信解析或上游状态查询的时间（ISO-8601）
- 独享整组（`ultra_exclusive_admin`）`delivery` 与 `warranty` 结构分两种形态兼容：
  - **新机制直连队列单（`slot` / `upgrade_account`）**：`waiting_fulfillment`（前端显示「排队进组中」）与完成后 `completed`（`exclusive_fulfillment_completed`）均不产生单独商店号密，`delivery` 与 `warranty` 均为 `null`（前端直接展示「已进组生效」）。
  - **历史旧单与过渡期 `account` 回退单**：保留原有 `delivery` 与 `warranty` 结构（下例使用占位邮箱 `store-ultra@example.com`）：
```json
{
  "delivery": {
    "account_text": "store-ultra@example.com",
    "credentials": [
      { "label": "商店套餐邮箱", "value": "store-ultra@example.com" }
    ],
    "raw_lines": ["store-ultra@example.com"],
    "delivered_at": "2026-11-23T06:05:12+08:00"
  },
  "warranty": {
    "status": "pending",
    "admin_email_masked": null,
    "submitted_at": null,
    "has_screenshot": false,
    "note": null
  }
}
```
- `404 Not Found`：`error_code = "CODE_NOT_FOUND"`

### 4.2 买家提交核销
`POST /api/v1/public/codes/{code}/redeem`

- 请求体（`google_ultra_slot`、`generic_slot` 与 `exclusive_admin`）：
```json
{
  "buyer_email": "alice@gmail.com",
  "preflight_confirmed": true
}
```
- 说明：
  - `buyer_email` 必填且需为合法邮箱；`buyer_email_confirm` 为选填兼容字段（`string | null`），不传或传空字符串时跳过二次邮箱比对，仅在显式传了非空值且与 `buyer_email` 不一致时返回 `422 EMAIL_MISMATCH`。
  - 对 `exclusive_admin`（`ultra_exclusive_admin`）：买家需先按 4 步完成关闭付款资料（不删卡）、创建家庭组、邀请店铺会员邮箱并勾选确认项（首条为「我已经建好家庭组了」），再提交自己的常用管理员 Gmail 作为 `buyer_email`；服务端强制校验 `buyer_email` 不得等于店铺邀请邮箱（`exclusive_invite_email`，忽略大小写），相同则返回 `400 WARRANTY_SAME_AS_STORE_EMAIL`。
  - `exclusive_admin` 下单默认直接传 `customer_email`（即使 Canboso `/products` 仍返回 `productType: "account"` 与空 `purchaseRequirements`），仅在实时商品显式声明 `upgrade_account` / `purchaseRequirements.customerAccounts` 时改传 `customer_accounts: [email]`；若上游 0 秒即时返回 `completed` 且带店铺凭据，自动用 `buyer_email` 写入保修并触发 Telegram 转发（`exclusive_auto_warranty_submitted`）；若 0 秒即时返回 `completed` 且无凭据则落 `needs_manual_review`（`UPSTREAM_EMPTY_DELIVERY`）。
- 请求体（`direct_account`）：
```json
{
  "preflight_confirmed": true
}
```
- `200 OK`：返回最新 `PublicCodeResponse`：
  - `google_ultra_slot` / `generic_slot`：进入 `waiting_fulfillment`；
  - `exclusive_admin`：新机制（`slot` / `upgrade_account`）受理后进入 `waiting_fulfillment`（前端显示「排队进组中」）；若直传下单 0 秒即时返回 `completed`/`delivered` 且携带店铺凭据，自动回退 `account` 链路登记保修并触发 TG 转发（`exclusive_auto_warranty_submitted`，无合法邮箱则落 `delivered_pending_warranty`）；若 0 秒即时返回 `completed`/`delivered` 且无凭据，禁止静默判完成，改落 `needs_manual_review`（`UPSTREAM_EMPTY_DELIVERY`）并告警；过渡期 `account` 拿到店铺凭据且 `buyer_email` 合法时自动登记保修并触发 TG 转发，直接落为 `completed`（`exclusive_auto_warranty_submitted`），无合法邮箱时兼容落为 `delivered_pending_warranty`；
  - `direct_account`：现货拿到交付凭据即直接 `completed`，异步配号进入 `waiting_fulfillment`；
  - 若触发熔断/余额不足/上游异常则进入 `needs_manual_review` 并返回友好 `buyer_notice`。
- 两类 16688 商品均凭兑换码提货，老客户端传入的 `channel_order_no` 为兼容字段。16688 渠道的 `slot` 类商品与 `ultra_exclusive_admin` 公开响应均仅返回掩码邮箱（`x***@domain`），历史争议码（`delivery_on_hold`）隐藏原履约信息且不返回 `exclusive_invite_email`。
- 常见错误码：
  - `400` `WARRANTY_SAME_AS_STORE_EMAIL`（`ultra_exclusive_admin` 传入的 `buyer_email` 与店铺邀请邮箱相同）
  - `404` `CODE_NOT_FOUND`
  - `409` `CODE_REVOKED` / `CODE_ALREADY_REDEEMED` / `ORDER_NOT_ELIGIBLE` / `CONCURRENT_IN_PROGRESS`
  - `422` `INVALID_EMAIL` / `EMAIL_MISMATCH` / `PREFLIGHT_REQUIRED`
  - `503` `EXCLUSIVE_INVITE_EMAIL_NOT_CONFIGURED`（`live` 模式下 `PLAN2_EXCLUSIVE_ADMIN_INVITE_EMAIL` 未配置时禁止锁码下单）

### 4.3 买家手动刷新上游进度
`POST /api/v1/public/codes/{code}/refresh`

- 仅对 `waiting_fulfillment`（含车位、`ultra_exclusive_admin` 新机制排队进组及异步成品号）实际触发一次限流后的 Canboso 订单查询（单码冷却 15 秒，冷却期内直接返回当前库内状态）。对 `ultra_exclusive_admin`，若上游完成且无单独凭据则转 `completed`（`exclusive_fulfillment_completed`）；若过渡期返回店铺凭据且已有合法 `buyer_email`，则自动登记保修与 TG 转发并转 `completed`（`exclusive_auto_warranty_submitted`），无邮箱旧单则兼容转 `delivered_pending_warranty`。
- `200 OK`：返回 `PublicCodeResponse`（可附加 `cooldown_seconds: int`）。

### 4.4 独享整组保修登记提交
`POST /api/v1/public/codes/{code}/warranty`

- 适用范围：主要用于兼容存量 `delivered_pending_warranty` 旧单、待报备旧单（`completed` 且 `warranty.status == "submitted"`）以及过渡期无 `buyer_email` 的旧式订单；新机制直连队列完成的独享整组单（`exclusive_fulfillment_completed`，无 `delivery`/`warranty`）无需再手工调用此接口。
- 同时兼容 `Content-Type: application/json` 与 `Content-Type: multipart/form-data`：
  - `admin_email`：必填，合法邮箱，支持 Gmail 及其他常见/自定义域名邮箱（提交后会同步写入 `codes.buyer_email` 与 `codes.buyer_email_masked`；展示字段直接返回完整邮箱，不做脱敏/模糊处理）
  - `admin_email_confirm`：选填（向后兼容）；不传或传空时跳过二次比对，仅在显式传了非空值且与 `admin_email` 不一致时返回 `422 EMAIL_MISMATCH`
  - `screenshot`：**可选**（免截图默认不传；向后兼容 multipart 传图：`image/jpeg`, `image/png`, `image/webp`，最大 5MB；若显式上传了空文件仍返回 `422 SCREENSHOT_EMPTY`）
  - `note`：选填，最多 300 字
- 防误填校验：若 `admin_email` 与交付给买家的商店套餐邮箱（`delivery.account_text`）或当前配置的店铺邀请邮箱（`exclusive_invite_email`）相同（忽略大小写与前后空白），返回 `400 WARRANTY_SAME_AS_STORE_EMAIL`。
- 允许在 `delivered_pending_warranty`（首次提交）或 `completed` 且 `warranty.status == "submitted"`（报备前修改重提）时提交；若已 `registered_upstream`，或属于新版直连已完成订单（`completed` 且 `delivery=null`、`warranty=null`），一律返回 `409 WARRANTY_LOCKED`。
- 自动报备与兜底：
  - 若后端已启用且配置就绪 Telegram 自动报备，系统会按固定越南语模板自动向 Canboso 管理员发送私聊报备；发送成功直接流转为 `warranty.status = "registered_upstream"` 并写入 `warranty_auto_forwarded` 审计；发送失败不会让买家接口报错，仍返回 `200 OK` 且保持 `warranty.status = "submitted"`，同时记录脱敏错误并发送邮件告警，订单保留在后台 `pending_warranty_ack` / `manual_attention` 队列待重试或人工处理。
  - 若未启用 TG 自动报备，返回 `200 OK`（`status = "completed"`, `warranty.status = "submitted"`），发送保修通知邮件。
- 字段与边界约束：`buyer_email_masked` 与 `warranty.admin_email_masked` 保留原字段名兼容前端，均直接返回完整邮箱不做脱敏；所有 `/api/v1/public/*` 响应仍严禁返回 `forward_template`、`upstream_order_code` 或任何 Telegram 内部状态字段（`warranty` 对外字段固定为 `status`, `admin_email_masked`, `submitted_at`, `has_screenshot`, `note`）。

## 5. 商家后台接口 (`/api/v1/admin/*`)

所有接口均需 Header：`Authorization: Bearer <ADMIN_TOKEN>`。

### 5.1 后台概览与上游状态
`GET /api/v1/admin/overview`

```json
{
  "execution_mode": "dry_run",
  "public_base_url": "https://redeem.example.com",
  "canboso": {
    "balance_usd": 17.30,
    "low_balance_threshold_usd": 80.0,
    "is_low_balance": true,
    "checked_at": "2026-11-23T06:00:00+08:00",
    "error": null,
    "today_purchases": {
      "order_count": 2,
      "gross_usd": 26.94,
      "cancelled_count": 1,
      "cancelled_gross_usd": 13.47
    }
  },
  "telegram_warranty": {
    "enabled": false,
    "ready": false,
    "target_configured": false
  },
  "telegram_bot_delivery": {
    "enabled": false,
    "ready": false,
    "target_configured": false
  },
  "skus": [
    {
      "sku_key": "ultra_shared_slot",
      "title": "Google AI Ultra 20x 共享车位（1个月）",
      "product_type": "slot",
      "canboso_product_id": "6ac26aaeec73a42d6430a837",
      "goods_no": null,
      "current_price_usd": 13.47,
      "max_cost_usd": 16.0,
      "available": null,
      "is_available": true,
      "price_exceeded": false,
      "unused_codes_taobao": 0,
      "unused_codes_16688": 0,
      "unused_codes_ldxp": 0,
      "in_stock_codes_taobao": 0,
      "dispatched_unused_codes_taobao": 0,
      "in_stock_codes_16688": 0,
      "dispatched_unused_codes_16688": 0,
      "in_stock_codes_ldxp": 0,
      "dispatched_unused_codes_ldxp": 0
    }
  ],
  "counts": {
    "total": 0,
    "unused": 0,
    "in_stock": 0,
    "dispatched_unused": 0,
    "waiting_fulfillment": 0,
    "delivered_pending_warranty": 0,
    "pending_warranty_ack": 0,
    "manual_attention": 0,
    "completed": 0,
    "needs_manual_review": 0,
    "revoked": 0,
    "overdue_24h": 0
  }
}
```
- 计数口径说明：
  - `manual_attention`：管理台「需人工处理」统一计数，包含异常停单（`needs_manual_review`）、独享待交保修（`delivered_pending_warranty`）与独享买家已交保修待报备（`pending_warranty_ack`，即 `status="completed"` 且 `warranty.status="submitted"`）。
  - `completed`：排除 `pending_warranty_ack`，仅统计共享车位已完成或独享已向官方报备（`warranty.status="registered_upstream"`）的订单，避免与 `manual_attention` 重复计数。
  - （注：独享整组新机制直连队列完成且 `warranty` 为空的 `completed` 订单，以及直发成品号 `completed` 订单，均计入 `completed`。）
  - `needs_manual_review` 与 `delivered_pending_warranty` 继续保留底层原始状态计数。
- 独享整组 3 档行情说明：
  - `skus` 中 `sku_key="ultra_exclusive_admin"` 项在保留全部顶层字段基础上额外返回：
    - `exclusive_tier_strategy`: 当前全局默认档位策略（`"vip_first"` / `"standard_only"` / `"standard_then_vip"` / `"vip_pro_first"`）
    - `exclusive_fulfillment_provider`: 当前独享默认履约通道（`"canboso"` | `"dot_email"`）
    - `exclusive_tiers`: 固定按 `standard`、`vip`、`vip_pro` 顺序返回 3 项数组，每项包含 `tier`、`product_id`、`product_name`、`current_price_usd`、`max_cost_usd`、`available`、`is_available`、`price_exceeded`。

### 5.2 强制刷新上游余额与 SKU 行情
`POST /api/v1/admin/upstream/refresh`
- 返回最新 `overview` 结构。

### 5.3 单笔快速发码（淘宝 / 链动小铺 / 16688 手动发货）
`POST /api/v1/admin/codes/issue`
- `channel` 允许：`taobao`、`16688`、`ldxp`；其它值返回 `422 INVALID_CHANNEL`。
- 可选参数 `exclusive_tier`：`"standard" | "vip" | "vip_pro" | null`（默认 `null`，表示跟随全局策略自动路由）；仅 `sku_key="ultra_exclusive_admin"` 允许指定锁定档位，非法档位返回 `422 INVALID_EXCLUSIVE_TIER`，非独享 SKU 指定返回 `422 EXCLUSIVE_TIER_NOT_SUPPORTED`。锁定后核销/预检阶段严格仅走该档位，不自动升降档。
- 请求：
```json
{
  "sku_key": "ultra_shared_slot",
  "channel": "taobao",
  "external_order_id": "TB202611230001",
  "remark": "旺旺ID可选",
  "exclusive_tier": null
}
```
- `201 Created` 响应：
```json
{
  "code": "U20S-8K3M-9P2Q",
  "redeem_url": "https://redeem.example.com/r/U20S-8K3M-9P2Q",
  "wangwang_message": "感谢下单 Google Ultra x20 共享车位！\n点链接自助填 Gmail 提货（不用在旺旺发邮箱）：https://redeem.example.com/r/U20S-8K3M-9P2Q\n兑换码：U20S-8K3M-9P2Q\n\n【先看这里】\n淘宝显示已发货，就是兑换码和提货链接已经发给你了，直接点上面的链接去填 Gmail 就行。\n\n【填邮箱前先查这 3 件事（都要满足）】\n1. 先关掉 Google 付款资料：https://payments.google.com/gp/w/home/settings\n2. 先退出原来的 Google 家庭组：https://g.co/yourfamily\n3. 这个 Gmail 最近 12 个月里没加过、没退过、也没被重拉过任何 Google 家庭组（Google 规定每 12 个月只能换 1 次家庭组，哪怕只进出过 1 次也会被限制加不进新组）。\n\n【提交后等多久】\n提交 Gmail 后就会马上给你占好名额并开始排队，一般 3-7 小时内发家庭组邀请，最晚 24 小时，没超过 24 小时不用催；随时点提货链接都能看进度，收到 Google 邮件点“接受邀请”就开通了。\n\n【质保和退换说明】\n1. 质保 30 天会员，不保你的 Google 账号本身；自己违规使用或反代导致封号没法保修。\n2. 本款是 0 积分/点数车位，请不要使用积分或点数，用了会被系统自动踢出家庭组且不退款。\n3. 提交邮箱后就占用了名额，如果不是商品本身问题（比如 12 个月内换过组加不进、没退旧家庭组、没关付款资料、填错邮箱等），不支持全额退款；可以补 49.9 元手续费换新 Gmail 重新拉人，或扣除 49.9 元名额成本后退还余款。",
  "item": { "...AdminCodeSummary..." }
}
```

### 5.4 批量制码（16688 卡密导入 / 链动小铺导出上货 / 淘宝阿奇索码池）
`POST /api/v1/admin/codes/batch`
- `channel` 允许：`taobao`、`16688`、`ldxp`；其它值返回 `422 INVALID_CHANNEL`。
- 可选参数 `exclusive_tier`：`"standard" | "vip" | "vip_pro" | null`（默认 `null`，跟随全局策略）；仅 `sku_key="ultra_exclusive_admin"` 支持指定，非法档位返回 `422 INVALID_EXCLUSIVE_TIER`，非独享 SKU 指定返回 `422 EXCLUSIVE_TIER_NOT_SUPPORTED`。指定后将同时写入批次记录 `batches.exclusive_tier` 及该批次全部兑换码 `codes.exclusive_tier`。
- 请求：
```json
{
  "sku_key": "ultra_shared_slot",
  "channel": "16688",
  "count": 20,
  "goods_no": "G12345678",
  "batch_label": "16688首批20张",
  "exclusive_tier": null
}
```
- `count` 范围 `1..500`。
- `201 Created` 响应：
```json
{
  "batch_id": "B20261123060501",
  "sku_key": "ultra_shared_slot",
  "channel": "16688",
  "goods_no": "G12345678",
  "exclusive_tier": null,
  "count": 20,
  "import_confirmed": true,
  "channel_push_skipped": false,
  "codes": [],
  "export_lines_code_only": "",
  "export_lines_with_url": "",
  "export_lines_16688_multiline": ""
}
```
- 16688 正式环境先记入本地账本，再上传给平台。确认全量入库后返回批次号和数量。淘宝与链动小铺（`ldxp`）批量制码不调用 16688 接口，仍返回 `codes`、`export_lines_code_only` 与 `export_lines_with_url`，且不会自动回退写入 SKU 的 16688 `goods_no`。
- 当 16688 OpenAPI 暂停时，管理员可显式传 `"skip_channel_push": true` 生成待浏览器导入的 16688 批次（返回 `export_lines_16688_multiline`，且在确认前保持 `issued_16688_import_uncertain` 防止未入架先兑换）；在 16688 后台核对导入完成后，调用 `POST /api/v1/admin/channel16688/batches/{batch_id}/confirm-import` 正式确认该批次。
- 智能收卡在 16688 侧作废多余未售卡密后，调用 `POST /api/v1/admin/channel16688/reclaim-codes` 同步作废对应 16688 码；服务端强制校验仅作废 `channel='16688'`、`status='unused'`、未绑定外部订单且未发生上游扣款的指定 `goods_no` 码。
- 16688 渠道导入失败时返回结构化错误：
  - `CHANNEL_16688_REJECTED`（`422` 或 `502`）：16688 明确拒绝，未发出的临时批次会清理。
  - `CHANNEL_16688_TIMEOUT`（`504`）或 `CHANNEL_16688_ERROR`（`502`）：请求结果不明确（超时或 5xx/断流），为防止 16688 实际已导入导致买家找不到码，本地会以「待核对库存」备注保留该批次兑换码并提示商家核对。

### 5.5 订单与兑换码列表
`GET /api/v1/admin/codes?status=&channel=&sku_key=&q=&page=1&page_size=20`
- 状态筛选 `status` 支持底层原始状态，以及管理台聚合/虚拟筛选值：
  - 省略或传空字符串（管理台「全部」标签）：自动排除 `in_stock`（在库存未发出的兑换码不显示在「全部」中），按使用时间倒序排列。
  - `in_stock` / `dispatched_unused`：拆分未提货码池与已发出待提货订单。
  - `manual_attention`：统一返回需人工处理订单（`needs_manual_review` + `delivered_pending_warranty` + `pending_warranty_ack`），每行保留原始 `status` 与 `warranty_status` 以便前台徽章区分具体子状态，且 `/retry` 仍严格只允许原始 `needs_manual_review`。
  - `pending_warranty_ack`：仅返回独享买家已交保修、待商家向上游报备订单。
  - `completed`：排除 `pending_warranty_ack`（待商家报备订单在完成 `/warranty-ack` 后才进入「已完成」）。
- 排序规则：
  - `status=in_stock`：按兑换码生成时间 `created_at DESC` 排序。
  - 其余全部筛选（含「全部」空 `status`、`dispatched_unused`、`waiting_fulfillment`、`completed`、`manual_attention`、`revoked` 等）：按使用时间从近到远排序（已提货的记录优先并按 `submitted_at DESC`，不受后台轮询刷新 `updated_at` 干扰；尚未提货的记录排在后面按 `updated_at DESC, created_at DESC` 兜底）。
- 搜索参数 `q` 模糊匹配：`code`、`external_order_id`、`buyer_email`、`upstream_order_code`、`remark`、`warranty_json`、`delivery_json`（确保新旧独享单均可通过买家主邮箱或商店套餐邮箱 `store_email` 搜索命中）。
- `200 OK`：
```json
{
  "items": [
    {
      "code": "U20S-8K3M-9P2Q",
      "sku_key": "ultra_shared_slot",
      "sku_title": "Google AI Ultra 20x 共享车位（1个月）",
      "product_type": "slot",
      "channel": "taobao",
      "goods_no": null,
      "exclusive_tier": null,
      "selected_tier": null,
      "external_order_id": "TB202611230001",
      "remark": "",
      "status": "waiting_fulfillment",
      "buyer_email": "alice@gmail.com",
      "buyer_email_masked": "alice@gmail.com",
      "store_email": null,
      "upstream_order_code": "ORD-12345",
      "upstream_status": "paid",
      "cost_usd": 13.47,
      "warranty_status": null,
      "last_error_code": null,
      "last_error_message": null,
      "is_overdue_24h": false,
      "elapsed_minutes": 45,
      "can_manual_deliver": false,
      "submitted_at": "2026-11-23T06:10:00+08:00",
      "completed_at": null,
      "created_at": "2026-11-23T06:00:00+08:00",
      "updated_at": "2026-11-23T06:45:00+08:00"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20
}
```
- 独享单适配说明：
  - `buyer_email` 优先取 `codes.buyer_email`，历史单兜底取 `warranty.admin_email`；`buyer_email_masked` 优先返回完整邮箱（不做脱敏），历史单无明文时再兜底旧字段。
  - `store_email` 从 `delivery_json.account_text` 提取：历史旧单及过渡期 `account` 独享单出货后展示商店套餐邮箱；新机制直连队列独享单（无单独商店号密）、共享车位或未出货订单为 `null`（管理端订单抽屉对新机制已完成独享单显示「已按直连队列进组（无单独号密）」）。
  - `exclusive_tier` 为发码时锁定的独享档位（`"standard" | "vip" | "vip_pro" | null`）；`selected_tier` 为提货/重试路由后写入 `request_payload_json` 的实际采购档位（`"standard" | "vip" | "vip_pro" | null`）。
  - 订单详情中的 `can_override_tier_before_purchase` 表示在首次采购前能否通过 `tier_override` 改档。已尝试采购的原单幂等重试沿用原请求档位；允许重下新单时，可单独指定本次档位，不改写发码锁定。

### 5.6 兑换码详情（含完整事件流、交付凭据与保修信息）
`GET /api/v1/admin/codes/{code}`
- 在 `AdminCodeSummary` 字段基础上增加：
  - `redeem_url`: string
  - `batch_id`: string | null
  - `buyer_email`: string | null（沿用 `AdminCodeSummary` 的兜底解析逻辑，兼容历史独享单；日志严禁打印明文）
  - `idempotency_key`: string | null
  - `delivery`: 同公开结构或 null
  - `warranty`: `{ "status", "admin_email", "submitted_at", "registered_at", "note", "has_screenshot", "screenshot_url", "forward_template", "auto_forwarded", "tg_forward_status", "tg_message_id", "tg_sent_at", "tg_error" }` 或 null（只要含 `admin_email`，后端每次返回时都会动态按最新越南语模板生成 `forward_template`，兼容历史订单无需改库；旧数据自动补齐 TG 字段默认值且不返回 `screenshot_path`）
  - `audit_events`: `[{ "event_id", "from_status", "to_status", "reason", "created_at" }]`

### 5.7 获取保修确认截图（需鉴权）
`GET /api/v1/admin/codes/{code}/warranty-screenshot`
- 返回图片二进制流与对应 `Content-Type`（前端带 Bearer Token 拉取 Blob 展示，不公开暴露静态 URL）。

### 5.8 后台操作动作
- `POST /api/v1/admin/codes/{code}/poll`：立即查一次 Canboso 订单状态。上游终止的订单转待人工，保留订单号和采购记录，退款以钱包入账为准。若非独享 `account` 直发单在 Canboso 已标记 `completed`/`delivered` 但订单接口未返回凭据，且已开启并就绪 `telegram_bot_delivery`，后台定时轮询在 10 分钟宽限窗口内按 180 秒冷却最多自动尝试 3 次从上游 Telegram Bot 取号（未命中期间保持 `waiting_fulfillment` 与 `TG_BOT_DELIVERY_PENDING`，超出次数或宽限期后转 `needs_manual_review` 并告警）；管理员手动调用 `/poll` 会绕过冷却立即取号（命中写 `admin_poll_completed_via_tg`，后台轮询命中写 `direct_account_delivered_via_tg`；买家公开 `/refresh` 不触发 TG 浏览器取号）。
- `POST /api/v1/admin/codes/{code}/manual-delivery`：管理员人工补录直发成品号/凭据类商品交付内容并标记完成（仅当 `can_manual_deliver=true`，即非独享 `account`、已存在 `upstream_order_code`、状态为 `needs_manual_review` 或 `waiting_fulfillment` 且上游未取消时允许）。请求体 `{ "delivery_text": "...", "note": "" }`（`delivery_text` 1–4000 字符，自动清洗 Telegram `copy` 按钮前缀并复用标准凭据解析；`note` 最长 200 字符，在截断前执行凭据敏感片段检测，命中时自动剔除不落审计）。成功返回最新 `AdminCodeDetail`（状态流转至 `completed`，审计原因 `admin_manual_delivery` 或 `admin_manual_delivery:<note>`）。错误码：`404 CODE_NOT_FOUND`、`409 MANUAL_DELIVERY_NOT_APPLICABLE`、`409 NO_UPSTREAM_ORDER`、`409 MANUAL_DELIVERY_NOT_ALLOWED`、`422 MANUAL_DELIVERY_EMPTY`。
- `POST /api/v1/admin/codes/{code}/revoke`：请求 `{ "reason": "买家退款", "force": false }`，作废兑换码并返回最新 `AdminCodeDetail`。已完成的单返回 `409 CANNOT_REVOKE_COMPLETED`；若已存在活跃（未取消）上游单且 `force=false`，默认返回 `409 UPSTREAM_ORDER_ACTIVE` 防误废，核实上游退款或确认需本地强制作废时传 `"force": true`。
- `POST /api/v1/admin/codes/{code}/reset-unused`：请求 `{ "note": "" }`（`note` 最长 200 字符），仅允许将尚未生成上游单号的预检失败单（如余额不足、缺货、超限价）退回 `unused` 状态，返回最新 `AdminCodeDetail`。错误码：`404 CODE_NOT_FOUND`、`409 CONCURRENT_IN_PROGRESS`、`409 UPSTREAM_ORDER_EXISTS`、`409 RESET_NOT_AVAILABLE`。
- `POST /api/v1/admin/codes/{code}/retry`：对 `needs_manual_review` 订单执行重放或重下，返回最新 `AdminCodeDetail`。请求字段：`override_price_limit`（默认 `false`）、`note`、`merchant_verified_order_no`（最长 100）、`merchant_verified_recipient_email`（最长 254，已废弃仅保留兼容，不再强制校验）、`force_new_order`（默认 `false`，已有上游单须确认取消或退款后才能重下，活跃订单返回 `409 UPSTREAM_ORDER_ACTIVE`。无上游单号但扣款结果未确认时返回 `409 RETRY_NOT_AVAILABLE`）、`new_buyer_email`（在 `force_new_order=true` 时支持对 `slot` 类 SKU 与 `ultra_exclusive_admin` 更换买家/管理员邮箱，格式非法返回 `422 INVALID_EMAIL`；对 `ultra_exclusive_admin` 若新邮箱或目标邮箱等于店铺邀请邮箱 `exclusive_invite_email`，返回 `400 WARRANTY_SAME_AS_STORE_EMAIL`）。对 `ultra_exclusive_admin` 执行 `force_new_order=true` 或确认无历史下单尝试的纯预检失败单重试时，默认传 `customer_email`（仅当实时商品声明 `upgrade_account` / `purchaseRequirements.customerAccounts` 时改传 `customer_accounts: [email]`）且要求邮箱合法；对已发出过下单请求且尚无上游单号的订单默认原样复用已落库载荷与 `Idempotency-Key`；若上游成单但返回空凭据，返回 `503 UPSTREAM_EMPTY_DELIVERY` 并保留核对信息。
- `POST /api/v1/admin/codes/{code}/upstream-refund`：请求 `{ "upstream_refund_usd": 13.47, "note": "" }`（`upstream_refund_usd >= 0`，`note` 最长 300 字符），为已有关联上游采购单号的记录登记上游实退金额（USD）以核算净损耗，返回最新 `AdminCodeDetail`。错误码：`404 CODE_NOT_FOUND`、`409 NO_UPSTREAM_ORDER`。
- `POST /api/v1/admin/codes/{code}/warranty-ack`：请求 `{ "note": "已发Canboso管理员" }`，将独享保修状态标记为 `registered_upstream`，返回最新 `AdminCodeDetail`。
- `POST /api/v1/admin/codes/{code}/exclusive-activated`：请求 `{ "activated": true, "note": "" }`（`note` 最长 200 字符），适用于含 `warranty.admin_email` 的独享整组（`ultra_exclusive_admin`）历史旧单与过渡期自动保修单，维护 `fulfillment.exclusive_activated_at` 进组生效标记，返回最新 `AdminCodeDetail`（新机制直连队列完成的独享单已直接视为生效，无需调用此接口）。错误码：`404 CODE_NOT_FOUND`、`409 WARRANTY_NOT_APPLICABLE`、`409 WARRANTY_NOT_ALLOWED`。
- `POST /api/v1/admin/codes/{code}/warranty-forward`：管理员手动触发 / 重试 Telegram 私聊保修报备（带单号锁幂等防重发）。成功返回 `200 AdminCodeDetail`（状态流转为 `registered_upstream`）；未配置/未就绪返回 `503 TG_NOT_CONFIGURED`，发送失败返回 `503 TG_FORWARD_FAILED`（返回脱敏错误并记录 `warranty_tg_forward_failed` 审计），已报备返回 `409 WARRANTY_LOCKED`。

### 5.9 风控配置与邮件测试
- `PATCH /api/v1/admin/settings/skus/{sku_key}`：请求 `{ "max_cost_usd": 16.0, "goods_no": "G12345678" }`，返回更新后的 SKU 对象。
- `POST /api/v1/admin/notifications/test-email`：发送一封测试邮件到商家邮箱，返回 `{ "ok": true, "message": "..." }`。

### 5.10 采购对账记录导出（零卡密明文）
- `GET /api/v1/admin/reconciliation-export`：导出所有已生成 `upstream_order_code` 的采购单（不含账号密码等敏感交付明文），用于导入根目录账本核对。
- 查询参数：
  - `start_date` / `end_date`（可选）：`YYYY-MM-DD`，按 `submitted_at`（空则退回 `created_at`）日期闭区间筛选；非法格式返回 `400 INVALID_DATE`。
  - `channel`（可选）：支持 `taobao`（兼容 `qianniu`/`千牛`/`淘宝`）、`16688`（兼容 `16688_store`/`16688自营`/`16688卖货`）或 `ldxp`（兼容 `liandong`/`wzyp`/`链动小铺`/`链动`）。
  - `format`（默认 `json`）：`json` 或 `csv`；其它值返回 `400 INVALID_FORMAT`。
  - `exclude_inactive`（默认 `false`）：为 `true` 时排除 `status == "revoked"` 及 `upstream_status` 为 `cancelled`/`canceled`/`refunded` 的记录。
- 响应格式：
  - `format=json`：返回 `{ "source": "tg_fatbunny", "count": N, "items": [...] }`，每条含 `code`、`sku_key`、`sku_title`、`product_type`、`channel`、`external_order_id`、`agiso_tid`、`agiso_oid`、`goods_no`、`upstream_order_code`、`upstream_status`、`status`、`cost_usd`、`upstream_refund_usd`（如有）、`quantity`、`source`、`seller` 及时间戳字段。
  - `format=csv`：返回带 UTF-8 BOM 与 Excel 公式注入防护的 CSV，固定 14 列：`采购单号, 来源, 商品名称, 商家名称, 数量, 原币币种, 原币金额, 付款时间, 状态, 关联渠道, 关联销售单号, 关联子单号, 兑换码, SKU`。

## 6. 阿奇索（Agiso）自动发货接口

### 6.1 消息推送回调（免管理员 Token，使用阿奇索 MD5 签名校验）
`POST /api/v1/webhooks/agiso?fromPlatform=TbAlds&timestamp=1700000000&aopic=2&sign=<md5>`
- 请求体：`application/x-www-form-urlencoded`，包含 `json=<JSON字符串>`（兼容按表单解析时的 `+` 空格解码，也可从 Query 兜底读取）。
- 验签规则：
  - 时间戳校验：`PLAN2_AGISO_TIMESTAMP_TOLERANCE_SECONDS > 0` 时要求 `|now - timestamp| <= tolerance`（默认 600 秒）。
  - 签名算法：`md5(app_secret + "json" + raw_json + "timestamp" + timestamp + app_secret).lower()`，使用常量时间比对。
- 文本响应（`text/plain`）：
  - `200 OK`，响应体为空串 `""`：验签成功且事件处理完成（或幂等/安全忽略）。
  - `400 Bad Request`：`"参数错误"` 或 `"缺少订单号"`（`aopic` / `json` 非法或简化推送缺 `Tid`）。
  - `403 Forbidden`：`"时间戳无效"` 或 `"验签失败"`。
  - `503 Service Unavailable`：`"服务未配置"`（未配 `PLAN2_AGISO_APP_SECRET`）、`"未配置AccessToken"`、`"订单查询失败"` 或瞬态核心发货失败（触发阿奇索重试）。
- 事件行为：
  - `fromPlatform=Open`：开放平台「模拟推送」验签探测，直接落审计事件 `simulated_verified` 并返回 `200 ""`，不生成兑换码。
  - `aopic=2`（付款推送含明细）/ `aopic=2097152`（简化付款推送，自动调用 `TradeInfo` 反查）：仅处理 `Status=WAIT_SELLER_SEND_GOODS`；严格按已启用 SKU 映射匹配（优先级 `outer_sku_id > sku_id > num_iid+sku_props_contains > outer_iid > sku_props_contains > num_iid`，未命中商品安全忽略，单子单数量超过 50 暂停并告警）。按 `delivery_key = "{tid}:{oid}:{seq}"` 原子幂等签发兑换码，合并同单所有命中子单执行 `CreateOrderResult` -> `LogisticsDummySend` -> 可选 `SendTbAppCard` / `WwMsg/Send`。若订单已存在原生卡密库绑定记录或外部绑定码，自动跳过重复发码（`already_bound_external`）。自动发货成功**不发邮件**，失败或部分失败才告警。
  - `aopic=256`（申请退款）/ `aopic=65536`（退款成功）：按主单 `Tid` 与子单 `Oid` 匹配。只有 `Oid` 时按已有绑定定位主单，若通知先到，后续制码或绑码按相同子单号重新核对。系统先记录退款，再处理关联码和告警。未结申请或成功退款会拦截关联制码、发货任务领取、首次采购、重试和改派，即使已关闭自动作废也会拦截。开启自动作废时，未使用的码自动作废，其他情况发送人工核对告警。
  - `aopic=32768`（撤销退款/退款关闭）：仅当开启 `PLAN2_AGISO_AUTO_RESTORE_ON_REFUND_CLOSE`、该子单无其他未结退款且未发生 `aopic=65536` 退款成功、兑换码从未提交提货/无上游单号、且最近一次作废确由同订单/同退款单 `aopic=256` 自动触发（`last_error_code=REFUNDED`）时，安全恢复为 `unused` 并按已完成的发货步骤恢复状态。后续付款通知只补未完成的步骤。人工作废或异常情况保留作废并告警。已关闭的同一 `RefundId` 不受迟到申请影响，后续退款成功仍生效。
  - `aopic=2048`（阿奇索卡密池自动发货成功）：`PLAN2_CODE_RE` 由当前注册 SKU 的 `code_prefix`（含 `U20F`/`CNVA`/`GPTB`/`ADBA`/`ADBS`/`CL10`/`CL50`/`CL1H`/`CL2H`/`EL13`/`EL30`/`EL1M`）与历史兼容前缀动态编译生成，从已发卡密中提取兑换码并绑定 `external_order_id` 及 `native:{tid}:{oid}:{code}` 发货记录；自动发货指引文案严格按各 SKU 的 `agiso_guide_key` 独立分流（含 `ultra_exclusive_slot` 专用模板 `google_ultra_antigravity_slot`，防止 `generic_slot` 或新直发品类混入 Google 家庭组/ChatGPT/Gmail 串台词，ElevenLabs 文案明确标注通过 Vibi.Pro 兑换激活，且所有买家可见模板严禁出现“上游”“$5”或供应商名称）。发现跨单冲突时发送告警邮件；若同子单此前乱序收到未匹配的退款推送（且尚未撤销），绑定后自动重放退款核对；开启 `PLAN2_AGISO_RESTOCK_ENABLED` 时，响应 `200 ""` 后在后台触发对应 SKU 的低水位补卡检查。
  - 独享整组默认发货引导模板（`agiso_guide_key="ultra_exclusive"`，`backend/agiso.py` 中的 `EXCLUSIVE_DELIVERY_GUIDE`）已同步更新为 4 步前置建组与邀请店铺邮箱流程（关闭付款资料不删卡 -> 建家庭组 -> 提货页复制店铺邮箱发邀请 -> 回提货页提交管理员 Gmail 排队，质保自成功开通日起算 30 天），`link_label` 更新为「`点链接查店铺邮箱并填管理员 Gmail 提货：`」。

### 6.2 阿奇索集成状态（管理员鉴权）
`GET /api/v1/admin/agiso/status`
- 严禁返回 `app_secret` 或 `access_token` 明文，仅返回布尔配置状态与统计。
- `200 OK`：
```json
{
  "configured": true,
  "webhook_ready": true,
  "api_ready": true,
  "app_id": "2026000000000000000",
  "has_app_secret": true,
  "has_access_token": true,
  "webhook_url": "https://redeem.example.com/api/v1/webhooks/agiso",
  "api_base_url": "https://gw-api.agiso.com",
  "execution_mode": "live",
  "auto_create_result": true,
  "auto_dummy_send": true,
  "auto_send_tb_card": true,
  "auto_send_ww_msg": false,
  "auto_revoke_on_refund": true,
  "auto_restore_on_refund_close": true,
  "poll_enabled": false,
  "poll_interval_seconds": 120,
  "restock_enabled": false,
  "restock_interval_seconds": 900,
  "restock_rules_count": 0,
  "sku_mappings_count": 1,
  "deliveries_summary": {
    "issued": 0,
    "delivering": 0,
    "delivered": 0,
    "partial": 0,
    "failed": 0,
    "revoked": 0,
    "total": 0
  },
  "events_total": 0
}
```

### 6.3 淘宝 SKU 映射规则管理（管理员鉴权）
- `GET /api/v1/admin/agiso/sku-mappings`
  - 返回 `{ "items": [ ...数据库规则... ], "env_rules": [ ...环境变量只读规则... ] }`。
- `POST /api/v1/admin/agiso/sku-mappings`（`201 Created`）
  - 请求：
```json
{
  "sku_key": "ultra_shared_slot",
  "num_iid": "1100000000000",
  "sku_id": "5000000000000",
  "outer_iid": "",
  "outer_sku_id": "",
  "sku_props_contains": "",
  "enabled": true,
  "note": "Ultra 20x 共享车位"
}
```
  - 规则：至少填写 `num_iid` / `sku_id` / `outer_iid` / `outer_sku_id` / `sku_props_contains` 之一，否则返回 `422 MATCHER_REQUIRED`；未知 `sku_key` 返回 `422 UNKNOWN_SKU`。
- `DELETE /api/v1/admin/agiso/sku-mappings/{mapping_id}`
  - 删除成功返回 `{ "ok": true, "mapping_id": 1 }`，不存在返回 `404 MAPPING_NOT_FOUND`。

### 6.4 阿奇索事件与发货跟踪日志（管理员鉴权）
`GET /api/v1/admin/agiso/events?tid=&aopic=&status=&page=1&page_size=20`
- `200 OK`：
```json
{
  "items": [
    {
      "event_id": 1,
      "event_key": null,
      "source": "webhook",
      "from_platform": "TbAlds",
      "aopic": 2,
      "tid": "TB202611250001",
      "oid": "",
      "status": "delivered",
      "detail": "自动发货完成（1 份）",
      "payload_summary": "Tid=TB202611250001 Status=WAIT_SELLER_SEND_GOODS Orders=1",
      "created_at": "2026-11-25T02:00:00+08:00"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20
}
```
- 当传入 `tid` 时，响应额外附带 `"deliveries": [...]` 明细列表。

### 6.5 单笔补发 / 重试（管理员鉴权）
`POST /api/v1/admin/agiso/orders/{tid}/retry`
- 请求体（可选）：`{ "fetch_from_agiso": true }`
- 行为：若本地已有 `agiso_deliveries` 记录，仅补执行未完成的步骤（不重复调用已成功的 `CreateOrderResult` / `LogisticsDummySend`）；若本地无记录且 `fetch_from_agiso=true`，先调 `TradeInfo` 拉单后走自动发货；若 `fetch_from_agiso=false` 且无记录返回 `404 ORDER_NOT_FOUND`；上游错误返回 `503 AGISO_ERROR`。

### 6.6 手动拉单补漏（管理员鉴权）
`POST /api/v1/admin/agiso/sync-orders`
- 请求体（可选）：
```json
{
  "lookback_minutes": 60,
  "page_size": 50,
  "max_pages": 5
}
```
- 按北京时间（UTC+8）分页调用 `TradesBuyerPay` 并对 `WAIT_SELLER_SEND_GOODS` 订单执行幂等自动发货。
- `200 OK`：`{ "modify_time_start", "fetched", "fulfilled", "skipped", "failed", "items" }`；上游失败返回 `503 AGISO_ERROR`。

### 6.7 拉取淘宝商品 SKU 列表（管理员鉴权）
`GET /api/v1/admin/agiso/remote-skus?num_iids=1100000000000,1100000000001`
- `num_iids` 逗号分隔，必填且最多 40 个（否则 `422 NUM_IIDS_REQUIRED` / `422 TOO_MANY_NUM_IIDS`）。
- 调用阿奇索 `Item/SkusGet`，返回 `{ "items": [...] }`；上游失败返回 `503 AGISO_ERROR`。

### 6.8 批量制码并推送到阿奇索卡密库（管理员鉴权）
`POST /api/v1/admin/agiso/push-cards`（`201 Created`）
- 请求：
```json
{
  "sku_key": "ultra_shared_slot",
  "cpc_id": 12345,
  "count": 20,
  "batch_label": "阿奇索首批20张",
  "is_use_first": false,
  "allow_replace": false
}
```
- `count` 范围 `1..500`。批量签发兑换码并调用 `CardPwd/Add`（每行 `提货链接,兑换码`）。
- 若阿奇索返回确定性业务拒绝（HTTP 200 且 `IsSuccess=false` 且非瞬态，或 `AddSuccessCount + Replace*SuccessCount == 0` 且存在失败计数），自动作废本次新建的 `unused` 码防止孤儿库存；若部分入库失败（既有成功也有失败），保留本次码不自动回滚并发送告警邮件提示人工核对；网络/瞬态异常则保留以便核对。
- `201 Created`：`{ "batch_id", "sku_key", "cpc_id", "count", "codes", "partial_failure", "add_success_count", "add_fail_count", "replace_fail_count", "agiso_result" }`；校验错误 `422`，上游失败 `503 AGISO_ERROR`。

### 6.9 查询阿奇索卡密库实时库存（管理员鉴权）
`GET /api/v1/admin/agiso/stock?sku_keys=ultra_shared_slot,ultra_exclusive_admin`
- 读取 `PLAN2_AGISO_RESTOCK_RULES_JSON` 规则并调用阿奇索 `CardPwdCategory/GetStorage`，返回每个卡种的 `current_qty`、`storage_found`、`needs_restock`、`planned_push` 及本地淘宝未用码数 `local_unused_taobao`。
- `sku_keys` 可选，逗号分隔；上游失败返回 `503 AGISO_ERROR`。

### 6.10 手动检查并触发低水位自动补卡（管理员鉴权）
`POST /api/v1/admin/agiso/restock`
- 请求体（可选）：
```json
{
  "dry_check": false,
  "sku_keys": ["ultra_shared_slot"]
}
```
- 按 `PLAN2_AGISO_RESTOCK_RULES_JSON` 中已启用的规则查询实时库存；当 `current_qty <= min_stock` 时计算 `needed = min(target_stock - current_qty, max_push)`：
  - `dry_check=true`：只返回预演结果（`action="would_restock"` / `"sufficient"` / `"missing_cpc"`），不制码不推卡。
  - `dry_check=false`：加锁防并发，自动批量签发并调用 `CardPwd/Add` 入库，失败或卡种缺失时记录事件并发送商家告警邮件。
- `200 OK`：`{ "trigger": "manual", "dry_check", "checked", "restocked", "total_pushed", "errors", "items" }`；上游失败返回 `503 AGISO_ERROR`。

### 6.11 查询 16688 卡密库实时库存（管理员鉴权）
`GET /api/v1/admin/channel16688/stock?sku_keys=ultra_shared_slot,ultra_exclusive_admin`
- 读取 `PLAN2_CHANNEL16688_RESTOCK_RULES_JSON` 规则并调用 16688 `openApi/stockSecret/list`（`status=0`），返回每个商品的 `goods_no`、`current_qty`、`locked_qty`、`sold_qty`、`stock_found`、`needs_restock`、`planned_push` 及本地 16688 码统计（`local_unused_16688`、`local_in_stock_16688`、`local_dispatched_unused_16688`）。
- `sku_keys` 可选，逗号分隔；超时返回 `504 CHANNEL_16688_TIMEOUT`，上游失败返回 `503 CHANNEL_16688_ERROR`。

### 6.12 手动检查并触发 16688 低水位自动补卡（管理员鉴权）
`POST /api/v1/admin/channel16688/restock`
- 请求体（可选）：
```json
{
  "dry_check": false,
  "sku_keys": ["ultra_shared_slot", "ultra_exclusive_admin"],
  "sync_sold": true
}
```
- 按 `PLAN2_CHANNEL16688_RESTOCK_RULES_JSON` 中已启用的规则巡检 16688 卡密库存：
  - `sync_sold=true` 且 `dry_check=false` 时，先同步 16688 已售卡密（`stockSecret/list` `status=1` -> 出参 `status=2`）的 `trade_no` 并回绑到本地 `codes.external_order_id`，以便准确区分 `in_stock` 与 `dispatched_unused`。
  - 当 `current_qty <= min_stock` 时计算 `needed = min(target_stock - current_qty, max_push)`：
    - `dry_check=true`：仅返回预演结果（`action="would_restock"` / `"sufficient"` / `"missing_goods_no"`），不写库不推卡。
    - `dry_check=false`：加锁防并发，自动批量签发并调用 16688 `openApi/stockSecretBatch/add` 导入库存；失败时按小时去重发送商家告警邮件。
- `200 OK`：`{ "trigger": "manual", "dry_check", "checked", "restocked", "total_pushed", "sync_sold", "errors", "items" }`。

## 7. 健康检查
`GET /api/v1/health` -> `{ "status": "ok", "execution_mode": "dry_run", "poller_health": { "alive", "last_tick_at", "last_fast_tick_at", "last_error", "consecutive_errors" } }`

顶层 `status` 仅表示接口可响应。生产验收还需检查 `execution_mode=live` 和 `poller_health.alive=true`。限流中止、轮询失败或选中记录漏查时，轮询状态为 `degraded`，不更新对应的成功时间。公开接口隐藏队列规模和具体异常。

管理后台概览的 `poller_health.last_sweep` 记录最近一轮是否快速扫描、符合条件的总数、选中数、尝试数、成功数、失败数、未成功处理数、最久等待秒数和中止原因。`polled` 沿用尝试次数，`unprocessed` 包含本轮未选中和处理失败的记录。

## 8. 老客续费与升级运营接口 (`/api/v1/admin/retention/*`，需管理员鉴权)

### 8.1 获取老客续费与拼车升级候选名单
`GET /api/v1/admin/retention/candidates`
- 仅筛选 `status="completed"` 且买家邮箱（`buyer_email` 或独享单 `warranty.admin_email`）非空合法的订单（排除 16688 异常挂起码）。
- `200 OK`：
  - `execution_mode` / `smtp_configured`
  - `promo`: 仅内部运营使用的配置 `{ "public_shop_url", "public_support_wechat", "exclusive_promo_price_cny", "referral_reward_cny", "renewal_discount_cny" }`（由 `PLAN2_PUBLIC_SHOP_URL`、`PLAN2_PUBLIC_SUPPORT_WECHAT`、`PLAN2_EXCLUSIVE_PROMO_PRICE_CNY`、`PLAN2_REFERRAL_REWARD_CNY`、`PLAN2_RENEWAL_DISCOUNT_CNY` 驱动；店铺链接仅接受 `http://`/`https://`，否则置空；置空 `public_shop_url` 或 `public_support_wechat` 时，话术与提醒邮件自动省略对应行）。
  - `summary`: `{ "exclusive_completed_count", "exclusive_due_soon_count", "shared_upgrade_count", "reminders_sent_count" }`
  - `exclusive_renewals`: 已完成的独享整组（`ultra_exclusive_admin` 按 `completed_at + 30 天`）列表，按最早到期升序排列，含 `code`、`buyer_email`、`buyer_email_masked`、`channel`、`goods_no`、`completed_at`、`expires_at`、`days_remaining`、`due_soon`（`<= 5` 天）、`reminder_sent`（`notification_keys` 键 `retention:renewal:{code}`）与可直接复制的 `copy_text`。
  - `shared_upgrade_targets`: 严格按 SKU 元数据 `retention_upgrade_eligible == true` 筛选（仅 `ultra_shared_slot` / `ultra_shared_slot_random`，绝不包含 `ultra_exclusive_slot` 或 `gpt_business_slot_1m` / `adobe_cc_slot_1m` 等 `generic_slot` SKU），按小写 `buyer_email` 去重，自动排除已有已完成独享整组（`ultra_exclusive_admin`）订单的邮箱，按最近 `completed_at` 降序排列，含 `latest_code`、`buyer_email`、`buyer_email_masked`、`order_count`、`channel`、`last_completed_at`、`reminder_sent`（键 `retention:upgrade:{latest_code}`）与 `copy_text`。

### 8.2 手动确认发送单条老客提醒邮件
`POST /api/v1/admin/retention/send-reminder`
- 请求体：`{ "code": "U20E-XXXX-YYYY", "kind": "renewal" | "upgrade", "force": false }`
- 仅人工显式触发，绝不自动群发；通过 `notification_keys`（`retention:{kind}:{code}`）幂等去重（`force=true` 可强制重发）。
- 类型强校验：`kind="upgrade"` 仅允许 `retention_upgrade_eligible == true` 的已完成订单，`kind="renewal"` 仅允许 `exclusive_admin` 已完成订单；其余 SKU（含 `ultra_exclusive_slot`、`generic_slot` 与 `direct_account`）一律返回 `409 RETENTION_KIND_MISMATCH`。
- `dry_run` 模式下模拟记录到 `Mailer.sent` 而不连接真实 SMTP（返回 `status="simulated"`, `simulated=true`）；`live` 模式下未配置 SMTP 返回 `503 SMTP_NOT_CONFIGURED`，发信异常返回 `503 SMTP_ERROR`（不抛 500）。
- 已发送且未传 `force=true` 返回 `200 OK`（`status="already_sent"`, `already_sent=true`）；成功发送后记录 `audit_events`。

## 9. 独享整组 Dot 自动化履约与运行期配置

当 `exclusive_admin_fulfillment_provider == "dot_email"` 时，`ultra_exclusive_admin` 买家核销提交后由服务端经 SMTP 自动发送结构化派单邮件触发 Dot 机器人下单并私信上游，再通过 **QQ IMAP 自动收信解析**、**Webhook 回调** 与 **可选外部状态 API（`PLAN2_DOT_STATUS_API_URL`）** 同步进度并更新买家等待界面。Dot 订单与 Canboso 通道完全隔离（绝不回退调用 Canboso `get_order`）。默认仍为 `canboso` 直连模式，完全向后兼容。

### 9.1 Dot 回调 Webhook（独立 Token 鉴权）
`POST /api/v1/webhooks/dot`
- 鉴权头：`X-Dot-Token: <token>` 或 `Authorization: Bearer <token>`（与 `PLAN2_DOT_WEBHOOK_TOKEN` 常量时间比对；未配置返回 `503 DOT_WEBHOOK_NOT_CONFIGURED`，校验失败返回 `401 UNAUTHORIZED`）。
- 请求体：
```json
{
  "code": "U20E-XXXX-YYYY",
  "status": "pm_sent",
  "upstream_order_code": "ORDER-123456",
  "cost_usd": 49.38,
  "pm_sent": true,
  "note": "Bot placed order and sent PM",
  "buyer_hint": null,
  "error_code": null,
  "event_id": "evt-001"
}
```
- 支持状态：`accepted | ordered | pm_sent | processing | completed | activated | done | payment_profile_open | invite_missing | need_buyer_action | price_exceeded | out_of_stock | low_balance | failed | rejected`。
- 行为：按 `event_id` 幂等去重；对 `completed` / `revoked` / `delivered_pending_warranty` 终态订单忽略非终态覆盖；若新绑定 `upstream_order_code` 且已配置 `PLAN2_DOT_STATUS_API_URL`、当前仍为 `waiting_fulfillment`，立即顺手触发一次外部状态 API 核验（未配置时绝不回退调用 Canboso）。
- `200 OK`：`{ "ok": true, "code", "status", "dot_stage", "duplicate", "ignored", "upstream_polled" }`。

### 9.2 独享整组与 Dot 运行期配置（管理员鉴权）
- `GET /api/v1/admin/settings/exclusive`：返回当前生效的非敏感独享与 Dot 配置（优先 SQLite `runtime_settings` 覆盖，未覆盖时回退 `.env`）、`overrides` 键列表及 `.env` 基础设施就绪布尔值 `capabilities`（`smtp_configured`、`imap_configured`、`webhook_configured`、`status_api_configured`、`dot_ready`），绝不返回任何密钥或密码。
- `PATCH /api/v1/admin/settings/exclusive`：支持局部热更新或置 `null`/空串回退 `.env`：
  - `exclusive_admin_invite_email`
  - `exclusive_admin_fulfillment_provider`（`"canboso" | "dot_email"`）
  - `dot_trigger_email`
  - `dot_reply_allowed_senders`
  - `dot_imap_enabled`
  - `dot_reply_timeout_minutes`（`5..1440`）
  - 切换或保持 `dot_email` 时执行合并校验：必须同时配置有效的 `exclusive_admin_invite_email` 与 `dot_trigger_email`，且 `dot_trigger_email` 不能与店铺邀请邮箱或系统发信邮箱相同，非 `dry_run` 下需已配置 SMTP；缺失或冲突时返回 `400 DOT_CONFIG_INCOMPLETE` 并附具体缺失项说明。

### 9.3 手动拉取 Dot 回信与联调测试（管理员鉴权）
- `POST /api/v1/admin/dot/sync-replies`：主动执行一次 IMAP 收信解析（严格校验发件人白名单与 `Message-ID` 幂等去重），返回 `{ "ok", "checked", "matched", "test_matched", "updated_codes", "ignored", "errors" }`（其中 `test_matched` 单独统计 `[PLAN2-DOT-TEST]` 联调测试回信）。
- `POST /api/v1/admin/dot/test-email`：向配置的 `dot_trigger_email` 发送带 `[PLAN2-DOT-TEST]` 标记的非下单测试邮件，返回 `{ "ok", "recipient", "message_id", "mode" }`。

### 9.4 单笔订单 Dot 派单重发与人工回执推进（管理员鉴权）
- `POST /api/v1/admin/codes/{code}/dot-dispatch`：
  - 请求体：`{ "force": false }`
  - 针对 `ultra_exclusive_admin` 处于 `waiting_fulfillment` / `needs_manual_review` 且已有买家邮箱的订单发送/补发 Dot 派单邮件；若非 Dot 订单已有有效 `upstream_order_code`，返回 `409 DOT_CONFLICT_EXISTING_UPSTREAM` 拦截双渠道扣费；已派单过且 `force=false` 返回 `409 DOT_ALREADY_DISPATCHED`；已派过单的重发自动标记 `ACTION: RECHECK_ONLY`（`stage="rechecking"`）并附带既有 `upstream_order_code`。此外，凡走 Dot 通道（`dot_fulfillment` 非空）的订单在列表/详情中 `can_reorder=false`，严禁调用旧 Canboso `POST /api/v1/admin/codes/{code}/retry`；零成本失败的 Dot 单（无 `upstream_order_code` / `cost_usd` / `pm_sent` 等）允许通过 `POST /api/v1/admin/codes/{code}/reset-unused` 重置回 `unused`。返回更新后的 `AdminCodeDetail`。
  - 管理端列表项 `AdminCodeItem` 新增 `dot_timeout_alerted_at`（超时未回信告警时间）；详情 `dot_fulfillment` 新增 `buyer_recheck_count` 与 `last_buyer_recheck_at`。
- `POST /api/v1/admin/codes/{code}/dot-update`：
  - 请求体：
  ```json
  {
    "status": "completed",
    "upstream_order_code": "ORDER-123456",
    "cost_usd": 49.38,
    "pm_sent": true,
    "note": "人工核验已完成",
    "buyer_hint": null,
    "error_code": null,
    "poll_now": true
  }
  ```
  - 允许人工补录回执、绑定上游单号并立刻查询上游 API，或直接将直连独享单从 `waiting_fulfillment` / `needs_manual_review` 完结为 `completed`；若订单已处于 `completed` / `revoked` / `delivered_pending_warranty` 终态或非独享整组 SKU，返回 `409 DOT_NOT_APPLICABLE`。返回更新后的 `AdminCodeDetail`。

### 9.5 买家刷新联动 (`POST /api/v1/public/codes/{code}/refresh`)
- 对 `dot_email` 通道处于 `waiting_fulfillment` 或近 7 天 `needs_manual_review` 的订单，买家触发手动刷新时会在全局 15 秒冷却保护下顺带执行一次只读 IMAP 回信同步；若配置了 `PLAN2_DOT_STATUS_API_URL` 且存在 `upstream_order_code` 则查询外部状态 API（绝不调用 Canboso）。若仍处于等待态，返回非零 `cooldown_seconds`。

### 9.6 买家输入规范化、公共响应字段与受控自助重核
- **公共路径与输入容错**：`/api/v1/public/codes/{code}`、`redeem`、`refresh`、`recheck`、`warranty` 统一清洗兑换码中的全角字符、零宽字符、空白与尾部中英文标点；公共接口参数校验错误返回友好中文 `422 INVALID_INPUT`；内部配置缺失（`DOT_NOT_CONFIGURED` / `SMTP_NOT_CONFIGURED` / `EXCLUSIVE_INVITE_EMAIL_NOT_CONFIGURED`）对外统一脱敏为 `503 SERVICE_TEMPORARILY_UNAVAILABLE`。
- **独享管理员邮箱校验**：`ultra_exclusive_admin` 的 `redeem` / `warranty` 硬拦截常见非 Google 消费邮箱（QQ/163/Outlook 等，返回 `400 NON_GOOGLE_EMAIL_NOT_SUPPORTED`），保留 `@gmail.com` / `@googlemail.com` 与 Google Workspace 自定义域名。
- **`PublicCodeResponse.fulfillment` 进度分流与重核字段**：
  - `progress_stage`：`"submitted" | "dispatched" | "accepted" | "processing" | "completed" | "action_required" | "manual_review" | null`（仅需买家动作的异常返回 `action_required`，超时/商家侧故障统一归为 `manual_review`）。
  - `action_reason`：`"payment_profile_open" | "invite_missing" | "buyer_action_required" | null`。
  - `buyer_recheck_eligible`（`bool`）、`buyer_recheck_remaining`（`int`，单码上限 2 次）、`buyer_recheck_cooldown_seconds`（`int`，两次重核冷却 600 秒）。
- **受控买家自助重核**：`POST /api/v1/public/codes/{code}/recheck`
  - 请求体：`{ "confirmed": true, "note": "可选补充说明（<=200字）" }`
  - 严格前置条件：仅限 `dot_email` 通道、`status == "needs_manual_review"`、错误码属于 `DOT_PAYMENT_PROFILE_OPEN` 或 `DOT_INVITE_MISSING`、`confirmed == true`、未超 2 次上限且距上次重核满 600 秒。
  - 行为：原子更新为 `waiting_fulfillment`（`dot_stage="rechecking"`）并发送 `ACTION: RECHECK_ONLY` 邮件（绝不触发新下单）；若 SMTP 失败则原子回滚并不消耗重核次数。
  - 错误码：`400 RECHECK_CONFIRM_REQUIRED`、`404 CODE_NOT_FOUND`、`409 RECHECK_NOT_AVAILABLE`、`409 RECHECK_LIMIT_REACHED`、`429 RECHECK_COOLDOWN`（附 `retry_after_seconds`）、`503 SERVICE_TEMPORARILY_UNAVAILABLE`。

## 10. 10x 架构升级接口（梯队直连、上游自检、批量操作与安全护栏）

### 10.1 管理员登录校验与限流/安全响应头
- `POST /api/v1/admin/login`
  - 请求体：`{ "token": "<admin_token>" }`（或通过 `Authorization: Bearer <token>` 校验）。
  - 内存滑动窗口限流（默认每分钟 15 次/IP；`/api/v1/public/codes/*` 默认每分钟 60 次/IP，超限返回 `429 RATE_LIMITED` + `Retry-After`）。
  - 全站启用 `GZipMiddleware(minimum_size=500)` 及安全响应头（`Referrer-Policy: no-referrer`、`X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`）；`live` 模式下拒绝使用默认 `admin_token="change-me"` 启动。

### 10.2 独享整组 Canboso 智能梯队直连与运行时配置
- `GET /api/v1/admin/settings` / `PATCH /api/v1/admin/settings`（与 `/api/v1/admin/settings/exclusive` 等价，向后兼容）：
  - 默认 `exclusive_admin_fulfillment_provider = "canboso"`（仅显式切为 `"dot_email"` 时走历史 Dot 邮件通道，历史 `dot_fulfillment_json` 完全兼容可读）。
  - 新增 7 项梯队路由配置（写入 `runtime_settings`）：
    - `exclusive_admin_tier_strategy`：`"vip_first"`（默认）| `"standard_only"` | `"standard_then_vip"` | `"vip_pro_first"`
    - `exclusive_admin_standard_product_id`（默认 `6b1698e604feb2c14e743f59`）、`exclusive_admin_standard_max_cost_usd`（默认 `74.0`）
    - `exclusive_admin_vip_product_id`（默认 `6b1b706772c369a98dd224b9`）、`exclusive_admin_vip_max_cost_usd`（默认 `85.0`）
    - `exclusive_admin_vip_pro_product_id`（默认 `6b1d4081160111bfb675e511`）、`exclusive_admin_vip_pro_max_cost_usd`（默认 `102.0`）
  - 下单时结合 `list_products()` 实时库存与单价上限择优直连（如 `vip_first` 在 VIP 缺货或超上限时自动无缝降级到 `standard`，严格禁止自动选 2 个月或超上限商品）；并在 `request_payload_json` 与 `audit_events` 记录 `selected_tier`、`selected_product_id`、`routing_reason`。
- `POST /api/v1/admin/codes/{code}/retry`：
  - 支持可选 JSON 请求体 `{ "force_provider": "canboso" | "dot_email", "tier_override": "vip" | "standard" | "vip_pro" }`（空请求体保持原行为 100% 兼容）；支持将卡死的旧 `dot_email` 单一键切换为 Canboso 梯队直连重下。

### 10.3 上游目录健康巡检与一键换绑
- `GET /api/v1/admin/upstream/catalog-health`（可选查询参数 `refresh=true` / `force_refresh=true`）
  - 实时核对当前注册 SKU 的 `product_id`、`max_cost_usd` 与 Canboso 目录，返回：`{ "ok", "checked_at", "total_skus", "healthy_count", "out_of_stock_count", "over_cap_count", "missing_id_count", "error", "items": [{ "sku_key", "title", "configured_product_id", "max_cost_usd", "health", "live_price_usd", "live_available", "live_name", "candidates" }] }`。
  - 对 `missing_id` / `out_of_stock` 的 SKU 基于确定性关键词、`productType` 与价格接近度推荐 Top 3 `candidates`。
  - 管理员字段 `ldxp_ultra_listing` 单独展示链动小铺无月保母号的商品编号、上游 ID、美元单价和上游库存。状态区分有货、缺货、目录不可用、未找到、商品信息冲突与数据不全。未知值用 `null`。该商品不计入履约 SKU 和换绑候选，未读取或写入店铺库存。
- `POST /api/v1/admin/upstream/rebind-sku`
  - 请求体：`{ "sku_key": "...", "product_id": "...", "max_cost_usd": 1.80 }`（`max_cost_usd` 可选）。
  - 校验后更新 SQLite `sku_settings` 并写入审计事件，返回 `{ "ok", "sku_key", "old_product_id", "new_product_id", "max_cost_usd" }`。

### 10.4 总览聚合、优雅降级、批次列表、服务端筛选与批量操作
- `GET /api/v1/admin/overview`：
  - 纯只读聚合查询（移除 GET 写副作用；显式低余额恢复通过 `POST /api/v1/admin/upstream/refresh` 或后台调度执行）；
  - 上游 Canboso 异常/超时时返回 `200 OK` + `canboso_degraded: true` + `canboso_error` + 本地统计数据，不整页 503；
  - 增量高管字段：`sla_metrics`、`finance_summary`、`error_top`、`urgent_orders`、`poller_health`、`upstream_health_summary`；`ultra_exclusive_admin` SKU 项增量返回 `exclusive_tier_strategy`、`exclusive_fulfillment_provider` 与 3 档 `exclusive_tiers`（`standard` / `vip` / `vip_pro`）。
- `GET /api/v1/admin/batches`：返回历史制码批次列表，每项包含 `exclusive_tier`（`"standard" | "vip" | "vip_pro" | null`）。
- `GET /api/v1/admin/codes`：新增 `quick_filter` 参数，支持 `overdue_24h`、`dot_timeout`、`buyer_action`、`stuck_purchasing`、`needs_review`、`exclusive_vip`（`exclusive_vip` 同时匹配发码锁定 `exclusive_tier IN ('vip', 'vip_pro')` 与实际路由 `selected_tier IN ('vip', 'vip_pro')`）。
- `POST /api/v1/admin/codes/batch-action`：
  - 请求体：`{ "codes": ["..."], "action": "retry" | "recheck" | "revoke" | "switch_to_canboso", "tier_override": "vip" | "standard" | "vip_pro" | null, "reason": "..." }`
  - 批量执行并返回 `{ "ok", "action", "total", "succeeded", "failed", "results": [{ "code", "ok", "status", "error_code", "message", "error" }] }`（顶层 `ok` 为 `failed == 0`；失败项同时返回 `error_code`、`message` 与向后兼容字段 `error`）。
  - `recheck` 仅对 `purchasing` / `waiting_fulfillment` 订单生效；`unused` / `completed` / `revoked` / `needs_manual_review` 直接记为失败 `error_code="RECHECK_NOT_APPLICABLE"`；若复查过程触发上游异常或落入错误状态则记为失败（`UPSTREAM_ERROR` 或实际 `last_error_code`）。

## 11. 代理管理接口 (`/api/v1/admin/agents/*`，管理员鉴权)
- `GET /api/v1/admin/agents/summary`：代理渠道总览指标与钱包余额汇总。
- `GET /api/v1/admin/agents` / `POST /api/v1/admin/agents`：列出/新建代理账号并返回初始凭证。
- `PATCH /api/v1/admin/agents/{agent_id}`：修改代理状态、等级、费率、签名要求、售后提示或内部备注。
- `POST /api/v1/admin/agents/{agent_id}/reset-credentials`：重置代理后台密码或轮换 API 密钥。
- `POST /api/v1/admin/agents/{agent_id}/wallet-adjust`：人工充值、扣款或调账（幂等 `ref_no`）。
- `GET /api/v1/admin/agents/pricing` / `PUT /api/v1/admin/agents/pricing`：读取/更新全量 54 SKU 默认代理价目与等级折扣。
- `GET /api/v1/admin/agents/{agent_id}/prices` / `PUT /api/v1/admin/agents/{agent_id}/prices`：读取/设置单个代理的专属改价（受防倒挂成本护栏保护，上游价格缺失时 fail-closed 返回 `503 UPSTREAM_PRICE_UNAVAILABLE`）。
- `GET /api/v1/admin/agents/orders` / `POST /api/v1/admin/agents/orders/{agent_order_id}/refund-unused`：查询代理订单并对未核销兑换码执行退回退款。
- `GET /api/v1/admin/agents/ledger`：查询代理钱包资金流水。
- `GET /api/v1/admin/agents/api-logs`：查询代理/合作方 API 审计日志。

## 12. 代理工作台 (`/api/v1/agent/*`) 与开放合作方接口 (`/api/v1/partner/*`)
- 代理工作台（`Authorization: Bearer <agent_jwt>`）：
  - `POST /api/v1/agent/auth/login`：代理账号密码登录签发访问令牌。
  - `GET /api/v1/agent/me` / `PATCH /api/v1/agent/me/settings`：查看当前代理档案、余额与配置，修改登录密码、API 签名开关、IP 白名单、联系方式与自定义售后提示。
  - `POST /api/v1/agent/me/rotate-api-keys`：轮换合作方 `X-Api-Key` / `api_secret`。
  - `GET /api/v1/agent/catalog`：获取该代理可售 54 SKU 目录、实时库存与有效拿货价。
  - `GET /api/v1/agent/orders` / `POST /api/v1/agent/orders`：查询/下单批量提取兑换码（幂等 `external_order_id`）。
  - `POST /api/v1/agent/orders/{agent_order_id}/refund-unused`：退回未使用兑换码并按原价退款至代理钱包。
  - `GET /api/v1/agent/ledger`：查看本人资金变动流水。
  - `POST /api/v1/agent/sandbox/test-deliver`：联调沙箱发卡验证（不扣实款）。
- 开放合作方 API（`X-Api-Key` + 可选 HMAC `X-Timestamp`/`X-Signature`）：
  - `GET /api/v1/partner/balance`：查询合作方钱包余额。
  - `GET /api/v1/partner/catalog`：查询合作方可售 SKU 目录与库存状态。
  - `POST /api/v1/partner/orders` / `GET /api/v1/partner/orders/{order_no}`：创建/查询合作方发卡订单。
  - `POST /api/v1/partner/orders/{order_no}/refund-unused`：对指定订单未核销卡密执行退卡退款。
  - `POST /api/v1/partner/adapters/agiso-custom`：代理自建阿奇索自定义发卡适配入口。
