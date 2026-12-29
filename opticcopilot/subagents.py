"""原生光学子 Agent 并行编排器（多初始结构 / 换玻璃 / 多优化策略并行探索）。

核心设计原则：
1. **启动前全量校验（Fail-Before-Spawn）**：校验任务 ID 唯一性、工具包合法性、锁定方案边界，
   避免已消耗多个子 Agent Token 后中途报错。
2. **真进程并行计算**：多个子 Agent 在并发线程中推进各自独立 LLM 对话，其内部所有光学数值
   计算自动通过 ``compute_pool.run_tool`` 派发到常驻 ``spawn`` 进程池，彻底绕开全局引擎锁。
3. **严格上下文、预览与权限隔离**：子 Agent 仅持有深度拷贝的 ``Lens`` 与 ``Optimization`` 副本，
   禁止弹窗提问、终端、写记忆、嵌套派生子 Agent 及 ZOS-API 写操作；中间试算全部隔离在
   子日志中（主 Agent 可按 ``read_record(source="subagent")`` 按需回查），子任务进度通过
   父任务绑定的 ``subagents`` 状态帧实时发布，绝不污染主工作台 LDE 预览。
4. **同条件统一复算裁决**：全部子 Agent 返回后，由主流程按同一 ``verify_rings``、可选监测频率
   与用户硬约束对每个候选镜头统一复算，逐工况提取真实最差 RMS、最低 T/S MTF 与最低通光率，
   核对系统工况一致性，按「硬约束通过优先 → 评价函数/最差 RMS 最小」生成排行榜。
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import CancelledError, ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from threading import Lock
from time import monotonic
from typing import Any, Literal

from pydantic import Field, field_validator

from . import compute_pool, jobs
from .design import Limits, Optimization
from .llm_client import ExecutionBudget, TokenUsage
from .model import Lens, Model, Positive
from .toolsets import TOOLSETS, ToolsetName

# 子 Agent 严格禁止的工具（防弹窗冲突、防递归爆炸、防独占外部资源争抢）。
SUBAGENT_FORBIDDEN_TOOLS = frozenset({
    "ask_user",
    "terminal",
    "memory",
    "spawn_subagents",
    "adopt_subagent_candidate",
    "zos_connection",
    "zos_compare",
    "zos_optimize",
    "zos_lde",
})

StrategyKind = Literal[
    "initial_structure",
    "glass_substitution",
    "optimization_strategy",
    "diagnostic_probe",
    "custom",
]

ModelProfileKind = Literal["default", "fast", "reasoning"]


class SubagentTask(Model):
    id: str = Field(
        pattern=r"^[A-Za-z0-9_-]{1,40}$",
        description="子任务唯一短标识，例如 cooke_dls、glass_sub、hammer_6",
    )
    goal: str = Field(
        pattern=r"\S",
        max_length=1200,
        description="该分支的具体探索目标、优化策略或初始结构思路",
    )
    strategy: StrategyKind = Field(
        default="custom",
        description="探索类型：initial_structure / glass_substitution / optimization_strategy / diagnostic_probe / custom",
    )
    toolsets: list[ToolsetName] = Field(
        default_factory=lambda: ["optimization"],
        min_length=1,
        max_length=4,
        description="该子 Agent 仅挂载的工具包列表，保持最小必要集合",
    )
    starting_lens: Lens | None = Field(
        default=None,
        description="可选的独立起始镜头；省略时深拷贝主 Agent 当前工作镜头。锁定方案下禁止指定",
    )
    plan_override: Optimization | None = Field(
        default=None,
        description="可选的分支优化方案覆写（如切换 method=dls/orthogonal/hammer）；锁定方案下禁止指定",
    )
    model_profile: ModelProfileKind = Field(
        default="default",
        description="模型档位：default/fast（若已配置子 Agent 模型则优先使用）或 reasoning（沿用主模型）",
    )
    max_turns: int = Field(default=10, ge=1, le=24, description="该子 Agent 最大模型请求次数")
    timeout_s: float = Field(default=180.0, ge=10.0, le=900.0, description="该子 Agent 墙钟超时（秒）")
    max_compute_s: float = Field(default=120.0, ge=5.0, le=600.0, description="该子 Agent 累计数值计算预算（秒）")
    max_evals: int | None = Field(default=None, ge=5, le=2000, description="可选：限制分支工作方案单起点最大数值评价次数")

    @field_validator("toolsets")
    @classmethod
    def reject_zemax_pack(cls, packs: list[ToolsetName]) -> list[ToolsetName]:
        if "zemax_interop" in packs:
            raise ValueError("子 Agent 不允许挂载 zemax_interop（ZOS-API 独占外部授权）。")
        return packs


class SpawnSubagents(Model):
    tasks: list[SubagentTask] = Field(
        min_length=1,
        max_length=6,
        description="并行派发的 1–6 个独立光学探索子任务",
    )
    verify_rings: int = Field(default=12, ge=4, le=64, description="所有候选统一复算使用的瞳面环数")
    verify_frequency_lp_mm: Positive | None = Field(
        default=None,
        description="可选：统一复算时附带检查的单色 FFT MTF 空间频率（lp/mm），逐视场逐方向取最差值",
    )

    @field_validator("tasks")
    @classmethod
    def unique_ids(cls, tasks: list[SubagentTask]) -> list[SubagentTask]:
        seen: set[str] = set()
        for t in tasks:
            if t.id in seen:
                raise ValueError(f"子任务 id 重复：{t.id}")
            seen.add(t.id)
        return tasks


class AdoptCandidate(Model):
    candidate_ref: str = Field(
        pattern=r"^[A-Za-z0-9_.:-]{1,80}$",
        description="spawn_subagents 返回排行榜中的 candidate_ref 标识",
    )
    reason: str = Field(
        pattern=r"\S",
        max_length=400,
        description="采用该分支作为当前工作副本的光学依据",
    )


@dataclass
class SubagentOutcome:
    task_id: str
    strategy: str
    status: Literal["done", "failed", "cancelled", "timeout"]
    answer: str
    elapsed_s: float
    model_requests: int
    usage: dict[str, int]
    actions_count: int
    stop_reason: str
    candidate_lens: dict[str, Any] | None
    candidate_plan: dict[str, Any] | None
    verification: dict[str, Any] | None
    error: str | None = None
    actions: list[dict[str, Any]] | None = None


def _system_condition_mismatches(base_lens: Lens | None, cand_lens: Lens) -> list[str]:
    """检查候选镜头是否擅自改变基准系统的物理工况（孔径、物距、波长、视场、环境、偏振）。"""
    if base_lens is None:
        return []
    checks = (
        ("epd", "孔径值"),
        ("aperture_mode", "孔径模式"),
        ("object_distance_mm", "物距"),
        ("wavelengths", "工作波长"),
        ("fields", "视场角/物高"),
        ("environment", "环境温压"),
        ("polarization", "偏振设置"),
    )
    mismatches: list[str] = []
    base_dump = base_lens.model_dump(mode="json")
    cand_dump = cand_lens.model_dump(mode="json")
    for field_name, label in checks:
        if base_dump.get(field_name) != cand_dump.get(field_name):
            mismatches.append(f"候选改变了系统{label}（基准 {base_dump.get(field_name)} → 候选 {cand_dump.get(field_name)}）")
    return mismatches


def _extract_optical_metrics(raw: dict[str, Any]) -> dict[str, Any]:
    """逐结构、逐波长、逐视场、逐方向提取真实极值，绝不以平均值替代最差视场。"""
    states = raw.get("configurations") or [raw]
    worst_rms: float | None = None
    worst_rms_case: dict[str, Any] | None = None
    min_ray_fraction: float | None = None
    worst_mtf: float | None = None
    worst_mtf_case: dict[str, Any] | None = None
    missing_mtf_count = 0
    efls: list[float] = []

    for state in states:
        cfg_name = state.get("name", "基准")
        for line in state.get("lines") or []:
            wl = line.get("wavelength_nm")
            if line.get("efl_mm") is not None:
                efls.append(float(line["efl_mm"]))
            for fld in line.get("fields") or []:
                fdeg = fld.get("field_deg")
                rms = fld.get("rms_um")
                if rms is not None:
                    rval = float(rms)
                    if worst_rms is None or rval > worst_rms:
                        worst_rms = rval
                        worst_rms_case = {"configuration": cfg_name, "wavelength_nm": wl, "field_deg": fdeg, "rms_um": rval}
                launched = fld.get("launched")
                arrived = fld.get("arrived")
                if launched:
                    frac = float(arrived) / float(launched)
                    if min_ray_fraction is None or frac < min_ray_fraction:
                        min_ray_fraction = frac
                mtf = fld.get("mtf")
                if isinstance(mtf, dict):
                    for axis in ("T", "S"):
                        curve = mtf.get(axis)
                        if not isinstance(curve, dict):
                            continue
                        val = curve.get("value")
                        if val is None:
                            missing_mtf_count += 1
                        else:
                            mval = float(val)
                            if worst_mtf is None or mval < worst_mtf:
                                worst_mtf = mval
                                worst_mtf_case = {
                                    "configuration": cfg_name,
                                    "wavelength_nm": wl,
                                    "field_deg": fdeg,
                                    "axis": axis,
                                    "mtf": mval,
                                    "at_lp_mm": curve.get("at_lp_mm"),
                                }
    return {
        "worst_rms_um": worst_rms,
        "worst_rms_case": worst_rms_case,
        "worst_mtf": worst_mtf,
        "worst_mtf_case": worst_mtf_case,
        "missing_mtf_count": missing_mtf_count,
        "min_ray_fraction": round(min_ray_fraction, 6) if min_ray_fraction is not None else None,
        "efl_range_mm": [min(efls), max(efls)] if efls else None,
    }


def _merge_candidate_limits(
    base_limits: Limits | None,
    cand_plan_dict: dict[str, Any] | None,
    cand_lens: Lens,
    verify_rings: int,
) -> tuple[Limits | None, str | None]:
    """保持主方案硬约束与目标不变；若候选带多结构优化结果且与当前镜头兼容，保留其结构增量。"""
    if base_limits is None:
        return None, None
    effective = base_limits.model_copy(update={"verification_rings": verify_rings})

    if cand_plan_dict and base_limits.configurations:
        try:
            cand_plan = Optimization.model_validate(cand_plan_dict)
            if len(cand_plan.limits.configurations) == len(base_limits.configurations):
                merged_cfgs = []
                for base_cfg, cand_cfg in zip(base_limits.configurations, cand_plan.limits.configurations, strict=True):
                    if base_cfg.name == cand_cfg.name:
                        merged_cfgs.append(base_cfg.model_copy(update={"offsets": cand_cfg.offsets}))
                    else:
                        merged_cfgs.append(base_cfg)
                candidate_effective = effective.model_copy(update={"configurations": merged_cfgs})
                candidate_effective.check_configurations(cand_lens)
                effective = candidate_effective
        except (ValueError, TypeError):
            # 候选局部增量与主方案结构表不兼容时，退回主方案原结构表，由下文 check_configurations 明确校验。
            effective = base_limits.model_copy(update={"verification_rings": verify_rings})

    try:
        effective.check_configurations(cand_lens)
        # 校验含面号的操作数未超出候选镜面数（例如跨结构探索产生不同片数）。
        max_surf = len(cand_lens.surfaces)
        for op in effective.operands:
            if op.surface is not None and op.surface > max_surf:
                return None, f"候选面数（{max_surf}）少于主方案操作数引用面号 S{op.surface}，无法沿用原面号约束，需按新结构重建约束复核。"
        return effective, None
    except ValueError as exc:
        return None, f"候选结构与原方案结构表不兼容，无法按原方案复算：{exc}"


def _verify_candidate(
    lens_dict: dict[str, Any],
    base_lens: Lens | None,
    limits: Limits | None,
    cand_plan_dict: dict[str, Any] | None,
    verify_rings: int,
    verify_frequency_lp_mm: float | None,
    cancel_check: Callable[[], None],
) -> dict[str, Any]:
    """用与主流程完全一致的硬约束和采样环数在独立计算进程中复算候选镜头。"""
    lens_obj = Lens.model_validate(lens_dict)
    mismatches = _system_condition_mismatches(base_lens, lens_obj)
    effective_limits, limits_note = _merge_candidate_limits(
        limits, cand_plan_dict, lens_obj, verify_rings
    )

    if effective_limits is not None:
        args = effective_limits.model_dump(mode="json")
        raw = compute_pool.run_tool("merit", args, lens_obj, cancel_check=cancel_check)
        metrics = _extract_optical_metrics(raw)
        monitored_freq = effective_limits.frequency_lp_mm
        if verify_frequency_lp_mm is not None and (
            effective_limits.frequency_lp_mm is None
            or abs(effective_limits.frequency_lp_mm - verify_frequency_lp_mm) > 1e-9
        ):
            mtf_raw = compute_pool.run_tool(
                "analyze",
                {"rings": verify_rings, "frequency": verify_frequency_lp_mm},
                lens_obj,
                cancel_check=cancel_check,
            )
            mtf_metrics = _extract_optical_metrics(mtf_raw)
            metrics["worst_mtf"] = mtf_metrics["worst_mtf"]
            metrics["worst_mtf_case"] = mtf_metrics["worst_mtf_case"]
            metrics["missing_mtf_count"] = mtf_metrics["missing_mtf_count"]
            monitored_freq = verify_frequency_lp_mm
        violations = list(raw.get("violations") or [])
        all_violations = [*mismatches, *violations]
        return {
            "kind": "merit",
            "verify_rings": verify_rings,
            "verify_frequency_lp_mm": monitored_freq,
            "surface_count": len(lens_obj.surfaces),
            "passed_hard_constraints": len(all_violations) == 0 and metrics["missing_mtf_count"] == 0,
            "violations_count": len(all_violations),
            "first_violation": all_violations[0] if all_violations else None,
            "violations": all_violations[:5],
            "condition_mismatches": mismatches,
            "merit": raw.get("merit"),
            "weighted_rms_um": raw.get("weighted_rms_um"),
            "soft_residual_count": raw.get("soft_residual_count"),
            **metrics,
        }

    analyze_args: dict[str, Any] = {"rings": verify_rings}
    if verify_frequency_lp_mm is not None:
        analyze_args["frequency"] = verify_frequency_lp_mm
    raw = compute_pool.run_tool("analyze", analyze_args, lens_obj, cancel_check=cancel_check)
    metrics = _extract_optical_metrics(raw)
    all_violations = list(mismatches)
    if limits_note:
        all_violations.append(limits_note)
    passed = len(all_violations) == 0 and metrics["missing_mtf_count"] == 0
    return {
        "kind": "analyze",
        "verify_rings": verify_rings,
        "verify_frequency_lp_mm": verify_frequency_lp_mm,
        "surface_count": len(lens_obj.surfaces),
        "passed_hard_constraints": passed,
        "violations_count": len(all_violations),
        "first_violation": all_violations[0] if all_violations else None,
        "violations": all_violations[:5],
        "condition_mismatches": mismatches,
        "limits_note": limits_note,
        "merit": None,
        "weighted_rms_um": None,
        "soft_residual_count": None,
        **metrics,
    }


def _rank_key(item: dict[str, Any]) -> tuple[int, int, int, float, float]:
    status_ok = 0 if item["status"] == "done" and item.get("verification") else 1
    ver = item.get("verification") or {}
    passed = 0 if ver.get("passed_hard_constraints") else 1
    missing_mtf = 0 if (ver.get("missing_mtf_count") or 0) == 0 else 1
    merit = ver.get("merit")
    rms = ver.get("worst_rms_um")
    merit_val = float(merit) if merit is not None else float("inf")
    rms_val = float(rms) if rms is not None else float("inf")
    return (status_ok, passed, missing_mtf, merit_val, rms_val)


def run_subagents(
    spec: SpawnSubagents,
    *,
    base_lens: Lens | None,
    line: int,
    locked_plan: Optimization | None,
    working_plan: Optimization | None,
    zoom: Any,
    requirements: Any,
    parent_options: Any,
    api_key: str | None,
    subagent_api_key: str | None = None,
    transport: Any,
    run_agent_fn: Callable[..., dict[str, Any]],
    batch_index: int,
    cancel_check: Callable[[], None] | None = None,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """并行执行多个子 Agent 并在相同条件下统一复算排名。

    返回 ``(compact_report_for_parent, candidate_store_entries, branch_logs)``。
    """
    # 在父线程捕获取消与发布回调，避免子线程内 ContextVar 为空导致取消失效或状态丢失。
    effective_cancel = cancel_check or jobs.bound_cancel_check()
    publish_parent = jobs.bound_publish()
    effective_cancel()

    # 1. 启动前全量权限与锁定方案校验（Fail-Before-Spawn）
    if locked_plan is not None:
        for t in spec.tasks:
            if t.starting_lens is not None:
                raise ValueError(f"方案已锁定，子任务 {t.id} 不允许指定新的 starting_lens。")
            if t.plan_override is not None:
                raise ValueError(f"方案已锁定，子任务 {t.id} 不允许覆写 plan_override。")

    for t in spec.tasks:
        for pack in t.toolsets:
            if pack not in TOOLSETS:
                raise ValueError(f"子任务 {t.id} 引用了未知工具包：{pack}")
        if t.plan_override is not None:
            target_lens = t.starting_lens or base_lens
            if target_lens is not None:
                t.plan_override.limits.check_configurations(target_lens)
                if t.plan_override.variables or t.plan_override.local_variables:
                    t.plan_override.check_variables(target_lens)

    verify_limits = (locked_plan or working_plan).limits if (locked_plan or working_plan) else None
    live_lock = Lock()
    live_states: dict[str, dict[str, Any]] = {
        t.id: {
            "id": t.id,
            "strategy": t.strategy,
            "goal": t.goal[:120],
            "status": "queued",
            "rounds": 0,
            "active_tool": None,
            "stage": None,
            "elapsed_s": 0.0,
        }
        for t in spec.tasks
    }

    def publish_live() -> None:
        with live_lock:
            snapshot = [dict(live_states[t.id]) for t in spec.tasks]
        publish_parent(subagents=snapshot)

    publish_live()

    # 2. 若有基准镜头，在并发池同步取一份基准复算值用于计算 delta_vs_baseline
    baseline_verify: dict[str, Any] | None = None
    if base_lens is not None:
        try:
            baseline_verify = _verify_candidate(
                base_lens.model_dump(mode="json"),
                None,
                verify_limits,
                None,
                spec.verify_rings,
                spec.verify_frequency_lp_mm,
                effective_cancel,
            )
        except (ValueError, ArithmeticError, RuntimeError, TimeoutError):
            baseline_verify = None

    def _resolve_branch_connection(task: SubagentTask) -> tuple[dict[str, Any], str | None]:
        updates: dict[str, Any] = {}
        use_sub_profile = task.model_profile != "reasoning" and bool(
            getattr(parent_options, "subagent_model", "") or getattr(parent_options, "subagent_endpoint", "")
        )
        branch_key = api_key
        if use_sub_profile:
            sub_model = getattr(parent_options, "subagent_model", "").strip()
            sub_endpoint = getattr(parent_options, "subagent_endpoint", "").strip()
            sub_provider = getattr(parent_options, "subagent_provider", None)
            if sub_model:
                updates["model"] = sub_model
            if sub_provider is not None:
                updates["provider"] = sub_provider
            if sub_endpoint:
                updates["endpoint"] = sub_endpoint
                parent_ep = getattr(parent_options, "endpoint", "").strip().rstrip("/")
                if sub_endpoint.rstrip("/") != parent_ep:
                    # 绝不把主模型服务的密钥静默发往不同的子模型端点。
                    branch_key = subagent_api_key
                else:
                    branch_key = subagent_api_key or api_key
            elif subagent_api_key:
                branch_key = subagent_api_key
        return updates, branch_key

    def execute_one(task: SubagentTask) -> SubagentOutcome:
        started = monotonic()
        deadline = started + task.timeout_s
        with live_lock:
            live_states[task.id].update(status="running", stage="启动分支")
        publish_live()

        def branch_cancel() -> None:
            effective_cancel()
            if monotonic() > deadline:
                raise TimeoutError(f"子任务 {task.id} 超过墙钟时限（{task.timeout_s:g} s）。")

        branch_lens = (
            task.starting_lens.model_copy(deep=True)
            if task.starting_lens is not None
            else (base_lens.model_copy(deep=True) if base_lens is not None else None)
        )
        branch_working_plan = (
            task.plan_override.model_copy(deep=True)
            if task.plan_override is not None
            else (working_plan.model_copy(deep=True) if working_plan is not None else None)
        )
        if branch_working_plan is not None and task.max_evals is not None and locked_plan is None:
            branch_working_plan = branch_working_plan.model_copy(
                update={"max_evaluations": min(branch_working_plan.max_evaluations, task.max_evals)}
            )
        branch_budget = ExecutionBudget(
            max_model_requests=task.max_turns,
            max_wall_seconds=task.timeout_s,
            max_compute_seconds=task.max_compute_s,
        )

        conn_updates, branch_key = _resolve_branch_connection(task)
        sub_updates: dict[str, Any] = {
            **conn_updates,
            "disabled_tools": set(parent_options.disabled_tools) | set(SUBAGENT_FORBIDDEN_TOOLS),
            "mcp_tools": {},
            "terminal": False,
            "memory_scopes": set(),
            "auto_memory": set(),
            "stream": False,
            "budget": branch_budget,
            "progressive_tools": True,
        }
        sub_options = parent_options.model_copy(update=sub_updates)

        sub_prompt = (
            f"【子任务分支：{task.id} · 策略：{task.strategy}】\n"
            f"目标：{task.goal}\n"
            "要求：在独立工作副本上独立完成探索与数值验证；不要向用户提问；"
            "不得擅自放宽系统孔径、波长、视场或用户硬约束；"
            "最后用简洁中文汇报最优候选的关键参数改动、最差视场/波长指标、硬约束状态与未达标原因。"
        )

        def on_sub_progress(event: dict[str, Any]) -> None:
            with live_lock:
                st = live_states[task.id]
                st["elapsed_s"] = round(monotonic() - started, 2)
                if "round" in event:
                    st["rounds"] = event["round"]
                if "active_tool" in event:
                    st["active_tool"] = event["active_tool"]
                if event.get("stage"):
                    st["stage"] = event["stage"]
                if "merit" in event and event["merit"] is not None:
                    st["merit"] = event["merit"]
                if "rms_um" in event and event["rms_um"] is not None:
                    st["live_rms_um"] = event["rms_um"]
                if "evaluation" in event and event["evaluation"] is not None:
                    st["evaluation"] = event["evaluation"]
            publish_live()

        try:
            branch_cancel()
            res = run_agent_fn(
                branch_lens,
                sub_prompt,
                line=line,
                history=(),
                plan=locked_plan,
                settings=sub_options,
                api_key=branch_key,
                transport=transport,
                working_plan=branch_working_plan,
                zoom=zoom,
                requirements=requirements,
                interactive=False,
                subagent_context={
                    "id": task.id,
                    "initial_toolsets": list(task.toolsets),
                    "on_progress": on_sub_progress,
                    "cancel_check": branch_cancel,
                },
            )
            cand_lens = res.get("candidate")
            if cand_lens is None and branch_lens is not None and task.starting_lens is not None:
                cand_lens = branch_lens.model_dump(mode="json")
            cand_plan = res.get("candidate_plan")
            if cand_plan is None and branch_working_plan is not None and cand_lens is not None:
                cand_plan = branch_working_plan.model_dump(mode="json")

            verification: dict[str, Any] | None = None
            if cand_lens is not None:
                with live_lock:
                    live_states[task.id].update(status="verifying", active_tool="verify", stage="统一复算")
                publish_live()
                verification = _verify_candidate(
                    cand_lens,
                    base_lens,
                    verify_limits,
                    cand_plan,
                    spec.verify_rings,
                    spec.verify_frequency_lp_mm,
                    branch_cancel,
                )

            elapsed = round(monotonic() - started, 3)
            with live_lock:
                live_states[task.id].update(
                    status="done",
                    active_tool=None,
                    stage="已完成",
                    elapsed_s=elapsed,
                    passed=(verification or {}).get("passed_hard_constraints"),
                    merit=(verification or {}).get("merit"),
                    worst_rms_um=(verification or {}).get("worst_rms_um"),
                    worst_mtf=(verification or {}).get("worst_mtf"),
                )
            publish_live()
            return SubagentOutcome(
                task_id=task.id,
                strategy=task.strategy,
                status="done",
                answer=(res.get("answer") or "")[:1500],
                elapsed_s=elapsed,
                model_requests=res.get("model_requests", 0),
                usage=(res.get("budget_usage") or {}).get("usage") or TokenUsage().model_dump(),
                actions_count=len(res.get("actions") or []),
                stop_reason=res.get("stop_reason", "completed"),
                candidate_lens=cand_lens,
                candidate_plan=cand_plan,
                verification=verification,
                actions=res.get("actions") or [],
            )
        except CancelledError:
            elapsed = round(monotonic() - started, 3)
            with live_lock:
                live_states[task.id].update(status="cancelled", active_tool=None, stage="已取消", elapsed_s=elapsed)
            publish_live()
            return SubagentOutcome(
                task_id=task.id,
                strategy=task.strategy,
                status="cancelled",
                answer="",
                elapsed_s=elapsed,
                model_requests=0,
                usage=TokenUsage().model_dump(),
                actions_count=0,
                stop_reason="cancelled",
                candidate_lens=None,
                candidate_plan=None,
                verification=None,
                error="任务已取消。",
            )
        except TimeoutError as exc:
            elapsed = round(monotonic() - started, 3)
            with live_lock:
                live_states[task.id].update(status="timeout", active_tool=None, stage="超时", elapsed_s=elapsed)
            publish_live()
            return SubagentOutcome(
                task_id=task.id,
                strategy=task.strategy,
                status="timeout",
                answer="",
                elapsed_s=elapsed,
                model_requests=0,
                usage=TokenUsage().model_dump(),
                actions_count=0,
                stop_reason="budget_exhausted_time",
                candidate_lens=None,
                candidate_plan=None,
                verification=None,
                error=str(exc)[:600],
            )
        except Exception as exc:  # noqa: BLE001 - 单分支故障必须被隔离记录，不得拖垮同批其余并行分支
            elapsed = round(monotonic() - started, 3)
            with live_lock:
                live_states[task.id].update(status="failed", active_tool=None, stage="失败", elapsed_s=elapsed)
            publish_live()
            return SubagentOutcome(
                task_id=task.id,
                strategy=task.strategy,
                status="failed",
                answer="",
                elapsed_s=elapsed,
                model_requests=0,
                usage=TokenUsage().model_dump(),
                actions_count=0,
                stop_reason="failed",
                candidate_lens=None,
                candidate_plan=None,
                verification=None,
                error=str(exc)[:600],
            )

    # 3. 并发执行所有子 Agent（底层数值计算经由 compute_pool 多进程真正并行）
    max_threads = min(len(spec.tasks), 6)
    outcomes_by_id: dict[str, SubagentOutcome] = {}
    with ThreadPoolExecutor(max_workers=max_threads, thread_name_prefix="subagent") as pool:
        future_map = {pool.submit(execute_one, t): t.id for t in spec.tasks}
        for fut in as_completed(future_map):
            tid = future_map[fut]
            outcomes_by_id[tid] = fut.result()

    # 若父任务已取消，立即向外传播，避免继续产出未完整排行。
    effective_cancel()

    # 4. 汇总并同条件排名，生成可采纳的 candidate_ref 注册表与可回查的子日志
    rows: list[dict[str, Any]] = []
    candidate_store: dict[str, dict[str, Any]] = {}
    branch_logs: dict[str, dict[str, Any]] = {}
    base_merit = (baseline_verify or {}).get("merit")
    base_rms = (baseline_verify or {}).get("worst_rms_um")
    base_mtf = (baseline_verify or {}).get("worst_mtf")

    for task in spec.tasks:
        out = outcomes_by_id[task.id]
        branch_ref = f"sub{batch_index}:{task.id}"
        branch_logs[branch_ref] = {
            "ref": branch_ref,
            "task_id": task.id,
            "strategy": task.strategy,
            "goal": task.goal,
            "status": out.status,
            "stop_reason": out.stop_reason,
            "elapsed_s": out.elapsed_s,
            "model_requests": out.model_requests,
            "usage": out.usage,
            "verification": out.verification,
            "answer": out.answer,
            "error": out.error,
            "actions": [
                {
                    "number": a.get("number"),
                    "name": a.get("name"),
                    "arguments": a.get("arguments"),
                    "elapsed_s": a.get("elapsed_s"),
                    "input_revision": a.get("input_revision"),
                    "output_revision": a.get("output_revision"),
                    "error": (a.get("result") or {}).get("error"),
                    "adopted": (a.get("result") or {}).get("adopted"),
                    "improved": (a.get("result") or {}).get("improved"),
                }
                for a in (out.actions or [])
            ],
        }

        cand_ref: str | None = None
        if out.candidate_lens is not None:
            cand_ref = branch_ref
            candidate_store[cand_ref] = {
                "candidate_ref": cand_ref,
                "task_id": task.id,
                "strategy": task.strategy,
                "goal": task.goal,
                "candidate": out.candidate_lens,
                "candidate_plan": out.candidate_plan,
                "verification": out.verification,
                "answer": out.answer,
                "actions_count": out.actions_count,
            }

        ver = out.verification
        delta_merit = None
        delta_rms = None
        delta_mtf = None
        if ver and base_merit is not None and ver.get("merit") is not None:
            delta_merit = round(float(ver["merit"]) - float(base_merit), 6)
        if ver and base_rms is not None and ver.get("worst_rms_um") is not None:
            delta_rms = round(float(ver["worst_rms_um"]) - float(base_rms), 6)
        if ver and base_mtf is not None and ver.get("worst_mtf") is not None:
            delta_mtf = round(float(ver["worst_mtf"]) - float(base_mtf), 6)

        rows.append({
            "id": out.task_id,
            "branch_ref": branch_ref,
            "strategy": out.strategy,
            "status": out.status,
            "stop_reason": out.stop_reason,
            "candidate_ref": cand_ref,
            "verification": ver,
            "delta_merit": delta_merit,
            "delta_worst_rms_um": delta_rms,
            "delta_worst_mtf": delta_mtf,
            "elapsed_s": out.elapsed_s,
            "model_requests": out.model_requests,
            "actions_count": out.actions_count,
            "usage": out.usage,
            "summary": out.answer,
            "error": out.error,
        })

    ranked = sorted(rows, key=_rank_key)
    for rank_idx, row in enumerate(ranked, 1):
        row["rank"] = rank_idx

    best = next(
        (
            r for r in ranked
            if r["status"] == "done" and r.get("candidate_ref") and (r.get("verification") or {}).get("passed_hard_constraints")
        ),
        None,
    )
    report = {
        "kind": "subagent_study",
        "verify_rings": spec.verify_rings,
        "verify_frequency_lp_mm": spec.verify_frequency_lp_mm,
        "baseline": baseline_verify,
        "total": len(spec.tasks),
        "completed": sum(1 for r in ranked if r["status"] == "done"),
        "passed_count": sum(
            1 for r in ranked if r["status"] == "done" and (r.get("verification") or {}).get("passed_hard_constraints")
        ),
        "best_candidate_ref": best["candidate_ref"] if best else None,
        "ranked": ranked,
        "pool_stats": compute_pool.get_pool().stats() if not compute_pool.is_inprocess_mode() else {"mode": "inprocess"},
    }
    return report, candidate_store, branch_logs
