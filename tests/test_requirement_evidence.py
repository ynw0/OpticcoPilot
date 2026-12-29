"""The editor, review, wizard and optimizer must agree on the user's measurement."""

import json

import httpx
import pytest

from opticcopilot.agent import (
    AssistantSettings,
    Exchange,
    extract_requirements,
    run_agent,
)
from opticcopilot.agent_files import Attachment
from opticcopilot.api import double_gauss
from opticcopilot.design import Optimization
from opticcopilot.merit_wizard import check_agent_plan
from opticcopilot.requirements import RequirementsRecord, validate_requirements
from opticcopilot.tools import execute

SETTINGS = AssistantSettings(endpoint="https://private.invalid/v1", model="local")
PHOTO = Attachment(
    name="原表.png", images=[{"label": "表格", "url": "data:image/png;base64,QQ=="}]
)


def criterion(metric, source, value, unit="mm", **options):
    return dict(
        metric=metric,
        name=metric,
        source=source,
        value=value,
        unit=unit,
        priority="hard",
        relation="<=",
        **options,
    )


def record(*rows):
    return RequirementsRecord(
        source_text="\n".join(row["source"] for row in rows),
        confirmed=True,
        draft={"purpose": "检查系统", "requirements": list(rows)},
    )


def response(tool=None, args=None):
    msg = {"role": "assistant", "content": "请核对原表。"}
    if tool:
        msg["tool_calls"] = [
            {
                "id": "review",
                "type": "function",
                "function": {"name": tool, "arguments": json.dumps(args)},
            }
        ]
    return httpx.Response(200, json={"choices": [{"message": msg}]})


def test_multimodal_review_keeps_order_and_does_not_store_image_bytes():
    old = Attachment(
        name="旧表.pdf",
        text="客户修订",
        images=[{"label": "第 2 页", "url": "data:image/jpeg;base64,Qg=="}],
    )
    history = [Exchange(task="第一版", answer="不能带入的助手推断", attachments=[old])]

    def model(request):
        content = json.loads(request.content)["messages"][-1]["content"]
        assert [p["image_url"]["url"] for p in content if p["type"] == "image_url"] == [
            old.images[0].url,
            PHOTO.images[0].url,
        ]
        text = " ".join(p.get("text", "") for p in content)
        assert "客户修订" in text and "图 2" in text and "助手推断" not in text
        return response(
            "review_requirements",
            {
                "purpose": "成像",
                "requirements": [
                    criterion(
                        "assembly_diameter", "口径 加结构 Φ11", 11, source_image=2
                    )
                ],
            },
        )

    report = extract_requirements(
        "以新图为准",
        history=history,
        attachments=[PHOTO],
        settings=SETTINGS,
        transport=httpx.MockTransport(model),
    )
    assert len(report["record"]["source_images"]) == 2
    assert "base64" not in json.dumps(report)
    assert "图 2" in report["notices"][0] and not report["ready"]
    assert not report["record"]["confirmed"]
    assert PHOTO.images[0].label == "表格"
    reviewed = RequirementsRecord.model_validate(report["record"])
    reviewed.confirmed = True
    assert validate_requirements(reviewed)["ready"]
    reviewed.draft.requirements[0].source_image = 3
    assert not validate_requirements(reviewed)["ready"]


@pytest.mark.parametrize("code,notice", [(401, "身份验证"), (400, "视觉输入")])
def test_image_only_failure_does_not_drop_input_or_leak_endpoint(code, notice):
    with pytest.raises(httpx.HTTPError, match=notice) as error:
        extract_requirements(
            "",
            attachments=[PHOTO],
            settings=SETTINGS,
            transport=httpx.MockTransport(lambda req: httpx.Response(code)),
        )
    assert "private.invalid" not in str(error.value)


def test_wrong_table_row_cannot_enter_wizard_even_if_confirmed():
    rows = [
        criterion("BFL", "口径 加结构 Φ11", 11),
        criterion("IMGDIST", "加结构 φ11", 11, surface=2),
        criterion("EPD", "镜筒外径 11", 11),
        criterion("BFL", "后焦 原结构 7.5 mm", 7.5),
        criterion("MTFT", "公差 85%>0.2", 0.2, "1", frequency_lp_mm=50),
        criterion("yield_rate", "公差 85%>0.2", 85, "%"),
        criterion("TTL", "镜头长度 ≤ 60 mm", 60),
    ]
    project = record(*rows)
    review = validate_requirements(project)
    assert not review["ready"]
    assert [r["normalized"] for r in review["normalized_requirements"]] == [
        False
    ] * 6 + [True]
    result = execute("merit_wizard", {"record": project.model_dump()}, double_gauss())
    assert result["unresolved"] == 6
    assert "assembly_diameter" in result["links"][0]["reason"]
    assert [r["metric"] for r in result["proposal"]["limits"]["operands"]] == ["TTL"]


def test_assembly_and_object_units_do_not_change_the_record():
    r = record(
        criterion("mass", "总重量≤0.02千克", 0.02, "千克"),
        criterion("yield_rate", "良率至少 85%", 85, "%"),
        criterion(
            "object_distance", "物距 20 米至 2 km", 20, "米", upper=2, upper_unit="km"
        ),
    )
    r.draft.requirements[1].relation = ">="
    r.draft.requirements[-1].relation = "range"
    review = validate_requirements(r)
    assert review["ready"]
    mass, yield_row, distance = review["normalized_requirements"]
    assert (mass["value"], mass["unit"]) == (20, "g")
    assert yield_row["value"] == 0.85
    assert (distance["value"], distance["upper"], distance["upper_unit"]) == (
        20000,
        2000000,
        "mm",
    )
    assert r.draft.requirements[-1].upper == 2


@pytest.mark.parametrize("tool", ["optimize", "candidate_study", "zos_optimize"])
def test_agent_preflight_checks_effective_plan_and_keeps_failure(monkeypatch, tool):
    review = record(criterion("BFL", "口径 加结构Φ1.1 cm", 1.1, "cm"))
    plan = Optimization(
        variables=[{"surface": 1, "parameter": "radius", "lower": 1, "upper": 300}],
        limits={"operands": [{"metric": "BFL", "relation": ">=", "target": 11}]},
    )

    def model(request):
        last = json.loads(request.content)["messages"][-1]
        if last["role"] == "tool":
            assert "带结构口径" in last["content"]
            return response()
        return response(tool, {})

    monkeypatch.setattr(
        "opticcopilot.compute_pool.run_tool", lambda *a, **k: pytest.fail("不应启动求解器")
    )
    monkeypatch.setattr(
        "opticcopilot.tools.execute", lambda *a, **k: pytest.fail("不应启动求解器")
    )
    out = run_agent(
        double_gauss(),
        "检查并优化",
        working_plan=plan,
        requirements=review,
        settings=SETTINGS.model_copy(update={"progressive_tools": False}),
        transport=httpx.MockTransport(model),
    )
    action = out["actions"][0]
    assert "带结构口径" in action["result"]["error"]
    assert "BFL" in action["arguments"]
    assert action["input_revision"] == action["output_revision"]
    event = next(row for row in out["timeline"] if row.get("name") == tool)
    assert event["error"] == action["result"]["error"]


def test_preflight_matches_hard_bounds_and_respects_separate_evidence():
    lens = double_gauss()
    housing = criterion("assembly_diameter", "装配外径 Φ11", 11)
    bfl = criterion("BFL", "独立近轴后焦 BFL ≤11 mm", 11)
    plan = Optimization(limits={"operands": [{"metric": "BFL", "target": 11}]})
    check_agent_plan(lens, plan, record(housing, bfl))
    check_agent_plan(lens, plan, record(housing))
    shifted = criterion("BFL", "口径 加结构 Φ12", 12)
    check_agent_plan(lens, plan, record(shifted))
    plan.limits.operands[0].weight = 0
    check_agent_plan(lens, plan, record(housing))
    incompatible = Optimization(
        limits={
            "operands": [
                {"metric": "BFL", "relation": ">=", "target": 12, "hard": True}
            ]
        }
    )
    with pytest.raises(ValueError, match="独立近轴后焦"):
        check_agent_plan(lens, incompatible, record(bfl))
    incompatible.limits.operands.append(
        plan.limits.operands[0].model_copy(
            update={"hard": True, "weight": 1, "relation": "<="}
        )
    )
    with pytest.raises(ValueError, match="无交集"):
        check_agent_plan(lens, incompatible, None)
