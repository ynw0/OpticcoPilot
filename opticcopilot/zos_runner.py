"""复核包的 Windows 入口。保持文件独立，只依赖标准库及 ZOSPy 2.2.0。"""

import argparse
import csv
import hashlib
import json
import math
import sys
from contextlib import contextmanager
from importlib.metadata import PackageNotFoundError, version
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory


def environment():
    try:
        package = version("zospy")
    except PackageNotFoundError:
        package = None
    return {"platform": sys.platform, "zospy": package, "connected": False}


@contextmanager
def connection(mode, instance=None):
    """外层调用方串行化 ZOSPy 单例。交互扩展不接管已有任务。"""
    info = environment()
    if sys.platform != "win32":
        raise RuntimeError(
            "ZOS-API 需要 Windows 和已授权的 OpticStudio。可先生成离线复核包。"
        )
    if info["zospy"] != "2.2.0":
        raise RuntimeError("请在运行服务的 Windows 环境安装 zospy==2.2.0。")
    if mode not in ("standalone", "extension") or (
        instance is not None and mode != "extension"
    ):
        raise ValueError("仅交互扩展可指定实例编号。")
    try:
        import zospy as zp
        from System import Exception as DotNetError
    except (ImportError, OSError) as exc:
        raise RuntimeError(f"无法加载 ZOSPy 或 .NET，{exc}") from exc

    try:
        zos = zp.ZOS.get_instance() or zp.ZOS()
        if zos.Application is not None:
            raise RuntimeError("当前进程已有 ZOS-API 连接，未接管该连接。")
        try:
            system = zos.connect(mode, instance_number=instance, message_logging=False)
            if not zos.Application.IsValidLicenseForAPI:
                raise RuntimeError("OpticStudio 许可不支持 ZOS-API。")
            info.update(
                connected=True,
                mode=mode,
                opticstudio=str(zos.version),
                license=str(zos.Application.LicenseStatus),
                system_mode=system.Mode,
            )
            if mode == "extension":
                info["instance"] = instance or 0
            yield system, info
        finally:
            zos.disconnect()
    except (OSError, ImportError, DotNetError, AttributeError) as exc:
        raise RuntimeError(f"ZOS-API {mode} 调用失败，{exc}") from exc


def trace_rays(system, pupil, hx, hy, wavelength):
    """ZOSPy 2.2 BatchRayTraceNormUnpol。结果按 1 起算的 rayNumber 对齐。"""
    from zospy.tools import BatchRayTraceNormUnpol

    count = len(pupil)
    px, py = zip(*pupil, strict=True)
    result = BatchRayTraceNormUnpol(
        hx=[hx] * count,
        hy=[hy] * count,
        px=list(px),
        py=list(py),
        wavelength=wavelength,
        surface=system.LDE.NumberOfSurfaces - 1,
    ).run(system, close_current=False)
    if result.error_message:
        raise RuntimeError(f"原生批量追迹失败，{result.error_message}")
    rays = []
    for row in result.data.itertuples(index=False):
        number = int(row.rayNumber)
        ray = {
            "number": number,
            "error": int(row.ErrorCode),
            "vignette": int(row.vignetteCode),
        }
        if not ray["error"] and not ray["vignette"]:
            if not math.isfinite(row.X) or not math.isfinite(row.Y):
                raise ValueError(f"原生第 {number} 条光线的像面交点无效。")
            ray["xy"] = [float(row.X), float(row.Y)]
        rays.append(ray)
    rays.sort(key=lambda item: item["number"])
    if [r["number"] for r in rays] != list(range(1, count + 1)):
        raise RuntimeError("批量光线结果编号有缺失、重复或越界。")
    for point, ray in zip(pupil, rays, strict=True):
        ray["pupil"] = point
    return rays


def spot_stats(points):
    if not points:
        return None
    cx, cy = [math.fsum(axis) / len(points) for axis in zip(*points, strict=True)]
    radii = [math.hypot(x - cx, y - cy) for x, y in points]
    return {
        "centroid": [cx, cy],
        "rms": math.sqrt(math.fsum(r * r for r in radii) / len(radii)),
        "maximum": max(radii),
    }


def _readback(system, ref):
    """按 ZOSPy 2.2 的 SystemData 和 ILensDataEditor 逐项回读。"""
    checks = []

    def check(key, expected, actual, tol=1e-8):
        if isinstance(expected, float):
            passed = math.isclose(actual, expected, rel_tol=0, abs_tol=tol)
            if not math.isfinite(actual):
                actual = str(actual)
        else:
            passed = actual == expected
        checks.append(
            {"key": key, "expected": expected, "actual": actual, "match": passed}
        )

    check("Mode", "Sequential", system.Mode)
    if system.Mode != "Sequential":
        return checks
    data, lde = system.SystemData, system.LDE
    fields, waves, surfaces = ref["fields"], ref["wavelengths"], ref["surfaces"]
    check("LensUnits", "Millimeters", str(data.Units.LensUnits))
    check("Configurations", 1, system.MCE.NumberOfConfigurations)
    check("Surfaces", len(surfaces) + 2, lde.NumberOfSurfaces)
    check("Fields", len(fields), data.Fields.NumberOfFields)
    check("Wavelengths", len(waves), data.Wavelengths.NumberOfWavelengths)
    if not all(item["match"] for item in checks):
        return checks
    check("ApertureType", "EntrancePupilDiameter", str(data.Aperture.ApertureType))
    check("EPD mm", ref["epd"], data.Aperture.ApertureValue)
    check("FieldType", "Angle", str(data.Fields.GetFieldType()))
    check("RayAiming", "Paraxial", str(data.RayAiming.RayAiming))
    check(
        "AdjustIndexToEnvironment",
        False,
        bool(data.Environment.AdjustIndexToEnvironment),
    )
    obj = lde.GetSurfaceAt(0)
    check("Infinite object", True, obj.Thickness >= 1e10)
    check("Object.Material", "AIR", (obj.Material or "AIR").upper())
    for i, angle in enumerate(fields, 1):
        field = data.Fields.GetField(i)
        check(f"F{i}.Y °", angle, field.Y)
        check(f"F{i}.Weight", ref["field_weights"][i - 1], field.Weight)
        for key in ("X", "VDX", "VDY", "VCX", "VCY", "VAN"):
            check(f"F{i}.{key}", 0.0, getattr(field, key))
    for i, nm in enumerate(waves, 1):
        wave = data.Wavelengths.GetWavelength(i)
        check(f"W{i} nm", nm, wave.Wavelength * 1000)
        check(f"W{i}.Weight", ref["wavelength_weights"][i - 1], wave.Weight)
        check(f"W{i}.Primary", i == ref["line"] + 1, bool(wave.IsPrimary))
    for i, spec in enumerate([*surfaces, None], 1):
        s = lde.GetSurfaceAt(i)
        name = f"S{i}" if spec else "Image"
        check(name + ".Type", "Standard", str(s.Type))
        check(
            name + ".Radius mm",
            (spec or {}).get("radius") or 0.0,
            0.0 if math.isinf(s.Radius) else s.Radius,
        )
        check(name + ".Conic", spec["conic"] if spec else 0.0, s.Conic)
        tilt = s.TiltDecenterData
        for side in ("BeforeSurface", "AfterSurface"):
            for key in ("DecenterX", "DecenterY", "TiltX", "TiltY", "TiltZ"):
                check(f"{name}.{side}{key}", 0.0, getattr(tilt, side + key))
        if not spec:
            continue
        check(name + ".Thickness mm", spec["gap"], s.Thickness)
        check(name + ".Stop", spec["stop"], bool(s.IsStop))
        check(name + ".SemiDiameter mm", spec["clear"], s.SemiDiameter)
        aperture = s.ApertureData
        check(name + ".Aperture", "CircularAperture", str(aperture.CurrentType))
        if str(aperture.CurrentType) == "CircularAperture":
            circle = aperture.CurrentTypeSettings
            check(name + ".Outer mm", spec["clear"], circle.MaximumRadius)
            for key in ("MinimumRadius", "ApertureXDecenter", "ApertureYDecenter"):
                check(name + "." + key, 0.0, getattr(circle, key))
        check(name + ".Material", spec["material"], (s.Material or "AIR").upper())
        if spec["material"] != "AIR" and checks[-1]["match"]:
            count, indices = lde.GetIndex(i, len(waves))
            indices = list(indices) if indices is not None else []
            check(name + ".IndexCount", len(waves), count)
            check(name + ".IndexValues", len(waves), len(indices))
            for j, n in enumerate(indices[: len(waves)]):
                check(f"{name}.n(W{j + 1})", spec["indices"][j], float(n), 1e-7)
    return checks


def _paired(ref, system):
    out = StringIO()
    csv_out = csv.writer(out)
    csv_out.writerow(
        [
            "field_deg",
            "wave_nm",
            "ray",
            "px",
            "py",
            "local_x_mm",
            "local_y_mm",
            "native_error",
            "native_vignette",
            "native_x_mm",
            "native_y_mm",
            "distance_um",
        ]
    )
    rows = []
    for case in ref["cases"]:
        line, angle = case["line"], case["field_deg"]
        wave = ref["wavelengths"][line]
        try:
            rays = trace_rays(system, ref["pupil"], 0.0, case["hy"], line + 1)
        except (ValueError, RuntimeError) as exc:
            raise RuntimeError(f"视场 {angle:g}°、波长 {wave:g} nm，{exc}") from exc
        left, right, distances = [], [], []
        arrived = 0
        for local, ray in zip(case["xy_mm"], rays, strict=True):
            native = ray.get("xy")
            arrived += native is not None
            distance = None
            if local is not None and native is not None:
                left.append(local)
                right.append(native)
                distance = math.dist(local, native) * 1000
                distances.append(distance)
            csv_out.writerow(
                [
                    angle,
                    wave,
                    ray["number"],
                    *ray["pupil"],
                    *(local or ["", ""]),
                    ray["error"],
                    ray["vignette"],
                    *(native or ["", ""]),
                    distance,
                ]
            )
        common = len(left)
        rows.append(
            {
                "field_deg": angle,
                "wavelength_nm": wave,
                "launched": len(rays),
                "local_arrived": sum(x is not None for x in case["xy_mm"]),
                "native_arrived": arrived,
                "common": common,
                "native_errors": sum(bool(r["error"]) for r in rays),
                "native_vignetted": sum(bool(r["vignette"]) for r in rays),
                "local_common_rms_um": spot_stats(left)["rms"] * 1000
                if common
                else None,
                "native_common_rms_um": spot_stats(right)["rms"] * 1000
                if common
                else None,
                "max_distance_um": max(distances, default=None),
            }
        )
    return rows, out.getvalue().encode("utf-8-sig")


def load_system(system, path):
    system.load(path, saveifneeded=False)
    if Path(system.SystemFile) != path:
        raise RuntimeError(f"OpticStudio 未载入 {path.name}。")


def run(ref, zmx, mode, instance=None):
    if hashlib.sha256(zmx).hexdigest() != ref["zmx_sha256"]:
        raise ValueError("design.zmx 与生成复核包时的文件不一致，请重新生成。")
    files = {}
    with TemporaryDirectory() as tmp, connection(mode, instance) as (system, info):
        folder = Path(tmp).resolve()
        saved = folder / "design.zos"
        result = {
            "connection": info,
            "state": "mismatch",
            "checks": [],
            "comparisons": [],
        }
        if mode == "standalone":
            path = folder / "design.zmx"
            path.write_bytes(zmx)
            load_system(system, path)

        def verify(stage):
            checks = _readback(system, ref)
            result["checks"].append({"stage": stage, "items": checks})
            return all(item["match"] for item in checks)

        if not verify("zmx" if mode == "standalone" else "extension"):
            return result, files
        if mode == "standalone":
            system.save_as(saved)
            if (
                Path(system.SystemFile) != saved
                or not saved.is_file()
                or not saved.stat().st_size
            ):
                raise RuntimeError("OpticStudio 未保存可回读的 .zos 文件。")
            system.new(saveifneeded=False)
            load_system(system, saved)
            if not verify("zos"):
                return result, files
        rows, paired = _paired(ref, system)
        if mode == "extension" and not verify("extension_after"):
            return result, files
        complete = all(
            r["common"]
            and not r["native_errors"]
            and r["local_arrived"] == r["native_arrived"] == r["common"]
            for r in rows
        )
        result.update(state="compared" if complete else "incomplete", comparisons=rows)
        files["paired.csv"] = paired
        if mode == "standalone":
            files["design.zos"] = saved.read_bytes()
    return result, files


def main():
    parser = argparse.ArgumentParser(
        description="在已授权的 Windows OpticStudio 主机复核当前目录的 design.zmx。"
    )
    parser.add_argument(
        "--extension",
        type=int,
        metavar="INSTANCE",
        help="只读连接已开启交互扩展的实例，默认实例填 0",
    )
    parser.add_argument(
        "--out", type=Path, default=Path("result"), help="新建的结果目录"
    )
    args = parser.parse_args()
    if args.extension is not None and args.extension < 0:
        parser.error("交互扩展实例编号不能为负数。")
    if args.out.exists():
        parser.error("结果目录已存在，请指定新的 --out 目录。")
    reference = Path("reference.json").read_bytes()
    ref = json.loads(reference)
    mode = "extension" if args.extension is not None else "standalone"
    report, files = run(ref, Path("design.zmx").read_bytes(), mode, args.extension)
    args.out.mkdir()
    report.update(
        reference_sha256=hashlib.sha256(reference).hexdigest(),
        name=ref["name"],
        zmx_sha256=ref["zmx_sha256"],
        rings=ref["rings"],
    )
    (args.out / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2),
        encoding="utf-8",
    )
    for key, content in files.items():
        (args.out / key).write_bytes(content)
    print(report["state"], args.out)
    return 0 if report["state"] == "compared" else 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, RuntimeError, OSError) as exc:
        sys.exit(str(exc))
