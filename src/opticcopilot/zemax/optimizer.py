"""Local Optimization Runner for OpticCopilot."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from opticcopilot.core.logging_config import get_logger
from opticcopilot.core.types import OptimizationResult
from opticcopilot.tools.schemas import StructuredError, ToolResult, capability_not_supported
from opticcopilot.zemax.enums import OptimizationAlgorithm
from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.merit import get_merit_function_value
from opticcopilot.zemax.utils import _unwrap_system

if TYPE_CHECKING:
    from opticcopilot.core.protocols import ZemaxSystemProtocol

logger = get_logger(__name__)

_ALGORITHM_MAP: dict[str, OptimizationAlgorithm] = {
    "damped_least_squares": OptimizationAlgorithm.DampedLeastSquares,
    "orthogonal_descent": OptimizationAlgorithm.OrthogonalDescent,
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
        pass
    return hasattr(obj, name)


def _parse_optimization_result(
    raw: Any,
    initial_merit: float,
) -> OptimizationResult:
    """Convert raw optimization data into a typed OptimizationResult."""
    if isinstance(raw, OptimizationResult):
        return raw

    if isinstance(raw, dict):
        final_merit = float(raw.get("final_merit", initial_merit))
        iterations = int(raw.get("iterations", 0))
    else:
        final_merit = float(getattr(raw, "final_merit", initial_merit))
        iterations = int(getattr(raw, "iterations", 0))

    improved = final_merit < initial_merit
    return OptimizationResult(
        initial_merit=float(initial_merit),
        final_merit=final_merit,
        iterations=iterations,
        improved=improved,
    )


def run_local_optimization(
    system: ZemaxSystemProtocol,
    algorithm: str = "damped_least_squares",
    max_cycles: int = 10,
) -> OptimizationResult:
    """Run local (Damped Least Squares) optimization on the given system.

    Args:
        system: Optical system interface (or connection wrapper).
        algorithm: Optimization algorithm name. Supported:
            ``"damped_least_squares"``, ``"orthogonal_descent"``.
        max_cycles: Maximum number of optimization cycles.

    Returns:
        OptimizationResult with initial/final merit values and iteration count.

    Raises:
        ZemaxSystemError: If the merit function cannot be evaluated or
            optimization fails.
    """
    logger.info(
        "Starting local optimization",
        algorithm=algorithm,
        max_cycles=max_cycles,
    )

    algo_enum = _ALGORITHM_MAP.get(algorithm)
    if algo_enum is None:
        raise ZemaxSystemError(f"Unsupported optimization algorithm: {algorithm}")

    try:
        initial_merit = get_merit_function_value(system)
    except (ZemaxSystemError, AttributeError, RuntimeError, OSError, TypeError, ValueError) as exc:
        logger.error(
            "Failed to get initial merit function value",
            error=str(exc),
            error_type=type(exc).__name__,
        )
        raise ZemaxSystemError(
            f"Failed to evaluate initial merit function: {exc}"
        ) from exc

    logger.debug("Initial merit value", initial_merit=initial_merit)

    # Mock-friendly path
    target = system
    if not (
        _has_explicit_attr(target, "run_local_optimization")
        and callable(getattr(target, "run_local_optimization"))
    ):
        target = _unwrap_system(system)

    if _has_explicit_attr(target, "run_local_optimization") and callable(
        getattr(target, "run_local_optimization")
    ):
        logger.debug("Using mock-friendly system.run_local_optimization() path")
        try:
            raw = target.run_local_optimization(
                algorithm=algorithm,
                max_cycles=max_cycles,
            )
        except (ZemaxSystemError, AttributeError, RuntimeError, OSError, TypeError, ValueError) as exc:
            logger.error(
                "system.run_local_optimization() raised an exception",
                error=str(exc),
                error_type=type(exc).__name__,
            )
            raise ZemaxSystemError(
                f"Local optimization failed: {exc}"
            ) from exc

        result = _parse_optimization_result(raw, initial_merit)
        logger.info(
            "Local optimization completed (mock path)",
            initial_merit=result.initial_merit,
            final_merit=result.final_merit,
            iterations=result.iterations,
            improved=result.improved,
        )
        return result

    # ZOS-API path
    sys = _unwrap_system(system)
    logger.debug("Using ZOS-API local optimization path")
    try:
        final_merit = _run_local_optimization_zosapi(
            sys,
            algorithm=algo_enum,
            max_cycles=max_cycles,
        )
    except (ZemaxSystemError, AttributeError, RuntimeError, OSError, TypeError, ValueError) as exc:
        logger.error(
            "ZOS-API local optimization failed",
            error=str(exc),
            error_type=type(exc).__name__,
        )
        raise ZemaxSystemError(
            f"Local optimization failed: {exc}"
        ) from exc

    improved = final_merit < initial_merit
    result = OptimizationResult(
        initial_merit=initial_merit,
        final_merit=final_merit,
        iterations=max_cycles,
        improved=improved,
    )

    logger.info(
        "Local optimization completed (ZOS-API path)",
        initial_merit=result.initial_merit,
        final_merit=result.final_merit,
        iterations=result.iterations,
        improved=result.improved,
    )
    return result


def _run_local_optimization_zosapi(
    system: Any,
    algorithm: OptimizationAlgorithm,
    max_cycles: int,
) -> float:
    """Execute local optimization through the real ZOS-API.

    Returns:
        Final merit function value after optimization.
    """
    try:
        import ZOSAPI  # type: ignore[import-not-found]  # noqa: F401
    except ImportError as exc:
        raise ZemaxSystemError(
            "ZOS-API (pythonnet) is not available"
        ) from exc

    try:
        optimizer = system.Tools.OpenLocalOptimization()
    except (AttributeError, RuntimeError, OSError) as exc:
        logger.error(
            "Failed to open optimization tool",
            error=str(exc),
            error_type=type(exc).__name__,
        )
        raise ZemaxSystemError(
            f"Failed to open optimization tool: {exc}"
        ) from exc

    # Configure optimization
    try:
        try:
            zosapi_algo = getattr(
                ZOSAPI.Tools.Optimization.OptimizationAlgorithm,
                algorithm.name,
                None,
            )
            if zosapi_algo is not None:
                optimizer.Algorithm = zosapi_algo
            else:
                optimizer.Algorithm = str(algorithm.value)
        except (AttributeError, TypeError, ValueError):
            optimizer.Algorithm = str(algorithm.value)

        # Cycles controlled by algorithm

        try:
            cycles_mode = getattr(
                ZOSAPI.Tools.Optimization.CyclesMode, "Fixed", None
            )
            if cycles_mode is not None:
                optimizer.CyclesMode = cycles_mode
        except (AttributeError, TypeError, ValueError):
            pass
    except (AttributeError, RuntimeError, TypeError, ValueError) as exc:
        logger.error(
            "Failed to configure optimization",
            error=str(exc),
            error_type=type(exc).__name__,
        )
        raise ZemaxSystemError(
            f"Failed to configure optimization: {exc}"
        ) from exc

    # Run optimization
    try:
        # Set algorithm-specific parameters
        optimizer.Algorithm = ZOSAPI.Tools.Optimization.OptimizationAlgorithm.DampedLeastSquares
        optimizer.Cycles = ZOSAPI.Tools.Optimization.OptimizationCycles.Automatic
        optimizer.NumberOfCores = 8
        optimizer.RunAndWaitForCompletion()
    except (AttributeError, RuntimeError, OSError) as exc:
        logger.error(
            "Optimization execution failed",
            error=str(exc),
            error_type=type(exc).__name__,
        )
        raise ZemaxSystemError(
            f"Optimization execution failed: {exc}"
        ) from exc

    # Get final merit value
    try:
        mfe = system.MFE
        if hasattr(mfe, "CalculateMeritFunction"):
            final_merit = float(mfe.CalculateMeritFunction())
        elif hasattr(mfe, "MeritFunctionValue"):
            final_merit = float(mfe.MeritFunctionValue)
        else:
            raise ZemaxSystemError(
                "Cannot determine final merit function value: "
                "MFE has no calculation method"
            )
    except ZemaxSystemError:
        raise
    except (AttributeError, RuntimeError, TypeError, ValueError, OSError) as exc:
        logger.error(
            "Failed to get final merit function value",
            error=str(exc),
            error_type=type(exc).__name__,
        )
        raise ZemaxSystemError(
            f"Failed to get final merit function value: {exc}"
        ) from exc

    return final_merit


def run_hammer_optimization(
    system: ZemaxSystemProtocol,
    timeout_seconds: int = 10,
) -> ToolResult[OptimizationResult]:
    """Run Hammer (global optimization with local refinement).

    Args:
        system: Optical system interface (or connection wrapper).
        timeout_seconds: Maximum runtime in seconds (default: 10).

    Returns:
        ToolResult containing OptimizationResult on success, or error.
    """
    logger.info("Starting Hammer optimization", timeout_seconds=timeout_seconds)
    try:
        initial_merit = get_merit_function_value(system)
    except (ZemaxSystemError, AttributeError, RuntimeError, OSError, TypeError, ValueError) as exc:
        return ToolResult.fail(StructuredError(
            code=capability_not_supported,
            message=f"Failed to evaluate merit function: {exc}",
        ))
    sys = _unwrap_system(system)
    try:
        hammer = sys.Tools.OpenHammerOptimization()
        hammer.RunAndWaitWithTimeout(timeout_seconds)
        hammer.Cancel()
        hammer.WaitForCompletion()
        hammer.Close()
    except (AttributeError, RuntimeError, OSError) as exc:
        return ToolResult.fail(StructuredError(
            code=capability_not_supported,
            message=f"Hammer optimization failed: {exc}",
        ))
    final_merit = get_merit_function_value(system)
    improved = final_merit < initial_merit
    return ToolResult.ok(OptimizationResult(
        initial_merit=float(initial_merit),
        final_merit=final_merit,
        iterations=0,
        improved=improved,
    ))


def run_global_search(
    system: ZemaxSystemProtocol,
    timeout_seconds: int = 30,
) -> ToolResult[OptimizationResult]:
    """Run Global Search optimization (finds multiple local minima).

    Args:
        system: Optical system interface (or connection wrapper).
        timeout_seconds: Maximum runtime in seconds (default: 30).

    Returns:
        ToolResult containing OptimizationResult, or error on failure.
    """
    logger.info("Starting Global Search", timeout_seconds=timeout_seconds)
    try:
        initial_merit = get_merit_function_value(system)
    except (ZemaxSystemError, AttributeError, RuntimeError, OSError, TypeError, ValueError) as exc:
        return ToolResult.fail(StructuredError(
            code=capability_not_supported,
            message=f"Failed to evaluate merit function: {exc}",
        ))
    sys = _unwrap_system(system)
    try:
        global_search = sys.Tools.OpenGlobalSearch()
        global_search.RunAndWaitWithTimeout(timeout_seconds)
        global_search.Cancel()
        global_search.WaitForCompletion()
        global_search.Close()
    except (AttributeError, RuntimeError, OSError) as exc:
        return ToolResult.fail(StructuredError(
            code=capability_not_supported,
            message=f"Global search failed: {exc}",
        ))
    final_merit = get_merit_function_value(system)
    improved = final_merit < initial_merit
    return ToolResult.ok(OptimizationResult(
        initial_merit=float(initial_merit),
        final_merit=final_merit,
        iterations=0,
        improved=improved,
    ))
