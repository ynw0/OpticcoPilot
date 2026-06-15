from __future__ import annotations

import asyncio

import pytest

from opticcopilot.app.mcp_bridge import build_mcp_server, split_tool_names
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


# ---------- 分析输出压缩（#1）与缺玻璃检测（#2） ----------

def test_compact_analysis_summarizes_ray_clouds() -> None:
    """原始光线坐标 → RMS/几何半径汇总；超长数值数组 → 统计量。"""
    from opticcopilot.tools.zemax_native import _compact_analysis

    payload = {
        "data": {
            "coordinates": {
                "field_1": {
                    "x": [0.0] * 500 + [1.0] * 500,  # 质心(0.5,0)，半径分布已知
                    "y": [0.0] * 1000,
                    "value": [1.0] * 1000,
                }
            },
            "frequencies": list(range(200)),  # 超长数值数组
        }
    }
    out = _compact_analysis(payload)
    field = out["data"]["coordinates"]["field_1"]
    assert field["ray_count"] == 1000
    assert "x" not in field and "y" not in field  # 原始坐标已剔除
    assert field["rms_radius"] == pytest.approx(0.5)  # sqrt(mean(0.5^2)) = 0.5
    assert field["geo_radius"] == pytest.approx(0.5)
    freq = out["data"]["frequencies"]
    assert freq["_omitted_count"] == 200 and freq["max"] == 199

    # 短数组原样保留（MTF 曲线等不该被折叠）
    assert _compact_analysis({"mtf": [0.9, 0.8, 0.7]}) == {"mtf": [0.9, 0.8, 0.7]}


def test_analysis_fallback_hint_present() -> None:
    from opticcopilot.tools.zemax_native import _ANALYSIS_FALLBACK_HINT

    assert "standard_spot" in _ANALYSIS_FALLBACK_HINT["New_RMSSpot"]
