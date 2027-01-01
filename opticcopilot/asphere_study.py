"""同一基准上逐面转换偶次非球面，并在共同工况下独立求解和复核。"""

from typing import Annotated, Literal

import numpy as np
from pydantic import Field

from .candidate_study import evaluate_trials
from .design import Optimization
from .forbes import peak_departure
from .model import Lens, Model, Positive, Surface, require_coaxial, require_transmissive


class AsphereStudy(Model):
    surfaces: list[Annotated[int, Field(ge=1)]] = Field(min_length=1, description="逐面独立比较的面号，从 1 开始")
    max_order: Literal[4, 6, 8, 10] = Field(default=6, description="从 A4 到指定最高阶的全部偶次项")
    edge_um: Positive = Field(default=10, description="各项在输入净半口径处相对拟合初值的矢高变化上限 ±μm，非总量")
    plan: Optimization = Field(default_factory=Optimization, description="原结构及各单面方案共用的优化变量、约束与采样")


def _fit(surface, order):
    # Fit the polynomial departure only. On the unit disk the area measure is 2ρ dρ.
    # A squared tenth-order residual times ρ has degree ≤21, integrated exactly by 11 Gauss points.
    nodes, weights = np.polynomial.legendre.leggauss(11)
    rho = (nodes + 1) / 2
    weight = np.sqrt(weights * rho)
    powers = np.arange(3, 11)
    terms = np.arange(4, order + 1, 2)
    original = np.asarray(surface.asphere)
    retained = np.isin(powers, terms)
    fitted = np.where(retained, original, 0.)
    if np.any(original[~retained]):
        missing = (rho[:, None] * surface.clear) ** powers @ (original - fitted)
        basis = rho[:, None] ** terms
        correction = np.linalg.lstsq(weight[:, None] * basis, weight * missing, rcond=None)[0]
        fitted[retained] += correction / surface.clear**terms
    residual = (fitted - original) * surface.clear**powers * 1000
    error = np.polynomial.Polynomial([0., 0., 0., *residual])
    roots = error.deriv().roots()
    radii = np.array([0., 1., *(float(r.real) for r in roots if np.isreal(r) and 0 < r.real < 1)])
    peak = int(np.argmax(np.abs(error(radii))))
    return fitted, dict(clear_mm=surface.clear, rms_um=float(np.linalg.norm(weight * error(rho))),
                        max_abs_um=float(abs(error(radii[peak]))), peak_radius_mm=float(radii[peak] * surface.clear))


def edge_variable(surface, number, power, edge_um):
    n = (power-4)//2
    name = f"q{n}" if surface.is_q else f"a{power}"
    response = peak_departure(surface, n) if surface.is_q else surface.clear**power
    span = edge_um / 1000 / response
    center = getattr(surface, name)
    return dict(surface=number, parameter=name, lower=center-span, upper=center+span)


def _convert(lens, spec, number):
    if number > len(lens.surfaces):
        raise ValueError(f"S{number} 超出当前处方。")
    surface = lens.surfaces[number-1]
    if surface.is_q:
        raise ValueError(f"S{number} 是 Q 型面，请在分阶段优化中指定升阶面号。")
    previous = lens.surfaces[number-2] if number > 1 else None
    if all(surface.index(i) == (previous.index(i) if previous else 1) for i in range(len(lens.wavelengths))):
        raise ValueError(f"S{number} 在输入谱线下两侧折射率相同，未作为折射面优化。")
    keys = {f"a{i}" for i in range(3, 11)}
    for rule in lens.solves:
        if rule.surface == number and rule.parameter in keys:
            raise ValueError(f"S{number}.{rule.parameter} 已由求解控制。")
        if rule.kind == "pickup" and rule.source == number and (rule.source_parameter or rule.parameter) in keys:
            raise ValueError(f"S{rule.surface} 拾取了 S{number} 的高阶系数，不能独立转换。")
    params = [*spec.plan.variables, *(v for cfg in spec.plan.limits.configurations for v in cfg.offsets)]
    for v in params:
        if v.surface == number and v.parameter in keys:
            raise ValueError(f"S{number}.{v.parameter} 已在公共变量或结构增量中，不能覆盖原有设置。")

    fitted, fit = _fit(surface, spec.max_order)
    raw = lens.model_dump()
    target = raw["surfaces"][number-1]
    target.update({f"a{i}": float(v) for i, v in enumerate(fitted, 3)})
    converted = Lens.model_validate(raw)
    plan = spec.plan.model_dump()
    for power in range(4, spec.max_order+1, 2):
        plan["variables"].append(edge_variable(converted.surfaces[number-1], number, power, spec.edge_um))
    local = Optimization.model_validate(plan)
    local.check_variables(converted, require_bounds=True)
    return converted, local, fit


def _profile(original, converted, final):
    # Compare real vertex-referenced sags only over the common clear radius.
    heights = np.linspace(0, min(original.clear, converted.clear, final.clear), 129)

    def sag(surface):
        return np.array([surface.sag(float(h)) for h in heights])

    base = sag(original)
    change = (sag(final) - base) * 1000
    return dict(radius_mm=heights.tolist(), conversion_um=((sag(converted)-base)*1000).tolist(),
                final_um=change.tolist(), sampled_peak_um=float(np.max(np.abs(change))))


def asphere_study(lens: Lens, spec: AsphereStudy):
    require_coaxial(lens, "逐面非球面化")
    require_transmissive(lens, "逐面非球面化")
    plan = spec.plan
    if plan.limits.operands and not any(op.weight for op in plan.limits.operands):
        raise ValueError("评价表只有监视行，请先设置正权重目标。")
    plan.check_variables(lens, require_bounds=True)
    refine = bool(plan.variables or plan.local_variables or plan.stages)
    trials = [dict(number=1, name="原结构重优化" if refine else "原结构", origin="reference",
                   initial=lens.model_dump(mode="json"), initial_plan=plan.model_dump(mode="json"))]
    for number in dict.fromkeys(spec.surfaces):
        trial = dict(number=len(trials)+1, name=f"S{number}", surface=number, origin="asphere")
        trials.append(trial)
        try:
            start, local, fit = _convert(lens, spec, number)
            trial.update(initial=start.model_dump(mode="json"), initial_plan=local.model_dump(mode="json"), fit=fit)
        except (ValueError, ArithmeticError) as exc:
            trial["error"] = str(exc)

    scores, best = evaluate_trials(trials, "逐面非球面化")
    reference = scores[0]
    if reference["state"] != "error":
        result = trials[0]["result"]
        reference["input_rms_um"] = result.get("before", result["after"])["weighted_rms_um"]
    for trial, score in zip(trials[1:], scores[1:], strict=True):
        score["surface"] = trial["surface"]
        if "fit" in trial:
            score["fit"] = trial["fit"]
        if "error" in trial:
            continue
        i = trial["surface"] - 1
        result = trial["result"]
        final = Surface.model_validate(result["candidate"]["surfaces"][i])
        converted = Surface.model_validate(trial["initial"]["surfaces"][i])
        trial["profile"] = _profile(lens.surfaces[i], converted, final)
        trial["terms"] = [
            dict(order=k, original=a, fitted=b, optimized=c,
                 edge_change_um=(c-b) * lens.surfaces[i].clear**k * 1000)
            for k, (a, b, c) in enumerate(zip(lens.surfaces[i].asphere, converted.asphere, final.asphere, strict=True), 3)
            if a or b or c or (k % 2 == 0 and k <= spec.max_order)
        ]
        score.update(sampled_peak_um=trial["profile"]["sampled_peak_um"],
                     changed=final.asphere != lens.surfaces[i].asphere,
                     converted_rms_um=result["before"]["weighted_rms_um"],
                     coefficients={f"a{k}": getattr(final, f"a{k}") for k in range(4, spec.max_order+1, 2)})
        if reference["state"] != "error":
            score.update(delta_merit=score["merit"]-reference["merit"],
                         delta_rms_um=score["weighted_rms_um"]-reference["weighted_rms_um"],
                         conversion_delta_rms_um=score["converted_rms_um"]-reference["input_rms_um"])

    # Ties stay with the reference, which is ranked first. Never promote a result without its control.
    improved = best is not None and best != 1 and reference["state"] != "error" and scores[best-1]["changed"]
    data = dict(kind="asphere_study", max_order=spec.max_order, edge_um=spec.edge_um, reference_refined=refine,
                method=plan.method, starts=plan.starts, seed=plan.seed, max_evaluations=plan.max_evaluations,
                search_rings=plan.search_rings, rings=plan.limits.verification_rings, trials=trials, scores=scores,
                complete=all("error" not in t for t in trials), best_number=best, improved=improved)
    if improved:
        winner = trials[best-1]["result"]
        data.update(candidate=winner["candidate"], candidate_plan=winner["candidate_plan"])
    return data
