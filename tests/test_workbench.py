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
            "settings": {"endpoint": "http://test/v1", "model": "test-model", "progressive_tools": False},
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


@pytest.mark.parametrize(("distance", "gap"), [(None, 2900/59), (100, 100)])
def test_focus_after_thick_element_power(distance, gap):
    from opticcopilot.design import Parameter, manufacturing_lens, modified

    data = lens.model_dump()
    data["object_distance_mm"] = distance
    data["surfaces"][-1]["radius"] = None
    # 两个 +10 D 折射面，n=1.5，厚 5 mm，合成光焦度 59/3 D。
    # 无限远轴上光线在末面高 29/30，物距 100 时首面出射平行。
    data["solves"] = [
        dict(kind="paraxial_focus", surface=2, wavelength_nm=546),
        dict(kind="power", surface=2, scope="element", target_dpt=59/3, wavelength_nm=546),
    ]
    solved = Lens.model_validate(data)
    assert solved.surfaces[1].radius == pytest.approx(-50, abs=1e-10)
    assert solved.surfaces[1].gap == pytest.approx(gap, abs=1e-10)
    rows = execute("solve_report", {}, solved)["rows"]
    assert [r["residual"] for r in rows] == pytest.approx([0, 0], abs=1e-10)
    # 制造时曲率误差不能让第二面及像面自动补偿。
    piece = modified(manufacturing_lens(solved), [Parameter(surface=1, parameter="radius")], [51])
    assert piece.surfaces[1] == solved.surfaces[1]
    assert len(solved.solves) == 2


def test_ray_height_and_angle_against_spherical_snell():
    from math import asin, degrees, sqrt, tan

    data = lens.model_dump()
    data["surfaces"][0]["radius"] = 60
    data["surfaces"][1]["radius"] = None
    # 首面光阑，轴向平行光入射。按球面法线和两次 Snell 折射独立推算。
    h = 2.5
    z = 50-sqrt(50**2-h**2)
    u = asin(h/75)-asin(h/50)
    y = h+(5-z)*tan(u)
    exit_angle = asin(1.5*np.sin(u))
    ray = dict(wavelength_nm=546, field_deg=0, px=0, py=0.5)
    data["solves"] = [
        dict(kind="ray_angle", surface=1, target_deg=degrees(u),
             lower_curvature=0.01, upper_curvature=0.03, **ray),
        dict(kind="ray_height", surface=2, target_mm=0.25, **ray),
    ]
    solved = Lens.model_validate(data)
    assert solved.surfaces[0].radius == pytest.approx(50, abs=1e-7)
    assert solved.surfaces[1].gap == pytest.approx((0.25-y)/tan(exit_angle), abs=1e-7)
    angle, height = execute("solve_report", {}, solved)["rows"]
    assert angle["actual"] == pytest.approx(degrees(u), abs=1e-7)
    assert height["ray"]["xyz_mm"][1] == pytest.approx(0.25, abs=1e-8)
    data["solves"][0]["target_deg"] = 10
    with pytest.raises(ValueError, match="区间未夹住目标"):
        Lens.model_validate(data)


def test_flat_solution_and_invalid_reference():
    data = lens.model_dump()
    for rule in (dict(kind="power", target_dpt=0),
                 dict(kind="ray_angle", target_deg=0, lower_curvature=-0.01, upper_curvature=0.01)):
        data["solves"] = [dict(surface=1, wavelength_nm=546, **rule)]
        result = Lens.model_validate(data)
        assert result.surfaces[0].radius is None
        assert execute("solve_report", {}, result)["rows"][0]["curvature_per_mm"] == 0
    data["solves"] = [dict(kind="ray_height", surface=2, wavelength_nm=546, py=0)]
    with pytest.raises(ValueError, match="斜率"):
        Lens.model_validate(data)
    data["wavelengths"] = [486]
    with pytest.raises(ValueError, match="波长表"):
        Lens.model_validate(data)


def test_linked_material_and_cross_column_pickup():
    data = lens.model_dump()
    data["wavelengths"] = [486, 656]
    data["surfaces"][0]["n"] = [1.52, 1.51]
    data["surfaces"].insert(1, dict(n=1, radius=None, gap=3, clear=10))
    data["solves"] = [
        dict(kind="power", surface=3, target_dpt=10.2, wavelength_nm=656),
        dict(kind="material", surface=2, source=1),
        dict(kind="pickup", surface=2, parameter="clear", source=2, source_parameter="gap", factor=3),
    ]
    result = Lens.model_validate(data)
    assert result.surfaces[1].clear == 9
    assert result.surfaces[1].n == [1.52, 1.51]
    assert result.surfaces[2].radius == pytest.approx(-50, abs=1e-10)
    data["solves"][-1]["source_parameter"] = "a4"
    with pytest.raises(ValueError, match="量纲"):
        Lens.model_validate(data)
    data["solves"][-1] = dict(kind="material", surface=1, source=2)
    with pytest.raises(ValueError, match="循环依赖"):
        Lens.model_validate(data)


def test_configuration_motion_and_forward_pickup():
    from opticcopilot.design import resolved_configurations

    data = lens.model_dump()
    data["surfaces"][-1]["gap"] = 10
    data["surfaces"].extend(lens.model_dump()["surfaces"])
    data["surfaces"][2]["stop"] = False
    base = Lens.model_validate(data)
    group = dict(surface=3, group_end=4, parameter="gap")
    plan = Optimization(limits={"configurations": [
        dict(name="远端", offsets=[dict(**group, pickup="中间", factor=-2, delta=1)]),
        dict(name="中间", offsets=[dict(**group, delta=1, lower=-3, upper=3)]),
    ]})
    x, bounds = plan.bounds(base)
    assert x.tolist() == [1] and bounds == ([-3], [3])
    _, limits = plan.at_point(base, [2])
    far, middle = resolved_configurations(limits.configurations)
    # 坐标正向朝像面。S3–S4 右移 2 mm 或左移 3 mm，首末顶点总长不变。
    assert [s.gap for s in middle.build(base).surfaces] == [5, 12, 5, 47]
    assert [s.gap for s in far.build(base).surfaces] == [5, 7, 5, 52]
    assert [s.gap for s in base.surfaces] == [5, 10, 5, 49]
    assert plan.limits.configurations[1].offsets[0].delta == 1
    with pytest.raises(ValueError, match="循环依赖"):
        Limits(configurations=[
            dict(name="A", offsets=[dict(**group, pickup="B", delta=0)]),
            dict(name="B", offsets=[dict(**group, pickup="A", delta=0)]),
        ])


def test_independent_configuration_candidate_and_local_limits():
    plan = Optimization(limits={
        "operands": [dict(metric="GAP", surface=2, target=50)],
        "configurations": [dict(name="位置一", offsets=[
            dict(surface=2, parameter="gap", delta=0, lower=-2, upper=2)
        ])],
    })
    result = optimize(lens, plan)
    # 基准间隔 49 mm 固定。两结构权重相同，局部变量使第二项残差归零。
    assert result["candidate"] == lens.model_dump()
    assert result["improved"]
    assert result["after"]["merit"] == pytest.approx(0.5, abs=1e-8)
    chosen = Optimization.model_validate(result["candidate_plan"])
    assert chosen.local_variables[0][1].delta == pytest.approx(1, abs=1e-6)
    assert plan.local_variables[0][1].delta == 0
    report = execute("merit", dict(max_rms_um=10000, configurations=[
        dict(name="高分辨率", max_rms_um=1e-6)
    ]), lens)
    assert not report["configurations"][0]["violations"]
    assert report["configurations"][1]["violations"]


def test_mechanical_sweep_keeps_focus_drift_and_invalid_positions():
    data = lens.model_dump()
    data["solves"] = [dict(kind="paraxial_focus", surface=2, wavelength_nm=546)]
    base = Lens.model_validate(data)
    args = dict(intervals=2, frequency_lp_mm=10, max_focus_error_mm=0.3, limits={
        "configurations": [
            dict(name="移动像面", offsets=[dict(surface=2, parameter="gap", delta=1)]),
            dict(name="越界", offsets=[dict(surface=2, parameter="gap", delta=-60)]),
        ]
    })
    result = execute("zoom_sweep", args, base)
    rows = result["samples"]
    assert len(rows) == 5
    assert [r["focus_error_mm"][0] for r in rows[:3]] == pytest.approx([0, -0.5, -1], abs=1e-9)
    assert rows[1]["state"] == "fail"
    assert rows[-1]["state"] == "invalid"
    assert not result["all_sampled_pass"]
    assert base.surfaces[-1].gap == pytest.approx(2900/59)


def test_nonuniform_cam_and_manual_detector():
    from opticcopilot.cam import CamPath
    from opticcopilot.zoom import ZoomSweep, prepare_path

    args = dict(angles_deg=[0, 10, 40], interpolation="pchip", compensation="manual",
                shifts_mm=[0, -0.5, -2], limits={"configurations": [
                    dict(name="一", offsets=[dict(surface=2, parameter="gap", delta=1)]),
                    dict(name="二", offsets=[dict(surface=2, parameter="gap", delta=4)]),
                ]})
    spec = ZoomSweep(**args)
    base, path, _, _ = prepare_path(lens, spec)
    cam = CamPath(base, path, spec)
    # 两段斜率相同，保形三次应退化为直线。
    assert cam.geometry(25, None).surfaces[-1].gap == pytest.approx(51.5, abs=1e-12)
    assert float(cam.detector(25)) == pytest.approx(-1.25, abs=1e-12)
    args["interpolation"] = "smoothstep"
    cam = CamPath(base, path, ZoomSweep(**args))
    # t=1/4，3t²−2t³=5/32，两端斜率为零。
    assert cam.geometry(2.5, None).surfaces[-1].gap == pytest.approx(49+5/32)
    assert float(cam.detector(10, 1)) == pytest.approx(0, abs=1e-12)
    args["angles_deg"] = [0, 40, 10]
    with pytest.raises(ValueError, match="严格递增"):
        ZoomSweep(**args)


def test_best_detector_shift_translation_and_stroke():
    from opticcopilot.cam import best_detector_shift

    shifted = lens.model_dump()
    shifted["surfaces"][-1]["gap"] += 2
    other = Lens.model_validate(shifted)
    a = best_detector_shift(lens, 6, 100)
    b = best_detector_shift(other, 6, 100)
    # 同一出射光束在另一个截面计算，最佳像面的绝对位置不变。
    assert b["optimum_mm"] == pytest.approx(a["optimum_mm"]-2, abs=1e-8)
    far = other if abs(b["optimum_mm"]) >= 1 else lens
    limited = best_detector_shift(far, 6, 0.1)
    assert limited["clipped"] and abs(limited["shift_mm"]) == pytest.approx(0.1)


def test_cam_finds_narrow_barrel_zone_between_uniform_samples():
    from opticcopilot.assembly import assembly_check
    from opticcopilot.cam import CamPath
    from opticcopilot.zoom import ZoomSweep, prepare_path

    # 第二片平板厚 1，前顶点从 15 到 25，筒段 17.9–18.1。
    # 外径 24，内径 23。禁区为 [16.9, 18.1]，常规 0、0.5、1 位置均在区间外。
    data = lens.model_dump()
    data["surfaces"][1]["gap"] = 10
    data["surfaces"].extend([dict(radius=None, gap=1, clear=10, n=1.5),
                             dict(radius=None, gap=20, clear=10, n=1)])
    spec = ZoomSweep(intervals=2, blanks=[dict(surface=3, diameter_mm=24)],
                     bores=[dict(start_mm=17.9, end_mm=18.1, inner_diameter_mm=23)],
                     limits=dict(configurations=[dict(name="右端", offsets=[
                         dict(surface=3, group_end=4, parameter="gap", delta=10)])]))
    base, path, _, assembly = prepare_path(Lens.model_validate(data), spec)
    cam = CamPath(base, path, spec)
    assert any(abs(x-0.25) < 1e-10 for x in cam.critical(assembly))
    for t in [0, 0.25, 0.5, 1]:
        sample = cam.geometry(t, None)
        z = np.cumsum([0, *(s.gap for s in sample.surfaces)])
        report = assembly_check(z, assembly, 0)
        assert bool(report["violations"]) == (t == 0.25)
        assert report["barrel"]["radial_gap_mm"] == -0.5


def test_adaptive_sweep_reports_exhausted_budget():
    args = dict(intervals=2, frequency_lp_mm=10, interpolation="smoothstep", rings=4,
                adaptive=dict(depth=3, extra_samples=1, focus_mm=0.001),
                limits=dict(configurations=[dict(name="右端", offsets=[
                    dict(surface=2, parameter="gap", delta=1)])]))
    report = execute("zoom_sweep", args, lens)
    assert not report["refinement_complete"]
    assert any("达到加点预算" in u["reasons"] for u in report["unresolved"])
    mid = next(r for r in report["samples"] if r["source"] == "adaptive")
    assert mid["drive"] == pytest.approx(0.25)
    assert "近轴焦面" in mid["reasons"]
