"""Core domain types and protocols."""

from opticcopilot.core.llm import LLMClient
from opticcopilot.core.logging_config import (
    bind_contextvars,
    clear_contextvars,
    setup_logging,
)
from opticcopilot.core.pipeline import run_design_pipeline

__all__ = [
    "setup_logging",
    "bind_contextvars",
    "clear_contextvars",
    "LLMClient",
    "run_design_pipeline",
    "OptimizationLoop",
    "run_batch_strategies",
    "auto_optimize",
]

# Phase 8-11: AI Chief Designer modules
from opticcopilot.core.requirements import DesignRequirements, parse_requirements
from opticcopilot.core.design_loop import DesignLoop, LoopState
from opticcopilot.core.design_comparison import compare_designs, DesignMetrics
from opticcopilot.core.batch_optimizer import run_batch_strategies, auto_optimize
from opticcopilot.core.optimization_loop import OptimizationLoop
