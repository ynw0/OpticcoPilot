"""Unit tests for ReportAgent (rule-based and LLM-powered)."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from opticcopilot.agents.base import (
    LLMAgentProtocol,
    LLMExecutionResult,
    TaskContext,
)
from opticcopilot.agents.report import _REPORT_SYSTEM_PROMPT, ReportAgent
from opticcopilot.tools.registry import ToolRegistry
from opticcopilot.tools.schemas import (
    GenerateReportInput,
    GenerateReportOutput,
)


def dummy_generate_report(**kwargs: Any) -> Any:
    """Dummy generate_report tool for testing."""
    from opticcopilot.tools.schemas import ToolResult

    return ToolResult.ok(
        GenerateReportOutput(
            report_text="# Report\n\nGenerated.",
            path=None,
            success=True,
        ).model_dump()
    )


@pytest.fixture
def populated_registry() -> ToolRegistry:
    """Registry with generate_report tool for testing."""
    registry = ToolRegistry()
    registry.register(
        "generate_report",
        dummy_generate_report,
        GenerateReportInput,
        GenerateReportOutput,
    )
    return registry


@pytest.mark.skip(reason="Rule-based AI report fallback is intentionally disabled.")
class TestRuleBasedExecute:
    """Legacy tests for the removed rule-based execute() success path."""

    def test_execute_empty_results(self) -> None:
        """execute() handles empty analysis_results gracefully."""
        agent = ReportAgent()
        task = TaskContext(goal="generate report", context={"analysis_results": {}}, use_llm=False)
        result = agent.execute(task)

        assert result.success is True
        assert "report" in result.data
        report = result.data["report"]
        assert "## Executive Summary" in report
        assert "No analysis results were provided" in report
        assert "## Performance" in report
        assert "## Issues" in report
        assert "## Recommendations" in report

    def test_execute_with_analysis_results(self) -> None:
        """execute() includes provided analysis data in the report."""
        agent = ReportAgent()
        task = TaskContext(
            goal="generate report",
            context={
                "analysis_results": {
                    "mtf": {"mtf_values": {"Field 1": [0.5, 0.4]}},
                    "spot": {"rms_radius": {"Field 1": 1.0}},
                },
                "system_id": "test_system",
            },
            use_llm=False,
        )
        result = agent.execute(task)

        assert result.success is True
        report = result.data["report"]
        assert "test_system" in report
        assert "## Performance" in report
        assert "Mtf" in report or "MTF" in report
        assert "Spot" in report or "spot" in report

    def test_execute_detects_mtf_issue(self) -> None:
        """execute() detects low MTF and includes it in Issues."""
        agent = ReportAgent()
        task = TaskContext(
            goal="generate report",
            context={
                "analysis_results": {
                    "mtf": {"mtf_values": {"Field 1": [0.1, 0.2]}},
                },
            },
            use_llm=False,
        )
        result = agent.execute(task)

        assert result.success is True
        report = result.data["report"]
        assert "Low MTF detected" in report
        assert "## Issues" in report

    def test_execute_detects_spot_issue(self) -> None:
        """execute() detects large spot size and includes it in Issues."""
        agent = ReportAgent()
        task = TaskContext(
            goal="generate report",
            context={
                "analysis_results": {
                    "spot": {"rms_radius": {"Field 1": 3.5}},
                },
            },
            use_llm=False,
        )
        result = agent.execute(task)

        assert result.success is True
        report = result.data["report"]
        assert "Large spot size" in report

    def test_execute_detects_distortion_issue(self) -> None:
        """execute() detects high distortion and includes it in Issues."""
        agent = ReportAgent()
        task = TaskContext(
            goal="generate report",
            context={
                "analysis_results": {"distortion": 7.0},
            },
            use_llm=False,
        )
        result = agent.execute(task)

        assert result.success is True
        report = result.data["report"]
        assert "High distortion detected" in report

    def test_execute_detects_cra_issue(self) -> None:
        """execute() detects high CRA and includes it in Issues."""
        agent = ReportAgent()
        task = TaskContext(
            goal="generate report",
            context={
                "analysis_results": {"cra": 35.0},
            },
            use_llm=False,
        )
        result = agent.execute(task)

        assert result.success is True
        report = result.data["report"]
        assert "High CRA detected" in report

    def test_execute_generates_recommendations(self) -> None:
        """execute() generates recommendations for identified issues."""
        agent = ReportAgent()
        task = TaskContext(
            goal="generate report",
            context={
                "analysis_results": {
                    "mtf": {"mtf_values": {"Field 1": [0.1]}},
                    "distortion": 7.0,
                },
            },
            use_llm=False,
        )
        result = agent.execute(task)

        assert result.success is True
        report = result.data["report"]
        assert "## Recommendations" in report
        assert "spherical aberration" in report
        assert "symmetric stop" in report

    def test_execute_calls_generate_report_tool(self, populated_registry: ToolRegistry) -> None:
        """execute() calls generate_report tool when registry is available."""
        agent = ReportAgent()
        task = TaskContext(
            goal="generate report",
            context={
                "analysis_results": {},
                "system_id": "test_sys",
            },
            tool_registry=populated_registry,
            use_llm=False,
        )
        result = agent.execute(task)

        assert result.success is True
        assert "tool_calls" in result.data
        assert len(result.data["tool_calls"]) == 1
        assert result.data["tool_calls"][0]["name"] == "generate_report"

    def test_execute_no_tool_registry(self) -> None:
        """execute() works without a tool registry."""
        agent = ReportAgent()
        task = TaskContext(
            goal="generate report",
            context={"analysis_results": {}},
            use_llm=False,
        )
        result = agent.execute(task)

        assert result.success is True
        assert result.data["tool_calls"] == []


class TestExecuteWithLLM:
    """Tests for the LLM-powered execute_with_llm() method."""

    def test_execute_with_llm_calls_client(self) -> None:
        """execute_with_llm calls llm_client.complete and returns LLMExecutionResult."""
        agent = ReportAgent()
        mock_client = MagicMock()
        mock_client.complete.return_value = {
            "content": (
                "## Executive Summary\n\n"
                "The design meets requirements.\n\n"
                "## Performance\n\nMTF is good.\n\n"
                "## Issues\n\nNo issues.\n\n"
                "## Recommendations\n\nNone."
            ),
            "tokens": 42,
            "cost": 0.001,
        }

        task = TaskContext(
            goal="generate report",
            context={
                "analysis_results": {
                    "mtf": {"mtf_values": {"Field 1": [0.5]}},
                },
            },
            use_llm=True,
        )

        result = agent.execute_with_llm(task, mock_client)

        assert isinstance(result, LLMExecutionResult)
        assert "## Executive Summary" in result.final_response
        assert result.tokens_used == 42
        assert result.cost == 0.001
        mock_client.complete.assert_called_once()

    def test_execute_with_llm_fallback_when_disabled(self) -> None:
        """execute_with_llm halts when use_llm=False."""
        agent = ReportAgent()
        mock_client = MagicMock()

        task = TaskContext(
            goal="generate report",
            context={"analysis_results": {"distortion": 7.0}},
            use_llm=False,
        )

        result = agent.execute_with_llm(task, mock_client)

        assert isinstance(result, LLMExecutionResult)
        assert result.execution_mode == "degraded_llm_required"
        assert result.warnings
        assert "No rule-based report fallback" in result.final_response
        assert result.tokens_used == 0
        assert result.cost == 0.0
        mock_client.complete.assert_not_called()

    def test_execute_with_llm_calls_tool(self, populated_registry: ToolRegistry) -> None:
        """execute_with_llm calls generate_report tool when registry is available."""
        agent = ReportAgent()
        mock_client = MagicMock()
        mock_client.complete.return_value = {
            "content": "## Executive Summary\n\nReport.",
            "tokens": 10,
            "cost": 0.001,
        }

        task = TaskContext(
            goal="generate report",
            context={
                "analysis_results": {},
                "system_id": "sys_1",
            },
            use_llm=True,
            tool_registry=populated_registry,
        )

        result = agent.execute_with_llm(task, mock_client)

        assert isinstance(result, LLMExecutionResult)
        assert len(result.tool_calls) == 1
        assert result.tool_calls[0]["name"] == "generate_report"

    def test_build_llm_messages_includes_system_prompt(self) -> None:
        """_build_llm_messages includes report system prompt."""
        agent = ReportAgent()
        analysis_results = {"mtf": {"mtf_values": {"Field 1": [0.5]}}}

        messages = agent._build_llm_messages(analysis_results, {})

        assert len(messages) == 2
        assert messages[0]["role"] == "system"
        assert "Executive Summary" in messages[0]["content"]
        assert "Performance" in messages[0]["content"]
        assert "Issues" in messages[0]["content"]
        assert "Recommendations" in messages[0]["content"]
        assert messages[1]["role"] == "user"
        assert "Field 1" in messages[1]["content"]

    def test_build_llm_messages_uses_custom_system_prompt(self) -> None:
        """_build_llm_messages respects custom system prompt from llm_context."""
        agent = ReportAgent()
        custom_prompt = "You are a custom report writer."
        messages = agent._build_llm_messages({}, {"system_prompt": custom_prompt})

        assert messages[0]["content"] == custom_prompt

    def test_parse_llm_response_extracts_fields(self) -> None:
        """_parse_llm_response maps LLM client dict to LLMExecutionResult."""
        agent = ReportAgent()
        response = {
            "content": "Report complete.",
            "tokens": 100,
            "cost": 0.005,
        }

        result = agent._parse_llm_response(response)

        assert result.final_response == "Report complete."
        assert result.tokens_used == 100
        assert result.cost == 0.005
        assert result.tool_calls == []

    def test_parse_llm_response_defaults_on_missing_fields(self) -> None:
        """_parse_llm_response uses defaults when tokens/cost are missing."""
        agent = ReportAgent()
        response = {"content": "Done."}

        result = agent._parse_llm_response(response)

        assert result.final_response == "Done."
        assert result.tokens_used == 0
        assert result.cost == 0.0

    def test_agent_result_to_llm_result_formatting(self) -> None:
        """_agent_result_to_llm_result formats AgentResult into LLMExecutionResult."""
        from opticcopilot.agents.base import AgentResult

        agent = ReportAgent()
        agent_result = AgentResult(
            success=True,
            data={
                "report": "## Executive Summary\n\nTest report.",
                "tool_calls": [{"name": "generate_report"}],
            },
        )

        result = agent._agent_result_to_llm_result(agent_result)

        assert isinstance(result, LLMExecutionResult)
        assert "## Executive Summary" in result.final_response
        assert len(result.tool_calls) == 1
        assert result.tokens_used == 0
        assert result.cost == 0.0


class TestReportAgentProtocol:
    """Tests for protocol compliance."""

    def test_report_agent_is_llm_agent_protocol(self) -> None:
        """ReportAgent satisfies LLMAgentProtocol."""
        agent = ReportAgent()
        assert isinstance(agent, LLMAgentProtocol)

    def test_report_agent_is_agent_protocol(self) -> None:
        """ReportAgent satisfies AgentProtocol."""
        from opticcopilot.agents.base import AgentProtocol

        agent = ReportAgent()
        assert isinstance(agent, AgentProtocol)


class TestReportSystemPrompt:
    """Tests for the built-in report system prompt."""

    def test_prompt_contains_executive_summary(self) -> None:
        """System prompt includes Executive Summary section guidance."""
        assert "Executive Summary" in _REPORT_SYSTEM_PROMPT

    def test_prompt_contains_performance(self) -> None:
        """System prompt includes Performance section guidance."""
        assert "Performance" in _REPORT_SYSTEM_PROMPT

    def test_prompt_contains_issues(self) -> None:
        """System prompt includes Issues section guidance."""
        assert "Issues" in _REPORT_SYSTEM_PROMPT

    def test_prompt_contains_recommendations(self) -> None:
        """System prompt includes Recommendations section guidance."""
        assert "Recommendations" in _REPORT_SYSTEM_PROMPT

    def test_prompt_forbids_fabrication(self) -> None:
        """System prompt instructs LLM not to fabricate data."""
        assert "Do not fabricate" in _REPORT_SYSTEM_PROMPT

    def test_prompt_requires_markdown(self) -> None:
        """System prompt requires Markdown formatting."""
        assert "Markdown" in _REPORT_SYSTEM_PROMPT
