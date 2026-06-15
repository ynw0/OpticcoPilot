"""LangGraph agent 引擎回归测试（离线，不调真实模型）。

验证模型工厂、工具图构建、会话门禁/渲染/上下文估算逻辑。真实模型的工具调用
端到端验证见交互运行（依赖本地推理服务，不入自动套件）。
"""

from __future__ import annotations

import asyncio
import io
from pathlib import Path

import pytest
from rich.console import Console

from opticcopilot.app.events import EventBus
from opticcopilot.app.langgraph_core import build_agent, build_chat_model
from opticcopilot.app.langgraph_session import LangGraphSession
from opticcopilot.app.provider_config import ProviderConfig
from opticcopilot.app.tui import TUI

REPO_ROOT = Path(__file__).resolve().parents[1]


def run(coro):
    return asyncio.run(coro)


def _local_provider() -> ProviderConfig:
    return ProviderConfig(
        mode="litellm", base_url="http://127.0.0.1:4000", auth_token="x",
        backend={"base_url": "http://127.0.0.1:1234/v1", "model": "m", "api_key": "k"},
    )


# ---------- 模型工厂 ----------

def test_build_chat_model_openai_for_litellm() -> None:
    from langchain_openai import ChatOpenAI

    model = build_chat_model(_local_provider())
    assert isinstance(model, ChatOpenAI)
    assert "1234" in str(model.openai_api_base)  # 直连后端，非 proxy 端口 4000


def test_build_chat_model_anthropic_for_custom() -> None:
    from langchain_anthropic import ChatAnthropic

    provider = ProviderConfig(mode="custom", base_url="https://api.x.com", auth_token="t", model="claude-x")
    assert isinstance(build_chat_model(provider), ChatAnthropic)


# ---------- 工具图构建 ----------

def test_build_agent_wraps_tools() -> None:
    async def gate(name, inp):
        return True

    async def ask_user(args):
        return "ok"

    graph, write_names, all_names = build_agent(_local_provider(), ask_user, gate, None)
    assert graph is not None
    assert "search_zebase" in all_names and "ask_user" in all_names
    assert len(all_names) > 100  # 注册表全部工具 + 2
    assert write_names and all(w in all_names for w in write_names)


# ---------- 会话门禁（默认拒绝 / 记忆） ----------

def _session() -> LangGraphSession:
    tui = TUI(Console(file=io.StringIO(), width=100), EventBus(), None)
    return LangGraphSession(tui, REPO_ROOT, _local_provider())


def test_gate_decisions() -> None:
    session = _session()

    async def confirm_deny(name, inp):
        return "deny:测试"

    session.tui.confirm_write = confirm_deny  # type: ignore[method-assign]
    assert run(session._gate("save_lens_file", {})) is False

    async def confirm_allow_tool(name, inp):
        return "allow_tool"

    session.tui.confirm_write = confirm_allow_tool  # type: ignore[method-assign]
    assert run(session._gate("save_lens_file", {})) is True
    # allow_tool 后该工具本会话免确认
    called = {"n": 0}

    async def confirm_count(name, inp):
        called["n"] += 1
        return "deny"

    session.tui.confirm_write = confirm_count  # type: ignore[method-assign]
    assert run(session._gate("save_lens_file", {})) is True
    assert called["n"] == 0

    # allow_all 放行任意写工具
    session._allow_all = True
    assert run(session._gate("optimize_lens", {})) is True


# ---------- 流式消息渲染 ----------

def test_dispatch_renders_tool_and_text() -> None:
    events = []
    tui = TUI(Console(file=io.StringIO(), width=100), EventBus(), None)
    tui.bus.add_listener(lambda e: events.append(e["type"]))
    session = LangGraphSession(tui, REPO_ROOT, _local_provider())

    from langchain_core.messages import AIMessage, ToolMessage

    ai = AIMessage(
        content="开始检索",
        tool_calls=[{"id": "c1", "name": "search_zebase", "args": {"keywords": ["x"]}}],
    )
    session._dispatch(ai)
    tool = ToolMessage(content='{"total": 3}', name="search_zebase", tool_call_id="c1")
    session._dispatch(tool)

    assert "tool_use" in events
    assert "tool_result" in events
    assert "assistant_text" in events


# ---------- 上下文估算 ----------

def test_context_usage_caps_to_backend_window() -> None:
    provider = _local_provider()
    provider.backend["context_window"] = 32768
    tui = TUI(Console(file=io.StringIO(), width=100), EventBus(), None)
    session = LangGraphSession(tui, REPO_ROOT, provider)
    usage = run(session.get_context_usage())
    assert usage["maxTokens"] == 32768
    assert 0 <= usage["percentage"] <= 100
