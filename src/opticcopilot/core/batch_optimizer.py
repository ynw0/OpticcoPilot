"""Batch optimization — run multiple strategies in parallel, pick best result."""

from __future__ import annotations
from typing import Any
from opticcopilot.core.logging_config import get_logger
from opticcopilot.zemax.exceptions import ZemaxConnectionError, ZemaxSystemError

logger = get_logger(__name__)

def run_batch_strategies(system: Any, strategies: list[dict] = None) -> dict:
    """Run multiple optimization strategies and return the best result.
    
    Each strategy is a dict with:
        - name: strategy identifier
        - type: 'local', 'hammer', 'global'
        - merit_weights: optional dict of operand weight overrides
        - variables: list of parameters to vary
    """
    if strategies is None:
        strategies = [
            {"name": "DLS_default", "type": "local", "cycles": 10},
            {"name": "DLS_mtf_heavy", "type": "local", "cycles": 10, "mtf_weight": 2.0},
            {"name": "Hammer_10s", "type": "hammer", "timeout": 10},
            {"name": "Hammer_30s", "type": "hammer", "timeout": 30},
            {"name": "DLS_then_Hammer", "type": "sequential", "cycles": 5, "hammer_timeout": 15},
        ]
    
    results = []
    try:
        from opticcopilot.zemax.merit import get_merit_function_value
        from opticcopilot.zemax.optimizer import run_local_optimization, run_hammer_optimization
    except ImportError as e:
        logger.error("Zemax modules not available: %s", e)
        return {
            "baseline_merit": None,
            "strategies_tried": 0,
            "results": [],
            "best_strategy": None,
            "best_merit": None,
            "total_improvement": 0,
            "error": f"Zemax not available: {e}",
        }

    try:
        baseline = get_merit_function_value(system)
    except (ZemaxConnectionError, ZemaxSystemError) as e:
        logger.error("Zemax connection failed: %s", e)
        return {
            "baseline_merit": None,
            "strategies_tried": 0,
            "results": [],
            "best_strategy": None,
            "best_merit": None,
            "total_improvement": 0,
            "error": f"Zemax connection failed: {e}",
        }

    for strategy in strategies:
        try:
            name = strategy["name"]
            stype = strategy["type"]

            if stype == "local":
                result = run_local_optimization(system, max_cycles=strategy.get("cycles", 10))
                if not result.success or not result.data:
                    raise ZemaxSystemError(
                        result.error.get("message", "local optimization failed")
                        if result.error else "local optimization failed"
                    )
                final = result.data.final_merit

            elif stype == "hammer":
                timeout = strategy.get("timeout", 10)
                result = run_hammer_optimization(system, timeout_seconds=timeout)
                final = result.data.final_merit if result.success and result.data else baseline

            elif stype == "sequential":
                cycles = strategy.get("cycles", 5)
                hammer_timeout = strategy.get("hammer_timeout", 15)
                result1 = run_local_optimization(system, max_cycles=cycles)
                result2 = run_hammer_optimization(system, timeout_seconds=hammer_timeout)
                final = (
                    result2.data.final_merit
                    if result2.success and result2.data
                    else result1.data.final_merit if result1.success and result1.data else baseline
                )

            else:
                continue

            results.append({
                "strategy": name,
                "final_merit": final,
                "improvement": baseline - final,
            })
        except Exception as e:
            results.append({"strategy": strategy.get("name", "unknown"), "error": str(e)})

    # Find best
    best = min(results, key=lambda x: x.get("final_merit", float('inf'))) if results else {}

    return {
        "baseline_merit": baseline,
        "strategies_tried": len(results),
        "results": results,
        "best_strategy": best.get("strategy"),
        "best_merit": best.get("final_merit"),
        "total_improvement": baseline - best.get("final_merit", baseline),
    }

def auto_optimize(system: Any, target_improvement: float = 0.1) -> dict:
    """Automatically try strategies until target improvement is reached."""
    result = run_batch_strategies(system)
    improvement = result.get("total_improvement", 0)
    
    if improvement < target_improvement:
        logger.info(
            "Improvement %.4f < target %.4f, trying harder...",
            improvement,
            target_improvement,
        )
        result = run_batch_strategies(
            system,
            strategies=[
                {"name": "Hammer_60s", "type": "hammer", "timeout": 60},
                {
                    "name": "DLS_20cyc_then_Hammer_30s",
                    "type": "sequential",
                    "cycles": 20,
                    "hammer_timeout": 30,
                },
            ],
        )
    
    return result
