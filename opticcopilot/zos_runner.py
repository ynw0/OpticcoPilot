"""复核包的 Windows 入口。保持文件独立，只依赖标准库及 ZOSPy 2.2.0。"""

import argparse
import csv
import hashlib
import json
import math
import os
import sys
from contextlib import contextmanager
from importlib.metadata import PackageNotFoundError, version
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory


_LOADED_OPTICSTUDIO_DIR = None


def _engine_config_path():
    custom = os.environ.get("OPTICCOPILOT_ENGINE_CONFIG", "").strip()
    if custom:
        return Path(custom)
    return Path.home() / ".opticcopilot" / "engine_settings.json"


def normalize_opticstudio_dir(raw):
    text = (raw or "").strip().strip('"').strip("'")
    if not text:
        return ""
    if text.lower().endswith(".exe"):
        return str(Path(text).parent)
    return text


def load_engine_settings():
    defaults = {
        "zemax_dir": normalize_opticstudio_dir(os.environ.get("OPTICCOPILOT_ZEMAX_DIR", "")),
        "default_engine": "native",
        "zos_mode": "standalone",
        "zos_instance": 0,
    }
    cfg = _engine_config_path()
    if not cfg.is_file():
        return defaults
    try:
        stored = json.loads(cfg.read_text("utf-8"))
        if not isinstance(stored, dict):
            return defaults
    except (OSError, ValueError):
        return defaults
    zemax_dir = normalize_opticstudio_dir(stored.get("zemax_dir", defaults["zemax_dir"]))
    default_engine = stored.get("default_engine", "native")
    if default_engine not in ("native", "zemax", "both"):
        default_engine = "native"
    zos_mode = stored.get("zos_mode", "standalone")
    if zos_mode not in ("standalone", "extension"):
        zos_mode = "standalone"
    try:
        zos_instance = max(0, int(stored.get("zos_instance", 0)))
    except (TypeError, ValueError):
        zos_instance = 0
    return {
        "zemax_dir": zemax_dir,
        "default_engine": default_engine,
        "zos_mode": zos_mode,
        "zos_instance": zos_instance,
    }


def save_engine_settings(data):
    current = load_engine_settings()
    if "zemax_dir" in data:
        current["zemax_dir"] = normalize_opticstudio_dir(data.get("zemax_dir"))
    if "default_engine" in data:
        if data["default_engine"] not in ("native", "zemax", "both"):
            raise ValueError("默认计算引擎仅支持 native、zemax 或 both。")
        current["default_engine"] = data["default_engine"]
    if "zos_mode" in data:
        if data["zos_mode"] not in ("standalone", "extension"):
            raise ValueError("ZOS-API 连接模式仅支持 standalone 或 extension。")
        current["zos_mode"] = data["zos_mode"]
    if "zos_instance" in data and data["zos_instance"] is not None:
        inst = int(data["zos_instance"])
        if inst < 0:
            raise ValueError("实例编号不能为负数。")
        current["zos_instance"] = inst
    cfg = _engine_config_path()
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    return current


def environment(opticstudio_directory=None):
    try:
        package = version("zospy")
    except PackageNotFoundError:
        package = None
    settings = load_engine_settings()
    target_dir = (
        normalize_opticstudio_dir(opticstudio_directory)
        if opticstudio_directory is not None
        else settings["zemax_dir"]
    )
    dir_exists = bool(target_dir) and Path(target_dir).is_dir()
    dll_found = dir_exists and (
        (Path(target_dir) / "ZOSAPI.dll").is_file()
        or (Path(target_dir) / "OpticStudio.exe").is_file()
    )
    restart_required = (
        _LOADED_OPTICSTUDIO_DIR is not None
        and target_dir != _LOADED_OPTICSTUDIO_DIR
    )
    return {
        "platform": sys.platform,
        "zospy": package,
        "connected": False,
        "zemax_dir": target_dir,
        "zemax_dir_exists": dir_exists,
        "zemax_dll_found": dll_found,
        "loaded_dir": _LOADED_OPTICSTUDIO_DIR,
        "restart_required": restart_required,
        "ready": sys.platform == "win32" and package is not None,
    }


@contextmanager
def connection(mode, instance=None, opticstudio_directory=None):
    """外层调用方串行化 ZOSPy 单例。交互扩展不接管已有任务。"""
    global _LOADED_OPTICSTUDIO_DIR
    info = environment(opticstudio_directory)
    target_dir = info["zemax_dir"]
    if sys.platform != "win32":
        raise RuntimeError(
            "ZOS-API 需要 Windows 和已授权的 OpticStudio。请在 Windows 环境运行，或在「设置 → 计算引擎」生成离线复核包。"
        )
    if not info["zospy"]:
        raise RuntimeError('请在运行服务的 Windows 环境安装 ZOSPy（pip install ".[zemax]"）。')
    if target_dir and not Path(target_dir).is_dir():
        raise RuntimeError(f"配置的 Zemax 安装目录不存在：{target_dir}")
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
        existing = zp.ZOS.get_instance()
        if existing is not None:
            if _LOADED_OPTICSTUDIO_DIR is not None and target_dir != _LOADED_OPTICSTUDIO_DIR:
                raise RuntimeError(
                    "已加载的 OpticStudio 目录已变更，请重启 OpticcoPilot 服务后再使用新目录。"
                )
            zos = existing
        else:
            zos = zp.ZOS(opticstudio_directory=target_dir) if target_dir else zp.ZOS()
            _LOADED_OPTICSTUDIO_DIR = target_dir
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


def zemax_normalized_fields(points, mode="Radial"):
    """ZMX 评价表、本机分析和独立复核包共用同一视场归一化。"""
    if mode == "Radial":
        sx = sy = max(math.hypot(x, y) for x, y in points)
    elif mode == "Rectangular":
        sx = max(abs(x) for x, _ in points)
        sy = max(abs(y) for _, y in points)
    else:
        raise ValueError(f"不支持的 OpticStudio 视场归一化方式 {mode}。")
    return [[x/sx if sx else 0., y/sy if sy else 0.] for x, y in points]


def native_field_coords(system, count):
    fields = system.SystemData.Fields
    if fields.NumberOfFields != count:
        raise ValueError("OpticStudio 视场数与当前镜头不一致，无法按场号追迹。")
    points = []
    for number in range(1, count + 1):
        field = fields.GetField(number)
        if field.Ignore:
            raise ValueError(f"OpticStudio 已忽略 F{number}，请先核对视场表。")
        points.append((field.X, field.Y))
    return zemax_normalized_fields(points, str(fields.Normalization))


def trace_rays(system, pupil, hx, hy, wavelength, surface=None):
    """ZOSPy 2.2 BatchRayTraceNormUnpol。结果按 1 起算的 rayNumber 对齐。"""
    from zospy.tools import BatchRayTraceNormUnpol

    count = len(pupil)
    px, py = zip(*pupil, strict=True)
    target = system.LDE.NumberOfSurfaces - 1 if surface is None else int(surface)
    result = BatchRayTraceNormUnpol(
        hx=[hx] * count,
        hy=[hy] * count,
        px=list(px),
        py=list(py),
        wavelength=wavelength,
        surface=target,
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


def trace_polarized_ray(system, hx, hy, px, py, jx, jy, x_phase_deg, y_phase_deg, wavelength):
    """SingleRayNormPolFull 返回像面方向、三维复电场和强度。渐晕码由几何追迹取得。"""
    import zospy as zp

    tool = system.Tools.OpenBatchRayTrace()
    if tool is None:
        raise RuntimeError("OpticStudio 无法打开偏振光线追迹工具。")
    try:
        # 按 Jones 振幅和相位发射，不另指定逐光线的 Ex/Ey/Ez 复分量。
        result = tool.SingleRayNormPolFull(
            zp.constants.Tools.RayTrace.RaysType.Real,
            abs(jx), abs(jy), x_phase_deg + (180 if jx < 0 else 0), y_phase_deg + (180 if jy < 0 else 0),
            system.LDE.NumberOfSurfaces - 1, wavelength, hx, hy, px, py,
            0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
        )
    finally:
        tool.Close()
    ok, err, x, y, _, l, m, n, exr, exi, eyr, eyi, ezr, ezi, intensity = result
    if err:
        return {"arrived": False, "error": int(err)}
    if not ok or not all(math.isfinite(v) for v in result[2:]) or intensity < 0:
        raise RuntimeError("ZOS-API 偏振光线追迹未返回有效的像面数据。")
    return {
        "arrived": True, "error": 0, "xy_mm": [x, y], "lmn": [l, m, n],
        "intensity": intensity, "ex": [exr, exi], "ey": [eyr, eyi], "ez": [ezr, ezi],
    }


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


_FIELD_ZERO = ("VDX", "VDY", "VCX", "VCY", "VAN")
_ALIGNMENT = tuple(
    side + key
    for side in ("BeforeSurface", "AfterSurface")
    for key in ("DecenterX", "DecenterY", "TiltX", "TiltY", "TiltZ")
)
# ZOS-API LDE Par1–Par8 按面型解释，列号不能由幂次单独决定。
SURFACE_PARAMETERS = {
    "EvenAspheric": tuple(f"a{n}" for n in range(2, 17, 2)),
    "OddAsphere": tuple(f"a{n}" for n in range(1, 9)),
    "Toroidal": ("radius_x", "a2", "a4", "a6", "a8", "a10", "a12", "a14"),
}
# 单独列出本地能编辑的普通非球面项。其余列也须核对为零。
ASPHERE_TERMS = ("a3", "a4", "a5", "a6", "a7", "a8", "a10")


def parameter_label(key):
    return "RadiusOfRotation mm" if key == "radius_x" else f"{key.upper()} mm^{1-int(key[1:])}"


def _parameter_cell(surface, key):
    from zospy import constants

    column = SURFACE_PARAMETERS[str(surface.Type)].index(key) + 1
    return surface.GetSurfaceCell(getattr(constants.Editors.LDE.SurfaceColumn, f"Par{column}"))


def expected_readback(ref):
    """同一套预期值用于原生对照和回传报告复核。不能从外部文件采信预期值或判定。"""
    waves, fields, surfaces = ref["wavelengths"], ref["fields"], ref["surfaces"]
    expected = {
        "Mode": "Sequential",
        "LensUnits": "Millimeters",
        "Configurations": 1,
        "Surfaces": len(surfaces) + 2,
        "Fields": len(fields),
        "Wavelengths": len(waves),
        "ApertureType": "EntrancePupilDiameter",
        "EPD mm": ref["epd"],
        "FieldType": {"angle": "Angle", "object_height": "ObjectHeight",
                      "paraxial_image_height": "ParaxialImageHeight",
                      "real_image_height": "RealImageHeight"}[ref.get("field_type", "angle")],
        "RayAiming": "Paraxial",
        "AdjustIndexToEnvironment": False,
        "Object.Material": "AIR",
    }
    if ref.get("object_distance_mm") is None:
        expected["Infinite object"] = True
    else:
        expected["Object.Thickness mm"] = ref["object_distance_mm"]
    if "optimization" in ref:
        # 原生 DLS 副本写入的 MFE 光线操作数采用径向 Hx、Hy。
        expected["FieldNormalization"] = "Radial"
    unit = "°" if expected["FieldType"] == "Angle" else "mm"
    for i, y in enumerate(fields, 1):
        expected[f"F{i}.Ignore"] = False
        expected[f"F{i}.X {unit}"] = ref["fields_x"][i-1]
        expected[f"F{i}.Y {unit}"] = y
        expected[f"F{i}.Weight"] = ref["field_weights"][i - 1]
        expected.update({f"F{i}.{key}": 0.0 for key in _FIELD_ZERO})
    for i, nm in enumerate(waves, 1):
        expected[f"W{i} nm"] = nm
        expected[f"W{i}.Weight"] = ref["wavelength_weights"][i - 1]
        expected[f"W{i}.Primary"] = i == ref["line"] + 1
    for i, s in enumerate([*surfaces, None], 1):
        prefix = f"S{i}." if s else "Image."
        expected[prefix + "Type"] = (s or {}).get("type", "Standard")
        if s:
            expected[prefix + "Coating"] = s["coating"]
            if s["type"] == "Toroidal":
                expected[prefix + "Extrapolate"] = 0
                expected[prefix + "ZernikeTerms"] = 0
            for key, coefficient in s.get("parameters", {}).items():
                expected[prefix + parameter_label(key)] = coefficient
        if s and "q" in s:
            expected[prefix + "QType"] = s["q_type"]
            expected[prefix + "NumberOfTerms"] = len(s["q"])
            expected[prefix + "NormRadius mm"] = s["norm_radius"]
            for j, coefficient in enumerate(s["q"]):
                expected[f"{prefix}Q{j} mm"] = float(coefficient)
        expected[prefix + "Radius mm"] = (s or {}).get("radius") or 0.0
        expected[prefix + "Conic"] = float(s["conic"]) if s else 0.0
        expected.update({prefix + k: 0.0 for k in _ALIGNMENT})
        if s is None:
            continue
        expected[prefix + "Thickness mm"] = s["gap"]
        expected[prefix + "Stop"] = s["stop"]
        expected[prefix + "SemiDiameter mm"] = s["clear"]
        expected[prefix + "Aperture"] = s["aperture"]
        expected.update({prefix + k: v for k, v in s["aperture_settings"].items()})
        expected[prefix + "Material"] = s["material"]
        if s["material"] != "AIR":
            expected[prefix + "IndexCount"] = expected[prefix + "IndexValues"] = len(
                waves
            )
            for j, n in enumerate(s["indices"], 1):
                expected[f"{prefix}n(W{j})"] = n
    return expected


def matches(key, expected, actual):
    if isinstance(expected, float):
        if " mm^" in key or ".Q" in key or key.endswith(".RadiusOfRotation mm"):
            return type(actual) in (float, int) and math.isclose(actual, expected, rel_tol=1e-9)
        tol = 1e-7 if ".n(W" in key else 1e-8
        return type(actual) in (float, int) and math.isclose(
            actual, expected, rel_tol=0, abs_tol=tol
        )
    return type(actual) is type(expected) and actual == expected


def _read_surface_indices(lde, surface: int, count: int) -> tuple[int, list[float]]:
    """按 ZOS-API ILensDataEditor.GetIndex(Int32, Int32, Double[]) 签名读取各谱线折射率。"""
    try:
        from System import Array, Double
    except ImportError:
        buf = [0.0] * count
    else:
        buf = Array[Double](count)
    result = lde.GetIndex(surface, count, buf)
    if isinstance(result, tuple):
        size, values = result
        indices = list(values) if values is not None else list(buf)
    else:
        size, indices = result, list(buf)
    return int(size), [float(v) for v in indices]


def _readback(system, ref):
    """按 ZOSPy 2.2 的 SystemData 和 ILensDataEditor 逐项回读。"""
    checks = []
    expected = expected_readback(ref)

    def check(key, actual):
        if isinstance(actual, float) and not math.isfinite(actual):
            actual = str(actual)
        ok = matches(key, expected[key], actual)
        checks.append(
            {"key": key, "expected": expected[key], "actual": actual, "match": ok}
        )
        return ok

    if not check("Mode", system.Mode):
        return checks
    data, lde = system.SystemData, system.LDE
    check("LensUnits", str(data.Units.LensUnits))
    check("Configurations", system.MCE.NumberOfConfigurations)
    check("Surfaces", lde.NumberOfSurfaces)
    check("Fields", data.Fields.NumberOfFields)
    check("Wavelengths", data.Wavelengths.NumberOfWavelengths)
    if not all(row["match"] for row in checks):
        return checks
    check("ApertureType", str(data.Aperture.ApertureType))
    check("EPD mm", data.Aperture.ApertureValue)
    check("FieldType", str(data.Fields.GetFieldType()))
    if "FieldNormalization" in expected:
        check("FieldNormalization", str(data.Fields.Normalization))
    check("RayAiming", str(data.RayAiming.RayAiming))
    check("AdjustIndexToEnvironment", bool(data.Environment.AdjustIndexToEnvironment))
    obj = lde.GetSurfaceAt(0)
    if "Infinite object" in expected:
        check("Infinite object", obj.Thickness >= 1e10)
    else:
        check("Object.Thickness mm", obj.Thickness)
    check("Object.Material", (obj.Material or "AIR").upper())
    unit = "°" if expected["FieldType"] == "Angle" else "mm"
    for i in range(1, expected["Fields"] + 1):
        field = data.Fields.GetField(i)
        check(f"F{i}.Ignore", bool(field.Ignore))
        check(f"F{i}.X {unit}", field.X)
        check(f"F{i}.Y {unit}", field.Y)
        check(f"F{i}.Weight", field.Weight)
        for key in _FIELD_ZERO:
            check(f"F{i}.{key}", getattr(field, key))
    count = expected["Wavelengths"]
    for i in range(1, count + 1):
        wave = data.Wavelengths.GetWavelength(i)
        check(f"W{i} nm", wave.Wavelength * 1000)
        check(f"W{i}.Weight", wave.Weight)
        check(f"W{i}.Primary", bool(wave.IsPrimary))
    for i in range(1, lde.NumberOfSurfaces):
        s = lde.GetSurfaceAt(i)
        image = i == lde.NumberOfSurfaces - 1
        name = "Image." if image else f"S{i}."
        same_type = check(name + "Type", str(s.Type))
        if name + "Coating" in expected:
            check(name + "Coating", (s.Coating or "").upper())
        if same_type and name + "QType" in expected:
            q = s.SurfaceData
            check(name + "QType", {0: "Qbfs", 1: "Qcon"}.get(int(q.QType), str(q.QType)))
            check(name + "NormRadius mm", float(q.NormRadius))
            term_count = int(q.NumberOfTerms)
            if check(name + "NumberOfTerms", term_count):
                for n in range(term_count):
                    check(f"{name}Q{n} mm", float(q.GetAn(n)))
        if same_type and name + "ZernikeTerms" in expected:
            check(name + "Extrapolate", int(s.SurfaceData.Extrapolate))
            check(name + "ZernikeTerms", int(s.SurfaceData.NumberOfTerms))
        check(name + "Radius mm", 0.0 if math.isinf(s.Radius) else s.Radius)
        check(name + "Conic", s.Conic)
        tilt = s.TiltDecenterData
        for key in _ALIGNMENT:
            check(name + key, getattr(tilt, key))
        if image:
            continue
        reference = ref["surfaces"][i-1]
        if same_type:
            for key in reference.get("parameters", {}):
                check(name + parameter_label(key), float(_parameter_cell(s, key).DoubleValue))
        check(name + "Thickness mm", s.Thickness)
        check(name + "Stop", bool(s.IsStop))
        check(name + "SemiDiameter mm", s.SemiDiameter)
        aperture = s.ApertureData
        if check(name + "Aperture", str(aperture.CurrentType)) and reference["aperture_settings"]:
            settings = aperture.CurrentTypeSettings
            for key in reference["aperture_settings"]:
                attr = "MaximumRadius" if key == "Outer mm" else key
                check(name + key, getattr(settings, attr))
        material = (s.Material or "AIR").upper()
        if check(name + "Material", material) and material != "AIR":
            size, indices = _read_surface_indices(lde, i, count)
            check(name + "IndexCount", size)
            check(name + "IndexValues", len(indices))
            for j, n in enumerate(indices[:count], 1):
                check(f"{name}n(W{j})", float(n))
    return checks


def field_label(case):
    return f"F{case['field_number']} ({case['field_x']:g}, {case['field_deg']:g}){case['field_unit']}"


_FIELD_KEYS = ("field_number", "field_type", "field_x", "field_deg", "field_unit")
_FIELD_COLUMNS = ("field_number", "field_type", "field_x", "field_y", "field_unit")
_CASE_KEYS = ("line", "field_number", "field_x", "field_deg")


def _case_rays(ref, system, case, hx, hy):
    line = case["line"]
    try:
        return trace_rays(system, ref["pupil"], hx, hy, line + 1)
    except (ValueError, RuntimeError) as exc:
        wave = ref["wavelengths"][line]
        raise RuntimeError(f"{field_label(case)}、波长 {wave:g} nm，{exc}") from exc


def _native_spots(ref, system):
    coords = native_field_coords(system, len(ref["fields"]))
    samples = []
    for case in ref["cases"]:
        rays = _case_rays(ref, system, case, *coords[case["field_number"] - 1])
        for ray in rays:
            # 编号从 1 开始，指向 reference.json 内唯一一份有序瞳坐标。
            del ray["pupil"]
        samples.append(rays)
    return samples


def _spot_values(rays, count, label):
    if len(rays) != count:
        raise ValueError(f"{label} 缺少光线或有多余记录，预期 {count} 条。")
    points = []
    for i, ray in enumerate(rays, 1):
        if ray["number"] != i:
            raise ValueError(f"{label} 第 {i} 条光线编号不符。")
        xy = ray.get("xy")
        if (xy is None) != bool(ray["error"] or ray["vignette"]):
            raise ValueError(f"{label} 第 {i} 条光线的交点与错误码、渐晕码不符。")
        points.append(xy)
    return points


def _spot_change(row, prefix, before, after, limit, increase, issues, label):
    rms = [
        spot_stats([p for p in points if p is not None])["rms"] * 1000
        for points in (before, after)
    ]
    delta = rms[1] - rms[0]
    row[prefix + "_before_um"], row[prefix + "_after_um"] = rms
    row[prefix + "_delta_um"] = delta
    if delta > 0:
        row["increased"].append(prefix)
    if limit is not None and rms[1] > limit:
        issues.append(f"{label} RMS 半径 {rms[1]:.8g} μm 超过上限 {limit:g} μm。")
    if increase is not None and delta > increase:
        issues.append(
            f"{label} RMS 增加 {delta:.8g} μm，超过允许增量 {increase:g} μm。"
        )


def spot_check(ref, cases, local_after=None):
    """独立实例与工作台共用。只在各次追迹到达的瞳点完全相同时比较 RMS。"""
    job = ref["optimization"]
    increase = job["max_rms_increase_um"]
    count = len(ref["pupil"])
    if len(cases) != len(ref["cases"]):
        raise ValueError("原生 DLS 追迹工况数与参考不一致。")
    rows, issues = [], []
    for i, (case, sample) in enumerate(zip(ref["cases"], cases, strict=True)):
        line = case["line"]
        wave = ref["wavelengths"][line]
        label = f"{field_label(case)} / {wave:g} nm"
        if any(sample[key] != case[key] for key in _CASE_KEYS):
            raise ValueError(f"原生 DLS 第 {i + 1} 个工况应为 {label}。")
        before = _spot_values(sample["before"], count, label + " 原生优化前")
        after = _spot_values(sample["after"], count, label + " 原生优化后")
        groups = {
            "local_before": case["xy_mm"],
            "native_before": before,
            "native_after": after,
        }
        if local_after is not None:
            groups["local_after"] = local_after[i]["xy_mm"]
        arrived = {
            k: sum(p is not None for p in points) for k, points in groups.items()
        }
        common = sum(
            all(p is not None for p in group)
            for group in zip(*groups.values(), strict=True)
        )
        errors = sum(
            bool(r["error"]) for stage in ("before", "after") for r in sample[stage]
        )
        limit = job["rms_limits_um"][case["field_number"] - 1]
        row = {
            **{key: case[key] for key in _FIELD_KEYS},
            "wavelength_nm": wave,
            "launched": count,
            "common": common,
            "arrived": arrived,
            "native_errors": errors,
            "rms_limit_um": limit,
            "increased": [],
        }
        rows.append(row)
        if errors:
            issues.append(f"{label} 原生追迹有 {errors} 条光线报错。")
        if not common or any(n != common for n in arrived.values()):
            issues.append(f"{label} 没有共同光线或到达的瞳点集合不同，不能比较 RMS。")
            continue
        if errors:
            continue
        if common / count < job["min_ray_fraction"]:
            issues.append(f"{label} 通光比例 {common}/{count} 低于要求。")
        _spot_change(
            row, "native", before, after, limit, increase, issues, label + " 原生"
        )
        if local_after is not None:
            _spot_change(
                row,
                "local",
                groups["local_before"],
                groups["local_after"],
                limit,
                increase,
                issues,
                label + " 本地",
            )
        for stage in ("before", "after"):
            if "local_" + stage in groups:
                row["max_distance_" + stage + "_um"] = 1000 * max(
                    math.dist(a, b)
                    for a, b in zip(
                        groups["local_" + stage], groups["native_" + stage], strict=True
                    )
                    if a is not None
                )
    return {
        "rings": ref["rings"],
        "max_rms_increase_um": increase,
        "rows": rows,
        "issues": issues,
    }


def _spot_csv(ref, cases):
    out = StringIO()
    writer = csv.writer(out)
    writer.writerow(
        [
            *_FIELD_COLUMNS,
            "wave_nm",
            "ray",
            "px",
            "py",
            "before_error",
            "before_vignette",
            "before_x_mm",
            "before_y_mm",
            "after_error",
            "after_vignette",
            "after_x_mm",
            "after_y_mm",
        ]
    )
    for field, case in zip(ref["cases"], cases, strict=True):
        wave = ref["wavelengths"][case["line"]]
        for pupil, a, b in zip(
            ref["pupil"], case["before"], case["after"], strict=True
        ):
            writer.writerow(
                [
                    *(field[key] for key in _FIELD_KEYS),
                    wave,
                    a["number"],
                    *pupil,
                    a["error"],
                    a["vignette"],
                    *a.get("xy", ["", ""]),
                    b["error"],
                    b["vignette"],
                    *b.get("xy", ["", ""]),
                ]
            )
    return out.getvalue().encode("utf-8-sig")


def _paired(ref, system):
    coords = native_field_coords(system, len(ref["fields"]))
    out = StringIO()
    csv_out = csv.writer(out)
    csv_out.writerow(
        [
            *_FIELD_COLUMNS,
            "local_hx", "local_hy", "native_hx", "native_hy",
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
        line = case["line"]
        wave = ref["wavelengths"][line]
        hx, hy = coords[case["field_number"] - 1]
        rays = _case_rays(ref, system, case, hx, hy)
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
                    *(case[key] for key in _FIELD_KEYS),
                    case["hx"], case["hy"], hx, hy,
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
                **{key: case[key] for key in _FIELD_KEYS},
                "local_hx": case["hx"], "local_hy": case["hy"],
                "native_hx": hx, "native_hy": hy,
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


VARIABLES = {
    "gap": ("ThicknessCell", "Thickness mm"),
    "radius": ("RadiusCell", "Radius mm"),
    "conic": ("ConicCell", "Conic"),
    **{key: (None, parameter_label(key)) for key in (*ASPHERE_TERMS, *SURFACE_PARAMETERS["Toroidal"])},
    **{f"q{n}": (n, f"Q{n} mm") for n in range(8)},
}


def _mfe_row(row, expected, i, *, write=False):
    import zospy as zp

    enums = zp.constants.Editors.MFE
    code = expected["code"]
    if write and not row.ChangeType(getattr(enums.MeritOperandType, code)):
        raise RuntimeError(f"无法创建 MFE 第 {i} 行 {code}。")
    if str(row.Type) != code or not row.IsActive:
        raise ValueError(f"MFE 第 {i} 行预期 {code}，读取到 {row.Type} 或行未启用。")
    for n, value in enumerate(expected["parameters"], 1):
        key = f"Param{n}"
        cell = row.GetOperandCell(getattr(enums.MeritColumn, key))
        if not cell.IsActive:
            if value:
                raise ValueError(f"MFE 第 {i} 行 {code} 未启用 {key}，需要 {value}。")
            continue
        kind = str(cell.DataType)
        if kind not in ("Integer", "Double") or (
            kind == "Integer" and not float(value).is_integer()
        ):
            raise ValueError(f"MFE 第 {i} 行 {code} 不支持 {key} 的类型 {kind}。")
        attr = kind + "Value"
        if write:
            setattr(cell, attr, int(value) if kind == "Integer" else float(value))
        actual = getattr(cell, attr)
        if not math.isclose(value, actual, rel_tol=1e-10, abs_tol=1e-12):
            raise ValueError(
                f"MFE 第 {i} 行 {code} {key} 预期 {value}，读取到 {actual}。"
            )
    for attr in ("Target", "Weight"):
        value = expected[attr.lower()]
        if write:
            setattr(row, attr, value)
        actual = getattr(row, attr)
        if not math.isclose(actual, value, rel_tol=1e-10):
            raise ValueError(
                f"MFE 第 {i} 行 {code} {attr} 预期 {value}，读取到 {actual}。"
            )


def _mfe(system, job, *, write=False):
    mfe = system.MFE
    if write:
        # 仅对本次导入、尚无评价行的独立副本执行写入。保留编辑器初始空行的位置。
        if mfe.NumberOfOperands and (
            mfe.NumberOfOperands != 1 or str(mfe.GetOperandAt(1).Type) != "BLNK"
        ):
            raise ValueError("临时 ZMX 已有评价函数，停止写入。")
        for i, expected in enumerate(job["rows"], 1):
            row = mfe.AddOperand() if i > mfe.NumberOfOperands else mfe.GetOperandAt(i)
            _mfe_row(row, expected, i, write=True)
    if mfe.NumberOfOperands != len(job["rows"]):
        raise ValueError("MFE 回读的操作数数量与任务不符。")
    for var in job["variables"]:
        face, param = var["surface"], var["parameter"]
        surface = system.LDE.GetSurfaceAt(face)
        column = VARIABLES[param][0]
        if column is None:
            cell = _parameter_cell(surface, param)
        elif isinstance(column, int):
            cell = surface.SurfaceData.AnCell(column)
        else:
            cell = getattr(surface, column)
        if write and str(cell.Solve) != "Variable" and not cell.MakeSolveVariable():
            raise RuntimeError(f"无法将 S{face}.{param} 设为变量。")
        if str(cell.Solve) != "Variable":
            raise ValueError(f"回读的 S{face}.{param} 不是变量。")
    merit = float(mfe.CalculateMeritFunction())
    if not math.isfinite(merit) or merit < 0:
        raise ValueError("原生 MFE 评价函数无效。")
    values = []
    for i, expected in enumerate(job["rows"], 1):
        row = mfe.GetOperandAt(i)
        _mfe_row(row, expected, i)
        value = float(row.Value)
        if not math.isfinite(value):
            raise ValueError(f"MFE 第 {i} 行 {row.Type} 未返回有效值。")
        values.append(value)
    return {"merit": merit, "values": values}


def run_local_dls(system, variable_count=None):
    import zospy as zp

    tool = system.Tools.OpenLocalOptimization()
    if tool is None:
        raise RuntimeError("无法打开 OpticStudio 优化器。")
    try:
        if variable_count is not None and tool.Variables != variable_count:
            raise ValueError(
                f"原生变量数 {tool.Variables} 与指定的 {variable_count} 个变量不一致。"
            )
        algorithm = zp.constants.Tools.Optimization
        tool.Algorithm = algorithm.OptimizationAlgorithm.DampedLeastSquares
        tool.Cycles = algorithm.OptimizationCycles.Automatic
        tool.RunAndWaitForCompletion()
        if not tool.Succeeded:
            raise RuntimeError(f"OpticStudio 优化未完成：{tool.ErrorMessage}")
    finally:
        tool.Close()


def _save_reload(system, path):
    system.save_as(path)
    if Path(system.SystemFile) != path or not path.is_file() or not path.stat().st_size:
        raise RuntimeError("OpticStudio 未保存可回读的 .zos 文件。")
    system.new(saveifneeded=False)
    load_system(system, path)


def _run_optimization(system, ref, folder, result):
    job = ref["optimization"]
    before = _mfe(system, job, write=True)
    original = _native_spots(ref, system)
    for item in _readback(system, ref):
        if not item["match"]:
            raise ValueError(
                f"原生优化前追迹后 {item['key']} 与基准不一致，已停止 DLS。"
            )
    run_local_dls(system, len(job["variables"]))
    after = _mfe(system, job)
    initial = _readback(system, ref)
    path = folder / "optimized.zos"
    _save_reload(system, path)
    reopened = _mfe(system, job)
    for i, (a, b) in enumerate(
        zip(
            [after["merit"], *after["values"]],
            [reopened["merit"], *reopened["values"]],
            strict=True,
        )
    ):
        if not math.isclose(a, b, rel_tol=1e-8, abs_tol=1e-10):
            label = f"第 {i} 行" if i else "总评价值"
            raise ValueError(f"重载优化副本后 MFE {label} 不一致，{a} → {b}。")
    optimized = _native_spots(ref, system)
    items = _readback(system, ref)
    if len(items) != len(initial) or any(
        a["key"] != b["key"] or not matches(a["key"], a["actual"], b["actual"])
        for a, b in zip(initial, items, strict=True)
    ):
        raise ValueError("重载优化副本后系统或 LDE 与保存前不一致。")
    # 在独立脚本中也拦截范围外的原生文件。工作台另按当前方案逐项复算。
    allowed = {
        f"S{v['surface']}.{VARIABLES[v['parameter']][1]}": v for v in job["variables"]
    }
    issues = []
    for item in items:
        key, value = item["key"], item["actual"]
        if key in allowed:
            var = allowed[key]
            if (
                type(value) not in (int, float)
                or not var["lower"] <= value <= var["upper"]
            ):
                issues.append(
                    f"{key} 回读值 {value} 超出 [{var['lower']}, {var['upper']}]。"
                )
        elif not item["match"]:
            issues.append(f"非变量 {key} 与基准不一致。")
    cases = [
        {**{k: case[k] for k in _CASE_KEYS}, "before": a, "after": b}
        for case, a, b in zip(ref["cases"], original, optimized, strict=True)
    ]
    spots = spot_check(ref, cases)
    issues.extend(spots["issues"])
    improved = reopened["merit"] < before["merit"]
    result.update(
        state="optimized" if improved else "unimproved",
        checks=[{"stage": "optimization", "items": items}],
        optimization=job,
        native_issues=issues,
        native_trace={
            "max_rms_increase_um": job["max_rms_increase_um"],
            "cases": cases,
        },
        spot_check=spots,
        dls={"before": before, "after": reopened},
    )
    files = {"dls_rays.csv": _spot_csv(ref, cases)}
    if improved and not issues:
        files["optimized.zos"] = path.read_bytes()
    return result, files


def run(ref, zmx, mode, instance=None, *, native_file=None, optimize=False):
    if optimize != ("optimization" in ref):
        raise ValueError("优化包须使用 --optimize，普通对照包不能用于原生优化。")
    if optimize and (
        mode != "standalone" or native_file is not None or instance is not None
    ):
        raise ValueError("原生 DLS 仅允许在新建的独立实例副本上运行。")
    if native_file is not None and (
        mode != "standalone" or native_file.suffix.lower() != ".zos"
    ):
        raise ValueError("仅独立实例支持指定 .zos 工程副本。")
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
        create_copy = mode == "standalone" and native_file is None
        stage = "extension"
        if native_file is not None:
            stage = "file"
            path = folder / "input.zos"
            content = native_file.read_bytes()
            if not content:
                raise ValueError("指定的 .zos 文件为空。")
            result["source_file"] = {
                "name": native_file.name,
                "sha256": hashlib.sha256(content).hexdigest(),
            }
            path.write_bytes(content)
            load_system(system, path)
        elif create_copy:
            stage = "zmx"
            path = folder / "design.zmx"
            path.write_bytes(zmx)
            load_system(system, path)

        def verify(stage):
            checks = _readback(system, ref)
            result["checks"].append({"stage": stage, "items": checks})
            return all(item["match"] for item in checks)

        if not verify(stage):
            return result, files
        if optimize:
            return _run_optimization(system, ref, folder, result)
        if create_copy:
            _save_reload(system, saved)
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
        if create_copy:
            files["design.zos"] = saved.read_bytes()
    return result, files


def main():
    parser = argparse.ArgumentParser(
        description="在已授权的 Windows OpticStudio 主机复核当前目录的 design.zmx。"
    )
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--optimize",
        action="store_true",
        help="使用优化包的评价表和变量在独立副本运行 DLS",
    )
    source.add_argument(
        "--file", type=Path, help="只读对照指定的 .zos 工程副本，材料目录需在本机可用"
    )
    source.add_argument(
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
    digest = hashlib.sha256(reference).hexdigest()
    if (
        args.optimize
        and digest != json.loads(Path("report.json").read_bytes())["reference_sha256"]
    ):
        raise ValueError("reference.json 与生成优化包时的记录不一致，请重新生成。")
    ref = json.loads(reference)
    mode = "extension" if args.extension is not None else "standalone"
    report, files = run(
        ref,
        Path("design.zmx").read_bytes(),
        mode,
        args.extension,
        native_file=args.file,
        optimize=args.optimize,
    )
    args.out.mkdir()
    report.update(
        reference_sha256=digest,
        name=ref["name"],
        zmx_sha256=ref["zmx_sha256"],
        rings=ref["rings"],
        line=ref["line"],
    )
    (args.out / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2),
        encoding="utf-8",
    )
    for key, content in files.items():
        (args.out / key).write_bytes(content)
    print(report["state"], args.out)
    if report.get("native_issues"):
        print("未输出优化副本。", *report["native_issues"], sep="\n")
        return 2
    return 0 if report["state"] in ("compared", "optimized", "unimproved") else 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, RuntimeError, OSError) as exc:
        sys.exit(str(exc))
