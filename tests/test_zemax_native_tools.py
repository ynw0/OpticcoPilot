from __future__ import annotations

import asyncio
import re
from pathlib import Path

from opticcopilot.app.mcp_bridge import build_mcp_server, split_tool_names
from opticcopilot.tools.registry import ToolRegistry, register_all
from opticcopilot.tools.zemax_native import (
    NATIVE_WRITE_TOOLS,
    ZEMAX_NATIVE_TOOL_NAMES,
)


def _opticplugin_reference_tools() -> set[str]:
    repo_root = Path(__file__).resolve().parents[1]
    tool_list = repo_root / "OpticPlugin" / "references" / "tool-list.md"
    text = tool_list.read_text(encoding="utf-8")
    return set(re.findall(r"`(zemax_[^`]+)`", text))


def test_native_tool_surface_matches_opticplugin_reference() -> None:
    assert set(ZEMAX_NATIVE_TOOL_NAMES) == _opticplugin_reference_tools()
    assert len(ZEMAX_NATIVE_TOOL_NAMES) == 152


def test_registry_exposes_all_native_zemax_tools() -> None:
    registry = ToolRegistry()
    register_all(registry)

    names = set(registry.list_tools())
    assert set(ZEMAX_NATIVE_TOOL_NAMES).issubset(names)
    assert len([name for name in names if name.startswith("zemax_")]) == 152


def test_mcp_split_gates_native_write_tools_only() -> None:
    def ask_user(_args: dict[str, object]) -> asyncio.Future[str]:
        return asyncio.ensure_future(asyncio.sleep(0, result=""))

    _server, qualified = build_mcp_server(ask_user)
    read_only, writes = split_tool_names(qualified)

    assert "mcp__optic__zemax_connect" in read_only
    assert "mcp__optic__zemax_status" in read_only
    assert "mcp__optic__zemax_save_file" in writes
    assert "mcp__optic__zemax_optimize" in writes
    assert all(f"mcp__optic__{name}" in writes for name in NATIVE_WRITE_TOOLS)
