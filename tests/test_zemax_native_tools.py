from __future__ import annotations

import pytest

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


# ---------- 分析输出压缩（#1）与缺玻璃检测（#2） ----------

def test_compact_drops_raw_coords_keeps_authoritative_summary() -> None:
    """原始光线坐标只删不重算（避免与 Zemax 权威 RMS 冲突/偏差）；权威汇总原样保留。"""
    from opticcopilot.tools.zemax_native import _compact_analysis

    payload = {
        "data": {
            "rms_radius": {"field_1": 4.662, "field_2": 6.491},  # Zemax 权威值(µm)
            "geo_radius": {"field_1": 9.96},
            "coordinates": {
                "field_1": {
                    "x": [0.0] * 500 + [1.0] * 500,
                    "y": [0.0] * 1000,
                    "value": [1.0] * 1000,
                }
            },
        }
    }
    out = _compact_analysis(payload)
    field = out["data"]["coordinates"]["field_1"]
    assert field["ray_count"] == 1000
    assert "x" not in field and "y" not in field  # 原始坐标已剔除
    assert "rms_radius" not in field and "geo_radius" not in field  # 不重算，避免冲突
    assert field["centroid"] == pytest.approx([0.5, 0.0])  # 质心是精确均值，保留
    # Zemax 权威汇总完整保留、数值不变
    assert out["data"]["rms_radius"] == {"field_1": 4.662, "field_2": 6.491}
    assert out["data"]["geo_radius"] == {"field_1": 9.96}


def test_compact_downsamples_curves_preserving_shape() -> None:
    """长数值曲线降采样保形，而非压成 min/max/mean（像差曲线形状有诊断意义）。"""
    from opticcopilot.tools.zemax_native import _MAX_ARRAY, _compact_analysis

    curve = [float(i) for i in range(500)]
    out = _compact_analysis({"ray_fan": curve})["ray_fan"]
    assert out["_downsampled_from"] == 500
    assert len(out["samples"]) == _MAX_ARRAY
    assert out["samples"][0] == 0.0 and out["samples"][-1] >= 480  # 首尾保形

    # 短数组原样保留（MTF 曲线、Zernike 系数等不该被动）
    assert _compact_analysis({"mtf": [0.9, 0.8, 0.7]}) == {"mtf": [0.9, 0.8, 0.7]}


def test_analysis_fallback_hint_present() -> None:
    from opticcopilot.tools.zemax_native import _ANALYSIS_FALLBACK_HINT

    assert "standard_spot" in _ANALYSIS_FALLBACK_HINT["New_RMSSpot"]
