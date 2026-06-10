"""Semantic search API for knowledge base."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from opticcopilot.core.logging_config import get_logger
from opticcopilot.core.types import KnowledgeQueryResult

if TYPE_CHECKING:
    from opticcopilot.core.protocols import KnowledgeStoreProtocol

logger = get_logger(__name__)


def search_knowledge(
    store: KnowledgeStoreProtocol,
    query: str,
    n_results: int = 5,
    category: str | None = None,
) -> KnowledgeQueryResult:
    """Search the knowledge base for relevant entries.

    Args:
        store: Knowledge store implementing KnowledgeStoreProtocol.
        query: Natural language search query.
        n_results: Maximum number of results to return.
        category: Optional category filter.

    Returns:
        KnowledgeQueryResult with matching entries and timing info.
    """
    start = time.perf_counter()

    if category:
        logger.debug(
            "Searching with category filter",
            query=query,
            category=category,
            n_results=n_results,
        )

    result = store.search(query, n_results=n_results)

    search_time_ms = round((time.perf_counter() - start) * 1000, 1)

    if category and result.results:
        result.results = [
            r for r in result.results if r.category == category
        ]
        result = KnowledgeQueryResult(
            query=result.query,
            results=result.results,
            total_count=len(result.results),
            search_time_ms=search_time_ms,
        )
    else:
        result = KnowledgeQueryResult(
            query=result.query,
            results=result.results,
            total_count=len(result.results),
            search_time_ms=search_time_ms,
        )

    logger.info(
        "Search completed",
        query=query,
        results=len(result.results),
        search_time_ms=search_time_ms,
    )
    return result
