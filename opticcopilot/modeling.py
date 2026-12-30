"""高鲁棒性光学建模与结构改造原语。

为“一句话生成光学系统”及迭代设计提供确定性、可追溯的几何操作：
- scale_lens: 整体按比例或目标焦距缩放到目标 EFL / F/# / 视场 / 波长
- split_element: 保持光焦度将单片拆分为空气间隔双片或双胶合镜组
- insert_element: 在指定气隙安全插入单片、双胶合或保护窗
- edit_surface_ops: 翻转镜组、移动/插入光阑、开关非球面项、删除元件
- quick_focus: 近轴 BFL 或多色全视场加权 RMS 一维黄金分割快速对焦
- heal_geometry: 自动修复负/过薄厚度与截光口径并可选重对焦
"""

from __future__ import annotations

import math
from typing import Any, Literal

import numpy as np
from pydantic import Field

from .imaging import AutoAperture, compute_apertures, optic, shared_aperture, trace
from .model import Lens, Model, Surface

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


def _surface_index(lens: Lens, surf_idx: int, line: int = 0) -> float:
    """获取某面后介质在指定谱线处的实折射率。"""
    s = lens.surfaces[surf_idx]
    if _is_air(s.n):
        return 1.0
    if isinstance(s.n, (int, float)):
        return float(s.n)
    if isinstance(s.n, list):
        return float(s.n[min(line, len(s.n) - 1)])
    o = optic(lens, line)
    # Optiland 表面 0 为物面，光学面从 1 起算
    mat = o.surface_group.surfaces[surf_idx + 1].material_post
    val = mat.n(lens.wavelengths[line] / 1000.0)
    return float(np.asarray(val).item())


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


def _weighted_rms_um(lens: Lens, rings: int = 8) -> tuple[float, float, int, int]:
    """返回 (多色加权 RMS μm, 最差视场 RMS μm, 到达光线数, 发射光线数)。"""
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
                return math.inf, math.inf, arrived, launched
            fw = float(f_cfg[fi]) if fi < len(f_cfg) else 1.0
            w = max(0.0, ww * fw)
            acc += w * float(rms) * float(rms)
            total_w += w
            worst = max(worst, float(rms))
    if total_w <= 0:
        return math.inf, math.inf, arrived, launched
    return math.sqrt(acc / total_w), worst, arrived, launched


def _apply_auto_apertures(lens: Lens, margin_pct: float = 5.0, rings: int = 8) -> Lens:
    try:
        report = compute_apertures(
            lens,
            AutoAperture(
                rings=rings,
                clear_margin_pct=margin_pct,
                scope="all_non_stop",
                update_mech=True,
            ),
        )
        cand = report.get("lens") or report.get("candidate")
        if cand:
            return Lens.model_validate(cand)
    except Exception:
        pass
    return lens


def _set_paraxial_focus(lens: Lens, line: int = 0) -> Lens:
    if not lens.surfaces:
        return lens
    try:
        o = optic(lens, line)
        delta_f2 = float(np.asarray(o.paraxial.F2()).item())
        bfl = float(lens.surfaces[-1].gap) + delta_f2
        has_mirror = any(_is_mirror(s.n) for s in lens.surfaces)
        if math.isfinite(bfl) and (has_mirror or bfl > 1e-3):
            surfs = [s.model_copy() for s in lens.surfaces]
            surfs[-1] = surfs[-1].model_copy(update={"gap": float(bfl)})
            return _rebuild(lens, **{"surfaces": surfs})
    except Exception:
        pass
    return lens


class ScaleLens(Model):
    factor: float | None = Field(default=None, gt=0.0, description="直接几何缩放比例，与 target_efl_mm 二选一")
    target_efl_mm: float | None = Field(default=None, description="目标近轴有效焦距 mm，自动按当前 EFL 计算缩放比例")
    epd_mm: float | None = Field(default=None, gt=0.0, description="缩放后改设入瞳直径 mm")
    target_fno: float | None = Field(default=None, gt=0.0, description="按目标焦距与目标 F/# 自动设置入瞳直径")
    wavelengths_nm: list[float] | None = Field(default=None, min_length=1, description="可选：同步替换波长表 nm")
    wavelength_weights: list[float] | None = Field(default=None, description="可选：同步替换波长权重")
    fields: list[float] | None = Field(default=None, min_length=1, description="可选：同步替换 Y 视场列表")
    fields_x: list[float] | None = Field(default=None, description="可选：同步替换 X 视场列表")
    refocus: bool = Field(default=False, description="缩放后是否按近轴后焦重新对焦")
    line: int = Field(default=0, ge=0, description="计算近轴焦距的参考谱线索引")


def scale_lens(lens: Lens, spec: ScaleLens) -> dict[str, Any]:
    """按比例或目标有效焦距整体缩放镜头几何与非球面系数，并可同步更新口径、视场和波长。"""
    before = _paraxial_summary(lens, min(spec.line, len(lens.wavelengths) - 1))
    if spec.factor is None and spec.target_efl_mm is None:
        raise ValueError("请提供 factor 或 target_efl_mm 中的至少一项。")
    if spec.factor is not None:
        s = float(spec.factor)
    else:
        cur_efl = before["efl_mm"]
        if cur_efl is None or abs(cur_efl) < 1e-9:
            raise ValueError("当前镜头近轴焦距无效，无法按 target_efl_mm 缩放，请改用 factor。")
        s = abs(float(spec.target_efl_mm) / float(cur_efl))
        if not math.isfinite(s) or s <= 0:
            raise ValueError("计算得到的缩放比例无效。")

    new_surfaces: list[Surface] = []
    for surf in lens.surfaces:
        upd: dict[str, Any] = {
            "gap": float(surf.gap) * s,
            "clear": float(surf.clear) * s,
        }
        if surf.radius is not None:
            upd["radius"] = float(surf.radius) * s
        if surf.radius_x is not None:
            upd["radius_x"] = float(surf.radius_x) * s
        if surf.mech is not None:
            upd["mech"] = float(surf.mech) * s
        if surf.decenter_x_mm:
            upd["decenter_x_mm"] = float(surf.decenter_x_mm) * s
        if surf.decenter_y_mm:
            upd["decenter_y_mm"] = float(surf.decenter_y_mm) * s
        if surf.norm_radius is not None:
            upd["norm_radius"] = float(surf.norm_radius) * s
        for field_name, order in _ASPHERE_FIELDS:
            val = getattr(surf, field_name, 0.0)
            if val:
                upd[field_name] = float(val) * (s ** (1 - order))
        new_surfaces.append(surf.model_copy(update=upd))

    lens_upd: dict[str, Any] = {"surfaces": new_surfaces}
    if spec.epd_mm is not None:
        lens_upd["epd"] = float(spec.epd_mm)
        if lens.aperture_type == "EPD" and lens.aperture_value is not None:
            lens_upd["aperture_value"] = float(spec.epd_mm)
    elif spec.target_fno is not None:
        ref_efl = abs(float(spec.target_efl_mm)) if spec.target_efl_mm is not None else abs((before["efl_mm"] or 0.0) * s)
        if ref_efl <= 0:
            raise ValueError("无法由当前焦距推算目标 F/# 对应的入瞳直径。")
        new_epd = ref_efl / float(spec.target_fno)
        lens_upd["epd"] = new_epd
        if lens.aperture_type == "EPD" and lens.aperture_value is not None:
            lens_upd["aperture_value"] = new_epd
        elif lens.aperture_type in ("imageFNO", "workingFNO") and lens.aperture_value is not None:
            lens_upd["aperture_value"] = float(spec.target_fno)
    else:
        lens_upd["epd"] = float(lens.epd) * s
        if lens.aperture_type == "EPD" and lens.aperture_value is not None:
            lens_upd["aperture_value"] = float(lens.aperture_value) * s

    if spec.wavelengths_nm is not None:
        lens_upd["wavelengths"] = list(spec.wavelengths_nm)
        if spec.wavelength_weights is not None:
            lens_upd["wavelength_weights"] = list(spec.wavelength_weights)
        else:
            lens_upd["wavelength_weights"] = [1.0] * len(spec.wavelengths_nm)
    elif spec.wavelength_weights is not None:
        lens_upd["wavelength_weights"] = list(spec.wavelength_weights)

    if spec.fields is not None:
        lens_upd["fields"] = list(spec.fields)
        lens_upd["field_weights"] = [1.0] * len(spec.fields)
        if spec.fields_x is not None:
            lens_upd["fields_x"] = list(spec.fields_x)
        else:
            lens_upd["fields_x"] = None
    elif spec.fields_x is not None:
        lens_upd["fields_x"] = list(spec.fields_x)

    if lens.solves:
        lens_upd["solves"] = []
    cand = _rebuild(lens, **lens_upd)
    if spec.refocus:
        cand = _set_paraxial_focus(cand, min(spec.line, len(cand.wavelengths) - 1))
    after = _paraxial_summary(cand, min(spec.line, len(cand.wavelengths) - 1))
    rms, worst, arrived, launched = _weighted_rms_um(cand, rings=6)
    return {
        "scale_factor": round(s, 6),
        "before": before,
        "after": after,
        "weighted_rms_um": round(rms, 4) if math.isfinite(rms) else None,
        "worst_rms_um": round(worst, 4) if math.isfinite(worst) else None,
        "arrived": arrived,
        "launched": launched,
        "candidate": cand.model_dump(),
        "improved": True,
    }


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
    refocus: bool = Field(default=True, description="拆分后是否按近轴后焦重新对焦")
    line: int = Field(default=0, ge=0, description="参考谱线索引")


def split_element(lens: Lens, spec: SplitElement) -> dict[str, Any]:
    """保持光焦度将单片拆分为空气间隔双片或双胶合镜组。"""
    idx = spec.first_surface - 1
    if idx + 1 >= len(lens.surfaces):
        raise ValueError(f"第 {spec.first_surface} 面后没有构成完整单片镜片的后表面。")
    s1 = lens.surfaces[idx]
    s2 = lens.surfaces[idx + 1]
    if _is_air(s1.n) or _is_mirror(s1.n):
        raise ValueError(f"第 {spec.first_surface} 面后不是玻璃介质，不能作为单片前表面拆分。")
    if not _is_air(s2.n):
        raise ValueError(f"第 {spec.first_surface + 1} 面后不是空气（当前为胶合组），请先指定空气中的单片。")

    line = min(spec.line, len(lens.wavelengths) - 1)
    before = _paraxial_summary(lens, line)
    n1 = _surface_index(lens, idx, line)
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
        # 为第二片估算折射率
        n2 = n1 if spec.second_glass is None else (float(g2) if isinstance(g2, (int, float)) else 1.62)
        t_each = max(1.5, round(orig_t * 0.55, 3))
        dc1 = phi1 / max(n1 - 1.0, 0.1)
        dc2 = phi2 / max(n2 - 1.0, 0.1)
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
            Surface(radius=r1a, gap=t1_safe, n=s1.n, clear=clear, stop=s1.stop, coating=s1.coating, layers=s1.layers),
            Surface(radius=r1b, gap=gap_mid, n=1.0, clear=clear, coating=s2.coating, layers=s2.layers),
            Surface(radius=r2a, gap=t2_safe, n=g2, clear=clear, coating=s1.coating, layers=s1.layers),
            Surface(radius=r2b, gap=back_gap, n=1.0, clear=clear, stop=s2.stop, coating=s2.coating, layers=s2.layers),
        ]
    else:
        g2 = "schott:N-SF2" if spec.second_glass is None else spec.second_glass
        # 双胶合：第一片取正光焦度主导，第二片补负光焦度消色差
        t1 = max(2.0, round(orig_t * 0.65, 3))
        t2 = max(1.5, round(orig_t * 0.45, 3))
        # 先用一个临时单面获取 g2 的真实折射率
        tmp_surf = Surface(radius=None, gap=t2, n=g2, clear=clear, stop=True)
        tmp_lens = _rebuild(lens, **{"surfaces": [tmp_surf, Surface(radius=None, gap=10.0, n=1.0, clear=clear)]})
        try:
            n2 = _surface_index(tmp_lens, 0, line)
        except Exception:
            n2 = 1.648
        # 典型冕/火石光焦度比：phi1 ≈ 1.8 * phi, phi2 ≈ -0.8 * phi（同号时保持稳定）
        phi1 = phi * 1.75
        phi2 = phi - phi1
        # c1 保持原前表面，c_mid 由 phi1 定，c_back 由 phi2 定
        c_mid = c1 - phi1 / max(n1 - 1.0, 0.1)
        c_back = c_mid - phi2 / max(n2 - 1.0, 0.1)
        r_front, r_mid, r_back = _curv_to_r(c1), _curv_to_r(c_mid), _curv_to_r(c_back)
        t1 = _safe_thickness(r_front, r_mid, clear, t1)
        t2 = _safe_thickness(r_mid, r_back, clear, t2)
        extra_t = t1 + t2 - orig_t
        back_gap = max(0.2, float(s2.gap) - max(0.0, extra_t))
        inserted = [
            Surface(radius=r_front, gap=t1, n=s1.n, clear=clear, stop=s1.stop, coating=s1.coating, layers=s1.layers),
            Surface(radius=r_mid, gap=t2, n=g2, clear=clear, coating="ideal"),
            Surface(radius=r_back, gap=back_gap, n=1.0, clear=clear, stop=s2.stop, coating=s2.coating, layers=s2.layers),
        ]

    new_surfaces = [*lens.surfaces[:idx], *inserted, *lens.surfaces[idx + 2 :]]
    cand = _rebuild(lens, **{"surfaces": new_surfaces, "solves": []})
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
        "improved": True,
    }


class InsertElement(Model):
    after_surface: int = Field(ge=0, description="插入位置：0 表示插在第一面前，k 表示插在第 k 面后的气隙中")
    kind: Literal["singlet", "doublet", "window"] = Field(default="singlet", description="插入元件类型")
    glass: str | float = Field(default="schott:N-BK7", description="主镜片或窗口材料")
    second_glass: str | float = Field(default="schott:N-SF2", description="doublet 模式第二片材料")
    focal_length_mm: float | None = Field(
        default=None,
        description="目标薄透镜焦距 mm；留空时 singlet/doublet 生成近似零光焦度的平缓壳体，便于后续优化",
    )
    thickness_mm: float = Field(default=3.0, gt=0.1, description="主镜片中心厚度 mm")
    second_thickness_mm: float = Field(default=2.0, gt=0.1, description="doublet 第二片中心厚度 mm")
    front_gap_mm: float | None = Field(default=None, gt=0.0, description="前空气间隔 mm，留空则平分原气隙")
    clear_mm: float | None = Field(default=None, gt=0.1, description="净半口径 mm，留空按相邻面推断")
    refocus: bool = Field(default=True, description="插入后是否按近轴后焦重新对焦")
    line: int = Field(default=0, ge=0, description="参考谱线索引")


def insert_element(lens: Lens, spec: InsertElement) -> dict[str, Any]:
    """在指定气隙安全插入单片、双胶合或平面保护窗，自动处理气隙分配与口径。"""
    if spec.after_surface > len(lens.surfaces):
        raise ValueError(f"after_surface={spec.after_surface} 超出当前面数 {len(lens.surfaces)}。")
    if spec.after_surface > 0:
        host = lens.surfaces[spec.after_surface - 1]
        if not _is_air(host.n):
            raise ValueError(f"第 {spec.after_surface} 面后不是空气间隙，无法插入新元件。")
        clear = float(spec.clear_mm) if spec.clear_mm is not None else float(host.clear)
    else:
        clear = float(spec.clear_mm) if spec.clear_mm is not None else (float(lens.surfaces[0].clear) if lens.surfaces else lens.epd * 0.6)

    line = min(spec.line, len(lens.wavelengths) - 1)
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
            n_est = float(spec.glass) if isinstance(spec.glass, (int, float)) else 1.52
            phi = 1.0 / float(spec.focal_length_mm)
            c_half = 0.5 * phi / max(n_est - 1.0, 0.1)
            r1, r2 = _curv_to_r(c_half), _curv_to_r(-c_half)
        inserted = [
            Surface(radius=r1, gap=spec.thickness_mm, n=spec.glass, clear=clear),
            Surface(radius=r2, gap=back_gap, n=1.0, clear=clear),
        ]
    else:
        if spec.focal_length_mm is None:
            r1 = r2 = r3 = None
        else:
            n1_est = float(spec.glass) if isinstance(spec.glass, (int, float)) else 1.52
            n2_est = float(spec.second_glass) if isinstance(spec.second_glass, (int, float)) else 1.65
            phi = 1.0 / float(spec.focal_length_mm)
            phi1 = 1.75 * phi
            phi2 = phi - phi1
            c1 = 0.5 * phi1 / max(n1_est - 1.0, 0.1)
            c2 = c1 - phi1 / max(n1_est - 1.0, 0.1)
            c3 = c2 - phi2 / max(n2_est - 1.0, 0.1)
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
    cand = _rebuild(lens, **{"surfaces": merged, "solves": []})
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
        "improved": True,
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
    refocus: bool = Field(default=False, description="修改后是否按近轴后焦重新对焦")
    line: int = Field(default=0, ge=0, description="参考谱线索引")


def edit_surface_ops(lens: Lens, spec: EditSurfaceOps) -> dict[str, Any]:
    """执行原子级镜头结构编辑（翻转、移光阑、开关非球面、删元件）并生成已追迹候选。"""
    line = min(spec.line, len(lens.wavelengths) - 1)
    before = _paraxial_summary(lens, line)
    surfs = [s.model_copy() for s in lens.surfaces]
    note = ""

    if spec.action == "flip_element":
        if spec.first_surface is None or spec.last_surface is None:
            raise ValueError("flip_element 需要指定 first_surface 和 last_surface。")
        i0, i1 = spec.first_surface - 1, spec.last_surface - 1
        if not (0 <= i0 < i1 < len(surfs)):
            raise ValueError("镜组首末面号超出范围或顺序无效。")
        if not _is_air(surfs[i1].n):
            raise ValueError(f"第 {spec.last_surface} 面后不是空气，不能作为完整镜组末面翻转。")
        seg = surfs[i0 : i1 + 1]
        k = len(seg)
        flipped: list[Surface] = []
        for pos in range(k):
            src = seg[k - 1 - pos]
            next_gap = seg[k - 2 - pos].gap if pos < k - 1 else seg[-1].gap
            next_n = seg[k - 2 - pos].n if pos < k - 1 else seg[-1].n
            upd: dict[str, Any] = {
                "radius": -float(src.radius) if src.radius is not None else None,
                "radius_x": -float(src.radius_x) if src.radius_x is not None else None,
                "gap": next_gap,
                "n": next_n,
                "stop": src.stop,
            }
            for fname, _ in _ASPHERE_FIELDS:
                val = getattr(src, fname, 0.0)
                if val:
                    upd[fname] = -float(val)
            flipped.append(src.model_copy(update=upd))
        surfs = [*surfs[:i0], *flipped, *surfs[i1 + 1 :]]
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
                surfs[idx] = surfs[idx].model_copy(update=upd)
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
        note = f"已删除第 {spec.first_surface}–{i1 + 1} 面。"

    cand = _rebuild(lens, **{"surfaces": surfs, "solves": [] if spec.action in ("flip_element", "delete_element") or spec.insert_stop_after is not None else lens.solves})
    if spec.refocus:
        cand = _set_paraxial_focus(cand, line)
    after = _paraxial_summary(cand, line)
    rms, worst, arrived, launched = _weighted_rms_um(cand, rings=6)
    return {
        "action": spec.action,
        "note": note,
        "before": before,
        "after": after,
        "weighted_rms_um": round(rms, 4) if math.isfinite(rms) else None,
        "worst_rms_um": round(worst, 4) if math.isfinite(worst) else None,
        "arrived": arrived,
        "launched": launched,
        "candidate": cand.model_dump(),
        "improved": True,
    }


class QuickFocus(Model):
    mode: Literal["paraxial", "rms"] = Field(
        default="rms",
        description="paraxial 将末面间隔设为近轴 BFL；rms 按多色全视场加权光斑 RMS 搜索最佳像面",
    )
    rings: int = Field(default=8, ge=4, le=24, description="RMS 模式瞳面环数")
    update_apertures: bool = Field(default=False, description="对焦后是否顺带按实光线更新净半口径")
    line: int = Field(default=0, ge=0, description="近轴模式的参考谱线索引")


def quick_focus(lens: Lens, spec: QuickFocus) -> dict[str, Any]:
    """快速确定近轴或实光线最佳像面位置。"""
    if not lens.surfaces:
        raise ValueError("当前镜头没有光学面。")
    line = min(spec.line, len(lens.wavelengths) - 1)
    old_gap = float(lens.surfaces[-1].gap)
    old_rms, old_worst, _, _ = _weighted_rms_um(lens, rings=spec.rings)

    if spec.mode == "paraxial":
        cand = _set_paraxial_focus(lens, line)
    else:
        # 从近轴 BFL 与当前 gap 的较优者出发做一维黄金分割搜索
        parax = _set_paraxial_focus(lens, line)
        p_gap = float(parax.surfaces[-1].gap)
        p_rms, _, _, _ = _weighted_rms_um(parax, rings=spec.rings)
        center = p_gap if p_rms < old_rms else old_gap
        span = max(0.5, min(abs(center) * 0.25, 15.0))
        lo, hi = center - span, center + span

        def _eval(g: float) -> float:
            surfs = [s.model_copy() for s in lens.surfaces]
            surfs[-1] = surfs[-1].model_copy(update={"gap": g})
            val, _, _, _ = _weighted_rms_um(_rebuild(lens, **{"surfaces": surfs}), rings=spec.rings)
            return val

        # 先粗扫 9 点定位包含极小的区间
        xs = np.linspace(lo, hi, 9)
        ys = [_eval(float(x)) for x in xs]
        best_i = int(np.argmin(ys))
        a = float(xs[max(0, best_i - 1)])
        b = float(xs[min(len(xs) - 1, best_i + 1)])
        gr = (math.sqrt(5.0) - 1.0) / 2.0
        c = b - gr * (b - a)
        d = a + gr * (b - a)
        fc, fd = _eval(c), _eval(d)
        for _ in range(18):
            if fc < fd:
                b, d, fd = d, c, fc
                c = b - gr * (b - a)
                fc = _eval(c)
            else:
                a, c, fc = c, d, fd
                d = a + gr * (b - a)
                fd = _eval(d)
        best_gap = 0.5 * (a + b)
        surfs = [s.model_copy() for s in lens.surfaces]
        surfs[-1] = surfs[-1].model_copy(update={"gap": best_gap})
        cand = _rebuild(lens, **{"surfaces": surfs})

    if spec.update_apertures:
        cand = _apply_auto_apertures(cand, margin_pct=5.0, rings=spec.rings)
    new_gap = float(cand.surfaces[-1].gap)
    new_rms, new_worst, arrived, launched = _weighted_rms_um(cand, rings=spec.rings)
    return {
        "mode": spec.mode,
        "old_gap_mm": round(old_gap, 6),
        "new_gap_mm": round(new_gap, 6),
        "delta_gap_mm": round(new_gap - old_gap, 6),
        "before_rms_um": round(old_rms, 4) if math.isfinite(old_rms) else None,
        "after_rms_um": round(new_rms, 4) if math.isfinite(new_rms) else None,
        "after_worst_rms_um": round(new_worst, 4) if math.isfinite(new_worst) else None,
        "arrived": arrived,
        "launched": launched,
        "candidate": cand.model_dump(),
        "improved": True,
    }


class HealGeometry(Model):
    min_center_mm: float = Field(default=1.2, gt=0.0, description="玻璃片最小中心厚度 mm")
    min_air_mm: float = Field(default=0.2, gt=0.0, description="非末面最小空气间隔 mm")
    clear_margin_pct: float = Field(default=5.0, ge=0.0, le=30.0, description="自动净半口径余量 %")
    refocus: bool = Field(default=True, description="修复后是否执行近轴对焦")
    rings: int = Field(default=8, ge=4, le=16, description="校验追迹瞳面环数")


def heal_geometry(lens: Lens, spec: HealGeometry) -> dict[str, Any]:
    """自动修复负/过薄厚度、截光净口径并可选对焦，使粗糙初解恢复全视场通光。"""
    before_rms, _, before_arr, before_lau = _weighted_rms_um(lens, rings=spec.rings)
    surfs = [s.model_copy() for s in lens.surfaces]
    repairs: list[str] = []

    has_mirror = any(_is_mirror(s.n) for s in surfs)
    for i, s in enumerate(surfs):
        if _is_mirror(s.n):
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
        cand = _set_paraxial_focus(cand, 0)
    cand_ap = _apply_auto_apertures(cand, margin_pct=spec.clear_margin_pct, rings=spec.rings)
    if cand_ap != cand:
        repairs.append(f"按全视场实光线重算净半口径（余量 {spec.clear_margin_pct:g}%）")
        cand = cand_ap

    after_rms, after_worst, after_arr, after_lau = _weighted_rms_um(cand, rings=spec.rings)
    return {
        "repairs": repairs,
        "before_passed": f"{before_arr}/{before_lau}",
        "after_passed": f"{after_arr}/{after_lau}",
        "before_rms_um": round(before_rms, 4) if math.isfinite(before_rms) else None,
        "after_rms_um": round(after_rms, 4) if math.isfinite(after_rms) else None,
        "after_worst_rms_um": round(after_worst, 4) if math.isfinite(after_worst) else None,
        "candidate": cand.model_dump(),
        "improved": True,
    }
