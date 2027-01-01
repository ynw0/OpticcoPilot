"""结构编辑与同预算复核。手工工作台、HTTP、MCP 与澄光共用。"""

import math

from pydantic import Field

from .candidate_study import evaluate_trials
from .design import Limits, Optimization
from .jobs import check_cancelled
from .merit_wizard import check_agent_plan
from .model import Lens, Model, minimum_gap
from .modeling import (
    EditSurfaceOps, InsertElement, MergeElement, SplitElement, edit_surface_ops, insert_element,
    merge_element, split_element, structure_thickness,
)
from .pupil import working_fno
from .reporting import ReportSpec, professional_report
from .reverse_elements import ReverseRange
from .surface_edit import EditContext, SurfaceMap, validate_context


class EditOptions(Model):
    context: EditContext = Field(default_factory=EditContext, description="原镜头的优化、公差、变焦和需求记录")
    assignments: dict[str, int] = Field(default_factory=dict, description="待确认的引用路径及指定的新面号")


class SplitRequest(SplitElement, EditOptions):
    pass


class InsertRequest(InsertElement, EditOptions):
    pass


class MergeRequest(MergeElement, EditOptions):
    pass


class EditRequest(EditSurfaceOps, EditOptions):
    pass


# 模型只填写动作参数，工作方案与人工确认的面号由工作台提供。
STRUCTURE_TOOLS = {
    "split_element": (SplitElement, split_element),
    "merge_element": (MergeElement, merge_element),
    "insert_element": (InsertElement, insert_element),
    "edit_surface_ops": (EditSurfaceOps, edit_surface_ops),
}


def _report(lens, plan, frequency, grid):
    limits = plan.limits if plan else None
    rings = limits.verification_rings if limits else Limits().verification_rings
    spec = ReportSpec(limits=limits, rings=rings, grid=grid, frequency_lp_mm=frequency)
    report = professional_report(lens, spec, check_tir=True)
    rows = report["conditions"]
    violations = []
    merits = []
    for state in report["states"]:
        check_cancelled()
        name = state["name"]
        if state.get("error"):
            violations.append(f"{name} · {state['error']}")
            continue
        model = Lens.model_validate(state.pop("lens"))
        state["ttl_mm"] = math.fsum(s.gap for s in model.surfaces)
        try:
            state["thickness"] = structure_thickness(model)
            glass = {row["surface"] for row in state["thickness"]}
            state["air_gaps"] = [minimum_gap(model, i) for i in range(1, len(model.surfaces)+1) if i not in glass]
        except (ValueError, ArithmeticError) as exc:
            violations.append(f"{name} · {exc}")
            report["complete"] = False
        for gap in state.get("air_gaps", []):
            if gap["mm"] <= 0:
                violations.append(f"{name} · S{gap['surface']} 后空气间隙在半径 {gap['height_mm']:.6g} mm 处非正。")
        evaluation = state["evaluation"]
        violations.extend(f"{name} · {v}" for v in evaluation["violations"])
        merits.append((state["weight"], evaluation["merit"]))
        # 逐工况读数已在 conditions 中；保留原评价行和超限证据。
        evaluation.pop("lines")
        for line, nm in enumerate(model.wavelengths):
            try:
                fields = working_fno(model, line)["fields"]
            except (ValueError, ArithmeticError) as exc:
                fields = [dict(working_fno=None, error=str(exc)) for _ in model.fields]
            for row in rows:
                if row["configuration"] == name and row["wavelength_nm"] == nm:
                    measurement = fields[row["field_number"]-1]
                    row.update(working_fno=measurement["working_fno"], fno_note=measurement["error"])
    merit = None
    if report["execution_complete"]:
        merit = math.fsum(w*m for w, m in merits) / math.fsum(w for w, _ in merits)
    fno_missing = [f"{row['configuration']} · {row['wavelength_nm']} nm · F{row['field_number']} · {row['fno_note']}"
                   for row in rows if row["working_fno"] is None]
    report["complete"] = report["complete"] and not fno_missing
    return dict(merit=merit, violations=violations, fno_missing=fno_missing, **{key: report[key] for key in (
        "sampling", "complete", "constraints_status", "mtf_coverage", "states", "conditions", "worst", "lens_sha256"
    )})


def _optimize_pair(original, changed, before, after):
    if before is None or not (before.variables or before.local_variables or before.stages):
        raise ValueError("同预算比较需要工作方案和有界的优化变量。")
    trials = []
    for number, (name, lens, state) in enumerate((("原结构", original, before), ("改后结构", changed, after)), 1):
        if not state.stages:
            state.bounds(lens)
        trials.append(dict(number=number, name=name, origin="structure", initial=lens.model_dump(mode="json"),
                           initial_plan=state.model_dump(mode="json")))
    scores, _ = evaluate_trials(trials, "结构对照")
    for trial in trials:
        if "error" in trial:
            raise ValueError(f"{trial['name']}优化失败。{trial['error']}")
    results = [t["result"] for t in trials]
    return ([(Lens.model_validate(r["candidate"]), Optimization.model_validate(r["candidate_plan"]))
             for r in results],
            dict(method=before.method, seed=before.seed, starts=before.starts, max_evaluations=before.max_evaluations,
                 search_rings=before.search_rings, scores=scores))


def structure_review(name, lens, spec):
    result = STRUCTURE_TOOLS[name][1](lens, spec)
    if name == "insert_element":
        result["element_kind"] = result.pop("kind")
    changed = Lens.model_validate(result.pop("candidate"))
    mapping = SurfaceMap(lens, result["surface_order"], result.get("space_order"))
    original = spec.context
    group = None
    if getattr(spec, "action", None) == "flip_element":
        group = ReverseRange(first=spec.first_surface, last=spec.last_surface)
    migration = mapping.migrate(changed, original, spec.assignments, reverse=group)
    context = migration.pop("context", None)
    result.update(migration, kind="structure_edit", operation=name, candidate_line=spec.line)
    if migration["conflicts"]:
        return dict(result, input_lens=lens.model_dump(), preview=changed.model_dump(), adopted=False, adoptable=False)
    updated = EditContext.model_validate(context)
    reference, baseline = lens, original.optimize
    plan = updated.optimize
    if spec.reoptimize:
        if plan:
            check_agent_plan(changed, plan, updated.requirements)
            check_agent_plan(lens, baseline, original.requirements)
        pair, search = _optimize_pair(lens, changed, baseline, plan)
        result["initial"] = {k: result.pop(k) for k in ("before", "after", "weighted_rms_um", "worst_rms_um",
                                                       "arrived", "launched", "thickness") if k in result}
        (reference, baseline), (changed, plan) = pair
        updated.optimize = plan
        validate_context(reference, original.model_copy(update={"optimize": baseline}))
        validate_context(changed, updated)
        result["search"] = search
        result["optimized_reference"] = dict(lens=reference.model_dump(), plan=baseline.model_dump())

    frequency = spec.frequency_lp_mm or (baseline and baseline.limits.frequency_lp_mm) or 50
    before = _report(reference, baseline, frequency, spec.grid)
    after = _report(changed, plan, frequency, spec.grid)
    result["comparison"] = dict(reference=before, changed=after, reoptimized=spec.reoptimize)
    result["adoptable"] = after["complete"] and not after["violations"]
    result["candidate_context"] = updated.model_dump(exclude={"optimize"}, exclude_none=True)
    if not result["adoptable"]:
        return dict(result, preview=changed.model_dump(), adopted=False)
    if spec.reoptimize:
        result["improved"] = before["complete"] and (bool(before["violations"]) or after["merit"] < before["merit"])
    result.update(candidate=changed.model_dump(), candidate_plan=plan.model_dump() if plan else None)
    return result
