import asyncio
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("mcp")
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def test_stdio():
    async def check():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "opticcopilot.mcp_server"]
        )
        async with (
            stdio_client(params) as (read, write),
            ClientSession(read, write) as client,
        ):
            await client.initialize()
            names = {t.name for t in (await client.list_tools()).tools}
            assert {
                "optimize",
                "analyze",
                "search",
                "compare",
                "ghosts",
                "illuminate",
            } <= names
            file = Path(__file__).resolve().parents[1] / "examples" / "singlet.json"
            r = await client.call_tool(
                "compare", {"lens": json.loads(file.read_text()), "args": {}}
            )
            assert not r.isError
            assert r.structuredContent["checks"][0]["spread_mm"] < 1e-8

    asyncio.run(check())
