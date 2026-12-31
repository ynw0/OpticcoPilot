"""把工程师确认的设计要求与当前评价表对照，返回可编辑的副本。"""

from pydantic import Field, ValidationError

from .assembly import BoreFields
from .design import MAX_OPERANDS, MTF_METRICS, Limits, Operand, Optimization, Variable, summary
from .model import Lens, Model
from .requirements import RequirementsRecord, validate_requirements


class WizardSettings(Model):
    evaluate: bool = Field(default=False, description="在当前设计上按方案中的复核环数复算草案")


class MeritWizard(WizardSettings):
    record: RequirementsRecord
    plan: Optimization = Field(default_factory=Optimization)


_METRICS = {
    **{name: name for name in (
        "EFL", "BFL", "IMGDIST", "FOCUS_OFFSET", "TTL", "EPD", "FNO", "RMS", "R80", "GEO", "WFE", "MTFT", "MTFS",
        "WFNO", "SFNO", "TFNO",
        "MECS", "MECT", "MECA", "POLYT", "POLYS", "DIST", "PASS", "FLUX", "STREHL", "CRA",
    )},
    "chief_height": "CHIEF", "edge_thickness": "EDGE", "gap": "GAP", "min_gap": "MINGAP",
    "min_thickness": "MINTH", "min_rim": "MINEDGE", "axial_span": "AXSPAN", "spacer_capacity": "SPACER",
    "bore_gap": "BOREGAP",
}
_SELECTORS = ("configuration", "surface", "field_number", "field_deg", "wavelength_nm", "frequency_lp_mm",
              "inner_radius_mm", "outer_radius_mm", *BoreFields.model_fields)


def _criteria(lens, row):
    if not row["normalized"]:
        raise ValueError("请先核对数值、单位及公差。")
    if row["priority"] == "unspecified":
        raise ValueError("须区分硬约束和优化目标。")
    metric = _METRICS.get(row["metric"])
    if not metric:
        raise ValueError("该指标没有直接等价的评价行，保留原要求。")
    relation = row["relation"]
    if relation not in ("=", ">=", "<=", "±", "range"):
        raise ValueError("仅映射等式、含端点的不等式、区间和 ± 公差。")
    scope = row["scope"].strip()
    selector = {k: row[k] for k in _SELECTORS}
    if selector["field_deg"] is not None and (selector["field_number"] is not None or lens.field_type != "angle"):
        raise ValueError("指定场号或使用高度视场时不能同时填写 Y 场角。")
    if scope in ("轴上", "边缘", "边缘视场"):
        points = lens.field_points()
        if scope == "轴上":
            if (0., 0.) not in points:
                raise ValueError("视场表中没有轴上场点 (0, 0)。")
            index = points.index((0., 0.))
        else:
            radii = [x*x+y*y for x, y in points]
            edge = max(radii)
            if selector["field_number"] is not None:
                index = lens.field_index(None, selector["field_number"])
                if not edge or radii[index] != edge:
                    raise ValueError("指定场号不是边缘视场。")
            elif not edge or radii.count(edge) != 1:
                raise ValueError("边缘视场不能唯一定位，请按场号添加评价行。")
            else:
                index = radii.index(edge)
        if selector["field_number"] not in (None, index+1) or selector["field_deg"] not in (None, lens.fields[index]):
            raise ValueError("文字视场与指定场点不一致。")
        selector.update(field_number=index+1, field_deg=None)
    elif scope:
        key = {"全视场": "field_deg", "全部视场": "field_deg", "全部谱线": "wavelength_nm",
               "全波长": "wavelength_nm", "全部结构": "configuration"}.get(scope)
        if not key or selector[key] is not None or (key == "field_deg" and selector["field_number"] is not None):
            raise ValueError("请把文字工况填入结构、面号、场号、场角、波长或频率列，核对后清空文字工况。")
    if metric in MTF_METRICS and not selector["frequency_lp_mm"]:
        raise ValueError("请为此 MTF 行指定频率 lp/mm。")
    if metric == "IMGDIST" and not selector["surface"]:
        raise ValueError("请确认量至像面的机械距离从哪一面顶点起算。")
    if metric in ("GAP", "EDGE", "MINGAP", "MINTH", "MINEDGE", "SPACER") and not selector["surface"]:
        raise ValueError("请指定间隔或边厚的起始面号。")
    target, upper = row["value"], row["upper"]
    hard = row["priority"] == "hard"
    width = None
    if relation in ("±", "range"):
        lo, hi = (target-upper, target+upper) if relation == "±" else (target, upper)
        if lo > hi:
            raise ValueError("区间下限超过上限。")
        width = (hi-lo)/2
        pairs = [(">=", lo), ("<=", hi)]
    elif hard and relation == "=":
        # 求解器的硬约束只接受不等式。保留精确等号，不虚构公差。
        pairs = [(">=", target), ("<=", target)]
    else:
        pairs = [(relation, target)]
    scale = row["scale"] or width or abs(target) or 1
    return [Operand(metric=metric, relation=op, target=value, weight=row["weight"] or 1,
                    scale=scale, hard=hard, **selector) for op, value in pairs]


def _merge_rows(lens, limits, existing, row):
    # 一条需求可能有两侧界限，整项完成后才追加，原有行号及算式引用保持不动。
    proposed = _criteria(lens, row)
    Limits(configurations=limits.configurations, operands=proposed).check_fields(lens)
    linked, additions = [], []
    omit = {"scale", "weight", "field_number", "field_deg"}
    for op in proposed:
        for number, old in enumerate(existing, 1):
            if (old.weight and old.model_dump(exclude=omit) == op.model_dump(exclude=omit)
                    and tuple(old.field_indices(lens)) == tuple(op.field_indices(lens))):
                if (row["scale"] and old.scale != op.scale) or (row["weight"] and old.weight != op.weight):
                    raise ValueError(f"评价行 #{number} 的权重或尺度不同，保留原行，请手工核对。")
                linked.append(number)
                break
        else:
            additions.append(op)
            linked.append(len(existing)+len(additions))
    if len(existing)+len(additions) > MAX_OPERANDS:
        raise ValueError(f"超出 {MAX_OPERANDS} 行容量，未拆开写入。")
    existing.extend(additions)
    return linked


def _merge_variable(lens, variables, row):
    if row["choices"]:
        raise ValueError("离散候选不转为连续变量。")
    if row["scope"].strip() not in ("", "共享", "全部结构"):
        raise ValueError("结构独立增量请在多重结构表中编辑。")
    if not row["normalized"] or row["surface"] is None:
        raise ValueError("请补齐面号、上下限及单位。")
    param = row["parameter"].strip().lower()
    var = Variable(surface=row["surface"], parameter=param, lower=row["lower"], upper=row["upper"])
    unit = "1" if param == "conic" else f"mm^-{int(param[1:])-1}" if param.startswith("a") else "mm"
    if row["unit"] != unit:
        raise ValueError(f"{param} 的上下限需要 {unit}。")
    Optimization(variables=[var]).check_variables(lens)
    for i, old in enumerate(variables):
        if (old.surface, old.parameter) == (var.surface, var.parameter):
            if isinstance(old, Variable) and (old.lower, old.upper) != (var.lower, var.upper):
                raise ValueError(f"与共享变量 #{i+1} 的上下限不一致，保留原边界。")
            variables[i] = var
            return i+1, "复用" if isinstance(old, Variable) else "补齐边界"
    variables.append(var)
    return len(variables), "新增"


def hard_conflicts(operands, limits, lens):
    # 结构可单独覆盖全局限值，按实际生效的门限核对。
    states = [("基准", limits), *((c.name.strip(), c.local_limits(limits)) for c in limits.configurations)]
    # 无指定结构、场点或谱线的条件同时约束对应的特例。
    for i, op in enumerate(operands, 1):
        if not op.hard or op.metric not in _METRICS.values():
            continue
        for name, local in states:
            if op.configuration not in (None, name):
                continue
            lo = hi = None
            if op.metric == "EFL" and local.efl_mm is not None:
                lo, hi = local.efl_mm-local.efl_tolerance_mm, local.efl_mm+local.efl_tolerance_mm
            elif op.metric == "RMS":
                upper = [local.rms_limit(lens.fields[k], k+1) for k in op.field_indices(lens)]
                hi = min((value for value in upper if value is not None), default=None)
            elif op.metric == "DIST":
                hi = local.max_distortion_pct
            elif op.metric == "PASS":
                lo = local.min_ray_fraction
            elif op.metric in ("MTFT", "MTFS") and op.frequency_lp_mm == local.frequency_lp_mm:
                lo = local.min_mtf
            if ((op.relation == ">=" and hi is not None and op.target > hi) or
                    (op.relation == "<=" and lo is not None and op.target < lo)):
                yield f"评价行 #{i} 与 {name} 的 {op.metric} 限值无交集。"
        for j, prior in enumerate(operands[:i-1], 1):
            if not prior.hard or prior.relation == op.relation:
                continue
            low, high = (op, prior) if op.relation == ">=" else (prior, op)
            if low.target <= high.target or set(op.field_indices(lens)).isdisjoint(prior.field_indices(lens)):
                continue
            if any(a is not None and b is not None and a != b for a, b in
                   ((getattr(op, k), getattr(prior, k)) for k in _SELECTORS if k not in ("inner_radius_mm", "outer_radius_mm"))):
                continue
            # 大范围的最小值不可能高于其子区间的最小值或该范围内某点的值。
            if low.metric == high.metric:
                if low.wave_settings != high.wave_settings:
                    continue
                if low.inner_radius_mm != high.inner_radius_mm and (
                        None in (low.inner_radius_mm, high.inner_radius_mm) or low.inner_radius_mm > high.inner_radius_mm):
                    continue
                if low.metric == "SPACER" and low.outer_radius_mm < high.outer_radius_mm:
                    continue
                label = low.metric
            elif ((low.metric == "MINTH" and high.metric in ("MINGAP", "EDGE", "GAP", "MINEDGE"))
                  or (low.metric == "MINGAP" and high.metric in ("EDGE", "GAP"))
                  or (low.metric == "MINEDGE" and low.inner_radius_mm is None and high.metric == "EDGE")):
                label = low.metric + " / " + high.metric
            else:
                continue
            yield f"评价行 #{j} 与 #{i} 的 {label} 硬约束在重叠工况下无交集。"


def check_agent_plan(lens: Lens, plan: Optimization, record: RequirementsRecord | None):
    """Check the actual plan after resolving locked, resumed and generated calls."""
    limits = plan.limits
    operands = limits.operands
    conflict = next(hard_conflicts(operands, limits, lens), None)
    if conflict:
        raise ValueError(f"优化前检查未通过。{conflict}")
    if not record or not record.confirmed:
        return

    rows = validate_requirements(record)["normalized_requirements"]
    for number, row in enumerate(rows, 1):
        # Only reject a misquoted row when the plan actually uses that target.
        if row.get("review_issue") and any(
            op.weight and op.metric == row["metric"] and op.target == row["value"]
            and op.surface == row["surface"] for op in operands
        ):
            raise ValueError(f"优化前检查未通过。需求 #{number}「{row['source']}」{row['review_issue']}")
        if not row["normalized"] or row["priority"] != "hard":
            continue
        try:
            required = _criteria(lens, row)
        except ValueError:
            # Unmapped requirements stay in review. They cannot be converted
            # into a different hard constraint merely to run an optimization.
            continue
        for bound in required:
            problem = next(hard_conflicts([*operands, bound], limits, lens), None)
            if problem:
                source = row["source"] or row["name"]
                raise ValueError(f"优化前检查未通过。需求 #{number}「{source}」与方案冲突。{problem}")


def _reason(exc):
    if isinstance(exc, ValidationError):
        return "、".join(error["msg"].removeprefix("Value error, ") for error in exc.errors())
    return str(exc)


def merit_wizard(lens: Lens, spec: MeritWizard):
    if not spec.record.confirmed:
        raise ValueError("请先确认需求表。")
    review = validate_requirements(spec.record)
    plan = spec.plan
    operands = list(plan.limits.operands)
    variables = list(plan.variables)
    original = len(operands)
    links = []
    for key in ("requirements", "variables"):
        for i, row in enumerate(review["normalized_"+key], 1):
            item = dict(kind=key, number=i, input=row)
            links.append(item)
            try:
                if row.get("review_issue"):
                    raise ValueError(row["review_issue"])
                if key == "variables":
                    item["variable"], item["action"] = _merge_variable(lens, variables, row)
                elif row["metric"] in ("field_angle", "wavelength") and row["relation"] == "include":
                    if not row["normalized"] or row["scope"].strip() or any(row[k] is not None for k in _SELECTORS):
                        raise ValueError("请核对采样集合的单位、数值和范围。")
                    available = lens.fields if row["metric"] == "field_angle" else lens.wavelengths
                    absent = [v for v in row["value"] if v not in available]
                    if absent:
                        raise ValueError(f"镜头缺少 {absent} {row['unit']}，未修改系统采样。")
                    item["sampling"] = available
                else:
                    item["rows"] = _merge_rows(lens, plan.limits, operands, row)
            except ValueError as exc:
                item["reason"] = _reason(exc)

    conflicts = [*review["conflicts"], *hard_conflicts(operands, plan.limits, lens)]
    data = dict(kind="merit_wizard", links=links, source_text=spec.record.source_text,
                lens_name=lens.name, purpose=spec.record.draft.purpose,
                original_rows=original, original_variables=len(plan.variables),
                missing=review["missing"], notices=review["notices"], conflicts=conflicts,
                unresolved=sum("reason" in item for item in links),
                sampling=dict(rings=plan.limits.verification_rings, search_rings=plan.search_rings,
                              grid=128, fields_deg=lens.fields, wavelengths_nm=lens.wavelengths))
    try:
        # 再走一遍完整方案的变量、预算、公式和结构校验，不修改原始计划。
        draft = Optimization.model_validate({
            **plan.model_dump(), "variables": variables, "limits": {**plan.limits.model_dump(), "operands": operands}
        })
        draft.check_variables(lens)
        draft.limits.check_configurations(lens)
    except ValueError as exc:
        data["plan_error"] = _reason(exc)
        return data
    data["proposal"] = draft.model_dump(mode="json")
    if original == 0 and operands:
        data["notices"].append("加入评价行后，评价值改用归一残差平方和。若要继续压低 RMS，请显式设置 RMS 目标。")
    if any(item["input"].get("priority") == "hard" and item["input"]["relation"] == "="
           for item in links if "rows" in item):
        data["notices"].append("硬等式按零容差上下限生成，若允许偏差，请在需求表选择 ± 或 range。")
    if spec.evaluate:
        try:
            result = summary(lens, draft.limits)
            states = result.get("configurations") or [result]
            data["evaluation"] = dict(
                merit=result["merit"], violations=result["violations"],
                configurations=[dict(name=s.get("name", "基准"), operands=s["operands"]) for s in states],
            )
        except (ValueError, ArithmeticError) as exc:
            data["evaluation_error"] = _reason(exc)
    return data
