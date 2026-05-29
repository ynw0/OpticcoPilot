"""Agent exports for OpticCopilot."""

from __future__ import annotations

from opticcopilot.agents.analysis import AnalysisAgent
from opticcopilot.agents.base import (
    AgentError,
    AgentProtocol,
    AgentResult,
    LLMAgentProtocol,
    LLMExecutionResult,
    TaskContext,
)
from opticcopilot.agents.knowledge import KnowledgeAgent
from opticcopilot.agents.lens_architect import LensArchitectAgent
from opticcopilot.agents.optimization import OptimizationAgent
from opticcopilot.agents.orchestrator import AgentOrchestrator
from opticcopilot.agents.planner import PlannerAgent
from opticcopilot.agents.report import ReportAgent
from opticcopilot.agents.review import ReviewAgent
from opticcopilot.agents.zemax_operator import ZemaxOperatorAgent

__all__ = [
    "AgentProtocol",
    "LLMAgentProtocol",
    "TaskContext",
    "AgentResult",
    "LLMExecutionResult",
    "AgentError",
    "AgentOrchestrator",
    "PlannerAgent",
    "ZemaxOperatorAgent",
    "AnalysisAgent",
    "LensArchitectAgent",
    "OptimizationAgent",
    "KnowledgeAgent",
    "ReportAgent",
    "ReviewAgent",
]
