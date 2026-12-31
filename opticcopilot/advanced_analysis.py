"""Spectral, defocus and field analyses on the actual sequential optical model."""

import numpy as np
from scipy.ndimage import map_coordinates

from .aberrations import wavefront_pupil
from .cone import trace_bundle
from .imaging import (_otf_from_psf, chief_intercept, fft_psf, field_axis, fixed_object_fields,
                      normalized_field, normalized_field_xy, optic, pupil_phase_step, selected_field)
from .jobs import progress
from .model import Lens

WAVE_KINDS = {"wave_rms_spectrum", "wave_rms_focus", "wave_rms_map"}
HUYGENS_SCANS = {"huygens_mtf", "huygens_focus_mtf", "huygens_field_mtf"}
TRANSFER_KINDS = {"poly_focus_mtf", "geometric_focus_mtf", "mtf3d"} | HUYGENS_SCANS


def _shifted(lens, dz):
    if not dz:
        return lens
    # Freeze the solved prescription; moving only the image surface is intentional.
    data = lens.model_dump(exclude={"solves"})
    data["surfaces"][-1]["gap"] = lens.surfaces[-1].gap + float(dz)
    return Lens.model_validate(data)


def rms_vs_field(lens, spec):
    if not lens.fields[-1]:
        raise ValueError("请增加非零视场。")
    angles = field_axis(lens, spec.field_points).tolist() if spec.field_points else lens.fields
    lines = range(len(lens.wavelengths)) if spec.all_wavelengths else [spec.line]
    wavefront = spec.rms_data == "wavefront"
    quantity = "波前 RMS λ" if wavefront else "光斑 RMS μm"
    series, rows = [], []
    for line in lines:
        system, wave = optic(lens, line), lens.wavelengths[line]
        values = []
        for angle in angles:
            h = normalized_field(system, angle) * (-1 if spec.orientation.startswith("-") else 1)
            field = (h, 0.) if spec.orientation.endswith("X") else (0., h)
            error = ""
            if wavefront:
                point = _wave_point(lens, system, field, wave, spec)
                value = point["rms_waves"]
                arrived, launched = point["arrived"], point["launched"]
                error = point.get("error", "")
            else:
                xy, weights, launched = _rays(system, field, spec.rings, lens, geometric=True)
                arrived, value = len(xy), None
                if arrived:
                    center = (chief_intercept(system, field) if spec.rms_reference == "chief_ray"
                              else np.average(xy, axis=0, weights=weights))
                    if center is not None:
                        value = float(1000 * np.sqrt(np.average(np.sum((xy-center)**2, axis=1), weights=weights)))
                    else:
                        error = "主光线未通过"
                else:
                    error = "无有效光线"
            values.append(value)
            rows.append([angle, wave, value, arrived, launched, error])
            progress("RMS 随视场", len(rows), len(lines)*len(angles))
        series.append({"name": f"{wave:g} nm", "y": values})
    reference = ("主光线参考球" if wavefront else "主光线" if spec.rms_reference == "chief_ray" else "几何质心")
    return {"curves": [{"title": f"{quantity} / 半视场 ° · {spec.orientation}", "x": angles, "series": series}],
            "columns": ["半视场 °", "波长 nm", quantity, "通过", "发射", "备注"], "rows": rows,
            "note": f"{reference} · 逐谱线计算 · 只统计有效光线",
            "wavelengths_nm": [lens.wavelengths[i] for i in lines]}


def _focus_positions(spec):
    return np.linspace(-spec.half_span_mm, spec.half_span_mm, 2 * spec.steps + 1)


def _rays(system, field, rings, lens, *, geometric=False):
    bundle = trace_bundle(system, lens, field, rings)
    power = bundle.power
    group = system.surfaces
    x, y = np.asarray(group.x[-1]).ravel(), np.asarray(group.y[-1]).ravel()
    passed = (power > 0) & np.isfinite(x) & np.isfinite(y) & np.isfinite(power)
    weights = bundle.weight if geometric else power
    return np.column_stack((x[passed], y[passed])), weights[passed], len(power)


def _wave_point(lens, system, field, wave, spec):
    """Effective pupil counts are measured on each real OPD trace, including clipped rays."""
    point = {
        "rms_waves": None,
        "rms_nm": None,
        "pv_waves": None,
        "arrived": None,
        "launched": None,
        "flux": None,
    }
    try:
        if chief_intercept(system, field) is None:
            raise ValueError("主光线未通过，无法建立波前参考球。")
        _, data, values, passed, _, weights = wavefront_pupil(
            lens, system, field, spec.rings, spec.remove_tilt
        )
        intensity = np.asarray(data.intensity)[passed]
        valid = values[passed]
        rms = float(np.sqrt(np.average(valid**2, weights=weights[passed])))
        point.update(
            rms_waves=rms,
            rms_nm=rms * wave,
            pv_waves=float(np.ptp(valid)),
            reference_radius_mm=data.radius,
            arrived=int(passed.sum()),
            launched=int(passed.size),
            flux=float(weights[passed] @ intensity),
        )
    except (ArithmeticError, ValueError, np.linalg.LinAlgError) as exc:
        point["error"] = str(exc)
        # OPD may be undefined despite some transmitted rays, so preserve actual clipping.
        try:
            bundle = trace_bundle(system, lens, field, spec.rings)
            group = system.surfaces
            intensity = bundle.intensity
            live = (intensity > 0) & np.isfinite(intensity) & np.isfinite(group.x[-1]) & np.isfinite(group.y[-1])
            point.update(
                arrived=int(live.sum()),
                launched=intensity.size,
                flux=float(bundle.power[live].sum()),
            )
        except (ArithmeticError, ValueError):
            pass
    return point


def wave_distribution(lens, spec):
    """RMS/PV at full pupil, either along focus, wavelength, or a real XY field grid."""
    kind = spec.kind
    waves = lens.wavelengths
    focus = _focus_positions(spec) if kind == "wave_rms_focus" else [0.0]
    points = []
    base = {
        "rings": spec.rings,
        "remove_tilt": spec.remove_tilt,
        "reference": "chief_ray_sphere",
        "wavelengths_nm": waves,
        "wavelength_weights": lens.wavelength_weights or [1.0] * len(waves),
    }
    if kind == "wave_rms_map":
        if spec.map_size % 2 != 1:
            raise ValueError("二维场分布网格必须为奇数点。")
        half = spec.map_size // 2
        coords = [
            (i, j)
            for j in range(-half, half + 1)
            for i in range(-half, half + 1)
            if i * i + j * j <= half * half
        ]
        extent = float(optic(lens, spec.line).fields.max_field)
        if not extent:
            raise ValueError("二维场分布需要至少一个非零视场。")
        for line, wave in enumerate(waves):
            system = optic(lens, line)
            for i, j in coords:
                progress("二维视场波前追迹", len(points), len(coords) * len(waves))
                x, y = i / half, j / half
                points.append(
                    dict(
                        wavelength_nm=wave,
                        ix=i + half,
                        iy=j + half,
                        x=float(x * extent),
                        y=float(y * extent),
                        **_wave_point(lens, system, (x, y), wave, spec),
                    )
                )
        base.update(
            size=spec.map_size,
            extent=float(extent),
            unit="mm" if lens.object_distance_mm else "°",
        )
    else:
        base_lens = fixed_object_fields(lens)
        index = lens.field_index(spec.field_deg, spec.field_number)
        original = lens.field_info(index)
        for dz in focus:
            try:
                shifted = _shifted(base_lens, dz)
                failure = None
            except ValueError as exc:
                failure = str(exc)
            for line, wave in enumerate(waves):
                progress("光程差波前分布", len(points), len(focus) * len(waves))
                row = {
                    "dz_mm": float(dz),
                    "wavelength_nm": wave,
                    **original,
                }
                try:
                    if failure is not None:
                        raise ValueError(failure)
                    system = optic(shifted, line)
                    field = normalized_field_xy(system, index)
                    row.update(_wave_point(lens, system, field, wave, spec))
                except (ArithmeticError, ValueError) as exc:
                    row["error"] = str(exc)
                points.append(row)
        base["focus_mm"] = [float(v) for v in focus]
    measure = "按物方立体角加权" if lens.aperture_type == "objectCone" else "按通光瞳点等权"
    return dict(
        base,
        points=points,
        note=f"主光线参考球 · 波前 RMS {measure}。去活塞与倾斜时另计剩余光强。",
    )


def _huygens_sampling(system, opd, data, passed):
    """由实际积分瞳在主光线像点处的方向余弦跨度估计两个方向的局部带宽。"""
    # 惠更斯球面子波到像点的相位梯度为方向余弦 / λ。强度的频率由两子波之差给出。
    scale = 1000 / (system.primary_wavelength * data.radius)
    cx, cy = (float(np.ptp(axis[passed]) * scale) for axis in (data.pupil_x, data.pupil_y))
    if min(cx, cy) <= 0:
        raise ValueError("通光瞳点未覆盖两个方向，无法确定二维惠更斯采样间距。")
    return dict(reference_radius_mm=data.radius, cutoff_x_lp_mm=cx, cutoff_y_lp_mm=cy,
                max_step_waves=pupil_phase_step(opd, data))


def _cone_huygens(opd, data, passed, weights, pitch, size, wavelength_mm):
    """有限物点均匀辐射。以实光线投到参考球的局部面元作 Optiland 惠更斯求积。"""
    from optiland.psf.huygens_fresnel_strategies import NumbaSummation

    q = np.column_stack((data.pupil_x, data.pupil_y, data.pupil_z))[passed]
    n = opd.num_rays
    x, y = (1 + np.rint((p[passed]+1)*(n-1)/2).astype(int) for p in (opd.distribution.x, opd.distribution.y))
    grid = np.full((n+2, n+2, 3), np.nan)
    grid[y, x] = q

    # 在相邻通光点上按网格步长拟合两个切向量。圆盘四极点只有内侧、斜向邻点。
    offsets = np.array([(i, j) for i in (-1, 0, 1) for j in (-1, 0, 1) if i or j])
    delta = grid[y[:, None]+offsets[:, 1], x[:, None]+offsets[:, 0]] - q[:, None, :]
    valid = np.isfinite(delta[:, :, 0])
    basis = offsets * valid[:, :, None]
    transposed = basis.transpose(0, 2, 1)
    try:
        tangent = np.linalg.solve(transposed @ basis, transposed @ np.where(valid[:, :, None], delta, 0.))
    except np.linalg.LinAlgError as exc:
        raise ValueError("通光邻点不足以估计参考球面元，请加密惠更斯瞳面。") from exc
    center = np.asarray(data.reference_center)
    normal = (center - q) / data.radius
    signed = np.sum(np.cross(tangent[:, 0], tangent[:, 1]) * normal, axis=1)
    if not (np.all(signed > 0) or np.all(signed < 0)):
        raise ValueError("出瞳映射退化或折叠，无法用单层参考球积分。请核对焦面和瞳采样。")
    area = np.abs(signed)
    # dP ∝ I dΩ，|E|² dA = dP。积分项 E dA 的权重为 sqrt(dΩ dA)。
    factor = np.sqrt(weights[passed] * area)
    offset = (np.arange(size) - size//2) * pitch
    xx, yy = np.meshgrid(center[0] + offset, center[1] + offset)
    zz = np.full_like(xx, center[2])
    kernel = NumbaSummation()
    components = ([np.sqrt(data.intensity[passed])] if data.E_exits is None else
                  [e[passed, j] for e in data.E_exits for j in range(3)])
    path = data.opd[passed] * wavelength_mm
    image = sum(kernel.compute(xx, yy, zz, *q.T, amp * factor, path, wavelength_mm,
                               data.radius, data.reference_center) for amp in components)
    return image, float(area.sum())


def huygens_image(system, field, spec, lens):
    """Optiland integrates the actual exit pupil. Pitch is in mm internally."""
    from optiland.psf.huygens_fresnel import HuygensPSF
    from optiland.utils import get_working_FNO

    pitch = spec.huygens_pitch_um / 1000 or None
    sampling = {}
    cone = lens.aperture_type == "objectCone"
    if lens.has_toroid or cone:
        opd, data, _, passed, _, weights = wavefront_pupil(lens, system, field, spec.huygens_pupil, False, "uniform")
        sampling = _huygens_sampling(system, opd, data, passed)
        sampling["pupil_reference"] = "YZ" if lens.has_toroid else "axial"
        cutoff = max(sampling["cutoff_x_lp_mm"], sampling["cutoff_y_lp_mm"])
        # 沿用 Optiland 的两倍奈奎斯特采样，两个方向使用相同的物理像素间距。
        if pitch is None:
            pitch = 0.25 / cutoff
    if cone:
        image, area = _cone_huygens(opd, data, passed, weights, pitch, spec.huygens_image, system.primary_wavelength / 1000)
        sampling.update(cone_sampling=lens.cone_sampling, half_angle_deg=lens.aperture_value,
                        reference_area_mm2=area, passed_weight=float(weights[passed].sum()))
        pupil = np.asarray(data.intensity)
        integrator = "Optiland · NumbaSummation"
    else:
        psf = HuygensPSF(
            system, field, "primary", num_rays=spec.huygens_pupil,
            image_size=spec.huygens_image, strategy="chief_ray", remove_tilt=False,
            pixel_pitch=pitch, oversample=2,
        )
        image = np.asarray(psf.psf, dtype=float)
        pitch = float(psf.pixel_pitch)
        pupil = np.asarray(psf.get_data(field, system.primary_wavelength).intensity)
        integrator = type(psf).__name__
    if not np.isfinite(pitch) or pitch <= 0 or not np.isfinite(image).all() or image.sum() <= 0:
        raise ValueError("惠更斯积分未得到有效的像面间距或能量。")
    arrived = int(np.count_nonzero(pupil > 0))
    if not arrived:
        raise ValueError("惠更斯积分没有有效出瞳采样。")
    nyquist = 0.5 / pitch
    if not sampling:
        cutoff = nyquist / 2
        if spec.huygens_pitch_um:
            fno = float(get_working_FNO(system, field, system.primary_wavelength))
            cutoff = 1000 / (fno * system.primary_wavelength)
    if sampling:
        sampling["pupil_undersampled"] = sampling["max_step_waves"] is None or sampling["max_step_waves"] > 0.5
    edge = image[[0, -1], :].sum() + image[1:-1, [0, -1]].sum()
    return image, {
        **sampling,
        "integrator": integrator,
        "pupil_grid": spec.huygens_pupil, "image_grid": spec.huygens_image,
        "pupil_arrived": arrived, "pupil_launched": int(pupil.size),
        "pixel_um": [pitch * 1000] * 2, "window_um": pitch * 1000 * spec.huygens_image,
        "edge_fraction": float(edge / image.sum()),
        "nyquist_lp_mm": nyquist, "reference_cutoff_lp_mm": float(cutoff),
        "undersampled": bool(nyquist < cutoff or sampling.get("pupil_undersampled")),
        "frequency_step_lp_mm": 1 / (pitch * spec.huygens_image),
    }


def _spectral_sources(lens, spec, diffraction_mode, *, position_index=0, position_count=1, field_index=None):
    """Generate ray samples and physical PSFs for common-image transfer."""
    huygens = spec.kind in HUYGENS_SCANS
    sources = []
    payload = []
    reference = None
    error = None
    lines = [spec.line] if huygens and not spec.huygens_all else range(len(lens.wavelengths))
    for line in lines:
        wave = lens.wavelengths[line]
        if huygens:
            location = f"场号 {field_index + 1}" if field_index is not None else f"Y={spec.field_deg:g}{lens.field_unit}"
            progress(f"惠更斯积分 · {location} · {wave:g} nm",
                     position_index * len(lines) + len(sources), position_count * len(lines))
        source = {
            "wavelength_nm": wave,
            "spectral_weight": (
                lens.wavelength_weights[line] if lens.wavelength_weights else 1.0
            ),
            "flux": 0.0,
            "weight": 0.0,
            "normalized_weight": 0.0,
            "arrived": None,
            "launched": None,
            "dx_um": None,
            "dy_um": None,
        }
        sources.append(source)
        try:
            system = optic(lens, line)
            source["epd_mm"] = float(np.asarray(system.paraxial.EPD()).item())
            if field_index is not None:
                field = normalized_field_xy(system, field_index)
            elif spec.kind == "huygens_field_mtf" and spec.field_points:
                field = (0., normalized_field(system, spec.field_deg))
            else:
                field = selected_field(system, lens, spec.field_deg, spec.field_number)
            xy, power, launched = _rays(system, field, spec.rings, lens)
            flux = float(power.sum())
            source.update(
                arrived=len(power),
                launched=launched,
                flux=flux,
                weight=flux * source["spectral_weight"],
            )
            if not len(power):
                source["error"] = "全部光线被截；透过通量为零。"
                continue
            if diffraction_mode:
                center = chief_intercept(system, field)
                if center is None:
                    raise ValueError("主光线未通过，不能对齐单色 PSF。")
            else:
                center = (power / power.sum()) @ xy
            if reference is None:
                reference = center
            offset = center - reference
            source.update(
                dx_um=float(offset[0] * 1000),
                dy_um=float(offset[1] * 1000),
                image_x_mm=float(center[0]),
                image_y_mm=float(center[1]),
            )
            if diffraction_mode:
                if huygens:
                    image, report = huygens_image(system, field, spec, lens)
                    source.update(report)
                else:
                    report = fft_psf(system, field, spec.grid, lens)
                    image = report["image"]
                    source["fft_grid"] = report["fft_grid"]
                pitch = np.asarray(report["pixel_um"], dtype=float) / 1000
                source.update(
                    nyquist_x=float(0.5 / pitch[0]),
                    nyquist_y=float(0.5 / pitch[1]),
                    pixel_x_um=float(pitch[0] * 1000),
                    pixel_y_um=float(pitch[1] * 1000),
                    pupil_arrived=report["pupil_arrived"],
                    pupil_launched=report["pupil_launched"],
                    pupil_grid=report["pupil_grid"],
                )
                # The PSF uses a chief-ray-centered reference. Align every color in common
                # physical image coordinates before taking the modulus of its summed OTF.
                payload.append((source, image / image.sum(), pitch, offset))
            else:
                payload.append((source, xy - reference, power / power.sum()))
        except (ArithmeticError, ValueError) as exc:
            source["error"] = str(exc)
            error = f"{wave:g} nm: {exc}"
    total = sum(p[0]["weight"] for p in payload)
    if not total:
        error = error or "无有效透过通量。"
    if total:
        for source, *_ in payload:
            source["normalized_weight"] = source["weight"] / total
    return sources, payload, error


def _transfer_axes(payload, frequency, diffraction_mode):
    otf = {axis: np.zeros(len(frequency), complex) for axis in ("S", "T")}
    valid = {axis: np.ones(len(frequency), bool) for axis in ("S", "T")}
    for item in payload:
        source = item[0]
        w = source["normalized_weight"]
        if diffraction_mode:
            _, image, pitch, offset = item
            t, s = _otf_from_psf(image, pitch * 1000, frequency, offset)
            for k, (axis, response) in enumerate((("S", s), ("T", t))):
                valid[axis] &= abs(frequency) <= 0.5 / pitch[k]
                otf[axis] += w * response
        else:
            _, xy, weights = item
            for k, axis in enumerate(("S", "T")):
                otf[axis] += w * (
                    np.exp(-2j * np.pi * np.outer(frequency, xy[:, k])) @ weights
                )
    return {
        k: [
            float(abs(v)) if ok else None
            for v, ok in zip(otf[k], valid[k], strict=True)
        ]
        for k in otf
    }


def _transfer_surface(payload, frequency):
    fx, fy = np.meshgrid(frequency, frequency)
    otf = np.zeros(fx.shape, complex)
    valid = np.ones(otf.shape, bool)
    for source, image, pitch, offset in payload:
        ny, nx = image.shape
        valid &= (abs(fx) <= 0.5 / pitch[0]) & (abs(fy) <= 0.5 / pitch[1])
        # 与 _otf_from_psf 共用原点和频率步长。负频率在 FFT 数组尾部。
        grid = np.fft.fft2(np.fft.ifftshift(image))
        coords = [fy * (ny * pitch[1]), fx * (nx * pitch[0])]
        response = map_coordinates(grid, coords, order=1, mode="grid-wrap")
        phase = np.exp(-2j * np.pi * (fx * offset[0] + fy * offset[1]))
        otf += source["normalized_weight"] * response * phase
    return np.where(valid, abs(otf), None).tolist()


def _surface_png(frequency, values):
    from base64 import b64encode
    from io import BytesIO

    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    figure = Figure(figsize=(9, 7), dpi=115)
    FigureCanvasAgg(figure)
    axis = figure.add_subplot(projection="3d")
    fx, fy = np.meshgrid(frequency, frequency)
    z = np.asarray(values, dtype=float)
    axis.plot_surface(fx, fy, np.ma.masked_invalid(z), cmap="viridis", vmin=0, vmax=1)
    axis.set(xlabel="fx (lp/mm)", ylabel="fy (lp/mm)", zlabel="MTF", zlim=(0, 1))
    stream = BytesIO()
    figure.savefig(stream, format="png", bbox_inches="tight")
    figure.clear()
    return b64encode(stream.getvalue()).decode("ascii")


def _sampled_extrema(samples, frequency, by_field):
    """Compare the weaker direction at actual samples, excluding aliased data."""
    extrema = []
    for i, f in enumerate(frequency):
        valid = []
        for j, row in enumerate(samples):
            t, s = row["mtf"]["T"][i], row["mtf"]["S"][i]
            if t is not None and s is not None and not row.get("undersampled"):
                valid.append((j, min(t, s)))
        point = {"frequency_lp_mm": float(f), "valid": len(valid), "index": None}
        if f > 0 and valid:
            # Ties favour the nominal plane or the smaller field.
            if by_field:
                j, value = min(valid, key=lambda v: v[1])
            else:
                j, value = max(valid, key=lambda v: (v[1], -abs(samples[v[0]]["dz_mm"])))
            point.update(index=j, mtf=value, field_number=samples[j].get("field_number"),
                         field_deg=samples[j]["field_deg"], field_x=samples[j]["field_x"],
                         field_unit=samples[j]["field_unit"], dz_mm=samples[j]["dz_mm"],
                         at_scan_limit=not by_field and j in (0, len(samples)-1))
        extrema.append(point)
    return extrema


def transfer_analysis(lens, spec, detail):
    geometric = spec.kind == "geometric_focus_mtf"
    spatial = spec.kind == "mtf3d"
    if spatial:
        frequency = np.linspace(-spec.frequency, spec.frequency, spec.frequency_samples)
        sources, payload, error = _spectral_sources(lens, spec, True)
        values = (
            [[None] * len(frequency) for _ in frequency]
            if error
            else _transfer_surface(payload, frequency)
        )
        result = {
            "frequencies_lp_mm": frequency.tolist(),
            "mtf2d": values,
            "sources": sources,
            "reference": "first_transmitted_chief_ray",
            "note": "多色二维复 OTF 非相干叠加后取模；三维曲面 X/Y 为空间频率，Z 为 MTF。各色以实际主光线对齐。超出任一有效谱线 Nyquist 范围的样点留空。",
        }
        if error:
            result["error"] = error
        elif detail:
            result["png"] = _surface_png(frequency, values)
    else:
        frequency = np.linspace(0, spec.frequency, spec.frequency_samples)
        samples = []
        by_field = spec.kind in ("huygens_mtf", "huygens_field_mtf")
        huygens = spec.kind in HUYGENS_SCANS
        if spec.kind == "huygens_mtf":
            positions = lens.fields if spec.huygens_all_fields else [spec.field_deg]
        elif by_field:
            positions = field_axis(lens, spec.field_points) if spec.field_points else lens.fields
            if len(positions) < 2:
                raise ValueError("惠更斯随视场 MTF 需要至少一个非零视场。")
        else:
            positions = _focus_positions(spec)
            stage = "几何离焦 MTF" if geometric else "多色衍射离焦 MTF"
        system_fields = (spec.kind == "huygens_mtf" and spec.huygens_all_fields) or (
            spec.kind == "huygens_field_mtf" and not spec.field_points)
        base_lens = lens if by_field else fixed_object_fields(lens)
        for index, position in enumerate(positions):
            if not huygens:
                progress(stage, len(samples), len(positions))
            dz = 0.0 if by_field else float(position)
            angle = float(position) if by_field else spec.field_deg
            # 离焦时物点已换算为物方坐标，原场号和显示坐标仍取自未移动的镜头。
            field_index = index if system_fields else (spec.field_number - 1 if spec.field_number else None)
            row = (lens.field_info(field_index) if field_index is not None
                   else {"field_deg": angle, "field_x": 0., "field_unit": lens.field_unit})
            row["dz_mm"] = dz
            try:
                shifted = _shifted(base_lens, dz)
                local = spec.model_copy(update={"field_deg": angle}) if by_field else spec
                sources, payload, error = _spectral_sources(
                    shifted, local, not geometric, position_index=index, position_count=len(positions), field_index=field_index,
                )
                row["sources"] = sources
                if error:
                    row["error"] = error
                else:
                    row["mtf"] = _transfer_axes(payload, frequency, not geometric)
                    if huygens:
                        row["nyquist_lp_mm"] = min(item[0]["nyquist_lp_mm"] for item in payload)
                        row["undersampled"] = any(item[0]["undersampled"] for item in payload)
            except (ArithmeticError, ValueError) as exc:
                row["error"] = str(exc)
            if "mtf" not in row:
                row["mtf"] = {axis: [None] * len(frequency) for axis in ("T", "S")}
            samples.append(row)
        result = {
            "frequencies_lp_mm": frequency.tolist(),
            "samples": samples,
            "reference": "first_transmitted_centroid"
            if geometric
            else "first_transmitted_chief_ray",
            "note": (
                "各离焦面真实像面落点按剩余光强、谱线权重求复 OTF，不含衍射。"
                "共用像面坐标保留横向色差；高频可靠度受瞳采样限制。"
                if geometric
                else "实际移动像面，逐色 FFT PSF 以主光线对齐，复 OTF 按通量和光谱权重叠加。"
                "超出任一有效谱线 Nyquist 范围的样点留空。"
            ),
        }
        if huygens:
            lines = list(range(len(lens.wavelengths))) if spec.huygens_all else [spec.line]
            result.update(
                sweep="field_deg" if by_field else "dz_mm", rings=spec.rings,
                sampled_extrema=_sampled_extrema(samples, frequency, by_field),
                pupil_grid=spec.huygens_pupil, image_grid=spec.huygens_image,
                requested_pitch_um=spec.huygens_pitch_um, polarization=lens.polarization,
                wavelengths_nm=[lens.wavelengths[i] for i in lines],
                wavelength_weights=[lens.wavelength_weights[i] if lens.wavelength_weights else 1.0 for i in lines],
                note="Optiland 惠更斯直接积分。各色 PSF 在有限像面窗口内归一，保留主光线像移，"
                     "按谱线权重与透过通量叠加复 OTF 后取模。超过共同奈奎斯特频率的点留空。",
            )
            return result
    return dict(
        result,
        rings=spec.rings,
        grid=spec.grid,
        field_deg=spec.field_deg,
        wavelengths_nm=lens.wavelengths,
        wavelength_weights=lens.wavelength_weights or [1.0] * len(lens.wavelengths),
    )
