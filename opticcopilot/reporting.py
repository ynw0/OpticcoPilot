"""可复算光学报告及在同一系统条件下比较两个已经保存的镜头。"""

import hashlib
import json
from datetime import UTC, datetime
from importlib.metadata import version
from typing import Literal

from pydantic import Field

from .design import Limits, _single_summary, resolved_configurations
from .jobs import progress
from .model import Lens, Model, Positive, field_identity, require_coaxial, require_transmissive


class VersionInfo(Model):
    id: str | None = Field(default=None, max_length=120)
    branch: str | None = Field(default=None, max_length=80)
    reason: str | None = Field(default=None, max_length=2000)
    state: Literal["saved", "dirty", "unsaved"] = "unsaved"


class ReportSpec(Model):
    version: VersionInfo = Field(default_factory=VersionInfo)
    project_requirements: dict | None = Field(
        default=None, description="项目需求记录，仅作为溯源附件，不代替显式验收约束"
    )
    rings: int = Field(default=8, ge=2, le=64)
    grid: Literal[64, 128, 256, 512] = 128
    frequency_lp_mm: Positive = 100
    limits: Limits | None = Field(default=None, description="空值表示没有声明验收要求")


class VersionCompareSpec(Model):
    other: Lens
    report: ReportSpec = Field(default_factory=ReportSpec)
    other_version: VersionInfo = Field(default_factory=VersionInfo)


def fingerprint(lens: Lens):
    canonical = json.dumps(
        lens.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _mtf_at(item, frequency):
    if item["at_lp_mm"] == frequency:
        return item["value"]
    return next(
        (
            sample["value"]
            for sample in item.get("samples", [])
            if sample["frequency"] == frequency
        ),
        None,
    )


def _condition_rows(name, lines, frequency):
    rows, missing = [], []
    for line in lines:
        for field in line["fields"]:
            rows.append(
                {
                    "configuration": name,
                    "wavelength_nm": line["wavelength_nm"],
                    **field_identity(field),
                    "efl_mm": line["efl_mm"],
                    "bfl_mm": line["bfl_mm"],
                    "epd_mm": line["epd_mm"],
                    "rms_um": field["rms_um"],
                    "r80_um": field["ee80_um"],
                    "geo_um": field["geo_um"],
                    "distortion_pct": field.get("distortion_pct"),
                    "image_height_mm": field["image_height_mm"],
                    "chief_angle_deg": field["chief"]["angle_deg"]
                    if field["chief"]
                    else None,
                    "arrived": field["arrived"],
                    "launched": field["launched"],
                    "ray_fraction": field["arrived"] / field["launched"],
                    "mean_intensity": field["mean_intensity"],
                    "mtf_t": _mtf_at(field["mtf"]["T"], frequency),
                    "mtf_s": _mtf_at(field["mtf"]["S"], frequency),
                }
            )
            for axis in ("T", "S"):
                if rows[-1]["mtf_" + axis.lower()] is None:
                    bounds = field["mtf"][axis]["range_lp_mm"]
                    missing.append({
                        "configuration": name, **field_identity(field),
                        "wavelength_nm": line["wavelength_nm"], "axis": axis,
                        "range_lp_mm": bounds,
                        "reason": "主光线未通过" if field["chief"] is None else "观察频率超出采样范围",
                    })
    return rows, missing


def _worst(rows):
    metrics = (
        ("rms_um", max, abs),
        ("r80_um", max, abs),
        ("geo_um", max, abs),
        ("distortion_pct", max, abs),
        ("ray_fraction", min, float),
        ("mean_intensity", min, float),
        ("mtf_t", min, float),
        ("mtf_s", min, float),
    )
    worst = {}
    for metric, order, key in metrics:
        available = [r for r in rows if r[metric] is not None]
        if available:
            row = order(available, key=lambda r: key(r[metric]))
            worst[metric] = {**field_identity(row), "configuration": row["configuration"],
                             "wavelength_nm": row["wavelength_nm"], metric: row[metric]}
        else:
            worst[metric] = None
    return worst


def professional_report(lens: Lens, spec: ReportSpec):
    """同一采样条件下逐结构追迹、评价函数、约束核算与最差工况汇总。"""
    require_coaxial(lens, "同轴专业多图报告")
    require_transmissive(lens, "专业多图报告")
    limits = spec.limits or Limits()
    configs = resolved_configurations(limits.configurations)
    states, rows, missing = [], [], []
    for i, cfg in enumerate([None, *configs], 1):
        name = cfg.name if cfg else "基准"
        progress("工程报告 · " + name, i, len(configs) + 1)
        local = cfg.local_limits(limits) if cfg else limits
        state = {
            "name": name,
            "weight": cfg.weight if cfg else 1,
            "configuration_input": cfg.model_dump() if cfg else None,
        }
        try:
            evaluated = cfg.build(lens) if cfg else lens
            state["lens"] = evaluated.model_dump(mode="json")
            state["lens_sha256"] = fingerprint(evaluated)
            data = _single_summary(
                evaluated,
                local,
                spec.rings,
                observation=spec.frequency_lp_mm,
                grid=spec.grid,
                report=True,
                configuration=name.strip(),
            )
            if spec.limits is None:
                # 缺少验收规范时保留实测量，不把优化器默认门限当作用户要求。
                data["requirements"], data["violations"] = {}, []
            conditions, gaps = _condition_rows(name, data["lines"], spec.frequency_lp_mm)
            missing.extend(gaps)
            rows.extend(conditions)
            state.update(
                evaluation=data,
                constraints_status=(
                    "not_declared"
                    if spec.limits is None
                    else "violated"
                    if data["violations"]
                    else "satisfied"
                ),
                worst=_worst(conditions),
            )
        except (ValueError, ArithmeticError) as exc:
            state.update(constraints_status="not_evaluated", error=str(exc))
        states.append(state)

    executed = not any("error" in s for s in states)
    expected = 2 * len(states) * len(lens.fields) * len(lens.wavelengths)
    measured = 2 * len(rows) - len(missing)
    status = (
        "not_evaluated"
        if not executed
        else "not_declared"
        if spec.limits is None
        else "violated"
        if any(s["constraints_status"] == "violated" for s in states)
        else "satisfied"
    )
    return {
        "format": "opticcopilot.engineering-report/1",
        "generated_at": datetime.now(UTC).isoformat(),
        "engines": {
            name: version(name)
            for name in ("opticcopilot", "optiland", "numpy", "scipy")
        },
        "input": {
            "lens": lens.model_dump(mode="json"),
            "args": spec.model_dump(mode="json"),
        },
        "lens_sha256": fingerprint(lens),
        "sampling": {
            "distribution": "hexapolar",
            "cone_sampling": lens.cone_sampling if lens.aperture_type == "objectCone" else None,
            "rings": spec.rings,
            "fft_grid": spec.grid,
            "frequency_lp_mm": spec.frequency_lp_mm,
            "distortion_reference": "f-tan" if lens.has_axial_y_fields else None,
            "spot_reference": "centroid",
        },
        "constraints_status": status,
        "execution_complete": executed,
        "mtf_coverage": {"measured": measured, "expected": expected, "missing": missing},
        "complete": executed and measured == expected,
        "states": states,
        "conditions": rows,
        "worst": _worst(rows),
    }


# 系统工况取参考版本，保留被比较版本自己的曲面、光阑所在面和求解规则。
_CONDITIONS = (
    "epd",
    "aperture_type",
    "aperture_value",
    "cone_sampling",
    "fno_axis",
    "working_fno_line",
    "environment",
    "polarization",
    "agf_absorption",
    "field_weights",
    "wavelength_weights",
    "object_distance_mm",
    "aiming",
    "wavelengths",
    "fields",
    "fields_x",
    "field_type",
    "field_reference_line",
)


def _changes(before: Lens, after: Lens):
    a, b = before.model_dump(mode="json"), after.model_dump(mode="json")
    system = [
        {"parameter": key, "before": value, "after": b[key]}
        for key, value in a.items()
        if key != "surfaces" and value != b[key]
    ]
    surfaces = []
    for i in range(max(len(a["surfaces"]), len(b["surfaces"]))):
        old = a["surfaces"][i] if i < len(a["surfaces"]) else None
        new = b["surfaces"][i] if i < len(b["surfaces"]) else None
        if old != new:
            surfaces.append(
                {
                    "surface": i + 1,
                    "changes": [
                        {
                            "parameter": k,
                            "before": (old or {}).get(k),
                            "after": (new or {}).get(k),
                        }
                        for k in (old or new)
                        if (old or {}).get(k) != (new or {}).get(k)
                    ],
                    "kind": "added"
                    if old is None
                    else "removed"
                    if new is None
                    else "changed",
                }
            )
    return {"surface_match": "position", "system": system, "surfaces": surfaces}


def on_reference_conditions(lens: Lens, other: Lens):
    """统一系统工况，保留各自的面序、光阑位置与求解。"""
    if other.wavelengths != lens.wavelengths and any(
        isinstance(s.n, list) for s in other.surfaces
    ):
        raise ValueError(
            "两个版本的波长表不同，比较版本含逐波长折射率；不能将折射率数组解释为另一组波长。"
        )
    common = lens.model_dump(mode="json", include=set(_CONDITIONS))
    data = other.model_dump(mode="json")
    data.update(common)
    try:
        compared = Lens.model_validate(data)
    except ValueError as exc:
        raise ValueError(f"比较版本不能在参考版本工况下复算：{exc}") from exc
    return compared, common


def version_compare(lens: Lens, spec: VersionCompareSpec):
    """参考版本给出共同对象、波长、视场、孔径、采样与约束。"""
    require_coaxial(lens, "同轴版本复算比较")
    require_transmissive(lens, "版本复算比较")
    other = spec.other
    require_coaxial(other, "同轴版本复算比较")
    require_transmissive(other, "版本复算比较")
    compared, common = on_reference_conditions(lens, other)
    before = professional_report(lens, spec.report)
    after = professional_report(
        compared, spec.report.model_copy(update={"version": spec.other_version})
    )
    key = lambda r: (r["configuration"], r["wavelength_nm"], r["field_number"])
    new_rows = {key(r): r for r in after["conditions"]}
    metrics = (
        "efl_mm",
        "bfl_mm",
        "rms_um",
        "r80_um",
        "geo_um",
        "distortion_pct",
        "ray_fraction",
        "mean_intensity",
        "mtf_t",
        "mtf_s",
    )
    rows = []
    for old in before["conditions"]:
        if (new := new_rows.get(key(old))) is None:
            continue
        rows.append(
            {
                "configuration": old["configuration"],
                "wavelength_nm": old["wavelength_nm"],
                **field_identity(old),
                "metrics": {
                    metric: {
                        "before": old[metric],
                        "after": new[metric],
                        "delta": None
                        if old[metric] is None or new[metric] is None
                        else new[metric] - old[metric],
                    }
                    for metric in metrics
                },
            }
        )
    return {
        "format": "opticcopilot.version-comparison/1",
        "original_hashes": {"before": fingerprint(lens), "after": fingerprint(other)},
        "original_other": other.model_dump(mode="json"),
        "common_conditions": common,
        "differences": _changes(lens, other),
        "before": before,
        "after": after,
        "conditions": rows,
        "complete": before["complete"] and after["complete"],
    }
