"""LangGraph agent core — replaces the claude-agent-sdk engine.

The surrounding system (tools registry, ZEBASE, TUI/WebUI, sessions) is
unchanged; only the agent loop is now an explicit LangGraph ReAct graph that
we drive ourselves. Key differences from the SDK engine:

- Model binding is provider-aware: Anthropic-compatible endpoints use
  ``ChatAnthropic``; OpenAI-compatible backends (vLLM / SGLang / LM Studio)
  use ``ChatOpenAI`` **directly** — no LiteLLM proxy needed, since langchain
  speaks the OpenAI protocol natively.
- The write-gate runs inside each write tool's coroutine (awaits the TUI
  confirm), preserving the y/a/all/n flow without SDK ``can_use_tool``.
- Conversation state persists in a LangGraph checkpointer keyed by thread_id,
  so switching/resuming a session restores context.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    RemoveMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.tools import StructuredTool
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from langgraph.prebuilt import create_react_agent

from opticcopilot.app.provider_config import REPO_ROOT, ProviderConfig
from opticcopilot.app.zemax_runtime import WRITE_TOOLS, ZEMAX_EXECUTOR
from opticcopilot.tools.registry import ToolRegistry, register_all

_PROMPT_PATH = Path(__file__).parent / "prompts" / "system.md"
_CHECKPOINT_PATH = REPO_ROOT / "data" / "langgraph_checkpoints.sqlite"

# 上下文压缩：用量达窗口该比例时自动触发摘要，保留最近 N 个用户回合的原文
_COMPACT_THRESHOLD = 0.8
_COMPACT_KEEP_TURNS = 3
_SUMMARY_INSTRUCTION = (
    "你是对话压缩器。把下面这段早期对话压缩成简洁中文摘要，必须完整保留：用户的"
    "设计需求与规格、已确定的关键决策、Zemax 报告过的权威指标数值（焦距/F数/MTF/"
    "畸变/像差等，原样照抄，绝不重算或改动）、当前镜头文件与变量设置、待办与未解决"
    "问题。丢弃寒暄与冗余中间过程。摘要要让接手者无需原文即可延续设计。"
)

# 进程内共享的持久化 checkpointer：对话状态按 thread_id 存入 sqlite，跨会话切换
# 与应用重启都能续接（替代仅进程内存活的 InMemorySaver）。
_checkpointer: Any = None


async def get_checkpointer() -> Any:
    """惰性创建持久化 AsyncSqliteSaver 单例。"""
    global _checkpointer
    if _checkpointer is None:
        import aiosqlite
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

        _CHECKPOINT_PATH.parent.mkdir(parents=True, exist_ok=True)
        conn = await aiosqlite.connect(str(_CHECKPOINT_PATH))
        _checkpointer = AsyncSqliteSaver(conn)
        await _checkpointer.setup()
    return _checkpointer


async def close_checkpointer() -> None:
    """关闭 checkpointer 的 aiosqlite 连接。

    aiosqlite 每个连接跑一个**非 daemon** 工作线程，不关连接进程退出时
    threading._shutdown 会一直 join 它 → 卡死退不出。退出前必须显式关。
    """
    global _checkpointer
    if _checkpointer is None:
        return
    conn = getattr(_checkpointer, "conn", None)
    if conn is not None:
        with contextlib.suppress(Exception):
            await conn.close()
    _checkpointer = None


# 门禁回调：confirm(tool_name, tool_input) -> "allow"|"allow_tool"|"allow_all"|"deny[:原因]"
ConfirmFn = Callable[[str, dict[str, Any]], Awaitable[str]]
AskUserFn = Callable[[dict[str, Any]], Awaitable[str]]


def build_chat_model(provider: ProviderConfig) -> Any:
    """从 ProviderConfig 构建 langchain 聊天模型。

    - litellm 模式：直连后端 OpenAI 兼容端点（绕开 proxy），用 ChatOpenAI。
    - custom 模式：Anthropic 兼容端点，用 ChatAnthropic + base_url。
    - claude 模式：官方 Anthropic，用 ChatAnthropic（key 来自向导，缺省回退
      ANTHROPIC_API_KEY 环境变量）。
    """
    # 本机/局域网后端先把 host 加进 NO_PROXY，否则系统代理会截走请求（502）
    provider.apply_proxy_bypass()
    effort = provider.effort or None
    if provider.mode == "litellm":
        from langchain_openai import ChatOpenAI

        backend = provider.backend or {}
        return ChatOpenAI(
            model=backend.get("model") or "local-model",
            base_url=backend.get("base_url"),
            api_key=backend.get("api_key") or "not-needed",
            temperature=0,
        )
    if provider.mode == "custom":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(
            model=provider.model or "claude-opus-4-8",
            base_url=provider.base_url or None,
            api_key=provider.auth_token or "not-needed",
            **({"thinking": {"type": "adaptive"}} if effort else {}),
        )
    from langchain_anthropic import ChatAnthropic

    # 向导填了 key 就用它；没填则整个省略 api_key 参数，让 ChatAnthropic 自己
    # 回退到 ANTHROPIC_API_KEY 环境变量（显式传 None 会盖掉该默认）
    key_kw = {"api_key": provider.auth_token} if provider.auth_token else {}
    return ChatAnthropic(
        model=provider.model or "claude-opus-4-8",
        **key_kw,
        **({"thinking": {"type": "adaptive"}} if effort else {}),
    )


# ---------- 上下文压缩（LLM 摘要式） ----------


def message_text(message: Any) -> str:
    """取消息纯文本：兼容字符串内容与内容块列表（部分模型返回块列表）。"""
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            blk.get("text", "") if isinstance(blk, dict) else str(blk) for blk in content
        )
    return str(content)


def estimate_tokens(messages: list[Any]) -> int:
    """优先用最近 AIMessage 的 usage_metadata 真实值，否则按 ~4 字符/token 粗估。"""
    for message in reversed(messages):
        usage = getattr(message, "usage_metadata", None)
        if usage and usage.get("input_tokens"):
            return int(usage["input_tokens"]) + int(usage.get("output_tokens", 0))
    return sum(len(message_text(m)) for m in messages) // 4


def safe_cut_index(messages: list[Any], keep_turns: int) -> int:
    """求压缩切点：保留最后 keep_turns 个用户回合，切点落在 HumanMessage 边界，
    保证尾段从一个完整回合开始（不会留下孤儿 ToolMessage 触发 API 报错）。
    回不到那么多回合则返回 0（无需压缩）。"""
    human_idxs = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
    if len(human_idxs) <= keep_turns:
        return 0
    return human_idxs[-keep_turns]


async def summarize_messages(model: Any, messages: list[Any], extra: str = "") -> str:
    """让模型把 messages 压成摘要文本。extra 为用户 /compact 附带的自定义指示。"""
    transcript = "\n\n".join(f"[{m.type}] {message_text(m)}" for m in messages)
    instruction = _SUMMARY_INSTRUCTION + (f"\n额外保留要求：{extra}" if extra else "")
    resp = await model.ainvoke(
        [SystemMessage(content=instruction), HumanMessage(content=transcript)]
    )
    return message_text(resp)


def compacted_update(summary: str, tail: list[Any]) -> dict[str, list[Any]]:
    """构造 messages 状态更新：清空全部历史，replace 为 摘要 + 保留的尾段回合。"""
    summary_msg = SystemMessage(content="【早期对话摘要（已压缩，权威指标原样保留）】\n" + summary)
    return {"messages": [RemoveMessage(id=REMOVE_ALL_MESSAGES), summary_msg, *tail]}


def make_pre_model_hook(model: Any, window: int) -> Callable[[dict], Awaitable[dict]]:
    """create_react_agent 的 pre_model_hook：每次调模型前若用量超阈值就自动摘要压缩。
    用独立的 raw model（不带工具）做摘要，避免摘要请求误触发工具调用。"""

    async def hook(state: dict) -> dict:
        messages = state.get("messages", [])
        if estimate_tokens(messages) < _COMPACT_THRESHOLD * window:
            return {}
        cut = safe_cut_index(messages, _COMPACT_KEEP_TURNS)
        if cut == 0:
            return {}
        summary = await summarize_messages(model, messages[:cut])
        return compacted_update(summary, messages[cut:])

    return hook


def _wrap_registry_tool(
    registry: ToolRegistry,
    executor: ThreadPoolExecutor,
    name: str,
    gate: Callable[[str, dict[str, Any]], Awaitable[bool]],
) -> StructuredTool:
    """把一个注册表工具包装成 langchain StructuredTool。

    ZOS-API 调用固定在单线程 executor 上（pythonnet 线程亲和）。写工具先过门禁。
    """
    meta = registry.get_tool(name)
    schema_in = meta["schema_in"]
    doc = (meta["func"].__doc__ or name).strip().splitlines()[0]
    is_write = name in WRITE_TOOLS

    async def _run(**kwargs: Any) -> str:
        if is_write and not await gate(name, kwargs):
            return json.dumps(
                {"success": False, "denied": True, "message": "用户拒绝了该写操作。请调整方案或与用户商量。"},
                ensure_ascii=False,
            )
        loop = asyncio.get_running_loop()
        try:
            result = await loop.run_in_executor(executor, lambda: registry.call(name, **kwargs))
        except Exception as exc:  # noqa: BLE001 — 工具失败要让模型看到真实错误
            return json.dumps({"success": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False)
        return json.dumps(result.model_dump(), ensure_ascii=False, default=str)

    return StructuredTool.from_function(
        coroutine=_run, name=name, description=doc, args_schema=schema_in
    )


def _build_ask_user_tool(ask_user: AskUserFn) -> StructuredTool:
    from pydantic import BaseModel, Field

    class AskUserInput(BaseModel):
        question: str = Field(description="要问用户的问题")
        context: str = Field(default="", description="问题背景、你的推荐方案与理由")
        options: list[dict] = Field(default_factory=list, description="候选选项 [{label, description}]")

    async def _run(question: str, context: str = "", options: list[dict] | None = None) -> str:
        answer = await ask_user(
            {"question": question, "context": context, "options": options or []}
        )
        return json.dumps({"answer": answer}, ensure_ascii=False)

    return StructuredTool.from_function(
        coroutine=_run,
        name="ask_user",
        description="向用户发起交互提问并等待答复。流程确认、拿不准时主动问。给选项时附推荐与理由。",
        args_schema=AskUserInput,
    )


def _build_search_zebase_tool(executor: ThreadPoolExecutor) -> StructuredTool:
    from pydantic import BaseModel, Field

    from opticcopilot.app.zebase_index import ZEBASE_DIR, load_index, search_entries

    class ZebaseInput(BaseModel):
        keywords: list[str] = Field(default_factory=list, description="英文关键词（名称/分类/描述）")
        efl_min: float | None = Field(default=None, description="有效焦距下限 mm")
        efl_max: float | None = Field(default=None, description="有效焦距上限 mm")
        fno_min: float | None = Field(default=None, description="F 数下限")
        fno_max: float | None = Field(default=None, description="F 数上限")
        half_fov_min: float | None = Field(default=None, description="半视场下限 度")
        half_fov_max: float | None = Field(default=None, description="半视场上限 度")
        elements_min: int | None = Field(default=None, description="元件数下限")
        elements_max: int | None = Field(default=None, description="元件数上限")
        category: str | None = Field(default=None, description="分类：单字母前缀或分类名子串")
        max_results: int = Field(default=30, description="最多返回条数")

    async def _run(max_results: int = 30, **filters: Any) -> str:
        filters = {k: v for k, v in filters.items() if v is not None}
        if not filters:
            return json.dumps({"error": "至少提供一个检索条件"}, ensure_ascii=False)
        loop = asyncio.get_running_loop()
        entries = await loop.run_in_executor(executor, load_index)
        matches = search_entries(entries, **filters)
        results = [{**e, "file": str(ZEBASE_DIR / e["file"])} for e in matches[:max_results]]
        return json.dumps({"total": len(matches), "results": results}, ensure_ascii=False, default=str)

    return StructuredTool.from_function(
        coroutine=_run,
        name="search_zebase",
        description="检索 ZEBASE 起始结构库（518 个 .ZMX）：关键词 + 规格过滤"
        "（EFL/F数/半视场/元件数为真实光线追迹值）。返回的 file 可用 open_lens_file 打开。",
        args_schema=ZebaseInput,
    )


def build_agent(
    provider: ProviderConfig,
    ask_user: AskUserFn,
    gate: Callable[[str, dict[str, Any]], Awaitable[bool]],
    checkpointer: Any,
) -> tuple[Any, list[str], list[str]]:
    """构建编译好的 LangGraph ReAct agent。

    返回 (compiled_graph, write_tool_names, all_tool_names)。
    checkpointer 由调用方传入（见 get_checkpointer），以便跨会话共享持久化状态。
    """
    registry = ToolRegistry()
    register_all(registry)
    names = registry.list_tools()

    tools: list[StructuredTool] = [
        _wrap_registry_tool(registry, ZEMAX_EXECUTOR, name, gate) for name in names
    ]
    tools.append(_build_ask_user_tool(ask_user))
    tools.append(_build_search_zebase_tool(ZEMAX_EXECUTOR))

    model = build_chat_model(provider)
    system_prompt = _PROMPT_PATH.read_text(encoding="utf-8")
    # 用量超阈值时自动摘要压缩；摘要用不带工具的 raw model，窗口取后端真实值或 200k
    window = provider.context_window() or 200_000
    graph = create_react_agent(
        model,
        tools,
        prompt=system_prompt,
        checkpointer=checkpointer,
        pre_model_hook=make_pre_model_hook(build_chat_model(provider), window),
    )
    write_names = [n for n in names if n in WRITE_TOOLS]
    all_names = [*names, "ask_user", "search_zebase"]
    return graph, write_names, all_names


__all__ = [
    "build_agent",
    "build_chat_model",
    "message_text",
    "estimate_tokens",
    "safe_cut_index",
    "summarize_messages",
    "compacted_update",
    "AIMessage",
    "HumanMessage",
    "ToolMessage",
]
