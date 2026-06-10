"""Zemax helper functions."""

from opticcopilot.zemax.connection import ZemaxConnection


def get_zemax_connection() -> ZemaxConnection:
    """Return the singleton ZemaxConnection instance."""
    return ZemaxConnection()