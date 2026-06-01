"""Real knowledge retrieval must feed lens-form decision context."""

from __future__ import annotations

import json

import pytest

from opticcopilot.agents.base import LLMExecutionResult, TaskContext
from opticcopilot.agents.lens_architect import LensArchitectAgent
from opticcopilot.core.pipeline import _knowledge_entries_from_result
from opticcopilot.tools.helpers import create_tool_router
from opticcopilot.tools.knowledge import search_optical_knowledge

pytestmark = pytest.mark.integration


class _ArchitectJsonLLM:
    def complete(self, messages):  # noqa: ANN001
        prompt = messages[-1]["content"]
        assert "Relevant Knowledge Base Entries:" in prompt
        return {
            "content": json.dumps(
                {
                    "recommended_form": "Reverse Telephoto",
                    "element_count": 8,
                    "starting_prescription": "Negative front group plus positive rear group",
                    "reasoning": "Wide fields need a form that can manage chief ray angle.",
                    "knowledge_references": [],
                }
            ),
            "tokens": 25,
            "cost": 0.0,
        }


def test_real_knowledge_entries_flow_into_lens_architect_references() -> None:
    search = search_optical_knowledge(query="wide angle chief ray angle lens design", n_results=3)
    assert search.success is True, search.error
    raw_results = search.data["results"]
    assert raw_results

    knowledge_result = LLMExecutionResult(data={"search_results": raw_results})
    entries = _knowledge_entries_from_result(knowledge_result)
    assert entries
    assert all(entry["id"] and entry["content"] for entry in entries)

    architect_result = LensArchitectAgent().execute_with_llm(
        TaskContext(
            goal="Design an 8mm F/2 wide-angle lens",
            context={"specs": {"focal_length": 8.0, "f_number": 2.0, "fov": 120.0}},
            llm_context={"knowledge_entries": entries},
            tool_registry=create_tool_router(),
        ),
        _ArchitectJsonLLM(),
    )
    parsed = json.loads(architect_result.final_response)
    references = parsed["knowledge_references"]

    allowed_references = {entry["id"] for entry in entries} | {entry["title"] for entry in entries}
    assert references
    assert references[0] in allowed_references
