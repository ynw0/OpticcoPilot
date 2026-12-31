"""从只读 LDE 快照筛选几何变化，并在原工程的各结构下复核。"""

import math
from hashlib import sha256
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from .design import MAX_OPERANDS, Limits, Optimization, summary
from .jobs import preview_lens, progress
from .model import MAX_WAVELENGTHS, Lens, Model, field_identity
from .zos_compare import ZosCompare, ZosOptimize, _json, local_cases, prepare_reference
from .zos_runner import ASPHERE_TERMS, VARIABLES, expected_readback, field_label, matches, spot_check

Digest = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]
Cell = Annotated[str, Field(pattern=r"^S[1-9][0-9]{0,2}\.(" + "|".join(VARIABLES) + r"|clear)$")]


# 只取复算所需的报告字段，不接受客户端对匹配、合格或候选的判定。
class Reading(BaseModel, strict=True, allow_inf_nan=False):
    key: str = Field(max_length=80)
    actual: bool | int | float | str


class Stage(BaseModel, strict=True):
    stage: Literal["extension", "file", "optimization"]
    items: list[Reading] = Field(min_length=1, max_length=8000)


class Connection(BaseModel, strict=True):
    mode: Literal["extension", "standalone"]
    connected: bool
    opticstudio: str = Field(min_length=1, max_length=64)
    instance: int | None = Field(default=None, ge=0)


class SourceFile(BaseModel, strict=True):
    name: str = Field(min_length=1, max_length=260)
    sha256: Digest


class MfeResult(Model):
    merit: float = Field(ge=0, strict=True)
    values: list[Annotated[float, Field(strict=True)]] = Field(
        min_length=1, max_length=MAX_OPERANDS
    )


class DlsResult(Model):
    before: MfeResult
    after: MfeResult


class NativeRay(Model, strict=True):
    number: int = Field(ge=1)
    error: int
    vignette: int
    xy: list[float] | None = Field(default=None, min_length=2, max_length=2)


class NativeCase(Model, strict=True):
    line: int = Field(ge=0, lt=MAX_WAVELENGTHS)
    field_number: int = Field(ge=1, le=20)
    field_x: float
    field_deg: float
    before: list[NativeRay] = Field(min_length=1, max_length=3169)
    after: list[NativeRay] = Field(min_length=1, max_length=3169)


class NativeTrace(Model, strict=True):
    max_rms_increase_um: float | None = Field(ge=0)
    cases: list[NativeCase] = Field(min_length=1, max_length=20 * MAX_WAVELENGTHS)


class Readback(BaseModel, strict=True):
    connection: Connection
    checks: list[Stage] = Field(min_length=1, max_length=1)
    reference_sha256: Digest
    zmx_sha256: Digest
    rings: int = Field(ge=1, le=32)
    line: int = Field(ge=0, default=0)
    source_file: SourceFile | None = None
    dls: DlsResult | None = None
    native_trace: NativeTrace | None = None


class LdeSelection(Model):
    selected: list[Cell] = Field(
        default_factory=list,
        max_length=400,
        description="留空先查看变化。指定要复算的单元格，如 S2.gap、S1.radius、S3.conic、S4.clear、S5.q0、S6.radius_x、S7.a4。",
    )


class ZosLde(LdeSelection):
    report: Readback
    plan: Optimization | None = None


def _changes(ref, stage):
    expected = expected_readback(ref)
    values = {}
    for reading in stage.items:
        key = reading.key
        if key in values or key not in expected:
            raise ValueError(f"LDE 报告有重复或未知字段 {key}。")
        values[key] = reading.actual
    allowed = {label: key for key, (_, label) in VARIABLES.items()}
    allowed["SemiDiameter mm"] = "clear"
    changes = []
    blockers = []
    for key, baseline in expected.items():
        if key not in values:
            blockers.append(f"{key} 缺少回读值。")
            continue
        value = values[key]
        if key.endswith(".Outer mm"):
            # 仅由固定半口径生成的同心外圆与 DIAM 联动。
            diameter = values.get(key.replace(".Outer mm", ".SemiDiameter mm"))
            if type(diameter) not in (float, int) or not matches(
                key, float(diameter), value
            ):
                blockers.append(f"{key} 与 LDE 半口径不一致。")
            continue
        if matches(key, baseline, value):
            continue
        face, _, param = key.partition(".")
        parameter = allowed.get(param)
        if not face.startswith("S") or not parameter or (
            parameter.startswith("a") and parameter not in ASPHERE_TERMS and expected[face + ".Type"] != "Toroidal"
        ):
            blockers.append(f"{key} 应为 {baseline}，回读为 {value}。")
            continue
        if type(value) not in (int, float) or not math.isfinite(value):
            blockers.append(f"{key} 不是有效数值。")
            continue
        # ZOS-API 平面半径为零，本地平面用 null 表示。
        radius = parameter in ("radius", "radius_x")
        changes.append(
            {
                "cell": f"{face}.{parameter}",
                "surface": int(face[1:]),
                "parameter": parameter,
                "before": None if radius and baseline == 0 else baseline,
                "after": None if radius and value == 0 else value,
            }
        )
    return changes, blockers


def _evaluation(lens, plan, rings, *, mfe=False):
    limits = plan.limits if plan else Limits()
    if plan:
        plan.check_variables(lens)
    limits.check_configurations(lens)
    result = summary(lens, limits, rings)
    rows = []
    for state in result.get("configurations", [result]):
        for line in state["lines"]:
            for field in line["fields"]:
                axes = {}
                if lens.has_toroid:
                    for axis in ("x", "y"):
                        focus = line.get("paraxial_axes", {}).get(axis, {})
                        axes[f"efl_{axis}_mm"] = focus.get("efl_mm")
                        axes[f"rms_{axis}_um"] = field[f"rms_{axis}_um"]
                rows.append(
                    {
                        "configuration": state.get("name", "基准"),
                        "wavelength_nm": line["wavelength_nm"],
                        "efl_mm": line["efl_mm"],
                        **axes,
                        **field_identity(field),
                        "rms_um": field["rms_um"],
                        "arrived": field["arrived"],
                        "launched": field["launched"],
                    }
                )
    return {
        **({"values": [r["value"] for r in result["operands"]]} if mfe else {}),
        "merit": result["merit"],
        "weighted_rms_um": result["weighted_rms_um"],
        "worst_rms_um": max(r["rms_um"] for r in rows),
        "conditions": rows,
        "violations": result["violations"],
    }


def review_lde(lens: Lens, spec: ZosLde):
    progress("ZOS-API · 核对回读来源和变量", 0)
    report = spec.report
    stage = report.checks[0]
    optimize = stage.stage == "optimization"
    if (
        not report.connection.connected
        or optimize != (report.dls is not None)
        or (
            optimize
            and (
                report.connection.mode != "standalone" or report.source_file is not None
            )
        )
        or (
            stage.stage == "extension"
            and (
                report.connection.mode != "extension" or report.source_file is not None
            )
        )
        or (
            stage.stage == "file"
            and (report.connection.mode != "standalone" or report.source_file is None)
        )
    ):
        raise ValueError("只接受交互扩展、指定 .zos 副本或原生优化的一次完整回读。")
    if len(set(spec.selected)) != len(spec.selected):
        raise ValueError("重复选择了 LDE 单元格。")
    if optimize:
        if not spec.plan or spec.selected:
            raise ValueError(
                "原生 DLS 必须按原方案整组复核，传入 plan 并留空 selected。"
            )
        if report.native_trace is None:
            raise ValueError(
                "缺少原生 DLS 优化前后的逐光线记录，请用当前版本重新生成优化包。"
            )
        settings = ZosOptimize(
            plan=spec.plan,
            line=report.line,
            rings=report.rings,
            max_rms_increase_um=report.native_trace.max_rms_increase_um,
        )
    else:
        settings = ZosCompare(line=report.line, rings=report.rings)
    _, _, ref, _ = prepare_reference(lens, settings)
    if (
        ref["zmx_sha256"] != report.zmx_sha256
        or sha256(_json(ref)).hexdigest() != report.reference_sha256
    ):
        if optimize:
            raise ValueError(
                "当前处方、优化方案、RMS 增量上限或参考光线已变化，请重新生成优化包。"
            )
        raise ValueError("当前处方或参考光线已变化，请重新生成 ZOS-API 对照。")
    changes, blockers = _changes(ref, stage)
    selected = spec.selected
    if optimize:
        job, native = ref["optimization"], report.dls
        if any(
            len(r.values) != len(job["rows"]) for r in (native.before, native.after)
        ):
            raise ValueError("原生 MFE 结果缺行或多行。")
        allowed = {f"S{v.surface}.{v.parameter}" for v in spec.plan.variables}
        selected = [c["cell"] for c in changes]
        for cell in sorted(set(selected) - allowed):
            blockers.append(f"原生 DLS 修改了未授权的单元格 {cell}。")
        if not changes:
            blockers.append("原生 DLS 未返回可分辨的变量变化。")
    unknown = set(selected) - {row["cell"] for row in changes}
    if unknown:
        raise ValueError("所选单元格无对应变化，" + "、".join(sorted(unknown)))
    result = {
        "source": {
            "stage": stage.stage,
            "connection": report.connection.model_dump(),
            "reference_sha256": report.reference_sha256,
            "zmx_sha256": report.zmx_sha256,
            "source_file": report.source_file.model_dump()
            if report.source_file
            else None,
        },
        "changes": changes,
        "selected": selected,
        "blockers": blockers,
        "state": "blocked" if blockers else "inspected",
    }
    if blockers or not selected:
        return result
    data = lens.model_dump()
    for row in changes:
        if row["cell"] in selected:
            data["surfaces"][row["surface"] - 1][row["parameter"]] = row["after"]
    rings = spec.plan.limits.verification_rings if spec.plan else report.rings
    result.update(state="blocked", rings=rings)
    try:
        new = Lens.model_validate(data)
        progress("ZOS-API · 复算回读处方", 1)
        preview_lens(new, "ZOS-API 回读复核中")
        result["before"] = _evaluation(lens, spec.plan, rings, mfe=optimize)
        result["after"] = _evaluation(new, spec.plan, rings, mfe=optimize)
        if optimize:
            # 验证环数可能与原生瞳点不同。始终复用原始瞳坐标，不相信报告中的统计值。
            local_after, _ = local_cases(new, ref["pupil"])
            cases = [case.model_dump() for case in report.native_trace.cases]
            result["spot_check"] = spot_check(ref, cases, local_after)
    except (ValueError, ArithmeticError) as exc:
        blockers.append(f"几何或本地评价失败，{exc}")
        return result
    if optimize:
        result["optimization"] = job
        result["dls"] = native.model_dump()
        result["source"]["plan_sha256"] = job["plan_sha256"]
        blockers.extend(result["spot_check"]["issues"])
        increase = settings.max_rms_increase_um
        if increase is not None and rings != report.rings:
            for a, b in zip(
                result["before"]["conditions"],
                result["after"]["conditions"],
                strict=True,
            ):
                delta = b["rms_um"] - a["rms_um"]
                if delta > increase:
                    blockers.append(
                        f"{field_label(b)} / {b['wavelength_nm']:g} nm 本地 {rings} 环 RMS 增加 {delta:.8g} μm，超过允许增量 {increase:g} μm。"
                    )
        if native.after.merit >= native.before.merit:
            blockers.append("原生 MFE 评价值未降低。")
        if result["after"]["merit"] >= result["before"]["merit"]:
            blockers.append("本地复算的评价值未降低。")
    result["worst_rms_increased"] = (
        result["after"]["worst_rms_um"] > result["before"]["worst_rms_um"]
    )
    blockers.extend(result["after"]["violations"])
    if not blockers:
        result.update(
            state="ready",
            candidate=new.model_dump(),
            candidate_plan=spec.plan.model_dump() if spec.plan else None,
        )
    return result
