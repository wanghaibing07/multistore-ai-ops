# DESIGN_REFERENCE — Plan 2 浅色瓷光毛玻璃视觉与文案红线规范

> 返回 [Plan 2 文档](../README.md) · 商品与文案单一事实源见 [商品矩阵与文案规范](../../docs/sku-and-copy-spec.md)
>
> 本文档以当前线上生效样式源码为唯一事实源（`src/styles/zzz-landing.css`、`src/styles/admin-glass.css`、`src/styles/theme.css`、`src/components/BuyerWallpaper.tsx`）。早期暗黑紫霓虹草稿已废弃，任何新页面、新组件或等待态改造严禁回退到暗黑霓虹风格。

## 1. 现行视觉基调：浅色瓷光 / 晨雾毛玻璃（Light Porcelain & Morning-Glow Glass）

买家端（`/` 首页 `.zzz-home`、`/r/:code` 提货详情页 `.buyer-page`）与商家后台（`/admin/*` `.admin-glass-stage`）统一采用**浅色瓷光柔雾毛玻璃**视觉体系：

| 层级 | 买家端（`zzz-landing.css`） | 商家后台（`admin-glass.css`） | 用途与约束 |
| --- | --- | --- | --- |
| 画布底色 | `#F4EEF9` | `#F3EEF9` | 柔雾淡紫底色，壁纸未加载或降级时保证画面通透 |
| 瓷光毛玻璃面 | `--bg: rgba(255, 255, 255, 0.72)`<br>`--panel: rgba(255, 255, 255, 0.62)`<br>`--panel-2: rgba(248, 244, 255, 0.76)` | `--porcelain-bg: rgba(255, 255, 255, 0.62)`<br>`--porcelain-bg-hover: rgba(255, 255, 255, 0.76)`<br>`--porcelain-bg-overlay: rgba(255, 255, 255, 0.86)` | 搭配柔和白光高光边与 `backdrop-filter: blur(...)`，正文区必须具备高不透明度 |
| 主/次/辅文字 | `--ink-1: #1E182B`<br>`--ink-2: #3A3150`<br>`--ink-3: #5A516E`<br>`--ink-4: #7A7090` | `--ink-1: #1E182B`<br>`--ink-2: #3B3250`<br>`--ink-3: #5A516E`<br>`--ink-4: #7B7192` | 深李炭黑墨色系，确保浅色玻璃面板上的高对比可读性 |
| 品牌强调色 | `--accent: #9333EA` / `--accent-2: #EC4899`<br>`--accent-hover: #7E22CE` / `--on-accent: #FFFFFF` | `--accent: #9333EA` / `--accent-2: #EC4899`<br>`--accent-gradient: linear-gradient(108deg, #A855F7 0%, #C946DF 50%, #EC4899 100%)` | 兰花粉紫渐变点睛，用于主 CTA、激活态与焦点边框 |
| 语义状态色 | 成功 `#047857` / 浅绿底 `rgba(220,252,235,0.90)`<br>错误 `#BE123C` / 浅粉底 `rgba(255,228,235,0.90)`<br>警告 `#B45309` / 浅黄底 `rgba(254,243,199,0.92)`<br>信息 `#0369A1` / 浅蓝底 `rgba(224,242,254,0.90)` | 与买家端保持一致（仅底色透明度微调 `0.90–0.92`） | 严禁在浅色玻璃面上复用高亮度暗底霓虹字色（如 `#4DE8A8`、`#FFCC5C`） |

## 2. 关键 CSS 继承陷阱警示（对比度防回归）

`src/styles/theme.css` 的 `:root` 仍保留早期暗底兜底变量（`color-scheme: dark`、`--page: #0b0a10`、`--ink-1: #f4f2fa`），并在 `html, body` 上设置了 `color: var(--ink-1)`：

- **踩坑机理（已于提交 `166433d` 修复）**：CSS 的 `color` 属性向子元素继承的是**计算后的色值**，而不是未求值的自定义属性表达式。如果某个浅色毛玻璃容器只覆写了 `--ink-1: #1e182b`，却漏写 `color: var(--ink-1);`，其内部未单独指定字色的元素会继续继承 `body` 算出来的浅白 `#f4f2fa`，导致**浅白字落在白玻璃卡片上几乎不可见**。
- **强制规范**：
  1. 任何新增浅色根容器、弹窗、抽屉或等待态卡片，必须同时声明 `color-scheme: light;`、覆写 `--ink-1` ~ `--ink-4`、并显式写明 `color: var(--ink-1);`；
  2. 多行凭据展示块（如直登成品号的账号/密码/辅助邮箱）必须使用纵向堆叠容器（如 `.buyer-page .credential-box.stack-sm`，`flex-direction: column; align-items: stretch;`），禁止把长邮箱或密码硬挤在同一水平行导致换行错位或溢出。

## 3. 背景壁纸与自适应降级策略

买家端与后台均使用 `/media/preview.jpg` 静态海报与 `/media/瑕蝶.mp4` 柔光环境壁纸，但**禁止无条件在所有设备强播重视频**：

- **买家端自适应降级（`src/components/BuyerWallpaper.tsx`）**：
  - 满足以下任一受限条件时，默认自动降级为静态海报图，不加载/播放视频与重特效：
    - 系统开启减弱动态效果：`prefers-reduced-motion: reduce`
    - 窄屏或触屏设备：`(max-width: 767px), (pointer: coarse)`
    - 省流或弱网环境：`navigator.connection.saveData` 或 `effectiveType` 为 `slow-2g` / `2g` / `3g`
  - 通过 `localStorage` 键 `plan2_dynamic_wallpaper_v1`（`"on"` / `"off"`）把动态壁纸开关交给用户自主控制。
- **遮罩与可读性**：背景光晕（`.buyer-wallpaper-glow`）和局部羽化遮罩（`.buyer-wallpaper-scrim`）仅负责托起前景卡片，正文可读性不得依赖背景图局部颜色。

## 4. 买家端页面布局与文案红线

- **单屏聚焦，拒绝冗余营销干扰**：
  - 首页（`/`）聚焦“粘贴兑换码或完整链接 → 立即查询”主动作，保持轻量顶栏与清晰卡片层级；
  - 提货页（`/r/:code`）围绕当前订单状态呈现单一核心操作（填邮箱确认 / 查看等待进度 / 复制账号凭据 / 独享提交保修邮箱）；
  - 严禁未经要求在买家端塞入私人微信引流卡片或无关促销弹窗。
- **诚实的状态表达**：
  - 共享车位拉人中、直登号 24h 人工配号中、独享整组待保修确认等异步状态，必须呈现清晰的进行中/等待态提示与预计时间（由后端 `fulfillment.eta_text` 驱动），不得伪装成绿色“已完成”；
  - 异常单（`needs_manual_review`）只向买家展示中性的引导文案（`buyer_notice`），不泄露上游名称、余额不足、限价熔断或 16688 接口状态。
- **直登成品号展示规范**：
  - 凭据区明确区分账号、密码与辅助信息并配一键复制；
  - 给出简洁官方登录入口与首登提示，文案保持中性友好，避免“防呆/防扯皮/后果自负”等商家防御措辞。

## 5. 视觉改动提交前验真清单

凡修改 `plan2_redeem_service/frontend/src/`、`public/` 或 `index.html`：

- [ ] **双端对比度核查**：在浅色毛玻璃卡片上实测正文、次级说明、表单输入、禁用态、凭据块和状态角标的对比度，确认无 `:root` 暗色文字变量穿透。
- [ ] **响应式与降级核查**：至少检查桌面宽屏（如 `1440×900`）与移动端窄屏（如 `390×844`）下的卡片边距、长邮箱折行、按钮换行以及静态壁纸降级效果。
- [ ] **真实状态截图核验**：改动等待态、直登号交付页或后台抽屉时，在本地 `dry_run` 下渲染实际页面并核对视觉效果后再发布。
- [ ] **类型检查与构建产物同步**：在仓库根目录执行以下两条命令，并将更新后的 `plan2_redeem_service/frontend/dist/` 一并提交：
  ```powershell
  npm --prefix plan2_redeem_service/frontend run typecheck
  npm --prefix plan2_redeem_service/frontend run build
  ```
