"""Zemax ZOS-API connection module.

Implements the OFFICIAL ZOS-API bootstrap sequence:

    1. Locate ``ZOSAPI_NetHelper.dll`` (installation path, registry, or common dirs).
    2. ``clr.AddReference(NetHelper)`` then
       ``ZOSAPI_NetHelper.ZOSAPI_Initializer.Initialize()`` - this registers the
       assembly resolver so that ``ZOSAPI.dll`` and its dependencies load cleanly.
    3. Resolve the Zemax directory via ``GetZemaxDirectory()`` and add references
       to ``ZOSAPI.dll`` / ``ZOSAPI_Interfaces.dll``.
    4. ``import ZOSAPI`` and create a connection.

Two connection modes are supported (both required by the spec):

* ``standalone`` - headless. ``CreateNewApplication()`` launches a license-checked
  ZOS-API application with NO GUI. Requires a Premium / Enterprise / ZOS-API
  license. This is what CI and batch design runs use.
* ``interactive`` - extension. ``ConnectAsExtension(0)`` attaches to an ALREADY
  RUNNING OpticStudio GUI that has "Interactive Extension" mode enabled
  (Programming tab -> Interactive Extension -> press the button to start the
  server). The GUI updates live as the API drives it.

Reference: ZOS-API.chm under the installed OpticStudio directory (see
"Getting Started with Python" / IZOSAPI_Application).
"""

from __future__ import annotations

import os
import sys
import weakref
from typing import Any

from opticcopilot.config.settings import get_settings
from opticcopilot.core.logging_config import get_logger
from opticcopilot.zemax.env_detection import (
    common_zemax_install_roots,
    resolve_zemax_install_root,
)
from opticcopilot.zemax.exceptions import ZemaxConnectionError

_VALID_MODES = ("standalone", "interactive")


class ZemaxConnection:
    """Singleton connection manager for Zemax OpticStudio via ZOS-API.

    Only one instance exists per process: a ZOS-API application is expensive to
    create and the underlying COM/.NET runtime must not be initialized twice.

    Attributes:
        _instance: Class-level singleton instance reference.
    """

    _instance: ZemaxConnection | None = None

    def __new__(cls) -> ZemaxConnection:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self) -> None:
        if not hasattr(self, "_initialized"):
            self._application: Any = None
            self._primary_system: Any = None
            self._connection_mode: str = "standalone"
            self._zemax_directory: str | None = None
            self._logger = get_logger(__name__)
            weakref.finalize(
                self,
                ZemaxConnection._finalize,
                weakref.ref(self),
            )
            self._initialized = True

    @staticmethod
    def _finalize(ref: weakref.ref) -> None:
        """Cleanup callback triggered on garbage collection."""
        instance = ref()
        if instance is not None:
            instance.disconnect()

    # ------------------------------------------------------------------ #
    # Properties
    # ------------------------------------------------------------------ #
    @property
    def is_connected(self) -> bool:
        """Return True if currently connected to Zemax."""
        return self.check_alive(clear_stale=True)

    def check_alive(self, *, clear_stale: bool = True) -> bool:
        """Return True only if the ZOS-API application still responds.

        The WebUI polls this method so a connection closed from OpticStudio is
        reflected as disconnected without restarting the service.
        """
        if self._application is None:
            return False
        try:
            # These are intentionally cheap reads. If OpticStudio or the
            # Interactive Extension endpoint has gone away, pythonnet/COM will
            # raise here and we clear the cached handles below.
            _ = getattr(self._application, "Version", "")
            primary_system = self._primary_system
            if primary_system is None:
                primary_system = getattr(self._application, "PrimarySystem", None)
            if primary_system is None:
                raise RuntimeError("PrimarySystem is not available")
            self._primary_system = primary_system
            return True
        except Exception as exc:  # noqa: BLE001 - stale CLR proxies vary by host
            self._logger.warning(
                "Zemax connection is stale",
                error=str(exc),
                error_type=type(exc).__name__,
            )
            if clear_stale:
                self._application = None
                self._primary_system = None
            return False

    @property
    def primary_system(self) -> Any:
        """Return the primary optical system interface (IOpticalSystem)."""
        return self._primary_system

    @property
    def application(self) -> Any:
        """Return the underlying IZOSAPI_Application (or None)."""
        return self._application

    @property
    def connection_mode(self) -> str:
        """Return the active connection mode ('standalone' | 'interactive')."""
        return self._connection_mode

    @property
    def zemax_directory(self) -> str | None:
        """Return the resolved Zemax directory once connected."""
        return self._zemax_directory

    # ------------------------------------------------------------------ #
    # Connect / disconnect
    # ------------------------------------------------------------------ #
    def connect(self, mode: str = "standalone") -> None:
        """Connect to Zemax OpticStudio via ZOS-API.

        Args:
            mode: ``standalone`` (headless, new process) or ``interactive``
                (attach to a running GUI in Interactive Extension mode).

        Raises:
            ZemaxConnectionError: On any failure (platform, missing DLLs,
                invalid license, no running GUI for interactive mode, etc.).
        """
        if mode not in _VALID_MODES:
            raise ZemaxConnectionError(
                f"Unknown connection mode: {mode!r}. "
                f"Expected one of {_VALID_MODES}."
            )

        if self.is_connected:
            self._logger.warning(
                "Already connected to Zemax OpticStudio", mode=self._connection_mode
            )
            return

        # Re-read .env before a connection attempt so changing the Zemax
        # installation path does not require restarting the whole app.
        get_settings.cache_clear()
        settings = get_settings().zemax
        configured_installation_path = settings.installation_path
        installation_path = resolve_zemax_install_root(configured_installation_path) or ""

        self._logger.info(
            "Connecting to Zemax OpticStudio",
            mode=mode,
            configured_installation_path=configured_installation_path or "(auto-detect)",
            installation_path=installation_path or "(auto-detect failed)",
        )
        if configured_installation_path and not installation_path:
            self._logger.warning(
                "Configured OpticStudio installation path is not usable",
                configured_installation_path=configured_installation_path,
            )

        if sys.platform != "win32":
            raise ZemaxConnectionError(
                "ZOS-API requires Windows with Python.NET (pythonnet). "
                f"Current platform: {sys.platform}."
            )

        try:
            import clr  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ZemaxConnectionError(
                "pythonnet (clr) is not installed. Install with "
                "`pip install pythonnet` in the Zemax conda environment."
            ) from exc

        self._register_pythonnet_codecs()

        # 1-3) Bootstrap the .NET assemblies via the official NetHelper.
        zosapi = self._bootstrap_zosapi(clr, installation_path)

        # 4) Create the connection in the requested mode.
        try:
            connection = zosapi.ZOSAPI_Connection()
        except Exception as exc:  # noqa: BLE001 - surface any CLR error
            raise ZemaxConnectionError(
                f"Failed to create ZOSAPI_Connection: {exc}"
            ) from exc

        try:
            if mode == "standalone":
                application = connection.CreateNewApplication()
            else:  # interactive
                application = connection.ConnectAsExtension(0)
        except Exception as exc:  # noqa: BLE001
            raise ZemaxConnectionError(
                self._mode_failure_hint(mode, exc)
            ) from exc

        if application is None:
            raise ZemaxConnectionError(
                self._mode_failure_hint(mode, "returned None")
            )

        # Validate the license is usable for the API BEFORE handing back a system.
        self._validate_license(application, mode)

        self._application = application
        self._connection_mode = mode
        self._primary_system = application.PrimarySystem

        if self._primary_system is None:
            self._application = None
            raise ZemaxConnectionError(
                "Connected but PrimarySystem is None - the application did not "
                "expose an optical system."
            )

        self._logger.info(
            "Connected to Zemax OpticStudio",
            mode=mode,
            zemax_directory=self._zemax_directory,
        )

    def _bootstrap_zosapi(self, clr: Any, installation_path: str) -> Any:
        """Initialize ZOS-API .NET assemblies and return the ``ZOSAPI`` module.

        Uses ``ZOSAPI_NetHelper`` so dependent assemblies resolve correctly.
        Falls back to direct DLL references only if NetHelper cannot be found.
        """
        nethelper_dll = self._find_nethelper(installation_path)

        if nethelper_dll is not None:
            try:
                clr.AddReference(nethelper_dll)
                import ZOSAPI_NetHelper  # type: ignore[import-not-found]

                # Initialize with explicit path when we have one (more robust on
                # multi-version ANSYS installs); else let it auto-detect.
                if installation_path:
                    ok = ZOSAPI_NetHelper.ZOSAPI_Initializer.Initialize(
                        installation_path
                    )
                else:
                    ok = ZOSAPI_NetHelper.ZOSAPI_Initializer.Initialize()
                if not ok:
                    raise ZemaxConnectionError(
                        "ZOSAPI_Initializer.Initialize() returned False - could "
                        "not locate a usable OpticStudio installation."
                    )

                zemax_dir = ZOSAPI_NetHelper.ZOSAPI_Initializer.GetZemaxDirectory()
                if not zemax_dir or not os.path.isdir(zemax_dir):
                    raise ZemaxConnectionError(
                        f"GetZemaxDirectory() returned an invalid path: {zemax_dir!r}"
                    )
                self._zemax_directory = zemax_dir
                clr.AddReference(os.path.join(zemax_dir, "ZOSAPI.dll"))
                clr.AddReference(os.path.join(zemax_dir, "ZOSAPI_Interfaces.dll"))
                import ZOSAPI  # type: ignore[import-not-found]

                self._logger.debug(
                    "Bootstrapped ZOS-API via NetHelper", zemax_directory=zemax_dir
                )
                return ZOSAPI
            except ZemaxConnectionError:
                raise
            except Exception as exc:  # noqa: BLE001
                self._logger.warning(
                    "NetHelper bootstrap failed; trying direct DLL references",
                    error=str(exc),
                )

        # Fallback: reference the DLLs directly from the installation path.
        return self._bootstrap_direct(clr, installation_path)

    def _bootstrap_direct(self, clr: Any, installation_path: str) -> Any:
        """Fallback bootstrap: add ZOSAPI DLLs directly (no NetHelper)."""
        if not installation_path:
            raise ZemaxConnectionError(
                "ZOSAPI_NetHelper.dll not found and no installation_path is set. "
                "Set OPTICCOPILOT_ZEMAX__INSTALLATION_PATH to the OpticStudio "
                "directory that contains ZOSAPI.dll."
            )
        zosapi_dll = os.path.join(installation_path, "ZOSAPI.dll")
        interfaces_dll = os.path.join(installation_path, "ZOSAPI_Interfaces.dll")
        for dll in (zosapi_dll, interfaces_dll):
            if not os.path.exists(dll):
                raise ZemaxConnectionError(
                    f"Required assembly not found: {dll}. Verify the OpticStudio "
                    "installation path."
                )
        try:
            clr.AddReference(zosapi_dll)
            clr.AddReference(interfaces_dll)
            import ZOSAPI  # type: ignore[import-not-found]
        except Exception as exc:  # noqa: BLE001
            raise ZemaxConnectionError(
                f"Failed to load ZOSAPI assemblies directly: {exc}. The NetHelper "
                "bootstrap is strongly recommended - ensure ZOSAPI_NetHelper.dll "
                "is present under <install>\\ZOS-API\\Libraries\\."
            ) from exc
        self._zemax_directory = installation_path
        self._logger.debug(
            "Bootstrapped ZOS-API via direct DLL references",
            installation_path=installation_path,
        )
        return ZOSAPI

    @staticmethod
    def _find_nethelper(installation_path: str) -> str | None:
        """Locate ZOSAPI_NetHelper.dll. Returns full path or None."""
        candidates: list[str] = []
        if installation_path:
            candidates.append(
                os.path.join(
                    installation_path, "ZOS-API", "Libraries", "ZOSAPI_NetHelper.dll"
                )
            )
            candidates.append(
                os.path.join(installation_path, "ZOSAPI_NetHelper.dll")
            )
        # Registry / common-directory resolved install root.
        try:
            from opticcopilot.zemax.env_detection import find_zemax_install_root

            root = find_zemax_install_root()
            if root:
                candidates.append(
                    os.path.join(
                        root, "ZOS-API", "Libraries", "ZOSAPI_NetHelper.dll"
                    )
                )
                candidates.append(os.path.join(root, "ZOSAPI_NetHelper.dll"))
        except Exception:  # noqa: BLE001 - detection is best-effort
            pass
        # Common ANSYS install locations.
        for base in common_zemax_install_roots():
            candidates.append(
                os.path.join(base, "ZOS-API", "Libraries", "ZOSAPI_NetHelper.dll")
            )
        for path in candidates:
            if path and os.path.exists(path):
                return path
        return None

    def _register_pythonnet_codecs(self) -> None:
        """Register Python.NET conversions before loading ZOS-API assemblies."""
        try:
            from opticcopilot.zemax.codecs import register_zosapi_codecs

            register_zosapi_codecs()
        except Exception as exc:  # noqa: BLE001 - best-effort compatibility
            self._logger.debug(
                "Python.NET codec registration skipped",
                error=str(exc),
                error_type=type(exc).__name__,
            )

    def _validate_license(self, application: Any, mode: str) -> None:
        """Raise ZemaxConnectionError if the license cannot drive the API."""
        is_valid = getattr(application, "IsValidLicenseForAPI", None)
        if is_valid is None:
            # Older interface; skip strict validation but log it.
            self._logger.warning("IsValidLicenseForAPI not available; skipping check")
            return
        if not bool(is_valid):
            license_status = getattr(application, "LicenseStatus", "unknown")
            # Clean up the half-open application before raising.
            try:
                if mode == "standalone" and hasattr(application, "CloseApplication"):
                    application.CloseApplication()
            except Exception:  # noqa: BLE001
                pass
            if mode == "interactive":
                hint = (
                    "Interactive mode needs OpticStudio already running with a valid "
                    "license and Programming > Interactive Extension listening."
                )
            else:
                hint = (
                    "Standalone/headless mode needs a Premium, Enterprise, or "
                    "dedicated ZOS-API license."
                )
            raise ZemaxConnectionError(
                f"License is not valid for ZOS-API (status: {license_status}). {hint}"
            )

    @staticmethod
    def _mode_failure_hint(mode: str, exc: Any) -> str:
        """Build an actionable error message for a failed mode connection."""
        if mode == "interactive":
            return (
                f"ConnectAsExtension(0) failed ({exc}). For interactive mode, "
                "OpticStudio must be OPEN and put into Interactive Extension mode: "
                "Programming tab -> Interactive Extension -> press the button so it "
                "shows it is listening, then retry."
            )
        return (
            f"CreateNewApplication() failed ({exc}). Headless/standalone mode "
            "requires a ZOS-API-capable license (Premium/Enterprise/ZOS-API). "
            "Verify the license and that no conflicting instance is running."
        )

    def disconnect(self) -> None:
        """Disconnect from Zemax OpticStudio and release references."""
        if self._application is not None:
            self._logger.info("Disconnecting from Zemax OpticStudio")
            try:
                if self._primary_system is not None:
                    self._primary_system.Close(False)
            except Exception as exc:  # noqa: BLE001 - CLR remoting exceptions vary
                self._logger.warning(
                    "Error closing primary system",
                    error=str(exc),
                    error_type=type(exc).__name__,
                )
            try:
                # Only standalone applications own the process and should be
                # closed. Closing an extension would kill the user's GUI session.
                if (
                    self._connection_mode == "standalone"
                    and hasattr(self._application, "CloseApplication")
                ):
                    self._application.CloseApplication()
            except Exception as exc:  # noqa: BLE001 - CLR remoting exceptions vary
                self._logger.warning(
                    "Error closing application",
                    error=str(exc),
                    error_type=type(exc).__name__,
                )
            finally:
                self._application = None
                self._primary_system = None
                self._logger.info("Disconnected from Zemax OpticStudio")
        else:
            self._logger.debug("Already disconnected")

    # ------------------------------------------------------------------ #
    # System helpers
    # ------------------------------------------------------------------ #
    def new_system(self) -> Any:
        """Create a new empty optical system on the primary system.

        Returns:
            The primary optical system interface (after New()).

        Raises:
            ZemaxConnectionError: If not connected.
        """
        if not self.is_connected:
            raise ZemaxConnectionError("Not connected to Zemax OpticStudio")
        self._primary_system.New(False)
        self._logger.info("Created new optical system")
        return self._primary_system

    def open_system(self, path: str) -> Any:
        """Open an existing ``.zmx`` / ``.zos`` file.

        Args:
            path: Path to the lens file.

        Raises:
            ZemaxConnectionError: If not connected.
        """
        if not self.is_connected:
            raise ZemaxConnectionError("Not connected to Zemax OpticStudio")
        self._primary_system.LoadFile(os.path.normpath(path), False)
        self._logger.info("Opened optical system", path=path)
        return self._primary_system

    def save_system(self, path: str) -> None:
        """Save the current system to ``path`` (SaveAs).

        Raises:
            ZemaxConnectionError: If not connected.
        """
        if not self.is_connected:
            raise ZemaxConnectionError("Not connected to Zemax OpticStudio")
        self._primary_system.SaveAs(os.path.normpath(path))
        self._logger.info("Saved optical system", path=path)

    def close_system(self) -> None:
        """Close the current system without saving.

        Raises:
            ZemaxConnectionError: If not connected.
        """
        if not self.is_connected:
            raise ZemaxConnectionError("Not connected to Zemax OpticStudio")
        self._primary_system.Close(False)
        self._logger.info("Closed optical system")
