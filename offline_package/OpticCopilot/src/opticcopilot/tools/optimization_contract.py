"""AI/user optimization strategy contract helpers for tool execution."""

from __future__ import annotations

from typing import Any

import logging

logger = logging.getLogger(__name__)

ALLOWED_TOOL_PHASES = {"local", "global", "hammer"}
ALLOWED_TOOL_ALGORITHMS = {"damped_least_squares", "orthogonal_descent"}


def surface_strategy_context(system: Any) -> tuple[int, list[int]]:
    """Return neutral surface limits for AI strategy validation."""
    try:
        lde = system.LDE
        surface_count = int(lde.NumberOfSurfaces)
    except Exception as exc:
        logger.warning("Failed to read LDE surface count for AI strategy context: %s", exc)
        return 0, []

    protected: list[int] = []
    for surface_number in range(surface_count):
        try:
            surface = lde.GetSurfaceAt(surface_number)
            if bool(getattr(surface, "IsStop", False)):
                protected.append(surface_number)
        except Exception as exc:
            logger.warning(
                "Failed to inspect surface %s for AI strategy context: %s",
                surface_number,
                exc,
            )
    return surface_count, protected


def current_merit_value(system: Any) -> float | None:
    """Read the current real Zemax merit value when available."""
    try:
        mfe = getattr(system, "MFE", None)
        if mfe is None:
            return None
        value = mfe.CalculateMeritFunction()
        return float(value)
    except Exception as exc:
        logger.warning("Failed to read current Zemax merit value: %s", exc)
        return None


def recommended_ai_strategy(strategy_result: dict[str, Any]) -> dict[str, Any]:
    """Return the strategy explicitly marked recommended by the AI response."""
    strategies = strategy_result.get("strategies")
    if not isinstance(strategies, list) or not strategies:
        raise ValueError("AI strategy response did not include any strategies")
    for strategy in strategies:
        if isinstance(strategy, dict) and strategy.get("recommended"):
            return strategy
    raise ValueError("AI strategy response did not mark a recommended strategy")


def normalize_tool_strategy(strategy: dict[str, Any]) -> dict[str, Any]:
    """Validate an AI/user-confirmed optimization strategy without inference."""
    if not isinstance(strategy, dict) or not strategy:
        raise ValueError("AI/user-confirmed optimization_strategy is required")
    raw_phase_order = strategy.get("phase_order")
    if not isinstance(raw_phase_order, list) or not raw_phase_order:
        raise ValueError("optimization_strategy.phase_order is required")
    phase_order: list[str] = []
    for item in raw_phase_order:
        phase = str(item).strip().lower()
        if phase not in ALLOWED_TOOL_PHASES:
            raise ValueError(f"Unsupported optimization phase from AI/user strategy: {phase}")
        phase_order.append(phase)

    algorithm = str(strategy.get("algorithm", "")).strip()
    if "local" in phase_order and algorithm not in ALLOWED_TOOL_ALGORITHMS:
        raise ValueError("Local optimization requires an explicit AI/user algorithm")

    cycles_value = (
        strategy.get("cycles_per_iteration")
        or strategy.get("optimization_cycles")
        or strategy.get("cycles")
    )
    try:
        cycles = int(cycles_value)
    except (TypeError, ValueError) as exc:
        raise ValueError("optimization_strategy cycles must be a positive integer") from exc
    if cycles <= 0:
        raise ValueError("optimization_strategy cycles must be a positive integer")

    normalized = dict(strategy)
    normalized["phase_order"] = phase_order
    normalized["algorithm"] = algorithm
    normalized["cycles_per_iteration"] = cycles
    return normalized
