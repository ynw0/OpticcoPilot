"""Reporting tools for OpticCopilot.

Tools that generate optical analysis reports.
"""

from __future__ import annotations

from typing import Any

import logging

from opticcopilot.tools.schemas import (
    GenerateReportInput,
    GenerateReportOutput,
    ToolResult,
)
from opticcopilot.tools.error_handler import handle_tool_errors

logger = logging.getLogger(__name__)


@handle_tool_errors("generate_report")
def generate_report(**kwargs: Any) -> ToolResult:
    """Generate an optical analysis report."""
    inp = GenerateReportInput(**kwargs)
    from opticcopilot.reports.generator import generate_report

    analyses = inp.analyses or {}
    if inp.system_data:
        analyses = {**analyses, **inp.system_data}

    report_text = generate_report(
        system_name=inp.system_id,
        analyses=analyses,
        output_path=inp.output_path,
    )
    return ToolResult.ok(
        GenerateReportOutput(
            report_text=report_text,
            path=inp.output_path,
            success=True,
        ).model_dump()
    )
