"""用 Optiland 追迹同一处方的每条谱线，保留原始方向、频率轴和通光比例。"""

import numpy as np

from .model import Lens, first_order


def optic(lens: Lens, line: int):
    from optiland.materials.ideal import IdealMaterial
    from optiland.optic import Optic
    from optiland.physical_apertures.radial import RadialAperture

    o = Optic()
    o.surfaces.add(index=0, thickness=np.inf)
    for i, s in enumerate(lens.surfaces, 1):
        o.surfaces.add(
            index=i,
            radius=s.radius or np.inf,
            thickness=s.gap,
            conic=s.conic,
            material=IdealMaterial(s.index(line)),
            is_stop=s.stop,
            aperture=RadialAperture(s.clear),
        )
    o.surfaces.add(index=len(lens.surfaces) + 1)
    o.set_aperture("EPD", lens.epd)
    o.fields.set_type("angle")
    for field in lens.fields:
        o.fields.add(y=field)
    o.wavelengths.add(value=lens.wavelengths[line] / 1000, is_primary=True)
    return o


def distortion(system, angles, projection="f-tan"):
    from optiland.analysis.distortion_strategies import RotationalDistortionModel

    # 轴上理想像高为零，百分比没有定义。
    field = np.asarray(angles, dtype=float)
    if not field.size:
        return []
    model = RotationalDistortionModel(distortion_type=projection)
    result = model.compute(
        system,
        np.zeros_like(field),
        field / system.fields.max_field,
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


def trace(
    lens: Lens,
    rings=8,
    *,
    frequency=None,
    grid=128,
    detail=False,
    with_distortion=False,
):
    result = []
    for line, wave in enumerate(lens.wavelengths):
        o = optic(lens, line)
        fields = []
        profiles = []
        if detail:
            # 截面与三维线框共用处方面型，所有长度保持 mm。
            vertex = 0.0
            for surface in lens.surfaces:
                profiles.append([
                    [float(vertex + surface.sag(h)), float(h)]
                    for h in np.linspace(-surface.clear, surface.clear, 81)
                ])
                vertex += surface.gap
        for angle in lens.fields:
            o.trace(
                0.0, angle / (lens.fields[-1] or 1.0), wave / 1000, rings, "hexapolar"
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
            if detail:
                # 只统计抵达像面的光线，按光线剩余强度计算几何包围能量。
                radii = np.hypot(dx, dy) * 1000
                order = radii.argsort()
                cumulative = np.cumsum(np.asarray(group.intensity[-1])[ok][order])
                row["ee80_um"] = float(
                    radii[order[np.searchsorted(cumulative, 0.8 * cumulative[-1])]]
                )
                row["spots_um"] = (np.column_stack((dx, dy)) * 1000).tolist()
                # 按瞳面采样顺序均匀抽取，逐面保留真实三维交点。
                valid = np.flatnonzero(ok)
                indices = valid[np.linspace(0, len(valid) - 1, min(31, len(valid)), dtype=int)]
                row["rays_xyz_mm"] = np.stack(
                    [axis[1:, indices].T for axis in (group.x, group.y, group.z)], axis=-1
                ).tolist()
                near_axis = np.flatnonzero(ok & (np.abs(group.x[1]) < 1e-7))
                chosen = near_axis[:: max(1, len(near_axis) // 7)]
                row["paths"] = [
                    np.column_stack((group.z[1:, i], group.y[1:, i])).tolist()
                    for i in chosen
                ]
            fields.append(row)
        if with_distortion:
            fields[0]["distortion_pct"] = None
            for field, sample in zip(
                fields[1:], distortion(o, lens.fields[1:]), strict=True
            ):
                field["distortion_pct"] = sample["percent"]
        if frequency is not None:
            from optiland.mtf import FFTMTF

            m = FFTMTF(o, num_rays=grid)
            for i, row in enumerate(fields):
                if not np.isfinite(m.psf[i]).all() or np.max(m.psf[i]) <= 0:
                    raise ValueError(
                        f"{row['field_deg']}°、{wave} nm 瞳面没有有效的衍射能量。"
                    )
                row["mtf"] = {}
                for j, (label, axis) in enumerate(
                    [("T", m.freq_tang), ("S", m.freq_sag)]
                ):
                    x, y = np.asarray(axis[i]), np.asarray(m.mtf[i][j])
                    item = {
                        "at_lp_mm": frequency,
                        "value": sample_curve(x, y, frequency),
                        "range_lp_mm": [float(x[0]), float(x[-1])],
                    }
                    if detail:
                        item.update(frequency=x.tolist(), modulation=y.tolist())
                    row["mtf"][label] = item
        output = dict(wavelength_nm=wave, **first_order(lens, line), fields=fields)
        if detail:
            output["profiles_mm"] = profiles
        result.append(output)
    return result
