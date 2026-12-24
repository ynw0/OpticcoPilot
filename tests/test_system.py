import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from opticcopilot.agent import run_agent
from opticcopilot.api import app
from opticcopilot.design import (
    Limits,
    Optimization,
    Tolerance,
    assess,
    optimize,
    tolerance,
)
from opticcopilot.engines import (
    cases,
    compare,
    load_source,
    native_analysis,
    search_lenses,
)
from opticcopilot.illumination import Illumination, illuminate
from opticcopilot.imaging import sample_curve, trace
from opticcopilot.model import Lens, first_order

client = TestClient(app)
root = Path(__file__).resolve().parents[1]
singlet = Lens.model_validate_json((root / "examples/singlet.json").read_text())
gauss = Lens.model_validate_json((root / "opticcopilot/double_gauss.json").read_text())


@pytest.mark.parametrize(
    "lens,efl,bfl",
    [(singlet, 50.8474576271, 49.1525423729), (gauss, 50.0148740473, 29.4568359214)],
)
def test_engines(lens, efl, bfl):
    result = first_order(lens, 0)
    assert result["efl_mm"] == pytest.approx(efl, abs=1e-8)
    assert result["bfl_mm"] == pytest.approx(bfl, abs=1e-8)
    checks = compare(lens)
    assert len(checks) == 2 and all(r["spread_mm"] < 1e-9 for r in checks)


def test_physical():
    for changes in [
        {"radius": 0},
        {"clear": 60},
        {"stop": False},
        {"gap": -1},
        {"n": [1.5, 1.6]},
        {"gap": 0.1},
    ]:
        data = singlet.model_dump()
        data["surfaces"][0].update(changes)
        with pytest.raises(ValueError):
            Lens.model_validate(data)


def test_mtf():
    assert sample_curve([0, 20, 40], [1, 0.9, 0.8], 50) is None
    assert sample_curve([0, 20, 40], [1, 0.9, 0.8], 30) == pytest.approx(0.85)
    with pytest.raises(ValueError):
        sample_curve([0, 10, 10], [1, 0.8, 0.8], 5)
    result = trace(singlet, frequency=50, grid=64, detail=True)
    for f in result[0]["fields"]:
        assert f["launched"] == f["arrived"] == 217 and len(f["spots_um"]) == 217
        assert set(f["mtf"]) == {"T", "S"}
        for curve in f["mtf"].values():
            assert curve["modulation"][0] == pytest.approx(1.0)
    result[0]["fields"][1]["mtf"]["S"]["value"] = 0.0
    assert any(
        "5.0° S" in x for x in assess(result, Limits(min_mtf=0.01, frequency_lp_mm=50))
    )


def test_multiline():
    data = singlet.model_dump()
    data["wavelengths"] = [486.0, 656.0]
    data["surfaces"][0]["n"] = [1.52, 1.51]
    l = Lens.model_validate(data)
    assert len(compare(l)) == 4
    a, b = trace(l)
    assert a["efl_mm"] < b["efl_mm"]


def test_focus():
    baseline = gauss.model_dump()
    plan = Optimization(
        variables=[{"surface": 11, "parameter": "gap", "lower": 28, "upper": 31}]
    )
    result = optimize(gauss, plan)
    assert result["improved"] and result["after"]["rms_um"] < result["before"]["rms_um"]
    assert gauss.model_dump() == baseline
    assert result["candidate"]["surfaces"][:-1] == baseline["surfaces"][:-1]


def test_mc():
    plan = Tolerance(
        trials=8,
        seed=11,
        deviations=[{"surface": 2, "parameter": "gap", "sigma": 0.03}],
        limits={"max_rms_um": 90},
    )
    a = tolerance(singlet, plan)
    assert a == tolerance(singlet, plan)
    assert a["trials"] == a["passed"] + a["failed"] == 8
    plan.limits = Limits(min_mtf=0.1, frequency_lp_mm=1e6)
    plan.trials = 1
    result = tolerance(singlet, plan)
    assert result["unknown"] == 1 and result["yield_fraction"] is None


@pytest.mark.parametrize("block", [0.0, 1.0])
def test_power(block):
    r = illuminate(
        Illumination(power_w=1, radius_mm=10, distance_mm=10, blocker_radius_mm=block)
    )
    assert abs(r["received_w"] - r["analytic_w"]) < 0.01
    assert r["received_w"] + r["blocked_w"] + r["escaped_w"] == pytest.approx(1.0)
    assert r["analytic_w"] == pytest.approx(0.5 if not block else 0.46153846153846156)


def test_library():
    hit = search_lenses(50, 1)["candidates"][0]
    response = client.post(
        "/api/tool/inspect_lens",
        json={
            "args": {
                "record_id": hit["record_id"],
                "configuration_id": hit["configuration_id"],
                "prescription": "full",
            }
        },
    )
    assert response.status_code == 200
    assert response.json()["prescription"]["optical_models"]
    assert load_source(hit["record_id"])["schema"] == "opensci.project"
    assert any(c["name"] == "achromatic-imaging" for c in cases())
    project = load_source("achromatic-imaging")
    data = native_analysis(project, monitor="image", analysis="ghosts")
    assert data["analysis"]["execution"]["complete"]
    assert all(t["conserved"] for t in data["power"]["lines"])
    assert len(data["requirements"]["met"]) == 5


def test_agent(monkeypatch):
    monkeypatch.setenv("OPTIC_LLM_URL", "http://test/v1")
    monkeypatch.setenv("OPTIC_MODEL", "test-model")

    def respond(request):
        data = json.loads(request.content)
        if len(data["messages"]) == 2:
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "abc",
                        "type": "function",
                        "function": {"name": "compare", "arguments": "{}"},
                    }
                ],
            }
        else:
            reply = data["messages"][-1]
            assert reply["tool_call_id"] == "abc"
            assert json.loads(reply["content"])["checks"][0]["spread_mm"] < 1e-9
            message = {"role": "assistant", "content": "已计算"}
        return httpx.Response(200, json={"choices": [{"message": message}]})

    result = run_agent(gauss, "复核", transport=httpx.MockTransport(respond))
    assert result["actions"][0]["name"] == "compare"
    assert not result["candidate"]


def test_design_without_starting_lens(monkeypatch):
    monkeypatch.setenv("OPTIC_LLM_URL", "http://test/v1")
    monkeypatch.setenv("OPTIC_MODEL", "test-model")
    # 模型只提供工具参数，候选、调焦和复核均走实际数值计算。
    calls = [
        ("propose", singlet.model_dump()),
        (
            "optimize",
            {
                "variables": [
                    {"surface": 2, "parameter": "gap", "lower": 47, "upper": 51}
                ]
            },
        ),
        ("analyze", {}),
    ]

    def respond(request):
        body = json.loads(request.content)
        tools = {tool["function"]["name"] for tool in body["tools"]}
        i = len([m for m in body["messages"] if m["role"] == "tool"])
        if not i:
            assert {"search", "inspect_lens", "propose", "illuminate"} <= tools
            assert "optimize" not in tools and "analyze" not in tools
            assert "surfaces" not in body["messages"][-1]["content"]
        else:
            assert {"analyze", "optimize"} <= tools
        message = {"role": "assistant", "content": "已复核"}
        if i < len(calls):
            name, args = calls[i]
            message["tool_calls"] = [
                {
                    "id": str(i),
                    "type": "function",
                    "function": {"name": name, "arguments": json.dumps(args)},
                }
            ]
        return httpx.Response(200, json={"choices": [{"message": message}]})

    monkeypatch.setattr(
        "opticcopilot.api.run_agent",
        lambda lens, task, history, plan: run_agent(
            lens, task, history=history, plan=plan, transport=httpx.MockTransport(respond)
        ),
    )
    result = client.post("/api/agent", json={"task": "新建双凸透镜并调焦"}).json()
    proposal, focus, analysis = [action["result"] for action in result["actions"]]
    assert proposal["adopted"] and focus["improved"]
    assert result["candidate"] == focus["candidate"]
    assert analysis["lines"] == trace(Lens.model_validate(result["candidate"]))
    assert client.post("/api/tool/analyze", json={}).status_code == 422


def test_api():
    data = client.get("/api/start").json()
    assert data["lens"]["epd"] == 25
    result = client.post(
        "/api/tool/analyze", json={"lens": data["lens"], "args": {"frequency": 50}}
    )
    assert result.status_code == 200
    assert len(result.json()["lines"][0]["fields"]) == 3
    assert client.post("/api/tool/exec", json={"lens": data["lens"]}).status_code == 404
    assert (
        client.post(
            "/api/tool/compare", json={"lens": data["lens"], "args": {"wrong": 1}}
        ).status_code
        == 422
    )


def test_current_ghosts():
    response = client.post(
        "/api/tool/ghosts", json={"lens": singlet.model_dump(), "args": {"waist_mm": 1}}
    )
    data = response.json()
    assert data["complete"] and data["image_path_count"] == 1
    assert len(data["paths"][0]["components"]) == 2
    assert data["paths"][0]["relative_to_primary"] == pytest.approx(0.04**2, rel=0.01)
    assert data["native"]["power"]["lines"][0]["conserved"]


def test_unknown_source():
    assert client.get("/api/source/lens-unknown").status_code == 422


def test_constrained_selection():
    plan = Optimization(
        variables=[
            {"surface": 1, "parameter": "radius", "lower": 28, "upper": 32},
            {"surface": 11, "parameter": "gap", "lower": 28, "upper": 31},
        ],
        limits={"efl_mm": 50, "efl_tolerance_mm": 0.1},
    )
    result = optimize(gauss, plan)
    assert result["feasible"] and result["improved"]
    actual = first_order(Lens.model_validate(result["candidate"]), 0)
    assert abs(actual["efl_mm"] - 50) <= 0.1
    assert result["after"]["rms_um"] < result["before"]["rms_um"]


def test_multistart():
    plan = Optimization(
        variables=[{"surface": 2, "parameter": "gap", "lower": 47, "upper": 51}],
        starts=3,
        seed=7,
        max_evaluations=4,
    )
    result = optimize(singlet, plan)
    runs = result["runs"]
    assert runs == optimize(singlet, plan)["runs"]
    assert len(runs) == 3 and runs[0]["initial"] == [49]
    assert 47 <= runs[1]["initial"][0] <= 51
    assert runs[1]["initial"] != runs[2]["initial"]
    assert result["evaluations"] == sum(run["evaluations"] for run in runs)
    assert result["feasible"] and result["improved"]
    winner = runs[result["selected_start"] - 1]
    assert result["after"]["rms_um"] == winner["candidate_rms_um"]
    assert winner["candidate_rms_um"] == min(
        run["candidate_rms_um"] for run in runs if run["improved"]
    )


def test_multistart_impossible_constraint():
    # 像面移动无法改变有效焦距。额外起点也不能绕过焦距要求。
    plan = Optimization(
        variables=[{"surface": 2, "parameter": "gap", "lower": 47, "upper": 51}],
        starts=2,
        max_evaluations=3,
        limits={"efl_mm": 60, "efl_tolerance_mm": 0.1},
    )
    result = optimize(singlet, plan)
    assert not result["feasible"] and not result["improved"]
    assert result["selected_start"] is None
    assert result["candidate"] == singlet.model_dump()
    assert all(run["candidate_rms_um"] is None for run in result["runs"])


def test_field_rms_limits():
    limits = Limits(
        max_rms_um=50,
        field_rms=[
            {"field_deg": 0, "max_rms_um": 20},
            {"field_deg": 3.5, "max_rms_um": 60},
        ],
    )
    assert limits.rms_limit(3.5) == limits.rms_limit(7) == 50
    # 第一条谱线刚好达标，第二条谱线的轴上超限必须单列。
    rows = [
        {
            "wavelength_nm": wave,
            "fields": [{"field_deg": 0, "rms_um": rms, "arrived": 1, "launched": 1}],
        }
        for wave, rms in [(486, 20), (656, 21)]
    ]
    failures = assess(rows, limits)
    assert len(failures) == 1 and "656 nm / 0°" in failures[0]
    with pytest.raises(ValueError, match="重复"):
        Limits(field_rms=[limits.field_rms[0]] * 2)
    with pytest.raises(ValueError, match="3.5°"):
        tolerance(
            singlet,
            Tolerance(
                deviations=[{"surface": 2, "parameter": "gap", "sigma": 0.02}],
                limits=limits,
                trials=1,
                seed=42,
            ),
        )


def test_field_constrained_optimization():
    plan = Optimization(
        variables=[
            {"surface": 1, "parameter": "radius", "lower": 28, "upper": 32},
            {"surface": 11, "parameter": "gap", "lower": 28, "upper": 31},
        ],
        limits={
            "efl_mm": 50,
            "efl_tolerance_mm": 0.1,
            "field_rms": [{"field_deg": 0, "max_rms_um": 20}],
        },
    )
    result = optimize(gauss, plan)
    assert result["improved"] and result["feasible"]
    assert result["after"]["lines"][0]["fields"][0]["rms_um"] <= 20
