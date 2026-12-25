from pathlib import Path

import numpy as np
import pytest

from opticcopilot.design import Optimization, optimize
from opticcopilot.model import Lens
from opticcopilot.orthogonal import orthogonal_descent


def test_rotated_search_and_bounded_samples():
    # 两个耦合方程的唯一零点为 (0.7, 0.3)。
    calls = []

    def objective(point):
        x, y = point
        calls.append(point)
        return np.array([x+y-1, 2*x-y-1.1]), None

    plan = Optimization(method="orthogonal", max_evaluations=120)
    result = orthogonal_descent(objective, [0.1, 0.2], ([0, 0], [1, 1]), plan, {})
    assert result.x == pytest.approx([0.7, 0.3], abs=1e-4)
    assert len(calls) <= 120
    assert np.all((np.asarray(calls) >= 0) & (np.asarray(calls) <= 1))
    second = [s["direction"] for s in result.orthogonal["steps"] if s["sweep"] == 2]
    np.testing.assert_allclose(np.array(second) @ np.array(second).T, np.eye(2), atol=1e-12)


def test_invalid_probes_cannot_converge():
    def isolated(x):
        if x[0] != 0:
            raise ValueError("无效几何")
        return np.ones(1), None

    plan = Optimization(method="orthogonal", direction_tolerance=0.01)
    result = orthogonal_descent(isolated, [0], ([0], [1]), plan, {})
    assert not result.success
    assert result.orthogonal["last_error"] == "无效几何"
    assert not result.orthogonal["accepted_steps"]


def test_gap_interpolation_and_dense_verification():
    lens = Lens.model_validate_json((Path(__file__).parents[1] / "examples/singlet.json").read_text())
    plan = Optimization(method="orthogonal", max_evaluations=4,
                        variables=[dict(surface=2, parameter="gap", lower=47, upper=51)],
                        limits={"operands": [dict(metric="GAP", surface=2, target=49.25)]})
    result = optimize(lens, plan)
    assert result["evaluations"] == 4
    step, = result["runs"][0]["orthogonal"]["steps"]
    assert step["interval"] == [-0.2, 0.2]
    assert step["t"] == pytest.approx(0.25/4)
    assert result["candidate"]["surfaces"][1]["gap"] == pytest.approx(49.25)
    assert result["after"]["rings"] == 12 and result["improved"]
    assert lens.surfaces[1].gap == 49
