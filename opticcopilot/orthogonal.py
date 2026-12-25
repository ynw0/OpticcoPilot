"""在归一化参数区间内旋转正交基，逐方向进行有界无导数搜索。"""

import math

import numpy as np
from scipy.optimize import OptimizeResult


def _interval(point, direction, radius):
    """直线 point + t*direction 与单位盒及步长限制的交集。"""
    active = direction != 0
    a = -point[active] / direction[active]
    b = (1 - point[active]) / direction[active]
    return max(-radius, float(np.minimum(a, b).max())), min(radius, float(np.maximum(a, b).min()))


def _rotate(basis, displacement):
    # 换掉位移投影最大的旧方向，避免新基线性相关。首列指向本轮净位移。
    pivot = int(np.argmax(np.abs(basis.T @ displacement)))
    vectors = np.column_stack((displacement, np.delete(basis, pivot, axis=1)))
    q, r = np.linalg.qr(vectors)
    return q * np.sign(np.diag(r))


def orthogonal_descent(evaluate, start, bounds, plan, feasible_points):
    lower, upper = np.asarray(bounds, dtype=float)
    width = upper - lower
    x = np.asarray(start, dtype=float)
    axes = np.eye(len(x))
    basis = axes
    radius = plan.direction_step
    budget = plan.max_evaluations
    count = sweep = 0
    steps = []
    history = dict(steps=steps, initial_cost=None, last_error=None)

    def finish(message, success=False):
        history.update(final=x.tolist(), accepted_steps=sum(s["accepted"] for s in steps))
        return OptimizeResult(x=x, success=success, message=message, orthogonal=history)

    def sample(y):
        nonlocal count
        count += 1
        try:
            residual, merit = evaluate(y)
            cost = float(residual @ residual)
            if not math.isfinite(cost):
                raise ValueError("残差平方和非有限值。")
        except (ValueError, ArithmeticError) as exc:
            history["last_error"] = str(exc)
            return None
        if merit is not None:
            feasible_points[tuple(y)] = merit
        return cost

    cost = history["initial_cost"] = sample(x)
    if cost is None:
        return finish("起点无法评价")
    while True:
        if cost == 0:
            return finish("残差为零", True)
        if count >= budget:
            return finish("方向搜索预算用尽")
        sweep += 1
        origin = x
        valid_directions = 0
        for j, direction in enumerate(basis.T, 1):
            if count >= budget or cost == 0:
                break
            lo, hi = _interval((x-lower)/width, direction, radius)
            samples = []
            best_point, best_cost, accepted = x, cost, 0.0

            def probe(t):
                nonlocal best_point, best_cost, accepted
                if t == 0 or count >= budget:
                    return None
                y = np.clip(x + width * (t*direction), lower, upper)
                if np.array_equal(x, y):
                    return None
                value = sample(y)
                samples.append(dict(t=t, cost=value, error=history["last_error"] if value is None else None))
                if value is not None:
                    if value < best_cost:
                        best_point, best_cost, accepted = y, value, t
                return value

            left, right = probe(lo), probe(hi)
            if left is not None and right is not None and count < budget:
                # 三个不一定等距的实测点拟合抛物线。顶点必须重新追迹。
                a = (left-cost) / lo
                b = (right-cost) / hi
                curvature = (b-a) / (hi-lo)
                if curvature > 0:
                    t = float((lo - a/curvature) / 2)
                    if lo < t < hi and min(t-lo, hi-t, abs(t)) > 1e-12:
                        probe(t)
            valid_directions += any(s["cost"] is not None for s in samples)
            steps.append(dict(sweep=sweep, axis=j, direction=direction.tolist(),
                              interval=[lo, hi], samples=samples, evaluations=count,
                              cost=cost, next_cost=best_cost, accepted=accepted != 0,
                              t=accepted, delta=(best_point-x).tolist()))
            x, cost = best_point, best_cost

        displacement = (x-origin) / width
        distance = float(np.linalg.norm(displacement))
        if distance:
            basis = _rotate(basis, displacement) if len(x) > 1 else axes
            radius = min(1.0, max(radius / 2, 1.5 * distance))
        elif basis is not axes:
            # 盒角可能阻断旋转后的全部方向，回到原坐标轴再判定。
            basis = axes
        elif count >= budget:
            return finish("方向搜索预算用尽")
        elif radius <= plan.direction_tolerance:
            if valid_directions < len(x):
                return finish("当前步长下部分坐标轴无法评价")
            return finish("坐标轴轮询无改善且步长达标", True)
        else:
            radius /= 2
