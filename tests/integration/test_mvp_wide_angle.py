"""Wide-angle MVP acceptance tests for the real ChiefDesigner closed loop."""

from __future__ import annotations

from pathlib import Path

import pytest

from opticcopilot.agents.chief_designer import ChiefDesigner

pytestmark = [pytest.mark.integration, pytest.mark.windows_only]


def test_wide_angle_one_sentence_uses_real_starting_point_and_real_analysis(tmp_path) -> None:
    """A confirmed wide-angle prompt must run through the real system pipeline."""
    message = (
        "Design an 8mm F/2.0 wide-angle lens, 120 degree FOV, "
        "field points 0 42 60 degrees, "
        "wavelengths 486.1327nm 587.5618nm 656.2725nm"
    )
    designer = ChiefDesigner(memory_path=str(tmp_path / "history.db"), max_iterations=1)

    result = designer.design(message)

    assert result.success is True
    assert result.clarification_required is False
    assert result.design["lens_form"] == "wide_angle"
    assert "Wide angle lens" in result.design["starting_point_path"]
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
    assert metrics.get("average_mtf") is not None
    assert metrics.get("average_rms_spot") is not None
    assert metrics.get("average_rms_spot") < 1000.0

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
    assert any(
        "hammer" in item.get("optimization", {})
        or "hammer_error" in item.get("optimization", {})
        for item in iteration_entries
    )
