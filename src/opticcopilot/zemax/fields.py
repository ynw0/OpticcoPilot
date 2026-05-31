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
        resolved_type = _resolve_field_type(field_type)
        field_data.SetFieldType(resolved_type)
        _clear_fields(field_data)

        first = fields[0]
        if int(field_data.NumberOfFields) == 0:
            field_data.AddField(float(first[0]), float(first[1]), float(first[2]))
        else:
            field = field_data.GetField(1)
            field.X = float(first[0])
            field.Y = float(first[1])
            field.Weight = float(first[2])

        for x, y, weight in fields[1:]:
            field_data.AddField(float(x), float(y), float(weight))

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
        _clear_fields(field_data)
        logger.info("Cleared fields")
    except Exception as exc:
        logger.error("Failed to clear fields", error=str(exc))
        raise ZemaxSystemError(f"Failed to clear fields: {exc}") from exc


def _resolve_field_type(field_type: str) -> Any:
    """Return the ZOS-API FieldType enum value if available, else the string."""
    try:
        import ZOSAPI  # type: ignore[import-not-found]

        enum_cls = ZOSAPI.SystemData.FieldType
        mapping = {
            "Angle": getattr(enum_cls, "Angle", None),
            "Object Height": getattr(enum_cls, "ObjectHeight", None),
            "Parallax Image Height": getattr(enum_cls, "ParallaxImageHeight", None),
            "Real Image Height": getattr(enum_cls, "RealImageHeight", None),
            "Theodolite Angle": getattr(enum_cls, "TheodoliteAngle", None),
        }
        if mapping.get(field_type) is not None:
            return mapping[field_type]
        return mapping.get(field_type, field_type)
    except Exception:
        return field_type


def _clear_fields(field_data: Any) -> None:
    """Clear fields using the mutable ZOS-API editor methods."""
    if hasattr(field_data, "DeleteAllFields"):
        field_data.DeleteAllFields()
        return
    while int(field_data.NumberOfFields) > 0:
        if hasattr(field_data, "DeleteFieldAt"):
            field_data.DeleteFieldAt(int(field_data.NumberOfFields))
        elif hasattr(field_data, "RemoveField"):
            field_data.RemoveField(int(field_data.NumberOfFields))
        else:
            field_data.NumberOfFields = 0
            return
