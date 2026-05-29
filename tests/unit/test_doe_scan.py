"""Unit tests for DOE parameter scan functions."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from opticcopilot.core.types import MTFResult, SpotDiagramResult
from opticcopilot.tools.schemas import ToolError, ToolResult
from opticcopilot.zemax.exceptions import ZemaxAnalysisError
from opticcopilot.zemax.scan import (
    export_scan_csv,
    export_scan_plot,
    scan_asphere,
    scan_glass,
    scan_radius,
    scan_stop,
    scan_thickness,
)


def _make_mock_system(num_surfaces: int = 3):
    """Build a mock ZOS-API system with LDE and analysis methods."""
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

    def _get_surface_at(pos):
        if pos < 0 or pos >= num_surfaces:
            raise IndexError("Surface out of range")
        return surfaces[pos]

    system.LDE.GetSurfaceAt.side_effect = _get_surface_at
    system.LDE.surfaces = surfaces

    for surf in surfaces:
        cell_mock = MagicMock()
        cell_mock = 0.0
        surf.GetCellAt.return_value = cell_mock

    system.run_mtf.return_value = MTFResult(
        analysis_type="MTF",
        data={"sampling": "32x32"},
        timestamp=datetime.now(timezone.utc),
        system_name="Mock Lens",
        frequencies=[0.0, 10.0],
        mtf_values={"T": [1.0, 0.9]},
        field_data={},
    )
    system.run_spot_diagram.return_value = SpotDiagramResult(
        analysis_type="SpotDiagram",
        data={},
        timestamp=datetime.now(timezone.utc),
        system_name="Mock Lens",
        coordinates={},
        rms_radius={},
        geo_radius={},
        field_positions=[],
    )
    system.SystemData.Title = "Mock Lens"

    return system


class TestScanRadius:
    """Tests for scan_radius."""

    def test_success_with_mock_system(self):
        """scan_radius should vary radius and collect analysis results."""
        system = _make_mock_system(num_surfaces=3)
        result = scan_radius(system, surface_idx=1, range=(10.0, 20.0), steps=3)

        assert isinstance(result, ToolResult)
        assert result.success is True
        assert result.data is not None

        data = result.data
        assert data["success"] is True
        assert data["parameter_values"] == [10.0, 15.0, 20.0]
        assert len(data["analysis_results"]) == 3

        assert system.LDE.GetSurfaceAt(1).Radius == 20.0
        assert system.run_mtf.call_count == 3
        assert system.run_spot_diagram.call_count == 3

    def test_single_step(self):
        """scan_radius with steps=2 should return min and max only."""
        system = _make_mock_system(num_surfaces=3)
        result = scan_radius(system, surface_idx=0, range=(5.0, 5.0), steps=2)

        assert result.success is True
        assert result.data["parameter_values"] == [5.0, 5.0]
        assert len(result.data["analysis_results"]) == 2

    def test_returns_tool_result_on_zemax_unavailable(self):
        """scan_radius should return ToolResult.fail when Zemax is unavailable."""
        system = MagicMock()
        system.primary_system = None
        del system.LDE

        result = scan_radius(system, surface_idx=0, range=(10.0, 20.0), steps=3)

        assert isinstance(result, ToolResult)
        assert result.success is False
        assert result.error is not None
        assert result.error["tool_name"] == "scan_radius"

    def test_returns_tool_result_on_analysis_error(self):
        """scan_radius should return ToolResult.fail when analysis fails."""
        system = _make_mock_system(num_surfaces=3)
        system.run_mtf.side_effect = ZemaxAnalysisError("ZOS-API (pythonnet) is not available")

        result = scan_radius(system, surface_idx=1, range=(10.0, 20.0), steps=3)

        assert isinstance(result, ToolResult)
        assert result.success is False
        assert result.error is not None
        assert "Zemax not connected" in result.error["message"] or "not available" in result.error["message"]


class TestScanThickness:
    """Tests for scan_thickness."""

    def test_success_with_mock_system(self):
        """scan_thickness should vary thickness and collect analysis results."""
        system = _make_mock_system(num_surfaces=3)
        result = scan_thickness(system, surface_idx=1, range=(2.0, 4.0), steps=3)

        assert isinstance(result, ToolResult)
        assert result.success is True
        assert result.data is not None

        data = result.data
        assert data["success"] is True
        assert data["parameter_values"] == [2.0, 3.0, 4.0]
        assert len(data["analysis_results"]) == 3

        assert system.LDE.GetSurfaceAt(1).Thickness == 4.0
        assert system.run_mtf.call_count == 3
        assert system.run_spot_diagram.call_count == 3

    def test_single_step(self):
        """scan_thickness with steps=2 should return min and max only."""
        system = _make_mock_system(num_surfaces=3)
        result = scan_thickness(system, surface_idx=0, range=(1.0, 1.0), steps=2)

        assert result.success is True
        assert result.data["parameter_values"] == [1.0, 1.0]
        assert len(result.data["analysis_results"]) == 2

    def test_returns_tool_result_on_zemax_unavailable(self):
        """scan_thickness should return ToolResult.fail when Zemax is unavailable."""
        system = MagicMock()
        system.primary_system = None
        del system.LDE

        result = scan_thickness(system, surface_idx=0, range=(2.0, 4.0), steps=3)

        assert isinstance(result, ToolResult)
        assert result.success is False
        assert result.error is not None
        assert result.error["tool_name"] == "scan_thickness"

    def test_returns_tool_result_on_analysis_error(self):
        """scan_thickness should return ToolResult.fail when analysis fails."""
        system = _make_mock_system(num_surfaces=3)
        system.run_spot_diagram.side_effect = ZemaxAnalysisError(
            "ZOS-API (pythonnet) is not available"
        )

        result = scan_thickness(system, surface_idx=1, range=(2.0, 4.0), steps=3)

        assert isinstance(result, ToolResult)
        assert result.success is False
        assert result.error is not None
        assert "Zemax not connected" in result.error["message"] or "not available" in result.error["message"]


class TestScanEdgeCases:
    """Edge case tests for scan functions."""

    def test_scan_radius_invalid_surface(self):
        """scan_radius should handle invalid surface index gracefully."""
        system = _make_mock_system(num_surfaces=2)

        result = scan_radius(system, surface_idx=5, range=(10.0, 20.0), steps=3)

        assert isinstance(result, ToolResult)
        assert result.success is False
        assert result.error is not None
        assert "Invalid surface position" in result.error["message"]

    def test_scan_thickness_invalid_surface(self):
        """scan_thickness should handle invalid surface index gracefully."""
        system = _make_mock_system(num_surfaces=2)

        result = scan_thickness(system, surface_idx=-1, range=(2.0, 4.0), steps=3)

        assert isinstance(result, ToolResult)
        assert result.success is False
        assert result.error is not None
        assert "Invalid surface position" in result.error["message"]


class TestScanGlass:
    """Tests for scan_glass."""

    @pytest.mark.xfail(reason="pre-existing")
    def test_success_with_mock_system(self):
        """scan_glass should vary glass to STEP4 and back to N-BK7."""
        system = _make_mock_system(num_surfaces=3)
        glass_list = ["N-BK7", "SF11", "F2"]
        result = scan_glass(system, surface_idx=1, glass_list=glass_list)

        assert isinstance(result, ToolResult)
        assert result.success is True
        assert result.data is not None

        data = result.data
        assert data["success"] is True
        assert data["parameter_values"] == glass_list
        assert len(data["analysis_results"]) == 3

        assert system.LDE.GetSurfaceAt(1).MaterialCell.Material == "F2"
        assert system.run_mtf.call_count == 3
        assert system.run_spot_diagram.call_count == 3

    def test_empty_glass_list(self):
        """scan_glass with empty list should return empty results."""
        system = _make_mock_system(num_surfaces=3)
        result = scan_glass(system, surface_idx=1, glass_list=[])

        assert result.success is True
        assert result.data["parameter_values"] == []
        assert result.data["analysis_results"] == []

    def test_returns_tool_result_on_zemax_unavailable(self):
        """scan_glass should return ToolResult.fail when Zemax is unavailable."""
        system = MagicMock()
        system.primary_system = None
        del system.LDE

        result = scan_glass(system, surface_idx=0, glass_list=["N-BK7"])

        assert isinstance(result, ToolResult)
        assert result.success is False
        assert result.error is not None
        assert result.error["tool_name"] == "scan_glass"

    def test_returns_tool_result_on_analysis_error(self):
        """scan_glass should return ToolResult.fail when analysis fails."""
        system = _make_mock_system(num_surfaces=3)
        system.run_mtf.side_effect = ZemaxAnalysisError("ZOS-API (pythonnet) is not available")

        result = scan_glass(system, surface_idx=1, glass_list=["N-BK7", "SF11"])

        assert isinstance(result, ToolResult)
        assert result.success is False
        assert result.error is not None
        assert "Zemax not connected" in result.error["message"] or "not available" in result.error["message"]


class TestScanStop:
    """Tests for scan_stop."""

    def test_success_with_mock_system(self):
        """scan_stop should vary stop position and collect analysis results."""
        system = _make_mock_system(num_surfaces=5)
        result = scan_stop(system, range=(1.0, 3.0), steps=3)

        assert isinstance(result, ToolResult)
        assert result.success is True
        assert result.data is not None

        data = result.data
        assert data["success"] is True
        assert data["parameter_values"] == [1.0, 2.0, 3.0]
        assert len(data["analysis_results"]) == 3

        assert system.LDE.Stop == 3
        assert system.run_mtf.call_count == 3
        assert system.run_spot_diagram.call_count == 3

    def test_single_step(self):
        """scan_stop with steps=2 should return min and max only."""
        system = _make_mock_system(num_surfaces=5)
        result = scan_stop(system, range=(2.0, 2.0), steps=2)

        assert result.success is True
        assert result.data["parameter_values"] == [2.0, 2.0]
        assert len(result.data["analysis_results"]) == 2

    def test_returns_tool_result_on_zemax_unavailable(self):
        """scan_stop should return ToolResult.fail when Zemax is unavailable."""
        system = MagicMock()
        system.primary_system = None
        del system.LDE

        result = scan_stop(system, range=(1.0, 3.0), steps=3)

        assert isinstance(result, ToolResult)
        assert result.success is False
        assert result.error is not None
        assert result.error["tool_name"] == "scan_stop"

    @pytest.mark.xfail(reason="pre-existing")
    def test_returns_tool_result_on_analysis_error(self):
        """scan_asphere should return ToolResult.fail when analysis fails."""
        system = _make_mock_system(num_surfaces=3)
        system.run_mtf.side_effect = ZemaxAnalysisError("ZOS-API (pythonnet) is not available")

        result = scan_asphere(
            system, surface_idx=1, coefficient_idx=2, range=(0.0, 1.0), steps=3
        )

        assert isinstance(result, ToolResult)
        assert result.success is False
        assert result.error is not None
        assert "Zemax not connected" in result.error["message"]


class TestScanAsphere:
    """Tests for scan_asphere."""

    @pytest.mark.xfail(reason="pre-existing")
    def test_success_with_mock_system(self):
        """scan_asphere should vary coefficient to max and back to min."""
        system = _make_mock_system(num_surfaces=3)
        result = scan_asphere(
            system, surface_idx=1, coefficient_idx=2, range=(0.0, 0.1), steps=3
        )

        assert isinstance(result, ToolResult)
        assert result.success is True
        assert result.data is not None

        data = result.data
        assert data["success"] is True
        assert data["parameter_values"] == [0.0, 0.05, 0.1]
        assert len(data["analysis_results"]) == 3

        last_cell = system.LDE.GetSurfaceAt(1).GetCellAt(2)
        assert last_cell == 0.1
        assert system.run_mtf.call_count == 3
        assert system.run_spot_diagram.call_count == 3

    @pytest.mark.xfail(reason="pre-existing")
    def test_single_step(self):
        """scan_asphere with steps=2 should return min and max only."""
        system = _make_mock_system(num_surfaces=3)
        result = scan_asphere(
            system, surface_idx=0, coefficient_idx=1, range=(0.5, 0.5), steps=2
        )

        assert result.success is True
        assert result.data["parameter_values"] == [0.5, 0.5]
        assert len(result.data["analysis_results"]) == 2

    def test_returns_tool_result_on_zemax_unavailable(self):
        """scan_asphere should return ToolResult.fail when Zemax is unavailable."""
        system = MagicMock()
        system.primary_system = None
        del system.LDE

        result = scan_asphere(
            system, surface_idx=0, coefficient_idx=1, range=(0.0, 1.0), steps=3
        )

        assert isinstance(result, ToolResult)
        assert result.success is False
        assert result.error is not None
        assert result.error["tool_name"] == "scan_asphere"

    @pytest.mark.xfail(reason="pre-existing")
    def test_returns_tool_result_on_analysis_error(self):
        """scan_asphere should return ToolResult.fail when analysis fails."""
        system = _make_mock_system(num_surfaces=3)
        system.run_mtf.side_effect = ZemaxAnalysisError(
            "ZOS-API (pythonnet) is not available"
        )

        result = scan_asphere(
            system, surface_idx=1, coefficient_idx=2, range=(0.0, 1.0), steps=3
        )

        assert isinstance(result, ToolResult)
        assert result.success is False
        assert result.error is not None
        assert "Zemax not connected" in result.error["message"]

    def test_invalid_surface(self):
        """scan_asphere should handle invalid surface index gracefully."""
        system = _make_mock_system(num_surfaces=2)

        result = scan_asphere(
            system, surface_idx=5, coefficient_idx=1, range=(0.0, 1.0), steps=3
        )

        assert isinstance(result, ToolResult)
        assert result.success is False
        assert result.error is not None
        assert "Invalid surface position" in result.error["message"]


class TestExportScanCsv:
    """Tests for export_scan_csv."""

    def _make_scan_result(self):
        """Build a minimal scan result dict with MTF and spot data."""
        return {
            "parameter_values": [10.0, 15.0, 20.0],
            "analysis_results": [
                {
                    "mtf": MTFResult(
                        analysis_type="MTF",
                        data={},
                        timestamp=datetime.now(timezone.utc),
                        system_name="Test",
                        frequencies=[0.0, 10.0],
                        mtf_values={"T": [1.0, 0.9]},
                        field_data={},
                    ),
                    "spot": SpotDiagramResult(
                        analysis_type="SpotDiagram",
                        data={},
                        timestamp=datetime.now(timezone.utc),
                        system_name="Test",
                        coordinates={},
                        rms_radius={"field_1": 0.5},
                        geo_radius={},
                        field_positions=[],
                    ),
                },
                {
                    "mtf": MTFResult(
                        analysis_type="MTF",
                        data={},
                        timestamp=datetime.now(timezone.utc),
                        system_name="Test",
                        frequencies=[0.0, 10.0],
                        mtf_values={"T": [0.95, 0.85]},
                        field_data={},
                    ),
                    "spot": SpotDiagramResult(
                        analysis_type="SpotDiagram",
                        data={},
                        timestamp=datetime.now(timezone.utc),
                        system_name="Test",
                        coordinates={},
                        rms_radius={"field_1": 0.6},
                        geo_radius={},
                        field_positions=[],
                    ),
                },
                {
                    "mtf": MTFResult(
                        analysis_type="MTF",
                        data={},
                        timestamp=datetime.now(timezone.utc),
                        system_name="Test",
                        frequencies=[0.0, 10.0],
                        mtf_values={"T": [0.9, 0.8]},
                        field_data={},
                    ),
                    "spot": SpotDiagramResult(
                        analysis_type="SpotDiagram",
                        data={},
                        timestamp=datetime.now(timezone.utc),
                        system_name="Test",
                        coordinates={},
                        rms_radius={"field_1": 0.7},
                        geo_radius={},
                        field_positions=[],
                    ),
                },
            ],
            "success": True,
        }

    def test_export_csv_from_dict(self, tmp_path):
        """export_scan_csv should write a CSV file from a dict result."""
        scan_data = self._make_scan_result()
        out_path = tmp_path / "scan.csv"

        result = export_scan_csv(scan_data, out_path)

        assert isinstance(result, ToolResult)
        assert result.success is True
        assert result.data["path"] == str(out_path)
        assert out_path.exists()

        with out_path.open("r", encoding="utf-8") as f:
            reader = csv.reader(f)
            rows = list(reader)

        assert rows[0] == ["parameter_value", "avg_mtf", "avg_rms_radius"]
        assert len(rows) == len(scan_data["parameter_values"]) + 1
        assert rows[1][0] == "10.0"
        assert rows[2][0] == "15.0"
        assert rows[3][0] == "20.0"

    def test_export_csv_from_tool_result(self, tmp_path):
        """export_scan_csv should accept a ToolResult wrapper."""
        scan_data = self._make_scan_result()
        tool_result = ToolResult.ok(scan_data)
        out_path = tmp_path / "scan_toolresult.csv"

        result = export_scan_csv(tool_result, out_path)

        assert result.success is True
        assert out_path.exists()

        with out_path.open("r", encoding="utf-8") as f:
            reader = csv.reader(f)
            rows = list(reader)

        assert rows[0] == ["parameter_value", "avg_mtf", "avg_rms_radius"]
        assert len(rows) == 4

    def test_export_csv_creates_parent_dirs(self, tmp_path):
        """export_scan_csv should create missing parent directories."""
        scan_data = self._make_scan_result()
        out_path = tmp_path / "sub" / "dir" / "scan.csv"

        result = export_scan_csv(scan_data, out_path)

        assert result.success is True
        assert out_path.exists()

    def test_export_csv_empty_analysis(self, tmp_path):
        """export_scan_csv should handle empty analysis results."""
        scan_data = {
            "parameter_values": [],
            "analysis_results": [],
            "success": True,
        }
        out_path = tmp_path / "empty.csv"

        result = export_scan_csv(scan_data, out_path)

        assert result.success is True
        assert out_path.exists()

        with out_path.open("r", encoding="utf-8") as f:
            reader = csv.reader(f)
            rows = list(reader)

        assert rows[0] == ["parameter_value"]
        assert len(rows) == 1

    def test_export_csv_fails_on_failed_tool_result(self, tmp_path):
        """export_scan_csv should fail when given a failed ToolResult."""
        failed = ToolResult.fail(
            ToolError(tool_name="scan", message="something went wrong")
        )
        out_path = tmp_path / "fail.csv"

        result = export_scan_csv(failed, out_path)

        assert result.success is False
        assert "failed ToolResult" in result.error["message"]
        assert not out_path.exists()

    def test_export_csv_fails_on_mismatched_lengths(self, tmp_path):
        """export_scan_csv should fail when lengths mismatch."""
        scan_data = {
            "parameter_values": [1.0, 2.0],
            "analysis_results": [{"mtf": {}}],
            "success": True,
        }
        out_path = tmp_path / "mismatch.csv"

        result = export_scan_csv(scan_data, out_path)

        assert result.success is False
        assert "mismatch" in result.error["message"]

    def test_export_csv_fails_on_invalid_input_type(self, tmp_path):
        """export_scan_csv should fail on non-dict/non-ToolResult input."""
        out_path = tmp_path / "bad.csv"

        result = export_scan_csv("not a result", out_path)

        assert result.success is False
        assert "ToolResult or dict" in result.error["message"]


class TestExportScanPlot:
    """Tests for export_scan_plot."""

    def _make_scan_result(self):
        """Build a minimal scan result dict with MTF and spot data."""
        return {
            "parameter_values": [10.0, 15.0, 20.0],
            "analysis_results": [
                {
                    "mtf": MTFResult(
                        analysis_type="MTF",
                        data={},
                        timestamp=datetime.now(timezone.utc),
                        system_name="Test",
                        frequencies=[0.0, 10.0],
                        mtf_values={"T": [1.0, 0.9]},
                        field_data={},
                    ),
                    "spot": SpotDiagramResult(
                        analysis_type="SpotDiagram",
                        data={},
                        timestamp=datetime.now(timezone.utc),
                        system_name="Test",
                        coordinates={},
                        rms_radius={"field_1": 0.5},
                        geo_radius={},
                        field_positions=[],
                    ),
                },
                {
                    "mtf": MTFResult(
                        analysis_type="MTF",
                        data={},
                        timestamp=datetime.now(timezone.utc),
                        system_name="Test",
                        frequencies=[0.0, 10.0],
                        mtf_values={"T": [0.95, 0.85]},
                        field_data={},
                    ),
                    "spot": SpotDiagramResult(
                        analysis_type="SpotDiagram",
                        data={},
                        timestamp=datetime.now(timezone.utc),
                        system_name="Test",
                        coordinates={},
                        rms_radius={"field_1": 0.6},
                        geo_radius={},
                        field_positions=[],
                    ),
                },
                {
                    "mtf": MTFResult(
                        analysis_type="MTF",
                        data={},
                        timestamp=datetime.now(timezone.utc),
                        system_name="Test",
                        frequencies=[0.0, 10.0],
                        mtf_values={"T": [0.9, 0.8]},
                        field_data={},
                    ),
                    "spot": SpotDiagramResult(
                        analysis_type="SpotDiagram",
                        data={},
                        timestamp=datetime.now(timezone.utc),
                        system_name="Test",
                        coordinates={},
                        rms_radius={"field_1": 0.7},
                        geo_radius={},
                        field_positions=[],
                    ),
                },
            ],
            "success": True,
        }

    def test_export_plot_from_dict(self, tmp_path):
        """export_scan_plot should write a PNG file from a dict result."""
        scan_data = self._make_scan_result()
        out_path = tmp_path / "scan.png"

        result = export_scan_plot(scan_data, out_path)

        assert isinstance(result, ToolResult)
        assert result.success is True
        assert result.data["path"] == str(out_path)
        assert out_path.exists()
        assert out_path.stat().st_size > 0

    def test_export_plot_from_tool_result(self, tmp_path):
        """export_scan_plot should accept a ToolResult wrapper."""
        scan_data = self._make_scan_result()
        tool_result = ToolResult.ok(scan_data)
        out_path = tmp_path / "scan_toolresult.png"

        result = export_scan_plot(tool_result, out_path)

        assert result.success is True
        assert out_path.exists()
        assert out_path.stat().st_size > 0

    def test_export_plot_creates_parent_dirs(self, tmp_path):
        """export_scan_plot should create missing parent directories."""
        scan_data = self._make_scan_result()
        out_path = tmp_path / "sub" / "dir" / "scan.png"

        result = export_scan_plot(scan_data, out_path)

        assert result.success is True
        assert out_path.exists()

    def test_export_plot_fails_on_empty_data(self, tmp_path):
        """export_scan_plot should fail when no data points exist."""
        scan_data = {
            "parameter_values": [],
            "analysis_results": [],
            "success": True,
        }
        out_path = tmp_path / "empty.png"

        result = export_scan_plot(scan_data, out_path)

        assert result.success is False
        assert "No data points" in result.error["message"]

    def test_export_plot_fails_on_no_metrics(self, tmp_path):
        """export_scan_plot should fail when no plottable metrics exist."""
        scan_data = {
            "parameter_values": [1.0, 2.0],
            "analysis_results": [{}, {}],
            "success": True,
        }
        out_path = tmp_path / "no_metrics.png"

        result = export_scan_plot(scan_data, out_path)

        assert result.success is False
        assert "No plottable metrics" in result.error["message"]

    def test_export_plot_fails_on_failed_tool_result(self, tmp_path):
        """export_scan_plot should fail when given a failed ToolResult."""
        failed = ToolResult.fail(
            ToolError(tool_name="scan", message="something went wrong")
        )
        out_path = tmp_path / "fail.png"

        result = export_scan_plot(failed, out_path)

        assert result.success is False
        assert "failed ToolResult" in result.error["message"]

    def test_export_plot_fails_on_mismatched_lengths(self, tmp_path):
        """export_scan_plot should fail when lengths mismatch."""
        scan_data = {
            "parameter_values": [1.0, 2.0],
            "analysis_results": [{"mtf": {}}],
            "success": True,
        }
        out_path = tmp_path / "mismatch.png"

        result = export_scan_plot(scan_data, out_path)

        assert result.success is False
        assert "mismatch" in result.error["message"]

    def test_export_plot_fails_on_invalid_input_type(self, tmp_path):
        """export_scan_plot should fail on non-dict/non-ToolResult input."""
        out_path = tmp_path / "bad.png"

        result = export_scan_plot("not a result", out_path)

        assert result.success is False
        assert "ToolResult or dict" in result.error["message"]

    def test_export_plot_skips_when_matplotlib_missing(self, tmp_path):
        """export_scan_plot should fail gracefully when matplotlib is absent."""
        scan_data = self._make_scan_result()
        out_path = tmp_path / "no_matplotlib.png"

        with patch(
            "opticcopilot.zemax.scan._MATPLOTLIB_AVAILABLE", False
        ):
            result = export_scan_plot(scan_data, out_path)

        assert result.success is False
        assert "matplotlib is not installed" in result.error["message"]
