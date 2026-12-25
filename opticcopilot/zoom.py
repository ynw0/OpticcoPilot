"""在指定机械位置之间扫描轴向变焦行程，保留无效位置。"""

from pydantic import Field

from .design import Configuration, Limits, Offset, _single_summary, manufacturing_lens, resolved_configurations
from .jobs import progress
from .model import Lens, Model, Positive, transfer_matrix


class ZoomSweep(Model):
    limits: Limits
    positions: list[str] | None = Field(default=None, min_length=2, max_length=31,
                                        description="位置名称按行程排序，省略使用基准及全部结构")
    intervals: int = Field(default=8, ge=2, le=100, description="每段等分数")
    rings: int = Field(default=8, ge=2, le=64)
    frequency_lp_mm: Positive = Field(default=50, description="全行程固定观测频率")
    min_clearance_mm: float = Field(default=0, ge=0)
    max_focus_error_mm: Positive | None = None


def _clearance(lens):
    # 计入像面。只比较相邻光学面共同的有效口径，轴上和孔径边界均采样。
    best = None
    for i, s in enumerate(lens.surfaces):
        if any(s.index(k) != 1 for k in range(len(lens.wavelengths))):
            continue
        after = lens.surfaces[i+1] if i+1 < len(lens.surfaces) else None
        radius = min(s.clear, after.clear) if after else s.clear
        for j in range(129):
            h = radius*j/128
            distance = s.gap + (after.sag(h) if after else 0) - s.sag(h)
            if best is None or distance < best["mm"]:
                best = dict(surface=i+1, height_mm=h, mm=distance)
    return best


def _position(lens, left, right, fraction):
    # 每个运动量独立线性插值，另一端未列出的量相对基准为零。
    first = {o.key: o for o in left.offsets}
    last = {o.key: o for o in right.offsets}
    offsets = []
    for key, o in (first | last).items():
        a = first[key].delta if key in first else 0
        b = last[key].delta if key in last else 0
        offsets.append(Offset(surface=o.surface, parameter="gap", group_end=o.group_end,
                              delta=(1-fraction)*a + fraction*b))
    aperture = None
    if left.aperture is not None or right.aperture is not None:
        if lens.aperture_type == "float_by_stop_size":
            raise ValueError("浮动光阑无法指定孔径值。")
        base = lens.epd or lens.aperture_value
        aperture = (1-fraction)*(left.aperture or base) + fraction*(right.aperture or base)
    return Configuration(name="行程", offsets=offsets, aperture=aperture).build(lens)


def _sample(lens, limits, spec, row):
    clearance = _clearance(lens)
    row.update(clearance=clearance, gaps_mm=[s.gap for s in lens.surfaces])
    if clearance["mm"] <= 0:
        row.update(state="invalid", error=f"S{clearance['surface']} 后的光学面相交。")
        return
    if clearance["mm"] < spec.min_clearance_mm:
        row["violations"].append(f"S{clearance['surface']} 后最小空气间隙不足")
    image_gap = lens.surfaces[-1].gap
    slope = 1/lens.object_distance_mm if lens.object_distance_mm else 0.0
    focus = []
    for i, wave in enumerate(lens.wavelengths):
        a, b, c, d = transfer_matrix(lens, i)
        u = c+d*slope
        if abs(u) < 1e-14:
            raise ValueError(f"{wave:g} nm 无有限近轴焦面。")
        dz = -(a+b*slope)/u - image_gap
        focus.append(dz)
        if spec.max_focus_error_mm is not None and abs(dz) > spec.max_focus_error_mm:
            row["violations"].append(f"{wave:g} nm 近轴焦面偏差超限")
    row.update(focus_error_mm=focus, worst_focus_mm=max(map(abs, focus)))
    report = _single_summary(lens, limits, spec.rings, observation=spec.frequency_lp_mm)
    row["violations"].extend(report["violations"])
    fields = []
    for line in report["lines"]:
        for f in line["fields"]:
            values = [next((sample["value"] for sample in f["mtf"][axis]["samples"]
                            if sample["frequency"] == spec.frequency_lp_mm), None) for axis in ("T", "S")]
            fields.append(dict(wavelength_nm=line["wavelength_nm"], field_deg=f["field_deg"],
                               efl_mm=line["efl_mm"], rms_um=f["rms_um"], arrived=f["arrived"],
                               launched=f["launched"], mtf_t=values[0], mtf_s=values[1]))
    mtf = [f[k] for f in fields for k in ("mtf_t", "mtf_s")]
    row.update(fields=fields, merit=report["merit"], worst_rms_um=max(f["rms_um"] for f in fields),
               min_ray_fraction=min(f["arrived"]/f["launched"] for f in fields),
               min_mtf=min(mtf) if None not in mtf else None)
    if row["min_mtf"] is None:
        raise ValueError("观测频率超出采样范围或缺少有效主光线。")
    row["state"] = "fail" if row["violations"] else "pass"


def zoom_sweep(lens: Lens, spec: ZoomSweep):
    base = manufacturing_lens(lens)
    configs = resolved_configurations(spec.limits.configurations)
    lookup = {"基准": Configuration(name="基准"), **{c.name.strip(): c for c in configs}}
    names = spec.positions or list(lookup)
    if len(names) < 2 or any(n not in lookup for n in names):
        raise ValueError("请选择至少两个已定义的变焦位置。")
    path = [lookup[n] for n in names]
    for c in path:
        if c.temperature_c is not None or c.object_distance_mm is not None:
            raise ValueError(f"结构 {c.name} 设置了温度或物距，机械变焦扫描要求沿用基准环境与物距。")
        for o in c.offsets:
            if o.parameter != "gap":
                raise ValueError(f"结构 {c.name} 的 S{o.surface} 改变了镜片参数，仅允许空气间隔或镜组平移。")
            if o.group_end is None:
                o.read(base)
                if any(base.surfaces[o.surface-1].index(i) != 1 for i in range(len(base.wavelengths))):
                    raise ValueError(f"结构 {c.name} 的 S{o.surface} 后不是空气间隔。")
    count = (len(names)-1)*spec.intervals+1
    rows = []
    for i in range(count):
        segment = min(i//spec.intervals, len(path)-2)
        fraction = (i-segment*spec.intervals)/spec.intervals
        left, right = path[segment:segment+2]
        endpoint = left if fraction == 0 else right if fraction == 1 else None
        progress(f"变焦行程 · {left.name} → {right.name}", i, count)
        row = dict(position=i/spec.intervals, segment=segment, fraction=fraction, violations=[])
        rows.append(row)
        try:
            current = endpoint.build(base) if endpoint else _position(base, left, right, fraction)
            # 切断光学求解后，仍须避免机械拾取无意中使镜片变形。
            for j, (s, original) in enumerate(zip(current.surfaces, base.surfaces, strict=True), 1):
                if s.radius != original.radius or s.clear != original.clear or (
                    s.gap != original.gap and any(s.index(k) != 1 for k in range(len(base.wavelengths)))
                ):
                    raise ValueError(f"联动改变了 S{j} 的半径、口径或实体厚度。")
        except (ValueError, ArithmeticError) as exc:
            row.update(state="invalid", error=str(exc)[:600])
            continue
        try:
            limits = endpoint.local_limits(spec.limits) if endpoint else spec.limits
            _sample(current, limits, spec, row)
        except (ValueError, ArithmeticError, RuntimeError) as exc:
            row.update(state="unknown", error=str(exc)[:600])
    counts = {key: sum(r["state"] == key for r in rows) for key in ("pass", "fail", "invalid", "unknown")}
    return dict(positions=names, frequency_lp_mm=spec.frequency_lp_mm, wavelengths_nm=base.wavelengths,
                intervals=spec.intervals, rings=spec.rings, samples=rows, counts=counts,
                all_sampled_pass=counts["pass"] == count)
