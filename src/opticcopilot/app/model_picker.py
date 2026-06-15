"""内嵌式方向键选择器（/model、/sessions、/delete 共用）。

TTY 下用方向键列表：› 光标行、加粗选中项、灰色说明，Esc 取消，完成后自动清除
（对齐 Claude Code CLI 体验）。管道/WebUI 退回编号选择由调用方负责。
"""

from __future__ import annotations

from typing import Any

CUSTOM = "__custom__"

# choice 形态: (value, label, description)
Choice = tuple[str, str, str]


async def inline_select(title: str, choices: list[Choice], current: str) -> str | None:
    """内嵌式方向键选择：› 光标、加粗选中项、灰色说明，Esc 取消，完成后自动清除。"""
    from prompt_toolkit.application import Application
    from prompt_toolkit.formatted_text import FormattedText
    from prompt_toolkit.key_binding import KeyBindings
    from prompt_toolkit.layout import HSplit, Layout, Window
    from prompt_toolkit.layout.controls import FormattedTextControl
    from prompt_toolkit.styles import Style

    index = next((i for i, (value, _, _) in enumerate(choices) if value == current), 0)
    state = {"index": index}

    def fragments() -> FormattedText:
        lines: list[tuple[str, str]] = [("class:title", f" {title} "), ("", "\n")]
        for i, (value, label, desc) in enumerate(choices):
            selected = i == state["index"]
            cursor = " › " if selected else "   "
            mark = " ●" if value == current and value != CUSTOM else ""
            lines.append(("class:cursor" if selected else "", cursor))
            lines.append(("class:selected" if selected else "class:label", label + mark))
            if desc:
                lines.append(("class:desc", f"  {desc}"))
            lines.append(("", "\n"))
        lines.append(("class:hint", " ↑↓ 选择 · Enter 确认 · Esc 取消"))
        return FormattedText(lines)

    kb = KeyBindings()

    @kb.add("up")
    def _up(event: Any) -> None:
        state["index"] = (state["index"] - 1) % len(choices)

    @kb.add("down")
    def _down(event: Any) -> None:
        state["index"] = (state["index"] + 1) % len(choices)

    @kb.add("enter")
    def _enter(event: Any) -> None:
        event.app.exit(result=choices[state["index"]][0])

    @kb.add("escape", eager=True)
    @kb.add("c-c")
    def _cancel(event: Any) -> None:
        event.app.exit(result=None)

    app: Application[str | None] = Application(
        layout=Layout(
            HSplit([Window(FormattedTextControl(fragments, focusable=True),
                           height=len(choices) + 2, always_hide_cursor=True)])
        ),
        key_bindings=kb,
        full_screen=False,
        erase_when_done=True,
        mouse_support=False,
        style=Style.from_dict({
            "title": "bold reverse",
            "cursor": "ansicyan bold",
            "selected": "ansicyan bold",
            "label": "",
            "desc": "ansibrightblack",
            "hint": "ansibrightblack italic",
        }),
    )
    return await app.run_async()
