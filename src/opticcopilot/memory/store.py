"""Design Memory Store — high-level API for the Optical Memory System."""

from __future__ import annotations

from typing import Any

from opticcopilot.memory.design_record import DesignRecord
from opticcopilot.memory.history_db import DesignHistoryDB


class DesignMemory:
    """High-level store wrapping DesignHistoryDB with semantic operations.

    Provides remember/recall/forget/summarize semantics over the raw
    database CRUD, making the memory system feel like a knowledge
    repository rather than a raw database.
    """

    def __init__(self, db_path: str = "data/design_history.db") -> None:
        self._db = DesignHistoryDB(db_path)

    def remember(self, record: DesignRecord) -> str:
        """Persist a design record and return its ID."""
        return self._db.create(record)

    def recall(self, design_id: str) -> DesignRecord | None:
        """Retrieve a design by ID."""
        return self._db.get(design_id)

    def forget(self, design_id: str) -> bool:
        """Soft-delete a design record."""
        return self._db.delete(design_id)

    def search(self, requirements: dict[str, Any]) -> list[DesignRecord]:
        """Find designs matching given requirements."""
        return self._db.search(requirements)

    def recent(self, limit: int = 20) -> list[DesignRecord]:
        """Return the most recent designs."""
        return self._db.list_all(limit=limit)

    def successful(self, limit: int = 20) -> list[DesignRecord]:
        """Return recently completed (successful) designs."""
        results = self._db.list_all(limit=200)
        return [r for r in results if r.status == "complete"][:limit]

    def summarize(self) -> dict[str, Any]:
        """Return aggregate statistics about the memory."""
        stats = self._db.get_stats()
        recent = self.recent(5)
        stats["recent_designs"] = [
            {
                "id": r.id,
                "status": r.status,
                "efl": r.requirements.get("efl"),
                "f_number": r.requirements.get("f_number"),
            }
            for r in recent
            if r.id
        ]
        return stats

    def count(self) -> int:
        """Return total number of designs in memory."""
        return self._db.get_stats()["total_records"]

    def close(self) -> None:
        self._db.close()
