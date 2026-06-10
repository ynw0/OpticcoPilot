"""首次启动的模型提供方配置向导（终端交互）。"""

from __future__ import annotations

import asyncio
import secrets
from typing import Any

from rich.console import Console
from rich.panel import Panel

from opticcopilot.app.provider_config import (
    ProviderConfig,
    save_provider_config,
    write_litellm_config,
)


async def _ask(console: Console, prompt: str, default: str = "", hub: Any = None) -> str:
    suffix = f" [dim](默认 {default})[/]" if default else ""
    while True:
        if hub is not None:
            # InputHub 启动后终端输入由它独占；向导输入也必须经它（WebUI 亦可作答）
            plain = f"{prompt}（默认 {default}）> " if default else f"{prompt}> "
            item = await hub.get_input(plain, slash_complete=False)
            while item["kind"] != "text":
                item = await hub.get_input(plain, slash_complete=False)
            value = item["text"].strip()
        else:
            value = (await asyncio.to_thread(console.input, f"[bold yellow]{prompt}{suffix}> [/]")).strip()
        if value:
            return value
        if default:
            return default


async def run_provider_wizard(console: Console, hub: Any = None) -> ProviderConfig:
    """交互式配置模型提供方，保存并返回配置。"""
    console.print(Panel.fit(
        "[bold]模型提供方配置[/]\n"
        "1. [bold cyan]Claude 官方[/] — 使用本机 claude CLI 登录凭据（开发/验证推荐）\n"
        "2. [bold]自定义 Anthropic 兼容端点[/] — 填 base_url / token / 模型名\n"
        "3. [bold]本地模型 (LiteLLM Proxy)[/] — 接 vLLM / SGLang 等 OpenAI 兼容服务",
        border_style="cyan",
        title="首次配置",
    ))

    choice = await _ask(console, "选择提供方 (1/2/3)", default="1")

    if choice == "2":
        base_url = await _ask(console, "Anthropic 兼容端点 base_url（如 https://api.example.com）")
        auth_token = await _ask(console, "认证 token")
        model = await _ask(console, "模型名（输入 - 表示用端点默认）", default="-")
        config = ProviderConfig(
            mode="custom",
            base_url=base_url.rstrip("/"),
            auth_token=auth_token,
            model="" if model == "-" else model,
        )
    elif choice == "3":
        backend_type = (await _ask(console, "后端类型 (vllm / sglang / openai-compatible)", default="vllm")).lower()
        backend_base = await _ask(
            console, "后端 OpenAI 兼容地址（如 http://127.0.0.1:8000/v1）",
            default="http://127.0.0.1:8000/v1",
        )
        backend_model = await _ask(console, "后端模型名（如 Qwen/Qwen3-32B）")
        proxy_port = await _ask(console, "LiteLLM Proxy 端口", default="4000")
        master_key = f"sk-opticcopilot-{secrets.token_hex(8)}"
        config_path = write_litellm_config(backend_type, backend_base, backend_model, master_key)
        config = ProviderConfig(
            mode="litellm",
            base_url=f"http://127.0.0.1:{proxy_port}",
            auth_token=master_key,
            model="local-model",
            backend={
                "type": backend_type,
                "base_url": backend_base,
                "model": backend_model,
                "proxy_port": proxy_port,
            },
        )
        console.print(Panel.fit(
            f"已生成 LiteLLM 配置: [bold]{config_path}[/]\n"
            f"启动应用前先在另一个终端运行: [bold cyan].\\scripts\\start_litellm.ps1[/]\n"
            f"（首次会自动安装 litellm\\[proxy]；proxy 监听 127.0.0.1:{proxy_port}）",
            border_style="yellow",
        ))
    else:
        config = ProviderConfig(mode="claude")

    save_provider_config(config)
    console.print(f"[green]✓ 已保存模型提供方: {config.describe()}[/]\n")
    return config
