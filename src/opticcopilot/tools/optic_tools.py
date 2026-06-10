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
    search_lens_cases,
    search_optical_knowledge,
)
from opticcopilot.tools.lens_ops import (
    analyze_lens,
    create_lens_system,
    open_lens_file,
    optimize_lens,
    save_lens_file,
)
from opticcopilot.tools.reporting import (
    generate_report,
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
    from opticcopilot.tools.lens_ops import _load_requested_system
    from opticcopilot.zemax.merit import build_merit_function

    system, error = _load_requested_system("build_merit_function", inp.system_id)
    if error:
        return error
    template_or_config: str | dict[str, Any] = inp.merit_config or inp.template_name
    config = build_merit_function(
        system,
        template_or_config,
        inp.constraints,
    )
    return ToolResult.ok(
        BuildMeritFunctionOutput(
            operand_count=len(config.operands),
            operands=config.operands,
            success=True,
        ).model_dump()
    )
