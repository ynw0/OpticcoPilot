"""在指定机械位置之间扫描轴向变焦行程，保留无效位置。"""

from bisect import bisect_right
from math import ulp
from collections import deque
from typing import Literal

from pydantic import Field, model_validator

from .assembly import Blank, Bore, assembly_check, assembly_limits
from .cam import CamPath
from .design import Configuration, Limits, Parameter, _single_summary, manufacturing_lens, resolved_configurations
from .jobs import progress
from .model import Lens, Model, Positive, minimum_gap, require_coaxial, require_transmissive, transfer_matrix


class Refinement(Model):
    depth: int = Field(default=3, ge=1, le=10)
    extra_samples: int = Field(default=128, ge=1, le=4096)
    focus_mm: Positive = 0.01
    clearance_mm: Positive = 0.01
    rms_um: Positive = 1
    mtf: Positive = 0.02
    ray_fraction: Positive = 0.02


class ZoomSettings(Model):
    positions: list[str] | None = Field(default=None, min_length=2, max_length=31,
                                        description="位置名称按行程排序，省略使用基准及全部结构")
    intervals: int = Field(default=8, ge=2, le=100, description="每段等分数")
    rings: int = Field(default=8, ge=2, le=64)
    frequency_lp_mm: Positive = Field(default=50, description="全行程固定观测频率")
    min_clearance_mm: float = Field(default=0, ge=0)
    max_focus_error_mm: Positive | None = None

    interpolation: Literal["linear", "pchip", "smoothstep"] = "linear"
    angles_deg: list[float] | None = Field(default=None, min_length=2, max_length=31)
    compensation: Literal["off", "manual", "rms"] = "off"
    shifts_mm: list[float] | None = Field(default=None, min_length=2, max_length=31)
    stroke_mm: Positive | None = Field(default=None, description="自动补偿时像面允许的最大绝对位移")
    adaptive: Refinement | None = None
    blanks: list[Blank] = Field(default_factory=list, max_length=99)
    bores: list[Bore] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def validate_motion(self):
        if self.angles_deg is not None and any(b <= a for a, b in zip(self.angles_deg, self.angles_deg[1:])):
            raise ValueError("凸轮转角须按所选位置严格递增。")
        if (self.compensation == "manual") != (self.shifts_mm is not None):
            raise ValueError("仅手动补偿需要逐位置填写像面位移。")
        if (self.compensation == "rms") != (self.stroke_mm is not None):
            raise ValueError("仅实光线自动补偿需要指定正的像面行程上限。")
        if self.bores and not self.blanks:
            raise ValueError("设置镜筒时请同时填写镜片外径。")
        return self


class ZoomSweep(ZoomSettings):
    limits: Limits

    @model_validator(mode="after")
    def validate_path(self):
        count = len(self.positions) if self.positions else 1+len(self.limits.configurations)
        if self.interpolation == "pchip" and count < 3:
            raise ValueError("保形三次插值需要至少三个位置。两个位置可选平滑启停。")
        for values in (self.angles_deg, self.shifts_mm):
            if values is not None and len(values) != count:
                raise ValueError("凸轮转角、手动补偿量的数量须与所选位置数相同。")
        return self


def _clearance(lens):
    gaps = (minimum_gap(lens, i) for i, s in enumerate(lens.surfaces, 1)
            if all(s.index(k) == 1 for k in range(len(lens.wavelengths))))
    return min(gaps, key=lambda gap: gap["mm"])


def _sample(lens, limits, spec, row, configuration):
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
    report = _single_summary(lens, limits, spec.rings, observation=spec.frequency_lp_mm,
                             configuration=configuration)
    row["violations"].extend(report["violations"])
    fits = [r for r in report["operands"] if r["metric"] == "BOREGAP"]
    if fits:
        row["bore_fits"] = fits
        margins = [r["value"] - r["target"] for r in fits if r["applicable"] and r["hard"]]
        if margins:
            row["bore_margin_mm"] = min(margins)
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
               weighted_rms_um=report["weighted_rms_um"],
               min_mtf=min(mtf) if None not in mtf else None)
    if row["min_mtf"] is None:
        raise ValueError("观测频率超出采样范围或缺少有效主光线。")
    row["state"] = "fail" if row["violations"] else "pass"


def _refine_reasons(left, mid, right, cfg):
    samples = (left, mid, right)
    reasons = []
    if len({r["state"] for r in samples}) > 1:
        reasons.append("状态变化")
    if not all("fields" in r for r in samples):
        if any(r["state"] in ("unknown", "invalid") for r in samples):
            reasons.append("缺少有效数据")
        return reasons

    def check(label, values, threshold):
        for a, b, c in values:
            if None in (a, b, c) or abs(b-(a+c)/2) > threshold:
                reasons.append(label)
                return

    check("近轴焦面", zip(*(r["focus_error_mm"] for r in samples), strict=True), cfg.focus_mm)
    check("空气间隙", [tuple(r["clearance"]["mm"] for r in samples)], cfg.clearance_mm)
    if all("bore_margin_mm" in r for r in samples):
        check("筒段径向余量", [tuple(r["bore_margin_mm"] for r in samples)], cfg.clearance_mm)
    for key, metric in (("closest_pair", "mm"), ("barrel", "axial_margin_mm")):
        if all(r.get("assembly", {}).get(key) for r in samples):
            check("装配间隙", [tuple(r["assembly"][key][metric] for r in samples)], cfg.clearance_mm)
    for key, threshold in (("rms_um", cfg.rms_um), ("mtf_t", cfg.mtf), ("mtf_s", cfg.mtf)):
        check(key, (tuple(f[key] for f in fs) for fs in zip(*(r["fields"] for r in samples), strict=True)),
              threshold)
    check("通光", (tuple(f["arrived"]/f["launched"] for f in fs)
                  for fs in zip(*(r["fields"] for r in samples), strict=True)), cfg.ray_fraction)
    return reasons


def _refine(rows, evaluate, cfg):
    # 广度优先分配预算，使不同变焦段先获得同一级采样。
    axis = sorted(rows)
    queue = deque((lo, hi, 1) for lo, hi in zip(axis, axis[1:]))
    unresolved = []
    used = 0
    while queue:
        lo, hi, depth = queue.popleft()
        half = (lo+hi)/2
        if used >= cfg.extra_samples or not lo < half < hi:
            reason = "达到加点预算" if used >= cfg.extra_samples else "达到坐标精度"
            unresolved.append(dict(start=lo, end=hi, reasons=[reason]))
            continue
        used += 1
        progress("行程加密 · 第 %d 层" % depth, used, cfg.extra_samples)
        mid = evaluate(half, "adaptive")
        mid["depth"] = depth
        mid["reasons"] = reasons = _refine_reasons(rows[lo], mid, rows[hi], cfg)
        rows[half] = mid
        if reasons:
            if depth == cfg.depth:
                unresolved.append(dict(start=lo, end=hi, reasons=reasons))
            else:
                queue.extend(((lo, half, depth+1), (half, hi, depth+1)))
    return unresolved


def prepare_path(lens: Lens, spec: ZoomSweep):
    base = manufacturing_lens(lens)
    configs = resolved_configurations(spec.limits.configurations)
    lookup = {"基准": Configuration(name="基准"), **{c.name.strip(): c for c in configs}}
    names = spec.positions or list(lookup)
    if len(names) < 2 or any(n not in lookup for n in names):
        raise ValueError("请选择至少两个已定义的变焦位置。")
    path = [lookup[n] for n in names]
    for cfg in path:
        if cfg.temperature_c is not None or cfg.object_distance_mm is not None:
            raise ValueError(f"结构 {cfg.name} 设置了温度或物距，机械变焦扫描要求沿用基准环境与物距。")
        if cfg.aperture is not None and base.aperture_type == "float_by_stop_size":
            raise ValueError("浮动光阑无法指定孔径值。")
        for o in cfg.offsets:
            if o.parameter != "gap":
                raise ValueError(f"结构 {cfg.name} 的 S{o.surface} 改变了镜片参数，仅允许空气间隔或镜组平移。")
            for face in ((o.surface-1, o.group_end) if o.group_end else (o.surface,)):
                Parameter(surface=face, parameter="gap").read(base)
                if any(base.surfaces[face-1].index(i) != 1 for i in range(len(base.wavelengths))):
                    raise ValueError(f"结构 {cfg.name} 的 S{face} 后不是空气间隔。")
    if spec.compensation != "off" and base.is_solved(len(base.surfaces), "gap"):
        raise ValueError("末面间隔受机械规则控制，不能独立移动探测器。")
    assembly = assembly_limits(base, spec.blanks, spec.bores)
    return base, path, names, assembly


def zoom_sweep(lens: Lens, spec: ZoomSweep):
    require_coaxial(lens, "同轴变焦行程分析")
    require_transmissive(lens, "变焦行程与镜筒装配分析")
    base, path, names, assembly = prepare_path(lens, spec)
    cam = CamPath(base, path, spec)
    axis = cam.axis
    knots = dict(zip(axis, path, strict=True))

    def evaluate(t, source):
        segment = min(bisect_right(axis, t)-1, len(path)-2)
        fraction = (t-axis[segment])/(axis[segment+1]-axis[segment])
        endpoint = knots.get(t)
        shift = cam.nodes[axis.index(t)]["shift_mm"] if endpoint else float(cam.detector(t))
        row = dict(position=segment+fraction, drive=t, segment=segment, fraction=fraction, violations=[],
                   source=source, shift_mm=shift, shift_slope=float(cam.detector(t, 1)))
        try:
            current = cam.geometry(t, endpoint)
            for j, (s, original) in enumerate(zip(current.surfaces, base.surfaces, strict=True), 1):
                if s.radius != original.radius or s.clear != original.clear or (
                    s.gap != original.gap and any(s.index(k) != 1 for k in range(len(base.wavelengths)))
                ):
                    raise ValueError(f"联动改变了 S{j} 的半径、口径或实体厚度。")
            # 探测器在机械组装完成后独立移动，避免移动探测器反过来改变镜片。
            if shift:
                data = current.model_dump(exclude={"solves"})
                data["surfaces"][-1]["gap"] += shift
                current = Lens.model_validate(data)
            z = [0.0]
            for s in current.surfaces:
                z.append(z[-1]+s.gap)
            row["vertices_mm"] = z
            if spec.blanks:
                row["assembly"] = assembly_check(z, assembly, spec.min_clearance_mm)
                row["violations"].extend(row["assembly"]["violations"])
        except (ValueError, ArithmeticError) as exc:
            row.update(state="invalid", error=str(exc)[:600])
            return row
        try:
            limits = endpoint.local_limits(spec.limits) if endpoint else spec.limits
            # 插值位置仅使用适用于全部结构的评价行。
            _sample(current, limits, spec, row, endpoint.name.strip() if endpoint else None)
        except (ValueError, ArithmeticError, RuntimeError) as exc:
            row.update(state="unknown", error=str(exc)[:600])
        return row

    points = {t: "node" for t in axis}
    for lo, hi in zip(axis, axis[1:]):
        for i in range(1, spec.intervals):
            points.setdefault(lo+(hi-lo)*i/spec.intervals, "uniform")
    # 三次多项式求根可能在已有节点附近产生只差末位的重复位置。
    grid = sorted(points)
    previous = grid[0]
    for t in sorted(cam.critical(assembly)):
        index = bisect_right(grid, t)
        if min(t-previous, t-grid[index-1], grid[index]-t) > 16*ulp(max(1.0, abs(t))):
            points[t] = "critical"
            previous = t
    rows = {}
    for i, t in enumerate(sorted(points)):
        progress("变焦行程 · 逐位置追迹", i, len(points))
        rows[t] = evaluate(t, points[t])
    unresolved = _refine(rows, evaluate, spec.adaptive) if spec.adaptive else []
    samples = [rows[t] for t in sorted(rows)]
    counts = {key: sum(r["state"] == key for r in samples) for key in ("pass", "fail", "invalid", "unknown")}
    extrema = {}
    for key, pick in (("worst_focus_mm", max), ("worst_rms_um", max), ("min_ray_fraction", min),
                      ("min_mtf", min), ("min_clearance_mm", min), ("bore_margin_mm", min)):
        def metric(r):
            return r.get("clearance", {}).get("mm") if key == "min_clearance_mm" else r.get(key)
        best = pick((r for r in samples if metric(r) is not None), key=metric, default=None)
        if best:
            extrema[key] = dict(drive=best["drive"], value=metric(best))
    return dict(positions=names, extrema=extrema, frequency_lp_mm=spec.frequency_lp_mm, wavelengths_nm=base.wavelengths,
                intervals=spec.intervals, rings=spec.rings, samples=samples, counts=counts,
                drive_unit="deg" if spec.angles_deg else "index", interpolation=spec.interpolation,
                compensation=spec.compensation, nodes=cam.nodes, unresolved=unresolved,
                assembly_surfaces=[b.surface for b in spec.blanks], bore_count=len(spec.bores),
                radial_fits=[dict(surface=b.surface, bore=i, gap_mm=(tube.inner_diameter_mm-b.diameter_mm)/2,
                                  reserve_mm=tube.radial_reserve_mm)
                             for b in spec.blanks for i, tube in enumerate(spec.bores, 1)],
                all_sampled_pass=counts["pass"] == len(samples), refinement_complete=not unresolved)
