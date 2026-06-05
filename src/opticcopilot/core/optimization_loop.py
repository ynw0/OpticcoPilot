"""Closed-loop optimization workflow for OpticCopilot.

Implements the iterative Analyze -> Identify Issue -> Optimize -> Compare
cycle, delegating to AnalysisAgent, OptimizationAgent, and ZemaxOperatorAgent.
"""

from __future__ import annotations

import importlib.util
import math
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from opticcopilot.core.design_comparison import DesignMetrics, compare_designs
from opticcopilot.core.logging_config import get_logger
from opticcopilot.core.versioning import save_snapshot

logger = get_logger(__name__)


def _zemax_available() -> bool:
    """Check if Zemax is available (Windows + pythonnet)."""
    import sys
    if sys.platform != "win32":
        return False
    return importlib.util.find_spec("clr") is not None


def _finite_number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isfinite(number):
        return number
    return None


class OptimizationLoop:
    """Closed-loop optical design optimization controller.

    Iteratively analyzes a system, identifies the dominant performance issue,
    adjusts optimization variables and merit function weights, runs the
    optimizer, and keeps the best result across iterations.

    Workflow per iteration:
        1. Analyze current system (MTF, spot, metrics)
        2. Find dominant issue via AnalysisAgent
        3. Modify optimization variables
        4. Modify merit function weights via OptimizationAgent
        5. Run optimization (local + optional hammer)
        6. Re-analyze
        7. Compare before/after
        8. Save best version
    """

    def __init__(
        self,
        max_iterations: int = 5,
        analysis_agent: Any | None = None,
        optimization_agent: Any | None = None,
        zemax_operator_agent: Any | None = None,
        tool_registry: Any | None = None,
    ) -> None:
        self.max_iterations = max_iterations
        self.analysis_agent = analysis_agent
        self.optimization_agent = optimization_agent
        self.zemax_operator_agent = zemax_operator_agent
        self.tool_registry = tool_registry
        self.history: list[dict[str, Any]] = []

    def _result(
        self,
        *,
        success: bool,
        best_metrics: dict[str, Any] | None = None,
        best_iteration: int = -1,
        best_snapshot_path: str | None = None,
        error: str | None = None,
        convergence: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        result = {
            "success": success,
            "best_metrics": best_metrics or {},
            "best_iteration": best_iteration,
            "best_snapshot_path": best_snapshot_path,
            "history": self.history,
            "error": error,
        }
        if convergence is not None:
            result["convergence"] = convergence
        return result

    def _halt_invalid_pre_metrics(
        self,
        system: Any,
        iteration: int,
        pre_metrics: dict[str, Any],
        pre_error: str,
        *,
        best_metrics: dict[str, Any] | None,
        best_iteration: int,
        best_snapshot_path: str | None,
    ) -> dict[str, Any]:
        diagnostic = self._invalid_metrics_diagnostic(
            system, "pre-optimization", pre_metrics, pre_error
        )
        self.history.append(
            {
                "iteration": iteration,
                "action": "halt_invalid_pre_metrics",
                "pre_metrics": pre_metrics,
                "diagnostic": diagnostic,
                "error": pre_error,
            }
        )
        return self._result(
            success=False,
            best_metrics=best_metrics,
            best_iteration=best_iteration,
            best_snapshot_path=best_snapshot_path,
            error=self._format_invalid_metrics_error(pre_error, diagnostic),
        )

    def _halt_failed_optimization(
        self,
        system: Any,
        rollback_path: Path | None,
        iteration: int,
        pre_metrics: dict[str, Any],
        opt_result: dict[str, Any],
        *,
        error: str,
        best_metrics: dict[str, Any] | None,
        best_iteration: int,
        best_snapshot_path: str | None,
    ) -> dict[str, Any]:
        self._restore_rollback_point(system, rollback_path)
        self.history.append(
            {
                "iteration": iteration,
                "action": "halt_optimization_failed",
                "pre_metrics": pre_metrics,
                "optimization": opt_result,
                "rollback_path": str(rollback_path) if rollback_path else None,
                "error": error,
            }
        )
        return self._result(
            success=False,
            best_metrics=best_metrics,
            best_iteration=best_iteration,
            best_snapshot_path=best_snapshot_path,
            error=error,
        )

    def _halt_invalid_post_metrics(
        self,
        system: Any,
        rollback_path: Path | None,
        iteration: int,
        pre_metrics: dict[str, Any],
        post_metrics: dict[str, Any],
        opt_result: dict[str, Any],
        post_error: str,
        *,
        best_metrics: dict[str, Any] | None,
        best_iteration: int,
        best_snapshot_path: str | None,
    ) -> dict[str, Any]:
        diagnostic = self._invalid_metrics_diagnostic(
            system, "post-optimization", post_metrics, post_error
        )
        self._restore_rollback_point(system, rollback_path)
        self.history.append(
            {
                "iteration": iteration,
                "action": "rollback_invalid_post_metrics",
                "pre_metrics": pre_metrics,
                "post_metrics": post_metrics,
                "optimization": opt_result,
                "rollback_path": str(rollback_path) if rollback_path else None,
                "diagnostic": diagnostic,
                "error": post_error,
            }
        )
        return self._result(
            success=False,
            best_metrics=best_metrics,
            best_iteration=best_iteration,
            best_snapshot_path=best_snapshot_path,
            error=self._format_invalid_metrics_error(post_error, diagnostic),
        )

    def _halt_manufacturing_violation(
        self,
        system: Any,
        rollback_path: Path | None,
        iteration: int,
        pre_metrics: dict[str, Any],
        post_metrics: dict[str, Any],
        opt_result: dict[str, Any],
        manufacturing: dict[str, Any],
        *,
        best_metrics: dict[str, Any] | None,
        best_iteration: int,
        best_snapshot_path: str | None,
        error: str,
    ) -> dict[str, Any]:
        self._restore_rollback_point(system, rollback_path)
        self.history.append(
            {
                "iteration": iteration,
                "action": "rollback_manufacturing_violation",
                "pre_metrics": pre_metrics,
                "post_metrics": post_metrics,
                "optimization": opt_result,
                "rollback_path": str(rollback_path) if rollback_path else None,
                "manufacturability": manufacturing,
            }
        )
        return self._result(
            success=False,
            best_metrics=best_metrics,
            best_iteration=best_iteration,
            best_snapshot_path=best_snapshot_path,
            error=error,
        )

    def _final_manufacturing_failure(
        self,
        system: Any,
        manufacturing_limits: dict[str, Any],
        best_metrics: dict[str, Any],
        *,
        best_iteration: int,
        best_snapshot_path: str | None,
        convergence: dict[str, Any],
    ) -> dict[str, Any] | None:
        final_manufacturing = self._validate_manufacturing(
            system,
            manufacturing_limits,
        )
        best_metrics["manufacturability"] = final_manufacturing
        if final_manufacturing.get("passed", False):
            return None
        return self._result(
            success=False,
            best_metrics=best_metrics,
            best_iteration=best_iteration,
            best_snapshot_path=best_snapshot_path,
            convergence=convergence,
            error=(
                "Final design violates manufacturability constraints: "
                f"{final_manufacturing.get('violations', [])[:5]}"
            ),
        )

    def _issues_for_iteration(
        self,
        pre_metrics: dict[str, Any],
        specs: dict[str, Any],
        iteration: int,
    ) -> list[dict[str, Any]]:
        issues = self._identify_issues(pre_metrics, specs)
        logger.info("identified_issues", iteration=iteration, issues=issues)
        if issues:
            return issues
        if not specs and iteration == 1:
            return [
                {
                    "type": "native_merit",
                    "severity": "info",
                    "detail": (
                        "Run local optimization against the native Zemax merit function."
                    ),
                }
            ]
        logger.info("no_issues_found", iteration=iteration)
        return []

    def _record_iteration_result(
        self,
        iteration: int,
        pre_metrics: dict[str, Any],
        post_metrics: dict[str, Any],
        dominant_issue: dict[str, Any],
        opt_result: dict[str, Any],
        comparison: dict[str, Any],
        aberration_balance: dict[str, Any],
    ) -> dict[str, Any]:
        entry = {
            "iteration": iteration,
            "pre_metrics": pre_metrics,
            "post_metrics": post_metrics,
            "dominant_issue": dominant_issue,
            "optimization": opt_result,
            "comparison": comparison,
            "aberration_balance": aberration_balance,
        }
        self.history.append(entry)
        return entry

    def _accept_or_rollback_iteration(
        self,
        system: Any,
        rollback_path: Path | None,
        iteration: int,
        pre_metrics: dict[str, Any],
        post_metrics: dict[str, Any],
        comparison: dict[str, Any],
        entry: dict[str, Any],
        *,
        local_improved: bool,
        best_metrics: dict[str, Any] | None,
        best_iteration: int,
        best_snapshot_path: str | None,
    ) -> tuple[dict[str, Any] | None, int, str | None]:
        if comparison.get("improved", False):
            snapshot_path = self._save_best_version(system, iteration, post_metrics)
            return (
                post_metrics,
                iteration,
                snapshot_path or best_snapshot_path,
            )

        if local_improved:
            entry["rollback_reason"] = (
                "Zemax merit improved but real analysis comparison selected pre."
            )
        self._restore_rollback_point(system, rollback_path)
        if best_metrics is not None:
            return best_metrics, best_iteration, best_snapshot_path

        snapshot_path = self._save_best_version(system, iteration, pre_metrics)
        return (
            pre_metrics,
            iteration,
            snapshot_path or best_snapshot_path,
        )

    def _pre_metrics_or_failure(
        self,
        system: Any,
        iteration: int,
        *,
        best_metrics: dict[str, Any] | None,
        best_iteration: int,
        best_snapshot_path: str | None,
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        pre_metrics = self._analyze_system(system)
        pre_error = self._invalid_metrics_reason(pre_metrics)
        if pre_error:
            return pre_metrics, self._halt_invalid_pre_metrics(
                system,
                iteration,
                pre_metrics,
                pre_error,
                best_metrics=best_metrics,
                best_iteration=best_iteration,
                best_snapshot_path=best_snapshot_path,
            )

        logger.info("pre_optimization_metrics", iteration=iteration, metrics=pre_metrics)
        return pre_metrics, None

    def _optimization_result_or_failure(
        self,
        system: Any,
        rollback_path: Path | None,
        iteration: int,
        pre_metrics: dict[str, Any],
        *,
        strategy: dict[str, Any],
        merit_config: dict[str, Any],
        best_metrics: dict[str, Any] | None,
        best_iteration: int,
        best_snapshot_path: str | None,
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        opt_result = self._run_optimization(
            system,
            strategy=strategy,
            merit_config=merit_config,
        )
        logger.info("optimization_result", iteration=iteration, result=opt_result)
        if opt_result.get("local_error") and not opt_result.get("local"):
            error = str(opt_result["local_error"])
            return opt_result, self._halt_failed_optimization(
                system,
                rollback_path,
                iteration,
                pre_metrics,
                opt_result,
                error=error,
                best_metrics=best_metrics,
                best_iteration=best_iteration,
                best_snapshot_path=best_snapshot_path,
            )

        return opt_result, None

    def _compare_record_and_accept(
        self,
        system: Any,
        rollback_path: Path | None,
        iteration: int,
        pre_metrics: dict[str, Any],
        post_metrics: dict[str, Any],
        dominant_issue: dict[str, Any],
        opt_result: dict[str, Any],
        specs: dict[str, Any],
        *,
        best_metrics: dict[str, Any] | None,
        best_iteration: int,
        best_snapshot_path: str | None,
    ) -> tuple[dict[str, Any] | None, int, str | None]:
        comparison = self._compare_iterations(pre_metrics, post_metrics, specs)
        aberration_balance = self._compare_aberration_balance(pre_metrics, post_metrics)
        logger.info("comparison", iteration=iteration, comparison=comparison)

        entry = self._record_iteration_result(
            iteration,
            pre_metrics,
            post_metrics,
            dominant_issue,
            opt_result,
            comparison,
            aberration_balance,
        )

        local_improved = bool(opt_result.get("local", {}).get("improved", False))
        comparison["merit_improved"] = local_improved

        return self._accept_or_rollback_iteration(
            system,
            rollback_path,
            iteration,
            pre_metrics,
            post_metrics,
            comparison,
            entry,
            local_improved=local_improved,
            best_metrics=best_metrics,
            best_iteration=best_iteration,
            best_snapshot_path=best_snapshot_path,
        )

    def _post_metrics_or_failure(
        self,
        system: Any,
        rollback_path: Path | None,
        iteration: int,
        pre_metrics: dict[str, Any],
        opt_result: dict[str, Any],
        manufacturing_limits: dict[str, Any],
        *,
        best_metrics: dict[str, Any] | None,
        best_iteration: int,
        best_snapshot_path: str | None,
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        post_metrics = self._analyze_system(system)
        post_error = self._invalid_metrics_reason(post_metrics)
        if post_error:
            return post_metrics, self._halt_invalid_post_metrics(
                system,
                rollback_path,
                iteration,
                pre_metrics,
                post_metrics,
                opt_result,
                post_error,
                best_metrics=best_metrics,
                best_iteration=best_iteration,
                best_snapshot_path=best_snapshot_path,
            )

        if manufacturing_limits:
            manufacturing = self._validate_manufacturing(system, manufacturing_limits)
            post_metrics["manufacturability"] = manufacturing
            if not manufacturing.get("passed", False):
                return post_metrics, self._halt_manufacturing_violation(
                    system,
                    rollback_path,
                    iteration,
                    pre_metrics,
                    post_metrics,
                    opt_result,
                    manufacturing,
                    best_metrics=best_metrics,
                    best_iteration=best_iteration,
                    best_snapshot_path=best_snapshot_path,
                    error=(
                        "Optimization violated manufacturability constraints: "
                        f"{manufacturing.get('violations', [])[:5]}"
                    ),
                )

        logger.info("post_optimization_metrics", iteration=iteration, metrics=post_metrics)
        return post_metrics, None

    def _final_result_or_failure(
        self,
        system: Any,
        manufacturing_limits: dict[str, Any],
        best_metrics: dict[str, Any] | None,
        best_iteration: int,
        best_snapshot_path: str | None,
    ) -> dict[str, Any]:
        convergence = self._convergence_summary(self.history, best_iteration)
        if best_metrics is not None:
            if manufacturing_limits:
                final_failure = self._final_manufacturing_failure(
                    system,
                    manufacturing_limits,
                    best_metrics,
                    best_iteration=best_iteration,
                    best_snapshot_path=best_snapshot_path,
                    convergence=convergence,
                )
                if final_failure:
                    return final_failure
            best_metrics.setdefault("convergence", convergence)
            best_metrics.setdefault(
                "aberration_balance_history",
                [
                    entry.get("aberration_balance")
                    for entry in self.history
                    if isinstance(entry, dict) and entry.get("aberration_balance")
                ],
            )

        return self._result(
            success=best_iteration >= 0,
            best_metrics=best_metrics,
            best_iteration=best_iteration,
            best_snapshot_path=best_snapshot_path,
            convergence=convergence,
        )

    def run(
        self,
        system: Any,
        specs: dict[str, Any] | None = None,
        merit_config: dict[str, Any] | None = None,
        max_iterations: int | None = None,
        lens_form: str = "",
        optimization_strategy: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute the closed-loop optimization workflow.

        Args:
            system: Zemax system object or connection wrapper.
            specs: Design specifications/targets (e.g., {"mtf_target": 0.5}).
            merit_config: Initial merit function configuration.
            max_iterations: Override default max iterations.

        Returns:
            Dict with keys:
                - success: bool
                - best_metrics: dict
                - best_iteration: int
                - best_snapshot_path: str | None
                - history: list of iteration snapshots
                - error: str | None
        """
        if not _zemax_available():
            return self._result(
                success=False,
                error="Zemax not connected. Run on Windows with OpticStudio.",
            )

        specs = specs or {}
        merit_config = merit_config or {}
        lens_form = lens_form or str(merit_config.get("lens_form", "") or "")
        optimization_strategy = optimization_strategy or merit_config.get("strategy") or {}
        max_iter = max_iterations if max_iterations is not None else self.max_iterations
        manufacturing_limits = self._manufacturing_limits(specs, merit_config)

        # Initialize agents if not provided
        self._ensure_agents()

        best_metrics: dict[str, Any] | None = None
        best_iteration = -1
        best_snapshot_path: str | None = None
        self.history.clear()

        for iteration in range(1, max_iter + 1):
            logger.info("optimization_loop_start", iteration=iteration, max=max_iter)
            rollback_path = self._save_rollback_point(system, iteration)

            # 1. Analyze current system
            pre_metrics, failure = self._pre_metrics_or_failure(
                system,
                iteration,
                best_metrics=best_metrics,
                best_iteration=best_iteration,
                best_snapshot_path=best_snapshot_path,
            )
            if failure:
                return failure

            # 2. Find dominant issue
            issues = self._issues_for_iteration(pre_metrics, specs, iteration)
            if not issues:
                best_metrics = pre_metrics
                best_iteration = iteration
                break

            dominant_issue = issues[0]

            # 3. Modify variables
            self._modify_variables(system, dominant_issue, lens_form=lens_form)

            # 4. Modify merit weights
            self._modify_merit_weights(
                system, merit_config, dominant_issue, pre_metrics
            )

            # 5. Run optimization
            opt_result, failure = self._optimization_result_or_failure(
                system,
                rollback_path,
                iteration,
                pre_metrics,
                strategy=optimization_strategy,
                merit_config=merit_config,
                best_metrics=best_metrics,
                best_iteration=best_iteration,
                best_snapshot_path=best_snapshot_path,
            )
            if failure:
                return failure

            # 6. Re-analyze
            post_metrics, failure = self._post_metrics_or_failure(
                system,
                rollback_path,
                iteration,
                pre_metrics,
                opt_result,
                manufacturing_limits,
                best_metrics=best_metrics,
                best_iteration=best_iteration,
                best_snapshot_path=best_snapshot_path,
            )
            if failure:
                return failure

            # 7. Compare, record, and accept only when real analysis improves.
            best_metrics, best_iteration, best_snapshot_path = (
                self._compare_record_and_accept(
                    system,
                    rollback_path,
                    iteration,
                    pre_metrics,
                    post_metrics,
                    dominant_issue,
                    opt_result,
                    specs,
                    best_metrics=best_metrics,
                    best_iteration=best_iteration,
                    best_snapshot_path=best_snapshot_path,
                )
            )

        return self._final_result_or_failure(
            system,
            manufacturing_limits,
            best_metrics,
            best_iteration,
            best_snapshot_path,
        )

    def _ensure_agents(self) -> None:
        """Lazy-initialize agent instances if not injected."""
        if self.analysis_agent is None:
            from opticcopilot.agents.analysis import AnalysisAgent

            self.analysis_agent = AnalysisAgent(tool_registry=self.tool_registry)
        if self.optimization_agent is None:
            from opticcopilot.agents.optimization import OptimizationAgent

            self.optimization_agent = OptimizationAgent()
        if self.zemax_operator_agent is None:
            from opticcopilot.agents.zemax_operator import ZemaxOperatorAgent

            self.zemax_operator_agent = ZemaxOperatorAgent()

    def _analyze_system(self, system: Any) -> dict[str, Any]:
        """Run analyses and extract metrics from the system."""
        from opticcopilot.core.aberration_diagnosis import diagnose_aberrations
        from opticcopilot.zemax.analysis import (
            get_system_metrics,
            run_full_field_aberration,
            run_mtf,
            run_optical_path_fan,
            run_ray_fan,
            run_seidel_coefficients,
            run_spot_diagram,
            run_wavefront_map,
            run_zernike_standard_coefficients,
        )

        metrics: dict[str, Any] = {}
        analysis_errors: dict[str, str] = {}
        try:
            metrics.update(get_system_metrics(system))
        except Exception as exc:
            analysis_errors["system_metrics"] = str(exc)
            logger.warning("get_system_metrics_failed", error=str(exc))

        try:
            mtf = run_mtf(system)
            metrics["mtf"] = (
                mtf.model_dump(mode="json")
                if hasattr(mtf, "model_dump")
                else {"mtf_values": getattr(mtf, "mtf_values", {})}
            )
            metrics["average_mtf"] = self._compute_average_mtf(mtf)
            metrics.update(self._compute_field_mtf_metrics(mtf))
        except Exception as exc:
            analysis_errors["mtf"] = str(exc)
            logger.warning("run_mtf_failed", error=str(exc))

        try:
            spot = run_spot_diagram(system)
            rms_values = getattr(spot, "rms_radius", {})
            metrics["spot"] = (
                spot.model_dump(mode="json")
                if hasattr(spot, "model_dump")
                else {"rms_radius": rms_values}
            )
            metrics["rms_spot"] = rms_values
            metrics["average_rms_spot"] = (
                sum((v or 0) for v in rms_values.values())
                / max(len(rms_values), 1)
                if rms_values
                else 0.0
            )
            metrics.update(self._compute_field_spot_metrics(rms_values))
        except Exception as exc:
            analysis_errors["spot"] = str(exc)
            logger.warning("run_spot_diagram_failed", error=str(exc))

        for key, runner in (
            ("seidel", run_seidel_coefficients),
            ("zernike", run_zernike_standard_coefficients),
            ("full_field_aberration", run_full_field_aberration),
            ("wavefront", run_wavefront_map),
            ("ray_fan", run_ray_fan),
            ("optical_path_fan", run_optical_path_fan),
        ):
            try:
                result = runner(system)
                metrics[key] = (
                    result.model_dump(mode="json")
                    if hasattr(result, "model_dump")
                    else {"data": getattr(result, "data", {})}
                )
            except Exception as exc:
                analysis_errors[key] = str(exc)
                logger.warning("run_aberration_analysis_failed", analysis=key, error=str(exc))

        try:
            from opticcopilot.zemax.merit import get_merit_function_value

            metrics["zemax_merit_value"] = get_merit_function_value(system)
        except Exception as exc:
            analysis_errors["zemax_merit"] = str(exc)
            logger.warning("get_zemax_merit_failed", error=str(exc))

        # Derive a composite merit value for comparison
        if analysis_errors:
            metrics["analysis_errors"] = analysis_errors
        metrics["aberration_diagnosis"] = diagnose_aberrations(metrics)
        metrics["merit_value"] = self._derive_merit_value(metrics)
        metrics["acceptance"] = self._acceptance_summary(metrics)
        return metrics

    def _invalid_metrics_reason(self, metrics: dict[str, Any]) -> str | None:
        """Return a reason when real analysis/merit data is unusable."""
        zemax_merit = metrics.get("zemax_merit_value")
        if zemax_merit is None:
            return "Invalid real metrics: missing Zemax merit value"
        try:
            merit_number = float(zemax_merit)
        except (TypeError, ValueError):
            return f"Invalid real metrics: non-numeric Zemax merit {zemax_merit!r}"
        if not math.isfinite(merit_number) or abs(merit_number) >= 9e8:
            return f"Invalid real metrics: Zemax merit {merit_number!r}"

        mtf = metrics.get("mtf", {})
        mtf_values = mtf.get("mtf_values", {}) if isinstance(mtf, dict) else {}
        if not self._has_finite_collection_values(mtf_values):
            return "Invalid real metrics: MTF analysis returned no finite values"

        spot = metrics.get("spot", {})
        spot_values = (
            spot.get("rms_radius", {})
            if isinstance(spot, dict)
            else metrics.get("rms_spot", {})
        )
        if not self._has_finite_collection_values(spot_values):
            return "Invalid real metrics: Spot analysis returned no finite RMS radii"

        avg_spot = metrics.get("average_rms_spot")
        if avg_spot is None:
            return "Invalid real metrics: missing average RMS spot"
        try:
            avg_spot_number = float(avg_spot)
        except (TypeError, ValueError):
            return f"Invalid real metrics: non-numeric average RMS spot {avg_spot!r}"
        if not math.isfinite(avg_spot_number) or avg_spot_number < 0:
            return f"Invalid real metrics: average RMS spot {avg_spot_number!r}"

        worst_spot = metrics.get("worst_field_rms_spot")
        if worst_spot is not None:
            try:
                worst_spot_number = float(worst_spot)
            except (TypeError, ValueError):
                return f"Invalid real metrics: non-numeric worst-field RMS spot {worst_spot!r}"
            if not math.isfinite(worst_spot_number) or worst_spot_number < 0:
                return f"Invalid real metrics: worst-field RMS spot {worst_spot_number!r}"

        return None

    def _invalid_metrics_diagnostic(
        self,
        system: Any,
        phase: str,
        metrics: dict[str, Any],
        reason: str,
    ) -> dict[str, Any]:
        """Collect real MFE evidence when loop metrics are invalid."""
        merit_value = metrics.get("zemax_merit_value")
        diagnostic: dict[str, Any] = {
            "phase": phase,
            "reason": reason,
            "zemax_merit_value": merit_value,
        }
        try:
            merit_number = float(merit_value)
        except (TypeError, ValueError):
            return diagnostic
        if not math.isfinite(merit_number) or abs(merit_number) >= 9e8:
            try:
                from opticcopilot.zemax.optimizer import _collect_invalid_merit_evidence

                diagnostic.update(
                    _collect_invalid_merit_evidence(
                        system,
                        phase,
                        merit_number,
                        reason,
                    )
                )
            except Exception as exc:
                diagnostic["diagnostic_error"] = str(exc)
        return diagnostic

    def _format_invalid_metrics_error(
        self,
        reason: str,
        diagnostic: dict[str, Any],
    ) -> str:
        bad = diagnostic.get("bad_operands") or []
        path = diagnostic.get("diagnostic_path")
        parts = [reason]
        if path:
            parts.append(f"MFE diagnostic: {path}")
        if bad:
            parts.append(f"bad operands: {bad[:5]}")
        return "; ".join(parts)

    def _has_finite_collection_values(self, data: Any) -> bool:
        if isinstance(data, dict):
            values = data.values()
        elif isinstance(data, (list, tuple)):
            values = data
        else:
            values = [data]
        for item in values:
            if isinstance(item, (dict, list, tuple)):
                if self._has_finite_collection_values(item):
                    return True
                continue
            try:
                value = float(item)
            except (TypeError, ValueError):
                continue
            if math.isfinite(value):
                return True
        return False

    def _compute_average_mtf(self, mtf_result: Any) -> float:
        """Compute average MTF across all fields/series."""
        mtf_values = getattr(mtf_result, "mtf_values", {})
        if not mtf_values:
            return 0.0
        all_values: list[float] = []
        for label, series in mtf_values.items():
            if isinstance(series, (list, tuple)):
                all_values.extend(float(v) for v in series if v is not None)
            elif isinstance(series, dict):
                all_values.extend(float(v) for v in series.values() if v is not None)
            else:
                try:
                    all_values.append(float(series))
                except (TypeError, ValueError) as exc:
                    logger.debug(
                        "mtf_average_skipped_non_numeric_sample",
                        label=str(label),
                        value=repr(series),
                        error=str(exc),
                    )
        if not all_values:
            return 0.0
        return sum(all_values) / len(all_values)

    def _compute_field_mtf_metrics(self, mtf_result: Any) -> dict[str, Any]:
        mtf_values = getattr(mtf_result, "mtf_values", {}) or {}
        grouped: dict[str, list[float]] = {}
        for label, series in mtf_values.items():
            field_key = self._field_key_from_label(str(label))
            values = self._finite_values(series)
            if values:
                grouped.setdefault(field_key, []).extend(values)
        if not grouped:
            return {}

        field_average = {
            field: sum(values) / len(values)
            for field, values in grouped.items()
            if values
        }
        if not field_average:
            return {}

        worst_field = min(field_average, key=field_average.get)
        edge_field = max(field_average, key=self._field_sort_value)
        return {
            "mtf_field_average": field_average,
            "worst_field_mtf": field_average[worst_field],
            "worst_field_mtf_field": worst_field,
            "edge_field_mtf": field_average[edge_field],
            "edge_field_mtf_field": edge_field,
        }

    def _compute_field_spot_metrics(self, rms_values: Any) -> dict[str, Any]:
        values: dict[str, float] = {}
        if isinstance(rms_values, dict):
            iterator = rms_values.items()
        else:
            iterator = enumerate(rms_values or [], start=1)
        for key, value in iterator:
            try:
                number = float(value)
            except (TypeError, ValueError):
                continue
            if math.isfinite(number):
                values[str(key)] = number
        if not values:
            return {}

        worst_field = max(values, key=values.get)
        edge_field = max(values, key=self._field_sort_value)
        return {
            "rms_spot_field": values,
            "worst_field_rms_spot": values[worst_field],
            "worst_field_rms_spot_field": worst_field,
            "edge_field_rms_spot": values[edge_field],
            "edge_field_rms_spot_field": edge_field,
        }

    def _acceptance_summary(self, metrics: dict[str, Any]) -> dict[str, Any]:
        checks: dict[str, dict[str, Any]] = {}
        for key in (
            "efl",
            "f_number",
            "average_mtf",
            "worst_field_mtf",
            "edge_field_mtf",
            "average_rms_spot",
            "worst_field_rms_spot",
            "edge_field_rms_spot",
            "zemax_merit_value",
        ):
            if key in metrics:
                checks[key] = {
                    "value": metrics.get(key),
                    "valid": self._is_finite_number(metrics.get(key)),
                }
        return {
            "passed": (
                all(item["valid"] for item in checks.values())
                and self._spot_quality_is_acceptable(metrics)
                if checks
                else False
            ),
            "checks": checks,
        }

    def _spot_quality_is_acceptable(self, metrics: dict[str, Any]) -> bool:
        """Return False for finite but clearly unusable spot metrics."""
        for key in ("average_rms_spot", "worst_field_rms_spot", "edge_field_rms_spot"):
            if key not in metrics:
                continue
            try:
                value = float(metrics[key])
            except (TypeError, ValueError):
                return False
            if not math.isfinite(value) or value < 0 or value >= 1000.0:
                return False
        return True

    def _finite_values(self, data: Any) -> list[float]:
        values: list[float] = []
        if isinstance(data, dict):
            iterator = data.values()
        elif isinstance(data, (list, tuple)):
            iterator = data
        else:
            iterator = [data]
        for item in iterator:
            if isinstance(item, (dict, list, tuple)):
                values.extend(self._finite_values(item))
                continue
            try:
                number = float(item)
            except (TypeError, ValueError):
                continue
            if math.isfinite(number):
                values.append(number)
        return values

    def _field_key_from_label(self, label: str) -> str:
        match = re.search(r"field[_\s:-]*(\d+)", label, flags=re.IGNORECASE)
        if match:
            return f"field_{int(match.group(1))}"
        numbers = re.findall(r"[-+]?\d+(?:\.\d+)?", label)
        if numbers:
            return f"field_angle_{float(numbers[0]):g}"
        return label

    def _field_sort_value(self, key: Any) -> float:
        text = str(key)
        numbers = re.findall(r"[-+]?\d+(?:\.\d+)?", text)
        if numbers:
            return abs(float(numbers[-1]))
        return 0.0

    def _is_finite_number(self, value: Any) -> bool:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return False
        return math.isfinite(number)

    def _derive_merit_value(self, metrics: dict[str, Any]) -> float:
        """Derive a single scalar merit value from metrics (lower is better)."""
        # Lower MTF and higher spot/disto/CRA are worse. Worst-field metrics
        # are explicit so edge-field failures cannot hide inside averages.
        score = 0.0
        avg_mtf = metrics.get("average_mtf", 0)
        if avg_mtf:
            score += 1.0 / max(avg_mtf, 0.001)
        worst_mtf = metrics.get("worst_field_mtf", 0)
        if worst_mtf:
            score += 1.0 / max(worst_mtf, 0.001)
        edge_mtf = metrics.get("edge_field_mtf", 0)
        if edge_mtf:
            score += 0.5 / max(edge_mtf, 0.001)
        avg_spot = metrics.get("average_rms_spot", 0)
        if avg_spot:
            score += avg_spot
        worst_spot = metrics.get("worst_field_rms_spot", 0)
        if worst_spot:
            score += 1.5 * worst_spot
        edge_spot = metrics.get("edge_field_rms_spot", 0)
        if edge_spot:
            score += edge_spot
        dist = metrics.get("distortion", 0)
        if dist:
            score += dist * 0.1
        cra = metrics.get("cra", 0)
        if cra:
            # cra may be a list/array — use first value or sum
            if isinstance(cra, (list, tuple)):
                cra_val = float(cra[0]) if cra else 0.0
            else:
                cra_val = float(cra)
            score += cra_val * 0.01
        return score

    def _identify_issues(
        self, metrics: dict[str, Any], specs: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Identify dominant issues from explicit user targets."""
        agent_issues = self._analysis_agent_issues(metrics, specs)
        if agent_issues:
            return agent_issues
        return self._target_based_issues(metrics, specs)

    def _analysis_results_for_issue_detection(
        self,
        metrics: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "mtf": {
                "mtf_values": metrics.get("mtf", {}),
                "average_mtf": metrics.get("average_mtf", 0),
            },
            "spot": {"rms_radius": metrics.get("rms_spot", {})},
            "distortion": metrics.get("distortion", 0),
            "cra": metrics.get("cra", 0),
        }

    def _analysis_agent_issues(
        self,
        metrics: dict[str, Any],
        specs: dict[str, Any],
    ) -> list[dict[str, Any]]:
        from opticcopilot.agents.base import TaskContext

        if not specs or not self.analysis_agent:
            return []

        try:
            task = TaskContext(
                goal="identify dominant optical issues",
                context={
                    "analysis_results": self._analysis_results_for_issue_detection(
                        metrics
                    ),
                    "specs": specs,
                },
                use_llm=False,
            )
            result = self.analysis_agent.execute(task)
            if result.success and result.data:
                issues = result.data.get("issues", [])
                if issues:
                    return issues
        except Exception as exc:
            logger.warning("analysis_agent_failed", error=str(exc))
        return []

    def _target_based_issues(
        self,
        metrics: dict[str, Any],
        specs: dict[str, Any],
    ) -> list[dict[str, Any]]:
        issues: list[dict[str, Any]] = []
        target_mtf = specs.get("mtf_target")
        avg_mtf = metrics.get("average_mtf", 0)
        worst_mtf = metrics.get("worst_field_mtf", avg_mtf)
        if target_mtf is not None and min(avg_mtf, worst_mtf) < target_mtf:
            issues.append(
                {
                    "type": "low_mtf",
                    "severity": "critical" if min(avg_mtf, worst_mtf) < 0.15 else "warning",
                    "detail": (
                        f"Average MTF {avg_mtf:.3f}, worst-field MTF "
                        f"{worst_mtf:.3f} below target {target_mtf}"
                    ),
                }
            )

        avg_spot = metrics.get("average_rms_spot", 0)
        worst_spot = metrics.get("worst_field_rms_spot", avg_spot)
        target_spot = specs.get("rms_spot_max")
        if target_spot is not None and max(avg_spot, worst_spot) > target_spot:
            issues.append(
                {
                    "type": "large_spot",
                    "severity": "warning",
                    "detail": (
                        f"Average RMS spot {avg_spot:.3f} um, worst-field RMS spot "
                        f"{worst_spot:.3f} um > target {target_spot}"
                    ),
                }
            )

        distortion = metrics.get("distortion", 0)
        # distortion may be a dict — extract max value
        if isinstance(distortion, dict):
            dist_val = max(
                (v for v in distortion.values() if isinstance(v, (int, float))),
                default=0.0,
            )
        else:
            dist_val = float(distortion) if distortion else 0.0
        target_distortion = specs.get("distortion_limit")
        if target_distortion is not None and dist_val > target_distortion:
            issues.append(
                {
                    "type": "high_distortion",
                    "severity": "warning",
                    "detail": f"Distortion {dist_val:.1f}% > target {target_distortion}%",
                }
            )

        cra = metrics.get("cra", 0)
        # cra may be a list — use max value
        if isinstance(cra, (list, tuple)):
            cra_val = max((float(v) for v in cra), default=0.0)
        else:
            cra_val = float(cra) if cra else 0.0
        target_cra = specs.get("cra_max")
        if target_cra is not None and cra_val > target_cra:
            issues.append(
                {
                    "type": "high_cra",
                    "severity": "warning",
                    "detail": f"CRA {cra_val:.1f} deg > target {target_cra} deg",
                }
            )

        diagnosis = metrics.get("aberration_diagnosis")
        if isinstance(diagnosis, dict) and diagnosis.get("status") == "ok":
            for item in diagnosis.get("dominant", [])[:3]:
                if not isinstance(item, dict):
                    continue
                operand = item.get("operand")
                aberration = item.get("type")
                if not operand or not aberration:
                    continue
                issues.append(
                    {
                        "type": "dominant_aberration",
                        "aberration": aberration,
                        "operand": operand,
                        "severity": "warning",
                        "detail": (
                            f"Dominant aberration {aberration} from "
                            f"{item.get('source')}: {item.get('value')}"
                        ),
                    }
                )

        return issues

    def _modify_variables(
        self,
        system: Any,
        issue: dict[str, Any],
        lens_form: str = "",
    ) -> None:
        """Set optimization variables based on the dominant issue."""
        from opticcopilot.zemax.surfaces import configure_optimization_variables

        try:
            variables = configure_optimization_variables(
                system,
                lens_form=lens_form,
                allow_air_gap_thickness=True,
            )
            self.history.append(
                {
                    "action": "configure_protected_variables",
                    "issue": issue.get("type", ""),
                    "variables": variables,
                }
            )
        except Exception as exc:
            logger.warning("modify_variables_failed", error=str(exc))
            return

    def _modify_merit_weights(
        self,
        system: Any,
        merit_config: dict[str, Any],
        issue: dict[str, Any],
        metrics: dict[str, Any],
    ) -> None:
        """Adjust merit function weights based on dominant issue."""
        from opticcopilot.agents.base import TaskContext

        issue_type = issue.get("type", "")
        weight_boost = {
            "low_mtf": {"RSCE": 1.5},
            "large_spot": {"RSCE": 2.0, "RSRE": 2.0},
            "high_distortion": {"DIMX": 2.0, "DISA": 2.0},
            "high_cra": {"RAID": 2.0, "ANAR": 1.5},
        }.get(issue_type, {})
        if issue_type == "dominant_aberration" and issue.get("operand"):
            weight_boost = {str(issue["operand"]).upper(): 1.8}
        focus = self._selected_optimization_focus(merit_config)
        focus_boost = self._focus_weight_boost(focus, issue)
        if focus_boost:
            weight_boost = self._merge_weight_boosts(weight_boost, focus_boost)

        if self.optimization_agent and self.tool_registry:
            try:
                task = TaskContext(
                    goal="adjust merit function weights",
                    context={
                        "merit_config": merit_config,
                        "analysis_results": metrics,
                        "targets": {},
                    },
                    tool_registry=self.tool_registry,
                    use_llm=False,
                )
                result = self.optimization_agent.execute(task)
                if result.success and result.data:
                    logger.info(
                        "optimization_agent_adjusted_weights", result=result.data
                    )
                    return
            except Exception as exc:
                logger.warning(
                    "optimization_agent_weight_adjust_failed", error=str(exc)
                )

        # Direct deterministic adjustment: only alter operands that already
        # exist in the active merit config. Missing image-quality operands must
        # come from the native Optimization Wizard, not from guessed rows.
        if weight_boost and merit_config:
            operands = merit_config.get("operands", [])
            # operands may be a list of dicts — normalize to dict keyed by type
            if isinstance(operands, list):
                for operand_type, boost in weight_boost.items():
                    matched = False
                    for op in operands:
                        if str(op.get("type", "")).upper() == operand_type:
                            op["weight"] = op.get("weight", 1.0) * boost
                            matched = True
                    if not matched:
                        logger.warning(
                            "merit_operand_not_present_for_weight_boost",
                            issue=issue_type,
                            operand=operand_type,
                        )
            else:
                operand_dict = operands
                for operand, boost in weight_boost.items():
                    if operand in operand_dict:
                        operand_dict[operand]["weight"] = (
                            operand_dict[operand].get("weight", 1.0) * boost
                        )
                    else:
                        logger.warning(
                            "merit_operand_not_present_for_weight_boost",
                            issue=issue_type,
                            operand=operand,
                        )
                operands = operand_dict
            merit_config["operands"] = operands
            logger.info("merit_weight_adjust", issue=issue_type, boosts=weight_boost)
            try:
                from opticcopilot.zemax.merit import build_merit_function

                build_merit_function(system, merit_config)
            except Exception as exc:
                logger.warning("apply_adjusted_merit_failed", error=str(exc))

    @staticmethod
    def _selected_optimization_focus(merit_config: dict[str, Any]) -> str:
        strategy = merit_config.get("strategy") if isinstance(merit_config, dict) else {}
        if not isinstance(strategy, dict):
            return "balanced"
        return str(strategy.get("focus") or "balanced").strip().lower()

    @staticmethod
    def _focus_weight_boost(
        focus: str,
        issue: dict[str, Any],
    ) -> dict[str, float]:
        if focus == "dominant_aberration":
            operand = issue.get("operand")
            return {str(operand).upper(): 2.2} if operand else {"RWRE": 1.5}
        boosts = {
            "mtf": {"MTFT": 1.5, "MTFS": 1.5},
            "spot": {"RSCE": 1.5, "RWRE": 1.2},
            "distortion": {"DIMX": 1.8, "FCUR": 1.3, "FCGS": 1.3, "FCGT": 1.3},
            "chromatic": {"AXCL": 1.8, "LACL": 1.8},
            "edge": {"MTFT": 1.4, "MTFS": 1.4, "RSCE": 1.3, "RWRE": 1.2},
            "center": {"RSCE": 1.4, "RWRE": 1.3, "SPHA": 1.2},
            "spherical": {"SPHA": 2.0, "RWRE": 1.3},
            "coma": {"COMA": 2.0, "RWRE": 1.2},
            "astigmatism": {"ASTI": 2.0, "FCGS": 1.3, "FCGT": 1.3},
            "field_curvature": {"FCUR": 2.0, "FCGS": 1.5, "FCGT": 1.5},
            "wavefront": {"RWRE": 2.0},
        }
        return boosts.get(focus, {})

    @staticmethod
    def _merge_weight_boosts(
        base: dict[str, float],
        focus: dict[str, float],
    ) -> dict[str, float]:
        merged = dict(base)
        for operand, multiplier in focus.items():
            key = str(operand).upper()
            merged[key] = float(merged.get(key, 1.0)) * float(multiplier)
        return merged

    def _run_optimization(
        self,
        system: Any,
        strategy: dict[str, Any] | None = None,
        merit_config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run staged real ZOS-API optimization with rollback on bad phases."""
        from opticcopilot.zemax.optimizer import (
            run_global_search,
            run_hammer_optimization,
            run_local_optimization,
        )

        strategy = strategy or {}
        merit_config = merit_config or {}
        optimization_type = self._optimization_type(strategy, merit_config)
        timeouts = self._optimization_timeouts(strategy)

        phase_order = self._resolve_phase_order(strategy, optimization_type)
        result: dict[str, Any] = {
            "phase_order": phase_order,
            "phase_history": [],
        }
        variables_count = self._latest_variables_count()

        for phase in phase_order:
            if phase in {"global", "hammer"} and not variables_count:
                self._record_skipped_phase(result, phase, variables_count)
                continue

            phase_result = self._run_named_optimization_phase(
                system,
                phase,
                variables_count=variables_count,
                timeouts=timeouts,
                run_local_optimization=run_local_optimization,
                run_global_search=run_global_search,
                run_hammer_optimization=run_hammer_optimization,
            )
            if phase_result is None:
                continue

            self._record_optimization_phase_result(result, phase, phase_result)
            if (
                phase == "local"
                and phase_result.get("error")
                and not phase_result.get("no_improvement")
            ):
                return result

        return result

    def _optimization_type(
        self,
        strategy: dict[str, Any],
        merit_config: dict[str, Any],
    ) -> str:
        return str(
            merit_config.get("optimization_type")
            or strategy.get("optimization_type")
            or strategy.get("type")
            or strategy.get("name")
            or "global"
        ).lower()

    def _optimization_timeouts(self, strategy: dict[str, Any]) -> dict[str, int]:
        strategy_timeouts = strategy.get("timeouts", {}) if isinstance(strategy, dict) else {}
        return {
            "global": int(
                os.environ.get(
                    "OPTICCOPILOT_GLOBAL_TIMEOUT",
                    str(strategy_timeouts.get("global", 10)),
                )
            ),
            "hammer": int(
                os.environ.get(
                    "OPTICCOPILOT_HAMMER_TIMEOUT",
                    str(strategy_timeouts.get("hammer", 10)),
                )
            ),
            "local_cycles": int(os.environ.get("OPTICCOPILOT_LOCAL_CYCLES", "5")),
        }

    def _record_skipped_phase(
        self,
        result: dict[str, Any],
        phase: str,
        variables_count: int | None,
    ) -> None:
        skipped = {
            "phase": phase,
            "accepted": False,
            "skipped": True,
            "variables_count": variables_count,
            "error": (
                f"{phase} optimization skipped because no protected "
                "Zemax variables were configured."
            ),
        }
        result["phase_history"].append(skipped)
        result[f"{phase}_error"] = skipped["error"]

    def _run_named_optimization_phase(
        self,
        system: Any,
        phase: str,
        *,
        variables_count: int | None,
        timeouts: dict[str, int],
        run_local_optimization: Any,
        run_global_search: Any,
        run_hammer_optimization: Any,
    ) -> dict[str, Any] | None:
        if phase == "local":
            return self._run_optimization_phase(
                system,
                phase="local",
                runner=lambda: run_local_optimization(
                    system,
                    max_cycles=timeouts["local_cycles"],
                ),
                timeout_seconds=None,
                variables_count=variables_count,
            )
        if phase == "global":
            return self._run_optimization_phase(
                system,
                phase="global",
                runner=lambda: run_global_search(
                    system,
                    timeout_seconds=timeouts["global"],
                ),
                timeout_seconds=timeouts["global"],
                variables_count=variables_count,
            )
        if phase == "hammer":
            return self._run_optimization_phase(
                system,
                phase="hammer",
                runner=lambda: run_hammer_optimization(
                    system,
                    timeout_seconds=timeouts["hammer"],
                ),
                timeout_seconds=timeouts["hammer"],
                variables_count=variables_count,
            )
        return None

    def _phase_data_from_optimizer(
        self,
        phase: str,
        data: Any,
        *,
        timeout_seconds: int | None,
        variables_count: int | None,
    ) -> dict[str, Any]:
        return {
            "initial_merit": data.initial_merit,
            "final_merit": data.final_merit,
            "before_merit": data.initial_merit,
            "after_merit": data.final_merit,
            f"{phase}_before_merit": data.initial_merit,
            f"{phase}_after_merit": data.final_merit,
            "iterations": data.iterations,
            f"{phase}_iterations": data.iterations,
            "tool_run_count": data.tool_run_count,
            "timeout_seconds": (
                timeout_seconds if timeout_seconds is not None else data.timeout_seconds
            ),
            "variables_count": variables_count,
            "improved": data.improved,
            "accepted": bool(data.improved),
            "accepted_count": 1 if data.improved else 0,
            "rejected_count": 0 if data.improved else 1,
        }

    def _reject_optimization_phase(
        self,
        system: Any,
        rollback_path: Path | None,
        phase: str,
        phase_data: dict[str, Any],
        error: str,
        **flags: Any,
    ) -> dict[str, Any]:
        self._restore_rollback_point(system, rollback_path)
        phase_data["accepted"] = False
        phase_data["accepted_count"] = 0
        phase_data["rejected_count"] = 1
        phase_data["rollback_path"] = str(rollback_path) if rollback_path else None
        result = {
            "phase": phase,
            "accepted": False,
            "data": phase_data,
            "error": error,
        }
        result.update(flags)
        return result

    def _phase_pre_metrics_or_failure(
        self,
        system: Any,
        phase: str,
        rollback_path: Path | None,
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        phase_pre_metrics = self._analyze_system(system)
        phase_pre_error = self._invalid_metrics_reason(phase_pre_metrics)
        if phase_pre_error:
            diagnostic = self._invalid_metrics_diagnostic(
                system,
                f"{phase}-pre-optimization",
                phase_pre_metrics,
                phase_pre_error,
            )
            return phase_pre_metrics, {
                "phase": phase,
                "accepted": False,
                "error": self._format_invalid_metrics_error(
                    phase_pre_error,
                    diagnostic,
                ),
                "details": diagnostic,
                "rollback_path": str(rollback_path) if rollback_path else None,
            }
        return phase_pre_metrics, None

    def _optimizer_data_or_failure(
        self,
        system: Any,
        rollback_path: Path | None,
        phase: str,
        runner: Any,
    ) -> tuple[Any | None, dict[str, Any] | None]:
        try:
            tool_result = runner()
        except Exception as exc:
            self._restore_rollback_point(system, rollback_path)
            logger.warning("optimization_phase_failed", phase=phase, error=str(exc))
            return None, {
                "phase": phase,
                "accepted": False,
                "error": str(exc),
                "rollback_path": str(rollback_path) if rollback_path else None,
            }

        if getattr(tool_result, "success", False) and getattr(tool_result, "data", None):
            return tool_result.data, None

        self._restore_rollback_point(system, rollback_path)
        error_obj = getattr(tool_result, "error", None)
        message = (
            error_obj.get("message", f"{phase} optimization failed")
            if isinstance(error_obj, dict)
            else str(error_obj or f"{phase} optimization failed")
        )
        return None, {
            "phase": phase,
            "accepted": False,
            "error": message,
            "details": error_obj.get("details") if isinstance(error_obj, dict) else None,
            "rollback_path": str(rollback_path) if rollback_path else None,
        }

    def _resolve_phase_order(
        self,
        strategy: dict[str, Any],
        optimization_type: str,
    ) -> list[str]:
        """Resolve the real Zemax optimizer phase order for this strategy."""
        allowed = {"local", "global", "hammer"}
        raw_order = strategy.get("phase_order") if isinstance(strategy, dict) else None
        if isinstance(raw_order, (list, tuple)):
            phase_order = []
            for item in raw_order:
                phase = str(item or "").strip().lower()
                if phase in allowed and phase not in phase_order:
                    phase_order.append(phase)
            if phase_order:
                return phase_order

        normalized = str(optimization_type or "").strip().lower()
        if normalized in {
            "local",
            "local_only",
            "local_locked_structure",
            "locked_structure",
        }:
            return ["local"]
        if normalized in {
            "global",
            "global_search",
            "sequential",
            "mtf_first",
            "mtf first",
            "balanced",
        }:
            return ["local", "global", "hammer"]
        if normalized == "hammer":
            return ["local", "hammer"]
        return ["local"]

    def _record_optimization_phase_result(
        self,
        result: dict[str, Any],
        phase: str,
        phase_result: dict[str, Any],
    ) -> None:
        phase_history = result.setdefault("phase_history", [])
        phase_entry = {
            "phase": phase,
            "accepted": bool(phase_result.get("accepted")),
        }
        if phase_result.get("data"):
            result[phase] = phase_result["data"]
            self._copy_phase_aliases(result, phase, phase_result["data"])
            phase_entry["data"] = phase_result["data"]
        if phase_result.get("error"):
            result[f"{phase}_error"] = phase_result["error"]
            phase_entry["error"] = phase_result["error"]
        if phase_result.get("no_improvement"):
            phase_entry["no_improvement"] = True
        if phase_result.get("analysis_not_improved"):
            phase_entry["analysis_not_improved"] = True
        phase_history.append(phase_entry)

    def _run_optimization_phase(
        self,
        system: Any,
        phase: str,
        runner: Any,
        timeout_seconds: int | None = None,
        variables_count: int | None = None,
    ) -> dict[str, Any]:
        """Run one real optimizer phase, keeping only merit-improving states."""
        rollback_path = self._save_rollback_point(system, iteration=0)
        phase_pre_metrics, failure = self._phase_pre_metrics_or_failure(
            system,
            phase,
            rollback_path,
        )
        if failure:
            return failure

        data, failure = self._optimizer_data_or_failure(
            system,
            rollback_path,
            phase,
            runner,
        )
        if failure:
            return failure

        phase_data = self._phase_data_from_optimizer(
            phase,
            data,
            timeout_seconds=timeout_seconds,
            variables_count=variables_count,
        )
        if not data.improved:
            return self._reject_optimization_phase(
                system,
                rollback_path,
                phase,
                phase_data,
                (
                    f"{phase} optimization did not improve merit "
                    f"({data.initial_merit} -> {data.final_merit}); restored prior state"
                ),
                no_improvement=True,
            )
        focus_result = self._apply_quick_focus(system)
        phase_data["focus_after_optimization"] = focus_result
        if not focus_result.get("applied"):
            return self._reject_optimization_phase(
                system,
                rollback_path,
                phase,
                phase_data,
                (
                    f"{phase} optimization could not run real QuickFocus before "
                    f"analysis validation: {focus_result.get('error')}"
                ),
            )
        phase_metrics = self._analyze_system(system)
        phase_error = self._invalid_metrics_reason(phase_metrics)
        if phase_error:
            diagnostic = self._invalid_metrics_diagnostic(
                system, f"{phase}-optimization", phase_metrics, phase_error
            )
            phase_data["validation_error"] = self._format_invalid_metrics_error(
                phase_error,
                diagnostic,
            )
            phase_data["diagnostic"] = diagnostic
            return self._reject_optimization_phase(
                system,
                rollback_path,
                phase,
                phase_data,
                (
                    f"{phase} optimization produced invalid real analysis metrics; "
                    "restored prior state. "
                    f"{phase_data['validation_error']}"
                ),
            )
        comparison = self._compare_iterations(phase_pre_metrics, phase_metrics, {})
        phase_data["analysis_comparison"] = comparison
        if not comparison.get("improved", False):
            return self._reject_optimization_phase(
                system,
                rollback_path,
                phase,
                phase_data,
                (
                    f"{phase} optimization improved Zemax merit but worsened real "
                    "analysis metrics; restored prior state."
                ),
                analysis_not_improved=True,
            )
        return {"phase": phase, "accepted": True, "data": phase_data}

    def _manufacturing_limits(
        self,
        specs: dict[str, Any],
        merit_config: dict[str, Any],
    ) -> dict[str, Any]:
        for source in (
            specs.get("manufacturing_limits"),
            specs.get("manufacturing_constraints"),
            merit_config.get("manufacturing_limits"),
            merit_config.get("manufacturing_constraints"),
        ):
            if isinstance(source, dict) and source:
                return dict(source)
        return {}

    def _validate_manufacturing(
        self,
        system: Any,
        limits: dict[str, Any],
    ) -> dict[str, Any]:
        try:
            from opticcopilot.zemax.manufacturability import validate_manufacturability

            return validate_manufacturability(system, limits)
        except Exception as exc:
            return {
                "passed": False,
                "error": f"Manufacturability validation failed: {exc}",
                "violations": [{"source": "validation", "error": str(exc)}],
            }

    def _apply_quick_focus(self, system: Any) -> dict[str, Any]:
        """Apply OpticStudio QuickFocus before validating optimized image quality."""
        try:
            from opticcopilot.zemax.utils import _unwrap_system

            sys = _unwrap_system(system)
            tool = sys.Tools.OpenQuickFocus()
            if hasattr(tool, "UseCentroid"):
                tool.UseCentroid = True
            tool.RunAndWaitForCompletion()
            tool.Close()
            return {"applied": True, "method": "Tools.OpenQuickFocus", "use_centroid": True}
        except Exception as exc:
            logger.warning("quick_focus_failed", error=str(exc))
            return {"applied": False, "error": str(exc)}

    def _copy_phase_aliases(
        self,
        result: dict[str, Any],
        phase: str,
        data: dict[str, Any],
    ) -> None:
        result[f"{phase}_before_merit"] = data.get("before_merit")
        result[f"{phase}_after_merit"] = data.get("after_merit")
        result[f"{phase}_iterations"] = data.get("iterations")
        result[f"{phase}_accepted_count"] = data.get("accepted_count")
        result[f"{phase}_rejected_count"] = data.get("rejected_count")
        result[f"{phase}_timeout_seconds"] = data.get("timeout_seconds")
        result["variables_count"] = data.get("variables_count")

    def _latest_variables_count(self) -> int | None:
        for entry in reversed(self.history):
            if entry.get("action") != "configure_protected_variables":
                continue
            variables = entry.get("variables")
            if isinstance(variables, list):
                return len(variables)
        return None

    def _compare_iterations(
        self,
        pre: dict[str, Any],
        post: dict[str, Any],
        specs: dict[str, Any],
    ) -> dict[str, Any]:
        """Compare pre- and post-optimization metrics."""
        pre_design = DesignMetrics(
            name="pre",
            mtf_on_axis=pre.get("average_mtf", 0),
            mtf_edge=pre.get("edge_field_mtf", 0),
            spot_rms=pre.get("worst_field_rms_spot", pre.get("average_rms_spot", 0)),
            distortion=pre.get("distortion", 0),
            cra=pre.get("cra", 0),
            merit_value=pre.get("merit_value", float("inf")),
        )
        post_design = DesignMetrics(
            name="post",
            mtf_on_axis=post.get("average_mtf", 0),
            mtf_edge=post.get("edge_field_mtf", 0),
            spot_rms=post.get("worst_field_rms_spot", post.get("average_rms_spot", 0)),
            distortion=post.get("distortion", 0),
            cra=post.get("cra", 0),
            merit_value=post.get("merit_value", float("inf")),
        )

        comparison = compare_designs(
            [pre_design, post_design],
            priorities={
                "mtf": 0.25,
                "edge_mtf": 0.25,
                "spot": 0.35,
                "distortion": 0.1,
                "cra": 0.05,
            },
        )
        best_name = comparison.get("best", "pre")
        improved = best_name == "post"

        return {
            "improved": improved,
            "best": best_name,
            "pre_score": pre_design.weight_score,
            "post_score": post_design.weight_score,
            "ranked": comparison.get("ranked", []),
        }

    def _aberration_balance_summary(self, metrics: dict[str, Any]) -> dict[str, Any]:
        """Summarize balance from real aberration diagnosis data only."""
        diagnosis = metrics.get("aberration_diagnosis")
        if not isinstance(diagnosis, dict) or diagnosis.get("status") != "ok":
            return {
                "status": "insufficient_real_data",
                "reason": "No real aberration diagnosis is available.",
            }

        rows = [
            item
            for item in diagnosis.get("dominant", [])
            if isinstance(item, dict)
        ]
        finite_shares: list[float] = []
        for item in rows:
            share = _finite_number(item.get("share"))
            if share is not None:
                finite_shares.append(share)

        if not finite_shares:
            return {
                "status": "insufficient_real_data",
                "reason": "Real diagnosis did not include comparable shares.",
                "dominant": rows[:3],
            }

        dominant = rows[0] if rows else {}
        dominant_share = max(finite_shares)
        balance_index = 1.0 - dominant_share
        return {
            "status": "ok",
            "dominant_type": dominant.get("type"),
            "dominant_operand": dominant.get("operand"),
            "dominant_share": dominant_share,
            "balance_index": balance_index,
            "balanced": dominant_share <= 0.40,
            "dominant": rows[:3],
        }

    def _compare_aberration_balance(
        self,
        pre: dict[str, Any],
        post: dict[str, Any],
    ) -> dict[str, Any]:
        pre_balance = self._aberration_balance_summary(pre)
        post_balance = self._aberration_balance_summary(post)
        result: dict[str, Any] = {
            "pre": pre_balance,
            "post": post_balance,
            "status": "insufficient_real_data",
        }
        if pre_balance.get("status") != "ok" or post_balance.get("status") != "ok":
            return result

        pre_share = float(pre_balance["dominant_share"])
        post_share = float(post_balance["dominant_share"])
        improvement = pre_share - post_share
        result.update(
            {
                "status": "ok",
                "dominant_share_delta": improvement,
                "improved": improvement > 0,
                "balanced": bool(post_balance.get("balanced")),
            }
        )
        return result

    def _convergence_summary(
        self,
        history: list[dict[str, Any]],
        best_iteration: int,
    ) -> dict[str, Any]:
        real_iterations = [
            entry
            for entry in history
            if isinstance(entry, dict) and isinstance(entry.get("comparison"), dict)
        ]
        if not real_iterations:
            return {
                "status": "not_evaluated",
                "best_iteration": best_iteration,
                "reason": "No completed real optimization iterations.",
            }

        accepted = [
            entry
            for entry in real_iterations
            if entry.get("comparison", {}).get("improved") is True
        ]
        balance_rows = [
            entry.get("aberration_balance")
            for entry in real_iterations
            if isinstance(entry.get("aberration_balance"), dict)
            and entry.get("aberration_balance", {}).get("status") == "ok"
        ]
        last_balance = balance_rows[-1] if balance_rows else None
        if last_balance and last_balance.get("balanced"):
            status = "balanced"
        elif accepted:
            status = "improving"
        else:
            status = "not_improving"

        return {
            "status": status,
            "best_iteration": best_iteration,
            "iterations": len(real_iterations),
            "accepted_iterations": [entry.get("iteration") for entry in accepted],
            "last_aberration_balance": last_balance,
        }

    def _save_best_version(
        self, system: Any, iteration: int, metrics: dict[str, Any]
    ) -> str | None:
        """Save the current system as the best version so far.

        Returns the snapshot path on success, or None on failure.
        """
        # Save to a temporary file first, then snapshot it
        tmp_dir = Path(tempfile.gettempdir()) / "opticcopilot_loop"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = tmp_dir / f"best_iter_{iteration}.zmx"

        try:
            if hasattr(system, "save_system"):
                system.save_system(str(tmp_path))
            else:
                # Unwrap and use ZOS-API SaveAs
                from opticcopilot.zemax.utils import _unwrap_system

                sys = _unwrap_system(system)
                sys.SaveAs(str(tmp_path))
        except Exception as exc:
            logger.warning("save_system_failed", error=str(exc))
            return None

        try:
            snap = save_snapshot(
                system_id="optimization_loop",
                source_path=str(tmp_path),
                metadata={"iteration": iteration, "metrics": metrics},
            )
            if snap.success:
                return snap.data
        except Exception as exc:
            logger.warning("save_snapshot_failed", error=str(exc))

        return None

    def _save_rollback_point(self, system: Any, iteration: int) -> Path | None:
        tmp_dir = Path(tempfile.gettempdir()) / "opticcopilot_loop"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        path = tmp_dir / f"rollback_iter_{iteration}.zmx"
        try:
            if hasattr(system, "save_system"):
                system.save_system(str(path))
            else:
                from opticcopilot.zemax.utils import _unwrap_system

                _unwrap_system(system).SaveAs(str(path))
            return path
        except Exception as exc:
            logger.warning("save_rollback_point_failed", error=str(exc))
            return None

    def _restore_rollback_point(self, system: Any, rollback_path: Path | None) -> None:
        if rollback_path is None or not rollback_path.exists():
            return
        try:
            if hasattr(system, "open_system"):
                system.open_system(str(rollback_path))
            else:
                from opticcopilot.zemax.utils import _unwrap_system

                _unwrap_system(system).LoadFile(str(rollback_path), False)
        except Exception as exc:
            logger.warning(
                "restore_rollback_point_failed",
                path=str(rollback_path),
                error=str(exc),
            )


def _default_operands_for_issue(
    operand_type: str,
    weight: float,
) -> list[dict[str, Any]]:
    """Create real MFE operands when a merit template omitted an issue class."""
    if operand_type in {"MTFT", "MTFS", "MTFA"}:
        return [
            {
                "type": operand_type,
                "target": 0.2,
                "weight": weight,
                "params": {
                    "Sampling": 1,
                    "Wave": 0,
                    "Field": field_idx,
                    "Frequency": 20.0,
                    "Grid": 0,
                    "DataType": 0,
                },
            }
            for field_idx in (1, 2, 3)
        ]
    if operand_type in {"RSCE", "RSRE"}:
        return [
            {
                "type": operand_type,
                "target": 0.0,
                "weight": weight,
                "params": {"Ring": 4, "Wave": 0, "Hx": 0.0, "Hy": hy},
            }
            for hy in (0.0, 0.5, 1.0)
        ]
    return [{"type": operand_type, "target": 0.0, "weight": weight, "params": {}}]
