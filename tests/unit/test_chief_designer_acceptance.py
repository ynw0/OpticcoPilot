"""ChiefDesigner acceptance status behavior."""

from __future__ import annotations

import pytest

from opticcopilot.agents.chief_designer import (
    ChiefDesignResult,
    _acceptance_passed,
    _assert_surface_count_unchanged,
    _build_asphere_policy_decision,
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

    assert "未通过验收" in error
    assert "1089" in error


def test_locked_strategy_confirmation_preserves_local_only_execution() -> None:
    strategy = _strategy_from_confirmation("mtf_locked")

    assert strategy["optimization_type"] == "local_locked_structure"
    assert strategy["phase_order"] == ["local"]
    assert strategy["focus"] == "mtf"


def test_surface_count_guard_fails_when_structure_changes() -> None:
    class LDE:
        NumberOfSurfaces = 7

    class System:
        pass

    system = System()
    system.LDE = LDE()
    with pytest.raises(RuntimeError, match="表面数发生变化"):
        _assert_surface_count_unchanged(system, 6, stage="固定结构优化")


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
