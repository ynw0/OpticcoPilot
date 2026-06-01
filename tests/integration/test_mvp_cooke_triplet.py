"""MVP acceptance tests for the real ChiefDesigner closed loop."""

from __future__ import annotations

from pathlib import Path

import pytest

from opticcopilot.agents.chief_designer import ChiefDesigner
from opticcopilot.zemax.connection import ZemaxConnection

pytestmark = [pytest.mark.integration, pytest.mark.windows_only]


def test_cooke_triplet_one_sentence_missing_inputs_requires_clarification(tmp_path) -> None:
    """The TODO prompt must pause for missing field/wavelength data, not invent it."""
    designer = ChiefDesigner(memory_path=str(tmp_path / "history.db"), max_iterations=1)

    result = designer.design("Design a 50mm F4 Cooke Triplet")

    assert result.success is False
    assert result.clarification_required is True
    assert result.design.get("zmx_path") is None
    assert result.loop_summary["state"] == "needs_clarification"


def test_cooke_triplet_confirmed_requirements_runs_real_closed_loop(tmp_path) -> None:
    """Confirmed MVP requirements create, optimize, analyze, save, and report via ZOS-API."""
    message = (
        "Design a 50mm F4 Cooke Triplet with field points 0 10 20 degrees "
        "and wavelengths 486nm 588nm 656nm"
    )
    designer = ChiefDesigner(memory_path=str(tmp_path / "history.db"), max_iterations=1)

    result = designer.design(message)

    assert result.success is True
    assert result.clarification_required is False
    assert result.design["lens_form"] == "cooke_triplet"

    zmx_path = Path(result.design["zmx_path"])
    report_path = Path(result.design["report_path"])
    assert zmx_path.exists() and zmx_path.stat().st_size > 0
    assert report_path.exists() and report_path.stat().st_size > 0

    report_text = report_path.read_text(encoding="utf-8")
    assert "MTF" in report_text
    assert "Spot" in report_text

    metrics = result.performance_metrics
    assert metrics.get("mtf")
    assert metrics.get("spot")
    assert metrics.get("efl") is not None
    assert metrics.get("average_mtf") is not None
    assert metrics.get("average_rms_spot") is not None

    history = result.loop_summary.get("history", [])
    local_steps = [
        item["optimization"]["local"]
        for item in history
        if item.get("optimization", {}).get("local")
    ]
    assert local_steps, "Expected at least one real local optimization result"
    assert any(step["final_merit"] < step["initial_merit"] for step in local_steps)
    assert any(
        "global" in item.get("optimization", {})
        or "global_error" in item.get("optimization", {})
        for item in history
    ), "Expected the closed loop to attempt real global search"
    assert any(
        "hammer" in item.get("optimization", {})
        or "hammer_error" in item.get("optimization", {})
        for item in history
    ), "Expected the closed loop to attempt real Hammer optimization"

    conn = ZemaxConnection()
    try:
        conn.connect(mode="standalone")
        system = conn.open_system(str(zmx_path.resolve()))
        assert system.LDE.NumberOfSurfaces >= 8
    finally:
        conn.disconnect()
