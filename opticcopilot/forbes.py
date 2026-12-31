"""Forbes Q0–Q7。u = r / norm_radius，系数是轴向长度，单位 mm。"""

from functools import lru_cache
from math import comb

import numpy as np
from numpy.polynomial import Polynomial


@lru_cache
def _basis(kind, n):
    # 直接在 u 的多项式环中换基，不用采样点拟合。
    t = Polynomial([0., 0., 1.])
    if kind == "qbfs":
        from optiland.geometries.forbes.qpoly import clenshaw_qbfs

        return t*(1-t)*clenshaw_qbfs([0.]*n+[1.], t)
    # prysm 的 u⁴ P_n^(0,4)(2u²−1)。同 DeepLens 的处理，先算精确的整数权重。
    weights = [(-1)**(n-j)*comb(n+4, n-j)*comb(n+j+4, j) for j in range(n+1)]
    return t*t*Polynomial(weights)(t)


def _factors(s, scale):
    if s.surface_type != "qbfs" or not s.radius:
        return 0., 0.
    c2 = (scale/s.radius)**2
    return s.conic*c2, (1+s.conic)*c2


def _derivatives(p, alpha, beta):
    # Optiland ForbesQNormalSlopeGeometry 的偏离量 P √(A/B)。
    # 一、二阶导数分母依次为 √A B^(3/2)、A^(3/2) B^(5/2)。
    r = Polynomial([0., 1.])
    a, b = 1-alpha*r*r, 1-beta*r*r
    first = p.deriv()*a*b + (beta-alpha)*r*p
    second = first.deriv()*a*b + r*(alpha*b+3*beta*a)*first
    return first, second


def departure(surface):
    alpha, beta = _factors(surface, 1.)
    return _departure(surface.surface_type, surface.q_coefficients, surface.norm_radius, alpha, beta)


@lru_cache(maxsize=256)
def _departure(kind, coefficients, norm, alpha, beta):
    p = Polynomial([0.])
    for n, c in enumerate(coefficients):
        if c:
            p += c*_basis(kind, n)
    p = Polynomial(p.coef / norm**np.arange(len(p.coef)))
    first, second = _derivatives(p, alpha, beta)
    return p, first, second, alpha, beta


def peak_departure(surface, n):
    """单位系数在当前净孔径内引起的最大绝对轴向偏离。"""
    p = _basis(surface.surface_type, n)
    alpha, beta = _factors(surface, surface.norm_radius)
    edge = surface.clear/surface.norm_radius
    roots = _derivatives(p, alpha, beta)[0].roots()
    u = np.array([edge, *(x.real for x in roots if abs(x.imag) < 1e-10 and 0 < x.real < edge)])
    return float(np.max(np.abs(p(u))*np.sqrt((1-alpha*u*u)/(1-beta*u*u))))


def change_basis(surface, kind, number):
    """标准偶次面按幂次逐项匹配 Qcon，Qbfs 从任意标准圆锥面起步。"""
    if kind == surface.surface_type:
        return surface
    if surface.surface_type != "standard" or any(surface.asphere[::2]):
        raise ValueError(f"S{number} 无法无损转换为 {kind}，请保留原面型。")
    if kind == "qbfs" and any(surface.asphere):
        raise ValueError(f"S{number} 自动转 Qbfs 需要无多项式项的圆锥面。偶次面可选 Qcon。")
    updates = dict(surface_type=kind, norm_radius=surface.clear)
    if any(surface.asphere):
        powers = np.arange(4, 11, 2)
        matrix = np.column_stack([np.pad(_basis(kind, n).coef, (0, 6-2*n))[powers] for n in range(4)])
        q = np.linalg.solve(matrix, surface.clear**powers * surface.asphere[1::2])
        updates.update({f"q{n}": float(v) for n, v in enumerate(q)})
        updates.update({f"a{k}": 0. for k in powers})
    return surface.model_copy(update=updates)
