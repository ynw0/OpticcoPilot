"""MCP SSE client for connecting to remote MCP servers."""

from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class MCPConnectionError(Exception):
    """Raised when the SSE connection cannot be established or is lost."""

    pass


class MCPTimeoutError(Exception):
    """Raised when a JSON-RPC request times out."""

    pass


class MCPResponseError(Exception):
    """Raised when the JSON-RPC response contains an error."""

    pass


class MCPSSEClient:
    """Client for MCP SSE transport.

    Connects to a remote MCP server via Server-Sent Events, sends JSON-RPC
    requests over HTTP POST, and receives responses through the SSE stream.
    """

    def __init__(self, base_url: str, timeout: int = 30) -> None:
        """Initialize the client.

        Args:
            base_url: Base URL of the MCP server (e.g. ``http://localhost:8000``).
            timeout: Request and connection timeout in seconds.
        """
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._client = httpx.Client(timeout=timeout)
        self._endpoint: str | None = None
        self._sse_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._next_id = 0
        self._pending: dict[int, threading.Event] = {}
        self._responses: dict[int, dict] = {}
        self._connected = False

    def connect(self) -> None:
        """Establish the SSE connection and retrieve the message endpoint.

        Spins up a background thread that listens to the ``/sse`` endpoint.
        The server sends an ``endpoint`` event containing the unique POST URL
        for this session.  Raises :class:`MCPConnectionError` if the endpoint
        is not received within ``timeout`` seconds.
        """
        if self._connected:
            return

        self._stop_event.clear()
        self._sse_thread = threading.Thread(target=self._listen_sse, daemon=True)
        self._sse_thread.start()

        deadline = time.time() + self.timeout
        while self._endpoint is None and time.time() < deadline:
            time.sleep(0.05)

        if self._endpoint is None:
            self.close()
            raise MCPConnectionError(
                "Failed to receive SSE endpoint event within timeout"
            )

        self._connected = True
        logger.debug("MCP SSE connected, endpoint: %s", self._endpoint)

    def _listen_sse(self) -> None:
        """Background thread: read the SSE stream and dispatch events."""
        try:
            with self._client.stream(
                "GET",
                f"{self.base_url}/sse",
                headers={"Accept": "text/event-stream"},
                timeout=self.timeout,
            ) as response:
                response.raise_for_status()
                self._parse_sse_stream(response)
        except Exception as exc:  # noqa: BLE001
            logger.debug("SSE listener exited: %s", exc)

    def _parse_sse_stream(self, response: httpx.Response) -> None:
        """Parse lines from an SSE response and route events."""
        event_name: str | None = None
        data_lines: list[str] = []

        for raw_line in response.iter_lines():
            if self._stop_event.is_set():
                break

            line = (
                raw_line.decode("utf-8")
                if isinstance(raw_line, bytes)
                else raw_line
            )

            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
            elif line == "" and event_name and data_lines:
                payload = "\n".join(data_lines)
                self._handle_sse_event(event_name, payload)
                event_name = None
                data_lines = []

    def _handle_sse_event(self, event: str, data: str) -> None:
        """Process a single SSE event."""
        if event == "endpoint":
            self._endpoint = data
            logger.debug("Received endpoint: %s", data)
        elif event == "message":
            try:
                msg = json.loads(data)
            except json.JSONDecodeError as exc:
                logger.warning("Invalid JSON in SSE message: %s", exc)
                return

            req_id = msg.get("id")
            if req_id is None:
                return

            with self._lock:
                self._responses[req_id] = msg
                evt = self._pending.pop(req_id, None)
            if evt is not None:
                evt.set()

    def _send_jsonrpc(self, method: str, params: dict) -> dict:
        """Send a JSON-RPC request and block until the response arrives via SSE.

        Retries the POST up to three times with exponential backoff.
        """
        if not self._connected or self._endpoint is None:
            raise MCPConnectionError("Client is not connected")

        with self._lock:
            self._next_id += 1
            req_id = self._next_id

        request = {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": method,
            "params": params,
        }

        evt = threading.Event()
        with self._lock:
            self._pending[req_id] = evt

        endpoint_url = self._endpoint
        if not endpoint_url.startswith("http"):
            endpoint_url = self.base_url + endpoint_url

        last_error: Exception | None = None
        for attempt in range(3):
            try:
                response = self._client.post(endpoint_url, json=request)
                response.raise_for_status()
                break
            except (httpx.NetworkError, httpx.TimeoutException) as exc:
                last_error = exc
                logger.debug("POST attempt %d failed: %s", attempt + 1, exc)
                if attempt < 2:
                    time.sleep(2 ** attempt)
        else:
            with self._lock:
                self._pending.pop(req_id, None)
            raise MCPConnectionError(
                f"Failed to send request after 3 attempts: {last_error}"
            )

        if not evt.wait(timeout=self.timeout):
            with self._lock:
                self._pending.pop(req_id, None)
            raise MCPTimeoutError(f"Request {req_id} timed out after {self.timeout}s")

        with self._lock:
            response_data = self._responses.pop(req_id, {})

        if "error" in response_data:
            raise MCPResponseError(response_data["error"])

        return response_data

    def list_tools(self) -> list[dict]:
        """Send a ``tools/list`` JSON-RPC request.

        Returns:
            List of tool descriptor dictionaries.
        """
        response = self._send_jsonrpc("tools/list", {})
        return response.get("result", {}).get("tools", [])

    def call_tool(self, name: str, arguments: dict) -> dict:
        """Send a ``tools/call`` JSON-RPC request.

        Args:
            name: Name of the tool to invoke.
            arguments: Keyword arguments for the tool.

        Returns:
            Tool result dictionary.
        """
        response = self._send_jsonrpc(
            "tools/call", {"name": name, "arguments": arguments}
        )
        return response.get("result", {})

    def close(self) -> None:
        """Close the SSE connection and release resources."""
        self._stop_event.set()
        if self._sse_thread is not None and self._sse_thread.is_alive():
            self._sse_thread.join(timeout=2)
        self._client.close()
        self._connected = False
        self._endpoint = None
        logger.debug("MCP SSE client closed")

    def __enter__(self) -> MCPSSEClient:
        self.connect()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: Any,
    ) -> None:
        self.close()
