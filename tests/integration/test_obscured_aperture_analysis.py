"""Real ZOS-API tests for circular obscuration aperture semantics."""

from __future__ import annotations

from pathlib import Path

import pytest

from opticcopilot.zemax.aperture import set_central_obscuration
from opticcopilot.zemax.analysis import run_mtf, run_spot_diagram
from opticcopilot.zemax.enums import ApertureType
from opticcopilot.zemax.fields import set_fields
from opticcopilot.zemax.surfaces import add_surface
from opticcopilot.zemax.system import set_aperture
from opticcopilot.zemax.wavelengths import set_wavelengths
from opticcopilot.core.types import LensSurface

pytestmark = [pytest.mark.integration, pytest.mark.windows_only]


CASSEGRAIN_CASE = Path("data/lens_cases/zebase_N003/system.zmx")


def _build_obscurable_lens(system) -> None:
    set_aperture(system, ApertureType.EntrancePupilDiameter, 20.0)
    set_wavelengths(system, [0.486, 0.587, 0.656])
    set_fields(system, "Angle", [(0.0, 0.0, 1.0), (0.0, 5.0, 1.0)])
    add_surface(
        system,
        LensSurface(
            curvature_radius=45.0,
            thickness=6.0,
            material="N-BK7",
            semi_diameter=12.0,
        ),
        position=1,
    )
    system.LDE.GetSurfaceAt(1).IsStop = True
    system.UpdateStatus()


def _mtf_signature(result) -> tuple[tuple[float, ...], ...]:
    return tuple(
        tuple(round(float(v), 8) for v in values[:8])
        for _, values in sorted(result.mtf_values.items())
        if values
    )


def test_set_central_obscuration_uses_real_surface_aperture_data(zemax_connection) -> None:
    system = zemax_connection.new_system()
    _build_obscurable_lens(system)

    evidence = set_central_obscuration(system, 1, obscuration_ratio=0.35)
    aperture_data = system.LDE.GetSurfaceAt(1).ApertureData
    readback = aperture_data.CurrentTypeSettings._S_CircularObscuration

    assert evidence["type"] == "CircularObscuration"
    assert evidence["zosapi_semantics"] == "LDE surface ApertureData CircularObscuration"
    assert "CircularObscuration" in str(aperture_data.CurrentType)
    assert float(readback.MinimumRadius) == pytest.approx(0.0)
    assert float(readback.MaximumRadius) == pytest.approx(4.2)


def test_obscured_system_returns_real_nonempty_analysis(zemax_connection) -> None:
    assert CASSEGRAIN_CASE.exists()
    system = zemax_connection.open_system(str(CASSEGRAIN_CASE.resolve()))

    set_central_obscuration(system, 1, obscuration_ratio=0.5)
    mtf = run_mtf(system, sampling="32x32", max_frequency=50.0)
    spot = run_spot_diagram(system)

    assert mtf.frequencies
    assert any(values for values in mtf.mtf_values.values())
    assert spot.rms_radius


def test_central_obscuration_changes_real_mtf_result(zemax_connection) -> None:
    assert CASSEGRAIN_CASE.exists()
    system = zemax_connection.open_system(str(CASSEGRAIN_CASE.resolve()))
    clear_mtf = run_mtf(system, sampling="32x32", max_frequency=50.0)

    set_central_obscuration(system, 1, obscuration_ratio=0.5)
    obscured_mtf = run_mtf(system, sampling="32x32", max_frequency=50.0)

    assert _mtf_signature(clear_mtf)
    assert _mtf_signature(obscured_mtf)
    assert _mtf_signature(obscured_mtf) != _mtf_signature(clear_mtf)
