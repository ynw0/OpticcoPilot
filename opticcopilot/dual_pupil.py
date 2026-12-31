"""Optiland 瞄准扩展。双轴近轴瞳投影和有限物点光锥。"""

import numpy as np
from optiland.apodization import BaseApodization
from optiland.rays.ray_aiming import BaseRayAimer, ParaxialRayAimer, create_ray_aimer, register_aimer

from .cone import polar_angle

AIMING_MODE = "opticcopilot_dual_pupil"


@register_aimer(AIMING_MODE)
class DualPupilAimer(ParaxialRayAimer):
    def aim_rays(self, fields, wavelengths, pupil_coords):
        pupils = self.kwargs["pupils"]
        distance = self.kwargs["distance"]
        x, y = pupils["x"], pupils["y"]
        px, py = pupil_coords
        hx = np.asarray(fields[0]) * self.optic.fields.max_field
        target = px * (x["epd_mm"] / 2)
        if distance is None:
            target = target + (y["epl_mm"] - x["epl_mm"]) * np.tan(np.radians(hx))
        else:
            # 有限物距下 hx 为物高，保持物点不变。
            ratio = (distance + y["epl_mm"]) / (distance + x["epl_mm"])
            target = target * ratio + hx * (1 - ratio)
        return super().aim_rays(fields, wavelengths, (target * (2 / y["epd_mm"]), py))


CONE_MODE = "opticcopilot_object_cone"


class AngularApodization(BaseApodization):
    """等角度映射的 dΩ/dA，归一至轴上。等立体角映射无需附加切趾。"""

    def __init__(self, alpha_deg):
        self.alpha = np.radians(alpha_deg)

    def get_intensity(self, Px, Py):
        return np.sinc(self.alpha * np.hypot(Px, Py) / np.pi)


@register_aimer(CONE_MODE)
class ObjectConeAimer(BaseRayAimer):
    """只瞄准主光线。在同一物点改变方向，交由引擎从共同的零光程追迹。"""

    def __init__(self, optic, chief, half_angle_deg, sampling, **kwargs):
        super().__init__(optic)
        mode = chief["mode"]
        self.chief = create_ray_aimer(mode, optic, **{k: v for k, v in chief.items() if k != "mode"})
        self.alpha = np.radians(half_angle_deg)
        self.sampling = sampling

    def aim_rays(self, fields, wavelengths, pupil_coords):
        hx, hy, px, py = np.broadcast_arrays(*np.atleast_1d(*fields, *pupil_coords))
        # 单场方格仅求一次主光线。Optiland 也可在一次调用内请求多个场点。
        single = np.size(wavelengths) == 1 and np.all(hx == hx[0]) and np.all(hy == hy[0])
        if single:
            hx, hy = hx[:1], hy[:1]
        zero = np.zeros_like(hx, dtype=float)
        x, y, z, *lmn = self.chief.aim_rays((hx, hy), wavelengths, (zero, zero))
        axis = np.column_stack(lmn)
        if not np.isfinite(axis).all() or np.any(axis[:, 2] <= np.sin(self.alpha)):
            raise ValueError("主光线无效或光锥包含非正向光线，请核对物距、视场和半锥角。")
        # 方位零点为 +X 在主光线法平面上的投影。中心点的径向项为零。
        ey = np.cross(axis, [1., 0., 0.])
        ey /= np.linalg.norm(ey, axis=1, keepdims=True)
        ex = np.cross(ey, axis)
        theta = polar_angle(np.hypot(px, py), self.alpha, self.sampling)
        phi = np.arctan2(py, px)
        radial = np.cos(phi)[:, None]*ex + np.sin(phi)[:, None]*ey
        direction = np.cos(theta)[:, None]*axis + np.sin(theta)[:, None]*radial
        origin = (np.broadcast_to(a, px.shape).copy() for a in (x, y, z))
        return (*origin, *direction.T.copy())
