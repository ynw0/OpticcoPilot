"""Tests for tool result types."""

from __future__ import annotations

import pytest

from opticcopilot.tools.schemas import ToolResult, ToolError


def test_ok_pattern() -> None:
    r = ToolResult.ok({"value": 42})
    assert r.success is True
    assert r.data == {"value": 42}
    assert r.error is None


def test_fail_pattern() -> None:
    err = ToolError(tool_name="t", message="fail")
    r = ToolResult.fail(err)
    assert r.success is False
    assert r.error is not None
    assert r.error["tool_name"] == "t"


def test_validation_success_requires_data() -> None:
    with pytest.raises(Exception):
        ToolResult(success=True, data=None, error=None)


def test_validation_fail_requires_error() -> None:
    with pytest.raises(Exception):
        ToolResult(success=False, data=None, error=None)
