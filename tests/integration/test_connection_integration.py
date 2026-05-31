"""Integration tests for ZemaxConnection against real ZOS-API."""

from __future__ import annotations

import os
import tempfile

import pytest

from opticcopilot.zemax.connection import ZemaxConnection
from opticcopilot.zemax.exceptions import ZemaxConnectionError

pytestmark = [pytest.mark.integration, pytest.mark.windows_only]


class TestZemaxConnectionLifecycle:
    """Tests for connect/disconnect lifecycle with real Zemax."""

    def test_connect_standalone(self, zemax_connection):
        """Should connect to Zemax in standalone mode."""
        assert zemax_connection.is_connected is True
        assert zemax_connection.connection_mode == "standalone"

    def test_connect_interactive_extension(self, zemax_connection_interactive):
        """Should connect to a GUI instance in Interactive Extension mode."""
        assert zemax_connection_interactive.is_connected is True
        assert zemax_connection_interactive.connection_mode == "interactive"

    def test_disconnect_clears_state(self, zemax_connection):
        """disconnect should clear connection state."""
        zemax_connection.disconnect()
        assert zemax_connection.is_connected is False

    def test_is_connected_property(self, zemax_connection):
        """is_connected should reflect actual connection state."""
        assert zemax_connection.is_connected is True
        zemax_connection.disconnect()
        assert zemax_connection.is_connected is False


class TestZemaxConnectionSystemOperations:
    """Tests for system CRUD operations with real Zemax."""

    def test_new_system_returns_system(self, zemax_connection):
        """new_system should create and return a new optical system."""
        system = zemax_connection.new_system()
        assert system is not None

    def test_save_system_creates_file(self, zemax_connection):
        """save_system should write a .zmx file to disk."""
        zemax_connection.new_system()
        with tempfile.NamedTemporaryFile(suffix=".zmx", delete=False) as f:
            path = f.name
        try:
            zemax_connection.save_system(path)
            assert os.path.exists(path)
            assert os.path.getsize(path) > 0
        finally:
            if os.path.exists(path):
                os.remove(path)

    def test_open_system_loads_file(self, zemax_connection):
        """open_system should load an existing .zmx file."""
        zemax_connection.new_system()
        with tempfile.NamedTemporaryFile(suffix=".zmx", delete=False) as f:
            path = f.name
        try:
            zemax_connection.save_system(path)
            zemax_connection.close_system()
            system = zemax_connection.open_system(path)
            assert system is not None
        finally:
            if os.path.exists(path):
                os.remove(path)

    def test_close_system_closes_without_error(self, zemax_connection):
        """close_system should close the current system without raising."""
        zemax_connection.new_system()
        zemax_connection.close_system()

    def test_new_system_after_close(self, zemax_connection):
        """Should be able to create a new system after closing."""
        zemax_connection.new_system()
        zemax_connection.close_system()
        system = zemax_connection.new_system()
        assert system is not None


class TestZemaxConnectionNotConnected:
    """Tests for operations when disconnected."""

    def test_new_system_not_connected_raises(self, zemax_connection):
        """new_system should raise when not connected."""
        zemax_connection.disconnect()
        with pytest.raises(ZemaxConnectionError, match="Not connected"):
            zemax_connection.new_system()

    def test_open_system_not_connected_raises(self, zemax_connection):
        """open_system should raise when not connected."""
        zemax_connection.disconnect()
        with pytest.raises(ZemaxConnectionError, match="Not connected"):
            zemax_connection.open_system("/path/to/file.zmx")

    def test_save_system_not_connected_raises(self, zemax_connection):
        """save_system should raise when not connected."""
        zemax_connection.disconnect()
        with pytest.raises(ZemaxConnectionError, match="Not connected"):
            zemax_connection.save_system("/path/to/file.zmx")

    def test_close_system_not_connected_raises(self, zemax_connection):
        """close_system should raise when not connected."""
        zemax_connection.disconnect()
        with pytest.raises(ZemaxConnectionError, match="Not connected"):
            zemax_connection.close_system()
