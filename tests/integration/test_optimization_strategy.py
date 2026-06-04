"""Real ZOS-API tests for optimization strategy phase execution."""

from __future__ import annotations

from pathlib import Path

import pytest

from opticcopilot.core.optimization_loop import OptimizationLoop
from opticcopilot.core.requirements import DesignRequirements
from opticcopilot.zemax.merit import build_merit_function
from opticcopilot.zemax.merit_intelligence import build_intelligent_merit
from opticcopilot.zemax.surfaces import configure_optimization_variables

pytestmark = [pytest.mark.integration, pytest.mark.windows_only]


def _load_cooke_with_real_merit(zemax_connection):
    system = zemax_connection.open_system(
        str(Path("data/lens_cases/cooke_triplet/system.zmx").resolve())
    )
    requirements = DesignRequirements(
        efl=50.0,
        f_number=4.0,
        fov=40.0,
        wavelengths=[0.486, 0.588, 0.656],
    )
    merit = build_intelligent_merit(requirements, "cooke_triplet")
    build_merit_function(system, merit, write_diagnostics=False)
    return system


def test_local_locked_strategy_records_only_local_real_phase(
    zemax_connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPTICCOPILOT_LOCAL_CYCLES", "1")
    system = _load_cooke_with_real_merit(zemax_connection)
    before_surfaces = int(system.LDE.NumberOfSurfaces)
    configure_optimization_variables(system, "cooke_triplet")

    result = OptimizationLoop(max_iterations=1)._run_optimization(
        system,
        strategy={
            "optimization_type": "local_locked_structure",
            "phase_order": ["local"],
        },
        merit_config={"optimization_type": "local_locked_structure"},
    )

    assert result["phase_order"] == ["local"]
    assert [item["phase"] for item in result["phase_history"]] == ["local"]
    assert "global" not in result
    assert "hammer" not in result
    assert int(system.LDE.NumberOfSurfaces) == before_surfaces


def test_experimental_global_hammer_are_skipped_without_real_variables(
    zemax_connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPTICCOPILOT_LOCAL_CYCLES", "1")
    monkeypatch.setenv("OPTICCOPILOT_GLOBAL_TIMEOUT", "5")
    monkeypatch.setenv("OPTICCOPILOT_HAMMER_TIMEOUT", "5")
    system = _load_cooke_with_real_merit(zemax_connection)

    result = OptimizationLoop(max_iterations=1)._run_optimization(
        system,
        strategy={
            "optimization_type": "global",
            "phase_order": ["local", "global", "hammer"],
        },
        merit_config={"optimization_type": "global"},
    )

    skipped = [item for item in result["phase_history"] if item.get("skipped")]
    assert [item["phase"] for item in skipped] == ["global", "hammer"]
    assert "global_error" in result
    assert "hammer_error" in result
