"""Unit tests for LensArchitectAgent."""

from __future__ import annotations

import json
from typing import Any

from opticcopilot.agents.base import AgentResult, LLMExecutionResult, TaskContext
from opticcopilot.agents.lens_architect import (
    LensArchitectAgent,
    _build_user_prompt,
    _rule_based_fallback,
)


class TestRuleBasedRecommendation:
    """Tests for the heuristic recommendation engine."""

    def test_telephoto_long_fl_narrow_fov(self) -> None:
        specs = {"focal_length": 200, "f_number": 5.6, "fov": 10, "sensor_size": 24}
        result = _rule_based_fallback(specs)
        assert result["recommended_form"] == "Telephoto"
        assert result["element_count"] == 4
        assert "starting_prescription" in result

    def test_reverse_telephoto_wide_angle(self) -> None:
        specs = {"focal_length": 24, "f_number": 2.8, "fov": 84, "sensor_size": 36}
        result = _rule_based_fallback(specs)
        assert result["recommended_form"] == "Reverse Telephoto"
        assert result["element_count"] == 6

    def test_double_gauss_high_speed(self) -> None:
        specs = {"focal_length": 50, "f_number": 1.4, "fov": 46, "sensor_size": 36}
        result = _rule_based_fallback(specs)
        assert result["recommended_form"] == "Double Gauss"
        assert result["element_count"] == 6

    def test_tessar_moderate(self) -> None:
        specs = {"focal_length": 50, "f_number": 3.5, "fov": 40, "sensor_size": 24}
        result = _rule_based_fallback(specs)
        assert result["recommended_form"] == "Tessar"
        assert result["element_count"] == 4

    def test_cooke_triplet_fallback(self) -> None:
        specs = {"focal_length": 50, "f_number": 5.6, "fov": 50, "sensor_size": 24}
        result = _rule_based_fallback(specs)
        assert result["recommended_form"] == "Cooke Triplet"
        assert result["element_count"] == 3

    def test_reflective_request_keeps_reflective_form(self) -> None:
        specs = {
            "focal_length": 1000,
            "f_number": 10,
            "fov": 2,
            "lens_type": "cassegrain",
        }
        result = _rule_based_fallback(specs)
        assert result["recommended_form"] == "cassegrain"
        assert result["element_count"] == 2
        assert "MIRROR" in result["starting_prescription"]


class TestBuildUserPrompt:
    """Tests for prompt construction."""

    def test_includes_specs(self) -> None:
        specs = {"focal_length": 50, "f_number": 2.0, "fov": 40, "sensor_size": 24}
        prompt = _build_user_prompt(specs, [])
        assert "50" in prompt
        assert "2.0" in prompt
        assert "40" in prompt
        assert "24" in prompt

    def test_includes_kb_entries(self) -> None:
        specs = {"focal_length": 50}
        kb = [{"title": "Double Gauss Design", "content": "Symmetric layout with six elements."}]
        prompt = _build_user_prompt(specs, kb)
        assert "Double Gauss Design" in prompt
        assert "Symmetric layout" in prompt

    def test_handles_missing_fields(self) -> None:
        specs = {}
        prompt = _build_user_prompt(specs, [])
        assert "unknown" in prompt


class TestExecuteFallback:
    """Tests for the rule-based execute() fallback."""

    def test_returns_agent_result(self) -> None:
        agent = LensArchitectAgent()
        task = TaskContext(
            goal="Recommend a lens form",
            context={"specs": {"focal_length": 50, "f_number": 2.0, "fov": 40, "sensor_size": 24}},
            use_llm=False,
        )
        result = agent.execute(task)
        assert isinstance(result, AgentResult)
        assert result.success is True
        assert "recommended_form" in result.data
        assert result.data["recommended_form"] == "Double Gauss"

    def test_missing_specs_returns_error(self) -> None:
        agent = LensArchitectAgent()
        task = TaskContext(goal="Recommend a lens form", context={}, use_llm=False)
        result = agent.execute(task)
        assert result.success is False
        assert len(result.errors) > 0


class MockLLMClient:
    """Mock LLM client for testing execute_with_llm."""

    def __init__(self, response_content: str = "", raise_on_call: bool = False) -> None:
        self.response_content = response_content
        self.raise_on_call = raise_on_call
        self.messages: list[dict] | None = None

    def complete(self, messages: list[dict]) -> dict[str, Any]:
        self.messages = messages
        if self.raise_on_call:
            raise RuntimeError("LLM failure")
        return {
            "content": self.response_content,
            "tokens": 42,
            "cost": 0.001,
        }


class TestExecuteWithLLM:
    """Tests for the LLM-based execution path."""

    def test_returns_llm_execution_result(self) -> None:
        agent = LensArchitectAgent()
        llm_response = json.dumps({
            "recommended_form": "Tessar",
            "element_count": 4,
            "starting_prescription": "Front doublet + rear meniscus",
            "reasoning": "Moderate specs suit Tessar.",
            "knowledge_references": ["Tessar History"],
        })
        client = MockLLMClient(response_content=llm_response)
        task = TaskContext(
            goal="Recommend a lens form",
            context={"specs": {"focal_length": 50, "f_number": 3.5, "fov": 40, "sensor_size": 24}},
        )
        result = agent.execute_with_llm(task, client)
        assert isinstance(result, LLMExecutionResult)
        assert result.tokens_used == 42
        assert result.cost == 0.001
        data = json.loads(result.final_response)
        assert data["recommended_form"] == "Tessar"
        assert data["element_count"] == 4

    def test_references_kb_from_llm_context(self) -> None:
        agent = LensArchitectAgent()
        llm_response = json.dumps({
            "recommended_form": "Double Gauss",
            "element_count": 6,
            "starting_prescription": "Symmetric stop",
            "reasoning": "High speed.",
            "knowledge_references": [],
        })
        client = MockLLMClient(response_content=llm_response)
        task = TaskContext(
            goal="Recommend a lens form",
            context={"specs": {"focal_length": 50, "f_number": 1.4, "fov": 46, "sensor_size": 36}},
            llm_context={
                "knowledge_entries": [
                    {"title": "Double Gauss Fundamentals", "content": "Classic high-speed form."}
                ]
            },
        )
        result = agent.execute_with_llm(task, client)
        data = json.loads(result.final_response)
        assert "Double Gauss Fundamentals" in data["knowledge_references"]

    def test_references_kb_from_context(self) -> None:
        agent = LensArchitectAgent()
        llm_response = json.dumps({
            "recommended_form": "Cooke Triplet",
            "element_count": 3,
            "starting_prescription": "Three elements",
            "reasoning": "General purpose.",
            "knowledge_references": [],
        })
        client = MockLLMClient(response_content=llm_response)
        task = TaskContext(
            goal="Recommend a lens form",
            context={
                "specs": {"focal_length": 50, "f_number": 5.6, "fov": 50, "sensor_size": 24},
                "knowledge_entries": [
                    {"title": "Triplet Design Guide", "content": "Versatile three-element form."}
                ],
            },
        )
        result = agent.execute_with_llm(task, client)
        data = json.loads(result.final_response)
        assert "Triplet Design Guide" in data["knowledge_references"]

    def test_missing_specs_returns_empty_result(self) -> None:
        agent = LensArchitectAgent()
        client = MockLLMClient(response_content="{}")
        task = TaskContext(goal="Recommend a lens form", context={})
        result = agent.execute_with_llm(task, client)
        assert isinstance(result, LLMExecutionResult)
        data = json.loads(result.final_response)
        assert data["recommended_form"] == ""
        assert data["element_count"] == 0

    def test_llm_failure_falls_back_to_rule_based(self) -> None:
        agent = LensArchitectAgent()
        client = MockLLMClient(raise_on_call=True)
        task = TaskContext(
            goal="Recommend a lens form",
            context={"specs": {"focal_length": 50, "f_number": 2.0, "fov": 40, "sensor_size": 24}},
        )
        result = agent.execute_with_llm(task, client)
        assert isinstance(result, LLMExecutionResult)
        assert result.thought_process.startswith("ERROR:")
        assert "rule-based fallback recommendation is not confirmed" in result.thought_process
        data = json.loads(result.final_response)
        assert data["recommended_form"] == "Double Gauss"

    def test_malformed_json_falls_back_to_rule_based(self) -> None:
        agent = LensArchitectAgent()
        client = MockLLMClient(response_content="not json")
        task = TaskContext(
            goal="Recommend a lens form",
            context={"specs": {"focal_length": 50, "f_number": 2.0, "fov": 40, "sensor_size": 24}},
        )
        result = agent.execute_with_llm(task, client)
        assert "rule-based fallback" in result.thought_process
        data = json.loads(result.final_response)
        assert data["recommended_form"] == "Double Gauss"

    def test_incomplete_json_falls_back_to_rule_based(self) -> None:
        agent = LensArchitectAgent()
        client = MockLLMClient(response_content=json.dumps({"recommended_form": "Tessar"}))
        task = TaskContext(
            goal="Recommend a lens form",
            context={"specs": {"focal_length": 50, "f_number": 2.0, "fov": 40, "sensor_size": 24}},
        )
        result = agent.execute_with_llm(task, client)
        assert "rule-based fallback" in result.thought_process
        data = json.loads(result.final_response)
        assert data["recommended_form"] == "Double Gauss"

    def test_parses_markdown_json_block(self) -> None:
        agent = LensArchitectAgent()
        llm_response = (
            "```json\n"
            + json.dumps({
                "recommended_form": "Petzval",
                "element_count": 4,
                "starting_prescription": "Two positive groups",
                "reasoning": "Portrait lens.",
                "knowledge_references": ["Petzval Design"],
            })
            + "\n```"
        )
        client = MockLLMClient(response_content=llm_response)
        task = TaskContext(
            goal="Recommend a lens form",
            context={"specs": {"focal_length": 85, "f_number": 2.0, "fov": 30, "sensor_size": 36}},
        )
        result = agent.execute_with_llm(task, client)
        data = json.loads(result.final_response)
        assert data["recommended_form"] == "Petzval"

    def test_parses_generic_markdown_block(self) -> None:
        agent = LensArchitectAgent()
        llm_response = (
            "```\n"
            + json.dumps({
                "recommended_form": "Singlet",
                "element_count": 1,
                "starting_prescription": "One biconvex lens",
                "reasoning": "Simple collimator.",
                "knowledge_references": [],
            })
            + "\n```"
        )
        client = MockLLMClient(response_content=llm_response)
        task = TaskContext(
            goal="Recommend a lens form",
            context={"specs": {"focal_length": 100, "f_number": 8.0, "fov": 5, "sensor_size": 10}},
        )
        result = agent.execute_with_llm(task, client)
        data = json.loads(result.final_response)
        assert data["recommended_form"] == "Singlet"

    def test_system_prompt_in_messages(self) -> None:
        agent = LensArchitectAgent()
        client = MockLLMClient(response_content=json.dumps({
            "recommended_form": "Tessar",
            "element_count": 4,
            "starting_prescription": "Front doublet + rear meniscus",
            "reasoning": "Moderate specs.",
            "knowledge_references": [],
        }))
        task = TaskContext(
            goal="Recommend a lens form",
            context={"specs": {"focal_length": 50, "f_number": 3.5, "fov": 40, "sensor_size": 24}},
        )
        agent.execute_with_llm(task, client)
        assert client.messages is not None
        assert client.messages[0]["role"] == "system"
        assert "lens architect" in client.messages[0]["content"].lower()

    def test_user_prompt_includes_specs(self) -> None:
        agent = LensArchitectAgent()
        client = MockLLMClient(response_content=json.dumps({
            "recommended_form": "Tessar",
            "element_count": 4,
            "starting_prescription": "Front doublet + rear meniscus",
            "reasoning": "Moderate specs.",
            "knowledge_references": [],
        }))
        task = TaskContext(
            goal="Recommend a lens form",
            context={"specs": {"focal_length": 50, "f_number": 3.5, "fov": 40, "sensor_size": 24}},
        )
        agent.execute_with_llm(task, client)
        assert client.messages is not None
        user_msg = client.messages[1]["content"]
        assert "50" in user_msg
        assert "3.5" in user_msg

    def test_graceful_no_kb_context(self) -> None:
        agent = LensArchitectAgent()
        llm_response = json.dumps({
            "recommended_form": "Cooke Triplet",
            "element_count": 3,
            "starting_prescription": "Three elements",
            "reasoning": "General purpose.",
            "knowledge_references": [],
        })
        client = MockLLMClient(response_content=llm_response)
        task = TaskContext(
            goal="Recommend a lens form",
            context={"specs": {"focal_length": 50, "f_number": 5.6, "fov": 50, "sensor_size": 24}},
        )
        result = agent.execute_with_llm(task, client)
        data = json.loads(result.final_response)
        assert data["knowledge_references"] == []
