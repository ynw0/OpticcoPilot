"""app 层回归测试：门禁、provider 配置、ZEBASE 索引、会话删除、WebUI、状态栏。

全部离线（不调模型、不连 Zemax）；ZEBASE 索引用仓库内真实数据。
运行: .venv\\Scripts\\python.exe -m pytest tests\\test_app.py -q
"""

from __future__ import annotations

import asyncio
import io
import json
import os
from pathlib import Path

import pytest
from rich.console import Console

from opticcopilot.app.events import EventBus
from opticcopilot.app.inputs import InputHub
from opticcopilot.app.provider_config import (
    ProviderConfig,
    is_direct_host,
)
from opticcopilot.app.tui import TUI
from opticcopilot.app.zebase_index import load_index, parse_zmx_header, search_entries

REPO_ROOT = Path(__file__).resolve().parents[1]


def run(coro):
    return asyncio.run(coro)


# ---------- 网络直连判定与代理绕过 ----------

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


def test_apply_proxy_bypass_for_local_backend(monkeypatch) -> None:
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    provider = ProviderConfig(
        mode="litellm",
        base_url="http://127.0.0.1:4000",
        backend={"base_url": "http://192.168.1.50:8000/v1", "context_window": 40960},
    )
    provider.apply_proxy_bypass()  # litellm 取 backend.base_url 作判别
    assert "192.168.1.50" in os.environ["NO_PROXY"]
    assert "127.0.0.1" in os.environ["NO_PROXY"]
    assert provider.context_window() == 40960


def test_apply_proxy_bypass_skips_public_endpoint(monkeypatch) -> None:
    monkeypatch.delenv("NO_PROXY", raising=False)
    public = ProviderConfig(mode="custom", base_url="https://api.example.com", auth_token="t")
    public.apply_proxy_bypass()
    assert "NO_PROXY" not in os.environ
    assert public.context_window() is None


# ---------- 后端上下文窗口自动识别 ----------


def test_read_context_window_field_priority() -> None:
    from opticcopilot.app import provider_setup as ps

    # 通用：从 /models 自带字段按优先级识别窗口，不针对任何特定后端发专用请求
    both = {"loaded_context_length": 4096, "max_context_length": 8192}
    assert ps._read_context_window(both) == 4096  # loaded 优先于 max
    assert ps._read_context_window({"max_context_length": 8192}) == 8192
    assert ps._read_context_window({"max_model_len": 40960}) == 40960  # vLLM
    assert ps._read_context_window({"context_length": 32768}) == 32768
    assert ps._read_context_window({"id": "x"}) is None  # 无任何字段


def test_fetch_models_reads_context_window(monkeypatch) -> None:
    from opticcopilot.app import provider_setup as ps

    def fake_get(url: str, headers: dict, timeout: int = 10) -> dict:
        return {"data": [
            {"id": "Qwen/Qwen3-32B", "max_model_len": 40960},
            {"id": "gpt-4o"},  # 无窗口字段 → None
        ]}

    monkeypatch.setattr(ps, "_http_get_json", fake_get)
    models = run(ps._fetch_models("http://x/v1/models", {}))
    assert models[0] == {"id": "Qwen/Qwen3-32B", "context_window": 40960}
    assert models[1] == {"id": "gpt-4o", "context_window": None}


# ---------- 配置向导：各提供方分支 ----------


class _FakeHub:
    """按顺序吐出预设答案的假输入源（向导经 hub.get_input 取输入）。"""

    def __init__(self, answers: list[str]) -> None:
        self._answers = list(answers)
        self.is_tty = False

    async def get_input(self, prompt: str = "", slash_complete: bool = True) -> dict:
        return {"kind": "text", "text": self._answers.pop(0)}


def _wizard(monkeypatch, answers: list[str]):
    from opticcopilot.app import provider_setup as ps

    monkeypatch.setattr(ps, "save_provider_config", lambda c: None)  # 别覆盖真实配置

    async def no_list(*args, **kwargs):
        raise OSError("模型列表不可用")  # 强制走手动输入分支，离线可测

    monkeypatch.setattr(ps, "_fetch_models", no_list)
    console = Console(file=io.StringIO(), width=100)
    return run(ps.run_provider_wizard(console, _FakeHub(answers)))


def test_wizard_openai_official_branch(monkeypatch) -> None:
    # 选 3 → base_url 用默认 → key → 模型名 → 上下文窗口手动跳过
    cfg = _wizard(monkeypatch, ["3", "", "sk-test", "gpt-4o", "-"])
    assert cfg.mode == "litellm"
    assert cfg.backend["type"] == "openai"
    assert cfg.backend["base_url"] == "https://api.openai.com/v1"
    assert cfg.model == "gpt-4o"
    assert cfg.auth_token == "sk-test"


def test_wizard_local_lmstudio_branch(monkeypatch) -> None:
    # 选 4 → 后端类型 lmstudio → 地址用默认（1234）→ key 跳过 → 模型名 → 窗口跳过
    cfg = _wizard(monkeypatch, ["4", "lmstudio", "", "-", "google/gemma", "-"])
    assert cfg.mode == "litellm"
    assert cfg.backend["type"] == "lmstudio"
    assert "1234" in cfg.backend["base_url"]  # LM Studio 默认端口
    assert cfg.model == "google/gemma"
    assert cfg.auth_token == ""  # "-" → 无鉴权


def test_wizard_local_vllm_default_port(monkeypatch) -> None:
    # 非 lmstudio 后端默认端口 8000
    cfg = _wizard(monkeypatch, ["4", "vllm", "", "-", "Qwen/Qwen3-32B", "40960"])
    assert "8000" in cfg.backend["base_url"]
    assert cfg.backend["context_window"] == 40960  # 手动输入的窗口被采纳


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


# 上下文窗口覆盖与写门禁现由 LangGraph 引擎实现，见 tests/test_langgraph.py。
