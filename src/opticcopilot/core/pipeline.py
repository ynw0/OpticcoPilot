"""OpticCopilot 8-stage design pipeline."""

from __future__ import annotations

import logging
import re
from typing import Any, Callable

from opticcopilot.agents.analysis import AnalysisAgent
from opticcopilot.agents.base import TaskContext
from opticcopilot.agents.chief_designer import ChiefDesigner
from opticcopilot.agents.knowledge import KnowledgeAgent
from opticcopilot.agents.lens_architect import LensArchitectAgent
from opticcopilot.agents.optimization import OptimizationAgent
from opticcopilot.agents.planner import PlannerAgent
from opticcopilot.agents.report import ReportAgent
from opticcopilot.agents.review import ReviewAgent
from opticcopilot.core.requirements import parse_requirements

logger = logging.getLogger(__name__)


def _extract_specs(planner_result, message: str) -> dict:
    """Extract optical specs from Planner result (tool_calls or regex fallback)."""
    specs = {"focal_length": 50.0, "f_number": 4.0, "fov": 40.0}
    parsed_requirements = parse_requirements(message)
    if parsed_requirements.efl is not None:
        specs["focal_length"] = parsed_requirements.efl
        specs["efl"] = parsed_requirements.efl
    if parsed_requirements.f_number is not None:
        specs["f_number"] = parsed_requirements.f_number
    if parsed_requirements.fov is not None:
        specs["fov"] = parsed_requirements.fov
    if parsed_requirements.lens_type:
        specs["lens_type"] = parsed_requirements.lens_type
    if parsed_requirements.wavelengths:
        specs["wavelengths"] = parsed_requirements.wavelengths
    if parsed_requirements.field_points:
        specs["field_points"] = parsed_requirements.field_points

    extracted = False
    for tc in planner_result.tool_calls:
        args = tc.get("arguments", {})
        if args:
            if "focal_length" in args:
                try:
                    specs["focal_length"] = float(args["focal_length"])
                except (ValueError, TypeError):
                    pass
            if "f_number" in args:
                try:
                    specs["f_number"] = float(args["f_number"])
                except (ValueError, TypeError):
                    pass
            if "fov" in args:
                try:
                    specs["fov"] = float(args["fov"])
                except (ValueError, TypeError):
                    pass
            extracted = True

    if not extracted and planner_result.final_response:
        fl_match = re.search(
            r"focal[_\s]?length[:\s=]+(\d+\.?\d*)",
            planner_result.final_response,
            re.IGNORECASE,
        )
        fn_match = re.search(
            r"f[/_-]?number[:\s=]+(\d+\.?\d*)",
            planner_result.final_response,
            re.IGNORECASE,
        )
        fov_match = re.search(
            r"(?:fov|field[_\s]?of[_\s]?view)[:\s=]+(\d+\.?\d*)",
            planner_result.final_response,
            re.IGNORECASE,
        )
        if fl_match:
            try:
                specs["focal_length"] = float(fl_match.group(1))
            except (ValueError, TypeError):
                pass
        if fn_match:
            try:
                specs["f_number"] = float(fn_match.group(1))
            except (ValueError, TypeError):
                pass
        if fov_match:
            try:
                specs["fov"] = float(fov_match.group(1))
            except (ValueError, TypeError):
                pass

    return specs


def run_design_pipeline(message: str, llm_client: Any, tool_router: Any, agent_factory: Callable[[str], Any] | str | None = None) -> dict:
    """Run the 8-agent pipeline synchronously, returning a structured dict."""
    # Shared state across stages
    specs: dict[str, object] = {}
    knowledge_entries: list[dict] = []
    analysis_results: dict[str, object] = {}

    plan_text = ""
    knowledge_text = ""
    architect_text = ""
    design_text = ""
    optimize_text = ""
    analyze_text = ""
    report_text = ""
    review_text = ""
    design_dict: dict[str, object] = {}
    warnings: list[str] = []

    # Optional orchestrator path for first 3 agents
    orchestrator_result = None
    if agent_factory == "orchestrator":
        try:
            from opticcopilot.agents.orchestrator import AgentOrchestrator
            orch = AgentOrchestrator([PlannerAgent(), KnowledgeAgent(), LensArchitectAgent()])
            orch_task = TaskContext(
                goal=message,
                use_llm=True,
                tool_registry=tool_router,
                llm_context={},
            )
            orchestrator_result = orch.execute(orch_task)
        except Exception as exc:
            logger.error("Orchestrator stage failed: %s", exc)
            plan_text = f"Orchestrator error: {exc}"

    # Stage 1: Planner — extract optical parameters
    if orchestrator_result is not None:
        plan_data = orchestrator_result.data.get("plan", [])
        plan_text = orchestrator_result.messages[0] if orchestrator_result.messages else f"Plan: {plan_data}"
        specs = {"focal_length": 50.0, "f_number": 4.0, "fov": 40.0}
        for step in plan_data:
            args = step.get("args", {})
            if "focal_length" in args:
                try:
                    specs["focal_length"] = float(args["focal_length"])
                except (ValueError, TypeError):
                    pass
            if "f_number" in args:
                try:
                    specs["f_number"] = float(args["f_number"])
                except (ValueError, TypeError):
                    pass
            if "fov" in args:
                try:
                    specs["fov"] = float(args["fov"])
                except (ValueError, TypeError):
                    pass
    else:
        try:
            planner = agent_factory("planner") if callable(agent_factory) else PlannerAgent()
            planner_task = TaskContext(
                goal=message,
                use_llm=True,
                tool_registry=tool_router,
                llm_context={},
            )
            planner_result = planner.execute_with_llm(planner_task, llm_client)

            specs = _extract_specs(planner_result, message)

            plan_text = planner_result.final_response or ""
            if planner_result.warnings:
                warnings.extend(planner_result.warnings)
                plan_text = "\n".join(planner_result.warnings + [plan_text])
                return _halted_pipeline_result("plan", plan_text, specs, warnings)
        except Exception as exc:
            logger.error("Planner stage failed: %s", exc)
            plan_text = f"Planner error: {exc}"

    # Stage 2: KnowledgeAgent — RAG search knowledge base
    if orchestrator_result is not None:
        knowledge_text = orchestrator_result.messages[1] if len(orchestrator_result.messages) > 1 else ""
    else:
        try:
            knowledge = agent_factory("knowledge") if callable(agent_factory) else KnowledgeAgent()
            knowledge_task = TaskContext(
                goal=message,
                use_llm=True,
                tool_registry=tool_router,
                llm_context={},
            )
            knowledge_result = knowledge.execute_with_llm(knowledge_task, llm_client)
            knowledge_text = knowledge_result.final_response or ""
            knowledge_entries = _knowledge_entries_from_result(knowledge_result)
            if knowledge_entries:
                knowledge_text = (
                    f"Retrieved {len(knowledge_entries)} real knowledge sources.\n"
                    f"{knowledge_text}"
                )
            if _llm_stage_requires_halt(knowledge_result):
                warnings.extend(knowledge_result.warnings)
                return _halted_pipeline_result("knowledge", knowledge_text, specs, warnings)
        except Exception as exc:
            logger.error("Knowledge stage failed: %s", exc)
            knowledge_text = f"Knowledge error: {exc}"
            return _halted_pipeline_result("knowledge", knowledge_text, specs, [knowledge_text])

    # Stage 3: LensArchitectAgent — recommend lens form
    if orchestrator_result is not None:
        architect_text = orchestrator_result.messages[2] if len(orchestrator_result.messages) > 2 else ""
    else:
        try:
            architect = agent_factory("architect") if callable(agent_factory) else LensArchitectAgent()
            architect_task = TaskContext(
                goal=message,
                context={"specs": specs},
                use_llm=True,
                tool_registry=tool_router,
                llm_context={"knowledge_entries": knowledge_entries},
            )
            architect_result = architect.execute_with_llm(architect_task, llm_client)
            architect_text = architect_result.final_response or ""
            if architect_result.warnings:
                warnings.extend(architect_result.warnings)
                architect_text = "\n".join(architect_result.warnings + [architect_text])
                return _halted_pipeline_result("architect", architect_text, specs, warnings)
        except Exception as exc:
            logger.error("LensArchitect stage failed: %s", exc)
            architect_text = f"LensArchitect error: {exc}"

    # Stage 4: ChiefDesigner — create Zemax system
    try:
        designer = agent_factory("designer") if callable(agent_factory) else ChiefDesigner()
        requirements_text = (
            f"Design a {specs.get('focal_length', 50)}mm "
            f"F/{specs.get('f_number', 4.0)} lens "
            f"with {specs.get('fov', 40)}° FOV"
        )
        design_result = designer.design(message)
        design_dict = design_result.to_dict()
        design_text = "\n".join(design_result.reasoning_trace) if design_result.reasoning_trace else ""
        if not design_result.success:
            reason = design_result.clarification_question or design_text or "ChiefDesigner did not complete."
            return _halted_pipeline_result(
                "design",
                reason,
                specs,
                [reason],
                stage_data=design_dict,
            )
        analysis_results = {
            "design": design_dict,
            "performance": design_result.performance_metrics,
        }
    except Exception as exc:
        logger.error("ChiefDesigner stage failed: %s", exc)
        design_text = f"ChiefDesigner error: {exc}"
        design_dict = {}
        return _halted_pipeline_result("design", design_text, specs, [design_text])

    # Stage 5: OptimizationAgent — merit function + optimization
    try:
        optimizer = agent_factory("optimizer") if callable(agent_factory) else OptimizationAgent()
        optimizer_task = TaskContext(
            goal="Optimize optical design",
            context={"system_id": "design", "cycles": "5"},
            use_llm=True,
            tool_registry=tool_router,
        )
        optimizer_result = optimizer.execute_with_llm(optimizer_task, llm_client)
        optimize_text = optimizer_result.final_response or ""
        if _llm_stage_requires_halt(optimizer_result):
            warnings.extend(optimizer_result.warnings)
            return _halted_pipeline_result("optimize", optimize_text, specs, warnings)
        if optimizer_result.tool_calls:
            analysis_results.setdefault("optimization", {})
            analysis_results["optimization"] = {
                "tool_calls": optimizer_result.tool_calls,
            }
    except Exception as exc:
        logger.error("Optimization stage failed: %s", exc)
        optimize_text = f"Optimization error: {exc}"
        return _halted_pipeline_result("optimize", optimize_text, specs, [optimize_text])

    # Stage 6: AnalysisAgent — MTF + spot + aberration explanation
    try:
        analysis = agent_factory("analysis") if callable(agent_factory) else AnalysisAgent(tool_registry=tool_router)
        analysis_task = TaskContext(
            goal="Analyze optical design results",
            context={"analysis_results": analysis_results, "specs": specs},
            use_llm=True,
            tool_registry=tool_router,
        )
        analysis_result = analysis.execute_with_llm(analysis_task, llm_client)
        analyze_text = analysis_result.final_response or ""
        if _llm_stage_requires_halt(analysis_result):
            warnings.extend(analysis_result.warnings)
            return _halted_pipeline_result("analyze", analyze_text, specs, warnings)
    except Exception as exc:
        logger.error("Analysis stage failed: %s", exc)
        analyze_text = f"Analysis error: {exc}"
        return _halted_pipeline_result("analyze", analyze_text, specs, [analyze_text])

    # Stage 7: ReportAgent — engineering report
    try:
        report_agent = agent_factory("report") if callable(agent_factory) else ReportAgent()
        report_task = TaskContext(
            goal="Generate engineering report",
            context={"analysis_results": analysis_results, "system_id": "design"},
            use_llm=True,
            tool_registry=tool_router,
        )
        report_result = report_agent.execute_with_llm(report_task, llm_client)
        report_text = report_result.final_response or ""
        if _llm_stage_requires_halt(report_result):
            warnings.extend(report_result.warnings)
            return _halted_pipeline_result("report", report_text, specs, warnings)
    except Exception as exc:
        logger.error("Report stage failed: %s", exc)
        report_text = f"Report error: {exc}"
        return _halted_pipeline_result("report", report_text, specs, [report_text])

    # Stage 8: ReviewAgent — validate design goals
    try:
        reviewer = agent_factory("review") if callable(agent_factory) else ReviewAgent()
        review_task = TaskContext(
            goal="Review design against requirements",
            context={"analysis_results": analysis_results, "specs": specs},
            use_llm=True,
            tool_registry=tool_router,
        )
        review_result = reviewer.execute_with_llm(review_task, llm_client)
        review_text = review_result.final_response or ""
        if _llm_stage_requires_halt(review_result):
            warnings.extend(review_result.warnings)
            return _halted_pipeline_result("review", review_text, specs, warnings)
    except Exception as exc:
        logger.error("Review stage failed: %s", exc)
        review_text = f"Review error: {exc}"
        return _halted_pipeline_result("review", review_text, specs, [review_text])

    return {
        "ok": True,
        "stages": {
            "plan": {"output": plan_text, "success": True},
            "knowledge": {"output": knowledge_text, "success": True},
            "architect": {"output": architect_text, "success": True},
            "design": {"output": design_text, "success": True, "data": design_dict},
            "optimize": {"output": optimize_text, "success": True},
            "analyze": {"output": analyze_text, "success": True},
            "report": {"output": report_text, "success": True},
            "review": {"output": review_text, "success": True},
        },
        "specs": specs,
        "errors": [],
        "warnings": warnings,
    }


def _halted_pipeline_result(
    stage: str,
    message: str,
    specs: dict[str, object],
    warnings: list[str],
    stage_data: dict | None = None,
) -> dict:
    return {
        "ok": False,
        "halted": True,
        "halted_stage": stage,
        "stages": {
            "plan": {"output": message if stage == "plan" else "", "success": stage != "plan"},
            "knowledge": {"output": message if stage == "knowledge" else "", "success": False},
            "architect": {"output": message if stage == "architect" else "", "success": stage != "architect"},
            "design": {
                "output": message if stage == "design" else "HALTED: fallback/degraded AI path requires user confirmation.",
                "success": False,
                "data": stage_data if stage == "design" and stage_data is not None else {},
            },
            "optimize": {"output": message if stage == "optimize" else "", "success": False},
            "analyze": {"output": message if stage == "analyze" else "", "success": False},
            "report": {"output": message if stage == "report" else "", "success": False},
            "review": {"output": message if stage == "review" else "", "success": False},
        },
        "specs": specs,
        "errors": warnings,
        "warnings": warnings,
    }


def _llm_stage_requires_halt(result: Any) -> bool:
    """Return True for degraded LLM stage results that must not look successful."""
    warnings = getattr(result, "warnings", []) or []
    execution_mode = getattr(result, "execution_mode", "llm") or "llm"
    return bool(warnings) or execution_mode != "llm"


def _knowledge_entries_from_result(result: Any) -> list[dict]:
    data = getattr(result, "data", {}) or {}
    search_results = data.get("search_results", []) if isinstance(data, dict) else []
    entries: list[dict] = []
    for item in search_results:
        if not isinstance(item, dict):
            continue
        source_id = str(item.get("id", "")).strip()
        content = str(item.get("content", "")).strip()
        if not source_id or not content:
            continue
        entries.append(
            {
                "id": source_id,
                "title": str(item.get("title") or item.get("source") or source_id),
                "content": content,
                "score": item.get("score"),
                "source": item.get("source", ""),
                "category": item.get("category", ""),
                "metadata": item.get("metadata", {}),
            }
        )
    return entries
