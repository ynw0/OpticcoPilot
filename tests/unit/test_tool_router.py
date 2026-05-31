"""Tests for ToolRouter."""

from unittest.mock import MagicMock

import pytest

from opticcopilot.tools.registry import ToolNotFoundError, ToolRegistry
from opticcopilot.tools.schemas import ToolResult
from opticcopilot.tools.tool_router import ToolRouter


class TestToolRouter:
    def setup_method(self):
        self.registry = MagicMock(spec=ToolRegistry)
        self.router = ToolRouter(registry=self.registry)

    def test_list_tools_count(self):
        tools = self.router.list_tools()
        expected = len(ToolRouter.LOCAL_TOOLS)
        assert len(tools) == expected

    def test_list_tools_has_location(self):
        tools = self.router.list_tools()
        for tool in tools:
            assert "name" in tool
            assert "location" in tool
            assert tool["location"] == "local"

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

    def test_call_zemax_tool_uses_local_registry(self):
        self.registry.call.return_value = {"result": "local"}
        result = self.router.call("analyze_lens", analysis_type="mtf")
        self.registry.call.assert_called_once_with("analyze_lens", analysis_type="mtf")
        assert isinstance(result, ToolResult)
        assert result.success is True
        assert result.data == {"result": "local"}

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

    def test_call_zemax_returns_toolresult_directly(self):
        self.registry.call.return_value = ToolResult.ok(
            data={"result": "direct"}
        )
        result = self.router.call("analyze_lens", analysis_type="mtf")
        assert isinstance(result, ToolResult)
        assert result.data == {"result": "direct"}

    def test_call_zemax_non_dict_non_toolresult_response(self):
        self.registry.call.return_value = "plain string"
        result = self.router.call("analyze_lens", analysis_type="mtf")
        assert isinstance(result, ToolResult)
        assert result.success is True
        assert result.data == {"output": "plain string"}

    def test_default_registry_created_when_none_provided(self):
        router = ToolRouter()
        assert router._registry is not None
        assert isinstance(router._registry, ToolRegistry)
