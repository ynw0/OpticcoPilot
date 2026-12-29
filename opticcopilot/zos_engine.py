"""保留 Optiland 原始结果，按选定模式附上 OpticStudio 实际复算数据。"""

from __future__ import annotations

from base64 import b64decode
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from . import zos_runner
from .exchange import NativeSettings, _native_analysis, _zemax_lock
from .imaging import normalized_field, optic
from .model import Lens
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
_ENGINEERING = {"fft_sections": "fft_psf", "huygens": "huygens_psf"}
ZEMAX_CAPABLE_TOOLS = frozenset({
    "analyze", "standard_spot", "single_ray", "engineering", *_ANALYSES,
})


def _zemax_batch_spots(system, lens, spec, line_idx):
    standard = isinstance(spec, StandardSpot)
    sampling = spec if standard else StandardSpot(sampling=spec.rings)
    if sampling.distribution == "random":
        raise ValueError("随机点列无法复用本次瞳点，请选六角或方格采样后对照。")
    if lens.aperture_type == "objectCone":
        raise ValueError("归一化瞳追迹与物方光锥采样不同，无法对照。")
    pupil = _coordinates(sampling).tolist()
    lines = range(len(lens.wavelengths)) if sampling.line is None else [sampling.line]
    fields = lens.fields if sampling.field_deg is None else [sampling.field_deg]
    weights = lens.wavelength_weights or [1.0] * len(lens.wavelengths)
    local = optic(lens, line_idx)
    rows = []
    for angle in fields:
        hy = float(normalized_field(local, angle))
        samples = {}
        for li in lines:
            rays = zos_runner.trace_rays(system, pupil, 0.0, hy, li + 1)
            samples[li] = [r["xy"] for r in rays if "xy" in r]

        # 标准点列中各谱线共用参考点。常规追迹则每条谱线单独取质心。
        center = None
        if standard and spec.reference == "chief_ray":
            chief = zos_runner.trace_rays(system, [(0.0, 0.0)], 0.0, hy, line_idx + 1)
            center = chief[0].get("xy")
        elif standard and any(samples.values()):
            # 各谱线发射数相同，截光后每个有效落点保留所属谱线的权重。
            points = np.concatenate([p for p in samples.values() if p])
            w = np.repeat([weights[i] for i in lines], [len(samples[i]) for i in lines])
            center = np.average(points, axis=0, weights=w).tolist()

        for li, points in samples.items():
            coords = np.asarray(points)
            centroid = coords.mean(axis=0) if points else None
            if not standard:
                center = centroid.tolist() if points else None
            rms, geo = _radii(coords, center)
            rows.append({
                "line": li,
                "wavelength_nm": lens.wavelengths[li],
                "field_deg": angle,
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


def _run_zemax_for_tool(name: str, spec, lens: Lens, settings: dict) -> dict:
    mode = settings["zos_mode"]
    instance = settings["zos_instance"] if mode == "extension" else None
    line = getattr(spec, "line", 0)
    if line is None:
        line = spec.reference_line
    limit = reference_limit(lens)
    if mode == "extension" and limit:
        raise ValueError("交互扩展无法核对当前工程。" + limit)
    exported = export_zmx(lens, line=line)
    zmx = b64decode(exported["zmx"])
    ref = None if limit else prescription_reference(lens, line, zmx)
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
                payload["rows"] = _zemax_batch_spots(system, lens, spec, line)
                payload["reference"] = spec.reference if name == "standard_spot" else "per_line_centroid"
                payload["reference_nm"] = lens.wavelengths[line]
                if name == "analyze" and spec.frequency is not None:
                    # 额外曲线只代表首视场和主波长，不替代工作台的复色 MTF。
                    try:
                        mtf = _native_analysis(
                            system, path, NativeSettings(operation="fft_mtf", grid=spec.grid)
                        )
                        payload["fft_mtf"] = mtf["fft_mtf"]
                    except (ValueError, RuntimeError) as exc:
                        payload["mtf_note"] = str(exc)
            elif name == "single_ray":
                hy = float(normalized_field(optic(lens, line), spec.field_deg))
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
            else:
                op = _ENGINEERING[spec.kind] if name == "engineering" else _ANALYSES[name]
                angle = getattr(spec, "field_deg", lens.fields[0])
                if angle not in lens.fields:
                    raise ValueError("OpticStudio 工程中没有该视场。")
                selected = NativeSettings(
                    operation=op, field=lens.fields.index(angle) + 1, wavelength=line + 1,
                    grid=getattr(spec, "grid", 128), frequency=getattr(spec, "frequency", 50.0),
                )
                payload["field_deg"] = angle
                payload["wavelength_nm"] = lens.wavelengths[line]
                payload["native_analysis"] = _native_analysis(system, path, selected)
            if mode == "extension":
                _verify_prescription(system, ref, "计算后")
            return payload


def _attach_deltas(name: str, native_result: dict, zos_payload: dict) -> dict:
    if "rows" not in zos_payload:
        return zos_payload
    if name == "analyze":
        native_map = {
            (li, line["wavelength_nm"], f["field_deg"]): f
            for li, line in enumerate(native_result["lines"]) for f in line["fields"]
        }
    else:
        native_map = {
            (wave["line"], wave["wavelength_nm"], f["field_deg"]): wave
            for f in native_result["fields"] for wave in f["wavelengths"]
        }
    enriched = []
    for row in zos_payload["rows"]:
        key = (row["line"], row["wavelength_nm"], row["field_deg"])
        nat = native_map.get(key, {})
        n_rms, z_rms = nat.get("rms_um"), row["rms_um"]
        reason = None
        if not zos_payload["prescription_checked"]:
            reason = "处方未回读核对"
        elif not nat:
            reason = "本地无对应谱线和视场"
        elif row["launched"] != nat["launched"]:
            reason = "发射数不同"
        elif n_rms is None or z_rms is None:
            reason = "无有效落点或参考点"
        enriched.append({
            "line": row["line"],
            "wavelength_nm": row["wavelength_nm"],
            "field_deg": row["field_deg"],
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
    native_executor,
) -> dict:
    if engine == "native" or lens is None or name not in ZEMAX_CAPABLE_TOOLS:
        return native_executor()
    if engine not in ("zemax", "both"):
        raise ValueError(f"不支持的计算引擎：{engine}")
    result = native_executor()
    spec = TOOLS[name][0].model_validate(args)
    if name == "engineering" and spec.kind not in _ENGINEERING:
        result["engine_comparison"] = {
            "engine": engine, "tool": name, "status": "unsupported",
            "message": "此分析仅在本地计算，没有对应的 ZOS-API 复算项。",
        }
        return result
    try:
        payload = _run_zemax_for_tool(name, spec, lens, zos_runner.load_engine_settings())
        payload["engine"] = engine
        result["engine_comparison"] = _attach_deltas(name, result, payload)
    except (ValueError, RuntimeError, OSError) as exc:
        if engine == "zemax":
            raise RuntimeError(f"Zemax 复算失败，{exc}") from exc
        result["engine_comparison"] = {
            "engine": engine, "tool": name, "status": "unavailable",
            "message": str(exc), "environment": zos_runner.environment(),
        }
    return result
