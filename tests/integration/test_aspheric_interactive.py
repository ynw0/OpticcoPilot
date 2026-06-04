"""Real ZOS-API tests for controlled asphere optimization entry points."""

from __future__ import annotations

from pathlib import Path

import pytest

from opticcopilot.core.requirements import DesignRequirements
from opticcopilot.zemax.asphere_optimizer import optimize_aspheres
from opticcopilot.zemax.merit import build_merit_function
from opticcopilot.zemax.merit_intelligence import build_intelligent_merit

pytestmark = [pytest.mark.integration, pytest.mark.windows_only]


def test_real_asphere_optimizer_reports_true_readback_or_true_rejection(
    zemax_connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPTICCOPILOT_HAMMER_TIMEOUT", "5")
    system = zemax_connection.open_system(
        str(Path("data/lens_cases/cooke_triplet/system.zmx").resolve())
    )
    requirements = DesignRequirements(
        efl=50.0,
        f_number=4.0,
        fov=40.0,
        wavelengths=[0.486, 0.588, 0.656],
        allow_aspheres=True,
        max_asphere_surfaces=1,
    )
    merit = build_intelligent_merit(requirements, "cooke_triplet")
    build_merit_function(system, merit, write_diagnostics=False)

    result = optimize_aspheres(system, max_surfaces=1, timeout=5)

    assert "success" in result
    if result["success"]:
        assert result["aspherized_surfaces"]
        assert result["asphere_readback"]
        for row in result["asphere_readback"]:
            assert "surface" in row
            assert "conic" in row
    else:
        assert result.get("error")
        assert not result.get("asphere_readback")
