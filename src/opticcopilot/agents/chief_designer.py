"""Chief Optical Designer — the master AI orchestrator for autonomous lens design.

Integrates all subsystems: Memory, Reasoning, Design Loop, Merit Intelligence,
and existing agents into a single pipeline that mimics how a Chief Optical
Designer thinks and works.
"""

from __future__ import annotations

import json
import math
import os
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

from opticcopilot.agents.base import AgentResult, TaskContext
from opticcopilot.agents.explainer import explain_decision
from opticcopilot.agents.lens_architect import LensArchitectAgent
from opticcopilot.config import get_settings
from opticcopilot.core.design_loop import DesignLoop, LoopState
from opticcopilot.core.decisions import (
    DecisionOption,
    DecisionPoint,
    InteractionMode,
    normalize_interaction_mode,
    should_pause_decision,
)
from opticcopilot.core.llm import get_llm_client
from opticcopilot.core.requirements import DesignRequirements, parse_requirements_ai_first
from opticcopilot.memory.design_record import DesignRecord
from opticcopilot.memory.similarity import find_similar
from opticcopilot.memory.store import DesignMemory


class ChiefDesignResult:
    """Complete result from the Chief Designer pipeline."""

    def __init__(self) -> None:
        self.requirements: DesignRequirements | None = None
        self.design: dict[str, Any] = {}
        self.reasoning_trace: list[str] = []
        self.merit_function_config: dict[str, Any] = {}
        self.performance_metrics: dict[str, Any] = {}
        self.memory_id: str | None = None
        self.similar_designs: list[dict[str, Any]] = []
        self.loop_summary: dict[str, Any] = {}
        self.clarification_required: bool = False
        self.clarification_question: str = ""
        self.clarification_options: list[dict[str, Any]] = []
        self.decision_points: list[dict[str, Any]] = []
        self.decision_history: list[dict[str, Any]] = []
        self.success: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "requirements": self.requirements.model_dump() if self.requirements else {},
            "design": self.design,
            "reasoning_trace": self.reasoning_trace,
            "merit_function": self.merit_function_config,
            "performance": self.performance_metrics,
            "memory_id": self.memory_id,
            "similar_designs": self.similar_designs,
            "loop": self.loop_summary,
            "clarification_required": self.clarification_required,
            "clarification_question": self.clarification_question,
            "clarification_options": self.clarification_options,
            "decision_points": self.decision_points,
            "decision_history": self.decision_history,
            "success": self.success,
        }


class ChiefDesigner:
    """The AI Chief Optical Designer.

    Orchestrates the complete optical design pipeline from requirements
    to optimized lens with full reasoning trace and memory integration.
    """

    def __init__(
        self,
        memory_path: str = "data/design_history.db",
        max_iterations: int = 5,
        interaction_mode: str | None = None,
        decision_timeout_seconds: int | None = None,
    ) -> None:
        self.memory = DesignMemory(memory_path)
        self.lens_architect = LensArchitectAgent()
        self.max_iterations = max_iterations
        self.tool_registry = None
        settings = get_settings()
        self.interaction_mode: InteractionMode = normalize_interaction_mode(
            interaction_mode or settings.agents.interaction_mode
        )
        self.decision_timeout_seconds = (
            int(decision_timeout_seconds)
            if decision_timeout_seconds is not None
            else int(settings.agents.decision_timeout_seconds)
        )

    def design(
        self,
        requirements_text: str,
        *,
        interaction_mode: str | None = None,
        decision_timeout_seconds: int | None = None,
        confirmed_decisions: dict[str, Any] | None = None,
        starting_point_path: str | None = None,
    ) -> ChiefDesignResult:
        """Execute the complete autonomous design pipeline.

        Args:
            requirements_text: Natural language design requirements.
                Example: "Design a 50mm F4 Cooke Triplet for 35mm sensor"

        Returns:
            ChiefDesignResult with full design, reasoning, and metrics.
        """
        result = ChiefDesignResult()
        active_mode = normalize_interaction_mode(interaction_mode or self.interaction_mode)
        active_timeout = (
            int(decision_timeout_seconds)
            if decision_timeout_seconds is not None
            else self.decision_timeout_seconds
        )
        parsed_confirmed_decisions = _parse_confirmed_decisions(requirements_text)
        if confirmed_decisions:
            parsed_confirmed_decisions.update(
                {
                    str(key): str(value)
                    for key, value in confirmed_decisions.items()
                    if value is not None
                }
            )
        confirmed_decisions = parsed_confirmed_decisions
        requirements_confirmed = _confirmed_bool(
            confirmed_decisions.get("requirements")
        )

        # Stage 1: Parse requirements
        req = parse_requirements_ai_first(requirements_text)
        if starting_point_path:
            req.starting_point_path = str(starting_point_path)
        result.requirements = req
        result.reasoning_trace.append(f"已解析需求：EFL={req.efl}mm, F/{req.f_number}")
        if req.assumptions:
            result.reasoning_trace.extend(f"假设：{item}" for item in req.assumptions)
        unsupported_capability = _unsupported_requested_capability(req)
        if unsupported_capability:
            result.clarification_required = True
            result.clarification_question = unsupported_capability["message"]
            result.clarification_options = unsupported_capability["options"]
            result.reasoning_trace.append(
                f"设计终止：{unsupported_capability['message']}"
            )
            result.loop_summary = {
                "state": "unsupported_capability",
                "capability": unsupported_capability["capability"],
                "subtype": req.capability_subtype,
                "terminal": True,
            }
            return result
        if req.fallback_warnings:
            result.reasoning_trace.extend(req.fallback_warnings)
            if requirements_confirmed:
                result.decision_history.append(
                    _decision_history_entry(
                        decision_id="requirements",
                        stage="requirements",
                        question="确认规则解析的需求参数。",
                        chosen_value=req.model_dump(),
                        source=_confirmed_source(confirmed_decisions),
                        rationale=_confirmed_rationale(
                            confirmed_decisions,
                            "用户已确认规则解析结果，继续真实 Zemax 设计流程。",
                        ),
                    )
                )
                result.reasoning_trace.append(
                    "用户已确认规则解析结果，继续真实 Zemax 设计流程。"
                )
            elif active_mode != "auto":
                result.clarification_required = True
                result.clarification_question = (
                    "AI 需求提取降级为规则解析器。"
                    "请确认以下解析值或提供修正值后继续设计。"
                )
                result.clarification_options = [
                    {
                        "label": "确认解析值",
                        "value": {
                            "decision_id": "requirements",
                            **req.model_dump(),
                        },
                        "rationale": "确认后将使用规则解析的参数继续设计。",
                    }
                ]
                result.reasoning_trace.append(
                    "设计暂停：规则解析降级，等待用户确认。"
                )
                result.loop_summary = {
                    "state": "needs_clarification",
                    "missing": [],
                    "fallback_warnings": req.fallback_warnings,
                    "terminal": False,
                }
                return result
            else:
                result.reasoning_trace.append(
                    "自动模式：规则解析降级，自动采用解析值继续。"
                )

        missing = _missing_required_design_inputs(req)
        if missing:
            if active_mode == "auto":
                _fill_default_missing_inputs(req, missing)
                result.reasoning_trace.append(
                    f"自动模式：缺少 {missing}，已自动填充默认值继续设计。"
                )
                result.decision_history.append(
                    _decision_history_entry(
                        decision_id="missing_inputs",
                        stage="missing_inputs",
                        question="缺少必要参数",
                        chosen_value={"filled_defaults": missing},
                        source="auto",
                        rationale="自动模式下使用默认值填充缺失参数。",
                    )
                )
            else:
                clarification = _build_clarification_request(req, missing)
                result.clarification_required = True
                result.clarification_question = clarification["question"]
                result.clarification_options = clarification["options"]
                result.reasoning_trace.append(
                    "设计暂停：缺少必要参数，等待用户确认。"
                )
                result.loop_summary = {
                    "state": "needs_clarification",
                    "missing": missing,
                    "terminal": False,
                }
                return result

        # Stage 2: Search memory for similar designs
        req_dict = {k: v for k, v in req.model_dump().items() if v is not None}
        db = self.memory._db
        similar = find_similar(db, req_dict, top_k=3)
        result.similar_designs = [
            {"id": r.id, "efl": r.requirements.get("efl"), "status": r.status}
            for r, _ in similar
            if r.id
        ]
        if result.similar_designs:
            result.reasoning_trace.append(
                f"找到 {len(result.similar_designs)} 个相似历史设计可供参考"
            )

        # Stage 3 & 4: Reason about lens form and glass selection.
        # If the user explicitly named the lens form, treat that as confirmed
        # design intent and do not ask the LLM to re-infer the same choice.
        architect_used_fallback = False
        architect_fallback_warning = ""
        explicit_form = _explicit_lens_form(req)
        if explicit_form:
            form_result = {
                "form": explicit_form,
                "rationale": f"需求明确指定了 {explicit_form}。",
                "confidence": 0.98,
            }
            glass_result = [
                {
                    "source": "starting_point",
                    "reason": (
                        "使用选定 ZOS-API 起点文件中的玻璃处方，"
                        "除非后续玻璃库优化对其进行更改。"
                    ),
                }
            ]
            result.reasoning_trace.append(
                f"需求已指定镜头结构：{explicit_form}；未使用镜头结构回退。"
            )
        else:
            try:
                architect_result = self.lens_architect.execute_with_llm(
                    TaskContext(
                        goal="recommend lens form",
                        use_llm=True,
                        context=req_dict,
                        tool_registry=self.tool_registry,
                    ),
                    llm_client=get_llm_client(),
                )
                if architect_result.warnings or architect_result.execution_mode != "llm":
                    architect_used_fallback = True
                    architect_fallback_warning = (
                        architect_result.warnings[0]
                        if architect_result.warnings
                        else f"错误：LensArchitect 降级为 {architect_result.execution_mode}。"
                    )
                parsed = json.loads(architect_result.final_response)
                form = _normalize_lens_form(parsed.get("recommended_form", ""))
                if not form:
                    raise ValueError("No recommended_form in LLM response")
                form_result = {
                    "form": form,
                    "rationale": parsed.get("reasoning", ""),
                    "confidence": 0.9,
                }
                raw_glasses = parsed.get("glasses", [])
                if raw_glasses:
                    glass_result = []
                    for g in raw_glasses:
                        if isinstance(g, dict):
                            glass_result.append(g)
                        elif isinstance(g, str):
                            glass_result.append(
                                {"glass": g, "reason": "由 LLM 镜头架构师推荐"}
                            )
                else:
                    glass_result = self.lens_architect._reason_glass(req_dict, form)
                result.reasoning_trace.append(
                    f"LLM 镜头架构师推荐镜头结构：{form}"
                )
            except Exception as exc:
                architect_used_fallback = True
                architect_fallback_warning = (
                    f"错误：镜头架构 AI 失败；规则镜头结构/玻璃回退未确认。详情：{exc}"
                )
                form_result = self.lens_architect._reason_lens_form(req_dict)
                glass_result = self.lens_architect._reason_glass(
                    req_dict, form_result["form"]
                )
                result.reasoning_trace.append(
                    f"LLM 不可用（{exc}）；使用未确认的规则镜头结构和玻璃选择"
                )

        if architect_used_fallback:
            result.clarification_required = True
            result.clarification_question = (
                "镜头架构 AI 已降级为规则推荐。"
                "请确认建议的镜头结构/玻璃后再开始 Zemax 设计。"
            )
            result.clarification_options = [
                {
                    "label": "确认建议的架构",
                    "value": {
                        "form": form_result.get("form", ""),
                        "glasses": glass_result,
                    },
                    "rationale": "用户确认后将使用回退推荐继续设计。",
                }
            ]
            result.reasoning_trace.append(architect_fallback_warning)
            result.reasoning_trace.append(
                "设计暂停：镜头架构回退需要用户确认。"
            )
            result.loop_summary = {
                "state": "needs_clarification",
                "missing": [],
                "fallback_warnings": [architect_fallback_warning],
                "terminal": False,
            }
            return result

        _enforce_requirement_lens_form(req, form_result, result)
        confirmed_lens_form = confirmed_decisions.get("lens_form")
        if confirmed_lens_form:
            form_result["form"] = _normalize_lens_form(str(confirmed_lens_form))
            form_result["rationale"] = (
                f"用户确认镜头结构 {form_result['form']}。"
            )
            result.decision_history.append(
                _decision_history_entry(
                    decision_id="lens_form",
                    stage="lens_form",
                    question="选择镜头结构。",
                    chosen_value={"lens_form": form_result["form"]},
                    source=_confirmed_source(confirmed_decisions),
                    rationale=_confirmed_rationale(
                        confirmed_decisions,
                        "用户在请求中确认了镜头结构。",
                    ),
                )
            )
        elif not explicit_form:
            lens_form_decision = _build_lens_form_decision(
                req,
                form_result,
                timeout_seconds=active_timeout,
            )
            if should_pause_decision("lens_form", active_mode):
                _pause_for_decision(
                    result,
                    lens_form_decision,
                    state="needs_lens_form_confirmation",
                )
                return result
            result.decision_history.append(
                _decision_history_entry(
                    decision_id=lens_form_decision.id,
                    stage=lens_form_decision.stage,
                    question=lens_form_decision.question,
                    chosen_value=lens_form_decision.recommended_option.value,
                    source="auto",
                    rationale=lens_form_decision.recommended_option.rationale,
                )
            )
            result.reasoning_trace.append(
                "决策 lens_form：自动模式采用 "
                f"{form_result['form']}，原因：{form_result.get('rationale', '')}"
            )

        form_explanation = explain_decision("lens_form", req_dict, form_result)
        result.reasoning_trace.append(form_explanation)

        glass_decision = _build_glass_decision(
            glass_result,
            timeout_seconds=active_timeout,
        )
        confirmed_glass_policy = confirmed_decisions.get("glass_policy")
        if confirmed_glass_policy:
            result.decision_history.append(
                _decision_history_entry(
                    decision_id="glass",
                    stage="glass",
                    question=glass_decision.question,
                    chosen_value={"glass_policy": confirmed_glass_policy},
                    source=_confirmed_source(confirmed_decisions),
                    rationale=_confirmed_rationale(
                        confirmed_decisions,
                        "用户在请求中确认了玻璃策略。",
                    ),
                )
            )
        elif should_pause_decision("glass", active_mode):
            _pause_for_decision(
                result,
                glass_decision,
                state="needs_glass_confirmation",
            )
            return result
        else:
            result.decision_history.append(
                _decision_history_entry(
                    decision_id=glass_decision.id,
                    stage=glass_decision.stage,
                    question=glass_decision.question,
                    chosen_value=glass_decision.recommended_option.value,
                    source="auto",
                    rationale=glass_decision.recommended_option.rationale,
                )
            )

        glass_explanation = explain_decision(
            "glass_choice",
            {"lens_form": form_result["form"]},
            {"glasses": glass_result},
        )
        result.reasoning_trace.append(glass_explanation)

        # Stage 5: Build design structure
        result.design = {
            "name": req.raw_text[:60] or "未命名设计",
            "lens_form": form_result["form"],
            "glasses": [g.get("glass", "") for g in glass_result],
            "efl": req.efl,
            "f_number": req.f_number,
            "fov": req.fov,
            "surfaces": _estimate_surface_count(form_result["form"]),
        }

        try:
            from opticcopilot.knowledge.starting_point import select_starting_point

            starting_point, starting_candidates = select_starting_point(
                req,
                form_result["form"],
            )
            if starting_point is None and req.lens_type:
                alternate_starting_point, alternate_candidates = select_starting_point(
                    req,
                    req.lens_type,
                )
                if alternate_starting_point is not None:
                    result.reasoning_trace.append(
                        "LLM 镜头结构没有对应的 Zemax 起点文件；"
                        f"使用用户解析的 lens_type '{req.lens_type}' 进行起点选择。"
                    )
                    starting_point = alternate_starting_point
                    starting_candidates = alternate_candidates
                    result.design["lens_form"] = req.lens_type
        except Exception as exc:
            result.clarification_required = True
            result.clarification_question = (
                f"请求的 Zemax 起点文件无法使用：{exc}。"
                "请提供有效的 .zmx/.zos starting_point_path。"
            )
            result.clarification_options = []
            result.reasoning_trace.append(
                "设计暂停：无效或不可用的 Zemax 起点文件。"
            )
            result.loop_summary = {
                "state": "needs_clarification",
                "missing": ["starting_point_path"],
                "terminal": False,
            }
            return result

        if starting_point is None:
            result.clarification_required = True
            result.clarification_question = (
                "未找到适合所选镜头结构 "
                f"'{form_result['form']}' 的 Zemax 起点 .zmx/.zos 文件。"
                "请在设计开始前提供 starting_point_path 指向有效的 Zemax 文件。"
            )
            result.clarification_options = [
                candidate.to_dict() for candidate in starting_candidates[:3]
            ]
            result.reasoning_trace.append(
                "设计暂停：缺少起点文件，未替换为硬编码处方。"
            )
            result.loop_summary = {
                "state": "needs_clarification",
                "missing": ["starting_point_path"],
                "terminal": False,
            }
            return result

        candidate_options = [
            _starting_point_option(candidate, recommended=(index == 0))
            for index, candidate in enumerate(starting_candidates[:8])
            if candidate.path.suffix.lower() in {".zmx", ".zos"}
        ]
        result.design["starting_point_candidates"] = [
            option["value"] for option in candidate_options
        ]
        if not req.starting_point_path:
            question = (
                "请在优化开始前选择 Zemax 起点文件。"
                "推荐选项基于镜头结构兼容性和数值匹配度，"
                "但 OpticCopilot 不会加载或优化任何候选文件，"
                "直到您确认一个或提供自定义 starting_point_path。"
            )
            decision = DecisionPoint(
                id="starting_point",
                stage="starting_point",
                question=question,
                options=[
                    DecisionOption(
                        label=str(option["label"]),
                        value=option["value"],
                        rationale=str(option.get("rationale", "")),
                        recommended=bool(option.get("recommended")),
                    )
                    for option in candidate_options
                ],
                allow_custom=True,
                custom_hint="请粘贴 .zmx 或 .zos 起点文件路径。",
                timeout_seconds=active_timeout,
            )
            clarification_payload = decision.to_clarification_payload()
            result.decision_points = [clarification_payload["decision_point"]]
            result.design["decision_point"] = clarification_payload["decision_point"]
            if should_pause_decision("starting_point", active_mode):
                result.clarification_required = True
                result.clarification_question = clarification_payload["clarification_question"]
                result.clarification_options = clarification_payload["clarification_options"]
                result.reasoning_trace.append(
                    "设计暂停：已找到起点候选文件，等待用户确认。"
                )
                result.loop_summary = {
                    "state": "needs_starting_point_confirmation",
                    "missing": ["starting_point_path"],
                    "interaction_mode": active_mode,
                    "terminal": False,
                }
                return result
            result.decision_history.append(
                {
                    "decision_id": decision.id,
                    "stage": decision.stage,
                    "question": decision.question,
                    "chosen_value": decision.recommended_option.value,
                    "source": "auto",
                    "rationale": decision.recommended_option.rationale,
                }
            )
            result.reasoning_trace.append(
                "决策 starting_point：自动模式采用推荐的 "
                f"Zemax 起点 {decision.recommended_option.value.get('path')}，"
                f"原因：{decision.recommended_option.rationale}"
            )

        result.design["starting_point_path"] = str(starting_point.path)
        result.design["starting_point_source"] = starting_point.source
        result.design["starting_point_rationale"] = starting_point.rationale
        result.design["starting_point_candidates"] = [
            candidate.to_dict()
            for candidate in starting_candidates
            if candidate.path.suffix.lower() in {".zmx", ".zos"}
        ][:32]
        if req.starting_point_path and not any(
            entry.get("stage") == "starting_point" for entry in result.decision_history
        ):
            result.decision_history.append(
                _decision_history_entry(
                    decision_id="starting_point",
                    stage="starting_point",
                    question="请在优化开始前选择 Zemax 起点文件。",
                    chosen_value={"path": str(starting_point.path)},
                    source=_confirmed_source(confirmed_decisions),
                    rationale=_confirmed_rationale(
                        confirmed_decisions,
                        "用户在请求中确认了起点文件路径。",
                    ),
                )
            )
        result.reasoning_trace.append(
            f"初始 Zemax 起点候选：{starting_point.path}（{starting_point.rationale}）"
        )

        # Stage 6: Build merit function config
        result.merit_function_config = _build_initial_merit(req, form_result["form"])
        result.reasoning_trace.append(
            "默认采用固定结构局部优化：加载真实 Zemax 起点后只调整受保护变量，"
            "不运行全局结构搜索、不自动加入非球面。"
        )
        optimization_decision = _build_optimization_strategy_decision(
            result.merit_function_config,
            timeout_seconds=active_timeout,
        )
        confirmed_strategy = confirmed_decisions.get("optimization_strategy")
        if confirmed_strategy:
            strategy_config = _strategy_from_confirmation(str(confirmed_strategy))
            result.merit_function_config["strategy"] = strategy_config
            result.merit_function_config["optimization_type"] = strategy_config[
                "optimization_type"
            ]
            _apply_optimization_focus_to_merit(
                result.merit_function_config,
                strategy_config,
            )
            result.decision_history.append(
                _decision_history_entry(
                    decision_id="optimization_strategy",
                    stage="optimization_strategy",
                    question=optimization_decision.question,
                    chosen_value=strategy_config,
                    source=_confirmed_source(confirmed_decisions),
                    rationale=_confirmed_rationale(
                        confirmed_decisions,
                        "用户在请求中确认了优化策略。",
                    ),
                )
            )
            if confirmed_decisions.get("optimization_next_step"):
                result.decision_history.append(
                    _decision_history_entry(
                        decision_id="optimization_next_step",
                        stage="optimization_next_step",
                        question="上一轮真实 Zemax 优化后，用户选择下一步工作。",
                        chosen_value={
                            "next_step": confirmed_decisions["optimization_next_step"],
                            "optimization_strategy": str(confirmed_strategy),
                        },
                        source=_confirmed_source(confirmed_decisions),
                        rationale=_confirmed_rationale(
                            confirmed_decisions,
                            "用户确认上一轮真实分析后的下一步优化侧重点。",
                        ),
                    )
                )
        elif should_pause_decision("optimization_strategy", active_mode):
            _pause_for_decision(
                result,
                optimization_decision,
                state="needs_optimization_strategy_confirmation",
            )
            return result
        else:
            result.decision_history.append(
                _decision_history_entry(
                    decision_id=optimization_decision.id,
                    stage=optimization_decision.stage,
                    question=optimization_decision.question,
                    chosen_value=optimization_decision.recommended_option.value,
                    source="auto",
                    rationale=optimization_decision.recommended_option.rationale,
                )
            )

        asphere_decision = _build_asphere_policy_decision(
            req,
            timeout_seconds=active_timeout,
        )
        confirmed_allow_aspheres = confirmed_decisions.get("allow_aspheres")
        if confirmed_allow_aspheres is not None:
            req.allow_aspheres = _confirmed_bool(confirmed_allow_aspheres)
            max_aspheres = _confirmed_int(confirmed_decisions.get("max_asphere_surfaces"))
            if max_aspheres is not None:
                req.max_asphere_surfaces = max_aspheres
            result.decision_history.append(
                _decision_history_entry(
                    decision_id="asphere",
                    stage="asphere",
                    question=asphere_decision.question,
                    chosen_value={
                        "allow_aspheres": req.allow_aspheres,
                        "max_asphere_surfaces": req.max_asphere_surfaces or 0,
                    },
                    source=_confirmed_source(confirmed_decisions),
                    rationale=_confirmed_rationale(
                        confirmed_decisions,
                        "用户已确认非球面授权策略。",
                    ),
                )
            )
        elif (
            req.allow_aspheres is None
            and active_mode == "full"
            and should_pause_decision("asphere", active_mode)
        ):
            _pause_for_decision(
                result,
                asphere_decision,
                state="needs_asphere_policy_confirmation",
            )
            return result
        elif req.allow_aspheres is None:
            recommended = asphere_decision.recommended_option.value
            req.allow_aspheres = bool(recommended.get("allow_aspheres", False))
            req.max_asphere_surfaces = int(recommended.get("max_asphere_surfaces", 0) or 0)
            result.decision_history.append(
                _decision_history_entry(
                    decision_id="asphere",
                    stage="asphere",
                    question=asphere_decision.question,
                    chosen_value=recommended,
                    source="auto",
                    rationale=asphere_decision.recommended_option.rationale,
                )
            )

        # Stage 7: Set up design loop
        targets = {}
        if req.mtf_target:
            targets["mtf"] = req.mtf_target
        if req.distortion_limit:
            targets["distortion"] = req.distortion_limit
        if req.cra_max:
            targets["cra"] = req.cra_max

        loop = DesignLoop(max_iterations=self.max_iterations, targets=targets)
        loop.start()

        # Stage 8: Run real Zemax design loop
        try:
            self._zemax_design_loop(
                req,
                result,
                loop,
                targets,
                interaction_mode=active_mode,
                decision_timeout_seconds=active_timeout,
                confirmed_decisions=confirmed_decisions,
            )
        except Exception as exc:
            result.reasoning_trace.append(
                f"Zemax 设计循环失败：{exc}"
            )
            result.reasoning_trace.append(
                "设计终止：未替换为规则或模拟光学结果。"
            )
            loop.state = LoopState.FAILED
            loop.record_iteration({
                "action": "halt",
                "reason": f"Real Zemax design loop failed: {exc}",
            })

        result.loop_summary = loop.summary()
        result.loop_summary["history"] = loop.history
        result.performance_metrics = getattr(loop, "_current_metrics", {})
        acceptance_passed = _acceptance_passed(result.performance_metrics)
        result.loop_summary["acceptance_passed"] = acceptance_passed
        result.success = loop.is_complete() and acceptance_passed
        if loop.is_complete() and not acceptance_passed:
            result.loop_summary["completed_with_issues"] = True
            result.loop_summary["reason"] = "真实 Zemax 设计结果未通过验收。"
            result.reasoning_trace.append(
                "设计已得到真实 Zemax 分析结果，但像质/验收指标未通过；"
                "不标记为成功。"
            )

        # Stage 9: Save to memory
        record = DesignRecord(
            requirements=req_dict,
            lens_structure=result.design,
            performance_metrics=result.performance_metrics,
            status="complete" if result.success else "completed_with_issues",
            reasoning_trace=result.reasoning_trace,
            decision_history=result.decision_history,
            merit_config=result.merit_function_config,
        )
        result.memory_id = self.memory.remember(record)

        result.reasoning_trace.append(
            f"设计已保存至记忆库（ID: {result.memory_id[:8]}...）"
        )

        return result

    def execute(self, task: TaskContext) -> AgentResult:
        """Execute the Chief Designer as an AgentProtocol adapter.

        Wraps the existing .design() method to conform to the AgentProtocol
        interface expected by the agent orchestrator.
        """
        req = task.context.get("requirements_text") or task.goal
        result = self.design(req)
        return AgentResult(
            success=result.success,
            data=result.to_dict(),
            messages=result.reasoning_trace,
        )

    def _zemax_design_loop(
        self,
        req: DesignRequirements,
        result: ChiefDesignResult,
        loop: DesignLoop,
        targets: dict[str, float],
        *,
        interaction_mode: InteractionMode,
        decision_timeout_seconds: int,
        confirmed_decisions: dict[str, str],
    ) -> None:
        """Execute real Zemax design via ZOS-API.

        Loads a real Zemax starting point or creates a real ZOS-API system,
        builds a merit function, then runs optimization and analysis. Failures
        halt the design; no simulated optical result is substituted.
        """
        from opticcopilot.zemax.connection import ZemaxConnection
        from opticcopilot.zemax.system import (
            set_material_catalog,
            set_wavelength_preset,
        )
        from opticcopilot.zemax.surfaces import (
            configure_optimization_variables,
        )
        from opticcopilot.zemax.aperture import apply_aperture_from_requirements
        from opticcopilot.zemax.fields import set_fields
        from opticcopilot.zemax.merit import build_merit_function
        from opticcopilot.zemax.wavelengths import set_wavelengths

        conn = ZemaxConnection()
        conn.connect(mode="standalone")

        lens_form = _normalize_lens_form(str(result.design.get("lens_form", "")))
        candidate_paths = _starting_point_probe_paths(req, result)
        if not candidate_paths:
            raise RuntimeError(
                "未选择 Zemax 起点文件；硬编码处方已禁用。"
            )

        chosen = _choose_viable_starting_point(
            conn,
            req,
            result,
            candidate_paths=candidate_paths,
        )
        starting_point_path = chosen["path"]
        conn.open_system(str(starting_point_path))
        try:
            from opticcopilot.zemax.materials import ensure_common_glass_catalogs

            added_catalogs = ensure_common_glass_catalogs(conn)
            if added_catalogs:
                result.reasoning_trace.append(
                    f"已自动添加常用玻璃库：{', '.join(added_catalogs)}"
                )
        except Exception as exc:
            result.reasoning_trace.append(f"自动添加玻璃库失败：{exc}")
        result.reasoning_trace.append(
            f"已加载 Zemax 起点文件：{starting_point_path}"
        )
        initial_surface_count = int(conn.primary_system.LDE.NumberOfSurfaces)
        result.design["starting_point_surface_count"] = initial_surface_count
        result.design["surfaces"] = initial_surface_count
        result.design["glasses"] = _extract_lens_materials(conn.primary_system)

        _prepare_starting_point_system(
            conn,
            req,
            set_material_catalog=set_material_catalog,
            set_wavelengths=set_wavelengths,
            set_wavelength_preset=set_wavelength_preset,
            set_aperture_for_requirements=apply_aperture_from_requirements,
            set_fields=set_fields,
            lens_form=lens_form,
            result=result,
        )
        feasibility = _validate_pre_merit_feasibility(conn)
        result.reasoning_trace.append(
            f"评价函数前光线可行性检查通过：{feasibility}"
        )

        # Build Merit Function from intelligent config
        build_merit_function(conn, result.merit_function_config)

        variables = configure_optimization_variables(
            conn,
            lens_form=lens_form,
            allow_air_gap_thickness=True,
        )
        result.reasoning_trace.append(
            f"已设置受保护的优化变量：{variables}"
        )

        # Run the real Zemax optimization loop. If it cannot improve the real
        # merit function, stop honestly instead of switching to a weaker path.
        try:
            from opticcopilot.core.optimization_loop import OptimizationLoop

            finish_requested = str(
                confirmed_decisions.get("optimization_next_step") or ""
            ).strip().lower() in {"finish", "done", "complete", "report"}
            if finish_requested:
                analysis_loop = OptimizationLoop(max_iterations=1)
                final_metrics = analysis_loop._analyze_system(conn)
                final_error = analysis_loop._invalid_metrics_reason(final_metrics)
                if final_error:
                    raise RuntimeError(f"Final real Zemax analysis is invalid: {final_error}")
                loop.history = [
                    {
                        "action": "finish_from_user_checkpoint",
                        "metrics": deepcopy(final_metrics),
                    }
                ]
                loop._current_metrics = deepcopy(final_metrics)
                loop.iteration = 0
                loop.state = LoopState.COMPLETE
                result.design["finish_requested"] = True
                result.reasoning_trace.append(
                    "用户选择完成；已从当前真实 Zemax 快照重新分析并准备生成报告。"
                )
                opt_result = None
            else:
                opt_result = None

            should_pause_after_iteration = should_pause_decision(
                "optimization_next_step", interaction_mode
            )
            run_iterations = 1 if should_pause_after_iteration else self.max_iterations
            opt_loop = OptimizationLoop(max_iterations=run_iterations)
            opt_specs = {
                key: value
                for key, value in {
                    "mtf_target": targets.get("mtf"),
                    "distortion_limit": targets.get("distortion"),
                    "cra_max": targets.get("cra"),
                }.items()
                if value is not None
            }
            if opt_result is None and not finish_requested:
                opt_result = opt_loop.run(
                    system=conn,
                    specs=opt_specs,
                    merit_config=result.merit_function_config,
                    max_iterations=run_iterations,
                    lens_form=lens_form,
                    optimization_strategy=result.merit_function_config.get("strategy", {}),
                )
            if not finish_requested and opt_result.get("success"):
                result.reasoning_trace.append(
                    f"优化循环完成 {opt_result['best_iteration']} 次迭代"
                )
                if opt_result.get("best_snapshot_path"):
                    result.reasoning_trace.append(
                        f"最佳版本已保存至 {opt_result['best_snapshot_path']}"
                    )
                optimization_history = opt_result.get("history", [])
                loop.history = optimization_history
                loop._current_metrics = deepcopy(opt_result.get("best_metrics", {}))
                if isinstance(loop._current_metrics, dict):
                    loop._current_metrics["optimization_history"] = deepcopy(optimization_history)
                    loop._current_metrics["starting_point_path"] = result.design.get(
                        "starting_point_path"
                    )
                    loop._current_metrics["starting_point_source"] = result.design.get(
                        "starting_point_source"
                    )
                    loop._current_metrics["starting_point_name"] = result.design.get(
                        "starting_point_name"
                    )
                    loop._current_metrics["starting_point_rationale"] = result.design.get(
                        "starting_point_rationale"
                    )
                    loop._current_metrics["starting_point_probe"] = deepcopy(
                        result.design.get("starting_point_probe")
                    )
                    loop._current_metrics["starting_point_screening"] = deepcopy(
                        result.design.get("starting_point_screening")
                    )
                    if optimization_history:
                        last_entry = optimization_history[-1]
                        if isinstance(last_entry, dict) and last_entry.get("optimization"):
                            loop._current_metrics["optimization"] = deepcopy(
                                last_entry["optimization"]
                )
                loop.iteration = opt_result.get("best_iteration", 0)
                if (
                    should_pause_after_iteration
                    and optimization_history
                    and not _acceptance_passed(loop._current_metrics)
                ):
                    snapshot_path = str(opt_result.get("best_snapshot_path") or "")
                    if not snapshot_path:
                        checkpoint_dir = Path("data/outputs/interactive_checkpoints")
                        checkpoint_dir.mkdir(parents=True, exist_ok=True)
                        checkpoint_path = (
                            checkpoint_dir
                            / f"{_safe_output_stem(req.raw_text)}_{loop.iteration}_next_step.zmx"
                        ).resolve()
                        conn.save_system(str(checkpoint_path))
                        snapshot_path = str(checkpoint_path)
                    if snapshot_path:
                        loop._current_metrics["continue_from_snapshot"] = snapshot_path
                    decision = _build_post_iteration_optimization_decision(
                        loop._current_metrics,
                        optimization_history,
                        snapshot_path=snapshot_path,
                        timeout_seconds=decision_timeout_seconds,
                    )
                    _pause_for_decision(
                        result,
                        decision,
                        state="needs_post_iteration_optimization_decision",
                    )
                    loop.state = LoopState.REFINING
                    result.reasoning_trace.append(
                        "Zemax 已完成一轮真实优化并保存快照，等待用户选择下一轮优化侧重点。"
                    )
                    conn.disconnect()
                    return
                loop.state = LoopState.COMPLETE
            elif not finish_requested:
                error_msg = opt_result.get("error") or "优化循环未能改善"
                result.reasoning_trace.append(f"优化循环：{error_msg}")
                loop.history = opt_result.get("history", [])
                loop._current_metrics = opt_result.get("best_metrics", {})
                raise RuntimeError(error_msg)
        except Exception as exc:
            result.reasoning_trace.append(
                f"优化循环已停止：{exc}"
            )
            raise

        _assert_surface_count_unchanged(
            conn,
            initial_surface_count,
            stage="固定结构优化",
        )
        result.design["final_surface_count"] = int(conn.primary_system.LDE.NumberOfSurfaces)

        # Stage 8b: Asphere optimization (if allowed and beneficial)
        self._try_asphere_optimization(conn, req, result, loop)
        result.design["final_surface_count"] = int(conn.primary_system.LDE.NumberOfSurfaces)

        # Save the design and generate a report from the real analysis data.
        from pathlib import Path
        from opticcopilot.reports.generator import generate_report

        output_dir = Path("data/outputs")
        output_dir.mkdir(parents=True, exist_ok=True)
        stem = _safe_output_stem(req.raw_text)
        save_path = str((output_dir / f"{stem}_{loop.iteration}.zmx").resolve())
        conn.save_system(save_path)
        result.design["zmx_path"] = save_path

        report_path = str((output_dir / f"{stem}_{loop.iteration}_report.md").resolve())
        analyses = dict(getattr(loop, "_current_metrics", {}) or {})
        analyses["decision_history"] = result.decision_history
        report_text = generate_report(
            result.design.get("name", "OpticCopilot Design"),
            analyses,
            output_path=report_path,
        )
        if not report_text:
            raise RuntimeError("报告生成返回空输出")
        result.design["report_path"] = report_path
        conn.disconnect()

        result.reasoning_trace.append(
            f"设计已保存至 {save_path}（{loop.iteration} 次优化循环）"
        )
        result.reasoning_trace.append(f"报告已保存至 {report_path}")

    def _try_asphere_optimization(
        self,
        conn: Any,
        req: "DesignRequirements",
        result: ChiefDesignResult,
        loop: "DesignLoop",
    ) -> None:
        """Attempt aspheric optimization only when the user explicitly allows it.

        Runs after the main spherical optimization loop only for explicit
        asphere requests. Uses rollback-safe
        ``optimize_aspheres`` — if it doesn't improve real merit, the prior
        state is restored automatically.
        """
        if req.allow_aspheres is not True:
            result.reasoning_trace.append(
                "非球面优化已跳过：当前生产默认保持球面固定结构；"
                "只有用户明确允许非球面时才会启用。"
            )
            return

        current_metrics = getattr(loop, "_current_metrics", {}) or {}
        if result.design.get("finish_requested"):
            result.reasoning_trace.append(
                "用户已选择保持当前快照并生成报告；跳过后续非球面优化。"
            )
            return
        acceptance = current_metrics.get("acceptance", {})
        avg_mtf = current_metrics.get("average_mtf", 0)
        # Skip if design is already excellent (all checks pass and MTF > 0.5)
        if acceptance.get("passed") and avg_mtf > 0.5:
            result.reasoning_trace.append(
                f"非球面优化已跳过：设计已满足验收标准"
                f"（平均 MTF {avg_mtf:.3f} > 0.5）。"
            )
            return

        try:
            from opticcopilot.zemax.asphere_optimizer import optimize_aspheres

            max_surfaces = req.max_asphere_surfaces or 3
            asphere_result = optimize_aspheres(
                conn,
                max_surfaces=max_surfaces,
                timeout=20,
            )
            if asphere_result.get("success"):
                surfaces = asphere_result.get("aspherized_surfaces", [])
                improvement = asphere_result.get("improvement", 0)
                result.reasoning_trace.append(
                    f"非球面优化在面 {surfaces} 上改善评价函数 {improvement:.4f}。"
                )
                result.design["aspheric_surfaces"] = surfaces
                result.design["asphere_result"] = {
                    "success": True,
                    "surfaces": surfaces,
                    "improvement": improvement,
                    "readback": asphere_result.get("asphere_readback", []),
                }
                # Re-analyze after asphere to update metrics
                from opticcopilot.core.optimization_loop import OptimizationLoop
                temp_loop = OptimizationLoop(max_iterations=1)
                updated_metrics = temp_loop._analyze_system(conn)
                loop._current_metrics = updated_metrics
                result.reasoning_trace.append(
                    f"非球面后分析：平均 MTF {updated_metrics.get('average_mtf', 0):.4f}，"
                    f"最差弥散斑 {updated_metrics.get('worst_field_rms_spot', 0):.3f} μm。"
                )
            else:
                error = asphere_result.get("error", "no improvement")
                result.reasoning_trace.append(
                    f"非球面优化已尝试但无收益：{error}。"
                    "保留此前球面设计。"
                )
                result.design["asphere_result"] = {
                    "success": False,
                    "reason": error,
                }
        except Exception as exc:
            result.reasoning_trace.append(
                f"非球面优化失败（{exc}）；保留球面设计。"
            )


_SURFACE_COUNT_MAP = {
    "cemented_doublet": 3,
    "doublet": 3,
    "cooke_triplet": 6,
    "double_gauss": 10,
    "telephoto": 8,
    "inverted_telephoto": 12,
    "wide_angle": 12,
    "petzval": 8,
    "cassegrain": 10,
    "newtonian": 6,
    "ritchey_chretien": 10,
    "catadioptric": 12,
    "three_mirror": 12,
    "reflective": 10,
}


def _enforce_requirement_lens_form(
    req: DesignRequirements,
    form_result: dict[str, Any],
    result: ChiefDesignResult,
) -> None:
    """Let explicit user class constraints override incompatible LLM form labels."""
    requested = _normalize_lens_form(req.lens_type or "")
    selected = _normalize_lens_form(str(form_result.get("form", "")))
    if requested == "wide_angle" and req.fov and req.fov > 60:
        if selected not in {"wide_angle", "inverted_telephoto"}:
            form_result["form"] = "wide_angle"
            form_result["rationale"] = (
                f"覆盖不兼容的 LLM 镜头结构 '{selected}'，因为用户"
                f"指定了 {req.fov} 度广角镜头。需要广角起点。"
            )
            result.reasoning_trace.append(
                "LLM 镜头结构与明确的广角/视场约束不兼容；"
                "使用 wide_angle 进行起点选择。"
            )
    elif requested in {"microscope", "relay"} and selected != requested:
        form_result["form"] = requested
        form_result["rationale"] = (
            f"覆盖不兼容的 LLM 镜头结构 '{selected}'，因为用户指定了"
            f"有限共轭 {requested} 系统。"
        )
        result.reasoning_trace.append(
            f"LLM 镜头结构与明确的 {requested} 约束不兼容；"
            f"使用 {requested} 进行光阑和起点选择。"
        )


def _explicit_lens_form(req: DesignRequirements) -> str:
    """Return a normalized lens form when the user explicitly named one."""
    requested = _normalize_lens_form(req.lens_type or "")
    if requested in {
        "cemented_doublet",
        "cooke_triplet",
        "double_gauss",
        "wide_angle",
        "microscope",
        "relay",
        "telephoto",
        "inverted_telephoto",
        "cassegrain",
        "newtonian",
        "ritchey_chretien",
        "catadioptric",
        "three_mirror",
        "reflective",
    }:
        return requested
    return ""


def _normalize_lens_form(form: str) -> str:
    normalized = form.strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "cooke": "cooke_triplet",
        "triplet": "cooke_triplet",
        "cooke_triplet": "cooke_triplet",
        "cemented_doublet": "cemented_doublet",
        "achromatic_doublet": "cemented_doublet",
        "doublet": "cemented_doublet",
        "double_gauss": "double_gauss",
        "double-gauss": "double_gauss",
        "wide_angle": "wide_angle",
        "wide-angle": "wide_angle",
        "singlet": "singlet",
        "microscope": "microscope",
        "relay": "relay",
        "rc": "ritchey_chretien",
        "ritchey": "ritchey_chretien",
        "ritchey_chretien": "ritchey_chretien",
        "cassegrain": "cassegrain",
        "newtonian": "newtonian",
        "catadioptric": "catadioptric",
        "schmidt": "catadioptric",
        "maksutov": "catadioptric",
        "three_mirror": "three_mirror",
        "reflective": "reflective",
    }
    return aliases.get(normalized, normalized)


def _safe_output_stem(text: str, limit: int = 48) -> str:
    """Create a filesystem-safe output stem from a free-form request."""
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", text.strip())
    stem = stem.strip("._-")
    if not stem:
        stem = "opticcopilot_design"
    return stem[:limit].strip("._-") or "opticcopilot_design"


def _estimate_surface_count(form: str) -> int:
    return _SURFACE_COUNT_MAP.get(_normalize_lens_form(form), 8)


def _extract_lens_materials(system: Any) -> list[str]:
    """Read real glass names from the active Zemax LDE."""
    materials: list[str] = []
    lde = system.LDE
    for index in range(1, int(lde.NumberOfSurfaces) - 1):
        material = str(getattr(lde.GetSurfaceAt(index), "Material", "") or "").strip()
        if material and material not in materials:
            materials.append(material)
    return materials


def _assert_surface_count_unchanged(
    system_or_conn: Any,
    expected_count: int,
    *,
    stage: str,
) -> None:
    """Fail loudly if a supposedly fixed-structure phase changes LDE surface count."""
    sys = (
        system_or_conn.primary_system
        if hasattr(system_or_conn, "primary_system")
        else system_or_conn
    )
    actual_count = int(sys.LDE.NumberOfSurfaces)
    if actual_count != int(expected_count):
        raise RuntimeError(
            f"{stage} 后表面数发生变化：起点 {expected_count} 面，当前 {actual_count} 面。"
            "固定结构生产流程禁止自动改变镜头结构。"
        )


def _starting_point_probe_paths(
    req: DesignRequirements,
    result: ChiefDesignResult,
) -> list[str]:
    """Return the real starting-point paths to probe, respecting explicit user choice."""
    if req.starting_point_path:
        return [str(req.starting_point_path)]
    candidate_paths = [
        str(candidate.get("path"))
        for candidate in result.design.get("starting_point_candidates", [])
        if isinstance(candidate, dict) and candidate.get("path")
    ]
    if result.design.get("starting_point_path"):
        candidate_paths.insert(0, str(result.design["starting_point_path"]))
    return list(dict.fromkeys(candidate_paths))


def _choose_viable_starting_point(
    conn: Any,
    req: DesignRequirements,
    result: ChiefDesignResult,
    candidate_paths: list[str],
) -> dict[str, Any]:
    """Use real ZOS-API probes to choose a starting point that can be optimized."""
    from opticcopilot.zemax.aperture import apply_aperture_from_requirements
    from opticcopilot.zemax.analysis import get_system_metrics
    from opticcopilot.zemax.fields import set_fields
    from opticcopilot.zemax.merit import build_merit_function, get_merit_function_value
    from opticcopilot.zemax.system import set_material_catalog, set_wavelength_preset
    from opticcopilot.zemax.wavelengths import set_wavelengths

    viable: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for path in candidate_paths[:24]:
        try:
            conn.open_system(str(path))
            _prepare_starting_point_system(
                conn,
                req,
                set_material_catalog=set_material_catalog,
                set_wavelengths=set_wavelengths,
                set_wavelength_preset=set_wavelength_preset,
                set_aperture_for_requirements=apply_aperture_from_requirements,
                set_fields=set_fields,
                lens_form=result.design.get("lens_form", req.lens_type),
                result=None,
            )
            usage_audit = _starting_point_usage_audit(path, conn)
            feasibility = _validate_pre_merit_feasibility(conn)
            build_merit_function(
                conn,
                result.merit_function_config,
                write_diagnostics=False,
            )
            merit = float(get_merit_function_value(conn))
            if not math.isfinite(merit) or abs(merit) >= 9e8:
                raise RuntimeError(f"优化向导产生无效评价值 {merit!r}")
            metrics = get_system_metrics(conn)
            efl_error = _relative_error(metrics.get("efl"), req.efl)
            f_number_error = _relative_error(metrics.get("f_number"), req.f_number)
            viable.append({
                "path": str(path),
                "pre_merit": merit,
                "average_spot_radius": feasibility["average_spot_radius"],
                "max_spot_radius": feasibility["max_spot_radius"],
                "efl": metrics.get("efl"),
                "f_number": metrics.get("f_number"),
                "efl_relative_error": efl_error,
                "f_number_relative_error": f_number_error,
                "constraint_relative_error": efl_error + f_number_error,
                "constraint_sort_error": _constraint_sort_error(efl_error + f_number_error),
                "usage_penalty": usage_audit["penalty"],
                "usage_audit": usage_audit,
                "screening_state": "target_normalized",
                "screening_note": (
                    "弥散斑、评价值、EFL 和 F/# 在应用请求的"
                    "波长、EFL 缩放、光圈/F#、视场和 QuickFocus 后测量。"
                ),
                "fields_active": _read_active_fields(conn),
                "wavelengths_active": _read_active_wavelengths(conn),
            })
        except Exception as exc:
            rejected.append({"path": str(path), "reason": str(exc)})

    result.design["starting_point_screening"] = {
        "viable": viable,
        "rejected": rejected,
    }
    if not viable:
        raise RuntimeError(
            "没有可用的 Zemax 起点通过光线追迹和原生"
            f"优化向导评价函数验证。淘汰原因：{rejected[:8]}"
        )

    chosen = min(
        viable,
        key=_starting_point_rank_key,
    )
    result.design["starting_point_path"] = chosen["path"]
    candidate_meta = _candidate_metadata_for_path(result, chosen["path"])
    if candidate_meta:
        result.design["starting_point_source"] = candidate_meta.get("source")
        result.design["starting_point_name"] = candidate_meta.get("name")
    result.design["starting_point_probe"] = chosen
    result.reasoning_trace.append(
        "经 ZOS-API 筛选后选定可用 Zemax 起点："
        f"{chosen['path']}（平均弥散斑 {chosen['average_spot_radius']:.6g}，"
        f"最大弥散斑 {chosen['max_spot_radius']:.6g}，"
        f"向导评价值 {chosen['pre_merit']:.6g}，"
        f"使用惩罚 {chosen['usage_penalty']:.6g}，"
        f"EFL {chosen.get('efl')}，F/# {chosen.get('f_number')}；"
        f"淘汰 {len(rejected)} 个）"
    )
    return chosen


def _relative_error(actual: Any, target: Any) -> float:
    try:
        actual_number = float(actual)
        target_number = float(target)
    except (TypeError, ValueError):
        return 0.0
    if target_number == 0.0:
        return 0.0
    if not math.isfinite(actual_number) or not math.isfinite(target_number):
        return float("inf")
    return abs(actual_number - target_number) / abs(target_number)


def _constraint_sort_error(relative_error: float) -> float:
    """Treat target errors that real optimization can correct as equivalent."""
    if not math.isfinite(relative_error):
        return float("inf")
    if relative_error <= 0.30:
        return 0.0
    return relative_error


def _starting_point_rank_key(item: dict[str, Any]) -> tuple[float, float, float, float, float, str]:
    return (
        float(item["constraint_sort_error"]),
        float(item["usage_penalty"]),
        float(item["max_spot_radius"]),
        float(item["average_spot_radius"]),
        float(item["pre_merit"]),
        str(item["path"]),
    )


def _starting_point_usage_penalty(path: Any) -> float:
    return _filename_usage_penalty(path)[0]


def _starting_point_usage_audit(path: Any, conn: Any) -> dict[str, Any]:
    """Score whether a real file looks like a clean design seed or a demo/test variant."""
    penalty, reasons = _filename_usage_penalty(path)
    title_penalty, title_reasons, title = _system_title_usage_penalty(conn)
    mfe_penalty, mfe_audit = _mfe_usage_penalty(conn)
    variable_count = _count_existing_solve_variables(conn)
    variable_penalty = 0.0
    if variable_count >= 20:
        variable_penalty = 25.0
        reasons.append(f"unusually many pre-existing variables: {variable_count}")

    total = penalty + title_penalty + mfe_penalty + variable_penalty
    return {
        "penalty": total,
        "reasons": reasons + title_reasons + mfe_audit["reasons"],
        "file_name": str(path),
        "title": title,
        "existing_variable_count": variable_count,
        "mfe": mfe_audit,
    }


def _filename_usage_penalty(path: Any) -> tuple[float, list[str]]:
    stem = re.sub(r"[^a-z0-9]+", " ", Path(str(path)).stem.lower())
    reasons: list[str] = []
    penalty = 0.0
    patterns = {
        "tol": 100.0,
        "tolerance": 100.0,
        "tolerancing": 100.0,
        "demo": 40.0,
        "test": 40.0,
        "sample": 25.0,
    }
    tokens = set(stem.split())
    for token, value in patterns.items():
        if token in tokens:
            penalty += value
            reasons.append(f"file name contains {token!r}")
    if re.search(r"\bsc\s+tol\b|\btol\s+", stem):
        penalty += 100.0
        reasons.append("file name looks like a tolerance example")
    return penalty, reasons


def _system_title_usage_penalty(conn: Any) -> tuple[float, list[str], str]:
    title = ""
    try:
        sys = conn.primary_system if hasattr(conn, "primary_system") else conn
        data = sys.SystemData
        candidates = [
            getattr(data, "Title", ""),
            getattr(data, "Comment", ""),
            getattr(data, "Notes", ""),
        ]
        title = " ".join(str(item) for item in candidates if item)
    except Exception:
        return 0.0, [], ""
    lowered = title.lower()
    reasons: list[str] = []
    penalty = 0.0
    for token, value in {
        "tolerance": 75.0,
        "tolerancing": 75.0,
        "demo": 30.0,
        "test": 30.0,
        "sample": 15.0,
    }.items():
        if token in lowered:
            penalty += value
            reasons.append(f"system title/comment contains {token!r}")
    return penalty, reasons, title


def _mfe_usage_penalty(conn: Any) -> tuple[float, dict[str, Any]]:
    try:
        sys = conn.primary_system if hasattr(conn, "primary_system") else conn
        from opticcopilot.zemax.merit import dump_mfe_operands

        rows = dump_mfe_operands(sys.MFE)
    except Exception as exc:
        return 0.0, {
            "operand_count": 0,
            "tolerance_like_operand_count": 0,
            "boundary_operand_count": 0,
            "compensator_like_operand_count": 0,
            "reasons": [f"MFE audit unavailable: {exc}"],
        }

    tolerance_like = 0
    boundary_like = 0
    compensator_like = 0
    for row in rows:
        operand_type = str(row.get("type", "")).upper()
        if any(token in operand_type for token in ("TOL", "TTHI", "TRAD", "TSDI")):
            tolerance_like += 1
        if operand_type in {"MNCG", "MXCG", "MNCA", "MXCA", "MNEA", "MXEA", "MNEG", "MXEG"}:
            boundary_like += 1
        if any(token in operand_type for token in ("COMP", "CPAR", "CMCO")):
            compensator_like += 1

    reasons: list[str] = []
    penalty = 0.0
    if tolerance_like:
        penalty += min(100.0, 10.0 * tolerance_like)
        reasons.append(f"MFE contains tolerance-like operands: {tolerance_like}")
    if compensator_like:
        penalty += min(60.0, 10.0 * compensator_like)
        reasons.append(f"MFE contains compensator-like operands: {compensator_like}")
    if boundary_like > 20:
        penalty += 20.0
        reasons.append(f"MFE contains many boundary operands: {boundary_like}")

    return penalty, {
        "operand_count": len(rows),
        "tolerance_like_operand_count": tolerance_like,
        "boundary_operand_count": boundary_like,
        "compensator_like_operand_count": compensator_like,
        "reasons": reasons,
    }


def _count_existing_solve_variables(conn: Any) -> int:
    try:
        sys = conn.primary_system if hasattr(conn, "primary_system") else conn
        lde = sys.LDE
        count = 0
        cell_names = ("RadiusCell", "ThicknessCell", "ConicCell", "SemiDiameterCell")
        for surface_index in range(1, int(lde.NumberOfSurfaces) - 1):
            surface = lde.GetSurfaceAt(surface_index)
            for cell_name in cell_names:
                cell = getattr(surface, cell_name, None)
                if cell is None:
                    continue
                if bool(getattr(cell, "IsVariable", False) or getattr(cell, "IsSolveVariable", False)):
                    count += 1
        return count
    except Exception:
        return 0


def _candidate_metadata_for_path(
    result: ChiefDesignResult,
    path: str,
) -> dict[str, Any] | None:
    needle = str(path).lower()
    for candidate in result.design.get("starting_point_candidates", []):
        if not isinstance(candidate, dict):
            continue
        if str(candidate.get("path", "")).lower() == needle:
            return candidate
    return None


def _acceptance_passed(metrics: dict[str, Any]) -> bool:
    """Return True only when real analysis metrics explicitly pass acceptance."""
    if not isinstance(metrics, dict) or not metrics:
        return False
    acceptance = metrics.get("acceptance")
    if not isinstance(acceptance, dict):
        return False
    return bool(acceptance.get("passed"))


def _prepare_starting_point_system(
    conn: Any,
    req: DesignRequirements,
    *,
    set_material_catalog: Any,
    set_wavelengths: Any,
    set_wavelength_preset: Any,
    set_aperture_for_requirements: Any,
    set_fields: Any,
    lens_form: str | None,
    result: ChiefDesignResult | None,
) -> None:
    set_material_catalog(conn, "SCHOTT")
    if req.wavelengths:
        set_wavelengths(conn, req.wavelengths)
        if result is not None:
            result.design["merit_wavelengths_requested"] = list(req.wavelengths)
            result.design["merit_wavelengths_active"] = _read_active_wavelengths(conn)
            result.reasoning_trace.append(
                f"已设置指定设计波长：{req.wavelengths}"
            )
    else:
        set_wavelength_preset(conn, "d_0p587")

    scale_report = _scale_system_to_target_efl(conn, req.efl)
    if result is not None and scale_report.get("scaled"):
        result.reasoning_trace.append(
            "已缩放起点处方至目标 EFL："
            f"{scale_report['initial_efl']:.6g} -> {scale_report['target_efl']:.6g} mm "
            f"（缩放系数 {scale_report['scale']:.6g}，缩放面数 {scale_report['surfaces_scaled']}）"
        )

    aperture_spec = set_aperture_for_requirements(
        conn,
        req,
        lens_form=lens_form or req.lens_type,
    )
    if result is not None:
        result.reasoning_trace.append(
            "通过共轭感知 ZOS-API 设置光阑："
            f"{aperture_spec['type']} = {aperture_spec['value']:.6g} "
            f"（{aperture_spec['reason']}）"
        )

    if req.object_height is not None:
        field_type = "Object Height"
        field_values = [0.0, 0.7 * float(req.object_height), float(req.object_height)]
    else:
        field_type = "Angle"
        field_values = req.field_points or [0.0, 0.7 * (req.fov or 30) / 2, (req.fov or 30) / 2]
    set_fields(conn, field_type, [(0.0, float(y), 1.0) for y in field_values])
    if result is not None:
        result.design["merit_field_type_requested"] = field_type
        result.design["merit_field_points_requested"] = list(field_values)
        result.design["merit_field_points_active"] = _read_active_fields(conn)
        result.reasoning_trace.append(f"已设置视场：{field_type} {field_values}")

    # Apply central obscuration for reflective systems if detected
    if lens_form and _normalize_lens_form(lens_form) in {
        "cassegrain", "newtonian", "ritchey_chretien", "catadioptric", "reflective",
    }:
        _apply_reflective_obscuration(conn, lens_form=lens_form, result=result)

    quick_focus = conn.primary_system.Tools.OpenQuickFocus()
    quick_focus.UseCentroid = True
    quick_focus.RunAndWaitForCompletion()
    quick_focus.Close()
    if result is not None:
        result.reasoning_trace.append("已应用 QuickFocus 定位像面")


def _read_active_wavelengths(conn: Any) -> list[dict[str, float]]:
    sys = conn.primary_system if hasattr(conn, "primary_system") else conn
    wl_data = sys.SystemData.Wavelengths
    values: list[dict[str, float]] = []
    for index in range(1, int(wl_data.NumberOfWavelengths) + 1):
        wl = wl_data.GetWavelength(index)
        values.append({
            "index": index,
            "wavelength": float(wl.Wavelength),
            "weight": float(wl.Weight),
        })
    return values


def _read_active_fields(conn: Any) -> list[dict[str, float]]:
    sys = conn.primary_system if hasattr(conn, "primary_system") else conn
    field_data = sys.SystemData.Fields
    values: list[dict[str, float]] = []
    for index in range(1, int(field_data.NumberOfFields) + 1):
        field = field_data.GetField(index)
        values.append({
            "index": index,
            "x": float(field.X),
            "y": float(field.Y),
            "weight": float(field.Weight),
        })
    return values


def _scale_system_to_target_efl(conn: Any, target_efl: float | None) -> dict[str, Any]:
    """Scale a real sequential prescription so its starting EFL matches target."""
    if target_efl is None:
        return {"scaled": False, "reason": "no target EFL"}
    try:
        target = float(target_efl)
    except (TypeError, ValueError):
        return {"scaled": False, "reason": "target EFL is not numeric"}
    if not math.isfinite(target) or target <= 0:
        return {"scaled": False, "reason": "target EFL is not positive finite"}

    from opticcopilot.zemax.parsers import parse_efl

    current = parse_efl(conn)
    if current is None:
        return {"scaled": False, "reason": "current EFL unavailable"}
    current = float(current)
    if not math.isfinite(current) or abs(current) <= 1e-9:
        return {"scaled": False, "reason": f"current EFL invalid: {current!r}"}

    scale = target / current
    if abs(scale - 1.0) < 1e-3:
        return {
            "scaled": False,
            "reason": "already close to target EFL",
            "initial_efl": current,
            "target_efl": target,
            "scale": scale,
        }
    if scale <= 0 or not math.isfinite(scale) or scale < 0.05 or scale > 20.0:
        return {
            "scaled": False,
            "reason": f"unsafe EFL scale factor: {scale!r}",
            "initial_efl": current,
            "target_efl": target,
        }

    sys = conn.primary_system if hasattr(conn, "primary_system") else conn
    lde = sys.LDE
    surface_count = int(lde.NumberOfSurfaces)
    scaled_surfaces = 0
    for index in range(1, surface_count - 1):
        surf = lde.GetSurfaceAt(index)
        changed = False
        for attr in ("Radius", "Thickness", "SemiDiameter"):
            try:
                value = float(getattr(surf, attr))
            except Exception:
                continue
            if not math.isfinite(value) or abs(value) <= 1e-12 or abs(value) > 1e12:
                continue
            try:
                setattr(surf, attr, value * scale)
                changed = True
            except Exception:
                continue
        if changed:
            scaled_surfaces += 1

    return {
        "scaled": scaled_surfaces > 0,
        "initial_efl": current,
        "target_efl": target,
        "scale": scale,
        "surfaces_scaled": scaled_surfaces,
    }


def _validate_pre_merit_feasibility(system: Any) -> dict[str, Any]:
    """Fail before native merit wizard if real ray analysis is empty or invalid."""
    from opticcopilot.zemax.analysis import run_spot_diagram

    spot = run_spot_diagram(system)
    rms_radius = getattr(spot, "rms_radius", {}) or {}
    geo_radius = getattr(spot, "geo_radius", {}) or {}
    if not rms_radius and not geo_radius:
        raise RuntimeError("光线可行性检查失败：弥散斑图未返回半径数据")

    bad: list[dict[str, Any]] = []
    values: list[float] = []
    for source, radii in (("rms_radius", rms_radius), ("geo_radius", geo_radius)):
        for field, value in dict(radii).items():
            try:
                number = float(value)
            except (TypeError, ValueError):
                bad.append({"source": source, "field": field, "value": value, "reason": "not numeric"})
                continue
            if not math.isfinite(number) or number < 0 or number >= 1e6:
                bad.append({"source": source, "field": field, "value": number, "reason": "non-finite or huge"})
            else:
                values.append(number)

    if bad or not values:
        raise RuntimeError(f"光线可行性检查失败，弥散斑半径无效：{bad}")

    return {
        "fields_checked": len(values),
        "average_spot_radius": sum(values) / len(values),
        "max_spot_radius": max(values),
        "min_spot_radius": min(values),
    }


def _missing_required_design_inputs(req: DesignRequirements) -> list[str]:
    missing: list[str] = []
    if req.efl is None:
        missing.append("efl")
    if req.f_number is None:
        missing.append("f_number")
    if req.fov is None and not req.field_points:
        missing.append("field")
    if not req.wavelengths and not req.wavelength_range:
        missing.append("wavelengths")
    return missing


def _fill_default_missing_inputs(req: DesignRequirements, missing: list[str]) -> None:
    """Fill reasonable defaults for missing inputs in auto mode."""
    if "efl" in missing and req.efl is None:
        req.efl = 50.0
        req.assumptions.append("自动模式默认焦距 50mm。")
    if "f_number" in missing and req.f_number is None:
        req.f_number = 4.0
        req.assumptions.append("自动模式默认 F/4。")
    if "field" in missing and req.fov is None and not req.field_points:
        req.fov = 30.0
        req.assumptions.append("自动模式默认视场角 30°。")
    if "wavelengths" in missing and not req.wavelengths and not req.wavelength_range:
        req.wavelengths = [0.4861327, 0.5875618, 0.6562725]
        req.wavelength_range = "visible"
        req.assumptions.append("自动模式默认可见光 F/d/C 波长。")


def _unsupported_requested_capability(req: DesignRequirements) -> dict[str, Any] | None:
    requested = set(req.requested_capabilities or [])
    if "zoom" in requested and not _capability_enabled("zoom"):
        return _unsupported_capability_payload(
            "zoom",
            "变焦镜头设计尚未启用。多重配置变焦优化必须先实现并验证，"
            "OpticCopilot 才能设计变焦镜头而不产生虚假成功。",
        )
    if "reflective" in requested and not _capability_enabled("reflective"):
        return _unsupported_capability_payload(
            "reflective",
            "反射/折反射设计尚未启用。镜面、遮拦感知分析和反射起点验证"
            "必须先实现并验证，OpticCopilot 才能设计此类镜头。",
        )
    return None


def _capability_enabled(capability: str) -> bool:
    env_name = f"OPTICCOPILOT_CAPABILITY_{capability.upper()}"
    value = os.environ.get(env_name)
    if value is None:
        return capability == "reflective"
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _unsupported_capability_payload(capability: str, message: str) -> dict[str, Any]:
    return {
        "capability": capability,
        "message": message,
        "options": [
            {
                "label": "改为选择已验证的折射定焦设计",
                "value": {"action": "revise_requirements", "capability": capability},
                "rationale": (
                    "当前已验证的生产路径是使用 ZOS-API 优化和分析的"
                    "定焦折射设计。"
                ),
            },
            {
                "label": "稍后提供已验证的起点文件",
                "value": {"action": "provide_starting_point", "capability": capability},
                "rationale": (
                    "此功能应保持终止状态，直到其专属的 "
                    "ZOS-API 工作流和测试完成。"
                ),
            },
        ],
    }


def _parse_confirmed_decisions(text: str) -> dict[str, str]:
    confirmed: dict[str, str] = {}
    patterns = {
        "lens_form": r"confirmed_lens_form\s*=\s*\"?([A-Za-z0-9_\- ]+)\"?",
        "glass_policy": r"confirmed_glass_policy\s*=\s*\"?([A-Za-z0-9_\- ]+)\"?",
        "optimization_next_step": r"confirmed_optimization_next_step\s*=\s*\"?([A-Za-z0-9_\- ]+)\"?",
        "optimization_strategy": r"confirmed_optimization_strategy\s*=\s*\"?([A-Za-z0-9_\- ]+)\"?",
        "allow_aspheres": r"confirmed_allow_aspheres\s*=\s*\"?([A-Za-z0-9_\-]+)\"?",
        "max_asphere_surfaces": r"confirmed_max_asphere_surfaces\s*=\s*\"?(\d+)\"?",
        "requirements": r"confirmed_requirements\s*=\s*\"?([A-Za-z0-9_\-]+)\"?",
        "source": r"confirmed_decision_source\s*=\s*\"?([A-Za-z0-9_\-]+)\"?",
    }
    for key, pattern in patterns.items():
        match = re.search(pattern, text or "", flags=re.IGNORECASE)
        if match:
            confirmed[key] = match.group(1).strip().strip('"')
    return confirmed


def _confirmed_bool(value: str | None) -> bool:
    return str(value or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "y",
        "confirmed",
        "ok",
    }


def _confirmed_int(value: str | None) -> int | None:
    try:
        parsed = int(str(value or "").strip())
    except ValueError:
        return None
    return parsed if parsed >= 0 else None


def _confirmed_source(confirmed_decisions: dict[str, str]) -> str:
    source = str(confirmed_decisions.get("source") or "user").strip().lower()
    if source in {"user", "recommended_timeout", "auto"}:
        return source
    return "user"


def _confirmed_rationale(confirmed_decisions: dict[str, str], default: str) -> str:
    if _confirmed_source(confirmed_decisions) == "recommended_timeout":
        return "界面决策超时；OpticCopilot 已采用推荐选项。"
    if _confirmed_source(confirmed_decisions) == "auto":
        return "自动模式已采用推荐选项。"
    return default


def _pause_for_decision(
    result: ChiefDesignResult,
    decision: DecisionPoint,
    *,
    state: str,
) -> None:
    payload = decision.to_clarification_payload()
    result.clarification_required = True
    result.clarification_question = payload["clarification_question"]
    result.clarification_options = payload["clarification_options"]
    result.decision_points = [payload["decision_point"]]
    result.design["decision_point"] = payload["decision_point"]
    result.reasoning_trace.append(
        f"设计暂停：{decision.stage} 决策需要用户确认。"
    )
    result.loop_summary = {
        "state": state,
        "decision_stage": decision.stage,
        "terminal": False,
    }


def _decision_history_entry(
    *,
    decision_id: str,
    stage: str,
    question: str,
    chosen_value: Any,
    source: str,
    rationale: str,
) -> dict[str, Any]:
    return {
        "decision_id": decision_id,
        "stage": stage,
        "question": question,
        "chosen_value": chosen_value,
        "source": source,
        "rationale": rationale,
    }


def _build_lens_form_decision(
    req: DesignRequirements,
    form_result: dict[str, Any],
    *,
    timeout_seconds: int,
) -> DecisionPoint:
    recommended = _normalize_lens_form(str(form_result.get("form", ""))) or "cooke_triplet"
    options: list[DecisionOption] = [
        DecisionOption(
            label=f"推荐：{recommended}",
            value={"decision_id": "lens_form", "lens_form": recommended},
            rationale=str(form_result.get("rationale") or "当前镜头结构推理的最佳匹配。"),
            recommended=True,
        )
    ]
    for form, rationale in _lens_form_alternatives(req, recommended):
        options.append(
            DecisionOption(
                label=form,
                value={"decision_id": "lens_form", "lens_form": form},
                rationale=rationale,
            )
        )
    return DecisionPoint(
        id="lens_form",
        stage="lens_form",
        question="请在搜索起点前选择镜头结构。",
        options=options,
        allow_custom=True,
        custom_hint="输入 confirmed_lens_form=\"cooke_triplet\" 或其他支持的镜头结构。",
        timeout_seconds=timeout_seconds,
    )


def _lens_form_alternatives(
    req: DesignRequirements,
    recommended: str,
) -> list[tuple[str, str]]:
    candidates: list[tuple[str, str]] = []
    if req.fov and req.fov > 60:
        candidates.extend([
            ("wide_angle", "大视场设计通常需要广角起始结构。"),
            ("inverted_telephoto", "反远距结构可支持大视场并保留后焦距。"),
        ])
    elif req.efl and req.efl > 100:
        candidates.extend([
            ("telephoto", "长焦距设计通常适合远摄结构。"),
            ("cemented_doublet", "双胶合可作为较简单的长焦望远物镜种子。"),
        ])
    else:
        candidates.extend([
            ("cooke_triplet", "通用定焦折射基线。"),
            ("double_gauss", "适用于高校正摄影起始结构。"),
        ])
    unique: list[tuple[str, str]] = []
    seen = {recommended}
    for form, rationale in candidates:
        normalized = _normalize_lens_form(form)
        if normalized in seen:
            continue
        seen.add(normalized)
        unique.append((normalized, rationale))
    return unique[:2]


def _build_glass_decision(
    glass_result: list[dict[str, Any]],
    *,
    timeout_seconds: int,
) -> DecisionPoint:
    return DecisionPoint(
        id="glass",
        stage="glass",
        question="请选择此设计的玻璃策略。",
        options=[
            DecisionOption(
                label="使用起点处方中的玻璃",
                value={"decision_id": "glass", "glass_policy": "starting_point_prescription"},
                rationale=(
                    "起点 .zmx 文件中包含经 Zemax 验证的玻璃库玻璃；"
                    "除非后续实际玻璃优化更改，否则保留原有玻璃。"
                ),
                recommended=True,
            ),
            DecisionOption(
                label="可见光玻璃库搜索",
                value={"decision_id": "glass", "glass_policy": "visible_catalog_search"},
                rationale="在加载起点后搜索可见光玻璃库。",
            ),
            DecisionOption(
                label="保留架构师建议",
                value={"decision_id": "glass", "glass_policy": "architect_suggestion", "glasses": glass_result},
                rationale="如果用户信任当前 LensArchitect 玻璃推荐，则使用该建议。",
            ),
        ],
        allow_custom=True,
        custom_hint="输入 confirmed_glass_policy=\"starting_point_prescription\" 或玻璃库名称。",
        timeout_seconds=timeout_seconds,
    )


def _build_optimization_strategy_decision(
    merit_config: dict[str, Any],
    *,
    timeout_seconds: int,
) -> DecisionPoint:
    strategy = merit_config.get("strategy", {}) if isinstance(merit_config, dict) else {}
    strategy_name = str(strategy.get("name") or strategy.get("type") or "sequential")
    strategy_options = [
        DecisionOption(
            label=f"推荐：{strategy_name}",
            value={
                "decision_id": "optimization_strategy",
                "optimization_strategy": strategy_name,
                "strategy": strategy,
            },
            rationale=str(strategy.get("rationale") or "由当前生产默认策略选定。"),
            recommended=True,
        ),
        DecisionOption(
            label="平衡最优",
            value={
                "decision_id": "optimization_strategy",
                "optimization_strategy": "balanced_locked",
            },
            rationale="固定当前镜片数量和结构，在 MTF、弥散斑、畸变和制造性之间平衡。",
        ),
        DecisionOption(
            label="优先 MTF/分辨率",
            value={
                "decision_id": "optimization_strategy",
                "optimization_strategy": "mtf_locked",
            },
            rationale="固定结构，优先提高可见光各视场 MTF；不让 AI 写入猜测处方。",
        ),
        DecisionOption(
            label="优先弥散斑",
            value={
                "decision_id": "optimization_strategy",
                "optimization_strategy": "spot_locked",
            },
            rationale="固定结构，优先降低 RMS spot 和边缘视场像差。",
        ),
        DecisionOption(
            label="优先畸变/视场",
            value={
                "decision_id": "optimization_strategy",
                "optimization_strategy": "distortion_locked",
            },
            rationale="固定结构，优先控制畸变、像面和视场一致性。",
        ),
        DecisionOption(
            label="优先消色差",
            value={
                "decision_id": "optimization_strategy",
                "optimization_strategy": "chromatic_locked",
            },
            rationale="固定结构，优先控制 F/d/C 或用户指定波长之间的色差。",
        ),
        DecisionOption(
            label="实验：全局/锤形搜索",
            value={"decision_id": "optimization_strategy", "optimization_strategy": "global"},
            rationale="实验策略：可能加载全局候选状态，只有明确选择才启用。",
        ),
    ]
    _extend_optimization_strategy_options(strategy_options)
    return DecisionPoint(
        id="optimization_strategy",
        stage="optimization_strategy",
        question=(
            "请选择本轮 Zemax 优化侧重点。所有生产默认选项都会保持起点镜片数量/"
            "表面结构，只让 Zemax 优化受保护变量；AI 不会直接猜曲率、厚度或玻璃写入。"
        ),
        options=strategy_options,
        allow_custom=True,
        custom_hint=(
            "输入 confirmed_optimization_strategy=\"balanced_locked\"、"
            "\"mtf_locked\"、\"spot_locked\"、\"distortion_locked\"、\"chromatic_locked\"、"
            "\"edge_locked\"、\"center_locked\"、\"dominant_aberration_locked\"，或指定 "
            "\"spherical_locked\"、\"coma_locked\"、\"astigmatism_locked\"、"
            "\"field_curvature_locked\"、\"wavefront_locked\"。"
        ),
        timeout_seconds=timeout_seconds,
    )


def _build_post_iteration_optimization_decision(
    metrics: dict[str, Any],
    history: list[dict[str, Any]],
    *,
    snapshot_path: str,
    timeout_seconds: int,
) -> DecisionPoint:
    dominant = _dominant_aberration_name(metrics, history)
    summary = _optimization_metrics_summary(metrics, dominant)
    base_value = {
        "decision_id": "optimization_next_step",
        "next_step": "continue",
        "path": snapshot_path,
        "resume_from_checkpoint": True,
        "metrics_summary": summary,
    }
    options = [
        DecisionOption(
            label="平衡最优继续",
            value={**base_value, "optimization_strategy": "balanced_locked"},
            rationale="继续固定当前镜片数量和表面结构，在 MTF、弥散斑、畸变、色差和制造性之间做综合平衡。",
            recommended=True,
        ),
        DecisionOption(
            label="侧重 MTF",
            value={**base_value, "optimization_strategy": "mtf_locked"},
            rationale="下一轮提高真实 Zemax 评价函数中 MTF 相关权重，优先改善分辨率。",
        ),
        DecisionOption(
            label="侧重弥散斑",
            value={**base_value, "optimization_strategy": "spot_locked"},
            rationale="下一轮提高 RMS spot 和边缘视场像质相关权重，优先压低弥散斑。",
        ),
        DecisionOption(
            label="侧重低畸变",
            value={**base_value, "optimization_strategy": "distortion_locked"},
            rationale="下一轮提高畸变、场曲和视场一致性权重，适合物高/成像比例更敏感的设计。",
        ),
        DecisionOption(
            label="侧重消色差",
            value={**base_value, "optimization_strategy": "chromatic_locked"},
            rationale="下一轮提高 F/d/C 或用户指定波长之间的轴向/垂轴色差权重。",
        ),
        DecisionOption(
            label="侧重边缘视场",
            value={**base_value, "optimization_strategy": "edge_locked"},
            rationale="下一轮优先改善边缘视场 MTF 和弥散斑，适合全视场均匀性不足时使用。",
        ),
        DecisionOption(
            label="侧重中心视场",
            value={**base_value, "optimization_strategy": "center_locked"},
            rationale="下一轮优先改善轴上和近轴像质，适合中心分辨率优先的系统。",
        ),
        DecisionOption(
            label="侧重当前主导像差",
            value={**base_value, "optimization_strategy": "dominant_aberration_locked"},
            rationale=(
                f"根据真实分析当前主导像差为 {dominant}，下一轮让 Zemax 提高对应 operand 权重。"
                if dominant != "证据不足"
                else "当前真实像差证据不足；下一轮仍由 Zemax 分析后选择主导像差权重，不编造像差结论。"
            ),
        ),
        DecisionOption(
            label="保持当前并生成报告",
            value={**base_value, "next_step": "finish", "optimization_strategy": "balanced_locked"},
            rationale="停止继续优化，从当前真实 .zmx 快照重新读取分析结果并生成报告；不伪装为已达标。",
        ),
    ]
    return DecisionPoint(
        id="optimization_next_step",
        stage="optimization_next_step",
        question=(
            "本轮真实 Zemax 优化已完成。\n"
            f"{summary}\n"
            "请选择下一轮工作重点；系统会从已保存的真实 .zmx 快照继续，AI 只调整 Zemax merit 权重和策略，不直接写入猜测处方。"
        ),
        options=options,
        allow_custom=True,
        custom_hint=(
            "可输入 balanced_locked、mtf_locked、spot_locked、distortion_locked、"
            "chromatic_locked、edge_locked、center_locked、dominant_aberration_locked，"
            "或 spherical_locked、coma_locked、astigmatism_locked、field_curvature_locked、wavefront_locked。"
        ),
        timeout_seconds=timeout_seconds,
    )


def _optimization_metrics_summary(metrics: dict[str, Any], dominant: str) -> str:
    parts = []
    efl = _finite_metric(metrics.get("effective_focal_length") or metrics.get("efl"))
    avg_mtf = _finite_metric(metrics.get("average_mtf"))
    worst_mtf = _finite_metric(metrics.get("worst_field_mtf"))
    avg_spot = _finite_metric(metrics.get("average_rms_spot"))
    worst_spot = _finite_metric(metrics.get("worst_field_rms_spot"))
    distortion = _finite_metric(metrics.get("distortion"))
    merit = _finite_metric(metrics.get("zemax_merit_value"))
    if efl is not None:
        parts.append(f"EFL {efl:.4g} mm")
    if avg_mtf is not None:
        parts.append(f"平均 MTF {avg_mtf:.4g}")
    if worst_mtf is not None:
        parts.append(f"最差视场 MTF {worst_mtf:.4g}")
    if avg_spot is not None:
        parts.append(f"平均 RMS spot {avg_spot:.4g}")
    if worst_spot is not None:
        parts.append(f"最差视场 RMS spot {worst_spot:.4g}")
    if distortion is not None:
        parts.append(f"畸变 {distortion:.4g}")
    if merit is not None:
        parts.append(f"Zemax merit {merit:.4g}")
    parts.append(f"主导像差：{dominant}")
    return "当前真实指标：" + "；".join(parts)


def _dominant_aberration_name(
    metrics: dict[str, Any],
    history: list[dict[str, Any]],
) -> str:
    diagnosis = metrics.get("aberration_diagnosis")
    if isinstance(diagnosis, dict):
        dominant = diagnosis.get("dominant")
        if isinstance(dominant, list) and dominant:
            first = dominant[0]
            if isinstance(first, dict):
                return str(first.get("label") or first.get("type") or "证据不足")
    if history:
        last = history[-1]
        if isinstance(last, dict):
            balance = last.get("aberration_balance")
            if isinstance(balance, dict) and balance.get("dominant_type"):
                return str(balance["dominant_type"])
            issue = last.get("dominant_issue")
            if isinstance(issue, dict):
                return str(issue.get("aberration") or issue.get("type") or "证据不足")
    return "证据不足"


def _finite_metric(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _extend_optimization_strategy_options(options: list[DecisionOption]) -> None:
    existing = {
        str(option.value.get("optimization_strategy"))
        for option in options
        if isinstance(option.value, dict)
    }
    additions = [
        (
            "侧重边缘视场",
            "edge_locked",
            "固定结构，优先压低边缘视场弥散斑并提高边缘视场 MTF。",
        ),
        (
            "侧重中心视场",
            "center_locked",
            "固定结构，优先中心视场 RMS spot、波前和轴上像差。",
        ),
        (
            "侧重主导像差",
            "dominant_aberration_locked",
            "固定结构，由每轮真实 Zemax 像差诊断选择主导像差并提高对应 operand 权重。",
        ),
    ]
    for label, strategy, rationale in additions:
        if strategy in existing:
            continue
        options.append(
            DecisionOption(
                label=label,
                value={
                    "decision_id": "optimization_strategy",
                    "optimization_strategy": strategy,
                },
                rationale=rationale,
            )
        )


def _build_asphere_policy_decision(
    req: DesignRequirements,
    *,
    timeout_seconds: int,
) -> DecisionPoint:
    options = [
        DecisionOption(
            label="保持球面固定结构",
            value={
                "decision_id": "asphere",
                "allow_aspheres": False,
                "max_asphere_surfaces": 0,
            },
            rationale=(
                "生产默认策略：保持当前起点的镜片数量和球面结构，只让 Zemax 优化受保护变量。"
            ),
            recommended=True,
        ),
        DecisionOption(
            label="允许 1 个非球面",
            value={
                "decision_id": "asphere",
                "allow_aspheres": True,
                "max_asphere_surfaces": 1,
            },
            rationale=(
                "仅在明确授权后，调用真实 ZOS-API 非球面优化并以真实 merit/分析回读决定是否保留。"
            ),
        ),
        DecisionOption(
            label="允许最多 2 个非球面",
            value={
                "decision_id": "asphere",
                "allow_aspheres": True,
                "max_asphere_surfaces": 2,
            },
            rationale="用于球面固定结构难以满足指标时的受控增强，不允许 AI 直接写入猜测处方。",
        ),
    ]
    return DecisionPoint(
        id="asphere",
        stage="asphere",
        question="是否允许本轮设计在 Zemax 中尝试非球面优化？",
        options=options,
        allow_custom=True,
        custom_hint=(
            "输入 confirmed_allow_aspheres=\"false\"，或 "
            "confirmed_allow_aspheres=\"true\", confirmed_max_asphere_surfaces=\"1\"。"
        ),
        timeout_seconds=timeout_seconds,
    )


def _starting_point_option(candidate: Any, *, recommended: bool) -> dict[str, Any]:
    payload = candidate.to_dict()
    metadata = payload.get("metadata", {}) if isinstance(payload.get("metadata"), dict) else {}
    label_bits = [
        payload.get("name") or Path(str(payload.get("path", ""))).stem,
        payload.get("lens_form"),
        payload.get("source"),
    ]
    specs = []
    for key, label in (
        ("focal_length", "EFL"),
        ("f_number", "F/#"),
        ("fov", "FOV"),
    ):
        if metadata.get(key) is not None:
            specs.append(f"{label}={metadata[key]}")
    if specs:
        label_bits.append(", ".join(specs))
    payload["recommended"] = recommended
    return {
        "label": " | ".join(str(part) for part in label_bits if part),
        "value": payload,
        "rationale": payload.get("rationale", ""),
        "recommended": recommended,
    }


def _build_clarification_request(
    req: DesignRequirements,
    missing: list[str],
) -> dict[str, Any]:
    try:
        llm = get_llm_client()
        response = llm.complete(messages=[
            {
                "role": "system",
                "content": (
                    "You are an optical design assistant. A design request is "
                    "missing required Zemax inputs. Return JSON only with keys "
                    "question and options. options must be a list of objects "
                    "with label, value, and rationale. Do not invent that the "
                    "user confirmed any value."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Original request: {req.raw_text}\n"
                    f"Parsed requirements: {req.model_dump()}\n"
                    f"Missing fields: {missing}\n"
                    "Suggest two or three reasonable engineering choices and "
                    "allow a custom user reply."
                ),
            },
        ])
        content = response.get("content", "") if isinstance(response, dict) else ""
        parsed = _parse_json_object(content)
        if parsed.get("question") and isinstance(parsed.get("options"), list):
            return parsed
    except Exception:
        pass

    options: list[dict[str, Any]] = []
    if "efl" in missing:
        options.extend([
            {
                "label": "100 mm EFL",
                "value": {"efl": 100.0},
                "rationale": "小型消色差望远物镜的常用起始焦距。",
            },
            {
                "label": "150 mm EFL",
                "value": {"efl": 150.0},
                "rationale": "较长焦距提供更慢的角比例尺，有助于像差校正。",
            },
        ])
    if "f_number" in missing:
        options.append({
            "label": "F/4",
            "value": {"f_number": 4.0},
            "rationale": "首次 Zemax 设计的适中起始光圈。",
        })
    if "field" in missing:
        options.append({
            "label": "0、0.7、1.0 度视场",
            "value": {"field_points": [0.0, 0.7, 1.0]},
            "rationale": "基本的轴上、中间视场和边缘视场采样。",
        })
    if "wavelengths" in missing:
        options.append({
            "label": "F/d/C 可见光波长",
            "value": {"wavelengths": [0.4861327, 0.5875618, 0.6562725]},
            "rationale": "标准可见光消色差波长。",
        })

    return {
        "question": (
            "请求缺少必要的光学输入参数。请选择一个建议值"
            "或在 Zemax 设计开始前提供自定义值。"
        ),
        "options": options,
        "custom_allowed": True,
    }


def _parse_json_object(content: str) -> dict[str, Any]:
    import json

    stripped = content.strip()
    if "```" in stripped:
        for part in stripped.split("```"):
            candidate = part.strip()
            if candidate.startswith("json"):
                candidate = candidate[4:].strip()
            if candidate.startswith("{"):
                stripped = candidate
                break
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start >= 0 and end > start:
        stripped = stripped[start : end + 1]
    data = json.loads(stripped)
    return data if isinstance(data, dict) else {}


def _build_initial_merit(
    req: DesignRequirements,
    lens_form: str = "",
) -> dict[str, Any]:
    """Build the system's first-pass merit from the intelligent merit path."""
    from opticcopilot.zemax.merit_intelligence import build_intelligent_merit

    merit = build_intelligent_merit(req, _normalize_lens_form(lens_form))
    merit["optimization_type"] = "local_locked_structure"
    merit["strategy"] = {
        "name": "local_locked_structure",
        "type": "local_locked_structure",
        "optimization_type": "local_locked_structure",
        "focus": "balanced",
        "phase_order": ["local"],
        "rationale": (
            "生产默认策略：从真实 Zemax 起点出发，仅运行局部优化并保持表面结构不变；"
            "全局、Hammer、非球面需用户显式选择。"
        ),
    }
    _apply_optimization_focus_to_merit(merit, merit["strategy"])
    return merit


def _strategy_from_confirmation(value: str) -> dict[str, Any]:
    normalized = value.strip().lower().replace("-", "_").replace(" ", "_")
    if normalized in {"global", "global_search", "hammer", "sequential", "mtf_first"}:
        return {
            "name": normalized,
            "type": normalized,
            "optimization_type": normalized,
            "focus": "experimental_global",
            "phase_order": ["local", "global", "hammer"],
            "rationale": "用户明确选择实验性全局/锤形搜索策略。",
        }
    focus_map = {
        "local": "balanced",
        "local_only": "balanced",
        "local_locked_structure": "balanced",
        "balanced": "balanced",
        "balanced_locked": "balanced",
        "mtf": "mtf",
        "mtf_locked": "mtf",
        "resolution": "mtf",
        "spot": "spot",
        "spot_locked": "spot",
        "distortion": "distortion",
        "distortion_locked": "distortion",
        "chromatic": "chromatic",
        "chromatic_locked": "chromatic",
        "color": "chromatic",
        "edge": "edge",
        "edge_locked": "edge",
        "edge_field": "edge",
        "edge_field_locked": "edge",
        "center": "center",
        "center_locked": "center",
        "on_axis": "center",
        "axis": "center",
        "dominant_aberration": "dominant_aberration",
        "dominant_aberration_locked": "dominant_aberration",
        "aberration": "dominant_aberration",
        "aberration_locked": "dominant_aberration",
        "spherical": "spherical",
        "spherical_locked": "spherical",
        "spherical_aberration": "spherical",
        "coma": "coma",
        "coma_locked": "coma",
        "astigmatism": "astigmatism",
        "astigmatism_locked": "astigmatism",
        "field_curvature": "field_curvature",
        "field_curvature_locked": "field_curvature",
        "wavefront": "wavefront",
        "wavefront_locked": "wavefront",
    }
    focus = focus_map.get(normalized, "balanced")
    return {
        "name": normalized if normalized else "local_locked_structure",
        "type": "local_locked_structure",
        "optimization_type": "local_locked_structure",
        "focus": focus,
        "phase_order": ["local"],
        "rationale": (
            "固定结构生产策略：仅调用 Zemax 本地优化，保持起点镜片数量和表面结构。"
        ),
    }


def _apply_optimization_focus_to_merit(
    merit_config: dict[str, Any],
    strategy: dict[str, Any],
) -> None:
    """Adjust real Zemax merit weights for a selected fixed-structure focus."""
    focus = str(strategy.get("focus") or "balanced").lower()
    default_image_quality = merit_config.setdefault("default_image_quality", {})
    operands = merit_config.setdefault("operands", {})
    if focus == "mtf":
        default_image_quality["criterion"] = "angular"
        default_image_quality["overall_weight"] = 1.6
        _scale_operand_weights(operands, {"MTFT": 2.0, "MTFS": 2.0, "EFFL": 1.2, "ISFN": 1.1})
    elif focus == "spot":
        default_image_quality["criterion"] = "spot"
        default_image_quality["overall_weight"] = 1.7
        _scale_operand_weights(operands, {"RSCE": 2.0, "RWRE": 1.4})
    elif focus == "distortion":
        default_image_quality["criterion"] = "spot"
        default_image_quality["overall_weight"] = 1.2
        _scale_operand_weights(operands, {"DIMX": 2.4, "FCUR": 1.6, "FCGS": 1.6, "FCGT": 1.6})
    elif focus == "chromatic":
        default_image_quality["criterion"] = "spot"
        default_image_quality["overall_weight"] = 1.4
        _scale_operand_weights(operands, {"AXCL": 2.5, "LACL": 2.5, "MTFT": 1.2, "MTFS": 1.2})
    elif focus == "edge":
        default_image_quality["criterion"] = "angular"
        default_image_quality["overall_weight"] = 1.5
        _scale_operand_weights(operands, {"MTFT": 1.7, "MTFS": 1.7, "RSCE": 1.5, "RWRE": 1.3})
    elif focus == "center":
        default_image_quality["criterion"] = "spot"
        default_image_quality["overall_weight"] = 1.35
        _scale_operand_weights(operands, {"RSCE": 1.7, "RWRE": 1.5, "SPHA": 1.3})
    elif focus == "dominant_aberration":
        default_image_quality["criterion"] = "wavefront"
        default_image_quality["overall_weight"] = 1.45
        _scale_operand_weights(operands, {"RWRE": 1.7, "RSCE": 1.3})
    elif focus == "spherical":
        default_image_quality["criterion"] = "wavefront"
        default_image_quality["overall_weight"] = 1.45
        _scale_operand_weights(operands, {"SPHA": 2.2, "RWRE": 1.5, "RSCE": 1.2})
    elif focus == "coma":
        default_image_quality["criterion"] = "wavefront"
        default_image_quality["overall_weight"] = 1.45
        _scale_operand_weights(operands, {"COMA": 2.2, "MTFT": 1.3, "MTFS": 1.3, "RWRE": 1.2})
    elif focus == "astigmatism":
        default_image_quality["criterion"] = "wavefront"
        default_image_quality["overall_weight"] = 1.45
        _scale_operand_weights(operands, {"ASTI": 2.2, "FCGS": 1.4, "FCGT": 1.4, "RWRE": 1.2})
    elif focus == "field_curvature":
        default_image_quality["criterion"] = "spot"
        default_image_quality["overall_weight"] = 1.35
        _scale_operand_weights(operands, {"FCUR": 2.2, "FCGS": 1.8, "FCGT": 1.8})
    elif focus == "wavefront":
        default_image_quality["criterion"] = "wavefront"
        default_image_quality["overall_weight"] = 1.6
        _scale_operand_weights(operands, {"RWRE": 2.2, "SPHA": 1.2, "COMA": 1.2, "ASTI": 1.2})
    else:
        default_image_quality["criterion"] = default_image_quality.get("criterion") or "spot"
        default_image_quality["overall_weight"] = default_image_quality.get("overall_weight") or 1.0


def _scale_operand_weights(
    operands: Any,
    multipliers: dict[str, float],
) -> None:
    if isinstance(operands, dict):
        iterable = operands.items()
    elif isinstance(operands, list):
        iterable = [(None, operand) for operand in operands]
    else:
        return
    for operand_key, operand in iterable:
        if not isinstance(operand, dict):
            continue
        operand_type = str(operand.get("type") or operand_key or "").upper()
        multiplier = multipliers.get(operand_type)
        if multiplier is None:
            continue
        operand["weight"] = float(operand.get("weight", 1.0)) * multiplier


def _normalized_field_coordinates(req: DesignRequirements) -> list[float]:
    fields = req.field_points or [0.0, 0.7 * (req.fov or 30.0) / 2.0, (req.fov or 30.0) / 2.0]
    absolute = [abs(float(value)) for value in fields]
    max_field = max(absolute) if absolute else 1.0
    if max_field <= 0:
        return [0.0]
    normalized = sorted({round(value / max_field, 6) for value in absolute})
    return normalized or [0.0]
