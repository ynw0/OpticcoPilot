"""OpenAI-compatible chat completions, with incremental text and tool arguments."""

import json
import re

from .jobs import check_cancelled, publish

_THINK = re.compile(r"<(think|thinking|reasoning)\b[^>]*>.*?(?:</\1\s*>|$)", re.IGNORECASE | re.DOTALL)
_PARTIAL = re.compile(r"<[^>]*$")


def public_text(text, *, partial=False):
    # Hold an incomplete opening tag across SSE chunks. Never publish hidden blocks.
    if partial:
        text = _PARTIAL.sub("", text)
    return _THINK.sub("", text)


def _message(response):
    data = response.json()
    choices = data.get("choices")
    if not choices or not choices[0].get("message"):
        raise ValueError("模型服务未返回对话消息。")
    if choices[0].get("finish_reason") not in (None, "stop", "tool_calls"):
        raise ValueError("模型响应被截断或拦截，未执行本批工具。")
    message = choices[0]["message"]
    if message.get("content"):
        message["content"] = public_text(message["content"])
    return message


def completion(client, url, payload, stream):
    if not stream:
        response = client.post(url, json=payload)
        response.raise_for_status()
        return _message(response)

    text, calls = [], {}
    reasoning = []
    finished = False
    with client.stream("POST", url, json={**payload, "stream": True}) as response:
        response.raise_for_status()
        if "application/json" in response.headers.get("content-type", ""):
            response.read()
            return _message(response)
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
                if reason not in ("stop", "tool_calls"):
                    raise ValueError(f"模型响应未完成（{reason}），未执行本批工具。")
                finished = True
    if not finished or any(not c["id"] or not c["function"]["name"] for c in calls.values()):
        raise ValueError("模型流中断或工具调用不完整，未执行本批工具。可在模型设置关闭流式回复。")
    message = {"role": "assistant", "content": public_text("".join(text)) or None}
    if calls:
        message["tool_calls"] = [calls[i] for i in sorted(calls)]
        if reasoning:
            message["reasoning_content"] = "".join(reasoning)
    return message
