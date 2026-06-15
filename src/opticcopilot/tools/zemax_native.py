"""Zemax MCP tools for the in-process ``optic`` server.

This module keeps the established ``zemax_*`` tool surface inside
OpticCopilot's single Python MCP server. It deliberately does not start the C#
stdio MCP server or read an external plugin directory.
Every tool uses the active Python/ZOS-API connection and either returns real
readback data or a structured failure from the attempted ZOS-API path.
"""

from __future__ import annotations

import csv
import json
import math
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from opticcopilot.tools.schemas import StructuredError, ToolResult, capability_not_supported


class ZemaxNativeInput(BaseModel):
    """Flexible schema for Zemax tools.

    The in-process MCP layer keeps stable tool names and accepts a loose
    argument style while dispatching to typed Python/ZOS-API helpers.
    """

    model_config = {"extra": "allow"}


class ZemaxNativeOutput(BaseModel):
    """Common output envelope for built-in Zemax tools."""

    model_config = {"extra": "allow"}

    tool: str
    success: bool


ANALYSIS_METHODS: dict[str, tuple[str, str]] = {
    "zemax_absorption_vs_angle": ("New_AbsorptionVsAngle", "Absorption vs Angle"),
    "zemax_absorption_vs_wavelength": ("New_AbsorptionVsWavelength", "Absorption vs Wavelength"),
    "zemax_cardinal_points": ("New_CardinalPoints", "Cardinal Points"),
    "zemax_chromatic_focal_shift": ("New_FocalShiftDiagram", "Chromatic Focal Shift"),
    "zemax_configuration_matrix_spot": ("New_ConfigurationMatrixSpot", "Configuration Matrix Spot"),
    "zemax_contrast_loss_map": ("New_ContrastLossMap", "Contrast Loss Map"),
    "zemax_critical_ray_trace": ("New_CriticalRayTracer", "Critical Ray Trace"),
    "zemax_detector_viewer": ("New_DetectorViewer", "Detector Viewer"),
    "zemax_diattenuation_vs_angle": ("New_DiattenuationVsAngle", "Diattenuation vs Angle"),
    "zemax_diattenuation_vs_wavelength": (
        "New_DiattenuationVsWavelength",
        "Diattenuation vs Wavelength",
    ),
    "zemax_diffraction_encircled_energy": (
        "New_DiffractionEncircledEnergy",
        "Diffraction Encircled Energy",
    ),
    "zemax_extended_source_encircled_energy": (
        "New_ExtendedSourceEncircledEnergy",
        "Extended Source Encircled Energy",
    ),
    "zemax_fft_mtf_map": ("New_FftMtfMap", "FFT MTF Map"),
    "zemax_fft_mtf_vs_field": ("New_FftMtfvsField", "FFT MTF vs Field"),
    "zemax_fft_psf": ("New_FftPsf", "FFT PSF"),
    "zemax_fft_psf_cross_section": ("New_FftPsfCrossSection", "FFT PSF Cross Section"),
    "zemax_fft_psf_line_edge_spread": ("New_FftPsfLineEdgeSpread", "FFT PSF Line/Edge Spread"),
    "zemax_fft_surface_mtf": ("New_FftSurfaceMtf", "FFT Surface MTF"),
    "zemax_fft_through_focus_mtf": ("New_FftThroughFocusMtf", "FFT Through Focus MTF"),
    "zemax_foucault": ("New_Foucault", "Foucault"),
    "zemax_full_field_spot": ("New_FullFieldSpot", "Full Field Spot"),
    "zemax_geometric_image_analysis": ("New_GeometricImageAnalysis", "Geometric Image Analysis"),
    "zemax_geometric_line_edge_spread": (
        "New_GeometricLineEdgeSpread",
        "Geometric Line/Edge Spread",
    ),
    "zemax_geometric_mtf": ("New_GeometricMtf", "Geometric MTF"),
    "zemax_geometric_mtf_map": ("New_GeometricMtfMap", "Geometric MTF Map"),
    "zemax_geometric_mtf_vs_field": ("New_GeometricMtfvsField", "Geometric MTF vs Field"),
    "zemax_geometric_through_focus_mtf": (
        "New_GeometricThroughFocusMtf",
        "Geometric Through Focus MTF",
    ),
    "zemax_grid_distortion": ("New_GridDistortion", "Grid Distortion"),
    "zemax_grin_profile": ("New_GrinProfile", "GRIN Profile"),
    "zemax_huygens_mtf": ("New_HuygensMtf", "Huygens MTF"),
    "zemax_huygens_mtf_vs_field": ("New_HuygensMtfvsField", "Huygens MTF vs Field"),
    "zemax_huygens_psf": ("New_HuygensPsf", "Huygens PSF"),
    "zemax_huygens_psf_cross_section": ("New_HuygensPsfCrossSection", "Huygens PSF Cross Section"),
    "zemax_huygens_surface_mtf": ("New_HuygensSurfaceMtf", "Huygens Surface MTF"),
    "zemax_huygens_through_focus_mtf": ("New_HuygensThroughFocusMtf", "Huygens Through Focus MTF"),
    "zemax_image_simulation": ("New_ImageSimulation", "Image Simulation"),
    "zemax_interferogram": ("New_Interferogram", "Interferogram"),
    "zemax_internal_transmission_vs_wavelength": (
        "New_InternalTransmissionvsWavelength",
        "Internal Transmission vs Wavelength",
    ),
    "zemax_lateral_color": ("New_LateralColor", "Lateral Color"),
    "zemax_longitudinal_aberration": ("New_LongitudinalAberration", "Longitudinal Aberration"),
    "zemax_matrix_spot": ("New_MatrixSpot", "Matrix Spot"),
    "zemax_nsc_geometric_mtf": ("New_NSCGeometricMtf", "NSC Geometric MTF"),
    "zemax_nsc_single_ray_trace": ("New_NSCSingleRayTrace", "NSC Single Ray Trace"),
    "zemax_nsc_surface_sag": ("New_NSCSurfaceSag", "NSC Surface Sag"),
    "zemax_opd_fan": ("New_OpticalPathFan", "OPD Fan"),
    "zemax_path_analysis": ("New_PathAnalysis", "Path Analysis"),
    "zemax_phase_vs_angle": ("New_PhaseVsAngle", "Phase vs Angle"),
    "zemax_phase_vs_wavelength": ("New_PhaseVsWavelength", "Phase vs Wavelength"),
    "zemax_pupil_aberration_fan": ("New_PupilAberrationFan", "Pupil Aberration Fan"),
    "zemax_quick_yield": ("New_QuickYield", "Quick Yield"),
    "zemax_ray_trace": ("New_RayTrace", "Ray Trace"),
    "zemax_reflection_vs_angle": ("New_ReflectionVsAngle", "Reflection vs Angle"),
    "zemax_reflection_vs_wavelength": ("New_ReflectionVsWavelength", "Reflection vs Wavelength"),
    "zemax_relative_illumination": ("New_RelativeIllumination", "Relative Illumination"),
    "zemax_retardance_vs_angle": ("New_RetardanceVsAngle", "Retardance vs Angle"),
    "zemax_retardance_vs_wavelength": ("New_RetardanceVsWavelength", "Retardance vs Wavelength"),
    "zemax_rms_field": ("New_RMSField", "RMS Field"),
    "zemax_rms_field_map": ("New_RMSFieldMap", "RMS Field Map"),
    "zemax_rms_focus": ("New_RMSFocus", "RMS Focus"),
    "zemax_rms_lambda": ("New_RMSLambdaDiagram", "RMS Lambda"),
    "zemax_rms_spot": ("New_RMSSpot", "RMS Spot"),
    "zemax_seidel_coefficients": ("New_SeidelCoefficients", "Seidel Coefficients"),
    "zemax_seidel_diagram": ("New_SeidelDiagram", "Seidel Diagram"),
    "zemax_standard_spot": ("New_StandardSpot", "Standard Spot"),
    "zemax_surface_curvature": ("New_SurfaceCurvature", "Surface Curvature"),
    "zemax_surface_curvature_cross_section": (
        "New_SurfaceCurvatureCross",
        "Surface Curvature Cross Section",
    ),
    "zemax_surface_phase": ("New_SurfacePhase", "Surface Phase"),
    "zemax_surface_phase_cross_section": ("New_SurfacePhaseCross", "Surface Phase Cross Section"),
    "zemax_surface_phase_slope": ("New_SurfacePhaseSlope", "Surface Phase Slope"),
    "zemax_surface_phase_slope_cross_section": (
        "New_SurfacePhaseSlopeCross",
        "Surface Phase Slope Cross Section",
    ),
    "zemax_surface_sag": ("New_SurfaceSag", "Surface Sag"),
    "zemax_surface_sag_cross_section": ("New_SurfaceSagCross", "Surface Sag Cross Section"),
    "zemax_surface_slope": ("New_SurfaceSlope", "Surface Slope"),
    "zemax_surface_slope_cross_section": ("New_SurfaceSlopeCross", "Surface Slope Cross Section"),
    "zemax_through_focus_spot": ("New_ThroughFocusSpot", "Through Focus Spot"),
    "zemax_tolerancing_histogram": ("New_TolerancingHistogram", "Tolerancing Histogram"),
    "zemax_tolerancing_yield": ("New_TolerancingYield", "Tolerancing Yield"),
    "zemax_transmission_vs_angle": ("New_TransmissionVsAngle", "Transmission vs Angle"),
    "zemax_transmission_vs_wavelength": (
        "New_TransmissionVsWavelength",
        "Transmission vs Wavelength",
    ),
    "zemax_wavefront_map": ("New_WavefrontMap", "Wavefront Map"),
    "zemax_zernike_annular_coefficients": (
        "New_ZernikeAnnularCoefficients",
        "Zernike Annular Coefficients",
    ),
    "zemax_zernike_coefficients_vs_field": (
        "New_ZernikeCoefficientsVsField",
        "Zernike Coefficients vs Field",
    ),
    "zemax_zernike_fringe_coefficients": (
        "New_ZernikeFringeCoefficients",
        "Zernike Fringe Coefficients",
    ),
    "zemax_zernike_standard_coefficients": (
        "New_ZernikeStandardCoefficients",
        "Zernike Standard Coefficients",
    ),
}

SPECIAL_ANALYSIS_TOOLS = {
    "zemax_fft_mtf",
    "zemax_field_curvature_distortion",
    "zemax_full_field_aberration",
    "zemax_geometric_encircled_energy",
    "zemax_opd_fan",
    "zemax_ray_fan",
    "zemax_spot_diagram",
}

CONFIGURATION_TOOLS = {
    "zemax_add_configuration_operand",
    "zemax_delete_configuration_operand",
    "zemax_get_configuration",
    "zemax_get_configuration_operands",
    "zemax_set_configuration_operand_value",
    "zemax_set_current_configuration",
    "zemax_set_number_of_configurations",
}

GLASS_TOOLS = {
    "zemax_add_material_catalog",
    "zemax_export_glass_catalog",
    "zemax_filter_glasses",
    "zemax_get_glass_catalogs",
    "zemax_get_glasses",
}

LENS_DATA_TOOLS = {
    "zemax_add_surface",
    "zemax_get_aspheric_surface",
    "zemax_get_surface",
    "zemax_get_surface_solves",
    "zemax_get_system",
    "zemax_set_aperture",
    "zemax_set_aspheric_surface",
    "zemax_set_fields",
    "zemax_set_number_of_fields",
    "zemax_set_number_of_wavelengths",
    "zemax_set_surface",
    "zemax_set_surface_solve",
    "zemax_set_wavelengths",
}

OPTIMIZATION_TOOLS = {
    "zemax_add_operand",
    "zemax_constrained_optimize",
    "zemax_forbes_merit_function",
    "zemax_get_merit_function",
    "zemax_get_variables",
    "zemax_global_search",
    "zemax_hammer",
    "zemax_load_merit_function_file",
    "zemax_multistart_optimize",
    "zemax_multistart_status",
    "zemax_multistart_stop",
    "zemax_operand_help",
    "zemax_optimization_wizard",
    "zemax_optimize",
    "zemax_remove_operand",
    "zemax_save_merit_function_file",
    "zemax_search_operands",
    "zemax_set_variable_constraints",
}

SYSTEM_TOOLS = {
    "zemax_connect",
    "zemax_disconnect",
    "zemax_new_system",
    "zemax_open_file",
    "zemax_restart",
    "zemax_save_file",
    "zemax_status",
}

SYSTEM_SETTINGS_TOOLS = {
    "zemax_get_afocal_mode",
    "zemax_get_apodization",
    "zemax_get_clear_semi_diameter_margin",
    "zemax_get_mtf_units",
    "zemax_get_ray_aiming",
    "zemax_set_afocal_mode",
    "zemax_set_apodization",
    "zemax_set_clear_semi_diameter_margin",
    "zemax_set_mtf_units",
    "zemax_set_ray_aiming",
}

ZEMAX_NATIVE_TOOL_NAMES = tuple(
    sorted(
        set(ANALYSIS_METHODS)
        | SPECIAL_ANALYSIS_TOOLS
        | CONFIGURATION_TOOLS
        | GLASS_TOOLS
        | LENS_DATA_TOOLS
        | OPTIMIZATION_TOOLS
        | SYSTEM_TOOLS
        | SYSTEM_SETTINGS_TOOLS
        | {"zemax_list_analysis_pages", "zemax_open_analysis_page"}
    )
)

NATIVE_WRITE_TOOLS = frozenset(
    name
    for name in ZEMAX_NATIVE_TOOL_NAMES
    if (
        name.startswith("zemax_set_")
        or name.startswith("zemax_add_")
        or name.startswith("zemax_delete_")
        or name.startswith("zemax_remove_")
        or name.startswith("zemax_save_")
        or name.startswith("zemax_load_")
        or name
        in {
            "zemax_constrained_optimize",
            "zemax_disconnect",
            "zemax_export_glass_catalog",
            "zemax_forbes_merit_function",
            "zemax_global_search",
            "zemax_hammer",
            "zemax_multistart_optimize",
            "zemax_multistart_stop",
            "zemax_new_system",
            "zemax_open_file",
            "zemax_optimize",
            "zemax_optimization_wizard",
            "zemax_restart",
        }
    )
)

_MULTISTART_STATE: dict[str, Any] = {
    "running": False,
    "last_result": None,
    "stop_requested": False,
    "started_at": None,
    "completed_at": None,
}
_VARIABLE_CONSTRAINTS: dict[int, dict[str, Any]] = {}


def register_zemax_native_tools(registry: Any) -> None:
    """Register every built-in ``zemax_*`` tool on the current registry."""

    for name in ZEMAX_NATIVE_TOOL_NAMES:
        registry.register(
            name,
            _make_tool(name),
            ZemaxNativeInput,
            ZemaxNativeOutput,
        )


def _make_tool(name: str) -> Any:
    def tool_func(**kwargs: Any) -> ToolResult:
        return run_zemax_native_tool(name, kwargs)

    tool_func.__name__ = name
    tool_func.__doc__ = _tool_description(name)
    return tool_func


def run_zemax_native_tool(name: str, args: dict[str, Any] | None = None) -> ToolResult:
    """Dispatch one built-in Zemax tool."""

    payload = dict(args or {})
    try:
        if name in SYSTEM_TOOLS:
            return _run_system_tool(name, payload)
        if name in LENS_DATA_TOOLS:
            return _run_lens_data_tool(name, payload)
        if name in OPTIMIZATION_TOOLS:
            return _run_optimization_tool(name, payload)
        if name in CONFIGURATION_TOOLS:
            return _run_configuration_tool(name, payload)
        if name in GLASS_TOOLS:
            return _run_glass_tool(name, payload)
        if name in SYSTEM_SETTINGS_TOOLS:
            return _run_system_settings_tool(name, payload)
        if name == "zemax_list_analysis_pages":
            return _ok(name, {"pages": _analysis_pages()})
        if name == "zemax_open_analysis_page":
            return _run_open_analysis_page(name, payload)
        if name in SPECIAL_ANALYSIS_TOOLS:
            return _run_special_analysis_tool(name, payload)
        if name in ANALYSIS_METHODS:
            method_name, label = ANALYSIS_METHODS[name]
            return _run_direct_analysis_tool(name, method_name, label, payload)
        return _fail(name, f"Unknown migrated Zemax tool: {name}")
    except Exception as exc:  # noqa: BLE001 - tool boundary must surface real failure
        return _fail(
            name,
            f"{type(exc).__name__}: {exc}",
            details={"args": _json_safe(payload)},
        )


def _run_system_tool(name: str, args: dict[str, Any]) -> ToolResult:
    from opticcopilot.zemax.connection import ZemaxConnection

    conn = ZemaxConnection()
    if name == "zemax_connect":
        mode = str(_pick(args, "mode", "connectionMode", default="standalone"))
        mode = "interactive" if mode.lower() in {"extension", "interactive_extension"} else mode
        conn.connect(mode)
        return _ok(name, _connection_status(conn))
    if name == "zemax_disconnect":
        conn.disconnect()
        return _ok(name, {"connected": False})
    if name == "zemax_restart":
        mode = str(
            _pick(args, "mode", "connectionMode", default=conn.connection_mode or "standalone")
        )
        mode = "interactive" if mode.lower() in {"extension", "interactive_extension"} else mode
        conn.disconnect()
        conn.connect(mode)
        return _ok(name, _connection_status(conn))
    if name == "zemax_status":
        return _ok(name, _connection_status(conn))
    if name == "zemax_new_system":
        system = conn.new_system()
        title = _pick(args, "title", "name", default=None)
        if title:
            _set_system_title(system, str(title))
        return _ok(name, {"system": _system_summary(system)})
    if name == "zemax_open_file":
        path = str(_pick(args, "filePath", "path", "file_path"))
        system = conn.open_system(path)
        return _ok(name, {"path": path, "system": _system_summary(system)})
    if name == "zemax_save_file":
        path = str(_pick(args, "filePath", "path", "outputPath", "output_path"))
        conn.save_system(path)
        return _ok(name, {"path": path, "saved": True})
    return _fail(name, f"Unhandled system tool: {name}")


def _run_lens_data_tool(name: str, args: dict[str, Any]) -> ToolResult:
    system = _active_system()
    if name == "zemax_get_system":
        return _ok(name, {"system": _system_summary(system), "surfaces": _all_surfaces(system)})
    if name == "zemax_get_surface":
        return _ok(name, {"surface": _read_surface(system, _surface_index(args))})
    if name == "zemax_add_surface":
        index = int(
            _pick(
                args,
                "surfaceNumber",
                "surface",
                "index",
                "position",
                default=_image_surface_index(system),
            )
        )
        surface = system.LDE.InsertNewSurfaceAt(index)
        _apply_surface_fields(surface, args)
        return _ok(
            name,
            {
                "surface": _read_surface(system, index),
                "surface_count": int(system.LDE.NumberOfSurfaces),
            },
        )
    if name == "zemax_set_surface":
        index = _surface_index(args)
        surface = system.LDE.GetSurfaceAt(index)
        _apply_surface_fields(surface, args)
        return _ok(name, {"surface": _read_surface(system, index)})
    if name == "zemax_get_aspheric_surface":
        return _ok(name, {"surface": _read_aspheric_surface(system, _surface_index(args))})
    if name == "zemax_set_aspheric_surface":
        index = _surface_index(args)
        surface = system.LDE.GetSurfaceAt(index)
        _apply_surface_fields(surface, args)
        params = _pick(args, "parameters", "params", "coefficients", default={}) or {}
        for key, value in dict(params).items():
            _set_surface_parameter(surface, key, value)
        return _ok(name, {"surface": _read_aspheric_surface(system, index)})
    if name == "zemax_get_surface_solves":
        return _ok(
            name,
            {
                "surface": _surface_index(args),
                "solves": _read_surface_solves(system, _surface_index(args)),
            },
        )
    if name == "zemax_set_surface_solve":
        index = _surface_index(args)
        cell_name = str(_pick(args, "cell", "parameter", "param", default="radius"))
        solve_type = str(_pick(args, "solveType", "solve", "type", default="variable"))
        cell = _surface_solve_cell(system.LDE.GetSurfaceAt(index), cell_name)
        if solve_type.lower() in {"variable", "var"}:
            cell.MakeSolveVariable()
        elif hasattr(cell, "RemoveSolve"):
            cell.RemoveSolve()
        else:
            raise RuntimeError(f"Cannot set solve type {solve_type!r} on {cell_name}")
        return _ok(name, {"surface": index, "solves": _read_surface_solves(system, index)})
    if name == "zemax_set_fields":
        _set_fields(system, args)
        return _ok(name, {"fields": _read_fields(system)})
    if name == "zemax_set_number_of_fields":
        _set_number_of_fields(
            system, int(_pick(args, "numberOfFields", "count", "number", default=1))
        )
        return _ok(name, {"fields": _read_fields(system)})
    if name == "zemax_set_wavelengths":
        _set_wavelengths(system, args)
        return _ok(name, {"wavelengths": _read_wavelengths(system)})
    if name == "zemax_set_number_of_wavelengths":
        _set_number_of_wavelengths(
            system, int(_pick(args, "numberOfWavelengths", "count", "number", default=1))
        )
        return _ok(name, {"wavelengths": _read_wavelengths(system)})
    if name == "zemax_set_aperture":
        _set_aperture(system, args)
        return _ok(name, {"aperture": _read_aperture(system)})
    return _fail(name, f"Unhandled lens data tool: {name}")


def _run_special_analysis_tool(name: str, args: dict[str, Any]) -> ToolResult:
    system = _active_system()
    if name == "zemax_fft_mtf":
        from opticcopilot.zemax.analysis import run_mtf

        result = run_mtf(
            system,
            max_frequency=float(_pick(args, "frequency", "maxFrequency", "max_frequency", default=100.0)),
            wavelength=_optional_int(_pick(args, "wavelength", default=None)),
            sampling=str(_pick(args, "sampling", default="128x128")),
        )
        return _ok(name, {"analysis": _json_safe(result)})
    if name == "zemax_spot_diagram":
        from opticcopilot.zemax.analysis import run_spot_diagram

        result = run_spot_diagram(
            system,
            field=_optional_int(_pick(args, "field", "fieldNumber", default=None)),
            wavelength=_optional_int(_pick(args, "wavelength", "wavelengthNumber", default=None)),
            reference=str(_pick(args, "reference", default="chief")),
        )
        return _ok(name, {"analysis": _json_safe(result)})
    if name == "zemax_ray_fan":
        from opticcopilot.zemax.analysis import run_ray_fan

        result = run_ray_fan(
            system,
            field=_optional_int(_pick(args, "field", "fieldNumber", default=None)),
            wavelength=_optional_int(_pick(args, "wavelength", "wavelengthNumber", default=None)),
        )
        return _ok(name, {"analysis": _json_safe(result)})
    if name == "zemax_field_curvature_distortion":
        from opticcopilot.zemax.analysis import run_field_curvature_distortion

        return _ok(name, {"analysis": _json_safe(run_field_curvature_distortion(system))})
    if name == "zemax_full_field_aberration":
        from opticcopilot.zemax.analysis import run_full_field_aberration

        return _ok(name, {"analysis": _json_safe(run_full_field_aberration(system))})
    if name == "zemax_geometric_encircled_energy":
        from opticcopilot.zemax.analysis import run_encircled_energy

        return _ok(name, {"analysis": _json_safe(run_encircled_energy(system, mode="geometric"))})
    if name == "zemax_opd_fan":
        from opticcopilot.zemax.analysis import run_optical_path_fan

        return _ok(name, {"analysis": _json_safe(run_optical_path_fan(system))})
    return _fail(name, f"Unhandled special analysis tool: {name}")


def _run_direct_analysis_tool(
    name: str,
    method_name: str,
    label: str,
    args: dict[str, Any],
) -> ToolResult:
    system = _active_system()
    return _ok(name, {"analysis": _run_direct_analysis(system, method_name, label, args)})


def _run_open_analysis_page(name: str, args: dict[str, Any]) -> ToolResult:
    page = str(_pick(args, "page", "analysis", "analysisName", "name", default="")).strip()
    if not page:
        return _fail(name, "page/analysisName is required")
    candidates = _analysis_pages()
    match = next(
        (
            row
            for row in candidates
            if page.lower() in row["name"].lower() or page.lower() in row["tool"].lower()
        ),
        None,
    )
    if match is None:
        return _fail(name, f"Unknown analysis page {page!r}", details={"available": candidates})
    system = _active_system()
    analysis = getattr(system.Analyses, match["method"])()
    analysis.ApplyAndWaitForCompletion()
    return _ok(
        name,
        {"opened": match, "visible": True, "note": "Analysis object left open for OpticStudio UI."},
    )


def _run_optimization_tool(name: str, args: dict[str, Any]) -> ToolResult:
    system = _active_system()
    if name == "zemax_get_merit_function":
        return _ok(name, _read_merit_function(system, args))
    if name == "zemax_add_operand":
        return _add_operand(system, name, args)
    if name == "zemax_remove_operand":
        row = int(_pick(args, "row", "operandNumber", "index", default=0))
        if row <= 0:
            raise ValueError("row/operandNumber must be >= 1")
        system.MFE.RemoveOperandAt(row)
        return _ok(name, _read_merit_function(system, {"includeValues": True}))
    if name == "zemax_search_operands":
        query = str(_pick(args, "query", "search", "term", default="")).upper()
        limit = int(_pick(args, "limit", "maxResults", default=50))
        values, source = _merit_operand_names()
        matches = [v for v in values if not query or query in v.upper()][:limit]
        return _ok(
            name,
            {"query": query, "operands": [{"name": item} for item in matches], "source": source},
        )
    if name == "zemax_operand_help":
        operand = str(_pick(args, "operandType", "operand", "type", default="")).upper()
        names, source = _merit_operand_names()
        if operand and operand not in names:
            return _fail(
                name,
                f"Unknown operand type: {operand}",
                details={"suggestions": [v for v in names if operand in v][:10], "source": source},
            )
        return _ok(
            name,
            {
                "operand": operand,
                "exists": operand in names,
                "parameters": [
                    "Int1",
                    "Int2",
                    "Data1",
                    "Data2",
                    "Data3",
                    "Data4",
                    "Data5",
                    "Data6",
                ],
                "source": source,
            },
        )
    if name == "zemax_get_variables":
        return _ok(
            name, {"variables": _read_variables(system), "constraints": _VARIABLE_CONSTRAINTS}
        )
    if name == "zemax_set_variable_constraints":
        constraints = _pick(args, "constraints", default=[])
        if isinstance(constraints, str):
            constraints = json.loads(constraints)
        for item in constraints or []:
            number = int(_pick(dict(item), "VariableNumber", "variableNumber", "number"))
            _VARIABLE_CONSTRAINTS[number] = dict(item)
        return _ok(
            name,
            {
                "constraints": _VARIABLE_CONSTRAINTS,
                "applied_to_zemax": False,
                "note": (
                    "Constraints are session bookkeeping only; the optimizer does NOT "
                    "enforce them. To constrain variables in optimization, add merit "
                    "operands (e.g. MNCT/MXCT/CVVA bounds) via zemax_add_operand."
                ),
            },
        )
    if name == "zemax_optimize":
        return _run_local_optimizer(system, name, args)
    if name == "zemax_hammer":
        from opticcopilot.zemax.optimizer import run_hammer_optimization

        result = run_hammer_optimization(
            system, timeout_seconds=int(_pick(args, "timeoutSeconds", "timeout", default=10))
        )
        return _tool_result_to_native(name, result)
    if name == "zemax_global_search":
        from opticcopilot.zemax.optimizer import run_global_search

        result = run_global_search(
            system, timeout_seconds=int(_pick(args, "timeoutSeconds", "timeout", default=30))
        )
        return _tool_result_to_native(name, result)
    if name == "zemax_constrained_optimize":
        return _run_local_optimizer(system, name, args)
    if name == "zemax_optimization_wizard":
        return _run_optimization_wizard(system, name, args)
    if name == "zemax_forbes_merit_function":
        return _run_forbes_merit(system, name, args)
    if name == "zemax_load_merit_function_file":
        path = str(_pick(args, "filePath", "path"))
        system.MFE.LoadMeritFunction(path)
        return _ok(name, {"loaded": path, **_read_merit_function(system, {"includeValues": True})})
    if name == "zemax_save_merit_function_file":
        path = str(_pick(args, "filePath", "path"))
        system.MFE.SaveMeritFunction(path)
        return _ok(name, {"saved": path})
    if name == "zemax_multistart_optimize":
        return _run_multistart(system, name, args)
    if name == "zemax_multistart_status":
        return _ok(name, dict(_MULTISTART_STATE))
    if name == "zemax_multistart_stop":
        _MULTISTART_STATE["stop_requested"] = True
        return _ok(name, {"stop_requested": True, "running": _MULTISTART_STATE["running"]})
    return _fail(name, f"Unhandled optimization tool: {name}")


def _run_configuration_tool(name: str, args: dict[str, Any]) -> ToolResult:
    system = _active_system()
    mce = system.MCE
    if name == "zemax_get_configuration":
        return _ok(name, _read_mce(mce))
    if name == "zemax_set_number_of_configurations":
        target = int(_pick(args, "numberOfConfigurations", "count", "number", default=1))
        while int(mce.NumberOfConfigurations) < target:
            mce.AddConfiguration()
        while int(mce.NumberOfConfigurations) > target:
            mce.DeleteConfiguration(int(mce.NumberOfConfigurations))
        return _ok(name, _read_mce(mce))
    if name == "zemax_set_current_configuration":
        value = int(_pick(args, "configuration", "config", "number", default=1))
        if hasattr(mce, "SetCurrentConfiguration"):
            mce.SetCurrentConfiguration(value)
        else:
            system.MCE.CurrentConfiguration = value
        return _ok(name, _read_mce(mce))
    if name == "zemax_get_configuration_operands":
        return _ok(name, {"operands": _read_mce_operands(mce)})
    if name == "zemax_add_configuration_operand":
        row = mce.AddOperand()
        operand_type = str(_pick(args, "operandType", "type", default="THIC")).upper()
        _change_mce_operand_type(row, operand_type)
        for key in ("Param1", "Param2", "Param3", "Param4"):
            value = _pick(args, key, key.lower(), default=None)
            if value is not None and hasattr(row, key):
                setattr(row, key, value)
        return _ok(name, {"operands": _read_mce_operands(mce)})
    if name == "zemax_delete_configuration_operand":
        row = int(_pick(args, "row", "operand", "index"))
        if hasattr(mce, "RemoveOperandAt"):
            mce.RemoveOperandAt(row)
        else:
            mce.DeleteOperandAt(row)
        return _ok(name, {"operands": _read_mce_operands(mce)})
    if name == "zemax_set_configuration_operand_value":
        row = int(_pick(args, "row", "operand", "index"))
        config = int(_pick(args, "configuration", "config", default=1))
        value = _pick(args, "value")
        operand = mce.GetOperandAt(row)
        cell = operand.GetOperandCell(config)
        _set_cell_value(cell, value)
        return _ok(name, {"operands": _read_mce_operands(mce)})
    return _fail(name, f"Unhandled configuration tool: {name}")


def _run_glass_tool(name: str, args: dict[str, Any]) -> ToolResult:
    system = _active_system(required=False)
    if name == "zemax_add_material_catalog":
        if system is None:
            return _fail(name, "Zemax is not connected")
        catalog = str(_pick(args, "catalog", "catalogName", "name", default="SCHOTT"))
        system.SystemData.MaterialCatalogs.AddCatalog(catalog)
        return _ok(name, {"catalog": catalog, "catalogs": _read_glass_catalogs(system)})
    if name == "zemax_get_glass_catalogs":
        return _ok(
            name,
            {
                "catalogs": _read_glass_catalogs(system)
                if system is not None
                else _glass_catalogs_from_db()
            },
        )
    if name in {"zemax_get_glasses", "zemax_filter_glasses"}:
        catalog = _pick(args, "catalog", "catalogName", default=None)
        query = str(_pick(args, "query", "glass", "name", default="")).upper()
        nd_min = _optional_float(_pick(args, "ndMin", "minNd", default=None))
        nd_max = _optional_float(_pick(args, "ndMax", "maxNd", default=None))
        vd_min = _optional_float(_pick(args, "vdMin", "minVd", default=None))
        vd_max = _optional_float(_pick(args, "vdMax", "maxVd", default=None))
        limit = int(_pick(args, "limit", "maxResults", default=100))
        rows = []
        for row in _load_glass_db():
            if catalog and str(row.get("catalog", "")).upper() != str(catalog).upper():
                continue
            if query and query not in str(row.get("name", row.get("glass", ""))).upper():
                continue
            nd = _optional_float(row.get("nd"))
            vd = _optional_float(row.get("vd"))
            if nd_min is not None and (nd is None or nd < nd_min):
                continue
            if nd_max is not None and (nd is None or nd > nd_max):
                continue
            if vd_min is not None and (vd is None or vd < vd_min):
                continue
            if vd_max is not None and (vd is None or vd > vd_max):
                continue
            rows.append(row)
            if len(rows) >= limit:
                break
        return _ok(
            name, {"glasses": rows, "count": len(rows), "source": "data/learned/glass_database"}
        )
    if name == "zemax_export_glass_catalog":
        output = Path(
            str(
                _pick(
                    args,
                    "filePath",
                    "path",
                    "outputPath",
                    default="data/learned/glass_database/exported_glasses.csv",
                )
            )
        )
        output.parent.mkdir(parents=True, exist_ok=True)
        rows = _load_glass_db()
        with output.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=sorted({key for row in rows for key in row}))
            writer.writeheader()
            writer.writerows(rows)
        return _ok(name, {"path": str(output), "count": len(rows)})
    return _fail(name, f"Unhandled glass tool: {name}")


def _run_system_settings_tool(name: str, args: dict[str, Any]) -> ToolResult:
    system = _active_system()
    prop_map = {
        "afocal_mode": ("AfocalMode", "Afocal"),
        "apodization": ("Apodization",),
        "clear_semi_diameter_margin": ("ClearSemiDiameterMargin", "SemiDiameterMargin"),
        "mtf_units": ("MtfUnits", "MTFUnits"),
        "ray_aiming": ("RayAiming",),
    }
    setting_key = name.removeprefix("zemax_get_").removeprefix("zemax_set_")
    props = prop_map[setting_key]
    data = system.SystemData
    if name.startswith("zemax_get_"):
        obj, prop = _first_attr(data, props)
        return _ok(name, {"property": prop, "value": _json_safe(obj)})
    value = _pick(args, "value", setting_key, "enabled", default=None)
    if value is None:
        raise ValueError("value is required")
    _set_first_attr(data, props, value)
    obj, prop = _first_attr(data, props)
    return _ok(name, {"property": prop, "value": _json_safe(obj)})


# 部分分析页在某些 OpticStudio 版本/许可下不存在；指向等效的可用工具。
_ANALYSIS_FALLBACK_HINT = {
    "New_RMSSpot": "zemax_standard_spot（含每视场 RMS/最大光斑半径）",
    "New_RMSField": "zemax_standard_spot",
    "New_CardinalPoints": "analyze_lens 或 zosapi EFFL 操作数读取焦距/主面",
}


def _run_direct_analysis(
    system: Any, method_name: str, label: str, args: dict[str, Any]
) -> dict[str, Any]:
    analyses = system.Analyses
    create = getattr(analyses, method_name, None)
    if not callable(create):
        hint = _ANALYSIS_FALLBACK_HINT.get(method_name)
        suffix = f" 改用 {hint}。" if hint else ""
        raise RuntimeError(
            f"OpticStudio Analyses.{method_name} 在本版本不可用。{suffix}"
        )
    analysis = create()
    close_analysis = bool(_pick(args, "close", default=True))
    try:
        _apply_analysis_settings(analysis, args)
        analysis.ApplyAndWaitForCompletion()
        results = analysis.GetResults()
        return {
            "analysis_name": label,
            "method": method_name,
            "results": _extract_analysis_result(
                results, label, int(_pick(args, "maxTextChars", "max_text_chars", default=20000))
            ),
        }
    finally:
        if close_analysis:
            try:
                analysis.Close()
            except Exception:
                pass


def _apply_analysis_settings(analysis: Any, args: dict[str, Any]) -> None:
    try:
        settings = analysis.GetSettings()
    except Exception:
        return
    for arg_key, attr_names in {
        "frequency": ("MaximumFrequency", "Frequency"),
        "maxFrequency": ("MaximumFrequency",),
        "wavelength": ("Wavelength", "WavelengthNumber"),
        "wavelengthNumber": ("WavelengthNumber",),
        "field": ("Field", "FieldNumber"),
        "fieldNumber": ("FieldNumber",),
        "surface": ("Surface", "SurfaceNumber"),
        "sampling": ("Sampling", "SampleSize"),
    }.items():
        if arg_key not in args:
            continue
        for attr in attr_names:
            if hasattr(settings, attr):
                try:
                    setattr(settings, attr, args[arg_key])
                    break
                except Exception:
                    continue


def _extract_analysis_result(results: Any, label: str, max_text_chars: int) -> dict[str, Any]:
    text = _extract_text_file(results, label)
    return {
        "text": text[:max_text_chars] if text else "",
        "text_truncated": bool(text and len(text) > max_text_chars),
        "series": _extract_series(results),
        "grids": _extract_grids(results),
        "properties": _object_properties(results, limit=120),
    }


def _extract_text_file(results: Any, label: str) -> str:
    get_text = getattr(results, "GetTextFile", None)
    if not callable(get_text):
        return ""
    path = (
        Path(tempfile.gettempdir())
        / f"opticcopilot_{label.replace(' ', '_')}_{uuid.uuid4().hex}.txt"
    )
    try:
        ok = get_text(str(path))
        if ok is False or not path.exists():
            return ""
        for encoding in ("utf-16", "utf-8-sig", "utf-8"):
            try:
                return path.read_text(encoding=encoding)
            except UnicodeDecodeError:
                continue
        return path.read_text(errors="replace")
    finally:
        try:
            path.unlink()
        except OSError:
            pass


def _extract_series(results: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        count = int(getattr(results, "NumberOfDataSeries", 0) or 0)
        for index in range(count):
            series = results.GetDataSeries(index)
            rows.append(_json_safe(series))
    except Exception:
        pass
    return rows


def _extract_grids(results: Any) -> list[dict[str, Any]]:
    grids: list[dict[str, Any]] = []
    data_grids = getattr(results, "DataGrids", None)
    if data_grids is None:
        return grids
    try:
        for grid in data_grids:
            grids.append(_json_safe(grid))
    except Exception:
        pass
    return grids


def _connection_status(conn: Any) -> dict[str, Any]:
    app = conn.application
    system = conn.primary_system
    return {
        "connected": bool(conn.is_connected),
        "mode": conn.connection_mode,
        "zemax_directory": conn.zemax_directory,
        "version": str(getattr(app, "Version", "") or "") if app is not None else "",
        "system": _system_summary(system) if system is not None else None,
    }


def _active_system(*, required: bool = True) -> Any:
    from opticcopilot.zemax.helpers import get_zemax_connection

    conn = get_zemax_connection()
    if not conn.is_connected or conn.primary_system is None:
        if required:
            raise RuntimeError("Zemax is not connected; call zemax_connect first")
        return None
    return conn.primary_system


def _system_summary(system: Any) -> dict[str, Any]:
    if system is None:
        return {}
    return {
        "title": _safe_str(_get_system_title(system)),
        "file": _safe_str(getattr(system, "SystemFile", "") or getattr(system, "FileName", "")),
        "surface_count": int(getattr(system.LDE, "NumberOfSurfaces", 0) or 0)
        if hasattr(system, "LDE")
        else 0,
        "aperture": _read_aperture(system),
        "fields": _read_fields(system),
        "wavelengths": _read_wavelengths(system),
    }


def _get_system_title(system: Any) -> str:
    data = getattr(system, "SystemData", None)
    title_notes = getattr(data, "TitleNotes", None)
    return str(
        getattr(title_notes, "Title", "")
        or getattr(data, "Title", "")
        or getattr(system, "Title", "")
    )


def _set_system_title(system: Any, title: str) -> None:
    data = system.SystemData
    title_notes = getattr(data, "TitleNotes", None)
    if title_notes is not None and hasattr(title_notes, "Title"):
        title_notes.Title = title
    elif hasattr(data, "Title"):
        data.Title = title


def _all_surfaces(system: Any) -> list[dict[str, Any]]:
    return [_read_surface(system, index) for index in range(int(system.LDE.NumberOfSurfaces))]


def _surface_index(args: dict[str, Any]) -> int:
    return int(_pick(args, "surfaceNumber", "surface", "index", "position", default=1))


def _image_surface_index(system: Any) -> int:
    return max(1, int(system.LDE.NumberOfSurfaces) - 1)


def _read_surface(system: Any, index: int) -> dict[str, Any]:
    surface = system.LDE.GetSurfaceAt(index)
    return {
        "surface": index,
        "type": _safe_str(
            getattr(surface, "TypeName", "")
            or getattr(surface, "SurfaceType", "")
            or getattr(surface, "Type", "")
        ),
        "radius": _safe_float(getattr(surface, "Radius", None)),
        "thickness": _safe_float(getattr(surface, "Thickness", None)),
        "material": _safe_str(getattr(surface, "Material", "")),
        "semi_diameter": _safe_float(getattr(surface, "SemiDiameter", None)),
        "conic": _safe_float(getattr(surface, "Conic", None)),
        "comment": _safe_str(getattr(surface, "Comment", "")),
        "is_stop": bool(getattr(surface, "IsStop", False)),
    }


def _apply_surface_fields(surface: Any, args: dict[str, Any]) -> None:
    fields = dict(_pick(args, "surfaceData", "surface", "data", default={}) or {})
    fields.update(args)
    mapping = {
        "radius": "Radius",
        "thickness": "Thickness",
        "material": "Material",
        "glass": "Material",
        "semiDiameter": "SemiDiameter",
        "semi_diameter": "SemiDiameter",
        "semidiameter": "SemiDiameter",
        "conic": "Conic",
        "comment": "Comment",
    }
    for key, attr in mapping.items():
        if key in fields and fields[key] is not None:
            setattr(surface, attr, fields[key])


def _read_aspheric_surface(system: Any, index: int) -> dict[str, Any]:
    row = _read_surface(system, index)
    surface = system.LDE.GetSurfaceAt(index)
    params: dict[str, Any] = {}
    for number in range(1, 21):
        try:
            cell = surface.GetCellAt(number)
            value = getattr(cell, "DoubleValue", None)
            if value not in (None, 0, 0.0):
                params[str(number)] = _safe_float(value)
        except Exception:
            continue
    row["parameters"] = params
    return row


def _set_surface_parameter(surface: Any, key: str, value: Any) -> None:
    normalized = str(key).lower().replace("data", "").replace("parameter", "").replace("param", "")
    if normalized.isdigit() and hasattr(surface, "GetCellAt"):
        cell = surface.GetCellAt(int(normalized))
        _set_cell_value(cell, value)
        return
    if hasattr(surface, key):
        setattr(surface, key, value)
        return
    raise RuntimeError(f"Surface parameter {key!r} is not available")


def _surface_solve_cell(surface: Any, name: str) -> Any:
    mapping = {
        "radius": "RadiusCell",
        "thickness": "ThicknessCell",
        "semi_diameter": "SemiDiameterCell",
        "semidiameter": "SemiDiameterCell",
        "conic": "ConicCell",
    }
    attr = mapping.get(name.lower(), name)
    cell = getattr(surface, attr, None)
    if cell is None:
        raise RuntimeError(f"Solve cell {name!r} is not available")
    return cell


def _read_surface_solves(system: Any, index: int) -> dict[str, Any]:
    surface = system.LDE.GetSurfaceAt(index)
    result = {}
    for name in ("radius", "thickness", "semi_diameter", "conic"):
        try:
            cell = _surface_solve_cell(surface, name)
            solve = getattr(cell, "SolveData", None) or getattr(cell, "Solve", None)
            result[name] = (
                _json_safe(solve) if solve is not None else _object_properties(cell, limit=20)
            )
        except Exception as exc:
            result[name] = {"error": str(exc)}
    return result


def _read_fields(system: Any) -> list[dict[str, Any]]:
    fields = system.SystemData.Fields
    rows = []
    for index in range(1, int(fields.NumberOfFields) + 1):
        field = fields.GetField(index)
        rows.append(
            {
                "number": index,
                "x": _safe_float(getattr(field, "X", None)),
                "y": _safe_float(getattr(field, "Y", None)),
                "weight": _safe_float(getattr(field, "Weight", None)),
            }
        )
    return rows


def _set_fields(system: Any, args: dict[str, Any]) -> None:
    from opticcopilot.zemax.fields import set_fields

    field_type = str(_pick(args, "fieldType", "field_type", default="Angle"))
    raw_fields = _pick(args, "fields")
    normalized = []
    for item in raw_fields:
        if isinstance(item, dict):
            normalized.append(
                (
                    float(item.get("x", item.get("X", 0.0))),
                    float(item.get("y", item.get("Y", 0.0))),
                    float(item.get("weight", item.get("Weight", 1.0))),
                )
            )
        else:
            normalized.append(
                (float(item[0]), float(item[1]), float(item[2] if len(item) > 2 else 1.0))
            )
    set_fields(system, field_type, normalized)


def _set_number_of_fields(system: Any, count: int) -> None:
    fields = system.SystemData.Fields
    while int(fields.NumberOfFields) < count:
        fields.AddField(0.0, 0.0, 1.0)
    while int(fields.NumberOfFields) > count:
        fields.DeleteFieldAt(int(fields.NumberOfFields))


def _read_wavelengths(system: Any) -> list[dict[str, Any]]:
    wavelengths = system.SystemData.Wavelengths
    rows = []
    for index in range(1, int(wavelengths.NumberOfWavelengths) + 1):
        row = wavelengths.GetWavelength(index)
        rows.append(
            {
                "number": index,
                "wavelength": _safe_float(getattr(row, "Wavelength", None)),
                "weight": _safe_float(getattr(row, "Weight", None)),
            }
        )
    return rows


def _set_wavelengths(system: Any, args: dict[str, Any]) -> None:
    rows = _pick(args, "wavelengths")
    if not rows:
        raise ValueError("wavelengths cannot be empty")
    wl_data = system.SystemData.Wavelengths
    while int(wl_data.NumberOfWavelengths) > 1:
        wl_data.RemoveWavelength(int(wl_data.NumberOfWavelengths))
    for idx, item in enumerate(rows, start=1):
        if isinstance(item, dict):
            wavelength = float(item.get("wavelength", item.get("value")))
            weight = float(item.get("weight", 1.0))
        else:
            wavelength = float(item)
            weight = 1.0
        if idx == 1:
            row = wl_data.GetWavelength(1)
            row.Wavelength = wavelength
            row.Weight = weight
        else:
            wl_data.AddWavelength(wavelength, weight)


def _set_number_of_wavelengths(system: Any, count: int) -> None:
    wl_data = system.SystemData.Wavelengths
    while int(wl_data.NumberOfWavelengths) < count:
        wl_data.AddWavelength(0.55, 1.0)
    while int(wl_data.NumberOfWavelengths) > count:
        wl_data.RemoveWavelength(int(wl_data.NumberOfWavelengths))


def _read_aperture(system: Any) -> dict[str, Any]:
    aperture = system.SystemData.Aperture
    return {
        "type": _safe_str(getattr(aperture, "ApertureType", getattr(aperture, "Type", ""))),
        "value": _safe_float(getattr(aperture, "ApertureValue", None)),
        "stop_surface": _safe_int(getattr(aperture, "StopSurface", None)),
    }


def _set_aperture(system: Any, args: dict[str, Any]) -> None:
    aperture = system.SystemData.Aperture
    aperture_type = _pick(args, "apertureType", "type", default=None)
    value = _pick(args, "value", "apertureValue", default=None)
    if aperture_type is not None:
        try:
            import ZOSAPI  # type: ignore[import-not-found]

            enum_cls = getattr(ZOSAPI.SystemData, "ApertureType", None) or getattr(
                ZOSAPI.SystemData, "ZemaxApertureType", None
            )
            if enum_cls is not None and hasattr(enum_cls, str(aperture_type)):
                aperture_type = getattr(enum_cls, str(aperture_type))
        except Exception:
            pass
        if hasattr(aperture, "ApertureType"):
            aperture.ApertureType = aperture_type
        else:
            aperture.Type = aperture_type
    if value is not None:
        aperture.ApertureValue = float(value)


def _read_merit_function(system: Any, args: dict[str, Any]) -> dict[str, Any]:
    from opticcopilot.zemax.merit import dump_mfe_operands, get_merit_function_value

    include_values = bool(_pick(args, "includeValues", "include_values", default=True))
    start = int(_pick(args, "startRow", "start_row", default=0) or 0)
    end = int(_pick(args, "endRow", "end_row", default=0) or 0)
    rows = dump_mfe_operands(system.MFE)
    if start > 0 or end > 0:
        rows = [
            row
            for row in rows
            if (start <= 0 or int(row.get("row", 0)) >= start)
            and (end <= 0 or int(row.get("row", 0)) <= end)
        ]
    total = get_merit_function_value(system) if include_values else None
    return {
        "total_merit": total,
        "number_of_operands": int(system.MFE.NumberOfOperands),
        "operands": rows,
    }


def _add_operand(system: Any, name: str, args: dict[str, Any]) -> ToolResult:
    from opticcopilot.zemax.merit import add_operand

    operand_type = str(_pick(args, "operandType", "type", "operand_type")).upper()
    params = {
        key: _pick(args, key, key.lower(), default=None)
        for key in ("Int1", "Int2", "Data1", "Data2", "Data3", "Data4", "Data5", "Data6")
    }
    params = {key: value for key, value in params.items() if value is not None}
    add_operand(
        system,
        operand_type,
        target=float(_pick(args, "target", default=0.0)),
        weight=float(_pick(args, "weight", default=1.0)),
        insert_at=_optional_int(_pick(args, "insertAt", "insert_at", default=None)),
        **params,
    )
    return _ok(name, _read_merit_function(system, {"includeValues": True}))


def _run_local_optimizer(system: Any, name: str, args: dict[str, Any]) -> ToolResult:
    from opticcopilot.zemax.optimizer import run_local_optimization

    algorithm = str(_pick(args, "algorithm", default="damped_least_squares"))
    cycles = int(_pick(args, "cycles", "maxCycles", "max_cycles", default=10))
    return _tool_result_to_native(
        name, run_local_optimization(system, algorithm=algorithm, max_cycles=cycles)
    )


def _run_optimization_wizard(system: Any, name: str, args: dict[str, Any]) -> ToolResult:
    from opticcopilot.zemax.merit import build_default_image_quality_merit

    count = build_default_image_quality_merit(
        system,
        criterion=str(_pick(args, "criterion", default="spot")),
        optimization_type=str(_pick(args, "optimizationType", "optimization_type", default="rms")),
        reference=str(_pick(args, "reference", default="centroid")),
        rings=int(_pick(args, "rings", default=4)),
        arms=int(_pick(args, "arms", default=6)),
        overall_weight=float(_pick(args, "overallWeight", "overall_weight", default=1.0)),
    )
    return _ok(
        name, {"operands_added": count, **_read_merit_function(system, {"includeValues": True})}
    )


def _run_forbes_merit(system: Any, name: str, args: dict[str, Any]) -> ToolResult:
    """Create a real OPD-based merit using Forbes-style pupil sampling counts."""

    from opticcopilot.zemax.merit import add_operand

    rings = max(1, int(_pick(args, "rings", default=3)))
    arms = max(4, int(_pick(args, "arms", default=8)))
    weight = float(_pick(args, "weight", default=1.0))
    points = _pupil_samples(rings, arms)
    fields = range(1, int(system.SystemData.Fields.NumberOfFields) + 1)
    wavelengths = range(1, int(system.SystemData.Wavelengths.NumberOfWavelengths) + 1)
    added = 0
    for field in fields:
        for wavelength in wavelengths:
            for px, py in points:
                add_operand(
                    system,
                    "OPDX",
                    target=0.0,
                    weight=weight,
                    Int1=field,
                    Int2=wavelength,
                    Data1=px,
                    Data2=py,
                )
                added += 1
    return _ok(
        name,
        {
            "operands_added": added,
            "pupil_samples": points,
            **_read_merit_function(system, {"includeValues": True}),
        },
    )


def _pupil_samples(rings: int, arms: int) -> list[tuple[float, float]]:
    points = [(0.0, 0.0)]
    for ring in range(1, rings + 1):
        rho = ring / rings
        for arm in range(arms):
            theta = 2.0 * math.pi * arm / arms
            points.append((round(rho * math.cos(theta), 6), round(rho * math.sin(theta), 6)))
    return points


def _run_multistart(system: Any, name: str, args: dict[str, Any]) -> ToolResult:
    from opticcopilot.zemax.optimizer import run_local_optimization

    trials = int(_pick(args, "maxTrials", "trials", default=3))
    _MULTISTART_STATE.update(
        {"running": True, "stop_requested": False, "started_at": time.time(), "completed_at": None}
    )
    results = []
    try:
        for trial in range(1, trials + 1):
            if _MULTISTART_STATE.get("stop_requested"):
                break
            result = run_local_optimization(
                system, max_cycles=int(_pick(args, "cycles", default=5))
            )
            results.append(_json_safe(result))
            _MULTISTART_STATE.update({"current_trial": trial, "last_result": results[-1]})
    finally:
        _MULTISTART_STATE.update(
            {"running": False, "completed_at": time.time(), "results": results}
        )
    return _ok(name, dict(_MULTISTART_STATE))


def _read_variables(system: Any) -> list[dict[str, Any]]:
    variables = []
    number = 1
    for surface_index in range(1, max(1, int(system.LDE.NumberOfSurfaces) - 1)):
        surface = system.LDE.GetSurfaceAt(surface_index)
        for param in ("radius", "thickness", "semi_diameter", "conic"):
            try:
                cell = _surface_solve_cell(surface, param)
                solve = str(
                    _json_safe(getattr(cell, "SolveData", None) or getattr(cell, "Solve", None))
                )
                if "variable" in solve.lower() or bool(getattr(cell, "IsVariable", False)):
                    variables.append(
                        {
                            "variable_number": number,
                            "surface": surface_index,
                            "parameter": param,
                            "value": _safe_float(getattr(surface, _solve_param_attr(param), None)),
                            "solve": solve,
                            "constraint": _VARIABLE_CONSTRAINTS.get(number),
                        }
                    )
                    number += 1
            except Exception:
                continue
    return variables


def _solve_param_attr(param: str) -> str:
    return {
        "radius": "Radius",
        "thickness": "Thickness",
        "semi_diameter": "SemiDiameter",
        "conic": "Conic",
    }[param]


def _merit_operand_names() -> tuple[list[str], str]:
    """Return (operand names, source). Source must reflect reality:
    full real reflection from ZOSAPI, or the small builtin API-name fallback."""
    try:
        import ZOSAPI  # type: ignore[import-not-found]

        enum_cls = ZOSAPI.Editors.MFE.MeritOperandType
        return (
            sorted(str(item) for item in enum_cls.GetNames(enum_cls)),
            "real_zosapi_reflection:ZOSAPI.Editors.MFE.MeritOperandType",
        )
    except Exception:
        common = (
            "EFFL TOTR TOTL RSCE RSCH REAY REAX MTFT MTFS OPDX OPDY OPDM "
            "DIMX DIMY DMFS BLNK"
        ).split()
        return sorted(common), "builtin_partial_fallback_zosapi_unavailable"


def _tool_result_to_native(name: str, result: Any) -> ToolResult:
    if isinstance(result, ToolResult):
        if result.success:
            return _ok(name, {"result": _json_safe(result.data)})
        return ToolResult.fail(result.error or f"{name} failed")
    return _ok(name, {"result": _json_safe(result)})


def _read_mce(mce: Any) -> dict[str, Any]:
    return {
        "number_of_configurations": int(getattr(mce, "NumberOfConfigurations", 0) or 0),
        "current_configuration": _safe_int(getattr(mce, "CurrentConfiguration", None)),
        "operands": _read_mce_operands(mce),
    }


def _read_mce_operands(mce: Any) -> list[dict[str, Any]]:
    rows = []
    count = int(getattr(mce, "NumberOfOperands", 0) or 0)
    for index in range(1, count + 1):
        operand = mce.GetOperandAt(index)
        rows.append(
            {
                "row": index,
                "type": _safe_str(
                    getattr(operand, "Type", "") or getattr(operand, "RowTypeName", "")
                ),
                "properties": _object_properties(operand, limit=30),
            }
        )
    return rows


def _change_mce_operand_type(row: Any, operand_type: str) -> None:
    try:
        import ZOSAPI  # type: ignore[import-not-found]

        row.ChangeType(getattr(ZOSAPI.Editors.MCE.MultiConfigOperandType, operand_type))
    except Exception as exc:
        raise RuntimeError(f"Unknown MCE operand type {operand_type}: {exc}") from exc


def _read_glass_catalogs(system: Any) -> list[str]:
    catalogs = getattr(system.SystemData, "MaterialCatalogs", None)
    if catalogs is None:
        return _glass_catalogs_from_db()
    for method_name in ("GetCatalogs", "GetMaterialCatalogs"):
        method = getattr(catalogs, method_name, None)
        if callable(method):
            try:
                return [str(item) for item in method()]
            except Exception:
                pass
    count = int(getattr(catalogs, "NumberOfCatalogs", 0) or 0)
    rows = []
    for index in range(1, count + 1):
        for method_name in ("GetCatalog", "GetCatalogAt"):
            method = getattr(catalogs, method_name, None)
            if callable(method):
                try:
                    rows.append(str(method(index)))
                    break
                except Exception:
                    continue
    return rows or _glass_catalogs_from_db()


def _glass_catalogs_from_db() -> list[str]:
    return sorted(
        {
            str(row.get("catalog", "")).strip()
            for row in _load_glass_db()
            if str(row.get("catalog", "")).strip()
        }
    )


def _load_glass_db() -> list[dict[str, Any]]:
    path = (
        Path(__file__).resolve().parents[3]
        / "data"
        / "learned"
        / "glass_database"
        / "glass_database.json"
    )
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return [dict(row) for row in data] if isinstance(data, list) else []


def _first_attr(obj: Any, names: tuple[str, ...]) -> tuple[Any, str]:
    for name in names:
        if hasattr(obj, name):
            return getattr(obj, name), name
    raise RuntimeError(f"None of these properties are available: {names}")


def _set_first_attr(obj: Any, names: tuple[str, ...], value: Any) -> None:
    for name in names:
        if hasattr(obj, name):
            setattr(obj, name, value)
            return
    raise RuntimeError(f"None of these properties are writable: {names}")


def _analysis_pages() -> list[dict[str, str]]:
    pages = [
        {"tool": tool, "name": label, "method": method}
        for tool, (method, label) in sorted(ANALYSIS_METHODS.items())
    ]
    pages.extend(
        [
            {"tool": "zemax_fft_mtf", "name": "FFT MTF", "method": "New_FftMtf"},
            {"tool": "zemax_spot_diagram", "name": "Spot Diagram", "method": "New_StandardSpot"},
            {"tool": "zemax_ray_fan", "name": "Ray Fan", "method": "New_RayFan"},
            {
                "tool": "zemax_field_curvature_distortion",
                "name": "Field Curvature and Distortion",
                "method": "New_FieldCurvatureAndDistortion",
            },
            {
                "tool": "zemax_full_field_aberration",
                "name": "Full Field Aberration",
                "method": "New_FullFieldAberration",
            },
        ]
    )
    return pages


def _object_properties(obj: Any, *, limit: int = 50) -> dict[str, Any]:
    result = {}
    for name in dir(obj):
        if len(result) >= limit:
            break
        if name.startswith("_"):
            continue
        try:
            value = getattr(obj, name)
        except Exception:
            continue
        if callable(value):
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            result[name] = value
    return result


def _set_cell_value(cell: Any, value: Any) -> None:
    if isinstance(value, int) and hasattr(cell, "IntegerValue"):
        cell.IntegerValue = value
    elif isinstance(value, (int, float)) and hasattr(cell, "DoubleValue"):
        cell.DoubleValue = float(value)
    elif hasattr(cell, "StringValue"):
        cell.StringValue = str(value)
    elif hasattr(cell, "Value"):
        cell.Value = value
    else:
        raise RuntimeError("Cell has no writable value property")


def _pick(args: dict[str, Any], *names: str, default: Any = ...) -> Any:
    for name in names:
        if name in args:
            return args[name]
    if default is not ...:
        return default
    raise ValueError(f"Missing required argument; expected one of {names}")


def _optional_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    return int(value)


def _optional_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _safe_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _safe_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _safe_str(value: Any) -> str:
    return "" if value is None else str(value)


def _json_safe(value: Any, depth: int = 0) -> Any:
    # 深度放宽到 12：原 4 会把分析结果里的深层坐标数组提前 repr() 成字符串，
    # 导致 _compact_analysis 无法折叠它们（只认 list）。分析结果来自 model_dump，
    # 是无环的纯 dict/list，放宽安全。
    if depth > 12:
        return repr(value)
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {str(k): _json_safe(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v, depth + 1) for v in value]
    if hasattr(value, "model_dump"):
        return _json_safe(value.model_dump(), depth + 1)
    try:
        if hasattr(value, "ToString"):
            text = str(value.ToString())
            if text and text != type(value).__name__:
                return text
    except Exception:
        pass
    props = _object_properties(value, limit=30)
    return props or repr(value)


_MAX_ARRAY = 32  # 超过此长度的数值数组折叠为统计量，避免 token 爆炸


def _is_number_list(value: Any) -> bool:
    return (
        isinstance(value, list)
        and len(value) > _MAX_ARRAY
        and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value)
    )


def _drop_ray_cloud(value: dict[str, Any], depth: int) -> dict[str, Any]:
    """丢弃原始光线落点坐标，只留点数与质心。

    **不重算 RMS/几何半径**——那会因缺少 Zemax 的光瞳采样/波长加权而偏差 ~10%，
    且与结果中 Zemax 自报的权威 rms_radius/geo_radius 冲突。质心是精确均值，保留无害。
    """
    xs, ys = value["x"], value["y"]
    n = min(len(xs), len(ys))
    kept = {
        k: _compact_analysis(v, depth + 1)
        for k, v in value.items()
        if k not in ("x", "y", "value")
    }
    kept["ray_count"] = n
    if n:
        kept["centroid"] = [sum(xs[:n]) / n, sum(ys[:n]) / n]
    kept["_raw_coords_omitted"] = "原始光线坐标已省略；RMS/几何光斑半径见本结果中 Zemax 自报的汇总字段"
    return kept


def _downsample(values: list[float]) -> dict[str, Any]:
    """对长数值曲线等间隔降采样保形（保留形状，而非压成 min/max/mean）。

    像差曲线/包围能量曲线等的形状是有诊断意义的，min/max/mean 会丢掉它。
    """
    n = len(values)
    step = n / _MAX_ARRAY
    sampled = [values[min(int(i * step), n - 1)] for i in range(_MAX_ARRAY)]
    return {"_downsampled_from": n, "samples": sampled}


def _compact_analysis(value: Any, depth: int = 0) -> Any:
    """递归压缩分析结果，保真优先：
    - 原始光线坐标云 → 删除原始点，保留点数/质心；RMS 等用 Zemax 权威汇总（不重算）。
    - 其他超长数值数组 → 等间隔降采样保形。
    短数组（MTF 曲线、Zernike 系数等）原样保留。
    """
    if depth > 14:
        return value
    if isinstance(value, dict):
        if _is_number_list(value.get("x")) and _is_number_list(value.get("y")):
            return _drop_ray_cloud(value, depth)
        return {k: _compact_analysis(v, depth + 1) for k, v in value.items()}
    if _is_number_list(value):
        return _downsample(value)
    if isinstance(value, list):
        return [_compact_analysis(v, depth + 1) for v in value]
    return value


def _ok(tool: str, data: dict[str, Any]) -> ToolResult:
    return ToolResult.ok({"tool": tool, "success": True, **_compact_analysis(_json_safe(data))})


def _fail(
    tool: str,
    message: str,
    *,
    code: str = capability_not_supported,
    details: dict[str, Any] | None = None,
) -> ToolResult:
    return ToolResult.fail(
        StructuredError(
            code=code,
            message=message,
            details={"tool": tool, **(details or {})},
        )
    )


_SPECIAL_DESCRIPTIONS = {
    "zemax_set_variable_constraints": (
        "Record variable constraints for reference only — NOT enforced by the optimizer; "
        "express real bounds as merit operands via zemax_add_operand."
    ),
    "zemax_multistart_stop": (
        "Request multistart stop. Note: tools execute serially on one Zemax thread, so this "
        "can only take effect between runs, not while zemax_multistart_optimize is executing."
    ),
}


def _tool_description(name: str) -> str:
    if name in _SPECIAL_DESCRIPTIONS:
        return _SPECIAL_DESCRIPTIONS[name]
    if name in ANALYSIS_METHODS:
        return f"Run real OpticStudio analysis page: {ANALYSIS_METHODS[name][1]}."
    if name in SPECIAL_ANALYSIS_TOOLS:
        return f"Run Zemax analysis tool {name} through Python ZOS-API."
    if name in SYSTEM_TOOLS:
        return f"Control the active Zemax OpticStudio session: {name}."
    if name in LENS_DATA_TOOLS:
        return f"Read or edit Lens Data Editor/system data through real ZOS-API: {name}."
    if name in OPTIMIZATION_TOOLS:
        return f"Read or edit the Merit Function Editor and run real optimization: {name}."
    if name in CONFIGURATION_TOOLS:
        return f"Read or edit Multi-Configuration Editor data: {name}."
    if name in GLASS_TOOLS:
        return f"Read or edit Zemax material catalog/glass data: {name}."
    if name in SYSTEM_SETTINGS_TOOLS:
        return f"Read or edit OpticStudio system setting: {name}."
    return f"Built-in Zemax tool: {name}."
