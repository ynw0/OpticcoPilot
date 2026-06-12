"""首次启动的模型提供方配置向导（终端交互）。"""

from __future__ import annotations

import asyncio
import json
import secrets
import urllib.request
from typing import Any

from rich.console import Console
from rich.panel import Panel

from opticcopilot.app.provider_config import (
    ProviderConfig,
    is_direct_host,
    save_provider_config,
    write_litellm_config,
)

_PICK_CUSTOM = "__custom__"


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


async def _fetch_models(models_url: str, headers: dict[str, str]) -> list[dict]:
    """拉取模型列表（OpenAI/Anthropic 兼容的 GET …/models）。失败抛异常。

    返回 [{"id": ..., "context_window": int|None}]；vLLM 在响应里带
    max_model_len，顺手读出真实上下文窗口（其他后端无此字段则为 None）。
    """
    req = urllib.request.Request(models_url)
    for key, value in headers.items():
        req.add_header(key, value)

    def _get() -> list[dict]:
        if is_direct_host(models_url):
            # 本机/局域网端点必须绕过系统代理（Clash 等会截走请求返回 502）
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        else:
            opener = urllib.request.build_opener()
        with opener.open(req, timeout=10) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        models = [
            {"id": str(m["id"]), "context_window": m.get("max_model_len") or None}
            for m in payload.get("data", [])
            if isinstance(m, dict) and m.get("id")
        ]
        if not models:
            raise ValueError("端点返回的模型列表为空")
        return models

    return await asyncio.to_thread(_get)


async def _pick_model(
    console: Console,
    hub: Any,
    title: str,
    models: list[dict],
    allow_default: bool = False,
) -> str:
    """从拉取的模型列表中选一个；allow_default 时可返回 "" 表示端点默认。"""
    choices: list[tuple[str, str, str]] = []
    if allow_default:
        choices.append(("", "端点默认", "不指定模型，由端点决定"))
    choices += [
        (m["id"], m["id"],
         f"上下文 {m['context_window']:,}" if m.get("context_window") else "")
        for m in models
    ]
    choices.append((_PICK_CUSTOM, "自定义输入模型名…", ""))

    picked: str | None
    if hub is not None and hub.is_tty:
        from opticcopilot.app.model_picker import inline_select

        picked = await inline_select(title, choices, models[0]["id"])
    else:
        lines = [title] + [f"  {i}. {label}" for i, (_, label, _) in enumerate(choices, 1)]
        lines.append("输入编号选择，或直接输入模型名")
        console.print("\n".join(lines))
        raw = await _ask(console, "选择", hub=hub)
        if raw.isdigit() and 1 <= int(raw) <= len(choices):
            picked = choices[int(raw) - 1][0]
        else:
            picked = raw
    if picked == _PICK_CUSTOM or picked is None:
        return await _ask(console, "模型名", hub=hub)
    return picked


async def run_provider_wizard(console: Console, hub: Any = None) -> ProviderConfig:
    """交互式配置模型提供方，保存并返回配置。"""
    console.print(Panel.fit(
        "[bold]模型提供方配置[/]\n"
        "1. [bold cyan]Claude 官方[/] — 使用本机 claude CLI 登录凭据（开发/验证推荐）\n"
        "2. [bold]自定义 Anthropic 兼容端点[/] — 填 base_url / token / 模型名\n"
        "3. [bold]OpenAI 兼容后端 (经 LiteLLM Proxy)[/] — 本机 LM Studio / 服务器 vLLM、SGLang 等",
        border_style="cyan",
        title="首次配置",
    ))

    choice = await _ask(console, "选择提供方 (1/2/3)", default="1", hub=hub)

    if choice == "2":
        base_url = (await _ask(
            console, "Anthropic 兼容端点 base_url（如 https://api.example.com）", hub=hub
        )).rstrip("/")
        auth_token = await _ask(console, "认证 token", hub=hub)
        try:
            models = await _fetch_models(
                f"{base_url}/v1/models",
                {
                    "x-api-key": auth_token,
                    "Authorization": f"Bearer {auth_token}",
                    "anthropic-version": "2023-06-01",
                },
            )
        except Exception as exc:  # noqa: BLE001 — 拉不到列表退回手动输入
            console.print(f"[yellow]获取模型列表失败（{exc}），请手动输入[/]")
            models = []
        if models:
            model = await _pick_model(console, hub, "选择模型", models, allow_default=True)
        else:
            model = await _ask(console, "模型名（输入 - 表示用端点默认）", default="-", hub=hub)
            model = "" if model == "-" else model
        config = ProviderConfig(
            mode="custom",
            base_url=base_url,
            auth_token=auth_token,
            model=model,
        )
    elif choice == "3":
        backend_type = (await _ask(
            console, "后端类型 (vllm / sglang / openai-compatible)", default="vllm", hub=hub
        )).lower()
        backend_base = await _ask(
            console, "后端 OpenAI 兼容地址（本机如 http://127.0.0.1:8000/v1，服务器如 http://192.168.1.50:8000/v1）",
            default="http://127.0.0.1:8000/v1", hub=hub,
        )
        backend_key = await _ask(
            console, "后端 API Key（无鉴权的 vLLM/SGLang 输入 - 跳过）", default="-", hub=hub
        )
        backend_key = "" if backend_key == "-" else backend_key
        try:
            models = await _fetch_models(
                backend_base.rstrip("/") + "/models",
                {"Authorization": f"Bearer {backend_key}"} if backend_key else {},
            )
        except Exception as exc:  # noqa: BLE001
            console.print(f"[yellow]获取模型列表失败（{exc}），请手动输入[/]")
            models = []
        if models:
            backend_model = await _pick_model(console, hub, "选择后端模型", models)
        else:
            backend_model = await _ask(console, "后端模型名（如 Qwen/Qwen3-32B）", hub=hub)
        # vLLM 响应带 max_model_len——读出真实上下文窗口，用于压缩阈值与用量显示
        picked = next((m for m in models if m["id"] == backend_model), None)
        context_window = (picked or {}).get("context_window")
        if context_window:
            console.print(f"[green]✓ 模型上下文窗口: {context_window:,} tokens（自动读取）[/]")
        else:
            console.print("[dim]端点未提供上下文窗口信息，按默认 200,000 处理[/]")
        proxy_port = await _ask(console, "LiteLLM Proxy 端口", default="4000", hub=hub)
        master_key = f"sk-opticcopilot-{secrets.token_hex(8)}"
        config_path = write_litellm_config(
            backend_type, backend_base, backend_model, master_key,
            backend_api_key=backend_key,
        )
        config = ProviderConfig(
            mode="litellm",
            base_url=f"http://127.0.0.1:{proxy_port}",
            auth_token=master_key,
            model="local-model",
            backend={
                "type": backend_type,
                "base_url": backend_base,
                "model": backend_model,
                "api_key": backend_key,
                "proxy_port": proxy_port,
                **({"context_window": context_window} if context_window else {}),
            },
        )
        console.print(Panel.fit(
            f"已生成 LiteLLM 配置: [bold]{config_path}[/]\n"
            f"proxy 会随应用自动启动（监听 127.0.0.1:{proxy_port}），无需手动操作；\n"
            f"前提是后端推理服务（本机 LM Studio / 服务器 vLLM 等）已在运行。",
            border_style="yellow",
        ))
    else:
        config = ProviderConfig(mode="claude")

    save_provider_config(config)
    console.print(f"[green]✓ 已保存模型提供方: {config.describe()}[/]\n")
    return config
