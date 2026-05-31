"""Real ZOS-API acceptance tests for non-MTF/Spot analysis entry points."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from opticcopilot.tools.lens_ops import analyze_lens
from opticcopilot.zemax.connection import ZemaxConnection

pytestmark = [pytest.mark.integration, pytest.mark.windows_only]


def _analysis_has_real_payload(result: dict[str, Any]) -> bool:
    data = result.get("data") or {}
    if not isinstance(data, dict):
        return False
    if data.get("series") or data.get("grids"):
        return True
    return bool(data.get("properties"))


def test_extended_analysis_types_return_real_zosapi_payloads() -> None:
    """Every public analysis type must return real data or fail, never `{}` success."""
    lens_path = Path("data/lens_cases/cooke_triplet/system.zmx").resolve()
    requested = [
        "seidel",
        "field_curvature",
        "distortion",
        "wavefront",
        "relative_illumination",
        "cra",
    ]

    conn = ZemaxConnection()
    try:
        conn.connect(mode="standalone")
        result = analyze_lens(system_id=str(lens_path), analysis_types=requested)
    finally:
        conn.disconnect()

    assert result.success is True, result.error
    assert result.data is not None
    results = result.data["results"]
    assert set(results) == set(requested)

    for analysis_type in requested:
        assert results[analysis_type], f"{analysis_type} returned an empty result"

    assert _analysis_has_real_payload(results["seidel"])
    seidel = results["seidel"]["data"]["parsed"]["seidel"]
    assert {"SPHA", "COMA", "ASTI", "FCUR", "DIST", "CLA", "CTR"} <= set(seidel)
    assert any(abs(value) > 0 for value in seidel.values())
    assert _analysis_has_real_payload(results["field_curvature"])
    assert _analysis_has_real_payload(results["distortion"])
    assert _analysis_has_real_payload(results["wavefront"])
    assert _analysis_has_real_payload(results["relative_illumination"])
    assert results["cra"]["data"]["cra"]
