"""按镜头数据表的面号（从 1 开始）优化和抽样，始终保留原始设计。"""

import math
from typing import Literal

import numpy as np
from pydantic import Field, model_validator
from scipy.optimize import differential_evolution, least_squares

from .imaging import polychromatic, trace
from .jobs import progress
from .model import Glass, Lens, Model, Positive


class Parameter(Model):
    surface: int = Field(ge=1)
    parameter: Literal["radius", "gap", "conic", "clear", "a3", "a5", "a7", "a9", "a4", "a6", "a8", "a10"]

    def read(self, lens):
        if self.surface > len(lens.surfaces):
            raise ValueError("面号超出当前设计。")
        v = getattr(lens.surfaces[self.surface - 1], self.parameter)
        if v is None:
            raise ValueError("平面没有有限曲率半径。")
        return v


class Variable(Parameter):
    lower: float
    upper: float


class Deviation(Parameter):
    sigma: Positive


class FieldRmsLimit(Model):
    field_deg: float = Field(ge=0, lt=90, description="镜头数据中的物方半视场角，单位 °")
    max_rms_um: Positive


class Operand(Model):
    metric: Literal[
        "RMS", "R80", "GEO", "PASS", "FLUX", "POLYT", "POLYS", "MTFT", "MTFS", "DIST", "CHIEF", "CRA",
        "EFL", "BFL", "FNO", "TTL", "EDGE", "GAP", "WFE", "STREHL",
    ]
    field_deg: float | None = Field(default=None, ge=0, lt=90)
    wavelength_nm: Positive | None = None
    surface: int | None = Field(default=None, ge=1)
    frequency_lp_mm: Positive | None = None
    relation: Literal["=", "<=", ">="] = "="
    target: float
    scale: Positive = 1
    weight: Positive = 1
    hard: bool = False

    @model_validator(mode="after")
    def check_scope(self):
        if (self.metric in ("MTFT", "MTFS", "POLYT", "POLYS")) != (self.frequency_lp_mm is not None):
            raise ValueError("仅 MTF 操作数需要指定空间频率。")
        if self.metric in ("POLYT", "POLYS") and self.wavelength_nm is not None:
            raise ValueError("多色 MTF 使用镜头数据的全部谱线。")
        if (self.metric in ("EDGE", "GAP")) != (self.surface is not None):
            raise ValueError("仅边厚及轴向间隔操作数需要指定面号。")
        if self.metric in ("TTL", "EDGE", "GAP") and self.wavelength_nm is not None:
            raise ValueError("结构尺寸不指定谱线。")
        if self.metric in ("TTL", "EDGE", "GAP", "EFL", "BFL", "FNO") and self.field_deg is not None:
            raise ValueError("结构和近轴量不指定视场。")
        if self.hard and self.relation == "=":
            raise ValueError("硬约束请选择上限或下限，公差带请设两行。")
        return self


def _operand_values(lens, rows, operand, combined):
    from .aberrations import Diffraction, Wavefront, diffraction, wavefront

    key = operand.metric
    if key in ("POLYT", "POLYS"):
        freq = operand.frequency_lp_mm
        for angle in lens.fields:
            if operand.field_deg in (None, angle):
                sample = combined[angle, freq]
                yield f"多色 / {angle:g}° / {freq:g} lp/mm", sample[key[-1]][0]
        return
    if key == "TTL":
        yield "首面至像面", sum(s.gap for s in lens.surfaces)
        return
    if operand.surface is not None:
        i = operand.surface
        s = lens.surfaces[i - 1]
        distance = s.gap
        if key == "EDGE":
            following = lens.surfaces[i] if i < len(lens.surfaces) else None
            h = min(s.clear, following.clear) if following else s.clear
            distance += (following.sag(h) if following else 0) - s.sag(h)
        yield f"面 {i}", distance
        return
    for i, line in enumerate(rows):
        wave = line["wavelength_nm"]
        if operand.wavelength_nm not in (None, wave):
            continue
        if key in ("EFL", "BFL", "FNO"):
            value = line["bfl_mm"] if key == "BFL" else line["efl_mm"]
            yield f"{wave:g} nm", abs(value) / line["epd_mm"] if key == "FNO" else value
            continue
        for f in line["fields"]:
            angle = f["field_deg"]
            if operand.field_deg not in (None, angle) or (key == "DIST" and not angle):
                continue
            label = f"{wave:g} nm / {angle:g}°"
            if key in ("MTFT", "MTFS"):
                freq = operand.frequency_lp_mm
                label += f" / {freq:g} lp/mm"
                value = next((s["value"] for s in f["mtf"][key[-1]]["samples"]
                              if s["frequency"] == freq), None)
            elif key == "DIST":
                value = f["distortion_pct"]
                if value is not None:
                    value = abs(value)
            elif key in ("CHIEF", "CRA"):
                value = f["chief"] and f["chief"]["angle_deg" if key == "CRA" else "height_mm"]
            elif key == "WFE":
                spec = Wavefront(line=i, field_deg=angle, remove_tilt=True)
                value = wavefront(lens, spec, False)["rms_waves"]
            elif key == "STREHL":
                value = diffraction(lens, Diffraction(line=i, field_deg=angle), False)["strehl"]
            elif key == "FLUX":
                value = f["mean_intensity"]
            elif key == "PASS":
                value = f["arrived"] / f["launched"]
            else:
                value = f[{"RMS": "rms_um", "R80": "ee80_um", "GEO": "geo_um"}[key]]
            yield label, value


def _operand_report(lens, rows, operands, rings):
    report = []
    combined = {}
    for op in operands:
        if op.metric in ("POLYT", "POLYS"):
            for angle in lens.fields:
                key = (angle, op.frequency_lp_mm)
                if op.field_deg in (None, angle) and key not in combined:
                    combined[key] = polychromatic(lens, angle, [op.frequency_lp_mm], rings)["mtf"]
    for number, operand in enumerate(operands, 1):
        values = list(_operand_values(lens, rows, operand, combined))
        if not values:
            raise ValueError(f"第 {number} 行 {operand.metric} 没有匹配的分析条件。")
        for label, value in values:
            if value is None or not math.isfinite(value):
                raise ValueError(f"第 {number} 行 {operand.metric} 在 {label} 无有效数据。")
            error = value - operand.target
            if operand.relation == "<=":
                error = max(error, 0)
            elif operand.relation == ">=":
                error = min(error, 0)
            residual = error * math.sqrt(operand.weight) / operand.scale
            report.append({
                "number": number, "metric": operand.metric, "scope": label,
                "value": value, "target": operand.target, "relation": operand.relation,
                "residual": residual, "contribution": residual**2,
                "hard": operand.hard, "violated": operand.hard and error != 0,
            })
    return report


class Limits(Model):
    operands: list[Operand] = Field(default_factory=list, max_length=80)
    max_rms_um: Positive | None = None
    max_distortion_pct: Positive | None = Field(
        default=None, description="各离轴视场 f-tan 畸变绝对值上限，单位 %"
    )
    field_rms: list[FieldRmsLimit] = Field(
        default_factory=list,
        description="逐视场 RMS 半径上限，适用于每条谱线。与全局上限同时设置时取较严值。",
    )
    min_ray_fraction: float = Field(gt=0, le=1, default=1.0)
    efl_mm: float | None = None
    efl_tolerance_mm: Positive | None = None
    min_mtf: float | None = Field(default=None, ge=0, le=1)
    frequency_lp_mm: Positive | None = None

    @model_validator(mode="after")
    def validate_limits(self):
        if len({item.field_deg for item in self.field_rms}) != len(self.field_rms):
            raise ValueError("同一视场不能重复指定 RMS 上限。")
        if (self.efl_mm is None) != (self.efl_tolerance_mm is None):
            raise ValueError("请同时指定焦距及允许偏差。")
        if (self.min_mtf is None) != (self.frequency_lp_mm is None):
            raise ValueError("请同时指定 MTF 下限和空间频率。")
        return self

    def check_fields(self, lens: Lens):
        if self.max_distortion_pct is not None and len(lens.fields) == 1:
            raise ValueError("畸变约束至少需要一个离轴视场。")
        for i, op in enumerate(self.operands, 1):
            if op.surface and op.surface > len(lens.surfaces):
                raise ValueError(f"第 {i} 行面号超出当前设计。")
            if op.field_deg is not None and op.field_deg not in lens.fields:
                raise ValueError(f"第 {i} 行视场不在当前设计中。")
            if op.wavelength_nm is not None and op.wavelength_nm not in lens.wavelengths:
                raise ValueError(f"第 {i} 行波长不在当前设计中。")
            if op.metric == "DIST" and (len(lens.fields) == 1 or op.field_deg == 0):
                raise ValueError(f"第 {i} 行畸变需要离轴视场。")
        for item in self.field_rms:
            if item.field_deg not in lens.fields:
                raise ValueError(
                    f"镜头数据中没有 {item.field_deg:g}° 视场，无法应用 RMS 上限。"
                )

    def rms_limit(self, field_deg: float) -> float | None:
        # 局部要求只能收紧已有的全局要求。
        for item in self.field_rms:
            if item.field_deg == field_deg:
                if self.max_rms_um is None:
                    return item.max_rms_um
                return min(self.max_rms_um, item.max_rms_um)
        return self.max_rms_um


class Optimization(Model):
    method: Literal["least_squares", "differential_evolution"] = "least_squares"
    variables: list[Variable] = Field(min_length=1, max_length=30)
    limits: Limits = Field(default_factory=Limits)
    starts: int = Field(default=1, ge=1, le=32, description="起点总数，包含当前设计")
    seed: int = Field(default=42, ge=0, description="生成额外起点的随机种子")
    max_evaluations: int = Field(default=40, ge=2, le=500)
    rms_scale_um: Positive = 10

    @model_validator(mode="after")
    def check_population(self):
        # 差分进化必须有初始种群和至少一代试验向量。
        if self.method == "differential_evolution" and self.max_evaluations < 10 * len(
            self.variables
        ):
            raise ValueError("差分进化每个起点的计算预算至少为变量数的 10 倍。")
        return self


class Tolerance(Model):
    deviations: list[Deviation] = Field(min_length=1, max_length=40)
    limits: Limits
    trials: int = Field(gt=0, le=100000)
    seed: int = Field(ge=0)


def _evaluate(lens, limits, rings):
    ops = limits.operands
    freqs = sorted({o.frequency_lp_mm for o in ops if o.metric in ("MTFT", "MTFS")})
    return trace(
        lens, rings=rings,
        frequency=limits.frequency_lp_mm or (freqs[0] if freqs else None),
        extra_frequencies=freqs,
        with_chief=any(o.metric in ("CHIEF", "CRA", "GEO", "R80") for o in ops),
        with_distortion=limits.max_distortion_pct is not None or any(o.metric == "DIST" for o in ops),
    )


def _distortion_ratio(field, limits):
    if not field["field_deg"] or limits.max_distortion_pct is None:
        return None
    if field["distortion_pct"] is None:
        raise ValueError(f"{field['field_deg']}° 主光线或参考像高无效，无法判定畸变。")
    return abs(field["distortion_pct"]) / limits.max_distortion_pct


def assess(results, limits, operands=()):
    failures = [
        f"第 {row['number']} 行 {row['metric']} · {row['scope']} 超限"
        for row in operands if row["violated"]
    ]
    for line in results:
        wave = line["wavelength_nm"]
        if (
            limits.efl_mm is not None
            and abs(line["efl_mm"] - limits.efl_mm) > limits.efl_tolerance_mm
        ):
            failures.append(f"{wave} nm 焦距超差")
        for f in line["fields"]:
            label = f"{wave} nm / {f['field_deg']}°"
            ratio = _distortion_ratio(f, limits)
            if ratio is not None and ratio > 1:
                failures.append(f"{label} 畸变 {f['distortion_pct']:.6g}% 超限")
            if f["arrived"] / f["launched"] < limits.min_ray_fraction:
                failures.append(label + " 通光比例不足")
            limit = limits.rms_limit(f["field_deg"])
            if limit is not None and f["rms_um"] > limit:
                failures.append(
                    f"{label} RMS 半径 {f['rms_um']:.6g} μm 超过上限 {limit:g} μm"
                )
            if limits.min_mtf is not None:
                for direction in ("T", "S"):
                    item = f["mtf"][direction]
                    if (
                        item["at_lp_mm"] != limits.frequency_lp_mm
                        or item["value"] is None
                    ):
                        raise ValueError(label + " 缺少指定频率的 MTF 数据。")
                    if item["value"] < limits.min_mtf:
                        failures.append(label + f" {direction} 方向 MTF 不足")
    return failures


def initial(lens, params):
    if len({(v.surface, v.parameter) for v in params}) != len(params):
        raise ValueError("同一变量不能重复指定。")
    return np.array([p.read(lens) for p in params])


def modified(lens, params, values):
    data = lens.model_dump()
    for p, x in zip(params, values, strict=True):
        data["surfaces"][p.surface - 1][p.parameter] = float(x)
    return Lens.model_validate(data)


def summary(lens, limits, rings=12):
    limits.check_fields(lens)
    values = _evaluate(lens, limits, rings)
    operands = _operand_report(lens, values, limits.operands, rings)
    rms = [f["rms_um"] for v in values for f in v["fields"]]
    weights = np.outer(lens.wavelength_weights or [1]*len(values),
                       lens.field_weights or [1]*len(lens.fields)).ravel()
    weighted = float(np.average(np.square(rms), weights=weights))
    return {
        "lines": values,
        "rings": rings,
        "violations": assess(values, limits, operands),
        "operands": operands,
        "merit": (sum(row["contribution"] for row in operands)
                  if operands else weighted),
        "weighted_rms_um": math.sqrt(weighted),
        "rms_um": float(np.sqrt(np.mean(np.square(rms)))),
    }


def optimize(lens: Lens, plan: Optimization):
    plan.limits.check_fields(lens)
    params = plan.variables
    x = initial(lens, params)
    for p, x0 in zip(params, x):
        if not p.lower <= x0 <= p.upper or p.lower >= p.upper:
            raise ValueError("初值须在有效的上下界内。")
        if p.parameter == "radius" and p.lower <= 0 <= p.upper:
            raise ValueError("曲率半径的区间不能跨越零。")
    before = summary(lens, plan.limits)
    bounds = ([p.lower for p in params], [p.upper for p in params])
    rng = np.random.default_rng(plan.seed)
    runs = []
    best_merit = math.inf
    selected = None
    for i in range(plan.starts):
        start = x if i == 0 else rng.uniform(*bounds)
        result = _solve(lens, plan, x, start, bounds, before, rng, i + 1)
        runs.append(
            {
                "initial": start.tolist(),
                "evaluations": result["evaluations"],
                "invalid": result["invalid"],
                "verification_evaluations": result["verification_evaluations"],
                "converged": result["converged"],
                "improved": result["improved"],
                "candidate_merit": result["after"]["merit"] if result["improved"] else None,
                "candidate_rms_um": result["after"]["rms_um"]
                if result["improved"]
                else None,
            }
        )
        if i == 0:
            best = result
        if result["improved"] and result["after"]["merit"] < best_merit:
            best = result
            best_merit = result["after"]["merit"]
            selected = i + 1
    for key in ("evaluations", "invalid", "verification_evaluations"):
        best[key] = sum(run[key] for run in runs)
    return {
        **best,
        "method": plan.method,
        "seed": plan.seed,
        "runs": runs,
        "selected_start": selected,
    }


def _solve(lens, plan, x, start, bounds, before, rng, run_number):
    params = plan.variables
    limits = plan.limits
    counts = {"evaluations": 0, "invalid": 0}

    def residual(report):
        values = report["lines"]
        result = [r["residual"] * (100 if r["hard"] else 1) for r in report["operands"]]
        for line_no, v in enumerate(values):
            if limits.efl_mm is not None:
                deviation = (v["efl_mm"] - limits.efl_mm) / limits.efl_tolerance_mm
                result.append(100 * max(0, abs(deviation) - 1) if limits.operands else deviation)
            for field_no, f in enumerate(v["fields"]):
                weight = ((lens.wavelength_weights[line_no] if lens.wavelength_weights else 1)
                          * (lens.field_weights[field_no] if lens.field_weights else 1))
                result.extend(
                    [
                        *([] if limits.operands else [math.sqrt(weight) * f["rms_um"] / plan.rms_scale_um]),
                        1e3
                        * max(
                            0.0, limits.min_ray_fraction - f["arrived"] / f["launched"]
                        ),
                    ]
                )
                limit = limits.rms_limit(f["field_deg"])
                if limit is not None:
                    result.append(100 * max(0.0, f["rms_um"] / limit - 1))
                ratio = _distortion_ratio(f, limits)
                if ratio is not None:
                    result.append(100 * max(0.0, ratio - 1))
                if limits.min_mtf is not None:
                    for item in f["mtf"].values():
                        if item["value"] is None:
                            raise ValueError("缺少目标频率。")
                        result.append(100 * max(0.0, limits.min_mtf - item["value"]))
        return np.array(result)

    size = len(residual(before))

    feasible_points = {}

    def objective(y):
        progress(f"起点 {run_number}/{plan.starts} · 已评价", counts["evaluations"])
        counts["evaluations"] += 1
        try:
            candidate = modified(lens, params, y)
            report = summary(candidate, limits, 6)
            values = residual(report)
            if not report["violations"]:
                feasible_points[tuple(y)] = report["merit"]
            return values
        except (ValueError, FloatingPointError, ArithmeticError):
            counts["invalid"] += 1
            return np.full(size, 1e8)

    if plan.method == "differential_evolution":

        def merit(y):
            errors = objective(y)
            return float(errors @ errors)

        solution = differential_evolution(
            merit,
            list(zip(*bounds, strict=True)),
            x0=start,
            rng=rng,
            popsize=5,
            maxiter=plan.max_evaluations // (5 * len(params)) - 1,
            polish=False,
        )
    else:
        # 在单位区间求导，避免高阶系数的数值差分步长超过整个可调区间。
        lower = np.asarray(bounds[0])
        width = np.asarray(bounds[1]) - lower
        solution = least_squares(
            lambda u: objective(lower + width * u),
            np.clip((start - lower) / width, 0, 1),
            bounds=(0, 1),
            max_nfev=plan.max_evaluations,
        )
        solution.x = lower + width * solution.x
    # 参数在边界内也可能违反光学要求。复核末点和粗采样下表现最好的可行点。
    candidate, after = lens, before
    checked = set()

    def consider(point):
        nonlocal candidate, after
        if tuple(point) in checked:
            return None
        progress(f"起点 {run_number}/{plan.starts} · 复核", len(checked))
        checked.add(tuple(point))
        try:
            design = modified(lens, params, point)
            report = summary(design, limits)
        except (ValueError, ArithmeticError):
            return None
        if not report["violations"] and (
            after["violations"] or report["merit"] < after["merit"]
        ):
            candidate, after = design, report
        return report

    final = consider(solution.x)
    for point in sorted(feasible_points, key=feasible_points.get)[:4]:
        consider(point)
    if not before["violations"] and (final is None or final["violations"]):
        # 沿本次优化的位移回退。只接受在较密采样下验证通过的参数。
        lo, hi = 0.0, 1.0
        for _ in range(10):
            step = (lo + hi) / 2
            report = consider(x + (solution.x - x) * step)
            if report is not None and not report["violations"]:
                lo = step
            else:
                hi = step
    return {
        "candidate": candidate.model_dump(),
        "before": before,
        "after": after,
        **counts,
        "converged": bool(solution.success)
        and counts["invalid"] < counts["evaluations"],
        "solver_status": solution.status
        if plan.method == "least_squares"
        else solution.message,
        "solver_violations": final["violations"] if final else ["求解器末点无法复核"],
        "verification_evaluations": len(checked),
        "feasible": not after["violations"],
        "improved": not after["violations"]
        and (bool(before["violations"]) or after["merit"] < before["merit"]),
    }


def tolerance(lens: Lens, plan: Tolerance):
    plan.limits.check_fields(lens)
    rng = np.random.default_rng(plan.seed)
    x = initial(lens, plan.deviations)
    sigma = np.array([d.sigma for d in plan.deviations])
    passed = failed = invalid = 0
    merits = []
    errors = []
    for i in range(plan.trials):
        progress("蒙特卡洛", i, plan.trials)
        y = x + rng.normal(size=len(x)) * sigma
        try:
            candidate = modified(lens, plan.deviations, y)
        except ValueError:
            failed += 1
            invalid += 1
            continue
        try:
            sample = summary(candidate, plan.limits, 8)
            merits.append(sample["merit"])
            if sample["violations"]:
                failed += 1
            else:
                passed += 1
        except (ValueError, ArithmeticError) as exc:
            if len(errors) < 5:
                errors.append({"sample": i + 1, "error": str(exc)})
    n = plan.trials
    unknown = n - passed - failed
    out = {
        "seed": plan.seed,
        "trials": n,
        "passed": passed,
        "failed": failed,
        "unknown": unknown,
        "errors": errors,
        "yield_fraction": None,
        "wilson95": None,
        "possible_range": [passed / n, (passed + unknown) / n],
    }
    out["invalid"] = invalid
    if merits:
        counts, edges = np.histogram(merits, bins=min(40, math.ceil(math.sqrt(len(merits)))))
        out["histogram"] = {"counts": counts.tolist(), "edges": edges.tolist(),
                            "percentiles": np.percentile(merits, [5, 50, 95]).tolist()}
    if not unknown:
        p = passed / n
        z = 1.959963984540054
        center = (p + z * z / (2 * n)) / (1 + z * z / n)
        half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
        out.update(
            yield_fraction=p,
            wilson95=[max(0.0, center - half), min(1.0, center + half)],
        )
    return out


class Scan(Model):
    variable: Variable
    limits: Limits = Field(default_factory=Limits)
    points: int = Field(default=21, ge=2, le=201)


class Sensitivity(Model):
    deviations: list[Deviation] = Field(min_length=1, max_length=40)
    limits: Limits = Field(default_factory=Limits)


def _sample(lens, parameter, value, limits):
    row = {"value": float(value)}
    try:
        variant = modified(lens, [parameter], [value])
    except ValueError as exc:
        return dict(row, state="invalid", error=str(exc))
    try:
        report = summary(variant, limits)
    except (ValueError, ArithmeticError) as exc:
        return dict(row, state="unknown", error=str(exc))
    return dict(row, state="fail" if report["violations"] else "pass",
                merit=report["merit"], rms_um=report["rms_um"],
                violations=report["violations"], operands=report["operands"])


def scan(lens: Lens, spec: Scan):
    v = spec.variable
    v.read(lens)
    spec.limits.check_fields(lens)
    if v.lower >= v.upper or v.parameter == "radius" and v.lower <= 0 <= v.upper:
        raise ValueError("扫描范围必须递增，曲率半径不可跨零。")
    samples = []
    for i, x in enumerate(np.linspace(v.lower, v.upper, spec.points)):
        progress("变量扫描", i, spec.points)
        samples.append(_sample(lens, v, x, spec.limits))
    best = min((r for r in samples if r["state"] == "pass"),
               key=lambda row: row["merit"], default=None)
    return {"variable": v.model_dump(), "samples": samples, "best": best, "rings": 12}


def sensitivity(lens: Lens, spec: Sensitivity):
    nominal = summary(lens, spec.limits)
    rows = []
    for d, x in zip(spec.deviations, initial(lens, spec.deviations), strict=True):
        progress("灵敏度", len(rows), len(spec.deviations))
        sides = [_sample(lens, d, x + sign * d.sigma, spec.limits) for sign in (-1, 1)]
        slope = worst = None
        if all("merit" in side for side in sides):
            slope = (sides[1]["merit"] - sides[0]["merit"]) / (2 * d.sigma)
            worst = max(abs(side["merit"] - nominal["merit"]) for side in sides)
        rows.append({**d.model_dump(), "minus": sides[0], "plus": sides[1],
                     "slope": slope, "max_abs_change": worst})
    return {"nominal": nominal, "rows": rows}


class Substitution(Model):
    surface: int = Field(ge=1)
    materials: list[Glass] = Field(min_length=1, max_length=50)
    limits: Limits = Field(default_factory=Limits)


def substitute(lens: Lens, plan: Substitution):
    if plan.surface >= len(lens.surfaces):
        raise ValueError("替换面号超出范围或位于像方空气间隔。")
    before = summary(lens, plan.limits)
    best, candidate = None, None
    rows = []
    for code in dict.fromkeys(plan.materials):
        progress("玻璃替换 · " + code, len(rows), len(plan.materials))
        data = lens.model_dump()
        data["surfaces"][plan.surface-1]["n"] = code
        try:
            changed = Lens.model_validate(data)
            after = summary(changed, plan.limits)
        except (ValueError, ArithmeticError) as exc:
            rows.append({"glass": code, "error": str(exc)[:600]})
            continue
        rows.append({"glass": code, "merit": after["merit"],
                     "rms_um": after["weighted_rms_um"], "violations": after["violations"],
                     "efl_mm": [line["efl_mm"] for line in after["lines"]]})
        if not after["violations"] and (best is None or after["merit"] < best["merit"]):
            best, candidate = after, changed
    improved = best is not None and (bool(before["violations"]) or best["merit"] < before["merit"])
    result = {"surface": plan.surface, "before": before, "samples": rows, "improved": improved}
    if improved:
        result.update(candidate=candidate.model_dump(), after=best)
    return result
