"""Large numerical results remain meaningful to the model; locks apply to reports."""

import json
from pathlib import Path

import httpx

from opticcopilot.agent import AssistantSettings, _brief, run_agent
from opticcopilot.design import Optimization
from opticcopilot.model import Lens
from opticcopilot.tools import execute


def example():
    return Lens.model_validate_json(
        (Path(__file__).resolve().parents[1] / "examples/singlet.json").read_text()
    )


def test_new_analysis_briefs_include_actual_results():
    lens = example()
    wave = execute(
        "engineering", {"kind": "wave_rms_map", "rings": 4, "map_size": 5}, lens
    )
    brief = _brief(wave)
    assert brief["point_count"] == len(wave["points"])
    assert brief["worst_rms"]["rms_waves"] == max(
        p["rms_waves"] for p in wave["points"] if p["rms_waves"] is not None
    )
    mtf = execute(
        "engineering",
        {
            "kind": "mtf3d",
            "rings": 4,
            "grid": 64,
            "frequency": 30,
            "frequency_samples": 7,
        },
        lens,
    )
    mtf_brief = _brief(mtf)
    assert mtf_brief["center_s"][3] == mtf["mtf2d"][3][3]
    report = execute(
        "professional_report", {"rings": 4, "grid": 64, "frequency_lp_mm": 30}, lens
    )
    report_brief = _brief(report)
    assert report_brief["lens_sha256"] == report["lens_sha256"]
    assert report_brief["worst"] == report["worst"]
    assert report_brief["states"][0]["configuration"] == "基准"


def test_locked_agent_reports_use_locked_optical_constraints():
    lens = example()
    plan = Optimization.model_validate(
        {
            "variables": [{"surface": 2, "parameter": "gap", "lower": 47, "upper": 51}],
            "limits": {"max_rms_um": 0.01},
        }
    )
    seen = []

    def respond(request):
        body = json.loads(request.content)
        seen.append(body)
        if len(seen) == 1:
            other = lens.model_dump()
            other["surfaces"][-1]["gap"] += 0.1
            calls = [
                (
                    "professional_report",
                    {"rings": 4, "grid": 64, "frequency_lp_mm": 30, "limits": {}},
                ),
                (
                    "version_compare",
                    {
                        "other": other,
                        "report": {
                            "rings": 4,
                            "grid": 64,
                            "frequency_lp_mm": 30,
                            "limits": {},
                        },
                    },
                ),
            ]
            msg = {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": str(i),
                        "type": "function",
                        "function": {"name": name, "arguments": json.dumps(args)},
                    }
                    for i, (name, args) in enumerate(calls)
                ],
            }
        else:
            msg = {"role": "assistant", "content": "已复核。"}
        return httpx.Response(200, json={"choices": [{"message": msg}]})

    result = run_agent(
        lens,
        "核对锁定要求",
        plan=plan,
        settings=AssistantSettings(endpoint="http://test/v1", model="protocol-test", progressive_tools=False),
        transport=httpx.MockTransport(respond),
    )
    report, compared = [a["result"] for a in result["actions"]]
    assert report["constraints_status"] == "violated"
    assert compared["before"]["constraints_status"] == "violated"
    assert compared["after"]["constraints_status"] == "violated"
    assert result["candidate"] is None


def test_plan_filters_tools_and_refuses_unadvertised_call():
    def respond(request):
        body = json.loads(request.content)
        names = {entry["function"]["name"] for entry in body["tools"]}
        assert "engineering" in names
        assert not names.intersection({"optimize", "propose", "zmx_export", "analyze"})
        if body["messages"][-1]["role"] == "tool":
            msg = {"role": "assistant", "content": "仅规划。"}
        else:
            msg = {"role": "assistant", "tool_calls": [
                {"id": "one", "type": "function", "function": {"name": "optimize", "arguments": "{}"}}
            ]}
        return httpx.Response(200, json={"choices": [{"message": msg}]})

    result = run_agent(example(), "规划", transport=httpx.MockTransport(respond),
                       settings=AssistantSettings(endpoint="http://test/v1", model="plan",
                                                  mode="plan", disabled_tools={"analyze"},
                                                  progressive_tools=False))
    assert result["candidate"] is None
    assert "本轮无法使用工具" in result["actions"][0]["result"]["error"]


def test_follow_up_before_dispatch_invalidates_stale_action(monkeypatch):
    from opticcopilot import jobs

    job = {"state": "running", "accepting": True, "pending": [], "stop": jobs.Event()}
    monkeypatch.setitem(jobs._jobs, "guide-case", job)
    token = jobs._current.set(job)

    def respond(request):
        body = json.loads(request.content)
        if body["messages"][-1]["content"].endswith("固定 S1"):
            msg = {"role": "assistant", "content": "已记录新限制。"}
        else:
            jobs.guide("guide-case", "固定 S1")
            msg = {"role": "assistant", "tool_calls": [
                {"id": "old", "type": "function", "function": {"name": "optimize", "arguments": "{}"}}
            ]}
        return httpx.Response(200, json={"choices": [{"message": msg}]})

    try:
        result = run_agent(example(), "分析", transport=httpx.MockTransport(respond),
                           settings=AssistantSettings(endpoint="http://test/v1", model="design"))
        assert result["guidance"] == ["固定 S1"]
        assert not result["actions"] and not job["accepting"]
    finally:
        jobs._current.reset(token)
