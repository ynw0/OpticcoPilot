"""Integration tests for system-level operations against real ZOS-API."""

from __future__ import annotations

import pytest

from opticcopilot.core.types import LensSurface
from opticcopilot.zemax.enums import ApertureType
from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.fields import make_equal_area_fields, set_fields
from opticcopilot.zemax.surfaces import (
    add_surface,
    delete_surface,
    set_conic,
    set_glass,
    set_radius,
    set_semi_diameter,
    set_thickness,
    set_variable,
)
from opticcopilot.zemax.system import (
    get_system_data,
    set_aperture,
    set_system_title,
    set_units,
)
from opticcopilot.zemax.wavelengths import set_wavelengths

pytestmark = [pytest.mark.integration, pytest.mark.windows_only]


class TestSystemCreation:
    """Tests for creating and configuring a new optical system."""

    def test_system_created(self, optical_system):
        """optical_system fixture should provide a valid system."""
        assert optical_system is not None

    def test_set_system_title(self, optical_system):
        """Should set the system title."""
        set_system_title(optical_system, "Integration Test Lens")
        data = get_system_data(optical_system)
        assert data["aperture"] is not None

    def test_set_units_mm(self, optical_system):
        """Should set units to mm."""
        set_units(optical_system, "mm")

    def test_set_units_inches(self, optical_system):
        """Should set units to inches."""
        set_units(optical_system, "inches")


class TestApertureConfiguration:
    """Tests for aperture setting."""

    def test_set_entrance_pupil_diameter(self, optical_system):
        """Should set Entrance Pupil Diameter aperture."""
        set_aperture(optical_system, ApertureType.EntrancePupilDiameter, 25.0)
        data = get_system_data(optical_system)
        assert data["aperture"]["type"] == "EntrancePupilDiameter"
        assert data["aperture"]["value"] == 25.0

    def test_set_float_by_stop_size(self, optical_system):
        """Should set Float By Stop Size aperture."""
        set_aperture(optical_system, ApertureType.FloatByStopSize, 0.0)
        data = get_system_data(optical_system)
        assert data["aperture"]["type"] == "FloatByStopSize"


class TestFieldConfiguration:
    """Tests for field configuration."""

    def test_set_fields(self, optical_system):
        """Should configure multiple field points."""
        fields = [
            (0.0, 0.0, 1.0),
            (0.0, 5.0, 1.0),
            (0.0, 10.0, 1.0),
        ]
        set_fields(optical_system, "Angle", fields)
        data = get_system_data(optical_system)
        assert data["fields"]["number_of_fields"] == 3
        assert data["fields"]["field_type"] == "Angle"

    def test_make_equal_area_fields(self, optical_system):
        """Should create equal-area field points."""
        make_equal_area_fields(optical_system, num_fields=5, max_angle=15.0)
        data = get_system_data(optical_system)
        assert data["fields"]["number_of_fields"] == 5


class TestWavelengthConfiguration:
    """Tests for wavelength configuration."""

    def test_set_wavelengths(self, optical_system):
        """Should configure multiple wavelengths."""
        wavelengths = [0.486, 0.587, 0.656]
        set_wavelengths(optical_system, wavelengths)
        data = get_system_data(optical_system)
        assert data["wavelengths"]["number_of_wavelengths"] == 3
        assert data["wavelengths"]["primary_wavelength"] == 0.486


class TestSurfaceOperations:
    """Tests for surface CRUD operations."""

    def test_add_surface(self, optical_system):
        """Should add a new surface to the system."""
        surface = LensSurface(
            curvature_radius=50.0,
            thickness=5.0,
            material="N-BK7",
            semi_diameter=10.0,
        )
        add_surface(optical_system, surface, position=1)
        data = get_system_data(optical_system)
        assert data is not None

    def test_set_radius(self, optical_system):
        """Should set the radius of curvature for a surface."""
        surface = LensSurface(
            curvature_radius=50.0,
            thickness=5.0,
            material="N-BK7",
            semi_diameter=10.0,
        )
        add_surface(optical_system, surface, position=1)
        set_radius(optical_system, position=1, radius=100.0)

    def test_set_thickness(self, optical_system):
        """Should set the thickness for a surface."""
        surface = LensSurface(
            curvature_radius=50.0,
            thickness=5.0,
            material="N-BK7",
            semi_diameter=10.0,
        )
        add_surface(optical_system, surface, position=1)
        set_thickness(optical_system, position=1, thickness=10.0)

    def test_set_glass(self, optical_system):
        """Should set the glass material for a surface."""
        surface = LensSurface(
            curvature_radius=50.0,
            thickness=5.0,
            material="N-BK7",
            semi_diameter=10.0,
        )
        add_surface(optical_system, surface, position=1)
        set_glass(optical_system, position=1, glass_name="SF11")

    def test_set_semi_diameter(self, optical_system):
        """Should set the semi-diameter for a surface."""
        surface = LensSurface(
            curvature_radius=50.0,
            thickness=5.0,
            material="N-BK7",
            semi_diameter=10.0,
        )
        add_surface(optical_system, surface, position=1)
        set_semi_diameter(optical_system, position=1, value=15.0)

    def test_set_conic(self, optical_system):
        """Should set the conic constant for a surface."""
        surface = LensSurface(
            curvature_radius=50.0,
            thickness=5.0,
            material="N-BK7",
            semi_diameter=10.0,
        )
        add_surface(optical_system, surface, position=1)
        set_conic(optical_system, position=1, value=-1.0)

    def test_set_variable(self, optical_system):
        """Should mark a surface parameter as variable."""
        surface = LensSurface(
            curvature_radius=50.0,
            thickness=5.0,
            material="N-BK7",
            semi_diameter=10.0,
        )
        add_surface(optical_system, surface, position=1)
        set_variable(optical_system, position=1, param="radius")

    def test_delete_surface(self, optical_system):
        """Should delete a surface from the system."""
        surface = LensSurface(
            curvature_radius=50.0,
            thickness=5.0,
            material="N-BK7",
            semi_diameter=10.0,
        )
        add_surface(optical_system, surface, position=1)
        delete_surface(optical_system, position=1)

    def test_delete_surface_invalid_position_raises(self, optical_system):
        """Deleting an invalid surface position should raise."""
        with pytest.raises(ZemaxSystemError):
            delete_surface(optical_system, position=999)
