"""Pure design-stage helpers for ChiefDesigner.

The helpers in this module support requirement enforcement, starting-point
screening, prescription scaling, and first-pass merit setup. They are kept out
of ``chief_designer.py`` so that the ChiefDesigner class remains an
orchestrator instead of a storage place for every stage detail.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from opticcopilot.agents.design_decisions import _apply_optimization_focus_to_merit
from opticcopilot.core.requirements import DesignRequirements

_SURFACE_COUNT_MAP = {
    "cemented_doublet": 3,
    "doublet": 3,
    "cooke_triplet": 6,
    "double_gauss": 10,
    "telephoto": 8,
    "inverted_telephoto": 12,
    "wide_angle": 12,
    "petzval": 8,
    "cassegrain": 10,
    "newtonian": 6,
    "ritchey_chretien": 10,
    "catadioptric": 12,
    "three_mirror": 12,
    "reflective": 10,
}


def _enforce_requirement_lens_form(
    req: DesignRequirements,
    form_result: dict[str, Any],
    result: Any,
) -> None:
    """Let explicit user class constraints override incompatible LLM form labels."""
    requested = _normalize_lens_form(req.lens_type or "")
    selected = _normalize_lens_form(str(form_result.get("form", "")))
    if requested == "wide_angle" and req.fov and req.fov > 60:
        if selected not in {"wide_angle", "inverted_telephoto"}:
            form_result["form"] = "wide_angle"
            form_result["rationale"] = (
                f"Overrode incompatible LLM lens form '{selected}' because the user "
                f"specified a {req.fov}-degree wide-angle lens. "
                "A wide-angle starting point is required."
            )
            result.reasoning_trace.append(
                "The LLM lens form is incompatible with explicit wide-angle/field constraints; "
                "using wide_angle for starting-point selection."
            )
    elif requested in {"microscope", "relay"} and selected != requested:
        form_result["form"] = requested
        form_result["rationale"] = (
            f"Overrode incompatible LLM lens form '{selected}' because the user specified "
            f"a finite-conjugate {requested} system."
        )
        result.reasoning_trace.append(
            f"The LLM lens form is incompatible with explicit {requested} constraints; "
            f"using {requested} for aperture and starting-point selection."
        )


def _explicit_lens_form(req: DesignRequirements) -> str:
    """Return a normalized lens form when the user explicitly named one."""
    requested = _normalize_lens_form(req.lens_type or "")
    if requested in {
        "cemented_doublet",
        "cooke_triplet",
        "double_gauss",
        "wide_angle",
        "microscope",
        "relay",
        "telephoto",
        "inverted_telephoto",
        "cassegrain",
        "newtonian",
        "ritchey_chretien",
        "catadioptric",
        "three_mirror",
        "reflective",
    }:
        return requested
    return ""


def _normalize_lens_form(form: str) -> str:
    normalized = form.strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "cooke": "cooke_triplet",
        "triplet": "cooke_triplet",
        "cooke_triplet": "cooke_triplet",
        "cemented_doublet": "cemented_doublet",
        "achromatic_doublet": "cemented_doublet",
        "doublet": "cemented_doublet",
        "double_gauss": "double_gauss",
        "double-gauss": "double_gauss",
        "wide_angle": "wide_angle",
        "wide-angle": "wide_angle",
        "singlet": "singlet",
        "microscope": "microscope",
        "relay": "relay",
        "rc": "ritchey_chretien",
        "ritchey": "ritchey_chretien",
        "ritchey_chretien": "ritchey_chretien",
        "cassegrain": "cassegrain",
        "newtonian": "newtonian",
        "catadioptric": "catadioptric",
        "schmidt": "catadioptric",
        "maksutov": "catadioptric",
        "three_mirror": "three_mirror",
        "reflective": "reflective",
    }
    return aliases.get(normalized, normalized)


def _safe_output_stem(text: str, limit: int = 48) -> str:
    """Create a filesystem-safe output stem from a free-form request."""
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", text.strip())
    stem = stem.strip("._-")
    if not stem:
        stem = "opticcopilot_design"
    return stem[:limit].strip("._-") or "opticcopilot_design"


def _estimate_surface_count(form: str) -> int:
    return _SURFACE_COUNT_MAP.get(_normalize_lens_form(form), 8)


def _extract_lens_materials(system: Any) -> list[str]:
    """Read real glass names from the active Zemax LDE."""
    materials: list[str] = []
    lde = system.LDE
    for index in range(1, int(lde.NumberOfSurfaces) - 1):
        material = str(getattr(lde.GetSurfaceAt(index), "Material", "") or "").strip()
        if material and material not in materials:
            materials.append(material)
    return materials


def _assert_surface_count_unchanged(
    system_or_conn: Any,
    expected_count: int,
    *,
    stage: str,
) -> None:
    """Fail loudly if a supposedly fixed-structure phase changes LDE surface count."""
    sys = (
        system_or_conn.primary_system
        if hasattr(system_or_conn, "primary_system")
        else system_or_conn
    )
    actual_count = int(sys.LDE.NumberOfSurfaces)
    if actual_count != int(expected_count):
        raise RuntimeError(
            f"Surface count changed after {stage}: starting point had {expected_count} surfaces, "
            f"current system has {actual_count} surfaces. "
            "Fixed-structure production flow forbids automatic lens-structure changes."
        )


def _starting_point_probe_paths(
    req: DesignRequirements,
    result: Any,
) -> list[str]:
    """Return the real starting-point paths to probe, respecting explicit user choice."""
    if req.starting_point_path:
        return [str(req.starting_point_path)]
    candidate_paths = [
        str(candidate.get("path"))
        for candidate in result.design.get("starting_point_candidates", [])
        if isinstance(candidate, dict) and candidate.get("path")
    ]
    if result.design.get("starting_point_path"):
        candidate_paths.insert(0, str(result.design["starting_point_path"]))
    return list(dict.fromkeys(candidate_paths))


def _choose_viable_starting_point(
    conn: Any,
    req: DesignRequirements,
    result: Any,
    candidate_paths: list[str],
) -> dict[str, Any]:
    """Use real ZOS-API probes to choose a starting point that can be optimized."""
    from opticcopilot.zemax.analysis import get_system_metrics
    from opticcopilot.zemax.aperture import apply_aperture_from_requirements
    from opticcopilot.zemax.fields import set_fields
    from opticcopilot.zemax.merit import build_merit_function, get_merit_function_value
    from opticcopilot.zemax.system import set_material_catalog, set_wavelength_preset
    from opticcopilot.zemax.wavelengths import set_wavelengths

    viable: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for path in candidate_paths[:24]:
        try:
            conn.open_system(str(path))
            _prepare_starting_point_system(
                conn,
                req,
                set_material_catalog=set_material_catalog,
                set_wavelengths=set_wavelengths,
                set_wavelength_preset=set_wavelength_preset,
                set_aperture_for_requirements=apply_aperture_from_requirements,
                set_fields=set_fields,
                lens_form=result.design.get("lens_form", req.lens_type),
                result=None,
            )
            usage_audit = _starting_point_usage_audit(path, conn)
            feasibility = _validate_pre_merit_feasibility(conn)
            build_merit_function(
                conn,
                result.merit_function_config,
                write_diagnostics=False,
            )
            merit = float(get_merit_function_value(conn))
            if not math.isfinite(merit) or abs(merit) >= 9e8:
                raise RuntimeError(f"Optimization wizard produced an invalid merit value {merit!r}")
            metrics = get_system_metrics(conn)
            efl_error = _relative_error(metrics.get("efl"), req.efl)
            f_number_error = _relative_error(metrics.get("f_number"), req.f_number)
            viable.append({
                "path": str(path),
                "pre_merit": merit,
                "average_spot_radius": feasibility["average_spot_radius"],
                "max_spot_radius": feasibility["max_spot_radius"],
                "efl": metrics.get("efl"),
                "f_number": metrics.get("f_number"),
                "efl_relative_error": efl_error,
                "f_number_relative_error": f_number_error,
                "constraint_relative_error": efl_error + f_number_error,
                "constraint_sort_error": _constraint_sort_error(efl_error + f_number_error),
                "usage_penalty": usage_audit["penalty"],
                "usage_audit": usage_audit,
                "screening_state": "target_normalized",
                "screening_note": (
                    "Spot, merit, EFL, and F/# were measured after applying requested "
                    "wavelengths, EFL scaling, aperture/F#, fields, and QuickFocus."
                ),
                "fields_active": _read_active_fields(conn),
                "wavelengths_active": _read_active_wavelengths(conn),
            })
        except Exception as exc:
            rejected.append({"path": str(path), "reason": str(exc)})

    result.design["starting_point_screening"] = {
        "viable": viable,
        "rejected": rejected,
    }
    if not viable:
        raise RuntimeError(
            "No Zemax starting point passed ray tracing and native optimization-wizard "
            f"merit validation. Rejection reasons: {rejected[:8]}"
        )

    chosen = min(
        viable,
        key=_starting_point_rank_key,
    )
    result.design["starting_point_path"] = chosen["path"]
    candidate_meta = _candidate_metadata_for_path(result, chosen["path"])
    if candidate_meta:
        result.design["starting_point_source"] = candidate_meta.get("source")
        result.design["starting_point_name"] = candidate_meta.get("name")
    result.design["starting_point_probe"] = chosen
    result.reasoning_trace.append(
        "Selected viable Zemax starting point after ZOS-API screening: "
        f"{chosen['path']} (average spot {chosen['average_spot_radius']:.6g}, "
        f"max spot {chosen['max_spot_radius']:.6g}, "
        f"wizard merit {chosen['pre_merit']:.6g}, "
        f"usage penalty {chosen['usage_penalty']:.6g}, "
        f"EFL {chosen.get('efl')}, F/# {chosen.get('f_number')}; "
        f"rejected {len(rejected)})"
    )
    return chosen


def _relative_error(actual: Any, target: Any) -> float:
    try:
        actual_number = float(actual)
        target_number = float(target)
    except (TypeError, ValueError):
        return 0.0
    if target_number == 0.0:
        return 0.0
    if not math.isfinite(actual_number) or not math.isfinite(target_number):
        return float("inf")
    return abs(actual_number - target_number) / abs(target_number)


def _constraint_sort_error(relative_error: float) -> float:
    """Treat target errors that real optimization can correct as equivalent."""
    if not math.isfinite(relative_error):
        return float("inf")
    if relative_error <= 0.30:
        return 0.0
    return relative_error


def _starting_point_rank_key(item: dict[str, Any]) -> tuple[float, float, float, float, float, str]:
    return (
        float(item["constraint_sort_error"]),
        float(item["usage_penalty"]),
        float(item["max_spot_radius"]),
        float(item["average_spot_radius"]),
        float(item["pre_merit"]),
        str(item["path"]),
    )


def _starting_point_usage_penalty(path: Any) -> float:
    return _filename_usage_penalty(path)[0]


def _starting_point_usage_audit(path: Any, conn: Any) -> dict[str, Any]:
    """Score whether a real file looks like a clean design seed or a demo/test variant."""
    penalty, reasons = _filename_usage_penalty(path)
    title_penalty, title_reasons, title = _system_title_usage_penalty(conn)
    mfe_penalty, mfe_audit = _mfe_usage_penalty(conn)
    variable_count = _count_existing_solve_variables(conn)
    variable_penalty = 0.0
    if variable_count >= 20:
        variable_penalty = 25.0
        reasons.append(f"unusually many pre-existing variables: {variable_count}")

    total = penalty + title_penalty + mfe_penalty + variable_penalty
    return {
        "penalty": total,
        "reasons": reasons + title_reasons + mfe_audit["reasons"],
        "file_name": str(path),
        "title": title,
        "existing_variable_count": variable_count,
        "mfe": mfe_audit,
    }


def _filename_usage_penalty(path: Any) -> tuple[float, list[str]]:
    stem = re.sub(r"[^a-z0-9]+", " ", Path(str(path)).stem.lower())
    reasons: list[str] = []
    penalty = 0.0
    patterns = {
        "tol": 100.0,
        "tolerance": 100.0,
        "tolerancing": 100.0,
        "demo": 40.0,
        "test": 40.0,
        "sample": 25.0,
    }
    tokens = set(stem.split())
    for token, value in patterns.items():
        if token in tokens:
            penalty += value
            reasons.append(f"file name contains {token!r}")
    if re.search(r"\bsc\s+tol\b|\btol\s+", stem):
        penalty += 100.0
        reasons.append("file name looks like a tolerance example")
    return penalty, reasons


def _system_title_usage_penalty(conn: Any) -> tuple[float, list[str], str]:
    title = ""
    try:
        sys = conn.primary_system if hasattr(conn, "primary_system") else conn
        data = sys.SystemData
        candidates = [
            getattr(data, "Title", ""),
            getattr(data, "Comment", ""),
            getattr(data, "Notes", ""),
        ]
        title = " ".join(str(item) for item in candidates if item)
    except Exception:
        return 0.0, [], ""
    lowered = title.lower()
    reasons: list[str] = []
    penalty = 0.0
    for token, value in {
        "tolerance": 75.0,
        "tolerancing": 75.0,
        "demo": 30.0,
        "test": 30.0,
        "sample": 15.0,
    }.items():
        if token in lowered:
            penalty += value
            reasons.append(f"system title/comment contains {token!r}")
    return penalty, reasons, title


def _mfe_usage_penalty(conn: Any) -> tuple[float, dict[str, Any]]:
    try:
        sys = conn.primary_system if hasattr(conn, "primary_system") else conn
        from opticcopilot.zemax.merit import dump_mfe_operands

        rows = dump_mfe_operands(sys.MFE)
    except Exception as exc:
        return 0.0, {
            "operand_count": 0,
            "tolerance_like_operand_count": 0,
            "boundary_operand_count": 0,
            "compensator_like_operand_count": 0,
            "reasons": [f"MFE audit unavailable: {exc}"],
        }

    tolerance_like = 0
    boundary_like = 0
    compensator_like = 0
    for row in rows:
        operand_type = str(row.get("type", "")).upper()
        if any(token in operand_type for token in ("TOL", "TTHI", "TRAD", "TSDI")):
            tolerance_like += 1
        if operand_type in {"MNCG", "MXCG", "MNCA", "MXCA", "MNEA", "MXEA", "MNEG", "MXEG"}:
            boundary_like += 1
        if any(token in operand_type for token in ("COMP", "CPAR", "CMCO")):
            compensator_like += 1

    reasons: list[str] = []
    penalty = 0.0
    if tolerance_like:
        penalty += min(100.0, 10.0 * tolerance_like)
        reasons.append(f"MFE contains tolerance-like operands: {tolerance_like}")
    if compensator_like:
        penalty += min(60.0, 10.0 * compensator_like)
        reasons.append(f"MFE contains compensator-like operands: {compensator_like}")
    if boundary_like > 20:
        penalty += 20.0
        reasons.append(f"MFE contains many boundary operands: {boundary_like}")

    return penalty, {
        "operand_count": len(rows),
        "tolerance_like_operand_count": tolerance_like,
        "boundary_operand_count": boundary_like,
        "compensator_like_operand_count": compensator_like,
        "reasons": reasons,
    }


def _count_existing_solve_variables(conn: Any) -> int:
    try:
        sys = conn.primary_system if hasattr(conn, "primary_system") else conn
        lde = sys.LDE
        count = 0
        cell_names = ("RadiusCell", "ThicknessCell", "ConicCell", "SemiDiameterCell")
        for surface_index in range(1, int(lde.NumberOfSurfaces) - 1):
            surface = lde.GetSurfaceAt(surface_index)
            for cell_name in cell_names:
                cell = getattr(surface, cell_name, None)
                if cell is None:
                    continue
                is_radius_variable = getattr(cell, "IsVariable", False)
                is_solve_variable = getattr(cell, "IsSolveVariable", False)
                if bool(is_radius_variable or is_solve_variable):
                    count += 1
        return count
    except Exception:
        return 0


def _candidate_metadata_for_path(
    result: Any,
    path: str,
) -> dict[str, Any] | None:
    needle = str(path).lower()
    for candidate in result.design.get("starting_point_candidates", []):
        if not isinstance(candidate, dict):
            continue
        if str(candidate.get("path", "")).lower() == needle:
            return candidate
    return None


def _acceptance_passed(metrics: dict[str, Any]) -> bool:
    """Return True only when real analysis metrics explicitly pass acceptance."""
    if not isinstance(metrics, dict) or not metrics:
        return False
    acceptance = metrics.get("acceptance")
    if not isinstance(acceptance, dict):
        return False
    return bool(acceptance.get("passed"))


def _prepare_starting_point_system(
    conn: Any,
    req: DesignRequirements,
    *,
    set_material_catalog: Any,
    set_wavelengths: Any,
    set_wavelength_preset: Any,
    set_aperture_for_requirements: Any,
    set_fields: Any,
    lens_form: str | None,
    result: Any | None,
) -> None:
    set_material_catalog(conn, "SCHOTT")
    if req.wavelengths:
        set_wavelengths(conn, req.wavelengths)
        if result is not None:
            result.design["merit_wavelengths_requested"] = list(req.wavelengths)
            result.design["merit_wavelengths_active"] = _read_active_wavelengths(conn)
            result.reasoning_trace.append(
                f"Set requested design wavelengths: {req.wavelengths}"
            )
    else:
        set_wavelength_preset(conn, "d_0p587")

    scale_report = _scale_system_to_target_efl(conn, req.efl)
    if result is not None and scale_report.get("scaled"):
        result.reasoning_trace.append(
            "Scaled starting prescription to target EFL: "
            f"{scale_report['initial_efl']:.6g} -> {scale_report['target_efl']:.6g} mm "
            f"(scale {scale_report['scale']:.6g}, "
            f"scaled surfaces {scale_report['surfaces_scaled']})"
        )

    aperture_spec = set_aperture_for_requirements(
        conn,
        req,
        lens_form=lens_form or req.lens_type,
    )
    if result is not None:
        result.reasoning_trace.append(
            "Set aperture through conjugate-aware ZOS-API logic: "
            f"{aperture_spec['type']} = {aperture_spec['value']:.6g} "
            f"({aperture_spec['reason']})"
        )

    if req.object_height is not None:
        field_type = "Object Height"
        field_values = [0.0, 0.7 * float(req.object_height), float(req.object_height)]
    else:
        field_type = "Angle"
        field_values = req.field_points or [0.0, 0.7 * (req.fov or 30) / 2, (req.fov or 30) / 2]
    set_fields(conn, field_type, [(0.0, float(y), 1.0) for y in field_values])
    if result is not None:
        result.design["merit_field_type_requested"] = field_type
        result.design["merit_field_points_requested"] = list(field_values)
        result.design["merit_field_points_active"] = _read_active_fields(conn)
        result.reasoning_trace.append(f"Set fields: {field_type} {field_values}")

    # Do not invent obscuration parameters for reflective systems.
    if lens_form and _normalize_lens_form(lens_form) in {
        "cassegrain",
        "newtonian",
        "ritchey_chretien",
        "catadioptric",
        "reflective",
    } and result is not None:
        result.reasoning_trace.append(
            "Reflective central obscuration was not written automatically; "
            "it is set only from a real starting file or explicit user obscuration parameters."
        )

    quick_focus = conn.primary_system.Tools.OpenQuickFocus()
    quick_focus.UseCentroid = True
    quick_focus.RunAndWaitForCompletion()
    quick_focus.Close()
    if result is not None:
        result.reasoning_trace.append("Applied QuickFocus to locate the image surface.")


def _read_active_wavelengths(conn: Any) -> list[dict[str, float]]:
    sys = conn.primary_system if hasattr(conn, "primary_system") else conn
    wl_data = sys.SystemData.Wavelengths
    values: list[dict[str, float]] = []
    for index in range(1, int(wl_data.NumberOfWavelengths) + 1):
        wl = wl_data.GetWavelength(index)
        values.append({
            "index": index,
            "wavelength": float(wl.Wavelength),
            "weight": float(wl.Weight),
        })
    return values


def _read_active_fields(conn: Any) -> list[dict[str, float]]:
    sys = conn.primary_system if hasattr(conn, "primary_system") else conn
    field_data = sys.SystemData.Fields
    values: list[dict[str, float]] = []
    for index in range(1, int(field_data.NumberOfFields) + 1):
        field = field_data.GetField(index)
        values.append({
            "index": index,
            "x": float(field.X),
            "y": float(field.Y),
            "weight": float(field.Weight),
        })
    return values


def _scale_system_to_target_efl(conn: Any, target_efl: float | None) -> dict[str, Any]:
    """Scale a real sequential prescription so its starting EFL matches target."""
    if target_efl is None:
        return {"scaled": False, "reason": "no target EFL"}
    try:
        target = float(target_efl)
    except (TypeError, ValueError):
        return {"scaled": False, "reason": "target EFL is not numeric"}
    if not math.isfinite(target) or target <= 0:
        return {"scaled": False, "reason": "target EFL is not positive finite"}

    from opticcopilot.zemax.parsers import parse_efl

    current = parse_efl(conn)
    if current is None:
        return {"scaled": False, "reason": "current EFL unavailable"}
    current = float(current)
    if not math.isfinite(current) or abs(current) <= 1e-9:
        return {"scaled": False, "reason": f"current EFL invalid: {current!r}"}

    scale = target / current
    if abs(scale - 1.0) < 1e-3:
        return {
            "scaled": False,
            "reason": "already close to target EFL",
            "initial_efl": current,
            "target_efl": target,
            "scale": scale,
        }
    if scale <= 0 or not math.isfinite(scale) or scale < 0.05 or scale > 20.0:
        return {
            "scaled": False,
            "reason": f"unsafe EFL scale factor: {scale!r}",
            "initial_efl": current,
            "target_efl": target,
        }

    sys = conn.primary_system if hasattr(conn, "primary_system") else conn
    lde = sys.LDE
    surface_count = int(lde.NumberOfSurfaces)
    scaled_surfaces = 0
    for index in range(1, surface_count - 1):
        surf = lde.GetSurfaceAt(index)
        changed = False
        for attr in ("Radius", "Thickness", "SemiDiameter"):
            try:
                value = float(getattr(surf, attr))
            except Exception:
                continue
            if not math.isfinite(value) or abs(value) <= 1e-12 or abs(value) > 1e12:
                continue
            try:
                setattr(surf, attr, value * scale)
                changed = True
            except Exception:
                continue
        if changed:
            scaled_surfaces += 1

    return {
        "scaled": scaled_surfaces > 0,
        "initial_efl": current,
        "target_efl": target,
        "scale": scale,
        "surfaces_scaled": scaled_surfaces,
    }


def _validate_pre_merit_feasibility(system: Any) -> dict[str, Any]:
    """Fail before native merit wizard if real ray analysis is empty or invalid."""
    from opticcopilot.zemax.analysis import run_spot_diagram

    spot = run_spot_diagram(system)
    rms_radius = getattr(spot, "rms_radius", {}) or {}
    geo_radius = getattr(spot, "geo_radius", {}) or {}
    if not rms_radius and not geo_radius:
        raise RuntimeError("Ray feasibility check failed: spot diagram returned no radius data.")

    bad: list[dict[str, Any]] = []
    values: list[float] = []
    for source, radii in (("rms_radius", rms_radius), ("geo_radius", geo_radius)):
        for field, value in dict(radii).items():
            try:
                number = float(value)
            except (TypeError, ValueError):
                bad.append(
                    {
                        "source": source,
                        "field": field,
                        "value": value,
                        "reason": "not numeric",
                    }
                )
                continue
            if not math.isfinite(number) or number < 0 or number >= 1e6:
                bad.append(
                    {
                        "source": source,
                        "field": field,
                        "value": number,
                        "reason": "non-finite or huge",
                    }
                )
            else:
                values.append(number)

    if bad or not values:
        raise RuntimeError(f"Ray feasibility check failed; spot radii are invalid: {bad}")

    return {
        "fields_checked": len(values),
        "average_spot_radius": sum(values) / len(values),
        "max_spot_radius": max(values),
        "min_spot_radius": min(values),
    }


def _starting_point_option(candidate: Any, *, recommended: bool) -> dict[str, Any]:
    payload = candidate.to_dict()
    metadata = payload.get("metadata", {}) if isinstance(payload.get("metadata"), dict) else {}
    label_bits = [
        payload.get("name") or Path(str(payload.get("path", ""))).stem,
        payload.get("lens_form"),
        payload.get("source"),
    ]
    specs = []
    for key, label in (
        ("focal_length", "EFL"),
        ("f_number", "F/#"),
        ("fov", "FOV"),
    ):
        if metadata.get(key) is not None:
            specs.append(f"{label}={metadata[key]}")
    if specs:
        label_bits.append(", ".join(specs))
    payload["recommended"] = recommended
    return {
        "label": " | ".join(str(part) for part in label_bits if part),
        "value": payload,
        "rationale": payload.get("rationale", ""),
        "recommended": recommended,
    }


def _build_initial_merit(
    req: DesignRequirements,
    lens_form: str = "",
) -> dict[str, Any]:
    """Build the system's first-pass merit from the intelligent merit path."""
    from opticcopilot.zemax.merit_intelligence import build_intelligent_merit

    merit = build_intelligent_merit(req, _normalize_lens_form(lens_form))
    merit["optimization_type"] = "local_locked_structure"
    merit["strategy"] = {
        "name": "local_locked_structure",
        "type": "local_locked_structure",
        "optimization_type": "local_locked_structure",
        "focus": "balanced",
        "phase_order": ["local"],
        "rationale": (
            "Production default: start from a real Zemax starting point, "
            "run only local optimization, and keep the surface structure unchanged. "
            "Global, Hammer, and asphere paths require explicit user selection."
        ),
    }
    _apply_optimization_focus_to_merit(merit, merit["strategy"])
    return merit
