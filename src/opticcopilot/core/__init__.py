"""Core domain types and protocols."""

from opticcopilot.core.llm import LLMClient
from opticcopilot.core.logging_config import (
    bind_contextvars,
    clear_contextvars,
    setup_logging,
)
from opticcopilot.core.requirements import DesignRequirements, parse_requirements
from opticcopilot.core.decisions import DecisionOption, DecisionPoint, DecisionResponse
from opticcopilot.core.design_loop import DesignLoop, LoopState
from opticcopilot.core.design_comparison import compare_designs, DesignMetrics

__all__ = [
    "setup_logging",
    "bind_contextvars",
    "clear_contextvars",
    "LLMClient",
    "run_design_pipeline",
    "OptimizationLoop",
    "run_batch_strategies",
    "auto_optimize",
    "DesignRequirements",
    "DecisionOption",
    "DecisionPoint",
    "DecisionResponse",
    "parse_requirements",
    "DesignLoop",
    "LoopState",
    "compare_designs",
    "DesignMetrics",
]

_LAZY_EXPORTS = {
    "run_design_pipeline": ("opticcopilot.core.pipeline", "run_design_pipeline"),
    "run_batch_strategies": ("opticcopilot.core.batch_optimizer", "run_batch_strategies"),
    "auto_optimize": ("opticcopilot.core.batch_optimizer", "auto_optimize"),
    "OptimizationLoop": ("opticcopilot.core.optimization_loop", "OptimizationLoop"),
}


def __getattr__(name: str):
    """Load heavier core exports only when requested."""
    if name not in _LAZY_EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    from importlib import import_module

    module_name, attr_name = _LAZY_EXPORTS[name]
    value = getattr(import_module(module_name), attr_name)
    globals()[name] = value
    return value
