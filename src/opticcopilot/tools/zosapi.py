"""Tool wrappers for generic ZOS-API bridge access."""

from __future__ import annotations

from typing import Any

from opticcopilot.tools.schemas import (
    ToolResult,
    ZOSAPICallInput,
    ZOSAPICallOutput,
    ZOSAPIGetInput,
    ZOSAPIGetOutput,
    ZOSAPIInventoryInput,
    ZOSAPIInventoryOutput,
    ZOSAPISetInput,
    ZOSAPISetOutput,
    ZOSAPITypeInput,
    ZOSAPITypeOutput,
)
from opticcopilot.zemax.zosapi_bridge import (
    call_zosapi_method,
    describe_zosapi_type,
    get_zosapi_value,
    list_zosapi_inventory,
    set_zosapi_value,
)


def zosapi_inventory(**kwargs: Any) -> ToolResult:
    inp = ZOSAPIInventoryInput(**kwargs)
    data = list_zosapi_inventory(
        namespace_prefix=inp.namespace_prefix,
        kind=inp.kind,
        limit=inp.limit,
    )
    return ToolResult.ok(ZOSAPIInventoryOutput(**data).model_dump())


def zosapi_type(**kwargs: Any) -> ToolResult:
    inp = ZOSAPITypeInput(**kwargs)
    return ToolResult.ok(ZOSAPITypeOutput(**describe_zosapi_type(inp.type_name)).model_dump())


def zosapi_get(**kwargs: Any) -> ToolResult:
    inp = ZOSAPIGetInput(**kwargs)
    return ToolResult.ok(ZOSAPIGetOutput(**get_zosapi_value(inp.path)).model_dump())


def zosapi_set(**kwargs: Any) -> ToolResult:
    inp = ZOSAPISetInput(**kwargs)
    return ToolResult.ok(ZOSAPISetOutput(**set_zosapi_value(inp.path, inp.value)).model_dump())


def zosapi_call(**kwargs: Any) -> ToolResult:
    inp = ZOSAPICallInput(**kwargs)
    return ToolResult.ok(
        ZOSAPICallOutput(**call_zosapi_method(inp.path, inp.method, inp.args)).model_dump()
    )
