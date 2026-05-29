"""Unit tests for ZemaxWorker."""

from __future__ import annotations

import time
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from starlette.testclient import TestClient

from opticcopilot.tools.schemas import ToolResult
from opticcopilot.worker.zemax_worker import (
    _ZEMAX_TOOLS,
    ZemaxWorker,
    main,
)


class TestZemaxWorkerLifecycle:
    """Tests for worker start/stop lifecycle."""

    @patch("opticcopilot.worker.zemax_worker.ZemaxConnection")
    def test_start_connects_zemax(self, mock_conn_class: MagicMock) -> None:
        mock_instance = MagicMock()
        mock_instance.is_connected = True
        mock_conn_class.return_value = mock_instance

        worker = ZemaxWorker(host="127.0.0.1", port=0)
        worker.start()
        time.sleep(0.3)

        mock_instance.connect.assert_called_once_with(mode="standalone")
        assert worker._zemax_connected is True
        worker.stop()

    @patch("opticcopilot.worker.zemax_worker.ZemaxConnection")
    def test_start_graceful_on_zemax_failure(self, mock_conn_class: MagicMock) -> None:
        mock_instance = MagicMock()
        mock_instance.connect.side_effect = RuntimeError("Zemax not found")
        mock_conn_class.return_value = mock_instance

        worker = ZemaxWorker(host="127.0.0.1", port=0)
        worker.start()
        time.sleep(0.3)

        assert worker._zemax_connected is False
        worker.stop()

    @patch("opticcopilot.worker.zemax_worker.ZemaxConnection", None)
    def test_start_when_zemax_module_missing(self) -> None:
        worker = ZemaxWorker(host="127.0.0.1", port=0)
        worker.start()
        time.sleep(0.3)

        assert worker._zemax_connected is False
        worker.stop()

    @patch("opticcopilot.worker.zemax_worker.ZemaxConnection")
    def test_stop_disconnects_zemax(self, mock_conn_class: MagicMock) -> None:
        mock_instance = MagicMock()
        mock_instance.is_connected = True
        mock_conn_class.return_value = mock_instance

        worker = ZemaxWorker(host="127.0.0.1", port=0)
        worker.start()
        time.sleep(0.3)
        worker.stop()

        mock_instance.disconnect.assert_called_once()

    def test_stop_without_start(self) -> None:
        worker = ZemaxWorker(host="127.0.0.1", port=0)
        worker.stop()


class TestZemaxWorkerToolRegistration:
    """Tests for tool registration."""

    def test_all_zemax_tools_registered(self) -> None:
        worker = ZemaxWorker()
        worker._register_tools()

        registered = worker._registry.list_tools()
        expected = [name for name, _, _, _ in _ZEMAX_TOOLS]
        assert sorted(registered) == sorted(expected)
        assert len(registered) == 14

    def test_tool_map_populated(self) -> None:
        worker = ZemaxWorker()
        worker._register_tools()

        for name, _, _, _ in _ZEMAX_TOOLS:
            assert name in worker._tool_map
            assert callable(worker._tool_map[name])


class TestZemaxWorkerJsonRpc:
    """Tests for JSON-RPC handling."""

    @pytest.fixture
    def worker(self) -> ZemaxWorker:
        w = ZemaxWorker(host="127.0.0.1", port=0)
        w._register_tools()
        return w

    def test_tools_list(self, worker: ZemaxWorker) -> None:
        request = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        response = worker._handle_jsonrpc(request)

        assert response["jsonrpc"] == "2.0"
        assert response["id"] == 1
        assert "error" not in response
        tools = response["result"]
        assert len(tools) == 14
        for tool in tools:
            assert "name" in tool
            assert "inputSchema" in tool

    def test_tools_call_unknown_tool(self, worker: ZemaxWorker) -> None:
        request = {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "unknown_tool", "arguments": {}},
        }
        response = worker._handle_jsonrpc(request)

        assert response["jsonrpc"] == "2.0"
        assert response["id"] == 2
        result = response["result"]
        assert result["success"] is False
        assert result["error"]["tool_name"] == "unknown_tool"

    def test_tools_call_method_not_found(self, worker: ZemaxWorker) -> None:
        request = {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/unknown",
            "params": {},
        }
        response = worker._handle_jsonrpc(request)

        assert response["jsonrpc"] == "2.0"
        assert response["id"] == 3
        assert "error" in response
        assert response["error"]["code"] == -32601

    @patch("opticcopilot.worker.zemax_worker.RequestQueue")
    def test_tools_call_enqueues_and_returns_result(
        self, mock_rq_class: MagicMock, worker: ZemaxWorker
    ) -> None:
        mock_queue = MagicMock()
        mock_rq_class.return_value = mock_queue
        worker._queue = mock_queue

        expected_result = ToolResult.ok(data={"test": "value"})
        mock_queue.enqueue.return_value = "req-123"
        mock_queue.get_result.return_value = expected_result

        request = {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "compare_versions", "arguments": {}},
        }
        response = worker._handle_jsonrpc(request)

        assert response["jsonrpc"] == "2.0"
        assert response["id"] == 4
        assert "error" not in response
        mock_queue.enqueue.assert_called_once()
        mock_queue.get_result.assert_called_once_with("req-123")

    @patch("opticcopilot.worker.zemax_worker.RequestQueue")
    def test_tools_call_queue_failure(
        self, mock_rq_class: MagicMock, worker: ZemaxWorker
    ) -> None:
        mock_queue = MagicMock()
        mock_rq_class.return_value = mock_queue
        worker._queue = mock_queue

        mock_queue.enqueue.return_value = "req-456"
        mock_queue.get_result.side_effect = RuntimeError("Queue error")

        request = {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "compare_versions", "arguments": {}},
        }
        response = worker._handle_jsonrpc(request)

        assert response["jsonrpc"] == "2.0"
        assert response["id"] == 5
        result = response["result"]
        assert result["success"] is False
        assert result["error"]["message"] == "Queue error"


class TestZemaxWorkerEndpoints:
    """Tests for HTTP endpoints using Starlette TestClient."""

    @pytest.fixture
    def client(self) -> Any:
        worker = ZemaxWorker(host="127.0.0.1", port=0)
        worker._register_tools()
        app = worker._create_app()
        return TestClient(app)

    def test_health_endpoint(self, client: Any) -> None:
        response = client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert "zemax_connected" in data
        assert data["zemax_connected"] is False

    def test_messages_endpoint_missing_session(self, client: Any) -> None:
        response = client.post("/messages", json={"jsonrpc": "2.0", "id": 1})
        assert response.status_code == 404
        assert response.json()["error"] == "Session not found"

    def test_app_routes(self, client: Any) -> None:
        app = client.app
        routes = [r.path for r in app.routes]
        assert "/sse" in routes
        assert "/messages" in routes
        assert "/health" in routes


class TestZemaxWorkerProcessToolCall:
    """Tests for _process_tool_call method."""

    @pytest.fixture
    def worker(self) -> ZemaxWorker:
        w = ZemaxWorker()
        w._register_tools()
        return w

    def test_process_tool_call_returns_tool_result(self, worker: ZemaxWorker) -> None:
        result = worker._process_tool_call("scan_radius", {})
        assert "success" in result
        assert result["success"] is False

    def test_process_tool_call_unknown_tool(self, worker: ZemaxWorker) -> None:
        result = worker._process_tool_call("nonexistent", {})
        assert result["success"] is False
        assert result["error"]["tool_name"] == "nonexistent"

    def test_process_tool_call_with_dict_result(self, worker: ZemaxWorker) -> None:
        def fake_tool(**kwargs: Any) -> dict:
            return {"key": "value"}

        worker._tool_map["fake_dict"] = fake_tool
        result = worker._process_tool_call("fake_dict", {})
        assert result["success"] is True
        assert result["data"] == {"key": "value"}

    def test_process_tool_call_with_raw_result(self, worker: ZemaxWorker) -> None:
        def fake_tool(**kwargs: Any) -> str:
            return "hello"

        worker._tool_map["fake_raw"] = fake_tool
        result = worker._process_tool_call("fake_raw", {})
        assert result["success"] is True
        assert result["data"] == {"output": "hello"}


class TestZemaxWorkerMain:
    """Tests for the CLI entry point."""

    @patch("opticcopilot.worker.zemax_worker.ZemaxWorker")
    @patch("opticcopilot.worker.zemax_worker.threading.Event")
    def test_main_parses_args_and_starts_worker(
        self, mock_event_class: MagicMock, mock_worker_class: MagicMock
    ) -> None:
        mock_event = MagicMock()
        mock_event_class.return_value = mock_event
        mock_worker = MagicMock()
        mock_worker_class.return_value = mock_worker

        with patch("sys.argv", ["zemax_worker", "--port", "9000", "--host", "127.0.0.1"]):
            main()

        mock_worker_class.assert_called_once_with(
            host="127.0.0.1", port=9000, zemax_mode="standalone"
        )
        mock_worker.start.assert_called_once()
        mock_event.wait.assert_called_once()
        mock_worker.stop.assert_called_once()

    @patch("opticcopilot.worker.zemax_worker.ZemaxWorker")
    @patch("opticcopilot.worker.zemax_worker.threading.Event")
    def test_main_keyboard_interrupt(
        self, mock_event_class: MagicMock, mock_worker_class: MagicMock
    ) -> None:
        mock_event = MagicMock()
        mock_event.wait.side_effect = KeyboardInterrupt()
        mock_event_class.return_value = mock_event
        mock_worker = MagicMock()
        mock_worker_class.return_value = mock_worker

        with patch("sys.argv", ["zemax_worker"]):
            main()

        mock_worker.start.assert_called_once()
        mock_worker.stop.assert_called_once()
