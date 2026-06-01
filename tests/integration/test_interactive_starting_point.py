"""Interactive starting-point selection acceptance tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from opticcopilot.agents.chief_designer import ChiefDesigner

pytestmark = [pytest.mark.integration, pytest.mark.windows_only]


def test_design_pauses_with_real_starting_point_candidates_before_zemax_runs(tmp_path) -> None:
    designer = ChiefDesigner(memory_path=str(tmp_path / "history.db"), max_iterations=1)
    message = (
        "Design a 50mm F4 Cooke Triplet with field points 0 10 20 degrees "
        "and wavelengths 486nm 588nm 656nm, "
        'confirmed_glass_policy="starting_point_prescription"'
    )

    result = designer.design(message)

    assert result.success is False
    assert result.clarification_required is True
    assert result.loop_summary["state"] == "needs_starting_point_confirmation"
    assert result.design.get("zmx_path") is None
    assert result.clarification_options
    assert sum(1 for option in result.clarification_options if option.get("recommended")) == 1
    for option in result.clarification_options:
        value = option["value"]
        assert Path(value["path"]).exists()
        assert Path(value["path"]).suffix.lower() in {".zmx", ".zos"}
        assert value["source"]
        assert value["lens_form"]
        assert value["rationale"]


def test_user_selected_starting_point_path_is_parsed_from_confirmation(tmp_path) -> None:
    designer = ChiefDesigner(memory_path=str(tmp_path / "history.db"), max_iterations=1)
    message = (
        "Design a 50mm F4 Cooke Triplet with field points 0 10 20 degrees "
        "and wavelengths 486nm 588nm 656nm, "
        'confirmed_glass_policy="starting_point_prescription"'
    )
    first = designer.design(message)
    selected = next(
        option["value"]["path"]
        for option in first.clarification_options
        if option.get("recommended")
    )

    second_message = f'{message}, starting_point_path="{selected}"'
    second = designer.design(second_message)

    assert second.loop_summary["state"] != "needs_starting_point_confirmation"
    assert second.design.get("starting_point_path") == selected


def test_auto_mode_records_recommended_starting_point_decision(monkeypatch, tmp_path) -> None:
    def _stop_after_starting_point(self, req, result, loop, targets):  # noqa: ANN001
        return None

    monkeypatch.setattr(ChiefDesigner, "_zemax_design_loop", _stop_after_starting_point)
    designer = ChiefDesigner(
        memory_path=str(tmp_path / "history.db"),
        max_iterations=1,
        interaction_mode="auto",
    )
    message = (
        "Design a 50mm F4 Cooke Triplet with field points 0 10 20 degrees "
        "and wavelengths 486nm 588nm 656nm"
    )

    result = designer.design(message)

    assert result.clarification_required is False
    assert result.success is False
    assert result.design.get("starting_point_path")
    assert result.decision_history
    starting_point_decision = next(
        entry for entry in result.decision_history if entry["stage"] == "starting_point"
    )
    assert starting_point_decision["source"] == "auto"
