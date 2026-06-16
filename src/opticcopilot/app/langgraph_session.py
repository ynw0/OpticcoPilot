"""LangGraph 会话：驱动 ReAct 图并渲染到 TUI/事件总线。

镜像旧 ``OpticSession`` 的对外接口（ask / request_interrupt / get_context_usage /
set_model），使 main.py 与 commands.py 几乎无需改动即可切换 agent 引擎。
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from opticcopilot.app.langgraph_core import (
    build_agent,
    build_chat_model,
    compacted_update,
    get_checkpointer,
    message_text,
    safe_cut_index,
    summarize_messages,
)
from opticcopilot.app.provider_config import ProviderConfig
from opticcopilot.app.tui import TUI


class LangGraphSession:
    def __init__(
        self,
        tui: TUI,
        repo_root: Path,
        provider: ProviderConfig | None = None,
        resume: str | None = None,
        on_sdk_session: Any = None,
    ) -> None:
        self.tui = tui
        self.provider = provider or ProviderConfig()
        self._session_allowed: set[str] = set()  # 本会话"总是允许"的写工具
        self._allow_all = False
        self._interrupted = False
        self._tool_names: dict[str, str] = {}
        self.total_cost_usd: float | None = None
        # thread_id 即 LangGraph checkpointer 的会话键；resume 复用同一线程恢复上下文
        self.sdk_session_id = resume or f"lg-{int(time.monotonic() * 1000)}"
        self._on_sdk_session = on_sdk_session
        self._checkpointer: Any = None
        self.graph = None
        self._write_tools: list[str] = []
        self._all_tools: list[str] = []
        if on_sdk_session:
            on_sdk_session(self.sdk_session_id)

    async def __aenter__(self) -> LangGraphSession:
        # 图在异步上下文里构建，以便接入持久化 AsyncSqliteSaver（按 thread_id 续接对话）
        self._checkpointer = await get_checkpointer()
        self.graph, self._write_tools, self._all_tools = build_agent(
            self.provider, self.tui.ask_user, self._gate, self._checkpointer
        )
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None

    # ---- 写门禁（默认拒绝；y/a/all/n） ----

    async def _gate(self, tool_name: str, tool_input: dict[str, Any]) -> bool:
        if self._allow_all or tool_name in self._session_allowed:
            return True
        decision = await self.tui.confirm_write(tool_name, tool_input)
        if decision == "allow":
            return True
        if decision == "allow_tool":
            self._session_allowed.add(tool_name)
            return True
        if decision == "allow_all":
            self._allow_all = True
            return True
        return False

    def request_interrupt(self) -> None:
        """Esc 中断：在下一个流式块边界停止本轮。"""
        self._interrupted = True

    # ---- 主运行路径 ----

    async def ask(self, prompt: str) -> None:
        self._interrupted = False
        start = time.monotonic()
        config = {"configurable": {"thread_id": self.sdk_session_id}}
        try:
            async for chunk in self.graph.astream(
                {"messages": [HumanMessage(prompt)]}, config, stream_mode="updates"
            ):
                if self._interrupted:
                    self.tui.render_status("⏹ 本轮已中断，可继续输入")
                    break
                for _node, update in chunk.items():
                    if not update:  # 无状态变更的节点（如压缩 hook 跳过时）回报 None
                        continue
                    for message in update.get("messages", []):
                        self._dispatch(message)
        except asyncio.CancelledError:
            self.tui.render_status("⏹ 本轮已中断，可继续输入")
        except Exception as exc:  # noqa: BLE001 — 如实报告，不隐藏
            self.tui.render_status(f"本轮出错: {type(exc).__name__}: {exc}")

        duration_ms = int((time.monotonic() - start) * 1000)
        try:
            context = await self.get_context_usage()
        except Exception:  # noqa: BLE001
            context = None
        self.tui.render_turn_end(duration_ms, self.total_cost_usd, context)

    def _dispatch(self, message: Any) -> None:
        if isinstance(message, AIMessage):
            if message.tool_calls:
                for call in message.tool_calls:
                    self._tool_names[call["id"]] = call["name"]
                    self.tui.render_tool_use(call["name"], call.get("args") or {})
            text = self._text_of(message)
            if text.strip():
                self.tui.render_assistant_text(text)
            self._accumulate_cost(message)
        elif isinstance(message, ToolMessage):
            name = self._tool_names.pop(message.tool_call_id, message.name or "工具")
            content = self._text_of(message)
            is_error = '"success": false' in content.lower() or '"denied": true' in content.lower()
            self.tui.render_tool_result(name, content, is_error)

    _text_of = staticmethod(message_text)

    def _accumulate_cost(self, message: AIMessage) -> None:
        usage = getattr(message, "usage_metadata", None)
        if usage and (cost := usage.get("total_cost")):
            self.total_cost_usd = (self.total_cost_usd or 0.0) + float(cost)

    # ---- 上下文用量 ----

    async def get_context_usage(self) -> dict[str, Any]:
        """从图状态末条 AIMessage 的 usage_metadata 读真实输入 token；
        没有则按消息长度粗估。窗口上限取后端真实窗口或 200k 默认。"""
        messages: list[Any] = []
        if self.graph is not None:  # 用 aget_state：异步 checkpointer 没有同步接口
            config = {"configurable": {"thread_id": self.sdk_session_id}}
            state = await self.graph.aget_state(config)
            messages = state.values.get("messages", []) if state and state.values else []
        total = 0
        for message in reversed(messages):
            usage = getattr(message, "usage_metadata", None)
            if usage and usage.get("input_tokens"):
                total = int(usage["input_tokens"]) + int(usage.get("output_tokens", 0))
                break
        if total == 0:  # 模型未回报用量：按 ~4 字符/token 粗估
            chars = sum(len(self._text_of(m)) for m in messages)
            total = chars // 4
        cap = self.provider.context_window() or 200_000
        return {
            "totalTokens": total,
            "maxTokens": cap,
            "percentage": (total / cap * 100) if cap else 0.0,
            "model": self.provider.model or (self.provider.backend or {}).get("model") or "?",
        }

    # ---- 手动压缩（/compact） ----

    async def compact(self, instructions: str = "") -> str:
        """把早期对话摘要压缩、改写进 checkpointer 状态，保留最近回合原文。
        instructions 为用户附带的自定义保留要求。返回给用户看的结果说明。"""
        if self.graph is None:
            return "会话尚未就绪。"
        config = {"configurable": {"thread_id": self.sdk_session_id}}
        state = await self.graph.aget_state(config)
        messages = state.values.get("messages", []) if state and state.values else []
        cut = safe_cut_index(messages, keep_turns=2)
        if cut == 0:
            return "当前对话还很短，无需压缩。"
        try:
            model = build_chat_model(self.provider)
            summary = await summarize_messages(model, messages[:cut], instructions)
            # as_node 指定为 pre_model_hook：与自动压缩同一节点改写 messages，
            # 多节点图不指定会报 Ambiguous update
            await self.graph.aupdate_state(
                config, compacted_update(summary, messages[cut:]), as_node="pre_model_hook"
            )
        except Exception as exc:  # noqa: BLE001 — 压缩失败如实报告，不动原状态
            return f"压缩失败: {type(exc).__name__}: {exc}"
        return f"✓ 已压缩：{cut} 条早期消息 → 摘要，保留最近 {len(messages) - cut} 条原文。"

    # ---- 模型热切换（/model） ----

    async def set_model(self, model_value: str | None) -> None:
        """切换模型并重建图（保留 checkpointer 线程，上下文不丢）。"""
        if self.provider.mode == "litellm":
            self.provider.backend["model"] = model_value or "local-model"
        else:
            self.provider.model = model_value or ""
        self.graph, self._write_tools, self._all_tools = build_agent(
            self.provider, self.tui.ask_user, self._gate, self._checkpointer
        )

    def list_models(self) -> list[str]:
        """列出可切换模型（litellm/custom 端点用配置里的；探活由向导负责）。"""
        backend = self.provider.backend or {}
        models = []
        if self.provider.model:
            models.append(self.provider.model)
        if backend.get("model"):
            models.append(backend["model"])
        return models

    async def mcp_status(self) -> dict[str, Any]:
        """工具状态：LangGraph 是进程内工具，非外部 MCP server。"""
        return {
            "tools_total": len(self._all_tools),
            "write_gated": len(self._write_tools),
            "engine": "LangGraph (in-process tools)",
        }
