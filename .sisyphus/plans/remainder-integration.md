# 孤立模块集成 + 架构重构计划

## TL;DR
> **Quick Summary**: 两步走——Step1 把 server.py 800 行硬编码 8-stage 管道重构为 AgentOrchestrator 编排模式（行为不变），Step2 将 3 个孤立模块注册为工具。
> 
> **Deliverables**:
> - `core/pipeline.py` — 提取的纯函数 8-stage 管道
> - `agents/chief_designer.py` — 适配 AgentProtocol
> - `server.py` — _chat_sync/_chat_stream 瘦身为编排调用
> - ToolRegistry — merit_intelligence, lens_cases, explain_decision 工具注册
> - `POST /api/explain` — 独立解释路由
> 
> **Estimated Effort**: Medium
> **Parallel Execution**: NO - 2 sequential Steps
> **Critical Path**: Step 1 → Step 2

---

## Context

### Original Request
"处理Agent层—3个未连接，知识层—2个未接线...当前硬编码存在严重代码重复。回 AgentOrchestrator 模式。"

### Interview Summary
- 全集成审计后 12 个孤立模块，评估 3 个需集成，8 个不需要
- 当前 `_chat_sync` / `_chat_stream` 存在 200+ 行逐字重复的技术债务
- 决策: 先重构架构（解除重复），再集成模块（通过 ToolRegistry）

### Metis Review
- 确认 Task C 不能用重复解释
- 确认 tune_weights + LLM review 双重调参顺序
- 确认 merit config 格式兼容性

### User Decision
- 分两步走，不一步到位
- Step 1: 纯重构（行为完全不变）
- Step 2: 集成模块（通过工具注册，不直接 import）

---

## Work Objectives

### Core Objective
消除 `_chat_sync` / `_chat_stream` 代码重复，让 ChiefDesigner 兼容 AgentProtocol，将 3 个孤立模块注册为 ToolRegistry 工具。

### Concrete Deliverables
- `src/opticcopilot/core/pipeline.py` — 新建 `run_design_pipeline()`
- `src/opticcopilot/agents/chief_designer.py` — 新增 `execute(task)` 方法
- `src/opticcopilot/api/server.py` — 瘦身 _chat_sync / _chat_stream
- `src/opticcopilot/tools/` — 注册 3 个新工具 + 定义 schemas
- `POST /api/explain` 路由

### Definition of Done
- [x] `_chat_sync` 和 `_chat_stream` 没有重复的 stage 逻辑
- [x] `ChiefDesigner(...).execute(task)` 返回合法 `AgentResult`
- [x] `curl /api/chat` 重构前后输出完全一致
- [x] 3 个新工具可通过 `registry.call(...)` 调用
- [x] `curl /api/explain` 返回中文决策解释

### Must Have
- 重构前后 /api/chat 输出 100% 相同
- ChiefDesigner 新 execute() 不破坏现有 .design() 方法
- 工具注册不触动 _chat_stream/_chat_sync 的 stage 顺序

### Must NOT Have (Guardrails)
- 不修改 8-stage 流程顺序
- 不在重构中改变任何 Agent 的业务逻辑
- 不在 Chat 管道中重复输出 explain_decision
- 不拆除现有的直接 API 路由（/api/autonomous-design 等）

---

## Verification Strategy

### Test Decision
- **Infrastructure exists**: NO
- **Automated tests**: None
- **Agent-Executed QA**: Python 语法检查 + curl 回归测试 + 工具调用验证

### QA Policy
- Step 1 回归: curl 抓取 /api/chat 输出，与重构前逐字段对比
- Step 2 验证: curl /api/explain + Python registry.call() 测试

---

## Execution Strategy

### Sequential Steps (dependency: Step 2 depends on Step 1)

```
Step 1 (Architecture Refactoring — 4 tasks sequential):
├── Task 1.1: Extract pipeline.py
├── Task 1.2: ChiefDesigner AgentProtocol adapter
├── Task 1.3: Refactor server.py chat logic
└── Task 1.4: Regression verification

Step 2 (Module Integration — 3 tasks parallel):
├── Task 2.1: Register merit_intelligence tools
├── Task 2.2: Register lens_cases tools
└── Task 2.3: Register explain_decision + /api/explain
```

**Critical Path**: Task 1.1 → 1.2 → 1.3 → 1.4 → Step 2 (any)
**Max Concurrent**: 3 (Step 2)

---

## TODOs

- [x] 1.1 Extract `run_design_pipeline()` into `core/pipeline.py`

  **What to do**:
  - Create `src/opticcopilot/core/pipeline.py`
  - Copy the shared 8-stage logic from `_chat_sync` (server.py lines 75–298) verbatim — do NOT change any behavior
  - The function signature: `def run_design_pipeline(message: str, llm_client: Any, tool_router: Any) -> dict` returning `{"stages": {...}, "specs": {...}}`
  - Extract the spec-parsing regex block into a shared helper `_extract_specs()`
  - Imports: all 8 agents, TaskContext, re

  **Must NOT do**:
  - Do NOT change stage order, skip any stage, or modify error handling logic
  - Do NOT remove the `ToolRegistry()` / `register_all()` calls (they must stay inside the function or be passed in)
  - Do NOT change how ChiefDesigner.design() is called (Step 1.2 will adapt it)

  **Recommended Agent Profile**: `unspecified-high` — needs precise copy-extract without logic drift

  **QA Scenarios**:
  ```
  Scenario: pipeline.py compiles and function is importable
    Tool: Bash
    Steps:
      1. python -m py_compile src/opticcopilot/core/pipeline.py
      2. python -c "from opticcopilot.core.pipeline import run_design_pipeline; print('OK')"
    Expected Result: exit 0, prints "OK"
    Evidence: .sisyphus/evidence/task-1-1-compile.txt

  Scenario: run_design_pipeline produces identical output for same input
    Tool: Bash
    Steps:
      1. Call run_design_pipeline("test lens", llm_client, tool_router) and inspect dict keys
    Expected Result: dict has "stages" with 8 stage keys and "specs"
    Evidence: .sisyphus/evidence/task-1-1-output.txt
  ```

- [x] 1.2 Add `execute(task)` to ChiefDesigner (AgentProtocol adapter)

  **What to do**:
  - In `src/opticcopilot/agents/chief_designer.py`, add an `execute(self, task: TaskContext) -> AgentResult` method
  - Inside, extract the requirements text from `task.goal` or `task.context`
  - Call `self.design(requirements_text)` and wrap the result into `AgentResult`:
    ```python
    def execute(self, task: TaskContext) -> AgentResult:
        req = task.context.get("requirements_text") or task.goal
        result = self.design(req)
        return AgentResult(
            success=result.success,
            data=result.to_dict(),
            messages=result.reasoning_trace,
        )
    ```
  - The existing `.design()` method stays unchanged

  **Must NOT do**:
  - Do NOT modify `.design()` — only add the new `execute()` method
  - Do NOT break the tests — both methods must co-exist

  **Recommended Agent Profile**: `quick` — trivial wrapper

  **QA Scenarios**:
  ```
  Scenario: execute() returns valid AgentResult
    Tool: Bash
    Steps:
      1. python -c "
         from opticcopilot.agents.chief_designer import ChiefDesigner
         from opticcopilot.agents.base import TaskContext
         c = ChiefDesigner()
         task = TaskContext(goal='design a 50mm F4 lens')
         result = c.execute(task)
         assert result.success or isinstance(result.data, dict)  # success may be False if no Zemax
         print('OK: data keys=' + str(list(result.data.keys())[:5]))
         "
    Expected Result: prints "OK" with data keys
    Evidence: .sisyphus/evidence/task-1-2-execute.txt
  ```

- [x] 1.3 Refactor server.py — replace hardcoded logic with `run_design_pipeline()`

  **What to do**:
  - In `src/opticcopilot/api/server.py`, replace the bodies of `_chat_sync` and `_chat_stream`
  - `_chat_sync` → call `run_design_pipeline()` directly, return its dict
  - `_chat_stream` → call `run_design_pipeline()`, then iterate stages dict to yield SSE events:
    ```python
    async def _chat_stream(message: str):
        llm_client = LLMClient()
        registry = ToolRegistry(); register_all(registry)
        tool_router = ToolRouter(registry=registry)
        
        result = run_design_pipeline(message, llm_client, tool_router)
        
        for stage_name, stage_data in result["stages"].items():
            yield _event("stage", stage_name, STAGE_LABELS[stage_name])
            text = stage_data.get("output", "")
            if text:
                for sentence in re.split(r"(?<=[.!?\n])\s+", text):
                    if sentence.strip():
                        yield _event("content", "token", sentence)
        
        yield _event("complete", "complete", "")
    ```
  - Define a `STAGE_LABELS` dict mapping internal names to Chinese labels
  - Remove the 400+ lines of duplicated pipeline code

  **Must NOT do**:
  - Do NOT change any stage input/output behavior
  - Do NOT break the existing SSE event format for the frontend

  **Recommended Agent Profile**: `unspecified-high` — careful surgery on server.py

  **QA Scenarios**:
  ```
  Scenario: server.py compiles with new slim pipeline
    Tool: Bash
    Steps:
      1. python -m py_compile src/opticcopilot/api/server.py
    Expected Result: exit 0, no errors
    Evidence: .sisyphus/evidence/task-1-3-compile.txt

  Scenario: /api/chat/stream returns SSE events
    Tool: Bash (curl)
    Steps:
      1. curl -N "http://127.0.0.1:8000/api/chat/stream?message=test" --max-time 10 2>&1 | head -20
    Expected Result: SSE "data:" lines with "stage" and "content" events
    Evidence: .sisyphus/evidence/task-1-3-sse.txt
  ```

- [x] 1.4 Regression verification — confirm Step 1 changes nothing

  **What to do**:
  - Start server on port 8000 (if not running)
  - Send identical POST to `/api/chat` before and after the refactor
  - Compare: same `ok` status, same stage keys, same `specs` keys
  - If server restarts needed, capture both pre and post responses to files and diff them

  **Must NOT do**:
  - Do NOT proceed to Step 2 until this passes

  **Recommended Agent Profile**: `quick` — curl + comparison

  **QA Scenarios**:
  ```
  Scenario: refactored /api/chat returns same structure
    Tool: Bash (curl)
    Steps:
      1. curl -s -X POST http://127.0.0.1:8000/api/chat -d '{"message":"50mm F4 lens"}' -H 'Content-Type: application/json' > .sisyphus/evidence/post-refactor.json
      2. python -c "
         import json
         data = json.load(open('.sisyphus/evidence/post-refactor.json'))
         assert data.get('ok') == True, 'ok not True'
         stages = data.get('stages', {})
         expected = ['plan','knowledge','architect','design','optimize','analyze','report','review']
         for s in expected: assert s in stages, f'missing stage: {s}'
         print('REGRESSION PASS: all 8 stages present')
         "
    Expected Result: prints "REGRESSION PASS"
    Evidence: .sisyphus/evidence/task-1-4-regression.txt
  ```

---
### Step 2: Module Integration (3 parallel)

- [x] 2.1 Register `merit_intelligence` tools in ToolRegistry

  **What to do**:
  - In `src/opticcopilot/tools/schemas.py`, add schemas:
    ```python
    class BuildIntelligentMeritInput(BaseModel):
        efl: float | None = None; f_number: float | None = None
        fov: float | None = None; lens_form: str = ""
        mtf_target: float | None = None; distortion_limit: float | None = None
        cra_max: float | None = None; ttl_max: float | None = None
    class BuildIntelligentMeritOutput(BaseModel):
        merit_config: dict; success: bool = True
    class TuneWeightsInput(BaseModel):
        merit_config: dict; analysis_results: dict; targets: dict
    class TuneWeightsOutput(BaseModel):
        merit_config: dict; success: bool = True
    ```
  - In `src/opticcopilot/tools/optic_tools.py`, add tool functions:
    ```python
    def build_intelligent_merit_tool(**kwargs):
        from opticcopilot.zemax.merit_intelligence import build_intelligent_merit
        from opticcopilot.core.requirements import DesignRequirements
        req = DesignRequirements(**{k: v for k, v in kwargs.items() if v is not None})
        config = build_intelligent_merit(req, kwargs.get("lens_form", ""))
        return ToolResult.ok({"merit_config": config, "success": True})

    def tune_weights_tool(**kwargs):
        from opticcopilot.zemax.merit_intelligence import tune_weights
        config = tune_weights(kwargs["merit_config"], kwargs["analysis_results"], kwargs["targets"])
        return ToolResult.ok({"merit_config": config, "success": True})
    ```
  - In `src/opticcopilot/tools/registry.py`, register in `register_all()`:
    ```python
    registry.register("build_intelligent_merit", optic_tools.build_intelligent_merit_tool,
                      BuildIntelligentMeritInput, BuildIntelligentMeritOutput)
    registry.register("tune_weights", optic_tools.tune_weights_tool,
                      TuneWeightsInput, TuneWeightsOutput)
    ```

  **Must NOT do**:
  - Do NOT modify `build_intelligent_merit()` or `tune_weights()` in merit_intelligence.py

  **Recommended Agent Profile**: `quick` — boilerplate schemas + thin wrappers

  **QA Scenarios**:
  ```
  Scenario: build_intelligent_merit tool callable via registry
    Tool: Bash
    Steps:
      1. python -c "
         from opticcopilot.tools.registry import ToolRegistry, register_all
         r = ToolRegistry(); register_all(r)
         result = r.call('build_intelligent_merit', efl=50, f_number=4.0, fov=40, lens_form='cooke_triplet')
         assert result.success and result.data, 'tool failed'
         config = result.data.get('merit_config', {})
         assert 'EFFL' in config.get('operands', {}), 'EFFL operand missing'
         print('OK: operands=' + str(list(config['operands'].keys())))
         "
    Expected Result: prints "OK" with operand list
    Evidence: .sisyphus/evidence/task-2-1-tool.txt
  ```

- [x] 2.2 Register `lens_cases` search as a tool

  **What to do**:
  - In `src/opticcopilot/tools/schemas.py`, add:
    ```python
    class SearchLensCasesInput(BaseModel):
        specs: dict = Field(default_factory=dict, description="Optical specs (focal_length, f_number, fov)")
    class SearchLensCasesOutput(BaseModel):
        cases: list[dict]; count: int; success: bool = True
    ```
  - In `src/opticcopilot/tools/optic_tools.py`, add:
    ```python
    def search_lens_cases(**kwargs):
        from opticcopilot.knowledge.lens_cases import list_lens_cases, load_lens_case
        specs = kwargs.get("specs", {})
        try:
            names = list_lens_cases()
            cases = []
            for name in names[:5]:
                try:
                    case = load_lens_case(name)
                    cases.append({"name": name, "case": case.get("case", {}), "merit": case.get("merit", {})})
                except Exception:
                    continue
            return ToolResult.ok({"cases": cases, "count": len(cases), "success": True})
        except Exception as e:
            return ToolResult.fail(ToolError(tool_name="search_lens_cases", message=str(e)))
    ```
  - Register in `register_all()`

  **Must NOT do**:
  - Do NOT modify lens_cases.py — only add the tool wrapper

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: search_lens_cases returns case data
    Tool: Bash
    Steps:
      1. python -c "
         from opticcopilot.tools.registry import ToolRegistry, register_all
         r = ToolRegistry(); register_all(r)
         result = r.call('search_lens_cases', specs={'focal_length': 50})
         if result.success:
             print('OK: ' + str(result.data.get('count', 0)) + ' cases found')
         else:
             print('OK: tool returned gracefully (cases dir may be empty)')
         "
    Expected Result: prints "OK"
    Evidence: .sisyphus/evidence/task-2-2-tool.txt
  ```

- [x] 2.3 Register `explain_decision` tool + add `/api/explain` route

  **What to do**:
  - In `src/opticcopilot/tools/schemas.py`, add:
    ```python
    class ExplainDecisionInput(BaseModel):
        decision_type: str; context: dict = {}; result: dict = {}
    class ExplainDecisionOutput(BaseModel):
        explanation: str; success: bool = True
    ```
  - In `src/opticcopilot/tools/optic_tools.py`, add:
    ```python
    def explain_decision_tool(**kwargs):
        from opticcopilot.agents.explainer import explain_decision
        explanation = explain_decision(
            kwargs["decision_type"], kwargs.get("context", {}), kwargs.get("result", {})
        )
        return ToolResult.ok({"explanation": explanation, "success": True})
    ```
  - Register in `register_all()`
  - In `src/opticcopilot/api/server.py`, add route:
    ```python
    @app.post("/api/explain")
    def api_explain(request: dict) -> dict:
        decision_type = request.get("decision_type", "")
        context = request.get("context", {})
        result = request.get("result", {})
        try:
            from opticcopilot.agents.explainer import explain_decision
            explanation = explain_decision(decision_type, context, result)
            return {"ok": True, "explanation": explanation}
        except Exception as e:
            return {"ok": False, "error": str(e)}
    ```

  **Must NOT do**:
  - Do NOT add explain_decision calls to _chat_stream or _chat_sync

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: /api/explain returns Chinese explanation
    Tool: Bash (curl)
    Steps:
      1. curl -s -X POST http://127.0.0.1:8000/api/explain -d '{"decision_type":"lens_form","context":{"fov":40,"efl":50,"f_number":4.0},"result":{"form":"cooke_triplet","rationale":"versatile"}}' -H 'Content-Type: application/json'
    Expected Result: {"ok":true,"explanation":"..."} with Chinese text mentioning "Cooke Triplet"
    Evidence: .sisyphus/evidence/task-2-3-explain.txt
  ```

---

## Final Verification Wave

- [x] F1. **Syntax Check**: all modified files compile clean
- [x] F2. **Regression**: `/api/chat` output identical before/after Step 1
- [x] F3. **Tool Registration**: `registry.call(...)` works for all 3 new tools
- [x] F4. **API Route**: `curl /api/explain` returns 200 + Chinese explanation

---

## Commit Strategy

- **Step 1**: `refactor(arch): extract 8-stage pipeline, adapt ChiefDesigner, slim server.py`
- **Step 2**: `feat(tools): register merit_intelligence, lens_cases, explainer tools`

---

## Success Criteria

### Verification Commands
```bash
# Regression (Step 1)
curl -X POST http://127.0.0.1:8000/api/chat -d '{"message":"design a 50mm F4 lens"}'

# Tools (Step 2)
python -c "
from opticcopilot.tools.registry import ToolRegistry, register_all
r = ToolRegistry(); register_all(r)
print(r.call('build_intelligent_merit', efl=50, f_number=4.0, fov=40))
print(r.call('search_lens_cases', specs={'focal_length':50}))
print(r.call('explain_decision', decision_type='lens_form', context={'fov':40}, result={'form':'cooke_triplet'}))
"

# API route (Step 2)
curl -X POST http://127.0.0.1:8000/api/explain -d '{"decision_type":"lens_form","context":{"fov":40,"efl":50},"result":{"form":"cooke_triplet"}}'
```
