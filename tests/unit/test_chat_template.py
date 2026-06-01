"""Static checks for chat WebUI wiring."""

from __future__ import annotations

from pathlib import Path


CHAT_TEMPLATE = Path("src/opticcopilot/web/templates/chat.html")


def test_chat_template_renders_decision_history() -> None:
    html = CHAT_TEMPLATE.read_text(encoding="utf-8")
    assert "renderDecisionHistory(data.decision_history" in html
    assert "chat-result-decisions" in html
    assert "formatDecisionValue" in html


def test_chat_template_sends_decision_source() -> None:
    html = CHAT_TEMPLATE.read_text(encoding="utf-8")
    assert "confirmed_decision_source" in html
    assert "recommended_timeout" in html
