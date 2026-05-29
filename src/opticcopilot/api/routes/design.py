"""API route for lens design."""

from __future__ import annotations

import logging

from opticcopilot.tools.registry import ToolRegistry, register_all
from opticcopilot.tools.schemas import StructuredError
from opticcopilot.tools.tool_router import ToolRouter

logger = logging.getLogger(__name__)


def design(request: dict | None = None) -> dict:
    """Design endpoint - creates a new lens system via the create_lens_system tool.

    Accepts a request dict with lens design parameters and returns the
    structured tool result.

    Args:
        request: Dict containing ``name``, ``efl`` (or ``focal_length``),
            ``f_number``, ``fov``, ``wavelengths``, ``fields``, ``aperture``.

    Returns:
        Structured response: ``{"ok": True, "data": {...}}`` or
        ``{"ok": False, "error": {...}}``.
    """
    request = request or {}

    name = request.get("name")
    if not name:
        return {
            "ok": False,
            "error": StructuredError(
                code="validation_error",
                message="Missing required field: name",
            ).model_dump(),
        }

    tool_params: dict[str, object] = {
        "name": name,
        "focal_length": request.get("efl", request.get("focal_length")),
        "f_number": request.get("f_number"),
        "fov": request.get("fov"),
        "wavelengths": request.get("wavelengths", []),
        "fields": request.get("fields", []),
        "aperture": request.get("aperture", {}),
    }
    tool_params = {k: v for k, v in tool_params.items() if v is not None}

    registry = ToolRegistry()
    register_all(registry)
    router = ToolRouter(registry=registry)

    try:
        result = router.execute("create_lens_system", **tool_params)
    except Exception as exc:
        logger.error("create_lens_system failed: %s", exc, exc_info=True)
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
