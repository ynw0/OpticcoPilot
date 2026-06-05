"""API route for lens analysis."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from opticcopilot.config import get_settings
from opticcopilot.tools.registry import ToolRegistry, register_all
from opticcopilot.tools.schemas import StructuredError
from opticcopilot.tools.tool_router import ToolRouter

logger = logging.getLogger(__name__)


def _resolve_uploaded_system_id(request: dict[str, Any]) -> str | None:
    """Resolve a WebUI uploaded filename into a real lens file path."""
    system_id = request.get("system_id")
    if system_id:
        return str(system_id)

    filename = request.get("filename")
    if not filename:
        return None

    safe_name = Path(str(filename)).name
    outputs_dir = Path(get_settings().web.outputs_dir).resolve()
    candidate = (outputs_dir / safe_name).resolve()
    if not str(candidate).lower().startswith(str(outputs_dir).lower()):
        return None
    return str(candidate)


def analyze(request: dict | None = None) -> dict:
    """Analyze endpoint - runs lens analysis via the analyze_lens tool.

    Accepts a request dict with system identifier and analysis type(s)
    and returns the structured tool result.

    Args:
        request: Dict containing ``system_id`` and ``analysis_type``
            (single string or list of strings).

    Returns:
        Structured response: ``{"ok": True, "data": {...}}`` or
        ``{"ok": False, "error": {...}}``.
    """
    request = request or {}

    system_id = _resolve_uploaded_system_id(request)
    if not system_id:
        return {
            "ok": False,
            "error": StructuredError(
                code="validation_error",
                message="Missing required field: system_id",
            ).model_dump(),
        }

    analysis_type = request.get("analysis_type", "")
    if isinstance(analysis_type, str):
        analysis_types = [
            t.strip() for t in analysis_type.split(",") if t.strip()
        ]
    elif isinstance(analysis_type, list):
        analysis_types = [str(t).strip() for t in analysis_type if t]
    else:
        analysis_types = []

    if not analysis_types:
        analysis_types = [
            "mtf",
            "spot",
            "seidel",
            "wavefront",
            "field_curvature",
            "distortion",
            "longitudinal_aberration",
            "lateral_color",
            "zernike",
            "full_field_aberration",
            "relative_illumination",
            "encircled_energy",
            "cra",
            "ray_fan",
            "system_layout",
        ]
    elif len(analysis_types) == 1 and analysis_types[0].lower() in {"full", "all", "comprehensive"}:
        analysis_types = [
            "mtf",
            "spot",
            "seidel",
            "wavefront",
            "field_curvature",
            "distortion",
            "longitudinal_aberration",
            "lateral_color",
            "zernike",
            "full_field_aberration",
            "polarization_pupil_map",
            "relative_illumination",
            "encircled_energy",
            "cra",
            "ray_fan",
            "optical_path_fan",
            "system_layout",
        ]

    tool_params = {
        "system_id": system_id,
        "analysis_types": analysis_types,
    }

    # Auto-load common glass catalogs before analysis
    try:
        from opticcopilot.zemax.helpers import get_zemax_connection
        from opticcopilot.zemax.materials import ensure_common_glass_catalogs
        conn = get_zemax_connection()
        if conn.is_connected:
            ensure_common_glass_catalogs(conn)
    except Exception as exc:
        logger.warning("Auto-load glass catalogs failed: %s", exc)

    registry = ToolRegistry()
    register_all(registry)
    router = ToolRouter(registry=registry)

    try:
        result = router.execute("analyze_lens", **tool_params)
    except Exception as exc:
        logger.error("analyze_lens failed: %s", exc, exc_info=True)
        return {
            "ok": False,
            "error": StructuredError(
                code="unknown_error",
                message=f"Tool execution failed: {exc}",
            ).model_dump(),
        }

    if result.success:
        _attach_ai_interpretation(result.data)
        return {"ok": True, "data": result.data}
    return {"ok": False, "error": result.error}


def _attach_ai_interpretation(data: dict) -> None:
    """Attach LLM interpretation when available; keep failures explicit."""
    try:
        from opticcopilot.agents.analysis import AnalysisAgent
        from opticcopilot.agents.base import TaskContext

        agent = AnalysisAgent()
        task = TaskContext(
            goal="Interpret real Zemax optical analysis results for the user.",
            context={
                "analysis_results": _compact_analysis_for_ai(data),
                "specs": data.get("params", {}),
            },
            llm_context={
                "system_prompt": (
                    "You are a senior optical designer interpreting real Zemax/ZOS-API analysis results. "
                    "Only judge from real data present in the input; do not invent missing metrics. "
                    "Respond in the user's language. Explain current image quality, dominant aberration, "
                    "worst fields or wavelengths, likely causes, and next optimization recommendations. "
                    "If an analysis item failed or is missing, state that explicitly."
                )
            },
            use_llm=True,
        )
        ai_result = agent.execute(task)
        if ai_result.success:
            data["ai_interpretation"] = ai_result.data
        else:
            data["ai_interpretation_error"] = {
                "message": "AI optical interpretation did not complete.",
                "errors": ai_result.errors,
                "draft": data.get("interpretation", {}),
            }
    except Exception as exc:
        data["ai_interpretation_error"] = {
            "message": f"AI optical interpretation failed: {exc}",
            "draft": data.get("interpretation", {}),
        }


def _compact_analysis_for_ai(data: dict) -> dict:
    """Keep only real summary values and small samples for LLM interpretation."""
    results = data.get("results", {}) or {}
    compact: dict[str, Any] = {
        "params": data.get("params", {}),
        "analysis_errors": data.get("analysis_errors", {}),
    }
    mtf = results.get("mtf") or {}
    if mtf:
        values = mtf.get("mtf_values") or {}
        compact["mtf"] = {
            "frequencies": mtf.get("frequencies", [])[:20],
            "series_terminal": {
                key: (series[-1] if isinstance(series, list) and series else None)
                for key, series in values.items()
            },
            "series_min": {
                key: min(series) if isinstance(series, list) and series else None
                for key, series in values.items()
            },
        }
    spot = results.get("spot") or {}
    if spot:
        compact["spot"] = {
            "rms_radius": spot.get("rms_radius", {}),
            "geo_radius": spot.get("geo_radius", {}),
            "field_positions": spot.get("field_positions", []),
            "coordinate_source": (spot.get("data") or {}).get("coordinate_source"),
            "ray_count": (spot.get("data") or {}).get("ray_count"),
            "wavelengths": (spot.get("data") or {}).get("wavelengths", []),
        }
    for key in (
        "seidel",
        "field_curvature",
        "distortion",
        "wavefront",
        "longitudinal_aberration",
        "lateral_color",
        "zernike",
        "full_field_aberration",
        "polarization_pupil_map",
        "relative_illumination",
        "cra",
        "ray_fan",
        "optical_path_fan",
        "system_layout",
    ):
        value = results.get(key)
        if not value:
            continue
        payload = value.get("data", {}) if isinstance(value, dict) else {}
        compact[key] = {
            "parsed": payload.get("parsed", {}),
            "properties": payload.get("properties", {}),
            "surface_count": payload.get("surface_count"),
            "optical_surface_count": payload.get("optical_surface_count"),
            "glass_count": payload.get("glass_count"),
            "series_count": len(payload.get("series", []) or []),
            "grid_count": len(payload.get("grids", []) or []),
            "scatter_count": len(payload.get("scatter", []) or []),
            "text_excerpt": (payload.get("text") or "")[:600],
        }
    return compact
