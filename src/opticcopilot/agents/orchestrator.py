"""AgentOrchestrator for sequential multi-agent execution in OpticCopilot.

Executes a list of agents sequentially, passing each agent's result data
forward as context for the next agent. Aggregates all outputs and stops on
first failure (or skips based on config).
"""

from __future__ import annotations

from typing import Any

from opticcopilot.agents.base import (
    AgentResult,
    TaskContext,
)


class AgentOrchestrator:
    """Orchestrates sequential execution of agents with context passing.

    Each agent receives the merged context of all previous agents' results.
    Execution halts on the first agent that reports failure (or continues if
    on_failure="skip").
    """

    def __init__(self, agents: list[tuple[str, Any]], config: dict | None = None) -> None:
        """Initialize with a list of agents and optional config.

        Args:
            agents: Ordered list of (name, agent_instance) tuples.
            config: Optional config dict with "on_failure" key.
                   Values: "abort" (default) or "skip".

        Raises:
            ValueError: If config["on_failure"] is not "abort" or "skip".
        """
        self.agents = agents
        config = config or {}
        on_failure = config.get("on_failure", "abort")
        if on_failure not in ("abort", "skip"):
            raise ValueError('Must be "skip" or "abort"')
        self.on_failure = on_failure

    def execute(self, task: TaskContext, llm_client: Any | None = None) -> AgentResult:
        """Execute agents in sequence, passing results as context.

        Args:
            task: Initial TaskContext for the first agent.
            llm_client: Optional LLM client for LLMAgentProtocol agents.

        Returns:
            AgentResult with aggregated success, data, and messages.
        """
        aggregated_data: dict[str, Any] = {}
        all_messages: list[str] = []
        all_errors: list[str] = []
        overall_success = True
        exception_occurred = False

        # Create a working copy of task to avoid mutating original
        current_task = TaskContext(
            goal=task.goal,
            constraints=dict(task.constraints),
            context=dict(task.context),
            tool_registry=task.tool_registry,
            llm_context=dict(task.llm_context),
            use_llm=task.use_llm,
        )

        for name, agent in self.agents:
            task_copy = TaskContext(
                goal=current_task.goal,
                constraints=dict(current_task.constraints),
                context=dict(current_task.context),
                tool_registry=current_task.tool_registry,
                llm_context=dict(current_task.llm_context),
                use_llm=current_task.use_llm,
            )

            agent_result: AgentResult
            try:
                if hasattr(agent, "execute") and callable(getattr(agent, "execute")):
                    agent_result = agent.execute(task_copy)
                elif (
                    hasattr(agent, "execute_with_llm")
                    and callable(getattr(agent, "execute_with_llm"))
                ):
                    if llm_client is None:
                        agent_result = AgentResult(
                            success=False,
                            data={},
                            errors=["does not implement AgentProtocol"],
                            messages=[],
                        )
                    else:
                        llm_result = agent.execute_with_llm(task_copy, llm_client)
                        agent_result = AgentResult(
                            success=True,
                            data={
                                "final_response": llm_result.final_response,
                                "tokens_used": llm_result.tokens_used,
                                "cost": llm_result.cost,
                            },
                            errors=[],
                            messages=[],
                        )
                else:
                    agent_result = AgentResult(
                        success=False,
                        data={},
                        errors=["does not implement AgentProtocol"],
                        messages=[],
                    )
            except Exception as e:
                exception_occurred = True
                agent_result = AgentResult(
                    success=False,
                    data={},
                    errors=[str(e)],
                    messages=[],
                )

            all_messages.extend(agent_result.messages)
            all_errors.extend(agent_result.errors)

            if agent_result.success:
                aggregated_data[name] = agent_result.data
                # Pass result.data to next agent's context["previous_result"]
                current_task.context["previous_result"] = agent_result.data
            else:
                overall_success = False
                # For agent-returned failures, add to data
                # For exceptions, don't add to data
                if not exception_occurred:
                    aggregated_data[name] = agent_result.data
                if self.on_failure == "abort":
                    break

            exception_occurred = False  # Reset for next agent

        return AgentResult(
            success=overall_success,
            data=aggregated_data,
            errors=all_errors,
            messages=all_messages,
        )
