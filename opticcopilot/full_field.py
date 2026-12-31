"""二维归一化视场内逐点追迹，按 OpticStudio 19.4「全视场像差」分解标准项。"""

import math
from typing import Literal

import numpy as np
from pydantic import Field

from .aberrations import _system, seidel_contributions, wavefront_pupil
from .imaging import chief_intercept, require_wavefront, selected_field
from .jobs import progress
from .model import Lens, Model
from .zernike import ZernikeSettings, fit_coefficients, fit_grid


class FullField(Model):
    line: int = Field(default=0, ge=0, description="镜头谱线序号，从 0 开始")
    field_deg: float = Field(default=0, description="按镜头视场表的 Y 值定位网格中心，保留 X 和原单位")
    field_shape: Literal["ellipse", "rectangle"] = "ellipse"
    half_x: float = Field(default=0, ge=0, description="X 半宽，无穷远用度，有限物距用物高 mm，0 取最大场")
    half_y: float = Field(default=0, ge=0, description="Y 半宽，单位同 half_x")
    x_points: int = Field(default=9, ge=3, le=65)
    y_points: int = Field(default=9, ge=3, le=65)
    rings: int = Field(default=8, ge=2, le=64)
    fit_terms: int = Field(default=28, ge=8, le=231)
    term: int = Field(default=11, ge=1, le=231, description="额外显示的 Standard 项 j，须在联合拟合范围内")
    remove_tilt: bool = False


def _modes(z, term):
    # OpticStudio 19.4 帮助 pp.760–761，方向按横向像差的负梯度约定。
    astig = math.hypot(z[5], z[6])
    coma = math.hypot(z[7], z[8])
    return dict(defocus=z[4], term=z[term], astigmatism=astig, coma=coma,
                astigmatism_deg=math.degrees(math.atan2(-z[5], -z[6]))/2 if astig else None,
                coma_deg=math.degrees(math.atan2(-z[7], -z[8])) if coma else None)


def _peaks(points, mode):
    result = {}
    for key in ("defocus", "astigmatism", "coma", "term"):
        p = max(points, key=lambda row: abs(row[mode][key]))
        result[key] = dict(x=p["x"], y=p["y"], waves=p[mode][key], angle_deg=p[mode].get(key+"_deg"),
                           arrived=p["arrived"], launched=p["launched"], residual_waves=p["residual_waves"])
    return result


def full_field(lens: Lens, spec: FullField):
    require_wavefront(lens, "全视场波前像差")
    if spec.term > spec.fit_terms:
        raise ValueError(f"Z{spec.term} 超过当前拟合的 {spec.fit_terms} 项。")
    system = _system(lens, spec.line)
    wave = lens.wavelengths[spec.line]
    finite = lens.object_distance_mm is not None
    limit = float(system.fields.max_field)
    if not limit:
        raise ValueError("全视场分析至少需要一个非零场点。")
    hx0, hy0 = selected_field(system, lens, spec.field_deg)
    center_x, center = float(hx0*limit), float(hy0*limit)
    width, height = spec.half_x or limit, spec.half_y or limit
    gx, gy = np.linspace(-1., 1., spec.x_points), np.linspace(-1., 1., spec.y_points)
    xs, ys = center_x + gx*width, center + gy*height
    basis = ZernikeSettings(basis="standard", terms=spec.fit_terms)
    pupil, area, matrix, terms = fit_grid(basis, spec.rings)
    selected = sorted({4, 5, 6, 7, 8, spec.term})
    points, valid = [], []
    excluded = {"shape": 0, "field": 0}
    total = spec.x_points * spec.y_points
    for iy, y in enumerate(ys):
        for ix, x in enumerate(xs):
            progress("全视场像差 · 实光线波前", iy*spec.x_points+ix, total)
            hx, hy = float(x/limit), float(y/limit)
            row = dict(ix=ix, iy=iy, x=float(x), y=float(y), hx=hx, hy=hy)
            points.append(row)
            if spec.field_shape == "ellipse" and gx[ix]**2 + gy[iy]**2 > 1 + 1e-12:
                row["excluded"] = "shape"
            elif hx*hx + hy*hy > 1 + 1e-12:
                row["excluded"] = "field"
            if "excluded" in row:
                excluded[row["excluded"]] += 1
                continue
            try:
                if lens.aiming == "robust" and len(points) > 1:
                    system = _system(lens, spec.line)
                field = hx, hy
                chief = chief_intercept(system, field)
                if chief is None:
                    raise ValueError("主光线未到达像面，无法建立参考球。")
                row["chief_mm"] = chief.tolist()
                _, data, opd, passed, _, weights = wavefront_pupil(
                    lens, system, field, spec.rings, spec.remove_tilt, pupil, area)
                row["reference_radius_mm"] = data.radius
                row.update(arrived=int(passed.sum()), launched=len(passed), valid_weight=float(weights[passed].sum()))
                fit, _ = fit_coefficients(matrix, weights, terms, opd, passed, wave)
                coefficients = fit.pop("coefficients")
                z = {j: coefficients[j-1]["waves"] for j in selected}
                row.update(fit, z_waves=list(z.values()), absolute=_modes(z, spec.term))
                valid.append(row)
            except (ValueError, ArithmeticError, np.linalg.LinAlgError) as exc:
                row["error"] = str(exc)

    requested = total - sum(excluded.values())
    if not requested:
        raise ValueError("网格中没有落入有效视场的采样点，请调整半宽或采样点数。")
    result = dict(wavelength_nm=wave, settings=spec.model_dump(), unit="mm" if finite else "°",
                  x=xs.tolist(), y=ys.tolist(), limit=limit, center_x=center_x, center_y=center, excluded=excluded,
                  requested=requested, valid=len(valid), complete=len(valid)==requested,
                  basis="Standard (Noll)", sampling="gaussian_quad", reference="chief_ray_sphere",
                  columns=[terms[j-1] for j in selected], points=points,
                  note="实光线主光线参考球 OPD · 固定 X/Y 瞳轴 · 单位圆 RMS 归一。场均值按有效格点等权，先平均各系数，再合成幅值与方向。")
    if lens.aperture_type == "objectCone":
        result.update(cone_sampling=lens.cone_sampling, half_angle_deg=lens.aperture_value)
        result["note"] += "光锥拟合按物方立体角加权。"
    if valid:
        # 先对每个有符号分量求均值，再计算向量模和方向。掩膜及失败点不参与。
        means = {j: math.fsum(p["z_waves"][k] for p in valid)/len(valid) for k, j in enumerate(selected)}
        for row in valid:
            delta = {j: v-means[j] for j, v in zip(selected, row["z_waves"], strict=True)}
            row["relative"] = _modes(delta, spec.term)
        worst = max(valid, key=lambda p: p["residual_waves"])
        result.update(mean=_modes(means, spec.term), mean_z_waves=list(means.values()),
                      peaks={mode: _peaks(valid, mode) for mode in ("absolute", "relative")},
                      max_residual={k: worst[k] for k in ("x", "y", "residual_waves", "condition")})
    # 三级贡献保持原设计最大场的有符号 mm，不能当作逐点 Zernike 波数。
    if lens.has_toroid:
        result["note"] += "参考球按 YZ 近轴出瞳确定。"
        result["seidel_error"] = "柱面和环曲面不适用旋转对称赛德尔分解。"
    elif lens.has_mirrors:
        result["seidel_error"] = "含反射面，仅报告实光线波前，未采用透射系统的三级分解。"
    else:
        try:
            if not np.ravel(system.paraxial.marginal_ray()[1])[-1]:
                raise ValueError("像方近轴边缘光线平行于轴，三级系数无定义。")
            result["seidel"] = seidel_contributions(lens, system.aberrations.seidels_per_surface())
        except (ValueError, ArithmeticError) as exc:
            result["seidel_error"] = str(exc)
    progress("全视场像差 · 完成", total, total)
    return result
