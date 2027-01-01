"""结构编辑的物理量、面号、条件与采用边界。使用真实目录和追迹。"""

from pathlib import Path

import pytest

from opticcopilot.model import Lens
from opticcopilot.modeling import MergeElement, merge_element
from opticcopilot.surface_edit import SurfaceEdit, edit_order
from opticcopilot.tools import execute

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def example(name):
    return Lens.model_validate_json((EXAMPLES / f"{name}.json").read_bytes())


def incident_unit_ray_power(lens, line):
    # 独立使用近轴 Snell 定律。入射平行光线高 1 mm，末面出射到空气。
    h, u, n = 1., 0., 1.
    for surface in lens.surfaces:
        n2 = surface.index(line)
        normal = -h/surface.radius if surface.radius else 0.
        u = normal + (u-normal)*n/n2
        h += surface.gap*u
        n = n2
    return -1000*u


@pytest.mark.parametrize("spaced", [False, True])
def test_doublet_power_and_vertices(spaced):
    base = example("achromatic_doublet").model_dump()
    if spaced:
        base["surfaces"].insert(1, dict(radius=-36, gap=1.25, n=1., clear=12.))
    lens = Lens.model_validate(base)
    n = len(lens.surfaces)
    spec = MergeElement(first_surface=1, last_surface=n, glass="schott:N-BK7", line=1)
    result = merge_element(lens, spec)
    changed = Lens.model_validate(result["candidate"])
    assert result["surface_order"] == [1, n]
    assert changed.surfaces[0].gap == (10.25 if spaced else 9)
    assert changed.surfaces[0].radius == 60 and changed.surfaces[0].stop
    assert changed.surfaces[1].gap == 96
    target = incident_unit_ray_power(lens, 1)
    assert result["power"]["target_dpt"] == pytest.approx(target, abs=1e-8)
    assert incident_unit_ray_power(changed, 1) == pytest.approx(target, abs=1e-8)
    assert result["power"]["wavelength_nm"] == 587.5618


def test_merge_preserves_interior_stop_by_rejecting_its_removal():
    data = example("achromatic_doublet").model_dump()
    data["surfaces"][0]["stop"] = False
    data["surfaces"][1]["stop"] = True
    with pytest.raises(ValueError, match="光阑 S2"):
        merge_element(Lens.model_validate(data), MergeElement(first_surface=1, last_surface=3, glass=1.5))


def test_prepend_window_moves_all_references_together():
    lens = example("singlet")
    context = dict(
        optimize=dict(stages=dict(glass_surfaces=[1], asphere_surfaces=[2]),
                      variables=[dict(surface=2, parameter="gap", lower=40, upper=60)],
                      limits=dict(configurations=[dict(name="离焦", offsets=[dict(
                          surface=2, parameter="gap", delta=0.1)])])),
        tolerance=dict(deviations=[dict(parameter="element_decenter_x_mm", surface=1, end_surface=2, sigma=.01)],
                       compensators=[dict(surface=2, parameter="gap", span=.1),
                                     dict(surface=1, parameter="radius", span=.1)],
                       limits={}, trials=20, seed=3),
        zoom=dict(blanks=[dict(surface=1, diameter_mm=22)]),
        requirements=dict(source_text="可调后截距", draft=dict(variables=[dict(surface=2, parameter="gap")])))
    surfaces = [dict(radius=None, gap=2, n=1.5, clear=10), dict(radius=None, gap=1, n=1, clear=10),
                *lens.surfaces]
    spec = SurfaceEdit(lens=lens, order=[0, 0, 1, 2], surfaces=surfaces, context=context)
    edit = edit_order(spec)
    mapped = edit["context"]
    assert edit["space_order"] == [0, 0, 1, 2]
    assert mapped["optimize"]["variables"][0]["surface"] == 4
    assert mapped["optimize"]["limits"]["configurations"][0]["offsets"][0]["surface"] == 4
    assert mapped["optimize"]["stages"]["glass_surfaces"] == [3]
    assert mapped["optimize"]["stages"]["asphere_surfaces"] == [4]
    assert mapped["zoom"]["blanks"][0]["surface"] == 3
    assert mapped["requirements"]["draft"]["variables"][0]["surface"] == 4
    dev = mapped["tolerance"]["deviations"][0]
    assert (dev["surface"], dev["end_surface"]) == (3, 4)
    assert [c["surface"] for c in mapped["tolerance"]["compensators"]] == [4, 3]
    assert spec.context.optimize.variables[0].surface == 2


def test_split_requires_explicit_space_then_verifies_all_conditions():
    lens = example("singlet")
    plan = dict(limits=dict(operands=[dict(metric="GAP", surface=1, target=5)],
                            configurations=[dict(name="离焦", offsets=[dict(surface=2, parameter="gap", delta=.2)])]))
    args = dict(first_surface=1, mode="air_spaced", air_gap_mm=.45, frequency_lp_mm=10,
                grid=64, context=dict(optimize=plan))
    pending = execute("split_element", args, lens)
    assert not pending["adoptable"] and "candidate" not in pending
    assert pending["conflicts"][0]["path"] == "optimize.operands[1]"
    assert pending["surface_order"] == [1, 0, 0, 2]
    resolved = execute("split_element", dict(args, assignments={"optimize.operands[1]": 3}), lens)
    assert resolved["adoptable"]
    assert resolved["candidate"]["surfaces"][1]["gap"] == .45
    assert resolved["candidate_plan"]["limits"]["operands"][0]["surface"] == 3
    for report in (resolved["comparison"]["reference"], resolved["comparison"]["changed"]):
        assert len(report["conditions"]) == 4
        assert report["mtf_coverage"]["measured"] == 8
        assert {r["configuration"] for r in report["conditions"]} == {"基准", "离焦"}
        assert all(r["working_fno"] > 0 and r["launched"] >= r["arrived"] > 0 for r in report["conditions"])


def test_missing_mtf_never_becomes_an_adoptable_or_zero_result():
    result = execute("insert_element", dict(kind="window", after_surface=0, glass=1.5,
                     clear_mm=9, front_gap_mm=.45, frequency_lp_mm=1e6, grid=64), example("singlet"))
    assert "candidate" not in result and not result["adoptable"]
    assert result["preview"]["surfaces"][1]["gap"] == .45
    assert result["preview"]["surfaces"][0]["clear"] == 9
    report = result["comparison"]["changed"]
    assert report["mtf_coverage"]["missing"]
    assert report["worst"]["mtf_t"] is None


def test_same_budget_focus_search_and_remapped_plan(monkeypatch):
    monkeypatch.setenv("OPTICCOPILOT_INPROCESS", "1")
    plan = dict(method="dls", search_rings=4, max_evaluations=6, seed=19,
                limits=dict(verification_rings=6),
                variables=[dict(surface=2, parameter="gap", lower=35, upper=70)])
    result = execute("insert_element", dict(kind="window", after_surface=0, glass=1.5, clear_mm=10,
                     grid=64, frequency_lp_mm=10, context=dict(optimize=plan),
                     refocus=False, reoptimize=True), example("singlet"))
    assert result["comparison"]["reoptimized"]
    assert result["comparison"]["reference"]["sampling"] == result["comparison"]["changed"]["sampling"]
    assert result["candidate_plan"]["variables"][0]["surface"] == 4
    assert result["optimized_reference"]["plan"]["variables"][0]["surface"] == 2
    assert result["search"]["seed"] == 19 and result["search"]["max_evaluations"] == 6
    assert all(row["evaluations"] > 0 for row in result["search"]["scores"])


def test_agent_uses_working_context_and_project_roundtrip(monkeypatch):
    import json

    import httpx

    from opticcopilot import agent, api
    from opticcopilot.design import Optimization, Tolerance

    monkeypatch.setenv("OPTICCOPILOT_INPROCESS", "1")
    lens = example("singlet")
    plan = Optimization(variables=[dict(surface=2, parameter="gap", lower=40, upper=60)])
    tol = Tolerance(limits={}, trials=10, seed=1, deviations=[dict(surface=1, parameter="radius", sigma=.01)])
    opts = agent.AssistantSettings(endpoint="https://model.test/v1", model="optics", stream=False,
                                   progressive_tools=False, disabled_tools={"spawn_subagents"})

    def reply(request):
        body = json.loads(request.content)
        messages = [m for m in body["messages"] if m["role"] == "tool"]
        message = {"role": "assistant", "content": ""}
        if not messages:
            params = next(t["function"]["parameters"] for t in body["tools"] if t["function"]["name"] == "insert_element")
            assert not {"context", "assignments"}.intersection(params["properties"])
            args = dict(kind="window", after_surface=0, glass=1.5, grid=64, frequency_lp_mm=10, refocus=False)
            message["tool_calls"] = [dict(id="1", type="function",
                                          function=dict(name="insert_element", arguments=json.dumps(args)))]
        else:
            assert json.loads(messages[-1]["content"])["adopted"]
            message["content"] = "已插入保护窗"
        return httpx.Response(200, json={"choices": [{"message": message}]})

    out = agent.run_agent(lens, "在首面前插入保护窗", working_plan=plan, tolerance=tol, settings=opts,
                          transport=httpx.MockTransport(reply))
    project = api.Project(format="opticcopilot.project/1", lens=lens, optimize=plan, tolerance=tol, history=[],
                          analysis={}, candidate=out["candidate"], candidate_plan=out["candidate_plan"],
                          candidate_context=out["candidate_context"])
    restored = api.validate_project(api.Project.model_validate_json(project.model_dump_json()))
    assert restored.candidate_plan.variables[0].surface == 4
    assert restored.candidate_context.tolerance.deviations[0].surface == 3
    assert restored.tolerance.deviations[0].surface == 1
