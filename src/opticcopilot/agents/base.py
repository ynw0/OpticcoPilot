"""Base agent protocol and types for OpticCopilot."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field


class TaskContext(BaseModel):
    """Context passed to an agent for task execution."""

    goal: str = Field(..., description="The goal or objective to accomplish")
    constraints: dict[str, Any] = Field(
        default_factory=dict, description="Constraints and boundaries for the task"
    )
    context: dict[str, Any] = Field(
        default_factory=dict, description="Additional context information"
    )
    tool_registry: Any = Field(
        default=None, description="Registry of available tools for the agent"
    )
    llm_context: dict[str, Any] = Field(
        default_factory=dict,
        description="LLM context: system prompt, history, etc.",
    )
    use_llm: bool = Field(
        default=True,
        description="Whether to use LLM execution (False for fallback)",
    )


class AgentResult(BaseModel):
    """Result returned from an agent after task execution."""

    success: bool = Field(..., description="Whether the task was completed successfully")
    data: dict[str, Any] = Field(
        default_factory=dict, description="Output data from the task"
    )
    errors: list[str] = Field(
        default_factory=list, description="List of errors encountered during execution"
    )
    next_agent: str | None = Field(
        default=None, description="Name of the next agent to delegate to, if any"
    )
    messages: list[str] = Field(
        default_factory=list, description="Human-readable messages from the agent"
    )


@runtime_checkable
class AgentProtocol(Protocol):
    """Protocol defining the interface for OpticCopilot agents."""

    def execute(self, task: TaskContext) -> AgentResult:
        """Execute the agent's task with the given context.

        Args:
            task: The task context containing goal, constraints, and tools.

        Returns:
            AgentResult with success status, data, errors, and next_agent.
        """
        ...


class AgentError(Exception):
    """Base exception for agent-related errors."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        """Initialize an AgentError.

        Args:
            message: The error message.
            details: Additional error details as a dictionary.
        """
        super().__init__(message)
        self.message = message
        self.details = details or {}


class LLMExecutionResult(BaseModel):
    """Result of LLM-based agent execution."""

    thought_process: str = Field(
        default="", description="LLM's reasoning/chain-of-thought"
    )
    tool_calls: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Tool calls made by LLM",
    )
    final_response: str = Field(
        default="", description="Final text response from LLM"
    )
    tokens_used: int = Field(default=0, description="Total tokens consumed")
    cost: float = Field(default=0.0, description="Estimated cost in USD")
    execution_mode: str = Field(default="llm", description="Execution path used")
    warnings: list[str] = Field(
        default_factory=list,
        description="Visible warnings such as AI fallback or degraded execution",
    )
    data: dict[str, Any] = Field(
        default_factory=dict,
        description="Structured data produced by the LLM agent",
    )


@runtime_checkable
class LLMAgentProtocol(Protocol):
    """Protocol for LLM-capable agents."""

    def execute_with_llm(
        self, task: TaskContext, llm_client: Any
    ) -> LLMExecutionResult:
        """Execute agent with LLM.

        Args:
            task: TaskContext with goal, constraints, llm_context, and use_llm.
            llm_client: Client for LLM calls (e.g., litellm wrapped client).

        Returns:
            LLMExecutionResult with thought_process, tool_calls, final_response,
            tokens_used, and cost.
        """
        ...
