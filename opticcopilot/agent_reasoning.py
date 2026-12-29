"""按用户请求检查当前 Chat Completions 服务接受的思考参数。"""

import re
from concurrent.futures import ThreadPoolExecutor
from typing import Literal, get_args

import httpx

Effort = Literal["none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"]
LEVELS = get_args(Effort)


def reasoning_fields(choice):
    if choice == "auto":
        return {}
    if choice in ("on", "off"):
        return {"chat_template_kwargs": {"enable_thinking": choice == "on"}}
    return {"reasoning_effort": choice}


def probe_reasoning(url, model, key, output_parameter, *, provider=None):
    """参考 MangaFlow thinkingProbe。只发固定短题，不传工程、会话、工具或记忆。"""
    low = (url or "").lower().rstrip("/")
    resolved = provider or (
        "anthropic" if "anthropic.com" in low or low.endswith("/messages") else
        "gemini" if "generativelanguage.googleapis.com" in low else
        "openai_responses" if low.endswith("/responses") else
        "openai_compatible"
    )
    if resolved == "anthropic":
        return dict(levels=["off", "minimal", "low", "medium", "high", "xhigh", "max"],
                    source="Anthropic Messages 协议支持思考预算", mode="effort")
    if resolved == "gemini":
        return dict(levels=["off", "minimal", "low", "medium", "high", "xhigh"],
                    source="Gemini REST 协议支持 thinkingBudget", mode="effort")
    if resolved == "openai_responses":
        return dict(levels=["minimal", "low", "medium", "high", "xhigh"],
                    source="OpenAI Responses 协议支持 reasoning.effort", mode="effort")
    headers = {"Authorization": "Bearer " + key} if key else {}
    with httpx.Client(headers=headers, timeout=15, trust_env=False) as client:
        catalog = client.get(url + "/models")
        if catalog.status_code == 429:
            raise ValueError("服务限流，请稍后再探测。")
        if catalog.is_success:
            try:
                data = catalog.json()
            except ValueError:
                data = []
            rows = data.get("data") if isinstance(data, dict) else data
            for row in (rows if isinstance(rows, list) else []):
                if isinstance(row, dict) and row.get("id") == model:
                    declared = row.get("supported_reasoning_efforts") or row.get("reasoning_efforts")
                    levels = [level for level in LEVELS if isinstance(declared, list) and level in declared]
                    if levels:
                        return dict(levels=levels, source="服务目录声明", mode="effort")

        def trial(choice):
            response = client.post(url + "/chat/completions", json={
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
            # 正文与私有推理均不返回给调用方。
            reasoning = bool(message.get("reasoning_content") or message.get("reasoning") or detail.get("reasoning_tokens"))
            if not reasoning and not message.get("content"):
                raise ValueError("探测没有得到可辨识的模型输出。")
            return reasoning

        # 默默忽略参数的代理也会返回成功，先确认服务确实校验档位。
        if trial("__invalid_effort_probe__") is None:
            levels = []
            with ThreadPoolExecutor(max_workers=2) as pool:
                for i in range(0, len(LEVELS), 2):
                    pair = LEVELS[i:i+2]
                    levels.extend(level for level, result in zip(pair, pool.map(trial, pair)) if result is not None)
            if levels:
                return dict(levels=levels, source="接口已接受档位参数", mode="effort")
        if trial("off") is False and trial("on") is True:
            return dict(levels=["off", "on"], source="已观察到思考开关差异", mode="toggle")
        return dict(levels=[], source="未能确认思考档位，使用服务默认", mode="effort")
