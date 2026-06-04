"""Glass catalog and material model operations for Zemax optical systems."""

from __future__ import annotations

from typing import TYPE_CHECKING

from opticcopilot.core.logging_config import get_logger
from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.surfaces import _get_surface
from opticcopilot.zemax.utils import _unwrap_system

if TYPE_CHECKING:
    from opticcopilot.core.protocols import ZemaxSystemProtocol

logger = get_logger(__name__)


def add_material_catalog(system: ZemaxSystemProtocol, catalog_name: str) -> None:
    """Add a glass catalog to the optical system.

    Registers a built-in Zemax glass catalog (e.g. ``SCHOTT``, ``OHARA``, ``SUMITA``)
    with the system so its glasses are available for material assignment.

    Args:
        system: Optical system interface (or connection wrapper).
        catalog_name: Name of the glass catalog to add.

    Raises:
        ZemaxSystemError: If the catalog cannot be added.
    """
    sys = _unwrap_system(system)
    try:
        _material_catalogs(sys).AddCatalog(catalog_name)
        logger.info("Added material catalog", catalog=catalog_name)
    except Exception as exc:
        logger.error("Failed to add material catalog", catalog=catalog_name, error=str(exc))
        raise ZemaxSystemError(f"Failed to add material catalog '{catalog_name}': {exc}") from exc


COMMON_GLASS_CATALOGS = (
    "SCHOTT", "OHARA", "CDGM", "HOYA", "SUMITA", "HIKARI", "NIKON",
    "CORNING", "INFRARED", "MISC",
)


def ensure_common_glass_catalogs(system: ZemaxSystemProtocol) -> list[str]:
    """Ensure all common glass catalogs are loaded, returning newly added ones."""
    try:
        existing = set(c.upper() for c in get_glass_catalogs(system))
    except Exception:
        existing = set()
    added: list[str] = []
    for catalog in COMMON_GLASS_CATALOGS:
        if catalog.upper() not in existing:
            try:
                add_material_catalog(system, catalog)
                added.append(catalog)
            except Exception:
                pass  # catalog may not be installed on this machine
    if added:
        logger.info("Auto-loaded glass catalogs", catalogs=added)
    return added


def get_glass_catalogs(system: ZemaxSystemProtocol) -> list[str]:
    """List available glass catalogs in the optical system.

    Args:
        system: Optical system interface (or connection wrapper).

    Returns:
        List of catalog names currently registered with the system.

    Raises:
        ZemaxSystemError: If the catalogs cannot be retrieved.
    """
    sys = _unwrap_system(system)
    try:
        catalogs = _material_catalogs(sys)
        result = [str(catalogs.Item(i)) for i in range(catalogs.NumberOfCatalogs)]
        logger.debug("Retrieved glass catalogs", catalogs=result)
        return result
    except Exception as exc:
        logger.error("Failed to get glass catalogs", error=str(exc))
        raise ZemaxSystemError(f"Failed to retrieve glass catalogs: {exc}") from exc


def _material_catalogs(system: object) -> object:
    """Return the ZOS-API material catalog collection for common API variants."""
    explicit_attrs = getattr(system, "__dict__", {})
    if "MaterialCatalogs" in explicit_attrs:
        return explicit_attrs["MaterialCatalogs"]
    if "MaterialsCatalogs" in explicit_attrs:
        return explicit_attrs["MaterialsCatalogs"]
    system_data = getattr(system, "SystemData", None)
    if system_data is not None and hasattr(system_data, "MaterialCatalogs"):
        return system_data.MaterialCatalogs
    if hasattr(system, "MaterialCatalogs"):
        return system.MaterialCatalogs
    if hasattr(system, "MaterialsCatalogs"):
        return system.MaterialsCatalogs
    raise ZemaxSystemError("ZOS-API material catalog collection is unavailable.")


def set_glass(
    system: ZemaxSystemProtocol, surface_position: int, glass_name: str, catalog: str | None = None
) -> None:
    """Set the glass material for a surface. Delegates to surfaces.set_glass().

    Kept for backward compatibility. Use surfaces.set_glass() directly for new code.

    Args:
        system: Optical system interface (or connection wrapper).
        surface_position: Zero-based surface index.
        glass_name: Glass name (e.g. ``N-BK7``, ``SF11``).
        catalog: Optional catalog name. If ``None``, uses the default catalog.

    Raises:
        ZemaxSystemError: If the surface position is invalid or assignment fails.
    """
    from opticcopilot.zemax.surfaces import set_glass as _set_glass
    _set_glass(system, surface_position, glass_name, catalog=catalog)


def set_material_model(
    system: ZemaxSystemProtocol,
    surface_position: int,
    refractive_index: float,
    abbe_number: float = 0,
) -> None:
    """Use a model glass (Sellmeier or pre-defined) for a surface.

    Sets a surface to use a model glass defined by refractive index and Abbe number.
    This is useful for approximate materials or optimization without fixed glass types.

    Args:
        system: Optical system interface (or connection wrapper).
        surface_position: Zero-based surface index.
        refractive_index: Refractive index (nd or d-line, e.g. 1.517).
        abbe_number: Abbe number (Vd). Defaults to 0 (no dispersion data).

    Raises:
        ZemaxSystemError: If the surface position is invalid or model assignment fails.
    """
    if refractive_index <= 0:
        raise ZemaxSystemError(
            f"Invalid refractive index: {refractive_index}. Must be positive."
        )

    sys = _unwrap_system(system)
    try:
        surf = _get_surface(sys, surface_position)
        # Use "MODEL" special material which accepts nd/Vd parameters
        surf.MaterialCell.Material = "MODEL"
        # Set the refractive index on the model glass parameters
        surf.MaterialCell.RefractiveIndex = refractive_index
        if abbe_number != 0:
            surf.MaterialCell.AbbeNumber = abbe_number
        logger.info(
            "Set material model",
            position=surface_position,
            refractive_index=refractive_index,
            abbe_number=abbe_number,
        )
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error(
            "Failed to set material model",
            position=surface_position,
            refractive_index=refractive_index,
            abbe_number=abbe_number,
            error=str(exc),
        )
        raise ZemaxSystemError(
            f"Failed to set material model at position {surface_position}: {exc}"
        ) from exc
