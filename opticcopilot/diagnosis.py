"""按最差成像工况检查逐面贡献，用受限单变量试步区分相关性和实际收益。"""

from typing import Literal

import numpy as np
from pydantic import Field

from .aberrations import SingleRay, seidel_contributions, trace_path, yni_contributions
from .design import Optimization, Variable, field_label, summary
from .imaging import optic, polychromatic_field
from .jobs import progress
from .model import Lens, Model, Positive, field_identity, require_coaxial, require_transmissive
from .reporting import _mtf_at


class DiagnosticSettings(Model):
    rms_axis: Literal["radial", "x", "y"] | None = Field(
        default=None, description="几何 RMS 诊断方向，默认沿用方案 rms_axis。指定频率时改查双方向 FFT MTF。"
    )
    frequency_lp_mm: Positive | None = Field(
        default=None, description="省略时查所选方向的最大 RMS。指定频率时查 T、S 两方向的最低 FFT MTF。"
    )
    polychromatic: bool = Field(default=False, description="指定频率后设为 true，按多谱线复色 FFT MTF 诊断和试调。默认逐谱线。")
    rings: int | None = Field(default=None, ge=2, le=64, description="默认沿用方案复核环数")
    grid: Literal[64, 128, 256, 512] = 128
    probe_fraction: float = Field(default=0.01, ge=0, le=1, description="单侧试步占变量全区间的比例，0 仅诊断")


class Diagnosis(DiagnosticSettings):
    plan: Optimization = Field(default_factory=Optimization)


def _measure(lens, limits, spec, metric):
    frequency = spec.frequency_lp_mm
    direction = {"rms_x_um": "X", "rms_y_um": "Y"}.get(metric)
    result = summary(lens, limits, spec.rings, observation=frequency, grid=spec.grid)
    states = result.get("configurations") or [result]
    readings = []
    for state in states:
        if spec.polychromatic:
            name = state.get("name", "基准")
            for i in range(len(lens.fields)):
                field = polychromatic_field(lens, state["lines"], i, frequency)
                pair = {axis: item["value"] for axis, item in field["mtf"].items()}
                for axis, value in pair.items():
                    if value is None:
                        reason = field.get("error")
                        if not reason:
                            reading = field["mtf"][axis]
                            waves = " / ".join(f"{nm:g}" for nm in reading["limiting_wavelengths_nm"])
                            reason = f"{waves} nm 限制共同采样范围为 0–{reading['range_lp_mm'][1]:g} lp/mm"
                        raise ValueError(f"{name} · {field_label(field)} {axis}，复色 MTF 在 {frequency:g} lp/mm 缺测，{reason}")
                    readings.append(dict(configuration=name, **field_identity(field), axis=axis, value=value, **pair))
            continue
        for line in state["lines"]:
            for field in line["fields"]:
                condition = dict(configuration=state.get("name", "基准"), wavelength_nm=line["wavelength_nm"],
                                 **field_identity(field), arrived=field["arrived"], launched=field["launched"])
                if frequency is None:
                    readings.append(dict(condition, axis=direction, value=field[metric]))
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


def _rotational_evidence(lens, line, worst):
    angle = worst["field_deg"]
    # Optiland 用最大场归一化主光线。只更改分析场，不重解依赖原场点的镜头。
    seidel = not lens.has_2d_fields and lens.field_type == "angle" and angle >= 0
    field_lens = lens.model_copy(update={"fields": [0.0, angle] if angle else [0.0],
                                         "fields_x": None, "field_weights": None}) if seidel else lens
    system = optic(field_lens, line)
    data = dict(yni=yni_contributions(lens, line, system))
    try:
        if not seidel:
            raise ValueError("逐面三级像差诊断仅支持非负 Y 方向的一维角度场。")
        if not np.ravel(system.paraxial.marginal_ray()[1])[-1]:
            raise ValueError("像方近轴边缘光线平行于轴，三级像差系数无定义。")
        data["seidel"] = seidel_contributions(field_lens, system.aberrations.seidels_per_surface())
    except (ValueError, ArithmeticError) as exc:
        data["seidel_error"] = str(exc)
    return data


def _surface_evidence(lens, worst, lines):
    line = lens.wavelengths.index(worst["wavelength_nm"])
    if lens.has_toroid:
        # 从选中的结构、谱线、场号取同一次追迹的双轴数据，避免用单轴 YNI 和赛德尔项。
        result = lines[line]
        field = result["fields"][worst["field_number"]-1]
        data = dict(paraxial_axes=result.get("paraxial_axes"), paraxial_note=result["paraxial_note"],
                    spot={key: field[key] for key in ("rms_um", "rms_x_um", "rms_y_um")})
        pupil = [(0, 0), (-1, 0), (1, 0), (0, -1), (0, 1)]
    else:
        data = _rotational_evidence(lens, line, worst)
        pupil = [(side, 0) if worst["axis"] in ("S", "X") else (0, side) for side in (-1, 0, 1)]
    data["condition"] = dict(configuration=worst["configuration"], wavelength_nm=worst["wavelength_nm"],
                             aiming=lens.aiming, pupil_reference="per_wavelength", **field_identity(worst))
    data["rays"] = []
    system = optic(lens, line)
    for px, py in pupil:
        sample = dict(px=px, py=py)
        try:
            ray = trace_path(system, lens, SingleRay(line=line, field_number=worst["field_number"], px=px, py=py))
            sample.update(arrived=ray["arrived"], first_failed_surface=ray["first_failed_surface"], path=[
                dict(surface=p["surface"], xyz_mm=p["xyz_mm"] if p["passed"] else None,
                     incidence_deg=p["incidence_deg"], passed=p["passed"], error=p.get("error")) for p in ray["path"]
            ])
        except (ValueError, ArithmeticError) as exc:
            sample["error"] = str(exc)
        data["rays"].append(sample)
    return data


def _spectral_evidence(lens, lines, worst, frequency):
    i = worst["field_number"] - 1
    field = polychromatic_field(lens, lines, i, frequency, contributions=True)
    by_wave = []
    for line, source in zip(lines, field["sources"], strict=True):
        hit = line["fields"][i]
        source.update(arrived=hit["arrived"], launched=hit["launched"], rms_um=hit["rms_um"])
        by_wave.append(_surface_evidence(lens, dict(worst, wavelength_nm=line["wavelength_nm"]), lines))
    field["condition"] = dict(configuration=worst["configuration"], **field_identity(worst),
                              aiming=lens.aiming, polarization=lens.polarization, pupil_reference="per_wavelength",
                              frequency_lp_mm=frequency, axis=worst["axis"])
    field["by_wavelength"] = by_wave
    return field


def diagnose(lens: Lens, spec: Diagnosis):
    require_coaxial(lens, "同轴像差诊断与试步", allow_toroidal=True)
    require_transmissive(lens, "像差诊断与试步")
    if spec.polychromatic and (spec.frequency_lp_mm is None or len(lens.wavelengths) < 2):
        raise ValueError("复色 MTF 诊断需要至少两条谱线和正的空间频率 frequency_lp_mm。")
    plan = spec.plan
    progress("像质诊断 · 逐结构复核", 0)
    axis = spec.rms_axis or plan.limits.rms_axis
    metric = "rms_um" if axis == "radial" else f"rms_{axis}_um"
    if spec.frequency_lp_mm is not None:
        metric = "polychromatic_mtf" if spec.polychromatic else "mtf"
    base, readings, index = _measure(lens, plan.limits, spec, metric)
    worst = readings[index]
    state = next(s for s in base.get("configurations", [base]) if s.get("name", "基准") == worst["configuration"])
    problem = lens if worst["configuration"] == "基准" else Lens.model_validate(state["lens"])
    if spec.polychromatic:
        evidence = _spectral_evidence(problem, state["lines"], worst, spec.frequency_lp_mm)
    else:
        evidence = _surface_evidence(problem, worst, state["lines"])
    report = dict(kind="diagnose", lens_name=lens.name,
                  sampling={**spec.model_dump(exclude={"plan"}), "rings": base["rings"]},
                  min_ray_fraction=state["requirements"]["min_ray_fraction"],
                  metric=metric, worst=worst,
                  readings=readings, merit=base["merit"], violations=base["violations"],
                  evidence=evidence, trials=[], skipped=[], recommended=None)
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
                after, measured, new_index = _measure(candidate, limits, spec, metric)
            except (ValueError, ArithmeticError) as exc:
                trial["error"] = str(exc)
                continue
            original_case = measured[index]["value"]
            gain = sign * (measured[new_index]["value"] - worst["value"])
            trial.update(worst=measured[new_index], original_case_value=original_case,
                         slope=(original_case - worst["value"]) / trial["delta"],
                         gain=gain, merit=after["merit"], violations=after["violations"])
            if spec.polychromatic:
                trial["original_field"] = {axis: measured[index][axis] for axis in ("T", "S")}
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
