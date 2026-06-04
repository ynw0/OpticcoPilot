"""Structured WebUI decision payload handling."""

from __future__ import annotations

from fastapi.testclient import TestClient

from opticcopilot.api import create_app
from opticcopilot.api.routes.design import (
    _decision_controls_from_request,
    _requirements_from_request,
    design,
)


def test_starting_point_decision_payload_is_server_side_only_translation() -> None:
    request = {
        "decision_payload": {
            "decision_id": "starting_point",
            "source": "user",
            "base_requirements": "设计 50mm F/4 镜头",
            "value": {
                "decision_id": "starting_point",
                "path": "C:/real/system.zmx",
            },
        }
    }
    text = _requirements_from_request(request)
    controls = _decision_controls_from_request(request)

    assert text == "设计 50mm F/4 镜头"
    assert controls["starting_point_path"] == "C:/real/system.zmx"
    assert controls["confirmed_decisions"] == {"source": "user"}


def test_post_iteration_payload_resumes_checkpoint_with_selected_focus() -> None:
    request = {
        "decision_payload": {
            "decision_id": "optimization_next_step",
            "source": "user",
            "base_requirements": "设计显微物镜",
            "value": {
                "decision_id": "optimization_next_step",
                "next_step": "continue",
                "optimization_strategy": "mtf_locked",
                "path": "C:/outputs/checkpoint.zmx",
            },
        }
    }
    text = _requirements_from_request(request)
    controls = _decision_controls_from_request(request)

    assert text == "设计显微物镜"
    assert controls["starting_point_path"] == "C:/outputs/checkpoint.zmx"
    assert controls["confirmed_decisions"]["optimization_next_step"] == "continue"
    assert controls["confirmed_decisions"]["optimization_strategy"] == "mtf_locked"


def test_direct_starting_point_path_is_passed_as_control() -> None:
    controls = _decision_controls_from_request(
        {"starting_point_path": "C:/Users/24388/Documents/Zemax/Samples/test.zmx"}
    )

    assert controls["starting_point_path"] == "C:/Users/24388/Documents/Zemax/Samples/test.zmx"
    assert controls["confirmed_decisions"] == {}


def test_invalid_decision_payload_is_not_treated_as_plain_design_text() -> None:
    result = design(
        {
            "message": "继续优化：侧重 MTF",
            "decision_payload": "{not valid json",
        }
    )

    assert result["ok"] is False
    assert result["error"]["code"] == "validation_error"
    assert "决策确认数据格式错误" in result["error"]["message"]


def test_post_iteration_decision_payload_requires_real_checkpoint_path() -> None:
    result = design(
        {
            "message": "继续优化：侧重 MTF",
            "decision_payload": {
                "decision_id": "optimization_next_step",
                "source": "user",
                "base_requirements": "设计显微物镜",
                "value": {
                    "decision_id": "optimization_next_step",
                    "next_step": "continue",
                    "optimization_strategy": "mtf_locked",
                },
            },
        }
    )

    assert result["ok"] is False
    assert result["error"]["code"] == "validation_error"
    assert "缺少真实 .zmx/.zos 快照路径" in result["error"]["message"]


def test_chat_api_does_not_let_generic_clarification_swallow_decision_payload() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/chat",
        json={
            "message": "继续优化：侧重 MTF",
            "chat_mode": "design",
            "decision_payload": "{not valid json",
        },
    )

    data = response.json()
    assert data["halted_stage"] == "design"
    assert "决策确认数据格式错误" in data["errors"][0]


def test_optimize_chat_mode_requires_real_zemax_file_before_design_params() -> None:
    client = TestClient(create_app())
    response = client.post(
        "/api/chat",
        json={
            "message": "optimize aberrations",
            "chat_mode": "optimize",
        },
    )

    data = response.json()
    assert data["halted_stage"] == "optimize"
    assert ".zmx" in data["errors"][0]
    assert "EFL" not in data["errors"][0]
