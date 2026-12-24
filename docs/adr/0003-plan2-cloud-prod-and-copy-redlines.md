# ADR-0003：Plan 2 固定云端生产拓扑与跨端品牌/文案合规红线

- **状态**：Accepted
- **日期**：2026-12-25
- **关联文档**：[AGENTS.md](../../AGENTS.md)、[Plan 2 AGENTS.md](../../plan2_redeem_service/AGENTS.md)、[商品矩阵与文案规范](../sku-and-copy-spec.md)、[Porcelain Studio 视觉规范](../../plan2_redeem_service/frontend/DESIGN_REFERENCE.md)

## 背景（Context）

Plan 2 同时面向零售买家（`/`、`/r/:code`）、商家后台（`/admin/*`）、B2B 代理端（`/agent`）以及淘宝阿奇索 / 16688 / Dot Webhook 实时回调。历史上出现过本地误查 `127.0.0.1`、品牌名拼写不统一、以及上游术语或渠道词混入公开展示文案/主图等隐患。

## 决策（Decision）

1. **唯一生产运行时与安全发布流程**：
   - 线上服务唯一托管在云端 `plan2-prod`（`/opt/plan2_redeem_service`，`plan2-redeem.service` + `caddy.service`），本地禁止启动连接真实上游的 `live` 实例。
   - 所有云端状态检查、日志查看、在线备份、发布与回滚统一在仓库根目录通过 `pwsh -File .\scripts\plan2-cloud.ps1` 执行；发布与回滚前自动排空 `purchasing` 在途单，回滚仅恢复代码与 `frontend/dist` 而不覆盖生产数据库。
2. **跨端主品牌与白标隔离口径（2026-12-15 拍板）**：
   - 全渠道自营主品牌统一拼写为「**遐蝶 AI 源头直供**」（简称「**遐蝶 AI**」，自助提货页「**遐蝶 AI 自助提货**」，代理端「**遐蝶 AI 代理台**」）。
   - 代理白标提货页强制隔离为中性「AI 自助提货中心」（石磨灰 `#18181B`、零紫色与角色立绘泄漏）；既有提货域名 `xiaomaoai.me` 保持技术兼容不变。
   - `gpt_pro_100`（`G43648209`）全渠道统一建议标价 **¥549.99**。
3. **买家端与公开素材合规红线**：
   - 公开主图、详情文案与买家提货页严禁出现上游供应商名（Canboso / FatBunny）、美元成本、内部错误码、灰产黑话、跨平台名称/货号、站外域名或广告法极限词；由 `plan2_redeem_service/tests/test_contract_and_sku_drift.py` 与 `scripts/generate_storefront_pack.py` 提供自动化扫描兜底。

## 影响与护栏（Consequences）

- **收益**：线上排障路径唯一、发布可回滚、品牌口径与代理白标边界清晰、电商平台违禁词风控由机械门禁拦截。
- **约束**：任何前端源码修改必须在提交前同步构建 `plan2_redeem_service/frontend/dist/`；任何新增 SKU 或文案改动必须同步通过 `test_contract_and_sku_drift.py` 校验。
