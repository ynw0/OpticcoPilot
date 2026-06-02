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
from opticcopilot.tools.helpers import create_tool_router
from opticcopilot.core.pipeline import run_design_pipeline
from opticcopilot.core.text_encoding import repair_mojibake_text

logger = logging.getLogger(__name__)

_TEMPLATE_DIR = Path(__file__).parents[1] / "web" / "templates"


def _chief_design_error(data: dict[str, object]) -> str:
    """Extract a visible failure reason from a ChiefDesigner result payload."""
    question = data.get("clarification_question")
    if question:
        return str(question)
    loop = data.get("loop")
    if isinstance(loop, dict):
        history = loop.get("history")
        if isinstance(history, list) and history:
            last = history[-1]
            if isinstance(last, dict) and last.get("reason"):
                return str(last["reason"])
        if loop.get("state"):
            return f"Design did not complete; loop state is {loop['state']}."
    return "Design did not complete."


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
        """Run the 8-agent pipeline synchronously, returning a structured dict."""
        llm_client = get_llm_client()
        tool_router = create_tool_router()
        return run_design_pipeline(message, llm_client, tool_router)

    @app.post("/api/chat")
    def api_chat(request: dict[str, object]) -> dict[str, object]:
        message = request.get("message", "")
        if not message:
            return {"ok": False, "error": "No message provided"}
        if chat._looks_like_design_request(str(message)):
            result = design.design({
                "requirements": str(message),
                "interaction_mode": request.get("interaction_mode"),
                "decision_timeout_seconds": request.get("decision_timeout_seconds"),
            })
            data = result.get("data", {}) if isinstance(result, dict) else {}
            ok = bool(result.get("ok")) if isinstance(result, dict) else False
            error = result.get("error") if isinstance(result, dict) else "Design did not complete."
            output = (
                str(error)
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
                "errors": [] if ok else [error or "Design did not complete."],
                "warnings": [] if ok else [error or "Design did not complete."],
            }
        return _chat_sync(message)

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
        system_id = request.get("system_id", "")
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
            connected = bool(conn.is_connected)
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
    def api_zemax_connect(request: dict) -> dict:
        """Connect to Zemax in specified mode."""
        mode = request.get("mode", "standalone")
        try:
            from opticcopilot.zemax.helpers import get_zemax_connection
            conn = get_zemax_connection()
            if conn.is_connected:
                conn.disconnect()
            conn.connect(mode=mode)
            version = str(getattr(conn.application, "Version", "") or "")
            return {"ok": True, "connected": True, "version": version, "mode": mode}
        except Exception as e:
            return {"ok": False, "connected": False, "error": str(e)}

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
        """Accept .zmx or .zos file upload and save to data/outputs/ with timestamp prefix."""
        outputs_dir = Path(settings.web.outputs_dir)
        outputs_dir.mkdir(parents=True, exist_ok=True)

        # Validate file extension
        if not file.filename or not (
            file.filename.lower().endswith(".zmx")
            or file.filename.lower().endswith(".zos")
        ):
            raise HTTPException(
                status_code=400,
                detail="Only real Zemax lens files (.zmx or .zos) are allowed",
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

    async def _chat_stream(
        message: str,
        interaction_mode: str | None = None,
        decision_timeout_seconds: int | None = None,
    ):
        """Async generator that runs the 8-agent pipeline and yields SSE events."""
        def _event(stage: str, status: str, data: object) -> str:
            payload = {"stage": stage, "status": status, "data": data}
            return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

        STAGE_LABELS = {
            "plan": "正在分析光学需求...",
            "knowledge": "正在检索光学知识库...",
            "architect": "正在推荐镜头形式...",
            "design": "正在创建 Zemax 光学系统...",
            "optimize": "正在优化评价函数...",
            "analyze": "正在分析像质...",
            "report": "正在生成工程报告...",
            "review": "正在评审设计目标...",
        }

        if chat._looks_like_design_request(message):
            yield _event("stage", "design", STAGE_LABELS["design"])
            result = await asyncio.to_thread(
                design.design,
                {
                    "requirements": message,
                    "interaction_mode": interaction_mode,
                    "decision_timeout_seconds": decision_timeout_seconds,
                },
            )
            data = result.get("data", {}) if isinstance(result, dict) else {}
            ok = bool(result.get("ok")) if isinstance(result, dict) else False
            error = result.get("error") if isinstance(result, dict) else "Design did not complete."
            text = (
                str(error)
                if error
                else "\n".join(data.get("reasoning_trace", [])) if isinstance(data, dict) else ""
            )
            if text:
                yield _event("content", "token", text)
            if isinstance(data, dict) and data.get("clarification_required"):
                yield _event("clarification", "required", data)
            elif ok:
                yield _event("design", "completed", data)
            else:
                yield _event("error", "error", error or "Design did not complete.")
            yield _event("complete", "complete", "")
            return

        llm_client = get_llm_client()
        tool_router = create_tool_router()
        result = await asyncio.to_thread(run_design_pipeline, message, llm_client, tool_router)

        for stage_name, stage_data in result["stages"].items():
            yield _event("stage", stage_name, STAGE_LABELS.get(stage_name, stage_name))
            text = stage_data.get("output", "")
            if text:
                for sentence in re.split(r"(?<=[.!?\n])\s+", text):
                    if sentence.strip():
                        yield _event("content", "token", sentence)

        yield _event("complete", "complete", "")

    @app.get("/api/chat/stream")
    async def api_chat_stream(
        message: str = Query(""),
        interaction_mode: str | None = Query(None),
        decision_timeout_seconds: int | None = Query(None),
    ) -> StreamingResponse:
        """SSE streaming chat endpoint."""
        return StreamingResponse(
            _chat_stream(message, interaction_mode, decision_timeout_seconds),
            media_type="text/event-stream",
        )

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
            from opticcopilot.zemax.glasscat import search_glass, list_catalogs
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
