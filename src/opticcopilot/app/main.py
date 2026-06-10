"""Application entry: start the WebUI mirror, then run the TUI session loop."""

from __future__ import annotations

import asyncio
import os
import sys
import webbrowser
from pathlib import Path

from rich.console import Console

from opticcopilot.app.agent import OpticSession
from opticcopilot.app.events import EventBus
from opticcopilot.app.tui import TUI
from opticcopilot.app import webui

REPO_ROOT = Path(__file__).resolve().parents[3]


async def amain() -> None:
    port = int(os.environ.get("OPTICCOPILOT_WEBUI_PORT", "8765"))
    url = f"http://127.0.0.1:{port}"

    bus = EventBus()
    console = Console()
    tui = TUI(console, bus)

    webui_stop = asyncio.Event()
    webui_task = asyncio.create_task(webui.serve(bus, port=port, stop=webui_stop))
    await asyncio.sleep(0.3)  # let uvicorn bind before announcing
    tui.banner(url)
    if os.environ.get("OPTICCOPILOT_OPEN_BROWSER", "1") != "0":
        webbrowser.open(url)

    try:
        async with OpticSession(tui, REPO_ROOT) as session:
            while True:
                user_input = await tui.read_user_input()
                if user_input.lower() in {"exit", "quit", "/exit", "/quit"}:
                    break
                tui.bus.emit("user_text", text=user_input)
                await session.ask(user_input)
    finally:
        webui_stop.set()
        await webui_task


def run() -> None:
    # Windows 控制台常默认 GBK；强制 UTF-8 避免中文/符号输出失败
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        asyncio.run(amain())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    run()
