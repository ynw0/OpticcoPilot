"""Tests for agent base types."""

from __future__ import annotations

from opticcopilot.agents.base import AgentProtocol, AgentResult, TaskContext


def test_task_context() -> None:
    ctx = TaskContext(goal="test", constraints={}, context={})
    assert ctx.goal == "test"


def test_agent_result_defaults() -> None:
    result = AgentResult(success=True)
    assert result.data == {}
    assert result.errors == []
    assert result.messages == []


def test_agent_protocol_checkable() -> None:
    class DummyAgent:
        def execute(self, task: TaskContext) -> AgentResult:
            return AgentResult(success=True)

    assert isinstance(DummyAgent(), AgentProtocol)
