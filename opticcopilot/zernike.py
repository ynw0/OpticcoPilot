"""Zernike 波前基。OpticStudio 19.4 帮助「波前」及 Noll (1976)、Mahajan (1981)。"""

from typing import Literal

import numpy as np
from numpy.polynomial.legendre import legvander
from pydantic import Field, model_validator
from scipy.linalg import solve_triangular
from scipy.special import roots_legendre

from .model import Model


class ZernikeSettings(Model):
    basis: Literal["osa", "fringe", "standard", "annular"] = Field(
        default="osa", description="osa 从 0 编号，Fringe、Standard (Noll) 和 Annular 从 1 编号")
    terms: int | None = Field(default=None, ge=1, le=231, description="拟合项数，Fringe 默认及上限 37，其余默认 28")
    obscuration: float = Field(default=0, ge=0, lt=1, description="仅 Annular，遮拦半径与外半径之比")

    @model_validator(mode="after")
    def check_basis(self):
        if self.basis == "fringe" and self.count > 37:
            raise ValueError("Fringe 最多 37 项，末项为十二阶轴对称球差。")
        if self.basis != "annular" and self.obscuration:
            raise ValueError("仅 Annular 可设置非零遮拦比。")
        return self

    @property
    def count(self):
        return self.terms or (37 if self.basis == "fringe" else 28)

    @property
    def first(self):
        return 0 if self.basis == "osa" else 1


def _annular_columns(indices, radius, phi, epsilon):
    """按方位阶分组，在完整环形域上正交化。截光样点只影响拟合，不改变基函数。"""
    # t 将 [ε², 1] 线性映射至 [-1, 1]。面积平均下 t 的权为 1/2。
    # 固定 |m| 的径向函数为 ρ^|m| P_d(t)，乘积关于 t 的次数不超过最大径向阶。
    nodes, weights = roots_legendre(max(n for n, _ in indices)//2 + 1)
    rho = np.sqrt(epsilon**2 + (1-epsilon**2)*(nodes+1)/2)
    t = 2*(radius**2-epsilon**2)/(1-epsilon**2)-1
    radial = {}
    for k in {abs(m) for _, m in indices}:
        degree = max((n-k)//2 for n, m in indices if abs(m) == k)
        grid = rho[:, None]**k * legvander(nodes, degree)
        _, upper = np.linalg.qr(np.sqrt(weights[:, None]/2)*grid)
        # 让最高次幂系数为正，消去 QR 分解的任意符号。
        upper *= np.sign(np.diag(upper))[:, None]
        samples = radius[:, None]**k * legvander(t, degree)
        radial[k] = solve_triangular(upper, samples.T, trans="T")
    for n, m in indices:
        k = abs(m)
        angular = np.sin(k*phi) if m < 0 else np.cos(k*phi)
        yield radial[k][(n-k)//2] * angular * (np.sqrt(2) if k else 1)


def fit_grid(spec, rings):
    """为同一次视场扫描生成共用发射坐标、面积权重和拟合矩阵。"""
    from optiland.distribution import GaussianQuadrature, HexagonalDistribution
    from optiland.zernike import ZernikeFringe, ZernikeNoll, ZernikeStandard

    osa = spec.basis == "osa"
    pupil = HexagonalDistribution() if osa else GaussianQuadrature()
    pupil.generate_points(rings)
    x, y = np.asarray(pupil.x), np.asarray(pupil.y)
    if spec.obscuration:
        # 高斯节点在 ρ² 上等测度变换，环带面积归一后的积分权重不变。
        eps2 = spec.obscuration**2
        scale = np.sqrt(1-eps2 + eps2/(x*x+y*y))
        pupil.x, pupil.y = x*scale, y*scale
    weights = np.ones(len(x))/len(x) if osa else np.asarray(pupil.weights)
    radius = np.hypot(pupil.x, pupil.y)
    phi = np.arctan2(pupil.y, pupil.x)
    family = {"osa": ZernikeStandard, "fringe": ZernikeFringe,
              "standard": ZernikeNoll, "annular": ZernikeNoll}[spec.basis]
    poly = family(num_terms=spec.count)
    indices = [(int(n), int(m)) for n, m in poly.indices]
    # Optiland 延续 Arizona 排列。OpticStudio 在 36 项之后只附加 R₁₂⁰。
    if spec.basis == "fringe" and spec.count == 37:
        indices[-1] = (12, 0)
    if spec.obscuration:
        columns = _annular_columns(indices, radius, phi, spec.obscuration)
    else:
        columns = (poly.get_term(1, n, m, radius, phi) for n, m in indices)
    matrix = np.column_stack(list(columns))
    terms = [dict(j=j, n=n, m=m) for j, (n, m) in enumerate(indices, spec.first)]
    return pupil, weights, matrix, terms


def fit_coefficients(matrix, weights, terms, values, passed, wavelength_nm):
    """仅使用有效通光点。对截光后的加权矩阵求秩、条件数和实际残差。"""
    design, w, opd = matrix[passed], weights[passed], values[passed]
    if len(opd) < len(terms):
        raise ValueError(f"只有 {len(opd)} 个有效瞳点，无法拟合 {len(terms)} 项。请增加环数或减少项数。")
    scale = np.sqrt(w)
    fit, _, rank, singular = np.linalg.lstsq(design*scale[:, None], opd*scale, rcond=None)
    if rank != len(terms):
        raise ValueError(f"有效瞳拟合矩阵秩为 {rank}/{len(terms)}，请增加环数或核对遮挡。")
    fitted = design @ fit
    residual = opd-fitted
    coefficients = [dict(term, waves=float(c), nm=float(c*wavelength_nm))
                    for term, c in zip(terms, fit, strict=True)]
    return dict(coefficients=coefficients, condition=float(singular[0]/singular[-1]),
                rms_waves=float(np.sqrt(np.average(opd**2, weights=w))), pv_waves=float(np.ptp(opd)),
                residual_waves=float(np.sqrt(np.average(residual**2, weights=w))),
                residual_pv_waves=float(np.ptp(residual)), valid_weight=float(w.sum())), fitted
