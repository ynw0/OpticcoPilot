"""Unit tests for report chart generators (Phase 6)."""

from __future__ import annotations

from opticcopilot.reports.charts import (
    generate_field_curvature_chart,
    generate_mtf_chart,
    generate_spot_chart,
)


class TestMtfChart:
    """MTF chart generator tests."""

    def test_valid_data_returns_base64_png(self):
        result = generate_mtf_chart({
            "frequencies": [0, 50, 100],
            "mtf_values": {"Field 1": [1.0, 0.5, 0.1]},
        })
        assert result.startswith("data:image/png;base64,")

    def test_none_data_returns_placeholder(self):
        result = generate_mtf_chart(None)
        assert result.startswith("data:image/png;base64,")

    def test_empty_frequencies_returns_placeholder(self):
        result = generate_mtf_chart({"frequencies": [], "mtf_values": {}})
        assert result.startswith("data:image/png;base64,")

    def test_multiple_fields(self):
        result = generate_mtf_chart({
            "frequencies": [0, 30, 60, 90],
            "mtf_values": {
                "On-axis": [1.0, 0.8, 0.6, 0.4],
                "0.7 Field": [0.9, 0.7, 0.4, 0.2],
            },
        })
        assert result.startswith("data:image/png;base64,")
        assert len(result) > 1000


class TestSpotChart:
    """Spot diagram chart generator tests."""

    def test_valid_data_returns_base64_png(self):
        result = generate_spot_chart({
            "coordinates": {
                "Field 1": [(0, 0), (0.1, 0.05), (-0.05, 0.02)],
            },
            "rms_radius": {"Field 1": 1.5},
        })
        assert result.startswith("data:image/png;base64,")

    def test_none_data_returns_placeholder(self):
        result = generate_spot_chart(None)
        assert result.startswith("data:image/png;base64,")

    def test_empty_coordinates_returns_placeholder(self):
        result = generate_spot_chart({"coordinates": {}, "rms_radius": {}})
        assert result.startswith("data:image/png;base64,")

    def test_with_airy_disk(self):
        result = generate_spot_chart({
            "coordinates": {"Field 1": [(0, 0), (0.2, 0.1)]},
            "rms_radius": {"Field 1": 2.0},
            "airy_radius": 5.0,
        })
        assert result.startswith("data:image/png;base64,")


class TestFieldCurvatureChart:
    """Field curvature chart generator tests."""

    def test_valid_data_returns_base64_png(self):
        result = generate_field_curvature_chart({
            "field_angles": [0, 10, 20, 30],
            "tangential": [0.0, 0.05, 0.15, 0.30],
            "sagittal": [0.0, -0.02, -0.08, -0.20],
        })
        assert result.startswith("data:image/png;base64,")

    def test_none_data_returns_placeholder(self):
        result = generate_field_curvature_chart(None)
        assert result.startswith("data:image/png;base64,")

    def test_empty_angles_returns_placeholder(self):
        result = generate_field_curvature_chart({
            "field_angles": [],
            "tangential": [],
            "sagittal": [],
        })
        assert result.startswith("data:image/png;base64,")

    def test_tangential_only(self):
        result = generate_field_curvature_chart({
            "field_angles": [0, 15, 30],
            "tangential": [0.0, 0.1, 0.25],
            "sagittal": [],
        })
        assert result.startswith("data:image/png;base64,")


class TestChartEmbeddingInHtml:
    """Verify charts are embedded in HTML reports."""

    def test_html_contains_three_charts(self):
        from opticcopilot.reports.generator import generate_report

        analyses = {
            "mtf": {
                "frequencies": [0, 50, 100],
                "mtf_values": {"On-axis": [1.0, 0.5, 0.1]},
            },
            "spot": {
                "coordinates": {"Field 1": [(0, 0), (0.1, 0.05)]},
                "rms_radius": {"Field 1": 1.5},
            },
            "field_curvature": {
                "field_angles": [0, 10, 20],
                "tangential": [0.0, 0.05, 0.15],
                "sagittal": [0.0, -0.02, -0.08],
            },
        }
        html = generate_report("Chart Test", analyses, format="html")
        chart_count = html.count("data:image/png;base64,")
        assert chart_count == 3, f"Expected 3 charts, found {chart_count}"

    def test_html_with_empty_analyses_still_has_three_charts(self):
        from opticcopilot.reports.generator import generate_report

        html = generate_report("No Data", {}, format="html")
        chart_count = html.count("data:image/png;base64,")
        assert chart_count >= 3, f"Expected >=3 charts, found {chart_count}"


class TestChartSizeConstraints:
    """Verify charts respect size/DPI constraints."""

    def test_base64_size_within_limit(self):
        result = generate_mtf_chart({
            "frequencies": list(range(0, 200, 10)),
            "mtf_values": {
                f"Field {i}": [1.0 - j * 0.01 for j in range(20)]
                for i in range(4)
            },
        })
        base64_data = result.split("base64,", 1)[1]
        import base64
        decoded = base64.b64decode(base64_data)
        assert len(decoded) < 200 * 1024
