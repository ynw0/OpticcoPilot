"""Merit Function Builder for Zemax optical systems."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from opticcopilot.core.logging_config import get_logger
from opticcopilot.core.types import MeritFunctionConfig
from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.merit_templates import load_merit_template
from opticcopilot.zemax.utils import _unwrap_system

if TYPE_CHECKING:
    from opticcopilot.core.protocols import ZemaxSystemProtocol

logger = get_logger(__name__)

_CONSTRAINT_OPERAND_MAP: dict[str, str] = {
    "efl": "EFFL",
    "f_number": "ISFN",
    "f-number": "ISFN",
    "fno": "ISFN",
    "ttl": "TOTR",
    "bfl": "CTGT",
    "mtf": "MTFT",
    "rms_spot": "RSCE",
    "rms spot": "RSCE",
    "distortion": "DIMX",
    "cra": "RAID",
    "field_curvature": "FCUR",
    "field curvature": "FCUR",
    "chief_ray_height": "REAY",
    "chief ray height": "REAY",
    "glass": "CTGT",
    "spherical": "SPHA",
    "coma": "COMA",
    "astigmatism": "ASTI",
    "field_curv_sagittal": "FCGS",
    "field_curv_tangential": "FCGT",
}


def _has_explicit_attr(obj: Any, name: str) -> bool:
    """Check whether *obj* has an explicitly-set attribute *name*.

    MagicMock auto-creates children on access; this helper only returns
    ``True`` when the attribute has been explicitly assigned (e.g. for
    mock-friendly test methods).
    """
    try:
        from unittest.mock import Mock

        if isinstance(obj, Mock) and name not in obj.__dict__:
            return False
    except Exception:
        logger.warning("Failed to check Mock type in _has_explicit_attr", exc_info=True)
    return hasattr(obj, name)


def _has_real_mfe(sys: Any) -> bool:
    """Check whether *sys* has a real (non-auto-created) MFE attribute."""
    # MagicMock auto-creates attributes on access; only trust explicitly-set ones.
    if "MFE" in getattr(sys, "__dict__", {}):
        mfe = sys.MFE
        return hasattr(mfe, "NumberOfOperands")

    try:
        from unittest.mock import Mock

        if isinstance(sys, Mock):
            return False
    except Exception:
        logger.warning("Failed to check Mock type in _has_real_mfe", exc_info=True)

    return hasattr(sys, "MFE") and hasattr(sys.MFE, "NumberOfOperands")


def build_merit_function(
    system: ZemaxSystemProtocol,
    template_name: str,
    constraints: dict[str, Any] | None = None,
) -> MeritFunctionConfig:
    """Load a JSON template and create a ZOS-API merit function.

    Args:
        system: Optical system interface (or connection wrapper).
        template_name: Name of the template file (without ``.json`` extension).
        constraints: Optional dict of constraint overrides.
            Supported keys include ``efl``, ``f_number`` / ``f-number`` / ``fno``,
            ``ttl``, ``bfl``, ``mtf``, ``rms_spot`` / ``rms spot``,
            ``distortion``, ``cra``, ``field_curvature`` / ``field curvature``,
            ``chief_ray_height`` / ``chief ray height``, ``glass``.

    Returns:
        MeritFunctionConfig with the built merit function specification.

    Raises:
        ZemaxSystemError: If the template cannot be loaded or applied.
    """
    constraints = constraints or {}

    try:
        template = load_merit_template(template_name)
    except FileNotFoundError as exc:
        logger.error("Merit template not found", template=template_name, error=str(exc))
        raise ZemaxSystemError(f"Merit template not found: {template_name}") from exc
    except Exception as exc:
        logger.error("Failed to load merit template", template=template_name, error=str(exc))
        raise ZemaxSystemError(f"Failed to load merit template '{template_name}': {exc}") from exc

    operands: list[dict[str, Any]] = [dict(op) for op in template.get("operands", [])]

    # Apply constraint overrides
    for key, value in constraints.items():
        _apply_constraint(operands, key, value)

    config = MeritFunctionConfig(
        operands=operands,
        targets={i: op.get("target", 0.0) for i, op in enumerate(operands)},
        weights={i: op.get("weight", 1.0) for i, op in enumerate(operands)},
    )

    sys = _unwrap_system(system)
    if _has_real_mfe(sys):
        logger.info("Applying merit function to ZOS-API system", template=template_name)
        try:
            clear_merit_function(system)
            for op in operands:
                add_operand(
                    system,
                    op["type"],
                    op.get("target", 0.0),
                    op.get("weight", 1.0),
                    **op.get("params", {}),
                )
            logger.info("Merit function applied", operand_count=len(operands))
        except Exception as exc:
            logger.error("Failed to apply merit function", error=str(exc))
            raise ZemaxSystemError(f"Failed to apply merit function: {exc}") from exc
    else:
        logger.debug(
            "No ZOS-API MFE detected; returning config only",
            template=template_name,
        )

    return config


def _apply_constraint(operands: list[dict[str, Any]], key: str, value: Any) -> None:
    """Apply a constraint override to the operand list."""
    normalized = key.lower()
    operand_type = _CONSTRAINT_OPERAND_MAP.get(normalized)

    if operand_type is None:
        logger.warning("Unknown constraint key", key=key)
        return

    # Update existing operand of this type, or append a new one.
    for op in operands:
        if op.get("type") == operand_type:
            op["target"] = float(value)
            found = True
            break
    else:
        found = False

    if not found:
        operands.append(
            {
                "type": operand_type,
                "target": float(value),
                "weight": 1.0,
                "params": {},
            }
        )


def add_operand(
    system: ZemaxSystemProtocol,
    operand_type: str,
    target: float,
    weight: float,
    **params: Any,
) -> None:
    """Add a single operand to the system's merit function.

    Args:
        system: Optical system interface (or connection wrapper).
        operand_type: Zemax merit function operand type (e.g. ``EFFL``).
        target: Target value for the operand.
        weight: Weight for the operand in the merit function.
        **params: Additional operand parameters.

    Raises:
        ZemaxSystemError: If the operand cannot be added.
    """
    # Mock-friendly path
    target_obj: Any = system
    if not (
        _has_explicit_attr(target_obj, "add_merit_operand")
        and callable(getattr(target_obj, "add_merit_operand"))
    ):
        target_obj = _unwrap_system(system)

    if _has_explicit_attr(target_obj, "add_merit_operand") and callable(
        getattr(target_obj, "add_merit_operand")
    ):
        try:
            target_obj.add_merit_operand(
                operand_type=operand_type,
                target=target,
                weight=weight,
                **params,
            )
            logger.debug("Added operand via mock path", type=operand_type, target=target)
            return
        except Exception as exc:
            logger.error("Mock add_merit_operand failed", error=str(exc))
            raise ZemaxSystemError(f"Failed to add operand {operand_type}: {exc}") from exc

    # ZOS-API path
    sys = _unwrap_system(system)
    try:
        import ZOSAPI  # type: ignore[import-not-found]  # noqa: F401
    except ImportError as exc:
        raise ZemaxSystemError("ZOS-API (pythonnet) is not available") from exc

    try:
        mfe = sys.MFE
        operand = mfe.AddOperand()
        operand.ChangeType(operand_type)
        operand.Target = target
        operand.Weight = weight

        for param_name, param_value in params.items():
            if hasattr(operand, param_name):
                setattr(operand, param_name, param_value)

        logger.debug("Added operand via ZOS-API", type=operand_type, target=target)
    except Exception as exc:
        logger.error("Failed to add operand", type=operand_type, error=str(exc))
        raise ZemaxSystemError(f"Failed to add operand {operand_type}: {exc}") from exc


def clear_merit_function(system: ZemaxSystemProtocol) -> None:
    """Remove all operands from the system's merit function.

    Args:
        system: Optical system interface (or connection wrapper).

    Raises:
        ZemaxSystemError: If the merit function cannot be cleared.
    """
    # Mock-friendly path
    target_obj: Any = system
    if not (
        _has_explicit_attr(target_obj, "clear_merit_function")
        and callable(getattr(target_obj, "clear_merit_function"))
    ):
        target_obj = _unwrap_system(system)

    if _has_explicit_attr(target_obj, "clear_merit_function") and callable(
        getattr(target_obj, "clear_merit_function")
    ):
        try:
            target_obj.clear_merit_function()
            logger.debug("Cleared merit function via mock path")
            return
        except Exception as exc:
            logger.error("Mock clear_merit_function failed", error=str(exc))
            raise ZemaxSystemError(f"Failed to clear merit function: {exc}") from exc

    # ZOS-API path
    sys = _unwrap_system(system)
    try:
        import ZOSAPI  # noqa: F401
    except ImportError as exc:
        raise ZemaxSystemError("ZOS-API (pythonnet) is not available") from exc

    try:
        mfe = sys.MFE
        while mfe.NumberOfOperands > 0:
            mfe.DeleteOperandAt(mfe.NumberOfOperands)
        logger.debug("Cleared merit function via ZOS-API")
    except Exception as exc:
        logger.error("Failed to clear merit function", error=str(exc))
        raise ZemaxSystemError(f"Failed to clear merit function: {exc}") from exc


def get_merit_function_value(system: ZemaxSystemProtocol) -> float:
    """Evaluate and return the current merit function value.

    Args:
        system: Optical system interface (or connection wrapper).

    Returns:
        Current merit function value.

    Raises:
        ZemaxSystemError: If the value cannot be evaluated.
    """
    # Mock-friendly path
    target_obj: Any = system
    if not (
        _has_explicit_attr(target_obj, "get_merit_function_value")
        and callable(getattr(target_obj, "get_merit_function_value"))
    ):
        target_obj = _unwrap_system(system)

    if _has_explicit_attr(target_obj, "get_merit_function_value") and callable(
        getattr(target_obj, "get_merit_function_value")
    ):
        try:
            value = target_obj.get_merit_function_value()
            logger.debug("Got merit value via mock path", value=value)
            return float(value)
        except Exception as exc:
            logger.error("Mock get_merit_function_value failed", error=str(exc))
            raise ZemaxSystemError(f"Failed to get merit function value: {exc}") from exc

    # ZOS-API path
    sys = _unwrap_system(system)
    try:
        import ZOSAPI  # noqa: F401
    except ImportError as exc:
        raise ZemaxSystemError("ZOS-API (pythonnet) is not available") from exc

    try:
        mfe = sys.MFE
        if hasattr(mfe, "CalculateMeritFunction"):
            value = float(mfe.CalculateMeritFunction())
        elif hasattr(mfe, "MeritFunctionValue"):
            value = float(mfe.MeritFunctionValue)
        else:
            raise ZemaxSystemError(
                "Cannot determine merit function value: MFE has no calculation method"
            )
        logger.debug("Got merit value via ZOS-API", value=value)
        return value
    except ZemaxSystemError:
        raise
    except Exception as exc:
        logger.error("Failed to get merit function value", error=str(exc))
        raise ZemaxSystemError(f"Failed to get merit function value: {exc}") from exc
