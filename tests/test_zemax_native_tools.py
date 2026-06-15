from __future__ import annotations

from opticcopilot.tools.registry import ToolRegistry, register_all
from opticcopilot.tools.zemax_native import (
    NATIVE_WRITE_TOOLS,
    ZEMAX_NATIVE_TOOL_NAMES,
)


def test_native_tool_surface_is_stable_without_external_plugin_dir() -> None:
    assert len(ZEMAX_NATIVE_TOOL_NAMES) == 152
    assert tuple(sorted(ZEMAX_NATIVE_TOOL_NAMES)) == ZEMAX_NATIVE_TOOL_NAMES
    assert len(set(ZEMAX_NATIVE_TOOL_NAMES)) == len(ZEMAX_NATIVE_TOOL_NAMES)
    assert "zemax_connect" in ZEMAX_NATIVE_TOOL_NAMES
    assert "zemax_get_system" in ZEMAX_NATIVE_TOOL_NAMES
    assert "zemax_fft_mtf" in ZEMAX_NATIVE_TOOL_NAMES
    assert "zemax_optimize" in ZEMAX_NATIVE_TOOL_NAMES


def test_registry_exposes_all_native_zemax_tools() -> None:
    registry = ToolRegistry()
    register_all(registry)

    names = set(registry.list_tools())
    assert set(ZEMAX_NATIVE_TOOL_NAMES).issubset(names)
    assert len([name for name in names if name.startswith("zemax_")]) == 152


def test_write_tools_gated_read_tools_not() -> None:
    """LangGraph 引擎的写门禁集合覆盖全部 native 写工具，只读工具不在其中。"""
    from opticcopilot.app.zemax_runtime import WRITE_TOOLS

    assert "zemax_connect" not in WRITE_TOOLS
    assert "zemax_get_system" not in WRITE_TOOLS
    assert "zemax_save_file" in WRITE_TOOLS
    assert "zemax_optimize" in WRITE_TOOLS
    assert set(NATIVE_WRITE_TOOLS).issubset(WRITE_TOOLS)
