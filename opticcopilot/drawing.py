"""制造工程输出：ISO 10110 镜片元件工程图（SVG/PDF）、矢高表（CSV）与 2D DXF 轮廓导出。"""

from __future__ import annotations

import base64
import csv
import io
import math
from html import escape
from typing import Literal

import ezdxf
import numpy as np
from pydantic import Field

from .imaging import optic
from .model import (
    Lens,
    Model,
    effective_mechanical_radii,
    optical_elements,
    surface_frames,
)

IsoGrade = Literal["commercial", "precision", "high_precision"]

_ISO_SPECS: dict[str, dict[str, str | float]] = {
    "commercial": {
        "label": "Commercial (ISO 10110)",
        "stress": "0/10",
        "bubbles": "1/3×0.25",
        "homogeneity": "2/1;1",
        "form": "3/5(1)",
        "centering": "4/3'",
        "imperfections": "5/3×0.16",
        "dia_tol_mm": 0.10,
        "ct_tol_mm": 0.10,
    },
    "precision": {
        "label": "Precision (ISO 10110)",
        "stress": "0/5",
        "bubbles": "1/2×0.16",
        "homogeneity": "2/2;2",
        "form": "3/3(0.5)",
        "centering": "4/1'",
        "imperfections": "5/2×0.10",
        "dia_tol_mm": 0.05,
        "ct_tol_mm": 0.05,
    },
    "high_precision": {
        "label": "High Precision (ISO 10110)",
        "stress": "0/2",
        "bubbles": "1/1×0.10",
        "homogeneity": "2/3;3",
        "form": "3/1(0.25)",
        "centering": "4/0.5'",
        "imperfections": "5/1×0.063",
        "dia_tol_mm": 0.02,
        "ct_tol_mm": 0.02,
    },
}


class SagTable(Model):
    surface: int | None = Field(
        default=None,
        ge=1,
        description="指定面号（从 1 开始）；留空时返回全部光学面的矢高汇总与矢高表",
    )
    step_mm: float | None = Field(
        default=None,
        gt=0,
        description="径向采样步长（mm）；留空时按半口径均分 points 点",
    )
    points: int = Field(default=25, ge=5, le=201, description="径向采样点数")
    use_mechanical: bool = Field(
        default=False,
        description="是否采样到机械半直径 mech（默认采样到净半口径 clear）",
    )


class ElementDrawing(Model):
    element: int = Field(default=1, ge=1, description="元件编号（从 1 开始，支持单片与胶合件）")
    grade: IsoGrade = Field(default="precision", description="ISO 10110 公差等级")
    line: int = Field(default=0, ge=0, description="参考波长索引（用于折射率标注）")
    include_pdf: bool = Field(default=True, description="是否同步生成矢量 PDF（Base64）")


class ExportDxf(Model):
    scope: Literal["system", "element"] = Field(
        default="system",
        description="system 导出全系统二维光路截面，element 导出指定元件轮廓",
    )
    element: int | None = Field(default=None, ge=1, description="scope=element 时的元件编号（从 1 开始）")
    line: int = Field(default=0, ge=0, description="参考波长索引")
    samples_per_surface: int = Field(default=65, ge=17, le=257, description="每面截面轮廓采样点数")
    include_rays: bool = Field(default=True, description="scope=system 时是否包含轴上与最大视场实光线")


def _safe_sag(surface, r: float) -> float:
    val = float(surface.sag(float(r)))
    if not math.isfinite(val):
        raise ValueError(f"径向高度 {r:.4f} mm 超出面形有效定义域。")
    return val


def _safe_slope_deg(surface, r: float) -> float:
    if surface.is_freeform:
        h = 1e-4
        s1 = _safe_sag(surface, r + h)
        s0 = _safe_sag(surface, max(0.0, r - h))
        dr = (r + h) - max(0.0, r - h)
        slope = (s1 - s0) / max(dr, 1e-9)
    else:
        slope = float(surface.sag_slope(float(r)))
    return math.degrees(math.atan(slope))


def _bfs_sag(r: float, r_bfs: float | None) -> float:
    if r_bfs is None or abs(r_bfs) > 1e12:
        return 0.0
    u = r / r_bfs
    rad = 1.0 - u * u
    if rad < 0.0:
        return 0.0
    return (r * r / r_bfs) / (1.0 + math.sqrt(rad))


def sag_table(lens: Lens, spec: SagTable) -> dict:
    """生成光学面矢高表（含最佳拟合球面 BFS 半径、非球面偏离量 μm 与局部斜率 °）及 CSV。"""
    mech_radii = effective_mechanical_radii(lens, 0)
    if spec.surface is not None:
        if spec.surface > len(lens.surfaces):
            raise ValueError(f"面号 S{spec.surface} 超出镜头总面数 {len(lens.surfaces)}。")
        if lens.surfaces[spec.surface - 1].is_coordinate_break:
            raise ValueError(f"S{spec.surface} 是坐标断点，没有实体面形矢高。")
        indices = [spec.surface - 1]
    else:
        indices = [i for i, s in enumerate(lens.surfaces) if not s.is_coordinate_break]

    tables = []
    csv_buf = io.StringIO()
    writer = csv.writer(csv_buf)
    writer.writerow(["Surface", "r_mm", "sag_mm", "bfs_sag_mm", "asphere_departure_um", "slope_deg"])

    for idx in indices:
        surf = lens.surfaces[idx]
        r_max = float(mech_radii[idx] if (spec.use_mechanical and mech_radii[idx] is not None) else surf.clear)
        if spec.step_mm is not None:
            n_steps = max(1, int(math.floor(r_max / spec.step_mm)))
            radii = [round(k * spec.step_mm, 8) for k in range(n_steps + 1)]
            if radii[-1] < r_max - 1e-9:
                radii.append(r_max)
        else:
            radii = [float(v) for v in np.linspace(0.0, r_max, spec.points)]

        # 计算最佳拟合球面半径 R_BFS（过顶点与边缘 (r_max, z_max)）
        z_max = _safe_sag(surf, r_max)
        r_bfs = (r_max * r_max + z_max * z_max) / (2.0 * z_max) if abs(z_max) > 1e-12 else None

        rows = []
        max_dep_um = 0.0
        for r in radii:
            z = _safe_sag(surf, r)
            z_bfs = _bfs_sag(r, r_bfs)
            dep_um = (z - z_bfs) * 1000.0
            slope_deg = _safe_slope_deg(surf, r)
            if abs(dep_um) > abs(max_dep_um):
                max_dep_um = dep_um
            rows.append({
                "r_mm": r,
                "sag_mm": z,
                "bfs_sag_mm": z_bfs,
                "asphere_departure_um": dep_um,
                "slope_deg": slope_deg,
            })
            writer.writerow([f"S{idx + 1}", f"{r:.6f}", f"{z:.6f}", f"{z_bfs:.6f}", f"{dep_um:.4f}", f"{slope_deg:.4f}"])

        tables.append({
            "surface": idx + 1,
            "surface_type": surf.surface_type,
            "radius_mm": surf.radius,
            "conic": float(surf.conic),
            "r_max_mm": r_max,
            "sag_at_edge_mm": z_max,
            "best_fit_sphere_mm": r_bfs,
            "max_asphere_departure_um": max_dep_um,
            "rows": rows,
        })

    return {
        "lens_name": lens.name,
        "use_mechanical": spec.use_mechanical,
        "surface_count": len(tables),
        "tables": tables,
        "csv": csv_buf.getvalue(),
    }


def _surface_material_label(lens: Lens, surf_idx: int, line: int) -> str:
    s = lens.surfaces[surf_idx]
    if isinstance(s.n, str) and s.n:
        return s.n
    return f"n={s.index(line):.5f}"


def _format_radius(r: float | None) -> str:
    if r is None or abs(r) > 1e9:
        return "∞ (Flat)"
    kind = "CX" if r > 0 else "CC"
    return f"R {r:.3f} ({kind})"


def _element_geometry(lens: Lens, element_no: int, line: int) -> dict:
    elems = optical_elements(lens, line)
    if not elems:
        raise ValueError("当前镜头未识别到有效玻璃透镜元件。")
    if element_no < 1 or element_no > len(elems):
        raise ValueError(f"元件编号 {element_no} 超出范围（共 {len(elems)} 个元件）。")
    elem = elems[element_no - 1]
    surf_nos = elem["surfaces"]
    r_mech = float(elem["mech_mm"])
    diameter_mm = 2.0 * r_mech

    # 计算各面相对于元件前顶点的 Z 偏移
    z_vertices = [0.0]
    for s_no in surf_nos[:-1]:
        z_vertices.append(z_vertices[-1] + float(lens.surfaces[s_no - 1].gap))

    sub_elements = []
    for k in range(len(surf_nos) - 1):
        s_front = lens.surfaces[surf_nos[k] - 1]
        s_back = lens.surfaces[surf_nos[k + 1] - 1]
        ct = float(s_front.gap)
        z_f_edge = _safe_sag(s_front, r_mech)
        z_b_edge = _safe_sag(s_back, r_mech)
        et = ct + z_b_edge - z_f_edge
        sub_elements.append({
            "front_surface": surf_nos[k],
            "back_surface": surf_nos[k + 1],
            "material": _surface_material_label(lens, surf_nos[k] - 1, line),
            "index": float(s_front.index(line)),
            "center_thickness_mm": ct,
            "edge_thickness_mm": et,
        })

    # 汇总各面参数与截面点列
    ys = np.linspace(-r_mech, r_mech, 65)
    surface_profiles = []
    for s_no, z0 in zip(surf_nos, z_vertices, strict=True):
        s = lens.surfaces[s_no - 1]
        pts = [(float(z0 + _safe_sag(s, float(y))), float(y)) for y in ys]
        surface_profiles.append({
            "surface": s_no,
            "surface_type": s.surface_type,
            "radius_mm": s.radius,
            "conic": float(s.conic),
            "clear_diameter_mm": 2.0 * float(s.clear),
            "coating": s.coating,
            "vertex_z_mm": z0,
            "sag_edge_mm": _safe_sag(s, r_mech),
            "points": pts,
        })

    total_ct = z_vertices[-1]
    total_et = total_ct + surface_profiles[-1]["sag_edge_mm"] - surface_profiles[0]["sag_edge_mm"]
    return {
        "element": element_no,
        "total_elements": len(elems),
        "is_cemented": len(surf_nos) > 2,
        "surfaces": surf_nos,
        "diameter_mm": diameter_mm,
        "mech_radius_mm": r_mech,
        "clear_max_diameter_mm": 2.0 * float(elem["clear_max_mm"]),
        "total_center_thickness_mm": total_ct,
        "total_edge_thickness_mm": total_et,
        "sub_elements": sub_elements,
        "profiles": surface_profiles,
    }


def _render_iso10110_svg(lens: Lens, geom: dict, grade: IsoGrade, line: int) -> str:
    """生成 A4 横向（842×595 pt）ISO 10110 镜片工程图矢量 SVG。"""
    spec = _ISO_SPECS[grade]
    W, H = 842.0, 595.0
    # 绘图区居中偏上：x ∈ [180, 662], y ∈ [90, 390]
    cx, cy = 421.0, 235.0
    all_z = [p[0] for prof in geom["profiles"] for p in prof["points"]]
    z_min, z_max = min(all_z), max(all_z)
    z_span = max(z_max - z_min, 1.0)
    y_span = max(geom["diameter_mm"], 1.0)
    scale = min(300.0 / z_span, 220.0 / y_span)
    z_mid = 0.5 * (z_min + z_max)

    def sx(z: float) -> float:
        return cx + (z - z_mid) * scale

    def sy(y: float) -> float:
        return cy - y * scale

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.0f} {H:.0f}" width="{W:.0f}" height="{H:.0f}" font-family="DejaVu Sans, Arial, sans-serif">',
        '<defs><pattern id="hatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
        '<line x1="0" y1="0" x2="0" y2="8" stroke="#94a3b8" stroke-width="1"/></pattern></defs>',
        f'<rect x="0" y="0" width="{W:.0f}" height="{H:.0f}" fill="#ffffff"/>',
        f'<rect x="18" y="18" width="{W - 36:.0f}" height="{H - 36:.0f}" fill="none" stroke="#0f172a" stroke-width="1.6"/>',
        f'<text x="32" y="44" font-size="15" font-weight="bold" fill="#0f172a">ISO 10110 LENS ELEMENT DRAWING — {escape(lens.name)} · Element #{geom["element"]}</text>',
        f'<text x="810" y="44" font-size="11" text-anchor="end" fill="#475569">Units: mm · Ref λ = {lens.wavelengths[line]:g} nm · {escape(str(spec["label"]))}</text>',
        f'<line x1="18" y1="54" x2="{W - 18:.0f}" y2="54" stroke="#cbd5e1" stroke-width="1"/>',
        # 光轴中心线
        f'<line x1="160" y1="{cy:.1f}" x2="682" y2="{cy:.1f}" stroke="#64748b" stroke-width="1" stroke-dasharray="10,4,2,4"/>',
    ]

    # 绘制每个子片封闭轮廓并填充剖面线
    profiles = geom["profiles"]
    for k in range(len(profiles) - 1):
        p_front = profiles[k]["points"]
        p_back = list(reversed(profiles[k + 1]["points"]))
        poly_pts = p_front + p_back
        d_str = "M " + " L ".join(f"{sx(z):.2f},{sy(y):.2f}" for z, y in poly_pts) + " Z"
        parts.append(f'<path d="{d_str}" fill="url(#hatch)" fill-opacity="0.45" stroke="#0f172a" stroke-width="1.8"/>')

    # 外径尺寸标注（右侧）
    r_mech = geom["mech_radius_mm"]
    x_dim_dia = sx(z_max) + 42.0
    y_top, y_bot = sy(r_mech), sy(-r_mech)
    parts.extend([
        f'<line x1="{sx(profiles[-1]["points"][-1][0]):.1f}" y1="{y_top:.1f}" x2="{x_dim_dia + 8:.1f}" y2="{y_top:.1f}" stroke="#334155" stroke-width="0.8"/>',
        f'<line x1="{sx(profiles[-1]["points"][0][0]):.1f}" y1="{y_bot:.1f}" x2="{x_dim_dia + 8:.1f}" y2="{y_bot:.1f}" stroke="#334155" stroke-width="0.8"/>',
        f'<line x1="{x_dim_dia:.1f}" y1="{y_top:.1f}" x2="{x_dim_dia:.1f}" y2="{y_bot:.1f}" stroke="#0f172a" stroke-width="1"/>',
        f'<text x="{x_dim_dia + 10:.1f}" y="{cy + 4:.1f}" font-size="11" fill="#0f172a">Ø {geom["diameter_mm"]:.3f} ± {spec["dia_tol_mm"]:.2f}</text>',
    ])

    # 中心厚度尺寸标注（下方）
    y_dim_ct = y_bot + 34.0
    x_v0, x_v1 = sx(0.0), sx(geom["total_center_thickness_mm"])
    parts.extend([
        f'<line x1="{x_v0:.1f}" y1="{cy:.1f}" x2="{x_v0:.1f}" y2="{y_dim_ct + 6:.1f}" stroke="#94a3b8" stroke-width="0.7" stroke-dasharray="3,3"/>',
        f'<line x1="{x_v1:.1f}" y1="{cy:.1f}" x2="{x_v1:.1f}" y2="{y_dim_ct + 6:.1f}" stroke="#94a3b8" stroke-width="0.7" stroke-dasharray="3,3"/>',
        f'<line x1="{x_v0:.1f}" y1="{y_dim_ct:.1f}" x2="{x_v1:.1f}" y2="{y_dim_ct:.1f}" stroke="#0f172a" stroke-width="1"/>',
        f'<text x="{0.5 * (x_v0 + x_v1):.1f}" y="{y_dim_ct + 14:.1f}" font-size="11" text-anchor="middle" fill="#0f172a">CT {geom["total_center_thickness_mm"]:.3f} ± {spec["ct_tol_mm"]:.2f}  (ET {geom["total_edge_thickness_mm"]:.3f})</text>',
    ])

    # 左右面与材料 ISO 10110 规范三栏表（底部 y ∈ [410, 565]）
    y_tab = 415.0
    cols = [
        ("Left Surface (S" + str(profiles[0]["surface"]) + ")", [
            f"Radius: {_format_radius(profiles[0]['radius_mm'])}",
            f"Conic k: {profiles[0]['conic']:.4f}" if abs(profiles[0]["conic"]) > 1e-9 else "Type: Spherical / Flat",
            f"Clear Øe: {profiles[0]['clear_diameter_mm']:.3f} mm",
            f"Coating: {profiles[0]['coating']}",
            f"Form: {spec['form']}   Centering: {spec['centering']}",
            f"Imperfections: {spec['imperfections']}",
        ]),
        ("Material & Element Spec", [
            " + ".join(se["material"] for se in geom["sub_elements"]),
            "n = " + " / ".join(f"{se['index']:.5f}" for se in geom["sub_elements"]),
            f"Outer Ø: {geom['diameter_mm']:.3f} ± {spec['dia_tol_mm']:.2f} mm",
            f"CT: {geom['total_center_thickness_mm']:.3f} mm   ET: {geom['total_edge_thickness_mm']:.3f} mm",
            f"Stress: {spec['stress']}   Bubbles: {spec['bubbles']}",
            f"Homogeneity/Striae: {spec['homogeneity']}",
        ]),
        ("Right Surface (S" + str(profiles[-1]["surface"]) + ")", [
            f"Radius: {_format_radius(profiles[-1]['radius_mm'])}",
            f"Conic k: {profiles[-1]['conic']:.4f}" if abs(profiles[-1]["conic"]) > 1e-9 else "Type: Spherical / Flat",
            f"Clear Øe: {profiles[-1]['clear_diameter_mm']:.3f} mm",
            f"Coating: {profiles[-1]['coating']}",
            f"Form: {spec['form']}   Centering: {spec['centering']}",
            f"Imperfections: {spec['imperfections']}",
        ]),
    ]
    col_w = (W - 60.0) / 3.0
    for ci, (title, lines_txt) in enumerate(cols):
        x0 = 30.0 + ci * col_w
        parts.append(f'<rect x="{x0:.1f}" y="{y_tab:.1f}" width="{col_w - 8:.1f}" height="146" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1"/>')
        parts.append(f'<rect x="{x0:.1f}" y="{y_tab:.1f}" width="{col_w - 8:.1f}" height="22" fill="#e2e8f0" stroke="#cbd5e1" stroke-width="1"/>')
        parts.append(f'<text x="{x0 + 8:.1f}" y="{y_tab + 15:.1f}" font-size="11" font-weight="bold" fill="#0f172a">{escape(title)}</text>')
        for li, txt in enumerate(lines_txt):
            parts.append(f'<text x="{x0 + 8:.1f}" y="{y_tab + 40 + li * 17:.1f}" font-size="10.5" fill="#1e293b">{escape(txt)}</text>')

    parts.append("</svg>")
    return "\n".join(parts)


def _pdf_escape(text: str) -> str:
    clean = "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in text)
    return clean.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _render_iso10110_pdf(lens: Lens, geom: dict, grade: IsoGrade, line: int) -> bytes:
    """零额外依赖生成标准 A4 横向（842×595 pt）矢量 PDF 工程图。"""
    spec = _ISO_SPECS[grade]
    W, H = 842.0, 595.0
    cx, cy = 421.0, 355.0  # PDF 坐标系 Y 轴向上

    all_z = [p[0] for prof in geom["profiles"] for p in prof["points"]]
    z_min, z_max = min(all_z), max(all_z)
    z_span = max(z_max - z_min, 1.0)
    y_span = max(geom["diameter_mm"], 1.0)
    scale = min(300.0 / z_span, 220.0 / y_span)
    z_mid = 0.5 * (z_min + z_max)

    def px(z: float) -> float:
        return cx + (z - z_mid) * scale

    def py(y: float) -> float:
        return cy + y * scale

    ops: list[str] = []
    # 外框与标题栏
    ops.append("0.06 0.09 0.16 RG 1.4 w 18 18 806 559 re S")
    ops.append("0.80 0.84 0.88 RG 0.8 w 18 540 m 824 540 l S")
    hdr_left = _pdf_escape(f"ISO 10110 LENS ELEMENT DRAWING - {lens.name} - Element #{geom['element']}")
    hdr_right = _pdf_escape(f"Units: mm | Ref {lens.wavelengths[line]:g} nm | {spec['label']}")
    ops.append(f"BT /F1 13 Tf 30 554 Td ({hdr_left}) Tj ET")
    ops.append(f"BT /F1 9 Tf 560 554 Td ({hdr_right}) Tj ET")

    # 光轴中心线
    ops.append(f"0.40 0.45 0.55 RG 0.8 w [8 4 2 4] 0 d 160 {cy:.2f} m 682 {cy:.2f} l S [] 0 d")

    # 镜片剖面矢量路径
    profiles = geom["profiles"]
    ops.append("0.06 0.09 0.16 RG 0.93 0.96 0.99 rg 1.5 w")
    for k in range(len(profiles) - 1):
        poly_pts = profiles[k]["points"] + list(reversed(profiles[k + 1]["points"]))
        seg = [f"{px(poly_pts[0][0]):.2f} {py(poly_pts[0][1]):.2f} m"]
        for z, y in poly_pts[1:]:
            seg.append(f"{px(z):.2f} {py(y):.2f} l")
        seg.append("h B")
        ops.append(" ".join(seg))

    # 外径与中心厚度尺寸
    r_mech = geom["mech_radius_mm"]
    x_dim = px(z_max) + 40.0
    ops.append(f"0.2 0.25 0.35 RG 0.8 w {x_dim:.1f} {py(-r_mech):.1f} m {x_dim:.1f} {py(r_mech):.1f} l S")
    od_txt = _pdf_escape(f"OD {geom['diameter_mm']:.3f} +/- {spec['dia_tol_mm']:.2f}")
    ops.append(f"0 0 0 rg BT /F1 10 Tf {x_dim + 8:.1f} {cy:.1f} Td ({od_txt}) Tj ET")
    ct_txt = _pdf_escape(f"CT {geom['total_center_thickness_mm']:.3f} +/- {spec['ct_tol_mm']:.2f}  ET {geom['total_edge_thickness_mm']:.3f}")
    ops.append(f"BT /F1 10 Tf {cx - 75:.1f} {py(-r_mech) - 26:.1f} Td ({ct_txt}) Tj ET")

    # 底部三栏 ISO 10110 表格（PDF 坐标 y ∈ [34, 180]）
    cols = [
        (f"Left Surface (S{profiles[0]['surface']})", [
            f"Radius: {_format_radius(profiles[0]['radius_mm']).replace('∞', 'INF')}",
            f"Clear Dia: {profiles[0]['clear_diameter_mm']:.3f} mm",
            f"Coating: {profiles[0]['coating']}",
            f"Form: {spec['form']}  Centering: {spec['centering']}",
            f"Imperfections: {spec['imperfections']}",
        ]),
        ("Material & Element", [
            " + ".join(se["material"] for se in geom["sub_elements"]),
            "n = " + " / ".join(f"{se['index']:.5f}" for se in geom["sub_elements"]),
            f"OD: {geom['diameter_mm']:.3f} mm  CT: {geom['total_center_thickness_mm']:.3f} mm",
            f"Stress: {spec['stress']}  Bubbles: {spec['bubbles']}",
            f"Homogeneity: {spec['homogeneity']}",
        ]),
        (f"Right Surface (S{profiles[-1]['surface']})", [
            f"Radius: {_format_radius(profiles[-1]['radius_mm']).replace('∞', 'INF')}",
            f"Clear Dia: {profiles[-1]['clear_diameter_mm']:.3f} mm",
            f"Coating: {profiles[-1]['coating']}",
            f"Form: {spec['form']}  Centering: {spec['centering']}",
            f"Imperfections: {spec['imperfections']}",
        ]),
    ]
    col_w = (W - 60.0) / 3.0
    for ci, (title, rows_txt) in enumerate(cols):
        x0 = 30.0 + ci * col_w
        ops.append(f"0.75 0.80 0.85 RG 0.8 w {x0:.1f} 34 {col_w - 8:.1f} 140 re S")
        ops.append(f"0 0 0 rg BT /F1 10 Tf {x0 + 8:.1f} 156 Td ({_pdf_escape(title)}) Tj ET")
        for ri, txt in enumerate(rows_txt):
            ops.append(f"BT /F1 9 Tf {x0 + 8:.1f} {134 - ri * 18:.1f} Td ({_pdf_escape(txt)}) Tj ET")

    stream = "\n".join(ops).encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        f"5 0 obj << /Length {len(stream)} >> stream\n".encode("latin-1") + stream + b"\nendstream endobj\n",
    ]
    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(buf.tell())
        buf.write(obj)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("latin-1"))
    buf.write(f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1"))
    return buf.getvalue()


def element_drawing(lens: Lens, spec: ElementDrawing) -> dict:
    """生成指定镜片元件的 ISO 10110 工程图（SVG + 可选矢量 PDF）与几何公差数据。"""
    if spec.line >= len(lens.wavelengths):
        raise ValueError("所选谱线超出波长表。")
    geom = _element_geometry(lens, spec.element, spec.line)
    svg = _render_iso10110_svg(lens, geom, spec.grade, spec.line)
    pdf_b64 = None
    if spec.include_pdf:
        pdf_bytes = _render_iso10110_pdf(lens, geom, spec.grade, spec.line)
        pdf_b64 = base64.b64encode(pdf_bytes).decode("ascii")

    iso = _ISO_SPECS[spec.grade]
    return {
        "lens_name": lens.name,
        "element": geom["element"],
        "total_elements": geom["total_elements"],
        "is_cemented": geom["is_cemented"],
        "surfaces": geom["surfaces"],
        "grade": spec.grade,
        "wavelength_nm": lens.wavelengths[spec.line],
        "geometry": {
            "diameter_mm": geom["diameter_mm"],
            "clear_max_diameter_mm": geom["clear_max_diameter_mm"],
            "center_thickness_mm": geom["total_center_thickness_mm"],
            "edge_thickness_mm": geom["total_edge_thickness_mm"],
            "sub_elements": geom["sub_elements"],
        },
        "iso10110": dict(iso),
        "svg": svg,
        "pdf_b64": pdf_b64,
    }


def export_dxf(lens: Lens, spec: ExportDxf) -> dict:
    """复用 ezdxf 导出标准 R2010 2D DXF 轮廓（单位 mm），支持全系统光路截面或单片元件轮廓。"""
    if spec.line >= len(lens.wavelengths):
        raise ValueError("所选谱线超出波长表。")

    elems = optical_elements(lens, spec.line)
    if spec.scope == "element":
        if not elems:
            raise ValueError("当前镜头未识别到有效透镜元件。")
        elem_no = spec.element or 1
        if elem_no < 1 or elem_no > len(elems):
            raise ValueError(f"元件编号 {elem_no} 超出范围（共 {len(elems)} 个元件）。")
        selected_elems = [elems[elem_no - 1]]
    else:
        selected_elems = elems

    frames = surface_frames(lens)
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4  # Millimeters
    msp = doc.modelspace()

    for layer_name, color in [
        ("OPTICAL_AXIS", 8),
        ("LENS_PROFILE", 7),
        ("CLEAR_APERTURE", 3),
        ("RAYS", 1),
        ("ANNOTATIONS", 5),
    ]:
        if layer_name not in doc.layers:
            doc.layers.add(layer_name, color=color)

    all_z: list[float] = []
    all_y: list[float] = []

    def _surf_zy_pts(surf_no: int, r_lim: float, n_pts: int) -> list[tuple[float, float]]:
        surf = lens.surfaces[surf_no - 1]
        fr = frames[surf_no - 1]
        ys = np.linspace(-r_lim, r_lim, n_pts)
        pts = []
        for y in ys:
            local = np.array([0.0, float(y), _safe_sag(surf, float(y))], dtype=float)
            glob = fr.origin + fr.rotation @ local
            pts.append((float(glob[2]), float(glob[1])))
        return pts

    # 1. 导出每个玻璃元件的闭合 2D 轮廓多段线
    for elem in selected_elems:
        surf_nos = elem["surfaces"]
        r_mech = float(elem["mech_mm"])
        for k in range(len(surf_nos) - 1):
            pts_f = _surf_zy_pts(surf_nos[k], r_mech, spec.samples_per_surface)
            pts_b = list(reversed(_surf_zy_pts(surf_nos[k + 1], r_mech, spec.samples_per_surface)))
            poly = pts_f + pts_b
            msp.add_lwpolyline(poly, close=True, dxfattribs={"layer": "LENS_PROFILE"})
            for z, y in poly:
                all_z.append(z)
                all_y.append(y)
        # 标注净口径刻度
        for s_no in surf_nos:
            ca = float(lens.surfaces[s_no - 1].clear)
            fr = frames[s_no - 1]
            for sign in (-1.0, 1.0):
                z_ca = float((fr.origin + fr.rotation @ np.array([0.0, sign * ca, _safe_sag(lens.surfaces[s_no - 1], sign * ca)]))[2])
                msp.add_line((z_ca - 0.3, sign * ca), (z_ca + 0.3, sign * ca), dxfattribs={"layer": "CLEAR_APERTURE"})

    # 2. 全系统模式下导出像面线与实光线（复用 Optiland 追迹）
    if spec.scope == "system":
        img_fr = frames[-1]
        img_z = float(img_fr.origin[2])
        img_h = max(all_y, default=10.0)
        msp.add_line((img_z, -img_h), (img_z, img_h), dxfattribs={"layer": "ANNOTATIONS"})
        all_z.append(img_z)

        if spec.include_rays:
            try:
                system = optic(lens, spec.line)
                field_coords = system.fields.get_field_coords()
                pick_fields = [0] if len(field_coords) <= 1 else [0, len(field_coords) - 1]
                py_rays = np.array([-1.0, 0.0, 1.0], dtype=float)
                px_rays = np.zeros_like(py_rays)
                for fi in pick_fields:
                    hx, hy = field_coords[fi]
                    system.trace_generic(float(hx), float(hy), px_rays, py_rays, system.primary_wavelength)
                    zs = np.asarray(system.surfaces.z, dtype=float)
                    ys = np.asarray(system.surfaces.y, dtype=float)
                    intens = np.asarray(system.surfaces.intensity, dtype=float)
                    for r in range(len(py_rays)):
                        ray_pts = []
                        for si in range(1, zs.shape[0]):
                            if intens[si, r] > 0 and np.isfinite(zs[si, r]) and np.isfinite(ys[si, r]):
                                ray_pts.append((float(zs[si, r]), float(ys[si, r])))
                            else:
                                break
                        if len(ray_pts) >= 2:
                            msp.add_lwpolyline(ray_pts, close=False, dxfattribs={"layer": "RAYS"})
            except Exception:
                pass

    z_lo = (min(all_z) - 2.0) if all_z else 0.0
    z_hi = (max(all_z) + 2.0) if all_z else 10.0
    y_lo = min(all_y) if all_y else -5.0
    y_hi = max(all_y) if all_y else 5.0
    msp.add_line((z_lo, 0.0), (z_hi, 0.0), dxfattribs={"layer": "OPTICAL_AXIS"})

    dxf_stream = io.StringIO()
    doc.write(dxf_stream)
    dxf_text = dxf_stream.getvalue()
    dxf_b64 = base64.b64encode(dxf_text.encode("utf-8")).decode("ascii")
    suffix = f"element_{selected_elems[0]['index']}" if spec.scope == "element" else "system"
    return {
        "lens_name": lens.name,
        "scope": spec.scope,
        "element_count": len(selected_elems),
        "filename": f"{suffix}_profile.dxf",
        "layers": ["OPTICAL_AXIS", "LENS_PROFILE", "CLEAR_APERTURE", "RAYS", "ANNOTATIONS"],
        "entity_count": len(msp),
        "bounds_mm": {"z_min": z_lo, "z_max": z_hi, "y_min": y_lo, "y_max": y_hi},
        "dxf_text": dxf_text,
        "dxf_b64": dxf_b64,
    }
