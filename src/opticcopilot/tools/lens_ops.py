"""Lens operations for OpticCopilot.

Core lens system operations that wrap ZOS-API functionality.
Tools follow the mock-friendly dual-path pattern:
- If Zemax is available -> use real ZOS-API
- If not -> return ToolResult.fail() with descriptive error
"""

from __future__ import annotations

from typing import Any

import logging

from opticcopilot.tools.schemas import (
    AnalyzeLensInput,
    AnalyzeLensOutput,
    CreateLensSystemInput,
    CreateLensSystemOutput,
    OpenLensFileInput,
    OpenLensFileOutput,
    OptimizeLensInput,
    OptimizeLensOutput,
    SaveLensFileInput,
    SaveLensFileOutput,
    ToolError,
    ToolResult,
)
from opticcopilot.tools.error_handler import requires_zemax

logger = logging.getLogger(__name__)


@requires_zemax("create_lens_system")
def create_lens_system(**kwargs: Any) -> ToolResult:
    """Create a new lens system."""
    inp = CreateLensSystemInput(**kwargs)
    from opticcopilot.zemax.aperture import set_aperture
    from opticcopilot.zemax.fields import set_fields
    from opticcopilot.zemax.system import new_system
    from opticcopilot.zemax.wavelengths import set_wavelengths

    system = new_system()
    system.Title = inp.name
    set_wavelengths(system, inp.wavelengths)
    set_fields(system, inp.fields)
    set_aperture(system, inp.aperture)
    return ToolResult.ok(
        CreateLensSystemOutput(
            system_id=str(id(system)),
            prescription={},
            success=True,
        ).model_dump()
    )


@requires_zemax("open_lens_file")
def open_lens_file(**kwargs: Any) -> ToolResult:
    """Open an existing lens file."""
    inp = OpenLensFileInput(**kwargs)
    from opticcopilot.zemax.system import open_system

    system = open_system(inp.file_path)
    return ToolResult.ok(
        OpenLensFileOutput(
            system_id=str(id(system)),
            name=getattr(system, "Title", "unknown"),
            success=True,
        ).model_dump()
    )


@requires_zemax("save_lens_file")
def save_lens_file(**kwargs: Any) -> ToolResult:
    """Save a lens file."""
    inp = SaveLensFileInput(**kwargs)
    from opticcopilot.zemax.system import save_system

    save_system(inp.output_path)
    return ToolResult.ok(
        SaveLensFileOutput(path=inp.output_path, success=True).model_dump()
    )


@requires_zemax("analyze_lens")
def analyze_lens(**kwargs: Any) -> ToolResult:
    """Run lens analysis."""
    inp = AnalyzeLensInput(**kwargs)
    valid_types = {
        "mtf", "spot", "ray_fan", "field_curvature",
        "distortion", "wavefront", "seidel", "relative_illumination", "cra",
    }
    invalid = set(inp.analysis_types) - valid_types
    if invalid:
        return ToolResult.fail(
            ToolError(
                tool_name="analyze_lens",
                message=f"Unknown analysis types: {invalid}. Valid: {valid_types}",
            )
        )
    from opticcopilot.zemax.analysis import run_mtf, run_spot_diagram

    results: dict[str, Any] = {}
    for atype in inp.analysis_types:
        if atype == "mtf":
            results["mtf"] = run_mtf(None)
        elif atype == "spot":
            results["spot"] = run_spot_diagram(None)
    return ToolResult.ok(
        AnalyzeLensOutput(results=results, success=True).model_dump()
    )


@requires_zemax("optimize_lens")
def optimize_lens(**kwargs: Any) -> ToolResult:
    """Run lens optimization."""
    inp = OptimizeLensInput(**kwargs)
    from opticcopilot.zemax.optimizer import run_local_optimization

    result = run_local_optimization(None, cycles=inp.cycles)
    return ToolResult.ok(
        OptimizeLensOutput(
            before=result.initial_merit,
            after=result.final_merit,
            improved=result.improved,
            success=True,
        ).model_dump()
    )
