"""Real RAG acceptance test for KnowledgeAgent."""

from __future__ import annotations

import pytest

from opticcopilot.agents.base import TaskContext
from opticcopilot.agents.knowledge import KnowledgeAgent, _citation_validation_error
from opticcopilot.core.llm import get_llm_client
from opticcopilot.tools.helpers import create_tool_router
from opticcopilot.tools.knowledge import search_optical_knowledge

pytestmark = pytest.mark.integration


def test_knowledge_agent_answers_with_real_search_sources() -> None:
    """KnowledgeAgent must use real Chroma search and valid source citations."""
    question = "How to reduce CRA in wide-angle lenses?"
    result = KnowledgeAgent().execute_with_llm(
        TaskContext(
            goal=question,
            use_llm=True,
            tool_registry=create_tool_router(),
        ),
        get_llm_client(),
    )

    assert result.execution_mode in {"llm", "citation_safe_evidence_summary"}
    if result.execution_mode != "llm":
        assert result.warnings
    assert result.tool_calls
    assert result.data.get("search_results")
    assert "[source:" in result.final_response
    assert "chief ray angle" in result.final_response.lower() or "cra" in result.final_response.lower()

    search_results: list[dict] = []
    for call in result.tool_calls:
        tool_result = search_optical_knowledge(**call["arguments"])
        assert tool_result.success is True
        search_results.extend(tool_result.data["results"])

    assert _citation_validation_error(result.final_response, search_results) is None
    assert all("/tmp/" not in item.get("source", "").replace("\\", "/") for item in search_results)
