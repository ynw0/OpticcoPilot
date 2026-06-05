"""OptimizationAgent for OpticCopilot.

LLM-driven iterative lens optimization: analyze merit → adjust weights →
run optimize → evaluate.  Max 5 iterations.  Falls back to a single
optimize→evaluate pass when ``use_llm=False``.
"""

from __future__ import annotations

import json
from typing import Any

import structlog

from opticcopilot.agents.base import AgentResult, LLMExecutionResult, TaskContext
from opticcopilot.tools.registry import ToolRegistry
from opticcopilot.tools.tool_router import ToolRouter

logger = structlog.get_logger(__name__)

OPTIMIZATION_SYSTEM_PROMPT = (
    "You are an expert optical design optimization engineer. "
    "Your task is to analyze lens analysis and optimization results, "
    "and suggest adjustments to the merit function weights and constraints "
    "to improve the optical design. "
    "Respond with a JSON object containing:\n"
    "- thought_process: your reasoning\n"
    "- suggested_changes: dict of constraints/weights to pass to "
    "build_merit_function (empty if none)\n"
    "- should_continue: bool, whether to run another optimization cycle\n"
    "Be concise and technical."
)


class OptimizationAgent:
    """Agent that performs iterative LLM-driven lens optimization."""

    MAX_ITERATIONS = 5

    def execute(self, task: TaskContext) -> AgentResult:
        """Run LLM-guided optimization or return an explicit halted state."""
        if task.use_llm:
            from opticcopilot.core.llm import get_llm_client
            return self.execute_with_llm(task, get_llm_client())

        return AgentResult(
            success=False,
            data={
                "execution_mode": "degraded_llm_required",
                "warnings": [
                    "LLM optimization strategy was not executed. No default or "
                    "rule-based optimization pass was run."
                ],
            },
            messages=[
                "Optimization halted: LLM-guided strategy is required before Zemax optimization.",
            ],
            errors=[
                "OptimizationAgent requires LLM guidance or an explicitly confirmed strategy."
            ],
        )

    def execute_with_llm(
        self, task: TaskContext, llm_client: Any
    ) -> LLMExecutionResult:
        """Execute optimization with LLM guidance.

        The iterative loop (max :attr:`MAX_ITERATIONS`) is:

        1. ``analyze_lens`` – capture current state / merit operands.
        2. ``optimize_lens`` – run the optimizer.
        3. ``analyze_lens`` – evaluate post-optimization performance.
        4. LLM review – analyze results and suggest weight/constraint changes.
        5. ``build_merit_function`` – apply suggested changes (if any).

        Args:
            task: TaskContext with ``system_id`` in ``context``,
                ``tool_registry`` attached, and ``use_llm`` flag.
            llm_client: Client for LLM calls (e.g. :class:`~opticcopilot.core.llm.LLMClient`).

        Returns:
            LLMExecutionResult with thought_process, tool_calls, final_response,
            tokens_used, and cost.
        """
        system_id = task.context.get("system_id", "current")
        registry = task.tool_registry or task.context.get("tool_registry")
        self.tool_registry = registry

        if not registry or not isinstance(registry, (ToolRegistry, ToolRouter)):
            return LLMExecutionResult(
                thought_process="",
                tool_calls=[],
                final_response="Optimization halted: no valid local tool registry was provided.",
                tokens_used=0,
                cost=0.0,
                execution_mode="tool_registry_missing",
                warnings=[
                    "ERROR: OptimizationAgent cannot run real ZOS-API tools without a local registry."
                ],
            )

        if not task.use_llm:
            return self._llm_required_result()

        intent = infer_optimization_intent(task.goal, task.context)
        if intent:
            task.context["optimization_intent"] = intent
            targets = dict(task.context.get("targets", {}))
            targets.update(intent["targets"])
            task.context["targets"] = targets
        optimization_requirements = _optimization_requirements_from_context(task.context)

        thought_parts: list[str] = []
        tool_calls_log: list[dict] = []
        total_tokens = 0
        total_cost = 0.0

        initial_merit: float | None = None
        final_merit: float | None = None

        for iteration in range(1, self.MAX_ITERATIONS + 1):
            logger.info(
                "optimization_iteration", iteration=iteration, system_id=system_id
            )

            analysis_result = registry.call(
                "analyze_lens",
                system_id=system_id,
                analysis_types=["mtf", "spot", "wavefront", "seidel"],
            )
            tool_calls_log.append(
                {
                    "name": "analyze_lens",
                    "arguments": {
                        "system_id": system_id,
                        "analysis_types": ["mtf", "spot", "wavefront", "seidel"],
                    },
                    "result": (
                        analysis_result.model_dump()
                        if hasattr(analysis_result, "model_dump")
                        else analysis_result
                    ),
                }
            )

            if not analysis_result.success or not analysis_result.data:
                return self._halted_tool_failure(
                    "analyze_lens",
                    analysis_result,
                    tool_calls_log,
                    total_tokens,
                    total_cost,
                )

            if self.tool_registry and analysis_result.success and analysis_result.data:
                merit_config = task.context.get("merit_config", {})
                targets = task.context.get("targets", {})
                try:
                    tune_result = self.tool_registry.call(
                        "tune_weights",
                        merit_config=merit_config,
                        analysis_results=analysis_result.data,
                        targets=targets,
                    )
                    tool_calls_log.append(
                        {
                            "name": "tune_weights",
                            "arguments": {
                                "merit_config": merit_config,
                                "analysis_results": analysis_result.data,
                                "targets": targets,
                            },
                            "result": (
                                tune_result.model_dump()
                                if hasattr(tune_result, "model_dump")
                                else tune_result
                            ),
                        }
                    )
                    if tune_result.success:
                        task.context["merit_config"] = tune_result.data.get(
                            "merit_config", {}
                        )
                    else:
                        return self._halted_tool_failure(
                            "tune_weights",
                            tune_result,
                            tool_calls_log,
                            total_tokens,
                            total_cost,
                        )
                except Exception as exc:
                    return self._halted_exception(
                        "tune_weights",
                        exc,
                        tool_calls_log,
                        total_tokens,
                        total_cost,
                    )

            optimize_args = {
                "system_id": system_id,
                "cycles": task.context.get("cycles", "5"),
                "requirements": optimization_requirements,
            }
            lens_form = task.context.get("lens_form")
            if lens_form:
                optimize_args["lens_form"] = lens_form
            optimize_result = registry.call("optimize_lens", **optimize_args)
            tool_calls_log.append(
                {
                    "name": "optimize_lens",
                    "arguments": dict(optimize_args),
                    "result": (
                        optimize_result.model_dump()
                        if hasattr(optimize_result, "model_dump")
                        else optimize_result
                    ),
                }
            )

            evaluation_result = registry.call(
                "analyze_lens",
                system_id=system_id,
                analysis_types=["mtf", "spot", "wavefront", "seidel"],
            )
            tool_calls_log.append(
                {
                    "name": "analyze_lens",
                    "arguments": {
                        "system_id": system_id,
                        "analysis_types": ["mtf", "spot", "wavefront", "seidel"],
                    },
                    "result": (
                        evaluation_result.model_dump()
                        if hasattr(evaluation_result, "model_dump")
                        else evaluation_result
                    ),
                }
            )

            if optimize_result.success and optimize_result.data:
                before = optimize_result.data.get("before")
                after = optimize_result.data.get("after")
                if initial_merit is None:
                    initial_merit = before
                final_merit = after
            else:
                error_msg = (
                    optimize_result.error.get("message", "unknown")
                    if optimize_result.error
                    else "unknown"
                )
                thought_parts.append(
                    f"Iteration {iteration}: optimize_lens failed: {error_msg}"
                )
                return self._halted_tool_failure(
                    "optimize_lens",
                    optimize_result,
                    tool_calls_log,
                    total_tokens,
                    total_cost,
                )

            if not evaluation_result.success or not evaluation_result.data:
                return self._halted_tool_failure(
                    "analyze_lens",
                    evaluation_result,
                    tool_calls_log,
                    total_tokens,
                    total_cost,
                )

            lens_form = task.context.get("lens_form")
            try:
                from opticcopilot.tools.merit_intelligence import (
                    build_intelligent_merit,
                    select_strategy,
                )
                from opticcopilot.core.requirements import DesignRequirements

                requirements = DesignRequirements(**optimization_requirements)

                merit_config = build_intelligent_merit(requirements, lens_form, None)
                strategy = select_strategy(requirements)
                task.context["merit_config"] = merit_config
                task.context["merit_strategy"] = strategy

                tool_calls_log.append(
                    {
                        "name": "build_intelligent_merit",
                        "arguments": {
                            "requirements": requirements.model_dump(),
                            "lens_form": lens_form,
                        },
                        "result": {
                            "merit_config": merit_config,
                            "strategy": strategy,
                            "success": True,
                        },
                    }
                )
            except Exception as exc:
                logger.warning("build_intelligent_merit failed", error=str(exc))
                return self._halted_exception(
                    "build_intelligent_merit",
                    exc,
                    tool_calls_log,
                    total_tokens,
                    total_cost,
                )

            prompt = self._build_review_prompt(
                iteration=iteration,
                analysis=analysis_result.data if analysis_result.success else {},
                optimize=optimize_result.data if optimize_result.success else {},
                evaluation=evaluation_result.data if evaluation_result.success else {},
                previous_changes=task.context.get("previous_changes", {}),
                merit_config=task.context.get("merit_config"),
            )

            messages = [
                {"role": "system", "content": OPTIMIZATION_SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ]

            try:
                llm_response = llm_client.complete(messages=messages)
            except Exception as exc:
                thought_parts.append(
                    f"Iteration {iteration}: LLM call failed: {exc}"
                )
                break

            content = llm_response.get("content", "")
            tokens = llm_response.get("tokens", 0) or 0
            cost = llm_response.get("cost", 0.0) or 0.0
            total_tokens += tokens
            total_cost += cost

            try:
                parsed = self._extract_json(content)
                llm_thought = parsed.get("thought_process", "")
                suggested_changes = parsed.get("suggested_changes", {})
                should_continue = parsed.get("should_continue", False)
            except (json.JSONDecodeError, ValueError) as exc:
                return LLMExecutionResult(
                    thought_process="\n".join(
                        thought_parts
                        + [f"Iteration {iteration}: Failed to parse LLM response: {exc}"]
                    ),
                    tool_calls=tool_calls_log,
                    final_response=(
                        "Optimization halted: LLM optimization guidance was not valid JSON."
                    ),
                    tokens_used=total_tokens,
                    cost=total_cost,
                    execution_mode="llm_response_unparseable_halted",
                    warnings=[
                        "ERROR: OptimizationAgent could not parse LLM optimization guidance."
                    ],
                )

            thought_parts.append(
                f"Iteration {iteration} LLM thought: {llm_thought}"
            )
            thought_parts.append(
                f"Iteration {iteration} suggested changes: {json.dumps(suggested_changes)}"
            )

            if not should_continue or not suggested_changes:
                thought_parts.append(
                    f"Iteration {iteration}: LLM decided to stop."
                )
                break

            try:
                build_result = registry.call(
                    "build_merit_function",
                    system_id=system_id,
                    template_name=task.context.get("template_name", "default"),
                    constraints=suggested_changes,
                )
                tool_calls_log.append(
                    {
                        "name": "build_merit_function",
                        "arguments": {
                            "system_id": system_id,
                            "template_name": task.context.get(
                                "template_name", "default"
                            ),
                            "constraints": suggested_changes,
                        },
                        "result": (
                            build_result.model_dump()
                            if hasattr(build_result, "model_dump")
                            else build_result
                        ),
                    }
                )
                if not build_result.success:
                    error_msg = (
                        build_result.error.get("message", "unknown")
                        if build_result.error
                        else "unknown"
                    )
                    thought_parts.append(
                        f"Iteration {iteration}: build_merit_function failed: {error_msg}"
                    )
                    return self._halted_tool_failure(
                        "build_merit_function",
                        build_result,
                        tool_calls_log,
                        total_tokens,
                        total_cost,
                    )
            except Exception as exc:
                thought_parts.append(
                    f"Iteration {iteration}: build_merit_function exception: {exc}"
                )
                break

        final_response = self._build_final_response(
            initial_merit, final_merit, len(tool_calls_log)
        )

        return LLMExecutionResult(
            thought_process="\n".join(thought_parts),
            tool_calls=tool_calls_log,
            final_response=final_response,
            tokens_used=total_tokens,
            cost=total_cost,
        )

    def _halted_tool_failure(
        self,
        tool_name: str,
        tool_result: Any,
        tool_calls_log: list[dict],
        tokens: int,
        cost: float,
    ) -> LLMExecutionResult:
        """Return explicit failure when a required real tool fails."""
        error = getattr(tool_result, "error", None) or {}
        if isinstance(error, dict):
            message = error.get("message", "unknown tool failure")
        else:
            message = str(error)
        return LLMExecutionResult(
            thought_process=f"{tool_name} failed; optimization halted.",
            tool_calls=tool_calls_log,
            final_response=(
                f"Optimization halted: required tool {tool_name} failed. {message}"
            ),
            tokens_used=tokens,
            cost=cost,
            execution_mode="tool_failure_halted",
            warnings=[
                f"ERROR: OptimizationAgent halted because {tool_name} failed."
            ],
        )

    def _halted_exception(
        self,
        tool_name: str,
        exc: Exception,
        tool_calls_log: list[dict],
        tokens: int,
        cost: float,
    ) -> LLMExecutionResult:
        """Return explicit failure when a required real tool raises."""
        return LLMExecutionResult(
            thought_process=f"{tool_name} raised {exc}; optimization halted.",
            tool_calls=tool_calls_log,
            final_response=(
                f"Optimization halted: required tool {tool_name} raised {exc}."
            ),
            tokens_used=tokens,
            cost=cost,
            execution_mode="tool_failure_halted",
            warnings=[
                f"ERROR: OptimizationAgent halted because {tool_name} raised an exception."
            ],
        )

    def _llm_required_result(self) -> LLMExecutionResult:
        """Return a halted result instead of running unconfirmed optimization."""
        return LLMExecutionResult(
            thought_process="LLM disabled; no optimization strategy was selected.",
            tool_calls=[],
            final_response=(
                "Optimization halted: LLM-guided strategy or explicit user-confirmed "
                "strategy is required. No default optimization pass was run."
            ),
            tokens_used=0,
            cost=0.0,
            execution_mode="degraded_llm_required",
            warnings=[
                "No rule-based or hardcoded optimization fallback was executed."
            ],
        )

    def _fallback_single_pass(
        self, system_id: str, registry: ToolRegistry
    ) -> LLMExecutionResult:
        """Compatibility shim: do not run unconfirmed optimization."""
        return self._llm_required_result()

        tool_calls_log: list[dict] = []

        optimize_result = registry.call(
            "optimize_lens",
            system_id=system_id,
            cycles="5",
        )
        tool_calls_log.append(
            {
                "name": "optimize_lens",
                "arguments": {"system_id": system_id, "cycles": "5"},
                "result": (
                    optimize_result.model_dump()
                    if hasattr(optimize_result, "model_dump")
                    else optimize_result
                ),
            }
        )

        evaluation_result = registry.call(
            "analyze_lens",
            system_id=system_id,
            analysis_types=["mtf", "spot"],
        )
        tool_calls_log.append(
            {
                "name": "analyze_lens",
                "arguments": {
                    "system_id": system_id,
                    "analysis_types": ["mtf", "spot"],
                },
                "result": (
                    evaluation_result.model_dump()
                    if hasattr(evaluation_result, "model_dump")
                    else evaluation_result
                ),
            }
        )

        initial_merit = None
        final_merit = None
        if optimize_result.success and optimize_result.data:
            initial_merit = optimize_result.data.get("before")
            final_merit = optimize_result.data.get("after")

        final_response = self._build_final_response(
            initial_merit, final_merit, len(tool_calls_log)
        )

        return LLMExecutionResult(
            thought_process=(
                "DISABLED COMPATIBILITY PATH: no optimization was executed because "
                "LLM guidance is required."
            ),
            tool_calls=tool_calls_log,
            final_response=final_response,
            tokens_used=0,
            cost=0.0,
        )

    def _build_review_prompt(
        self,
        iteration: int,
        analysis: dict,
        optimize: dict,
        evaluation: dict,
        previous_changes: dict,
        merit_config: dict | None = None,
    ) -> str:
        """Build the prompt for the LLM review step."""
        parts = [
            f"Optimization iteration {iteration}:",
            f"Pre-optimization analysis: {json.dumps(analysis)}",
            f"Optimization result: {json.dumps(optimize)}",
            f"Post-optimization evaluation: {json.dumps(evaluation)}",
        ]
        if merit_config:
            parts.append(f"Current merit config: {json.dumps(merit_config)}")
        if previous_changes:
            parts.append(
                f"Previous constraint changes: {json.dumps(previous_changes)}"
            )
        parts.append(
            "Based on the merit function operand values and optimization results, "
            "suggest specific weight or constraint changes to improve the design further. "
            "Return JSON with thought_process, suggested_changes, and should_continue."
        )
        return "\n\n".join(parts)

    def _extract_json(self, content: str) -> dict:
        """Extract JSON object from LLM response content."""
        content = content.strip()
        if content.startswith("```"):
            lines = content.splitlines()
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].startswith("```"):
                lines = lines[:-1]
            content = "\n".join(lines).strip()
        return json.loads(content)

    def _build_final_response(
        self,
        initial_merit: float | None,
        final_merit: float | None,
        tool_call_count: int,
    ) -> str:
        """Build the final human-readable response."""
        parts = ["Optimization complete."]
        if initial_merit is not None and final_merit is not None:
            parts.append(f"Initial merit: {initial_merit:.6f}")
            parts.append(f"Final merit: {final_merit:.6f}")
            if final_merit < initial_merit:
                improvement = initial_merit - final_merit
                parts.append(f"Improved by {improvement:.6f}")
            elif final_merit > initial_merit:
                parts.append(f"Degraded by {final_merit - initial_merit:.6f}")
            else:
                parts.append("No change in merit.")
        else:
            parts.append("Merit values not available.")
        parts.append(f"Total tool calls: {tool_call_count}")
        return " ".join(parts)


def infer_optimization_intent(goal: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
    """Map user optimization language to explicit target categories."""
    text = f"{goal or ''} {json.dumps(context or {}, default=str)}".lower()
    matched: list[str] = []
    targets: dict[str, Any] = {}
    preferred_operands: list[str] = []
    if "edge mtf" in text or ("mtf" in text and ("edge" in text or "corner" in text)):
        matched.append("improve_edge_mtf")
        targets["mtf_target"] = 0.3
        preferred_operands.extend(["default_image_quality", "RSCE"])
    if "distortion" in text or "\u7578\u53d8" in text:
        matched.append("reduce_distortion")
        targets["distortion_limit"] = 5.0
        preferred_operands.extend(["DIMX", "DISA"])
    if "cra" in text or "chief ray angle" in text or "\u4e3b\u5149\u7ebf" in text:
        matched.append("reduce_cra")
        targets["cra_max"] = 30.0
        preferred_operands.append("RAID")
    if "field curvature" in text or "\u573a\u66f2" in text:
        matched.append("reduce_field_curvature")
        targets["field_curvature"] = 0.0
        preferred_operands.append("FCUR")
    if not matched:
        return {}
    return {
        "type": matched[0] if len(matched) == 1 else "combined",
        "targets": targets,
        "preferred_operands": list(dict.fromkeys(preferred_operands)),
        "intents": matched,
    }


def _optimization_requirements_from_context(context: dict[str, Any]) -> dict[str, Any]:
    """Merge user specs and inferred optimization targets for optimize_lens."""
    from opticcopilot.core.requirements import DesignRequirements

    merged: dict[str, Any] = {}
    specs = context.get("specs")
    if isinstance(specs, dict):
        merged.update(specs)
    for key in (
        "efl",
        "focal_length",
        "f_number",
        "fov",
        "wavelengths",
        "field_points",
        "mtf_target",
        "distortion_limit",
        "cra_max",
        "ttl_max",
    ):
        if key in context and context[key] is not None:
            merged[key] = context[key]

    if "focal_length" in merged and "efl" not in merged:
        merged["efl"] = merged.pop("focal_length")

    targets = context.get("targets")
    if isinstance(targets, dict):
        target_aliases = {
            "mtf": "mtf_target",
            "target_mtf": "mtf_target",
            "distortion": "distortion_limit",
            "target_distortion": "distortion_limit",
            "cra": "cra_max",
            "target_cra": "cra_max",
            "ttl": "ttl_max",
        }
        for key, value in targets.items():
            target_key = target_aliases.get(key, key)
            if target_key in DesignRequirements.model_fields and value is not None:
                merged[target_key] = value

    valid_keys = set(DesignRequirements.model_fields.keys())
    return {key: value for key, value in merged.items() if key in valid_keys and value is not None}
