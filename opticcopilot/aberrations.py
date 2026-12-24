"""以实际像面为基准，逐谱线计算顺序系统的实光线像差。"""

from typing import Literal

import numpy as np
from pydantic import Field

from .imaging import distortion, optic
from .model import Lens, Model


class Aberrations(Model):
    line: int = Field(default=0, ge=0, description="谱线编号，从 0 开始")
    points: int = Field(default=65, ge=5, le=513)
    projection: Literal["f-tan", "f-theta"] = "f-tan"


class Diffraction(Model):
    line: int = Field(default=0, ge=0)
    field_deg: float = Field(default=0, ge=0, lt=90)
    grid: Literal[64, 128, 256, 512] = 128


class SingleRay(Model):
    line: int = Field(default=0, ge=0)
    field_deg: float = Field(default=0, ge=0, lt=90)
    px: float = Field(default=0, ge=-1, le=1)
    py: float = Field(default=0, ge=-1, le=1)


class Wavefront(Model):
    line: int = Field(default=0, ge=0)
    field_deg: float = Field(default=0, ge=0, lt=90)
    rings: int = Field(default=15, ge=2, le=64)
    remove_tilt: bool = False


def _values(samples):
    return [float(v) if np.isfinite(v) else None for v in samples]


def _system(lens, line):
    if line >= len(lens.wavelengths):
        raise ValueError("谱线编号超出当前处方。")
    return optic(lens, line)


def _field(system, lens, angle):
    if angle not in lens.fields:
        raise ValueError(f"处方中没有 {angle:g}° 视场。")
    return system.fields.get_field_coords()[lens.fields.index(angle)]


def aberrations(lens: Lens, spec: Aberrations):
    from optiland.analysis.field_curvature import FieldCurvature
    from optiland.analysis.longitudinal_aberration import LongitudinalAberration
    from optiland.analysis.ray_fan import RayFan

    system = _system(lens, spec.line)
    fan = RayFan(system, num_points=spec.points).to_dict()["results"]
    fields = []
    for angle, (sample,) in zip(lens.fields, fan["fans"], strict=True):
        row = {"field_deg": angle}
        for axis, key in (("x", "sagittal_um"), ("y", "tangential_um")):
            values = sample[axis]
            # 必须有主光线，不能把其他样点的平均位置当作主光线。
            if values[len(values) // 2] is None:
                row[key] = [None] * len(values)
            else:
                row[key] = [None if v is None else v * 1000 for v in values]
        fields.append(row)
    longitudinal = LongitudinalAberration(system, num_points=spec.points).data
    max_field = lens.fields[-1]
    angles = np.linspace(0, max_field, spec.points if max_field else 1)
    class TransmittedFieldCurvature(FieldCurvature):
        def _image_surface_rays(self):
            # 被光阑拦截的近主光线不能参与两线求交。
            passed = self.optic.surfaces.intensity[-1] > 0
            return tuple(np.where(passed, v, np.nan) for v in super()._image_surface_rays())

    curve = TransmittedFieldCurvature(system, num_points=len(angles)).data[0]
    return {
        "wavelength_nm": lens.wavelengths[spec.line],
        "pupil": fan["Px"],
        "fans": fields,
        "zones": longitudinal["Py"].tolist(),
        "longitudinal_mm": _values(longitudinal["delta_z"][0]),
        "curvature": {
            "field_deg": angles.tolist(),
            "tangential_mm": _values(curve[0]),
            "sagittal_mm": _values(curve[1]),
        },
        "projection": spec.projection,
        "distortion": distortion(
            system, np.union1d(angles, lens.fields)[1:], spec.projection
        ),
    }


def diffraction(lens: Lens, spec: Diffraction, detail: bool):
    from optiland.psf.fft import FFTPSF

    system = _system(lens, spec.line)
    field = _field(system, lens, spec.field_deg)
    psf = FFTPSF(system, field, "primary", num_rays=spec.grid)
    image = np.asarray(psf.psf)
    if not np.isfinite(image).all() or image.max() <= 0:
        raise ValueError("当前视场没有有效的衍射点扩散函数。")
    x, _ = psf.cross_section(axis="x", through="center")
    y, _ = psf.cross_section(axis="y", through="center")
    pitch = [float(x[1] - x[0]), float(y[1] - y[0])]
    if not all(np.isfinite(v) and v > 0 for v in pitch):
        raise ValueError("像面采样间距不可用。")
    result = {
        "field_deg": spec.field_deg,
        "wavelength_nm": lens.wavelengths[spec.line],
        "strehl": psf.strehl_ratio(),
        "pixel_um": pitch,
        "shape": list(image.shape),
    }
    if detail:
        result["intensity"] = (image / image.max()).tolist()
    return result


def wavefront(lens: Lens, spec: Wavefront, detail: bool):
    from optiland.wavefront.opd import OPD

    system = _system(lens, spec.line)
    field = _field(system, lens, spec.field_deg)
    opd = OPD(system, field, "primary", num_rays=spec.rings)
    data = opd.get_data(field, system.primary_wavelength)
    if spec.remove_tilt:
        data.opd = opd.fit_and_remove_tilt(data, remove_piston=True)
    passed = np.asarray(data.intensity) > 0
    values = np.asarray(data.opd)[passed]
    if not values.size or not np.isfinite(values).all():
        raise ValueError("当前视场无法获得有效波前。")
    result = {
        "wavelength_nm": lens.wavelengths[spec.line],
        "field_deg": spec.field_deg,
        "rms_waves": float(opd.rms()),
        "pv_waves": float(np.ptp(values)),
        "arrived": int(values.size),
        "launched": int(passed.size),
    }
    if detail:
        # 直接返回通光的瞳面采样点，保留遮挡区域。
        result["samples"] = np.column_stack((
            np.asarray(opd.distribution.x)[passed],
            np.asarray(opd.distribution.y)[passed],
            values,
        )).tolist()
    return result


def single_ray(lens: Lens, spec: SingleRay):
    if spec.px**2 + spec.py**2 > 1:
        raise ValueError("光瞳坐标超出单位圆。")
    system = _system(lens, spec.line)
    hx, hy = _field(system, lens, spec.field_deg)
    system.trace_generic(hx, hy, spec.px, spec.py, system.primary_wavelength)
    surfaces = system.surfaces
    rows = []
    positions = (surfaces.x, surfaces.y, surfaces.z)
    directions = (surfaces.L, surfaces.M, surfaces.N)
    intensities = surfaces.intensity
    for i in range(1, len(lens.surfaces) + 2):
        coords = _values([a[i, 0] for a in positions])
        passed = bool(intensities[i, 0] > 0 and None not in coords)
        rows.append(
            {
                "surface": i if i <= len(lens.surfaces) else "image",
                "xyz_mm": coords,
                "lmn": _values([a[i, 0] for a in directions]),
                "passed": passed,
            }
        )
        if not passed:
            break
    return {
        "wavelength_nm": lens.wavelengths[spec.line],
        "path": rows,
        "arrived": rows[-1]["passed"],
    }
