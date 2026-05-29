"""Unit tests for LLMClient (no real LLM calls)."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import structlog

from opticcopilot.config.settings import get_settings
from opticcopilot.core.llm import LLMClient


@pytest.fixture(autouse=True)
def clear_settings_cache():
    """Clear settings cache before each test."""
    get_settings.cache_clear()


@pytest.fixture
def mock_settings(monkeypatch):
    """Patch LLM settings with test-safe defaults."""
    settings = get_settings()
    settings.llm.model = "gpt-4o-mini"
    settings.llm.provider = "openai"
    settings.llm.api_key = "sk-test"
    settings.llm.api_base = ""
    settings.llm.temperature = 0.1
    settings.llm.max_tokens = 128
    settings.llm.timeout = 5
    monkeypatch.setattr(
        "opticcopilot.core.llm.get_settings",
        lambda: settings,
    )
    return settings


class MockMessage:
    """Mock litellm message object."""

    def __init__(self, content: str = "", tool_calls: list | None = None):
        self.content = content
        self.tool_calls = tool_calls


class MockChoice:
    """Mock litellm choice object."""

    def __init__(self, message: MockMessage):
        self.message = message


class MockUsage:
    """Mock litellm usage object."""

    def __init__(self, total_tokens: int):
        self.total_tokens = total_tokens


class MockResponse:
    """Mock litellm response object."""

    def __init__(
        self,
        content: str = "",
        total_tokens: int = 10,
        cost: float | None = 0.001,
        tool_calls: list | None = None,
    ):
        self.choices = [MockChoice(MockMessage(content=content, tool_calls=tool_calls))]
        self.usage = MockUsage(total_tokens=total_tokens)
        self._hidden_params = {"response_cost": cost}


def _make_tool_call(name: str, args: str) -> MagicMock:
    """Build a mock tool_call object."""
    tc = MagicMock()
    tc.id = "call_1"
    tc.type = "function"
    tc.function.name = name
    tc.function.arguments = args
    return tc


class TestCompleteAsync:
    """Tests for the native async complete_async method."""

    @pytest.mark.asyncio
    async def test_returns_dict_with_content(self, mock_settings):
        """complete_async must return a dict containing at least 'content'."""
        client = LLMClient()
        with patch("opticcopilot.core.llm.litellm.acompletion", new_callable=AsyncMock) as mock_ac:
            mock_ac.return_value = MockResponse(content="hello")
            result = await client.complete_async(messages=[{"role": "user", "content": "hi"}])

        assert isinstance(result, dict)
        assert result["content"] == "hello"
        assert "model" in result
        assert "latency_ms" in result

    @pytest.mark.asyncio
    async def test_includes_tokens_and_cost(self, mock_settings):
        """Result should include token count and cost when available."""
        client = LLMClient()
        with patch("opticcopilot.core.llm.litellm.acompletion", new_callable=AsyncMock) as mock_ac:
            mock_ac.return_value = MockResponse(content="ok", total_tokens=42, cost=0.005)
            result = await client.complete_async(messages=[{"role": "user", "content": "x"}])

        assert result["tokens"] == 42
        assert result["cost"] == 0.005

    @pytest.mark.asyncio
    async def test_tool_calls_extracted(self, mock_settings):
        """Native tool_calls from the response should be parsed into the result."""
        client = LLMClient()
        tc = _make_tool_call("analyze_lens", '{"system_id": "s1"}')
        with patch("opticcopilot.core.llm.litellm.acompletion", new_callable=AsyncMock) as mock_ac:
            mock_ac.return_value = MockResponse(content="", tool_calls=[tc])
            with patch.object(client, "supports_function_calling", return_value=True):
                result = await client.complete_async(
                    messages=[{"role": "user", "content": "run analysis"}],
                    tools=[{"type": "function", "function": {"name": "analyze_lens"}}],
                )

        assert "tool_calls" in result
        assert result["tool_calls"][0]["function"]["name"] == "analyze_lens"

    @pytest.mark.asyncio
    async def test_retry_on_failure(self, mock_settings):
        """Should retry up to 3 times with exponential backoff on litellm errors."""
        client = LLMClient()
        with patch("opticcopilot.core.llm.litellm.acompletion", new_callable=AsyncMock) as mock_ac:
            mock_ac.side_effect = [
                Exception("timeout"),
                Exception("timeout"),
                MockResponse(content="success after retry"),
            ]
            with patch("opticcopilot.core.llm.asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
                result = await client.complete_async(messages=[{"role": "user", "content": "x"}])

        assert result["content"] == "success after retry"
        assert mock_ac.call_count == 3
        assert mock_sleep.call_count == 2
        mock_sleep.assert_any_call(1)
        mock_sleep.assert_any_call(2)

    @pytest.mark.asyncio
    async def test_all_retries_exhausted_returns_error(self, mock_settings):
        """When all retries fail, return a dict with an 'error' key."""
        client = LLMClient()
        with patch("opticcopilot.core.llm.litellm.acompletion", new_callable=AsyncMock) as mock_ac:
            mock_ac.side_effect = Exception("persistent failure")
            with patch("opticcopilot.core.llm.asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
                result = await client.complete_async(messages=[{"role": "user", "content": "x"}])

        assert result["content"] == ""
        assert "error" in result
        assert "persistent failure" in result["error"]
        assert mock_ac.call_count == 3
        assert mock_sleep.call_count == 2

    @pytest.mark.asyncio
    async def test_fallback_injects_system_message(self, mock_settings):
        """When function calling is unsupported, a system message with JSON instructions is injected."""  # noqa: E501
        client = LLMClient()
        with patch("opticcopilot.core.llm.litellm.acompletion", new_callable=AsyncMock) as mock_ac:
            mock_ac.return_value = MockResponse(content='{"tool_calls": [], "content": "ok"}')
            with patch.object(client, "supports_function_calling", return_value=False):
                result = await client.complete_async(
                    messages=[{"role": "user", "content": "do something"}],
                    tools=[{"type": "function", "function": {"name": "foo"}}],
                )

        call_kwargs = mock_ac.call_args.kwargs
        messages = call_kwargs["messages"]
        assert any(m["role"] == "system" and "JSON" in m["content"] for m in messages)
        assert result["content"] == "ok"

    @pytest.mark.asyncio
    async def test_fallback_parses_tool_calls_from_content(self, mock_settings):
        """Fallback mode should parse tool_calls from the model's JSON content."""
        client = LLMClient()
        tool_calls_json = [
            {"id": "c1", "type": "function", "function": {"name": "foo", "arguments": "{}"}},
        ]
        content = json.dumps({"tool_calls": tool_calls_json, "content": "done"})
        with patch("opticcopilot.core.llm.litellm.acompletion", new_callable=AsyncMock) as mock_ac:
            mock_ac.return_value = MockResponse(content=content)
            with patch.object(client, "supports_function_calling", return_value=False):
                result = await client.complete_async(
                    messages=[{"role": "user", "content": "x"}],
                    tools=[{"type": "function", "function": {"name": "foo"}}],
                )

        assert result["content"] == "done"
        assert "tool_calls" in result
        assert result["tool_calls"][0]["function"]["name"] == "foo"

    @pytest.mark.asyncio
    async def test_logs_llm_call(self, mock_settings, caplog):
        """Should emit structlog info on successful calls."""
        structlog.configure(
            processors=[
                structlog.stdlib.filter_by_level,
                structlog.stdlib.add_logger_name,
                structlog.stdlib.add_log_level,
                structlog.stdlib.PositionalArgumentsFormatter(),
                structlog.processors.StackInfoRenderer(),
                structlog.processors.UnicodeDecoder(),
                structlog.processors.JSONRenderer(),
            ],
            context_class=dict,
            logger_factory=structlog.stdlib.LoggerFactory(),
            wrapper_class=structlog.stdlib.BoundLogger,
            cache_logger_on_first_use=True,
        )

        client = LLMClient()
        with patch("opticcopilot.core.llm.litellm.acompletion", new_callable=AsyncMock) as mock_ac:
            mock_ac.return_value = MockResponse(content="hi")
            with patch("opticcopilot.core.llm.logger.info") as mock_log:
                await client.complete_async(messages=[{"role": "user", "content": "x"}])

        mock_log.assert_called_once()
        log_kwargs = mock_log.call_args.kwargs
        assert log_kwargs["model"] == "gpt-4o-mini"
        assert "tokens" in log_kwargs
        assert "cost" in log_kwargs
        assert "latency_ms" in log_kwargs


class TestCompleteSync:
    """Tests for the sync complete wrapper."""

    def test_uses_asyncio_run(self, mock_settings):
        """complete() should bridge to complete_async via asyncio.run()."""
        client = LLMClient()
        with patch.object(
            client,
            "complete_async",
            new_callable=AsyncMock,
            return_value={"content": "sync result"},
        ) as mock_async:
            result = client.complete(messages=[{"role": "user", "content": "x"}])

        assert result["content"] == "sync result"
        mock_async.assert_awaited_once()

    def test_returns_dict_with_content(self, mock_settings):
        """complete() must return a dict containing at least 'content'."""
        client = LLMClient()
        with patch("opticcopilot.core.llm.litellm.acompletion", new_callable=AsyncMock) as mock_ac:
            mock_ac.return_value = MockResponse(content="sync hello")
            result = client.complete(messages=[{"role": "user", "content": "hi"}])

        assert isinstance(result, dict)
        assert result["content"] == "sync hello"


class TestSupportsFunctionCalling:
    """Tests for runtime function-calling detection."""

    def test_returns_true_when_litellm_says_yes(self, mock_settings):
        """supports_function_calling should return True when litellm agrees."""
        client = LLMClient()
        with patch("opticcopilot.core.llm.litellm.supports_function_calling", return_value=True):
            assert client.supports_function_calling() is True

    def test_returns_false_when_litellm_says_no(self, mock_settings):
        """supports_function_calling should return False when litellm disagrees."""
        client = LLMClient()
        with patch("opticcopilot.core.llm.litellm.supports_function_calling", return_value=False):
            assert client.supports_function_calling() is False

    def test_returns_false_on_exception(self, mock_settings):
        """supports_function_calling should gracefully return False on errors."""
        client = LLMClient()
        with patch(
            "opticcopilot.core.llm.litellm.supports_function_calling",
            side_effect=Exception("model not found"),
        ):
            assert client.supports_function_calling() is False


class TestLazyInit:
    """Tests that settings are read lazily, not at import time."""

    def test_settings_not_loaded_on_construction(self):
        """LLMClient.__init__ should not touch settings."""
        client = LLMClient()
        assert client._settings is None

    def test_settings_loaded_on_first_call(self, mock_settings):
        """Settings should be populated after the first API call."""
        client = LLMClient()
        with patch("opticcopilot.core.llm.litellm.acompletion", new_callable=AsyncMock) as mock_ac:
            mock_ac.return_value = MockResponse(content="lazy")
            client.complete(messages=[{"role": "user", "content": "x"}])

        assert client._settings is not None
        assert client._settings.model == "gpt-4o-mini"


class TestErrorHandling:
    """Tests for graceful error handling."""

    @pytest.mark.asyncio
    async def test_no_crash_on_litellm_exception(self, mock_settings):
        """complete_async should return an error dict instead of raising."""
        client = LLMClient()
        with patch("opticcopilot.core.llm.litellm.acompletion", new_callable=AsyncMock) as mock_ac:
            mock_ac.side_effect = Exception("litellm exploded")
            with patch("opticcopilot.core.llm.asyncio.sleep", new_callable=AsyncMock):
                result = await client.complete_async(messages=[{"role": "user", "content": "x"}])

        assert "error" in result
        assert result["content"] == ""

    def test_no_crash_on_sync_litellm_exception(self, mock_settings):
        """complete should return an error dict instead of raising."""
        client = LLMClient()
        with patch("opticcopilot.core.llm.litellm.acompletion", new_callable=AsyncMock) as mock_ac:
            mock_ac.side_effect = Exception("litellm exploded")
            with patch("opticcopilot.core.llm.asyncio.sleep", new_callable=AsyncMock):
                result = client.complete(messages=[{"role": "user", "content": "x"}])

        assert "error" in result
        assert result["content"] == ""
