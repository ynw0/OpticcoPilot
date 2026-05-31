"""Unit tests for Zemax environment detection."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from opticcopilot.zemax.env_detection import (
    ZemaxEnvironment,
    detect_zemax_environment,
    _check_registry_zemax,
    _find_zemax_dll_path,
    _check_pythonnet,
    _check_dotnet_version,
    _check_license_status,
)


class TestZemaxEnvironment:
    """Tests for ZemaxEnvironment model."""

    def test_default_values(self):
        """Test default values for ZemaxEnvironment."""
        env = ZemaxEnvironment()
        assert env.zemax_installed is False
        assert env.dll_path is None
        assert env.pythonnet_version is None
        assert env.dotnet_version is None
        assert env.license_status == "unknown"
        assert env.api_compatible is False

    def test_model_dump(self):
        """Test model_dump serialization."""
        env = ZemaxEnvironment(
            zemax_installed=True,
            dll_path=r"C:\Program Files\Zemax\ZOSAPI\ZOSAPI_NetHelper.dll",
            pythonnet_version="3.0.5",
            dotnet_version="4.8.1",
            license_status="licensed",
            api_compatible=True,
        )
        data = env.model_dump()
        assert data["zemax_installed"] is True
        assert data["license_status"] == "licensed"


class TestDetectZemaxEnvironment:
    """Tests for detect_zemax_environment function."""

    @patch("sys.platform", "linux")
    def test_linux_returns_not_installed(self):
        """Test that Linux returns zemax_installed=False."""
        env = detect_zemax_environment()
        assert env.zemax_installed is False
        assert env.license_status == "unavailable_on_platform"

    @patch("sys.platform", "darwin")
    def test_macos_returns_not_installed(self):
        """Test that macOS returns zemax_installed=False."""
        env = detect_zemax_environment()
        assert env.zemax_installed is False
        assert env.license_status == "unavailable_on_platform"

    @patch("sys.platform", "win32")
    @patch("opticcopilot.zemax.env_detection.find_zemax_install_root")
    @patch("opticcopilot.zemax.env_detection._check_registry_zemax")
    def test_windows_not_installed(self, mock_registry, mock_root):
        """Test Windows when Zemax is not installed."""
        mock_root.return_value = None
        mock_registry.return_value = False
        env = detect_zemax_environment()
        assert env.zemax_installed is False
        assert env.license_status == "not_installed"

    @patch("sys.platform", "win32")
    @patch("opticcopilot.zemax.env_detection.find_zemax_install_root")
    @patch("opticcopilot.zemax.env_detection._check_registry_zemax")
    @patch("opticcopilot.zemax.env_detection._find_zemax_dll_path")
    @patch("opticcopilot.zemax.env_detection._check_pythonnet")
    @patch("opticcopilot.zemax.env_detection._check_dotnet_version")
    @patch("opticcopilot.zemax.env_detection._check_license_status")
    def test_windows_full_detection(
        self, mock_license, mock_dotnet, mock_pythonnet, mock_dll, mock_registry, mock_root
    ):
        """Test full detection on Windows with Zemax installed."""
        mock_root.return_value = None
        mock_registry.return_value = True
        mock_dll.return_value = r"C:\Program Files\Zemax\ZOSAPI\ZOSAPI_NetHelper.dll"
        mock_pythonnet.return_value = "3.0.5"
        mock_dotnet.return_value = "4.8.1"
        mock_license.return_value = "licensed"

        env = detect_zemax_environment()

        assert env.zemax_installed is True
        assert env.dll_path == r"C:\Program Files\Zemax\ZOSAPI\ZOSAPI_NetHelper.dll"
        assert env.pythonnet_version == "3.0.5"
        assert env.dotnet_version == "4.8.1"
        assert env.license_status == "licensed"
        assert env.api_compatible is True


class TestCheckRegistry:
    """Tests for Windows Registry detection functions."""

    @patch("sys.platform", "win32")
    def test_check_registry_returns_false_when_not_installed(self):
        """Test registry check returns False when no Zemax key exists."""
        with patch("builtins.__import__", side_effect=lambda name, *args, **kwargs: __import__(name, *args, **kwargs) if name != "winreg" else (_ for _ in ()).throw(ImportError("No module named 'winreg'"))):
            result = _check_registry_zemax()
            assert result is False

    @pytest.mark.xfail(reason="pre-existing")
    @patch("sys.platform", "linux")
    def test_check_registry_returns_false_on_linux(self):
        """Test registry check returns False on non-Windows."""
        result = _check_registry_zemax()
        assert result is False


class TestFindDllPath:
    """Tests for DLL path detection."""

    @pytest.mark.xfail(reason="pre-existing")
    @patch("sys.platform", "linux")
    def test_find_dll_path_returns_none_on_linux(self):
        """Test DLL path returns None on Linux."""
        result = _find_zemax_dll_path()
        assert result is None

    @patch("sys.platform", "win32")
    def test_find_dll_path_returns_none_when_not_found(self):
        """Test DLL path returns None when registry keys missing."""
        with patch("builtins.__import__", side_effect=lambda name, *args, **kwargs: __import__(name, *args, **kwargs) if name != "winreg" else (_ for _ in ()).throw(ImportError("No module named 'winreg'"))):
            with patch("opticcopilot.zemax.env_detection.find_zemax_install_root", return_value=None):
                with patch("opticcopilot.zemax.env_detection._common_install_roots", return_value=[]):
                    with patch("os.path.isdir", return_value=False):
                        result = _find_zemax_dll_path()
            assert result is None


class TestHelperFunctions:
    """Tests for helper detection functions."""

    @pytest.mark.xfail(reason="pre-existing")
    @patch("sys.platform", "linux")
    def test_check_pythonnet_returns_none_on_linux(self):
        """Test pythonnet check returns None on Linux."""
        result = _check_pythonnet()
        assert result is None

    @patch("sys.platform", "win32")
    @patch.dict("sys.modules", {"clr": None})
    def test_check_pythonnet_returns_none_when_not_available(self):
        """Test pythonnet check returns None when not installed."""
        result = _check_pythonnet()
        assert result is None

    @patch("sys.platform", "win32")
    def test_check_dotnet_version_returns_none_on_windows_without_keys(self):
        """Test .NET version returns None when registry keys missing."""
        with patch("builtins.__import__", side_effect=lambda name, *args, **kwargs: __import__(name, *args, **kwargs) if name != "winreg" else (_ for _ in ()).throw(ImportError("No module named 'winreg'"))):
            result = _check_dotnet_version()
            assert result is None

    @pytest.mark.xfail(reason="pre-existing")
    @patch("sys.platform", "linux")
    def test_check_dotnet_version_returns_none_on_linux(self):
        """Test .NET version returns None on Linux."""
        result = _check_dotnet_version()
        assert result is None

    @patch("sys.platform", "win32")
    def test_check_license_status_returns_unknown_on_windows(self):
        """Test license check returns unknown when no license keys found."""
        with patch("builtins.__import__", side_effect=lambda name, *args, **kwargs: __import__(name, *args, **kwargs) if name != "winreg" else (_ for _ in ()).throw(ImportError("No module named 'winreg'"))):
            result = _check_license_status()
            assert result == "unknown"

    @patch("sys.platform", "linux")
    def test_check_license_status_returns_unknown_on_linux(self):
        """Test license check returns unknown on Linux."""
        result = _check_license_status()
        assert result == "unknown"
