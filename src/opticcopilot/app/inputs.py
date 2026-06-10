"""统一输入总线：TUI 标准输入与 WebUI WebSocket 输入汇入同一队列。

主循环和 ask_user 都从这里取输入，因此用户在终端或浏览器任一端
都可以发消息、回答 AI 的提问、切换会话。
"""

from __future__ import annotations

import asyncio
import sys
import threading
from typing import Any


class InputHub:
    def __init__(self) -> None:
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._loop: asyncio.AbstractEventLoop | None = None

    def start(self) -> None:
        """绑定事件循环并启动 stdin 读取线程。"""
        self._loop = asyncio.get_running_loop()
        thread = threading.Thread(target=self._stdin_loop, daemon=True, name="stdin-reader")
        thread.start()

    def _stdin_loop(self) -> None:
        assert self._loop is not None
        while True:
            try:
                line = sys.stdin.readline()
            except (EOFError, ValueError):
                line = ""
            if line == "":  # EOF（管道输入结束等）
                self._loop.call_soon_threadsafe(self._put, {"kind": "text", "text": "exit", "source": "tui"})
                return
            # 空行也要传递：配置向导用"直接回车"表示采用默认值
            self._loop.call_soon_threadsafe(
                self._put, {"kind": "text", "text": line.strip(), "source": "tui"}
            )

    def _put(self, item: dict[str, Any]) -> None:
        self._queue.put_nowait(item)

    # ---- 线程安全的生产者接口（WebUI 在事件循环内调用，直接 put）----

    def push_text(self, text: str, source: str = "web") -> None:
        text = text.strip()
        if text:
            self._queue.put_nowait({"kind": "text", "text": text, "source": source})

    def push_switch(self, session_id: str) -> None:
        self._queue.put_nowait({"kind": "switch", "id": session_id})

    async def get(self) -> dict[str, Any]:
        return await self._queue.get()
