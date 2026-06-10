"""Document ingestion pipeline for knowledge base."""

from __future__ import annotations

import re
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING

from opticcopilot.config.settings import get_settings
from opticcopilot.core.logging_config import get_logger
from opticcopilot.core.types import KnowledgeEntry

if TYPE_CHECKING:
    from opticcopilot.core.protocols import KnowledgeStoreProtocol

logger = get_logger(__name__)


def ingest_pdf(
    store: KnowledgeStoreProtocol,
    pdf_path: str,
    category: str = "general",
) -> int:
    """Ingest a PDF document into the knowledge store.

    Uses Docling to parse PDF content, exports to Markdown,
    and chunks it for ingestion.

    Args:
        store: Knowledge store implementing KnowledgeStoreProtocol.
        pdf_path: Path to the PDF file.
        category: Category label for ingested entries.

    Returns:
        Number of entries ingested. Returns 0 on failure.
    """
    path = Path(pdf_path)
    if not path.exists():
        logger.warning("PDF file not found", path=pdf_path)
        return 0

    if not path.suffix.lower() == ".pdf":
        logger.warning("File is not a PDF", path=pdf_path, suffix=path.suffix)
        return 0

    try:
        from docling.document_converter import DocumentConverter
    except ImportError:
        logger.warning(
            "docling is not installed. PDF ingestion requires docling.",
            path=pdf_path,
        )
        return 0

    start_time = time.perf_counter()
    try:
        converter = DocumentConverter()
        result = converter.convert(str(path))
        markdown_content = result.document.export_to_markdown()

        settings = get_settings().knowledge
        chunks = _chunk_text(
            markdown_content,
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
        )

        entries: list[KnowledgeEntry] = []
        for i, chunk_text in enumerate(chunks):
            entry = KnowledgeEntry(
                id=str(uuid.uuid4()),
                content=chunk_text,
                metadata={
                    "category": category,
                    "source": str(path),
                    "page": i + 1,
                    "chunk_idx": i,
                },
                source=str(path),
                category=category,
            )
            entries.append(entry)

        count = store.ingest(entries)
        elapsed = time.perf_counter() - start_time
        logger.info(
            "PDF ingested",
            path=pdf_path,
            chunks=len(chunks),
            count=count,
            elapsed_ms=round(elapsed * 1000, 1),
        )
        return count

    except Exception as e:
        logger.warning(
            "Failed to ingest PDF",
            path=pdf_path,
            error=str(e),
        )
        return 0


def ingest_markdown(
    store: KnowledgeStoreProtocol,
    md_path: str,
    category: str = "general",
) -> int:
    """Ingest a Markdown document into the knowledge store.

    Splits the document on headers (#, ##, ###) and chunks
    oversized sections.

    Args:
        store: Knowledge store implementing KnowledgeStoreProtocol.
        md_path: Path to the Markdown file.
        category: Category label for ingested entries.

    Returns:
        Number of entries ingested. Returns 0 on failure.
    """
    path = Path(md_path)
    if not path.exists():
        logger.warning("Markdown file not found", path=md_path)
        return 0

    start_time = time.perf_counter()
    try:
        content = path.read_text(encoding="utf-8")
        settings = get_settings().knowledge

        sections = _split_by_headers(content)
        chunks: list[str] = []
        for section in sections:
            if len(section) > settings.chunk_size:
                sub_chunks = _chunk_text(
                    section,
                    chunk_size=settings.chunk_size,
                    chunk_overlap=settings.chunk_overlap,
                )
                chunks.extend(sub_chunks)
            else:
                if section.strip():
                    chunks.append(section)

        entries: list[KnowledgeEntry] = []
        for i, chunk_text in enumerate(chunks):
            headers = _extract_headers(chunk_text)
            entry = KnowledgeEntry(
                id=str(uuid.uuid4()),
                content=chunk_text,
                metadata={
                    "category": category,
                    "source": str(path),
                    "headers": headers,
                    "chunk_idx": i,
                },
                source=str(path),
                category=category,
            )
            entries.append(entry)

        count = store.ingest(entries)
        elapsed = time.perf_counter() - start_time
        logger.info(
            "Markdown ingested",
            path=md_path,
            sections=len(sections),
            chunks=len(chunks),
            count=count,
            elapsed_ms=round(elapsed * 1000, 1),
        )
        return count

    except Exception as e:
        logger.warning(
            "Failed to ingest Markdown",
            path=md_path,
            error=str(e),
        )
        return 0


def _split_by_headers(text: str) -> list[str]:
    """Split text on Markdown headers, preserving header in chunk."""
    parts = re.split(r"(?=^#{1,3}\s)", text, flags=re.MULTILINE)
    return [p.strip() for p in parts if p.strip()]


def _chunk_text(
    text: str,
    chunk_size: int = 800,
    chunk_overlap: int = 160,
) -> list[str]:
    """Split text into overlapping chunks of approximately chunk_size."""
    words = text.split()
    chunks: list[str] = []
    step = max(1, chunk_size - chunk_overlap)

    for i in range(0, len(words), step):
        chunk_words = words[i : i + chunk_size]
        if chunk_words:
            chunks.append(" ".join(chunk_words))

    return chunks


def _extract_headers(text: str) -> str:
    """Extract header lines from a text chunk."""
    headers = re.findall(r"^#{1,3}\s+(.+)$", text, flags=re.MULTILINE)
    return " > ".join(headers) if headers else ""
