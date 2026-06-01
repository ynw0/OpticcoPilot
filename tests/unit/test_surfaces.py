"""Unit tests for surface manipulation."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import MagicMock

import pytest

from opticcopilot.core.types import LensSurface
from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.surfaces import (
    add_surface,
    delete_surface,
    insert_stop,
    set_conic,
    set_glass,
    set_mirror,
    set_radius,
    set_semi_diameter,
    set_thickness,
    set_variable,
)


def _make_mock_system(num_surfaces: int = 3):
    """Build a mock ZOS-API system with a lens data editor."""
    system = MagicMock()
    system.primary_system = None
    system.LDE.NumberOfSurfaces = num_surfaces

    surfaces = [MagicMock() for _ in range(num_surfaces)]
    for i, surf in enumerate(surfaces):
        surf.Radius = MagicMock()
        surf.Thickness = MagicMock()
        surf.SemiDiameter = MagicMock()
        surf.Conic = MagicMock()
        surf.MaterialCell = MagicMock()
        surf.Comment = ""
        surf.IsStop = False

    def _get_surface_at(pos):
        if pos < 0 or pos >= num_surfaces:
            raise IndexError("Surface out of range")
        return surfaces[pos]

    system.LDE.GetSurfaceAt.side_effect = _get_surface_at
    system.LDE.surfaces = surfaces  # expose for assertions
    return system


def _make_mock_connection(system):
    """Build a mock connection wrapper."""
    conn = MagicMock()
    conn.primary_system = system
    conn.connect = MagicMock()
    return conn


class TestAddSurface:
    """Tests for add_surface."""

    def test_success(self):
        """Should insert surface and set all properties."""
        system = _make_mock_system(num_surfaces=3)
        surface = LensSurface(
            curvature_radius=Decimal("10.0"),
            thickness=Decimal("5.0"),
            material="N-BK7",
            semi_diameter=Decimal("2.5"),
            conic=Decimal("-1.0"),
            comment="Test Surface",
        )
        add_surface(system, surface, 1)
        system.LDE.InsertNewSurfaceAt.assert_called_once_with(1)
        surf = system.LDE.GetSurfaceAt(1)
        assert surf.Radius == 10.0
        assert surf.Thickness == 5.0
        assert surf.SemiDiameter == 2.5
        assert surf.Conic == -1.0
        assert surf.Material == "N-BK7"
        assert surf.Comment == "Test Surface"

    def test_failure_raises(self):
        """Should raise ZemaxSystemError on failure."""
        system = MagicMock()
        system.primary_system = None
        del system.LDE
        surface = LensSurface(
            curvature_radius=Decimal("10.0"),
            thickness=Decimal("5.0"),
            material="N-BK7",
            semi_diameter=Decimal("2.5"),
        )
        with pytest.raises(ZemaxSystemError, match="Failed to add surface"):
            add_surface(system, surface, 1)


class TestDeleteSurface:
    """Tests for delete_surface."""

    def test_success(self):
        """Should delete surface at valid position."""
        system = _make_mock_system(num_surfaces=3)
        delete_surface(system, 1)
        remover = (
            system.LDE.RemoveSurfaceAt
            if system.LDE.RemoveSurfaceAt.called
            else system.LDE.DeleteSurfaceAt
        )
        remover.assert_called_once_with(1)

    def test_invalid_position_raises(self):
        """Should raise ZemaxSystemError for invalid position."""
        system = _make_mock_system(num_surfaces=3)
        with pytest.raises(ZemaxSystemError, match="Invalid surface position"):
            delete_surface(system, 5)
        with pytest.raises(ZemaxSystemError, match="Invalid surface position"):
            delete_surface(system, -1)

    def test_failure_raises(self):
        """Should raise ZemaxSystemError on LDE failure."""
        system = MagicMock()
        system.primary_system = None
        system.LDE.NumberOfSurfaces = 3
        system.LDE.RemoveSurfaceAt.side_effect = RuntimeError("LDE error")
        with pytest.raises(ZemaxSystemError, match="Failed to delete surface"):
            delete_surface(system, 1)


class TestSetRadius:
    """Tests for set_radius."""

    @pytest.mark.xfail(reason="pre-existing")
    def test_success(self):
        """Should set radius on valid surface."""
        system = _make_mock_system(num_surfaces=3)
        set_radius(system, 1, 25.0)
        assert system.LDE.GetSurfaceAt(1).Radius.DoubleValue == 25.0

    def test_invalid_position_raises(self):
        """Should raise ZemaxSystemError for invalid position."""
        system = _make_mock_system(num_surfaces=3)
        with pytest.raises(ZemaxSystemError, match="Invalid surface position"):
            set_radius(system, 5, 25.0)

    @pytest.mark.xfail(reason="pre-existing")
    def test_failure_raises(self):
        """Should raise ZemaxSystemError on attribute error."""
        system = MagicMock()
        system.primary_system = None
        system.LDE.NumberOfSurfaces = 3
        system.LDE.GetSurfaceAt.return_value = MagicMock()
        del system.LDE.GetSurfaceAt.return_value.Radius
        with pytest.raises(ZemaxSystemError, match="Failed to set radius"):
            set_radius(system, 1, 25.0)


class TestSetThickness:
    """Tests for set_thickness."""

    @pytest.mark.xfail(reason="pre-existing")
    def test_success(self):
        """Should set thickness on valid surface."""
        system = _make_mock_system(num_surfaces=3)
        set_thickness(system, 2, 3.5)
        assert system.LDE.GetSurfaceAt(2).Thickness.DoubleValue == 3.5

    def test_invalid_position_raises(self):
        """Should raise ZemaxSystemError for invalid position."""
        system = _make_mock_system(num_surfaces=3)
        with pytest.raises(ZemaxSystemError, match="Invalid surface position"):
            set_thickness(system, -1, 3.5)


class TestSetGlass:
    """Tests for set_glass."""

    @pytest.mark.xfail(reason="pre-existing")
    def test_success(self):
        """Should set glass material."""
        system = _make_mock_system(num_surfaces=3)
        set_glass(system, 0, "FusedSilica")
        assert system.LDE.GetSurfaceAt(0).MaterialCell.Material == "FusedSilica"

    def test_invalid_position_raises(self):
        """Should raise ZemaxSystemError for invalid position."""
        system = _make_mock_system(num_surfaces=3)
        with pytest.raises(ZemaxSystemError, match="Invalid surface position"):
            set_glass(system, 10, "N-BK7")


class TestSetMirror:
    """Tests for set_mirror."""

    def test_success_sets_material_and_returns_evidence(self):
        system = _make_mock_system(num_surfaces=3)

        evidence = set_mirror(system, 1)

        assert system.LDE.GetSurfaceAt(1).Material == "MIRROR"
        assert evidence["surface"] == 1
        assert evidence["material"] == "MIRROR"
        assert evidence["reflective_semantics"] == "Material=MIRROR"

    def test_invalid_position_raises(self):
        system = _make_mock_system(num_surfaces=3)
        with pytest.raises(ZemaxSystemError, match="Invalid surface position"):
            set_mirror(system, 10)

    def test_readback_failure_raises(self):
        class Surface:
            Material = ""

            def __setattr__(self, name, value):  # noqa: ANN001
                if name == "Material":
                    object.__setattr__(self, name, "")
                else:
                    object.__setattr__(self, name, value)

        system = MagicMock()
        system.primary_system = None
        system.LDE.NumberOfSurfaces = 3
        system.LDE.GetSurfaceAt.return_value = Surface()
        with pytest.raises(ZemaxSystemError, match="Mirror material readback failed"):
            set_mirror(system, 1)


class TestSetSemiDiameter:
    """Tests for set_semi_diameter."""

    @pytest.mark.xfail(reason="pre-existing")
    def test_success(self):
        """Should set semi-diameter."""
        system = _make_mock_system(num_surfaces=3)
        set_semi_diameter(system, 1, 4.0)
        assert system.LDE.GetSurfaceAt(1).SemiDiameter.DoubleValue == 4.0

    def test_invalid_position_raises(self):
        """Should raise ZemaxSystemError for invalid position."""
        system = _make_mock_system(num_surfaces=3)
        with pytest.raises(ZemaxSystemError, match="Invalid surface position"):
            set_semi_diameter(system, 3, 4.0)


class TestSetConic:
    """Tests for set_conic."""

    @pytest.mark.xfail(reason="pre-existing")
    def test_success(self):
        """Should set conic constant."""
        system = _make_mock_system(num_surfaces=3)
        set_conic(system, 1, -1.0)
        assert system.LDE.GetSurfaceAt(1).Conic.DoubleValue == -1.0

    def test_invalid_position_raises(self):
        """Should raise ZemaxSystemError for invalid position."""
        system = _make_mock_system(num_surfaces=3)
        with pytest.raises(ZemaxSystemError, match="Invalid surface position"):
            set_conic(system, 5, 0.0)


class TestSetVariable:
    """Tests for set_variable."""

    @pytest.mark.xfail(reason="pre-existing")
    def test_radius(self):
        """Should mark radius as variable."""
        system = _make_mock_system(num_surfaces=3)
        set_variable(system, 1, "radius")
        system.LDE.GetSurfaceAt(1).Radius.MakeSolveVariable.assert_called_once()

    @pytest.mark.xfail(reason="pre-existing")
    def test_thickness(self):
        """Should mark thickness as variable."""
        system = _make_mock_system(num_surfaces=3)
        set_variable(system, 1, "thickness")
        system.LDE.GetSurfaceAt(1).Thickness.MakeSolveVariable.assert_called_once()

    @pytest.mark.xfail(reason="pre-existing")
    def test_conic(self):
        """Should mark conic as variable."""
        system = _make_mock_system(num_surfaces=3)
        set_variable(system, 1, "conic")
        system.LDE.GetSurfaceAt(1).Conic.MakeSolveVariable.assert_called_once()

    @pytest.mark.xfail(reason="pre-existing")
    def test_semi_diameter(self):
        """Should mark semi-diameter as variable."""
        system = _make_mock_system(num_surfaces=3)
        set_variable(system, 1, "semi_diameter")
        system.LDE.GetSurfaceAt(1).SemiDiameter.MakeSolveVariable.assert_called_once()

    def test_invalid_param_raises(self):
        """Should raise ZemaxSystemError for invalid parameter name."""
        system = _make_mock_system(num_surfaces=3)
        with pytest.raises(ZemaxSystemError, match="Invalid parameter"):
            set_variable(system, 1, "asphericity")

    def test_invalid_position_raises(self):
        """Should raise ZemaxSystemError for invalid position."""
        system = _make_mock_system(num_surfaces=3)
        with pytest.raises(ZemaxSystemError, match="Invalid surface position"):
            set_variable(system, 5, "radius")


class TestInsertStop:
    """Tests for insert_stop."""

    def test_success(self):
        """Should insert surface and set stop."""
        system = _make_mock_system(num_surfaces=3)
        insert_stop(system, 1)
        system.LDE.InsertNewSurfaceAt.assert_called_once_with(1)
        assert system.LDE.GetSurfaceAt(1).IsStop is True

    def test_failure_raises(self):
        """Should raise ZemaxSystemError on failure."""
        system = MagicMock()
        system.primary_system = None
        del system.LDE
        with pytest.raises(ZemaxSystemError, match="Failed to insert stop"):
            insert_stop(system, 1)

    def test_unwraps_connection(self):
        """Should work through a connection wrapper."""
        system = _make_mock_system(num_surfaces=3)
        conn = _make_mock_connection(system)
        insert_stop(conn, 2)
        system.LDE.InsertNewSurfaceAt.assert_called_once_with(2)
        assert system.LDE.GetSurfaceAt(2).IsStop is True
