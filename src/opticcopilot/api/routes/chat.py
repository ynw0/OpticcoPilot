"""Chat route helpers for OpticCopilot."""

from __future__ import annotations

from opticcopilot.core.llm import LLMClient


def chat(request=None):
    import time
    request = request or {}
    message = request.get("message", "")
    if not message:
        return {"success": False, "data": {}, "errors": ["No message provided"], "messages": [], "latency_ms": 0}
    if _looks_like_design_request(message):
        from opticcopilot.api.routes.design import design as run_design

        start = time.time()
        result = run_design({"requirements": message})
        latency_ms = int((time.time() - start) * 1000)
        if not result.get("ok"):
            data = result.get("data")
            design_payload = (
                {"design": {"output": "", "success": False, "data": data}}
                if isinstance(data, dict)
                else {}
            )
            return {
                "success": False,
                "data": design_payload,
                "errors": [result.get("error", {})],
                "messages": [],
                "latency_ms": latency_ms,
            }
        return {
            "success": bool(result.get("data", {}).get("success")),
            "data": {"design": {"output": "", "success": True, "data": result["data"]}},
            "errors": [] if result.get("data", {}).get("success") else [result["data"].get("clarification_question", "Design did not complete.")],
            "messages": result.get("data", {}).get("reasoning_trace", []),
            "latency_ms": latency_ms,
        }

    from opticcopilot.core.pipeline import run_design_pipeline
    from opticcopilot.tools.registry import ToolRegistry, register_all
    from opticcopilot.tools.tool_router import ToolRouter
    llm_client = LLMClient()
    registry = ToolRegistry(); register_all(registry)
    tool_router = ToolRouter(registry=registry)
    start = time.time()
    pipeline_result = run_design_pipeline(message, llm_client, tool_router)
    latency_ms = int((time.time() - start) * 1000)
    return {
        "success": pipeline_result.get("ok", False),
        "data": pipeline_result.get("stages", {}),
        "errors": pipeline_result.get("errors", []),
        "messages": [],
        "latency_ms": latency_ms,
    }


def _looks_like_design_request(message: str) -> bool:
    text = str(message or "").lower()
    design_words = ("design", "create", "生成", "设计")
    optical_words = ("lens", "optic", "telescope", "triplet", "doublet", "wide-angle", "镜头", "望远", "双胶合")
    return any(word in text for word in design_words) and any(word in text for word in optical_words)


def design() -> dict:
    """Fail clearly when this legacy helper is called."""
    return {"success": False, "error": "Use /api/design; legacy empty helper removed"}


def analyze() -> dict:
    """Fail clearly when this legacy helper is called."""
    return {"success": False, "error": "Use /api/analyze; legacy empty helper removed"}


def optimize() -> dict:
    """Fail clearly when this legacy helper is called."""
    return {"success": False, "error": "Use /api/optimize; legacy empty helper removed"}


def report() -> dict:
    """Fail clearly when this legacy helper is called."""
    return {"success": False, "error": "Use /api/report; legacy empty helper removed"}
