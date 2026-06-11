"""交互式模型选择（/model）。

TTY 下用方向键列表（对齐 Claude Code CLI 的 /model 体验）；
stdin 是管道或列表不可用时退回编号选择（终端/WebUI 皆可作答）。
模型清单来自 SDK ``get_server_info()`` 的真实数据，不硬编码。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from opticcopilot.app.agent import OpticSession
    from opticcopilot.app.tui import TUI

CUSTOM = "__custom__"


async def get_available_models(session: OpticSession) -> list[dict[str, Any]]:
    try:
        info = await session.client.get_server_info()
    except Exception:
        return []
    return list((info or {}).get("models") or [])


async def pick_model(tui: TUI, session: OpticSession, current: str) -> str | None:
    """让用户选择模型。返回所选 value（"default" 表示端点默认），取消返回 None。"""
    models = await get_available_models(session)
    choices: list[tuple[str, str]] = [
        (
            str(m["value"]),
            f"{m.get('displayName', m['value'])} — {m.get('description', '')}".strip(" —"),
        )
        for m in models
        if m.get("value")
    ]
    choices.append((CUSTOM, "自定义输入模型名…"))

    current_value = current or "default"
    if tui.hub is not None and tui.hub.is_tty:
        selected = await _arrow_pick(choices, current_value)
    else:
        selected = await _numbered_pick(tui, choices, current_value)

    if selected == CUSTOM:
        item = await tui.hub.get_input("模型名（留空取消）> ", slash_complete=False)
        if item["kind"] != "text" or not item["text"]:
            return None
        return item["text"]
    return selected


async def _arrow_pick(choices: list[tuple[str, str]], current: str) -> str | None:
    from prompt_toolkit.shortcuts import radiolist_dialog

    default = current if any(value == current for value, _ in choices) else None
    return await radiolist_dialog(
        title="选择模型",
        text=f"当前: {current}（↑↓ 选择，Enter 确认，Esc 取消）",
        values=choices,
        default=default,
    ).run_async()


async def _numbered_pick(
    tui: TUI, choices: list[tuple[str, str]], current: str
) -> str | None:
    lines = []
    for i, (value, label) in enumerate(choices, 1):
        mark = "→" if value == current else " "
        lines.append(f"{mark} {i}. {label}")
    lines.append("输入编号选择，留空取消")
    tui.render_status("\n".join(lines))
    item = await tui.hub.get_input("选择模型> ", slash_complete=False)
    if item["kind"] != "text" or not item["text"]:
        return None
    raw = item["text"].strip()
    if raw.isdigit() and 1 <= int(raw) <= len(choices):
        return choices[int(raw) - 1][0]
    return raw  # 直接输入了模型名
