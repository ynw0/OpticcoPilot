"""FastAPI application for OpticCopilot WebUI."""

from __future__ import annotations

import json
import logging
import re
import asyncio
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from opticcopilot.agents.base import TaskContext
from opticcopilot.agents.chief_designer import ChiefDesigner
from opticcopilot.agents.knowledge import KnowledgeAgent
from opticcopilot.agents.review import ReviewAgent
from opticcopilot.api.routes import analyze, chat, design, optimize, projects, report
from opticcopilot.config import get_settings
from opticcopilot.core.llm import get_llm_client
from opticcopilot.core.messages import message_text
from opticcopilot.tools.helpers import create_tool_router
from opticcopilot.core.text_encoding import repair_mojibake_text

logger = logging.getLogger(__name__)

_TEMPLATE_DIR = Path(__file__).parents[1] / "web" / "templates"
_ZEMAX_CONNECT_LOCK = asyncio.Lock()


def _chief_design_error(data: dict[str, object]) -> str:
    """Extract a visible failure reason from a ChiefDesigner result payload."""
    question = data.get("clarification_question")
    if question:
        return str(question)
    loop = data.get("loop")
    if isinstance(loop, dict):
        reason = loop.get("reason")
        if reason:
            return _localize_message(str(reason))
        history = loop.get("history")
        if isinstance(history, list) and history:
            last = history[-1]
            if isinstance(last, dict) and last.get("reason"):
                return _localize_message(str(last["reason"]))
        if loop.get("completed_with_issues") or loop.get("acceptance_passed") is False:
            performance = data.get("performance")
            if isinstance(performance, dict):
                acceptance = performance.get("acceptance")
                if isinstance(acceptance, dict):
                    return _localize_message(
                        f"真实 Zemax 设计结果未通过验收：{acceptance.get('checks', {})}"
                    )
            return "真实 Zemax 设计结果未通过验收。"
        if loop.get("state"):
            return f"设计没有完成；当前状态为 {loop['state']}。"
    return "设计没有完成。"


def _localize_message_legacy(message: object) -> str:
    """Legacy mojibake localizer kept temporarily until server.py is cleaned."""
    if isinstance(message, dict):
        for key in ("message", "detail", "error"):
            value = message.get(key)
            if value:
                return _localize_message(value)
    text = repair_mojibake_text(str(message or "")).strip()
    if not text:
        return "操作没有完成。"
    replacements = {
        "No message provided": "未提供消息。",
        "No requirements provided": "未提供设计需求。",
        "Design did not complete.": "设计没有完成。",
        "Zemax not connected": "Zemax 未连接。",
        "Missing required field: system_id": "缺少必填字段：system_id。",
        "HALTED: fallback/degraded AI path requires user confirmation.": (
            "流程已暂停：AI 降级或回退路径需要用户确认。"
        ),
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    return text


def _localize_message(message: object) -> str:
    """Return deterministic Chinese WebUI text for common backend messages."""
    if isinstance(message, dict):
        for key in ("message", "detail", "error"):
            value = message.get(key)
            if value:
                return _localize_message(value)

    text = repair_mojibake_text(str(message or "")).strip()
    if not text:
        return message_text("web.operation_not_completed")

    replacements = {
        "No message provided": message_text("web.no_message"),
        "No requirements provided": message_text("web.no_requirements"),
        "Design did not complete.": message_text("web.design_not_completed"),
        "Zemax not connected": message_text("web.zemax_not_connected"),
        "Missing required field: system_id": "缺少必填字段：system_id。",
        "HALTED: fallback/degraded AI path requires user confirmation.": message_text(
            "web.fallback_requires_confirmation"
        ),
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    return text


def _sse_event(stage: str, status: str, data: object) -> str:
    payload = {"stage": stage, "status": status, "data": data}
    return f"data: {json.dumps(payload, ensure_ascii=False, default=str)}\n\n"


def _generic_design_clarification(message: str) -> dict[str, object] | None:
    """Return a fast clarification for design requests with no usable specs."""
    text = str(message or "").lower()
    has_specific_spec = any(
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
    ) or bool(re.search(r"\d", text))
    if has_specific_spec:
        return None
    return {
        "success": False,
        "clarification_required": True,
        "clarification_question": (
            "请补充镜头设计参数后继续：焦距或倍率、F 数或 NA、视场、波段、"
            "共轭方式，以及是否有 .zmx/.zos 起点文件。"
        ),
        "clarification_options": [
            {
                "label": "我会补充参数",
                "value": {"decision_id": "requirements", "action": "provide_more_specs"},
                "rationale": "参数齐全后再进入真实 Zemax 设计流程，避免空泛请求卡住。",
                "recommended": True,
            }
        ],
        "reasoning_trace": ["设计暂停：请求过于笼统，等待补充关键参数。"],
        "loop": {"state": "needs_clarification", "terminal": False},
    }


def _optimize_file_clarification() -> dict[str, object]:
    return {
        "success": False,
        "clarification_required": True,
        "clarification_question": (
            "请提供一个真实存在的 Zemax 镜头文件路径（.zmx 或 .zos），"
            "优化模块只基于现有文件进行真实 ZOS-API 分析和优化。"
        ),
        "clarification_options": [],
        "decision_points": [
            {
                "id": "starting_point",
                "stage": "starting_point",
                "question": "请提供真实 .zmx/.zos 文件路径。",
                "options": [],
                "allow_custom": True,
                "custom_hint": "输入 C:\\path\\lens.zmx",
                "timeout_seconds": None,
            }
        ],
        "reasoning_trace": ["优化暂停：缺少真实 Zemax 文件路径。"],
        "loop": {"state": "needs_starting_point_file", "terminal": False},
    }


def _extract_starting_point_path_from_text(text: str) -> str | None:
    match = re.search(
        r"([A-Za-z][:\uff1a][\\/][^\r\n\"'\u201c\u201d\u2018\u2019<>|?*]*?\.(?:zmx|zos))",
        text,
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    path = match.group(1).replace("\uff1a", ":").strip()
    return path if Path(path).exists() else None

def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()

    app = FastAPI(
        title="OpticCopilot",
        version="0.3.0",
        debug=settings.debug,
    )

    app.mount(
        "/static",
        StaticFiles(directory=str(settings.web.static_dir)),
        name="static",
    )

    templates = Jinja2Templates(directory=str(_TEMPLATE_DIR))

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(request, "index.html")

    @app.get("/favicon.ico")
    def favicon() -> Response:
        return Response(status_code=204)

    @app.get("/design", response_class=HTMLResponse)
    def design_page(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(request, "design.html")

    @app.get("/chat", response_class=HTMLResponse)
    def chat_page(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(request, "chat.html")

    @app.get("/viewer", response_class=HTMLResponse)
    def viewer_page(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(request, "viewer.html")

    @app.get("/report", response_class=HTMLResponse)
    def report_page(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(request, "report.html")

    @app.get("/projects", response_class=HTMLResponse)
    def projects_page(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(request, "projects.html")

    def _chat_sync(message: str) -> dict[str, object]:
        """Handle non-design chat messages with LLM general conversation."""
        from opticcopilot.api.routes.chat import _general_chat

        response_text = _general_chat(message)
        return {
            "ok": True,
            "stages": {"chat": {"output": response_text, "success": True}},
            "errors": [],
        }

    @app.post("/api/chat")
    def api_chat(request: dict[str, object]) -> dict[str, object]:
        message = request.get("message", "")
        if not message:
            return {"ok": False, "error": "未提供消息。"}
        chat_mode = str(request.get("chat_mode") or request.get("module") or "auto").strip().lower()
        intent = str(request.get("intent") or "").strip().lower()
        starting_point_path = request.get("starting_point_path")
        force_design = chat_mode in {"design", "designer", "lens_design", "设计"}
        force_optimize = chat_mode in {
            "optimize",
            "optimization",
            "lens_optimize",
            "优化",
        } or intent == "optimize"
        force_conversation = chat_mode in {"chat", "conversation", "dialog", "对话"}
        has_decision_payload = request.get("decision_payload") not in (None, "")
        if not force_design and force_conversation:
            return _chat_sync(str(message))
        if force_optimize and not has_decision_payload:
            if not isinstance(starting_point_path, str) or not starting_point_path.strip():
                path_from_message = _extract_starting_point_path_from_text(str(message))
                starting_point_path = path_from_message or ""
            if not str(starting_point_path or "").strip():
                data = _optimize_file_clarification()
                return {
                    "ok": False,
                    "halted": True,
                    "halted_stage": "optimize",
                    "stages": {
                        "design": {
                            "output": str(data["clarification_question"]),
                            "success": False,
                            "data": data,
                        }
                    },
                    "specs": {},
                    "errors": [str(data["clarification_question"])],
                    "warnings": [str(data["clarification_question"])],
                }
        if force_design or force_optimize or chat._looks_like_design_request(str(message)):
            generic_clarification = (
                None
                if has_decision_payload or force_optimize
                else _generic_design_clarification(str(message))
            )
            if generic_clarification is not None:
                return {
                    "ok": False,
                    "halted": True,
                    "halted_stage": "design",
                    "stages": {
                        "design": {
                            "output": str(generic_clarification["clarification_question"]),
                            "success": False,
                            "data": generic_clarification,
                        }
                    },
                    "specs": {},
                    "errors": [str(generic_clarification["clarification_question"])],
                    "warnings": [str(generic_clarification["clarification_question"])],
                }
            result = design.design({
                "requirements": str(message),
                "interaction_mode": request.get("interaction_mode"),
                "decision_timeout_seconds": request.get("decision_timeout_seconds"),
                "decision_payload": request.get("decision_payload"),
                "starting_point_path": starting_point_path,
                "intent": "optimize" if force_optimize else "design",
            })
            data = result.get("data", {}) if isinstance(result, dict) else {}
            ok = bool(result.get("ok")) if isinstance(result, dict) else False
            error = result.get("error") if isinstance(result, dict) else "Design did not complete."
            output = (
                _localize_message(error)
                if error
                else "\n".join(data.get("reasoning_trace", [])) if isinstance(data, dict) else ""
            )
            return {
                "ok": ok,
                "halted": not ok,
                "halted_stage": None if ok else "design",
                "stages": {
                    "design": {
                        "output": output,
                        "success": ok,
                        "data": data if isinstance(data, dict) else {},
                    }
                },
                "specs": data.get("requirements", {}) if isinstance(data, dict) else {},
                "errors": [] if ok else [_localize_message(error or "Design did not complete.")],
                "warnings": [] if ok else [_localize_message(error or "Design did not complete.")],
            }
        return _chat_sync(str(message))

    @app.get("/api/chat/stream")
    def api_chat_stream(
        message: str = Query(default=""),
        interaction_mode: str = Query(default="key"),
        decision_timeout_seconds: int = Query(default=600),
        chat_mode: str = Query(default="auto"),
        decision_payload: str = Query(default=""),
        starting_point_path: str = Query(default=""),
        intent: str = Query(default=""),
    ) -> StreamingResponse:
        """SSE chat endpoint used by the WebUI."""

        async def stream():
            if not message.strip():
                yield _sse_event("error", "error", "未提供消息。")
                yield _sse_event("complete", "completed", {})
                return

            yield _sse_event("content", "started", "正在处理您的请求...\n")
            try:
                response = await asyncio.to_thread(
                    api_chat,
                    {
                        "message": message,
                        "interaction_mode": interaction_mode,
                        "decision_timeout_seconds": decision_timeout_seconds,
                        "chat_mode": chat_mode,
                        "decision_payload": decision_payload,
                        "starting_point_path": starting_point_path,
                        "intent": intent,
                    },
                )
                stages = response.get("stages", {}) if isinstance(response, dict) else {}
                design_stage = stages.get("design", {}) if isinstance(stages, dict) else {}
                chat_stage = stages.get("chat", {}) if isinstance(stages, dict) else {}

                if chat_stage:
                    output = _localize_message(chat_stage.get("output", ""))
                    yield _sse_event("content", "completed", output)
                elif design_stage:
                    data = design_stage.get("data", {}) if isinstance(design_stage, dict) else {}
                    output = _localize_message(design_stage.get("output", ""))
                    if output:
                        yield _sse_event("content", "progress", output)
                    if isinstance(data, dict) and data.get("clarification_required"):
                        yield _sse_event("clarification", "required", data)
                    elif response.get("ok"):
                        yield _sse_event("design", "completed", data)
                    else:
                        error_text = _localize_message(
                            (response.get("errors") or response.get("warnings") or ["设计没有完成。"])[0]
                        )
                        yield _sse_event("error", "error", error_text)
                else:
                    error_text = _localize_message(response.get("error", "请求没有返回有效结果。"))
                    yield _sse_event("error", "error", error_text)
            except Exception as exc:
                logger.error("chat stream failed: %s", exc, exc_info=True)
                yield _sse_event("error", "error", f"对话处理失败：{exc}")
            finally:
                yield _sse_event("complete", "completed", {})

        return StreamingResponse(stream(), media_type="text/event-stream")

    @app.post("/api/design")
    def api_design(request: dict[str, object]) -> dict[str, object]:
        return design.design(request)

    @app.post("/api/analyze")
    def api_analyze(request: dict[str, object]) -> dict[str, object]:
        return analyze.analyze(request)

    @app.post("/api/optimize")
    def api_optimize(request: dict[str, object]) -> dict[str, object]:
        return optimize.optimize(request)

    @app.post("/api/report")
    def api_report(request: dict[str, object]) -> dict[str, object]:
        return report.report(request)

    @app.post("/api/explain")
    def api_explain(request: dict) -> dict:
        decision_type = request.get("decision_type", "")
        context = request.get("context", {})
        result = request.get("result", {})
        try:
            from opticcopilot.agents.explainer import explain_decision
            explanation = explain_decision(decision_type, context, result)
            return {"ok": True, "explanation": explanation}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    @app.post("/api/autonomous-design")
    def api_autonomous_design(request: dict) -> dict:
        """Run ChiefDesigner full autonomous design pipeline."""
        requirements = request.get("requirements", "")
        if not requirements:
            return {"ok": False, "error": "No requirements provided"}
        try:
            designer = ChiefDesigner()
            result = designer.design(
                requirements,
                interaction_mode=request.get("interaction_mode"),
                decision_timeout_seconds=request.get("decision_timeout_seconds"),
            )
            data = result.to_dict()
            return {
                "ok": bool(result.success),
                "data": data,
                "error": None if result.success else _chief_design_error(data),
            }
        except Exception as e:
            logger.error("autonomous-design failed: %s", e)
            return {"ok": False, "error": str(e)}

    @app.post("/api/knowledge")
    def api_knowledge(request: dict) -> dict:
        """Search optical knowledge base via KnowledgeAgent."""
        query = request.get("query", "")
        if not query:
            return {"ok": False, "error": "No query provided"}
        try:
            llm_client = get_llm_client()
            tool_router = create_tool_router()

            agent = KnowledgeAgent()
            task = TaskContext(
                goal=query,
                use_llm=True,
                tool_registry=tool_router,
                llm_context={},
            )
            result = agent.execute_with_llm(task, llm_client)
            degraded = bool(result.warnings) or result.execution_mode != "llm"
            answer = repair_mojibake_text(result.final_response)
            return {
                "ok": not degraded,
                "answer": answer,
                "tokens_used": result.tokens_used,
                "cost": result.cost,
                "execution_mode": result.execution_mode,
                "warnings": result.warnings,
                "error": answer if degraded else None,
            }
        except Exception as e:
            logger.error("knowledge search failed: %s", e)
            return {"ok": False, "error": str(e)}

    @app.post("/api/review")
    def api_review(request: dict) -> dict:
        """Review lens design against requirements via ReviewAgent."""
        analysis_results = request.get("analysis_results", {})
        specs = request.get("specs", {})
        try:
            llm_client = get_llm_client()

            agent = ReviewAgent()
            task = TaskContext(
                goal="Review design against requirements",
                context={"analysis_results": analysis_results, "specs": specs},
                use_llm=True,
                tool_registry=None,
            )
            result = agent.execute_with_llm(task, llm_client)
            degraded = bool(result.warnings) or result.execution_mode != "llm"
            return {
                "ok": not degraded,
                "review": result.final_response,
                "execution_mode": result.execution_mode,
                "warnings": result.warnings,
                "error": result.final_response if degraded else None,
            }
        except Exception as e:
            logger.error("review failed: %s", e)
            return {"ok": False, "error": str(e)}

    @app.post("/api/batch-optimize")
    def api_batch_optimize(request: dict) -> dict:
        """Run batch optimization with multiple strategies."""
        strategies = request.get("strategies", [])
        try:
            from opticcopilot.core.batch_optimizer import run_batch_strategies
            # Try to get actual Zemax system; if unavailable, pass None
            system = None
            try:
                from opticcopilot.zemax.helpers import get_zemax_connection
                conn = get_zemax_connection()
                if conn.is_connected:
                    system = conn.primary_system
            except Exception:
                pass

            result = run_batch_strategies(system, strategies=strategies if strategies else None)
            return {
                "ok": True,
                "data": result,
            }
        except Exception as e:
            logger.error("batch-optimize failed: %s", e)
            return {"ok": False, "error": str(e)}

    @app.get("/api/skills")
    def api_skills_list() -> dict:
        """List all available skills."""
        try:
            skills_dir = Path(__file__).parents[2] / "skills"
            skills = []
            for skill_file in skills_dir.glob("*.md"):
                skills.append({
                    "name": skill_file.stem,
                    "filename": skill_file.name,
                })
            return {"ok": True, "skills": skills}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    @app.get("/api/skills/{name}")
    def api_skill_get(name: str) -> dict:
        """Get the content of a specific skill."""
        try:
            skills_dir = Path(__file__).parents[2] / "skills"
            skill_file = skills_dir / f"{name}.md"
            if not skill_file.exists():
                return {"ok": False, "error": f"Skill not found: {name}"}
            content = skill_file.read_text(encoding="utf-8")
            return {"ok": True, "name": name, "content": content}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    @app.post("/api/ingest")
    async def api_ingest(file: UploadFile) -> dict:
        """Upload a PDF and ingest it into the knowledge base."""
        if not file.filename or not file.filename.lower().endswith(".pdf"):
            return {"ok": False, "error": "Only PDF files are allowed"}

        try:
            from opticcopilot.knowledge.ingest import ingest_pdf
            from opticcopilot.knowledge.store import ChromaKnowledgeStore

            # Create knowledge store
            store = ChromaKnowledgeStore()

            # Save uploaded file to temp location
            import tempfile
            with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
                content = await file.read()
                tmp.write(content)
                tmp_path = tmp.name

            # Ingest the PDF
            result = ingest_pdf(store, tmp_path)

            # Clean up temp file
            import os
            os.unlink(tmp_path)

            return {"ok": True, "entries": result}
        except Exception as e:
            logger.error("PDF ingest failed: %s", e)
            return {"ok": False, "error": str(e)}

    @app.post("/api/asphere-optimize")
    def api_asphere_optimize(request: dict) -> dict:
        """Find best surfaces for aspherization and optimize coefficients."""
        try:
            system = None
            try:
                from opticcopilot.zemax.helpers import get_zemax_connection
                conn = get_zemax_connection()
                if conn.is_connected:
                    system = conn.primary_system
            except Exception:
                pass

            if system is None:
                return {"ok": False, "error": "Zemax not connected"}

            from opticcopilot.zemax.asphere_optimizer import optimize_aspheres
            result = optimize_aspheres(
                system,
                max_surfaces=request.get("max_surfaces", 3),
                timeout=request.get("timeout", 20),
            )
            if not result.get("success", False):
                return {"ok": False, "error": result.get("error", "Asphere optimization failed"), "data": result}
            return {"ok": True, "data": result}
        except Exception as e:
            logger.error("asphere-optimize failed: %s", e)
            return {"ok": False, "error": str(e)}

    @app.post("/api/glass-optimize")
    def api_glass_optimize(request: dict) -> dict:
        """Run glass substitution optimization."""
        try:
            system = None
            try:
                from opticcopilot.zemax.helpers import get_zemax_connection
                conn = get_zemax_connection()
                if conn.is_connected:
                    system = conn.primary_system
            except Exception:
                pass

            if system is None:
                return {"ok": False, "error": "Zemax not connected"}

            from opticcopilot.zemax.glass_optimizer import optimize_glasses, run_glass_hammer
            if request.get("surfaces"):
                result = optimize_glasses(system, surfaces=request["surfaces"])
            else:
                result = run_glass_hammer(system, timeout_seconds=request.get("timeout", 30))
            return {"ok": True, "data": result}
        except Exception as e:
            logger.error("glass-optimize failed: %s", e)
            return {"ok": False, "error": str(e)}

    @app.post("/api/tolerancing")
    def api_tolerancing(request: dict) -> dict:
        """Run tolerance analysis (sensitivity or Monte Carlo)."""
        try:
            system = None
            try:
                from opticcopilot.zemax.helpers import get_zemax_connection
                conn = get_zemax_connection()
                if conn.is_connected:
                    system = conn.primary_system
            except Exception:
                pass

            if system is None:
                return {"ok": False, "error": "Zemax not connected"}

            from opticcopilot.zemax.tolerancing import run_sensitivity_analysis, run_monte_carlo, estimate_yield
            mode = request.get("mode")
            if mode == "monte_carlo":
                result = run_monte_carlo(system, trials=request.get("trials", 200))
            elif mode == "yield":
                result = estimate_yield(system, mtf_target=request.get("mtf_target", 0.3))
            else:
                result = run_sensitivity_analysis(system)
            return {"ok": True, "data": result}
        except Exception as e:
            logger.error("tolerancing failed: %s", e)
            return {"ok": False, "error": str(e)}

    @app.post("/api/thermal")
    def api_thermal(request: dict) -> dict:
        """Analyze thermal performance across temperature range."""
        try:
            system = None
            try:
                from opticcopilot.zemax.helpers import get_zemax_connection
                conn = get_zemax_connection()
                if conn.is_connected:
                    system = conn.primary_system
            except Exception:
                pass

            if system is None:
                return {"ok": False, "error": "Zemax not connected"}

            from opticcopilot.zemax.thermal import analyze_thermal_performance, setup_thermal_configs
            if request.get("setup") is True:
                result = setup_thermal_configs(
                    system,
                    request.get("temperatures", [-40, -20, 0, 20, 40, 60, 80]),
                )
            else:
                result = analyze_thermal_performance(system, request.get("temperatures"))
            return {"ok": True, "data": result}
        except Exception as e:
            logger.error("thermal failed: %s", e)
            return {"ok": False, "error": str(e)}

    @app.post("/api/stray-light")
    def api_stray_light(request: dict) -> dict:
        """Analyze ghost paths and stray light."""
        try:
            system = None
            try:
                from opticcopilot.zemax.helpers import get_zemax_connection
                conn = get_zemax_connection()
                if conn.is_connected:
                    system = conn.primary_system
            except Exception:
                pass

            if system is None:
                return {"ok": False, "error": "Zemax not connected"}

            from opticcopilot.zemax.stray_light import analyze_ghost_paths, estimate_veiling_glare
            ghosts = analyze_ghost_paths(system, request.get("num_reflections", 2))
            vgi = estimate_veiling_glare(system)
            return {"ok": True, "data": {**ghosts, **vgi}}
        except Exception as e:
            logger.error("stray-light failed: %s", e)
            return {"ok": False, "error": str(e)}

    @app.post("/api/multi-config")
    def api_multi_config(request: dict) -> dict:
        """Set up multi-configuration for zoom lens."""
        try:
            system = None
            try:
                from opticcopilot.zemax.helpers import get_zemax_connection
                conn = get_zemax_connection()
                if conn.is_connected:
                    system = conn.primary_system
            except Exception:
                pass

            if system is None:
                return {"ok": False, "error": "Zemax not connected"}

            from opticcopilot.zemax.multi_config import setup_zoom_configs, get_zoom_efl_range
            if request.get("zoom_positions"):
                setup_zoom_configs(
                    system,
                    request["zoom_positions"],
                    request.get("surface", 2),
                )
            efl_range = get_zoom_efl_range(system)
            return {"ok": True, "data": {"efl_range": efl_range}}
        except Exception as e:
            logger.error("multi-config failed: %s", e)
            return {"ok": False, "error": str(e)}

    @app.get("/api/projects")
    def api_projects_list() -> list[dict[str, object]]:
        """List real local projects discovered from outputs and metadata."""
        return projects.list_projects()

    @app.post("/api/projects")
    def api_projects_create(request: dict[str, object]) -> dict[str, object]:
        """Create a real local project metadata entry."""
        return projects.create_project(request)

    @app.delete("/api/projects/{project_id}")
    def api_projects_delete(project_id: str) -> dict[str, object]:
        """Delete a real local project metadata entry."""
        return projects.delete_project(project_id)

    @app.get("/api/zemax/status")
    def api_zemax_status() -> dict:
        """Check Zemax connection status."""
        try:
            from opticcopilot.zemax.helpers import get_zemax_connection
            conn = get_zemax_connection()
            connected = bool(conn.check_alive(clear_stale=True))
            mode = conn.connection_mode if connected else None
            version = ""
            if connected and conn.application is not None:
                version = str(getattr(conn.application, "Version", "") or "")
            return {
                "ok": True,
                "connected": connected,
                "mode": mode,
                "version": version,
            }
        except Exception as e:
            return {
                "ok": True,
                "connected": False,
                "mode": None,
                "version": "",
                "error": str(e),
            }

    @app.post("/api/zemax/connect")
    async def api_zemax_connect(request: dict) -> dict:
        """Connect to Zemax in specified mode."""
        mode = str(request.get("mode", "standalone") or "standalone").strip().lower()
        if mode not in {"standalone", "interactive"}:
            return {
                "ok": False,
                "connected": False,
                "error": "连接模式无效，请选择独立模式或扩展模式。",
            }
        async with _ZEMAX_CONNECT_LOCK:
            try:
                from opticcopilot.zemax.helpers import get_zemax_connection
                conn = get_zemax_connection()
                if conn.check_alive(clear_stale=True):
                    if conn.connection_mode == mode:
                        version = str(getattr(conn.application, "Version", "") or "")
                        return {
                            "ok": True,
                            "connected": True,
                            "version": version,
                            "mode": mode,
                            "already_connected": True,
                            "message": "Zemax 已连接，无需重复连接。",
                        }
                    return {
                        "ok": False,
                        "connected": True,
                        "mode": conn.connection_mode,
                        "error": (
                            f"Zemax 已通过 {conn.connection_mode} 模式连接。"
                            "请先点击断开，再切换连接模式。"
                        ),
                    }
                if conn.application is not None:
                    conn.disconnect()
                conn.connect(mode=mode)
            # Auto-load common glass catalogs on connect
                try:
                    from opticcopilot.zemax.materials import ensure_common_glass_catalogs
                    added = ensure_common_glass_catalogs(conn)
                except Exception:
                    added = []
                version = str(getattr(conn.application, "Version", "") or "")
                return {"ok": True, "connected": True, "version": version, "mode": mode, "glass_catalogs_added": added}
            except Exception as e:
                text = _localize_message(str(e))
                if mode == "interactive" and ("IPC" in text or "ConnectAsExtension" in text or "Interactive Extension" in text):
                    text = (
                        "扩展模式连接失败：请先打开 OpticStudio GUI，在 Programming > "
                        "Interactive Extension 中启动监听，然后再点击扩展连接。"
                    )
                return {"ok": False, "connected": False, "error": text}

    @app.post("/api/zemax/disconnect")
    def api_zemax_disconnect() -> dict:
        """Disconnect from Zemax."""
        try:
            from opticcopilot.zemax.helpers import get_zemax_connection
            conn = get_zemax_connection()
            conn.disconnect()
            return {"ok": True, "connected": False}
        except Exception as e:
            logger.warning("zemax disconnect cleanup raised: %s", e, exc_info=True)
            return {
                "ok": True,
                "connected": False,
                "warning": _localize_message(str(e)),
            }

    # 鈹€鈹€ Conversation persistence 鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€
    import json as _json
    from pathlib import Path as _Path

    _CONV_DIR = _Path(__file__).parents[3] / "data" / "conversations"
    _CONV_DIR.mkdir(parents=True, exist_ok=True)

    @app.get("/api/conversations")
    def api_conversations_list(mode: str | None = Query(default=None)) -> dict:
        """List saved conversations, newest first."""
        requested_mode = str(mode or "").strip().lower()
        convs = []
        for p in sorted(_CONV_DIR.glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True):
            try:
                data = _json.loads(p.read_text(encoding="utf-8"))
                chat_mode = str(data.get("chatMode", data.get("mode", "design")) or "design").lower()
                if requested_mode in {"design", "optimize", "chat"} and chat_mode != requested_mode:
                    continue
                convs.append({
                    "id": p.stem,
                    "title": data.get("title", "未命名对话"),
                    "chatMode": chat_mode,
                    "updated": data.get("updated", ""),
                    "message_count": len(data.get("messages", [])),
                })
            except Exception:
                pass
        return {"ok": True, "conversations": convs}

    @app.get("/api/conversations/{conv_id}")
    def api_conversation_get(conv_id: str) -> dict:
        """Load a saved conversation."""
        safe = _Path(conv_id).stem
        path = _CONV_DIR / f"{safe}.json"
        if not path.exists():
            return {"ok": False, "error": "对话不存在。"}
        try:
            data = _json.loads(path.read_text(encoding="utf-8"))
            return {"ok": True, "data": data}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    @app.post("/api/conversations/{conv_id}")
    def api_conversation_save(conv_id: str, request: dict) -> dict:
        """Save/update a conversation."""
        safe = _Path(conv_id).stem
        path = _CONV_DIR / f"{safe}.json"
        try:
            import datetime
            request["updated"] = datetime.datetime.now().isoformat()
            path.write_text(_json.dumps(request, ensure_ascii=False, indent=2), encoding="utf-8")
            return {"ok": True, "id": safe}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    @app.delete("/api/conversations/{conv_id}")
    def api_conversation_delete(conv_id: str) -> dict:
        """Delete a conversation."""
        safe = _Path(conv_id).stem
        path = _CONV_DIR / f"{safe}.json"
        try:
            if path.exists():
                path.unlink()
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    @app.post("/api/zosapi/inventory")
    def api_zosapi_inventory(request: dict) -> dict:
        """Reflect installed ZOS-API interfaces/classes/enums."""
        try:
            from opticcopilot.zemax.zosapi_bridge import list_zosapi_inventory
            return {
                "ok": True,
                "data": list_zosapi_inventory(
                    namespace_prefix=request.get("namespace_prefix", "ZOSAPI"),
                    kind=request.get("kind", ""),
                    limit=int(request.get("limit", 500)),
                ),
            }
        except Exception as e:
            return {"ok": False, "error": str(e)}

    @app.post("/api/zosapi/type")
    def api_zosapi_type(request: dict) -> dict:
        """Describe one reflected ZOS-API type."""
        try:
            from opticcopilot.zemax.zosapi_bridge import describe_zosapi_type
            return {"ok": True, "data": describe_zosapi_type(str(request.get("type_name", "")))}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    @app.post("/api/zosapi/get")
    def api_zosapi_get(request: dict) -> dict:
        """Read a real ZOS-API property/object path."""
        try:
            from opticcopilot.zemax.zosapi_bridge import get_zosapi_value
            return {"ok": True, "data": get_zosapi_value(request.get("path", []))}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    @app.post("/api/zosapi/set")
    def api_zosapi_set(request: dict) -> dict:
        """Write a real ZOS-API property path."""
        try:
            from opticcopilot.zemax.zosapi_bridge import set_zosapi_value
            return {
                "ok": True,
                "data": set_zosapi_value(request.get("path", []), request.get("value")),
            }
        except Exception as e:
            return {"ok": False, "error": str(e)}

    @app.post("/api/zosapi/call")
    def api_zosapi_call(request: dict) -> dict:
        """Call a real ZOS-API method."""
        try:
            from opticcopilot.zemax.zosapi_bridge import call_zosapi_method
            return {
                "ok": True,
                "data": call_zosapi_method(
                    request.get("path", []),
                    str(request.get("method", "")),
                    request.get("args", []),
                ),
            }
        except Exception as e:
            return {"ok": False, "error": str(e)}

    @app.get("/api/outputs")
    def api_outputs() -> list[dict[str, object]]:
        """List report files from data/outputs/ directory."""
        outputs_dir = Path(settings.web.outputs_dir)
        if not outputs_dir.exists():
            return []

        reports = []
        for ext in ("*.md", "*.html", "*.pdf"):
            for file in outputs_dir.glob(ext):
                stat = file.stat()
                reports.append({
                    "filename": file.name,
                    "size": stat.st_size,
                    "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                })
        return sorted(reports, key=lambda r: r["modified"], reverse=True)

    @app.get("/api/output-file/{filename}")
    def api_output_file(filename: str) -> FileResponse:
        """Download a generated local output file by basename only."""
        outputs_dir = Path(settings.web.outputs_dir).resolve()
        safe_name = Path(filename).name
        file_path = (outputs_dir / safe_name).resolve()
        if not str(file_path).lower().startswith(str(outputs_dir).lower()):
            raise HTTPException(status_code=400, detail="Invalid output path")
        if not file_path.exists() or not file_path.is_file():
            raise HTTPException(status_code=404, detail="Output file not found")
        return FileResponse(str(file_path), filename=safe_name)

    @app.post("/api/upload")
    async def api_upload(file: UploadFile) -> dict[str, object]:
        """Accept .zmx file upload and save to data/outputs/ with timestamp prefix."""
        outputs_dir = Path(settings.web.outputs_dir)
        outputs_dir.mkdir(parents=True, exist_ok=True)

        # Validate file extension
        if not file.filename or not file.filename.lower().endswith(".zmx"):
            raise HTTPException(
                status_code=400,
                detail="只允许上传真实 Zemax .zmx 镜头文件。",
            )

        max_size = 50 * 1024 * 1024
        content = await file.read()
        size = len(content)

        if size > max_size:
            raise HTTPException(status_code=400, detail="File too large (max 50MB)")

        # Generate timestamped filename to avoid overwrites
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_name = Path(file.filename).name.replace(" ", "_")
        output_path = outputs_dir / f"{timestamp}_{safe_name}"

        try:
            with open(output_path, "wb") as f:
                f.write(content)
        except OSError as exc:
            raise HTTPException(status_code=500, detail="Disk write failed") from exc

        return {
            "ok": True,
            "filename": output_path.name,
            "system_id": str(output_path.resolve()),
            "size": size,
        }

    @app.get("/api/zemax/glasscat")
    def api_glasscat_list() -> dict:
        """List all available Zemax glass catalogs."""
        try:
            from opticcopilot.zemax.glasscat import list_catalogs
            catalogs = list_catalogs()
            return {"ok": True, "catalogs": [{"name": c.name, "filename": c.filename, "glass_count": c.glass_count, "comment": c.comment[:100] if c.comment else ""} for c in catalogs]}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    @app.get("/api/zemax/glasscat/search")
    def api_glasscat_search(q: str = "", catalog: str = "") -> dict:
        """Search for glass across catalogs."""
        try:
            from opticcopilot.zemax.glasscat import search_glass
            if not q:
                # Return all glasses from specified catalog, or first 100 if no catalog
                cats = [catalog] if catalog else None
            else:
                cats = [catalog] if catalog else None
            results = search_glass(q, cats)
            return {"ok": True, "results": [{"name": r.name, "n_d": r.n_d, "v_d": r.v_d, "catalog": r.catalog} for r in results[:100]]}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    return app


app = create_app()
