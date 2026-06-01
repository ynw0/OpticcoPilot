"""Chief Optical Designer — the master AI orchestrator for autonomous lens design.

Integrates all subsystems: Memory, Reasoning, Design Loop, Merit Intelligence,
and existing agents into a single pipeline that mimics how a Chief Optical
Designer thinks and works.
"""

from __future__ import annotations

import json
import math
import os
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

from opticcopilot.agents.base import AgentResult, TaskContext
from opticcopilot.agents.explainer import explain_decision
from opticcopilot.agents.lens_architect import LensArchitectAgent
from opticcopilot.config import get_settings
from opticcopilot.core.design_loop import DesignLoop, LoopState
from opticcopilot.core.decisions import (
    DecisionOption,
    DecisionPoint,
    InteractionMode,
    normalize_interaction_mode,
    should_pause_decision,
)
from opticcopilot.core.llm import get_llm_client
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
    ) -> ChiefDesignResult:
        """Execute the complete autonomous design pipeline.

        Args:
            requirements_text: Natural language design requirements.
                Example: "Design a 50mm F4 Cooke Triplet for 35mm sensor"

        Returns:
            ChiefDesignResult with full design, reasoning, and metrics.
        """
        result = ChiefDesignResult()
        active_mode = normalize_interaction_mode(interaction_mode or self.interaction_mode)
        active_timeout = (
            int(decision_timeout_seconds)
            if decision_timeout_seconds is not None
            else self.decision_timeout_seconds
        )
        confirmed_decisions = _parse_confirmed_decisions(requirements_text)

        # Stage 1: Parse requirements
        req = parse_requirements_ai_first(requirements_text)
        result.requirements = req
        result.reasoning_trace.append(f"Parsed requirements: EFL={req.efl}mm, F/{req.f_number}")
        if req.assumptions:
            result.reasoning_trace.extend(f"Assumption: {item}" for item in req.assumptions)
        unsupported_capability = _unsupported_requested_capability(req)
        if unsupported_capability:
            result.clarification_required = True
            result.clarification_question = unsupported_capability["message"]
            result.clarification_options = unsupported_capability["options"]
            result.reasoning_trace.append(
                f"DESIGN HALTED: {unsupported_capability['message']}"
            )
            result.loop_summary = {
                "state": "unsupported_capability",
                "capability": unsupported_capability["capability"],
                "subtype": req.capability_subtype,
                "terminal": True,
            }
            return result
        if req.fallback_warnings:
            result.clarification_required = True
            result.clarification_question = (
                "AI requirement extraction degraded to a rule-based parser. "
                "Please confirm the parsed values or provide corrected values before Zemax design starts."
            )
            result.clarification_options = [
                {
                    "label": "Confirm parsed values",
                    "value": req.model_dump(),
                    "rationale": "Continue only after explicit user confirmation of fallback-parsed parameters.",
                }
            ]
            result.reasoning_trace.extend(req.fallback_warnings)
            result.reasoning_trace.append(
                "DESIGN PAUSED: fallback parsing requires user confirmation."
            )
            result.loop_summary = {
                "state": "needs_clarification",
                "missing": [],
                "fallback_warnings": req.fallback_warnings,
                "terminal": False,
            }
            return result

        missing = _missing_required_design_inputs(req)
        if missing:
            clarification = _build_clarification_request(req, missing)
            result.clarification_required = True
            result.clarification_question = clarification["question"]
            result.clarification_options = clarification["options"]
            result.reasoning_trace.append(
                "DESIGN PAUSED: missing required inputs; waiting for user confirmation."
            )
            result.loop_summary = {
                "state": "needs_clarification",
                "missing": missing,
                "terminal": False,
            }
            return result

        # Stage 2: Search memory for similar designs
        req_dict = {k: v for k, v in req.model_dump().items() if v is not None}
        db = self.memory._db
        similar = find_similar(db, req_dict, top_k=3)
        result.similar_designs = [
            {"id": r.id, "efl": r.requirements.get("efl"), "status": r.status}
            for r, _ in similar
            if r.id
        ]
        if result.similar_designs:
            result.reasoning_trace.append(
                f"Found {len(result.similar_designs)} similar past designs for reference"
            )

        # Stage 3 & 4: Reason about lens form and glass selection.
        # If the user explicitly named the lens form, treat that as confirmed
        # design intent and do not ask the LLM to re-infer the same choice.
        architect_used_fallback = False
        architect_fallback_warning = ""
        explicit_form = _explicit_lens_form(req)
        if explicit_form:
            form_result = {
                "form": explicit_form,
                "rationale": f"The requirement explicitly requested {explicit_form}.",
                "confidence": 0.98,
            }
            glass_result = [
                {
                    "source": "starting_point",
                    "reason": (
                        "Use the real glass prescription from the selected ZOS-API "
                        "starting-point file unless a later real catalog optimization "
                        "changes it."
                    ),
                }
            ]
            result.reasoning_trace.append(
                f"Requirement specified lens form: {explicit_form}; no lens-form fallback used."
            )
        else:
            try:
                architect_result = self.lens_architect.execute_with_llm(
                    TaskContext(
                        goal="recommend lens form",
                        use_llm=True,
                        context=req_dict,
                        tool_registry=self.tool_registry,
                    ),
                    llm_client=get_llm_client(),
                )
                if architect_result.warnings or architect_result.execution_mode != "llm":
                    architect_used_fallback = True
                    architect_fallback_warning = (
                        architect_result.warnings[0]
                        if architect_result.warnings
                        else f"ERROR: LensArchitect degraded to {architect_result.execution_mode}."
                    )
                parsed = json.loads(architect_result.final_response)
                form = _normalize_lens_form(parsed.get("recommended_form", ""))
                if not form:
                    raise ValueError("No recommended_form in LLM response")
                form_result = {
                    "form": form,
                    "rationale": parsed.get("reasoning", ""),
                    "confidence": 0.9,
                }
                raw_glasses = parsed.get("glasses", [])
                if raw_glasses:
                    glass_result = []
                    for g in raw_glasses:
                        if isinstance(g, dict):
                            glass_result.append(g)
                        elif isinstance(g, str):
                            glass_result.append(
                                {"glass": g, "reason": "Recommended by LLM lens architect"}
                            )
                else:
                    glass_result = self.lens_architect._reason_glass(req_dict, form)
                result.reasoning_trace.append(
                    f"LLM lens architect recommended form: {form}"
                )
            except Exception as exc:
                architect_used_fallback = True
                architect_fallback_warning = (
                    f"ERROR: Lens architect AI failed; rule-based lens form/glass fallback is unconfirmed. Detail: {exc}"
                )
                form_result = self.lens_architect._reason_lens_form(req_dict)
                glass_result = self.lens_architect._reason_glass(
                    req_dict, form_result["form"]
                )
                result.reasoning_trace.append(
                    f"LLM unavailable ({exc}); using unconfirmed rule-based lens form and glass selection"
                )

        if architect_used_fallback:
            result.clarification_required = True
            result.clarification_question = (
                "Lens architecture AI degraded to a rule-based recommendation. "
                "Please confirm the proposed form/glasses before Zemax design starts."
            )
            result.clarification_options = [
                {
                    "label": "Confirm proposed architecture",
                    "value": {
                        "form": form_result.get("form", ""),
                        "glasses": glass_result,
                    },
                    "rationale": "Continue with the visible fallback only after user confirmation.",
                }
            ]
            result.reasoning_trace.append(architect_fallback_warning)
            result.reasoning_trace.append(
                "DESIGN PAUSED: lens architecture fallback requires user confirmation."
            )
            result.loop_summary = {
                "state": "needs_clarification",
                "missing": [],
                "fallback_warnings": [architect_fallback_warning],
                "terminal": False,
            }
            return result

        _enforce_requirement_lens_form(req, form_result, result)
        confirmed_lens_form = confirmed_decisions.get("lens_form")
        if confirmed_lens_form:
            form_result["form"] = _normalize_lens_form(str(confirmed_lens_form))
            form_result["rationale"] = (
                f"User confirmed lens form {form_result['form']}."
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
                        "User confirmed lens form in the request.",
                    ),
                )
            )
        elif not explicit_form:
            lens_form_decision = _build_lens_form_decision(
                req,
                form_result,
                timeout_seconds=active_timeout,
            )
            if should_pause_decision("lens_form", active_mode):
                _pause_for_decision(
                    result,
                    lens_form_decision,
                    state="needs_lens_form_confirmation",
                )
                return result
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
                "Decision lens_form: auto mode adopted "
                f"{form_result['form']} because {form_result.get('rationale', '')}"
            )

        form_explanation = explain_decision("lens_form", req_dict, form_result)
        result.reasoning_trace.append(form_explanation)

        glass_decision = _build_glass_decision(
            glass_result,
            timeout_seconds=active_timeout,
        )
        confirmed_glass_policy = confirmed_decisions.get("glass_policy")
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
                        "User confirmed glass policy in the request.",
                    ),
                )
            )
        elif should_pause_decision("glass", active_mode):
            _pause_for_decision(
                result,
                glass_decision,
                state="needs_glass_confirmation",
            )
            return result
        else:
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

        glass_explanation = explain_decision(
            "glass_choice",
            {"lens_form": form_result["form"]},
            {"glasses": glass_result},
        )
        result.reasoning_trace.append(glass_explanation)

        # Stage 5: Build design structure
        result.design = {
            "name": req.raw_text[:60] or "Untitled Design",
            "lens_form": form_result["form"],
            "glasses": [g.get("glass", "") for g in glass_result],
            "efl": req.efl,
            "f_number": req.f_number,
            "fov": req.fov,
            "surfaces": _estimate_surface_count(form_result["form"]),
        }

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
                        "LLM lens form did not have a real Zemax starting point; "
                        f"using parsed user lens_type '{req.lens_type}' for starting-point selection."
                    )
                    starting_point = alternate_starting_point
                    starting_candidates = alternate_candidates
                    result.design["lens_form"] = req.lens_type
        except Exception as exc:
            result.clarification_required = True
            result.clarification_question = (
                f"The requested Zemax starting point could not be used: {exc}. "
                "Please provide a valid .zmx/.zos starting_point_path."
            )
            result.clarification_options = []
            result.reasoning_trace.append(
                "DESIGN PAUSED: invalid or unavailable real Zemax starting point."
            )
            result.loop_summary = {
                "state": "needs_clarification",
                "missing": ["starting_point_path"],
                "terminal": False,
            }
            return result

        if starting_point is None:
            result.clarification_required = True
            result.clarification_question = (
                "No suitable real Zemax starting .zmx/.zos file was found for "
                f"the selected form '{form_result['form']}'. Please provide "
                "starting_point_path to a real Zemax file before design starts."
            )
            result.clarification_options = [
                candidate.to_dict() for candidate in starting_candidates[:3]
            ]
            result.reasoning_trace.append(
                "DESIGN PAUSED: no hardcoded prescription was substituted for a missing starting point."
            )
            result.loop_summary = {
                "state": "needs_clarification",
                "missing": ["starting_point_path"],
                "terminal": False,
            }
            return result

        candidate_options = [
            _starting_point_option(candidate, recommended=(index == 0))
            for index, candidate in enumerate(starting_candidates[:8])
            if candidate.path.suffix.lower() in {".zmx", ".zos"}
        ]
        result.design["starting_point_candidates"] = [
            option["value"] for option in candidate_options
        ]
        if not req.starting_point_path:
            question = (
                "Please choose the real Zemax starting point before optimization starts. "
                "The recommended option is based on form compatibility and numeric "
                "closeness, but OpticCopilot will not load or optimize any candidate "
                "until you confirm one or provide a custom starting_point_path."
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
                custom_hint="Paste a real .zmx or .zos starting_point_path.",
                timeout_seconds=active_timeout,
            )
            clarification_payload = decision.to_clarification_payload()
            result.decision_points = [clarification_payload["decision_point"]]
            result.design["decision_point"] = clarification_payload["decision_point"]
            if should_pause_decision("starting_point", active_mode):
                result.clarification_required = True
                result.clarification_question = clarification_payload["clarification_question"]
                result.clarification_options = clarification_payload["clarification_options"]
                result.reasoning_trace.append(
                    "DESIGN PAUSED: real starting point candidates found; waiting for user confirmation."
                )
                result.loop_summary = {
                    "state": "needs_starting_point_confirmation",
                    "missing": ["starting_point_path"],
                    "interaction_mode": active_mode,
                    "terminal": False,
                }
                return result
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
                "Decision starting_point: auto mode adopted the recommended real "
                f"Zemax starting point {decision.recommended_option.value.get('path')} "
                f"because {decision.recommended_option.rationale}"
            )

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
                    question="Choose the real Zemax starting point before optimization starts.",
                    chosen_value={"path": str(starting_point.path)},
                    source=_confirmed_source(confirmed_decisions),
                    rationale=_confirmed_rationale(
                        confirmed_decisions,
                        "User confirmed a real starting_point_path in the request.",
                    ),
                )
            )
        result.reasoning_trace.append(
            f"Initial real Zemax starting point candidate: {starting_point.path} ({starting_point.rationale})"
        )

        # Stage 6: Build merit function config
        result.merit_function_config = _build_initial_merit(req, form_result["form"])
        optimization_decision = _build_optimization_strategy_decision(
            result.merit_function_config,
            timeout_seconds=active_timeout,
        )
        confirmed_strategy = confirmed_decisions.get("optimization_strategy")
        if confirmed_strategy:
            result.merit_function_config.setdefault("strategy", {})["name"] = str(
                confirmed_strategy
            )
            result.decision_history.append(
                _decision_history_entry(
                    decision_id="optimization_strategy",
                    stage="optimization_strategy",
                    question=optimization_decision.question,
                    chosen_value={"strategy": confirmed_strategy},
                    source=_confirmed_source(confirmed_decisions),
                    rationale=_confirmed_rationale(
                        confirmed_decisions,
                        "User confirmed optimization strategy in the request.",
                    ),
                )
            )
        elif should_pause_decision("optimization_strategy", active_mode):
            _pause_for_decision(
                result,
                optimization_decision,
                state="needs_optimization_strategy_confirmation",
            )
            return result
        else:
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

        # Stage 7: Set up design loop
        targets = {}
        if req.mtf_target:
            targets["mtf"] = req.mtf_target
        if req.distortion_limit:
            targets["distortion"] = req.distortion_limit
        if req.cra_max:
            targets["cra"] = req.cra_max

        loop = DesignLoop(max_iterations=self.max_iterations, targets=targets)
        loop.start()

        # Stage 8: Run real Zemax design loop
        try:
            self._zemax_design_loop(req, result, loop, targets)
        except Exception as exc:
            result.reasoning_trace.append(
                f"Real Zemax design loop failed: {exc}"
            )
            result.reasoning_trace.append(
                "DESIGN HALTED: no rule-based or fake optical result was substituted."
            )
            loop.state = LoopState.FAILED
            loop.record_iteration({
                "action": "halt",
                "reason": f"Real Zemax design loop failed: {exc}",
            })

        result.loop_summary = loop.summary()
        result.loop_summary["history"] = loop.history
        result.performance_metrics = getattr(loop, "_current_metrics", {})
        result.success = loop.is_complete()

        # Stage 9: Save to memory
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
            f"Design saved to memory (ID: {result.memory_id[:8]}...)"
        )

        return result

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

    def _zemax_design_loop(
        self,
        req: DesignRequirements,
        result: ChiefDesignResult,
        loop: DesignLoop,
        targets: dict[str, float],
    ) -> None:
        """Execute real Zemax design via ZOS-API.

        Loads a real Zemax starting point or creates a real ZOS-API system,
        builds a merit function, then runs optimization and analysis. Failures
        halt the design; no simulated optical result is substituted.
        """
        from opticcopilot.zemax.connection import ZemaxConnection
        from opticcopilot.zemax.system import (
            set_material_catalog,
            set_wavelength_preset,
        )
        from opticcopilot.zemax.surfaces import (
            configure_optimization_variables,
        )
        from opticcopilot.zemax.aperture import apply_aperture_from_requirements
        from opticcopilot.zemax.fields import set_fields
        from opticcopilot.zemax.merit import build_merit_function
        from opticcopilot.zemax.wavelengths import set_wavelengths

        conn = ZemaxConnection()
        conn.connect(mode="standalone")

        lens_form = _normalize_lens_form(str(result.design.get("lens_form", "")))
        candidate_paths = [
            str(candidate.get("path"))
            for candidate in result.design.get("starting_point_candidates", [])
            if isinstance(candidate, dict) and candidate.get("path")
        ]
        if result.design.get("starting_point_path"):
            candidate_paths.insert(0, str(result.design["starting_point_path"]))
        candidate_paths = list(dict.fromkeys(candidate_paths))
        if not candidate_paths:
            raise RuntimeError(
                "No real Zemax starting point selected; hardcoded prescriptions are disabled."
            )

        chosen = _choose_viable_starting_point(
            conn,
            req,
            result,
            candidate_paths=candidate_paths,
        )
        starting_point_path = chosen["path"]
        conn.open_system(str(starting_point_path))
        result.reasoning_trace.append(
            f"Loaded real Zemax starting point: {starting_point_path}"
        )
        result.design["surfaces"] = int(conn.primary_system.LDE.NumberOfSurfaces)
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
        feasibility = _validate_pre_merit_feasibility(conn)
        result.reasoning_trace.append(
            f"Pre-merit real ray feasibility gate passed: {feasibility}"
        )

        # Build Merit Function from intelligent config
        build_merit_function(conn, result.merit_function_config)

        variables = configure_optimization_variables(
            conn,
            lens_form=lens_form,
            allow_air_gap_thickness=True,
        )
        result.reasoning_trace.append(
            f"Set protected optimization variables: {variables}"
        )

        # Run the real Zemax optimization loop. If it cannot improve the real
        # merit function, stop honestly instead of switching to a weaker path.
        try:
            from opticcopilot.core.optimization_loop import OptimizationLoop

            opt_loop = OptimizationLoop(max_iterations=self.max_iterations)
            opt_specs = {
                key: value
                for key, value in {
                    "mtf_target": targets.get("mtf"),
                    "distortion_limit": targets.get("distortion"),
                    "cra_max": targets.get("cra"),
                }.items()
                if value is not None
            }
            opt_result = opt_loop.run(
                system=conn,
                specs=opt_specs,
                merit_config=result.merit_function_config,
                max_iterations=self.max_iterations,
                lens_form=lens_form,
                optimization_strategy=result.merit_function_config.get("strategy", {}),
            )
            if opt_result.get("success"):
                result.reasoning_trace.append(
                    f"OptimizationLoop completed {opt_result['best_iteration']} iterations"
                )
                if opt_result.get("best_snapshot_path"):
                    result.reasoning_trace.append(
                        f"Best version saved to {opt_result['best_snapshot_path']}"
                    )
                optimization_history = opt_result.get("history", [])
                loop.history = optimization_history
                loop._current_metrics = deepcopy(opt_result.get("best_metrics", {}))
                if isinstance(loop._current_metrics, dict):
                    loop._current_metrics["optimization_history"] = deepcopy(optimization_history)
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
                loop.state = LoopState.COMPLETE
            else:
                error_msg = opt_result.get("error") or "OptimizationLoop did not improve"
                result.reasoning_trace.append(f"OptimizationLoop: {error_msg}")
                loop.history = opt_result.get("history", [])
                loop._current_metrics = opt_result.get("best_metrics", {})
                raise RuntimeError(error_msg)
        except Exception as exc:
            result.reasoning_trace.append(
                f"OptimizationLoop stopped: {exc}"
            )
            raise

        # Save the design and generate a report from the real analysis data.
        from pathlib import Path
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
            raise RuntimeError("Report generation returned empty output")
        result.design["report_path"] = report_path
        conn.disconnect()

        result.reasoning_trace.append(
            f"Design saved to {save_path} ({loop.iteration} optimization cycles)"
        )
        result.reasoning_trace.append(f"Report saved to {report_path}")

_SURFACE_COUNT_MAP = {
    "cemented_doublet": 3,
    "doublet": 3,
    "cooke_triplet": 6,
    "double_gauss": 10,
    "telephoto": 8,
    "inverted_telephoto": 12,
    "wide_angle": 12,
    "petzval": 8,
    "cassegrain": 10,
    "newtonian": 6,
    "ritchey_chretien": 10,
    "catadioptric": 12,
    "three_mirror": 12,
    "reflective": 10,
}


def _enforce_requirement_lens_form(
    req: DesignRequirements,
    form_result: dict[str, Any],
    result: ChiefDesignResult,
) -> None:
    """Let explicit user class constraints override incompatible LLM form labels."""
    requested = _normalize_lens_form(req.lens_type or "")
    selected = _normalize_lens_form(str(form_result.get("form", "")))
    if requested == "wide_angle" and req.fov and req.fov > 60:
        if selected not in {"wide_angle", "inverted_telephoto"}:
            form_result["form"] = "wide_angle"
            form_result["rationale"] = (
                f"Overrode incompatible LLM form '{selected}' because the user "
                f"specified a {req.fov} degree wide-angle lens. A real wide-angle "
                "starting point is required."
            )
            result.reasoning_trace.append(
                "LLM lens form was incompatible with explicit wide-angle/FOV constraint; "
                "using wide_angle for real starting-point selection."
            )
    elif requested in {"microscope", "relay"} and selected != requested:
        form_result["form"] = requested
        form_result["rationale"] = (
            f"Overrode incompatible LLM form '{selected}' because the user specified "
            f"a finite-conjugate {requested} system."
        )
        result.reasoning_trace.append(
            f"LLM lens form was incompatible with explicit {requested} constraint; "
            f"using {requested} for aperture and starting-point selection."
        )


def _explicit_lens_form(req: DesignRequirements) -> str:
    """Return a normalized lens form when the user explicitly named one."""
    requested = _normalize_lens_form(req.lens_type or "")
    if requested in {
        "cemented_doublet",
        "cooke_triplet",
        "double_gauss",
        "wide_angle",
        "microscope",
        "relay",
        "telephoto",
        "inverted_telephoto",
        "cassegrain",
        "newtonian",
        "ritchey_chretien",
        "catadioptric",
        "three_mirror",
        "reflective",
    }:
        return requested
    return ""


def _normalize_lens_form(form: str) -> str:
    normalized = form.strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "cooke": "cooke_triplet",
        "triplet": "cooke_triplet",
        "cooke_triplet": "cooke_triplet",
        "cemented_doublet": "cemented_doublet",
        "achromatic_doublet": "cemented_doublet",
        "doublet": "cemented_doublet",
        "double_gauss": "double_gauss",
        "double-gauss": "double_gauss",
        "wide_angle": "wide_angle",
        "wide-angle": "wide_angle",
        "singlet": "singlet",
        "microscope": "microscope",
        "relay": "relay",
        "rc": "ritchey_chretien",
        "ritchey": "ritchey_chretien",
        "ritchey_chretien": "ritchey_chretien",
        "cassegrain": "cassegrain",
        "newtonian": "newtonian",
        "catadioptric": "catadioptric",
        "schmidt": "catadioptric",
        "maksutov": "catadioptric",
        "three_mirror": "three_mirror",
        "reflective": "reflective",
    }
    return aliases.get(normalized, normalized)


def _safe_output_stem(text: str, limit: int = 48) -> str:
    """Create a filesystem-safe output stem from a free-form request."""
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", text.strip())
    stem = stem.strip("._-")
    if not stem:
        stem = "opticcopilot_design"
    return stem[:limit].strip("._-") or "opticcopilot_design"


def _estimate_surface_count(form: str) -> int:
    return _SURFACE_COUNT_MAP.get(_normalize_lens_form(form), 8)


def _extract_lens_materials(system: Any) -> list[str]:
    """Read real glass names from the active Zemax LDE."""
    materials: list[str] = []
    lde = system.LDE
    for index in range(1, int(lde.NumberOfSurfaces) - 1):
        material = str(getattr(lde.GetSurfaceAt(index), "Material", "") or "").strip()
        if material and material not in materials:
            materials.append(material)
    return materials


def _choose_viable_starting_point(
    conn: Any,
    req: DesignRequirements,
    result: ChiefDesignResult,
    candidate_paths: list[str],
) -> dict[str, Any]:
    """Use real ZOS-API probes to choose a starting point that can be optimized."""
    from opticcopilot.zemax.aperture import apply_aperture_from_requirements
    from opticcopilot.zemax.analysis import get_system_metrics
    from opticcopilot.zemax.fields import set_fields
    from opticcopilot.zemax.merit import build_merit_function, get_merit_function_value
    from opticcopilot.zemax.system import set_material_catalog, set_wavelength_preset
    from opticcopilot.zemax.wavelengths import set_wavelengths

    viable: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for path in candidate_paths[:24]:
        try:
            conn.open_system(str(path))
            _prepare_starting_point_system(
                conn,
                req,
                set_material_catalog=set_material_catalog,
                set_wavelengths=set_wavelengths,
                set_wavelength_preset=set_wavelength_preset,
                set_aperture_for_requirements=apply_aperture_from_requirements,
                set_fields=set_fields,
                lens_form=result.design.get("lens_form", req.lens_type),
                result=None,
            )
            usage_audit = _starting_point_usage_audit(path, conn)
            feasibility = _validate_pre_merit_feasibility(conn)
            build_merit_function(
                conn,
                result.merit_function_config,
                write_diagnostics=False,
            )
            merit = float(get_merit_function_value(conn))
            if not math.isfinite(merit) or abs(merit) >= 9e8:
                raise RuntimeError(f"Optimization Wizard produced invalid merit {merit!r}")
            metrics = get_system_metrics(conn)
            efl_error = _relative_error(metrics.get("efl"), req.efl)
            f_number_error = _relative_error(metrics.get("f_number"), req.f_number)
            viable.append({
                "path": str(path),
                "pre_merit": merit,
                "average_spot_radius": feasibility["average_spot_radius"],
                "max_spot_radius": feasibility["max_spot_radius"],
                "efl": metrics.get("efl"),
                "f_number": metrics.get("f_number"),
                "efl_relative_error": efl_error,
                "f_number_relative_error": f_number_error,
                "constraint_relative_error": efl_error + f_number_error,
                "constraint_sort_error": _constraint_sort_error(efl_error + f_number_error),
                "usage_penalty": usage_audit["penalty"],
                "usage_audit": usage_audit,
                "screening_state": "target_normalized",
                "screening_note": (
                    "Spot, merit, EFL and F/# were measured after applying requested "
                    "wavelengths, EFL scaling, aperture/F#, fields and QuickFocus."
                ),
                "fields_active": _read_active_fields(conn),
                "wavelengths_active": _read_active_wavelengths(conn),
            })
        except Exception as exc:
            rejected.append({"path": str(path), "reason": str(exc)})

    result.design["starting_point_screening"] = {
        "viable": viable,
        "rejected": rejected,
    }
    if not viable:
        raise RuntimeError(
            "No viable real Zemax starting point passed ray tracing and native "
            f"Optimization Wizard merit validation. Rejections: {rejected[:8]}"
        )

    chosen = min(
        viable,
        key=_starting_point_rank_key,
    )
    result.design["starting_point_path"] = chosen["path"]
    candidate_meta = _candidate_metadata_for_path(result, chosen["path"])
    if candidate_meta:
        result.design["starting_point_source"] = candidate_meta.get("source")
        result.design["starting_point_name"] = candidate_meta.get("name")
    result.design["starting_point_probe"] = chosen
    result.reasoning_trace.append(
        "Selected viable Zemax starting point after real ZOS-API screening: "
        f"{chosen['path']} (avg spot {chosen['average_spot_radius']:.6g}, "
        f"max spot {chosen['max_spot_radius']:.6g}, "
        f"wizard merit {chosen['pre_merit']:.6g}, "
        f"usage penalty {chosen['usage_penalty']:.6g}, "
        f"EFL {chosen.get('efl')}, F/# {chosen.get('f_number')}; "
        f"rejected {len(rejected)})"
    )
    return chosen


def _relative_error(actual: Any, target: Any) -> float:
    try:
        actual_number = float(actual)
        target_number = float(target)
    except (TypeError, ValueError):
        return 0.0
    if target_number == 0.0:
        return 0.0
    if not math.isfinite(actual_number) or not math.isfinite(target_number):
        return float("inf")
    return abs(actual_number - target_number) / abs(target_number)


def _constraint_sort_error(relative_error: float) -> float:
    """Treat target errors that real optimization can correct as equivalent."""
    if not math.isfinite(relative_error):
        return float("inf")
    if relative_error <= 0.30:
        return 0.0
    return relative_error


def _starting_point_rank_key(item: dict[str, Any]) -> tuple[float, float, float, float, float, str]:
    return (
        float(item["constraint_sort_error"]),
        float(item["usage_penalty"]),
        float(item["max_spot_radius"]),
        float(item["average_spot_radius"]),
        float(item["pre_merit"]),
        str(item["path"]),
    )


def _starting_point_usage_penalty(path: Any) -> float:
    return _filename_usage_penalty(path)[0]


def _starting_point_usage_audit(path: Any, conn: Any) -> dict[str, Any]:
    """Score whether a real file looks like a clean design seed or a demo/test variant."""
    penalty, reasons = _filename_usage_penalty(path)
    title_penalty, title_reasons, title = _system_title_usage_penalty(conn)
    mfe_penalty, mfe_audit = _mfe_usage_penalty(conn)
    variable_count = _count_existing_solve_variables(conn)
    variable_penalty = 0.0
    if variable_count >= 20:
        variable_penalty = 25.0
        reasons.append(f"unusually many pre-existing variables: {variable_count}")

    total = penalty + title_penalty + mfe_penalty + variable_penalty
    return {
        "penalty": total,
        "reasons": reasons + title_reasons + mfe_audit["reasons"],
        "file_name": str(path),
        "title": title,
        "existing_variable_count": variable_count,
        "mfe": mfe_audit,
    }


def _filename_usage_penalty(path: Any) -> tuple[float, list[str]]:
    stem = re.sub(r"[^a-z0-9]+", " ", Path(str(path)).stem.lower())
    reasons: list[str] = []
    penalty = 0.0
    patterns = {
        "tol": 100.0,
        "tolerance": 100.0,
        "tolerancing": 100.0,
        "demo": 40.0,
        "test": 40.0,
        "sample": 25.0,
    }
    tokens = set(stem.split())
    for token, value in patterns.items():
        if token in tokens:
            penalty += value
            reasons.append(f"file name contains {token!r}")
    if re.search(r"\bsc\s+tol\b|\btol\s+", stem):
        penalty += 100.0
        reasons.append("file name looks like a tolerance example")
    return penalty, reasons


def _system_title_usage_penalty(conn: Any) -> tuple[float, list[str], str]:
    title = ""
    try:
        sys = conn.primary_system if hasattr(conn, "primary_system") else conn
        data = sys.SystemData
        candidates = [
            getattr(data, "Title", ""),
            getattr(data, "Comment", ""),
            getattr(data, "Notes", ""),
        ]
        title = " ".join(str(item) for item in candidates if item)
    except Exception:
        return 0.0, [], ""
    lowered = title.lower()
    reasons: list[str] = []
    penalty = 0.0
    for token, value in {
        "tolerance": 75.0,
        "tolerancing": 75.0,
        "demo": 30.0,
        "test": 30.0,
        "sample": 15.0,
    }.items():
        if token in lowered:
            penalty += value
            reasons.append(f"system title/comment contains {token!r}")
    return penalty, reasons, title


def _mfe_usage_penalty(conn: Any) -> tuple[float, dict[str, Any]]:
    try:
        sys = conn.primary_system if hasattr(conn, "primary_system") else conn
        from opticcopilot.zemax.merit import dump_mfe_operands

        rows = dump_mfe_operands(sys.MFE)
    except Exception as exc:
        return 0.0, {
            "operand_count": 0,
            "tolerance_like_operand_count": 0,
            "boundary_operand_count": 0,
            "compensator_like_operand_count": 0,
            "reasons": [f"MFE audit unavailable: {exc}"],
        }

    tolerance_like = 0
    boundary_like = 0
    compensator_like = 0
    for row in rows:
        operand_type = str(row.get("type", "")).upper()
        if any(token in operand_type for token in ("TOL", "TTHI", "TRAD", "TSDI")):
            tolerance_like += 1
        if operand_type in {"MNCG", "MXCG", "MNCA", "MXCA", "MNEA", "MXEA", "MNEG", "MXEG"}:
            boundary_like += 1
        if any(token in operand_type for token in ("COMP", "CPAR", "CMCO")):
            compensator_like += 1

    reasons: list[str] = []
    penalty = 0.0
    if tolerance_like:
        penalty += min(100.0, 10.0 * tolerance_like)
        reasons.append(f"MFE contains tolerance-like operands: {tolerance_like}")
    if compensator_like:
        penalty += min(60.0, 10.0 * compensator_like)
        reasons.append(f"MFE contains compensator-like operands: {compensator_like}")
    if boundary_like > 20:
        penalty += 20.0
        reasons.append(f"MFE contains many boundary operands: {boundary_like}")

    return penalty, {
        "operand_count": len(rows),
        "tolerance_like_operand_count": tolerance_like,
        "boundary_operand_count": boundary_like,
        "compensator_like_operand_count": compensator_like,
        "reasons": reasons,
    }


def _count_existing_solve_variables(conn: Any) -> int:
    try:
        sys = conn.primary_system if hasattr(conn, "primary_system") else conn
        lde = sys.LDE
        count = 0
        cell_names = ("RadiusCell", "ThicknessCell", "ConicCell", "SemiDiameterCell")
        for surface_index in range(1, int(lde.NumberOfSurfaces) - 1):
            surface = lde.GetSurfaceAt(surface_index)
            for cell_name in cell_names:
                cell = getattr(surface, cell_name, None)
                if cell is None:
                    continue
                if bool(getattr(cell, "IsVariable", False) or getattr(cell, "IsSolveVariable", False)):
                    count += 1
        return count
    except Exception:
        return 0


def _candidate_metadata_for_path(
    result: ChiefDesignResult,
    path: str,
) -> dict[str, Any] | None:
    needle = str(path).lower()
    for candidate in result.design.get("starting_point_candidates", []):
        if not isinstance(candidate, dict):
            continue
        if str(candidate.get("path", "")).lower() == needle:
            return candidate
    return None


def _prepare_starting_point_system(
    conn: Any,
    req: DesignRequirements,
    *,
    set_material_catalog: Any,
    set_wavelengths: Any,
    set_wavelength_preset: Any,
    set_aperture_for_requirements: Any,
    set_fields: Any,
    lens_form: str | None,
    result: ChiefDesignResult | None,
) -> None:
    set_material_catalog(conn, "SCHOTT")
    if req.wavelengths:
        set_wavelengths(conn, req.wavelengths)
        if result is not None:
            result.design["merit_wavelengths_requested"] = list(req.wavelengths)
            result.design["merit_wavelengths_active"] = _read_active_wavelengths(conn)
            result.reasoning_trace.append(
                f"Set explicit design wavelengths: {req.wavelengths}"
            )
    else:
        set_wavelength_preset(conn, "d_0p587")

    scale_report = _scale_system_to_target_efl(conn, req.efl)
    if result is not None and scale_report.get("scaled"):
        result.reasoning_trace.append(
            "Scaled real starting prescription to requested EFL: "
            f"{scale_report['initial_efl']:.6g} -> {scale_report['target_efl']:.6g} mm "
            f"(scale {scale_report['scale']:.6g}, surfaces {scale_report['surfaces_scaled']})"
        )

    aperture_spec = set_aperture_for_requirements(
        conn,
        req,
        lens_form=lens_form or req.lens_type,
    )
    if result is not None:
        result.reasoning_trace.append(
            "Set aperture through conjugate-aware ZOS-API selection: "
            f"{aperture_spec['type']} = {aperture_spec['value']:.6g} "
            f"({aperture_spec['reason']})"
        )

    field_angles = req.field_points or [0.0, 0.7 * (req.fov or 30) / 2, (req.fov or 30) / 2]
    set_fields(conn, "Angle", [(0.0, float(y), 1.0) for y in field_angles])
    if result is not None:
        result.design["merit_field_points_requested"] = list(field_angles)
        result.design["merit_field_points_active"] = _read_active_fields(conn)
        result.reasoning_trace.append(f"Set field angles: {field_angles}")

    quick_focus = conn.primary_system.Tools.OpenQuickFocus()
    quick_focus.UseCentroid = True
    quick_focus.RunAndWaitForCompletion()
    quick_focus.Close()
    if result is not None:
        result.reasoning_trace.append("Applied QuickFocus to locate image plane")


def _read_active_wavelengths(conn: Any) -> list[dict[str, float]]:
    sys = conn.primary_system if hasattr(conn, "primary_system") else conn
    wl_data = sys.SystemData.Wavelengths
    values: list[dict[str, float]] = []
    for index in range(1, int(wl_data.NumberOfWavelengths) + 1):
        wl = wl_data.GetWavelength(index)
        values.append({
            "index": index,
            "wavelength": float(wl.Wavelength),
            "weight": float(wl.Weight),
        })
    return values


def _read_active_fields(conn: Any) -> list[dict[str, float]]:
    sys = conn.primary_system if hasattr(conn, "primary_system") else conn
    field_data = sys.SystemData.Fields
    values: list[dict[str, float]] = []
    for index in range(1, int(field_data.NumberOfFields) + 1):
        field = field_data.GetField(index)
        values.append({
            "index": index,
            "x": float(field.X),
            "y": float(field.Y),
            "weight": float(field.Weight),
        })
    return values


def _scale_system_to_target_efl(conn: Any, target_efl: float | None) -> dict[str, Any]:
    """Scale a real sequential prescription so its starting EFL matches target."""
    if target_efl is None:
        return {"scaled": False, "reason": "no target EFL"}
    try:
        target = float(target_efl)
    except (TypeError, ValueError):
        return {"scaled": False, "reason": "target EFL is not numeric"}
    if not math.isfinite(target) or target <= 0:
        return {"scaled": False, "reason": "target EFL is not positive finite"}

    from opticcopilot.zemax.parsers import parse_efl

    current = parse_efl(conn)
    if current is None:
        return {"scaled": False, "reason": "current EFL unavailable"}
    current = float(current)
    if not math.isfinite(current) or abs(current) <= 1e-9:
        return {"scaled": False, "reason": f"current EFL invalid: {current!r}"}

    scale = target / current
    if abs(scale - 1.0) < 1e-3:
        return {
            "scaled": False,
            "reason": "already close to target EFL",
            "initial_efl": current,
            "target_efl": target,
            "scale": scale,
        }
    if scale <= 0 or not math.isfinite(scale) or scale < 0.05 or scale > 20.0:
        return {
            "scaled": False,
            "reason": f"unsafe EFL scale factor: {scale!r}",
            "initial_efl": current,
            "target_efl": target,
        }

    sys = conn.primary_system if hasattr(conn, "primary_system") else conn
    lde = sys.LDE
    surface_count = int(lde.NumberOfSurfaces)
    scaled_surfaces = 0
    for index in range(1, surface_count - 1):
        surf = lde.GetSurfaceAt(index)
        changed = False
        for attr in ("Radius", "Thickness", "SemiDiameter"):
            try:
                value = float(getattr(surf, attr))
            except Exception:
                continue
            if not math.isfinite(value) or abs(value) <= 1e-12 or abs(value) > 1e12:
                continue
            try:
                setattr(surf, attr, value * scale)
                changed = True
            except Exception:
                continue
        if changed:
            scaled_surfaces += 1

    return {
        "scaled": scaled_surfaces > 0,
        "initial_efl": current,
        "target_efl": target,
        "scale": scale,
        "surfaces_scaled": scaled_surfaces,
    }


def _validate_pre_merit_feasibility(system: Any) -> dict[str, Any]:
    """Fail before native merit wizard if real ray analysis is empty or invalid."""
    from opticcopilot.zemax.analysis import run_spot_diagram

    spot = run_spot_diagram(system)
    rms_radius = getattr(spot, "rms_radius", {}) or {}
    geo_radius = getattr(spot, "geo_radius", {}) or {}
    if not rms_radius and not geo_radius:
        raise RuntimeError("Ray feasibility failed: real Spot Diagram returned no radii")

    bad: list[dict[str, Any]] = []
    values: list[float] = []
    for source, radii in (("rms_radius", rms_radius), ("geo_radius", geo_radius)):
        for field, value in dict(radii).items():
            try:
                number = float(value)
            except (TypeError, ValueError):
                bad.append({"source": source, "field": field, "value": value, "reason": "not numeric"})
                continue
            if not math.isfinite(number) or number < 0 or number >= 1e6:
                bad.append({"source": source, "field": field, "value": number, "reason": "non-finite or huge"})
            else:
                values.append(number)

    if bad or not values:
        raise RuntimeError(f"Ray feasibility failed with invalid real spot radii: {bad}")

    return {
        "fields_checked": len(values),
        "average_spot_radius": sum(values) / len(values),
        "max_spot_radius": max(values),
        "min_spot_radius": min(values),
    }


def _missing_required_design_inputs(req: DesignRequirements) -> list[str]:
    missing: list[str] = []
    if req.efl is None:
        missing.append("efl")
    if req.f_number is None:
        missing.append("f_number")
    if req.fov is None and not req.field_points:
        missing.append("field")
    if not req.wavelengths and not req.wavelength_range:
        missing.append("wavelengths")
    return missing


def _unsupported_requested_capability(req: DesignRequirements) -> dict[str, Any] | None:
    requested = set(req.requested_capabilities or [])
    if "zoom" in requested and not _capability_enabled("zoom"):
        return _unsupported_capability_payload(
            "zoom",
            "Zoom lens design is not enabled yet. Multi-configuration zoom "
            "optimization must be implemented and verified before OpticCopilot "
            "can design zoom lenses without risking a false success.",
        )
    if "reflective" in requested and not _capability_enabled("reflective"):
        return _unsupported_capability_payload(
            "reflective",
            "Reflective/catadioptric design is not enabled yet. Mirror surfaces, "
            "obscuration-aware analysis, and reflective starting-point validation "
            "must be implemented and verified before OpticCopilot can design this "
            "lens type.",
        )
    return None


def _capability_enabled(capability: str) -> bool:
    env_name = f"OPTICCOPILOT_CAPABILITY_{capability.upper()}"
    value = os.environ.get(env_name)
    if value is None:
        return capability == "reflective"
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _unsupported_capability_payload(capability: str, message: str) -> dict[str, Any]:
    return {
        "capability": capability,
        "message": message,
        "options": [
            {
                "label": "Choose a verified refractive fixed-focus design instead",
                "value": {"action": "revise_requirements", "capability": capability},
                "rationale": (
                    "The current verified production path is fixed-focus refractive "
                    "design with real ZOS-API optimization and analysis."
                ),
            },
            {
                "label": "Provide a verified starting point later",
                "value": {"action": "provide_starting_point", "capability": capability},
                "rationale": (
                    "This capability should stay halted until its dedicated real "
                    "ZOS-API workflow and tests are complete."
                ),
            },
        ],
    }


def _parse_confirmed_decisions(text: str) -> dict[str, str]:
    confirmed: dict[str, str] = {}
    patterns = {
        "lens_form": r"confirmed_lens_form\s*=\s*\"?([A-Za-z0-9_\- ]+)\"?",
        "glass_policy": r"confirmed_glass_policy\s*=\s*\"?([A-Za-z0-9_\- ]+)\"?",
        "optimization_strategy": r"confirmed_optimization_strategy\s*=\s*\"?([A-Za-z0-9_\- ]+)\"?",
        "source": r"confirmed_decision_source\s*=\s*\"?([A-Za-z0-9_\-]+)\"?",
    }
    for key, pattern in patterns.items():
        match = re.search(pattern, text or "", flags=re.IGNORECASE)
        if match:
            confirmed[key] = match.group(1).strip().strip('"')
    return confirmed


def _confirmed_source(confirmed_decisions: dict[str, str]) -> str:
    source = str(confirmed_decisions.get("source") or "user").strip().lower()
    if source in {"user", "recommended_timeout", "auto"}:
        return source
    return "user"


def _confirmed_rationale(confirmed_decisions: dict[str, str], default: str) -> str:
    if _confirmed_source(confirmed_decisions) == "recommended_timeout":
        return "Decision timed out in the UI; OpticCopilot adopted the recommended option."
    if _confirmed_source(confirmed_decisions) == "auto":
        return "Auto mode adopted the recommended option."
    return default


def _pause_for_decision(
    result: ChiefDesignResult,
    decision: DecisionPoint,
    *,
    state: str,
) -> None:
    payload = decision.to_clarification_payload()
    result.clarification_required = True
    result.clarification_question = payload["clarification_question"]
    result.clarification_options = payload["clarification_options"]
    result.decision_points = [payload["decision_point"]]
    result.design["decision_point"] = payload["decision_point"]
    result.reasoning_trace.append(
        f"DESIGN PAUSED: {decision.stage} decision requires user confirmation."
    )
    result.loop_summary = {
        "state": state,
        "decision_stage": decision.stage,
        "terminal": False,
    }


def _decision_history_entry(
    *,
    decision_id: str,
    stage: str,
    question: str,
    chosen_value: Any,
    source: str,
    rationale: str,
) -> dict[str, Any]:
    return {
        "decision_id": decision_id,
        "stage": stage,
        "question": question,
        "chosen_value": chosen_value,
        "source": source,
        "rationale": rationale,
    }


def _build_lens_form_decision(
    req: DesignRequirements,
    form_result: dict[str, Any],
    *,
    timeout_seconds: int,
) -> DecisionPoint:
    recommended = _normalize_lens_form(str(form_result.get("form", ""))) or "cooke_triplet"
    options: list[DecisionOption] = [
        DecisionOption(
            label=f"Recommended: {recommended}",
            value={"decision_id": "lens_form", "lens_form": recommended},
            rationale=str(form_result.get("rationale") or "Best match from current lens-form reasoning."),
            recommended=True,
        )
    ]
    for form, rationale in _lens_form_alternatives(req, recommended):
        options.append(
            DecisionOption(
                label=form,
                value={"decision_id": "lens_form", "lens_form": form},
                rationale=rationale,
            )
        )
    return DecisionPoint(
        id="lens_form",
        stage="lens_form",
        question="Choose the lens form before starting-point search.",
        options=options,
        allow_custom=True,
        custom_hint="Enter confirmed_lens_form=\"cooke_triplet\" or another supported form.",
        timeout_seconds=timeout_seconds,
    )


def _lens_form_alternatives(
    req: DesignRequirements,
    recommended: str,
) -> list[tuple[str, str]]:
    candidates: list[tuple[str, str]] = []
    if req.fov and req.fov > 60:
        candidates.extend([
            ("wide_angle", "Wide FOV designs usually need a wide-angle starting form."),
            ("inverted_telephoto", "Reverse telephoto forms can support wide fields with back focal clearance."),
        ])
    elif req.efl and req.efl > 100:
        candidates.extend([
            ("telephoto", "Long focal length designs often benefit from a telephoto form."),
            ("cemented_doublet", "A doublet can be a simpler long-focus telescope/objective seed."),
        ])
    else:
        candidates.extend([
            ("cooke_triplet", "General fixed-focus refractive baseline."),
            ("double_gauss", "Useful higher-correction photographic starting form."),
        ])
    unique: list[tuple[str, str]] = []
    seen = {recommended}
    for form, rationale in candidates:
        normalized = _normalize_lens_form(form)
        if normalized in seen:
            continue
        seen.add(normalized)
        unique.append((normalized, rationale))
    return unique[:2]


def _build_glass_decision(
    glass_result: list[dict[str, Any]],
    *,
    timeout_seconds: int,
) -> DecisionPoint:
    return DecisionPoint(
        id="glass",
        stage="glass",
        question="Choose the glass policy for this design.",
        options=[
            DecisionOption(
                label="Use starting-point prescription",
                value={"decision_id": "glass", "glass_policy": "starting_point_prescription"},
                rationale=(
                    "The starting .zmx contains real catalog glasses already validated "
                    "by Zemax; preserve them unless a later real glass optimization changes them."
                ),
                recommended=True,
            ),
            DecisionOption(
                label="Visible catalog search",
                value={"decision_id": "glass", "glass_policy": "visible_catalog_search"},
                rationale="Search visible glass catalogs after the starting point is loaded.",
            ),
            DecisionOption(
                label="Keep architect suggestion",
                value={"decision_id": "glass", "glass_policy": "architect_suggestion", "glasses": glass_result},
                rationale="Use the current LensArchitect glass recommendation if the user trusts it.",
            ),
        ],
        allow_custom=True,
        custom_hint="Enter confirmed_glass_policy=\"starting_point_prescription\" or a catalog name.",
        timeout_seconds=timeout_seconds,
    )


def _build_optimization_strategy_decision(
    merit_config: dict[str, Any],
    *,
    timeout_seconds: int,
) -> DecisionPoint:
    strategy = merit_config.get("strategy", {}) if isinstance(merit_config, dict) else {}
    strategy_name = str(strategy.get("name") or strategy.get("type") or "sequential")
    return DecisionPoint(
        id="optimization_strategy",
        stage="optimization_strategy",
        question="Choose the optimization strategy.",
        options=[
            DecisionOption(
                label=f"Recommended: {strategy_name}",
                value={
                    "decision_id": "optimization_strategy",
                    "optimization_strategy": strategy_name,
                    "strategy": strategy,
                },
                rationale=str(strategy.get("rationale") or "Selected from requirements by merit_intelligence."),
                recommended=True,
            ),
            DecisionOption(
                label="Local only",
                value={"decision_id": "optimization_strategy", "optimization_strategy": "local"},
                rationale="Faster, but less able to escape poor local minima.",
            ),
            DecisionOption(
                label="Global then local",
                value={"decision_id": "optimization_strategy", "optimization_strategy": "global"},
                rationale="Slower, but can search broader candidate space before local refinement.",
            ),
        ],
        allow_custom=True,
        custom_hint="Enter confirmed_optimization_strategy=\"global\" or another verified strategy.",
        timeout_seconds=timeout_seconds,
    )


def _starting_point_option(candidate: Any, *, recommended: bool) -> dict[str, Any]:
    payload = candidate.to_dict()
    metadata = payload.get("metadata", {}) if isinstance(payload.get("metadata"), dict) else {}
    label_bits = [
        payload.get("name") or Path(str(payload.get("path", ""))).stem,
        payload.get("lens_form"),
        payload.get("source"),
    ]
    specs = []
    for key, label in (
        ("focal_length", "EFL"),
        ("f_number", "F/#"),
        ("fov", "FOV"),
    ):
        if metadata.get(key) is not None:
            specs.append(f"{label}={metadata[key]}")
    if specs:
        label_bits.append(", ".join(specs))
    payload["recommended"] = recommended
    return {
        "label": " | ".join(str(part) for part in label_bits if part),
        "value": payload,
        "rationale": payload.get("rationale", ""),
        "recommended": recommended,
    }


def _build_clarification_request(
    req: DesignRequirements,
    missing: list[str],
) -> dict[str, Any]:
    try:
        llm = get_llm_client()
        response = llm.complete(messages=[
            {
                "role": "system",
                "content": (
                    "You are an optical design assistant. A design request is "
                    "missing required Zemax inputs. Return JSON only with keys "
                    "question and options. options must be a list of objects "
                    "with label, value, and rationale. Do not invent that the "
                    "user confirmed any value."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Original request: {req.raw_text}\n"
                    f"Parsed requirements: {req.model_dump()}\n"
                    f"Missing fields: {missing}\n"
                    "Suggest two or three reasonable engineering choices and "
                    "allow a custom user reply."
                ),
            },
        ])
        content = response.get("content", "") if isinstance(response, dict) else ""
        parsed = _parse_json_object(content)
        if parsed.get("question") and isinstance(parsed.get("options"), list):
            return parsed
    except Exception:
        pass

    options: list[dict[str, Any]] = []
    if "efl" in missing:
        options.extend([
            {
                "label": "100 mm EFL",
                "value": {"efl": 100.0},
                "rationale": "Common starting focal length for a small achromatic telescope objective.",
            },
            {
                "label": "150 mm EFL",
                "value": {"efl": 150.0},
                "rationale": "Longer focal length gives a slower angular scale and can ease aberration correction.",
            },
        ])
    if "f_number" in missing:
        options.append({
            "label": "F/4",
            "value": {"f_number": 4.0},
            "rationale": "Moderate starting aperture for a first-pass real Zemax design.",
        })
    if "field" in missing:
        options.append({
            "label": "0, 0.7, 1.0 deg fields",
            "value": {"field_points": [0.0, 0.7, 1.0]},
            "rationale": "Basic on-axis, mid-field, and edge-field sampling.",
        })
    if "wavelengths" in missing:
        options.append({
            "label": "F/d/C visible wavelengths",
            "value": {"wavelengths": [0.4861327, 0.5875618, 0.6562725]},
            "rationale": "Standard visible achromat wavelengths.",
        })

    return {
        "question": (
            "The request is missing required optical inputs. Please choose one "
            "suggestion or provide a custom value before Zemax design starts."
        ),
        "options": options,
        "custom_allowed": True,
    }


def _parse_json_object(content: str) -> dict[str, Any]:
    import json

    stripped = content.strip()
    if "```" in stripped:
        for part in stripped.split("```"):
            candidate = part.strip()
            if candidate.startswith("json"):
                candidate = candidate[4:].strip()
            if candidate.startswith("{"):
                stripped = candidate
                break
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start >= 0 and end > start:
        stripped = stripped[start : end + 1]
    data = json.loads(stripped)
    return data if isinstance(data, dict) else {}


def _build_initial_merit(
    req: DesignRequirements,
    lens_form: str = "",
) -> dict[str, Any]:
    """Build the system's first-pass merit from the intelligent merit path."""
    from opticcopilot.zemax.merit_intelligence import build_intelligent_merit

    return build_intelligent_merit(req, _normalize_lens_form(lens_form))


def _normalized_field_coordinates(req: DesignRequirements) -> list[float]:
    fields = req.field_points or [0.0, 0.7 * (req.fov or 30.0) / 2.0, (req.fov or 30.0) / 2.0]
    absolute = [abs(float(value)) for value in fields]
    max_field = max(absolute) if absolute else 1.0
    if max_field <= 0:
        return [0.0]
    normalized = sorted({round(value / max_field, 6) for value in absolute})
    return normalized or [0.0]
