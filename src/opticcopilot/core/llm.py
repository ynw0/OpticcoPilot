"""LLM client wrapping litellm with sync/async interfaces, retry, cost tracking, and fallback."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import litellm
import structlog

from opticcopilot.config.settings import get_settings

logger = structlog.get_logger(__name__)


class LLMClient:
    """Wraps litellm with retry, cost tracking, and function-calling fallback.

    Instances are created per-use; no global singleton.
    Settings are read lazily on the first call, not at import time.
    """

    def __init__(self) -> None:
        self._settings: Any = None

    def _lazy_init(self) -> None:
        """Load LLM settings on first use."""
        if self._settings is None:
            self._settings = get_settings().llm

    def supports_function_calling(self) -> bool:
        """Runtime detection of function-calling support for the configured model."""
        self._lazy_init()
        try:
            return litellm.supports_function_calling(model=self._settings.model)
        except Exception:
            return False

    def _build_request(
        self,
        messages: list[dict],
        tools: list[dict] | None,
        stream: bool,
    ) -> dict:
        """Construct the litellm request payload from settings."""
        self._lazy_init()
        req: dict[str, Any] = {
            "model": self._settings.model,
            "messages": messages,
            "temperature": self._settings.temperature,
            "max_tokens": self._settings.max_tokens,
            "timeout": self._settings.timeout,
            "stream": stream,
        }
        if self._settings.api_key:
            req["api_key"] = self._settings.api_key
        if self._settings.api_base:
            req["api_base"] = self._settings.api_base

        if tools:
            if self.supports_function_calling():
                req["tools"] = tools
            else:
                req["messages"] = self._inject_tool_fallback(messages, tools)

        return req

    def _inject_tool_fallback(
        self,
        messages: list[dict],
        tools: list[dict],
    ) -> list[dict]:
        """Append a system message with prompt-based JSON tool instructions."""
        tool_desc = json.dumps(tools, indent=2)
        fallback_msg = (
            "You have access to the following tools. "
            "Respond with a JSON object containing a 'tool_calls' array if you want to use a tool, "
            "or 'content' for a direct response.\n\n"
            f"Available tools:\n{tool_desc}"
        )
        new_messages = list(messages)
        new_messages.append({"role": "system", "content": fallback_msg})
        return new_messages

    async def complete_async(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        stream: bool = False,
    ) -> dict:
        """Native async completion using litellm.acompletion.

        Retries up to 3 times with exponential backoff (1s, 2s).
        Logs model, tokens, cost, and latency via structlog.
        Returns a dict with at least a 'content' key.
        """
        self._lazy_init()
        request = self._build_request(messages, tools, stream)

        last_exception: Exception | None = None
        for attempt in range(3):
            start = time.perf_counter()
            try:
                response = await litellm.acompletion(**request)
                latency_ms = (time.perf_counter() - start) * 1000

                choice = response.choices[0]
                message = choice.message
                content = message.content or ""

                usage = getattr(response, "usage", None)
                tokens = getattr(usage, "total_tokens", None) if usage else None
                cost = getattr(response, "_hidden_params", {}).get("response_cost") or getattr(
                    response, "cost", None
                )

                logger.info(
                    "llm_call",
                    model=self._settings.model,
                    tokens=tokens,
                    cost=cost,
                    latency_ms=round(latency_ms, 2),
                    attempt=attempt + 1,
                )

                result: dict[str, Any] = {
                    "content": content,
                    "model": self._settings.model,
                    "latency_ms": round(latency_ms, 2),
                }
                if tokens is not None:
                    result["tokens"] = tokens
                if cost is not None:
                    result["cost"] = cost

                tool_calls = getattr(message, "tool_calls", None)
                if tool_calls:
                    result["tool_calls"] = [
                        {
                            "id": tc.id,
                            "type": tc.type,
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments,
                            },
                        }
                        for tc in tool_calls
                    ]

                if not tool_calls and tools and not self.supports_function_calling():
                    try:
                        parsed = json.loads(content)
                        if "tool_calls" in parsed:
                            result["tool_calls"] = parsed["tool_calls"]
                            result["content"] = parsed.get("content", "")
                    except json.JSONDecodeError:
                        logger.warning("Failed to parse fallback tool calls from LLM response", exc_info=True)

                return result

            except Exception as exc:
                last_exception = exc
                latency_ms = (time.perf_counter() - start) * 1000
                logger.warning(
                    "llm_call_failed",
                    model=self._settings.model,
                    attempt=attempt + 1,
                    error=str(exc),
                    latency_ms=round(latency_ms, 2),
                )
                if attempt < 2:
                    await asyncio.sleep(2 ** attempt)

        return {
            "content": "",
            "error": str(last_exception) if last_exception else "unknown",
            "model": self._settings.model,
        }

    def complete(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        stream: bool = False,
    ) -> dict:
        """Sync wrapper around complete_async using asyncio.run()."""
        return asyncio.run(self.complete_async(messages, tools, stream))


_llm_client_instance = None


def get_llm_client():
    global _llm_client_instance
    if _llm_client_instance is None:
        _llm_client_instance = LLMClient()
    return _llm_client_instance

