"""Agent session: wires the Claude Agent SDK to the TUI and event bus."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    SystemMessage,
    TextBlock,
    ThinkingBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)

from opticcopilot.app.mcp_bridge import build_mcp_server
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
        server, tool_names = build_mcp_server(tui.ask_user)
        self.options = ClaudeAgentOptions(
            system_prompt=_PROMPT_PATH.read_text(encoding="utf-8"),
            mcp_servers={"optic": server},
            allowed_tools=tool_names + ["Read", "Glob", "Grep"],
            permission_mode="bypassPermissions",
            cwd=str(repo_root),
            setting_sources=[],
            env=provider.sdk_env(),
            model=provider.sdk_model(),
            resume=resume,
        )
        self.client = ClaudeSDKClient(self.options)
        self._tool_names: dict[str, str] = {}
        self.total_cost_usd: float | None = None
        self.sdk_session_id: str | None = None
        self._on_sdk_session = on_sdk_session  # callback(sdk_session_id)

    async def __aenter__(self) -> OpticSession:
        await self.client.connect()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.client.disconnect()

    async def ask(self, prompt: str) -> None:
        """Send one user turn and render the full response stream."""
        await self.client.query(prompt)
        async for message in self.client.receive_response():
            self._dispatch(message)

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
            self.tui.render_turn_end(message.duration_ms, message.total_cost_usd)
            if message.is_error:
                self.tui.render_status(f"本轮出错: {message.result or message.subtype}")
        elif isinstance(message, SystemMessage):
            pass  # init/info noise — mirror nothing

    @staticmethod
    def _short_name(name: str) -> str:
        return name.removeprefix("mcp__optic__")
