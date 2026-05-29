"""Thread-safe FIFO request queue with max concurrent execution and timeout support."""

from __future__ import annotations

import threading
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from opticcopilot.core.logging_config import get_logger


class RequestStatus(str):  # type: ignore[misc]
    """Status values for queued requests."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"

    def __new__(cls, value: str) -> RequestStatus:
        obj = str.__new__(cls, value)
        obj._value_ = value
        return obj


@dataclass
class Request:
    """A queued request with its metadata."""

    request_id: str
    func: Callable
    args: tuple[Any, ...]
    kwargs: dict[str, Any]
    status: RequestStatus = RequestStatus.PENDING
    result: Any = field(default=None, repr=False)
    exception: BaseException | None = field(default=None, repr=False)
    start_time: float | None = None
    end_time: float | None = None
    condition: threading.Condition = field(default_factory=threading.Condition, repr=False)


class RequestQueue:
    """Thread-safe FIFO request queue with max concurrent execution.

    Args:
        max_concurrent: Maximum number of simultaneous executions (default 1).
        default_timeout: Default timeout in seconds for get_result (default 120.0).

    Example:
        >>> q = RequestQueue()
        >>> rid = q.enqueue(lambda: 42)
        >>> q.get_result(rid)
        42
    """

    def __init__(self, max_concurrent: int = 1, default_timeout: float = 120.0) -> None:
        if max_concurrent < 1:
            raise ValueError("max_concurrent must be >= 1")
        if default_timeout <= 0:
            raise ValueError("default_timeout must be > 0")

        self._max_concurrent = max_concurrent
        self._default_timeout = default_timeout
        self._logger = get_logger(__name__)

        self._lock = threading.Lock()
        self._condition = threading.Condition(self._lock)
        self._queue: deque[Request] = deque()
        self._requests: dict[str, Request] = {}
        self._running: set[str] = set()
        self._workers: list[threading.Thread] = []
        self._shutdown = False

        for i in range(max_concurrent):
            t = threading.Thread(target=self._worker, daemon=True, name=f"rq-worker-{i}")
            t.start()
            self._workers.append(t)

    def enqueue(self, func: Callable, *args: Any, **kwargs: Any) -> str:
        """Add a request to the queue and return its request_id.

        Args:
            func: The callable to execute.
            *args: Positional arguments for the callable.
            **kwargs: Keyword arguments for the callable.

        Returns:
            A unique request ID (UUID string).
        """
        request_id = str(uuid.uuid4())
        request = Request(request_id=request_id, func=func, args=args, kwargs=kwargs)

        with self._condition:
            if self._shutdown:
                raise RuntimeError("Cannot enqueue to a shutdown queue")
            self._requests[request_id] = request
            self._queue.append(request)
            self._logger.debug(
                "request_enqueued", request_id=request_id, queue_size=len(self._queue)
            )
            self._condition.notify()

        return request_id

    def get_result(
        self, request_id: str, timeout: float | None = None
    ) -> Any:
        """Block until the result is available or timeout occurs.

        Args:
            request_id: The ID returned by enqueue().
            timeout: Seconds to wait (uses default_timeout if None).

        Returns:
            The return value of the queued function.

        Raises:
            TimeoutError: If the result is not available within timeout.
            KeyError: If request_id is not found.
            RuntimeError: If the request failed, with the original exception chained.
        """
        if timeout is None:
            timeout = self._default_timeout

        with self._lock:
            if request_id not in self._requests:
                raise KeyError(f"Request {request_id!r} not found")
            request = self._requests[request_id]

        with request.condition:
            while request.status in (RequestStatus.PENDING, RequestStatus.RUNNING):
                if not request.condition.wait(timeout=timeout):
                    with self._lock:
                        if request.status in (RequestStatus.PENDING, RequestStatus.RUNNING):
                            request.status = RequestStatus.TIMEOUT
                            self._logger.warning("request_timeout", request_id=request_id)
                            raise TimeoutError(f"Request {request_id!r} timed out after {timeout}s")

        if request.status == RequestStatus.FAILED:
            self._logger.error("request_failed", request_id=request_id, exc=repr(request.exception))
            raise request.exception from None

        return request.result

    def get_status(self, request_id: str) -> str:
        """Get the current status of a request.

        Args:
            request_id: The ID returned by enqueue().

        Returns:
            Status string: "pending", "running", "completed", "failed", "timeout", or "cancelled".

        Raises:
            KeyError: If request_id is not found.
        """
        with self._lock:
            if request_id not in self._requests:
                raise KeyError(f"Request {request_id!r} not found")
            return str(self._requests[request_id].status)

    def cancel(self, request_id: str) -> bool:
        """Cancel a pending request.

        Args:
            request_id: The ID returned by enqueue().

        Returns:
            True if the request was cancelled, False if not found or already running/completed.
        """
        with self._lock:
            if request_id not in self._requests:
                return False
            request = self._requests[request_id]
            if request.status != RequestStatus.PENDING:
                return False

            request.status = RequestStatus.CANCELLED
            self._queue.remove(request)
            self._logger.info("request_cancelled", request_id=request_id)
            return True

    def list_pending(self) -> list[str]:
        """Return the list of pending request IDs in FIFO order."""
        with self._lock:
            return [r.request_id for r in self._queue if r.status == RequestStatus.PENDING]

    def list_running(self) -> list[str]:
        """Return the list of running request IDs."""
        with self._lock:
            return list(self._running)

    def size(self) -> int:
        """Return the total number of pending + running requests."""
        with self._lock:
            return len(self._queue) + len(self._running)

    def shutdown(self, wait: bool = True, timeout: float = 30.0) -> None:
        """Stop all worker threads.

        Args:
            wait: If True, block until all workers have stopped.
            timeout: Maximum seconds to wait when wait=True.
        """
        with self._lock:
            self._shutdown = True

        for request in list(self._queue):
            with request.condition:
                request.status = RequestStatus.CANCELLED

        if not wait:
            return

        self._queue.clear()
        for t in self._workers:
            t.join(timeout=timeout / len(self._workers) if self._workers else timeout)

        with self._lock:
            self._workers.clear()
            self._running.clear()

    def _worker(self) -> None:
        """Worker thread that processes requests from the queue."""
        while True:
            request = None

            with self._condition:
                while True:
                    if self._shutdown and not self._queue:
                        return

                    if self._queue and len(self._running) < self._max_concurrent:
                        request = self._queue.popleft()
                        request.status = RequestStatus.RUNNING
                        self._running.add(request.request_id)
                        self._logger.debug("request_started", request_id=request.request_id)
                        break

                    if self._shutdown and not self._queue:
                        return

                    self._condition.wait(timeout=1.0)

            try:
                import time

                request.start_time = time.monotonic()
                result = request.func(*request.args, **request.kwargs)
                request.result = result
                request.status = RequestStatus.COMPLETED
                self._logger.debug("request_completed", request_id=request.request_id)

            except BaseException as e:  # noqa: BLE001
                request.exception = e
                request.status = RequestStatus.FAILED
                self._logger.exception("request_error", request_id=request.request_id)

            finally:
                with self._condition:
                    self._running.discard(request.request_id)
                    if request.start_time:
                        request.end_time = time.monotonic()
                    self._condition.notify_all()

                with request.condition:
                    request.condition.notify_all()
