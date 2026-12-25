# NoteAI Design System

**版本**: 2.1（与 `webui/css/variables.css` 实际令牌对齐）
**风格**: Tolaria / Obsidian 取向的现代简约扁平风（中性色阶 + 单一强调色 + 发丝分隔线）
**主题**: `Light` / `Dark` / `Paper` 三种基础主题，支持「跟随系统」（`theme_preference = "system"`，落到 HTML 根节点的 `data-theme` 为上述三种之一）
**强调色覆盖**: `data-accent` 支持 6 个指定色 + 默认主题色（共 7 个选项，只改交互主色不改底色）

> **单一事实源说明**：色值、圆角、阴影、字体变量以 [`webui/css/variables.css`](../webui/css/variables.css) 为准。本文件列出的是当前 CSS 里的**真实变量与数值**，不再使用过时的 4px 圆角、全站禁阴影或旧 Paper 青绿色等历史设定。

---

## 1. 设计原则（按当前实现）

| 原则 | 当前实现约定 |
|------|-------------|
| **中性底色 + 单强调色** | 底色为中性灰/白/暖纸色；交互强调只落在 `--primary` 一族（`--primary` / `--primary-dark` / `--primary-light` / `--primary-hover`） |
| **发丝分隔线** | `--border` 与 `--divider` 使用半透明 `rgba(..., 0.06~0.1)` 发丝线，不用生硬实色网格 |
| **卡片扁平，浮层有影** | 普通卡片 `--card-shadow: none` 靠底色阶差与边框分层；下拉/弹窗等浮层使用 `--shadow-popover`、`--shadow-modal`；键盘聚焦使用 `--focus-ring` |
| **圆角中等偏小，分级使用** | 卡片 `--card-radius: 10px`，按钮 `--btn-radius: 7px`，输入框 `--input-radius: 8px`（不再全局统一 4px） |
| **无毛玻璃、无发光堆砌** | `--glass-blur: none`，未使用 `backdrop-filter` 模糊；`--glow-cyan` / `--glow-purple` 保持 `transparent` |
| **强调色只覆盖交互层** | `[data-accent="..."]` 只覆盖 `--primary*`、`--switch-active`、`--color-file`、部分图谱/链接色等，不覆盖 `--bg` / `--surface` 底色 |

---

## 2. 三套基础主题令牌（取自 `variables.css`）

### 2.1 Dark（`:root` 默认与 `[data-theme="dark"]`）

| 变量 | 值 | 用途 |
|------|----|------|
| `--bg` | `#16181a` | 主背景 / 正文区（`--article-bg` 同值） |
| `--sidebar-bg` | `#1a1c1e` | 侧栏背景 |
| `--surface` | `#222528` | 卡片 / 面板 / 控件底 |
| `--surface-hover` | `rgba(255,255,255,0.055)` | 悬浮底 |
| `--surface-active` | `rgba(255,255,255,0.085)` | 激活底 |
| `--text` | `#e6e7e9` | 主文本 |
| `--text-secondary` | `#c3c6ca` | 次级文本 |
| `--text-muted` | `#8b8f94` | 辅助文本 |
| `--primary` | `#5b9dff` | 默认强调色（亮蓝） |
| `--primary-dark` | `#4a8ce8` | 按下/悬停深色 |
| `--primary-light` | `rgba(91,157,255,0.13)` | 强调浅底 |
| `--primary-hover` | `rgba(91,157,255,0.2)` | 强调悬浮底 |
| `--border` | `rgba(255,255,255,0.085)` | 边框 |
| `--on-primary` | `#ffffff` | 主色按钮上的文字 |
| `--card-shadow` | `none` | 卡片阴影 |
| `--glass-blur` | `none` | 玻璃模糊 |

### 2.2 Light（`[data-theme="light"]`）

| 变量 | 值 | 用途 |
|------|----|------|
| `--bg` | `#ffffff` | 主背景 / 文章背景（`--article-bg: #ffffff`） |
| `--sidebar-bg` | `#f7f8f8` | 侧栏背景 |
| `--surface` | `#f2f3f4` | 面板 / 控件底 |
| `--surface-hover` | `rgba(20,24,28,0.045)` | 悬浮底 |
| `--surface-active` | `rgba(20,24,28,0.07)` | 激活底 |
| `--text` | `#1f2328` | 主文本 |
| `--text-secondary` | `#42474d` | 次级文本 |
| `--text-muted` | `#6b7076` | 辅助文本 |
| `--primary` | `#2f6feb` | 默认强调色（蓝） |
| `--primary-dark` | `#2559c9` | 深色态 |
| `--primary-light` | `rgba(47,111,235,0.08)` | 强调浅底 |
| `--primary-hover` | `rgba(47,111,235,0.14)` | 强调悬浮底 |
| `--border` | `rgba(20,24,28,0.09)` | 边框 |
| `--on-primary` | `#ffffff` | 主色按钮文字 |

### 2.3 Paper（`[data-theme="paper"]` · 暖纸色 + 暖赤陶强调色）

| 变量 | 值 | 用途 |
|------|----|------|
| `--bg` | `#f8f3ea` | 主背景（暖米色） |
| `--sidebar-bg` | `#f2ece1` | 侧栏背景 |
| `--surface` | `#fbf7f0` | 卡片/面板（`--article-bg` 同为 `#fbf7f0`） |
| `--surface-hover` | `rgba(61,48,35,0.045)` | 悬浮底 |
| `--surface-active` | `rgba(61,48,35,0.07)` | 激活底 |
| `--text` | `#1d1a17` | 主文本 |
| `--text-secondary` | `#4a423a` | 次级文本 |
| `--text-muted` | `#7a7166` | 辅助文本 |
| `--primary` | `#a85a3a` | 默认强调色（暖赤陶 / 赭红棕，**注意已不是旧文档的青绿**） |
| `--primary-dark` | `#8a4629` | 深色态 |
| `--primary-light` | `rgba(168,90,58,0.1)` | 强调浅底 |
| `--primary-hover` | `rgba(168,90,58,0.16)` | 强调悬浮底 |
| `--border` | `rgba(61,48,35,0.1)` | 边框 |
| `--on-primary` | `#ffffff` | 主色按钮文字 |

### 2.4 跟随系统（`theme_preference = "system"`）

- 偏好设置里可选浅色 / 深色 / 纸张 / 跟随系统（`config.app_config` 同时有 `theme` 与 `theme_preference` 字段，`theme.ts` 负责应用）。
- 开启「跟随系统」时 JS 解析系统亮暗并把根节点 `data-theme` 设为 `light` 或 `dark`（CSS 中没有单独的 `[data-theme="system"]` 分支）。

---

## 3. 强调色预设（`data-accent` · 7 个选项）

存储键为 `Storage.KEYS.ACCENT_COLOR`，合法值见 `theme.ts` 的 `ACCENT_VALUES = {'theme','blue','rust','teal','plum','olive','rose'}`：

| 选项值 | 说明 / `--primary` 色值 | 备注 |
|--------|------------------------|------|
| `theme`（默认） | 跟随主题默认 `--primary`（Dark `#5b9dff` / Light `#2f6feb` / Paper `#a85a3a`） | 移除 `data-accent` 属性 |
| `blue` | `#2f6feb`（`--primary-dark: #2559c9`） | 蓝 |
| `rust` | `#a85a3a`（`--primary-dark: #8a4629`） | 锈红（与 Paper 默认色一致） |
| `teal` | `#0d7c77`（`--primary-dark: #0a6360`） | 青绿 |
| `plum` | `#7c5a8a`（`--primary-dark: #63466f`） | 梅紫 |
| `olive` | `#5f7a4f`（`--primary-dark: #4c6340`） | 橄榄绿 |
| `rose` | `#a8546b`（`--primary-dark: #8c4356`） | 玫瑰红 |

> README 说的「七套强调色」指的是这 7 个**选项**（含主题默认色），`data-accent` 指定色本身是 6 种。

---

## 4. 间距规范（4px 节奏指导值）

**注意**：当前 `variables.css` **没有定义 `--space-1` ~ `--space-6` 这组 CSS 变量**。下表是组件内边距/间距设计时的 4px 网格建议值，写 CSS 时直接写 px 或复用布局变量（如 `--column-header-height: 40px`、`--titlebar-height`、`--statusbar-height: 26px`），不要引用不存在的 `var(--space-*)`：

| 节奏 | 建议像素 | 常见用途 |
|------|----------|----------|
| 紧凑 | 4px | 图标与文字间距、紧凑列表内边距 |
| 小 | 8px | 按钮内边距、小控件间距 |
| 中 | 12px | 栏目标题水平内边距（`--column-header-padding-x: 12px`）、列表行间距 |
| 标准 | 16px | 卡片内边距、常规表单间距 |
| 宽松 | 24px | 区块分隔、大卡片内边距 |

---

## 5. 圆角、边框与阴影规范（真实令牌）

| 类别 | 令牌与实际值 |
|------|-------------|
| 卡片圆角 | `--card-radius: 10px` |
| 按钮圆角 | `--btn-radius: 7px` |
| 输入框圆角 | `--input-radius: 8px` |
| 边框 | `1px solid var(--border)`（半透明发丝线） |
| 普通卡片阴影 | `var(--card-shadow)` = `none` |
| 浮层/菜单阴影 | `var(--shadow-popover)`（Dark: `0 10px 30px rgba(0,0,0,0.45), 0 1px 2px rgba(0,0,0,0.3)`；Light 用低透明度暗色） |
| 模态框阴影 | `var(--shadow-modal)`（如 `0 24px 60px ...`） |
| 键盘焦点 | `var(--focus-ring)`（如 `0 0 0 3px rgba(91,157,255,0.25)`），不要用 `outline: none` 后不给焦点替代样式 |

> 实现现状：代码里还有少量 `inset` 选中条阴影（如左侧 `inset 2px 0 var(--primary)`）和极轻的局部阴影，属于当前已接受样式，不要为了追求旧版「绝对零 box-shadow」强行删掉可用性焦点态。

---

## 6. 状态色与功能色

### 6.1 状态色（`variables.css` 真实值）

| 变量 | Dark | Light | Paper |
|------|------|-------|-------|
| `--success` | `#52b788` | `#2f8f68` | `#2f7a55` |
| `--warning` | `#e0a63e` | `#b57716` | `#a85a3a` |
| `--error` | `#e5645c` | `#d0453f` | `#bf3a34` |

### 6.2 功能色与图谱色（Dark 默认参考）

| 用途 | 令牌 | Dark 默认色 |
|------|------|-------------|
| 文件节点 / 入链 | `--color-file` / `--color-link-incoming` | `#5b9dff` |
| 主题节点 / 待确认 | `--color-topic` / `--color-pending` | `#d9a441` |
| 标签 / 已确认 | `--color-tag` / `--color-confirmed` | `#57b894` |
| 变更标记 / 出链 | `--color-change` / `--color-link-outgoing` | `#a78bfa` |
| 危险操作 / 错误 | `--color-danger` / `--color-danger-text` / `--color-close` | `#e5645c` |

---

## 7. 字体与缩放

- 字号缩放通过根节点 `font-size` + `--font-scale` 计算实现（`theme.ts` 同步设置 `--font-scale`），**不使用 `transform: scale`**（避免 Retina 屏幕文字糊化）：

| 档位（`font_size` 配置） | 根节点 `font-size` | `--font-scale` |
|--------------------------|--------------------|----------------|
| 小（`small`，默认） | `14px` | `1` |
| 中（`medium`） | `16px` | `1.143` |
| 大（`large`） | `18px` | `1.286` |

- 字体族变量：`--sidebar-font-family`（侧栏）、`--preview-font-family`（正文预览）；排版细节支持按角色覆盖（`typography` 配置）：`--typo-h1-*`、`--typo-h2-*`、`--typo-h3-*`、`--typo-body-*`、`--typo-quote-*`（字体族/字重/字形，如 H1 默认衬线 `Songti SC` 700、正文默认无衬线 400）。
- CLI 输出呈现遵循 PRD §5.3：统一阅读字号、不靠突兀大字号做层级；`Final` 默认展开置顶，`Reasoning` 与 `Tools` 作为折叠收据排在其后。

---

## 8. 动效规范

`variables.css` 当前未定义 `--duration-*` CSS 变量，以下为动效写作指导值：

- 建议时长：快速反馈 `100–120ms`，悬浮/聚焦 `150ms`，面板展开/收起 `200–250ms`；缓动用常规 ease / `cubic-bezier(0.4, 0, 0.2, 1)` 即可。
- 允许：透明度、位移（translate）、缩放（scale，仅小范围微交互）、背景/边框颜色过渡。
- 禁用/不使用：发光呼吸脉动（`--glow-*` 已设为 `transparent`）、复杂入场动画、3D 翻转、毛玻璃模糊（`--glass-blur: none`，代码中无 `backdrop-filter` 模糊）。
- 渐变使用：主背景保持纯色扁平；代码中仅保留了极少数装饰/功能性渐变或纹理（如浅色卡片微高光边、图谱背景点阵 `radial-gradient`、主题预览色块对半分隔），新增样式不要再大面积铺彩色渐变。

---

## 9. 组件参考写法（贴合当前变量）

```css
.card-like {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--card-radius);
  box-shadow: var(--card-shadow);
}

.card-like:hover {
  background: var(--surface-hover);
  transition: background 150ms ease;
}

.modal-like {
  background: var(--modal-bg, var(--surface));
  border: 1px solid var(--border);
  border-radius: var(--card-radius);
  box-shadow: var(--shadow-modal);
}

.input-like {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--input-radius);
  color: var(--text);
}
.input-like:focus {
  outline: none;
  border-color: var(--primary);
  box-shadow: var(--focus-ring);
}
```

---

## 10. 布局与视图模式说明

- 笔记主工作区：左一目录树（含底部「语义」分类导航组 `#semantic-sidebar-group`）· 左二笔记列表（语义模式下切换为 `#semantic-list-pane` 对象列表）· 右侧正文区（`#content-panel`）；右侧可展开 AI/检查器面板。
- 顶部标题栏提供「笔记 / 图形 / 对话」三态切换（`webui/js/view-mode.ts`）；检查器为 3 个物理 Tab（AI / 属性 / 关系），对标 Obsidian 的窄栏可折叠面板体验。
- 图谱、书库、设置、统一 Inbox 等均为各自独立视图或面板，遵循同一套 `variables.css` 令牌与三套基础主题（`--font-scale` 与强调色覆盖全局面生效）。

---

*维护说明：修改 `webui/css/variables.css` 中的色值、圆角、阴影或新增/删除 `data-accent` 预设时，请同步更新本文件对应表格；不要再写 `var(--space-*)`、`var(--duration-*)` 这类代码里不存在的变量名。*
