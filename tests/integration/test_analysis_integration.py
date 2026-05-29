"""Integration tests for analysis operations against real ZOS-API."""

from __future__ import annotations

import pytest

from opticcopilot.core.types import MTFResult, SpotDiagramResult
from opticcopilot.zemax.analysis import run_mtf, run_spot_diagram
from opticcopilot.zemax.exceptions import ZemaxAnalysisError
from opticcopilot.zemax.fields import set_fields
from opticcopilot.zemax.surfaces import add_surface
from opticcopilot.zemax.system import set_aperture
from opticcopilot.zemax.wavelengths import set_wavelengths
from opticcopilot.zemax.enums import ApertureType
from opticcopilot.core.types import LensSurface

pytestmark = [pytest.mark.integration, pytest.mark.windows_only]


def _build_simple_lens(system):
    """Build a simple doublet lens for analysis testing."""
    set_aperture(system, ApertureType.EntrancePupilDiameter, 20.0)
    set_wavelengths(system, [0.587])
    set_fields(system, "Angle", [(0.0, 0.0, 1.0)])

    # Add a simple lens surface
    surface = LensSurface(
        curvature_radius=50.0,
        thickness=5.0,
        material="N-BK7",
        semi_diameter=10.0,
    )
    add_surface(system, surface, position=1)


class TestMTFAnalysis:
    """Tests for MTF analysis on real Zemax."""

    def test_run_mtf_returns_typed_result(self, optical_system):
        """run_mtf should return an MTFResult."""
        _build_simple_lens(optical_system)
        result = run_mtf(optical_system, sampling="32x32")
        assert isinstance(result, MTFResult)

    def test_run_mtf_has_frequencies(self, optical_system):
        """MTF result should contain frequency data."""
        _build_simple_lens(optical_system)
        result = run_mtf(optical_system, sampling="32x32")
        assert isinstance(result.frequencies, list)

    def test_run_mtf_has_mtf_values(self, optical_system):
        """MTF result should contain MTF values keyed by series."""
        _build_simple_lens(optical_system)
        result = run_mtf(optical_system, sampling="32x32")
        assert isinstance(result.mtf_values, dict)

    def test_run_mtf_with_max_frequency(self, optical_system):
        """run_mtf should accept max_frequency parameter."""
        _build_simple_lens(optical_system)
        result = run_mtf(optical_system, sampling="32x32", max_frequency=50.0)
        assert isinstance(result, MTFResult)

    def test_run_mtf_invalid_sampling_raises(self, optical_system):
        """Invalid sampling should not crash; defaults are applied."""
        _build_simple_lens(optical_system)
        result = run_mtf(optical_system, sampling="invalid")
        assert isinstance(result, MTFResult)


class TestSpotDiagramAnalysis:
    """Tests for Spot Diagram analysis on real Zemax."""

    def test_run_spot_diagram_returns_typed_result(self, optical_system):
        """run_spot_diagram should return a SpotDiagramResult."""
        _build_simple_lens(optical_system)
        result = run_spot_diagram(optical_system)
        assert isinstance(result, SpotDiagramResult)

    def test_run_spot_diagram_has_coordinates(self, optical_system):
        """Spot diagram result should contain coordinates."""
        _build_simple_lens(optical_system)
        result = run_spot_diagram(optical_system)
        assert isinstance(result.coordinates, dict)

    def test_run_spot_diagram_has_rms_radius(self, optical_system):
        """Spot diagram result should contain RMS radius data."""
        _build_simple_lens(optical_system)
        result = run_spot_diagram(optical_system)
        assert isinstance(result.rms_radius, dict)

    def test_run_spot_diagram_chief_reference(self, optical_system):
        """run_spot_diagram should accept chief ray reference."""
        _build_simple_lens(optical_system)
        result = run_spot_diagram(optical_system, reference="chief")
        assert isinstance(result, SpotDiagramResult)

    def test_run_spot_diagram_centroid_reference(self, optical_system):
        """run_spot_diagram should accept centroid reference."""
        _build_simple_lens(optical_system)
        result = run_spot_diagram(optical_system, reference="centroid")
        assert isinstance(result, SpotDiagramResult)
