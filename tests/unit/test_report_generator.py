"""Unit tests for the Markdown Report Generator."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from opticcopilot.core.types import (
    MTFResult,
    OptimizationResult,
    SpotDiagramResult,
)
from opticcopilot.reports.generator import generate_report


class TestGenerateReportBasics:
    """Tests for basic report generation."""

    def test_returns_markdown_string(self):
        """generate_report should return a Markdown string."""
        result = generate_report("Test Lens", {})
        assert isinstance(result, str)
        assert result.startswith("# Optical Analysis Report: Test Lens")

    def test_includes_timestamp(self):
        """Report should contain a timestamp line."""
        result = generate_report("Test Lens", {})
        assert "**Generated:**" in result
        assert "UTC" in result

    def test_empty_analyses_no_crash(self):
        """Report should not crash when no analyses are provided."""
        result = generate_report("Test Lens", {})
        assert "## MTF Results" not in result
        assert "## Spot Diagram Results" not in result
        assert "No analyses were provided for this report." in result


class TestGenerateReportSections:
    """Tests for individual report sections."""

    def test_system_parameters_section(self):
        """Report should include system parameters when provided."""
        analyses = {
            "efl": 50.0,
            "f_number": 2.8,
            "ttl": 35.5,
            "aperture": {"type": "EPD", "value": 17.9},
        }
        result = generate_report("Test Lens", analyses)
        assert "## System Parameters" in result
        assert "**Efl:** 50.0" in result
        assert "**F Number:** 2.8" in result
        assert "**Ttl:** 35.5" in result
        assert "**Aperture:**" in result

    def test_partial_system_parameters(self):
        """Report should only include parameters that are present."""
        analyses = {"efl": 50.0}
        result = generate_report("Test Lens", analyses)
        assert "## System Parameters" in result
        assert "**Efl:** 50.0" in result
        assert "**F Number:**" not in result

    def test_mtf_section_with_result_object(self):
        """Report should include MTF table when MTFResult is provided."""
        mtf = MTFResult(
            analysis_type="MTF",
            data={},
            timestamp=datetime.now(timezone.utc),
            system_name="Test Lens",
            frequencies=[0.0, 10.0, 20.0],
            mtf_values={
                "Field 1 Tangential": [1.0, 0.9, 0.7],
                "Field 1 Sagittal": [1.0, 0.85, 0.65],
            },
            field_data={},
        )
        result = generate_report("Test Lens", {"mtf": mtf})
        assert "## MTF Results" in result
        assert "| Field / Character |" in result
        assert "Field 1 Tangential" in result
        assert "1.0000" in result

    def test_mtf_section_with_dict(self):
        """Report should handle MTF data passed as a plain dict."""
        analyses = {
            "mtf": {
                "frequencies": [0.0, 5.0],
                "mtf_values": {"T": [1.0, 0.95]},
            }
        }
        result = generate_report("Test Lens", analyses)
        assert "## MTF Results" in result
        assert "T" in result

    def test_mtf_section_no_data(self):
        """Report should show a message when MTF data is empty."""
        analyses = {"mtf": {"frequencies": [], "mtf_values": {}}}
        result = generate_report("Test Lens", analyses)
        assert "## MTF Results" in result
        assert "No MTF data available." in result

    def test_spot_section_with_result_object(self):
        """Report should include spot diagram table when SpotDiagramResult is provided."""
        spot = SpotDiagramResult(
            analysis_type="SpotDiagram",
            data={},
            timestamp=datetime.now(timezone.utc),
            system_name="Test Lens",
            coordinates={},
            rms_radius={"Field 1": 5.2, "Field 2": 8.1},
            geo_radius={},
            field_positions=[],
        )
        result = generate_report("Test Lens", {"spot": spot})
        assert "## Spot Diagram Results" in result
        assert "| Field | RMS Radius (μm) |" in result
        assert "| Field 1 | 5.2000 |" in result
        assert "| Field 2 | 8.1000 |" in result

    def test_spot_section_with_dict(self):
        """Report should handle spot data passed as a plain dict."""
        analyses = {
            "spot": {
                "rms_radius": {"Field 1": 3.5},
            }
        }
        result = generate_report("Test Lens", analyses)
        assert "## Spot Diagram Results" in result
        assert "3.5000" in result

    def test_spot_section_no_data(self):
        """Report should show a message when spot data is empty."""
        analyses = {"spot": {"rms_radius": {}}}
        result = generate_report("Test Lens", analyses)
        assert "## Spot Diagram Results" in result
        assert "No spot diagram data available." in result

    def test_optimization_section(self):
        """Report should include optimization history when provided."""
        opt = OptimizationResult(
            initial_merit=10.0,
            final_merit=5.0,
            iterations=12,
            improved=True,
        )
        result = generate_report("Test Lens", {}, optimization=opt)
        assert "## Optimization History" in result
        assert "**Initial Merit:** 10.000000" in result
        assert "**Final Merit:** 5.000000" in result
        assert "**Iterations:** 12" in result
        assert "**Improved:** Yes" in result

    def test_optimization_not_improved(self):
        """Report should reflect when optimization did not improve."""
        opt = OptimizationResult(
            initial_merit=5.0,
            final_merit=10.0,
            iterations=5,
            improved=False,
        )
        result = generate_report("Test Lens", {}, optimization=opt)
        assert "**Improved:** No" in result

    def test_analysis_summary_with_all_sections(self):
        """Summary should mention all present analyses and optimization."""
        mtf = MTFResult(
            analysis_type="MTF",
            data={},
            timestamp=datetime.now(timezone.utc),
            system_name="Test Lens",
            frequencies=[0.0],
            mtf_values={"T": [1.0]},
            field_data={},
        )
        spot = SpotDiagramResult(
            analysis_type="SpotDiagram",
            data={},
            timestamp=datetime.now(timezone.utc),
            system_name="Test Lens",
            coordinates={},
            rms_radius={"F1": 1.0},
            geo_radius={},
            field_positions=[],
        )
        opt = OptimizationResult(
            initial_merit=10.0, final_merit=2.0, iterations=8, improved=True
        )
        result = generate_report(
            "Test Lens", {"mtf": mtf, "spot": spot}, optimization=opt
        )
        assert "MTF analysis was performed." in result
        assert "Spot diagram analysis was performed." in result
        assert "Optimization reduced the merit function" in result

    def test_recommendations_section(self):
        """Report should always include a recommendations section."""
        result = generate_report("Test Lens", {})
        assert "## Recommendations" in result
        assert "_No recommendations at this time._" in result

    def test_decision_history_section(self):
        """Report should include traceable interactive design decisions."""
        result = generate_report(
            "Test Lens",
            {
                "decision_history": [
                    {
                        "stage": "starting_point",
                        "source": "recommended_timeout",
                        "chosen_value": {"path": "C:/samples/cooke.zmx"},
                        "rationale": "Decision timed out; recommended option adopted.",
                    }
                ]
            },
        )
        assert "## Design Decisions" in result
        assert "| starting_point | recommended_timeout |" in result
        assert "C:/samples/cooke.zmx" in result

    def test_real_optimization_iterations_section(self):
        """Report should show real phase acceptance and aberration balance history."""
        result = generate_report(
            "Test Lens",
            {
                "optimization_history": [
                    {
                        "iteration": 1,
                        "optimization": {
                            "phase_history": [
                                {"phase": "local", "accepted": True},
                                {"phase": "global", "skipped": True},
                            ]
                        },
                        "comparison": {"improved": True, "best": "post"},
                        "aberration_balance": {
                            "status": "ok",
                            "balanced": False,
                            "post": {
                                "dominant_type": "spherical",
                                "dominant_share": 0.55,
                            },
                        },
                    }
                ]
            },
        )

        assert "## Real Optimization Iterations" in result
        assert "local:accepted, global:skipped" in result
        assert "spherical share=0.550" in result

    def test_manufacturability_section(self):
        """Report should include real manufacturability evidence and violations."""
        result = generate_report(
            "Test Lens",
            {
                "manufacturability": {
                    "passed": False,
                    "limits": {"min_edge_glass_mm": 0.5},
                    "operand_evidence": [
                        {
                            "operand": "MNEG",
                            "status": "violation",
                            "value": 0.2,
                            "target": 0.5,
                            "explicit": True,
                            "description": "Minimum glass edge thickness",
                        }
                    ],
                    "violations": [
                        {
                            "operand": "MNEG",
                            "value": 0.2,
                            "target": 0.5,
                        }
                    ],
                }
            },
        )

        assert "## Manufacturability Constraints" in result
        assert "**Passed:** No" in result
        assert "| MNEG | violation | 0.2 | 0.5 | yes |" in result
        assert "### Violations" in result


class TestGenerateReportFileOutput:
    """Tests for file output behavior."""

    def test_writes_to_file_when_output_path_given(self, tmp_path: Path):
        """Report should be written to disk when output_path is provided."""
        out_file = tmp_path / "report.md"
        result = generate_report("Test Lens", {}, output_path=str(out_file))
        assert out_file.exists()
        assert out_file.read_text(encoding="utf-8") == result

    def test_returns_string_even_when_writing_file(self, tmp_path: Path):
        """Function should still return the Markdown string when writing to file."""
        out_file = tmp_path / "report.md"
        result = generate_report("Test Lens", {}, output_path=str(out_file))
        assert isinstance(result, str)
        assert result.startswith("# Optical Analysis Report: Test Lens")


class TestGenerateReportFullCoverage:
    """Integration-style tests with all data populated."""

    def test_full_report(self, tmp_path: Path):
        """Report with every section present should be well-formed."""
        analyses = {
            "efl": 25.0,
            "f_number": 1.4,
            "ttl": 18.0,
            "aperture": 17.9,
            "mtf": MTFResult(
                analysis_type="MTF",
                data={},
                timestamp=datetime.now(timezone.utc),
                system_name="Full Lens",
                frequencies=[0.0, 10.0, 20.0, 30.0],
                mtf_values={
                    "On-Axis T": [1.0, 0.95, 0.85, 0.7],
                    "On-Axis S": [1.0, 0.93, 0.82, 0.68],
                },
                field_data={},
            ),
            "spot": SpotDiagramResult(
                analysis_type="SpotDiagram",
                data={},
                timestamp=datetime.now(timezone.utc),
                system_name="Full Lens",
                coordinates={},
                rms_radius={"On-Axis": 2.5, "Corner": 6.3},
                geo_radius={},
                field_positions=[],
            ),
        }
        optimization = OptimizationResult(
            initial_merit=15.0,
            final_merit=3.5,
            iterations=20,
            improved=True,
        )
        out_file = tmp_path / "full_report.md"
        result = generate_report(
            "Full Lens", analyses, optimization=optimization, output_path=str(out_file)
        )

        assert "# Optical Analysis Report: Full Lens" in result
        assert "## System Parameters" in result
        assert "## MTF Results" in result
        assert "## Spot Diagram Results" in result
        assert "## Optimization History" in result
        assert "## Analysis Summary" in result
        assert "## Recommendations" in result
        assert out_file.exists()
