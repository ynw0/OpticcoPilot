"""由当前基准处方生成可离线复算的 ZOS-API 对照。"""

import json
from base64 import b64decode, b64encode
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import Literal
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
from pydantic import Field, model_validator

from . import zos_runner
from .exchange import _zemax_lock
from .imaging import normalized_field, optic
from .model import Lens, Model
from .zemax_data import decode
from .zmx import _parse
from .zmx_export import export_zmx


class ZosConnection(Model):
    mode: Literal["environment", "standalone", "extension"] = "environment"
    instance: int | None = Field(
        default=None, ge=0, description="仅交互扩展，0 表示默认实例"
    )

    @model_validator(mode="after")
    def check_instance(self):
        if self.instance is not None and self.mode != "extension":
            raise ValueError("仅交互扩展可指定实例编号。")
        return self


class ZosCompare(Model):
    mode: Literal["prepare", "standalone", "extension"] = "prepare"
    instance: int | None = Field(
        default=None, ge=0, description="仅交互扩展，0 表示默认实例"
    )
    line: int = Field(
        default=0, ge=0, description="主波长索引，从 0 开始。对照覆盖全部谱线和视场"
    )
    rings: int = Field(default=8, ge=1, le=32, description="六角瞳采样环数")


def probe(spec):
    if spec.mode == "environment":
        return zos_runner.environment()
    with _zemax_lock, zos_runner.connection(spec.mode, spec.instance) as (_, info):
        return info


def _reference(lens, spec, zmx):
    from optiland.distribution import HexagonalDistribution

    _, rows, _, _ = _parse(decode(zmx))
    surfaces = []
    for s, row in zip(lens.surfaces, rows[1:-1], strict=True):
        surfaces.append(
            {
                "radius": s.radius,
                "gap": s.gap,
                "conic": float(s.conic),
                "clear": s.clear,
                "stop": s.stop,
                "material": row.get("GLAS", ["AIR"])[0].upper(),
                "indices": [s.index(i) for i in range(len(lens.wavelengths))],
            }
        )
    grid = HexagonalDistribution()
    grid.generate_points(spec.rings)
    px, py = np.asarray(grid.x), np.asarray(grid.y)
    cases, summary = [], []
    for line, wave in enumerate(lens.wavelengths):
        system = optic(lens, line)
        for angle in lens.fields:
            hy = float(normalized_field(system, angle))
            system.trace_generic(0.0, hy, px, py, system.primary_wavelength)
            group = system.surfaces
            x, y, power = (
                np.asarray(a[-1]) for a in (group.x, group.y, group.intensity)
            )
            ok = (power > 0) & np.isfinite(power) & np.isfinite(x) & np.isfinite(y)
            xy = [
                [float(a), float(b)] if good else None
                for a, b, good in zip(x, y, ok, strict=True)
            ]
            stats = zos_runner.spot_stats([p for p in xy if p is not None])
            if stats is None:
                raise ValueError(
                    f"本地 {angle:g}°、{wave:g} nm 没有光线到达像面，不能建立参考。"
                )
            cases.append({"field_deg": angle, "line": line, "hy": hy, "xy_mm": xy})
            summary.append(
                {
                    "field_deg": angle,
                    "wavelength_nm": wave,
                    "launched": len(xy),
                    "arrived": int(ok.sum()),
                    "rms_um": stats["rms"] * 1000,
                }
            )
    return {
        "name": lens.name,
        "zmx_sha256": sha256(zmx).hexdigest(),
        "fields": lens.fields,
        "field_weights": lens.field_weights or [1.0] * len(lens.fields),
        "wavelengths": lens.wavelengths,
        "wavelength_weights": lens.wavelength_weights or [1.0] * len(lens.wavelengths),
        "line": spec.line,
        "epd": lens.epd,
        "surfaces": surfaces,
        "rings": spec.rings,
        "pupil": np.column_stack((px, py)).tolist(),
        "cases": cases,
    }, summary


def _json(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")


def prepare_reference(lens: Lens, spec: ZosCompare):
    if spec.instance is not None and spec.mode != "extension":
        raise ValueError("仅交互扩展可指定实例编号。")
    if (
        lens.object_distance_mm is not None
        or lens.aperture_type != "EPD"
        or lens.aiming != "paraxial"
    ):
        raise ValueError("ZOS-API 逐光线对照目前限无穷远物距、EPD、近轴瞄准。")
    if (
        lens.environment
        or lens.solves
        or lens.agf_absorption
        or lens.polarization not in ("ignore", "unpolarized")
    ):
        raise ValueError("当前对照不支持温压修正、求解关系、体吸收或指定偏振态。")
    for i, s in enumerate(lens.surfaces, 1):
        if any(s.asphere) or s.coating == "film":
            raise ValueError(f"S{i} 对照仅支持无膜系的标准球面、平面及圆锥面。")
    if (
        len(lens.fields)
        * len(lens.wavelengths)
        * (1 + 3 * spec.rings * (spec.rings + 1))
        > 150000
    ):
        raise ValueError("全部工况合计超过 150000 条光线，请减少瞳面环数。")
    export = export_zmx(lens, spec.line)
    zmx = b64decode(export["zmx"])
    ref, local = _reference(lens, spec, zmx)
    return export, zmx, ref, local


def compare_zos(lens: Lens, spec: ZosCompare):
    export, zmx, ref, local = prepare_reference(lens, spec)
    report = {
        "mode": spec.mode,
        "state": "prepared",
        "connection": zos_runner.environment(),
        "name": lens.name,
        "zmx_sha256": ref["zmx_sha256"],
        "reference_sha256": sha256(_json(ref)).hexdigest(),
        "rings": spec.rings,
        "line": spec.line,
        "catalogs": export["catalogs"],
        "attachments": export["attachments"],
        "notes": export["notes"],
        "local": local,
        "checks": [],
        "comparisons": [],
    }
    report["notes"].append(
        "仅基准处方和几何光斑，不传输评价函数、变量、其他结构或公差。不比较能量。"
    )
    outputs = {}
    if spec.mode != "prepare":
        with _zemax_lock:
            native, outputs = zos_runner.run(ref, zmx, spec.mode, spec.instance)
        report.update(native)
    stream = BytesIO()
    with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
        archive.writestr("design.zmx", zmx)
        if export.get("zip"):
            with ZipFile(BytesIO(b64decode(export["zip"]))) as bundle:
                for key in export["attachments"]:
                    archive.writestr(key, bundle.read(key))
        archive.writestr("reference.json", _json(ref))
        archive.writestr("run_zos.py", Path(zos_runner.__file__).read_bytes())
        archive.writestr("report.json", _json(report))
        archive.writestr(
            "README.txt",
            (
                "请在已授权的 Windows OpticStudio 主机解压后进入此目录。只运行可信来源的脚本。\n"
                "确保 OpticStudio 可用目录 "
                + ", ".join(report["catalogs"])
                + "，核对随附材料文件 "
                + ", ".join(report["attachments"])
                + "。勿覆盖已有目录。\n"
                "py -3.12 -m pip install zospy==2.2.0\n"
                "py -3.12 run_zos.py\n"
                "只读对照已开启 Interactive Extension 的工程可改用 py -3.12 run_zos.py --extension 0\n"
                "对照其他原生工程可用 py -3.12 run_zos.py --file edited.zos，仅加载临时副本。几何不同时可将 result/report.json 带回工作台筛选 LDE 差异。\n"
                "结果在新建的 result 目录。可用 --out 指定其他新目录。先看 report.json 的 state 和 checks。\n"
                "mismatch 表示回读不一致。incomplete 表示缺失共同光线、追迹错误或到达集合不同。\n"
                "compared 仅表示已完成对照，需自行核对误差。paired.csv 的坐标为 mm，落点偏差为 μm。\n"
                + "\n".join(report["notes"])
            ).encode("utf-8-sig"),
        )
        for key, content in outputs.items():
            archive.writestr(key, content)
    return {**report, "zip": b64encode(stream.getvalue()).decode()}
