"""将两个主截面的瞳坐标投到 Optiland 近轴瞄准使用的同一平面。"""

import numpy as np
from optiland.rays.ray_aiming import ParaxialRayAimer, register_aimer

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
