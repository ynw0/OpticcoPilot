"""Real ZOS-API tests for aberration-balance evidence collection."""

from __future__ import annotations

from pathlib import Path

import pytest

from opticcopilot.core.optimization_loop import OptimizationLoop
from opticcopilot.core.requirements import DesignRequirements
from opticcopilot.zemax.merit import build_merit_function
from opticcopilot.zemax.merit_intelligence import build_intelligent_merit

pytestmark = [pytest.mark.integration, pytest.mark.windows_only]


def test_real_aberration_diagnosis_feeds_balance_summary(zemax_connection) -> None:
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

    loop = OptimizationLoop(max_iterations=1)
    metrics = loop._analyze_system(system)
    diagnosis = metrics.get("aberration_diagnosis")
    balance = loop._aberration_balance_summary(metrics)

    assert isinstance(diagnosis, dict)
    assert diagnosis["status"] in {"ok", "insufficient_real_data"}
    assert balance["status"] in {"ok", "insufficient_real_data"}
    if balance["status"] == "ok":
        assert "dominant_share" in balance
        assert "balance_index" in balance
        assert 0.0 <= balance["dominant_share"] <= 1.0
