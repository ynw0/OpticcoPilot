"""API route for lens optimization."""

from __future__ import annotations

import logging

from opticcopilot.tools.registry import ToolRegistry, register_all
from opticcopilot.tools.schemas import StructuredError
from opticcopilot.tools.tool_router import ToolRouter

logger = logging.getLogger(__name__)


def optimize(request: dict | None = None) -> dict:
    """Optimize endpoint - runs lens optimization via the optimize_lens tool.

    Accepts a request dict with system identifier and optimization strategy
    and returns the structured tool result.

    Args:
        request: Dict containing ``system_id`` and ``strategy``
            (mapped to merit function template name).

    Returns:
        Structured response: ``{"ok": True, "data": {...}}`` or
        ``{"ok": False, "error": {...}}``.
    """
    request = request or {}

    system_id = request.get("system_id")
    if not system_id:
        return {
            "ok": False,
            "error": StructuredError(
                code="validation_error",
                message="Missing required field: system_id",
            ).model_dump(),
        }

    strategy = request.get("strategy", "local")

    tool_params = {
        "system_id": system_id,
        "template_name": strategy,
        "cycles": request.get("cycles", "5"),
    }

    registry = ToolRegistry()
    register_all(registry)
    router = ToolRouter(registry=registry)

    try:
        result = router.execute("optimize_lens", **tool_params)
    except Exception as exc:
        logger.error("optimize_lens failed: %s", exc, exc_info=True)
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
