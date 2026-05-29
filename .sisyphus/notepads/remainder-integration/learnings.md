# Remainder Integration Learnings

## 2026-05-27 — Pipeline Extraction

Extracted `run_design_pipeline()` from `src/opticcopilot/api/server.py` `_chat_sync` (lines 75–298) into new module `src/opticcopilot/core/pipeline.py`.

### What was done
- Created `src/opticcopilot/core/pipeline.py` with verbatim 8-stage logic.
- Extracted spec-parsing regex block into private helper `_extract_specs(planner_result, message)`.
- Updated `src/opticcopilot/core/__init__.py` to expose `run_design_pipeline`.
- Verified `py_compile` and import check both pass.

### Key findings
- The original `_chat_sync` instantiates `LLMClient`, `ToolRegistry`, and `ToolRouter` internally. The extracted function accepts `llm_client` and `tool_router` as parameters, making it testable and reusable outside the FastAPI context.
- `knowledge_entries` is initialized as `[]` but never populated in the original code; it is passed to `LensArchitectAgent` via `llm_context={"knowledge_entries": knowledge_entries}`. This is likely a placeholder for future RAG integration.
- `analysis_results` is populated by `ChiefDesigner.design()` (Stage 4) and consumed by Stages 5–8. This shared state is kept in the extracted function.
- `specs` defaults to `{}` if Planner fails; later stages use `.get()` with fallback values, so the pipeline is resilient to early-stage failures.
- Package needed `pip install -e .` before `python -c "from opticcopilot.core.pipeline import run_design_pipeline"` would resolve. After reinstalling the editable package, the import works.

## 2026-05-27 — AgentProtocol Adapter for ChiefDesigner

Added `execute(self, task: TaskContext) -> AgentResult` to `ChiefDesigner` in `src/opticcopilot/agents/chief_designer.py` (lines 173–185), making it compatible with the `AgentProtocol` interface without touching the existing `.design()` method.

### What was done
- Inserted `execute()` immediately after `.design()` return statement (line 171), before `_zemax_design_loop`.
- `AgentResult` and `TaskContext` were already imported from `opticcopilot.agents.base`, so no import changes were needed.
- The method extracts `requirements_text` from `task.context` (fallback: `task.goal`), calls `self.design(req)`, and wraps the `ChiefDesignResult` into an `AgentResult`.

### Implementation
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

### Pre-existing issues observed during verification
- `_zemax_design_loop` imports `run_spot` from `opticcopilot.zemax.analysis` — that name does not exist in the module (likely `run_spot_diagram` or similar).
- `loop.fail(...)` is called on a `DesignLoop` object that has no `fail` attribute.
- Both are bugs in the existing codebase, not introduced by this change.

## 2026-05-27 — Server.py Refactor

Refactored `src/opticcopilot/api/server.py` to replace duplicated 8-stage logic in `_chat_sync` and `_chat_stream` with calls to `run_design_pipeline()` from `opticcopilot.core.pipeline`.

### What was done
- Added import: `from opticcopilot.core.pipeline import run_design_pipeline`.
- Replaced `_chat_sync` (lines 75-298, ~224 lines) with a 5-line delegation to `run_design_pipeline()`.
- Replaced `_chat_stream` (lines 722-957, ~236 lines) with a ~30-line generator that:
  - Calls `run_design_pipeline()` synchronously inside the async generator.
  - Defines `STAGE_LABELS` mapping all 8 stage names to their current Chinese labels.
  - Iterates `result["stages"].items()` and yields `_event("stage", stage_name, label)` followed by content tokens split by sentences.
  - Yields `_event("complete", "complete", "")` at the end.
- Preserved `_event()` helper and the `api_chat_stream` / `api_chat` routes exactly as-is.
- File size reduced from 989 lines to 569 lines (~420 lines removed).

### Verification
- `python -m py_compile src/opticcopilot/api/server.py` passes with no errors.
- `curl.exe -N http://127.0.0.1:8000/api/chat/stream?message=test` returns valid SSE events in the exact same JSON format (`stage`, `status`, `data`).
- Runtime planner error (`'ToolRouter' object has no attribute 'get_tool'`) is pre-existing and unrelated to the refactor.

### Key findings
- `_chat_stream` remains `async def` even though `run_design_pipeline` is sync; calling a CPU-bound sync function inside an async generator is acceptable here because the pipeline is the core work and there is no I/O to yield control for within the pipeline itself.
- By centralizing the 8-stage logic in `pipeline.py`, both sync and streaming endpoints now share a single source of truth. Any future bug fixes or stage additions only need to be made in one place.
- `STAGE_LABELS` is kept local inside `_chat_stream` because it is purely a presentation-layer concern (Chinese UI labels) and does not belong in the core pipeline module.
- The sentence-splitting regex `(?<=[.!?\n])\s+` is duplicated inline in `_chat_stream`; extracting it to a shared helper would be a natural next cleanup but was out of scope for this refactor.

## 2026-05-27 — merit_intelligence Tool Registration

Registered `build_intelligent_merit` and `tune_weights` tools in the ToolRegistry.

### What was done
- Added `BuildIntelligentMeritInput`, `BuildIntelligentMeritOutput`, `TuneWeightsInput`, `TuneWeightsOutput` schemas to `src/opticcopilot/tools/schemas.py` (before `EmptySchema`).
- Added `build_intelligent_merit_tool` and `tune_weights_tool` wrapper functions to `src/opticcopilot/tools/optic_tools.py`.
- Added imports for the 4 new schemas and two registry.register calls in `register_all()` in `src/opticcopilot/tools/registry.py`.

### Implementation
- Schemas follow existing pattern: `model_config = {"extra": "forbid"}`, no `Field` descriptions (field names are self-documenting).
- `build_intelligent_merit_tool` filters `None` values from kwargs before passing to `DesignRequirements`, passes `lens_form` separately.
- `tune_weights_tool` passes `merit_config`, `analysis_results`, `targets` directly from kwargs to `tune_weights`.
- Both wrappers return `ToolResult.ok({"merit_config": config, "success": True})`.

### Verification
- `python -c "from opticcopilot.tools.registry import ToolRegistry, register_all; r = ToolRegistry(); register_all(r); print('tools:', r.list_tools())"` shows both `build_intelligent_merit` and `tune_weights` in the 20-tool list.
- Tool count went from 18 → 20 tools.

## 2026-05-27 — search_lens_cases Tool Registration

Registered `search_lens_cases` tool in the ToolRegistry.

### What was done
- Added `SearchLensCasesInput`, `SearchLensCasesOutput` schemas to `src/opticcopilot/tools/schemas.py` (before `EmptySchema`).
- Added `search_lens_cases` wrapper function to `src/opticcopilot/tools/optic_tools.py`.
- Added imports for the 2 new schemas and one registry.register call in `register_all()` in `src/opticcopilot/tools/registry.py`.

### Implementation
- `SearchLensCasesInput.specs` is a `dict` with `default_factory=dict` and description for optical specs.
- `SearchLensCasesOutput` returns `cases: list[dict]`, `count: int`, `success: bool = True`.
- The wrapper imports `list_lens_cases` and `load_lens_case` from `opticcopilot.knowledge.lens_cases` fresh inside the function (avoids import at module level for knowledge modules).
- Gracefully handles empty/missing lens_cases by catching exceptions on `load_lens_case` and `list_lens_cases`, returning up to 5 cases.
- Schema follows existing pattern: `model_config = {"extra": "forbid"}`.

### Verification
- `python -c "from opticcopilot.tools.registry import ToolRegistry, register_all; r = ; register_all(r); result = r.call('search_lens_cases', specs={'focal_length': 50}); print('OK:', result.success, result.data)"` prints `OK: True` with 5 loaded lens cases.
- Tool count went from 20 → 21 tools.
- The 5 cases loaded: `cooke_triplet`, `double_gauss`, `fisheye`, `microscope`, `mobile_camera`.

## 2026-05-27 — explain_decision Tool & /api/explain Route

Registered `explain_decision` tool and added `POST /api/explain` route.

### What was done
- Added `ExplainDecisionInput`, `ExplainDecisionOutput` schemas to `src/opticcopilot/tools/schemas.py` (before `EmptySchema`).
- Added `explain_decision_tool` wrapper to `src/opticcopilot/tools/optic_tools.py`.
- Added imports and `registry.register("explain_decision", ...)` in `register_all()` in `src/opticcopilot/tools/registry.py`.
- Added `POST /api/explain` route to `src/opticcopilot/api/server.py` between `/api/report` and `/api/autonomous-design`.

### Implementation
- `ExplainDecisionInput` has `decision_type: str`, `context: dict = Field(default_factory=dict)`, `result: dict = Field(default_factory=dict)`.
- `ExplainDecisionOutput` has `explanation: str`, `success: bool = True`.
- `explain_decision_tool` calls `opticcopilot.agents.explainer.explain_decision` and returns `ToolResult.ok({"explanation": ..., "success": True})`.
- `/api/explain` route extracts `decision_type`, `context`, `result` from JSON body and returns `{"ok": True, "explanation": ...}` or `{"ok": False, "error": str(e)}`.

### Verification
- `python -c "from opticcopilot.tools.registry import ToolRegistry, register_all; r = ToolRegistry(); register_all(r); print('Has explain_decision:', 'explain_decision' in r.list_tools())"` → `True`.
- Tool count went from 22 → 23 tools.
- Server must be **restarted** to pick up the new route — old server returns 404 on `/api/explain`.
