"""SQLite CRUD for optical design history records."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from opticcopilot.memory.design_record import DesignRecord


class DesignHistoryDB:
    """SQLite-backed CRUD store for DesignRecord instances.

    Provides full create, read, update, delete, search, and statistics
    operations over a local SQLite database.
    """

    def __init__(self, db_path: str) -> None:
        """Open or create the SQLite database and ensure the table exists.

        Args:
            db_path: Path to the SQLite database file (``':memory:'`` for in-memory).
        """
        self._conn = sqlite3.connect(db_path)
        self._conn.row_factory = sqlite3.Row
        self._create_table()

    def _create_table(self) -> None:
        """Create the ``designs`` table if it does not already exist."""
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS designs (
                id TEXT PRIMARY KEY,
                requirements_json TEXT,
                lens_structure_json TEXT,
                metrics_json TEXT,
                status TEXT DEFAULT 'created',
                reasoning_trace_json TEXT,
                decision_history_json TEXT,
                merit_json TEXT,
                created_at TEXT,
                updated_at TEXT
            )"""
        )
        columns = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(designs)").fetchall()
        }
        if "decision_history_json" not in columns:
            self._conn.execute(
                "ALTER TABLE designs ADD COLUMN decision_history_json TEXT"
            )
        self._conn.commit()

    # ------------------------------------------------------------------
    # Row conversion helpers
    # ------------------------------------------------------------------

    def _row_to_record(self, row: sqlite3.Row) -> DesignRecord:
        """Convert a database row into a :class:`DesignRecord`."""
        return DesignRecord(
            id=row["id"],
            requirements=json.loads(row["requirements_json"] or "{}"),
            lens_structure=json.loads(row["lens_structure_json"] or "null"),
            performance_metrics=json.loads(row["metrics_json"] or "null"),
            status=row["status"],
            reasoning_trace=json.loads(row["reasoning_trace_json"] or "[]"),
            decision_history=json.loads(row["decision_history_json"] or "[]"),
            merit_config=json.loads(row["merit_json"] or "null"),
            created_at=row["created_at"] or "",
            updated_at=row["updated_at"] or "",
        )

    def _record_to_row(self, record: DesignRecord) -> tuple:
        """Encode a :class:`DesignRecord` into a tuple of column values."""
        return (
            record.id,
            json.dumps(record.requirements),
            json.dumps(record.lens_structure),
            json.dumps(record.performance_metrics),
            record.status,
            json.dumps(record.reasoning_trace),
            json.dumps(record.decision_history),
            json.dumps(record.merit_config),
            record.created_at,
            record.updated_at,
        )

    # ------------------------------------------------------------------
    # CRUD operations
    # ------------------------------------------------------------------

    def create(self, record: DesignRecord) -> str:
        """Persist a design record and return its assigned ID.

        An auto-generated UUID and timestamps are added if the record
        does not already provide them.
        """
        if not record.id:
            record.id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        if not record.created_at:
            record.created_at = now
        record.updated_at = now

        values = self._record_to_row(record)
        self._conn.execute(
            """INSERT INTO designs (
                id, requirements_json, lens_structure_json, metrics_json,
                status, reasoning_trace_json, decision_history_json, merit_json,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            values,
        )
        self._conn.commit()
        return record.id

    def get(self, design_id: str) -> DesignRecord | None:
        """Retrieve a single design record by its ID.

        Returns ``None`` when no matching record exists.
        """
        row = self._conn.execute(
            "SELECT * FROM designs WHERE id = ?", (design_id,)
        ).fetchone()
        if row is None:
            return None
        return self._row_to_record(row)

    def search(self, query: dict[str, Any]) -> list[DesignRecord]:
        """Return records matching arbitrary field filters.

        Supported query keys:

        * ``"status"`` — exact match on the status column.
        * Any other key — searched inside the ``requirements`` JSON
          column via ``json_extract``.

        Multiple keys are combined with ``AND``.
        """
        where_clauses: list[str] = []
        params: list[Any] = []

        for key, value in query.items():
            if key == "status":
                where_clauses.append("status = ?")
                params.append(value)
            else:
                where_clauses.append("json_extract(requirements_json, ?) = ?")
                params.append(f"$.{key}")
                params.append(value)

        sql = "SELECT * FROM designs"
        if where_clauses:
            sql += " WHERE " + " AND ".join(where_clauses)
        sql += " ORDER BY created_at DESC"

        rows = self._conn.execute(sql, params).fetchall()
        return [self._row_to_record(r) for r in rows]

    def list_all(self, limit: int = 100, offset: int = 0) -> list[DesignRecord]:
        """Return paginated design records ordered by creation time (newest first)."""
        rows = self._conn.execute(
            "SELECT * FROM designs ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def delete(self, design_id: str) -> bool:
        """Remove a design record by ID.

        Returns ``True`` if a row was actually deleted, ``False`` otherwise.
        """
        cursor = self._conn.execute("DELETE FROM designs WHERE id = ?", (design_id,))
        self._conn.commit()
        return cursor.rowcount > 0

    # ------------------------------------------------------------------
    # Statistics
    # ------------------------------------------------------------------

    def get_stats(self) -> dict[str, Any]:
        """Return summary statistics about the design history.

        Returns a dict with keys ``total_records`` and ``by_status``
        (a mapping of each status to its count).
        """
        total = self._conn.execute("SELECT COUNT(*) FROM designs").fetchone()[0]
        by_status: dict[str, int] = {}
        for row in self._conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM designs GROUP BY status"
        ).fetchall():
            by_status[row["status"]] = row["cnt"]
        return {
            "total_records": total,
            "by_status": by_status,
        }
