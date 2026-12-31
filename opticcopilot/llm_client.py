"""统一的多协议 Python 大模型客户端层与总预算控制器（对标 pi-ai 原语）。

原生支持四类协议且零重型传递依赖（仅基于项目已有的 httpx + pydantic，保持离线 wheelhouse 友好）：
- ``openai_compatible``：OpenAI Chat Completions 及 DeepSeek / Qwen / vLLM / Ollama 等兼容端点
- ``openai_responses``：OpenAI Responses API（/responses）
- ``anthropic``：Anthropic Messages API（/v1/messages，支持 tool_use、图片附件与 thinking 块）
- ``gemini``：Google Gemini generateContent / streamGenerateContent（支持 functionCall、inlineData 图片与 thought）

向上统一输出标准化的流式事件（StreamEvent）、归一化助手消息（OpenAI tool_calls 形态）
以及精确的 TokenUsage，供主循环、需求提取、历史记忆整理、上下文压缩与子 Agent 共享。
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from time import monotonic, sleep
from typing import Any, Literal

import httpx
from pydantic import Field

from .agent_reasoning import Effort, reasoning_fields
from .jobs import check_cancelled, publish
from .model import Model

ProviderKind = Literal["openai_compatible", "openai_responses", "anthropic", "gemini"]
ReasoningChoice = Effort | Literal["auto", "on", "off"]

_THINK = re.compile(r"<(think|thinking|reasoning)\b[^>]*>.*?(?:</\1\s*>|$)", re.IGNORECASE | re.DOTALL)
_PARTIAL = re.compile(r"<[^>]*$")
_DATA_IMAGE = re.compile(r"^data:(image/[A-Za-z0-9.+-]+);base64,([A-Za-z0-9+/=]+)$")
_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
_REDACT_PATTERNS = (
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer [已隐藏]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"), "sk-[已隐藏]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{10,}"), "AIza[已隐藏]"),
    (re.compile(r"https?://[^\s（）()，,；;\"'<>]+"), "[URL已隐藏]"),
)
_HTML_TAG = re.compile(r"<[^>]+>")
_STREAM_OPTIONS_ERR = re.compile(r"stream_options|include_usage", re.IGNORECASE)
_SCHEMA_MAP_KEYS = frozenset({"properties", "$defs", "definitions"})


def public_text(text: str, *, partial: bool = False) -> str:
    """过滤隐藏思考块，流式期间暂扣未闭合尖括号避免半截标签泄漏。"""
    if partial:
        text = _PARTIAL.sub("", text)
    return _THINK.sub("", text)


def _has_multimodal_images(messages: list[dict[str, Any]]) -> bool:
    return any(isinstance(m.get("content"), list) for m in messages)


def _forced_tool_name(tool_choice: str | dict[str, Any] | None) -> str | None:
    if isinstance(tool_choice, str):
        return None if tool_choice in ("", "auto", "none", "required") else tool_choice
    if isinstance(tool_choice, dict):
        if tool_choice.get("type") == "function":
            fn = tool_choice.get("function")
            if isinstance(fn, dict) and fn.get("name"):
                return str(fn["name"])
            if tool_choice.get("name"):
                return str(tool_choice["name"])
        if tool_choice.get("type") == "tool" and tool_choice.get("name"):
            return str(tool_choice["name"])
    return None


class TokenUsage(Model):
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cached_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)

    def add(self, other: TokenUsage) -> TokenUsage:
        inp = self.input_tokens + other.input_tokens
        out = self.output_tokens + other.output_tokens
        cached = self.cached_tokens + other.cached_tokens
        total = self.total_tokens + (other.total_tokens or (other.input_tokens + other.output_tokens))
        return TokenUsage(input_tokens=inp, output_tokens=out, cached_tokens=cached, total_tokens=total)

    def as_openai_dict(self) -> dict[str, int]:
        if not (self.input_tokens or self.output_tokens or self.total_tokens):
            return {}
        data: dict[str, int] = {}
        if self.input_tokens:
            data["prompt_tokens"] = self.input_tokens
        if self.output_tokens or self.total_tokens:
            data["completion_tokens"] = self.output_tokens
        if self.total_tokens or (self.input_tokens and self.output_tokens):
            data["total_tokens"] = self.total_tokens or (self.input_tokens + self.output_tokens)
        return data


class ModelProfile(Model):
    provider: ProviderKind = "openai_compatible"
    endpoint: str = ""
    model: str = ""
    reasoning_effort: ReasoningChoice = "auto"
    stream: bool = False
    timeout_s: float = Field(default=300.0, ge=5.0, le=1800.0)
    max_retries: int = Field(default=2, ge=0, le=6)
    max_output_tokens: int | None = Field(default=None, ge=1)
    output_parameter: Literal["max_tokens", "max_completion_tokens"] = "max_tokens"
    include_usage: bool = True


class ExecutionBudget(Model):
    """统一管理单轮/长任务与子 Agent 的多维度总预算（0 表示不限）。"""

    max_model_requests: int = Field(default=0, ge=0, le=500)
    max_tool_calls: int = Field(default=0, ge=0, le=1000)
    max_total_tokens: int = Field(default=0, ge=0)
    max_wall_seconds: float = Field(default=0.0, ge=0.0, le=7200.0)
    max_compute_seconds: float = Field(default=0.0, ge=0.0, le=7200.0)


@dataclass
class BudgetTracker:
    budget: ExecutionBudget = field(default_factory=ExecutionBudget)
    started_at: float = field(default_factory=monotonic)
    model_requests: int = 0
    tool_calls: int = 0
    compute_seconds: float = 0.0
    usage: TokenUsage = field(default_factory=TokenUsage)

    def record_model(self, usage: TokenUsage | None) -> None:
        self.model_requests += 1
        if usage is not None:
            self.usage = self.usage.add(usage)

    def record_tool(self, elapsed_s: float) -> None:
        self.tool_calls += 1
        self.compute_seconds += max(0.0, elapsed_s)

    def wall_seconds(self) -> float:
        return max(0.0, monotonic() - self.started_at)

    def check_exceeded(self) -> tuple[str | None, str | None]:
        """返回 (stop_code, 人类可读原因)；未超限时返回 (None, None)。"""
        b = self.budget
        if b.max_model_requests and self.model_requests >= b.max_model_requests:
            return "budget_exhausted_requests", f"已达模型请求上限（{self.model_requests}/{b.max_model_requests} 次）。"
        if b.max_tool_calls and self.tool_calls >= b.max_tool_calls:
            return "budget_exhausted_tools", f"已达工具调用上限（{self.tool_calls}/{b.max_tool_calls} 次）。"
        if b.max_total_tokens and self.usage.total_tokens >= b.max_total_tokens:
            return "budget_exhausted_tokens", f"已达 Token 预算上限（{self.usage.total_tokens}/{b.max_total_tokens}）。"
        wall = self.wall_seconds()
        if b.max_wall_seconds and wall >= b.max_wall_seconds:
            return "budget_exhausted_time", f"已达任务总时长上限（{wall:.1f}/{b.max_wall_seconds:g} s）。"
        if b.max_compute_seconds and self.compute_seconds >= b.max_compute_seconds:
            return "budget_exhausted_compute", f"已达数值计算累计时长上限（{self.compute_seconds:.1f}/{b.max_compute_seconds:g} s）。"
        return None, None

    def snapshot(self) -> dict[str, Any]:
        return {
            "model_requests": self.model_requests,
            "tool_calls": self.tool_calls,
            "compute_seconds": round(self.compute_seconds, 3),
            "wall_seconds": round(self.wall_seconds(), 3),
            "usage": self.usage.model_dump(),
            "limits": self.budget.model_dump(),
        }

    @classmethod
    def from_snapshot(cls, budget: ExecutionBudget, data: dict[str, Any] | None) -> BudgetTracker:
        tracker = cls(budget=budget)
        if not data:
            return tracker
        tracker.model_requests = int(data.get("model_requests", 0))
        tracker.tool_calls = int(data.get("tool_calls", 0))
        tracker.compute_seconds = float(data.get("compute_seconds", 0.0))
        saved_wall = float(data.get("wall_seconds", 0.0))
        if saved_wall > 0:
            tracker.started_at = monotonic() - saved_wall
        if data.get("usage"):
            tracker.usage = TokenUsage.model_validate(data["usage"])
        return tracker


@dataclass
class StreamEvent:
    kind: Literal["text_delta", "thinking_delta", "tool_call_delta", "usage", "finish"]
    text: str = ""
    index: int = 0
    call_id: str = ""
    tool_name: str = ""
    arguments_delta: str = ""
    usage: TokenUsage | None = None
    finish_reason: str = ""


@dataclass
class LLMResponse:
    message: dict[str, Any]
    usage: TokenUsage
    finish_reason: str
    provider: ProviderKind
    model: str
    raw_usage: dict[str, Any] = field(default_factory=dict)


def infer_provider(endpoint: str, explicit: ProviderKind | None = None) -> ProviderKind:
    if explicit is not None:
        return explicit
    low = (endpoint or "").lower()
    if "anthropic.com" in low or low.rstrip("/").endswith("/messages"):
        return "anthropic"
    if "generativelanguage.googleapis.com" in low:
        return "gemini"
    if low.rstrip("/").endswith("/responses"):
        return "openai_responses"
    return "openai_compatible"


def _sanitize_error_text(text: str, *, limit: int = 220) -> str:
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
    if not cleaned:
        return ""
    for pattern, repl in _REDACT_PATTERNS:
        cleaned = pattern.sub(repl, cleaned)
    if len(cleaned) > limit:
        cleaned = cleaned[: limit - 1].rstrip() + "…"
    return cleaned


def _extract_error_text(data: Any) -> str:
    if isinstance(data, list) and data:
        return _extract_error_text(data[0])
    if not isinstance(data, dict):
        return ""
    err = data.get("error")
    if isinstance(err, dict):
        msg = str(err.get("message") or "").strip()
        extras: list[str] = []
        for key in ("param", "code", "type"):
            val = err.get(key)
            if isinstance(val, (str, int, float)) and str(val).strip() and str(val) not in msg:
                extras.append(f"{key}={val}")
        if msg and extras:
            return f"{msg}（{'，'.join(extras[:3])}）"
        return msg or ", ".join(extras[:3])
    if isinstance(err, str) and err.strip():
        return err.strip()
    if isinstance(data.get("message"), str) and data["message"].strip():
        return data["message"].strip()
    detail = data.get("detail")
    if isinstance(detail, str) and detail.strip():
        return detail.strip()
    if isinstance(detail, list):
        parts: list[str] = []
        for item in detail[:3]:
            if isinstance(item, dict) and item.get("msg"):
                loc = item.get("loc")
                prefix = ".".join(str(x) for x in loc) + ": " if isinstance(loc, list) and loc else ""
                parts.append(f"{prefix}{item['msg']}")
            elif isinstance(item, str) and item.strip():
                parts.append(item.strip())
        if parts:
            return "；".join(parts)
    if isinstance(data.get("msg"), str) and data["msg"].strip():
        return data["msg"].strip()
    return ""


def _upstream_error_detail(response: httpx.Response) -> str:
    try:
        raw = response.text
    except (httpx.HTTPError, httpx.StreamError, UnicodeDecodeError, LookupError):
        return ""
    text = raw.strip()
    if not text:
        return ""
    try:
        parsed = json.loads(text)
    except ValueError:
        if text.lstrip().lower().startswith(("<html", "<!doctype")):
            text = _HTML_TAG.sub(" ", text)
        return _sanitize_error_text(text)
    return _sanitize_error_text(_extract_error_text(parsed))


def _raise_for_status(response: httpx.Response) -> None:
    if response.is_error:
        with suppress(httpx.HTTPError, httpx.StreamError):
            response.read()
    response.raise_for_status()


def _normalize_tool_schema(node: Any) -> Any:
    """将 Pydantic v2 JSON Schema 中的 prefixItems/discriminator/const 归一化为各厂商广泛接受的子集。"""
    if isinstance(node, list):
        return [_normalize_tool_schema(item) for item in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    prefix_items = node.get("prefixItems") if isinstance(node.get("prefixItems"), list) else None
    for key, val in node.items():
        if key in _SCHEMA_MAP_KEYS and isinstance(val, dict):
            out[key] = {name: _normalize_tool_schema(sub) for name, sub in val.items()}
        elif (
            (key == "prefixItems" and prefix_items is not None)
            or (key == "discriminator" and isinstance(val, dict) and ("propertyName" in val or "mapping" in val))
        ):
            continue
        elif key == "const":
            out.setdefault("enum", [val])
        else:
            out[key] = _normalize_tool_schema(val)
    if prefix_items is not None:
        out.setdefault("type", "array")
        if "items" not in out:
            seen: set[str] = set()
            unique: list[Any] = []
            for el in prefix_items:
                norm_el = _normalize_tool_schema(el)
                sig = json.dumps(norm_el, sort_keys=True, ensure_ascii=False)
                if sig not in seen:
                    seen.add(sig)
                    unique.append(norm_el)
            if len(unique) == 1:
                out["items"] = unique[0]
            elif len(unique) > 1:
                out["items"] = {"anyOf": unique}
            else:
                out["items"] = {}
    return out


def _normalize_openai_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for tool in tools:
        fn = tool.get("function")
        if isinstance(fn, dict) and "parameters" in fn:
            normalized.append({
                **tool,
                "function": {
                    **fn,
                    "parameters": _normalize_tool_schema(fn["parameters"]),
                },
            })
        else:
            normalized.append(dict(tool))
    return normalized


def _http_error(exc: httpx.HTTPStatusError, *, has_images: bool = False) -> httpx.HTTPError:
    code = exc.response.status_code
    hint = {
        400: "请核对上下文长度、最大输出、输出参数和工具支持。",
        401: "身份验证失败，请检查本页模型密钥及服务配置。",
        403: "访问被拒绝，请核对模型和接口权限。",
        413: "请求过大，请减少携带的历史或工具，并核对自动压缩设置。",
        429: "触发限流或额度限制，请检查服务配额。",
    }.get(code, "服务未接受本次请求。")
    if code in (400, 415, 422) and has_images:
        hint += "本次包含图片，请核对模型的视觉输入支持。混合文档可在附件预览中选「仅发送文字」。"
    detail = _upstream_error_detail(exc.response)
    message = f"模型服务 HTTP {code} · {hint}"
    if detail:
        message += f" 上游返回：{detail}"
    return httpx.HTTPError(message)


def _check_finish(reason: str | None) -> None:
    if reason in ("length", "max_tokens", "MAX_TOKENS"):
        raise ValueError("输出被截断，未执行本批工具。请核对模型窗口和输出长度设置。")
    if reason not in (None, "stop", "tool_calls", "end_turn", "tool_use", "stop_sequence", "STOP"):
        raise ValueError(f"模型响应被截断或拦截（{reason}），未执行本批工具。")


def _cancellable_sleep(seconds: float, cancel_check: Callable[[], None]) -> None:
    deadline = monotonic() + seconds
    while monotonic() < deadline:
        cancel_check()
        sleep(min(0.1, max(0.0, deadline - monotonic())))


def _parse_openai_usage(raw: dict[str, Any] | None) -> TokenUsage:
    if not isinstance(raw, dict):
        return TokenUsage()
    inp = int(raw.get("prompt_tokens") or raw.get("input_tokens") or 0)
    out = int(raw.get("completion_tokens") or raw.get("output_tokens") or 0)
    details = raw.get("prompt_tokens_details") or raw.get("input_tokens_details") or {}
    cached = int(details.get("cached_tokens") or 0) if isinstance(details, dict) else 0
    total = int(raw.get("total_tokens") or (inp + out))
    return TokenUsage(input_tokens=inp, output_tokens=out, cached_tokens=cached, total_tokens=total)


# ---------------------------------------------------------------------------
# 1. OpenAI Chat Completions 协议（含 DeepSeek / Qwen / vLLM / Ollama）
# ---------------------------------------------------------------------------


_MAX_TOKENS_KEY_ERR = re.compile(r"max_(?:completion_)?tokens", re.I)
_MAX_TOKENS_CAP_PATTERNS = (
    re.compile(r"\[\s*\d+\s*,\s*(\d+)\s*\]"),
    re.compile(r"(?:<=|at most|maximum(?:\s+allowed)?(?:\s+is)?|max(?:imum)?\s+of|not\s+exceed|exceeds?)\s*[:=]?\s*(\d+)", re.I),
)


def _clamped_max_tokens_payload(detail: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    if not detail or not _MAX_TOKENS_KEY_ERR.search(detail):
        return None
    key = "max_completion_tokens" if "max_completion_tokens" in payload else ("max_tokens" if "max_tokens" in payload else None)
    if not key:
        return None
    current = payload.get(key)
    if not isinstance(current, int):
        return None
    for pat in _MAX_TOKENS_CAP_PATTERNS:
        m = pat.search(detail)
        if m:
            cap = int(m.group(1))
            if 1 <= cap < current:
                return {**payload, key: cap}
    return None


def _openai_chat_complete(
    client: httpx.Client,
    base_url: str,
    api_key: str | None,
    profile: ModelProfile,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    tool_choice: str | dict[str, Any] | None,
    extra_payload: dict[str, Any] | None,
    on_event: Callable[[StreamEvent], None] | None,
    cancel_check: Callable[[], None],
) -> LLMResponse:
    url = base_url if base_url.rstrip("/").endswith("/chat/completions") else base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    payload: dict[str, Any] = dict(extra_payload or {})
    if profile.model:
        payload["model"] = profile.model
    if messages or "messages" not in payload:
        payload["messages"] = messages
    if profile.max_output_tokens is not None and profile.output_parameter not in payload:
        payload[profile.output_parameter] = profile.max_output_tokens
    for k, v in reasoning_fields(profile.reasoning_effort).items():
        payload.setdefault(k, v)
    if tools:
        payload["tools"] = _normalize_openai_tools(tools)
        forced = _forced_tool_name(tool_choice)
        if forced:
            payload["tool_choice"] = {"type": "function", "function": {"name": forced}}
        elif isinstance(tool_choice, (str, dict)):
            payload["tool_choice"] = tool_choice
        else:
            payload.setdefault("tool_choice", "auto")

    if not profile.stream:
        response = client.post(url, json=payload, headers=headers)
        if response.status_code == 400:
            retry = _clamped_max_tokens_payload(_upstream_error_detail(response), payload)
            if retry is not None:
                response = client.post(url, json=retry, headers=headers)
        _raise_for_status(response)
        return _parse_openai_chat_json(response.json(), profile.model)

    text_parts: list[str] = []
    reasoning_parts: list[str] = []
    calls: dict[int, dict[str, Any]] = {}
    usage = TokenUsage()
    raw_usage: dict[str, Any] = {}
    finish_reason = ""
    finished = False
    stream_payload = {**payload, "stream": True}
    if profile.include_usage:
        stream_payload.setdefault("stream_options", {"include_usage": True})

    def _consume_stream(active_payload: dict[str, Any]) -> LLMResponse | dict[str, Any] | None:
        nonlocal usage, raw_usage, finish_reason, finished
        with client.stream("POST", url, json=active_payload, headers=headers) as response:
            if response.status_code == 400:
                with suppress(httpx.HTTPError, httpx.StreamError):
                    response.read()
                detail = _upstream_error_detail(response)
                if "stream_options" in active_payload and _STREAM_OPTIONS_ERR.search(detail):
                    return {k: v for k, v in active_payload.items() if k != "stream_options"}
                clamped = _clamped_max_tokens_payload(detail, active_payload)
                if clamped is not None:
                    return clamped
            _raise_for_status(response)
            if "application/json" in response.headers.get("content-type", ""):
                response.read()
                return _parse_openai_chat_json(response.json(), profile.model)
            for line in response.iter_lines():
                cancel_check()
                if not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if raw == "[DONE]":
                    break
                if not raw:
                    continue
                event = json.loads(raw)
                if event.get("error"):
                    err_detail = _sanitize_error_text(_extract_error_text(event))
                    raise ValueError(
                        f"模型服务报告流式请求失败：{err_detail}" if err_detail else "模型服务报告流式请求失败。"
                    )
                if event.get("usage"):
                    raw_usage = dict(event["usage"])
                    usage = _parse_openai_usage(raw_usage)
                    if on_event:
                        on_event(StreamEvent(kind="usage", usage=usage))
                if not event.get("choices"):
                    continue
                choice = event["choices"][0]
                delta = choice.get("delta") or {}
                if delta.get("content"):
                    text_parts.append(delta["content"])
                    if on_event:
                        on_event(StreamEvent(kind="text_delta", text=public_text("".join(text_parts), partial=True)))
                if delta.get("reasoning_content"):
                    reasoning_parts.append(delta["reasoning_content"])
                    if on_event:
                        on_event(StreamEvent(kind="thinking_delta", text=delta["reasoning_content"]))
                for part in delta.get("tool_calls") or []:
                    idx = part["index"]
                    item = calls.setdefault(
                        idx,
                        {"type": "function", "id": "", "function": {"name": "", "arguments": ""}},
                    )
                    item["id"] += part.get("id") or ""
                    fn = part.get("function") or {}
                    item["function"]["name"] += fn.get("name") or ""
                    item["function"]["arguments"] += fn.get("arguments") or ""
                    if on_event:
                        on_event(StreamEvent(
                            kind="tool_call_delta",
                            index=idx,
                            call_id=item["id"],
                            tool_name=item["function"]["name"],
                            arguments_delta=fn.get("arguments") or "",
                        ))
                reason = choice.get("finish_reason")
                if reason:
                    _check_finish(reason)
                    finish_reason = reason
                    finished = True
        return None

    active_payload = stream_payload
    stream_result: LLMResponse | dict[str, Any] | None = None
    for _ in range(3):
        stream_result = _consume_stream(active_payload)
        if isinstance(stream_result, dict):
            active_payload = stream_result
            continue
        break
    if isinstance(stream_result, LLMResponse):
        return stream_result
    if not finished or any(not c["id"] or not c["function"]["name"] for c in calls.values()):
        raise ValueError("模型流中断或工具调用不完整，未执行本批工具。可在智能体设置关闭流式回复。")
    message: dict[str, Any] = {"role": "assistant", "content": public_text("".join(text_parts)) or None}
    if calls:
        message["tool_calls"] = [calls[i] for i in sorted(calls)]
        if reasoning_parts:
            message["reasoning_content"] = "".join(reasoning_parts)
    if on_event:
        on_event(StreamEvent(kind="finish", finish_reason=finish_reason))
    return LLMResponse(
        message=message,
        usage=usage,
        finish_reason=finish_reason,
        provider="openai_compatible",
        model=profile.model,
        raw_usage=raw_usage or usage.as_openai_dict(),
    )


def _parse_openai_chat_json(data: dict[str, Any], model: str) -> LLMResponse:
    choices = data.get("choices")
    if not choices or not choices[0].get("message"):
        raise ValueError("模型服务未返回对话消息。")
    reason = choices[0].get("finish_reason")
    _check_finish(reason)
    message = dict(choices[0]["message"])
    if message.get("content"):
        message["content"] = public_text(message["content"])
    raw_usage = dict(data["usage"]) if isinstance(data.get("usage"), dict) else {}
    usage = _parse_openai_usage(raw_usage)
    return LLMResponse(
        message=message,
        usage=usage,
        finish_reason=reason or "stop",
        provider="openai_compatible",
        model=model,
        raw_usage=raw_usage or usage.as_openai_dict(),
    )


# ---------------------------------------------------------------------------
# 2. OpenAI Responses API（/responses）
# ---------------------------------------------------------------------------

def _to_responses_user_content(content: Any) -> str | list[dict[str, Any]]:
    if not isinstance(content, list):
        return str(content or "")
    out: list[dict[str, Any]] = []
    for part in content:
        ptype = part.get("type")
        if ptype == "text":
            out.append({"type": "input_text", "text": str(part.get("text") or "")})
        elif ptype == "image_url":
            url = (part.get("image_url") or {}).get("url")
            if url:
                out.append({"type": "input_image", "image_url": url})
    return out or ""


def _to_responses_input(messages: list[dict[str, Any]]) -> tuple[str | None, list[dict[str, Any]]]:
    instructions: list[str] = []
    items: list[dict[str, Any]] = []
    for m in messages:
        role = m["role"]
        if role == "system":
            if m.get("content"):
                instructions.append(str(m["content"]))
        elif role == "user":
            items.append({"role": "user", "content": _to_responses_user_content(m.get("content"))})
        elif role == "assistant":
            if m.get("content"):
                items.append({"role": "assistant", "content": str(m["content"])})
            for call in m.get("tool_calls") or []:
                items.append({
                    "type": "function_call",
                    "call_id": call["id"],
                    "name": call["function"]["name"],
                    "arguments": call["function"]["arguments"],
                })
        elif role == "tool":
            items.append({
                "type": "function_call_output",
                "call_id": m["tool_call_id"],
                "output": str(m.get("content") or ""),
            })
    return ("\n\n".join(instructions) if instructions else None), items


def _responses_reasoning(choice: str) -> dict[str, str] | None:
    if choice in ("auto", "off", "none"):
        return None
    if choice == "on":
        return {"effort": "medium"}
    if choice in ("max", "ultra"):
        return {"effort": "high"}
    return {"effort": choice}


def _openai_responses_complete(
    client: httpx.Client,
    base_url: str,
    api_key: str | None,
    profile: ModelProfile,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    tool_choice: str | dict[str, Any] | None,
    on_event: Callable[[StreamEvent], None] | None,
    cancel_check: Callable[[], None],
) -> LLMResponse:
    url = base_url if base_url.rstrip("/").endswith("/responses") else base_url.rstrip("/") + "/responses"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    instructions, items = _to_responses_input(messages)
    payload: dict[str, Any] = {"model": profile.model, "input": items}
    if instructions:
        payload["instructions"] = instructions
    if profile.max_output_tokens is not None:
        payload["max_output_tokens"] = profile.max_output_tokens
    reasoning_cfg = _responses_reasoning(profile.reasoning_effort)
    if reasoning_cfg:
        payload["reasoning"] = reasoning_cfg
    if tools:
        payload["tools"] = [
            {
                "type": "function",
                "name": t["function"]["name"],
                "description": t["function"].get("description", ""),
                "parameters": _normalize_tool_schema(t["function"].get("parameters", {})),
            }
            for t in tools
        ]
        forced = _forced_tool_name(tool_choice)
        if forced:
            payload["tool_choice"] = {"type": "function", "name": forced}

    if not profile.stream:
        response = client.post(url, json=payload, headers=headers)
        _raise_for_status(response)
        return _parse_openai_responses_json(response.json(), profile.model)

    text_parts: list[str] = []
    calls: dict[str, dict[str, Any]] = {}
    call_order: list[str] = []
    usage = TokenUsage()
    finished = False
    with client.stream("POST", url, json={**payload, "stream": True}, headers=headers) as response:
        _raise_for_status(response)
        if "application/json" in response.headers.get("content-type", ""):
            response.read()
            return _parse_openai_responses_json(response.json(), profile.model)
        for line in response.iter_lines():
            cancel_check()
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if not raw or raw == "[DONE]":
                continue
            ev = json.loads(raw)
            etype = ev.get("type", "")
            if etype == "response.output_text.delta":
                delta = ev.get("delta", "")
                if delta:
                    text_parts.append(delta)
                    if on_event:
                        on_event(StreamEvent(kind="text_delta", text=public_text("".join(text_parts), partial=True)))
            elif etype == "response.output_item.added":
                item = ev.get("item") or {}
                if item.get("type") == "function_call":
                    item_id = item.get("id") or item.get("call_id") or f"call_{len(call_order)}"
                    call_id = item.get("call_id") or item_id
                    calls[item_id] = {
                        "type": "function",
                        "id": call_id,
                        "function": {"name": item.get("name", ""), "arguments": item.get("arguments", "")},
                    }
                    call_order.append(item_id)
            elif etype == "response.function_call_arguments.delta":
                item_id = ev.get("item_id", "")
                if item_id in calls:
                    delta = ev.get("delta", "")
                    calls[item_id]["function"]["arguments"] += delta
                    if on_event:
                        on_event(StreamEvent(
                            kind="tool_call_delta",
                            call_id=calls[item_id]["id"],
                            tool_name=calls[item_id]["function"]["name"],
                            arguments_delta=delta,
                        ))
            elif etype == "response.function_call_arguments.done":
                item_id = ev.get("item_id", "")
                if item_id in calls and ev.get("arguments") and not calls[item_id]["function"]["arguments"]:
                    calls[item_id]["function"]["arguments"] = ev["arguments"]
            elif etype == "response.output_item.done":
                item = ev.get("item") or {}
                if item.get("type") == "function_call":
                    item_id = item.get("id") or item.get("call_id") or ""
                    if item_id in calls and item.get("arguments") and not calls[item_id]["function"]["arguments"]:
                        calls[item_id]["function"]["arguments"] = item["arguments"]
            elif etype == "response.completed":
                resp_obj = ev.get("response") or {}
                if resp_obj.get("status") == "incomplete":
                    _check_finish("length")
                usage = _parse_openai_usage(resp_obj.get("usage"))
                finished = True
            elif etype in ("response.failed", "error"):
                err_obj = ev.get("error") or (ev.get("response") or {}).get("error")
                err_detail = _sanitize_error_text(_extract_error_text({"error": err_obj} if err_obj else ev))
                raise ValueError(
                    f"模型服务报告 Responses 流式请求失败：{err_detail}"
                    if err_detail else "模型服务报告 Responses 流式请求失败。"
                )
    if not finished:
        raise ValueError("Responses 流中断，未执行本批工具。")
    tool_calls = [calls[k] for k in call_order]
    message: dict[str, Any] = {"role": "assistant", "content": public_text("".join(text_parts)) or None}
    if tool_calls:
        message["tool_calls"] = tool_calls
    reason = "tool_calls" if tool_calls else "stop"
    if on_event:
        on_event(StreamEvent(kind="usage", usage=usage))
        on_event(StreamEvent(kind="finish", finish_reason=reason))
    return LLMResponse(
        message=message,
        usage=usage,
        finish_reason=reason,
        provider="openai_responses",
        model=profile.model,
        raw_usage=usage.as_openai_dict(),
    )


def _parse_openai_responses_json(data: dict[str, Any], model: str) -> LLMResponse:
    status = data.get("status")
    if status == "incomplete":
        _check_finish("length")
    if status not in (None, "completed"):
        raise ValueError(f"模型响应未完成（{status}）。")
    text_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    for item in data.get("output") or []:
        itype = item.get("type")
        if itype == "message":
            for part in item.get("content") or []:
                if part.get("type") in ("output_text", "text") and part.get("text"):
                    text_parts.append(part["text"])
        elif itype == "function_call":
            tool_calls.append({
                "type": "function",
                "id": item.get("call_id") or item.get("id") or f"call_{len(tool_calls)}",
                "function": {"name": item.get("name", ""), "arguments": item.get("arguments", "{}")},
            })
    message: dict[str, Any] = {"role": "assistant", "content": public_text("".join(text_parts)) or None}
    if tool_calls:
        message["tool_calls"] = tool_calls
    usage = _parse_openai_usage(data.get("usage"))
    return LLMResponse(
        message=message,
        usage=usage,
        finish_reason="tool_calls" if tool_calls else "stop",
        provider="openai_responses",
        model=model,
        raw_usage=usage.as_openai_dict(),
    )


# ---------------------------------------------------------------------------
# 3. Anthropic Messages API（/v1/messages）
# ---------------------------------------------------------------------------

def _to_anthropic_blocks(content: Any) -> list[dict[str, Any]]:
    if not isinstance(content, list):
        return [{"type": "text", "text": str(content or "")}]
    blocks: list[dict[str, Any]] = []
    for part in content:
        ptype = part.get("type")
        if ptype == "text":
            blocks.append({"type": "text", "text": str(part.get("text") or "")})
        elif ptype == "image_url":
            url = (part.get("image_url") or {}).get("url") or ""
            match = _DATA_IMAGE.match(url)
            if match:
                blocks.append({
                    "type": "image",
                    "source": {"type": "base64", "media_type": match.group(1), "data": match.group(2)},
                })
            elif url:
                blocks.append({"type": "image", "source": {"type": "url", "url": url}})
    return blocks or [{"type": "text", "text": ""}]


def _to_anthropic_messages(messages: list[dict[str, Any]]) -> tuple[str | None, list[dict[str, Any]]]:
    system_parts: list[str] = []
    out: list[dict[str, Any]] = []
    for m in messages:
        role = m["role"]
        if role == "system":
            if m.get("content"):
                system_parts.append(str(m["content"]))
            continue
        if role == "user":
            blocks = _to_anthropic_blocks(m.get("content"))
            if out and out[-1]["role"] == "user":
                out[-1]["content"].extend(blocks)
            else:
                out.append({"role": "user", "content": blocks})
        elif role == "assistant":
            blocks = []
            if m.get("content"):
                blocks.append({"type": "text", "text": str(m["content"])})
            for call in m.get("tool_calls") or []:
                raw_args = call["function"]["arguments"]
                try:
                    parsed = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except json.JSONDecodeError:
                    parsed = {}
                blocks.append({
                    "type": "tool_use",
                    "id": call["id"],
                    "name": call["function"]["name"],
                    "input": parsed if isinstance(parsed, dict) else {},
                })
            if blocks:
                out.append({"role": "assistant", "content": blocks})
        elif role == "tool":
            block = {
                "type": "tool_result",
                "tool_use_id": m["tool_call_id"],
                "content": str(m.get("content") or ""),
            }
            if out and out[-1]["role"] == "user":
                out[-1]["content"].append(block)
            else:
                out.append({"role": "user", "content": [block]})
    return ("\n\n".join(system_parts) if system_parts else None), out


def _anthropic_thinking(choice: str, max_tokens: int) -> dict[str, Any] | None:
    if choice == "auto":
        return None
    if choice in ("off", "none"):
        return {"type": "disabled"}
    budgets = {
        "minimal": 1024,
        "low": 2048,
        "medium": 4096,
        "on": 4096,
        "high": 8192,
        "xhigh": 12288,
        "max": 16384,
        "ultra": 16384,
    }
    target = budgets.get(choice, 4096)
    if max_tokens <= 1024:
        return None
    budget = min(target, max_tokens - 256)
    if budget < 1024:
        return None
    return {"type": "enabled", "budget_tokens": budget}


def _anthropic_complete(
    client: httpx.Client,
    base_url: str,
    api_key: str | None,
    profile: ModelProfile,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    tool_choice: str | dict[str, Any] | None,
    on_event: Callable[[StreamEvent], None] | None,
    cancel_check: Callable[[], None],
) -> LLMResponse:
    root = base_url.rstrip("/")
    if root.endswith("/messages"):
        url = root
    elif root.endswith("/v1"):
        url = f"{root}/messages"
    else:
        url = f"{root}/v1/messages"
    headers = {"anthropic-version": "2023-06-01"}
    if api_key:
        headers["x-api-key"] = api_key
    max_tokens = profile.max_output_tokens or 8192
    system_text, anth_msgs = _to_anthropic_messages(messages)
    payload: dict[str, Any] = {"model": profile.model, "max_tokens": max_tokens, "messages": anth_msgs}
    if system_text:
        payload["system"] = system_text
    forced = _forced_tool_name(tool_choice) if tools else None
    thinking_cfg = _anthropic_thinking(profile.reasoning_effort, max_tokens)
    if thinking_cfg is not None and not (forced and thinking_cfg.get("type") == "enabled"):
        payload["thinking"] = thinking_cfg
    if tools:
        payload["tools"] = [
            {
                "name": t["function"]["name"],
                "description": t["function"].get("description", ""),
                "input_schema": _normalize_tool_schema(
                    t["function"].get("parameters", {"type": "object", "properties": {}})
                ),
            }
            for t in tools
        ]
        if forced:
            payload["tool_choice"] = {"type": "tool", "name": forced}

    if not profile.stream:
        response = client.post(url, json=payload, headers=headers)
        _raise_for_status(response)
        return _parse_anthropic_json(response.json(), profile.model)

    text_parts: list[str] = []
    calls: dict[int, dict[str, Any]] = {}
    in_tokens = 0
    out_tokens = 0
    cached_tokens = 0
    stop_reason = ""
    with client.stream("POST", url, json={**payload, "stream": True}, headers=headers) as response:
        _raise_for_status(response)
        if "application/json" in response.headers.get("content-type", ""):
            response.read()
            return _parse_anthropic_json(response.json(), profile.model)
        for line in response.iter_lines():
            cancel_check()
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if not raw:
                continue
            ev = json.loads(raw)
            etype = ev.get("type")
            if etype == "message_start":
                u = (ev.get("message") or {}).get("usage") or {}
                in_tokens = int(u.get("input_tokens") or 0)
                cached_tokens = int(u.get("cache_read_input_tokens") or 0)
            elif etype == "content_block_start":
                idx = ev.get("index", 0)
                block = ev.get("content_block") or {}
                if block.get("type") == "tool_use":
                    calls[idx] = {
                        "type": "function",
                        "id": block.get("id", f"toolu_{idx}"),
                        "function": {"name": block.get("name", ""), "arguments": ""},
                    }
            elif etype == "content_block_delta":
                idx = ev.get("index", 0)
                delta = ev.get("delta") or {}
                dtype = delta.get("type")
                if dtype == "text_delta" and delta.get("text"):
                    text_parts.append(delta["text"])
                    if on_event:
                        on_event(StreamEvent(kind="text_delta", text=public_text("".join(text_parts), partial=True)))
                elif dtype == "thinking_delta" and delta.get("thinking"):
                    if on_event:
                        on_event(StreamEvent(kind="thinking_delta", text=delta["thinking"]))
                elif dtype == "input_json_delta" and idx in calls:
                    part = delta.get("partial_json", "")
                    calls[idx]["function"]["arguments"] += part
                    if on_event:
                        on_event(StreamEvent(
                            kind="tool_call_delta",
                            index=idx,
                            call_id=calls[idx]["id"],
                            tool_name=calls[idx]["function"]["name"],
                            arguments_delta=part,
                        ))
            elif etype == "message_delta":
                stop_reason = (ev.get("delta") or {}).get("stop_reason") or stop_reason
                u = ev.get("usage") or {}
                out_tokens = int(u.get("output_tokens") or out_tokens)
            elif etype == "error":
                err_detail = _sanitize_error_text(_extract_error_text(ev))
                raise ValueError(
                    f"Anthropic 流式请求失败：{err_detail}" if err_detail else "Anthropic 流式请求失败。"
                )
    _check_finish(stop_reason or "interrupted")
    tool_calls = []
    for idx in sorted(calls):
        item = calls[idx]
        if not item["function"]["arguments"]:
            item["function"]["arguments"] = "{}"
        tool_calls.append(item)
    message: dict[str, Any] = {"role": "assistant", "content": public_text("".join(text_parts)) or None}
    if tool_calls:
        message["tool_calls"] = tool_calls
    usage = TokenUsage(
        input_tokens=in_tokens,
        output_tokens=out_tokens,
        cached_tokens=cached_tokens,
        total_tokens=in_tokens + out_tokens,
    )
    reason = "tool_calls" if tool_calls else "stop"
    if on_event:
        on_event(StreamEvent(kind="usage", usage=usage))
        on_event(StreamEvent(kind="finish", finish_reason=reason))
    return LLMResponse(
        message=message,
        usage=usage,
        finish_reason=reason,
        provider="anthropic",
        model=profile.model,
        raw_usage=usage.as_openai_dict(),
    )


def _parse_anthropic_json(data: dict[str, Any], model: str) -> LLMResponse:
    _check_finish(data.get("stop_reason"))
    text_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    for block in data.get("content") or []:
        btype = block.get("type")
        if btype == "text" and block.get("text"):
            text_parts.append(block["text"])
        elif btype == "tool_use":
            tool_calls.append({
                "type": "function",
                "id": block.get("id", f"toolu_{len(tool_calls)}"),
                "function": {
                    "name": block.get("name", ""),
                    "arguments": json.dumps(block.get("input") or {}, ensure_ascii=False),
                },
            })
    u = data.get("usage") or {}
    inp = int(u.get("input_tokens") or 0)
    out = int(u.get("output_tokens") or 0)
    cached = int(u.get("cache_read_input_tokens") or 0)
    usage = TokenUsage(input_tokens=inp, output_tokens=out, cached_tokens=cached, total_tokens=inp + out)
    message: dict[str, Any] = {"role": "assistant", "content": public_text("".join(text_parts)) or None}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return LLMResponse(
        message=message,
        usage=usage,
        finish_reason="tool_calls" if tool_calls else "stop",
        provider="anthropic",
        model=model,
        raw_usage=usage.as_openai_dict(),
    )


# ---------------------------------------------------------------------------
# 4. Google Gemini REST API（generateContent / streamGenerateContent）
# ---------------------------------------------------------------------------

def _sanitize_gemini_schema(
    node: Any,
    defs: dict[str, Any] | None = None,
    seen: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """将 Pydantic JSON Schema 归一化为 Gemini REST 接受的子集（展开 $ref、处理 nullable anyOf）。"""
    if not isinstance(node, dict):
        return {"type": "object"}
    if defs is None:
        node = _normalize_tool_schema(node)
        defs = dict(node.get("$defs") or node.get("definitions") or {})

    if "$ref" in node:
        ref = str(node["$ref"])
        key = ref.rsplit("/", 1)[-1]
        if key in defs and key not in seen:
            merged = {k: v for k, v in node.items() if k != "$ref"}
            target = dict(defs[key])
            target.update({k: v for k, v in merged.items() if k == "description"})
            return _sanitize_gemini_schema(target, defs, seen | {key})
        return {"type": "object"}

    if "anyOf" in node or "oneOf" in node:
        variants = list(node.get("anyOf") or node.get("oneOf") or [])
        non_null = [v for v in variants if not (isinstance(v, dict) and v.get("type") == "null")]
        nullable = len(non_null) < len(variants)
        if non_null:
            base = _sanitize_gemini_schema(non_null[0], defs, seen)
            if nullable:
                base["nullable"] = True
            if node.get("description") and "description" not in base:
                base["description"] = node["description"]
            return base
        return {"type": "string", "nullable": True}

    out: dict[str, Any] = {}
    if "const" in node:
        out["enum"] = [node["const"]]
        if "type" not in node:
            val = node["const"]
            out["type"] = "boolean" if isinstance(val, bool) else "integer" if isinstance(val, int) else "number" if isinstance(val, float) else "string"

    for key in ("type", "description", "enum", "nullable", "minimum", "maximum", "minItems", "maxItems", "minLength", "maxLength", "pattern"):
        if key in node and node[key] is not None:
            out[key] = node[key]

    if "properties" in node and isinstance(node["properties"], dict):
        out["type"] = "object"
        props = {
            prop_name: _sanitize_gemini_schema(prop_schema, defs, seen)
            for prop_name, prop_schema in node["properties"].items()
        }
        if props:
            out["properties"] = props
            if isinstance(node.get("required"), list):
                req = [r for r in node["required"] if r in props]
                if req:
                    out["required"] = req

    if "items" in node:
        out["type"] = "array"
        out["items"] = _sanitize_gemini_schema(node["items"], defs, seen)

    if "type" not in out:
        out["type"] = "object"
    return out


def _to_gemini_user_parts(content: Any) -> list[dict[str, Any]]:
    if not isinstance(content, list):
        return [{"text": str(content or "")}]
    parts: list[dict[str, Any]] = []
    for part in content:
        ptype = part.get("type")
        if ptype == "text":
            parts.append({"text": str(part.get("text") or "")})
        elif ptype == "image_url":
            url = (part.get("image_url") or {}).get("url") or ""
            match = _DATA_IMAGE.match(url)
            if match:
                parts.append({"inlineData": {"mimeType": match.group(1), "data": match.group(2)}})
    return parts or [{"text": ""}]


def _to_gemini_contents(messages: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    system_parts: list[str] = []
    contents: list[dict[str, Any]] = []
    id_to_name: dict[str, str] = {}

    def append_turn(role: str, parts: list[dict[str, Any]]) -> None:
        if not parts:
            return
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"].extend(parts)
        else:
            contents.append({"role": role, "parts": list(parts)})

    for m in messages:
        role = m["role"]
        if role == "system":
            if m.get("content"):
                system_parts.append(str(m["content"]))
        elif role == "user":
            append_turn("user", _to_gemini_user_parts(m.get("content")))
        elif role == "assistant":
            parts: list[dict[str, Any]] = []
            if m.get("content"):
                parts.append({"text": str(m["content"])})
            for call in m.get("tool_calls") or []:
                id_to_name[call["id"]] = call["function"]["name"]
                raw_args = call["function"]["arguments"]
                try:
                    parsed = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except json.JSONDecodeError:
                    parsed = {}
                parts.append({"functionCall": {"name": call["function"]["name"], "args": parsed or {}}})
            append_turn("model", parts)
        elif role == "tool":
            fn_name = id_to_name.get(m["tool_call_id"], "tool")
            raw_content = m.get("content") or ""
            try:
                resp_obj = json.loads(raw_content)
                if not isinstance(resp_obj, dict):
                    resp_obj = {"result": resp_obj}
            except (json.JSONDecodeError, TypeError):
                resp_obj = {"result": str(raw_content)}
            append_turn("user", [{"functionResponse": {"name": fn_name, "response": resp_obj}}])
    system_inst = {"parts": [{"text": "\n\n".join(system_parts)}]} if system_parts else None
    return system_inst, contents


def _gemini_thinking_budget(choice: str) -> int | None:
    if choice == "auto":
        return None
    if choice in ("off", "none"):
        return 0
    return {
        "minimal": 512,
        "low": 1024,
        "medium": 4096,
        "on": 4096,
        "high": 8192,
        "xhigh": 12288,
        "max": 16384,
        "ultra": 16384,
    }.get(choice, 4096)


def _gemini_complete(
    client: httpx.Client,
    base_url: str,
    api_key: str | None,
    profile: ModelProfile,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    tool_choice: str | dict[str, Any] | None,
    on_event: Callable[[StreamEvent], None] | None,
    cancel_check: Callable[[], None],
) -> LLMResponse:
    root = base_url.rstrip("/")
    action = "streamGenerateContent?alt=sse" if profile.stream else "generateContent"
    if "/models/" in root:
        url = f"{root}:{action}"
    else:
        url = f"{root}/models/{profile.model}:{action}"
    headers = {"x-goog-api-key": api_key} if api_key else {}
    system_inst, contents = _to_gemini_contents(messages)
    payload: dict[str, Any] = {"contents": contents}
    if system_inst:
        payload["systemInstruction"] = system_inst
    gen_cfg: dict[str, Any] = {}
    if profile.max_output_tokens is not None:
        gen_cfg["maxOutputTokens"] = profile.max_output_tokens
    think_budget = _gemini_thinking_budget(profile.reasoning_effort)
    if think_budget is not None:
        gen_cfg["thinkingConfig"] = {"thinkingBudget": think_budget}
    if gen_cfg:
        payload["generationConfig"] = gen_cfg
    if tools:
        declarations: list[dict[str, Any]] = []
        for t in tools:
            decl: dict[str, Any] = {
                "name": t["function"]["name"],
                "description": t["function"].get("description", ""),
            }
            sanitized = _sanitize_gemini_schema(
                t["function"].get("parameters", {"type": "object", "properties": {}})
            )
            if sanitized.get("properties"):
                decl["parameters"] = sanitized
            declarations.append(decl)
        payload["tools"] = [{"functionDeclarations": declarations}]
        forced = _forced_tool_name(tool_choice)
        if forced:
            payload["toolConfig"] = {
                "functionCallingConfig": {"mode": "ANY", "allowedFunctionNames": [forced]}
            }

    if not profile.stream:
        response = client.post(url, json=payload, headers=headers)
        _raise_for_status(response)
        return _parse_gemini_chunks([response.json()], profile.model)

    chunks: list[dict[str, Any]] = []
    acc_text: list[str] = []
    with client.stream("POST", url, json=payload, headers=headers) as response:
        _raise_for_status(response)
        if "application/json" in response.headers.get("content-type", ""):
            response.read()
            return _parse_gemini_chunks([response.json()], profile.model)
        for line in response.iter_lines():
            cancel_check()
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if not raw:
                continue
            chunk = json.loads(raw)
            chunks.append(chunk)
            for cand in chunk.get("candidates") or []:
                for part in (cand.get("content") or {}).get("parts") or []:
                    if part.get("thought") and part.get("text"):
                        if on_event:
                            on_event(StreamEvent(kind="thinking_delta", text=part["text"]))
                    elif part.get("text"):
                        acc_text.append(part["text"])
                        if on_event:
                            on_event(StreamEvent(kind="text_delta", text=public_text("".join(acc_text), partial=True)))
    resp = _parse_gemini_chunks(chunks, profile.model)
    if on_event:
        on_event(StreamEvent(kind="usage", usage=resp.usage))
        on_event(StreamEvent(kind="finish", finish_reason=resp.finish_reason))
    return resp


def _parse_gemini_chunks(chunks: list[dict[str, Any]], model: str) -> LLMResponse:
    text_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    usage = TokenUsage()
    finish_reason = "stop"
    for chunk in chunks:
        if chunk.get("usageMetadata"):
            um = chunk["usageMetadata"]
            inp = int(um.get("promptTokenCount") or 0)
            out = int(um.get("candidatesTokenCount") or 0)
            cached = int(um.get("cachedContentTokenCount") or 0)
            total = int(um.get("totalTokenCount") or (inp + out))
            usage = TokenUsage(input_tokens=inp, output_tokens=out, cached_tokens=cached, total_tokens=total)
        for cand in chunk.get("candidates") or []:
            fr = cand.get("finishReason")
            if fr:
                _check_finish(fr)
            for part in (cand.get("content") or {}).get("parts") or []:
                if part.get("thought"):
                    continue
                if part.get("text"):
                    text_parts.append(part["text"])
                elif part.get("functionCall"):
                    fc = part["functionCall"]
                    tool_calls.append({
                        "type": "function",
                        "id": f"gemini_call_{len(tool_calls) + 1}",
                        "function": {
                            "name": fc.get("name", ""),
                            "arguments": json.dumps(fc.get("args") or {}, ensure_ascii=False),
                        },
                    })
    message: dict[str, Any] = {"role": "assistant", "content": public_text("".join(text_parts)) or None}
    if tool_calls:
        message["tool_calls"] = tool_calls
        finish_reason = "tool_calls"
    return LLMResponse(
        message=message,
        usage=usage,
        finish_reason=finish_reason,
        provider="gemini",
        model=model,
        raw_usage=usage.as_openai_dict(),
    )


# ---------------------------------------------------------------------------
# 统一入口：自动重试 + 取消检查 + 事件发布
# ---------------------------------------------------------------------------

def complete(
    client: httpx.Client,
    profile: ModelProfile,
    *,
    api_key: str | None,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str | dict[str, Any] | None = None,
    extra_payload: dict[str, Any] | None = None,
    on_event: Callable[[StreamEvent], None] | None = None,
    cancel_check: Callable[[], None] | None = None,
    publish_live: bool = True,
    publish_fn: Callable[..., Any] | None = None,
) -> LLMResponse:
    """统一多协议调用入口，支持可取消指数退避重试、多模态消息与流式事件归一化。"""
    effective_cancel = cancel_check or check_cancelled
    provider = infer_provider(profile.endpoint, profile.provider)
    has_images = _has_multimodal_images(messages)
    emit_live = publish_fn or publish

    def handle_event(ev: StreamEvent) -> None:
        if publish_live and ev.kind == "text_delta":
            emit_live(reply=ev.text)
        if on_event is not None:
            on_event(ev)

    attempt = 0
    while True:
        effective_cancel()
        try:
            if provider == "openai_compatible":
                return _openai_chat_complete(
                    client, profile.endpoint, api_key, profile, messages, tools,
                    tool_choice, extra_payload, handle_event, effective_cancel,
                )
            if provider == "openai_responses":
                return _openai_responses_complete(
                    client, profile.endpoint, api_key, profile, messages, tools,
                    tool_choice, handle_event, effective_cancel,
                )
            if provider == "anthropic":
                return _anthropic_complete(
                    client, profile.endpoint, api_key, profile, messages, tools,
                    tool_choice, handle_event, effective_cancel,
                )
            if provider == "gemini":
                return _gemini_complete(
                    client, profile.endpoint, api_key, profile, messages, tools,
                    tool_choice, handle_event, effective_cancel,
                )
            raise ValueError(f"不支持的模型协议：{provider}")
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in _RETRYABLE_STATUS and attempt < profile.max_retries:
                attempt += 1
                _cancellable_sleep(min(8.0, 0.8 * (2 ** (attempt - 1))), effective_cancel)
                continue
            raise _http_error(exc, has_images=has_images) from exc
        except httpx.TimeoutException as exc:
            if attempt < profile.max_retries:
                attempt += 1
                _cancellable_sleep(min(8.0, 0.8 * (2 ** (attempt - 1))), effective_cancel)
                continue
            raise httpx.HTTPError("模型请求超时，请检查连接和模型响应时间。") from exc
        except httpx.RequestError as exc:
            if attempt < profile.max_retries:
                attempt += 1
                _cancellable_sleep(min(8.0, 0.8 * (2 ** (attempt - 1))), effective_cancel)
                continue
            raise httpx.HTTPError(f"模型通信失败（{type(exc).__name__}），请检查服务地址和网络。") from exc
