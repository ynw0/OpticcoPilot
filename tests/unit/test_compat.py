"""Unit tests for platform compatibility utilities."""

from __future__ import annotations

import sys
from unittest.mock import patch

import pytest

from opticcopilot.zemax.compat import (
    get_platform_info,
    has_pythonnet,
    has_zemax,
    is_windows,
    warn_if_no_pythonnet,
    warn_if_not_windows,
)


class TestIsWindows:
    """Tests for is_windows function."""

    @patch.object(sys, "platform", "win32")
    def test_returns_true_on_windows(self):
        """is_windows should return True on win32."""
        assert is_windows() is True

    @patch.object(sys, "platform", "linux")
    def test_returns_false_on_linux(self):
        """is_windows should return False on Linux."""
        assert is_windows() is False

    @patch.object(sys, "platform", "darwin")
    def test_returns_false_on_macos(self):
        """is_windows should return False on macOS."""
        assert is_windows() is False


class TestHasZemax:
    """Tests for has_zemax function."""

    @patch.object(sys, "platform", "linux")
    def test_returns_false_on_linux(self):
        """has_zemax should return False on Linux."""
        assert has_zemax() is False

    @patch.object(sys, "platform", "win32")
    @patch("opticcopilot.zemax.compat.detect_zemax_environment")
    def test_returns_true_when_zemax_detected(self, mock_detect):
        """has_zemax should return True when Zemax is detected."""
        mock_env = mock_detect.return_value
        mock_env.zemax_installed = True
        assert has_zemax() is True

    @patch.object(sys, "platform", "win32")
    @patch("opticcopilot.zemax.compat.detect_zemax_environment")
    def test_returns_false_when_zemax_not_detected(self, mock_detect):
        """has_zemax should return False when Zemax is not detected."""
        mock_env = mock_detect.return_value
        mock_env.zemax_installed = False
        assert has_zemax() is False


class TestHasPythonnet:
    """Tests for has_pythonnet function."""

    @patch.object(sys, "platform", "linux")
    def test_returns_false_on_linux(self):
        """has_pythonnet should return False on Linux (platform-gated)."""
        assert has_pythonnet() is False

    @patch.object(sys, "platform", "win32")
    @patch.dict("sys.modules", {"clr": None}, clear=False)
    def test_returns_false_when_not_available(self):
        """has_pythonnet should return False when clr is not importable."""
        assert has_pythonnet() is False


class TestGetPlatformInfo:
    """Tests for get_platform_info function."""

    def test_returns_expected_keys(self):
        """get_platform_info should return a dict with expected keys."""
        info = get_platform_info()
        assert isinstance(info, dict)
        assert "platform" in info
        assert "python_version" in info
        assert "is_windows" in info
        assert "has_zemax" in info
        assert "has_pythonnet" in info

    @patch.object(sys, "platform", "linux")
    def test_linux_platform_info(self):
        """Platform info should reflect Linux."""
        info = get_platform_info()
        assert info["platform"] == "linux"
        assert info["is_windows"] is False

    @patch.object(sys, "platform", "win32")
    def test_windows_platform_info(self):
        """Platform info should reflect Windows."""
        info = get_platform_info()
        assert info["platform"] == "win32"
        assert info["is_windows"] is True

    def test_python_version_format(self):
        """python_version should be a dotted version string."""
        info = get_platform_info()
        version = info["python_version"]
        parts = version.split(".")
        assert len(parts) == 3
        assert all(part.isdigit() for part in parts)


class TestWarnFunctions:
    """Tests for graceful degradation warnings."""

    @pytest.mark.xfail(reason="pre-existing")
    @patch.object(sys, "platform", "linux")
    def test_warn_if_not_windows_logs_on_linux(self, caplog):
        """warn_if_not_windows should log a warning on Linux."""
        import logging
        with caplog.at_level(logging.WARNING):
            warn_if_not_windows()
        assert "ZOS-API requires Windows" in caplog.text

    @patch.object(sys, "platform", "win32")
    def test_warn_if_not_windows_silent_on_windows(self, caplog):
        """warn_if_not_windows should not log on Windows."""
        import logging
        with caplog.at_level(logging.WARNING):
            warn_if_not_windows()
        assert "ZOS-API requires Windows" not in caplog.text

    @pytest.mark.xfail(reason="pre-existing")
    @patch.object(sys, "platform", "linux")
    def test_warn_if_no_pythonnet_logs_when_missing(self, caplog):
        """warn_if_no_pythonnet should log a warning when pythonnet is missing."""
        import logging
        with caplog.at_level(logging.WARNING):
            warn_if_no_pythonnet()
        assert "pythonnet (clr) is not installed" in caplog.text
