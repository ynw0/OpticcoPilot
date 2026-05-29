"""Platform compatibility utilities for Zemax ZOS-API.

Provides graceful degradation when running on non-Windows platforms
or without pythonnet installed.
"""

from __future__ import annotations

import sys
from typing import Any

from opticcopilot.core.logging_config import get_logger
from opticcopilot.zemax.env_detection import detect_zemax_environment

logger = get_logger(__name__)


def is_windows() -> bool:
    """Return True if running on Windows.

    Returns:
        bool: True when ``sys.platform == "win32"``.
    """
    return sys.platform == "win32"


def has_zemax() -> bool:
    """Check if a Zemax environment is detected.

    On Windows: checks Registry for OpticStudio installation.
    On Linux/macOS: always returns False.

    Returns:
        bool: True when Zemax OpticStudio appears to be installed.
    """
    try:
        env = detect_zemax_environment()
        return env.zemax_installed
    except Exception:
        return False


def has_pythonnet() -> bool:
    """Check if pythonnet (clr) is importable for ZOS-API interop.

    ZOS-API interop only works on Windows, so this returns ``False`` off-Windows
    even if some unrelated ``clr`` module happens to be importable. On Windows it
    uses a lazy import so the module remains safe to import everywhere.

    Returns:
        bool: True when on Windows and ``clr`` can be imported.
    """
    if not is_windows():
        return False
    try:
        import clr  # type: ignore[import-not-found]  # noqa: F401

        return True
    except ImportError:
        return False


def get_platform_info() -> dict[str, Any]:
    """Return a summary of the current platform and Zemax availability.

    Returns:
        dict with keys:
            - ``platform``: ``sys.platform``
            - ``python_version``: ``sys.version_info`` as a string
            - ``is_windows``: result of :func:`is_windows`
            - ``has_zemax``: result of :func:`has_zemax`
            - ``has_pythonnet``: result of :func:`has_pythonnet`
    """
    return {
        "platform": sys.platform,
        "python_version": (
            f"{sys.version_info.major}."
            f"{sys.version_info.minor}."
            f"{sys.version_info.micro}"
        ),
        "is_windows": is_windows(),
        "has_zemax": has_zemax(),
        "has_pythonnet": has_pythonnet(),
    }


def warn_if_not_windows() -> None:
    """Log a graceful degradation warning when not on Windows.

    This is a no-op on Windows.
    """
    if not is_windows():
        logger.warning(
            "ZOS-API requires Windows with Python.NET. "
            "Some features will be unavailable on this platform.",
            platform=sys.platform,
        )


def warn_if_no_pythonnet() -> None:
    """Log a graceful degradation warning when pythonnet is missing.

    This is a no-op when pythonnet is installed.
    """
    if not has_pythonnet():
        logger.warning(
            "pythonnet (clr) is not installed. "
            "ZOS-API interop will be unavailable.",
        )
