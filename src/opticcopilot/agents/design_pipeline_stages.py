"""Small orchestration helpers for ChiefDesigner design flow."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from opticcopilot.core.decisions import InteractionMode
from opticcopilot.core.requirements import DesignRequirements


def _complete_design_after_architecture(
    req: DesignRequirements,
    result: Any,
    req_dict: dict[str, Any],
    *,
    form_result: dict[str, Any],
    glass_result: list[dict[str, Any]],
    real_starting_point_supplied: bool,
    active_mode: InteractionMode,
    active_timeout: int,
    confirmed_decisions: dict[str, str],
    build_design_structure_and_select_starting_point: Callable[..., bool],
    configure_merit_strategy_and_asphere: Callable[..., bool],
    run_real_design_loop: Callable[..., Any],
    finalize_design_result: Callable[..., None],
) -> bool:
    """Run the post-architecture stages, returning True when the flow paused."""
    if build_design_structure_and_select_starting_point(
        req,
        result,
        form_result=form_result,
        glass_result=glass_result,
        active_mode=active_mode,
        active_timeout=active_timeout,
        confirmed_decisions=confirmed_decisions,
    ):
        return True

    if configure_merit_strategy_and_asphere(
        req,
        result,
        form_result=form_result,
        real_starting_point_supplied=real_starting_point_supplied,
        active_mode=active_mode,
        active_timeout=active_timeout,
        confirmed_decisions=confirmed_decisions,
    ):
        return True

    loop = run_real_design_loop(
        req,
        result,
        active_mode=active_mode,
        active_timeout=active_timeout,
        confirmed_decisions=confirmed_decisions,
    )
    finalize_design_result(result, loop, req_dict)
    return False
