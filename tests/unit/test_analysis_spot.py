"""Unit tests for spot diagram analysis."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from opticcopilot.core.types import SpotDiagramResult
from opticcopilot.zemax.analysis import (
    _parse_spot_diagram_result,
    _save_spot_outputs,
    run_spot_diagram,
)
from opticcopilot.zemax.exceptions import ZemaxAnalysisError


class TestSpotDiagramResult:
    """Tests for SpotDiagramResult creation and field access."""

    def test_create_spot_diagram_result(self) -> None:
        """Create SpotDiagramResult with all fields."""
        result = SpotDiagramResult(
            analysis_type="SpotDiagram",
            data={"raw": "data"},
            timestamp=datetime.now(),
            system_name="TestSystem",
            coordinates={
                "field_1": {"x": [0.1, 0.2], "y": [0.05, 0.15]},
            },
            rms_radius={"field_1": 0.15},
            geo_radius={"field_1": 0.25},
            field_positions=[(0.0, 0.0), (5.0, 0.0)],
        )
        assert result.analysis_type == "SpotDiagram"
        assert result.system_name == "TestSystem"
        assert result.coordinates["field_1"]["x"] == [0.1, 0.2]
        assert result.rms_radius["field_1"] == 0.15
        assert result.geo_radius["field_1"] == 0.25
        assert result.field_positions == [(0.0, 0.0), (5.0, 0.0)]

    def test_spot_diagram_result_field_access(self) -> None:
        """Access individual fields of SpotDiagramResult."""
        result = SpotDiagramResult(
            analysis_type="SpotDiagram",
            data={},
            timestamp=datetime.now(),
            system_name="MultiField",
            coordinates={
                "field_1": {"x": [0.0], "y": [0.0]},
                "field_2": {"x": [1.0], "y": [1.0]},
            },
            rms_radius={"field_1": 0.1, "field_2": 0.2},
            geo_radius={"field_1": 0.2, "field_2": 0.4},
            field_positions=[(0.0, 0.0), (7.0, 0.0)],
        )
        assert "field_1" in result.coordinates
        assert "field_2" in result.coordinates
        assert result.coordinates["field_1"]["x"] == [0.0]
        assert result.rms_radius["field_2"] == 0.2

    def test_spot_diagram_result_empty(self) -> None:
        """Create SpotDiagramResult with minimal data."""
        result = SpotDiagramResult(
            analysis_type="SpotDiagram",
            data={},
            timestamp=datetime.now(),
            system_name="Empty",
            coordinates={},
            rms_radius={},
            geo_radius={},
            field_positions=[],
        )
        assert result.coordinates == {}
        assert result.field_positions == []


class TestRunSpotDiagram:
    """Tests for run_spot_diagram with mock system."""

    def _create_mock_system(self) -> tuple:
        """Create a mock Zemax system with spot diagram analysis."""
        mock_system = MagicMock()
        mock_system.primary_system = None
        mock_analyses = MagicMock()
        mock_analysis = MagicMock()
        mock_settings = MagicMock()
        mock_results = MagicMock()

        mock_settings.Field = MagicMock()
        mock_settings.Wavelength = MagicMock()

        mock_analysis.GetSettings.return_value = mock_settings
        mock_analysis.GetResults.return_value = mock_results

        mock_analyses.New_ZRD_Analysis.return_value = mock_analysis
        mock_system.Analyses = mock_analyses

        mock_system_data = MagicMock()
        mock_fields = MagicMock()
        mock_fields.NumberOfFields = 2

        mock_field1 = MagicMock()
        mock_field1.X = 0.0
        mock_field1.Y = 0.0

        mock_field2 = MagicMock()
        mock_field2.X = 5.0
        mock_field2.Y = 0.0

        mock_fields.GetField.side_effect = [mock_field1, mock_field2]
        mock_system_data.Fields = mock_fields
        mock_system_data.Title = "MockLens"
        mock_system.SystemData = mock_system_data

        mock_grid = MagicMock()
        mock_grid.NRows = 2
        mock_grid.NColumns = 2
        mock_grid.Values = [[0.1, 0.2], [0.3, 0.4]]
        mock_grid.Header = "RMS: 0.15"
        mock_grid.Footer = "GEO: 0.25"

        mock_results.DataGrids = [mock_grid]

        return mock_system, mock_analysis, mock_settings, mock_results

    def _mock_zosapi_module(self) -> MagicMock:
        """Build a mock ZOSAPI module for patching sys.modules."""
        mock_zosapi = MagicMock()
        mock_zosapi.Analysis.AnalysisIDM.SpotDiagram = "SpotDiagram"
        mock_zosapi.Analysis.SpotDiagram.Reference.ChiefRay = "ChiefRay"
        mock_zosapi.Analysis.SpotDiagram.Reference.Centroid = "Centroid"
        return mock_zosapi

    def test_run_spot_diagram_defaults(self) -> None:
        """Run spot diagram with default parameters via ZOS-API mock path."""
        mock_system, mock_analysis, mock_settings, _ = self._create_mock_system()
        mock_system.run_spot_diagram = None

        with patch.dict(
            "sys.modules", {"ZOSAPI": self._mock_zosapi_module()}, clear=False
        ):
            result = run_spot_diagram(mock_system)

        assert isinstance(result, SpotDiagramResult)
        assert result.analysis_type == "SpotDiagram"
        assert result.system_name == "MockLens"
        assert "field_1" in result.coordinates
        assert result.field_positions == [(0.0, 0.0), (5.0, 0.0)]
        mock_analysis.ApplyAndWaitForCompletion.assert_called_once()

    def test_run_spot_diagram_with_field(self) -> None:
        """Run spot diagram for specific field via ZOS-API mock path."""
        mock_system, mock_analysis, mock_settings, _ = self._create_mock_system()
        mock_system.run_spot_diagram = None

        with patch.dict(
            "sys.modules", {"ZOSAPI": self._mock_zosapi_module()}, clear=False
        ):
            result = run_spot_diagram(mock_system, field=1)

        assert mock_settings.Field == 2  # ZOS-API uses 1-based indexing
        assert isinstance(result, SpotDiagramResult)

    def test_run_spot_diagram_with_wavelength(self) -> None:
        """Run spot diagram for specific wavelength via ZOS-API mock path."""
        mock_system, mock_analysis, mock_settings, _ = self._create_mock_system()
        mock_system.run_spot_diagram = None

        with patch.dict(
            "sys.modules", {"ZOSAPI": self._mock_zosapi_module()}, clear=False
        ):
            result = run_spot_diagram(mock_system, wavelength=2)

        assert mock_settings.Wavelength == 3  # ZOS-API uses 1-based indexing
        assert isinstance(result, SpotDiagramResult)

    def test_run_spot_diagram_with_reference(self) -> None:
        """Run spot diagram with custom reference via ZOS-API mock path."""
        mock_system, mock_analysis, mock_settings, _ = self._create_mock_system()
        mock_system.run_spot_diagram = None

        with patch.dict(
            "sys.modules", {"ZOSAPI": self._mock_zosapi_module()}, clear=False
        ):
            result = run_spot_diagram(mock_system, reference="centroid")

        assert isinstance(result, SpotDiagramResult)

    def test_run_spot_diagram_with_output_dir(self, tmp_path: pytest.TempPathFactory) -> None:
        """Run spot diagram and save outputs via ZOS-API mock path."""
        mock_system, mock_analysis, mock_settings, _ = self._create_mock_system()
        mock_system.run_spot_diagram = None

        output_dir = str(tmp_path / "spot_output")

        with patch.dict(
            "sys.modules", {"ZOSAPI": self._mock_zosapi_module()}, clear=False
        ):
            result = run_spot_diagram(mock_system, output_dir=output_dir)

        assert isinstance(result, SpotDiagramResult)
        assert (tmp_path / "spot_output").exists()

    def test_run_spot_diagram_mock_friendly_path(self) -> None:
        """Run spot diagram when system itself has run_spot_diagram method."""
        mock_target = MagicMock()
        expected_result = SpotDiagramResult(
            analysis_type="SpotDiagram",
            data={},
            timestamp=datetime.now(),
            system_name="MockFriendly",
            coordinates={"field_1": {"x": [0.0], "y": [0.0]}},
            rms_radius={"field_1": 0.1},
            geo_radius={"field_1": 0.2},
            field_positions=[(0.0, 0.0)],
        )
        mock_target.run_spot_diagram.return_value = expected_result

        result = run_spot_diagram(mock_target)

        mock_target.run_spot_diagram.assert_called_once_with(
            field=None, wavelength=None, reference="chief"
        )
        assert result is expected_result


class TestRunSpotDiagramErrors:
    """Tests for error handling in run_spot_diagram."""

    def test_zosapi_unavailable(self) -> None:
        """Raise ZemaxAnalysisError when ZOS-API is not available."""
        mock_system = MagicMock()
        mock_system.primary_system = None
        mock_system.run_spot_diagram = None

        with pytest.raises(ZemaxAnalysisError, match="ZOS-API"):
            run_spot_diagram(mock_system)

    def test_create_analysis_failure(self) -> None:
        """Raise ZemaxAnalysisError when analysis creation fails."""
        mock_system = MagicMock()
        mock_system.primary_system = None
        mock_system.run_spot_diagram = None
        mock_zosapi = MagicMock()
        mock_zosapi.Analysis.AnalysisIDM.SpotDiagram = "SpotDiagram"
        mock_system.Analyses.New_ZRD_Analysis.side_effect = RuntimeError("No analyses")

        with patch.dict("sys.modules", {"ZOSAPI": mock_zosapi}, clear=False):
            with pytest.raises(ZemaxAnalysisError, match="Spot diagram analysis failed"):
                run_spot_diagram(mock_system)

    def test_configure_settings_failure(self) -> None:
        """Raise ZemaxAnalysisError when settings configuration fails."""

        class BadSettings:
            def __init__(self) -> None:
                object.__setattr__(self, "Wavelength", MagicMock())

            def __setattr__(self, name: str, value: object) -> None:
                if name == "Field":
                    raise AttributeError("No field")
                object.__setattr__(self, name, value)

            def __getattribute__(self, name: str) -> object:
                try:
                    return object.__getattribute__(self, name)
                except AttributeError:
                    return MagicMock()

        mock_system = MagicMock()
        mock_system.primary_system = None
        mock_system.run_spot_diagram = None
        mock_zosapi = MagicMock()
        mock_zosapi.Analysis.AnalysisIDM.SpotDiagram = "SpotDiagram"
        mock_analysis = MagicMock()
        mock_analysis.GetSettings.return_value = BadSettings()
        mock_system.Analyses.New_ZRD_Analysis.return_value = mock_analysis

        with patch.dict("sys.modules", {"ZOSAPI": mock_zosapi}, clear=False):
            with pytest.raises(
                ZemaxAnalysisError, match="Spot diagram analysis failed"
            ):
                run_spot_diagram(mock_system, field=1)

    def test_execution_failure(self) -> None:
        """Raise ZemaxAnalysisError when analysis execution fails."""
        mock_system = MagicMock()
        mock_system.primary_system = None
        mock_system.run_spot_diagram = None
        mock_zosapi = MagicMock()
        mock_zosapi.Analysis.AnalysisIDM.SpotDiagram = "SpotDiagram"
        mock_analysis = MagicMock()
        mock_analysis.ApplyAndWaitForCompletion.side_effect = RuntimeError("Timeout")
        mock_system.Analyses.New_ZRD_Analysis.return_value = mock_analysis

        with patch.dict("sys.modules", {"ZOSAPI": mock_zosapi}, clear=False):
            with pytest.raises(ZemaxAnalysisError, match="Spot diagram analysis failed"):
                run_spot_diagram(mock_system)

    def test_parse_results_failure(self) -> None:
        """Raise ZemaxAnalysisError when result parsing fails."""
        mock_system = MagicMock()
        mock_system.primary_system = None
        mock_system.run_spot_diagram = None

        with patch(
            "opticcopilot.zemax.analysis._run_spot_diagram_zosapi"
        ) as mock_run:
            mock_run.return_value = {"coordinates": "invalid"}
            with pytest.raises(
                ZemaxAnalysisError, match="Failed to parse"
            ):
                run_spot_diagram(mock_system)


class TestParseSpotDiagramResult:
    """Tests for _parse_spot_diagram_result helper."""

    def test_passthrough_spot_diagram_result(self) -> None:
        """Pass through an existing SpotDiagramResult."""
        expected = SpotDiagramResult(
            analysis_type="SpotDiagram",
            data={},
            timestamp=datetime.now(),
            system_name="Direct",
            coordinates={},
            rms_radius={},
            geo_radius={},
            field_positions=[],
        )
        result = _parse_spot_diagram_result(expected, MagicMock())
        assert result is expected

    def test_parse_from_dict(self) -> None:
        """Parse SpotDiagramResult from dictionary."""
        raw = {
            "coordinates": {"field_1": {"x": [0.1], "y": [0.2]}},
            "rms_radius": {"field_1": 0.15},
            "geo_radius": {"field_1": 0.25},
            "field_positions": [(0.0, 0.0)],
        }
        mock_system = MagicMock()
        mock_system.SystemData.Title = "DictSystem"

        result = _parse_spot_diagram_result(raw, mock_system)
        assert isinstance(result, SpotDiagramResult)
        assert result.system_name == "DictSystem"
        assert result.coordinates["field_1"]["x"] == [0.1]

    def test_parse_from_object(self) -> None:
        """Parse SpotDiagramResult from arbitrary object attributes."""
        raw = MagicMock()
        raw.coordinates = {"field_1": {"x": [0.1], "y": [0.2]}}
        raw.rms_radius = {"field_1": 0.15}
        raw.geo_radius = {"field_1": 0.25}
        raw.field_positions = [(0.0, 0.0)]

        mock_system = MagicMock()
        mock_system.SystemData.Title = "ObjSystem"

        result = _parse_spot_diagram_result(raw, mock_system)
        assert isinstance(result, SpotDiagramResult)
        assert result.system_name == "ObjSystem"
        assert result.coordinates["field_1"]["x"] == [0.1]


class TestSaveSpotOutputs:
    """Tests for _save_spot_outputs helper."""

    def test_save_outputs(self, tmp_path: pytest.TempPathFactory) -> None:
        """Save spot diagram outputs to directory."""
        result = SpotDiagramResult(
            analysis_type="SpotDiagram",
            data={"test": "data"},
            timestamp=datetime.now(),
            system_name="SaveTest",
            coordinates={"field_1": {"x": [0.0], "y": [0.0]}},
            rms_radius={"field_1": 0.1},
            geo_radius={"field_1": 0.2},
            field_positions=[(0.0, 0.0)],
        )
        output_dir = str(tmp_path / "saved")

        _save_spot_outputs(result, output_dir)

        assert (tmp_path / "saved").exists()
        assert (tmp_path / "saved" / "spot_diagram_data.json").exists()
        assert (tmp_path / "saved" / "spot_diagram_plot.txt").exists()
