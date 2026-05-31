"""ZOS-API enum wrappers with fallback values for cross-platform use.

When ZOS-API is available (Windows with pythonnet), enums attempt to map
to the real .NET enum values. On Linux or without Zemax, they fall back to
human-readable string values so code and tests can still run.
"""

from __future__ import annotations

import enum
import sys
from typing import Any

if sys.version_info >= (3, 11):
    StrEnum = enum.StrEnum
else:
    class StrEnum(str, enum.Enum):
        """Backport of enum.StrEnum for Python < 3.11."""

from opticcopilot.core.logging_config import get_logger

logger = get_logger(__name__)


def _try_get_zosapi_enum(name: str) -> Any | None:
    """Attempt to import a ZOS-API enum class via pythonnet.

    Args:
        name: Fully-qualified enum name (e.g. ``ZOSAPI.Analysis.AnalysisID``).

    Returns:
        The .NET enum class, or ``None`` if unavailable.
    """
    if sys.platform != "win32":
        return None
    try:
        import clr  # type: ignore[import-not-found]  # noqa: F401
        import ZOSAPI  # type: ignore[import-not-found]

        parts = name.split(".")
        obj: Any = ZOSAPI
        for part in parts[1:]:
            obj = getattr(obj, part)
        return obj
    except Exception:
        return None


class AnalysisType(StrEnum):
    """ZOS-API analysis types.

    Maps to ``ZOSAPI.Analysis.AnalysisID`` when available.
    """

    FFT_MTF = "FFT_MTF"
    Spot_Diagram = "Spot_Diagram"
    Ray_Fan = "Ray_Fan"
    Field_Curvature = "Field_Curvature"
    Distortion = "Distortion"
    Wavefront = "Wavefront"
    Seidel = "Seidel"
    Relative_Illumination = "Relative_Illumination"


class ApertureType(StrEnum):
    """ZOS-API aperture types.

    Maps to ``ZOSAPI.SystemData.ApertureType`` when available.
    """

    FloatByStopSize = "FloatByStopSize"
    EntrancePupilDiameter = "EntrancePupilDiameter"
    FloatByObjectSpaceNA = "FloatByObjectSpaceNA"
    FloatByImageSpaceFNumber = "FloatByImageSpaceFNumber"
    ParaxialWorkingFNum = "ParaxialWorkingFNum"
    ObjectConeAngle = "ObjectConeAngle"
    ObjectSpaceNA = "ObjectSpaceNA"


class OptimizationAlgorithm(StrEnum):
    """ZOS-API optimization algorithms.

    Maps to ``ZOSAPI.Tools.Optimization.OptimizationAlgorithm`` when available.
    """

    DampedLeastSquares = "DampedLeastSquares"
    OrthogonalDescent = "OrthogonalDescent"


# Attempt to sync enum values with real ZOS-API enums on Windows.
# This is best-effort; if ZOS-API is not loaded yet, fallbacks remain.
_ZOSAPI_ENUM_MAP: dict[type[StrEnum], str] = {
    AnalysisType: "Analysis.AnalysisID",
    ApertureType: "SystemData.ApertureType",
    OptimizationAlgorithm: "Tools.Optimization.OptimizationAlgorithm",
}


def _sync_enum_values() -> None:
    """Overwrite StrEnum values with actual ZOS-API enum member names.

    Called once at module load on Windows.  If ZOS-API DLLs have not been
    referenced yet, the call is a no-op and fallback strings are kept.
    """
    for enum_cls, zosapi_path in _ZOSAPI_ENUM_MAP.items():
        zosapi_enum = _try_get_zosapi_enum(zosapi_path)
        if zosapi_enum is None:
            continue
        try:
            for member in enum_cls:
                # Map by matching the member name to the .NET enum name
                dotnet_value = getattr(zosapi_enum, member.name, None)
                if dotnet_value is not None:
                    # Re-assign the enum value to the string representation
                    # of the .NET enum member.  StrEnum stores strings.
                    enum_cls._value2member_map_.pop(member.value, None)
                    object.__setattr__(member, "_value_", str(dotnet_value))
                    enum_cls._value2member_map_[member.value] = member
        except Exception as exc:
            logger.debug(
                "Failed to sync enum values with ZOS-API",
                enum=enum_cls.__name__,
                error=str(exc),
            )


# Best-effort sync on module import (safe on Linux because _try_get_zosapi_enum
# returns None immediately when sys.platform != "win32").
_sync_enum_values()
