# Audit Remediation — 全量问题修复计划

## TL;DR

> **Quick Summary**: 5 波次修复原审计 12 项 + 新扫描 9 项问题（合并去重后 ~21 项）。覆盖结构清理→错误处理统一→模块拆分→工具接入 pipeline→架构现代化。
> 
> **Deliverables**:
> - 消除 chat.py 185 行 pipeline 副本 + server.py 6 个死导入
> - 提取 `_unwrap_system()`、`create_tool_router()`、`@handle_tool_errors` 等共享工具
> - 拆分 optic_tools.py（776 行→5 个领域模块）
> - 4 个工具接入 pipeline（merit→OptimizationAgent, lens_cases→LensArchitectAgent, explain→AnalysisAgent）
> - 复活 AgentOrchestrator + ZemaxOperatorAgent 编排模式
> - pipeline.py 依赖注入 + OptimizationAgent 回退路径 + cli.py 重构
> 
> **Estimated Effort**: XL (~28 tasks, ~20+ hours)
> **Parallel Execution**: YES — 5 waves, max 8 parallel
> **Critical Path**: P0 → P1 → P2 → P3 → P4

---

## Context

### Original Request
"制定P1 P2 P3 P4 四个修复计划修复原审计发现未修复的和本次新发现的全部问题"

### Source Audits
1. **Original Audit** (pre-remainder-integration): 12 issues — 6 unresolved, 5 partially fixed, 1 fully fixed
2. **Fresh Scan** (post-remainder-integration): 9 new issues discovered

### User Decisions (Metis Consultation)
- **Unused tools**: Wire into pipeline (merit→OptimizationAgent, lens_cases→LensArchitectAgent, explain→AnalysisAgent+OptimizationAgent)
- **Pre-existing test failures**: Mark non-critical as xfail, fix blocking ones (test_chat_pipeline.py)
- **AgentOrchestrator**: Revive and integrate into pipeline (not just clean up)
- **Defaults applied**: build/lib regenerated via `pip install -e .`, error decorator returns ToolResult.fail(), ZemaxConnection factory is simple singleton getter

### Metis Review Corrections
- Test infrastructure EXISTS: 958 tests, 861 pass, 54 fail, 16 error
- Dead imports: 6 (not 8) — ChiefDesigner/KnowledgeAgent/ReviewAgent are still used
- `_unwrap_system()`: 8 definition sites + 2 import sites (not 7)
- ToolRegistry init: 6 locations (not 3)
- ZemaxConnection in server.py: 9 occurrences (not 14)
- Exception handlers: ~30 total (not 60+)
- optic_tools.py: 776 lines, 22 functions, 8 domains (not 710/24/6)

### Wave Reordering (Metis Recommended)
```
Original: P1→P2→P3→P4
Revised:  P0→P1→P2→P3→P4
          ▲                 ▲                  ▲
     Baseline+              Move unused       Move pipeline
     build/lib              tools P3→P2       DI P2→P4
```

---

## Work Objectives

### Core Objective
修复原审计和新扫描发现的全部 ~21 项问题，消除代码重复、统一错误处理、拆分 God Object、接入闲置工具、复活编排模式。

### Concrete Deliverables
- `zemax/utils.py` — `_unwrap_system()` 统一实现
- `tools/helpers.py` — `create_tool_router()` 工厂函数
- `zemax/helpers.py` — `get_zemax_connection()` 工厂函数
- `tools/error_handler.py` — `@handle_tool_errors` 装饰器
- `tools/lens_ops.py`, `tools/scanning.py`, `tools/knowledge.py`, `tools/reporting.py`, `tools/versioning.py` — 拆分后领域模块
- `agents/orchestrator.py` — 复活的 AgentOrchestrator
- `agents/optimization.py` — 新增 `execute()` 回退路径 + merit 工具调用
- `agents/lens_architect.py` — 新增 lens_cases 查询
- `agents/analysis.py` — 新增 explain_decision 调用
- `api/server.py` — 死导入清理 + LLMClient 统一 + 路由瘦身
- `api/routes/chat.py` — 删除 185 行副本，调用 `run_design_pipeline()`
- `core/pipeline.py` — 依赖注入改造
- `cli.py` — 通过 ToolRouter 而非直接调用

### Definition of Done
- [ ] chat.py 不再包含 8-stage pipeline 副本
- [ ] server.py 无死导入，LLMClient/ZemaxConnection/ToolRegistry 初始化统一
- [ ] `_unwrap_system()` 仅在 `zemax/utils.py` 中定义一次
- [ ] `@handle_tool_errors` 覆盖 optic_tools.py 全部 20 个工具函数
- [ ] optic_tools.py 拆分为 5 个领域模块，每模块 <300 行
- [ ] 4 个闲置工具在 pipeline 中可被对应 Agent 调用
- [ ] AgentOrchestrator 可编排至少 3 个 Agent
- [ ] OptimizationAgent 有无 LLM 回退路径
- [ ] cli.py 所有 Zemax 操作通过 ToolRouter
- [ ] AnalysisResult 有明确的 @abstractmethod
- [ ] report.py 统一使用 ToolRouter 模式
- [ ] `pytest tests/unit/` 无新增失败（对比 baseline）
- [ ] `python -m py_compile` 所有修改文件通过
- [ ] 服务器 `http://127.0.0.1:8000` 全路由正常

### Must Have
- 重构前后 `/api/chat` 输出结构 100% 相同
- 所有 23 个工具名称保持不变（MCP 客户端依赖）
- SSE streaming 事件格式不变
- FastAPI 路由路径不变
- `ZemaxConnection` 单例行为不变

### Must NOT Have
- 不新增 pip 依赖
- 不修改环境变量名
- 不删除任何已注册工具
- 不改变 `run_design_pipeline()` 返回 schema
- 不改变 `AnalysisResult` 字段名
- 不重新设计 pipeline 编排模式（P4 的 DI 只参数化 agent 引用）
- 不修改 `agents/__init__.py` 或 `zemax/__init__.py` 的导出（除非添加新导出）

---

## Verification Strategy

### Test Decision
- **Infrastructure exists**: YES — pytest, 958 tests
- **Automated tests**: Baseline + incremental
- **Framework**: pytest
- **Baseline**: `pytest tests/unit/ --ignore=tests/unit/test_chat_pipeline.py --ignore=tests/unit/test_cli.py --ignore=tests/unit/test_llm_client.py -q`
- **After each wave**: Run full test suite, verify no NEW failures beyond baseline

### QA Policy
- Every task: Agent-Executed QA Scenarios (curl/shell/Python import)
- Frontend/SSE: Python urllib.request for API verification
- CLI/TUI: Python subprocess for CLI verification
- Import/Compile: `python -m py_compile` for syntax checks
- Evidence saved to `.sisyphus/evidence/audit-remediation/`

---

## Execution Strategy

### Parallel Execution Waves

```
Wave P0 (Pre-Flight — 3 tasks, 2 parallel):
├── P0.1: Establish test baseline + mark xfail [quick]
├── P0.2: Fix test_chat_pipeline.py test expectations [quick]
└── P0.3: Regenerate build (pip install -e .) + verify [quick]

Wave P1 (Structural Cleanup — 6 tasks, 4 parallel):
├── P1.1: Eliminate chat.py pipeline duplicate [unspecified-high]
├── P1.2: Remove server.py dead agent imports [quick]
├── P1.3: Extract _unwrap_system() to zemax/utils.py [unspecified-high]
├── P1.4: Extract create_tool_router() helper [quick]
├── P1.5: Extract get_zemax_connection() helper [quick]
└── P1.6: P1 regression — test suite + API verification [quick]

Wave P2 (Error Handling + Init Consolidation — 5 tasks, 3 parallel):
├── P2.1: Create @handle_tool_errors decorator + apply to optic_tools.py [unspecified-high]
├── P2.2: Apply @handle_tool_errors to scan.py [quick]
├── P2.3: Extract _zemax_available() shared check pattern [quick]
├── P2.4: Consolidate LLMClient + ToolRegistry init in server.py [unspecified-high]
└── P2.5: P2 regression — test suite + API verification [quick]

Wave P3 (Module Decomposition + Tool Integration — 7 tasks, 5 parallel):
├── P3.1: Split optic_tools.py — lens_ops module [unspecified-high]
├── P3.2: Split optic_tools.py — scanning module [quick]
├── P3.3: Split optic_tools.py — knowledge + reporting + versioning [unspecified-high]
├── P3.4: Wire build_intelligent_merit + tune_weights into OptimizationAgent [deep]
├── P3.5: Wire search_lens_cases into LensArchitectAgent [deep]
├── P3.6: Wire explain_decision into AnalysisAgent [deep]
└── P3.7: P3 regression — test suite + API verification [quick]

Wave P4 (Architecture Modernization — 6 tasks, 4 parallel):
├── P4.1: Revive AgentOrchestrator — orchestrate 3+ agents [deep]
├── P4.2: Add execute() fallback to OptimizationAgent [unspecified-high]
├── P4.3: Add DI to pipeline.py — agent factory pattern [deep]
├── P4.4: Refactor cli.py to use ToolRouter [unspecified-high]
├── P4.5: Fix AnalysisResult ABC + unify report.py [quick]
└── P4.6: Final regression — full test suite + all API routes [unspecified-high]

Critical Path: P0.1 → P0.2 → P2.4 → P4.1 → P4.3 → P4.6
Max Concurrent: 8 (Wave P3)
```

---

## Agent Dispatch Summary

- **P0**: 3 tasks — 2 `quick`, 1 `quick`
- **P1**: 6 tasks — 3 `quick`, 2 `unspecified-high`, 1 `quick`
- **P2**: 5 tasks — 2 `unspecified-high`, 2 `quick`, 1 `quick`
- **P3**: 7 tasks — 2 `unspecified-high`, 1 `quick`, 3 `deep`, 1 `quick`
- **P4**: 6 tasks — 3 `deep`, 2 `unspecified-high`, 1 `quick`, 1 `unspecified-high`

---

## TODOs

### Wave P0: Pre-Flight

- [x] P0.1 Establish test baseline + mark non-critical failures as xfail

  **What to do**:
  - Run `pytest tests/unit/ --ignore=tests/unit/test_chat_pipeline.py --ignore=tests/unit/test_cli.py --ignore=tests/unit/test_llm_client.py -q --tb=no` and record exact pass/fail/error counts
  - Save baseline to `.sisyphus/notepads/audit-remediation/test-baseline.txt`
  - Identify non-critical failures (pre-existing, unrelated to pipeline/chat/CLI) and mark with `@pytest.mark.xfail(reason="pre-existing")`
  - Do NOT modify test assertions — only add xfail markers

  **Must NOT do**: Fix any test logic, change assertions, or modify test setup

  **Recommended Agent Profile**: `quick` — read test output, add markers

  **QA Scenarios**:
  ```
  Scenario: baseline recorded and xfail applied
    Tool: Bash
    Steps:
      1. pytest tests/unit/ --ignore=tests/unit/test_chat_pipeline.py --ignore=tests/unit/test_cli.py --ignore=tests/unit/test_llm_client.py -q --tb=no 2>&1 | Select-Object -Last 10
      2. Verify output saved to .sisyphus/notepads/audit-remediation/test-baseline.txt
    Expected Result: pass/fail/error counts recorded; no errors (xfail converts errors to xfailed)
    Evidence: .sisyphus/evidence/audit-remediation/p0-1-baseline.txt
  ```

- [x] P0.2 Fix test_chat_pipeline.py test expectations

  **What to do**:
  - Read `tests/unit/test_chat_pipeline.py` — find `test_empty_message_returns_success`
  - The test expects a `"success"` key but `chat()` returns `{"ok": True/False, "error": "..."}`
  - Update test to check `data.get("ok") == False` and `"error" in data`
  - Verify: `pytest tests/unit/test_chat_pipeline.py -v` passes

  **Must NOT do**: Change chat() behavior — only the test expectation

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: test_chat_pipeline.py all green
    Tool: Bash
    Steps:
      1. pytest tests/unit/test_chat_pipeline.py -v
    Expected Result: all tests pass (0 failures)
    Evidence: .sisyphus/evidence/audit-remediation/p0-2-test-fix.txt
  ```

- [x] P0.3 Regenerate build + verify import

  **What to do**:
  - Run `pip install -e .` from C:\OpticCopilot to sync src/ → build/lib/
  - Verify: `python -c "from opticcopilot.core.pipeline import run_design_pipeline; print('OK')"`
  - Verify: `python -c "from opticcopilot.api.server import create_app; print('OK')"` — no import errors

  **Must NOT do**: Modify setup.py/pyproject.toml or change build config

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: build synced, all critical imports work
    Tool: Bash
    Steps:
      1. pip install -e .
      2. python -c "from opticcopilot.core.pipeline import run_design_pipeline; from opticcopilot.api.server import create_app; print('ALL IMPORTS OK')"
    Expected Result: prints "ALL IMPORTS OK", exit 0
    Evidence: .sisyphus/evidence/audit-remediation/p0-3-build.txt
  ```

---

### Wave P1: Structural Cleanup

- [x] P1.1 Eliminate chat.py pipeline duplicate — call run_design_pipeline()

  **What to do**:
  - Read `src/opticcopilot/api/routes/chat.py` (293 lines, ~230 lines of duplicated pipeline at lines 33–273)
  - Replace `chat()` body with a call to `run_design_pipeline()`:
    ```python
    def chat(request=None):
        from opticcopilot.core.pipeline import run_design_pipeline
        from opticcopilot.core.llm import LLMClient
        from opticcopilot.tools.registry import ToolRegistry, register_all
        from opticcopilot.tools.tool_router import ToolRouter
        request = request or {}
        message = request.get("message", "")
        if not message:
            return {"ok": False, "error": "No message provided"}
        llm_client = LLMClient()
        registry = ToolRegistry(); register_all(registry)
        tool_router = ToolRouter(registry=registry)
        return run_design_pipeline(message, llm_client, tool_router)
    ```
  - Remove dead imports (PlannerAgent, KnowledgeAgent, LensArchitectAgent, ChiefDesigner, OptimizationAgent, AnalysisAgent, ReportAgent, ReviewAgent, re, TaskContext)
  - File should drop from 293 to ~45 lines
  - Verify: `python -m py_compile src/opticcopilot/api/routes/chat.py`

  **Must NOT do**: Change the `chat()` function signature or return schema

  **Recommended Agent Profile**: `unspecified-high`

  **QA Scenarios**:
  ```
  Scenario: chat.py imports and calls run_design_pipeline correctly
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.api.routes.chat import chat; r = chat({'message':'test lens'}); assert r.get('ok'); assert 'stages' in r; print('OK: stages=' + str(list(r['stages'].keys())))"
    Expected Result: prints "OK: stages=[plan,knowledge,architect,design,optimize,analyze,report,review]"
    Evidence: .sisyphus/evidence/audit-remediation/p1-1-chat.txt
  ```

- [x] P1.2 Remove server.py dead agent imports (6 lines)

  **What to do**:
  - From `src/opticcopilot/api/server.py`, remove unused imports: `AnalysisAgent`, `LensArchitectAgent`, `OptimizationAgent`, `PlannerAgent`, `ReportAgent`, `ZemaxOperatorAgent`
  - KEEP: `ChiefDesigner` (/api/autonomous-design), `KnowledgeAgent` (/api/knowledge), `ReviewAgent` (/api/review), `TaskContext`
  - Verify: `python -m py_compile src/opticcopilot/api/server.py`

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: server.py compiles with cleaned imports
    Tool: Bash
    Steps:
      1. python -m py_compile src/opticcopilot/api/server.py
      2. python -c "from opticcopilot.api.server import create_app; app = create_app(); print('OK')"
    Expected Result: exit 0, prints "OK"
    Evidence: .sisyphus/evidence/audit-remediation/p1-2-imports.txt
  ```

- [x] P1.3 Extract `_unwrap_system()` to `zemax/utils.py`

  **What to do**:
  - Create `src/opticcopilot/zemax/utils.py` with canonical `_unwrap_system(system)` (copy from `system.py:19`)
  - Remove definition from 8 files: `analysis.py`, `fields.py`, `merit.py`, `optimizer.py`, `parsers.py`, `surfaces.py`, `system.py`, `wavelengths.py` — replace with `from opticcopilot.zemax.utils import _unwrap_system`
  - Update 2 import sites: `materials.py`, `scan.py` (currently import from `surfaces.py`)
  - Add to `zemax/__init__.py` exports
  - Verify: `python -m py_compile` on all 11 files

  **Recommended Agent Profile**: `unspecified-high`

  **QA Scenarios**:
  ```
  Scenario: only zemax/utils.py defines _unwrap_system
    Tool: Bash
    Steps:
      1. python -c "import importlib; mods=['analysis','fields','merit','optimizer','parsers','surfaces','system','wavelengths']; [(print(f'FAIL:{m}') if hasattr(importlib.import_module(f'opticcopilot.zemax.{m}'),'_unwrap_system') else None) for m in mods]; print('CLEAN')"
    Expected Result: prints "CLEAN" (no FAIL lines)
    Evidence: .sisyphus/evidence/audit-remediation/p1-3-unwrap.txt
  ```

- [x] P1.4 Extract `create_tool_router()` to `tools/helpers.py`

  **What to do**:
  - Create `src/opticcopilot/tools/helpers.py`:
    ```python
    def create_tool_router() -> ToolRouter:
        from opticcopilot.tools.registry import ToolRegistry, register_all
        registry = ToolRegistry(); register_all(registry)
        return ToolRouter(registry=registry)
    ```
  - Replace 6 call sites (server.py ×3, mcp_server.py, tool_router.py, zemax_worker.py) with `from opticcopilot.tools.helpers import create_tool_router; tool_router = create_tool_router()`
  - Delete `from opticcopilot.tools.registry import ToolRegistry, register_all` where no longer needed

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: create_tool_router() returns functional router
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.tools.helpers import create_tool_router; tr = create_tool_router(); tools = tr.list_tools(); print(f'OK: {len(tools)} tools')"
    Expected Result: prints "OK: N tools" with N >= 23
    Evidence: .sisyphus/evidence/audit-remediation/p1-4-router.txt
  ```

- [x] P1.5 Extract `get_zemax_connection()` to `zemax/helpers.py`

  **What to do**:
  - Create `src/opticcopilot/zemax/helpers.py`:
    ```python
    def get_zemax_connection() -> ZemaxConnection:
        from opticcopilot.zemax.connection import ZemaxConnection
        return ZemaxConnection()
    ```
  - Replace 9 call sites in server.py (asphere-optimize, glass-optimize, tolerancing, thermal, stray-light, multi-config, zemax/status, zemax/connect, autonomous-design routes)
  - Verify: `python -m py_compile src/opticcopilot/api/server.py`

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: server.py compiles after ZemaxConnection refactor
    Tool: Bash
    Steps:
      1. python -m py_compile src/opticcopilot/api/server.py
      2. python -c "from opticcopilot.api.server import create_app; print('OK')"
    Expected Result: exit 0, prints "OK"
    Evidence: .sisyphus/evidence/audit-remediation/p1-5-zemax.txt
  ```

- [x] P1.6 P1 regression — full test suite + API endpoints

  **What to do**:
  - Run `pytest tests/unit/ -q --tb=no` and compare pass/fail/error counts to baseline
  - If server is running, test: `/api/chat`, `/api/chat/stream`, `/api/explain`, `/api/autonomous-design`
  - Verify no NEW test failures introduced

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: no regression from P1 changes
    Tool: Bash
    Steps:
      1. pytest tests/unit/ -q --tb=no 2>&1 | Select-Object -Last 8
      2. python -c "import urllib.request,json; r=urllib.request.urlopen('http://127.0.0.1:8000/api/chat'); d=json.loads(r.read()); assert d['ok']; print('API OK')"
    Expected Result: same pass/fail/error as baseline; API returns ok
    Evidence: .sisyphus/evidence/audit-remediation/p1-6-regression.txt
  ```

---

### Wave P2: Error Handling + Init Consolidation

- [x] P2.1 Create `@handle_tool_errors` decorator + apply to optic_tools.py

  **What to do**:
  - Create `src/opticcopilot/tools/error_handler.py`:
    ```python
    def handle_tool_errors(tool_name: str):
        """Decorator catching standard tool exceptions, returning ToolResult.fail()."""
        def decorator(func):
            from functools import wraps
            @wraps(func)
            def wrapper(*args, **kwargs):
                try:
                    return func(*args, **kwargs)
                except (ImportError, AttributeError, RuntimeError, TypeError, ValueError, OSError) as e:
                    logger.error("%s failed: %%s (%%s)", tool_name, str(e), type(e).__name__)
                    return ToolResult.fail(ToolError(tool_name=tool_name, message=str(e)))
            return wrapper
        return decorator
    ```
  - Apply to all 20 tool functions in `optic_tools.py` that have the identical try/except pattern
  - Each function body becomes just the success path (remove the 7-exception try/except)
  - Verify: `python -m py_compile src/opticcopilot/tools/optic_tools.py`

  **Must NOT do**: Change any function's return type or success behavior

  **Recommended Agent Profile**: `unspecified-high` — mass refactoring across 20 functions

  **QA Scenarios**:
  ```
  Scenario: decorated tool still returns ToolResult on Zemax unavailable
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.tools.optic_tools import create_lens_system; r = create_lens_system(a=1); assert not r.success; print('OK: fail handled')"
    Expected Result: prints "OK: fail handled"
    Evidence: .sisyphus/evidence/audit-remediation/p2-1-decorator.txt
  ```

- [x] P2.2 Apply `@handle_tool_errors` to scan.py

  **What to do**:
  - Apply the same decorator to 5 scan functions in `zemax/scan.py`: `scan_radius`, `scan_thickness`, `scan_glass`, `scan_stop`, `scan_asphere`
  - Each function has identical try/except wrapping the `_run_analysis` and `_extract_metrics` calls
  - Verify: `python -m py_compile src/opticcopilot/zemax/scan.py`

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: scan.py compiles after decorator application
    Tool: Bash
    Steps:
      1. python -m py_compile src/opticcopilot/zemax/scan.py
      2. python -c "from opticcopilot.zemax.scan import scan_radius; print('import OK')"
    Expected Result: exit 0, prints "import OK"
    Evidence: .sisyphus/evidence/audit-remediation/p2-2-scan.txt
  ```

- [x] P2.3 Extract shared `_zemax_available()` check pattern

  **What to do**:
  - In `optic_tools.py`, the check `if not _zemax_available(): return ToolResult.fail(...)` appears in 14 tool functions
  - Move this guard into the `@handle_tool_errors` decorator as an optional `zemax_required=True` parameter
  - Or: create a second decorator `@requires_zemax` that wraps `@handle_tool_errors`
  - Apply to all 14 Zemax-dependent tool functions
  - Verify: `python -m py_compile src/opticcopilot/tools/optic_tools.py`

  **Must NOT do**: Apply to non-Zemax tools (search_optical_knowledge, generate_report, recommend_lens_form, etc.)

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: zemax tools return proper error when unavailable
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.tools.optic_tools import create_lens_system; r = create_lens_system(a=1); assert 'Zemax not connected' in r.error['message']; print('OK')"
    Expected Result: prints "OK"
    Evidence: .sisyphus/evidence/audit-remediation/p2-3-zemaxcheck.txt
  ```

- [x] P2.4 Consolidate LLMClient + ToolRegistry init in server.py

  **What to do**:
  - server.py currently has 4× `LLMClient()` and 3× `ToolRegistry()/register_all()/ToolRouter()` blocks
  - The 3 ToolRegistry blocks are already addressed by P1.4 (`create_tool_router()`)
  - For LLMClient: extract to module-level lazy singleton or factory function in `core/llm.py`
  - Replace all 4 `llm_client = LLMClient()` with `llm_client = get_llm_client()`
  - Verify: `python -m py_compile src/opticcopilot/api/server.py`

  **Recommended Agent Profile**: `unspecified-high`

  **QA Scenarios**:
  ```
  Scenario: server.py compiles after LLMClient consolidation
    Tool: Bash
    Steps:
      1. python -m py_compile src/opticcopilot/api/server.py
      2. python -c "from opticcopilot.api.server import create_app; print('OK')"
    Expected Result: exit 0, prints "OK"
    Evidence: .sisyphus/evidence/audit-remediation/p2-4-llm.txt
  ```

- [x] P2.5 P2 regression — test suite + API verification

  **What to do**:
  - Run `pytest tests/unit/ -q --tb=no` and compare to baseline
  - Test `/api/chat`, `/api/design`, `/api/analyze`, `/api/optimize` endpoints
  - Verify 23 tools in registry, all callable

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: no regression from P2 changes
    Tool: Bash
    Steps:
      1. pytest tests/unit/ -q --tb=no 2>&1 | Select-Object -Last 8
      2. python -c "from opticcopilot.tools.registry import ToolRegistry,register_all; r=ToolRegistry();register_all(r); print(f'Tools: {len(r.list_tools())}')"
    Expected Result: same pass/fail/error as baseline; 23 tools
    Evidence: .sisyphus/evidence/audit-remediation/p2-5-regression.txt
  ```

---

### Wave P3: Module Decomposition + Tool Integration

- [x] P3.1 Split optic_tools.py — extract lens operations module

  **What to do**:
  - Create `src/opticcopilot/tools/lens_ops.py` with 5 functions: `create_lens_system`, `open_lens_file`, `save_lens_file`, `analyze_lens`, `optimize_lens`
  - Move functions verbatim from `optic_tools.py` (keep decorators from P2)
  - Move related imports
  - In `optic_tools.py`: replace function bodies with imports from `lens_ops`
  - In `registry.py`: update imports to reference `lens_ops` module
  - Verify: `python -m py_compile` on all 3 files

  **Must NOT do**: Change function signatures, tool names, or decorator behavior

  **Recommended Agent Profile**: `unspecified-high`

  **QA Scenarios**:
  ```
  Scenario: lens_ops module imports and tools work
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.tools.registry import ToolRegistry,register_all; r=ToolRegistry();register_all(r); for t in ['create_lens_system','open_lens_file','save_lens_file','analyze_lens','optimize_lens']: assert t in r.list_tools(); print(f'OK: {t}')"
    Expected Result: prints "OK: [tool]" for each of 5 tools
    Evidence: .sisyphus/evidence/audit-remediation/p3-1-lensops.txt
  ```

- [x] P3.2 Split optic_tools.py — extract scanning module

  **What to do**:
  - Create `src/opticcopilot/tools/scanning.py` with 5 functions: `scan_parameter`, `scan_radius`, `scan_thickness`, `scan_glass`, `scan_stop`, `scan_asphere`
  - Move functions + imports from `optic_tools.py`
  - Update registry.py imports
  - Verify: `python -m py_compile` on all files

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: scanning tools registered and available
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.tools.registry import ToolRegistry,register_all; r=ToolRegistry();register_all(r); for t in ['scan_parameter','scan_radius','scan_thickness','scan_glass','scan_stop','scan_asphere']: assert t in r.list_tools(); print(f'OK: {t}')"
    Expected Result: prints OK for each of 6 tools
    Evidence: .sisyphus/evidence/audit-remediation/p3-2-scanning.txt
  ```

- [x] P3.3 Split optic_tools.py — knowledge, reporting, versioning

  **What to do**:
  - Create `src/opticcopilot/tools/knowledge.py`: `search_optical_knowledge`, `recommend_lens_form`, `search_lens_cases`, `build_intelligent_merit_tool`, `tune_weights_tool`
  - Create `src/opticcopilot/tools/reporting.py`: `generate_report`, `explain_decision_tool`
  - Create `src/opticcopilot/tools/versioning.py`: `compare_versions`, `save_snapshot`, `list_snapshots`, `restore_snapshot`
  - In `optic_tools.py`: replace with thin re-exports from sub-modules (keep backward compat)
  - Update `registry.py` to import from sub-modules
  - Verify: all 23 tools listed, all callable

  **Recommended Agent Profile**: `unspecified-high`

  **QA Scenarios**:
  ```
  Scenario: all tools accessible after split
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.tools.registry import ToolRegistry,register_all; r=ToolRegistry();register_all(r); tools=r.list_tools(); print(f'Total: {len(tools)}'); assert len(tools)==23"
    Expected Result: prints "Total: 23"
    Evidence: .sisyphus/evidence/audit-remediation/p3-3-split.txt
  ```

- [x] P3.4 Wire merit_intelligence tools into OptimizationAgent

  **What to do**:
  - Read `src/opticcopilot/agents/optimization.py` — find the optimization execution path
  - In the LLM execution (`execute_with_llm`), before calling the LLM, inject:
    ```python
    merit_result = self.tool_registry.call("build_intelligent_merit", efl=specs.get("efl"), ...)
    ```
  - Pass the generated merit config to the LLM context or the `build_merit_function` tool
  - After analysis, call `tune_weights` to adjust merit function weights
  - Ensure the pipeline stage in `pipeline.py` passes `specs` and `analysis_results` through TaskContext

  **Must NOT do**: Break the existing optimization flow when tools are unavailable

  **Recommended Agent Profile**: `deep` — requires understanding agent internals

  **QA Scenarios**:
  ```
  Scenario: merit tools are called during optimization stage
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.core.pipeline import run_design_pipeline; from opticcopilot.core.llm import LLMClient; from opticcopilot.tools.helpers import create_tool_router; r = run_design_pipeline('50mm F4 lens', LLMClient(), create_tool_router()); assert 'optimize' in r['stages']; print('OK')"
    Expected Result: prints "OK" — optimization stage runs without error
    Evidence: .sisyphus/evidence/audit-remediation/p3-4-merit.txt
  ```

- [x] P3.5 Wire search_lens_cases into LensArchitectAgent

  **What to do**:
  - Read `src/opticcopilot/agents/lens_architect.py` — find `_reason_lens_form()` or `execute_with_llm()`
  - Before reasoning about lens form, query similar cases:
    ```python
    case_result = self.tool_registry.call("search_lens_cases", specs={
        "focal_length": req.get("focal_length"),
        "f_number": req.get("f_number"),
        "fov": req.get("fov"),
    })
    ```
  - Pass matched cases to LLM context for form recommendation
  - Wire through pipeline.py TaskContext for LensArchitectAgent stage

  **Recommended Agent Profile**: `deep`

  **QA Scenarios**:
  ```
  Scenario: lens_cases queried during architect stage
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.core.pipeline import run_design_pipeline; from opticcopilot.core.llm import LLMClient; from opticcopilot.tools.helpers import create_tool_router; r = run_design_pipeline('cooke triplet design', LLMClient(), create_tool_router()); assert 'architect' in r['stages']; print('OK')"
    Expected Result: prints "OK"
    Evidence: .sisyphus/evidence/audit-remediation/p3-5-cases.txt
  ```

- [x] P3.6 Wire explain_decision into AnalysisAgent

  **What to do**:
  - Read `src/opticcopilot/agents/analysis.py` — find analysis execution path
  - After MTF/spot analysis, call `explain_decision` to generate Chinese explanation:
    ```python
    explanation = self.tool_registry.call("explain_decision", decision_type="analysis", context={"analysis_results": analysis_results}, result=analysis_result)
    ```
  - Include explanation in the agent's `final_response`
  - Update pipeline.py TaskContext for AnalysisAgent stage

  **Must NOT do**: Add explain_decision to _chat_stream or _chat_sync directly

  **Recommended Agent Profile**: `deep`

  **QA Scenarios**:
  ```
  Scenario: analysis stage includes explanation
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.core.pipeline import run_design_pipeline; from opticcopilot.core.llm import LLMClient; from opticcopilot.tools.helpers import create_tool_router; r = run_design_pipeline('50mm F4 lens', LLMClient(), create_tool_router()); out = r['stages']['analyze']['output']; print(f'Analysis output length: {len(out)}')"
    Expected Result: output contains analysis text
    Evidence: .sisyphus/evidence/audit-remediation/p3-6-explain.txt
  ```

- [x] P3.7 P3 regression — full test suite + all 23 tools verified

  **What to do**:
  - Run `pytest tests/unit/ -q --tb=no` — verify no new failures vs baseline
  - Test all 23 tools are callable via registry
  - Test all API endpoints (15 routes)
  - Restart server and verify `/api/chat` SSE streaming still works

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: comprehensive P3 regression
    Tool: Bash
    Steps:
      1. pytest tests/unit/ -q --tb=no 2>&1 | Select-Object -Last 8
      2. python -c "from opticcopilot.tools.registry import ToolRegistry,register_all; r=ToolRegistry();register_all(r); [r.call(t) for t in ['search_lens_cases','build_intelligent_merit','tune_weights','explain_decision']]; print('ALL 4 TOOLS OK')"
      3. python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/api/chat/stream?message=test').read()[:100])"
    Expected Result: no new test failures; 4 tools callable; SSE stream works
    Evidence: .sisyphus/evidence/audit-remediation/p3-7-regression.txt
  ```

---

### Wave P4: Architecture Modernization

- [x] P4.1 Revive AgentOrchestrator — orchestrate 3+ agents

  **What to do**:
  - Read existing `src/opticcopilot/agents/orchestrator.py` (if it exists) or create new
  - The orchestrator should:
    1. Accept a `TaskContext` and a list of agent instances
    2. Execute agents sequentially (or in DAG order for parallel)
    3. Pass results from one agent as context to the next
    4. Return aggregated `AgentResult`
  - Wire into `pipeline.py`: replace hardcoded agent calls with orchestrator
  - Minimum 3 agents orchestrated: Planner + KnowledgeAgent + LensArchitectAgent as first pass
  - Verify: `python -c "from opticcopilot.agents.orchestrator import AgentOrchestrator; print('OK')"`

  **Must NOT do**: Replace ALL 8 stages at once — start with 3, keep remaining stages as-is in pipeline.py

  **Recommended Agent Profile**: `deep`

  **QA Scenarios**:
  ```
  Scenario: orchestrator can execute 3 agents sequentially
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.agents.orchestrator import AgentOrchestrator; from opticcopilot.agents.base import TaskContext; from opticcopilot.agents.planner import PlannerAgent; from opticcopilot.agents.knowledge import KnowledgeAgent; orch = AgentOrchestrator([PlannerAgent(), KnowledgeAgent()]); task = TaskContext(goal='test'); result = orch.execute(task); print('OK:', result.success)"
    Expected Result: prints "OK: True/False"
    Evidence: .sisyphus/evidence/audit-remediation/p4-1-orchestrator.txt
  ```

- [x] P4.2 Add execute() fallback to OptimizationAgent

  **What to do**:
  - In `src/opticcopilot/agents/optimization.py`, add `execute(self, task: TaskContext) -> AgentResult` method
  - When `task.use_llm` is False or LLM unavailable, run rule-based optimization:
    1. Parse `task.context` for `system_id` and `cycles`
    2. Call `registry.call("optimize_lens", system_id=system_id, cycles=cycles)`
    3. Call `registry.call("build_intelligent_merit", ...)` for merit config
    4. Wrap result in `AgentResult`
  - The existing `execute_with_llm()` stays unchanged
  - Verify: `python -m py_compile src/opticcopilot/agents/optimization.py`

  **Must NOT do**: Remove or change `execute_with_llm()`

  **Recommended Agent Profile**: `unspecified-high`

  **QA Scenarios**:
  ```
  Scenario: execute() returns AgentResult without LLM
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.agents.optimization import OptimizationAgent; from opticcopilot.agents.base import TaskContext; agent = OptimizationAgent(); task = TaskContext(goal='optimize', use_llm=False, context={'system_id':'test','cycles':'3'}); result = agent.execute(task); print(f'OK: success={result.success}')"
    Expected Result: prints "OK: success=True/False" (False if no Zemax, but no crash)
    Evidence: .sisyphus/evidence/audit-remediation/p4-2-fallback.txt
  ```

- [x] P4.3 Add DI to pipeline.py — agent factory pattern

  **What to do**:
  - In `src/opticcopilot/core/pipeline.py`, add optional `agent_factory: Callable[[str], Any] | None = None` parameter to `run_design_pipeline()`
  - When `agent_factory` is provided, use it to create agents instead of direct import+instantiation
  - When `agent_factory` is None, fall back to current hardcoded behavior (backward compatible)
  - The factory maps names to classes: `{"planner": PlannerAgent, "knowledge": KnowledgeAgent, ...}`
  - Verify: existing tests pass (no factory = identical behavior)

  **Must NOT do**: Change the default behavior when no factory is provided

  **Recommended Agent Profile**: `deep`

  **QA Scenarios**:
  ```
  Scenario: pipeline works with and without factory
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.core.pipeline import run_design_pipeline; from opticcopilot.core.llm import LLMClient; from opticcopilot.tools.helpers import create_tool_router; r = run_design_pipeline('test', LLMClient(), create_tool_router()); assert r['ok']; print('OK: no factory')"
      2. python -c "from opticcopilot.core.pipeline import run_design_pipeline; from opticcopilot.core.llm import LLMClient; from opticcopilot.tools.helpers import create_tool_router; from opticcopilot.agents.planner import PlannerAgent; r = run_design_pipeline('test', LLMClient(), create_tool_router(), agent_factory=lambda n: {'planner':PlannerAgent}.get(n)()); print('OK: with factory')"
    Expected Result: both print "OK"
    Evidence: .sisyphus/evidence/audit-remediation/p4-3-di.txt
  ```

- [x] P4.4 Refactor cli.py to use ToolRouter

  **What to do**:
  - In `src/opticcopilot/cli.py`, replace direct Zemax module calls with ToolRouter
  - Current direct imports: `ZemaxConnection` for connect command, `run_mtf`/`run_spot` for analysis
  - Replace with:
    ```python
    from opticcopilot.tools.helpers import create_tool_router
    tool_router = create_tool_router()
    ```
  - `connect` → use `get_zemax_connection()` from P1.5
  - `analyze` → `tool_router.execute("analyze_lens", ...)`
  - `optimize` → `tool_router.execute("optimize_lens", ...)`
  - `report` → `tool_router.execute("generate_report", ...)`
  - Verify: `python -m py_compile src/opticcopilot/cli.py`

  **Must NOT do**: Change CLI argument names or help text

  **Recommended Agent Profile**: `unspecified-high`

  **QA Scenarios**:
  ```
  Scenario: cli.py compiles and version command works
    Tool: Bash
    Steps:
      1. python -m py_compile src/opticcopilot/cli.py
      2. python -m opticcopilot.cli --version
    Expected Result: exit 0, prints version
    Evidence: .sisyphus/evidence/audit-remediation/p4-4-cli.txt
  ```

- [x] P4.5 Fix AnalysisResult ABC + unify report.py

  **What to do**:
  - In `src/opticcopilot/core/types.py`, add `@abstractmethod` to `AnalysisResult`:
    ```python
    class AnalysisResult(ABC, BaseModel):
        @abstractmethod
        def summary(self) -> str: ...
    ```
  - Add `summary()` implementation to `MTFResult`, `SpotDiagramResult`, `RayFanResult`, `FieldCurvatureResult`, `DistortionResult`
  - In `src/opticcopilot/api/routes/report.py`, remove direct `ReportAgent.execute_with_llm()` calls (lines 107-118), use ToolRouter instead:
    ```python
    result = tool_router.execute("generate_report", system_id=..., analysis_results=...)
    ```

  **Recommended Agent Profile**: `quick`

  **QA Scenarios**:
  ```
  Scenario: AnalysisResult ABC has abstractmethod
    Tool: Bash
    Steps:
      1. python -c "from opticcopilot.core.types import AnalysisResult; assert hasattr(AnalysisResult, '__abstractmethods__'); print(f'Abstract methods: {AnalysisResult.__abstractmethods__}')"
    Expected Result: prints abstract methods (not empty set)
    Evidence: .sisyphus/evidence/audit-remediation/p4-5-abc.txt
  ```

- [x] P4.6 Final regression — full test suite + all 15 API routes

  **What to do**:
  - Run `pytest tests/unit/ -q --tb=no` and compare to P0 baseline
  - Test ALL API routes: `/`, `/api/chat`, `/api/chat/stream`, `/api/design`, `/api/analyze`, `/api/optimize`, `/api/report`, `/api/autonomous-design`, `/api/knowledge`, `/api/review`, `/api/batch-optimize`, `/api/skills`, `/api/outputs`, `/api/upload`, `/api/explain`
  - Verify 23 tools in registry
  - Restart server and verify all routes return expected status

  **Recommended Agent Profile**: `unspecified-high`

  **QA Scenarios**:
  ```
  Scenario: comprehensive final regression
    Tool: Bash
    Steps:
      1. pytest tests/unit/ -q --tb=no 2>&1 | Select-Object -Last 10
      2. python -c "import urllib.request; [print(f'/{p}', urllib.request.urlopen(f'http://127.0.0.1:8000/{p}').status) for p in ['','api/chat/stream?message=test']]"
      3. python -c "from opticcopilot.tools.registry import ToolRegistry,register_all; r=ToolRegistry();register_all(r); assert len(r.list_tools())==23; print('23 tools OK')"
    Expected Result: no new test failures; routes return expected codes; 23 tools
    Evidence: .sisyphus/evidence/audit-remediation/p4-6-final.txt
  ```

---

## Final Verification Wave

- [x] F1. **Test Suite**: `pytest tests/unit/ -q` → no NEW failures vs baseline
- [x] F2. **API Regression**: All 15 routes return expected structure (curl verification)
- [x] F3. **Import Sanity**: `python -c "from opticcopilot.api.server import create_app"` succeeds
- [x] F4. **Tool Count**: `registry.list_tools()` returns 23 tools with unchanged names

---

## Commit Strategy

- **P0**: `chore(test): establish test baseline, mark xfail, fix chat pipeline test`
- **P1**: `refactor(dedup): eliminate chat.py pipeline duplicate, dead imports, shared utilities`
- **P2**: `refactor(errors): consolidate error handling, extract decorators and factories`
- **P3**: `refactor(tools): split optic_tools.py by domain, wire tools into agents`
- **P4**: `feat(arch): revive AgentOrchestrator, DI for pipeline, cli.py refactor`

---

## Success Criteria

### Verification Commands
```bash
# Baseline
pytest tests/unit/ --ignore=tests/unit/test_chat_pipeline.py --ignore=tests/unit/test_cli.py --ignore=tests/unit/test_llm_client.py -q

# After each wave
pytest tests/unit/ -q 2>&1 | tail -5

# API regression
python -c "import urllib.request,json;r=urllib.request.urlopen('http://127.0.0.1:8000/api/chat');d=json.loads(r.read());assert d['ok']"
python -c "import urllib.request,json;r=urllib.request.urlopen('http://127.0.0.1:8000/api/explain');d=json.loads(r.read());assert d['ok']"

# Tool count
python -c "from opticcopilot.tools.registry import ToolRegistry,register_all;r=ToolRegistry();register_all(r);assert len(r.list_tools())==23"
```

### Final Checklist
- [ ] All "Must Have" present
- [ ] All "Must NOT Have" absent
- [ ] No NEW test failures vs baseline
- [ ] Server running, all routes 200 OK
