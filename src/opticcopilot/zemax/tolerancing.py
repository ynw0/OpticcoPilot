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
    """Apply default tolerance settings by manufacturing grade.
    Grades: precision, standard, commercial
    """
    grades = {
        "precision": {"radius": 0.001, "thickness": 0.01, "decenter": 0.005, "tilt": 0.5, "irregularity": 0.2, "index": 0.0001, "abbe": 0.3},
        "standard":  {"radius": 0.002, "thickness": 0.03, "decenter": 0.02,  "tilt": 2.0, "irregularity": 0.5, "index": 0.0005, "abbe": 0.5},
        "commercial":{"radius": 0.005, "thickness": 0.05, "decenter": 0.05,  "tilt": 5.0, "irregularity": 1.0, "index": 0.001,  "abbe": 0.8},
    }
    g = grades.get(grade, grades["standard"])
    try:
        tol = system.Tools.OpenTolerancing()
        tol.SetTolerance(1, g["radius"])     # TRAD
        tol.SetTolerance(2, g["thickness"])  # TTHI
        tol.SetTolerance(3, g["decenter"])    # TEDR
        tol.SetTolerance(4, g["tilt"])        # TETX
        tol.SetTolerance(6, g["irregularity"])# TIRR
        tol.SetTolerance(8, g["index"])       # TIND
        tol.SetTolerance(9, g["abbe"])        # TABB
        tol.Close()
        logger.info(f"Applied {grade} tolerances")
    except Exception as e:
        logger.warning(f"Failed to set tolerances: {e}")

def estimate_yield(system: Any, mtf_target: float = 0.3, trials: int = 500) -> dict:
    """Estimate production yield against MTF target."""
    mc = run_monte_carlo(system, trials=min(trials, 200))
    if mc.get("status") == "unavailable":
        return mc
    mtf_90 = mc.get("mtf_90pct", 0)
    yield_ok = mtf_90 >= mtf_target
    return {
        "mtf_target": mtf_target,
        "mtf_90pct": mtf_90,
        "yield_pass": yield_ok,
        "recommendation": "Tolerances acceptable" if yield_ok else "Tighten tolerances or relax MTF target"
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
