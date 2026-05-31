"""PlannerAgent for OpticCopilot.

Decomposes user goals into ordered tool execution plans using keyword matching.
Supports LLM function-calling via execute_with_llm() with rule-based fallback.
"""

from __future__ import annotations

from typing import Any

import structlog

from opticcopilot.agents.base import (
    AgentResult,
    LLMExecutionResult,
    TaskContext,
)
from opticcopilot.tools.function_converter import (
    function_to_tool_call,
    get_all_functions,
)

logger = structlog.get_logger(__name__)

PLANNER_SYSTEM_PROMPT = (
    "You are an expert optical engineering planner. "
    "Your task is to decompose a user's optical design goal into an ordered "
    "sequence of tool calls. Analyze the goal and select the appropriate tools "
    "from the available functions. For each step, call the relevant function "
    "with well-reasoned arguments. Typical workflows include:\n"
    "- Design: create_lens_system → build_merit_function → optimize_lens → "
    "analyze_lens → generate_report\n"
    "- Analysis: analyze_lens → generate_report\n"
    "- Optimization: build_merit_function → optimize_lens → analyze_lens\n"
    "Respond with function calls only. Do not provide explanatory text outside "
    "the function calls."
)


class PlannerAgent:
    """Agent that decomposes goals into tool execution plans."""

    def execute(self, task: TaskContext) -> AgentResult:
        """Decompose goal into a plan of tool calls.

        Args:
            task: TaskContext with goal and available_tools.

        Returns:
            AgentResult with plan in data["plan"].
        """
        if task.use_llm:
            try:
                from opticcopilot.core.llm import get_llm_client

                llm_client = get_llm_client()
                llm_result = self.execute_with_llm(task, llm_client)
                plan = [
                    {"step": i, "tool": tc["name"], "args": tc["arguments"]}
                    for i, tc in enumerate(llm_result.tool_calls, 1)
                ]
                return AgentResult(
                    success=True,
                    data={"plan": plan},
                    errors=[],
                    messages=[llm_result.final_response],
                )
            except Exception as exc:
                logger.warning("planner_llm_failed", error=str(exc))

        goal_lower = task.goal.lower()
        available_tools = task.context.get("available_tools", [])

        if not available_tools:
            available_tools = [
                "create_lens_system",
                "open_lens_file",
                "save_lens_file",
                "analyze_lens",
                "optimize_lens",
                "build_merit_function",
                "scan_parameter",
                "compare_versions",
                "generate_report",
                "search_optical_knowledge",
                "recommend_lens_form",
            ]

        plan: list[dict] = []
        task_with_tools = task.model_copy(
            update={"context": {**task.context, "available_tools": available_tools}}
        )

        if any(kw in goal_lower for kw in ("design", "create", "build", "make")):
            plan = self._design_plan_fallback(task_with_tools)
        elif any(kw in goal_lower for kw in ("analyze", "check", "evaluate", "measure")):
            plan = self._analyze_plan_fallback(task_with_tools)
        elif any(kw in goal_lower for kw in ("optimize", "improve", "better", "reduce")):
            plan = self._optimize_plan_fallback(task_with_tools)
        else:
            plan = self._fallback_plan(available_tools)

        return AgentResult(
            success=True,
            data={"plan": plan},
            errors=[],
            messages=[f"Generated plan with {len(plan)} steps for goal: {task.goal}"],
        )

    def execute_with_llm(
        self, task: TaskContext, llm_client: Any
    ) -> LLMExecutionResult:
        """Execute planning with LLM function-calling, falling back to rule-based execute().

        Args:
            task: TaskContext with goal, constraints, tool_registry, and use_llm flag.
            llm_client: Client for LLM calls (e.g., LLMClient).

        Returns:
            LLMExecutionResult with thought_process, tool_calls, final_response,
            tokens_used, and cost.
        """
        if not task.use_llm:
            logger.info("planner_fallback_rule_based", reason="use_llm=False")
            return self._fallback_to_rule_based(task)

        registry = task.tool_registry
        if registry is None:
            logger.warning("planner_fallback_rule_based", reason="no_tool_registry")
            return self._fallback_to_rule_based(task)

        tools = get_all_functions(registry)
        if not tools:
            logger.warning("planner_fallback_rule_based", reason="no_tools_in_registry")
            return self._fallback_to_rule_based(task)

        messages = [
            {"role": "system", "content": PLANNER_SYSTEM_PROMPT},
            {"role": "user", "content": task.goal},
        ]

        try:
            response = llm_client.complete(messages=messages, tools=tools)
        except Exception as exc:
            logger.warning("planner_fallback_rule_based", reason="llm_exception", error=str(exc))
            return self._fallback_to_rule_based(task)

        if response.get("error"):
            logger.warning(
                "planner_fallback_rule_based",
                reason="llm_error_response",
                error=response["error"],
            )
            return self._fallback_to_rule_based(task)

        tokens_used = response.get("tokens", 0) or 0
        cost = response.get("cost", 0.0) or 0.0
        content = response.get("content", "")

        tool_calls_raw = response.get("tool_calls", [])
        parsed_tool_calls: list[dict[str, Any]] = []
        plan_steps: list[dict[str, Any]] = []

        for idx, tc in enumerate(tool_calls_raw, start=1):
            func = tc.get("function", {})
            name = func.get("name", "")
            arguments = func.get("arguments", "{}")

            try:
                _, args = function_to_tool_call({"name": name, "arguments": arguments})
            except ValueError:
                args = {}

            parsed_tool_calls.append({
                "name": name,
                "arguments": args,
            })
            plan_steps.append({
                "step": idx,
                "tool": name,
                "args": args,
            })

        if not parsed_tool_calls:
            logger.warning(
                "planner_fallback_rule_based",
                reason="llm_returned_no_tool_calls",
                tokens=tokens_used,
            )
            fallback = self._fallback_to_rule_based(task)
            fallback.tokens_used = tokens_used
            fallback.cost = cost
            fallback.execution_mode = "llm_empty_tool_calls_fallback"
            fallback.warnings.append(
                "ERROR: Planner LLM returned no tool calls; rule-based fallback plan requires user/system visibility."
            )
            return fallback

        logger.info(
            "planner_llm_success",
            steps=len(plan_steps),
            tokens=tokens_used,
            cost=cost,
        )

        return LLMExecutionResult(
            thought_process=content,
            tool_calls=parsed_tool_calls,
            final_response=f"Generated plan with {len(plan_steps)} steps",
            tokens_used=tokens_used,
            cost=cost,
            execution_mode="llm_tool_calls",
        )

    def _fallback_to_rule_based(self, task: TaskContext) -> LLMExecutionResult:
        """Fall back to the existing rule-based execute() and wrap the result."""
        fallback_task = task.model_copy(update={"use_llm": False})
        result = self.execute(fallback_task)
        plan = result.data.get("plan", [])
        tool_calls = [
            {"name": step["tool"], "arguments": step["args"]}
            for step in plan
        ]
        return LLMExecutionResult(
            thought_process="Rule-based fallback planning",
            tool_calls=tool_calls,
            final_response=(
                "Rule-based fallback: "
                + (result.messages[0] if result.messages else "Fallback plan generated")
            ),
            tokens_used=0,
            cost=0.0,
            execution_mode="rule_based_fallback",
            warnings=[
                "ERROR: Planner used rule-based fallback instead of AI tool planning."
            ],
        )

    def _design_plan(self, task: TaskContext) -> dict:
        """Return design specs from task context (QA-compatible wrapper)."""
        return {
            "plan": {
                "specs": {
                    "focal_length": task.context.get("focal_length", 50),
                    "f_number": task.context.get("f_number", 4),
                    "fov": task.context.get("fov", 40),
                }
            }
        }

    def _design_plan_fallback(self, task: TaskContext) -> list[dict]:
        """Fallback plan for lens design goals."""
        available_tools = task.context.get("available_tools", [])
        steps = []
        step_num = 1

        if "create_lens_system" in available_tools:
            steps.append({
                "step": step_num,
                "tool": "create_lens_system",
                "args": {
                    "name": "design",
                    "focal_length": task.context.get("focal_length", 50),
                    "f_number": task.context.get("f_number", 4),
                    "fov": task.context.get("fov", 40),
                    "wavelengths": [0.587],
                    "fields": [(0, 0, 1)],
                    "aperture": {"type": "EPD", "value": 10},
                },
            })
            step_num += 1

        if "build_merit_function" in available_tools:
            steps.append({
                "step": step_num,
                "tool": "build_merit_function",
                "args": {"system_id": "design", "template_name": "default", "constraints": {}},
            })
            step_num += 1

        if "optimize_lens" in available_tools:
            steps.append({
                "step": step_num,
                "tool": "optimize_lens",
                "args": {
                    "system_id": "design",
                    "template_name": "default",
                    "cycles": task.context.get("cycles", "5"),
                },
            })
            step_num += 1

        if "analyze_lens" in available_tools:
            steps.append({
                "step": step_num,
                "tool": "analyze_lens",
                "args": {"system_id": "design", "analysis_types": ["mtf", "spot"]},
            })
            step_num += 1

        if "generate_report" in available_tools:
            steps.append({
                "step": step_num,
                "tool": "generate_report",
                "args": {"system_id": "design"},
            })

        return steps

    def _analyze_plan(self, task: TaskContext) -> dict:
        """Return analysis plan wrapper (QA-compatible)."""
        plan = self._analyze_plan_fallback(task)
        return {"plan": plan}

    def _analyze_plan_fallback(self, task: TaskContext) -> list[dict]:
        """Fallback plan for analysis goals."""
        available_tools = task.context.get("available_tools", [])
        steps = []
        if "analyze_lens" in available_tools:
            steps.append({
                "step": 1,
                "tool": "analyze_lens",
                "args": {"system_id": "current", "analysis_types": ["mtf", "spot", "distortion"]},
            })
        if "generate_report" in available_tools:
            steps.append({
                "step": 2,
                "tool": "generate_report",
                "args": {"system_id": "current"},
            })
        return steps

    def _optimize_plan(self, task: TaskContext) -> dict:
        """Return optimization plan wrapper (QA-compatible)."""
        plan = self._optimize_plan_fallback(task)
        return {"plan": plan}

    def _optimize_plan_fallback(self, task: TaskContext) -> list[dict]:
        """Fallback plan for optimization goals."""
        available_tools = task.context.get("available_tools", [])
        steps = []
        step_num = 1

        if "build_merit_function" in available_tools:
            steps.append({
                "step": step_num,
                "tool": "build_merit_function",
                "args": {"system_id": "current", "template_name": "default", "constraints": {}},
            })
            step_num += 1

        if "optimize_lens" in available_tools:
            steps.append({
                "step": step_num,
                "tool": "optimize_lens",
                "args": {
                    "system_id": "current",
                    "template_name": "default",
                    "cycles": task.context.get("cycles", "5"),
                },
            })
            step_num += 1

        if "analyze_lens" in available_tools:
            steps.append({
                "step": step_num,
                "tool": "analyze_lens",
                "args": {"system_id": "current", "analysis_types": ["mtf", "spot"]},
            })

        return steps

    def _fallback_plan(self, available_tools: list[str]) -> list[dict]:
        """Fallback plan for unrecognized goals."""
        steps = []
        for i, tool in enumerate(available_tools[:5], 1):
            steps.append({"step": i, "tool": tool, "args": {}})
        return steps
