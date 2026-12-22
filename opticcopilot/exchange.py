"""同一文件交由独立软件复算。Zemax 始终使用独立实例。"""

import argparse
import json
import sys
from pathlib import Path


def evaluate_file(path: Path, engine: str):
    path = path.resolve(strict=True)
    if engine == "zemax":
        if sys.platform != "win32":
            raise RuntimeError("Zemax 需要 Windows 和已授权的 OpticStudio。")
        import zospy as zp
        from zospy.analyses.mtf.fft_mtf import FFTMTF
        from zospy.analyses.reports.system_data import SystemData

        zos = zp.ZOS()
        system = zos.connect("standalone")
        try:
            system.load(path, saveifneeded=False)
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
