"""A real optical solve with a local, deterministic model transport."""

import json
from pathlib import Path
from threading import Event
from time import monotonic, sleep

import httpx
import pytest

from opticcopilot import design, jobs
from opticcopilot.agent import AssistantSettings, run_agent
from opticcopilot.agent_stream import completion
from opticcopilot.model import Lens


def wait_for_job(key):
    end = monotonic() + 15
    while monotonic() < end:
        result = jobs.inspect(key)
        if result["state"] in {"done", "failed", "cancelled"}:
            return result
        sleep(0.01)
    pytest.fail("Job did not finish")


@pytest.mark.parametrize("cancel", [False, True])
def test_live_dls_editor_snapshot_and_final_state(monkeypatch, cancel):
    lens = Lens.model_validate_json(
        (Path(__file__).parents[1] / "examples/retrofocus.json").read_text()
    )
    initial = lens.model_dump()
    plan = design.Optimization(
        method="dls",
        max_evaluations=8,
        variables=[{"surface": 4, "parameter": "gap", "lower": 29, "upper": 32}],
        limits={"operands": [{"metric": "GAP", "surface": 4, "target": 30.5}]},
    )
    options = AssistantSettings(
        model="test", endpoint="https://model.invalid", reasoning_effort="high"
    )
    pause, resume = Event(), Event()
    raw_preview = jobs.publish_raw_preview

    def observe(frame, *, job=None):
        raw_preview(frame, job=job)
        if frame.get("stage") == "搜索试算" and frame.get("evaluation") == 3:
            pause.set()
            assert resume.wait(15)

    monkeypatch.setattr(jobs, "publish_raw_preview", observe)
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        message = {"role": "assistant", "content": "<think>private</think>**已复核**"}
        if len(requests) == 1:
            message.update(
                content="检查第四面间隔。",
                reasoning_content="private",
                tool_calls=[
                    {
                        "id": "t",
                        "type": "function",
                        "function": {"name": "optimize", "arguments": "{}"},
                    }
                ],
            )
        return httpx.Response(200, json={"choices": [{"message": message}]})

    key = jobs.submit(
        lambda: run_agent(
            lens,
            "优化第四面间隔",
            working_plan=plan,
            settings=options,
            transport=httpx.MockTransport(respond),
            interactive=True,
        ),
        steerable=True,
    )["id"]
    try:
        assert pause.wait(20), jobs.inspect(key)
        state = jobs.inspect(key)
        frame = state["lens_preview"]
        assert frame["stage"] == "搜索试算" and frame["evaluation"] == 3
        assert frame["lens"]["surfaces"][-1]["gap"] != lens.surfaces[-1].gap
        assert frame["merit"] < state["trials"][0]["merit"]
        assert "private" not in json.dumps(state)
        if cancel:
            jobs.inspect(key, cancel=True)
    finally:
        resume.set()
    final = wait_for_job(key)
    assert "lens_preview" not in final
    assert all(request["reasoning_effort"] == "high" for request in requests)
    assert lens.model_dump() == initial
    assert "private" not in json.dumps(final)
    if cancel:
        assert final["state"] == "cancelled" and "result" not in final
        return
    assert final["state"] == "done", final.get("error")
    result = final["result"]
    assert result["answer"] == "**已复核**"
    assert result["candidate"]["surfaces"][-1]["gap"] == pytest.approx(30.5)
    assert result["timeline"][0]["text"] == "检查第四面间隔。"
    trials = result["timeline"][-1]["trials"]
    assert trials[0]["stage"] == "优化基准"
    assert trials[-1]["stage"] == "加密复核"
    assert frame["seq"] == 4
    assert len(state["trials"]) == 4  # the earlier poll is an immutable snapshot


def test_stream_no_hidden_tokens_in_published_reply(monkeypatch):
    updates = []
    monkeypatch.setattr(
        "opticcopilot.agent_stream.publish", lambda reply: updates.append(reply)
    )
    chunks = [
        {"content": "<th"},
        {"content": "ink>private", "reasoning_content": "private"},
        {"content": "</thi"},
        {"content": "nk>## 结论"},
        {"content": "\n\n**有效**"},
    ]

    def stream(request):
        lines = [
            "data: " + json.dumps({"choices": [{"delta": part}]}) for part in chunks
        ]
        lines.append('data: {"choices":[{"finish_reason":"stop"}]}')
        return httpx.Response(200, text="\n\n".join(lines))

    with httpx.Client(transport=httpx.MockTransport(stream)) as client:
        message = completion(client, "https://model.invalid", {}, True)
    assert updates[-1] == message["content"] == "## 结论\n\n**有效**"
    assert not any("private" in text for text in updates)


def test_default_omits_unsupported_effort():
    def answer(request):
        assert "reasoning_effort" not in json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

    result = run_agent(
        None,
        "hello",
        settings=AssistantSettings(model="test", endpoint="https://model.invalid"),
        transport=httpx.MockTransport(answer),
    )
    assert result["answer"] == "OK"
