"""Merit Function Intelligence — AI-driven merit function construction.

Thin wrapper re-exporting the implementation from ``opticcopilot.zemax.merit_intelligence``
so that the canonical import path ``opticcopilot.tools.merit_intelligence`` works.
"""

from __future__ import annotations

from typing import Any

from opticcopilot.core.requirements import DesignRequirements
from opticcopilot.zemax.merit_intelligence import (
    build_intelligent_merit as _build_intelligent_merit,
    select_strategy as _select_strategy,
    tune_weights as _tune_weights,
)


def build_intelligent_merit(
    requirements: dict[str, Any] | DesignRequirements,
    lens_form: str = "",
    memory: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a merit function configuration from design requirements.

    Accepts either a :class:`DesignRequirements` instance or a plain dict
    (e.g. ``{"focal_length": 50, "f_number": 4}``).  Dict keys are mapped
    automatically: ``focal_length`` → ``efl``.
    """
    if isinstance(requirements, dict):
        mapped = dict(requirements)
        if "focal_length" in mapped:
            mapped["efl"] = mapped.pop("focal_length")
        valid_keys = set(DesignRequirements.model_fields.keys())
        mapped = {k: v for k, v in mapped.items() if k in valid_keys and v is not None}
        requirements = DesignRequirements(**mapped)

    return _build_intelligent_merit(requirements, lens_form, memory)


def tune_weights(
    merit_config: dict[str, Any],
    analysis_results: dict[str, Any],
    targets: dict[str, Any],
) -> dict[str, Any]:
    """Adaptively tune merit function weights based on analysis feedback."""
    return _tune_weights(merit_config, analysis_results, targets)


def select_strategy(
    requirements: dict[str, Any] | DesignRequirements,
) -> dict[str, Any]:
    """Select the optimal optimization strategy based on requirements."""
    if isinstance(requirements, dict):
        mapped = dict(requirements)
        if "focal_length" in mapped:
            mapped["efl"] = mapped.pop("focal_length")
        valid_keys = set(DesignRequirements.model_fields.keys())
        mapped = {k: v for k, v in mapped.items() if k in valid_keys and v is not None}
        requirements = DesignRequirements(**mapped)
    return _select_strategy(requirements)
