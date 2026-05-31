"""Unit tests for KnowledgeAgent with LLM query formulation and synthesis."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from opticcopilot.agents.base import (
    LLMAgentProtocol,
    LLMExecutionResult,
    TaskContext,
)
from opticcopilot.agents.knowledge import (
    _ANSWER_WITHOUT_SEARCH,
    _QUERY_FORMULATION_SYSTEM_PROMPT,
    _SYNTHESIS_SYSTEM_PROMPT,
    _answer_relevance_error,
    _citation_validation_error,
    _expand_domain_acronyms,
    KnowledgeAgent,
)
from opticcopilot.tools.registry import ToolRegistry
from opticcopilot.tools.schemas import (
    SearchOpticalKnowledgeInput,
    SearchOpticalKnowledgeOutput,
    ToolResult,
)


def dummy_search_tool(**kwargs: Any) -> ToolResult:
    """Dummy search tool returning mock knowledge results."""
    inp = SearchOpticalKnowledgeInput(**kwargs)
    return ToolResult.ok(
        SearchOpticalKnowledgeOutput(
            results=[
                {
                    "id": "kb-001",
                    "content": f"Result for '{inp.query}': spherical aberration causes blur.",
                    "source": "optics_handbook.pdf",
                    "category": "aberrations",
                },
                {
                    "id": "kb-002",
                    "content": f"Result for '{inp.query}': coma affects off-axis points.",
                    "source": "zemax_manual.pdf",
                    "category": "aberrations",
                },
            ],
            count=2,
            time_ms=12.3,
            success=True,
        ).model_dump()
    )


def empty_search_tool(**kwargs: Any) -> ToolResult:
    """Dummy search tool returning empty results."""
    return ToolResult.ok(
        SearchOpticalKnowledgeOutput(
            results=[],
            count=0,
            time_ms=5.0,
            success=True,
        ).model_dump()
    )


def failing_search_tool(**kwargs: Any) -> ToolResult:
    """Dummy search tool that fails."""
    from opticcopilot.tools.schemas import ToolError
    return ToolResult.fail(
        ToolError(
            tool_name="search_optical_knowledge",
            message="Knowledge base unavailable",
        )
    )


@pytest.fixture
def populated_registry() -> ToolRegistry:
    """Registry with search_optical_knowledge tool."""
    registry = ToolRegistry()
    registry.register(
        "search_optical_knowledge",
        dummy_search_tool,
        SearchOpticalKnowledgeInput,
        SearchOpticalKnowledgeOutput,
    )
    return registry


@pytest.fixture
def empty_registry() -> ToolRegistry:
    """Registry with empty search tool."""
    registry = ToolRegistry()
    registry.register(
        "search_optical_knowledge",
        empty_search_tool,
        SearchOpticalKnowledgeInput,
        SearchOpticalKnowledgeOutput,
    )
    return registry


@pytest.fixture
def failing_registry() -> ToolRegistry:
    """Registry with failing search tool."""
    registry = ToolRegistry()
    registry.register(
        "search_optical_knowledge",
        failing_search_tool,
        SearchOpticalKnowledgeInput,
        SearchOpticalKnowledgeOutput,
    )
    return registry


class TestRuleBasedExecute:
    """Tests for the rule-based execute() fallback."""

    def test_execute_returns_error(self):
        """execute() returns failure because LLM is required."""
        agent = KnowledgeAgent()
        task = TaskContext(goal="What is spherical aberration?")
        result = agent.execute(task)

        assert result.success is False
        assert len(result.errors) == 1
        assert "requires LLM" in result.errors[0]


class TestLLMAgentProtocol:
    """Tests for LLMAgentProtocol compliance."""

    def test_knowledge_agent_implements_llm_agent_protocol(self):
        """KnowledgeAgent satisfies LLMAgentProtocol at runtime."""
        agent = KnowledgeAgent()
        assert isinstance(agent, LLMAgentProtocol)


class TestExecuteWithLLM:
    """Tests for execute_with_llm() method."""

    def test_fallback_when_use_llm_false(self):
        """When use_llm=False, falls back to rule-based execute()."""
        agent = KnowledgeAgent()
        task = TaskContext(goal="What is coma?", use_llm=False)
        result = agent.execute_with_llm(task, llm_client=MagicMock())

        assert isinstance(result, LLMExecutionResult)
        assert result.tokens_used == 0
        assert result.cost == 0.0
        assert result.execution_mode == "degraded_llm_required"
        assert "LLM disabled" in result.thought_process
        assert "Knowledge answer halted" in result.final_response

    def test_fallback_when_no_registry(self):
        """When tool_registry is None, returns answer_without_search."""
        agent = KnowledgeAgent()
        task = TaskContext(goal="What is astigmatism?", use_llm=True)
        mock_client = MagicMock()

        result = agent.execute_with_llm(task, llm_client=mock_client)

        assert isinstance(result, LLMExecutionResult)
        assert result.tokens_used == 0
        assert result.execution_mode == "knowledge_search_unavailable"
        assert result.final_response == _ANSWER_WITHOUT_SEARCH
        assert result.warnings
        mock_client.complete.assert_not_called()

    def test_llm_formulates_queries_and_searches(self, populated_registry: ToolRegistry):
        """LLM formulates queries, tool is called, and results are synthesized."""
        agent = KnowledgeAgent()
        task = TaskContext(
            goal="Explain spherical aberration in lens design",
            use_llm=True,
            tool_registry=populated_registry,
        )

        mock_client = MagicMock()
        mock_client.complete.side_effect = [
            {
                "content": (
                    '{"queries": ["spherical aberration lens design",'
                    ' "spherical aberration correction"]}'
                ),
                "tokens": 50,
                "cost": 0.001,
            },
            {
                "content": (
                    "Spherical aberration causes blur and can be corrected"
                    " with aspheric surfaces [source: kb-001]."
                ),
                "tokens": 80,
                "cost": 0.002,
            },
        ]

        result = agent.execute_with_llm(task, llm_client=mock_client)

        assert isinstance(result, LLMExecutionResult)
        assert result.tokens_used == 130
        assert result.cost == 0.003
        assert "Formulated queries" in result.thought_process
        assert len(result.tool_calls) == 2
        assert result.tool_calls[0]["name"] == "search_optical_knowledge"
        assert "Spherical aberration" in result.final_response
        assert "[source: kb-001]" in result.final_response

        assert mock_client.complete.call_count == 2
        first_call = mock_client.complete.call_args_list[0].kwargs
        messages = first_call["messages"]
        assert any(m["role"] == "system" and "search queries" in m["content"] for m in messages)
        assert any(m["role"] == "user" and m["content"] == task.goal for m in messages)

    def test_answer_without_search_when_empty_results(self, empty_registry: ToolRegistry):
        """When search returns no results, returns answer_without_search."""
        agent = KnowledgeAgent()
        task = TaskContext(
            goal="What is field curvature?",
            use_llm=True,
            tool_registry=empty_registry,
        )

        mock_client = MagicMock()
        mock_client.complete.return_value = {
            "content": '{"queries": ["field curvature"]}',
            "tokens": 30,
            "cost": 0.0005,
        }

        result = agent.execute_with_llm(task, llm_client=mock_client)

        assert isinstance(result, LLMExecutionResult)
        assert result.final_response == _ANSWER_WITHOUT_SEARCH
        assert result.tokens_used == 30
        assert len(result.tool_calls) == 1

    def test_answer_without_search_when_search_fails(self, failing_registry: ToolRegistry):
        """When search tool fails, returns answer_without_search."""
        agent = KnowledgeAgent()
        task = TaskContext(
            goal="What is chromatic aberration?",
            use_llm=True,
            tool_registry=failing_registry,
        )

        mock_client = MagicMock()
        mock_client.complete.return_value = {
            "content": '{"queries": ["chromatic aberration"]}',
            "tokens": 25,
            "cost": 0.0004,
        }

        result = agent.execute_with_llm(task, llm_client=mock_client)

        assert isinstance(result, LLMExecutionResult)
        assert result.final_response == _ANSWER_WITHOUT_SEARCH
        assert result.tokens_used == 25

    def test_synthesis_uses_custom_system_prompt(self, populated_registry: ToolRegistry):
        """Custom synthesis system prompt from llm_context is respected."""
        agent = KnowledgeAgent()
        custom_prompt = "You are a custom synthesis assistant."
        task = TaskContext(
            goal="Explain distortion",
            use_llm=True,
            tool_registry=populated_registry,
            llm_context={"synthesis_system_prompt": custom_prompt},
        )

        mock_client = MagicMock()
        mock_client.complete.side_effect = [
            {
                "content": '{"queries": ["distortion optics"]}',
                "tokens": 20,
                "cost": 0.0003,
            },
            {
                "content": "Distortion deforms images.",
                "tokens": 40,
                "cost": 0.0006,
            },
        ]

        agent.execute_with_llm(task, llm_client=mock_client)

        second_call = mock_client.complete.call_args_list[1].kwargs
        messages = second_call["messages"]
        assert messages[0]["content"] == custom_prompt

    def test_query_formulation_uses_custom_system_prompt(self, populated_registry: ToolRegistry):
        """Custom query formulation system prompt from llm_context is respected."""
        agent = KnowledgeAgent()
        custom_prompt = "You are a custom query assistant."
        task = TaskContext(
            goal="Explain MTF",
            use_llm=True,
            tool_registry=populated_registry,
            llm_context={"system_prompt": custom_prompt},
        )

        mock_client = MagicMock()
        mock_client.complete.side_effect = [
            {
                "content": '{"queries": ["MTF modulation transfer function"]}',
                "tokens": 20,
                "cost": 0.0003,
            },
            {
                "content": "MTF measures contrast.",
                "tokens": 40,
                "cost": 0.0006,
            },
        ]

        agent.execute_with_llm(task, llm_client=mock_client)

        first_call = mock_client.complete.call_args_list[0].kwargs
        messages = first_call["messages"]
        assert messages[0]["content"] == custom_prompt

    def test_parse_queries_json_object(self):
        """_parse_queries extracts queries from JSON object."""
        agent = KnowledgeAgent()
        queries = agent._parse_queries('{"queries": ["query one", "query two"]}')
        assert queries == ["query one", "query two"]

    def test_parse_queries_json_array(self):
        """_parse_queries extracts queries from JSON array."""
        agent = KnowledgeAgent()
        queries = agent._parse_queries('["query a", "query b"]')
        assert queries == ["query a", "query b"]

    def test_parse_queries_markdown_code_block(self):
        """_parse_queries strips markdown fences."""
        agent = KnowledgeAgent()
        queries = agent._parse_queries('```json\n{"queries": ["q1"]}\n```')
        assert queries == ["q1"]

    def test_parse_queries_fallback_lines(self):
        """_parse_queries falls back to line parsing."""
        agent = KnowledgeAgent()
        queries = agent._parse_queries("- query x\n- query y")
        assert queries == ["query x", "query y"]

    def test_parse_queries_empty(self):
        """_parse_queries returns empty list for empty input."""
        agent = KnowledgeAgent()
        queries = agent._parse_queries("")
        assert queries == []

    def test_llm_exception_during_query_formulation(self, populated_registry: ToolRegistry):
        """When LLM call raises exception during query formulation, returns safeguard."""
        agent = KnowledgeAgent()
        task = TaskContext(
            goal="What is coma?",
            use_llm=True,
            tool_registry=populated_registry,
        )

        mock_client = MagicMock()
        mock_client.complete.side_effect = Exception("network failure")

        result = agent.execute_with_llm(task, llm_client=mock_client)

        assert isinstance(result, LLMExecutionResult)
        assert result.final_response == _ANSWER_WITHOUT_SEARCH
        assert result.tokens_used == 0

    def test_llm_exception_during_synthesis(self, populated_registry: ToolRegistry):
        """When LLM call raises exception during synthesis, returns safeguard."""
        agent = KnowledgeAgent()
        task = TaskContext(
            goal="What is spherical aberration?",
            use_llm=True,
            tool_registry=populated_registry,
        )

        mock_client = MagicMock()
        mock_client.complete.side_effect = [
            {
                "content": '{"queries": ["spherical aberration"]}',
                "tokens": 20,
                "cost": 0.0003,
            },
            Exception("network failure"),
        ]

        result = agent.execute_with_llm(task, llm_client=mock_client)

        assert isinstance(result, LLMExecutionResult)
        assert result.execution_mode == "llm_synthesis_failed_halted"
        assert "Knowledge answer halted" in result.final_response
        assert result.tokens_used == 20

    def test_multiple_queries_aggregate_results(self, populated_registry: ToolRegistry):
        """Multiple queries aggregate all search results."""
        agent = KnowledgeAgent()
        task = TaskContext(
            goal="Explain aberrations",
            use_llm=True,
            tool_registry=populated_registry,
        )

        mock_client = MagicMock()
        mock_client.complete.side_effect = [
            {
                "content": '{"queries": ["spherical aberration", "coma aberration"]}',
                "tokens": 30,
                "cost": 0.0005,
            },
            {
                "content": "Both spherical aberration and coma affect image quality.",
                "tokens": 60,
                "cost": 0.001,
            },
        ]

        result = agent.execute_with_llm(task, llm_client=mock_client)

        assert isinstance(result, LLMExecutionResult)
        assert len(result.tool_calls) == 2
        assert "Retrieved" in result.thought_process

    def test_invalid_citations_are_repaired(self, populated_registry: ToolRegistry):
        """Unsupported citations trigger one LLM repair pass."""
        agent = KnowledgeAgent()
        task = TaskContext(
            goal="Explain spherical aberration",
            use_llm=True,
            tool_registry=populated_registry,
        )
        mock_client = MagicMock()
        mock_client.complete.side_effect = [
            {"content": '{"queries": ["spherical aberration"]}', "tokens": 10, "cost": 0.0},
            {"content": "Unsupported citation [source: made-up].", "tokens": 20, "cost": 0.0},
            {
                "content": "Spherical aberration causes blur [source: kb-001].",
                "tokens": 30,
                "cost": 0.0,
            },
        ]

        result = agent.execute_with_llm(task, llm_client=mock_client)

        assert result.execution_mode == "llm"
        assert "[source: kb-001]" in result.final_response
        assert mock_client.complete.call_count == 3

    def test_invalid_citations_halt_when_repair_fails(self, populated_registry: ToolRegistry):
        """Unsupported citations are not returned as successful answers."""
        agent = KnowledgeAgent()
        task = TaskContext(
            goal="Explain spherical aberration",
            use_llm=True,
            tool_registry=populated_registry,
        )
        mock_client = MagicMock()
        mock_client.complete.side_effect = [
            {"content": '{"queries": ["spherical aberration"]}', "tokens": 10, "cost": 0.0},
            {"content": "Unsupported citation [source: made-up].", "tokens": 20, "cost": 0.0},
            {"content": "Still unsupported [source: also-made-up].", "tokens": 30, "cost": 0.0},
        ]

        result = agent.execute_with_llm(task, llm_client=mock_client)

        assert result.execution_mode == "citation_safe_evidence_summary"
        assert result.warnings
        assert "Knowledge answer degraded" in result.final_response
        assert "[source: kb-001]" in result.final_response


class TestSystemPrompts:
    """Tests for built-in system prompts."""

    def test_query_formulation_prompt_requires_json(self):
        """Query formulation prompt instructs JSON output."""
        assert "JSON" in _QUERY_FORMULATION_SYSTEM_PROMPT
        assert "queries" in _QUERY_FORMULATION_SYSTEM_PROMPT

    def test_query_formulation_prompt_requires_at_least_one_query(self):
        """Query formulation prompt requires at least one query."""
        assert "at least one" in _QUERY_FORMULATION_SYSTEM_PROMPT.lower()

    def test_synthesis_prompt_requires_citations(self):
        """Synthesis prompt requires source citations."""
        assert "[source:" in _SYNTHESIS_SYSTEM_PROMPT

    def test_synthesis_prompt_forbids_prior_knowledge(self):
        """Synthesis prompt forbids using prior knowledge."""
        assert "ONLY on the provided search results" in _SYNTHESIS_SYSTEM_PROMPT

    def test_synthesis_prompt_forbids_fabrication(self):
        """Synthesis prompt forbids fabricating information."""
        assert "Do not fabricate" in _SYNTHESIS_SYSTEM_PROMPT

    def test_answer_without_search_message(self):
        """answer_without_search message is clear and actionable."""
        assert "cannot answer" in _ANSWER_WITHOUT_SEARCH.lower()
        assert "knowledge base" in _ANSWER_WITHOUT_SEARCH.lower()

    def test_cra_expands_to_chief_ray_angle(self):
        """CRA is disambiguated for optical-design knowledge search."""
        expanded = _expand_domain_acronyms("How to reduce CRA?")
        assert "chief ray angle" in expanded

    def test_cra_answer_must_address_chief_ray_angle(self):
        """CRA questions cannot pass with a generic lens-design answer."""
        error = _answer_relevance_error(
            "How to reduce CRA in wide-angle lenses?",
            "Use optimization constraints for wide-angle lenses [source: kb-001].",
        )
        assert error is not None
        assert "chief ray angle" in error

    def test_citation_validation_rejects_unknown_id(self):
        """Citation validation catches fabricated source IDs."""
        error = _citation_validation_error(
            "Answer [source: fake].",
            [{"id": "real", "content": "x"}],
        )
        assert error is not None
        assert "Unsupported citation" in error
