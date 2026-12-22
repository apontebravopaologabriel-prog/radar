"""Bound source downloads in disposable processes before database writes."""
from __future__ import annotations

import atexit
import multiprocessing
import os
import signal
import threading
from collections.abc import Callable
from typing import Any


class SourceFetchError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


def _worker_loop(cmd_conn, res_conn) -> None:
    if os.name == "posix":
        os.setsid()
    try:
        while True:
            try:
                item = cmd_conn.recv()
            except EOFError:
                break
            if item is None:
                break
            function, args = item
            try:
                res_conn.send((True, function(*args)))
            except Exception as exc:  # noqa: BLE001 - transport errors to the parent
                from radar.sources.base import http_status

                res_conn.send((False, (str(exc)[:500], http_status(exc))))
    finally:
        cmd_conn.close()
        res_conn.close()


class _FetchWorker:
    """Reusable spawn worker: avoids re-importing heavy dependencies on every step (especially on Windows)."""

    def __init__(self) -> None:
        context = multiprocessing.get_context("spawn")
        child_cmd, self._cmd = context.Pipe(duplex=False)
        self._res, child_res = context.Pipe(duplex=False)
        self._proc = context.Process(target=_worker_loop, args=(child_cmd, child_res), daemon=True)
        try:
            self._proc.start()
        except BaseException:
            child_cmd.close()
            child_res.close()
            self._cmd.close()
            self._res.close()
            raise
        self._closed = False
        child_cmd.close()
        child_res.close()

    def is_alive(self) -> bool:
        return not self._closed and self._proc.is_alive()

    def run(self, function: Callable, args: tuple, timeout: float) -> Any:
        self._cmd.send((function, args))
        if not self._res.poll(timeout):
            self.terminate()
            raise TimeoutError(f"Source download exceeded {timeout:g} seconds")
        try:
            success, payload = self._res.recv()
        except EOFError as exc:
            self.terminate()
            raise SourceFetchError("Source worker exited without a result") from exc
        if not success:
            raise SourceFetchError(*payload)
        return payload

    def close(self) -> None:
        if self._closed:
            return
        try:
            if self._proc.is_alive():
                self._cmd.send(None)
                self._proc.join(timeout=1.0)
        except (BrokenPipeError, EOFError, OSError, ValueError):
            pass
        finally:
            self.terminate()

    def terminate(self) -> None:
        if self._closed:
            return
        self._closed = True
        for conn in (self._cmd, self._res):
            try:
                conn.close()
            except OSError:
                pass
        if self._proc.is_alive():
            if os.name == "posix" and self._proc.pid:
                try:
                    os.killpg(self._proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    self._proc.kill()
            else:
                self._proc.kill()
            self._proc.join(timeout=1.0)
        try:
            self._proc.close()
        except ValueError:
            pass


_worker_lock = threading.Lock()
_worker: _FetchWorker | None = None


def close_worker() -> None:
    """Stop the reusable download worker and free its memory."""
    global _worker
    with _worker_lock:
        worker, _worker = _worker, None
    if worker is not None:
        worker.close()


atexit.register(close_worker)


def run_in_process(function: Callable, args: tuple, timeout: float) -> Any:
    global _worker
    with _worker_lock:
        for attempt in range(2):
            if _worker is None or not _worker.is_alive():
                if _worker is not None:
                    _worker.terminate()
                _worker = _FetchWorker()
            try:
                return _worker.run(function, args, timeout)
            except TimeoutError:
                _worker = None
                raise
            except SourceFetchError:
                if _worker is not None and not _worker.is_alive():
                    _worker.terminate()
                    _worker = None
                raise
            except (BrokenPipeError, OSError):
                _worker.terminate()
                _worker = None
                if attempt == 1:
                    raise


def _search(source_name: str, query: str, location: str | None, limit: int,
            hours_old: int | None = None, offset: int = 0):
    from radar.pipeline import resolve_source

    return discover(resolve_source(source_name), query, location, limit, hours_old, offset)


def discover(source, query, location, limit, hours_old, offset):
    from radar.sources.base import SearchBatch

    if hasattr(source, 'defer_details'):
        source.defer_details = True
    jobs = source.search(query, location, limit, hours_old=hours_old, offset=offset)
    return jobs if isinstance(jobs, SearchBatch) else list(jobs)


def fetch_jobs(source_name: str, query: str, location: str | None, limit: int, timeout: float,
               hours_old: int | None = None, offset: int = 0):
    return run_in_process(_search, (source_name, query, location, limit, hours_old, offset), timeout)
