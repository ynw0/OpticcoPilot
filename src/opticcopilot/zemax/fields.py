"""Field data management for Zemax optical systems."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from opticcopilot.core.logging_config import get_logger
from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.utils import _unwrap_system

if TYPE_CHECKING:
    from opticcopilot.core.protocols import ZemaxSystemProtocol

logger = get_logger(__name__)

_VALID_FIELD_TYPES = {
    "Angle",
    "Object Height",
    "Parallax Image Height",
    "Real Image Height",
    "Theodolite Angle",
}


def set_fields(
    system: ZemaxSystemProtocol,
    field_type: str,
    fields: list[tuple[float, float, float]],
) -> None:
    """Replace all fields with the specified list.

    Args:
        system: Optical system interface (or connection wrapper).
        field_type: Field type string (e.g. ``Angle``, ``Object Height``).
        fields: List of ``(x, y, weight)`` tuples.

    Raises:
        ZemaxSystemError: If fields cannot be set.
    """
    if not fields:
        raise ZemaxSystemError("fields list cannot be empty")

    sys = _unwrap_system(system)
    try:
        field_data = sys.SystemData.Fields
        # Clear existing fields
        field_data.NumberOfFields = 0

        # Set field type
        resolved_type = _resolve_field_type(field_type)
        field_data.SetFieldType(resolved_type)

        # Add new fields
        field_data.NumberOfFields = len(fields)
        for i, (x, y, weight) in enumerate(fields):
            field = field_data.GetField(i)
            field.X = x
            field.Y = y
            field.Weight = weight

        logger.info("Set fields", count=len(fields), field_type=field_type)
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error("Failed to set fields", error=str(exc))
        raise ZemaxSystemError(f"Failed to set fields: {exc}") from exc


def make_equal_area_fields(system: ZemaxSystemProtocol, num_fields: int, max_angle: float) -> None:
    """Create equal-area field points along the Y axis.

    Field points are placed at radii that divide the circular field into
    equal-area annuli.

    Args:
        system: Optical system interface (or connection wrapper).
        num_fields: Number of field points (must be >= 1).
        max_angle: Maximum field angle in degrees.

    Raises:
        ZemaxSystemError: If parameters are invalid.
    """
    if num_fields < 1:
        raise ZemaxSystemError(f"num_fields must be >= 1, got {num_fields}")
    if max_angle <= 0:
        raise ZemaxSystemError(f"max_angle must be > 0, got {max_angle}")

    fields: list[tuple[float, float, float]] = []
    if num_fields == 1:
        fields = [(0.0, 0.0, 1.0)]
    else:
        for i in range(num_fields):
            # Equal-area spacing: y = max_angle * sqrt(i / (n - 1))
            y = max_angle * math.sqrt(i / (num_fields - 1))
            fields.append((0.0, y, 1.0))

    set_fields(system, "Angle", fields)
    logger.info("Created equal-area fields", num_fields=num_fields, max_angle=max_angle)


def clear_fields(system: ZemaxSystemProtocol) -> None:
    """Remove all fields from the system.

    Args:
        system: Optical system interface (or connection wrapper).

    Raises:
        ZemaxSystemError: If fields cannot be cleared.
    """
    sys = _unwrap_system(system)
    try:
        field_data = sys.SystemData.Fields
        field_data.NumberOfFields = 0
        logger.info("Cleared fields")
    except Exception as exc:
        logger.error("Failed to clear fields", error=str(exc))
        raise ZemaxSystemError(f"Failed to clear fields: {exc}") from exc


def _resolve_field_type(field_type: str) -> Any:
    """Return the ZOS-API FieldType enum value if available, else the string."""
    try:
        import ZOSAPI  # type: ignore[import-not-found]

        mapping = {
            "Angle": ZOSAPI.SystemData.FieldType.Angle,
            "Object Height": ZOSAPI.SystemData.FieldType.ObjectHeight,
            "Parallax Image Height": ZOSAPI.SystemData.FieldType.ParallaxImageHeight,
            "Real Image Height": ZOSAPI.SystemData.FieldType.RealImageHeight,
            "Theodolite Angle": ZOSAPI.SystemData.FieldType.TheodoliteAngle,
        }
        return mapping.get(field_type, field_type)
    except Exception:
        return field_type
