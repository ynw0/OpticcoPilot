"""API route stubs for OpticCopilot."""

from __future__ import annotations

from opticcopilot.core.llm import LLMClient


def chat(request=None):
    import time
    from opticcopilot.core.pipeline import run_design_pipeline
    from opticcopilot.tools.registry import ToolRegistry, register_all
    from opticcopilot.tools.tool_router import ToolRouter
    request = request or {}
    message = request.get("message", "")
    if not message:
        return {"success": False, "data": {}, "errors": ["No message provided"], "messages": [], "latency_ms": 0}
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


def design() -> dict:
    """Design endpoint stub."""
    return {}


def analyze() -> dict:
    """Analyze endpoint stub."""
    return {}


def optimize() -> dict:
    """Optimize endpoint stub."""
    return {}


def report() -> dict:
    """Report endpoint stub."""
    return {}
