"""同一文件交由独立软件复算。Zemax 始终使用独立实例。"""

import argparse
import json
import math
import re
from base64 import b64encode
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Literal

from pydantic import Field

from .model import Model, Positive

_zemax_lock = Lock()


class NativeSettings(Model):
    operation: Literal[
        "report", "fft_mtf", "huygens_mtf", "focus_mtf", "fft_psf", "huygens_psf",
        "wavefront", "zernike", "ray_fan", "pupil_map", "transmission", "pop",
        "surface", "optimize", "hammer", "global", "spot", "detector", "catalog", "installed",
        "field_curvature", "longitudinal", "relative_illumination", "lateral_color",
        "geo_energy", "diff_energy", "geo_mtf", "geo_focus_mtf", "mtf_field",
        "huygens_focus_mtf", "huygens_field_mtf", "rms_field", "rms_field_map",
        "rms_focus", "rms_spectrum", "grid_distortion", "seidel",
        "chromatic_focal_shift", "cardinal_points", "interferogram", "foucault",
        "full_field", "fiber_coupling",
    ] = "report"
    analysis_id: str | None = Field(default=None, max_length=128)
    field: int = Field(default=1, ge=1)
    wavelength: int = Field(default=1, ge=1)
    surface: int = Field(default=1, ge=1)
    grid: Literal[32, 64, 128, 256, 512] = 128
    frequency: Positive = 50
    hx: float = Field(default=0, ge=-1, le=1)
    hy: float = Field(default=0, ge=-1, le=1)
    rings: int = Field(default=12, ge=1, le=64)
    seconds: int = Field(default=60, ge=1, le=3600)
    detector: int = Field(default=1, ge=1)
    scatter: bool = True
    split: bool = False
    polarization: bool = False


def _native_detector(system, settings):
    """非序列矩形探测器，保留原生网格的行序和每像素非相干通量。"""
    import numpy as np
    import zospy as zp

    if system.Mode != "NonSequential":
        raise ValueError("请选择纯非序列工程。")
    nce, number = system.NCE, settings.detector
    if number > nce.NumberOfObjects:
        raise ValueError("探测器对象号超出非序列编辑器范围。")
    obj = nce.GetObjectAt(number)
    if obj.Type != zp.constants.Editors.NCE.ObjectType.DetectorRectangle:
        raise ValueError(f"对象 {number} 不是矩形探测器。")
    if settings.split and not settings.polarization:
        raise ValueError("分裂光线需要启用偏振追迹。")
    tool = system.Tools.OpenNSCRayTrace()
    if tool is None:
        raise RuntimeError("无法打开非序列光线追迹。")
    try:
        tool.ClearDetectors(0)
        tool.UsePolarization = settings.polarization
        tool.SplitNSCRays = settings.split
        tool.ScatterNSCRays = settings.scatter
        tool.IgnoreErrors = False
        tool.SaveRays = False
        tool.RunAndWaitForCompletion()
        if not tool.Succeeded:
            raise RuntimeError(f"非序列追迹失败，{tool.ErrorMessage}")
    finally:
        tool.Close()
    raw = nce.GetAllDetectorDataSafe(number, 0)
    if raw is None or not raw.Length:
        raise RuntimeError("未取得矩形探测器网格。")
    grid = np.fromiter(raw, dtype=float).reshape(raw.GetLength(0), raw.GetLength(1))
    if not np.isfinite(grid).all():
        raise ValueError("探测器通量包含无效数值。")
    return {"detector": dict(number=number, flux=grid.tolist(), total=float(grid.sum()),
                             peak=float(grid.max()), rows=grid.shape[0], columns=grid.shape[1])}


def _native_spot(system, settings):
    """ZOS-API 批量追迹。逐条记录发射点、错误、渐晕及像面交点。"""
    from .zos_runner import spot_stats, trace_rays

    if system.Mode != "Sequential":
        raise ValueError("批量实光线点列图需要顺序工程。")
    if settings.wavelength > system.SystemData.Wavelengths.NumberOfWavelengths:
        raise ValueError("波长编号超出原生工程范围。")
    pupil = [(0.0, 0.0)]
    for i in range(1, settings.rings + 1):
        radius = i / settings.rings
        for j in range(6*i):
            angle = math.tau * j / (6*i)
            pupil.append((radius*math.cos(angle), radius*math.sin(angle)))
    target = system.LDE.NumberOfSurfaces - 1
    rays = trace_rays(system, pupil, settings.hx, settings.hy, settings.wavelength)
    spots = [r["xy"] for r in rays if "xy" in r]
    result = dict(unit=str(system.SystemData.Units.LensUnits), launched=len(rays),
                  arrived=len(spots), rays=rays, target=target,
                  wavelength_um=float(system.SystemData.Wavelengths.GetWavelength(settings.wavelength).Wavelength))
    if spots:
        result.update(spot_stats(spots))
    return {"spot": result}


def _native_optimization(system, path, settings):
    import zospy as zp

    # 使用工程中的变量、求解和评价函数，不重建镜头数据或覆盖源文件。
    if system.MFE.NumberOfOperands < 1:
        raise ValueError("原生工程未设置评价函数。")
    before = float(system.MFE.CalculateMeritFunction())
    if not math.isfinite(before) or before < 0:
        raise ValueError("原生工程初始评价函数无效。")
    if settings.operation in ("global", "hammer"):
        tool = (system.Tools.OpenGlobalOptimization() if settings.operation == "global"
                else system.Tools.OpenHammerOptimization())
        if tool is None:
            raise RuntimeError("无法打开 OpticStudio 优化器。")
        try:
            algorithm = zp.constants.Tools.Optimization
            tool.Algorithm = algorithm.OptimizationAlgorithm.DampedLeastSquares
            if settings.operation == "global":
                tool.NumberToSave = algorithm.OptimizationSaveCount.Save_10
            tool.RunAndWaitWithTimeout(settings.seconds)
            if tool.IsRunning:
                tool.Cancel()
                tool.WaitForCompletion()
            if tool.ErrorMessage:
                raise RuntimeError(str(tool.ErrorMessage))
        finally:
            tool.Close()
    else:
        from .zos_runner import run_local_dls

        run_local_dls(system)
    ranking = []
    if settings.operation == "global":
        # 全局搜索会在工程目录生成独立文件，当前 LDE 不一定是最优解。
        outputs = sorted(p for p in path.parent.glob("GLOPT_*") if p.suffix.lower() in (".zmx", ".zos"))
        if not outputs:
            raise RuntimeError("临时工程目录没有生成 GLOPT 候选，无法复算全局搜索结果。")
        for candidate in outputs:
            system.load(candidate, saveifneeded=False)
            if Path(system.SystemFile) != candidate or system.MFE.NumberOfOperands < 1:
                raise ValueError(f"无法读取 {candidate.name} 的评价函数。")
            merit = float(system.MFE.CalculateMeritFunction())
            if not math.isfinite(merit) or merit < 0:
                raise ValueError(f"{candidate.name} 的评价函数无效。")
            ranking.append({"file": candidate.name, "merit": merit})
        ranking.sort(key=lambda item: item["merit"])
        best = path.parent / ranking[0]["file"]
        system.load(best, saveifneeded=False)
        if Path(system.SystemFile) != best:
            raise ValueError("无法重新载入全局搜索最佳候选。")
    after = float(system.MFE.CalculateMeritFunction())
    if not math.isfinite(after) or after < 0:
        raise ValueError("OpticStudio 未返回有效的评价函数。")
    report = {"before": before, "after": after, "improved": after < before}
    if ranking:
        report["ranking"] = ranking
    if after < before:
        target = path.with_name("optimized.zos")
        system.save_as(target)
        if Path(system.SystemFile) != target or not target.is_file() or not target.stat().st_size:
            raise RuntimeError("未能保存优化副本。")
        report["candidate_zos"] = b64encode(target.read_bytes()).decode("ascii")
    return report


def _installed_analysis(system, path, settings):
    import zospy as zp
    from zospy.analyses.base import new_analysis
    from zospy.utils.zputils import unpack_datagrid, unpack_dataseries

    ids = zp.constants.Analysis.AnalysisIDM
    available = sorted(name for name in ids._fields if name not in ("None_", "None")
                       and not name.lower().startswith(("userdefined", "macro", "extension")))
    if settings.operation == "catalog":
        return {"analysis_ids": available}
    if settings.analysis_id not in available:
        raise ValueError("本机 ZOS-API 未列出该分析标识。")
    analysis = new_analysis(system, getattr(ids, settings.analysis_id))
    try:
        analysis.ApplyAndWaitForCompletion()
        results = analysis.Results
        if results is None:
            raise ValueError(f"{settings.analysis_id} 未返回分析结果。")
        output = {"id": settings.analysis_id, "messages": list(analysis.messages),
                  "series": [], "grids": []}
        for key, count, unpack in (
            ("series", results.NumberOfDataSeries, unpack_dataseries),
            ("grids", results.NumberOfDataGrids, unpack_datagrid),
        ):
            for i in range(count):
                raw = results.DataSeries[i] if key == "series" else results.DataGrids[i]
                frame = unpack(raw)
                if frame.empty:
                    continue
                value = json.loads(frame.to_json(orient="split", double_precision=15))
                value["axis"] = frame.index.name
                value["description"] = str(getattr(raw, "Description", ""))
                output[key].append(value)
        if not output["series"] and not output["grids"]:
            try:
                output["text"] = analysis.get_text_output(
                    str(path.with_suffix(".txt")), system.ZOS.get_txtfile_encoding()
                )
            except FileNotFoundError as exc:
                raise ValueError(f"该分析没有可提取的曲线、网格或文本。{analysis.messages}") from exc
            if not output["text"].strip():
                raise ValueError(f"该分析的文本输出为空。{analysis.messages}")
        return {"installed": output}
    finally:
        analysis.Close()


def _run_analysis(system, analysis):
    """ZOSPy 2.2 先计算、再取 metadata。有些版本 IA_ 无法提供这一可选信息。"""
    from pydantic import TypeAdapter

    # 每个包装器只服务一次请求。保留原生解析器的输出（含截取后的网格和分组曲线），
    # 避免元数据错误引起二次运行或退回未经解析的 IA_ 数据。
    run = analysis.run_analysis
    data = None

    def capture():
        nonlocal data
        data = run()
        return data

    with TemporaryDirectory() as folder:
        analysis.run_analysis = capture
        try:
            result = analysis.run(system, config_file=Path(folder)/"analysis.CFG",
                                  text_output_file=Path(folder)/"analysis.txt")
        except AttributeError as exc:
            missing = exc.name or ("metadata" if "has no attribute 'metadata'" in str(exc) else None)
            if missing not in ("metadata", "header_data", "messages") or data is None:
                raise
            if getattr(data, "empty", False):
                raise ValueError(f"OpticStudio 未返回 {type(analysis).__name__} 数据。") from exc
            if hasattr(data, "columns") and hasattr(data, "to_json"):
                values = json.loads(data.to_json(orient="split", double_precision=15))
            else:
                values = json.loads(TypeAdapter(type(data)).dump_json(data), parse_constant=lambda _: None)
            return {"data": values, "metadata": None, "metadata_note": f"OpticStudio 未提供 {missing}。",
                    "settings": json.loads(TypeAdapter(type(analysis.settings)).dump_json(analysis.settings))}
        finally:
            analysis.run_analysis = run
            if analysis.analysis is not None:
                analysis.analysis.Close()
        if result.data is None or getattr(result.data, "empty", False):
            raise ValueError(f"OpticStudio 未返回 {type(analysis).__name__} 数据。")
        return json.loads(result.to_json(), parse_constant=lambda _: None)



_DIRECT_ANALYSIS_IDS = {
    "field_curvature": "FieldCurvatureAndDistortion",
    "longitudinal": "Longitudinal",
    "relative_illumination": "RelativeIllumination",
    "lateral_color": "LateralColor",
    "geo_energy": "GeometricEncircledEnergy",
    "diff_energy": "DiffractionEncircledEnergy",
    "geo_mtf": "GeometricMtf",
    "geo_focus_mtf": "GeometricThroughFocusMtf",
    "mtf_field": "FftMtfvsField",
    "huygens_focus_mtf": "HuygensThroughFocusMtf",
    "huygens_field_mtf": "HuygensMtfvsField",
    "rms_field": "RMSField",
    "rms_field_map": "RMSFieldMap",
    "rms_focus": "RMSFocus",
    "rms_spectrum": "RMSLambdaDiagram",
    "grid_distortion": "GridDistortion",
    "seidel": "SeidelCoefficients",
    "chromatic_focal_shift": "ChromaticFocalShift",
    "cardinal_points": "CardinalPoints",
    "interferogram": "Interferogram",
    "foucault": "Foucault",
    "full_field": "FullFieldAberration",
    "fiber_coupling": "FiberCoupling",
}


def _apply_zos_settings(settings_obj, *, field=None, wavelength=None, **attrs):
    if settings_obj is None:
        return
    if field is not None and hasattr(settings_obj, "Field"):
        f_obj = settings_obj.Field
        if field == "All" and hasattr(f_obj, "UseAllFields"):
            f_obj.UseAllFields()
        elif isinstance(field, int) and hasattr(f_obj, "SetFieldNumber"):
            f_obj.SetFieldNumber(field)
    if wavelength is not None and hasattr(settings_obj, "Wavelength"):
        w_obj = settings_obj.Wavelength
        if wavelength == "All" and hasattr(w_obj, "UseAllWavelengths"):
            w_obj.UseAllWavelengths()
        elif isinstance(wavelength, int) and hasattr(w_obj, "SetWavelengthNumber"):
            w_obj.SetWavelengthNumber(wavelength)
    for key, val in attrs.items():
        if val is None or not hasattr(settings_obj, key):
            continue
        try:
            setattr(settings_obj, key, val)
        except Exception:
            pass


def _run_zos_direct(system, path, analysis_id_name: str, configure=None) -> dict:
    """直接经 ZOS-API 读取 DataSeries / DataGrids / 文本，不依赖 ZOSPy 英文正则解析。"""
    import zospy as zp
    from zospy.analyses import new_analysis
    from zospy.utils.zputils import unpack_datagrid, unpack_dataseries

    ids = zp.constants.Analysis.AnalysisIDM
    aid = getattr(ids, analysis_id_name, None)
    if aid is None:
        raise ValueError(f"当前 OpticStudio ZOS-API 未提供 {analysis_id_name}。")
    analysis = new_analysis(system, aid)
    try:
        if configure is not None:
            configure(analysis.Settings)
        analysis.ApplyAndWaitForCompletion()
        results = analysis.Results
        if results is None:
            raise ValueError(f"OpticStudio 未返回 {analysis_id_name} 结果。")
        output = {
            "id": analysis_id_name,
            "messages": list(getattr(analysis, "messages", []) or []),
            "series": [],
            "grids": [],
        }
        for key, count, unpack in (
            ("series", getattr(results, "NumberOfDataSeries", 0), unpack_dataseries),
            ("grids", getattr(results, "NumberOfDataGrids", 0), unpack_datagrid),
        ):
            for i in range(int(count or 0)):
                raw = results.DataSeries[i] if key == "series" else results.DataGrids[i]
                frame = unpack(raw)
                if frame.empty:
                    continue
                value = json.loads(frame.to_json(orient="split", double_precision=15))
                value["axis"] = frame.index.name
                value["description"] = str(getattr(raw, "Description", ""))
                output[key].append(value)
        if not output["series"] and not output["grids"]:
            try:
                output["text"] = analysis.get_text_output(
                    str(path.with_suffix(".txt")), system.ZOS.get_txtfile_encoding()
                )
            except FileNotFoundError as exc:
                raise ValueError(f"{analysis_id_name} 未返回曲线、网格或文本结果。") from exc
            if not output["text"].strip():
                raise ValueError(f"{analysis_id_name} 返回的文本结果为空。")
        return output
    finally:
        analysis.Close()


def _parse_ray_fan_series(series_list: list[dict]) -> dict:
    """兼容中/英文 OpticStudio 的 RayFan DataSeries.Description。"""
    tangential, sagittal = [], []
    for i, item in enumerate(series_list):
        desc = str(item.get("description") or "")
        is_sag = bool(re.search(r"弧矢|sagittal|\bex\b|\bdx\b", desc, re.I))
        is_tan = bool(re.search(r"子午|tangential|\bey\b|\bdy\b", desc, re.I))
        m_field = re.search(r"(?:视场号|视场|field)\s*#?\s*(\d+)", desc, re.I)
        field_num = int(m_field.group(1)) if m_field else (i // 2 + 1)
        entry = {
            "field_number": field_num,
            "description": desc,
            "data": {
                "columns": item.get("columns", []),
                "index": item.get("index", []),
                "data": item.get("data", []),
            },
        }
        if is_sag and not is_tan:
            sagittal.append(entry)
        elif is_tan and not is_sag:
            tangential.append(entry)
        elif i % 2 == 0:
            tangential.append(entry)
        else:
            sagittal.append(entry)
    return {"tangential": tangential, "sagittal": sagittal}


def _run_ray_fan_direct(system, path, *, field="All", wavelength=1, number_of_rays=64, use_dashes=False) -> dict:
    def configure(s):
        _apply_zos_settings(
            s,
            field=field,
            wavelength=wavelength,
            NumberOfRays=int(number_of_rays),
            UseDashes=bool(use_dashes),
        )

    raw = _run_zos_direct(system, path, "RayFan", configure=configure)
    if not raw["series"]:
        raise ValueError("OpticStudio 未返回 RayFan 曲线数据。")
    return {
        "data": _parse_ray_fan_series(raw["series"]),
        "settings": {
            "field": field,
            "wavelength": wavelength,
            "number_of_rays": int(number_of_rays),
            "use_dashes": bool(use_dashes),
        },
    }


def _native_analysis(system, path, settings, **options):
    from zospy import analyses as a

    op = settings.operation
    if op in ("catalog", "installed"):
        return _installed_analysis(system, path, settings)
    if op == "spot":
        return _native_spot(system, settings)
    if op == "detector":
        return _native_detector(system, settings)
    if op in ("optimize", "hammer", "global"):
        return _native_optimization(system, path, settings)
    if op == "ray_fan":
        return {"ray_fan": _run_ray_fan_direct(
            system, path,
            field=options.get("field", settings.field),
            wavelength=options.get("wavelength", settings.wavelength),
            number_of_rays=options.get("number_of_rays", 64),
            use_dashes=options.get("use_dashes", False),
        )}
    if op in _DIRECT_ANALYSIS_IDS:
        def _cfg(s):
            _apply_zos_settings(
                s,
                field=options.get("field", settings.field if op in ("geo_energy", "diff_energy", "interferogram", "foucault", "fiber_coupling") else None),
                wavelength=options.get("wavelength", settings.wavelength if op not in ("seidel", "cardinal_points", "chromatic_focal_shift", "lateral_color", "rms_spectrum") else None),
                MaximumFrequency=options.get("maximum_frequency"),
                UsePolarization=options.get("use_polarization"),
                UseDashes=options.get("use_dashes"),
                ShowDiffractionLimit=options.get("show_diffraction_limit"),
                Frequency=options.get("frequency"),
                DeltaFocus=options.get("delta_focus"),
                NumberOfSteps=options.get("number_of_steps"),
            )
        return {op: _run_zos_direct(system, path, _DIRECT_ANALYSIS_IDS[op], configure=_cfg)}
    if op not in ("report", "surface", "transmission"):
        if settings.field > system.SystemData.Fields.NumberOfFields:
            raise ValueError("视场编号超出 OpticStudio 工程范围。")
        if settings.wavelength > system.SystemData.Wavelengths.NumberOfWavelengths:
            raise ValueError("波长编号超出 OpticStudio 工程范围。")
    if op == "surface" and settings.surface >= system.LDE.NumberOfSurfaces:
        raise ValueError("面号超出 OpticStudio 工程范围。")
    grid = f"{settings.grid}x{settings.grid}"
    selected = {"field": settings.field, "wavelength": settings.wavelength}
    sampled = dict(selected, sampling=grid, **options)
    huygens = dict(selected, pupil_sampling=grid, image_sampling=grid)
    if op == "huygens_mtf":
        huygens["maximum_frequency"] = settings.frequency
    if op in ("huygens_psf", "huygens_mtf"):
        huygens.update(options)
    analyses = {
        "fft_mtf": lambda: a.mtf.FFTMTF(**sampled),
        "huygens_mtf": lambda: a.mtf.HuygensMTF(**huygens),
        "focus_mtf": lambda: a.mtf.FFTThroughFocusMTF(**sampled, frequency=settings.frequency),
        "fft_psf": lambda: a.psf.FFTPSF(**sampled, display=grid),
        "huygens_psf": lambda: a.psf.HuygensPSF(**huygens),
        "wavefront": lambda: a.wavefront.WavefrontMap(**sampled),
        "zernike": lambda: a.wavefront.ZernikeStandardCoefficients(**sampled),
        "ray_fan": lambda: a.raysandspots.RayFan(**{**selected, "number_of_rays": 64, **options}),
        "pupil_map": lambda: a.polarization.PolarizationPupilMap(**selected, **options),
        "transmission": lambda: a.polarization.PolarizationTransmission(**{"sampling": grid, "unpolarized": True, **options}),
        "pop": lambda: a.physicaloptics.PhysicalOpticsPropagation(
            **selected, x_sampling=grid, y_sampling=grid
        ),
        "surface": lambda: a.reports.SurfaceData(surface=settings.surface),
    }

    def run(analysis):
        return _run_analysis(system, analysis)

    if op == "report":
        return {"system": run(a.reports.SystemData()), "fft_mtf": run(a.mtf.FFTMTF(sampling=grid))}
    return {op: run(analyses[op]())}


def evaluate_upload(content: bytes, extension: str, engine: str, settings=None):
    allowed = {"os": {".zmx", ".seq", ".len"}, "zemax": {".zmx", ".zos"}}
    if extension not in allowed[engine] or not content:
        raise ValueError("请选择所用引擎支持的非空镜头数据文件。")
    # 仅处理上传的副本，浏览器不能传入本机工程路径。
    with TemporaryDirectory() as folder:
        path = Path(folder) / ("design" + extension)
        path.write_bytes(content)
        return evaluate_file(path, engine, settings)


def evaluate_file(path: Path, engine: str, settings=None):
    path = path.resolve(strict=True)
    if engine == "zemax":
        from .zos_runner import connection, load_system

        with _zemax_lock, connection("standalone") as (system, _):
            load_system(system, path)
            return _native_analysis(system, path, settings or NativeSettings())
    if engine == "deeplens":
        import torch
        from deeplens.geolens import GeoLens

        lens = GeoLens(
            filename=str(path), dtype=torch.float64, device=torch.device("cpu")
        )
        return {
            "efl_mm": float(lens.efl),
            "f_number": float(lens.fnum),
            "surfaces": len(lens.surfaces),
        }
    if engine == "os":
        from os_optics.prescription import read_prescription_project

        report = {}
        project = read_prescription_project(path, unknown_glass="refuse", report=report)
        return {"project": project.payload(), "report": report}
    raise ValueError("计算引擎不存在。")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path", type=Path)
    ap.add_argument("--engine", choices=["os", "zemax", "deeplens"], required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    result = evaluate_file(args.path, args.engine)
    data = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2)
    with args.out.open("x", encoding="utf8") as f:
        f.write(data)


if __name__ == "__main__":
    main()
