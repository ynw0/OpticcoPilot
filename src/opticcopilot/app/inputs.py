"""统一输入总线：TUI 终端输入与 WebUI WebSocket 输入汇入同一队列。

终端为 TTY 时使用 prompt_toolkit：输入 ``/`` 实时弹出命令补全菜单
（对齐 Claude Code CLI 的体验），并带上下键历史。
stdin 是管道时（自动化测试）退回后台线程逐行读取。
两种模式下 WebUI 输入都可随时插入，并与终端输入公平竞争同一队列。
"""

from __future__ import annotations

import asyncio
import contextlib
import sys
import threading
from typing import Any

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.history import InMemoryHistory
from prompt_toolkit.patch_stdout import patch_stdout

SLASH_COMMANDS = {
    "/help": "显示帮助",
    "/model": "选择模型（↑↓ 列表）或 /model <名称> 直接切换",
    "/provider": "重新配置模型提供方",
    "/new": "开新会话",
    "/sessions": "切换会话（↑↓ 列表）或 /sessions <编号>",
    "/delete": "删除历史会话（↑↓ 列表）或 /delete <编号>",
    "/mcp": "MCP 服务器状态",
    "/zemax": "Zemax 连接状态",
    "/status": "上下文用量 / Zemax / 花费",
    "/compact": "压缩对话历史保留摘要（可附自定义指示）",
    "/context": "上下文构成明细",
    "/cost": "订阅/接口用量与费用",
    "/files": "上下文中的文件列表",
    "/exit": "退出",
}


class SlashCompleter(Completer):
    """仅当整行以 / 开头且还在敲第一个词时补全命令。"""

    def get_completions(self, document: Any, complete_event: Any) -> Any:
        text = document.text_before_cursor
        if not text.startswith("/") or " " in text:
            return
        for command, description in SLASH_COMMANDS.items():
            if command.startswith(text):
                yield Completion(
                    command,
                    start_position=-len(text),
                    display=command,
                    display_meta=description,
                )


class InputHub:
    def __init__(self) -> None:
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._pending: list[dict[str, Any]] = []  # 竞争双赢时暂存未消费的一条
        self._loop: asyncio.AbstractEventLoop | None = None
        self._tty = sys.stdin.isatty()
        self._pt_session: PromptSession | None = None
        self._completer = SlashCompleter()
        # 提示符激活时 Esc 监听器必须停手，否则会偷走用户正在输入的按键
        self.prompt_active = False
        # 常驻状态栏文本（上下文用量等），提示符激活时钉在终端底部
        self.statusline = ""

    @property
    def is_tty(self) -> bool:
        return self._tty

    def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        if self._tty:
            self._pt_session = PromptSession(history=InMemoryHistory())
        else:
            thread = threading.Thread(target=self._stdin_loop, daemon=True, name="stdin-reader")
            thread.start()

    # ---- 管道模式：后台线程逐行读 stdin ----

    def _stdin_loop(self) -> None:
        assert self._loop is not None
        while True:
            try:
                line = sys.stdin.readline()
            except (EOFError, ValueError):
                line = ""
            if line == "":  # EOF
                self._loop.call_soon_threadsafe(
                    self._queue.put_nowait, {"kind": "text", "text": "exit", "source": "tui"}
                )
                return
            # 空行也要传递：配置向导用"直接回车"表示采用默认值
            self._loop.call_soon_threadsafe(
                self._queue.put_nowait, {"kind": "text", "text": line.strip(), "source": "tui"}
            )

    # ---- WebUI 生产者 ----

    def push_text(self, text: str, source: str = "web") -> None:
        text = text.strip()
        if text:
            self._queue.put_nowait({"kind": "text", "text": text, "source": source})

    def push_switch(self, session_id: str) -> None:
        self._queue.put_nowait({"kind": "switch", "id": session_id})

    # ---- 消费者 ----

    async def get_input(self, prompt: str = "你> ", slash_complete: bool = True) -> dict[str, Any]:
        """读取下一条输入。TTY 模式下显示带补全的提示符，并与 WebUI 输入竞争。"""
        if self._pending:
            return self._pending.pop(0)
        if not self._tty:
            return await self._queue.get()

        prompt_task = asyncio.create_task(self._prompt_once(prompt, slash_complete))
        queue_task = asyncio.create_task(self._queue.get())
        done, pending = await asyncio.wait(
            {prompt_task, queue_task}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, EOFError, KeyboardInterrupt):
                leftover = await task
                if leftover is not None:  # 取消前已完成，暂存避免丢失
                    self._pending.append(
                        leftover if isinstance(leftover, dict)
                        else {"kind": "text", "text": str(leftover).strip(), "source": "tui"}
                    )
        if queue_task in done:
            return queue_task.result()
        return prompt_task.result()

    async def _prompt_once(self, prompt: str, slash_complete: bool) -> dict[str, Any]:
        assert self._pt_session is not None
        self.prompt_active = True
        try:
            with patch_stdout():
                text = await self._pt_session.prompt_async(
                    prompt,
                    completer=self._completer if slash_complete else None,
                    complete_while_typing=True,
                    bottom_toolbar=(lambda: self.statusline) if self.statusline else None,
                )
        except (EOFError, KeyboardInterrupt):
            return {"kind": "text", "text": "exit", "source": "tui"}
        finally:
            self.prompt_active = False
        return {"kind": "text", "text": text.strip(), "source": "tui"}


class EscWatcher:
    """Agent 回合执行期间监听 Esc 键以中断本轮（仅 TTY/Windows 控制台）。

    提示符激活（hub.prompt_active）时不读键；回合内其他按键会被消耗，
    属已知取舍——回合期间本就没有输入消费方。
    """

    def __init__(self, hub: InputHub, on_esc: Any) -> None:
        self._hub = hub
        self._on_esc = on_esc  # 无参回调（在事件循环线程外调用，需自行线程安全）
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def __enter__(self) -> EscWatcher:
        if not self._hub.is_tty:
            return self
        self._stop.clear()
        self._thread = threading.Thread(target=self._watch, daemon=True, name="esc-watcher")
        self._thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self._stop.set()

    def _watch(self) -> None:
        try:
            import msvcrt
        except ImportError:
            return
        import time as _time

        fired = False
        while not self._stop.is_set():
            if self._hub.prompt_active:
                _time.sleep(0.1)
                continue
            if msvcrt.kbhit():
                ch = msvcrt.getwch()
                if ch == "\x1b" and not fired:
                    fired = True
                    self._on_esc()
            else:
                _time.sleep(0.05)
