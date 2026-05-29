"""MCP stdio server for OpticCopilot.

Exposes 8 optical engineering tools via Model Context Protocol.
Uses official mcp Python SDK with stdio transport.
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server import Server
from mcp.types import TextContent, Tool

from opticcopilot.tools.helpers import create_tool_router
from opticcopilot.tools.schemas import (
    AnalyzeLensInput,
    AnalyzeLensOutput,
    BuildMeritFunctionInput,
    BuildMeritFunctionOutput,
    CreateLensSystemInput,
    CreateLensSystemOutput,
    GenerateReportInput,
    GenerateReportOutput,
    OpenLensFileInput,
    OpenLensFileOutput,
    OptimizeLensInput,
    OptimizeLensOutput,
    SaveLensFileInput,
    SaveLensFileOutput,
    SearchOpticalKnowledgeInput,
    SearchOpticalKnowledgeOutput,
)

app = Server("opticcopilot")

_tool_router: ToolRouter | None = None


def _get_tool_router() -> ToolRouter:
    """Get or create the tool router."""
    global _tool_router
    if _tool_router is None:
        _tool_router = create_tool_router()
    return _tool_router


TOOLS = [
    {
        "name": "optic_create_system",
        "description": "Create a new optical lens system",
        "input_schema": CreateLensSystemInput.model_json_schema(),
        "output_schema": CreateLensSystemOutput.model_json_schema(),
    },
    {
        "name": "optic_open_file",
        "description": "Open an existing lens file (.zmx)",
        "input_schema": OpenLensFileInput.model_json_schema(),
        "output_schema": OpenLensFileOutput.model_json_schema(),
    },
    {
        "name": "optic_save_file",
        "description": "Save the current lens system to a file",
        "input_schema": SaveLensFileInput.model_json_schema(),
        "output_schema": SaveLensFileOutput.model_json_schema(),
    },
    {
        "name": "optic_analyze",
        "description": "Run optical analysis (MTF, spot, distortion, etc.)",
        "input_schema": AnalyzeLensInput.model_json_schema(),
        "output_schema": AnalyzeLensOutput.model_json_schema(),
    },
    {
        "name": "optic_optimize",
        "description": "Optimize the lens system",
        "input_schema": OptimizeLensInput.model_json_schema(),
        "output_schema": OptimizeLensOutput.model_json_schema(),
    },
    {
        "name": "optic_build_merit",
        "description": "Build a merit function for optimization",
        "input_schema": BuildMeritFunctionInput.model_json_schema(),
        "output_schema": BuildMeritFunctionOutput.model_json_schema(),
    },
    {
        "name": "optic_report",
        "description": "Generate an optical analysis report",
        "input_schema": GenerateReportInput.model_json_schema(),
        "output_schema": GenerateReportOutput.model_json_schema(),
    },
    {
        "name": "optic_search_knowledge",
        "description": "Search the optical engineering knowledge base",
        "input_schema": SearchOpticalKnowledgeInput.model_json_schema(),
        "output_schema": SearchOpticalKnowledgeOutput.model_json_schema(),
    },
]


@app.list_tools()
async def list_tools() -> list[Tool]:
    """List available MCP tools."""
    return [
        Tool(
            name=t["name"],
            description=t["description"],
            inputSchema=t["input_schema"],
        )
        for t in TOOLS
    ]


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    """Call an MCP tool by name."""
    tool_router = _get_tool_router()

    tool_map = {
        "optic_create_system": "create_lens_system",
        "optic_open_file": "open_lens_file",
        "optic_save_file": "save_lens_file",
        "optic_analyze": "analyze_lens",
        "optic_optimize": "optimize_lens",
        "optic_build_merit": "build_merit_function",
        "optic_report": "generate_report",
        "optic_search_knowledge": "search_optical_knowledge",
    }

    internal_name = tool_map.get(name)
    if not internal_name:
        return [TextContent(type="text", text=f"Unknown tool: {name}")]

    try:
        result = tool_router.execute(internal_name, **arguments)
        return [TextContent(type="text", text=json.dumps(result.model_dump(), indent=2))]
    except Exception as e:
        return [TextContent(type="text", text=f"Error: {e}")]


def main() -> None:
    """Run the MCP server with stdio transport."""
    import asyncio

    from mcp.server.stdio import stdio_server

    async def run() -> None:
        async with stdio_server() as (read_stream, write_stream):
            await app.run(
                read_stream,
                write_stream,
                app.create_initialization_options(),
            )

    asyncio.run(run())


def run_sse_server(host: str = "127.0.0.1", port: int = 8001) -> None:
    """Run the MCP server with SSE transport using Starlette/Uvicorn.

    Args:
        host: Interface to bind.
        port: TCP port to listen on.
    """
    import asyncio
    import uuid

    import uvicorn
    from starlette.applications import Starlette
    from starlette.requests import Request
    from starlette.responses import JSONResponse, StreamingResponse
    from starlette.routing import Route

    tool_router = _get_tool_router()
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

        req_id = body.get("id")
        method = body.get("method")
        params = body.get("params", {})

        result: Any = None
        error: dict | None = None

        try:
            if method == "tools/list":
                result = [
                    {
                        "name": t["name"],
                        "description": t["description"],
                        "inputSchema": t["input_schema"],
                    }
                    for t in TOOLS
                ]
            elif method == "tools/call":
                tool_name = params.get("name", "")
                arguments = params.get("arguments", {})
                tool_map = {
                    "optic_create_system": "create_lens_system",
                    "optic_open_file": "open_lens_file",
                    "optic_save_file": "save_lens_file",
                    "optic_analyze": "analyze_lens",
                    "optic_optimize": "optimize_lens",
                    "optic_build_merit": "build_merit_function",
                    "optic_report": "generate_report",
                    "optic_search_knowledge": "search_optical_knowledge",
                }
                internal_name = tool_map.get(tool_name)
                if internal_name:
                    result = tool_router.execute(internal_name, **arguments)
                else:
                    error = {"code": -32601, "message": f"Unknown tool: {tool_name}"}
            else:
                error = {"code": -32601, "message": f"Method not found: {method}"}
        except Exception as exc:
            error = {"code": -32603, "message": str(exc)}

        response: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id}
        if error is not None:
            response["error"] = error
        else:
            response["result"] = result

        await sessions[session_id].put(response)
        return JSONResponse({"status": "ok"})

    starlette_app = Starlette(routes=[
        Route("/sse", endpoint=sse_endpoint, methods=["GET"]),
        Route("/messages", endpoint=messages_endpoint, methods=["POST"]),
    ])

    uvicorn.run(starlette_app, host=host, port=port, log_level="info")


def run_server() -> None:
    """Entry point that selects transport based on settings or CLI args."""
    import argparse

    from opticcopilot.config.settings import get_settings

    parser = argparse.ArgumentParser(description="OpticCopilot MCP Server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse"],
        default=None,
        help="Transport protocol (overrides settings)",
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Host for SSE transport (overrides settings)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Port for SSE transport (overrides settings)",
    )
    args = parser.parse_args()

    settings = get_settings()
    transport = args.transport or settings.mcp.transport

    if transport == "stdio":
        main()
    elif transport == "sse":
        host = args.host or settings.web.host
        port = args.port or 8001
        run_sse_server(host=host, port=port)
    else:
        raise ValueError(f"Unknown transport: {transport}")


if __name__ == "__main__":
    run_server()
