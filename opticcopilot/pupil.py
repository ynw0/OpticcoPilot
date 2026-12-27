"""Optiland 实光线的有效入瞳边界，限当前同轴、圆形通光口径模型。"""

import math
import warnings

import numpy as np
from scipy.optimize.elementwise import find_root

from .imaging import normalized_field, optic
from .jobs import progress


def _trace(system, hy, px, py, clear):
    """用 RadialAperture.contains 的平方半径判据计算余量。仅已确认的实体口径裁切可作为负侧。"""
    system.trace_generic(0.0, hy, px, py, system.primary_wavelength)
    group = system.surfaces
    x, y, intensity = map(np.asarray, (group.x, group.y, group.intensity))
    margin = clear[:, None]**2 - (x[1:-1]**2 + y[1:-1]**2)
    valid = (intensity[1:] > 0) & np.isfinite(intensity[1:]) & np.isfinite(x[1:]) & np.isfinite(y[1:])
    transmitted = valid.all(axis=0)
    first = np.argmax(~valid, axis=0)
    columns = np.arange(px.size)
    # 首次截光后即使外推交点无效也不改变已知的遮挡判定。
    signed = np.min(margin, axis=0)
    clipped = ~transmitted & (first < len(clear))
    loss = margin[np.minimum(first, len(clear)-1), columns]
    clipped &= np.isfinite(loss) & (loss < 0)
    signed[clipped] = loss[clipped]
    transmitted &= signed >= 0
    signed[~(transmitted | clipped)] = np.nan
    return signed, first+1


def _ray_records(system, px, py, pupil_z, stop_scale):
    """从最近一次追迹的发射状态投影到近轴入瞳平面，保留光阑实际交点。"""
    group = system.surfaces
    stop = group.stop_index
    x, y, z = map(np.asarray, (group.x, group.y, group.z))
    directions = np.column_stack((group.L[0], group.M[0], group.N[0]))
    if not np.isfinite(directions).all() or np.any(directions[:, 2] == 0):
        raise ValueError("入射方向无效或平行于入瞳参考面。")
    t = (pupil_z-z[0]) / directions[:, 2]
    pupil = np.column_stack((x[0], y[0])) + directions[:, :2]*t[:, None]
    actual = np.column_stack((x[stop], y[stop]))
    target = np.column_stack((px, py)) * stop_scale
    residual = actual-target
    if not np.isfinite(pupil).all() or not np.isfinite(residual).all():
        raise ValueError("入瞳投影或光阑交点无效。")
    return [dict(px=float(px[i]), py=float(py[i]), pupil_mm=pupil[i].tolist(),
                 incoming_lmn=directions[i].tolist(), stop_mm=actual[i].tolist(),
                 target_mm=target[i].tolist(), residual_mm=residual[i].tolist(),
                 aim_error_um=float(np.linalg.norm(residual[i])*1000),
                 image_mm=[float(x[-1, i]), float(y[-1, i])])
            for i in range(len(px))]


def _boundary(system, angle, clear, pupil_z, stop_scale, spokes, rings, tolerance):
    hy = float(normalized_field(system, angle))
    theta = np.arange(spokes) * (2*np.pi/spokes)
    dx, dy = np.cos(theta), np.sin(theta)
    # 保证四条轴线恰好位于坐标轴上。
    dx[::spokes//4], dy[::spokes//4] = [1, 0, -1, 0], [0, 1, 0, -1]
    radii = np.linspace(0.0, 1.0, rings+1)
    launched = 0

    def probe(radius, ux, uy):
        nonlocal launched
        progress(f"有效瞳 · {angle:g}° · 已追迹", launched)
        launched += radius.size
        signed, surface = _trace(system, hy, radius*ux, radius*uy, clear)
        if not np.isfinite(signed).all():
            i = int(np.flatnonzero(~np.isfinite(signed))[0])
            raise ValueError(f"P({radius[i]*ux[i]:.6g}, {radius[i]*uy[i]:.6g}) 在面 {surface[i]} "
                             "追迹或瞄准无效，无法确认实体口径裁切。")
        return signed, surface

    def margin(radius, ux, uy):
        return probe(radius, ux, uy)[0]

    # 中心只追一次。保留每条半径全部可见的通断切换，不假定主光线一定通过。
    ids = np.r_[0, np.repeat(np.arange(spokes), rings)]
    sampled, first = probe(np.r_[0., np.tile(radii[1:], spokes)], dx[ids], dy[ids])
    counts = np.bincount(first[sampled < 0])
    passed = np.empty((spokes, rings+1), dtype=bool)
    passed[:, 0] = sampled[0] >= 0
    passed[:, 1:] = sampled[1:].reshape(spokes, rings) >= 0
    sectors, intervals = np.nonzero(passed[:, :-1] != passed[:, 1:])
    entering = passed[sectors, intervals+1]
    edge_specs = []
    if len(sectors):
        roots = find_root(margin, (radii[intervals], radii[intervals+1]),
                          args=(dx[sectors], dy[sectors]), maxiter=64,
                          tolerances=dict(xatol=tolerance, xrtol=0, fatol=0, frtol=0))
        if not roots.success.all():
            j = int(np.flatnonzero(~roots.success)[0])
            raise ValueError(f"方位 {sectors[j]*360/spokes:g}° 边界未收敛，SciPy 状态 {roots.status[j]}。")
        low, high = roots.bracket
        # 精确根可位于区间任一端。其余取通光一侧，另做一次实际通过检查。
        inside = np.where(roots.f_x == 0, roots.x, np.where(entering, high, low))
        outside = np.where(entering, low, high)
        # 精确零点可能让求根器提前停止，在原区间内向遮挡侧取近邻再确认截光面。
        near = np.clip(inside + np.where(entering, -0.5, 0.5)*tolerance,
                       radii[intervals], radii[intervals+1])
        outside = np.where(roots.f_x == 0, near, outside)
        blocked, blockers = probe(outside, dx[sectors], dy[sectors])
        if np.any(blocked >= 0):
            raise ValueError("边界遮挡侧复追仍通光，无法确认截光面。")
        for j, k in enumerate(sectors):
            edge_specs.append((int(k), float(inside[j]), "inner" if entering[j] else "outer",
                               int(blockers[j]), float(abs(inside[j]-outside[j]))))
    for k in np.flatnonzero(passed[:, -1]):
        edge_specs.append((int(k), 1.0, "nominal", None, 0.0))
    edge_specs.sort()
    edges, chief = [], None
    central = bool(passed[0, 0])
    if central or edge_specs:
        k = np.array(([0] if central else []) + [e[0] for e in edge_specs])
        r = np.array(([0.] if central else []) + [e[1] for e in edge_specs])
        if np.any(margin(r, dx[k], dy[k]) < 0):
            raise ValueError("边界光线复追未到达像面，请核对瞄准模式与采样。")
        records = _ray_records(system, r*dx[k], r*dy[k], pupil_z, stop_scale)
        if central:
            chief = records.pop(0)
        for ray, (sector, radius, kind, blocker, uncertainty) in zip(records, edge_specs, strict=True):
            edges.append(dict(ray, azimuth_deg=sector*360/spokes, radius=radius, kind=kind,
                              blocking_surface=blocker, bracket_width=uncertainty))

    # 对每个方位的所有通光区间积分 r dr，再按等方位角求和。
    area = math.fsum((-1 if e["kind"] == "inner" else 1)*e["radius"]**2 for e in edges) / spokes
    simple = central and len(edges) == spokes and all(e["kind"] != "inner" for e in edges)
    factors = None
    if simple:
        xp, yp, xm, ym = [e["radius"] for e in edges[::spokes//4]]
        factors = dict(vcx=1-(xp+xm)/2, vcy=1-(yp+ym)/2, vdx=(xp-xm)/2, vdy=(yp-ym)/2)
    return dict(field_deg=angle, launched=launched, center=chief, edges=edges,
                sampled=int(sampled.size), first_clips={str(i): int(counts[i]) for i in np.flatnonzero(counts)},
                factors=factors, area_fraction=area, simple=simple,
                max_edge_error_um=max((e["aim_error_um"] for e in edges), default=None))


def pupil_boundary(lens, line, angles, *, spokes=48, rings=12, tolerance=1e-5):
    """每次仅用所选谱线，沿用镜头的孔径、物距、实体通光半径与瞄准模式。"""
    from optiland.rays.ray_aiming.initialization import get_stop_radius_strategy

    system = optic(lens, line)
    stop = int(system.surfaces.stop_index)
    clear = np.asarray([s.clear for s in lens.surfaces])
    pupil_z = float(np.asarray(system.paraxial.entrance_pupil_axial_position()).item())
    epd = float(np.asarray(system.paraxial.EPD()).item())
    if not math.isfinite(pupil_z):
        raise ValueError("入瞳位于无穷远，不能在有限参考面上报告入瞳边界。")
    rows = []
    with warnings.catch_warnings():
        # 不允许实光线基准自动退回近轴，避免残差基准发生隐式变化。
        warnings.filterwarnings("error", message="RealReferenceStrategy failed:.*")
        try:
            if lens.aiming == "paraxial":
                stop_scale = float(np.asarray(system.paraxial.marginal_ray()[0][stop]).item())
            else:
                stop_scale = float(get_stop_radius_strategy(system, lens.aiming).calculate_stop_radius())
        except UserWarning as exc:
            raise ValueError(f"光阑基准求解失败，{exc}") from exc
        if not math.isfinite(stop_scale) or stop_scale == 0:
            raise ValueError("光阑瞄准基准无效。")
        for angle in angles:
            try:
                # Optiland 的稳健瞄准会沿用邻场的初值。逐场独立起算，和单场评价复核一致。
                if rows and lens.aiming == "robust":
                    system = optic(lens, line)
                rows.append(_boundary(system, angle, clear, pupil_z, stop_scale, spokes, rings, tolerance))
            except (ValueError, ArithmeticError, UserWarning) as exc:
                rows.append(dict(field_deg=angle, error=str(exc), edges=[], factors=None, area_fraction=None))
    return dict(fields=rows, aiming=lens.aiming, stop=stop, stop_scale_mm=stop_scale,
                epd_mm=epd, pupil_z_mm=pupil_z, spokes=spokes, rings=rings, tolerance=tolerance,
                note="Optiland 实光线 · 入瞳坐标投影至近轴入瞳平面。面积为归一化单位瞳内的通光面积估计，不含透过率权重。")


def pupil_aberrations(system, fields="all"):
    """图和评价函数读取同一组 Optiland 截面。缺任一点的方向不参与峰值评价。"""
    from optiland.analysis.pupil_aberration import PupilAberration

    with warnings.catch_warnings():
        warnings.filterwarnings("error", message="RealReferenceStrategy failed:.*")
        try:
            analysis = PupilAberration(system, fields=fields, num_points=257)
        except UserWarning as exc:
            raise ValueError(f"光阑基准求解失败，{exc}") from exc
    peaks = []
    for field in analysis.fields:
        curves = analysis.data[str(field.coord)][str(analysis.wavelengths[0].value)]
        row = {}
        for axis in ("x", "y"):
            values = np.asarray(curves[axis])
            count = int(np.isfinite(values).sum())
            row[axis+"_valid"] = count
            row["PUP"+axis.upper()] = float(np.max(np.abs(values))) if count == analysis.num_points else None
        peaks.append(row)
    return analysis, peaks
