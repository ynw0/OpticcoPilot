"""镜面局部孔径。追迹、预览和截光归因均使用 Optiland 的实体区域。"""

import base64
import math

import numpy as np

from .model import Model, Positive, Region


class AperturePreview(Model):
    clear: Positive
    apertures: list[Region]


def native_region(region, unit_mm=1.0):
    """单位换算同时供原生 ZMX 编码器使用。减区以补集表示。"""
    from optiland.physical_apertures import (
        EllipticalAperture, OffsetRadialAperture, PolygonAperture, RadialAperture,
        RectangularAperture, RotatedAperture, SpiderAperture,
    )

    x, y = region.offset_x_mm / unit_mm, region.offset_y_mm / unit_mm
    if region.shape == "circle":
        inner, outer = region.inner_mm / unit_mm, region.radius_mm / unit_mm
        if region.operation == "subtract":
            # 与 Optiland 的 OBSC 约定一致，内外边界可通过。
            outside = OffsetRadialAperture(math.inf, outer, x, y)
            return OffsetRadialAperture(inner, 0, x, y) | outside if inner else outside
        return OffsetRadialAperture(outer, inner, x, y)
    if region.shape == "polygon":
        vx, vy = np.asarray(region.vertices_mm).T / unit_mm
        shape = PolygonAperture(vx+x, vy+y)
    elif region.shape == "spider":
        shape = SpiderAperture(region.width_mm / unit_mm, region.arms, x, y)
    else:
        a, b = region.half_x_mm / unit_mm, region.half_y_mm / unit_mm
        shape = (RectangularAperture(x-a, x+a, y-b, y+b) if region.shape == "rectangle"
                 else EllipticalAperture(a, b, x, y))
    if region.rotation_deg:
        shape = RotatedAperture(shape, math.radians(region.rotation_deg), x, y)
    return RadialAperture(math.inf) - shape if region.operation == "subtract" else shape


def physical_aperture(clear, regions):
    """只在自动净口径求解时解除外圆约束，保留实际遮光和支架。"""
    from optiland.physical_apertures import RadialAperture

    mask = None
    for region in regions:
        part = native_region(region)
        if mask is None:
            mask = part
        elif region.operation == "union":
            mask = mask | part
        else:
            mask = mask & part
    if clear is None:
        return mask
    rim = RadialAperture(clear)
    return rim if mask is None else rim & mask


def aperture_map(clear, regions, size=512):
    """像素中心采样，首行为局部 +Y。只用于显示，追迹不读位图。"""
    u = ((np.arange(size) + .5) * (2 / size) - 1) * clear
    x, y = np.meshgrid(u, u[::-1])
    passed = physical_aperture(clear, regions).contains(x.ravel(), y.ravel())
    return dict(size=size, bits=base64.b64encode(np.packbits(passed)).decode("ascii"))


def loss_reasons(surface, x, y):
    """只对实际首次失效的光线归因。并集重新放行后，早先的限制不再构成原因。"""
    names = {"circle": "圆形", "rectangle": "矩形", "ellipse": "椭圆", "polygon": "多边形", "spider": "支架"}
    reasons = np.full(len(x), "非孔径失光", dtype=object)
    if surface is not None:
        passing = np.ones(len(x), dtype=bool)
        for i, region in enumerate(surface.apertures, 1):
            inside = native_region(region).contains(x, y)
            if i > 1 and region.operation == "union":
                passing |= inside
                reasons[inside] = "非孔径失光"
            else:
                action = "遮光" if region.operation == "subtract" or region.shape == "spider" else "通光区外"
                name = "环形" if region.shape == "circle" and region.inner_mm else names[region.shape]
                reasons[passing & ~inside] = f"区域 {i} · {name}{action}"
                passing &= inside
        reasons[x*x+y*y > surface.clear**2] = "净半口径外"
    reasons[~np.isfinite(x) | ~np.isfinite(y)] = "交点无效"
    return reasons
