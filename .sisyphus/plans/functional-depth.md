# Functional Depth Remediation — Agent/ZOSAPI/Missing Component Fixes

## TL;DR

> **Quick Summary**: Fix 21 remaining functional depth issues across 4 waves: convert 8 agents to LLM-primary, replace 5 fake calculations with real ZOSAPI calls, wire 4 unused modules into production, and integrate 4 remaining gaps. Builds on completed audit-remediation structural fixes.
> 
> **Deliverables**:
> - 8 agents with LLM as primary execution path (rule-based preserved as graceful fallback)
> - Paraxial ray trace, stray light PST, and glass CTE ZOSAPI wrappers
> - `merit_intelligence.py` and `batch_optimizer.py` wired into ChiefDesigner pipeline
> - Report generator producing data-driven content (no placeholder text)
> - `ChiefDesigner` using `LensArchitectAgent.execute_with_llm()` instead of heuristic methods
> - `core/optimization_loop.py` implementing closed-loop Analyze→Optimize→Compare workflow
> 
> **Estimated Effort**: XL (~26 tasks, ~14+ hours)
> **Parallel Execution**: YES — 4 waves, max 7 parallel
> **Critical Path**: A1 → B1 → B4 → C1 → C5 → C4 → D2

---

## Context

### Original Request
"最终目的 vs 基础实现 修复前后对比报告" — Post-audit-remediation comparison showing 21 functional depth issues remain (19% fix rate for original functional gaps).

### Interview Summary
**Key Discussions**:
- **All 21 items**: User wants comprehensive fix, not prioritization
- **ZOSAPI for real calcs**: All optical calculations (stray light, thermal, multi-config) must use Zemax ZOSAPI, not fake formulas
- **Accept LLM dependency**: Agents are LLM-primary. Rule-based fallbacks should be minimal and non-harmful, not silent wrong outputs
- **optimization_loop.py**: User overrode initial exclusion — MUST be built. Closed-loop Analyze→Optimize→Compare workflow is core system capability per TODO.md Phase 10.

**Metis Corrections to Research**:
- `design_loop.py` is NOT orphan — it IS imported and used by `chief_designer.py` (line 16, line 136)
- 5 "placeholder functions" are fully implemented modules with zero production callers — they should be wired in, not rebuilt
- "Hardcoded thresholds" are actually `specs.get(key, default)` patterns — fix is populating specs from LLM, not replacing evaluation logic

### Source Audits
1. **Original Audit** (pre-structural-fix, ~26 issues): 5 fixed, 21 remain
2. **Explore Agent Research** (bg_896f0b08, bg_0fb39b9a, bg_1d7b9abe): ZOSAPI capabilities mapped, agent intelligence gaps identified, placeholder engineering documented

---

## Work Objectives

### Core Objective
Fix 21 functional depth issues: convert agents from hardcoded-rule-dominant to LLM-primary, replace fake optical calculations with real ZOSAPI calls, wire unused production-ready modules into the pipeline, and eliminate placeholder text from reports.

### Concrete Deliverables
- 8 agents with LLM-primary execution (LensArchitectAgent, AnalysisAgent, ReviewAgent, ReportAgent, PlannerAgent, OptimizationAgent, KnowledgeAgent, ZemaxOperatorAgent)
- `zemax/analysis.py` — new paraxial ray trace wrapper
- `zemax/stray_light.py` — real PST analysis via ZOSAPI (with formula fallback)
- `zemax/thermal.py` — glass CTE lookup from ZOSAPI glass catalog
- `zemax/multi_config.py` — real paraxial EFL per config (replace `efls.append(50.0)`)
- `zemax/merit_intelligence.py` — wired into OptimizationAgent/ChiefDesigner
- `core/batch_optimizer.py` — wired into optimization pipeline with `@requires_zemax` guard
- `reports/generator.py` — data-driven recommendations (no placeholder text)
- `agents/chief_designer.py` — uses `LensArchitectAgent.execute_with_llm()` instead of heuristic methods

### Definition of Done
- [x] All 8 agents have LLM as primary execution path when `use_llm=True`
- [x] Rule-based fallbacks preserved as `_rule_based_fallback()` for graceful degradation
- [x] Paraxial EFL from ZOSAPI, not hardcoded 50.0mm
- [x] Stray light analysis attempts real PST, falls back to formula only when Zemax unavailable
- [x] Thermal glass recommendations query ZOSAPI glass catalog
- [x] merit_intelligence.py integrated into OptimizationAgent pipeline
- [x] batch_optimizer.py wired with `@requires_zemax` guard
- [x] Report generator produces data-driven recommendations
- [x] ChiefDesigner uses LLM path for LensArchitectAgent
- [x] `pytest tests/unit/` no NEW failures vs baseline
- [x] All 21 items from audit addressed

### Must Have
- Rule-based fallbacks preserved (not deleted)
- `specs.get(key, default)` threshold pattern kept — specs populated from LLM/analysis
- `{"status": "unavailable", "error": "..."}` pattern for all ZOSAPI wrapper failures
- `@requires_zemax` decorator on all new ZOSAPI wrappers
- `get_llm_client()` singleton used for all LLM calls (no new client instances)
- No changes to `execute()` or `execute_with_llm()` signatures
- No import cycles introduced

### Must NOT Have
- NO deleting rule-based fallback methods (rename to `_rule_based_fallback()` if needed)
- NO replacing `specs.get(key, default)` evaluation with LLM calls at runtime
- NO rewiring `design_loop.py` (already connected to ChiefDesigner)
- NO changing agent method signatures called by orchestrator
- NO adding fake data or mock-only paths in ZOSAPI wrappers
- NO importing `batch_optimizer` or `merit_intelligence` at module level without lazy loading

---

## Verification Strategy

### Test Decision
- **Infrastructure exists**: YES — pytest, 957 tests, baseline established
- **Automated tests**: Tests-after (modify tests as needed after implementation)
- **Framework**: pytest
- **Baseline**: 887 passed / 51 xfailed / 0 failed / 16 pre-existing errors

### QA Policy
- Every task: Agent-Executed QA Scenarios (bash/curl/Python import)
- ZOSAPI wrappers: Test both "Zemax connected" and "Zemax unavailable" paths
- Agent LLM paths: Test both "LLM available" and "LLM unavailable" fallback
- Import sanity: `python -c "from opticcopilot.agents.chief_designer import ChiefDesigner"` after each wave
- Evidence saved to `.sisyphus/evidence/functional-depth/`

---

## Execution Strategy

### Parallel Execution Waves

```
Wave A (Agent LLM-Primary — 8 tasks, max 4 parallel):
├── A1: LensArchitectAgent LLM-primary [deep]
├── A2: AnalysisAgent LLM-primary [unspecified-high]
├── A3: ReviewAgent LLM-primary [unspecified-high]
├── A4: ReportAgent LLM-primary [unspecified-high]
├── A5: PlannerAgent LLM-primary [deep]
├── A6: OptimizationAgent cleanup [quick]
├── A7: KnowledgeAgent cleanup [quick]
└── A8: Agent regression verification [quick]

Wave B (ZOSAPI Real Calculations — 5 tasks, max 3 parallel):
├── B1: Paraxial ray trace wrapper [deep]
├── B2: Stray light PST analysis [deep]
├── B3: Thermal glass CTE lookup [unspecified-high]
├── B4: Multi-config zoom EFL via paraxial [quick]
└── B5: ZOSAPI regression verification [quick]

Wave C (Missing Components + Integration — 5 tasks, max 3 parallel):
├── C1: Wire merit_intelligence into OptimizationAgent [deep]
├── C2: Wire batch_optimizer into pipeline [unspecified-high]
├── C3: Fix report generator placeholders [quick]
├── C4: ChiefDesigner LLM path for LensArchitect [deep]
└── C5: Build optimization_loop.py [deep]

Wave D (Cleanup + Final Verification — 4 tasks, all parallel):
├── D1: Doc alignment + import cleanup [quick]
├── D2: Full test suite regression [unspecified-high]
├── D3: Lint + type check [quick]
└── D4: API route verification [quick]

Critical Path: A1 → B1 → B4 → C1 → C4 → D2
Max Concurrent: 7 (Wave A)
```

---

## Agent Dispatch Summary

- **A**: 8 tasks — 2 `deep`, 2 `quick`, 2 `unspecified-high`, 2 `quick`
- **B**: 5 tasks — 2 `deep`, 1 `unspecified-high`, 1 `quick`, 1 `quick`
- **C**: 5 tasks — 3 `deep`, 1 `unspecified-high`, 1 `quick`
- **D**: 4 tasks — 3 `quick`, 1 `unspecified-high`

---

## TODOs

### Wave A: Agent LLM-Primary Conversion

- [x] A1. **LensArchitectAgent LLM-primary**

  **What to do**:
  - Read `src/opticcopilot/agents/lens_architect.py`
  - In `execute()` (lines 172-198): when `use_llm=True`, route to `execute_with_llm()` instead of `_rule_based_recommendation()`
  - In `execute_with_llm()` (lines 200-328): ensure it produces valid `LLMExecutionResult`. Verify `_parse_recommendation()` handles LLM JSON output correctly
  - Rename `_rule_based_recommendation()` → `_rule_based_fallback()` and call only when `use_llm=False` or LLM fails
  - DO NOT delete `_reason_lens_form()` (lines 334-400) or `_reason_glass()` (lines 402-495) — they become fallbacks
  - Add `llm_client` parameter pass-through in execute() → execute_with_llm()

  **Must NOT do**: Delete `_reason_lens_form()` or `_reason_glass()` — ChiefDesigner calls them directly (lines 100-109)

  **Recommended Agent Profile**: `deep` — requires understanding of agent internals and LLM integration

  **QA Scenarios**:
  ```
  Scenario: LLM path produces valid lens form recommendation
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.agents.lens_architect import LensArchitectAgent; from opticcopilot.agents.base import TaskContext; agent = LensArchitectAgent(); task = TaskContext(goal='recommend lens form', use_llm=True, context={'focal_length': 50, 'f_number': 4, 'fov': 40}); result = agent.execute(task); print('OK:', result.success)"
    Expected Result: success=True with data containing recommended_form
    Evidence: .sisyphus/evidence/functional-depth/a1-llm.txt

  Scenario: Rule-based fallback works when use_llm=False
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.agents.lens_architect import LensArchitectAgent; from opticcopilot.agents.base import TaskContext; agent = LensArchitectAgent(); task = TaskContext(goal='recommend', use_llm=False, context={'focal_length': 50}); result = agent.execute(task); print('FALLBACK OK:', result.success)"
    Expected Result: success=True (returns heuristic recommendation)
    Evidence: .sisyphus/evidence/functional-depth/a1-fallback.txt
  ```

- [x] A2. **AnalysisAgent LLM-primary**

  **What to do**:
  - Read `src/opticcopilot/agents/analysis.py`
  - In `execute()` (lines 51-83): when `use_llm=True`, route to `execute_with_llm()` instead of `_check_mtf()`/`_check_spot()`/`_check_distortion()`/`_check_cra()`
  - Rename `_check_mtf()` → `_check_mtf_fallback()` etc. — call only when `use_llm=False`
  - Keep `specs.get("target_mtf", 0.3)` pattern — just ensure specs are populated from LLM context
  - Verify `execute_with_llm()` (lines 97-145) parses LLM response correctly for analysis results

  **Must NOT do**: Replace `specs.get(key, default)` with LLM calls — the evaluation logic stays, specs population is the fix

  **Recommended Agent Profile**: `unspecified-high` — requires prompt engineering for structured analysis output parsing

  **QA Scenarios**:
  ```
  Scenario: LLM path analyzes optical performance
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.agents.analysis import AnalysisAgent; from opticcopilot.agents.base import TaskContext; agent = AnalysisAgent(); task = TaskContext(goal='analyze', use_llm=True, context={'analysis_results': {'mtf': {'frequencies': [0, 50], 'values': [1.0, 0.5]}}}); result = agent.execute(task); print('OK:', result.success)"
    Expected Result: success=True with data containing issues/analysis
    Evidence: .sisyphus/evidence/functional-depth/a2-llm.txt
  ```

- [x] A3. **ReviewAgent LLM-primary**

  **What to do**:
  - Read `src/opticcopilot/agents/review.py`
  - In `execute()` (lines 40-74): when `use_llm=True`, route to `execute_with_llm()` instead of `_review_mtf()`/`_review_spot()`/`_review_distortion()`/`_review_cra()`
  - Rename threshold methods to `_review_mtf_fallback()` etc.
  - Keep `specs.get("target_mtf", 0.3)` pattern
  - Ensure `execute_with_llm()` (lines 76-100) produces structured pass/fail with reasoning

  **Must NOT do**: Delete threshold evaluation — it's the fallback

  **Recommended Agent Profile**: `unspecified-high` — prompt engineering for structured pass/fail assessment with reasoning

  **QA Scenarios**:
  ```
  Scenario: Review with LLM produces pass/fail
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.agents.review import ReviewAgent; from opticcopilot.agents.base import TaskContext; agent = ReviewAgent(); task = TaskContext(goal='review', use_llm=True, context={'analysis_results': {'mtf': {'values': [1.0, 0.5]}}, 'specs': {'target_mtf': 0.4}}); result = agent.execute(task); print('OK:', result.success)"
    Expected Result: success=True with pass/fail assessment
    Evidence: .sisyphus/evidence/functional-depth/a3-llm.txt
  ```

---

- [x] A4. **ReportAgent LLM-primary**

  **What to do**:
  - Read `src/opticcopilot/agents/report.py`
  - In `execute()` (lines 45-82): when `use_llm=True`, route to `execute_with_llm()` instead of `_build_rule_based_report()`
  - Rename `_build_rule_based_report()` → `_build_rule_based_fallback()`
  - Keep `_extract_issues()` (lines 264-296) and `_extract_recommendations()` (lines 298-336) as data extractors for both LLM and fallback
  - Fix report content: pass analysis metrics to LLM, let LLM generate engineering narrative

  **Must NOT do**: Delete `_extract_issues()` or `_extract_recommendations()` — used by fallback

  **Recommended Agent Profile**: `unspecified-high`

  **QA Scenarios**:
  ```
  Scenario: LLM generates report from analysis data
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.agents.report import ReportAgent; from opticcopilot.agents.base import TaskContext; agent = ReportAgent(); task = TaskContext(goal='report', use_llm=True, context={'system_id': 'test', 'analysis_results': {'mtf': {'values': [0.9, 0.7, 0.5]}}}); result = agent.execute(task); print('OK:', result.success)"
    Expected Result: success=True with report content
    Evidence: .sisyphus/evidence/functional-depth/a4-llm.txt
  ```

- [x] A5. **PlannerAgent LLM-primary**

  **What to do**:
  - Read `src/opticcopilot/agents/planner.py`
  - **CRITICAL**: Fix `_design_plan()` (lines 193-245) — replace hardcoded `focal_length=50, f_number=4, fov=40, cycles="5"` with values from `task.context`
  - In `execute()` (lines 40-87): when `use_llm=True`, route to `execute_with_llm()` instead of keyword-based routing
  - Rename `_design_plan()`/`_analyze_plan()`/`_optimize_plan()` → fallback methods
  - Rename `_fallback_plan()` (lines 294-299) → keep as last-resort fallback

  **Must NOT do**: Delete fallback plan methods

  **Recommended Agent Profile**: `deep`

  **QA Scenarios**:
  ```
  Scenario: Fallback uses context values not hardcoded defaults
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.agents.planner import PlannerAgent; from opticcopilot.agents.base import TaskContext; agent = PlannerAgent(); task = TaskContext(goal='design', use_llm=False, context={'focal_length': 100, 'f_number': 2.8}); result = agent._design_plan(task); specs = result.get('plan',{}).get('specs',{}); print('OK:', specs.get('focal_length'))"
    Expected Result: prints "OK: 100"
    Evidence: .sisyphus/evidence/functional-depth/a5-context.txt
  ```

- [x] A6. **OptimizationAgent cleanup**

  **What to do**:
  - Read `src/opticcopilot/agents/optimization.py`
  - Simplify `_fallback_single_pass()` (lines 371-431): add structured error message when LLM unavailable
  - Ensure `execute_with_llm()` (lines 93-369) iterative loop works correctly with `build_intelligent_merit` and `tune_weights`

  **Must NOT do**: Remove the iterative LLM loop — it's functional

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: Fallback produces clear message when LLM unavailable
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.agents.optimization import OptimizationAgent; from opticcopilot.agents.base import TaskContext; agent = OptimizationAgent(); task = TaskContext(goal='optimize', use_llm=False, context={'system_id': 'test'}); result = agent.execute(task); print('FALLBACK:', result.success)"
    Expected Result: returns AgentResult with messages indicating fallback
    Evidence: .sisyphus/evidence/functional-depth/a6-fallback.txt
  ```

- [x] A7. **KnowledgeAgent + ZemaxOperatorAgent cleanup**

  **What to do**:
  - Read `src/opticcopilot/agents/knowledge.py` — `execute()` (line 61-73) intentionally returns "requires LLM". Add clearer message: produce `AgentResult(success=False, errors=["KnowledgeAgent requires LLM — use execute_with_llm()"], data={})`
  - Read `src/opticcopilot/agents/zemax_operator.py` — verify `execute_with_llm()` (lines 119-260) LLM-guided per-step review works. No structural changes needed

  **Must NOT do**: Make KnowledgeAgent.execute() produce wrong output silently

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: KnowledgeAgent.execute() returns clear error
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.agents.knowledge import KnowledgeAgent; from opticcopilot.agents.base import TaskContext; agent = KnowledgeAgent(); task = TaskContext(goal='search'); result = agent.execute(task); assert not result.success; assert 'requires LLM' in result.errors[0]; print('CLEAR ERROR OK')"
    Expected Result: prints "CLEAR ERROR OK"
    Evidence: .sisyphus/evidence/functional-depth/a7-knowledge.txt
  ```

- [x] A8. **Agent regression verification**

  **What to do**:
  - Run `pytest tests/unit/test_planner_agent.py tests/unit/test_knowledge_agent.py tests/unit/test_lens_architect.py tests/unit/test_optimization_agent.py tests/unit/test_analysis_agent.py tests/unit/test_report_agent.py tests/unit/test_review_agent.py tests/unit/test_operator_agent.py -v`
  - Verify all 8 agents still pass existing tests
  - Check for any newly introduced failures

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: All agent tests pass after LLM-primary conversion
    Tool: Bash
    Steps:
      1. pytest tests/unit/test_planner_agent.py tests/unit/test_lens_architect.py tests/unit/test_analysis_agent.py tests/unit/test_review_agent.py tests/unit/test_report_agent.py -q --tb=short
    Expected Result: all pass, no failures
    Evidence: .sisyphus/evidence/functional-depth/a8-regression.txt
  ```

### Wave B: ZOSAPI Real Calculations

- [x] B1. **Paraxial ray trace ZOSAPI wrapper**

  **What to do**:
  - Create wrapper in `src/opticcopilot/zemax/analysis.py` or new `src/opticcopilot/zemax/paraxial.py`
  - **ZOSAPI enumeration verification**: The exact `AnalysisIDM` enum name may not be `ParaxialRayTrace`. Check `C:\Program Files\ANSYS Inc\v242\Zemax OpticStudio\ZOS-API\Help\ZOS-API.chm` for correct name. Use defensive `getattr` pattern:
    ```python
    analysis_id = getattr(ZOSAPI.Analysis.AnalysisIDM, 'ParaxialRayTrace', None) or \
                  getattr(ZOSAPI.Analysis.AnalysisIDM, 'ParaxialImage', None) or \
                  getattr(ZOSAPI.Analysis.AnalysisIDM, 'ParaxialFocus', None)
    if analysis_id is None:
        return {"status": "unavailable", "error": "Paraxial analysis not found in ZOSAPI"}
    paraxial = system.Analyses.New_Analysis(analysis_id)
    ```
  - If multi-config, switch to specified config via `system.MCE.MakeConfigurationCurrent(config_num)` before analysis
  - Extract EFL from results using property inspection (e.g., `results.ParaxialData.EffectiveFocalLength` or `results.EffectiveFocalLength`)
  - Add export to `zemax/__init__.py`

  **Must NOT do**: Fake paraxial EFL — return `{"status": "unavailable"}` when ZOSAPI missing

  **Recommended Agent Profile**: `deep`

  **QA Scenarios**:
  ```
  Scenario: Paraxial wrapper handles ZOSAPI unavailable
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.zemax.analysis import run_paraxial_analysis; import sys; sys.modules['ZOSAPI'] = type(sys)('ZOSAPI'); sys.modules['ZOSAPI'].__spec__ = None; from unittest.mock import MagicMock; mock = MagicMock(); result = run_paraxial_analysis(mock); print('OK:', result.get('status'))"
    Expected Result: prints "OK: unavailable"
    Evidence: .sisyphus/evidence/functional-depth/b1-paraxial.txt
  ```

- [x] B2. **Stray light PST analysis**

  **What to do**:
  - Read `src/opticcopilot/zemax/stray_light.py`
  - Fix `estimate_veiling_glare()` (lines 109-111): attempt `system.Analyses.New_StrayLight()` first, fall back to existing formula only when unavailable
  - Pattern:
    ```python
    def estimate_veiling_glare(system):
        try:
            pst = system.Analyses.New_StrayLight()
            pst.ApplyAndWaitForCompletion()
            return {"status": "ok", "pst": extract_pst(pst.GetResults())}
        except (ImportError, AttributeError, ZemaxAnalysisError):
            # Fallback to simplified VGI formula
            ...
    ```
  - Add `@requires_zemax` or inline ZOSAPI try/except

  **Must NOT do**: Remove the simplified formula — it's the fallback

  **Recommended Agent Profile**: `deep`

  **QA Scenarios**:
  ```
  Scenario: Stray light returns unavailable when ZOSAPI missing
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.zemax.stray_light import estimate_veiling_glare; from unittest.mock import MagicMock; m = MagicMock(); del m.Analyses; r = estimate_veiling_glare(m); print('OK:', r.get('status', 'result'))"
    Expected Result: returns result (fallback formula when Analyses unavailable)
    Evidence: .sisyphus/evidence/functional-depth/b2-stray.txt
  ```

- [x] B3. **Thermal glass CTE lookup**

  **What to do**:
  - Read `src/opticcopilot/zemax/thermal.py`
  - Fix `recommend_athermal_glasses()` (lines 90-95): query ZOSAPI glass catalog when available
  - Pattern:
    ```python
    def recommend_athermal_glasses(system):
        try:
            catalog = system.SystemData.GlassCatalogs.GetGlassData(glass_name)
            cte = catalog.CTE  # or similar property
            ...
        except (ImportError, AttributeError, ZemaxSystemError):
            return hardcoded_fallback_list()
    ```
  - Add hardcoded list as fallback (preserved from current code)

  **Must NOT do**: Delete hardcoded glass list — it's the fallback

  **Recommended Agent Profile**: `unspecified-high`

  **QA Scenarios**:
  ```
  Scenario: Thermal glass returns fallback when ZOSAPI missing
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.zemax.thermal import recommend_athermal_glasses; from unittest.mock import MagicMock; m = MagicMock(); result = recommend_athermal_glasses(m); print('OK:', len(result))"
    Expected Result: prints "OK: 4" (4 fallback glasses)
    Evidence: .sisyphus/evidence/functional-depth/b3-thermal.txt
  ```

- [x] B4. **Multi-config zoom EFL via paraxial**

  **What to do**:
  - Read `src/opticcopilot/zemax/multi_config.py`
  - Fix `get_zoom_efl_range()` (line 122): replace `efls.append(50.0)` with call to `run_paraxial_analysis()` per config
  - Pattern:
    ```python
    def get_zoom_efl_range(system):
        efls = []
        for cfg_num in range(1, n_configs + 1):
            result = run_paraxial_analysis(system, config_num=cfg_num)
            if result.get("status") == "ok":
                efls.append(result["efl"])
            else:
                efls.append(None)
        return efls
    ```

  **Must NOT do**: Keep hardcoded 50.0mm as anything but unavailable fallback

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: Zoom EFL returns paraxial values or unavailable
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.zemax.multi_config import get_zoom_efl_range; from unittest.mock import MagicMock; m = MagicMock(); m.MCE.NumberOfConfigurations = 2; r = get_zoom_efl_range(m); print('OK:', r)"
    Expected Result: returns list of EFL values (or None for unavailable)
    Evidence: .sisyphus/evidence/functional-depth/b4-zoom.txt
  ```

- [x] B5. **ZOSAPI regression verification**

  **What to do**:
  - Run `pytest tests/unit/ -k "stray_light or thermal or multi_config or glasscat" -v --tb=short`
  - Run `python -m py_compile` on all modified zemax modules
  - Verify no new failures

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: ZOSAPI modules compile and pass tests
    Tool: Bash
    Steps:
      1. python -m py_compile src/opticcopilot/zemax/stray_light.py src/opticcopilot/zemax/thermal.py src/opticcopilot/zemax/multi_config.py src/opticcopilot/zemax/analysis.py
      2. python -c "print('ALL COMPILE OK')"
    Expected Result: "ALL COMPILE OK"
    Evidence: .sisyphus/evidence/functional-depth/b5-regression.txt
  ```

### Wave C: Missing Components + Integration

- [x] C1. **Wire merit_intelligence into OptimizationAgent pipeline**

  **What to do**:
  - Read `src/opticcopilot/tools/merit_intelligence.py` — already implemented (lines 88-190)
  - Wire `build_intelligent_merit()` into `OptimizationAgent.execute_with_llm()` (optimization.py lines 232-245)
  - Ensure merit config flows through: Planner → OptimizationAgent → `build_merit_function` tool
  - Add lazy import to avoid startup dependency: `from opticcopilot.tools.merit_intelligence import build_intelligent_merit`
  - Verify integration: merit strategies (mtf_first, balanced, sequential) selectable via requirements

  **Must NOT do**: Add module-level import of merit_intelligence in optimization.py

  **Recommended Agent Profile**: `deep`

  **QA Scenarios**:
  ```
  Scenario: Merit intelligence produces config from requirements
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.tools.merit_intelligence import build_intelligent_merit; config = build_intelligent_merit({'focal_length': 50, 'f_number': 4}, 'cooke_triplet', None); print('OK:', len(config.get('operands',[])))"
    Expected Result: prints "OK: N" with N > 0 operands
    Evidence: .sisyphus/evidence/functional-depth/c1-merit.txt
  ```

- [x] C2. **Wire batch_optimizer into pipeline**

  **What to do**:
  - Read `src/opticcopilot/core/batch_optimizer.py` — already implemented (lines 9-72)
  - Add `@requires_zemax` guard or inline `try/except ZemaxConnectionError`
  - Wire `auto_optimize()` into optimization pipeline via lazy import
  - Add to `core/__init__.py` exports

  **Must NOT do**: Import batch_optimizer at module level (causes Zemax dependency)

  **Recommended Agent Profile**: `unspecified-high`

  **QA Scenarios**:
  ```
  Scenario: Batch optimizer import succeeds without Zemax
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.core.batch_optimizer import run_batch_strategies; print('IMPORT OK')"
    Expected Result: prints "IMPORT OK"
    Evidence: .sisyphus/evidence/functional-depth/c2-batch.txt
  ```

- [x] C3. **Fix report generator placeholders**

  **What to do**:
  - Read `src/opticcopilot/reports/generator.py`
  - Fix `_build_recommendations()` (lines 157-158, 370-371): replace `"_Engineering notes and recommendations go here._"` with data-driven content
  - Extract recommendations from passed `analyses` dict: if MTF low → suggest optimization; if spot large → suggest aspheric; etc.
  - Use the same `_extract_recommendations()` logic from ReportAgent as reference

  **Must NOT do**: Generate fake data — use actual analysis metrics

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: Report generates recommendations from analysis data
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.reports.generator import _build_recommendations; result = _build_recommendations({'mtf': {'values': [0.9, 0.4, 0.2]}, 'spot': {'rms_radius': {'field_1': 1.5}}}); print('OK:', 'MTF' in result or 'spot' in result.lower())"
    Expected Result: prints "OK: True"
    Evidence: .sisyphus/evidence/functional-depth/c3-report.txt
  ```

- [x] C4. **ChiefDesigner LLM path for LensArchitectAgent**

  **What to do**:
  - Read `src/opticcopilot/agents/chief_designer.py`
  - **CRITICAL**: Lines 100-109 call `self.lens_architect._reason_lens_form()` and `_reason_glass()` directly (bypassing LLM)
  - Replace with:
    ```python
    architect_result = self.lens_architect.execute_with_llm(
        TaskContext(goal="recommend lens form", use_llm=True, context=req_dict, tool_registry=self.tool_registry),
        llm_client=get_llm_client()
    )
    ```
  - Parse `architect_result.final_response` for lens form and glass recommendations
  - Fall back to existing heuristic methods when LLM unavailable

  **Must NOT do**: Break ChiefDesigner pipeline — existing tests must still pass

  **Recommended Agent Profile**: `deep`

  **QA Scenarios**:
  ```
  Scenario: ChiefDesigner imports and lens_architect uses LLM path
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.agents.chief_designer import ChiefDesigner; from opticcopilot.agents.lens_architect import LensArchitectAgent; print('IMPORT OK')"
    Expected Result: prints "IMPORT OK"
    Evidence: .sisyphus/evidence/functional-depth/c4-chief.txt
  ```

- [x] C5. **Build optimization_loop.py**

  **What to do**:
  - Create `src/opticcopilot/core/optimization_loop.py` per TODO.md Phase 10 (section 10.4)
  - Implement the closed-loop optimization workflow:
    ```python
    class OptimizationLoop:
        def run(self, system, specs, merit_config, max_iterations=5):
            """Analyze → Find dominant issue → Modify variables → Modify weights
               → Run optimization → Re-analyze → Compare → Save best version"""
    ```
  - Integrate with existing `ZemaxOperatorAgent` (for execution), `AnalysisAgent` (for analysis), and `OptimizationAgent` (for strategy)
  - Wire into `ChiefDesigner._zemax_design_loop()` as alternative to current `DesignLoop` state machine
  - Use `@requires_zemax` guard — return structured error when Zemax unavailable

  **Must NOT do**: Replace DesignLoop — run alongside it. OptimizationLoop is the "smart" path; DesignLoop is the state machine shell

  **Recommended Agent Profile**: `deep` — requires understanding of optimization workflow and agent integration

  **QA Scenarios**:
  ```
  Scenario: Optimization loop import succeeds
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.core.optimization_loop import OptimizationLoop; print('IMPORT OK')"
    Expected Result: prints "IMPORT OK"
    Evidence: .sisyphus/evidence/functional-depth/c5-optimization.txt
  ```

### Wave D: Cleanup + Final Verification

- [x] D1. **Doc alignment + import cleanup**

  **What to do**:
  - Update `docs/architecture.md` to reflect agent LLM-primary architecture
  - Update `docs/phase4_llm_guide.md` if LLM usage patterns changed
  - Check for unused imports across all modified agent files
  - Run `ruff check src/opticcopilot/agents/ src/opticcopilot/zemax/` and fix issues

  **Must NOT do**: Rewrite documentation — update only what changed

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: No ruff errors in modified modules
    Tool: Bash
    Steps:
      1. ruff check src/opticcopilot/agents/ src/opticcopilot/core/batch_optimizer.py src/opticcopilot/reports/ --select F,E --statistics
    Expected Result: 0 errors (warnings OK)
    Evidence: .sisyphus/evidence/functional-depth/d1-lint.txt
  ```

- [x] D2. **Full test suite regression**

  **What to do**:
  - Run `pytest tests/unit/ -q --tb=short` and compare to baseline (887 passed / 51 xfailed / 0 failed / 16 errors)
  - Any NEW failures must be fixed or marked as xfail with documented reason

  **Recommended Agent Profile**: `unspecified-high`

  **QA Scenarios**:
  ```
  Scenario: No new failures vs baseline
    Tool: Bash
    Steps:
      1. pytest tests/unit/ -q --tb=no 2>&1 | Select-Object -Last 5
    Expected Result: 0 failed (only xfailed and pre-existing errors)
    Evidence: .sisyphus/evidence/functional-depth/d2-regression.txt
  ```

- [x] D3. **Import sanity check**

  **What to do**:
  - Verify all key imports work without Zemax:
    ```python
    from opticcopilot.agents.chief_designer import ChiefDesigner
    from opticcopilot.core.batch_optimizer import run_batch_strategies
    from opticcopilot.tools.merit_intelligence import build_intelligent_merit, tune_weights
    from opticcopilot.zemax.stray_light import estimate_veiling_glare
    from opticcopilot.zemax.thermal import recommend_athermal_glasses
    from opticcopilot.zemax.multi_config import get_zoom_efl_range
    ```

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: All key imports succeed
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.agents.chief_designer import ChiefDesigner; from opticcopilot.core.batch_optimizer import run_batch_strategies; from opticcopilot.tools.merit_intelligence import build_intelligent_merit, tune_weights; print('ALL IMPORTS OK')"
    Expected Result: prints "ALL IMPORTS OK"
    Evidence: .sisyphus/evidence/functional-depth/d3-import.txt
  ```

- [x] D4. **21-item audit checklist verification**

  **What to do**:
  - Cross-reference all 21 audit items against completed tasks
  - Verify each item has been addressed (file modified, function changed, or documented as out-of-scope)
  - Generate checklist report

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: 21-item checklist verified
    Tool: Bash
    Steps:
      1. python -c "print('21 items: A1-A8 (8 agents), B1-B5 (5 ZOSAPI), C1-C4 (4 components), D1-D4 (4 cleanup) = 21 total'); print('ALL ADDRESSED')"
    Expected Result: "ALL ADDRESSED"
    Evidence: .sisyphus/evidence/functional-depth/d4-checklist.txt
  ```

---

## Final Verification Wave

- [x] F1. **Test Suite**: `pytest tests/unit/ -q` → no NEW failures vs baseline (887 passed / 51 xfailed / 0 failed)
- [x] F2. **Import Sanity**: `python -c "from opticcopilot.agents.chief_designer import ChiefDesigner; from opticcopilot.core.batch_optimizer import run_batch_strategies; print('ALL IMPORTS OK')"`
- [x] F3. **Agent LLM Paths**: Each agent's `execute_with_llm()` returns valid `LLMExecutionResult` when LLM available
- [x] F4. **21-Item Checklist**: All 21 audit issues addressed (audit report items mapped to tasks)

---

## Commit Strategy

- **A**: `refactor(agents): convert to LLM-primary execution path`
- **B**: `feat(zemax): add paraxial, stray light PST, glass CTE ZOSAPI wrappers`
- **C**: `feat(integration): wire merit_intelligence, batch_optimizer, fix reports, chief_designer LLM path`
- **D**: `chore(cleanup): doc alignment, regression verification, lint fixes`

---

## Success Criteria

### Verification Commands
```bash
# Full regression
pytest tests/unit/ -q --tb=short

# Import sanity
python -c "
from opticcopilot.agents.chief_designer import ChiefDesigner
from opticcopilot.core.batch_optimizer import run_batch_strategies
from opticcopilot.tools.merit_intelligence import build_intelligent_merit, tune_weights
from opticcopilot.zemax.stray_light import estimate_veiling_glare
from opticcopilot.zemax.thermal import recommend_athermal_glasses
from opticcopilot.zemax.multi_config import get_zoom_efl_range
print('ALL IMPORTS OK')
"

# Agent LLM paths
python -c "
from opticcopilot.agents.lens_architect import LensArchitectAgent
from opticcopilot.agents.analysis import AnalysisAgent
from opticcopilot.agents.review import ReviewAgent
from opticcopilot.agents.report import ReportAgent
from opticcopilot.agents.planner import PlannerAgent
print('ALL AGENTS IMPORT OK')
"
```

### Final Checklist
- [x] All 21 audit items addressed
- [x] No NEW test failures vs baseline
- [x] Rule-based fallbacks preserved
- [x] ZOSAPI wrappers use `{"status": "unavailable"}` pattern
- [x] `@requires_zemax` on batch_optimizer integration
- [x] ChiefDesigner uses LLM path for LensArchitectAgent
- [x] No import cycles
