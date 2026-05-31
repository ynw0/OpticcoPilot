"""Real-data analysis explanation tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from opticcopilot.agents.explainer import explain_decision
from opticcopilot.tools.lens_ops import analyze_lens
from opticcopilot.zemax.connection import ZemaxConnection

pytestmark = [pytest.mark.integration, pytest.mark.windows_only]


def test_analysis_explanation_uses_real_zosapi_metrics() -> None:
    lens_path = Path("data/lens_cases/cooke_triplet/system.zmx").resolve()

    conn = ZemaxConnection()
    try:
        conn.connect(mode="standalone")
        result = analyze_lens(
            system_id=str(lens_path),
            analysis_types=["mtf", "spot", "seidel", "field_curvature", "cra"],
        )
    finally:
        conn.disconnect()

    assert result.success is True, result.error
    analysis_results = result.data["results"]
    seidel = analysis_results["seidel"]["data"]["parsed"]["seidel"]
    dominant = max(seidel, key=lambda key: abs(seidel[key]))

    explanation = explain_decision(
        "analysis",
        {"analysis_results": analysis_results},
        analysis_results,
    )

    assert "real ZOS-API results" in explanation
    assert "Dominant Seidel term" in explanation
    assert dominant in explanation
    assert "Largest RMS spot" in explanation
