"""顺序镜头建模与结构调整。

为“一句话生成光学系统”及迭代设计提供确定性、可追溯的几何操作：
- scale_lens: 整体按比例或目标焦距缩放到目标 EFL / F/# / 视场 / 波长
- split_element: 按薄透镜光焦度初值将单片拆分为空气间隔双片或双胶合镜组
- insert_element: 在指定气隙插入单片、双胶合或保护窗
- edit_surface_ops: 翻转镜组、移动/插入光阑、开关非球面项、删除元件
- quick_focus: 近轴共轭或多色全视场加权 RMS 有界对焦
- heal_geometry: 自动修复负/过薄厚度与截光口径并可选重对焦
"""

from __future__ import annotations

import math
from typing import Any, Literal

import numpy as np
from pydantic import Field

from .imaging import AutoAperture, compute_apertures, optic, trace
from .model import Lens, Model, Positive, Surface, glass_indices
from .reverse_elements import ReverseRange, flip_group

_ASPHERE_FIELDS: tuple[tuple[str, int], ...] = (
    ("a2", 2),
    ("a3", 3),
    ("a4", 4),
    ("a5", 5),
    ("a6", 6),
    ("a7", 7),
    ("a8", 8),
    ("a9", 9),
    ("a10", 10),
    ("a12", 12),
    ("a14", 14),
)


def _rebuild(lens: Lens, **updates: Any) -> Lens:
    data = lens.model_dump()
    for k, v in updates.items():
        if k == "surfaces":
            data[k] = [s.model_dump() if isinstance(s, Surface) else s for s in v]
        else:
            data[k] = v
    return Lens.model_validate(data)


def _edit_surfaces(lens: Lens, surfaces: list[Surface], after: int, removed: int = 0) -> Lens:
    """按保留下来的原面重排引用。after 是编辑区前的原面数，像面跟随末面。"""
    delta = len(surfaces) - len(lens.surfaces)

    def mapped(number):
        if number <= after:
            return number
        if number <= after + removed:
            raise ValueError(f"删除范围内的 S{number} 仍被求解或坐标返回引用，请先调整引用。")
        return number + delta

    solves = []
    for rule in lens.solves:
        row = rule.model_dump()
        if rule.kind in ("paraxial_focus", "ray_height"):
            row["surface"] = len(surfaces)
        else:
            for key in ("surface", "source", "start", "end"):
                if key in row:
                    row[key] = mapped(row[key])
            i = rule.surface
            if rule.kind == "edge" and mapped(i + 1) != row["surface"] + 1:
                raise ValueError(f"S{i} 的边厚求解需要保留原相邻面 S{i+1}。")
            if rule.kind == "power" and rule.scope == "element" and mapped(i - 1) != row["surface"] - 1:
                raise ValueError(f"S{i} 的双面光焦度求解需要保留原前面 S{i-1}。")
            if rule.kind == "pickup" and (
                (i == after and rule.parameter == "gap")
                or (rule.source == after and (rule.source_parameter or rule.parameter) == "gap")
            ):
                raise ValueError(f"S{after} 后的间隔将改变，请先调整 S{i} 的间隔拾取。")
        solves.append(row)

    remapped = [s if s.return_surface is None else s.model_copy(update={"return_surface": mapped(s.return_surface)})
                for s in surfaces]
    return _rebuild(lens, surfaces=remapped, solves=solves)


def _sphere_sag(r: float | None, h: float) -> float:
    if r is None or abs(r) < 1e-9:
        return 0.0
    c = 1.0 / float(r)
    disc = 1.0 - (c * h) ** 2
    if disc <= 0.0:
        return math.copysign(abs(r), r)
    return (c * h * h) / (1.0 + math.sqrt(disc))


def _safe_thickness(r1: float | None, r2: float | None, clear: float, base_t: float, min_edge: float = 1.5) -> float:
    h = min(float(clear), 0.95 * min((abs(r) for r in (r1, r2) if r is not None), default=float(clear)))
    need = _sphere_sag(r1, h) - _sphere_sag(r2, h) + min_edge
    return max(float(base_t), round(need, 3))


def _is_air(n: Any) -> bool:
    if isinstance(n, (int, float)):
        return abs(float(n) - 1.0) < 1e-6
    return False


def _is_mirror(n: Any) -> bool:
    return n == "mirror"


def _glass_index(lens: Lens, material: str | float, line: int) -> float:
    env = lens.environment
    n = material
    if isinstance(material, str):
        n = glass_indices(material, tuple(lens.wavelengths), env.temperature_c if env else None,
                          env.pressure_atm if env else 1.0)[line]
    if n <= 1:
        raise ValueError("薄透镜初始光焦度分配要求玻璃折射率大于 1。")
    return n


def _paraxial_summary(lens: Lens, line: int = 0) -> dict[str, Any]:
    o = optic(lens, line)
    efl = float(np.asarray(o.paraxial.f2()).item())
    delta_f2 = float(np.asarray(o.paraxial.F2()).item())
    bfl = (float(lens.surfaces[-1].gap) + delta_f2) if lens.surfaces else delta_f2
    epd = float(np.asarray(o.paraxial.EPD()).item())
    fno = float(np.asarray(o.paraxial.FNO()).item())
    ttl = sum(s.gap for s in lens.surfaces)
    return {
        "efl_mm": round(efl, 6) if math.isfinite(efl) else None,
        "bfl_mm": round(bfl, 6) if math.isfinite(bfl) else None,
        "epd_mm": round(epd, 6) if math.isfinite(epd) else None,
        "fno": round(fno, 6) if math.isfinite(fno) else None,
        "ttl_mm": round(ttl, 6),
        "surfaces": len(lens.surfaces),
    }


def _weighted_rms_um(lens: Lens, rings: int = 8, *, lines=None) -> tuple[float, float, int, int]:
    """返回 (多色加权 RMS μm, 最差视场 RMS μm, 到达光线数, 发射光线数)。"""
    if lines is None:
        lines = trace(lens, rings=rings)
    w_cfg = lens.wavelength_weights or [1.0] * len(lens.wavelengths)
    f_cfg = lens.field_weights or [1.0] * len(lens.fields)
    total_w = 0.0
    acc = 0.0
    worst = 0.0
    arrived = 0
    launched = 0
    for wi, line_res in enumerate(lines):
        ww = float(w_cfg[wi]) if wi < len(w_cfg) else 1.0
        for fi, fld in enumerate(line_res.get("fields", [])):
            arrived += int(fld.get("arrived", 0))
            launched += int(fld.get("launched", 0))
            rms = fld.get("rms_um")
            if rms is None or not math.isfinite(rms):
                acc = worst = math.inf
                continue
            fw = float(f_cfg[fi]) if fi < len(f_cfg) else 1.0
            w = max(0.0, ww * fw)
            acc += w * float(rms) * float(rms)
            total_w += w
            worst = max(worst, float(rms))
    if total_w <= 0:
        return math.inf, math.inf, arrived, launched
    return math.sqrt(acc / total_w), worst, arrived, launched


def _apply_auto_apertures(lens: Lens, margin_pct: float = 5.0, rings: int = 8) -> Lens:
    spec = AutoAperture(rings=rings, clear_margin_pct=margin_pct, scope="all_non_stop", update_mech=True)
    return Lens.model_validate(compute_apertures(lens, spec)["lens"])


def _set_paraxial_focus(lens: Lens, line: int = 0) -> Lens:
    from .model import ParaxialFocus
    from .optical_solves import solve_image

    if lens.is_solved(len(lens.surfaces), "gap"):
        return lens  # 结构编辑已经重算像距求解，独立调焦由 quick_focus 检查。
    if line >= len(lens.wavelengths):
        raise ValueError("调焦参考谱线超出波长表。")
    rule = ParaxialFocus(kind="paraxial_focus", surface=len(lens.surfaces), wavelength_nm=lens.wavelengths[line])
    return _rebuild(lens, surfaces=[*lens.surfaces[:-1], solve_image(lens, rule)])


class ScaleLens(Model):
    factor: float | None = Field(default=None, gt=0.0, description="直接几何缩放比例，与 target_efl_mm 二选一")
    target_efl_mm: float | None = Field(default=None, description="目标近轴有效焦距 mm，自动按当前 EFL 计算缩放比例")
    epd_mm: float | None = Field(default=None, gt=0.0, description="缩放后改设入瞳直径 mm")
    target_fno: float | None = Field(default=None, gt=0.0, description="按目标焦距与目标 F/# 自动设置入瞳直径")
    wavelengths_nm: list[float] | None = Field(default=None, min_length=1, description="可选：同步替换波长表 nm")
    wavelength_weights: list[float] | None = Field(default=None, description="可选：同步替换波长权重")
    fields: list[float] | None = Field(default=None, min_length=1, description="可选：同步替换 Y 视场列表")
    fields_x: list[float] | None = Field(default=None, description="可选：同步替换 X 视场列表")
    refocus: bool = Field(default=False, description="缩放后是否按当前物距近轴对焦")
    line: int = Field(default=0, ge=0, description="计算近轴焦距的参考谱线索引")
    sensor_mm: tuple[Positive, Positive] | None = Field(default=None, description="有效靶面宽、高 mm")
    diagonal_fov_deg: float | None = Field(default=None, gt=0, lt=180, description="对角全视场 °，直线投影")
    preserve: Literal["none", "bfl", "ttl"] = "none"
    min_edge_mm: float = Field(default=0., ge=0)
    min_ray_fraction: float = Field(default=0., ge=0, le=1)
    rings: int = Field(default=8, ge=2, le=64)


def _retarget_focus(lens, line, efl, back):
    """只改首尾折射面光焦度。平窗、光阑等前后空气段单独计入。"""
    from .model import _matrix, first_order

    surfaces = list(lens.surfaces)
    indices = [1., *(s.index(line) for s in surfaces)]
    faces = [i for i in range(len(surfaces)) if indices[i] != indices[i+1]]
    if len(faces) < 2 or indices[-1] != 1 or back <= 0:
        raise ValueError("定向缩放需要两个不同的折射面、空气像方及正后焦距。")
    first, last = faces[0], faces[-1]
    a, b, c, d = _matrix(surfaces[first:last+1], line)
    tail = sum(s.gap for s in surfaces[last:-1])
    target_a = (back + tail)/efl
    if abs(b) < 1e-12 or abs(target_a) < 1e-12:
        raise ValueError("首末折射面无法独立控制焦距和后焦距。")
    delta1 = (a-target_a)/b
    delta2 = (c-d*delta1+1/efl)/target_a
    changes = []
    for i, delta in ((first, delta1), (last, delta2)):
        s = surfaces[i]
        curvature = (1/s.radius if s.radius else 0.) + delta/(indices[i+1]-indices[i])
        radius = 1/curvature if curvature else None
        changes.append(dict(surface=i+1, scaled_radius_mm=s.radius, radius_mm=radius))
        surfaces[i] = s.model_copy(update=dict(radius=radius))
    surfaces[-1] = surfaces[-1].model_copy(update=dict(gap=back))
    result = _rebuild(lens, surfaces=surfaces)
    check = first_order(result, line)
    if not (math.isclose(check["efl_mm"], efl, rel_tol=1e-8) and math.isclose(check["bfl_mm"], back, rel_tol=1e-8)):
        raise ValueError("定向缩放的焦距或后焦距残差超限。")
    return result, changes


def _scaled_region(region, factor):
    data = region.model_dump()
    for name, value in data.items():
        if name == "vertices_mm":
            data[name] = [(x*factor, y*factor) for x, y in value]
        elif name.endswith("_mm"):
            data[name] = value*factor
    return type(region).model_validate(data)


def scale_lens(lens: Lens, spec: ScaleLens) -> dict[str, Any]:
    from .assembly import glass_surfaces, minimum_thickness
    from .model import first_order, require_coaxial, require_transmissive

    line = spec.line
    if line >= len(lens.wavelengths):
        raise ValueError("参考谱线超出输入波长表。")
    before = _paraxial_summary(lens, line)
    if spec.epd_mm and spec.target_fno:
        raise ValueError("入瞳直径与目标 F/# 只能指定一项。")
    if spec.diagonal_fov_deg and not spec.sensor_mm:
        raise ValueError("对角视场反推焦距需要靶面宽、高。")
    if sum(v is not None for v in (spec.factor, spec.target_efl_mm, spec.diagonal_fov_deg)) != 1:
        raise ValueError("请选择缩放比例、目标焦距或靶面对角全视场中的一项。")
    directed = spec.preserve != "none" or spec.sensor_mm is not None
    if directed:
        require_coaxial(lens, "靶面与定向缩放")
        require_transmissive(lens, "靶面与定向缩放")
        if lens.object_distance_mm is not None:
            raise ValueError("靶面与定向缩放按无限远成像计算。")
    if spec.sensor_mm and (spec.fields is not None or spec.fields_x is not None):
        raise ValueError("靶面定标将生成轴上、中间场和对角边场，请勿同时传视场表。")
    base = lens
    if spec.wavelengths_nm is not None:
        if line >= len(spec.wavelengths_nm):
            raise ValueError("参考谱线超出目标波长表。")
        if spec.wavelengths_nm != lens.wavelengths and any(isinstance(s.n, list) for s in lens.surfaces):
            raise ValueError("数值折射率表不能移到其他波长，请先指定目录玻璃。")
        base = _rebuild(base, wavelengths=spec.wavelengths_nm, wavelength_weights=spec.wavelength_weights)
    elif spec.wavelength_weights is not None:
        base = _rebuild(base, wavelength_weights=spec.wavelength_weights)

    target = spec.target_efl_mm
    if spec.diagonal_fov_deg:
        target = math.hypot(*spec.sensor_mm)/(2*math.tan(math.radians(spec.diagonal_fov_deg/2)))
    rotational = base.is_coaxial and not (base.has_mirrors or base.has_toroid or base.has_freeform)
    if not rotational and spec.min_edge_mm:
        raise ValueError("最小片厚限制需要旋转对称透射镜头。")
    if not rotational and (target is not None or spec.target_fno or spec.refocus):
        raise ValueError("目标焦距、F/# 和自动调焦需要旋转对称透射镜头。")
    efl = first_order(base, line)["efl_mm"] if rotational and (target is not None or directed or spec.refocus) else None
    factor = spec.factor if spec.factor else target/efl
    if not math.isfinite(factor) or factor <= 0:
        raise ValueError("焦距不得为零或在缩放时改变正负号。")
    surfaces = []
    for surf in base.surfaces:
        upd = {k: getattr(surf, k)*factor for k in (
            "gap", "clear", "radius", "radius_x", "mech", "decenter_x_mm", "decenter_y_mm", "norm_radius")
            if getattr(surf, k) is not None}
        upd["apertures"] = [_scaled_region(r, factor) for r in surf.apertures]
        if surf.is_q:
            upd.update({f"q{i}": v*factor for i, v in enumerate(surf.q_coefficients)})
        for field_name, order in _ASPHERE_FIELDS:
            if getattr(surf, field_name):
                upd[field_name] = getattr(surf, field_name)*factor**(1-order)
        if surf.is_zernike:
            upd["zernike_coeffs"] = [v*factor for v in surf.zernike_coeffs]
        if surf.is_polynomial:
            import re
            upd["poly_coeffs"] = {k: v*factor**(1 if surf.norm_radius else 1-sum(map(int, re.findall(r"\d+", k))))
                                  for k, v in surf.poly_coeffs.items()}
        surfaces.append(surf.model_copy(update=upd))

    updates = dict(surfaces=surfaces, solves=[])
    if spec.epd_mm:
        updates.update(aperture_type="EPD", epd=spec.epd_mm)
    elif spec.target_fno:
        updates.update(aperture_type="imageFNO", aperture_value=spec.target_fno, working_fno_line=line)
    elif base.epd is not None:
        updates["epd"] = base.epd*factor
    if base.object_distance_mm is not None:
        updates["object_distance_mm"] = base.object_distance_mm*factor
    sensor = None
    if spec.sensor_mm:
        f = efl*factor
        if f <= 0:
            raise ValueError("靶面反推需要正有效焦距。")
        w, h = spec.sensor_mm
        half = math.degrees(math.atan2(math.hypot(w, h)/2, f))
        sensor = dict(width_mm=w, height_mm=h, diagonal_fov_deg=2*half,
                      horizontal_fov_deg=2*math.degrees(math.atan2(w/2, f)),
                      vertical_fov_deg=2*math.degrees(math.atan2(h/2, f)))
        updates.update(field_type="angle", fields=[0., math.degrees(math.atan2(math.hypot(w,h)/4, f)), half],
                       fields_x=None, field_weights=None)
    elif spec.fields is not None:
        updates.update(fields=spec.fields, fields_x=spec.fields_x, field_weights=None)
    else:
        mul = 1 if base.field_type == "angle" else factor
        updates["fields"] = [y*mul for y in base.fields]
        if spec.fields_x is not None:
            updates["fields_x"] = spec.fields_x
        elif base.fields_x:
            updates["fields_x"] = [x*mul for x in base.fields_x]
    cand = _rebuild(base, **updates)
    changes = []
    if spec.preserve != "none":
        back = (first_order(lens, line)["bfl_mm"] if spec.preserve == "bfl" else
                sum(s.gap for s in lens.surfaces)-sum(s.gap for s in cand.surfaces[:-1]))
        cand, changes = _retarget_focus(cand, line, efl*factor, back)
    elif spec.refocus:
        cand = _set_paraxial_focus(cand, line)

    after = _paraxial_summary(cand, line)
    if directed and not math.isclose(after["efl_mm"], efl*factor, abs_tol=1e-6):
        raise ValueError("Optiland 复核的焦距与定标结果不一致。")
    if spec.preserve == "bfl" and not math.isclose(after["bfl_mm"], before["bfl_mm"], abs_tol=2e-6):
        raise ValueError("Optiland 复核的后焦距与输入镜头不一致。")
    if spec.preserve == "ttl" and not math.isclose(after["ttl_mm"], before["ttl_mm"], abs_tol=1e-6):
        raise ValueError("缩放后总长与输入镜头不一致。")
    edges = [minimum_thickness(cand, i) for i in glass_surfaces(cand)] if rotational else []
    for edge in edges:
        if edge["mm"] <= 0 or edge["mm"] < spec.min_edge_mm:
            raise ValueError(f"S{edge['surface']} 在半径 {edge['height_mm']:.6g} mm 处片厚 {edge['mm']:.6g} mm 不足。")
    lines = trace(cand, spec.rings, with_chief=True, check_tir=rotational)
    for wave in lines:
        for field in wave["fields"]:
            if field["arrived"] < spec.min_ray_fraction*field["launched"]:
                raise ValueError(f"{wave['wavelength_nm']} nm · F{field['field_number']} 到达 {field['arrived']}/{field['launched']}，低于要求。")
    rms, worst, arrived, launched = _weighted_rms_um(cand, lines=lines)
    if sensor:
        chief = lines[line]["fields"][-1]["chief"]
        sensor["actual_corner_mm"] = abs(chief["height_mm"]) if chief else None
        sensor["target_corner_mm"] = math.hypot(*spec.sensor_mm)/2
    return dict(scale_factor=factor, before=before, after=after, sensor=sensor, preserve=spec.preserve,
                adjusted_surfaces=changes, thickness=edges, fields=[dict(wavelength_nm=w["wavelength_nm"],
                points=w["fields"]) for w in lines], frozen_solves=len(lens.solves), weighted_rms_um=rms,
                worst_rms_um=worst, arrived=arrived, launched=launched, candidate=cand.model_dump(), primary_line=line)


class SplitElement(Model):
    first_surface: int = Field(ge=1, description="待拆分单片镜片的前表面编号（从 1 开始）")
    mode: Literal["air_spaced", "doublet"] = Field(
        default="air_spaced",
        description="air_spaced 拆分为两片空气间隔镜片；doublet 拆分为双胶合镜组",
    )
    air_gap_mm: float = Field(default=0.5, gt=0.0, description="air_spaced 模式下两片之间的空气间隔 mm")
    second_glass: str | float | None = Field(
        default=None,
        description="第二片玻璃材料；air_spaced 默认沿用原玻璃，doublet 默认 schott:N-SF2",
    )
    power_ratio: float = Field(default=0.5, gt=0.1, lt=0.9, description="air_spaced 模式下第一片分担的光焦度比例")
    refocus: bool = Field(default=True, description="拆分后是否按当前物距近轴对焦")
    line: int = Field(default=0, ge=0, description="参考谱线索引")


def split_element(lens: Lens, spec: SplitElement) -> dict[str, Any]:
    """按薄透镜光焦度初值将单片拆分为空气间隔双片或双胶合镜组。"""
    idx = spec.first_surface - 1
    if idx + 1 >= len(lens.surfaces):
        raise ValueError(f"第 {spec.first_surface} 面后没有构成完整单片镜片的后表面。")
    s1 = lens.surfaces[idx]
    s2 = lens.surfaces[idx + 1]
    if idx and not _is_air(lens.surfaces[idx-1].n):
        raise ValueError(f"第 {spec.first_surface} 面前不是空气，不能从胶合面开始拆片。")
    if _is_air(s1.n) or _is_mirror(s1.n):
        raise ValueError(f"第 {spec.first_surface} 面后不是玻璃介质，不能作为单片前表面拆分。")
    if not _is_air(s2.n):
        raise ValueError(f"第 {spec.first_surface + 1} 面后不是空气（当前为胶合组），请先指定空气中的单片。")

    line = spec.line
    if line >= len(lens.wavelengths):
        raise ValueError("参考谱线超出输入波长表。")
    before = _paraxial_summary(lens, line)
    n1 = _glass_index(lens, s1.index(line), line)
    c1 = 0.0 if s1.radius is None else 1.0 / float(s1.radius)
    c2 = 0.0 if s2.radius is None else 1.0 / float(s2.radius)
    phi = (n1 - 1.0) * (c1 - c2)
    orig_t = max(float(s1.gap), 2.0)
    clear = max(float(s1.clear), float(s2.clear))

    def _curv_to_r(c: float) -> float | None:
        return None if abs(c) < 1e-7 else float(1.0 / c)

    if spec.mode == "air_spaced":
        g2 = s1.n if spec.second_glass is None else spec.second_glass
        # 用对称弯月/双凸近似分配两片光焦度
        phi1 = phi * spec.power_ratio
        phi2 = phi * (1.0 - spec.power_ratio)
        n2 = n1 if spec.second_glass is None else _glass_index(lens, g2, line)
        t_each = max(1.5, round(orig_t * 0.55, 3))
        dc1 = phi1 / (n1 - 1.0)
        dc2 = phi2 / (n2 - 1.0)
        # 保留原前/后表面弯曲趋势，中间两面设为近似平缓
        r1a = _curv_to_r(c1)
        r1b = _curv_to_r(c1 - dc1)
        r2a = _curv_to_r(c2 + dc2)
        r2b = _curv_to_r(c2)
        t1_safe = _safe_thickness(r1a, r1b, clear, t_each)
        t2_safe = _safe_thickness(r2a, r2b, clear, t_each)
        gap_mid = _safe_thickness(r1b, r2a, clear, spec.air_gap_mm, min_edge=0.3)
        extra_t = t1_safe + t2_safe + gap_mid - orig_t
        back_gap = max(0.2, float(s2.gap) - max(0.0, extra_t))
        inserted = [
            s1.model_copy(update={"radius": r1a, "gap": t1_safe}),
            Surface(radius=r1b, gap=gap_mid, n=1.0, clear=clear, coating=s2.coating, layers=s2.layers),
            Surface(radius=r2a, gap=t2_safe, n=g2, clear=clear, coating=s1.coating, layers=s1.layers),
            s2.model_copy(update={"radius": r2b, "gap": back_gap}),
        ]
    else:
        g2 = "schott:N-SF2" if spec.second_glass is None else spec.second_glass
        # 双胶合：第一片取正光焦度主导，第二片补负光焦度消色差
        t1 = max(2.0, round(orig_t * 0.65, 3))
        t2 = max(1.5, round(orig_t * 0.45, 3))
        n2 = _glass_index(lens, g2, line)
        # 仅分配初始薄透镜光焦度，色差仍需多谱线复核。
        phi1 = phi * 1.75
        phi2 = phi - phi1
        # c1 保持原前表面，c_mid 由 phi1 定，c_back 由 phi2 定
        c_mid = c1 - phi1 / (n1 - 1.0)
        c_back = c_mid - phi2 / (n2 - 1.0)
        r_front, r_mid, r_back = _curv_to_r(c1), _curv_to_r(c_mid), _curv_to_r(c_back)
        t1 = _safe_thickness(r_front, r_mid, clear, t1)
        t2 = _safe_thickness(r_mid, r_back, clear, t2)
        extra_t = t1 + t2 - orig_t
        back_gap = max(0.2, float(s2.gap) - max(0.0, extra_t))
        inserted = [
            s1.model_copy(update={"radius": r_front, "gap": t1}),
            Surface(radius=r_mid, gap=t2, n=g2, clear=clear, coating="ideal"),
            s2.model_copy(update={"radius": r_back, "gap": back_gap}),
        ]

    new_surfaces = [*lens.surfaces[:idx], *inserted, *lens.surfaces[idx + 2 :]]
    cand = _edit_surfaces(lens, new_surfaces, spec.first_surface)
    if spec.refocus:
        cand = _set_paraxial_focus(cand, line)
    cand = _apply_auto_apertures(cand, margin_pct=5.0, rings=6)
    after = _paraxial_summary(cand, line)
    rms, worst, arrived, launched = _weighted_rms_um(cand, rings=6)
    return {
        "mode": spec.mode,
        "split_surfaces": [spec.first_surface, spec.first_surface + 1],
        "new_surface_range": [spec.first_surface, spec.first_surface + len(inserted) - 1],
        "before": before,
        "after": after,
        "weighted_rms_um": round(rms, 4) if math.isfinite(rms) else None,
        "worst_rms_um": round(worst, 4) if math.isfinite(worst) else None,
        "arrived": arrived,
        "launched": launched,
        "candidate": cand.model_dump(),
    }


class InsertElement(Model):
    after_surface: int = Field(ge=0, description="插入位置：0 表示插在第一面前，k 表示插在第 k 面后的气隙中")
    kind: Literal["singlet", "doublet", "window"] = Field(default="singlet", description="插入元件类型")
    glass: str | float = Field(default="schott:N-BK7", description="主镜片或窗口材料")
    second_glass: str | float = Field(default="schott:N-SF2", description="doublet 模式第二片材料")
    focal_length_mm: float | None = Field(
        default=None,
        description="非零薄透镜初始焦距 mm；留空时 singlet/doublet 生成近似零光焦度的平缓壳体，便于后续优化",
    )
    thickness_mm: float = Field(default=3.0, gt=0.1, description="主镜片中心厚度 mm")
    second_thickness_mm: float = Field(default=2.0, gt=0.1, description="doublet 第二片中心厚度 mm")
    front_gap_mm: float | None = Field(default=None, gt=0.0, description="前空气间隔 mm，留空则平分原气隙")
    clear_mm: float | None = Field(default=None, gt=0.1, description="净半口径 mm，留空按相邻面推断")
    refocus: bool = Field(default=True, description="插入后是否按当前物距近轴对焦")
    line: int = Field(default=0, ge=0, description="参考谱线索引")


def insert_element(lens: Lens, spec: InsertElement) -> dict[str, Any]:
    """在指定气隙插入单片、双胶合或平面保护窗，自动处理气隙分配与口径。"""
    if spec.focal_length_mm == 0:
        raise ValueError("薄透镜焦距不能为零。")
    if spec.after_surface > len(lens.surfaces):
        raise ValueError(f"after_surface={spec.after_surface} 超出当前面数 {len(lens.surfaces)}。")
    if spec.after_surface > 0:
        host = lens.surfaces[spec.after_surface - 1]
        if not _is_air(host.n):
            raise ValueError(f"第 {spec.after_surface} 面后不是空气间隙，无法插入新元件。")
        clear = float(spec.clear_mm) if spec.clear_mm is not None else float(host.clear)
    else:
        clear = float(spec.clear_mm) if spec.clear_mm is not None else (float(lens.surfaces[0].clear) if lens.surfaces else lens.epd * 0.6)

    line = spec.line
    if line >= len(lens.wavelengths):
        raise ValueError("参考谱线超出输入波长表。")
    before = _paraxial_summary(lens, line)
    elem_t = spec.thickness_mm + (spec.second_thickness_mm if spec.kind == "doublet" else 0.0)

    # 确定前后空气间隙
    new_surfaces = [s.model_copy() for s in lens.surfaces]
    if spec.after_surface == 0:
        back_gap = spec.front_gap_mm if spec.front_gap_mm is not None else 1.0
    else:
        host_gap = float(new_surfaces[spec.after_surface - 1].gap)
        rem = host_gap - elem_t
        if rem >= 0.4:
            fg = spec.front_gap_mm if spec.front_gap_mm is not None else round(rem * 0.5, 3)
            fg = max(0.2, min(fg, rem - 0.2))
            back_gap = max(0.2, rem - fg)
        else:
            fg = spec.front_gap_mm if spec.front_gap_mm is not None else 0.5
            back_gap = 0.5
        new_surfaces[spec.after_surface - 1] = new_surfaces[spec.after_surface - 1].model_copy(update={"gap": fg})

    def _curv_to_r(c: float) -> float | None:
        return None if abs(c) < 1e-7 else float(1.0 / c)

    if spec.kind == "window":
        inserted = [
            Surface(radius=None, gap=spec.thickness_mm, n=spec.glass, clear=clear),
            Surface(radius=None, gap=back_gap, n=1.0, clear=clear),
        ]
    elif spec.kind == "singlet":
        if spec.focal_length_mm is None:
            r1 = r2 = None
        else:
            n = _glass_index(lens, spec.glass, line)
            phi = 1.0 / float(spec.focal_length_mm)
            c_half = 0.5 * phi / (n - 1.0)
            r1, r2 = _curv_to_r(c_half), _curv_to_r(-c_half)
        inserted = [
            Surface(radius=r1, gap=spec.thickness_mm, n=spec.glass, clear=clear),
            Surface(radius=r2, gap=back_gap, n=1.0, clear=clear),
        ]
    else:
        if spec.focal_length_mm is None:
            r1 = r2 = r3 = None
        else:
            n1 = _glass_index(lens, spec.glass, line)
            n2 = _glass_index(lens, spec.second_glass, line)
            phi = 1.0 / float(spec.focal_length_mm)
            phi1 = 1.75 * phi
            phi2 = phi - phi1
            c1 = 0.5 * phi1 / (n1 - 1.0)
            c2 = c1 - phi1 / (n1 - 1.0)
            c3 = c2 - phi2 / (n2 - 1.0)
            r1, r2, r3 = _curv_to_r(c1), _curv_to_r(c2), _curv_to_r(c3)
        inserted = [
            Surface(radius=r1, gap=spec.thickness_mm, n=spec.glass, clear=clear),
            Surface(radius=r2, gap=spec.second_thickness_mm, n=spec.second_glass, clear=clear, coating="ideal"),
            Surface(radius=r3, gap=back_gap, n=1.0, clear=clear),
        ]

    # 保障插入元件与前后曲面在边缘口径处不发生矢高干涉
    if spec.after_surface > 0:
        prev_s = new_surfaces[spec.after_surface - 1]
        safe_fg = _safe_thickness(prev_s.radius, inserted[0].radius, min(prev_s.clear, clear), prev_s.gap, min_edge=0.5)
        new_surfaces[spec.after_surface - 1] = prev_s.model_copy(update={"gap": safe_fg})
    if spec.after_surface < len(new_surfaces):
        next_s = new_surfaces[spec.after_surface]
        safe_bg = _safe_thickness(inserted[-1].radius, next_s.radius, min(next_s.clear, clear), inserted[-1].gap, min_edge=0.5)
        inserted[-1] = inserted[-1].model_copy(update={"gap": safe_bg})
    merged = [*new_surfaces[: spec.after_surface], *inserted, *new_surfaces[spec.after_surface :]]
    cand = _edit_surfaces(lens, merged, spec.after_surface)
    if spec.refocus:
        cand = _set_paraxial_focus(cand, line)
    cand = _apply_auto_apertures(cand, margin_pct=5.0, rings=6)
    after = _paraxial_summary(cand, line)
    rms, worst, arrived, launched = _weighted_rms_um(cand, rings=6)
    return {
        "kind": spec.kind,
        "inserted_range": [spec.after_surface + 1, spec.after_surface + len(inserted)],
        "before": before,
        "after": after,
        "weighted_rms_um": round(rms, 4) if math.isfinite(rms) else None,
        "worst_rms_um": round(worst, 4) if math.isfinite(worst) else None,
        "arrived": arrived,
        "launched": launched,
        "candidate": cand.model_dump(),
    }


class EditSurfaceOps(Model):
    action: Literal["flip_element", "move_stop", "toggle_asphere", "delete_element"] = Field(
        description="结构编辑动作：flip_element 翻转镜组，move_stop 移动或插入光阑，toggle_asphere 开关非球面，delete_element 删除面/元件"
    )
    first_surface: int | None = Field(default=None, ge=1, description="起始面号（1 起算），用于 flip_element / delete_element")
    last_surface: int | None = Field(default=None, ge=1, description="结束面号（含，1 起算），用于 flip_element / delete_element")
    stop_surface: int | None = Field(default=None, ge=1, description="move_stop：指定已有面设为光阑")
    insert_stop_after: int | None = Field(default=None, ge=0, description="move_stop：在指定面后的气隙插入独立光阑面")
    surfaces: list[int] | None = Field(default=None, description="toggle_asphere：目标面号列表（1 起算）")
    enable_asphere: bool = Field(default=True, description="toggle_asphere：true 启用/保留非球面，false 清零圆锥与非球面项")
    init_conic: float | None = Field(default=None, description="toggle_asphere：可选初始圆锥系数")
    refocus: bool = Field(default=False, description="修改后是否按当前物距近轴对焦")
    line: int = Field(default=0, ge=0, description="参考谱线索引")


def edit_surface_ops(lens: Lens, spec: EditSurfaceOps) -> dict[str, Any]:
    """执行原子级镜头结构编辑（翻转、移光阑、开关非球面、删元件）并生成已追迹候选。"""
    line = spec.line
    if line >= len(lens.wavelengths):
        raise ValueError("参考谱线超出输入波长表。")
    before = _paraxial_summary(lens, line)
    surfs = [s.model_copy() for s in lens.surfaces]
    details = {}

    if spec.action == "flip_element":
        if spec.first_surface is None or spec.last_surface is None:
            raise ValueError("flip_element 需要指定 first_surface 和 last_surface。")
        group = ReverseRange(first=spec.first_surface, last=spec.last_surface)
        cand, details["mapping"] = flip_group(lens, group)
        note = f"已翻转第 {spec.first_surface}–{spec.last_surface} 面镜组。"

    elif spec.action == "move_stop":
        if spec.stop_surface is None and spec.insert_stop_after is None:
            raise ValueError("move_stop 需要指定 stop_surface 或 insert_stop_after。")
        surfs = [s.model_copy(update={"stop": False}) for s in surfs]
        if spec.stop_surface is not None:
            idx = spec.stop_surface - 1
            if not (0 <= idx < len(surfs)):
                raise ValueError("stop_surface 超出面号范围。")
            surfs[idx] = surfs[idx].model_copy(update={"stop": True})
            cand = _rebuild(lens, surfaces=surfs)
            note = f"已将光阑移至第 {spec.stop_surface} 面。"
        else:
            pos = int(spec.insert_stop_after)
            if pos > len(surfs):
                raise ValueError("insert_stop_after 超出面数范围。")
            if pos > 0:
                if not _is_air(surfs[pos - 1].n):
                    raise ValueError(f"第 {pos} 面后不是空气，无法插入独立光阑面。")
                half = max(0.2, float(surfs[pos - 1].gap) * 0.5)
                rem = max(0.2, float(surfs[pos - 1].gap) - half)
                clear = float(surfs[pos - 1].clear)
                surfs[pos - 1] = surfs[pos - 1].model_copy(update={"gap": half})
            else:
                rem = 1.0
                clear = float(surfs[0].clear) if surfs else lens.epd * 0.5
            stop_s = Surface(radius=None, gap=rem, n=1.0, clear=clear, stop=True, coating="ideal")
            surfs = [*surfs[:pos], stop_s, *surfs[pos:]]
            cand = _edit_surfaces(lens, surfs, pos)
            note = f"已在第 {pos} 面后插入独立光阑（现第 {pos + 1} 面）。"

    elif spec.action == "toggle_asphere":
        if not spec.surfaces:
            raise ValueError("toggle_asphere 需要指定 surfaces 面号列表。")
        for s_num in spec.surfaces:
            idx = s_num - 1
            if not (0 <= idx < len(surfs)):
                raise ValueError(f"面号 {s_num} 超出范围。")
            if spec.enable_asphere:
                upd = {}
                if spec.init_conic is not None:
                    upd["conic"] = float(spec.init_conic)
                surfs[idx] = surfs[idx].model_copy(update=upd)
            else:
                upd = {"conic": 0.0, **{fname: 0.0 for fname, _ in _ASPHERE_FIELDS}}
                if surfs[idx].is_q:
                    upd.update({f"q{n}": 0. for n in range(len(surfs[idx].q_coefficients))})
                surfs[idx] = surfs[idx].model_copy(update=upd)
        cand = _rebuild(lens, surfaces=surfs)
        note = f"已{'启用' if spec.enable_asphere else '清零'}面 {spec.surfaces} 的非球面项。"

    elif spec.action == "delete_element":
        if spec.first_surface is None:
            raise ValueError("delete_element 需要指定 first_surface。")
        i0 = spec.first_surface - 1
        i1 = (spec.last_surface - 1) if spec.last_surface is not None else i0
        if not (0 <= i0 <= i1 < len(surfs)):
            raise ValueError("待删除面范围无效。")
        if len(surfs) - (i1 - i0 + 1) < 1:
            raise ValueError("至少需要保留一个光学面。")
        had_stop = any(s.stop for s in surfs[i0 : i1 + 1])
        removed_span = sum(float(s.gap) for s in surfs[i0 : i1 + 1])
        surfs = [*surfs[:i0], *surfs[i1 + 1 :]]
        if i0 > 0 and _is_air(surfs[i0 - 1].n):
            surfs[i0 - 1] = surfs[i0 - 1].model_copy(update={"gap": float(surfs[i0 - 1].gap) + removed_span})
        if had_stop and not any(s.stop for s in surfs):
            mid = min(i0, len(surfs) - 1)
            surfs[mid] = surfs[mid].model_copy(update={"stop": True})
        cand = _edit_surfaces(lens, surfs, i0, removed=i1-i0+1)
        note = f"已删除第 {spec.first_surface}–{i1 + 1} 面。"

    if spec.refocus:
        cand = _set_paraxial_focus(cand, line)
    after = _paraxial_summary(cand, line)
    rms, worst, arrived, launched = _weighted_rms_um(cand, rings=6)
    return {
        "action": spec.action,
        **details,
        "note": note,
        "before": before,
        "after": after,
        "weighted_rms_um": round(rms, 4) if math.isfinite(rms) else None,
        "worst_rms_um": round(worst, 4) if math.isfinite(worst) else None,
        "arrived": arrived,
        "launched": launched,
        "candidate": cand.model_dump(),
    }


class QuickFocus(Model):
    mode: Literal["paraxial", "rms"] = Field(
        default="rms",
        description="paraxial 解当前物距的近轴像距；rms 按多色全视场加权光斑 RMS 搜索最佳像面",
    )
    rings: int = Field(default=8, ge=4, le=24, description="RMS 模式瞳面环数")
    update_apertures: bool = Field(default=False, description="对焦后是否顺带按实光线更新净半口径")
    line: int = Field(default=0, ge=0, description="近轴模式的参考谱线索引")


def quick_focus(lens: Lens, spec: QuickFocus) -> dict[str, Any]:
    """快速确定近轴或实光线最佳像面位置。"""
    line = spec.line
    if line >= len(lens.wavelengths):
        raise ValueError("参考谱线超出输入波长表。")
    if lens.is_solved(len(lens.surfaces), "gap"):
        raise ValueError("末面像距已受求解控制，无法独立调焦。")
    old_gap = float(lens.surfaces[-1].gap)
    cand = _set_paraxial_focus(lens, line) if spec.mode == "paraxial" else lens
    initial = trace(lens, rings=spec.rings)
    old_rms, old_worst, old_arrived, old_launched = _weighted_rms_um(lens, lines=initial)
    if spec.mode == "rms":
        if not math.isfinite(old_rms):
            raise ValueError("当前像面有视场或谱线缺少有效 RMS，请先复核光线到达情况。")
        from scipy.optimize import minimize_scalar

        # 近轴共轭只用作搜索起点。无单一近轴焦面时从实际像面出发。
        center = old_gap
        if lens.is_coaxial and not lens.has_toroid and not lens.has_freeform:
            try:
                parax = _set_paraxial_focus(lens, line)
            except ValueError:
                parax = None
            if parax is not None and _weighted_rms_um(parax, spec.rings)[0] < old_rms:
                center = parax.surfaces[-1].gap
        span = min(max(0.5, abs(center)*0.25), 15., abs(center)*0.99)

        def at_gap(gap):
            last = lens.surfaces[-1].model_copy(update={"gap": float(gap)})
            return _rebuild(lens, surfaces=[*lens.surfaces[:-1], last])

        def rms(gap):
            return _weighted_rms_um(at_gap(gap), spec.rings)[0]

        xs = np.linspace(center-span, center+span, 9)
        ys = [rms(g) for g in xs]
        i = int(np.argmin(ys))
        result = minimize_scalar(rms, bounds=(xs[max(0, i-1)], xs[min(8, i+1)]), method="bounded")
        if not result.success:
            raise ValueError(f"像距求解未收敛，{result.message}")
        best, gap = min((ys[i], xs[i]), (result.fun, result.x))
        cand = at_gap(gap) if best < old_rms else lens

    if spec.update_apertures:
        cand = _apply_auto_apertures(cand, margin_pct=5.0, rings=spec.rings)
    new_gap = float(cand.surfaces[-1].gap)
    final = initial if cand == lens else trace(cand, rings=spec.rings)
    new_rms, new_worst, arrived, launched = _weighted_rms_um(cand, lines=final)
    no_loss = all(b["arrived"] >= a["arrived"] for old, new in zip(initial, final, strict=True)
                  for a, b in zip(old["fields"], new["fields"], strict=True))
    improved = no_loss and math.isfinite(old_rms) and new_rms < old_rms
    return {
        "mode": spec.mode,
        "rms_improved": improved,
        **({"improved": improved} if spec.mode == "rms" else {}),
        "before_arrived": old_arrived,
        "before_launched": old_launched,
        "no_arrival_loss": no_loss,
        "before_worst_rms_um": round(old_worst, 4) if math.isfinite(old_worst) else None,
        "old_gap_mm": round(old_gap, 6),
        "new_gap_mm": round(new_gap, 6),
        "delta_gap_mm": round(new_gap - old_gap, 6),
        "before_rms_um": old_rms if math.isfinite(old_rms) else None,
        "after_rms_um": new_rms if math.isfinite(new_rms) else None,
        "after_worst_rms_um": round(new_worst, 4) if math.isfinite(new_worst) else None,
        "arrived": arrived,
        "launched": launched,
        "candidate": cand.model_dump(),
    }


class HealGeometry(Model):
    line: int = Field(default=0, ge=0, description="近轴对焦参考谱线索引")
    min_center_mm: float = Field(default=1.2, gt=0.0, description="玻璃片最小中心厚度 mm")
    min_air_mm: float = Field(default=0.2, gt=0.0, description="非末面最小空气间隔 mm")
    clear_margin_pct: float = Field(default=5.0, ge=0.0, le=30.0, description="自动净半口径余量 %")
    refocus: bool = Field(default=True, description="修复后是否执行近轴对焦")
    rings: int = Field(default=8, ge=4, le=16, description="校验追迹瞳面环数")


def heal_geometry(lens: Lens, spec: HealGeometry) -> dict[str, Any]:
    """自动修复负/过薄厚度、截光净口径并可选对焦，复核各视场光线到达情况。"""
    before_rms, _, before_arr, before_lau = _weighted_rms_um(lens, rings=spec.rings)
    surfs = [s.model_copy() for s in lens.surfaces]
    repairs: list[str] = []

    has_mirror = any(_is_mirror(s.n) for s in surfs)
    for i, s in enumerate(surfs):
        if _is_mirror(s.n) or lens.is_solved(i+1, "gap"):
            continue
        is_last = i == len(surfs) - 1
        if not _is_air(s.n):
            if s.gap < spec.min_center_mm:
                repairs.append(f"S{i+1} 玻璃厚度 {s.gap:.3f} → {spec.min_center_mm:.3f} mm")
                surfs[i] = s.model_copy(update={"gap": spec.min_center_mm})
        elif not has_mirror and not is_last and s.gap < spec.min_air_mm:
            repairs.append(f"S{i+1} 空气间隔 {s.gap:.3f} → {spec.min_air_mm:.3f} mm")
            surfs[i] = s.model_copy(update={"gap": spec.min_air_mm})

    cand = _rebuild(lens, **{"surfaces": surfs})
    if spec.refocus:
        cand = _set_paraxial_focus(cand, spec.line)
    cand_ap = _apply_auto_apertures(cand, margin_pct=spec.clear_margin_pct, rings=spec.rings)
    if cand_ap != cand:
        repairs.append(f"按全视场实光线重算净半口径（余量 {spec.clear_margin_pct:g}%）")
        cand = cand_ap

    after_rms, after_worst, after_arr, after_lau = _weighted_rms_um(cand, rings=spec.rings)
    return {
        "repairs": repairs,
        "all_rays_arrived": after_arr == after_lau and after_lau > 0,
        "before_passed": f"{before_arr}/{before_lau}",
        "after_passed": f"{after_arr}/{after_lau}",
        "before_rms_um": round(before_rms, 4) if math.isfinite(before_rms) else None,
        "after_rms_um": round(after_rms, 4) if math.isfinite(after_rms) else None,
        "after_worst_rms_um": round(after_worst, 4) if math.isfinite(after_worst) else None,
        "candidate": cand.model_dump(),
    }
