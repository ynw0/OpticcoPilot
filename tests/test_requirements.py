import json

import httpx
import pytest
from fastapi.testclient import TestClient

from opticcopilot.agent import (
    AssistantSettings,
    Exchange,
    extract_requirements,
    run_agent,
)
from opticcopilot.api import app
from opticcopilot.requirements import (
    RequirementsDraft,
    RequirementsRecord,
    validate_requirements,
)
from opticcopilot.tools import INDEPENDENT_TOOLS, execute


def criterion(metric, name, relation, value, unit, source, **kwargs):
    return {
        "metric": metric,
        "name": name,
        "relation": relation,
        "value": value,
        "unit": unit,
        "source": source,
        "priority": "hard",
        **kwargs,
    }


def sample_record():
    return RequirementsRecord(
        source_text="成像系统，焦距至少30 mm且最多2.5 cm；波长486.1、656.3 nm；曲率半径可调整。",
        draft={
            "purpose": "成像系统",
            "requirements": [
                criterion("EFL", "焦距", ">=", 30, "mm", "焦距至少30 mm"),
                criterion("EFL", "焦距", "<=", 2.5, "cm", "最多2.5 cm"),
                criterion(
                    "wavelength",
                    "谱线",
                    "include",
                    [486.1, 656.3],
                    "nm",
                    "波长486.1、656.3 nm",
                ),
            ],
            "variables": [
                {"parameter": "radius", "source": "曲率半径可调整", "unit": "mm"}
            ],
        },
    )


def test_unit_conversion_and_conflict_with_missing_boundary():
    request = sample_record()
    report = validate_requirements(request)
    assert report["normalized_requirements"][1]["value"] == 25
    assert report["normalized_requirements"][1]["unit"] == "mm"
    assert report["normalized_requirements"][2]["value"] == [486.1, 656.3]
    assert "无交集" in report["conflicts"][0]
    assert "上下界" in report["missing"][0]
    assert not report["ready"]
    assert request.draft.requirements[1].value == 2.5
    assert "requirements_validate" in INDEPENDENT_TOOLS
    assert execute("requirements_validate", request.model_dump(), None) == report
    with TestClient(app) as client:
        response = client.post(
            "/api/tool/requirements_validate", json={"args": request.model_dump()}
        )
        assert response.status_code == 200
        assert response.json() == report


def test_verified_units_scope_and_provenance():
    draft = RequirementsDraft(
        purpose="有限共轭",
        requirements=[
            criterion("EFL", "EFL", "±", 80, "mm", "80 ± 0.5 mm", upper=0.5),
            criterion("EFL", "EFL", "<=", 8.02, "cm", "8.02 cm"),
            criterion("RMS", "RMS", "<=", 0.01, "mm", "0.01 mm", scope="轴上"),
            criterion("RMS", "RMS", ">=", 12, "μm", "12 μm", scope="边缘"),
            criterion("MTFT", "MTF", ">=", 40, "%", "40%"),
        ],
    )
    record = RequirementsRecord(
        source_text="80 ± 0.5 mm 8.02 cm 0.01 mm 12 μm 40%", draft=draft
    )
    report = validate_requirements(record)
    assert report["ready"] and not report["conflicts"] and not report["missing"]
    assert report["normalized_requirements"][0]["upper"] == 0.5
    assert report["normalized_requirements"][2]["value"] == 10
    assert report["normalized_requirements"][4]["value"] == pytest.approx(0.4)
    record.draft.requirements[1].unit = ""
    assert any(
        "单位" in problem for problem in validate_requirements(record)["missing"]
    )
    record.draft.requirements[1].unit = "cm"
    record.draft.requirements[1].source = "未出现的原句"
    assert not validate_requirements(record)["ready"]
    record.confirmed = True
    assert validate_requirements(record)["ready"]


def model_response(name, args):
    return {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "id": "req1",
                            "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)},
                        }
                    ],
                }
            }
        ]
    }


def test_extraction_calls_configured_model_not_default_values():
    draft = sample_record().draft.model_dump()
    opts = AssistantSettings(endpoint="http://model/v1", model="local")

    def handler(request):
        assert request.url.path == "/v1/chat/completions"
        assert request.headers.get("Authorization") == "Bearer local-key"
        body = json.loads(request.content)
        assert body["model"] == "local"
        assert body["tool_choice"]["function"]["name"] == "review_requirements"
        text = body["messages"][-1]["content"]
        assert "焦距至少30 mm" in text and "助手猜测90mm" not in text
        assert "波长486.1、656.3 nm" in text
        return httpx.Response(200, json=model_response("review_requirements", draft))

    report = extract_requirements(
        "波长486.1、656.3 nm；曲率半径可调整。",
        history=[
            Exchange(
                task="成像系统，焦距至少30 mm且最多2.5 cm；", answer="助手猜测90mm"
            )
        ],
        settings=opts,
        api_key="local-key",
        transport=httpx.MockTransport(handler),
    )
    assert report["record"]["confirmed"] is False and not report["ready"]
    assert report["normalized_requirements"][0]["value"] == 30


def test_reviewed_requirements_in_actual_agent_context_and_project():
    rec = sample_record()
    rec.confirmed = True
    opts = AssistantSettings(endpoint="http://model/v1", model="local")
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(body["messages"][-1]["content"])
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "焦距要求有冲突，请澄清。",
                        }
                    }
                ]
            },
        )

    result = run_agent(
        None,
        "继续",
        settings=opts,
        requirements=rec,
        transport=httpx.MockTransport(handler),
    )
    assert "硬约束无交集" in seen[0] and "工程师已审阅" in seen[0]
    assert result["candidate"] is None
    rec.confirmed = False
    run_agent(
        None,
        "继续",
        settings=opts,
        requirements=rec,
        transport=httpx.MockTransport(handler),
    )
    assert "工程师已审阅" not in seen[1]

    with TestClient(app) as client:
        lens = client.get("/api/start").json()["lens"]
        project = {
            "format": "opticcopilot.project/1",
            "lens": lens,
            "candidate": None,
            "history": [],
            "optimize": None,
            "tolerance": None,
            "analysis": {},
            "requirements": rec.model_dump(),
        }
        response = client.post("/api/project", json=project)
        assert response.status_code == 200
        assert response.json()["requirements"] == rec.model_dump()
