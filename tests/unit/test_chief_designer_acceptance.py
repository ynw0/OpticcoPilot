"""ChiefDesigner acceptance status behavior."""

from __future__ import annotations

import pytest

from opticcopilot.agents.chief_designer import (
    ChiefDesignResult,
    _acceptance_passed,
    _assert_surface_count_unchanged,
    _build_asphere_policy_decision,
    _build_clarification_request,
    _build_optimization_strategy_decision,
    _build_post_iteration_optimization_decision,
    _apply_optimization_focus_to_merit,
    _missing_required_design_inputs,
    _parse_confirmed_decisions,
    _starting_point_probe_paths,
    _strategy_from_confirmation,
)
from opticcopilot.core.requirements import DesignRequirements
from opticcopilot.api.routes.design import _chief_design_error


def test_acceptance_must_be_explicitly_passed() -> None:
    assert _acceptance_passed({}) is False
    assert _acceptance_passed({"acceptance": {"passed": False}}) is False
    assert _acceptance_passed({"acceptance": {"passed": True}}) is True


def test_chief_design_error_reports_acceptance_failure() -> None:
    error = _chief_design_error(
        {
            "loop": {
                "state": "complete",
                "acceptance_passed": False,
                "completed_with_issues": True,
            },
            "performance": {
                "acceptance": {
                    "passed": False,
                    "checks": {"worst_field_rms_spot": {"value": 1089.0}},
                }
            },
        }
    )

    assert "did not pass acceptance" in error
    assert "1089" in error


def test_locked_strategy_confirmation_preserves_local_only_execution() -> None:
    strategy = _strategy_from_confirmation("mtf_locked")

    assert strategy["optimization_type"] == "local_locked_structure"
    assert strategy["phase_order"] == ["local"]
    assert strategy["focus"] == "mtf"


def test_optimization_strategy_decision_exposes_focus_options() -> None:
    decision = _build_optimization_strategy_decision(
        {"strategy": {"name": "local_locked_structure", "focus": "balanced"}},
        timeout_seconds=30,
    )
    strategies = {
        option.value["optimization_strategy"]
        for option in decision.options
        if isinstance(option.value, dict)
    }

    assert "balanced_locked" in strategies
    assert "edge_locked" in strategies
    assert "center_locked" in strategies
    assert "dominant_aberration_locked" in strategies
    assert sum(1 for option in decision.options if option.recommended) == 1


def test_post_iteration_decision_resumes_from_real_checkpoint() -> None:
    decision = _build_post_iteration_optimization_decision(
        {
            "average_mtf": 0.21,
            "worst_field_rms_spot": 42.0,
            "aberration_diagnosis": {
                "dominant": [{"type": "coma", "label": "coma"}],
            },
        },
        [{"iteration": 1}],
        snapshot_path="C:/outputs/real_checkpoint.zmx",
        timeout_seconds=30,
    )
    values = [option.value for option in decision.options]

    assert decision.stage == "optimization_next_step"
    assert any(value["path"] == "C:/outputs/real_checkpoint.zmx" for value in values)
    assert any(value["optimization_strategy"] == "dominant_aberration_locked" for value in values)
    assert any(value["next_step"] == "finish" for value in values)
    assert "Current real metrics" in decision.question


def test_specific_aberration_strategy_maps_to_fixed_structure_focus() -> None:
    strategy = _strategy_from_confirmation("coma_locked")

    assert strategy["optimization_type"] == "local_locked_structure"
    assert strategy["phase_order"] == ["local"]
    assert strategy["focus"] == "coma"


def test_focus_weight_scaling_supports_dict_keyed_operands() -> None:
    merit = {
        "default_image_quality": {"criterion": "spot", "overall_weight": 1.0},
        "operands": {
            "MTFT": {"target": 0.4, "weight": 1.0},
            "MTFS": {"target": 0.4, "weight": 1.0},
            "EFFL": {"target": 50.0, "weight": 1.0},
        },
    }

    _apply_optimization_focus_to_merit(merit, _strategy_from_confirmation("mtf_locked"))

    assert merit["default_image_quality"]["criterion"] == "angular"
    assert merit["operands"]["MTFT"]["weight"] == pytest.approx(2.0)
    assert merit["operands"]["MTFS"]["weight"] == pytest.approx(2.0)
    assert merit["operands"]["EFFL"]["weight"] == pytest.approx(1.2)


def test_surface_count_guard_fails_when_structure_changes() -> None:
    class LDE:
        NumberOfSurfaces = 7

    class System:
        pass

    system = System()
    system.LDE = LDE()
    with pytest.raises(RuntimeError, match="Surface count changed"):
        _assert_surface_count_unchanged(system, 6, stage="fixed-structure optimization")


def test_explicit_starting_point_is_not_replaced_by_candidate_screening() -> None:
    req = DesignRequirements(starting_point_path="C:/chosen/user.zmx")
    result = ChiefDesignResult()
    result.design["starting_point_path"] = "C:/recommended/auto.zmx"
    result.design["starting_point_candidates"] = [
        {"path": "C:/candidate/a.zmx"},
        {"path": "C:/candidate/b.zmx"},
    ]

    assert _starting_point_probe_paths(req, result) == ["C:/chosen/user.zmx"]


def test_asphere_policy_default_keeps_spherical_structure() -> None:
    decision = _build_asphere_policy_decision(
        DesignRequirements(),
        timeout_seconds=30,
    )

    assert decision.recommended_option.value["allow_aspheres"] is False
    assert decision.recommended_option.value["max_asphere_surfaces"] == 0


def test_asphere_confirmation_markers_are_parsed() -> None:
    markers = _parse_confirmed_decisions(
        'confirmed_allow_aspheres="true", confirmed_max_asphere_surfaces="1"'
    )

    assert markers["allow_aspheres"] == "true"
    assert markers["max_asphere_surfaces"] == "1"


def test_missing_input_clarification_is_deterministic_english_and_single_topic() -> None:
    clarification = _build_clarification_request(
        DesignRequirements(raw_text="Design a lens"),
        ["field", "wavelengths"],
    )

    assert "field" in clarification["question"].lower()
    assert "MTF" not in clarification["question"]
    assert "chromatic" not in clarification["question"].lower()
    assert len(clarification["options"]) == 1
    assert clarification["options"][0]["value"] == {"field_points": [0.0, 0.7, 1.0]}

def test_existing_zemax_file_skips_new_design_required_inputs(tmp_path) -> None:
    lens_path = tmp_path / "Aplanatic Lens.ZMX"
    lens_path.write_text("real test placeholder", encoding="utf-8")

    missing = _missing_required_design_inputs(
        DesignRequirements(starting_point_path=str(lens_path))
    )

    assert missing == []


def test_invalid_zemax_file_reference_asks_for_path_not_efl(tmp_path) -> None:
    missing = _missing_required_design_inputs(
        DesignRequirements(starting_point_path=str(tmp_path / "missing.zmx"))
    )

    assert missing == ["starting_point_path"]
    clarification = _build_clarification_request(DesignRequirements(), missing)
    assert "EFL" not in clarification["question"]
    assert ".zmx" in clarification["question"]
