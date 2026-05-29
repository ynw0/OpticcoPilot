"""DOE scanning tools for OpticCopilot.

These tools wrap Zemax scan operations for radius, thickness, glass,
stop position, and asphere coefficient parameters.
"""

from __future__ import annotations

from typing import Any

import logging

from opticcopilot.tools.error_handler import requires_zemax
from opticcopilot.tools.schemas import (
    ScanAsphereInput,
    ScanAsphereOutput,
    ScanGlassInput,
    ScanGlassOutput,
    ScanParameterInput,
    ScanParameterOutput,
    ScanRadiusInput,
    ScanRadiusOutput,
    ScanStopInput,
    ScanStopOutput,
    ScanThicknessInput,
    ScanThicknessOutput,
    StructuredError,
    ToolResult,
    capability_not_supported,
)

logger = logging.getLogger(__name__)


def _zemax_available() -> bool:
    """Check if Zemax connection is available."""
    try:
        from opticcopilot.zemax.connection import ZemaxConnection

        conn = ZemaxConnection()
        return conn.is_connected
    except (ImportError, RuntimeError, OSError):
        return False


@requires_zemax("scan_parameter")
def scan_parameter(**kwargs: Any) -> ToolResult:
    """Scan a parameter across a range."""
    try:
        inp = ScanParameterInput(**kwargs)
    except (TypeError, ValueError) as e:
        logger.warning("scan_parameter input validation failed: %s (type=%s)", str(e), type(e).__name__)
        return ToolResult.fail(
            StructuredError(
                code="validation_error",
                message=str(e),
            )
        )
    from opticcopilot.zemax.scan import scan_radius, scan_thickness

    param = inp.parameter.lower()
    if param == "radius":
        result = scan_radius(None, 0, inp.range, inp.steps)
    elif param == "thickness":
        result = scan_thickness(None, 0, inp.range, inp.steps)
    else:
        return ToolResult.fail(
            StructuredError(
                code=capability_not_supported,
                message=f"Scan for parameter '{inp.parameter}' is not yet implemented.",
            )
        )
    if result.success and result.data:
        return ToolResult.ok(
            ScanParameterOutput(
                values=result.data.get("parameter_values", []),
                results=result.data.get("analysis_results", []),
                success=True,
            ).model_dump()
        )
    return result


@requires_zemax("scan_radius")
def scan_radius(**kwargs: Any) -> ToolResult:
    """Scan radius of curvature for a surface."""
    inp = ScanRadiusInput(**kwargs)
    from opticcopilot.zemax.scan import scan_radius as _scan_radius

    result = _scan_radius(None, inp.surface_idx, inp.range, inp.steps)
    return ToolResult.ok(
        ScanRadiusOutput(
            parameter_values=result.data.get("parameter_values", []) if result.data else [],
            analysis_results=result.data.get("analysis_results", []) if result.data else [],
            success=True,
        ).model_dump()
    )


@requires_zemax("scan_thickness")
def scan_thickness(**kwargs: Any) -> ToolResult:
    """Scan thickness for a surface."""
    inp = ScanThicknessInput(**kwargs)
    from opticcopilot.zemax.scan import scan_thickness as _scan_thickness

    result = _scan_thickness(None, inp.surface_idx, inp.range, inp.steps)
    return ToolResult.ok(
        ScanThicknessOutput(
            parameter_values=result.data.get("parameter_values", []) if result.data else [],
            analysis_results=result.data.get("analysis_results", []) if result.data else [],
            success=True,
        ).model_dump()
    )


@requires_zemax("scan_glass")
def scan_glass(**kwargs: Any) -> ToolResult:
    """Scan glass materials for a surface."""
    inp = ScanGlassInput(**kwargs)
    from opticcopilot.zemax.scan import scan_glass as _scan_glass

    result = _scan_glass(None, inp.surface_idx, inp.glass_list)
    return ToolResult.ok(
        ScanGlassOutput(
            parameter_values=result.data.get("parameter_values", []) if result.data else [],
            analysis_results=result.data.get("analysis_results", []) if result.data else [],
            success=True,
        ).model_dump()
    )


@requires_zemax("scan_stop")
def scan_stop(**kwargs: Any) -> ToolResult:
    """Scan stop position."""
    inp = ScanStopInput(**kwargs)
    from opticcopilot.zemax.scan import scan_stop as _scan_stop

    result = _scan_stop(None, inp.range, inp.steps)
    return ToolResult.ok(
        ScanStopOutput(
            parameter_values=result.data.get("parameter_values", []) if result.data else [],
            analysis_results=result.data.get("analysis_results", []) if result.data else [],
            success=True,
        ).model_dump()
    )


@requires_zemax("scan_asphere")
def scan_asphere(**kwargs: Any) -> ToolResult:
    """Scan asphere coefficient for a surface."""
    inp = ScanAsphereInput(**kwargs)
    from opticcopilot.zemax.scan import scan_asphere as _scan_asphere

    result = _scan_asphere(None, inp.surface_idx, inp.coefficient_idx, inp.range, inp.steps)
    return ToolResult.ok(
        ScanAsphereOutput(
            parameter_values=result.data.get("parameter_values", []) if result.data else [],
            analysis_results=result.data.get("analysis_results", []) if result.data else [],
            success=True,
        ).model_dump()
    )
