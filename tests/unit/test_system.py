"""Unit tests for system-level Zemax operations."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from opticcopilot.zemax.enums import ApertureType
from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.system import (
    get_system_data,
    set_aperture,
    set_system_title,
    set_units,
    set_wavelength_preset,
)


def _make_mock_system():
    """Build a mock ZOS-API system object."""
    system = MagicMock()
    system.primary_system = None
    system.SystemData.Aperture.Type = "EntrancePupilDiameter"
    system.SystemData.Aperture.ApertureType = "EntrancePupilDiameter"
    system.SystemData.Aperture.ApertureValue = 10.0
    system.SystemData.Title = "Test Lens"
    system.SystemData.TitleNotes = None
    system.SystemData.Units = "MM"
    system.SystemData.Fields.NumberOfFields = 2
    system.SystemData.Fields.GetFieldType.return_value = "Angle"
    system.SystemData.Wavelengths.NumberOfWavelengths = 1
    wl_mock = MagicMock()
    wl_mock.Wavelength = 0.55
    system.SystemData.Wavelengths.GetWavelength.return_value = wl_mock
    return system


def _make_mock_connection(system):
    """Build a mock connection wrapper around a system."""
    conn = MagicMock()
    conn.primary_system = system
    conn.connect = MagicMock()
    return conn


class TestGetSystemData:
    """Tests for get_system_data."""

    def test_success(self):
        """Should return a summary dict on success."""
        system = _make_mock_system()
        result = get_system_data(system)
        assert result["aperture"]["type"] == "EntrancePupilDiameter"
        assert result["aperture"]["value"] == 10.0
        assert result["fields"]["number_of_fields"] == 2
        assert result["wavelengths"]["number_of_wavelengths"] == 1
        assert result["wavelengths"]["primary_wavelength"] == 0.55

    def test_unwraps_connection(self):
        """Should unwrap a connection wrapper to reach the system."""
        system = _make_mock_system()
        conn = _make_mock_connection(system)
        result = get_system_data(conn)
        assert result["aperture"]["value"] == 10.0

    def test_failure_raises(self):
        """Should raise ZemaxSystemError when SystemData is missing."""
        system = MagicMock()
        system.primary_system = None
        del system.SystemData
        with pytest.raises(ZemaxSystemError, match="Failed to get system data"):
            get_system_data(system)


class TestSetAperture:
    """Tests for set_aperture."""

    def test_success(self):
        """Should set aperture type and value."""
        system = _make_mock_system()
        set_aperture(system, ApertureType.EntrancePupilDiameter, 25.0)
        assert system.SystemData.Aperture.Type == "EntrancePupilDiameter"
        assert system.SystemData.Aperture.ApertureValue == 25.0

    def test_failure_raises(self):
        """Should raise ZemaxSystemError on failure."""
        system = MagicMock()
        system.primary_system = None
        del system.SystemData
        with pytest.raises(ZemaxSystemError, match="Failed to set aperture"):
            set_aperture(system, ApertureType.FloatByStopSize, 0.0)


class TestSetSystemTitle:
    """Tests for set_system_title."""

    def test_success(self):
        """Should set the system title."""
        system = _make_mock_system()
        set_system_title(system, "New Title")
        assert system.SystemData.Title == "New Title"

    def test_failure_raises(self):
        """Should raise ZemaxSystemError on failure."""
        system = MagicMock()
        system.primary_system = None
        del system.SystemData
        with pytest.raises(ZemaxSystemError, match="Failed to set system title"):
            set_system_title(system, "Fail")


class TestSetUnits:
    """Tests for set_units."""

    def test_success_mm(self):
        """Should set units to mm."""
        system = _make_mock_system()
        set_units(system, "mm")
        assert system.SystemData.Units == "Mm"  # fallback string capitalized

    def test_success_cm(self):
        """Should set units to cm."""
        system = _make_mock_system()
        set_units(system, "cm")
        assert system.SystemData.Units == "Cm"

    def test_success_inches(self):
        """Should set units to inches."""
        system = _make_mock_system()
        set_units(system, "inches")
        assert system.SystemData.Units == "Inches"

    def test_success_meters(self):
        """Should set units to meters."""
        system = _make_mock_system()
        set_units(system, "meters")
        assert system.SystemData.Units == "Meters"

    def test_invalid_units_raises(self):
        """Should raise ZemaxSystemError for invalid units."""
        system = _make_mock_system()
        with pytest.raises(ZemaxSystemError, match="Invalid units"):
            set_units(system, "feet")

    def test_failure_raises(self):
        """Should raise ZemaxSystemError on ZOS-API failure."""
        system = MagicMock()
        system.primary_system = None
        del system.SystemData
        with pytest.raises(ZemaxSystemError, match="Failed to set units"):
            set_units(system, "mm")

    def test_uses_zosapi_enum_on_windows(self):
        """Should map to real ZOS-API enum when available."""
        mock_enum = MagicMock()
        mock_enum.MM = "REAL_MM"
        mock_zosapi = MagicMock()
        mock_zosapi.SystemData.ZemaxUnits = mock_enum
        mock_modules = {"ZOSAPI": mock_zosapi}
        system = _make_mock_system()
        with patch.dict("sys.modules", mock_modules, clear=False):
            set_units(system, "mm")
        assert system.SystemData.Units == "REAL_MM"


class TestSetWavelengthPreset:
    def test_visible_preset_uses_standard_fdc_wavelengths(self):
        system = _make_mock_system()

        set_wavelength_preset(system, "visible")

        first = system.SystemData.Wavelengths.GetWavelength.return_value
        assert first.Wavelength == pytest.approx(0.48613270)
        system.SystemData.Wavelengths.AddWavelength.assert_any_call(0.58756180, 1.0)
        system.SystemData.Wavelengths.AddWavelength.assert_any_call(0.65627250, 1.0)

    def test_unknown_wavelength_preset_raises(self):
        system = _make_mock_system()

        with pytest.raises(ZemaxSystemError, match="Unknown wavelength preset"):
            set_wavelength_preset(system, "bad-preset")
