"""Tool router that dispatches tool calls to the in-process registry."""

from __future__ import annotations

import logging
from typing import Any

from opticcopilot.tools.registry import ToolNotFoundError, ToolRegistry
from opticcopilot.tools.schemas import StructuredError, ToolError, ToolResult

logger = logging.getLogger(__name__)

class ToolRouter:
    """Routes tool calls to local Python functions.

    The project runs on Windows and calls ZOS-API directly from the same
    PowerShell/Python process, so every registered tool is local.
    """

    ZEMAX_TOOLS: set[str] = {
        "create_lens_system",
        "open_lens_file",
        "save_lens_file",
        "analyze_lens",
        "optimize_lens",
        "build_merit_function",
        "scan_parameter",
        "scan_radius",
        "scan_thickness",
        "scan_glass",
        "scan_stop",
        "scan_asphere",
        "zosapi_inventory",
        "zosapi_type",
        "zosapi_get",
        "zosapi_set",
        "zosapi_call",
    }

    LOCAL_TOOLS: set[str] = {
        *ZEMAX_TOOLS,
        "search_optical_knowledge",
        "generate_report",
        "recommend_lens_form",
        "save_snapshot",
        "list_snapshots",
        "restore_snapshot",
        "compare_versions",
    }

    def __init__(
        self,
        registry: ToolRegistry | None = None,
    ) -> None:
        """Initialize router with optional registry.

        Args:
            registry: Local tool registry. Created automatically if None.
        """
        self._registry = registry if registry is not None else ToolRegistry()

    def list_tools(self) -> list[dict[str, str]]:
        """Return all known tools with their routing location.

        Returns:
            List of dicts with ``name`` and ``location`` keys.
        """
        tools: list[dict[str, str]] = []
        for name in sorted(self.LOCAL_TOOLS):
            tools.append({"name": name, "location": "local"})
        return tools

    def list_local_tools(self) -> list[str]:
        """Return all local tool names.

        Returns:
            Sorted list of local tool names.
        """
        return sorted(self.LOCAL_TOOLS)

    def execute(self, tool_name: str, **kwargs: Any) -> ToolResult:
        """Route a tool call to the appropriate destination.

        All tools go to the local registry. Unknown tools return a
        capability_not_supported error.

        Args:
            tool_name: Name of the tool to call.
            **kwargs: Arguments to pass to the tool.

        Returns:
            ToolResult from the tool execution.
        """
        if tool_name not in self.LOCAL_TOOLS:
            logger.warning("Unknown tool '%s' requested", tool_name)
            return ToolResult.fail(
                StructuredError(
                    code="capability_not_supported",
                    message=f"Tool '{tool_name}' is not supported",
                )
            )

        logger.info("routing tool %s to local", tool_name)
        return self._call_local(tool_name, **kwargs)

    def call(self, tool_name: str, **kwargs: Any) -> ToolResult:
        """Route a tool call to the appropriate destination.

        All tools go to the local registry.

        Args:
            tool_name: Name of the tool to call.
            **kwargs: Arguments to pass to the tool.

        Returns:
            ToolResult from the tool execution.

        Raises:
            ToolNotFoundError: If the tool is not known to the router.
        """
        if tool_name not in self.LOCAL_TOOLS:
            raise ToolNotFoundError(f"Tool '{tool_name}' not found in router")

        return self._call_local(tool_name, **kwargs)

    def _call_local(self, tool_name: str, **kwargs: Any) -> ToolResult:
        """Delegate call to the local registry.

        Args:
            tool_name: Name of the tool.
            **kwargs: Tool arguments.

        Returns:
            ToolResult from the registry, wrapped if necessary.
        """
        try:
            result = self._registry.call(tool_name, **kwargs)
        except ToolNotFoundError:
            raise
        except (TypeError, ValueError, RuntimeError, OSError) as exc:
            logger.error(
                "Local tool execution failed for '%s': %s (%s)",
                tool_name,
                exc,
                type(exc).__name__,
            )
            return ToolResult.fail(
                ToolError(
                    tool_name=tool_name,
                    message=f"Local tool execution failed: {exc}",
                    details={"error_type": type(exc).__name__},
                )
            )

        if isinstance(result, ToolResult):
            return result
        if isinstance(result, dict):
            return ToolResult.ok(data=result)
        return ToolResult.ok(data={"output": result})
