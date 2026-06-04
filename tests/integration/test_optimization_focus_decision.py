"""Real ZOS-API evidence for user-selected optimization focus."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from opticcopilot.agents.chief_designer import (
    _apply_optimization_focus_to_merit,
    _strategy_from_confirmation,
)
from opticcopilot.core.optimization_loop import OptimizationLoop
from opticcopilot.core.requirements import DesignRequirements
from opticcopilot.zemax.merit import build_merit_function, get_merit_function_value
from opticcopilot.zemax.merit_intelligence import build_intelligent_merit
from opticcopilot.zemax.surfaces import configure_optimization_variables

pytestmark = [pytest.mark.integration, pytest.mark.windows_only]


def _run_real_focus_case(zemax_connection: Any, focus_name: str) -> dict[str, Any]:
    system = zemax_connection.open_system(
        str(Path("data/lens_cases/cooke_triplet/system.zmx").resolve())
    )
    requirements = DesignRequirements(
        efl=50.0,
        f_number=4.0,
        fov=40.0,
        wavelengths=[0.486, 0.588, 0.656],
        mtf_target=0.25,
        distortion_limit=3.0,
    )
    merit = build_intelligent_merit(requirements, "cooke_triplet")
    strategy = _strategy_from_confirmation(focus_name)
    merit["strategy"] = strategy
    merit["optimization_type"] = strategy["optimization_type"]
    _apply_optimization_focus_to_merit(merit, strategy)
    build_merit_function(system, merit, write_diagnostics=False)
    pre_merit = get_merit_function_value(system)
    configure_optimization_variables(system, "cooke_triplet")

    optimization = OptimizationLoop(max_iterations=1)._run_optimization(
        system,
        strategy=strategy,
        merit_config=merit,
    )
    post_merit = get_merit_function_value(system)
    return {
        "focus": focus_name,
        "pre_merit": pre_merit,
        "post_merit": post_merit,
        "optimization": optimization,
    }


def test_different_focus_produces_different_real_zemax_results(
    zemax_connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPTICCOPILOT_LOCAL_CYCLES", "1")

    mtf = _run_real_focus_case(zemax_connection, "mtf_locked")
    distortion = _run_real_focus_case(zemax_connection, "distortion_locked")

    assert mtf["optimization"]["phase_order"] == ["local"]
    assert distortion["optimization"]["phase_order"] == ["local"]
    assert mtf["optimization"]["phase_history"]
    assert distortion["optimization"]["phase_history"]

    mtf_local = mtf["optimization"].get("local", {})
    distortion_local = distortion["optimization"].get("local", {})
    result_signature = (
        mtf["pre_merit"],
        mtf["post_merit"],
        mtf_local.get("initial_merit"),
        mtf_local.get("final_merit"),
    )
    distortion_signature = (
        distortion["pre_merit"],
        distortion["post_merit"],
        distortion_local.get("initial_merit"),
        distortion_local.get("final_merit"),
    )
    assert result_signature != distortion_signature
