"""API route for report generation."""

from __future__ import annotations

import logging
from pathlib import Path

from opticcopilot.config import get_settings
from opticcopilot.tools.registry import ToolRegistry, register_all
from opticcopilot.tools.schemas import StructuredError, format_not_supported
from opticcopilot.tools.tool_router import ToolRouter

logger = logging.getLogger(__name__)

VALID_FORMATS = {"markdown", "html", "pdf"}


def report(request: dict | None = None) -> dict:
    """Report endpoint - generates an optical analysis report.

    Accepts a request dict with system identifier and desired format,
    calls the ``generate_report`` tool, and returns the structured result.
    For ``html`` and ``pdf`` formats the underlying report generator is
    invoked directly because the tool schema currently only exposes
    markdown generation.

    Args:
        request: Dict containing ``system_id`` and ``format``
            (``markdown`` | ``html`` | ``pdf``). Optional keys:
            ``analyses``, ``system_data``.

    Returns:
        Structured response: ``{"ok": True, "data": {...}}`` or
        ``{"ok": False, "error": {...}}``.
    """
    request = request or {}

    system_id = request.get("system_id")
    if not system_id:
        return {
            "ok": False,
            "error": StructuredError(
                code="validation_error",
                message="Missing required field: system_id",
            ).model_dump(),
        }

    fmt = request.get("format", "markdown")
    if not isinstance(fmt, str):
        fmt = str(fmt)
    fmt = fmt.lower()

    if fmt not in VALID_FORMATS:
        return {
            "ok": False,
            "error": StructuredError(
                code=format_not_supported,
                message=f"Unsupported format: {fmt}. Valid: {sorted(VALID_FORMATS)}",
            ).model_dump(),
        }

    output_path = None
    if fmt == "html":
        safe_id = Path(str(system_id)).stem.replace(" ", "_")
        output_dir = Path(get_settings().web.outputs_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = str(output_dir / f"{safe_id}_report.html")
    elif fmt == "pdf":
        safe_id = Path(str(system_id)).stem.replace(" ", "_")
        output_dir = Path(get_settings().web.outputs_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = str(output_dir / f"{safe_id}_report.pdf")

    analyses = request.get("analyses")
    system_data = request.get("system_data")

    tool_params: dict[str, object] = {"system_id": system_id}
    if output_path is not None:
        tool_params["output_path"] = output_path
    if analyses is not None:
        tool_params["analyses"] = analyses
    if system_data is not None:
        tool_params["system_data"] = system_data

    registry = ToolRegistry()
    register_all(registry)
    router = ToolRouter(registry=registry)

    try:
        result = router.execute("generate_report", **tool_params)
    except Exception as exc:
        logger.error("generate_report failed: %s", exc, exc_info=True)
        return {
            "ok": False,
            "error": StructuredError(
                code="unknown_error",
                message=f"Tool execution failed: {exc}",
            ).model_dump(),
        }

    if not result.success:
        return {"ok": False, "error": result.error}

    data = result.data or {}

    # Use generate_report result directly - ToolRouter handles all report generation
    enhanced_report = data.get("report_text", "")

    if fmt in ("html", "pdf"):
        try:
            from opticcopilot.reports.generator import generate_report as _gen_report

            report_result = _gen_report(
                system_name=system_id,
                analyses=analyses or {},
                output_path=output_path,
                format=fmt,
            )
            if fmt == "html":
                data = {
                    "report_text": report_result,
                    "enhanced_report": enhanced_report,
                    "path": output_path,
                    "format": fmt,
                }
            else:
                data = {
                    "report_path": report_result,
                    "enhanced_report": enhanced_report,
                    "path": report_result,
                    "format": fmt,
                }
        except Exception as exc:
            logger.error("Report format conversion failed: %s", exc, exc_info=True)
            return {
                "ok": False,
                "error": StructuredError(
                    code=format_not_supported,
                    message=f"Failed to generate {fmt} report: {exc}",
                ).model_dump(),
            }
    else:
        data = {
            "report_text": data.get("report_text", ""),
            "enhanced_report": enhanced_report,
            "path": data.get("path"),
            "format": fmt,
        }

    return {
        "ok": True,
        "data": {
            "report_text": data.get("report_text", ""),
            "enhanced_report": enhanced_report,
            "path": data.get("path"),
            "format": fmt,
        },
    }
