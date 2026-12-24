# ADR-0002：方案 1 收敛为预购制归档参考，禁止同 SKU 并行实盘

- **状态**：Accepted
- **日期**：2026-12-25
- **关联文档**：[Plan 1 模块说明](../../plan1_auto_restock/README.md)、[维护手册](../maintenance.md)

## 背景（Context）

早期方案 1（`plan1_auto_restock/`）采用“预购囤货”模式，将 Canboso `account` 成品号提前采购入库并上传至 16688 自营卡密库。随着业务转向方案 2（`plan2_redeem_service/`）的“先发兑换码、买家核销时按需采购”链路，并行跑两套系统会造成资金预占用、滞销卡密堆积、16688 重复推卡与上游双扣风险。

## 决策（Decision）

1. **主力业务全面收敛至方案 2**：ChatGPT / Gmail / API / 席位 / 独享整组等所有日常履约统一由 `plan2_redeem_service` 按需核销承接。
2. **方案 1 降级为归档工程参考**：保留 `plan1_auto_restock/` 源码、双库 WAL 隔离设计、幂等意图状态机、价格熔断及全部单元测试（持续由 CI 验证），不再作为默认生产守护进程。
3. **严禁并行实盘**：禁止对已由方案 2 托管的任意 16688 SKU 启动方案 1 `--live --i-confirm-real-spend` 实例。

## 影响与护栏（Consequences）

- **收益**：零预购资金占用、消除跨进程抢库存与重复补卡风险，同时保留可复用的双库保险库与幂等恢复参考实现。
- **约束**：如确有独立未接入方案 2 的纯成品号 SKU 需要试验，必须先核实无 `goods_no` 重叠并执行 `check` 与 `sync-once --dry-run`。
