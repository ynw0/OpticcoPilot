"""Design-intent review: no optical parameters are inferred from absent input."""

import re
from collections import defaultdict
from typing import Literal

from pydantic import Field

from .assembly import BoreFields
from .model import Model

Metric = Literal[
    "EFL",
    "BFL",
    "IMGDIST",
    "FOCUS_OFFSET",
    "TTL",
    "EPD",
    "FNO",
    "WFNO",
    "SFNO",
    "TFNO",
    "NA",
    "magnification",
    "object_distance",
    "working_distance",
    "object_height",
    "image_height",
    "field_angle",
    "wavelength",
    "RMS",
    "R80",
    "GEO",
    "WFE",
    "MTFT",
    "MTFS",
    "MECS",
    "MECT",
    "MECA",
    "POLYT",
    "POLYS",
    "frequency",
    "DIST",
    "PASS",
    "FLUX",
    "STREHL",
    "CRA",
    "chief_height",
    "edge_thickness",
    "gap",
    "min_gap",
    "min_thickness",
    "min_rim",
    "spacer_capacity",
    "bore_gap",
    "axial_span",
    "clear_aperture",
    "assembly_diameter",
    "mass",
    "yield_rate",
    "temperature",
    "pressure",
    "element_count",
    "other",
]

# Each pair is (canonical unit, factors converting explicit input units).
_LENGTH = {"mm": 1, "cm": 10, "m": 1000, "um": 1e-3, "nm": 1e-6}
_WAVE = {"nm": 1, "um": 1000, "mm": 1e6}
_SPOT = {"um": 1, "mm": 1000, "nm": 1e-3}
_ANGLE = {"deg": 1, "rad": 57.29577951308232}
_RATIO = {"1": 1, "%": 0.01}
_UNITS = {
    **dict.fromkeys(
        (
            "EFL",
            "BFL",
            "IMGDIST",
            "FOCUS_OFFSET",
            "TTL",
            "EPD",
            "object_distance",
            "working_distance",
            "object_height",
            "image_height",
            "chief_height",
            "edge_thickness",
            "gap",
            "min_gap",
            "min_thickness",
            "min_rim",
            "spacer_capacity",
            "bore_gap",
            "axial_span",
            "clear_aperture",
            "assembly_diameter",
        ),
        ("mm", _LENGTH),
    ),
    **dict.fromkeys(("RMS", "R80", "GEO"), ("um", _SPOT)),
    **dict.fromkeys(("field_angle", "CRA"), ("deg", _ANGLE)),
    **dict.fromkeys(
        (
            "MTFT",
            "MTFS",
            "MECS",
            "MECT",
            "MECA",
            "POLYT",
            "POLYS",
            "PASS",
            "FLUX",
            "STREHL",
            "NA",
            "FNO",
            "WFNO",
            "SFNO",
            "TFNO",
            "magnification",
            "element_count",
        ),
        ("1", _RATIO),
    ),
    "object_distance": ("mm", {**_LENGTH, "km": 1e6}),
    "mass": ("g", {"g": 1, "kg": 1000, "mg": 1e-3}),
    "yield_rate": ("1", _RATIO),
    "wavelength": ("nm", _WAVE),
    "WFE": ("waves", {"waves": 1}),
    "DIST": ("%", {"%": 1, "1": 100}),
    "frequency": ("lp/mm", {"lp/mm": 1, "lp/cm": 0.1, "lp/m": 0.001}),
    "temperature": ("C", {"C": 1}),
    "pressure": ("atm", {"atm": 1, "Pa": 1 / 101325, "kPa": 1 / 101.325}),
}
_ALIASES = {
    "μm": "um",
    "µm": "um",
    "微米": "um",
    "毫米": "mm",
    "厘米": "cm",
    "米": "m",
    "千米": "km",
    "公里": "km",
    "克": "g",
    "千克": "kg",
    "毫克": "mg",
    "纳米": "nm",
    "°": "deg",
    "度": "deg",
    "弧度": "rad",
    "λ": "waves",
    "波": "waves",
    "波数": "waves",
    "无量纲": "1",
    "倍": "1",
    "x": "1",
    "X": "1",
    "×": "1",
    "％": "%",
    "℃": "C",
    "°C": "C",
    "lp /mm": "lp/mm",
    "线对/mm": "lp/mm",
}
Relation = Literal["=", "<=", ">=", "<", ">", "range", "±", "include", "text"]
Priority = Literal["hard", "target", "unspecified"]


class Criterion(BoreFields):
    metric: Metric
    name: str = Field(min_length=1)
    scope: str = ""
    relation: Relation
    priority: Priority
    configuration: str | None = Field(default=None, min_length=1, pattern=r"\S")
    surface: int | None = Field(default=None, ge=1)
    field_number: int | None = Field(default=None, ge=1, description="明确指定的系统场号，从 1 开始")
    field_deg: float | None = Field(default=None, gt=-90, lt=90, description="物方 Y 场角 °")
    wavelength_nm: float | None = Field(default=None, gt=0)
    frequency_lp_mm: float | None = Field(default=None, gt=0, description="该行 MTF 的观察频率")
    inner_radius_mm: float | None = Field(default=None, ge=0, description="边缘环带或隔圈内半径 mm")
    outer_radius_mm: float | None = Field(default=None, gt=0, description="隔圈外半径 mm")
    weight: float | None = Field(default=None, gt=0)
    scale: float | None = Field(default=None, gt=0, description="按归一单位填写的残差尺度")
    value: float | list[float] | str | None = None
    upper: float | None = None
    unit: str = ""
    upper_unit: str | None = Field(default=None, description="范围上限或 ± 公差有不同单位时填写")
    source: str = ""
    source_image: int | None = Field(default=None, ge=1, description="引用的原图序号，从 1 开始")


class Adjustable(Model):
    parameter: str = Field(min_length=1)
    surface: int | None = Field(default=None, ge=1)
    lower: float | None = None
    upper: float | None = None
    unit: str = ""
    choices: list[str] = Field(default_factory=list)
    scope: str = ""
    source: str = ""
    source_image: int | None = Field(default=None, ge=1, description="引用的原图序号，从 1 开始")


class RequirementsDraft(Model):
    purpose: str = ""
    requirements: list[Criterion] = Field(default_factory=list)
    variables: list[Adjustable] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)


class RequirementsRecord(Model):
    source_text: str
    source_images: list[str] = Field(default_factory=list)
    draft: RequirementsDraft
    confirmed: bool = False


def _unit(unit):
    unit = unit.strip()
    return _ALIASES.get(unit, unit)


def _normal(value, unit, specification):
    unit = _unit(unit)
    if not unit:
        raise ValueError("未注明单位（无量纲请写 1）")
    if specification is None:
        return value, unit
    canonical, factors = specification
    if unit not in factors:
        raise ValueError(f"单位 {unit} 未能转换为 {canonical}")
    return value * factors[unit], canonical


def _bounds(row):
    op, value, upper = row["relation"], row["value"], row["upper"]
    if isinstance(value, (str, list)) or value is None:
        return None
    if op == "=":
        return value, True, value, True
    if op in (">=", ">"):
        return value, op == ">=", float("inf"), False
    if op in ("<=", "<"):
        return -float("inf"), False, value, op == "<="
    if op == "range" and upper is not None:
        return value, True, upper, True
    if op == "±" and upper is not None:
        return value - upper, True, value + upper, True
    return None


def _source_issue(row):
    """Reject cross-column transfers, including when confirming an older draft."""
    if row.relation == "text":
        return
    quote = row.source.upper()
    axial = row.metric in ("IMGDIST", "BFL", "FOCUS_OFFSET")
    if axial or row.metric in ("EPD", "clear_aperture"):
        diameter = re.search(r"[ΦØ⌀]|口径|直径|外径", quote)
        housing = re.search(r"加结构|含结构|带结构|外径|镜筒直径", quote)
        if diameter and housing and not re.search(r"BFL|EPD|后焦|入瞳|像面", quote):
            return "引用的是带结构口径，请改用 assembly_diameter 或更正引用。"
        if axial and diameter and not re.search(r"后焦|像距|像面|BFL", quote):
            return "口径或直径不能作为后焦或焦面距离，请重新引用对应行。"
        if row.metric == "BFL" and re.search(r"机械后焦|原结构|法兰距", quote) and not re.search(r"近轴|BFL", quote):
            return "后焦基准未明确，请核对原结构参考值。机械距离用 IMGDIST 并指定起始面顶点。"
        if row.metric == "IMGDIST" and row.surface is None:
            return "请确认量至像面的机械距离从哪一面顶点起算。"
    if re.search(r"[%％]", quote) and re.search(r"公差|[%％]\s*[<>＞＜]", quote):
        if row.metric == "yield_rate" and not re.search(r"良率|通过率|合格率|成品率|YIELD", quote):
            return "公差百分比的含义待核对，请明确良率及对应的合格条件。"
        if row.metric in ("frequency", "PASS", "MTFT", "MTFS", "POLYT", "POLYS", "MECA", "MECS", "MECT") and not re.search(
            r"MTF|LP/MM|线对|光线通过", quote
        ):
            return "公差栏百分比不能直接作为 MTF、空间频率或光线通过率，请分别确认。"


def validate_requirements(record: RequirementsRecord):
    """Normalize explicit units and detect contradictory hard constraints in identical scopes.

    Source evidence and review status are separate from numerical feasibility.
    """
    draft = record.draft
    missing = [s.strip() for s in draft.missing if s.strip()]
    conflicts = [s.strip() for s in draft.conflicts if s.strip()]
    notices = []
    groups = defaultdict(list)
    normalized = []
    if not draft.purpose.strip():
        missing.append("系统用途/设计目的")
    if not draft.requirements:
        missing.append("尚未提供具体设计指标")

    def evidence(label, item):
        source = item.source
        if item.source_image is not None:
            if item.source_image > len(record.source_images) or not source.strip():
                return "图片编号无效或缺少该行转录，请对照原图补充。"
            caption = record.source_images[item.source_image - 1]
            notices.append(f"{label} · 图 {item.source_image} {caption} · 转录「{source}」"
                           + ("（需求表已审阅）" if record.confirmed else "，请核对行名、原值和单位。"))
        elif not source.strip() or source not in record.source_text:
            notices.append(
                f"{label}：未找到原始用户逐字依据"
                + ("（已由工程师审阅）" if record.confirmed else "，请核对或补充。")
            )

    for i, criterion in enumerate(draft.requirements, 1):
        label = f"指标 {i} {criterion.name}"
        issue = evidence(label, criterion) or _source_issue(criterion)
        row = criterion.model_dump()
        if criterion.priority == "unspecified":
            missing.append(f"{label}：尚未确认是硬约束还是优化目标")
        try:
            if criterion.upper_unit and criterion.relation not in ("range", "±"):
                raise ValueError("仅范围或公差可指定上限单位")
            criterion.check_bore(criterion.metric == "bore_gap")
            if criterion.metric == "bore_gap" and (criterion.surface is None or criterion.relation != ">="):
                raise ValueError("镜筒间隙需要镜片前面号和 ≥ 下限")
            if criterion.metric == "spacer_capacity":
                if not criterion.inner_radius_mm or not criterion.outer_radius_mm or criterion.inner_radius_mm >= criterion.outer_radius_mm:
                    raise ValueError("请指定正数隔圈内半径和更大的外半径")
            elif criterion.outer_radius_mm is not None:
                raise ValueError("仅 spacer_capacity 使用隔圈外半径")
            elif criterion.inner_radius_mm is not None and criterion.metric != "min_rim":
                raise ValueError("仅 min_rim 和 spacer_capacity 使用内半径")
            if criterion.relation == "text":
                if not isinstance(criterion.value, str) or not criterion.value.strip():
                    raise ValueError("缺少文字条件")
                if criterion.upper is not None:
                    raise ValueError("文字条件不可设置数值上限")
            else:
                if criterion.relation == "include":
                    if not isinstance(criterion.value, list) or not criterion.value:
                        raise ValueError("集合指标需要明确数值列表")
                    row["value"] = [
                        _normal(v, criterion.unit, _UNITS.get(criterion.metric))[0]
                        for v in criterion.value
                    ]
                    row["unit"] = _normal(
                        criterion.value[0], criterion.unit, _UNITS.get(criterion.metric)
                    )[1]
                else:
                    if not isinstance(criterion.value, (int, float)):
                        raise ValueError("缺少明确数值")
                    row["value"], row["unit"] = _normal(
                        criterion.value, criterion.unit, _UNITS.get(criterion.metric)
                    )
                if criterion.metric == "bore_gap" and not 0 <= row["value"] < criterion.inner_diameter_mm/2:
                    raise ValueError("镜筒单边间隙下限须非负且小于镜筒内半径")
                if criterion.relation in ("range", "±"):
                    if criterion.upper is None:
                        raise ValueError("缺少范围上限或 ± 公差")
                    row["upper"], upper_unit = _normal(
                        criterion.upper, criterion.upper_unit or criterion.unit, _UNITS.get(criterion.metric)
                    )
                    if upper_unit != row["unit"]:
                        raise ValueError("上下限单位无法统一")
                    row["upper_unit"] = upper_unit
                    if criterion.relation == "range" and row["value"] > row["upper"]:
                        conflicts.append(f"{label}：范围下限大于上限")
                    elif criterion.relation == "±" and row["upper"] < 0:
                        conflicts.append(f"{label}：± 公差不得为负")
                elif criterion.upper is not None:
                    raise ValueError("仅范围和 ± 公差指标允许上限字段")
            if issue:
                row["review_issue"] = issue
                raise ValueError(issue)
        except ValueError as exc:
            missing.append(f"{label}：{exc}")
            row["normalized"] = False
        else:
            row["normalized"] = True
            bounds = _bounds(row)
            # Other metrics stay distinct by human-readable name. Matching scopes only;
            # cross-scope assumptions would introduce constraints not in user requirements.
            key = (
                criterion.metric
                if criterion.metric != "other"
                else criterion.name.casefold(),
                (criterion.scope.strip().casefold(), (criterion.configuration or "").strip(), criterion.surface,
                 criterion.field_number, criterion.field_deg, criterion.wavelength_nm, criterion.frequency_lp_mm, criterion.inner_radius_mm, criterion.outer_radius_mm,
                 *(row[k] for k in BoreFields.model_fields)),
                row["unit"],
            )
            if criterion.priority == "hard" and bounds is not None:
                groups[key].append((label, bounds))
        normalized.append(row)

    for (metric, scope, unit), pairs in groups.items():
        if len(pairs) < 2:
            continue
        lower = max(bounds[0] for _, bounds in pairs)
        upper = min(bounds[2] for _, bounds in pairs)
        include_lower = all(bounds[1] for _, bounds in pairs if bounds[0] == lower)
        include_upper = all(bounds[3] for _, bounds in pairs if bounds[2] == upper)
        if lower > upper or (lower == upper and not (include_lower and include_upper)):
            description = " ".join(str(v) for v in scope if v is not None and v != "")
            conflicts.append(
                f"{metric} {description or '未指定工况'} ({unit})：硬约束无交集，"
                + "、".join(label for label, _ in pairs)
            )

    variables = []
    for i, variable in enumerate(draft.variables, 1):
        label = f"可调变量 {i} {variable.parameter}"
        issue = evidence(label, variable)
        row = variable.model_dump()
        row["normalized"] = False
        if issue:
            row["review_issue"] = issue
            missing.append(f"{label}：{issue}")
        elif variable.choices:
            if variable.lower is not None or variable.upper is not None:
                conflicts.append(f"{label}：离散候选与连续边界同时指定")
        else:
            if variable.lower is None or variable.upper is None:
                missing.append(f"{label}：缺少明确变量上下界")
            else:
                parameter = variable.parameter.strip().lower()
                specification = (
                    ("mm", _LENGTH)
                    if parameter in ("radius", "radius_x", "gap", "clear", "object_distance")
                    else ("1", _RATIO)
                    if parameter == "conic"
                    else None
                )
                try:
                    row["lower"], row["unit"] = _normal(
                        variable.lower, variable.unit, specification
                    )
                    row["upper"] = _normal(
                        variable.upper, variable.unit, specification
                    )[0]
                except ValueError as exc:
                    missing.append(f"{label}：{exc}")
                else:
                    row["normalized"] = True
                    if row["lower"] > row["upper"]:
                        conflicts.append(f"{label}：下界大于上界")
        variables.append(row)

    return {
        "record": record.model_dump(),
        "normalized_requirements": normalized,
        "normalized_variables": variables,
        "missing": list(dict.fromkeys(missing)),
        "conflicts": list(dict.fromkeys(conflicts)),
        "notices": notices,
        "ready": not missing and not conflicts and (record.confirmed or not notices),
        "notice": "这是需求审阅，不是求解成功或像质达标判定；未指定条件与未验证需求不得自动视为满足。",
    }
