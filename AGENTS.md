# 仓库级工程与 Git 管理规范（ai-commerce-sourcing-ledger / multistore-ai-ops）

本仓库采用严格的 Git 工程管理，所有子模块统一纳入版本控制、自动化测试与防泄密门禁。

## 仓库结构

- 根目录（`multistore-ai-ops`）：店铺账本与 AI 受限查询工作台（FastAPI + SQLAlchemy + Alembic，依赖由 `pyproject.toml` 与 `uv.lock` 锁定）。
- `plan1_auto_restock/`：16688 自营卡密秒发 + Canboso 低水位自动补库守护进程，保留为归档参考，禁止与方案 2 对同一 SKU 并行跑实盘（`pyproject.toml`、`plan1_auto_restock/`、`tests/`）。
- `plan2_redeem_service/`：自助提货/兑换码与售后履约服务（后端 `backend/` + `tests/` + `pyproject.toml`；前端 `frontend/` 为 React + Vite，构建产物 `frontend/dist/` 由后端同源托管并随源码同步版本化）。
- `scripts/` 核心运维脚本：
  - `scripts/smart_16688_ops.py`：16688 智能货架巡检/补卡/自愈（默认 `--mode audit` 只读，写操作须明确授权后用 `--mode apply`）。
  - `scripts/plan2-cloud.ps1`：Plan 2 云端标准运维入口（状态、健康、日志、备份、部署、回滚，须在仓库根目录执行）。
  - `scripts/plan2_release.py`：由 `plan2-cloud.ps1` 经 stdin 调用的云端分阶段替换与健康校验引擎。
  - `scripts/generate_storefront_pack.py`：依据 `docs/sku-and-copy-spec.md` 生成多平台主图与文案包并执行违禁词扫描。

## 按任务渐进披露索引

| 任务类型 | 优先查阅入口 |
| --- | --- |
| 全仓文档与决策索引 | `docs/index.md`、`docs/adr/README.md` |
| 系统架构、数据模型与模块边界 | `docs/architecture.md` |
| 日常巡检、排障、备份、部署与回滚 SOP | `docs/maintenance.md`、`.agents/skills/sourcing-ops-check/SKILL.md` |
| Plan 2 云端拓扑、后台自动化、代理台与前端同步约定 | `plan2_redeem_service/AGENTS.md` |
| Plan 2 公开/管理/代理/阿奇索/Dot 接口契约 | `plan2_redeem_service/API_CONTRACT.md` |
| Plan 2 前端 Porcelain Studio 视觉与白标隔离规范 | `plan2_redeem_service/frontend/DESIGN_REFERENCE.md` |
| 53-SKU 注册表、16688/淘宝文案与违禁词红线 | `docs/sku-and-copy-spec.md` |
| 多渠道加权汇率对账、现金流与风控操作 | `docs/reconciliation-and-risk-ops.md` |
| Dot 独享号邮件/IMAP/Webhook 自动履约方案 | `docs/dot-exclusive-automation-guide.md` |

## 本地会话状态卡与草稿归口

- 新会话涉及线上业务状态、上游渠道（Canboso / 4 号）现状、SKU 上下架或未决跟进事项时，**启动时先读取 `.local_data/session-context.md`**（若存在）快速对齐背景；历史记录仅作线索，执行决策仍以实时线上核验为准。
- 每次重大上线、SKU/上游策略变更或长任务收尾时，直接覆盖更新 `.local_data/session-context.md`（控制在 50 行以内）。
- `.local_data/session-context.md` 属本地运行态文件，已被 `.gitignore` 与 `.githooks/pre-commit` 禁止入库；**严禁提交到 Git，且本地也不得写入密钥、Token、真实 IP 或买家敏感明文**。
- 所有临时草稿、抓取样本、实验脚本与排查日志统一归口到 `.local_data/work/YYYY-MM-DD-<slug>/`，**禁止**在仓库根目录创建 `.tmp_*`、`*.tmp` 或 `work/`。

## 云端生产环境与默认运维入口（强制默认）

- `plan2_redeem_service` 的固定生产服务运行在云端主机（SSH 别名 `plan2-prod`，由本机 `~/.ssh/config` 解析；严禁将真实 IP、私钥、`.env` 或管理员 Token 写入任何版本化文件）。
- **默认操作路由**：凡涉及 Plan 2 线上报错、服务状态、日志、真实订单/兑换码数据库排查、重启或发布验证，**默认直接通过 `plan2-prod` 在云端排查**，不要误查本地 `127.0.0.1` 或本地 `data/redeem.sqlite3`（仅在用户明确要求本地 `dry_run` 调试时使用本地实例）。
- **本地与云端职责分工**：本地工作区负责改代码、跑测试/类型检查/构建门禁；生产写操作（部署、回滚、改库、补卡/发码、重启）须另获明确授权，统一在仓库根目录调用 `pwsh -File .\scripts\plan2-cloud.ps1` 或按 `plan2_redeem_service/AGENTS.md` 与 `.agents/skills/sourcing-ops-check/SKILL.md` 执行。
- 严禁在本地另起连接真实上游的 `live` 实例，避免与云端后台轮询和 webhook 冲突。

## 严格 Git 工程流（强制执行）

1. **先启用仓库内建钩子**：在新环境或重新克隆后立即执行：
   ```powershell
   git config core.hooksPath .githooks
   ```
   严禁使用 `--no-verify` 绕过 `.githooks/pre-commit`。
2. **每次改动的标准闭环**：
   - 修改代码/配置后，必须运行所有受影响模块的测试、类型检查与构建门禁。
   - 若修改了 `plan2_redeem_service/frontend/` 下源码、HTML 或 `public/` 资源，提交前必须重新执行 `npm run build`，将更新后的 `frontend/dist/` 一并提交，避免前后端产物脱节。
   - 提交前核对 `git status -sb` 与 `git diff --cached --stat`，确保工作区无遗漏未追踪源码、无临时脚本/截图、无敏感文件。
   - 使用 Conventional Commits 提交，且单次提交只包含单一清晰主题：
     `<type>(<scope>): <summary>`
     - `type`：`feat` | `fix` | `refactor` | `chore` | `docs` | `test` | `ci`
     - `scope`：`root` | `plan1` | `plan2` | `docs` | `scripts` | `git` | `ci`（按实际受影响模块填写）
   - **授权后提交并推送远端**：获明确提交/推送授权后，在完成门禁检查后于同轮提交并执行 `git push origin <当前分支>`（默认 `origin master`），最后确认 `git status -sb` 干净且与远端同步。
3. **历史与分支安全**：
   - 严禁对共享分支（`master`/`main`）执行 `git push --force`、`git reset --hard` 等改写已推送历史的操作。
   - 生产环境前端与对外接口不得保留 demo / mock / 演练快捷入口或测试后门（脚本级安全护栏 `dry_run` 与单测 Mock 仅限受控测试与运维防误扣费使用）。

## 敏感数据与防泄密红线

- 以下内容**严禁**进入任何版本化文件（包括 `README.md`、示例配置、源码和测试用例）：
  - 真实 API Key / Secret（16688 `APP_ID`/`SECRET`、Canboso `tgb_*`、大模型密钥等）
  - SMTP 授权码、管理员 Token、私钥/证书（`*.pem`/`*.key`）
  - 真实个人邮箱、商户号、真实订单号/卡密/钱包余额明细
  - 运行期数据库、本地草稿与导出文件（`.env`、`*.local.yaml`、`*.db`、`*.sqlite*`、`data/`、`.local_data/`、`exports/`、`private/`、`outputs/`、`evidence/`、`.finesse/`、`.codex-attachments/`、`work/`、`.tmp_*`、`*.tmp`）
- 真实凭证仅存放在本地被 `.gitignore` 忽略的 `.env` 和子模块 `config.local.yaml` 中；版本库只保留脱敏后的 `.env.example` 与子模块 `config.example.yaml`。

## 本地验证门禁命令

- **根目录（`multistore-ai-ops`）**：
  ```powershell
  uv run pytest -q
  uv run alembic upgrade head
  uv run alembic check
  ```
- **方案 1（`plan1_auto_restock/`）**：
  ```powershell
  uv run --no-project --with-editable ./plan1_auto_restock --with pytest pytest plan1_auto_restock/tests -q
  ```
- **方案 2 后端（`plan2_redeem_service/`）**：
  ```powershell
  .\plan2_redeem_service\.venv\Scripts\python.exe -X utf8 -m pytest plan2_redeem_service\tests -q
  ```
- **方案 2 前端（`plan2_redeem_service/frontend/`）**：
  ```powershell
  npm --prefix plan2_redeem_service/frontend run typecheck
  npm --prefix plan2_redeem_service/frontend test
  npm --prefix plan2_redeem_service/frontend run build
  ```
