"""兼容旧入口的流式补全包装层，底层委托给多协议客户端 ``llm_client``。"""

from __future__ import annotations

from .jobs import publish
from .llm_client import ModelProfile, complete, infer_provider, public_text


def completion(client, url, payload, stream, *, usage=None, provider=None, api_key=None):
    """保持与历史测试和调用方完全一致的签名，同时复用 llm_client 的解析与多协议能力。"""
    data = dict(payload or {})
    base_url = url.removesuffix("/chat/completions")
    resolved_provider = infer_provider(base_url, provider)

    output_param = "max_completion_tokens" if "max_completion_tokens" in data else "max_tokens"
    max_out = data.get(output_param)
    reasoning = data.get("reasoning_effort", "auto")
    if (
        reasoning == "auto"
        and isinstance(data.get("chat_template_kwargs"), dict)
        and "enable_thinking" in data["chat_template_kwargs"]
    ):
        reasoning = "on" if data["chat_template_kwargs"]["enable_thinking"] else "off"

    profile = ModelProfile(
        provider=resolved_provider,
        endpoint=base_url,
        model=data.get("model", ""),
        reasoning_effort=reasoning,
        stream=bool(stream),
        max_retries=0,
        max_output_tokens=max_out,
        output_parameter=output_param,
        include_usage=usage is not None,
    )
    resp = complete(
        client,
        profile,
        api_key=api_key,
        messages=data.get("messages") or [],
        tools=data.get("tools"),
        tool_choice=data.get("tool_choice"),
        extra_payload=data if resolved_provider == "openai_compatible" else None,
        publish_live=True,
        publish_fn=publish,
    )
    if usage is not None and resp.raw_usage:
        usage.update(resp.raw_usage)
    return resp.message


__all__ = ["completion", "public_text", "publish"]
