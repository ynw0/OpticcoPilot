"""LiteLLM Proxy 守护：litellm 模式下自动探活并拉起本地 proxy。

应用启动和每次会话重建时调用 ``ensure_proxy``：proxy 已在跑则直接复用
（应用重启也复用），没在跑则后台拉起并等就绪。proxy 进程不随应用退出，
日志写 ``logs/litellm_proxy.log``。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import signal
import socket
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
META_PATH = REPO_ROOT / "logs" / "litellm_proxy.meta.json"  # 我们拉起的 proxy: pid+配置指纹
_START_TIMEOUT_S = 90  # 冷启动导入 litellm 依赖较慢，放宽


def _fingerprint(port: str) -> str:
    """当前 litellm 配置的指纹；配置或端口变了指纹就变。"""
    try:
        digest = hashlib.sha256(LITELLM_CONFIG_PATH.read_bytes()).hexdigest()[:16]
    except OSError:
        digest = "missing"
    return f"{digest}:{port}"


def _load_meta() -> dict[str, Any] | None:
    try:
        return json.loads(META_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _port_open(port: str) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=1):
            return True
    except OSError:
        return False


async def _stop_stale_proxy(port: str, status: Callable[[str], Any]) -> bool:
    """按 meta 里记录的 pid 停掉旧 proxy；返回端口是否已释放。"""
    meta = _load_meta()
    pid = (meta or {}).get("pid")
    if not pid:
        status(
            f"⚠ 端口 {port} 被占用但不是本应用启动的 proxy——"
            f"请手动停掉占用进程，或 /provider 换一个端口"
        )
        return False
    status("检测到 proxy 配置已变更，正在重启旧 proxy…")
    try:
        os.kill(int(pid), signal.SIGTERM)
    except OSError:
        pass  # 进程已不存在
    for _ in range(20):
        await asyncio.sleep(0.5)
        if not _port_open(port):
            META_PATH.unlink(missing_ok=True)
            return True
    status(f"旧 proxy（pid={pid}）未能停止，请手动结束该进程后重试")
    return False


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
    """确保 litellm 模式下 proxy 以**当前配置**运行；返回是否就绪。非 litellm 模式恒 True。

    /provider 重新配置后（master_key/后端/模型变了），跑着的旧 proxy 必须重启，
    否则请求会打到旧后端或被旧 key 拒绝。靠 META_PATH 里的 pid+指纹识别与回收。
    """
    if provider.mode != "litellm":
        return True
    backend = provider.backend or {}
    port = str(backend.get("proxy_port", "4000"))
    fingerprint = _fingerprint(port)

    if await asyncio.to_thread(_probe, provider.base_url, provider.auth_token):
        meta = _load_meta()
        if meta is None or meta.get("fingerprint") == fingerprint:
            # 无 meta = 我们启动 meta 机制前/手动启动的 proxy；key 能对上说明配置同代
            return True
        if not await _stop_stale_proxy(port, status):  # 配置已变：重启
            return False
    elif _port_open(port):
        # 端口活着但鉴权失败 = 旧配置的 proxy（典型：向导重跑换了 master_key）
        if not await _stop_stale_proxy(port, status):
            return False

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
        proc = subprocess.Popen(
            [
                *launcher,
                "--config", str(LITELLM_CONFIG_PATH),
                "--port", str(port), "--host", "127.0.0.1",
            ],
            stdout=log_file, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            env=env, cwd=str(REPO_ROOT),
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0,
        )
    META_PATH.write_text(
        json.dumps({"pid": proc.pid, "fingerprint": fingerprint}), encoding="utf-8"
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
