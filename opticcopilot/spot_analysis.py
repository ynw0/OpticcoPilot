"""Standard spot diagrams from Optiland and independent OS Optics pupil probes."""

from typing import Literal

import numpy as np
from pydantic import Field

from .cone import cone_bundle
from .engines import os_project
from .imaging import chief_intercept, normalized_field_xy, optic, shared_aperture
from .jobs import progress
from .model import Lens, Model, require_coaxial


class StandardSpot(Model):
    line: int | None = Field(default=None, ge=0, description="null 表示全部波长")
    reference_line: int = Field(default=0, ge=0, description="多波长主光线参考谱线")
    pupil_reference: Literal["per_wavelength", "common"] = Field(
        default="per_wavelength", description="逐色瞄准，与点列矩阵相同。common 用参考谱线共用入瞳，复现 Optiland 原生多色点列。"
    )
    field_number: int | None = Field(default=None, ge=1, description="系统场号，从 1 开始。优先于 field_deg，两者留空表示全场")
    field_deg: float | None = Field(default=None, description="旧接口，仅用于能唯一定位场点的 Y 值")
    reference: Literal["chief_ray", "centroid"] = "chief_ray"
    distribution: Literal["hexapolar", "uniform", "random"] = "hexapolar"
    sampling: int = Field(
        default=12, ge=2, le=64, description="六角环数、方格每轴点数，或随机等效环数"
    )
    color_by: Literal["wavelength", "field"] = "wavelength"
    symbols: bool = True
    plot_scale_um: float = Field(default=0, ge=0, description="图格总宽度 μm，0 自动")
    airy_disk: bool = False
    compare_os: bool = False
    include_points: bool = False

    def field_indices(self, lens: Lens) -> list[int]:
        if self.field_number is None and self.field_deg is None:
            return list(range(len(lens.fields)))
        return [lens.field_index(self.field_deg, self.field_number)]


def _sample_count(spec):
    # Random density uses the equivalent hexapolar count, not jittered ray positions.
    return (
        1 + 3 * spec.sampling * (spec.sampling + 1)
        if spec.distribution == "random"
        else spec.sampling
    )


def _coordinates(spec):
    from optiland.distribution import create_distribution

    if spec.distribution == "uniform" and spec.sampling < 3:
        raise ValueError("方格每轴至少 3 点。")
    distribution = create_distribution(spec.distribution)
    distribution.generate_points(_sample_count(spec))
    return np.column_stack((distribution.x, distribution.y))


def _radii(points, center):
    if center is None or not len(points):
        return None, None
    r = np.linalg.norm(points - center, axis=1) * 1000
    return float(np.sqrt(np.mean(r**2))), float(r.max())


def _sensor_hit(ray):
    """Only the direct transmitted path (not reflected ghosts); coincident polarizations agree."""
    roots = {p["path_id"] for p in ray["paths"] if p["parent_path_id"] is None}
    hits = [
        [o["u_mm"], o["v_mm"]]
        for o in ray["observations"]
        if o["observation_id"] == "sensor"
        and o["counted"]
        and o["direction_n"] > 0
        and o["path_id"] in roots
    ]
    if not hits:
        return None
    if not np.allclose(hits, hits[0], atol=1e-10, rtol=0):
        raise ValueError("OS Optics 同一光线的直达分量并不重合，无法唯一比较。")
    return hits[0]


def _os_comparison(lens, spec, system, coordinates, detail, indices):
    """Reuse OS Optics' declared-pupil trace, with exactly the same launch conditions."""
    import math
    from importlib.metadata import version

    from os_optics.local import trace_system_pupil

    if lens.aiming != "paraxial":
        raise ValueError("OS Optics 对照目前限定近轴瞄准，不能用默认另一种瞄准代替。")
    project = os_project(
        lens, spec.line
    )  # rejects unsupported prescription conversions
    wave = lens.wavelengths[spec.line]
    diameter = float(np.asarray(system.paraxial.EPD()).item())
    pupil_z = float(np.asarray(system.paraxial.entrance_pupil_axial_position()).item())
    project["system_aperture"] = {
        "kind": "ENTRANCE_PUPIL_DIAMETER",
        "value": diameter,
        "object_conjugate": "INFINITE",
        "entrance_pupil_z_mm": pupil_z,
        "primary_wavelength_nm": wave,
    }
    project["observations"] = [
        {
            "observation_id": "sensor",
            "absorbing": True,
            "medium": "air",
            "pose": {
                "position_mm": [0, 0, sum(s.gap for s in lens.surfaces)],
                "quaternion_wxyz": [1, 0, 0, 0],
            },
        }
    ]
    result = []
    for number, index in enumerate(indices):
        angle = lens.fields[index]
        progress("OS Optics 同瞳逐光线对照", number, len(indices))
        system.trace(
            *normalized_field_xy(system, index),
            wave / 1000,
            spec.sampling,
            spec.distribution,
        )
        g = system.surfaces
        origins = np.column_stack((g.x[0], g.y[0], g.z[0]))
        directions = np.column_stack((g.L[0], g.M[0], g.N[0]))
        if not np.allclose(directions, directions[0], rtol=0, atol=1e-10):
            raise ValueError("入射光线不平行，当前 OS Optics 对照只支持无穷远。")
        pupil = (
            origins
            + directions * ((pupil_z - origins[:, 2]) / directions[:, 2])[:, None]
        )
        if not np.allclose(
            pupil[:, :2] / (diameter / 2), coordinates, atol=1e-9, rtol=0
        ):
            raise ValueError(
                f"{angle:g}° 的实际入瞳坐标与归一化采样不一致，拒绝错误对照。"
            )
        d = directions[0]
        rot = math.atan2(-d[1], d[2])
        source_z = -max(100.0, 2 * abs(pupil_z) + 10)
        source_y = (source_z - pupil_z) * d[1] / d[2]
        source = {
            "custom_part": {"custom_part_key": "field", "description": "Field source"},
            "instance_id": "field",
            "nominal_pose": {
                "position_mm": [0, source_y, source_z],
                "quaternion_wxyz": [math.cos(rot / 2), math.sin(rot / 2), 0, 0],
            },
            "optical_role": "source",
            "retained_dofs": [],
            "selected_parameters": [],
            "source_model": {
                "model_kind": "GAUSSIAN_BEAM",
                "m2": 1,
                "polarization": {"kind": "UNPOLARIZED"},
                "power_w": 1,
                "waist_position_mm": 0,
                "waist_radius_mm": 1,
                "wavelength_nm": wave,
            },
        }
        native = trace_system_pupil(
            {**project, "components": [*project["components"], source]},
            source_id="field",
            pupil_coordinates=coordinates.tolist(),
            wavelength_nm=wave,
        )
        own = np.column_stack((g.x[-1], g.y[-1]))
        own_ok = (g.intensity[-1] > 0) & np.isfinite(own).all(axis=1)
        os_hits = [_sensor_hit(r) for r in native["rays"]]
        if len(os_hits) != len(coordinates) or not np.allclose(
            [r["pupil_coordinate"] for r in native["rays"]],
            coordinates,
            atol=1e-10,
            rtol=0,
        ):
            raise ValueError("OS Optics 返回的光瞳样点与输入不一致。")
        other = np.asarray([p if p is not None else [np.nan, np.nan] for p in os_hits])
        other_ok = np.isfinite(other).all(axis=1)
        both = own_ok & other_ok
        center_index = int(np.argmin(np.linalg.norm(coordinates, axis=1)))

        def center(points, ok, center_index=center_index):
            if not ok.any():
                return None
            if spec.reference == "centroid":
                return points[ok].mean(axis=0)
            return points[center_index] if ok[center_index] else None

        own_rms, own_geo = _radii(own[own_ok], center(own, own_ok))
        os_rms, os_geo = _radii(other[other_ok], center(other, other_ok))
        differences = np.linalg.norm(own[both] - other[both], axis=1) * 1000
        row = {
            **lens.field_info(index),
            "launched": len(coordinates),
            "optiland_arrived": int(own_ok.sum()),
            "os_arrived": int(other_ok.sum()),
            "paired": int(both.sum()),
            "clipping_mismatches": int((own_ok != other_ok).sum()),
            "optiland_rms_um": own_rms,
            "os_rms_um": os_rms,
            "optiland_geo_um": own_geo,
            "os_geo_um": os_geo,
            "max_intersection_difference_um": float(differences.max())
            if len(differences)
            else None,
            "os_issues": native["issues"],
        }
        if detail:
            row["paired_points_mm"] = [
                {
                    "pupil": xy.tolist(),
                    "optiland_xy": a.tolist() if ao else None,
                    "os_xy": b.tolist() if bo else None,
                }
                for xy, a, b, ao, bo in zip(
                    coordinates, own, other, own_ok, other_ok, strict=True
                )
            ]
        result.append(row)
    return {
        "engine": "OS Optics " + version("os-optics"),
        "wavelength_nm": wave,
        "pupil_z_mm": pupil_z,
        "epd_mm": diameter,
        "rows": result,
        "note": "同一无穷远处方、波长、实际入瞳、相同归一化光瞳及像面坐标；只比较直达几何光线，不比较能量或鬼像。",
    }


def _plot_spots(result, spec):
    """Matplotlib presentation of native polychromatic SpotDiagram data per field."""
    from base64 import b64encode
    from io import BytesIO

    from matplotlib import colormaps
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.lines import Line2D
    from matplotlib.patches import Ellipse

    rows = result["fields"]
    cols = min(3, len(rows))
    fig = Figure(
        figsize=(3.6 * cols, 3.6 * ((len(rows) + cols - 1) // cols) + 0.8),
        dpi=150,
        layout="constrained",
    )
    FigureCanvasAgg(fig)
    axes = fig.subplots(
        (len(rows) + cols - 1) // cols, cols, squeeze=False, sharex=True, sharey=True
    ).ravel()
    scale = result["plot_scale_um"] / 2
    markers = ("+", "s", "^", "o", "x", "D", "v", "P", "<", ">", "*", "h")
    colors = (
        "#1854db",
        "#129437",
        "#e02929",
        "#8340b0",
        "#d87b00",
        "#008b9d",
        "#ba397d",
        "#67732b",
        "#636363",
        "#85282d",
        "#0d7771",
        "#7960aa",
    )
    handles = {}
    for ax, row in zip(axes, rows):
        field_label = f"F{row['field_number']} ({row['field_x']:g}, {row['field_deg']:g}){row['field_unit']}"
        for series in row["wavelengths"]:
            points = np.asarray(series["spots_mm"]).reshape(-1, 2)
            if row["center_mm"] is not None:
                centered = (points - row["center_mm"]) * 1000
            else:
                centered = points[:0]
            idx = (
                series["line"] if spec.color_by == "wavelength" else row["field_index"]
            )
            color = (
                colors[idx]
                if spec.color_by == "wavelength"
                else colormaps["tab20"](idx)
            )
            marker = markers[series["line"] % len(markers)] if spec.symbols else "."
            label = (
                f"{series['wavelength_nm']:g} nm"
                if spec.color_by == "wavelength"
                else field_label
            )
            ax.scatter(
                centered[:, 0],
                centered[:, 1],
                s=8 if spec.symbols else 5,
                color=color,
                marker=marker,
                linewidths=0.65,
                alpha=0.85,
                zorder=3,
            )
            handles.setdefault(
                label,
                Line2D(
                    [],
                    [],
                    color=color,
                    marker=marker if spec.color_by == "wavelength" else "o",
                    linestyle="None",
                    markersize=5,
                    label=label,
                ),
            )
        if row.get("airy_ellipse_um") is not None:
            ellipse = row["airy_ellipse_um"]
            ax.add_patch(
                Ellipse(
                    ellipse["center_um"],
                    2 * ellipse["radii_um"][0],
                    2 * ellipse["radii_um"][1],
                    edgecolor="#333333",
                    facecolor="none",
                    linestyle="--",
                    linewidth=0.8,
                )
            )
        ax.set(
            xlim=(-scale, scale),
            ylim=(-scale, scale),
            aspect="equal",
            xlabel="X (µm)",
            ylabel="Y (µm)",
        )
        ax.tick_params(labelleft=True, labelbottom=True, labelsize=8)
        ax.grid(True, color="#d9dee5", linewidth=0.6)
        ax.set_axisbelow(True)
        metrics = (
            f"RMS {row['rms_um']:.3f} µm  |  GEO {row['geo_um']:.3f} µm"
            if row["rms_um"] is not None
            else "No valid reference / rays"
        )
        height = (
            f"Image ({row['center_mm'][0]:.5f}, {row['center_mm'][1]:.5f}) mm"
            if row["center_mm"] is not None
            else "Image —"
        )
        ax.set_title(f"{field_label}\n{metrics}\n{height}", fontsize=9)
    for ax in axes[len(rows) :]:
        fig.delaxes(ax)
    reference = (
        f"{result['reference_nm']:g} nm chief ray"
        if spec.reference == "chief_ray"
        else "weighted centroid"
    )
    fig.suptitle(
        f"Standard spot diagram · {reference} · scale {result['plot_scale_um']:.3g} µm"
    )
    if spec.color_by == "field" and spec.symbols:
        for series in rows[0]["wavelengths"]:
            label = f"{series['wavelength_nm']:g} nm"
            handles[label] = Line2D(
                [],
                [],
                color="#333333",
                marker=markers[series["line"]],
                linestyle="None",
                markersize=5,
                label=label,
            )
    if handles:
        fig.legend(
            handles=list(handles.values()),
            loc="outside lower center",
            ncols=min(len(handles), 6),
            fontsize=9,
        )
    stream = BytesIO()
    fig.savefig(stream, format="png")
    fig.clear()
    return b64encode(stream.getvalue()).decode("ascii")


def standard_spot(lens: Lens, spec: StandardSpot, detail: bool):
    from importlib.metadata import version

    from optiland.analysis.spot_diagram import SpotData, SpotDiagram

    require_coaxial(lens, "同轴标准点列图", allow_toroidal=True, allow_freeform=True)
    lines = list(range(len(lens.wavelengths))) if spec.line is None else [spec.line]
    reference_line = spec.reference_line if spec.line is None else spec.line
    if max(*lines, reference_line) >= len(lens.wavelengths):
        raise ValueError("谱线编号超出当前设计。")
    indices = spec.field_indices(lens)
    count = len(_coordinates(spec))
    if count * len(lines) * len(indices) > 2_000_000:
        raise ValueError("点列图超过 200 万条采样光线，请降低密度或选择单波长/视场。")

    cone = lens.aperture_type == "objectCone"
    diagram = SpotDiagram
    if cone:
        # Optiland 0.7 的 SpotDiagram 在此逐场逐色生成 SpotData。保留其多色参考和艾里斑算法。
        class ConeDiagram(SpotDiagram):
            def _generate_field_data(self, field, wavelength, num_rays, distribution, coordinates):
                bundle = cone_bundle(self.optic, lens, field, wavelength, num_rays, distribution)
                g = self.optic.surfaces
                return SpotData(g.x[-1], g.y[-1], bundle.intensity, bundle.weight)

            def generate_marginal_rays_cosines(self, H_x, H_y, wavelength):
                rays = self.optic.trace_generic(H_x, H_y, np.array([0., 0., 1., -1.]),
                                                np.array([1., -1., 0., 0.]), wavelength)
                directions = np.column_stack((rays.L, rays.M, rays.N))
                directions[~(rays.i > 0)] = np.nan
                return tuple(directions)

        diagram = ConeDiagram

    progress("Optiland 多波长点列图", 0, 1)
    lens = shared_aperture(lens)
    common = len(lines) > 1 and spec.pupil_reference == "common"

    def build(line):
        return diagram(
            optic(lens, line, all_wavelengths=common),
            fields=indices[0] if len(indices) == 1 else "all",
            num_rings=_sample_count(spec),
            distribution=spec.distribution,
            reference="chief_ray",
        )

    # 先追迹绝对像面坐标，再统一参考中心。各色单独平移会消掉倍率色差。
    spot = build(reference_line)
    system = spot.optic
    if common:
        native = spot.data
    else:
        native = [[] for _ in indices]
        for line in lines:
            data = spot.data if line == reference_line else build(line).data
            for group, (sample,) in zip(native, data, strict=True):
                group.append(sample)
    airs = []
    if spec.airy_disk:
        rx, ry = spot.airy_disc_x_y(system.primary_wavelength)
        airs = [(float(y) * 1000, float(x) * 1000) for x, y in zip(rx, ry, strict=True)]

    weights = lens.wavelength_weights or [1.0] * len(lens.wavelengths)
    rows = []
    extent = 0.0
    for i, index in enumerate(indices):
        samples = []
        for j, line in enumerate(lines):
            data = native[i][j]
            points = np.column_stack((data.x, data.y))
            intensity = np.asarray(data.intensity)
            valid = (
                np.isfinite(points).all(axis=1)
                & np.isfinite(intensity)
                & (intensity > 0)
            )
            points, intensity = points[valid], intensity[valid]
            # Normalize total launch weights per wavelength; blocked rays are
            # excluded from both geometric RMS and centroid, not synthesized.
            if cone:
                ray_weights = weights[line] * data.weight[valid]
            else:
                ray_weights = np.full(len(points), weights[line] / count)
                if data.weight is not None:
                    ray_weights *= np.asarray(data.weight)[valid]
            samples.append((line, points, intensity, ray_weights))
        all_points = np.concatenate([p for _, p, _, _ in samples])
        all_weights = np.concatenate([w for _, _, _, w in samples])
        chief = None
        if spec.reference == "chief_ray" or spec.airy_disk:
            chief = chief_intercept(system, spot.fields[i].coord)
        center = (
            chief
            if spec.reference == "chief_ray"
            else (
                np.average(all_points, axis=0, weights=all_weights)
                if len(all_points)
                else None
            )
        )
        row = {
            **lens.field_info(index),
            "field_index": index,
            "center_mm": center.tolist() if center is not None else None,
            "launched": count * len(lines),
            "arrived": len(all_points),
            "wavelengths": [],
        }
        if center is not None and len(all_points):
            radii = np.linalg.norm(all_points - center, axis=1) * 1000
            row.update(
                rms_um=float(np.sqrt(np.average(radii**2, weights=all_weights))),
                geo_um=float(radii.max()),
            )
            # The plot is square. A corner point can be outside the inscribed
            # circle and still be fully visible. Count only transmitted points.
            half_widths = np.max(np.abs(all_points - center), axis=1) * 1000
            row["outside_plot"] = (
                int(np.count_nonzero(half_widths > spec.plot_scale_um / 2))
                if spec.plot_scale_um
                else 0
            )
            extent = max(extent, float(half_widths.max()))
        else:
            row.update(
                rms_um=None,
                geo_um=None,
                error="主光线被截光，请改用质心参考。"
                if center is None and len(all_points)
                else "无有效像面落点",
            )
        for line, points, intensity, ray_weights in samples:
            rms, geo = _radii(points, center)
            if rms is not None and len(ray_weights):
                rms = float(
                    np.sqrt(
                        np.average(
                            np.sum(((points - center) * 1000) ** 2, axis=1),
                            weights=ray_weights,
                        )
                    )
                )
            series = {
                "line": line,
                "wavelength_nm": lens.wavelengths[line],
                "pupil_reference_nm": lens.wavelengths[reference_line if common else line],
                "weight": weights[line],
                "arrived": len(points),
                "launched": count,
                "rms_um": rms,
                "geo_um": geo,
                "centroid_rms_um": None,
            }
            if len(points):
                centroid = np.average(points, axis=0, weights=ray_weights)
                series["centroid_mm"] = centroid.tolist()
                series["centroid_rms_um"] = float(1000 * np.sqrt(np.average(
                    np.sum((points-centroid)**2, axis=1), weights=ray_weights)))
            if detail or spec.include_points:
                series.update(spots_mm=points.tolist(), intensity=intensity.tolist())
                if cone:
                    series["launch_weights"] = (ray_weights / weights[line]).tolist()
            row["wavelengths"].append(series)
        # Preserve single-wavelength absolute point fields for existing clients.
        if len(lines) == 1 and (detail or spec.include_points):
            row.update(
                spots_mm=row["wavelengths"][0]["spots_mm"],
                intensity=row["wavelengths"][0]["intensity"],
            )
        if spec.airy_disk and chief is not None and center is not None:
            radii = np.asarray(airs[i])
            offset = (chief - center) * 1000
            if np.isfinite(radii).all() and (radii > 0).all():
                row["airy_ellipse_um"] = {
                    "center_um": offset.tolist(),
                    "radii_um": radii.tolist(),
                }
                extent = max(extent, float((np.abs(offset) + radii).max()))
        rows.append(row)

    auto_scale = max(2.1 * extent, 1e-6)
    result = {
        "kind": "standard_spot",
        "engine": "Optiland " + version("optiland") + " SpotDiagram",
        "wavelength_nm": lens.wavelengths[lines[0]] if len(lines) == 1 else None,
        "wavelengths_nm": [lens.wavelengths[i] for i in lines],
        "reference_nm": lens.wavelengths[reference_line],
        "pupil_reference": "common" if common else "per_wavelength",
        "aiming": lens.aiming,
        "epd_mm": float(np.asarray(system.paraxial.EPD()).item()),
        "reference": spec.reference,
        "distribution": spec.distribution,
        "sampling": spec.sampling,
        "color_by": spec.color_by,
        "symbols": spec.symbols,
        "plot_scale_um": spec.plot_scale_um or auto_scale,
        "auto_plot_scale_um": auto_scale,
        "launched_per_field": count * len(lines),
        "launched_per_field_per_wavelength": count,
        "fields": rows,
        "note": "Optiland 原生像面落点。每个视场共用主光线或全部选中色的加权质心参考；"
        "RMS 按谱线权重及实际通过采样点计算，图轴与半径均为 μm。",
    }
    if cone:
        result["cone_sampling"] = lens.cone_sampling
        result["engine"] += " · 物方光锥"
        result["note"] = "物方光锥按立体角与谱线权重计算质心和 RMS。四向边缘光线未全部通过时不绘制艾里椭圆。"
    if spec.compare_os:
        try:
            if lens.has_2d_fields or lens.field_type != "angle":
                raise ValueError("OS 同瞳对照只支持一维角度视场。")
            if cone:
                raise ValueError("OS 同瞳接口不支持有限物点的角度发射，未执行对照。")
            if spec.distribution == "random" or (
                spec.distribution == "uniform"
                and spec.sampling % 2 == 0
                and spec.reference == "chief_ray"
            ):
                raise ValueError(
                    "OS 同瞳复算要求确定性采样；主光线参考时方格需含瞳中心（奇数每轴点数）。"
                )
            coords = _coordinates(spec)
            if count * len(lines) * len(indices) > 12000:
                raise ValueError("跨引擎逐光线对照一次最多 12000 条，请降低采样数量。")
            result["comparisons"] = [
                _os_comparison(
                    lens,
                    spec.model_copy(update={"line": line}),
                    system if common or line == reference_line else optic(lens, line),
                    coords,
                    detail or spec.include_points,
                    indices,
                )
                for line in lines
            ]
            if len(lines) == 1:
                result["comparison"] = result.pop("comparisons")[0]
        except (ValueError, ArithmeticError, RuntimeError) as exc:
            result["comparison_error"] = str(exc)
    if detail:
        result["png"] = _plot_spots(result, spec)
    return result
