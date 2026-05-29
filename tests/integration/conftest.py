"""Shared fixtures for integration tests against real Zemax OpticStudio."""

from __future__ import annotations

import sys

import pytest


@pytest.fixture(scope="session")
def zemax_connection():
    """Provide a real Zemax connection for integration tests."""
    if sys.platform != "win32":
        pytest.skip("ZOS-API requires Windows")

    from opticcopilot.zemax.compat import has_pythonnet
    from opticcopilot.zemax.connection import ZemaxConnection
    from opticcopilot.zemax.exceptions import ZemaxConnectionError

    if not has_pythonnet():
        pytest.skip("pythonnet not available")

    try:
        conn = ZemaxConnection()
        conn.connect(mode="standalone")
        yield conn
        conn.disconnect()
    except (ZemaxConnectionError, ImportError) as e:
        pytest.skip(f"Zemax not available: {e}")


@pytest.fixture(scope="function")
def optical_system(zemax_connection):
    """Provide a fresh optical system for each test."""
    system = zemax_connection.new_system()
    yield system
    try:
        zemax_connection.close_system()
    except Exception:
        pass
