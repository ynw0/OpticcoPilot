"""Optimization strategy and asphere policy stages for ChiefDesigner."""

from __future__ import annotations

from typing import Any

from opticcopilot.agents.design_decisions import (
    _apply_optimization_focus_to_merit,
    _build_asphere_policy_decision,
    _build_optimization_strategy_decision,
    _confirmed_bool,
    _confirmed_int,
    _confirmed_rationale,
    _confirmed_source,
    _decision_history_entry,
    _pause_for_decision,
    _strategy_from_confirmation,
)
from opticcopilot.agents.design_stages import _build_initial_merit
from opticcopilot.core.decisions import DecisionPoint, InteractionMode, should_pause_decision
from opticcopilot.core.requirements import DesignRequirements


def _configure_merit_strategy_and_asphere(
    req: DesignRequirements,
    result: Any,
    *,
    form_result: dict[str, Any],
    real_starting_point_supplied: bool,
    active_mode: InteractionMode,
    active_timeout: int,
    confirmed_decisions: dict[str, str],
) -> bool:
    result.merit_function_config = _build_initial_merit(req, form_result["form"])
    result.reasoning_trace.append(
        "Defaulting to fixed-structure local optimization: after loading the real "
        "Zemax starting point, only protected variables are adjusted. Global "
        "structure search and aspheres are not added automatically."
    )

    if _confirm_optimization_strategy(
        result,
        real_starting_point_supplied=real_starting_point_supplied,
        active_mode=active_mode,
        active_timeout=active_timeout,
        confirmed_decisions=confirmed_decisions,
    ):
        return True

    return _handle_asphere_policy(
        req,
        result,
        active_mode=active_mode,
        active_timeout=active_timeout,
        confirmed_decisions=confirmed_decisions,
    )


def _confirm_optimization_strategy(
    result: Any,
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
        _apply_confirmed_optimization_strategy(
            result,
            optimization_decision=optimization_decision,
            confirmed_strategy=str(confirmed_strategy),
            confirmed_decisions=confirmed_decisions,
        )
        return False

    if real_starting_point_supplied:
        _record_existing_file_strategy_default(result, optimization_decision)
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
    result: Any,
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
                question=(
                    "After the previous real Zemax optimization pass, the user "
                    "chose the next action."
                ),
                chosen_value={
                    "next_step": confirmed_decisions["optimization_next_step"],
                    "optimization_strategy": confirmed_strategy,
                },
                source=_confirmed_source(confirmed_decisions),
                rationale=_confirmed_rationale(
                    confirmed_decisions,
                    "The user confirmed the next optimization focus after the "
                    "previous real analysis.",
                ),
            )
        )


def _record_existing_file_strategy_default(
    result: Any,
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
                "When optimizing an existing real Zemax file, first read the "
                "current real analysis results, then ask the user for this pass's "
                "optimization focus."
            ),
        )
    )


def _handle_asphere_policy(
    req: DesignRequirements,
    result: Any,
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
