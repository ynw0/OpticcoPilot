"""Unit tests for PlannerAgent (rule-based and LLM function-calling)."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from opticcopilot.agents.base import (
    LLMAgentProtocol,
    LLMExecutionResult,
    TaskContext,
)
from opticcopilot.agents.planner import PlannerAgent
from opticcopilot.tools.registry import ToolRegistry
from opticcopilot.tools.schemas import (
    AnalyzeLensInput,
    AnalyzeLensOutput,
    CreateLensSystemInput,
    CreateLensSystemOutput,
)


def dummy_tool(**kwargs: Any) -> Any:
    """Dummy tool for testing."""
    from opticcopilot.tools.schemas import ToolResult
    return ToolResult.ok({"ok": True})


@pytest.fixture
def populated_registry() -> ToolRegistry:
    """Registry with a few tools for LLM planning tests."""
    registry = ToolRegistry()
    registry.register(
        "create_lens_system",
        dummy_tool,
        CreateLensSystemInput,
        CreateLensSystemOutput,
    )
    registry.register(
        "analyze_lens",
        dummy_tool,
        AnalyzeLensInput,
        AnalyzeLensOutput,
    )
    return registry


class TestRuleBasedExecute:
    """Tests for the existing rule-based execute() method."""

    def test_design_goal(self) -> None:
        """Design keywords produce a design plan."""
        agent = PlannerAgent()
        task = TaskContext(goal="Design a 50mm lens", use_llm=False)
        result = agent.execute(task)

        assert result.success is True
        assert "plan" in result.data
        plan = result.data["plan"]
        assert len(plan) > 0
        assert plan[0]["tool"] == "create_lens_system"

    def test_analyze_goal(self) -> None:
        """Analyze keywords produce an analysis plan."""
        agent = PlannerAgent()
        task = TaskContext(goal="Analyze the current lens", use_llm=False)
        result = agent.execute(task)

        assert result.success is True
        plan = result.data["plan"]
        assert any(step["tool"] == "analyze_lens" for step in plan)

    def test_optimize_goal(self) -> None:
        """Optimize keywords produce an optimization plan."""
        agent = PlannerAgent()
        task = TaskContext(goal="Optimize the lens performance", use_llm=False)
        result = agent.execute(task)

        assert result.success is True
        plan = result.data["plan"]
        assert any(step["tool"] == "optimize_lens" for step in plan)

    def test_fallback_goal(self) -> None:
        """Unrecognized goal falls back to generic plan."""
        agent = PlannerAgent()
        task = TaskContext(goal="Do something weird", use_llm=False)
        result = agent.execute(task)

        assert result.success is True
        plan = result.data["plan"]
        assert len(plan) > 0

    def test_default_tools_when_none_provided(self) -> None:
        """When no available_tools in context, default list is used."""
        agent = PlannerAgent()
        task = TaskContext(goal="design", use_llm=False)
        result = agent.execute(task)

        assert result.success is True
        plan = result.data["plan"]
        assert len(plan) > 0


class TestLLMAgentProtocol:
    """Tests for LLMAgentProtocol compliance."""

    def test_planner_implements_llm_agent_protocol(self) -> None:
        """PlannerAgent satisfies LLMAgentProtocol at runtime."""
        agent = PlannerAgent()
        assert isinstance(agent, LLMAgentProtocol)


class TestExecuteWithLLM:
    """Tests for execute_with_llm() method."""

    def test_fallback_when_use_llm_false(self) -> None:
        """When use_llm=False, falls back to rule-based execute()."""
        agent = PlannerAgent()
        task = TaskContext(goal="design", use_llm=False)
        result = agent.execute_with_llm(task, llm_client=MagicMock())

        assert isinstance(result, LLMExecutionResult)
        assert result.tokens_used == 0
        assert result.cost == 0.0
        assert len(result.tool_calls) > 0
        assert "Fallback" in result.final_response or "plan" in result.final_response.lower()

    def test_fallback_when_no_registry(self) -> None:
        """When tool_registry is None, falls back to rule-based execute()."""
        agent = PlannerAgent()
        task = TaskContext(goal="design", use_llm=True)
        result = agent.execute_with_llm(task, llm_client=MagicMock())

        assert isinstance(result, LLMExecutionResult)
        assert result.tokens_used == 0
        assert len(result.tool_calls) > 0

    def test_fallback_when_llm_returns_error(
        self, populated_registry: ToolRegistry
    ) -> None:
        """When LLM response contains an error key, falls back to rule-based."""
        agent = PlannerAgent()
        task = TaskContext(goal="design", use_llm=True, tool_registry=populated_registry)

        mock_client = MagicMock()
        mock_client.complete.return_value = {"content": "", "error": "timeout"}

        result = agent.execute_with_llm(task, llm_client=mock_client)

        assert isinstance(result, LLMExecutionResult)
        assert result.tokens_used == 0
        assert len(result.tool_calls) > 0
        mock_client.complete.assert_called_once()

    def test_fallback_on_llm_exception(
        self, populated_registry: ToolRegistry
    ) -> None:
        """When LLM call raises an exception, falls back to rule-based."""
        agent = PlannerAgent()
        task = TaskContext(goal="design", use_llm=True, tool_registry=populated_registry)

        mock_client = MagicMock()
        mock_client.complete.side_effect = Exception("network failure")

        result = agent.execute_with_llm(task, llm_client=mock_client)

        assert isinstance(result, LLMExecutionResult)
        assert result.tokens_used == 0
        assert len(result.tool_calls) > 0

    def test_llm_success_with_tool_calls(self, populated_registry: ToolRegistry) -> None:
        """When LLM returns tool_calls, they are parsed into plan steps."""
        agent = PlannerAgent()
        task = TaskContext(
            goal="Design and analyze a lens",
            use_llm=True,
            tool_registry=populated_registry,
        )

        mock_client = MagicMock()
        mock_client.complete.return_value = {
            "content": "I will create the lens system first, then analyze it.",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "create_lens_system",
                        "arguments": '{"name": "design", "focal_length": 50}',
                    },
                },
                {
                    "id": "call_2",
                    "type": "function",
                    "function": {
                        "name": "analyze_lens",
                        "arguments": '{"system_id": "design"}',
                    },
                },
            ],
            "tokens": 150,
            "cost": 0.005,
        }

        result = agent.execute_with_llm(task, llm_client=mock_client)

        assert isinstance(result, LLMExecutionResult)
        assert result.tokens_used == 150
        assert result.cost == 0.005
        assert result.thought_process == "I will create the lens system first, then analyze it."
        assert len(result.tool_calls) == 2

        assert result.tool_calls[0]["name"] == "create_lens_system"
        assert result.tool_calls[0]["arguments"]["name"] == "design"
        assert result.tool_calls[1]["name"] == "analyze_lens"
        assert result.tool_calls[1]["arguments"]["system_id"] == "design"

        assert "2 steps" in result.final_response

        call_kwargs = mock_client.complete.call_args.kwargs
        assert "tools" in call_kwargs
        assert len(call_kwargs["tools"]) == 2

    def test_llm_success_no_tool_calls(self, populated_registry: ToolRegistry) -> None:
        """When LLM returns no tool_calls, result has empty tool_calls."""
        agent = PlannerAgent()
        task = TaskContext(
            goal="Design a lens",
            use_llm=True,
            tool_registry=populated_registry,
        )

        mock_client = MagicMock()
        mock_client.complete.return_value = {
            "content": "No tools needed.",
            "tokens": 50,
            "cost": 0.001,
        }

        result = agent.execute_with_llm(task, llm_client=mock_client)

        assert isinstance(result, LLMExecutionResult)
        assert result.tokens_used == 50
        assert result.cost == 0.001
        assert result.tool_calls == []
        assert "0 steps" in result.final_response

    def test_llm_messages_include_system_prompt(self, populated_registry: ToolRegistry) -> None:
        """LLM call should include the optical engineering system prompt."""
        agent = PlannerAgent()
        task = TaskContext(
            goal="Design a fast lens",
            use_llm=True,
            tool_registry=populated_registry,
        )

        mock_client = MagicMock()
        mock_client.complete.return_value = {
            "content": "",
            "tool_calls": [],
        }

        agent.execute_with_llm(task, llm_client=mock_client)

        call_kwargs = mock_client.complete.call_args.kwargs
        messages = call_kwargs["messages"]
        assert any(
            m["role"] == "system" and "optical engineering" in m["content"]
            for m in messages
        )
        assert any(
            m["role"] == "user" and m["content"] == "Design a fast lens"
            for m in messages
        )

    def test_llm_tools_from_registry(self, populated_registry: ToolRegistry) -> None:
        """Tools passed to LLM should come from the tool registry."""
        agent = PlannerAgent()
        task = TaskContext(
            goal="Design a lens",
            use_llm=True,
            tool_registry=populated_registry,
        )

        mock_client = MagicMock()
        mock_client.complete.return_value = {
            "content": "",
            "tool_calls": [],
        }

        agent.execute_with_llm(task, llm_client=mock_client)

        call_kwargs = mock_client.complete.call_args.kwargs
        tools = call_kwargs["tools"]
        names = {t["function"]["name"] for t in tools}
        assert "create_lens_system" in names
        assert "analyze_lens" in names

    def test_parsed_tool_calls_match_plan_steps(self, populated_registry: ToolRegistry) -> None:
        """Parsed tool_calls and implied plan steps should be consistent."""
        agent = PlannerAgent()
        task = TaskContext(
            goal="Design and analyze",
            use_llm=True,
            tool_registry=populated_registry,
        )

        mock_client = MagicMock()
        mock_client.complete.return_value = {
            "content": "Plan: create then analyze.",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "create_lens_system",
                        "arguments": '{"name": "my_design", "focal_length": 100}',
                    },
                },
            ],
            "tokens": 80,
            "cost": 0.002,
        }

        result = agent.execute_with_llm(task, llm_client=mock_client)

        assert len(result.tool_calls) == 1
        assert result.tool_calls[0]["name"] == "create_lens_system"
        assert result.tool_calls[0]["arguments"]["name"] == "my_design"
        assert result.tool_calls[0]["arguments"]["focal_length"] == 100
