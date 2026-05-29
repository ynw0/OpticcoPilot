"""Closed-loop optimization workflow for OpticCopilot.

Implements the iterative Analyze -> Identify Issue -> Optimize -> Compare
cycle, delegating to AnalysisAgent, OptimizationAgent, and ZemaxOperatorAgent.
"""

from __future__ import annotations

import os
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
    try:
        import clr  # type: ignore[import-not-found]
        return True
    except ImportError:
        return False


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

    def run(
        self,
        system: Any,
        specs: dict[str, Any] | None = None,
        merit_config: dict[str, Any] | None = None,
        max_iterations: int | None = None,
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
            return {
                "success": False,
                "best_metrics": {},
                "best_iteration": -1,
                "best_snapshot_path": None,
                "history": [],
                "error": "Zemax not connected. Run on Windows with OpticStudio.",
            }

        specs = specs or {}
        merit_config = merit_config or {}
        max_iter = max_iterations if max_iterations is not None else self.max_iterations

        # Initialize agents if not provided
        self._ensure_agents()

        best_metrics: dict[str, Any] | None = None
        best_iteration = -1
        best_snapshot_path: str | None = None
        self.history.clear()

        for iteration in range(1, max_iter + 1):
            logger.info("optimization_loop_start", iteration=iteration, max=max_iter)

            # 1. Analyze current system
            pre_metrics = self._analyze_system(system)
            logger.info(
                "pre_optimization_metrics", iteration=iteration, metrics=pre_metrics
            )

            # 2. Find dominant issue
            issues = self._identify_issues(pre_metrics, specs)
            logger.info("identified_issues", iteration=iteration, issues=issues)

            if not issues:
                logger.info("no_issues_found", iteration=iteration)
                best_metrics = pre_metrics
                best_iteration = iteration
                break

            dominant_issue = issues[0]

            # 3. Modify variables
            self._modify_variables(system, dominant_issue)

            # 4. Modify merit weights
            self._modify_merit_weights(
                system, merit_config, dominant_issue, pre_metrics
            )

            # 5. Run optimization
            opt_result = self._run_optimization(system)
            logger.info("optimization_result", iteration=iteration, result=opt_result)

            # 6. Re-analyze
            post_metrics = self._analyze_system(system)
            logger.info(
                "post_optimization_metrics", iteration=iteration, metrics=post_metrics
            )

            # 7. Compare
            comparison = self._compare_iterations(pre_metrics, post_metrics, specs)
            logger.info("comparison", iteration=iteration, comparison=comparison)

            # Record iteration
            entry = {
                "iteration": iteration,
                "pre_metrics": pre_metrics,
                "post_metrics": post_metrics,
                "dominant_issue": dominant_issue,
                "optimization": opt_result,
                "comparison": comparison,
            }
            self.history.append(entry)

            # 8. Save best version if improved
            if comparison.get("improved", False):
                best_metrics = post_metrics
                best_iteration = iteration
                snapshot_path = self._save_best_version(system, iteration, post_metrics)
                if snapshot_path:
                    best_snapshot_path = snapshot_path

        return {
            "success": best_iteration >= 0,
            "best_metrics": best_metrics or {},
            "best_iteration": best_iteration,
            "best_snapshot_path": best_snapshot_path,
            "history": self.history,
            "error": None,
        }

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
        from opticcopilot.zemax.analysis import (
            get_system_metrics,
            run_mtf,
            run_spot_diagram,
        )

        metrics: dict[str, Any] = {}
        try:
            metrics.update(get_system_metrics(system))
        except Exception as exc:
            logger.warning("get_system_metrics_failed", error=str(exc))

        try:
            mtf = run_mtf(system)
            metrics["mtf"] = getattr(mtf, "mtf_values", {})
            metrics["average_mtf"] = self._compute_average_mtf(mtf)
        except Exception as exc:
            logger.warning("run_mtf_failed", error=str(exc))

        try:
            spot = run_spot_diagram(system)
            metrics["rms_spot"] = getattr(spot, "rms_radius", {})
            rms_values = getattr(spot, "rms_radius", {})
            metrics["average_rms_spot"] = (
                sum((v or 0) for v in rms_values.values())
                / max(len(rms_values), 1)
                if rms_values
                else 0.0
            )
        except Exception as exc:
            logger.warning("run_spot_diagram_failed", error=str(exc))

        # Derive a composite merit value for comparison
        metrics["merit_value"] = self._derive_merit_value(metrics)
        return metrics

    def _compute_average_mtf(self, mtf_result: Any) -> float:
        """Compute average MTF across all fields/series."""
        mtf_values = getattr(mtf_result, "mtf_values", {})
        if not mtf_values:
            return 0.0
        all_values: list[float] = []
        for series in mtf_values.values():
            if isinstance(series, (list, tuple)):
                all_values.extend(float(v) for v in series if v is not None)
            elif isinstance(series, dict):
                all_values.extend(float(v) for v in series.values() if v is not None)
            else:
                try:
                    all_values.append(float(series))
                except (TypeError, ValueError):
                    pass
        if not all_values:
            return 0.0
        return sum(all_values) / len(all_values)

    def _derive_merit_value(self, metrics: dict[str, Any]) -> float:
        """Derive a single scalar merit value from metrics (lower is better)."""
        # Simple weighted combination: lower MTF and higher spot/disto/CRA are worse
        score = 0.0
        avg_mtf = metrics.get("average_mtf", 0)
        if avg_mtf:
            score += 1.0 / max(avg_mtf, 0.001)
        avg_spot = metrics.get("average_rms_spot", 0)
        if avg_spot:
            score += avg_spot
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
        """Identify dominant issues using AnalysisAgent or rule-based fallback."""
        from opticcopilot.agents.base import TaskContext

        analysis_results = {
            "mtf": {
                "mtf_values": metrics.get("mtf", {}),
                "average_mtf": metrics.get("average_mtf", 0),
            },
            "spot": {"rms_radius": metrics.get("rms_spot", {})},
            "distortion": metrics.get("distortion", 0),
            "cra": metrics.get("cra", 0),
        }

        if self.analysis_agent:
            try:
                task = TaskContext(
                    goal="identify dominant optical issues",
                    context={
                        "analysis_results": analysis_results,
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

        # Rule-based fallback
        issues: list[dict[str, Any]] = []
        target_mtf = specs.get("mtf_target", 0.3)
        avg_mtf = metrics.get("average_mtf", 0)
        if avg_mtf < target_mtf:
            issues.append(
                {
                    "type": "low_mtf",
                    "severity": "critical" if avg_mtf < 0.15 else "warning",
                    "detail": f"Average MTF {avg_mtf:.3f} below target {target_mtf}",
                }
            )

        avg_spot = metrics.get("average_rms_spot", 0)
        if avg_spot > 2.0:
            issues.append(
                {
                    "type": "large_spot",
                    "severity": "warning",
                    "detail": f"Average RMS spot {avg_spot:.3f} um > 2.0",
                }
            )

        distortion = metrics.get("distortion", 0)
        # distortion may be a dict — extract max value
        if isinstance(distortion, dict):
            dist_val = max((v for v in distortion.values() if isinstance(v, (int, float))), default=0.0)
        else:
            dist_val = float(distortion) if distortion else 0.0
        if dist_val > 5.0:
            issues.append(
                {
                    "type": "high_distortion",
                    "severity": "warning",
                    "detail": f"Distortion {dist_val:.1f}% > 5%",
                }
            )

        cra = metrics.get("cra", 0)
        # cra may be a list — use max value
        if isinstance(cra, (list, tuple)):
            cra_val = max((float(v) for v in cra), default=0.0)
        else:
            cra_val = float(cra) if cra else 0.0
        target_cra = specs.get("cra_max", 30)
        if cra_val > target_cra:
            issues.append(
                {
                    "type": "high_cra",
                    "severity": "warning",
                    "detail": f"CRA {cra_val:.1f} deg > target {target_cra} deg",
                }
            )

        return issues

    def _modify_variables(self, system: Any, issue: dict[str, Any]) -> None:
        """Set optimization variables based on the dominant issue."""
        from opticcopilot.zemax.surfaces import set_variable
        from opticcopilot.zemax.utils import _unwrap_system

        sys = _unwrap_system(system)
        try:
            lde = sys.LDE
            n_surf = lde.NumberOfSurfaces
        except Exception as exc:
            logger.warning("modify_variables_failed", error=str(exc))
            return

        for i in range(1, n_surf - 1):  # Skip OBJ and IMA
            try:
                set_variable(sys, i, "radius")
                set_variable(sys, i, "thickness")
            except Exception as exc:
                logger.warning("set_variable_failed", surface=i, error=str(exc))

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
            "low_mtf": {"MTFA": 2.0, "MTFT": 2.0},
            "large_spot": {"RSCE": 2.0, "RSRE": 2.0},
            "high_distortion": {"DIMX": 2.0, "DISA": 2.0},
            "high_cra": {"RAID": 2.0, "ANAR": 1.5},
        }.get(issue_type, {})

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

        # Direct fallback: boost weights for the dominant issue
        if weight_boost and merit_config:
            operands = merit_config.get("operands", [])
            # operands may be a list of dicts — normalize to dict keyed by type
            if isinstance(operands, list):
                operand_dict = {op.get("type", f"op_{i}"): op for i, op in enumerate(operands)}
            else:
                operand_dict = operands
            for operand, boost in weight_boost.items():
                if operand in operand_dict:
                    operand_dict[operand]["weight"] = (
                        operand_dict[operand].get("weight", 1.0) * boost
                    )
                else:
                    operand_dict[operand] = {"target": 0, "weight": boost}
            merit_config["operands"] = operand_dict
            logger.info(
                "direct_merit_weight_adjust", issue=issue_type, boosts=weight_boost
            )

    def _run_optimization(self, system: Any) -> dict[str, Any]:
        """Run local and optional hammer optimization."""
        from opticcopilot.zemax.optimizer import (
            run_hammer_optimization,
            run_local_optimization,
        )

        result: dict[str, Any] = {}

        try:
            local = run_local_optimization(system, max_cycles=10)
            result["local"] = {
                "initial_merit": local.initial_merit,
                "final_merit": local.final_merit,
                "iterations": local.iterations,
                "improved": local.improved,
            }
        except Exception as exc:
            logger.error("local_optimization_failed", error=str(exc))
            result["local_error"] = str(exc)
            return result

        if local.improved:
            try:
                hammer = run_hammer_optimization(system, timeout_seconds=5)
                if hammer.success and hammer.data:
                    result["hammer"] = {
                        "final_merit": hammer.data.final_merit,
                        "improved": hammer.data.improved,
                    }
            except Exception as exc:
                logger.warning("hammer_optimization_failed", error=str(exc))

        return result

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
            spot_rms=pre.get("average_rms_spot", 0),
            distortion=pre.get("distortion", 0),
            cra=pre.get("cra", 0),
            merit_value=pre.get("merit_value", float("inf")),
        )
        post_design = DesignMetrics(
            name="post",
            mtf_on_axis=post.get("average_mtf", 0),
            spot_rms=post.get("average_rms_spot", 0),
            distortion=post.get("distortion", 0),
            cra=post.get("cra", 0),
            merit_value=post.get("merit_value", float("inf")),
        )

        comparison = compare_designs([pre_design, post_design])
        best_name = comparison.get("best", "pre")
        improved = best_name == "post"

        return {
            "improved": improved,
            "best": best_name,
            "pre_score": pre_design.weight_score,
            "post_score": post_design.weight_score,
            "ranked": comparison.get("ranked", []),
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


