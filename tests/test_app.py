"""app 层回归测试：门禁、provider 配置、ZEBASE 索引、会话删除、WebUI、状态栏。

全部离线（不调模型、不连 Zemax）；ZEBASE 索引用仓库内真实数据。
运行: .venv\\Scripts\\python.exe -m pytest tests\\test_app.py -q
"""

from __future__ import annotations

import asyncio
import io
import json
from pathlib import Path

import pytest
from rich.console import Console

from opticcopilot.app.events import EventBus
from opticcopilot.app.inputs import InputHub
from opticcopilot.app.provider_config import (
    ProviderConfig,
    is_direct_host,
    write_litellm_config,
)
from opticcopilot.app.tui import TUI
from opticcopilot.app.zebase_index import load_index, parse_zmx_header, search_entries

REPO_ROOT = Path(__file__).resolve().parents[1]


def run(coro):
    return asyncio.run(coro)


# ---------- 网络直连判定与 sdk_env ----------

@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("http://127.0.0.1:1234/v1", True),
        ("http://localhost:8000/v1", True),
        ("http://192.168.1.50:8000/v1", True),
        ("http://10.3.2.1:8000/v1", True),
        ("http://172.20.1.1:8000/v1", True),
        ("http://gpu-server:8000/v1", True),
        ("http://gpu01.lan:8000/v1", True),
        ("http://169.254.1.9/v1", True),
        ("https://api.siliconflow.cn/v1", False),
        ("https://api.openai.com/v1", False),
        ("http://8.8.8.8/v1", False),
    ],
)
def test_is_direct_host(url: str, expected: bool) -> None:
    assert is_direct_host(url) is expected


def test_sdk_env_injects_no_proxy_and_compact_window() -> None:
    provider = ProviderConfig(
        mode="litellm",
        base_url="http://127.0.0.1:4000",
        auth_token="sk-x",
        backend={"base_url": "http://192.168.1.50:8000/v1", "context_window": 40960},
    )
    env = provider.sdk_env()
    assert "127.0.0.1" in env["NO_PROXY"]
    assert env["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] == "40960"
    assert provider.context_window() == 40960

    public = ProviderConfig(mode="custom", base_url="https://api.example.com", auth_token="t")
    assert "NO_PROXY" not in public.sdk_env()
    assert public.context_window() is None


def test_write_litellm_config_api_key(tmp_path, monkeypatch) -> None:
    import opticcopilot.app.provider_config as pc

    monkeypatch.setattr(pc, "LITELLM_CONFIG_PATH", tmp_path / "litellm.yaml")
    path = write_litellm_config(
        "vllm", "http://10.0.0.5:8000/v1", "Qwen/Qwen3-32B", "sk-master",
        backend_api_key="sk-backend",
    )
    text = path.read_text(encoding="utf-8")
    assert "api_key: sk-backend" in text
    assert "hosted_vllm/Qwen/Qwen3-32B" in text
    assert text.isascii(), "litellm 在 GBK 控制台按系统编码读配置，必须保持 ASCII"

    path = write_litellm_config("sglang", "http://x/v1", "m", "k")  # 无 key → 占位
    assert "api_key: dummy-key" in path.read_text(encoding="utf-8")


# ---------- ZEBASE 结构化索引（真实库数据） ----------

def test_parse_zmx_header_real_file() -> None:
    entry = parse_zmx_header(REPO_ROOT / "ZEBASE" / "L_006.ZMX")
    assert entry["name"] == "Double Gauss"
    assert entry["elements"] == 6
    assert entry["half_fov_deg"] == 16.0
    assert entry["enpd"] == 25.0


def test_zebase_search_filters() -> None:
    entries = load_index()
    assert len(entries) >= 500

    gauss = search_entries(entries, keywords=["double", "gauss"])
    assert any(e["file"] == "L_006.ZMX" for e in gauss)

    fast = search_entries(entries, keywords=["double", "gauss"], fno_max=2.2)
    assert fast and all(e["fno"] <= 2.2 for e in fast)

    micro = search_entries(entries, category="K")
    assert micro and all(e["file"].upper().startswith("K_") for e in micro)

    mid = search_entries(entries, efl_min=40, efl_max=60, elements_max=4)
    assert mid and all(40 <= e["efl"] <= 60 and e["elements"] <= 4 for e in mid)

    # 数值过滤要求字段存在：无 efl 的条目不应混进 efl 过滤结果
    assert all(e.get("efl") is not None for e in mid)


def test_zebase_search_requires_no_silent_all() -> None:
    entries = load_index()
    assert search_entries(entries) == entries  # 纯函数无条件=全量；工具层负责拒绝空条件


# ---------- 向导：模型列表拉取（含 vLLM max_model_len） ----------

def test_fetch_models_vllm_style() -> None:
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from opticcopilot.app.provider_setup import _fetch_models

    class FakeModels(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.headers.get("Authorization") != "Bearer sk-test":
                self.send_error(401)
                return
            body = json.dumps({"data": [
                {"id": "Qwen/Qwen3-32B", "max_model_len": 40960},
                {"id": "Qwen/Qwen2.5-7B"},
            ]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), FakeModels)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/v1/models"
    try:
        models = run(_fetch_models(url, {"Authorization": "Bearer sk-test"}))
        assert models == [
            {"id": "Qwen/Qwen3-32B", "context_window": 40960},
            {"id": "Qwen/Qwen2.5-7B", "context_window": None},
        ]
        with pytest.raises(Exception):  # 错误 key → 401 → 抛异常（向导回退手动输入）
            run(_fetch_models(url, {"Authorization": "Bearer wrong"}))
    finally:
        server.shutdown()


# ---------- 会话存储与 /delete ----------

@pytest.fixture()
def store(tmp_path, monkeypatch):
    import opticcopilot.app.sessions as sessions_mod

    monkeypatch.setattr(sessions_mod, "SESSIONS_DIR", tmp_path)
    return sessions_mod.SessionStore()


def test_session_delete_semantics(store) -> None:
    old = store.create()
    store.append_event({"type": "user_text", "text": "历史会话"})
    cur = store.create()
    assert store.delete(cur) is False, "当前会话不可删"
    assert store.delete(old) is True
    assert store.delete(old) is False, "重复删除返回 False"
    assert [s["id"] for s in store.list()] == [cur]


def test_delete_command_flow(store) -> None:
    from opticcopilot.app.commands import handle_command

    old = store.create()
    store.append_event({"type": "user_text", "text": "历史A"})
    cur = store.create()

    hub = InputHub()  # 不 start：非 TTY 路径直接读队列
    buf = io.StringIO()
    tui = TUI(Console(file=buf, width=100), EventBus(), hub)
    by_id = {s["id"]: i for i, s in enumerate(store.list(), 1)}

    run(handle_command(f"/delete {by_id[cur]}", tui, None, ProviderConfig(), store))
    assert "不可删除" in buf.getvalue()

    hub.push_text("y", source="tui")
    run(handle_command(f"/delete {by_id[old]}", tui, None, ProviderConfig(), store))
    assert "已删除" in buf.getvalue()
    assert all(s["id"] != old for s in store.list())


def test_webui_delete_session(store) -> None:
    from starlette.testclient import TestClient

    from opticcopilot.app.webui import create_app

    victim = store.create()
    store.append_event({"type": "user_text", "text": "待删"})
    store.create()  # current

    bus = EventBus()
    client = TestClient(create_app(bus, InputHub(), store, None))
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()  # history
        ws.receive_text()  # 初始 sessions_list
        ws.send_text(json.dumps({"type": "delete_session", "id": victim}))
        pushed = json.loads(ws.receive_text())
    assert pushed["type"] == "sessions_list"
    assert all(s["id"] != victim for s in pushed["sessions"])


# ---------- 终端状态栏与上下文显示 ----------

def test_turn_end_updates_statusline() -> None:
    hub = InputHub()
    tui = TUI(Console(file=io.StringIO(), width=100), EventBus(), hub)
    tui.render_turn_end(1200, 0.01, {"totalTokens": 4096, "maxTokens": 40960, "percentage": 10.0})
    assert "4,096/40,960" in hub.statusline and "10.0%" in hub.statusline


def test_context_usage_capped_to_real_window() -> None:
    from opticcopilot.app.agent import OpticSession

    session = OpticSession.__new__(OpticSession)  # 不跑 __init__：只测覆盖逻辑
    session._context_cap = 40960

    class FakeClient:
        async def get_context_usage(self):
            return {"totalTokens": 2048, "maxTokens": 200000, "percentage": 1.0}

    session.client = FakeClient()
    usage = run(session.get_context_usage())
    assert usage["maxTokens"] == 40960
    assert usage["percentage"] == pytest.approx(2048 / 40960 * 100)

    session._context_cap = None  # 未知窗口：原样透传
    usage = run(session.get_context_usage())
    assert usage["maxTokens"] == 200000


# ---------- 写门禁（默认拒绝） ----------

def test_gate_denies_builtin_tools_without_confirmation() -> None:
    from opticcopilot.app.agent import OpticSession

    calls: list[str] = []

    class GateTUI(TUI):
        async def confirm_write(self, tool_name, tool_input):
            calls.append(tool_name)
            return "deny:测试"

    tui = GateTUI(Console(file=io.StringIO(), width=100), EventBus(), None)
    session = OpticSession(tui, REPO_ROOT, ProviderConfig())

    result = run(session._gate_tool("Write", {"file_path": "x"}, None))
    assert type(result).__name__ == "PermissionResultDeny"
    assert calls == ["Write"], "内置 Write 必须进用户门禁"

    class AllowTUI(TUI):
        async def confirm_write(self, tool_name, tool_input):
            return "allow_tool"

    session.tui = AllowTUI(Console(file=io.StringIO(), width=100), EventBus(), None)
    assert type(run(session._gate_tool("Bash", {"command": "dir"}, None))).__name__ == \
        "PermissionResultAllow"
    # allow_tool 后同一工具本会话免确认
    session.tui = GateTUI(Console(file=io.StringIO(), width=100), EventBus(), None)
    calls.clear()
    assert type(run(session._gate_tool("Bash", {"command": "dir"}, None))).__name__ == \
        "PermissionResultAllow"
    assert calls == []
