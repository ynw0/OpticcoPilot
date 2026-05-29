"""End-to-end smoke test for Docker Worker integration.

Runs the full pipeline without real Zemax, Docker, or LLM APIs:
  1. Start a mock Worker SSE server in a background thread.
  2. Connect via WorkerConnectionManager.
  3. Verify health check, local tool routing, remote tool routing,
     SSE streaming, and RequestQueue FIFO ordering.

Usage:
    python tests/manual/test_e2e_docker_worker.py

Exit codes:
    0 – all checks passed
    1 – one or more checks failed
"""

from __future__ import annotations

import asyncio
import atexit
import json
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_SRC = _PROJECT_ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import uvicorn  # noqa: E402
from starlette.applications import Starlette  # noqa: E402
from starlette.requests import Request  # noqa: E402
from starlette.responses import JSONResponse, StreamingResponse  # noqa: E402
from starlette.routing import Route  # noqa: E402

from opticcopilot.config.settings import WorkerSettings  # noqa: E402
from opticcopilot.core.request_queue import RequestQueue  # noqa: E402
from opticcopilot.core.worker_client import WorkerConnectionManager  # noqa: E402
from opticcopilot.tools.schemas import (  # noqa: E402
    SearchOpticalKnowledgeInput,
    SearchOpticalKnowledgeOutput,
    ToolError,
    ToolResult,
)
from opticcopilot.tools.tool_router import ToolRouter  # noqa: E402

MOCK_WORKER_HOST = "127.0.0.1"
MOCK_WORKER_PORT = 8002
TIMEOUT = 30


def _now() -> float:
    return time.monotonic()


def _log(msg: str) -> None:
    print(f"[{_now():.3f}] {msg}", flush=True)


class MockWorker:
    def __init__(self, host: str = MOCK_WORKER_HOST, port: int = MOCK_WORKER_PORT) -> None:
        self.host = host
        self.port = port
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None
        self._request_queue = RequestQueue(max_concurrent=1)
        self._call_order: list[str] = []
        self._lock = threading.Lock()

        self._tool_map: dict[str, Any] = {
            "analyze_lens": self._mock_analyze_lens,
            "create_lens_system": self._mock_create_lens_system,
            "open_lens_file": self._mock_open_lens_file,
            "save_lens_file": self._mock_save_lens_file,
            "optimize_lens": self._mock_optimize_lens,
            "build_merit_function": self._mock_build_merit_function,
            "scan_parameter": self._mock_scan_parameter,
            "compare_versions": self._mock_compare_versions,
            "generate_report": self._mock_generate_report,
            "scan_radius": self._mock_scan_stub,
            "scan_thickness": self._mock_scan_stub,
            "scan_glass": self._mock_scan_stub,
            "scan_stop": self._mock_scan_stub,
            "scan_asphere": self._mock_scan_stub,
        }

    def _mock_analyze_lens(self, **kwargs: Any) -> ToolResult:
        return ToolResult.ok(data={"analysis": "mock_mtf", "value": 0.95})

    def _mock_create_lens_system(self, **kwargs: Any) -> ToolResult:
        return ToolResult.ok(data={"system_name": "MockSystem", "surface_count": 3})

    def _mock_open_lens_file(self, **kwargs: Any) -> ToolResult:
        return ToolResult.ok(data={"file_path": "/mock/path.zmx", "surface_count": 5})

    def _mock_save_lens_file(self, **kwargs: Any) -> ToolResult:
        return ToolResult.ok(data={"file_path": "/mock/saved.zmx", "saved": True})

    def _mock_optimize_lens(self, **kwargs: Any) -> ToolResult:
        return ToolResult.ok(data={"cycles_completed": 10, "final_merit": 0.42})

    def _mock_build_merit_function(self, **kwargs: Any) -> ToolResult:
        return ToolResult.ok(data={"operand_count": 4, "merit_type": "RMS"})

    def _mock_scan_parameter(self, **kwargs: Any) -> ToolResult:
        return ToolResult.ok(data={"parameter_name": "radius", "optimal_value": 12.5})

    def _mock_compare_versions(self, **kwargs: Any) -> ToolResult:
        return ToolResult.ok(data={"difference_count": 2, "summary": "Minor differences"})

    def _mock_generate_report(self, **kwargs: Any) -> ToolResult:
        return ToolResult.ok(data={"report_type": "PDF", "page_count": 3})

    def _mock_scan_stub(self, **kwargs: Any) -> ToolResult:
        return ToolResult.fail(
            ToolError(tool_name="scan_stub", message="Scan stub not yet implemented.")
        )

    def start(self) -> None:
        app = self._create_app()
        config = uvicorn.Config(
            app,
            host=self.host,
            port=self.port,
            log_level="warning",
            access_log=False,
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self._thread.start()

        deadline = _now() + 10.0
        while _now() < deadline:
            try:
                import socket

                with socket.create_connection((self.host, self.port), timeout=1):
                    break
            except OSError:
                time.sleep(0.05)
        else:
            raise RuntimeError("MockWorker failed to start within 10 seconds")

    def stop(self) -> None:
        _log("Stopping mock Worker …")
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=5)
        self._request_queue.shutdown(wait=False)
        _log("Mock Worker stopped.")

    def _create_app(self) -> Starlette:
        sessions: dict[str, asyncio.Queue] = {}

        async def sse_endpoint(request: Request) -> StreamingResponse:
            session_id = str(uuid.uuid4())
            queue: asyncio.Queue = asyncio.Queue()
            sessions[session_id] = queue

            async def event_generator() -> Any:
                yield f"event: endpoint\ndata: /messages?session_id={session_id}\n\n"
                while True:
                    msg = await queue.get()
                    if msg is None:
                        break
                    yield f"event: message\ndata: {json.dumps(msg)}\n\n"

            return StreamingResponse(
                event_generator(),
                media_type="text/event-stream",
            )

        async def messages_endpoint(request: Request) -> JSONResponse:
            session_id = request.query_params.get("session_id")
            if not session_id or session_id not in sessions:
                return JSONResponse(
                    {"error": "Session not found"},
                    status_code=404,
                )

            try:
                body = await request.json()
            except json.JSONDecodeError:
                return JSONResponse(
                    {"error": "Invalid JSON"},
                    status_code=400,
                )

            response = self._handle_jsonrpc(body)
            await sessions[session_id].put(response)
            return JSONResponse({"status": "ok"})

        async def health_endpoint(request: Request) -> JSONResponse:
            return JSONResponse(
                {
                    "status": "ok",
                    "zemax_connected": True,
                }
            )

        routes = [
            Route("/sse", endpoint=sse_endpoint, methods=["GET"]),
            Route("/messages", endpoint=messages_endpoint, methods=["POST"]),
            Route("/health", endpoint=health_endpoint, methods=["GET"]),
        ]
        return Starlette(routes=routes)

    def _handle_jsonrpc(self, request: dict) -> dict:
        req_id = request.get("id")
        method = request.get("method")
        params = request.get("params", {})

        result: Any = None
        error: dict | None = None

        try:
            if method == "tools/list":
                result = self._list_tools()
            elif method == "tools/call":
                result = self._process_tool_call(
                    params.get("name", ""), params.get("arguments", {})
                )
            else:
                error = {
                    "code": -32601,
                    "message": f"Method not found: {method}",
                }
        except Exception as exc:
            error = {"code": -32603, "message": str(exc)}

        response: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id}
        if error is not None:
            response["error"] = error
        else:
            response["result"] = result
        return response

    def _list_tools(self) -> dict:
        tools: list[dict] = []
        for name in sorted(self._tool_map.keys()):
            tools.append(
                {
                    "name": name,
                    "description": f"Mock {name}",
                    "inputSchema": {},
                }
            )
        return {"tools": tools}

    def _process_tool_call(self, name: str, arguments: dict) -> dict:
        if name not in self._tool_map:
            return ToolResult.fail(
                ToolError(
                    tool_name=name,
                    message=f"Tool '{name}' not found in worker registry",
                )
            ).model_dump()

        func = self._tool_map[name]

        def _call() -> Any:
            with self._lock:
                self._call_order.append(name)
            return func(**arguments)

        request_id = self._request_queue.enqueue(_call)
        try:
            result = self._request_queue.get_result(request_id)
        except Exception as exc:
            return ToolResult.fail(
                ToolError(
                    tool_name=name,
                    message=str(exc),
                    details={"error_type": type(exc).__name__},
                )
            ).model_dump()

        if isinstance(result, ToolResult):
            return result.model_dump()
        if isinstance(result, dict):
            return ToolResult.ok(data=result).model_dump()
        return ToolResult.ok(data={"output": result}).model_dump()


def main() -> int:
    overall_start = _now()
    checks: list[tuple[str, bool, float]] = []
    failed = False

    worker: MockWorker | None = None
    manager: WorkerConnectionManager | None = None

    def _record(name: str, ok: bool, elapsed: float) -> None:
        nonlocal failed
        checks.append((name, ok, elapsed))
        status = "PASS" if ok else "FAIL"
        _log(f"  → {status} ({elapsed:.3f}s)")
        if not ok:
            failed = True

    try:
        _log("=" * 60)
        _log("STEP 1: Start mock Worker SSE server")
        step_start = _now()
        worker = MockWorker(host=MOCK_WORKER_HOST, port=MOCK_WORKER_PORT)
        worker.start()
        atexit.register(worker.stop)
        _record("Mock Worker started", True, _now() - step_start)

        _log("STEP 2: Configure WorkerConnectionManager")
        step_start = _now()
        settings = WorkerSettings(
            host=MOCK_WORKER_HOST,
            port=MOCK_WORKER_PORT,
            timeout=TIMEOUT,
            retry_count=2,
            enabled=True,
        )
        manager = WorkerConnectionManager(settings=settings)
        _record("WorkerConnectionManager configured", True, _now() - step_start)

        _log("STEP 3: Connect and verify health check")
        step_start = _now()
        connected = manager.connect()
        health = manager.health_check()
        ok = connected and health.get("status") == "ok" and health.get("connected") is True
        _record(
            f"Health check: {health}",
            ok,
            _now() - step_start,
        )

        _log("STEP 4: Get ToolRouter")
        step_start = _now()
        router = manager.get_tool_router()
        ok = isinstance(router, ToolRouter) and router.is_available()
        _record("ToolRouter obtained and available", ok, _now() - step_start)

        _log("STEP 5: Call local tool (search_optical_knowledge)")
        step_start = _now()

        registry = router._registry
        registry.register(
            "search_optical_knowledge",
            lambda query, n_results=5, category=None: ToolResult.ok(
                data={
                    "results": [{"title": "Mock Result", "source": "local"}],
                    "count": 1,
                    "time_ms": 42.0,
                    "success": True,
                }
            ),
            SearchOpticalKnowledgeInput,
            SearchOpticalKnowledgeOutput,
        )

        local_result = router.call("search_optical_knowledge", query="test lens")
        ok = (
            local_result.success is True
            and local_result.data is not None
            and local_result.data.get("count") == 1
        )
        _record(
            f"Local tool result: {local_result.data}",
            ok,
            _now() - step_start,
        )

        _log("STEP 6: Call remote tool (analyze_lens)")
        step_start = _now()
        remote_result = router.call("analyze_lens", analysis_type="mtf")
        ok = (
            remote_result.success is True
            and remote_result.data is not None
            and remote_result.data.get("analysis") == "mock_mtf"
        )
        _record(
            f"Remote tool result: {remote_result.data}",
            ok,
            _now() - step_start,
        )

        _log("STEP 7: Verify SSE streaming")
        step_start = _now()
        mcp_client = manager._client
        assert mcp_client is not None
        tools = mcp_client.list_tools()
        ok = len(tools) == len(ToolRouter.REMOTE_TOOLS)
        _record(
            f"SSE list_tools returned {len(tools)} tools",
            ok,
            _now() - step_start,
        )

        step_start = _now()
        raw = mcp_client.call_tool("create_lens_system", {"system_name": "SSETest"})
        ok = raw.get("success") is True and raw.get("data", {}).get("system_name") == "MockSystem"
        _record(
            f"SSE call_tool result: {raw.get('data')}",
            ok,
            _now() - step_start,
        )

        _log("STEP 8: Verify RequestQueue FIFO ordering")
        step_start = _now()

        with worker._lock:
            worker._call_order.clear()

        expected_order = ["optimize_lens", "build_merit_function", "scan_parameter"]
        for tool_name in expected_order:
            router.call(tool_name)

        with worker._lock:
            actual_order = list(worker._call_order)

        ok = actual_order == expected_order
        _record(
            f"FIFO order: expected={expected_order}, actual={actual_order}",
            ok,
            _now() - step_start,
        )

        _log("=" * 60)
        _log("SUMMARY")
        _log("=" * 60)
        for name, ok, elapsed in checks:
            status = "PASS" if ok else "FAIL"
            print(f"  [{status}] {name} ({elapsed:.3f}s)")
        total = _now() - overall_start
        print(f"\n  Total time: {total:.3f}s")
        print(f"  Overall: {'PASS' if not failed else 'FAIL'}")
        _log("=" * 60)

    except Exception as exc:
        _log(f"UNEXPECTED ERROR: {exc}")
        import traceback

        traceback.print_exc()
        failed = True

    finally:
        _log("Cleanup: closing connections …")
        if manager is not None:
            manager.close()
        if worker is not None:
            worker.stop()
            atexit.unregister(worker.stop)
        _log("Cleanup complete.")

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
