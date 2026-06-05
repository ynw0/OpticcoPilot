"""Chief Optical Designer - the master AI orchestrator for autonomous lens design.

Integrates all subsystems: Memory, Reasoning, Design Loop, Merit Intelligence,
and existing agents into a single pipeline that mimics how a Chief Optical
Designer thinks and works.
"""

from __future__ import annotations

from copy import deepcopy
from functools import partial
from pathlib import Path
from typing import Any

from opticcopilot.agents.base import AgentResult, TaskContext
from opticcopilot.agents.design_architecture_stages import (
    _resolve_architecture_and_glass,
)
from opticcopilot.agents.design_decisions import (
    _apply_optimization_focus_to_merit,
    _build_asphere_policy_decision,
    _build_clarification_request,
    _build_optimization_strategy_decision,
    _build_post_iteration_optimization_decision,
    _build_pre_optimization_focus_decision,
    _confirmed_bool,
    _confirmed_rationale,
    _confirmed_source,
    _decision_history_entry,
    _fill_default_missing_inputs,
    _is_existing_zemax_path,
    _missing_required_design_inputs,
    _parse_confirmed_decisions,
    _pause_for_decision,
    _strategy_from_confirmation,
    _unsupported_requested_capability,
)
from opticcopilot.agents.design_optimization_stages import (
    _apply_successful_optimization_result,
    _optimization_specs,
    _try_asphere_optimization,
)
from opticcopilot.agents.design_pipeline_stages import (
    _complete_design_after_architecture,
)
from opticcopilot.agents.design_requirements_stages import (
    _finalize_design_result,
    _load_similar_designs,
    _parse_and_confirm_requirements,
    _prepare_design_interaction,
)
from opticcopilot.agents.design_starting_point_stages import (
    _build_design_structure_and_select_starting_point,
)
from opticcopilot.agents.design_strategy_stages import (
    _configure_merit_strategy_and_asphere,
)
from opticcopilot.agents.design_stages import (
    _acceptance_passed,
    _assert_surface_count_unchanged,
    _choose_viable_starting_point,
    _extract_lens_materials,
    _normalize_lens_form,
    _prepare_starting_point_system,
    _safe_output_stem,
    _starting_point_probe_paths,
    _validate_pre_merit_feasibility,
)
from opticcopilot.agents.lens_architect import LensArchitectAgent
from opticcopilot.config import get_settings
from opticcopilot.core.decisions import (
    InteractionMode,
    normalize_interaction_mode,
    should_pause_decision,
)
from opticcopilot.core.design_loop import DesignLoop, LoopState
from opticcopilot.core.llm import get_llm_client
from opticcopilot.core.requirements import DesignRequirements, parse_requirements_ai_first
from opticcopilot.memory.store import DesignMemory


class ChiefDesignResult:
    """Complete result from the Chief Designer pipeline."""

    def __init__(self) -> None:
        self.requirements: DesignRequirements | None = None
        self.design: dict[str, Any] = {}
        self.reasoning_trace: list[str] = []
        self.merit_function_config: dict[str, Any] = {}
        self.performance_metrics: dict[str, Any] = {}
        self.memory_id: str | None = None
        self.similar_designs: list[dict[str, Any]] = []
        self.loop_summary: dict[str, Any] = {}
        self.clarification_required: bool = False
        self.clarification_question: str = ""
        self.clarification_options: list[dict[str, Any]] = []
        self.decision_points: list[dict[str, Any]] = []
        self.decision_history: list[dict[str, Any]] = []
        self.success: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "requirements": self.requirements.model_dump() if self.requirements else {},
            "design": self.design,
            "reasoning_trace": self.reasoning_trace,
            "merit_function": self.merit_function_config,
            "performance": self.performance_metrics,
            "memory_id": self.memory_id,
            "similar_designs": self.similar_designs,
            "loop": self.loop_summary,
            "clarification_required": self.clarification_required,
            "clarification_question": self.clarification_question,
            "clarification_options": self.clarification_options,
            "decision_points": self.decision_points,
            "decision_history": self.decision_history,
            "success": self.success,
        }


class ChiefDesigner:
    """The AI Chief Optical Designer.

    Orchestrates the complete optical design pipeline from requirements
    to optimized lens with full reasoning trace and memory integration.
    """

    def __init__(
        self,
        memory_path: str = "data/design_history.db",
        max_iterations: int = 5,
        interaction_mode: str | None = None,
        decision_timeout_seconds: int | None = None,
    ) -> None:
        self.memory = DesignMemory(memory_path)
        self.lens_architect = LensArchitectAgent()
        self.max_iterations = max_iterations
        self.tool_registry = None
        settings = get_settings()
        self.interaction_mode: InteractionMode = normalize_interaction_mode(
            interaction_mode or settings.agents.interaction_mode
        )
        self.decision_timeout_seconds = (
            int(decision_timeout_seconds)
            if decision_timeout_seconds is not None
            else int(settings.agents.decision_timeout_seconds)
        )

    def design(
        self,
        requirements_text: str,
        *,
        interaction_mode: str | None = None,
        decision_timeout_seconds: int | None = None,
        confirmed_decisions: dict[str, Any] | None = None,
        starting_point_path: str | None = None,
    ) -> ChiefDesignResult:
        """Execute the complete autonomous design pipeline."""
        result = ChiefDesignResult()
        (
            active_mode,
            active_timeout,
            confirmed_decisions,
            requirements_confirmed,
        ) = _prepare_design_interaction(
            requirements_text,
            interaction_mode=interaction_mode,
            default_interaction_mode=self.interaction_mode,
            decision_timeout_seconds=decision_timeout_seconds,
            default_decision_timeout_seconds=self.decision_timeout_seconds,
            confirmed_decisions=confirmed_decisions,
        )

        (
            req,
            real_starting_point_supplied,
            requirements_paused,
        ) = _parse_and_confirm_requirements(
            requirements_text,
            result,
            starting_point_path=starting_point_path,
            active_mode=active_mode,
            confirmed_decisions=confirmed_decisions,
            requirements_confirmed=requirements_confirmed,
            parse_requirements=parse_requirements_ai_first,
        )
        if requirements_paused:
            return result

        req_dict = {k: v for k, v in req.model_dump().items() if v is not None}
        _load_similar_designs(result, req_dict, memory=self.memory)

        architecture_paused, form_result, glass_result = _resolve_architecture_and_glass(
            req,
            result,
            req_dict,
            lens_architect=self.lens_architect,
            tool_registry=self.tool_registry,
            llm_client_factory=get_llm_client,
            real_starting_point_supplied=real_starting_point_supplied,
            active_mode=active_mode,
            active_timeout=active_timeout,
            confirmed_decisions=confirmed_decisions,
        )
        if architecture_paused:
            return result

        if _complete_design_after_architecture(
            req,
            result,
            req_dict,
            form_result=form_result,
            glass_result=glass_result,
            real_starting_point_supplied=real_starting_point_supplied,
            active_mode=active_mode,
            active_timeout=active_timeout,
            confirmed_decisions=confirmed_decisions,
            build_design_structure_and_select_starting_point=(
                _build_design_structure_and_select_starting_point
            ),
            configure_merit_strategy_and_asphere=_configure_merit_strategy_and_asphere,
            run_real_design_loop=self._run_real_design_loop,
            finalize_design_result=partial(_finalize_design_result, memory=self.memory),
        ):
            return result
        return result

    def _run_real_design_loop(
        self,
        req: DesignRequirements,
        result: ChiefDesignResult,
        *,
        active_mode: InteractionMode,
        active_timeout: int,
        confirmed_decisions: dict[str, str],
    ) -> DesignLoop:
        targets = {}
        if req.mtf_target:
            targets["mtf"] = req.mtf_target
        if req.distortion_limit:
            targets["distortion"] = req.distortion_limit
        if req.cra_max:
            targets["cra"] = req.cra_max

        loop = DesignLoop(max_iterations=self.max_iterations, targets=targets)
        loop.start()

        try:
            self._zemax_design_loop(
                req,
                result,
                loop,
                targets,
                interaction_mode=active_mode,
                decision_timeout_seconds=active_timeout,
                confirmed_decisions=confirmed_decisions,
        )
        except Exception as exc:
            result.reasoning_trace.append(f"Zemax design loop failed: {exc}")
            result.reasoning_trace.append(
                "Design halted: no rule-based or simulated optical results were substituted."
            )
            loop.state = LoopState.FAILED
            loop.record_iteration({
                "action": "halt",
                "reason": f"Real Zemax design loop failed: {exc}",
            })
        return loop

    def execute(self, task: TaskContext) -> AgentResult:
        """Execute the Chief Designer as an AgentProtocol adapter.

        Wraps the existing .design() method to conform to the AgentProtocol
        interface expected by the agent orchestrator.
        """
        req = task.context.get("requirements_text") or task.goal
        result = self.design(req)
        return AgentResult(
            success=result.success,
            data=result.to_dict(),
            messages=result.reasoning_trace,
        )

    def _open_and_prepare_zemax_starting_point(
        self,
        req: DesignRequirements,
        result: ChiefDesignResult,
    ) -> tuple[Any, str, Any, int]:
        from opticcopilot.zemax.aperture import apply_aperture_from_requirements
        from opticcopilot.zemax.connection import ZemaxConnection
        from opticcopilot.zemax.fields import set_fields
        from opticcopilot.zemax.system import (
            set_material_catalog,
            set_wavelength_preset,
        )
        from opticcopilot.zemax.wavelengths import set_wavelengths

        conn = ZemaxConnection()
        conn.connect(mode="standalone")

        lens_form = _normalize_lens_form(str(result.design.get("lens_form", "")))
        candidate_paths = _starting_point_probe_paths(req, result)
        if not candidate_paths:
            raise RuntimeError(
                "No Zemax starting-point file was selected; hardcoded prescriptions are disabled."
            )

        chosen = _choose_viable_starting_point(
            conn,
            req,
            result,
            candidate_paths=candidate_paths,
        )
        starting_point_path = chosen["path"]
        conn.open_system(str(starting_point_path))
        try:
            from opticcopilot.zemax.materials import ensure_common_glass_catalogs

            added_catalogs = ensure_common_glass_catalogs(conn)
            if added_catalogs:
                result.reasoning_trace.append(
                    f"Automatically added common glass catalogs: {', '.join(added_catalogs)}"
                )
        except Exception as exc:
            result.reasoning_trace.append(f"Failed to automatically add glass catalogs: {exc}")

        result.reasoning_trace.append(
            f"Loaded Zemax starting-point file: {starting_point_path}"
        )
        initial_surface_count = int(conn.primary_system.LDE.NumberOfSurfaces)
        result.design["starting_point_surface_count"] = initial_surface_count
        result.design["surfaces"] = initial_surface_count
        result.design["glasses"] = _extract_lens_materials(conn.primary_system)

        _prepare_starting_point_system(
            conn,
            req,
            set_material_catalog=set_material_catalog,
            set_wavelengths=set_wavelengths,
            set_wavelength_preset=set_wavelength_preset,
            set_aperture_for_requirements=apply_aperture_from_requirements,
            set_fields=set_fields,
            lens_form=lens_form,
            result=result,
        )
        return conn, lens_form, starting_point_path, initial_surface_count

    def _pause_for_pre_optimization_focus(
        self,
        conn: Any,
        req: DesignRequirements,
        result: ChiefDesignResult,
        loop: DesignLoop,
        *,
        decision_timeout_seconds: int,
    ) -> None:
        from opticcopilot.core.optimization_loop import OptimizationLoop

        analysis_loop = OptimizationLoop(max_iterations=1)
        current_metrics = analysis_loop._analyze_system(conn)
        current_error = analysis_loop._invalid_metrics_reason(current_metrics)
        if current_error:
            raise RuntimeError(
                f"Pre-optimization real Zemax analysis is invalid: {current_error}"
            )

        checkpoint_dir = Path("data/outputs/interactive_checkpoints")
        checkpoint_dir.mkdir(parents=True, exist_ok=True)
        checkpoint_path = (
            checkpoint_dir / f"{_safe_output_stem(req.raw_text)}_pre_focus.zmx"
        ).resolve()
        conn.save_system(str(checkpoint_path))
        loop.history = [
            {
                "action": "pre_optimization_analysis",
                "metrics": deepcopy(current_metrics),
                "snapshot_path": str(checkpoint_path),
            }
        ]
        loop._current_metrics = deepcopy(current_metrics)
        loop._current_metrics["continue_from_snapshot"] = str(checkpoint_path)

        decision = _build_pre_optimization_focus_decision(
            loop._current_metrics,
            snapshot_path=str(checkpoint_path),
            timeout_seconds=decision_timeout_seconds,
        )
        _pause_for_decision(
            result,
            decision,
            state="needs_pre_optimization_focus_decision",
        )
        loop.state = LoopState.REFINING
        result.reasoning_trace.append(
            "Pre-optimization real Zemax analysis is complete; waiting for the user to choose this pass's optimization focus."
        )

    def _finish_from_user_checkpoint(
        self,
        conn: Any,
        result: ChiefDesignResult,
        loop: DesignLoop,
    ) -> None:
        from opticcopilot.core.optimization_loop import OptimizationLoop

        analysis_loop = OptimizationLoop(max_iterations=1)
        final_metrics = analysis_loop._analyze_system(conn)
        final_error = analysis_loop._invalid_metrics_reason(final_metrics)
        if final_error:
            raise RuntimeError(f"Final real Zemax analysis is invalid: {final_error}")

        loop.history = [
            {
                "action": "finish_from_user_checkpoint",
                "metrics": deepcopy(final_metrics),
            }
        ]
        loop._current_metrics = deepcopy(final_metrics)
        loop.iteration = 0
        loop.state = LoopState.COMPLETE
        result.design["finish_requested"] = True
        result.reasoning_trace.append(
            "The user chose to finish; the current real Zemax snapshot was reanalyzed and is ready for report generation."
        )

    def _run_real_optimization_stage(
        self,
        conn: Any,
        req: DesignRequirements,
        result: ChiefDesignResult,
        loop: DesignLoop,
        targets: dict[str, float],
        *,
        lens_form: str,
        interaction_mode: InteractionMode,
        decision_timeout_seconds: int,
        confirmed_decisions: dict[str, str],
    ) -> bool:
        try:
            from opticcopilot.core.optimization_loop import OptimizationLoop

            finish_requested = str(
                confirmed_decisions.get("optimization_next_step") or ""
            ).strip().lower() in {"finish", "done", "complete", "report"}
            opt_result = None
            if finish_requested:
                self._finish_from_user_checkpoint(conn, result, loop)

            should_pause_after_iteration = should_pause_decision(
                "optimization_next_step", interaction_mode
            )
            run_iterations = 1 if should_pause_after_iteration else self.max_iterations
            opt_loop = OptimizationLoop(max_iterations=run_iterations)
            opt_specs = _optimization_specs(targets)
            if opt_result is None and not finish_requested:
                opt_result = opt_loop.run(
                    system=conn,
                    specs=opt_specs,
                    merit_config=result.merit_function_config,
                    max_iterations=run_iterations,
                    lens_form=lens_form,
                    optimization_strategy=result.merit_function_config.get("strategy", {}),
                )
            if not finish_requested and opt_result.get("success"):
                optimization_history = _apply_successful_optimization_result(
                    result,
                    loop,
                    opt_result,
                )
                if (
                    should_pause_after_iteration
                    and optimization_history
                    and not _acceptance_passed(loop._current_metrics)
                ):
                    self._pause_for_post_iteration_focus(
                        conn,
                        req,
                        result,
                        loop,
                        opt_result,
                        optimization_history,
                        decision_timeout_seconds=decision_timeout_seconds,
                    )
                    return True
                loop.state = LoopState.COMPLETE
            elif not finish_requested:
                error_msg = opt_result.get("error") or "Optimization loop did not improve the design."
                result.reasoning_trace.append(f"Optimization loop: {error_msg}")
                loop.history = opt_result.get("history", [])
                loop._current_metrics = opt_result.get("best_metrics", {})
                raise RuntimeError(error_msg)
        except Exception as exc:
            result.reasoning_trace.append(
                f"Optimization loop stopped: {exc}"
            )
            raise
        return False

    def _pause_for_post_iteration_focus(
        self,
        conn: Any,
        req: DesignRequirements,
        result: ChiefDesignResult,
        loop: DesignLoop,
        opt_result: dict[str, Any],
        optimization_history: list[dict[str, Any]],
        *,
        decision_timeout_seconds: int,
    ) -> None:
        snapshot_path = str(opt_result.get("best_snapshot_path") or "")
        if not snapshot_path:
            checkpoint_dir = Path("data/outputs/interactive_checkpoints")
            checkpoint_dir.mkdir(parents=True, exist_ok=True)
            checkpoint_path = (
                checkpoint_dir
                / f"{_safe_output_stem(req.raw_text)}_{loop.iteration}_next_step.zmx"
            ).resolve()
            conn.save_system(str(checkpoint_path))
            snapshot_path = str(checkpoint_path)
        if snapshot_path:
            loop._current_metrics["continue_from_snapshot"] = snapshot_path

        decision = _build_post_iteration_optimization_decision(
            loop._current_metrics,
            optimization_history,
            snapshot_path=snapshot_path,
            timeout_seconds=decision_timeout_seconds,
        )
        _pause_for_decision(
            result,
            decision,
            state="needs_post_iteration_optimization_decision",
        )
        loop.state = LoopState.REFINING
        result.reasoning_trace.append(
            "Zemax completed one real optimization pass and saved a snapshot; waiting for the user to choose the next optimization focus."
        )

    def _zemax_design_loop(
        self,
        req: DesignRequirements,
        result: ChiefDesignResult,
        loop: DesignLoop,
        targets: dict[str, float],
        *,
        interaction_mode: InteractionMode,
        decision_timeout_seconds: int,
        confirmed_decisions: dict[str, str],
    ) -> None:
        """Execute real Zemax design via ZOS-API.

        Loads a real Zemax starting point or creates a real ZOS-API system,
        builds a merit function, then runs optimization and analysis. Failures
        halt the design; no simulated optical result is substituted.
        """
        from opticcopilot.zemax.merit import build_merit_function
        from opticcopilot.zemax.surfaces import (
            configure_optimization_variables,
        )

        (
            conn,
            lens_form,
            starting_point_path,
            initial_surface_count,
        ) = self._open_and_prepare_zemax_starting_point(req, result)

        result.reasoning_trace.append(
            f"Pre-merit ray feasibility check passed: {_validate_pre_merit_feasibility(conn)}"
        )

        needs_pre_optimization_focus = (
            _is_existing_zemax_path(starting_point_path)
            and not confirmed_decisions.get("optimization_strategy")
            and not confirmed_decisions.get("optimization_next_step")
            and should_pause_decision("optimization_next_step", interaction_mode)
        )
        if needs_pre_optimization_focus:
            self._pause_for_pre_optimization_focus(
                conn,
                req,
                result,
                loop,
                decision_timeout_seconds=decision_timeout_seconds,
            )
            conn.disconnect()
            return

        # Build Merit Function from intelligent config
        build_merit_function(conn, result.merit_function_config)

        variables = configure_optimization_variables(
            conn,
            lens_form=lens_form,
            allow_air_gap_thickness=True,
        )
        result.reasoning_trace.append(
            f"Configured protected optimization variables: {variables}"
        )

        if self._run_real_optimization_stage(
            conn,
            req,
            result,
            loop,
            targets,
            lens_form=lens_form,
            interaction_mode=interaction_mode,
            decision_timeout_seconds=decision_timeout_seconds,
            confirmed_decisions=confirmed_decisions,
        ):
            conn.disconnect()
            return

        _assert_surface_count_unchanged(
            conn,
            initial_surface_count,
            stage="fixed-structure optimization",
        )
        result.design["final_surface_count"] = int(conn.primary_system.LDE.NumberOfSurfaces)

        # Stage 8b: Asphere optimization (if allowed and beneficial)
        if not bool(result.design.get("finish_requested")):
            _try_asphere_optimization(conn, req, result, loop)
        result.design["final_surface_count"] = int(conn.primary_system.LDE.NumberOfSurfaces)

        # Save the design and generate a report from the real analysis data.
        from opticcopilot.reports.generator import generate_report

        output_dir = Path("data/outputs")
        output_dir.mkdir(parents=True, exist_ok=True)
        stem = _safe_output_stem(req.raw_text)
        save_path = str((output_dir / f"{stem}_{loop.iteration}.zmx").resolve())
        conn.save_system(save_path)
        result.design["zmx_path"] = save_path

        report_path = str((output_dir / f"{stem}_{loop.iteration}_report.md").resolve())
        analyses = dict(getattr(loop, "_current_metrics", {}) or {})
        analyses["decision_history"] = result.decision_history
        report_text = generate_report(
            result.design.get("name", "OpticCopilot Design"),
            analyses,
            output_path=report_path,
        )
        if not report_text:
            raise RuntimeError("Report generation returned empty output.")
        result.design["report_path"] = report_path
        conn.disconnect()

        result.reasoning_trace.append(
            f"Design saved to {save_path} ({loop.iteration} optimization loops)."
        )
        result.reasoning_trace.append(f"Report saved to {report_path}")

