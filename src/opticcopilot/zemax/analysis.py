"""Zemax analysis operations (MTF, Ray Fan, Spot Diagram)."""

from __future__ import annotations

import json
import re
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from opticcopilot.core.logging_config import get_logger
from opticcopilot.core.types import (
    AnalysisResult,
    GenericAnalysisResult,
    MTFResult,
    SpotDiagramResult,
)
from opticcopilot.zemax.exceptions import ZemaxAnalysisError
from opticcopilot.zemax.utils import _unwrap_system
from opticcopilot.zemax.parsers import (
    parse_efl,
    parse_f_number,
    parse_ttl,
    parse_rms_spot,
    parse_mtf_data,
    parse_distortion,
    parse_cra,
    parse_image_height,
)

logger = get_logger(__name__)

_SAMPLING_MAP = {
    "32x32": 1,
    "64x64": 2,
    "128x128": 3,
    "256x256": 4,
    "512x512": 5,
    "1024x1024": 6,
    "2048x2048": 7,
    "4096x4096": 8,
}


def _get_system_name(system: Any) -> str:
    """Try to extract the system name from a ZOS-API system object."""
    try:
        return str(system.SystemData.Title)
    except Exception:
        return "Unknown"


def _save_json(data: dict[str, Any], path: Path) -> None:
    """Save dictionary to JSON file."""
    path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")


def run_mtf(
    system: Any,
    sampling: str = "32x32",
    max_frequency: float | None = None,
    field: int | None = None,
    wavelength: int | None = None,
    output_dir: str | None = None,
) -> MTFResult:
    """Run MTF analysis on the given optical system.

    Args:
        system: Optical system interface (or connection wrapper).
        sampling: Grid sampling string (e.g. "32x32", "64x64", ...).
        max_frequency: Maximum spatial frequency in cycles/mm.
        field: Field point index (None = all fields).
        wavelength: Wavelength index (None = all wavelengths).
        output_dir: If provided, save plot and raw data to this directory.

    Returns:
        MTFResult with modulation transfer data.

    Raises:
        ZemaxAnalysisError: If the analysis cannot be run or ZOS-API is unavailable.
    """
    logger.info(
        "Starting MTF analysis",
        sampling=sampling,
        max_frequency=max_frequency,
        field=field,
        wavelength=wavelength,
    )

    # ZOS-API path (lazy import; safe on non-Windows test collection).
    sys = _unwrap_system(system)
    logger.debug("Using ZOS-API MTF path")
    try:
        raw = _run_mtf_zosapi(
            sys,
            sampling=sampling,
            max_frequency=max_frequency,
            field=field,
            wavelength=wavelength,
        )
    except Exception as exc:
        logger.error("ZOS-API MTF analysis failed", error=str(exc))
        raise ZemaxAnalysisError(f"MTF analysis failed: {exc}") from exc

    result = _parse_mtf_result(raw, sys)
    if output_dir:
        _save_mtf_outputs(result, output_dir)
    logger.info("MTF analysis completed (ZOS-API path)")
    return result


def _run_mtf_zosapi(
    system: Any,
    sampling: str,
    max_frequency: float | None,
    field: int | None,
    wavelength: int | None,
) -> dict[str, Any]:
    """Execute MTF through the real ZOS-API."""
    try:
        import ZOSAPI  # type: ignore[import-not-found]
    except ImportError as exc:
        raise ZemaxAnalysisError("ZOS-API (pythonnet) is not available") from exc

    if hasattr(system.Analyses, "New_FftMtf"):
        analysis = system.Analyses.New_FftMtf()
    else:
        analysis = system.Analyses.New_Analysis(
            ZOSAPI.Analysis.AnalysisIDM.FftMtf
        )

    settings = analysis.GetSettings()
    if hasattr(settings, "SampleSize"):
        settings.SampleSize = _resolve_sample_size(ZOSAPI, sampling)
    elif hasattr(settings, "Sampling"):
        settings.Sampling = _SAMPLING_MAP.get(sampling, _SAMPLING_MAP["32x32"])
    if max_frequency is not None and hasattr(settings, "MaximumFrequency"):
        settings.MaximumFrequency = max_frequency
    elif max_frequency is not None and hasattr(settings, "MaxFrequency"):
        settings.MaxFrequency = max_frequency
    if field is not None and hasattr(settings, "Field"):
        settings.Field = field + 1  # ZOS-API uses 1-based indexing
    if wavelength is not None and hasattr(settings, "Wavelength"):
        settings.Wavelength = wavelength + 1

    analysis.ApplyAndWaitForCompletion()

    results = analysis.GetResults()

    raw: dict[str, Any] = {
        "frequencies": [],
        "mtf_values": {},
        "field_data": {},
    }

    if getattr(results, "NumberOfDataSeries", 0):
        for series_num in range(int(results.NumberOfDataSeries)):
            series = results.GetDataSeries(series_num)
            label = str(getattr(series, "Description", "") or getattr(series, "Title", "") or f"series_{series_num + 1}")
            freqs = _extract_series_x(series)
            y_rows = _extract_series_y_rows(series)
            series_labels = _extract_series_labels(series)
            raw["frequencies"] = freqs
            if y_rows:
                for row_idx, vals in enumerate(y_rows):
                    row_label = (
                        f"{label} {series_labels[row_idx]}"
                        if row_idx < len(series_labels)
                        else (label if len(y_rows) == 1 else f"{label}_{row_idx + 1}")
                    )
                    raw["mtf_values"][row_label] = vals
            else:
                raw["mtf_values"][label] = []
    else:
        data = getattr(results, "DataSeries", None)
        if data is not None:
            for series in data:
                label = str(getattr(series, "Label", "series"))
                freqs: list[float] = []
                vals: list[float] = []
                for i in range(series.XData.Length):
                    freqs.append(float(series.XData[i]))
                    vals.append(float(series.YData[i]))
                raw["frequencies"] = freqs
                raw["mtf_values"][label] = vals

    # Attempt to extract per-field summary from DataGrids if present.
    try:
        grid = results.DataGrids
        if grid is not None and hasattr(grid, "__iter__"):
            for g in grid:
                raw["field_data"][str(g.Title)] = {
                    "rows": g.NRows,
                    "cols": g.NColumns,
                }
    except Exception:
        logger.warning("Failed to extract MTF field data from DataGrids", exc_info=True)

    return raw


def _resolve_sample_size(zosapi: Any, sampling: str) -> Any:
    """Map sampling text to ZOSAPI.Analysis.SampleSizes."""
    token = sampling if sampling in _SAMPLING_MAP else "32x32"
    enum_name = "S_" + token.replace("x", "x")
    try:
        return getattr(zosapi.Analysis.SampleSizes, enum_name)
    except Exception:
        return getattr(zosapi.Analysis.SampleSizes, "S_32x32")


def _extract_series_x(series: Any) -> list[float]:
    try:
        return [float(v) for v in series.XData.Data]
    except Exception:
        try:
            return [float(series.XData[i]) for i in range(series.XData.Length)]
        except Exception:
            return []


def _extract_series_y_rows(series: Any) -> list[list[float]]:
    ydata = series.YData
    try:
        rows = int(ydata.Rows)
        cols = int(ydata.Cols)
        return [
            [float(ydata.GetValueAt(row, col)) for row in range(rows)]
            for col in range(cols)
        ]
    except Exception:
        try:
            data = ydata.Data
            rows = int(ydata.Rows)
            cols = int(ydata.Cols)
            return [
                [float(data[row, col]) for row in range(rows)]
                for col in range(cols)
            ]
        except Exception:
            return []


def _extract_series_labels(series: Any) -> list[str]:
    try:
        return [str(v) for v in series.SeriesLabels]
    except Exception:
        return []


def _parse_mtf_result(raw: Any, system: Any) -> MTFResult:
    """Convert raw MTF data into a typed MTFResult.

    Accepts either a dict (from ZOS-API parsing) or an existing MTFResult.
    """
    if isinstance(raw, MTFResult):
        # If it already has mtf_values but they're empty, try parsing via parsers
        if not raw.mtf_values and hasattr(raw, 'data') and raw.data:
            parsed_mtf = parse_mtf_data(raw)
            if parsed_mtf:
                raw.mtf_values = parsed_mtf
        return raw

    if isinstance(raw, dict):
        frequencies = raw.get("frequencies", [])
        mtf_values = raw.get("mtf_values", {})
        field_data = raw.get("field_data", {})
    else:
        raise ZemaxAnalysisError("MTF parser expected real ZOS-API result data")

    return MTFResult(
        analysis_type="MTF",
        data={"sampling": "32x32"},
        timestamp=datetime.now(timezone.utc),
        system_name=_get_system_name(system),
        frequencies=list(frequencies),
        mtf_values=dict(mtf_values),
        field_data=dict(field_data),
    )


def _save_mtf_outputs(result: MTFResult, output_dir: str) -> None:
    """Persist MTF plot and raw data to *output_dir*."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    # Raw JSON data
    data_path = out / "mtf_data.json"
    _save_json(result.model_dump(mode="json"), data_path)
    logger.info("Saved MTF raw data", path=str(data_path))

    # Simple text plot
    plot_path = out / "mtf_plot.txt"
    lines = [f"System: {result.system_name}", f"Type: {result.analysis_type}", ""]
    lines.append("Frequencies (cycles/mm)\tMTF")
    for label, values in result.mtf_values.items():
        lines.append(f"\nSeries: {label}")
        for freq, mtf in zip(result.frequencies, values):
            lines.append(f"{freq:.4f}\t{mtf:.6f}")
    plot_path.write_text("\n".join(lines), encoding="utf-8")
    logger.info("Saved MTF plot", path=str(plot_path))


def run_ray_fan(
    system: Any,
    field: int | None = None,
    wavelength: int | None = None,
    output_dir: str | None = None,
) -> AnalysisResult:
    """Run ray fan analysis on the given optical system.

    Args:
        system: Optical system interface (or connection wrapper).
        field: Field point index (None = all fields).
        wavelength: Wavelength index (None = all wavelengths).
        output_dir: If provided, save raw data to this directory.

    Returns:
        AnalysisResult with ray error data.

    Raises:
        ZemaxAnalysisError: If the analysis cannot be run or ZOS-API is unavailable.
    """
    logger.info(
        "Starting ray fan analysis",
        field=field,
        wavelength=wavelength,
    )

    # ZOS-API path
    sys = _unwrap_system(system)
    logger.debug("Using ZOS-API ray fan path")
    try:
        raw = _run_ray_fan_zosapi(sys, field=field, wavelength=wavelength)
    except Exception as exc:
        logger.error("ZOS-API ray fan analysis failed", error=str(exc))
        raise ZemaxAnalysisError(f"Ray fan analysis failed: {exc}") from exc

    result = _parse_analysis_result(raw, sys, "RayFan")
    if output_dir:
        _save_analysis_outputs(result, output_dir)
    logger.info("Ray fan analysis completed (ZOS-API path)")
    return result


def _run_ray_fan_zosapi(
    system: Any,
    field: int | None,
    wavelength: int | None,
) -> dict[str, Any]:
    """Execute ray fan through the real ZOS-API."""
    try:
        import ZOSAPI
    except ImportError as exc:
        raise ZemaxAnalysisError("ZOS-API (pythonnet) is not available") from exc

    analysis = system.Analyses.New_Analysis(
        ZOSAPI.Analysis.AnalysisIDM.RayFan
    )

    settings = analysis.GetSettings()
    if field is not None and hasattr(settings, "Field"):
        settings.Field = field + 1
    if wavelength is not None and hasattr(settings, "Wavelength"):
        settings.Wavelength = wavelength + 1

    analysis.ApplyAndWaitForCompletion()
    results = analysis.GetResults()

    raw: dict[str, Any] = {"series": []}
    try:
        count = int(getattr(results, "NumberOfDataSeries", 0) or 0)
        for index in range(count):
            raw["series"].append(_extract_data_series(results.GetDataSeries(index)))
    except Exception as exc:
        logger.warning("Failed to extract ray fan numbered data series: %s", exc)

    data_series = getattr(results, "DataSeries", None)
    if data_series is not None and not raw["series"]:
        try:
            for series in data_series:
                raw["series"].append(_extract_data_series(series))
        except Exception as exc:
            logger.warning("Failed to extract ray fan iterable data series: %s", exc)

    if not raw["series"]:
        try:
            raw = _run_generic_zosapi_analysis(system, "RayFan")
        except Exception as exc:
            logger.warning("Failed to extract ray fan generic results: %s", exc)

    return raw


def _parse_analysis_result(raw: Any, system: Any, analysis_type: str) -> AnalysisResult:
    """Convert raw analysis data into a typed AnalysisResult."""
    if isinstance(raw, AnalysisResult):
        return raw

    if isinstance(raw, dict):
        data = dict(raw)
    else:
        data = {"raw": str(raw)}

    return GenericAnalysisResult(
        analysis_type=analysis_type,
        data=data,
        timestamp=datetime.now(timezone.utc),
        system_name=_get_system_name(system),
    )


def _save_analysis_outputs(result: AnalysisResult, output_dir: str) -> None:
    """Persist generic analysis raw data to *output_dir*."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    data_path = out / f"{result.analysis_type.lower()}_data.json"
    _save_json(result.model_dump(mode="json"), data_path)
    logger.info("Saved analysis raw data", path=str(data_path), analysis_type=result.analysis_type)


def run_field_curvature_distortion(system: Any, output_dir: str | None = None) -> AnalysisResult:
    """Run real Field Curvature and Distortion analysis through ZOS-API."""
    return _run_named_zosapi_analysis(
        system,
        analysis_id_name="FieldCurvatureAndDistortion",
        analysis_type="FieldCurvatureAndDistortion",
        output_dir=output_dir,
    )


def run_longitudinal_aberration(system: Any, output_dir: str | None = None) -> AnalysisResult:
    """Run real Longitudinal Aberration analysis through ZOS-API."""
    return _run_named_zosapi_analysis(
        system,
        analysis_id_name="LongitudinalAberration",
        analysis_type="LongitudinalAberration",
        output_dir=output_dir,
    )


def run_lateral_color(system: Any, output_dir: str | None = None) -> AnalysisResult:
    """Run real Lateral Color analysis through ZOS-API."""
    return _run_named_zosapi_analysis(
        system,
        analysis_id_name="LateralColor",
        analysis_type="LateralColor",
        output_dir=output_dir,
    )


def run_zernike_standard_coefficients(system: Any, output_dir: str | None = None) -> AnalysisResult:
    """Run real Zernike Standard Coefficients analysis through ZOS-API."""
    return _run_named_zosapi_analysis(
        system,
        analysis_id_name="ZernikeStandardCoefficients",
        analysis_type="ZernikeStandardCoefficients",
        output_dir=output_dir,
    )


def run_full_field_aberration(system: Any, output_dir: str | None = None) -> AnalysisResult:
    """Run real Full Field Aberration analysis through ZOS-API."""
    return _run_named_zosapi_analysis(
        system,
        analysis_id_name="FullFieldAberration",
        analysis_type="FullFieldAberration",
        output_dir=output_dir,
    )


def run_polarization_pupil_map(system: Any, output_dir: str | None = None) -> AnalysisResult:
    """Run real Polarization Pupil Map analysis through ZOS-API."""
    return _run_named_zosapi_analysis(
        system,
        analysis_id_name="PolarizationPupilMap",
        analysis_type="PolarizationPupilMap",
        output_dir=output_dir,
    )


def run_seidel_diagram(system: Any, output_dir: str | None = None) -> AnalysisResult:
    """Run real Seidel Diagram analysis through ZOS-API."""
    return _run_named_zosapi_analysis(
        system,
        analysis_id_name="SeidelDiagram",
        analysis_type="SeidelDiagram",
        output_dir=output_dir,
    )


def run_optical_path_fan(system: Any, output_dir: str | None = None) -> AnalysisResult:
    """Run real Optical Path Fan analysis through ZOS-API."""
    return _run_named_zosapi_analysis(
        system,
        analysis_id_name="OpticalPathFan",
        analysis_type="OpticalPathFan",
        output_dir=output_dir,
    )


def run_system_layout(system: Any, output_dir: str | None = None) -> AnalysisResult:
    """Extract real LDE prescription data for 2D/3D system layout views."""
    sys = _unwrap_system(system)
    try:
        raw = _extract_system_layout_zosapi(sys)
    except Exception as exc:
        raise ZemaxAnalysisError(f"System layout extraction failed: {exc}") from exc
    result = _parse_analysis_result(raw, sys, "SystemLayout")
    if not raw.get("surfaces"):
        raise ZemaxAnalysisError("System layout returned no real LDE surfaces")
    if output_dir:
        _save_analysis_outputs(result, output_dir)
    return result


def run_grid_distortion(system: Any, output_dir: str | None = None) -> AnalysisResult:
    """Run real Grid Distortion analysis through ZOS-API."""
    return _run_named_zosapi_analysis(
        system,
        analysis_id_name="GridDistortion",
        analysis_type="GridDistortion",
        output_dir=output_dir,
    )


def run_wavefront_map(system: Any, output_dir: str | None = None) -> AnalysisResult:
    """Run real Wavefront Map analysis through ZOS-API."""
    return _run_named_zosapi_analysis(
        system,
        analysis_id_name="WavefrontMap",
        analysis_type="WavefrontMap",
        output_dir=output_dir,
    )


def run_seidel_coefficients(system: Any, output_dir: str | None = None) -> AnalysisResult:
    """Run real Seidel Coefficients analysis through ZOS-API."""
    return _run_named_zosapi_analysis(
        system,
        analysis_id_name="SeidelCoefficients",
        analysis_type="SeidelCoefficients",
        output_dir=output_dir,
    )


def run_relative_illumination(system: Any, output_dir: str | None = None) -> AnalysisResult:
    """Run real Relative Illumination analysis through ZOS-API."""
    return _run_named_zosapi_analysis(
        system,
        analysis_id_name="RelativeIllumination",
        analysis_type="RelativeIllumination",
        output_dir=output_dir,
    )


def run_encircled_energy(
    system: Any,
    mode: str = "geometric",
    output_dir: str | None = None,
) -> AnalysisResult:
    """Run real Encircled Energy analysis through ZOS-API.

    v242 installations expose this analysis under different IDM names depending
    on mode.  Each candidate is checked against the real ZOSAPI enum; if none is
    present the function fails explicitly.
    """
    normalized = str(mode or "geometric").strip().lower()
    candidates = (
        ("GeometricEncircledEnergy", "GeometricEncircledEnergy")
        if normalized.startswith("geo")
        else ("DiffractionEncircledEnergy", "DiffractionEncircledEnergy")
    )
    try:
        return _run_named_zosapi_analysis(
            system,
            analysis_id_name=candidates[0],
            analysis_type=candidates[1],
            output_dir=output_dir,
        )
    except ZemaxAnalysisError as exc:
        raise ZemaxAnalysisError(
            f"{candidates[1]} is not available or returned no real data: {exc}"
        ) from exc


def _run_named_zosapi_analysis(
    system: Any,
    *,
    analysis_id_name: str,
    analysis_type: str,
    output_dir: str | None = None,
) -> AnalysisResult:
    sys = _unwrap_system(system)
    try:
        raw = _run_generic_zosapi_analysis(sys, analysis_id_name)
    except Exception as exc:
        raise ZemaxAnalysisError(f"{analysis_type} analysis failed: {exc}") from exc
    result = _parse_analysis_result(raw, sys, analysis_type)
    if not _generic_analysis_has_data(result):
        raise ZemaxAnalysisError(
            f"{analysis_type} analysis returned no real ZOS-API data"
        )
    if output_dir:
        _save_analysis_outputs(result, output_dir)
    return result


def _run_generic_zosapi_analysis(system: Any, analysis_id_name: str) -> dict[str, Any]:
    try:
        import ZOSAPI  # type: ignore[import-not-found]
    except ImportError as exc:
        raise ZemaxAnalysisError("ZOS-API (pythonnet) is not available") from exc

    analysis_id = getattr(ZOSAPI.Analysis.AnalysisIDM, analysis_id_name, None)
    if analysis_id is None:
        raise ZemaxAnalysisError(f"AnalysisIDM.{analysis_id_name} is not available")

    analysis = system.Analyses.New_Analysis(analysis_id)
    analysis.ApplyAndWaitForCompletion()
    results = analysis.GetResults()
    raw = _extract_generic_results(results)
    text = _extract_text_file(results, analysis_id_name)
    if text:
        raw["text"] = text
        if analysis_id_name == "SeidelCoefficients":
            raw["parsed"] = {"seidel": _parse_seidel_text(text)}
        elif analysis_id_name == "ZernikeStandardCoefficients":
            raw["parsed"] = {"zernike": _parse_zernike_text(text)}
    try:
        analysis.Close()
    except Exception:
        pass
    return raw


def _extract_generic_results(results: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {"series": [], "grids": [], "scatter": [], "properties": {}}
    try:
        count = int(getattr(results, "NumberOfDataSeries", 0) or 0)
        for index in range(count):
            raw["series"].append(_extract_data_series(results.GetDataSeries(index)))
    except Exception:
        pass

    data_series = getattr(results, "DataSeries", None)
    if data_series is not None and not raw["series"]:
        try:
            for series in data_series:
                raw["series"].append(_extract_data_series(series))
        except Exception:
            pass

    data_grids = getattr(results, "DataGrids", None)
    if data_grids is not None:
        try:
            for grid in data_grids:
                raw["grids"].append(_extract_data_grid(grid))
        except Exception:
            pass

    try:
        count = int(getattr(results, "NumberOfDataScatterPoints", 0) or 0)
        for index in range(count):
            raw["scatter"].append(_extract_scatter_points(results.GetDataScatterPoint(index)))
    except Exception:
        pass

    data_scatter = getattr(results, "DataScatterPoints", None)
    if data_scatter is not None and not raw["scatter"]:
        try:
            for scatter in data_scatter:
                raw["scatter"].append(_extract_scatter_points(scatter))
        except Exception:
            pass

    try:
        count = int(getattr(results, "NumberOfDataScatterPointsRgb", 0) or 0)
        for index in range(count):
            raw["scatter"].append(_extract_scatter_points(results.GetDataScatterPointRgb(index)))
    except Exception:
        pass

    for name in dir(results):
        if name.startswith("_") or name in {"DataSeries", "DataGrids"}:
            continue
        try:
            value = getattr(results, name)
        except Exception:
            continue
        if callable(value):
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            raw["properties"][name] = value
    return raw


def _extract_text_file(results: Any, analysis_id_name: str) -> str:
    get_text_file = getattr(results, "GetTextFile", None)
    if not callable(get_text_file):
        return ""

    path = Path(tempfile.gettempdir()) / f"opticcopilot_{analysis_id_name}_{uuid.uuid4().hex}.txt"
    try:
        ok = get_text_file(str(path.resolve()))
        if not ok or not path.exists():
            return ""
        for encoding in ("utf-16", "utf-8-sig", "utf-8"):
            try:
                return path.read_text(encoding=encoding)
            except UnicodeDecodeError:
                continue
        return path.read_text(errors="replace")
    except Exception:
        return ""
    finally:
        try:
            path.unlink(missing_ok=True)
        except Exception:
            pass


def _parse_seidel_text(text: str) -> dict[str, float]:
    labels = ["SPHA", "COMA", "ASTI", "FCUR", "DIST", "CLA", "CTR"]
    in_primary_section = False
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if "Seidel" in stripped or "\u8d5b\u5fb7\u5c14\u50cf\u5dee\u7cfb\u6570" in stripped:
            in_primary_section = True
            continue
        if in_primary_section and ("\u6ce2\u957f" in stripped or "W040" in stripped):
            break
        if in_primary_section and (stripped.startswith("Total") or stripped.startswith("\u7d2f\u8ba1")):
            values = [float(item) for item in re.findall(r"[-+]?\d+\.\d+(?:[Ee][-+]?\d+)?", stripped)]
            if len(values) >= len(labels):
                return dict(zip(labels, values[: len(labels)], strict=False))
    return {}


def _parse_zernike_text(text: str) -> dict[str, Any]:
    parsed: dict[str, Any] = {"coefficients": {}}
    strehl_values: list[float] = []
    rms_values: list[float] = []
    pv_values: list[float] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        values = [
            float(item)
            for item in re.findall(r"[-+]?\d+\.\d+(?:[Ee][-+]?\d+)?", stripped)
        ]
        if "Est" in stripped and values:
            strehl_values.append(values[-1])
        if "RMS" in stripped and values:
            rms_values.append(values[-1])
        if values and ("PV" in stripped or "\u5cf0" in stripped or "\u00e5\u00b3\u00b0" in stripped):
            pv_values.append(values[-1])
        z_match = re.match(r"Z\s+(\d+)\s+([-+]?\d+\.\d+(?:[Ee][-+]?\d+)?)", stripped)
        if z_match:
            parsed["coefficients"][f"Z{int(z_match.group(1))}"] = float(z_match.group(2))
    if strehl_values:
        parsed["strehl_estimated"] = strehl_values[-1]
        parsed["strehl_values"] = strehl_values
    if rms_values:
        parsed["rms_wavefront_waves"] = rms_values[0]
        parsed["rms_wavefront_values"] = rms_values
        if len(rms_values) > 2:
            parsed["rms_fit_error_waves"] = rms_values[-1]
    if pv_values:
        parsed["pv_wavefront_waves"] = pv_values[-1]
        parsed["pv_wavefront_values"] = pv_values
    return parsed


def _extract_data_series(series: Any) -> dict[str, Any]:
    return {
        "description": str(
            getattr(series, "Description", "")
            or getattr(series, "Title", "")
            or getattr(series, "Label", "")
        ),
        "x": _extract_series_x(series),
        "y": _extract_series_y_rows(series),
        "labels": _extract_series_labels(series),
    }


def _extract_data_grid(grid: Any) -> dict[str, Any]:
    values: list[list[float | str | None]] = []
    rows = int(getattr(grid, "NRows", 0) or 0)
    cols = int(getattr(grid, "NColumns", 0) or 0)
    for row in range(rows):
        current: list[float | str | None] = []
        for col in range(cols):
            value = None
            try:
                value = grid.Values[row][col]
            except Exception:
                try:
                    value = grid.GetValue(row, col)
                except Exception:
                    value = None
            try:
                current.append(float(value))
            except (TypeError, ValueError):
                current.append(str(value) if value is not None else None)
        values.append(current)
    return {
        "title": str(getattr(grid, "Title", "") or ""),
        "header": str(getattr(grid, "Header", "") or ""),
        "footer": str(getattr(grid, "Footer", "") or ""),
        "rows": rows,
        "cols": cols,
        "values": values,
    }


def _extract_system_layout_zosapi(system: Any) -> dict[str, Any]:
    """Read the current Lens Data Editor through ZOS-API without inventing rows."""
    try:
        import ZOSAPI  # type: ignore[import-not-found]
    except ImportError as exc:
        raise ZemaxAnalysisError("ZOS-API (pythonnet) is not available") from exc

    lde = system.LDE
    surface_count = int(getattr(lde, "NumberOfSurfaces", 0) or 0)
    if surface_count <= 0:
        raise ZemaxAnalysisError("LDE reports zero surfaces")

    columns = getattr(getattr(ZOSAPI, "Editors", None), "LDE", None)
    surface_column = getattr(columns, "SurfaceColumn", None)

    surfaces: list[dict[str, Any]] = []
    cumulative_z = 0.0
    stop_surface = None
    try:
        stop_surface = int(system.SystemData.Aperture.StopSurface)
    except Exception:
        stop_surface = None

    for index in range(surface_count):
        row = lde.GetSurfaceAt(index)
        radius = _surface_double(row, surface_column, "Radius", "Radius")
        thickness = _surface_double(row, surface_column, "Thickness", "Thickness")
        semidiameter = _surface_double(
            row,
            surface_column,
            "SemiDiameter",
            "SemiDiameter",
            "Semi_Diameter",
        )
        conic = _surface_double(row, surface_column, "Conic", "Conic")
        glass = _surface_text(row, surface_column, "Material", "Glass")
        comment = _surface_text(row, surface_column, "Comment", "Comment")
        surface_type = _surface_text(row, surface_column, "Type", "Type")
        if not surface_type:
            surface_type = str(getattr(row, "TypeName", "") or getattr(row, "SurfaceType", "") or "")

        is_stop = False
        try:
            is_stop = bool(getattr(row, "IsStop", False))
        except Exception:
            pass
        if stop_surface is not None and index == stop_surface:
            is_stop = True

        if index > 0:
            prev_thickness = surfaces[-1].get("thickness")
            if isinstance(prev_thickness, (int, float)):
                cumulative_z += float(prev_thickness)

        surfaces.append(
            {
                "index": index,
                "label": "OBJ" if index == 0 else ("IMG" if index == surface_count - 1 else str(index)),
                "type": surface_type,
                "comment": comment,
                "radius": radius,
                "thickness": thickness,
                "semi_diameter": semidiameter,
                "diameter": semidiameter * 2.0 if isinstance(semidiameter, (int, float)) else None,
                "glass": glass,
                "conic": conic,
                "is_stop": is_stop,
                "z": cumulative_z,
            }
        )

    glasses = sorted(
        {
            str(surface.get("glass")).strip()
            for surface in surfaces
            if str(surface.get("glass") or "").strip()
        }
    )
    return {
        "surfaces": surfaces,
        "surface_count": surface_count,
        "optical_surface_count": max(0, surface_count - 2),
        "glass_count": len(glasses),
        "glasses": glasses,
        "stop_surface": stop_surface,
        "units": "mm",
    }


def _surface_cell(row: Any, surface_column: Any, *names: str) -> Any:
    if surface_column is None:
        return None
    get_cell = getattr(row, "GetSurfaceCell", None)
    if not callable(get_cell):
        return None
    for name in names:
        column = getattr(surface_column, name, None)
        if column is None:
            continue
        try:
            return get_cell(column)
        except Exception:
            continue
    return None


def _surface_double(row: Any, surface_column: Any, *names: str) -> float | None:
    cell = _surface_cell(row, surface_column, *names)
    sources: list[Any] = []
    if cell is not None:
        sources.extend(
            [
                _safe_attr(cell, "DoubleValue"),
                _safe_attr(cell, "IntegerValue"),
                _safe_attr(cell, "Value"),
            ]
        )
    sources.extend(_safe_attr(row, name) for name in names)
    for source in sources:
        try:
            return float(source)
        except (TypeError, ValueError):
            continue
    return None


def _surface_text(row: Any, surface_column: Any, *names: str) -> str:
    cell = _surface_cell(row, surface_column, *names)
    sources: list[Any] = []
    if cell is not None:
        sources.extend(
            [
                _safe_attr(cell, "StringValue"),
                _safe_attr(cell, "Value"),
                _safe_attr(cell, "DoubleValue"),
                _safe_attr(cell, "IntegerValue"),
            ]
        )
    sources.extend(_safe_attr(row, name) for name in names)
    for source in sources:
        if source is None:
            continue
        text = str(source).strip()
        if text:
            return text
    return ""


def _safe_attr(obj: Any, name: str) -> Any:
    try:
        return getattr(obj, name, None)
    except Exception:
        return None


def _extract_scatter_points(scatter: Any) -> dict[str, Any]:
    points: list[dict[str, float | str | None]] = []
    count = int(getattr(scatter, "NumPoints", 0) or 0)
    for index in range(count):
        point = None
        try:
            point = scatter.GetPoint(index)
        except Exception:
            try:
                point = scatter.Points[index]
            except Exception:
                point = None
        if point is None:
            continue
        item: dict[str, float | str | None] = {}
        for key in ("X", "Y", "Value"):
            value = getattr(point, key, None)
            try:
                item[key.lower()] = float(value)
            except (TypeError, ValueError):
                item[key.lower()] = str(value) if value is not None else None
        points.append(item)
    return {
        "description": str(getattr(scatter, "Description", "") or ""),
        "x_label": str(getattr(scatter, "XLabel", "") or ""),
        "y_label": str(getattr(scatter, "YLabel", "") or ""),
        "value_label": str(getattr(scatter, "ValueLabel", "") or ""),
        "num_points": count,
        "points": points,
    }


def _generic_analysis_has_data(result: AnalysisResult) -> bool:
    data = getattr(result, "data", {}) or {}
    if not isinstance(data, dict):
        return False
    if data.get("series") or data.get("grids") or data.get("scatter"):
        return True
    if data.get("parsed") or data.get("text"):
        return True
    properties = data.get("properties", {})
    return bool(properties)


def run_spot_diagram(
    system: Any,
    field: int | None = None,
    wavelength: int | None = None,
    reference: str = "chief",
    output_dir: str | None = None,
) -> SpotDiagramResult:
    """Run spot diagram analysis on the given optical system.

    Args:
        system: Optical system interface (or connection wrapper).
        field: Field point index (None = all fields).
        wavelength: Wavelength index (None = all wavelengths).
        reference: Reference point for spot diagram ("chief" or "centroid").
        output_dir: If provided, save plot and raw data to this directory.

    Returns:
        SpotDiagramResult with ray intersection coordinates and radii.

    Raises:
        ZemaxAnalysisError: If the analysis cannot be run or ZOS-API is unavailable.
    """
    logger.info(
        "Starting spot diagram analysis",
        field=field,
        wavelength=wavelength,
        reference=reference,
    )

    # ZOS-API path
    sys = _unwrap_system(system)
    logger.debug("Using ZOS-API spot diagram path")
    try:
        raw = _run_spot_diagram_zosapi(
            sys,
            field=field,
            wavelength=wavelength,
            reference=reference,
        )
    except Exception as exc:
        logger.error("ZOS-API spot diagram analysis failed", error=str(exc))
        raise ZemaxAnalysisError(
            f"Spot diagram analysis failed: {exc}"
        ) from exc

    try:
        result = _parse_spot_diagram_result(raw, sys)
    except Exception as exc:
        logger.error("Failed to parse spot diagram results", error=str(exc))
        raise ZemaxAnalysisError(
            f"Failed to parse spot diagram results: {exc}"
        ) from exc

    if output_dir:
        _save_spot_outputs(result, output_dir)
    logger.info("Spot diagram analysis completed (ZOS-API path)")
    return result


def _run_spot_diagram_zosapi(
    system: Any,
    field: int | None,
    wavelength: int | None,
    reference: str,
) -> dict[str, Any]:
    """Execute spot diagram through the real ZOS-API."""
    try:
        import ZOSAPI
    except ImportError as exc:
        raise ZemaxAnalysisError("ZOS-API (pythonnet) is not available") from exc

    # Prefer the typed ZOS-API constructor when present, then use generic analysis.
    try:
        analysis = system.Analyses.New_ZRD_Analysis(
            ZOSAPI.Analysis.AnalysisIDM.StandardSpot
        )
    except (AttributeError, TypeError):
        analysis = system.Analyses.New_Analysis(
            ZOSAPI.Analysis.AnalysisIDM.StandardSpot
        )

    settings = analysis.GetSettings()
    if field is not None and hasattr(settings, "Field"):
        settings.Field = field + 1
    if wavelength is not None and hasattr(settings, "Wavelength"):
        settings.Wavelength = wavelength + 1
    if hasattr(settings, "Reference"):
        _set_spot_reference(settings, reference)
    if hasattr(settings, "ReferTo"):
        _set_spot_reference(settings, reference)
    try:
        settings.ColorRaysBy = ZOSAPI.Analysis.Settings.Spot.ColorRaysBy.Wavelength
    except Exception:
        try:
            settings.ColorRaysBy = ZOSAPI.Analysis.Settings.Spot.ColorRaysBy.Waves
        except Exception:
            pass
    try:
        settings.Pattern = ZOSAPI.Analysis.Settings.Spot.Patterns.Hexapolar
    except Exception:
        pass
    try:
        if hasattr(settings, "RayDensity"):
            settings.RayDensity = max(int(getattr(settings, "RayDensity", 6) or 6), 12)
    except Exception:
        pass
    try:
        if hasattr(settings, "UseSymbols"):
            settings.UseSymbols = True
    except Exception:
        pass

    analysis.ApplyAndWaitForCompletion()
    results = analysis.GetResults()

    raw: dict[str, Any] = {
        "coordinates": {},
        "scatter": [],
        "rms_radius": {},
        "geo_radius": {},
        "field_positions": [],
    }

    # Extract field positions from system data
    try:
        system_data = system.SystemData
        fields = system_data.Fields
        for i in range(fields.NumberOfFields):
            fld = fields.GetField(i + 1)
            raw["field_positions"].append((float(fld.X), float(fld.Y)))
    except Exception:
        logger.warning("Failed to extract field positions from system data", exc_info=True)

    spot_data = getattr(results, "SpotData", None)
    if spot_data is not None:
        try:
            for field_idx in range(1, int(spot_data.NumberOfFields) + 1):
                field_key = f"field_{field_idx}"
                raw["rms_radius"][field_key] = float(
                    spot_data.GetRMSSpotSizeFor(field_idx, 1)
                )
                raw["geo_radius"][field_key] = float(
                    spot_data.GetGeoSpotSizeFor(field_idx, 1)
                )
                if field_key not in raw["coordinates"]:
                    raw["coordinates"][field_key] = {"x": [], "y": [], "value": []}
        except Exception:
            logger.warning("Failed to extract spot diagram SpotData", exc_info=True)

    try:
        scatter_sets = _extract_result_scatter_sets(results)
        raw["scatter"] = scatter_sets
        if scatter_sets:
            raw["coordinates"] = _spot_coordinates_from_scatter(scatter_sets)
    except Exception:
        logger.warning("Failed to extract spot diagram scatter point data", exc_info=True)

    # Extract ray intersection data from results DataGrids when OpticStudio returns them.
    data_grids = getattr(results, "DataGrids", None)
    if data_grids is not None and not any(
        (item.get("x") or item.get("points")) for item in raw["coordinates"].values()
    ):
        try:
            for grid_idx, grid in enumerate(data_grids):
                field_key = f"field_{grid_idx + 1}"
                x_coords: list[float] = []
                y_coords: list[float] = []

                for row_idx in range(grid.NRows):
                    for col_idx in range(grid.NColumns):
                        val = grid.Values[row_idx][col_idx]
                        if col_idx == 0:
                            x_coords.append(float(val))
                        elif col_idx == 1:
                            y_coords.append(float(val))

                raw["coordinates"][field_key] = {
                    "x": x_coords,
                    "y": y_coords,
                }

                try:
                    raw["rms_radius"][field_key] = float(grid.Header or 0.0)
                except Exception:
                    raw["rms_radius"][field_key] = raw["rms_radius"].get(field_key, 0.0)

                try:
                    raw["geo_radius"][field_key] = float(grid.Footer or 0.0)
                except Exception:
                    raw["geo_radius"][field_key] = raw["geo_radius"].get(field_key, 0.0)
        except Exception:
            logger.warning("Failed to extract spot diagram ray intersection data", exc_info=True)

    if not any((item.get("x") or []) for item in raw["coordinates"].values()):
        try:
            cloud = _trace_spot_cloud_zosapi(system)
            if cloud:
                raw["coordinates"] = cloud["coordinates"]
                raw["data_source"] = "ZOS-API BatchRayTrace"
                raw["ray_count"] = cloud["ray_count"]
                raw["wavelengths"] = cloud["wavelengths"]
        except Exception:
            logger.warning("Failed to generate spot cloud with BatchRayTrace", exc_info=True)

    return raw


def _trace_spot_cloud_zosapi(system: Any, pupil_steps: int = 7) -> dict[str, Any]:
    """Generate a real spot cloud by tracing rays to the image surface."""
    import ZOSAPI  # type: ignore[import-not-found]

    fields = system.SystemData.Fields
    wavelengths = system.SystemData.Wavelengths
    max_field = 0.0
    field_rows: list[dict[str, float | int]] = []
    for field_idx in range(1, int(fields.NumberOfFields) + 1):
        field_obj = fields.GetField(field_idx)
        x = float(getattr(field_obj, "X", 0.0) or 0.0)
        y = float(getattr(field_obj, "Y", 0.0) or 0.0)
        max_field = max(max_field, abs(x), abs(y))
        field_rows.append({"index": field_idx, "x": x, "y": y})
    if max_field <= 0:
        max_field = 1.0

    wave_rows: list[dict[str, float | int]] = []
    for wave_idx in range(1, int(wavelengths.NumberOfWavelengths) + 1):
        wave = wavelengths.GetWavelength(wave_idx)
        wave_rows.append({"index": wave_idx, "wavelength": float(wave.Wavelength)})

    pupil = _hexapolar_pupil_points(pupil_steps)
    image_surface = max(0, int(system.LDE.NumberOfSurfaces) - 1)
    max_rays = max(1, len(field_rows) * len(wave_rows) * len(pupil))

    batch = system.Tools.OpenBatchRayTrace()
    ray_data = batch.CreateNormUnpol(
        max_rays,
        ZOSAPI.Tools.RayTrace.RaysType.Real,
        image_surface,
    )
    records: list[dict[str, Any]] = []
    for field_row in field_rows:
        hx = float(field_row["x"]) / max_field
        hy = float(field_row["y"]) / max_field
        for wave_row in wave_rows:
            wave_idx = int(wave_row["index"])
            for px, py in pupil:
                ray_data.AddRay(
                    wave_idx,
                    hx,
                    hy,
                    px,
                    py,
                    getattr(ZOSAPI.Tools.RayTrace.OPDMode, "None"),
                )
                records.append(
                    {
                        "field": int(field_row["index"]),
                        "field_x": float(field_row["x"]),
                        "field_y": float(field_row["y"]),
                        "wavelength_index": wave_idx,
                        "wavelength": float(wave_row["wavelength"]),
                        "pupil_x": px,
                        "pupil_y": py,
                    }
                )

    batch.RunAndWaitForCompletion()
    ray_data.StartReadingResults()
    coordinates: dict[str, Any] = {}
    ray_count = 0
    while True:
        read = ray_data.ReadNextResult(
            0,
            0,
            0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
        )
        if not isinstance(read, tuple):
            break
        has_next = bool(read[0])
        if not has_next:
            break
        (
            _,
            ray_number,
            error_code,
            vignette_code,
            x,
            y,
            _z,
            _l,
            _m,
            _n,
            _l2,
            _m2,
            _n2,
            _opd,
            intensity,
        ) = read
        idx = int(ray_number) - 1
        if idx < 0 or idx >= len(records):
            continue
        record = records[idx]
        field_key = f"field_{record['field']}"
        entry = coordinates.setdefault(
            field_key,
            {
                "label": f"Field {record['field']} ({record['field_x']}, {record['field_y']})",
                "x": [],
                "y": [],
                "wavelength": [],
                "wavelength_index": [],
                "pupil_x": [],
                "pupil_y": [],
                "intensity": [],
                "error_code": [],
                "vignette_code": [],
                "num_points": 0,
            },
        )
        entry["x"].append(float(x))
        entry["y"].append(float(y))
        entry["wavelength"].append(float(record["wavelength"]) * 1000.0)
        entry["wavelength_index"].append(int(record["wavelength_index"]))
        entry["pupil_x"].append(float(record["pupil_x"]))
        entry["pupil_y"].append(float(record["pupil_y"]))
        entry["intensity"].append(float(intensity))
        entry["error_code"].append(int(error_code))
        entry["vignette_code"].append(int(vignette_code))
        entry["num_points"] += 1
        ray_count += 1

    try:
        batch.Close()
    except Exception:
        pass
    return {
        "coordinates": coordinates,
        "ray_count": ray_count,
        "wavelengths": [float(row["wavelength"]) * 1000.0 for row in wave_rows],
    }


def _hexapolar_pupil_points(steps: int) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = [(0.0, 0.0)]
    steps = max(3, int(steps))
    for ix in range(-steps, steps + 1):
        for iy in range(-steps, steps + 1):
            px = ix / steps
            py = iy / steps
            if px * px + py * py <= 1.0 and (ix or iy):
                points.append((px, py))
    return points


def _extract_result_scatter_sets(results: Any) -> list[dict[str, Any]]:
    scatter_sets: list[dict[str, Any]] = []
    try:
        count = int(getattr(results, "NumberOfDataScatterPoints", 0) or 0)
        for index in range(count):
            scatter_sets.append(_extract_scatter_points(results.GetDataScatterPoint(index)))
    except Exception:
        pass
    if not scatter_sets:
        data_scatter = getattr(results, "DataScatterPoints", None)
        if data_scatter is not None:
            try:
                for scatter in data_scatter:
                    scatter_sets.append(_extract_scatter_points(scatter))
            except Exception:
                pass
    try:
        count = int(getattr(results, "NumberOfDataScatterPointsRgb", 0) or 0)
        for index in range(count):
            scatter_sets.append(_extract_scatter_points(results.GetDataScatterPointRgb(index)))
    except Exception:
        pass
    return [item for item in scatter_sets if item.get("points")]


def _spot_coordinates_from_scatter(scatter_sets: list[dict[str, Any]]) -> dict[str, Any]:
    coordinates: dict[str, Any] = {}
    for index, scatter in enumerate(scatter_sets, start=1):
        label = str(scatter.get("description") or f"field_{index}").strip() or f"field_{index}"
        key = _safe_key(label, fallback=f"field_{index}")
        points = scatter.get("points") or []
        coordinates[key] = {
            "label": label,
            "x": [float(point.get("x", 0.0) or 0.0) for point in points],
            "y": [float(point.get("y", 0.0) or 0.0) for point in points],
            "value": [
                point.get("value")
                for point in points
                if point.get("value") is not None
            ],
            "x_label": scatter.get("x_label", ""),
            "y_label": scatter.get("y_label", ""),
            "value_label": scatter.get("value_label", ""),
            "num_points": int(scatter.get("num_points", len(points)) or len(points)),
        }
    return coordinates


def _safe_key(label: str, fallback: str) -> str:
    token = re.sub(r"[^0-9A-Za-z]+", "_", label).strip("_").lower()
    return token or fallback


def _set_spot_reference(settings: Any, reference: str) -> None:
    """Set the reference point on spot diagram analysis settings."""
    ref_map = {
        "chief": "ChiefRay",
        "centroid": "Centroid",
    }
    ref_val = ref_map.get(reference.lower(), reference)

    try:
        import ZOSAPI

        enum_val = getattr(
            ZOSAPI.Analysis.SpotDiagram.Reference, ref_val, None
        )
        if enum_val is not None:
            if hasattr(settings, "Reference"):
                settings.Reference = enum_val
            elif hasattr(settings, "ReferTo"):
                settings.ReferTo = enum_val
            return
    except Exception:
        logger.warning("Failed to set spot diagram reference via ZOSAPI enum", exc_info=True)

    if hasattr(settings, "Reference"):
        settings.Reference = ref_val
    elif hasattr(settings, "ReferTo"):
        settings.ReferTo = ref_val


def _parse_spot_diagram_result(raw: Any, system: Any) -> SpotDiagramResult:
    """Convert raw spot diagram data into a typed SpotDiagramResult."""
    if isinstance(raw, SpotDiagramResult):
        # If rms_radius is empty, try parsing
        if not raw.rms_radius:
            parsed_rms = parse_rms_spot(raw)
            if parsed_rms:
                raw.rms_radius = parsed_rms
        return raw

    if isinstance(raw, dict):
        coordinates = raw.get("coordinates", {})
        rms_radius = raw.get("rms_radius", {})
        geo_radius = raw.get("geo_radius", {})
        field_positions = raw.get("field_positions", [])
    else:
        coordinates = getattr(raw, "coordinates", {})
        rms_radius = getattr(raw, "rms_radius", {})
        geo_radius = getattr(raw, "geo_radius", {})
        field_positions = getattr(raw, "field_positions", [])

    return SpotDiagramResult(
        analysis_type="SpotDiagram",
        data={
            "source": "ZOS-API",
            "coordinate_source": raw.get("data_source", "ZOS-API analysis results"),
            "ray_count": raw.get("ray_count"),
            "wavelengths": raw.get("wavelengths", []),
            "scatter": raw.get("scatter", []),
        },
        timestamp=datetime.now(timezone.utc),
        system_name=_get_system_name(system),
        coordinates=dict(coordinates),
        rms_radius=dict(rms_radius),
        geo_radius=dict(geo_radius),
        field_positions=list(field_positions),
    )


def _save_spot_outputs(result: SpotDiagramResult, output_dir: str) -> None:
    """Persist spot diagram plot and raw data to *output_dir*."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    data_path = out / "spot_diagram_data.json"
    _save_json(result.model_dump(mode="json"), data_path)
    logger.info("Saved spot diagram raw data", path=str(data_path))

    plot_path = out / "spot_diagram_plot.txt"
    lines = [
        f"System: {result.system_name}",
        f"Type: {result.analysis_type}",
        "",
        "Field Positions:",
    ]
    for i, pos in enumerate(result.field_positions):
        lines.append(f"  Field {i + 1}: {pos}")
    lines.append("")
    lines.append("RMS Radius:")
    for field, radius in result.rms_radius.items():
        lines.append(f"  {field}: {radius}")
    lines.append("")
    lines.append("Geometric Radius:")
    for field, radius in result.geo_radius.items():
        lines.append(f"  {field}: {radius}")
    plot_path.write_text("\n".join(lines), encoding="utf-8")
    logger.info("Saved spot diagram plot", path=str(plot_path))


def get_system_metrics(system: Any) -> dict[str, Any]:
    """Extract comprehensive optical metrics from a Zemax system using parsers.

    Returns dict with keys: efl, f_number, ttl, distortion, cra, image_height.
    """
    sys = _unwrap_system(system)
    metrics = {}

    try:
        metrics["efl"] = parse_efl(sys)
    except Exception as exc:
        logger.warning("Failed to parse EFL", error=str(exc))

    try:
        metrics["f_number"] = parse_f_number(sys)
    except Exception as exc:
        logger.warning("Failed to parse F-number", error=str(exc))

    try:
        metrics["ttl"] = parse_ttl(sys)
    except Exception as exc:
        logger.warning("Failed to parse TTL", error=str(exc))

    try:
        metrics["distortion"] = parse_distortion(sys)
    except Exception as exc:
        logger.warning("Failed to parse distortion", error=str(exc))

    try:
        metrics["cra"] = parse_cra(sys)
    except Exception as exc:
        logger.warning("Failed to parse CRA", error=str(exc))

    try:
        metrics["image_height"] = parse_image_height(sys)
    except Exception as exc:
        logger.warning("Failed to parse image height", error=str(exc))

    # EFL≈1e10 是 Zemax 的"无穷大"哨兵：光线追迹失败的信号。最常见原因是玻璃库
    # 缺少系统用到的玻璃（材料无法解析），此时所有分析都返回空/异常值。
    efl = metrics.get("efl")
    if isinstance(efl, (int, float)) and abs(efl) >= 1e9:
        metrics["efl_suspect"] = True
        glasses = detect_unresolved_glass_candidates(sys)
        note = "EFL≈无穷大，通常意味着光线追迹失败；最常见原因是玻璃库缺少系统用到的玻璃。"
        if glasses:
            note += f" 系统使用的玻璃（请在 Zemax 玻璃库中核对是否齐全）：{', '.join(glasses)}。"
        metrics["efl_note"] = note

    return metrics


def detect_unresolved_glass_candidates(system: Any) -> list[str]:
    """列出系统 LDE 用到的非空玻璃名（去重，保序）。

    用于 EFL 异常时提示用户核对玻璃库——不做目录枚举（版本相关、易碎），
    把"哪块缺失"留给用户在 Zemax 界面确认（界面会明确标红缺失玻璃）。
    """
    sys = _unwrap_system(system)
    glasses: list[str] = []
    try:
        lde = sys.LDE
        for i in range(int(lde.NumberOfSurfaces)):
            material = str(getattr(lde.GetSurfaceAt(i), "Material", "") or "").strip()
            if material and material.upper() not in ("MIRROR", "") and material not in glasses:
                glasses.append(material)
    except Exception as exc:  # noqa: BLE001 — 诊断信息尽力而为
        logger.warning("Failed to scan LDE glasses", error=str(exc))
    return glasses


def run_paraxial_analysis(system: Any, config_num: int | None = None) -> dict[str, Any]:
    """Run paraxial ray trace analysis and extract EFL.

    Args:
        system: Optical system interface (or connection wrapper).
        config_num: If provided, switch to this configuration before analysis
            via ``system.MCE.MakeConfigurationCurrent(config_num)``.

    Returns:
        Dict with keys ``status`` (``"complete"`` or ``"unavailable"``),
        ``efl`` (float, optional), and ``error`` (str, optional).
    """
    logger.info("Starting paraxial analysis", config_num=config_num)

    sys = _unwrap_system(system)
    logger.debug("Using ZOS-API paraxial path")
    try:
        return _run_paraxial_zosapi(sys, config_num=config_num)
    except Exception as exc:
        logger.error("ZOS-API paraxial analysis failed", error=str(exc))
        return {"status": "unavailable", "error": f"Paraxial analysis failed: {exc}"}


def _run_paraxial_zosapi(
    system: Any, config_num: int | None = None
) -> dict[str, Any]:
    """Execute paraxial analysis through the real ZOS-API."""
    try:
        import ZOSAPI  # type: ignore[import-not-found]
    except ImportError:
        return {"status": "unavailable", "error": "ZOS-API (pythonnet) is not available"}

    # Defensive enum lookup; enum name varies across ZOS-API versions.
    analysis_id = (
        getattr(ZOSAPI.Analysis.AnalysisIDM, "ParaxialRayTrace", None)
        or getattr(ZOSAPI.Analysis.AnalysisIDM, "ParaxialImage", None)
        or getattr(ZOSAPI.Analysis.AnalysisIDM, "ParaxialFocus", None)
        or getattr(ZOSAPI.Analysis.AnalysisIDM, "ParaxialGaussianBeam", None)
    )
    if analysis_id is None:
        return {
            "status": "unavailable",
            "error": "Paraxial analysis not found in ZOSAPI",
        }

    # Multi-config switch
    if config_num is not None:
        try:
            mce = system.MCE
            mce.MakeConfigurationCurrent(config_num)
            logger.debug("Switched to configuration", config_num=config_num)
        except Exception as exc:
            logger.warning(
                "Failed to switch configuration", config_num=config_num, error=str(exc)
            )
            return {
                "status": "unavailable",
                "error": f"Failed to switch to config {config_num}: {exc}",
            }

    try:
        analysis = system.Analyses.New_Analysis(analysis_id)
        analysis.ApplyAndWaitForCompletion()
        results = analysis.GetResults()
    except Exception as exc:
        logger.error("Paraxial analysis execution failed", error=str(exc))
        return {
            "status": "unavailable",
            "error": f"Paraxial analysis execution failed: {exc}",
        }

    # Extract EFL via property inspection
    efl = None
    for prop in (
        "EFL",
        "EffectiveFocalLength",
        "FocalLength",
        "ParaxialEFL",
        "ImageSpaceFocalLength",
    ):
        try:
            val = getattr(results, prop, None)
            if val is not None:
                efl = float(val)
                logger.debug("Extracted EFL from results property", property=prop, efl=efl)
                break
        except Exception:
            continue

    if efl is None:
        # Try DataSeries
        try:
            for series in results.DataSeries:
                label = str(series.Label).lower()
                if "efl" in label or "focal" in label:
                    if series.YData.Length > 0:
                        efl = float(series.YData[0])
                        break
        except Exception:
            pass

    if efl is None:
        # Try DataGrids
        try:
            for grid in results.DataGrids:
                title = str(getattr(grid, "Title", "")).lower()
                if "efl" in title or "focal" in title:
                    if grid.NRows > 0 and grid.NColumns > 0:
                        efl = float(grid.Values[0][0])
                        break
        except Exception:
            pass

    # Fallback: use merit function EFFL operand
    if efl is None:
        try:
            mfe = system.MFE
            n_ops = mfe.NumberOfOperands
            # Add EFFL operand at the end
            op = mfe.AddOperand()
            op.ChangeType(ZOSAPI.Editors.MFE.MeritOperandType.EFFL)
            op.Weight = 0.0  # Don't affect optimization
            mfe.CalculateMeritFunction()
            efl = float(op.Value)
            # Remove the temporary operand
            mfe.RemoveOperandsAt(n_ops)
            logger.debug("Extracted EFL from merit function", efl=efl)
        except Exception as exc:
            logger.debug("Merit function EFFL fallback failed", error=str(exc))

    result: dict[str, Any] = {"status": "complete"}
    if efl is not None:
        result["efl"] = efl
    else:
        logger.warning("Could not extract EFL from paraxial analysis results")

    return result
