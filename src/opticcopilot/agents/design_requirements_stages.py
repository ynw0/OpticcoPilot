"""Requirement parsing, memory lookup, and result finalization stages."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from opticcopilot.agents.design_decisions import (
    _build_clarification_request,
    _confirmed_bool,
    _confirmed_rationale,
    _confirmed_source,
    _decision_history_entry,
    _fill_default_missing_inputs,
    _is_existing_zemax_path,
    _missing_required_design_inputs,
    _parse_confirmed_decisions,
    _unsupported_requested_capability,
)
from opticcopilot.agents.design_stages import _acceptance_passed
from opticcopilot.core.decisions import InteractionMode, normalize_interaction_mode
from opticcopilot.core.design_loop import DesignLoop
from opticcopilot.core.requirements import DesignRequirements
from opticcopilot.memory.design_record import DesignRecord
from opticcopilot.memory.similarity import find_similar


def _prepare_design_interaction(
    requirements_text: str,
    *,
    interaction_mode: str | None,
    default_interaction_mode: InteractionMode,
    decision_timeout_seconds: int | None,
    default_decision_timeout_seconds: int,
    confirmed_decisions: dict[str, Any] | None,
) -> tuple[str, int, dict[str, str], bool]:
    active_mode = normalize_interaction_mode(interaction_mode or default_interaction_mode)
    active_timeout = (
        int(decision_timeout_seconds)
        if decision_timeout_seconds is not None
        else default_decision_timeout_seconds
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


def _parse_and_confirm_requirements(
    requirements_text: str,
    result: Any,
    *,
    starting_point_path: str | None,
    active_mode: str,
    confirmed_decisions: dict[str, str],
    requirements_confirmed: bool,
    parse_requirements: Callable[[str], DesignRequirements],
) -> tuple[DesignRequirements, bool, bool]:
    req = parse_requirements(requirements_text)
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

    if _handle_requirement_fallback(
        req,
        result,
        real_starting_point_supplied=real_starting_point_supplied,
        active_mode=active_mode,
        confirmed_decisions=confirmed_decisions,
        requirements_confirmed=requirements_confirmed,
    ):
        return req, real_starting_point_supplied, True

    missing_paused = _handle_missing_required_inputs(
        req,
        result,
        active_mode=active_mode,
    )
    return req, real_starting_point_supplied, missing_paused


def _handle_requirement_fallback(
    req: DesignRequirements,
    result: Any,
    *,
    real_starting_point_supplied: bool,
    active_mode: str,
    confirmed_decisions: dict[str, str],
    requirements_confirmed: bool,
) -> bool:
    if req.fallback_warnings and real_starting_point_supplied:
        result.reasoning_trace.extend(req.fallback_warnings)
        result.reasoning_trace.append(
            "The user supplied a real Zemax file, so requirement fallback does not "
            "block; the system will read real parameters from that file and continue."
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
                    "The user confirmed the rule-parsed result, so the real Zemax "
                    "design flow continues.",
                ),
            )
        )
        result.reasoning_trace.append(
            "The user confirmed the rule-parsed result, so the real Zemax design flow continues."
        )
        return False

    if active_mode == "auto":
        result.reasoning_trace.append(
            "Auto mode: requirement extraction fell back to the rule parser and "
            "continues with parsed values."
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
            "rationale": (
                "After confirmation, the design will continue with the rule-parsed "
                "parameters."
            ),
        }
    ]
    result.reasoning_trace.append(
        "Design paused: rule-parser fallback is waiting for user confirmation."
    )
    result.loop_summary = {
        "state": "needs_clarification",
        "missing": [],
        "fallback_warnings": req.fallback_warnings,
        "terminal": False,
    }
    return True


def _handle_missing_required_inputs(
    req: DesignRequirements,
    result: Any,
    *,
    active_mode: str,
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
    result.reasoning_trace.append(
        "Design paused: required parameters are missing and waiting for user "
        "confirmation."
    )
    result.loop_summary = {
        "state": "needs_clarification",
        "missing": missing,
        "terminal": False,
    }
    return True


def _finalize_design_result(
    result: Any,
    loop: DesignLoop,
    req_dict: dict[str, Any],
    *,
    memory: Any,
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
        result.loop_summary["acceptance_passed"] = False
        result.loop_summary["reason"] = "The real Zemax design result did not pass acceptance."
        result.reasoning_trace.append(
            "The design produced real Zemax analysis results, but image-quality or "
            "acceptance metrics failed; it is not marked successful."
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
    result.memory_id = memory.remember(record)
    result.reasoning_trace.append(
        f"Design was saved to memory (ID: {result.memory_id[:8]}...)."
    )


def _load_similar_designs(
    result: Any,
    req_dict: dict[str, Any],
    *,
    memory: Any,
) -> None:
    db = memory._db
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
