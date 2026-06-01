"""Surface manipulation for Zemax optical systems."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from opticcopilot.core.logging_config import get_logger
from opticcopilot.core.types import LensSurface
from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.utils import _unwrap_system

if TYPE_CHECKING:
    from opticcopilot.core.protocols import ZemaxSystemProtocol

logger = get_logger(__name__)

_VALID_PARAMS = {"radius", "thickness", "conic", "semi_diameter"}


def _get_surface(sys: Any, position: int) -> Any:
    """Return the surface at the given position, validating bounds."""
    lde = sys.LDE
    num = int(lde.NumberOfSurfaces)
    if position < 0 or position >= num:
        raise ZemaxSystemError(
            f"Invalid surface position: {position}. Must be between 0 and {num - 1}"
        )
    return lde.GetSurfaceAt(position)


def add_surface(system: ZemaxSystemProtocol, surface: LensSurface, position: int) -> None:
    """Insert a new surface and populate it from a ``LensSurface`` model.

    Args:
        system: Optical system interface (or connection wrapper).
        surface: Surface specification.
        position: Zero-based surface index where the surface is inserted.

    Raises:
        ZemaxSystemError: If the surface cannot be inserted.
    """
    sys = _unwrap_system(system)
    try:
        lde = sys.LDE
        lde.InsertNewSurfaceAt(position)
        surf = lde.GetSurfaceAt(position)
        surf.Radius = float(surface.curvature_radius)
        surf.Thickness = float(surface.thickness)
        surf.SemiDiameter = float(surface.semi_diameter)
        surf.Conic = float(surface.conic)
        surf.Material = surface.material
        surf.Comment = surface.comment
        logger.info(
            "Added surface",
            position=position,
            comment=surface.comment,
            material=surface.material,
        )
    except Exception as exc:
        logger.error("Failed to add surface", position=position, error=str(exc))
        raise ZemaxSystemError(f"Failed to add surface at position {position}: {exc}") from exc


def delete_surface(system: ZemaxSystemProtocol, position: int) -> None:
    """Delete the surface at the given position.

    Args:
        system: Optical system interface (or connection wrapper).
        position: Zero-based surface index.

    Raises:
        ZemaxSystemError: If the position is invalid or deletion fails.
    """
    sys = _unwrap_system(system)
    try:
        lde = sys.LDE
        num = int(lde.NumberOfSurfaces)
        if position < 0 or position >= num:
            raise ZemaxSystemError(
                f"Invalid surface position: {position}. Must be between 0 and {num - 1}"
            )
        if hasattr(lde, "RemoveSurfaceAt"):
            lde.RemoveSurfaceAt(position)
        elif hasattr(lde, "DeleteSurfaceAt"):
            lde.DeleteSurfaceAt(position)
        else:
            lde.DeleteRowAt(position)
        logger.info("Deleted surface", position=position)
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error("Failed to delete surface", position=position, error=str(exc))
        raise ZemaxSystemError(f"Failed to delete surface at position {position}: {exc}") from exc


def set_radius(system: ZemaxSystemProtocol, position: int, radius: float) -> None:
    """Set the radius of curvature for a surface.

    Args:
        system: Optical system interface (or connection wrapper).
        position: Zero-based surface index.
        radius: Radius value in lens units (0 for plane).

    Raises:
        ZemaxSystemError: If the position is invalid or update fails.
    """
    sys = _unwrap_system(system)
    try:
        surf = _get_surface(sys, position)
        surf.Radius = radius
        logger.info("Set radius", position=position, radius=radius)
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error("Failed to set radius", position=position, radius=radius, error=str(exc))
        raise ZemaxSystemError(f"Failed to set radius at position {position}: {exc}") from exc


def set_thickness(system: ZemaxSystemProtocol, position: int, thickness: float) -> None:
    """Set the thickness for a surface.

    Args:
        system: Optical system interface (or connection wrapper).
        position: Zero-based surface index.
        thickness: Thickness value in lens units.

    Raises:
        ZemaxSystemError: If the position is invalid or update fails.
    """
    sys = _unwrap_system(system)
    try:
        surf = _get_surface(sys, position)
        surf.Thickness = thickness
        logger.info("Set thickness", position=position, thickness=thickness)
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error(
            "Failed to set thickness",
            position=position,
            thickness=thickness,
            error=str(exc),
        )
        raise ZemaxSystemError(f"Failed to set thickness at position {position}: {exc}") from exc


def set_glass(
    system: ZemaxSystemProtocol, position: int, glass_name: str, catalog: str | None = None
) -> None:
    """Set the glass material for a surface.

    Args:
        system: Optical system interface (or connection wrapper).
        position: Zero-based surface index.
        glass_name: Glass catalog name (e.g. ``N-BK7``).
        catalog: Optional catalog name. If provided, formats as ``CATALOG::GLASS``.

    Raises:
        ZemaxSystemError: If the position is invalid or update fails.
    """
    sys = _unwrap_system(system)
    try:
        surf = _get_surface(sys, position)
        if catalog:
            surf.Material = f"{catalog}::{glass_name}"
        else:
            surf.Material = glass_name
        logger.info("Set glass", position=position, glass=glass_name, catalog=catalog)
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error(
            "Failed to set glass",
            position=position,
            glass=glass_name,
            catalog=catalog,
            error=str(exc),
        )
        raise ZemaxSystemError(f"Failed to set glass at position {position}: {exc}") from exc


def set_surface_glass(
    system: ZemaxSystemProtocol, position: int, glass_name: str, catalog: str | None = None
) -> None:
    """Set the glass material for a surface.

    Args:
        system: Optical system interface (or connection wrapper).
        position: Zero-based surface index.
        glass_name: Glass catalog name (e.g. ``N-BK7``).
        catalog: Optional catalog name. If provided, formats as ``CATALOG::GLASS``.

    Raises:
        ZemaxSystemError: If the position is invalid or update fails.
    """
    set_glass(system, position, glass_name, catalog=catalog)


def set_mirror(system: ZemaxSystemProtocol, position: int) -> dict[str, Any]:
    """Set a sequential surface to Zemax's real reflective mirror material.

    OpticStudio v242 exposes mirror behavior in the LDE by setting the surface
    material to ``MIRROR``. The API does not expose an ``IsReflective`` property
    on standard sequential surfaces, so readback verification uses the material
    field itself.
    """
    sys = _unwrap_system(system)
    try:
        surf = _get_surface(sys, position)
        surf.Material = "MIRROR"
        if hasattr(sys, "UpdateStatus"):
            sys.UpdateStatus()
        material = str(getattr(surf, "Material", "") or "").strip()
        if material.upper() != "MIRROR":
            raise ZemaxSystemError(
                f"Mirror material readback failed at surface {position}: {material!r}"
            )
        evidence = {
            "surface": position,
            "material": material,
            "reflective_semantics": "Material=MIRROR",
        }
        logger.info("Set mirror surface", **evidence)
        return evidence
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error("Failed to set mirror", position=position, error=str(exc))
        raise ZemaxSystemError(f"Failed to set mirror at position {position}: {exc}") from exc


def set_semi_diameter(system: ZemaxSystemProtocol, position: int, value: float) -> None:
    """Set the semi-diameter for a surface.

    Args:
        system: Optical system interface (or connection wrapper).
        position: Zero-based surface index.
        value: Semi-diameter value in lens units.

    Raises:
        ZemaxSystemError: If the position is invalid or update fails.
    """
    sys = _unwrap_system(system)
    try:
        surf = _get_surface(sys, position)
        surf.SemiDiameter = value
        logger.info("Set semi-diameter", position=position, value=value)
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error(
            "Failed to set semi-diameter",
            position=position,
            value=value,
            error=str(exc),
        )
        raise ZemaxSystemError(
            f"Failed to set semi-diameter at position {position}: {exc}"
        ) from exc


def set_conic(system: ZemaxSystemProtocol, position: int, value: float) -> None:
    """Set the conic constant for a surface.

    Args:
        system: Optical system interface (or connection wrapper).
        position: Zero-based surface index.
        value: Conic constant (0 = sphere, -1 = paraboloid, etc.).

    Raises:
        ZemaxSystemError: If the position is invalid or update fails.
    """
    sys = _unwrap_system(system)
    try:
        surf = _get_surface(sys, position)
        surf.Conic = value
        logger.info("Set conic", position=position, value=value)
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error("Failed to set conic", position=position, value=value, error=str(exc))
        raise ZemaxSystemError(f"Failed to set conic at position {position}: {exc}") from exc


def set_variable(system: ZemaxSystemProtocol, position: int, param: str) -> None:
    """Mark a surface parameter as variable for optimization.

    Args:
        system: Optical system interface (or connection wrapper).
        position: Zero-based surface index.
        param: Parameter name (``radius``, ``thickness``, ``conic``, ``semi_diameter``).

    Raises:
        ZemaxSystemError: If the position or parameter name is invalid.
    """
    normalized = param.lower()
    if normalized not in _VALID_PARAMS:
        raise ZemaxSystemError(
            f"Invalid parameter: {param}. Must be one of {_VALID_PARAMS}"
        )

    sys = _unwrap_system(system)
    try:
        surf = _get_surface(sys, position)
        cell_name = _CELL_MAP.get(normalized, _PARAM_ATTR_MAP[normalized] + "Cell")
        cell = getattr(surf, cell_name)
        cell.MakeSolveVariable()
        logger.info("Set variable", position=position, param=param)
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error("Failed to set variable", position=position, param=param, error=str(exc))
        raise ZemaxSystemError(f"Failed to set variable at position {position}: {exc}") from exc


def configure_optimization_variables(
    system: ZemaxSystemProtocol,
    lens_form: str = "",
    allow_air_gap_thickness: bool = False,
) -> list[dict[str, Any]]:
    """Set a protected, form-aware variable set for real Zemax optimization.

    Radii on real refracting interfaces are varied. Object, stop, image, and
    final image-space thickness are protected. Thickness variables are opt-in
    and limited to internal air gaps so the system does not collapse.
    """
    sys = _unwrap_system(system)
    applied: list[dict[str, Any]] = []
    try:
        lde = sys.LDE
        n_surf = int(lde.NumberOfSurfaces)
    except Exception as exc:
        raise ZemaxSystemError(f"Cannot configure variables: {exc}") from exc

    last_real_surface = max(1, n_surf - 2)
    normalized_form = lens_form.strip().lower().replace("-", "_").replace(" ", "_")
    use_air_gap_thickness = allow_air_gap_thickness and normalized_form in {
        "cooke_triplet",
        "triplet",
        "double_gauss",
        "telephoto",
    }

    for i in range(1, n_surf - 1):
        surf = lde.GetSurfaceAt(i)
        if bool(getattr(surf, "IsStop", False)):
            continue

        try:
            radius = float(getattr(surf, "Radius", 0.0))
        except Exception:
            radius = 0.0
        if math.isfinite(radius) and radius != 0.0:
            set_variable(sys, i, "radius")
            applied.append({"surface": i, "param": "radius"})

        if not use_air_gap_thickness or i >= last_real_surface:
            continue
        material = str(getattr(surf, "Material", "") or "").strip()
        if material:
            continue
        try:
            thickness = float(getattr(surf, "Thickness", 0.0))
        except Exception:
            continue
        if 0.05 < thickness < 1000.0:
            set_variable(sys, i, "thickness")
            applied.append({"surface": i, "param": "thickness"})

    if not applied:
        raise ZemaxSystemError("No safe optimization variables were configured")
    logger.info("Configured protected optimization variables", variables=applied)
    return applied


_PARAM_ATTR_MAP: dict[str, str] = {
    "radius": "Radius",
    "thickness": "Thickness",
    "conic": "Conic",
    "semi_diameter": "SemiDiameter",
}

_CELL_MAP: dict[str, str] = {
    "radius": "RadiusCell",
    "thickness": "ThicknessCell",
    "conic": "ConicCell",
    "semi_diameter": "SemiDiameterCell",
}


def insert_stop(system: ZemaxSystemProtocol, position: int) -> None:
    """Insert a new surface and designate it as the aperture stop.

    Args:
        system: Optical system interface (or connection wrapper).
        position: Zero-based surface index where the stop is inserted.

    Raises:
        ZemaxSystemError: If the stop cannot be inserted.
    """
    sys = _unwrap_system(system)
    try:
        lde = sys.LDE
        num = int(lde.NumberOfSurfaces)
        if 0 <= position < num:
            existing = lde.GetSurfaceAt(position)
            if bool(getattr(existing, "IsStop", False)):
                logger.info("Stop surface already present", position=position)
                return

        lde.InsertNewSurfaceAt(position)
        surf = lde.GetSurfaceAt(position)
        if hasattr(surf, "IsStop"):
            try:
                surf.IsStop = True
            except Exception as exc:
                raise ZemaxSystemError(
                    "Inserted a stop surface, but ZOS-API did not allow assigning "
                    "the stop flag on the new row"
                ) from exc
        logger.info("Inserted stop surface", position=position)
    except Exception as exc:
        logger.error("Failed to insert stop surface", position=position, error=str(exc))
        raise ZemaxSystemError(f"Failed to insert stop at position {position}: {exc}") from exc
