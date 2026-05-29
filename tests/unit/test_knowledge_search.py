"""Unit tests for knowledge search API."""

from __future__ import annotations

from unittest.mock import MagicMock

from opticcopilot.knowledge.search import search_knowledge
from opticcopilot.core.types import KnowledgeEntry, KnowledgeQueryResult


class TestSearchKnowledge:
    def test_search_delegates_to_store(self) -> None:
        store = MagicMock()
        entry = KnowledgeEntry(
            id="1", content="Test", metadata={}, source="s", category="c"
        )
        store.search.return_value = KnowledgeQueryResult(
            query="test query",
            results=[entry],
            total_count=1,
            search_time_ms=10.5,
        )
        result = search_knowledge(store, "test query", n_results=3)
        assert result.query == "test query"
        assert len(result.results) == 1
        assert result.search_time_ms >= 0

    def test_empty_results(self) -> None:
        store = MagicMock()
        store.search.return_value = KnowledgeQueryResult(
            query="nothing",
            results=[],
            total_count=0,
            search_time_ms=5.0,
        )
        result = search_knowledge(store, "nothing")
        assert len(result.results) == 0
        assert result.total_count == 0

    def test_category_filter(self) -> None:
        store = MagicMock()
        entry = KnowledgeEntry(
            id="1", content="Lens design", metadata={}, source="s", category="fundamentals"
        )
        store.search.return_value = KnowledgeQueryResult(
            query="lens",
            results=[entry],
            total_count=1,
            search_time_ms=8.0,
        )
        result = search_knowledge(store, "lens", n_results=5, category="fundamentals")
        assert len(result.results) == 1

    def test_default_n_results(self) -> None:
        store = MagicMock()
        store.search.return_value = KnowledgeQueryResult(
            query="q", results=[], total_count=0, search_time_ms=1.0
        )
        search_knowledge(store, "q")
        store.search.assert_called_once_with("q", n_results=5)