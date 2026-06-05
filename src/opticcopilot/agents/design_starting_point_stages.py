"""Starting-point selection stage for ChiefDesigner."""

from __future__ import annotations

from typing import Any

from opticcopilot.agents.design_decisions import (
    _confirmed_rationale,
    _confirmed_source,
    _decision_history_entry,
)
from opticcopilot.agents.design_stages import (
    _estimate_surface_count,
    _starting_point_option,
)
from opticcopilot.core.decisions import (
    DecisionOption,
    DecisionPoint,
    InteractionMode,
    should_pause_decision,
)
from opticcopilot.core.requirements import DesignRequirements


def _build_design_structure_and_select_starting_point(
    req: DesignRequirements,
    result: Any,
    *,
    form_result: dict[str, Any],
    glass_result: list[dict[str, Any]],
    active_mode: InteractionMode,
    active_timeout: int,
    confirmed_decisions: dict[str, str],
) -> bool:
    _initialize_design_structure(req, result, form_result, glass_result)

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
                    f"using the parsed user lens_type '{req.lens_type}' "
                    "for starting-point selection."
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
            "No Zemax .zmx/.zos starting-point file was found for the selected "
            f"lens form '{form_result['form']}'. Provide starting_point_path "
            "for a valid Zemax file before design starts."
        )
        result.clarification_options = [
            candidate.to_dict() for candidate in starting_candidates[:3]
        ]
        result.reasoning_trace.append(
            "Design paused: no starting-point file is available, and hardcoded "
            "prescriptions are disabled."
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
        starting_point_paused = _handle_starting_point_decision(
            result,
            candidate_options=candidate_options,
            active_mode=active_mode,
            active_timeout=active_timeout,
        )
        if starting_point_paused:
            return True

    _record_selected_starting_point(
        req,
        result,
        starting_point=starting_point,
        starting_candidates=starting_candidates,
        confirmed_decisions=confirmed_decisions,
    )
    return False


def _initialize_design_structure(
    req: DesignRequirements,
    result: Any,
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
    req: DesignRequirements,
    result: Any,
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
        f"Initial Zemax starting-point candidate: {starting_point.path} "
        f"({starting_point.rationale})"
    )


def _handle_starting_point_decision(
    result: Any,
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
            "Design paused: starting-point candidates were found and are waiting "
            "for user confirmation."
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
