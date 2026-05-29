"""Unit tests for WorkerConnectionManager."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from opticcopilot.config.settings import WorkerSettings
from opticcopilot.core.mcp_client import MCPConnectionError
from opticcopilot.core.worker_client import WorkerConnectionManager
from opticcopilot.tools.tool_router import ToolRouter


class TestWorkerConnectionManager:
    def test_init_with_default_settings(self):
        """Test that default settings are loaded when none provided."""
        with patch(
            "opticcopilot.core.worker_client.get_settings"
        ) as mock_get_settings:
            mock_settings = MagicMock()
            mock_settings.worker = WorkerSettings(
                host="localhost", port=8001, timeout=120, retry_count=3, enabled=True
            )
            mock_get_settings.return_value = mock_settings

            manager = WorkerConnectionManager()
            assert manager._settings.host == "localhost"
            assert manager._settings.port == 8001
            assert manager._settings.retry_count == 3

    def test_init_with_custom_settings(self):
        """Test that custom settings are used when provided."""
        custom = WorkerSettings(
            host="worker.example.com", port=9000, timeout=60, retry_count=5, enabled=True
        )
        manager = WorkerConnectionManager(settings=custom)
        assert manager._settings.host == "worker.example.com"
        assert manager._settings.port == 9000
        assert manager._settings.retry_count == 5

    def test_is_connected_when_no_client(self):
        """Test is_connected returns False when no client exists."""
        manager = WorkerConnectionManager(
            settings=WorkerSettings(host="localhost", port=8001)
        )
        assert manager.is_connected is False

    def test_is_connected_when_client_connected(self):
        """Test is_connected returns True when client is connected."""
        manager = WorkerConnectionManager(
            settings=WorkerSettings(host="localhost", port=8001)
        )
        mock_client = MagicMock()
        mock_client._connected = True
        manager._client = mock_client
        assert manager.is_connected is True

    def test_is_connected_when_client_disconnected(self):
        """Test is_connected returns False when client is not connected."""
        manager = WorkerConnectionManager(
            settings=WorkerSettings(host="localhost", port=8001)
        )
        mock_client = MagicMock()
        mock_client._connected = False
        manager._client = mock_client
        assert manager.is_connected is False

    def test_connect_success_on_first_attempt(self):
        """Test connect succeeds on the first attempt."""
        manager = WorkerConnectionManager(
            settings=WorkerSettings(
                host="localhost", port=8001, retry_count=3, enabled=True
            )
        )

        def _set_connected():
            mock_client._connected = True

        with patch.object(
            manager, "_client", None
        ), patch(
            "opticcopilot.core.worker_client.MCPSSEClient"
        ) as mock_client_cls:
            mock_client = MagicMock()
            mock_client._connected = False
            mock_client.connect.side_effect = _set_connected
            mock_client_cls.return_value = mock_client

            result = manager.connect()
            assert result is True
            assert manager.is_connected is True
            mock_client.connect.assert_called_once()

    def test_connect_disabled_worker(self):
        """Test connect returns False when worker is disabled."""
        manager = WorkerConnectionManager(
            settings=WorkerSettings(
                host="localhost", port=8001, enabled=False
            )
        )
        result = manager.connect()
        assert result is False

    def test_connect_retries_then_succeeds(self):
        """Test connect retries on failure and eventually succeeds."""
        manager = WorkerConnectionManager(
            settings=WorkerSettings(
                host="localhost", port=8001, retry_count=3, enabled=True
            )
        )

        with patch(
            "opticcopilot.core.worker_client.MCPSSEClient"
        ) as mock_client_cls:
            mock_client = MagicMock()
            mock_client._connected = False
            mock_client.connect.side_effect = [
                MCPConnectionError("refused"),
                MCPConnectionError("refused"),
                None,
            ]
            mock_client_cls.return_value = mock_client

            with patch("opticcopilot.core.worker_client.time.sleep") as mock_sleep:
                result = manager.connect()
                assert result is True
                assert mock_client.connect.call_count == 3
                mock_sleep.assert_any_call(1)
                mock_sleep.assert_any_call(2)

    def test_connect_retries_exhausted_returns_false(self):
        """Test connect returns False after all retries are exhausted."""
        manager = WorkerConnectionManager(
            settings=WorkerSettings(
                host="localhost", port=8001, retry_count=2, enabled=True
            )
        )

        with patch(
            "opticcopilot.core.worker_client.MCPSSEClient"
        ) as mock_client_cls:
            mock_client = MagicMock()
            mock_client._connected = False
            mock_client.connect.side_effect = MCPConnectionError("refused")
            mock_client_cls.return_value = mock_client

            with patch("opticcopilot.core.worker_client.time.sleep") as mock_sleep:
                result = manager.connect()
                assert result is False
                assert mock_client.connect.call_count == 2
                mock_sleep.assert_called_once_with(1)

    def test_connect_backoff_capped_at_30s(self):
        """Test that exponential backoff is capped at 30 seconds."""
        manager = WorkerConnectionManager(
            settings=WorkerSettings(
                host="localhost", port=8001, retry_count=6, enabled=True
            )
        )

        with patch(
            "opticcopilot.core.worker_client.MCPSSEClient"
        ) as mock_client_cls:
            mock_client = MagicMock()
            mock_client._connected = False
            mock_client.connect.side_effect = MCPConnectionError("refused")
            mock_client_cls.return_value = mock_client

            with patch("opticcopilot.core.worker_client.time.sleep") as mock_sleep:
                manager.connect()
                sleeps = [call[0][0] for call in mock_sleep.call_args_list]
                assert sleeps == [1, 2, 4, 8, 16]
                assert all(s <= 30 for s in sleeps)

    def test_connect_already_connected(self):
        """Test connect returns True immediately if already connected."""
        manager = WorkerConnectionManager(
            settings=WorkerSettings(
                host="localhost", port=8001, retry_count=3, enabled=True
            )
        )
        mock_client = MagicMock()
        mock_client._connected = True
        manager._client = mock_client

        result = manager.connect()
        assert result is True
        mock_client.connect.assert_not_called()

    def test_get_tool_router_returns_toolrouter(self):
        """Test get_tool_router returns a ToolRouter instance."""
        manager = WorkerConnectionManager(
            settings=WorkerSettings(host="localhost", port=8001)
        )
        mock_client = MagicMock()
        manager._client = mock_client

        router = manager.get_tool_router()
        assert isinstance(router, ToolRouter)
        assert router._mcp_client is mock_client

    def test_get_tool_router_with_no_client(self):
        """Test get_tool_router works even when client is None."""
        manager = WorkerConnectionManager(
            settings=WorkerSettings(host="localhost", port=8001)
        )
        router = manager.get_tool_router()
        assert isinstance(router, ToolRouter)
        assert router._mcp_client is None

    def test_health_check_when_connected(self):
        """Test health_check returns ok when connected."""
        manager = WorkerConnectionManager(
            settings=WorkerSettings(
                host="worker.example.com", port=9000
            )
        )
        mock_client = MagicMock()
        mock_client._connected = True
        manager._client = mock_client

        health = manager.health_check()
        assert health["status"] == "ok"
        assert health["worker_host"] == "worker.example.com"
        assert health["worker_port"] == 9000
        assert health["connected"] is True

    def test_health_check_when_disconnected(self):
        """Test health_check returns error when disconnected."""
        manager = WorkerConnectionManager(
            settings=WorkerSettings(
                host="worker.example.com", port=9000
            )
        )
        health = manager.health_check()
        assert health["status"] == "error"
        assert health["worker_host"] == "worker.example.com"
        assert health["worker_port"] == 9000
        assert health["connected"] is False

    def test_close_releases_client(self):
        """Test close releases the MCP client."""
        manager = WorkerConnectionManager(
            settings=WorkerSettings(host="localhost", port=8001)
        )
        mock_client = MagicMock()
        manager._client = mock_client
        manager._tool_router = MagicMock()

        manager.close()
        mock_client.close.assert_called_once()
        assert manager._client is None
        assert manager._tool_router is None

    def test_close_idempotent(self):
        """Test close is safe to call when no client exists."""
        manager = WorkerConnectionManager(
            settings=WorkerSettings(host="localhost", port=8001)
        )
        manager.close()
        assert manager._client is None

    def test_context_manager_success(self):
        """Test context manager connects on enter and closes on exit."""
        manager = WorkerConnectionManager(
            settings=WorkerSettings(
                host="localhost", port=8001, retry_count=1, enabled=True
            )
        )

        with patch(
            "opticcopilot.core.worker_client.MCPSSEClient"
        ) as mock_client_cls:
            mock_client = MagicMock()
            mock_client._connected = False
            mock_client_cls.return_value = mock_client

            with manager as m:
                assert m is manager
                mock_client.connect.assert_called_once()

            mock_client.close.assert_called_once()
            assert manager._client is None

    def test_context_manager_connect_failure(self):
        """Test context manager handles connection failure gracefully."""
        manager = WorkerConnectionManager(
            settings=WorkerSettings(
                host="localhost", port=8001, retry_count=1, enabled=True
            )
        )

        with patch(
            "opticcopilot.core.worker_client.MCPSSEClient"
        ) as mock_client_cls:
            mock_client = MagicMock()
            mock_client._connected = False
            mock_client.connect.side_effect = MCPConnectionError("refused")
            mock_client_cls.return_value = mock_client

            with manager as m:
                assert m is manager
                assert manager.is_connected is False

            mock_client.close.assert_called_once()

    def test_connect_creates_client_with_correct_url(self):
        """Test that connect creates MCPSSEClient with correct base_url."""
        manager = WorkerConnectionManager(
            settings=WorkerSettings(
                host="192.168.1.100", port=8001, timeout=60, retry_count=1, enabled=True
            )
        )

        with patch(
            "opticcopilot.core.worker_client.MCPSSEClient"
        ) as mock_client_cls:
            mock_client = MagicMock()
            mock_client._connected = False
            mock_client_cls.return_value = mock_client

            manager.connect()
            mock_client_cls.assert_called_once_with(
                base_url="http://192.168.1.100:8001", timeout=60
            )
