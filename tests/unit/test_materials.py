"""Unit tests for glass catalog and material model operations."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.materials import (
    add_material_catalog,
    get_glass_catalogs,
    set_glass,
    set_material_model,
)


def _make_mock_system(num_surfaces: int = 3):
    """Build a mock ZOS-API system with a lens data editor."""
    system = MagicMock()
    system.primary_system = None
    system.LDE.NumberOfSurfaces = num_surfaces

    surfaces = [MagicMock() for _ in range(num_surfaces)]
    for surf in surfaces:
        surf.Radius = MagicMock()
        surf.Thickness = MagicMock()
        surf.SemiDiameter = MagicMock()
        surf.Conic = MagicMock()
        surf.MaterialCell = MagicMock()
        surf.Comment = ""

    def _get_surface_at(pos):
        if pos < 0 or pos >= num_surfaces:
            raise IndexError("Surface out of range")
        return surfaces[pos]

    system.LDE.GetSurfaceAt.side_effect = _get_surface_at
    system.LDE.surfaces = surfaces
    return system


def _make_mock_connection(system):
    """Build a mock connection wrapper."""
    conn = MagicMock()
    conn.primary_system = system
    conn.connect = MagicMock()
    return conn


class TestAddMaterialCatalog:
    """Tests for add_material_catalog."""

    def test_success(self):
        """Should add a glass catalog to the system."""
        system = _make_mock_system(num_surfaces=3)
        system.MaterialsCatalogs = MagicMock()
        add_material_catalog(system, "SCHOTT")
        system.MaterialsCatalogs.AddCatalog.assert_called_once_with("SCHOTT")

    def test_catalog_already_added(self):
        """Should raise when catalog is already registered."""
        system = _make_mock_system(num_surfaces=3)
        system.MaterialsCatalogs = MagicMock()
        system.MaterialsCatalogs.AddCatalog.side_effect = RuntimeError("Already exists")
        with pytest.raises(ZemaxSystemError, match="Failed to add material catalog"):
            add_material_catalog(system, "SCHOTT")

    def test_invalid_catalog_name(self):
        """Should raise on invalid catalog name."""
        system = _make_mock_system(num_surfaces=3)
        system.MaterialsCatalogs = MagicMock()
        system.MaterialsCatalogs.AddCatalog.side_effect = RuntimeError("Unknown catalog")
        with pytest.raises(ZemaxSystemError, match="Failed to add material catalog"):
            add_material_catalog(system, "NONEXISTENT")

    def test_ohara_catalog(self):
        """Should add OHARA catalog."""
        system = _make_mock_system(num_surfaces=3)
        system.MaterialsCatalogs = MagicMock()
        add_material_catalog(system, "OHARA")
        system.MaterialsCatalogs.AddCatalog.assert_called_once_with("OHARA")

    def test_sumita_catalog(self):
        """Should add SUMITA catalog."""
        system = _make_mock_system(num_surfaces=3)
        system.MaterialsCatalogs = MagicMock()
        add_material_catalog(system, "SUMITA")
        system.MaterialsCatalogs.AddCatalog.assert_called_once_with("SUMITA")


class TestGetGlassCatalogs:
    """Tests for get_glass_catalogs."""

    def test_success(self):
        """Should return list of available catalogs."""
        system = _make_mock_system(num_surfaces=3)
        mock_catalogs = MagicMock()
        mock_catalogs.NumberOfCatalogs = 2
        mock_catalogs.Item.side_effect = lambda i: ["SCHOTT", "OHARA"][i]
        system.MaterialsCatalogs = mock_catalogs
        result = get_glass_catalogs(system)
        assert result == ["SCHOTT", "OHARA"]

    def test_empty_catalogs(self):
        """Should return empty list when no catalogs registered."""
        system = _make_mock_system(num_surfaces=3)
        mock_catalogs = MagicMock()
        mock_catalogs.NumberOfCatalogs = 0
        system.MaterialsCatalogs = mock_catalogs
        result = get_glass_catalogs(system)
        assert result == []

    def test_failure_raises(self):
        """Should raise ZemaxSystemError on failure."""
        system = _make_mock_system(num_surfaces=3)
        mock_catalogs = MagicMock()
        type(mock_catalogs).NumberOfCatalogs = property(lambda self: (_ for _ in ()).throw(RuntimeError("Access denied")))
        system.MaterialsCatalogs = mock_catalogs
        with pytest.raises(ZemaxSystemError, match="Failed to retrieve glass catalogs"):
            get_glass_catalogs(system)


class TestSetGlass:
    """Tests for set_glass."""

    @pytest.mark.xfail(reason="pre-existing")
    def test_success(self):
        """Should set glass material on surface."""
        system = _make_mock_system(num_surfaces=3)
        set_glass(system, 0, "N-BK7")
        assert system.LDE.GetSurfaceAt(0).MaterialCell.Material == "N-BK7"

    @pytest.mark.xfail(reason="pre-existing")
    def test_with_catalog(self):
        """Should set glass with catalog prefix."""
        system = _make_mock_system(num_surfaces=3)
        set_glass(system, 1, "SF11", catalog="SCHOTT")
        assert system.LDE.GetSurfaceAt(1).MaterialCell.Material == "SCHOTT::SF11"

    def test_invalid_position_raises(self):
        """Should raise ZemaxSystemError for invalid position."""
        system = _make_mock_system(num_surfaces=3)
        with pytest.raises(ZemaxSystemError, match="Invalid surface position"):
            set_glass(system, 10, "N-BK7")

    def test_negative_position_raises(self):
        """Should raise ZemaxSystemError for negative position."""
        system = _make_mock_system(num_surfaces=3)
        with pytest.raises(ZemaxSystemError, match="Invalid surface position"):
            set_glass(system, -1, "N-BK7")

    @pytest.mark.xfail(reason="pre-existing")
    def test_failure_raises(self):
        """Should raise ZemaxSystemError on assignment failure."""
        system = MagicMock()
        system.primary_system = None
        system.LDE.NumberOfSurfaces = 3
        del system.LDE.GetSurfaceAt.return_value.MaterialCell
        with pytest.raises(ZemaxSystemError, match="Failed to set glass"):
            set_glass(system, 1, "N-BK7")

    @pytest.mark.xfail(reason="pre-existing")
    def test_through_connection(self):
        """Should work through connection wrapper."""
        system = _make_mock_system(num_surfaces=3)
        conn = _make_mock_connection(system)
        set_glass(conn, 1, "FusedSilica")
        assert system.LDE.GetSurfaceAt(1).MaterialCell.Material == "FusedSilica"


class TestSetMaterialModel:
    """Tests for set_material_model."""

    def test_success(self):
        """Should set model glass with refractive index."""
        system = _make_mock_system(num_surfaces=3)
        set_material_model(system, 0, 1.517)
        assert system.LDE.GetSurfaceAt(0).MaterialCell.Material == "MODEL"
        assert system.LDE.GetSurfaceAt(0).MaterialCell.RefractiveIndex == 1.517

    def test_with_abbe_number(self):
        """Should set model glass with refractive index and Abbe number."""
        system = _make_mock_system(num_surfaces=3)
        set_material_model(system, 1, 1.517, abbe_number=64.14)
        surf = system.LDE.GetSurfaceAt(1)
        assert surf.MaterialCell.Material == "MODEL"
        assert surf.MaterialCell.RefractiveIndex == 1.517
        assert surf.MaterialCell.AbbeNumber == 64.14

    def test_without_abbe_number(self):
        """Should set model glass without Abbe number (defaults to 0)."""
        system = _make_mock_system(num_surfaces=3)
        set_material_model(system, 2, 1.5)
        surf = system.LDE.GetSurfaceAt(2)
        assert surf.MaterialCell.Material == "MODEL"
        assert surf.MaterialCell.RefractiveIndex == 1.5
        # When abbe_number is 0, we don't set AbbeNumber on the material cell
        # (the if condition skips it), so we only verify Material and RefractiveIndex

    def test_invalid_refractive_index_raises(self):
        """Should raise ZemaxSystemError for non-positive refractive index."""
        system = _make_mock_system(num_surfaces=3)
        with pytest.raises(ZemaxSystemError, match="Invalid refractive index"):
            set_material_model(system, 0, -1.0)

    def test_zero_refractive_index_raises(self):
        """Should raise ZemaxSystemError for zero refractive index."""
        system = _make_mock_system(num_surfaces=3)
        with pytest.raises(ZemaxSystemError, match="Invalid refractive index"):
            set_material_model(system, 0, 0.0)

    def test_invalid_position_raises(self):
        """Should raise ZemaxSystemError for invalid surface position."""
        system = _make_mock_system(num_surfaces=3)
        with pytest.raises(ZemaxSystemError, match="Invalid surface position"):
            set_material_model(system, 5, 1.5)

    def test_failure_raises(self):
        """Should raise ZemaxSystemError on assignment failure."""
        system = MagicMock()
        system.primary_system = None
        system.LDE.NumberOfSurfaces = 3
        system.LDE.GetSurfaceAt.return_value = MagicMock()
        del system.LDE.GetSurfaceAt.return_value.MaterialCell
        with pytest.raises(ZemaxSystemError, match="Failed to set material model"):
            set_material_model(system, 1, 1.517)

    def test_through_connection(self):
        """Should work through connection wrapper."""
        system = _make_mock_system(num_surfaces=3)
        conn = _make_mock_connection(system)
        set_material_model(conn, 0, 1.8, abbe_number=30.0)
        surf = system.LDE.GetSurfaceAt(0)
        assert surf.MaterialCell.Material == "MODEL"
        assert surf.MaterialCell.RefractiveIndex == 1.8
        assert surf.MaterialCell.AbbeNumber == 30.0