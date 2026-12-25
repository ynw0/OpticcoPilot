"""DLS 的解析步、预算、拒步和工作台入口。"""

from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from opticcopilot.agent import _brief
from opticcopilot.api import app
from opticcopilot.design import Optimization, optimize
from opticcopilot.dls import damped_least_squares
from opticcopilot.model import Lens

singlet = Lens.model_validate_json((Path(__file__).parents[1] / "examples/singlet.json").read_text())
focus = dict(surface=2, parameter="gap", lower=47, upper=51)


def test_dls_analytic_step_and_budget():
    # GAP = 49 mm，目标 50 mm。列尺度阻尼 λ=1 时 Δgap = (50−49)/(1+λ)。
    plan = Optimization(method="dls", initial_damping=1, max_evaluations=3, variables=[focus],
                        limits={"operands": [dict(metric="GAP", surface=2, target=50)]})
    before = singlet.model_dump()
    result = optimize(singlet, plan)
    assert singlet.model_dump() == before
    assert result["evaluations"] == 3 and not result["converged"]
    step, = result["runs"][0]["dls"]["steps"]
    assert step["accepted"] and step["delta"] == pytest.approx([0.5], abs=1e-9)
    assert step["step_norm"] == pytest.approx(0.125)
    assert result["candidate"]["surfaces"][1]["gap"] == pytest.approx(49.5)
    assert result["after"]["rings"] == 12 and result["after"]["merit"] == pytest.approx(0.25)
    assert _brief(result)["runs"][0]["accepted"] == 1


def test_dls_bound_and_api():
    response = TestClient(app).post("/api/tool/optimize", json={
        "lens": singlet.model_dump(),
        "args": dict(method="dls", variables=[focus], starts=2, max_evaluations=10,
                     limits={"operands": [dict(metric="GAP", surface=2, target=55)]}),
    })
    assert response.status_code == 200
    result = response.json()
    assert result["candidate"]["surfaces"][1]["gap"] == 51
    for run in result["runs"]:
        assert run["converged"] and run["evaluations"] <= 10
        assert run["dls"]["steps"][0]["bounds"] == [{"index": 1, "side": "upper"}]


def test_dls_invalid_direction_and_rejected_trials():
    # 在 x=0.2 线性化 x²−1，第一次试步越过有效域。拒步后应沿用雅可比。
    calls = []

    def residual(x):
        calls.append(float(x[0]))
        if x[0] > 1.5 or 0.2 < x[0] < 0.201:
            raise ValueError("超出有效域")
        return x*x-1, None

    plan = Optimization(method="dls", max_evaluations=16)
    solution = damped_least_squares(residual, [0.2], ([0], [3]), plan, {})
    steps = solution.dls["steps"]
    assert calls[1] > calls[0] > calls[2]
    assert steps[0]["trial_cost"] is None and steps[0]["error"] == "超出有效域"
    assert steps[1]["evaluations"] == steps[0]["evaluations"] + 1
    assert steps[1]["damping"] > steps[0]["damping"]
    assert any(s["accepted"] for s in steps) and len(calls) <= plan.max_evaluations


def test_dls_independent_offset_and_impossible_efl():
    plan = Optimization(method="dls", max_evaluations=12, limits={
        "configurations": [{"name": "偏移", "offsets": [dict(surface=2, parameter="gap",
                                                        delta=1, lower=-2, upper=2)]}],
        "operands": [dict(metric="GAP", surface=2, target=49)],
    })
    result = optimize(singlet, plan)
    assert result["improved"] and result["candidate"] == singlet.model_dump()
    assert abs(result["candidate_plan"]["limits"]["configurations"][0]["offsets"][0]["delta"]) < 1e-6
    assert plan.local_variables[0][1].delta == 1
    impossible = Optimization(method="dls", variables=[focus], max_evaluations=10,
                              limits={"efl_mm": 60, "efl_tolerance_mm": 0.1})
    result = optimize(singlet, impossible)
    assert not result["feasible"] and not result["improved"] and result["selected_start"] is None


def test_dls_budget_includes_derivatives():
    with pytest.raises(ValueError, match="至少需要 3"):
        Optimization(method="dls", max_evaluations=2, variables=[focus])
