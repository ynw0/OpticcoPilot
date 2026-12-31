"""有界阻尼最小二乘。变量用可调区间归一化，残差由设计模块逐次追迹。"""

import math

import numpy as np
from scipy.optimize import OptimizeResult, lsq_linear


def damped_least_squares(evaluate, start, bounds, plan, feasible_points, *, batch=None):
    """用 BVLS 求解增广系统，按实际下降与线性预测的比值调整阻尼。"""
    lower, upper = np.asarray(bounds, dtype=float)
    width = upper - lower
    x = np.asarray(start, dtype=float)
    damping = plan.initial_damping
    budget = plan.max_evaluations
    evaluations = 0
    steps = []
    diagnostics = dict(initial_damping=damping, difference_step=plan.difference_step,
                       steps=steps, initial_cost=None, last_error=None)

    def finish(message, success=False):
        diagnostics.update(final_damping=damping, final=x.tolist(),
                           accepted_steps=sum(s["accepted"] for s in steps))
        return OptimizeResult(x=x, success=success, message=message, dls=diagnostics)

    def sample(point, computed=None):
        nonlocal evaluations
        evaluations += 1
        try:
            residual, merit = evaluate(point) if computed is None else evaluate(point, computed)
            cost = float(residual @ residual)
            if not math.isfinite(cost):
                raise ValueError("残差平方和非有限值。")
            return residual, cost, merit
        except (ValueError, ArithmeticError) as exc:
            diagnostics["last_error"] = str(exc)
            return None

    first = sample(x)
    if first is None:
        return finish("起点无法评价")
    residual, cost, merit = first
    diagnostics["initial_cost"] = cost
    if merit is not None:
        feasible_points[tuple(x)] = merit

    while True:
        if cost == 0:
            return finish("残差为零", True)
        if evaluations + len(x) + 1 > budget:
            return finish("剩余预算不足一次线性化和试步")
        # 优先向区间较宽一侧差分。光线或几何无效时只尝试另一侧，绝不对惩罚常量求导。
        jac = np.empty((len(residual), len(x)))
        signs = np.where(upper-x >= x-lower, 1., -1.)
        probes = np.tile(x, (len(x), 1))
        np.fill_diagonal(probes, np.clip(x + signs*plan.difference_step*width, lower, upper))
        reports = batch(probes) if batch else [None]*len(x)
        retry = []
        for j, (probe, report) in enumerate(zip(probes, reports, strict=True)):
            h = (probe[j]-x[j])/width[j]
            result = sample(probe, report)
            if result is None or h == 0:
                retry.append(j)
            else:
                jac[:, j] = (result[0]-residual)/h
        for j in retry:
            if evaluations >= budget:
                return finish("差分评价预算用尽")
            probe = x.copy()
            probe[j] = np.clip(x[j]-signs[j]*plan.difference_step*width[j], lower[j], upper[j])
            h = (probe[j]-x[j])/width[j]
            result = sample(probe) if h else None
            if result is None:
                return finish(f"变量 {j+1} 无有效差分方向")
            jac[:, j] = (result[0]-residual)/h

        # Marquardt 列尺度，防止曲率半径与高阶非球面系数的量级差主导阻尼。
        scale = np.linalg.norm(jac, axis=0)
        scale[scale == 0] = 1
        scaled = jac / scale
        gradient = scaled.T @ residual
        gradient[((x == lower) & (gradient > 0)) | ((x == upper) & (gradient < 0))] = 0
        if np.linalg.norm(gradient, ord=np.inf) <= 1e-9 * max(1, math.sqrt(cost)):
            return finish("投影梯度达标", True)
        rhs = np.r_[-residual, np.zeros(len(x))]
        limits = ((lower-x) / width * scale, (upper-x) / width * scale)
        # 拒步后复用同一线性化，在边界内重新求解所有自由变量。
        while True:
            if evaluations >= budget:
                return finish("试步评价预算用尽")
            matrix = np.vstack((scaled, math.sqrt(damping) * np.eye(len(x))))
            fit = lsq_linear(matrix, rhs, bounds=limits, method="bvls")
            if not fit.success:
                return finish("有界线性子问题未收敛")
            trial = np.clip(x + width * (fit.x / scale), lower, upper)
            trial[fit.active_mask < 0] = lower[fit.active_mask < 0]
            trial[fit.active_mask > 0] = upper[fit.active_mask > 0]
            delta = trial - x
            step = delta / width
            change = jac @ step
            predicted = float(-change @ (2 * residual + change))
            if predicted <= 0:
                return finish("线性模型无有效下降方向")
            sampled = sample(trial)
            trial_cost = sampled[1] if sampled is not None else None
            ratio = (cost - trial_cost) / predicted if sampled is not None else None
            accepted = ratio is not None and ratio > 1e-4
            hits = [dict(index=j+1, side="lower" if value == lower[j] else "upper")
                    for j, value in enumerate(trial) if value in (lower[j], upper[j])]
            steps.append(dict(evaluations=evaluations, damping=damping, cost=cost,
                              trial_cost=trial_cost, predicted_decrease=predicted, gain_ratio=ratio,
                              step_norm=float(np.linalg.norm(step)), delta=delta.tolist(),
                              bounds=hits, accepted=accepted,
                              error=None if sampled is not None else diagnostics["last_error"]))
            if ratio is None or ratio < 0.25:
                if damping >= 1e12 and not accepted:
                    return finish("阻尼达到上限仍未找到下降步")
                damping = min(1e12, damping * 4)
            elif ratio > 0.75:
                damping = max(1e-12, damping / 3)
            if accepted:
                x = trial
                residual, cost, merit = sampled
                if merit is not None:
                    feasible_points[tuple(x)] = merit
                if steps[-1]["step_norm"] <= 1e-9 and damping <= 1:
                    return finish("接受步长达标", True)
                break
