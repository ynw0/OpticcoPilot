"""净口径内的旋转对称面加工量。长度 mm，斜率 dz/dr。"""

import math

import numpy as np
from numpy.polynomial import Polynomial
from scipy.optimize import brentq, least_squares
from scipy.special import roots_legendre

from .model import Surface, minimum_sag_difference

SHAPE_METRICS = {"MAXSLOPE", "INFLECT", "SLOPEREV", "BFSDEV", "BFSRMS"}
_nodes, _areas = roots_legendre(64)
_rho = np.sqrt((_nodes + 1) / 2)
_weights = np.sqrt(_areas / 2)


def slope_limits(s):
    # t=r/a。z'' 的符号与 g=c+P''(1-bt²)^(3/2) 相同。
    # g' 除去正因子后是多项式。按其根划分单调段，避免在固定网格间漏掉一对拐点。
    a = s.clear
    c = 1 / s.radius if s.radius else 0.
    b = (1 + s.conic) * (c*a)**2
    if b >= 1:
        raise ValueError("净口径边缘斜率不有限。")
    p = Polynomial([0., *(k*(k-1)*v*a**(k-2) for k, v in s.meridian_terms())])
    if s.is_q:
        p = s.q_terms[2](Polynomial([0., a]))
    base = Polynomial([1., 0., -b])
    if s.surface_type == "qbfs":
        # 将总二阶导数乘上正的 B^(3/2)，得 g = c + P/(A^(3/2) B)。
        normal = Polynomial([1., 0., -s.q_terms[3]*a*a])
        derivative = p.deriv()*normal*base - p*(1.5*normal.deriv()*base + normal*base.deriv())

        def g(t):
            return c + p(t)/(normal(t)**1.5*base(t))
    else:
        derivative = p.deriv()*base + 1.5*p*base.deriv()

        def g(t):
            return c + p(t)*base(t)**1.5

    cuts = [0., *(float(x.real) for x in derivative.roots() if abs(x.imag) < 1e-10 and 0 < x.real < 1), 1.]
    roots = []
    left = 0.
    for right in cuts[1:]:
        if g(right) == 0:
            continue
        if g(left)*g(right) < 0:
            roots.append(brentq(g, left, right))
        left = right
    r = a*np.array([0., *roots, 1.])
    slopes = s.sag_slope(r)
    peak = np.argmax(abs(slopes))
    # 斜率总变差扣除净变化，再除以二即反向变化的总量。连续量可供 DLS 求导。
    reversal = (np.sum(abs(np.diff(slopes))) - abs(slopes[-1])) / 2 if roots else 0.
    return dict(MAXSLOPE=float(abs(slopes[peak])), INFLECT=len(roots), SLOPEREV=max(0., float(reversal)),
                peak_mm=float(r[peak]), inflections_mm=r[1:-1].tolist())


def best_fit_sphere(s):
    """在投影圆盘上按面积最小化轴向矢高 RMS，曲率与顶点偏移均自由。"""
    if not s.conic and not any(s.asphere) and not any(s.q_coefficients):
        return dict(BFSDEV=0., BFSRMS=0., radius_mm=s.radius, shift_mm=0., peak_mm=0.)
    a = s.clear
    sag = s.sag(a*_rho)

    def residual(x):
        # 无量纲曲率 x=a/R，减去面均值即解析消去顶点平移。
        diff = sag - a*x[0]*_rho**2/(1+np.sqrt(1-(x[0]*_rho)**2))
        return diff, float((_weights**2) @ diff)

    def cost(x):
        diff, shift = residual(x)
        return _weights*(diff-shift)/a

    fit = least_squares(cost, [np.clip(a/s.radius if s.radius else 0., -.99, .99)],
                        bounds=(-1., 1.), gtol=1e-14, ftol=1e-13, xtol=1e-13)
    if not fit.success or abs(fit.x[0]) >= 1:
        raise ValueError("最佳拟合球面未收敛或边缘斜率无穷。")
    radius = float(a/fit.x[0]) if fit.x[0] else None
    _, shift = residual(fit.x)
    sphere = Surface(radius=radius, gap=1., clear=a, n=1.)
    rmin, lo = minimum_sag_difference(sphere, s, 0., a)
    rmax, neg_hi = minimum_sag_difference(s, sphere, 0., a)
    deviation, peak = max((abs(lo-shift), rmin), (abs(neg_hi+shift), rmax))
    return dict(BFSDEV=1000*deviation, BFSRMS=1000*a*math.sqrt(2*fit.cost),
                radius_mm=radius, shift_mm=shift, peak_mm=peak)


def shape_value(s, number, key, cache):
    if s.is_coordinate_break or s.is_toroidal or s.is_freeform:
        raise ValueError(f"S{number} {key} 需要旋转对称面。")
    fn = best_fit_sphere if key.startswith("BFS") else slope_limits
    if (fn, number) not in cache:
        cache[fn, number] = fn(s)
    data = cache[fn, number]
    label = f"S{number} · 净半径 {s.clear:g} mm"
    if fn is best_fit_sphere:
        radius = data["radius_mm"]
        label += f" · BFS R={radius if radius is not None else '∞'} mm，顶点偏移 {data['shift_mm']*1000:.6g} μm"
    if key in ("MAXSLOPE", "BFSDEV"):
        label += f" · 峰值半径 {data['peak_mm']:.6g} mm"
    if key == "INFLECT" and data["inflections_mm"]:
        label += " · 拐点半径 " + ", ".join(f"{r:.6g}" for r in data["inflections_mm"]) + " mm"
    return label, data[key]
