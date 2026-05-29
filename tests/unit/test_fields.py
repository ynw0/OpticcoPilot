"""Unit tests for field data management."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.fields import (
    clear_fields,
    make_equal_area_fields,
    set_fields,
)


def _make_mock_system():
    """Build a mock ZOS-API system object."""
    system = MagicMock()
    system.primary_system = None
    system.SystemData.Fields.NumberOfFields = 0
    _field_cache: dict[int, MagicMock] = {}

    def _get_field(i):
        if i not in _field_cache:
            _field_cache[i] = MagicMock()
        return _field_cache[i]

    system.SystemData.Fields.GetField.side_effect = _get_field
    return system


def _make_mock_connection(system):
    """Build a mock connection wrapper."""
    conn = MagicMock()
    conn.primary_system = system
    conn.connect = MagicMock()
    return conn


class TestSetFields:
    """Tests for set_fields."""

    def test_success(self):
        """Should set fields and field type."""
        system = _make_mock_system()
        fields = [
            (0.0, 0.0, 1.0),
            (0.0, 5.0, 1.0),
            (0.0, 10.0, 0.5),
        ]
        set_fields(system, "Angle", fields)

        assert system.SystemData.Fields.NumberOfFields == 3
        system.SystemData.Fields.SetFieldType.assert_called_once()
        for i, (x, y, weight) in enumerate(fields):
            field_mock = system.SystemData.Fields.GetField(i)
            assert field_mock.X == x
            assert field_mock.Y == y
            assert field_mock.Weight == weight

    def test_empty_list_raises(self):
        """Should raise ZemaxSystemError when fields list is empty."""
        system = _make_mock_system()
        with pytest.raises(ZemaxSystemError, match="fields list cannot be empty"):
            set_fields(system, "Angle", [])

    def test_failure_raises(self):
        """Should raise ZemaxSystemError on ZOS-API failure."""
        system = MagicMock()
        system.primary_system = None
        del system.SystemData
        with pytest.raises(ZemaxSystemError, match="Failed to set fields"):
            set_fields(system, "Angle", [(0.0, 0.0, 1.0)])

    def test_unwraps_connection(self):
        """Should unwrap connection wrapper."""
        system = _make_mock_system()
        conn = _make_mock_connection(system)
        set_fields(conn, "Angle", [(0.0, 0.0, 1.0)])
        assert system.SystemData.Fields.NumberOfFields == 1


class TestMakeEqualAreaFields:
    """Tests for make_equal_area_fields."""

    def test_single_field(self):
        """With num_fields=1, should create one on-axis field."""
        system = _make_mock_system()
        make_equal_area_fields(system, 1, 10.0)
        assert system.SystemData.Fields.NumberOfFields == 1
        field = system.SystemData.Fields.GetField(0)
        assert field.X == 0.0
        assert field.Y == 0.0
        assert field.Weight == 1.0

    def test_multiple_fields(self):
        """Should create equal-area spaced fields."""
        system = _make_mock_system()
        make_equal_area_fields(system, 3, 9.0)
        assert system.SystemData.Fields.NumberOfFields == 3
        # y values should be 0, sqrt(0.5)*9, 9
        field0 = system.SystemData.Fields.GetField(0)
        field1 = system.SystemData.Fields.GetField(1)
        field2 = system.SystemData.Fields.GetField(2)
        assert field0.Y == 0.0
        assert field1.Y == pytest.approx(9.0 * (0.5**0.5))
        assert field2.Y == pytest.approx(9.0)

    def test_invalid_num_fields_raises(self):
        """Should raise ZemaxSystemError for num_fields < 1."""
        system = _make_mock_system()
        with pytest.raises(ZemaxSystemError, match="num_fields must be >= 1"):
            make_equal_area_fields(system, 0, 10.0)

    def test_invalid_max_angle_raises(self):
        """Should raise ZemaxSystemError for max_angle <= 0."""
        system = _make_mock_system()
        with pytest.raises(ZemaxSystemError, match="max_angle must be > 0"):
            make_equal_area_fields(system, 3, 0.0)
        with pytest.raises(ZemaxSystemError, match="max_angle must be > 0"):
            make_equal_area_fields(system, 3, -5.0)


class TestClearFields:
    """Tests for clear_fields."""

    def test_success(self):
        """Should set NumberOfFields to 0."""
        system = _make_mock_system()
        system.SystemData.Fields.NumberOfFields = 5
        clear_fields(system)
        assert system.SystemData.Fields.NumberOfFields == 0

    def test_failure_raises(self):
        """Should raise ZemaxSystemError on failure."""
        system = MagicMock()
        system.primary_system = None
        del system.SystemData
        with pytest.raises(ZemaxSystemError, match="Failed to clear fields"):
            clear_fields(system)
