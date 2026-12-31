"""Separate mechanical clearance, paraxial focus and actual image quality."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from opticcopilot.agent import _brief, tool_content
from opticcopilot.api import app
from opticcopilot.design import Operand
from opticcopilot.model import Lens
from opticcopilot.tools import execute


def window_lens(distance=None):
    data = json.loads((Path(__file__).parents[1] / "examples/singlet.json").read_text())
    data["object_distance_mm"] = distance
    data["wavelengths"] = [486, 656]
    data["surfaces"][1]["gap"] = 45
    data["surfaces"].extend(
        [
            {"radius": None, "gap": 0.6, "n": [1.5, 1.6], "clear": 14},
            {"radius": None, "gap": 4, "n": 1, "clear": 14},
        ]
    )
    return Lens.model_validate(data)


@pytest.mark.parametrize("distance", [None, 500])
def test_focus_and_vertex_reference_independent(distance):
    lens = window_lens(distance)
    ops = [
        {
            "metric": "IMGDIST",
            "surface": 2,
            "relation": ">=",
            "target": 49.6,
            "hard": True,
        },
        {"metric": "TTL", "relation": "<=", "target": 54.6, "hard": True},
        {"metric": "BFL", "target": 0, "weight": 0},
        {"metric": "FOCUS_OFFSET", "target": 0},
    ]
    before = lens.model_dump()
    response = TestClient(app).post(
        "/api/tool/merit", json={"lens": before, "args": {"operands": ops}}
    )
    assert response.status_code == 200, response.text
    out = response.json()
    assert not out["violations"] and out["soft_residual_count"] == 2
    assert _brief(out)["result"]["soft_residual_count"] == 2
    values = [r["value"] for r in out["operands"]]
    # Two n=1.5 spherical surfaces with powers +0.01 separated by 5/1.5.
    h, u = 1, 1 / distance if distance else 0
    u -= 0.01 * h
    h += 5 * u / 1.5
    u -= 0.01 * h
    # A plane plate advances the reduced ray by d/n. BFL uses a collimated input.
    bfl = [
        (1 - 5 * 0.01 / 1.5) / (0.02 - 5 * 0.01**2 / 1.5) - 45 - 0.6 / n
        for n in (1.5, 1.6)
    ]
    offsets = [-h / u - 45 - 0.6 / n - 4 for n in (1.5, 1.6)]
    assert values == pytest.approx([49.6, 54.6, *bfl, *offsets], abs=1e-10)
    assert lens.model_dump() == before
    scan = execute(
        "through_focus", {"half_span_mm": 0.1, "steps": 1, "rings": 3, "grid": 64}, lens
    )
    assert [s["ttl_mm"] for s in scan["samples"]] == pytest.approx([54.5, 54.6, 54.7])
    assert lens.model_dump() == before


def test_focus_samples_retain_selected_field_spectrum_and_paired_mtf():
    lens = window_lens()
    args = dict(line=1, field_number=2, steps=1, half_span_mm=0.05, rings=3, grid=128, frequency=30)
    scan = execute("through_focus", args, lens)
    full = execute("analyze", dict(rings=3, grid=128, frequency=30), lens)
    field = full["lines"][1]["fields"][1]
    assert scan["field_number"] == 2 and scan["wavelength_nm"] == lens.wavelengths[1]
    zero = scan["samples"][1]
    assert zero["rms_um"] == pytest.approx(field["rms_um"])
    for axis in ("T", "S"):
        assert zero[axis] == pytest.approx(field["mtf"][axis]["value"])
        assert scan["sampled_optima"][axis] == max(scan["samples"], key=lambda row: row[axis])
    assert scan["sampled_optima"]["rms_um"] == min(scan["samples"], key=lambda row: row["rms_um"])


def test_mechanical_requirement_needs_an_explicit_reference():
    lens = window_lens()
    for op in [
        {"metric": "IMGDIST"},
        {"metric": "IMGDIST", "surface": 2, "wavelength_nm": 486},
        {"metric": "FOCUS_OFFSET", "surface": 2},
        {"metric": "FOCUS_OFFSET", "field_deg": 0},
    ]:
        with pytest.raises(ValueError):
            Operand(target=0, **op)
    item = {
        "metric": "IMGDIST",
        "name": "机械距离",
        "unit": "mm",
        "relation": ">=",
        "value": 49,
        "priority": "hard",
        "source": "从第二面量至像面至少 49 mm",
    }
    record = {
        "confirmed": True,
        "source_text": item["source"],
        "draft": {"purpose": "机械接口", "requirements": [item]},
    }
    result = execute("merit_wizard", {"record": record}, lens)
    assert result["unresolved"] == 1 and "面顶点" in result["links"][0]["reason"]
    item["surface"] = 2
    result = execute("merit_wizard", {"record": record}, lens)
    row = result["proposal"]["limits"]["operands"][0]
    assert row["metric"] == "IMGDIST" and row["surface"] == 2 and row["hard"]


def test_long_aberration_message_retains_signed_peaks_and_missing():
    data = execute("aberrations", {"points": 129}, window_lens())
    assert len(json.dumps(data)) > 25000
    data["fans"][0]["tangential_um"] = [None] * len(data["pupil"])
    brief = json.loads(tool_content("aberrations", data))
    assert brief["fans"][0]["tangential_um"]["missing"] == 129
    assert brief["fans"][0]["tangential_um"]["value"] is None
    assert brief["curvature"]["tangential_mm"]["value"] == max(
        [x for x in data["curvature"]["tangential_mm"] if x is not None], key=abs
    )
    worst = max(data["distortion"], key=lambda d: abs(d["percent"]))
    assert brief["distortion_pct"]["field_deg"] == worst["field_deg"]
    assert brief["distortion_pct"]["value"] == worst["percent"]
    assert len(data["longitudinal_mm"]) == brief["longitudinal_mm"]["count"]


def test_trace_curve_is_in_the_action_not_the_model_context():
    import httpx

    from opticcopilot.agent import AssistantSettings, run_agent

    def respond(request):
        message = json.loads(request.content)["messages"][-1]
        result = {"role": "assistant", "content": "读取已完成"}
        if message["role"] == "user":
            result["tool_calls"] = [
                {
                    "type": "function",
                    "id": "test",
                    "function": {
                        "name": "analyze",
                        "arguments": '{"frequency":50,"grid":64}',
                    },
                }
            ]
        else:
            report = json.loads(message["content"])
            assert report["record_number"] == 1
            field = report["lines"][0]["fields"][0]
            assert "modulation" not in field["mtf"]["T"]
            assert field["mtf"]["T"]["at_lp_mm"] == 50
        return httpx.Response(200, json={"choices": [{"message": result}]})

    result = run_agent(
        window_lens(),
        "计算并记录 MTF",
        settings=AssistantSettings(model="local", endpoint="https://model.invalid"),
        transport=httpx.MockTransport(respond),
    )
    action = result["actions"][0]
    assert result["model_requests"] == 2
    assert json.loads(action["arguments"])["include_mtf_curves"]
    for curve in action["result"]["lines"][0]["fields"][0]["mtf"].values():
        assert len(curve["frequency"]) == len(curve["modulation"]) > 1
    # A long field sweep must keep the global worst case under each line.
    line = action["result"]["lines"][0]
    expanded = {**line, "fields": line["fields"] * 60}
    brief = json.loads(tool_content("analyze", {"lines": [expanded]}))["lines"][0]
    assert brief["max_rms"]["rms_um"] == max(f["rms_um"] for f in line["fields"])


def test_model_timeout_keeps_completed_actions_and_excludes_address():
    import httpx

    from opticcopilot.agent import AssistantSettings, run_agent

    def respond(request):
        if json.loads(request.content)["messages"][-1]["role"] == "tool":
            raise httpx.ReadTimeout("no response from private-host", request=request)
        call = {
            "type": "function",
            "id": "a",
            "function": {"name": "analyze", "arguments": "{}"},
        }
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"role": "assistant", "tool_calls": [call]}}]
            },
        )

    result = run_agent(
        window_lens(),
        "追迹",
        settings=AssistantSettings(
            model="local", endpoint="https://private-host.invalid"
        ),
        transport=httpx.MockTransport(respond),
    )
    assert result["incomplete"]
    assert "超时" in result["answer"] and "private-host" not in result["answer"]
    assert result["actions"][0]["result"]["lines"][0]["fields"]


def test_unanswered_question_logged_before_timeout(monkeypatch):
    import httpx

    from opticcopilot.agent import AssistantSettings, run_agent

    monkeypatch.setattr("opticcopilot.agent.jobs.ask_user", lambda _: None)
    question = "90% 对应哪项要求？"
    call = {
        "type": "function",
        "id": "ask",
        "function": {
            "name": "ask_user",
            "arguments": json.dumps({"question": question}),
        },
    }
    msg = {"role": "assistant", "tool_calls": [call]}
    result = run_agent(
        window_lens(),
        "核对规格",
        interactive=True,
        settings=AssistantSettings(model="local", endpoint="https://model.invalid"),
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"choices": [{"message": msg}]})
        ),
    )
    assert result["incomplete"] and result["model_requests"] == 1
    assert result["timeline"][0]["timed_out"] and not result["clarifications"]
    assert result["actions"][0]["result"]["question"] == question
    assert question in result["answer"] and "超时" in result["answer"]
