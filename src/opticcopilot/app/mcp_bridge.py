"""Bridge OpticCopilot's tool registry into an in-process MCP server.

Every tool in ``opticcopilot.tools.registry`` is exposed to the agent with its
pydantic input schema. ZOS-API work runs on one dedicated thread because the
pythonnet/.NET connection is created and used with thread affinity.

Two app-level tools are added on top:
- ``ask_user``: interactive question relayed to the terminal TUI.
- ``search_zebase``: keyword search over the ZEBASE starting-point library.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from claude_agent_sdk import create_sdk_mcp_server, tool
from claude_agent_sdk.types import McpSdkServerConfig

from opticcopilot.tools.registry import ToolRegistry, register_all
from opticcopilot.tools.zemax_native import NATIVE_WRITE_TOOLS

SERVER_NAME = "optic"

# 写操作工具：会修改 Zemax 系统/文件，必须经用户确认门禁（agent.py can_use_tool）。
# 这是硬约束——即使系统提示失效，AI 也无法绕过用户直接写入。
WRITE_TOOLS = {
    "create_lens_system",
    "apply_first_order_prescription",
    "save_lens_file",
    "build_merit_function",
    "optimize_lens",
    "restore_snapshot",
    "zosapi_set",
    "zosapi_call",
} | set(NATIVE_WRITE_TOOLS)

# Single worker thread: all ZOS-API calls share the pythonnet connection,
# which must stay on the thread that created it.
_ZEMAX_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="zemax")

AskUserFn = Callable[[dict[str, Any]], Awaitable[str]]


def _text_result(payload: Any, *, is_error: bool = False) -> dict[str, Any]:
    if not isinstance(payload, str):
        payload = json.dumps(payload, ensure_ascii=False, indent=2, default=str)
    result: dict[str, Any] = {"content": [{"type": "text", "text": payload}]}
    if is_error:
        result["is_error"] = True
    return result


def _bridge_registry_tool(registry: ToolRegistry, name: str) -> Any:
    meta = registry.get_tool(name)
    doc = (meta["func"].__doc__ or name).strip().splitlines()[0]
    schema = meta["schema_in"].model_json_schema()

    @tool(name, doc, schema)
    async def handler(args: dict[str, Any]) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        try:
            result = await loop.run_in_executor(
                _ZEMAX_EXECUTOR, lambda: registry.call(name, **args)
            )
        except Exception as exc:  # noqa: BLE001 — agent must see the real failure
            return _text_result(f"{type(exc).__name__}: {exc}", is_error=True)
        dumped = result.model_dump()
        return _text_result(dumped, is_error=not result.success)

    return handler


_ASK_USER_SCHEMA = {
    "type": "object",
    "properties": {
        "question": {"type": "string", "description": "要问用户的问题"},
        "context": {
            "type": "string",
            "description": "问题背景、你的推荐方案与理由（会展示给用户）",
        },
        "options": {
            "type": "array",
            "description": "候选选项；用户可以选编号，也可以自由输入",
            "items": {
                "type": "object",
                "properties": {
                    "label": {"type": "string", "description": "选项简称"},
                    "description": {"type": "string", "description": "选项说明"},
                },
                "required": ["label"],
            },
        },
    },
    "required": ["question"],
}


def _make_ask_user(ask_user: AskUserFn) -> Any:
    @tool(
        "ask_user",
        "向用户发起交互提问并等待答复。用于流程中的确认（起始结构、评价函数、优化类型、"
        "变量选择…），也可在任何拿不准的时刻主动提问。给出选项时附上你的推荐与理由。",
        _ASK_USER_SCHEMA,
    )
    async def handler(args: dict[str, Any]) -> dict[str, Any]:
        answer = await ask_user(args)
        return _text_result({"answer": answer})

    return handler


_ZEBASE_SCHEMA = {
    "type": "object",
    "properties": {
        "keywords": {
            "type": "array",
            "items": {"type": "string"},
            "description": "英文关键词（匹配名称/分类/描述，如 double gauss / telephoto / eyepiece）",
        },
        "efl_min": {"type": "number", "description": "有效焦距下限 (mm)"},
        "efl_max": {"type": "number", "description": "有效焦距上限 (mm)"},
        "fno_min": {"type": "number", "description": "F 数下限"},
        "fno_max": {"type": "number", "description": "F 数上限（如要 ≤2.8 的快镜头填 2.8）"},
        "half_fov_min": {"type": "number", "description": "半视场角下限 (度)"},
        "half_fov_max": {"type": "number", "description": "半视场角上限 (度)"},
        "elements_min": {"type": "integer", "description": "玻璃元件数下限"},
        "elements_max": {"type": "integer", "description": "玻璃元件数上限"},
        "category": {
            "type": "string",
            "description": "分类：单字母前缀（A-Z）或分类名子串（如 microscope）",
        },
        "max_results": {"type": "integer", "description": "最多返回条数，默认 30"},
    },
}


def _make_search_zebase() -> Any:
    from opticcopilot.app.zebase_index import ZEBASE_DIR, load_index, search_entries

    @tool(
        "search_zebase",
        "检索 ZEBASE 起始结构库（518 个 .ZMX）：关键词 + 规格过滤"
        "（EFL/F 数/半视场/元件数均为真实光线追迹值）。至少给一个条件。"
        "返回的 file 可拼 ZEBASE 目录路径后用 open_lens_file 打开做真实分析。",
        _ZEBASE_SCHEMA,
    )
    async def handler(args: dict[str, Any]) -> dict[str, Any]:
        filters = {
            k: args.get(k)
            for k in (
                "keywords", "efl_min", "efl_max", "fno_min", "fno_max",
                "half_fov_min", "half_fov_max", "elements_min", "elements_max",
                "category",
            )
            if args.get(k) is not None
        }
        if not filters:
            return _text_result("至少提供一个检索条件（关键词或规格过滤）", is_error=True)
        limit = int(args.get("max_results") or 30)
        entries = await asyncio.to_thread(load_index)
        matches = search_entries(entries, **filters)
        results = [
            {**e, "file": str(ZEBASE_DIR / e["file"])} for e in matches[:limit]
        ]
        return _text_result({"total": len(matches), "results": results})

    return handler


def build_mcp_server(ask_user: AskUserFn) -> tuple[McpSdkServerConfig, list[str]]:
    """Build the in-process MCP server and return it with fully-qualified tool names."""
    registry = ToolRegistry()
    register_all(registry)

    tools = [_bridge_registry_tool(registry, name) for name in registry.list_tools()]
    tools.append(_make_ask_user(ask_user))
    tools.append(_make_search_zebase())

    server = create_sdk_mcp_server(SERVER_NAME, "1.0.0", tools)
    qualified = [f"mcp__{SERVER_NAME}__{t.name}" for t in tools]
    return server, qualified


def split_tool_names(qualified: list[str]) -> tuple[list[str], list[str]]:
    """把全限定工具名分成（只读自动放行, 写操作需确认）两组。"""
    read_only, writes = [], []
    for name in qualified:
        short = name.removeprefix(f"mcp__{SERVER_NAME}__")
        (writes if short in WRITE_TOOLS else read_only).append(name)
    return read_only, writes
