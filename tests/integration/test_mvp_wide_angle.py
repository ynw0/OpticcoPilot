"""Wide-angle MVP acceptance tests for the real ChiefDesigner closed loop."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from opticcopilot.agents.chief_designer import ChiefDesigner

pytestmark = [pytest.mark.integration, pytest.mark.windows_only]


def test_wide_angle_one_sentence_uses_real_starting_point_and_real_analysis(tmp_path) -> None:
    """A confirmed wide-angle prompt must use a user-confirmed real starting point."""
    message = (
        "Design an 8mm F/2.0 wide-angle lens, 120 degree FOV, "
        "field points 0 42 60 degrees, "
        "wavelengths 486.1327nm 587.5618nm 656.2725nm"
    )
    designer = ChiefDesigner(memory_path=str(tmp_path / "history.db"), max_iterations=1)

    candidate_result = designer.design(message)

    assert candidate_result.success is False
    assert candidate_result.clarification_required is True
    assert candidate_result.loop_summary["state"] == "needs_starting_point_confirmation"
    assert candidate_result.design.get("zmx_path") is None
    assert candidate_result.clarification_options
    recommended = next(
        option for option in candidate_result.clarification_options if option.get("recommended")
    )
    selected_starting_point = recommended["value"]["path"]

    result = designer.design(f'{message}, starting_point_path="{selected_starting_point}"')

    assert result.success is True
    assert result.clarification_required is False
    assert result.design["lens_form"] == "wide_angle"
    starting_point_path = Path(result.design["starting_point_path"])
    assert starting_point_path.exists()
    assert starting_point_path.name.lower() == "system.zmx"
    case_metadata_path = starting_point_path.with_name("case.json")
    assert case_metadata_path.exists()
    case_metadata = json.loads(case_metadata_path.read_text(encoding="utf-8"))
    assert case_metadata["source"] in {"builtin_lens_case", "zebase"}
    assert case_metadata["type"] == "wide_angle"
    assert abs(float(case_metadata["fov"]) - 120.0) < 1e-6
    assert case_metadata["field_points"] == [0.0, 42.0, 60.0]
    assert case_metadata["wavelengths"] == [0.486, 0.587, 0.656]
    assert result.design["starting_point_screening"]["viable"]

    zmx_path = Path(result.design["zmx_path"])
    report_path = Path(result.design["report_path"])
    assert zmx_path.exists() and zmx_path.stat().st_size > 0
    assert report_path.exists() and report_path.stat().st_size > 0

    trace_text = "\n".join(result.reasoning_trace)
    assert "EntrancePupilDiameter = 4" in trace_text
    assert "Set field angles: [0.0, 42.0, 60.0]" in trace_text

    metrics = result.performance_metrics
    assert metrics.get("mtf")
    assert metrics.get("spot")
    assert metrics.get("efl") is not None
    assert abs(float(metrics["efl"]) - 8.0) < 0.1
    assert abs(float(metrics["f_number"]) - 2.0) < 0.05
    assert metrics.get("average_mtf") is not None
    assert metrics.get("average_rms_spot") is not None
    assert metrics.get("worst_field_rms_spot") is not None
    assert metrics.get("edge_field_rms_spot") is not None
    assert metrics.get("worst_field_mtf") is not None
    assert metrics.get("edge_field_mtf") is not None
    assert metrics.get("acceptance", {}).get("passed") is True
    assert metrics.get("average_rms_spot") < 1000.0
    spot = metrics.get("spot", {}).get("rms_radius", {})
    assert spot.get("field_3") is not None
    assert float(spot["field_3"]) < 10.0
    assert float(metrics["worst_field_rms_spot"]) < 10.0
    assert float(metrics["edge_field_rms_spot"]) < 10.0

    iteration_entries = [
        item
        for item in result.loop_summary.get("history", [])
        if item.get("comparison") and item.get("optimization")
    ]
    assert iteration_entries, "Expected a real analyze-optimize-compare iteration"
    assert any(
        item["optimization"]["local"]["final_merit"]
        < item["optimization"]["local"]["initial_merit"]
        for item in iteration_entries
    )
    assert any(
        "global" in item.get("optimization", {})
        or "global_error" in item.get("optimization", {})
        for item in iteration_entries
    )
    for item in iteration_entries:
        global_step = item.get("optimization", {}).get("global")
        if global_step:
            assert "global_before_merit" in global_step
            assert "global_after_merit" in global_step
            assert "global_iterations" in global_step
            assert global_step["timeout_seconds"] is not None
            assert global_step["variables_count"] and global_step["variables_count"] > 0
    assert any(
        "hammer" in item.get("optimization", {})
        or "hammer_error" in item.get("optimization", {})
        for item in iteration_entries
    )
    for item in iteration_entries:
        hammer = item.get("optimization", {}).get("hammer")
        if hammer:
            assert "hammer_before_merit" in hammer
            assert "hammer_after_merit" in hammer
            assert hammer["timeout_seconds"] is not None
            assert hammer["variables_count"] and hammer["variables_count"] > 0
