"""Knowledge-base tools for OpticCopilot.

Tools that wrap the knowledge base for optical design information,
lens case search, and intelligent merit function building.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import logging

from opticcopilot.tools.schemas import (
    SearchLensCasesInput,
    SearchLensCasesOutput,
    SearchOpticalKnowledgeInput,
    SearchOpticalKnowledgeOutput,
    ToolError,
    ToolResult,
)
from opticcopilot.tools.error_handler import handle_tool_errors

logger = logging.getLogger(__name__)


@handle_tool_errors("search_optical_knowledge")
def search_optical_knowledge(**kwargs: Any) -> ToolResult:
    """Search the optical knowledge base."""
    inp = SearchOpticalKnowledgeInput(**kwargs)
    from opticcopilot.knowledge.search import search_knowledge
    from opticcopilot.knowledge.store import ChromaKnowledgeStore

    store = ChromaKnowledgeStore()
    result = search_knowledge(store, inp.query, inp.n_results, inp.category)
    filtered_results = _valid_knowledge_results(result.results)
    if not filtered_results:
        return ToolResult.fail(
            ToolError(
                tool_name="search_optical_knowledge",
                message=(
                    "Knowledge search returned no usable real sources. "
                    "The vector store may be empty or contain only stale temporary sources."
                ),
                details={
                    "query": inp.query,
                    "raw_count": result.total_count,
                    "filtered_count": 0,
                },
            )
        )
    return ToolResult.ok(
        SearchOpticalKnowledgeOutput(
            results=[r.model_dump() for r in filtered_results],
            count=len(filtered_results),
            time_ms=result.search_time_ms,
            success=True,
        ).model_dump()
    )


def search_lens_cases(**kwargs: Any) -> ToolResult:
    """Search lens cases from the knowledge base."""
    from opticcopilot.knowledge.lens_cases import list_lens_cases, load_lens_case

    specs = kwargs.get("specs", {})
    try:
        names = list_lens_cases()
        cases = []
        for name in names[:5]:
            try:
                case = load_lens_case(name)
                cases.append({"name": name, "case": case.get("case", {}), "merit": case.get("merit", {})})
            except Exception:
                continue
        return ToolResult.ok({"cases": cases, "count": len(cases), "success": True})
    except Exception as e:
        logger.error("search_lens_cases failed: %s (type=%s)", str(e), type(e).__name__)
        return ToolResult.fail(
            ToolError(tool_name="search_lens_cases", message=str(e))
        )


def _valid_knowledge_results(results: list[Any]) -> list[Any]:
    """Remove stale temporary/nonexistent local sources from RAG results."""
    return [result for result in results if _source_is_usable(getattr(result, "source", ""))]


def _source_is_usable(source: str) -> bool:
    text = str(source or "").strip()
    if not text:
        return False
    parsed = urlparse(text)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return True
    lowered = text.lower().replace("\\", "/")
    if lowered.startswith("/tmp/") or "/tmp/" in lowered or "/temp/" in lowered:
        return False
    path = Path(text)
    if path.is_absolute():
        return path.exists()
    return True
