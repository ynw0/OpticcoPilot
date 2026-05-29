"""Tests for LLM agent protocol types."""

from __future__ import annotations

from typing import Any

from opticcopilot.agents.base import (
    AgentProtocol,
    AgentResult,
    LLMExecutionResult,
    LLMAgentProtocol,
    TaskContext,
)


def test_task_context_llm_fields() -> None:
    """TaskContext has llm_context and use_llm fields with defaults."""
    ctx = TaskContext(goal="test")
    assert ctx.llm_context == {}
    assert ctx.use_llm is True


def test_task_context_use_llm_false() -> None:
    """TaskContext.use_llm can be set to False."""
    ctx = TaskContext(goal="test", use_llm=False)
    assert ctx.use_llm is False


def test_llm_execution_result_defaults() -> None:
    """LLMExecutionResult has correct defaults."""
    result = LLMExecutionResult(
        thought_process="reasoning",
        final_response="output",
    )
    assert result.thought_process == "reasoning"
    assert result.final_response == "output"
    assert result.tool_calls == []
    assert result.tokens_used == 0
    assert result.cost == 0.0


def test_llm_execution_result_full() -> None:
    """LLMExecutionResult accepts all fields."""
    result = LLMExecutionResult(
        thought_process="analysis",
        tool_calls=[{"name": "test_tool", "arguments": {}}],
        final_response="done",
        tokens_used=1500,
        cost=0.03,
    )
    assert result.tokens_used == 1500
    assert result.cost == 0.03
    assert len(result.tool_calls) == 1


def test_llm_agent_protocol_checkable() -> None:
    """Classes implementing execute_with_llm satisfy LLMAgentProtocol."""

    class LLMAgent:
        def execute_with_llm(
            self, task: TaskContext, llm_client: Any
        ) -> LLMExecutionResult:
            return LLMExecutionResult(
                thought_process="thought",
                final_response="response",
            )

    assert isinstance(LLMAgent(), LLMAgentProtocol)


def test_llm_agent_protocol_requires_correct_signature() -> None:
    """Wrong signature does not satisfy LLMAgentProtocol."""

    class BadAgent:
        def execute(self, task: TaskContext) -> AgentResult:
            return AgentResult(success=True)

    assert not isinstance(BadAgent(), LLMAgentProtocol)


def test_agent_protocol_backward_compatible() -> None:
    """Existing AgentProtocol usage still works."""

    class LegacyAgent:
        def execute(self, task: TaskContext) -> AgentResult:
            return AgentResult(success=True)

    assert isinstance(LegacyAgent(), AgentProtocol)


def test_task_context_old_signature_works() -> None:
    """TaskContext can be created with old positional args."""
    ctx = TaskContext(goal="test", constraints={}, context={})
    assert ctx.goal == "test"
    assert ctx.constraints == {}
    assert ctx.context == {}


def test_llm_context_field() -> None:
    """TaskContext accepts llm_context kwarg."""
    ctx = TaskContext(
        goal="test",
        llm_context={"system": "you are helpful", "history": []},
    )
    assert ctx.llm_context["system"] == "you are helpful"