"""顺序镜组沿光轴翻转。保留输入处方，使用 Optiland SurfaceGroup.flip 和原评价方案。"""

import math

import numpy as np
from pydantic import Field

from .assembly import glass_surfaces
from .design import Optimization, Variable, compare_fields, summary
from .engines import optiland_first_order
from .imaging import optic
from .jobs import check_cancelled, progress
from .model import Lens, Model, require_coaxial, require_transmissive

PARAXIAL_TOLERANCE_MM = 1e-8  # 与 README 六类镜头近轴对照采用相同的数值容差
SAG_SAMPLES = 17


class ReverseRange(Model):
    first: int = Field(ge=1, description="第一片的前面号，从 1 开始")
    last: int = Field(ge=2, description="最后一片的后面号，包含此面")

    def affected(self, number, parameter):
        return self.first <= number <= self.last and not (number == self.last and parameter == "gap")


class ReverseElements(ReverseRange):
    plan: Optimization = Field(default_factory=Optimization, description="当前工作方案，仅复核，不启动优化")


def reversed_plan(plan: Optimization, spec: ReverseRange):
    first, last = spec.first, spec.last
    plan = plan.model_copy(deep=True)
    for i, op in enumerate(plan.limits.operands, 1):
        if op.surface and spec.affected(op.surface, "gap" if op.metric == "GAP" else None):
            raise ValueError(f"评价第 {i} 行 {op.metric} 指定了翻转区域 S{op.surface}，请先确认并调整目标。")
    for state in plan.limits.configurations:
        for offset in state.offsets:
            if offset.group_end is None:
                conflict = spec.affected(offset.surface, offset.parameter)
            else:
                # 整段随刚性镜组移动时，组边界不变。
                conflict = first < offset.surface <= last or first <= offset.group_end < last
            if conflict:
                raise ValueError(f"结构「{state.name}」的 S{offset.surface} 增量或镜组边界位于翻转区域内。")
    if plan.stages:
        plan.stages.glass_surfaces = [first+last-i-1 if first <= i < last else i
                                      for i in plan.stages.glass_surfaces]
        plan.stages.asphere_surfaces = [first+last-i if first <= i <= last else i
                                         for i in plan.stages.asphere_surfaces]
    for v in plan.variables:
        if not spec.affected(v.surface, v.parameter):
            continue
        # 面参数随镜面移动，内部间隔随两面之间的介质层移动。
        v.surface = first + last - v.surface - int(v.parameter == "gap")
        if isinstance(v, Variable) and (v.parameter == "radius" or v.parameter.startswith(("a", "q"))):
            v.lower, v.upper = -v.upper, -v.lower
    return plan


def _flip(lens, first, last):
    group = optic(lens, 0).surfaces
    segment = [(s, s.material_pre) for s in group[first:last+1]]
    group.flip(first, last+1)  # Optiland 包含物面 0，右端不含。
    data = lens.model_dump()
    rows = []
    for i, (origin, medium) in enumerate(reversed(segment), first):
        old = first + last - i
        source = lens.surfaces[old-1]
        target = group[i]
        # 末面之后的空间仍属于原系统，内部介质与厚度来自原面的入射侧。
        space = last if i == last else old-1
        layer = lens.surfaces[space-1]
        if target is not origin or target.material_post is not medium or target.is_stop != source.stop:
            raise ValueError(f"S{old} → S{i} 面序、材料或光阑与 Optiland 翻转结果不符。")
        if not math.isclose(float(target.thickness), layer.gap, rel_tol=1e-12, abs_tol=1e-9):
            raise ValueError(f"S{i} 翻转后间隔与原 S{space} 不一致。")
        # 保留原始厚度精度、目录牌号和逐色数据，避免用单色折射率反推玻璃。
        row = source.model_dump()
        geo = target.geometry
        radius = float(geo.radius)
        row.update(radius=None if math.isinf(radius) else radius, n=layer.n, gap=layer.gap)
        row["layers"].reverse()  # 工作台膜层固定按入射侧至基底记录。
        if source.is_q:
            row.update({f"q{j}": -v for j, v in enumerate(source.q_coefficients)})
        if any(source.asphere):
            step = 1 if any(source.asphere[::2]) else 2
            for k in range(3 if step == 1 else 4, 11, step):
                row[f"a{k}"] = float(geo.coefficients[k//step-1])
        data["surfaces"][i-1] = row
        rows.append(dict(original=old, surface=i, space=space))
    result = Lens.model_validate(data)
    for row in rows:
        i, old = row["surface"], row["original"]
        original, actual = lens.surfaces[old-1], result.surfaces[i-1]
        layer = lens.surfaces[row["space"]-1]
        if any(actual.index(j) != layer.index(j) for j in range(len(lens.wavelengths))):
            raise ValueError(f"S{i} 翻转后的逐色折射率与原 S{row['space']} 不符。")
        heights = np.linspace(0, original.clear, SAG_SAMPLES)
        expected = np.array([-original.sag(h) for h in heights])
        engine = np.asarray(group[i].geometry.sag(0, heights))
        written = np.array([actual.sag(h) for h in heights])
        if not all(np.allclose(z, expected, rtol=1e-12, atol=1e-9) for z in (engine, written)):
            raise ValueError(f"S{old} → S{i} 翻转矢高核对未通过，请检查曲率和非球面系数。")
        row["max_sag_error_nm"] = float(np.max(np.abs([engine-expected, written-expected])) * 1e6)
    return result, rows


def _verified_summary(lens, limits, stage):
    report = summary(lens, limits)
    # 每个结构使用复算中实际生成的处方，包括物距、温压与镜组位移。
    for state in report.get("configurations", [report]):
        design = Lens.model_validate(state["lens"]) if "lens" in state else lens
        for index, line in enumerate(state["lines"]):
            check_cancelled()
            reference = optiland_first_order(design, index)
            for key, value in reference.items():
                if not math.isclose(line[key], value, rel_tol=0, abs_tol=PARAXIAL_TOLERANCE_MM):
                    raise ValueError(
                        f"{stage} · {state.get('name', '基准')} · {line['wavelength_nm']} nm 的 {key} "
                        f"未通过近轴核对，矩阵 {line[key]} mm，Optiland {value} mm。"
                    )
            line["optiland"] = reference
    return report


def flip_group(lens: Lens, spec: ReverseRange):
    require_coaxial(lens, "镜组翻转")
    require_transmissive(lens, "镜组翻转")
    first, last = spec.first, spec.last
    glass = glass_surfaces(lens)
    if not first < last <= len(lens.surfaces):
        raise ValueError(f"翻转至少需要两个光学面，首末面有效范围为 S1 至 S{len(lens.surfaces)}。")
    if first-1 in glass or first not in glass or last-1 not in glass or last in glass:
        raise ValueError("请选择完整镜片或镜组，首面前与末面后须为空气，不能在玻璃或胶合面处截断。")
    for rule in lens.solves:
        source = getattr(rule, "source", None)
        if (spec.affected(rule.surface, rule.parameter)
                or source and spec.affected(source, getattr(rule, "source_parameter", None) or rule.parameter)
                or rule.kind == "length" and (first < rule.start < last or first < rule.end < last)):
            raise ValueError(f"S{rule.surface}.{rule.parameter} 的 {rule.kind} 求解涉及翻转区域，请先调整求解。")
    return _flip(lens, first, last)


def reverse_elements(lens: Lens, spec: ReverseElements):
    first, last = spec.first, spec.last
    progress("Optiland 翻转与逐面核对", 0, 3)
    spec.plan.check_variables(lens)
    reversed_lens, mapping = flip_group(lens, spec)
    plan = reversed_plan(spec.plan, spec)
    plan.check_variables(reversed_lens)
    progress("复核原处方", 1, 3)
    before = _verified_summary(lens, spec.plan.limits, "翻转前")
    progress("复核翻转后的处方", 2, 3)
    after = _verified_summary(reversed_lens, plan.limits, "翻转后")
    comparison = compare_fields(before, after)
    comparison.pop("configurations")  # 完整逐工况结果已在 before / after 中。
    progress("镜组翻转复核完成", 3, 3)
    return dict(kind="reverse_elements", first=first, last=last, mapping=mapping,
                sag_samples=SAG_SAMPLES, paraxial_tolerance_mm=PARAXIAL_TOLERANCE_MM,
                input_lens=lens.model_dump(), reversed_lens=reversed_lens.model_dump(),
                reversed_plan=plan.model_dump(), before=before, after=after, **comparison)
