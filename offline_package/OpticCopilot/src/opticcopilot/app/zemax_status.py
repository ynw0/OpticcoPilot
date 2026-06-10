"""Zemax 连接状态查询（只读，不主动建立连接）。

状态检查跑在 mcp_bridge 的 Zemax 专用线程上，遵守 pythonnet 线程亲和。
"""

from __future__ import annotations

import asyncio
from typing import Any

from opticcopilot.app.mcp_bridge import _ZEMAX_EXECUTOR


def _collect() -> dict[str, Any]:
    from opticcopilot.zemax.compat import has_pythonnet, has_zemax
    from opticcopilot.zemax.connection import ZemaxConnection

    status: dict[str, Any] = {
        "pythonnet": has_pythonnet(),
        "zemax_installed": has_zemax(),
        "connected": False,
        "mode": None,
        "directory": None,
    }
    instance = ZemaxConnection._instance
    if instance is not None:
        try:
            status["connected"] = instance.is_connected
            status["mode"] = instance.connection_mode
            status["directory"] = instance.zemax_directory
        except Exception as exc:  # noqa: BLE001 — 状态查询失败也要如实展示
            status["error"] = f"{type(exc).__name__}: {exc}"
    return status


async def get_zemax_status() -> dict[str, Any]:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_ZEMAX_EXECUTOR, _collect)


def format_zemax_status(status: dict[str, Any]) -> str:
    if not status.get("pythonnet"):
        return "Zemax: pythonnet 未安装"
    if not status.get("zemax_installed"):
        return "Zemax: 未检测到 OpticStudio 安装"
    if status.get("connected"):
        mode = status.get("mode") or "?"
        return f"Zemax: ✓ 已连接（{mode}）{status.get('directory') or ''}"
    if status.get("error"):
        return f"Zemax: 状态异常 {status['error']}"
    return "Zemax: 未连接（首次调用光学工具时自动连接）"
