# 计划 5 — 全流程交互式决策（AI 建议 + 用户拍板）

> **给执行 AI 的工作指令。** 严格按"铁律 → 任务 → 验收"执行。未通过验收命令前不得标记完成。
> 这是一个**贯穿性架构改动**（影响所有 agent + pipeline + WebUI），不是补丁。优先级仅次于 P1。

---

## 0. 背景与目标

**目标**：把系统从"AI 自动决定"改成"AI 建议 + 用户拍板"的协作模式。每个关键决策点，AI 展示**几个选项 + 标注推荐项 + 理由**，用户可选推荐、选其他、或自定义回答；全程在 WebUI 可见可交互——就像对话式助手那样。

**覆盖的决策点（至少）**：
- 起点结构选择（候选 .zmx 列表 + 推荐）
- 玻璃库 / 玻璃选择（catalog 与具体玻璃）
- 优化策略（local / global / hammer / 分阶段；变量范围；merit 侧重）
- 镜型选型（lens_form）
- 关键规格澄清（参数缺失/歧义时）

**两个已确认的产品决策**：
1. **可切换三档模式**（UI 上有切换按钮，类似对话助手的模式切换）：
   - `full`（全交互）：每个决策点都暂停问。
   - `key`（关键决策）：只在大节点（起点/玻璃库/优化策略/选型）暂停，其余用推荐自动走并记录。
   - `auto`（全自动）：全部用 AI 推荐，不暂停（但每步推荐与理由仍写入可回看的 trace）。
2. **超时机制**：任何暂停的决策点，若用户在超时时限内未回答 → **自动采用 AI 推荐项继续**，并在 trace/报告中标明"此步超时，采用推荐"。超时时长可配置。

**现有地基（已核查，复用而非重造）**：
- `ChiefDesignResult` 已有 `clarification_required` / `clarification_question` / `clarification_options[{label, value, rationale}]`（chief_designer.py:40-57），且 chat.html 有澄清渲染区块（42-53）。当前只在"参数缺失/fallback"触发一次——本计划把它**泛化成全流程每个决策点的常态机制**，并加 `recommended` 标记 + 模式 + 超时。

---

## 1. 绝对铁律
1. 只走 ZOS-API；不许假成功 / 假数据。
2. AI 推荐必须基于真实依据（评分/检索/规则），理由真实；不得编造推荐理由。
3. 自动/超时采用推荐时，**必须在 trace 与报告显式标注**"此步由 AI 推荐决定（用户未干预/超时）"——不得让自动决策看起来像用户确认的。
4. 用户自定义回答（如指定玻璃/路径/参数）必须被真实采纳并经 ZOS-API 验证；非法输入要 fail/重新询问，不得静默忽略。
5. 最小改动、复用现有 clarification 结构；真机为准。

---

## 2. 任务

### T5.1 决策点协议：统一的"交互决策"数据结构
- **目标**：定义一个贯穿后端的统一决策请求/应答结构，所有决策点都用它。
- **涉及**：`agents/base.py` 或 `core/`（新增 `DecisionPoint` 模型）、`agents/chief_designer.py`
- **做法**：
  1. 定义 `DecisionPoint`：`{ id, stage, question, options:[{label, value, rationale, recommended:bool}], allow_custom:bool, custom_hint, timeout_seconds }`；恰好一个 option 标 `recommended=True`。
  2. 定义应答 `DecisionResponse`：`{ decision_id, chosen_value | custom_value, source: "user"|"recommended_timeout"|"auto" }`。
  3. 扩展结果对象支持"挂起多个决策点 + 已决记录"，而非单个 clarification。
- **验收**：单测 `tests/unit/test_decision_point.py`——结构可序列化、恰一个 recommended、custom 路径可用。

### T5.2 决策模式与超时引擎
- **目标**：实现 `full / key / auto` 三档模式 + 超时自动用推荐。
- **涉及**：`config/settings.py`（默认模式 + 超时）、`core/pipeline.py`、`agents/chief_designer.py`
- **做法**：
  1. 设计请求携带 `interaction_mode ∈ {full,key,auto}` 与 `decision_timeout_seconds`。
  2. 决策点按模式决定是否暂停：`full` 全停；`key` 仅 `stage ∈ 关键集` 停；`auto` 不停直接用 recommended。
  3. 暂停的决策点等待应答；超时未答 → 采用 `recommended` 并标 `source="recommended_timeout"`。
  4. 每个被自动/超时决定的点，写入 trace："stage X：采用 AI 推荐（auto/timeout），理由 …"。
- **验收**：
  - `auto` 模式：设计一句话跑完不暂停，但 trace 列出每个决策点的推荐与理由。
  - `key` 模式：只在起点/玻璃库/优化策略/选型暂停，其余自动。
  - `full` 模式：每个决策点都返回待决。
  - 超时：暂停点不应答，超时后自动用推荐继续，trace 标注 timeout。
  - 新增 `tests/integration/test_interaction_modes.py`（可用 mock LLM + 真机起点）。

### T5.3 各决策点接入（起点 / 玻璃 / 优化 / 选型）
- **目标**：把现有自动决策改为产出 `DecisionPoint`。
- **涉及**：`knowledge/starting_point.py`、`zemax/materials.py`+`agents/lens_architect.py`（玻璃）、`core/optimization_loop.py`+`zemax/merit_intelligence.py`（策略）、`agents/lens_architect.py`（选型）
- **做法（每个点同一模式）**：把"算出候选/推荐"的现有逻辑保留，但**不再直接采用**，而是包装成 `DecisionPoint`（候选→options，最高分/最佳→recommended）：
  1. **起点**：`select_starting_point` 已返回排序候选列表 → 转 options，scored[0] 标 recommended（对接 P1 T1.3 / P4 T4.4）。
  2. **玻璃库/玻璃**：可选 catalog（SCHOTT/OHARA/INFRARED…）与推荐玻璃 → options + recommended（按波段：可见光 SCHOTT，红外 INFRARED）。
  3. **优化策略**：local/global/hammer/分阶段 + 变量范围 → options，按需求推荐（复用 `select_strategy`）。
  4. **选型**：lens_form 候选（cooke/double_gauss/telephoto…）+ 推荐（复用规则/LLM）。
- **铁律对齐**：每个 recommended 的 rationale 必须真实（来自评分/检索/规则），玻璃/策略推荐不得编造依据。
- **验收（Windows+Zemax）**：
  - `full` 模式跑 50mm F4：依次收到起点、玻璃、优化策略、选型的决策点，各含选项+推荐+理由。
  - 用户自定义（指定玻璃/起点路径/策略）被真实采纳并跑通闭环。
  - 各点单测覆盖"产出 DecisionPoint 且 recommended 合理"。

### T5.4 WebUI 交互渲染 + 模式切换按钮
- **目标**：所有决策点在 chat 页以交互卡片呈现；顶部有模式切换按钮（full/key/auto）。
- **涉及**：`web/templates/chat.html`、`web/static/style.css`、`api/server.py`
- **依赖**：P4 T4.1（前后端连通）必须先就位。
- **做法**：
  1. 模式切换按钮（full/key/auto）+ 超时设置，发到后端。
  2. 决策卡片：显示 question + 选项列表，**推荐项高亮标"推荐"+ 理由**，每项可点选；底部"自定义"输入框（allow_custom 时）。
  3. 倒计时提示（暂停点显示"X 秒后自动采用推荐"）。
  4. 用户选定/自定义后提交 → 后端继续 → 渲染下一个决策点或最终结果。
  5. 自动/超时决定的步骤在对话流里以浅色"系统自动：采用推荐 X（理由）"呈现，与用户确认的视觉区分。
- **验收**：
  - 浏览器 full 模式：逐个决策点显示卡片，推荐项高亮，可点选/自定义/等超时。
  - 切到 auto：不弹卡片，对话流显示每步自动决策记录。
  - 切到 key：只在关键点弹卡片。
  - 全程在浏览器完成一次"多轮交互 → 出真实镜头"。

### T5.5 决策记录入报告与记忆
- **目标**：一次设计的所有决策（谁定的、选了什么、为什么）可追溯。
- **涉及**：`reports/generator.py`、`memory/`、`agents/chief_designer.py`
- **做法**：报告新增"设计决策记录"段：每个决策点的问题、可选项、最终选择、来源（user/recommended_timeout/auto）、理由；存入 memory。
- **验收**：完成设计的报告含完整决策记录，来源标注准确（用户选的 vs 自动的可区分）。

---

## 3. 完成定义
- [ ] 统一 DecisionPoint 协议，全决策点复用
- [ ] full/key/auto 三模式 + 超时自动用推荐，trace 标注来源
- [ ] 起点/玻璃/优化/选型四类决策点都产出选项+推荐+理由
- [ ] WebUI 交互卡片 + 模式切换按钮 + 倒计时，可选/可自定义
- [ ] 报告含可追溯决策记录
- [ ] 测试通过；`compileall -f src`；成果 git 提交

---

## 4. 风险与顺序
1. **依赖关系**：P5 T5.4 依赖 P4 T4.1（前后端连通）；P5 与 P1 T1.3（交互式起点）有重叠——建议 **P1 先做交互式起点作为第一个决策点样板，P5 再把同一模式推广到玻璃/优化/选型**，避免重复实现。
2. 这是架构级改动，**务必保持物理硬断言不松**：交互只改"谁来选"，不改"选错就该失败"。自动/超时采用推荐后，若结果像质不达标，仍按现有诚实逻辑 fail。
3. 超时默认值要合理（真机闭环慢，决策点超时应足够长，如 5-10 分钟，可配置）；超时采用推荐必须 trace 留痕，杜绝"自动决策伪装成用户确认"。
4. `auto` 模式不得退化成"旧的全自动黑箱"——区别在于每步推荐与理由都要可回看，仍受像质红线约束。
5. 玻璃库交互要与 P2（红外）/P3（变焦）配合：红外设计时玻璃决策点的推荐应是 Ge/ZnSe（INFRARED catalog），不是 SCHOTT。
