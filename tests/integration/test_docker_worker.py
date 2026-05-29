"""Docker integration tests for Docker build, compose, and Worker routing."""

from __future__ import annotations

import asyncio
import json
import socket
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from starlette.applications import Starlette
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from opticcopilot.config.settings import WorkerSettings
from opticcopilot.core.request_queue import RequestQueue
from opticcopilot.core.worker_client import WorkerConnectionManager
from opticcopilot.tools.schemas import ToolResult
from opticcopilot.tools.tool_router import ToolRouter


def _docker_available() -> bool:
    """Check if Docker command and daemon are available."""
    try:
        result = subprocess.run(
            ["docker", "info"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


docker_skip = pytest.mark.skipif(
    not _docker_available(),
    reason="Docker not available or daemon not running",
)

pytestmark = pytest.mark.docker


def _project_root() -> Path:
    """Return the project root directory."""
    return Path(__file__).resolve().parents[2]


def _get_free_port() -> int:
    """Get a free ephemeral port on localhost."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class MockWorkerServer:
    """A mock MCP SSE worker server for integration tests."""

    def __init__(self) -> None:
        self._sse_queues: dict[str, asyncio.Queue] = {}
        self._lock = threading.Lock()
        self._request_queue: RequestQueue | None = None
        self._call_order: list[str] = []
        self._max_concurrent_seen = 0
        self._current_running = 0
        self._loop: asyncio.AbstractEventLoop | None = None

    def create_app(self) -> Starlette:
        """Create the Starlette application."""
        app = Starlette(
            routes=[
                Route("/sse", endpoint=self.sse_endpoint, methods=["GET"]),
                Route("/messages", endpoint=self.messages_endpoint, methods=["POST"]),
                Route("/health", endpoint=self.health_endpoint, methods=["GET"]),
            ]
        )

        @app.on_event("startup")
        async def _startup() -> None:
            self._loop = asyncio.get_event_loop()

        return app

    async def sse_endpoint(self, request: Any) -> StreamingResponse:
        """SSE endpoint that streams the session endpoint and message events."""
        session_id = str(uuid.uuid4())
        q: asyncio.Queue = asyncio.Queue()
        with self._lock:
            self._sse_queues[session_id] = q

        async def event_generator() -> Any:
            yield f"event: endpoint\ndata: /messages?session_id={session_id}\n\n"
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=0.5)
                    yield msg
                except TimeoutError:
                    await asyncio.sleep(0.05)

        return StreamingResponse(
            event_generator(), media_type="text/event-stream"
        )

    async def messages_endpoint(self, request: Any) -> JSONResponse:
        """Receive JSON-RPC requests and queue responses back to SSE."""
        session_id = request.query_params.get("session_id")
        body = await request.json()
        req_id = body.get("id")
        method = body.get("method")
        params = body.get("params", {})

        if method == "tools/list":
            result = {
                "tools": [
                    {
                        "name": name,
                        "description": f"Mock {name}",
                        "inputSchema": {},
                    }
                    for name in sorted(ToolRouter.REMOTE_TOOLS)
                ]
            }
        elif method == "tools/call":
            name = params.get("name", "unknown")
            arguments = params.get("arguments", {})
            if self._request_queue is not None:
                asyncio.create_task(
                    self._handle_queued_tool_call(
                        session_id, req_id, name, arguments
                    )
                )
                return JSONResponse({"status": "ok"})
            result = {
                "success": True,
                "data": {"result": name, "args": arguments},
                "error": None,
            }
        else:
            result = {
                "error": {
                    "code": -32601,
                    "message": "Method not found",
                }
            }

        response = {"jsonrpc": "2.0", "id": req_id, "result": result}
        msg = (
            f"event: message\ndata: {json.dumps(response)}\n\n"
        )
        with self._lock:
            q = self._sse_queues.get(session_id)
        if q:
            await q.put(msg)

        return JSONResponse({"status": "ok"})

    async def _handle_queued_tool_call(
        self,
        session_id: str,
        req_id: Any,
        name: str,
        arguments: dict,
    ) -> None:
        """Handle a tool call via RequestQueue and send SSE response."""
        assert self._loop is not None
        assert self._request_queue is not None

        def _process() -> dict:
            with self._lock:
                self._current_running += 1
                self._max_concurrent_seen = max(
                    self._max_concurrent_seen, self._current_running
                )
                self._call_order.append(name)
            time.sleep(0.3)
            with self._lock:
                self._current_running -= 1
            return {
                "success": True,
                "data": {"result": name, "args": arguments},
                "error": None,
            }

        def _do_work() -> dict:
            rid = self._request_queue.enqueue(_process)
            return self._request_queue.get_result(rid, timeout=10)

        result = await self._loop.run_in_executor(None, _do_work)

        response = {"jsonrpc": "2.0", "id": req_id, "result": result}
        msg = f"event: message\ndata: {json.dumps(response)}\n\n"
        with self._lock:
            q = self._sse_queues.get(session_id)
        if q:
            await q.put(msg)

    async def health_endpoint(self, request: Any) -> JSONResponse:
        """Health check endpoint."""
        return JSONResponse({"status": "ok"})

    def enable_request_queue(self) -> None:
        """Enable RequestQueue processing for concurrent call tests."""
        self._request_queue = RequestQueue(
            max_concurrent=1, default_timeout=30.0
        )


@pytest.fixture
def mock_worker():
    """Start a mock MCP SSE worker server. Yields (host, port, server)."""
    server = MockWorkerServer()
    app = server.create_app()
    port = _get_free_port()
    config = uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="warning"
    )
    uvicorn_server = uvicorn.Server(config)
    thread = threading.Thread(target=uvicorn_server.run, daemon=True)
    thread.start()

    for _ in range(100):
        try:
            with socket.create_connection(
                ("127.0.0.1", port), timeout=0.1
            ):
                break
        except OSError:
            time.sleep(0.05)

    for _ in range(50):
        if server._loop is not None:
            break
        time.sleep(0.01)

    yield "127.0.0.1", port, server

    uvicorn_server.should_exit = True
    thread.join(timeout=2)


@pytest.fixture(scope="module")
def docker_compose_services():
    """Bring Docker compose services up for the module and tear them down after."""
    project_root = _project_root()
    up = subprocess.run(
        ["docker", "compose", "up", "-d"],
        cwd=project_root,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if up.returncode != 0:
        pytest.fail(f"docker compose up failed:\n{up.stderr}")

    yield project_root

    subprocess.run(
        ["docker", "compose", "down", "--volumes", "--remove-orphans"],
        cwd=project_root,
        capture_output=True,
        text=True,
        timeout=60,
    )


@docker_skip
def test_docker_image_builds() -> None:
    """Verify that the Docker image builds successfully."""
    project_root = _project_root()
    result = subprocess.run(
        ["docker", "compose", "build"],
        cwd=project_root,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, (
        f"docker compose build failed:\n{result.stderr}"
    )


@docker_skip
def test_compose_starts_services(docker_compose_services) -> None:
    """Verify that docker compose starts the service and container is running."""
    ps = subprocess.run(
        ["docker", "ps", "--filter", "name=opticcopilot", "--format", "{{.Names}}"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert ps.returncode == 0
    assert "opticcopilot" in ps.stdout, (
        f"Container not running. docker ps output:\n{ps.stdout}"
    )


@docker_skip
def test_worker_connection_mock(mock_worker) -> None:
    """Mock Worker SSE server using Starlette, verify WorkerConnectionManager can connect."""
    host, port, _ = mock_worker
    settings = WorkerSettings(
        host=host,
        port=port,
        timeout=10,
        retry_count=1,
        enabled=True,
    )
    manager = WorkerConnectionManager(settings=settings)
    connected = manager.connect()
    assert connected is True
    assert manager.is_connected is True

    health = manager.health_check()
    assert health["status"] == "ok"
    assert health["connected"] is True
    assert health["worker_host"] == host
    assert health["worker_port"] == port

    manager.close()
    assert manager.is_connected is False


@docker_skip
def test_tool_routing_end_to_end(mock_worker) -> None:
    """Mock Worker responds to tool calls, verify ToolRouter routes remote tools."""
    host, port, _ = mock_worker
    settings = WorkerSettings(
        host=host,
        port=port,
        timeout=10,
        retry_count=1,
        enabled=True,
    )
    manager = WorkerConnectionManager(settings=settings)
    manager.connect()

    router = manager.get_tool_router()
    assert router.is_available() is True

    result = router.call("analyze_lens", analysis_type="mtf")
    assert isinstance(result, ToolResult)
    assert result.success is True
    assert result.data["result"] == "analyze_lens"
    assert result.data["args"] == {"analysis_type": "mtf"}

    result2 = router.call("optimize_lens", iterations=5)
    assert isinstance(result2, ToolResult)
    assert result2.success is True
    assert result2.data["result"] == "optimize_lens"

    manager.close()


@docker_skip
def test_request_queue_concurrent_calls(mock_worker) -> None:
    """Send multiple concurrent tool calls, verify FIFO ordering and max 1 concurrent."""
    host, port, server = mock_worker
    server.enable_request_queue()

    settings = WorkerSettings(
        host=host,
        port=port,
        timeout=15,
        retry_count=1,
        enabled=True,
    )
    manager = WorkerConnectionManager(settings=settings)
    manager.connect()

    router = manager.get_tool_router()
    assert router.is_available() is True

    tool_names = [
        "analyze_lens",
        "optimize_lens",
        "scan_radius",
        "scan_thickness",
        "scan_glass",
    ]
    results: list[tuple[str, ToolResult]] = []
    errors: list[tuple[str, Exception]] = []

    def call_tool(name: str) -> None:
        try:
            result = router.call(name)
            results.append((name, result))
        except Exception as exc:
            errors.append((name, exc))

    threads = []
    start_time = time.monotonic()
    for name in tool_names:
        t = threading.Thread(target=call_tool, args=(name,))
        t.start()
        threads.append(t)
        time.sleep(0.05)

    for t in threads:
        t.join(timeout=20)

    elapsed = time.monotonic() - start_time
    manager.close()

    assert len(errors) == 0, f"Errors during concurrent calls: {errors}"
    assert len(results) == len(tool_names)

    call_order = server._call_order
    assert call_order == tool_names, (
        f"Expected FIFO order {tool_names}, got {call_order}"
    )

    assert server._max_concurrent_seen == 1, (
        f"Expected max 1 concurrent, got {server._max_concurrent_seen}"
    )

    assert elapsed >= 1.0, (
        f"Expected sequential execution (>1.0s), got {elapsed:.2f}s"
    )
