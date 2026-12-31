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


def polar_angle(radius, alpha, sampling):
    """OpticStudio 19.4 第 70 页，按半角正弦计算，避免小锥角时相减损失精度。"""
    if sampling == "angle":
        return alpha * radius
    return 2 * np.arcsin(radius * np.sin(alpha / 2))


def cone_weights(lens, samples, *, rings=None, area=None):
    """每个发射方向的立体角占比。六角环精确分带，方格和高斯求积使用圆盘雅可比。"""
    alpha = np.radians(lens.aperture_value)
    radius = np.hypot(samples.x, samples.y)
    if rings is not None:
        ring = np.rint(radius * rings).astype(int)
        bounds = np.r_[0., (np.arange(rings) + .5) / rings, 1.]
        theta = polar_angle(bounds, alpha, lens.cone_sampling)
        fraction = np.square(np.sin(theta / 2) / np.sin(alpha / 2))
        return (np.diff(fraction) / np.bincount(ring))[ring]
    weight = np.ones_like(radius) if area is None else area
    if lens.cone_sampling == "angle":
        weight = weight * np.sinc(alpha * radius / np.pi)
    return weight / weight.sum()


def cone_bundle(system, lens, field, wave, count, distribution):
    from optiland.distribution import create_distribution

    samples = create_distribution(distribution)
    samples.generate_points(count)
    weight = cone_weights(lens, samples, rings=count if distribution == "hexapolar" else None)
    rays = system.trace(*field, wave, distribution=samples, retain_launch=True)
    launch = rays._launch_state
    origin = np.array([launch.x[0], launch.y[0], launch.z[0]])
    return Bundle(weight, rays.i, origin, np.column_stack((launch.L, launch.M, launch.N)))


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
