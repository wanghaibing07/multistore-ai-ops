# 架构与经营决策记录（ADR）

> 返回 [文档总索引](../index.md) · [架构与数据流](../architecture.md)

本目录以轻量 Architecture Decision Records（ADR）沉淀跨模块架构边界与长期经营红线，避免关键决策散落在临时对话或零散章节中导致漂移。

## 决策列表

| 编号 | 决策标题 | 状态 | 生效日期 | 关联模块 |
| --- | --- | --- | --- | --- |
| [0001](0001-three-module-isolated-databases.md) | 三模块独立 SQLite 分库与零明文桥接 | Accepted | 2026-12-25 | `app/`、`plan1_auto_restock/`、`plan2_redeem_service/` |
| [0002](0002-plan1-archived-reference-only.md) | 方案 1 收敛为预购制归档参考，禁止同 SKU 并行实盘 | Accepted | 2026-12-25 | `plan1_auto_restock/`、`plan2_redeem_service/` |
| [0003](0003-plan2-cloud-prod-and-copy-redlines.md) | Plan 2 固定云端生产拓扑与跨端品牌/文案合规红线 | Accepted | 2026-12-25 | `plan2_redeem_service/`、`docs/`、`scripts/` |

## 记录规范

1. 新决策按四位顺序编号（`0004-short-slug.md`），并在本表补充索引。
2. 每篇 ADR 控制在一页内，包含 **背景（Context）**、**决策（Decision）**、**影响与护栏（Consequences）** 三部分。
3. 严禁在 ADR 中写入任何真实密钥、Token、IP、买家明文或上游凭据。
