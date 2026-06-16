"""首次启动的模型提供方配置向导（终端交互）。"""

from __future__ import annotations

import asyncio
import json
import os
import urllib.request
from typing import Any

from rich.console import Console
from rich.panel import Panel

from opticcopilot.app.provider_config import (
    ProviderConfig,
    is_direct_host,
    save_provider_config,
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


# 各推理后端在 /models 响应里暴露上下文窗口的字段名各不相同；按优先级取第一个命中。
# loaded_* 优先于 max_*：LM Studio 实际可用窗口取决于加载时设的 loaded_context_length。
_CONTEXT_WINDOW_FIELDS = (
    "loaded_context_length",  # LM Studio 当前加载实例的真实窗口
    "max_context_length",     # LM Studio 模型上限
    "max_model_len",          # vLLM
    "context_length",         # 部分 OpenAI 兼容服务
    "context_window",
)


def _read_context_window(model: dict) -> int | None:
    for field in _CONTEXT_WINDOW_FIELDS:
        value = model.get(field)
        if value:
            return int(value)
    return None


def _http_get_json(url: str, headers: dict[str, str], timeout: int = 10) -> Any:
    req = urllib.request.Request(url)
    for key, value in headers.items():
        req.add_header(key, value)
    # 本机/局域网端点必须绕过系统代理（Clash 等会截走请求返回 502）
    opener = (
        urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if is_direct_host(url)
        else urllib.request.build_opener()
    )
    with opener.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


async def _fetch_models(models_url: str, headers: dict[str, str]) -> list[dict]:
    """拉取模型列表（OpenAI/Anthropic 兼容的 GET …/models）。失败抛异常。

    返回 [{"id": ..., "context_window": int|None}]；从 _CONTEXT_WINDOW_FIELDS
    里识别后端暴露的真实上下文窗口（不同后端字段名不同，识别不到则为 None）。
    """

    def _get() -> list[dict]:
        payload = _http_get_json(models_url, headers)
        models = [
            {"id": str(m["id"]), "context_window": _read_context_window(m)}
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


async def _resolve_context_window(
    console: Console, hub: Any, models: list[dict], model_id: str
) -> int | None:
    """确定上下文窗口：先用 /models 自带字段（generic，见 _CONTEXT_WINDOW_FIELDS），
    取不到再让用户手动填。本地小模型（如 gemma 4096）若按默认 200k 处理，压缩永不
    触发、会溢出真实窗口报错，故鼓励手动给真实值。"""
    picked = next((m for m in models if m["id"] == model_id), None)
    context_window = (picked or {}).get("context_window")
    if context_window:
        console.print(f"[green]✓ 模型上下文窗口: {context_window:,} tokens（自动读取）[/]")
        return context_window
    manual = await _ask(
        console,
        "未能自动获取上下文窗口，手动输入 token 数（不确定填 - 用默认 200000）",
        default="-", hub=hub,
    )
    if manual != "-" and manual.isdigit() and int(manual) > 0:
        console.print(f"[green]✓ 上下文窗口（手动）: {int(manual):,} tokens[/]")
        return int(manual)
    console.print("[dim]按默认 200,000 处理[/]")
    return None


async def _configure_openai_compatible(
    console: Console, hub: Any, *, backend_type: str, backend_base: str, backend_key: str,
    model_hint: str,
) -> ProviderConfig:
    """通用 OpenAI 兼容端点配置（官方 OpenAI / vLLM / SGLang / LM Studio 一视同仁）。

    LangGraph 用 ChatOpenAI 直连，mode 沿用 ``litellm`` 仅作内部判别值。
    """
    backend_base = backend_base.rstrip("/")
    headers = {"Authorization": f"Bearer {backend_key}"} if backend_key else {}
    try:
        models = await _fetch_models(backend_base + "/models", headers)
    except Exception as exc:  # noqa: BLE001 — 拉不到列表退回手动输入
        console.print(f"[yellow]获取模型列表失败（{exc}），请手动输入[/]")
        models = []
    if models:
        model = await _pick_model(console, hub, "选择模型", models)
    else:
        model = await _ask(console, f"模型名（如 {model_hint}）", hub=hub)
    context_window = await _resolve_context_window(console, hub, models, model)
    return ProviderConfig(
        mode="litellm",
        base_url=backend_base,
        auth_token=backend_key,
        model=model,
        backend={
            "type": backend_type,
            "base_url": backend_base,
            "model": model,
            "api_key": backend_key,
            **({"context_window": context_window} if context_window else {}),
        },
    )


async def run_provider_wizard(console: Console, hub: Any = None) -> ProviderConfig:
    """交互式配置模型提供方，保存并返回配置。"""
    console.print(Panel.fit(
        "[bold]模型提供方配置[/]\n"
        "1. [bold cyan]Claude 官方[/] — 官方 Anthropic API，需 API key（开发/验证推荐）\n"
        "2. [bold]自定义 Anthropic 兼容端点[/] — 填 base_url / token / 模型名\n"
        "3. [bold]OpenAI / ChatGPT 官方[/] — 官方 api.openai.com，需 API key\n"
        "4. [bold]本地模型 (OpenAI 兼容直连)[/] — vLLM / SGLang / LM Studio / 其它兼容端点",
        border_style="cyan",
        title="首次配置",
    ))

    choice = await _ask(console, "选择提供方 (1/2/3/4)", default="1", hub=hub)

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
        base_url = await _ask(
            console, "OpenAI API base_url", default="https://api.openai.com/v1", hub=hub
        )
        api_key = await _ask(console, "OpenAI API key", hub=hub)
        config = await _configure_openai_compatible(
            console, hub, backend_type="openai", backend_base=base_url,
            backend_key=api_key, model_hint="gpt-4o",
        )
    elif choice == "4":
        backend_type = (await _ask(
            console, "后端类型 (vllm / sglang / lmstudio / openai-compatible)",
            default="vllm", hub=hub,
        )).lower()
        # LM Studio 默认 1234，其余 OpenAI 兼容服务默认 8000
        default_base = "http://127.0.0.1:1234/v1" if backend_type == "lmstudio" else "http://127.0.0.1:8000/v1"
        backend_base = await _ask(
            console, "后端地址（本机如 http://127.0.0.1:8000/v1，服务器如 http://192.168.1.50:8000/v1）",
            default=default_base, hub=hub,
        )
        backend_key = await _ask(
            console, "后端 API Key（无鉴权的本地服务输入 - 跳过）", default="-", hub=hub
        )
        backend_key = "" if backend_key == "-" else backend_key
        config = await _configure_openai_compatible(
            console, hub, backend_type=backend_type, backend_base=backend_base,
            backend_key=backend_key, model_hint="Qwen/Qwen3-32B",
        )
    else:
        env_key = os.environ.get("ANTHROPIC_API_KEY", "")
        prompt = "Anthropic API key" + ("（留空用环境变量 ANTHROPIC_API_KEY）" if env_key else "")
        api_key = await _ask(console, prompt, default="-" if env_key else "", hub=hub)
        api_key = "" if api_key == "-" else api_key
        model = await _ask(console, "模型名", default="claude-opus-4-8", hub=hub)
        config = ProviderConfig(mode="claude", auth_token=api_key, model=model)

    save_provider_config(config)
    console.print(f"[green]✓ 已保存模型提供方: {config.describe()}[/]\n")
    return config
