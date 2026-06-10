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
    from opticcopilot.zemax.wavelengths import set_wavelengths

    normalized = str(preset or "d_0p587").strip().lower().replace("_", "-")
    preset_wavelengths = {
        "d-0p587": [0.58756180],
        "d-line": [0.58756180],
        "d": [0.58756180],
        "fdc": [0.48613270, 0.58756180, 0.65627250],
        "fdc-visible": [0.48613270, 0.58756180, 0.65627250],
        "visible": [0.48613270, 0.58756180, 0.65627250],
    }
    wavelengths = preset_wavelengths.get(normalized)
    if wavelengths is None:
        raise ZemaxSystemError(
            f"Unknown wavelength preset: {preset}. Supported: {sorted(preset_wavelengths)}"
        )
    set_wavelengths(system, wavelengths)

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

        aperture_type = getattr(aperture, "ApertureType", getattr(aperture, "Type", ""))
        result = {
            "aperture": {
                "type": str(aperture_type),
                "value": float(aperture.ApertureValue),
            },
            "fields": {
                "number_of_fields": int(fields.NumberOfFields),
                "field_type": str(fields.GetFieldType()),
            },
            "wavelengths": {
                "number_of_wavelengths": int(wavelengths.NumberOfWavelengths),
                "primary_wavelength": float(wavelengths.GetWavelength(1).Wavelength)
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
        aperture_enum = _resolve_aperture_type(type.value)
        if hasattr(aperture, "ApertureType"):
            aperture.ApertureType = aperture_enum
        else:
            aperture.Type = aperture_enum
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
        data = sys.SystemData
        title_notes = getattr(data, "TitleNotes", None)
        if title_notes is not None and hasattr(title_notes, "Title"):
            title_notes.Title = title
        else:
            data.Title = title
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
        zemax_units: Any = _resolve_zemax_units(normalized)
        units_data = sys.SystemData.Units
        if hasattr(units_data, "LensUnits"):
            units_data.LensUnits = zemax_units
        else:
            sys.SystemData.Units = zemax_units
        logger.info("Set units", units=units)
    except Exception as exc:
        logger.error("Failed to set units", units=units, error=str(exc))
        raise ZemaxSystemError(f"Failed to set units: {exc}") from exc


def _resolve_zemax_units(units: str) -> Any:
    """Return the ZOS-API ZemaxUnits enum value if available, else a string."""
    try:
        import ZOSAPI  # type: ignore[import-not-found]

        enum_cls = getattr(ZOSAPI.SystemData, "ZemaxUnits", None)
        if enum_cls is None:
            system_units = getattr(ZOSAPI.SystemData, "ZemaxSystemUnits", None)
            if system_units is not None:
                enum_cls = system_units
        if enum_cls is None:
            enum_cls = getattr(ZOSAPI.SystemData, "ZemaxSystemUnits")
        mapping = {
            "mm": _enum_member(enum_cls, "MM", "Millimeters", fallback=0),
            "cm": _enum_member(enum_cls, "CM", "Centimeters", fallback=1),
            "inches": _enum_member(enum_cls, "Inches", fallback=2),
            "meters": _enum_member(enum_cls, "Meters", fallback=3),
        }
        return mapping[units]
    except Exception:
        return units.capitalize()


def _resolve_aperture_type(aperture_type: str) -> Any:
    """Return the real ZOS-API aperture enum value if available."""
    try:
        import ZOSAPI  # type: ignore[import-not-found]

        enum_cls = getattr(ZOSAPI.SystemData, "ZemaxApertureType", None) or getattr(
            ZOSAPI.SystemData, "ApertureType"
        )
        name_map = {
            "FloatByImageSpaceFNumber": "ImageSpaceFNum",
            "ImageSpaceFNumber": "ImageSpaceFNum",
            "FloatByObjectSpaceNA": "ObjectSpaceNA",
            "ParaxialWorkingFNumber": "ParaxialWorkingFNum",
        }
        enum_name = name_map.get(aperture_type, aperture_type)
        return getattr(enum_cls, enum_name)
    except Exception:
        return aperture_type


def _enum_member(enum_cls: Any, *names: str, fallback: Any) -> Any:
    """Resolve an enum member by trying known names."""
    for name in names:
        if hasattr(enum_cls, name):
            return getattr(enum_cls, name)
    return fallback
