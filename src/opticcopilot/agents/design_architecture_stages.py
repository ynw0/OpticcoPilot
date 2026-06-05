"""Lens architecture and glass-selection stages for ChiefDesigner."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from opticcopilot.agents.base import TaskContext
from opticcopilot.agents.design_decisions import (
    _build_glass_decision,
    _build_lens_form_decision,
    _confirmed_rationale,
    _confirmed_source,
    _decision_history_entry,
    _pause_for_decision,
)
from opticcopilot.agents.explainer import explain_decision
from opticcopilot.core.decisions import InteractionMode, should_pause_decision
from opticcopilot.core.messages import message_text
from opticcopilot.core.requirements import DesignRequirements

from .design_stages import (
    _enforce_requirement_lens_form,
    _explicit_lens_form,
    _normalize_lens_form,
)


def _resolve_architecture_and_glass(
    req: DesignRequirements,
    result: Any,
    req_dict: dict[str, Any],
    *,
    lens_architect: Any,
    tool_registry: Any,
    llm_client_factory: Callable[[], Any],
    real_starting_point_supplied: bool,
    active_mode: InteractionMode,
    active_timeout: int,
    confirmed_decisions: dict[str, str],
) -> tuple[bool, dict[str, Any], list[dict[str, Any]]]:
    """Resolve lens form and glass policy, pausing when user decisions are required."""
    architect_used_fallback = False
    architect_fallback_warning = ""
    explicit_form = _explicit_lens_form(req)
    if explicit_form:
        form_result, glass_result = _lens_form_from_explicit_request(
            result,
            explicit_form,
        )
    elif real_starting_point_supplied:
        form_result, glass_result = _lens_form_from_existing_zemax_file(
            req,
            result,
        )
    else:
        try:
            architect_result, parsed = _run_lens_architect_llm(
                lens_architect,
                tool_registry,
                llm_client_factory,
                req_dict,
            )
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
            form_result, glass_result = _lens_form_from_llm_response(
                result,
                parsed,
                req_dict,
                lens_architect=lens_architect,
            )
        except Exception as exc:
            architect_used_fallback = True
            architect_fallback_warning = message_text(
                "architect.llm_fallback_warning",
                error=exc,
            )
            form_result, glass_result = _lens_form_from_architect_fallback(
                result,
                req_dict,
                exc,
                lens_architect=lens_architect,
            )

    if architect_used_fallback:
        _pause_for_architect_fallback(
            result,
            form_result=form_result,
            glass_result=glass_result,
            architect_fallback_warning=architect_fallback_warning,
        )
        return True, form_result, glass_result

    _enforce_requirement_lens_form(req, form_result, result)
    if _confirm_lens_form_decision(
        req,
        result,
        form_result=form_result,
        explicit_form=explicit_form,
        active_mode=active_mode,
        active_timeout=active_timeout,
        confirmed_decisions=confirmed_decisions,
    ):
        return True, form_result, glass_result

    form_explanation = explain_decision("lens_form", req_dict, form_result)
    result.reasoning_trace.append(form_explanation)

    if _confirm_glass_decision(
        result,
        glass_result=glass_result,
        real_starting_point_supplied=real_starting_point_supplied,
        active_mode=active_mode,
        active_timeout=active_timeout,
        confirmed_decisions=confirmed_decisions,
    ):
        return True, form_result, glass_result

    glass_explanation = explain_decision(
        "glass_choice",
        {"lens_form": form_result["form"]},
        {"glasses": glass_result},
    )
    result.reasoning_trace.append(glass_explanation)
    return False, form_result, glass_result


def _run_lens_architect_llm(
    lens_architect: Any,
    tool_registry: Any,
    llm_client_factory: Callable[[], Any],
    req_dict: dict[str, Any],
) -> tuple[Any, dict[str, Any]]:
    architect_result = lens_architect.execute_with_llm(
        TaskContext(
            goal="recommend lens form",
            use_llm=True,
            context=req_dict,
            tool_registry=tool_registry,
        ),
        llm_client=llm_client_factory(),
    )
    return architect_result, json.loads(architect_result.final_response)


def _lens_form_from_explicit_request(
    result: Any,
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
    req: DesignRequirements,
    result: Any,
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
    result: Any,
    parsed: dict[str, Any],
    req_dict: dict[str, Any],
    *,
    lens_architect: Any,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    form = _normalize_lens_form(parsed.get("recommended_form", ""))
    if not form:
        raise ValueError("No recommended_form in LLM response")

    form_result = {
        "form": form,
        "rationale": parsed.get("reasoning", ""),
        "confidence": 0.9,
    }
    glass_result = _glass_result_from_architect_response(
        parsed,
        req_dict,
        form,
        lens_architect=lens_architect,
    )
    result.reasoning_trace.append(
        message_text("architect.llm_recommended_form", form=form)
    )
    return form_result, glass_result


def _lens_form_from_architect_fallback(
    result: Any,
    req_dict: dict[str, Any],
    exc: Exception,
    *,
    lens_architect: Any,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    form_result = lens_architect._reason_lens_form(req_dict)
    glass_result = lens_architect._reason_glass(req_dict, form_result["form"])
    result.reasoning_trace.append(
        message_text("architect.llm_fallback_trace", error=exc)
    )
    return form_result, glass_result


def _pause_for_architect_fallback(
    result: Any,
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
    parsed: dict[str, Any],
    req_dict: dict[str, Any],
    form: str,
    *,
    lens_architect: Any,
) -> list[dict[str, Any]]:
    raw_glasses = parsed.get("glasses", [])
    if not raw_glasses:
        return lens_architect._reason_glass(req_dict, form)

    glass_result: list[dict[str, Any]] = []
    for glass in raw_glasses:
        if isinstance(glass, dict):
            glass_result.append(glass)
        elif isinstance(glass, str):
            glass_result.append(
                {"glass": glass, "reason": message_text("architect.llm_glass_reason")}
            )
    return glass_result


def _confirm_lens_form_decision(
    req: DesignRequirements,
    result: Any,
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


def _confirm_glass_decision(
    result: Any,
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
                    "When optimizing an existing real Zemax file, keep the starting "
                    "glass prescription by default; AI must not guess new glasses "
                    "before optimization."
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
