"""TUI 斜杠命令。

返回值约定（main 循环据此行动）：
- "continue"  命令已处理，继续读输入
- "exit"      退出应用
- "restart"   重启会话（新对话，同一提供方）
- "provider"  重新配置模型提供方并重启会话
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from opticcopilot.app.provider_config import ProviderConfig, save_provider_config

if TYPE_CHECKING:
    from opticcopilot.app.agent import OpticSession
    from opticcopilot.app.tui import TUI

HELP_TEXT = """可用命令：
  /help            显示本帮助
  /model           查看当前模型
  /model <名称>    热切换模型（不丢当前对话），如 /model claude-sonnet-4-6
  /provider        重新配置模型提供方（官方 Claude / 自定义端点 / 本地 LiteLLM），会开新对话
  /new             开启新对话（清空上下文）
  /status          查看提供方、模型、上下文用量与本会话花费
  /exit            退出（exit / quit 也可以）
直接输入文字即与 AI 对话，可随时插话引导设计方向。"""


async def handle_command(
    line: str,
    tui: TUI,
    session: OpticSession,
    provider: ProviderConfig,
) -> str:
    parts = line.split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd in ("/exit", "/quit"):
        return "exit"

    if cmd == "/help":
        tui.render_status(HELP_TEXT)
        return "continue"

    if cmd == "/model":
        if not arg:
            current = provider.model or "（提供方默认）"
            tui.render_status(f"当前模型: {current} | 提供方: {provider.describe()}\n"
                              f"切换: /model <模型名>")
            return "continue"
        try:
            await session.client.set_model(arg)
        except Exception as exc:  # noqa: BLE001 — 切换失败如实报告
            tui.render_status(f"切换模型失败: {exc}")
            return "continue"
        provider.model = arg
        save_provider_config(provider)
        tui.render_status(f"✓ 已切换模型: {arg}（当前对话保留）")
        return "continue"

    if cmd == "/provider":
        return "provider"

    if cmd in ("/new", "/clear"):
        return "restart"

    if cmd in ("/status", "/context", "/cost"):
        lines = [f"提供方: {provider.describe()}"]
        try:
            usage = await session.client.get_context_usage()
            lines.append(f"模型: {usage['model']}")
            lines.append(
                f"上下文: {usage['totalTokens']:,} / {usage['maxTokens']:,} tokens"
                f" ({usage['percentage']:.1f}%)"
            )
        except Exception as exc:  # noqa: BLE001
            lines.append(f"上下文用量获取失败: {exc}")
        if session.total_cost_usd is not None:
            lines.append(f"本会话花费: ${session.total_cost_usd:.4f}")
        tui.render_status("\n".join(lines))
        return "continue"

    tui.render_status(f"未知命令: {cmd}（/help 查看可用命令）")
    return "continue"
