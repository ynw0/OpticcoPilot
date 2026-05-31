"""Unit tests for OptimizationAgent."""

from __future__ import annotations

import json
from typing import Any

from opticcopilot.agents.base import LLMExecutionResult, TaskContext
from opticcopilot.agents.optimization import OptimizationAgent, infer_optimization_intent
from opticcopilot.tools.registry import ToolRegistry
from opticcopilot.tools.schemas import (
    AnalyzeLensInput,
    AnalyzeLensOutput,
    BuildMeritFunctionInput,
    BuildMeritFunctionOutput,
    OptimizeLensInput,
    OptimizeLensOutput,
    TuneWeightsInput,
    TuneWeightsOutput,
    ToolError,
    ToolResult,
)


def _make_registry(
    optimize_before: float = 10.0,
    optimize_after: float = 5.0,
    analyze_results: dict | None = None,
    build_success: bool = True,
    optimize_calls: list[dict[str, Any]] | None = None,
) -> ToolRegistry:
    """Create a mock tool registry with canned responses."""

    def mock_optimize(**kwargs: Any) -> ToolResult:
        OptimizeLensInput(**kwargs)
        if optimize_calls is not None:
            optimize_calls.append(dict(kwargs))
        return ToolResult.ok(
            OptimizeLensOutput(
                before=optimize_before,
                after=optimize_after,
                improved=optimize_after < optimize_before,
                success=True,
            ).model_dump()
        )

    def mock_analyze(**kwargs: Any) -> ToolResult:
        AnalyzeLensInput(**kwargs)
        return ToolResult.ok(
            AnalyzeLensOutput(
                results=analyze_results or {"mtf": {"mtf_values": {"on_axis": 0.8}}},
                success=True,
            ).model_dump()
        )

    def mock_build(**kwargs: Any) -> ToolResult:
        BuildMeritFunctionInput(**kwargs)
        if build_success:
            return ToolResult.ok(
                BuildMeritFunctionOutput(operand_count=5, success=True).model_dump()
            )
        return ToolResult.fail(
            ToolError(tool_name="build_merit_function", message="Build failed")
        )

    def mock_tune(**kwargs: Any) -> ToolResult:
        TuneWeightsInput(**kwargs)
        return ToolResult.ok(
            TuneWeightsOutput(
                merit_config=kwargs.get("merit_config", {}),
                success=True,
            ).model_dump()
        )

    registry = ToolRegistry()
    registry.register(
        "optimize_lens", mock_optimize, OptimizeLensInput, OptimizeLensOutput
    )
    registry.register(
        "analyze_lens", mock_analyze, AnalyzeLensInput, AnalyzeLensOutput
    )
    registry.register(
        "build_merit_function",
        mock_build,
        BuildMeritFunctionInput,
        BuildMeritFunctionOutput,
    )
    registry.register(
        "tune_weights",
        mock_tune,
        TuneWeightsInput,
        TuneWeightsOutput,
    )
    return registry


class MockLLMClient:
    """Mock LLM client that returns JSON responses."""

    def __init__(
        self,
        responses: list[dict] | None = None,
        should_continue: bool = False,
        suggested_changes: dict | None = None,
    ) -> None:
        self.call_count = 0
        self._responses = responses
        self._should_continue = should_continue
        self._suggested_changes = suggested_changes or {}

    def complete(self, messages: list[dict], **kwargs: Any) -> dict:
        self.call_count += 1
        if self._responses:
            resp = self._responses.pop(0)
            return {
                "content": json.dumps(resp),
                "tokens": 100,
                "cost": 0.001,
            }

        content = json.dumps(
            {
                "thought_process": "Mock analysis",
                "suggested_changes": self._suggested_changes,
                "should_continue": self._should_continue,
            }
        )
        return {
            "content": content,
            "tokens": 100,
            "cost": 0.001,
        }


def test_fallback_single_pass() -> None:
    """Optimization with use_llm=False halts before running tools."""
    registry = _make_registry(optimize_before=12.0, optimize_after=8.0)
    agent = OptimizationAgent()
    task = TaskContext(
        goal="Optimize lens",
        context={"system_id": "test_sys"},
        tool_registry=registry,
        use_llm=False,
    )

    result = agent.execute_with_llm(task, MockLLMClient())

    assert isinstance(result, LLMExecutionResult)
    assert result.execution_mode == "degraded_llm_required"
    assert "Optimization halted" in result.final_response
    assert result.tokens_used == 0
    assert result.cost == 0.0
    assert len(result.tool_calls) == 0


def test_llm_single_cycle() -> None:
    """Test one optimize→evaluate cycle with LLM stopping after first."""
    registry = _make_registry(optimize_before=10.0, optimize_after=4.0)
    agent = OptimizationAgent()
    llm = MockLLMClient(should_continue=False)
    task = TaskContext(
        goal="Optimize lens",
        context={"system_id": "test_sys"},
        tool_registry=registry,
        use_llm=True,
    )

    result = agent.execute_with_llm(task, llm)

    assert isinstance(result, LLMExecutionResult)
    assert "Initial merit: 10.000000" in result.final_response
    assert "Final merit: 4.000000" in result.final_response
    assert llm.call_count == 1
    assert len(result.tool_calls) == 5


def test_llm_max_iterations() -> None:
    """Test that optimization stops after max 5 iterations."""
    registry = _make_registry(optimize_before=10.0, optimize_after=9.0)
    agent = OptimizationAgent()
    llm = MockLLMClient(
        should_continue=True, suggested_changes={"weights": {"EFFL": 2.0}}
    )
    task = TaskContext(
        goal="Optimize lens",
        context={"system_id": "test_sys"},
        tool_registry=registry,
        use_llm=True,
    )

    result = agent.execute_with_llm(task, llm)

    assert isinstance(result, LLMExecutionResult)
    assert llm.call_count == OptimizationAgent.MAX_ITERATIONS
    assert len(result.tool_calls) == OptimizationAgent.MAX_ITERATIONS * 6


def test_llm_no_registry() -> None:
    """Test error when no registry is provided."""
    agent = OptimizationAgent()
    task = TaskContext(
        goal="Optimize lens",
        context={"system_id": "test_sys"},
        use_llm=True,
    )

    result = agent.execute_with_llm(task, MockLLMClient())

    assert isinstance(result, LLMExecutionResult)
    assert result.execution_mode == "tool_registry_missing"
    assert "Optimization halted" in result.final_response


def test_llm_build_merit_failure() -> None:
    """Test graceful handling when build_merit_function fails."""
    registry = _make_registry(build_success=False)
    agent = OptimizationAgent()
    llm = MockLLMClient(
        should_continue=True, suggested_changes={"weights": {"EFFL": 2.0}}
    )
    task = TaskContext(
        goal="Optimize lens",
        context={"system_id": "test_sys"},
        tool_registry=registry,
        use_llm=True,
    )

    result = agent.execute_with_llm(task, llm)

    assert isinstance(result, LLMExecutionResult)
    assert "build_merit_function failed" in result.thought_process
    assert result.execution_mode == "tool_failure_halted"
    assert len(result.tool_calls) == 6


def test_infer_optimization_intents() -> None:
    """D1 optimization language maps to explicit target categories."""
    assert infer_optimization_intent("Improve edge MTF")["type"] == "improve_edge_mtf"
    assert infer_optimization_intent("Reduce distortion")["type"] == "reduce_distortion"
    assert infer_optimization_intent("Reduce CRA")["type"] == "reduce_cra"
    assert infer_optimization_intent("Reduce field curvature")["type"] == "reduce_field_curvature"


def test_optimization_intent_reaches_optimize_lens_requirements() -> None:
    """Inferred user intent is passed into optimize_lens, not only logged."""
    optimize_calls: list[dict[str, Any]] = []
    registry = _make_registry(optimize_calls=optimize_calls)
    agent = OptimizationAgent()
    task = TaskContext(
        goal="Reduce CRA and distortion",
        context={
            "system_id": "test_sys",
            "specs": {"focal_length": 50, "f_number": 4},
            "lens_form": "wide_angle",
        },
        tool_registry=registry,
        use_llm=True,
    )

    result = agent.execute_with_llm(task, MockLLMClient(should_continue=False))

    assert result.execution_mode == "llm"
    assert optimize_calls
    requirements = optimize_calls[0]["requirements"]
    assert requirements["efl"] == 50
    assert requirements["f_number"] == 4
    assert requirements["distortion_limit"] == 5.0
    assert requirements["cra_max"] == 30.0
    assert optimize_calls[0]["lens_form"] == "wide_angle"
