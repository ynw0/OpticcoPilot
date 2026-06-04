"""Markdown report generator for optical analysis results."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader

from opticcopilot.core.logging_config import get_logger
from opticcopilot.core.types import OptimizationResult
from opticcopilot.reports.charts import (
    generate_field_curvature_chart,
    generate_mtf_chart,
    generate_spot_chart,
)

logger = get_logger(__name__)


def generate_report(
    system_name: str,
    analyses: dict[str, Any],
    optimization: OptimizationResult | None = None,
    output_path: str | None = None,
    format: str = "markdown",
) -> str | dict:
    """Generate a report from optical analysis results.

    Args:
        system_name: Name of the optical system.
        analyses: Dictionary containing analysis results and system parameters.
            Supported keys: 'mtf' (MTFResult), 'spot' (SpotDiagramResult),
            'efl', 'f_number', 'ttl', 'aperture'.
        optimization: Optional optimization result to include.
        output_path: If provided, the report is written to this file path.
        format: Report format. Supported: 'markdown' (default), 'html', 'pdf'.

    Returns:
        For 'markdown': a string containing the Markdown report.
        For 'html' and 'pdf': a dict with 'ok': False and error info until
        those formats are implemented in Tasks 8-9.
    """
    if format is None:
        format = "markdown"

    if format == "markdown":
        return _generate_markdown_report(system_name, analyses, optimization, output_path)
    elif format == "html":
        # Will be wired in Task 8
        return _generate_html_report(system_name, analyses, optimization, output_path)
    elif format == "pdf":
        # Will be wired in Task 9
        return _generate_pdf_report(system_name, analyses, optimization, output_path)
    else:
        raise ValueError(f"Unsupported format: {format}")


def _generate_markdown_report(
    system_name: str,
    analyses: dict[str, Any],
    optimization: OptimizationResult | None = None,
    output_path: str | None = None,
) -> str:
    lines: list[str] = []

    _append_title(lines, system_name)
    _append_timestamp(lines)
    _append_system_parameters(lines, analyses)
    _append_system_layout(lines, analyses)
    _append_mtf_results(lines, analyses)
    _append_spot_results(lines, analyses)
    _append_optimization_history(lines, optimization)
    _append_real_optimization_iterations(lines, analyses)
    _append_decision_history(lines, analyses)
    _append_manufacturability(lines, analyses)
    _append_analysis_summary(lines, analyses, optimization)
    _append_recommendations(lines, analyses)

    report = "\n".join(lines)

    if output_path is not None:
        try:
            Path(output_path).write_text(report, encoding="utf-8")
        except (OSError, ValueError) as exc:
            logger.error(
                "Failed to write report to file",
                path=output_path,
                error=str(exc),
                error_type=type(exc).__name__,
            )
            return ""

    return report


def _to_dict(value: Any) -> Any:
    if value is None:
        return None
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if isinstance(value, dict):
        return value
    return None


def _build_optimization_history(
    analyses: dict[str, Any], optimization: OptimizationResult | None
) -> list[dict] | None:
    history = analyses.get("optimization_history")
    if history is not None:
        return history
    if optimization is None:
        return None
    return [
        {
            "step": "Initial",
            "merit_function": f"{optimization.initial_merit:.6f}",
            "cycles": "0",
        },
        {
            "step": "Final",
            "merit_function": f"{optimization.final_merit:.6f}",
            "cycles": str(optimization.iterations),
        },
    ]


def _build_engineering_analysis(
    analyses: dict[str, Any], optimization: OptimizationResult | None
) -> str | None:
    analysis = analyses.get("engineering_analysis")
    if analysis is not None:
        return analysis
    ai = analyses.get("ai_interpretation") or {}
    if isinstance(ai, dict) and ai.get("summary"):
        return str(ai.get("summary"))
    interpretation = analyses.get("interpretation") or {}
    if isinstance(interpretation, dict):
        summary = interpretation.get("summary")
        recommendations = interpretation.get("recommendations") or []
        if summary:
            return "\n".join([str(summary), *[str(item) for item in recommendations]])
    parts: list[str] = []
    if "mtf" in analyses:
        parts.append("MTF analysis was performed.")
    if "spot" in analyses:
        parts.append("Spot diagram analysis was performed.")
    ai = analyses.get("ai_interpretation") or {}
    if isinstance(ai, dict) and ai.get("summary"):
        parts.append(str(ai.get("summary")))
    elif isinstance(analyses.get("interpretation"), dict) and analyses["interpretation"].get("summary"):
        parts.append(str(analyses["interpretation"].get("summary")))
    if optimization is not None:
        if optimization.improved:
            parts.append(
                f"Optimization reduced the merit function from "
                f"{optimization.initial_merit:.6f} to {optimization.final_merit:.6f} "
                f"over {optimization.iterations} iterations."
            )
        else:
            parts.append(
                f"Optimization did not improve the merit function "
                f"({optimization.initial_merit:.6f} to {optimization.final_merit:.6f})."
            )
    return " ".join(parts) if parts else None


def _build_recommendations(analyses: dict[str, Any]) -> str:
    recommendations = analyses.get("recommendations")
    if recommendations is not None:
        return recommendations

    recs: list[str] = []

    mtf = analyses.get("mtf", {})
    if mtf:
        mtf_values = mtf.get("mtf_values", {}) if isinstance(mtf, dict) else {}
        for field, values in mtf_values.items():
            if values and min(values) < 0.3:
                recs.append(
                    f"Improve MTF at {field}: check spherical aberration, "
                    "defocus, or add aspheric surfaces."
                )

    spot = analyses.get("spot", {})
    if spot:
        rms_radius = spot.get("rms_radius", {}) if isinstance(spot, dict) else {}
        for field, value in rms_radius.items():
            if value > 2.0:
                recs.append(
                    f"Reduce spot size at {field}: optimize field curvature "
                    "or add correction elements."
                )

    distortion = analyses.get("distortion", 0)
    if isinstance(distortion, (int, float)) and distortion > 5.0:
        recs.append(
            "Reduce distortion: add symmetric stop position or use aspheric surfaces."
        )

    cra = analyses.get("cra", 0)
    if isinstance(cra, (int, float)) and cra > 30.0:
        recs.append("Reduce CRA: move stop toward object or add field lens.")

    return "\n".join(recs) if recs else "_No recommendations at this time._"


def _generate_html_report(
    system_name: str,
    analyses: dict[str, Any],
    optimization: OptimizationResult | None = None,
    output_path: str | None = None,
) -> str:
    env = Environment(loader=FileSystemLoader(str(Path(__file__).parent / "templates")))
    template = env.get_template("report_template.html")

    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    context = {
        "system_name": system_name,
        "timestamp": timestamp,
        "requirements": analyses.get("requirements"),
        "lens_structure": analyses.get("lens_structure") or _build_lens_structure(analyses),
        "optimization_history": _build_optimization_history(analyses, optimization),
        "prescription": analyses.get("prescription") or _build_lens_structure(analyses),
        "mtf_table": analyses.get("mtf_table") or _build_mtf_table(analyses),
        "mtf_chart": generate_mtf_chart(_to_dict(analyses.get("mtf"))),
        "spot_table": analyses.get("spot_table") or _build_spot_table(analyses),
        "spot_chart": generate_spot_chart(_to_dict(analyses.get("spot"))),
        "distortion_data": analyses.get("distortion_data"),
        "cra_data": analyses.get("cra_data"),
        "field_curvature_chart": generate_field_curvature_chart(
            _to_dict(analyses.get("field_curvature"))
        ),
        "engineering_analysis": _build_engineering_analysis(analyses, optimization),
        "decision_history": analyses.get("decision_history") or [],
        "recommendations": _build_recommendations(analyses),
    }

    html = template.render(**context)

    if output_path is not None:
        try:
            Path(output_path).write_text(html, encoding="utf-8")
        except (OSError, ValueError) as exc:
            logger.error(
                "Failed to write HTML report to file",
                path=output_path,
                error=str(exc),
                error_type=type(exc).__name__,
            )
            return ""

    return html


def _generate_pdf_report(
    system_name: str,
    analyses: dict[str, Any],
    optimization: OptimizationResult | None = None,
    output_path: str | None = None,
) -> str:
    """Generate a PDF report from optical analysis results.

    Args:
        system_name: Name of the optical system.
        analyses: Dictionary containing analysis results and system parameters.
        optimization: Optional optimization result to include.
        output_path: If provided, the PDF is written to this file path.
            If None, a temp path is generated with timestamp.

    Returns:
        Path to the generated PDF file.

    Raises:
        ImportError: If WeasyPrint is not installed.
    """
    html = _generate_html_report(system_name, analyses, optimization, output_path=None)

    if not output_path:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        output_path = f"/tmp/opticcopilot_report_{timestamp}.pdf"

    try:
        from weasyprint import HTML as WeasyHTML

        WeasyHTML(string=html).write_pdf(output_path)
    except ImportError:
        raise ImportError(
            "WeasyPrint is required for PDF generation. "
            "Install with: pip install opticcopilot[report]"
        )

    return output_path


def _append_title(lines: list[str], system_name: str) -> None:
    lines.append(f"# Optical Analysis Report: {system_name}")
    lines.append("")


def _append_timestamp(lines: list[str]) -> None:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    lines.append(f"**Generated:** {now}")
    lines.append("")


def _append_system_parameters(lines: list[str], analyses: dict[str, Any]) -> None:
    params = {}
    for key in ("focal_length", "efl", "f_number", "ttl", "aperture", "field_angle", "wavelength", "rms_spot", "worst_rms_spot", "strehl", "mtf_50"):
        if key in analyses:
            params[key] = analyses[key]

    if not params:
        return

    lines.append("## System Parameters")
    lines.append("")
    for key, value in params.items():
        label = key.replace("_", " ").title()
        lines.append(f"- **{label}:** {value}")
    lines.append("")


def _append_system_layout(lines: list[str], analyses: dict[str, Any]) -> None:
    rows = _build_lens_structure(analyses)
    if not rows:
        return
    lines.append("## System Layout")
    lines.append("")
    lines.append("| Surface | Type | Radius | Thickness | Semi-Diameter | Glass |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for row in rows:
        lines.append(
            "| "
            + " | ".join(
                _markdown_cell(row.get(key, ""))
                for key in ("surface", "type", "radius", "thickness", "diameter", "material")
            )
            + " |"
        )
    lines.append("")


def _append_mtf_results(lines: list[str], analyses: dict[str, Any]) -> None:
    mtf = analyses.get("mtf")
    if mtf is None:
        return

    lines.append("## MTF Results")
    lines.append("")

    frequencies = getattr(mtf, "frequencies", None) or mtf.get("frequencies", [])
    mtf_values = getattr(mtf, "mtf_values", None) or mtf.get("mtf_values", {})

    if not frequencies or not mtf_values:
        lines.append("No MTF data available.")
        lines.append("")
        return

    header = ["Field / Character"] + [f"{f:.2f}" for f in frequencies]
    lines.append("| " + " | ".join(header) + " |")
    lines.append("|" + "|".join(" --- " for _ in header) + "|")

    for field_name, values in mtf_values.items():
        row = [field_name] + [f"{v:.4f}" for v in values]
        lines.append("| " + " | ".join(row) + " |")

    lines.append("")


def _append_spot_results(lines: list[str], analyses: dict[str, Any]) -> None:
    spot = analyses.get("spot")
    if spot is None:
        return

    lines.append("## Spot Diagram Results")
    lines.append("")

    rms_radius = getattr(spot, "rms_radius", None) or spot.get("rms_radius", {})

    if not rms_radius:
        lines.append("No spot diagram data available.")
        lines.append("")
        return

    lines.append("| Field | RMS Radius (μm) |")
    lines.append("| --- | --- |")
    for field_name, value in rms_radius.items():
        lines.append(f"| {field_name} | {value:.4f} |")
    lines.append("")


def _append_optimization_history(
    lines: list[str], optimization: OptimizationResult | None
) -> None:
    if optimization is None:
        return

    lines.append("## Optimization History")
    lines.append("")
    lines.append(f"- **Initial Merit:** {optimization.initial_merit:.6f}")
    lines.append(f"- **Final Merit:** {optimization.final_merit:.6f}")
    lines.append(f"- **Iterations:** {optimization.iterations}")
    lines.append(f"- **Improved:** {'Yes' if optimization.improved else 'No'}")
    lines.append("")


def _append_real_optimization_iterations(lines: list[str], analyses: dict[str, Any]) -> None:
    history = analyses.get("optimization_history")
    if not isinstance(history, list) or not history:
        return

    rows: list[tuple[str, str, str, str, str]] = []
    for entry in history:
        if not isinstance(entry, dict) or not isinstance(entry.get("comparison"), dict):
            continue
        iteration = str(entry.get("iteration", ""))
        comparison = entry.get("comparison", {})
        phases = _format_phase_history(entry.get("optimization", {}).get("phase_history"))
        balance = _format_aberration_balance(entry.get("aberration_balance"))
        rows.append(
            (
                iteration,
                "yes" if comparison.get("improved") else "no",
                _format_report_value(comparison.get("best")),
                phases,
                balance,
            )
        )

    if not rows:
        return

    lines.append("## Real Optimization Iterations")
    lines.append("")
    lines.append("| Iteration | Accepted by Analysis | Best | Zemax Phases | Aberration Balance |")
    lines.append("| --- | --- | --- | --- | --- |")
    for row in rows:
        cells = [_markdown_cell(item) for item in row]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")


def _format_phase_history(value: Any) -> str:
    if not isinstance(value, list):
        return ""
    parts: list[str] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        phase = str(item.get("phase") or "")
        if item.get("skipped"):
            state = "skipped"
        elif item.get("accepted"):
            state = "accepted"
        else:
            state = "rejected"
        parts.append(f"{phase}:{state}")
    return ", ".join(parts)


def _format_aberration_balance(value: Any) -> str:
    if not isinstance(value, dict):
        return ""
    if value.get("status") != "ok":
        return str(value.get("status") or "")
    post = value.get("post") if isinstance(value.get("post"), dict) else {}
    dominant = post.get("dominant_type") or ""
    share = post.get("dominant_share")
    balanced = "balanced" if value.get("balanced") else "not balanced"
    try:
        share_text = f"{float(share):.3f}"
    except (TypeError, ValueError):
        share_text = ""
    return f"{dominant} share={share_text} ({balanced})".strip()


def _append_decision_history(lines: list[str], analyses: dict[str, Any]) -> None:
    decisions = analyses.get("decision_history") or []
    if not decisions:
        return

    lines.append("## Design Decisions")
    lines.append("")
    lines.append("| Stage | Source | Chosen Value | Rationale |")
    lines.append("| --- | --- | --- | --- |")
    for decision in decisions:
        if not isinstance(decision, dict):
            continue
        stage = _markdown_cell(decision.get("stage") or decision.get("decision_id") or "")
        source = _markdown_cell(decision.get("source") or "")
        chosen = _markdown_cell(_format_report_value(decision.get("chosen_value")))
        rationale = _markdown_cell(decision.get("rationale") or "")
        lines.append(f"| {stage} | {source} | {chosen} | {rationale} |")
    lines.append("")


def _append_manufacturability(lines: list[str], analyses: dict[str, Any]) -> None:
    manufacturing = analyses.get("manufacturability")
    if not isinstance(manufacturing, dict):
        return

    lines.append("## Manufacturability Constraints")
    lines.append("")
    lines.append(f"- **Passed:** {'Yes' if manufacturing.get('passed') else 'No'}")
    limits = manufacturing.get("limits")
    if isinstance(limits, dict) and limits:
        limit_text = ", ".join(
            f"{key}={value}" for key, value in sorted(limits.items())
        )
        lines.append(f"- **Limits:** {limit_text}")
    lines.append("")

    evidence = manufacturing.get("operand_evidence")
    if isinstance(evidence, list) and evidence:
        lines.append("| Operand | Status | Value | Target | Explicit | Description |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for row in evidence:
            if not isinstance(row, dict):
                continue
            cells = [
                row.get("operand", ""),
                row.get("status", ""),
                _format_report_value(row.get("value", "")),
                _format_report_value(row.get("target", "")),
                "yes" if row.get("explicit") else "no",
                row.get("description", "") or row.get("error", ""),
            ]
            lines.append("| " + " | ".join(_markdown_cell(cell) for cell in cells) + " |")
        lines.append("")

    violations = manufacturing.get("violations")
    if isinstance(violations, list) and violations:
        lines.append("### Violations")
        lines.append("")
        for item in violations[:20]:
            lines.append(f"- {_format_report_value(item)}")
        lines.append("")


def _format_report_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except TypeError:
        return str(value)


def _markdown_cell(value: Any) -> str:
    text = str(value)
    return text.replace("\n", " ").replace("|", "\\|")


def _append_analysis_summary(
    lines: list[str], analyses: dict[str, Any], optimization: OptimizationResult | None
) -> None:
    lines.append("## Analysis Summary")
    lines.append("")

    parts: list[str] = []

    if "mtf" in analyses:
        parts.append("MTF analysis was performed.")
    if "spot" in analyses:
        parts.append("Spot diagram analysis was performed.")
    if optimization is not None:
        if optimization.improved:
            parts.append(
                f"Optimization reduced the merit function from "
                f"{optimization.initial_merit:.6f} to {optimization.final_merit:.6f} "
                f"over {optimization.iterations} iterations."
            )
        else:
            parts.append(
                f"Optimization did not improve the merit function "
                f"({optimization.initial_merit:.6f} to {optimization.final_merit:.6f})."
            )

    if not parts:
        parts.append("No analyses were provided for this report.")

    lines.append(" ".join(parts))
    lines.append("")


def _append_recommendations(lines: list[str], analyses: dict[str, Any]) -> None:
    lines.append("## Recommendations")
    lines.append("")
    content = _build_recommendations(analyses)
    lines.append(content)
    lines.append("")


def _build_lens_structure(analyses: dict[str, Any]) -> list[dict[str, Any]]:
    layout = analyses.get("system_layout") or {}
    data = layout.get("data", {}) if isinstance(layout, dict) else {}
    surfaces = data.get("surfaces") or []
    rows: list[dict[str, Any]] = []
    for surface in surfaces:
        if not isinstance(surface, dict):
            continue
        rows.append(
            {
                "surface": surface.get("label") or surface.get("index"),
                "type": surface.get("type") or ("STOP" if surface.get("is_stop") else ""),
                "comment": surface.get("comment") or "",
                "radius": _format_report_value(surface.get("radius")),
                "thickness": _format_report_value(surface.get("thickness")),
                "diameter": _format_report_value(surface.get("diameter") or surface.get("semi_diameter")),
                "material": surface.get("glass") or "",
            }
        )
    return rows


def _build_mtf_table(analyses: dict[str, Any]) -> list[dict[str, Any]]:
    mtf = analyses.get("mtf") or {}
    if not isinstance(mtf, dict):
        return []
    frequencies = mtf.get("frequencies") or []
    values = mtf.get("mtf_values") or {}
    rows: list[dict[str, Any]] = []
    if not isinstance(values, dict):
        return rows
    for name, series in values.items():
        if not isinstance(series, list) or not series:
            continue
        for idx in (0, len(series) // 2, len(series) - 1):
            freq = frequencies[idx] if idx < len(frequencies) else idx
            rows.append(
                {
                    "field": name,
                    "frequency": _format_report_value(freq),
                    "tangential": _format_report_value(series[idx]),
                    "sagittal": "",
                }
            )
    return rows


def _build_spot_table(analyses: dict[str, Any]) -> list[dict[str, Any]]:
    spot = analyses.get("spot") or {}
    if not isinstance(spot, dict):
        return []
    rms = spot.get("rms_radius") or {}
    geo = spot.get("geo_radius") or {}
    rows: list[dict[str, Any]] = []
    for field, value in rms.items():
        rows.append(
            {
                "field": field,
                "wavelength": "all",
                "rms_radius": _format_report_value(value),
                "geo_radius": _format_report_value(geo.get(field)),
            }
        )
    return rows
