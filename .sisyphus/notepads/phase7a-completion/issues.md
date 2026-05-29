# Phase 7a Scope Fidelity Check — Issues

## F4: Template Path Fix is Incorrect

**Date:** 2026-05-26

### Finding
The template path "fix" on line 27 of `src/opticcopilot/api/server.py` points to a non-existent directory:

```python
_TEMPLATE_DIR = Path(__file__).parents[2] / "web" / "templates"
```

- **Current resolution:** `/home/ynw/OpticCopilot/src/web/templates/` — DOES NOT EXIST
- **Correct resolution:** `/home/ynw/OpticCopilot/src/opticcopilot/web/templates/` — EXISTS
- **Fix required:** Change `parents[2]` to `parents[1]`

### Root Cause
Mis-counting of parent directories. `server.py` is at `src/opticcopilot/api/server.py`:
- `parents[0]` = `src/opticcopilot/api/`
- `parents[1]` = `src/opticcopilot/` ← correct: leads to `src/opticcopilot/web/templates/`
- `parents[2]` = `src/` ← WRONG: leads to `src/web/templates/` (doesn't exist)

## F1: Plan Compliance Audit — Additional Findings

**Date:** 2026-05-26

### Confirmed: Template Path Bug (Must Have #1)
Same as F4 finding above. The path is absolute but wrong. `parents[2]` → `src/web/templates/` (missing). Should be `parents[1]` → `src/opticcopilot/web/templates/`.

### Additional: No Git History
Cannot verify diffs. All source files have identical timestamps (2026-05-25 18:15). Must NOT Have items (no frontend changes, no new endpoints, no model/schema changes) rely on content inspection only — cannot confirm they represent zero delta from a baseline.
