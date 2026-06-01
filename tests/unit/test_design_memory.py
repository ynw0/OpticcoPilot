"""Tests for the Optical Memory System (Phase 8)."""

from __future__ import annotations

import sqlite3

from opticcopilot.memory import DesignRecord, DesignHistoryDB
from opticcopilot.memory.patterns import extract_design_rules, extract_glass_patterns
from opticcopilot.memory.similarity import find_similar
from opticcopilot.memory.store import DesignMemory


class TestDesignRecord:
    def test_default_values(self):
        r = DesignRecord()
        assert r.status == "created"
        assert r.requirements == {}
        assert r.reasoning_trace == []

    def test_custom_fields(self):
        r = DesignRecord(
            requirements={"efl": 50},
            status="complete",
            reasoning_trace=["Step 1"],
        )
        assert r.requirements["efl"] == 50
        assert r.status == "complete"
        assert len(r.reasoning_trace) == 1

    def test_to_dict(self):
        r = DesignRecord(requirements={"efl": 100})
        d = r.model_dump()
        assert d["requirements"]["efl"] == 100


class TestDesignHistoryDB:
    def test_create_and_get(self):
        db = DesignHistoryDB(":memory:")
        r = DesignRecord(requirements={"efl": 50, "f_number": 4.0})
        rid = db.create(r)
        found = db.get(rid)
        assert found is not None
        assert found.requirements["efl"] == 50

    def test_decision_history_roundtrip(self):
        db = DesignHistoryDB(":memory:")
        r = DesignRecord(
            requirements={"efl": 50},
            decision_history=[
                {
                    "stage": "lens_form",
                    "source": "user",
                    "chosen_value": {"lens_form": "cooke_triplet"},
                    "rationale": "User confirmed lens form.",
                }
            ],
        )
        rid = db.create(r)
        found = db.get(rid)
        assert found is not None
        assert found.decision_history[0]["stage"] == "lens_form"
        assert found.decision_history[0]["source"] == "user"

    def test_existing_database_gets_decision_history_column(self, tmp_path):
        db_path = tmp_path / "old_history.db"
        conn = sqlite3.connect(db_path)
        conn.execute(
            """CREATE TABLE designs (
                id TEXT PRIMARY KEY,
                requirements_json TEXT,
                lens_structure_json TEXT,
                metrics_json TEXT,
                status TEXT DEFAULT 'created',
                reasoning_trace_json TEXT,
                merit_json TEXT,
                created_at TEXT,
                updated_at TEXT
            )"""
        )
        conn.commit()
        conn.close()

        db = DesignHistoryDB(str(db_path))
        rid = db.create(
            DesignRecord(
                requirements={"efl": 50},
                decision_history=[{"stage": "starting_point", "source": "auto"}],
            )
        )

        found = db.get(rid)
        assert found is not None
        assert found.decision_history[0]["stage"] == "starting_point"

    def test_list_all(self):
        db = DesignHistoryDB(":memory:")
        for i in range(5):
            db.create(DesignRecord(requirements={"efl": 10 + i}))
        results = db.list_all()
        assert len(results) == 5

    def test_delete(self):
        db = DesignHistoryDB(":memory:")
        rid = db.create(DesignRecord(requirements={}))
        assert db.delete(rid) is True
        assert db.get(rid) is None

    def test_search(self):
        db = DesignHistoryDB(":memory:")
        db.create(DesignRecord(requirements={"efl": 50, "f_number": 4}))
        db.create(DesignRecord(requirements={"efl": 100, "f_number": 8}))
        results = db.search({"efl": 50})
        assert len(results) >= 1

    def test_get_stats(self):
        db = DesignHistoryDB(":memory:")
        for _ in range(3):
            db.create(DesignRecord(requirements={}, status="complete"))
        db.create(DesignRecord(requirements={}, status="failed"))
        stats = db.get_stats()
        assert stats["total_records"] == 4
        assert "complete" in stats["by_status"]
        assert "failed" in stats["by_status"]

    def test_empty_stats(self):
        db = DesignHistoryDB(":memory:")
        stats = db.get_stats()
        assert stats["total_records"] == 0


class TestDesignMemory:
    def test_remember_and_recall(self):
        mem = DesignMemory(":memory:")
        r = DesignRecord(requirements={"efl": 25})
        rid = mem.remember(r)
        assert mem.recall(rid) is not None

    def test_count(self):
        mem = DesignMemory(":memory:")
        mem.remember(DesignRecord(requirements={}))
        mem.remember(DesignRecord(requirements={}))
        assert mem.count() == 2


class TestPatternExtraction:
    def test_extract_from_empty(self):
        rules = extract_design_rules([])
        assert rules == []

    def test_extract_glass_patterns(self):
        patterns = extract_glass_patterns([])
        assert patterns == []


class TestSimilaritySearch:
    def test_find_similar(self):
        db = DesignHistoryDB(":memory:")
        db.create(DesignRecord(requirements={"efl": 50, "f_number": 4, "fov": 10}, status="complete"))
        db.create(DesignRecord(requirements={"efl": 55, "f_number": 4, "fov": 12}, status="complete"))
        db.create(DesignRecord(requirements={"efl": 200, "f_number": 8, "fov": 2}, status="complete"))
        results = find_similar(db, {"efl": 52, "f_number": 4, "fov": 11})
        assert len(results) > 0
        assert results[0][1] > 0.7  # top match should be highly similar
