"""从当前镜头和明确指标追加可编辑的评价行，保留已有方案。"""

from typing import Literal

from pydantic import Field

from .design import MAX_OPERANDS, Operand, Optimization, Variable
from .merit_wizard import hard_conflicts
from .model import Lens, Model, Positive


class OptimizationTargets(Model):
    plan: Optimization = Field(
        default_factory=Optimization, description="保留现有变量、评价行、结构和采样"
    )
    objective: Literal["weighted_rms", "worst_rms", "none"] = "weighted_rms"
    weight: Positive = Field(default=1, description="新增 RMS 目标的总权重")
    scale_um: Positive | None = Field(
        default=None, description="光斑尺度，默认使用方案 rms_scale_um"
    )
    max_axis_rms_um: Positive | None = None
    min_center_mm: Positive | None = None
    min_edge_mm: Positive | None = None
    min_air_mm: Positive | None = Field(
        default=None, description="内部空气间隔的公共口径最小采样值，不含像距"
    )
    max_ttl_mm: Positive | None = None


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
            for field, f in zip(lens.fields, fields, strict=True):
                weight = spec.weight * (w / wave_sum) * (f / field_sum)
                if weight == 0:
                    raise ValueError("工况权重过小，无法保留正权重，请调整权重。")
                rows.append(
                    Operand(
                        metric="RMS",
                        wavelength_nm=wave,
                        field_deg=field,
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
        rows.append(
            Operand(
                metric="RMS",
                field_deg=0,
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

    glass, air = [], []
    for i, surface in enumerate(lens.surfaces[:-1], 1):
        if all(surface.index(k) == 1 for k in range(len(lens.wavelengths))):
            air.append(i)
        else:
            glass.append(i)
    for metric, target, faces, label in (
        ("GAP", spec.min_center_mm, glass, "镜片中心厚度"),
        ("EDGE", spec.min_edge_mm, glass, "镜片边厚"),
        ("MINGAP", spec.min_air_mm, air, "内部空气间隙"),
    ):
        if target is None:
            continue
        if not faces:
            raise ValueError(f"当前镜头没有可设置{label}的面。")
        for face in faces:
            rows.append(
                Operand(
                    metric=metric, surface=face, relation=">=", target=target, hard=True
                )
            )
    if not rows:
        raise ValueError("请选择像质目标或填写需要追加的约束。")
    count = len(previous) + len(rows)
    if count > MAX_OPERANDS:
        raise ValueError(
            f"已有 {len(previous)} 行，拟新增 {len(rows)} 行，合计超过 {MAX_OPERANDS} 行。未追加。"
        )
    if not any(op.weight and not op.hard for op in (*previous, *rows)):
        raise ValueError("追加后缺少正权重优化目标，请选择像质目标或先添加目标行。")
    data = plan.model_dump()
    data["limits"]["operands"].extend(rows)
    draft = Optimization.model_validate(data)
    draft.limits.check_configurations(lens)
    draft.check_variables(lens)
    conflicts = list(hard_conflicts(draft.limits.operands, draft.limits, lens))
    if conflicts:
        raise ValueError("、".join(conflicts))
    if not draft.variables and not draft.local_variables:
        notices.append("当前方案没有可调变量，可先评价，优化前请设置变量。")
    elif any(not isinstance(v, Variable) for v in draft.variables):
        notices.append("部分变量缺少上下限，优化前请补齐。")
    return {
        "plan": draft.model_dump(exclude_none=True),
        "surface_count": len(lens.surfaces),
        "existing_count": len(previous),
        "added_count": len(rows),
        "notices": notices,
    }
