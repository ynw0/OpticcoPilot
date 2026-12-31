"""Forbes Q0–Q3。Qbfs 以球面为基底，Qcon 以圆锥面为基底，系数为 mm。"""

from functools import lru_cache

import numpy as np
from numpy.polynomial import Polynomial
from scipy.special import jacobi


@lru_cache
def _basis(kind, n):
    # 以 u 为多项式自变量，直接做基变换，不在采样点拟合。
    t = Polynomial([0., 0., 1.])
    if kind == "qbfs":
        from optiland.geometries.forbes.qpoly import clenshaw_qbfs

        return t*(1-t)*clenshaw_qbfs([0.]*n+[1.], t)
    # prysm.polynomials.qpoly.Qcon，P_n^(0,4)(2u²−1) u⁴。
    return t*t*Polynomial(jacobi(n, 0, 4).c[::-1])(2*t-1)


@lru_cache(maxsize=256)
def departure(kind, coefficients, norm, radius):
    """轴向偏离及其前两阶导数的分子，公共分母依次为 D^(1/2, 3/2, 5/2)。"""
    p = sum(c*_basis(kind, n) for n, c in enumerate(coefficients))
    p = Polynomial(p.coef / norm**np.arange(len(p.coef)))
    b = 1/radius**2 if kind == "qbfs" and radius else 0.
    d = Polynomial([1., 0., -b])
    first = p.deriv()*d - .5*p*d.deriv()
    second = first.deriv()*d - 1.5*first*d.deriv()
    return p, first, second, b


def peak_departure(surface, n):
    """单位系数在当前净孔径内引起的最大绝对轴向偏离。"""
    p = _basis(surface.surface_type, n)
    b = (surface.norm_radius/surface.radius)**2 if surface.surface_type == "qbfs" and surface.radius else 0.
    d = Polynomial([1., 0., -b])
    edge = surface.clear/surface.norm_radius
    roots = (p.deriv()*d - .5*p*d.deriv()).roots()
    u = np.array([edge, *(x.real for x in roots if abs(x.imag) < 1e-10 and 0 < x.real < edge)])
    return float(np.max(np.abs(p(u))/np.sqrt(d(u))))


def change_basis(surface, kind, number):
    """标准偶次面按幂次逐项匹配 Qcon，Qbfs 仅从球面起步。"""
    if kind == surface.surface_type:
        return surface
    if surface.surface_type != "standard" or any(surface.asphere[::2]):
        raise ValueError(f"S{number} 无法无损转换为 {kind}，请保留原面型。")
    if kind == "qbfs" and (surface.conic or any(surface.asphere)):
        raise ValueError(f"S{number} 自动转 Qbfs 需要球面或平面。偶次面可选 Qcon。")
    updates = dict(surface_type=kind, norm_radius=surface.clear)
    if any(surface.asphere):
        powers = np.arange(4, 11, 2)
        matrix = np.column_stack([np.pad(_basis(kind, n).coef, (0, 6-2*n))[powers] for n in range(4)])
        q = np.linalg.solve(matrix, surface.clear**powers * surface.asphere[1::2])
        updates.update({f"q{n}": float(v) for n, v in enumerate(q)})
        updates.update({f"a{k}": 0. for k in powers})
    return surface.model_copy(update=updates)
