"""按最差成像工况检查逐面贡献，用受限单变量试步区分相关性和实际收益。"""

from typing import Literal

import numpy as np
from pydantic import Field

from .aberrations import SingleRay, seidel_contributions, single_ray, yni_contributions
from .design import Optimization, Variable, field_label, summary
from .imaging import optic
from .jobs import progress
from .model import Lens, Model, Positive, field_identity, require_coaxial, require_transmissive
from .reporting import _mtf_at


class DiagnosticSettings(Model):
    frequency_lp_mm: Positive | None = Field(
        default=None, description="省略时查最大 RMS 半径。指定频率时查子午和弧矢方向的最低 FFT MTF。"
    )
    rings: int | None = Field(default=None, ge=2, le=64, description="默认沿用方案复核环数")
    grid: Literal[64, 128, 256, 512] = 128
    probe_fraction: float = Field(default=0.01, ge=0, le=1, description="单侧试步占变量全区间的比例，0 仅诊断")


class Diagnosis(DiagnosticSettings):
    plan: Optimization = Field(default_factory=Optimization)


def _measure(lens, limits, spec):
    frequency = spec.frequency_lp_mm
    result = summary(lens, limits, spec.rings, observation=frequency, grid=spec.grid)
    states = result.get("configurations") or [result]
    readings = []
    for state in states:
        for line in state["lines"]:
            for field in line["fields"]:
                condition = dict(configuration=state.get("name", "基准"), wavelength_nm=line["wavelength_nm"],
                                 **field_identity(field), arrived=field["arrived"], launched=field["launched"])
                if frequency is None:
                    readings.append(dict(condition, axis=None, value=field["rms_um"]))
                else:
                    for axis in ("T", "S"):
                        reading = field["mtf"][axis]
                        value = _mtf_at(reading, frequency)
                        if value is None:
                            reason = "主光线未通过" if field["chief"] is None else f"采样范围 {reading['range_lp_mm']} lp/mm"
                            raise ValueError(f"{condition['configuration']} · {line['wavelength_nm']:g} nm · "
                                             f"{field_label(field)} {axis}，{frequency:g} lp/mm 缺测，{reason}。")
                        readings.append(dict(condition, axis=axis, value=value))
    # 配置、谱线、场点、方向的顺序对所有试步固定。保留原最差点和试步后重新选出的最差点。
    index = (max if frequency is None else min)(range(len(readings)), key=lambda j: readings[j]["value"])
    return result, readings, index


def _surface_evidence(lens, worst):
    line = lens.wavelengths.index(worst["wavelength_nm"])
    angle = worst["field_deg"]
    # Optiland 用最大场归一化主光线。只更改分析场，不重解依赖原场点的镜头。
    seidel = not lens.has_2d_fields and lens.field_type == "angle" and angle >= 0
    field_lens = lens.model_copy(update={"fields": [0.0, angle] if angle else [0.0],
                                         "fields_x": None, "field_weights": None}) if seidel else lens
    system = optic(field_lens, line)
    condition = dict(configuration=worst["configuration"], wavelength_nm=worst["wavelength_nm"],
                     aiming=lens.aiming, pupil_reference="per_wavelength",
                     **field_identity(worst))
    data = dict(condition=condition, yni=yni_contributions(lens, line, system), rays=[])
    try:
        if not seidel:
            raise ValueError("逐面三级像差诊断仅支持非负 Y 方向的一维角度场。")
        if not np.ravel(system.paraxial.marginal_ray()[1])[-1]:
            raise ValueError("像方近轴边缘光线平行于轴，三级像差系数无定义。")
        data["seidel"] = seidel_contributions(field_lens, system.aberrations.seidels_per_surface())
    except (ValueError, ArithmeticError) as exc:
        data["seidel_error"] = str(exc)
    # 在实际问题场上追迹中心瞳及两侧边缘。保留首个被截面，避免把截光坐标当作像面落点。
    for side in (-1, 0, 1):
        px, py = (side, 0) if worst["axis"] == "S" else (0, side)
        sample = dict(px=px, py=py)
        try:
            ray = single_ray(lens, SingleRay(line=line, field_number=worst["field_number"], px=px, py=py))
            sample.update(arrived=ray["arrived"], first_failed_surface=ray["first_failed_surface"], path=[
                dict(surface=p["surface"], xyz_mm=p["xyz_mm"] if p["passed"] else None,
                     incidence_deg=p["incidence_deg"], passed=p["passed"], error=p.get("error")) for p in ray["path"]
            ])
        except (ValueError, ArithmeticError) as exc:
            sample["error"] = str(exc)
        data["rays"].append(sample)
    return data


def diagnose(lens: Lens, spec: Diagnosis):
    require_coaxial(lens, "同轴像差诊断与试步")
    require_transmissive(lens, "像差诊断与试步")
    plan = spec.plan
    progress("像质诊断 · 逐结构复核", 0)
    base, readings, index = _measure(lens, plan.limits, spec)
    worst = readings[index]
    problem = lens
    if worst["configuration"] != "基准":
        state = next(s for s in base["configurations"] if s["name"] == worst["configuration"])
        problem = Lens.model_validate(state["lens"])
    report = dict(kind="diagnose", lens_name=lens.name,
                  sampling={**spec.model_dump(exclude={"plan"}), "rings": base["rings"]},
                  min_ray_fraction=plan.limits.min_ray_fraction,
                  metric="rms_um" if spec.frequency_lp_mm is None else "mtf", worst=worst,
                  readings=readings, merit=base["merit"], violations=base["violations"],
                  evidence=_surface_evidence(problem, worst), trials=[], skipped=[], recommended=None)
    if not spec.probe_fraction or not (plan.variables or plan.local_variables):
        progress("像质诊断 · 完成", 1, 1)
        return report

    # 未设界的 ZMX 变量原样保留，绝不猜测可修改区间。
    shared = plan.check_variables(lens)
    local = plan.local_variables
    x = [*shared, *(p.delta for _, p in local)]
    parameters = [(None, p) for p in plan.variables] + [(c.name, p) for c, p in local]
    sign = -1 if spec.frequency_lp_mm is None else 1
    for i, (name, parameter) in enumerate(parameters):
        progress("像质诊断 · 试调变量", i, len(parameters))
        variable = dict(configuration=name, surface=parameter.surface, parameter=parameter.parameter,
                        group_end=getattr(parameter, "group_end", None), original=float(x[i]))
        if name is None and not isinstance(parameter, Variable):
            report["skipped"].append(dict(variable, reason="未设置变量上下限"))
            continue
        lo, hi = parameter.lower, parameter.upper
        step = (hi - lo) * spec.probe_fraction
        for value in (max(lo, x[i] - step), min(hi, x[i] + step)):
            if value == x[i]:
                continue
            progress(f"像质诊断 · S{parameter.surface} {parameter.parameter} 试调", i, len(parameters))
            trial = dict(variable, value=float(value), delta=float(value - x[i]))
            report["trials"].append(trial)
            point = x.copy()
            point[i] = value
            try:
                candidate, limits = plan.at_point(lens, point)
                after, measured, new_index = _measure(candidate, limits, spec)
            except (ValueError, ArithmeticError) as exc:
                trial["error"] = str(exc)
                continue
            original_case = measured[index]["value"]
            gain = sign * (measured[new_index]["value"] - worst["value"])
            trial.update(worst=measured[new_index], original_case_value=original_case,
                         slope=(original_case - worst["value"]) / trial["delta"],
                         gain=gain, merit=after["merit"], violations=after["violations"])
            if gain > 0 and not after["violations"] and after["merit"] <= base["merit"]:
                best = report["recommended"]
                if best is None or gain > report["trials"][best]["gain"]:
                    report["recommended"] = len(report["trials"]) - 1
                    # 嵌套保存备选，避免触发澄光自动切换工作版本。
                    report["suggestion"] = dict(
                        lens=candidate.model_dump(mode="json"),
                        plan=plan.model_copy(update={"limits": limits}).model_dump(mode="json"),
                    )
    if report["recommended"] is not None:
        report["source"] = dict(lens=lens.model_dump(mode="json"), plan=plan.model_dump(mode="json"))
    progress("像质诊断 · 完成", len(parameters), len(parameters))
    return report
