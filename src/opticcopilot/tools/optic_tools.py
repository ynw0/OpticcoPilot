"""Tool implementations for OpticCopilot.

All tools wrap existing zemax/, knowledge/, and reports/ modules.
- If Zemax is available → use real ZOS-API
- If not → return ToolResult.fail() with descriptive error

Zemax tools use the active local ZOS-API connection and never fabricate
optical results.

This module is a thin re-export layer; actual implementations live in
lens_ops, scanning, knowledge, reporting, and versioning sub-modules.
"""

from __future__ import annotations

from typing import Any

from opticcopilot.tools.knowledge import (
    build_intelligent_merit_tool,
    recommend_lens_form,
    search_lens_cases,
    search_optical_knowledge,
    tune_weights_tool,
)
from opticcopilot.tools.lens_ops import (
    analyze_lens,
    create_lens_system,
    open_lens_file,
    optimize_lens,
    save_lens_file,
)
from opticcopilot.tools.reporting import (
    explain_decision_tool,
    generate_report,
)
from opticcopilot.tools.scanning import (
    scan_asphere,
    scan_glass,
    scan_parameter,
    scan_radius,
    scan_stop,
    scan_thickness,
)
from opticcopilot.tools.schemas import (
    BuildMeritFunctionInput,
    BuildMeritFunctionOutput,
    ToolResult,
)
from opticcopilot.tools.error_handler import handle_tool_errors, requires_zemax
from opticcopilot.tools.versioning import (
    compare_versions,
    list_snapshots,
    restore_snapshot,
    save_snapshot,
)


@requires_zemax("build_merit_function")
def build_merit_function(**kwargs: Any) -> ToolResult:
    """Build a merit function."""
    inp = BuildMeritFunctionInput(**kwargs)
    from opticcopilot.zemax.connection import ZemaxConnection
    from opticcopilot.zemax.merit import build_merit_function

    config = build_merit_function(
        ZemaxConnection().primary_system,
        inp.template_name,
        inp.constraints,
    )
    return ToolResult.ok(
        BuildMeritFunctionOutput(
            operand_count=len(config.operands),
            success=True,
        ).model_dump()
    )
