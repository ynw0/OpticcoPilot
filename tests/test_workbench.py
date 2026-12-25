"""校核工作台展示、优化约束与工具调用使用相同的光学数据。"""

import json
from pathlib import Path

import httpx
import numpy as np
import pytest

from opticcopilot.agent import Exchange, run_agent
from opticcopilot.design import Limits, Optimization, assess, optimize
from opticcopilot.model import Lens
from opticcopilot.tools import execute

lens = Lens.model_validate_json(
    (Path(__file__).resolve().parents[1] / "examples/singlet.json").read_bytes()
)


def test_real_ray_reports():
    report = execute("aberrations", {"points": 17}, lens)
    # 轴对称系统的轴上横向像差为奇函数，子午与弧矢方向一致。
    axial = report["fans"][0]
    x = np.asarray(axial["sagittal_um"])
    y = np.asarray(axial["tangential_um"])
    np.testing.assert_allclose(x, y, atol=1e-8)
    np.testing.assert_allclose(x, -x[::-1], atol=1e-8)
    assert np.max(abs(x)) > 0
    edge = report["distortion"][-1]
    chief = execute("single_ray", {"field_deg": 5}, lens)
    assert chief["arrived"] and len(chief["path"]) == 3
    assert edge["chief_mm"] == pytest.approx(chief["path"][-1]["xyz_mm"][1], abs=1e-9)
    assert edge["percent"] == pytest.approx(
        100 * (edge["chief_mm"] / edge["ideal_mm"] - 1)
    )
    with pytest.raises(ValueError, match="单位圆"):
        execute("single_ray", {"px": 1, "py": 1}, lens)


def test_diffraction_and_distortion_limits():
    psf = execute("diffraction", {"grid": 64}, lens, detail=True)
    assert np.max(psf["intensity"]) == pytest.approx(1)
    assert min(psf["pixel_um"]) > 0
    lines = execute("analyze", {"with_distortion": True}, lens, detail=True)["lines"]
    axial, edge = lines[0]["fields"]
    assert axial["distortion_pct"] is None and axial["ee80_um"] > 0
    bound = abs(edge["distortion_pct"])
    assert not assess(lines, Limits(max_distortion_pct=bound))
    assert "畸变" in assess(lines, Limits(max_distortion_pct=bound / 2))[0]


def test_global_search():
    plan = Optimization(
        method="differential_evolution",
        max_evaluations=20,
        seed=7,
        variables=[{"surface": 2, "parameter": "gap", "lower": 47, "upper": 51}],
        limits={"max_distortion_pct": 5},
    )
    result = optimize(lens, plan)
    assert result["candidate"] == optimize(lens, plan)["candidate"]
    assert 0 < result["evaluations"] <= 20
    assert result["feasible"] and not result["after"]["violations"]


def test_agent_uses_selected_prescription(monkeypatch):
    monkeypatch.setenv("OPTIC_LLM_URL", "http://test/v1")
    monkeypatch.setenv("OPTIC_MODEL", "test-model")

    def reply(request):
        body = json.loads(request.content)
        assert [m["role"] for m in body["messages"]] == [
            "system",
            "user",
            "assistant",
            "user",
        ]
        assert body["messages"][1]["content"] == "只允许调焦"
        assert lens.model_dump_json() in body["messages"][-1]["content"]
        return httpx.Response(200, json={"choices": [{"message": {"content": "收到"}}]})

    run_agent(
        lens,
        "复核",
        history=[Exchange(task="只允许调焦", answer="已记录")],
        transport=httpx.MockTransport(reply),
    )


@pytest.mark.parametrize("wavelengths", [[546.074], [486.1, 656.3]])
def test_spot_matrix_analyze_api(wavelengths):
    from fastapi.testclient import TestClient

    from opticcopilot.api import app, double_gauss

    prescription = double_gauss().model_dump()
    prescription["wavelengths"] = wavelengths
    if len(wavelengths) == 2:
        # 测试用折射率数组，刻意使两条谱线的几何落点不同。
        prescription["surfaces"][0]["n"] = [1.795, 1.788]
    with TestClient(app) as client:
        response = client.post(
            "/api/tool/analyze",
            json={"lens": prescription, "args": {"rings": 4}},
        )
    assert response.status_code == 200, response.text
    lines = response.json()["lines"]
    assert [line["wavelength_nm"] for line in lines] == wavelengths
    for line in lines:
        assert [field["field_deg"] for field in line["fields"]] == prescription[
            "fields"
        ]
        for field in line["fields"]:
            spots = np.asarray(field["spots_um"])
            assert spots.shape == (field["arrived"], 2)
            assert 0 < field["arrived"] <= field["launched"]
            assert np.isfinite(spots).all()
            np.testing.assert_allclose(spots.mean(axis=0), [0, 0], atol=1e-8)
            assert field["rms_um"] == pytest.approx(
                np.sqrt(np.mean(np.sum(spots**2, axis=1))), abs=1e-8
            )
            assert "mtf" not in field
    if len(wavelengths) == 2:
        assert lines[0]["fields"][0]["rms_um"] != pytest.approx(
            lines[1]["fields"][0]["rms_um"]
        )


@pytest.mark.parametrize("remove_tilt", [False, True])
def test_opd_axis_sections(remove_tilt):
    from fastapi.testclient import TestClient

    from opticcopilot.api import app

    # Deliberately clip peripheral rays at the second surface.
    data = lens.model_dump()
    data["surfaces"][1]["clear"] = 3
    clipped = Lens.model_validate(data)
    args = {"line": 0, "field_deg": 0, "rings": 8, "remove_tilt": remove_tilt}
    with TestClient(app) as client:
        response = client.post("/api/tool/wavefront", json={"lens": data, "args": args})
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["reference"] == "chief_ray_sphere"
    assert report["remove_tilt"] == remove_tilt
    assert report["arrived"] < report["launched"]
    samples = np.asarray(report["samples"])
    for direction, along, across in (("sagittal", 0, 1), ("tangential", 1, 0)):
        section = report["sections"][direction]
        positions = section["pupil"]
        values = section["opd_waves"]
        assert len(positions) == len(values) == section["launched"]
        assert positions == sorted(positions)
        assert positions[0] == pytest.approx(-1)
        assert positions[-1] == pytest.approx(1)
        assert values[0] is None and values[-1] is None
        valid = [
            (x, v) for x, v in zip(positions, values, strict=True) if v is not None
        ]
        assert len(valid) == section["arrived"]
        expected = samples[np.isclose(samples[:, across], 0, atol=1e-10, rtol=0)]
        expected = expected[np.argsort(expected[:, along])]
        np.testing.assert_allclose(valid, expected[:, [along, 2]], atol=1e-10)
        # Axial rotational symmetry; the opposite sides of each cut agree.
        np.testing.assert_allclose(
            np.asarray(valid)[:, 1], np.asarray(valid)[::-1, 1], atol=1e-8
        )
    # The same numerical output is available to model and MCP callers.
    summary = execute("wavefront", args, clipped)
    assert "samples" not in summary
    assert summary["sections"] == report["sections"]


def test_empty_start_and_explicit_example():
    from fastapi.testclient import TestClient

    from opticcopilot.api import app

    with TestClient(app) as client:
        blank = client.get("/api/start").json()["lens"]
        assert len(blank["surfaces"]) == 2
        assert all(s["radius"] is None and s["n"] == 1 for s in blank["surfaces"])
        example = client.get("/api/examples/double-gauss").json()
        assert example["epd"] == 25 and example["fields"] == [0, 10, 15]
        assert client.post("/api/tool/exec", json={"lens": example}).status_code == 404
        assert client.post("/api/tool/analyze", json={}).status_code == 422
        bad = {"lens": example, "args": {"rings": 0}}
        assert client.post("/api/tool/spot_matrix", json=bad).status_code == 422


def test_agent_proposal_optimization_and_matrix_revisions(monkeypatch):
    from fastapi.testclient import TestClient

    from opticcopilot.api import app

    start = lens.model_dump()
    start["surfaces"][1]["gap"] = 47
    calls = [
        ("propose", start),
        ("optimize", {"variables": [{"surface": 2, "parameter": "gap", "lower": 46, "upper": 51}]}),
        ("spot_matrix", {"rings": 4}),
    ]

    def reply(request):
        body = json.loads(request.content)
        names = {t["function"]["name"] for t in body["tools"]}
        index = sum(m["role"] == "tool" for m in body["messages"])
        assert ("spot_matrix" in names) == (index > 0)
        assert ("optimize" in names) == (index > 0)
        message = {"role": "assistant", "content": "已完成"}
        if index < len(calls):
            name, args = calls[index]
            message["tool_calls"] = [{"id": str(index), "type": "function",
                                      "function": {"name": name, "arguments": json.dumps(args)}}]
        return httpx.Response(200, json={"choices": [{"message": message}]})

    def with_transport(*args, **kwargs):
        return run_agent(*args, **kwargs, transport=httpx.MockTransport(reply))

    monkeypatch.setattr("opticcopilot.api.run_agent", with_transport)
    with TestClient(app) as client:
        response = client.post("/api/agent", json={
            "task": "从空白设计生成镜头并调焦，用点列矩阵复核。",
            "settings": {"endpoint": "http://test/v1", "model": "test-model"},
        })
        assert response.status_code == 200, response.text
        data = response.json()
        proposal, focus, matrix = data["actions"]
        assert proposal["result"]["adopted"] and focus["result"]["improved"]
        assert [x["input_revision"] for x in data["actions"]] == [0, 1, 2]
        assert data["candidate"] == focus["result"]["candidate"]
        check = client.post("/api/tool/analyze", json={"lens": data["candidate"], "args": {"rings": 4}})
        fields = check.json()["lines"][0]["fields"]
        for sample, measured in zip(matrix["result"]["lines"][0]["fields"], fields, strict=True):
            assert sample["rms_um"] == pytest.approx(measured["rms_um"], abs=1e-8)


@pytest.mark.parametrize("rings", [7, 8])
def test_opd_cross_and_shared_plane(rings):
    args = {"rings": rings, "field_deg": 5, "remove_tilt": True, "section_points": 65}
    report = execute("wavefront", args, lens, detail=True)
    samples = np.asarray(report["samples"])
    center = samples[np.hypot(samples[:, 0], samples[:, 1]) < 1e-10, 2].item()
    for section in report["sections"].values():
        np.testing.assert_allclose(section["pupil"], np.linspace(-1, 1, 65), atol=1e-12)
        assert section["opd_waves"][32] == pytest.approx(center, abs=1e-8)
        assert section["launched"] == 65


def test_common_reference_and_independent_detector_motion():
    data = lens.model_dump()
    data["wavelengths"] = [486.1, 656.3]
    data["surfaces"][0]["n"] = [1.52, 1.50]
    data["solves"] = [{"kind": "length", "surface": 2, "start": 1, "end": 3, "target_mm": 54}]
    linked = Lens.model_validate(data)
    result = execute("spot_matrix", {
        "reference": "common_centroid", "defocus_mm": [0, 0.5],
        "configurations": [{"name": "缩瞳", "aperture": 6}],
    }, linked, detail=True)
    assert len(result["lines"]) == 8
    assert linked.surfaces[-1].gap == 49
    for i in range(0, 8, 2):
        a, b = [row["fields"][1] for row in result["lines"][i:i+2]]
        assert a["reference_mm"] == b["reference_mm"] == a["centroid_mm"]
        assert abs(b["centroid_offset_um"][1]) > 0
        np.testing.assert_allclose(np.mean(b["spots_um"], axis=0), b["centroid_offset_um"], atol=1e-9)
        assert b["reference_rms_um"]**2 == pytest.approx(
            b["rms_um"]**2 + np.dot(b["centroid_offset_um"], b["centroid_offset_um"])
        )
    assert result["lines"][0]["fields"][0]["rms_um"] != pytest.approx(
        result["lines"][2]["fields"][0]["rms_um"]
    )


def test_solve_dependency_order_and_invalid_references():
    from math import sqrt

    data = lens.model_dump()
    data["solves"] = [
        {"kind": "length", "surface": 2, "start": 1, "end": 3, "target_mm": 54},
        {"kind": "edge", "surface": 1, "target_mm": 2},
        {"kind": "pickup", "surface": 2, "parameter": "radius", "source": 1, "factor": -1},
    ]
    data["surfaces"][0]["radius"] = 60
    linked = Lens.model_validate(data)
    first, last = linked.surfaces
    # 等半径双凸球面，中心厚度 = 边厚 + 两倍球冠高度。
    assert last.radius == -60
    assert first.gap == pytest.approx(2 + 2*(60-sqrt(60**2 - 10**2)), abs=1e-10)
    assert first.gap + last.gap == pytest.approx(54)
    assert data["surfaces"][1]["radius"] == -50
    with pytest.raises(ValueError, match="求解控制"):
        execute("scan", {"variable": {"surface": 2, "parameter": "gap", "lower": 45, "upper": 55}}, linked)
    data["solves"].append({"kind": "pickup", "surface": 1, "parameter": "radius", "source": 2})
    with pytest.raises(ValueError, match="循环依赖"):
        Lens.model_validate(data)
