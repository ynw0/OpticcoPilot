"""独立解析面型、装配尺寸和工作台评价表交叉验证。"""

import json
from copy import deepcopy
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from opticcopilot.agent import AssistantSettings, run_agent
from opticcopilot.api import app
from opticcopilot.assembly import (
    Blank,
    Bore,
    assembly_check,
    assembly_limits,
    axial_envelope,
    minimum_thickness,
)
from opticcopilot.design import Operand
from opticcopilot.model import Lens, minimum_gap
from opticcopilot.tools import execute


def pair(gap=1):
    # 相向的两个面均为 z=r²/20。两曲面轴向间距处处为 gap。
    return Lens.model_validate(
        {
            "name": "双抛物面量规",
            "fields": [0],
            "epd": 2,
            "wavelengths": [546],
            "surfaces": [
                {"radius": 20, "gap": 2, "clear": 3.3, "n": 1.5, "stop": True},
                {"radius": 10, "conic": -1, "gap": gap, "clear": 3.3, "n": 1},
                {"radius": 10, "conic": -1, "gap": 2, "clear": 3.3, "n": 1.5},
                {"radius": -20, "gap": 19, "clear": 3.3, "n": 1},
            ],
        }
    )


def spacer(**kwargs):
    return {
        "surface": 2,
        "inner_radius_mm": 1,
        "outer_radius_mm": 3,
        "thickness_mm": 0.7,
        **kwargs,
    }


def test_flat_spacer_needs_two_independent_controlling_radii():
    lens = pair()
    assert minimum_gap(lens, 2)["mm"] == pytest.approx(1)
    result = execute("optimization_targets", {"spacers": [spacer()]}, lens)
    (row,) = result["dimensions"]
    assert row["unit"] == "mm" and row["metric"] == "SPACER"
    assert row["front"] == pytest.approx({"surface": 2, "z_mm": 2.45, "height_mm": 3})
    assert row["back"] == pytest.approx({"surface": 3, "z_mm": 3.05, "height_mm": 1})
    assert row["value"] == pytest.approx(0.6) and row["margin_mm"] == pytest.approx(
        -0.1
    )
    assert row["violated"] and row["overlaps_clear"] and not row["uses_land"]
    for r, a, b, before, after in row["section_mm"]:
        assert (a, b, before, after) == pytest.approx(
            (r * r / 20, r * r / 20, 0.4 - r * r / 20, r * r / 20 - 0.1)
        )
    assert execute("merit", result["plan"]["limits"], pair(0.3))["operands"][-1][
        "value"
    ] == pytest.approx(-0.1)


def test_inter_sample_asphere_rim_lands_envelope_and_barrel():
    raw = pair().model_dump()
    # 前面最高点位于 129 点网格之间。S3 与 S4 都是平面。
    for s in raw["surfaces"]:
        s.update(radius=None, conic=0)
    raw["surfaces"][0].update(a4=0.03, a6=-0.005)
    lens = Lens.model_validate(raw)
    for bounds in [{}, {"rim": True, "inner_radius_mm": 1.9}]:
        result = minimum_thickness(lens, 1, **bounds)
        assert result["mm"] == pytest.approx(1.84, abs=1e-9)
        assert result["height_mm"] == pytest.approx(2, abs=1e-9)
    rim = minimum_thickness(lens, 1, rim=True, inner_radius_mm=2.5)
    assert rim["mm"] == pytest.approx(2 - 0.03 * 2.5**4 + 0.005 * 2.5**6)
    assert minimum_gap(lens, 4)["mm"] == 19
    env = axial_envelope(lens)
    low = 0.03 * 3.3**4 - 0.005 * 3.3**6
    assert env["front"] == pytest.approx({"height_mm": 3.3, "surface": 1, "z_mm": low})
    assert env["back"]["z_mm"] == 5 and env["mm"] == pytest.approx(5 - low)
    limits = assembly_limits(
        lens,
        [Blank(surface=1, diameter_mm=8)],
        [Bore(start_mm=1, end_mm=2, inner_diameter_mm=6)],
    )
    assert assembly_check([0, 2, 3, 5], limits, 0)["violations"]
    # 筒段末端 Z=2，最靠前点相对前顶点的坐标为 low。
    exit_z = 2 - low
    assert limits[1][0][3] == pytest.approx(exit_z)
    assert assembly_check([exit_z - 1e-6], limits, 0)["violations"]
    assert not assembly_check([exit_z + 1e-6], limits, 0)["violations"]
    first, second = raw["surfaces"][:2]
    second["clear"] = 1.5
    reduced = Lens.model_validate(raw)
    assert minimum_thickness(reduced, 1)["mm"] == pytest.approx(1.84)
    assert minimum_gap(reduced, 1)["mm"] > 1.84
    second["clear"] = 3.3
    first["gap"] = 0.159999
    with pytest.raises(ValueError, match="相交"):
        Lens.model_validate(raw)


def test_spacer_aspheric_contact_and_unequal_apertures():
    data = pair().model_dump()
    data["surfaces"][0].update(gap=5)
    data["surfaces"][1].update(radius=None, conic=0, a4=0.03, a6=-0.005)
    data["surfaces"][2].update(clear=1.5)
    lens = Lens.model_validate(data)
    (row,) = execute(
        "optimization_targets", {"spacers": [spacer(inner_radius_mm=1.6)]}, lens
    )["dimensions"]
    assert row["uses_land"] and row["overlaps_clear"]
    assert row["value"] == pytest.approx(1 + 1.5**2 / 20 - 0.16, abs=1e-9)
    assert row["front"]["height_mm"] == pytest.approx(2)
    assert min(p[3] for p in row["section_mm"]) == pytest.approx(row["margin_mm"] / 2)
    assert min(p[4] for p in row["section_mm"]) == pytest.approx(row["margin_mm"] / 2)


@pytest.mark.parametrize(
    "change",
    [
        {"inner_radius_mm": 3},
        {"inner_radius_mm": 0},
        {"outer_radius_mm": 0.2},
        {"surface": 1},
        {"surface": 3},
        {"surface": 4},
        {"surface": 5},
    ],
)
def test_invalid_spacer(change):
    with pytest.raises(ValueError):
        execute("optimization_targets", {"spacers": [spacer(**change)]}, pair())


def test_glued_faces_and_independent_stop_are_not_spacer_seats():
    root = Path(__file__).parents[1]
    doublet = Lens.model_validate_json(
        (root / "examples/achromatic_doublet.json").read_bytes()
    )
    rows = execute("optimization_targets", {"min_thickness_mm": 0.1}, doublet)[
        "dimensions"
    ]
    assert len(rows) == 2
    gauss = Lens.model_validate_json(
        (root / "opticcopilot/double_gauss.json").read_bytes()
    )
    for lens, surface in [(doublet, 2), (gauss, 5), (gauss, 6)]:
        with pytest.raises(ValueError, match="直接相邻"):
            execute(
                "optimization_targets", {"spacers": [spacer(surface=surface)]}, lens
            )
    with pytest.raises(ValueError, match="外半径"):
        Operand(metric="MINEDGE", surface=1, target=1, outer_radius_mm=1)


def test_preview_matches_merit_solve_and_tolerance():
    lens = pair()
    raw = lens.model_dump()
    options = {
        "spacers": [spacer()],
        "min_thickness_mm": 0.5,
        "min_rim_mm": 0.4,
        "max_axial_span_mm": 7,
        "plan": {
            "seed": 31,
            "starts": 2,
            "variables": [
                {"surface": 2, "parameter": "gap", "lower": 0.8, "upper": 1.5}
            ],
            "limits": {
                "configurations": [
                    {
                        "name": "远位",
                        "offsets": [{"surface": 2, "parameter": "gap", "delta": 0.2}],
                    }
                ]
            },
        },
    }
    before = deepcopy(options)
    with TestClient(app) as client:
        result = client.post(
            "/api/tool/optimization_targets", json={"args": options, "lens": raw}
        )
        assert result.status_code == 200, result.text
        data = result.json()
        saved = client.post(
            "/api/project",
            json={
                "format": "opticcopilot.project/1",
                "lens": raw,
                "candidate": None,
                "history": [],
                "optimize": data["plan"],
                "tolerance": None,
                "analysis": {},
            },
        )
        assert saved.status_code == 200, saved.text
        plan = saved.json()["optimize"]
    assert options == before
    evaluation = execute("merit", plan["limits"], lens)
    assert len(data["dimensions"]) == 12
    for state in evaluation["configurations"]:
        preview = [p for p in data["dimensions"] if p["configuration"] == state["name"]]
        for a, b in zip(preview, state["operands"][1:], strict=True):
            assert all(a[k] == v for k, v in b.items())
        assert preview[-1]["violated"] == (state["name"] == "基准")
    solved = execute("optimize", plan, lens)
    assert solved["improved"] and solved["feasible"]
    assert solved["candidate"]["surfaces"][1]["gap"] >= 1.1
    assert lens.model_dump() == raw
    limits = plan["limits"]
    tol = {
        "deviations": [{"surface": 2, "parameter": "gap", "sigma": 0.03}],
        "limits": limits,
        "trials": 2,
        "seed": 31,
        "keep_samples": True,
    }
    stats = execute("tolerance", tol, lens)
    replay = execute("tolerance_replay", {"plan": tol, "sample": 1}, lens)
    assert replay["errors"] == stats["samples"][0]["errors"]
    for state, expected in zip(
        replay["report"]["configurations"], [0.6, 0.8], strict=True
    ):
        assert state["operands"][-1]["value"] == pytest.approx(
            expected + replay["errors"][0]
        )
    options["spacers"] = [spacer(thickness_mm=2)]
    impossible = execute("optimization_targets", options, lens)
    failed = execute("optimize", impossible["plan"], lens)
    assert not failed["feasible"] and not failed["improved"]


def test_requirement_units_reuse_and_nested_ring_conflicts():
    lens = pair()
    low = {
        "name": "隔圈",
        "metric": "spacer_capacity",
        "surface": 2,
        "inner_radius_mm": 1,
        "outer_radius_mm": 3,
        "relation": ">=",
        "value": 700,
        "unit": "um",
        "priority": "hard",
        "source": "隔圈",
    }
    high = {
        **low,
        "inner_radius_mm": 1.5,
        "outer_radius_mm": 2.5,
        "relation": "<=",
        "value": 600,
    }
    record = {
        "source_text": "隔圈",
        "confirmed": True,
        "draft": {"requirements": [low, high]},
    }
    result = execute("merit_wizard", {"record": record, "evaluate": True}, lens)
    assert result["conflicts"] and not result["unresolved"]
    assert result["evaluation"]["configurations"][0]["operands"][0][
        "target"
    ] == pytest.approx(0.7)
    high.update(outer_radius_mm=3.5)
    reviewed = execute("merit_wizard", {"record": record}, lens)
    assert not reviewed["conflicts"]
    repeated = execute(
        "merit_wizard", {"record": record, "plan": reviewed["proposal"]}, lens
    )
    assert repeated["proposal"] == reviewed["proposal"]
    high.pop("outer_radius_mm")
    assert execute("merit_wizard", {"record": record}, lens)["unresolved"] == 1


def test_agent_spacer_preview_uses_real_geometry_without_adoption():
    def respond(request):
        last = json.loads(request.content)["messages"][-1]
        if last["role"] == "tool":
            data = json.loads(last["content"])
            (row,) = data["dimensions"]
            assert row["violated"] and row["margin_mm"] == pytest.approx(-0.1)
            assert "section_mm" not in row
            msg = {"role": "assistant", "content": "已核对轴向空间"}
        else:
            msg = {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "a",
                        "type": "function",
                        "function": {
                            "name": "optimization_targets",
                            "arguments": json.dumps({"spacers": [spacer()]}),
                        },
                    }
                ],
            }
        return httpx.Response(200, json={"choices": [{"message": msg}]})

    result = run_agent(
        pair(),
        "检查隔圈",
        settings=AssistantSettings(
            endpoint="http://test/v1", model="protocol-test", mode="plan", progressive_tools=False
        ),
        transport=httpx.MockTransport(respond),
    )
    assert result["candidate"] is None
    assert result["actions"][0]["result"]["dimensions"][0]["section_mm"]


def test_inspect_saved_hard_dimensions_preserves_number_and_configuration():
    lens = pair()
    conditions = {
        "metric": "SPACER",
        "surface": 2,
        "inner_radius_mm": 1,
        "outer_radius_mm": 3,
        "target": 0.7,
        "relation": ">=",
    }
    plan = {
        "limits": {
            "configurations": [
                {
                    "name": "远位",
                    "offsets": [{"surface": 2, "parameter": "gap", "delta": 0.2}],
                }
            ],
            "operands": [
                {"metric": "RMS", "target": 0, "weight": 0},
                {**conditions, "configuration": "远位", "hard": True},
                {"metric": "AXSPAN", "target": 5.1, "relation": "<=", "hard": True},
                conditions,
            ],
        }
    }
    args = {"plan": plan, "objective": "inspect"}
    original = deepcopy(args)
    result = execute("optimization_targets", args, lens)
    assert result["added_count"] == 0 and args == original
    assert [(r["configuration"], r["number"]) for r in result["dimensions"]] == [
        ("基准", 3),
        ("远位", 2),
        ("远位", 3),
    ]
    assert [r["margin_mm"] for r in result["dimensions"]] == pytest.approx(
        [0.1, 0.1, -0.1]
    )
    assert result["dimensions"][1]["section_mm"]
    with pytest.raises(ValueError, match="同时指定"):
        execute("optimization_targets", {**args, "spacers": [spacer()]}, lens)
