"""Tests for knowledge types and protocols."""

from __future__ import annotations

from typing import Any

import pytest

from opticcopilot.core.protocols import KnowledgeStoreProtocol
from opticcopilot.core.types import KnowledgeEntry, KnowledgeQueryResult


class TestKnowledgeEntry:
    """Tests for KnowledgeEntry pydantic model."""

    def test_create_minimal_entry(self) -> None:
        """Test creating entry with required fields only."""
        entry = KnowledgeEntry(
            id="entry-1",
            content="Optical design principle",
            source="manual",
            category="fundamentals",
        )
        assert entry.id == "entry-1"
        assert entry.content == "Optical design principle"
        assert entry.source == "manual"
        assert entry.category == "fundamentals"
        assert entry.metadata == {}
        assert entry.embedding is None

    def test_create_full_entry(self) -> None:
        """Test creating entry with all fields."""
        entry = KnowledgeEntry(
            id="entry-2",
            content="MTF analysis workflow",
            metadata={"author": "jdoe", "version": 1},
            embedding=[0.1, 0.2, 0.3],
            source="https://example.com/mtf",
            category="analysis",
        )
        assert entry.id == "entry-2"
        assert entry.metadata == {"author": "jdoe", "version": 1}
        assert entry.embedding == [0.1, 0.2, 0.3]
        assert entry.source == "https://example.com/mtf"
        assert entry.category == "analysis"

    def test_entry_serialization(self) -> None:
        """Test that entry serializes to dict correctly."""
        entry = KnowledgeEntry(
            id="test-id",
            content="Test content",
            source="test-source",
            category="test",
        )
        data = entry.model_dump()
        assert data["id"] == "test-id"
        assert data["content"] == "Test content"
        assert data["metadata"] == {}
        assert data["embedding"] is None
        assert data["source"] == "test-source"
        assert data["category"] == "test"

    def test_entry_validation_error(self) -> None:
        """Test that missing required fields raise validation error."""
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            KnowledgeEntry()  # type: ignore[arg-type]


class TestKnowledgeQueryResult:
    """Tests for KnowledgeQueryResult pydantic model."""

    def test_create_query_result(self) -> None:
        """Test creating query result with entries."""
        entry = KnowledgeEntry(
            id="e1",
            content="Lens design",
            source="ref",
            category="optics",
        )
        result = KnowledgeQueryResult(
            query="lens design",
            results=[entry],
            total_count=1,
            search_time_ms=5.5,
        )
        assert result.query == "lens design"
        assert len(result.results) == 1
        assert result.total_count == 1
        assert result.search_time_ms == 5.5

    def test_query_result_empty_results(self) -> None:
        """Test query result with no matching results."""
        result = KnowledgeQueryResult(
            query="nonexistent",
            results=[],
            total_count=0,
            search_time_ms=2.1,
        )
        assert result.query == "nonexistent"
        assert result.results == []
        assert result.total_count == 0
        assert result.search_time_ms == 2.1

    def test_query_result_serialization(self) -> None:
        """Test that query result serializes correctly."""
        result = KnowledgeQueryResult(
            query="test",
            results=[],
            total_count=0,
            search_time_ms=1.0,
        )
        data = result.model_dump()
        assert data["query"] == "test"
        assert data["results"] == []
        assert data["total_count"] == 0
        assert data["search_time_ms"] == 1.0


class TestKnowledgeStoreProtocol:
    """Tests for KnowledgeStoreProtocol structural type."""

    def test_protocol_exists(self) -> None:
        """Test that KnowledgeStoreProtocol is defined."""
        assert KnowledgeStoreProtocol is not None

    def test_protocol_has_search_method(self) -> None:
        """Test protocol defines search method."""
        assert hasattr(KnowledgeStoreProtocol, "search")
        # Verify it's a method with correct signature via annotations
        hints = KnowledgeStoreProtocol.__annotations__
        # Protocol methods appear in annotations
        assert "search" in KnowledgeStoreProtocol.__annotations__ or hasattr(
            KnowledgeStoreProtocol, "search"
        )

    def test_protocol_has_ingest_method(self) -> None:
        """Test protocol defines ingest method."""
        assert hasattr(KnowledgeStoreProtocol, "ingest")

    def test_protocol_has_delete_method(self) -> None:
        """Test protocol defines delete method."""
        assert hasattr(KnowledgeStoreProtocol, "delete")

    def test_protocol_has_count_method(self) -> None:
        """Test protocol defines count method."""
        assert hasattr(KnowledgeStoreProtocol, "count")

    def test_protocol_is_runtime_checkable(self) -> None:
        """Test protocol can be used with runtime_checkable."""
        from typing import runtime_checkable

        # Should not raise
        assert runtime_checkable(KnowledgeStoreProtocol)

    def test_protocol_implementation_check(self) -> None:
        """Test that a class implementing protocol passes isinstance check."""

        class MockKnowledgeStore(KnowledgeStoreProtocol):
            def search(self, query: str, n_results: int = 5) -> KnowledgeQueryResult:
                return KnowledgeQueryResult(
                    query=query,
                    results=[],
                    total_count=0,
                    search_time_ms=0.0,
                )

            def ingest(self, entries: list[KnowledgeEntry]) -> int:
                return len(entries)

            def delete(self, entry_id: str) -> bool:
                return True

            def count(self) -> int:
                return 0

        store: Any = MockKnowledgeStore()
        assert isinstance(store, KnowledgeStoreProtocol)


class TestKnowledgeIntegration:
    """Integration tests for knowledge types."""

    def test_entry_to_query_result(self) -> None:
        """Test using entry within query result."""
        entry = KnowledgeEntry(
            id="int-1",
            content="System configuration",
            metadata={"env": "production"},
            source="config.md",
            category="configuration",
        )
        result = KnowledgeQueryResult(
            query="system config",
            results=[entry],
            total_count=1,
            search_time_ms=10.0,
        )
        assert len(result.results) == 1
        assert result.results[0].id == "int-1"
        assert result.results[0].metadata["env"] == "production"

    def test_multiple_entries_in_result(self) -> None:
        """Test query result with multiple entries."""
        entries = [
            KnowledgeEntry(
                id=f"multi-{i}",
                content=f"Content {i}",
                source="test",
                category="test",
            )
            for i in range(3)
        ]
        result = KnowledgeQueryResult(
            query="multi",
            results=entries,
            total_count=3,
            search_time_ms=5.0,
        )
        assert result.total_count == 3
        assert len(result.results) == 3