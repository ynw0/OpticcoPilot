"""Tests for RequestQueue."""

import threading
import time

import pytest

from opticcopilot.core.request_queue import RequestQueue


class TestRequestQueueBasic:
    """Basic functionality tests."""

    def test_enqueue_returns_uuid(self):
        q = RequestQueue()
        rid = q.enqueue(lambda: 42)
        assert isinstance(rid, str)
        assert len(rid) == 36

    def test_get_result_returns_value(self):
        q = RequestQueue()
        rid = q.enqueue(lambda: 42)
        assert q.get_result(rid) == 42

    def test_get_result_with_args(self):
        q = RequestQueue()
        rid = q.enqueue(lambda a, b: a + b, 2, 3)
        assert q.get_result(rid) == 5

    def test_get_result_with_kwargs(self):
        q = RequestQueue()
        rid = q.enqueue(lambda a, b=10: a + b, 5, b=7)
        assert q.get_result(rid) == 12

    def test_fifo_ordering(self):
        q = RequestQueue()
        results: list[int] = []

        def record(n, results=results):
            time.sleep(0.05)
            results.append(n)
            return n

        r1 = q.enqueue(record, 1)
        r2 = q.enqueue(record, 2)
        r3 = q.enqueue(record, 3)
        assert q.get_result(r1) == 1
        assert q.get_result(r2) == 2
        assert q.get_result(r3) == 3
        assert results == [1, 2, 3]

    def test_max_concurrent_one(self):
        q = RequestQueue(max_concurrent=1)
        results: list[int] = []

        def slow():
            time.sleep(0.1)
            results.append(1)
            return 1

        def fast():
            results.append(2)
            return 2

        r1 = q.enqueue(slow)
        time.sleep(0.02)
        r2 = q.enqueue(fast)
        assert q.get_result(r1) == 1
        assert q.get_result(r2) == 2
        assert results == [1, 2]

    def test_max_concurrent_three(self):
        q = RequestQueue(max_concurrent=3)
        results: list[int] = []

        def work(n):
            time.sleep(0.05)
            results.append(n)
            return n

        r1 = q.enqueue(work, 1)
        r2 = q.enqueue(work, 2)
        r3 = q.enqueue(work, 3)
        assert q.get_result(r1) == 1
        assert q.get_result(r2) == 2
        assert q.get_result(r3) == 3


class TestRequestQueueStatus:
    """Status tracking tests."""

    def test_initial_status_pending(self):
        q = RequestQueue()
        rid = q.enqueue(lambda: time.sleep(0.5))
        assert q.get_status(rid) == "pending"

    def test_status_running(self):
        q = RequestQueue()
        rid = q.enqueue(lambda: time.sleep(0.5))
        time.sleep(0.2)
        assert q.get_status(rid) == "running"

    def test_status_completed(self):
        q = RequestQueue()
        rid = q.enqueue(lambda: 42)
        time.sleep(0.2)
        assert q.get_status(rid) == "completed"

    def test_status_invalid_request(self):
        q = RequestQueue()
        with pytest.raises(KeyError):
            q.get_status("not-a-real-id")


class TestRequestQueueException:
    """Exception handling tests."""

    def test_exception_reraised(self):
        q = RequestQueue()

        def fail():
            raise ValueError("test error")

        rid = q.enqueue(fail)
        with pytest.raises(ValueError) as exc_info:
            q.get_result(rid)
        assert "test error" in str(exc_info.value)

    def test_exception_status_failed(self):
        q = RequestQueue()

        def fail():
            raise RuntimeError("boom")

        rid = q.enqueue(fail)
        try:
            q.get_result(rid, timeout=1.0)
        except RuntimeError:
            pass
        assert q.get_status(rid) == "failed"


class TestRequestQueueTimeout:
    """Timeout tests."""

    def test_get_result_timeout(self):
        q = RequestQueue(default_timeout=0.5)
        rid = q.enqueue(lambda: time.sleep(10))
        with pytest.raises(TimeoutError) as exc_info:
            q.get_result(rid)
        assert "timed out" in str(exc_info.value)

    def test_timeout_custom_duration(self):
        q = RequestQueue(default_timeout=30.0)
        rid = q.enqueue(lambda: time.sleep(10))
        with pytest.raises(TimeoutError):
            q.get_result(rid, timeout=0.2)


class TestRequestQueueCancel:
    """Cancellation tests."""

    def test_cancel_pending(self):
        q = RequestQueue()
        rid = q.enqueue(lambda: time.sleep(10))
        assert q.cancel(rid) is True
        assert q.get_status(rid) == "cancelled"

    def test_cancel_running_fails(self):
        q = RequestQueue(max_concurrent=1)
        started = threading.Event()
        block = threading.Event()

        def hold(started=started, block=block):
            started.set()
            block.wait(timeout=5)
            return 1

        rid = q.enqueue(hold)
        started.wait(timeout=1)
        assert q.cancel(rid) is False
        block.set()

    def test_cancel_unknown_fails(self):
        q = RequestQueue()
        assert q.cancel("not-real") is False


class TestRequestQueueList:
    """List operations tests."""

    def test_list_running(self):
        q = RequestQueue(max_concurrent=3)
        started = threading.Event()
        block = threading.Event()

        def hold(started=started, block=block):
            started.set()
            block.wait(timeout=5)
            return 1

        rid = q.enqueue(hold)
        started.wait(timeout=1)
        running = q.list_running()
        assert rid in running
        block.set()

    def test_list_running_empty(self):
        q = RequestQueue()
        q.enqueue(lambda: 42)
        time.sleep(0.2)
        assert q.list_running() == []


class TestRequestQueueSize:
    """Size tests."""

    def test_size_includes_pending(self):
        q = RequestQueue()
        q.enqueue(lambda: time.sleep(10))
        q.enqueue(lambda: time.sleep(10))
        assert q.size() == 2

    def test_size_includes_running(self):
        q = RequestQueue()
        _rid = q.enqueue(lambda: time.sleep(0.1))
        time.sleep(0.02)
        assert q.size() >= 1


class TestRequestQueueShutdown:
    """Shutdown tests."""

    def test_shutdown_no_wait(self):
        q = RequestQueue()
        q.enqueue(lambda: time.sleep(10))
        q.shutdown(wait=False)

    def test_enqueue_after_shutdown_raises(self):
        q = RequestQueue()
        q.shutdown(wait=False)
        with pytest.raises(RuntimeError):
            q.enqueue(lambda: 42)


class TestRequestQueueValidation:
    """Input validation tests."""

    def test_invalid_max_concurrent(self):
        with pytest.raises(ValueError):
            RequestQueue(max_concurrent=0)

    def test_invalid_default_timeout(self):
        with pytest.raises(ValueError):
            RequestQueue(default_timeout=0)
        with pytest.raises(ValueError):
            RequestQueue(default_timeout=-1)
