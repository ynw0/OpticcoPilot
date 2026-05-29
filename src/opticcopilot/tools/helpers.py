"""Helper factory functions for tool infrastructure."""

from __future__ import annotations


def create_tool_router() -> "ToolRouter":
    """Create a fully-initialized ToolRouter with all tools registered.

    Returns:
        ToolRouter with a populated ToolRegistry.
    """
    from opticcopilot.tools.registry import ToolRegistry, register_all
    from opticcopilot.tools.tool_router import ToolRouter

    registry = ToolRegistry()
    register_all(registry)
    return ToolRouter(registry=registry)