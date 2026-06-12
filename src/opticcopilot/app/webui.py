"""WebUI：与 TUI 同步的读写界面。

浏览器经 WebSocket 实时接收事件流，也可以发送输入：
- {"type": "user_input", "text": ...}     等同在 TUI 输入（对话或回答 AI 提问）
- {"type": "switch_session", "id": ...}   切换会话（TUI 同步切换）
状态（会话列表 / Zemax / 提供方）由服务端经事件推送 + REST 查询。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Callable

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse

from opticcopilot.app.events import EventBus
from opticcopilot.app.inputs import InputHub
from opticcopilot.app.sessions import SessionStore

_STATIC_DIR = Path(__file__).parent / "static"


def create_app(
    bus: EventBus,
    hub: InputHub | None = None,
    store: SessionStore | None = None,
    zemax_status: Callable[[], Any] | None = None,
) -> FastAPI:
    app = FastAPI(title="OpticCopilot")

    @app.get("/")
    async def index() -> HTMLResponse:
        return HTMLResponse((_STATIC_DIR / "index.html").read_text(encoding="utf-8"))

    @app.get("/api/health")
    async def health() -> dict[str, object]:
        return {"ok": True, "events": len(bus.history)}

    @app.get("/api/sessions")
    async def sessions() -> JSONResponse:
        return JSONResponse(store.list() if store else [])

    @app.get("/api/zemax")
    async def zemax() -> JSONResponse:
        if zemax_status is None:
            return JSONResponse({})
        return JSONResponse(await zemax_status())

    @app.websocket("/ws")
    async def ws(websocket: WebSocket) -> None:
        await websocket.accept()
        queue = bus.subscribe()

        async def sender() -> None:
            await websocket.send_text(
                json.dumps({"type": "history", "events": bus.history}, ensure_ascii=False, default=str)
            )
            if store:
                await websocket.send_text(
                    json.dumps({"type": "sessions_list", "sessions": store.list()},
                               ensure_ascii=False, default=str)
                )
            while True:
                event = await queue.get()
                await websocket.send_text(json.dumps(event, ensure_ascii=False, default=str))

        send_task = asyncio.create_task(sender())
        try:
            while True:
                raw = await websocket.receive_text()
                if hub is None:
                    continue
                try:
                    message = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if message.get("type") == "user_input":
                    hub.push_text(str(message.get("text", "")), source="web")
                elif message.get("type") == "switch_session":
                    hub.push_switch(str(message.get("id", "")))
                elif message.get("type") == "delete_session" and store:
                    # 当前会话 delete() 拒绝；前端也不给当前会话画删除按钮
                    if store.delete(str(message.get("id", ""))):
                        bus.emit("sessions_list", sessions=store.list())
        except (WebSocketDisconnect, ConnectionError):
            pass
        finally:
            send_task.cancel()
            bus.unsubscribe(queue)

    return app


async def serve(
    bus: EventBus,
    host: str = "127.0.0.1",
    port: int = 8765,
    stop: asyncio.Event | None = None,
    hub: InputHub | None = None,
    store: SessionStore | None = None,
    zemax_status: Callable[[], Any] | None = None,
) -> None:
    """Run the web server; set ``stop`` to shut it down without cancellation noise."""
    config = uvicorn.Config(
        create_app(bus, hub, store, zemax_status),
        host=host, port=port, log_level="warning", lifespan="off",
    )
    server = uvicorn.Server(config)
    server.force_exit = True  # 退出必须干脆，不等连接排空
    if stop is None:
        await server.serve()
        return
    serve_task = asyncio.create_task(server.serve())
    await stop.wait()
    server.should_exit = True
    await serve_task
