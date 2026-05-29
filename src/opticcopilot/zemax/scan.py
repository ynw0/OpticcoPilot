"""DOE parameter scan functions for Zemax optical systems.

Provides radius and thickness scans that vary a surface parameter,
run analysis at each step, and collect results.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from opticcopilot.core.logging_config import get_logger
from opticcopilot.tools.error_handler import handle_tool_errors
from opticcopilot.tools.schemas import ToolError, ToolResult
from opticcopilot.zemax.analysis import run_mtf, run_spot_diagram
from opticcopilot.zemax.materials import set_glass as _set_glass_material
from opticcopilot.zemax.surfaces import _get_surface, set_radius, set_thickness
from opticcopilot.zemax.utils import _unwrap_system

logger = get_logger(__name__)

try:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    _MATPLOTLIB_AVAILABLE = True
except ImportError:
    _MATPLOTLIB_AVAILABLE = False


def _generate_values(min_val: float, max_val: float, steps: int) -> list[float]:
    """Generate *steps* evenly spaced values between *min_val* and *max_val*."""
    if steps < 2:
        steps = 2
    step_size = (max_val - min_val) / (steps - 1)
    return [min_val + i * step_size for i in range(steps)]


def _run_analysis(system: Any) -> dict[str, Any]:
    """Run default analyses (MTF + spot diagram) on *system*.

    Returns a dict keyed by analysis type.
    """
    results: dict[str, Any] = {}
    results["mtf"] = run_mtf(system)
    results["spot"] = run_spot_diagram(system)
    return results


@handle_tool_errors("scan_radius")
def scan_radius(
    system: Any,
    surface_idx: int,
    range: tuple[float, float],
    steps: int,
) -> ToolResult[dict[str, Any]]:
    """Scan radius of curvature for a surface and collect analysis results.

    Args:
        system: Optical system interface (or connection wrapper).
        surface_idx: Zero-based surface index.
        range: (min, max) radius values.
        steps: Number of evenly spaced scan steps.

    Returns:
        ToolResult with dict containing:
        - parameter_values: list of radius values scanned
        - analysis_results: list of analysis dicts (one per step)
        - success: True
    """
    min_val, max_val = range
    values = _generate_values(min_val, max_val, steps)
    analysis_results: list[dict[str, Any]] = []

    for val in values:
        set_radius(system, surface_idx, val)
        step_result = _run_analysis(system)
        analysis_results.append(step_result)
        logger.info(
            "scan_radius step",
            surface=surface_idx,
            radius=val,
        )

    return ToolResult.ok(
        {
            "parameter_values": values,
            "analysis_results": analysis_results,
            "success": True,
        }
    )


@handle_tool_errors("scan_thickness")
def scan_thickness(
    system: Any,
    surface_idx: int,
    range: tuple[float, float],
    steps: int,
) -> ToolResult[dict[str, Any]]:
    """Scan thickness for a surface and collect analysis results.

    Args:
        system: Optical system interface (or connection wrapper).
        surface_idx: Zero-based surface index.
        range: (min, max) thickness values.
        steps: Number of evenly spaced scan steps.

    Returns:
        ToolResult with dict containing:
        - parameter_values: list of thickness values scanned
        - analysis_results: list of analysis dicts (one per step)
        - success: True
    """
    min_val, max_val = range
    values = _generate_values(min_val, max_val, steps)
    analysis_results: list[dict[str, Any]] = []

    for val in values:
        set_thickness(system, surface_idx, val)
        step_result = _run_analysis(system)
        analysis_results.append(step_result)
        logger.info(
            "scan_thickness step",
            surface=surface_idx,
            thickness=val,
        )

    return ToolResult.ok(
        {
            "parameter_values": values,
            "analysis_results": analysis_results,
            "success": True,
        }
    )


@handle_tool_errors("scan_glass")
def scan_glass(
    system: Any,
    surface_idx: int,
    glass_list: list[str],
) -> ToolResult[dict[str, Any]]:
    """Scan glass materials for a surface and collect analysis results.

    Args:
        system: Optical system interface (or connection wrapper).
        surface_idx: Zero-based surface index.
        glass_list: List of glass names to scan.

    Returns:
        ToolResult with dict containing:
        - parameter_values: list of glass names scanned
        - analysis_results: list of analysis dicts (one per step)
        - success: True
    """
    analysis_results: list[dict[str, Any]] = []

    for glass_name in glass_list:
        _set_glass_material(system, surface_idx, glass_name)
        step_result = _run_analysis(system)
        analysis_results.append(step_result)
        logger.info(
            "scan_glass step",
            surface=surface_idx,
            glass=glass_name,
        )

    return ToolResult.ok(
        {
            "parameter_values": glass_list,
            "analysis_results": analysis_results,
            "success": True,
        }
    )


@handle_tool_errors("scan_stop")
def scan_stop(
    system: Any,
    range: tuple[float, float],
    steps: int,
) -> ToolResult[dict[str, Any]]:
    """Scan stop position and collect analysis results.

    Args:
        system: Optical system interface (or connection wrapper).
        range: (min, max) stop surface indices.
        steps: Number of evenly spaced scan steps.

    Returns:
        ToolResult with dict containing:
        - parameter_values: list of stop positions scanned
        - analysis_results: list of analysis dicts (one per step)
        - success: True
    """
    min_val, max_val = range
    values = _generate_values(min_val, max_val, steps)
    analysis_results: list[dict[str, Any]] = []

    sys = _unwrap_system(system)
    for val in values:
        stop_pos = int(val)
        sys.LDE.Stop = stop_pos
        step_result = _run_analysis(system)
        analysis_results.append(step_result)
        logger.info(
            "scan_stop step",
            stop_position=stop_pos,
        )

    return ToolResult.ok(
        {
            "parameter_values": values,
            "analysis_results": analysis_results,
            "success": True,
        }
    )


def _extract_metrics(step_result: dict[str, Any]) -> dict[str, float]:
    """Extract scalar metrics from a single analysis step."""
    metrics: dict[str, float] = {}

    mtf_result = step_result.get("mtf")
    if mtf_result is not None:
        mtf_values = getattr(mtf_result, "mtf_values", None)
        if mtf_values is None:
            mtf_values = mtf_result.get("mtf_values", {}) if isinstance(mtf_result, dict) else {}
        all_vals = []
        for series_vals in mtf_values.values():
            if isinstance(series_vals, list):
                all_vals.extend(series_vals)
        if all_vals:
            metrics["avg_mtf"] = sum(all_vals) / len(all_vals)

    spot_result = step_result.get("spot")
    if spot_result is not None:
        rms_radius = getattr(spot_result, "rms_radius", None)
        if rms_radius is None:
            rms_radius = spot_result.get("rms_radius", {}) if isinstance(spot_result, dict) else {}
        all_rms = [
            float(v)
            for v in rms_radius.values()
            if isinstance(v, (int, float))
        ]
        if all_rms:
            metrics["avg_rms_radius"] = sum(all_rms) / len(all_rms)

    return metrics


def export_scan_csv(
    scan_result: ToolResult[dict[str, Any]] | dict[str, Any],
    path: str | Path,
) -> ToolResult[dict[str, Any]]:
    """Export scan results to a CSV file.

    Args:
        scan_result: ToolResult from a scan function or the raw data dict.
        path: Output file path (string or Path).

    Returns:
        ToolResult with dict containing the output path.
    """
    tool_name = "export_scan_csv"
    try:
        if isinstance(scan_result, ToolResult):
            if not scan_result.success or scan_result.data is None:
                return ToolResult.fail(
                    ToolError(
                        tool_name=tool_name,
                        message="scan_result is a failed ToolResult; no data to export",
                    )
                )
            data = scan_result.data
        elif isinstance(scan_result, dict):
            data = scan_result
        else:
            return ToolResult.fail(
                ToolError(
                    tool_name=tool_name,
                    message="scan_result must be a ToolResult or dict",
                )
            )

        parameter_values = data.get("parameter_values", [])
        analysis_results = data.get("analysis_results", [])

        if len(parameter_values) != len(analysis_results):
            return ToolResult.fail(
                ToolError(
                    tool_name=tool_name,
                    message="parameter_values and analysis_results length mismatch",
                )
            )

        out_path = Path(path)
        out_path.parent.mkdir(parents=True, exist_ok=True)

        headers = ["parameter_value"]
        metric_keys: list[str] = []
        if analysis_results:
            first_metrics = _extract_metrics(analysis_results[0])
            metric_keys = list(first_metrics.keys())
            headers.extend(metric_keys)

        with out_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(headers)
            for param, step in zip(parameter_values, analysis_results):
                metrics = _extract_metrics(step)
                row = [param]
                row.extend(metrics.get(k, "") for k in metric_keys)
                writer.writerow(row)

        logger.info("Exported scan CSV", path=str(out_path))
        return ToolResult.ok({"path": str(out_path), "success": True})
    except (OSError, TypeError, ValueError, RuntimeError) as exc:
        logger.error(
            "export_scan_csv failed",
            error=str(exc),
            error_type=type(exc).__name__,
        )
        return ToolResult.fail(ToolError(tool_name=tool_name, message=str(exc)))


def export_scan_plot(
    scan_result: ToolResult[dict[str, Any]] | dict[str, Any],
    path: str | Path,
) -> ToolResult[dict[str, Any]]:
    """Export scan results to a PNG line chart.

    Args:
        scan_result: ToolResult from a scan function or the raw data dict.
        path: Output file path (string or Path).

    Returns:
        ToolResult with dict containing the output path.
    """
    tool_name = "export_scan_plot"
    if not _MATPLOTLIB_AVAILABLE:
        return ToolResult.fail(
            ToolError(
                tool_name=tool_name,
                message="matplotlib is not installed; install it to use plot export",
            )
        )

    try:
        if isinstance(scan_result, ToolResult):
            if not scan_result.success or scan_result.data is None:
                return ToolResult.fail(
                    ToolError(
                        tool_name=tool_name,
                        message="scan_result is a failed ToolResult; no data to export",
                    )
                )
            data = scan_result.data
        elif isinstance(scan_result, dict):
            data = scan_result
        else:
            return ToolResult.fail(
                ToolError(
                    tool_name=tool_name,
                    message="scan_result must be a ToolResult or dict",
                )
            )

        parameter_values = data.get("parameter_values", [])
        analysis_results = data.get("analysis_results", [])

        if len(parameter_values) != len(analysis_results):
            return ToolResult.fail(
                ToolError(
                    tool_name=tool_name,
                    message="parameter_values and analysis_results length mismatch",
                )
            )

        if not parameter_values:
            return ToolResult.fail(
                ToolError(
                    tool_name=tool_name,
                    message="No data points to plot",
                )
            )

        metrics_list = [_extract_metrics(step) for step in analysis_results]
        metric_keys = list(metrics_list[0].keys()) if metrics_list else []

        if not metric_keys:
            return ToolResult.fail(
                ToolError(
                    tool_name=tool_name,
                    message="No plottable metrics found in analysis results",
                )
            )

        primary_key = "avg_mtf" if "avg_mtf" in metric_keys else metric_keys[0]
        y_values = [m.get(primary_key) for m in metrics_list]

        x_vals = []
        y_vals = []
        for x, y in zip(parameter_values, y_values):
            if y is not None:
                x_vals.append(x)
                y_vals.append(y)

        if not x_vals:
            return ToolResult.fail(
                ToolError(
                    tool_name=tool_name,
                    message="All metric values are missing; nothing to plot",
                )
            )

        out_path = Path(path)
        out_path.parent.mkdir(parents=True, exist_ok=True)

        fig, ax = plt.subplots()
        ax.plot(x_vals, y_vals, marker="o", linestyle="-")
        ax.set_xlabel("Parameter Value")
        ax.set_ylabel(primary_key.replace("_", " ").title())
        ax.set_title(f"Scan: Parameter vs {primary_key.replace('_', ' ').title()}")
        ax.grid(True)
        fig.tight_layout()
        fig.savefig(out_path, format="png")
        plt.close(fig)

        logger.info("Exported scan plot", path=str(out_path))
        return ToolResult.ok({"path": str(out_path), "success": True})
    except (OSError, TypeError, ValueError, RuntimeError) as exc:
        logger.error(
            "export_scan_plot failed",
            error=str(exc),
            error_type=type(exc).__name__,
        )
        return ToolResult.fail(ToolError(tool_name=tool_name, message=str(exc)))


@handle_tool_errors("scan_asphere")
def scan_asphere(
    system: Any,
    surface_idx: int,
    coefficient_idx: int,
    range: tuple[float, float],
    steps: int,
) -> ToolResult[dict[str, Any]]:
    """Scan asphere coefficient for a surface and collect analysis results.

    Args:
        system: Optical system interface (or connection wrapper).
        surface_idx: Zero-based surface index.
        coefficient_idx: Parameter cell index for the asphere coefficient.
        range: (min, max) coefficient values.
        steps: Number of evenly spaced scan steps.

    Returns:
        ToolResult with dict containing:
        - parameter_values: list of coefficient values scanned
        - analysis_results: list of analysis dicts (one per step)
        - success: True
    """
    min_val, max_val = range
    values = _generate_values(min_val, max_val, steps)
    analysis_results: list[dict[str, Any]] = []

    sys = _unwrap_system(system)
    for val in values:
        surf = _get_surface(sys, surface_idx)
        cell = surf.GetCellAt(coefficient_idx)
        cell.Value = val
        step_result = _run_analysis(system)
        analysis_results.append(step_result)
        logger.info(
            "scan_asphere step",
            surface=surface_idx,
            coefficient=coefficient_idx,
            value=val,
        )

    return ToolResult.ok(
        {
            "parameter_values": values,
            "analysis_results": analysis_results,
            "success": True,
        }
    )
