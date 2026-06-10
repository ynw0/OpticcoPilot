"""Aspheric surface optimization through real ZOS-API."""

from __future__ import annotations

import math
import tempfile
from pathlib import Path
from typing import Any

from opticcopilot.core.logging_config import get_logger
from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.utils import _unwrap_system

logger = get_logger(__name__)


def find_best_asphere_surface(system: Any) -> int:
    """Return the highest-ranked real LDE surface for aspherization."""
    candidates = find_best_asphere_surfaces(system, max_surfaces=1)
    if not candidates:
        raise ZemaxSystemError("No valid real LDE surface is available for aspherization")
    return int(candidates[0]["surface"])


def find_best_asphere_surfaces(system: Any, max_surfaces: int = 3) -> list[dict[str, Any]]:
    """Rank real sequential surfaces by semi-diameter and eligibility."""
    sys = _unwrap_system(system)
    if not hasattr(sys, "LDE"):
        raise ZemaxSystemError("System has no real LDE")
    lde = sys.LDE
    rows: list[dict[str, Any]] = []
    for index in range(1, int(getattr(lde, "NumberOfSurfaces", 0)) - 1):
        try:
            surface = lde.GetSurfaceAt(index)
            semi_diameter = _finite_float(getattr(surface, "SemiDiameter", None))
            thickness = _finite_float(getattr(surface, "Thickness", None))
        except Exception as exc:
            rows.append({"surface": index, "eligible": False, "error": str(exc)})
            continue
        if semi_diameter is None or semi_diameter <= 0:
            rows.append(
                {
                    "surface": index,
                    "eligible": False,
                    "reason": "missing finite SemiDiameter",
                }
            )
            continue
        rows.append(
            {
                "surface": index,
                "eligible": True,
                "semi_diameter": semi_diameter,
                "thickness": thickness,
                "score": semi_diameter,
            }
        )
    eligible = [row for row in rows if row.get("eligible")]
    eligible.sort(key=lambda item: float(item["score"]), reverse=True)
    return eligible[: max(1, int(max_surfaces))]


def make_aspheric(
    system: Any,
    surface: int,
    conic: float = 0.0,
    max_order: int = 8,
) -> bool:
    """Enable an even-asphere surface and make real coefficient cells variable."""
    sys = _unwrap_system(system)
    try:
        surf = sys.LDE.GetSurfaceAt(int(surface))
        surf.SurfaceType = 3
        surf.Conic = float(conic)
        made_variable: list[int] = []
        for order in (4, 6, 8, 10, 12, 14, 16):
            if order > int(max_order):
                continue
            cell_index = 13 + (order - 4) // 2
            cell = surf.GetCellAt(cell_index)
            cell.MakeSolveVariable()
            made_variable.append(order)
        if not made_variable:
            raise ZemaxSystemError(f"No asphere coefficient cells were made variable on surface {surface}")
        logger.info(
            "asphere_enabled",
            surface=surface,
            max_order=max_order,
            variable_orders=made_variable,
        )
        return True
    except Exception as exc:
        logger.warning("make_aspheric_failed", surface=surface, error=str(exc))
        return False


def optimize_aspheres(system: Any, max_surfaces: int = 3, timeout: int = 20) -> dict[str, Any]:
    """Add selected aspheres, run real Hammer optimization, validate and read back."""
    from opticcopilot.zemax.merit import get_merit_function_value
    from opticcopilot.zemax.optimizer import run_hammer_optimization

    sys = _unwrap_system(system)
    rollback_path = _save_rollback(sys)
    initial = get_merit_function_value(sys)
    if not _valid_merit(initial):
        return {
            "success": False,
            "error": f"Initial Zemax merit is invalid for asphere optimization: {initial}",
            "initial_merit": initial,
            "rollback_path": str(rollback_path) if rollback_path else None,
        }

    try:
        candidates = find_best_asphere_surfaces(sys, max_surfaces=max_surfaces)
    except Exception as exc:
        return {
            "success": False,
            "error": str(exc),
            "initial_merit": initial,
            "rollback_path": str(rollback_path) if rollback_path else None,
        }
    if not candidates:
        return {
            "success": False,
            "error": "No eligible real LDE surfaces for aspherization",
            "initial_merit": initial,
            "rollback_path": str(rollback_path) if rollback_path else None,
        }

    applied: list[int] = []
    failures: list[dict[str, Any]] = []
    for candidate in candidates:
        surface = int(candidate["surface"])
        if make_aspheric(sys, surface):
            applied.append(surface)
        else:
            failures.append({"surface": surface, "error": "make_aspheric returned False"})

    if not applied:
        _restore_rollback(sys, rollback_path)
        return {
            "success": False,
            "error": "No selected surface could be converted to a real asphere",
            "initial_merit": initial,
            "candidate_surfaces": candidates,
            "failures": failures,
            "rollback_path": str(rollback_path) if rollback_path else None,
        }

    tool_result = run_hammer_optimization(sys, timeout_seconds=int(timeout))
    if not getattr(tool_result, "success", False) or not getattr(tool_result, "data", None):
        _restore_rollback(sys, rollback_path)
        return {
            "success": False,
            "error": getattr(tool_result, "error", None) or "Hammer optimization failed",
            "initial_merit": initial,
            "aspherized_surfaces": applied,
            "rollback_path": str(rollback_path) if rollback_path else None,
        }

    final = get_merit_function_value(sys)
    if not _valid_merit(final) or float(final) >= float(initial):
        _restore_rollback(sys, rollback_path)
        return {
            "success": False,
            "error": f"Asphere optimization did not improve valid merit ({initial} -> {final}); restored prior state",
            "initial_merit": initial,
            "final_merit": final,
            "aspherized_surfaces": applied,
            "optimizer": _tool_data(tool_result.data),
            "rollback_path": str(rollback_path) if rollback_path else None,
        }

    return {
        "success": True,
        "initial_merit": initial,
        "final_merit": final,
        "improvement": float(initial) - float(final),
        "improved": True,
        "aspherized_surfaces": applied,
        "candidate_surfaces": candidates,
        "failures": failures,
        "optimizer": _tool_data(tool_result.data),
        "asphere_readback": read_asphere_data(sys, applied),
        "rollback_path": str(rollback_path) if rollback_path else None,
    }


def read_asphere_data(system: Any, surfaces: list[int]) -> list[dict[str, Any]]:
    """Read back real conic/asphere coefficients from the LDE."""
    sys = _unwrap_system(system)
    rows: list[dict[str, Any]] = []
    for surface in surfaces:
        surf = sys.LDE.GetSurfaceAt(int(surface))
        coeffs: dict[str, float] = {}
        for order in (4, 6, 8, 10, 12, 14, 16):
            cell_index = 13 + (order - 4) // 2
            try:
                value = _finite_float(getattr(surf.GetCellAt(cell_index), "DoubleValue", None))
            except Exception:
                value = None
            if value is not None:
                coeffs[f"A{order}"] = value
        rows.append(
            {
                "surface": int(surface),
                "surface_type": str(getattr(surf, "SurfaceType", "")),
                "conic": _finite_float(getattr(surf, "Conic", None)),
                "coefficients": coeffs,
            }
        )
    return rows


def remove_asphere(system: Any, surface: int) -> bool:
    """Revert a surface back to Standard."""
    sys = _unwrap_system(system)
    try:
        surf = sys.LDE.GetSurfaceAt(int(surface))
        surf.SurfaceType = 0
        return True
    except Exception as exc:
        logger.warning("remove_asphere_failed", surface=surface, error=str(exc))
        return False


def set_conic_optimize(system: Any, surface: int) -> bool:
    """Set conic constant as a real variable."""
    sys = _unwrap_system(system)
    try:
        surf = sys.LDE.GetSurfaceAt(int(surface))
        surf.SurfaceType = 1
        surf.ConicCell.MakeSolveVariable()
        logger.info("conic_variable_enabled", surface=surface)
        return True
    except Exception as exc:
        logger.warning("set_conic_variable_failed", surface=surface, error=str(exc))
        return False


def _save_rollback(sys: Any) -> Path | None:
    try:
        path = Path(tempfile.mkdtemp(prefix="opticcopilot_asphere_")) / "rollback.zmx"
        sys.SaveAs(str(path))
        return path
    except Exception as exc:
        logger.warning("asphere_rollback_save_failed", error=str(exc))
        return None


def _restore_rollback(sys: Any, path: Path | None) -> None:
    if path is None:
        return
    try:
        sys.LoadFile(str(path), False)
    except Exception as exc:
        logger.warning("asphere_rollback_restore_failed", path=str(path), error=str(exc))


def _valid_merit(value: Any) -> bool:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(number) and abs(number) < 9e8


def _finite_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isfinite(number):
        return number
    return None


def _tool_data(data: Any) -> dict[str, Any]:
    if hasattr(data, "model_dump"):
        return data.model_dump(mode="json")
    if hasattr(data, "__dict__"):
        return dict(data.__dict__)
    return {"value": str(data)}
