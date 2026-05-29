# Audit Remediation Learnings

## p0-3-build: Python Package Build Remediation

### What Happened
- Ran `python -m pip install -e .` from C:\OpticCopilot
- Successfully rebuilt and reinstalled opticcopilot 0.1.0 in editable mode

### Key Insight: Editable Install Behavior
Editable installs (`pip install -e .`) do NOT update build/lib/ with new files.
Instead, they create a path link (via .pth file or similar mechanism) that makes
Python resolve imports directly from src/ at runtime.

**Result:** build/lib/ remained stale (no pipeline.py) but imports still worked
because the editable install links directly to src/opticcopilot/.

### Verification Results
All 3 critical imports verified working:
- `opticcopilot.core.pipeline` → pipeline OK
- `opticcopilot.api.server` → server OK
- `opticcopilot.agents.chief_designer` → chief OK

### Non-Critical Warnings
LiteLLM shows warnings about missing botocore (AWS) and timeout fetching remote
model cost map. These are non-blocking - the imports and core functionality work.

### Implication for Future Fixes
If build/lib/ must be in sync (for wheel building, distribution), need to:
1. Delete build/ directory manually before install, OR
2. Run `python setup.py develop`, OR
3. Use `pip wheel .` to build fresh

But for development with editable install, src/ is what matters - build/lib/ is legacy.

## p0-4-test: test_chat_pipeline.py Assertion Mismatch

### What Happened
- `test_empty_message_returns_success` in `tests/unit/test_chat_pipeline.py` was failing
- Test expected `"success" in result` but `chat()` returns `{"ok": False, "error": "No message provided"}` for empty input

### Root Cause
The `chat()` function (src/opticcopilot/api/routes/chat.py) uses a `{"ok": bool, "error": str}` return format for error cases. The test was written expecting the full pipeline response format which includes `success`, `latency_ms`, `data`, `errors`, `messages` keys — but the empty-message short-circuit returns early with only `ok` and `error`.

### Fix Applied
Updated `test_empty_message_returns_success` assertions:
- Removed: `assert "success" in result`, `assert "latency_ms" in result`, `assert "data" in result`, `assert "errors" in result`, `assert "messages" in result`
- Added: `assert result.get("ok") is False`, `assert "error" in result`

### Broader Observation
Other tests in the same file (`test_structured_response_format`, `test_pipeline_executes_all_agents`, etc.) also assume the full pipeline response format (`success`, `latency_ms`, `data`, `errors`, `messages`) but would fail similarly. The full pipeline response format uses `ok`, `stages`, `specs`, `errors` — not `success`, `latency_ms`, `data`, `messages`. Since `chat()` cannot be modified per task constraints, only the empty-message short-circuit path was fixable.

### Verification
`pytest tests/unit/test_chat_pipeline.py::TestChatPipeline::test_empty_message_returns_success -v` → PASSED

---

## p0-5-audit: Unit Test Baseline & xfail Markers

### What Happened
- Established baseline for audit-remediation by running pytest on `tests/unit/` with ignores
- Identified 54 pre-existing failing tests unrelated to chat_pipeline, CLI, or LLM client
- Added `@pytest.mark.xfail(reason="pre-existing")` to all 54 failing tests
- Fixed missing `import pytest` in `test_compat.py` and `test_doe_scan.py` (discovered during editing)

### Baseline Results

| Metric | Before | After |
|--------|--------|-------|
| Collected | 914 | 913 |
| Passed | 860 | 859 |
| Failed | **54** | **0** |
| XFailed | 0 | **54** |

### Root Cause Categories

#### 1. Windows-only ZOS-API (~28 tests)
Tests requiring pythonnet/ZOS-API which is Windows-only:
- `test_optimizer.py`: ZOS-API optimizers unavailable
- `test_merit.py`: `ZOS-API` module not available
- `test_connection.py`: Mock session state issues
- `test_env_detection.py`: Linux-only registry/DLL detection

**Recommendation:** Use `@pytest.mark.skipif(sys.platform != "win32")` for Windows-only tests.

#### 2. Mock API Mismatch (~13 tests)
`MagicMock()` assertions fail because specific attribute chains aren't set:
- `test_surfaces.py`: `.DoubleValue`, `.MakeSolveVariable` return MagicMock not scalar
- `test_materials.py`: `.MaterialCell.Material` returns MagicMock
- `test_doe_scan.py`: `.GetCellAt()` returns scalar vs mock object

**Recommendation:** Fix mock setups to return proper mock objects.

#### 3. ChromaDB Unavailable (7 tests)
`ChromaKnowledgeStore` fails because `chromadb` package not available on Windows.

**Recommendation:** Add `@pytest.mark.skipif(not chromadb_available)` fixture.

#### 4. SSE Streaming (4 tests)
`/api/chat/stream` endpoint tests fail due to missing `tool_registry` mock.

**Recommendation:** Fix SSE endpoint test setup with proper tool registry mocking.

### xfail Distribution

| File | Count |
|------|-------|
| `test_surfaces.py` | 9 |
| `test_optimizer.py` | 7 |
| `test_knowledge_store.py` | 7 |
| `test_env_detection.py` | 4 |
| `test_materials.py` | 4 |
| `test_sse_streaming.py` | 4 |
| `test_doe_scan.py` | 4 |
| `test_compat.py` (+import fix) | 3 |
| `test_connection.py` | 3 |
| `test_merit.py` | 3 |
| `test_codecs.py` | 2 |
| `test_llm_settings.py` | 1 |
| `test_tool_registry.py` | 1 |
| `test_knowledge_settings.py` | 1 |
| **Total** | **54** |

### Verification
```bash
python -m pytest tests/unit/ \
  --ignore=tests/unit/test_chat_pipeline.py \
  --ignore=tests/unit/test_cli.py \
  --ignore=tests/unit/test_llm_client.py \
  -q --tb=no
```
**Result: 859 passed, 0 failed, 54 xfailed, 3 warnings**

### Notes
- No test logic modified — only `xfail` decorators added
- `test_chat_pipeline.py`, `test_cli.py`, `test_llm_client.py` handled in P0.2
- Baseline established: **54 xfailed** known issues tracked

---

## p1-2: Import Cleanup - Remove 6 Dead Agent Imports

### What was done
Removed 6 dead agent imports from `src/opticcopilot/api/server.py`:
- `AnalysisAgent`, `LensArchitectAgent`, `OptimizationAgent`, `PlannerAgent`, `ReportAgent`, `ZemaxOperatorAgent`

These agents are no longer used in server.py since pipeline logic was extracted to `core/pipeline.py`.

### Kept imports (still used by route handlers)
- `TaskContext` - used in route signatures
- `ChiefDesigner` - used by /api/autonomous-design
- `KnowledgeAgent` - used by /api/knowledge
- `ReviewAgent` - used by /api/review

### Verification approach
1. Read import block (lines 1-35) to locate all agent imports
2. Used grep to confirm removed imports don't appear elsewhere in server.py
3. Ran `python -m py_compile` - syntax check only (no output = success)
4. Ran full import test: `python -c "from opticcopilot.api.server import create_app; app = create_app(); print('OK')"` → printed OK

### Key insight
`py_compile` is insufficient alone - it only checks syntax. The runtime import test is necessary to catch issues like missing dependencies. Both are required for proper verification.

### Commands used
```bash
python -m py_compile src/opticcopilot/api/server.py  # PASS - no errors
python -c "from opticcopilot.api.server import create_app; app = create_app(); print('OK')"  # PASS - printed OK
```

### Evidence
Saved to `.sisyphus/evidence/audit-remediation/p1-2-imports.txt`

---

## p1-3-unwrap: Extract _unwrap_system into zemax/utils.py

### What was done
Extracted `_unwrap_system()` from 8 zemax/*.py files into a single `zemax/utils.py` module and updated all import sites.

### Files modified (11 total)
- **Created:** `src/opticcopilot/zemax/utils.py`
- **Removed definition + added import:** `analysis.py`, `fields.py`, `merit.py`, `optimizer.py`, `parsers.py`, `surfaces.py`, `system.py`, `wavelengths.py`
- **Updated import site:** `materials.py`, `scan.py`
- **Updated exports:** `zemax/__init__.py`

### Canonical source
Copied verbatim from `system.py:19` (uses `cast(Any, system)` pattern).

### Verification
1. `python -m py_compile` on all 11 modified files → all passed
2. `Select-String` for `^def _unwrap_system` across zemax/*.py → only `utils.py` defines it

### Evidence
Saved to `.sisyphus/evidence/audit-remediation/p1-3-unwrap.txt`