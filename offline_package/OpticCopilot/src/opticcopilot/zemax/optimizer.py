"""Local Optimization Runner for OpticCopilot."""

from __future__ import annotations

import json
import math
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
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


def _invalid_merit_reason(value: float) -> str | None:
    """Return a reason when a real Zemax merit value is non-optimizable."""
    if not math.isfinite(value):
        return f"merit function is not finite ({value})"
    if abs(value) >= 9.0e8:
        return (
            f"merit function is saturated ({value}); this usually means one or "
            "more real MFE operands cannot be evaluated for the current prescription"
        )
    return None


def _invalid_merit_failure(
    system: Any,
    phase: str,
    merit_value: float,
    reason: str,
) -> ToolResult[Any]:
    """Build a failure result with operand-level evidence for invalid merit."""
    details = _collect_invalid_merit_evidence(system, phase, merit_value, reason)
    return ToolResult.fail(StructuredError(
        code=capability_not_supported,
        message=(
            f"{phase} merit function is invalid: {reason}. "
            "Optimization stopped because this is not a valid feedback signal."
        ),
        details=details,
    ))


def _collect_invalid_merit_evidence(
    system: Any,
    phase: str,
    merit_value: float,
    reason: str,
) -> dict[str, Any]:
    details: dict[str, Any] = {
        "phase": phase,
        "merit_value": merit_value,
        "reason": reason,
        "bad_operands": [],
        "diagnostic_path": None,
    }
    try:
        sys = _unwrap_system(system)
        mfe = sys.MFE
        from opticcopilot.zemax.merit import (
            _find_invalid_non_blank_operands,
            dump_mfe_operands,
        )

        operands = dump_mfe_operands(mfe)
        bad_operands = _find_invalid_non_blank_operands(operands)
        total_merit_invalid_count = 1 if _invalid_merit_reason(merit_value) else 0
        saturated_merit_count = 1 if math.isfinite(float(merit_value)) and abs(float(merit_value)) >= 9.0e8 else 0
        diagnostic = {
            "phase": phase,
            "merit_value": _json_safe_number(merit_value),
            "reason": reason,
            "bad_operands": bad_operands,
            "blnk_nan_count": _count_bad_blank_fields(operands),
            "dmfs_invalid_count": _count_bad_dmfs_fields(operands),
            "non_blnk_invalid_count": len(bad_operands),
            "total_merit_invalid_count": total_merit_invalid_count,
            "saturated_merit_count": saturated_merit_count,
            "operands": operands,
        }
        diagnostic_path = _write_invalid_merit_diagnostic(diagnostic)
        details["bad_operands"] = bad_operands[:25]
        details["diagnostic_path"] = diagnostic_path
        details["operand_count"] = len(operands)
        details["blnk_nan_count"] = diagnostic["blnk_nan_count"]
        details["dmfs_invalid_count"] = diagnostic["dmfs_invalid_count"]
        details["non_blnk_invalid_count"] = diagnostic["non_blnk_invalid_count"]
        details["total_merit_invalid_count"] = total_merit_invalid_count
        details["saturated_merit_count"] = saturated_merit_count
    except Exception as exc:
        details["diagnostic_error"] = str(exc)
    return details


def _count_bad_blank_fields(rows: list[dict[str, Any]]) -> int:
    from opticcopilot.zemax.merit import _is_bad_numeric

    count = 0
    for row in rows:
        if "BLNK" not in str(row.get("type", "")).upper():
            continue
        for field in ("value", "contribution"):
            if _is_bad_numeric(row.get(field)):
                count += 1
    return count


def _count_bad_dmfs_fields(rows: list[dict[str, Any]]) -> int:
    from opticcopilot.zemax.merit import _is_bad_numeric

    count = 0
    for row in rows:
        if "DMFS" not in str(row.get("type", "")).upper():
            continue
        for field in ("value", "contribution"):
            if _is_bad_numeric(row.get(field)):
                count += 1
    return count


def _write_invalid_merit_diagnostic(diagnostic: dict[str, Any]) -> str:
    diagnostics_dir = Path("data/diagnostics")
    diagnostics_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = diagnostics_dir / f"invalid_merit_{stamp}.json"
    path.write_text(
        json.dumps(diagnostic, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return str(path.resolve())


def _json_safe_number(value: float) -> float | str:
    if math.isnan(value):
        return "nan"
    if math.isinf(value):
        return "inf" if value > 0 else "-inf"
    return value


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
) -> ToolResult[OptimizationResult]:
    """Run local (Damped Least Squares) optimization on the given system.

    Args:
        system: Optical system interface (or connection wrapper).
        algorithm: Optimization algorithm name. Supported:
            ``"damped_least_squares"``, ``"orthogonal_descent"``.
        max_cycles: Maximum number of optimization cycles.

    Returns:
        ToolResult containing OptimizationResult on success, or error.
    """
    logger.info(
        "Starting local optimization",
        algorithm=algorithm,
        max_cycles=max_cycles,
    )

    algo_enum = _ALGORITHM_MAP.get(algorithm)
    if algo_enum is None:
        return ToolResult.fail(StructuredError(
            code=capability_not_supported,
            message=f"Unsupported optimization algorithm: {algorithm}",
        ))

    try:
        initial_merit = get_merit_function_value(system)
    except (ZemaxSystemError, AttributeError, RuntimeError, OSError, TypeError, ValueError) as exc:
        logger.error(
            "Failed to get initial merit function value",
            error=str(exc),
            error_type=type(exc).__name__,
        )
        return ToolResult.fail(StructuredError(
            code=capability_not_supported,
            message=f"Failed to evaluate initial merit function: {exc}",
        ))

    logger.debug("Initial merit value", initial_merit=initial_merit)
    invalid_reason = _invalid_merit_reason(initial_merit)
    if invalid_reason is not None:
        return _invalid_merit_failure(system, "Initial", initial_merit, invalid_reason)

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
        return ToolResult.fail(StructuredError(
            code=capability_not_supported,
            message=f"Local optimization failed: {exc}",
        ))

    improved = final_merit < initial_merit
    invalid_reason = _invalid_merit_reason(final_merit)
    if invalid_reason is not None:
        return _invalid_merit_failure(system, "Final", final_merit, invalid_reason)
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
    return ToolResult.ok(result)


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
        zosapi_algo = getattr(
            ZOSAPI.Tools.Optimization.OptimizationAlgorithm,
            algorithm.name,
            ZOSAPI.Tools.Optimization.OptimizationAlgorithm.DampedLeastSquares,
        )
        optimizer.Algorithm = zosapi_algo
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
    finally:
        try:
            optimizer.Close()
        except Exception:
            pass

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
    invalid_reason = _invalid_merit_reason(initial_merit)
    if invalid_reason is not None:
        return _invalid_merit_failure(system, "Initial", initial_merit, invalid_reason)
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
    try:
        final_merit = get_merit_function_value(system)
    except (ZemaxSystemError, AttributeError, RuntimeError, OSError, TypeError, ValueError) as exc:
        return ToolResult.fail(StructuredError(
            code=capability_not_supported,
            message=f"Failed to evaluate final merit function: {exc}",
        ))
    invalid_reason = _invalid_merit_reason(final_merit)
    if invalid_reason is not None:
        return _invalid_merit_failure(system, "Final Hammer", final_merit, invalid_reason)
    improved = final_merit < initial_merit
    return ToolResult.ok(OptimizationResult(
        initial_merit=float(initial_merit),
        final_merit=final_merit,
        iterations=0,
        improved=improved,
        timeout_seconds=timeout_seconds,
        tool_run_count=1,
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
    invalid_reason = _invalid_merit_reason(initial_merit)
    if invalid_reason is not None:
        return _invalid_merit_failure(system, "Initial", initial_merit, invalid_reason)
    sys = _unwrap_system(system)
    try:
        final_merit, iterations = _run_global_search_zosapi(
            sys,
            initial_merit=float(initial_merit),
            timeout_seconds=timeout_seconds,
        )
    except (AttributeError, RuntimeError, OSError) as exc:
        return ToolResult.fail(StructuredError(
            code=capability_not_supported,
            message=f"Global search failed: {exc}",
        ))
    invalid_reason = _invalid_merit_reason(final_merit)
    if invalid_reason is not None:
        return _invalid_merit_failure(system, "Final Global Search", final_merit, invalid_reason)
    improved = final_merit < initial_merit
    return ToolResult.ok(OptimizationResult(
        initial_merit=float(initial_merit),
        final_merit=final_merit,
        iterations=iterations,
        improved=improved,
        timeout_seconds=timeout_seconds,
        tool_run_count=1,
    ))


def _run_global_search_zosapi(
    system: Any,
    *,
    initial_merit: float,
    timeout_seconds: int,
) -> tuple[float, int]:
    """Run v242 global optimization and load the best saved candidate if valid.

    OpticStudio v242's global optimizer writes saved candidates to sibling
    ``GLOPT_*.zmx`` files and exposes their merit values through
    ``CurrentMeritFunction(index)``.  It does not automatically write the best
    candidate back to the active system, so we explicitly load the best
    improving candidate and verify the active MFE merit afterward.
    """
    if hasattr(system.Tools, "OpenGlobalOptimization"):
        global_search = system.Tools.OpenGlobalOptimization()
    elif hasattr(system.Tools, "OpenGlobalSearch"):
        global_search = system.Tools.OpenGlobalSearch()
    else:
        raise ZemaxSystemError(
            "Global optimization is not available on this ZOS-API Tools object: "
            "neither OpenGlobalOptimization nor OpenGlobalSearch exists"
        )

    snapshot_path = _save_temporary_system_snapshot(system, prefix="global_search_before_")
    candidate_dir = _system_file_directory(system)
    before_candidates = _snapshot_global_candidate_files(candidate_dir)
    merit_slots: list[tuple[int, float]] = []
    iterations = 0
    try:
        _configure_global_search(global_search, timeout_seconds)
        global_search.RunAndWaitWithTimeout(timeout_seconds)
        try:
            global_search.Cancel()
        except Exception:
            pass
        try:
            global_search.WaitForCompletion()
        except Exception:
            pass
        merit_slots = _read_global_merit_slots(global_search)
        iterations = int(getattr(global_search, "Systems", 0) or 0)
    finally:
        try:
            global_search.Close()
        except Exception:
            pass

    generated_candidates = _new_global_candidate_files(candidate_dir, before_candidates)
    best_candidate = _best_global_candidate(
        generated_candidates,
        merit_slots,
        initial_merit=initial_merit,
    )
    keep_snapshot = False
    try:
        if best_candidate is None:
            system.LoadFile(str(snapshot_path), False)
            keep_snapshot = True
            return get_merit_function_value(system), iterations
        system.LoadFile(str(best_candidate), False)
        final_merit = get_merit_function_value(system)
        if final_merit >= initial_merit:
            system.LoadFile(str(snapshot_path), False)
            keep_snapshot = True
            final_merit = get_merit_function_value(system)
        else:
            accepted_path = _temporary_system_path(prefix="global_search_accepted_")
            system.SaveAs(str(accepted_path))
        return final_merit, iterations
    finally:
        _cleanup_global_candidate_files(generated_candidates)
        if not keep_snapshot:
            try:
                snapshot_path.unlink(missing_ok=True)
            except Exception:
                pass


def _configure_global_search(global_search: Any, timeout_seconds: int) -> None:
    try:
        import ZOSAPI  # type: ignore[import-not-found]

        global_search.Algorithm = (
            ZOSAPI.Tools.Optimization.OptimizationAlgorithm.DampedLeastSquares
        )
        global_search.NumberToSave = (
            ZOSAPI.Tools.Optimization.OptimizationSaveCount.Save_10
        )
    except Exception:
        pass
    try:
        global_search.NumberOfCores = min(
            int(getattr(global_search, "MaxCores", 8) or 8),
            8,
        )
    except Exception:
        pass
    try:
        global_search.TargetRunTimeM = max(float(timeout_seconds) / 60.0, 0.05)
    except Exception:
        pass


def _read_global_merit_slots(global_search: Any, max_slots: int = 10) -> list[tuple[int, float]]:
    merits: list[tuple[int, float]] = []
    for index in range(1, max_slots + 1):
        value: Any = None
        try:
            value = global_search.CurrentMeritFunction(index)
        except Exception:
            try:
                value = getattr(global_search, f"CurrentMeritFunction{index:02d}")
            except Exception:
                value = None
        try:
            merit = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(merit):
            merits.append((index, merit))
    return merits


def _system_file_directory(system: Any) -> Path | None:
    try:
        system_file = str(getattr(system, "SystemFile", "") or "")
    except Exception:
        return None
    if not system_file:
        return None
    parent = Path(system_file).parent
    return parent if parent.exists() else None


def _snapshot_global_candidate_files(candidate_dir: Path | None) -> dict[Path, int]:
    if candidate_dir is None:
        return {}
    return {
        path.resolve(): path.stat().st_mtime_ns
        for path in candidate_dir.glob("GLOPT_*.zmx")
        if path.is_file()
    }


def _new_global_candidate_files(
    candidate_dir: Path | None,
    before_candidates: dict[Path, int],
) -> list[Path]:
    if candidate_dir is None:
        return []
    candidates: list[Path] = []
    for path in candidate_dir.glob("GLOPT_*.zmx"):
        if not path.is_file():
            continue
        resolved = path.resolve()
        try:
            mtime = path.stat().st_mtime_ns
        except OSError:
            continue
        if before_candidates.get(resolved) != mtime:
            candidates.append(path)
    return sorted(candidates)


def _best_global_candidate(
    candidates: list[Path],
    merit_slots: list[tuple[int, float]],
    *,
    initial_merit: float,
) -> Path | None:
    if not candidates or not merit_slots:
        return None
    by_slot: dict[int, Path] = {}
    for path in candidates:
        match = re.search(r"_(\d{3})\.zmx$", path.name, flags=re.IGNORECASE)
        if not match:
            continue
        slot = int(match.group(1))
        previous = by_slot.get(slot)
        if previous is None or path.stat().st_mtime_ns >= previous.stat().st_mtime_ns:
            by_slot[slot] = path
    improving = [
        (merit, slot, by_slot[slot])
        for slot, merit in merit_slots
        if slot in by_slot and merit < initial_merit
    ]
    if not improving:
        return None
    improving.sort(key=lambda item: item[0])
    return improving[0][2]


def _save_temporary_system_snapshot(system: Any, *, prefix: str) -> Path:
    snapshot_path = _temporary_system_path(prefix=prefix)
    system.SaveAs(str(snapshot_path))
    return snapshot_path


def _temporary_system_path(*, prefix: str) -> Path:
    temp_dir = Path(tempfile.gettempdir()) / "opticcopilot_zemax"
    temp_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    return temp_dir / f"{prefix}{stamp}.zmx"


def _cleanup_global_candidate_files(candidates: list[Path]) -> None:
    for path in candidates:
        try:
            path.unlink(missing_ok=True)
        except Exception:
            logger.debug("Failed to remove global candidate file", path=str(path))
