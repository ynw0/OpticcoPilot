## Learnings — Optical Memory System

### 2026-05-26 — history_db.py creation

- **Package structure**: `src/opticcopilot/memory/` — Python path requires `PYTHONPATH=src` or installed package (setuptools `where = ["src"]` in pyproject.toml)
- **DesignRecord fields** (from `design_record.py`):
  - `id`, `requirements` (dict), `lens_structure` (dict|null), `performance_metrics` (dict|null), `status` (str), `reasoning_trace` (list), `merit_config` (dict|null), `created_at`, `updated_at`
- **SQLite table column mapping**:
  - `requirements_json` → `record.requirements`
  - `lens_structure_json` → `record.lens_structure`
  - `metrics_json` → `record.performance_metrics`
  - `reasoning_trace_json` → `record.reasoning_trace`
  - `merit_json` → `record.merit_config`
- **`search()`** supports two key types: `status` (exact match on column) and any other key (searched via `json_extract(requirements_json, $.key)`)
- **`__init__.py`** already existed with correct imports — only needed to create `history_db.py`
- No external dependencies — only `sqlite3`, `json`, `uuid`, `datetime` from stdlib
- **Verification**: All CRUD operations + search + stats + delete-missing all pass

### Conventions
- `sqlite3.Row` row factory for dict-like access
- `from __future__ import annotations` for forward-reference type hints
- JSON serialization for all complex types (dict, list)
- UUID auto-generation on create when `record.id` is None
- ISO 8601 timestamps with UTC timezone on create
