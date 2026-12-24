"""按处方表的面号（从 1 开始）优化和抽样，始终保留原始设计。"""

import math
from typing import Literal

import numpy as np
from pydantic import Field, model_validator
from scipy.optimize import differential_evolution, least_squares

from .imaging import trace
from .model import Lens, Model, Positive


class Parameter(Model):
    surface: int = Field(ge=1)
    parameter: Literal["radius", "gap", "conic"]

    def read(self, lens):
        if self.surface > len(lens.surfaces):
            raise ValueError("面号超出当前处方。")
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
    field_deg: float = Field(ge=0, lt=90, description="处方中的物方半视场角，单位 °")
    max_rms_um: Positive


class Limits(Model):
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
        for item in self.field_rms:
            if item.field_deg not in lens.fields:
                raise ValueError(
                    f"处方中没有 {item.field_deg:g}° 视场，无法应用 RMS 上限。"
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
    starts: int = Field(default=1, ge=1, le=32, description="起点总数，包含当前处方")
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
    return trace(
        lens,
        rings=rings,
        frequency=limits.frequency_lp_mm,
        with_distortion=limits.max_distortion_pct is not None,
    )


def _distortion_ratio(field, limits):
    if not field["field_deg"] or limits.max_distortion_pct is None:
        return None
    if field["distortion_pct"] is None:
        raise ValueError(f"{field['field_deg']}° 主光线或参考像高无效，无法判定畸变。")
    return abs(field["distortion_pct"]) / limits.max_distortion_pct


def assess(results, limits):
    failures = []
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


def summary(lens, limits):
    values = _evaluate(lens, limits, 12)
    rms = [f["rms_um"] for v in values for f in v["fields"]]
    return {
        "lines": values,
        "violations": assess(values, limits),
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
    best_rms = math.inf
    selected = None
    for i in range(plan.starts):
        start = x if i == 0 else rng.uniform(*bounds)
        result = _solve(lens, plan, x, start, bounds, before, rng)
        runs.append(
            {
                "initial": start.tolist(),
                "evaluations": result["evaluations"],
                "invalid": result["invalid"],
                "verification_evaluations": result["verification_evaluations"],
                "converged": result["converged"],
                "improved": result["improved"],
                "candidate_rms_um": result["after"]["rms_um"]
                if result["improved"]
                else None,
            }
        )
        if i == 0:
            best = result
        if result["improved"] and result["after"]["rms_um"] < best_rms:
            best = result
            best_rms = result["after"]["rms_um"]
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


def _solve(lens, plan, x, start, bounds, before, rng):
    params = plan.variables
    limits = plan.limits
    counts = {"evaluations": 0, "invalid": 0}

    def residual(values):
        result = []
        for v in values:
            if limits.efl_mm is not None:
                result.append((v["efl_mm"] - limits.efl_mm) / limits.efl_tolerance_mm)
            for f in v["fields"]:
                result.extend(
                    [
                        f["rms_um"] / plan.rms_scale_um,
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

    size = len(residual(before["lines"]))

    feasible_points = {}

    def objective(y):
        counts["evaluations"] += 1
        try:
            candidate = modified(lens, params, y)
            rows = _evaluate(candidate, limits, 6)
            values = residual(rows)
            if not assess(rows, limits):
                feasible_points[tuple(y)] = sum(
                    f["rms_um"] ** 2 for row in rows for f in row["fields"]
                )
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
        solution = least_squares(
            objective,
            start,
            bounds=bounds,
            x_scale=[p.upper - p.lower for p in params],
            max_nfev=plan.max_evaluations,
        )
    # 参数在边界内也可能违反光学要求。复核末点和粗采样下表现最好的可行点。
    candidate, after = lens, before
    checked = set()

    def consider(point):
        nonlocal candidate, after
        if tuple(point) in checked:
            return None
        checked.add(tuple(point))
        try:
            design = modified(lens, params, point)
            report = summary(design, limits)
        except (ValueError, ArithmeticError):
            return None
        if not report["violations"] and (
            after["violations"] or report["rms_um"] < after["rms_um"]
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
        and (bool(before["violations"]) or after["rms_um"] < before["rms_um"]),
    }


def tolerance(lens: Lens, plan: Tolerance):
    plan.limits.check_fields(lens)
    rng = np.random.default_rng(plan.seed)
    x = initial(lens, plan.deviations)
    sigma = np.array([d.sigma for d in plan.deviations])
    passed = failed = 0
    errors = []
    for i in range(plan.trials):
        y = x + rng.normal(size=len(x)) * sigma
        try:
            candidate = modified(lens, plan.deviations, y)
        except ValueError:
            failed += 1
            continue
        try:
            rows = _evaluate(candidate, plan.limits, 8)
            if assess(rows, plan.limits):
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
