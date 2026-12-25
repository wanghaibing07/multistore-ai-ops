# DESIGN_REFERENCE — Plan 2 Porcelain Studio（瓷白工坊）视觉与 UX 规范

> 返回 [Plan 2 文档](../README.md) · [文档总索引](../../docs/index.md) · 商品与文案单一事实源见 [商品矩阵与文案规范](../../docs/sku-and-copy-spec.md) · 品牌与隔离决策见 [ADR-0003](../../docs/adr/0003-plan2-cloud-prod-and-copy-redlines.md)
>
> 本文档以当前生效的前端设计令牌与样式源码为唯一事实源（`src/styles/design-tokens.css`、`src/styles/theme.css`、`src/styles/agent-portal.css`、`src/styles/redeem.css`、`src/components/BuyerWallpaper.tsx`）。早期暗黑紫霓虹风格已彻底淘汰，任何页面、弹窗或等待态改造严禁回退到暗黑风格。

## 1. 现行视觉体系：Porcelain Studio（瓷白工坊 · Light-First）

前端已全面迁移至 **Porcelain Studio（Light-First）** 四层瓷白表面体系（`L0 Canvas → L1 Shell/Rail → L2 Solid Card → L3 Popover/Overlay`），`:root` 全局声明 `color-scheme: light`，使用实体纯白卡片搭配极细发丝描边（Hairline Stroke）与轻量阴影（Whisper Elevation），摒弃模糊背景正文卡片与高饱和渐变喧宾夺主。

### 1.1 全局基础令牌（`src/styles/design-tokens.css`）

| 维度 | 核心令牌与色值 | 约束说明 |
| --- | --- | --- |
| **L0 角色画布** | 自营买家 `--surface-canvas: #F6F5FA`<br>商家后台 `--surface-canvas-admin: #F6F6F9`<br>B2B 代理台 `--surface-canvas-agent: #F5F7FA`<br>代理白标页 `--surface-canvas-whitelabel: #F6F7F8` | 按路由/身份严格区分底色，未加载壁纸或处于简洁表面时保持通透 |
| **L1–L3 瓷白表面** | 侧栏 `--surface-rail: #FAFAFC` · 下沉槽 `--surface-sunken: #F2F3F7`<br>实体卡片 `--surface-card: #FFFFFF` · 浮层 `--surface-popover: rgba(255, 255, 255, 0.96)` | 管理端与代理端采用实体纯白卡片（Zero blurred content cards），仅遮罩层/命令面板使用轻度 `backdrop-filter` |
| **WCAG AAA 文字阶梯** | 主字 `--text-primary: #111827` · 次字 `--text-secondary: #4B5563`<br>辅字 `--text-muted: #6B7280` · 弱字 `--text-subtle: #9CA3AF` | 确保在浅瓷底与白卡片上达到高对比度可读性 |
| **四档圆角与网格** | 4px 基准空间阶梯（`--space-0` ~ `--space-11`）<br>四档圆角 `--radius-xs: 6px` / `sm: 8px` / `md: 12px` / `lg: 16px` / `pill: 9999px` | 统一对齐输入控件、卡片、弹窗与胶囊角标 |
| **语义状态色** | 成功 `--tone-success: #047857`（底 `#ECFDF5`）<br>警告 `--tone-warn: #B45309`（底 `#FFFBEB`）<br>错误 `--tone-danger: #BE123C`（底 `#FFF1F2`）<br>信息 `--tone-info: #1D4ED8`（底 `#EFF6FF`） | 严禁复用早期暗底高饱和霓虹字色（如 `#4DE8A8`、`#FFCC5C`） |

### 1.2 三套角色强调色与强视觉隔离（硬性红线）

| 业务域 | 容器选择器 | 画布底色 | 强调色令牌 | Favicon 模式 (`useDocumentFavicon`) | 强制隔离要求 |
| --- | --- | --- | --- | --- | --- |
| **自营买家与商家后台** | `.pickup-home`、`.buyer-page.redeem-branded`、`.admin-glass-stage` | `#F6F5FA` / `#F6F6F9` | Deep Iris `--brand-iris: #5B35B5`（Hover `#4A289B`） | `"castorice"` | 呈现「瑕蝶 AI」自营体系；首页与自营提货页可启用可切换环境壁纸 |
| **B2B 代理分销工作台（`/agent`）** | `.admin-glass-stage.agent-portal-stage` | `#F5F7FA` | Slate-Blue `--brand-blue: #2563EB`（Hover `#1D4ED8`） | `"agent"` | 纯 SaaS 蓝瓷风格，**零紫色令牌泄漏、零二次元角色立绘/视频壁纸** |
| **代理白标提货页（`/r/:code`）** | `.buyer-page.redeem-page.is-whitelabel` | `#F6F7F8` | Graphite `--brand-graphite: #18181B`（Hover `#27272A`） | `"whitelabel"` | 纯中性「AI 自助提货中心」，剥离自营品牌名、紫色选中态与角色背景 |

## 2. 样式文件架构地图（`src/styles/`，共 11 份）

### 2.1 全局入口加载（`src/main.tsx` 按顺序导入）

| 文件 | 职责 |
| --- | --- |
| `src/styles/design-tokens.css` | Porcelain Studio 统一设计令牌（空间、圆角、四层表面、文字阶梯、三套角色强调色、语义色与排版） |
| `src/styles/theme.css` | Light-First 全局基础元件、兼容变量别名（`--page` / `--bg` / `--ink-*` 映射至 Porcelain 令牌）与通用布局 |
| `src/styles/zzz-landing.css` | 买家端背景壁纸舞台、`/r/:code` 浅瓷详情表面与 `.buyer-page.is-whitelabel` 白标隔离样式 |
| `src/styles/ui-primitives.css` | 角色感知选区（`::selection`）、焦点环（`--porcelain-focus-ring`）与 Sonner / Floating UI / NumberFlow 基础样式 |

### 2.2 按页面与功能域拆分的样式表

| 文件 | 职责 |
| --- | --- |
| `src/styles/home.css` | 自营买家首页 `/`（`.pickup-home`）提货入口与引导区布局 |
| `src/styles/redeem.css` | 买家提货详情页 `/r/:code`（`.buyer-page.redeem-page`）、白标底色切换与直登号 3 步交付卡（Porcelain Vault） |
| `src/styles/waiting-stage.css` | 家庭组排队进组等待态（`.family-wait`）进度条、预期说明与操作按钮排版 |
| `src/styles/admin-glass.css` | 商家后台主外壳（`.admin-glass-stage`）、导航栏、概览/订单表与详情抽屉 |
| `src/styles/admin-ops-pages.css` | 商家运营子页（制码、渠道自动化、代理管理、设置页）的齐平页头与瓷白表单卡片 |
| `src/styles/admin-ui-primitives.css` | 后台高阶交互元件（`cmdk` 命令面板、`react-day-picker v10` 日期选择器、TanStack Table v9、Popover） |
| `src/styles/agent-portal.css` | B2B 代理端 `/agent`（`.admin-glass-stage.agent-portal-stage`）专属 Slate-Blue 令牌覆写与布局 |

## 3. Light-First 对比度与容器防回归规则

当前 `design-tokens.css` 与 `theme.css` 已移除历史暗底 `:root` 兜底，默认全局生效 `color-scheme: light`。为防止第三方弹窗、Portal 浮层或跨角色覆写引发对比度退化，仍须遵守以下规则：

1. **显式声明浅色上下文**：任何新增根容器、Portal 弹窗（如 `cmdk`、日期选择器、抽屉）和独立表单区，须显式声明 `color-scheme: light;` 与 `color: var(--text-primary, #111827);`，避免继承未预期字色。
2. **角色变量不出边界**：代理台只使用 `agent-portal.css` 内覆写的 `--accent` / `--brand-blue`；白标页只使用 `.is-whitelabel` 覆写的 `--brand-graphite`，禁止在通用组件中硬编码紫色 HEX。
3. **多行凭据纵向堆叠**：直登成品号/API 密钥/2FA 等长字段展示块必须使用纵向堆叠容器（`flex-direction: column; align-items: stretch; overflow-wrap: anywhere;`），配合一键复制，禁止单行硬挤导致溢出或截断。

## 4. 表面模式切换与壁纸自适应降级（`src/components/BuyerWallpaper.tsx`）

自营买家页与支持主题切换的工作台提供三档表面模式，由 `useWorkspaceSurfaceMode()` 统一持久化与跨标签页同步：

- **表面模式枚举**：`WorkspaceSurfaceMode = "vivid-dynamic" | "vivid-static" | "clean"`，持久化键为 `localStorage["plan2_workspace_surface_v2"]`（默认 `"vivid-dynamic"`，自定义同步事件 `plan2:workspace-surface-change`）。
  - `vivid-dynamic`：启用环境视频壁纸（资源路径 `/media/%E7%91%95%E8%9D%B6.mp4`，静态海报 `/media/preview.jpg`）与轻量环境光效（受限环境自动降级）。
  - `vivid-static`：仅显示静态海报底图，不加载/播放视频。
  - `clean`：纯瓷白无背景图工作面，聚焦信息密度与读写效率。
- **买家端动态壁纸独立偏好**：`localStorage["plan2_dynamic_wallpaper_v1"]`（`"on"` / `"off"`，事件 `plan2:wallpaper-pref-change`），允许买家自主切换。
- **受限环境自动降级**：满足以下任一条件时自动降级为静态底图，不强制播放视频与重特效：
  - `prefers-reduced-motion: reduce`
  - 窄屏或触屏设备：`(max-width: 767px), (pointer: coarse)`
  - 省流或弱网环境：`navigator.connection.saveData` 或 `effectiveType` 属于 `slow-2g` / `2g` / `3g`
- **隔离约束**：B2B 代理台（`/agent`）与代理白标提货页（`.is-whitelabel`）绝不渲染自营角色视频或立绘海报。

## 5. 买家端页面布局与文案红线

- **单屏聚焦，拒绝冗余营销干扰**：
  - 首页（`/`）聚焦“粘贴兑换码或完整链接 → 立即查询”主动作，保持轻量顶栏与清晰卡片层级；
  - 提货页（`/r/:code`）围绕当前订单状态呈现单一核心操作（填邮箱确认 / 查看等待进度 / 复制账号凭据 / 独享提交保修邮箱）；
  - 严禁未经要求在买家端塞入私人微信引流卡片或无关促销弹窗。
- **诚实的状态表达**：
  - 共享车位拉人中、直登号 24h 人工配号中、独享整组待保修确认等异步状态，必须呈现清晰的进行中/等待态提示与预计时间（由后端 `fulfillment.eta_text` 驱动），不得伪装成绿色“已完成”；
  - 异常单（`needs_manual_review`）只向买家展示中性的引导文案（`buyer_notice`），不泄露上游名称、余额不足、限价熔断或 16688 接口状态。
- **直登成品号展示规范**：
  - 凭据区明确区分账号、密码与辅助信息并配一键复制；
  - 给出简洁官方登录入口与首登提示，文案保持中性友好，避免商家对抗或推责式措辞。

## 6. 前端改动提交前验真清单

凡修改 `plan2_redeem_service/frontend/src/`、`public/` 或 `index.html`：

- [ ] **三角色隔离核查**：确认自营页（Deep Iris）、代理台（Slate-Blue，零紫色/零角色图）与白标页（Graphite，中性文案与图标）互不串色、互不漏品牌。
- [ ] **对比度与长字段折行核查**：核对正文、次级说明、表单输入、凭据块与状态角标对比度；检查桌面宽屏（`1440×900`）与移动端窄屏（`390×844`）折行及静态降级效果。
- [ ] **真实状态截图核验**：改动等待态、直登号交付页或后台抽屉时，在本地 `dry_run` 下渲染实际页面并核对视觉效果后再发布。
- [ ] **类型检查、单测与构建产物同步**：在仓库根目录执行以下命令，并将更新后的 `plan2_redeem_service/frontend/dist/` 一并提交（`vite.config.ts` 已固定 `cacheDir` 到前端目录内，运行测试不得在仓库根目录生成 `node_modules/`）：
  ```powershell
  npm --prefix plan2_redeem_service/frontend run typecheck
  npm --prefix plan2_redeem_service/frontend test
  npm --prefix plan2_redeem_service/frontend run build
  ```
