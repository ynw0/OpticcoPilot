"""用 Optiland 追迹同一镜头数据的每条谱线，保留原始方向、频率轴和通光比例。"""

import math
from contextlib import contextmanager
from typing import Literal

import numpy as np
from pydantic import Field

from .apertures import physical_aperture
from .cone import trace_bundle
from .model import (
    Lens,
    Model,
    _matrix,
    cardinal_axis,
    effective_mechanical_radii,
    first_order,
    optical_elements,
    propagation_signs,
    require_coaxial,
    require_transmissive,
    surface_frames,
)


def optical_surface_indices(lens: Lens) -> dict[int | str, int]:
    """返回处方中每个光学面（跳过坐标断点）与像面在 Optiland 中的面号映射。"""
    mapping: dict[int | str, int] = {}
    opt_idx = 1
    for i, s in enumerate(lens.surfaces, 1):
        if s.is_coordinate_break:
            continue
        mapping[i] = opt_idx
        opt_idx += 1
    mapping["image"] = opt_idx
    return mapping


_UNSUPPORTED_PARAXIAL_MSG = (
    "当前非同轴入口几何暂不支持该有限物距或近轴启动方式（Optiland 要求物面到入口沿 +Z 方向），"
    "请使用无穷远物距或保持入口首面同轴。"
)


def coating_for(lens, line, i):
    from optiland.coatings import ThinFilmCoating
    from optiland.materials import IdealMaterial

    surface = lens.surfaces[i]
    before = lens.surfaces[i-1].index(line) if i else 1
    return ThinFilmCoating(
        IdealMaterial(before), IdealMaterial(surface.index(line)),
        [(IdealMaterial(*layer.index(lens.wavelengths[line])), layer.thickness_nm, None) for layer in surface.layers],
    )


def _set_aperture(o, lens, line):
    from optiland.paraxial_path import UnsupportedParaxialGeometryError

    kind, value = lens.aperture_type, lens.aperture_value
    if kind == "EPD":
        value = lens.epd
    elif kind == "float_by_stop_size":
        value = 2 * next(s.clear for s in lens.surfaces if s.stop)
    elif kind == "objectCone":
        kind, value = "objectNA", float(np.sin(np.radians(value)))
    elif lens.uses_fno and lens.has_toroid:
        # F/# 与直径成反比。单位入瞳复用双轴基点和光阑投影，另一方向不参与求解。
        o.set_aperture("EPD", 1.0)
        axis = aperture_axes(lens, line, o)[lens.fno_axis]
        unit = axis["image_fno" if kind == "imageFNO" else "paraxial_working_fno"]
        if unit is None:
            reason = "无有限焦距" if kind == "imageFNO" else "像方边缘斜率为零"
            raise ValueError(f"{lens.fno_axis.upper()}Z · {lens.wavelengths[line]:g} nm {reason}，无法按该方向指定 F/#。")
        kind, value = "EPD", unit / value
    elif kind == "workingFNO":
        # 近轴边缘光线的像方斜率与入瞳直径成正比，像方折射率为 1。
        o.set_aperture("EPD", 1.0)
        slope = abs(float(np.asarray(o.paraxial.marginal_ray()[1][-1]).item()))
        if not np.isfinite(slope) or slope <= 1e-14:
            raise ValueError("近轴像方边缘光线无有效斜率，无法指定工作 F/#。")
        kind, value = "EPD", 1 / (2 * value * slope)
    o.set_aperture(kind, value)
    try:
        epd = float(np.asarray(o.paraxial.EPD()).item())
    except UnsupportedParaxialGeometryError as exc:
        raise ValueError(_UNSUPPORTED_PARAXIAL_MSG) from exc
    if not np.isfinite(epd) or epd <= 0:
        raise ValueError("当前孔径定义无法得到有限正入瞳直径。")


def reference_epd(lens: Lens):
    reference = optic(lens, lens.working_fno_line)
    return float(np.asarray(reference.paraxial.EPD()).item())


def shared_aperture(lens: Lens):
    """在参考谱线解出 F/# 对应的入瞳，保留各色实际焦距和入瞳位置。"""
    if not lens.uses_fno or len(lens.wavelengths) == 1:
        return lens
    return lens.model_copy(update=dict(aperture_type="EPD", epd=reference_epd(lens), aperture_value=None,
                                       fno_axis="y", working_fno_line=0))


def spectral_material(lens, ns, ks):
    """Use Optiland's owned dispersion data at the lens's declared wavelengths."""
    from optiland.materials import DataMaterial, IdealMaterial

    if len(set(ns)) == len(set(ks)) == 1:
        return IdealMaterial(ns[0], ks[0])
    order = sorted(range(len(lens.wavelengths)), key=lens.wavelengths.__getitem__)
    waves = [lens.wavelengths[i] / 1000 for i in order]
    return DataMaterial.from_samples(
        waves, [ns[i] for i in order],
        extinction={"kind": "tabulated_k", "wavelengths_um": waves,
                    "values": [ks[i] for i in order]} if any(ks) else None,
    )


@contextmanager
def _xz_section(system, surfaces, first=1):
    """只切换近轴曲率，保留真实面型和后续追迹用的 Y 向曲率。"""
    saved = []
    try:
        for i, surface in enumerate(surfaces, first):
            if surface.is_toroidal:
                geometry = system.surfaces[i].geometry
                saved.append((geometry, getattr(geometry, "paraxial_radius", None)))
                geometry.paraxial_radius = surface.radius_x or np.inf
        yield
    finally:
        for geometry, radius in saved:
            if radius is None:
                del geometry.paraxial_radius
            else:
                geometry.paraxial_radius = radius


def entrance_pupils(lens, line, system):
    """同轴透射系统。系统孔径给出发射直径，光阑净口径另作物方投影。"""
    stop = system.surfaces.stop_index
    front = lens.surfaces[:stop-1]
    diameter = 2 * lens.surfaces[stop-1].clear

    def section(axis):
        a, b, _, _ = _matrix(front, line, axis=axis, to_next=True)
        label = f"S{stop} 光阑 · {lens.wavelengths[line]:g} nm · {axis.upper()}Z"
        if abs(a) < 1e-14:
            raise ValueError(f"{label} 无有限入瞳。")
        epl = float(np.asarray(system.paraxial.EPL()).item())
        epd = abs(float(np.asarray(system.paraxial.EPD()).item()))
        # h_stop = A h_1 + B u_1 = A (h_1 + EPL u_1)，物方为空气。
        projected = diameter / abs(a)
        if not math.isclose(epl, b/a, rel_tol=1e-9, abs_tol=1e-9):
            raise ValueError(f"{label} 的 Optiland 入瞳位置与光阑矩阵不符。")
        if lens.aperture_type == "float_by_stop_size" and not math.isclose(epd, projected, rel_tol=1e-9):
            raise ValueError(f"{label} 的浮动入瞳直径与光阑投影不符。")
        if not math.isfinite(epd) or epd <= 0 or lens.object_distance_mm == -epl:
            raise ValueError(f"{label} 入瞳直径无效或入瞳与物面重合。")
        return dict(epd_mm=epd, epl_mm=epl, projected_stop_mm=projected)

    y = section("y")
    x = y
    if any(s.is_toroidal for s in front):
        with _xz_section(system, front):
            x = section("x")
    return {"x": x, "y": y}


def optic(lens: Lens, line: int, *, scatter=None, all_wavelengths=False, unclipped_surfaces: set[int] | None = None,
          ignore_apertures=False):
    from optiland.materials.ideal import IdealMaterial
    from optiland.optic import Optic

    # 单色工具也按镜头定义的工作 F/# 入瞳发射。参考谱线本身直接求解。
    if lens.uses_fno and line != lens.working_fno_line:
        lens = shared_aperture(lens)
    coaxial = lens.is_coaxial
    frames = None if coaxial else surface_frames(lens)
    o = Optic()
    if coaxial or lens.object_distance_mm is None:
        o.surfaces.add(index=0, thickness=lens.object_distance_mm or np.inf)
    else:
        o.surfaces.add(index=0, x=0.0, y=0.0, z=-float(lens.object_distance_mm))
    before = IdealMaterial(1)
    opt_idx = 1
    for i, s in enumerate(lens.surfaces, 1):
        if s.is_coordinate_break:
            continue

        def extinction_at(j, s=s):
            if lens.agf_absorption and isinstance(s.n, str) and s.n.startswith("agf:"):
                from .catalogs import extinction
                return extinction(s.n, lens.wavelengths[j])
            return 0

        if s.is_mirror:
            material = "mirror"
            coating = None
        else:
            if all_wavelengths:
                material = spectral_material(lens, [s.index(j) for j in range(len(lens.wavelengths))],
                                             [extinction_at(j) for j in range(len(lens.wavelengths))])
            else:
                material = IdealMaterial(s.index(line), extinction_at(line))
            coating = "fresnel" if s.coating == "fresnel" else None
            if s.coating == "film":
                if all_wavelengths:
                    from optiland.coatings import ThinFilmCoating

                    layers = []
                    for layer in s.layers:
                        ns, ks = zip(*(layer.index(wave) for wave in lens.wavelengths), strict=True)
                        layers.append((spectral_material(lens, ns, ks), layer.thickness_nm, None))
                    coating = ThinFilmCoating(before, material, layers)
                else:
                    coating = coating_for(lens, line, i-1)
        pose = {"thickness": s.gap}
        if not coaxial:
            frame = frames[i - 1]
            rx, ry, rz = frame.euler_xyz
            pose = {
                "x": float(frame.origin[0]),
                "y": float(frame.origin[1]),
                "z": float(frame.origin[2]),
                "rx": rx,
                "ry": ry,
                "rz": rz,
            }
        clear = None if unclipped_surfaces and i in unclipped_surfaces else s.clear
        aperture = None if ignore_apertures else physical_aperture(clear, s.apertures)
        o.surfaces.add(
            index=opt_idx,
            **s.geometry(),
            **pose,
            bsdf=scatter[1] if scatter and i == scatter[0] else None,
            coating=coating,
            radius=s.radius or np.inf,
            conic=s.conic,
            material=material,
            is_stop=s.stop,
            aperture=aperture,
        )
        if s.curvature_offset:
            # 环曲面与 Qbfs 的近轴瞄准用顶点曲率，实追迹保留原基圆。
            cy = s.vertex_curvature
            o.surfaces[opt_idx].geometry.paraxial_radius = 1/cy if cy else np.inf
        if not s.is_mirror:
            before = material
        opt_idx += 1
    if coaxial:
        o.surfaces.add(index=opt_idx)
    else:
        img = frames[-1]
        rx, ry, rz = img.euler_xyz
        o.surfaces.add(
            index=opt_idx,
            x=float(img.origin[0]),
            y=float(img.origin[1]),
            z=float(img.origin[2]),
            rx=rx,
            ry=ry,
            rz=rz,
            radius=np.inf,
        )
    distance = lens.object_distance_mm
    if lens.field_type == "angle" and not lens.has_2d_fields:
        o.fields.set_type("angle" if distance is None else "object_height")
        for field in lens.fields:
            # 有限物距按首面顶点定义角度，避免各色入瞳位置变化导致物点漂移。
            height = distance * np.tan(np.radians(field)) if distance else field
            o.fields.add(y=float(height))
    else:
        from .fields import resolve_object_fields

        # 同一物点照明所有谱线。逐色反求同一个像高会人为消除倍率色差。
        resolved = resolve_object_fields(lens, lens.field_reference_line)
        o.fields.set_type(resolved["optiland_type"])
        for ox, oy in resolved["coords"]:
            o.fields.add(x=float(ox), y=float(oy))
    weights = lens.wavelength_weights or [1.0] * len(lens.wavelengths)
    for j in range(len(lens.wavelengths)) if all_wavelengths else [line]:
        o.wavelengths.add(value=lens.wavelengths[j] / 1000, is_primary=j == line, weight=weights[j] if all_wavelengths else 1.0)
    _set_aperture(o, lens, line)
    if lens.polarization != "ignore":
        from optiland.rays.polarization_state import create_polarization

        o.updater.set_polarization(create_polarization(lens.polarization))
    dual = (coaxial and not lens.has_mirrors
            and any(s.is_toroidal for s in lens.surfaces[:o.surfaces.stop_index-1]))
    if lens.aiming == "paraxial" and dual:
        from .dual_pupil import AIMING_MODE

        o.ray_tracer.set_aiming(AIMING_MODE, pupils=entrance_pupils(lens, line, o), distance=distance)
    else:
        o.ray_tracer.set_aiming(lens.aiming)
    if lens.aperture_type == "objectCone":
        from .dual_pupil import CONE_MODE

        chief = o.ray_tracer.ray_aiming_config
        if dual:
            pupils = chief.get("pupils") or entrance_pupils(lens, line, o)
            lengths = [distance + p["epl_mm"] for p in pupils.values()]
        else:
            lengths = [float(np.asarray(o.paraxial.entrance_pupil_axial_position() - o.object_surface.geometry.cs.z).item())]
        if not all(math.isfinite(d) and d > 0 for d in lengths):
            raise ValueError("物方锥角要求入瞳在物点前进方向的有限位置。")
        o.ray_tracer.set_aiming(CONE_MODE, chief=chief, half_angle_deg=lens.aperture_value, sampling=lens.cone_sampling)
    return o


def cardinal_points(lens: Lens, line: int, first: int, last: int, *, system=None):
    """同轴透射面段的两主截面，可复用本谱线的私有模型。"""
    require_coaxial(lens, "光学基点", allow_toroidal=True)
    require_transmissive(lens, "光学基点")
    if not 1 <= first <= last <= len(lens.surfaces):
        raise ValueError(f"请按面序选择首面和末面，范围 S1 至 S{len(lens.surfaces)}。")
    group = lens.surfaces[first-1:last]
    n_in = lens.surfaces[first-2].index(line) if first > 1 else 1.0
    n_out = group[-1].index(line)
    if system is None:
        system = optic(lens, line)

    def section(axis):
        try:
            matrix = system.paraxial.ray_transfer_matrix(first, last)
            return cardinal_axis(group, line, axis, n_in, n_out, matrix)
        except ValueError as exc:
            raise ValueError(f"S{first}–S{last}，{lens.wavelengths[line]:g} nm，{exc}") from exc

    # optic() 已把 Y 向二次项计入顶点曲率。XZ 只取旋转半径。
    y = section("y")
    x = y
    if any(s.is_toroidal for s in group):
        with _xz_section(system, group, first):
            x = section("x")
    return dict(first_surface=first, last_surface=last, n_in=n_in, n_out=n_out,
                axes={"x": x, "y": y}, length_mm=sum(s.gap for s in group[:-1]),
                bfl_y_minus_x_mm=None if x["afocal"] or y["afocal"] else y["bfl_mm"] - x["bfl_mm"],
                engine="Optiland · ray_transfer_matrix",
                note=f"近轴基点 · 物方从 S{first} 顶点量起，像方从 S{last} 顶点量起，沿 +Z 为正。"
                     "焦面按平行光定义。无焦或近无焦方向不列有限基点。")


def normalized_field(system, angle):
    maximum = system.fields.max_field or 1.0
    if system.object_surface.is_infinite:
        return angle / maximum
    return -float(np.asarray(system.object_surface.geometry.cs.z).item()) * np.tan(np.radians(angle)) / maximum


def normalized_field_xy(system, index: int) -> tuple[float, float]:
    """按视场索引返回 Optiland 归一化视场坐标 (Hx, Hy)，支持独立 X/Y 及四种视场类型。"""
    return system.fields.get_field_coords()[index]


def selected_field(system, lens, y, field_number=None):
    return normalized_field_xy(system, lens.field_index(y, field_number))


def fixed_object_fields(lens):
    """在移动像面、缩减谱线表之前按原镜头反求一次，扫描时固定物方。"""
    if lens.field_type in ("angle", "object_height"):
        return lens
    from .fields import resolve_object_fields

    fields = resolve_object_fields(lens, lens.field_reference_line)
    x, y = zip(*fields["coords"], strict=True)
    return lens.model_copy(update=dict(field_type=fields["optiland_type"], fields=list(y),
                                       fields_x=list(x), field_reference_line=0))


def aperture_axes(lens, line, system):
    """用核对过的近轴矩阵计算无限共轭像方 F/# 和当前共轭工作 F/#。"""
    from .optical_solves import axial_exit

    points = cardinal_points(lens, line, 1, len(lens.surfaces), system=system)
    pupils = system.ray_tracer.ray_aiming_config.get("pupils") or entrance_pupils(lens, line, system)
    axes = {}
    for axis, data in points["axes"].items():
        pupil = pupils[axis]
        epd, epl = pupil["epd_mm"], pupil["epl_mm"]
        abcd = data["abcd"]
        height, slope = axial_exit(lens, *abcd[0], *abcd[1])
        distance = lens.object_distance_mm
        h1 = epd / 2 if distance is None else epd / 2 * distance / (distance + epl)
        u = slope * h1
        axes[axis] = dict(pupil, efl_mm=data["efl_mm"], bfl_mm=data["bfl_mm"], power_dpt=data["power_dpt"],
                          abcd=abcd, afocal=data["afocal"], marginal_slope=u,
                          image_distance_mm=None if abs(slope) < 1e-14 else -height/slope,
                          image_fno=None if data["afocal"] else abs(data["efl_mm"]) / epd,
                          paraxial_working_fno=None if abs(u) < 1e-14 else 1 / (2 * abs(u)))
    return axes


def field_axis(lens, count):
    maximum = lens.fields[-1]
    if lens.object_distance_mm is None:
        return np.linspace(0, maximum, count if maximum else 1)
    # Optiland 的场曲和相对照度按归一化物高等间隔采样。
    axis = np.linspace(0, np.tan(np.radians(maximum)), count if maximum else 1)
    result = np.degrees(np.arctan(axis))
    result[-1] = maximum
    return result


def distortion(system, angles, projection="f-tan"):
    from optiland.analysis.distortion_strategies import RotationalDistortionModel

    # 轴上理想像高为零，百分比没有定义。
    field = np.asarray(angles, dtype=float)
    if not field.size:
        return []
    if not system.object_surface.is_infinite and projection != "f-tan":
        raise ValueError("有限物距按物高线性比例计算畸变，请选 f-tan。")
    model = RotationalDistortionModel(distortion_type=projection)
    result = model.compute(
        system,
        np.zeros_like(field),
        normalized_field(system, field),
        system.primary_wavelength,
    )
    transmitted = np.asarray(system.surfaces.intensity[-1]) > 0
    with np.errstate(divide="ignore", invalid="ignore"):
        percent = model.percent(result, signed=True)
    return [
        {
            "field_deg": float(angle),
            "chief_mm": float(actual) if valid and np.isfinite(actual) else None,
            "ideal_mm": float(ideal) if np.isfinite(ideal) else None,
            "percent": float(error) if valid and np.isfinite(error) else None,
        }
        for angle, actual, ideal, error, valid in zip(
            field, result.y_real, result.y_ideal, percent, transmitted, strict=True
        )
    ]


def sample_curve(x, y, frequency):
    x, y = np.asarray(x), np.asarray(y)
    if (
        len(x) < 2
        or len(x) != len(y)
        or not np.all(np.diff(x) > 0)
        or not np.isfinite([x, y]).all()
    ):
        raise ValueError("频率轴或 MTF 数据无效。")
    if not x[0] <= frequency <= x[-1]:
        return None
    return float(np.interp(frequency, x, y))


def chief_intercept(system, field):
    ray = system.trace_generic(*field, 0.0, 0.0, system.primary_wavelength)
    xy = np.array([ray.x[0], ray.y[0]], dtype=float)
    return xy if ray.i[0] > 0 and np.isfinite(xy).all() else None


def chief_ray(system, angle, image_frame=None, propagation_sign=1, *, hx=0.0, hy=None):
    if hy is None:
        hy = normalized_field(system, angle)
    ray = system.trace_generic(hx, hy, 0.0, 0.0, system.primary_wavelength)
    if ray.i[0] <= 0 or not np.isfinite([ray.i[0], ray.x[0], ray.y[0], ray.z[0], ray.L[0], ray.M[0], ray.N[0]]).all():
        return None
    if image_frame is not None:
        pos = image_frame.rotation.T @ (np.array([ray.x[0], ray.y[0], ray.z[0]], dtype=float) - image_frame.origin)
        direction = image_frame.rotation.T @ np.array([ray.L[0], ray.M[0], ray.N[0]], dtype=float)
        return {
            "height_mm": float(pos[1]),
            "x_mm": float(pos[0]),
            "angle_deg": float(np.degrees(np.arctan2(direction[1], abs(direction[2])))),
        }
    out = {
        "height_mm": float(ray.y[0]),
        "angle_deg": float(np.degrees(np.arctan2(ray.M[0], propagation_sign * ray.N[0]))),
    }
    if hx:
        out["x_mm"] = float(ray.x[0])
    return out


def require_wavefront(lens, operation):
    require_coaxial(lens, operation, allow_toroidal=True)
    if lens.has_toroid:
        require_transmissive(lens, operation)


def check_reference_sphere(data, passed):
    # Optiland 0.7.0 对不相交的回投光线把判别式截为 0。核对实际瞳点，避免把最近点当交点。
    radius = data.radius
    if not np.isfinite(radius) or radius <= 0:
        raise ValueError("主光线参考球没有有效采样半径。")
    x, y, z = data.reference_center
    distance = np.sqrt((data.pupil_x[passed]-x)**2 + (data.pupil_y[passed]-y)**2 + (data.pupil_z[passed]-z)**2)
    misses = np.count_nonzero(~np.isclose(distance, radius, rtol=1e-9, atol=1e-8))
    if misses:
        raise ValueError(f"{misses} 条通光光线回投未落在参考球上，请核对像面与出瞳位置。")


def phase_step(waves, valid):
    steps = []
    for axis in (0, 1):
        mask = np.moveaxis(valid, axis, 0)
        adjacent = np.diff(np.moveaxis(waves, axis, 0), axis=0)[mask[:-1] & mask[1:]]
        if adjacent.size:
            steps.append(np.max(np.abs(adjacent)))
    return float(max(steps)) if steps else None


def pupil_phase_step(analysis, data):
    """按 Optiland UniformDistribution 的发射坐标还原网格，不跨遮挡取相位差。"""
    size = analysis.num_rays
    passed = data.intensity > 0
    x, y = (np.rint((axis[passed]+1)*(size-1)/2).astype(int)
            for axis in (analysis.distribution.x, analysis.distribution.y))
    grid = np.full((size, size), np.nan)
    grid[y, x] = data.opd[passed]
    return phase_step(grid, np.isfinite(grid))


def fft_pupil(system, field, grid, lens):
    from optiland.psf.fft import FFTPSF

    # 仅在 FFT 等间距网格上应用，几何积分和 OPD 已单独带权。
    if lens.aperture_type != "objectCone" or lens.cone_sampling == "solid_angle":
        return FFTPSF(system, field, "primary", num_rays=grid, grid_size=grid * 2)
    from .dual_pupil import AngularApodization

    previous = system.apodization
    system.updater.set_apodization(AngularApodization(lens.aperture_value))
    try:
        return FFTPSF(system, field, "primary", num_rays=grid, grid_size=grid * 2)
    finally:
        system.updater.set_apodization(previous)


def fft_psf(system, field, grid, lens, *, check_sampling=False):
    """使用显式 num_rays=grid、grid_size=2*grid 计算 FFT PSF 及其像面间距与截止频率。"""
    from optiland.psf._fft_sampling import pupil_frequency_steps

    psf = fft_pupil(system, field, grid, lens)
    image = np.asarray(psf.psf, dtype=float)
    if not np.isfinite(image).all() or image.max() <= 0:
        raise ValueError("瞳面没有有效的衍射能量。")
    data = psf.get_data(field, system.primary_wavelength)
    sampling = {}
    if check_sampling or lens.has_toroid or lens.aperture_type == "objectCone":
        check_reference_sphere(data, data.intensity > 0)
        step = pupil_phase_step(psf, data)
        if step is None or step > 0.5:
            raise ValueError("FFT 通光瞳点不足或相邻 OPD 差超过半波，请加密瞳面网格。")
        sampling = dict(max_step_waves=step, reference_radius_mm=data.radius,
                        pupil_reference="YZ" if lens.has_toroid else "axial")
    strehl = float(np.asarray(psf.strehl_ratio()).item())
    if lens.aperture_type == "objectCone":
        sampling.update(cone_sampling=lens.cone_sampling, half_angle_deg=lens.aperture_value)
        if lens.polarization == "ignore":
            # 0.7.0 标量 FFT 使用通光点数平方作理想峰值。切趾后需用同振幅零相位峰值。
            amplitude = np.abs(psf.pupils[0])
            strehl *= (np.count_nonzero(amplitude) / amplitude.sum())**2
    # Optiland 0.7 的切向和弧矢频率步长分别由 ±Y、±X 边缘方向余弦标定。
    step_y, step_x = pupil_frequency_steps(system, field, system.primary_wavelength, grid)
    step_x, step_y = (float(np.asarray(v).item()) for v in (step_x, step_y))
    for axis, step in (("X", step_x), ("Y", step_y)):
        if not math.isfinite(step) or step <= 0:
            raise ValueError(f"{axis} 向边缘光线无法标定 FFT 像面间距，请使用惠更斯积分。")
    dx_um, dy_um = (1000 / (psf.grid_size * v) for v in (step_x, step_y))
    return {
        **sampling,
        "image": image,
        "pupil_arrived": int(np.count_nonzero(data.intensity > 0)),
        "pupil_launched": int(data.intensity.size),
        "pupil_grid": int(psf.num_rays),
        "fft_grid": int(psf.grid_size),
        "strehl": float(strehl),
        "pixel_um": (dx_um, dy_um),
        "cutoff_lp_mm": ((grid-1)*step_y, (grid-1)*step_x),
        "nyquist_lp_mm": (500.0 / dy_um, 500.0 / dx_um),
    }


def _shift_otf(otf, frequency, offset_mm):
    """同一像面上的平移相位，频率为 lp/mm，位移为 mm。"""
    return otf * np.exp(-2j * np.pi * frequency * offset_mm) if offset_mm else otf


def _otf_from_psf(image, pixel_um, frequencies, offset_mm=(0., 0.)):
    """在离散光瞳频率网格上由 PSF 的 rfft 计算复 OTF 并线性插值，再施加主光线位移相位。输入按 X/Y，输出沿 T(Y)、S(X)。"""
    total = float(image.sum())
    if not math.isfinite(total) or total <= 0:
        raise ValueError("线扩散函数能量无效。")
    f = np.asarray(frequencies, dtype=float)
    out = []
    for k in (1, 0):
        lsf = image.sum(axis=k) / total
        n = len(lsf)
        otf_grid = np.fft.rfft(np.fft.ifftshift(lsf))
        # 奇数点惠更斯像面在 Nyquist 两侧各有一个共轭频点。
        if n % 2:
            otf_grid = np.append(otf_grid, otf_grid[-1].conj())
        df = 1000.0 / (n * float(pixel_um[k]))
        f_grid = np.arange(len(otf_grid), dtype=float) * df
        ot = np.interp(abs(f), f_grid, otf_grid)
        ot = np.where(f < 0, ot.conj(), ot)
        out.append(_shift_otf(ot, f, float(offset_mm[k])))
    return out[0], out[1]


def _otf_reading(otf, frequency, cutoff):
    """当前频点的归一化复 OTF，零模值的相位无定义。"""
    valid = frequency <= cutoff
    return {
        "at_lp_mm": frequency,
        "value": min(1., float(abs(otf))) if valid else None,
        "range_lp_mm": [0., float(cutoff)],
        "otf_real": float(otf.real) if valid else None,
        "otf_imag": float(otf.imag) if valid else None,
        "phase_deg": float(np.angle(otf, deg=True)) if valid and otf != 0 else None,
    }


def _attach_mtf_curve(reading, frequencies, otf):
    reading.update(frequency=frequencies.tolist(), modulation=np.clip(np.abs(otf), 0., 1.).tolist())
    if reading["value"] is None or reading["at_lp_mm"] > frequencies[-1]:
        return
    # 保留读数两侧的真实采样，避免由单点模值推断过零。
    i = int(np.searchsorted(frequencies, reading["at_lp_mm"]))
    reading["adjacent_otf"] = [
        _otf_reading(otf[j], float(frequencies[j]), reading["range_lp_mm"][1])
        for j in (i-1, i+1) if 0 <= j < len(frequencies)
    ]


def _mtf_frequency_grid(frequency: float, cutoff: float, maximum_frequency=0) -> np.ndarray:
    """生成平滑的频率采样轴（≤250 lp/mm 时按 1 lp/mm 均匀采样，并包含目标读数频率）。"""
    top = min(float(cutoff), maximum_frequency or max(100.0, float(frequency) * 1.25))
    if not math.isfinite(top) or top <= 0:
        return np.array([0.0], dtype=float)
    if top <= 250.0:
        grid = np.arange(0.0, math.floor(top) + 1e-9, 1.0, dtype=float)
        if top - grid[-1] > 1e-6:
            grid = np.append(grid, top)
    else:
        grid = np.linspace(0.0, top, 201, dtype=float)
    if 0.0 <= frequency <= top:
        grid = np.unique(np.append(grid, float(frequency)))
    return grid


def _toroidal_mesh(lens):
    """三维线框的局部矢高，按 96 个方位和 20 个径向区间求值，包含闭合边。"""
    mesh = {}
    angles = np.linspace(0., 2*np.pi, 97)[:, None]
    for i, surface in enumerate(lens.surfaces, 1):
        if surface.is_toroidal or surface.is_freeform:
            r = np.linspace(0., surface.clear, 21)
            z = surface.local_geometry().sag(np.cos(angles)*r, np.sin(angles)*r)
            if not np.isfinite(z).all():
                raise ValueError(f"第 {i} 面线框存在无效矢高（超出有效域或奇异）。")
            mesh[i] = z.tolist()
    return mesh


def _check_tir(lens, line, group, field):
    """同轴透射面。对实际到达净孔内的入射光线检验 Snell 判别式。"""
    from .apertures import physical_aperture

    for j, surface in enumerate(lens.surfaces, 1):
        n1 = lens.surfaces[j-2].index(line) if j > 1 else 1.
        n2 = surface.index(line)
        if n1 <= n2:
            continue
        x, y = group.x[j], group.y[j]
        radius = np.hypot(x, y)
        hit = (group.intensity[j-1] > 0) & np.isfinite(radius) & (radius <= surface.clear)
        if surface.apertures:
            hit &= physical_aperture(surface.clear, surface.apertures).contains(x, y)
        r = radius[hit]
        if not r.size:
            continue
        slope = surface.sag_slope(r)
        dot = (x[hit]*group.L[j-1][hit] + y[hit]*group.M[j-1][hit])
        radial = np.divide(dot, r, out=np.zeros_like(r), where=r>0)
        cosine2 = (group.N[j-1][hit]-slope*radial)**2 / (1+slope**2)
        tir = n1*n1*(1-cosine2) > n2*n2
        if tir.any():
            raise ValueError(f"S{j} · {lens.wavelengths[line]:g} nm · F{field} 有 {tir.sum()} 条光线全反射，"
                             f"最近轴半径 {r[tir].min():.6g} mm。")


def trace(
    lens: Lens,
    rings=8,
    *,
    frequency=None,
    maximum_frequency=0,
    grid=128,
    detail=False,
    with_distortion=False,
    extra_frequencies=(),
    with_chief=False,
    check_tir=False,
    include_mtf_curves=False,
    _psf_cache=None,
    _focus_case=None,
):
    coaxial = lens.is_coaxial
    if with_distortion:
        require_coaxial(lens, "旋转对称畸变计算")
    if frequency is not None:
        require_wavefront(lens, "同轴 FFT MTF 计算")
    lens = shared_aperture(lens)
    frames = surface_frames(lens)
    image_frame = frames[-1]
    final_sign = propagation_signs(lens)[-1]
    want_curves = bool(detail or include_mtf_curves)
    mesh = _toroidal_mesh(lens) if detail and (lens.has_toroid or lens.has_freeform) else None
    result = []
    for line, wave in enumerate(lens.wavelengths):
        if _focus_case is not None and line != _focus_case[0]:
            continue
        o = optic(lens, line)
        epd = float(np.asarray(o.paraxial.EPD()).item())
        fields = []
        profiles = []
        if detail:
            # 截面与三维线框共用镜头数据面型，所有长度保持 mm。
            if coaxial:
                vertex = 0.0
                for surface in lens.surfaces:
                    profiles.append([
                        [float(vertex + surface.sag(h)), float(h)]
                        for h in np.linspace(-surface.clear, surface.clear, 81)
                    ])
                    vertex += surface.gap
            else:
                for surface, frame in zip(lens.surfaces, frames[:-1], strict=True):
                    if surface.is_coordinate_break:
                        profiles.append([])
                        continue
                    pts = []
                    for h in np.linspace(-surface.clear, surface.clear, 81):
                        local = np.array([0.0, float(h), float(surface.sag(h))], dtype=float)
                        glob = frame.origin + frame.rotation @ local
                        pts.append([float(glob[2]), float(glob[1])])
                    profiles.append(pts)
        from optiland.paraxial_path import UnsupportedParaxialGeometryError

        field_points = lens.field_points()
        for f_idx, (fx_val, angle) in enumerate(field_points):
            if _focus_case is not None and f_idx != _focus_case[1]:
                continue
            hx_f, hy_f = normalized_field_xy(o, f_idx)
            flabel = f"({fx_val:g}, {angle:g}){lens.field_unit}" if lens.has_2d_fields else f"{angle:g}{lens.field_unit}"
            try:
                bundle = trace_bundle(o, lens, (hx_f, hy_f), rings)
            except UnsupportedParaxialGeometryError as exc:
                raise ValueError(_UNSUPPORTED_PARAXIAL_MSG) from exc
            except ValueError as exc:
                raise ValueError(f"{flabel}、{wave:g} nm 追迹失败，{exc}") from exc
            group = o.surfaces
            if check_tir:
                _check_tir(lens, line, group, f_idx+1)
            xg, yg, zg = np.asarray(group.x[-1]), np.asarray(group.y[-1]), np.asarray(group.z[-1])
            power = bundle.power
            ok = (power > 0) & np.isfinite(power) & np.isfinite(xg) & np.isfinite(yg) & np.isfinite(zg)
            if not ok.any():
                raise ValueError(f"{angle}°、{wave} nm 没有光线到达像面。")
            if coaxial:
                lx, ly = xg[ok], yg[ok]
            else:
                local_hits = (np.column_stack((xg[ok], yg[ok], zg[ok])) - image_frame.origin) @ image_frame.rotation
                lx, ly = local_hits[:, 0], local_hits[:, 1]
            weights = bundle.weight[ok]
            cx, cy = np.average(lx, weights=weights), np.average(ly, weights=weights)
            dx, dy = lx - cx, ly - cy
            row = {
                **lens.field_info(f_idx),
                "rms_um": float(np.sqrt(np.average(dx**2 + dy**2, weights=weights)) * 1000),
                "image_height_mm": float(cy),
                "arrived": int(ok.sum()),
                "launched": len(xg),
            }
            if lens.aperture_type == "objectCone":
                row.update(cone_sampling=lens.cone_sampling, passed_weight=float(weights.sum()))
            if coaxial or lens.has_toroid:
                row.update(rms_x_um=float(np.sqrt(np.average(dx**2, weights=weights))*1000),
                           rms_y_um=float(np.sqrt(np.average(dy**2, weights=weights))*1000))
            if not coaxial or lens.has_2d_fields:
                row["image_x_mm"] = float(cx)
            if detail or with_chief:
                # 只统计抵达像面的光线，按光线剩余强度计算几何包围能量。
                radii = np.hypot(dx, dy) * 1000
                order = radii.argsort()
                cumulative = np.cumsum(power[ok][order])
                row["ee80_um"] = float(
                    radii[order[np.searchsorted(cumulative, 0.8 * cumulative[-1])]]
                )
                row["geo_um"] = float(radii.max())
                if detail:
                    row["energy"] = {
                        "radius_um": radii[order].tolist(),
                        "fraction": (cumulative / cumulative[-1]).tolist(),
                    }
            if detail:
                row["spots_um"] = (np.column_stack((dx, dy)) * 1000).tolist()
                # 按瞳面采样顺序均匀抽取，逐面保留真实三维交点。
                valid = np.flatnonzero(ok)
                indices = valid[np.linspace(0, len(valid) - 1, min(31, len(valid)), dtype=int)]
                # 取引擎记录的物方光线段。长物距仅裁切显示长度，不改变方向。
                xyz = np.stack((group.x, group.y, group.z), axis=-1)
                span_z = max([abs(float(f.origin[2])) for f in frames] or [0.0])
                z_clip = -max(epd, span_z * 0.12)
                start, hit = xyz[0], xyz[1]
                if not np.isfinite(xyz[:, indices]).all():
                    raise ValueError(f"{angle:g}°、{wave:g} nm 光路中存在无效坐标。")
                clip = (start[:, 2] < z_clip) & (hit[:, 2] > z_clip)
                ratio = (z_clip - start[clip, 2]) / (hit[clip, 2] - start[clip, 2])
                start[clip] += ratio[:, None] * (hit[clip] - start[clip])
                row["rays_xyz_mm"] = xyz[:, indices].transpose(1, 0, 2).tolist()
                near_axis = np.flatnonzero(ok & (np.abs(group.x[1]) < 1e-7))
                pool = near_axis if near_axis.size else valid
                chosen = pool[:: max(1, len(pool) // 7)]
                row["paths"] = [
                    xyz[:, i, :][:, [2, 1]].tolist()
                    for i in chosen
                ]
            row["mean_intensity"] = float(power[ok].sum())
            fields.append(row)
        if detail or with_chief or frequency is not None:
            for field in fields:
                hx_f, hy_f = normalized_field_xy(o, field["field_number"]-1)
                field["chief"] = chief_ray(o, field["field_deg"], None if coaxial else image_frame, final_sign, hx=hx_f, hy=hy_f)
        if with_distortion and not lens.has_2d_fields and lens.field_type == "angle":
            fields[0]["distortion_pct"] = None
            for field, sample in zip(
                fields[1:], distortion(o, lens.fields[1:]), strict=True
            ):
                field["distortion_pct"] = sample["percent"]
        if frequency is not None:
            for row in fields:
                f_idx = row["field_number"] - 1
                if row["chief"] is None:
                    row["mtf"] = {
                        axis: {"at_lp_mm": frequency, "value": None, "range_lp_mm": None,
                               "frequency": [], "modulation": [], "samples": []}
                        for axis in ("T", "S")
                    }
                    continue
                hx_f, hy_f = normalized_field_xy(o, f_idx)
                try:
                    psf_data = fft_psf(o, (hx_f, hy_f), grid, lens)
                except ValueError as exc:
                    raise ValueError(f"视场 ({row['field_x']:g}, {row['field_deg']:g}){lens.field_unit}、{wave:g} nm，{exc}") from exc
                if _psf_cache is not None:
                    _psf_cache[line, f_idx] = psf_data
                eval_freqs = [float(frequency), *(float(v) for v in extra_frequencies)]
                base_otf = _otf_from_psf(
                    psf_data["image"], psf_data["pixel_um"], eval_freqs
                )
                row["mtf"] = {}
                for axis_idx, label in enumerate(("T", "S")):
                    cutoff = psf_data["cutoff_lp_mm"][axis_idx]
                    item = _otf_reading(base_otf[axis_idx][0], frequency, cutoff)
                    if extra_frequencies:
                        item["samples"] = []
                        for freq, otf in zip(extra_frequencies, base_otf[axis_idx][1:], strict=True):
                            item["samples"].append({
                                "frequency": freq, "value": min(1., float(abs(otf))) if freq <= cutoff else None,
                                "otf_real": float(otf.real) if freq <= cutoff else None,
                                "otf_imag": float(otf.imag) if freq <= cutoff else None,
                            })
                    if want_curves:
                        curve_f = _mtf_frequency_grid(frequency, cutoff, maximum_frequency)
                        curve_otf = _otf_from_psf(
                            psf_data["image"], psf_data["pixel_um"], curve_f
                        )
                        _attach_mtf_curve(item, curve_f, curve_otf[axis_idx])
                    row["mtf"][label] = item
        paraxial = first_order(lens, line) if coaxial and not lens.has_toroid and not lens.has_freeform else {"efl_mm": None, "bfl_mm": None, "abcd": None}
        output = dict(
            wavelength_nm=wave, epd_mm=epd, coaxial=coaxial, has_mirrors=lens.has_mirrors,
            **paraxial, fields=fields,
        )
        if frequency is not None:
            output["pupil_grid"] = grid
            output["fft_grid"] = grid * 2
        if not coaxial:
            output["paraxial_note"] = "含偏心、倾斜或坐标断点，不输出同轴近轴焦距和 ABCD 矩阵。"
        elif lens.has_freeform:
            output["paraxial_note"] = "含 XY 多项式或 Zernike 自由曲面，不输出同轴旋转对称近轴焦距和 ABCD 矩阵。"
            output["freeform_domains"] = [
                {
                    "surface": idx,
                    "surface_type": s.surface_type,
                    "clear_mm": float(s.clear),
                    "norm_radius_mm": float(s.effective_norm_radius) if s.effective_norm_radius is not None else None,
                    "domain": f"单位圆盘 r ≤ {s.effective_norm_radius:g} mm" if s.is_zernike else f"通光口径 r ≤ {s.clear:g} mm",
                }
                for idx, s in enumerate(lens.surfaces, 1)
                if s.is_freeform
            ]
        if lens.has_toroid and coaxial and not lens.has_mirrors and not lens.has_freeform:
            try:
                output["paraxial_axes"] = aperture_axes(lens, line, o)
            except ValueError as exc:
                output["paraxial_note"] = f"方向近轴量未通过核对，{exc}"
            else:
                output["paraxial_note"] = "XZ、YZ 分列近轴焦距、入瞳和 F/#。单值入瞳为 Y 向。"
        elif lens.has_toroid and coaxial and not lens.has_freeform:
            output["paraxial_note"] = "柱面或环曲面含反射光路，未计算方向基点。"
        if not coaxial or lens.has_mirrors or mesh:
            output["frames"] = [f.to_dict() for f in frames]
        if detail:
            if mesh:
                output["toroidal_sag_mm"] = mesh
            output["profiles_mm"] = profiles
            output["indices"] = [s.index(line) for s in lens.surfaces]
            output["elements"] = optical_elements(lens, line)
            output["effective_mech_mm"] = effective_mechanical_radii(lens, line)
            if not coaxial:
                span = max(
                    [s.clear for s in lens.surfaces if not s.is_coordinate_break]
                    + [abs(f["image_height_mm"]) for f in fields]
                    + [1.0]
                )
                p0 = image_frame.origin + image_frame.rotation @ np.array([0.0, -span, 0.0])
                p1 = image_frame.origin + image_frame.rotation @ np.array([0.0, span, 0.0])
                output["image_profile_mm"] = [[float(p0[2]), float(p0[1])], [float(p1[2]), float(p1[1])]]
        result.append(output)
    return result


def mtf_sample(item, frequency):
    if item["at_lp_mm"] == frequency:
        return item
    return next((s for s in item.get("samples", []) if s["frequency"] == frequency), None)


def polychromatic_field(lens, lines, index, frequency, *, psfs=None, maximum_frequency=0, contributions=False):
    """在首谱线主光线坐标系合成复 OTF。单点读取直接复用同次追迹的各色复数。"""
    fields = [line["fields"][index] for line in lines]
    weights = lens.wavelength_weights or [1.] * len(lines)
    missing = [f"{line['wavelength_nm']:g} nm" for line, f in zip(lines, fields) if f["chief"] is None]
    fluxes = [f["mean_intensity"] for f in fields]
    powers = [w * flux for w, flux in zip(weights, fluxes, strict=True)]
    bad_flux = [f"{line['wavelength_nm']:g} nm" for line, p in zip(lines, powers) if not math.isfinite(p) or p <= 0]
    if missing or bad_flux:
        reason = (f"主光线未通过（{', '.join(missing)}），无法对齐单色 PSF 计算复色 MTF。" if missing
                  else f"透过通量无效（{', '.join(bad_flux)}），无法计算复色 MTF。")
        return dict(**lens.field_info(index), error=reason, mtf={
            axis: dict(at_lp_mm=frequency, value=None, range_lp_mm=None, frequency=[], modulation=[])
            for axis in ("T", "S")
        })

    xy = np.array([[f["chief"].get("x_mm", 0.), f["chief"]["height_mm"]] for f in fields])
    offsets = xy - xy[0]
    total = sum(powers)
    sources = []
    for i, (dx, dy) in enumerate(offsets):
        source = dict(wavelength_nm=lines[i]["wavelength_nm"], dx_um=float(dx*1000), dy_um=float(dy*1000),
                      flux=fluxes[i], weight=powers[i])
        if contributions:
            source.update(spectral_weight=weights[i], fraction=powers[i]/total)
        sources.append(source)
    mtf = {}
    for axis_index, (axis, coord) in enumerate((("T", 1), ("S", 0))):
        curves = [f["mtf"][axis] for f in fields]
        cutoff = min(c["range_lp_mm"][1] for c in curves)
        if frequency <= cutoff:
            summed = 0j
            for i, curve in enumerate(curves):
                sample = mtf_sample(curve, frequency)
                if sample is None or sample["value"] is None:
                    raise ValueError(f"{lines[i]['wavelength_nm']:g} nm · F{index+1} {axis} 缺少 {frequency:g} lp/mm 读数。")
                mono = complex(sample["otf_real"], sample["otf_imag"])
                aligned = _shift_otf(mono, frequency, offsets[i, coord])
                summed += powers[i] * aligned
                if contributions:
                    term = powers[i] * aligned / total
                    sources[i][axis] = dict(mtf=sample["value"], weighted_real=float(term.real),
                                            weighted_imag=float(term.imag),
                                            phase_deg=float(np.angle(aligned, deg=True)) if aligned else None)
            mtf[axis] = _otf_reading(summed / total, frequency, cutoff)
            if contributions:
                mtf[axis]["aligned_limit"] = sum(src["fraction"] * src[axis]["mtf"] for src in sources)
        else:
            mtf[axis] = _otf_reading(None, frequency, cutoff)
            mtf[axis]["limiting_wavelengths_nm"] = [
                line["wavelength_nm"] for line, curve in zip(lines, curves) if curve["range_lp_mm"][1] == cutoff
            ]
        if psfs is not None:
            freqs = _mtf_frequency_grid(frequency, cutoff, maximum_frequency)
            curve_otf = np.zeros(len(freqs), dtype=complex)
            for i, power in enumerate(powers):
                psf = psfs[i, index]
                otf = _otf_from_psf(psf["image"], psf["pixel_um"], freqs, offsets[i])
                curve_otf += power * otf[axis_index]
            _attach_mtf_curve(mtf[axis], freqs, curve_otf / total)
    return dict(**lens.field_info(index), reference_wavelength_nm=lines[0]["wavelength_nm"], sources=sources, mtf=mtf)


def analyze_lens(
    lens: Lens,
    *,
    rings=8,
    frequency=None,
    maximum_frequency=0,
    grid=128,
    detail=False,
    with_distortion=False,
    include_mtf_curves=False,
):
    """逐色追迹，只有绘制复色曲线才保留各色 PSF。"""
    poly = frequency is not None and lens.is_coaxial and len(lens.wavelengths) > 1
    cache = {} if poly and (detail or include_mtf_curves) else None
    lines = trace(
        lens,
        rings=rings,
        frequency=frequency,
        maximum_frequency=maximum_frequency,
        grid=grid,
        detail=detail,
        with_distortion=with_distortion,
        include_mtf_curves=include_mtf_curves,
        _psf_cache=cache,
    )
    payload: dict = {"lines": lines, "rings": rings, "aiming": lens.aiming,
                     "pupil_reference": "per_wavelength", "polarization": lens.polarization}
    if poly:
        poly_fields = [polychromatic_field(lens, lines, i, frequency, psfs=cache, maximum_frequency=maximum_frequency)
                       for i in range(len(lens.fields))]
        payload["polychromatic_mtf"] = {
            "wavelengths_nm": list(lens.wavelengths),
            "wavelength_weights": lens.wavelength_weights or [1.] * len(lines),
            "pupil_grid": grid,
            "fft_grid": grid * 2,
            "polarization": lens.polarization,
            "aiming": lens.aiming,
            "at_lp_mm": frequency,
            "fields": poly_fields,
        }
    return payload


def polychromatic(lens, field_deg, frequencies, rings=12, grid=128, *, field_number=None):
    """按共同像面坐标对各色 PSF 的复 OTF 作非相干叠加。"""
    from .jobs import progress

    require_wavefront(lens, "同轴多色衍射 MTF")
    lens = shared_aperture(lens)
    f = np.asarray(frequencies, dtype=float)
    otf = np.zeros((2, len(f)), dtype=complex)
    valid = np.ones(otf.shape, dtype=bool)
    total = 0.0
    sources = []
    reference = None
    for i, wave in enumerate(lens.wavelengths):
        progress(f"多色 OTF · Y={field_deg:g}{lens.field_unit}", i, len(lens.wavelengths))
        o = optic(lens, i)
        field = selected_field(o, lens, field_deg, field_number)
        chief = chief_intercept(o, field)
        if chief is None:
            raise ValueError(f"{wave:g} nm 主光线未通过，不能对齐单色 PSF。")
        if reference is None:
            reference = chief
        offset = chief - reference
        bundle = trace_bundle(o, lens, field, rings)
        flux = float(bundle.power.sum())
        weight = flux * (lens.wavelength_weights[i] if lens.wavelength_weights else 1)
        if not np.isfinite(weight) or weight <= 0:
            raise ValueError(f"{wave:g} nm 透过通量无效。")
        psf_data = fft_psf(o, field, grid, lens)
        otf_t, otf_s = _otf_from_psf(
            psf_data["image"], psf_data["pixel_um"], f, offset
        )
        # valid[0] 对应 S（nyquist_lp_mm[1]），valid[1] 对应 T（nyquist_lp_mm[0]）
        valid[0] &= abs(f) <= psf_data["nyquist_lp_mm"][1]
        valid[1] &= abs(f) <= psf_data["nyquist_lp_mm"][0]
        otf[0] += weight * otf_s
        otf[1] += weight * otf_t
        total += weight
        sources.append({"wavelength_nm": wave, "dx_um": float(offset[0] * 1000), "dy_um": float(offset[1] * 1000),
                        "epd_mm": float(np.asarray(o.paraxial.EPD()).item()),
                        "weight": weight, "flux": flux})
    curves = {}
    for i, key in enumerate(("S", "T")):
        curves[key] = [float(min(1.0, abs(v) / total)) if ok else None
                       for v, ok in zip(otf[i], valid[i], strict=True)]
    return {"sources": sources, "mtf": curves}


class AutoAperture(Model):
    rings: int = Field(default=12, ge=3, le=64)
    clear_margin_pct: float = Field(default=0.0, ge=0.0, le=50.0, description="净半口径百分比余量 %")
    clear_margin_mm: float = Field(default=0.0, ge=0.0, le=50.0, description="净半口径固定余量 mm")
    mech_margin_mm: float = Field(default=0.0, ge=0.0, le=50.0, description="机械半直径相对元件最大净半口径的附加余量 mm")
    scope: Literal["auto_only", "all_non_stop"] = Field(
        default="auto_only",
        description="auto_only 仅更新 clear_mode=auto 的面；all_non_stop 更新全部非光阑且不受求解控制的光学面并设为 auto",
    )
    update_mech: bool = Field(default=True, description="是否同步更新镜片或胶合组的机械半直径")


def compute_apertures(lens: Lens, spec: AutoAperture) -> dict:
    """按全视场全波长实光线（含主轴四方位边缘光线）计算净半口径与机械半直径，保护光阑与求解控制面。"""
    lens_tr = shared_aperture(lens)
    coaxial = lens_tr.is_coaxial
    frames = surface_frames(lens_tr)
    surf_map = optical_surface_indices(lens_tr)
    solve_protected = {r.surface for r in lens_tr.solves if r.parameter == "clear"}
    targets: set[int] = set()
    for i, s in enumerate(lens_tr.surfaces, 1):
        if s.is_coordinate_break or s.stop or i in solve_protected:
            continue
        if spec.scope == "all_non_stop" or s.clear_mode == "auto":
            targets.add(i)

    ray_max: dict[int, float] = {i: 0.0 for i in range(1, len(lens_tr.surfaces) + 1)}
    cardinal_px = np.array([0.0, 0.0, 1.0, -1.0], dtype=float)
    cardinal_py = np.array([1.0, -1.0, 0.0, 0.0], dtype=float)

    def _record_hits(grp) -> None:
        for i, s in enumerate(lens_tr.surfaces, 1):
            if s.is_coordinate_break:
                continue
            opt_i = surf_map[i]
            xg = np.asarray(grp.x[opt_i])
            yg = np.asarray(grp.y[opt_i])
            zg = np.asarray(grp.z[opt_i])
            inten = np.asarray(grp.intensity[opt_i])
            ok = (inten > 0) & np.isfinite(xg) & np.isfinite(yg) & np.isfinite(zg)
            if not ok.any():
                continue
            if coaxial:
                rr = np.hypot(xg[ok], yg[ok])
            else:
                fr = frames[i - 1]
                local = (np.column_stack((xg[ok], yg[ok], zg[ok])) - fr.origin) @ fr.rotation
                rr = np.hypot(local[:, 0], local[:, 1])
            rmax = float(rr.max())
            ray_max[i] = max(ray_max[i], rmax)

    for line_idx, wave in enumerate(lens_tr.wavelengths):
        o = optic(lens_tr, line_idx, unclipped_surfaces=targets or None)
        for field in o.fields.get_field_coords():
            trace_bundle(o, lens_tr, field, spec.rings)
            _record_hits(o.surfaces)
            o.trace_generic(*field, cardinal_px, cardinal_py, wave / 1000.0)
            _record_hits(o.surfaces)

    updated_dict = lens.model_dump()
    old_effective_mech = effective_mechanical_radii(lens)
    notes_by_surface: dict[int, str] = {}
    new_clears: dict[int, float] = {}
    for i, s in enumerate(lens.surfaces, 1):
        sdict = updated_dict["surfaces"][i - 1]
        if s.is_coordinate_break:
            notes_by_surface[i] = "坐标断点，无物理口径"
            continue
        if s.stop:
            notes_by_surface[i] = "光阑面，保持原值"
            continue
        if i in solve_protected:
            notes_by_surface[i] = "受求解控制，保持原值"
            continue
        if i not in targets:
            notes_by_surface[i] = "用户固定口径，保持原值"
            continue
        rmax = ray_max[i]
        if rmax <= 0 or not math.isfinite(rmax):
            raise ValueError(f"第 {i} 面未接收到有效光线，无法自动计算净半口径。")
        new_clear = round(rmax * (1.0 + spec.clear_margin_pct / 100.0) + spec.clear_margin_mm, 6)
        if s.radius is not None and (1.0 + s.conic) > 0:
            max_valid = abs(s.radius) / math.sqrt(1.0 + s.conic)
            if new_clear >= max_valid:
                raise ValueError(
                    f"第 {i} 面自动净半口径 {new_clear:g} mm 超出面型有效半径上限 {max_valid:g} mm。"
                )
        sdict["clear"] = new_clear
        sdict["clear_mode"] = "auto"
        new_clears[i] = new_clear
        if sdict.get("mech") is not None and sdict["mech"] < new_clear:
            sdict["mech"] = new_clear
        notes_by_surface[i] = "已按实光线更新为自动口径"

    # 先按新 clear 构造候选，以便按元件分组更新机械半直径
    candidate = Lens.model_validate(updated_dict)
    if spec.update_mech:
        elems = optical_elements(candidate)
        elem_member = set()
        for elem in elems:
            elem_surfs = elem["surfaces"]
            elem_member.update(elem_surfs)
            touches_target = any(sn in targets for sn in elem_surfs)
            if not touches_target and spec.scope == "auto_only":
                continue
            target_mech = round(elem["clear_max_mm"] + spec.mech_margin_mm, 6) if spec.mech_margin_mm > 0 else None
            for sn in elem_surfs:
                updated_dict["surfaces"][sn - 1]["mech"] = target_mech
        for i, s in enumerate(lens.surfaces, 1):
            if i in elem_member or i not in targets:
                continue
            if spec.mech_margin_mm > 0:
                updated_dict["surfaces"][i - 1]["mech"] = round(updated_dict["surfaces"][i - 1]["clear"] + spec.mech_margin_mm, 6)
            else:
                updated_dict["surfaces"][i - 1]["mech"] = None
        candidate = Lens.model_validate(updated_dict)

    new_effective_mech = effective_mechanical_radii(candidate)
    rows = []
    for i, (old_s, new_s) in enumerate(zip(lens.surfaces, candidate.surfaces, strict=True), 1):
        rows.append({
            "surface": i,
            "surface_type": new_s.surface_type,
            "stop": new_s.stop,
            "clear_mode": new_s.clear_mode,
            "ray_max_mm": None if new_s.is_coordinate_break else ray_max[i],
            "old_clear_mm": old_s.clear,
            "new_clear_mm": new_s.clear,
            "old_mech_mm": old_s.mech,
            "new_mech_mm": new_s.mech,
            "old_effective_mech_mm": old_effective_mech[i - 1],
            "effective_mech_mm": new_effective_mech[i - 1],
            "updated": i in new_clears,
            "note": notes_by_surface[i],
        })
    return {
        "lens": candidate.model_dump(),
        "elements": optical_elements(candidate),
        "rows": rows,
    }
