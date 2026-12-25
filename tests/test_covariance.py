"""真实制造误差联合抽样的物理约束、统计量和光学复算回归。"""

from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from opticcopilot.api import app
from opticcopilot.design import (
    Tolerance,
    _covariance_factor,
    _draw_errors,
    _ErrorStatistics,
)
from opticcopilot.model import Lens

lens = Lens.model_validate_json(
    (Path(__file__).resolve().parents[1] / "examples/singlet.json").read_text()
)


def plan(**changes):
    raw = {
        "deviations": [
            {"surface": 1, "parameter": "radius", "sigma": 0.02, "bias": 0.005},
            {"surface": 1, "parameter": "gap", "sigma": 0.01, "bias": -0.003},
            {"surface": 2, "parameter": "gap", "sigma": 0.005},
        ],
        "covariance": [
            [0.0004, 0.0001, -0.00004],
            [0.0001, 0.0001, -0.00001],
            [-0.00004, -0.00001, 0.000025],
        ],
        "limits": {"max_rms_um": 1000},
        "trials": 6,
        "seed": 218,
        "keep_samples": True,
    }
    raw.update(changes)
    return Tolerance.model_validate(raw)


@pytest.mark.parametrize(
    "matrix,reason",
    [
        ([[0.0004]], "行列数"),
        ([[0.0005, 0, 0], [0, 0.0001, 0], [0, 0, 0.000025]], "对角线"),
        ([[0.0004, 0.0001, 0], [0, 0.0001, 0], [0, 0, 0.000025]], "对称"),
        (
            [
                [0.0004, 0.0002, 0.0001],
                [0.0002, 0.0001, -0.00005],
                [0.0001, -0.00005, 0.000025],
            ],
            "半正定",
        ),
    ],
)
def test_covariance_validation(matrix, reason):
    with pytest.raises(ValueError, match=reason):
        plan(covariance=matrix)


@pytest.mark.parametrize("field,value", [("distribution", "uniform"), ("group", 2)])
def test_covariance_rejects_ambiguous_distribution(field, value):
    settings = plan().model_dump()
    settings["deviations"][0][field] = value
    with pytest.raises(ValueError, match="不可与"):
        Tolerance.model_validate(settings)


def test_covariance_sampling_statistics_and_singular_matrix():
    p = plan()
    factor = _covariance_factor(p.covariance, p.deviations)
    rng = np.random.default_rng(p.seed)
    statistics = _ErrorStatistics(p)
    draws = []
    for _ in range(12000):
        draw = _draw_errors(rng, p.deviations, factor)
        statistics.add(draw)
        draws.append(draw)
    report = statistics.report()
    assert report["mode"] == "covariance"
    assert report["count"] == len(draws)
    np.testing.assert_allclose(report["sample_mean"], np.mean(draws, axis=0))
    np.testing.assert_allclose(report["sample_covariance"], np.cov(draws, rowvar=False))
    np.testing.assert_allclose(
        report["sample_correlation"], np.corrcoef(draws, rowvar=False)
    )
    np.testing.assert_allclose(
        report["sample_correlation"], report["target_correlation"], atol=0.03
    )
    # 完全相关/反相关的秩亏矩阵物理上合法。
    sigma = np.array([d.sigma for d in p.deviations])
    signed = sigma * [1, -1, 1]
    p = plan(covariance=np.outer(signed, signed).tolist())
    factor = _covariance_factor(p.covariance, p.deviations)
    draw = _draw_errors(rng, p.deviations, factor)
    z = (np.asarray(draw) - [d.bias for d in p.deviations]) / sigma
    np.testing.assert_allclose(z, z[0] * np.array([1, -1, 1]), atol=1e-7)


def test_covariance_tolerance_and_replay_real_http():
    p = plan(compensator={"surface": 2, "parameter": "gap", "span": 0.01, "steps": 1})
    client = TestClient(app)
    body = {"lens": lens.model_dump(), "args": p.model_dump()}
    validation = client.post("/api/plan/tolerance", json=body)
    assert validation.status_code == 200, validation.text
    result = client.post("/api/tool/tolerance", json=body)
    assert result.status_code == 200, result.text
    r = result.json()
    assert r["error_statistics"]["count"] == p.trials
    assert r["passed"] > 0 and r["adjustments"]
    draws = [row["errors"] for row in r["samples"]]
    np.testing.assert_allclose(
        r["error_statistics"]["sample_covariance"], np.cov(draws, rowvar=False)
    )
    for sample in (1, p.trials):
        replay = client.post(
            "/api/tool/tolerance_replay",
            json={
                "lens": lens.model_dump(),
                "args": {"plan": p.model_dump(), "sample": sample},
            },
        )
        assert replay.status_code == 200, replay.text
        row = replay.json()
        assert row["errors"] == draws[sample - 1]
        assert row["raw_state"] == r["samples"][sample - 1]["raw_state"]
        assert row["state"] == r["samples"][sample - 1]["state"]
        assert row["shift"] == r["samples"][sample - 1]["shift"]
    # 统计量无需保留所有工件明细；单样本协方差不可定义。
    p.keep_samples = False
    p.trials = 1
    r = client.post(
        "/api/tool/tolerance", json={"lens": lens.model_dump(), "args": p.model_dump()}
    ).json()
    assert "samples" not in r and r["error_statistics"]["count"] == 1
    assert r["error_statistics"]["sample_mean"] == draws[0]
    assert r["error_statistics"]["sample_covariance"] is None


def test_legacy_error_group_sampling_statistics():
    p = plan(covariance=None)
    p.deviations[0].group = 5
    p.deviations[1].group = -5
    p.deviations[0].distribution = p.deviations[1].distribution = "uniform"
    stats = _ErrorStatistics(p)
    rng = np.random.default_rng(p.seed)
    for _ in range(15):
        stats.add(_draw_errors(rng, p.deviations))
    r = stats.report()
    assert r["mode"] == "groups"
    assert r["target_correlation"][0][1] == pytest.approx(-1)
    assert r["sample_correlation"][0][1] == pytest.approx(-1)
