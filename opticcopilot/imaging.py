"""用 Optiland 追迹同一镜头数据的每条谱线，保留原始方向、频率轴和通光比例。"""

import numpy as np

from .model import Lens, first_order


def coating_for(lens, line, i):
    from optiland.coatings import ThinFilmCoating
    from optiland.materials import IdealMaterial

    surface = lens.surfaces[i]
    before = lens.surfaces[i-1].index(line) if i else 1
    return ThinFilmCoating(
        IdealMaterial(before), IdealMaterial(surface.index(line)),
        [(IdealMaterial(*layer.index(lens.wavelengths[line])), layer.thickness_nm, None) for layer in surface.layers],
    )


def _set_aperture(o, lens):
    kind, value = lens.aperture_type, lens.aperture_value
    if kind == "EPD":
        value = lens.epd
    elif kind == "float_by_stop_size":
        value = 2 * next(s.clear for s in lens.surfaces if s.stop)
    elif kind == "objectCone":
        kind, value = "objectNA", float(np.sin(np.radians(value)))
    elif kind == "workingFNO":
        # 近轴边缘光线的像方斜率与入瞳直径成正比，像方折射率为 1。
        o.set_aperture("EPD", 1.0)
        slope = abs(float(np.asarray(o.paraxial.marginal_ray()[1][-1]).item()))
        if not np.isfinite(slope) or slope <= 1e-14:
            raise ValueError("近轴像方边缘光线无有效斜率，无法指定工作 F/#。")
        kind, value = "EPD", 1 / (2 * value * slope)
    o.set_aperture(kind, value)
    epd = float(np.asarray(o.paraxial.EPD()).item())
    if not np.isfinite(epd) or epd <= 0:
        raise ValueError("当前孔径定义无法得到有限正入瞳直径。")


def shared_aperture(lens: Lens):
    """Freeze the working F/# pupil after solves, before tracing different colors."""
    if lens.aperture_type != "workingFNO" or len(lens.wavelengths) == 1:
        return lens
    reference = optic(lens, lens.working_fno_line)
    diameter = float(np.asarray(reference.paraxial.EPD()).item())
    return lens.model_copy(update={"aperture_type": "EPD", "epd": diameter, "aperture_value": None, "working_fno_line": 0})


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


def optic(lens: Lens, line: int, *, scatter=None, all_wavelengths=False):
    from optiland.materials.ideal import IdealMaterial
    from optiland.optic import Optic
    from optiland.physical_apertures.radial import RadialAperture

    # 单色工具也按镜头定义的工作 F/# 入瞳发射。参考谱线本身直接求解。
    if lens.aperture_type == "workingFNO" and line != lens.working_fno_line:
        lens = shared_aperture(lens)
    o = Optic()
    o.surfaces.add(index=0, thickness=lens.object_distance_mm or np.inf)
    before = IdealMaterial(1)
    for i, s in enumerate(lens.surfaces, 1):
        def extinction_at(j, s=s):
            if lens.agf_absorption and isinstance(s.n, str) and s.n.startswith("agf:"):
                from .catalogs import extinction
                return extinction(s.n, lens.wavelengths[j])
            return 0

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
        o.surfaces.add(
            index=i,
            **s.geometry(),
            bsdf=scatter[1] if scatter and i == scatter[0] else None,
            coating=coating,
            radius=s.radius or np.inf,
            thickness=s.gap,
            conic=s.conic,
            material=material,
            is_stop=s.stop,
            aperture=RadialAperture(s.clear),
        )
        before = material
    o.surfaces.add(index=len(lens.surfaces) + 1)
    distance = lens.object_distance_mm
    o.fields.set_type("angle" if distance is None else "object_height")
    for field in lens.fields:
        # 有限物距按首面顶点定义角度，避免各色入瞳位置变化导致物点漂移。
        height = distance * np.tan(np.radians(field)) if distance else field
        o.fields.add(y=float(height))
    weights = lens.wavelength_weights or [1.0] * len(lens.wavelengths)
    for j in range(len(lens.wavelengths)) if all_wavelengths else [line]:
        o.wavelengths.add(value=lens.wavelengths[j] / 1000, is_primary=j == line, weight=weights[j] if all_wavelengths else 1.0)
    _set_aperture(o, lens)
    if lens.polarization != "ignore":
        from optiland.rays.polarization_state import create_polarization

        o.updater.set_polarization(create_polarization(lens.polarization))
    o.ray_tracer.set_aiming(lens.aiming)
    return o


def normalized_field(system, angle):
    maximum = system.fields.max_field or 1.0
    if system.object_surface.is_infinite:
        return angle / maximum
    return -float(np.asarray(system.object_surface.geometry.cs.z).item()) * np.tan(np.radians(angle)) / maximum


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


def chief_ray(system, angle):
    hy = normalized_field(system, angle)
    ray = system.trace_generic(0.0, hy, 0.0, 0.0, system.primary_wavelength)
    if ray.i[0] <= 0 or not np.isfinite([ray.i[0], ray.y[0], ray.M[0], ray.N[0]]).all():
        return None
    return {"height_mm": float(ray.y[0]), "angle_deg": float(np.degrees(np.arctan2(ray.M[0], ray.N[0])))}


def fft_axes(system, field, grid):
    """Optiland MTF 按像面 Y、X 方向依次返回频率轴和调制度。"""
    from optiland.mtf import FFTMTF

    m = FFTMTF(system, fields=[field], num_rays=grid)
    if not np.isfinite(m.psf[0]).all() or np.max(m.psf[0]) <= 0:
        raise ValueError("瞳面没有有效的衍射能量。")
    return [(np.asarray(axis[0]), np.asarray(m.mtf[0][j]))
            for j, axis in enumerate((m.freq_tang, m.freq_sag))]


def trace(
    lens: Lens,
    rings=8,
    *,
    frequency=None,
    grid=128,
    detail=False,
    with_distortion=False,
    extra_frequencies=(),
    with_chief=False,
    include_mtf_curves=False,
):
    lens = shared_aperture(lens)
    result = []
    for line, wave in enumerate(lens.wavelengths):
        o = optic(lens, line)
        epd = float(np.asarray(o.paraxial.EPD()).item())
        fields = []
        profiles = []
        if detail:
            # 截面与三维线框共用镜头数据面型，所有长度保持 mm。
            vertex = 0.0
            for surface in lens.surfaces:
                profiles.append([
                    [float(vertex + surface.sag(h)), float(h)]
                    for h in np.linspace(-surface.clear, surface.clear, 81)
                ])
                vertex += surface.gap
        for angle in lens.fields:
            o.trace(
                0.0, normalized_field(o, angle), wave / 1000, rings, "hexapolar"
            )
            group = o.surfaces
            x, y = np.asarray(group.x[-1]), np.asarray(group.y[-1])
            ok = (group.intensity[-1] > 0) & np.isfinite(x) & np.isfinite(y)
            if not ok.any():
                raise ValueError(f"{angle}°、{wave} nm 没有光线到达像面。")
            dx, dy = x[ok] - x[ok].mean(), y[ok] - y[ok].mean()
            row = {
                "field_deg": angle,
                "rms_um": float(np.sqrt(np.mean(dx**2 + dy**2)) * 1000),
                "image_height_mm": float(y[ok].mean()),
                "arrived": int(ok.sum()),
                "launched": len(x),
            }
            if detail or with_chief:
                # 只统计抵达像面的光线，按光线剩余强度计算几何包围能量。
                radii = np.hypot(dx, dy) * 1000
                order = radii.argsort()
                cumulative = np.cumsum(np.asarray(group.intensity[-1])[ok][order])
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
                z_clip = -max(epd, sum(s.gap for s in lens.surfaces) * 0.12)
                start, hit = xyz[0], xyz[1]
                if not np.isfinite(xyz[:, indices]).all():
                    raise ValueError(f"{angle:g}°、{wave:g} nm 光路中存在无效坐标。")
                clip = (start[:, 2] < z_clip) & (hit[:, 2] > z_clip)
                ratio = (z_clip - start[clip, 2]) / (hit[clip, 2] - start[clip, 2])
                start[clip] += ratio[:, None] * (hit[clip] - start[clip])
                row["rays_xyz_mm"] = xyz[:, indices].transpose(1, 0, 2).tolist()
                near_axis = np.flatnonzero(ok & (np.abs(group.x[1]) < 1e-7))
                chosen = near_axis[:: max(1, len(near_axis) // 7)]
                row["paths"] = [
                    xyz[:, i, :][:, [2, 1]].tolist()
                    for i in chosen
                ]
            row["mean_intensity"] = float(np.sum(group.intensity[-1][ok]) / len(x))
            fields.append(row)
        if detail or with_chief or frequency is not None:
            for field in fields:
                field["chief"] = chief_ray(o, field["field_deg"])
        if with_distortion:
            fields[0]["distortion_pct"] = None
            for field, sample in zip(
                fields[1:], distortion(o, lens.fields[1:]), strict=True
            ):
                field["distortion_pct"] = sample["percent"]
        if frequency is not None:
            for row in fields:
                if row["chief"] is None:
                    row["mtf"] = {
                        axis: {"at_lp_mm": frequency, "value": None, "range_lp_mm": None,
                               "frequency": [], "modulation": [], "samples": []}
                        for axis in ("T", "S")
                    }
                    continue
                hy = normalized_field(o, row["field_deg"])
                try:
                    axes = fft_axes(o, (0.0, hy), grid)
                except ValueError as exc:
                    raise ValueError(f"{row['field_deg']}°、{wave} nm，{exc}") from exc
                row["mtf"] = {}
                for label, (x, y) in zip(("T", "S"), axes, strict=True):
                    item = {
                        "at_lp_mm": frequency,
                        "value": sample_curve(x, y, frequency),
                        "range_lp_mm": [float(x[0]), float(x[-1])],
                    }
                    if extra_frequencies:
                        item["samples"] = [
                            {"frequency": freq, "value": sample_curve(x, y, freq)}
                            for freq in extra_frequencies
                        ]
                    if detail or include_mtf_curves:
                        item.update(frequency=x.tolist(), modulation=y.tolist())
                    row["mtf"][label] = item
        output = dict(wavelength_nm=wave, epd_mm=epd, **first_order(lens, line), fields=fields)
        if detail:
            output["profiles_mm"] = profiles
            output["indices"] = [s.index(line) for s in lens.surfaces]
        result.append(output)
    return result


def polychromatic(lens, field_deg, frequencies, rings=12, grid=128):
    """按共同像面坐标对各色 PSF 的复 OTF 作非相干叠加。"""
    from .aberrations import Diffraction, diffraction
    from .jobs import progress

    lens = shared_aperture(lens)
    f = np.asarray(frequencies, dtype=float)
    otf = np.zeros((2, len(f)), dtype=complex)
    valid = np.ones(otf.shape, dtype=bool)
    total = 0.0
    sources = []
    reference = None
    for i, wave in enumerate(lens.wavelengths):
        progress(f"多色 OTF · {field_deg:g}°", i, len(lens.wavelengths))
        o = optic(lens, i)
        chief = chief_ray(o, field_deg)
        if chief is None:
            raise ValueError(f"{wave:g} nm 主光线未通过，不能对齐单色 PSF。")
        if reference is None:
            reference = chief["height_mm"]
        offset = chief["height_mm"] - reference
        o.trace(0, normalized_field(o, field_deg), wave/1000, rings, "hexapolar")
        flux = float(np.mean(o.surfaces.intensity[-1]))
        weight = flux * (lens.wavelength_weights[i] if lens.wavelength_weights else 1)
        if not np.isfinite(weight) or weight <= 0:
            raise ValueError(f"{wave:g} nm 透过通量无效。")
        report = diffraction(lens, Diffraction(line=i, field_deg=field_deg, grid=grid), True)
        image = np.asarray(report["intensity"])
        for axis, pitch in enumerate(report["pixel_um"]):
            lsf = image.sum(axis=axis)
            dx = pitch/1000
            positions = (np.arange(len(lsf)) - len(lsf)//2)*dx
            if axis == 1:
                positions += offset
            valid[axis] &= f <= 0.5/dx
            otf[axis] += weight*(np.exp(-2j*np.pi*np.outer(f, positions)) @ (lsf/lsf.sum()))
        total += weight
        sources.append({"wavelength_nm": wave, "dy_um": offset*1000,
                        "epd_mm": float(np.asarray(o.paraxial.EPD()).item()),
                        "weight": weight, "flux": flux})
    curves = {}
    for i, key in enumerate(("S", "T")):
        curves[key] = [float(abs(v)/total) if ok else None
                       for v, ok in zip(otf[i], valid[i], strict=True)]
    return {"sources": sources, "mtf": curves}
