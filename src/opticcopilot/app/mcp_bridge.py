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
from pathlib import Path
from typing import Any

from claude_agent_sdk import create_sdk_mcp_server, tool
from claude_agent_sdk.types import McpSdkServerConfig

from opticcopilot.tools.registry import ToolRegistry, register_all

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
}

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
            "description": "英文关键词列表（ZMX 文件头部的 NAME/NOTE 为英文，需用英文词检索）",
        },
        "max_results": {"type": "integer", "description": "最多返回条数，默认 30"},
    },
    "required": ["keywords"],
}


def _zebase_dir() -> Path:
    return Path(__file__).resolve().parents[3] / "ZEBASE"


_zebase_index: list[dict[str, str]] | None = None


def _load_zebase_index() -> list[dict[str, str]]:
    """Read NAME/NOTE header lines of every ZEBASE .ZMX once and cache them."""
    global _zebase_index
    if _zebase_index is None:
        index = []
        for path in sorted(_zebase_dir().glob("*.[zZ][mM][xX]")):
            raw = path.read_bytes()[:2048]
            head = raw.decode("utf-16" if b"\x00" in raw[:4] else "latin-1", errors="ignore")
            lines = [ln.strip() for ln in head.splitlines()]
            name = next((ln[5:] for ln in lines if ln.startswith("NAME ")), "")
            notes = " ".join(ln[7:] for ln in lines if ln.startswith("NOTE ") and len(ln) > 7)
            index.append({"file": str(path), "name": name, "notes": notes})
        _zebase_index = index
    return _zebase_index


def _make_search_zebase() -> Any:
    @tool(
        "search_zebase",
        "按关键词检索 ZEBASE 起始结构库（518 个 .ZMX）的 NAME/NOTE 头部，"
        "返回候选文件路径。候选可用 open_lens_file 打开做真实分析。",
        _ZEBASE_SCHEMA,
    )
    async def handler(args: dict[str, Any]) -> dict[str, Any]:
        keywords = [str(k).lower() for k in args.get("keywords", []) if str(k).strip()]
        if not keywords:
            return _text_result("keywords 不能为空", is_error=True)
        limit = int(args.get("max_results") or 30)
        index = await asyncio.to_thread(_load_zebase_index)
        matches = [
            entry
            for entry in index
            if all(k in (entry["name"] + " " + entry["notes"]).lower() for k in keywords)
        ]
        return _text_result({"total": len(matches), "results": matches[:limit]})

    return handler


_ZEMAX_CONNECT_SCHEMA = {
    "type": "object",
    "properties": {
        "mode": {
            "type": "string",
            "enum": ["standalone", "interactive"],
            "description": "standalone=后台启动新实例；interactive=连接已在 GUI 开启 "
                           "Interactive Extension 的 OpticStudio。缺省用配置文件设置。",
        },
    },
}


def _make_zemax_connect() -> Any:
    @tool(
        "zemax_connect",
        "建立与 Zemax OpticStudio 的 ZOS-API 连接。其余光学工具都需要先连接；"
        "未连接时先调用本工具（用户 GUI 已开 Interactive Extension 时用 interactive 模式）。",
        _ZEMAX_CONNECT_SCHEMA,
    )
    async def handler(args: dict[str, Any]) -> dict[str, Any]:
        def _connect() -> dict[str, Any]:
            from opticcopilot.config.settings import get_settings
            from opticcopilot.zemax.connection import ZemaxConnection

            mode = args.get("mode") or get_settings().zemax.mode
            conn = ZemaxConnection()
            conn.connect(mode)
            return {
                "connected": conn.is_connected,
                "mode": conn.connection_mode,
                "zemax_directory": conn.zemax_directory,
            }

        loop = asyncio.get_running_loop()
        try:
            result = await loop.run_in_executor(_ZEMAX_EXECUTOR, _connect)
        except Exception as exc:  # noqa: BLE001
            return _text_result(f"{type(exc).__name__}: {exc}", is_error=True)
        return _text_result(result)

    return handler


def build_mcp_server(ask_user: AskUserFn) -> tuple[McpSdkServerConfig, list[str]]:
    """Build the in-process MCP server and return it with fully-qualified tool names."""
    registry = ToolRegistry()
    register_all(registry)

    tools = [_bridge_registry_tool(registry, name) for name in registry.list_tools()]
    tools.append(_make_ask_user(ask_user))
    tools.append(_make_search_zebase())
    tools.append(_make_zemax_connect())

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
