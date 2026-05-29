"""Unit tests for wavelength configuration."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.wavelengths import (
    add_wavelength,
    set_wavelength_preset,
    set_wavelengths,
)


def _make_mock_system(num_wavelengths: int = 0):
    """Build a mock ZOS-API system object."""
    system = MagicMock()
    system.primary_system = None
    system.SystemData.Wavelengths.NumberOfWavelengths = num_wavelengths
    _wl_cache: dict[int, MagicMock] = {}

    def _get_wavelength(i):
        if i not in _wl_cache:
            _wl_cache[i] = MagicMock()
        return _wl_cache[i]

    system.SystemData.Wavelengths.GetWavelength.side_effect = _get_wavelength
    return system


def _make_mock_connection(system):
    """Build a mock connection wrapper."""
    conn = MagicMock()
    conn.primary_system = system
    conn.connect = MagicMock()
    return conn


class TestSetWavelengths:
    """Tests for set_wavelengths."""

    def test_success(self):
        """Should set wavelengths and weights."""
        system = _make_mock_system()
        wavelengths = [0.486, 0.587, 0.656]
        set_wavelengths(system, wavelengths)

        assert system.SystemData.Wavelengths.NumberOfWavelengths == 3
        for i, wl in enumerate(wavelengths):
            w = system.SystemData.Wavelengths.GetWavelength(i)
            assert w.Wavelength == wl
            assert w.Weight == 1.0

    def test_empty_list_raises(self):
        """Should raise ZemaxSystemError for empty wavelengths list."""
        system = _make_mock_system()
        with pytest.raises(ZemaxSystemError, match="wavelengths list cannot be empty"):
            set_wavelengths(system, [])

    def test_failure_raises(self):
        """Should raise ZemaxSystemError on ZOS-API failure."""
        system = MagicMock()
        system.primary_system = None
        del system.SystemData
        with pytest.raises(ZemaxSystemError, match="Failed to set wavelengths"):
            set_wavelengths(system, [0.55])

    def test_unwraps_connection(self):
        """Should unwrap connection wrapper."""
        system = _make_mock_system()
        conn = _make_mock_connection(system)
        set_wavelengths(conn, [0.55])
        assert system.SystemData.Wavelengths.NumberOfWavelengths == 1


class TestSetWavelengthPreset:
    """Tests for set_wavelength_preset."""

    def test_d_line(self):
        """Should set d-line preset."""
        system = _make_mock_system()
        set_wavelength_preset(system, "d-line")
        assert system.SystemData.Wavelengths.NumberOfWavelengths == 1
        w = system.SystemData.Wavelengths.GetWavelength(0)
        assert w.Wavelength == pytest.approx(0.58756180)

    def test_f_line(self):
        """Should set F-line preset."""
        system = _make_mock_system()
        set_wavelength_preset(system, "F-line")
        assert system.SystemData.Wavelengths.NumberOfWavelengths == 1
        w = system.SystemData.Wavelengths.GetWavelength(0)
        assert w.Wavelength == pytest.approx(0.48613270)

    def test_c_line(self):
        """Should set C-line preset."""
        system = _make_mock_system()
        set_wavelength_preset(system, "C-line")
        assert system.SystemData.Wavelengths.NumberOfWavelengths == 1
        w = system.SystemData.Wavelengths.GetWavelength(0)
        assert w.Wavelength == pytest.approx(0.65627250)

    def test_unknown_preset_raises(self):
        """Should raise ZemaxSystemError for unknown preset."""
        system = _make_mock_system()
        with pytest.raises(ZemaxSystemError, match="Unknown wavelength preset"):
            set_wavelength_preset(system, "x-line")

    def test_case_insensitive(self):
        """Should accept presets case-insensitively."""
        system = _make_mock_system()
        set_wavelength_preset(system, "D-LINE")
        w = system.SystemData.Wavelengths.GetWavelength(0)
        assert w.Wavelength == pytest.approx(0.58756180)


class TestAddWavelength:
    """Tests for add_wavelength."""

    def test_success(self):
        """Should append a wavelength with default weight."""
        system = _make_mock_system(num_wavelengths=2)
        add_wavelength(system, 0.55)
        assert system.SystemData.Wavelengths.NumberOfWavelengths == 3
        w = system.SystemData.Wavelengths.GetWavelength(2)
        assert w.Wavelength == 0.55
        assert w.Weight == 1.0

    def test_with_custom_weight(self):
        """Should append a wavelength with custom weight."""
        system = _make_mock_system(num_wavelengths=1)
        add_wavelength(system, 0.65, weight=0.5)
        assert system.SystemData.Wavelengths.NumberOfWavelengths == 2
        w = system.SystemData.Wavelengths.GetWavelength(1)
        assert w.Wavelength == 0.65
        assert w.Weight == 0.5

    def test_failure_raises(self):
        """Should raise ZemaxSystemError on ZOS-API failure."""
        system = MagicMock()
        system.primary_system = None
        del system.SystemData
        with pytest.raises(ZemaxSystemError, match="Failed to add wavelength"):
            add_wavelength(system, 0.55)

    def test_unwraps_connection(self):
        """Should unwrap connection wrapper."""
        system = _make_mock_system(num_wavelengths=0)
        conn = _make_mock_connection(system)
        add_wavelength(conn, 0.55, weight=2.0)
        assert system.SystemData.Wavelengths.NumberOfWavelengths == 1
        w = system.SystemData.Wavelengths.GetWavelength(0)
        assert w.Weight == 2.0
