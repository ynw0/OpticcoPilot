"""TUI 斜杠命令。

返回值约定（main 循环据此行动）：
- "continue"  命令已处理，继续读输入
- "exit"      退出应用
- "restart"   重启会话（新对话，同一提供方）
- "provider"  重新配置模型提供方并重启会话
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from opticcopilot.app.provider_config import ProviderConfig, save_provider_config
from opticcopilot.app.zemax_status import format_zemax_status, get_zemax_status

if TYPE_CHECKING:
    from opticcopilot.app.sessions import SessionStore
    from opticcopilot.app.tui import TUI

HELP_TEXT = """可用命令：
  /help            显示本帮助
  /model           模型选择列表（↑↓+Enter）；支持思考深度的模型会接着弹深度选择
  /model <名称>    直接热切换模型（不丢当前对话）
  （AI 回合执行中按 Esc 可中断本轮）
  /provider        重新配置模型提供方（Claude 官方 / 自定义端点 / OpenAI 官方 / 本地模型），会开新对话
  /new             开新会话（旧会话保留在历史里）
  /sessions        切换会话（↑↓ 列表，Esc 取消）；/sessions <编号> 直接切换
  /delete          删除历史会话（↑↓ 列表选择，y 确认）；/delete <编号> 直接删；WebUI 悬停 ✕ 同效
  /mcp             查看 MCP 服务器与工具状态
  /zemax           查看 Zemax 连接状态
  /status          查看提供方、模型、上下文用量、Zemax 状态与本会话花费
  /compact         压缩对话历史保留摘要（可附自定义指示：/compact 保留全部设计规格）
  /context         查看上下文构成明细（SDK 官方输出）
  /cost            查看订阅/接口用量与费用（SDK 官方输出）
  /files           列出当前上下文中的文件（SDK 官方输出）
  /exit            退出（exit / quit 也可以）
直接输入文字即与 AI 对话，可随时插话引导设计方向。"""


def _session_desc(s: dict) -> str:
    """选择器里的会话说明：更新时间 + 镜头文件。"""
    parts = [time.strftime("%m-%d %H:%M", time.localtime(s.get("updated_at", 0)))]
    if s.get("active_file"):
        parts.append(str(s["active_file"]))
    return " · ".join(parts)


async def _apply_model(
    target: str, tui: TUI, session: Any, provider: ProviderConfig
) -> None:
    """切换模型（"default"/空 = 端点默认），重建图并保存配置。"""
    model_value = "" if target in ("default", "") else target
    try:
        await session.set_model(model_value or None)
    except Exception as exc:  # noqa: BLE001 — 切换失败如实报告
        tui.render_status(f"切换模型失败: {exc}")
        return
    if provider.mode == "litellm":
        provider.backend["model"] = model_value or "local-model"
    else:
        provider.model = model_value
    save_provider_config(provider)
    shown = model_value or "端点默认"
    tui.bus.emit("provider_status", text=provider.describe(), model=shown)
    tui.render_status(f"✓ 已切换模型: {shown}（当前对话保留）")


async def handle_command(
    line: str,
    tui: TUI,
    session: Any,
    provider: ProviderConfig,
    store: SessionStore | None = None,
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
        if arg:
            await _apply_model(arg, tui, session, provider)
            return "continue"
        known = session.list_models()
        if known and tui.hub is not None and tui.hub.is_tty:
            from opticcopilot.app.model_picker import inline_select

            choices = [(m, m, "当前可用") for m in known]
            choices.append(("__input__", "自定义输入模型名…", ""))
            picked = await inline_select("选择模型", choices, known[0])
            if picked is None:
                tui.render_status("已取消")
                return "continue"
            if picked == "__input__":
                item = await tui.hub.get_input("模型名（留空取消）> ", slash_complete=False)
                if item["kind"] != "text" or not item["text"]:
                    return "continue"
                picked = item["text"]
            await _apply_model(picked, tui, session, provider)
        else:
            cur = provider.model or (provider.backend or {}).get("model") or "?"
            tui.render_status(f"当前模型: {cur}。切换: /model <模型名>")
        return "continue"

    if cmd == "/provider":
        return "provider"

    if cmd in ("/new", "/clear"):
        return "restart"

    if cmd == "/compact":
        tui.render_status("正在压缩对话历史…")
        tui.render_status(await session.compact(arg))
        return "continue"

    if cmd == "/files":
        tui.render_status("/files 是旧 SDK 引擎命令；LangGraph 模式下不适用。")
        return "continue"

    if cmd in ("/status", "/context", "/cost"):
        lines = [f"提供方: {provider.describe()}"]
        if provider.effort:
            lines.append(f"思考深度: {provider.effort}")
        try:
            usage = await session.get_context_usage()
            lines.append(f"模型: {usage['model']}")
            lines.append(
                f"上下文: {usage['totalTokens']:,} / {usage['maxTokens']:,} tokens"
                f" ({usage['percentage']:.1f}%)"
            )
        except Exception as exc:  # noqa: BLE001
            lines.append(f"上下文用量获取失败: {exc}")
        lines.append(format_zemax_status(await get_zemax_status()))
        if session.total_cost_usd is not None:
            lines.append(f"本会话花费: ${session.total_cost_usd:.4f}")
        tui.render_status("\n".join(lines))
        return "continue"

    if cmd == "/zemax":
        tui.render_status(format_zemax_status(await get_zemax_status()))
        return "continue"

    if cmd in ("/mcp", "/tools"):
        try:
            status = await session.mcp_status()
        except Exception as exc:  # noqa: BLE001
            tui.render_status(f"工具状态获取失败: {exc}")
            return "continue"
        tui.render_status(
            f"引擎: {status['engine']}\n"
            f"工具总数: {status['tools_total']}（{status['write_gated']} 个写操作需确认）"
        )
        return "continue"

    if cmd == "/sessions":
        if store is None:
            tui.render_status("会话存储不可用")
            return "continue"
        sessions = store.list()
        if not arg and tui.hub is not None and tui.hub.is_tty:
            from opticcopilot.app.model_picker import inline_select

            choices = [(s["id"], s["title"], _session_desc(s)) for s in sessions]
            picked = await inline_select("切换会话", choices, store.current_id or "")
            if picked is None or picked == store.current_id:
                tui.render_status("已取消" if picked is None else "已经在该会话中")
                return "continue"
            return f"switch:{picked}"
        if not arg:
            lines = []
            for i, s in enumerate(sessions, 1):
                mark = "→" if s["is_current"] else " "
                lens = f"  [{s['active_file']}]" if s.get("active_file") else ""
                lines.append(f"{mark} {i}. {s['title']}{lens}")
            lines.append("切换: /sessions <编号>")
            tui.render_status("\n".join(lines))
            return "continue"
        if arg.isdigit() and 1 <= int(arg) <= len(sessions):
            target = sessions[int(arg) - 1]
            if target["is_current"]:
                tui.render_status("已经在该会话中")
                return "continue"
            return f"switch:{target['id']}"
        tui.render_status(f"无效编号: {arg}")
        return "continue"

    if cmd == "/delete":
        if store is None:
            tui.render_status("会话存储不可用")
            return "continue"
        sessions = store.list()
        target = None
        if arg:
            if arg.isdigit() and 1 <= int(arg) <= len(sessions):
                target = sessions[int(arg) - 1]
            else:
                tui.render_status(f"无效编号: {arg}（编号见 /sessions）")
                return "continue"
        elif tui.hub is not None and tui.hub.is_tty:
            from opticcopilot.app.model_picker import inline_select

            candidates = [s for s in sessions if not s["is_current"]]
            if not candidates:
                tui.render_status("没有可删除的历史会话（当前会话不可删）")
                return "continue"
            choices = [(s["id"], s["title"], _session_desc(s)) for s in candidates]
            picked = await inline_select("删除会话", choices, candidates[0]["id"])
            if picked is None:
                tui.render_status("已取消")
                return "continue"
            target = next(s for s in candidates if s["id"] == picked)
        else:
            tui.render_status("用法: /delete <编号>（编号见 /sessions）")
            return "continue"
        if target["is_current"]:
            tui.render_status("当前会话不可删除——先 /new 或切到其他会话")
            return "continue"
        item = await tui.hub.get_input(
            f"确认删除「{target['title']}」？[y/N]> ", slash_complete=False
        )
        if item.get("kind") == "text" and item.get("text", "").strip().lower() in ("y", "yes", "是"):
            store.delete(target["id"])
            tui.render_status(f"✓ 已删除会话: {target['title']}")
            tui.bus.emit("sessions_list", sessions=store.list())
        else:
            tui.render_status("已取消")
        return "continue"

    tui.render_status(f"未知命令: {cmd}（/help 查看可用命令）")
    return "continue"
