"""以实际像面为基准，逐谱线计算顺序系统的实光线像差。"""

import math
from types import SimpleNamespace
from typing import Literal

import numpy as np
from pydantic import Field, model_validator

from .apertures import aperture_map, loss_reasons
from .cone import cone_weights, polar_angle, trace_bundle
from .design import Configuration, resolved_configurations
from .imaging import (
    _UNSUPPORTED_PARAXIAL_MSG,
    check_reference_sphere,
    fft_psf,
    require_wavefront,
    chief_intercept,
    chief_ray,
    distortion,
    field_axis,
    fixed_object_fields,
    normalized_field_xy,
    optic,
    optical_surface_indices,
    shared_aperture,
)
from .jobs import progress
from .model import (
    Lens,
    Model,
    propagation_signs,
    require_coaxial,
    require_transmissive,
    surface_frames,
)
from .zernike import ZernikeSettings, fit_coefficients, fit_grid


class Aberrations(Model):
    line: int = Field(default=0, ge=0, description="谱线编号，从 0 开始")
    points: int = Field(default=65, ge=5, le=513)
    projection: Literal["f-tan", "f-theta"] = "f-tan"


class Diffraction(Model):
    line: int = Field(default=0, ge=0)
    field_number: int | None = Field(default=None, ge=1, description="系统场号，从 1 开始。单场分析优先按场号，省略时按唯一的 field_deg 选择")
    field_deg: float = Field(default=0, description="场点 Y，单位与镜头视场表相同")
    grid: Literal[64, 128, 256, 512] = 128


class SingleRay(Model):
    line: int = Field(default=0, ge=0)
    field_number: int | None = Field(default=None, ge=1, description="系统场号，从 1 开始。省略时按唯一的 field_deg 选择")
    field_deg: float = Field(default=0, description="场点 Y，单位与镜头视场表相同")
    px: float = Field(default=0, ge=-1, le=1)
    py: float = Field(default=0, ge=-1, le=1)

    @model_validator(mode="after")
    def check_pupil(self):
        if math.hypot(self.px, self.py) > 1:
            raise ValueError("光瞳坐标超出单位圆。")
        return self


class Wavefront(Model):
    line: int = Field(default=0, ge=0)
    field_number: int | None = Field(default=None, ge=1, description="单场用系统场号，从 1 开始。省略时按唯一的 field_deg 选择")
    field_deg: float = Field(default=0, description="场点 Y，单位与镜头视场表相同")
    rings: int = Field(default=15, ge=2, le=64)
    remove_tilt: bool = False
    section_points: int | None = Field(default=None, ge=3, le=513,
        description="每轴独立追迹的奇数点数。省略时只提取六角环上的轴点。")


class ZernikeAnalysis(Wavefront, ZernikeSettings):
    scan: Literal["single", "fields", "+X", "-X", "+Y", "-Y"] = Field(
        default="single", description="single 选单场，fields 按系统场号逐场拟合，±X/Y 沿物方坐标轴扫描")
    field_points: int = Field(default=0, ge=0, le=101, description="沿轴扫描取 2 至 101 点，0 使用物方场半径")
    report_terms: list[int] = Field(default_factory=list, max_length=231,
                                   description="仅返回指定 j 的系数，空列表返回全部。仍联合拟合 terms 项")

    @model_validator(mode="after")
    def check_scan(self):
        if self.scan != "single" and self.field_number is not None:
            raise ValueError("逐场拟合或沿轴扫描时请省略单场场号。")
        if self.field_points == 1 or (self.scan in ("single", "fields") and self.field_points):
            raise ValueError("只有沿轴扫描可指定点数，取 0 或 2 至 101。")
        return self


def _values(samples):
    return [float(v) if np.isfinite(v) else None for v in samples]


def _system(lens, line):
    if line >= len(lens.wavelengths):
        raise ValueError("谱线编号超出当前设计。")
    return optic(lens, line)


def aberrations(lens: Lens, spec: Aberrations):
    from optiland.analysis.field_curvature import FieldCurvature
    from optiland.analysis.longitudinal_aberration import LongitudinalAberration
    from optiland.analysis.ray_fan import RayFan

    require_coaxial(lens, "同轴光扇、纵向像差、场曲与畸变分析")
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


SEIDEL_TERMS = ("SI", "SII", "SIII", "SIV", "SV")


def seidel_contributions(lens, coefficients):
    """Optiland SI–SV，先按项汇总，保留相消前的逐面有符号量。"""
    require_coaxial(lens, "赛德尔三级像差分解")
    if any(s.surface_type == "qbfs" and any(s.q_coefficients) for s in lens.surfaces):
        raise ValueError("Optiland 三级展开未计入 Qbfs 偏离项，请使用实光线像差或波前分析。")
    terms = np.asarray(coefficients, dtype=float)
    if not np.isfinite(terms).all():
        raise ValueError("三级像差系数无效，请检查像方近轴边缘光线斜率和共轭。")
    totals = {}
    for key, values in zip(SEIDEL_TERMS, terms, strict=True):
        peak = int(np.argmax(np.abs(values)))
        totals[key] = dict(
            sum_mm=math.fsum(values),
            positive_mm=math.fsum(v for v in values if v > 0),
            negative_mm=math.fsum(v for v in values if v < 0),
            peak_surface=peak + 1 if values[peak] else None,
            peak_mm=float(values[peak]),
        )
    note = "Optiland 三级近似 · SI 球差、SII 彗差、SIII 像散、SIV Petzval、SV 畸变。正负贡献可抵消，峰值按同项绝对值选取。"
    odd = [f"S{i}" for i, s in enumerate(lens.surfaces, 1) if any(s.asphere[::2])]
    if odd:
        note += " " + "、".join(odd) + " 为奇次非球面，Optiland 0.7.0 三级展开未计入这些面的多项式项。"
    return dict(note=note, field_deg=lens.fields[-1], totals=totals,
                surfaces=[dict(surface=i, **dict(zip(SEIDEL_TERMS, row, strict=True)))
                          for i, row in enumerate(terms.T.tolist(), 1)])


def yni_contributions(lens, line, system):
    """OpticStudio 19.4 帮助 §YNI 贡献。采用 Optiland 近轴角约定 i = u_in + cy。"""
    require_coaxial(lens, "逐面近轴 YNI 贡献")
    require_transmissive(lens, "逐面近轴 YNI 贡献")
    y, u = system.paraxial.marginal_ray()
    heights, slopes = np.ravel(y), np.ravel(u)
    values = []
    for k, surface in enumerate(lens.surfaces, 1):
        before = 1.0 if k == 1 else lens.surfaces[k - 2].index(line)
        height = float(heights[k])
        incidence = float(slopes[k - 1]) + height*surface.vertex_curvature
        yni = height * before * incidence
        if not math.isfinite(yni):
            raise ValueError(f"S{k} 近轴边缘光线无效，无法计算 YNI。")
        values.append(dict(surface=k, y_mm=height, n_in=before, i_rad=incidence, yni_mm=yni))
    return values


def axial_color(lens, line, rings):
    """各谱线在标称像面坐标中独立追迹。相减只匹配同一归一化瞳带。"""
    from optiland.analysis.longitudinal_aberration import LongitudinalAberration

    require_coaxial(lens, "同轴色焦移分析")
    if len(lens.wavelengths) < 2:
        raise ValueError("轴向色焦移至少需要两条谱线。")
    lens = shared_aperture(lens)
    rows = []
    for j, wavelength in enumerate(lens.wavelengths):
        progress("色焦移 · 追迹瞳带", j, len(lens.wavelengths))
        system = optic(lens, j)
        y, u = system.paraxial.marginal_ray()
        slope = float(np.ravel(u)[-1])
        focus = -float(np.ravel(y)[-1]) / slope if slope else None
        analysis = LongitudinalAberration(system, num_points=rings).data
        rows.append(dict(wavelength_nm=wavelength, epd_mm=float(np.asarray(system.paraxial.EPD()).item()),
                         paraxial_mm=focus if focus is not None and math.isfinite(focus) else None,
                         crossings_mm=_values(np.ravel(analysis["delta_z"][0]))))

    def shift(a, b):
        return None if a is None or b is None else 1000 * (a - b)

    reference = rows[line]
    for row in rows:
        row["paraxial_shift_um"] = shift(row["paraxial_mm"], reference["paraxial_mm"])
        row["shifts_um"] = [shift(a, b) for a, b in zip(row["crossings_mm"], reference["crossings_mm"], strict=True)]
    return dict(reference_nm=lens.wavelengths[line], wavelengths_nm=lens.wavelengths,
                zones=np.ravel(analysis["Py"]).tolist(), lines=rows,
                note="像面为零，沿 +Z 为正。各色减参考谱线。近轴焦点由边缘光线斜率求得，实光线按归一化瞳带交轴，截光或无有限交点时留空。")


def diffraction(lens: Lens, spec: Diffraction, detail: bool):
    require_wavefront(lens, "同轴 FFT 衍射 PSF/MTF 分析")
    index = lens.field_index(spec.field_deg, spec.field_number)
    system = _system(lens, spec.line)
    field = normalized_field_xy(system, index)
    if chief_intercept(system, field) is None:
        raise ValueError(f"场号 {index+1} 主光线未通过，无法建立衍射参考球。")
    result = fft_psf(system, field, spec.grid, lens)
    image = result.pop("image")
    result.update(**lens.field_info(index), wavelength_nm=lens.wavelengths[spec.line], shape=list(image.shape),
                  pixel_um=list(result["pixel_um"]))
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


def wavefront_pupil(lens, system, field, rings, remove_tilt, distribution="hexapolar", area_weights=None):
    """Trace one OPD pupil and use the same plane fit for all wavefront analyses."""
    from optiland.distribution import HexagonalDistribution
    from optiland.wavefront.opd import OPD

    opd = OPD(system, field, "primary", num_rays=rings,
              strategy="chief_ray", distribution=distribution)
    data = opd.get_data(field, system.primary_wavelength)
    if lens.aperture_type == "objectCone" and data.E_exits is not None:
        # 逐面记录早于最终偏振投影。出射场已含发射功率和损耗，只投影一次。
        power = sum(np.sum(np.abs(e)**2, axis=1) for e in data.E_exits)
        data.intensity = np.where(data.intensity > 0, power, 0.)
    passed = np.asarray(data.intensity) > 0
    all_values = np.asarray(data.opd)
    if not passed.any() or not np.isfinite(all_values[passed]).all():
        raise ValueError("当前视场无法获得有效波前。")
    check_reference_sphere(data, passed)
    if lens.aperture_type == "objectCone":
        area_weights = cone_weights(lens, opd.distribution, area=area_weights,
                                    rings=rings if isinstance(opd.distribution, HexagonalDistribution) else None)
    elif area_weights is None:
        area_weights = np.full(passed.size, 1 / passed.size)
    plane = None
    if remove_tilt:
        # 在实际参考球瞳坐标中只拟合一次，截面与全瞳共用同一平面。
        x, y = np.asarray(data.pupil_x)[passed], np.asarray(data.pupil_y)[passed]
        basis = np.column_stack((np.ones_like(x), x, y))
        w = np.sqrt(np.asarray(data.intensity)[passed] * area_weights[passed])
        plane, _, rank, _ = np.linalg.lstsq(basis*w[:, None], all_values[passed]*w, rcond=None)
        if rank < 3:
            raise ValueError("有效瞳点无法独立拟合活塞与两个方向的倾斜。")
        all_values = all_values.copy()
        all_values[passed] -= basis @ plane
    return opd, data, all_values, passed, plane, area_weights


def _sections(system, field, spec, px, py, all_values, passed, plane):
    from optiland.wavefront.opd import OPD

    if spec.section_points is None:
        sections = _opd_sections(px, py, all_values, passed)
    else:
        cross = OPD(system, field, "primary", num_rays=spec.section_points,
                    strategy="chief_ray", distribution="cross")
        cuts = cross.get_data(field, system.primary_wavelength)
        mask = np.asarray(cuts.intensity) > 0
        check_reference_sphere(cuts, mask)
        residual = np.asarray(cuts.opd)
        if spec.remove_tilt:
            residual = residual - (plane[0] + plane[1]*np.asarray(cuts.pupil_x)
                                   + plane[2]*np.asarray(cuts.pupil_y))
        if not np.isfinite(residual[mask]).all():
            raise ValueError("光程差截面包含无效的通光数据。")
        sections = _opd_sections(np.asarray(cross.distribution.x),
                                 np.asarray(cross.distribution.y), residual, mask)
    return sections


def wavefront(lens: Lens, spec: Wavefront, detail: bool):
    require_wavefront(lens, "同轴波前光程差分析")
    index = lens.field_index(spec.field_deg, spec.field_number)
    system = _system(lens, spec.line)
    field = normalized_field_xy(system, index)
    if chief_intercept(system, field) is None:
        raise ValueError(f"场号 {index+1} 主光线未通过，无法建立波前参考球。")
    if spec.section_points is not None and spec.section_points % 2 == 0:
        raise ValueError("截面点数须为奇数，确保包含主光线。")
    opd, data, all_values, passed, plane, weights = wavefront_pupil(
        lens, system, field, spec.rings, spec.remove_tilt
    )
    px = np.asarray(opd.distribution.x)
    py = np.asarray(opd.distribution.y)
    values = all_values[passed]
    sections = _sections(system, field, spec, px, py, all_values, passed, plane)
    result = {
        "wavelength_nm": lens.wavelengths[spec.line],
        **lens.field_info(index),
        "hx": float(field[0]), "hy": float(field[1]),
        "rms_waves": float(np.sqrt(np.average(values**2, weights=weights[passed]))),
        "pv_waves": float(np.ptp(values)),
        "arrived": int(values.size),
        "launched": int(passed.size),
        "reference": "chief_ray_sphere",
        "reference_radius_mm": data.radius,
        "reference_center_mm": data.reference_center,
        "pupil_reference": "YZ" if lens.has_toroid else "axial",
        "remove_tilt": spec.remove_tilt,
        "rings": spec.rings,
        "sections": sections,
        "section_points": spec.section_points,
    }
    if lens.aperture_type == "objectCone":
        alpha = np.radians(lens.aperture_value)
        result.update(cone_sampling=lens.cone_sampling, half_angle_deg=lens.aperture_value,
                      passed_weight=float(weights[passed].sum()),
                      flux=float(weights[passed] @ np.asarray(data.intensity)[passed]))
        for part in sections.values():
            radius = np.asarray(part["pupil"])
            part["angle_deg"] = np.degrees(polar_angle(radius, alpha, lens.cone_sampling)).tolist()
        if detail:
            result["sample_weights"] = weights[passed].tolist()
    if detail:
        # 直接返回通光的瞳面采样点，保留遮挡区域。
        result["samples"] = np.column_stack((px[passed], py[passed], values)).tolist()
    return result


def _local_normal(surface, x, y):
    # 对局部径向矢高 z(r) 求单位法线，朝向局部 +Z 侧；像面或平面为 (0, 0, 1)。
    r = math.hypot(x, y)
    radial = surface.sag_slope(r) / r if surface is not None and r else 0.0
    vec = np.array([-x * radial, -y * radial, 1.0], dtype=float)
    return vec / float(np.linalg.norm(vec))


def _incidence(surface, x, y, incoming):
    normal = _local_normal(surface, x, y)
    # atan2 保留接近法向入射时的角度精度，并消除法线方向的二义性。
    return math.degrees(math.atan2(math.hypot(*np.cross(incoming, normal)),
                                   abs(math.sumprod(incoming, normal))))


def single_ray(lens: Lens, spec: SingleRay):
    return trace_path(_system(lens, spec.line), lens, spec)


def trace_path(system, lens, spec):
    from optiland.paraxial_path import UnsupportedParaxialGeometryError

    field_index = lens.field_index(spec.field_deg, spec.field_number)
    hx, hy = normalized_field_xy(system, field_index)
    try:
        system.trace_generic(hx, hy, spec.px, spec.py, system.primary_wavelength)
    except UnsupportedParaxialGeometryError as exc:
        raise ValueError(_UNSUPPORTED_PARAXIAL_MSG) from exc
    surfaces = system.surfaces
    frames = surface_frames(lens)
    mapping = optical_surface_indices(lens)
    signs = propagation_signs(lens)
    rows = []
    positions = (surfaces.x, surfaces.y, surfaces.z)
    directions = (surfaces.L, surfaces.M, surfaces.N)
    intensities = surfaces.intensity
    distance = lens.object_distance_mm
    opl = 0.0
    prev_opt = 0
    prev_hit = None
    curr_index = 1.0
    curr_dir = _values([a[0, 0] for a in directions])
    curr_intensity = _values([intensities[0, 0]])[0]
    entries = [
        (i, s, frames[i - 1], signs[i - 1]) for i, s in enumerate(lens.surfaces, 1)
    ] + [("image", None, frames[-1], signs[-1])]
    for surf_id, surface, frame, prop_sign in entries:
        if surface is not None and surface.is_coordinate_break:
            valid_dir = None not in curr_dir
            dir_arr = np.array(curr_dir, dtype=float) if valid_dir else None
            local_in = [float(v) for v in frame.before_rotation.T @ dir_arr] if valid_dir else [None, None, None]
            local_out = [float(v) for v in frame.rotation.T @ dir_arr] if valid_dir else [None, None, None]
            rows.append(
                {
                    "surface": surf_id,
                    "surface_type": "coordinate_break",
                    "xyz_mm": None,
                    "local_xyz_mm": None,
                    "normal": None,
                    "local_normal": None,
                    "lmn": curr_dir,
                    "local_lmn": local_out,
                    "incoming_lmn": curr_dir,
                    "local_incoming_lmn": local_in,
                    "incidence_deg": None,
                    "axis_angle_deg": None,
                    "index_before": curr_index,
                    "index_after": curr_index,
                    "propagation_sign": prop_sign,
                    "segment_opl_mm": 0.0,
                    "opl_mm": opl,
                    "intensity": curr_intensity,
                    "passed": True,
                }
            )
            continue
        opt_i = mapping[surf_id]
        coords = _values([a[opt_i, 0] for a in positions])
        passed = bool(intensities[opt_i, 0] > 0 and None not in coords)
        incoming = _values([a[prev_opt, 0] for a in directions])
        outgoing = _values([a[opt_i, 0] for a in directions])
        local_coords = (
            [float(v) for v in frame.rotation.T @ (np.array(coords, dtype=float) - frame.origin)]
            if None not in coords
            else [None, None, None]
        )
        local_incoming = (
            [float(v) for v in frame.rotation.T @ np.array(incoming, dtype=float)]
            if None not in incoming
            else [None, None, None]
        )
        local_outgoing = (
            [float(v) for v in frame.rotation.T @ np.array(outgoing, dtype=float)]
            if None not in outgoing
            else [None, None, None]
        )
        segment = incidence = None
        local_normal = global_normal = None
        index = curr_index
        index_after = curr_index if surface is None else surface.index(spec.line)
        if passed:
            in_norm = 0.0 if None in incoming else math.hypot(*incoming)
            if not in_norm:
                raise ValueError(f"面 {surf_id} 的入射方向无效。")
            if surface and (surface.is_toroidal or surface.is_freeform):
                # 引擎法线朝局部 -Z，逐面数据统一朝 +Z。使用这条光线的真实局部交点。
                geom = surfaces[opt_i].geometry
                hit = SimpleNamespace(x=np.asarray(local_coords[0]), y=np.asarray(local_coords[1]))
                local_normal_vec = -np.asarray(geom.surface_normal(hit), dtype=float).reshape(3)
                residual = float(geom.sag(hit.x, hit.y))-local_coords[2]
                if not np.isfinite(local_normal_vec).all() or not math.isfinite(residual):
                    raise ValueError(f"第 {surf_id} 面的非旋转对称交点或法线无效（可能超出有效域）。")
            else:
                local_normal_vec = _local_normal(surface, local_coords[0], local_coords[1])
            local_normal = [float(v) for v in local_normal_vec]
            global_normal = [float(v) for v in frame.rotation @ local_normal_vec]
            incidence = math.degrees(
                math.atan2(
                    math.hypot(*np.cross(local_incoming, local_normal_vec)),
                    abs(float(np.dot(local_incoming, local_normal_vec))),
                )
            )
            if prev_hit is not None:
                # 沿光线传播方向取有符号几何路程，兼顾正/反/折叠传播及虚交点光程。
                delta = [coords[k] - prev_hit[k] for k in range(3)]
                segment = index * float(np.dot(incoming, delta)) / in_norm
            else:
                # 不使用引擎为无穷远物点构造的有限发射距离。
                if distance is None:
                    segment = float(np.dot(incoming, coords)) / in_norm
                else:
                    obj_pt = _values([a[0, 0] for a in positions])
                    if None in obj_pt:
                        raise ValueError("有限物距物点坐标无效。")
                    step = float(np.dot(incoming, [coords[k] - obj_pt[k] for k in range(3)])) / in_norm
                    if step <= 0:
                        raise ValueError("有限物距首面入射光线没有正向传播分量。")
                    segment = step
            opl += segment
            prev_hit = coords
            prev_opt = opt_i
            curr_dir = outgoing
            curr_intensity = _values([intensities[opt_i, 0]])[0]
            curr_index = index_after
        kind = "image" if surface is None else "mirror" if surface.is_mirror else surface.surface_type
        rows.append(
            {
                "surface": surf_id,
                "surface_type": kind,
                "xyz_mm": coords,
                "local_xyz_mm": local_coords,
                "normal": global_normal,
                "local_normal": local_normal,
                "lmn": outgoing,
                "local_lmn": local_outgoing,
                "incoming_lmn": incoming,
                "local_incoming_lmn": local_incoming,
                "incidence_deg": incidence,
                "axis_angle_deg": math.degrees(math.atan2(math.hypot(*incoming[:2]), abs(incoming[2])))
                if passed else None,
                "index_before": index,
                "index_after": index_after,
                "propagation_sign": prop_sign,
                "segment_opl_mm": segment,
                "opl_mm": opl if passed else None,
                "intensity": _values([intensities[opt_i, 0]])[0],
                "passed": passed,
            }
        )
        if passed and surface and (surface.is_toroidal or surface.is_freeform):
            rows[-1]["sag_residual_mm"] = residual
        if not passed:
            if None in local_coords:
                rows[-1]["error"] = "自由曲面求交失败或超出有效域" if surface and surface.is_freeform else "交点无效"
            elif surface and surface.is_zernike and surface.effective_norm_radius and math.hypot(local_coords[0], local_coords[1]) > surface.effective_norm_radius + 1e-12:
                rows[-1]["error"] = f"超出 Zernike 归一化有效域 (r > {surface.effective_norm_radius:g} mm)"
            else:
                rows[-1]["error"] = loss_reasons(surface, np.array([local_coords[0]]), np.array([local_coords[1]]))[0]
            break
    return {
        "wavelength_nm": lens.wavelengths[spec.line],
        **lens.field_info(field_index),
        "hx": float(hx), "hy": float(hy), "px": spec.px, "py": spec.py,
        "coaxial": lens.is_coaxial,
        "has_mirrors": lens.has_mirrors,
        "opl_reference": "object_point" if distance is not None else "first_vertex_wavefront",
        "frames": [f.to_dict() for f in frames],
        "path": rows,
        "arrived": rows[-1]["passed"],
        "first_failed_surface": None if rows[-1]["passed"] else rows[-1]["surface"],
    }


class FieldSurvey(Model):
    line: int = Field(default=0, ge=0)
    points: int = Field(default=25, ge=3, le=101)
    pupil: int = Field(default=32, ge=8, le=100)


def field_survey(lens: Lens, spec: FieldSurvey):
    """用同一物方视场序列追迹不同谱线；横向色差以选定谱线为参考。"""
    from optiland.analysis.relative_illumination import RelativeIllumination

    require_coaxial(lens, "同轴一维视场扫描与相对照度")
    if spec.line >= len(lens.wavelengths):
        raise ValueError("参考谱线超出当前设计。")
    lens = shared_aperture(lens)
    final_sign = propagation_signs(lens)[-1]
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
        rays = [chief_ray(system, angle, propagation_sign=final_sign) for angle in angles]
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
    selected = lens.surfaces[spec.surface - 1]
    if selected.is_coordinate_break:
        raise ValueError(f"第 {spec.surface} 面是坐标断点，请选择有实体口径的光学面。")
    system = _system(lens, spec.line)
    mapping = optical_surface_indices(lens)
    frames = surface_frames(lens)
    radius = selected.clear
    fields = []
    for field_index in range(len(lens.fields)):
        hx, hy = normalized_field_xy(system, field_index)
        bundle = trace_bundle(system, lens, (hx, hy), spec.rings)
        live = np.ones(len(bundle.weight), dtype=bool)
        row = dict(**lens.field_info(field_index), launched=len(live), losses=[])
        for number, index in mapping.items():
            hit = system.surfaces[index]
            xyz = np.column_stack((hit.x, hit.y, hit.z))
            power = bundle.intensity if number == "image" else hit.intensity
            passed = live & np.isfinite(xyz).all(axis=1) & np.isfinite(power) & (power > 0)
            lost = live & ~passed
            if lost.any() or number == spec.surface:
                surface = None if number == "image" else lens.surfaces[number-1]
                frame = frames[-1] if number == "image" else frames[number-1]
                xy = ((xyz - frame.origin) @ frame.rotation)[:, :2]
                reasons = loss_reasons(surface, *xy[lost].T) if lost.any() else []
                labels, counts = np.unique(reasons, return_counts=True)
                for reason, count in zip(labels, counts, strict=True):
                    row["losses"].append(dict(surface=number, reason=reason, count=int(count)))
                if number == spec.surface:
                    extent = float(np.linalg.norm(xy[passed], axis=1).max()) if passed.any() else None
                    row.update(incident=int(live.sum()), passed=int(passed.sum()), radius_mm=extent,
                               margin_mm=None if extent is None else radius - extent)
                    if detail:
                        row["xy_mm"] = xy[passed].tolist()
                        row["lost_points"] = [
                            dict(ray=int(i+1), reason=reason, xy_mm=xy[i].tolist() if np.isfinite(xy[i]).all() else None)
                            for i, reason in zip(np.flatnonzero(lost), reasons, strict=True)
                        ]
            live = passed
        row["arrived"] = int(live.sum())
        fields.append(row)
    result = dict(surface=spec.surface, clear_mm=radius, fields=fields, rings=spec.rings,
                  aiming=lens.aiming, pupil_reference="per_wavelength",
                  wavelength_nm=lens.wavelengths[spec.line], apertures=[a.model_dump() for a in selected.apertures])
    if detail and selected.apertures:
        result["mask"] = aperture_map(radius, selected.apertures)
    return result


class FocusSeries(Diffraction):
    half_span_mm: float = Field(default=0.25, gt=0)
    steps: int = Field(default=10, ge=1, le=50, description="单侧采样间隔数")
    frequency: float = Field(gt=0, default=50)
    rings: int = Field(default=8, ge=2, le=64)


def through_focus(lens: Lens, spec: FocusSeries):
    from .imaging import trace

    require_wavefront(lens, "同轴离焦扫描")
    if spec.line >= len(lens.wavelengths):
        raise ValueError("所选谱线不在当前设计中。")
    # 保持原始最大视场，避免改变 Optiland 的归一化视场和瞳坐标。
    index = lens.field_index(spec.field_deg, spec.field_number)
    data = fixed_object_fields(shared_aperture(lens)).model_dump(exclude={"solves"})
    gap = lens.surfaces[-1].gap
    samples = []
    for dz in np.linspace(-spec.half_span_mm, spec.half_span_mm, 2 * spec.steps + 1):
        progress("离焦扫描", len(samples), 2 * spec.steps + 1)
        data["surfaces"][-1]["gap"] = gap + float(dz)
        row = {"dz_mm": float(dz)}
        try:
            shifted = Lens.model_validate(data)
            row["ttl_mm"] = sum(s.gap for s in shifted.surfaces)
            result = trace(shifted, spec.rings, frequency=spec.frequency, grid=spec.grid,
                           _focus_case=(spec.line, index))
            field = result[0]["fields"][0]
            row.update(rms_um=field["rms_um"], arrived=field["arrived"],
                       launched=field["launched"], T=field["mtf"]["T"]["value"],
                       S=field["mtf"]["S"]["value"])
        except (ValueError, ArithmeticError) as exc:
            row["error"] = str(exc)
        samples.append(row)
    extrema = {}
    for key, choose in (("rms_um", min), ("T", max), ("S", max)):
        best = choose((row for row in samples if row.get(key) is not None),
                      key=lambda row: row[key], default=None)
        if best is not None:
            extrema[key] = best
    return {"samples": samples, "sampled_optima": extrema, **lens.field_info(index),
            "rings": spec.rings, "pupil_grid": spec.grid, "fft_grid": spec.grid*2,
            "wavelength_nm": lens.wavelengths[spec.line], "frequency": spec.frequency}


def _zernike_fields(system, lens, spec):
    if spec.scan in ("single", "fields"):
        indices = ([lens.field_index(spec.field_deg, spec.field_number)]
                   if spec.scan == "single" else range(len(lens.fields)))
        return [(normalized_field_xy(system, i), lens.field_info(i)) for i in indices]

    # Optiland 对实际物方角度或物高作径向归一化，像高场也已由参考色反求物点。
    maximum = float(system.fields.max_field)
    if not maximum:
        raise ValueError("沿轴扫描需要至少一个非零视场。")
    if spec.field_points:
        radii = np.linspace(0, 1, spec.field_points)
    else:
        radii = sorted({math.hypot(x, y) for x, y in system.fields.get_field_coords()} | {0.})
    unit = "°" if lens.object_distance_mm is None or lens.field_type == "angle" else "mm"
    points = []
    for radius in radii:
        h = float(radius) * (-1 if spec.scan[0] == "-" else 1)
        field = (h, 0.) if spec.scan[1] == "X" else (0., h)
        value = abs(h) * maximum
        if lens.object_distance_mm is not None and lens.field_type == "angle":
            value = math.degrees(math.atan(value / lens.object_distance_mm))
        points.append((field, dict(field_deg=value, field_unit=unit)))
    return points


def zernike(lens: Lens, spec: ZernikeAnalysis | Wavefront, detail=False):
    """同一谱线、拟合基与瞳面坐标。逐场重建实光线主光线参考球。"""
    require_wavefront(lens, "同轴 Zernike 波前拟合")
    if not isinstance(spec, ZernikeAnalysis):
        spec = ZernikeAnalysis(**spec.model_dump())
    single = spec.scan == "single"
    selected = set(spec.report_terms)
    if not selected.issubset(range(spec.first, spec.first+spec.count)):
        raise ValueError(f"{spec.basis} 报告序号须在 {spec.first} 至 {spec.first+spec.count-1} 之间。")
    system = _system(lens, spec.line)
    if spec.section_points is not None and (not single or spec.basis != "osa" or spec.section_points % 2 == 0):
        raise ValueError("仅单场 OSA/ANSI 可附加独立 OPD 截面，点数须为奇数。")
    points = _zernike_fields(system, lens, spec)
    pupil, area, matrix, terms = fit_grid(spec, spec.rings)
    wave = lens.wavelengths[spec.line]
    report = dict(basis=spec.basis, terms=spec.count, obscuration=spec.obscuration, scan=spec.scan,
                  convention={"osa": "OSA/ANSI", "fringe": "Fringe", "standard": "Standard (Noll)",
                              "annular": "Annular (Noll)"}[spec.basis],
                  normalization={"fringe": "边缘径向值 1", "annular": "环形域单位 RMS"}.get(
                      spec.basis, "单位圆 RMS 归一"),
                  sampling="hexapolar" if spec.basis == "osa" else "gaussian_quad",
                  rings=spec.rings, wavelength_nm=wave, reference="chief_ray_sphere", remove_tilt=spec.remove_tilt,
                  pupil_reference="YZ" if lens.has_toroid else "axial")
    if lens.aperture_type == "objectCone":
        report.update(cone_sampling=lens.cone_sampling, half_angle_deg=lens.aperture_value)
    rows = []
    for index, (field, row) in enumerate(points):
        if not single:
            progress("Zernike · "+spec.scan, index, len(points))
            if index and lens.aiming == "robust":
                system = _system(lens, spec.line)
        row.update(hx=float(field[0]), hy=float(field[1]))
        try:
            if chief_intercept(system, field) is None:
                raise ValueError("主光线未通过，无法建立参考球。")
            _, data, values, passed, plane, weights = wavefront_pupil(
                lens, system, field, spec.rings, spec.remove_tilt, pupil, area)
            row.update(arrived=int(passed.sum()), launched=len(passed), reference_radius_mm=data.radius,
                       reference_center_mm=data.reference_center)
            fit, fitted = fit_coefficients(matrix, weights, terms, values, passed, wave)
            row.update(fit)
            if selected:
                row["coefficients"] = [t for t in row["coefficients"] if t["j"] in selected]
            if single and spec.basis == "osa":
                row.update(sections=_sections(system, field, spec, pupil.x, pupil.y, values, passed, plane),
                           section_points=spec.section_points)
            if detail and single:
                row["fit_samples"] = np.column_stack((pupil.x[passed], pupil.y[passed], weights[passed],
                                                      values[passed], fitted, values[passed]-fitted)).tolist()
        except (ValueError, ArithmeticError, np.linalg.LinAlgError) as exc:
            if single:
                raise ValueError(f"{wave:g} nm / 场号 {row['field_number']} · {exc}") from exc
            row["error"] = str(exc)
        if single:
            return dict(report, **row)
        rows.append(row)
    progress("完成", len(rows), len(rows))
    return dict(report, fields=rows, complete=all("error" not in r for r in rows),
                field_sampling="全部系统场点" if spec.scan == "fields" else
                "物方场半径" if not spec.field_points else
                "等物高" if lens.object_distance_mm is not None else "等场角")


class SpotMatrix(Model):
    rings: int = Field(default=8, ge=2, le=64)
    reference: Literal["centroid", "chief", "common_centroid", "common_chief"] = "centroid"
    line: int = Field(default=0, ge=0, description="公共参考谱线，从 0 开始")
    defocus_mm: list[float] = Field(default_factory=lambda: [0.0], min_length=1, max_length=21)
    configurations: list[Configuration] = Field(default_factory=list, max_length=30)
    selected_configuration: str | None = Field(default=None, description="解析全部拾取后，仅输出基准和此结构")


def _matrix_rays(system, lens, field, rings, use_chief):
    bundle = trace_bundle(system, lens, field, rings)
    group = system.surfaces
    xy = np.column_stack((group.x[-1], group.y[-1]))
    power = bundle.power
    ok = (power > 0) & np.isfinite(power) & np.isfinite(xy).all(axis=1)
    xy = xy[ok]
    cell = dict(launched=len(power), arrived=len(xy))
    if not len(xy):
        cell["error"] = "无有效光线到达像面"
        return cell, None
    weights = bundle.weight[ok]
    center = np.average(xy, axis=0, weights=weights)
    cell.update(centroid_mm=center.tolist(),
                rms_um=float(1000*np.sqrt(np.average(np.sum((xy-center)**2, axis=1), weights=weights))))
    if use_chief:
        try:
            ray = system.trace_generic(*field, 0., 0., system.primary_wavelength)
        except (ValueError, ArithmeticError) as exc:
            cell["chief_error"] = str(exc)[:250]
            return cell, xy
        if ray.i[0] > 0 and np.isfinite([ray.x[0], ray.y[0]]).all():
            cell["chief_mm"] = [float(ray.x[0]), float(ray.y[0])]
    return cell, xy


def spot_matrix(lens: Lens, spec: SpotMatrix, detail: bool):
    require_coaxial(lens, "同轴点列图矩阵", allow_toroidal=True, allow_freeform=True)
    if spec.line >= len(lens.wavelengths):
        raise ValueError("参考谱线超出范围。")
    if len(set(spec.defocus_mm)) != len(spec.defocus_mm):
        raise ValueError("离焦位置不能重复。")
    configs = resolved_configurations(spec.configurations)
    if spec.selected_configuration is not None:
        configs = [c for c in configs if c.name.strip() == spec.selected_configuration.strip()]
        if not configs:
            raise ValueError("点列矩阵指定的结构不存在。")
    names = ["基准", *(c.name.strip() for c in configs)]
    common = spec.reference.startswith("common_")
    use_chief = spec.reference.endswith("chief")
    origin_key = "chief_mm" if use_chief else "centroid_mm"
    total = len(names)*len(spec.defocus_mm)*len(lens.fields)*len(lens.wavelengths)
    # 限制单次返回的光线坐标量，避免大矩阵挤占后台队列内存。
    if detail and total*(1+3*spec.rings*(spec.rings+1)) > 2_000_000:
        raise ValueError("本次点列超过 200 万条，请分批选择结构或离焦位置，或减少瞳环数。")
    lines = []
    count = 0
    extent = 0.
    for name, cfg in zip(names, [None, *configs], strict=True):
        try:
            base = fixed_object_fields(cfg.build(lens) if cfg else lens)
        except ValueError as exc:
            raise ValueError(f"结构 {name} 无效，{exc}") from exc
        for dz in spec.defocus_mm:
            # 先得到装配几何，再独立移动探测平面，避免改变任何实体间隔。
            data = base.model_dump(exclude={"solves"})
            data["surfaces"][-1]["gap"] += dz
            try:
                current = shared_aperture(Lens.model_validate(data))
            except ValueError as exc:
                raise ValueError(f"结构 {name} 离焦 {dz:g} mm 无效，{exc}") from exc
            block, diameters = [], []
            for i, wave in enumerate(current.wavelengths):
                system = optic(current, i)
                diameters.append(float(np.asarray(system.paraxial.EPD()).item()))
                fields = []
                for index, field in enumerate(system.fields.get_field_coords()):
                    progress(f"点列矩阵 · {name} · {wave:g} nm", count, total)
                    count += 1
                    try:
                        cell, xy = _matrix_rays(system, current, field, spec.rings, use_chief)
                    except (ValueError, ArithmeticError) as exc:
                        cell, xy = dict(error=str(exc)[:250]), None
                    cell.update(lens.field_info(index))
                    fields.append((cell, xy))
                block.append(fields)
            for i, fields in enumerate(block):
                rows = []
                for j, (cell, xy) in enumerate(fields):
                    rows.append(cell)
                    if xy is None:
                        continue
                    ref = block[spec.line if common else i][j][0].get(origin_key)
                    if ref is None:
                        cell["error"] = block[spec.line if common else i][j][0].get("chief_error") or (
                            "公共参考光线或质心不可用" if common else "主光线未通过")
                        continue
                    offsets = (xy - ref)*1000
                    extent = max(extent, float(np.abs(offsets).max()))
                    # 平行轴定理保留原几何权重，无需为每个结构再缓存一份逐光线权重。
                    delta = (np.asarray(cell["centroid_mm"])-ref)*1000
                    cell.update(reference_mm=ref, centroid_offset_um=delta.tolist(),
                                reference_rms_um=math.hypot(cell["rms_um"], *delta))
                    if detail:
                        cell["spots_um"] = offsets.tolist()
                lines.append(dict(configuration=name, dz_mm=dz, wavelength_nm=current.wavelengths[i], epd_mm=diameters[i], fields=rows))
    return dict(lines=lines, extent_um=extent, reference=spec.reference,
                aiming=lens.aiming, pupil_reference="per_wavelength",
                cone_sampling=lens.cone_sampling if lens.aperture_type == "objectCone" else None,
                aperture_reference_nm=lens.wavelengths[lens.working_fno_line] if lens.uses_fno else None,
                reference_nm=lens.wavelengths[spec.line] if common else None, rings=spec.rings)
