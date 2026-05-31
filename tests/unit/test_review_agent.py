"""Unit tests for ReviewAgent with LLM and rule-based fallback."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest

from opticcopilot.agents.base import (
    AgentProtocol,
    LLMAgentProtocol,
    LLMExecutionResult,
    TaskContext,
)
from opticcopilot.agents.review import _REVIEW_SYSTEM_PROMPT, ReviewAgent


@pytest.mark.skip(reason="Rule-based AI review fallback is intentionally disabled.")
class TestReviewAgentRuleBased:
    """Legacy tests for the removed rule-based execute() success path."""

    def test_execute_all_pass(self):
        """execute() returns PASS when all metrics meet specs."""
        agent = ReviewAgent()
        task = TaskContext(
            goal="review",
            context={
                "analysis_results": {
                    "mtf": {"mtf_values": {"Field 1": [0.5, 0.4]}},
                    "spot": {"rms_radius": {"Field 1": 1.0}},
                    "distortion": 3.0,
                    "cra": 25.0,
                },
                "specs": {
                    "target_mtf": 0.3,
                    "target_spot": 2.0,
                    "target_distortion": 5.0,
                    "target_cra": 30,
                },
            },
            use_llm=False,
        )
        result = agent.execute(task)
        assert result.success is True
        assert result.data["overall"] == "PASS"
        assert all(r["status"] == "PASS" for r in result.data["reviews"])
        assert len(result.data["reviews"]) == 4

    def test_execute_mtf_fail(self):
        """execute() returns FAIL when MTF is below target."""
        agent = ReviewAgent()
        task = TaskContext(
            goal="review",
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
        assert result.data["overall"] == "FAIL"
        mtf_review = next(r for r in result.data["reviews"] if r["metric"] == "MTF")
        assert mtf_review["status"] == "FAIL"
        assert mtf_review["value"] == 0.1
        assert mtf_review["target"] == 0.3

    def test_execute_spot_fail(self):
        """execute() returns FAIL when spot size exceeds target."""
        agent = ReviewAgent()
        task = TaskContext(
            goal="review",
            context={
                "analysis_results": {
                    "spot": {"rms_radius": {"Field 1": 3.5}},
                },
                "specs": {"target_spot": 2.0},
            },
            use_llm=False,
        )
        result = agent.execute(task)
        assert result.success is True
        assert result.data["overall"] == "FAIL"
        spot_review = next(r for r in result.data["reviews"] if r["metric"] == "Spot")
        assert spot_review["status"] == "FAIL"
        assert spot_review["value"] == 3.5
        assert spot_review["target"] == 2.0

    def test_execute_distortion_fail(self):
        """execute() returns FAIL when distortion exceeds target."""
        agent = ReviewAgent()
        task = TaskContext(
            goal="review",
            context={
                "analysis_results": {"distortion": 7.0},
                "specs": {"target_distortion": 5.0},
            },
            use_llm=False,
        )
        result = agent.execute(task)
        assert result.success is True
        assert result.data["overall"] == "FAIL"
        dist_review = next(r for r in result.data["reviews"] if r["metric"] == "Distortion")
        assert dist_review["status"] == "FAIL"
        assert dist_review["value"] == 7.0
        assert dist_review["target"] == 5.0

    def test_execute_cra_fail(self):
        """execute() returns FAIL when CRA exceeds target."""
        agent = ReviewAgent()
        task = TaskContext(
            goal="review",
            context={
                "analysis_results": {"cra": 35.0},
                "specs": {"target_cra": 30},
            },
            use_llm=False,
        )
        result = agent.execute(task)
        assert result.success is True
        assert result.data["overall"] == "FAIL"
        cra_review = next(r for r in result.data["reviews"] if r["metric"] == "CRA")
        assert cra_review["status"] == "FAIL"
        assert cra_review["value"] == 35.0
        assert cra_review["target"] == 30

    def test_execute_multiple_failures(self):
        """execute() correctly reports multiple failed requirements."""
        agent = ReviewAgent()
        task = TaskContext(
            goal="review",
            context={
                "analysis_results": {
                    "mtf": {"mtf_values": {"Field 1": [0.1]}},
                    "spot": {"rms_radius": {"Field 1": 3.0}},
                    "distortion": 3.0,
                    "cra": 25.0,
                },
                "specs": {
                    "target_mtf": 0.3,
                    "target_spot": 2.0,
                    "target_distortion": 5.0,
                    "target_cra": 30,
                },
            },
            use_llm=False,
        )
        result = agent.execute(task)
        assert result.data["overall"] == "FAIL"
        failed = [r for r in result.data["reviews"] if r["status"] == "FAIL"]
        assert len(failed) == 2
        assert any(r["metric"] == "MTF" for r in failed)
        assert any(r["metric"] == "Spot" for r in failed)

    def test_execute_missing_metrics(self):
        """execute() only reviews metrics present in analysis_results."""
        agent = ReviewAgent()
        task = TaskContext(
            goal="review",
            context={
                "analysis_results": {"distortion": 3.0},
                "specs": {"target_distortion": 5.0},
            },
            use_llm=False,
        )
        result = agent.execute(task)
        assert result.success is True
        assert result.data["overall"] == "PASS"
        assert len(result.data["reviews"]) == 1
        assert result.data["reviews"][0]["metric"] == "Distortion"

    def test_execute_empty_results(self):
        """execute() handles empty analysis_results gracefully."""
        agent = ReviewAgent()
        task = TaskContext(
            goal="review",
            context={"analysis_results": {}, "specs": {}},
            use_llm=False,
        )
        result = agent.execute(task)
        assert result.success is True
        assert result.data["reviews"] == []
        assert result.data["overall"] == "PASS"
        assert "No metrics available" in result.data["summary"]

    def test_execute_summary_includes_failed_values(self):
        """Summary includes specific metric values for unmet requirements."""
        agent = ReviewAgent()
        task = TaskContext(
            goal="review",
            context={
                "analysis_results": {"cra": 35.0},
                "specs": {"target_cra": 30},
            },
            use_llm=False,
        )
        result = agent.execute(task)
        summary = result.data["summary"]
        assert "0/1 requirements met" in summary
        assert "CRA: 35.0 (target: 30)" in summary


class TestReviewAgentLLM:
    """Tests for the LLM-powered execute_with_llm() method."""

    def test_execute_with_llm_calls_client(self):
        """execute_with_llm calls llm_client.complete and returns LLMExecutionResult."""
        agent = ReviewAgent()
        mock_client = MagicMock()
        mock_client.complete.return_value = {
            "content": json.dumps({
                "reviews": [
                    {"metric": "MTF", "status": "PASS", "value": 0.5, "target": 0.3},
                ],
                "overall": "PASS",
                "summary": "All requirements met.",
                "thought_process": "MTF is well above target.",
            }),
            "tokens": 42,
            "cost": 0.001,
        }

        task = TaskContext(
            goal="review",
            context={
                "analysis_results": {"mtf": {"mtf_values": {"Field 1": [0.5]}}},
                "specs": {"target_mtf": 0.3},
            },
            use_llm=True,
        )

        result = agent.execute_with_llm(task, mock_client)

        assert isinstance(result, LLMExecutionResult)
        assert result.tokens_used == 42
        assert result.cost == 0.001
        assert result.tool_calls == []
        assert "PASS" in result.final_response
        mock_client.complete.assert_called_once()

    def test_execute_with_llm_fallback_when_disabled(self):
        """execute_with_llm halts when use_llm=False."""
        agent = ReviewAgent()
        mock_client = MagicMock()

        task = TaskContext(
            goal="review",
            context={
                "analysis_results": {"distortion": 7.0},
                "specs": {"target_distortion": 5.0},
            },
            use_llm=False,
        )

        result = agent.execute_with_llm(task, mock_client)

        assert isinstance(result, LLMExecutionResult)
        assert result.tokens_used == 0
        assert result.cost == 0.0
        assert result.execution_mode == "degraded_llm_required"
        assert result.warnings
        assert "No rule-based review fallback" in result.final_response
        mock_client.complete.assert_not_called()

    def test_execute_with_llm_parses_json_response(self):
        """execute_with_llm parses structured JSON from LLM response."""
        agent = ReviewAgent()
        mock_client = MagicMock()
        mock_client.complete.return_value = {
            "content": json.dumps({
                "reviews": [
                    {"metric": "MTF", "status": "FAIL", "value": 0.1, "target": 0.3},
                ],
                "overall": "FAIL",
                "summary": "MTF below target.",
                "thought_process": "The MTF is too low.",
            }),
            "tokens": 50,
            "cost": 0.002,
        }

        task = TaskContext(
            goal="review",
            context={
                "analysis_results": {"mtf": {"mtf_values": {"Field 1": [0.1]}}},
                "specs": {"target_mtf": 0.3},
            },
            use_llm=True,
        )

        result = agent.execute_with_llm(task, mock_client)

        assert result.thought_process == "The MTF is too low."
        assert "FAIL" in result.final_response
        assert "MTF" in result.final_response

    def test_execute_with_llm_handles_non_json_response(self):
        """execute_with_llm gracefully handles non-JSON LLM response."""
        agent = ReviewAgent()
        mock_client = MagicMock()
        mock_client.complete.return_value = {
            "content": "The design looks acceptable overall.",
            "tokens": 25,
            "cost": 0.001,
        }

        task = TaskContext(
            goal="review",
            context={
                "analysis_results": {"distortion": 3.0},
                "specs": {"target_distortion": 5.0},
            },
            use_llm=True,
        )

        result = agent.execute_with_llm(task, mock_client)

        assert result.final_response == "The design looks acceptable overall."
        assert result.tokens_used == 25
        assert result.cost == 0.001

    def test_build_llm_messages_includes_system_prompt(self):
        """_build_llm_messages includes review domain knowledge in system prompt."""
        agent = ReviewAgent()
        analysis_results = {"mtf": {"mtf_values": {"Field 1": [0.5]}}}
        specs = {"target_mtf": 0.3}

        messages = agent._build_llm_messages(analysis_results, specs, {})

        assert len(messages) == 2
        assert messages[0]["role"] == "system"
        assert "review" in messages[0]["content"].lower()
        assert "MTF" in messages[0]["content"]
        assert "spot" in messages[0]["content"].lower()
        assert "distortion" in messages[0]["content"].lower()
        assert "CRA" in messages[0]["content"]
        assert messages[1]["role"] == "user"
        assert "Field 1" in messages[1]["content"]

    def test_build_llm_messages_uses_custom_system_prompt(self):
        """_build_llm_messages respects custom system prompt from llm_context."""
        agent = ReviewAgent()
        custom_prompt = "You are a custom design reviewer."
        messages = agent._build_llm_messages({}, {}, {"system_prompt": custom_prompt})

        assert messages[0]["content"] == custom_prompt

    def test_parse_llm_response_extracts_fields(self):
        """_parse_llm_response maps LLM client dict to LLMExecutionResult."""
        agent = ReviewAgent()
        response = {
            "content": "Review complete.",
            "tokens": 100,
            "cost": 0.005,
            "model": "gpt-4",
        }

        result = agent._parse_llm_response(response)

        assert result.final_response == "Review complete."
        assert result.tokens_used == 100
        assert result.cost == 0.005
        assert result.tool_calls == []

    def test_parse_llm_response_defaults_on_missing_fields(self):
        """_parse_llm_response uses defaults when tokens/cost are missing."""
        agent = ReviewAgent()
        response = {"content": "Done."}

        result = agent._parse_llm_response(response)

        assert result.final_response == "Done."
        assert result.tokens_used == 0
        assert result.cost == 0.0

    def test_agent_result_to_llm_result_formatting(self):
        """_agent_result_to_llm_result formats AgentResult into JSON."""
        from opticcopilot.agents.base import AgentResult

        agent = ReviewAgent()
        agent_result = AgentResult(
            success=True,
            data={
                "reviews": [
                    {"metric": "MTF", "status": "FAIL", "value": 0.1, "target": 0.3},
                ],
                "overall": "FAIL",
                "summary": "1/1 requirements met (1 failed). Unmet: MTF: 0.1 (target: 0.3)",
            },
        )

        result = agent._agent_result_to_llm_result(agent_result)

        assert isinstance(result, LLMExecutionResult)
        assert "FAIL" in result.final_response
        assert "MTF" in result.final_response
        assert result.tokens_used == 0
        assert result.cost == 0.0

    def test_extract_json_from_markdown_code_block(self):
        """_extract_json strips markdown fences and parses JSON."""
        agent = ReviewAgent()
        content = '```json\n{"overall": "PASS"}\n```'

        parsed = agent._extract_json(content)

        assert parsed == {"overall": "PASS"}

    def test_extract_json_from_plain_json(self):
        """_extract_json parses plain JSON string."""
        agent = ReviewAgent()
        content = '{"overall": "FAIL", "reviews": []}'

        parsed = agent._extract_json(content)

        assert parsed["overall"] == "FAIL"
        assert parsed["reviews"] == []


class TestReviewAgentProtocol:
    """Tests for protocol compliance."""

    def test_review_agent_is_llm_agent_protocol(self):
        """ReviewAgent satisfies LLMAgentProtocol."""
        agent = ReviewAgent()
        assert isinstance(agent, LLMAgentProtocol)

    def test_review_agent_is_agent_protocol(self):
        """ReviewAgent satisfies AgentProtocol."""
        agent = ReviewAgent()
        assert isinstance(agent, AgentProtocol)


class TestReviewSystemPrompt:
    """Tests for the built-in review system prompt."""

    def test_prompt_contains_mtf(self):
        """System prompt includes MTF review instructions."""
        assert "MTF" in _REVIEW_SYSTEM_PROMPT

    def test_prompt_contains_spot(self):
        """System prompt includes spot size review instructions."""
        assert "spot" in _REVIEW_SYSTEM_PROMPT.lower()

    def test_prompt_contains_distortion(self):
        """System prompt includes distortion review instructions."""
        assert "distortion" in _REVIEW_SYSTEM_PROMPT.lower()

    def test_prompt_contains_cra(self):
        """System prompt includes CRA review instructions."""
        assert "CRA" in _REVIEW_SYSTEM_PROMPT

    def test_prompt_contains_pass_fail(self):
        """System prompt instructs LLM to return PASS/FAIL."""
        assert "PASS" in _REVIEW_SYSTEM_PROMPT
        assert "FAIL" in _REVIEW_SYSTEM_PROMPT

    def test_prompt_forbids_fabrication(self):
        """System prompt instructs LLM not to fabricate data."""
        assert "Do not fabricate data" in _REVIEW_SYSTEM_PROMPT

    def test_prompt_forbids_design_changes(self):
        """System prompt instructs LLM not to suggest design changes."""
        assert "Do not suggest design changes" in _REVIEW_SYSTEM_PROMPT

    def test_prompt_contains_json_format(self):
        """System prompt instructs LLM to return JSON."""
        assert "JSON" in _REVIEW_SYSTEM_PROMPT
        assert "reviews" in _REVIEW_SYSTEM_PROMPT
        assert "overall" in _REVIEW_SYSTEM_PROMPT
