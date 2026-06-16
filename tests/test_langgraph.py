"""LangGraph agent 引擎回归测试（离线，不调真实模型）。

验证模型工厂、工具图构建、会话门禁/渲染/上下文估算逻辑。真实模型的工具调用
端到端验证见交互运行（依赖本地推理服务，不入自动套件）。
"""

from __future__ import annotations

import asyncio
import io
from pathlib import Path

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from rich.console import Console

from opticcopilot.app import langgraph_session as ls
from opticcopilot.app.events import EventBus
from opticcopilot.app.langgraph_core import (
    build_agent,
    build_chat_model,
    estimate_tokens,
    make_pre_model_hook,
    message_text,
    safe_cut_index,
)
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


def test_build_chat_model_claude_uses_wizard_key() -> None:
    from langchain_anthropic import ChatAnthropic

    provider = ProviderConfig(mode="claude", auth_token="sk-ant-test", model="claude-opus-4-8")
    model = build_chat_model(provider)
    assert isinstance(model, ChatAnthropic)
    assert model.anthropic_api_key.get_secret_value() == "sk-ant-test"


def test_build_chat_model_claude_falls_back_to_env(monkeypatch) -> None:
    from langchain_anthropic import ChatAnthropic

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-env")
    provider = ProviderConfig(mode="claude")  # 向导未填 key → 回退环境变量
    model = build_chat_model(provider)
    assert isinstance(model, ChatAnthropic)
    assert model.anthropic_api_key.get_secret_value() == "sk-ant-env"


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


# ---------- ask() 流式：no-op pre_model_hook 回归 ----------


class _FakeChat(BaseChatModel):
    """支持 bind_tools 的假聊天模型：直接回一句文本（不调工具）。"""

    @property
    def _llm_type(self) -> str:
        return "fake"

    def _generate(self, messages, stop=None, run_manager=None, **kw) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="你好！"))])

    def bind_tools(self, tools, **kw):
        return self


def test_ask_tolerates_noop_pre_model_hook(monkeypatch) -> None:
    """压缩 hook 不触发时该节点在 updates 流里回报 None，ask() 不能 None.get 崩。"""
    fake = lambda provider: _FakeChat()  # noqa: E731
    monkeypatch.setattr(ls, "build_chat_model", fake)
    monkeypatch.setattr("opticcopilot.app.langgraph_core.build_chat_model", fake)

    events: list = []
    tui = TUI(Console(file=io.StringIO(), width=100), EventBus(), None)
    tui.bus.add_listener(lambda e: events.append(e.get("type")))
    session = LangGraphSession(tui, REPO_ROOT, _local_provider())
    session.graph, _, _ = build_agent(
        _local_provider(), tui.ask_user, session._gate, InMemorySaver()
    )
    run(session.ask("你好"))  # 修复前这里会 AttributeError: NoneType has no attribute 'get'
    assert "assistant_text" in events
    assert "turn_end" in events


# ---------- 上下文压缩（摘要式） ----------


class _FakeSummarizer:
    """假模型：摘要请求返回固定文本，记录被调用。"""

    def __init__(self) -> None:
        self.called = False

    async def ainvoke(self, messages):
        self.called = True
        return AIMessage(content="MOCK_SUMMARY")


def _turns(n: int) -> list:
    msgs: list = []
    for i in range(n):
        msgs.append(HumanMessage(f"问题{i}"))
        msgs.append(AIMessage(content=f"回答{i}"))
    return msgs


def test_estimate_tokens_prefers_usage_then_chars() -> None:
    usage = {"input_tokens": 1234, "output_tokens": 6, "total_tokens": 1240}
    msgs = [HumanMessage("x" * 40), AIMessage(content="y", usage_metadata=usage)]
    assert estimate_tokens(msgs) == 1240
    no_usage = [HumanMessage("x" * 40)]  # 无 usage → 40 字符 // 4
    assert estimate_tokens(no_usage) == 10


def test_safe_cut_index_lands_on_human_boundary() -> None:
    msgs = _turns(5)  # 5 个用户回合
    cut = safe_cut_index(msgs, keep_turns=2)
    assert isinstance(msgs[cut], HumanMessage)  # 切点是用户回合边界，尾段不留孤儿 ToolMessage
    assert cut == 6  # 倒数第 2 个 HumanMessage 在索引 6
    assert safe_cut_index(_turns(2), keep_turns=3) == 0  # 回合不够 → 不压缩


def test_pre_model_hook_compacts_only_over_threshold() -> None:
    model = _FakeSummarizer()
    hook = make_pre_model_hook(model, window=10_000)

    under = _turns(5)
    under[-1].usage_metadata = {"input_tokens": 1000, "output_tokens": 0, "total_tokens": 1000}
    assert run(hook({"messages": under})) == {}  # 远低于 0.8*window → 不压缩
    assert model.called is False

    over = _turns(5)
    # input_tokens 超 0.8*window → 触发压缩
    over[-1].usage_metadata = {"input_tokens": 9000, "output_tokens": 0, "total_tokens": 9000}
    update = run(hook({"messages": over}))
    msgs = update["messages"]
    assert msgs[0].id == REMOVE_ALL_MESSAGES  # 先清空旧历史
    assert "MOCK_SUMMARY" in message_text(msgs[1])  # 摘要替代早期对话
    assert isinstance(msgs[2], HumanMessage)  # 尾段从完整回合开始
    assert model.called is True


def test_session_compact_rewrites_checkpoint_state(monkeypatch) -> None:
    async def gate(name, inp):
        return True

    async def ask_user(args):
        return "ok"

    model = _FakeSummarizer()
    monkeypatch.setattr(ls, "build_chat_model", lambda provider: model)

    graph, _, _ = build_agent(_local_provider(), ask_user, gate, InMemorySaver())
    tui = TUI(Console(file=io.StringIO(), width=100), EventBus(), None)
    session = LangGraphSession(tui, REPO_ROOT, _local_provider())
    session.graph = graph
    config = {"configurable": {"thread_id": session.sdk_session_id}}
    run(graph.aupdate_state(config, {"messages": _turns(4)}))  # 4 回合

    msg = run(session.compact("保留焦距"))
    assert "已压缩" in msg
    assert model.called is True
    state = run(graph.aget_state(config))
    texts = [message_text(m) for m in state.values["messages"]]
    assert any("MOCK_SUMMARY" in t for t in texts)  # 摘要已写入持久状态
    assert len(state.values["messages"]) < 8  # 压缩后消息数下降
