"""Unit tests for HTML report generation (Phase 6)."""

from __future__ import annotations

from opticcopilot.reports.generator import generate_report


class TestHtmlReportSections:
    """Verify all 10 required sections appear in HTML output."""

    REQUIRED_SECTIONS = [
        "requirements",
        "lens-structure",
        "optimization-history",
        "prescription",
        "mtf",
        "spot",
        "distortion",
        "cra",
        "field-curvature",
        "engineering-analysis",
        "design-decisions",
        "recommendations",
    ]

    def test_all_section_ids_present(self):
        """HTML output must contain id attributes for all 10+1 sections."""
        html = generate_report("Test System", {}, format="html")
        for section_id in self.REQUIRED_SECTIONS:
            assert f'id="{section_id}"' in html, f"Missing section: {section_id}"

    def test_html_is_valid_structure(self):
        """HTML must have doctype, html, head, body tags."""
        html = generate_report("Valid", {}, format="html")
        assert "<!DOCTYPE html>" in html
        assert "<html" in html
        assert "<head>" in html
        assert "</head>" in html
        assert "<body>" in html
        assert "</body>" in html
        assert "</html>" in html

    def test_system_name_in_title(self):
        """HTML title must include the system name."""
        html = generate_report("Cooke Triplet", {}, format="html")
        assert "<title>Optical Analysis Report: Cooke Triplet</title>" in html

    def test_decision_history_section_renders(self):
        """HTML report should include traceable design decisions."""
        html = generate_report(
            "Decision Lens",
            {
                "decision_history": [
                    {
                        "stage": "optimization_strategy",
                        "source": "auto",
                        "chosen_value": {"strategy": "local_then_hammer"},
                        "rationale": "Recommended for this target.",
                    }
                ]
            },
            format="html",
        )
        assert "Design Decisions" in html
        assert "optimization_strategy" in html
        assert "local_then_hammer" in html


class TestHtmlReportDegradation:
    """Verify graceful degradation when data is missing."""

    def test_empty_analyses_does_not_crash(self):
        """Empty analyses dict produces complete HTML with fallback text."""
        html = generate_report("Empty", {}, format="html")
        assert len(html) > 0
        assert "Data not available" in html

    def test_partial_analyses_renders_available_sections(self):
        """Partial data renders available sections and fallback for rest."""
        analyses = {
            "efl": 50.0,
            "f_number": 4.0,
            "lens_structure": [{"surface": "1", "radius": "50.0"}],
        }
        html = generate_report("Partial", analyses, format="html")
        assert "50.0" in html
        assert "Data not available" in html

    def test_malformed_data_no_crash(self):
        """Malformed/invalid data must not crash HTML generation."""
        html = generate_report("Malformed", {"mtf": None, "spot": 123}, format="html")
        assert "<!DOCTYPE html>" in html


class TestHtmlReportSelfContained:
    """Verify HTML output is self-contained (no CDN or external refs)."""

    def test_no_external_css_links(self):
        """HTML must not contain external CSS link tags."""
        html = generate_report("Self", {}, format="html")
        assert 'href="http' not in html
        assert 'href="https' not in html

    def test_no_external_scripts(self):
        """HTML must not contain external script tags."""
        html = generate_report("Self", {}, format="html")
        assert 'src="http' not in html
        assert 'src="https' not in html

    def test_no_external_img_sources(self):
        """All images must be embedded as base64, no external URLs."""
        html = generate_report("Self", {}, format="html")
        import re
        img_tags = re.findall(r'<img[^>]*src="([^"]*)"[^>]*>', html)
        for src in img_tags:
            assert src.startswith("data:image/png;base64,"), f"External img src: {src}"

    def test_css_is_inline(self):
        """All CSS must be inline within style tags."""
        html = generate_report("Self", {}, format="html")
        assert "<style>" in html
        assert "</style>" in html


class TestHtmlReportFormatRouting:
    """Verify format routing returns correct content types."""

    def test_format_html_returns_string(self):
        """format='html' must return a string."""
        result = generate_report("Format", {}, format="html")
        assert isinstance(result, str)

    def test_format_markdown_returns_string(self):
        """format='markdown' must return a string (backward compat)."""
        result = generate_report("Format", {}, format="markdown")
        assert isinstance(result, str)
        assert "# Optical Analysis Report" in result

    def test_format_none_defaults_to_markdown(self):
        """format=None must default to markdown."""
        result = generate_report("Default", {}, format=None)
        assert isinstance(result, str)
        assert result.startswith("# Optical Analysis Report")

    def test_format_html_contains_no_markdown_heading(self):
        """HTML output must not contain raw Markdown headings."""
        html = generate_report("HtmlOnly", {}, format="html")
        assert "# Optical Analysis Report" not in html
