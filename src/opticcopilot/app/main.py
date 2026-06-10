"""Application entry: start the WebUI mirror, then run the TUI session loop."""

from __future__ import annotations

import asyncio
import os
import sys
import webbrowser
from pathlib import Path

from rich.console import Console

from opticcopilot.app.agent import OpticSession
from opticcopilot.app.commands import handle_command
from opticcopilot.app.events import EventBus
from opticcopilot.app.provider_config import load_provider_config
from opticcopilot.app.provider_setup import run_provider_wizard
from opticcopilot.app.tui import TUI
from opticcopilot.app import webui

REPO_ROOT = Path(__file__).resolve().parents[3]


async def amain(reconfigure: bool = False) -> None:
    port = int(os.environ.get("OPTICCOPILOT_WEBUI_PORT", "8765"))
    url = f"http://127.0.0.1:{port}"

    bus = EventBus()
    console = Console()
    tui = TUI(console, bus)

    # 首次启动（或 --reconfigure）：配置模型提供方
    provider = load_provider_config()
    if provider is None or reconfigure:
        provider = await run_provider_wizard(console)

    webui_stop = asyncio.Event()
    webui_task = asyncio.create_task(webui.serve(bus, port=port, stop=webui_stop))
    await asyncio.sleep(0.3)  # let uvicorn bind before announcing
    tui.banner(url)
    tui.render_status(f"模型提供方: {provider.describe()}")
    if os.environ.get("OPTICCOPILOT_OPEN_BROWSER", "1") != "0":
        webbrowser.open(url)

    try:
        exiting = False
        while not exiting:
            async with OpticSession(tui, REPO_ROOT, provider) as session:
                restart = False
                while not restart:
                    user_input = await tui.read_user_input()
                    if user_input.lower() in {"exit", "quit"}:
                        exiting = True
                        break
                    if user_input.startswith("/"):
                        action = await handle_command(user_input, tui, session, provider)
                        if action == "exit":
                            exiting = True
                            break
                        if action == "provider":
                            provider = await run_provider_wizard(console)
                            restart = True
                        elif action == "restart":
                            tui.render_status("已开启新对话")
                            restart = True
                        continue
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
    reconfigure = "--reconfigure" in sys.argv
    try:
        asyncio.run(amain(reconfigure=reconfigure))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    run()
