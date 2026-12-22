"""朗伯点光源照射同轴圆形探测器，允许在中间加一块吸光圆片。"""

from threading import Lock

import numpy as np
from pydantic import Field

from .model import Model, Positive


class Illumination(Model):
    power_w: Positive
    distance_mm: Positive
    radius_mm: Positive
    blocker_radius_mm: float = Field(default=0, ge=0)
    seed: int = Field(default=42, ge=0)
    rays: int = Field(default=65536, ge=100, le=10000000)
    bins: int = Field(default=32, ge=4, le=256)


_lock = Lock()


def illuminate(spec: Illumination):
    import mitsuba as mi

    with _lock:
        mi.set_variant("llvm_ad_rgb")
        d, r = spec.distance_mm, spec.radius_mm

        def disc(z, radius):
            return {
                "type": "disk",
                "to_world": mi.ScalarTransform4f.translate([0, 0, z])
                @ mi.ScalarTransform4f.scale([radius, radius, 1]),
            }

        detector = mi.load_dict({"type": "scene", "sensor_disc": disc(d, r)})
        mask = None
        if spec.blocker_radius_mm:
            mask = mi.load_dict(
                {"type": "scene", "absorber": disc(d / 2, spec.blocker_radius_mm)}
            )
        rng = np.random.default_rng(spec.seed)
        grid = np.zeros((spec.bins, spec.bins))
        blocked = 0
        for start in range(0, spec.rays, 131072):
            u, v = rng.random((min(131072, spec.rays - start), 2)).T
            theta = v * 2 * np.pi
            rays = mi.Ray3f(
                mi.Point3f(0),
                mi.Vector3f(
                    np.sqrt(u) * np.cos(theta),
                    np.sqrt(u) * np.sin(theta),
                    np.sqrt(1 - u),
                ),
            )
            hit = detector.ray_intersect(rays)
            good = np.array(hit.is_valid())
            if mask:
                lost = np.array(mask.ray_test(rays))
                blocked += int(lost.sum())
                good &= ~lost
            grid += np.histogram2d(
                np.array(hit.p.y)[good],
                np.array(hit.p.x)[good],
                bins=spec.bins,
                range=[[-r, r], [-r, r]],
            )[0]
        fraction = float(grid.sum() / spec.rays)
        b = spec.blocker_radius_mm * 2
        theory = max(0.0, r * r / (d * d + r * r) - b * b / (d * d + b * b))
        return {
            "received_w": spec.power_w * fraction,
            "analytic_w": spec.power_w * theory,
            "blocked_w": spec.power_w * blocked / spec.rays,
            "escaped_w": spec.power_w * (spec.rays - blocked - grid.sum()) / spec.rays,
            "standard_error_w": spec.power_w
            * np.sqrt(fraction * (1 - fraction) / spec.rays),
            "hits": int(grid.sum()),
            "irradiance_w_m2": (
                grid * (spec.power_w / spec.rays) / (2 * r * 1e-3 / spec.bins) ** 2
            ).tolist(),
        }
