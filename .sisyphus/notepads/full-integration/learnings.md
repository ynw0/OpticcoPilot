# Full-Integration Learnings

## 2026-05-27

### `/api/chat` → 8-Agent Pipeline Migration

**Task**: Migrate `POST /api/chat` from old stub `chat.chat()` to new 8-agent pipeline.

**Changes made to `src/opticcopilot/api/server.py`**:
1. Added `_chat_sync(message: str) -> dict[str, object]` inside `create_app()` (lines 75-360 approx)
2. Modified `api_chat()` to call `_chat_sync()` with message extraction and empty-message guard

**`_chat_sync` vs `_chat_stream`**:
- `_chat_stream` (async generator, ~line 399): yields SSE events via `yield _event(...)`
- `_chat_sync` (sync def, ~line 75): collects all stage outputs into string variables, returns structured dict
- Both share identical stage logic, same agent calls, same error handling patterns

**Return shape**:
```python
{
    "ok": True,
    "stages": {
        "plan": {"output": plan_text, "success": True},
        "knowledge": {"output": knowledge_text, "success": True},
        "architect": {"output": architect_text, "success": True},
        "design": {"output": design_text, "success": True, "data": design_dict},
        "optimize": {"output": optimize_text, "success": True},
        "analyze": {"output": analyze_text, "success": True},
        "report": {"output": report_text, "success": True},
        "review": {"output": review_text, "success": True},
    },
    "specs": specs,
    "errors": [],
}
```

**Key notes**:
- `chat` module import kept (line 26) — not used by `api_chat` anymore but removed only if caller explicitly requests
- `_chat_stream` untouched — works for SSE `/api/chat/stream`
- Agents' `execute_with_llm()` are sync internally (call `llm_client.complete()` not `complete_async`)
- `ChiefDesigner.design()` is sync — no changes needed
