"""本地 Hammer 以单透镜和已知轴向尺寸核对候选归属与预算。"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from opticcopilot.agent import _brief
from opticcopilot.api import app
from opticcopilot.design import Optimization, optimize
from opticcopilot.model import Lens

lens = Lens.model_validate_json((Path(__file__).parents[1] / "examples/singlet.json").read_text())
focus = dict(surface=2, parameter="gap", lower=47, upper=51)


def test_seeded_hammer_keeps_verified_alternatives():
    plan = Optimization(method="hammer", variables=[focus], max_evaluations=5, seed=8,
                        limits={"operands": [dict(metric="GAP", surface=2, target=49.5)]})
    before = lens.model_dump()
    report = optimize(lens, plan)
    runs = report["runs"]
    assert len(runs) == 6 and runs == optimize(lens, plan)["runs"]
    assert lens.model_dump() == before
    assert report["evaluations"] <= report["hammer"]["search_budget"] == 30
    assert [r["origin"]["kind"] for r in runs] == [
        "original", "local", "latin_hypercube", "local", "local", "latin_hypercube"
    ]
    assert sorted(int((runs[i]["initial"][0]-47)/2) for i in (2, 5)) == [0, 1]
    assert runs[1]["origin"]["center"] == runs[0]["alternative"]["point"]
    assert report["verification_evaluations"] == sum(len(r["verification"]) for r in runs)
    for run in runs:
        assert run["evaluations"] <= 5
        alt = run["alternative"]
        assert run["verification"][alt["index"]-1]["state"] == "pass"
        gap = alt["lens"]["surfaces"][1]["gap"]
        assert alt["merit"] == pytest.approx((gap-49.5)**2)
        assert alt["point"] == [gap]
    assert report["after"]["merit"] == min(r["alternative"]["merit"] for r in runs)
    assert _brief(report)["runs"][2]["origin"] == "latin_hypercube"


def test_feasible_does_not_imply_improved():
    plan = Optimization(method="hammer", variables=[focus], starts=2, max_evaluations=3,
                        limits={"operands": [dict(metric="GAP", surface=2, target=49)]})
    result = optimize(lens, plan)
    assert result["feasible"] and not result["improved"]
    assert result["candidate"] == lens.model_dump() and result["selected_start"] is None
    assert all(r["alternative"] and not r["improved"] for r in result["runs"])


def test_hammer_does_not_relax_impossible_constraints():
    # 改变像距不能使这个厚透镜的有效焦距变为 60 mm。
    plan = Optimization(method="hammer", variables=[focus], starts=2, max_evaluations=3,
                        limits={"efl_mm": 60, "efl_tolerance_mm": 0.1})
    result = optimize(lens, plan)
    assert not result["improved"] and not result["feasible"]
    assert all(r["alternative"] is None for r in result["runs"])
    assert all(v["state"] == "fail" for r in result["runs"] for v in r["verification"])


def test_hammer_local_offset_over_http():
    plan = dict(method="hammer", starts=2, max_evaluations=6, limits={
        "configurations": [{"name": "移动像面", "offsets": [
            dict(surface=2, parameter="gap", lower=-2, upper=2, delta=1)
        ]}],
        "operands": [dict(metric="GAP", surface=2, target=49)],
    })
    response = TestClient(app).post("/api/tool/optimize", json={"lens": lens.model_dump(), "args": plan})
    assert response.status_code == 200
    data = response.json()
    best = data["runs"][data["selected_start"]-1]["alternative"]
    assert best["lens"] == lens.model_dump()
    assert best["candidate_plan"] == data["candidate_plan"]
    delta = best["candidate_plan"]["limits"]["configurations"][0]["offsets"][0]["delta"]
    assert best["point"] == [delta]
    assert best["merit"] == pytest.approx(delta**2 / 2)


def test_hammer_limits():
    with pytest.raises(ValueError, match="至少需要 2"):
        Optimization(method="hammer", starts=1, variables=[focus])
    with pytest.raises(ValueError, match="至少需要 3"):
        Optimization(method="hammer", max_evaluations=2, variables=[focus])
