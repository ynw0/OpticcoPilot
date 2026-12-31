"""进程隔离的光学数值计算池。

Optiland 等底层库包含进程级单例状态且线程安全未验证，本模块通过独立的 ``spawn``
常驻工作进程执行可并行的光学计算（优化、玻璃替换、多方案研究、子 Agent 并行探索等），
同时把 ZOS-API（Windows COM/授权独占）与 Mitsuba 照明保留在主进程串行通道中。

每个工作槽独立持有双向 Pipe 与协作式取消标志；若任务卡在 C/SciPy 扩展内未能及时
响应取消，仅终止并重建该故障工作槽，不影响其他并发计算。
"""

from __future__ import annotations

import atexit
import multiprocessing
import os
import traceback
from collections.abc import Callable
from concurrent.futures import CancelledError
from contextlib import suppress
from dataclasses import dataclass, field
from queue import Empty as QueueEmpty
from queue import Queue
from threading import Lock
from time import monotonic
from typing import Any

# 必须保持进程内串行执行的工具：ZOS-API（COM/授权独占）与 Mitsuba（重内存 LLVM/DrJit）。
EXCLUSIVE_TOOLS = frozenset({
    "zos_connection",
    "zos_compare",
    "zos_optimize",
    "zos_lde",
    "illuminate",
})

# 仅读取内存/纯元数据且极快完成的轻量工具，直接走主进程以免无谓 IPC 往返。
LIGHTWEIGHT_INPROCESS_TOOLS = frozenset({
    "requirements_validate",
})

_THREAD_ENV_VARS = (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "NUMEXPR_NUM_THREADS",
)

_CATALOG_ENV_VARS = (
    "OPTICCOPILOT_GLASSCAT_DIR",
    "OPTILAND_AGF_PATH",
    "OPTICCOPILOT_ZEMAX_DATA",
)


def default_worker_count() -> int:
    raw = os.getenv("OPTICCOPILOT_WORKERS")
    if raw:
        try:
            return max(1, min(16, int(raw)))
        except ValueError:
            pass
    cpus = os.cpu_count() or 2
    return max(2, min(4, cpus // 2 if cpus >= 4 else cpus))


def is_inprocess_mode() -> bool:
    return os.getenv("OPTICCOPILOT_INPROCESS", "").strip().lower() in ("1", "true", "yes")


def execution_mode(tool_name: str) -> str:
    if tool_name in EXCLUSIVE_TOOLS:
        return "exclusive"
    if tool_name in LIGHTWEIGHT_INPROCESS_TOOLS:
        return "inprocess"
    return "process_pool"


def _catalog_env_snapshot() -> dict[str, str | None]:
    return {k: os.environ.get(k) for k in _CATALOG_ENV_VARS}


def _apply_catalog_env(snapshot: dict[str, str | None]) -> bool:
    changed = False
    for key, val in snapshot.items():
        cur = os.environ.get(key)
        if cur != val:
            changed = True
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val
    return changed


def _clear_worker_catalog_caches() -> None:
    """刷新子进程内所有玻璃/膜系目录与折射率 LRU 缓存，与主进程保持一致。"""
    from . import catalogs, materials_catalog, model, zemax_data

    for mod, names in (
        (catalogs, ("_catalog_digest", "_records", "catalog_validation")),
        (zemax_data, ("_archive", "_coatings")),
        (materials_catalog, ("agf_provenance", "_yaml_meta")),
    ):
        for fn_name in names:
            fn = getattr(mod, fn_name, None)
            if fn is not None and hasattr(fn, "cache_clear"):
                fn.cache_clear()
    for attr in dir(model):
        obj = getattr(model, attr, None)
        if hasattr(obj, "cache_clear"):
            with suppress(TypeError, AttributeError):
                obj.cache_clear()


def _worker_main(cmd_conn, event_conn, cancel_event, preload_optiland: bool) -> None:
    """独立 spawn 工作进程主循环。"""
    for env_key in _THREAD_ENV_VARS:
        os.environ[env_key] = "1"

    from . import jobs

    if preload_optiland:
        with suppress(ImportError, OSError, RuntimeError, ValueError):
            __import__("optiland")
            from . import catalogs

            catalogs.builtin_catalogs()

    last_catalog_rev = -1
    last_emit = 0.0
    last_stage = None

    def emit_event(kind: str, payload: dict[str, Any], *, force: bool = False) -> None:
        nonlocal last_emit, last_stage
        now = monotonic()
        # LDE 试算帧承载收敛表采样点且体积极小，始终实时转发；仅对高频 progress 做节流。
        if not force and kind != "lens_preview":
            stage = payload.get("stage")
            if stage == last_stage and now - last_emit < 0.15:
                return
            last_stage = stage
            last_emit = now
        try:
            event_conn.send({"event": kind, "payload": payload})
        except (BrokenPipeError, EOFError, OSError):
            pass

    jobs.set_ipc_bridge(emit_event, cancel_event)

    try:
        event_conn.send({"event": "ready", "pid": os.getpid()})
    except (BrokenPipeError, EOFError, OSError):
        return

    while True:
        try:
            msg = cmd_conn.recv()
        except (EOFError, OSError):
            break
        if msg is None or msg.get("cmd") == "shutdown":
            break
        if msg.get("cmd") == "ping":
            event_conn.send({"event": "pong", "pid": os.getpid()})
            continue

        task_id = msg["task_id"]
        catalog_rev = msg.get("catalog_rev", 0)
        catalog_env = msg.get("catalog_env") or {}
        env_changed = _apply_catalog_env(catalog_env)
        last_emit = 0.0
        last_stage = None
        if env_changed or catalog_rev != last_catalog_rev:
            if last_catalog_rev != -1 or env_changed:
                _clear_worker_catalog_caches()
            last_catalog_rev = catalog_rev

        try:
            kind = msg["cmd"]
            if kind == "tool":
                from .model import Lens
                from .tools import execute

                lens_data = msg["lens"]
                lens = Lens.model_validate(lens_data) if lens_data is not None else None
                result = execute(msg["name"], msg["args"], lens, detail=msg.get("detail", False))
            elif kind == "callable":
                mod_name, fn_name = msg["target"].rsplit(":", 1)
                mod = __import__(mod_name, fromlist=[fn_name])
                fn = getattr(mod, fn_name)
                result = fn(*msg.get("args", ()), **msg.get("kwargs", {}))
            else:
                raise ValueError(f"未知的计算工作命令：{kind}")
            event_conn.send({"event": "result", "task_id": task_id, "ok": True, "data": result})
        except CancelledError:
            event_conn.send({"event": "result", "task_id": task_id, "ok": False, "cancelled": True})
        except (ValueError, ArithmeticError, RuntimeError, KeyError, ImportError) as exc:
            event_conn.send({
                "event": "result",
                "task_id": task_id,
                "ok": False,
                "error_type": type(exc).__name__,
                "error": str(exc)[:1600],
            })
        except Exception as exc:  # noqa: BLE001 - IPC 边界须将工作进程未预期异常序列化回传主进程
            event_conn.send({
                "event": "result",
                "task_id": task_id,
                "ok": False,
                "error_type": type(exc).__name__,
                "error": f"{type(exc).__name__}: {exc}"[:1600],
                "traceback": traceback.format_exc(limit=8),
            })


@dataclass
class _WorkerSlot:
    slot_id: int
    preload_optiland: bool = True
    process: Any = None
    cmd_conn: Any = None
    event_conn: Any = None
    cancel_event: Any = None
    pid: int | None = None
    started_at: float = field(default_factory=monotonic)

    def spawn(self, ctx) -> None:
        self.close(force=True)
        cmd_recv, cmd_send = ctx.Pipe(duplex=False)
        evt_recv, evt_send = ctx.Pipe(duplex=False)
        cancel_event = ctx.Event()
        proc = ctx.Process(
            target=_worker_main,
            args=(cmd_recv, evt_send, cancel_event, self.preload_optiland),
            name=f"opticcopilot-worker-{self.slot_id}",
            daemon=True,
        )
        proc.start()
        cmd_recv.close()
        evt_send.close()
        self.process = proc
        self.cmd_conn = cmd_send
        self.event_conn = evt_recv
        self.cancel_event = cancel_event
        self.started_at = monotonic()

    def wait_ready(self, timeout_s: float = 60.0) -> None:
        if self.event_conn is None or not self.event_conn.poll(timeout_s):
            self.close(force=True)
            raise RuntimeError(f"计算工作进程 {self.slot_id} 启动超时。")
        ready = self.event_conn.recv()
        if ready.get("event") != "ready":
            self.close(force=True)
            raise RuntimeError(f"计算工作进程 {self.slot_id} 启动异常。")
        self.pid = ready.get("pid")

    def start(self, ctx, timeout_s: float = 60.0) -> None:
        self.spawn(ctx)
        self.wait_ready(timeout_s=timeout_s)

    def is_alive(self) -> bool:
        return self.process is not None and self.process.is_alive()

    def close(self, *, force: bool = False) -> None:
        proc = self.process
        cmd_conn = self.cmd_conn
        event_conn = self.event_conn
        self.process = None
        self.cmd_conn = None
        self.event_conn = None
        self.cancel_event = None
        self.pid = None

        if cmd_conn is not None:
            if not force and proc is not None and proc.is_alive():
                try:
                    cmd_conn.send({"cmd": "shutdown"})
                except (BrokenPipeError, EOFError, OSError):
                    pass
            try:
                cmd_conn.close()
            except OSError:
                pass
        if event_conn is not None:
            try:
                event_conn.close()
            except OSError:
                pass
        if proc is not None:
            if force and proc.is_alive():
                proc.terminate()
                proc.join(timeout=1.0)
                if proc.is_alive():
                    proc.kill()
                    proc.join(timeout=1.0)
            else:
                proc.join(timeout=2.0)
                if proc.is_alive():
                    proc.terminate()
                    proc.join(timeout=1.0)
                    if proc.is_alive():
                        proc.kill()
                        proc.join(timeout=1.0)


class ComputePool:
    """管理固定数量的常驻 spawn 计算进程，支持并发预热、协作+强制取消与单槽自愈。"""

    def __init__(self, max_workers: int | None = None, *, preload_optiland: bool = True):
        self.max_workers = max(1, max_workers or default_worker_count())
        self.preload_optiland = preload_optiland
        self._ctx = multiprocessing.get_context("spawn")
        self._lock = Lock()
        self._slots: list[_WorkerSlot] = []
        self._available: Queue[_WorkerSlot] = Queue()
        self._initialized = False
        self._closed = False
        self._catalog_rev = 0
        self._task_seq = 0

    def bump_catalog_revision(self) -> int:
        with self._lock:
            self._catalog_rev += 1
            return self._catalog_rev

    @property
    def catalog_revision(self) -> int:
        with self._lock:
            return self._catalog_rev

    def warmup(self) -> None:
        """并行启动所有常驻工作槽，支持重复调用且幂等。"""
        with self._lock:
            if self._closed:
                self._closed = False
            if self._initialized:
                return
            slots = [
                _WorkerSlot(slot_id=i, preload_optiland=self.preload_optiland)
                for i in range(self.max_workers)
            ]
            # 先并发拉起全部子进程，再并行等待就绪，避免串行冷启动累加耗时。
            try:
                for slot in slots:
                    slot.spawn(self._ctx)
                deadline = monotonic() + 60.0
                for slot in slots:
                    remaining = max(0.5, deadline - monotonic())
                    slot.wait_ready(timeout_s=remaining)
            except Exception:
                for slot in slots:
                    slot.close(force=True)
                raise
            self._slots = slots
            for slot in self._slots:
                self._available.put(slot)
            self._initialized = True

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "mode": "inprocess" if is_inprocess_mode() else "process_pool",
                "max_workers": self.max_workers,
                "initialized": self._initialized,
                "alive_workers": sum(1 for s in self._slots if s.is_alive()),
                "idle_workers": self._available.qsize(),
                "catalog_revision": self._catalog_rev,
                "pids": [s.pid for s in self._slots if s.is_alive()],
            }

    def _acquire_slot(self, cancel_check: Callable[[], None] | None, timeout_s: float | None) -> _WorkerSlot:
        self.warmup()
        deadline = monotonic() + timeout_s if timeout_s is not None else None
        while True:
            if cancel_check is not None:
                cancel_check()
            wait = 0.05
            if deadline is not None:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise TimeoutError("等待可用计算进程超时。")
                wait = min(wait, remaining)
            try:
                slot = self._available.get(timeout=wait)
                if not slot.is_alive():
                    slot.start(self._ctx)
                return slot
            except QueueEmpty:
                continue

    def _next_task_id(self) -> int:
        with self._lock:
            self._task_seq += 1
            return self._task_seq

    def _execute_in_slot(
        self,
        command: dict[str, Any],
        *,
        on_event: Callable[[str, dict[str, Any]], None] | None = None,
        cancel_check: Callable[[], None] | None = None,
        timeout_s: float | None = None,
        cancel_grace_s: float = 2.0,
    ) -> Any:
        slot = self._acquire_slot(cancel_check, timeout_s)
        task_id = self._next_task_id()
        command = {
            **command,
            "task_id": task_id,
            "catalog_rev": self.catalog_revision,
            "catalog_env": _catalog_env_snapshot(),
        }
        started = monotonic()
        recreate = False
        try:
            slot.cancel_event.clear()
            slot.cmd_conn.send(command)
            while True:
                if cancel_check is not None:
                    try:
                        cancel_check()
                    except CancelledError:
                        recreate = not self._cooperative_cancel(slot, task_id, cancel_grace_s)
                        raise
                if timeout_s is not None and monotonic() - started > timeout_s:
                    recreate = not self._cooperative_cancel(slot, task_id, cancel_grace_s)
                    raise TimeoutError(f"数值计算超过单次限时（{timeout_s:g} s），已终止该工作进程。")
                if not slot.event_conn.poll(0.03):
                    if not slot.is_alive():
                        recreate = True
                        raise RuntimeError("计算工作进程意外退出，已自动准备重建。")
                    continue
                msg = slot.event_conn.recv()
                event = msg.get("event")
                if event == "result":
                    if msg.get("task_id") != task_id:
                        continue
                    if msg.get("ok"):
                        return msg["data"]
                    if msg.get("cancelled"):
                        raise CancelledError
                    self._raise_remote_error(msg)
                elif on_event is not None:
                    on_event(event, msg.get("payload", {}))
        except TimeoutError:
            raise
        except (BrokenPipeError, EOFError, OSError) as exc:
            recreate = True
            raise RuntimeError("计算工作进程通信中断。") from exc
        finally:
            if recreate:
                slot.close(force=True)
                if not self._closed:
                    with suppress(OSError, RuntimeError, TimeoutError):
                        slot.start(self._ctx)
            if not self._closed:
                self._available.put(slot)

    @staticmethod
    def _cooperative_cancel(slot: _WorkerSlot, task_id: int, grace_s: float) -> bool:
        """先发出协作取消信号，等待工作进程干净退出当前调用；超时则交由上层强杀重建。"""
        slot.cancel_event.set()
        deadline = monotonic() + grace_s
        while monotonic() < deadline:
            if not slot.is_alive():
                return False
            if slot.event_conn.poll(0.03):
                try:
                    msg = slot.event_conn.recv()
                except (EOFError, OSError):
                    return False
                if msg.get("event") == "result" and msg.get("task_id") == task_id:
                    return True
        return False

    @staticmethod
    def _raise_remote_error(msg: dict[str, Any]) -> None:
        err_type = msg.get("error_type", "RuntimeError")
        text = msg.get("error", "计算工作进程返回未知错误。")
        mapping = {
            "ValueError": ValueError,
            "ArithmeticError": ArithmeticError,
            "ZeroDivisionError": ZeroDivisionError,
            "OverflowError": OverflowError,
            "KeyError": KeyError,
            "ImportError": ImportError,
            "ModuleNotFoundError": ImportError,
            "RuntimeError": RuntimeError,
        }
        exc_cls = mapping.get(err_type, RuntimeError)
        raise exc_cls(text)

    def run_tool(
        self,
        name: str,
        args: dict[str, Any],
        lens: Any,
        *,
        detail: bool = False,
        on_event: Callable[[str, dict[str, Any]], None] | None = None,
        cancel_check: Callable[[], None] | None = None,
        timeout_s: float | None = None,
        cancel_grace_s: float = 2.0,
    ) -> Any:
        lens_payload = lens.model_dump(mode="json") if lens is not None else None
        return self._execute_in_slot(
            {"cmd": "tool", "name": name, "args": args, "lens": lens_payload, "detail": detail},
            on_event=on_event,
            cancel_check=cancel_check,
            timeout_s=timeout_s,
            cancel_grace_s=cancel_grace_s,
        )

    def run_callable(
        self,
        target: str,
        *args: Any,
        on_event: Callable[[str, dict[str, Any]], None] | None = None,
        cancel_check: Callable[[], None] | None = None,
        timeout_s: float | None = None,
        cancel_grace_s: float = 2.0,
        **kwargs: Any,
    ) -> Any:
        """在隔离工作进程中执行 ``module.path:function_name``。"""
        return self._execute_in_slot(
            {"cmd": "callable", "target": target, "args": args, "kwargs": kwargs},
            on_event=on_event,
            cancel_check=cancel_check,
            timeout_s=timeout_s,
            cancel_grace_s=cancel_grace_s,
        )

    def shutdown(self, *, force: bool = False) -> None:
        with self._lock:
            self._closed = True
            self._initialized = False
            slots = list(self._slots)
            self._slots = []
            while not self._available.empty():
                try:
                    self._available.get_nowait()
                except QueueEmpty:
                    break
        for slot in slots:
            slot.close(force=force)


_pool_lock = Lock()
_default_pool: ComputePool | None = None


def get_pool() -> ComputePool:
    global _default_pool
    with _pool_lock:
        if _default_pool is None:
            _default_pool = ComputePool()
        return _default_pool


def bump_catalog_revision() -> int:
    with _pool_lock:
        if _default_pool is None:
            return 0
        return _default_pool.bump_catalog_revision()


def warmup() -> None:
    if not is_inprocess_mode():
        get_pool().warmup()


def shutdown(*, force: bool = False) -> None:
    global _default_pool
    with _pool_lock:
        pool = _default_pool
        _default_pool = None
    if pool is not None:
        pool.shutdown(force=force)


def _is_fanout_coordinator(name: str, args: dict[str, Any]) -> bool:
    """需要由主进程向多个计算槽并发扇出子任务的工具，不在单一子进程内串行执行。"""
    return (
        name in ("candidate_study", "asphere_study")
        or (name == "substitute" and bool(args.get("optimization")))
        or (name == "optimize" and (args.get("stages") is not None or args.get("method") in ("dls", "hammer")
                                    or int(args.get("starts") or 1) > 1))
    )


def run_tool(
    name: str,
    args: dict[str, Any],
    lens: Any,
    *,
    detail: bool = False,
    on_event: Callable[[str, dict[str, Any]], None] | None = None,
    cancel_check: Callable[[], None] | None = None,
    timeout_s: float | None = None,
    force_inprocess: bool = False,
) -> Any:
    """按工具执行模式自动路由到进程池、并发扇出协调器、独占锁或轻量主进程通道。"""
    from . import jobs
    from .tools import execute

    mode = execution_mode(name)
    effective_cancel = cancel_check or jobs.bound_cancel_check()

    if mode == "inprocess":
        effective_cancel()
        return execute(name, args, lens, detail=detail)

    if mode == "exclusive" or force_inprocess or is_inprocess_mode() or jobs.is_worker_process():
        if jobs.is_worker_process():
            effective_cancel()
            return execute(name, args, lens, detail=detail)
        with jobs.engine_lock:
            effective_cancel()
            with jobs.using_cancel(effective_cancel):
                return execute(name, args, lens, detail=detail)

    if _is_fanout_coordinator(name, args):
        effective_cancel()
        with jobs.using_cancel(effective_cancel):
            return execute(name, args, lens, detail=detail)

    bound_progress = jobs.bound_progress()
    bound_preview = jobs.bound_raw_preview()

    def forward_event(kind: str, payload: dict[str, Any]) -> None:
        if on_event is not None:
            on_event(kind, payload)
            return
        if kind == "progress":
            bound_progress(payload.get("stage", ""), payload.get("count", 0), payload.get("total"))
        elif kind == "lens_preview":
            bound_preview(payload)

    return get_pool().run_tool(
        name,
        args,
        lens,
        detail=detail,
        on_event=forward_event,
        cancel_check=effective_cancel,
        timeout_s=timeout_s,
    )


atexit.register(shutdown)
