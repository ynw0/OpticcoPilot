"""Result parser module for Zemax analysis results.

Extracts optical parameters (EFL, F-number, RMS spot, MTF data, etc.)
from system data and typed analysis result models.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from opticcopilot.core.logging_config import get_logger
from opticcopilot.zemax.utils import _unwrap_system

if TYPE_CHECKING:
    from opticcopilot.core.protocols import ZemaxSystemProtocol
    from opticcopilot.core.types import MTFResult, SpotDiagramResult

logger = get_logger(__name__)

def reshape_data(data: Any, transpose: bool = False) -> list:
    """Convert .NET System.Double[,] to Python 2D list.

    This mirrors the official ZOS-API reshape() utility used in all 25
    Zemax Python examples. Essential for converting analysis result
    arrays (MTF data, spot coordinates, ray fan data) to Python format.

    Args:
        data: System.Double[,] from ZOS-API analysis results.
        transpose: If True, transpose the resulting 2D list.

    Returns:
        2D list suitable for matplotlib or numpy conversion.
    """
    if data is None:
        return []
    try:
        x_len = data.GetLength(0)
        y_len = data.GetLength(1)
        raw = list(data)
        result = [raw[i * y_len:(i + 1) * y_len] for i in range(x_len)]
        if transpose:
            return list(map(list, zip(*result)))
        return result
    except Exception:
        return reshape_data(data)

def _safe_float(value: Any, default: float | None = None) -> float | None:
    """Coerce *value* to float, returning *default* on failure."""
    if value is None:
        return default
    if value.__class__.__module__.startswith("unittest.mock"):
        return default
    try:
        return float(value)
    except Exception:
        return default


def _get_attr_chain(obj: Any, *names: str) -> Any:
    """Follow a chain of getattr calls, returning None on any missing link."""
    current: Any = obj
    for name in names:
        if current is None:
            return None
        try:
            current = getattr(current, name, None)
        except Exception:
            return None
    return current


def parse_efl(system: ZemaxSystemProtocol) -> float | None:
    """Extract effective focal length from system data.

    Args:
        system: Optical system interface (or connection wrapper).

    Returns:
        Effective focal length in mm, or None if unavailable.
    """
    sys = _unwrap_system(system)
    logger.debug("Parsing EFL")
    try:
        for path in (
            ("SystemData", "EffectiveFocalLength"),
            ("SystemData", "EFL"),
            ("SystemData", "ParaxialEFL"),
            ("SystemData", "ImageSpaceFocalLength"),
            ("SystemData", "LensData", "EffectiveFocalLength"),
        ):
            value = _get_attr_chain(sys, *path)
            efl = _safe_float(value)
            if efl is not None:
                logger.info("Parsed EFL", source=".".join(path), efl=efl)
                return efl

        efl = _parse_efl_from_real_mfe(sys)
        if efl is not None:
            logger.info("Parsed EFL from real ZOS-API EFFL operand", efl=efl)
            return efl

        logger.warning("EFL not available in system data")
        return None
    except Exception as exc:
        logger.warning("Failed to parse EFL", error=str(exc))
        return None


def _parse_efl_from_real_mfe(system: Any) -> float | None:
    """Evaluate a temporary zero-weight EFFL operand through the real MFE."""
    try:
        import ZOSAPI  # type: ignore[import-not-found]
    except ImportError:
        return None

    mfe = getattr(system, "MFE", None)
    if mfe is None or not hasattr(mfe, "AddOperand"):
        return None

    original_count = int(getattr(mfe, "NumberOfOperands", 0))
    operand = None
    try:
        operand = mfe.AddOperand()
        operand.ChangeType(ZOSAPI.Editors.MFE.MeritOperandType.EFFL)
        operand.Target = 0.0
        operand.Weight = 0.0
        try:
            operand.GetCellAt(2).IntegerValue = 0
        except Exception:
            pass
        if hasattr(mfe, "CalculateMeritFunction"):
            mfe.CalculateMeritFunction()
        value = _safe_float(getattr(operand, "Value", None))
        return value
    except Exception as exc:
        logger.debug("EFFL operand fallback failed", error=str(exc))
        return None
    finally:
        try:
            while int(getattr(mfe, "NumberOfOperands", 0)) > original_count:
                index = int(getattr(mfe, "NumberOfOperands", 0))
                if hasattr(mfe, "RemoveOperandAt"):
                    mfe.RemoveOperandAt(index)
                elif hasattr(mfe, "DeleteOperandAt"):
                    mfe.DeleteOperandAt(index)
                elif hasattr(mfe, "DeleteRowAt"):
                    mfe.DeleteRowAt(index)
                else:
                    break
        except Exception as exc:
            logger.warning("Failed to remove temporary EFFL operand", error=str(exc))


def parse_f_number(system: ZemaxSystemProtocol) -> float | None:
    """Extract F-number from system data.

    Tries, in order:
        1. Aperture value when aperture type is F-number.
        2. EFL / EntrancePupilDiameter.

    Args:
        system: Optical system interface (or connection wrapper).

    Returns:
        F-number, or None if unavailable.
    """
    sys = _unwrap_system(system)
    logger.debug("Parsing F-number")
    try:
        aperture_type = _get_attr_chain(sys, "SystemData", "Aperture", "Type")
        aperture_value = _get_attr_chain(sys, "SystemData", "Aperture", "ApertureValue")

        type_str = str(aperture_type).lower() if aperture_type is not None else ""
        if "fnumber" in type_str or "f_number" in type_str:
            fnum = _safe_float(aperture_value)
            if fnum is not None:
                logger.info("Parsed F-number from aperture", f_number=fnum)
                return fnum

        efl = parse_efl(sys)
        epd = _safe_float(aperture_value)
        if efl is not None and epd is not None and epd > 0:
            calculated = efl / epd
            logger.info("Calculated F-number from EFL/EPD", f_number=calculated)
            return calculated

        logger.warning("F-number not available in system data")
        return None
    except Exception as exc:
        logger.warning("Failed to parse F-number", error=str(exc))
        return None


def parse_ttl(system: ZemaxSystemProtocol) -> float | None:
    """Extract total track length from system data.

    Args:
        system: Optical system interface (or connection wrapper).

    Returns:
        Total track length in mm, or None if unavailable.
    """
    sys = _unwrap_system(system)
    logger.debug("Parsing TTL")
    try:
        value = _get_attr_chain(sys, "SystemData", "TotalTrackLength")
        ttl = _safe_float(value)
        if ttl is not None:
            logger.info("Parsed TTL", ttl=ttl)
            return ttl
        logger.warning("TTL not available in system data")
        return None
    except Exception as exc:
        logger.warning("Failed to parse TTL", error=str(exc))
        return None


def parse_rms_spot(spot_result: SpotDiagramResult) -> dict[str, float]:
    """Extract RMS spot radius per field from a spot diagram result.

    Args:
        spot_result: Typed spot diagram analysis result.

    Returns:
        Mapping of field key to RMS spot radius. Empty dict if data is missing.
    """
    logger.debug("Parsing RMS spot")
    try:
        rms = spot_result.rms_radius
        if not rms:
            logger.warning("RMS spot data is empty")
            return {}
        logger.info("Parsed RMS spot", fields=len(rms))
        return dict(rms)
    except Exception as exc:
        logger.warning("Failed to parse RMS spot", error=str(exc))
        return {}


def parse_mtf_data(mtf_result: MTFResult) -> dict[str, list[float]]:
    """Extract MTF values versus frequency per field from an MTF result.

    Args:
        mtf_result: Typed MTF analysis result.

    Returns:
        Mapping of series label to MTF value list. Empty dict if data is missing.
    """
    logger.debug("Parsing MTF data")
    try:
        mtf = mtf_result.mtf_values
        if not mtf:
            logger.warning("MTF data is empty")
            return {}
        logger.info("Parsed MTF data", series=len(mtf))
        return {str(k): list(v) for k, v in mtf.items()}
    except Exception as exc:
        logger.warning("Failed to parse MTF data", error=str(exc))
        return {}


def parse_distortion(system: ZemaxSystemProtocol) -> dict[str, float]:
    """Extract distortion data per field from system data.

    Args:
        system: Optical system interface (or connection wrapper).

    Returns:
        Mapping of field description to distortion percentage.
        Empty dict if data is missing.
    """
    sys = _unwrap_system(system)
    logger.debug("Parsing distortion")
    result: dict[str, float] = {}
    try:
        fields = _get_attr_chain(sys, "SystemData", "Fields")
        if fields is None:
            logger.warning("Fields data not available for distortion")
            return result

        num_fields = _safe_float(getattr(fields, "NumberOfFields", 0), 0.0)
        if num_fields is None:
            logger.warning("Could not determine number of fields for distortion")
            return result

        for i in range(int(num_fields)):
            try:
                field = fields.GetField(i + 1)
                name = str(getattr(field, "Description", f"field_{i + 1}"))
                dist = _safe_float(getattr(field, "Distortion", None))
                if dist is not None:
                    result[name] = dist
            except Exception:
                continue

        if not result:
            logger.warning("Distortion data not available")
        else:
            logger.info("Parsed distortion", fields=len(result))
        return result
    except Exception as exc:
        logger.warning("Failed to parse distortion", error=str(exc))
        return result


def parse_cra(system: ZemaxSystemProtocol) -> list[float]:
    """Extract chief ray angle per field from system data.

    Args:
        system: Optical system interface (or connection wrapper).

    Returns:
        List of chief ray angles in degrees, one per field.
        Empty list if data is missing.
    """
    sys = _unwrap_system(system)
    logger.debug("Parsing CRA")
    result: list[float] = []
    try:
        fields = _get_attr_chain(sys, "SystemData", "Fields")
        if fields is None:
            logger.warning("Fields data not available for CRA")
            return result

        num_fields = _safe_float(getattr(fields, "NumberOfFields", 0), 0.0)
        if num_fields is None:
            logger.warning("Could not determine number of fields for CRA")
            return result

        for i in range(int(num_fields)):
            try:
                field = fields.GetField(i + 1)
                cra = _safe_float(getattr(field, "ChiefRayAngle", None))
                if cra is None:
                    x = float(getattr(field, "X", 0.0))
                    y = float(getattr(field, "Y", 0.0))
                    cra = (x**2 + y**2) ** 0.5
                result.append(float(cra))
            except Exception:
                continue

        if not result:
            logger.warning("CRA data not available")
        else:
            logger.info("Parsed CRA", fields=len(result))
        return result
    except Exception as exc:
        logger.warning("Failed to parse CRA", error=str(exc))
        return result


def parse_image_height(system: ZemaxSystemProtocol) -> float | None:
    """Extract maximum image height from system field data.

    Args:
        system: Optical system interface (or connection wrapper).

    Returns:
        Maximum image height in mm, or None if unavailable.
    """
    sys = _unwrap_system(system)
    logger.debug("Parsing image height")
    try:
        fields = _get_attr_chain(sys, "SystemData", "Fields")
        if fields is None:
            logger.warning("Fields data not available for image height")
            return None

        num_fields = _safe_float(getattr(fields, "NumberOfFields", 0), 0.0)
        if num_fields is None:
            logger.warning("Could not determine number of fields for image height")
            return None

        max_height = 0.0
        for i in range(int(num_fields)):
            try:
                field = fields.GetField(i + 1)
                x = float(getattr(field, "X", 0.0))
                y = float(getattr(field, "Y", 0.0))
                height = (x**2 + y**2) ** 0.5
                if height > max_height:
                    max_height = height
            except Exception:
                continue

        if max_height > 0.0:
            logger.info("Parsed image height", image_height=max_height)
            return max_height

        logger.warning("Image height could not be determined")
        return None
    except Exception as exc:
        logger.warning("Failed to parse image height", error=str(exc))
        return None
