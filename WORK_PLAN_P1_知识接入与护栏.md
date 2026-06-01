# 计划 1 — 知识接入设计决策 + 能力边界护栏 + 交互式起点选择

> **给执行 AI 的工作指令。** 严格按"铁律 → 任务 → 验收"执行。未通过验收命令前不得标记完成。
> 本计划是三个并行计划之一（P1 知识/护栏、P2 反射式、P3 变焦）。本计划优先级最高，先做。

---

## 0. 背景与目标

三件事，都已核查过真实代码：

1. **知识断链（真实 bug）**：KnowledgeAgent 真的检索了向量库（已装：毛文炜《现代光学镜头设计方法与实例》388 页 + 5 篇结构化 md + 6MB ChromaDB），但检索结果只进了"知识问答"那一问的 `final_response` 文本，**没有进入实际光学设计/优化决策**。`lens_architect` 拿到的 `knowledge_entries` 永远是空 `[]`，所以 `knowledge_references` 为空。选型/优化目前纯靠 EFL/FOV 规则树，书等于白喂给设计环节。

2. **能力边界无护栏（红线风险）**：系统当前对"变焦/反射式"需求没有拦截，会用单构型/折射式硬做一个**错误结果**冒充成功。违反"绝不假成功"红线。

3. **起点选择不交互**：`select_starting_point` 现在直接返回最高分候选自动使用，用户无从介入。需改为"自动找 → 展示候选给用户选 / 或用户指定 → 再优化"。

**根因定位（已核查）**：
- `core/pipeline.py:101` `knowledge_entries=[]` 初始化后从未被 KnowledgeAgent 检索结果填充；第 188 行只取 `knowledge_result.final_response`（文本），结构化命中条目被丢弃；第 209 行把空列表传给 lens_architect。
- `agents/lens_architect.py:296-300` `kb_context` 依赖 `task.llm_context["knowledge_entries"]`，上游不填则恒空。
- `knowledge/starting_point.py:65-68` 直接 `return scored[0]`（最高分），无用户确认；但已返回完整候选列表 `scored`，改造是接线层。

---

## 1. 绝对铁律

1. 只走 ZOS-API；不许假成功（success=True 配空数据 / 能力外硬做错结果）。
2. fallback / 能力不支持 / 关键缺失，必须显式 halt 或要求用户确认，禁止静默继续。
3. 知识必须来自真实检索结果，禁止编造引用或来源（沿用现有 citation validator）。
4. 最小改动；每个任务自带验收命令，真机项在 Windows+Zemax 验证。

---

## 2. 任务

### T1.1 修复知识断链：让检索结果进入设计/优化决策
- **目标**：KnowledgeAgent 检索到的真实知识（书 + md）以结构化条目形式流入 `lens_architect`（选型）与优化策略，使 AI 在"想优化某个目标"时能从书中学到怎么优化，且 `knowledge_references` 非空。
- **涉及**：`core/pipeline.py`、`agents/knowledge.py`、`agents/lens_architect.py`、`agents/optimization.py`（或 `core/optimization_loop.py` 的 merit 策略入口）
- **做法**：
  1. KnowledgeAgent 暴露结构化检索结果：在 `execute_with_llm` 返回里附带 `search_results`（id/title/content/score 列表），不只 `final_response` 文本。
  2. `pipeline.py`：Stage 2 跑完 KnowledgeAgent 后，把其 `search_results` 提取进 `knowledge_entries`（替换第 101 行恒空的初始化），再于第 209 行传给 lens_architect。
  3. `lens_architect`：`kb_context` 拿到非空 entries 后，确保 LLM 输出的 `knowledge_references` 真实回填（引用到的条目 id/title）；规则兜底路径也应在引用了 md 规则时填入对应来源，而非恒 `[]`。
  4. **优化目标 → 书本知识**：当出现优化意图（如"提升边缘 MTF""降低畸变"），在 `optimization` 阶段构造一次针对该目标的知识检索（query 用 issue 类型，如 "reduce field curvature wide angle"），把命中的设计要点作为上下文喂给 merit 权重/策略决策。检索失败或无命中 → 记录"无知识支撑"，不编造。
- **铁律对齐**：knowledge_references 必须是真实检索命中的 id/title；无命中就空着并说明，禁止填假来源。
- **验收（Windows+Zemax 或带 LLM 环境）**：
  - 设计请求跑完后，`lens_architect` 结果的 `knowledge_references` 对"书/ md 里确有相关内容"的请求**非空**，且每个引用 id 能在向量库中找到对应条目（无编造）。
  - 优化某目标时，trace/日志中出现"针对 <目标> 检索到 <来源>"的真实记录；无命中时显式记"无知识支撑"。
  - 新增 `tests/integration/test_knowledge_into_design.py`：断言知识条目真实流入选型上下文、references 可溯源。

### T1.2 能力边界护栏：变焦/反射式 → 诚实 halt
- **目标**：系统遇到当前不支持的镜型（变焦 / 反射式 / 折反射）必须**显式 halt 并说明"暂不支持，后续将支持"**，绝不用单构型/折射式硬做错结果。
- **涉及**：`core/requirements.py`（已能解析 zoom）、`agents/chief_designer.py`（设计入口）、`core/pipeline.py`
- **做法**：
  1. `requirements` 增加能力标志解析：`zoom`（已有）、`reflective`/`mirror`/`cassegrain`/`newtonian`/`catadioptric` 关键词 → 标记 `requested_capability`。
  2. 设计入口（chief_designer.design / pipeline 早期）检测到 `requested_capability ∈ {zoom, reflective}` 且该能力未启用 → 立即返回 `clarification_required=True` / halt，`reasoning_trace` 写明"暂不支持多重构型变焦 / 反射式设计（计划 P2/P3 将支持）"。
  3. 护栏用**特性开关**控制（如 `CAPABILITY_REFLECTIVE=False`），便于 P2/P3 做完后逐个打开，无需删护栏。
- **铁律对齐**：halt，不创建系统、不优化、不报成功。
- **验收**：
  - 输入"设计一个变焦镜头 24-70mm" → `success=False` / `clarification_required=True`，trace 含"暂不支持变焦"，无 .zmx/报告产出。
  - 输入"设计一个卡塞格林反射式望远镜" → 同样 halt 并说明。
  - 输入常规可见光定焦折射式 → 不受影响，正常闭环。
  - 新增 `tests/unit/test_capability_guardrails.py` 覆盖三类输入。

### T1.3 交互式起点选择（自动找 → 用户选/指定 → 再优化）
- **目标**：所有起点加载统一改为三步——① 系统自动发现并按通用评分排序候选 ② **展示候选列表给用户、询问用哪个**（或用户直接指定路径）③ 用户确认后在选中起点上优化。取代当前"自动选最高分直接用"。
- **涉及**：`knowledge/starting_point.py`（已返回完整候选列表 `scored`）、`agents/chief_designer.py`、`core/pipeline.py`、Web UI（`api/server.py` + chat 页）
- **做法**：
  1. 设计流程引入"起点待确认"状态：调 `select_starting_point` 拿到候选列表后，**不直接使用 scored[0]**，而是返回 `clarification_required=True` + 候选清单（path/source/lens_form/score/rationale/关键元数据 efl·fno·fov）。
  2. 用户回选（选某候选 / 给 `starting_point_path`）后，再继续真实闭环。`starting_point_path` 指定仍最高优先（现有逻辑保留）。
  3. Web UI：chat 页展示候选卡片（来源、镜型、EFL/F#/FOV、匹配理由），让用户点选或粘贴自定义 .zmx 路径。
  4. 保留无候选时的 halt（请用户指定），不硬编码兜底。
- **铁律对齐**：用户未确认前不进入优化；选中的必须是真实 .zmx 经 ZOS-API 打开。
- **验收（Windows+Zemax）**：
  - 设计请求首轮返回候选列表 + `clarification_required=True`，未产出 .zmx。
  - 用户选定某候选后，第二轮在该起点上跑完真实闭环。
  - 用户指定自定义 `starting_point_path` 覆盖自动候选，正常加载。
  - 新增 `tests/integration/test_interactive_starting_point.py` 覆盖"展示候选→确认→优化"与"用户指定"两条路径。

---

## 3. 完成定义（本计划）
- [ ] `knowledge_references` 对有相关知识的设计请求非空且可溯源
- [ ] 优化目标能触发针对性知识检索并记录真实来源（无命中则诚实标注）
- [ ] 变焦/反射式输入 → 诚实 halt，特性开关可控
- [ ] 起点选择为"自动找→用户选/指定→优化"交互式，未确认不优化
- [ ] 三个新测试通过；`compileall -f src` 通过；成果 git 提交

---

## 4. 风险
1. 知识检索接入设计后，注意不要让"无命中"阻断设计——无知识支撑时应继续用规则策略，但显式标注"未用知识"。
2. 交互式起点会改变现有 MVP 测试的单轮假设（原来一句话跑完）；同步更新 MVP 测试为"两阶段（候选确认→闭环）"，但不得放宽 EFL/F#/像质等物理硬断言。
3. 护栏特性开关默认关闭变焦/反射式；P2/P3 完成后再开，避免提前放行未验证能力。
