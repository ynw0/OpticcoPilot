"""Pure ChiefDesigner decision helpers.

These helpers build UI decision payloads, parse structured confirmations, and
adjust merit configuration dictionaries. They must not open Zemax, write lens
prescriptions, or fabricate optical metrics.
"""

from __future__ import annotations

import math
import os
import re
from pathlib import Path
from typing import Any

from opticcopilot.core.decisions import DecisionOption, DecisionPoint
from opticcopilot.core.requirements import DesignRequirements


def _missing_required_design_inputs(req: DesignRequirements) -> list[str]:
    if req.starting_point_path:
        if _is_existing_zemax_path(req.starting_point_path):
            return []
        return ["starting_point_path"]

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


def _is_existing_zemax_path(path_text: str | None) -> bool:
    if not path_text:
        return False
    path = Path(str(path_text)).expanduser()
    return path.exists() and path.suffix.lower() in {".zmx", ".zos"}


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
        "optimization_next_step": (
            r"confirmed_optimization_next_step\s*=\s*\"?([A-Za-z0-9_\- ]+)\"?"
        ),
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
    result: Any,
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
                value={
                    "decision_id": "glass",
                    "glass_policy": "architect_suggestion",
                    "glasses": glass_result,
                },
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
            rationale=(
                "继续固定当前镜片数量和表面结构，在 MTF、弥散斑、畸变、"
                "色差和制造性之间做综合平衡。"
            ),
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
                else (
                    "当前真实像差证据不足；下一轮仍由 Zemax 分析后选择主导像差权重，"
                    "不编造像差结论。"
                )
            ),
        ),
        DecisionOption(
            label="保持当前并生成报告",
            value={**base_value, "next_step": "finish", "optimization_strategy": "balanced_locked"},
            rationale=(
                "停止继续优化，从当前真实 .zmx 快照重新读取分析结果并生成报告；"
                "不伪装为已达标。"
            ),
        ),
    ]
    return DecisionPoint(
        id="optimization_next_step",
        stage="optimization_next_step",
        question=(
            "本轮真实 Zemax 优化已完成。\n"
            f"{summary}\n"
            "请选择下一轮工作重点；系统会从已保存的真实 .zmx 快照继续，"
            "AI 只调整 Zemax merit 权重和策略，不直接写入猜测处方。"
        ),
        options=options,
        allow_custom=True,
        custom_hint=(
            "可输入 balanced_locked、mtf_locked、spot_locked、distortion_locked、"
            "chromatic_locked、edge_locked、center_locked、dominant_aberration_locked，"
            "或 spherical_locked、coma_locked、astigmatism_locked、"
            "field_curvature_locked、wavefront_locked。"
        ),
        timeout_seconds=timeout_seconds,
    )


def _build_pre_optimization_focus_decision(
    metrics: dict[str, Any],
    *,
    snapshot_path: str,
    timeout_seconds: int,
) -> DecisionPoint:
    dominant = _dominant_aberration_name(metrics, [])
    summary = _optimization_metrics_summary(metrics, dominant)
    decision = _build_post_iteration_optimization_decision(
        metrics,
        [],
        snapshot_path=snapshot_path,
        timeout_seconds=timeout_seconds,
    )
    decision.question = (
        "已读取当前真实 Zemax 文件并完成优化前分析。\n"
        f"{summary}\n"
        "请选择本轮优化侧重点；系统会从该真实 .zmx 快照继续，"
        "AI 只调整 Zemax merit 权重和策略，不直接写入猜测处方。"
    )
    return decision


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


def _build_clarification_request(
    req: DesignRequirements,
    missing: list[str],
) -> dict[str, Any]:
    """Build a deterministic one-topic Chinese clarification request."""
    missing_key = missing[0] if missing else ""
    question = "请求缺少必要的光学输入参数。请补充一个参数后继续。"
    options: list[dict[str, Any]] = []

    if missing_key == "starting_point_path":
        question = (
            "请提供一个存在的 Zemax 镜头文件路径（.zmx 或 .zos），"
            "系统将打开该文件并基于真实分析结果继续优化。"
        )
    elif missing_key == "efl":
        question = (
            "请确认系统有效焦距 EFL。若已给出倍率和总共轭距，"
            "系统会优先使用确定的有限共轭关系推导。"
        )
        options = [
            {
                "label": "100 mm EFL",
                "value": {"efl": 100.0},
                "rationale": "作为常规折射式起点的中等焦距；仅在用户确认后采用。",
            },
            {
                "label": "150 mm EFL",
                "value": {"efl": 150.0},
                "rationale": "较长焦距给优化更多结构空间；仅在用户确认后采用。",
            },
        ]
    elif missing_key == "f_number":
        question = "请确认系统 F 数或工作 F 数。"
        options = [
            {
                "label": "F/4",
                "value": {"f_number": 4.0},
                "rationale": (
                    "通用成像镜头的中等起点；显微物镜若已给工作 F 数，"
                    "应优先输入工作 F 数。"
                ),
            }
        ]
    elif missing_key == "field":
        question = "请确认视场定义。本轮只确认视场本身。"
        options = [
            {
                "label": "0、0.7、1.0 度视场",
                "value": {"field_points": [0.0, 0.7, 1.0]},
                "rationale": "角度视场的轴上、中间和边缘采样；物方视场请自定义输入物高点。",
            }
        ]
    elif missing_key == "wavelengths":
        question = "请确认设计波段或波长。"
        options = [
            {
                "label": "F/d/C 可见光波长",
                "value": {"wavelengths": [0.4861327, 0.5875618, 0.6562725]},
                "rationale": "标准可见光消色差波长组。",
            }
        ]

    return {
        "question": question,
        "options": options,
        "custom_allowed": True,
    }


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
