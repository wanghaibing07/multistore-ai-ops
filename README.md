# MultiStore AI Ops

[![CI](https://github.com/wanghaibing07/multistore-ai-ops/actions/workflows/ci.yml/badge.svg)](https://github.com/wanghaibing07/multistore-ai-ops/actions/workflows/ci.yml)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![FastAPI & React 19](https://img.shields.io/badge/Stack-FastAPI%20%7C%20React%2019-009688)

面向多渠道虚拟商品商家运营的三模块工程仓库，涵盖**账本核算与受限 AI 查账**、**自营卡密低水位自动补库**与**线上自助提货及售后履约服务**。三个模块分库运行、独立部署，围绕资金防误扣、并发防双花、凭证隔离和可审计核算构建工程护栏。

## 界面预览

以下截图均基于本地 `dry_run` 与合成数据生成，不含任何真实订单、账号或余额信息。

### 店铺账本与 AI 运营工作台（根目录）

![店铺账本工作台概览](docs/screenshots/overview.png)

### Plan 2 线上自助提货与商家后台（`plan2_redeem_service`）

![Plan 2 商家后台总览](docs/screenshots/plan2-admin-overview.png)

<details>
<summary>展开更多页面截图（已入库订单与待核对、移动端账本、买家自助提货页、商家订单与保修台）</summary>

| 模块与视图 | 预览 |
| --- | --- |
| 根目录 · 已入库订单与行内成本核对 | ![已入库订单页](docs/screenshots/orders.png) |
| 根目录 · 移动端工作台 | ![移动端概览](docs/screenshots/mobile-overview.png) |
| Plan 2 · 买家端自助提货与前置核对 | ![Plan 2 买家自助提货页](docs/screenshots/plan2-buyer.png) |
| Plan 2 · 商家端订单状态与保修跟踪 | ![Plan 2 商家订单与保修页](docs/screenshots/plan2-admin-orders.png) |

</details>

## 系统拓扑与模块边界

三个模块独立维护 Python 环境和 SQLite 数据库。账本可导入方案 1 导出的对账 CSV，也可通过 [上游同步模块](app/upstream_sync.py) 读取方案 2 对账接口、Canboso 和 16688 的记录。各模块共用 Git 钩子与 CI。

```mermaid
flowchart LR
    subgraph M1["模块 1：店铺账本与 AI 工作台（app/）"]
        QN["千牛订单 / 退款 / 货款 / 聊天"] --> IMP["预览去重与串行导入"]
        IMP --> DB1[("SQLite 主账本")]
        DB1 --> ACC["利润与口径核对"]
        DB1 --> AI["受限 AI 查询与校验渲染"]
    end

    subgraph M2["模块 2：低水位自动补库（plan1_auto_restock/）"]
        C1["Canboso 成品号"] --> ENG["幂等意图与风控引擎"]
        ENG --> VDB[("secrets_vault.db WAL")]
        ENG --> LDB[("ledger.db WAL")]
        VDB --> P166["16688 自营卡密库"]
        LDB --> CSV["export-csv 零明文导出"]
    end

    subgraph M3["模块 3：自助提货与履约（plan2_redeem_service/）"]
        CH["淘宝阿奇索 / 16688 渠道"] --> API2["FastAPI + React 19 SPA"]
        API2 --> CAS["CAS 抢占与状态机"]
        CAS --> DB2[("redeem.sqlite3 WAL")]
        CAS --> C2["Canboso 车位 / 独享整组 / 直登成品号"]
        API2 --> TG["Telegram 双通道保修报备"]
    end

    CSV -. "零卡密明文导入" .-> IMP
    API2 -. "采购对账接口" .-> IMP
    C2 -. "采购记录" .-> IMP
    P166 -. "订单同步" .-> IMP
```

| 模块 | 位置与入口 | 核心技术与存储 | 边界与职责 | 模块文档 |
| --- | --- | --- | --- | --- |
| **店铺账本与受限 AI 工作台** | 根目录 `app/main.py`、`app/static/` | Python 3.12 (`uv`)、FastAPI、SQLAlchemy 2.0、Alembic（13 份迁移）、SQLite（`BEGIN IMMEDIATE` 串行写）、原生前端（6 视图）、Docker + Caddy | 汇总千牛订单、退款、货款账单、卡网采购与聊天记录；执行利润/口径/退款人工核对与报税归集；提供防幻觉的受限 AI 问账 | [架构与数据流](docs/architecture.md)<br>[维护手册](docs/maintenance.md) |
| **方案 1：16688 自动补库守护进程（预购囤货 · 归档参考）** | `plan1_auto_restock/`（CLI `plan1-restock`） | Python 3.11+、`httpx`、PyYAML、双 SQLite WAL（`ledger.db` + `secrets_vault.db`） | 预购囤货模式参考实现，仅承接 Canboso `account` 成品号补库到 16688 自营卡密；当前主力成品号业务已收敛至方案 2 按需核销，本模块保留源码与单测 | [方案 1 文档](plan1_auto_restock/README.md) |
| **方案 2：自助提货与售后履约服务（主力履约）** | `plan2_redeem_service/`（`backend/` + `frontend/`） | Python 3.12、FastAPI、Uvicorn、SQLite WAL、Telethon / Playwright；React 19 + TypeScript 5 + Vite 6（同源托管 `frontend/dist/`） | 按[商品矩阵](docs/sku-and-copy-spec.md)承接席位、独享整组及多种直发商品；支持低余额自动恢复、阿奇索/16688 联动、Telegram 保修报备、对账导出与云端排空备份回滚 | [方案 2 文档](plan2_redeem_service/README.md)<br>[接口契约](plan2_redeem_service/API_CONTRACT.md) |

## 核心工程问题与实现对照

| 工程问题 | 设计与实现机制 | 核心代码 | 验证依据 |
| --- | --- | --- | --- |
| **AI 查账幻觉与隐私泄露** | 先用 `canonical_intent()` 固定业务意图，不向模型转发原始提问；模型仅能调用 3 个无参白名单工具（`TOOLS`）并接收匿名化统计（`safe_data()`）；最终数字由服务端根据 `calculate()` 渲染（`verified_answer()`），偏差写入 `AgentRun` 的 `model_numeric_mismatch` | [`app/agent.py`](app/agent.py)<br>[`scripts/evaluate_agent.py`](scripts/evaluate_agent.py) | [`tests/test_api_agent.py`](tests/test_api_agent.py) 与 30 个合成数据评测场景 |
| **多源账本重复导入、并发写覆盖与利润口径失真** | 导入预览按 `PARSER_VERSION="3"` 去重并生成 `changes_token` 乐观锁；写路径用 `serialize_sqlite_writes()`（`BEGIN IMMEDIATE`）串行化；未知成本不按零计入利润，订单字段变更自动使旧人工核对失效；支持按租户边界批量删单及级联清理 | [`app/importer.py`](app/importer.py)<br>[`app/accounting.py`](app/accounting.py)<br>[`app/card_reconciliation.py`](app/card_reconciliation.py) | 根目录单测（含去重、口径、核对失效与租户隔离测试） |
| **自动补库误扣资金、超时双花与卡密明文泄露** | 默认 `dry_run: true`，实盘需同时传入 `--live --i-confirm-real-spend` 双锁；`DualDatabaseStore` 将普通账本 `ledger.db` 与明文卡密 `secrets_vault.db` 物理分离；先落 `PENDING` 意图和 `Idempotency-Key`，下单后先写保险库再传 16688，异常通过 `recover` 补传不重买；内置涨价超 35% 自动下架与日预算/余额熔断 | [`plan1_auto_restock/plan1_auto_restock/engine.py`](plan1_auto_restock/plan1_auto_restock/engine.py)<br>[`plan1_auto_restock/plan1_auto_restock/storage.py`](plan1_auto_restock/plan1_auto_restock/storage.py)<br>[`plan1_auto_restock/plan1_auto_restock/pricing.py`](plan1_auto_restock/plan1_auto_restock/pricing.py) | 方案 1 单测（含超时重放、双库隔离、涨价熔断与 CSV 零明文导出） |
| **兑换码并发抢单双花与异常状态不可控** | `claim_for_purchase()` 在 `BEGIN IMMEDIATE` 事务内执行原子 CAS 抢占，阻断同一兑换码并发下单；`transition()` 校验状态和关联的上游订单，支持 `LOW_BALANCE` 自动恢复、`reset-unused` 安全回退、上游退款登记与 `UPSTREAM_EMPTY_DELIVERY` 人工兜底，对买家屏蔽内部错误详情 | [`plan2_redeem_service/backend/db.py`](plan2_redeem_service/backend/db.py)<br>[`plan2_redeem_service/backend/service.py`](plan2_redeem_service/backend/service.py) | 方案 2 后端单测（含并发防双花、直登成品号、低余额自愈、价格熔断与重试测试） |
| **淘宝阿奇索回调重放、重复发码与退款未作废** | 校验 MD5 签名（`hmac.compare_digest`）与 600 秒重放窗口；`agiso_deliveries` 以 `delivery_key` / `code` 唯一索引兜底去重；退款自动作废未核销兑换码，退款关闭满足 6 项条件自动恢复；定时巡检阿奇索与 16688 低水位自动补码 | [`plan2_redeem_service/backend/agiso.py`](plan2_redeem_service/backend/agiso.py)<br>[`plan2_redeem_service/backend/service.py`](plan2_redeem_service/backend/service.py) | 方案 2 阿奇索 Webhook、退款联动与低水位补货单测 |
| **独享整组售后报备人工耗时与通道故障** | 买家免截图提交保修组长邮箱后，支持 `telethon`（MTProto）与 `PlaywrightTelegramWebForwarder`（Web K 持久化会话 + 纯数字 `peerId` 校验 + 文件锁）双通道自动向管理员报备；失败降级为邮件告警并在商家后台支持一键重试 | [`plan2_redeem_service/backend/telegram_forwarder.py`](plan2_redeem_service/backend/telegram_forwarder.py)<br>[`plan2_redeem_service/backend/service.py`](plan2_redeem_service/backend/service.py) | 方案 2 Telegram 双通道转发、脱敏报错与失败兜底单测 |

## 快速开始

环境前置：Windows 推荐 PowerShell 7、Python 3.12、`uv` 与 Node.js 20+（修改方案 2 前端时需要，CI 使用 Node.js 24）。

### 1. 启用仓库 Git 钩子

克隆后先启用内建防泄密、空白检查与提交规范钩子：

```powershell
git config core.hooksPath .githooks
```

### 2. 启动根目录店铺账本（本地试用）

```powershell
uv sync --locked
uv run alembic upgrade head
uv run python -m app.cli init --username owner --store '示例店铺' --generate-password
uv run uvicorn app.main:app --host 127.0.0.1 --port 8018 --no-access-log
```

访问 `http://127.0.0.1:8018`。初始密码会写入已被 `.gitignore` 排除的 `private/initial-login.txt`。问账页的三个快捷问题和明确的单项统计（如“本周营业额是多少？”）直接查本地账本。其他受支持的问账请求需要模型，复制 `.env.example` 为 `.env` 并填写兼容 Chat Completions 工具调用的模型配置即可。

使用 Docker Compose 启动根目录服务：

```powershell
Copy-Item .env.example .env
docker compose run --rm app python -m app.cli init --username owner --store '示例店铺' --generate-password
docker compose up -d --build
```

公网部署时请设置 `MULTISTORE_PUBLIC_MODE=1` 关闭快捷登录入口。

### 3. 启动方案 1 与方案 2

- **方案 1（默认演练模式）**：见 [plan1_auto_restock/README.md](plan1_auto_restock/README.md)，按模板创建 `.env` 与 `config.local.yaml` 后运行 `check` / `sync-once --dry-run`。
- **方案 2（本地 `dry_run` 与云端运维）**：见 [plan2_redeem_service/README.md](plan2_redeem_service/README.md)。本地调试默认使用 `PLAN2_EXECUTION_MODE=dry_run`；云端生产主机（`plan2-prod`）的状态检查、日志查看与发布统一通过 [`scripts/plan2-cloud.ps1`](scripts/plan2-cloud.ps1) 执行。

## 自动化验证与 CI 门禁

每次推送和 PR 会触发 [`.github/workflows/ci.yml`](.github/workflows/ci.yml) 中的 5 个并行 Job：

| CI Job | 覆盖范围 | 本地复现命令 |
| --- | --- | --- |
| `Root Ledger & AI Ops` | 根目录 pytest + Alembic 迁移一致性 | `uv run pytest -q && uv run alembic upgrade head && uv run alembic check` |
| `Plan 1 Auto-Restock` | 方案 1 pytest（双库、幂等、熔断、导出） | `uv run --no-project --with-editable ./plan1_auto_restock --with pytest pytest plan1_auto_restock/tests -q` |
| `Plan 2 Redeem Backend` | 方案 2 后端 pytest（CAS、商品矩阵、低余额自愈、阿奇索、TG 报备） | `.\plan2_redeem_service\.venv\Scripts\python.exe -X utf8 -m pytest plan2_redeem_service\tests -q` |
| `Plan 2 Redeem Frontend` | React + TS 类型检查、买家流程测试、构建与 `frontend/dist/` 同步校验 | `npm --prefix plan2_redeem_service/frontend run typecheck && npm --prefix plan2_redeem_service/frontend test && npm --prefix plan2_redeem_service/frontend run build` |
| `Repo Hygiene & Secret Guard` | `.githooks` 语法/行为验证与敏感路径追踪拦截 | `sh -n .githooks/pre-commit .githooks/commit-msg` |

根目录还提供 30 个合成数据评测场景。脚本会调用已配置的模型，可能联网并产生费用，结果写入被忽略目录。

```powershell
uv run python -X utf8 scripts/evaluate_agent.py --output .\private\agent-evaluation.json
```

## 文档导航

| 文档 | 类型 | 适用场景 |
| --- | --- | --- |
| [`docs/index.md`](docs/index.md) | 文档总索引 | 按 Diátaxis 分类检索全仓全部版本化文档、技能与 ADR |
| [`docs/architecture.md`](docs/architecture.md) | 架构说明 | 了解三模块物理隔离、数据表分层、状态机与安全/AI 边界 |
| [`docs/maintenance.md`](docs/maintenance.md) | 运维与开发指南 | 查目录地图、Alembic 迁移、核算规则、云端运维与提交流程 |
| [`docs/sku-and-copy-spec.md`](docs/sku-and-copy-spec.md) | 商品与文案事实源 | 查 Plan 2 注册 SKU 映射、交付模式、紧库存防超卖上限与买家端文案红线 |
| [`docs/reconciliation-and-risk-ops.md`](docs/reconciliation-and-risk-ops.md) | 对账与日常风控 SOP | 查已实现利润与现金流双轨公式、防双兑铁律、Thatim 同步与每日 5 分钟巡检 |
| [`docs/dot-exclusive-automation-guide.md`](docs/dot-exclusive-automation-guide.md) | 自动履约指南 | 查独享整组 Dot 邮件派单、IMAP 轮询与 Webhook 三保险闭环配置与排障 |
| [`docs/adr/README.md`](docs/adr/README.md) | 架构与经营决策（ADR） | 查三模块分库、Plan 1 归档参考边界、云端生产入口与品牌文案红线决策 |
| [`plan1_auto_restock/README.md`](plan1_auto_restock/README.md) | 模块操作与参考 | 方案 1（预购囤货归档参考）配置、全部 CLI 子命令、双库恢复与 16688 接口实测说明 |
| [`plan2_redeem_service/README.md`](plan2_redeem_service/README.md) | 模块操作与参考 | 方案 2 本地/云端启动、代理台、Dot 履约、阿奇索/16688/Telegram 配置与前端门禁 |
| [`plan2_redeem_service/API_CONTRACT.md`](plan2_redeem_service/API_CONTRACT.md) | 接口契约 | 方案 2 前后端数据结构、状态枚举、通知策略与 API 定义 |
| [`plan2_redeem_service/frontend/DESIGN_REFERENCE.md`](plan2_redeem_service/frontend/DESIGN_REFERENCE.md) | 视觉与 UX 规范 | 方案 2 Porcelain Studio（Light-First）令牌体系、11 份样式地图与代理/白标隔离规则 |
| [`plan2_redeem_service/frontend/tests/README.md`](plan2_redeem_service/frontend/tests/README.md) | 前端验收说明 | 方案 2 真实构建前端的浏览器合成回包验收方法 |
| [`.agents/skills/sourcing-ops-check/SKILL.md`](.agents/skills/sourcing-ops-check/SKILL.md) | 仓库运维技能 | 面向 AI Agent 的 Plan 2 只读巡检、补码合规门禁、双轨对账与安全部署引导 |

> [!NOTE]
> **数据安全与运行边界**：真实密钥、`.env`、`*.local.yaml`、SQLite 数据库（`*.db`/`*.sqlite*`）、运行期 `data/` 与 `private/` 目录均由 `.gitignore`、`.githooks/pre-commit` 与 CI 共同拦截，仓库仅保留脱敏模板与合成测试数据。三个模块当前均面向单机或单台云主机 SQLite 场景；根目录账本以人工导出和人工确认匹配为主，不执行绕过平台风控的无人值守抓取；方案 1 仅处理 `productType=account` 成品号。
