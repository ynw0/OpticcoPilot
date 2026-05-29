"""Unit tests for AgentOrchestrator."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from opticcopilot.agents.base import (
    AgentProtocol,
    AgentResult,
    LLMAgentProtocol,
    LLMExecutionResult,
    TaskContext,
)
from opticcopilot.agents.orchestrator import AgentOrchestrator


class DummyAgent:
    """Simple agent that returns predefined data."""

    def __init__(self, data: dict[str, Any] | None = None, success: bool = True) -> None:
        self.data = data or {}
        self.success = success

    def execute(self, task: TaskContext) -> AgentResult:
        output = dict(self.data)
        if "previous_result" in task.context:
            output["received_previous"] = task.context["previous_result"]
        return AgentResult(
            success=self.success,
            data=output,
            messages=["dummy done"],
        )


class FailingAgent:
    """Agent that always fails."""

    def execute(self, task: TaskContext) -> AgentResult:
        return AgentResult(
            success=False,
            data={},
            errors=["intentional failure"],
            messages=["failed"],
        )


class ExceptionAgent:
    """Agent that raises an exception."""

    def execute(self, task: TaskContext) -> AgentResult:
        raise RuntimeError("boom")


class DummyLLMAgent:
    """Agent implementing LLMAgentProtocol."""

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        self.data = data or {}

    def execute_with_llm(
        self, task: TaskContext, llm_client: Any
    ) -> LLMExecutionResult:
        return LLMExecutionResult(
            thought_process="thinking",
            tool_calls=[{"name": "tool", "arguments": {}}],
            final_response="llm done",
            tokens_used=100,
            cost=0.01,
        )


class BadAgent:
    """Agent that implements neither protocol."""

    pass


class TestInit:
    """Tests for AgentOrchestrator initialization."""

    def test_default_config(self) -> None:
        """Default on_failure is abort."""
        orch = AgentOrchestrator(agents=[])
        assert orch.on_failure == "abort"
        assert orch.agents == []

    def test_custom_config(self) -> None:
        """Config can set on_failure to skip."""
        orch = AgentOrchestrator(agents=[], config={"on_failure": "skip"})
        assert orch.on_failure == "skip"

    def test_invalid_config_raises(self) -> None:
        """Invalid on_failure value raises ValueError."""
        with pytest.raises(ValueError, match='Must be "skip" or "abort"'):
            AgentOrchestrator(agents=[], config={"on_failure": "invalid"})


class TestExecute:
    """Tests for the execute() method."""

    def test_empty_agent_list(self) -> None:
        """Executing with no agents returns empty success result."""
        orch = AgentOrchestrator(agents=[])
        task = TaskContext(goal="test")
        result = orch.execute(task)

        assert result.success is True
        assert result.data == {}
        assert result.errors == []

    def test_single_agent(self) -> None:
        """Single agent executes and its data is aggregated."""
        orch = AgentOrchestrator(agents=[("a1", DummyAgent({"key": "val"}))])
        task = TaskContext(goal="test")
        result = orch.execute(task)

        assert result.success is True
        assert result.data == {"a1": {"key": "val"}}
        assert "dummy done" in result.messages

    def test_multiple_agents_sequential(self) -> None:
        """Multiple agents execute in order and data is aggregated."""
        orch = AgentOrchestrator(agents=[
            ("a1", DummyAgent({"step": 1})),
            ("a2", DummyAgent({"step": 2})),
        ])
        task = TaskContext(goal="test")
        result = orch.execute(task)

        assert result.success is True
        assert result.data["a1"] == {"step": 1}
        assert result.data["a2"]["step"] == 2
        assert result.data["a2"]["received_previous"] == {"step": 1}

    def test_previous_result_passed_to_next_agent(self) -> None:
        """Previous agent's result data is injected into next agent's context."""
        orch = AgentOrchestrator(agents=[
            ("a1", DummyAgent({"output": "from_a1"})),
            ("a2", DummyAgent({"output": "from_a2"})),
        ])
        task = TaskContext(goal="test")
        result = orch.execute(task)

        assert result.success is True
        assert result.data["a2"]["received_previous"] == {"output": "from_a1"}

    def test_abort_on_failure(self) -> None:
        """Abort stops chain on first failure."""
        orch = AgentOrchestrator(
            agents=[
                ("a1", DummyAgent({"ok": True})),
                ("a2", FailingAgent()),
                ("a3", DummyAgent({"ok": True})),
            ],
            config={"on_failure": "abort"},
        )
        task = TaskContext(goal="test")
        result = orch.execute(task)

        assert result.success is False
        assert "a1" in result.data
        assert "a2" in result.data
        assert "a3" not in result.data
        assert any("intentional failure" in e for e in result.errors)

    def test_skip_on_failure(self) -> None:
        """Skip continues chain after a failure."""
        orch = AgentOrchestrator(
            agents=[
                ("a1", DummyAgent({"ok": True})),
                ("a2", FailingAgent()),
                ("a3", DummyAgent({"ok": True})),
            ],
            config={"on_failure": "skip"},
        )
        task = TaskContext(goal="test")
        result = orch.execute(task)

        assert result.success is False
        assert "a1" in result.data
        assert "a2" in result.data
        assert "a3" in result.data
        assert any("intentional failure" in e for e in result.errors)

    def test_exception_abort(self) -> None:
        """Exception aborts chain by default."""
        orch = AgentOrchestrator(
            agents=[
                ("a1", DummyAgent({"ok": True})),
                ("a2", ExceptionAgent()),
                ("a3", DummyAgent({"ok": True})),
            ],
        )
        task = TaskContext(goal="test")
        result = orch.execute(task)

        assert result.success is False
        assert "a1" in result.data
        assert "a2" not in result.data
        assert "a3" not in result.data
        assert any("boom" in e for e in result.errors)

    def test_exception_skip(self) -> None:
        """Exception with skip continues chain."""
        orch = AgentOrchestrator(
            agents=[
                ("a1", DummyAgent({"ok": True})),
                ("a2", ExceptionAgent()),
                ("a3", DummyAgent({"ok": True})),
            ],
            config={"on_failure": "skip"},
        )
        task = TaskContext(goal="test")
        result = orch.execute(task)

        assert result.success is False
        assert "a1" in result.data
        assert "a2" not in result.data
        assert "a3" in result.data

    def test_llm_agent_with_client(self) -> None:
        """LLM agent is called via execute_with_llm when client is provided."""
        orch = AgentOrchestrator(agents=[("llm1", DummyLLMAgent())])
        task = TaskContext(goal="test")
        mock_client = MagicMock()
        result = orch.execute(task, llm_client=mock_client)

        assert result.success is True
        assert result.data["llm1"]["final_response"] == "llm done"
        assert result.data["llm1"]["tokens_used"] == 100
        assert result.data["llm1"]["cost"] == 0.01

    def test_llm_agent_without_client_falls_back(self) -> None:
        """LLM agent without execute() and no client raises TypeError."""
        agent = DummyLLMAgent()
        orch = AgentOrchestrator(agents=[("llm1", agent)])
        task = TaskContext(goal="test")
        result = orch.execute(task, llm_client=None)

        assert result.success is False
        assert any("does not implement" in e for e in result.errors)

    def test_mixed_agents(self) -> None:
        """Orchestrator handles mix of regular and LLM agents."""
        orch = AgentOrchestrator(agents=[
            ("regular", DummyAgent({"type": "regular"})),
            ("llm", DummyLLMAgent()),
        ])
        task = TaskContext(goal="test")
        mock_client = MagicMock()
        result = orch.execute(task, llm_client=mock_client)

        assert result.success is True
        assert result.data["regular"]["type"] == "regular"
        assert result.data["llm"]["final_response"] == "llm done"

    def test_bad_agent_caught_as_failure(self) -> None:
        """Agent that implements neither protocol is caught as a failure."""
        orch = AgentOrchestrator(agents=[("bad", BadAgent())])
        task = TaskContext(goal="test")
        result = orch.execute(task)

        assert result.success is False
        assert any("does not implement" in e for e in result.errors)

    def test_messages_and_errors_aggregated(self) -> None:
        """Messages and errors from all agents are collected."""
        orch = AgentOrchestrator(agents=[
            ("a1", DummyAgent({"x": 1})),
            ("a2", FailingAgent()),
        ], config={"on_failure": "skip"})
        task = TaskContext(goal="test")
        result = orch.execute(task)

        assert "dummy done" in result.messages
        assert "failed" in result.messages
        assert any("intentional failure" in e for e in result.errors)

    def test_original_task_context_preserved(self) -> None:
        """Original task context is not mutated."""
        orch = AgentOrchestrator(agents=[
            ("a1", DummyAgent({"x": 1})),
            ("a2", DummyAgent({"x": 2})),
        ])
        task = TaskContext(goal="test", context={"original": True})
        orch.execute(task)

        assert task.context == {"original": True}
        assert "previous_result" not in task.context

    def test_first_agent_receives_no_previous_result(self) -> None:
        """First agent does not receive previous_result in context."""
        orch = AgentOrchestrator(agents=[("a1", DummyAgent({"x": 1}))])
        task = TaskContext(goal="test")
        result = orch.execute(task)

        assert "received_previous" not in result.data["a1"]


class TestProtocolCompliance:
    """Tests for protocol compliance of dummy test agents."""

    def test_dummy_agent_implements_agent_protocol(self) -> None:
        assert isinstance(DummyAgent(), AgentProtocol)

    def test_failing_agent_implements_agent_protocol(self) -> None:
        assert isinstance(FailingAgent(), AgentProtocol)

    def test_dummy_llm_agent_implements_llm_protocol(self) -> None:
        assert isinstance(DummyLLMAgent(), LLMAgentProtocol)

    def test_bad_agent_implements_neither(self) -> None:
        assert not isinstance(BadAgent(), AgentProtocol)
        assert not isinstance(BadAgent(), LLMAgentProtocol)
