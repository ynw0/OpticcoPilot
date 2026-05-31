"""Shared fixtures for integration tests against real Zemax OpticStudio."""

from __future__ import annotations

import sys

import pytest


@pytest.fixture(scope="function")
def zemax_connection():
    """Provide a real Zemax connection for integration tests."""
    if sys.platform != "win32":
        pytest.fail("Real ZOS-API integration requires Windows")

    from opticcopilot.zemax.compat import has_pythonnet
    from opticcopilot.zemax.connection import ZemaxConnection
    from opticcopilot.zemax.exceptions import ZemaxConnectionError

    if not has_pythonnet():
        pytest.fail("pythonnet is required for real ZOS-API integration")

    try:
        conn = ZemaxConnection()
        conn.connect(mode="standalone")
        yield conn
        conn.disconnect()
    except (ZemaxConnectionError, ImportError) as e:
        pytest.fail(f"Zemax OpticStudio/ZOS-API is required: {e}")


@pytest.fixture(scope="function")
def zemax_connection_interactive():
    """Provide a real Interactive Extension connection when OpticStudio is listening."""
    if sys.platform != "win32":
        pytest.fail("Real ZOS-API integration requires Windows")

    from opticcopilot.zemax.compat import has_pythonnet
    from opticcopilot.zemax.connection import ZemaxConnection
    from opticcopilot.zemax.exceptions import ZemaxConnectionError

    if not has_pythonnet():
        pytest.fail("pythonnet is required for real ZOS-API integration")

    conn = ZemaxConnection()
    try:
        conn.connect(mode="interactive")
        yield conn
    except (ZemaxConnectionError, ImportError) as e:
        pytest.fail(f"Interactive Extension must be open and listening: {e}")
    finally:
        conn.disconnect()


@pytest.fixture(scope="function")
def optical_system(zemax_connection):
    """Provide a fresh optical system for each test."""
    system = zemax_connection.new_system()
    yield system
    try:
        zemax_connection.close_system()
    except Exception:
        pass
