# 计划 6 — WebUI 美化与完善（精确样式规范，执行 AI 不得自由发挥）

> **给执行 AI 的工作指令。** 严格按本规范执行。**所有配色、字体、间距、圆角、阴影的数值均已给定，必须照抄，不得自行选色或换字体。** 审美决策已由本规范锁定，执行 AI 只负责实现。
> 前置：P4 T4.1（前后端连通）应先完成；本计划聚焦视觉与可用性，不改设计闭环逻辑。

---

## 0. 背景与目标

**目标**：把 WebUI 从"浓 AI 味的科幻霓虹风"改成**专业光学工程软件的冷静、克制、可信赖风格**；完善按钮/菜单；Zemax 连接状态如实显示三态（无头/扩展/未连接）；清理死功能与错误功能。

**现状（已核查真实代码）**：
- 配色：深蓝黑底 `#060b1a` + 激光绿 `#00e5a0` 发光 + 玻璃态半透明 + glow 阴影 —— **这就是"AI 味"的根源**（科幻 HUD 既视感）。
- 字体：`--font-display: 'Audiowide'`（科幻显示字体）+ `--font-body: 'Fira Code'`（等宽代码字体当正文）—— 不专业、不易读。
- 状态栏（base.html:67-69）：写死静态文本 `Zemax: 未连接`，**未接真实连接状态，不区分无头/扩展模式**。
- 导航：侧边栏用 emoji 图标（🏠🔬💬📊📄）—— 廉价感、AI 味。
- `style.css` 3905 行，体量大。

---

## 1. 设计语言规范（强制照抄，不得改动）

### 1.1 配色（替换 :root 全部变量，浅色为主，专业克制）

**默认浅色主题（主用）**：
```
--bg-deep:        #f5f6f8   /* 应用最底层背景，极浅灰 */
--bg-surface:     #ffffff   /* 卡片/面板背景，纯白 */
--surface-subtle: #fafbfc   /* 次级面板（输入区、侧栏） */
--surface-hover:  #f0f2f5   /* 悬停态 */

--text-primary:   #1a2230   /* 正文主色，近黑的深蓝灰 */
--text-secondary: #5a6573   /* 次要文字 */
--text-muted:     #8b95a3   /* 占位/禁用 */
--text-on-accent: #ffffff   /* 强调色上的文字 */

--accent:         #2563a8   /* 主强调色：沉稳的工程蓝（非霓虹）。按钮/激活态/链接 */
--accent-hover:   #1d4e85   /* 强调色悬停（更深） */
--accent-subtle:  #eaf1f8   /* 强调色淡背景（选中行/标签底） */

--success:        #2e7d56   /* 成功/已连接：克制的墨绿，非激光绿 */
--success-subtle: #e7f2ec
--warning:        #b5791f   /* 警告/降级：琥珀棕 */
--warning-subtle: #f7efe0
--danger:         #b3402f   /* 错误/未连接：砖红 */
--danger-subtle:  #f7e8e5

--border:         #e2e6ec   /* 默认边框，浅灰 */
--border-strong:  #cbd2db   /* 强调边框 */
--border-focus:   #2563a8   /* 聚焦边框=强调色 */
```

**深色主题（可选，theme-toggle 保留，但去霓虹）**：
```
--bg-deep:        #14181f   /* 中性深灰，非蓝黑 */
--bg-surface:     #1c222b
--surface-subtle: #232a34
--text-primary:   #e6e9ee
--text-secondary: #a3abb8
--accent:         #5b9bd5   /* 深色下用亮一档的工程蓝 */
--success:        #4caf82
--warning:        #d4a04a
--danger:         #d4685a
--border:         #2e353f
```

**绝对禁止**：霓虹绿 `#00e5a0`、glow 发光阴影（`box-shadow: 0 0 Npx rgba(...绿...)`）、玻璃态 `backdrop-filter: blur` + 半透明叠加、激光/扫描线动画。这些是 AI 味的来源，全部删除。

### 1.2 字体（替换，禁止 Audiowide）

```
--font-sans:  'Inter', 'Segoe UI', system-ui, -apple-system, sans-serif;  /* 全站正文与标题 */
--font-zh:    'Microsoft YaHei', 'PingFang SC', 'Source Han Sans SC', sans-serif; /* 中文 */
--font-mono:  'Consolas', 'SF Mono', 'Roboto Mono', monospace; /* 仅用于数值/代码/.zmx 数据展示 */
```
- 标题与正文统一用 `--font-sans`（中文 fallback `--font-zh`）；**Audiowide 完全弃用**（连同 audiowide-regular.woff2 的 @font-face 一并删除）。
- Fira Code **仅保留给数值/光学参数表格**（如 EFL、MTF 数据），不再当正文。
- 若无 Inter 字体文件，用系统 `Segoe UI`/`system-ui`，不引入网络字体（本地优先）。

### 1.3 尺度（统一）
```
--radius-sm: 4px;   --radius-md: 6px;   --radius-lg: 8px;   /* 圆角克制，不要 1rem 大圆角 */
--space-1: 4px; --space-2: 8px; --space-3: 12px; --space-4: 16px; --space-6: 24px; --space-8: 32px;
--shadow-sm: 0 1px 2px rgba(20,30,50,0.06);     /* 极淡，非发光 */
--shadow-md: 0 2px 8px rgba(20,30,50,0.08);
--shadow-lg: 0 4px 16px rgba(20,30,50,0.10);
字号: 正文 14px / 次要 13px / 小字 12px / H1 24px / H2 18px / H3 15px，行高 1.5。
```

---

## 2. 任务

### T6.1 重写配色与字体变量（:root）
- **涉及**：`web/static/style.css`（:root，1.1/1.2/1.3 全部替换）、`web/static/fonts/fonts.css`（删 Audiowide @font-face）
- **做法**：按 §1 数值逐项替换 CSS 变量；全局搜删 glow 阴影、`backdrop-filter`、半透明玻璃叠加、霓虹绿引用；标题元素从 Audiowide 改 `--font-sans`。
- **验收**：页面整体为浅色专业风；`grep -n "00e5a0\|Audiowide\|backdrop-filter\|0 0 20px" style.css` 无结果（深色主题的去霓虹同样核对）。

### T6.2 Zemax 连接状态如实显示三态
- **涉及**：`api/server.py`（`/api/zemax/status` 返回 `connected` + `mode`）、`web/templates/base.html`（状态栏）、`web/static/style.css`
- **做法**：
  1. 后端 `/api/zemax/status` 返回 `{connected: bool, mode: "standalone"|"interactive"|null}`（无头=standalone，扩展=interactive，未连接=null）。
  2. 状态栏 JS 轮询该接口（如每 5s），按真实状态渲染：
     - 未连接：红点 `--danger` + 文字"Zemax：未连接"
     - 无头模式：绿点 `--success` + 文字"Zemax：已连接（无头 standalone）"
     - 扩展模式：绿点 `--success` + 文字"Zemax：已连接（扩展 interactive）"
  3. 删除写死的静态"未连接"文本（base.html:69）。状态点用纯色圆点（8px），**不加 glow**。
- **铁律对齐**：状态必须来自真实 `conn.is_connected` + 真实 mode，不得写死或假显示已连接。
- **验收**：Zemax 未启动时显示红点未连接；standalone 连接后显示"无头"；interactive 连接后显示"扩展"。三态各截图核对。

### T6.3 导航菜单与按钮完善
- **涉及**：`web/templates/base.html`、各页面、`style.css`
- **做法**：
  1. 侧边栏 emoji 图标（🏠🔬💬📊📄）→ 换**统一线性 SVG 图标**（如 Lucide/Feather 风格的 home/settings/message/bar-chart/file-text，本地内联 SVG，16-18px，描边 1.5px，颜色 `--text-secondary`，激活态 `--accent`）。不引网络图标库，SVG 直接内联。
  2. 导航激活态：左侧 3px `--accent` 竖条 + `--accent-subtle` 背景 + 文字 `--accent`；非激活 `--text-secondary`，悬停 `--surface-hover`。
  3. 按钮规范（全站统一三类）：
     - 主按钮：背景 `--accent`，文字白，hover `--accent-hover`，圆角 `--radius-md`，padding 8px 16px，无阴影或仅 `--shadow-sm`。
     - 次按钮：白底 + `--border-strong` 边框 + `--text-primary` 文字，hover `--surface-hover`。
     - 危险按钮：`--danger` 同主按钮样式。
     - 禁用态：`--text-muted` + `--surface-subtle`，cursor not-allowed。
  4. 统一过渡：`transition: all 0.15s ease`，**禁止**缩放/发光/弹跳等花哨动效。
- **验收**：导航无 emoji，激活态清晰；三类按钮全站一致；无霓虹/发光按钮。

### T6.4 清理死功能与错误功能
- **涉及**：全部 `web/templates/*.html`、`api/server.py`
- **做法**：
  1. 逐页排查：把按钮/链接对应的后端端点逐一验证（参考 P4 已知 `/api/chat/stream` 断裂问题）。**调不通的按钮**要么修通、要么移除，不留"点了报错/无反应"的死按钮。
  2. 移除占位/演示性 UI（无真实数据支撑的图表、假进度条、纯装饰元素）。
  3. 远程/Worker/Docker 残留 UI 元素一并清除（呼应 P2 阶段清理）。
  4. 每个保留的功能都要有真实后端支撑，否则删。
- **验收**：6 个页面每个可见按钮/菜单都能触发真实后端行为；无死按钮、无占位假图表；点击任意控件不出现未处理错误。

### T6.5 页面级视觉统一（逐页）
- **涉及**：`index/design/chat/viewer/report/projects.html`
- **做法（每页同一规范）**：
  - 卡片：`--bg-surface` 背景 + `--border` 1px 边框 + `--radius-lg` + `--shadow-sm`，内边距 `--space-6`。
  - 表单输入：`--surface-subtle` 背景 + `--border` 边框，聚焦 `--border-focus` + 2px 外发光改为 `0 0 0 3px var(--accent-subtle)`（柔和聚焦环，非霓虹）。
  - 数据表格（光学参数/MTF）：表头 `--surface-subtle`，行分隔 `--border`，数值列用 `--font-mono`，悬停行 `--surface-hover`。
  - chat 气泡：用户消息 `--accent-subtle` 背景靠右；AI 消息 `--bg-surface` + `--border` 靠左；**不用渐变、不用发光边**。
  - 间距统一用 §1.3 的 space 变量，不出现随意的 px。
- **验收**：6 页视觉统一（同一配色/字体/圆角/间距）；截图对比无科幻霓虹残留；中文用 `--font-zh` 渲染清晰。

---

## 3. 完成定义
- [x] :root 配色/字体/尺度按 §1 全部替换，无霓虹/glow/Audiowide/玻璃态
- [x] Zemax 三态（未连接/无头/扩展）如实显示，来自真实状态
- [x] 导航换线性 SVG 图标，三类按钮全站统一
- [x] 死功能/错误功能清理干净，无死按钮无假图表
- [x] 6 页视觉统一为专业浅色工程风
- [x] `opticcopilot serve` 启动，6 页无 JS 报错；截图核对
- [x] `compileall -f src`（如涉及后端）通过；成果 git 提交

执行记录（2026-06-02）：
- 已将 `web/static/style.css` 收敛为 P6 指定浅色工程风变量与组件样式；删除 Audiowide、霓虹绿、发光阴影、玻璃态 blur、科幻背景。
- `base.html` 已恢复中文文案，导航改为本地内联线性 SVG，默认浅色主题，状态栏每 5 秒轮询真实 `/api/zemax/status`。
- `/api/zemax/status` 返回真实 `{connected, mode}`；未连接为 `mode:null`，standalone/interactive 由 `ZemaxConnection.connection_mode` 读回。
- 增加 `/projects` 页面路由与真实 `/api/projects` GET/POST/DELETE 文件系统项目接口；删除项目页失效 htmx 事件。
- 报告导出路径改到 `data/outputs`，前端下载走真实 `/api/output-file/{filename}`。
- 验收：`python -m compileall -q src` 通过；本地服务 `http://127.0.0.1:8001` 访问 `/`、`/design`、`/chat`、`/viewer`、`/report`、`/projects` 均为 HTTP 200；Playwright 浏览器检查 6 页 console/pageerror 为 0，截图保存在 `data/diagnostics/webui_p6/`。

修复记录（2026-06-02）：
- 修复分析查看上传后传 `filename`、后端要求 `system_id` 导致的 `Missing required field: system_id`；上传 `.zmx/.zos` 现在返回真实保存路径 `system_id`，分析接口也能安全解析 `data/outputs` 下的上传文件。
- 分析查看新增“从项目选择”入口；项目选择和外部上传 `.zmx` 都走同一条真实 ZOS-API `analyze_lens` 路径。
- 项目管理返回 `file_path/system_id/has_file`，打开项目时传真实镜头文件路径；只有元数据、没有真实镜头文件的项目不会伪装成可分析项目。
- 报告导出改为列真实项目文件，并在生成报告前先跑真实 `/api/analyze`，用真实 MTF/Spot 结果生成报告。
- 验收：interactive Zemax 连接成功；外部 `.zmx` 上传后 `/api/analyze` 返回 `mtf, spot`，MTF 6 条 series、Spot 3 个 RMS 字段；项目选择分析、上传分析、报告生成、项目管理列表的 Playwright 浏览器交互均 0 console/pageerror，截图保存在 `data/diagnostics/webui_fix/`。

---

## 4. 风险与硬约束
1. **审美锁定**：本计划所有颜色/字体/尺寸均已给定数值，执行 AI **必须照抄**，禁止"我觉得这样更好看"自行换色或加效果。如某处规范未覆盖，**就近套用最接近的已定义变量**，不得新造配色。
2. **诚实红线**：连接状态、功能按钮必须反映真实后端；不得为"看起来完整"而显示假状态/假数据/装饰性假图表。
3. **去 AI 味的本质**：删除一切发光、玻璃态、霓虹、科幻字体、扫描线动画——这些是"AI 味"的技术来源。专业工程软件靠的是克制、留白、清晰层级，不是炫酷特效。
4. 不改设计闭环逻辑（那是 P1-P5 的事）；本计划只动表现层（CSS/模板/状态显示/死功能清理）。
5. 深色主题保留切换，但同样去霓虹（用中性深灰，非蓝黑+激光绿）。
