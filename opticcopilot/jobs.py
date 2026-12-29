"""单机工作台长计算。每个任务独立持有请求，串行使用数值引擎。"""

from concurrent.futures import CancelledError, ThreadPoolExecutor
from contextlib import nullcontext
from contextvars import ContextVar
from dataclasses import dataclass
from secrets import token_urlsafe
from threading import Event, Lock
from time import monotonic

import httpx

from . import checkpoints

_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="optical")
_interactive = ThreadPoolExecutor(max_workers=4, thread_name_prefix="interactive")
engine_lock = Lock()
_jobs = {}
_lock = Lock()
_current = ContextVar("optical_job", default=None)


def check_cancelled():
    job = _current.get()
    if job is not None and job["stop"].is_set():
        raise CancelledError


def publish(**changes):
    """Replace the visible live state. Never publish provider credentials or reasoning."""
    job = _current.get()
    if job is not None:
        with _lock:
            job.update(changes)


def preview_lens(lens, stage, *, report=None, start=None, plan=None, values=None,
                 evaluation=None, revision=None):
    """Publish a read-only LDE snapshot. Keep only the latest geometry and bounded metrics."""
    job = _current.get()
    if job is None or "pending" not in job or not job.get("active_tool"):
        return
    check_cancelled()
    point = {"stage": stage, "tool": job["active_tool"], "start": start,
             "evaluation": evaluation, "revision": revision}
    if plan is not None:
        labels = [f"S{v.surface}.{v.parameter}" for v in plan.variables]
        labels.extend(f"{c.name} ΔS{o.surface}.{o.parameter}" for c, o in plan.local_variables)
        point.update(method=plan.method, starts=plan.starts, variables=len(labels),
                     parameters={label: float(value) for label, value in zip(labels[:4], values[:4], strict=True)})
    if report is not None:
        point.update(merit=report["merit"], rms_um=report["weighted_rms_um"],
                     violations=len(report["violations"]))
    frame = dict(point, seq=job.get("preview_seq", 0) + 1,
                 lens=lens.model_dump(mode="json", include={"name", "surfaces", "object_distance_mm"}))
    with _lock:
        job.update(lens_preview=frame, preview_seq=frame["seq"])
        if plan is not None:
            job["trials"] = [*job.get("trials", [])[-47:], point]


def finish_preview(current, revision, adopted, data):
    job = _current.get()
    if job is None or "pending" not in job:
        return {}
    trials = job.get("trials", [])
    if current is not None and (adopted or trials):
        report = data.get("after") if job["active_tool"] == "optimize" else None
        preview_lens(current, "工作副本" if adopted else "保留原版本", revision=revision, report=report)
    elif job["active_tool"] in ("zos_lde", "zos_compare", "zos_optimize"):
        # A native readback must never become the agent's working revision.
        if revision and current is not None:
            preview_lens(current, "工作副本", revision=revision)
        else:
            publish(lens_preview=None)
    elif trials:
        publish(lens_preview=None)
    return {"trials": trials} if trials else {}


class PauseRequested(Exception):
    """当前工具尚未执行，恢复时需要新的提问或授权。"""


def request_pause(key):
    with _lock:
        job = _jobs[key]
        if job["state"] not in ("queued", "running") or not job.get("accepting"):
            raise ValueError("任务已结束、正在暂停或正在生成最后答复。")
        job.update(pause_requested=True, accepting=False)
        if "decision" in job:
            job["decision"].set()


def pause_requested():
    job = _current.get()
    return job is not None and job.get("pause_requested", False)


def _wait_for_reply(kind, payload, seconds):
    """Wait outside the optical engine lock. A ticket belongs to exactly one prompt."""
    job = _current.get()
    if not job or "pending" not in job:
        raise ValueError("此操作需要工作台后台对话。")
    ready = Event()
    stage = {"approval": "等待确认终端命令", "mcp_approval": "等待确认 MCP 调用", "question": "等待回答"}
    progress(stage[kind], 0)
    with _lock:
        check_cancelled()
        if pause_requested():
            raise PauseRequested
        if job["pending"]:
            raise ValueError("收到追加要求，请重新核对。")
        job[kind] = dict(payload, ticket=token_urlsafe(16))
        job["decision"] = ready
    try:
        ready.wait(seconds)
        check_cancelled()
    finally:
        with _lock:
            job.pop(kind)
            job.pop("decision")
            answer = job.pop("decision_value", None)
    if answer is None and pause_requested():
        raise PauseRequested
    return answer


def ask_terminal(command):
    if not _wait_for_reply("approval", command, 120):
        raise ValueError("命令未执行。用户拒绝、追加了要求或确认已超时。请勿自动重试。")


def ask_mcp(call):
    if not _wait_for_reply("mcp_approval", call, 120):
        raise ValueError("未调用外部 MCP。用户拒绝、追加了要求或确认已超时。请勿自动重试。")
    if pause_requested():
        raise PauseRequested


def ask_user(question):
    return _wait_for_reply("question", question, 600)


def respond(key, kind, ticket, value):
    with _lock:
        job = _jobs[key]
        if (job.get(kind, {}).get("ticket") != ticket or job["decision"].is_set()
                or job["state"] != "running"):
            raise ValueError("这条请求已处理或已过期。")
        job["decision_value"] = value
        job["decision"].set()


def decide_terminal(key, ticket, allow):
    respond(key, "approval", ticket, allow)


def progress(stage, count, total=None):
    job = _current.get()
    if job is None:  # 同步 HTTP 或 MCP
        return
    if job["stop"].is_set():
        raise CancelledError
    with _lock:
        job["progress"] = {"stage": stage, "count": count, "total": total}


@dataclass
class Checkpoint:
    state: dict
    partial: dict


def _run(key, job, calculate, interactive):
    token = _current.set(job)
    with _lock:
        job["state"] = "running"
    try:
        progress("准备计算", 0)
        with nullcontext() if interactive else engine_lock:
            check_cancelled()
            result = calculate()
        if isinstance(result, Checkpoint):
            check_cancelled()
            progress("保存断点", 0)
            try:
                checkpoints.save(key, result.state)
            except (OSError, TypeError, ValueError) as exc:
                result.partial["answer"] += f"（{type(exc).__name__}）"
                update = {"state": "done", "result": result.partial}
            else:
                update = {"state": "paused", "pause_requested": False, "active_tool": None, "progress": None}
        else:
            update = {"state": "done", "result": result}
    except CancelledError:
        update = {"state": "cancelled"}
    except (ValueError, ArithmeticError, RuntimeError, httpx.HTTPError, ImportError) as exc:
        update = {"state": "failed", "error": str(exc)[:1600]}
    finally:
        _current.reset(token)
    with _lock:
        if job["stop"].is_set():
            if update["state"] == "paused":
                checkpoints.path(key).unlink(missing_ok=True)
            update = {"state": "cancelled"}
        job.pop("lens_preview", None)
        job.pop("trials", None)
        job.update(update, finished=monotonic())


def _finish(job, future):
    if future.cancelled() or future.exception() is not None:
        with _lock:
            if future.cancelled():
                job.update(state="cancelled", finished=monotonic())
            else:
                job.update(state="failed", error=f"计算中断：{type(future.exception()).__name__}",
                           finished=monotonic())


def guide(key, message):
    with _lock:
        job = _jobs[key]
        if job["state"] not in ("queued", "running") or not job.get("accepting"):
            raise ValueError("该任务已结束或不接受追加要求，请另发一轮。")
        job["pending"].append(message)
        if "decision" in job and ("approval" in job or "mcp_approval" in job or not job["decision"].is_set()):
            job.pop("decision_value", None)
            job["decision"].set()
        return {"queued": len(job["pending"])}


def take_guidance(*, final=False, answering=False):
    """模型请求和工具批次之间接收要求，结束答复与停止接收须在同一把锁下。"""
    job = _current.get()
    if job is None or "pending" not in job:
        return []
    with _lock:
        messages, job["pending"] = job["pending"], []
        if final or (answering and not messages):
            job["accepting"] = False
        return messages


def submit(calculate, *, steerable=False, interactive=False, resume_key=None):
    key = token_urlsafe(24)
    job = {"state": "queued", "stop": Event(), "progress": None}
    if steerable:
        job.update(accepting=True, pending=[])
    with _lock:
        for old, entry in list(_jobs.items()):
            if "finished" in entry and monotonic() - entry["finished"] > 1800:
                del _jobs[old]
        if sum("finished" not in j for j in _jobs.values()) >= 8:
            raise ValueError("任务队列已满，请等待当前计算结束。")
        if resume_key is not None:
            # 校验与队列容量检查通过后，只有成功取走断点的请求可以入队。
            checkpoints.discard(resume_key)
            _jobs.pop(resume_key, None)
        if len(_jobs) >= 32:
            oldest = min((k for k in _jobs if "finished" in _jobs[k]),
                         key=lambda k: _jobs[k]["finished"])
            del _jobs[oldest]
        _jobs[key] = job
    interactive = interactive or steerable
    pool = _interactive if interactive else _pool
    future = pool.submit(_run, key, job, calculate, interactive)
    future.add_done_callback(lambda f: _finish(job, f))
    return {"id": key}


def inspect(key, cancel=False):
    with _lock:
        job = _jobs.get(key)
        if job is None or job["state"] == "paused":
            if not cancel and checkpoints.path(key).is_file():
                return {"state": "paused", "accepting": False}
            raise KeyError(key)
        if cancel and "finished" not in job:
            job["stop"].set()
            job["state"] = "cancelling"
            if "decision" in job:
                job["decision"].set()
        return {k: v for k, v in job.items() if k not in ("stop", "finished", "pending", "decision", "decision_value")}
