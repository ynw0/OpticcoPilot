"""Optimization-stage helpers for ChiefDesigner.

These helpers update loop/result bookkeeping around real Zemax optimization
passes. They do not calculate optical metrics or write prescription values;
those remain owned by ZOS-API tools and Zemax analysis readback.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from opticcopilot.core.messages import message_text
from opticcopilot.core.requirements import DesignRequirements


def _optimization_specs(targets: dict[str, float]) -> dict[str, float]:
    return {
        key: value
        for key, value in {
            "mtf_target": targets.get("mtf"),
            "distortion_limit": targets.get("distortion"),
            "cra_max": targets.get("cra"),
        }.items()
        if value is not None
    }


def _apply_successful_optimization_result(
    result: Any,
    loop: Any,
    opt_result: dict[str, Any],
) -> list[dict[str, Any]]:
    result.reasoning_trace.append(
        f"Optimization loop completed {opt_result['best_iteration']} iterations."
    )
    if opt_result.get("best_snapshot_path"):
        result.reasoning_trace.append(
            f"Best version saved to {opt_result['best_snapshot_path']}"
        )

    optimization_history = opt_result.get("history", [])
    loop.history = optimization_history
    loop._current_metrics = deepcopy(opt_result.get("best_metrics", {}))
    if isinstance(loop._current_metrics, dict):
        loop._current_metrics["optimization_history"] = deepcopy(
            optimization_history
        )
        loop._current_metrics["starting_point_path"] = result.design.get(
            "starting_point_path"
        )
        loop._current_metrics["starting_point_source"] = result.design.get(
            "starting_point_source"
        )
        loop._current_metrics["starting_point_name"] = result.design.get(
            "starting_point_name"
        )
        loop._current_metrics["starting_point_rationale"] = result.design.get(
            "starting_point_rationale"
        )
        loop._current_metrics["starting_point_probe"] = deepcopy(
            result.design.get("starting_point_probe")
        )
        loop._current_metrics["starting_point_screening"] = deepcopy(
            result.design.get("starting_point_screening")
        )
        if optimization_history:
            last_entry = optimization_history[-1]
            if isinstance(last_entry, dict) and last_entry.get("optimization"):
                loop._current_metrics["optimization"] = deepcopy(
                    last_entry["optimization"]
                )
    loop.iteration = opt_result.get("best_iteration", 0)
    return optimization_history


def _try_asphere_optimization(
    conn: Any,
    req: DesignRequirements,
    result: Any,
    loop: Any,
) -> None:
    """Attempt aspheric optimization only when the user explicitly allows it.

    Runs after the main spherical optimization loop only for explicit asphere
    requests. Uses rollback-safe ``optimize_aspheres``: if it does not improve
    real merit, the prior state is restored automatically.
    """
    if _should_skip_asphere_optimization(req, result, loop):
        return

    try:
        from opticcopilot.zemax.asphere_optimizer import optimize_aspheres

        max_surfaces = req.max_asphere_surfaces or 3
        asphere_result = optimize_aspheres(
            conn,
            max_surfaces=max_surfaces,
            timeout=20,
        )
        if asphere_result.get("success"):
            surfaces = asphere_result.get("aspherized_surfaces", [])
            improvement = asphere_result.get("improvement", 0)
            result.reasoning_trace.append(
                f"Asphere optimization improved merit by {improvement:.4f} "
                f"on surfaces {surfaces}."
            )
            result.design["aspheric_surfaces"] = surfaces
            result.design["asphere_result"] = {
                "success": True,
                "surfaces": surfaces,
                "improvement": improvement,
                "readback": asphere_result.get("asphere_readback", []),
            }
            from opticcopilot.core.optimization_loop import OptimizationLoop

            temp_loop = OptimizationLoop(max_iterations=1)
            updated_metrics = temp_loop._analyze_system(conn)
            loop._current_metrics = updated_metrics
            result.reasoning_trace.append(
                "Post-asphere analysis: average MTF "
                f"{updated_metrics.get('average_mtf', 0):.4f}; "
                f"worst RMS spot {updated_metrics.get('worst_field_rms_spot', 0):.3f} um."
            )
        else:
            error = asphere_result.get("error", "no improvement")
            result.reasoning_trace.append(
                f"Asphere optimization was attempted but did not improve: {error}. "
                "Keeping the previous spherical design."
            )
            result.design["asphere_result"] = {
                "success": False,
                "reason": error,
            }
    except Exception as exc:
        result.reasoning_trace.append(
            f"Asphere optimization failed ({exc}); keeping the spherical design."
        )


def _should_skip_asphere_optimization(
    req: DesignRequirements,
    result: Any,
    loop: Any,
) -> bool:
    if req.allow_aspheres is not True:
        result.reasoning_trace.append(message_text("asphere.skip_not_allowed"))
        return True

    if result.design.get("finish_requested"):
        result.reasoning_trace.append(message_text("asphere.skip_finish_requested"))
        return True

    current_metrics = getattr(loop, "_current_metrics", {}) or {}
    acceptance = current_metrics.get("acceptance", {})
    avg_mtf = current_metrics.get("average_mtf", 0)
    if acceptance.get("passed") and avg_mtf > 0.5:
        result.reasoning_trace.append(
            message_text("asphere.skip_already_accepted", avg_mtf=avg_mtf)
        )
        return True

    return False
