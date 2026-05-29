"""Standalone Windows Zemax Worker that acts as an MCP SSE server.

Connects to Zemax via ZemaxConnection singleton, registers all Zemax tools,
and processes tool calls via RequestQueue for single-worker safety.

Architecture:
    Docker (Linux)          MCP/SSE          Worker (Windows)
    +-------------+      +----------+      +-----------------+
    | MCP Client  |<---->| SSE Server|<---->| RequestQueue   |
    |             |      | /sse      |      | (max 1)          |
    |             |      | /messages |      |                  |
    +-------------+      +----------+      | ZemaxConnection  |
                                          | (singleton)      |
                                          +-----------------+
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import threading
import uuid
from collections.abc import Callable
from typing import Any

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from opticcopilot.core.request_queue import RequestQueue
from opticcopilot.tools.registry import ToolRegistry
from opticcopilot.tools.schemas import (
    AnalyzeLensInput,
    AnalyzeLensOutput,
    BuildMeritFunctionInput,
    BuildMeritFunctionOutput,
    CompareVersionsInput,
    CompareVersionsOutput,
    CreateLensSystemInput,
    CreateLensSystemOutput,
    EmptySchema,
    GenerateReportInput,
    GenerateReportOutput,
    OpenLensFileInput,
    OpenLensFileOutput,
    OptimizeLensInput,
    OptimizeLensOutput,
    SaveLensFileInput,
    SaveLensFileOutput,
    ScanParameterInput,
    ScanParameterOutput,
    ToolError,
    ToolResult,
)

# ZemaxConnection may not be available on non-Windows platforms.
try:
    from opticcopilot.zemax.connection import ZemaxConnection
except ImportError:
    ZemaxConnection = None  # type: ignore[misc,assignment]

from opticcopilot.tools.optic_tools import (
    analyze_lens,
    build_merit_function,
    compare_versions,
    create_lens_system,
    generate_report,
    open_lens_file,
    optimize_lens,
    save_lens_file,
    scan_parameter,
)

logger = logging.getLogger(__name__)


def _scan_stub(tool_name: str, **kwargs: Any) -> ToolResult:
    """Return a not-implemented result for stub scan tools."""
    return ToolResult.fail(
        ToolError(
            tool_name=tool_name,
            message=f"{tool_name} is not yet implemented.",
        )
    )


def scan_radius(**kwargs: Any) -> ToolResult:
    """Scan lens radius parameter."""
    try:
        from opticcopilot.tools.schemas import ScanRadiusInput
        from opticcopilot.zemax.scan import scan_radius as _impl

        inp = ScanRadiusInput(**kwargs)
        return _impl(None, inp.surface_idx, inp.range, inp.steps)
    except Exception:
        from opticcopilot.tools.schemas import StructuredError
        return ToolResult.fail(StructuredError(code="zemax_not_available"))


def scan_thickness(**kwargs: Any) -> ToolResult:
    """Scan lens thickness parameter."""
    try:
        from opticcopilot.tools.schemas import ScanThicknessInput
        from opticcopilot.zemax.scan import scan_thickness as _impl

        inp = ScanThicknessInput(**kwargs)
        return _impl(None, inp.surface_idx, inp.range, inp.steps)
    except Exception:
        from opticcopilot.tools.schemas import StructuredError
        return ToolResult.fail(StructuredError(code="zemax_not_available"))


def scan_glass(**kwargs: Any) -> ToolResult:
    """Scan lens glass parameter."""
    try:
        from opticcopilot.tools.schemas import ScanGlassInput
        from opticcopilot.zemax.scan import scan_glass as _impl

        inp = ScanGlassInput(**kwargs)
        return _impl(None, inp.surface_idx, inp.glass_list)
    except Exception:
        from opticcopilot.tools.schemas import StructuredError
        return ToolResult.fail(StructuredError(code="zemax_not_available"))


def scan_stop(**kwargs: Any) -> ToolResult:
    """Scan lens stop parameter."""
    try:
        from opticcopilot.tools.schemas import ScanStopInput
        from opticcopilot.zemax.scan import scan_stop as _impl

        inp = ScanStopInput(**kwargs)
        return _impl(None, inp.range, inp.steps)
    except Exception:
        from opticcopilot.tools.schemas import StructuredError
        return ToolResult.fail(StructuredError(code="zemax_not_available"))


def scan_asphere(**kwargs: Any) -> ToolResult:
    """Scan lens asphere parameter."""
    try:
        from opticcopilot.tools.schemas import ScanAsphereInput
        from opticcopilot.zemax.scan import scan_asphere as _impl

        inp = ScanAsphereInput(**kwargs)
        return _impl(None, inp.surface_idx, inp.coefficient_idx, inp.range, inp.steps)
    except Exception:
        from opticcopilot.tools.schemas import StructuredError
        return ToolResult.fail(StructuredError(code="zemax_not_available"))


_ZEMAX_TOOLS: list[tuple[str, Callable[..., Any], type, type]] = [
    (
        "create_lens_system",
        create_lens_system,
        CreateLensSystemInput,
        CreateLensSystemOutput,
    ),
    (
        "open_lens_file",
        open_lens_file,
        OpenLensFileInput,
        OpenLensFileOutput,
    ),
    (
        "save_lens_file",
        save_lens_file,
        SaveLensFileInput,
        SaveLensFileOutput,
    ),
    (
        "analyze_lens",
        analyze_lens,
        AnalyzeLensInput,
        AnalyzeLensOutput,
    ),
    (
        "optimize_lens",
        optimize_lens,
        OptimizeLensInput,
        OptimizeLensOutput,
    ),
    (
        "build_merit_function",
        build_merit_function,
        BuildMeritFunctionInput,
        BuildMeritFunctionOutput,
    ),
    (
        "scan_parameter",
        scan_parameter,
        ScanParameterInput,
        ScanParameterOutput,
    ),
    (
        "compare_versions",
        compare_versions,
        CompareVersionsInput,
        CompareVersionsOutput,
    ),
    (
        "generate_report",
        generate_report,
        GenerateReportInput,
        GenerateReportOutput,
    ),
    ("scan_radius", scan_radius, EmptySchema, EmptySchema),
    ("scan_thickness", scan_thickness, EmptySchema, EmptySchema),
    ("scan_glass", scan_glass, EmptySchema, EmptySchema),
    ("scan_stop", scan_stop, EmptySchema, EmptySchema),
    ("scan_asphere", scan_asphere, EmptySchema, EmptySchema),
]


class ZemaxWorker:
    """Standalone Zemax Worker exposing Zemax tools over MCP SSE transport.

    Args:
        host: Interface to bind the SSE server.
        port: TCP port to listen on.
        zemax_mode: Connection mode passed to ``ZemaxConnection.connect()``.
    """

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = 8001,
        zemax_mode: str = "standalone",
    ) -> None:
        self.host = host
        self.port = port
        self.zemax_mode = zemax_mode
        self._registry = ToolRegistry()
        self._queue = RequestQueue(max_concurrent=1)
        self._tool_map: dict[str, Callable[..., Any]] = {}
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None
        self._zemax_connected = False

    def start(self) -> None:
        """Connect to Zemax, register tools, and start the SSE server."""
        self._connect_zemax()
        self._register_tools()

        app = self._create_app()
        config = uvicorn.Config(
            app,
            host=self.host,
            port=self.port,
            log_level="info",
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self._thread.start()
        logger.info(
            "ZemaxWorker SSE server started on http://%s:%d",
            self.host,
            self.port,
        )

    def stop(self) -> None:
        """Gracefully shut down the worker."""
        logger.info("Stopping ZemaxWorker")
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=5)
        self._queue.shutdown(wait=False)
        self._disconnect_zemax()
        logger.info("ZemaxWorker stopped")

    def _connect_zemax(self) -> None:
        """Attempt to connect to Zemax OpticStudio."""
        if ZemaxConnection is None:
            logger.warning("ZemaxConnection not available (non-Windows platform)")
            self._zemax_connected = False
            return

        try:
            conn = ZemaxConnection()
            conn.connect(mode=self.zemax_mode)
            self._zemax_connected = conn.is_connected
            logger.info("Connected to Zemax OpticStudio (mode=%s)", self.zemax_mode)
        except Exception as exc:
            logger.error("Failed to connect to Zemax: %s", exc)
            self._zemax_connected = False

    def _disconnect_zemax(self) -> None:
        """Disconnect from Zemax OpticStudio if connected."""
        if ZemaxConnection is None:
            return
        try:
            conn = ZemaxConnection()
            conn.disconnect()
        except Exception:
            pass

    def _register_tools(self) -> None:
        """Register all Zemax tools with the MCP server registry."""
        for name, func, schema_in, schema_out in _ZEMAX_TOOLS:
            self._registry.register(name, func, schema_in, schema_out)
            self._tool_map[name] = func
        logger.info("Registered %d Zemax tools", len(_ZEMAX_TOOLS))

    def _create_app(self) -> Starlette:
        """Build a Starlette application that exposes MCP over SSE."""
        sessions: dict[str, asyncio.Queue] = {}

        async def sse_endpoint(request: Request) -> StreamingResponse:
            session_id = str(uuid.uuid4())
            queue: asyncio.Queue = asyncio.Queue()
            sessions[session_id] = queue

            async def event_generator() -> Any:
                yield f"event: endpoint\ndata: /messages/?session_id={session_id}\n\n"
                while True:
                    msg = await queue.get()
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
                    "zemax_connected": self._zemax_connected,
                }
            )

        routes = [
            Route("/sse", endpoint=sse_endpoint, methods=["GET"]),
            Route("/messages", endpoint=messages_endpoint, methods=["POST"]),
            Route("/health", endpoint=health_endpoint, methods=["GET"]),
        ]

        return Starlette(routes=routes)

    def _handle_jsonrpc(self, request: dict) -> dict:
        """Process a single JSON-RPC request."""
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

    def _list_tools(self) -> list[dict]:
        """Return descriptors for every registered Zemax tool."""
        tools: list[dict] = []
        for tool_name in self._registry.list_tools():
            info = self._registry.get_tool(tool_name)
            schema = info["schema_in"]
            tools.append(
                {
                    "name": tool_name,
                    "description": getattr(schema, "__doc__", "") or "",
                    "inputSchema": schema.model_json_schema()
                    if hasattr(schema, "model_json_schema")
                    else {},
                }
            )
        return tools

    def _process_tool_call(self, name: str, arguments: dict) -> dict:
        """Enqueue a tool call via RequestQueue and return a serialized ToolResult.

        Args:
            name: Tool identifier.
            arguments: Validated input arguments.

        Returns:
            Serialized ToolResult dictionary.
        """
        if name not in self._tool_map:
            return ToolResult.fail(
                ToolError(
                    tool_name=name,
                    message=f"Tool '{name}' not found in worker registry",
                )
            ).model_dump()

        func = self._tool_map[name]

        def _call() -> Any:
            return func(**arguments)

        request_id = self._queue.enqueue(_call)
        try:
            result = self._queue.get_result(request_id)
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


def main() -> None:
    """Entry point for the Zemax Worker."""
    parser = argparse.ArgumentParser(description="Zemax Worker MCP SSE Server")
    parser.add_argument(
        "--host",
        default="0.0.0.0",
        help="Host interface to bind (default: 0.0.0.0)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8001,
        help="Port to listen on (default: 8001)",
    )
    parser.add_argument(
        "--zemax-mode",
        default="standalone",
        help="Zemax connection mode (default: standalone)",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    worker = ZemaxWorker(
        host=args.host,
        port=args.port,
        zemax_mode=args.zemax_mode,
    )
    worker.start()

    try:
        stop_event = threading.Event()
        stop_event.wait()
    except KeyboardInterrupt:
        logger.info("Keyboard interrupt received")
    finally:
        worker.stop()


if __name__ == "__main__":
    main()
