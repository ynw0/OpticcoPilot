"""轴对称镜片与固定阶梯孔。轴向坐标从首面顶点起算，单位 mm。"""

from decimal import Decimal

from pydantic import Field, model_validator

from .model import Model, Positive, minimum_sag_difference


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


class BoreFields(Model):
    """需求表和评价表共用的筒段尺寸，单位 mm。"""
    diameter_mm: Positive | None = Field(default=None, description="镜片毛坯外径")
    start_mm: float | None = Field(default=None, description="筒段起点 Z，相对首面顶点")
    end_mm: float | None = Field(default=None, description="筒段终点 Z，相对首面顶点")
    inner_diameter_mm: Positive | None = Field(default=None, description="筒段内径")

    def check_bore(self, enabled):
        dimensions = (self.diameter_mm, self.start_mm, self.end_mm, self.inner_diameter_mm)
        if enabled:
            if None in dimensions:
                raise ValueError("镜筒配合需要镜片外径、筒段起止 Z 和筒内径。")
            Bore(start_mm=self.start_mm, end_mm=self.end_mm, inner_diameter_mm=self.inner_diameter_mm)
        elif any(v is not None for v in dimensions):
            raise ValueError("仅镜筒间隙使用毛坯和筒段尺寸。")


def glass_surfaces(lens):
    """沿用向导的空气判据，所有谱线折射率均为 1 才是空气。胶合件逐层列出。"""
    return [i for i, s in enumerate(lens.surfaces[:-1], 1)
            if any(s.index(k) != 1 for k in range(len(lens.wavelengths)))]


def minimum_thickness(lens, surface, *, rim=False, inner_radius_mm=None):
    first, last = lens.surfaces[surface-1:surface+1]
    small, large = sorted((first.clear, last.clear))
    lo = inner_radius_mm if inner_radius_mm is not None else small if rim else 0
    h, delta = minimum_sag_difference(first, last, lo, large)
    return dict(surface=surface, height_mm=h, mm=first.gap+delta, start_mm=lo, end_mm=large)


def spacer_capacity(lens, surface, inner, outer):
    """平隔圈两端面分别受前片后表面的最大 Z 和后片前表面的最小 Z 限制。"""
    first, last = lens.surfaces[surface-1:surface+1]
    h1, neg_high = minimum_sag_difference(first, None, inner, outer)
    h2, low = minimum_sag_difference(None, last, inner, outer)
    z = sum(s.gap for s in lens.surfaces[:surface-1])
    return {
        "mm": first.gap + (low + neg_high),
        "inner_radius_mm": inner, "outer_radius_mm": outer,
        "front": {"surface": surface, "height_mm": h1, "z_mm": z - neg_high},
        "back": {"surface": surface + 1, "height_mm": h2, "z_mm": z + first.gap + low},
        "uses_land": outer > min(first.clear, last.clear),
        "overlaps_clear": inner < max(first.clear, last.clear),
    }


def spacer_section(lens, row, margin):
    """等分余量的示意放置。曲线只用于读图，极值已独立求出。"""
    front, back = row["front"], row["back"]
    first, last = lens.surfaces[front["surface"]-1:back["surface"]]
    lo, hi = row["inner_radius_mm"], row["outer_radius_mm"]
    radii = {lo, hi, front["height_mm"], back["height_mm"]}
    radii.update(r for r in (first.clear, last.clear) if lo < r < hi)
    radii.update(lo + (hi-lo)*i/64 for i in range(1, 64))
    high = first.sag(min(first.clear, front["height_mm"]))
    low = last.sag(min(last.clear, back["height_mm"]))
    samples = []
    for r in sorted(radii):
        a = first.sag(min(r, first.clear))
        b = last.sag(min(r, last.clear))
        samples.append([r, a, b, (high-a)+margin/2, (b-low)+margin/2])
    return samples


def axial_envelope(lens):
    """所有实体层的轴向包络，坐标原点为第一面顶点。等高边台不改变极值。"""
    glass = set(glass_surfaces(lens))
    if not glass:
        raise ValueError("轴向包络需要实体镜片。")
    z = 0.0
    ends = []
    for i, s in enumerate(lens.surfaces, 1):
        if i in glass or i-1 in glass:
            h, low = minimum_sag_difference(None, s, 0, s.clear)
            ends.append((z+low, i, h))
            h, negative_high = minimum_sag_difference(s, None, 0, s.clear)
            ends.append((z-negative_high, i, h))
        z += s.gap
    front, back = min(ends), max(ends)
    return dict(mm=back[0]-front[0],
                front=dict(z_mm=front[0], surface=front[1], height_mm=front[2]),
                back=dict(z_mm=back[0], surface=back[1], height_mm=back[2]))


def check_blank(lens, surface, diameter_mm):
    """镜片外径须覆盖两个面的光学区域，等高边台也必须有正厚度。"""
    if surface >= len(lens.surfaces) or any(lens.surfaces[surface-1].index(k) == 1
                                           for k in range(len(lens.wavelengths))):
        raise ValueError(f"S{surface} 后需要有实体镜片及后表面。")
    first, last = lens.surfaces[surface-1:surface+1]
    if diameter_mm/2 < max(first.clear, last.clear):
        raise ValueError(f"S{surface} 镜片外径小于前后表面的通光直径。")
    thickness = minimum_thickness(lens, surface)
    if thickness["mm"] <= 0:
        raise ValueError(f"S{surface} 镜片在半径 {thickness['height_mm']:g} mm 处存在非正厚度。")


def _ring_projection(first, last, lo, radius):
    """正厚度连续环带在轴上的投影为一个区间，Z 相对镜片前顶点。"""
    _, low = minimum_sag_difference(None, first, lo, radius)
    _, negative_high = minimum_sag_difference(last, None, lo, radius)
    return low, first.gap - negative_high


def bore_crossings(lens, op):
    """镜片前顶点移到这些区间时，整片、预留边界外的环带或外圆会与筒段相交。"""
    check_blank(lens, op.surface, op.diameter_mm)
    first, last = lens.surfaces[op.surface-1:op.surface+1]
    radius = op.diameter_mm/2
    for h in sorted({0, radius, min(radius, op.inner_diameter_mm/2-op.target)}):
        low, high = _ring_projection(first, last, h, radius)
        yield op.surface, op.start_mm-high, op.end_mm-low


def bore_clearance(lens, op):
    """在筒段闭区间内找最外层玻璃，不能用整片外径替代局部轮廓。"""
    first, last = lens.surfaces[op.surface-1:op.surface+1]
    vertex = sum(s.gap for s in lens.surfaces[:op.surface-1])
    radius = op.diameter_mm/2
    start, end = op.start_mm-vertex, op.end_mm-vertex
    result = dict(surface=op.surface, diameter_mm=op.diameter_mm, inner_diameter_mm=op.inner_diameter_mm,
                  start_mm=op.start_mm, end_mm=op.end_mm, vertex_mm=vertex)

    def intersects(h):
        low, high = _ring_projection(first, last, h, radius)
        return low <= end and high >= start

    h = radius
    if not intersects(radius):
        low, high = _ring_projection(first, last, 0, radius)
        if low > end or high < start:
            return dict(result, applicable=False, mm=None, height_mm=None,
                        axial_gap_mm=max(low-end, start-high))
        # 缩小外环时，投影只会缩小。二分最后仍有交集的半径，可覆盖非球面的多个分离交区和相切。
        h, outside = 0.0, radius
        while outside-h > 1e-12:
            mid = (h+outside)/2
            if mid == h or mid == outside:
                break
            if intersects(mid):
                h = mid
            else:
                outside = mid
    front = vertex + first.sag(min(h, first.clear))
    back = vertex + first.gap + last.sag(min(h, last.clear))
    z = min(op.end_mm, max(op.start_mm, (front+back)/2))
    # 直接以标注尺寸相减，避免 20.2 与 20 的直径差在 0.1 mm 下限处误判。
    gap = float(Decimal(str(op.inner_diameter_mm))/2 - Decimal(str(h)))
    return dict(result, applicable=True, mm=gap, height_mm=h, z_mm=z,
                uses_land=h>min(first.clear, last.clear))


def bore_section(lens, row):
    """用于绘图和导出。包含口径边界和控制半径，计算不依赖绘图采样。"""
    first, last = lens.surfaces[row["surface"]-1:row["surface"]+1]
    z = row["vertex_mm"]
    radii = {row["diameter_mm"]*i/128 for i in range(65)}
    radii.update((first.clear, last.clear))
    if row["applicable"]:
        radii.add(row["height_mm"])
    return [[r, z+first.sag(min(r, first.clear)), z+first.gap+last.sag(min(r, last.clear))]
            for r in sorted(radii)]


def assembly_limits(lens, blanks, bores):
    """镜片形状固定，预先计算各对镜片的最小矢高差和每个镜筒段的禁入区间。"""
    if bores and not blanks:
        raise ValueError("检查镜筒干涉需要指定镜片外径。")
    sizes = {b.surface: b.diameter_mm/2 for b in blanks}
    if len(sizes) != len(blanks):
        raise ValueError("同一片镜片不能重复设置外径。")
    surfaces = lens.surfaces
    pairs, zones = [], []
    for blank in blanks:
        check_blank(lens, blank.surface, blank.diameter_mm)
    for i in sorted(sizes):
        radius = sizes[i]
        first, last = surfaces[i-1:i+1]
        for j in sorted(sizes):
            if j <= i+1:  # 共用胶合面不作为空气间隔
                continue
            h, delta = minimum_sag_difference(last, surfaces[j-1], 0, min(radius, sizes[j]))
            pairs.append((i, j, h, delta))
        for number, bore in enumerate(bores, 1):
            inner = bore.inner_diameter_mm/2
            limit = inner-bore.radial_reserve_mm
            if radius < limit or (radius == limit and bore.radial_reserve_mm > 0):
                continue
            min_z, max_z = _ring_projection(first, last, limit, radius)
            low = bore.start_mm - max_z
            high = bore.end_mm - min_z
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
