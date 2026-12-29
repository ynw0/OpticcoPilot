"""同轴凸轮运动和像面补偿。插值自变量可以是非等距凸轮转角。"""

import math

import numpy as np
from scipy.interpolate import CubicHermiteSpline, PchipInterpolator, PPoly

from .assembly import bore_crossings
from .cone import trace_bundle
from .design import Configuration, Offset
from .imaging import normalized_field, optic
from .jobs import progress


def best_detector_shift(lens, rings, stroke):
    """各视场各自去质心。空气中 r(z)=r(0)+z·(L/N,M/N)，合并二次矩后求共同最佳像面。"""
    a = b = c = weight_sum = 0.0
    for k, wave in enumerate(lens.wavelengths):
        system = optic(lens, k)
        for j, angle in enumerate(lens.fields):
            bundle = trace_bundle(system, lens, (0., normalized_field(system, angle)), rings)
            g = system.surfaces
            x, y, l, m, n = (np.asarray(v[-1]).ravel() for v in (g.x, g.y, g.L, g.M, g.N))
            passed = (bundle.intensity > 0) & np.isfinite(bundle.intensity)
            good = passed & np.isfinite(x) & np.isfinite(y) & np.isfinite(l) & np.isfinite(m) & (n > 0) & np.isfinite(n)
            if good.sum() < 2 or np.any(passed & ~good):
                raise ValueError(f"{wave:g} nm / {angle:g}° 缺少可用于像面补偿的有效正向光线。")
            r = np.column_stack((x[good], y[good]))
            u = np.column_stack((l[good]/n[good], m[good]/n[good]))
            weights = bundle.weight[good]
            r -= np.average(r, axis=0, weights=weights)
            u -= np.average(u, axis=0, weights=weights)
            weight = ((lens.wavelength_weights[k] if lens.wavelength_weights else 1) *
                      (lens.field_weights[j] if lens.field_weights else 1))
            a += weight*float(np.average(np.sum(u*u, axis=1), weights=weights))
            b += weight*float(np.average(np.sum(r*u, axis=1), weights=weights))
            c += weight*float(np.average(np.sum(r*r, axis=1), weights=weights))
            weight_sum += weight
    if not math.isfinite(a+b+c) or a <= 0:
        raise ValueError("光束斜率没有有效离散度，无法确定最佳像面。")
    optimum = -b/a
    shift = min(stroke, max(-stroke, optimum))
    return dict(optimum_mm=optimum, shift_mm=shift, clipped=shift != optimum,
                initial_rms_um=1000*math.sqrt(c/weight_sum))


def _curve(axis, values, method):
    y = np.asarray(values, dtype=float)
    if method == "pchip":
        return PchipInterpolator(axis, y, extrapolate=False)
    if method == "smoothstep":
        return CubicHermiteSpline(axis, y, np.zeros_like(y), extrapolate=False)
    slopes = np.diff(y)/np.diff(axis)
    return PPoly(np.array([np.zeros_like(slopes), np.zeros_like(slopes), slopes, y[:-1]]), axis,
                 extrapolate=False)


class CamPath:
    def __init__(self, base, path, spec):
        self.axis = spec.angles_deg if spec.angles_deg is not None else list(range(len(path)))
        self.base = base
        self.bore_zones = [zone for op in spec.limits.operands
                           if op.metric == "BOREGAP" and op.configuration is None
                           for zone in bore_crossings(base, op)]
        self.nodes = []
        self.gaps = {}
        self.motion = {}
        self.aperture = None
        if any(c.aperture is not None for c in path):
            values = [c.aperture or base.epd or base.aperture_value for c in path]
            self.aperture = _curve(self.axis, values, spec.interpolation)
        # 先拟合各组的独立运动，再把前后界面的平移合成间隔，避免共享气隙的插值改变刚体运动。
        rows = [{o.key: o.delta for o in c.offsets} for c in path]
        for key in dict.fromkeys(key for row in rows for key in row):
            start, _, end = key
            curve = _curve(self.axis, [row.get(key, 0.0) for row in rows], spec.interpolation)
            self.motion[key] = curve
            boundaries = [(start-1, 1), (end, -1)] if end else [(start, 1)]
            for face, sign in boundaries:
                self.gaps[face] = self.gaps.get(face, 0) + sign*curve.c
        for i, cfg in enumerate(path):
            node = dict(name=cfg.name, drive=self.axis[i], shift_mm=0.0)
            if spec.compensation == "manual":
                node["shift_mm"] = spec.shifts_mm[i]
            elif spec.compensation == "rms":
                progress("实光线求补偿 · " + cfg.name, i, len(path))
                try:
                    node.update(best_detector_shift(cfg.build(base), spec.rings, spec.stroke_mm))
                except (ValueError, ArithmeticError, RuntimeError) as exc:
                    raise ValueError(f"结构 {cfg.name} 的补偿节点无法计算，{exc}") from exc
            self.nodes.append(node)
        self.detector = _curve(self.axis, [n["shift_mm"] for n in self.nodes], spec.interpolation)
        self.gaps = {i: PPoly(c, self.axis, extrapolate=False) for i, c in self.gaps.items()}

    def geometry(self, drive, endpoint):
        if endpoint is not None:
            return endpoint.build(self.base)
        offsets = []
        for (start, _, end), curve in self.motion.items():
            delta = float(curve(drive))
            if delta:
                offsets.append(Offset(surface=start, parameter="gap", group_end=end, delta=delta))
        aperture = float(self.aperture(drive)) if self.aperture is not None else None
        return Configuration(name="行程", offsets=offsets, aperture=aperture).build(self.base)

    def critical(self, assembly):
        """额外采样名义空气间隔极值和镜片前顶点穿越镜筒禁入区间中心的位置。"""
        pairs, zones = assembly
        roots = set()
        coeff = np.zeros_like(self.detector.c)
        vertices = [coeff]
        for i, face in enumerate(self.base.surfaces, 1):
            gap = self.gaps[i].c.copy() if i in self.gaps else np.zeros_like(coeff)
            gap[-1] += face.gap
            if i == len(self.base.surfaces):
                gap += self.detector.c
            if i in self.gaps or i == len(self.base.surfaces):
                roots.update(PPoly(gap, self.axis).derivative().roots(extrapolate=False))
            vertices.append(vertices[-1]+gap)
        for i, j, _, _ in pairs:
            distance = PPoly(vertices[j-1]-vertices[i], self.axis)
            roots.update(distance.derivative().roots(extrapolate=False))
        intervals = [(i, lo, hi) for i, _, lo, hi, _ in zones]
        for i, lo, hi in intervals + self.bore_zones:
            z = PPoly(vertices[i-1], self.axis)
            roots.update(z.derivative().roots(extrapolate=False))
            roots.update(z.solve((lo+hi)/2, extrapolate=False))
        return [float(t) for t in roots if math.isfinite(t) and self.axis[0] < t < self.axis[-1]]
