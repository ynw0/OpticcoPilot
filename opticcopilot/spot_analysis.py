"""Standard spot diagrams from Optiland and independent OS Optics pupil probes."""

from typing import Literal

import numpy as np
from pydantic import Field, model_validator

from .engines import os_project
from .imaging import chief_ray, normalized_field, optic
from .jobs import progress
from .model import Lens, Model


class StandardSpot(Model):
    line: int = Field(default=0, ge=0)
    reference: Literal["chief_ray", "centroid"] = "chief_ray"
    distribution: Literal["hexapolar", "uniform"] = "hexapolar"
    sampling: int = Field(
        default=8, ge=2, le=64, description="六角环数或方格每轴采样数"
    )
    airy_disk: bool = False
    compare_os: bool = False
    include_points: bool = False

    @model_validator(mode="after")
    def valid_sampling(self):
        if self.distribution == "uniform" and (
            self.sampling < 3 or self.sampling % 2 == 0
        ):
            raise ValueError("方格采样使用 3–63 个奇数点，包含瞳中心。")
        return self


def _coordinates(spec):
    from optiland.distribution import create_distribution

    distribution = create_distribution(spec.distribution)
    distribution.generate_points(spec.sampling)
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


def _os_comparison(lens, spec, system, coordinates, detail):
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
    if len(coordinates) * len(lens.fields) > 12000:
        raise ValueError("跨引擎逐光线对照一次最多 12000 条，请降低采样数量。")
    result = []
    for number, angle in enumerate(lens.fields):
        progress("OS Optics 同瞳逐光线对照", number, len(lens.fields))
        system.trace(
            0,
            normalized_field(system, angle),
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
            "field_deg": angle,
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
        "pupil_z_mm": pupil_z,
        "epd_mm": diameter,
        "rows": result,
        "note": "同一无穷远处方、波长、实际入瞳、相同归一化光瞳及像面坐标；只比较直达几何光线，不比较能量或鬼像。",
    }


def standard_spot(lens: Lens, spec: StandardSpot, detail: bool):
    from importlib.metadata import version

    from optiland.analysis.spot_diagram import SpotDiagram

    if spec.line >= len(lens.wavelengths):
        raise ValueError("谱线编号超出当前设计。")
    wave = lens.wavelengths[spec.line]
    system = optic(lens, spec.line)
    coords = _coordinates(spec)
    spot = SpotDiagram(
        system,
        num_rings=spec.sampling,
        distribution=spec.distribution,
        reference=spec.reference,
    )
    # Optiland's built-in metrics and figure require a nonempty set and valid reference.
    for angle, data in zip(lens.fields, spot.data, strict=True):
        if not len(data[0].x):
            raise ValueError(f"{angle:g}° 无有效像面落点；请用点列图矩阵查看缺失工况。")
        if spec.reference == "chief_ray" and chief_ray(system, angle) is None:
            raise ValueError(f"{angle:g}° 主光线被截光，请改用质心参考。")
    native = spot.to_dict()["results"]
    rows = []
    for angle, center, samples in zip(
        lens.fields, native["centers"], native["spots"], strict=True
    ):
        data = samples[0]
        points = np.column_stack((data["x"], data["y"]))
        row = {
            "field_deg": angle,
            "center_mm": center,
            "rms_um": float(data["rms_radius"]) * 1000,
            "geo_um": float(data["geometric_radius"]) * 1000,
            "arrived": len(points),
            "launched": len(coords),
        }
        if (
            not np.isfinite(points).all()
            or not np.isfinite([row["rms_um"], row["geo_um"], *center]).all()
        ):
            raise ValueError(f"{angle:g}° 原生点列数据含无效坐标。")
        if detail or spec.include_points:
            row["spots_mm"] = points.tolist()
            row["intensity"] = data["intensity"]
        rows.append(row)
    result = {
        "kind": "standard_spot",
        "engine": "Optiland " + version("optiland") + " SpotDiagram",
        "wavelength_nm": wave,
        "reference": spec.reference,
        "distribution": spec.distribution,
        "sampling": spec.sampling,
        "launched_per_field": len(coords),
        "fields": rows,
        "note": "原生 SpotDiagram 的像面局部坐标、RMS 和 GEO；图上 X/Y 为 mm、表格半径为 μm。",
    }
    if spec.compare_os:
        try:
            result["comparison"] = _os_comparison(
                lens, spec, system, coords, detail or spec.include_points
            )
        except (ValueError, ArithmeticError, RuntimeError) as exc:
            result["comparison_error"] = str(exc)
    if detail:
        from base64 import b64encode
        from io import BytesIO

        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure

        fig = Figure(figsize=(12, 4.4 * ((len(rows) + 2) // 3)), dpi=120)
        FigureCanvasAgg(fig)
        # Reuse the upstream plotting implementation (shared axes, reference, optional Airy disk).
        fig, axes = spot.view(
            fig_to_plot_on=fig, add_airy_disk=spec.airy_disk, show=False
        )
        for axis, row in zip(axes, rows, strict=True):
            axis.set_title(f"{row['field_deg']:g}°  |  RMS {row['rms_um']:.2f} µm")
            axis.tick_params(labelleft=True, labelbottom=True)
        fig.suptitle(
            "Optiland SpotDiagram | " + spec.reference + " | " + spec.distribution
        )
        stream = BytesIO()
        fig.savefig(stream, format="png", bbox_inches="tight")
        result["png"] = b64encode(stream.getvalue()).decode("ascii")
        fig.clear()
    return result
