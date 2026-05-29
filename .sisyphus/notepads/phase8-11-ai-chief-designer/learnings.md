# Phase 8-11: AI Chief Designer — Learnings

## Optical Memory System — Design History Database

### Created Files
- `src/opticcopilot/memory/__init__.py` — exports `DesignRecord`, `DesignHistoryDB`
- `src/opticcopilot/memory/design_record.py` — Pydantic v2 BaseModel
- `src/opticcopilot/memory/history_db.py` — SQLite CRUD (sqlite3 stdlib)

### Conventions Followed
- `from __future__ import annotations` at top (project standard)
- Pydantic v2 `BaseModel` with `Field(default_factory=dict/list)` for mutable defaults
- Module docstrings and class docstrings matching `core/types.py` style
- No external dependencies (sqlite3, json, uuid, datetime from stdlib)
- ISO 8601 timestamps with `timezone.utc`
- `check_same_thread=False` for sqlite3 (avoids threading issues in potential future async usage)

### Bug Fixed
- `json_extract` comparison in `search()`: initially passed `json.dumps(value)` as the comparison value, but `json_extract` returns SQLite-native values. Fixed by passing raw Python values instead of JSON-encoded strings.

### Verified
- All imports work
- `DesignRecord` defaults and field validation
- Full CRUD: create, get, list_all, search (string + numeric), delete (soft), get_stats
- Context manager (`__enter__`/`__exit__`) works
