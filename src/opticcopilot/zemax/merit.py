"""Merit Function Builder for Zemax optical systems."""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from opticcopilot.core.logging_config import get_logger
from opticcopilot.core.types import MeritFunctionConfig
from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.merit_templates import load_merit_template
from opticcopilot.zemax.utils import _unwrap_system

if TYPE_CHECKING:
    from opticcopilot.core.protocols import ZemaxSystemProtocol

logger = get_logger(__name__)

_CONSTRAINT_OPERAND_MAP: dict[str, str] = {
    "efl": "EFFL",
    "f_number": "ISFN",
    "f-number": "ISFN",
    "fno": "ISFN",
    "ttl": "TOTR",
    "bfl": "CTGT",
    "mtf": "MTFT",
    "rms_spot": "RSCE",
    "rms spot": "RSCE",
    "distortion": "DIMX",
    "cra": "RAID",
    "field_curvature": "FCUR",
    "field curvature": "FCUR",
    "chief_ray_height": "REAY",
    "chief ray height": "REAY",
    "glass": "CTGT",
    "spherical": "SPHA",
    "coma": "COMA",
    "astigmatism": "ASTI",
    "field_curv_sagittal": "FCGS",
    "field_curv_tangential": "FCGT",
    "axial_color": "AXCL",
    "axial chromatic": "AXCL",
    "longitudinal_color": "AXCL",
    "longitudinal chromatic": "AXCL",
    "lateral_color": "LACL",
    "lateral color": "LACL",
    "transverse_chromatic": "LACL",
    "magnification_chromatic": "LACL",
    "wavefront": "RWRE",
    "wavefront_rms": "RWRE",
    "rms_wavefront": "RWRE",
    "rms_wfe": "RWRE",
    "max_center_glass": "MXCG",
    "maximum_center_glass": "MXCG",
    "min_center_glass": "MNCG",
    "minimum_center_glass": "MNCG",
    "max_edge_glass": "MXEG",
    "maximum_edge_glass": "MXEG",
    "min_edge_glass": "MNEG",
    "minimum_edge_glass": "MNEG",
    "max_edge_air": "MXEA",
    "maximum_edge_air": "MXEA",
    "min_edge_air": "MNEA",
    "minimum_edge_air": "MNEA",
    "min_edge_thickness": "MNET",
    "minimum_edge_thickness": "MNET",
    "max_edge_thickness": "MXET",
    "maximum_edge_thickness": "MXET",
    "min_center_air": "MNCA",
    "minimum_center_air": "MNCA",
    "max_center_air": "MXCA",
    "maximum_center_air": "MXCA",
}


def _has_real_mfe(sys: Any) -> bool:
    """Check whether *sys* exposes the ZOS-API Merit Function Editor."""
    return hasattr(sys, "MFE") and hasattr(sys.MFE, "NumberOfOperands")


def _resolve_operand_type(zosapi: Any, operand_type: str) -> Any:
    """Resolve a merit operand mnemonic to the ZOS-API enum value."""
    try:
        operand_enum = zosapi.Editors.MFE.MeritOperandType
        return getattr(operand_enum, operand_type)
    except Exception as exc:
        raise ZemaxSystemError(f"Unsupported merit operand type: {operand_type}") from exc


def _set_operand_param(operand: Any, param_name: str, param_value: Any) -> None:
    """Set an operand parameter on real ZOS-API or test doubles."""
    if hasattr(operand, param_name):
        setattr(operand, param_name, param_value)
        return

    # Real MFE operands expose parameter columns through cells rather than
    # Python attributes. Prefer header lookup so v242 localized headers such
    # Chinese Zemax labels such as wave, field, and frequency still receive real parameter values.
    normalized = param_name.lower().replace("_", "")
    cell_index = _find_operand_cell_index(operand, normalized)
    if cell_index is None:
        cell_index = _parse_numeric_cell_index(normalized)

    if cell_index is None or not hasattr(operand, "GetCellAt"):
        return

    cell = operand.GetCellAt(cell_index)
    if isinstance(param_value, int):
        cell.IntegerValue = param_value
    else:
        cell.DoubleValue = float(param_value)


def _parse_numeric_cell_index(normalized: str) -> int | None:
    """Accept Param1/Par1/P1/1-style names when present."""
    prefixes = ("param", "par", "p")
    if normalized.isdigit():
        return int(normalized)
    for prefix in prefixes:
        if normalized.startswith(prefix) and normalized[len(prefix) :].isdigit():
            return int(normalized[len(prefix) :])
    return None


_PARAM_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "ring": ("ring", "\u73af"),
    "sampling": ("sampling", "\u91c7\u6837"),
    "sample": ("sampling", "\u91c7\u6837"),
    "wave": ("wave", "\u6ce2"),
    "wavelength": ("wave", "\u6ce2"),
    "field": ("field", "\u89c6\u573a"),
    "hx": ("hx",),
    "hy": ("hy",),
    "frequency": ("frequency", "freq", "\u9891\u7387"),
    "freq": ("frequency", "freq", "\u9891\u7387"),
    "grid": ("grid", "\u7f51\u683c"),
    "datatype": ("data type", "datatype", "\u6570\u636e\u7c7b\u578b"),
    "data": ("data type", "datatype", "\u6570\u636e\u7c7b\u578b"),
    "absolute": ("absolute", "\u7edd\u5bf9"),
    "surface": ("surface", "surf", "\u9762"),
    "surf": ("surface", "surf", "\u9762"),
    "surf1": ("surface 1", "surf1", "\u97621"),
    "surface1": ("surface 1", "surf1", "\u97621"),
    "surf2": ("surface 2", "surf2", "\u97622"),
    "surface2": ("surface 2", "surf2", "\u97622"),
    "area": ("area", "\u533a\u57df"),
    "mode": ("mode", "\u6a21\u5f0f"),
    "px": ("px",),
    "py": ("py",),
}


def _find_operand_cell_index(operand: Any, normalized_param: str) -> int | None:
    """Find a ZOS-API MFE parameter cell by localized header text."""
    aliases = _PARAM_HEADER_ALIASES.get(normalized_param)
    if not aliases or not hasattr(operand, "GetCellAt"):
        return None

    for idx in range(2, 10):
        try:
            cell = operand.GetCellAt(idx)
            header = str(getattr(cell, "Header", "") or "").strip().lower()
        except Exception:
            continue
        if not header:
            continue
        for alias in aliases:
            if header == alias.lower() or header.replace(" ", "") == alias.lower().replace(" ", ""):
                return idx
    return None


def build_merit_function(
    system: ZemaxSystemProtocol,
    template_name: str | dict[str, Any],
    constraints: dict[str, Any] | None = None,
    write_diagnostics: bool = True,
) -> MeritFunctionConfig:
    """Load a JSON template and create a ZOS-API merit function.

    Args:
        system: Optical system interface (or connection wrapper).
        template_name: Name of the template file (without ``.json`` extension),
            or a generated merit configuration dict with an ``operands`` key.
        constraints: Optional dict of constraint overrides.
            Supported keys include ``efl``, ``f_number`` / ``f-number`` / ``fno``,
            ``ttl``, ``bfl``, ``mtf``, ``rms_spot`` / ``rms spot``,
            ``distortion``, ``cra``, ``field_curvature`` / ``field curvature``,
            ``chief_ray_height`` / ``chief ray height``, ``glass``.

    Returns:
        MeritFunctionConfig with the built merit function specification.

    Raises:
        ZemaxSystemError: If the template cannot be loaded or applied.
    """
    constraints = constraints or {}

    template_label = (
        template_name.get("type", "generated_config")
        if isinstance(template_name, dict)
        else template_name
    )
    use_default_image_quality = False
    default_image_quality_settings: dict[str, Any] = {}
    if isinstance(template_name, dict):
        operands = _normalize_merit_operands(template_name.get("operands", []))
        use_default_image_quality = bool(
            template_name.get("use_default_image_quality_merit")
        )
        default_image_quality_settings = dict(
            template_name.get("default_image_quality", {})
        )
    else:
        try:
            template = load_merit_template(template_name)
        except FileNotFoundError as exc:
            logger.error("Merit template not found", template=template_name, error=str(exc))
            raise ZemaxSystemError(f"Merit template not found: {template_name}") from exc
        except Exception as exc:
            logger.error("Failed to load merit template", template=template_name, error=str(exc))
            raise ZemaxSystemError(f"Failed to load merit template '{template_name}': {exc}") from exc

        operands = _normalize_merit_operands(template.get("operands", []))

    # Apply constraint overrides
    for key, value in constraints.items():
        _apply_constraint(operands, key, value)

    config = MeritFunctionConfig(
        operands=operands,
        targets={i: op.get("target", 0.0) for i, op in enumerate(operands)},
        weights={i: op.get("weight", 1.0) for i, op in enumerate(operands)},
    )

    sys = _unwrap_system(system)
    if _has_real_mfe(sys):
        logger.info("Applying merit function to ZOS-API system", template=template_label)
        try:
            clear_merit_function(system)
            if use_default_image_quality:
                wizard_count = build_default_image_quality_merit(
                    system,
                    write_diagnostics=write_diagnostics,
                    **default_image_quality_settings,
                )
                if wizard_count <= 0:
                    raise ZemaxSystemError(
                        "Optimization Wizard returned no image-quality operands"
                    )
                # Insert explicit user constraints above the wizard-generated
                # image quality merit, preserving their declared order.
                for op in reversed(operands):
                    add_operand(
                        system,
                        op["type"],
                        op.get("target", 0.0),
                        op.get("weight", 1.0),
                        insert_at=1,
                        **op.get("params", {}),
                    )
            else:
                for index, op in enumerate(operands):
                    add_operand(
                        system,
                        op["type"],
                        op.get("target", 0.0),
                        op.get("weight", 1.0),
                        reuse_blank_row=(index == 0),
                        **op.get("params", {}),
                    )
            logger.info("Merit function applied", operand_count=len(operands))
        except Exception as exc:
            logger.error("Failed to apply merit function", error=str(exc))
            raise ZemaxSystemError(f"Failed to apply merit function: {exc}") from exc
    else:
        logger.debug(
            "No ZOS-API MFE detected; returning config only",
            template=template_label,
        )

    return config


def _normalize_merit_operands(operands: Any) -> list[dict[str, Any]]:
    """Normalize template/list/dict operand specifications into MFE rows."""
    if isinstance(operands, dict):
        normalized = []
        for operand_key, spec in operands.items():
            if isinstance(spec, dict):
                operand_type = str(spec.get("type") or operand_key)
                normalized.append({
                    "type": operand_type,
                    "target": float(spec.get("target", 0.0)),
                    "weight": float(spec.get("weight", 1.0)),
                    "params": dict(spec.get("params", {})),
                })
            else:
                normalized.append({
                    "type": str(operand_key),
                    "target": float(spec),
                    "weight": 1.0,
                    "params": {},
                })
        return normalized
    if isinstance(operands, list):
        return [dict(op) for op in operands]
    raise ZemaxSystemError("Merit configuration must contain list or dict operands")


def _apply_constraint(operands: list[dict[str, Any]], key: str, value: Any) -> None:
    """Apply a constraint override to the operand list."""
    normalized = key.lower()
    operand_type = _CONSTRAINT_OPERAND_MAP.get(normalized)

    if operand_type is None:
        logger.warning("Unknown constraint key", key=key)
        return

    # Update existing operand of this type, or append a new one.
    for op in operands:
        if op.get("type") == operand_type:
            op["target"] = float(value)
            found = True
            break
    else:
        found = False

    if not found:
        operands.append(
            {
                "type": operand_type,
                "target": float(value),
                "weight": 1.0,
                "params": {},
            }
        )


def add_operand(
    system: ZemaxSystemProtocol,
    operand_type: str,
    target: float,
    weight: float,
    reuse_blank_row: bool = False,
    insert_at: int | None = None,
    **params: Any,
) -> None:
    """Add a single operand to the system's merit function.

    Args:
        system: Optical system interface (or connection wrapper).
        operand_type: Zemax merit function operand type (e.g. ``EFFL``).
        target: Target value for the operand.
        weight: Weight for the operand in the merit function.
        **params: Additional operand parameters.

    Raises:
        ZemaxSystemError: If the operand cannot be added.
    """
    sys = _unwrap_system(system)
    try:
        import ZOSAPI  # type: ignore[import-not-found]  # noqa: F401
    except ImportError as exc:
        raise ZemaxSystemError("ZOS-API (pythonnet) is not available") from exc

    try:
        mfe = sys.MFE
        operand = None
        if insert_at is not None and hasattr(mfe, "InsertNewOperandAt"):
            operand = mfe.InsertNewOperandAt(int(insert_at))
        elif reuse_blank_row and int(getattr(mfe, "NumberOfOperands", 0)) == 1:
            candidate = mfe.GetOperandAt(1)
            type_text = str(getattr(candidate, "Type", "")).upper()
            if "BLNK" in type_text:
                operand = candidate
        if operand is None:
            operand = mfe.AddOperand()
        operand.ChangeType(_resolve_operand_type(ZOSAPI, operand_type))
        operand.Target = target
        operand.Weight = weight

        for param_name, param_value in params.items():
            _set_operand_param(operand, param_name, param_value)

        logger.debug("Added operand via ZOS-API", type=operand_type, target=target)
    except Exception as exc:
        logger.error("Failed to add operand", type=operand_type, error=str(exc))
        raise ZemaxSystemError(f"Failed to add operand {operand_type}: {exc}") from exc


def build_default_image_quality_merit(
    system: ZemaxSystemProtocol,
    criterion: str = "spot",
    optimization_type: str = "rms",
    reference: str = "centroid",
    rings: int = 4,
    arms: int = 6,
    grid_size: int = 6,
    overall_weight: float = 1.0,
    start_at: int = 1,
    use_air_boundary_values: bool = True,
    air_min: float = 0.05,
    air_max: float = 1000.0,
    air_edge_thickness: float = 0.05,
    use_glass_boundary_values: bool = True,
    glass_min: float = 0.05,
    glass_max: float = 1000.0,
    glass_edge_thickness: float = 0.05,
    max_distortion_pct: float | None = None,
    write_diagnostics: bool = True,
) -> int:
    """Build Zemax's real default image-quality merit with SEQOptimizationWizard2.

    This mirrors the professional OpticStudio workflow: let the native wizard
    generate the many ray/wavefront operands, then add explicit system
    constraints separately.
    """
    sys = _unwrap_system(system)
    try:
        import ZOSAPI  # type: ignore[import-not-found]
    except ImportError as exc:
        raise ZemaxSystemError("ZOS-API (pythonnet) is not available") from exc

    try:
        mfe = sys.MFE
        wizard = getattr(mfe, "SEQOptimizationWizard2", None)
        if wizard is None:
            raise ZemaxSystemError("MFE.SEQOptimizationWizard2 is not available")
        if hasattr(wizard, "ResetSettings"):
            wizard.ResetSettings()

        wizard.Criterion = _wizard_enum(
            ZOSAPI.Wizards.CriterionTypes,
            criterion,
            {"spot": "Spot", "wavefront": "Wavefront", "contrast": "Contrast", "angular": "Angular"},
        )
        wizard.Type = _wizard_enum(
            ZOSAPI.Wizards.OptimizationTypes,
            optimization_type,
            {"rms": "RMS", "ptv": "PTV"},
        )
        wizard.Reference = _wizard_enum(
            ZOSAPI.Wizards.ReferenceTypes,
            reference,
            {"centroid": "Centroid", "chief_ray": "ChiefRay", "chiefray": "ChiefRay", "unreferenced": "Unreferenced"},
        )
        wizard.UseGaussianQuadrature = True
        wizard.UseRectangularArray = False
        wizard.Rings = int(rings)
        wizard.Arms = _wizard_enum(
            ZOSAPI.Wizards.PupilArmsCount,
            f"arms_{int(arms)}",
            {"arms_6": "Arms_6", "arms_8": "Arms_8", "arms_10": "Arms_10", "arms_12": "Arms_12"},
        )
        wizard.GridSizeNxN = int(grid_size)
        wizard.StartAt = int(start_at)
        wizard.OverallWeight = float(overall_weight)
        wizard.UseAllFields = True
        wizard.UseAllConfigurations = True
        wizard.AssumeAxialSymmetry = False
        wizard.IgnoreLateralColor = False
        wizard.AddFavoriteOperands = False

        wizard.UseAirBoundaryValues = bool(use_air_boundary_values)
        wizard.AirMin = float(air_min)
        wizard.AirMax = float(air_max)
        wizard.AirEdgeThickness = float(air_edge_thickness)
        wizard.UseGlassBoundaryValues = bool(use_glass_boundary_values)
        wizard.GlassMin = float(glass_min)
        wizard.GlassMax = float(glass_max)
        wizard.GlassEdgeThickness = float(glass_edge_thickness)

        if max_distortion_pct is not None:
            wizard.UseMaximumDistortion = True
            wizard.MaxDistortionPct = float(max_distortion_pct)

        before = int(getattr(mfe, "NumberOfOperands", 0))
        wizard.Apply()
        cleanup_report = _cleanup_blank_operands_with_diagnostics(
            mfe,
            write_diagnostics=write_diagnostics,
        )
        if _is_bad_numeric(cleanup_report.get("after_blank_cleanup_merit")):
            invalid_rows = cleanup_report["invalid_after"]
            diagnostic_path = cleanup_report.get("diagnostic_path")
            raise ZemaxSystemError(
                "Optimization Wizard produced a non-finite or saturated total "
                "merit after BLNK cleanup. Non-BLNK operands with non-finite "
                f"or saturated value/contribution: {invalid_rows}. "
                f"MFE diagnostic: {diagnostic_path}"
            )
        after = int(getattr(mfe, "NumberOfOperands", 0))
        added = max(0, after - before)
        logger.info(
            "Default image-quality merit built via SEQOptimizationWizard2",
            criterion=criterion,
            operands_added=added,
            total_operands=after,
        )
        if after <= 0:
            raise ZemaxSystemError("Optimization Wizard did not create any MFE operands")
        return added or after
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error("Failed to build default image-quality merit", error=str(exc))
        raise ZemaxSystemError(
            f"Failed to build default image-quality merit with Optimization Wizard: {exc}"
        ) from exc


def _cleanup_blank_operands_with_diagnostics(
    mfe: Any,
    write_diagnostics: bool = True,
) -> dict[str, Any]:
    """Remove only BLNK rows and dump MFE state before/after cleanup.

    BLNK rows are cleanup only and are not treated as a direct 9e9 root cause.
    Non-BLNK rows whose value or contribution is nan/inf/huge are reported as
    high-probability causes of saturated total merit.
    """
    if not hasattr(mfe, "GetOperandAt") or not hasattr(mfe, "RemoveOperandAt"):
        return {}

    before_merit = _calculate_mfe_merit_safely(mfe)
    before_rows = dump_mfe_operands(mfe)
    invalid_before = _find_invalid_non_blank_operands(before_rows)
    removed_blank_rows: list[int] = []

    for index in range(int(getattr(mfe, "NumberOfOperands", 0)), 0, -1):
        try:
            operand = mfe.GetOperandAt(index)
            type_text = str(getattr(operand, "Type", "")).upper()
        except Exception:
            continue
        if "BLNK" not in type_text:
            continue
        try:
            mfe.RemoveOperandAt(index)
            removed_blank_rows.append(index)
        except Exception as exc:
            logger.warning("remove_blank_operand_failed", row=index, error=str(exc))

    after_merit = _calculate_mfe_merit_safely(mfe)
    after_rows = dump_mfe_operands(mfe)
    invalid_after = _find_invalid_non_blank_operands(after_rows)
    stats = _mfe_diagnostic_stats(
        before_merit=before_merit,
        after_merit=after_merit,
        before_rows=before_rows,
        after_rows=after_rows,
        invalid_before=invalid_before,
        invalid_after=invalid_after,
    )
    should_write_diagnostic = (
        _is_bad_numeric(before_merit)
        or _is_bad_numeric(after_merit)
        or bool(invalid_before)
        or bool(invalid_after)
    )
    diagnostic = {
        "before_merit": before_merit,
        "after_blank_cleanup_merit": after_merit,
        "removed_blank_rows": sorted(removed_blank_rows),
        "invalid_before": invalid_before,
        "invalid_after": invalid_after,
        "stats": stats,
        "blnk_nan_count": stats["blnk_nan_count"],
        "dmfs_invalid_count": stats["dmfs_invalid_count"],
        "non_blnk_invalid_count": stats["non_blnk_invalid_count"],
        "total_merit_invalid_count": stats["total_merit_invalid_count"],
        "saturated_merit_count": stats["saturated_merit_count"],
        "before_operands": before_rows,
        "after_blank_cleanup_operands": after_rows,
    }
    diagnostic_path = (
        _write_mfe_diagnostic(diagnostic)
        if should_write_diagnostic and write_diagnostics
        else None
    )
    diagnostic["diagnostic_path"] = diagnostic_path
    logger.info(
        "mfe_blank_cleanup_diagnostic",
        before_merit=before_merit,
        after_blank_cleanup_merit=after_merit,
        removed_blank_rows=sorted(removed_blank_rows),
        invalid_before=invalid_before,
        invalid_after=invalid_after,
        blnk_nan_count=stats["blnk_nan_count"],
        dmfs_invalid_count=stats["dmfs_invalid_count"],
        non_blnk_invalid_count=stats["non_blnk_invalid_count"],
        total_merit_invalid_count=stats["total_merit_invalid_count"],
        saturated_merit_count=stats["saturated_merit_count"],
        diagnostic_path=diagnostic_path,
    )
    return diagnostic


def dump_mfe_operands(mfe: Any) -> list[dict[str, Any]]:
    """Dump every MFE operand row with numeric values used for diagnosis."""
    rows: list[dict[str, Any]] = []
    count = int(getattr(mfe, "NumberOfOperands", 0))
    for index in range(1, count + 1):
        try:
            operand = mfe.GetOperandAt(index)
        except Exception as exc:
            rows.append({"row": index, "error": str(exc)})
            continue

        row = {
            "row": index,
            "type": str(getattr(operand, "Type", "")),
            "target": _serialize_numeric(getattr(operand, "Target", None)),
            "weight": _serialize_numeric(getattr(operand, "Weight", None)),
            "value": _serialize_numeric(getattr(operand, "Value", None)),
            "contribution": _first_existing_numeric(
                operand,
                ("Contribution", "MeritContribution", "WeightedValue", "DeltaMerit"),
            ),
        }
        rows.append(row)
    return rows


def _find_invalid_non_blank_operands(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    invalid: list[dict[str, Any]] = []
    for row in rows:
        operand_type = str(row.get("type", "")).upper()
        if "BLNK" in operand_type:
            continue
        if "DMFS" in operand_type:
            continue
        bad_fields = []
        for field in ("value", "contribution"):
            if _is_bad_numeric(row.get(field)):
                bad_fields.append(field)
        if bad_fields:
            invalid.append({
                "row": row.get("row"),
                "type": row.get("type"),
                "bad_fields": bad_fields,
                "target": row.get("target"),
                "weight": row.get("weight"),
                "value": row.get("value"),
                "contribution": row.get("contribution"),
            })
    return invalid


def _mfe_diagnostic_stats(
    *,
    before_merit: Any,
    after_merit: Any,
    before_rows: list[dict[str, Any]],
    after_rows: list[dict[str, Any]],
    invalid_before: list[dict[str, Any]],
    invalid_after: list[dict[str, Any]],
) -> dict[str, int]:
    return {
        "blnk_nan_count": (
            _count_bad_blank_fields(before_rows) + _count_bad_blank_fields(after_rows)
        ),
        "non_blnk_invalid_count": len(invalid_before) + len(invalid_after),
        "total_merit_invalid_count": (
            int(_is_bad_numeric(before_merit)) + int(_is_bad_numeric(after_merit))
        ),
        "saturated_merit_count": (
            int(_is_saturated_numeric(before_merit))
            + int(_is_saturated_numeric(after_merit))
            + _count_saturated_fields(invalid_before)
            + _count_saturated_fields(invalid_after)
        ),
        "dmfs_invalid_count": (
            _count_bad_dmfs_fields(before_rows) + _count_bad_dmfs_fields(after_rows)
        ),
    }


def _count_bad_blank_fields(rows: list[dict[str, Any]]) -> int:
    count = 0
    for row in rows:
        operand_type = str(row.get("type", "")).upper()
        if "BLNK" not in operand_type:
            continue
        for field in ("value", "contribution"):
            if _is_bad_numeric(row.get(field)):
                count += 1
    return count


def _count_bad_dmfs_fields(rows: list[dict[str, Any]]) -> int:
    count = 0
    for row in rows:
        operand_type = str(row.get("type", "")).upper()
        if "DMFS" not in operand_type:
            continue
        for field in ("value", "contribution"):
            if _is_bad_numeric(row.get(field)):
                count += 1
    return count


def _count_saturated_fields(rows: list[dict[str, Any]]) -> int:
    count = 0
    for row in rows:
        for field in ("value", "contribution"):
            if _is_saturated_numeric(row.get(field)):
                count += 1
    return count


def _is_bad_numeric(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, dict):
        if value.get("available") is False:
            return False
        value = value.get("value")
    if isinstance(value, str):
        if value.lower() in {"nan", "inf", "infinity", "-inf", "-infinity"}:
            return True
        try:
            value = float(value)
        except ValueError:
            return False
    if isinstance(value, (int, float)):
        return (not math.isfinite(float(value))) or abs(float(value)) >= 9.0e8
    return False


def _is_saturated_numeric(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, dict):
        if value.get("available") is False:
            return False
        value = value.get("value")
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return False
    if isinstance(value, (int, float)):
        number = float(value)
        return math.isfinite(number) and abs(number) >= 9.0e8
    return False


def _serialize_numeric(value: Any) -> Any:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None if value is None else str(value)
    if math.isnan(number):
        return "nan"
    if math.isinf(number):
        return "inf" if number > 0 else "-inf"
    return number


def _first_existing_numeric(operand: Any, names: tuple[str, ...]) -> Any:
    for name in names:
        if not hasattr(operand, name):
            continue
        try:
            return {
                "source": name,
                "value": _serialize_numeric(getattr(operand, name)),
            }
        except Exception:
            continue
    return {"available": False}


def _calculate_mfe_merit_safely(mfe: Any) -> Any:
    try:
        if hasattr(mfe, "CalculateMeritFunction"):
            return _serialize_numeric(mfe.CalculateMeritFunction())
        if hasattr(mfe, "MeritFunctionValue"):
            return _serialize_numeric(mfe.MeritFunctionValue)
    except Exception as exc:
        return {"error": str(exc)}
    return {"error": "MFE has no merit calculation method"}


def _write_mfe_diagnostic(diagnostic: dict[str, Any]) -> str:
    diagnostics_dir = Path("data/diagnostics")
    diagnostics_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = diagnostics_dir / f"mfe_blank_cleanup_{stamp}.json"
    path.write_text(
        json.dumps(diagnostic, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return str(path.resolve())


def _wizard_enum(enum_type: Any, value: str, aliases: dict[str, str]) -> Any:
    """Resolve a Python string to a ZOS-API wizard enum value."""
    key = str(value).strip().lower().replace("-", "_").replace(" ", "_")
    enum_name = aliases.get(key, value)
    try:
        return getattr(enum_type, enum_name)
    except Exception as exc:
        raise ZemaxSystemError(f"Unsupported Optimization Wizard enum value: {value}") from exc


def clear_merit_function(system: ZemaxSystemProtocol) -> None:
    """Remove all operands from the system's merit function.

    Args:
        system: Optical system interface (or connection wrapper).

    Raises:
        ZemaxSystemError: If the merit function cannot be cleared.
    """
    sys = _unwrap_system(system)
    try:
        import ZOSAPI  # noqa: F401
    except ImportError as exc:
        raise ZemaxSystemError("ZOS-API (pythonnet) is not available") from exc

    try:
        mfe = sys.MFE
        if hasattr(mfe, "DeleteAllRows"):
            mfe.DeleteAllRows()
        else:
            while int(mfe.NumberOfOperands) > 0:
                index = int(mfe.NumberOfOperands)
                if hasattr(mfe, "DeleteOperandAt"):
                    mfe.DeleteOperandAt(index)
                elif hasattr(mfe, "RemoveOperandAt"):
                    mfe.RemoveOperandAt(index)
                elif hasattr(mfe, "DeleteRowAt"):
                    mfe.DeleteRowAt(index)
                else:
                    raise ZemaxSystemError(
                        "Cannot clear merit function: MFE has no delete method"
                    )
        logger.debug("Cleared merit function via ZOS-API")
    except Exception as exc:
        logger.error("Failed to clear merit function", error=str(exc))
        raise ZemaxSystemError(f"Failed to clear merit function: {exc}") from exc


def get_merit_function_value(system: ZemaxSystemProtocol) -> float:
    """Evaluate and return the current merit function value.

    Args:
        system: Optical system interface (or connection wrapper).

    Returns:
        Current merit function value.

    Raises:
        ZemaxSystemError: If the value cannot be evaluated.
    """
    sys = _unwrap_system(system)
    try:
        import ZOSAPI  # noqa: F401
    except ImportError as exc:
        raise ZemaxSystemError("ZOS-API (pythonnet) is not available") from exc

    try:
        mfe = sys.MFE
        if hasattr(mfe, "CalculateMeritFunction"):
            value = float(mfe.CalculateMeritFunction())
        elif hasattr(mfe, "MeritFunctionValue"):
            value = float(mfe.MeritFunctionValue)
        else:
            raise ZemaxSystemError(
                "Cannot determine merit function value: MFE has no calculation method"
            )
        logger.debug("Got merit value via ZOS-API", value=value)
        return value
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error("Failed to get merit function value", error=str(exc))
        raise ZemaxSystemError(f"Failed to get merit function value: {exc}") from exc
