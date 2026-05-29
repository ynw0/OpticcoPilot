"""Unit tests for MTF analysis operations."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from opticcopilot.core.types import MTFResult
from opticcopilot.zemax.analysis import run_mtf, run_ray_fan
from opticcopilot.zemax.exceptions import ZemaxAnalysisError


class TestMTFResultCreation:
    """Tests for MTFResult model instantiation and field access."""

    def test_mtf_result_creation(self):
        """MTFResult can be created with required fields."""
        result = MTFResult(
            analysis_type="MTF",
            data={"sampling": "64x64"},
            timestamp=datetime.now(timezone.utc),
            system_name="Test Lens",
            frequencies=[0.0, 10.0, 20.0],
            mtf_values={
                "Field 1 Tangential": [1.0, 0.9, 0.7],
                "Field 1 Sagittal": [1.0, 0.85, 0.65],
            },
            field_data={"field_1": {"max_mtf": 1.0}},
        )
        assert result.analysis_type == "MTF"
        assert result.system_name == "Test Lens"
        assert result.frequencies == [0.0, 10.0, 20.0]
        assert "Field 1 Tangential" in result.mtf_values
        assert result.field_data["field_1"]["max_mtf"] == 1.0

    def test_mtf_result_field_access(self):
        """All declared fields are accessible."""
        result = MTFResult(
            analysis_type="MTF",
            data={},
            timestamp=datetime.now(timezone.utc),
            system_name="S",
            frequencies=[],
            mtf_values={},
            field_data={},
        )
        assert isinstance(result.timestamp, datetime)
        assert result.mtf_values == {}
        assert result.field_data == {}


class TestRunMTFWithMockSystem:
    """Tests for run_mtf using mocked optical systems."""

    def test_run_mtf_mock_path(self):
        """run_mtf delegates to system.run_mtf() when available."""
        mock_system = MagicMock()
        mock_system.run_mtf.return_value = {
            "frequencies": [0.0, 5.0, 10.0],
            "mtf_values": {"T": [1.0, 0.95, 0.8]},
            "field_data": {},
        }
        mock_system.SystemData.Title = "Mock Lens"

        result = run_mtf(mock_system, sampling="32x32")

        mock_system.run_mtf.assert_called_once_with(
            sampling="32x32",
            max_frequency=None,
            field=None,
            wavelength=None,
        )
        assert isinstance(result, MTFResult)
        assert result.system_name == "Mock Lens"
        assert result.frequencies == [0.0, 5.0, 10.0]
        assert result.mtf_values["T"] == [1.0, 0.95, 0.8]

    def test_run_mtf_with_all_options(self):
        """run_mtf passes all optional parameters to the mock."""
        mock_system = MagicMock()
        mock_system.run_mtf.return_value = {
            "frequencies": [0.0, 10.0],
            "mtf_values": {"S": [1.0, 0.9]},
            "field_data": {},
        }
        mock_system.SystemData.Title = "Full-Option Lens"

        result = run_mtf(
            mock_system,
            sampling="128x128",
            max_frequency=50.0,
            field=2,
            wavelength=1,
        )

        mock_system.run_mtf.assert_called_once_with(
            sampling="128x128",
            max_frequency=50.0,
            field=2,
            wavelength=1,
        )
        assert result.system_name == "Full-Option Lens"

    def test_run_mtf_with_output_dir(self, tmp_path: Path):
        """run_mtf writes plot and JSON when output_dir is given."""
        mock_system = MagicMock()
        mock_system.run_mtf.return_value = {
            "frequencies": [0.0, 10.0],
            "mtf_values": {"T": [1.0, 0.9]},
            "field_data": {"f1": {}},
        }
        mock_system.SystemData.Title = "SaveTest"

        out_dir = tmp_path / "mtf_out"
        result = run_mtf(mock_system, output_dir=str(out_dir))

        assert isinstance(result, MTFResult)
        assert (out_dir / "mtf_data.json").exists()
        assert (out_dir / "mtf_plot.txt").exists()

        saved = json.loads((out_dir / "mtf_data.json").read_text())
        assert saved["system_name"] == "SaveTest"
        assert saved["analysis_type"] == "MTF"

    def test_run_mtf_returns_mtfresult_directly(self):
        """If mock returns an MTFResult, it is passed through."""
        expected = MTFResult(
            analysis_type="MTF",
            data={},
            timestamp=datetime.now(timezone.utc),
            system_name="Direct",
            frequencies=[0.0, 1.0],
            mtf_values={"T": [1.0, 0.5]},
            field_data={},
        )
        mock_system = MagicMock()
        mock_system.run_mtf.return_value = expected

        result = run_mtf(mock_system)
        assert result is expected

    def test_run_mtf_unwraps_connection_wrapper(self):
        """run_mtf unwraps connection wrappers to reach the real system."""
        inner = MagicMock()
        inner.run_mtf.return_value = {
            "frequencies": [0.0],
            "mtf_values": {"T": [1.0]},
            "field_data": {},
        }
        inner.SystemData.Title = "Inner"

        class FakeConnection:
            def __init__(self, primary):
                self.primary_system = primary

            def connect(self):
                pass

        wrapper = FakeConnection(inner)

        result = run_mtf(wrapper)
        assert result.system_name == "Inner"
        inner.run_mtf.assert_called_once()


class TestRunMTFErrorHandling:
    """Tests for run_mtf error paths."""

    def test_run_mtf_raises_on_mock_exception(self):
        """ZemaxAnalysisError is raised when mock run_mtf raises."""
        mock_system = MagicMock()
        mock_system.run_mtf.side_effect = RuntimeError("mock failure")

        with pytest.raises(ZemaxAnalysisError, match="mock failure"):
            run_mtf(mock_system)

    def test_run_mtf_raises_when_zosapi_unavailable(self):
        """ZemaxAnalysisError is raised on non-Windows without ZOS-API."""
        mock_system = MagicMock()
        mock_system.primary_system = None
        # No run_mtf method, so it falls through to ZOS-API path.
        del mock_system.run_mtf

        with pytest.raises(ZemaxAnalysisError, match="ZOS-API"):
            run_mtf(mock_system)

    def test_run_mtf_no_fake_data(self):
        """run_mtf does not invent data — it either uses mock or raises."""
        mock_system = MagicMock()
        mock_system.primary_system = None
        del mock_system.run_mtf

        with pytest.raises(ZemaxAnalysisError):
            run_mtf(mock_system)


class TestRunRayFanWithMockSystem:
    """Tests for run_ray_fan using mocked optical systems."""

    def test_run_ray_fan_mock_path(self):
        """run_ray_fan delegates to system.run_ray_fan() when available."""
        mock_system = MagicMock()
        mock_system.run_ray_fan.return_value = {
            "series": [{"label": "T", "x": [0.0], "y": [0.0]}],
        }
        mock_system.SystemData.Title = "RayFanTest"

        result = run_ray_fan(mock_system, field=1, wavelength=0)

        mock_system.run_ray_fan.assert_called_once_with(field=1, wavelength=0)
        assert result.analysis_type == "RayFan"
        assert result.system_name == "RayFanTest"

    def test_run_ray_fan_with_output_dir(self, tmp_path: Path):
        """run_ray_fan writes JSON when output_dir is given."""
        mock_system = MagicMock()
        mock_system.run_ray_fan.return_value = {"series": []}
        mock_system.SystemData.Title = "SaveRay"

        out_dir = tmp_path / "rayfan_out"
        run_ray_fan(mock_system, output_dir=str(out_dir))

        assert (out_dir / "rayfan_data.json").exists()
        saved = json.loads((out_dir / "rayfan_data.json").read_text())
        assert saved["analysis_type"] == "RayFan"

    def test_run_ray_fan_raises_on_mock_exception(self):
        """ZemaxAnalysisError is raised when mock run_ray_fan raises."""
        mock_system = MagicMock()
        mock_system.run_ray_fan.side_effect = RuntimeError("ray fan error")

        with pytest.raises(ZemaxAnalysisError, match="ray fan error"):
            run_ray_fan(mock_system)

    def test_run_ray_fan_raises_when_zosapi_unavailable(self):
        """ZemaxAnalysisError is raised when ZOS-API is unavailable."""
        mock_system = MagicMock()
        mock_system.primary_system = None
        del mock_system.run_ray_fan

        with pytest.raises(ZemaxAnalysisError, match="ZOS-API"):
            run_ray_fan(mock_system)
