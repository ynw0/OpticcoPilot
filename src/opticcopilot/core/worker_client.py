"""Worker connection manager for Docker-to-Worker MCP SSE integration."""

from __future__ import annotations

import logging
import time
from typing import Any

from opticcopilot.config.settings import WorkerSettings, get_settings
from opticcopilot.core.mcp_client import MCPConnectionError, MCPSSEClient
from opticcopilot.tools.tool_router import ToolRouter

logger = logging.getLogger(__name__)


class WorkerConnectionManager:
    """Manages connection to a remote Worker via MCP SSE.

    Provides exponential-backoff retry on startup, health checks,
    and a configured ToolRouter.  Connection failures are non-fatal:
    the Docker service continues in degraded mode.
    """

    def __init__(self, settings: WorkerSettings | None = None) -> None:
        """Initialize with optional settings.

        Args:
            settings: WorkerSettings instance. Uses get_settings().worker if None.
        """
        self._settings = settings if settings is not None else get_settings().worker
        self._client: MCPSSEClient | None = None
        self._tool_router: ToolRouter | None = None

    @property
    def is_connected(self) -> bool:
        """Check if the MCP client is connected."""
        if self._client is None:
            return False
        return self._client._connected

    def connect(self) -> bool:
        """Attempt to connect to the Worker SSE endpoint with exponential backoff.

        Retries up to ``retry_count`` times with exponential backoff
        (1s, 2s, 4s, ... capped at 30s).

        Returns:
            True if connected, False otherwise (degraded mode).
        """
        if self._client is not None and self._client._connected:
            return True

        if not self._settings.enabled:
            logger.info("Worker is disabled in settings; skipping connection.")
            return False

        base_url = f"http://{self._settings.host}:{self._settings.port}"
        self._client = MCPSSEClient(base_url=base_url, timeout=self._settings.timeout)

        for attempt in range(self._settings.retry_count):
            try:
                self._client.connect()
                logger.info("Connected to Worker at %s", base_url)
                return True
            except MCPConnectionError as exc:
                logger.warning(
                    "Worker connection attempt %d/%d failed: %s",
                    attempt + 1,
                    self._settings.retry_count,
                    exc,
                )
                if attempt < self._settings.retry_count - 1:
                    backoff = min(2 ** attempt, 30)
                    logger.info("Retrying in %d seconds...", backoff)
                    time.sleep(backoff)

        logger.warning(
            "Failed to connect to Worker after %d attempts. "
            "Docker service will continue in degraded mode.",
            self._settings.retry_count,
        )
        return False

    def get_tool_router(self) -> ToolRouter:
        """Return a ToolRouter configured with the MCP client.

        Returns:
            ToolRouter instance. If connected, remote tools are routed to the Worker.
        """
        self._tool_router = ToolRouter(mcp_client=self._client)
        return self._tool_router

    def health_check(self) -> dict:
        """Return health status of the Worker connection.

        Returns:
            Dict with status, worker_host, worker_port, and connected fields.
        """
        connected = self.is_connected
        return {
            "status": "ok" if connected else "error",
            "worker_host": self._settings.host,
            "worker_port": self._settings.port,
            "connected": connected,
        }

    def close(self) -> None:
        """Close the MCP client connection and release resources."""
        if self._client is not None:
            self._client.close()
            self._client = None
        self._tool_router = None

    def __enter__(self) -> WorkerConnectionManager:
        self.connect()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: Any,
    ) -> None:
        self.close()
