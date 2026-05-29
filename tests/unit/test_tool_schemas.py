"""Tests for tool schemas."""

from __future__ import annotations

import pytest

from opticcopilot.tools.schemas import (
    CreateLensSystemInput,
    CreateLensSystemOutput,
    ToolResult,
    ToolError,
)


def test_create_lens_system_input() -> None:
    inp = CreateLensSystemInput(
        name="test",
        focal_length=50.0,
        f_number=4.0,
        fov=40.0,
        wavelengths=[0.587],
        fields=[(0, 0, 1)],
        aperture={"type": "EPD", "value": 10},
    )
    assert inp.name == "test"
    assert inp.focal_length == 50.0


def test_create_lens_system_output() -> None:
    out = CreateLensSystemOutput(
        system_id="sys_1",
        prescription={},
        success=True,
    )
    assert out.system_id == "sys_1"
    assert out.success is True


def test_tool_result_ok() -> None:
    result = ToolResult.ok({"name": "test"})
    assert result.success is True
    assert result.data == {"name": "test"}
    assert result.error is None


def test_tool_result_fail() -> None:
    error = ToolError(tool_name="t", message="err")
    result = ToolResult.fail(error)
    assert result.success is False
    assert result.error is not None
    assert result.error["message"] == "err"


def test_extra_forbidden() -> None:
    with pytest.raises(Exception):
        CreateLensSystemInput(
            name="test",
            focal_length=50,
            f_number=4,
            fov=40,
            wavelengths=[0.5],
            fields=[(0, 0, 1)],
            aperture={},
            unknown_field=42,
        )
