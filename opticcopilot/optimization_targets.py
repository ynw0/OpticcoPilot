"""从当前镜头和明确指标追加可编辑的评价行，保留已有方案。"""

from typing import Literal

from pydantic import Field

from .assembly import Blank, Bore, bore_section, glass_surfaces, spacer_section
from .design import MAX_OPERANDS, SIZE_METRICS, Operand, Optimization, Variable, _operand_report
from .merit_wizard import hard_conflicts
from .model import Lens, Model, Positive


class Spacer(Model):
    surface: int = Field(ge=1, description="前一片的后表面，下一面须为后一片的前表面")
    inner_radius_mm: Positive
    outer_radius_mm: Positive
    thickness_mm: Positive


class OptimizationTargets(Model):
    plan: Optimization = Field(
        default_factory=Optimization, description="保留现有变量、评价行、结构和采样"
    )
    objective: Literal["weighted_rms", "worst_rms", "none", "inspect"] = "weighted_rms"
    weight: Positive = Field(default=1, description="新增 RMS 目标的总权重")
    scale_um: Positive | None = Field(
        default=None, description="光斑尺度，默认使用方案 rms_scale_um"
    )
    max_axis_rms_um: Positive | None = None
    min_center_mm: Positive | None = None
    min_edge_mm: Positive | None = Field(default=None, description="公共通光半径处边厚下限")
    min_thickness_mm: Positive | None = Field(default=None, description="各玻璃层全径最小厚度下限")
    min_rim_mm: Positive | None = Field(default=None, description="各玻璃层边缘环带最小厚度下限")
    inner_radius_mm: float | None = Field(default=None, ge=0, description="环带内半径，留空按每片两面较小的通光半径")
    max_axial_span_mm: Positive | None = Field(default=None, description="所有实体镜片的轴向包络上限，不含像距")
    min_air_mm: Positive | None = Field(
        default=None, description="内部空气间隔的公共口径最小轴向距离，不含像距"
    )
    max_ttl_mm: Positive | None = None
    blanks: list[Blank] = Field(default_factory=list, max_length=99, description="镜片前面号和毛坯外径，沿用变焦行程格式")
    bores: list[Bore] = Field(default_factory=list, max_length=100, description="固定筒段，与每片登记毛坯配对检查")
    spacers: list[Spacer] = Field(default_factory=list, max_length=MAX_OPERANDS,
                                  description="同轴平隔圈，内外半径及要求厚度均用 mm")


def optimization_targets(lens: Lens, spec: OptimizationTargets):
    plan = spec.plan
    previous = plan.limits.operands
    rows = []
    notices = []
    scale = spec.scale_um or plan.rms_scale_um
    if spec.objective == "weighted_rms":
        waves = lens.wavelength_weights or [1] * len(lens.wavelengths)
        fields = lens.field_weights or [1] * len(lens.fields)
        wave_sum, field_sum = sum(waves), sum(fields)
        for wave, w in zip(lens.wavelengths, waves, strict=True):
            for number, f in enumerate(fields, 1):
                weight = spec.weight * (w / wave_sum) * (f / field_sum)
                if weight == 0:
                    raise ValueError("工况权重过小，无法保留正权重，请调整权重。")
                rows.append(
                    Operand(
                        metric="RMS",
                        wavelength_nm=wave,
                        field_number=number,
                        target=0,
                        weight=weight,
                        scale=scale,
                    )
                )
    elif spec.objective == "worst_rms":
        rows.append(Operand(metric="RMS", target=0, weight=0, scale=scale))
        rows.append(
            Operand(
                metric="MAX",
                row_a=len(previous) + 1,
                target=0,
                weight=spec.weight,
                scale=scale,
            )
        )
    if spec.max_axis_rms_um is not None:
        if (0., 0.) not in lens.field_points():
            raise ValueError("轴上 RMS 上限需要视场表中有 (0, 0) 场点。")
        rows.append(
            Operand(
                metric="RMS",
                field_number=lens.field_points().index((0., 0.))+1,
                relation="<=",
                target=spec.max_axis_rms_um,
                hard=True,
                scale=scale,
            )
        )
    if spec.max_ttl_mm is not None:
        rows.append(
            Operand(metric="TTL", relation="<=", target=spec.max_ttl_mm, hard=True)
        )

    if spec.max_axial_span_mm is not None:
        rows.append(Operand(metric="AXSPAN", relation="<=", target=spec.max_axial_span_mm, hard=True))
    if spec.inner_radius_mm is not None and spec.min_rim_mm is None:
        raise ValueError("指定环带内半径时请填写环带最小厚度。")
    glass = glass_surfaces(lens)
    air = [i for i in range(1, len(lens.surfaces)) if i not in glass]
    for metric, target, faces, label in (
        ("GAP", spec.min_center_mm, glass, "镜片中心厚度"),
        ("EDGE", spec.min_edge_mm, glass, "镜片边厚"),
        ("MINTH", spec.min_thickness_mm, glass, "全径最小厚度"),
        ("MINEDGE", spec.min_rim_mm, glass, "环带最小厚度"),
        ("MINGAP", spec.min_air_mm, air, "内部空气间隙"),
    ):
        if target is None:
            continue
        if not faces:
            raise ValueError(f"当前镜头没有可设置{label}的面。")
        for face in faces:
            rows.append(
                Operand(
                    metric=metric, surface=face, relation=">=", target=target, hard=True,
                    inner_radius_mm=spec.inner_radius_mm if metric == "MINEDGE" else None,
                )
            )
    for spacer in spec.spacers:
        rows.append(Operand(
            metric="SPACER", surface=spacer.surface, inner_radius_mm=spacer.inner_radius_mm,
            outer_radius_mm=spacer.outer_radius_mm, relation=">=", target=spacer.thickness_mm, hard=True,
        ))
    if bool(spec.blanks) != bool(spec.bores):
        raise ValueError("镜筒配合需要同时登记镜片外径和筒段。")
    if len({b.surface for b in spec.blanks}) != len(spec.blanks):
        raise ValueError("同一镜片只需登记一次毛坯外径。")
    if len(previous)+len(rows)+len(spec.blanks)*len(spec.bores) > MAX_OPERANDS and spec.bores:
        raise ValueError(f"每片毛坯与每个筒段各需一行。合计超过 {MAX_OPERANDS} 行，请减少配对数量。")
    for blank in spec.blanks:
        for bore in spec.bores:
            rows.append(Operand(
                metric="BOREGAP", surface=blank.surface, diameter_mm=blank.diameter_mm,
                start_mm=bore.start_mm, end_mm=bore.end_mm, inner_diameter_mm=bore.inner_diameter_mm,
                relation=">=", target=bore.radial_reserve_mm, hard=True,
            ))
    inspect = spec.objective == "inspect"
    if inspect and (rows or spec.scale_um is not None or spec.weight != 1):
        raise ValueError("复核已有尺寸只读取当前方案，请勿同时指定新增约束、权重或尺度。")
    if not inspect and not rows:
        raise ValueError("请选择像质目标或填写需要追加的约束。")
    count = len(previous) + len(rows)
    if count > MAX_OPERANDS:
        raise ValueError(
            f"已有 {len(previous)} 行，拟新增 {len(rows)} 行，合计超过 {MAX_OPERANDS} 行。未追加。"
        )
    if not inspect and not any(op.weight and not op.hard for op in (*previous, *rows)):
        raise ValueError("追加后缺少正权重优化目标，请选择像质目标或先添加目标行。")
    data = plan.model_dump()
    data["limits"]["operands"].extend(rows)
    draft = Optimization.model_validate(data)
    states = draft.limits.check_configurations(lens)
    draft.check_variables(lens)
    conflicts = list(hard_conflicts(draft.limits.operands, draft.limits, lens))
    if inspect:
        notices = conflicts
    elif conflicts:
        raise ValueError("、".join(conflicts))
    elif not draft.variables and not draft.local_variables:
        notices.append("当前方案没有可调变量，可先评价，优化前请设置变量。")
    elif any(not isinstance(v, Variable) for v in draft.variables):
        notices.append("部分变量缺少上下限，优化前请补齐。")
    # 只计算直接尺寸硬约束，无需追迹。复核已存表时保留原行号和结构范围。
    selected = enumerate(previous, 1) if inspect else enumerate(rows, len(previous) + 1)
    dimensions = {i: op for i, op in selected if op.hard and op.metric in SIZE_METRICS}
    preview = []
    for name, variant in states:
        active = {i: op for i, op in dimensions.items() if op.configuration in (None, name)}
        if not active:
            continue
        for row in _operand_report(variant, [], active, draft.limits.verification_rings):
            margin = None
            if row.get("applicable", True):
                margin = row["value"] - row["target"]
                if row["relation"] == "<=":
                    margin = -margin
            if row["metric"] == "SPACER" and row["relation"] == ">=" and row["target"] > 0:
                row["section_mm"] = spacer_section(variant, row, margin)
            if row["metric"] == "BOREGAP":
                row["section_mm"] = bore_section(variant, row)
            preview.append(dict(row, configuration=name, margin_mm=margin))
    return {
        "dimensions": preview,
        "plan": draft.model_dump(exclude_none=True),
        "surface_count": len(lens.surfaces),
        "existing_count": len(previous),
        "added_count": len(rows),
        "notices": notices,
    }
