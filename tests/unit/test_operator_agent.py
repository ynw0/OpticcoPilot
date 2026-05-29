"""Unit tests for ZemaxOperatorAgent."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from opticcopilot.agents.base import LLMExecutionResult, TaskContext
from opticcopilot.agents.zemax_operator import ZemaxOperatorAgent
from opticcopilot.tools.registry import ToolRegistry
from opticcopilot.tools.schemas import (
    CreateLensSystemInput,
    CreateLensSystemOutput,
    ToolResult,
)


class MockLLMClient:
    """Mock LLM client that returns pre-configured responses."""

    def __init__(self, responses: list[dict] | None = None):
        self.responses = responses or []
        self.call_index = 0
        self.complete = MagicMock(side_effect=self._complete)

    def _complete(
        self, messages: list[dict], tools: list[dict] | None = None
    ) -> dict:
        if self.call_index >= len(self.responses):
            return {"content": '{"action": "continue", "reason": "default"}'}
        resp = self.responses[self.call_index]
        self.call_index += 1
        return resp


def _make_registry() -> ToolRegistry:
    """Build a registry with a single dummy tool."""
    registry = ToolRegistry()
    registry.register(
        "dummy_tool",
        lambda **kw: ToolResult.ok(
            {"system_id": "s1", "prescription": {}, "success": True}
        ),
        CreateLensSystemInput,
        CreateLensSystemOutput,
    )
    return registry


def _dummy_args(name: str) -> dict:
    return {
        "name": name,
        "focal_length": 50,
        "f_number": 4,
        "fov": 40,
        "wavelengths": [0.5],
        "fields": [(0, 0, 1)],
        "aperture": {"type": "EPD", "value": 10},
    }


def _make_task(
    plan: list[dict],
    registry: ToolRegistry | None = None,
    use_llm: bool = True,
    llm_context: dict | None = None,
) -> TaskContext:
    return TaskContext(
        goal="test",
        context={"plan": plan, "tool_registry": registry},
        use_llm=use_llm,
        llm_context=llm_context or {},
    )


class TestFallback:
    """Tests for fallback to linear execute()."""

    def test_fallback_use_llm_false(self):
        agent = ZemaxOperatorAgent()
        registry = _make_registry()
        plan = [{"step": 1, "tool": "dummy_tool", "args": _dummy_args("t")}]
        task = _make_task(plan, registry, use_llm=False)
        result = agent.execute_with_llm(task, MockLLMClient())

        assert isinstance(result, LLMExecutionResult)
        assert "fallback" in result.thought_process.lower()
        assert len(result.tool_calls) == 1
        assert result.tokens_used == 0
        assert result.cost == 0.0

    def test_fallback_no_llm_client(self):
        agent = ZemaxOperatorAgent()
        registry = _make_registry()
        plan = [{"step": 1, "tool": "dummy_tool", "args": _dummy_args("t")}]
        task = _make_task(plan, registry, use_llm=True)
        result = agent.execute_with_llm(task, None)

        assert isinstance(result, LLMExecutionResult)
        assert "fallback" in result.thought_process.lower()
        assert len(result.tool_calls) == 1

    def test_fallback_invalid_registry(self):
        agent = ZemaxOperatorAgent()
        plan = [{"step": 1, "tool": "dummy_tool", "args": {}}]
        task = _make_task(plan, registry="not_a_registry")
        result = agent.execute_with_llm(task, MockLLMClient())

        assert isinstance(result, LLMExecutionResult)
        assert "fallback" in result.thought_process.lower()

    def test_empty_plan(self):
        agent = ZemaxOperatorAgent()
        registry = _make_registry()
        task = _make_task([], registry)
        result = agent.execute_with_llm(task, MockLLMClient())

        assert result.thought_process == "No plan steps to execute."
        assert result.final_response == "Empty plan — nothing to do."
        assert result.tool_calls == []

    def test_llm_exception_fallback(self):
        agent = ZemaxOperatorAgent()
        registry = _make_registry()
        plan = [{"step": 1, "tool": "dummy_tool", "args": _dummy_args("t")}]
        task = _make_task(plan, registry)

        bad_client = MagicMock()
        bad_client.complete.side_effect = Exception("LLM exploded")

        result = agent.execute_with_llm(task, bad_client)
        assert isinstance(result, LLMExecutionResult)
        assert "fallback" in result.thought_process.lower()
        assert len(result.tool_calls) == 1


class TestLLMGuidedExecution:
    """Tests for LLM-guided execution path."""

    def test_llm_continue_executes_all_steps(self):
        agent = ZemaxOperatorAgent()
        registry = _make_registry()
        plan = [
            {"step": 1, "tool": "dummy_tool", "args": _dummy_args("t1")},
            {"step": 2, "tool": "dummy_tool", "args": _dummy_args("t2")},
        ]
        task = _make_task(plan, registry)
        client = MockLLMClient([
            {"content": '{"action": "continue", "reason": "ok"}',
             "tokens": 10, "cost": 0.001},
            {"content": '{"action": "continue", "reason": "ok"}',
             "tokens": 10, "cost": 0.001},
        ])

        result = agent.execute_with_llm(task, client)

        assert len(result.tool_calls) == 2
        assert result.tokens_used == 20
        assert result.cost == 0.002
        assert "continue" in result.thought_process
        assert "Executed 2 steps: 2 success, 0 failure" in result.final_response

    def test_llm_stop_halts_early(self):
        agent = ZemaxOperatorAgent()
        registry = _make_registry()
        plan = [
            {"step": 1, "tool": "dummy_tool", "args": _dummy_args("t1")},
            {"step": 2, "tool": "dummy_tool", "args": _dummy_args("t2")},
        ]
        task = _make_task(plan, registry)
        client = MockLLMClient([
            {"content": '{"action": "stop", "reason": "critical failure"}',
             "tokens": 5, "cost": 0.0005},
        ])

        result = agent.execute_with_llm(task, client)

        assert len(result.tool_calls) == 1
        assert "stop" in result.thought_process
        assert "critical failure" in result.thought_process

    def test_llm_retry_retries_step(self):
        agent = ZemaxOperatorAgent()
        registry = _make_registry()
        plan = [
            {"step": 1, "tool": "dummy_tool", "args": _dummy_args("t1")},
        ]
        task = _make_task(plan, registry)
        client = MockLLMClient([
            {"content": '{"action": "retry", "reason": "transient error"}',
             "tokens": 5, "cost": 0.0005},
            {"content": '{"action": "continue", "reason": "ok now"}',
             "tokens": 5, "cost": 0.0005},
        ])

        result = agent.execute_with_llm(task, client)

        assert len(result.tool_calls) == 2
        assert result.tool_calls[0]["step"] == result.tool_calls[1]["step"]
        assert "retry" in result.thought_process
        assert "ok now" in result.thought_process

    def test_max_iterations_enforced(self):
        agent = ZemaxOperatorAgent()
        registry = _make_registry()
        plan = [
            {"step": 1, "tool": "dummy_tool", "args": _dummy_args("t1")},
            {"step": 2, "tool": "dummy_tool", "args": _dummy_args("t2")},
        ]
        task = _make_task(plan, registry)
        responses = [
            {"content": '{"action": "retry", "reason": "again"}',
             "tokens": 1, "cost": 0.0001}
            for _ in range(15)
        ]
        client = MockLLMClient(responses)

        result = agent.execute_with_llm(task, client)

        assert len(result.tool_calls) == 10
        assert "Max iterations (10) reached" in result.thought_process

    def test_token_cost_aggregation(self):
        agent = ZemaxOperatorAgent()
        registry = _make_registry()
        plan = [
            {"step": 1, "tool": "dummy_tool", "args": _dummy_args("t1")},
        ]
        task = _make_task(plan, registry)
        client = MockLLMClient([
            {"content": '{"action": "continue", "reason": "ok"}',
             "tokens": 42, "cost": 0.005},
        ])

        result = agent.execute_with_llm(task, client)

        assert result.tokens_used == 42
        assert result.cost == 0.005

    def test_llm_context_history_injected(self):
        agent = ZemaxOperatorAgent()
        registry = _make_registry()
        plan = [
            {"step": 1, "tool": "dummy_tool", "args": _dummy_args("t1")},
        ]
        task = _make_task(
            plan,
            registry,
            llm_context={
                "history": [{"role": "user", "content": "prior context"}]
            },
        )
        client = MockLLMClient([
            {"content": '{"action": "continue", "reason": "ok"}'},
        ])

        agent.execute_with_llm(task, client)
        call_messages = client.complete.call_args[1]["messages"]
        assert any(m["content"] == "prior context" for m in call_messages)


class TestParseLLMDecision:
    """Tests for the _parse_llm_decision helper."""

    def test_json_continue(self):
        result = ZemaxOperatorAgent._parse_llm_decision(
            '{"action": "continue", "reason": "all good"}'
        )
        assert result == {"action": "continue", "reason": "all good"}

    def test_json_stop(self):
        result = ZemaxOperatorAgent._parse_llm_decision(
            '{"action": "stop", "reason": "fatal"}'
        )
        assert result == {"action": "stop", "reason": "fatal"}

    def test_json_retry(self):
        result = ZemaxOperatorAgent._parse_llm_decision(
            '{"action": "retry", "reason": "try again"}'
        )
        assert result == {"action": "retry", "reason": "try again"}

    def test_markdown_code_block(self):
        result = ZemaxOperatorAgent._parse_llm_decision(
            '```json\n{"action": "stop", "reason": "done"}\n```'
        )
        assert result == {"action": "stop", "reason": "done"}

    def test_plain_text_stop(self):
        result = ZemaxOperatorAgent._parse_llm_decision("I think we should stop here.")
        assert result["action"] == "stop"

    def test_plain_text_retry(self):
        result = ZemaxOperatorAgent._parse_llm_decision("Let's retry this step.")
        assert result["action"] == "retry"

    def test_invalid_defaults_continue(self):
        result = ZemaxOperatorAgent._parse_llm_decision("random gibberish")
        assert result["action"] == "continue"
        assert "default" in result["reason"].lower()

    def test_unknown_action_defaults_continue(self):
        result = ZemaxOperatorAgent._parse_llm_decision(
            '{"action": "jump", "reason": "leap"}'
        )
        assert result["action"] == "continue"


class TestStructlog:
    """Tests verifying structlog integration."""

    def test_decision_logged(self):
        agent = ZemaxOperatorAgent()
        registry = _make_registry()
        plan = [
            {"step": 1, "tool": "dummy_tool", "args": _dummy_args("t1")},
        ]
        task = _make_task(plan, registry)
        client = MockLLMClient([
            {"content": '{"action": "continue", "reason": "ok"}'},
        ])

        with patch("opticcopilot.agents.zemax_operator.logger.info") as mock_log:
            agent.execute_with_llm(task, client)

        decision_calls = [
            c for c in mock_log.call_args_list
            if c.kwargs.get("event") == "operator_llm_decision"
            or (c.args and c.args[0] == "operator_llm_decision")
        ]
        assert len(decision_calls) == 1
        kwargs = decision_calls[0].kwargs
        assert kwargs["action"] == "continue"
        assert kwargs["reason"] == "ok"
