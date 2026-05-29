---
name: report-generation
description: How to generate engineering reports (now supports Markdown, HTML, PDF)
domain: optical-engineering
requires: opticcopilot
version: 0.2.0
---

## Purpose
Guide the AI in generating structured engineering reports from optical analysis results, now supporting Markdown, HTML, and PDF output formats.

## Workflow
1. **Collect Data** — Gather analysis results, system parameters, and performance metrics
2. **Choose Format** — Select Markdown for quick sharing, HTML for web viewing, or PDF for formal delivery
3. **Select Template** — Pick a report template (analysis summary, design review, tolerance budget)
4. **Populate Sections** — Fill in optical layout, performance tables, plots, and conclusions
5. **Add Narrative** — Write context, design intent, and recommendations in plain language
6. **Generate Output** — Render the report in the chosen format
7. **Review and Refine** — Check for completeness, clarity, and correct units
8. **Export and Share** — Save to file or return as a string for further processing

## Tool Usage
- `collect_analysis_data(system)` → gather MTF, spot, ray fan, and distortion results
- `choose_report_format("markdown" | "html" | "pdf")` → set output format
- `load_report_template(template_name)` → load a predefined report structure
- `add_section(report, title, content)` → append a section with text, tables, or image paths
- `add_performance_table(report, metrics)` → insert a formatted performance summary table
- `generate_report(report)` → render the final report in the selected format
- `save_report(report, path)` → write the report to a file

## Supported Formats
- **Markdown** — Lightweight, version-control friendly, renders in most documentation platforms
- **HTML** — Rich formatting with embedded images and tables, viewable in any browser
- **PDF** — Formal, printable output suitable for client delivery and archival

## Examples
### Example: Generate a Design Review PDF
1. `data = collect_analysis_data(system)` — gather all current results
2. `choose_report_format("pdf")` — select PDF output
3. `report = load_report_template("design_review")` — load design review template
4. `add_section(report, "System Overview", "50mm f/2.8 objective, 5 elements")` — add narrative
5. `add_performance_table(report, data["metrics"])` — insert MTF and spot size table
6. `add_section(report, "Conclusion", "Design meets all specifications.")` — add conclusion
7. `pdf = generate_report(report)` — render PDF
8. `save_report(pdf, "design_review.pdf")` — save to file

## Limitations
- PDF generation requires a working weasyprint or similar rendering backend
- Embedded images must be available as file paths; base64 encoding is not supported
- Large reports (100+ pages) may require increased memory during PDF rendering
- HTML reports may vary in appearance across browsers; test before formal delivery
- Markdown does not support embedded images in all viewers; prefer HTML or PDF for visual-heavy reports

## Failure Handling
- If PDF generation fails: Verify the rendering backend is installed, check image file paths, reduce report size
- If HTML output is malformed: Validate image paths, ensure table data is rectangular, check for special characters in narrative
- If Markdown tables break: Ensure consistent column counts, escape pipe characters in text
- If report template is missing: Fall back to a generic template, or build the report section by section manually
