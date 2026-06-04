"""Structured WebUI decision payload handling."""

from __future__ import annotations

from opticcopilot.api.routes.design import (
    _decision_controls_from_request,
    _requirements_from_request,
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
