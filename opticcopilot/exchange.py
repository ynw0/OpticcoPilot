"""同一文件交由独立软件复算。Zemax 始终使用独立实例。"""

import argparse
import json
import math
import sys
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
    import zospy as zp
    from System import Double, Int32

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
    tool = system.Tools.OpenBatchRayTrace()
    if tool is None:
        raise RuntimeError("无法打开 OpticStudio 顺序批量光线追迹工具。")
    rays = []
    try:
        rt = zp.constants.Tools.RayTrace
        target = system.LDE.NumberOfSurfaces - 1
        batch = tool.CreateNormUnpol(len(pupil), rt.RaysType.Real, target)
        for x, y in pupil:
            batch.AddRay(settings.wavelength, settings.hx, settings.hy, x, y, rt.OPDMode.None_)
        tool.RunAndWaitForCompletion()
        batch.StartReadingResults()
        args = [Int32(0)]*3 + [Double(0)]*11
        while (row := batch.ReadNextResult(*args))[0]:
            index, error, vignette = map(int, row[1:4])
            ray = dict(number=index, pupil=pupil[index-1], error=error, vignette=vignette)
            if not error and not vignette:
                x, y = map(float, row[4:6])
                if not math.isfinite(x) or not math.isfinite(y):
                    raise ValueError(f"原生第 {index} 条光线的像面交点无效。")
                ray["xy"] = [x,y]
            rays.append(ray)
    finally:
        tool.Close()
    if sorted(r["number"] for r in rays) != list(range(1,len(pupil)+1)):
        raise RuntimeError("批量光线结果编号不完整。")
    spots = [r["xy"] for r in rays if "xy" in r]
    result = dict(unit=str(system.SystemData.Units.LensUnits), launched=len(rays),
                  arrived=len(spots), rays=rays, target=target,
                  wavelength_um=float(system.SystemData.Wavelengths.GetWavelength(settings.wavelength).Wavelength))
    if spots:
        cx, cy = [math.fsum(axis)/len(spots) for axis in zip(*spots)]
        radii = [math.hypot(x-cx,y-cy) for x,y in spots]
        result.update(centroid=[cx,cy], rms=math.sqrt(math.fsum(r*r for r in radii)/len(radii)),
                      maximum=max(radii))
    return {"spot": result}


def _native_optimization(system, path, settings):
    import zospy as zp

    # 使用工程中的变量、求解和评价函数，不重建镜头数据或覆盖源文件。
    if system.MFE.NumberOfOperands < 1:
        raise ValueError("原生工程未设置评价函数。")
    before = float(system.MFE.CalculateMeritFunction())
    if not math.isfinite(before) or before < 0:
        raise ValueError("原生工程初始评价函数无效。")
    if settings.operation == "global":
        tool = system.Tools.OpenGlobalOptimization()
    elif settings.operation == "hammer":
        tool = system.Tools.OpenHammerOptimization()
    else:
        tool = system.Tools.OpenLocalOptimization()
    if tool is None:
        raise RuntimeError("无法打开 OpticStudio 优化器。")
    try:
        algorithm = zp.constants.Tools.Optimization
        tool.Algorithm = algorithm.OptimizationAlgorithm.DampedLeastSquares
        if settings.operation == "global":
            tool.NumberToSave = algorithm.OptimizationSaveCount.Save_10
        if settings.operation in ("global", "hammer"):
            tool.RunAndWaitWithTimeout(settings.seconds)
            if tool.IsRunning:
                tool.Cancel()
                tool.WaitForCompletion()
            if tool.ErrorMessage:
                raise RuntimeError(str(tool.ErrorMessage))
        else:
            tool.Cycles = algorithm.OptimizationCycles.Automatic
            tool.RunAndWaitForCompletion()
            if not tool.Succeeded:
                raise RuntimeError(f"OpticStudio 优化未完成：{tool.ErrorMessage}")
    finally:
        tool.Close()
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


def _native_analysis(system, path, settings):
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
    if op not in ("report", "surface", "transmission"):
        if settings.field > system.SystemData.Fields.NumberOfFields:
            raise ValueError("视场编号超出 OpticStudio 工程范围。")
        if settings.wavelength > system.SystemData.Wavelengths.NumberOfWavelengths:
            raise ValueError("波长编号超出 OpticStudio 工程范围。")
    if op == "surface" and settings.surface >= system.LDE.NumberOfSurfaces:
        raise ValueError("面号超出 OpticStudio 工程范围。")
    grid = f"{settings.grid}x{settings.grid}"
    selected = {"field": settings.field, "wavelength": settings.wavelength}
    sampled = dict(selected, sampling=grid)
    huygens = dict(selected, pupil_sampling=grid, image_sampling=grid)
    analyses = {
        "fft_mtf": lambda: a.mtf.FFTMTF(**sampled),
        "huygens_mtf": lambda: a.mtf.HuygensMTF(**huygens),
        "focus_mtf": lambda: a.mtf.FFTThroughFocusMTF(**sampled, frequency=settings.frequency),
        "fft_psf": lambda: a.psf.FFTPSF(**sampled, display=grid),
        "huygens_psf": lambda: a.psf.HuygensPSF(**huygens),
        "wavefront": lambda: a.wavefront.WavefrontMap(**sampled),
        "zernike": lambda: a.wavefront.ZernikeStandardCoefficients(**sampled),
        "ray_fan": lambda: a.raysandspots.RayFan(**selected, number_of_rays=64),
        "pupil_map": lambda: a.polarization.PolarizationPupilMap(**selected),
        "transmission": lambda: a.polarization.PolarizationTransmission(sampling=grid, unpolarized=True),
        "pop": lambda: a.physicaloptics.PhysicalOpticsPropagation(
            **selected, x_sampling=grid, y_sampling=grid
        ),
        "surface": lambda: a.reports.SurfaceData(surface=settings.surface),
    }

    def run(analysis):
        result = analysis.run(system)
        if result.data is None or getattr(result.data, "empty", False):
            raise ValueError(f"OpticStudio 未返回 {type(analysis).__name__} 数据。")
        return json.loads(result.to_json(), parse_constant=lambda _: None)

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
        if engine == "zemax":
            with _zemax_lock:
                return evaluate_file(path, engine, settings)
        return evaluate_file(path, engine)


def evaluate_file(path: Path, engine: str, settings=None):
    path = path.resolve(strict=True)
    if engine == "zemax":
        if sys.platform != "win32":
            raise RuntimeError("Zemax 需要 Windows 和已授权的 OpticStudio。")
        import zospy as zp

        zos = zp.ZOS()
        try:
            system = zos.connect("standalone")
            system.load(path, saveifneeded=False)
            if Path(system.SystemFile) != path:
                raise ValueError("OpticStudio 未载入指定的工程文件。")
            return _native_analysis(system, path, settings or NativeSettings())
        finally:
            zos.disconnect()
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
