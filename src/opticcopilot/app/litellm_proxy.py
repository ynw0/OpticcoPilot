"""LiteLLM Proxy 守护：litellm 模式下自动探活并拉起本地 proxy。

应用启动和每次会话重建时调用 ``ensure_proxy``：proxy 已在跑则直接复用
（应用重启也复用），没在跑则后台拉起并等就绪。proxy 进程不随应用退出，
日志写 ``logs/litellm_proxy.log``。
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from opticcopilot.app.provider_config import (
    LITELLM_CONFIG_PATH,
    REPO_ROOT,
    ProviderConfig,
    is_direct_host,
)

LOG_PATH = REPO_ROOT / "logs" / "litellm_proxy.log"
_START_TIMEOUT_S = 90  # 冷启动导入 litellm 依赖较慢，放宽


def _probe(base_url: str, token: str = "") -> bool:
    """GET {base}/models 探活（OpenAI 兼容端点通用）。

    本机/局域网地址直连；公网端点按系统代理设置访问——与 litellm 实际
    调用时的网络路径保持一致，探活结果才有意义。
    """
    url = base_url.rstrip("/")
    if not url.endswith("/v1"):
        url += "/v1"
    req = urllib.request.Request(url + "/models")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if is_direct_host(url):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    else:
        opener = urllib.request.build_opener()
    try:
        with opener.open(req, timeout=3) as resp:
            json.loads(resp.read().decode("utf-8"))
        return True
    except Exception:  # noqa: BLE001
        return False


async def ensure_proxy(provider: ProviderConfig, status: Callable[[str], Any]) -> bool:
    """确保 litellm 模式下 proxy 可用；返回是否就绪。非 litellm 模式恒 True。"""
    if provider.mode != "litellm":
        return True
    if await asyncio.to_thread(_probe, provider.base_url, provider.auth_token):
        return True

    backend = provider.backend or {}
    backend_base = backend.get("base_url", "")
    if backend_base and not await asyncio.to_thread(
        _probe, backend_base, backend.get("api_key", "")
    ):
        status(
            f"⚠ 后端 {backend_base} 不可达——请确认推理服务在运行且网络可达"
            "（本机 LM Studio / 服务器 vLLM、SGLang 等），再发消息即可自动重试"
        )
        return False

    if not LITELLM_CONFIG_PATH.exists():
        status("LiteLLM 配置不存在，请运行 /provider 重新配置本地提供方")
        return False
    try:
        import litellm  # noqa: F401
    except ImportError:
        status(
            "litellm 未安装，无法自动启动 proxy。安装:\n"
            '  .venv\\Scripts\\python.exe -m pip install --no-index '
            '--find-links wheelhouse "litellm[proxy]"'
        )
        return False

    port = backend.get("proxy_port", "4000")
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    status(f"LiteLLM Proxy 未运行，正在自动启动（日志: {LOG_PATH}）…")
    # proxy 调本机/局域网后端必须绕过系统代理（Clash 等会截走返回 502）；
    # 公网后端不加 NO_PROXY，按系统代理设置走
    env = dict(os.environ)
    direct_hosts = ["127.0.0.1", "localhost"]
    if backend_base and is_direct_host(backend_base):
        direct_hosts.append(urlparse(backend_base).hostname or "")
    no_proxy = ",".join(
        p for p in [env.get("NO_PROXY", ""), *direct_hosts] if p
    )
    env["NO_PROXY"] = env["no_proxy"] = no_proxy
    env["PYTHONUTF8"] = "1"  # litellm 按系统编码(GBK)读 YAML，配置是 UTF-8——强制 UTF-8
    # litellm 包没有 __main__，必须经 console script（litellm.exe）或 proxy_cli 模块启动
    exe = Path(sys.executable).with_name("litellm.exe" if sys.platform == "win32" else "litellm")
    launcher = [str(exe)] if exe.exists() else [sys.executable, "-m", "litellm.proxy.proxy_cli"]
    with open(LOG_PATH, "a", encoding="utf-8") as log_file:
        subprocess.Popen(
            [
                *launcher,
                "--config", str(LITELLM_CONFIG_PATH),
                "--port", str(port), "--host", "127.0.0.1",
            ],
            stdout=log_file, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            env=env, cwd=str(REPO_ROOT),
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0,
        )
    for elapsed in range(1, _START_TIMEOUT_S + 1):
        await asyncio.sleep(1)
        if await asyncio.to_thread(_probe, provider.base_url, provider.auth_token):
            status(
                f"✓ LiteLLM Proxy 已就绪: {provider.base_url}"
                "（退出应用后保持运行，下次直接复用）"
            )
            return True
        if elapsed % 15 == 0:
            status(f"仍在启动…（{elapsed}s，首次冷启动较慢）")
    status(f"LiteLLM Proxy {_START_TIMEOUT_S}s 内未就绪，查看日志排查: {LOG_PATH}")
    return False
