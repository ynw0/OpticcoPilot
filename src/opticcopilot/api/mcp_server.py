"""MCP stdio server for OpticCopilot.

Exposes optical engineering tools via Model Context Protocol.
Uses official mcp Python SDK with stdio transport.
"""

from __future__ import annotations

import json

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


def run_server() -> None:
    """Entry point for the local stdio MCP server."""
    import argparse

    parser = argparse.ArgumentParser(description="OpticCopilot MCP Server")
    parser.parse_args()
    main()


if __name__ == "__main__":
    run_server()
