"""Wavelength configuration for Zemax optical systems."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from opticcopilot.core.logging_config import get_logger
from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.utils import _unwrap_system

if TYPE_CHECKING:
    from opticcopilot.core.protocols import ZemaxSystemProtocol

logger = get_logger(__name__)

_WAVELENGTH_PRESETS: dict[str, list[float]] = {
    "d-line": [0.58756180],
    "f-line": [0.48613270],
    "c-line": [0.65627250],
}


def set_wavelengths(system: ZemaxSystemProtocol, wavelengths: list[float]) -> None:
    """Replace all wavelengths with the given list (values in micrometers).

    Args:
        system: Optical system interface (or connection wrapper).
        wavelengths: List of wavelength values in µm.

    Raises:
        ZemaxSystemError: If wavelengths cannot be set.
    """
    if not wavelengths:
        raise ZemaxSystemError("wavelengths list cannot be empty")

    sys = _unwrap_system(system)
    try:
        wl_data = sys.SystemData.Wavelengths
        while int(wl_data.NumberOfWavelengths) > 1:
            wl_data.RemoveWavelength(int(wl_data.NumberOfWavelengths))

        first = wl_data.GetWavelength(1)
        first.Wavelength = float(wavelengths[0])
        first.Weight = 1.0
        for wl in wavelengths[1:]:
            wl_data.AddWavelength(float(wl), 1.0)
        logger.info("Set wavelengths", count=len(wavelengths))
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error("Failed to set wavelengths", error=str(exc))
        raise ZemaxSystemError(f"Failed to set wavelengths: {exc}") from exc


def set_wavelength_preset(system: ZemaxSystemProtocol, preset: str) -> None:
    """Load a predefined wavelength preset.

    Supported presets: ``d-line``, ``F-line``, ``C-line``.

    Args:
        system: Optical system interface (or connection wrapper).
        preset: Preset name (case-insensitive).

    Raises:
        ZemaxSystemError: If the preset is unknown.
    """
    normalized = preset.lower()
    if normalized not in _WAVELENGTH_PRESETS:
        raise ZemaxSystemError(
            f"Unknown wavelength preset: {preset}. "
            f"Supported: {list(_WAVELENGTH_PRESETS.keys())}"
        )
    set_wavelengths(system, _WAVELENGTH_PRESETS[normalized])
    logger.info("Set wavelength preset", preset=preset)


def add_wavelength(system: ZemaxSystemProtocol, wavelength: float, weight: float = 1.0) -> None:
    """Append a wavelength to the system.

    Args:
        system: Optical system interface (or connection wrapper).
        wavelength: Wavelength value in µm.
        weight: Relative weight (default 1.0).

    Raises:
        ZemaxSystemError: If the wavelength cannot be added.
    """
    sys = _unwrap_system(system)
    try:
        wl_data = sys.SystemData.Wavelengths
        if hasattr(wl_data, "AddWavelength"):
            wl_data.AddWavelength(float(wavelength), float(weight))
        else:
            idx = int(wl_data.NumberOfWavelengths)
            wl_data.NumberOfWavelengths = idx + 1
            w = wl_data.GetWavelength(idx)
            w.Wavelength = wavelength
            w.Weight = weight
        logger.info("Added wavelength", wavelength=wavelength, weight=weight)
    except Exception as exc:
        logger.error("Failed to add wavelength", wavelength=wavelength, error=str(exc))
        raise ZemaxSystemError(f"Failed to add wavelength: {exc}") from exc
