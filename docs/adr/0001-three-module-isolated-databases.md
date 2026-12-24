# ADR-0001：三模块独立 SQLite 分库与零明文桥接

- **状态**：Accepted
- **日期**：2026-12-25
- **关联文档**：[架构与数据流](../architecture.md)、[多渠道对账与风控 SOP](../reconciliation-and-risk-ops.md)

## 背景（Context）

本仓库同时承载三类职责差异显著的系统：本机经营账本与受限 AI 问账（`app/`）、历史预购补库守护进程（`plan1_auto_restock/`）以及公网 7×24 运行的自助提货与代理分销服务（`plan2_redeem_service/`）。若强行合并为单一数据库与单一运行时，会带来三类风险：公网履约服务暴露经营财务账本、卡密明文污染对账统计表、单模块迁移或写锁阻塞其余模块。

## 决策（Decision）

1. **物理分库与独立运行环境**：
   - 根目录账本使用独立 `uv` 环境与主 SQLite 库（20 张表，Alembic 13 份迁移，`BEGIN IMMEDIATE` 串行写）。
   - 方案 1 维持 `ledger.db`（6 张普通对账表）与 `secrets_vault.db`（1 张卡密保险库表）双 WAL 隔离。
   - 方案 2 在云端独立虚拟环境运行单进程 Uvicorn + `redeem.sqlite3`（16 张表，WAL + CAS 状态机）。
2. **跨模块仅通过零明文契约桥接**：
   - 方案 1 通过 `export-csv` 仅从 `ledger.db` 导出零卡密明文 CSV。
   - 方案 2 通过 `GET /api/v1/admin/reconciliation-export` 输出脱敏采购对账记录供根目录 `app/upstream_sync.py` 消费。
   - 严禁跨模块直接挂载或读写另一模块的 SQLite 文件。

## 影响与护栏（Consequences）

- **收益**：故障域、凭据域和部署节奏完全解耦；根目录可在无公网暴露前提下完成财务核算与报税辅助。
- **约束**：每个模块各自维护独立的测试门禁（根目录、Plan 1、Plan 2 后端、Plan 2 前端），跨模块数据同步需通过显式接口或导出文件并对账复核。
