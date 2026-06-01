"""Aperture selection tests for conjugate-aware ZOS-API setup."""

from __future__ import annotations

import pytest

from opticcopilot.zemax.aperture import (
    normalize_aperture_type,
    resolve_aperture_spec,
    set_central_obscuration,
)
from opticcopilot.zemax.enums import ApertureType
from opticcopilot.zemax.exceptions import ZemaxSystemError


def test_infinite_conjugate_uses_epd_from_efl_and_f_number() -> None:
    spec = resolve_aperture_spec(focal_length=50.0, f_number=4.0, lens_form="cooke_triplet")

    assert spec["type"] == ApertureType.EntrancePupilDiameter
    assert spec["value"] == 12.5


def test_create_lens_default_never_uses_f_number_as_epd_value() -> None:
    spec = resolve_aperture_spec(focal_length=100.0, f_number=3.5)

    assert spec["type"] == ApertureType.EntrancePupilDiameter
    assert spec["value"] == pytest.approx(28.5714285714)
    assert spec["value"] != 3.5


def test_microscope_uses_object_space_na() -> None:
    spec = resolve_aperture_spec(lens_form="microscope", object_na=0.95, f_number=4.0)

    assert spec["type"] == ApertureType.ObjectSpaceNA
    assert spec["value"] == 0.95


def test_relay_uses_paraxial_working_f_number() -> None:
    spec = resolve_aperture_spec(lens_form="relay", f_number=2.8)

    assert spec["type"] == ApertureType.ParaxialWorkingFNum
    assert spec["value"] == 2.8


def test_supported_aliases_include_missing_high_level_types() -> None:
    assert normalize_aperture_type("ObjectConeAngle") == ApertureType.ObjectConeAngle
    assert normalize_aperture_type("ParaxialWorkingFNum") == ApertureType.ParaxialWorkingFNum
    assert normalize_aperture_type("object_space_na") == ApertureType.ObjectSpaceNA


def test_finite_conjugate_without_aperture_data_fails() -> None:
    with pytest.raises(ZemaxSystemError):
        resolve_aperture_spec(lens_form="microscope")


def test_central_obscuration_requires_one_radius_mode() -> None:
    with pytest.raises(ZemaxSystemError, match="exactly one"):
        set_central_obscuration(object(), 1)

    with pytest.raises(ZemaxSystemError, match="exactly one"):
        set_central_obscuration(
            object(),
            1,
            obscuration_radius=2.0,
            obscuration_ratio=0.25,
        )


def test_central_obscuration_rejects_invalid_ratio_before_zosapi() -> None:
    with pytest.raises(ZemaxSystemError, match="between 0 and 1"):
        set_central_obscuration(object(), 1, obscuration_ratio=1.2)
