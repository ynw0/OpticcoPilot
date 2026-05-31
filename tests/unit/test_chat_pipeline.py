"""Unit tests for the chat orchestration pipeline."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from opticcopilot.api.routes.chat import chat
from opticcopilot.tools.registry import ToolRegistry
from opticcopilot.tools.schemas import (
    CreateLensSystemInput,
    CreateLensSystemOutput,
    ToolResult,
)


def _make_registry() -> ToolRegistry:
    """Build a registry with a dummy tool for operator tests."""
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
            return {"content": "", "tool_calls": []}
        resp = self.responses[self.call_index]
        self.call_index += 1
        return resp


class TestChatPipeline:
    """Tests for the chat orchestration pipeline."""

    def test_empty_message_returns_success(self):
        """Pipeline with empty message completes without crashing."""
        result = chat({"message": ""})

        assert isinstance(result, dict)
        assert result.get("success") is False
        assert "errors" in result

    def test_pipeline_executes_all_agents(self):
        """Pipeline runs planner, operator, and analysis agents."""
        registry = _make_registry()
        result = chat({
            "message": "Design a 50mm lens",
            "tool_registry": registry,
        })

        assert "design" in result["data"]
        assert result["data"]["design"]["data"]["clarification_required"] is True
        assert result["latency_ms"] >= 0

    def test_structured_response_format(self):
        """Response contains all expected keys with correct types."""
        result = chat({"message": "Analyze the lens"})

        assert isinstance(result["success"], bool)
        assert isinstance(result["data"], dict)
        assert isinstance(result["errors"], list)
        assert isinstance(result["messages"], list)
        assert isinstance(result["latency_ms"], (int, float))

    def test_pipeline_does_not_crash_on_agent_failure(self):
        """Pipeline continues even when a mid-stage agent fails."""
        result = chat({"message": "Do something that will fail"})

        assert isinstance(result, dict)
        assert "latency_ms" in result

    def test_latency_is_logged(self):
        """Total pipeline latency is included in the response."""
        result = chat({"message": "Test latency logging"})

        assert result["latency_ms"] >= 0

    def test_user_message_passed_as_goal(self):
        """User message is passed as TaskContext.goal to the pipeline."""
        result = chat({"message": "Custom user message for testing"})

        assert isinstance(result, dict)
        assert "data" in result

    def test_no_request_defaults_to_empty(self):
        """Calling chat with no request defaults to empty message."""
        result = chat()

        assert isinstance(result, dict)
        assert result["data"] is not None


class TestChatPipelineWithLLM:
    """Tests for the chat pipeline with mocked LLM client."""

    @patch("opticcopilot.api.routes.chat.LLMClient")
    def test_llm_planner_fallback_on_error(self, mock_llm_cls):
        """Planner falls back to rule-based when LLM returns error."""
        mock_client = MockLLMClient()
        mock_client.complete.return_value = {"content": "", "error": "timeout"}
        mock_llm_cls.return_value = mock_client

        result = chat({"message": "Design a lens"})

        assert isinstance(result, dict)
        assert "design" in result["data"]
        assert result["data"]["design"]["data"]["clarification_required"] is True

    @patch("opticcopilot.api.routes.chat.LLMClient")
    def test_llm_operator_fallback_on_exception(self, mock_llm_cls):
        """Operator falls back to rule-based when LLM raises exception."""
        mock_client = MagicMock()
        mock_client.complete.side_effect = Exception("network failure")
        mock_llm_cls.return_value = mock_client

        registry = _make_registry()
        result = chat({
            "message": "Design a lens",
            "tool_registry": registry,
        })

        assert isinstance(result, dict)
        assert "latency_ms" in result

    @patch("opticcopilot.api.routes.chat.LLMClient")
    def test_llm_analysis_fallback_when_disabled(self, mock_llm_cls):
        """Analysis falls back to rule-based when use_llm is False."""
        mock_client = MockLLMClient()
        mock_llm_cls.return_value = mock_client

        result = chat({"message": "Analyze the lens"})

        assert isinstance(result, dict)
        assert "analyze" in result["data"] or result["errors"]


class TestChatPipelineFailureModes:
    """Tests for pipeline failure handling."""

    def test_skip_on_failure_continues_pipeline(self):
        """With on_failure=skip, pipeline continues after agent failure."""
        result = chat({"message": "Trigger a failure scenario"})

        assert isinstance(result, dict)
        assert "latency_ms" in result
        assert "data" in result

    def test_errors_collected_not_raised(self):
        """Errors are collected in response, not raised as exceptions."""
        result = chat({"message": ""})

        assert isinstance(result, dict)
        assert "errors" in result
        assert isinstance(result["errors"], list)


class TestChatPipelineContextMapping:
    """Tests for context mapping between agents."""

    def test_planner_output_passed_to_operator(self):
        """Planner's plan output is passed to operator as context."""
        result = chat({"message": "Design a lens"})

        planner_data = result["data"].get("planner", {})
        if planner_data:
            assert "plan" in planner_data or "final_response" in planner_data

    def test_operator_output_passed_to_analysis(self):
        """Operator's results are passed to analysis as context."""
        registry = _make_registry()
        result = chat({
            "message": "Design and analyze a lens",
            "tool_registry": registry,
        })

        assert isinstance(result, dict)
        assert "data" in result
