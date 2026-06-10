"""Read-only WebUI mirror.

Serves a single page that connects over WebSocket, replays event history and
renders the live session. All interaction happens in the terminal TUI; the
browser never sends input back.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse

from opticcopilot.app.events import EventBus

_STATIC_DIR = Path(__file__).parent / "static"


def create_app(bus: EventBus) -> FastAPI:
    app = FastAPI(title="OpticCopilot Mirror")

    @app.get("/")
    async def index() -> HTMLResponse:
        return HTMLResponse((_STATIC_DIR / "index.html").read_text(encoding="utf-8"))

    @app.get("/api/health")
    async def health() -> dict[str, object]:
        return {"ok": True, "events": len(bus.history)}

    @app.websocket("/ws")
    async def ws(websocket: WebSocket) -> None:
        await websocket.accept()
        queue = bus.subscribe()

        async def sender() -> None:
            await websocket.send_text(
                json.dumps({"type": "history", "events": bus.history}, ensure_ascii=False, default=str)
            )
            while True:
                event = await queue.get()
                await websocket.send_text(json.dumps(event, ensure_ascii=False, default=str))

        send_task = asyncio.create_task(sender())
        try:
            # 镜像是只读的：收包只为感知客户端断开
            while True:
                await websocket.receive_text()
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
) -> None:
    """Run the mirror server; set ``stop`` to shut it down without cancellation noise."""
    config = uvicorn.Config(
        create_app(bus), host=host, port=port, log_level="warning", lifespan="off"
    )
    server = uvicorn.Server(config)
    server.force_exit = True  # 镜像连接不做优雅排空，应用退出必须干脆
    if stop is None:
        await server.serve()
        return
    serve_task = asyncio.create_task(server.serve())
    await stop.wait()
    server.should_exit = True
    await serve_task
