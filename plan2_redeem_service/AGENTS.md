# Plan 2 子模块专属约定

通用 Git 工程流、防泄密红线、本地验证门禁命令及默认云端路由均遵循仓库根 `../AGENTS.md`，此处仅列出 `plan2_redeem_service/` 专属规则。

## 云端生产拓扑（`plan2-prod`）

- 应用目录：`/opt/plan2_redeem_service`（非 Git 仓库，属主 `plan2:plan2`）
- 虚拟环境：`/opt/plan2_redeem_service/.venv/bin/python`
- 生产数据库与私有目录：`/opt/plan2_redeem_service/data/redeem.sqlite3`、`/opt/plan2_redeem_service/data/private`
- 环境文件：`/opt/plan2_redeem_service/.env`（排查时严禁打印或导出密钥明文）
- Systemd 服务：`plan2-redeem.service`（监听 `127.0.0.1:8000`，由 `caddy.service` 反向代理对外提供 HTTPS）

## 云端运维脚本（务必在仓库根目录执行）

以下所有命令均须在**仓库根目录**执行（避免在 `plan2_redeem_service/` 子目录用 `..\scripts\` 引发路径基准偏差）；写操作须另获明确授权：

- 状态与健康：`pwsh -File .\scripts\plan2-cloud.ps1 -Action status` / `-Action health`
- 最近日志：`pwsh -File .\scripts\plan2-cloud.ps1 -Action logs -Lines 80`
- 在线备份与代码快照：`pwsh -File .\scripts\plan2-cloud.ps1 -Action backup -KeepBackups 10`
- 同步代码与 `frontend/dist/` 并重启验证（内置 `purchasing` 排空与备份）：`pwsh -File .\scripts\plan2-cloud.ps1 -Action deploy -DrainWaitSeconds 20`（仅确认无风险时可加 `-Force`）
- 回滚应用代码与 `frontend/dist/`（不覆盖生产 `redeem.sqlite3`）：`pwsh -File .\scripts\plan2-cloud.ps1 -Action rollback [-BackupName <YYYYMMDDTHHMMSSZ>]`

## 专属业务模块约定

- **渠道自动化（`/admin/automation`）与 16688 降级核验**：阿奇索/16688 库存补卡、SKU 映射、拉单补发与事件流统一走 `/admin/automation`；若 16688 OpenAPI 暂停或返回 `503`/`504` 触发降级放行待补验，须在订单抽屉核实买家收件邮箱（含 `slot` 改邮箱场景）与上游实单状态，涉及争议码时按护栏先人工核验，防重复扣款。
- **代理台（`/agent`）与 Partner API**：B2B 代理端使用独立登录态与 `X-Api-Key` / HMAC 签名鉴权，前端视觉与白标提货页强制隔离（无自营紫色与角色立绘泄漏），详见 `API_CONTRACT.md` 与 `frontend/DESIGN_REFERENCE.md`。
- **Dot 独享号邮件/Webhook 履约**：由 `backend/dot_fulfillment.py` 驱动 SMTP 触发、IMAP 轮询与 `/api/v1/webhooks/dot` 回调，字段与排障口径见 `../docs/dot-exclusive-automation-guide.md`。
- **前端构建产物同步**：修改 `frontend/src/`（非测试文件）、`frontend/public/` 或 `frontend/index.html` 后，必须重跑 `npm --prefix plan2_redeem_service/frontend run build` 并将更新后的 `frontend/dist/` 一并纳入提交（由 `.githooks/pre-commit` 与 CI 强制校验）；修改 `vite.config.*`、`package*.json` 或 `tsconfig*.json` 时，如影响打包输出亦须同步提交 `frontend/dist/`（CI `plan2-frontend-check` 实测构建兜底）。
