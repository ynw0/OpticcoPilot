"""Tool router that dispatches calls to local registry or remote Worker via MCP."""

from __future__ import annotations

import json
import logging
from typing import Any

from opticcopilot.tools.registry import ToolNotFoundError, ToolRegistry
from opticcopilot.tools.schemas import StructuredError, ToolError, ToolResult

logger = logging.getLogger(__name__)

# Lazy import for MCPSSEClient to avoid hard dependency on Task 1.
try:
    from opticcopilot.core.mcp_client import MCPSSEClient
except ImportError:
    MCPSSEClient = None  # type: ignore


class ToolRouter:
    """Routes tool calls between local ToolRegistry and remote Worker via MCP.

    Zemax-related tools are dispatched to a remote Worker when an MCP client
    is available. Knowledge and snapshot tools are always handled in-process.
    """

    REMOTE_TOOLS: set[str] = {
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
    }

    LOCAL_TOOLS: set[str] = {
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
        mcp_client: Any | None = None,
    ) -> None:
        """Initialize router with optional registry and MCP client.

        Args:
            registry: Local tool registry. Created automatically if None.
            mcp_client: MCP client for remote Worker calls.
        """
        self._registry = registry if registry is not None else ToolRegistry()
        self._mcp_client = mcp_client

    def list_tools(self) -> list[dict[str, str]]:
        """Return all known tools with their routing location.

        Returns:
            List of dicts with ``name`` and ``location`` keys.
        """
        tools: list[dict[str, str]] = []
        for name in sorted(self.REMOTE_TOOLS):
            tools.append({"name": name, "location": "remote"})
        for name in sorted(self.LOCAL_TOOLS):
            tools.append({"name": name, "location": "local"})
        return tools

    def is_remote(self, tool_name: str) -> bool:
        """Check if a tool should be routed to the remote Worker.

        Args:
            tool_name: Name of the tool to check.

        Returns:
            True if the tool is remote, False otherwise.
        """
        return tool_name in self.REMOTE_TOOLS

    def is_available(self) -> bool:
        """Check if the MCP client is connected and ready.

        Returns:
            True if MCP client is available, False otherwise.
        """
        if self._mcp_client is None:
            return False
        if hasattr(self._mcp_client, "is_connected"):
            return bool(self._mcp_client.is_connected)
        return True

    def list_remote_tools(self) -> list[str]:
        """Return all remote tool names.

        Returns:
            Sorted list of remote tool names.
        """
        return sorted(self.REMOTE_TOOLS)

    def list_local_tools(self) -> list[str]:
        """Return all local tool names.

        Returns:
            Sorted list of local tool names.
        """
        return sorted(self.LOCAL_TOOLS)

    def execute(self, tool_name: str, **kwargs: Any) -> ToolResult:
        """Route a tool call to the appropriate destination.

        Local tools always go to the local registry. Remote tools are sent
        to the MCP client when available; otherwise a structured error is
        returned. Unknown tools return a capability_not_supported error.

        Args:
            tool_name: Name of the tool to call.
            **kwargs: Arguments to pass to the tool.

        Returns:
            ToolResult from the tool execution.
        """
        if tool_name not in self.REMOTE_TOOLS and tool_name not in self.LOCAL_TOOLS:
            logger.warning("Unknown tool '%s' requested", tool_name)
            return ToolResult.fail(
                StructuredError(
                    code="capability_not_supported",
                    message=f"Tool '{tool_name}' is not supported",
                )
            )

        if self.is_remote(tool_name):
            logger.info("routing tool %s to remote", tool_name)
            if self.is_available():
                try:
                    return self._call_remote(tool_name, **kwargs)
                except (ConnectionError, TimeoutError, RuntimeError, ValueError) as exc:
                    logger.error(
                        "Remote call failed for '%s': %s (%s)",
                        tool_name,
                        exc,
                        type(exc).__name__,
                    )
                    return ToolResult.fail(
                        StructuredError(
                            code="worker_unavailable",
                            message=f"Worker failed to execute '{tool_name}': {exc}",
                            details={"error_type": type(exc).__name__},
                        )
                    )
            logger.warning("Worker unavailable for remote tool '%s'", tool_name)
            return ToolResult.fail(
                StructuredError(
                    code="worker_unavailable",
                    message=f"Worker is not available for tool '{tool_name}'",
                )
            )

        logger.info("routing tool %s to local", tool_name)
        return self._call_local(tool_name, **kwargs)

    def call(self, tool_name: str, **kwargs: Any) -> ToolResult:
        """Route a tool call to the appropriate destination.

        Local tools always go to the local registry. Remote tools are sent
        to the MCP client when available, with fallback to local registry.

        Args:
            tool_name: Name of the tool to call.
            **kwargs: Arguments to pass to the tool.

        Returns:
            ToolResult from the tool execution.

        Raises:
            ToolNotFoundError: If the tool is not known to the router.
        """
        if tool_name not in self.REMOTE_TOOLS and tool_name not in self.LOCAL_TOOLS:
            raise ToolNotFoundError(f"Tool '{tool_name}' not found in router")

        if self.is_remote(tool_name):
            if self.is_available():
                try:
                    return self._call_remote(tool_name, **kwargs)
                except (ConnectionError, TimeoutError, RuntimeError, ValueError) as exc:
                    logger.warning(
                        "MCP call failed for '%s': %s (%s). Falling back to local registry.",
                        tool_name,
                        exc,
                        type(exc).__name__,
                    )
                    return self._call_local(tool_name, **kwargs)
            return self._call_local(tool_name, **kwargs)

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

    def _call_remote(self, tool_name: str, **kwargs: Any) -> ToolResult:
        """Execute a remote tool via the MCP client.

        Args:
            tool_name: Name of the tool.
            **kwargs: Tool arguments.

        Returns:
            ToolResult deserialized from the MCP response.
        """
        payload = json.loads(json.dumps(kwargs, default=str))
        response = self._mcp_client.call_tool(tool_name, payload)

        if isinstance(response, ToolResult):
            return response
        if isinstance(response, dict):
            return ToolResult(**response)
        return ToolResult.ok(data={"output": response})
