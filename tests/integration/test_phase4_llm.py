"""LLM integration tests for all 8 agents with real LLM calls.

These tests exercise each agent's ``execute_with_llm()`` method against a
real LLM provider (default: gpt-4o-mini).  They also verify the rule-based
``execute()`` fallback when ``use_llm=False``.

Requirements
------------
- ``OPTICCOPILOT_LLM__API_KEY`` must be set in the environment.
- ``OPTICCOPILOT_LLM__TEST_MODEL`` optionally overrides the default test model.

Run with::

    pytest tests/integration/test_phase4_llm.py -v -m llm

"""

from __future__ import annotations

import json
import os
from typing import Any

import pytest

from opticcopilot.agents import (
    AgentOrchestrator,
    AnalysisAgent,
    KnowledgeAgent,
    LensArchitectAgent,
    OptimizationAgent,
    PlannerAgent,
    ReportAgent,
    ReviewAgent,
    TaskContext,
    ZemaxOperatorAgent,
)
from opticcopilot.config.settings import get_settings
from opticcopilot.core.llm import LLMClient
from opticcopilot.tools.registry import ToolRegistry
from opticcopilot.tools.schemas import (
    AnalyzeLensInput,
    AnalyzeLensOutput,
    BuildMeritFunctionInput,
    BuildMeritFunctionOutput,
    GenerateReportInput,
    GenerateReportOutput,
    OptimizeLensInput,
    OptimizeLensOutput,
    SearchOpticalKnowledgeInput,
    SearchOpticalKnowledgeOutput,
    ToolResult,
)

pytestmark = pytest.mark.llm


def _has_llm_api_key() -> bool:
    """Return True if an LLM API key is configured."""
    return bool(os.environ.get("OPTICCOPILOT_LLM__API_KEY", "").strip())


def _get_test_model() -> str:
    """Return the model name to use for LLM tests."""
    return os.environ.get("OPTICCOPILOT_LLM__TEST_MODEL", get_settings().llm.test_model)


def _create_llm_client() -> LLMClient:
    """Create an LLMClient configured for tests."""
    client = LLMClient()
    client._lazy_init()
    client._settings.model = _get_test_model()
    return client


def _create_stub_registry() -> ToolRegistry:
    """Create a ToolRegistry with lightweight stub tools for LLM tests."""
    registry = ToolRegistry()

    def stub_analyze_lens(**kwargs: Any) -> ToolResult:
        return ToolResult.ok({
            "results": {
                "mtf": {"mtf_values": {"on_axis": [0.85, 0.82, 0.78]}},
                "spot": {"rms_radius": {"on_axis": 1.2}},
            },
            "success": True,
        })

    def stub_optimize_lens(**kwargs: Any) -> ToolResult:
        return ToolResult.ok({
            "before": 10.5,
            "after": 3.2,
            "improved": True,
            "success": True,
        })

    def stub_build_merit_function(**kwargs: Any) -> ToolResult:
        return ToolResult.ok({
            "operand_count": 15,
            "success": True,
        })

    def stub_search_optical_knowledge(**kwargs: Any) -> ToolResult:
        return ToolResult.ok({
            "results": [
                {
                    "id": "kb-1",
                    "title": "Double Gauss Design",
                    "content": (
                        "The Double Gauss lens is a high-speed design "
                        "with excellent spherical aberration correction."
                    ),
                },
                {
                    "id": "kb-2",
                    "title": "Tessar Lens",
                    "content": (
                        "The Tessar is a four-element lens with a front "
                        "crown doublet and rear flint meniscus."
                    ),
                },
            ],
            "count": 2,
            "time_ms": 45.0,
            "success": True,
        })

    def stub_generate_report(**kwargs: Any) -> ToolResult:
        return ToolResult.ok({
            "report_text": "# Test Report\n\nAnalysis complete.",
            "path": None,
            "success": True,
        })

    registry.register(
        "analyze_lens", stub_analyze_lens, AnalyzeLensInput, AnalyzeLensOutput
    )
    registry.register(
        "optimize_lens", stub_optimize_lens, OptimizeLensInput, OptimizeLensOutput
    )
    registry.register(
        "build_merit_function",
        stub_build_merit_function,
        BuildMeritFunctionInput,
        BuildMeritFunctionOutput,
    )
    registry.register(
        "search_optical_knowledge",
        stub_search_optical_knowledge,
        SearchOpticalKnowledgeInput,
        SearchOpticalKnowledgeOutput,
    )
    registry.register(
        "generate_report", stub_generate_report, GenerateReportInput, GenerateReportOutput
    )

    return registry


@pytest.fixture(scope="module")
def llm_client():
    """Provide a real LLMClient configured for integration tests."""
    if not _has_llm_api_key():
        pytest.skip("OPTICCOPILOT_LLM__API_KEY not configured")
    return _create_llm_client()


@pytest.fixture(scope="module")
def stub_registry():
    """Provide a ToolRegistry with stub tools."""
    return _create_stub_registry()


class TestPlannerAgent:
    """LLM integration tests for PlannerAgent."""

    def test_planner_with_llm(self, llm_client, stub_registry):
        """PlannerAgent with use_llm=True should produce a tool plan via LLM."""
        agent = PlannerAgent()
        task = TaskContext(
            goal="Design a 50 mm f/4 lens with 40 degree FOV",
            context={"available_tools": stub_registry.list_tools()},
            tool_registry=stub_registry,
            use_llm=True,
        )
        result = agent.execute_with_llm(task, llm_client)

        assert result.final_response
        assert isinstance(result.tool_calls, list)
        assert len(result.tool_calls) >= 1

    def test_planner_without_llm(self, llm_client):
        """PlannerAgent with use_llm=False should fall back to rule-based planning."""
        agent = PlannerAgent()
        task = TaskContext(
            goal="Design a 50 mm f/4 lens with 40 degree FOV",
            use_llm=False,
        )
        result = agent.execute_with_llm(task, llm_client)

        assert result.final_response
        assert "Fallback" in result.thought_process or "Rule-based" in result.thought_process
        assert isinstance(result.tool_calls, list)


class TestZemaxOperatorAgent:
    """LLM integration tests for ZemaxOperatorAgent."""

    def test_operator_with_llm(self, llm_client, stub_registry):
        """ZemaxOperatorAgent with use_llm=True should execute with LLM review."""
        agent = ZemaxOperatorAgent()
        plan = [
            {
                "step": 1,
                "tool": "analyze_lens",
                "args": {"system_id": "test", "analysis_types": ["mtf"]},
            },
            {
                "step": 2,
                "tool": "optimize_lens",
                "args": {"system_id": "test", "cycles": "5"},
            },
        ]
        task = TaskContext(
            goal="Execute lens design workflow",
            context={"plan": plan, "tool_registry": stub_registry},
            tool_registry=stub_registry,
            use_llm=True,
        )
        result = agent.execute_with_llm(task, llm_client)

        assert result.final_response
        assert isinstance(result.tool_calls, list)
        assert len(result.tool_calls) >= 1

    def test_operator_without_llm(self, llm_client, stub_registry):
        """ZemaxOperatorAgent with use_llm=False should fall back to linear execution."""
        agent = ZemaxOperatorAgent()
        plan = [
            {
                "step": 1,
                "tool": "analyze_lens",
                "args": {"system_id": "test", "analysis_types": ["mtf"]},
            },
        ]
        task = TaskContext(
            goal="Execute lens design workflow",
            context={"plan": plan, "tool_registry": stub_registry},
            tool_registry=stub_registry,
            use_llm=False,
        )
        result = agent.execute_with_llm(task, llm_client)

        assert result.final_response
        assert (
            "fallback" in result.thought_process.lower()
            or "linear" in result.thought_process.lower()
        )
        assert isinstance(result.tool_calls, list)


class TestAnalysisAgent:
    """LLM integration tests for AnalysisAgent."""

    def test_analysis_with_llm(self, llm_client):
        """AnalysisAgent with use_llm=True should interpret results via LLM."""
        agent = AnalysisAgent()
        task = TaskContext(
            goal="Analyze lens performance",
            context={
                "analysis_results": {
                    "mtf": {"mtf_values": {"on_axis": [0.85, 0.82, 0.78]}},
                    "spot": {"rms_radius": {"on_axis": 1.2}},
                    "distortion": 3.5,
                    "cra": 25.0,
                },
                "specs": {
                    "target_mtf": 0.3,
                    "target_spot": 2.0,
                    "target_distortion": 5.0,
                    "target_cra": 30.0,
                },
            },
            use_llm=True,
        )
        result = agent.execute_with_llm(task, llm_client)

        assert result.final_response
        assert len(result.final_response) > 20

    def test_analysis_without_llm(self, llm_client):
        """AnalysisAgent with use_llm=False should fall back to rule-based analysis."""
        agent = AnalysisAgent()
        task = TaskContext(
            goal="Analyze lens performance",
            context={
                "analysis_results": {
                    "mtf": {"mtf_values": {"on_axis": [0.85, 0.82, 0.78]}},
                    "spot": {"rms_radius": {"on_axis": 1.2}},
                },
                "specs": {"target_mtf": 0.3, "target_spot": 2.0},
            },
            use_llm=False,
        )
        result = agent.execute_with_llm(task, llm_client)

        assert result.final_response
        assert (
            "Rule-based" in result.thought_process
            or "fallback" in result.thought_process.lower()
        )


class TestLensArchitectAgent:
    """LLM integration tests for LensArchitectAgent."""

    def test_lens_architect_with_llm(self, llm_client):
        """LensArchitectAgent with use_llm=True should recommend a lens form via LLM."""
        agent = LensArchitectAgent()
        task = TaskContext(
            goal="Recommend a lens form for a 50 mm f/4 system",
            context={
                "specs": {
                    "focal_length": 50.0,
                    "f_number": 4.0,
                    "fov": 40.0,
                    "sensor_size": 10.0,
                },
            },
            use_llm=True,
        )
        result = agent.execute_with_llm(task, llm_client)

        assert result.final_response
        try:
            parsed = json.loads(result.final_response)
            assert "recommended_form" in parsed
            assert parsed["recommended_form"]
        except json.JSONDecodeError:
            assert len(result.final_response) > 20

    def test_lens_architect_without_llm(self, llm_client):
        """LensArchitectAgent with use_llm=False should fall back to rule-based recommendation."""
        agent = LensArchitectAgent()
        task = TaskContext(
            goal="Recommend a lens form for a 50 mm f/4 system",
            context={
                "specs": {
                    "focal_length": 50.0,
                    "f_number": 4.0,
                    "fov": 40.0,
                    "sensor_size": 10.0,
                },
            },
            use_llm=False,
        )
        result = agent.execute_with_llm(task, llm_client)

        assert result.final_response
        assert (
            "Rule-based" in result.thought_process
            or "fallback" in result.thought_process.lower()
        )
        parsed = json.loads(result.final_response)
        assert "recommended_form" in parsed
        assert parsed["recommended_form"]


class TestOptimizationAgent:
    """LLM integration tests for OptimizationAgent."""

    def test_optimization_with_llm(self, llm_client, stub_registry):
        """OptimizationAgent with use_llm=True should run iterative optimization with LLM review."""
        agent = OptimizationAgent()
        task = TaskContext(
            goal="Optimize lens system",
            context={"system_id": "test", "cycles": "5", "template_name": "default"},
            tool_registry=stub_registry,
            use_llm=True,
        )
        result = agent.execute_with_llm(task, llm_client)

        assert result.final_response
        assert isinstance(result.tool_calls, list)
        assert len(result.tool_calls) >= 3

    def test_optimization_without_llm(self, llm_client, stub_registry):
        """OptimizationAgent with use_llm=False should run a single optimize-evaluate pass."""
        agent = OptimizationAgent()
        task = TaskContext(
            goal="Optimize lens system",
            context={"system_id": "test", "cycles": "5"},
            tool_registry=stub_registry,
            use_llm=False,
        )
        result = agent.execute_with_llm(task, llm_client)

        assert result.final_response
        assert (
            "Fallback" in result.thought_process
            or "single-pass" in result.thought_process.lower()
        )
        assert isinstance(result.tool_calls, list)
        assert len(result.tool_calls) == 2


class TestKnowledgeAgent:
    """LLM integration tests for KnowledgeAgent."""

    def test_knowledge_with_llm(self, llm_client, stub_registry):
        """KnowledgeAgent with use_llm=True should search and synthesize via LLM."""
        agent = KnowledgeAgent()
        task = TaskContext(
            goal="What are the advantages of a Double Gauss lens design?",
            tool_registry=stub_registry,
            use_llm=True,
        )
        result = agent.execute_with_llm(task, llm_client)

        assert result.final_response
        assert "cannot answer" not in result.final_response.lower()
        assert len(result.final_response) > 30

    def test_knowledge_without_llm(self, llm_client):
        """KnowledgeAgent with use_llm=False should refuse to answer without LLM."""
        agent = KnowledgeAgent()
        task = TaskContext(
            goal="What are the advantages of a Double Gauss lens design?",
            use_llm=False,
        )
        result = agent.execute_with_llm(task, llm_client)

        assert result.final_response
        assert (
            "cannot answer" in result.final_response.lower()
            or "requires LLM" in result.final_response
        )


class TestReportAgent:
    """LLM integration tests for ReportAgent."""

    def test_report_with_llm(self, llm_client):
        """ReportAgent with use_llm=True should compose a Markdown report via LLM."""
        agent = ReportAgent()
        task = TaskContext(
            goal="Generate an optical engineering report",
            context={
                "analysis_results": {
                    "mtf": {"mtf_values": {"on_axis": [0.85, 0.82, 0.78]}},
                    "spot": {"rms_radius": {"on_axis": 1.2}},
                    "distortion": 3.5,
                },
                "system_id": "test_lens",
            },
            use_llm=True,
        )
        result = agent.execute_with_llm(task, llm_client)

        assert result.final_response
        assert "#" in result.final_response or "Executive Summary" in result.final_response

    def test_report_without_llm(self, llm_client):
        """ReportAgent with use_llm=False should fall back to rule-based report generation."""
        agent = ReportAgent()
        task = TaskContext(
            goal="Generate an optical engineering report",
            context={
                "analysis_results": {
                    "mtf": {"mtf_values": {"on_axis": [0.85, 0.82, 0.78]}},
                },
                "system_id": "test_lens",
            },
            use_llm=False,
        )
        result = agent.execute_with_llm(task, llm_client)

        assert result.final_response
        assert (
            "Rule-based" in result.thought_process
            or "fallback" in result.thought_process.lower()
        )
        assert "# Optical Engineering Report" in result.final_response


class TestReviewAgent:
    """LLM integration tests for ReviewAgent."""

    def test_review_with_llm(self, llm_client):
        """ReviewAgent with use_llm=True should produce a structured review via LLM."""
        agent = ReviewAgent()
        task = TaskContext(
            goal="Review lens design against requirements",
            context={
                "analysis_results": {
                    "mtf": {"mtf_values": {"on_axis": [0.85, 0.82, 0.78]}},
                    "spot": {"rms_radius": {"on_axis": 1.2}},
                    "distortion": 3.5,
                    "cra": 25.0,
                },
                "specs": {
                    "target_mtf": 0.3,
                    "target_spot": 2.0,
                    "target_distortion": 5.0,
                    "target_cra": 30.0,
                },
            },
            use_llm=True,
        )
        result = agent.execute_with_llm(task, llm_client)

        assert result.final_response
        assert "PASS" in result.final_response or "FAIL" in result.final_response

    def test_review_without_llm(self, llm_client):
        """ReviewAgent with use_llm=False should fall back to rule-based review."""
        agent = ReviewAgent()
        task = TaskContext(
            goal="Review lens design against requirements",
            context={
                "analysis_results": {
                    "mtf": {"mtf_values": {"on_axis": [0.85, 0.82, 0.78]}},
                    "spot": {"rms_radius": {"on_axis": 1.2}},
                    "distortion": 3.5,
                    "cra": 25.0,
                },
                "specs": {
                    "target_mtf": 0.3,
                    "target_spot": 2.0,
                    "target_distortion": 5.0,
                    "target_cra": 30.0,
                },
            },
            use_llm=False,
        )
        result = agent.execute_with_llm(task, llm_client)

        assert result.final_response
        assert (
            "Rule-based" in result.thought_process
            or "fallback" in result.thought_process.lower()
        )
        assert "PASS" in result.final_response


class TestOrchestratorChain:
    """LLM integration tests for AgentOrchestrator multi-agent workflows."""

    def test_planner_operator_analysis_chain(self, llm_client, stub_registry):
        """Orchestrator should chain Planner -> Operator -> Analysis with LLM."""
        planner = PlannerAgent()
        operator = ZemaxOperatorAgent()
        analysis = AnalysisAgent()

        orchestrator = AgentOrchestrator(
            agents=[
                ("planner", planner),
                ("operator", operator),
                ("analysis", analysis),
            ],
            config={"on_failure": "abort"},
        )

        task = TaskContext(
            goal="Design and analyze a 50 mm f/4 lens",
            context={
                "available_tools": stub_registry.list_tools(),
                "tool_registry": stub_registry,
            },
            tool_registry=stub_registry,
            use_llm=True,
        )

        result = orchestrator.execute(task, llm_client=llm_client)

        assert isinstance(result.success, bool)
        assert "planner" in result.data
        assert "operator" in result.data
        assert "analysis" in result.data
        planner_data = result.data["planner"]
        assert "thought_process" in planner_data
        assert "tool_calls" in planner_data
        analysis_data = result.data["analysis"]
        assert "final_response" in analysis_data
