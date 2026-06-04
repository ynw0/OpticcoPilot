"""Merit Function Intelligence — AI-driven merit function construction.

Builds dynamic merit functions from design goals, learns from design history,
and adapts weights based on analysis feedback.
"""

from __future__ import annotations

from copy import deepcopy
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
        operands["EFFL"] = {
            "target": requirements.efl,
            "weight": 1.0,
            "params": {"Wave": 0},
        }

    # F-number constraint
    if requirements.f_number is not None:
        operands["ISFN"] = {"target": requirements.f_number, "weight": 0.8}

    # Distortion control
    if requirements.distortion_limit is not None:
        operands["DIMX"] = {"target": requirements.distortion_limit, "weight": 0.6}

    # Chief Ray Angle constraint
    if requirements.cra_max is not None:
        operands["RAID"] = {"target": requirements.cra_max, "weight": 0.5}

    if requirements.mtf_target is not None:
        operands.update(_build_mtf_target_operands(requirements))

    # TTL constraint
    if requirements.ttl_max is not None:
        operands["TOTR"] = {"target": requirements.ttl_max, "weight": 0.4}

    # Form-specific additions
    if lens_form in ("inverted_telephoto", "wide_angle"):
        operands["FCUR"] = {"target": 0, "weight": 0.3}
    elif lens_form == "telephoto":
        operands["LACL"] = {"target": 0, "weight": 0.4}

    criterion = (
        "contrast"
        if requirements.mtf_target is not None
        or _should_prioritize_contrast(requirements, lens_form)
        else "spot"
    )
    default_image_quality: dict[str, Any] = {
        "criterion": criterion,
        "optimization_type": "rms",
        "reference": "centroid",
        "rings": 4,
        "arms": 6,
        "grid_size": 6,
        "overall_weight": 1.0,
        "start_at": 1,
        "use_air_boundary_values": True,
        "air_min": 0.05,
        "air_edge_thickness": 0.05,
        "use_glass_boundary_values": True,
        "glass_min": 0.05,
        "glass_edge_thickness": 0.05,
    }
    if requirements.distortion_limit is not None:
        default_image_quality["max_distortion_pct"] = requirements.distortion_limit

    manufacturing_limits = _requirements_manufacturing_limits(requirements)
    if manufacturing_limits:
        from opticcopilot.zemax.manufacturability import (
            build_manufacturing_constraint_operands,
            normalize_manufacturing_limits,
        )

        normalized_limits = normalize_manufacturing_limits(manufacturing_limits)
        default_image_quality["air_min"] = normalized_limits.get(
            "min_air_gap_mm",
            default_image_quality["air_min"],
        )
        default_image_quality["air_edge_thickness"] = normalized_limits.get(
            "min_edge_air_mm",
            default_image_quality["air_edge_thickness"],
        )
        default_image_quality["glass_min"] = normalized_limits.get(
            "min_center_thickness_mm",
            default_image_quality["glass_min"],
        )
        default_image_quality["glass_edge_thickness"] = normalized_limits.get(
            "min_edge_glass_mm",
            default_image_quality["glass_edge_thickness"],
        )
        for item in build_manufacturing_constraint_operands(manufacturing_limits, weight=1.0):
            operands[item["type"]] = {
                "target": item["target"],
                "weight": item["weight"],
                "params": item.get("params", {}),
            }

    # Incorporate memory-learned patterns if available
    if memory and memory.get("operand_weights"):
        learned = memory["operand_weights"]
        for name, weight in learned.items():
            if name in operands:
                operands[name]["weight"] = weight

    strategy = select_strategy(requirements)
    return {
        "operands": operands,
        "type": "native_default_image_quality",
        "lens_form": lens_form,
        "use_default_image_quality_merit": True,
        "default_image_quality": default_image_quality,
        "manufacturing_limits": manufacturing_limits,
        "optimization_type": _select_optimization_type(requirements),
        "strategy": strategy,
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
    operands = deepcopy(merit_config.get("operands", {}))
    default_image_quality = deepcopy(merit_config.get("default_image_quality", {}))

    # Map analysis keys to operand names
    metric_to_operand = {
        "mtf": "MTFA",
        "distortion": "DIMX",
        "cra": "RAID",
        "ttl": "TOTR",
    }

    for metric_key, operand_name in metric_to_operand.items():
        if operand_name not in operands:
            if metric_key == "mtf" and default_image_quality:
                actual = analysis_results.get(metric_key)
                target = targets.get(metric_key)
                if (
                    isinstance(actual, (int, float))
                    and isinstance(target, (int, float))
                    and target > 0
                    and actual < target
                ):
                    current_weight = float(default_image_quality.get("overall_weight", 1.0))
                    deviation = abs(actual - target) / abs(target)
                    default_image_quality["overall_weight"] = min(
                        3.0, current_weight * (1 + deviation)
                    )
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

    tuned = dict(merit_config)
    tuned["operands"] = operands
    if default_image_quality:
        tuned["default_image_quality"] = default_image_quality
    return tuned


def _select_optimization_type(req: DesignRequirements) -> str:
    fov = req.fov or 0
    f_number = req.f_number or 5.0
    efl = req.efl or 50
    if f_number <= 2.0 and fov > 40:
        return "mtf_first"
    if efl > 80 or fov > 40:
        return "sequential"
    return "global"


def _should_prioritize_contrast(req: DesignRequirements, lens_form: str = "") -> bool:
    normalized_form = str(lens_form or "").strip().lower().replace("-", "_").replace(" ", "_")
    fov = float(req.fov or 0.0)
    f_number = float(req.f_number or 99.0)
    return normalized_form in {"wide_angle", "inverted_telephoto", "fisheye"} and (
        f_number <= 2.8 or fov >= 80.0
    )


def _requirements_manufacturing_limits(requirements: DesignRequirements) -> dict[str, Any]:
    data = getattr(requirements, "manufacturing_limits", None)
    if data is None:
        data = getattr(requirements, "manufacturing_constraints", None)
    return dict(data) if isinstance(data, dict) else {}


def _build_mtf_target_operands(
    requirements: DesignRequirements,
    frequency: float = 20.0,
) -> dict[str, dict[str, Any]]:
    """Expand a user MTF target into real sagittal/tangential MFE operands.

    v242 accepts MTFT/MTFS operands with Sampling/Wave/Field/Frequency/Grid and
    DataType parameter cells.  When the user specifies fields or wavelengths,
    each listed field/wavelength receives its own target row so edge fields do
    not disappear into an average.  With no explicit wavelengths, Wave=0 keeps
    Zemax's all-wavelength behavior.
    """
    target = float(requirements.mtf_target)
    field_count = len(requirements.field_points) if requirements.field_points else (3 if requirements.fov else 1)
    wave_indices = (
        list(range(1, len(requirements.wavelengths) + 1))
        if requirements.wavelengths
        else [0]
    )

    mtf_operands: dict[str, dict[str, Any]] = {}
    for field_idx in range(1, field_count + 1):
        for wave_idx in wave_indices:
            for operand_type in ("MTFT", "MTFS"):
                key = f"{operand_type}_F{field_idx}_W{wave_idx}"
                mtf_operands[key] = {
                    "type": operand_type,
                    "target": target,
                    "weight": 0.6,
                    "params": {
                        "Sampling": 1,
                        "Wave": wave_idx,
                        "Field": field_idx,
                        "Frequency": float(frequency),
                        "Grid": 0,
                        "DataType": 0,
                    },
                }
    return mtf_operands


def select_strategy(requirements: DesignRequirements) -> dict[str, Any]:
    """Select the optimal optimization strategy based on requirements."""
    strategies = {
        "mtf_first": {
            "name": "MTF First",
            "optimization_type": "mtf_first",
            "phase_order": ["global", "hammer", "local"],
            "timeouts": {"global": 30, "hammer": 30},
            "phases": [
                {"name": "optimize_mtf", "target": "MTF", "iterations": 10},
                {"name": "add_distortion", "target": "distortion", "iterations": 5},
                {"name": "add_cra", "target": "CRA", "iterations": 5},
            ],
            "description": "Prioritize resolution before controlling field-dependent aberrations",
        },
        "balanced": {
            "name": "Balanced",
            "optimization_type": "global",
            "phase_order": ["global", "hammer", "local"],
            "timeouts": {"global": 20, "hammer": 20},
            "phases": [
                {"name": "all_operands", "target": "all", "iterations": 20},
            ],
            "description": "Optimize all operands simultaneously for well-rounded performance",
        },
        "sequential": {
            "name": "Sequential",
            "optimization_type": "sequential",
            "phase_order": ["global", "hammer", "local"],
            "timeouts": {"global": 40, "hammer": 30},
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
