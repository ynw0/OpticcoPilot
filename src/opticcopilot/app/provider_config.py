"""模型提供方配置。

三种模式：
- ``claude``  官方 Claude（Anthropic API）——开发/验证默认。
- ``custom``  自定义 Anthropic 兼容端点（base_url + auth_token + 模型名）。
- ``litellm`` OpenAI 兼容后端（vLLM / SGLang 等），LangGraph 引擎用 ChatOpenAI
  直连，无 proxy。模式名沿用 ``litellm`` 仅作内部判别值（兼容已存配置）。

配置持久化在 ``configs/model_provider.json``。
"""

from __future__ import annotations

import ipaddress
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parents[3]
CONFIG_PATH = REPO_ROOT / "configs" / "model_provider.json"


def is_direct_host(url: str) -> bool:
    """本机/局域网地址须绕过系统代理（Clash 等会截走或拒转内网请求）。

    判定：回环/私有 IP、无点号的内网主机名、.local/.lan/.internal 后缀。
    公网域名返回 False（按系统代理设置访问）。
    """
    host = (urlparse(url).hostname or "").lower()
    if not host:
        return False
    if host == "localhost" or "." not in host:
        return True
    if host.endswith((".local", ".lan", ".internal")):
        return True
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    return addr.is_private or addr.is_loopback or addr.is_link_local


@dataclass
class ProviderConfig:
    mode: str = "claude"  # claude | custom | litellm
    base_url: str = ""
    auth_token: str = ""
    model: str = ""  # 留空 = 端点默认模型
    effort: str = ""  # 思考深度（low/medium/high/xhigh/max），留空 = 端点默认
    # litellm 模式下记录后端信息（含 context_window: int），用于展示与 ChatOpenAI 直连
    backend: dict = field(default_factory=dict)

    def endpoint_url(self) -> str:
        """实际要连的后端地址：litellm 取 backend.base_url，其余取 base_url。"""
        if self.mode == "litellm":
            return (self.backend or {}).get("base_url", "")
        return self.base_url

    def apply_proxy_bypass(self) -> None:
        """本机/局域网后端：把其 host 加进进程级 NO_PROXY，避免系统 HTTP 代理
        （Clash 等）截走请求返回 502。langchain 底层 httpx 按 trust_env 读 NO_PROXY，
        故在建模型前设进程环境变量即可生效（旧 SDK 经子进程 env 注入，现在直连）。"""
        url = self.endpoint_url()
        if not url or not is_direct_host(url):
            return
        host = urlparse(url).hostname or ""
        existing = os.environ.get("NO_PROXY", "").split(",")
        entries = [p for p in (*existing, "127.0.0.1", "localhost", host) if p]
        no_proxy = ",".join(dict.fromkeys(entries))  # 去重保序
        os.environ["NO_PROXY"] = os.environ["no_proxy"] = no_proxy

    def context_window(self) -> int | None:
        """后端真实上下文窗口（配置向导从 vLLM max_model_len 读取），未知为 None。"""
        value = self.backend.get("context_window") if self.backend else None
        return int(value) if value else None

    def describe(self) -> str:
        if self.mode == "claude":
            return "Claude 官方模型（Anthropic API）"
        if self.mode == "litellm":
            # LangGraph 引擎用 ChatOpenAI 直连后端，不再经 LiteLLM proxy
            backend = self.backend or {}
            return f"OpenAI 兼容后端直连 {backend.get('base_url', '?')} ({backend.get('model') or '默认模型'})"
        return f"自定义 Anthropic 端点 {self.base_url} ({self.model or '默认模型'})"


def load_provider_config() -> ProviderConfig | None:
    if not CONFIG_PATH.exists():
        return None
    data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    return ProviderConfig(**data)


def save_provider_config(config: ProviderConfig) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(
        json.dumps(asdict(config), ensure_ascii=False, indent=2), encoding="utf-8"
    )


# LiteLLM proxy 在 LangGraph 引擎下已彻底移除：ChatOpenAI 直连后端，无需生成
# litellm 配置或启动 proxy。write_litellm_config / start_litellm.ps1 已删。
