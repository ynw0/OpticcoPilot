"""按用户请求探测当前模型服务的思考档位、窗口/输出上限与多模态（图像/音频/视频）能力。"""

import base64
import re
import struct
from concurrent.futures import ThreadPoolExecutor
from typing import Literal, get_args

import httpx

Effort = Literal["none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"]
LEVELS = get_args(Effort)

# 1x1 白色 PNG（67 字节）
_TINY_PNG_URL = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aK1cAAAAASUVORK5CYII="
)

# 极小合法 PCM WAV（8kHz 单声道 16-bit，8 采样静音，60 字节）
def _tiny_wav_b64() -> str:
    samples = b"\x00\x00" * 8
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + len(samples), b"WAVE",
        b"fmt ", 16, 1, 1, 8000, 16000, 2, 16,
        b"data", len(samples),
    )
    return base64.b64encode(header + samples).decode("ascii")


_TINY_WAV_B64 = _tiny_wav_b64()
_TINY_MP4_URL = (
    "data:video/mp4;base64,"
    "AAAAIGZ0eXBpc29tAAACAGlzb21pc28yYXZjMW1wNDEAAAAIZnJlZQAAAu1tZGF0"
)

_CAP_PATTERNS = (
    re.compile(r"\[\s*\d+\s*,\s*(\d+)\s*\]"),
    re.compile(
        r"(?:<=|at most|maximum(?:\s+allowed)?(?:\s+is)?|max(?:imum)?\s+of|not\s+exceed|exceeds?)\s*[:=]?\s*(\d+)",
        re.I,
    ),
)
_VIDEO_DECODE_HINT = re.compile(r"decode|corrupt|invalid\s+video|cannot\s+open\s+video|moov|ffmpeg", re.I)
_MODALITY_REJECT_HINT = re.compile(
    r"unsupported|not\s+support|invalid\s+(?:type|content|part|modality)|unknown\s+type|"
    r"image_url|input_audio|video_url|vision|audio|video|multimodal|only\s+support",
    re.I,
)


def reasoning_fields(choice):
    if choice == "auto":
        return {}
    if choice in ("on", "off"):
        return {"chat_template_kwargs": {"enable_thinking": choice == "on"}}
    return {"reasoning_effort": choice}


def _positive_int(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value > 0:
        return value
    if isinstance(value, float) and value.is_integer() and value > 0:
        return int(value)
    return None


def _extract_catalog_capabilities(row: dict) -> dict:
    """从 /models 单条元数据中提取上下文、最大输出与输入模态。"""
    top = row.get("top_provider") if isinstance(row.get("top_provider"), dict) else {}
    arch = row.get("architecture") if isinstance(row.get("architecture"), dict) else {}
    caps = row.get("capabilities") if isinstance(row.get("capabilities"), dict) else {}

    ctx = None
    for src in (row, top, caps):
        for k in ("context_length", "context_window", "max_model_len", "max_context_length", "input_token_limit", "inputTokenLimit"):
            ctx = _positive_int(src.get(k))
            if ctx:
                break
        if ctx:
            break

    max_out = None
    for src in (row, top, caps):
        for k in ("max_output_tokens", "max_completion_tokens", "output_token_limit", "outputTokenLimit", "max_tokens"):
            max_out = _positive_int(src.get(k))
            if max_out:
                break
        if max_out:
            break

    modalities: dict[str, bool | None] = {"image": None, "audio": None, "video": None}
    raw_mods = arch.get("input_modalities") or row.get("input_modalities") or row.get("modalities") or caps.get("input_modalities")
    if isinstance(raw_mods, list) and raw_mods:
        norm = {str(m).strip().lower() for m in raw_mods}
        for m in ("image", "audio", "video"):
            modalities[m] = m in norm or (m == "image" and "vision" in norm)
    for m, keys in (
        ("image", ("vision", "supports_vision", "image_input", "supports_image_input")),
        ("audio", ("audio", "supports_audio", "audio_input", "supports_audio_input")),
        ("video", ("video", "supports_video", "video_input", "supports_video_input")),
    ):
        if modalities[m] is None:
            for src in (row, caps):
                for k in keys:
                    if isinstance(src.get(k), bool):
                        modalities[m] = src[k]
                        break
                if modalities[m] is not None:
                    break

    return {"context_window": ctx, "max_output_tokens": max_out, "modalities": modalities}


def _parse_max_tokens_cap(text: str) -> int | None:
    if not text or not re.search(r"max_(?:completion_)?tokens", text, re.I):
        return None
    for pat in _CAP_PATTERNS:
        m = pat.search(text)
        if m:
            cap = int(m.group(1))
            if 1 <= cap < 9999999:
                return cap
    return None


def _probe_gemini_metadata(url: str, model: str, key: str) -> dict:
    base = url.rstrip("/")
    if not base.endswith("/v1beta") and not base.endswith("/v1"):
        base = base + "/v1beta"
    model_path = model if model.startswith("models/") else f"models/{model}"
    caps = {"context_window": None, "max_output_tokens": None, "modalities": {"image": True, "audio": True, "video": True}}
    try:
        with httpx.Client(timeout=12, trust_env=False) as client:
            r = client.get(f"{base}/{model_path}", params={"key": key} if key else None)
            if r.is_success:
                data = r.json()
                if isinstance(data, dict):
                    caps["context_window"] = _positive_int(data.get("inputTokenLimit"))
                    caps["max_output_tokens"] = _positive_int(data.get("outputTokenLimit"))
    except Exception:
        pass
    return caps


def _probe_anthropic_metadata(url: str, model: str, key: str) -> dict:
    base = url.rstrip("/")
    if base.endswith("/messages"):
        base = base[:-len("/messages")]
    caps = {"context_window": None, "max_output_tokens": None, "modalities": {"image": True, "audio": False, "video": False}}
    headers = {"x-api-key": key, "anthropic-version": "2023-06-01"} if key else {"anthropic-version": "2023-06-01"}
    try:
        with httpx.Client(headers=headers, timeout=12, trust_env=False) as client:
            r = client.get(f"{base}/models/{model}")
            if r.is_success and isinstance(r.json(), dict):
                extracted = _extract_catalog_capabilities(r.json())
                caps["context_window"] = extracted["context_window"]
                caps["max_output_tokens"] = extracted["max_output_tokens"]
    except Exception:
        pass
    return caps


def probe_reasoning(url, model, key, output_parameter, *, provider=None):
    """探测思考档位、上下文/最大输出长度与图像/音频/视频多模态支持。只发极短探测请求，不传工程或历史。"""
    low = (url or "").lower().rstrip("/")
    resolved = provider or (
        "anthropic" if "anthropic.com" in low or low.endswith("/messages") else
        "gemini" if "generativelanguage.googleapis.com" in low else
        "openai_responses" if low.endswith("/responses") else
        "openai_compatible"
    )
    if resolved == "anthropic":
        caps = _probe_anthropic_metadata(url, model, key)
        return dict(levels=["off", "minimal", "low", "medium", "high", "xhigh", "max"],
                    source="Anthropic Messages 协议支持思考预算", mode="effort", **caps)
    if resolved == "gemini":
        caps = _probe_gemini_metadata(url, model, key)
        return dict(levels=["off", "minimal", "low", "medium", "high", "xhigh"],
                    source="Gemini REST 协议支持 thinkingBudget", mode="effort", **caps)
    if resolved == "openai_responses":
        return dict(levels=["minimal", "low", "medium", "high", "xhigh"],
                    source="OpenAI Responses 协议支持 reasoning.effort", mode="effort",
                    context_window=None, max_output_tokens=None,
                    modalities={"image": True, "audio": None, "video": None})

    base = url.rstrip("/")
    if base.endswith("/chat/completions"):
        base = base[:-len("/chat/completions")]
    headers = {"Authorization": "Bearer " + key} if key else {}
    caps: dict = {"context_window": None, "max_output_tokens": None, "modalities": {"image": None, "audio": None, "video": None}}
    catalog_levels: list[str] | None = None

    with httpx.Client(headers=headers, timeout=15, trust_env=False) as client:
        try:
            catalog = client.get(base + "/models")
        except httpx.HTTPError:
            catalog = None
        if catalog is not None and catalog.status_code == 429:
            raise ValueError("服务限流，请稍后再探测。")
        if catalog is not None and catalog.is_success:
            try:
                data = catalog.json()
            except ValueError:
                data = []
            rows = data.get("data") if isinstance(data, dict) else data
            for row in (rows if isinstance(rows, list) else []):
                if isinstance(row, dict) and row.get("id") == model:
                    caps = _extract_catalog_capabilities(row)
                    declared = row.get("supported_reasoning_efforts") or row.get("reasoning_efforts")
                    levels = [level for level in LEVELS if isinstance(declared, list) and level in declared]
                    if levels:
                        catalog_levels = levels
                    break

        def probe_max_output():
            if caps["max_output_tokens"] is not None:
                return caps["max_output_tokens"]
            try:
                r = client.post(base + "/chat/completions", json={
                    "model": model,
                    "messages": [{"role": "user", "content": "1"}],
                    output_parameter: 9999999,
                    "stream": False,
                })
                if r.status_code in (400, 422):
                    return _parse_max_tokens_cap(r.text[:2400])
            except httpx.HTTPError:
                pass
            return None

        def probe_modality(kind: str):
            if caps["modalities"][kind] is not None:
                return caps["modalities"][kind]
            if kind == "image":
                part = {"type": "image_url", "image_url": {"url": _TINY_PNG_URL}}
            elif kind == "audio":
                part = {"type": "input_audio", "input_audio": {"data": _TINY_WAV_B64, "format": "wav"}}
            else:
                part = {"type": "video_url", "video_url": {"url": _TINY_MP4_URL}}
            try:
                r = client.post(base + "/chat/completions", json={
                    "model": model,
                    "messages": [{"role": "user", "content": [{"type": "text", "text": "ok"}, part]}],
                    output_parameter: 8,
                    "stream": False,
                })
                if r.is_success:
                    return True
                if r.status_code in (400, 422):
                    body = r.text[:2400]
                    if kind == "video" and _VIDEO_DECODE_HINT.search(body):
                        return True
                    if _MODALITY_REJECT_HINT.search(body):
                        return False
                    return False
            except httpx.HTTPError:
                pass
            return None

        # 并行探测缺失的最大输出长度和图像/音频/视频模态
        with ThreadPoolExecutor(max_workers=4) as pool:
            f_out = pool.submit(probe_max_output)
            f_img = pool.submit(probe_modality, "image")
            f_aud = pool.submit(probe_modality, "audio")
            f_vid = pool.submit(probe_modality, "video")
            caps["max_output_tokens"] = f_out.result()
            caps["modalities"]["image"] = f_img.result()
            caps["modalities"]["audio"] = f_aud.result()
            caps["modalities"]["video"] = f_vid.result()

        if catalog_levels is not None:
            return dict(levels=catalog_levels, source="服务目录声明", mode="effort", **caps)

        def trial(choice):
            response = client.post(base + "/chat/completions", json={
                "model": model, "messages": [{"role": "user", "content": "只回答 17 加 26 的结果。"}],
                output_parameter: 128, "stream": False, **reasoning_fields(choice),
            })
            if response.status_code in (400, 422):
                if re.search(r"reasoning[ _-]?effort|__invalid_effort_probe__|enable_thinking|chat_template_kwargs",
                             response.text[:2400], re.I):
                    return None
            if not response.is_success:
                raise ValueError(f"探测未完成（HTTP {response.status_code}），请检查模型、输出参数和服务权限。")
            data = response.json()
            choices = data.get("choices") if isinstance(data, dict) else None
            message = choices[0].get("message") if choices else None
            if not isinstance(message, dict):
                raise ValueError("服务未返回可识别的对话消息。")
            usage = data.get("usage") or {}
            detail = usage.get("completion_tokens_details") or {}
            reasoning = bool(message.get("reasoning_content") or message.get("reasoning") or detail.get("reasoning_tokens"))
            if not reasoning and not message.get("content"):
                raise ValueError("探测没有得到可辨识的模型输出。")
            return reasoning

        if trial("__invalid_effort_probe__") is None:
            levels = []
            with ThreadPoolExecutor(max_workers=2) as pool:
                for i in range(0, len(LEVELS), 2):
                    pair = LEVELS[i:i+2]
                    levels.extend(level for level, result in zip(pair, pool.map(trial, pair)) if result is not None)
            if levels:
                return dict(levels=levels, source="接口已接受档位参数", mode="effort", **caps)
        if trial("off") is False and trial("on") is True:
            return dict(levels=["off", "on"], source="已观察到思考开关差异", mode="toggle", **caps)
        return dict(levels=[], source="未能确认思考档位，使用服务默认", mode="effort", **caps)
