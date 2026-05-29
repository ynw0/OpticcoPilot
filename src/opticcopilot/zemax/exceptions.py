"""Custom exceptions for Zemax ZOS-API operations."""

from __future__ import annotations


class ZemaxConnectionError(ConnectionError):
    """Raised when connection to Zemax OpticStudio fails."""


class ZemaxLicenseError(Exception):
    """Raised when a Zemax license issue occurs."""


class ZemaxSystemError(Exception):
    """Raised when an optical system operation fails."""


class ZemaxAnalysisError(Exception):
    """Raised when a Zemax analysis operation fails."""
