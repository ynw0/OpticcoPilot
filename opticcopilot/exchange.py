"""同一文件交由独立软件复算。Zemax 始终使用独立实例。"""

import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

_zemax_lock = Lock()


def evaluate_upload(content: bytes, extension: str, engine: str):
    allowed = {"os": {".zmx", ".seq", ".len"}, "zemax": {".zmx", ".zos"}}
    if extension not in allowed[engine] or not content:
        raise ValueError("请选择所用引擎支持的非空处方文件。")
    # 仅处理上传的副本，浏览器不能传入本机工程路径。
    with TemporaryDirectory() as folder:
        path = Path(folder) / ("design" + extension)
        path.write_bytes(content)
        if engine == "zemax":
            with _zemax_lock:
                return evaluate_file(path, engine)
        return evaluate_file(path, engine)


def evaluate_file(path: Path, engine: str):
    path = path.resolve(strict=True)
    if engine == "zemax":
        if sys.platform != "win32":
            raise RuntimeError("Zemax 需要 Windows 和已授权的 OpticStudio。")
        import zospy as zp
        from zospy.analyses.mtf.fft_mtf import FFTMTF
        from zospy.analyses.reports.system_data import SystemData

        zos = zp.ZOS()
        try:
            system = zos.connect("standalone")
            system.load(path, saveifneeded=False)
            if Path(system.SystemFile) != path:
                raise ValueError("OpticStudio 未载入指定的工程文件。")
            data = SystemData().run(system)
            mtf = FFTMTF(sampling="128x128").run(system)
            if data.data is None or mtf.data is None:
                raise ValueError("没有取得系统数据或 FFT MTF。")
            return {
                "system": json.loads(data.to_json()),
                "fft_mtf": json.loads(mtf.to_json()),
            }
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
