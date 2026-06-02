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
        analysis_types = ["mtf"]

    tool_params = {
        "system_id": system_id,
        "analysis_types": analysis_types,
    }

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
        return {"ok": True, "data": result.data}
    return {"ok": False, "error": result.error}
