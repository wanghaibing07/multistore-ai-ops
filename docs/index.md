# 文档总索引（Diátaxis）

> 返回 [仓库首页](../README.md) · Agent 协作入口见 [AGENTS.md](../AGENTS.md)

本索引按 **Diátaxis** 分类收录本仓库全部受版本控制文档，便于开发、运维与 AI Agent 按任务渐进查阅，避免在长文档中全量检索。

## 入门与环境准备（Tutorials）

| 文档 | 说明 |
| --- | --- |
| [仓库首页（README）](../README.md) | 项目总览、三模块拓扑、本地快速启动与 5 项 CI 门禁一览 |
| [Plan 2 模块说明](../plan2_redeem_service/README.md) | 方案 2 本机 `dry_run` 启动、云端运维入口、代理台与环境变量概览 |
| [Plan 1 模块说明（归档参考）](../plan1_auto_restock/README.md) | 方案 1 预购囤货架构参考、CLI 子命令与双库隔离说明（禁止与方案 2 同 SKU 并行实盘） |

## 操作指南与运行手册（How-to Guides）

| 文档 | 说明 |
| --- | --- |
| [维护手册](maintenance.md) | 目录地图、Git 钩子、Alembic 迁移、核算回归测试、云端部署/备份/回滚与日常排障 |
| [多渠道对账与风控 SOP](reconciliation-and-risk-ops.md) | 已实现利润与现金流双轨公式、加权汇率对账、防双兑铁律、Thatim 同步与每日 5 分钟巡检 |
| [独享整组 × Dot 邮件自动履约指南](dot-exclusive-automation-guide.md) | Dot 邮箱派单、IMAP 轮询与 Webhook 三保险闭环配置与联调排障 |
| [Plan 2 前端浏览器验收测试说明](../plan2_redeem_service/frontend/tests/README.md) | 基于合成 API 回包的真实构建前端验收流程与本地运行方法 |
| [Sourcing Ops Check 运维技能](../.agents/skills/sourcing-ops-check/SKILL.md) | 面向 AI Agent 的 Plan 2 只读巡检、16688 审计、Dot/代理巡检与安全部署门禁 |

## 规范与接口参考（Reference）

| 文档 | 说明 |
| --- | --- |
| [Plan 2 前后端接口契约（v1）](../plan2_redeem_service/API_CONTRACT.md) | 53 个 SKU 常量、状态机枚举及公开/管理/阿奇索/Dot/代理/Partner API 完整定义 |
| [商品矩阵、SKU 映射与多端文案规范](sku-and-copy-spec.md) | 53-SKU 注册表、四类履约链路、紧库存防超卖策略、短标题/话术库与合规红线 |
| [Porcelain Studio 前端视觉与 UX 规范](../plan2_redeem_service/frontend/DESIGN_REFERENCE.md) | 浅色 Porcelain Studio 令牌体系、11 份样式文件地图、表面模式切换与代理/白标视觉隔离 |
| [根目录 Agent 工程规范](../AGENTS.md) | 仓库结构、按任务披露索引、草稿归口、Git 提交/防泄密红线与 4 模块门禁命令 |
| [Plan 2 Agent 专属规范](../plan2_redeem_service/AGENTS.md) | Plan 2 云端拓扑、`plan2-cloud.ps1` 运维、`/admin/automation`、`/agent` 与 `frontend/dist/` 同步 |

## 原理与架构解释（Explanation）

| 文档 | 说明 |
| --- | --- |
| [架构与数据流](architecture.md) | 三模块物理隔离、根目录 20 张表与受限 AI 边界、Plan 1 双库、Plan 2 16 张表与状态机 |

## 架构与经营决策记录（ADR）

| 文档 | 状态 | 决策摘要 |
| --- | --- | --- |
| [ADR 目录与约定](adr/README.md) | 生效 | 决策记录编号、状态流转与写作规范 |
| [ADR-0001：三模块独立 SQLite 分库与零明文桥接](adr/0001-three-module-isolated-databases.md) | Accepted | 根账本、Plan 1、Plan 2 独立环境与数据库，跨模块仅走零卡密明文导出/只读对账 |
| [ADR-0002：方案 1 收敛为归档参考，禁止同 SKU 并行实盘](adr/0002-plan1-archived-reference-only.md) | Accepted | 成品号按需履约统一收口至 Plan 2，保留 Plan 1 源码与测试作参考并禁止同 SKU 双补 |
| [ADR-0003：Plan 2 固定云端生产入口与跨端品牌文案红线](adr/0003-plan2-cloud-prod-and-copy-redlines.md) | Accepted | 固化 `plan2-prod` 唯一实盘入口、排空发布回滚、`瑕蝶 AI` 品牌与合规红线 |
