"""Chat route helpers for OpticCopilot."""

from __future__ import annotations

import re
import time
import inspect

from opticcopilot.core.llm import LLMClient


def chat(request=None):
    request = request or {}
    message = str(request.get("message", "") or "")
    if not message.strip():
        return {
            "success": False,
            "data": {},
            "errors": ["未提供消息。"],
            "messages": [],
            "latency_ms": 0,
        }
    if _looks_like_design_request(message):
        from opticcopilot.api.routes.design import design as run_design

        start = time.time()
        if _is_generic_design_request(message):
            data = {
                "success": False,
                "clarification_required": True,
                "clarification_question": (
                    "请补充镜头设计参数后继续：焦距或倍率、F 数或 NA、视场、波段、"
                    "共轭方式，以及是否有 .zmx/.zos 起点文件。"
                ),
                "clarification_options": [],
                "reasoning_trace": ["设计暂停：请求过于笼统，等待补充关键参数。"],
            }
            return {
                "success": False,
                "data": {"design": {"output": "", "success": False, "data": data}},
                "errors": [data["clarification_question"]],
                "messages": data["reasoning_trace"],
                "latency_ms": int((time.time() - start) * 1000),
            }
        result = run_design(
            {
                "requirements": message,
                "interaction_mode": request.get("interaction_mode"),
                "decision_timeout_seconds": request.get("decision_timeout_seconds"),
            }
        )
        latency_ms = int((time.time() - start) * 1000)
        data = result.get("data", {}) if isinstance(result, dict) else {}
        ok = bool(result.get("ok")) if isinstance(result, dict) else False
        error = result.get("error") if isinstance(result, dict) else "设计没有完成。"
        return {
            "success": ok,
            "data": {"design": {"output": "", "success": ok, "data": data}},
            "errors": [] if ok else [error or "设计没有完成。"],
            "messages": data.get("reasoning_trace", []) if isinstance(data, dict) else [],
            "latency_ms": latency_ms,
        }

    start = time.time()
    response_text = _general_chat(message)
    latency_ms = int((time.time() - start) * 1000)
    return {
        "success": True,
        "data": {"chat": {"output": response_text}},
        "errors": [],
        "messages": [response_text],
        "latency_ms": latency_ms,
    }


def _general_chat(message: str) -> str:
    """Handle non-design messages with a Chinese general conversation path."""
    try:
        llm_client = LLMClient()
        response = llm_client.complete(
            messages=[
                {
                    "role": "system",
                    "content": (
                        "你是 OpticCopilot 光学设计助手。请始终用中文回复。"
                        "可以回答光学设计、Zemax、像差、玻璃、优化和软件使用问题，"
                        "也可以进行简短日常对话。不要因为没有知识库检索工具就报错。"
                        "如果用户想设计、分析或优化镜头，请自然引导用户补充焦距、F 数或 NA、"
                        "视场、波段、共轭方式和 .zmx 文件路径。"
                    ),
                },
                {"role": "user", "content": message},
            ]
        )
        if inspect.isawaitable(response):
            try:
                response.close()  # type: ignore[attr-defined]
            except Exception:
                pass
            return "我在。你可以直接描述要设计、分析或优化的镜头，也可以先问一个光学问题。"
        content = response.get("content", "") if isinstance(response, dict) else str(response)
        if content:
            return content
        return "我在。你可以直接描述要设计、分析或优化的镜头，也可以先问一个光学问题。"
    except Exception as exc:
        return (
            f"对话服务暂时不可用：{exc}。"
            "如果要设计或优化镜头，请直接输入需求或提供 .zmx/.zos 文件路径。"
        )


def _looks_like_design_request(message: str) -> bool:
    text = str(message or "").lower()
    design_words = (
        "design",
        "create",
        "optimize",
        "redesign",
        "improve",
        "analyze",
        "analysis",
        "设计",
        "生成",
        "创建",
        "优化",
        "改进",
        "重新设计",
        "分析",
        "评价",
    )
    optical_words = (
        "lens",
        "optic",
        "objective",
        "microscope",
        "telescope",
        "triplet",
        "doublet",
        "wide-angle",
        "zemax",
        ".zmx",
        ".zos",
        "镜头",
        "透镜",
        "物镜",
        "目镜",
        "显微",
        "望远",
        "消色差",
        "复消色差",
        "双胶合",
        "三片",
        "光学系统",
        "焦距",
        "数值孔径",
        "na=",
    )
    if ".zmx" in text or ".zos" in text:
        return any(word in text for word in design_words) or any(
            word in text for word in ("mtf", "spot", "像质", "玻璃库", "玻璃")
        )
    if re.search(r"\b(f/\d|f-number|efl|na\s*=|mtf|spot)\b", text):
        return any(word in text for word in design_words) or any(
            word in text for word in optical_words
        )
    return any(word in text for word in design_words) and any(
        word in text for word in optical_words
    )


def _is_generic_design_request(message: str) -> bool:
    text = str(message or "").lower()
    return not (
        any(
            token in text
            for token in (
                "f/",
                "f#",
                "efl",
                "na",
                "fov",
                ".zmx",
                ".zos",
                "焦距",
                "数值孔径",
                "视场",
                "物高",
                "倍率",
                "放大率",
                "波段",
                "共轭",
                "mm",
            )
        )
        or bool(re.search(r"\d", text))
    )


def design() -> dict:
    """Fail clearly when this legacy helper is called."""
    return {"success": False, "error": "请使用 /api/design；旧版空 helper 已移除。"}


def analyze() -> dict:
    """Fail clearly when this legacy helper is called."""
    return {"success": False, "error": "请使用 /api/analyze；旧版空 helper 已移除。"}


def optimize() -> dict:
    """Fail clearly when this legacy helper is called."""
    return {"success": False, "error": "请使用 /api/optimize；旧版空 helper 已移除。"}


def report() -> dict:
    """Fail clearly when this legacy helper is called."""
    return {"success": False, "error": "请使用 /api/report；旧版空 helper 已移除。"}
