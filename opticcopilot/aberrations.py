"""以实际像面为基准，逐谱线计算顺序系统的实光线像差。"""

from typing import Literal

import numpy as np
from pydantic import Field

from .imaging import chief_ray, distortion, field_axis, optic
from .jobs import progress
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
        raise ValueError("谱线编号超出当前设计。")
    return optic(lens, line)


def _field(system, lens, angle):
    if angle not in lens.fields:
        raise ValueError(f"镜头数据中没有 {angle:g}° 视场。")
    return system.fields.get_field_coords()[lens.fields.index(angle)]


def aberrations(lens: Lens, spec: Aberrations):
    from optiland.analysis.field_curvature import FieldCurvature
    from optiland.analysis.longitudinal_aberration import LongitudinalAberration
    from optiland.analysis.ray_fan import RayFan

    system = _system(lens, spec.line)
    if spec.points % 2 == 0:
        raise ValueError("光扇采样数必须为奇数，确保包含主光线。")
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
    angles = field_axis(lens, spec.points)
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
    if chief_ray(system, spec.field_deg) is None:
        raise ValueError(f"{spec.field_deg:g}° 主光线未通过，无法建立衍射参考球。")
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
        "strehl": float(np.asarray(psf.strehl_ratio()).item()),
        "pixel_um": pitch,
        "shape": list(image.shape),
    }
    if detail:
        result["intensity"] = (image / image.max()).tolist()
    return result


def _opd_sections(px, py, values, passed):
    """Extract actual pupil-axis samples; blocked rays remain gaps."""
    sections = {}
    for label, along, across in (("sagittal", px, py), ("tangential", py, px)):
        # Hexapolar samples on an axis may have floating-point roundoff.
        indices = np.flatnonzero(np.isclose(across, 0, atol=1e-10, rtol=0))
        indices = indices[np.argsort(along[indices])]
        sections[label] = {
            "pupil": along[indices].tolist(),
            "opd_waves": _values(np.where(passed[indices], values[indices], np.nan)),
            "arrived": int(passed[indices].sum()),
            "launched": int(indices.size),
        }
    return sections


def wavefront(lens: Lens, spec: Wavefront, detail: bool):
    from optiland.wavefront.opd import OPD

    system = _system(lens, spec.line)
    field = _field(system, lens, spec.field_deg)
    if chief_ray(system, spec.field_deg) is None:
        raise ValueError(f"{spec.field_deg:g}° 主光线未通过，无法建立波前参考球。")
    opd = OPD(system, field, "primary", num_rays=spec.rings)
    data = opd.get_data(field, system.primary_wavelength)
    if spec.remove_tilt:
        data.opd = opd.fit_and_remove_tilt(data, remove_piston=True)
    passed = np.asarray(data.intensity) > 0
    all_values = np.asarray(data.opd)
    px = np.asarray(opd.distribution.x)
    py = np.asarray(opd.distribution.y)
    values = all_values[passed]
    if not values.size or not np.isfinite(values).all():
        raise ValueError("当前视场无法获得有效波前。")
    result = {
        "wavelength_nm": lens.wavelengths[spec.line],
        "field_deg": spec.field_deg,
        "rms_waves": float(np.sqrt(np.mean(values**2))),
        "pv_waves": float(np.ptp(values)),
        "arrived": int(values.size),
        "launched": int(passed.size),
        "reference": "chief_ray_sphere",
        "remove_tilt": spec.remove_tilt,
        "rings": spec.rings,
        "sections": _opd_sections(px, py, all_values, passed),
    }
    if detail:
        # 直接返回通光的瞳面采样点，保留遮挡区域。
        result["samples"] = np.column_stack((px[passed], py[passed], values)).tolist()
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
                "intensity": _values([intensities[i, 0]])[0],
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


class FieldSurvey(Model):
    line: int = Field(default=0, ge=0)
    points: int = Field(default=25, ge=3, le=101)
    pupil: int = Field(default=32, ge=8, le=100)


def field_survey(lens: Lens, spec: FieldSurvey):
    """用同一物方视场序列追迹不同谱线；横向色差以选定谱线为参考。"""
    from optiland.analysis.relative_illumination import RelativeIllumination

    if spec.line >= len(lens.wavelengths):
        raise ValueError("参考谱线超出当前设计。")
    angles = field_axis(lens, spec.points)
    lines = []
    for i, wave in enumerate(lens.wavelengths):
        system = optic(lens, i)
        data = RelativeIllumination(system, num_fields=len(angles), num_pupil=spec.pupil).data
        irradiance = np.asarray(data["irradiance"][0])
        ok = np.asarray(data["reliable"][0]) & np.isfinite(irradiance)
        if not ok.all() or max(irradiance) <= 0:
            # 分母是全场峰值，存在不可靠的场点时不报告相对照度。
            illumination = [None] * len(angles)
        else:
            illumination = _values(100 * np.asarray(data["relative_illumination"][0]))
        rays = [chief_ray(system, angle) for angle in angles]
        lines.append({
            "wavelength_nm": wave, "illumination_pct": illumination,
            "chief_mm": [r and r["height_mm"] for r in rays],
            "cra_deg": [r and r["angle_deg"] for r in rays],
        })
    ref = lines[spec.line]
    for line in lines:
        line["lateral_um"] = [
            None if a is None or b is None else (a - b) * 1000
            for a, b in zip(line["chief_mm"], ref["chief_mm"], strict=True)
        ]
    return {"wavelength_nm": ref["wavelength_nm"], "field_deg": angles.tolist(),
            "lines": lines, "pupil": spec.pupil}


class Footprint(Model):
    line: int = Field(default=0, ge=0)
    surface: int = Field(ge=1)
    rings: int = Field(default=12, ge=2, le=64)


def footprint(lens: Lens, spec: Footprint, detail: bool):
    if spec.surface > len(lens.surfaces):
        raise ValueError("足迹图面号超出当前设计。")
    system = _system(lens, spec.line)
    radius = lens.surfaces[spec.surface - 1].clear
    fields = []
    for angle in lens.fields:
        hx, hy = _field(system, lens, angle)
        system.trace(hx, hy, system.primary_wavelength, spec.rings, "hexapolar")
        surface = system.surfaces[spec.surface]
        x, y = np.asarray(surface.x), np.asarray(surface.y)
        ok = (surface.intensity > 0) & np.isfinite(x) & np.isfinite(y)
        extent = float(np.hypot(x[ok], y[ok]).max()) if ok.any() else None
        row = {"field_deg": angle, "passed": int(ok.sum()), "launched": len(x),
               "radius_mm": extent, "margin_mm": None if extent is None else radius - extent}
        if detail:
            row["xy_mm"] = np.column_stack((x[ok], y[ok])).tolist()
        fields.append(row)
    return {"surface": spec.surface, "clear_mm": radius, "fields": fields,
            "wavelength_nm": lens.wavelengths[spec.line]}


class FocusSeries(Diffraction):
    half_span_mm: float = Field(default=0.25, gt=0)
    steps: int = Field(default=10, ge=1, le=50, description="单侧采样间隔数")
    frequency: float = Field(gt=0, default=50)
    rings: int = Field(default=8, ge=2, le=64)


def through_focus(lens: Lens, spec: FocusSeries):
    from .imaging import trace

    if spec.line >= len(lens.wavelengths) or spec.field_deg not in lens.fields:
        raise ValueError("所选谱线或视场不在当前设计中。")
    # 保持原始最大视场，避免改变 Optiland 的归一化视场和瞳坐标。
    data = lens.model_dump()
    data["wavelengths"] = [lens.wavelengths[spec.line]]
    data["wavelength_weights"] = None
    for s, surface in zip(data["surfaces"], lens.surfaces, strict=True):
        if isinstance(surface.n, list):
            s["n"] = surface.index(spec.line)
    gap = lens.surfaces[-1].gap
    samples = []
    for dz in np.linspace(-spec.half_span_mm, spec.half_span_mm, 2 * spec.steps + 1):
        progress("离焦扫描", len(samples), 2 * spec.steps + 1)
        data["surfaces"][-1]["gap"] = gap + float(dz)
        row = {"dz_mm": float(dz)}
        try:
            shifted = Lens.model_validate(data)
            result = trace(shifted, spec.rings, frequency=spec.frequency, grid=spec.grid)
            field = result[0]["fields"][lens.fields.index(spec.field_deg)]
            row.update(rms_um=field["rms_um"], arrived=field["arrived"],
                       launched=field["launched"], T=field["mtf"]["T"]["value"],
                       S=field["mtf"]["S"]["value"])
        except (ValueError, ArithmeticError) as exc:
            row["error"] = str(exc)
        samples.append(row)
    return {"samples": samples, "field_deg": spec.field_deg,
            "wavelength_nm": lens.wavelengths[spec.line], "frequency": spec.frequency}


def zernike(lens: Lens, spec: Wavefront):
    """OSA/ANSI 单位圆正交归一基，使用通过瞳孔的实际 OPD 样点拟合到六阶。"""
    from math import factorial

    report = wavefront(lens, spec, True)
    x, y, values = np.asarray(report.pop("samples")).T
    r, theta = np.hypot(x, y), np.arctan2(y, x)
    terms, columns = [], []
    for n in range(7):
        for m in range(-n, n + 1, 2):
            k = abs(m)
            radial = sum(
                (-1)**j * factorial(n-j) * r**(n-2*j)
                / (factorial(j) * factorial((n+k)//2-j) * factorial((n-k)//2-j))
                for j in range((n-k)//2 + 1)
            )
            phase = np.sin(k*theta) if m < 0 else np.cos(k*theta)
            columns.append(np.sqrt((n+1) * (2 if k else 1)) * radial * phase)
            terms.append({"j": len(terms), "n": n, "m": m})
    matrix = np.column_stack(columns)
    fit, _, rank, singular = np.linalg.lstsq(matrix, values, rcond=None)
    if rank != len(terms):
        raise ValueError("有效瞳面采样不足以独立拟合 28 项，请增加环数或核对遮挡。")
    for term, coef in zip(terms, fit, strict=True):
        term["waves"] = float(coef)
    return dict(report, convention="OSA/ANSI", coefficients=terms,
                condition=float(singular[0] / singular[-1]),
                residual_waves=float(np.sqrt(np.mean((matrix @ fit - values)**2))))
