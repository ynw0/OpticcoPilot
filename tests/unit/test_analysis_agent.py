"""Unit tests for AnalysisAgent with LLM and rule-based fallback."""

from __future__ import annotations

from unittest.mock import MagicMock

from opticcopilot.agents.analysis import _OPTICAL_ANALYSIS_SYSTEM_PROMPT, AnalysisAgent
from opticcopilot.agents.base import (
    AgentResult,
    LLMAgentProtocol,
    LLMExecutionResult,
    TaskContext,
)


class TestAnalysisAgentRuleBased:
    """Tests for the existing rule-based execute() method."""

    def test_execute_no_issues(self):
        """execute() returns success with no issues when all metrics are clean."""
        agent = AnalysisAgent()
        task = TaskContext(
            goal="analyze",
            context={
                "analysis_results": {
                    "mtf": {"mtf_values": {"Field 1": [0.5, 0.4]}},
                    "spot": {"rms_radius": {"Field 1": 1.0}},
                    "distortion": 3.0,
                    "cra": 25.0,
                },
                "specs": {"target_mtf": 0.3, "target_cra": 30},
            },
            use_llm=False,
        )
        result = agent.execute(task)
        assert result.success is True
        assert result.data["issues"] == []
        assert result.data["summary"] == "All metrics within specification. No issues detected."

    def test_execute_detects_mtf_issue(self):
        """execute() detects low MTF and generates recommendations."""
        agent = AnalysisAgent()
        task = TaskContext(
            goal="analyze",
            context={
                "analysis_results": {
                    "mtf": {"mtf_values": {"Field 1": [0.1, 0.2]}},
                },
                "specs": {"target_mtf": 0.3},
            },
            use_llm=False,
        )
        result = agent.execute(task)
        assert result.success is True
        assert len(result.data["issues"]) == 1
        assert result.data["issues"][0]["type"] == "low_mtf"
        assert result.data["issues"][0]["severity"] == "critical"
        assert len(result.data["recommendations"]) == 1

    def test_execute_detects_spot_issue(self):
        """execute() detects large spot size."""
        agent = AnalysisAgent()
        task = TaskContext(
            goal="analyze",
            context={
                "analysis_results": {
                    "spot": {"rms_radius": {"Field 1": 3.5}},
                },
            },
            use_llm=False,
        )
        result = agent.execute(task)
        assert result.success is True
        assert any(i["type"] == "large_spot" for i in result.data["issues"])

    def test_execute_detects_distortion_issue(self):
        """execute() detects high distortion."""
        agent = AnalysisAgent()
        task = TaskContext(
            goal="analyze",
            context={
                "analysis_results": {"distortion": 7.0},
            },
            use_llm=False,
        )
        result = agent.execute(task)
        assert result.success is True
        assert any(i["type"] == "high_distortion" for i in result.data["issues"])

    def test_execute_detects_cra_issue(self):
        """execute() detects high CRA."""
        agent = AnalysisAgent()
        task = TaskContext(
            goal="analyze",
            context={
                "analysis_results": {"cra": 35.0},
                "specs": {"target_cra": 30},
            },
            use_llm=False,
        )
        result = agent.execute(task)
        assert result.success is True
        assert any(i["type"] == "high_cra" for i in result.data["issues"])


class TestAnalysisAgentLLM:
    """Tests for the LLM-powered execute_with_llm() method."""

    def test_execute_with_llm_calls_client(self):
        """execute_with_llm calls llm_client.complete and returns LLMExecutionResult."""
        agent = AnalysisAgent()
        mock_client = MagicMock()
        mock_client.complete.return_value = {
            "content": "The MTF is acceptable but spot size is slightly large.",
            "tokens": 42,
            "cost": 0.001,
        }

        task = TaskContext(
            goal="analyze",
            context={
                "analysis_results": {
                    "mtf": {"mtf_values": {"Field 1": [0.5]}},
                    "spot": {"rms_radius": {"Field 1": 1.2}},
                },
                "specs": {"target_mtf": 0.3},
            },
            use_llm=True,
        )

        result = agent.execute_with_llm(task, mock_client)

        assert isinstance(result, LLMExecutionResult)
        assert result.final_response == "The MTF is acceptable but spot size is slightly large."
        assert result.tokens_used == 42
        assert result.cost == 0.001
        assert result.tool_calls == []
        mock_client.complete.assert_called_once()

    def test_execute_with_llm_fallback_when_disabled(self):
        """execute_with_llm falls back to rule-based execute when use_llm=False."""
        agent = AnalysisAgent()
        mock_client = MagicMock()

        task = TaskContext(
            goal="analyze",
            context={
                "analysis_results": {
                    "distortion": 7.0,
                },
            },
            use_llm=False,
        )

        result = agent.execute_with_llm(task, mock_client)

        assert isinstance(result, LLMExecutionResult)
        assert "Distortion is 7.0%" in result.final_response
        assert result.tokens_used == 0
        assert result.cost == 0.0
        assert "Rule-based fallback" in result.thought_process
        mock_client.complete.assert_not_called()

    def test_build_llm_messages_includes_system_prompt(self):
        """_build_llm_messages includes optical domain knowledge in system prompt."""
        agent = AnalysisAgent()
        analysis_results = {"mtf": {"mtf_values": {"Field 1": [0.5]}}}
        specs = {"target_mtf": 0.3}

        messages = agent._build_llm_messages(analysis_results, specs, {})

        assert len(messages) == 2
        assert messages[0]["role"] == "system"
        assert "MTF" in messages[0]["content"]
        assert "spot size" in messages[0]["content"].lower()
        assert "distortion" in messages[0]["content"].lower()
        assert "CRA" in messages[0]["content"]
        assert messages[1]["role"] == "user"
        assert "Field 1" in messages[1]["content"]

    def test_build_llm_messages_uses_custom_system_prompt(self):
        """_build_llm_messages respects custom system prompt from llm_context."""
        agent = AnalysisAgent()
        custom_prompt = "You are a custom optical analyst."
        messages = agent._build_llm_messages({}, {}, {"system_prompt": custom_prompt})

        assert messages[0]["content"] == custom_prompt

    def test_parse_llm_response_extracts_fields(self):
        """_parse_llm_response maps LLM client dict to LLMExecutionResult."""
        agent = AnalysisAgent()
        response = {
            "content": "Analysis complete.",
            "tokens": 100,
            "cost": 0.005,
            "model": "gpt-4",
        }

        result = agent._parse_llm_response(response)

        assert result.final_response == "Analysis complete."
        assert result.tokens_used == 100
        assert result.cost == 0.005
        assert result.tool_calls == []

    def test_parse_llm_response_defaults_on_missing_fields(self):
        """_parse_llm_response uses defaults when tokens/cost are missing."""
        agent = AnalysisAgent()
        response = {"content": "Done."}

        result = agent._parse_llm_response(response)

        assert result.final_response == "Done."
        assert result.tokens_used == 0
        assert result.cost == 0.0

    def test_agent_result_to_llm_result_formatting(self):
        """_agent_result_to_llm_result formats AgentResult into readable text."""
        agent = AnalysisAgent()
        agent_result = AgentResult(
            success=True,
            data={
                "summary": "Found 2 issues (1 warning) and 2 recommendations.",
                "issues": [
                    {"type": "low_mtf", "severity": "warning", "detail": "MTF is 0.20"},
                ],
                "recommendations": ["Check spherical aberration."],
            },
        )

        result = agent._agent_result_to_llm_result(agent_result)

        assert isinstance(result, LLMExecutionResult)
        assert "Found 2 issues" in result.final_response
        assert "[WARNING] MTF is 0.20" in result.final_response
        assert "Check spherical aberration." in result.final_response
        assert result.tokens_used == 0
        assert result.cost == 0.0

    def test_agent_result_to_llm_result_no_issues(self):
        """_agent_result_to_llm_result handles clean AgentResult."""
        agent = AnalysisAgent()
        agent_result = AgentResult(
            success=True,
            data={
                "summary": "All metrics within specification. No issues detected.",
                "issues": [],
                "recommendations": [],
            },
        )

        result = agent._agent_result_to_llm_result(agent_result)

        assert "All metrics within specification" in result.final_response
        assert "Issues identified" not in result.final_response
        assert "Recommendations" not in result.final_response


class TestAnalysisAgentProtocol:
    """Tests for protocol compliance."""

    def test_analysis_agent_is_llm_agent_protocol(self):
        """AnalysisAgent satisfies LLMAgentProtocol."""
        agent = AnalysisAgent()
        assert isinstance(agent, LLMAgentProtocol)

    def test_analysis_agent_is_agent_protocol(self):
        """AnalysisAgent still satisfies AgentProtocol."""
        from opticcopilot.agents.base import AgentProtocol

        agent = AnalysisAgent()
        assert isinstance(agent, AgentProtocol)


class TestOpticalAnalysisSystemPrompt:
    """Tests for the built-in optical domain system prompt."""

    def test_prompt_contains_mtf_knowledge(self):
        """System prompt includes MTF thresholds and causes."""
        assert "0.30" in _OPTICAL_ANALYSIS_SYSTEM_PROMPT
        assert "0.15" in _OPTICAL_ANALYSIS_SYSTEM_PROMPT
        assert "spherical aberration" in _OPTICAL_ANALYSIS_SYSTEM_PROMPT

    def test_prompt_contains_spot_knowledge(self):
        """System prompt includes spot size thresholds."""
        assert "2.0" in _OPTICAL_ANALYSIS_SYSTEM_PROMPT
        assert "Airy disk" in _OPTICAL_ANALYSIS_SYSTEM_PROMPT

    def test_prompt_contains_distortion_knowledge(self):
        """System prompt includes distortion thresholds."""
        assert "5%" in _OPTICAL_ANALYSIS_SYSTEM_PROMPT

    def test_prompt_contains_cra_knowledge(self):
        """System prompt includes CRA thresholds."""
        assert "30°" in _OPTICAL_ANALYSIS_SYSTEM_PROMPT

    def test_prompt_forbids_fabrication(self):
        """System prompt instructs LLM not to fabricate data."""
        assert "Do not fabricate data" in _OPTICAL_ANALYSIS_SYSTEM_PROMPT
