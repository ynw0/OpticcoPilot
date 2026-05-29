"""Tests for ToolRouter."""

from unittest.mock import MagicMock

import pytest

from opticcopilot.tools.registry import ToolNotFoundError, ToolRegistry
from opticcopilot.tools.schemas import ToolResult
from opticcopilot.tools.tool_router import ToolRouter


class TestToolRouter:
    def setup_method(self):
        self.registry = MagicMock(spec=ToolRegistry)
        self.mcp_client = MagicMock()
        self.router = ToolRouter(registry=self.registry, mcp_client=self.mcp_client)

    def test_list_tools_count(self):
        tools = self.router.list_tools()
        expected = len(ToolRouter.REMOTE_TOOLS) + len(ToolRouter.LOCAL_TOOLS)
        assert len(tools) == expected

    def test_list_tools_has_location(self):
        tools = self.router.list_tools()
        for tool in tools:
            assert "name" in tool
            assert "location" in tool
            assert tool["location"] in ("local", "remote")

    def test_is_remote_for_remote_tools(self):
        for name in ToolRouter.REMOTE_TOOLS:
            assert self.router.is_remote(name) is True

    def test_is_remote_for_local_tools(self):
        for name in ToolRouter.LOCAL_TOOLS:
            assert self.router.is_remote(name) is False

    def test_is_available_when_connected(self):
        self.mcp_client.is_connected = True
        assert self.router.is_available() is True

    def test_is_available_when_disconnected(self):
        self.mcp_client.is_connected = False
        assert self.router.is_available() is False

    def test_is_available_when_no_client(self):
        router = ToolRouter(registry=self.registry, mcp_client=None)
        assert router.is_available() is False

    def test_is_available_when_no_is_connected_attr(self):
        client = MagicMock()
        del client.is_connected
        router = ToolRouter(registry=self.registry, mcp_client=client)
        assert router.is_available() is True

    def test_call_local_tool_delegates_to_registry(self):
        self.registry.call.return_value = {"result": "ok"}
        result = self.router.call("search_optical_knowledge", query="test")
        self.registry.call.assert_called_once_with(
            "search_optical_knowledge", query="test"
        )
        assert isinstance(result, ToolResult)
        assert result.success is True
        assert result.data == {"result": "ok"}

    def test_call_local_tool_preserves_toolresult(self):
        self.registry.call.return_value = ToolResult.ok(data={"result": "ok"})
        result = self.router.call("search_optical_knowledge", query="test")
        assert isinstance(result, ToolResult)
        assert result.success is True
        assert result.data == {"result": "ok"}

    def test_call_remote_with_mcp_client(self):
        self.mcp_client.is_connected = True
        self.mcp_client.call_tool.return_value = {
            "success": True,
            "data": {"result": "remote"},
            "error": None,
        }
        result = self.router.call("analyze_lens", analysis_type="mtf")
        self.mcp_client.call_tool.assert_called_once_with(
            "analyze_lens", {"analysis_type": "mtf"}
        )
        assert isinstance(result, ToolResult)
        assert result.success is True
        assert result.data == {"result": "remote"}

    def test_call_remote_fallback_when_mcp_disconnected(self):
        self.mcp_client.is_connected = False
        self.registry.call.return_value = {"result": "local_fallback"}
        result = self.router.call("analyze_lens", analysis_type="mtf")
        self.registry.call.assert_called_once_with(
            "analyze_lens", analysis_type="mtf"
        )
        assert isinstance(result, ToolResult)
        assert result.data == {"result": "local_fallback"}

    def test_call_remote_fallback_when_no_mcp_client(self):
        router = ToolRouter(registry=self.registry, mcp_client=None)
        self.registry.call.return_value = {"result": "local_fallback"}
        result = router.call("analyze_lens", analysis_type="mtf")
        self.registry.call.assert_called_once_with(
            "analyze_lens", analysis_type="mtf"
        )
        assert isinstance(result, ToolResult)
        assert result.data == {"result": "local_fallback"}

    def test_call_remote_fallback_on_mcp_error(self):
        self.mcp_client.is_connected = True
        self.mcp_client.call_tool.side_effect = RuntimeError("MCP error")
        self.registry.call.return_value = {"result": "fallback"}
        result = self.router.call("analyze_lens", analysis_type="mtf")
        assert isinstance(result, ToolResult)
        assert result.success is True
        assert result.data == {"result": "fallback"}

    def test_call_unknown_tool_raises(self):
        with pytest.raises(ToolNotFoundError):
            self.router.call("unknown_tool")

    def test_call_local_registry_raises_tool_not_found(self):
        self.registry.call.side_effect = ToolNotFoundError("not found")
        with pytest.raises(ToolNotFoundError):
            self.router.call("search_optical_knowledge", query="test")

    def test_call_local_registry_other_error(self):
        self.registry.call.side_effect = RuntimeError("boom")
        result = self.router.call("search_optical_knowledge", query="test")
        assert isinstance(result, ToolResult)
        assert result.success is False
        assert result.error is not None
        assert "boom" in result.error["message"]

    def test_call_remote_returns_toolresult_directly(self):
        self.mcp_client.is_connected = True
        self.mcp_client.call_tool.return_value = ToolResult.ok(
            data={"result": "direct"}
        )
        result = self.router.call("analyze_lens", analysis_type="mtf")
        assert isinstance(result, ToolResult)
        assert result.data == {"result": "direct"}

    def test_call_remote_non_dict_non_toolresult_response(self):
        self.mcp_client.is_connected = True
        self.mcp_client.call_tool.return_value = "plain string"
        result = self.router.call("analyze_lens", analysis_type="mtf")
        assert isinstance(result, ToolResult)
        assert result.success is True
        assert result.data == {"output": "plain string"}

    def test_default_registry_created_when_none_provided(self):
        router = ToolRouter()
        assert router._registry is not None
        assert isinstance(router._registry, ToolRegistry)
