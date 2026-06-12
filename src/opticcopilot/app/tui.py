"""Terminal UI — the primary interaction surface.

Renders the agent session with rich and collects all user input, including
answers to the agent's ``ask_user`` interactive questions. Every render also
mirrors to the event bus so the WebUI can display the same session.
"""

from __future__ import annotations

import json
from typing import Any

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.text import Text

from opticcopilot.app.events import EventBus

_MAX_INLINE = 600


def _shorten(text: str, limit: int = _MAX_INLINE) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit] + f" …(共 {len(text)} 字符)"


class TUI:
    def __init__(self, console: Console, bus: EventBus, hub: Any = None) -> None:
        self.console = console
        self.bus = bus
        self.hub = hub  # InputHub；统一接收 TUI/WebUI 两端输入

    def banner(self, webui_url: str) -> None:
        self.console.print(
            Panel.fit(
                "[bold cyan]OpticCopilot[/] — AI 光学设计副驾驶\n"
                f"WebUI: [link={webui_url}]{webui_url}[/link]（与本终端实时同步，浏览器中也可输入与切换会话）\n"
                "直接输入你的设计或分析需求即可。\n"
                "[bold]/help[/] 查看命令（/model 切模型、/provider 切提供方、/new 新对话），"
                "[bold]exit[/] 退出",
                border_style="cyan",
            )
        )
        self.bus.emit("session_start", text="会话开始")

    # ---- rendering (called by the agent session dispatcher) ----

    def render_assistant_text(self, text: str) -> None:
        self.console.print(Markdown(text))
        self.console.print()
        self.bus.emit("assistant_text", text=text)

    def render_thinking(self, text: str) -> None:
        self.console.print(Text(_shorten(text, 300), style="dim italic"))
        self.bus.emit("thinking", text=text)

    def render_tool_use(self, name: str, tool_input: dict[str, Any]) -> None:
        args = json.dumps(tool_input, ensure_ascii=False, default=str)
        self.console.print(Text(f"⚙ {name} {_shorten(args, 200)}", style="dim"))
        self.bus.emit("tool_use", name=name, input=tool_input)

    def render_tool_result(self, name: str, text: str, is_error: bool) -> None:
        mark, style = ("✗", "red") if is_error else ("✓", "dim green")
        self.console.print(Text(f"{mark} {name} {_shorten(text, 200)}", style=style))
        self.bus.emit("tool_result", name=name, text=text, is_error=is_error)

    def render_turn_end(
        self,
        duration_ms: int | None,
        cost_usd: float | None,
        context: dict[str, Any] | None = None,
    ) -> None:
        bits = []
        if duration_ms is not None:
            bits.append(f"{duration_ms / 1000:.1f}s")
        if cost_usd is not None:
            bits.append(f"${cost_usd:.4f}")
        ctx_payload: dict[str, Any] = {}
        if context and context.get("maxTokens"):
            total, cap = int(context["totalTokens"]), int(context["maxTokens"])
            pct = context.get("percentage", total / cap * 100)
            ctx_payload = {"context_tokens": total, "context_max": cap, "context_pct": pct}
            if self.hub is not None:  # 常驻在输入提示符下方的状态栏，而非回合结束行
                self.hub.statusline = f" 上下文 {total:,}/{cap:,} ({pct:.1f}%)"
        if bits:
            self.console.print(Text(f"— 本轮结束 ({' · '.join(bits)}) —", style="dim"), justify="center")
        self.bus.emit("turn_end", duration_ms=duration_ms, cost_usd=cost_usd, **ctx_payload)

    def render_status(self, text: str) -> None:
        self.console.print(Text(text, style="dim"))
        self.bus.emit("status", text=text)

    # ---- input（经 InputHub，TUI 与 WebUI 两端皆可输入）----

    async def read_input(self) -> dict[str, Any]:
        """读取下一条非空输入（text 或 switch）。"""
        while True:
            item = await self.hub.get_input("你> ")
            if item["kind"] == "text" and not item["text"]:
                continue  # 空回车
            break
        if item["kind"] == "text" and item.get("source") == "web":
            self.console.print(f"[dim]（来自 WebUI）[/]{item['text']}")
        elif item["kind"] == "switch":
            self.console.print("[dim]（WebUI 请求切换会话）[/]")
        return item

    async def ask_user(self, args: dict[str, Any]) -> str:
        """Handle the agent's ask_user tool: render the question, collect the answer."""
        question = str(args.get("question", "")).strip()
        context = str(args.get("context") or "").strip()
        options = args.get("options") or []

        body: list[Any] = []
        if context:
            body.append(Markdown(context))
        body.append(Markdown(f"**{question}**"))
        self.console.print(Panel(
            self._compose(body, options),
            title="🤔 AI 提问",
            border_style="yellow",
        ))
        self.bus.emit("question", question=question, context=context, options=options)

        prompt = "答复（编号或自由输入）> " if options else "答复> "
        while True:
            item = await self.hub.get_input(prompt, slash_complete=False)
            if item["kind"] != "text":
                self.console.print("[dim]请先回答当前问题，再切换会话[/]")
                continue
            if not item["text"]:
                continue  # 空回车
            if item.get("source") == "web":
                self.console.print(f"[dim]（来自 WebUI）[/]{item['text']}")
            answer = self._resolve_option(item["text"], options)
            self.bus.emit("answer", text=answer)
            return answer

    def _compose(self, body: list[Any], options: list[dict[str, Any]]) -> Any:
        from rich.console import Group

        parts = list(body)
        for i, opt in enumerate(options, 1):
            label = str(opt.get("label", ""))
            desc = str(opt.get("description") or "")
            line = Text(f"  {i}. ", style="yellow") + Text(label, style="bold")
            if desc:
                line += Text(f" — {desc}", style="dim")
            parts.append(line)
        if options:
            parts.append(Text("（输入编号选择，或直接输入自定义答复）", style="dim"))
        return Group(*parts)

    async def confirm_write(self, tool_name: str, tool_input: dict[str, Any]) -> str:
        """写操作确认门禁：展示工具与参数，等待用户决定（终端或 WebUI 皆可作答）。

        返回: "allow" | "allow_tool" | "allow_all" | "deny[:原因]"
        """
        args = json.dumps(tool_input, ensure_ascii=False, indent=2, default=str)
        self.console.print(Panel(
            Text(f"工具: {tool_name}\n参数:\n{_shorten(args, 1200)}"),
            title="⚠ 操作确认（将修改 Zemax/文件或执行命令）",
            border_style="red",
        ))
        self.bus.emit("permission_request", tool=tool_name, input=tool_input)
        prompt = "允许？[y=允许一次 / a=本会话总是允许该工具 / all=本会话全部放行 / n[ 原因]=拒绝]> "
        while True:
            item = await self.hub.get_input(prompt, slash_complete=False)
            if item["kind"] != "text" or not item["text"]:
                continue
            if item.get("source") == "web":
                self.console.print(f"[dim]（来自 WebUI）[/]{item['text']}")
            raw = item["text"].strip()
            lowered = raw.lower()
            decision = None
            if lowered in ("y", "yes", "允许"):
                decision = "allow"
            elif lowered in ("a", "always"):
                decision = "allow_tool"
            elif lowered == "all":
                decision = "allow_all"
            elif lowered.startswith("n") or raw.startswith("拒绝"):
                reason = raw[1:].lstrip(": ，,") if lowered.startswith("n") else raw[2:].lstrip(": ，,")
                decision = f"deny:{reason}" if reason else "deny"
            if decision is None:
                self.console.print("[dim]请输入 y / a / all / n[/]")
                continue
            self.bus.emit("permission_decision", tool=tool_name, decision=decision)
            return decision

    @staticmethod
    def _resolve_option(raw: str, options: list[dict[str, Any]]) -> str:
        if options and raw.isdigit():
            idx = int(raw)
            if 1 <= idx <= len(options):
                return str(options[idx - 1].get("label", raw))
        return raw
