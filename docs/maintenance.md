# 维护手册

> 返回 [仓库首页](../README.md) · [文档总索引](index.md) · [ADR 决策记录](adr/README.md) · 系统架构见 [架构与数据流](architecture.md) · [商品规格与文案红线](sku-and-copy-spec.md) · [对账与风控运维](reconciliation-and-risk-ops.md)

本手册面向日常开发、本地验证、云端排障与发布操作。按模块查对应章节，避免跨环境误操作或破坏防泄密门禁。

## 维护原则

1. **先事实后计算**：账本先落来源事实，再做计算与人工核对；任何影响利润的人工结论必须保留时间、依据和关联订单。
2. **默认安全演练**：方案 1 与方案 2 本地默认均为 `dry_run`；严禁在本地另起连接真实上游的 `live` 实例，避免与云端后台轮询和 Webhook 冲突。
3. **严格门禁**：不得使用 `--no-verify` 绕过 `.githooks`；不得向共享分支执行强推或重写历史操作。
4. **凭证不入库**：真实 `.env`、`*.local.yaml`、SQLite 数据库（`*.db`/`*.sqlite*`）、私钥/证书、`data/`、`private/`、`exports/`、`evidence/`、`outputs/` 严禁进入 Git。

## 仓库目录地图

| 位置 | 职责 |
| --- | --- |
| `app/main.py`、`app/cli.py` | 根目录 FastAPI 路由、导入/删单入口与 CLI 初始化命令 |
| `app/models.py`、`app/db.py`、`app/auth.py`、`app/backup.py` | 20 张 SQLAlchemy 表、SQLite 引擎、Argon2/会话/CSRF 鉴权与数据库热备份 |
| `app/importer.py`、`app/qianniu_orders.py`、`app/cashflow.py` | 千牛订单/退款/货款解析、去重、批次预览与 `BEGIN IMMEDIATE` 串行提交 |
| `app/accounting.py`、`app/card_reconciliation.py`、`app/payment_basis_review.py`、`app/refund_review.py` | 利润核算、采购匹配确认、金额口径核对与历史退款完整性校验 |
| `app/agent.py`、`app/card_query_ai.py`、`app/qianniu_chats.py` | 受限 AI 问账、卡网查询辅助与千牛聊天知识库 |
| `app/static/`（`index.html`、`style.css`、`app.js`） | 根目录原生前端工作台（6 个视图） |
| `migrations/versions/`、`tests/` | 根目录 Alembic 迁移与业务/API/隔离测试 |
| `plan1_auto_restock/` | 方案 1 自动补库守护进程（`cli.py`、`engine.py`、`storage.py`、`pricing.py`、`exporter.py` 等模块及测试） |
| `plan2_redeem_service/backend/` | 方案 2 后端 12 模块（`app.py`、`main.py`、`config.py`、`models.py`、`service.py`、`db.py`、`agent_service.py`、`agiso.py`、`dot_fulfillment.py`、`gateways.py`、`telegram_forwarder.py`、`tg_login.py`）及测试 |
| `plan2_redeem_service/frontend/` | 方案 2 前端 React 19 + TypeScript 5 + Vite 6（构建产物 `frontend/dist/` 随源码同步提交） |
| `scripts/start-desktop.ps1` | 根目录账本 Windows 本机桌面启动脚本 |
| `scripts/evaluate_agent.py` | 用 30 个合成场景评测已配置的模型，可能联网并计费 |
| `scripts/plan2-cloud.ps1` | 方案 2 云端主机（`plan2-prod`）状态、健康检查、日志、在线备份、排空发布与快照回滚脚本 |
| `scripts/plan2_release.py` | 由 `plan2-cloud.ps1` 调用的云端分阶段替换、快照备份与健康校验发布脚本 |
| `scripts/smart_16688_ops.py` | 16688 智能货架巡检、异常自愈与低水位补卡工具（默认 `--mode audit` 只读，写操作须显式授权 `--mode apply`） |
| `scripts/generate_storefront_pack.py` | 依据 `docs/sku-and-copy-spec.md` 程序化渲染店铺视觉资产与三端文案包并执行违禁词扫描 |
| `scripts/sync-thatim-ego.mjs` | 通过已登录 `ego-browser` 采集 Thatim 采购订单并写入本地 `data/thatim-orders.json`（运行期数据不入库） |
| `docs/index.md`、`docs/adr/`、`docs/dot-exclusive-automation-guide.md` | Diátaxis 全仓文档总索引、架构/经营 ADR 决策记录与 Dot 独享号邮件自动履约指南 |
| `docs/sku-and-copy-spec.md`、`docs/reconciliation-and-risk-ops.md` | 商品规格/文案合规红线，以及双轨对账、备用上游防双花与风控运维清单 |
| `.agents/skills/sourcing-ops-check/SKILL.md` | 仓库级只读只查运维巡检 Skill（云端状态/健康/待人工单/库存水位只读核查） |
| `.githooks/`、`.github/workflows/ci.yml` | 本地 pre-commit/commit-msg 钩子与 5 个并行 CI Job |
| `.local_data/session-context.md`（本地忽略） | 单轨跨会话业务状态卡（≤50 行、不含密钥或买家明文），新会话背景对齐与重大变更收尾口径见 `AGENTS.md` |

## Git 钩子与提交规范

首次克隆或切换工作区后先启用仓库内建钩子：

```powershell
git config core.hooksPath .githooks
```

- **`.githooks/pre-commit`** 会自动拦截：暂存区空白错误（`git diff --cached --check`）、未解决合并冲突标记、敏感路径与草稿杂物（`.env`、`*.local.yaml`、`*.db`/`*.sqlite*` 含 WAL/SHM/journal 侧车、`*.pem`/`*.key`、`data/`、`private/`、`.local_data/`、`.codex-attachments/`、`exports/`、`outputs/`、`evidence/`、`.finesse/`、`work/`、`.tmp_*`、`*.tmp` 等）、通用密钥及 `PLAN2_*`/`MULTISTORE_*` 敏感配置非占位明文匹配，以及修改了 `plan2_redeem_service/frontend/` 运行期源码却未同步提交 `frontend/dist/` 的情况（测试文件免拦，构建配置改动由 CI 实测构建兜底）。
- **`.githooks/commit-msg`** 强制校验 Conventional Commits 格式：`<type>(<scope>): <summary>`，允许的 `type` 为 `feat`、`fix`、`refactor`、`chore`、`docs`、`test`、`ci`，`scope` 按受影响模块填 `root`、`plan1`、`plan2`、`docs`、`scripts`、`git`、`ci`。

合规提交示例：

```text
fix(root): preserve refund review evidence on partial update
feat(plan2): add refund close auto-restore guard
docs(root): align maintenance guide with git hooks
```

## 模块 1：根目录账本维护

### 本机启动与停止

```powershell
uv sync --locked
uv run alembic upgrade head
uv run python -m app.cli init --username owner --store '示例店铺' --generate-password
uv run uvicorn app.main:app --host 127.0.0.1 --port 8018 --no-access-log
```

访问 `http://127.0.0.1:8018`，初始密码保存在已忽略的 `private/initial-login.txt`。Windows 桌面快捷启动可使用 `pwsh -File .\scripts\start-desktop.ps1`。停止本机监听进程前先核对端口归属：

```powershell
Get-NetTCPConnection -LocalPort 8018 -State Listen |
  Select-Object -ExpandProperty OwningProcess |
  ForEach-Object { Stop-Process -Id $_ -Force }
```

### 数据库迁移与备份

```powershell
uv run alembic current
uv run alembic history
uv run alembic upgrade head
uv run alembic check
```

变更表结构时遵循：`app/models.py` 改动 → 新增 Alembic migration（处理旧数据默认值、索引与可重复执行）→ 补充测试 → 运行 `alembic upgrade head` 与 `alembic check`。禁止直接手工改写生产 SQLite 结构；做数据修复前先使用 `app/backup.py` 备份数据库。

### 核对与核算规则

- **千牛订单导入**：对应“已卖出宝贝”导出文件，经预览、去重、差异提示和 `changes_token` 确认后入库；不要把未知数量、未知退款或未知成本硬写成零。
- **卡网采购匹配**：按真实外部订单号去重，分 `成品号`、`激活`、`家庭组` 三类；候选评分仅辅助排序，必须经人工确认才计入利润。
- **利润与退款口径**：未发货且全额退款订单成本归零且不入有效利润；已发货退款按净收入扣成本核算；未确认成本不默认按零入利润；订单核心字段变更会使旧人工核对失效。修改相关规则时重点回归 `tests/test_accounting.py`、`tests/test_refund_completeness.py`、`tests/test_cashflow_refund_review.py`、`tests/test_payment_basis_review.py`、`tests/test_card_reconciliation.py` 和 `tests/test_cost_invalidation.py`。

### 受限 AI 与原生前端检查

- 涉及 `app/agent.py` 时，需同时确认：意图固定、3 工具零参白名单与租户/日期约束生效、最终数字由 `verified_answer()` 渲染且模型不可用时账本照常工作。验证命令：
  ```powershell
  uv run pytest tests/test_api_agent.py -q
  uv run python -X utf8 scripts/evaluate_agent.py --output .\private\agent-evaluation.json
  ```
- 根目录前端（`app/static/index.html`、`style.css`、`app.js`）改动后先执行 `node --check app/static/app.js` 与 `git diff --check`，并在浏览器检查全部 **6 个视图**：工作台（`overview`）、导入订单（`import`）、已入库订单与行内成本核对（`orders`）、千牛聊天（`chats`）、问账（`assistant`）、报税小助手（`tax`）。静态资源带版本参数时同步递增版本号。

## 模块 2：方案 1 自动补库运维

> **当前定位（预购制归档参考）**：成品号履约已统一迁移至方案 2 按需履约；日常运营无需启动方案 1 守护进程。**严禁对已由方案 2 托管的 16688 SKU 并行运行方案 1 `--live`**，以免两套系统同时向同一商品推卡或重复扣款。

日常操作详见 [`plan1_auto_restock/README.md`](../plan1_auto_restock/README.md)。如在独立 SKU 或历史排查中使用，须遵守以下约束：

- 每次调整 `config.local.yaml` 后先跑 `check` 和 `sync-once --dry-run`，确认补库计划与调价阈值后再启用 `--live --i-confirm-real-spend`。
- 若遇网络超时或 16688 上传中断，优先执行 `recover` 从 `secrets_vault.db` 补传或按原幂等键查单，避免重复下单。
- 16688 商品在后台手动下架（`status=0`）时，必须同步将 `config.local.yaml` 对应 SKU 改为 `enabled: false`。
- 需要将方案 1 采购记录导入根目录账本时，执行 `export-csv` 导出零明文对账文件。

## 模块 3：方案 2 本地开发与云端运维

### 本地与云端分工

- **本地工作区**：负责修改前后端代码、运行 `pytest`、执行前端 `typecheck` / `test` / `build`、提交并推送 Git。本地仅允许以 `PLAN2_EXECUTION_MODE=dry_run` 调试。
- **云端生产主机（`plan2-prod`）**：应用目录 `/opt/plan2_redeem_service`（非 Git 仓库，属主 `plan2:plan2`），运行 `plan2-redeem.service`（`127.0.0.1:8000`）与 `caddy.service`。排查线上接口报错、真实订单数据库、日志或发布重启一律通过 `scripts/plan2-cloud.ps1` 操作，不查本地数据库。

```powershell
# 检查服务与数据库状态
pwsh -File .\scripts\plan2-cloud.ps1 -Action status
# 检查公网 / 本地健康接口
pwsh -File .\scripts\plan2-cloud.ps1 -Action health
# 查看最近 80 行 systemd 日志
pwsh -File .\scripts\plan2-cloud.ps1 -Action logs -Lines 80
# 仅执行云端 SQLite 在线备份 + 应用/前端快照归档（默认保留 10 份）
pwsh -File .\scripts\plan2-cloud.ps1 -Action backup -KeepBackups 10
# 同步最新代码与前端 dist 到云端（自动排空 purchasing 在途单、先备份再部署并校验健康）
pwsh -File .\scripts\plan2-cloud.ps1 -Action deploy
# 如遇发布异常，快速回滚到最新快照（或用 -BackupName 指定某次快照）
pwsh -File .\scripts\plan2-cloud.ps1 -Action rollback
```

- **发布前**保持 `scripts/plan2_release.py` 与 PowerShell 脚本同目录。云端需要 Python 3.12、`flock` 和能管理服务、切换到 plan2 账号的运维权限。预留新旧版本和备份空间。备份、发布和回滚互斥。发布先排空采购、在线备份并复查在途单。
- **切换时**在应用目录暂存新包，校验路径、后端核心模块和语法、前端入口和分块。发布与回滚均由 plan2 账号在已有生产库上执行 `BEGIN IMMEDIATE`，再次确认没有在途采购并暂时阻止新写入，停服后释放锁。此步骤不更改订单数据。如果停服报错或停服期间丢失写锁，脚本先释放锁，再尝试启动原服务并报告失败。正常切换会短暂停机，逐项替换应用文件，保留旧版至验收完成。
- **验收与恢复**检查 systemd 服务、`live` 模式、轮询存活、首页和入口资源。切换或验收失败时尝试恢复原版并重新验证，命令仍以失败退出。若新版本已经有在途采购，默认中止自动恢复。恢复失败时保留 `.release-*/`，对照 `old/`、`new/`、当前应用文件和快照人工处理。切换不是原子操作，断电或进程被强制终止也需人工检查。
- **采购异常**若超时、网关报错、未取得订单号或卡在采购中，先核对原请求。未确认扣款结果时仅用原幂等键和载荷重试，禁止强重下、改邮箱或改用 Dot 派单。遇到退款中的淘宝单或已退款单，先核对退款状态。
- **安全部署与回滚参数**：
  - `-KeepBackups <1..50>`（默认 `10`）：控制 `/opt/plan2_redeem_service/backups/` 下保留的 `YYYYMMDDTHHMMSSZ` 快照份数，每次备份用 SQLite Online Backup 生成库副本并执行 `PRAGMA quick_check`。
  - `-DrainWaitSeconds <0..120>`（默认 `20`）：`deploy` / `rollback` 预检以只读模式等待在途 `purchasing` 订单排空；超时仍存在在途单时会中止，确认无风险后可显式加 `-Force` 跳过等待与最终在途单数量拦截。
  - `-BackupName <名称>`：`rollback` 指定要回滚的备份目录；未传时自动选择最新的有效时间戳快照。回滚仅恢复后端代码与 `frontend/dist`，**不会自动覆盖生产 `redeem.sqlite3`**，避免丢失回滚前新产生的订单（若确实需要恢复数据库，须人工比对并处理对应快照里的 `redeem.sqlite3`）。

### 管理后台异常处置与渠道自动化运维

- **订单与异常优先排查**：管理后台「订单」默认聚合待人工复核、待履约和售后异常单，支持按错误码与起止日期筛选、勾选「仅导出有效单」导出对账 CSV；订单抽屉内可直接轮询上游、登记上游实退（USD）核算净损耗、复制淘宝/16688 售后核验举证摘要；对存在活跃上游单的兑换码作废会触发 `409` 二次确认护栏，强重下与改收件邮箱（含 16688 `slot` 场景）须先核实原单不会重复扣款。
- **渠道自动化入口（`/admin/automation`）**：管理后台侧栏「渠道自动化」统一收敛阿奇索运行状态、Webhook 与 8 项业务开关，下分三个子页签：
  - **库存与自动补卡**：同时展示阿奇索与 16688 水位，支持先「试跑预览」再确认补卡。
  - **SKU 映射与手工推卡**：维护映射关系、查询远端 SKU 一键带入以及手工推卡。
  - **事件流与补发**：支持一键拉单补发、按外部 `tid` 重试、分页查事件流并从发货明细直达订单抽屉。
- **16688 OpenAPI 暂停或降级放行待补验的人工核验**：当 16688 OpenAPI 暂不可用、超时或返回 `503`/`504` 时，自动补卡视图会降级展示接口提示与单行 `error` 详情而不中断其它运维动作；对于因 16688 接口降级而放行待补验或处于争议态的订单，须在订单抽屉人工核对买家收件邮箱（必要时填写新邮箱后再操作）与上游实单状态，涉及 16688 争议码时按系统护栏禁止盲目强重下，先完成人工复核与举证归档。
- **余额不足自动恢复与退回待提货**：对于尚未生成上游单号的 `LOW_BALANCE` 预检失败单，系统默认启用 `PLAN2_LOW_BALANCE_AUTO_RECOVERY_ENABLED=true`（后台每 60 秒扫描 + 买家刷新触发），检测到 Canboso 钱包余额充足且通过价格/库存校验后自动退回 `unused`（待提货）并邮件通知商家，由买家凭原兑换码重新提交（不会自动重下单）；其它尚无上游单号的预检失败单也可手动通过 `reset-unused` 退回 `unused`。
- **直发商品与空交付处理**：按[商品矩阵](sku-and-copy-spec.md)区分直发内容及预计交付时间。若上游成单但凭据为空（`UPSTREAM_EMPTY_DELIVERY`），系统自动转入 `needs_manual_review`；此时先核对 Canboso 实单再决定人工补发或记录上游退款，禁止未核实就强重下。
- **备用上游防双花与紧俏品补卡上限**：使用 Thatim 等备用上游为买家手工补发前，**必须先在 Plan 2 后台作废对应兑换码**，防止买家后续再次核销扣款；16688 紧俏 SKU 补卡数量以实查上游可售库存为上限，不直接批量补入 30 码，详见 [商品规格与文案红线](sku-and-copy-spec.md) 与 [对账与风控运维](reconciliation-and-risk-ops.md)。
- **多上游采购对账采集**：Plan 2 采购记录通过管理后台「仅导出有效单」或 `GET /api/v1/admin/reconciliation-export` 导出零明文 CSV；Thatim 备用上游在已登录的 `ego-browser` 会话下执行 `ego run scripts/sync-thatim-ego.mjs` 导出本地 `data/thatim-orders.json` 后入账核对。

### 前端构建产物同步门禁

只要修改了 `plan2_redeem_service/frontend/src/`、`public/` 或 `index.html`，提交前必须执行：

```powershell
npm --prefix plan2_redeem_service/frontend run typecheck
npm --prefix plan2_redeem_service/frontend test
npm --prefix plan2_redeem_service/frontend run build
```

并将更新后的 `plan2_redeem_service/frontend/dist/` 一并暂存提交，否则本地 `.githooks/pre-commit` 与 CI `Plan 2 Redeem Frontend` 会直接拦截。

## 全量本地验证门禁

每次改动至少运行受影响模块门禁；跨模块或发版前运行全部门禁：

```powershell
# 1. 根目录账本 + 迁移一致性
uv run pytest -q
uv run alembic upgrade head
uv run alembic check

# 2. 方案 1 自动补库
uv run --no-project --with-editable ./plan1_auto_restock --with pytest pytest plan1_auto_restock/tests -q

# 3. 方案 2 后端
.\plan2_redeem_service\.venv\Scripts\python.exe -X utf8 -m pytest plan2_redeem_service\tests -q

# 4. 方案 2 前端
npm --prefix plan2_redeem_service/frontend run typecheck
npm --prefix plan2_redeem_service/frontend test
npm --prefix plan2_redeem_service/frontend run build

# 5. 空白与暂存状态检查
git diff --check
git status -sb
```

## 常见问题排查

- **根目录页面打不开**：确认监听 `127.0.0.1:8018` 且已执行 `alembic upgrade head`；修改静态资源后硬刷新浏览器清除缓存。
- **千牛导入提示缺少字段**：确认导出入口为“已卖出宝贝”，检查 `item_id`、`quantity`、`refund_status`、订单号与付款时间表头映射。
- **利润与预期不一致**：依次核对付款日期范围、退款状态、实付/净额口径、采购成本确认状态与待核对清单，先定位来源层和计算层差异。
- **Windows 桌面脚本闪退**：在 PowerShell 中直接运行 `.\scripts\start-desktop.ps1` 查看具体异常，常见原因为 `uv` 环境未同步、端口冲突或初始密码文件缺失。
- **方案 2 线上报备或回调异常**：先用 `plan2-cloud.ps1 -Action logs -Lines 120` 查脱敏日志；Telegram Web K 失败时核对 `PLAYWRIGHT_BROWSERS_PATH` 是否在 `/home`/`/root` 之外且 `plan2` 用户可读，并确认管理员后台是否需要点击重试报备。
- **方案 2 异步直发单（如 `gpt_pro_100`）上游显示完成但 API 空凭据**：在云端 `.env` 配置 `PLAN2_TG_BOT_DELIVERY_ENABLED=true` 与 `PLAN2_TG_BOT_TARGET=<Bot 的数字 peerId>` 后，后台轮询与管理员手动「查询上游」会自动复用既有 Telegram 会话从上游 Bot 拉取对应单号凭据并完成交付（总览页可查看「TG 机器人自动取号」就绪状态）；若 Telegram 会话掉线或 Bot 改版导致未命中，可在管理后台订单抽屉使用「人工补录凭据并完成（兜底）」直接粘贴凭据落库，无需向 Canboso 重复下单。

## 变更与发布检查清单

- [ ] 已启用 `.githooks`（`git config --get core.hooksPath` 输出 `.githooks`）
- [ ] 明确变更影响的数据表、业务规则和页面/CLI 入口
- [ ] 涉及模型改动已补 Alembic 迁移并通过 `alembic upgrade head && alembic check`
- [ ] 修改方案 2 前端源码时已重新构建并暂存 `frontend/dist/`
- [ ] 所有受影响模块的 `pytest` / `typecheck` / `test` / `build` 全部通过
- [ ] 核对 `git status -sb` 与 `git diff --cached --stat`，确认无临时文件、真实数据或敏感配置
- [ ] 使用 Conventional Commits 提交并推送 `origin master`；涉及方案 2 线上改动先核实工作区已构建 `frontend/dist/`，再执行 `plan2-cloud.ps1 -Action backup` / `deploy` / `health`（异常时用 `-Action rollback` 恢复）
