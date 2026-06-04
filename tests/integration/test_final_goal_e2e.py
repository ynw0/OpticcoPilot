"""Final real-Zemax end-to-end acceptance for the production design goal."""

from __future__ import annotations

from pathlib import Path

import pytest

from opticcopilot.agents.chief_designer import ChiefDesigner

pytestmark = [pytest.mark.integration, pytest.mark.windows_only]


def test_final_goal_single_sentence_design_to_report_real_zemax(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Run the full real workflow; failure here is a real product gap."""
    monkeypatch.setenv("OPTICCOPILOT_LOCAL_CYCLES", "2")
    monkeypatch.setenv("OPTICCOPILOT_GLOBAL_TIMEOUT", "5")
    monkeypatch.setenv("OPTICCOPILOT_HAMMER_TIMEOUT", "5")
    designer = ChiefDesigner(
        memory_path=str(tmp_path / "final_goal_history.db"),
        max_iterations=2,
        interaction_mode="auto",
    )

    result = designer.design(
        "Design a 50mm F/4 visible Cooke triplet lens with field 20 degrees, "
        "minimum edge thickness 0.3mm, maximum center thickness 25mm, "
        "spherical surfaces only."
    )
    data = result.to_dict()

    assert result.success is True, data
    assert data["design"].get("zmx_path")
    assert Path(data["design"]["zmx_path"]).exists()
    assert data["design"].get("starting_point_surface_count") == data["design"].get(
        "final_surface_count"
    )
    assert data["performance"].get("acceptance", {}).get("passed") is True
    assert data["performance"].get("optimization_history")
    assert data["performance"].get("manufacturability", {}).get("passed") is True
    assert data["decision_history"]
    assert data["design"].get("report_path")
    assert Path(data["design"]["report_path"]).exists()
