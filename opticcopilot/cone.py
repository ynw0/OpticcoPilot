"""有限物距物方光锥。改变物点发射方向，交点、截光和界面作用由 Optiland 计算。"""

from dataclasses import dataclass

import numpy as np

from .model import Lens, surface_frames


@dataclass
class Bundle:
    weight: np.ndarray  # 几何积分权重，发射时总和为 1
    intensity: np.ndarray  # 引擎输出的单条光线剩余强度
    origin: np.ndarray | None = None
    directions: np.ndarray | None = None

    @property
    def power(self):
        return self.weight * self.intensity


def trace_bundle(system, lens: Lens, field, rings: int) -> Bundle:
    """追迹一组几何光线，在 system.surfaces 保留各面记录。"""
    if lens.aperture_type != "objectCone":
        system.trace(*field, system.primary_wavelength, rings, "hexapolar")
        intensity = np.asarray(system.surfaces.intensity[-1]).ravel()
        return Bundle(np.full(intensity.size, 1 / intensity.size), intensity)

    return cone_bundle(system, lens, field, system.primary_wavelength, rings, "hexapolar")


def cone_bundle(system, lens, field, wave, count, distribution):
    from optiland.distribution import create_distribution

    samples = create_distribution(distribution)
    samples.generate_points(count)
    alpha = np.radians(lens.aperture_value)
    radius = np.hypot(samples.x, samples.y)
    phi = np.arctan2(samples.y, samples.x)

    def theta(p):
        if lens.cone_sampling == "angle":
            return alpha * p
        return 2 * np.arcsin(p * np.sin(alpha / 2))

    if distribution == "hexapolar":
        ring = np.rint(radius * count).astype(int)
        radius = ring / count
        # 环边界取归一化半径的中点。用 sin² 半角差积分，避免小角度下 1-cos 的抵消。
        bounds = np.r_[0., (np.arange(count) + .5) / count, 1.]
        fraction = np.square(np.sin(theta(bounds) / 2) / np.sin(alpha / 2))
        weight = (np.diff(fraction) / np.bincount(ring))[ring]
    else:
        # 方格与随机点在单位圆盘均匀，线性角度映射的面积雅可比正比于 sin(θ)/θ。
        weight = np.sinc(alpha * radius / np.pi) if lens.cone_sampling == "angle" else np.ones_like(radius)
        weight /= weight.sum()
    rays, origin, directions = trace_directions(system, lens, field, wave, theta(radius), phi)
    return Bundle(weight, rays.i, origin, directions)


def cone_marginals(system, lens, field, wave):
    """艾里椭圆和自动净口径共用 +Y、−Y、+X、−X 四条边缘光线。"""
    angles = np.full(4, np.radians(lens.aperture_value))
    rays, _, _ = trace_directions(system, lens, field, wave, angles, np.radians([90., -90., 0., 180.]))
    return rays


def trace_directions(system, lens, field, wave, angles, phi):
    from optiland.rays.polarized_rays import PolarizedRays

    # 只瞄准主光线。对其余方向再次瞄准光阑会改变指定的发射角。
    zero = np.zeros(1)
    chief = system.ray_tracer.ray_generator.generate_rays(
        np.atleast_1d(field[0]), np.atleast_1d(field[1]), zero, zero, wave)
    origin = np.array([chief.x[0], chief.y[0], chief.z[0]])
    axis = np.array([chief.L[0], chief.M[0], chief.N[0]])
    pupil_z = float(np.asarray(system.paraxial.entrance_pupil_axial_position()).item())
    if not np.isfinite(pupil_z) or pupil_z <= origin[2]:
        raise ValueError("物方锥角要求入瞳在物点前进方向的有限位置。")
    alpha = np.radians(lens.aperture_value)
    if not np.isfinite(axis).all() or axis[2] <= np.sin(alpha):
        raise ValueError("主光线无效或光锥包含非正向光线，请核对物距、视场和半锥角。")
    # 方位角零点为全局 +X 在主光线法平面上的投影。
    ey = np.cross(axis, [1., 0., 0.])
    ey /= np.linalg.norm(ey)
    ex = np.cross(ey, axis)
    radial = np.outer(np.cos(phi), ex) + np.outer(np.sin(phi), ey)
    directions = np.outer(np.cos(angles), axis) + np.sin(angles)[:, None] * radial
    # 沿用引擎生成的 RealRays / PolarizedRays 类型，保留未被传播改写的方向。
    rays = type(chief)(*(np.full_like(angles, value) for value in origin), *directions.T.copy(),
                       intensity=np.ones_like(angles), wavelength=np.full_like(angles, wave))
    system.surfaces.trace(rays)
    if isinstance(rays, PolarizedRays):
        rays.update_intensity(system.polarization_state)
    return rays, origin, directions


def cone_report(system, lens, field, rings, surface_ids):
    """单视场单谱线。即使全束被挡也返回发射记录和首次失效面。"""
    if lens.aperture_type != "objectCone":
        raise ValueError("请在系统参数中设置有限物距，选择物方半锥角并填写角度。")
    bundle = trace_bundle(system, lens, field, rings)
    directions, weight, power = bundle.directions, bundle.weight, bundle.power
    axis = directions[0]
    actual = np.degrees(np.arctan2(np.linalg.norm(np.cross(directions, axis), axis=1), directions @ axis))
    polar = np.degrees(np.arctan2(np.hypot(*directions[:, :2].T), directions[:, 2]))
    omega = 4 * np.pi * np.sin(np.radians(lens.aperture_value) / 2)**2
    g = system.surfaces
    xyz = np.column_stack((g.x[-1], g.y[-1], g.z[-1]))
    if not lens.is_coaxial:
        image = surface_frames(lens)[-1]
        xyz = (xyz - image.origin) @ image.rotation
    xy = xyz[:, :2]
    passed = (power > 0) & np.isfinite(power) & np.isfinite(xyz).all(axis=1)
    # 偏振态投影在抵达像面后才结算，先取像面，再记录更早的失效面。
    image_index = len(surface_ids) - 1
    lost = np.full(len(weight), image_index, dtype=int)
    for i, (x, y, z, intensity) in enumerate(zip(g.x, g.y, g.z, g.intensity, strict=True)):
        valid = (intensity > 0) & np.isfinite(intensity) & np.isfinite(x) & np.isfinite(y) & np.isfinite(z)
        lost[(lost == image_index) & ~valid] = i
    result = dict(cone_sampling=lens.cone_sampling, half_angle_deg=lens.aperture_value, aiming=lens.aiming,
                  origin_mm=bundle.origin.tolist(), axis=axis.tolist(), solid_angle_sr=float(omega),
                  launched=len(weight), arrived=int(passed.sum()), passed_weight=float(weight[passed].sum()),
                  flux=float(power[passed].sum()), rings=rings, bands=[], rays=[],
                  note="绕瞄准主光线发射。几何量按立体角积分，通量另计界面和材料损耗。失效面为首次失光或坐标无效的位置。")
    if passed.any():
        center = np.average(xy[passed], axis=0, weights=weight[passed])
        radius = np.linalg.norm(xy[passed] - center, axis=1) * 1000
        result.update(centroid_mm=center.tolist(),
                      rms_um=float(np.sqrt(np.average(radius**2, weights=weight[passed]))))
    else:
        result["missing_reason"] = "无有效光线到达像面。"
    for k in range(rings + 1):
        start = len(result["rays"])
        band = slice(start, start + max(1, 6*k))
        ok = passed[band]
        share = weight[band].sum()
        result["bands"].append(dict(
            ring=k, angle_deg=float(actual[band].mean()), launched=len(ok), arrived=int(ok.sum()),
            solid_angle_sr=float(share * omega), weight=float(share),
            transmission=float(power[band][ok].sum() / share)))
        for j in range(band.start, band.stop):
            hit = passed[j]
            result["rays"].append(dict(
                ring=k, angle_deg=float(actual[j]), azimuth_deg=360*(j-start)/len(ok) if k else None,
                polar_deg=float(polar[j]), direction=directions[j].tolist(),
                weight=float(weight[j]), solid_angle_sr=float(weight[j] * omega),
                power=float(power[j]) if hit else None, image_mm=xy[j].tolist() if hit else None,
                lost_surface=None if hit else surface_ids[lost[j]]))
    return result
