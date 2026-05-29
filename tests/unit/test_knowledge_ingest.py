"""Unit tests for knowledge ingestion pipeline."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from opticcopilot.knowledge.ingest import (
    ingest_markdown,
    ingest_pdf,
    _split_by_headers,
    _chunk_text,
    _extract_headers,
)
from opticcopilot.core.types import KnowledgeEntry


class TestSplitByHeaders:
    def test_single_header(self) -> None:
        text = "## Introduction\nSome content here."
        parts = _split_by_headers(text)
        assert len(parts) == 1
        assert "Introduction" in parts[0]

    def test_multiple_headers(self) -> None:
        text = "## Section 1\nContent one.\n## Section 2\nContent two."
        parts = _split_by_headers(text)
        assert len(parts) == 2

    def test_h1_h2_h3(self) -> None:
        text = "# Title\nIntro.\n## Sub\nDetail.\n### SubSub\nMore."
        parts = _split_by_headers(text)
        assert len(parts) == 3

    def test_empty_text(self) -> None:
        parts = _split_by_headers("")
        assert len(parts) == 0


class TestChunkText:
    def test_small_text_single_chunk(self) -> None:
        text = "This is a short text with few words."
        chunks = _chunk_text(text, chunk_size=100, chunk_overlap=20)
        assert len(chunks) == 1

    def test_large_text_multiple_chunks(self) -> None:
        words = ["word"] * 2000
        text = " ".join(words)
        chunks = _chunk_text(text, chunk_size=800, chunk_overlap=160)
        assert len(chunks) > 1
        assert all(len(c.split()) <= 800 for c in chunks)

    def test_overlap_words_present(self) -> None:
        words = [f"w{i}" for i in range(1000)]
        text = " ".join(words)
        chunks = _chunk_text(text, chunk_size=100, chunk_overlap=20)
        if len(chunks) > 1:
            last_words_chunk0 = set(chunks[0].split()[-20:])
            first_words_chunk1 = set(chunks[1].split()[:20])
            overlap = last_words_chunk0 & first_words_chunk1
            assert len(overlap) > 0


class TestExtractHeaders:
    def test_extract_h1(self) -> None:
        text = "# Main Title\nContent here."
        headers = _extract_headers(text)
        assert headers == "Main Title"

    def test_extract_multiple(self) -> None:
        text = "# A\n## B\n### C\nContent."
        headers = _extract_headers(text)
        assert headers == "A > B > C"

    def test_no_headers(self) -> None:
        text = "Just plain content."
        headers = _extract_headers(text)
        assert headers == ""


class TestIngestMarkdown:
    def test_missing_file_returns_zero(self) -> None:
        store = MagicMock()
        count = ingest_markdown(store, "nonexistent.md")
        assert count == 0

    def test_ingests_and_returns_count(self) -> None:
        store = MagicMock()
        store.ingest.return_value = 5
        count = ingest_markdown(store, "data/samples/optical_basics.md", "test")
        assert count == 5

    def test_calls_store_ingest(self) -> None:
        store = MagicMock()
        store.ingest.return_value = 3
        ingest_markdown(store, "data/samples/optical_basics.md", "fundamentals")
        assert store.ingest.called


class TestIngestPdf:
    def test_missing_file_returns_zero(self) -> None:
        store = MagicMock()
        count = ingest_pdf(store, "nonexistent.pdf")
        assert count == 0

    def test_not_pdf_returns_zero(self) -> None:
        store = MagicMock()
        count = ingest_pdf(store, "data/samples/optical_basics.md", "test")
        assert count == 0