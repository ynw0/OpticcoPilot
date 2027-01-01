import asyncio
import os
from contextlib import asynccontextmanager
from importlib import import_module
from pathlib import Path
from typing import Literal

from fastapi import Body, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import Field, model_validator

from . import agent_mcp, checkpoints, compute_pool, jobs, terminal, terminal_session, zmx, zos_engine, zos_runner
from .apertures import AperturePreview, aperture_map
from .agent import (
    AGENT_TOOLS,
    AssistantSettings,
    Exchange,
    available_tools,
    collect_memories,
    extract_requirements,
    model_target,
    compose_prompt,
    prepare_agent,
    probe_model,
    run_agent,
)
from .agent_context import (
    answer_cut,
    cached_history,
    history_messages,
    history_start,
    retention_budget,
    window_usage,
)
from .agent_files import Attachment, parse_attachment, user_message
from .agent_memory import MemorySource
from .archive_import import convert_archive, convert_selection
from .catalogs import import_agf
from .design import Optimization, Tolerance, manufacturing_lens, tolerance_inputs
from .engines import cases, load_source
from .exchange import NativeSettings, _zemax_lock, evaluate_upload
from .model import Lens, Model
from .image_fiber import Detector, stage_projection
from .requirements import RequirementsRecord
from .surface_edit import EditContext, SurfaceEdit, edit_order, validate_context
from .tools import INDEPENDENT_TOOLS, TOOLS, Analysis, execute
from .toolsets import TOOL_TO_TOOLSET, default_active_toolsets, tools_catalog_metadata
from .zoom import ZoomSettings, ZoomSweep, prepare_path

root = Path(__file__).parent


@asynccontextmanager
async def lifespan(app):
    # 首次导入会递归加载材料子模块。在接收并发的工具请求和后台优化前完成初始化。
    import_module("optiland")
    try:
        yield
    finally:
        compute_pool.shutdown()


app = FastAPI(title="OpticcoPilot", lifespan=lifespan)


class Request(Model):
    lens: Lens | None = None
    args: dict = Field(default_factory=dict)
    engine: Literal["native", "zemax", "both"] = "native"
    engine_options: zos_engine.EngineOptions | None = None


class EngineSettingsUpdate(Model):
    zemax_dir: str | None = Field(default=None, max_length=512)
    default_engine: Literal["native", "zemax", "both"] | None = None
    zos_mode: Literal["standalone", "extension"] | None = None
    zos_instance: int | None = Field(default=None, ge=0)


class ZemaxTestRequest(Model):
    zemax_dir: str | None = Field(default=None, max_length=512)
    zos_mode: Literal["standalone", "extension"] = "standalone"
    zos_instance: int | None = Field(default=None, ge=0)


class Task(Model):
    line: int = Field(default=0, ge=0)
    lens: Lens | None = None
    task: str = Field(pattern=r"\S")
    history: list[Exchange] = Field(default_factory=list)
    attachments: list[Attachment] = Field(default_factory=list)
    plan: Optimization | None = None
    working_plan: Optimization | None = None
    tolerance: Tolerance | None = None
    plan_issue: str | None = None
    zoom: ZoomSweep | None = None
    settings: AssistantSettings | None = None
    requirements: RequirementsRecord | None = None


class ProjectMemoryVersion(Model):
    id: str = Field(pattern=r"\S", max_length=128)
    branch: str = Field(pattern=r"\S", max_length=80)
    lens_name: str = Field(pattern=r"\S", max_length=120)


class ProjectDecision(Model):
    source: MemorySource | None = None
    on: bool = True
    scope: str = Field(pattern=r"\S", max_length=2000)
    text: str = Field(pattern=r"\S", max_length=12000)
    version: ProjectMemoryVersion | None = None


class ProjectMemory(Model):
    auto: bool = False
    enabled: bool = False
    entries: list[ProjectDecision] = Field(default_factory=list, max_length=40)

    @model_validator(mode="after")
    def check_length(self):
        if sum(len(row.scope) + len(row.text) for row in self.entries) > 12000:
            raise ValueError("项目记忆的适用范围与决定共计不能超过 12000 字。")
        return self


class CandidateArchiveEntry(Model):
    id: str = Field(pattern=r"\S", max_length=128)
    name: str = Field(pattern=r"\S", max_length=120)
    description: str = Field(default="", max_length=4000)
    saved_at: str = Field(pattern=r"\S", max_length=64)
    lens: Lens
    plan: Optimization | None = None
    line: int | None = Field(default=None, ge=0)
    plan_issue: str | None = None
    context: EditContext | None = None
    source: dict | None = None


class SavedChat(Model):
    title: str = Field(pattern=r"\S", max_length=120)
    history: list[Exchange]


@app.post("/api/stage-projection")
def camera_projection(lens: Lens, detector: Detector):
    try:
        return stage_projection(lens, detector)
    except (ValueError, ArithmeticError, RuntimeError) as exc:
        raise HTTPException(422, str(exc)) from exc


class Project(Model):
    format: Literal["opticcopilot.project/1"]
    lens: Lens
    candidate: Lens | None
    history: list[Exchange]
    requirements: RequirementsRecord | None = None
    optimize: Optimization | None
    candidate_plan: Optimization | None = None
    candidate_context: EditContext | None = None
    candidate_line: int | None = Field(default=None, ge=0)
    candidate_plan_issue: str | None = None
    zoom: ZoomSettings | None = None
    tolerance: Tolerance | None
    analysis: Analysis
    lock_plan: bool = False
    line: int = Field(default=0, ge=0)
    project_memory: ProjectMemory = Field(default_factory=ProjectMemory)
    stage3d: dict | None = None
    candidate_archive: list[CandidateArchiveEntry] = Field(default_factory=list, max_length=30)
    saved_chats: list[SavedChat] = Field(default_factory=list)
    chat_title: str = Field(default="", max_length=120)


@app.post("/api/project")
def validate_project(project: Project):
    if project.line >= len(project.lens.wavelengths):
        raise HTTPException(422, "工作谱线超出工程波长范围。")
    if project.candidate_line is not None and (not project.candidate or project.candidate_line >= len(project.candidate.wavelengths)):
        raise HTTPException(422, "候选工作谱线超出候选波长范围。")
    if project.candidate_context is not None:
        if not project.candidate:
            raise HTTPException(422, "结构编辑方案缺少候选镜头。")
        try:
            validate_context(project.candidate, project.candidate_context.model_copy(update={"optimize": project.candidate_plan}))
        except (ValueError, ArithmeticError) as exc:
            raise HTTPException(422, str(exc)) from exc
    elif project.candidate_plan:
        if not project.candidate:
            raise HTTPException(422, "候选结构缺少对应镜头。")
        try:
            project.candidate_plan.check_variables(project.candidate)
            project.candidate_plan.limits.check_configurations(project.candidate)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    if len({entry.id for entry in project.candidate_archive}) != len(project.candidate_archive):
        raise HTTPException(422, "候选档案标识不能重复。")
    for entry in project.candidate_archive:
        if entry.line is not None and entry.line >= len(entry.lens.wavelengths):
            raise HTTPException(422, f"候选档案 {entry.name} 的工作谱线超出波长范围。")
        if entry.plan or entry.context:
            try:
                state = entry.context or EditContext()
                validate_context(entry.lens, state.model_copy(update={"optimize": entry.plan}))
            except (ValueError, ArithmeticError) as exc:
                raise HTTPException(422, f"候选档案 {entry.name}：{exc}") from exc
    return project


class WorkspacePackageRequest(Model):
    project: Project
    workspace: dict


@app.post("/api/project-package/export")
def export_project_package(package: Project | WorkspacePackageRequest):
    from .project_package import build_package

    project = package.project if isinstance(package, WorkspacePackageRequest) else package
    workspace = package.workspace if isinstance(package, WorkspacePackageRequest) else None
    try:
        raw = build_package(validate_project(project).model_dump(mode="json"), workspace)
        return Response(content=raw, media_type="application/zip")
    except (ValueError, OSError, ArithmeticError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/project-package/import")
def import_project_package(content: bytes = Body(media_type="application/octet-stream"),
                           restore: bool = False, expected_package: str | None = None,
                           expected_plan: str | None = None):
    from .project_package import inspect_package

    def validate(data):
        try:
            return validate_project(Project.model_validate(data))
        except HTTPException as exc:
            raise ValueError(str(exc.detail)) from exc

    try:
        return inspect_package(content, restore=restore, expected_package=expected_package,
                               expected_plan=expected_plan, validate=validate)
    except (ValueError, OSError, ArithmeticError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/surface-edit")
def surface_edit(body: SurfaceEdit):
    try:
        return edit_order(body)
    except (ValueError, ArithmeticError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/plan/{name}")
def validate_plan(name: Literal["optimize", "tolerance", "zoom_sweep"], body: Request):
    if body.lens is None:
        raise HTTPException(422, "缺少当前设计。")
    try:
        plan = TOOLS[name][0].model_validate(body.args)
        if name == "zoom_sweep":
            prepare_path(body.lens, plan)
        elif name == "optimize":
            plan.limits.check_configurations(body.lens)
            plan.check_variables(body.lens)
        else:
            tolerance_inputs(manufacturing_lens(body.lens), plan)
        return plan
    except (ValueError, ArithmeticError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/glass-catalog/import")
def upload_glass_catalog(filename: str, content: bytes = Body(media_type="application/octet-stream")):
    try:
        return import_agf(filename, content)
    except (ValueError, OSError, ArithmeticError) as exc:
        raise HTTPException(422, str(exc)) from exc


def _converted_project(report):
    if "candidate" in report:
        report["project"] = Project(
            format="opticcopilot.project/1", lens=report["candidate"], line=report["primary_line"],
            candidate=None, history=[], optimize=report.get("candidate_plan"), tolerance=None,
            analysis=Analysis(frequency=50, with_distortion=True),
        )
    return report


@app.post("/api/zmx/export")
def export_project(project: Project, unit: zmx.ZmxUnit = "MM", base_only: bool = False):
    """导出工程当前镜头、主波长和结构表，不包含待审候选。"""
    try:
        args = {"line": project.line, "unit": unit}
        if project.optimize:
            args["variables"] = project.optimize.variables
            args["operands"] = project.optimize.limits.operands
            if not base_only:
                args["configurations"] = project.optimize.limits.configurations
        return execute("zmx_export", args, project.lens)
    except (ValueError, ArithmeticError, RuntimeError, OSError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/zmx/files")
def import_selection(files: dict[str, str]):
    try:
        return _converted_project(convert_selection(files))
    except (ValueError, OSError, ArithmeticError, RuntimeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/zar")
def import_archive(extension: Literal["zar", "zip"], entry: str | None = None,
                   content: bytes = Body(media_type="application/octet-stream")):
    try:
        return _converted_project(convert_archive(content, extension, entry))
    except (ValueError, OSError, ArithmeticError, RuntimeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/zmx")
def import_zmx(content: bytes = Body(media_type="application/octet-stream"), filename: str = "ZMX"):
    try:
        return _converted_project(zmx.convert(content, Path(filename).stem[:120] or "ZMX"))
    except (ValueError, OSError, ArithmeticError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/exchange/{engine}")
def exchange(
    engine: Literal["os", "zemax"], extension: str,
    content: bytes = Body(media_type="application/octet-stream"),
    options: str | None = None,
):
    try:
        settings = NativeSettings.model_validate_json(options) if options else None
        if settings and engine != "zemax":
            raise ValueError("原生分析选项仅适用于 OpticStudio。")
        return evaluate_upload(content, extension, engine, settings)
    except ImportError as exc:
        raise HTTPException(503, f"缺少引擎依赖：{exc}") from exc
    except (ValueError, OSError, RuntimeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/start")
def start():
    return {
        "lens": Lens(name="未命名设计", fields=[0], wavelengths=[587.56], epd=10, surfaces=[
            dict(radius=None, gap=5, clear=5, n=1, stop=True),
            dict(radius=None, gap=10, clear=5, n=1),
        ]),
        "cases": [c["name"] for c in cases()],
        "model": os.getenv("OPTIC_MODEL") if os.getenv("OPTIC_LLM_URL") else None,
    }


@app.get("/api/examples/double-gauss")
def double_gauss():
    return Lens.model_validate_json((root / "double_gauss.json").read_text("utf8"))


@app.post("/api/validate")
def validate(lens: Lens):
    return lens


@app.post("/api/aperture-preview")
def preview_aperture(spec: AperturePreview):
    return aperture_map(spec.clear, spec.apertures)


@app.get("/api/tools")
def schemas(agent: bool = False):
    catalog = TOOLS | AGENT_TOOLS if agent else TOOLS
    return {
        k: {
            "description": v[1],
            "parameters": v[0].model_json_schema(),
            "requires_lens": k not in INDEPENDENT_TOOLS and k not in AGENT_TOOLS,
            "toolset": TOOL_TO_TOOLSET.get(k, "core"),
        }
        for k, v in catalog.items()
    }


@app.get("/api/toolsets")
def toolsets_info():
    return tools_catalog_metadata()


@app.get("/api/compute-pool")
def compute_pool_info():
    return compute_pool.get_pool().stats()


@app.get("/api/source/{key}")
def source(key: str):
    try:
        return load_source(key)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/engine/settings")
def get_engine_settings():
    settings = zos_runner.load_engine_settings()
    return {"settings": settings, "environment": zos_runner.environment(settings["zemax_dir"])}


@app.post("/api/engine/settings")
def update_engine_settings(body: EngineSettingsUpdate):
    try:
        payload = body.model_dump(exclude_none=True)
        settings = zos_runner.save_engine_settings(payload)
        return {"settings": settings, "environment": zos_runner.environment(settings["zemax_dir"])}
    except (ValueError, OSError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/engine/test-zemax")
def test_zemax_connection(body: ZemaxTestRequest):
    try:
        instance = body.zos_instance if body.zos_mode == "extension" else None
        with _zemax_lock, zos_runner.connection(
            body.zos_mode, instance, opticstudio_directory=body.zemax_dir
        ) as (_, info):
            return info
    except (ValueError, RuntimeError, OSError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/tool/{name}")
def tool(name: str, body: Request):
    if name not in TOOLS:
        raise HTTPException(404, "没有该工具。")
    try:
        if body.engine != "native" and body.lens is not None:
            return zos_engine.run_with_engine(
                name, body.args, body.lens, detail=True, engine=body.engine, engine_options=body.engine_options,
                native_executor=lambda: execute(name, body.args, body.lens, detail=True),
            )
        return execute(name, body.args, body.lens, detail=True)
    except (ValueError, ArithmeticError, RuntimeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/agent/attachment")
def agent_attachment(filename: str, visual: bool = False, content: bytes = Body(media_type="application/octet-stream")):
    from zipfile import BadZipFile

    try:
        from PIL.Image import DecompressionBombError
        try:
            return parse_attachment(filename, content, visual)
        except (OSError, ValueError, RuntimeError, KeyError, BadZipFile, SyntaxError, DecompressionBombError) as exc:
            raise HTTPException(422, f"无法读取 {filename}。{exc}") from exc
    except ImportError as exc:
        raise HTTPException(503, f"附件解析依赖未安装，请更新工作台依赖。缺少 {exc.name}") from exc


@app.post("/api/agent/probe")
def probe_agent_model(body: AssistantSettings, x_model_key: str | None = Header(None)):
    import httpx

    try:
        return probe_model(body, x_model_key)
    except httpx.RequestError as exc:
        raise HTTPException(502, "无法连接模型服务或探测超时，已保留原设置。") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/agent/mcp")
def mcp_servers():
    from importlib.util import find_spec

    try:
        return {"installed": find_spec("mcp") is not None,
                "servers": [{"name": name, "transport": item.transport} for name, item in agent_mcp.servers().items()]}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/agent/mcp/discover")
def discover_mcp(server: str = Body(embed=True, min_length=1)):
    try:
        with agent_mcp.connections({server: None}) as (tools, notices):
            if notices:
                raise ValueError(" ".join(notices))
            return [{"id": key, "name": tool.name, "description": tool.definition["description"],
                     "parameters": tool.definition["parameters"]} for key, tool in tools.items()]
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/agent/context")
def agent_context(body: Task):
    """Preview the same prompt and initial permissions as the background agent."""
    options = body.settings or AssistantSettings()
    try:
        system, context, functions = prepare_agent(
            body.lens, options, line=body.line, plan=body.plan, working_plan=body.working_plan,
            zoom=None if body.plan_issue else body.zoom, requirements=body.requirements, interactive=True,
        )
        with agent_mcp.connections(agent_mcp.selection(options, body.plan)) as (external, notices):
            agent_mcp.register(functions, external)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    cached = cached_history(body.history, options)
    reused = cached.folded_answers if cached else 0
    history = history_messages(body.history, options, reused, cached.text if cached else "")
    initial_packs = default_active_toolsets(
        lens=body.lens, plan=body.plan, working_plan=body.working_plan,
        zoom=None if body.plan_issue else body.zoom, requirements=body.requirements,
    )
    system = compose_prompt(system, functions, initial_packs, body.lens, options.progressive_tools)
    if body.plan_issue:
        context += "\n" + body.plan_issue
    active = available_tools(
        functions, body.lens, active_toolsets=initial_packs, progressive=options.progressive_tools,
    )
    tools = list(active.values())
    messages = [{"role": "system", "content": system}, *history, user_message(body.task + "\n" + context, body.attachments)]
    usage = window_usage(options, messages, tools)
    usage["reused_answers"] = reused
    folded = reused
    if usage["should_compact"]:
        budget = retention_budget(usage, body.history, history_start(body.history, options)+reused)
        folded = max(reused, answer_cut(body.history, options, budget))
    if folded > reused:
        history = history_messages(body.history, options, folded)
    for msg in history:
        if isinstance(msg["content"], list):
            msg["content"] = "\n".join(part.get("text", "[图片]") for part in msg["content"])
    return {
        "system": system, "context": context, "context_usage": usage, "history": history,
        "folded_answers": folded, "active_toolsets": sorted(initial_packs),
        "progressive_tools": options.progressive_tools,
        "tools": [v["function"] for v in tools],
        "total_permitted_tools": len(available_tools(functions, body.lens)),
        "mcp_notices": notices,
    }


@app.get("/api/terminal")
def terminal_info():
    return terminal.configuration()


@app.websocket("/api/terminal/session")
async def terminal_socket(socket: WebSocket):
    """一个连接持有一个手动终端，凭据只在首帧传递。"""
    await socket.accept()
    try:
        hello = await socket.receive_json()
        config = terminal.configuration()
        if not config or not isinstance(hello, dict) or not terminal.authorized(hello.pop("key", "")):
            await socket.close(4403, "终端未启用或令牌无效")
            return
        size = terminal_session.Size.model_validate(hello)
        shell = await asyncio.to_thread(terminal_session.Shell, config, size)
    except WebSocketDisconnect:
        return
    except (ImportError, OSError, ValueError, RuntimeError):
        await socket.close(1011, "无法启动交互终端，请检查工作目录、Shell 和项目依赖")
        return

    rendered = asyncio.Event()
    inputs = asyncio.Queue()

    async def output():
        try:
            while True:
                text = await asyncio.to_thread(shell.read)
                if text:
                    # 等待 xterm 消费本块，避免持续输出在浏览器中无限排队。
                    rendered.clear()
                    await socket.send_json({"output": text})
                    await rendered.wait()
        except EOFError:
            await socket.send_json({"exited": True, "exit_code": await asyncio.to_thread(shell.exit_code)})

    async def write_input():
        # 大段粘贴可能等待读取回显，接收协程仍需处理绘制确认和退出。
        while True:
            await asyncio.to_thread(shell.write, await inputs.get())

    async def keyboard():
        while True:
            msg = await socket.receive_json()
            if not isinstance(msg, dict):
                raise ValueError("终端消息必须为对象。")
            if msg.get("rendered"):
                rendered.set()
            elif isinstance(msg.get("input"), str):
                inputs.put_nowait(msg["input"])
            elif "resize" in msg:
                size = terminal_session.Size.model_validate(msg["resize"])
                shell.proc.setwinsize(size.rows, size.cols)
            elif msg.get("close"):
                return

    tasks = []
    try:
        await socket.send_json({"pid": shell.proc.pid})
        tasks = [asyncio.create_task(fn()) for fn in (output, keyboard, write_input)]
        finished, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in finished:
            task.result()
    except WebSocketDisconnect:
        return
    except (ValueError, EOFError, OSError, RuntimeError, shell.driver_error):
        await socket.close(1011, "终端通信中断")
        return
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.to_thread(shell.close)
        await asyncio.gather(*tasks, return_exceptions=True)
    await socket.close()


@app.post("/api/terminal")
def start_terminal(body: terminal.Command, x_terminal_key: str = Header("")):
    if not terminal.authorized(x_terminal_key):
        raise HTTPException(403, "终端令牌无效。")
    try:
        return jobs.submit(lambda: terminal.run(body), interactive=True)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/jobs/{key}/mcp")
def decide_mcp(key: str, ticket: str = Body(min_length=1), allow: bool = Body()):
    try:
        jobs.respond(key, "mcp_approval", ticket, allow)
        return {"approved": allow}
    except KeyError as exc:
        raise HTTPException(404, "任务已过期。") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/jobs/{key}/terminal")
def decide_terminal(key: str, ticket: str = Body(), allow: bool = Body(), x_terminal_key: str = Header("")):
    if allow and not terminal.authorized(x_terminal_key):
        raise HTTPException(403, "终端令牌无效。命令尚未执行。")
    try:
        jobs.decide_terminal(key, ticket, allow)
        return {"approved": allow}
    except KeyError as exc:
        raise HTTPException(404, "任务已过期。") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/agent")
def agent(body: Task, x_model_key: str | None = Header(None), x_subagent_key: str | None = Header(None)):
    import httpx

    try:
        return run_agent(body.lens, body.task, line=body.line, history=body.history, plan=body.plan, working_plan=body.working_plan, plan_issue=body.plan_issue, zoom=body.zoom, tolerance=body.tolerance,
                settings=body.settings, api_key=x_model_key, subagent_api_key=x_subagent_key, requirements=body.requirements, attachments=body.attachments)
    except httpx.HTTPError as exc:
        raise HTTPException(502, str(exc)) from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(422, str(exc)) from exc


class MemoryRequest(Model):
    turns: list[list[str]]
    settings: AssistantSettings


@app.post("/api/agent/memory")
def memory_from_history(body: MemoryRequest, x_model_key: str | None = Header(None)):
    import httpx

    try:
        return collect_memories(body.turns, body.settings, x_model_key)
    except httpx.HTTPError as exc:
        raise HTTPException(502, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/requirements/extract")
def requirements_extract(body: Task, x_model_key: str | None = Header(None)):
    import httpx

    try:
        return extract_requirements(body.task, history=body.history, attachments=body.attachments,
                                    settings=body.settings, api_key=x_model_key)
    except httpx.HTTPError as exc:
        raise HTTPException(502, str(exc)) from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(422, str(exc)) from exc


def submit_agent(body, api_key, *, subagent_api_key=None, key=None, state=None):
    def calculate():
        result = run_agent(
            body.lens, body.task, line=body.line, history=body.history, attachments=body.attachments, plan=body.plan,
            working_plan=body.working_plan, plan_issue=body.plan_issue, zoom=body.zoom, tolerance=body.tolerance, settings=body.settings,
            api_key=api_key, subagent_api_key=subagent_api_key, requirements=body.requirements, interactive=True, resume=state,
        )
        if isinstance(result, jobs.Checkpoint):
            result.state["source"] = body.model_dump(mode="json", exclude={"settings"})
        return result

    return jobs.submit(calculate, steerable=True, resume_key=key)


@app.post("/api/jobs/{key}/pause")
def pause_agent(key: str):
    try:
        jobs.request_pause(key)
        return {"accepted": True}
    except KeyError as exc:
        raise HTTPException(404, "任务已过期。") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


def read_checkpoint(key):
    try:
        return checkpoints.read(key)
    except KeyError as exc:
        raise HTTPException(404, "断点不存在，可能已恢复或删除。") from exc
    except (OSError, ValueError) as exc:
        raise HTTPException(422, "无法读取断点文件。") from exc


@app.get("/api/checkpoints/{key}")
def preview_checkpoint(key: str, response: Response):
    state = read_checkpoint(key)
    response.headers["Cache-Control"] = "no-store"
    return {
        "source": state["source"], "model": state["target"]["model"], "mode": state["target"]["mode"],
        "used": state["used"], "revision": state["revision"],
        "steps": state["steps"], "guidance": state["guidance"], "clarifications": state["clarifications"],
        "actions": state["actions"], "candidate": state["current"], "candidate_plan": state["candidate_plan"],
        "line": state["line"], "requires_key": state["target"]["requires_key"],
        "remaining": [c["function"]["name"] for c in state["pending"]],
        "active_toolsets": state.get("active_toolsets", []),
        "budget_usage": state.get("budget_usage"),
    }


@app.post("/api/checkpoints/{key}/resume")
def resume_agent(key: str, body: Task, x_model_key: str | None = Header(None), x_subagent_key: str | None = Header(None)):
    state = read_checkpoint(key)
    try:
        # 旧断点的会话尚无可复用摘要。
        state["source"].setdefault("attachments", [])
        for turn in state["source"]["history"]:
            turn.setdefault("attachments", [])
            turn.setdefault("history_summary", None)
        if body.model_dump(mode="json", exclude={"settings"}) != state["source"]:
            raise ValueError("当前镜头、方案、需求或会话已变化，请在新标签中按原输入继续。")
        target = model_target(body.settings or AssistantSettings(), x_model_key)
        if state["target"]["requires_key"] and not target["requires_key"]:
            raise ValueError("原模型使用密钥，请先在模型设置中重新填写，或恢复服务端密钥配置。")
        if any(target[field] != state["target"][field] for field in ("model", "mode", "endpoint_id")):
            raise ValueError("请切回暂停前的模型、服务地址和规划或设计模式。")
        # 在取走断点前解析工作副本，缺少材料库等问题可修复后继续。
        if state["revision"]:
            state["current"] = Lens.model_validate(state["current"])
        if state["candidate_plan"]:
            state["candidate_plan"] = Optimization.model_validate(state["candidate_plan"])
        return submit_agent(body, x_model_key, subagent_api_key=x_subagent_key, key=key, state=state)
    except KeyError as exc:
        raise HTTPException(404, "断点已恢复或删除。") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.delete("/api/checkpoints/{key}")
def delete_checkpoint(key: str):
    try:
        checkpoints.discard(key)
        return {"deleted": True}
    except KeyError as exc:
        raise HTTPException(404, "断点不存在，可能已恢复或删除。") from exc


@app.post("/api/jobs/{name}")
def start_job(name: Literal["analyze", "aberrations", "diffraction", "wavefront", "field_survey", "footprint", "single_ray", "polarization_ray", "polarization_pupil_map", "polarization_transmission", "image_simulation", "fiber_coupling", "element_drawing", "sag_table", "export_dxf",
                            "merit_wizard", "diagnose", "reverse_elements", "candidate_study", "asphere_study", "optimize", "tolerance", "scan", "zoom_sweep", "sensitivity", "inverse_sensitivity", "tolerance_wizard", "merit", "tolerance_replay", "spot_matrix", "standard_spot",
                            "through_focus", "zernike", "full_field", "wave_optics", "substitute", "scale_lens", "split_element", "merge_element", "insert_element", "edit_surface_ops", "engineering", "professional_report", "version_compare", "agent", "requirements"], body: Request | Task,
              x_model_key: str | None = Header(None), x_subagent_key: str | None = Header(None)):
    try:
        if name == "agent" and isinstance(body, Task):
            return submit_agent(body, x_model_key, subagent_api_key=x_subagent_key)
        if name == "requirements" and isinstance(body, Task):
            return jobs.submit(lambda: extract_requirements(
                body.task, history=body.history, attachments=body.attachments, settings=body.settings, api_key=x_model_key
            ), interactive=True)
        if name != "agent" and isinstance(body, Request) and body.lens is not None:
            if body.engine != "native":
                return jobs.submit(
                    lambda: zos_engine.run_with_engine(
                        name, body.args, body.lens, detail=True, engine=body.engine, engine_options=body.engine_options,
                        native_executor=lambda: compute_pool.run_tool(name, body.args, body.lens, detail=True),
                    ),
                    parallel=False,
                    preview_tool="optimize" if name == "optimize" else None,
                )
            return jobs.submit(lambda: compute_pool.run_tool(name, body.args, body.lens, detail=True),
                               parallel=True, preview_tool="optimize" if name == "optimize" else None)
        raise ValueError("任务类型与请求不符或缺少镜头数据。")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/jobs/{key}/answer")
def answer_agent(key: str, ticket: str = Body(min_length=1),
                 message: str = Body(min_length=1, max_length=2000, pattern=r"\S")):
    try:
        jobs.respond(key, "question", ticket, message.strip())
        return {"accepted": True}
    except KeyError as exc:
        raise HTTPException(404, "任务已过期。") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/jobs/{key}/guide")
def guide_agent(key: str, message: str = Body(embed=True, min_length=1, max_length=2000, pattern=r"\S")):
    try:
        return jobs.guide(key, message.strip())
    except KeyError as exc:
        raise HTTPException(404, "任务已过期。") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/api/jobs/{key}")
def job_status(key: str):
    try:
        return jobs.inspect(key)
    except KeyError as exc:
        raise HTTPException(404, "任务已过期或服务已重启。") from exc


@app.delete("/api/jobs/{key}")
def cancel_job(key: str):
    try:
        return jobs.inspect(key, cancel=True)
    except KeyError as exc:
        raise HTTPException(404, "任务不存在。") from exc


app.mount("/", StaticFiles(directory=root / "static", html=True))


def main():
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8765)


if __name__ == "__main__":
    main()
