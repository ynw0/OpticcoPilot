"""Evidence, permissions and isolation of durable assistant notes."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from opticcopilot.agent import AssistantSettings, Exchange, collect_memories, run_agent
from opticcopilot.agent_memory import memory_proposal
from opticcopilot.api import app

TASK = "本项目固定入瞳直径为 10 mm，其他部分再讨论。"
EDIT = {
    "action": "add",
    "target": "project",
    "scope": "整机",
    "text": "固定入瞳直径为 10 mm",
    "category": "constraint",
    "quote": "固定入瞳直径为 10 mm",
}


def settings(**updates):
    return AssistantSettings(
        model="local",
        endpoint="https://model.invalid",
        memory_scopes={"project", "global"},
        auto_memory={"project", "global"},
        **updates,
    )


def tool_call(edit, name="memory"):
    return {
        "id": "x",
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(edit)},
    }


def response(calls):
    return httpx.Response(
        200,
        json={
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "tool_calls": calls,
                        "content": "已核对",
                    }
                }
            ]
        },
    )


def test_automatic_note_requires_source_and_full_turn_number():
    def respond(req):
        payload = json.loads(req.content)
        assert "主动判断" in payload["messages"][0]["content"]
        if payload["messages"][-1]["role"] == "user":
            return response([tool_call(EDIT)])
        return response([])

    history = [Exchange(task="第一轮", answer="A"), Exchange(task="第二轮", answer="B")]
    r = run_agent(
        None,
        TASK,
        settings=settings(history_turns=1),
        history=history,
        transport=httpx.MockTransport(respond),
    )
    note = r["actions"][0]["result"]
    assert note["auto"] is True
    assert note["source"] == {
        "turn": 3,
        "category": "constraint",
        "quote": EDIT["quote"],
    }
    assert r["candidate"] is None


def test_memory_permissions_and_evidence():
    turns = [(1, [TASK])]
    assert not memory_proposal(EDIT, settings(), [(1, ["无关内容"])])["auto"]
    assert not memory_proposal({**EDIT, "target": "global"}, settings(), turns)["auto"]
    preference = "所有工程均优先用中文回答"
    global_note = {
        "target": "global",
        "action": "add",
        "category": "preference",
        "text": preference,
        "quote": preference,
    }
    manual = AssistantSettings(memory_scopes={"global"})
    assert not memory_proposal(global_note, manual, [(1, [preference])])["auto"]
    assert memory_proposal(global_note, settings(), [(1, [preference])])["auto"]
    assert not memory_proposal(
        {**EDIT, "action": "delete", "entry": 1}, settings(project_notes=["旧"]), turns
    )["auto"]
    assert memory_proposal(
        {**EDIT, "action": "update", "entry": 1}, settings(project_notes=["旧"]), turns
    )["auto"]
    with pytest.raises(ValueError, match="凭据"):
        memory_proposal({**EDIT, "text": "api_key=test"}, settings(), turns)
    with pytest.raises(ValueError, match="未启用"):
        memory_proposal(EDIT, AssistantSettings(), turns)
    with pytest.raises(ValueError, match="编号"):
        memory_proposal({**EDIT, "action": "update", "entry": 1}, settings(), turns)


def test_weak_evidence_and_user_opt_out_block_auto_save():
    for task in [TASK + "不要记住", TASK + "。", TASK + " don't remember this"]:
        edit = {**EDIT, "quote": "本" if task.endswith("。") else EDIT["quote"]}
        assert not memory_proposal(edit, settings(), [(1, [task])])["auto"]


def test_history_is_a_single_read_only_request_and_cannot_dispatch_tools():
    seen = []

    def respond(req):
        payload = json.loads(req.content)
        seen.append(payload)
        assert [t["function"]["name"] for t in payload["tools"]] == ["memory"]
        assert "sensitive" not in req.content.decode()
        assert "无需记住" not in req.content.decode()
        return response(
            [
                tool_call({}, "terminal"),
                tool_call({**EDIT, "action": "update", "entry": 1}),
                tool_call(EDIT),
                tool_call({**EDIT, "action": "delete", "entry": 1}),
            ]
        )

    options = settings(project_notes=["旧"])
    result = collect_memories(
        [["password=sensitive"], [TASK], ["无需记住", "sensitive"]],
        options,
        transport=httpx.MockTransport(respond),
    )
    assert len(seen) == 1
    assert [r["auto"] for r in result["items"]] == [False, True]
    assert result["items"][0]["source"]["turn"] == 2
    for opts in [settings(mode="plan"), settings(disabled_tools=["memory"])]:
        with pytest.raises(ValueError, match="记忆工具"):
            collect_memories([[TASK]], opts, transport=httpx.MockTransport(respond))
    assert len(seen) == 1


def test_source_survives_project_roundtrip():
    client = TestClient(app)
    project = {
        "format": "opticcopilot.project/1",
        "lens": client.get("/api/start").json()["lens"],
        "candidate": None,
        "history": [],
        "analysis": {},
        "optimize": None,
        "tolerance": None,
        "project_memory": {
            "auto": True,
            "enabled": True,
            "entries": [
                {
                    "scope": "整机",
                    "text": EDIT["text"],
                    "source": {
                        "category": "constraint",
                        "turn": 1,
                        "quote": EDIT["quote"],
                    },
                }
            ],
        },
    }
    result = client.post("/api/project", json=project)
    assert result.status_code == 200, result.text
    memory = result.json()["project_memory"]
    assert memory["auto"] and memory["entries"][0]["source"]["quote"] == EDIT["quote"]
    project["project_memory"] = {"enabled": False, "entries": []}
    legacy = client.post("/api/project", json=project).json()["project_memory"]
    assert not legacy["enabled"] and not legacy["auto"]
