"""二维 (X, Y) 视场解析、四种视场类型定义与精确换算。"""

from __future__ import annotations

import math
from typing import Literal

import numpy as np
from pydantic import Field

from .model import Lens, Model

FieldType = Literal["angle", "object_height", "paraxial_image_height", "real_image_height"]

FIELD_TYPE_UNITS: dict[str, str] = {
    "angle": "°",
    "object_height": "mm",
    "paraxial_image_height": "mm",
    "real_image_height": "mm",
}


def zemax_normalized_fields(points, mode="Radial"):
    """按 OpticStudio 视场表的归一化方式转换为 Hx、Hy。"""
    xy = np.asarray(points, dtype=float)
    if mode == "Radial":
        scale = np.linalg.norm(xy, axis=1).max()
    elif mode == "Rectangular":
        scale = np.abs(xy).max(axis=0)
    else:
        raise ValueError(f"不支持的 OpticStudio 视场归一化方式 {mode}。")
    return np.divide(xy, scale, out=np.zeros_like(xy), where=scale != 0).tolist()


class FieldConversion(Model):
    target_type: FieldType = Field(description="目标视场类型：angle / object_height / paraxial_image_height / real_image_height")
    line: int = Field(default=0, ge=0, description="换算与实像高反求使用的参考谱线索引，从 0 开始")


def _paraxial_chief_scale(lens: Lens, line: int) -> tuple[float, float]:
    """返回 X、Y 两方向由物方量（无限远为 tanθ，有限物距为物高 mm）到当前像面近轴主光线像高的比例因子。"""
    from .imaging import cardinal_points, entrance_pupils, optic

    # 用单轴 0° 基准系统提取近轴基点与入瞳位置，避免循环调用实像高求解。
    base = lens.model_copy(update={"field_type": "angle", "fields": [0.0], "fields_x": None, "field_weights": None})
    sys0 = optic(base, line)
    pts = cardinal_points(base, line, 1, len(base.surfaces), system=sys0)
    pupils = entrance_pupils(base, line, sys0)
    t_img = base.surfaces[-1].gap
    distance = base.object_distance_mm

    scales: list[float] = []
    for axis in ("x", "y"):
        ax = pts["axes"][axis]
        (a, b), (c, d) = ax["abcd"]
        epl = pupils[axis]["epl_mm"]
        if distance is None:
            # 无限远物：主光线过入瞳中心 (z=epl, y=0)，在首面 y1 = -epl*tanθ, u1 = tanθ
            y_n = a * (-epl) + b
            u_n = c * (-epl) + d
            k = y_n + t_img * u_n
        else:
            denom = distance + epl
            if abs(denom) < 1e-12:
                raise ValueError(f"{axis.upper()} 方向物面与入瞳重合，无法定义近轴像高。")
            # 有限物距：物点 y0 的主光线过入瞳中心，u0 = -y0 / (distance + epl)
            u1 = -1.0 / denom
            y1 = 1.0 + distance * u1
            y_n = a * y1 + b * u1
            u_n = c * y1 + d * u1
            k = y_n + t_img * u_n
        if not math.isfinite(k) or abs(k) < 1e-12:
            raise ValueError(f"{axis.upper()} 方向近轴像高比例接近零（可能为无焦系统），无法按近轴像高定义或换算。")
        scales.append(float(k))
    return scales[0], scales[1]


def _trace_real_chief(lens: Lens, line: int, obj_x: float, obj_y: float) -> tuple[float, float]:
    """在指定物方坐标（无限远为度，有限物距为 mm）下用 Optiland 追迹实主光线，返回像面交点 (x, y) mm。"""
    from .imaging import optic

    distance = lens.object_distance_mm
    if distance is None:
        if math.hypot(obj_x, obj_y) >= 89.5:
            raise ValueError("视场角超出有效半球范围。")
        probe_type = "angle"
    else:
        probe_type = "object_height"

    # 构造仅含 (0,0) 与当前试探点的最小镜头，确保 Optiland 正确建立最大视场归一化与瞄准。
    if obj_x == 0.0 and obj_y == 0.0:
        pts_y = [0.0]
        pts_x = None
        hx, hy = 0.0, 0.0
    else:
        pts_y = [0.0, obj_y]
        pts_x = [0.0, float(obj_x)] if (obj_x != 0.0 or obj_y < 0.0) else None
        max_r = math.hypot(obj_x, obj_y)
        hx, hy = obj_x / max_r, obj_y / max_r

    probe = lens.model_copy(update={
        "field_type": probe_type,
        "fields": pts_y,
        "fields_x": pts_x,
        "field_weights": None,
    })
    system = optic(probe, line)
    system.trace_generic(hx, hy, np.array([0.0]), np.array([0.0]), system.primary_wavelength)
    surf = system.surfaces
    x = float(np.asarray(surf.x[-1]).reshape(-1)[0])
    y = float(np.asarray(surf.y[-1]).reshape(-1)[0])
    intensity = float(np.asarray(surf.intensity[-1]).reshape(-1)[0])
    if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(intensity) and intensity > 0):
        raise ValueError(f"主光线在物方坐标 ({obj_x:g}, {obj_y:g}) 处被遮挡或追迹失败。")
    return x, y


def _solve_real_image_height(
    lens: Lens, line: int, target_x: float, target_y: float, init_x: float, init_y: float,
    *, tol_mm: float = 1e-8, max_iter: int = 30
) -> tuple[float, float, float]:
    """用二维阻尼牛顿法反求达到目标实像高 (target_x, target_y) mm 所需的物方坐标，返回 (obj_x, obj_y, residual_mm)。"""
    x, y = float(init_x), float(init_y)
    distance = lens.object_distance_mm
    eps_base = 1e-4

    ix, iy = _trace_real_chief(lens, line, x, y)
    rx, ry = ix - target_x, iy - target_y
    err = math.hypot(rx, ry)
    if err <= tol_mm:
        return x, y, err

    for _ in range(max_iter):
        hx = eps_base * max(1.0, abs(x))
        hy = eps_base * max(1.0, abs(y))
        ix_dx, iy_dx = _trace_real_chief(lens, line, x + hx, y)
        ix_dy, iy_dy = _trace_real_chief(lens, line, x, y + hy)
        j00 = (ix_dx - ix) / hx
        j10 = (iy_dx - iy) / hx
        j01 = (ix_dy - ix) / hy
        j11 = (iy_dy - iy) / hy
        det = j00 * j11 - j01 * j10
        if not math.isfinite(det) or abs(det) < 1e-14:
            raise ValueError(f"实像高 ({target_x:g}, {target_y:g}) mm 处雅可比矩阵奇异，无法收敛。")
        dx = -(j11 * rx - j01 * ry) / det
        dy = -(-j10 * rx + j00 * ry) / det

        # 阻尼线搜索，保证残差单调下降且不越界
        step = 1.0
        accepted = False
        while step >= 1.0 / 64.0:
            nx, ny = x + step * dx, y + step * dy
            if distance is None and math.hypot(nx, ny) >= 89.0:
                step *= 0.5
                continue
            try:
                nix, niy = _trace_real_chief(lens, line, nx, ny)
            except ValueError:
                step *= 0.5
                continue
            nrx, nry = nix - target_x, niy - target_y
            nerr = math.hypot(nrx, nry)
            if nerr < err or nerr <= tol_mm:
                x, y, ix, iy, rx, ry, err = nx, ny, nix, niy, nrx, nry, nerr
                accepted = True
                break
            step *= 0.5
        if not accepted:
            break
        if err <= tol_mm:
            return x, y, err

    if err > 1e-6:
        raise ValueError(
            f"实像高 ({target_x:g}, {target_y:g}) mm 反求未收敛（残差 {err:.3e} mm）。"
        )
    return x, y, err


def resolve_object_fields(lens: Lens, line: int = 0) -> dict:
    """将任意视场类型与二维 (X, Y) 点解析为 Optiland 物方坐标（无限远为度，有限物距为 mm）。"""
    distance = lens.object_distance_mm
    ftype = lens.field_type
    points = lens.field_points()
    opt_type = "angle" if distance is None else "object_height"

    if ftype == "angle":
        if distance is None:
            coords = [(float(x), float(y)) for x, y in points]
        else:
            coords = [
                (float(distance * math.tan(math.radians(x))), float(distance * math.tan(math.radians(y))))
                for x, y in points
            ]
        return {"optiland_type": opt_type, "coords": coords, "residuals_mm": [0.0] * len(coords)}

    if ftype == "object_height":
        if distance is None:
            raise ValueError("物高视场需要有限物距。")
        coords = [(float(x), float(y)) for x, y in points]
        return {"optiland_type": opt_type, "coords": coords, "residuals_mm": [0.0] * len(coords)}

    # paraxial_image_height 或 real_image_height
    kx, ky = _paraxial_chief_scale(lens, line)
    parax_coords: list[tuple[float, float]] = []
    for x, y in points:
        if distance is None:
            ox = math.degrees(math.atan(x / kx))
            oy = math.degrees(math.atan(y / ky))
        else:
            ox = x / kx
            oy = y / ky
        parax_coords.append((float(ox), float(oy)))

    if ftype == "paraxial_image_height":
        return {"optiland_type": opt_type, "coords": parax_coords, "residuals_mm": [0.0] * len(parax_coords)}

    # real_image_height：以近轴解为初值，用 Optiland 实主光线反求
    solved: list[tuple[float, float]] = []
    residuals: list[float] = []
    for (tx, ty), (ix, iy) in zip(points, parax_coords, strict=True):
        ox, oy, res = _solve_real_image_height(lens, line, tx, ty, ix, iy)
        solved.append((ox, oy))
        residuals.append(res)
    return {"optiland_type": opt_type, "coords": solved, "residuals_mm": residuals}


def convert_fields(lens: Lens, spec: FieldConversion) -> dict:
    """在四种视场类型之间精确换算当前镜头的所有视场点。"""
    if spec.line >= len(lens.wavelengths):
        raise ValueError("参考谱线超出当前波长表。")
    distance = lens.object_distance_mm
    target = spec.target_type
    if target == "object_height" and distance is None:
        raise ValueError("物高视场需要有限物距。")

    resolved = resolve_object_fields(lens, lens.field_reference_line)
    obj_coords = resolved["coords"]
    source_points = lens.field_points()

    target_coords: list[tuple[float, float]] = []
    residuals: list[float] = list(resolved["residuals_mm"])

    if target == "angle":
        for ox, oy in obj_coords:
            if distance is None:
                target_coords.append((ox, oy))
            else:
                target_coords.append((math.degrees(math.atan(ox / distance)), math.degrees(math.atan(oy / distance))))
    elif target == "object_height":
        for ox, oy in obj_coords:
            target_coords.append((ox, oy))
    elif target == "paraxial_image_height":
        kx, ky = _paraxial_chief_scale(lens, spec.line)
        for ox, oy in obj_coords:
            if distance is None:
                target_coords.append((kx * math.tan(math.radians(ox)), ky * math.tan(math.radians(oy))))
            else:
                target_coords.append((kx * ox, ky * oy))
    elif target == "real_image_height":
        residuals = []
        for ox, oy in obj_coords:
            ix, iy = _trace_real_chief(lens, spec.line, ox, oy)
            target_coords.append((ix, iy))
            residuals.append(0.0)

    def _clean(v: float) -> float:
        return 0.0 if abs(v) < 1e-12 else round(float(v), 8)

    out_x = [_clean(x) for x, _ in target_coords]
    out_y = [_clean(y) for _, y in target_coords]
    has_x = any(x != 0.0 for x in out_x)

    return {
        "source_type": lens.field_type,
        "target_type": target,
        "source_unit": FIELD_TYPE_UNITS[lens.field_type],
        "target_unit": FIELD_TYPE_UNITS[target],
        "line": spec.line,
        "wavelength_nm": lens.wavelengths[spec.line],
        "fields": out_y,
        "fields_x": out_x if has_x else None,
        "max_residual_mm": max(residuals) if residuals else 0.0,
        "points": [
            {
                "index": i + 1,
                "source_x": sx,
                "source_y": sy,
                "target_x": tx,
                "target_y": ty,
                "residual_mm": res,
            }
            for i, ((sx, sy), (tx, ty), res) in enumerate(zip(source_points, zip(out_x, out_y), residuals, strict=True))
        ],
    }
