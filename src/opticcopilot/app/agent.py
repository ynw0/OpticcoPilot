"""Agent session: wires the Claude Agent SDK to the TUI and event bus."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    PermissionResultAllow,
    PermissionResultDeny,
    ResultMessage,
    SystemMessage,
    TextBlock,
    ThinkingBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)

from opticcopilot.app.mcp_bridge import build_mcp_server, split_tool_names
from opticcopilot.app.provider_config import ProviderConfig
from opticcopilot.app.tui import TUI

_PROMPT_PATH = Path(__file__).parent / "prompts" / "system.md"


def _block_text(content: Any) -> str:
    """Flatten tool-result content (str or content-block list) to plain text."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    parts = []
    for item in content:
        if isinstance(item, dict) and item.get("type") == "text":
            parts.append(item.get("text", ""))
        else:
            parts.append(str(item))
    return "\n".join(parts)


class OpticSession:
    def __init__(
        self,
        tui: TUI,
        repo_root: Path,
        provider: ProviderConfig | None = None,
        resume: str | None = None,
        on_sdk_session: Any = None,
    ) -> None:
        self.tui = tui
        provider = provider or ProviderConfig()
        self._context_cap = provider.context_window()  # 后端真实窗口（未知为 None）
        server, tool_names = build_mcp_server(tui.ask_user)
        read_only, _write_tools = split_tool_names(tool_names)
        self._session_allowed: set[str] = set()  # 本会话"总是允许"的工具
        self._allow_all = False
        # 只读工具自动放行；其余一切工具（MCP 写工具、内置 Write/Edit/Bash、
        # 未来新增的未知工具）都进 can_use_tool 用户门禁——默认拒绝而非默认放行
        self.options = ClaudeAgentOptions(
            system_prompt=_PROMPT_PATH.read_text(encoding="utf-8"),
            mcp_servers={"optic": server},
            allowed_tools=read_only + ["Read", "Glob", "Grep", "TodoWrite"],
            can_use_tool=self._gate_tool,
            cwd=str(repo_root),
            setting_sources=[],
            env=provider.sdk_env(),
            model=provider.sdk_model(),
            effort=provider.sdk_effort(),
            resume=resume,
        )
        self.client = ClaudeSDKClient(self.options)
        self._tool_names: dict[str, str] = {}
        self.total_cost_usd: float | None = None
        self.sdk_session_id: str | None = None
        self._on_sdk_session = on_sdk_session  # callback(sdk_session_id)
        self._last_context: dict[str, Any] | None = None
        self._interrupt_requested = False  # Esc 中断标记（watcher 线程置位）

    async def _gate_tool(self, tool_name: str, tool_input: dict[str, Any], context: Any):
        """硬门禁：凡未列入 allowed_tools 自动放行的工具，未经用户确认一律不执行。

        覆盖 MCP 写工具与 SDK 内置工具（Write/Edit/Bash 等）——后者同样能改文件、
        跑命令，放过它们等于门禁形同虚设。
        """
        if self._allow_all or tool_name in self._session_allowed:
            return PermissionResultAllow()
        decision = await self.tui.confirm_write(
            self._short_name(tool_name), tool_input
        )
        if decision == "allow":
            return PermissionResultAllow()
        if decision == "allow_tool":
            self._session_allowed.add(tool_name)
            return PermissionResultAllow()
        if decision == "allow_all":
            self._allow_all = True
            return PermissionResultAllow()
        reason = decision[len("deny:"):].strip() if decision.startswith("deny:") else ""
        return PermissionResultDeny(
            message="用户拒绝执行该写操作。" + (f"原因：{reason}" if reason else "请调整方案或与用户商量。")
        )

    def request_interrupt(self) -> None:
        """标记本轮被用户中断（Esc）；错误结果将显示为中断而非报错。"""
        self._interrupt_requested = True

    async def __aenter__(self) -> OpticSession:
        await self.client.connect()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.client.disconnect()

    # 上游（含中转）阵发性故障的特征；命中则自动退避重试
    _TRANSIENT_MARKERS = (
        "403", "request not allowed", "overloaded", "529", "500", "502", "503",
        "rate limit", "connection error",
    )
    _RETRY_DELAYS = (10, 30, 60)

    async def ask(self, prompt: str) -> None:
        """Send one user turn and render the full response stream.

        Transient upstream errors (relay 403 bursts, overload, 5xx) are retried
        automatically with backoff; only the final outcome emits turn_end.
        """
        attempt = 0
        self._interrupt_requested = False
        while True:
            await self.client.query(prompt)
            result: ResultMessage | None = None
            async for message in self.client.receive_response():
                if isinstance(message, ResultMessage):
                    result = message  # 先压住，确定不重试再渲染 turn_end
                else:
                    self._dispatch(message)
            if (
                result is not None
                and result.is_error
                and attempt < len(self._RETRY_DELAYS)
                and any(m in str(result.result or "").lower() for m in self._TRANSIENT_MARKERS)
            ):
                delay = self._RETRY_DELAYS[attempt]
                attempt += 1
                self.tui.render_status(
                    f"上游瞬时错误（{str(result.result)[:80]}），"
                    f"{delay}s 后自动重试 {attempt}/{len(self._RETRY_DELAYS)}"
                )
                await asyncio.sleep(delay)
                continue
            if result is not None:
                try:
                    self._last_context = await self.get_context_usage()
                except Exception:  # noqa: BLE001 — 用量获取失败不影响回合结束
                    self._last_context = None
                self._dispatch(result)
            return

    async def get_context_usage(self) -> dict[str, Any]:
        """上下文用量。CLI 对自定义/本地模型一律按 200k 默认窗口上报，
        配置里有后端真实窗口（vLLM max_model_len）时覆盖为真实值。"""
        usage = dict(await self.client.get_context_usage())
        cap = self._context_cap
        if cap and usage.get("maxTokens") and cap < int(usage["maxTokens"]):
            usage["maxTokens"] = cap
            usage["percentage"] = int(usage.get("totalTokens", 0)) / cap * 100
        return usage

    def _dispatch(self, message: Any) -> None:
        if isinstance(message, AssistantMessage):
            for block in message.content:
                if isinstance(block, TextBlock):
                    self.tui.render_assistant_text(block.text)
                elif isinstance(block, ThinkingBlock):
                    self.tui.render_thinking(block.thinking)
                elif isinstance(block, ToolUseBlock):
                    name = self._short_name(block.name)
                    self._tool_names[block.id] = name
                    self.tui.render_tool_use(name, block.input)
        elif isinstance(message, UserMessage):
            content = message.content
            blocks = content if isinstance(content, list) else []
            for block in blocks:
                if isinstance(block, ToolResultBlock):
                    name = self._tool_names.pop(block.tool_use_id, "工具")
                    self.tui.render_tool_result(
                        name, _block_text(block.content), bool(block.is_error)
                    )
        elif isinstance(message, ResultMessage):
            if message.total_cost_usd is not None:
                self.total_cost_usd = message.total_cost_usd
            if message.session_id and message.session_id != self.sdk_session_id:
                self.sdk_session_id = message.session_id
                if self._on_sdk_session:
                    self._on_sdk_session(message.session_id)
            self.tui.render_turn_end(
                message.duration_ms, message.total_cost_usd, self._last_context
            )
            if message.is_error:
                if self._interrupt_requested:
                    self.tui.render_status("⏹ 本轮已中断，可继续输入")
                else:
                    self.tui.render_status(f"本轮出错: {message.result or message.subtype}")
        elif isinstance(message, SystemMessage):
            pass  # init/info noise — mirror nothing

    @staticmethod
    def _short_name(name: str) -> str:
        return name.removeprefix("mcp__optic__")
