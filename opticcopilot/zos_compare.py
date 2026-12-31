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
from .design import Optimization, summary
from .exchange import _zemax_lock
from .imaging import normalized_field_xy, optic
from .jobs import preview_lens, progress
from .model import Lens, Model
from .zemax_data import decode
from .zmx import _parse
from .zmx_controls import LDE_TYPES
from .zmx_export import export_attachments, export_zmx, native_fields
from .zmx_merit import export_merit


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


class ZosSampling(Model):
    line: int = Field(
        default=0, ge=0, description="主波长索引，从 0 开始。像高场使用镜头的像高参考谱线。对照覆盖全部场号和谱线"
    )
    rings: int = Field(default=8, ge=1, le=32, description="六角瞳采样环数")


class ZosCompare(ZosSampling):
    mode: Literal["prepare", "standalone", "extension"] = "prepare"
    instance: int | None = Field(
        default=None, ge=0, description="仅交互扩展，0 表示默认实例"
    )


class DlsSettings(ZosSampling):
    max_rms_increase_um: float | None = Field(
        default=None,
        ge=0,
        strict=True,
        description="每个视场、波长允许的 RMS 半径增量（μm）。留空仅报告变化，0 禁止任一工况增大。",
    )
    mode: Literal["prepare", "standalone"] = "prepare"


class ZosOptimize(DlsSettings):
    plan: Optimization


def probe(spec):
    if spec.mode == "environment":
        return zos_runner.environment()
    with _zemax_lock, zos_runner.connection(spec.mode, spec.instance) as (_, info):
        return info


def _aperture_reference(surface):
    if not surface.apertures:
        if surface.clear_mode == "auto":
            return "None", {}
        return "CircularAperture", {
            "Outer mm": surface.clear, "MinimumRadius": 0.0,
            "ApertureXDecenter": 0.0, "ApertureYDecenter": 0.0,
        }
    # export_zmx 已确认能用单个原生孔径表达。独立孔径的外径不随 DIAM 联动。
    region = surface.apertures[0]
    offsets = dict(ApertureXDecenter=float(region.offset_x_mm), ApertureYDecenter=float(region.offset_y_mm))
    suffix = "Obscuration" if region.operation == "subtract" else "Aperture"
    if region.shape == "circle":
        return "Circular" + suffix, dict(offsets, MinimumRadius=float(region.inner_mm), MaximumRadius=region.radius_mm)
    if region.shape == "spider":
        return "Spider", dict(offsets, NumberOfArms=region.arms, WidthOfArms=region.width_mm)
    kind = {"rectangle": "Rectangular", "ellipse": "Elliptical"}[region.shape]
    return kind + suffix, dict(offsets, XHalfWidth=region.half_x_mm, YHalfWidth=region.half_y_mm)


def prescription_reference(lens, line, zmx, variables=()):
    """从导出文件取得原生材料名，几何和各波长折射率以当前处方为准。"""
    _, rows, _, _ = _parse(decode(zmx))
    surfaces = []
    for i, (s, row) in enumerate(zip(lens.surfaces, rows[1:-1], strict=True), 1):
        aperture, settings = _aperture_reference(s)
        shape = dict(coating=row.get("COAT", [""])[0].upper(),
                     aperture=aperture, aperture_settings=settings)
        if s.is_q:
            terms = {v.parameter for v in variables if v.surface == i}
            shape.update(type="QTypeAsphere", q_type="Qbfs" if s.surface_type == "qbfs" else "Qcon",
                         norm_radius=s.norm_radius, q=list(s.native_q(terms)))
        else:
            kind = row["TYPE"][0].upper()
            shape["type"] = LDE_TYPES[kind]
            if kind != "STANDARD":
                # 从本地几何独立取值，连同 ZMX 省略的零值列逐项核对。
                shape["parameters"] = {
                    key: float(getattr(s, key, 0) or 0)
                    for key in zos_runner.SURFACE_PARAMETERS[shape["type"]]
                }
        surfaces.append(
            {
                **shape,
                "radius": s.radius,
                "gap": s.gap,
                "conic": float(s.conic),
                "clear": s.clear,
                "stop": s.stop,
                "material": row.get("GLAS", ["AIR"])[0].upper(),
                "indices": [s.index(i) for i in range(len(lens.wavelengths))],
            }
        )
    field_type, points = native_fields(lens)
    return {
        "name": lens.name,
        "zmx_sha256": sha256(zmx).hexdigest(),
        "object_distance_mm": lens.object_distance_mm,
        "fields": [y for _, y in points],
        "fields_x": [x for x, _ in points],
        "field_type": field_type,
        "field_weights": lens.field_weights or [1.0] * len(lens.fields),
        "wavelengths": lens.wavelengths,
        "wavelength_weights": lens.wavelength_weights or [1.0] * len(lens.wavelengths),
        "line": line,
        "epd": lens.epd,
        "surfaces": surfaces,
    }


def _reference(lens, line, rings, zmx, variables=()):
    from optiland.distribution import HexagonalDistribution

    ref = prescription_reference(lens, line, zmx, variables)
    grid = HexagonalDistribution()
    grid.generate_points(rings)
    pupil = np.column_stack((grid.x, grid.y)).tolist()
    cases, summary = local_cases(lens, pupil)
    ref.update(rings=rings, pupil=pupil, cases=cases)
    return ref, summary


def local_cases(lens, pupil):
    """两份处方都使用原任务的有序归一化瞳点。"""
    px, py = np.asarray(pupil).T
    cases, summary = [], []
    for line, wave in enumerate(lens.wavelengths):
        system = optic(lens, line)
        for i in range(len(lens.fields)):
            field = lens.field_info(i)
            hx, hy = map(float, normalized_field_xy(system, i))
            system.trace_generic(hx, hy, px, py, system.primary_wavelength)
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
                    f"本地 {zos_runner.field_label(field)}、{wave:g} nm 没有光线到达像面，不能建立参考。"
                )
            cases.append({**field, "line": line, "hx": hx, "hy": hy, "xy_mm": xy})
            summary.append(
                {
                    **field,
                    "hx": hx,
                    "hy": hy,
                    "wavelength_nm": wave,
                    "launched": len(xy),
                    "arrived": int(ok.sum()),
                    "rms_um": stats["rms"] * 1000,
                }
            )
    return cases, summary


def _json(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")


def _optimization(lens, spec, ref):
    plan = spec.plan
    operands = plan.limits.operands
    if not any(op.weight for op in operands):
        raise ValueError("请在优化表中设置至少一行正权重评价操作数。")
    notes = []
    points = list(zip(ref["fields_x"], ref["fields"], strict=True))
    records, mapping = export_merit(lens, operands, 1.0, ref["line"], (), notes, field_points=points)
    if not records:
        reasons = [
            f"第 {r['number']} 行 {r['metric']}：{r['reason']}"
            for r in mapping
            if "reason" in r
        ]
        raise ValueError("不能完整写入 MFE。" + "。".join(reasons or notes))

    # 本地与 ZMX 都先展开谱线再展开视场。保留原行号和原生行号。
    values = iter(summary(lens, plan.limits)["operands"])
    rows = []
    for item in mapping:
        for record in item["records"]:
            local = next(values, None)
            if not local or local["number"] != item["number"]:
                raise ValueError(f"第 {item['number']} 行本地工况与 MFE 展开不一致。")
            code, *args = record.split()
            rows.append(
                {
                    "number": item["number"],
                    "code": code,
                    "parameters": [
                        int(args[0]),
                        int(args[1]),
                        *map(float, args[2:6]),
                        0,
                        0,
                    ],
                    "target": float(args[6]),
                    "weight": float(args[7]),
                    "scope": local["scope"],
                    "unit": local["unit"],
                    "local": local["value"],
                }
            )
    if next(values, None) is not None:
        raise ValueError("本地评价行数与 MFE 展开不一致。")
    # 工作台工程经过 JSON 往返，统一默认数值类型后绑定变量、评价表和限值。
    normalized = Optimization.model_validate(plan.model_dump()).model_dump(
        exclude_none=True
    )
    return {
        "plan_sha256": sha256(_json(normalized)).hexdigest(),
        "variables": normalized["variables"],
        "max_rms_increase_um": spec.max_rms_increase_um,
        "rms_limits_um": [plan.limits.rms_limit(angle, i) for i, angle in enumerate(lens.fields, 1)],
        "min_ray_fraction": plan.limits.min_ray_fraction,
        "rows": rows,
    }


def reference_limit(lens: Lens, *, analysis=False) -> str | None:
    if lens.aperture_type != "EPD" or lens.aiming != "paraxial":
        return "ZOS-API 逐光线对照目前限 EPD、近轴瞄准。"
    if (
        lens.environment
        or lens.solves
        or lens.agf_absorption
        or lens.polarization not in ("ignore", "unpolarized")
    ):
        return "当前对照不支持温压修正、求解关系、体吸收或指定偏振态。"
    for i, s in enumerate(lens.surfaces, 1):
        if s.is_coordinate_break:
            return f"S{i} 为坐标断点，当前无法回读核对坐标变换。"
        if s.is_freeform:
            return f"S{i} 为自由曲面，当前回读无法核对其扩展系数。"
        if not analysis and s.coating == "film":
            return f"S{i} 带薄膜，当前逐光线对照不核对膜层。"
    return None


def prepare_reference(lens: Lens, spec: ZosCompare | ZosOptimize):
    if (
        isinstance(spec, ZosCompare)
        and spec.instance is not None
        and spec.mode != "extension"
    ):
        raise ValueError("仅交互扩展可指定实例编号。")
    limit = reference_limit(lens)
    if limit:
        raise ValueError(limit)
    if (
        len(lens.fields)
        * len(lens.wavelengths)
        * (1 + 3 * spec.rings * (spec.rings + 1))
        > 150000
    ):
        raise ValueError("全部工况合计超过 150000 条光线，请减少瞳面环数。")
    variables = ()
    if isinstance(spec, ZosOptimize):
        if spec.plan.limits.configurations:
            raise ValueError("ZOS-API DLS 仅支持单结构，不能忽略其他结构。")
        spec.plan.bounds(lens)
        variables = spec.plan.variables
        for var in variables:
            if var.parameter not in zos_runner.VARIABLES:
                raise ValueError(f"S{var.surface}.{var.parameter} 不能设为原生 DLS 变量。")
    # 导出和回读共用变量表，零值 A、Q 变量同样决定面型和参数列。
    export = export_zmx(lens, spec.line, variables=variables)
    zmx = b64decode(export["zmx"])
    ref, local = _reference(lens, export["primary_line"], spec.rings, zmx, variables)
    if isinstance(spec, ZosOptimize):
        ref["optimization"] = _optimization(lens, spec, ref)
    return export, zmx, ref, local


def compare_zos(lens: Lens, spec: ZosCompare | ZosOptimize):
    progress("ZOS-API · 构建本地基准", 0)
    if spec.mode != "prepare":
        preview_lens(lens, "ZOS-API 基准")
    export, zmx, ref, local = prepare_reference(lens, spec)
    report = {
        "mode": spec.mode,
        "state": "prepared",
        "connection": zos_runner.environment(),
        "name": lens.name,
        "zmx_sha256": ref["zmx_sha256"],
        "reference_sha256": sha256(_json(ref)).hexdigest(),
        "rings": spec.rings,
        "line": ref["line"],
        "catalogs": export["catalogs"],
        "attachments": export["attachments"],
        "notes": export["notes"],
        "local": local,
        "checks": [],
        "comparisons": [],
    }
    optimize = isinstance(spec, ZosOptimize)
    if optimize:
        report["optimization"] = ref["optimization"]
        report["notes"].insert(
            0, "以下导出说明针对 design.zmx。评价行与变量边界另存于 reference.json。"
        )
        report["notes"].extend(
            [
                "仅在新建独立实例的临时副本写入 MFE 和变量，使用原生 DLS 自动周期。本地搜索设置不传入。",
                "上下限和本地像质要求仅在回读时复核，不限制原生迭代。原生评价值和本地残差平方和分别比较。",
                "optimized 表示原生评价值降低，unimproved 表示未降低。须回到原方案复核后才能保留候选。",
                "原生优化前与重载后按同一组瞳点追迹，逐光线数据见 dls_rays.csv。按每个视场和波长检查通光比例、RMS 上限及指定的增量上限。",
                "仅当原生评价值降低、非变量不变、变量在界内且原生光斑复核通过时输出 optimized.zos。若 native_issues 非空，请先排查差异。",
            ]
        )
        instructions = "py -3.12 run_zos.py --optimize\n将 result/report.json 带回原方案复核。仅接受完整的优化结果。\n"
    else:
        report["notes"].append(
            "仅基准处方和几何光斑，不传输评价函数、变量、其他结构或公差。不比较能量。"
        )
        instructions = (
            "py -3.12 run_zos.py\n"
            "只读对照已开启 Interactive Extension 的工程可改用 py -3.12 run_zos.py --extension 0\n"
            "对照其他原生工程可用 py -3.12 run_zos.py --file edited.zos，仅加载临时副本。几何不同时可将 result/report.json 带回工作台筛选 LDE 差异。\n"
            "incomplete 表示缺失共同光线、追迹错误或到达集合不同。\n"
            "compared 仅表示已完成对照，需自行核对误差。paired.csv 的坐标为 mm，落点偏差为 μm。\n"
        )
    outputs = {}
    if spec.mode != "prepare":
        with _zemax_lock:
            progress(
                "ZOS-API · 等待原生 DLS 与追迹"
                if optimize
                else "ZOS-API · 等待原生对照",
                1,
            )
            native, outputs = zos_runner.run(
                ref,
                zmx,
                spec.mode,
                None if optimize else spec.instance,
                optimize=optimize,
            )
        report.update(native)
    progress("ZOS-API · 打包复核数据", 2)
    stream = BytesIO()
    with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
        archive.writestr("design.zmx", zmx)
        for key, data in export_attachments(export):
            archive.writestr(key, data)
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
                + instructions
                + "结果在新建的 result 目录。可用 --out 指定其他新目录。先看 report.json 的 state 和 checks。mismatch 表示回读不一致。\n"
                + "\n".join(report["notes"])
            ).encode("utf-8-sig"),
        )
        for key, content in outputs.items():
            archive.writestr(key, content)
    return {**report, "zip": b64encode(stream.getvalue()).decode()}
