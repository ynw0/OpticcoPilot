"""交互式模型/思考深度选择（/model）。

TTY 下用内嵌式方向键列表（光标行 ›，选完自动清除，对齐 Claude Code CLI 体验）；
管道/WebUI 退回编号选择。模型清单：
- claude 官方提供方：来自 SDK ``get_server_info()`` 的真实目录；
- 自定义/本地（LiteLLM）提供方：只显示你配置的模型（端点真实可用的才展示），
  不展示 Anthropic 目录名。
选完模型后自动检测该模型是否支持思考深度（effort）：支持则弹出第二级选择，
不支持直接结束。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from opticcopilot.app.agent import OpticSession
    from opticcopilot.app.provider_config import ProviderConfig
    from opticcopilot.app.tui import TUI

CUSTOM = "__custom__"

# choice 形态: (value, label, description)
Choice = tuple[str, str, str]


async def get_catalog(session: OpticSession) -> list[dict[str, Any]]:
    try:
        info = await session.client.get_server_info()
    except Exception:
        return []
    return list((info or {}).get("models") or [])


def _choices_for_provider(
    catalog: list[dict[str, Any]], provider: ProviderConfig
) -> list[Choice]:
    if provider.mode == "claude":
        choices: list[Choice] = [
            (str(m["value"]), str(m.get("displayName", m["value"])), str(m.get("description", "")))
            for m in catalog
            if m.get("value")
        ]
    else:
        # 自定义/本地端点：CLI 目录是 Anthropic 模型名，对这个端点没有意义；
        # 只展示用户配置过的真实模型。
        choices = []
        configured = provider.backend.get("model") if provider.backend else None
        if provider.model:
            choices.append((provider.model, provider.model, "当前配置的模型"))
        if configured and configured != provider.model:
            choices.append((str(configured), str(configured), "后端配置的模型"))
    choices.append((CUSTOM, "自定义输入模型名…", ""))
    return choices


async def pick_model_and_effort(
    tui: TUI, session: OpticSession, provider: ProviderConfig
) -> tuple[str, str] | None:
    """返回 (model_value, effort)；model_value="default" 表示端点默认，
    effort="" 表示不指定。取消返回 None。"""
    catalog = await get_catalog(session)
    choices = _choices_for_provider(catalog, provider)
    current = provider.model or "default"

    selected = await _select(tui, "选择模型", choices, current)
    if selected is None:
        return None
    if selected == CUSTOM:
        item = await tui.hub.get_input("模型名（留空取消）> ", slash_complete=False)
        if item["kind"] != "text" or not item["text"]:
            return None
        selected = item["text"]

    # 第二级：思考深度。仅当目录里能查到该模型且声明支持 effort 时弹出。
    entry = next((m for m in catalog if str(m.get("value")) == selected), None)
    effort = provider.effort
    if entry and entry.get("supportsEffort"):
        levels = [str(level) for level in entry.get("supportedEffortLevels") or []]
        effort_choices: list[Choice] = [("", "默认", "跟随端点默认深度")] + [
            (level, level, _EFFORT_HINTS.get(level, "")) for level in levels
        ]
        picked = await _select(
            tui,
            f"思考深度（{entry.get('displayName', selected)} 支持）",
            effort_choices,
            provider.effort or "",
        )
        if picked is None:
            return None
        effort = picked
    elif entry is not None:
        effort = ""  # 该模型不支持 effort，清掉旧设置

    return selected, effort


_EFFORT_HINTS = {
    "low": "最快，适合简单任务",
    "medium": "均衡",
    "high": "默认推荐，复杂任务",
    "xhigh": "编码/智能体任务最佳",
    "max": "不计成本求最优",
}


async def _select(tui: TUI, title: str, choices: list[Choice], current: str) -> str | None:
    if tui.hub is not None and tui.hub.is_tty:
        return await _inline_select(title, choices, current)
    return await _numbered_select(tui, title, choices, current)


async def _inline_select(title: str, choices: list[Choice], current: str) -> str | None:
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


async def _numbered_select(
    tui: TUI, title: str, choices: list[Choice], current: str
) -> str | None:
    lines = [title]
    for i, (value, label, desc) in enumerate(choices, 1):
        mark = "→" if value == current else " "
        suffix = f" — {desc}" if desc else ""
        lines.append(f"{mark} {i}. {label}{suffix}")
    lines.append("输入编号选择，留空取消")
    tui.render_status("\n".join(lines))
    item = await tui.hub.get_input("选择> ", slash_complete=False)
    if item["kind"] != "text" or not item["text"]:
        return None
    raw = item["text"].strip()
    if raw.isdigit() and 1 <= int(raw) <= len(choices):
        return choices[int(raw) - 1][0]
    return raw  # 直接输入了值
