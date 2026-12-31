"""按独立物理量开放变量。模型玻璃只在中间求解中存在。"""

import numpy as np
from optiland.materials.abbe import AbbeMaterial

from .asphere_study import edge_variable
from .design import (MTF_METRICS, ROW_METRICS, WAVE_METRICS, Operand, Optimization,
                     Stages, Variable, optimize, summary)
from .jobs import progress
from .materials_catalog import C_LINE, D_LINE, F_LINE, GlassMatch, match_glasses
from .model import Lens, glass_indices

FDC = (F_LINE, D_LINE, C_LINE)


def _seed(lens, number):
    s = lens.surfaces[number-1]
    if lens.is_solved(number, "n") or s.is_mirror or s.is_coordinate_break:
        raise ValueError(f"S{number} 需要可独立更改的透射介质。")
    if isinstance(s.n, str):
        nf, nd, nc = glass_indices(s.n, FDC)
    elif isinstance(s.n, list):
        values = []
        for wave in FDC:
            i = int(np.argmin(abs(np.asarray(lens.wavelengths)-wave)))
            if abs(lens.wavelengths[i]-wave) > 0.1:
                raise ValueError(f"S{number} 数值玻璃缺少 F/d/C 谱线，请指定厂家玻璃。")
            values.append(s.index(i))
        nf, nd, nc = values
    else:
        raise ValueError(f"S{number} 需要厂家玻璃或 F/d/C 三色折射率，常数不能反推 Vd。")
    if nf <= nc or nd <= 1:
        raise ValueError(f"S{number} 无有效的正常色散。")
    return number, nd, (nd-1)/(nf-nc)


def _indices(nd, vd, waves):
    glass = AbbeMaterial(float(nd), float(vd), model="buchdahl")
    return np.asarray(glass.n(np.asarray(waves)/1000), dtype=float).ravel().tolist()


class GlassPlan(Optimization):
    seeds: list[tuple[int, float, float]]
    settings: Stages

    @property
    def variable_labels(self):
        return super().variable_labels + [f"S{i}.{k}" for i, *_ in self.seeds for k in ("nd", "Vd")]

    def bounds(self, lens):
        x, (lo, hi) = super().bounds(lens) if self.variables else ([], ([], []))
        initial = list(x)
        for i, nd, vd in self.seeds:
            for name, v, (a, b) in (("nd", nd, self.settings.nd_range), ("Vd", vd, self.settings.vd_range)):
                if not a <= v <= b or a >= b or (name == "nd" and a <= 1):
                    raise ValueError(f"S{i} 的 {name} 初值 {v:.7g} 需要有效的搜索区间。")
                initial.append(v)
                lo.append(a)
                hi.append(b)
        return np.array(initial), (lo, hi)

    def at_point(self, lens, point):
        n = len(self.variables)
        # 介质、几何量同时更新，再执行一次拾取、光学求解和几何检查。
        data = lens.model_dump()
        for var, v in zip(self.variables, point[:n], strict=True):
            data["surfaces"][var.surface-1][var.parameter] = float(v)
        for (i, *_), (nd, vd) in zip(self.seeds, np.reshape(point[n:], (-1, 2)), strict=True):
            data["surfaces"][i-1]["n"] = _indices(nd, vd, lens.wavelengths)
        return Lens.model_validate(data), self.limits


def _snap(model, targets, settings, limits):
    """按实际工作谱线与 F/d/C 预选，每个组合在镜头上实追迹。"""
    choices = {}
    for i, nd, vd in targets:
        spec = GlassMatch(surface=i, catalog=settings.catalog, limit=settings.neighbors)
        match = match_glasses(model, spec, reference=(FDC, _indices(nd, vd, FDC)))
        if not match["rows"]:
            raise ValueError(f"S{i} 无可吸附玻璃。{match['failure_examples'][:1]}")
        choices[i] = match["rows"]
    # 先整组落地，再逐片比较相邻实材。任何时候均用全实材评估组合。
    codes = {i: rows[0]["code"] for i, rows in choices.items()}
    trials = []
    best = None
    for i, rows in choices.items():
        for row in rows:
            if best and row["code"] == codes[i]:
                continue
            trial = dict(codes)
            trial[i] = row["code"]
            data = model.model_dump()
            for surface, code in trial.items():
                data["surfaces"][surface-1]["n"] = code
            progress("复算实玻璃", len(trials))
            item = dict(materials=trial, surface=i, delta_n_rms=row["delta_n_rms"])
            trials.append(item)
            try:
                real = Lens.model_validate(data)
                report = summary(real, limits)
            except (ValueError, ArithmeticError) as exc:
                item["error"] = str(exc)
                continue
            item.update(merit=report["merit"], violations=report["violations"])
            rank = (len(report["violations"]), report["merit"])
            if best is None or rank < best[0]:
                best = rank, real, report
                codes = trial
    if best is None:
        raise ValueError("实玻璃组合均无法追迹。" + trials[0]["error"])
    return best[1], best[2], trials


def _early_limits(plan):
    # 暂缓高成本频域及其组合行，完整评价表只在原始顺序下执行。
    excluded = MTF_METRICS | WAVE_METRICS | ROW_METRICS | {"STREHL", "WFE", "ZERN"}
    ops = [op for op in plan.limits.operands if op.metric not in excluded]
    if ops and not any(op.weight and op.metric in ("RMS", "RMSX", "RMSY") for op in ops):
        ops.append(Operand(metric="RMS", target=0, scale=plan.rms_scale_um))
    return plan.limits.model_copy(update=dict(operands=ops, min_mtf=None, frequency_lp_mm=None,
                                               max_rms_um=None, field_rms=[]))


def staged_optimize(lens, plan, *, record_trace):
    settings = plan.stages
    if plan.local_variables:
        raise ValueError("分阶段求解使用共享变量。结构独立增量请在完整优化中放开。")
    for numbers in (settings.glass_surfaces, settings.asphere_surfaces):
        if len(set(numbers)) != len(numbers) or any(not 1 <= i <= len(lens.surfaces) for i in numbers):
            raise ValueError("请核对分阶段面号，不能越界或在同组重复。")
    seeds = [_seed(lens, i) for i in settings.glass_surfaces]
    if seeds and len(lens.wavelengths) < 2:
        raise ValueError("单色不能分辨 nd 与 Vd，请至少设置两条工作谱线。")
    early = _early_limits(plan)
    original = summary(lens, plan.limits)
    work = lens
    log = []
    totals = dict(evaluations=0, invalid=0, verification_evaluations=0)
    # 有界 DLS 预热，最终阶段沿用用户指定的求解器、全部起点及完整评价表。
    def warm(title, variables, glass=False):
        nonlocal work
        dimension = len(variables) + (2*len(seeds) if glass else 0)
        if not dimension:
            return
        if dimension + 2 > plan.max_evaluations:
            raise ValueError(f"{title} 有 {dimension} 个变量，每阶段预算至少需要 {dimension+2}。")
        kwargs = dict(method="dls", starts=1, search_rings=plan.search_rings, max_evaluations=plan.max_evaluations,
                      variables=variables, limits=early, initial_damping=plan.initial_damping,
                      difference_step=plan.difference_step, rms_scale_um=plan.rms_scale_um)
        local = GlassPlan(**kwargs, settings=settings, seeds=seeds) if glass else Optimization(**kwargs)
        progress(title, len(log))
        base = work
        if glass:
            x, _ = local.bounds(base)
            base, _ = local.at_point(base, x)
        result = optimize(base, local, record_trace=glass)
        for k in totals:
            totals[k] += result[k]
        row = dict(stage=title, variables=local.variable_labels, evaluations=result["evaluations"],
                   before=result["before"]["merit"], after=result["after"]["merit"],
                   accepted=result["improved"], status=result["solver_status"])
        log.append(row)
        if glass:
            selected = next((p["values"] for p in result["trajectory"]["points"] if p.get("selected")), x)
            targets = [(i, float(nd), float(vd)) for (i, *_), (nd, vd) in
                       zip(seeds, np.reshape(selected[len(variables):], (-1, 2)), strict=True)]
            row["model_glass"] = [dict(surface=i, nd=nd, vd=vd) for i, nd, vd in targets]
            real, report, trials = _snap(Lens.model_validate(result["candidate"]), targets, settings, plan.limits)
            totals["verification_evaluations"] += len(trials)
            current = summary(work, plan.limits)
            accepted = not report["violations"] and (current["violations"] or report["merit"] < current["merit"])
            log.append(dict(stage="实玻璃吸附", before=current["merit"], after=report["merit"],
                            accepted=bool(accepted), evaluations=len(trials), trials=trials))
            if accepted:
                work = real
        elif result["improved"]:
            work = Lens.model_validate(result["candidate"])

    plan.check_variables(lens, require_bounds=True)
    first = [v for v in plan.variables if v.parameter in ("radius", "radius_x")
             or (v.parameter == "gap" and v.surface == len(lens.surfaces))]
    geometric = [v for v in plan.variables if not v.parameter.startswith("a")]
    warm("曲率与焦面", first)
    if seeds:
        warm("连续模型玻璃", geometric, True)
    if geometric != first or seeds:
        warm("间隔与实玻璃", geometric)
    variables = list(plan.variables)
    for order in range(4, 11, 2):
        if order <= settings.max_order:
            for i in settings.asphere_surfaces:
                surface = lens.surfaces[i-1]
                if surface.is_toroidal or surface.is_freeform or surface.is_coordinate_break:
                    raise ValueError(f"S{i} 自动升阶需要旋转对称面。")
                if not any(v.surface == i and v.parameter == f"a{order}" for v in variables):
                    variables.append(Variable(**edge_variable(surface, i, order, settings.edge_um)))
        active = [v for v in variables if v in geometric or int(v.parameter[1:]) <= order]
        if any(v.parameter == f"a{order}" for v in active):
            warm(f"放开至 A{order}", active)

    final = Optimization.model_validate(dict(plan.model_dump(), variables=variables, stages=None))
    if variables:
        result = optimize(work, final, record_trace=record_trace)
        for k in totals:
            result[k] += totals[k]
    elif seeds:
        after = summary(work, final.limits)
        result = dict(before=original, after=after, candidate=work.model_dump(), solver_violations=after["violations"],
                      method="dls", solver_status="实玻璃复核", converged=False, runs=[], variable_order=[],
                      selected_start=None, seed=plan.seed, search_rings=plan.search_rings, **totals)
    else:
        raise ValueError("请指定优化变量、模型玻璃面或非球面。")
    after = result["after"]
    accepted = not after["violations"] and (bool(original["violations"]) or after["merit"] < original["merit"])
    log.append(dict(stage="完整评价", before=original["merit"], after=after["merit"], accepted=accepted,
                    evaluations=result["evaluations"]-totals["evaluations"]))
    if not accepted:
        result.update(candidate=lens.model_dump(), after=original)
    result.update(before=original, feasible=not result["after"]["violations"], improved=accepted,
                  stages=log, candidate_plan=final.model_dump() if accepted and variables else None)
    return result
