"""Zemax environment detection."""

from __future__ import annotations

import os
import sys
from pathlib import Path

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
    install_root: str | None = None
    nethelper_path: str | None = None


def resolve_zemax_install_root(preferred: str | None = None) -> str | None:
    """Resolve a usable OpticStudio install root.

    ``preferred`` may come from settings or ``.env``. If it is stale, keep
    searching instead of forcing callers to initialize ZOS-API with that bad
    path.
    """
    if preferred:
        root = _first_existing_zemax_root([preferred])
        if root:
            return root
    return find_zemax_install_root()


def common_zemax_install_roots() -> list[str]:
    """Return common OpticStudio install roots, newest layouts first."""
    return _common_install_roots()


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

    install_root = find_zemax_install_root()
    if not install_root and not _check_registry_zemax():
        env.license_status = "not_installed"
        return env

    env.zemax_installed = True

    dll_path, zemax_root = _find_zemax_dll_path_with_root()
    if dll_path:
        env.dll_path = dll_path
        env.nethelper_path = dll_path if Path(dll_path).name.lower() == "zosapi_nethelper.dll" else None
        env.install_root = zemax_root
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
    root = find_zemax_install_root()
    if root:
        for relative in (
            "ZOSAPI_NetHelper.dll",
            os.path.join("ZOS-API", "Libraries", "ZOSAPI_NetHelper.dll"),
        ):
            dll = os.path.join(root, relative)
            if os.path.isfile(dll):
                return dll, root
        zosapi = os.path.join(root, "ZOSAPI.dll")
        if os.path.isfile(zosapi):
            return zosapi, root

    dll = _find_zemax_dll_path()
    if dll:
        return dll, _infer_install_root_from_dll(dll)
    return None, None


def find_zemax_install_root() -> str | None:
    """Find the OpticStudio installation root.

    The returned path is the OpticStudio program directory containing
    ``ZOSAPI.dll``. Zemax data directories such as ``Documents\\Zemax`` are not
    treated as install roots even when they contain ``ZOS-API\\Libraries``.
    """
    configured_root = _first_existing_zemax_root(_configured_install_root_candidates())
    if configured_root:
        return configured_root

    try:
        import winreg  # type: ignore[import-not-found]
    except ImportError:
        winreg = None  # type: ignore[assignment]

    if winreg is not None:
        for hkey, key_path, value_name in (
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Zemax", "ZemaxRoot"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Zemax", "ZemaxRoot"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Zemax", "ZemaxRoot"),
        ):
            try:
                with winreg.OpenKey(hkey, key_path) as key:
                    value, _ = winreg.QueryValueEx(key, value_name)
                    root = _normalize_registry_root(str(value))
                    if root and _is_zemax_root(root):
                        return root
            except OSError:
                continue

    for root in _common_install_roots():
        if _is_zemax_root(root):
            return os.path.normpath(root)

    for base in (r"C:\Program Files\ANSYS Inc", r"C:\Program Files"):
        if os.path.isdir(base):
            for candidate in Path(base).glob("**/Zemax OpticStudio"):
                if _is_zemax_root(str(candidate)):
                    return str(candidate)
    return None


def _configured_install_root_candidates() -> list[str]:
    candidates: list[str] = []
    for env_name in (
        "OPTICCOPILOT_ZEMAX__INSTALLATION_PATH",
        "OPTICCOPILOT_ZEMAX_INSTALLATION_PATH",
        "ZEMAX_ROOT",
    ):
        value = os.environ.get(env_name)
        if value:
            candidates.append(value)
    return candidates


def _first_existing_zemax_root(candidates: list[str]) -> str | None:
    for value in candidates:
        for root in _expand_zemax_root_candidates(value):
            if _is_zemax_root(root):
                return os.path.normpath(root)
    return None


def _expand_zemax_root_candidates(value: str) -> list[str]:
    if not value:
        return []
    raw = value.strip().strip('"')
    if not raw:
        return []

    path = Path(raw)
    candidates = [path]
    lower_name = path.name.lower()

    if lower_name in {"zosapi.dll", "zosapi_interfaces.dll", "zosapi_nethelper.dll"}:
        candidates.append(Path(_infer_install_root_from_dll(str(path))))
    if lower_name == "libraries" and path.parent.name.lower() == "zos-api":
        candidates.append(path.parent.parent)
    if lower_name == "zos-api":
        candidates.append(path.parent)
    if lower_name == "zemaxdata":
        candidates.append(path.parent)

    candidates.extend(
        [
            path / "Zemax OpticStudio",
            path / "OpticStudio",
        ]
    )
    for version in ("v262", "v261", "v252", "v251", "v242", "v241"):
        candidates.append(path / version / "Zemax OpticStudio")

    result: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        text = str(candidate)
        key = os.path.normcase(os.path.normpath(text))
        if key not in seen:
            seen.add(key)
            result.append(text)
    return result


def _normalize_registry_root(value: str) -> str | None:
    """Normalize registry paths that may point to ZemaxData or parent dirs."""
    if not value:
        return None
    path = Path(value)
    candidates = [path]
    if path.name.lower() == "zemaxdata":
        candidates.append(path.parent)
    candidates.extend(
        [
            path / "Zemax OpticStudio",
            path / "v262" / "Zemax OpticStudio",
            path / "v261" / "Zemax OpticStudio",
            path / "v252" / "Zemax OpticStudio",
            path / "v251" / "Zemax OpticStudio",
            path / "v242" / "Zemax OpticStudio",
            path / "v241" / "Zemax OpticStudio",
        ]
    )
    for candidate in candidates:
        if _is_zemax_root(str(candidate)):
            return str(candidate)
    return str(path)


def _is_zemax_root(path: str) -> bool:
    """Return True when *path* looks like an OpticStudio install root."""
    return os.path.isfile(os.path.join(path, "ZOSAPI.dll"))


def _common_install_roots() -> list[str]:
    return [
        r"C:\Program Files\Ansys Zemax OpticStudio 2026 R2",
        r"C:\Program Files\Ansys Zemax OpticStudio 2026 R1",
        r"C:\Program Files\Ansys Zemax OpticStudio 2025 R2",
        r"C:\Program Files\Ansys Zemax OpticStudio 2025 R1",
        r"C:\Program Files\Ansys Zemax OpticStudio 2024 R2",
        r"C:\Program Files\Ansys Zemax OpticStudio 2024 R1",
        r"C:\Program Files\ANSYS Inc\v262\Zemax OpticStudio",
        r"C:\Program Files\ANSYS Inc\v261\Zemax OpticStudio",
        r"C:\Program Files\ANSYS Inc\v252\Zemax OpticStudio",
        r"C:\Program Files\ANSYS Inc\v251\Zemax OpticStudio",
        r"C:\Program Files\ANSYS Inc\v242\Zemax OpticStudio",
        r"C:\Program Files\ANSYS Inc\v241\Zemax OpticStudio",
        r"C:\Program Files\Zemax OpticStudio",
        r"C:\Program Files\Zemax\OpticStudio",
    ]


def _infer_install_root_from_dll(dll_path: str) -> str:
    """Infer installation root from a ZOS-API assembly path."""
    path = Path(dll_path)
    if path.parent.name.lower() == "libraries" and path.parent.parent.name.lower() == "zos-api":
        return str(path.parent.parent.parent)
    return str(path.parent)


def _find_zemax_dll_path() -> str | None:
    """Find ZOSAPI DLL path from Registry or common locations."""
    root = find_zemax_install_root()
    if root:
        for relative in (
            "ZOSAPI_NetHelper.dll",
            os.path.join("ZOS-API", "Libraries", "ZOSAPI_NetHelper.dll"),
            "ZOSAPI.dll",
        ):
            dll_path = os.path.join(root, relative)
            if os.path.isfile(dll_path):
                return dll_path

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
                    root = _normalize_registry_root(str(zemax_root))
                    if root:
                        for relative in (
                            "ZOSAPI_NetHelper.dll",
                            os.path.join("ZOS-API", "Libraries", "ZOSAPI_NetHelper.dll"),
                            "ZOSAPI.dll",
                        ):
                            dll_path = os.path.join(root, relative)
                            if os.path.isfile(dll_path):
                                return dll_path
        except OSError:
            continue

    common_paths = [
        *_common_install_roots(),
        r"C:\Program Files\ANSYS Inc",
    ]

    for base in common_paths:
        if os.path.isdir(base):
            for root_dir, _dirs, files in os.walk(base):
                for filename in ("ZOSAPI_NetHelper.dll", "ZOSAPI.dll"):
                    if filename in files:
                        dll_path = os.path.join(root_dir, filename)
                        if os.path.isfile(dll_path):
                            return dll_path
            for version in ["v242", "v241", "24.2", "24.1", "2024", "23.3", "23.2"]:
                dll_path = os.path.join(
                    base, f"OpticStudio {version}", "ZOSAPI_NetHelper.dll"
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
