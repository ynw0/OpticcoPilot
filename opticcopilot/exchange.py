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
        "surface", "optimize", "catalog", "installed",
    ] = "report"
    analysis_id: str | None = Field(default=None, max_length=128)
    field: int = Field(default=1, ge=1)
    wavelength: int = Field(default=1, ge=1)
    surface: int = Field(default=1, ge=1)
    grid: Literal[32, 64, 128, 256, 512] = 128
    frequency: Positive = 50


def _native_optimization(system, path):
    import zospy as zp

    # 使用工程中的变量、求解和评价函数，不重建处方或覆盖源文件。
    if system.MFE.NumberOfOperands < 1:
        raise ValueError("原生工程未设置评价函数。")
    before = float(system.MFE.CalculateMeritFunction())
    tool = system.Tools.OpenLocalOptimization()
    if tool is None:
        raise RuntimeError("无法打开 OpticStudio 局部优化器。")
    try:
        algorithm = zp.constants.Tools.Optimization
        tool.Algorithm = algorithm.OptimizationAlgorithm.DampedLeastSquares
        tool.Cycles = algorithm.OptimizationCycles.Automatic
        tool.RunAndWaitForCompletion()
        if not tool.Succeeded:
            raise RuntimeError(f"OpticStudio 优化未完成：{tool.ErrorMessage}")
    finally:
        tool.Close()
    after = float(system.MFE.CalculateMeritFunction())
    if not all(math.isfinite(v) and v >= 0 for v in (before, after)):
        raise ValueError("OpticStudio 未返回有效的评价函数。")
    report = {"before": before, "after": after, "improved": after < before}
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
    if op == "optimize":
        return _native_optimization(system, path)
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
        raise ValueError("请选择所用引擎支持的非空处方文件。")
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
