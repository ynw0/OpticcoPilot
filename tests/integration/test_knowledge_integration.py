"""Integration tests for knowledge base pipeline."""

from __future__ import annotations

import os
import tempfile
import gc
from pathlib import Path

import pytest

from opticcopilot.knowledge import ChromaKnowledgeStore
from opticcopilot.knowledge.ingest import ingest_markdown
from opticcopilot.knowledge.search import search_knowledge
from opticcopilot.knowledge.lens_cases import list_lens_cases, load_lens_case
from opticcopilot.skills import list_skills, load_skill

pytestmark = pytest.mark.integration


@pytest.fixture
def temp_store():
    """Create a temporary ChromaKnowledgeStore for testing."""
    with tempfile.TemporaryDirectory() as tmpdir:
        store_path = os.path.join(tmpdir, "chroma_integration")
        store = ChromaKnowledgeStore(store_path=store_path)
        try:
            yield store
        finally:
            store.close()
            gc.collect()


class TestIngestionPipeline:
    """Integration tests for document ingestion."""

    def test_ingest_sample_markdown(self, temp_store) -> None:
        sample_path = "data/samples/optical_basics.md"
        count = ingest_markdown(temp_store, sample_path, "fundamentals")
        assert count > 0, f"Expected >0 chunks, got {count}"
        assert temp_store.count() == count

    def test_ingest_missing_file_returns_zero(self, temp_store) -> None:
        count = ingest_markdown(temp_store, "nonexistent.md", "test")
        assert count == 0


class TestSearchPipeline:
    """Integration tests for semantic search."""

    def test_search_after_ingestion(self, temp_store) -> None:
        ingest_markdown(temp_store, "data/samples/optical_basics.md", "fundamentals")
        result = search_knowledge(temp_store, "spherical aberration", n_results=3)
        assert len(result.results) > 0
        assert result.query == "spherical aberration"
        assert result.search_time_ms > 0

    def test_search_with_category_filter(self, temp_store) -> None:
        ingest_markdown(temp_store, "data/samples/optical_basics.md", "fundamentals")
        result = search_knowledge(
            temp_store, "lens", n_results=3, category="fundamentals"
        )
        assert isinstance(result.results, list)

    def test_search_empty_store(self, temp_store) -> None:
        result = search_knowledge(temp_store, "anything")
        assert len(result.results) == 0
        assert result.total_count == 0

    def test_search_persistence(self) -> None:
        """Test that data persists across store re-openings."""
        with tempfile.TemporaryDirectory() as tmpdir:
            store_path = os.path.join(tmpdir, "persist_test")
            store1 = ChromaKnowledgeStore(store_path=store_path)
            ingest_markdown(store1, "data/samples/optical_basics.md", "fundamentals")
            count1 = store1.count()
            store1.close()
            del store1

            store2 = ChromaKnowledgeStore(store_path=store_path)
            assert store2.count() == count1
            result = search_knowledge(store2, "lens", n_results=3)
            assert len(result.results) > 0
            store2.close()


class TestLensCaseIntegration:
    """Integration tests for lens case library."""

    def test_list_five_cases(self) -> None:
        cases = list_lens_cases()
        assert len(cases) >= 5

    def test_load_all_cases(self) -> None:
        for name in list_lens_cases():
            data = load_lens_case(name)
            assert data["case"]["name"]
            assert "operands" in data["merit"]

    def test_case_has_report(self) -> None:
        for name in list_lens_cases():
            data = load_lens_case(name)
            assert len(data["report"]) > 0


class TestSkillsIntegration:
    """Integration tests for skills system."""

    def test_list_four_skills(self) -> None:
        skills = list_skills()
        assert len(skills) >= 4

    def test_load_all_skills(self) -> None:
        for name in list_skills():
            skill = load_skill(name)
            assert skill.get("name")
            assert "## Purpose" in skill["content"]

    def test_skills_have_frontmatter(self) -> None:
        for name in list_skills():
            skill = load_skill(name)
            assert "domain" in skill
            assert skill["domain"] == "optical-engineering"
