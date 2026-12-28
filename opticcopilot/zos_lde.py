"""从只读 LDE 快照筛选几何变化，并在原工程的各结构下复核。"""

import math
from hashlib import sha256
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from .design import Limits, Optimization, summary
from .model import Lens, Model
from .zos_compare import ZosCompare, _json, prepare_reference
from .zos_runner import expected_readback, matches

Digest = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]
Cell = Annotated[str, Field(pattern=r"^S[1-9][0-9]{0,2}\.(radius|gap|conic|clear)$")]


# 只取复算所需的报告字段，不接受客户端对匹配、合格或候选的判定。
class Reading(BaseModel, strict=True, allow_inf_nan=False):
    key: str = Field(max_length=80)
    actual: bool | int | float | str


class Stage(BaseModel, strict=True):
    stage: Literal["extension", "file"]
    items: list[Reading] = Field(min_length=1, max_length=8000)


class Connection(BaseModel, strict=True):
    mode: Literal["extension", "standalone"]
    connected: bool
    opticstudio: str = Field(min_length=1, max_length=64)
    instance: int | None = Field(default=None, ge=0)


class SourceFile(BaseModel, strict=True):
    name: str = Field(min_length=1, max_length=260)
    sha256: Digest


class Readback(BaseModel, strict=True):
    connection: Connection
    checks: list[Stage] = Field(min_length=1, max_length=1)
    reference_sha256: Digest
    zmx_sha256: Digest
    rings: int = Field(ge=1, le=32)
    line: int = Field(ge=0, default=0)
    source_file: SourceFile | None = None


class LdeSelection(Model):
    selected: list[Cell] = Field(
        default_factory=list,
        max_length=400,
        description="留空先查看变化。显式指定要复算的单元格，如 S2.gap、S1.radius、S3.conic、S4.clear。",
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
    # 同一物理半径在 LDE 半口径与圆形通光孔径中各记录一次。
    allowed = {
        "Radius mm": "radius",
        "Thickness mm": "gap",
        "Conic": "conic",
        "SemiDiameter mm": "clear",
    }
    changes = []
    blockers = []
    for key, baseline in expected.items():
        if key not in values:
            blockers.append(f"{key} 缺少回读值。")
            continue
        value = values[key]
        if key.endswith(".Outer mm"):
            diameter = values.get(key.replace(".Outer mm", ".SemiDiameter mm"))
            if type(diameter) not in (float, int) or not matches(
                key, float(diameter), value
            ):
                blockers.append(f"{key} 与 LDE 半口径不一致。")
            continue
        if matches(key, baseline, value):
            continue
        face, _, param = key.partition(".")
        if not face.startswith("S") or param not in allowed:
            blockers.append(f"{key} 应为 {baseline}，回读为 {value}。")
            continue
        if type(value) not in (int, float) or not math.isfinite(value):
            blockers.append(f"{key} 不是有效数值。")
            continue
        parameter = allowed[param]
        # ZOS-API 平面半径为零，本地平面用 null 表示。
        changes.append(
            {
                "cell": f"{face}.{parameter}",
                "surface": int(face[1:]),
                "parameter": parameter,
                "before": None if parameter == "radius" and baseline == 0 else baseline,
                "after": None if parameter == "radius" and value == 0 else value,
            }
        )
    return changes, blockers


def _evaluation(lens, plan, rings):
    limits = plan.limits if plan else Limits()
    if plan:
        plan.check_variables(lens)
    limits.check_configurations(lens)
    result = summary(lens, limits, rings)
    rows = []
    for state in result.get("configurations", [result]):
        for line in state["lines"]:
            for field in line["fields"]:
                rows.append(
                    {
                        "configuration": state.get("name", "基准"),
                        "wavelength_nm": line["wavelength_nm"],
                        "efl_mm": line["efl_mm"],
                        "field_deg": field["field_deg"],
                        "rms_um": field["rms_um"],
                        "arrived": field["arrived"],
                        "launched": field["launched"],
                    }
                )
    return {
        "merit": result["merit"],
        "weighted_rms_um": result["weighted_rms_um"],
        "worst_rms_um": max(r["rms_um"] for r in rows),
        "conditions": rows,
        "violations": result["violations"],
    }


def review_lde(lens: Lens, spec: ZosLde):
    report = spec.report
    stage = report.checks[0]
    if (
        not report.connection.connected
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
        raise ValueError("只接受交互扩展或指定 .zos 副本的一次完整回读。")
    if len(set(spec.selected)) != len(spec.selected):
        raise ValueError("重复选择了 LDE 单元格。")
    _, _, ref, _ = prepare_reference(
        lens, ZosCompare(line=report.line, rings=report.rings)
    )
    if (
        ref["zmx_sha256"] != report.zmx_sha256
        or sha256(_json(ref)).hexdigest() != report.reference_sha256
    ):
        raise ValueError("当前处方或参考光线已变化，请重新生成 ZOS-API 对照。")
    changes, blockers = _changes(ref, stage)
    unknown = set(spec.selected) - {row["cell"] for row in changes}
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
        "selected": spec.selected,
        "blockers": blockers,
        "state": "blocked" if blockers else "inspected",
    }
    if blockers or not spec.selected:
        return result
    data = lens.model_dump()
    for row in changes:
        if row["cell"] in spec.selected:
            data["surfaces"][row["surface"] - 1][row["parameter"]] = row["after"]
    rings = spec.plan.limits.verification_rings if spec.plan else report.rings
    result.update(state="blocked", rings=rings)
    try:
        new = Lens.model_validate(data)
        result["before"] = _evaluation(lens, spec.plan, rings)
        result["after"] = _evaluation(new, spec.plan, rings)
    except (ValueError, ArithmeticError) as exc:
        blockers.append(f"几何或本地评价失败，{exc}")
        return result
    blockers.extend(result["after"]["violations"])
    if not blockers:
        result.update(
            state="ready",
            candidate=new.model_dump(),
            candidate_plan=spec.plan.model_dump() if spec.plan else None,
        )
    return result
