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
            "errors": ["No message was provided."],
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
                    "Please provide lens design parameters before continuing: focal length or magnification, "
                    "F-number or NA, field, wavelength band, conjugate type, and whether a .zmx/.zos starting file exists."
                ),
                "clarification_options": [],
                "reasoning_trace": ["Design paused: the request is too generic and is waiting for key parameters."],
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
        error = result.get("error") if isinstance(result, dict) else "Design did not complete."
        return {
            "success": ok,
            "data": {"design": {"output": "", "success": ok, "data": data}},
            "errors": [] if ok else [error or "Design did not complete."],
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
    """Handle non-design messages with a general conversation path."""
    try:
        llm_client = LLMClient()
        response = llm_client.complete(
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are the OpticCopilot optical design assistant. Respond in the user's language. "
                        "You can answer questions about optical design, Zemax, aberrations, glass, optimization, "
                        "and software usage, and you can also handle brief everyday conversation. Do not fail just "
                        "because a knowledge-base search tool is unavailable. If the user wants to design, analyze, "
                        "or optimize a lens, naturally ask for focal length, F-number or NA, field, wavelength band, "
                        "conjugate type, and any .zmx file path."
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
            return "I am here. You can describe the lens to design, analyze, or optimize, or ask an optical question first."
        content = response.get("content", "") if isinstance(response, dict) else str(response)
        if content:
            return content
        return "I am here. You can describe the lens to design, analyze, or optimize, or ask an optical question first."
    except Exception as exc:
        return (
            f"Chat service is temporarily unavailable: {exc}. "
            "To design or optimize a lens, enter requirements directly or provide a .zmx/.zos file path."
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
        "\u8bbe\u8ba1",
        "\u751f\u6210",
        "\u521b\u5efa",
        "\u4f18\u5316",
        "\u6539\u8fdb",
        "\u91cd\u65b0\u8bbe\u8ba1",
        "\u5206\u6790",
        "\u8bc4\u4ef7",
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
        "\u955c\u5934",
        "\u900f\u955c",
        "\u7269\u955c",
        "\u76ee\u955c",
        "\u663e\u5fae",
        "\u671b\u8fdc",
        "\u6d88\u8272\u5dee",
        "\u590d\u6d88\u8272\u5dee",
        "\u53cc\u80f6\u5408",
        "\u4e09\u7247",
        "\u5149\u5b66\u7cfb\u7edf",
        "\u7126\u8ddd",
        "\u6570\u503c\u5b54\u5f84",
        "na=",
    )
    if ".zmx" in text or ".zos" in text:
        return any(word in text for word in design_words) or any(
            word in text for word in ("mtf", "spot", "\u50cf\u8d28", "\u73bb\u7483\u5e93", "\u73bb\u7483")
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
                "\u7126\u8ddd",
                "\u6570\u503c\u5b54\u5f84",
                "\u89c6\u573a",
                "\u7269\u9ad8",
                "\u500d\u7387",
                "\u653e\u5927\u7387",
                "\u6ce2\u6bb5",
                "\u5171\u8f6d",
                "mm",
            )
        )
        or bool(re.search(r"\d", text))
    )


def design() -> dict:
    """Fail clearly when this legacy helper is called."""
    return {"success": False, "error": "Use /api/design; the legacy empty helper has been removed."}


def analyze() -> dict:
    """Fail clearly when this legacy helper is called."""
    return {"success": False, "error": "Use /api/analyze; the legacy empty helper has been removed."}


def optimize() -> dict:
    """Fail clearly when this legacy helper is called."""
    return {"success": False, "error": "Use /api/optimize; the legacy empty helper has been removed."}


def report() -> dict:
    """Fail clearly when this legacy helper is called."""
    return {"success": False, "error": "Use /api/report; the legacy empty helper has been removed."}
