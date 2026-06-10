"""Aperture settings for Zemax optical systems."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from opticcopilot.core.logging_config import get_logger
from opticcopilot.zemax.enums import ApertureType
from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.system import set_aperture
from opticcopilot.zemax.utils import _unwrap_system

if TYPE_CHECKING:
    from opticcopilot.core.protocols import ZemaxSystemProtocol

logger = get_logger(__name__)


_FINITE_CONJUGATE_FORMS = {
    "finite",
    "finite_conjugate",
    "microscope",
    "microscope_objective",
    "relay",
    "endoscope",
    "projection",
}


_APERTURE_ALIASES = {
    "epd": ApertureType.EntrancePupilDiameter,
    "entrance_pupil": ApertureType.EntrancePupilDiameter,
    "entrancepupildiameter": ApertureType.EntrancePupilDiameter,
    "entrance_pupil_diameter": ApertureType.EntrancePupilDiameter,
    "f_number": ApertureType.FloatByImageSpaceFNumber,
    "f-number": ApertureType.FloatByImageSpaceFNumber,
    "fnum": ApertureType.FloatByImageSpaceFNumber,
    "image_space_f_number": ApertureType.FloatByImageSpaceFNumber,
    "imagespacefnum": ApertureType.FloatByImageSpaceFNumber,
    "floatbyimagespacefnumber": ApertureType.FloatByImageSpaceFNumber,
    "working_f_number": ApertureType.ParaxialWorkingFNum,
    "working_fnum": ApertureType.ParaxialWorkingFNum,
    "paraxial_working_f_number": ApertureType.ParaxialWorkingFNum,
    "paraxialworkingfnum": ApertureType.ParaxialWorkingFNum,
    "object_na": ApertureType.ObjectSpaceNA,
    "object_space_na": ApertureType.ObjectSpaceNA,
    "objectspacena": ApertureType.ObjectSpaceNA,
    "floatbyobjectspacena": ApertureType.ObjectSpaceNA,
    "object_cone_angle": ApertureType.ObjectConeAngle,
    "objectconeangle": ApertureType.ObjectConeAngle,
}


def normalize_aperture_type(value: str | ApertureType) -> ApertureType:
    """Normalize user/API aperture aliases to project aperture enum values."""
    if isinstance(value, ApertureType):
        return value
    text = str(value or "").strip()
    if not text:
        raise ZemaxSystemError("Aperture type is required when aperture is specified")
    try:
        return ApertureType(text)
    except ValueError:
        key = text.lower().replace(" ", "_").replace("/", "_")
        compact = key.replace("_", "")
        if key in _APERTURE_ALIASES:
            return _APERTURE_ALIASES[key]
        if compact in _APERTURE_ALIASES:
            return _APERTURE_ALIASES[compact]
        raise ZemaxSystemError(f"Unsupported aperture type: {value}") from None


def resolve_aperture_spec(
    *,
    aperture: dict[str, Any] | None = None,
    focal_length: float | None = None,
    f_number: float | None = None,
    lens_form: str | None = None,
    conjugate: str | None = None,
    object_na: float | None = None,
    object_cone_angle: float | None = None,
    working_f_number: float | None = None,
) -> dict[str, Any]:
    """Choose a physically meaningful high-level aperture specification.

    Explicit aperture dictionaries win. Otherwise finite-conjugate systems use
    object-space NA, object cone angle, or paraxial working F/#. Infinite
    conjugate systems use entrance pupil diameter computed from EFL/F/#.
    """
    aperture = aperture or {}
    if aperture:
        aperture_type = normalize_aperture_type(aperture.get("type", ""))
        value = _explicit_aperture_value(
            aperture_type,
            aperture,
            focal_length=focal_length,
            f_number=f_number,
            object_na=object_na,
            object_cone_angle=object_cone_angle,
            working_f_number=working_f_number,
        )
        return {
            "type": aperture_type,
            "value": value,
            "source": "explicit",
            "reason": "Explicit aperture specification supplied by caller.",
        }

    if _is_finite_conjugate(lens_form=lid(lens_form), conjugate=conjugate):
        if object_na is not None:
            return _resolved(
                ApertureType.ObjectSpaceNA,
                object_na,
                "Finite-conjugate system uses object-space numerical aperture.",
            )
        if object_cone_angle is not None:
            return _resolved(
                ApertureType.ObjectConeAngle,
                object_cone_angle,
                "Finite-conjugate system uses object cone angle.",
            )
        if working_f_number is not None:
            return _resolved(
                ApertureType.ParaxialWorkingFNum,
                working_f_number,
                "Finite-conjugate system uses paraxial working F-number.",
            )
        if f_number is not None:
            return _resolved(
                ApertureType.ParaxialWorkingFNum,
                f_number,
                "Finite-conjugate system maps requested F/# to paraxial working F-number.",
            )
        raise ZemaxSystemError(
            "Finite-conjugate aperture requires object_na, object_cone_angle, "
            "working_f_number, or f_number."
        )

    if focal_length is not None and f_number is not None:
        if float(f_number) <= 0:
            raise ZemaxSystemError("F-number must be positive")
        return _resolved(
            ApertureType.EntrancePupilDiameter,
            float(focal_length) / float(f_number),
            "Infinite-conjugate system uses entrance pupil diameter = EFL / F-number.",
        )
    if f_number is not None:
        return _resolved(
            ApertureType.FloatByImageSpaceFNumber,
            f_number,
            "No EFL was available; using image-space F-number directly.",
        )
    return _resolved(
        ApertureType.FloatByStopSize,
        0.0,
        "No aperture target was supplied; using float by stop size.",
    )


def apply_aperture_from_requirements(
    system: ZemaxSystemProtocol,
    requirements: Any,
    *,
    lens_form: str | None = None,
    aperture: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve and set aperture from design requirements through real ZOS-API."""
    spec = resolve_aperture_spec(
        aperture=aperture or _get(requirements, "aperture"),
        focal_length=_get(requirements, "efl") or _get(requirements, "focal_length"),
        f_number=_get(requirements, "f_number"),
        lens_form=(
            lens_form
            or _get(requirements, "lens_form")
            or _get(requirements, "lens_type")
        ),
        conjugate=_get(requirements, "conjugate"),
        object_na=_get(requirements, "object_na") or _get(requirements, "na"),
        object_cone_angle=_get(requirements, "object_cone_angle"),
        working_f_number=_get(requirements, "working_f_number"),
    )
    set_aperture(system, spec["type"], float(spec["value"]))
    return {
        **spec,
        "type": spec["type"].value,
    }


def set_central_obscuration(
    system: ZemaxSystemProtocol,
    surface_pos: int,
    *,
    obscuration_radius: float | None = None,
    obscuration_ratio: float | None = None,
    x_decenter: float = 0.0,
    y_decenter: float = 0.0,
) -> dict[str, Any]:
    """Set a real circular surface obscuration through ZOS-API.

    OpticStudio v242 exposes central obscuration as an LDE surface aperture
    type, not as ``SystemData.Aperture``. This writes
    ``SurfaceApertureTypes.CircularObscuration`` and verifies the radius by
    reading back ``CurrentTypeSettings``.
    """
    if (obscuration_radius is None) == (obscuration_ratio is None):
        raise ZemaxSystemError(
            "Specify exactly one of obscuration_radius or obscuration_ratio"
        )
    if obscuration_ratio is not None:
        ratio = float(obscuration_ratio)
        if ratio <= 0.0 or ratio >= 1.0:
            raise ZemaxSystemError("Obscuration ratio must be between 0 and 1")
    if obscuration_radius is not None and float(obscuration_radius) <= 0.0:
        raise ZemaxSystemError("Obscuration radius must be positive")
    sys = _unwrap_system_for_aperture(system)
    try:
        surf = _get_surface_for_aperture(sys, surface_pos)
        semi_diameter = _surface_semi_diameter(surf)
        radius = _resolve_obscuration_radius(
            semi_diameter=semi_diameter,
            obscuration_radius=obscuration_radius,
            obscuration_ratio=obscuration_ratio,
        )

        try:
            import ZOSAPI  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ZemaxSystemError("ZOS-API is required to set obscuration") from exc

        aperture_data = surf.ApertureData
        aperture_type = ZOSAPI.Editors.LDE.SurfaceApertureTypes.CircularObscuration
        settings = aperture_data.CreateApertureTypeSettings(aperture_type)
        circular = settings._S_CircularObscuration
        if circular is None:
            raise ZemaxSystemError(
                "ZOS-API did not expose CircularObscuration settings"
            )
        circular.MinimumRadius = 0.0
        circular.MaximumRadius = radius
        circular.ApertureXDecenter = float(x_decenter)
        circular.ApertureYDecenter = float(y_decenter)
        changed = aperture_data.ChangeApertureTypeSettings(settings)
        if changed is False:
            raise ZemaxSystemError(
                f"ZOS-API rejected CircularObscuration on surface {surface_pos}"
            )
        if hasattr(sys, "UpdateStatus"):
            sys.UpdateStatus()

        current = aperture_data.CurrentTypeSettings
        current_type = str(aperture_data.CurrentType)
        readback = current._S_CircularObscuration
        if readback is None:
            raise ZemaxSystemError(
                "CircularObscuration readback returned no circular settings"
            )
        _assert_close(float(readback.MinimumRadius), 0.0, "minimum radius")
        _assert_close(float(readback.MaximumRadius), radius, "maximum radius")
        _assert_close(float(readback.ApertureXDecenter), float(x_decenter), "x decenter")
        _assert_close(float(readback.ApertureYDecenter), float(y_decenter), "y decenter")
        if "CircularObscuration" not in current_type:
            raise ZemaxSystemError(
                f"Surface {surface_pos} aperture type readback was {current_type!r}"
            )

        evidence = {
            "surface": int(surface_pos),
            "type": "CircularObscuration",
            "minimum_radius": 0.0,
            "maximum_radius": radius,
            "x_decenter": float(x_decenter),
            "y_decenter": float(y_decenter),
            "surface_semi_diameter": semi_diameter,
            "obscuration_ratio": (
                radius / semi_diameter if semi_diameter and semi_diameter > 0 else None
            ),
            "zosapi_semantics": "LDE surface ApertureData CircularObscuration",
        }
        logger.info("Set central obscuration", **evidence)
        return evidence
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error(
            "Failed to set central obscuration",
            surface=surface_pos,
            error=str(exc),
        )
        raise ZemaxSystemError(
            f"Failed to set central obscuration at surface {surface_pos}: {exc}"
        ) from exc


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


def set_paraxial_working_f_number(system: ZemaxSystemProtocol, value: float) -> None:
    """Set finite-conjugate paraxial working F-number aperture."""
    try:
        set_aperture(system, ApertureType.ParaxialWorkingFNum, value)
        logger.info("Set paraxial working F-number", value=value)
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error("Failed to set paraxial working F-number", value=value, error=str(exc))
        raise ZemaxSystemError(f"Failed to set paraxial working F-number: {exc}") from exc


def set_object_space_na(system: ZemaxSystemProtocol, value: float) -> None:
    """Set finite-conjugate object-space numerical aperture."""
    try:
        set_aperture(system, ApertureType.ObjectSpaceNA, value)
        logger.info("Set object-space NA", value=value)
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error("Failed to set object-space NA", value=value, error=str(exc))
        raise ZemaxSystemError(f"Failed to set object-space NA: {exc}") from exc


def set_object_cone_angle(system: ZemaxSystemProtocol, value: float) -> None:
    """Set finite-conjugate object cone angle aperture."""
    try:
        set_aperture(system, ApertureType.ObjectConeAngle, value)
        logger.info("Set object cone angle", value=value)
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error("Failed to set object cone angle", value=value, error=str(exc))
        raise ZemaxSystemError(f"Failed to set object cone angle: {exc}") from exc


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


def _explicit_aperture_value(
    aperture_type: ApertureType,
    aperture: dict[str, Any],
    *,
    focal_length: float | None,
    f_number: float | None,
    object_na: float | None,
    object_cone_angle: float | None,
    working_f_number: float | None,
) -> float:
    if aperture.get("value") is not None:
        return float(aperture["value"])
    if aperture_type == ApertureType.FloatByStopSize:
        return 0.0
    if aperture_type == ApertureType.EntrancePupilDiameter:
        epd = aperture.get("entrance_pupil_diameter")
        if epd is not None:
            return float(epd)
        if focal_length is not None and f_number is not None:
            return float(focal_length) / float(f_number)
    if aperture_type == ApertureType.FloatByImageSpaceFNumber and f_number is not None:
        return float(f_number)
    if aperture_type == ApertureType.ParaxialWorkingFNum:
        if working_f_number is not None:
            return float(working_f_number)
        if f_number is not None:
            return float(f_number)
    if aperture_type == ApertureType.ObjectSpaceNA and object_na is not None:
        return float(object_na)
    if aperture_type == ApertureType.ObjectConeAngle and object_cone_angle is not None:
        return float(object_cone_angle)
    raise ZemaxSystemError(
        f"Aperture type {aperture_type.value} requires an explicit value or matching requirement."
    )


def _unwrap_system_for_aperture(system: ZemaxSystemProtocol) -> Any:
    try:
        return _unwrap_system(system)
    except Exception as exc:
        raise ZemaxSystemError(f"Invalid Zemax system for aperture operation: {exc}") from exc


def _get_surface_for_aperture(sys: Any, position: int) -> Any:
    try:
        lde = sys.LDE
        num = int(lde.NumberOfSurfaces)
    except Exception as exc:
        raise ZemaxSystemError(f"Cannot access LDE surfaces: {exc}") from exc
    if position < 0 or position >= num:
        raise ZemaxSystemError(
            f"Invalid surface position: {position}. Must be between 0 and {num - 1}"
        )
    return lde.GetSurfaceAt(position)


def _surface_semi_diameter(surface: Any) -> float | None:
    try:
        value = float(getattr(surface, "SemiDiameter"))
    except Exception:
        return None
    if value <= 0:
        return None
    return value


def _resolve_obscuration_radius(
    *,
    semi_diameter: float | None,
    obscuration_radius: float | None,
    obscuration_ratio: float | None,
) -> float:
    if obscuration_ratio is not None:
        ratio = float(obscuration_ratio)
        if ratio <= 0.0 or ratio >= 1.0:
            raise ZemaxSystemError("Obscuration ratio must be between 0 and 1")
        if semi_diameter is None:
            raise ZemaxSystemError(
                "Obscuration ratio requires a positive surface SemiDiameter"
            )
        return semi_diameter * ratio

    radius = float(obscuration_radius)
    if radius <= 0.0:
        raise ZemaxSystemError("Obscuration radius must be positive")
    if semi_diameter is not None and radius >= semi_diameter:
        raise ZemaxSystemError(
            "Obscuration radius must be smaller than the surface SemiDiameter"
        )
    return radius


def _assert_close(actual: float, expected: float, label: str) -> None:
    if abs(actual - expected) > 1e-9:
        raise ZemaxSystemError(
            f"CircularObscuration {label} readback mismatch: "
            f"expected {expected}, got {actual}"
        )


def _resolved(aperture_type: ApertureType, value: float, reason: str) -> dict[str, Any]:
    return {
        "type": aperture_type,
        "value": float(value),
        "source": "inferred",
        "reason": reason,
    }


def _is_finite_conjugate(*, lens_form: str | None, conjugate: str | None) -> bool:
    text = f"{lens_form or ''} {conjugate or ''}".lower().replace("-", "_").replace(" ", "_")
    return any(marker in text for marker in _FINITE_CONJUGATE_FORMS)


def _get(obj: Any, key: str) -> Any:
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(key)
    return getattr(obj, key, None)


def lid(value: str | None) -> str:
    return str(value or "").strip().lower()
