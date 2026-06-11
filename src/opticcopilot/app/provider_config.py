"""模型提供方配置。

三种模式：
- ``claude``  官方 Claude（使用本机 claude CLI 的登录凭据）——开发/验证默认。
- ``custom``  自定义 Anthropic 兼容端点（base_url + auth_token + 模型名）。
- ``litellm`` 本地 LiteLLM Proxy，后端接 vLLM / SGLang 等 OpenAI 兼容推理服务；
  Proxy 对上暴露 Anthropic 格式 /v1/messages，对 SDK 来说等同 custom。

配置持久化在 ``configs/model_provider.json``。
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
CONFIG_PATH = REPO_ROOT / "configs" / "model_provider.json"
LITELLM_CONFIG_PATH = REPO_ROOT / "configs" / "litellm_config.yaml"


@dataclass
class ProviderConfig:
    mode: str = "claude"  # claude | custom | litellm
    base_url: str = ""
    auth_token: str = ""
    model: str = ""  # 留空 = 端点默认模型
    effort: str = ""  # 思考深度（low/medium/high/xhigh/max），留空 = 端点默认
    # litellm 模式下记录后端信息，便于展示与重新生成 proxy 配置
    backend: dict[str, str] = field(default_factory=dict)

    def sdk_env(self) -> dict[str, str]:
        """传给 claude CLI 子进程的环境变量。"""
        if self.mode == "claude":
            return {}
        env = {
            "ANTHROPIC_BASE_URL": self.base_url,
            "ANTHROPIC_AUTH_TOKEN": self.auth_token,
            # 非官方端点（含离线环境）：关掉 CLI 的遥测/更新检查等非必要外联
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        }
        # 本地端点必须绕过系统 HTTP 代理，否则代理会截走 localhost 请求（502）
        if "127.0.0.1" in self.base_url or "localhost" in self.base_url:
            existing = os.environ.get("NO_PROXY", "")
            no_proxy = ",".join(p for p in [existing, "127.0.0.1,localhost"] if p)
            env["NO_PROXY"] = no_proxy
            env["no_proxy"] = no_proxy
        return env

    def sdk_model(self) -> str | None:
        return self.model or None

    def sdk_effort(self) -> str | None:
        return self.effort or None

    def describe(self) -> str:
        if self.mode == "claude":
            return "Claude 官方模型（claude CLI 登录凭据）"
        if self.mode == "litellm":
            backend = self.backend.get("type", "?")
            return f"本地 LiteLLM Proxy → {backend} ({self.model or '默认模型'})"
        return f"自定义端点 {self.base_url} ({self.model or '默认模型'})"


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


_LITELLM_BACKEND_PREFIX = {
    # LiteLLM provider 前缀：vLLM 有专用 hosted_vllm，其余 OpenAI 兼容服务走 openai
    "vllm": "hosted_vllm",
    "sglang": "openai",
    "openai-compatible": "openai",
}


def write_litellm_config(
    backend_type: str,
    backend_base_url: str,
    backend_model: str,
    master_key: str,
    served_model_name: str = "local-model",
) -> Path:
    """生成 LiteLLM Proxy 的 config.yaml。"""
    prefix = _LITELLM_BACKEND_PREFIX.get(backend_type, "openai")
    content = f"""# 由 OpticCopilot 首次配置向导生成。可手动编辑后重启 proxy。
# 启动: .\\scripts\\start_litellm.ps1
model_list:
  - model_name: {served_model_name}
    litellm_params:
      model: {prefix}/{backend_model}
      api_base: {backend_base_url}
      api_key: dummy-key

litellm_settings:
  master_key: {master_key}
"""
    LITELLM_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    LITELLM_CONFIG_PATH.write_text(content, encoding="utf-8")
    return LITELLM_CONFIG_PATH
