# 计划 4 — 本地 WebUI 可用化（从"基本不可用"到"能上手设计"）

> **给执行 AI 的工作指令。** 严格按"铁律 → 任务 → 验收"执行。未通过验收命令前不得标记完成。
> 目标形态：单机 Windows，浏览器开 `localhost:8000` 即用，纯本地、无远程。
> 与其它计划关系：本计划让用户**真正用到**已验证的设计能力；P1 的交互式起点选择需在 UI 落地（见 T4.4）。

---

## 0. 背景与现状（已核查真实代码）

**结论：WebUI 当前不可用，根因明确且可修——不是后端没能力，是前后端断裂。**

| 层 | 真实状态 |
|---|---|
| 后端设计能力 | ✅ 好的。`/api/chat`(POST)、`/api/design`、`/api/autonomous-design` 都真接了 `ChiefDesigner`，契约正确（`design()` 接受 `requirements/message/prompt`）。 |
| **前后端连接** | ❌ **断裂（致命）**。chat 页（`web/templates/chat.html:96`）用 `EventSource('/api/chat/stream')`，但 **server.py 没有 `/api/chat/stream` 这个路由**。用户输入设计需求 → 连到不存在的端点 → 无响应/卡 loading。 |
| 前端结果渲染 | ❌ 缺失。`sendMessage` 只 push 用户消息 + 开 EventSource，**没有对 `reasoning_trace`/`.zmx`/报告/像质指标的渲染**。即使数据回来也显示不出。 |
| 起点交互 | ❌ 无。P1 要做的"展示候选→用户选"在 UI 上不存在。 |
| viewer/report 页 | ⚠️ 模板在，但与真实产物（data/outputs 的 .zmx/report.md/MTF 数据）未接通。 |

**核心矛盾**：MVP 真机验证成功，是 Python 直调 `designer.design()` 跑出来的，**完全绕过 WebUI**。能力达标，但浏览器用不到。

---

## 1. 绝对铁律
1. 只走本地 ZOS-API；UI 不引入任何远程/Docker。
2. 不许假成功：UI 必须如实显示 halt / clarification / 失败原因，不得把失败渲染成成功。
3. 设计结果必须来自真实 `ChiefDesigner` 闭环（真 .zmx + 真像质），UI 不得展示占位/假数据。
4. 最小改动、复用现有后端；每任务自带验收。

---

## 2. 任务

### T4.1 修复前后端断裂（致命，先做）
- **目标**：chat 页能真正把设计请求送到后端并拿到结果。
- **涉及**：`api/server.py`、`web/templates/chat.html`
- **做法（二选一，推荐 A）**：
  - **A（推荐，简单可靠）**：前端改用 `fetch('/api/chat', {POST, body:{message}})`，去掉 EventSource；后端 `/api/chat` 已存在且返回结构化结果。先让"点了有反应、能跑完出结果"成立。
  - **B（若要保留流式进度）**：后端**新增** `GET /api/chat/stream` 路由，用 `StreamingResponse`（已 import）按 stage 推送 SSE 进度（planner→architect→optimize→analyze→report），前端 EventSource 对接。
- **验收（Windows+Zemax）**：
  - 浏览器 chat 页输入"设计一个 50mm F4 定焦镜头" → 请求真实到达后端 → ChiefDesigner 跑完 → 前端收到结果（不再卡 loading / 不再连不存在端点）。
  - 浏览器开发者工具 Network 面板确认请求命中真实端点、返回 200 + 真实 payload。

### T4.2 设计结果渲染（让用户看得到产出）
- **目标**：把 ChiefDesigner 返回的真实结果在 chat 页完整呈现。
- **涉及**：`web/templates/chat.html`（renderer）
- **做法**：渲染以下真实字段——
  - `reasoning_trace`（设计各阶段过程，逐条）；
  - 关键指标：EFL / F# / avg_MTF / worst·edge_RMS_spot / acceptance.passed；
  - 产物链接：`zmx_path`、`report_path`（提供下载/打开）；
  - 起点信息：`starting_point_source` / `path` / rationale。
- **验收**：
  - 上述 50mm F4 请求跑完后，chat 页显示真实 EFL≈50 / F#≈4、像质指标、设计过程、.zmx 与报告链接。
  - 数据全部来自真实结果对象，无前端硬编码占位。

### T4.3 halt / clarification / 失败的诚实呈现
- **目标**：后端 halt（缺参数 / 能力不支持 / fallback）在 UI 上明确显示，不伪装成功。
- **涉及**：`web/templates/chat.html`（已有 `chat-clarification` 区块）、`api/server.py`
- **做法**：
  1. 后端返回 `clarification_required` / `halted` / warnings 时，前端渲染澄清区块（已有 DOM 骨架 chat.html:42-53），展示问题 + 选项。
  2. 失败/halt 用醒目样式 + 真实原因文本，禁止显示"设计成功"。
- **验收**：
  - 输入残缺需求（如只说"设计个镜头"无参数）→ UI 显示澄清提示要求补参数，无假成功。
  - 输入"设计变焦镜头"（P1 护栏 halt）→ UI 显示"暂不支持变焦"，不产出 .zmx。

### T4.4 交互式起点选择 UI（对接 P1 T1.3）
- **目标**：P1 的"自动找候选→用户选/指定→优化"在 chat 页落地。
- **涉及**：`web/templates/chat.html`、`api/server.py`
- **依赖**：P1 T1.3（后端返回候选列表 + clarification）。
- **做法**：后端返回起点候选清单时，UI 展示候选卡片（来源 / 镜型 / EFL·F#·FOV / 匹配理由），用户点选某候选或粘贴自定义 `.zmx` 路径 → 提交后继续闭环。
- **验收**：设计请求首轮在 UI 显示候选卡片；用户点选后第二轮跑完闭环并展示结果；可输入自定义路径覆盖。

### T4.5 viewer / report / projects 页接真实产物
- **目标**：viewer 用 Chart.js 画真实 MTF/spot/场曲；report 页显示真实报告；projects 列出历史设计。
- **涉及**：`web/templates/{viewer,report,projects}.html`、`api/server.py`（`/api/outputs` 已存在）
- **做法**：
  1. viewer：读取最近设计的真实 MTF/spot 数据（来自 performance_metrics）用 Chart.js 渲染。
  2. report：渲染 `data/outputs/*_report.md`。
  3. projects：列出 `data/outputs/` 或 memory 里的历史设计，可点开查看。
- **验收**：viewer 显示真实 MTF 曲线（与报告数值一致）；report 页打开真实报告；projects 列出已完成设计。

### T4.6 一键启动与本地化收尾
- **目标**：`opticcopilot serve` 一键起、浏览器即用，移除任何远程 UI 残留。
- **涉及**：`api/server.py`、`cli.py`、`web/static/*`、`web/templates/*`
- **做法**：确认 `serve` 命令正常；移除/隐藏任何 Worker/远程/Docker 相关 UI 元素与监控；深色/浅色主题与静态资源本地加载（已 vendor 本地化）。
- **验收**：
  - `opticcopilot serve` → 浏览器 `localhost:8000` 打开首页，6 个页面无 JS 报错。
  - 全流程（输入需求→看到设计/优化/分析/报告）在浏览器走通一次。
  - 页面无远程/Worker 残留元素。

---

## 3. 完成定义
- [ ] chat 页请求真实到达后端并跑完（端点断裂修复）
- [ ] 设计结果（指标/过程/.zmx/报告）真实渲染
- [ ] halt/clarification/失败诚实呈现，无假成功
- [ ] 交互式起点候选在 UI 可选（对接 P1）
- [ ] viewer/report/projects 接真实产物
- [ ] `opticcopilot serve` 一键起，6 页无 JS 报错，全流程浏览器走通
- [ ] `compileall -f src` 通过；成果 git 提交

---

## 4. 风险与顺序
1. **T4.1 必须最先做**——它是"WebUI 可用"的总开关，其余都依赖请求能到达后端。
2. 设计闭环耗时长（真机 ~150-200s）：UI 必须有 loading/进度反馈，否则用户以为卡死。推荐 T4.1 选方案 B（SSE 流式推进度）以改善体验，但可先用 A 跑通再升级。
3. T4.4 依赖 P1 T1.3 后端先就位；P1 未做时 T4.4 可后置，先完成 T4.1-T4.3 让基础设计可用。
4. UI 不得为"看起来完整"而渲染任何占位/假指标——空数据就显示"无"，符合诚实红线。
5. **最小可用里程碑**：T4.1+T4.2+T4.3 完成即达成"能在浏览器上手生成定焦镜头并看到真实结果"——这是本计划的核心交付，T4.4-T4.6 是增强。
