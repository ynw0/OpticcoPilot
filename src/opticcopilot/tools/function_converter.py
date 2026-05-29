"""OpenAI function format converter for OpticCopilot tools."""

from __future__ import annotations

import json
from typing import Any, get_origin, get_type_hints

from pydantic import BaseModel

from opticcopilot.tools.registry import ToolRegistry


def _get_json_type(typ: type[Any]) -> str:
    """Map Python type to JSON schema type."""
    if typ is str:
        return "string"
    if typ is int:
        return "integer"
    if typ is float:
        return "number"
    if typ is bool:
        return "boolean"
    if typ is list or get_origin(typ) is list:
        return "array"
    if typ is dict or get_origin(typ) is dict:
        return "object"
    return "string"


def _is_tuple_type(typ: type[Any]) -> bool:
    """Check if type is tuple (handles Python < 3.11 where get_origin returns None)."""
    if get_origin(typ) is tuple:
        return True
    return typ is tuple


def _schema_from_field(typ: type[Any]) -> dict[str, Any]:
    """Convert a Python type to a JSON schema definition."""
    origin = get_origin(typ)

    if _is_tuple_type(typ):
        args = getattr(typ, "__args__", ())
        items = [_schema_from_field(arg) for arg in args] if args else []
        return {
            "type": "array",
            "items": items if items else {},
            "minItems": len(items),
            "maxItems": len(items),
        }

    if origin is list:
        args = getattr(typ, "__args__", ())
        item_type = args[0] if args else Any
        item_schema = _schema_from_field(item_type)
        return {
            "type": "array",
            "items": item_schema,
        }

    if origin is dict:
        args = getattr(typ, "__args__", ())
        if len(args) >= 2:
            return {
                "type": "object",
                "additionalProperties": _schema_from_field(args[1]),
            }
        return {"type": "object"}

    return {"type": _get_json_type(typ)}


def _pydantic_to_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Convert a Pydantic model to JSON schema format for OpenAI function parameters."""
    properties: dict[str, Any] = {}
    required: list[str] = []

    # Get type hints including Union and Optional
    try:
        hints = get_type_hints(model)
    except Exception:
        # Fallback: use __annotations__ directly
        hints = getattr(model, "__annotations__", {})

    # Get fields from model
    for field_name, field in model.model_fields.items():
        # Get field type
        field_type = hints.get(field_name, field.annotation)

        # Check if field is required (no default)
        if field.is_required():
            required.append(field_name)

        # Build schema for this field
        schema_entry: dict[str, Any] = {"type": _get_json_type(field_type)}

        # Handle description from Field()
        if field.description:
            schema_entry["description"] = field.description

        # Handle default value
        if not field.is_required():
            if field.default is not None:
                schema_entry["default"] = field.default

        # Handle nested types (List, Dict, etc.)
        origin = get_origin(field_type)
        if origin is list:
            args = getattr(field_type, "__args__", ())
            if args:
                item_type = args[0]
                item_schema = _schema_from_field(item_type)
                schema_entry = {
                    "type": "array",
                    "items": item_schema,
                }
                if field.description:
                    schema_entry["description"] = field.description
                if not field.is_required():
                    if field.default is not None:
                        schema_entry["default"] = field.default
        elif origin is dict:
            args = getattr(field_type, "__args__", ())
            if len(args) >= 2:
                schema_entry = {
                    "type": "object",
                    "additionalProperties": _schema_from_field(args[1]),
                }
                if field.description:
                    schema_entry["description"] = field.description
                if not field.is_required():
                    if field.default is not None:
                        schema_entry["default"] = field.default
        elif _is_tuple_type(field_type):
            args = getattr(field_type, "__args__", ())
            items = [_schema_from_field(arg) for arg in args] if args else []
            schema_entry = {
                "type": "array",
                "items": items if items else {},
                "minItems": len(items) if args else 0,
                "maxItems": len(items) if args else 0,
            }
            if field.description:
                schema_entry["description"] = field.description

        properties[field_name] = schema_entry

    schema: dict[str, Any] = {
        "type": "object",
        "properties": properties,
    }

    if required:
        schema["required"] = required

    return schema


def tool_to_function(tool_name: str, schema_in: type[BaseModel]) -> dict[str, Any]:
    """Convert a Pydantic input schema to OpenAI function format.

    Args:
        tool_name: The name of the tool/function.
        schema_in: Pydantic BaseModel input schema.

    Returns:
        OpenAI function format dict:
        {
            "type": "function",
            "function": {
                "name": tool_name,
                "description": "...",
                "parameters": {...}
            }
        }
    """
    # Get description from model or class docstring
    description = getattr(schema_in, "__doc__", None) or ""
    if description:
        description = description.strip().split("\n")[0]

    parameters = _pydantic_to_json_schema(schema_in)

    return {
        "type": "function",
        "function": {
            "name": tool_name,
            "description": description,
            "parameters": parameters,
        },
    }


def function_to_tool_call(function_call: dict) -> tuple[str, dict[str, Any]]:
    """Parse an OpenAI function_call response to (tool_name, args).

    Args:
        function_call: OpenAI function call dict with "name" and "arguments" keys.
            arguments can be a JSON string or already-parsed dict.

    Returns:
        Tuple of (tool_name, parsed_arguments_dict)

    Raises:
        ValueError: If arguments cannot be parsed as JSON.
    """
    name = function_call.get("name", "")

    raw_args = function_call.get("arguments", "{}")

    # Parse arguments if it's a JSON string
    if isinstance(raw_args, str):
        try:
            args = json.loads(raw_args)
        except json.JSONDecodeError as e:
            raise ValueError(f"Failed to parse function arguments: {e}") from e
    else:
        args = raw_args

    return name, args


def get_all_functions(registry: ToolRegistry) -> list[dict[str, Any]]:
    """Get all registered tools as OpenAI function format.

    Args:
        registry: ToolRegistry with registered tools.

    Returns:
        List of OpenAI function format dicts for all tools.
    """
    functions = []
    for tool_name in registry.list_tools():
        tool = registry.get_tool(tool_name)
        schema_in = tool["schema_in"]
        func_dict = tool_to_function(tool_name, schema_in)
        functions.append(func_dict)
    return functions
