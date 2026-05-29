"""Unit tests for MCP SSE client."""

from __future__ import annotations

import json
import threading
import time
from typing import Any
from unittest.mock import MagicMock, patch

import httpx
import pytest

from opticcopilot.core.mcp_client import (
    MCPConnectionError,
    MCPResponseError,
    MCPSSEClient,
    MCPTimeoutError,
)


class _MockStreamContext:
    """Context manager that yields queued SSE lines."""

    def __init__(self, lines: list[str]) -> None:
        self._lines = lines
        self._idx = 0
        self._lock = threading.Lock()
        self._closed = False

    def __enter__(self) -> _MockStreamContext:
        return self

    def __exit__(self, *args: Any) -> None:
        self._closed = True

    def iter_lines(self) -> Any:
        while True:
            with self._lock:
                if self._idx < len(self._lines):
                    line = self._lines[self._idx]
                    self._idx += 1
                    yield line.encode("utf-8")
                elif self._closed:
                    break
            time.sleep(0.01)

    def raise_for_status(self) -> None:
        pass


class _MockHttpxClient:
    """Mock httpx.Client that supports SSE streaming and POST."""

    def __init__(self, sse_lines: list[str]) -> None:
        self._sse_lines = sse_lines
        self.post = MagicMock()
        self.close = MagicMock()

    def stream(self, method: str, url: str, **kwargs: Any) -> _MockStreamContext:
        return _MockStreamContext(self._sse_lines)


def test_client_import() -> None:
    """Smoke test that the client class is importable."""
    from opticcopilot.core.mcp_client import MCPSSEClient

    assert MCPSSEClient is not None


def test_client_init() -> None:
    """Test basic instantiation."""
    client = MCPSSEClient("http://localhost:8000")
    assert client.base_url == "http://localhost:8000"
    assert client.timeout == 30
    assert not client._connected


def test_client_connect_success() -> None:
    """Test that connect parses the endpoint event."""
    sse_lines = [
        "event: endpoint",
        "data: /messages/?session_id=abc123",
        "",
    ]
    mock_client = _MockHttpxClient(sse_lines)

    with patch("opticcopilot.core.mcp_client.httpx.Client", return_value=mock_client):
        client = MCPSSEClient("http://localhost:8000", timeout=5)
        client.connect()
        assert client._endpoint == "/messages/?session_id=abc123"
        assert client._connected
        client.close()


def test_client_connect_timeout() -> None:
    """Test that connect raises when no endpoint event arrives."""
    sse_lines: list[str] = []
    mock_client = _MockHttpxClient(sse_lines)

    with patch("opticcopilot.core.mcp_client.httpx.Client", return_value=mock_client):
        client = MCPSSEClient("http://localhost:8000", timeout=1)
        with pytest.raises(MCPConnectionError):
            client.connect()
        assert not client._connected


def test_client_list_tools() -> None:
    """Test list_tools sends the correct JSON-RPC request."""
    sse_lines = [
        "event: endpoint",
        "data: /messages/?session_id=abc123",
        "",
    ]
    mock_client = _MockHttpxClient(sse_lines)
    mock_post_response = MagicMock()
    mock_post_response.raise_for_status = MagicMock()

    def _post_with_response(*args: Any, **kwargs: Any) -> MagicMock:
        response_msg = {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {"tools": [{"name": "tool1"}]},
        }
        client._handle_sse_event("message", json.dumps(response_msg))
        return mock_post_response

    mock_client.post.side_effect = _post_with_response

    with patch("opticcopilot.core.mcp_client.httpx.Client", return_value=mock_client):
        client = MCPSSEClient("http://localhost:8000", timeout=5)
        client.connect()

        tools = client.list_tools()
        assert tools == [{"name": "tool1"}]

        call_args = mock_client.post.call_args
        assert call_args is not None
        payload = call_args[1]["json"]
        assert payload["method"] == "tools/list"
        assert payload["jsonrpc"] == "2.0"

        client.close()


def test_client_call_tool() -> None:
    """Test call_tool sends the correct JSON-RPC request."""
    sse_lines = [
        "event: endpoint",
        "data: /messages/?session_id=abc123",
        "",
    ]
    mock_client = _MockHttpxClient(sse_lines)
    mock_post_response = MagicMock()
    mock_post_response.raise_for_status = MagicMock()

    def _post_with_response(*args: Any, **kwargs: Any) -> MagicMock:
        response_msg = {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {"output": "ok"},
        }
        client._handle_sse_event("message", json.dumps(response_msg))
        return mock_post_response

    mock_client.post.side_effect = _post_with_response

    with patch("opticcopilot.core.mcp_client.httpx.Client", return_value=mock_client):
        client = MCPSSEClient("http://localhost:8000", timeout=5)
        client.connect()

        result = client.call_tool("my_tool", {"arg": 1})
        assert result == {"output": "ok"}

        call_args = mock_client.post.call_args
        payload = call_args[1]["json"]
        assert payload["method"] == "tools/call"
        assert payload["params"]["name"] == "my_tool"
        assert payload["params"]["arguments"] == {"arg": 1}

        client.close()


def test_client_response_error() -> None:
    """Test that JSON-RPC errors in the response raise MCPResponseError."""
    sse_lines = [
        "event: endpoint",
        "data: /messages/?session_id=abc123",
        "",
    ]
    mock_client = _MockHttpxClient(sse_lines)
    mock_post_response = MagicMock()
    mock_post_response.raise_for_status = MagicMock()

    def _post_with_response(*args: Any, **kwargs: Any) -> MagicMock:
        response_msg = {
            "jsonrpc": "2.0",
            "id": 1,
            "error": {"code": -32601, "message": "Method not found"},
        }
        client._handle_sse_event("message", json.dumps(response_msg))
        return mock_post_response

    mock_client.post.side_effect = _post_with_response

    with patch("opticcopilot.core.mcp_client.httpx.Client", return_value=mock_client):
        client = MCPSSEClient("http://localhost:8000", timeout=5)
        client.connect()

        with pytest.raises(MCPResponseError):
            client.list_tools()

        client.close()


def test_client_retry_exhausted() -> None:
    """Test that all POST retries are exhausted before raising."""
    sse_lines = [
        "event: endpoint",
        "data: /messages/?session_id=abc123",
        "",
    ]
    mock_client = _MockHttpxClient(sse_lines)
    mock_client.post.side_effect = httpx.ConnectError("connection refused")

    with patch("opticcopilot.core.mcp_client.httpx.Client", return_value=mock_client):
        client = MCPSSEClient("http://localhost:8000", timeout=5)
        client.connect()

        with pytest.raises(MCPConnectionError):
            client.list_tools()

        assert mock_client.post.call_count == 3
        client.close()


def test_client_context_manager() -> None:
    """Test that the client works as a context manager."""
    sse_lines = [
        "event: endpoint",
        "data: /messages/?session_id=abc123",
        "",
    ]
    mock_client = _MockHttpxClient(sse_lines)
    mock_post_response = MagicMock()
    mock_post_response.raise_for_status = MagicMock()

    def _post_with_response(*args: Any, **kwargs: Any) -> MagicMock:
        response_msg = {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {"tools": []},
        }
        client._handle_sse_event("message", json.dumps(response_msg))
        return mock_post_response

    mock_client.post.side_effect = _post_with_response

    with patch("opticcopilot.core.mcp_client.httpx.Client", return_value=mock_client):
        with MCPSSEClient("http://localhost:8000", timeout=5) as client:
            assert client._connected
            tools = client.list_tools()
            assert tools == []

        assert not client._connected


def test_client_close_idempotent() -> None:
    """Test that close() can be called multiple times safely."""
    client = MCPSSEClient("http://localhost:8000")
    client.close()
    client.close()
    assert not client._connected


def test_client_timeout_on_request() -> None:
    """Test that a missing SSE response raises MCPTimeoutError."""
    sse_lines = [
        "event: endpoint",
        "data: /messages/?session_id=abc123",
        "",
    ]
    mock_client = _MockHttpxClient(sse_lines)
    mock_post_response = MagicMock()
    mock_post_response.raise_for_status = MagicMock()
    mock_client.post.return_value = mock_post_response

    with patch("opticcopilot.core.mcp_client.httpx.Client", return_value=mock_client):
        client = MCPSSEClient("http://localhost:8000", timeout=1)
        client.connect()

        with pytest.raises(MCPTimeoutError):
            client.list_tools()

        client.close()
