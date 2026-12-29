"""澄光的外部 MCP 工具。连接配置只来自工作台主机，网页只传已选的服务和工具标识。"""

import base64
import json
import logging
import os
import re
from concurrent.futures import CancelledError, wait
from contextlib import AsyncExitStack, ExitStack, asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import anyio
import httpx
from anyio.from_thread import start_blocking_portal
from pydantic import Field, ValidationError

from . import jobs
from .model import Model


class Server(Model):
    type: Literal["stdio", "http", "streamable-http"] | None = None
    command: str = ""
    args: list[str] = Field(default_factory=list)
    cwd: str | None = None
    env: dict[str, str] = Field(default_factory=dict)
    url: str = ""
    headers: dict[str, str] = Field(default_factory=dict)

    @property
    def transport(self):
        return "Streamable HTTP" if self.url else "stdio"


def servers():
    configured = os.getenv("OPTICCOPILOT_MCP_CONFIG")
    path = Path(configured).expanduser() if configured else Path.home() / ".opticcopilot" / "mcp.json"
    if not configured and not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))["mcpServers"]
        if not isinstance(raw, dict):
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError("无法读取 MCP 配置，请检查 mcp.json 中的 mcpServers 对象。") from exc
    result = {}
    for name, item in raw.items():
        try:
            entry = Server.model_validate(item)
            if not name.strip() or bool(entry.url) == bool(entry.command):
                raise ValueError
            if entry.url:
                address = urlsplit(entry.url)
                if address.scheme not in ("http", "https") or not address.hostname or address.username:
                    raise ValueError
                if entry.args or entry.cwd or entry.env or entry.type == "stdio":
                    raise ValueError
            elif entry.headers or entry.type not in (None, "stdio"):
                raise ValueError
        except ValueError as exc:
            raise ValueError(f"MCP 服务「{name}」配置有误，请按 stdio 或 Streamable HTTP 格式填写。") from exc
        result[name] = entry
    return result


def _resolve(values):
    def replace(match):
        name = match[1]
        if name not in os.environ:
            raise ValueError(f"MCP 配置引用了未设置的环境变量 {name}。")
        return os.environ[name]

    return {key: re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", replace, value) for key, value in values.items()}


@asynccontextmanager
async def _connect(server):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from mcp.client.streamable_http import streamable_http_client

    async with AsyncExitStack() as stack:
        if server.url:
            client = await stack.enter_async_context(httpx.AsyncClient(
                headers=_resolve(server.headers), timeout=httpx.Timeout(15, read=120), trust_env=False,
            ))
            channel = streamable_http_client(server.url, http_client=client)
        else:
            channel = stdio_client(StdioServerParameters(
                command=server.command, args=server.args, cwd=server.cwd, env=_resolve(server.env),
            ))
        streams = await stack.enter_async_context(channel)
        session = await stack.enter_async_context(ClientSession(
            streams[0], streams[1], read_timeout_seconds=timedelta(seconds=120),
        ))
        yield session


async def _list_tools(session):
    from mcp.types import PaginatedRequestParams

    with anyio.fail_after(30):
        await session.initialize()
        tools, seen = [], set()
        page = await session.list_tools()
        while True:
            tools.extend(page.tools)
            cursor = page.nextCursor
            if not cursor:
                return tools
            if cursor in seen:
                raise ValueError("工具目录返回了重复的分页标记。")
            seen.add(cursor)
            page = await session.list_tools(params=PaginatedRequestParams(cursor=cursor))


def _invoke(portal, function, *args):
    """同步任务等待 SDK 时仍可响应工作台的停止请求。"""
    from mcp.shared.exceptions import McpError

    jobs.check_cancelled()
    future = portal.start_task_soon(function, *args)
    try:
        while not future.done():
            wait([future], timeout=0.25)
            jobs.check_cancelled()
        return future.result()
    except CancelledError as exc:
        jobs.check_cancelled()
        raise ValueError("MCP 会话已中断，请核对服务端执行状态。") from exc
    except (McpError, RuntimeError, ValidationError, httpx.HTTPError, httpx.InvalidURL, anyio.BrokenResourceError,
            anyio.ClosedResourceError, anyio.EndOfStream, OSError, ExceptionGroup) as exc:
        # 传输异常可能含 URL、认证信息或进程参数。
        raise ValueError(f"MCP 通信或协议错误（{type(exc).__name__}），请检查服务端记录。") from exc
    finally:
        if not future.done():
            future.cancel()


@dataclass
class ExternalTool:
    server: str
    transport: str
    name: str
    definition: dict
    portal: object
    session: object

    def call(self, arguments):
        jobs.ask_mcp(dict(server=self.server, transport=self.transport, tool=self.name, arguments=arguments))
        jobs.progress(f"MCP · {self.server} / {self.name}", 0)
        result = _invoke(self.portal, self.session.call_tool, self.name, arguments)
        # 外部字段不得成为本地 candidate、adopted 或评价结果。
        content, files = [], []
        for block in result.content:
            if block.type == "text":
                content.append({"type": "text", "text": block.text})
            elif block.type == "resource" and hasattr(block.resource, "text"):
                content.append({"type": "resource", "uri": str(block.resource.uri), "text": block.resource.text})
            elif block.type == "resource_link":
                content.append({"type": "resource_link", "uri": str(block.uri), "name": block.name})
            else:
                embedded = block.type == "resource"
                mime = block.resource.mimeType if embedded else block.mimeType
                encoded = block.resource.blob if embedded else block.data
                raw = base64.b64decode(encoded, validate=True)
                meta = dict(type=block.type, mime=mime, number=len(files)+1, bytes=len(raw),
                            sha256=sha256(raw).hexdigest())
                files.append(dict(meta, data=encoded))
                content.append(dict(meta, notice="二进制原件留在工作台工具卡，本次仅传递文件信息。"))
        data = dict(server=self.server, tool=self.name, content=content,
                    structuredContent=result.structuredContent, isError=result.isError)
        output = {"mcp": data}
        if result.isError:
            output["error"] = f"MCP 服务「{self.server}」报告 {self.name} 执行失败，原因见返回内容。"
        return output, files


def _catalog(stack, portal, name, server):
    session = stack.enter_context(portal.wrap_async_context_manager(_connect(server)))
    tools = _invoke(portal, _list_tools, session)
    result = {}
    for tool in tools:
        # 模型函数名限制在 64 字符内。更换服务目标或工具定义后，原授权不再匹配。
        schema = {"name": tool.name, "description": tool.description or "", "parameters": tool.inputSchema}
        identity = json.dumps([name, server.model_dump(), schema], sort_keys=True, ensure_ascii=False)
        suffix = sha256(identity.encode()).hexdigest()[:16]
        label = re.sub(r"[^a-zA-Z0-9_-]+", "_", name + "_" + tool.name)[:42]
        alias = f"mcp_{label}_{suffix}"
        schema.update(name=alias, description=f"外部 MCP · {name} / {tool.name} · {schema['description']}")
        result[alias] = ExternalTool(name, server.transport, tool.name, schema, portal, session)
    return result


@contextmanager
def connections(selection):
    """每项任务复用自身的 SDK 会话，结束、暂停、取消时一起释放。None 只用于设置页发现。"""
    if not selection:
        yield {}, []
        return
    active, notices = {}, []
    try:
        configured = servers()
    except ValueError as exc:
        yield {}, [str(exc)]
        return
    with start_blocking_portal() as portal:
        stack = ExitStack()
        try:
            for name, allowed in selection.items():
                if name not in configured:
                    notices.append(f"MCP 服务「{name}」未配置。")
                    continue
                jobs.progress(f"读取 MCP 工具 · {name}", 0)
                try:
                    catalog = _catalog(stack, portal, name, configured[name])
                except ImportError:
                    notices.append("缺少 MCP 客户端依赖，请安装项目的 [mcp] 扩展。")
                    break
                except (OSError, httpx.HTTPError, httpx.InvalidURL, ValidationError, ExceptionGroup) as exc:
                    notices.append(f"MCP 服务「{name}」连接失败（{type(exc).__name__}）。")
                    continue
                except ValueError as exc:
                    notices.append(f"MCP 服务「{name}」不可用。{exc}")
                    continue
                if allowed is not None and set(allowed) - catalog.keys():
                    notices.append(f"MCP 服务「{name}」部分工具已变更或移除，请重新发现并授权。")
                active.update((key, tool) for key, tool in catalog.items() if allowed is None or key in allowed)
            yield active, notices
        finally:
            # 不把光学任务自身的异常传入 SDK 的异步任务组。
            try:
                stack.close()
            except (ExceptionGroup, OSError, httpx.HTTPError, CancelledError) as exc:
                logging.getLogger(__name__).warning("MCP 断开时发生 %s，已收到的结果保留。", type(exc).__name__)


def selection(options, plan, checkpoint=None):
    if not options or options.mode != "design" or plan:
        return {}
    selected = {}
    for name, names in options.mcp_tools.items():
        allowed = set(names) - options.disabled_tools
        if checkpoint:
            allowed.intersection_update(checkpoint["tools"])
        if allowed:
            selected[name] = allowed
    return selected


def register(functions, external):
    for alias, tool in external.items():
        functions[alias] = {"type": "function", "function": tool.definition}
