"""分析窗口独立选择 Optiland、OpticStudio 或两者并列计算。"""

from __future__ import annotations

from base64 import b64decode
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import numpy as np
from pydantic import Field

from . import zos_runner
from .exchange import NativeSettings, _native_analysis, _zemax_lock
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
}
_ENGINEERING = {"fft_sections": "fft_psf", "huygens": "huygens_psf", "huygens_mtf": "huygens_mtf"}
ZEMAX_CAPABLE_TOOLS = frozenset({
    "analyze", "standard_spot", "single_ray", "polarization_ray",
    "polarization_pupil_map", "polarization_transmission", "engineering", *_ANALYSES,
})


class EngineOptions(Model):
    plot: Literal["both", "mtf", "spots"] = "both"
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


def _field_y(lens, angle):
    # 与 export_zmx 的 angle / object_height 场点定义一致。
    if lens.has_2d_fields or lens.field_type != "angle":
        raise ValueError("该逐光线分析需要一维角度视场。二维或高度场请使用原生 PSF、MTF 窗口。")
    if angle not in lens.fields:
        raise ValueError("所选视场不在镜头场点表中。")
    maximum = lens.fields[-1]
    if not maximum:
        return 0.
    if lens.object_distance_mm is not None:
        return float(np.tan(np.radians(angle)) / np.tan(np.radians(maximum)))
    return angle / maximum


def _zemax_field_coords(system, lens):
    """BatchRayTrace 的 Hx、Hy 以当前 OpticStudio 整张视场表归一化。"""
    fields = system.SystemData.Fields
    if fields.NumberOfFields != len(lens.fields):
        raise ValueError("OpticStudio 视场数与当前处方不一致，无法按场号追迹。")
    points = []
    for number in range(1, fields.NumberOfFields + 1):
        field = fields.GetField(number)
        if field.Ignore:
            raise ValueError(f"OpticStudio 已忽略 F{number}，请先核对视场表。")
        points.append((field.X, field.Y))
    xy = np.asarray(points, dtype=float)
    mode = str(fields.Normalization)
    if mode == "Radial":
        scale = np.linalg.norm(xy, axis=1).max()
    elif mode == "Rectangular":
        scale = np.abs(xy).max(axis=0)
    else:
        raise ValueError(f"不支持的 OpticStudio 视场归一化方式 {mode}。")
    return np.divide(xy, scale, out=np.zeros_like(xy), where=scale != 0).tolist()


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
    coords = _zemax_field_coords(system, lens)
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


def _verify_prescription(system, ref, stage):
    for check in zos_runner._readback(system, ref):
        if not check["match"]:
            raise ValueError(
                f"{stage} OpticStudio 处方不一致，{check['key']} "
                f"预期 {check['expected']}，回读 {check['actual']}。不采用复算结果。"
            )


def _run_zemax_for_tool(name: str, spec, lens: Lens, settings: dict, options: EngineOptions) -> dict:
    mode = settings["zos_mode"]
    instance = settings["zos_instance"] if mode == "extension" else None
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
    ref = None if limit else prescription_reference(lens, exported["primary_line"], zmx, analysis=True)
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
            if name in ("analyze", "standard_spot"):
                if name == "standard_spot" or options.plot != "mtf":
                    payload["rows"] = _zemax_batch_spots(system, lens, spec, line)
                    payload["reference"] = spec.reference if name == "standard_spot" else "per_line_centroid"
                    payload["reference_nm"] = lens.wavelengths[line]
                if name == "analyze" and options.plot != "spots" and (options.plot == "mtf" or spec.frequency):
                    if mtf_index is not None:
                        payload.update(lens.field_info(mtf_index))
                    else:
                        payload["field_points"] = [lens.field_info(i) for i in range(len(lens.fields))]
                    payload["fft_mtf"] = _native_analysis(
                        system, path, NativeSettings(operation="fft_mtf", grid=spec.grid),
                        field="All" if mtf_index is None else mtf_index+1,
                        wavelength="All" if options.wavelength is None else options.wavelength+1,
                        maximum_frequency=options.maximum_frequency, use_dashes=options.use_dashes,
                        use_polarization=options.use_polarization, show_diffraction_limit=options.show_diffraction_limit,
                    )["fft_mtf"]
            elif name == "single_ray":
                if spec.px**2 + spec.py**2 > 1:
                    raise ValueError("光瞳坐标超出单位圆。")
                hy = _field_y(lens, spec.field_deg)
                ray = zos_runner.trace_rays(system, [(spec.px, spec.py)], 0.0, hy, line + 1)[0]
                payload["single_ray"] = {
                    "field_deg": spec.field_deg,
                    "wavelength_nm": lens.wavelengths[line],
                    "px": spec.px,
                    "py": spec.py,
                    "arrived": "xy" in ray,
                    "xy_mm": ray.get("xy"),
                    "error": ray["error"],
                    "vignette": ray["vignette"],
                }
            elif name == "polarization_ray":
                from .polarization import resolve_input_state

                if spec.px**2 + spec.py**2 > 1:
                    raise ValueError("光瞳坐标超出单位圆。")
                hy = _field_y(lens, spec.field_deg)
                _, _, (jx, jy, px_deg, py_deg) = resolve_input_state(spec)
                pol = zos_runner.trace_polarized_ray(system, 0.0, hy, spec.px, spec.py, jx, jy, px_deg, py_deg, line + 1)
                payload["polarization_ray"] = {
                    "field_deg": spec.field_deg,
                    "wavelength_nm": lens.wavelengths[line],
                    "px": spec.px,
                    "py": spec.py,
                    "input_state": spec.input_state,
                    **pol,
                }
            elif name == "polarization_pupil_map":
                from .polarization import resolve_input_state

                index = lens.field_index(spec.field_deg)
                _, _, (jx, jy, px_deg, py_deg) = resolve_input_state(spec)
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

                _, _, (jx, jy, px_deg, py_deg) = resolve_input_state(spec)
                selected = NativeSettings(
                    operation="transmission",
                    field=1,
                    wavelength=line + 1,
                    grid=options.grid,
                )
                payload["wavelength_nm"] = None if spec.line is None else lens.wavelengths[spec.line]
                extra = {"unpolarized": spec.input_state == "unpolarized"}
                if spec.input_state != "unpolarized":
                    extra.update(jx=jx, jy=jy, x_phase=px_deg, y_phase=py_deg)
                payload["native_analysis"] = _native_analysis(system, path, selected, **extra)
            else:
                op = _ENGINEERING[spec.kind] if name == "engineering" else _ANALYSES[name]
                all_fields = op == "ray_fan" or (op == "huygens_mtf" and spec.huygens_all_fields)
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
                if op == "focus_mtf":
                    extra.update(number_of_steps=spec.steps, delta_focus=spec.half_span_mm/spec.steps,
                                 use_polarization=options.use_polarization, use_dashes=options.use_dashes)
                elif op == "wavefront":
                    extra.update(remove_tilt=spec.remove_tilt)
                elif op == "zernike":
                    extra.update(maximum_term=spec.terms or 28)
                elif op == "ray_fan":
                    extra.update(number_of_rays=(spec.points-1)//2, use_dashes=options.use_dashes)
                elif op == "huygens_mtf":
                    if system.SystemData.Aperture.AFocalImageSpace or str(system.SystemData.Units.MTFUnits) != "CyclesPerMillimeter":
                        raise ValueError("惠更斯 MTF 需要有焦像空间，且 OpticStudio 的 MTF 单位为 cycles/mm。")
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


def _attach_deltas(name: str, native_result: dict, zos_payload: dict) -> dict:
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
    if spec is None or (name == "engineering" and spec.kind not in _ENGINEERING):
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
