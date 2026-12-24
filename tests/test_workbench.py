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
