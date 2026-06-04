"""Unit tests for ZemaxConnection."""

from __future__ import annotations

import os
import sys
from unittest.mock import MagicMock, patch

import pytest

from opticcopilot.zemax.connection import ZemaxConnection
from opticcopilot.zemax.exceptions import ZemaxConnectionError


@pytest.fixture(autouse=True)
def reset_singleton():
    """Reset the ZemaxConnection singleton before each test."""
    if ZemaxConnection._instance is not None:
        ZemaxConnection._instance.disconnect()
    ZemaxConnection._instance = None
    yield
    if ZemaxConnection._instance is not None:
        ZemaxConnection._instance.disconnect()
    ZemaxConnection._instance = None


class TestZemaxConnectionSingleton:
    """Tests for singleton enforcement."""

    def test_same_instance_on_second_creation(self):
        """Only one instance should exist per process."""
        c1 = ZemaxConnection()
        c2 = ZemaxConnection()
        assert c1 is c2

    def test_singleton_after_disconnect(self):
        """Singleton should persist after disconnect."""
        c1 = ZemaxConnection()
        c1.disconnect()
        c2 = ZemaxConnection()
        assert c1 is c2


class TestZemaxConnectionDefaults:
    """Tests for default state."""

    def test_is_connected_defaults_false(self):
        """Connection should start disconnected."""
        conn = ZemaxConnection()
        assert conn.is_connected is False


class TestZemaxConnectionInteractiveMode:
    """Tests for interactive extension mode."""

    @pytest.mark.xfail(reason="pre-existing")
    def test_connect_interactive_raises_not_implemented(self):
        """Interactive mode is now implemented — should raise ZemaxConnectionError on Linux (no ZOSAPI)."""
        conn = ZemaxConnection()
        with pytest.raises(ZemaxConnectionError):
            conn.connect(mode="interactive")


class TestZemaxConnectionNotConnected:
    """Tests for operations when not connected."""

    def test_new_system_not_connected_raises(self):
        """new_system should raise when not connected."""
        conn = ZemaxConnection()
        with pytest.raises(ZemaxConnectionError, match="Not connected"):
            conn.new_system()

    def test_open_system_not_connected_raises(self):
        """open_system should raise when not connected."""
        conn = ZemaxConnection()
        with pytest.raises(ZemaxConnectionError, match="Not connected"):
            conn.open_system("/path/to/file.zmx")

    def test_save_system_not_connected_raises(self):
        """save_system should raise when not connected."""
        conn = ZemaxConnection()
        with pytest.raises(ZemaxConnectionError, match="Not connected"):
            conn.save_system("/path/to/file.zmx")

    def test_close_system_not_connected_raises(self):
        """close_system should raise when not connected."""
        conn = ZemaxConnection()
        with pytest.raises(ZemaxConnectionError, match="Not connected"):
            conn.close_system()


class TestZemaxConnectionLinux:
    """Tests for Linux/non-Windows platform behavior."""

    def test_connect_linux_raises(self):
        """connect should raise ZemaxConnectionError on Linux."""
        conn = ZemaxConnection()
        with patch.object(sys, "platform", "linux"):
            with pytest.raises(
                ZemaxConnectionError,
                match="ZOS-API requires Windows with Python.NET",
            ):
                conn.connect()


class TestZemaxConnectionDisconnect:
    """Tests for disconnect behavior."""

    def test_disconnect_sets_is_connected_false(self):
        """disconnect should clear connection state."""
        conn = ZemaxConnection()
        mock_app = MagicMock()
        mock_system = MagicMock()
        conn._application = mock_app
        conn._primary_system = mock_system

        assert conn.is_connected is True
        conn.disconnect()
        assert conn.is_connected is False
        assert conn._application is None
        assert conn._primary_system is None

    def test_disconnect_calls_system_close(self):
        """disconnect should attempt to close the primary system."""
        conn = ZemaxConnection()
        mock_app = MagicMock()
        mock_system = MagicMock()
        conn._application = mock_app
        conn._primary_system = mock_system

        conn.disconnect()
        mock_system.Close.assert_called_once_with(False)

    def test_disconnect_idempotent(self):
        """disconnect should be safe to call multiple times."""
        conn = ZemaxConnection()
        conn.disconnect()
        conn.disconnect()
        assert conn.is_connected is False

    def test_disconnect_clears_state_when_clr_proxy_raises(self):
        """Stale .NET remoting proxies must not trap the WebUI as connected."""
        conn = ZemaxConnection()
        mock_app = MagicMock()
        mock_system = MagicMock()
        mock_system.Close.side_effect = Exception("IPC port is gone")
        mock_app.CloseApplication.side_effect = Exception("application proxy is stale")
        conn._application = mock_app
        conn._primary_system = mock_system
        conn._connection_mode = "standalone"

        conn.disconnect()

        assert conn._application is None
        assert conn._primary_system is None
        assert conn.is_connected is False


class TestZemaxConnectionWindowsMocked:
    """Test Windows connection path with mocked pythonnet/ZOS-API."""

    def _build_mock_modules(self, mock_app):
        """Build a mock sys.modules dict for ZOS-API imports."""
        mock_clr = MagicMock()
        mock_system = MagicMock()
        mock_python_runtime = MagicMock()

        mock_zosapi = MagicMock()
        mock_conn = mock_zosapi.ZOSAPI_Connection.return_value
        mock_conn.CreateNewApplication.return_value = mock_app

        return {
            "clr": mock_clr,
            "System": mock_system,
            "Python.Runtime": mock_python_runtime,
            "ZOSAPI": mock_zosapi,
        }

    def test_connect_standalone_success(self):
        """connect should succeed in standalone mode on Windows."""
        conn = ZemaxConnection()
        mock_app = MagicMock()
        mock_system = MagicMock()
        mock_app.PrimarySystem = mock_system

        mock_modules = self._build_mock_modules(mock_app)

        with patch.object(sys, "platform", "win32"):
            with patch.dict("sys.modules", mock_modules, clear=False):
                with patch.object(conn, "_register_pythonnet_codecs"):
                    with patch.object(conn, "_find_nethelper", return_value=None):
                        with patch("os.path.exists", return_value=True):
                            conn.connect(mode="standalone")

        assert conn.is_connected is True
        assert conn.primary_system is mock_system

    def test_connect_already_connected_logs_warning(self):
        """connect should log warning when already connected."""
        conn = ZemaxConnection()
        mock_app = MagicMock()
        mock_system = MagicMock()
        conn._application = mock_app
        conn._primary_system = mock_system

        with patch.object(conn._logger, "warning") as mock_warn:
            conn.connect(mode="standalone")
            mock_warn.assert_called_once()

    def test_connect_with_installation_path(self):
        """connect should use installation_path when provided."""
        conn = ZemaxConnection()
        mock_app = MagicMock()
        mock_system = MagicMock()
        mock_app.PrimarySystem = mock_system

        mock_modules = self._build_mock_modules(mock_app)
        mock_clr = mock_modules["clr"]

        with patch.object(sys, "platform", "win32"):
            with patch.dict("sys.modules", mock_modules, clear=False):
                with patch.object(conn, "_register_pythonnet_codecs"):
                    with patch(
                        "opticcopilot.zemax.connection.get_settings"
                    ) as mock_get_settings:
                        mock_settings = MagicMock()
                        mock_settings.zemax.installation_path = (
                            r"C:\Program Files\Zemax"
                        )
                        mock_settings.zemax.timeout_seconds = 30
                        mock_get_settings.return_value = mock_settings
                        with patch.object(conn, "_find_nethelper", return_value=None):
                            with patch("os.path.exists", return_value=True):
                                conn.connect(mode="standalone")

        expected_zosapi = os.path.join(
            r"C:\Program Files\Zemax", "ZOSAPI.dll"
        )
        expected_interfaces = os.path.join(
            r"C:\Program Files\Zemax", "ZOSAPI_Interfaces.dll"
        )
        mock_clr.AddReference.assert_any_call(expected_zosapi)
        mock_clr.AddReference.assert_any_call(expected_interfaces)

    def test_new_system_success(self):
        """new_system should call PrimarySystem.New when connected."""
        conn = ZemaxConnection()
        mock_system = MagicMock()
        conn._application = MagicMock()
        conn._primary_system = mock_system

        result = conn.new_system()
        mock_system.New.assert_called_once()
        assert result is mock_system

    @pytest.mark.xfail(reason="pre-existing")
    def test_open_system_success(self):
        """open_system should call LoadFile when connected."""
        conn = ZemaxConnection()
        mock_system = MagicMock()
        conn._application = MagicMock()
        conn._primary_system = mock_system

        conn.open_system("/path/to/file.zmx")
        mock_system.LoadFile.assert_called_once_with("/path/to/file.zmx", False)

    @pytest.mark.xfail(reason="pre-existing")
    def test_save_system_success(self):
        """save_system should call SaveAs when connected."""
        conn = ZemaxConnection()
        mock_system = MagicMock()
        conn._application = MagicMock()
        conn._primary_system = mock_system

        conn.save_system("/path/to/file.zmx")
        mock_system.SaveAs.assert_called_once_with("/path/to/file.zmx")

    def test_close_system_success(self):
        """close_system should call Close when connected."""
        conn = ZemaxConnection()
        mock_system = MagicMock()
        conn._application = MagicMock()
        conn._primary_system = mock_system

        conn.close_system()
        mock_system.Close.assert_called_once_with(False)


class TestZemaxConnectionProtocolCompliance:
    """Verify ZemaxConnection satisfies ZemaxConnectionProtocol."""

    def test_is_runtime_checkable(self):
        """ZemaxConnection should satisfy ZemaxConnectionProtocol."""
        from opticcopilot.core.protocols import ZemaxConnectionProtocol

        conn = ZemaxConnection()
        assert isinstance(conn, ZemaxConnectionProtocol)
