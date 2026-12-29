"""OpenAI-compatible chat completions, with incremental text and tool arguments."""

import json
import re

import httpx

from .jobs import check_cancelled, publish

_THINK = re.compile(r"<(think|thinking|reasoning)\b[^>]*>.*?(?:</\1\s*>|$)", re.IGNORECASE | re.DOTALL)
_PARTIAL = re.compile(r"<[^>]*$")


def public_text(text, *, partial=False):
    # Hold an incomplete opening tag across SSE chunks. Never publish hidden blocks.
    if partial:
        text = _PARTIAL.sub("", text)
    return _THINK.sub("", text)


def _check_finish(reason):
    if reason == "length":
        raise ValueError("输出被截断，未执行本批工具。请核对模型窗口和输出长度设置。")
    if reason not in (None, "stop", "tool_calls"):
        raise ValueError("模型响应被截断或拦截，未执行本批工具。")


def _message(response, usage):
    data = response.json()
    if usage is not None and data.get("usage"):
        usage.update(data["usage"])
    choices = data.get("choices")
    if not choices or not choices[0].get("message"):
        raise ValueError("模型服务未返回对话消息。")
    _check_finish(choices[0].get("finish_reason"))
    message = choices[0]["message"]
    if message.get("content"):
        message["content"] = public_text(message["content"])
    return message


def completion(client, url, payload, stream, *, usage=None):
    try:
        return _completion(client, url, payload, stream, usage)
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        hint = {
            400: "请核对上下文长度、输出参数和工具支持。流式服务需支持 stream_options.include_usage。",
            401: "身份验证失败，请检查本页模型密钥及服务配置。",
            403: "访问被拒绝，请核对模型和接口权限。",
            413: "请求过大，请减少携带的历史或工具，并核对自动压缩设置。",
            429: "触发限流或额度限制，请检查服务配额。",
        }.get(code, "服务未接受本次请求。")
        if code in (400, 415, 422) and any(isinstance(m.get("content"), list) for m in payload["messages"]):
            hint += "本次包含图片，请核对模型的视觉输入支持。混合文档可在附件预览中选「仅发送文字」。"
        raise httpx.HTTPError(f"模型服务 HTTP {code} · {hint}") from exc
    except httpx.TimeoutException as exc:
        raise httpx.HTTPError("模型请求超时，请检查连接和模型响应时间。") from exc
    except httpx.RequestError as exc:
        raise httpx.HTTPError(f"模型通信失败（{type(exc).__name__}），请检查服务地址和网络。") from exc


def _completion(client, url, payload, stream, usage):
    if not stream:
        response = client.post(url, json=payload)
        response.raise_for_status()
        return _message(response, usage)

    text, calls = [], {}
    reasoning = []
    finished = False
    stream_options = {"stream_options": {"include_usage": True}} if usage is not None else {}
    with client.stream("POST", url, json={**payload, "stream": True, **stream_options}) as response:
        response.raise_for_status()
        if "application/json" in response.headers.get("content-type", ""):
            response.read()
            return _message(response, usage)
        for line in response.iter_lines():
            check_cancelled()
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if raw == "[DONE]":
                break
            if not raw:
                continue
            event = json.loads(raw)
            if event.get("error"):
                raise ValueError("模型服务报告流式请求失败。")
            # 用量通常单独位于 choices 为空的最后一帧。
            if usage is not None and event.get("usage"):
                usage.update(event["usage"])
            if not event.get("choices"):
                continue
            choice = event["choices"][0]
            delta = choice.get("delta", {})
            if delta.get("content"):
                text.append(delta["content"])
                publish(reply=public_text("".join(text), partial=True))
            # Some providers require reasoning_content on the next tool round only.
            if delta.get("reasoning_content"):
                reasoning.append(delta["reasoning_content"])
            for part in delta.get("tool_calls") or []:
                item = calls.setdefault(part["index"], {"type": "function", "id": "",
                                                         "function": {"name": "", "arguments": ""}})
                item["id"] += part.get("id") or ""
                for key in ("name", "arguments"):
                    item["function"][key] += (part.get("function") or {}).get(key) or ""
            reason = choice.get("finish_reason")
            if reason:
                _check_finish(reason)
                finished = True
    if not finished or any(not c["id"] or not c["function"]["name"] for c in calls.values()):
        raise ValueError("模型流中断或工具调用不完整，未执行本批工具。可在智能体设置关闭流式回复。")
    message = {"role": "assistant", "content": public_text("".join(text)) or None}
    if calls:
        message["tool_calls"] = [calls[i] for i in sorted(calls)]
        if reasoning:
            message["reasoning_content"] = "".join(reasoning)
    return message
