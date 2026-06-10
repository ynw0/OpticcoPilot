"""Error handling decorators for tool functions."""

from __future__ import annotations

import logging
from functools import wraps

from opticcopilot.tools.schemas import ToolError, ToolResult
from opticcopilot.zemax.exceptions import ZemaxAnalysisError, ZemaxSystemError

logger = logging.getLogger(__name__)


def _zemax_available() -> bool:
    """Check the real shared Zemax connection state."""
    try:
        from opticcopilot.zemax.helpers import get_zemax_connection

        conn = get_zemax_connection()
        return bool(conn.check_alive(clear_stale=True))
    except (ImportError, RuntimeError, OSError):
        return False


def handle_tool_errors(tool_name: str):
    """Decorator that wraps a tool function with error handling."""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            try:
                return func(*args, **kwargs)
            except (ImportError, AttributeError, RuntimeError, TypeError, ValueError, OSError, ZemaxSystemError, ZemaxAnalysisError) as e:
                logger.error("%s failed: %s (%s)", tool_name, str(e), type(e).__name__)
                return ToolResult.fail(ToolError(tool_name=tool_name, message=str(e)))
        return wrapper
    return decorator


def requires_zemax(tool_name: str):
    """Decorator that guards a tool function against Zemax unavailability.

    Combines the _zemax_available() guard with @handle_tool_errors.
    """
    def decorator(func):
        @handle_tool_errors(tool_name)
        @wraps(func)
        def wrapper(*args, **kwargs):
            if not _zemax_available():
                return ToolResult.fail(ToolError(
                    tool_name=tool_name,
                    message="Zemax not connected. Run on Windows with OpticStudio.",
                ))
            return func(*args, **kwargs)
        return wrapper
    return decorator
