"""Optimization metric validation behavior."""

from __future__ import annotations

import pytest

from opticcopilot.core.optimization_loop import OptimizationLoop


def test_large_finite_spot_is_bad_quality_not_invalid_data() -> None:
    loop = OptimizationLoop()
    metrics = {
        "zemax_merit_value": 123.0,
        "mtf": {"mtf_values": {"field_1": [0.1, 0.2]}},
        "spot": {"rms_radius": {"field_1": 1089.2882049305356}},
        "average_rms_spot": 1089.2882049305356,
        "worst_field_rms_spot": 1089.2882049305356,
        "edge_field_rms_spot": 1089.2882049305356,
    }

    assert loop._invalid_metrics_reason(metrics) is None
    assert loop._acceptance_summary(metrics)["passed"] is False


def test_local_locked_strategy_runs_only_local_phase() -> None:
    phases: list[str] = []

    class Loop(OptimizationLoop):
        def _run_optimization_phase(self, system, phase, runner, timeout_seconds=None, variables_count=None):  # noqa: ANN001
            phases.append(phase)
            return {
                "phase": phase,
                "accepted": True,
                "data": {
                    "initial_merit": 2.0,
                    "final_merit": 1.0,
                    "improved": True,
                },
            }

    result = Loop()._run_optimization(
        object(),
        strategy={
            "optimization_type": "local_locked_structure",
            "phase_order": ["local"],
        },
        merit_config={"optimization_type": "local_locked_structure"},
    )

    assert phases == ["local"]
    assert result["local"]["final_merit"] == 1.0


def test_explicit_phase_order_runs_local_global_hammer() -> None:
    phases: list[str] = []

    class Loop(OptimizationLoop):
        def __init__(self) -> None:
            super().__init__()
            self.history = [
                {
                    "action": "configure_protected_variables",
                    "variables": [{"surface": 1, "cell": "Radius"}],
                }
            ]

        def _run_optimization_phase(self, system, phase, runner, timeout_seconds=None, variables_count=None):  # noqa: ANN001
            phases.append(phase)
            return {
                "phase": phase,
                "accepted": True,
                "data": {
                    "initial_merit": 2.0,
                    "final_merit": 1.0,
                    "improved": True,
                    "variables_count": variables_count,
                },
            }

    result = Loop()._run_optimization(
        object(),
        strategy={
            "optimization_type": "global",
            "phase_order": ["local", "global", "hammer"],
        },
        merit_config={"optimization_type": "global"},
    )

    assert phases == ["local", "global", "hammer"]
    assert result["phase_order"] == ["local", "global", "hammer"]
    assert [item["phase"] for item in result["phase_history"]] == phases


def test_global_and_hammer_skip_without_protected_variables() -> None:
    phases: list[str] = []

    class Loop(OptimizationLoop):
        def _run_optimization_phase(self, system, phase, runner, timeout_seconds=None, variables_count=None):  # noqa: ANN001
            phases.append(phase)
            return {
                "phase": phase,
                "accepted": True,
                "data": {
                    "initial_merit": 2.0,
                    "final_merit": 1.0,
                    "improved": True,
                },
            }

    result = Loop()._run_optimization(
        object(),
        strategy={
            "optimization_type": "global",
            "phase_order": ["local", "global", "hammer"],
        },
        merit_config={"optimization_type": "global"},
    )

    assert phases == ["local"]
    skipped = [item for item in result["phase_history"] if item.get("skipped")]
    assert [item["phase"] for item in skipped] == ["global", "hammer"]
    assert "global_error" in result
    assert "hammer_error" in result


def test_aberration_balance_uses_real_diagnosis_shares_only() -> None:
    loop = OptimizationLoop()
    pre = {
        "aberration_diagnosis": {
            "status": "ok",
            "dominant": [
                {"type": "spherical", "operand": "SPHA", "share": 0.7},
                {"type": "coma", "operand": "COMA", "share": 0.3},
            ],
        }
    }
    post = {
        "aberration_diagnosis": {
            "status": "ok",
            "dominant": [
                {"type": "spherical", "operand": "SPHA", "share": 0.45},
                {"type": "coma", "operand": "COMA", "share": 0.35},
            ],
        }
    }

    comparison = loop._compare_aberration_balance(pre, post)

    assert comparison["status"] == "ok"
    assert comparison["improved"] is True
    assert comparison["dominant_share_delta"] == pytest.approx(0.25)


def test_aberration_balance_refuses_missing_real_diagnosis() -> None:
    loop = OptimizationLoop()

    summary = loop._aberration_balance_summary({})

    assert summary["status"] == "insufficient_real_data"


def test_user_focus_weight_boost_is_merged_with_real_issue_boost() -> None:
    loop = OptimizationLoop()
    focus_boost = loop._focus_weight_boost(
        "dominant_aberration",
        {"type": "dominant_aberration", "operand": "COMA"},
    )

    merged = loop._merge_weight_boosts({"COMA": 1.8, "RSCE": 1.2}, focus_boost)

    assert merged["COMA"] == pytest.approx(3.96)
    assert merged["RSCE"] == pytest.approx(1.2)
