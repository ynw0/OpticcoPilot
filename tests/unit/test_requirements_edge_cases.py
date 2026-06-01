"""Requirement parsing edge cases that can silently change optical targets."""

from __future__ import annotations

from opticcopilot.core.requirements import parse_requirements


def test_fov_value_before_keyword_is_preserved() -> None:
    req = parse_requirements("Design an 8mm F/2.0 120 degree FOV wide-angle lens")

    assert req.efl == 8.0
    assert req.f_number == 2.0
    assert req.fov == 120.0


def test_finite_conjugate_na_is_parsed() -> None:
    req = parse_requirements("40x microscope objective NA 0.95")

    assert req.lens_type == "microscope"
    assert req.conjugate == "finite"
    assert req.object_na == 0.95


def test_zoom_range_requests_zoom_capability() -> None:
    req = parse_requirements("Design a 24-70mm F/2.8 zoom lens")

    assert req.lens_type == "zoom"
    assert req.requested_capabilities == ["zoom"]
    assert req.capability_subtype == "zoom"


def test_cassegrain_requests_reflective_capability() -> None:
    req = parse_requirements("Design a 1000mm F/10 Cassegrain reflective telescope")

    assert req.lens_type == "cassegrain"
    assert req.requested_capabilities == ["reflective"]
    assert req.capability_subtype == "cassegrain"
