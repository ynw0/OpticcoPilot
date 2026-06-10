"""Manufacturability constraints backed by real ZOS-API data."""

from __future__ import annotations

import math
from typing import Any

from opticcopilot.core.logging_config import get_logger
from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.merit import _resolve_operand_type, _set_operand_param, add_operand
from opticcopilot.zemax.utils import _unwrap_system

logger = get_logger(__name__)


MANUFACTURING_LIMIT_ALIASES: dict[str, tuple[str, ...]] = {
    "min_edge_thickness_mm": ("min_edge_glass_mm", "min_edge_air_mm"),
    "minimum_edge_thickness_mm": ("min_edge_glass_mm", "min_edge_air_mm"),
    "min_glass_edge_thickness_mm": ("min_edge_glass_mm",),
    "min_air_edge_thickness_mm": ("min_edge_air_mm",),
    "min_center_glass_mm": ("min_center_thickness_mm",),
    "minimum_center_glass_mm": ("min_center_thickness_mm",),
    "max_center_glass_mm": ("max_center_thickness_mm",),
    "maximum_center_glass_mm": ("max_center_thickness_mm",),
    "min_air_center_mm": ("min_air_gap_mm",),
    "minimum_air_center_mm": ("min_air_gap_mm",),
}

CONSTRAINT_OPERANDS: dict[str, tuple[str, str]] = {
    "min_center_thickness_mm": ("MNCG", "Minimum glass center thickness"),
    "max_center_thickness_mm": ("MXCG", "Maximum glass center thickness"),
    "min_air_gap_mm": ("MNCA", "Minimum air center thickness"),
    "min_edge_air_mm": ("MNEA", "Minimum air edge thickness"),
    "min_edge_glass_mm": ("MNEG", "Minimum glass edge thickness"),
}


def normalize_manufacturing_limits(raw: dict[str, Any] | None = None) -> dict[str, float]:
    """Validate explicitly supplied manufacturing limits without defaults."""
    limits: dict[str, float] = {}
    for key, value in _expand_manufacturing_limit_aliases(raw or {}).items():
        if value in (None, ""):
            continue
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise ZemaxSystemError(f"Manufacturing limit {key!r} is not numeric: {value!r}") from exc
        if not math.isfinite(number) or number < 0:
            raise ZemaxSystemError(f"Manufacturing limit {key!r} must be finite and non-negative")
        limits[str(key)] = number
    return limits


def explicit_manufacturing_limit_keys(raw: dict[str, Any] | None = None) -> set[str]:
    """Return canonical limit keys explicitly supplied by the user/request."""
    return set(_expand_manufacturing_limit_aliases(raw or {}).keys())


def _expand_manufacturing_limit_aliases(raw: dict[str, Any]) -> dict[str, Any]:
    expanded: dict[str, Any] = {}
    for key, value in raw.items():
        canonical_key = str(key)
        targets = MANUFACTURING_LIMIT_ALIASES.get(canonical_key, (canonical_key,))
        for target in targets:
            expanded[target] = value
    return expanded


def build_manufacturing_constraint_operands(
    raw_limits: dict[str, Any] | None = None,
    weight: float = 1.0,
) -> list[dict[str, Any]]:
    """Build MFE operand specs for hard manufacturability boundaries."""
    limits = normalize_manufacturing_limits(raw_limits)
    operands: list[dict[str, Any]] = []
    for key, (operand_type, description) in CONSTRAINT_OPERANDS.items():
        if key not in limits:
            continue
        operands.append(
            {
                "type": operand_type,
                "target": limits[key],
                "weight": weight,
                "params": {},
                "description": description,
            }
        )
    return operands


def apply_manufacturing_constraints(
    system: Any,
    raw_limits: dict[str, Any] | None = None,
    weight: float = 1.0,
) -> dict[str, Any]:
    """Add real manufacturability operands to the active Zemax MFE."""
    operands = build_manufacturing_constraint_operands(raw_limits, weight=weight)
    added: list[str] = []
    for operand in operands:
        add_operand(
            system,
            operand["type"],
            operand["target"],
            operand["weight"],
            **operand.get("params", {}),
        )
        added.append(operand["type"])
    return {"added_operands": added, "count": len(added)}


def validate_manufacturability(
    system: Any,
    raw_limits: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate real LDE geometry and ZOS-API boundary operands.

    This returns failures explicitly.  Edge-thickness checks are evaluated with
    real MFE operands when OpticStudio exposes the corresponding operand type.
    """
    limits = normalize_manufacturing_limits(raw_limits)
    if not limits:
        return {
            "passed": True,
            "skipped": True,
            "reason": "No user-confirmed manufacturing limits were supplied.",
            "limits": {},
            "surface_count": 0,
            "surfaces": [],
            "operand_evidence": [],
            "violations": [],
        }
    explicit_keys = explicit_manufacturing_limit_keys(raw_limits)
    sys = _unwrap_system(system)
    surfaces = _read_surface_geometry(sys)
    violations = _validate_surface_geometry(surfaces, limits)
    operand_evidence: list[dict[str, Any]] = []

    for key, (operand_type, description) in CONSTRAINT_OPERANDS.items():
        if key not in limits:
            continue
        try:
            target = limits[key]
            value = _evaluate_boundary_operand(sys, operand_type, target)
        except Exception as exc:
            evidence = {
                "operand": operand_type,
                "description": description,
                "status": "unavailable",
                "error": str(exc),
                "explicit": key in explicit_keys,
            }
            operand_evidence.append(evidence)
            if key in explicit_keys:
                violations.append(evidence)
            continue
        invalid = not math.isfinite(value)
        if operand_type.startswith("MN"):
            invalid = invalid or value < target
        elif operand_type.startswith("MX"):
            invalid = invalid or value > target
        evidence = {
            "operand": operand_type,
            "description": description,
            "value": value,
            "target": target,
            "status": "violation" if invalid else "ok",
            "explicit": key in explicit_keys,
        }
        operand_evidence.append(evidence)
        if invalid:
            violations.append(evidence)

    return {
        "passed": not violations,
        "limits": limits,
        "surface_count": len(surfaces),
        "surfaces": surfaces,
        "operand_evidence": operand_evidence,
        "violations": violations,
    }


def _read_surface_geometry(sys: Any) -> list[dict[str, Any]]:
    if not hasattr(sys, "LDE"):
        raise ZemaxSystemError("System has no real LDE")
    lde = sys.LDE
    rows: list[dict[str, Any]] = []
    for index in range(1, int(getattr(lde, "NumberOfSurfaces", 0)) - 1):
        surface = lde.GetSurfaceAt(index)
        rows.append(
            {
                "surface": index,
                "radius": _safe_float(getattr(surface, "Radius", None)),
                "thickness": _safe_float(getattr(surface, "Thickness", None)),
                "semi_diameter": _safe_float(getattr(surface, "SemiDiameter", None)),
                "glass": str(getattr(surface, "Material", "") or getattr(surface, "Glass", "") or ""),
            }
        )
    if not rows:
        raise ZemaxSystemError("No real sequential LDE surfaces found for manufacturability")
    return rows


def _validate_surface_geometry(
    surfaces: list[dict[str, Any]],
    limits: dict[str, float],
) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    min_radius = limits.get("min_radius_abs_mm")
    min_ct = limits.get("min_center_thickness_mm")
    min_air = limits.get("min_air_gap_mm")
    max_ct = limits.get("max_center_thickness_mm")
    for surface in surfaces:
        radius = surface.get("radius")
        if (
            min_radius is not None
            and radius is not None
            and math.isfinite(radius)
            and abs(radius) > 0
            and abs(radius) < min_radius
        ):
            violations.append(
                {
                    "source": "LDE",
                    "surface": surface["surface"],
                    "metric": "radius_abs_mm",
                    "value": abs(radius),
                    "limit": min_radius,
                }
            )
        thickness = surface.get("thickness")
        if thickness is None or not math.isfinite(thickness):
            continue
        has_glass = bool(str(surface.get("glass") or "").strip())
        if has_glass and min_ct is not None and thickness < min_ct:
            violations.append(
                {
                    "source": "LDE",
                    "surface": surface["surface"],
                    "metric": "center_thickness_mm",
                    "value": thickness,
                    "limit": min_ct,
                }
            )
        if has_glass and max_ct is not None and thickness > max_ct:
            violations.append(
                {
                    "source": "LDE",
                    "surface": surface["surface"],
                    "metric": "center_thickness_mm",
                    "value": thickness,
                    "limit": max_ct,
                }
            )
        if not has_glass and min_air is not None and thickness < min_air:
            violations.append(
                {
                    "source": "LDE",
                    "surface": surface["surface"],
                    "metric": "air_gap_mm",
                    "value": thickness,
                    "limit": min_air,
                }
            )
    return violations


def _evaluate_boundary_operand(sys: Any, operand_type: str, target: float) -> float:
    try:
        import ZOSAPI  # type: ignore[import-not-found]
    except ImportError as exc:
        raise ZemaxSystemError("ZOS-API (pythonnet) is not available") from exc
    mfe = getattr(sys, "MFE", None)
    if mfe is None:
        raise ZemaxSystemError("System has no real MFE")
    before = int(getattr(mfe, "NumberOfOperands", 0))
    operand = mfe.AddOperand()
    try:
        operand.ChangeType(_resolve_operand_type(ZOSAPI, operand_type))
        operand.Target = float(target)
        operand.Weight = 0.0
        if hasattr(mfe, "CalculateMeritFunction"):
            mfe.CalculateMeritFunction()
        value = _safe_float(getattr(operand, "Value", None))
        if value is None:
            raise ZemaxSystemError(f"{operand_type} returned no numeric value")
        return value
    finally:
        _remove_added_operands(mfe, before)


def _remove_added_operands(mfe: Any, before: int) -> None:
    current = int(getattr(mfe, "NumberOfOperands", 0))
    if current <= before:
        return
    count = current - before
    if hasattr(mfe, "RemoveOperandsAt"):
        mfe.RemoveOperandsAt(before + 1, count)
        return
    if hasattr(mfe, "RemoveOperandAt"):
        for row in range(current, before, -1):
            mfe.RemoveOperandAt(row)


def _safe_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isfinite(number):
        return number
    return None
