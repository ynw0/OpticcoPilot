"""Unit tests for Zemax result parsers."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from opticcopilot.core.types import MTFResult, SpotDiagramResult
from opticcopilot.zemax.parsers import (
    parse_cra,
    parse_distortion,
    parse_efl,
    parse_f_number,
    parse_image_height,
    parse_mtf_data,
    parse_rms_spot,
    parse_ttl,
)


def _make_mock_system():
    """Build a mock ZOS-API system object."""
    system = MagicMock()
    system.primary_system = None
    system.SystemData.EffectiveFocalLength = 25.0
    system.SystemData.TotalTrackLength = 8.5
    system.SystemData.Aperture.Type = "EntrancePupilDiameter"
    system.SystemData.Aperture.ApertureValue = 10.0
    return system


def _make_mock_connection(system):
    """Build a mock connection wrapper around a system."""
    conn = MagicMock()
    conn.primary_system = system
    conn.connect = MagicMock()
    return conn


class TestParseEFL:
    """Tests for parse_efl."""

    def test_success(self):
        system = _make_mock_system()
        result = parse_efl(system)
        assert result == 25.0

    def test_unwraps_connection(self):
        system = _make_mock_system()
        conn = _make_mock_connection(system)
        result = parse_efl(conn)
        assert result == 25.0

    def test_missing_returns_none(self):
        system = MagicMock()
        system.primary_system = None
        del system.SystemData.EffectiveFocalLength
        result = parse_efl(system)
        assert result is None

    def test_none_value_returns_none(self):
        system = MagicMock()
        system.primary_system = None
        system.SystemData.EffectiveFocalLength = None
        result = parse_efl(system)
        assert result is None


class TestParseFNumber:
    """Tests for parse_f_number."""

    def test_from_fnumber_aperture(self):
        system = _make_mock_system()
        system.SystemData.Aperture.Type = "FloatByImageSpaceFNumber"
        system.SystemData.Aperture.ApertureValue = 2.8
        result = parse_f_number(system)
        assert result == 2.8

    def test_calculated_from_efl_epd(self):
        system = _make_mock_system()
        system.SystemData.EffectiveFocalLength = 50.0
        system.SystemData.Aperture.Type = "EntrancePupilDiameter"
        system.SystemData.Aperture.ApertureValue = 25.0
        result = parse_f_number(system)
        assert result == 2.0

    def test_unwraps_connection(self):
        system = _make_mock_system()
        system.SystemData.Aperture.Type = "FloatByImageSpaceFNumber"
        system.SystemData.Aperture.ApertureValue = 4.0
        conn = _make_mock_connection(system)
        result = parse_f_number(conn)
        assert result == 4.0

    def test_missing_returns_none(self):
        system = MagicMock()
        system.primary_system = None
        del system.SystemData
        result = parse_f_number(system)
        assert result is None

    def test_zero_epd_returns_none(self):
        system = _make_mock_system()
        system.SystemData.EffectiveFocalLength = 50.0
        system.SystemData.Aperture.ApertureValue = 0.0
        result = parse_f_number(system)
        assert result is None


class TestParseTTL:
    """Tests for parse_ttl."""

    def test_success(self):
        system = _make_mock_system()
        result = parse_ttl(system)
        assert result == 8.5

    def test_unwraps_connection(self):
        system = _make_mock_system()
        conn = _make_mock_connection(system)
        result = parse_ttl(conn)
        assert result == 8.5

    def test_missing_returns_none(self):
        system = MagicMock()
        system.primary_system = None
        del system.SystemData.TotalTrackLength
        result = parse_ttl(system)
        assert result is None

    def test_none_value_returns_none(self):
        system = MagicMock()
        system.primary_system = None
        system.SystemData.TotalTrackLength = None
        result = parse_ttl(system)
        assert result is None


class TestParseRMSSpot:
    """Tests for parse_rms_spot."""

    def test_success(self):
        spot = SpotDiagramResult(
            analysis_type="SpotDiagram",
            data={},
            timestamp=datetime.now(timezone.utc),
            system_name="Test",
            coordinates={},
            rms_radius={"field_1": 0.015, "field_2": 0.025},
            geo_radius={},
            field_positions=[],
        )
        result = parse_rms_spot(spot)
        assert result == {"field_1": 0.015, "field_2": 0.025}

    def test_empty_returns_empty_dict(self):
        spot = SpotDiagramResult(
            analysis_type="SpotDiagram",
            data={},
            timestamp=datetime.now(timezone.utc),
            system_name="Empty",
            coordinates={},
            rms_radius={},
            geo_radius={},
            field_positions=[],
        )
        result = parse_rms_spot(spot)
        assert result == {}

    def test_with_mock_spot_result(self):
        mock_spot = MagicMock()
        mock_spot.rms_radius = {"f1": 0.1, "f2": 0.2}
        result = parse_rms_spot(mock_spot)
        assert result == {"f1": 0.1, "f2": 0.2}

    def test_missing_attribute_returns_empty(self):
        mock_spot = MagicMock()
        del mock_spot.rms_radius
        result = parse_rms_spot(mock_spot)
        assert result == {}


class TestParseMTFData:
    """Tests for parse_mtf_data."""

    def test_success(self):
        mtf = MTFResult(
            analysis_type="MTF",
            data={},
            timestamp=datetime.now(timezone.utc),
            system_name="Test",
            frequencies=[0.0, 10.0, 20.0],
            mtf_values={
                "Field 1 Tangential": [1.0, 0.9, 0.7],
                "Field 1 Sagittal": [1.0, 0.85, 0.65],
            },
            field_data={},
        )
        result = parse_mtf_data(mtf)
        assert "Field 1 Tangential" in result
        assert result["Field 1 Tangential"] == [1.0, 0.9, 0.7]

    def test_empty_returns_empty_dict(self):
        mtf = MTFResult(
            analysis_type="MTF",
            data={},
            timestamp=datetime.now(timezone.utc),
            system_name="Empty",
            frequencies=[],
            mtf_values={},
            field_data={},
        )
        result = parse_mtf_data(mtf)
        assert result == {}

    def test_with_mock_mtf_result(self):
        mock_mtf = MagicMock()
        mock_mtf.mtf_values = {"T": [1.0, 0.9], "S": [1.0, 0.85]}
        result = parse_mtf_data(mock_mtf)
        assert result == {"T": [1.0, 0.9], "S": [1.0, 0.85]}

    def test_missing_attribute_returns_empty(self):
        mock_mtf = MagicMock()
        del mock_mtf.mtf_values
        result = parse_mtf_data(mock_mtf)
        assert result == {}


class TestParseDistortion:
    """Tests for parse_distortion."""

    def test_success(self):
        system = MagicMock()
        system.primary_system = None
        field1 = MagicMock()
        field1.Description = "Field 1"
        field1.Distortion = 1.5
        field2 = MagicMock()
        field2.Description = "Field 2"
        field2.Distortion = -0.5
        system.SystemData.Fields.NumberOfFields = 2
        system.SystemData.Fields.GetField.side_effect = [field1, field2]
        result = parse_distortion(system)
        assert result == {"Field 1": 1.5, "Field 2": -0.5}

    def test_missing_fields_returns_empty(self):
        system = MagicMock()
        system.primary_system = None
        del system.SystemData.Fields
        result = parse_distortion(system)
        assert result == {}

    def test_no_distortion_attribute_skips_field(self):
        system = MagicMock()
        system.primary_system = None
        field1 = MagicMock()
        field1.Description = "Field 1"
        del field1.Distortion
        system.SystemData.Fields.NumberOfFields = 1
        system.SystemData.Fields.GetField.return_value = field1
        result = parse_distortion(system)
        assert result == {}

    def test_unwraps_connection(self):
        system = MagicMock()
        system.primary_system = None
        field1 = MagicMock()
        field1.Description = "On Axis"
        field1.Distortion = 0.0
        system.SystemData.Fields.NumberOfFields = 1
        system.SystemData.Fields.GetField.return_value = field1
        conn = _make_mock_connection(system)
        result = parse_distortion(conn)
        assert result == {"On Axis": 0.0}


class TestParseCRA:
    """Tests for parse_cra."""

    def test_success_with_chief_ray_angle(self):
        system = MagicMock()
        system.primary_system = None
        field1 = MagicMock()
        field1.ChiefRayAngle = 15.0
        field2 = MagicMock()
        field2.ChiefRayAngle = 20.0
        system.SystemData.Fields.NumberOfFields = 2
        system.SystemData.Fields.GetField.side_effect = [field1, field2]
        result = parse_cra(system)
        assert result == [15.0, 20.0]

    def test_fallback_to_xy(self):
        system = MagicMock()
        system.primary_system = None
        field1 = MagicMock()
        field1.X = 3.0
        field1.Y = 4.0
        del field1.ChiefRayAngle
        system.SystemData.Fields.NumberOfFields = 1
        system.SystemData.Fields.GetField.return_value = field1
        result = parse_cra(system)
        assert result == [5.0]

    def test_missing_fields_returns_empty(self):
        system = MagicMock()
        system.primary_system = None
        del system.SystemData.Fields
        result = parse_cra(system)
        assert result == []

    def test_unwraps_connection(self):
        system = MagicMock()
        system.primary_system = None
        field1 = MagicMock()
        field1.ChiefRayAngle = 10.0
        system.SystemData.Fields.NumberOfFields = 1
        system.SystemData.Fields.GetField.return_value = field1
        conn = _make_mock_connection(system)
        result = parse_cra(conn)
        assert result == [10.0]


class TestParseImageHeight:
    """Tests for parse_image_height."""

    def test_success(self):
        system = MagicMock()
        system.primary_system = None
        field1 = MagicMock()
        field1.X = 0.0
        field1.Y = 3.0
        field2 = MagicMock()
        field2.X = 4.0
        field2.Y = 0.0
        system.SystemData.Fields.NumberOfFields = 2
        system.SystemData.Fields.GetField.side_effect = [field1, field2]
        result = parse_image_height(system)
        assert result == 4.0

    def test_single_field(self):
        system = MagicMock()
        system.primary_system = None
        field1 = MagicMock()
        field1.X = 0.0
        field1.Y = 2.5
        system.SystemData.Fields.NumberOfFields = 1
        system.SystemData.Fields.GetField.return_value = field1
        result = parse_image_height(system)
        assert result == 2.5

    def test_missing_fields_returns_none(self):
        system = MagicMock()
        system.primary_system = None
        del system.SystemData.Fields
        result = parse_image_height(system)
        assert result is None

    def test_zero_fields_returns_none(self):
        system = MagicMock()
        system.primary_system = None
        system.SystemData.Fields.NumberOfFields = 0
        result = parse_image_height(system)
        assert result is None

    def test_unwraps_connection(self):
        system = MagicMock()
        system.primary_system = None
        field1 = MagicMock()
        field1.X = 0.0
        field1.Y = 6.0
        system.SystemData.Fields.NumberOfFields = 1
        system.SystemData.Fields.GetField.return_value = field1
        conn = _make_mock_connection(system)
        result = parse_image_height(conn)
        assert result == 6.0
