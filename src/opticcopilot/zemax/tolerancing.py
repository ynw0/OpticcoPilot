"""Tolerance analysis via ZOS-API — sensitivity, Monte Carlo, yield prediction.

Official ZOS-API pattern (from Zemax example 14):
  tol = TheSystem.Tools.OpenTolerancing()
  tol.SetTolerance(...)
  tol.RunAndWaitForCompletion()
  results = tol.GetResults()
"""

from __future__ import annotations
from typing import Any
from opticcopilot.core.logging_config import get_logger

logger = get_logger(__name__)

def run_sensitivity_analysis(system: Any) -> dict:
    """Run sensitivity analysis — which tolerances matter most.
    Returns ranked list of sensitive parameters.
    """
    try:
        tol = system.Tools.OpenTolerancing()
        tol.Criterion = 2  # MTF
        tol.Sampling = 4   # 128x128
        tol.Fields = 1     # All fields
        tol.RunAndWaitForCompletion()
        results = tol.GetResults()
        tol.Close()
        return {"sensitivity_ranks": _parse_sensitivity(results), "status": "complete"}
    except Exception as e:
        logger.warning(f"Sensitivity analysis failed: {e}")
        return {"status": "unavailable", "error": str(e)}

def run_monte_carlo(system: Any, trials: int = 200) -> dict:
    """Run Monte Carlo tolerance analysis.
    Returns 90%/50%/10% probability MTF and yield estimate.
    """
    try:
        from opticcopilot.zemax.merit import get_merit_function_value
        initial = get_merit_function_value(system)
        
        tol = system.Tools.OpenTolerancing()
        tol.NumberOfCycles = trials
        tol.Criterion = 2  # MTF
        tol.RunAndWaitForCompletion()
        results = tol.GetResults()
        tol.Close()
        
        return {
            "trials": trials,
            "initial_merit": initial,
            "mtf_90pct": getattr(results, 'MTFAt90Percent', 0),
            "mtf_50pct": getattr(results, 'MTFAt50Percent', 0),
            "mtf_10pct": getattr(results, 'MTFAt10Percent', 0),
            "estimated_yield": getattr(results, 'EstimatedYield', 0),
        }
    except Exception as e:
        return {"status": "unavailable", "error": str(e)}

def set_default_tolerances(system: Any, grade: str = "standard") -> None:
    """Disabled legacy default tolerance grades.

    Tolerance values must be proposed by the AI and confirmed by the user before
    they are written to Zemax. This function remains only as a compatibility
    guard so old callers fail explicitly instead of applying hidden defaults.
    """
    raise RuntimeError(
        "Default tolerance grades are disabled. Provide explicit user-confirmed "
        "tolerance values through an AI-reviewed tolerance plan."
    )

def estimate_yield(system: Any, mtf_target: float | None, trials: int = 500) -> dict:
    """Estimate production yield against an explicit MTF target."""
    if mtf_target is None:
        raise ValueError("mtf_target is required for yield estimation")
    target = float(mtf_target)
    mc = run_monte_carlo(system, trials=min(trials, 200))
    if mc.get("status") == "unavailable":
        return mc
    mtf_90 = mc.get("mtf_90pct", 0)
    yield_ok = mtf_90 >= target
    return {
        "mtf_target": target,
        "mtf_90pct": mtf_90,
        "yield_pass": yield_ok,
        "recommendation": None,
        "requires_ai_interpretation": True,
    }

def _parse_sensitivity(results: Any) -> list[dict]:
    """Parse real ZOS-API tolerance sensitivity results.
    
    ZOS-API returns tolerance results with:
    - WorstCaseCriteria (list of criteria values)
    - SensitivityData (list of sensitivity values per tolerance)
    - Each tolerance has: Type, Surface1, Surface2, Value, Criterion, Change
    """
    try:
        ranks = []
        # Try to get real sensitivity data from ZOS-API results
        n = getattr(results, 'NumberOfResults', 0)
        if n > 0 and hasattr(results, 'GetResult'):
            for i in range(1, min(n + 1, 21)):
                try:
                    result = results.GetResult(i)
                    ranks.append({
                        "index": i,
                        "type": str(getattr(result, 'ToleranceType', '')),
                        "surface1": getattr(result, 'Surface1', 0),
                        "surface2": getattr(result, 'Surface2', 0),
                        "value": getattr(result, 'ToleranceValue', 0),
                        "criterion": getattr(result, 'Criterion', 0),
                        "change": getattr(result, 'ChangeInCriterion', 0),
                        "sensitivity": abs(getattr(result, 'ChangeInCriterion', 0)),
                    })
                except Exception:
                    continue
        return sorted(ranks, key=lambda x: x.get("sensitivity", 0), reverse=True)
    except Exception:
        return []
