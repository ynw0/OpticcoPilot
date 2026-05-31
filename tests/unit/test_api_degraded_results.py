"""API endpoints must not wrap degraded agent results as success."""

from __future__ import annotations

from fastapi.testclient import TestClient

from opticcopilot.agents.base import LLMExecutionResult
from opticcopilot.api import create_app


def test_knowledge_endpoint_reports_degraded_agent_result(monkeypatch) -> None:
    app = create_app()
    client = TestClient(app)

    def degraded(self, task, llm_client):  # noqa: ANN001
        return LLMExecutionResult(
            final_response="Knowledge halted: no usable real sources.",
            execution_mode="knowledge_no_results",
            warnings=["ERROR: Real knowledge search returned no usable results."],
        )

    monkeypatch.setattr(
        "opticcopilot.api.server.KnowledgeAgent.execute_with_llm",
        degraded,
    )
    monkeypatch.setattr("opticcopilot.api.server.get_llm_client", lambda: object())
    monkeypatch.setattr("opticcopilot.api.server.create_tool_router", lambda: object())

    response = client.post("/api/knowledge", json={"query": "How to reduce CRA?"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is False
    assert payload["execution_mode"] == "knowledge_no_results"
    assert payload["warnings"]


def test_review_endpoint_reports_degraded_agent_result(monkeypatch) -> None:
    app = create_app()
    client = TestClient(app)

    def degraded(self, task, llm_client):  # noqa: ANN001
        return LLMExecutionResult(
            final_response="Review halted: LLM failed.",
            execution_mode="llm_error_halted",
            warnings=["ERROR: ReviewAgent LLM synthesis failed."],
        )

    monkeypatch.setattr(
        "opticcopilot.api.server.ReviewAgent.execute_with_llm",
        degraded,
    )
    monkeypatch.setattr("opticcopilot.api.server.get_llm_client", lambda: object())

    response = client.post("/api/review", json={"analysis_results": {}, "specs": {}})

    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is False
    assert payload["execution_mode"] == "llm_error_halted"
    assert payload["warnings"]
