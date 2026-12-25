"""轴对称镜片与固定阶梯孔。轴向坐标从首面顶点起算，单位 mm。"""

from pydantic import Field, model_validator

from .model import Model, Positive


class Blank(Model):
    surface: int = Field(ge=1, description="镜片前表面，后表面为下一面")
    diameter_mm: Positive


class Bore(Model):
    start_mm: float
    end_mm: float
    inner_diameter_mm: Positive
    radial_reserve_mm: float = Field(default=0, ge=0)

    @model_validator(mode="after")
    def check(self):
        if self.end_mm <= self.start_mm:
            raise ValueError("镜筒段终点须大于起点。")
        if self.radial_reserve_mm >= self.inner_diameter_mm/2:
            raise ValueError("镜筒径向预留量须小于内半径。")
        return self


def _heights(lo, hi, first, last):
    # 通光半径以外按平边台处理，采样显式包含两个面的过渡位置。
    radii = {lo + (hi-lo)*j/128 for j in range(129)}
    radii.update(s.clear for s in (first, last) if lo <= s.clear <= hi)
    for h in sorted(radii):
        yield h, first.sag(min(h, first.clear)), last.sag(min(h, last.clear))


def assembly_limits(lens, blanks, bores):
    """镜片形状固定，预先计算各对镜片的最小矢高差和每个镜筒段的禁入区间。"""
    if bores and not blanks:
        raise ValueError("检查镜筒干涉需要指定镜片外径。")
    sizes = {b.surface: b.diameter_mm/2 for b in blanks}
    if len(sizes) != len(blanks):
        raise ValueError("同一片镜片不能重复设置外径。")
    surfaces = lens.surfaces
    pairs, zones = [], []
    for i in sorted(sizes):
        if i >= len(surfaces) or any(surfaces[i-1].index(k) == 1 for k in range(len(lens.wavelengths))):
            raise ValueError(f"S{i} 后需要有实体镜片及后表面。")
        first, last = surfaces[i-1:i+1]
        radius = sizes[i]
        if radius < max(first.clear, last.clear):
            raise ValueError(f"S{i} 镜片外径小于前后表面的通光直径。")
        if any(first.gap+b-a <= 0 for _, a, b in _heights(0, radius, first, last)):
            raise ValueError(f"S{i} 镜片在指定外径内存在非正厚度。")
        for j in sorted(sizes):
            if j <= i+1:  # 共用胶合面不作为空气间隔
                continue
            h, a, b = min(_heights(0, min(radius, sizes[j]), last, surfaces[j-1]),
                          key=lambda t: t[2]-t[1])
            pairs.append((i, j, h, b-a))
        for number, bore in enumerate(bores, 1):
            inner = bore.inner_diameter_mm/2
            limit = inner-bore.radial_reserve_mm
            if radius < limit or (radius == limit and bore.radial_reserve_mm > 0):
                continue
            # 在超出允许半径的环带内，各径向截面连续，轴向投影为一个区间。
            ring = list(_heights(limit, radius, first, last))
            low = bore.start_mm - first.gap - max(p[2] for p in ring)
            high = bore.end_mm - min(p[1] for p in ring)
            zones.append((i, number, low, high, inner-radius))
    return pairs, zones


def assembly_check(vertices, limits, min_gap):
    pairs, zones = limits
    closest = None
    errors = []
    for i, j, h, delta in pairs:
        gap = vertices[j-1] - vertices[i] + delta
        if closest is None or gap < closest["mm"]:
            closest = dict(first=i, second=j, height_mm=h, mm=gap)
        if gap <= 0 or gap < min_gap:
            errors.append(f"S{i} 与 S{j} 镜片在半径 {h:g} mm 处间隙 {gap:g} mm")
    barrel = None
    for i, number, low, high, radial in zones:
        z = vertices[i-1]
        margin = max(low-z, z-high)
        if barrel is None or margin < barrel["axial_margin_mm"]:
            barrel = dict(surface=i, bore=number, axial_margin_mm=margin, radial_gap_mm=radial)
        if margin <= 0:
            problem = "干涉或接触" if radial <= 0 else "径向预留不足"
            errors.append(f"S{i} 镜片与镜筒段 {number} {problem}，径向间隙 {radial:g} mm")
    return dict(closest_pair=closest, barrel=barrel, violations=errors)
