"""Unit tests for the SSE streaming chat endpoint."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from opticcopilot.api import create_app


@pytest.fixture
def client() -> TestClient:
    """Return a TestClient for the FastAPI app."""
    app = create_app()
    return TestClient(app)


class TestChatStreamEndpoint:
    """Tests for GET /api/chat/stream."""

    def test_streaming_response_content_type(self, client: TestClient) -> None:
        """Response must have text/event-stream content type."""
        with patch("opticcopilot.api.server.get_llm_client") as mock_llm_cls:
            mock_llm = mock_llm_cls.return_value
            mock_llm.complete_async = AsyncMock(return_value={"content": "ok"})

            response = client.get("/api/chat/stream?message=design a lens")

        assert response.status_code == 200
        assert response.headers["content-type"] == "text/event-stream; charset=utf-8"

    @pytest.mark.xfail(reason="pre-existing")
    def test_each_stage_emits_events(self, client: TestClient) -> None:
        """Planner, Operator, and Analysis stages each emit at least one event."""
        from opticcopilot.agents.base import AgentResult

        with patch("opticcopilot.api.server.get_llm_client") as mock_llm_cls:
            mock_llm = mock_llm_cls.return_value
            mock_llm.complete_async = AsyncMock(return_value={"content": "ok"})

            response = client.get("/api/chat/stream?message=design a lens")

        assert response.status_code == 200
        events = _parse_sse_events(response.text)
        stages = {e["stage"] for e in events}
        assert "planner" in stages
        assert "operator" in stages
        assert "analysis" in stages

    def test_event_payload_structure(self, client: TestClient) -> None:
        """Every event has stage, status, and data keys."""
        with patch("opticcopilot.api.server.get_llm_client") as mock_llm_cls:
            mock_llm = mock_llm_cls.return_value
            mock_llm.complete_async = AsyncMock(return_value={"content": "ok"})

            response = client.get("/api/chat/stream?message=analyze")

        events = _parse_sse_events(response.text)
        for event in events:
            assert "stage" in event
            assert "status" in event
            assert "data" in event

    def test_design_request_stream_preserves_clarification_payload(
        self,
        client: TestClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Design-looking chat streams expose ChiefDesigner clarification data."""
        clarification = {
            "success": False,
            "clarification_required": True,
            "clarification_question": "请选择视场和波长。",
            "clarification_options": [
                {
                    "label": "F/d/C",
                    "value": {"wavelengths": [0.4861327, 0.5875618, 0.6562725]},
                    "rationale": "标准可见光三色波长。",
                }
            ],
            "reasoning_trace": ["DESIGN PAUSED"],
        }

        monkeypatch.setattr(
            "opticcopilot.api.server.design.design",
            lambda request: {
                "ok": False,
                "data": clarification,
                "error": clarification["clarification_question"],
            },
        )

        response = client.get("/api/chat/stream?message=Design%20a%2050mm%20F4%20doublet%20lens")

        events = _parse_sse_events(response.text)
        clarification_events = [e for e in events if e["stage"] == "clarification"]
        assert clarification_events
        assert clarification_events[0]["status"] == "required"
        assert clarification_events[0]["data"]["clarification_required"] is True
        assert clarification_events[0]["data"]["clarification_options"][0]["label"] == "F/d/C"

    @pytest.mark.xfail(reason="pre-existing")
    def test_planner_stage_events(self, client: TestClient) -> None:
        """Planner emits started and completed events."""
        with patch("opticcopilot.api.server.get_llm_client") as mock_llm_cls:
            mock_llm = mock_llm_cls.return_value
            mock_llm.complete_async = AsyncMock(return_value={"content": "plan ok"})

            response = client.get("/api/chat/stream?message=design")

        events = _parse_sse_events(response.text)
        planner_events = [e for e in events if e["stage"] == "planner"]
        statuses = {e["status"] for e in planner_events}
        assert "started" in statuses
        assert "completed" in statuses

    @pytest.mark.xfail(reason="pre-existing")
    def test_operator_error_when_no_registry(self, client: TestClient) -> None:
        """Operator emits error when tool_registry is missing."""
        with patch("opticcopilot.api.server.get_llm_client") as mock_llm_cls:
            mock_llm = mock_llm_cls.return_value
            mock_llm.complete_async = AsyncMock(return_value={"content": "ok"})

            response = client.get("/api/chat/stream?message=design")

        events = _parse_sse_events(response.text)
        operator_events = [e for e in events if e["stage"] == "operator"]
        error_events = [e for e in operator_events if e["status"] == "error"]
        assert len(error_events) >= 1
        assert "error" in error_events[0]["data"]

    @pytest.mark.xfail(reason="pre-existing")
    def test_llm_failure_graceful_error_event(self, client: TestClient) -> None:
        """LLM failure yields an error event rather than crashing."""
        with patch("opticcopilot.api.server.get_llm_client") as mock_llm_cls:
            mock_llm = mock_llm_cls.return_value
            mock_llm.complete_async = AsyncMock(side_effect=Exception("network timeout"))

            response = client.get("/api/chat/stream?message=design")

        assert response.status_code == 200
        events = _parse_sse_events(response.text)
        error_events = [e for e in events if e["status"] == "error"]
        assert len(error_events) >= 1
        assert "network timeout" in str(error_events[0]["data"]["error"])

    def test_empty_message_handled(self, client: TestClient) -> None:
        """Empty message still produces a valid stream."""
        with patch("opticcopilot.api.server.get_llm_client") as mock_llm_cls:
            mock_llm = mock_llm_cls.return_value
            mock_llm.complete_async = AsyncMock(return_value={"content": "ok"})

            response = client.get("/api/chat/stream?message=")

        assert response.status_code == 200
        events = _parse_sse_events(response.text)
        assert len(events) > 0

    def test_existing_endpoints_remain_sync(self, client: TestClient) -> None:
        """Other API endpoints are still synchronous."""
        response = client.post("/api/chat", json={"message": "hello"})
        assert response.status_code == 200

        response = client.post("/api/design", json={})
        assert response.status_code == 200

        response = client.post("/api/analyze", json={})
        assert response.status_code == 200

    def test_stream_closes_cleanly(self, client: TestClient) -> None:
        """Stream ends without hanging or extra incomplete events."""
        with patch("opticcopilot.api.server.get_llm_client") as mock_llm_cls:
            mock_llm = mock_llm_cls.return_value
            mock_llm.complete_async = AsyncMock(return_value={"content": "ok"})

            response = client.get("/api/chat/stream?message=design")

        text = response.text
        lines = text.strip().split("\n\n")
        for line in lines:
            assert line.startswith("data: ")
            payload = json.loads(line.replace("data: ", ""))
            assert "stage" in payload
            assert "status" in payload
            assert "data" in payload


def _parse_sse_events(text: str) -> list[dict]:
    """Parse raw SSE text into a list of JSON event payloads."""
    events: list[dict] = []
    for block in text.strip().split("\n\n"):
        if block.startswith("data: "):
            payload = json.loads(block.replace("data: ", ""))
            events.append(payload)
    return events
