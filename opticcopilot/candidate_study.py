"""用同一份优化方案独立求解各初始设计，保留每一项的输入和复核结果。"""

from pydantic import Field, model_validator
from scipy.stats import qmc

from .design import Optimization, optimize, summary
from .jobs import progress
from .model import Lens, Model, field_identity
from .reporting import on_reference_conditions


class CandidateStudy(Model):
    plan: Optimization = Field(default_factory=Optimization, description="公共优化方案。没有变量时只按 limits 复核。")
    generated: int = Field(default=0, ge=0, le=8, description="在共享变量与结构独立增量的边界内用拉丁超立方生成的初始设计数")
    alternatives: list[Lens] = Field(default_factory=list, max_length=8, description="其他完整镜头，使用当前镜头系统工况和公共优化方案")

    @model_validator(mode="after")
    def check_count(self):
        if not 1 <= self.generated + len(self.alternatives) <= 8:
            raise ValueError("除当前镜头外，请生成或提供合计 1 至 8 个初始方案。")
        return self


def _score(trial):
    row = {k: trial[k] for k in ("number", "name", "origin")}
    if "error" in trial:
        return dict(row, state="error", error=trial["error"])
    result = trial["result"]
    after = result["after"]
    states = after.get("configurations") or [after]
    fields = [
        dict(configuration=state.get("name", "基准"), wavelength_nm=line["wavelength_nm"],
             **field_identity(f), rms_um=f["rms_um"], ray_fraction=f["arrived"] / f["launched"])
        for state in states for line in state["lines"] for f in line["fields"]
    ]
    pupils = [line["epd_mm"] for state in states for line in state["lines"]]
    focal_lengths = [line["efl_mm"] for state in states for line in state["lines"]]
    if "runs" in result:
        row.update(evaluations=result["evaluations"], verification_evaluations=result["verification_evaluations"],
                   invalid=result["invalid"], converged=result["converged"], improved=result["improved"])
    return dict(row, state="fail" if after["violations"] else "pass",
                initial_merit=result.get("before", after)["merit"], merit=after["merit"],
                weighted_rms_um=after["weighted_rms_um"], violations=after["violations"],
                worst_rms=max(fields, key=lambda f: f["rms_um"]),
                min_ray_fraction=min(f["ray_fraction"] for f in fields),
                epd_range_mm=[min(pupils), max(pupils)], efl_range_mm=[min(focal_lengths), max(focal_lengths)])


def _run_trial_worker(start_dict: dict, plan_dict: dict) -> dict:
    start = Lens.model_validate(start_dict)
    local = Optimization.model_validate(plan_dict)
    if local.variables or local.local_variables or local.stages:
        outcome = optimize(start, local, record_trace=False)
        if outcome["candidate_plan"] is None:
            outcome["candidate_plan"] = plan_dict
        return outcome
    return dict(after=summary(start, local.limits), candidate=start_dict, candidate_plan=plan_dict)


def candidate_study(lens: Lens, spec: CandidateStudy):
    plan = spec.plan
    refine = bool(plan.variables or plan.local_variables or plan.stages)
    if plan.limits.operands and not any(op.weight for op in plan.limits.operands):
        raise ValueError("评价表只有监视行，比较前请设置正权重目标。")
    trials = [dict(number=1, name=lens.name, origin="reference")]
    for other in spec.alternatives:
        trials.append(dict(number=len(trials)+1, name=other.name, origin="provided", other=other))
    if spec.generated:
        x, (lower, upper) = plan.bounds(lens)
        sampler = qmc.LatinHypercube(d=len(x), rng=plan.seed)
        for i, point in enumerate(qmc.scale(sampler.random(spec.generated), lower, upper), 1):
            trials.append(dict(number=len(trials)+1, name=f"分层起点 {i}", origin="latin_hypercube",
                               point=point.tolist()))

    for trial in trials:
        start, local = lens, plan
        try:
            if trial["origin"] == "provided":
                other = trial.pop("other")
                trial["original"] = other.model_dump(mode="json")
                start, common = on_reference_conditions(lens, other)
                trial["overrides"] = {k: trial["original"][k] for k in common if trial["original"][k] != common[k]}
            elif trial["origin"] == "latin_hypercube":
                start, limits = plan.at_point(lens, trial["point"])
                local = plan.model_copy(update={"limits": limits})
            start_dump = start.model_dump(mode="json")
            local_dump = local.model_dump(mode="json")
            trial.update(initial=start_dump, initial_plan=local_dump)
        except (ValueError, ArithmeticError) as exc:
            trial["error"] = str(exc) or type(exc).__name__

    scores, best = evaluate_trials(trials, "多方案比较")
    reference = trials[0].get("result")
    before = reference.get("before", reference["after"]) if reference else None
    # 当前镜头也参加同预算求解。是否值得交给工程师审阅，另与未改动的输入比较。
    improved = bool(best and before and (before["violations"] or scores[best - 1]["merit"] < before["merit"]))
    result = dict(kind="candidate_study", trials=trials, scores=scores, best_number=best,
                  improved=improved, complete=all("error" not in t for t in trials),
                  method=plan.method if refine else None, seed=plan.seed, starts=plan.starts if refine else None,
                  max_evaluations=plan.max_evaluations if refine else None,
                  search_rings=plan.search_rings if refine else None, rings=plan.limits.verification_rings)
    if before:
        result.update(original_merit=before["merit"], original_violations=before["violations"])
    if improved:
        winner = trials[best-1]["result"]
        result.update(candidate=winner["candidate"], candidate_plan=winner["candidate_plan"])
    return result


def evaluate_trials(trials, label):
    """Solve each prepared prescription with its own validated plan, ranking only verified results."""
    from concurrent.futures import ThreadPoolExecutor

    from . import compute_pool, jobs

    prepared = [t for t in trials if "error" not in t]
    use_pool = (
        len(prepared) > 1
        and not compute_pool.is_inprocess_mode()
        and not jobs.is_worker_process()
    )
    if use_pool:
        pool = compute_pool.get_pool()
        cancel_check = jobs.bound_cancel_check()
        bound_prog = jobs.bound_progress()
        done_count = 0

        def _dispatch(trial):
            nonlocal done_count
            try:
                res = pool.run_callable(
                    "opticcopilot.candidate_study:_run_trial_worker",
                    trial["initial"],
                    trial["initial_plan"],
                    cancel_check=cancel_check,
                )
                trial["result"] = res
            except (ValueError, ArithmeticError) as exc:
                trial["error"] = str(exc) or type(exc).__name__
            done_count += 1
            bound_prog(f"{label} · 已完成 {done_count}/{len(prepared)}", done_count, len(prepared))

        with ThreadPoolExecutor(max_workers=min(len(prepared), pool.max_workers)) as ex:
            futs = [ex.submit(_dispatch, item) for item in prepared]
            for fut in futs:
                fut.result()
    else:
        for trial in prepared:
            progress(f"{label} · {trial['name']}", trial["number"], len(trials))
            try:
                trial["result"] = _run_trial_worker(trial["initial"], trial["initial_plan"])
            except (ValueError, ArithmeticError) as exc:
                trial["error"] = str(exc) or type(exc).__name__

    scores = [_score(t) for t in trials]
    eligible = sorted((s for s in scores if s["state"] == "pass"), key=lambda s: s["merit"])
    for i, score in enumerate(eligible):
        score["rank"] = eligible[i-1]["rank"] if i and score["merit"] == eligible[i-1]["merit"] else i+1
    best = eligible[0]["number"] if eligible else None
    return scores, best
