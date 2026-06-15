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
import json
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langgraph.prebuilt import create_react_agent

from opticcopilot.app.provider_config import REPO_ROOT, ProviderConfig
from opticcopilot.app.zemax_runtime import WRITE_TOOLS, ZEMAX_EXECUTOR
from opticcopilot.tools.registry import ToolRegistry, register_all

_PROMPT_PATH = Path(__file__).parent / "prompts" / "system.md"
_CHECKPOINT_PATH = REPO_ROOT / "data" / "langgraph_checkpoints.sqlite"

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

# 门禁回调：confirm(tool_name, tool_input) -> "allow"|"allow_tool"|"allow_all"|"deny[:原因]"
ConfirmFn = Callable[[str, dict[str, Any]], Awaitable[str]]
AskUserFn = Callable[[dict[str, Any]], Awaitable[str]]


def build_chat_model(provider: ProviderConfig) -> Any:
    """从 ProviderConfig 构建 langchain 聊天模型。

    - litellm 模式：直连后端 OpenAI 兼容端点（绕开 proxy），用 ChatOpenAI。
    - custom 模式：Anthropic 兼容端点，用 ChatAnthropic + base_url。
    - claude 模式：官方 Anthropic，用 ChatAnthropic（需 ANTHROPIC_API_KEY）。
    """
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

    return ChatAnthropic(model=provider.model or "claude-opus-4-8")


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
    graph = create_react_agent(
        model,
        tools,
        prompt=system_prompt,
        checkpointer=checkpointer,
    )
    write_names = [n for n in names if n in WRITE_TOOLS]
    all_names = [*names, "ask_user", "search_zebase"]
    return graph, write_names, all_names


__all__ = ["build_agent", "build_chat_model", "AIMessage", "HumanMessage", "ToolMessage"]
