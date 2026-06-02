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
    if data.get("series") or data.get("grids"):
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

    params["strehl"] = None
    return params


@requires_zemax("create_lens_system")
def create_lens_system(**kwargs: Any) -> ToolResult:
    """Create a new lens system."""
    inp = CreateLensSystemInput(**kwargs)
    from opticcopilot.zemax.connection import ZemaxConnection
    from opticcopilot.zemax.fields import set_fields
    from opticcopilot.zemax.aperture import resolve_aperture_spec
    from opticcopilot.zemax.system import set_aperture, set_system_title
    from opticcopilot.zemax.wavelengths import set_wavelengths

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
    return ToolResult.ok(
        OpenLensFileOutput(
            system_id=str(id(system)),
            name=getattr(system, "Title", "unknown"),
            success=True,
        ).model_dump()
    )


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
    valid_types = {
        "mtf", "spot", "ray_fan", "field_curvature",
        "distortion", "wavefront", "seidel", "relative_illumination", "cra",
    }
    invalid = set(inp.analysis_types) - valid_types
    if invalid:
        return ToolResult.fail(
            ToolError(
                tool_name="analyze_lens",
                message=f"Unknown analysis types: {invalid}. Valid: {valid_types}",
            )
        )
    implemented_types = {
        "mtf", "spot", "ray_fan", "field_curvature",
        "distortion", "wavefront", "seidel", "relative_illumination", "cra",
    }
    unsupported = set(inp.analysis_types) - implemented_types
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
        run_grid_distortion,
        run_mtf,
        run_ray_fan,
        run_relative_illumination,
        run_seidel_coefficients,
        run_spot_diagram,
        run_wavefront_map,
    )

    system, error = _load_requested_system("analyze_lens", inp.system_id)
    if error:
        return error

    results: dict[str, Any] = {}
    for atype in inp.analysis_types:
        if atype == "mtf":
            mtf = run_mtf(system).model_dump(mode="json")
            if not _mtf_result_has_data(mtf):
                return ToolResult.fail(
                    ToolError(
                        tool_name="analyze_lens",
                        message="MTF analysis returned no real data from ZOS-API.",
                    )
                )
            results["mtf"] = mtf
        elif atype == "spot":
            spot = run_spot_diagram(system).model_dump(mode="json")
            if not _spot_result_has_data(spot):
                return ToolResult.fail(
                    ToolError(
                        tool_name="analyze_lens",
                        message="Spot analysis returned no real spot data from ZOS-API.",
                    )
                )
            results["spot"] = spot
        elif atype == "ray_fan":
            analysis = run_ray_fan(system).model_dump(mode="json")
            if not _generic_result_has_data(analysis):
                return ToolResult.fail(
                    ToolError(tool_name="analyze_lens", message="Ray fan returned no real ZOS-API data.")
                )
            results["ray_fan"] = analysis
        elif atype == "field_curvature":
            analysis = run_field_curvature_distortion(system).model_dump(mode="json")
            if not _generic_result_has_data(analysis):
                return ToolResult.fail(
                    ToolError(tool_name="analyze_lens", message="Field curvature returned no real ZOS-API data.")
                )
            results["field_curvature"] = analysis
        elif atype == "distortion":
            analysis = run_grid_distortion(system).model_dump(mode="json")
            if not _generic_result_has_data(analysis):
                metrics = get_system_metrics(system)
                distortion = metrics.get("distortion", {})
                if not distortion:
                    return ToolResult.fail(
                        ToolError(tool_name="analyze_lens", message="Distortion returned no real ZOS-API data.")
                    )
                analysis = {"analysis_type": "DistortionMetrics", "data": {"distortion": distortion}}
            results["distortion"] = analysis
        elif atype == "wavefront":
            analysis = run_wavefront_map(system).model_dump(mode="json")
            if not _generic_result_has_data(analysis):
                return ToolResult.fail(
                    ToolError(tool_name="analyze_lens", message="Wavefront map returned no real ZOS-API data.")
                )
            results["wavefront"] = analysis
        elif atype == "seidel":
            analysis = run_seidel_coefficients(system).model_dump(mode="json")
            if not _generic_result_has_data(analysis):
                return ToolResult.fail(
                    ToolError(tool_name="analyze_lens", message="Seidel coefficients returned no real ZOS-API data.")
                )
            results["seidel"] = analysis
        elif atype == "relative_illumination":
            analysis = run_relative_illumination(system).model_dump(mode="json")
            if not _generic_result_has_data(analysis):
                return ToolResult.fail(
                    ToolError(tool_name="analyze_lens", message="Relative illumination returned no real ZOS-API data.")
                )
            results["relative_illumination"] = analysis
        elif atype == "cra":
            metrics = get_system_metrics(system)
            cra = metrics.get("cra", [])
            if not cra:
                return ToolResult.fail(
                    ToolError(tool_name="analyze_lens", message="CRA returned no real ZOS-API data.")
                )
            results["cra"] = {"analysis_type": "ChiefRayAngle", "data": {"cra": cra}}
        else:
            return ToolResult.fail(
                ToolError(
                    tool_name="analyze_lens",
                    message=f"Analysis type did not produce a result: {atype}",
                )
            )
    if set(results) != set(inp.analysis_types):
        missing = sorted(set(inp.analysis_types) - set(results))
        return ToolResult.fail(
            ToolError(
                tool_name="analyze_lens",
                message=f"Analysis did not produce requested results: {missing}",
            )
        )
    params = _build_analysis_params(system, results)
    return ToolResult.ok(
        AnalyzeLensOutput(results=results, params=params, success=True).model_dump()
    )


@requires_zemax("optimize_lens")
def optimize_lens(**kwargs: Any) -> ToolResult:
    """Run lens optimization."""
    inp = OptimizeLensInput(**kwargs)
    from opticcopilot.core.requirements import DesignRequirements
    from opticcopilot.zemax.merit import build_merit_function
    from opticcopilot.zemax.merit_intelligence import (
        build_intelligent_merit,
        select_strategy,
    )
    from opticcopilot.zemax.optimizer import (
        run_global_search,
        run_hammer_optimization,
        run_local_optimization,
    )
    from opticcopilot.zemax.surfaces import configure_optimization_variables

    system, error = _load_requested_system("optimize_lens", inp.system_id)
    if error:
        return error

    strategy: dict[str, Any] = {}
    if inp.requirements:
        requirements = DesignRequirements(**inp.requirements)
        merit_config = build_intelligent_merit(requirements, inp.lens_form)
        strategy = select_strategy(requirements)
        build_merit_function(system, merit_config)
        configure_optimization_variables(
            system,
            inp.lens_form,
            allow_air_gap_thickness=True,
        )
    elif inp.template_name:
        build_merit_function(system, inp.template_name)

    result = run_local_optimization(system, max_cycles=int(inp.cycles))
    if not result.success or not result.data:
        return result
    data = result.data
    if data.initial_merit == 0.0 and data.final_merit == 0.0:
        return ToolResult.fail(
            ToolError(
                tool_name="optimize_lens",
                message=(
                    "Optimization produced a zero merit function before and after. "
                    "Treating this as invalid empty ZOS-API optimization output."
                ),
            )
        )
    phases: list[dict[str, Any]] = [
        {
            "name": "local",
            "initial_merit": data.initial_merit,
            "final_merit": data.final_merit,
            "improved": data.improved,
        }
    ]

    if inp.requirements:
        global_result = run_global_search(system, timeout_seconds=10)
        if global_result.success and global_result.data:
            phases.append(
                {
                    "name": "global",
                    "initial_merit": global_result.data.initial_merit,
                    "final_merit": global_result.data.final_merit,
                    "improved": global_result.data.improved,
                }
            )
            if global_result.data.improved:
                data = global_result.data
        elif global_result.error:
            phases.append({"name": "global", "error": global_result.error})

        hammer_result = run_hammer_optimization(system, timeout_seconds=10)
        if hammer_result.success and hammer_result.data:
            phases.append(
                {
                    "name": "hammer",
                    "initial_merit": hammer_result.data.initial_merit,
                    "final_merit": hammer_result.data.final_merit,
                    "improved": hammer_result.data.improved,
                }
            )
            if hammer_result.data.improved:
                data = hammer_result.data
        elif hammer_result.error:
            phases.append({"name": "hammer", "error": hammer_result.error})

    if not any(bool(phase.get("improved")) for phase in phases):
        return ToolResult.fail(
            ToolError(
                tool_name="optimize_lens",
                message=(
                    "Real ZOS-API optimization phases completed but none reduced "
                    "the merit function."
                ),
                details={"strategy": strategy, "phases": phases},
            )
        )
    return ToolResult.ok(
        OptimizeLensOutput(
            before=phases[0]["initial_merit"],
            after=data.final_merit,
            improved=True,
            success=True,
        ).model_dump() | {"strategy": strategy, "phases": phases}
    )
