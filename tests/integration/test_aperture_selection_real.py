"""Real ZOS-API tests for conjugate-aware aperture setup."""

from __future__ import annotations

import pytest

from opticcopilot.core.requirements import DesignRequirements
from opticcopilot.tools.lens_ops import create_lens_system
from opticcopilot.zemax.aperture import apply_aperture_from_requirements
from opticcopilot.zemax.connection import ZemaxConnection
from opticcopilot.zemax.enums import ApertureType
from opticcopilot.zemax.system import set_aperture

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


@pytest.mark.parametrize(
    ("aperture_type", "value", "expected_type_fragment"),
    [
        (ApertureType.EntrancePupilDiameter, 12.5, "EntrancePupilDiameter"),
        (ApertureType.FloatByImageSpaceFNumber, 4.0, "ImageSpaceFNum"),
        (ApertureType.FloatByObjectSpaceNA, 0.1, "ObjectSpaceNA"),
        (ApertureType.ObjectSpaceNA, 0.1, "ObjectSpaceNA"),
        (ApertureType.ParaxialWorkingFNum, 2.8, "ParaxialWorkingFNum"),
        (ApertureType.ObjectConeAngle, 5.0, "ObjectConeAngle"),
    ],
)
def test_real_zosapi_explicit_aperture_types_round_trip_values_on_v242(
    aperture_type: ApertureType,
    value: float,
    expected_type_fragment: str,
) -> None:
    conn = ZemaxConnection()
    try:
        conn.connect(mode="standalone")
        system = conn.new_system()
        set_aperture(system, aperture_type, value)
        actual_type, actual_value = _aperture_state(system)
    finally:
        conn.disconnect()

    assert expected_type_fragment in actual_type
    assert actual_value == pytest.approx(value)


def test_real_zosapi_float_by_stop_size_documents_v242_observed_value_behavior() -> None:
    conn = ZemaxConnection()
    observations: list[tuple[float, str, float]] = []
    try:
        conn.connect(mode="standalone")
        system = conn.new_system()
        for requested_value in (0.0, 1.0, 5.0):
            set_aperture(system, ApertureType.FloatByStopSize, requested_value)
            actual_type, actual_value = _aperture_state(system)
            observations.append((requested_value, actual_type, actual_value))
    finally:
        conn.disconnect()

    # Local v242 ZOS-API normalizes FloatByStopSize to an internal positive stop
    # value instead of round-tripping the caller's numeric input. This is a real
    # regression characterization, not a blanket Zemax documentation claim.
    for _, actual_type, actual_value in observations:
        assert "FloatByStopSize" in actual_type
        assert actual_value == pytest.approx(0.001), observations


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
