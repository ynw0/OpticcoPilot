"""Real ZOS-API regression tests for global optimization candidate writeback."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from opticcopilot.core.requirements import DesignRequirements
from opticcopilot.zemax.connection import ZemaxConnection
from opticcopilot.zemax.merit import build_merit_function, get_merit_function_value
from opticcopilot.zemax.merit_intelligence import build_intelligent_merit
from opticcopilot.zemax.optimizer import run_global_search
from opticcopilot.zemax.surfaces import configure_optimization_variables, set_radius

pytestmark = [pytest.mark.integration, pytest.mark.windows_only]


def _glopt_temp_files() -> list[Path]:
    temp_dir = Path(tempfile.gettempdir()) / "opticcopilot_zemax"
    return list(temp_dir.glob("GLOPT_*.zmx")) if temp_dir.exists() else []


def test_real_global_search_improves_perturbed_starting_point_and_writes_back_candidate() -> None:
    conn = ZemaxConnection()
    try:
        conn.connect(mode="standalone")
        system = conn.open_system(str(Path("data/lens_cases/cooke_triplet/system.zmx").resolve()))
        requirements = DesignRequirements(
            efl=50.0,
            f_number=4.0,
            fov=40.0,
            fields=[0.0, 10.0, 20.0],
            wavelengths=[0.486, 0.588, 0.656],
        )
        merit = build_intelligent_merit(requirements, "cooke_triplet")
        build_merit_function(system, merit, write_diagnostics=False)
        original_radius = float(system.LDE.GetSurfaceAt(1).Radius)
        set_radius(system, 1, original_radius * 1.25)
        variables = configure_optimization_variables(
            system,
            "cooke_triplet",
            allow_air_gap_thickness=True,
        )
        before = get_merit_function_value(system)

        result = run_global_search(system, timeout_seconds=30)
        after = get_merit_function_value(system)
        system_file = Path(str(getattr(system, "SystemFile", "") or ""))
    finally:
        conn.disconnect()

    assert result.success is True, result.error
    assert result.data is not None
    assert result.data.iterations > 0
    assert result.data.improved is True
    assert result.data.final_merit < result.data.initial_merit
    assert after < before
    assert len(variables) > 0
    assert system_file.exists()
    assert system_file.name.startswith("global_search_accepted_")
    assert not _glopt_temp_files()
