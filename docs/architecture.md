# 架构与数据流

> 返回 [仓库首页](../README.md) · [文档总索引](index.md) · [ADR 决策记录](adr/README.md) · [维护手册](maintenance.md) · [商品规格与文案红线](sku-and-copy-spec.md) · [对账与风控运维](reconciliation-and-risk-ops.md)

## 总体设计原则

MultiStore AI Ops 由三个独立运行的模块组成，分别解决账本核算、成品号低水位自动补库与高客单自助提货履约问题。仓库没有把三类不同风险等级的业务合并进单一进程和单一数据库，原因有两点：

1. **核算与履约分工**：账本负责同步、核算和查询。`app/upstream_sync.py` 可读取方案 1、方案 2 和根目录的本地环境文件。隔离部署时可用 `MULTISTORE_DISABLE_ENV_FALLBACK=1` 关闭文件回退，按需注入同步凭据，优先使用只读权限。采购和发卡由对应履约模块执行。
2. **部署形态差异**：根目录偏本机或私有容器内网使用；方案 1 是无 UI 的 CLI / 常驻守护进程；方案 2 是长期运行在云端主机（`systemd + Caddy`）的公网全栈服务。

三个模块分别维护依赖、鉴权和 SQLite 文件。方案 2 负责按需履约，方案 1 仅作预购制归档参考，禁止两者对同一 16688 SKU 并行运行 `--live`。账本支持对账文件导入，也可通过 `GET /api/v1/admin/reconciliation-export` 和上游查询接口同步。

```mermaid
flowchart TD
    subgraph G["仓库级工程治理（共用）"]
        HOOKS[".githooks 防泄密与提交规范"]
        CI[".github/workflows/ci.yml（5 个并行 Job）"]
        OPS["scripts/plan2-cloud.ps1 云端运维脚本"]
    end

    subgraph M1["模块 1：根目录账本与受限 AI 工作台"]
        UI1["原生 Web 工作台（6 视图）"] --> API1["FastAPI（app/main.py）"]
        API1 --> DB1[("SQLite 主库（BEGIN IMMEDIATE）")]
        API1 --> LLM["兼容 Chat Completions 的外部模型"]
    end

    subgraph M2["模块 2：方案 1 自动补库守护进程"]
        CLI1["plan1-restock CLI / daemon"] --> ENG1["RestockEngine"]
        ENG1 --> LDB[("ledger.db（WAL）")]
        ENG1 --> VDB[("secrets_vault.db（WAL）")]
        ENG1 --> API16688["16688 Open API（HMAC-SHA256）"]
        ENG1 --> APICAN1["Canboso API（仅 account）"]
        LDB -. "export-csv（零明文）" .-> API1
    end

    subgraph M3["模块 3：方案 2 自助提货与履约服务"]
        SPA["React 19 SPA（frontend/dist 同源托管）"] --> API2["FastAPI（backend/app.py）"]
        AGISO["淘宝阿奇索 Webhook / 轮询"] --> API2
        API2 --> SVC2["RedeemService + CAS 状态机"]
        SVC2 --> DB2[("redeem.sqlite3（WAL）")]
        SVC2 --> APICAN2["Canboso API（slot / upgrade_account / account）"]
        SVC2 --> API16688B["16688 核销校验与自动补货"]
        SVC2 --> TGFWD["Telegram 双通道保修转发"]
        API2 -. "采购对账导出" .-> API1
        APICAN2 -. "采购记录" .-> API1
        API16688B -. "订单记录" .-> API1
    end
```

## 模块 1：店铺账本与受限 AI 工作台（`app/`）

### 请求与核算路径

```mermaid
sequenceDiagram
    participant U as 店主
    participant W as Web 工作台
    participant A as FastAPI
    participant D as SQLite
    participant M as AI 模型

    U->>W: 导入千牛订单 / 退款 / 货款 / 采购单
    W->>A: 预览批次（preview）
    A->>D: 写入清洗结果与 changes_token
    A-->>W: 返回重复记录、字段变化与待确认项
    U->>W: 确认导入或人工匹配采购单
    W->>A: 提交写入（BEGIN IMMEDIATE 串行锁）
    A->>D: 落账本记录并使受影响旧核对失效
    U->>W: 发起自然语言问账
    W->>A: 提交问题与日期范围
    A->>A: canonical_intent 固定意图 + 租户权限校验
    A->>D: 在选定店铺、日期与商品范围内执行 calculate
    alt 命中明确的统计问题或缺成本查询
        A->>A: 直接取本地汇总或待核对明细
    else 其他受支持问题
        A->>M: 发送固定意图与 3 个白名单工具
        M-->>A: 选择工具
        A->>M: 只返回所选工具的匿名统计
        M-->>A: 返回待核对草稿
    end
    A-->>W: 返回有来源的回答并记录 AgentRun
```

### 数据分层（`app/models.py`，共 20 张表）

1. **租户与配置层**：`Store`、`User`、`Membership`、`LoginSession`、`StoreSetting`，用于多店铺租户隔离、会话状态与店铺级配置。
2. **来源层**：`ImportBatch`、`ImportRow`，记录导入批次、文件摘要、清洗后行数据与 `PARSER_VERSION="3"`；原始上传文件不作为长期应用数据保存。
3. **业务核算层**：`OrderItem`（可核对订单子项）、`Refund`（退款流水）、`Cashflow`（货款与售后资金流水）、`CostVersion`（按 SKU 与生效日期管理的成本版本）、`CardPurchase`（外部采购单与去重指纹）、`TaxEntry`（报税小助手收支与税目归集记录）。
4. **证据与知识层**：`CardMatch`（采购候选与人工确认）、`Adjustment`（逐单成本与冲正）、`RefundReview`（退款完整性核对）、`PaymentBasisReview`（实付/净额口径核对）、`AgentRun`（受限 AI 查询日志与数字偏差记录）、`ChatSession` 与 `ChatKnowledgeItem`（千牛聊天导入与脱敏知识条目）。

### 受限 AI 边界（`app/agent.py`）

- **本地问账**。三个快捷问题和明确的单项统计可直接查账，不依赖模型配置。完整问句匹配后才走本地路径，仍检查店铺、日期和商品范围。返回的查询依据含 `source=local`，审计记录为 `model=local`，不记录原始问题。已录入费用和计入已核算利润的费用分列，缺成本与成本待复核分开统计，最多展示 20 笔脱敏示例。
- **不透传原始提问**：`canonical_intent()` 先把用户输入规整为固定经营意图；服务端自行决定店铺 ID、时间范围与 SKU 过滤条件。
- **零参白名单工具**：`TOOLS` 仅开放 3 个无参只读工具，禁止模型拼接 SQL 或任意参数。
- **匿名化输入**：`safe_data()` 将真实商品标题映射为匿名代号，去除订单号与买家信息后再发送给模型。
- **服务端确定性渲染**：最终展示的数字与状态统一由 `verified_answer()` 根据 `calculate()` 结果生成；若模型草稿中的数字与账本计算值不一致，结果会被服务端覆盖并在 `AgentRun` 中记录 `model_numeric_mismatch`。
- **模型外链约束与降级**：`call_model()` 仅允许 HTTPS 或本机回环地址；模型未配置或超时时，导入、核对和利润核算仍完全可用。

### 并发、一致性与安全边界

- **SQLite 并发策略**：`app/db.py` 启用 `PRAGMA foreign_keys=ON` 与 `busy_timeout=10000`（未开启 WAL）；导入、删除等写路径通过 `app/importer.py` 中的 `serialize_sqlite_writes()` 执行 `BEGIN IMMEDIATE` 串行化，配合预览阶段生成的 `changes_token` 防止并发覆盖。
- **核对失效与级联清理**：订单字段变更会自动使旧人工核对失效；批量删除订单时同步清理订单范围内的退款、现金流、采购匹配、核对与调整记录。
- **认证与防护**：`app/auth.py` 使用 Argon2（`pwdlib`）哈希密码并做恒定时间哑哈希防枚举，登录接口限流 10 次 / 60 秒；会话 Cookie 存 SHA-256 摘要且标记 `HttpOnly` + `SameSite=Strict`；写接口使用 `hmac.compare_digest` 校验 CSRF；租户接口强制经过 `require_store()`；远程公网部署通过 `MULTISTORE_PUBLIC_MODE=1` 关闭快捷登录。
- **容器加固**：根 `compose.yaml` 与 `Dockerfile` 以非 root 用户（`merchant`，UID 10001）和只读根文件系统运行，由 Caddy 负责反向代理；热备份由 `app/backup.py` 提供。

## 模块 2：方案 1 自动补库守护进程（`plan1_auto_restock/`）

> **当前定位（预购制归档参考）**：成品号日常履约已统一收敛到方案 2 的按需履约链路，避免资金预占用与多进程双补冲突。方案 1 保留双库 WAL 隔离、幂等意图恢复与价格熔断的工程参考与测试覆盖，严禁对已接入方案 2 的 16688 SKU 并行启动 `--live` 实例。

### 双库 WAL 物理隔离（`storage.py`）

`DualDatabaseStore` 同时管理两个开启 `PRAGMA journal_mode=WAL` 的 SQLite 数据库：

- **`ledger.db`（普通对账库，6 张表）**：`restock_intents`、`sku_state`、`orders_16688`、`complaints_16688`、`events`、`alert_throttle`。写入订单元数据前经 `sanitize_order_meta()` 剥离明文凭据。
- **`secrets_vault.db`（卡密保险库，1 张表）**：仅存 `vault_items`，保存上游购得的原始卡密及上传状态，与普通对账库和 CSV 导出物理隔离。

### 幂等意图状态机与零丢卡恢复（`engine.py`）

```mermaid
flowchart LR
    P["PENDING（生成 Idempotency-Key）"] -->|"下单网络超时"| UR["UNCERTAIN_REPLAY"]
    P -->|"下单前校验失败"| FP["FAILED_PRE_PURCHASE"]
    P -->|"下单成功并先落 secrets_vault.db"| PU["PURCHASED"]
    UR -->|"recover 原幂等键查单/重放"| PU
    PU -->|"上传 16688 失败"| FU["FAILED_UPLOAD"]
    FU -->|"recover 从保险库补传"| UP["UPLOADED"]
    PU -->|"上传 16688 成功"| UP
```

每次补库都先持久化意图记录与 `Idempotency-Key`，采购成功后第一时间写入 `secrets_vault.db`，最后才调用 16688 接口上传库存。任何中断都可通过 `plan1-restock recover` 从保险库补传或按原幂等键确认上游结果，避免丢卡或重复扣款。

### 风控与防误扣护栏

- **实盘双锁**：配置默认 `dry_run: true`，实盘下单必须在命令行同时提供 `--live` 和 `--i-confirm-real-spend`。
- **商品类型硬拦截**：仅允许 `productType=account` 成品号；`slot` 和 `upgrade_account` 直接阻断。
- **价格与预算熔断**：`pricing.py` 中的 `evaluate_pricing()` 默认监控上游涨价幅度（超过 35% 自动熔断并下架 16688 对应商品），配合单次件数上限、单日美元预算、钱包最低余额、冷却间隔、断货归零自动下架与 Canboso 401/403 鉴权熔断。
- **签名与告警**：16688 请求使用 HMAC-SHA256 签名（`signing_16688.py`）；告警支持 Webhook 与 SMTP（SSL 465）双通道，按事件类型 30 分钟节流冷却。
- **零明文跨模块导出**：`exporter.py` 的 `export_multistore_csv()` 仅从 `ledger.db` 生成对账 CSV，供根目录账本导入核对。

## 模块 3：方案 2 自助提货与履约服务（`plan2_redeem_service/`）

### 部署与存储拓扑

- **同源全栈**：后端为 FastAPI + Uvicorn 单进程（`--workers 1`），前端为 React 19 + TypeScript 5 + Vite 6 SPA，构建产物 `frontend/dist/` 随源码一并提交并由后端同源托管。
- **注册商品的履约链路**：覆盖 Google 家庭组席位（`google_ultra_slot`）、通用席位（`generic_slot`）、独享整组（`exclusive_admin`）及多格式成品/链接/API/兑换券直发（`direct_account`），详见 [商品规格与文案红线](sku-and-copy-spec.md)。
- **SQLite WAL 数据模型（`backend/db.py`，共 16 张表）**：
  - 兑换码与履约核心（5 张）：`sku_settings`、`codes`、`audit_events`、`batches`、`notification_keys`
  - 运行期动态配置（1 张）：`runtime_settings`
  - 渠道自动发码与回调（3 张）：`agiso_sku_mappings`、`agiso_deliveries`、`agiso_events`
  - B2B 代理分销与 Partner API（7 张）：`agents`、`agent_wallet_ledger`、`agent_sku_catalog`、`agent_sku_overrides`、`agent_orders`、`agent_order_items`、`agent_api_logs`
- **生产托管**：云端固定运行于 `plan2-prod` 主机 `/opt/plan2_redeem_service`，由 `plan2-redeem.service`（监听 `127.0.0.1:8000`）与 `caddy.service` 反向代理提供 HTTPS，日常运维统一通过根目录 `scripts/plan2-cloud.ps1` 执行（`status`/`health`/`logs`/`backup`/`deploy`/`rollback`；发布与回滚前自动等待 `purchasing` 在途单排空，回滚仅恢复代码与 `frontend/dist` 而不覆盖生产数据库）。

### 兑换码原子抢占与状态流转（`backend/db.py`、`backend/service.py`）

```mermaid
flowchart LR
    UN["unused（待核销）"] -->|"claim_for_purchase（BEGIN IMMEDIATE CAS）"| PU["purchasing（调用 Canboso）"]
    PU -->|"成品号即时交付 / 独享即时完成或自动保修"| CMP["completed（履约完成）"]
    PU -->|"共享车位 / 独享直连排队 / 异步成品号已受理"| WF["waiting_fulfillment（每 20 分钟轮询）"]
    PU -->|"独享旧机制或无邮箱过渡单下发商店邮箱"| DPW["delivered_pending_warranty（兼容待提交保修）"]
    PU -->|"熔断 / 余额不足 / 空交付 / 上游异常"| NMR["needs_manual_review（人工处理）"]
    WF -->|"上游完成（车位/独享进组/成品号出凭据）"| CMP
    WF -->|"超 24h 未完 / 空交付 / 上游异常"| NMR
    DPW -->|"买家免截图提交保修邮箱"| CMP
    NMR -->|"LOW_BALANCE 充值后自动退回待提货"| UN
    NMR -->|"预检失败退回（reset-unused）"| UN
    UN -->|"退款或手动作废"| REV["revoked（已作废）"]
    REV -->|"阿奇索退款关闭满足 6 条件"| UN
```

- `STATUSES` 枚举中保留了 `validating` 占位态，运行期核销抢占由 `claim_for_purchase()` 在 `BEGIN IMMEDIATE` 事务中直接完成 `unused -> purchasing` 的原子 CAS，避免同一兑换码在并发请求下向 Canboso 重复扣款。
- **`ultra_exclusive_admin`（`U20E`）前置邀请与直传邮箱机制**：公开查询 `GET /api/v1/public/codes/{code}` 由 `PLAN2_EXCLUSIVE_ADMIN_INVITE_EMAIL`（`Settings.exclusive_admin_invite_email`）下发 `exclusive_invite_email`（`delivery_on_hold` 时隐藏，示例占位符 `store-ultra@example.com`）。买家按 4 步完成关闭付款资料（不删卡）、创建家庭组、邀请店铺会员邮箱后，在提货页勾选确认项（首条为「我已经建好家庭组了」）并提交管理员 Gmail（`POST /api/v1/public/codes/{code}/redeem` 必填 `buyer_email`，校验不能等于店铺邀请邮箱，否则返回 `400 WARRANTY_SAME_AS_STORE_EMAIL`）。履约下单与后台新下/纯预检失败重试默认直接传 `customer_email`（即使 Canboso `/products` 仍返回 `productType: "account"` 与空 `purchaseRequirements`），仅在实时商品显式声明 `upgrade_account` / `purchaseRequirements.customerAccounts` 时改传 `customer_accounts: [email]`；受理后进入 `waiting_fulfillment`（前端显示「排队进组中」），完成后直接落为 `completed`（`exclusive_fulfillment_completed`，无单独店铺凭据且无需再手工登记保修）；若直传下单 0 秒即时返回 `completed` 且带店铺凭据，则自动用 `buyer_email` 登记保修与触发 Telegram 转发（`exclusive_auto_warranty_submitted`），0 秒无凭据则落 `needs_manual_review`（`UPSTREAM_EMPTY_DELIVERY`）。历史已完成旧单（含 `delivery` + `warranty`）和存量 `delivered_pending_warranty` 旧单保持完整兼容。
- **预检风控、空交付防护与余额不足自动恢复**：上游预检校验 `max_cost_usd`、钱包余额与库存；成品号直发若上游成单但未返回凭据（`UPSTREAM_EMPTY_DELIVERY`）自动转入 `needs_manual_review`。对尚未生成上游单号的 `LOW_BALANCE` 预检失败单，默认开启 `PLAN2_LOW_BALANCE_AUTO_RECOVERY_ENABLED=true`（后台每 60 秒轮询 + 买家刷新触发），检测到余额充足且通过价格与库存校验后自动退回 `unused`（待提货）并邮件通知商家，由买家凭原兑换码重新提交（不会自动重下单）；其它无上游单号的预检失败单亦可通过 `reset-unused` 手动退回 `unused`。
- **后台运营闭环与零明文对账**：支持 `revoke`（存在活跃上游单默认 `409` 拦截防误废）、`retry`（复用幂等键 / `force_new_order`；对 `slot` 类 SKU 与 `ultra_exclusive_admin` 支持在 `force_new_order=true` 时修改 `new_buyer_email`）、`exclusive-activated`（历史/过渡期独享家庭组进组生效标记）、`upstream-refund`（登记上游 USD 实退核算净损耗）及 `GET /api/v1/admin/reconciliation-export`（JSON/CSV 零明文对账导出，供根目录账本对接）。

### 淘宝阿奇索与 16688 渠道联动（`backend/agiso.py`、`backend/service.py`）

- **防篡改与防重放**：Webhook 回调使用 MD5 签名与 `hmac.compare_digest` 校验，默认强制 600 秒时间戳重放窗口。
- **原子发码去重**：`agiso_deliveries` 通过 `delivery_key` 与 `code` 唯一约束保证同一淘宝子订单只发放一次兑换码；SKU 规则支持数据库配置与环境变量回退，按优先级匹配。
- **退款闭环与自动补货**：收到退款回调时自动作废未核销兑换码；当退款关闭且同时满足开关启用、非退款成功、`last_error_code == "REFUNDED"`、未提交核销、无上游订单且最近作废审计原因匹配退款作废这 6 项条件时自动恢复可用。后台定时任务同时支持阿奇索卡券库（`agiso_restocker`）与 16688 卡密库存（`channel16688_restocker`）低水位自动补码。

### 独享整组双通道 Telegram 保修报备（`backend/telegram_forwarder.py`）

独享整组（`exclusive_admin`）在直传下单 0 秒即时返回店铺凭据回退自动保修（`exclusive_auto_warranty_submitted`）以及存量 `delivered_pending_warranty` 旧单免截图提交家庭组主邮箱后，自动向 Canboso 管理员发送保修报备消息（直连队列进入 `waiting_fulfillment` 后完成的订单直接以 `exclusive_fulfillment_completed` 完结，不再走该保修转发流程）：

- **通道一（`telethon`）**：基于 MTProto `StringSession` 直连发送，支持纯数字 `peerId` 或 `@username`。
- **通道二（`PlaywrightTelegramWebForwarder`）**：基于持久化 Chromium Profile 操作 Telegram Web K，强制校验纯数字 `peerId` 防误发，配合 Profile 文件锁（`_profile_file_lock`）与 `systemd ProtectHome=true` 路径回退策略避免会话冲突。
- **失败降级**：自动报备未启用或执行失败时，错误经 `sanitize_tg_error()` 脱敏后发送兜底邮件告警，商家可在后台 `/warranty-forward` 手动重试。

### B2B 代理分销工作台与 Partner API（`backend/agent_service.py`）

- **账本与鉴权隔离**：商家后台通过 `/api/v1/admin/agents/*` 管理代理商、钱包充值/调账与 SKU 阶梯供货价；代理端 `/agent`（`/api/v1/agent/*`）使用独立会话登录，开放合作方接口 `/api/v1/partner/*` 使用 `X-Api-Key` / HMAC 签名与幂等键防重放，全量调用写入 `agent_api_logs`。
- **白标与视觉隔离**：代理发出的兑换码可启用白标提货页（`is-whitelabel`），前端在 Porcelain Studio 体系下强制隔离为石磨灰中性提货界面，代理工作台使用独立 Slate-Blue 风格且零自营品牌元素泄漏，详见 [接口契约](../plan2_redeem_service/API_CONTRACT.md) 与 [Porcelain Studio 视觉规范](../plan2_redeem_service/frontend/DESIGN_REFERENCE.md)。

### 独享整组 Dot 邮件/IMAP/Webhook 自动履约（`backend/dot_fulfillment.py`）

- 支持 `exclusive_admin` 按运行期配置在 Canboso 智能梯队直连与 Dot 邮件自动化之间切换；Dot 模式以“SMTP 派单 + IMAP 回信轮询 + 独立 Token Webhook 回调”构成三保险闭环，并与后台人工回执推进及买家刷新联动，完整配置与排障见 [独享整组 × Dot 自动履约指南](dot-exclusive-automation-guide.md)。

## 架构权衡与演进方向

1. **SQLite 并发边界**：当前三个模块分别采用单机 SQLite（根目录串行写、方案 1/2 开启 WAL）以降低部署和维护复杂度；若单模块并发写入或报表分析规模显著增长，可优先将根目录账本迁移至 PostgreSQL，并把导入/AI 评测移入异步队列。
2. **外部平台适配**：根目录千牛数据仍以人工导出和人工确认匹配为边界，避免脆弱页面抓取带来风控与账务误差；后续可将标准化的连接器抽象为带版本契约的导入适配器。
3. **前端测试覆盖**：方案 2 前端现已具备 TypeScript 类型检查、Vitest 单元/流程测试、真实构建浏览器合成回包验收（见 [前端测试说明](../plan2_redeem_service/frontend/tests/README.md)）与 `frontend/dist/` 同步门禁，后续可继续补齐代理台与管理端高阶表单的自动化回归覆盖。
