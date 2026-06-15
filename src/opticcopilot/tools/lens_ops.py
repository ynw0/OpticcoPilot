"""Lens operations for OpticCopilot.

Core lens system operations that wrap ZOS-API functionality.
Tools use the active local ZOS-API connection. If Zemax is unavailable they
return ToolResult.fail() with a descriptive error instead of fabricating data.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import logging

from opticcopilot.tools.schemas import (
    AnalyzeLensInput,
    AnalyzeLensOutput,
    CreateLensSystemInput,
    CreateLensSystemOutput,
    OpenLensFileInput,
    OpenLensFileOutput,
    OptimizeLensInput,
    OptimizeLensOutput,
    SaveLensFileInput,
    SaveLensFileOutput,
    ToolError,
    ToolResult,
)
from opticcopilot.tools.error_handler import requires_zemax
from opticcopilot.tools.optimization_contract import normalize_tool_strategy
from opticcopilot.zemax.exceptions import ZemaxAnalysisError, ZemaxSystemError

logger = logging.getLogger(__name__)


def _looks_like_lens_file(system_id: str) -> bool:
    """Return True when a system id is actually a lens file path."""
    path = Path(system_id)
    return path.suffix.lower() in {".zmx", ".zos"} or "\\" in system_id or "/" in system_id


def _load_requested_system(tool_name: str, system_id: str) -> tuple[Any | None, ToolResult | None]:
    """Load a requested lens file or return the current active ZOS-API system."""
    from opticcopilot.zemax.connection import ZemaxConnection

    conn = ZemaxConnection()
    if _looks_like_lens_file(system_id):
        path = Path(system_id)
        if not path.exists():
            return None, ToolResult.fail(
                ToolError(
                    tool_name=tool_name,
                    message=f"Lens file does not exist: {system_id}",
                )
            )
        return conn.open_system(str(path.resolve())), None

    system = conn.primary_system
    if system is None:
        return None, ToolResult.fail(
            ToolError(
                tool_name=tool_name,
                message="No active Zemax optical system is loaded.",
            )
        )
    return system, None


def _mtf_result_has_data(result: dict[str, Any]) -> bool:
    values = result.get("mtf_values") or {}
    return any(bool(series) for series in values.values())


def _spot_result_has_data(result: dict[str, Any]) -> bool:
    coordinates = result.get("coordinates") or {}
    radii = result.get("rms_radius") or {}
    if coordinates:
        return True
    for value in radii.values():
        try:
            if float(value) != 0.0:
                return True
        except (TypeError, ValueError):
            continue
    return False


def _generic_result_has_data(result: dict[str, Any]) -> bool:
    data = result.get("data") or {}
    if not isinstance(data, dict):
        return False
    if data.get("series") or data.get("grids") or data.get("scatter"):
        return True
    if data.get("surfaces"):
        return True
    if data.get("parsed") or data.get("text"):
        return True
    properties = data.get("properties") or {}
    return bool(properties)


def _safe_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _nearest_mtf_value(mtf: dict[str, Any], target_frequency: float = 50.0) -> float | None:
    frequencies = mtf.get("frequencies") or []
    values = mtf.get("mtf_values") or {}
    if not frequencies or not isinstance(values, dict):
        return None
    try:
        idx = min(
            range(len(frequencies)),
            key=lambda i: abs(float(frequencies[i]) - target_frequency),
        )
    except (TypeError, ValueError):
        return None
    samples: list[float] = []
    for series in values.values():
        if isinstance(series, list) and idx < len(series):
            value = _safe_float(series[idx])
            if value is not None:
                samples.append(value)
    if not samples:
        return None
    return sum(samples) / len(samples)


def _build_analysis_params(system: Any, results: dict[str, Any]) -> dict[str, Any]:
    from opticcopilot.zemax.analysis import get_system_metrics

    params: dict[str, Any] = {}
    try:
        metrics = get_system_metrics(system)
        for source_key, target_key in (
            ("efl", "focal_length"),
            ("f_number", "f_number"),
            ("ttl", "ttl"),
            ("image_height", "image_height"),
        ):
            value = _safe_float(metrics.get(source_key))
            if value is not None:
                params[target_key] = value
    except Exception as exc:
        logger.warning("Failed to collect system metrics for analysis params: %s", exc)

    try:
        params["system_name"] = str(getattr(system, "Title", "") or "")
    except Exception:
        pass

    try:
        fields = system.SystemData.Fields
        field_values: list[float] = []
        for index in range(1, int(fields.NumberOfFields) + 1):
            field = fields.GetField(index)
            x = _safe_float(getattr(field, "X", None))
            y = _safe_float(getattr(field, "Y", None))
            if x is not None or y is not None:
                field_values.append(max(abs(x or 0.0), abs(y or 0.0)))
        if field_values:
            params["field_angle"] = max(field_values)
            params["field_points"] = field_values
    except Exception as exc:
        logger.warning("Failed to collect field params: %s", exc)

    try:
        wavelengths = system.SystemData.Wavelengths
        values: list[float] = []
        for index in range(1, int(wavelengths.NumberOfWavelengths) + 1):
            wavelength = wavelengths.GetWavelength(index)
            value = _safe_float(getattr(wavelength, "Wavelength", None))
            if value is not None:
                values.append(value)
        if values:
            params["wavelength"] = values[0] * 1000.0
            params["wavelengths"] = [value * 1000.0 for value in values]
    except Exception as exc:
        logger.warning("Failed to collect wavelength params: %s", exc)

    spot = results.get("spot") or {}
    rms_values = [
        value
        for value in (_safe_float(v) for v in (spot.get("rms_radius") or {}).values())
        if value is not None
    ]
    if rms_values:
        params["rms_spot"] = sum(rms_values) / len(rms_values)
        params["worst_rms_spot"] = max(rms_values)

    mtf = results.get("mtf") or {}
    mtf_50 = _nearest_mtf_value(mtf, 50.0)
    if mtf_50 is not None:
        params["mtf_50"] = mtf_50

    seidel = (
        (results.get("seidel") or {})
        .get("data", {})
        .get("parsed", {})
        .get("seidel", {})
    )
    if seidel:
        params["seidel"] = seidel
        dominant_key, dominant_value = max(
            seidel.items(),
            key=lambda item: abs(_safe_float(item[1]) or 0.0),
        )
        params["dominant_aberration"] = {
            "code": dominant_key,
            "name": _SEIDEL_LABELS.get(dominant_key, dominant_key),
            "value": dominant_value,
        }

    zernike = (
        (results.get("zernike") or {})
        .get("data", {})
        .get("parsed", {})
        .get("zernike", {})
    )
    if zernike:
        params["zernike"] = zernike
        strehl = _safe_float(zernike.get("strehl_estimated"))
        if strehl is not None:
            params["strehl"] = strehl
        rms_wfe = _safe_float(zernike.get("rms_wavefront_waves"))
        if rms_wfe is not None:
            params["rms_wavefront_waves"] = rms_wfe

    params.setdefault("strehl", None)
    return params


_SEIDEL_LABELS = {
    "SPHA": "spherical aberration",
    "COMA": "coma",
    "ASTI": "astigmatism",
    "FCUR": "field curvature",
    "DIST": "distortion",
    "CLA": "axial/position chromatic aberration",
    "CTR": "lateral/magnification chromatic aberration",
}


_IMPLEMENTED_ANALYSIS_TYPES = (
    "mtf",
    "spot",
    "ray_fan",
    "field_curvature",
    "distortion",
    "wavefront",
    "seidel",
    "relative_illumination",
    "cra",
    "longitudinal_aberration",
    "lateral_color",
    "zernike",
    "full_field_aberration",
    "polarization_pupil_map",
    "seidel_diagram",
    "optical_path_fan",
    "system_layout",
    "encircled_energy",
    "diffraction_encircled_energy",
)

_ANALYSIS_ALIASES = {
    "all": "full_supported",
    "full": "full_supported",
    "full_supported_analysis": "full_supported",
    "spherical_aberration": "seidel",
    "coma": "seidel",
    "astigmatism": "seidel",
    "field_curvature": "field_curvature",
    "distortion": "distortion",
    "axial_chromatic": "longitudinal_aberration",
    "longitudinal_aberration": "longitudinal_aberration",
    "lateral_color": "lateral_color",
    "transverse_chromatic": "lateral_color",
    "magnification_chromatic": "lateral_color",
    "zernike": "zernike",
    "zernike_coefficients": "zernike",
    "full_field": "full_field_aberration",
    "full_field_aberration": "full_field_aberration",
    "polarization": "polarization_pupil_map",
    "polarization_aberration": "polarization_pupil_map",
    "seidel_diagram": "seidel_diagram",
    "system_layout": "system_layout",
    "layout": "system_layout",
    "structure": "system_layout",
    "optical_path_fan": "optical_path_fan",
    "opd_fan": "optical_path_fan",
    "encircled_energy": "encircled_energy",
    "geometric_encircled_energy": "encircled_energy",
    "diffraction_encircled_energy": "diffraction_encircled_energy",
}


def _normalize_analysis_types(raw_types: list[str]) -> list[str]:
    """Normalize explicit AI/user requested analysis coverage."""

    requested: list[str] = []
    valid_types = set(_IMPLEMENTED_ANALYSIS_TYPES)
    valid_types.add("full_supported")
    valid_types.update(_ANALYSIS_ALIASES)
    for raw in raw_types:
        key = str(raw).strip().lower()
        if key not in valid_types:
            raise ValueError(
                f"Unknown analysis types: {key}. "
                f"Valid: {sorted(valid_types)}"
            )
        normalized = _ANALYSIS_ALIASES.get(key, key)
        if normalized == "full_supported":
            requested.extend(_IMPLEMENTED_ANALYSIS_TYPES)
        else:
            requested.append(normalized)
    return list(dict.fromkeys(requested))


def _build_optical_interpretation(
    params: dict[str, Any],
    results: dict[str, Any],
    analysis_errors: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Collect real analysis facts for AI interpretation.

    Returns only real, measured evidence (spot/MTF values and the numerically
    dominant real Seidel term). It deliberately does NOT grade quality against
    fixed thresholds or emit canned aberration-to-action recommendations: that
    optical judgment must come from the AI reading these real values, not from a
    hardcoded threshold ladder or code-to-action map.
    """
    evidence: list[str] = []
    coverage: list[dict[str, Any]] = []

    rms = _safe_float(params.get("rms_spot"))
    worst_rms = _safe_float(params.get("worst_rms_spot"))
    mtf_50 = _safe_float(params.get("mtf_50"))
    if rms is not None:
        evidence.append(f"average RMS spot radius {rms:.4g} um")
    if worst_rms is not None:
        evidence.append(f"worst-field RMS spot radius {worst_rms:.4g} um")
    if mtf_50 is not None:
        evidence.append(f"average MTF@50 lp/mm {mtf_50:.4g}")

    # Identifying the numerically largest real Seidel term is reading real data,
    # not a verdict. What to DO about it is left to the AI.
    dominant = params.get("dominant_aberration") or {}
    if dominant:
        code = dominant.get("code")
        name = dominant.get("name")
        value = _safe_float(dominant.get("value"))
        if value is not None:
            evidence.append(f"dominant real Seidel term is {name}({code})={value:.4g}")

    if analysis_errors:
        coverage.append(
            {
                "metric": "analysis_coverage",
                "message": f"{len(analysis_errors)} analysis items did not return real data and were recorded in the failure list.",
            }
        )

    return {
        "source": "real_zosapi_evidence",
        "status": "requires_ai_interpretation",
        "summary": "; ".join(evidence) if evidence else "Real analysis data returned, but key summary metrics are insufficient.",
        "dominant_aberration": dominant,
        "evidence": evidence,
        "coverage_notes": coverage,
        # No hardcoded issues/recommendations: the AI produces these from the
        # real evidence above. Kept as empty lists for output-shape stability.
        "issues": [],
        "recommendations": [],
    }


@requires_zemax("create_lens_system")
def create_lens_system(**kwargs: Any) -> ToolResult:
    """Create a new lens system."""
    inp = CreateLensSystemInput(**kwargs)
    from opticcopilot.zemax.connection import ZemaxConnection
    from opticcopilot.zemax.fields import set_fields
    from opticcopilot.zemax.aperture import resolve_aperture_spec
    from opticcopilot.zemax.system import set_aperture, set_system_title
    from opticcopilot.zemax.wavelengths import set_wavelengths

    if not inp.aperture:
        return ToolResult.fail(
            ToolError(
                tool_name="create_lens_system",
                message=(
                    "Explicit aperture is required. The AI/user must provide "
                    "aperture.type and aperture.value; the tool layer will not "
                    "infer aperture defaults."
                ),
            )
        )

    conn = ZemaxConnection()
    system = conn.new_system()
    set_system_title(system, inp.name)
    set_wavelengths(system, inp.wavelengths)
    set_fields(system, inp.field_type, inp.fields)
    aperture_spec = resolve_aperture_spec(
        aperture=inp.aperture or {},
        focal_length=inp.focal_length,
        f_number=inp.f_number,
        lens_form=inp.lens_form,
        conjugate=inp.conjugate,
        object_na=inp.object_na,
        object_cone_angle=inp.object_cone_angle,
        working_f_number=inp.working_f_number,
    )
    set_aperture(system, aperture_spec["type"], float(aperture_spec["value"]))
    return ToolResult.ok(
        CreateLensSystemOutput(
            system_id=str(id(system)),
            prescription={
                "source": "ZOS-API",
                "title": inp.name,
                "aperture": {
                    **aperture_spec,
                    "type": aperture_spec["type"].value,
                },
            },
            success=True,
        ).model_dump()
    )


@requires_zemax("open_lens_file")
def open_lens_file(**kwargs: Any) -> ToolResult:
    """Open an existing lens file."""
    inp = OpenLensFileInput(**kwargs)
    from opticcopilot.zemax.connection import ZemaxConnection

    path = Path(inp.file_path)
    if not path.exists():
        return ToolResult.fail(
            ToolError(
                tool_name="open_lens_file",
                message=f"Lens file does not exist: {inp.file_path}",
            )
        )

    system = ZemaxConnection().open_system(str(path.resolve()))
    data = OpenLensFileOutput(
        system_id=str(id(system)),
        name=getattr(system, "Title", "unknown"),
        success=True,
    ).model_dump()
    # 开局体检：EFL≈无穷大 = 光线追迹失败，最常见是玻璃库缺玻璃。立刻告警，
    # 免得后续所有分析都返回空、模型对着 1e10 反复试错。
    try:
        from opticcopilot.zemax.analysis import get_system_metrics

        metrics = get_system_metrics(system)
        if metrics.get("efl_suspect"):
            data["warning"] = metrics.get("efl_note") or "EFL 异常，疑似玻璃库缺失材料。"
            data["efl_suspect"] = True
    except Exception as exc:  # noqa: BLE001 — 体检失败不应阻断打开
        logger.warning("open_lens_file health check failed: %s", exc)
    return ToolResult.ok(data)


@requires_zemax("save_lens_file")
def save_lens_file(**kwargs: Any) -> ToolResult:
    """Save a lens file."""
    inp = SaveLensFileInput(**kwargs)
    from opticcopilot.zemax.connection import ZemaxConnection

    ZemaxConnection().save_system(inp.output_path)
    return ToolResult.ok(
        SaveLensFileOutput(path=inp.output_path, success=True).model_dump()
    )


@requires_zemax("analyze_lens")
def analyze_lens(**kwargs: Any) -> ToolResult:
    """Run lens analysis."""
    inp = AnalyzeLensInput(**kwargs)
    requested_types = _normalize_analysis_types(inp.analysis_types)
    if not requested_types:
        return ToolResult.fail(
            ToolError(
                tool_name="analyze_lens",
                message=(
                    "analysis_types is required. The AI/user must explicitly "
                    "request analysis coverage; use full_supported to run every "
                    "implemented real ZOS-API analysis wrapper."
                ),
            )
        )
    implemented_types = set(_IMPLEMENTED_ANALYSIS_TYPES)
    unsupported = set(requested_types) - implemented_types
    if unsupported:
        return ToolResult.fail(
            ToolError(
                tool_name="analyze_lens",
                message=(
                    "Analysis types are recognized but not yet implemented through "
                    f"real ZOS-API wrappers: {sorted(unsupported)}. "
                    "No empty analysis result was returned."
                ),
            )
        )
    from opticcopilot.zemax.analysis import (
        get_system_metrics,
        run_field_curvature_distortion,
        run_encircled_energy,
        run_full_field_aberration,
        run_grid_distortion,
        run_lateral_color,
        run_longitudinal_aberration,
        run_mtf,
        run_optical_path_fan,
        run_polarization_pupil_map,
        run_ray_fan,
        run_relative_illumination,
        run_seidel_coefficients,
        run_seidel_diagram,
        run_spot_diagram,
        run_system_layout,
        run_wavefront_map,
        run_zernike_standard_coefficients,
    )

    system, error = _load_requested_system("analyze_lens", inp.system_id)
    if error:
        return error

    results: dict[str, Any] = {}
    analysis_errors: dict[str, Any] = {}
    for atype in requested_types:
        try:
            if atype == "mtf":
                mtf = run_mtf(system).model_dump(mode="json")
                if not _mtf_result_has_data(mtf):
                    raise ZemaxAnalysisError("MTF analysis returned no real data from ZOS-API.")
                results["mtf"] = mtf
            elif atype == "spot":
                spot = run_spot_diagram(system).model_dump(mode="json")
                if not _spot_result_has_data(spot):
                    raise ZemaxAnalysisError("Spot analysis returned no real spot data from ZOS-API.")
                results["spot"] = spot
            elif atype == "ray_fan":
                analysis = run_ray_fan(system).model_dump(mode="json")
                if not _generic_result_has_data(analysis):
                    raise ZemaxAnalysisError("Ray fan returned no real ZOS-API data.")
                results["ray_fan"] = analysis
            elif atype == "field_curvature":
                analysis = run_field_curvature_distortion(system).model_dump(mode="json")
                if not _generic_result_has_data(analysis):
                    raise ZemaxAnalysisError("Field curvature returned no real ZOS-API data.")
                results["field_curvature"] = analysis
            elif atype == "distortion":
                analysis = run_grid_distortion(system).model_dump(mode="json")
                if not _generic_result_has_data(analysis):
                    metrics = get_system_metrics(system)
                    distortion = metrics.get("distortion", {})
                    if not distortion:
                        raise ZemaxAnalysisError("Distortion returned no real ZOS-API data.")
                    analysis = {"analysis_type": "DistortionMetrics", "data": {"distortion": distortion}}
                results["distortion"] = analysis
            elif atype == "wavefront":
                analysis = run_wavefront_map(system).model_dump(mode="json")
                if not _generic_result_has_data(analysis):
                    raise ZemaxAnalysisError("Wavefront map returned no real ZOS-API data.")
                results["wavefront"] = analysis
            elif atype == "seidel":
                analysis = run_seidel_coefficients(system).model_dump(mode="json")
                if not _generic_result_has_data(analysis):
                    raise ZemaxAnalysisError("Seidel coefficients returned no real ZOS-API data.")
                results["seidel"] = analysis
            elif atype == "relative_illumination":
                analysis = run_relative_illumination(system).model_dump(mode="json")
                if not _generic_result_has_data(analysis):
                    raise ZemaxAnalysisError("Relative illumination returned no real ZOS-API data.")
                results["relative_illumination"] = analysis
            elif atype == "longitudinal_aberration":
                analysis = run_longitudinal_aberration(system).model_dump(mode="json")
                if not _generic_result_has_data(analysis):
                    raise ZemaxAnalysisError("Longitudinal aberration returned no real ZOS-API data.")
                results["longitudinal_aberration"] = analysis
            elif atype == "lateral_color":
                analysis = run_lateral_color(system).model_dump(mode="json")
                if not _generic_result_has_data(analysis):
                    raise ZemaxAnalysisError("Lateral color returned no real ZOS-API data.")
                results["lateral_color"] = analysis
            elif atype == "zernike":
                analysis = run_zernike_standard_coefficients(system).model_dump(mode="json")
                if not _generic_result_has_data(analysis):
                    raise ZemaxAnalysisError("Zernike coefficients returned no real ZOS-API data.")
                results["zernike"] = analysis
            elif atype == "full_field_aberration":
                analysis = run_full_field_aberration(system).model_dump(mode="json")
                if not _generic_result_has_data(analysis):
                    raise ZemaxAnalysisError("Full field aberration returned no real ZOS-API data.")
                results["full_field_aberration"] = analysis
            elif atype == "polarization_pupil_map":
                analysis = run_polarization_pupil_map(system).model_dump(mode="json")
                if not _generic_result_has_data(analysis):
                    raise ZemaxAnalysisError("Polarization pupil map returned no real ZOS-API data.")
                results["polarization_pupil_map"] = analysis
            elif atype == "seidel_diagram":
                analysis = run_seidel_diagram(system).model_dump(mode="json")
                if not _generic_result_has_data(analysis):
                    raise ZemaxAnalysisError("Seidel diagram returned no real ZOS-API data.")
                results["seidel_diagram"] = analysis
            elif atype == "optical_path_fan":
                analysis = run_optical_path_fan(system).model_dump(mode="json")
                if not _generic_result_has_data(analysis):
                    raise ZemaxAnalysisError("Optical path fan returned no real ZOS-API data.")
                results["optical_path_fan"] = analysis
            elif atype == "system_layout":
                analysis = run_system_layout(system).model_dump(mode="json")
                if not _generic_result_has_data(analysis):
                    raise ZemaxAnalysisError("System layout returned no real ZOS-API LDE data.")
                results["system_layout"] = analysis
            elif atype == "encircled_energy":
                analysis = run_encircled_energy(system, mode="geometric").model_dump(mode="json")
                if not _generic_result_has_data(analysis):
                    raise ZemaxAnalysisError("Encircled energy returned no real ZOS-API data.")
                results["encircled_energy"] = analysis
            elif atype == "diffraction_encircled_energy":
                analysis = run_encircled_energy(system, mode="diffraction").model_dump(mode="json")
                if not _generic_result_has_data(analysis):
                    raise ZemaxAnalysisError("Diffraction encircled energy returned no real ZOS-API data.")
                results["diffraction_encircled_energy"] = analysis
            elif atype == "cra":
                metrics = get_system_metrics(system)
                cra = metrics.get("cra", [])
                if not cra:
                    raise ZemaxAnalysisError("CRA returned no real ZOS-API data.")
                results["cra"] = {"analysis_type": "ChiefRayAngle", "data": {"cra": cra}}
            else:
                raise ZemaxAnalysisError(f"Analysis type did not produce a result: {atype}")
        except Exception as exc:
            analysis_errors[atype] = str(exc)
            continue

    if not results:
        return ToolResult.fail(
            ToolError(
                tool_name="analyze_lens",
                message="No requested analysis returned real ZOS-API data.",
                details={"analysis_errors": analysis_errors},
            )
        )
    missing = sorted(set(requested_types) - set(results))
    if missing and len(requested_types) == 1:
        return ToolResult.fail(
            ToolError(
                tool_name="analyze_lens",
                message=f"Analysis did not produce requested results: {missing}",
                details={"analysis_errors": analysis_errors},
            )
        )
    params = _build_analysis_params(system, results)
    interpretation = _build_optical_interpretation(params, results, analysis_errors)
    # 在 params/interpretation（基于完整 results 算的真实指标）算好之后，再把原始
    # 光线坐标等超长数组压成 RMS/几何半径等汇总，避免回读几十万字符的原始表。
    from opticcopilot.tools.zemax_native import _compact_analysis

    results = _compact_analysis(results)
    return ToolResult.ok(
        AnalyzeLensOutput(
            results=results,
            params=params,
            analysis_errors=analysis_errors,
            interpretation=interpretation,
            success=True,
        ).model_dump()
    )


@requires_zemax("optimize_lens")
def optimize_lens(**kwargs: Any) -> ToolResult:
    """Run lens optimization."""
    inp = OptimizeLensInput(**kwargs)
    from opticcopilot.zemax.optimizer import (
        run_global_search,
        run_hammer_optimization,
        run_local_optimization,
    )
    from opticcopilot.zemax.surfaces import configure_optimization_variables

    system, error = _load_requested_system("optimize_lens", inp.system_id)
    if error:
        return error

    strategy: dict[str, Any] = dict(inp.optimization_strategy or {})
    try:
        normalized_strategy = normalize_tool_strategy(strategy)
        variable_selection = inp.variable_selection or normalized_strategy.get("variable_selection")
        if not variable_selection:
            return ToolResult.fail(
                ToolError(
                    tool_name="optimize_lens",
                    message=(
                        "AI/user-confirmed variable_selection is required before optimization."
                    ),
                )
            )
        applied_variables = configure_optimization_variables(
            system,
            variable_plan=variable_selection,
        )
    except (TypeError, ValueError, RuntimeError, ZemaxSystemError) as exc:
        return ToolResult.fail(
            ToolError(
                tool_name="optimize_lens",
                message=str(exc),
                details={"strategy": strategy},
            )
        )

    phases: list[dict[str, Any]] = []
    data: Any | None = None
    for phase in normalized_strategy["phase_order"]:
        if phase == "local":
            result = run_local_optimization(
                system,
                algorithm=normalized_strategy["algorithm"],
                max_cycles=normalized_strategy["cycles_per_iteration"],
            )
        elif phase == "global":
            result = run_global_search(
                system,
                timeout_seconds=int(normalized_strategy.get("global_timeout_seconds", 10)),
            )
        elif phase == "hammer":
            result = run_hammer_optimization(
                system,
                timeout_seconds=int(normalized_strategy.get("hammer_timeout_seconds", 10)),
            )
        else:
            return ToolResult.fail(
                ToolError(
                    tool_name="optimize_lens",
                    message=f"Unsupported optimization phase: {phase}",
                    details={"strategy": normalized_strategy, "phases": phases},
                )
            )

        if not result.success or not result.data:
            phases.append({"name": phase, "error": result.error})
            return ToolResult.fail(
                ToolError(
                    tool_name="optimize_lens",
                    message=f"Real ZOS-API optimization phase failed: {phase}",
                    details={"strategy": normalized_strategy, "phases": phases},
                )
            )
        data = result.data
        if data.initial_merit == 0.0 and data.final_merit == 0.0:
            return ToolResult.fail(
                ToolError(
                    tool_name="optimize_lens",
                    message=(
                        "Optimization produced a zero merit function before and after. "
                        "Treating this as invalid empty ZOS-API optimization output."
                    ),
                    details={"strategy": normalized_strategy, "phase": phase},
                )
            )
        phases.append(
            {
                "name": phase,
                "initial_merit": data.initial_merit,
                "final_merit": data.final_merit,
                "improved": data.improved,
            }
        )

    if not any(bool(phase.get("improved")) for phase in phases):
        return ToolResult.fail(
            ToolError(
                tool_name="optimize_lens",
                message=(
                    "Real ZOS-API optimization phases completed but none reduced "
                    "the merit function."
                ),
                details={"strategy": normalized_strategy, "phases": phases},
            )
        )
    if data is None:
        return ToolResult.fail(
            ToolError(
                tool_name="optimize_lens",
                message="No real ZOS-API optimization phase was executed.",
                details={"strategy": normalized_strategy, "phases": phases},
            )
        )
    return ToolResult.ok(
        OptimizeLensOutput(
            before=phases[0]["initial_merit"],
            after=data.final_merit,
            improved=True,
            success=True,
        ).model_dump() | {
            "strategy": normalized_strategy,
            "phases": phases,
            "variables": applied_variables,
        }
    )
