"""统一计算引擎路由：支持原生引擎 (Optiland)、Zemax 引擎 (ZOS-API) 以及双引擎同屏对照。"""

from __future__ import annotations

import math
from pathlib import Path
from tempfile import TemporaryDirectory

from . import zos_runner
from .exchange import NativeSettings, _native_analysis, _zemax_lock
from .imaging import normalized_field, optic
from .model import Lens, require_coaxial, require_transmissive
from .zmx_export import export_zmx

# 支持通过 Zemax ZOS-API 同步计算或对照的工具集合
ZEMAX_CAPABLE_TOOLS = frozenset({
    "analyze",
    "standard_spot",
    "single_ray",
    "wavefront",
    "zernike",
    "diffraction",
    "aberrations",
    "through_focus",
    "engineering",
})


def _hex_pupil(rings: int) -> list[tuple[float, float]]:
    rings = max(1, min(int(rings), 32))
    pupil: list[tuple[float, float]] = [(0.0, 0.0)]
    for i in range(1, rings + 1):
        radius = i / rings
        steps = 6 * i
        for j in range(steps):
            angle = math.tau * j / steps
            pupil.append((radius * math.cos(angle), radius * math.sin(angle)))
    return pupil


def _write_temp_zmx(folder: Path, lens: Lens, line: int = 0) -> Path:
    require_coaxial(lens, "Zemax 引擎同轴导出")
    require_transmissive(lens, "Zemax 引擎透射导出")
    exported = export_zmx(lens, line=line)
    zmx_path = folder / "design.zmx"
    zmx_path.write_bytes(exported["zmx_bytes"])
    for rel, content in (exported.get("attachments") or {}).items():
        target = folder / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return zmx_path


def _native_field_hy(lens: Lens, line: int, field_deg: float) -> float:
    system = optic(lens, line)
    return float(normalized_field(system, field_deg))


def _zemax_batch_spots(system, lens: Lens, rings: int, line_filter: int | None = None, field_filter: float | None = None):
    pupil = _hex_pupil(rings)
    rows = []
    line_indices = [line_filter] if line_filter is not None else list(range(len(lens.wavelengths)))
    fields = [field_filter] if field_filter is not None else list(lens.fields)
    for li in line_indices:
        if li < 0 or li >= len(lens.wavelengths):
            continue
        wave = lens.wavelengths[li]
        for angle in fields:
            hy = _native_field_hy(lens, li, angle)
            rays = zos_runner.trace_rays(system, pupil, 0.0, hy, li + 1)
            pts = [r["xy"] for r in rays if "xy" in r]
            stats = zos_runner.spot_stats(pts)
            rows.append({
                "line": li,
                "wavelength_nm": wave,
                "field_deg": angle,
                "launched": len(rays),
                "arrived": len(pts),
                "rms_um": stats["rms"] * 1000.0 if stats else None,
                "geo_um": stats["maximum"] * 1000.0 if stats else None,
                "centroid_um": [stats["centroid"][0] * 1000.0, stats["centroid"][1] * 1000.0] if stats else None,
                "spots_mm": pts,
            })
    return rows


def _extract_native_spot_map(name: str, native_result: dict) -> dict[tuple[int, float], dict]:
    mapping: dict[tuple[int, float], dict] = {}
    if not isinstance(native_result, dict):
        return mapping
    if name == "analyze":
        for li, line_data in enumerate(native_result.get("lines") or []):
            for f in line_data.get("fields") or []:
                deg = f.get("field_deg")
                if deg is not None:
                    mapping[(li, float(deg))] = {
                        "rms_um": f.get("rms_um"),
                        "geo_um": f.get("geo_um"),
                        "arrived": f.get("arrived"),
                        "launched": f.get("launched"),
                    }
    elif name == "standard_spot":
        wave = native_result.get("wavelength_nm")
        for f in native_result.get("fields") or []:
            deg = f.get("field_deg")
            li = f.get("line", 0)
            if deg is not None:
                mapping[(int(li), float(deg))] = {
                    "rms_um": f.get("rms_um"),
                    "geo_um": f.get("geo_um"),
                    "arrived": f.get("arrived"),
                    "launched": f.get("launched"),
                    "wavelength_nm": f.get("wavelength_nm", wave),
                }
    return mapping


def _run_zemax_for_tool(name: str, args: dict, lens: Lens, settings: dict) -> dict:
    zos_mode = settings.get("zos_mode", "standalone")
    zos_instance = settings.get("zos_instance", 0) if zos_mode == "extension" else None
    zemax_dir = settings.get("zemax_dir") or None
    line_idx = int(args.get("line") or 0)
    rings = int(args.get("rings") or 8)
    grid = int(args.get("grid") or 128)
    if grid not in (32, 64, 128, 256, 512):
        grid = 128

    with _zemax_lock, TemporaryDirectory() as tmp:
        zmx_path = _write_temp_zmx(Path(tmp), lens, line=line_idx)
        with zos_runner.connection(zos_mode, zos_instance, opticstudio_directory=zemax_dir) as (system, info):
            if zos_mode == "standalone":
                zos_runner.load_system(system, zmx_path)

            payload: dict = {
                "status": "ok",
                "tool": name,
                "opticstudio": info.get("opticstudio"),
                "license": info.get("license"),
                "zos_mode": zos_mode,
                "zemax_dir": info.get("zemax_dir") or "",
            }

            if name in ("analyze", "standard_spot"):
                line_filter = args.get("line") if name == "standard_spot" else None
                field_filter = args.get("field_deg") if name == "standard_spot" else None
                rows = _zemax_batch_spots(system, lens, rings, line_filter=line_filter, field_filter=field_filter)
                payload["rows"] = rows
                if name == "analyze" and args.get("frequency"):
                    try:
                        mtf_res = _native_analysis(
                            system, zmx_path,
                            NativeSettings(operation="fft_mtf", field=1, wavelength=line_idx + 1, grid=grid),
                        )
                        payload["fft_mtf"] = mtf_res.get("fft_mtf")
                    except Exception as exc:
                        payload["mtf_note"] = str(exc)
                return payload

            if name == "single_ray":
                field_deg = float(args.get("field_deg", lens.fields[0]))
                px = float(args.get("px", 0.0))
                py = float(args.get("py", 0.0))
                hy = _native_field_hy(lens, line_idx, field_deg)
                traced = zos_runner.trace_rays(system, [(px, py)], 0.0, hy, line_idx + 1)
                ray = traced[0] if traced else {}
                payload["single_ray"] = {
                    "field_deg": field_deg,
                    "wavelength_nm": lens.wavelengths[line_idx],
                    "px": px,
                    "py": py,
                    "arrived": "xy" in ray,
                    "xy_mm": ray.get("xy"),
                    "error": ray.get("error", 0),
                    "vignette": ray.get("vignette", 0),
                }
                return payload

            # Map remaining optical analysis tools to ZOSPy native analyses
            field_deg = args.get("field_deg")
            field_idx = 1
            if field_deg is not None and field_deg in lens.fields:
                field_idx = lens.fields.index(field_deg) + 1
            op_map = {
                "wavefront": "wavefront",
                "zernike": "zernike",
                "diffraction": "fft_psf",
                "aberrations": "ray_fan",
                "through_focus": "focus_mtf",
                "engineering": "fft_mtf",
            }
            op = op_map.get(name, "report")
            freq = float(args.get("frequency") or 50.0)
            native_res = _native_analysis(
                system,
                zmx_path,
                NativeSettings(
                    operation=op,
                    field=field_idx,
                    wavelength=line_idx + 1,
                    grid=grid,
                    frequency=freq if freq > 0 else 50.0,
                ),
            )
            payload["native_analysis"] = native_res
            return payload


def _attach_deltas(name: str, native_result: dict, zos_payload: dict) -> dict:
    if name in ("analyze", "standard_spot") and "rows" in zos_payload:
        native_map = _extract_native_spot_map(name, native_result)
        enriched = []
        max_abs_delta = None
        for row in zos_payload["rows"]:
            key = (int(row["line"]), float(row["field_deg"]))
            nat = native_map.get(key) or native_map.get((0, float(row["field_deg"])))
            n_rms = nat.get("rms_um") if nat else None
            z_rms = row.get("rms_um")
            delta_rms = (z_rms - n_rms) if (z_rms is not None and n_rms is not None) else None
            if delta_rms is not None:
                max_abs_delta = max(max_abs_delta or 0.0, abs(delta_rms))
            enriched.append({
                "wavelength_nm": row["wavelength_nm"],
                "field_deg": row["field_deg"],
                "native_rms_um": n_rms,
                "zemax_rms_um": z_rms,
                "delta_rms_um": delta_rms,
                "native_geo_um": nat.get("geo_um") if nat else None,
                "zemax_geo_um": row.get("geo_um"),
                "native_arrived": nat.get("arrived") if nat else None,
                "zemax_arrived": row.get("arrived"),
                "launched": row.get("launched"),
            })
        zos_payload["comparison_rows"] = enriched
        zos_payload["max_abs_delta_rms_um"] = max_abs_delta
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
    """按选定引擎执行计算：native / zemax / both。"""
    if engine == "native" or lens is None or name not in ZEMAX_CAPABLE_TOOLS:
        return native_executor()

    settings = zos_runner.load_engine_settings()

    if engine == "both":
        native_result = native_executor()
        try:
            zos_payload = _run_zemax_for_tool(name, args, lens, settings)
            zos_payload["engine"] = "both"
            _attach_deltas(name, native_result, zos_payload)
            if isinstance(native_result, dict):
                native_result["engine_comparison"] = zos_payload
        except Exception as exc:
            if isinstance(native_result, dict):
                native_result["engine_comparison"] = {
                    "engine": "both",
                    "status": "unavailable",
                    "tool": name,
                    "message": str(exc),
                    "environment": zos_runner.environment(),
                }
        return native_result

    if engine == "zemax":
        # Zemax 引擎模式：必须成功调用 OpticStudio；为保证前端二维/图表视图可正常渲染，
        # 先运行 Zemax 引擎拿到原生结果，再与基础显示结构融合并标记 engine="zemax"。
        zos_payload = _run_zemax_for_tool(name, args, lens, settings)
        zos_payload["engine"] = "zemax"
        native_result = native_executor()
        if isinstance(native_result, dict):
            _attach_deltas(name, native_result, zos_payload)
            # 在 analyze / standard_spot 中用 Zemax 计算的 RMS / GEO / 到达数覆盖主展示字段
            if name == "analyze" and "rows" in zos_payload:
                by_key = {(r["line"], float(r["field_deg"])): r for r in zos_payload["rows"]}
                for li, line_data in enumerate(native_result.get("lines") or []):
                    for f in line_data.get("fields") or []:
                        zr = by_key.get((li, float(f["field_deg"])))
                        if zr:
                            if zr["rms_um"] is not None:
                                f["rms_um"] = zr["rms_um"]
                            if zr["geo_um"] is not None:
                                f["geo_um"] = zr["geo_um"]
                            f["arrived"] = zr["arrived"]
                            f["launched"] = zr["launched"]
                            if zr.get("spots_mm"):
                                f["spots_mm"] = zr["spots_mm"]
            native_result["engine_comparison"] = zos_payload
        return native_result

    raise ValueError(f"不支持的计算引擎：{engine}")
