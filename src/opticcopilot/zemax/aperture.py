"""Aperture settings for Zemax optical systems."""

from __future__ import annotations

from typing import TYPE_CHECKING

from opticcopilot.core.logging_config import get_logger
from opticcopilot.zemax.enums import ApertureType
from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.system import set_aperture

if TYPE_CHECKING:
    from opticcopilot.core.protocols import ZemaxSystemProtocol

logger = get_logger(__name__)


def set_entrance_pupil_diameter(system: ZemaxSystemProtocol, value: float) -> None:
    """Set the entrance pupil diameter aperture.

    Args:
        system: Optical system interface (or connection wrapper).
        value: Pupil diameter in lens units.

    Raises:
        ZemaxSystemError: If the aperture cannot be set.
    """
    try:
        set_aperture(system, ApertureType.EntrancePupilDiameter, value)
        logger.info("Set entrance pupil diameter", value=value)
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error("Failed to set entrance pupil diameter", value=value, error=str(exc))
        raise ZemaxSystemError(f"Failed to set entrance pupil diameter: {exc}") from exc


def set_f_number(system: ZemaxSystemProtocol, value: float) -> None:
    """Set the F-number (image space) aperture.

    Args:
        system: Optical system interface (or connection wrapper).
        value: F-number value.

    Raises:
        ZemaxSystemError: If the aperture cannot be set.
    """
    try:
        set_aperture(system, ApertureType.FloatByImageSpaceFNumber, value)
        logger.info("Set F-number", value=value)
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error("Failed to set F-number", value=value, error=str(exc))
        raise ZemaxSystemError(f"Failed to set F-number: {exc}") from exc


def set_float_by_stop_size(system: ZemaxSystemProtocol) -> None:
    """Set the aperture to float by stop size (default mode).

    Args:
        system: Optical system interface (or connection wrapper).

    Raises:
        ZemaxSystemError: If the aperture cannot be set.
    """
    try:
        set_aperture(system, ApertureType.FloatByStopSize, 0.0)
        logger.info("Set float by stop size")
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error("Failed to set float by stop size", error=str(exc))
        raise ZemaxSystemError(f"Failed to set float by stop size: {exc}") from exc


def clear_aperture(system: ZemaxSystemProtocol) -> None:
    """Clear / reset the aperture to default (float by stop size).

    Args:
        system: Optical system interface (or connection wrapper).

    Raises:
        ZemaxSystemError: If the aperture cannot be cleared.
    """
    try:
        set_aperture(system, ApertureType.FloatByStopSize, 0.0)
        logger.info("Cleared aperture")
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error("Failed to clear aperture", error=str(exc))
        raise ZemaxSystemError(f"Failed to clear aperture: {exc}") from exc
