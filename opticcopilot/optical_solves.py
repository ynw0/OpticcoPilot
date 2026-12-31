"""顺序系统的焦面、实光线出射角求解和求解条件复核。"""

import math

from .model import (
    EdgeThickness, Lens, MarginalSlope, MaterialPickup, ParaxialFocus, Pickup, RayAngle, RayHeight,
    SurfacePower, TrackLength, propagation_signs, transfer_matrix,
)


def _axial(lens, rule):
    return axial_exit(lens, *transfer_matrix(lens, lens.wavelengths.index(rule.wavelength_nm)))


def axial_exit(lens, a, b, c, d):
    # 空气中的轴上物点，首面参考高度归一为 1 mm。末面像方为空气，出射斜率为约化斜率乘传播符号。
    slope = 1/lens.object_distance_mm if lens.object_distance_mm else 0.0
    final_sign = propagation_signs(lens)[-1]
    return a+b*slope, (c+d*slope)/final_sign


def _ray(lens, rule):
    from .aberrations import SingleRay, single_ray

    spec = SingleRay(line=lens.wavelengths.index(rule.wavelength_nm), field_deg=rule.field_deg,
                     px=rule.px, py=rule.py)
    path = single_ray(lens, spec)["path"]
    index = rule.surface if isinstance(rule, RayHeight) else rule.surface-1
    if len(path) <= index or not path[index]["passed"]:
        raise ValueError(f"S{rule.surface} 求解的参考光线在面 {path[-1]['surface']} 被截断或追迹失败。")
    hit = path[index]
    _, m, n = hit["lmn"]
    if m is None or n is None or n <= 0:
        raise ValueError(f"S{rule.surface} 求解没有有效的正向出射光线。")
    return hit


def _angle(hit):
    _, m, n = hit["lmn"]
    return math.degrees(math.atan2(m, n))


def solve_image(lens, rule):
    last = lens.surfaces[-1]
    final_sign = propagation_signs(lens)[-1]
    if isinstance(rule, ParaxialFocus):
        y, slope = _axial(lens, rule)
        target, distance = 0, 0
    else:
        hit = _ray(lens, rule)
        _, m, n = hit["lmn"]
        y, slope = hit["xyz_mm"][1], m/n
        target, distance = rule.target_mm, last.gap
    if abs(slope) < 1e-14:
        raise ValueError(f"S{rule.surface} 参考光线的 Y 斜率为零或接近零，无法唯一确定像面。")
    gap = distance + (target-y)/slope
    if not math.isfinite(gap) or gap * final_sign <= 0:
        raise ValueError(f"S{rule.surface} 所求像距 {gap:g} mm 与当前像方传播方向不符。")
    result = last.model_copy(update={"gap": gap})
    if isinstance(rule, RayHeight):
        check = lens.model_copy(update={"surfaces": [*lens.surfaces[:-1], result]})
        actual = _ray(check, rule)["xyz_mm"][1]
    else:
        actual = y + gap*slope
    if not math.isfinite(actual) or abs(actual-target) > 1e-8:
        raise ValueError(f"S{rule.surface} 像高复核残差 {actual-target:g} mm 超限。")
    return result


def solve_angle(lens, rule):
    from scipy.optimize import brentq

    i = rule.surface-1
    lo, hi = rule.lower_curvature, rule.upper_curvature
    if lo >= hi:
        raise ValueError(f"S{i+1} 曲率下限必须小于上限。")
    data = lens.model_dump()
    # 曲率是唯一外层未知数，试算中保留所有从动参数并重新计算瞄准。
    data["solves"] = [r for r in data["solves"] if r["kind"] != "ray_angle"]
    line = lens.wavelengths.index(rule.wavelength_nm)

    def trial(curvature):
        data["surfaces"][i]["radius"] = 1/curvature if curvature else None
        try:
            candidate = Lens.model_validate(data)
            before = candidate.surfaces[i-1].index(line) if i else 1.0
            if candidate.surfaces[i].index(line) == before:
                raise ValueError("面前后折射率相同，无法通过该面的折射控制角度。")
            return candidate, _angle(_ray(candidate, rule))-rule.target_deg
        except ValueError as exc:
            raise ValueError(f"S{i+1} 在曲率 {curvature:g} mm⁻¹ 时无法求角度，{exc}") from exc

    left, right = trial(lo)[1], trial(hi)[1]
    if left == right == 0:
        raise ValueError(f"S{i+1} 两端均满足出射角，曲率不唯一。")
    if left*right > 0:
        raise ValueError(f"S{i+1} 曲率区间未夹住目标，端点角度为 "
                         f"{left+rule.target_deg:g}° 和 {right+rule.target_deg:g}°。")
    if lo < 0 < hi and not lens.surfaces[i].conic:
        flat, error = trial(0)
        if abs(error) <= 1e-12:
            return flat
    curvature = brentq(lambda c: trial(c)[1], lo, hi, xtol=1e-14, rtol=1e-12)
    result, error = trial(curvature)
    if abs(error) > 1e-7:
        raise ValueError(f"S{i+1} 出射角复核残差 {error:g}° 超限。")
    return result


def solve_report(lens):
    rows = []
    surfaces = lens.surfaces
    for rule in lens.solves:
        i = rule.surface-1
        surface = surfaces[i]
        key = rule.parameter
        value = getattr(surface, key)
        unit = {"n": "", "conic": ""}.get(key, "mm")
        if key.startswith("a"):
            unit = f"mm^{1-int(key[1:])}"
        row = dict(rule=rule.model_dump(), value=value, unit=unit)
        if key in ("radius", "radius_x"):
            row["curvature_per_mm"] = 1/value if value is not None else 0.0
        if isinstance(rule, MaterialPickup):
            source = surfaces[rule.source-1]
            rows.append(dict(**row, actual=surface.n, target=source.n, residual=None,
                             reference=f"S{rule.source}.n", metric_unit="", indices=[
                                 [wave, surface.index(j)] for j, wave in enumerate(lens.wavelengths)]))
            continue
        if isinstance(rule, Pickup):
            source = rule.source_parameter or key
            target = rule.factor*surfaces[rule.source-1].parameter_value(source)+rule.offset
            actual, reference = surface.parameter_value(key), f"S{rule.source}.{source}"
        elif isinstance(rule, TrackLength):
            target, reference = rule.target_mm, f"S{rule.start} → S{rule.end}"
            actual = math.fsum(s.gap for s in surfaces[rule.start-1:rule.end-1])
        elif isinstance(rule, EdgeThickness):
            after = surfaces[i+1] if i+1 < len(surfaces) else None
            h = rule.height_mm or (min(surface.clear, after.clear) if after else surface.clear)
            target, reference = rule.target_mm, f"径向高度 {h:g} mm"
            actual = value + (after.sag(h) if after else 0) - surface.sag(h)
        elif isinstance(rule, MarginalSlope):
            from .imaging import optic

            system = optic(lens, lens.wavelengths.index(rule.wavelength_nm))
            heights, slopes = system.paraxial.marginal_ray()
            actual = float(slopes[rule.surface].item())
            if not math.isfinite(actual):
                raise ValueError(f"S{rule.surface} 近轴边缘光线出射斜率无效。")
            target, unit = rule.slope, "斜率"
            reference = f"Optiland 近轴边缘光线 · 高度 {float(heights[rule.surface].item()):g} mm"
        elif isinstance(rule, SurfacePower):
            # 以平行入射的单位高度光线独立计算合成光焦度。
            line = lens.wavelengths.index(rule.wavelength_nm)
            start = i if rule.scope == "surface" else i-1
            n = surfaces[start-1].index(line) if start else 1.0
            h, u = 1.0, 0.0
            for j in range(start, i+1):
                face = surfaces[j]
                after = face.index(line)
                u -= h*(after-n)*face.vertex_curvature
                if j != i:
                    h += face.gap*u/after
                n = after
            actual, target, unit = -1000*u, rule.target_dpt, "D"
            reference = "单面" if rule.scope == "surface" else f"S{i} + S{i+1}"
        elif isinstance(rule, ParaxialFocus):
            y, slope = _axial(lens, rule)
            row.update(last_height_mm=y, exit_slope=slope, object_distance_mm=lens.object_distance_mm)
            actual, target, reference = y+value*slope, 0, "轴上近轴光线 · 首面 Y = 1 mm"
        else:
            hit = _ray(lens, rule)
            row["ray"] = hit
            reference = f"{rule.field_deg:g}° · P({rule.px:g}, {rule.py:g})"
            if isinstance(rule, RayAngle):
                actual, target, unit = _angle(hit), rule.target_deg, "°"
            else:
                actual, target = hit["xyz_mm"][1], rule.target_mm
        rows.append(dict(**row, reference=reference, actual=actual, target=target,
                         residual=actual-target, metric_unit=unit))
    return {"lens": lens.model_dump(), "rows": rows}
