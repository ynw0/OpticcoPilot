"""分析窗口独立选择 Optiland、OpticStudio 或两者并列计算。"""

from __future__ import annotations

import re
from base64 import b64decode
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import numpy as np
from pydantic import Field

from . import zos_runner
from .exchange import NativeSettings, _native_analysis, _run_analysis, _zemax_lock
from .jobs import progress
from .model import Lens, Model
from .spot_analysis import StandardSpot, _coordinates, _radii
from .tools import TOOLS
from .zmx_export import export_attachments, export_zmx
from .zos_compare import prescription_reference, reference_limit

_ANALYSES = {
    "wavefront": "wavefront",
    "zernike": "zernike",
    "diffraction": "fft_psf",
    "aberrations": "ray_fan",
    "through_focus": "focus_mtf",
    "full_field": "full_field",
    "fiber_coupling": "fiber_coupling",
}
_WAVE_OPTICS = {
    "interferogram": "interferogram",
    "foucault": "foucault",
}
_ENGINEERING = {
    "fft_sections": "fft_psf",
    "huygens": "huygens_psf",
    "huygens_mtf": "huygens_mtf",
    "huygens_focus_mtf": "huygens_focus_mtf",
    "huygens_field_mtf": "huygens_field_mtf",
    "poly_mtf": "fft_mtf",
    "poly_focus_mtf": "focus_mtf",
    "geometric_mtf": "geo_mtf",
    "geometric_focus_mtf": "geo_focus_mtf",
    "mtf_field": "mtf_field",
    "diffraction_energy": "diff_energy",
    "geometric_energy": "geo_energy",
    "rms_field": "rms_field",
    "wave_field": "rms_field",
    "wave_rms_map": "rms_field_map",
    "field_map": "rms_field_map",
    "wave_rms_focus": "rms_focus",
    "wave_rms_spectrum": "rms_spectrum",
    "grid_distortion": "grid_distortion",
    "seidel": "seidel",
    "axial_color": "chromatic_focal_shift",
    "cardinal_points": "cardinal_points",
}
ZEMAX_CAPABLE_TOOLS = frozenset({
    "analyze", "standard_spot", "spot_matrix", "single_ray", "polarization_ray",
    "polarization_pupil_map", "polarization_transmission", "field_survey",
    "footprint", "wave_optics", "engineering", *_ANALYSES,
})


class EngineOptions(Model):
    plot: Literal["both", "mtf", "spots"] = "both"
    view: str | None = None
    wavelength: int | None = Field(default=None, ge=0)
    primary_line: int | None = Field(default=None, ge=0)
    field_number: int | None = Field(default=None, ge=1)
    field_deg: float | None = None
    maximum_frequency: float = Field(default=0, ge=0)
    show_diffraction_limit: bool = False
    use_polarization: bool = False
    use_dashes: bool = False
    grid: Literal[32, 64, 128, 256, 512] = 128
    image_grid: Literal[32, 64, 128, 256, 512] = 128
    image_delta: float = Field(default=0, ge=0)
    normalize: bool = False


def _zemax_single_ray(system, lens, spec):
    from .polarization import _INPUT_JONES, PolarizationRay, jones_parameters, resolve_input_state, transverse_stokes

    index = lens.field_index(spec.field_deg, spec.field_number)
    hx, hy = zos_runner.native_field_coords(system, len(lens.fields))[index]
    wave = spec.line + 1
    # 偏振接口不返回渐晕码，先用同场、同色、同瞳点的几何光线检查通光。
    ray = zos_runner.trace_rays(system, [(spec.px, spec.py)], hx, hy, wave)[0]
    result = {
        **lens.field_info(index), "wavelength_nm": lens.wavelengths[spec.line],
        "hx": hx, "hy": hy, "px": spec.px, "py": spec.py,
        "arrived": "xy" in ray, "xy_mm": ray.get("xy"),
        "error": ray["error"], "vignette": ray["vignette"],
    }
    if not isinstance(spec, PolarizationRay):
        return result

    result["input_state"] = spec.input_state
    _, _, jones = resolve_input_state(spec)
    result["input_jones"] = jones_parameters(jones)
    if not result["arrived"]:
        return result
    # 无偏振光由等功率的两个正交态非相干叠加，不能平均复振幅。
    states = {spec.input_state: jones} if jones is not None else {k: _INPUT_JONES[k] for k in ("H", "V")}
    components = {}
    for state, amplitudes in states.items():
        pol = zos_runner.trace_polarized_ray(system, hx, hy, spec.px, spec.py, *amplitudes, wave)
        if not pol["arrived"]:
            return {**result, **pol, "failed_state": state, "xy_mm": None}
        electric = np.array([complex(*pol[k]) for k in ("ex", "ey", "ez")])
        pol["stokes"] = transverse_stokes(pol["lmn"], electric, pol["intensity"]).tolist()
        components[state] = pol
    if len(states) == 1:
        return {**result, **components[spec.input_state]}
    stokes = np.mean([p["stokes"] for p in components.values()], axis=0).tolist()
    return {**result, "intensity": stokes[0], "stokes": stokes, "components": components}


def _zemax_batch_spots(system, lens, spec, line_idx):
    standard = isinstance(spec, StandardSpot)
    sampling = spec if standard else StandardSpot(sampling=spec.rings)
    if sampling.distribution == "random":
        raise ValueError("随机点列无法复用本次瞳点，请选六角或方格采样后对照。")
    if lens.aperture_type == "objectCone":
        raise ValueError("归一化瞳追迹与物方光锥采样不同，无法对照。")
    pupil = _coordinates(sampling).tolist()
    lines = range(len(lens.wavelengths)) if sampling.line is None else [sampling.line]
    indices = sampling.field_indices(lens)
    coords = zos_runner.native_field_coords(system, len(lens.fields))
    weights = lens.wavelength_weights or [1.0] * len(lens.wavelengths)
    rows = []
    for index in indices:
        hx, hy = coords[index]
        samples = {}
        for li in lines:
            rays = zos_runner.trace_rays(system, pupil, hx, hy, li + 1)
            samples[li] = [r["xy"] for r in rays if "xy" in r]

        # 标准点列中各谱线共用参考点。常规追迹则每条谱线单独取质心。
        center = None
        if standard and spec.reference == "chief_ray":
            chief = zos_runner.trace_rays(system, [(0.0, 0.0)], hx, hy, line_idx + 1)
            center = chief[0].get("xy")
        elif standard and any(samples.values()):
            # 各谱线发射数相同，截光后每个有效落点保留所属谱线的权重。
            points = np.concatenate([p for p in samples.values() if p])
            w = np.repeat([weights[i] for i in lines], [len(samples[i]) for i in lines])
            center = np.average(points, axis=0, weights=w).tolist()

        for li, points in samples.items():
            hits = np.asarray(points)
            centroid = hits.mean(axis=0) if points else None
            if not standard:
                center = centroid.tolist() if points else None
            rms, geo = _radii(hits, center)
            rows.append({
                "line": li,
                "wavelength_nm": lens.wavelengths[li],
                **lens.field_info(index),
                "hx": hx,
                "hy": hy,
                "launched": len(pupil),
                "arrived": len(points),
                "rms_um": rms,
                "geo_um": geo,
                "centroid_um": (centroid * 1000).tolist() if points else None,
                "center_mm": center,
                "spots_mm": points,
            })
    return rows



def _zemax_footprint(system, lens, spec, line_idx):
    if spec.surface < 1 or spec.surface >= system.LDE.NumberOfSurfaces:
        raise ValueError(f"面号 {spec.surface} 超出 OpticStudio 镜面范围。")
    pupil = _coordinates(StandardSpot(sampling=spec.rings)).tolist()
    coords = zos_runner.native_field_coords(system, len(lens.fields))
    surface_obj = system.LDE.GetSurfaceAt(spec.surface)
    semi_diam = float(getattr(surface_obj, "SemiDiameter", 0.0) or 0.0)
    fields = []
    max_r = 0.0
    for idx, (hx, hy) in enumerate(coords):
        rays = zos_runner.trace_rays(system, pupil, hx, hy, line_idx + 1, surface=spec.surface)
        pts = [r["xy"] for r in rays if "xy" in r]
        radii = [float(np.hypot(x, y)) for x, y in pts]
        fmax = max(radii) if radii else 0.0
        max_r = max(max_r, fmax)
        fields.append({
            **lens.field_info(idx),
            "launched": len(pupil),
            "arrived": len(pts),
            "max_radius_mm": fmax,
            "xy_mm": pts,
        })
    return {
        "surface": spec.surface,
        "wavelength_nm": lens.wavelengths[line_idx],
        "semi_diameter_mm": semi_diam,
        "max_radius_mm": max_r,
        "fields": fields,
    }


def _zemax_spot_matrix(system, lens, spec, line_idx):
    defocus = list(spec.defocus_mm or [0.0])
    if len(defocus) > 11:
        raise ValueError("离焦位置过多（最多 11 个）。")
    last_before_img = system.LDE.GetSurfaceAt(system.LDE.NumberOfSurfaces - 2)
    base_thick = float(last_before_img.Thickness)
    spot_spec = StandardSpot(
        sampling=spec.rings,
        line=None,
        reference="chief_ray" if "chief" in spec.reference else "centroid",
        reference_line=line_idx,
    )
    slices = []
    try:
        for dz in defocus:
            if dz != 0.0:
                last_before_img.Thickness = base_thick + float(dz)
            else:
                last_before_img.Thickness = base_thick
            slices.append({
                "defocus_mm": float(dz),
                "rows": _zemax_batch_spots(system, lens, spot_spec, line_idx),
            })
    finally:
        last_before_img.Thickness = base_thick
    return {
        "reference": spec.reference,
        "reference_nm": lens.wavelengths[line_idx],
        "defocus_mm": [float(d) for d in defocus],
        "slices": slices,
    }

def _verify_prescription(system, ref, stage):
    for check in zos_runner._readback(system, ref):
        if not check["match"]:
            raise ValueError(
                f"{stage} OpticStudio 处方不一致，{check['key']} "
                f"预期 {check['expected']}，回读 {check['actual']}。不采用复算结果。"
            )


def _check_mtf_units(system):
    if system.SystemData.Aperture.AFocalImageSpace or str(system.SystemData.Units.MTFUnits) != "CyclesPerMillimeter":
        raise ValueError("MTF 需要有焦像空间，且 OpticStudio 的 MTF 单位为 cycles/mm。")


def _run_zemax_for_tool(name: str, spec, lens: Lens, settings: dict, options: EngineOptions) -> dict:
    mode = settings["zos_mode"]
    instance = settings["zos_instance"] if mode == "extension" else None
    if name == "polarization_ray":
        # 与本地几何路径一致。入射态逐光线传给 SingleRayNormPolFull，不依赖工程的默认 Jones 态。
        lens = lens.model_copy(update={"polarization": "ignore"})
    if name == "zernike":
        if "basis" not in spec.model_fields_set:
            spec = spec.model_copy(update={"basis": "standard"})
        if spec.scan in ("single", "fields") and spec.basis != "standard":
            raise ValueError("Zemax 单场和全部系统场点使用 Standard 制式。")
        if spec.basis == "osa":
            raise ValueError("Zemax 沿轴扫描可选 Standard、Fringe 或 Annular。")
    line = getattr(spec, "line", 0)
    if line is None:
        line = getattr(spec, "reference_line", 0)
    primary = line if options.primary_line is None else options.primary_line
    if any(i is not None and i >= len(lens.wavelengths) for i in (line, primary, options.wavelength)):
        raise ValueError("所选波长不在镜头波长表中。")
    mtf_index = None
    if options.field_number is not None or options.field_deg is not None:
        mtf_index = lens.field_index(options.field_deg, options.field_number)
    limit = reference_limit(lens, analysis=True)
    if mode == "extension" and limit:
        raise ValueError("交互扩展无法核对当前工程。" + limit)
    exported = export_zmx(lens, line=primary)
    zmx = b64decode(exported["zmx"])
    ref = None if limit else prescription_reference(lens, exported["primary_line"], zmx)
    with _zemax_lock, TemporaryDirectory() as tmp:
        path = Path(tmp) / "design.zmx"
        if mode == "standalone":
            path.write_bytes(zmx)
            for filename, data in export_attachments(exported):
                path.with_name(filename).write_bytes(data)
        with zos_runner.connection(mode, instance, opticstudio_directory=settings["zemax_dir"] or None) as (system, info):
            if mode == "standalone":
                zos_runner.load_system(system, path)
            if ref:
                _verify_prescription(system, ref, "计算前")

            payload = {
                "status": "ok",
                "tool": name,
                "args": spec.model_dump(mode="json"),
                "options": options.model_dump(),
                "zmx_sha256": ref["zmx_sha256"] if ref else None,
                "opticstudio": info["opticstudio"],
                "license": info["license"],
                "zos_mode": mode,
                "zemax_dir": info["zemax_dir"],
                "prescription_checked": not limit,
                "readback_note": limit,
                "export_notes": exported["notes"],
            }
            if name == "analyze" and options.view == "energy":
                selected = NativeSettings(operation="geo_energy", field=1, wavelength=line + 1, grid=options.grid)
                payload["field_points"] = [lens.field_info(i) for i in range(len(lens.fields))]
                payload["wavelength_nm"] = lens.wavelengths[line]
                payload["native_analysis"] = _native_analysis(system, path, selected, field="All", wavelength=line + 1)
            elif name == "field_survey":
                payload["field_points"] = [lens.field_info(i) for i in range(len(lens.fields))]
                payload["wavelength_nm"] = lens.wavelengths[line]
                ri = _native_analysis(system, path, NativeSettings(operation="relative_illumination", wavelength=line + 1), wavelength=line + 1)
                lc = _native_analysis(system, path, NativeSettings(operation="lateral_color"))
                payload["native_analysis"] = {**ri, **lc}
            elif name == "footprint":
                payload["footprint"] = _zemax_footprint(system, lens, spec, line)
            elif name == "spot_matrix":
                payload["spot_matrix"] = _zemax_spot_matrix(system, lens, spec, line)
            elif name in ("analyze", "standard_spot"):
                if name == "standard_spot" or options.plot != "mtf":
                    payload["rows"] = _zemax_batch_spots(system, lens, spec, line)
                    payload["reference"] = spec.reference if name == "standard_spot" else "per_line_centroid"
                    payload["reference_nm"] = lens.wavelengths[line]
                if name == "analyze" and options.plot != "spots" and (options.plot == "mtf" or spec.frequency):
                    _check_mtf_units(system)
                    if mtf_index is not None:
                        payload.update(lens.field_info(mtf_index))
                    else:
                        payload["field_points"] = [lens.field_info(i) for i in range(len(lens.fields))]
                    mtf_max_freq = spec.maximum_frequency or options.maximum_frequency
                    payload["primary_wavelength_nm"] = lens.wavelengths[primary]
                    if not mtf_max_freq and spec.frequency:
                        mtf_max_freq = max(100.0, float(spec.frequency) * 1.25)
                    payload["fft_mtf"] = _native_analysis(
                        system, path, NativeSettings(operation="fft_mtf", grid=spec.grid),
                        field="All" if mtf_index is None else mtf_index+1,
                        wavelength="All" if options.wavelength is None else options.wavelength+1,
                        maximum_frequency=mtf_max_freq, use_dashes=options.use_dashes,
                        use_polarization=options.use_polarization, show_diffraction_limit=options.show_diffraction_limit,
                    )["fft_mtf"]
            elif name == "zernike" and spec.scan != "single":
                payload["wavelength_nm"] = lens.wavelengths[line]
                if spec.scan == "fields":
                    points = [lens.field_info(i) for i in range(len(lens.fields))]
                    payload["field_points"] = points
                    rows = []
                    for i, point in enumerate(points):
                        progress("Zemax · Zernike", i, len(points))
                        selected = NativeSettings(operation="zernike", field=i+1, wavelength=line+1, grid=options.grid)
                        try:
                            result = _native_analysis(system, path, selected, maximum_term=spec.count)["zernike"]
                            rows.append({**point, **result})
                        except ValueError as exc:
                            rows.append({**point, "error": str(exc)})
                    if all("error" in row for row in rows):
                        raise ValueError("Zemax 全部场点计算失败，首场错误为 " + rows[0]["error"])
                    payload["native_analysis"] = {"zernike_fields": {"data": rows}}
                else:
                    from zospy.analyses.wavefront import ZernikeCoefficientsVsField

                    analysis = ZernikeCoefficientsVsField(
                        coefficients=f"1-{spec.count}" if spec.count > 1 else "1",
                        wavelength=line+1, coefficients_type=spec.basis.capitalize(),
                        field_scan=spec.scan.lower(), field_density=spec.field_points or 20,
                        sampling=f"{options.grid}x{options.grid}", obscuration=spec.obscuration,
                    )
                    payload["field_unit"] = "mm" if lens.object_distance_mm is not None else lens.field_unit
                    payload["native_analysis"] = {"zernike_vs_field": _run_analysis(system, analysis)}
            elif name in ("single_ray", "polarization_ray"):
                payload[name] = _zemax_single_ray(system, lens, spec)
                payload["args"] = spec.model_dump(mode="json", exclude_unset=True)
            elif name == "polarization_pupil_map":
                from .polarization import resolve_input_state

                index = lens.field_index(spec.field_deg)
                _, _, jones = resolve_input_state(spec)
                if jones is None:
                    raise ValueError("Zemax 偏振光瞳图需要指定 Jones 态，无法用单一光瞳图表示无偏振入射。")
                jx, jy, px_deg, py_deg = jones
                selected = NativeSettings(
                    operation="pupil_map",
                    field=index + 1,
                    wavelength=line + 1,
                    grid=options.grid,
                )
                payload.update(lens.field_info(index))
                payload["wavelength_nm"] = lens.wavelengths[line]
                extra = {"jx": jx, "jy": jy, "x_phase": px_deg, "y_phase": py_deg}
                payload["native_analysis"] = _native_analysis(system, path, selected, **extra)
            elif name == "polarization_transmission":
                from .polarization import resolve_input_state

                _, _, jones = resolve_input_state(spec)
                selected = NativeSettings(
                    operation="transmission",
                    field=1,
                    wavelength=line + 1,
                    grid=options.grid,
                )
                payload["wavelength_nm"] = None if spec.line is None else lens.wavelengths[spec.line]
                extra = {"unpolarized": jones is None}
                if jones is not None:
                    jx, jy, px_deg, py_deg = jones
                    extra.update(jx=jx, jy=jy, x_phase=px_deg, y_phase=py_deg)
                payload["native_analysis"] = _native_analysis(system, path, selected, **extra)
            else:
                if name == "engineering":
                    op = _ENGINEERING[spec.kind]
                elif name == "wave_optics":
                    op = _WAVE_OPTICS[spec.kind]
                elif name == "aberrations":
                    op = {"field": "field_curvature", "longitudinal": "longitudinal"}.get(options.view, "ray_fan")
                else:
                    op = _ANALYSES[name]
                all_field_ops = {
                    "ray_fan", "field_curvature", "longitudinal", "mtf_field",
                    "huygens_field_mtf", "rms_field", "rms_field_map", "rms_focus",
                    "rms_spectrum", "grid_distortion", "seidel", "chromatic_focal_shift",
                    "cardinal_points", "full_field", "geo_mtf", "geo_focus_mtf",
                }
                all_fields = (
                    op in all_field_ops
                    or (op == "huygens_mtf" and spec.huygens_all_fields)
                    or (name == "engineering" and spec.kind in ("poly_mtf", "poly_focus_mtf", "huygens_focus_mtf"))
                )
                if all_fields:
                    payload["field_deg"] = None
                    payload["field_points"] = [lens.field_info(i) for i in range(len(lens.fields))]
                else:
                    index = lens.field_index(spec.field_deg, getattr(spec, "field_number", None))
                    payload.update(lens.field_info(index))
                selected = NativeSettings(
                    operation=op, field=1 if all_fields else index + 1, wavelength=line + 1,
                    grid=options.grid if op in ("huygens_psf", "huygens_mtf") else getattr(spec, "grid", options.grid),
                    frequency=getattr(spec, "frequency", 50.0),
                )
                payload["wavelength_nm"] = lens.wavelengths[line]
                extra = {"field": "All"} if all_fields else {}
                if name == "engineering" and spec.kind in ("poly_mtf", "poly_focus_mtf"):
                    extra["wavelength"] = "All"
                    payload["wavelength_nm"] = None
                    payload["wavelengths_nm"] = lens.wavelengths
                    if spec.kind == "poly_mtf":
                        extra["maximum_frequency"] = options.maximum_frequency or max(100.0, float(spec.frequency) * 1.25)
                elif op in ("geo_mtf", "geo_focus_mtf", "mtf_field", "huygens_focus_mtf", "huygens_field_mtf"):
                    extra.update(
                        frequency=getattr(spec, "frequency", 50.0),
                        maximum_frequency=options.maximum_frequency or max(100.0, float(getattr(spec, "frequency", 50.0)) * 1.25),
                        use_polarization=options.use_polarization,
                        use_dashes=options.use_dashes,
                    )
                    if op in ("geo_focus_mtf", "huygens_focus_mtf") and hasattr(spec, "steps") and hasattr(spec, "half_span_mm"):
                        extra.update(number_of_steps=spec.steps, delta_focus=spec.half_span_mm / spec.steps)
                if op == "focus_mtf":
                    extra.update(number_of_steps=spec.steps, delta_focus=spec.half_span_mm/spec.steps,
                                 use_polarization=options.use_polarization, use_dashes=options.use_dashes)
                elif op == "wavefront":
                    extra.update(remove_tilt=spec.remove_tilt)
                elif op == "zernike":
                    extra.update(maximum_term=spec.count)
                elif op == "ray_fan":
                    extra.update(number_of_rays=(spec.points-1)//2, use_dashes=options.use_dashes)
                elif op == "huygens_mtf":
                    _check_mtf_units(system)
                    extra.update(image_sampling=f"{options.image_grid}x{options.image_grid}",
                                 image_delta=spec.huygens_pitch_um, use_polarization=options.use_polarization,
                                 use_dashes=options.use_dashes)
                    if all_fields:
                        payload["fields_deg"] = lens.fields
                    if spec.huygens_all:
                        extra["wavelength"] = "All"
                        payload["wavelength_nm"] = None
                        payload["wavelengths_nm"] = lens.wavelengths
                elif op in ("fft_psf", "huygens_psf"):
                    extra.update(image_delta=options.image_delta, normalize=options.normalize,
                                 use_polarization=options.use_polarization)
                    if op == "huygens_psf":
                        extra.update(image_sampling=f"{options.image_grid}x{options.image_grid}")
                payload["native_analysis"] = _native_analysis(system, path, selected, **extra)
            if mode == "extension":
                _verify_prescription(system, ref, "计算后")
            return payload


def _fft_mtf_comparison(native, zos):
    """按场值及方向匹配 ZOSPy 的多级列名。只在相邻的有效频点之间插值。"""
    freq = zos["args"]["frequency"]
    options = zos["options"]
    line = options["wavelength"]
    if line is None and len(native["lines"]) == 1:
        line = 0
    source = native.get("polychromatic_mtf") if line is None else native["lines"][line]
    if not zos["prescription_checked"] or not source:
        return {"reason": "处方未核对或缺少对应谱段的 MTF，未作差。"}
    fields = zos.get("field_points") or [source["fields"][zos["field_number"]-1]]
    if any(f["field_x"] or f["field_type"] != "angle" for f in fields):
        return {"reason": "仅对照 Y 轴角度场，其他场的方向或坐标基准不同。"}
    frame = zos["fft_mtf"].get("data")
    if not isinstance(frame, dict) or not frame.get("index") or not frame.get("columns"):
        return {"reason": "缺少可匹配的 Zemax 频率或方向列。"}
    x = np.asarray(frame["index"], dtype=float)
    if not np.all(np.diff(x) > 0) or not x[0] <= freq <= x[-1]:
        return {"reason": f"Zemax 频率轴无法覆盖 {freq:g} lp/mm，未外推。"}
    hi = int(np.searchsorted(x, freq))
    lo = hi if x[hi] == freq else hi - 1
    values = {}
    axes = {"子午": "T", "切向": "T", "tangential": "T", "t": "T",
            "弧矢": "S", "sagittal": "S", "s": "S"}
    for i, column in enumerate(frame["columns"]):
        if not isinstance(column, (list, tuple)) or len(column) != 2:
            continue
        title, label = column
        axis = axes.get(str(label).strip().lower())
        match = re.match(r"\s*(?:视场|Field)\s*[:：]\s*([-+]?\d+(?:[.,]\d+)?)\s*(?:\(|°|$)", str(title), re.I)
        if not axis or not match:
            continue
        angle = match[1].replace(",", ".")
        tolerance = 0.5 * 10 ** -len(angle.partition(".")[2])
        matches = [f for f in fields if abs(f["field_deg"] - float(angle)) <= tolerance]
        if len(matches) != 1:
            continue
        key = matches[0]["field_number"], axis
        pair = [frame["data"][k][i] for k in (lo, hi)]
        if key in values or any(v is None or not np.isfinite(v) for v in pair):
            values[key] = None
        else:
            values[key] = float(pair[0] if lo == hi else np.interp(freq, x[lo:hi+1], pair))
    rows = []
    for f in fields:
        n = f["field_number"]
        for axis in ("T", "S"):
            curve = source["fields"][n-1]["mtf"][axis]
            a = curve["value"] if curve["at_lp_mm"] == freq else None
            b = values.get((n, axis))
            rows.append(dict(**f, axis=axis, optiland=a, zemax=b,
                             delta=None if a is None or b is None else b-a))
    result = dict(rows=rows, frequency=freq, wavelength_nm=source.get("wavelength_nm"),
                  polarization=native["polarization"], pupil_grid=source["pupil_grid"],
                  fft_grid=source["fft_grid"], zemax_interval=[float(x[lo]), float(x[hi])])
    if any(r["delta"] is None for r in rows):
        result["reason"] = "部分视场或方向缺测或无法唯一匹配，不判定最弱场。"
    else:
        result["weakest"] = {key: min(rows, key=lambda r: r[key]) for key in ("optiland", "zemax")}
    return result


def _attach_deltas(name: str, native_result: dict, zos_payload: dict) -> dict:
    if name == "analyze" and "fft_mtf" in zos_payload and zos_payload["args"]["frequency"] is not None:
        zos_payload["mtf_comparison"] = _fft_mtf_comparison(native_result, zos_payload)
    if "rows" not in zos_payload:
        return zos_payload
    if name == "analyze":
        native_map = {
            (li, line["wavelength_nm"], f["field_number"]): f
            for li, line in enumerate(native_result["lines"]) for f in line["fields"]
        }
    else:
        native_map = {
            (wave["line"], wave["wavelength_nm"], f["field_number"]): wave
            for f in native_result["fields"] for wave in f["wavelengths"]
        }
    enriched = []
    for row in zos_payload["rows"]:
        key = (row["line"], row["wavelength_nm"], row["field_number"])
        nat = native_map.get(key, {})
        n_rms, z_rms = nat.get("rms_um"), row["rms_um"]
        reason = None
        if not zos_payload["prescription_checked"]:
            reason = "处方未回读核对"
        elif not nat:
            reason = "本地无对应谱线和视场"
        elif row["launched"] != nat["launched"]:
            reason = "发射数不同"
        elif row["arrived"] != nat["arrived"]:
            reason = "到达像面的光线数不同"
        elif n_rms is None or z_rms is None:
            reason = "无有效落点或参考点"
        enriched.append({
            **{k: row[k] for k in ("line", "wavelength_nm", "field_number", "field_x",
                                    "field_deg", "field_type", "field_unit")},
            "native_rms_um": n_rms,
            "zemax_rms_um": z_rms,
            "delta_rms_um": None if reason else z_rms - n_rms,
            "reason": reason,
            "native_geo_um": nat.get("geo_um"),
            "zemax_geo_um": row["geo_um"],
            "native_arrived": nat.get("arrived"),
            "zemax_arrived": row["arrived"],
            "launched": row["launched"],
        })
    zos_payload["comparison_rows"] = enriched
    zos_payload["max_abs_delta_rms_um"] = max(
        (abs(r["delta_rms_um"]) for r in enriched if not r["reason"]), default=None
    )
    return zos_payload


def run_with_engine(
    name: str,
    args: dict,
    lens: Lens | None,
    *,
    detail: bool = True,
    engine: str = "native",
    engine_options: EngineOptions | None = None,
    native_executor,
) -> dict:
    if engine == "native" or lens is None:
        return native_executor()
    if engine not in ("zemax", "both"):
        raise ValueError(f"不支持的计算引擎：{engine}")
    spec = TOOLS[name][0].model_validate(args) if name in ZEMAX_CAPABLE_TOOLS else None
    if spec is None or (name == "engineering" and spec.kind not in _ENGINEERING) or (name == "wave_optics" and spec.kind not in _WAVE_OPTICS):
        if engine == "zemax":
            raise ValueError("该分析尚无 Zemax 对应项，请选择 Optiland 原生引擎。")
        result = native_executor()
        result["engine_comparison"] = {
            "engine": engine, "tool": name, "status": "unsupported",
            "message": "该分析仅支持 Optiland，尚无对应的 ZOS-API 实现。",
        }
        return result
    result = native_executor() if engine == "both" else {}
    try:
        payload = _run_zemax_for_tool(name, spec, lens, zos_runner.load_engine_settings(), engine_options or EngineOptions())
        payload["engine"] = engine
        if engine == "zemax":
            return {"engine_comparison": payload, "source": "zemax"}
        result["engine_comparison"] = _attach_deltas(name, result, payload)
    except (ValueError, RuntimeError, OSError) as exc:
        if engine == "zemax":
            raise RuntimeError(f"Zemax 引擎计算失败，{exc}") from exc
        result["engine_comparison"] = {
            "engine": engine, "tool": name, "status": "unavailable",
            "message": str(exc), "environment": zos_runner.environment(),
        }
    return result
