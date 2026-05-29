"""Merit Function Intelligence — AI-driven merit function construction.

Builds dynamic merit functions from design goals, learns from design history,
and adapts weights based on analysis feedback.
"""

from __future__ import annotations

from typing import Any

from opticcopilot.core.requirements import DesignRequirements


def build_intelligent_merit(
    requirements: DesignRequirements,
    lens_form: str = "",
    memory: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a merit function configuration from design requirements.

    Maps high-level requirements (EFL, F/#, FOV, CRA) to specific Zemax
    merit function operands with appropriate weights.

    Args:
        requirements: Parsed design requirements.
        lens_form: Selected lens form (for form-specific operands).
        memory: Optional learned merit patterns from design history.

    Returns:
        Merit function config with operands and optimization type.
    """
    operands: dict[str, dict[str, Any]] = {}

    # Core operand: Effective Focal Length
    if requirements.efl is not None:
        operands["EFFL"] = {"target": requirements.efl, "weight": 1.0}

    # F-number constraint
    if requirements.f_number is not None:
        operands["ISFN"] = {"target": requirements.f_number, "weight": 0.8}

    # Distortion control
    if requirements.distortion_limit is not None:
        operands["DIMX"] = {"target": requirements.distortion_limit, "weight": 0.6}
    else:
        operands["DIMX"] = {"target": 3.0, "weight": 0.3}

    # Chief Ray Angle constraint
    if requirements.cra_max is not None:
        operands["RAID"] = {"target": requirements.cra_max, "weight": 0.5}

    # MTF targets
    if requirements.mtf_target is not None:
        operands["MTFA"] = {"target": requirements.mtf_target, "weight": 0.7}
        operands["MTFT"] = {"target": requirements.mtf_target, "weight": 0.5}
        operands["MTFS"] = {"target": requirements.mtf_target, "weight": 0.5}

    # TTL constraint
    if requirements.ttl_max is not None:
        operands["TOTR"] = {"target": requirements.ttl_max, "weight": 0.4}

    # Form-specific additions
    if lens_form in ("inverted_telephoto", "wide_angle"):
        operands["FCUR"] = {"target": 0, "weight": 0.3}
    elif lens_form == "telephoto":
        operands["LACL"] = {"target": 0, "weight": 0.4}

    # Glass and boundary constraints (default for all designs)
    operands["MNCG"] = {"target": 1.5, "min": 1.0, "weight": 0.1}
    operands["MXCG"] = {"target": 15.0, "max": 50.0, "weight": 0.1}
    operands["MNEA"] = {"target": 0.1, "min": 0.0, "weight": 0.1}
    operands["MNCA"] = {"target": 0.05, "min": 0.0, "weight": 0.1}

    # Incorporate memory-learned patterns if available
    if memory and memory.get("operand_weights"):
        learned = memory["operand_weights"]
        for name, weight in learned.items():
            if name in operands:
                operands[name]["weight"] = weight

    return {
        "operands": operands,
        "type": "rms_wavefront_centroid",
        "optimization_type": _select_optimization_type(requirements),
    }


def tune_weights(
    merit_config: dict[str, Any],
    analysis_results: dict[str, Any],
    targets: dict[str, Any],
) -> dict[str, Any]:
    """Adaptively tune merit function weights based on analysis feedback.

    Increases weight for operands where performance is below target,
    decreases where performance exceeds target significantly.

    Args:
        merit_config: Current merit function configuration.
        analysis_results: Latest analysis metrics (MTF, spot RMS, distortion).
        targets: Target values for each metric.

    Returns:
        Updated merit config with adjusted weights.
    """
    operands = dict(merit_config.get("operands", {}))

    # Map analysis keys to operand names
    metric_to_operand = {
        "mtf": "MTFA",
        "distortion": "DIMX",
        "cra": "RAID",
        "ttl": "TOTR",
    }

    for metric_key, operand_name in metric_to_operand.items():
        if operand_name not in operands:
            continue
        if metric_key not in targets or metric_key not in analysis_results:
            continue

        actual = analysis_results[metric_key]
        target = targets[metric_key]
        if not isinstance(actual, (int, float)) or not isinstance(target, (int, float)):
            continue

        current_weight = operands[operand_name].get("weight", 0.5)
        if target == 0:
            continue

        # Adaptive tuning: weight increase proportional to deviation
        deviation = abs(actual - target) / abs(target)
        if metric_key in ("mtf",):
            if actual < target:
                operands[operand_name]["weight"] = min(3.0, current_weight * (1 + deviation))
            elif actual > target * 1.2:
                operands[operand_name]["weight"] = max(0.1, current_weight * 0.8)
        else:
            if actual > target:
                operands[operand_name]["weight"] = min(3.0, current_weight * (1 + deviation))
            elif actual < target * 0.5:
                operands[operand_name]["weight"] = max(0.1, current_weight * 0.8)

    merit_config["operands"] = operands
    return merit_config


def _select_optimization_type(req: DesignRequirements) -> str:
    fov = req.fov or 0
    f_number = req.f_number or 5.0
    efl = req.efl or 50
    if f_number < 2.0 and fov > 40:
        return "mtf_first"
    if efl > 80 or fov > 40:
        return "sequential"
    return "global"


def select_strategy(requirements: DesignRequirements) -> dict[str, Any]:
    """Select the optimal optimization strategy based on requirements."""
    strategies = {
        "mtf_first": {
            "name": "MTF First",
            "phases": [
                {"name": "optimize_mtf", "target": "MTF", "iterations": 10},
                {"name": "add_distortion", "target": "distortion", "iterations": 5},
                {"name": "add_cra", "target": "CRA", "iterations": 5},
            ],
            "description": "Prioritize resolution before controlling field-dependent aberrations",
        },
        "balanced": {
            "name": "Balanced",
            "phases": [
                {"name": "all_operands", "target": "all", "iterations": 20},
            ],
            "description": "Optimize all operands simultaneously for well-rounded performance",
        },
        "sequential": {
            "name": "Sequential",
            "phases": [
                {"name": "on_axis", "target": "axial", "iterations": 8},
                {"name": "field", "target": "field", "iterations": 8},
                {"name": "monochromatic", "target": "mono", "iterations": 4},
            ],
            "description": "Optimize on-axis first, then field, then wavelength",
        },
    }

    stype = _select_optimization_type(requirements)
    return strategies.get(stype, strategies["balanced"])
