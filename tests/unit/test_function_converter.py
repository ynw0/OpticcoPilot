"""Tests for function converter (OpenAI function format)."""

from __future__ import annotations

import pytest

from opticcopilot.tools.function_converter import (
    function_to_tool_call,
    get_all_functions,
    tool_to_function,
)
from opticcopilot.tools.registry import ToolRegistry
from opticcopilot.tools.schemas import (
    AnalyzeLensInput,
    CreateLensSystemInput,
    CreateLensSystemOutput,
    ToolResult,
)


def dummy_tool(**kwargs: dict) -> ToolResult:
    """Dummy tool for testing."""
    return ToolResult.ok({"ok": True})


def test_tool_to_function_basic() -> None:
    """Test basic tool_to_function conversion."""
    result = tool_to_function("create_lens_system", CreateLensSystemInput)
    
    assert result["type"] == "function"
    assert result["function"]["name"] == "create_lens_system"
    assert "description" in result["function"]
    assert "parameters" in result["function"]
    
    params = result["function"]["parameters"]
    assert params["type"] == "object"
    assert "properties" in params
    
    props = params["properties"]
    assert "name" in props
    assert props["name"]["type"] == "string"
    assert "description" in props["name"]
    
    assert "focal_length" in props
    assert props["focal_length"]["type"] == "number"
    
    assert "fov" in props
    assert props["fov"]["type"] == "number"
    
    assert "wavelengths" in props
    assert props["wavelengths"]["type"] == "array"
    assert "items" in props["wavelengths"]


def test_tool_to_function_required_fields() -> None:
    """Test that required fields are properly identified."""
    result = tool_to_function("create_lens_system", CreateLensSystemInput)
    
    params = result["function"]["parameters"]
    assert "required" in params
    
    required = params["required"]
    assert "name" in required
    assert "focal_length" in required
    assert "f_number" in required
    assert "fov" in required
    assert "wavelengths" in required
    assert "fields" in required
    assert "aperture" in required


def test_tool_to_function_with_defaults() -> None:
    """Test fields with default values are not required."""
    result = tool_to_function("analyze_lens", AnalyzeLensInput)
    
    params = result["function"]["parameters"]
    assert "required" in params
    assert "system_id" in params["required"]
    assert "analysis_types" not in params["required"]


def test_tool_to_function_nested_types() -> None:
    """Test nested dict and list types."""
    result = tool_to_function("create_lens_system", CreateLensSystemInput)
    
    props = result["function"]["parameters"]["properties"]
    
    assert props["fields"]["type"] == "array"
    assert props["aperture"]["type"] == "object"
    assert props["fields"]["items"]["type"] == "array"


def test_function_to_tool_call_basic() -> None:
    """Test parsing function call with JSON string arguments."""
    function_call = {
        "name": "analyze_lens",
        "arguments": '{"system_id": "s1"}',
    }
    
    tool_name, args = function_to_tool_call(function_call)
    
    assert tool_name == "analyze_lens"
    assert args == {"system_id": "s1"}


def test_function_to_tool_call_dict_args() -> None:
    """Test parsing function call with dict arguments (already parsed)."""
    function_call = {
        "name": "create_lens_system",
        "arguments": {"name": "test", "focal_length": 50.0},
    }
    
    tool_name, args = function_to_tool_call(function_call)
    
    assert tool_name == "create_lens_system"
    assert args == {"name": "test", "focal_length": 50.0}


def test_function_to_tool_call_complex() -> None:
    """Test parsing complex function call with nested JSON."""
    function_call = {
        "name": "create_lens_system",
        "arguments": '{"system_id": "s1", "wavelengths": [0.55, 0.65], "fields": [[0, 0, 1]]}',
    }
    
    tool_name, args = function_to_tool_call(function_call)
    
    assert tool_name == "create_lens_system"
    assert args["system_id"] == "s1"
    assert args["wavelengths"] == [0.55, 0.65]
    assert args["fields"] == [[0, 0, 1]]


def test_function_to_tool_call_invalid_json() -> None:
    """Test that invalid JSON raises ValueError."""
    function_call = {
        "name": "test",
        "arguments": "not valid json {",
    }
    
    with pytest.raises(ValueError, match="Failed to parse"):
        function_to_tool_call(function_call)


def test_get_all_functions_empty() -> None:
    """Test get_all_functions with empty registry."""
    registry = ToolRegistry()
    functions = get_all_functions(registry)
    assert functions == []


def test_get_all_functions_with_tools() -> None:
    """Test get_all_functions returns all registered tools."""
    registry = ToolRegistry()
    registry.register(
        "create_lens_system",
        dummy_tool,
        CreateLensSystemInput,
        CreateLensSystemOutput,
    )
    registry.register(
        "analyze_lens",
        dummy_tool,
        AnalyzeLensInput,
        CreateLensSystemOutput,
    )
    
    functions = get_all_functions(registry)
    
    assert len(functions) == 2
    
    names = {f["function"]["name"] for f in functions}
    assert "create_lens_system" in names
    assert "analyze_lens" in names


def test_openai_function_format_structure() -> None:
    """Test that output matches OpenAI function format exactly."""
    result = tool_to_function("test_tool", CreateLensSystemInput)
    
    assert "type" in result
    assert result["type"] == "function"
    assert "function" in result
    
    func = result["function"]
    assert "name" in func
    assert "description" in func
    assert "parameters" in func
    
    assert isinstance(func["name"], str)
    assert isinstance(func["description"], str)
    assert isinstance(func["parameters"], dict)
    
    params = func["parameters"]
    assert params["type"] == "object"
    assert "properties" in params