"""向导只在已有评价行之后追加；数值检查使用独立近轴关系和实光线。"""

import json
from copy import deepcopy
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from opticcopilot.agent import AssistantSettings, run_agent
from opticcopilot.api import app
from opticcopilot.design import MAX_OPERANDS, Optimization
from opticcopilot.model import Lens
from opticcopilot.tools import execute


def example(name="singlet"):
    path = Path(__file__).parents[1] / "examples" / (name + ".json")
    return Lens.model_validate_json(path.read_bytes())


def test_weighted_rms_and_axis_use_system_field_numbers():
    lens = Lens.model_validate(dict(example().model_dump(), fields=[0, 0, 0], fields_x=[-3, 0, 3],
                                    field_weights=[1, 2, 1]))
    result = execute("optimization_targets", {"max_axis_rms_um": 20}, lens)
    rows = Optimization.model_validate(result["plan"]).limits.operands
    assert [r.field_number for r in rows] == [1, 2, 3, 2]
    assert [r.weight for r in rows[:3]] == pytest.approx([0.25, 0.5, 0.25])
    assert rows[-1].hard and rows[-1].target == 20


def reviewed(**overrides):
    item = {
        "metric": "EFL",
        "name": "有效焦距",
        "priority": "hard",
        "relation": "±",
        "value": 5,
        "upper": 0.1,
        "unit": "cm",
        "source": "50±1 mm",
    }
    return {
        "confirmed": True,
        "source_text": "50±1 mm",
        "draft": {
            "purpose": "镜头调焦",
            "requirements": [{**item, **overrides}],
        },
    }


def test_weighted_rows_through_http_and_project():
    data = example("achromatic_doublet").model_dump()
    data.update(field_weights=[1, 2, 1], wavelength_weights=[2, 3, 5])
    lens = Lens.model_validate(data)
    options = {
        "plan": {"search_rings": 4, "limits": {"verification_rings": 9}},
        "scale_um": 20,
        "weight": 4,
        "min_edge_mm": 0.1,
        "min_center_mm": 1,
    }
    with TestClient(app) as client:
        response = client.post(
            "/api/tool/optimization_targets", json={"lens": data, "args": options}
        )
        assert response.status_code == 200, response.text
        result = response.json()
        plan = result["plan"]
        project = client.post(
            "/api/project",
            json={
                "format": "opticcopilot.project/1",
                "lens": data,
                "optimize": plan,
                "candidate": None,
                "tolerance": None,
                "history": [],
                "analysis": {},
            },
        )
        assert project.status_code == 200, project.text
        saved = project.json()["optimize"]
    assert saved["search_rings"] == 4
    rows = saved["limits"]["operands"]
    assert result["added_count"] == len(rows) == 13
    assert [r["weight"] for r in rows[:9]] == pytest.approx(
        [0.2, 0.4, 0.2, 0.3, 0.6, 0.3, 0.5, 1, 0.5]
    )
    assert [r["surface"] for r in rows[9:]] == [1, 2, 1, 2]
    report = execute("merit", saved["limits"], lens)
    assert report["rings"] == 9 and not report["violations"]
    assert report["merit"] == pytest.approx(4 * (report["weighted_rms_um"] / 20) ** 2)
    assert all(f["launched"] == 271 for line in report["lines"] for f in line["fields"])


def test_wizard_sampling_shared_by_comparison_and_diagnosis():
    lens = example("retrofocus")
    plan = execute(
        "optimization_targets",
        {
            "objective": "worst_rms",
            "min_air_mm": 0.5,
            "plan": {"search_rings": 3, "limits": {"verification_rings": 5}},
        },
        lens,
    )["plan"]
    baseline = execute("merit", plan["limits"], lens)
    diagnosis = execute("diagnose", {"plan": plan}, lens)
    assert diagnosis["sampling"]["rings"] == 5
    assert diagnosis["worst"]["launched"] == 91
    assert diagnosis["merit"] == pytest.approx(baseline["merit"])
    custom = execute("diagnose", {"plan": plan, "rings": 4}, lens)
    assert custom["sampling"]["rings"] == 4 and custom["worst"]["launched"] == 61
    plan.update(
        variables=[{"parameter": "gap", "surface": 4, "lower": 29, "upper": 32}],
        max_evaluations=8,
    )
    study = execute("candidate_study", {"plan": plan, "generated": 1}, lens)
    assert study["complete"] and study["search_rings"] == 3 and study["rings"] == 5
    assert study["original_merit"] == pytest.approx(baseline["merit"])
    for trial in study["trials"]:
        assert trial["result"]["search_rings"] == 3
        assert trial["result"]["after"]["rings"] == 5


def test_preserves_previous_rows_structure_bounds_and_seed():
    lens = example()
    previous = {
        "variables": [{"parameter": "gap", "surface": 2, "lower": 47, "upper": 51}],
        "limits": {
            "operands": [
                {"metric": "TTL", "weight": 0, "target": 0},
                {"metric": "MIN", "row_a": 1, "weight": 0, "target": 0},
            ],
            "configurations": [{"name": "近距", "object_distance_mm": 1000}],
        },
        "seed": 73,
        "rms_scale_um": 8,
    }
    original = deepcopy(previous)
    result = execute(
        "optimization_targets",
        {
            "plan": previous,
            "objective": "worst_rms",
            "max_axis_rms_um": 80,
            "max_ttl_mm": 56,
        },
        lens,
    )
    assert previous == original
    combined = execute(
        "merit_wizard",
        {"plan": result["plan"], "record": reviewed(), "evaluate": True},
        lens,
    )
    assert not combined["unresolved"] and not combined["conflicts"]
    draft = Optimization.model_validate(combined["proposal"])
    new = draft.limits.operands[result["existing_count"] :]
    assert [r.metric for r in new] == ["RMS", "MAX", "RMS", "TTL", "EFL", "EFL"]
    assert new[1].row_a == 3 and new[1].scale == 8 and new[0].weight == 0
    assert new[2].field_number == 1 and new[2].hard
    assert [(r.relation, r.target) for r in new[-2:]] == [(">=", 49), ("<=", 51)]
    for state in execute("merit", draft.limits.model_dump(), lens)["configurations"]:
        assert state["operands"][4]["value"] == max(
            f["rms_um"] for f in state["lines"][0]["fields"]
        )
    del draft.limits.operands[2:]
    assert draft == Optimization.model_validate(original)


def test_internal_gap_has_interior_minimum_and_matches_zoom():
    # S2 矢高 0.03r⁴−0.005r⁶ 在 r=2 mm 处达到最大值 0.16 mm。
    data = example().model_dump()
    data.update(
        fields=[0],
        epd=2,
        surfaces=[
            {"radius": None, "gap": 3, "n": 1.5, "clear": 3.2, "stop": True},
            {"radius": None, "gap": 2, "n": 1, "clear": 3.2, "a4": 0.03, "a6": -0.005},
            {"radius": None, "gap": 3, "n": 1.5, "clear": 3.2},
            {"radius": -60, "gap": 60, "n": 1, "clear": 3.2},
        ],
    )
    lens = Lens.model_validate(data)
    configs = [
        {"name": "移位", "offsets": [{"surface": 2, "parameter": "gap", "delta": 0.2}]}
    ]
    plan = execute(
        "optimization_targets",
        {"min_air_mm": 1.9, "plan": {"limits": {"configurations": configs}}},
        lens,
    )["plan"]
    before, after = execute("merit", plan["limits"], lens)["configurations"]
    for state, expected in [(before, 1.84), (after, 2.04)]:
        row = state["operands"][-1]
        assert row["height_mm"] == 2 and row["unit"] == "mm"
        assert row["value"] == pytest.approx(expected, abs=1e-12)
        assert row["violated"] == (expected < 1.9)
    sweep = execute(
        "zoom_sweep",
        {"limits": plan["limits"], "intervals": 2, "frequency_lp_mm": 10},
        lens,
    )
    for point, expected in zip(sweep["samples"], [1.84, 1.94, 2.04], strict=True):
        assert point["clearance"]["mm"] == pytest.approx(expected, abs=1e-12)


def test_custom_sampling_optimization_and_infeasible_manufacturing():
    lens = example()
    original = lens.model_dump()
    variable = {"surface": 2, "parameter": "gap", "lower": 47, "upper": 51}
    args = {
        "plan": {
            "method": "hammer",
            "seed": 61,
            "starts": 2,
            "variables": [variable],
            "max_evaluations": 10,
            "search_rings": 4,
            "limits": {"verification_rings": 10},
        },
        "min_edge_mm": 2,
        "min_center_mm": 4,
    }
    plan = execute("optimization_targets", args, lens)["plan"]
    result = execute("optimize", plan, lens)
    assert result["feasible"] and result["improved"]
    assert (
        result["hammer"]["search_rings"] == 4
        and result["hammer"]["verification_rings"] == 10
    )
    assert result["before"]["rings"] == result["after"]["rings"] == 10
    assert result["candidate"] == execute("optimize", plan, lens)["candidate"]
    scan = execute(
        "scan", {"limits": plan["limits"], "variable": variable, "points": 3}, lens
    )
    assert scan["rings"] == 10
    args["min_center_mm"] = 6
    impossible = execute("optimization_targets", args, lens)["plan"]
    failed = execute("optimize", impossible, lens)
    assert not failed["feasible"] and not failed["improved"]
    assert failed["candidate"] == original == lens.model_dump()
    assert any("GAP" in message for message in failed["after"]["violations"])


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"plan": {"search_rings": 15}}, "复核环数"),
        ({"min_air_mm": 0.5}, "内部空气间隙"),
        ({"objective": "none", "min_edge_mm": 1}, "缺少正权重"),
        (
            {
                "plan": {
                    "limits": {
                        "operands": [{"metric": "TTL", "target": 1}] * MAX_OPERANDS
                    }
                }
            },
            "超过",
        ),
    ],
)
def test_invalid_wizard_does_not_partially_append(options, message):
    before = deepcopy(options)
    with pytest.raises(ValueError, match=message):
        execute("optimization_targets", options, example())
    assert options == before


@pytest.mark.parametrize("locked", [True, False])
def test_agent_previews_existing_plan_without_adopting_or_bypassing_lock(locked):
    plan = Optimization.model_validate(
        {
            "variables": [{"surface": 2, "parameter": "gap", "lower": 47, "upper": 51}],
            "limits": {"operands": [{"metric": "TTL", "target": 0, "weight": 0}]},
        }
    )

    def respond(request):
        body = json.loads(request.content)
        tools = {item["function"]["name"] for item in body["tools"]}
        assert ("optimization_targets" in tools) == (not locked)
        last = body["messages"][-1]
        if last["role"] == "tool" or locked:
            if not locked:
                proposal = json.loads(last["content"])
                assert proposal["plan"]["limits"]["operands"][-1]["row_a"] == 2
            msg = {"role": "assistant", "content": "已核对"}
        else:
            msg = {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "a",
                        "type": "function",
                        "function": {
                            "name": "optimization_targets",
                            "arguments": json.dumps({"objective": "worst_rms"}),
                        },
                    }
                ],
            }
        return httpx.Response(200, json={"choices": [{"message": msg}]})

    result = run_agent(
        example(),
        "查看向导",
        working_plan=None if locked else plan,
        plan=plan if locked else None,
        settings=AssistantSettings(endpoint="http://test/v1", model="protocol-test"),
        transport=httpx.MockTransport(respond),
    )
    assert result["candidate"] is None and len(result["actions"]) == int(not locked)


@pytest.mark.parametrize(
    ("name", "front", "rear", "distance", "thickness"),
    [
        ("retrofocus", -30, 20, 20, 4),
        ("telephoto", 80, -60, 40, 4),
    ],
)
def test_two_group_systems(name, front, rear, distance, thickness):
    # 两个有光焦度的球面之间只有空气，出射平面前经过厚度 t 的玻璃。
    lens = example(name)
    efl = front * rear / (front + rear - distance)
    bfl = (1 - distance / front) * efl - thickness / 1.5
    expected = {"efl_mm": efl, "bfl_mm": bfl}
    for check in execute("compare", {}, lens)["checks"]:
        for value in check["values"].values():
            assert value == pytest.approx(expected[check["metric"]], abs=1e-8)
    variables = [
        {
            "surface": k,
            "parameter": "gap",
            "lower": lens.surfaces[k - 1].gap - 2,
            "upper": lens.surfaces[k - 1].gap + 2,
        }
        for k in (2, 4)
    ]
    generated = execute(
        "optimization_targets",
        {
            "objective": "worst_rms",
            "min_air_mm": 0.5,
            "min_edge_mm": 1,
            "min_center_mm": 2,
            "plan": {
                "variables": variables,
                "max_evaluations": 12,
                "limits": {"efl_mm": efl, "efl_tolerance_mm": efl * 0.01},
            },
        },
        lens,
    )
    result = execute("optimize", generated["plan"], lens)
    assert result["improved"] and result["feasible"]
    assert result["after"]["merit"] < result["before"]["merit"]


def test_confirmed_rows_match_manual_merit_and_preserve_sources_on_reuse():
    lens = example("retrofocus")
    record = reviewed(value=2, upper=0.02, source="焦距")
    record["source_text"] = "焦距、间隙、像距、边缘光斑、材料"
    record["draft"]["requirements"].extend(
        [
            {
                "name": "最小间隙",
                "metric": "min_gap",
                "surface": 2,
                "unit": "um",
                "relation": "range",
                "value": 500,
                "upper": 21000,
                "priority": "hard",
                "source": "间隙",
            },
            {
                "name": "轴向间距",
                "metric": "gap",
                "surface": 2,
                "unit": "mm",
                "relation": "=",
                "value": 20,
                "priority": "hard",
                "source": "间隙",
            },
            {
                "name": "边缘光斑",
                "metric": "RMS",
                "scope": "边缘视场",
                "unit": "mm",
                "relation": "<=",
                "value": 0.3,
                "priority": "target",
                "weight": 2,
                "scale": 10,
                "source": "边缘光斑",
            },
            {
                "name": "材料",
                "metric": "other",
                "relation": "text",
                "value": "待选",
                "priority": "target",
                "source": "材料",
            },
        ]
    )
    record["draft"]["variables"] = [
        {
            "parameter": "gap",
            "surface": 4,
            "lower": 2.7,
            "upper": 3.5,
            "unit": "cm",
            "source": "像距",
        }
    ]
    initial = [
        {"metric": "EFL", "target": 19.8, "relation": ">=", "weight": 0},
        {"metric": "MIN", "row_a": 1, "target": 0, "weight": 0},
    ]
    plan = {
        "variables": [{"surface": 4, "parameter": "gap"}],
        "search_rings": 4,
        "limits": {
            "operands": initial,
            "verification_rings": 8,
            "configurations": [{"name": "小孔径", "aperture": 3}],
        },
    }
    args = {"plan": plan, "record": record, "evaluate": True}
    original = deepcopy(args)
    result = execute("merit_wizard", args, lens)
    assert args == original and result["source_text"] == record["source_text"]
    assert result["unresolved"] == 1 and result["links"][4]["reason"]
    assert result["links"][5]["action"] == "补齐边界"
    assert result["proposal"]["variables"] == [
        {"surface": 4, "parameter": "gap", "lower": 27, "upper": 35}
    ]
    assert result["links"][0]["rows"] == [3, 4]
    assert result["sampling"]["rings"] == 8
    manual = [
        *initial,
        *[
            {
                "metric": metric,
                "target": value,
                "relation": op,
                "scale": scale,
                "hard": True,
                "surface": surface,
            }
            for metric, surface, lo, hi, scale in [
                ("EFL", None, 19.8, 20.2, 0.2),
                ("MINGAP", 2, 0.5, 21, 10.25),
                ("GAP", 2, 20, 20, 20),
            ]
            for op, value in [(">=", lo), ("<=", hi)]
        ],
        {
            "metric": "RMS",
            "target": 300,
            "field_deg": 20,
            "relation": "<=",
            "scale": 10,
            "weight": 2,
        },
    ]
    expected = execute("merit", {**plan["limits"], "operands": manual}, lens)
    actual = result["evaluation"]
    assert actual["merit"] == pytest.approx(expected["merit"])
    assert actual["violations"] == expected["violations"]
    for a, b in zip(actual["configurations"], expected["configurations"], strict=True):
        assert a["name"] == b["name"]
        assert a["operands"] == b["operands"]
    reused = execute("merit_wizard", {**args, "plan": result["proposal"]}, lens)
    assert reused["proposal"] == result["proposal"]
    assert reused["links"][5]["action"] == "复用"
    assert reused["evaluation"] == actual
    assert "零容差" in "".join(reused["notices"])


def test_requirement_conflicts_across_overlapping_conditions_and_configuration_limits():
    lens = example()
    record = reviewed(metric="RMS", value=20, upper=None, relation=">=", unit="um")
    plan = {
        "limits": {
            "configurations": [
                {"name": "近距", "max_rms_um": 12, "object_distance_mm": 2000}
            ],
            "operands": [
                {
                    "metric": "RMS",
                    "field_deg": 0,
                    "relation": "<=",
                    "target": 15,
                    "hard": True,
                }
            ],
        }
    }
    result = execute("merit_wizard", {"record": record, "plan": plan}, lens)
    assert any("近距" in c for c in result["conflicts"])
    assert any("重叠工况" in c for c in result["conflicts"])
    with pytest.raises(ValueError, match="重叠工况"):
        execute(
            "optimization_targets",
            {"plan": result["proposal"], "max_axis_rms_um": 10},
            lens,
        )


@pytest.mark.parametrize(
    "changes",
    [{"unit": "deg"}, {"relation": "<", "upper": None}, {"scope": "特殊工况"}],
)
def test_unsupported_requirements_are_not_silently_dropped(changes):
    record = reviewed(**changes)
    result = execute("merit_wizard", {"record": record}, example())
    assert result["unresolved"] == 1 and result["links"][0]["reason"]
    assert not result["proposal"]["limits"]["operands"]
    with pytest.raises(ValueError, match="确认需求表"):
        execute("merit_wizard", {"record": {**record, "confirmed": False}}, example())


def test_agent_uses_engineer_record_and_respects_disabled_merit():
    from opticcopilot.agent import prepare_agent
    from opticcopilot.requirements import RequirementsRecord

    lens = example()
    record = RequirementsRecord.model_validate(reviewed())
    for disabled in [False, True]:
        settings = AssistantSettings(
            mode="plan", disabled_tools={"merit"} if disabled else set()
        )
        functions = prepare_agent(lens, settings, requirements=record)[2]
        assert ("optimization_targets" in functions) == (not disabled)
        assert ("merit_wizard" in functions) == (not disabled)
        if not disabled:
            assert set(
                functions["merit_wizard"]["function"]["parameters"]["properties"]
            ) == {"evaluate"}
    assert "merit_wizard" not in prepare_agent(lens, AssistantSettings())[2]
