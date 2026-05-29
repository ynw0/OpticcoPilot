"""Zemax environment detection."""

from __future__ import annotations

import os
import sys

try:
    from pydantic import BaseModel
except ImportError:
    BaseModel = object  # type: ignore[misc, assignment]


class ZemaxEnvironment(BaseModel):
    """Zemax environment detection result."""

    zemax_installed: bool = False
    dll_path: str | None = None
    samples_dir: str | None = None
    glasscat_dir: str | None = None
    pythonnet_version: str | None = None
    dotnet_version: str | None = None
    license_status: str = "unknown"
    api_compatible: bool = False


def detect_zemax_environment() -> ZemaxEnvironment:
    """Detect Zemax installation and environment.

    On Windows: checks Registry for OpticStudio, finds ZOSAPI DLLs,
    verifies pythonnet and .NET Framework availability, checks license.
    On Linux/macOS: returns gracefully with zemax_installed=False.

    Returns:
        ZemaxEnvironment with detection results.
    """
    env = ZemaxEnvironment()

    if sys.platform != "win32":
        env.license_status = "unavailable_on_platform"
        return env

    if not _check_registry_zemax():
        env.license_status = "not_installed"
        return env

    env.zemax_installed = True

    dll_path, zemax_root = _find_zemax_dll_path_with_root()
    if dll_path:
        env.dll_path = dll_path
        env.api_compatible = True
        # Discover Samples and Glasscat directories
        samples = _find_zos_path(zemax_root, [r"ZemaxData\Samples", r"Samples"])
        if samples:
            env.samples_dir = samples
        glasscat = _find_zos_path(zemax_root, [r"Glasscat", r"ZemaxData\Glasscat", r"ZemaxData\Glasscat\SCHOTT"])
        if glasscat:
            env.glasscat_dir = glasscat

    pythonnet_ver = _check_pythonnet()
    env.pythonnet_version = pythonnet_ver

    dotnet_ver = _check_dotnet_version()
    env.dotnet_version = dotnet_ver

    env.license_status = _check_license_status()

    return env


def _check_registry_zemax() -> bool:
    """Check if Zemax is registered in Windows Registry."""
    try:
        import winreg  # type: ignore[import-not-found]
    except ImportError:
        return False

    registry_paths = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Zemax"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Zemax"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Zemax"),
    ]

    for hkey, path in registry_paths:
        try:
            with winreg.OpenKey(hkey, path):
                return True
        except OSError:
            continue

    return False


def _find_zos_path(zemax_root: str | None, subdirs: list[str]) -> str | None:
    """Find a subdirectory under Zemax root or common paths."""
    if zemax_root:
        for sub in subdirs:
            full = os.path.join(zemax_root, sub)
            if os.path.isdir(full):
                return full
    return None


def _find_zemax_dll_path_with_root() -> tuple[str | None, str | None]:
    """Find ZOSAPI DLL path and Zemax root directory."""
    # Try registry first
    dll = _find_zemax_dll_path()
    if dll:
        root = os.path.dirname(os.path.dirname(os.path.dirname(dll)))
        return dll, root
    return None, None


def _find_zemax_dll_path() -> str | None:
    """Find ZOSAPI DLL path from Registry or common locations."""
    try:
        import winreg  # type: ignore[import-not-found]
    except ImportError:
        return None

    registry_keys = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Zemax", "ZemaxRoot"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Zemax", "ZemaxRoot"),
    ]

    for hkey, path, value_name in registry_keys:
        try:
            with winreg.OpenKey(hkey, path) as key:
                zemax_root, _ = winreg.QueryValueEx(key, value_name)  # type: ignore[arg-type]
                if zemax_root:
                    dll_path = os.path.join(zemax_root, "ZOSAPI", "ZOSAPI_NetHelper.dll")
                    if os.path.isfile(dll_path):
                        return dll_path
        except OSError:
            continue

    common_paths = [
        r"C:\Program Files\ANSYS Inc\v242\Zemax OpticStudio",
        r"C:\Program Files\ANSYS Inc\v241\Zemax OpticStudio",
        r"C:\Program Files\ANSYS Inc",
        r"C:\Program Files\Zemax OpticStudio",
        r"C:\Program Files\Zemax",
        r"C:\Program Files (x86)\Zemax",
    ]

    for base in common_paths:
        if os.path.isdir(base):
            # Search for ZOSAPI_NetHelper.dll in subdirectories
                for root, dirs, files in os.walk(base):
                    if "ZOSAPI_NetHelper.dll" in files:
                        dll_path = os.path.join(root, "ZOSAPI_NetHelper.dll")
                        if os.path.isfile(dll_path):
                            return dll_path
                # Fallback version-based search
                for version in ["v242", "v241", "24.2", "24.1", "2024", "23.3", "23.2"]:
                    dll_path = os.path.join(
                        base, f"OpticStudio {version}", "ZOSAPI", "ZOSAPI_NetHelper.dll"
                    )
                if os.path.isfile(dll_path):
                    return dll_path

    return None


def _check_pythonnet() -> str | None:
    """Check pythonnet version via lazy import."""
    try:
        import clr  # type: ignore[import-not-found]

        version = clr.__version__
        return version
    except ImportError:
        return None
    except Exception:
        return None


def _check_dotnet_version() -> str | None:
    """Check .NET Framework version."""
    try:
        import winreg  # type: ignore[import-not-found]
    except ImportError:
        return None

    ndp_path = r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full"
    dotnet_versions: list[tuple[int, int, str]] = [
        (winreg.HKEY_LOCAL_MACHINE, ndp_path, "Release"),
        (winreg.HKEY_LOCAL_MACHINE, ndp_path, "Version"),
    ]

    release_to_version = {
        533320: "4.8.1",
        528040: "4.8",
        461808: "4.7.2",
        461308: "4.7.2",
        460798: "4.7.1",
        394802: "4.6.2",
    }

    for hkey, path, value_name in dotnet_versions:
        try:
            with winreg.OpenKey(hkey, path) as key:
                value, _ = winreg.QueryValueEx(key, value_name)  # type: ignore[arg-type]
                if value_name == "Release" and isinstance(value, int):
                    return release_to_version.get(value, f"4.x (release {value})")
                elif isinstance(value, str):
                    return value
        except OSError:
            continue

    return None


def _check_license_status() -> str:
    """Check Zemax license status (best-effort, non-blocking)."""
    try:
        import winreg  # type: ignore[import-not-found]
    except ImportError:
        return "unknown"

    license_keys = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Zemax\Licenses"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Zemax\Licenses"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Zemax\Licenses"),
    ]

    for hkey, path in license_keys:
        try:
            with winreg.OpenKey(hkey, path) as key:
                try:
                    num_subkeys, _, _ = winreg.QueryInfoKey(key)
                    if num_subkeys > 0:
                        return "licensed"
                except OSError:
                    pass
        except OSError:
            continue

    return "unknown"
