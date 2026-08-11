# Scaffold 设计规范

本脚手架统一采用 **Ant Design Vue 4.x** 作为前端组件库，并通过 `a-config-provider`
注入品牌 token，使全站 Ant 组件吃品牌色。本文档定义可复用的设计 token 与规范，
新增页面/组件请遵循。

> 脚手架默认主色为 Ant Design 蓝 `#1677FF`（中性占位）。clone 改名后只需改下表主色 +
> 两端 `variables.css` 的 `--primary`（以及 webapp `App.vue` 的 `ConfigProvider :theme` token）
> 即可换肤，无需改组件代码。邮件模板（`common/email/templates.py`）内的内联品牌色需同步改。

## 1. 色彩

### 品牌主色（注入 Ant `colorPrimary`）

| Token | 色值 | 用途 |
|---|---|---|
| `--primary` | `#1677FF` | 主按钮 / 链接 / 选中态 / 主标题 |
| `--primary-light` | `rgba(22,119,255,0.1)` | 主色背景填充（hover/选中底） |

### 背景

| Token | 色值 | 用途 |
|---|---|---|
| `--bg` | `#F5F5F5` | 页面底色 |
| `--bg-white` | `#FFFFFF` | 卡片 / 顶栏 / 侧栏 |
| `--bg-card` | `#FCFCFC` | 卡片内层 |

### 文字

| Token | 色值 | 用途 |
|---|---|---|
| `--text-primary` | `#333333` | 正文主文字 |
| `--text-secondary` | `#666666` | 次要文字 |
| `--text-tertiary` | `#999999` | 辅助 / 占位 / 时间戳 |

### 功能色

| Token | 色值 | 语义 |
|---|---|---|
| `--success` | `#52C41A` | 成功 / 完成 |
| `--warning` | `#FAAD14` | 警告 / 待处理 |
| `--error` | `#FF4D4F` | 错误 / 危险 |
| `--info` | `#1677FF` | 提示 |
| `--border` | `#E8E8E8` | 分割线 / 边框 |

**禁用色**：纯黑（`#000`）、鲜红（`#FF0000`）、纯紫、亮金（`#FFD700`）——与中性灰蓝基调冲突。
错误态用降饱和的 `--error`，不用鲜红。

## 2. 字体

```css
font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', sans-serif;
```

- 正文 14px / 行高 1.5
- 标题 H2 16–20px / 600
- 辅助文字 12–13px
- 代码 / 数字：等宽，可用 `font-variant-numeric: tabular-nums` 对齐金额

## 3. 间距

采用 4 的倍数：`4 / 8 / 12 / 16 / 20 / 24 / 32 / 40`。
卡片内边距常用 `24px`（紧凑场景 `16px`），卡片间距 `16–24px`。

## 4. 圆角

| Token | 值 | 用途 |
|---|---|---|
| `--radius-sm` | 4px | 标签 / 小按钮 |
| `--radius-md` | 8px | 输入框 / 普通按钮（Ant `borderRadius` token） |
| `--radius-lg` | 12px | 卡片 / 弹窗 |

## 5. 交互

- 按钮 hover：主色加深 8–10%，过渡 `120ms ease`
- 可点击元素：cursor `pointer`；禁用态 `not-allowed` + opacity 0.5
- 加载：用 Ant `<Spin>` 或按钮 `:loading`，避免自研 loading 动画
- 反馈：操作结果用 Ant `message.success/error/warning`（顶部 toast，2–3s 自动消失）
- 二次确认：删除等不可逆操作用 `<Popconfirm>` 或 `Modal.confirm`

## 6. 响应式

- 桌面端内容区最大宽度：列表/表单 `680–720px` 居中；管理后台侧栏 `200px` + 自适应内容区
- 移动端断点 `≤ 768px`：侧栏可收起、单列布局、表头折叠
- C 端 webapp 按移动优先设计；B 端 admin 按桌面优先设计

## 7. 无障碍（a11y）

- 文字与背景对比度 ≥ 4.5:1（正文）/ 3:1（大字）。`--text-tertiary` 仅用于非关键辅助文字
- 所有可交互元素支持键盘操作（Tab 聚焦、Enter 触发）；聚焦态保留可见 outline
- 表单 `<FormItem label>` 关联输入框；图标按钮提供 `aria-label` 或 `title`
- 不用纯色彩传达状态，辅以文字/图标（如「已完成」Tag 同时带文字）

## 8. 列表页固定视口布局（admin）

长列表页根容器加 `class="list-page"`（见 `admin/src/styles/list-table.css`），
配合 `<Table :scroll="{ y: ... }"`，实现「卡片占满剩余高度、表格内部滚动、分页固定底部」。
详情页不套此样式（自然高度，超高由 `LayoutContent` 滚动兜底）。

## 9. 动效

- 过渡曲线默认 `ease`（120–200ms）；弹窗/抽屉 200–300ms
- 避免大面积闪烁、自动播放动画；尊重 `prefers-reduced-motion`
