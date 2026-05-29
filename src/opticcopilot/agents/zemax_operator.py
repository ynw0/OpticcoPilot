"""ZemaxOperatorAgent for OpticCopilot.

Executes plans by dispatching tool calls through the ToolRegistry.
Aggregates results and handles failures gracefully.
Supports LLM-guided execution with per-step review.
"""

from __future__ import annotations

import json
from typing import Any

import structlog

from opticcopilot.agents.base import (
    AgentResult,
    LLMExecutionResult,
    TaskContext,
)
from opticcopilot.tools.registry import ToolRegistry
from opticcopilot.tools.tool_router import ToolRouter

logger = structlog.get_logger(__name__)

_SYSTEM_PROMPT = (
    "You are a workflow controller for an optical engineering agent.\n"
    "After each tool execution, review the result and decide the next action.\n"
    "Available actions:\n"
    "- 'continue': proceed to the next step in the plan\n"
    "- 'stop': halt execution (e.g., critical failure or goal achieved early)\n"
    "- 'retry': re-run the current step (e.g., transient failure)\n\n"
    "Respond with a JSON object containing exactly two keys:\n"
    '{"action": "continue|stop|retry", "reason": "brief explanation"}'
)

_MAX_ITERATIONS = 10


class ZemaxOperatorAgent:
    """Agent that executes tool plans via the ToolRegistry.

    Supports both linear execution (:meth:`execute`) and LLM-guided
    execution (:meth:`execute_with_llm`).  The latter reviews each
    tool result with an LLM and can decide to continue, stop, or retry.
    """

    def execute(self, task: TaskContext) -> AgentResult:
        """Execute a plan of tool calls.

        Args:
            task: TaskContext with plan and tool_registry.

        Returns:
            AgentResult with aggregated results.
        """
        plan = task.context.get("plan", [])
        registry = task.context.get("tool_registry")

        if not registry:
            return AgentResult(
                success=False,
                errors=["No tool_registry provided in context"],
            )

        if not isinstance(registry, (ToolRegistry, ToolRouter)):
            return AgentResult(
                success=False,
                errors=["tool_registry is not a ToolRegistry or ToolRouter instance"],
            )

        results: list[dict] = []
        success_count = 0
        failure_count = 0
        errors: list[str] = []

        for step in plan:
            tool_name = step.get("tool", "")
            args = step.get("args", {})

            try:
                result = registry.call(tool_name, **args)
                results.append({
                    "step": step.get("step", 0),
                    "tool": tool_name,
                    "success": result.success,
                    "data": result.data,
                    "error": result.error,
                })
                if result.success:
                    success_count += 1
                else:
                    failure_count += 1
                    if result.error:
                        errors.append(f"{tool_name}: {result.error.get('message', 'unknown')}")
            except Exception as e:
                failure_count += 1
                errors.append(f"{tool_name}: {str(e)}")
                results.append({
                    "step": step.get("step", 0),
                    "tool": tool_name,
                    "success": False,
                    "error": str(e),
                })

        return AgentResult(
            success=(failure_count == 0),
            data={
                "results": results,
                "success_count": success_count,
                "failure_count": failure_count,
            },
            errors=errors,
            messages=[
                f"Executed {len(plan)} steps: {success_count} success, "
                f"{failure_count} failure"
            ],
        )

    def execute_with_llm(
        self, task: TaskContext, llm_client: Any
    ) -> LLMExecutionResult:
        """Execute a plan with LLM review after each tool step.

        The LLM reviews each tool result and decides whether to
        *continue* to the next step, *stop* execution, or *retry*
        the current step.  Falls back to linear :meth:`execute` when
        ``task.use_llm`` is ``False`` or the LLM client is unavailable.

        Args:
            task: TaskContext containing ``plan``, ``tool_registry``,
                ``use_llm``, and optional ``llm_context``.
            llm_client: Client with a ``complete(messages, tools=None) -> dict``
                method (e.g. :class:`~opticcopilot.core.llm.LLMClient`).

        Returns:
            LLMExecutionResult with thought process, tool calls, final
            response, token usage, and cost.
        """
        if not task.use_llm or llm_client is None:
            logger.info("operator_fallback", reason="use_llm_false_or_no_client")
            agent_result = self.execute(task)
            return self._agent_result_to_llm_result(agent_result)

        plan = task.context.get("plan", [])
        registry = task.context.get("tool_registry")

        if not registry or not isinstance(registry, (ToolRegistry, ToolRouter)):
            logger.warning("operator_fallback", reason="invalid_registry")
            agent_result = self.execute(task)
            return self._agent_result_to_llm_result(agent_result)

        if not plan:
            logger.info("operator_empty_plan")
            return LLMExecutionResult(
                thought_process="No plan steps to execute.",
                final_response="Empty plan — nothing to do.",
            )

        results: list[dict] = []
        tool_calls: list[dict] = []
        thoughts: list[str] = []
        total_tokens = 0
        total_cost = 0.0

        step_index = 0
        iteration = 0

        while step_index < len(plan) and iteration < _MAX_ITERATIONS:
            iteration += 1
            step = plan[step_index]
            tool_name = step.get("tool", "")
            args = step.get("args", {})

            try:
                tool_result = registry.call(tool_name, **args)
                step_result = {
                    "step": step.get("step", step_index + 1),
                    "tool": tool_name,
                    "success": tool_result.success,
                    "data": tool_result.data,
                    "error": tool_result.error,
                }
            except Exception as exc:
                step_result = {
                    "step": step.get("step", step_index + 1),
                    "tool": tool_name,
                    "success": False,
                    "error": str(exc),
                }

            results.append(step_result)
            tool_calls.append({
                "step": step_result["step"],
                "tool": tool_name,
                "args": args,
                "result": step_result,
            })

            remaining = len(plan) - step_index - 1
            user_msg = self._build_review_message(step, step_result, remaining)

            messages: list[dict] = [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ]

            llm_context = task.llm_context
            if llm_context.get("history"):
                messages = llm_context["history"] + messages

            # Call LLM
            try:
                llm_response = llm_client.complete(messages=messages)
            except Exception as exc:
                logger.warning(
                    "operator_llm_call_failed",
                    error=str(exc),
                    step=step_index,
                )
                agent_result = self.execute(task)
                return self._agent_result_to_llm_result(agent_result)

            total_tokens += llm_response.get("tokens", 0) or 0
            total_cost += llm_response.get("cost", 0.0) or 0.0

            decision = self._parse_llm_decision(llm_response.get("content", ""))
            action = decision.get("action", "continue")
            reason = decision.get("reason", "")

            logger.info(
                "operator_llm_decision",
                step=step_index,
                action=action,
                reason=reason,
                iteration=iteration,
            )
            thoughts.append(f"Step {step_index + 1} ({tool_name}): {action} — {reason}")

            if action == "stop":
                break
            if action == "retry":
                continue
            step_index += 1

        if iteration >= _MAX_ITERATIONS and step_index < len(plan):
            thoughts.append(f"Max iterations ({_MAX_ITERATIONS}) reached — stopping.")
            logger.warning(
                "operator_max_iterations_reached",
                max_iterations=_MAX_ITERATIONS,
                steps_executed=step_index,
            )

        success_count = sum(1 for r in results if r.get("success"))
        failure_count = len(results) - success_count
        final_msg = (
            f"Executed {len(results)} steps: {success_count} success, "
            f"{failure_count} failure"
        )

        return LLMExecutionResult(
            thought_process="\n".join(thoughts),
            tool_calls=tool_calls,
            final_response=final_msg,
            tokens_used=total_tokens,
            cost=total_cost,
        )

    @staticmethod
    def _build_review_message(
        step: dict, step_result: dict, remaining_steps: int
    ) -> str:
        """Build the user message presenting a tool result to the LLM."""
        tool_name = step.get("tool", "")
        args = step.get("args", {})
        success = step_result.get("success", False)
        data = step_result.get("data")
        error = step_result.get("error")

        lines = [
            f"Step: {step.get('step', 0)}",
            f"Tool: {tool_name}",
            f"Arguments: {json.dumps(args)}",
            f"Success: {success}",
        ]
        if data is not None:
            lines.append(f"Data: {json.dumps(data, default=str)}")
        if error is not None:
            lines.append(f"Error: {json.dumps(error, default=str)}")
        lines.append(f"Remaining steps after this one: {remaining_steps}")
        lines.append("\nDecide the next action: continue, stop, or retry.")
        return "\n".join(lines)

    @staticmethod
    def _parse_llm_decision(content: str) -> dict:
        """Parse the LLM response into a decision dict.

        Expects JSON with ``action`` and ``reason`` keys.
        Falls back to ``continue`` if parsing fails.
        """
        content = content.strip()
        if content.startswith("```"):
            lines = content.splitlines()
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].startswith("```"):
                lines = lines[:-1]
            content = "\n".join(lines).strip()

        try:
            parsed = json.loads(content)
            if isinstance(parsed, dict) and "action" in parsed:
                action = parsed["action"].lower().strip()
                if action in ("continue", "stop", "retry"):
                    return {"action": action, "reason": parsed.get("reason", "")}
        except json.JSONDecodeError:
            pass

        lower = content.lower()
        if "stop" in lower:
            return {"action": "stop", "reason": "Detected 'stop' in response."}
        if "retry" in lower:
            return {"action": "retry", "reason": "Detected 'retry' in response."}
        return {"action": "continue", "reason": "Defaulting to continue."}

    @staticmethod
    def _agent_result_to_llm_result(agent_result: AgentResult) -> LLMExecutionResult:
        """Convert an AgentResult into an LLMExecutionResult."""
        data = agent_result.data or {}
        results = data.get("results", [])
        tool_calls = [
            {
                "step": r.get("step", i + 1),
                "tool": r.get("tool", ""),
                "result": r,
            }
            for i, r in enumerate(results)
        ]
        return LLMExecutionResult(
            thought_process="Linear execution fallback (no LLM review).",
            tool_calls=tool_calls,
            final_response=" ".join(agent_result.messages),
            tokens_used=0,
            cost=0.0,
        )
