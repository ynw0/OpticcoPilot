"""Real ZOS-API tests for conjugate-aware aperture setup."""

from __future__ import annotations

import pytest

from opticcopilot.core.requirements import DesignRequirements
from opticcopilot.tools.lens_ops import create_lens_system
from opticcopilot.zemax.aperture import apply_aperture_from_requirements
from opticcopilot.zemax.connection import ZemaxConnection

pytestmark = [pytest.mark.integration, pytest.mark.windows_only]


def _aperture_state(system) -> tuple[str, float]:
    aperture = system.SystemData.Aperture
    aperture_type = getattr(aperture, "ApertureType", getattr(aperture, "Type", None))
    return str(aperture_type), float(aperture.ApertureValue)


def test_real_zosapi_infinite_conjugate_sets_computed_epd() -> None:
    conn = ZemaxConnection()
    try:
        conn.connect(mode="standalone")
        system = conn.new_system()
        spec = apply_aperture_from_requirements(
            system,
            DesignRequirements(efl=50.0, f_number=4.0),
            lens_form="cooke_triplet",
        )
        aperture_type, value = _aperture_state(system)
    finally:
        conn.disconnect()

    assert spec["type"] == "EntrancePupilDiameter"
    assert "EntrancePupilDiameter" in aperture_type
    assert value == pytest.approx(12.5)


def test_real_zosapi_microscope_sets_object_space_na() -> None:
    conn = ZemaxConnection()
    try:
        conn.connect(mode="standalone")
        system = conn.new_system()
        spec = apply_aperture_from_requirements(
            system,
            DesignRequirements(object_na=0.95, lens_type="microscope", conjugate="finite"),
        )
        aperture_type, value = _aperture_state(system)
    finally:
        conn.disconnect()

    assert spec["type"] == "ObjectSpaceNA"
    assert "ObjectSpaceNA" in aperture_type
    assert value == pytest.approx(0.95)


def test_real_zosapi_relay_sets_paraxial_working_f_number() -> None:
    conn = ZemaxConnection()
    try:
        conn.connect(mode="standalone")
        system = conn.new_system()
        spec = apply_aperture_from_requirements(
            system,
            DesignRequirements(f_number=2.8, lens_type="relay", conjugate="finite"),
        )
        aperture_type, value = _aperture_state(system)
    finally:
        conn.disconnect()

    assert spec["type"] == "ParaxialWorkingFNum"
    assert "ParaxialWorkingFNum" in aperture_type
    assert value == pytest.approx(2.8)


def test_create_lens_system_default_aperture_uses_computed_epd() -> None:
    conn = ZemaxConnection()
    try:
        conn.connect(mode="standalone")
        result = create_lens_system(
            name="aperture-default-check",
            focal_length=100.0,
            f_number=4.0,
            fov=10.0,
            wavelengths=[0.486, 0.588, 0.656],
            fields=[(0.0, 0.0, 1.0), (0.0, 5.0, 1.0)],
        )
        aperture_type, value = _aperture_state(conn.primary_system)
    finally:
        conn.disconnect()

    assert result.success is True, result.error
    aperture = result.data["prescription"]["aperture"]
    assert aperture["type"] == "EntrancePupilDiameter"
    assert aperture["value"] == pytest.approx(25.0)
    assert "EntrancePupilDiameter" in aperture_type
    assert value == pytest.approx(25.0)
