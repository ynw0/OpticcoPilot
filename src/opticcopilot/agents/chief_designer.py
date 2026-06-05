"""Chief Optical Designer - the master AI orchestrator for autonomous lens design.

Integrates all subsystems: Memory, Reasoning, Design Loop, Merit Intelligence,
and existing agents into a single pipeline that mimics how a Chief Optical
Designer thinks and works.
"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from opticcopilot.agents.base import AgentResult, TaskContext
from opticcopilot.agents.design_decisions import (
    _apply_optimization_focus_to_merit,
    _build_asphere_policy_decision,
    _build_clarification_request,
    _build_glass_decision,
    _build_lens_form_decision,
    _build_optimization_strategy_decision,
    _build_post_iteration_optimization_decision,
    _build_pre_optimization_focus_decision,
    _confirmed_bool,
    _confirmed_int,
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
from opticcopilot.agents.design_stages import (
    _acceptance_passed,
    _assert_surface_count_unchanged,
    _build_initial_merit,
    _choose_viable_starting_point,
    _enforce_requirement_lens_form,
    _estimate_surface_count,
    _explicit_lens_form,
    _extract_lens_materials,
    _normalize_lens_form,
    _prepare_starting_point_system,
    _safe_output_stem,
    _starting_point_option,
    _starting_point_probe_paths,
    _validate_pre_merit_feasibility,
)
from opticcopilot.agents.explainer import explain_decision
from opticcopilot.agents.lens_architect import LensArchitectAgent
from opticcopilot.config import get_settings
from opticcopilot.core.decisions import (
    DecisionOption,
    DecisionPoint,
    InteractionMode,
    normalize_interaction_mode,
    should_pause_decision,
)
from opticcopilot.core.design_loop import DesignLoop, LoopState
from opticcopilot.core.llm import get_llm_client
from opticcopilot.core.messages import message_text
from opticcopilot.core.requirements import DesignRequirements, parse_requirements_ai_first
from opticcopilot.memory.design_record import DesignRecord
from opticcopilot.memory.similarity import find_similar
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
        """Execute the complete autonomous design pipeline.

        Args:
            requirements_text: Natural language design requirements.
                Example: "Design a 50mm F4 Cooke Triplet for 35mm sensor"

        Returns:
            ChiefDesignResult with full design, reasoning, and metrics.
        """
        result = ChiefDesignResult()
        (
            active_mode,
            active_timeout,
            confirmed_decisions,
            requirements_confirmed,
        ) = self._prepare_design_interaction(
            requirements_text,
            interaction_mode=interaction_mode,
            decision_timeout_seconds=decision_timeout_seconds,
            confirmed_decisions=confirmed_decisions,
        )

        # Stage 1: Parse requirements
        (
            req,
            real_starting_point_supplied,
            requirements_paused,
        ) = self._parse_and_confirm_requirements(
            requirements_text,
            result,
            starting_point_path=starting_point_path,
            active_mode=active_mode,
            confirmed_decisions=confirmed_decisions,
            requirements_confirmed=requirements_confirmed,
        )
        if requirements_paused:
            return result

        # Stage 2: Search memory for similar designs
        req_dict = {k: v for k, v in req.model_dump().items() if v is not None}
        self._load_similar_designs(result, req_dict)

        # Stage 3 & 4: Reason about lens form and glass selection.
        # If the user explicitly named the lens form, treat that as confirmed
        # design intent and do not ask the LLM to re-infer the same choice.
        architect_used_fallback = False
        architect_fallback_warning = ""
        explicit_form = _explicit_lens_form(req)
        if explicit_form:
            form_result, glass_result = self._lens_form_from_explicit_request(
                result,
                explicit_form,
            )
        elif real_starting_point_supplied:
            form_result, glass_result = self._lens_form_from_existing_zemax_file(
                req,
                result,
            )
        else:
            try:
                architect_result, parsed = self._run_lens_architect_llm(req_dict)
                if architect_result.warnings or architect_result.execution_mode != "llm":
                    architect_used_fallback = True
                    architect_fallback_warning = (
                        architect_result.warnings[0]
                        if architect_result.warnings
                        else message_text(
                            "architect.degraded_warning",
                            mode=architect_result.execution_mode,
                        )
                    )
                form_result, glass_result = self._lens_form_from_llm_response(
                    result,
                    parsed,
                    req_dict,
                )
            except Exception as exc:
                architect_used_fallback = True
                architect_fallback_warning = message_text(
                    "architect.llm_fallback_warning",
                    error=exc,
                )
                form_result, glass_result = self._lens_form_from_architect_fallback(
                    result,
                    req_dict,
                    exc,
                )

        if architect_used_fallback:
            self._pause_for_architect_fallback(
                result,
                form_result=form_result,
                glass_result=glass_result,
                architect_fallback_warning=architect_fallback_warning,
            )
            return result

        _enforce_requirement_lens_form(req, form_result, result)
        if self._confirm_lens_form_decision(
            req,
            result,
            form_result=form_result,
            explicit_form=explicit_form,
            active_mode=active_mode,
            active_timeout=active_timeout,
            confirmed_decisions=confirmed_decisions,
        ):
            return result

        form_explanation = explain_decision("lens_form", req_dict, form_result)
        result.reasoning_trace.append(form_explanation)

        if self._confirm_glass_decision(
            result,
            glass_result=glass_result,
            real_starting_point_supplied=real_starting_point_supplied,
            active_mode=active_mode,
            active_timeout=active_timeout,
            confirmed_decisions=confirmed_decisions,
        ):
            return result

        glass_explanation = explain_decision(
            "glass_choice",
            {"lens_form": form_result["form"]},
            {"glasses": glass_result},
        )
        result.reasoning_trace.append(glass_explanation)

        if self._build_design_structure_and_select_starting_point(
            req,
            result,
            form_result=form_result,
            glass_result=glass_result,
            active_mode=active_mode,
            active_timeout=active_timeout,
            confirmed_decisions=confirmed_decisions,
        ):
            return result

        if self._configure_merit_strategy_and_asphere(
            req,
            result,
            form_result=form_result,
            real_starting_point_supplied=real_starting_point_supplied,
            active_mode=active_mode,
            active_timeout=active_timeout,
            confirmed_decisions=confirmed_decisions,
        ):
            return result

        loop = self._run_real_design_loop(
            req,
            result,
            active_mode=active_mode,
            active_timeout=active_timeout,
            confirmed_decisions=confirmed_decisions,
        )
        self._finalize_design_result(result, loop, req_dict)
        return result

    def _initialize_design_structure(
        self,
        req: DesignRequirements,
        result: ChiefDesignResult,
        form_result: dict[str, Any],
        glass_result: list[dict[str, Any]],
    ) -> None:
        result.design = {
            "name": req.raw_text[:60] or "Untitled design",
            "lens_form": form_result["form"],
            "glasses": [g.get("glass", "") for g in glass_result],
            "efl": req.efl,
            "f_number": req.f_number,
            "fov": req.fov,
            "surfaces": _estimate_surface_count(form_result["form"]),
        }

    def _record_selected_starting_point(
        self,
        req: DesignRequirements,
        result: ChiefDesignResult,
        *,
        starting_point: Any,
        starting_candidates: list[Any],
        confirmed_decisions: dict[str, str],
    ) -> None:
        result.design["starting_point_path"] = str(starting_point.path)
        result.design["starting_point_source"] = starting_point.source
        result.design["starting_point_rationale"] = starting_point.rationale
        result.design["starting_point_candidates"] = [
            candidate.to_dict()
            for candidate in starting_candidates
            if candidate.path.suffix.lower() in {".zmx", ".zos"}
        ][:32]
        if req.starting_point_path and not any(
            entry.get("stage") == "starting_point" for entry in result.decision_history
        ):
            result.decision_history.append(
                _decision_history_entry(
                    decision_id="starting_point",
                    stage="starting_point",
                    question="Choose a Zemax starting-point file before optimization starts.",
                    chosen_value={"path": str(starting_point.path)},
                    source=_confirmed_source(confirmed_decisions),
                    rationale=_confirmed_rationale(
                        confirmed_decisions,
                        "The user confirmed the starting-point file path in the request.",
                    ),
                )
            )
        result.reasoning_trace.append(
            f"Initial Zemax starting-point candidate: {starting_point.path} ({starting_point.rationale})"
        )

    def _confirm_lens_form_decision(
        self,
        req: DesignRequirements,
        result: ChiefDesignResult,
        *,
        form_result: dict[str, Any],
        explicit_form: str,
        active_mode: InteractionMode,
        active_timeout: int,
        confirmed_decisions: dict[str, str],
    ) -> bool:
        confirmed_lens_form = confirmed_decisions.get("lens_form")
        if confirmed_lens_form:
            form_result["form"] = _normalize_lens_form(str(confirmed_lens_form))
            form_result["rationale"] = (
                f"The user confirmed lens form {form_result['form']}."
            )
            result.decision_history.append(
                _decision_history_entry(
                    decision_id="lens_form",
                    stage="lens_form",
                    question="Choose the lens form.",
                    chosen_value={"lens_form": form_result["form"]},
                    source=_confirmed_source(confirmed_decisions),
                    rationale=_confirmed_rationale(
                        confirmed_decisions,
                        "The user confirmed the lens form in the request.",
                    ),
                )
            )
            return False

        if explicit_form:
            return False

        lens_form_decision = _build_lens_form_decision(
            req,
            form_result,
            timeout_seconds=active_timeout,
            normalize_lens_form=_normalize_lens_form,
        )
        if should_pause_decision("lens_form", active_mode):
            _pause_for_decision(
                result,
                lens_form_decision,
                state="needs_lens_form_confirmation",
            )
            return True

        result.decision_history.append(
            _decision_history_entry(
                decision_id=lens_form_decision.id,
                stage=lens_form_decision.stage,
                question=lens_form_decision.question,
                chosen_value=lens_form_decision.recommended_option.value,
                source="auto",
                rationale=lens_form_decision.recommended_option.rationale,
            )
        )
        result.reasoning_trace.append(
            "Decision lens_form: auto mode used "
            f"{form_result['form']}; rationale: {form_result.get('rationale', '')}"
        )
        return False

    def _run_lens_architect_llm(
        self,
        req_dict: dict[str, Any],
    ) -> tuple[AgentResult, dict[str, Any]]:
        architect_result = self.lens_architect.execute_with_llm(
            TaskContext(
                goal="recommend lens form",
                use_llm=True,
                context=req_dict,
                tool_registry=self.tool_registry,
            ),
            llm_client=get_llm_client(),
        )
        return architect_result, json.loads(architect_result.final_response)

    def _lens_form_from_explicit_request(
        self,
        result: ChiefDesignResult,
        explicit_form: str,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        form_result = {
            "form": explicit_form,
            "rationale": message_text(
                "architect.explicit_form_rationale",
                form=explicit_form,
            ),
            "confidence": 0.98,
        }
        glass_result = [
            {
                "source": "starting_point",
                "reason": message_text("architect.starting_point_glass_reason"),
            }
        ]
        result.reasoning_trace.append(
            message_text("architect.explicit_form", form=explicit_form)
        )
        return form_result, glass_result

    def _lens_form_from_existing_zemax_file(
        self,
        req: DesignRequirements,
        result: ChiefDesignResult,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        form_result = {
            "form": req.lens_type or "user_zemax_file",
            "rationale": message_text("architect.existing_file_rationale"),
            "confidence": 1.0,
        }
        glass_result = [
            {
                "source": "starting_point",
                "reason": message_text("architect.existing_file_glass_reason"),
            }
        ]
        result.reasoning_trace.append(message_text("architect.existing_file_trace"))
        return form_result, glass_result

    def _lens_form_from_llm_response(
        self,
        result: ChiefDesignResult,
        parsed: dict[str, Any],
        req_dict: dict[str, Any],
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        form = _normalize_lens_form(parsed.get("recommended_form", ""))
        if not form:
            raise ValueError("No recommended_form in LLM response")

        form_result = {
            "form": form,
            "rationale": parsed.get("reasoning", ""),
            "confidence": 0.9,
        }
        glass_result = self._glass_result_from_architect_response(
            parsed,
            req_dict,
            form,
        )
        result.reasoning_trace.append(
            message_text("architect.llm_recommended_form", form=form)
        )
        return form_result, glass_result

    def _lens_form_from_architect_fallback(
        self,
        result: ChiefDesignResult,
        req_dict: dict[str, Any],
        exc: Exception,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        form_result = self.lens_architect._reason_lens_form(req_dict)
        glass_result = self.lens_architect._reason_glass(
            req_dict, form_result["form"]
        )
        result.reasoning_trace.append(
            message_text("architect.llm_fallback_trace", error=exc)
        )
        return form_result, glass_result

    def _pause_for_architect_fallback(
        self,
        result: ChiefDesignResult,
        *,
        form_result: dict[str, Any],
        glass_result: list[dict[str, Any]],
        architect_fallback_warning: str,
    ) -> None:
        result.clarification_required = True
        result.clarification_question = message_text("architect.fallback_question")
        result.clarification_options = [
            {
                "label": message_text("architect.fallback_option_label"),
                "value": {
                    "form": form_result.get("form", ""),
                    "glasses": glass_result,
                },
                "rationale": message_text("architect.fallback_option_rationale"),
            }
        ]
        result.reasoning_trace.append(architect_fallback_warning)
        result.reasoning_trace.append(message_text("architect.fallback_pause_trace"))
        result.loop_summary = {
            "state": "needs_clarification",
            "missing": [],
            "fallback_warnings": [architect_fallback_warning],
            "terminal": False,
        }

    def _glass_result_from_architect_response(
        self,
        parsed: dict[str, Any],
        req_dict: dict[str, Any],
        form: str,
    ) -> list[dict[str, Any]]:
        raw_glasses = parsed.get("glasses", [])
        if not raw_glasses:
            return self.lens_architect._reason_glass(req_dict, form)

        glass_result: list[dict[str, Any]] = []
        for glass in raw_glasses:
            if isinstance(glass, dict):
                glass_result.append(glass)
            elif isinstance(glass, str):
                glass_result.append(
                    {"glass": glass, "reason": message_text("architect.llm_glass_reason")}
                )
        return glass_result

    def _confirm_glass_decision(
        self,
        result: ChiefDesignResult,
        *,
        glass_result: list[dict[str, Any]],
        real_starting_point_supplied: bool,
        active_mode: InteractionMode,
        active_timeout: int,
        confirmed_decisions: dict[str, str],
    ) -> bool:
        glass_decision = _build_glass_decision(
            glass_result,
            timeout_seconds=active_timeout,
        )
        confirmed_glass_policy = confirmed_decisions.get("glass_policy")
        if real_starting_point_supplied and not confirmed_glass_policy:
            result.decision_history.append(
                _decision_history_entry(
                    decision_id="glass",
                    stage="glass",
                    question=glass_decision.question,
                    chosen_value={"glass_policy": "starting_point_prescription"},
                    source="auto",
                    rationale=(
                        "When optimizing an existing real Zemax file, keep the starting glass prescription by default; "
                        "AI must not guess new glasses before optimization."
                    ),
                )
            )
            return False

        if confirmed_glass_policy:
            result.decision_history.append(
                _decision_history_entry(
                    decision_id="glass",
                    stage="glass",
                    question=glass_decision.question,
                    chosen_value={"glass_policy": confirmed_glass_policy},
                    source=_confirmed_source(confirmed_decisions),
                    rationale=_confirmed_rationale(
                        confirmed_decisions,
                        "The user confirmed the glass strategy in the request.",
                    ),
                )
            )
            return False

        if should_pause_decision("glass", active_mode):
            _pause_for_decision(
                result,
                glass_decision,
                state="needs_glass_confirmation",
            )
            return True

        result.decision_history.append(
            _decision_history_entry(
                decision_id=glass_decision.id,
                stage=glass_decision.stage,
                question=glass_decision.question,
                chosen_value=glass_decision.recommended_option.value,
                source="auto",
                rationale=glass_decision.recommended_option.rationale,
            )
        )
        return False

    def _configure_merit_strategy_and_asphere(
        self,
        req: DesignRequirements,
        result: ChiefDesignResult,
        *,
        form_result: dict[str, Any],
        real_starting_point_supplied: bool,
        active_mode: InteractionMode,
        active_timeout: int,
        confirmed_decisions: dict[str, str],
    ) -> bool:
        result.merit_function_config = _build_initial_merit(req, form_result["form"])
        result.reasoning_trace.append(
            "Defaulting to fixed-structure local optimization: after loading the real Zemax starting point, "
            "only protected variables are adjusted. Global structure search and aspheres are not added automatically."
        )

        if self._confirm_optimization_strategy(
            result,
            real_starting_point_supplied=real_starting_point_supplied,
            active_mode=active_mode,
            active_timeout=active_timeout,
            confirmed_decisions=confirmed_decisions,
        ):
            return True

        return self._handle_asphere_policy(
            req,
            result,
            active_mode=active_mode,
            active_timeout=active_timeout,
            confirmed_decisions=confirmed_decisions,
        )

    def _confirm_optimization_strategy(
        self,
        result: ChiefDesignResult,
        *,
        real_starting_point_supplied: bool,
        active_mode: InteractionMode,
        active_timeout: int,
        confirmed_decisions: dict[str, str],
    ) -> bool:
        optimization_decision = _build_optimization_strategy_decision(
            result.merit_function_config,
            timeout_seconds=active_timeout,
        )
        confirmed_strategy = confirmed_decisions.get("optimization_strategy")
        if confirmed_strategy:
            self._apply_confirmed_optimization_strategy(
                result,
                optimization_decision=optimization_decision,
                confirmed_strategy=str(confirmed_strategy),
                confirmed_decisions=confirmed_decisions,
            )
            return False

        if real_starting_point_supplied:
            self._record_existing_file_strategy_default(result, optimization_decision)
            return False

        if should_pause_decision("optimization_strategy", active_mode):
            _pause_for_decision(
                result,
                optimization_decision,
                state="needs_optimization_strategy_confirmation",
            )
            return True

        result.decision_history.append(
            _decision_history_entry(
                decision_id=optimization_decision.id,
                stage=optimization_decision.stage,
                question=optimization_decision.question,
                chosen_value=optimization_decision.recommended_option.value,
                source="auto",
                rationale=optimization_decision.recommended_option.rationale,
            )
        )
        return False

    def _apply_confirmed_optimization_strategy(
        self,
        result: ChiefDesignResult,
        *,
        optimization_decision: DecisionPoint,
        confirmed_strategy: str,
        confirmed_decisions: dict[str, str],
    ) -> None:
        strategy_config = _strategy_from_confirmation(confirmed_strategy)
        result.merit_function_config["strategy"] = strategy_config
        result.merit_function_config["optimization_type"] = strategy_config[
            "optimization_type"
        ]
        _apply_optimization_focus_to_merit(
            result.merit_function_config,
            strategy_config,
        )
        result.decision_history.append(
            _decision_history_entry(
                decision_id="optimization_strategy",
                stage="optimization_strategy",
                question=optimization_decision.question,
                chosen_value=strategy_config,
                source=_confirmed_source(confirmed_decisions),
                rationale=_confirmed_rationale(
                    confirmed_decisions,
                    "The user confirmed the optimization strategy in the request.",
                ),
            )
        )
        if confirmed_decisions.get("optimization_next_step"):
            result.decision_history.append(
                _decision_history_entry(
                    decision_id="optimization_next_step",
                    stage="optimization_next_step",
                    question="After the previous real Zemax optimization pass, the user chose the next action.",
                    chosen_value={
                        "next_step": confirmed_decisions["optimization_next_step"],
                        "optimization_strategy": confirmed_strategy,
                    },
                    source=_confirmed_source(confirmed_decisions),
                    rationale=_confirmed_rationale(
                        confirmed_decisions,
                        "The user confirmed the next optimization focus after the previous real analysis.",
                    ),
                )
            )

    def _record_existing_file_strategy_default(
        self,
        result: ChiefDesignResult,
        optimization_decision: DecisionPoint,
    ) -> None:
        result.decision_history.append(
            _decision_history_entry(
                decision_id="optimization_strategy",
                stage="optimization_strategy",
                question=optimization_decision.question,
                chosen_value=result.merit_function_config.get("strategy", {}),
                source="auto",
                rationale=(
                    "When optimizing an existing real Zemax file, first read the current real analysis results, "
                    "then ask the user for this pass's optimization focus."
                ),
            )
        )

    def _handle_asphere_policy(
        self,
        req: DesignRequirements,
        result: ChiefDesignResult,
        *,
        active_mode: InteractionMode,
        active_timeout: int,
        confirmed_decisions: dict[str, str],
    ) -> bool:
        asphere_decision = _build_asphere_policy_decision(
            req,
            timeout_seconds=active_timeout,
        )
        confirmed_allow_aspheres = confirmed_decisions.get("allow_aspheres")
        if confirmed_allow_aspheres is not None:
            req.allow_aspheres = _confirmed_bool(confirmed_allow_aspheres)
            max_aspheres = _confirmed_int(confirmed_decisions.get("max_asphere_surfaces"))
            if max_aspheres is not None:
                req.max_asphere_surfaces = max_aspheres
            result.decision_history.append(
                _decision_history_entry(
                    decision_id="asphere",
                    stage="asphere",
                    question=asphere_decision.question,
                    chosen_value={
                        "allow_aspheres": req.allow_aspheres,
                        "max_asphere_surfaces": req.max_asphere_surfaces or 0,
                    },
                    source=_confirmed_source(confirmed_decisions),
                    rationale=_confirmed_rationale(
                        confirmed_decisions,
                        "The user confirmed the asphere authorization policy.",
                    ),
                )
            )
            return False

        if (
            req.allow_aspheres is None
            and active_mode == "full"
            and should_pause_decision("asphere", active_mode)
        ):
            _pause_for_decision(
                result,
                asphere_decision,
                state="needs_asphere_policy_confirmation",
            )
            return True

        if req.allow_aspheres is None:
            recommended = asphere_decision.recommended_option.value
            req.allow_aspheres = bool(recommended.get("allow_aspheres", False))
            req.max_asphere_surfaces = int(recommended.get("max_asphere_surfaces", 0) or 0)
            result.decision_history.append(
                _decision_history_entry(
                    decision_id="asphere",
                    stage="asphere",
                    question=asphere_decision.question,
                    chosen_value=recommended,
                    source="auto",
                    rationale=asphere_decision.recommended_option.rationale,
                )
            )
        return False

    def _build_design_structure_and_select_starting_point(
        self,
        req: DesignRequirements,
        result: ChiefDesignResult,
        *,
        form_result: dict[str, Any],
        glass_result: list[dict[str, Any]],
        active_mode: InteractionMode,
        active_timeout: int,
        confirmed_decisions: dict[str, str],
    ) -> bool:
        self._initialize_design_structure(req, result, form_result, glass_result)

        try:
            from opticcopilot.knowledge.starting_point import select_starting_point

            starting_point, starting_candidates = select_starting_point(
                req,
                form_result["form"],
            )
            if starting_point is None and req.lens_type:
                alternate_starting_point, alternate_candidates = select_starting_point(
                    req,
                    req.lens_type,
                )
                if alternate_starting_point is not None:
                    result.reasoning_trace.append(
                        "The LLM lens form has no matching Zemax starting-point file; "
                        f"using the parsed user lens_type '{req.lens_type}' for starting-point selection."
                    )
                    starting_point = alternate_starting_point
                    starting_candidates = alternate_candidates
                    result.design["lens_form"] = req.lens_type
        except Exception as exc:
            result.clarification_required = True
            result.clarification_question = (
                f"The requested Zemax starting-point file cannot be used: {exc}. "
                "Please provide a valid .zmx/.zos starting_point_path."
            )
            result.clarification_options = []
            result.reasoning_trace.append(
                "Design paused: the Zemax starting-point file is invalid or unavailable."
            )
            result.loop_summary = {
                "state": "needs_clarification",
                "missing": ["starting_point_path"],
                "terminal": False,
            }
            return True

        if starting_point is None:
            result.clarification_required = True
            result.clarification_question = (
                "No Zemax .zmx/.zos starting-point file was found for the selected lens form "
                f"'{form_result['form']}'. Provide starting_point_path for a valid Zemax file before design starts."
            )
            result.clarification_options = [
                candidate.to_dict() for candidate in starting_candidates[:3]
            ]
            result.reasoning_trace.append(
                "Design paused: no starting-point file is available, and hardcoded prescriptions are disabled."
            )
            result.loop_summary = {
                "state": "needs_clarification",
                "missing": ["starting_point_path"],
                "terminal": False,
            }
            return True

        candidate_options = [
            _starting_point_option(candidate, recommended=(index == 0))
            for index, candidate in enumerate(starting_candidates[:8])
            if candidate.path.suffix.lower() in {".zmx", ".zos"}
        ]
        result.design["starting_point_candidates"] = [
            option["value"] for option in candidate_options
        ]

        if not req.starting_point_path:
            starting_point_paused = self._handle_starting_point_decision(
                result,
                candidate_options=candidate_options,
                active_mode=active_mode,
                active_timeout=active_timeout,
            )
            if starting_point_paused:
                return True

        self._record_selected_starting_point(
            req,
            result,
            starting_point=starting_point,
            starting_candidates=starting_candidates,
            confirmed_decisions=confirmed_decisions,
        )
        return False

    def _handle_starting_point_decision(
        self,
        result: ChiefDesignResult,
        *,
        candidate_options: list[dict[str, Any]],
        active_mode: InteractionMode,
        active_timeout: int,
    ) -> bool:
        question = (
            "Choose a Zemax starting-point file before optimization starts. "
            "Recommended options are based on lens-form compatibility and numeric fit, "
            "but OpticCopilot will not load or optimize any candidate until you confirm one "
            "or provide a custom starting_point_path."
        )
        decision = DecisionPoint(
            id="starting_point",
            stage="starting_point",
            question=question,
            options=[
                DecisionOption(
                    label=str(option["label"]),
                    value=option["value"],
                    rationale=str(option.get("rationale", "")),
                    recommended=bool(option.get("recommended")),
                )
                for option in candidate_options
            ],
            allow_custom=True,
            custom_hint="Paste a .zmx or .zos starting-point file path.",
            timeout_seconds=active_timeout,
        )
        clarification_payload = decision.to_clarification_payload()
        result.decision_points = [clarification_payload["decision_point"]]
        result.design["decision_point"] = clarification_payload["decision_point"]

        if should_pause_decision("starting_point", active_mode):
            result.clarification_required = True
            result.clarification_question = clarification_payload[
                "clarification_question"
            ]
            result.clarification_options = clarification_payload[
                "clarification_options"
            ]
            result.reasoning_trace.append(
                "Design paused: starting-point candidates were found and are waiting for user confirmation."
            )
            result.loop_summary = {
                "state": "needs_starting_point_confirmation",
                "missing": ["starting_point_path"],
                "interaction_mode": active_mode,
                "terminal": False,
            }
            return True

        result.decision_history.append(
            {
                "decision_id": decision.id,
                "stage": decision.stage,
                "question": decision.question,
                "chosen_value": decision.recommended_option.value,
                "source": "auto",
                "rationale": decision.recommended_option.rationale,
            }
        )
        result.reasoning_trace.append(
            "Decision starting_point: auto mode used the recommended "
            f"Zemax starting point {decision.recommended_option.value.get('path')}; "
            f"rationale: {decision.recommended_option.rationale}"
        )
        return False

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

    def _parse_and_confirm_requirements(
        self,
        requirements_text: str,
        result: ChiefDesignResult,
        *,
        starting_point_path: str | None,
        active_mode: InteractionMode,
        confirmed_decisions: dict[str, str],
        requirements_confirmed: bool,
    ) -> tuple[DesignRequirements, bool, bool]:
        req = parse_requirements_ai_first(requirements_text)
        if starting_point_path:
            req.starting_point_path = str(starting_point_path)
        result.requirements = req

        real_starting_point_supplied = _is_existing_zemax_path(req.starting_point_path)
        result.reasoning_trace.append(f"Parsed requirements: EFL={req.efl}mm, F/{req.f_number}")
        if req.assumptions:
            result.reasoning_trace.extend(f"Assumption: {item}" for item in req.assumptions)

        unsupported_capability = _unsupported_requested_capability(req)
        if unsupported_capability:
            result.clarification_required = True
            result.clarification_question = unsupported_capability["message"]
            result.clarification_options = unsupported_capability["options"]
            result.reasoning_trace.append(
                f"Design halted: {unsupported_capability['message']}"
            )
            result.loop_summary = {
                "state": "unsupported_capability",
                "capability": unsupported_capability["capability"],
                "subtype": req.capability_subtype,
                "terminal": True,
            }
            return req, real_starting_point_supplied, True

        requirements_paused = self._handle_requirement_fallback(
            req,
            result,
            real_starting_point_supplied=real_starting_point_supplied,
            active_mode=active_mode,
            confirmed_decisions=confirmed_decisions,
            requirements_confirmed=requirements_confirmed,
        )
        if requirements_paused:
            return req, real_starting_point_supplied, True

        missing_paused = self._handle_missing_required_inputs(
            req,
            result,
            active_mode=active_mode,
        )
        return req, real_starting_point_supplied, missing_paused

    def _handle_requirement_fallback(
        self,
        req: DesignRequirements,
        result: ChiefDesignResult,
        *,
        real_starting_point_supplied: bool,
        active_mode: InteractionMode,
        confirmed_decisions: dict[str, str],
        requirements_confirmed: bool,
    ) -> bool:
        if req.fallback_warnings and real_starting_point_supplied:
            result.reasoning_trace.extend(req.fallback_warnings)
            result.reasoning_trace.append(
                "The user supplied a real Zemax file, so requirement fallback does not block; "
                "the system will read real parameters from that file and continue."
            )
            return False

        if not req.fallback_warnings:
            return False

        result.reasoning_trace.extend(req.fallback_warnings)
        if requirements_confirmed:
            result.decision_history.append(
                _decision_history_entry(
                    decision_id="requirements",
                    stage="requirements",
                    question="Confirm rule-parsed requirement parameters.",
                    chosen_value=req.model_dump(),
                    source=_confirmed_source(confirmed_decisions),
                    rationale=_confirmed_rationale(
                        confirmed_decisions,
                        "The user confirmed the rule-parsed result, so the real Zemax design flow continues.",
                    ),
                )
            )
            result.reasoning_trace.append(
                "The user confirmed the rule-parsed result, so the real Zemax design flow continues."
            )
            return False

        if active_mode == "auto":
            result.reasoning_trace.append(
                "Auto mode: requirement extraction fell back to the rule parser and continues with parsed values."
            )
            return False

        result.clarification_required = True
        result.clarification_question = (
            "AI requirement extraction fell back to the rule parser. "
            "Confirm the parsed values or provide corrections before design continues."
        )
        result.clarification_options = [
            {
                "label": "Confirm parsed values",
                "value": {
                    "decision_id": "requirements",
                    **req.model_dump(),
                },
                "rationale": "After confirmation, the design will continue with the rule-parsed parameters.",
            }
        ]
        result.reasoning_trace.append("Design paused: rule-parser fallback is waiting for user confirmation.")
        result.loop_summary = {
            "state": "needs_clarification",
            "missing": [],
            "fallback_warnings": req.fallback_warnings,
            "terminal": False,
        }
        return True

    def _handle_missing_required_inputs(
        self,
        req: DesignRequirements,
        result: ChiefDesignResult,
        *,
        active_mode: InteractionMode,
    ) -> bool:
        missing = _missing_required_design_inputs(req)
        if not missing:
            return False

        if active_mode == "auto":
            _fill_default_missing_inputs(req, missing)
            result.reasoning_trace.append(
                f"Auto mode: missing {missing}; default values were filled so design can continue."
            )
            result.decision_history.append(
                _decision_history_entry(
                    decision_id="missing_inputs",
                    stage="missing_inputs",
                    question="Missing required parameters",
                    chosen_value={"filled_defaults": missing},
                    source="auto",
                    rationale="Auto mode filled missing parameters with defaults.",
                )
            )
            return False

        clarification = _build_clarification_request(req, missing)
        result.clarification_required = True
        result.clarification_question = clarification["question"]
        result.clarification_options = clarification["options"]
        result.reasoning_trace.append("Design paused: required parameters are missing and waiting for user confirmation.")
        result.loop_summary = {
            "state": "needs_clarification",
            "missing": missing,
            "terminal": False,
        }
        return True

    def _finalize_design_result(
        self,
        result: ChiefDesignResult,
        loop: DesignLoop,
        req_dict: dict[str, Any],
    ) -> None:
        result.loop_summary = loop.summary()
        result.loop_summary["history"] = loop.history
        result.performance_metrics = getattr(loop, "_current_metrics", {})

        acceptance_passed = _acceptance_passed(result.performance_metrics)
        user_finished = bool(result.design.get("finish_requested"))
        result.loop_summary["acceptance_passed"] = acceptance_passed
        result.loop_summary["user_finished"] = user_finished
        result.success = loop.is_complete() and (acceptance_passed or user_finished)

        if loop.is_complete() and not acceptance_passed:
            result.loop_summary["completed_with_issues"] = True
            result.loop_summary["reason"] = "The real Zemax design result did not pass acceptance."
            result.reasoning_trace.append(
                "The design produced real Zemax analysis results, but image-quality or acceptance metrics failed; "
                "it is not marked successful."
            )

        record = DesignRecord(
            requirements=req_dict,
            lens_structure=result.design,
            performance_metrics=result.performance_metrics,
            status="complete" if result.success else "completed_with_issues",
            reasoning_trace=result.reasoning_trace,
            decision_history=result.decision_history,
            merit_config=result.merit_function_config,
        )
        result.memory_id = self.memory.remember(record)
        result.reasoning_trace.append(
            f"Design was saved to memory (ID: {result.memory_id[:8]}...)."
        )

    def _load_similar_designs(
        self,
        result: ChiefDesignResult,
        req_dict: dict[str, Any],
    ) -> None:
        db = self.memory._db
        similar = find_similar(db, req_dict, top_k=3)
        result.similar_designs = [
            {
                "id": record.id,
                "efl": record.requirements.get("efl"),
                "status": record.status,
            }
            for record, _ in similar
            if record.id
        ]
        if result.similar_designs:
            result.reasoning_trace.append(
                f"Found {len(result.similar_designs)} similar historical designs for reference."
            )

    def _prepare_design_interaction(
        self,
        requirements_text: str,
        *,
        interaction_mode: str | None,
        decision_timeout_seconds: int | None,
        confirmed_decisions: dict[str, Any] | None,
    ) -> tuple[str, int, dict[str, str], bool]:
        active_mode = normalize_interaction_mode(interaction_mode or self.interaction_mode)
        active_timeout = (
            int(decision_timeout_seconds)
            if decision_timeout_seconds is not None
            else self.decision_timeout_seconds
        )
        parsed_confirmed_decisions = _parse_confirmed_decisions(requirements_text)
        if confirmed_decisions:
            parsed_confirmed_decisions.update(
                {
                    str(key): str(value)
                    for key, value in confirmed_decisions.items()
                    if value is not None
                }
            )
        requirements_confirmed = _confirmed_bool(
            parsed_confirmed_decisions.get("requirements")
        )
        return (
            active_mode,
            active_timeout,
            parsed_confirmed_decisions,
            requirements_confirmed,
        )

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

    def _optimization_specs(self, targets: dict[str, float]) -> dict[str, float]:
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
        self,
        result: ChiefDesignResult,
        loop: DesignLoop,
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
            opt_specs = self._optimization_specs(targets)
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
                optimization_history = self._apply_successful_optimization_result(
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
            self._try_asphere_optimization(conn, req, result, loop)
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

    def _try_asphere_optimization(
        self,
        conn: Any,
        req: DesignRequirements,
        result: ChiefDesignResult,
        loop: DesignLoop,
    ) -> None:
        """Attempt aspheric optimization only when the user explicitly allows it.

        Runs after the main spherical optimization loop only for explicit
        asphere requests. Uses rollback-safe
        ``optimize_aspheres``: if it does not improve real merit, the prior
        state is restored automatically.
        """
        if self._should_skip_asphere_optimization(req, result, loop):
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
                    f"Asphere optimization improved merit by {improvement:.4f} on surfaces {surfaces}."
                )
                result.design["aspheric_surfaces"] = surfaces
                result.design["asphere_result"] = {
                    "success": True,
                    "surfaces": surfaces,
                    "improvement": improvement,
                    "readback": asphere_result.get("asphere_readback", []),
                }
                # Re-analyze after asphere to update metrics
                from opticcopilot.core.optimization_loop import OptimizationLoop
                temp_loop = OptimizationLoop(max_iterations=1)
                updated_metrics = temp_loop._analyze_system(conn)
                loop._current_metrics = updated_metrics
                result.reasoning_trace.append(
                    f"Post-asphere analysis: average MTF {updated_metrics.get('average_mtf', 0):.4f}; "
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
        self,
        req: DesignRequirements,
        result: ChiefDesignResult,
        loop: DesignLoop,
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

