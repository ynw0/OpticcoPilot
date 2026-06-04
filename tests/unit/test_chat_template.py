"""Static checks for chat WebUI wiring."""

from __future__ import annotations

from pathlib import Path


CHAT_TEMPLATE = Path("src/opticcopilot/web/templates/chat.html")


def test_chat_template_renders_decision_history() -> None:
    html = CHAT_TEMPLATE.read_text(encoding="utf-8")
    assert "renderDecisionHistory(data.decision_history" in html
    assert "chat-result-decisions" in html
    assert "formatDecisionValue" in html


def test_chat_template_sends_structured_decision_payload() -> None:
    html = CHAT_TEMPLATE.read_text(encoding="utf-8")
    assert "decision_payload" in html
    assert "buildDecisionPayload" in html
    assert "buildCustomDecisionPayload" in html
    assert "recommended_timeout" in html


def test_chat_template_translates_custom_decision_inputs() -> None:
    html = CHAT_TEMPLATE.read_text(encoding="utf-8")
    assert "buildCustomDecisionPayload" in html
    assert "lens_form" in html
    assert "glass_policy" in html
    assert "optimization_strategy" in html
    assert "path = custom" in html
    assert "confirmed_" not in html


def test_chat_template_confirms_requirement_fallback_structurally() -> None:
    html = CHAT_TEMPLATE.read_text(encoding="utf-8")
    assert "corrected_requirements" in html
    assert "isRequirementsConfirmationValue" in html
    assert "fallback_warnings" in html


def test_chat_stream_error_does_not_overwrite_completed_stream() -> None:
    html = CHAT_TEMPLATE.read_text(encoding="utf-8")
    assert "streamDone" in html
    assert "receivedEvent" in html
    assert "连接失败，请重试" in html


def test_chat_design_defaults_to_key_decisions() -> None:
    html = CHAT_TEMPLATE.read_text(encoding="utf-8")
    assert "interactionMode: 'key'" in html
    assert "this.interactionMode = 'key'" in html
