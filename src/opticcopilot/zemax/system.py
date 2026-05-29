"""System-level operations for Zemax optical systems."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from opticcopilot.core.logging_config import get_logger
from opticcopilot.zemax.enums import ApertureType
from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.utils import _unwrap_system

if TYPE_CHECKING:
    from opticcopilot.core.protocols import ZemaxSystemProtocol

logger = get_logger(__name__)

_VALID_UNITS = {"mm", "cm", "inches", "meters"}


def new_system(system: ZemaxSystemProtocol, save_path: str | None = None) -> None:
    """Create a new optical system via ZOS-API.

    Args:
        system: Optical system interface (or connection wrapper).
        save_path: Optional path to save the new system immediately.
    """
    sys = _unwrap_system(system)
    sys.New(False)
    if save_path:
        sys.SaveAs(save_path)
    logger.info("Created new optical system", save_path=save_path)


def set_material_catalog(system: ZemaxSystemProtocol, catalog_name: str = "SCHOTT") -> None:
    """Add a material catalog to the system.

    Args:
        system: Optical system interface.
        catalog_name: Glass catalog name (default: "SCHOTT").
    """
    sys = _unwrap_system(system)
    sys.SystemData.MaterialCatalogs.AddCatalog(catalog_name)
    logger.info("Added material catalog", catalog=catalog_name)


def set_wavelength_preset(system: ZemaxSystemProtocol, preset: str = "d_0p587") -> None:
    """Select a wavelength preset (e.g. 'd_0p587', 'FdC', 'visible')."""
    sys = _unwrap_system(system)
    try:
        import ZOSAPI  # type: ignore[import-not-found]
        preset_map = {
            "d_0p587": ZOSAPI.SystemData.WavelengthPreset.d_0p587,
            "FdC": ZOSAPI.SystemData.WavelengthPreset.FdC_visible,
            "visible": ZOSAPI.SystemData.WavelengthPreset.FdC_visible,
        }
        zos_preset = preset_map.get(preset, ZOSAPI.SystemData.WavelengthPreset.d_0p587)
        sys.SystemData.Wavelengths.SelectWavelengthPreset(zos_preset)
    except ImportError:
        logger.warning("ZOS-API not available, skipping wavelength preset")

def get_system_data(system: ZemaxSystemProtocol) -> dict[str, Any]:
    """Return a summary of system data.

    Args:
        system: Optical system interface (or connection wrapper).

    Returns:
        Dictionary with aperture, fields, and wavelengths summaries.

    Raises:
        ZemaxSystemError: If system data cannot be read.
    """
    sys = _unwrap_system(system)
    try:
        data = sys.SystemData
        aperture = data.Aperture
        fields = data.Fields
        wavelengths = data.Wavelengths

        result = {
            "aperture": {
                "type": str(aperture.Type),
                "value": float(aperture.ApertureValue),
            },
            "fields": {
                "number_of_fields": int(fields.NumberOfFields),
                "field_type": str(fields.GetFieldType()),
            },
            "wavelengths": {
                "number_of_wavelengths": int(wavelengths.NumberOfWavelengths),
                "primary_wavelength": float(wavelengths.GetWavelength(0).Wavelength)
                if wavelengths.NumberOfWavelengths > 0
                else 0.0,
            },
        }
        logger.info("Retrieved system data")
        return result
    except Exception as exc:
        logger.error("Failed to get system data", error=str(exc))
        raise ZemaxSystemError(f"Failed to get system data: {exc}") from exc


def set_aperture(system: ZemaxSystemProtocol, type: ApertureType, value: float) -> None:
    """Set the system aperture type and value.

    Args:
        system: Optical system interface (or connection wrapper).
        type: Aperture type enum.
        value: Aperture value (e.g. pupil diameter in mm).

    Raises:
        ZemaxSystemError: If the aperture cannot be set.
    """
    sys = _unwrap_system(system)
    try:
        aperture = sys.SystemData.Aperture
        aperture.Type = type.value
        aperture.ApertureValue = value
        logger.info("Set aperture", type=type.value, value=value)
    except Exception as exc:
        logger.error("Failed to set aperture", type=type.value, value=value, error=str(exc))
        raise ZemaxSystemError(f"Failed to set aperture: {exc}") from exc


def set_system_title(system: ZemaxSystemProtocol, title: str) -> None:
    """Set the system title.

    Args:
        system: Optical system interface (or connection wrapper).
        title: New title string.

    Raises:
        ZemaxSystemError: If the title cannot be set.
    """
    sys = _unwrap_system(system)
    try:
        sys.SystemData.Title = title
        logger.info("Set system title", title=title)
    except Exception as exc:
        logger.error("Failed to set system title", title=title, error=str(exc))
        raise ZemaxSystemError(f"Failed to set system title: {exc}") from exc


def set_units(system: ZemaxSystemProtocol, units: str) -> None:
    """Set the system units.

    Args:
        system: Optical system interface (or connection wrapper).
        units: One of ``mm``, ``cm``, ``inches``, ``meters``.

    Raises:
        ZemaxSystemError: If the units are invalid or cannot be set.
    """
    normalized = units.lower()
    if normalized not in _VALID_UNITS:
        raise ZemaxSystemError(
            f"Invalid units: {units}. Must be one of {_VALID_UNITS}"
        )

    sys = _unwrap_system(system)
    try:
        # Attempt to map to real ZOS-API enum on Windows; fall back to string.
        zemax_units: Any = _resolve_zemax_units(normalized)
        sys.SystemData.Units = zemax_units
        logger.info("Set units", units=units)
    except Exception as exc:
        logger.error("Failed to set units", units=units, error=str(exc))
        raise ZemaxSystemError(f"Failed to set units: {exc}") from exc


def _resolve_zemax_units(units: str) -> Any:
    """Return the ZOS-API ZemaxUnits enum value if available, else a string."""
    try:
        import ZOSAPI  # type: ignore[import-not-found]

        mapping = {
            "mm": ZOSAPI.SystemData.ZemaxUnits.MM,
            "cm": ZOSAPI.SystemData.ZemaxUnits.CM,
            "inches": ZOSAPI.SystemData.ZemaxUnits.Inches,
            "meters": ZOSAPI.SystemData.ZemaxUnits.Meters,
        }
        return mapping[units]
    except Exception:
        return units.capitalize()
