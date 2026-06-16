"""Application entry: WebUI（读写同步）+ TUI 主循环 + 会话管理。"""

from __future__ import annotations

import asyncio
import os
import sys
import webbrowser
from pathlib import Path

from rich.console import Console

from opticcopilot.app import webui
from opticcopilot.app.commands import handle_command
from opticcopilot.app.events import EventBus
from opticcopilot.app.inputs import EscWatcher, InputHub
from opticcopilot.app.langgraph_core import close_checkpointer
from opticcopilot.app.langgraph_session import LangGraphSession
from opticcopilot.app.provider_config import ProviderConfig, load_provider_config
from opticcopilot.app.provider_setup import run_provider_wizard
from opticcopilot.app.sessions import SessionStore
from opticcopilot.app.tui import TUI
from opticcopilot.app.zemax_status import get_zemax_status

REPO_ROOT = Path(__file__).resolve().parents[3]


def _emit_provider(bus: EventBus, provider: ProviderConfig) -> None:
    bus.emit("provider_status", text=provider.describe(), model=provider.model or "默认")


def _switch_session(bus: EventBus, store: SessionStore, tui: TUI, target_id: str) -> str | None:
    """切换到目标会话，返回其 sdk_session_id（用于 resume）。失败返回 None 且不切换。"""
    if not store.switch_to(target_id):
        tui.render_status("会话不存在")
        return None
    events = store.get_events(target_id)
    bus.replace_history(events)
    bus.emit("session_switched", events=events)
    bus.emit("sessions_list", sessions=store.list())
    titles = [s["title"] for s in store.list() if s["id"] == target_id]
    tui.render_status(
        f"已切换会话: {titles[0] if titles else target_id}"
        f"（{len(events)} 条历史事件，完整记录见 WebUI）"
    )
    return store.get_sdk_session_id(target_id)


def _new_session(bus: EventBus, store: SessionStore) -> None:
    store.create()
    bus.replace_history([])
    bus.emit("session_switched", events=[])
    bus.emit("sessions_list", sessions=store.list())


async def amain(reconfigure: bool = False) -> None:
    port = int(os.environ.get("OPTICCOPILOT_WEBUI_PORT", "8765"))
    url = f"http://127.0.0.1:{port}"

    bus = EventBus()
    console = Console()
    hub = InputHub()
    tui = TUI(console, bus, hub)
    store = SessionStore()
    bus.add_listener(store.append_event)  # 同步持久化到当前会话

    hub.start()
    provider = load_provider_config()
    if provider is None or reconfigure:
        provider = await run_provider_wizard(console, hub)
    webui_stop = asyncio.Event()
    webui_task = asyncio.create_task(webui.serve(
        bus, port=port, stop=webui_stop, hub=hub, store=store, zemax_status=get_zemax_status,
    ))
    await asyncio.sleep(0.3)  # let uvicorn bind before announcing
    tui.banner(url)
    tui.render_status(f"模型提供方: {provider.describe()}")
    _emit_provider(bus, provider)
    if os.environ.get("OPTICCOPILOT_OPEN_BROWSER", "1") != "0":
        webbrowser.open(url)

    store.create()
    bus.emit("sessions_list", sessions=store.list())
    resume: str | None = None

    try:
        exiting = False
        while not exiting:
            hub.statusline = ""  # 换会话后旧上下文用量已失效，待下一轮刷新
            # LangGraph 引擎用 ChatOpenAI 直连后端，无需 LiteLLM proxy
            session = LangGraphSession(
                tui, REPO_ROOT, provider, resume=resume,
                on_sdk_session=lambda sid: store.set_sdk_session_id(store.current_id, sid),
            )
            async with session:
                restart = False
                while not restart:
                    item = await tui.read_input()

                    if item["kind"] == "switch":
                        sdk_id = _switch_session(bus, store, tui, item["id"])
                        if sdk_id is not None or store.current_id == item["id"]:
                            resume = sdk_id
                            restart = True
                        continue

                    text = item["text"]
                    if text.lower() in {"exit", "quit"}:
                        exiting = True
                        break

                    if text.startswith("/"):
                        action = await handle_command(text, tui, session, provider, store)
                        if action == "exit":
                            exiting = True
                            break
                        if action == "provider":
                            provider = await run_provider_wizard(console, hub)
                            _emit_provider(bus, provider)
                            _new_session(bus, store)
                            resume = None
                            restart = True
                        elif action == "restart":
                            _new_session(bus, store)
                            tui.render_status("已开启新会话")
                            resume = None
                            restart = True
                        elif action == "resume_restart":
                            # 配置变更（如思考深度）需要新会话进程，经 resume 续接对话
                            resume = session.sdk_session_id
                            restart = True
                        elif action.startswith("switch:"):
                            sdk_id = _switch_session(bus, store, tui, action.split(":", 1)[1])
                            resume = sdk_id
                            restart = True
                        continue

                    bus.emit("user_text", text=text)
                    loop = asyncio.get_running_loop()

                    def _interrupt() -> None:
                        session.request_interrupt()
                        loop.call_soon_threadsafe(
                            tui.render_status, "⏹ 已发送中断（Esc），等 AI 停在安全点…"
                        )

                    with EscWatcher(hub, _interrupt):
                        await session.ask(text)
                    bus.emit("sessions_list", sessions=store.list())
    finally:
        webui_stop.set()
        await webui_task
        # aiosqlite checkpointer 的工作线程是非 daemon，不关连接退出会卡死
        await close_checkpointer()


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
