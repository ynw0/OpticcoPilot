"""单机工作台长计算。每个任务独立持有请求，串行使用数值引擎。"""

from concurrent.futures import CancelledError, ThreadPoolExecutor
from contextvars import ContextVar
from secrets import token_urlsafe
from threading import Event, Lock
from time import monotonic

import httpx

_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="optical")
_jobs = {}
_lock = Lock()
_current = ContextVar("optical_job", default=None)


def progress(stage, count, total=None):
    job = _current.get()
    if job is None:  # 同步 HTTP 或 MCP
        return
    if job["stop"].is_set():
        raise CancelledError
    with _lock:
        job["progress"] = {"stage": stage, "count": count, "total": total}


def _run(job, calculate):
    token = _current.set(job)
    with _lock:
        job["state"] = "running"
    try:
        progress("准备计算", 0)
        result = calculate()
        update = {"state": "done", "result": result}
    except CancelledError:
        update = {"state": "cancelled"}
    except (ValueError, ArithmeticError, RuntimeError, httpx.HTTPError, ImportError) as exc:
        update = {"state": "failed", "error": str(exc)[:1600]}
    finally:
        _current.reset(token)
    with _lock:
        if job["stop"].is_set():
            update = {"state": "cancelled"}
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


def submit(calculate, *, steerable=False):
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
        if len(_jobs) >= 32:
            oldest = min((k for k in _jobs if "finished" in _jobs[k]),
                         key=lambda k: _jobs[k]["finished"])
            del _jobs[oldest]
        _jobs[key] = job
    future = _pool.submit(_run, job, calculate)
    future.add_done_callback(lambda f: _finish(job, f))
    return {"id": key}


def inspect(key, cancel=False):
    with _lock:
        job = _jobs.get(key)
        if job is None:
            raise KeyError(key)
        if cancel and "finished" not in job:
            job["stop"].set()
            job["state"] = "cancelling"
        return {k: v for k, v in job.items() if k not in ("stop", "finished", "pending")}
