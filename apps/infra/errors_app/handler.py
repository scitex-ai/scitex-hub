"""``ErrorStoreHandler``: the hub's operator rail into the error store.

Replaces ``django.utils.log.AdminEmailHandler`` (one mail per error) on every
failure-carrying logger. The handler itself never touches the database or the
network in the caller's thread:

1. ``emit`` builds a scrubbed event (:func:`.event.build_event`) and puts it on
   a bounded in-process queue. A full queue drops the event and counts it; the
   count is stored as an "events dropped" group, so a storm is visible rather
   than silent.
2. A daemon writer thread, started lazily per PID (safe after gunicorn/celery
   forks), drains the queue in batches into :func:`.ingest.record_events`. It
   runs on its own thread, hence its own DB connection, so a write never lands
   inside a request's broken ``atomic()`` block.
3. If the store cannot be written (database down -- exactly when errors matter),
   one throttled "error store degraded" mail goes to ADMINS through the
   existing cross-process ``SuppressRepeatedErrors`` window. A DB outage is
   never silent, and never a mail storm.

``synchronous=True`` (or ``settings.ERRORS_STORE_SYNC``) ingests inline; tests
use it so they assert on rows, not on thread timing.

Module-level imports are Django-model-free: ``dictConfig`` constructs this
handler while settings load, before the app registry is ready.
"""

from __future__ import annotations

import logging
import os
import queue
import threading
import time

_guard = threading.local()

#: Loggers whose records the handler never captures: its own (recursion) and
#: the DB backend's (a failing error write would log, which would be captured,
#: which would fail ...).
_IGNORED_PREFIXES = ("apps.infra.errors_app", "django.db.backends")

DEFAULT_QUEUE_SIZE = 1000
BATCH_MAX = 500
FLUSH_SECONDS = 2.0
FLUSH_TIMEOUT_SECONDS = 5.0


class _Writer:
    def __init__(self, maxsize: int, on_failure):
        self.pid = os.getpid()
        self.queue: queue.Queue = queue.Queue(maxsize=maxsize)
        self._dropped = 0
        self._lock = threading.Lock()
        self._on_failure = on_failure
        self.thread = threading.Thread(
            target=self._run, name="errors-app-writer", daemon=True
        )
        self.thread.start()

    def submit(self, event: dict) -> None:
        try:
            self.queue.put_nowait(event)
        except queue.Full:
            with self._lock:
                self._dropped += 1

    def take_dropped(self) -> int:
        with self._lock:
            dropped, self._dropped = self._dropped, 0
        return dropped

    def _drain(self, first) -> list:
        batch = [first]
        while len(batch) < BATCH_MAX:
            try:
                batch.append(self.queue.get_nowait())
            except queue.Empty:
                break
        return batch

    def _run(self) -> None:
        _guard.active = True  # nothing this thread logs is re-captured
        while True:
            try:
                first = self.queue.get(timeout=FLUSH_SECONDS)
            except queue.Empty:
                dropped = self.take_dropped()
                if dropped:
                    _ingest([], dropped, self._on_failure)
                continue
            batch = self._drain(first)
            try:
                _ingest(batch, self.take_dropped(), self._on_failure)
            finally:
                for _ in batch:
                    self.queue.task_done()

    def flush(self, timeout: float = FLUSH_TIMEOUT_SECONDS) -> bool:
        """Wait until every queued event is stored (or ``timeout`` passes).

        Called by ``logging.shutdown()`` at interpreter exit through
        ``ErrorStoreHandler.flush``: the writer is a daemon thread, so without
        this a short-lived process -- a management command, a cron script --
        would lose the error it logged just before exiting.
        """
        deadline = time.monotonic() + timeout
        while self.queue.unfinished_tasks and time.monotonic() < deadline:
            time.sleep(0.05)
        return not self.queue.unfinished_tasks


def _ingest(events: list, dropped: int, on_failure, own_thread: bool = True) -> None:
    try:
        from .ingest import record_events

        record_events(events, dropped=dropped)
    except Exception as exc:  # store down: tell a person, throttled
        on_failure(exc, len(events) + dropped)
    finally:
        if own_thread:
            # Only the writer thread owns its connection, so it closes it after
            # each batch: errors are bursty, and an idle connection held by a
            # daemon thread would pin a pool slot for nothing. Inline
            # (synchronous) ingest shares the caller's connection -- which may
            # sit in an atomic block -- and must not touch it.
            try:
                from django.db import connections

                connections.close_all()  # thread-local: the writer's only
            except Exception:
                pass


class ErrorStoreHandler(logging.Handler):
    def __init__(
        self,
        level=logging.ERROR,
        queue_size: int = DEFAULT_QUEUE_SIZE,
        synchronous: bool | None = None,
        degraded_mail_window_seconds: int = 3_600,
        cache_alias: str | None = "default",
        enabled: bool | None = None,
    ):
        super().__init__(level)
        self.queue_size = queue_size
        self._synchronous = synchronous
        self._enabled = enabled
        self.degraded_mail_window_seconds = degraded_mail_window_seconds
        self.cache_alias = cache_alias
        self._writer: _Writer | None = None
        self._writer_lock = threading.Lock()
        self._degraded_filter = None

    # -- capture ---------------------------------------------------------------

    def emit(self, record: logging.LogRecord) -> None:
        if getattr(_guard, "active", False) or record.name.startswith(
            _IGNORED_PREFIXES
        ):
            return
        if not self._is_enabled():
            return
        _guard.active = True
        try:
            from .event import build_event

            event = build_event(record)
            if self._is_synchronous():
                _ingest([event], 0, self._degraded_alert, own_thread=False)
            else:
                self._get_writer().submit(event)
        except Exception:
            # Logging must never raise into the caller, and must never recurse
            # into itself. The record still reaches every other handler.
            pass
        finally:
            _guard.active = False

    def _is_enabled(self) -> bool:
        """``settings.ERRORS_STORE_ENABLED`` (default True) unless forced.

        The test suite turns the store off: thousands of tests log expected
        errors, and an asynchronous writer would commit them OUTSIDE each
        test's rolled-back transaction, leaking rows between tests. The
        error-store tests construct their own handler with ``enabled=True``.
        """
        if self._enabled is not None:
            return self._enabled
        try:
            from django.conf import settings

            return bool(getattr(settings, "ERRORS_STORE_ENABLED", True))
        except Exception:
            return True

    def _is_synchronous(self) -> bool:
        if self._synchronous is not None:
            return self._synchronous
        try:
            from django.conf import settings

            return bool(getattr(settings, "ERRORS_STORE_SYNC", False))
        except Exception:
            return False

    def _get_writer(self) -> _Writer:
        writer = self._writer
        if writer is None or writer.pid != os.getpid():
            with self._writer_lock:
                writer = self._writer
                if writer is None or writer.pid != os.getpid():
                    writer = _Writer(self.queue_size, self._degraded_alert)
                    self._writer = writer
        return writer

    def flush(self) -> None:
        """Drain this process's writer (bounded); see ``_Writer.flush``."""
        writer = self._writer
        if writer is not None and writer.pid == os.getpid():
            writer.flush()

    # -- degraded path -----------------------------------------------------------

    def _degraded_alert(self, exc: Exception, lost: int) -> None:
        """One mail per window when the store itself cannot be written."""
        try:
            from django.conf import settings
            from django.core.mail import mail_admins

            from config.settings._suppress_repeated_errors import (
                SuppressRepeatedErrors,
            )

            if not getattr(settings, "ERRORS_NOTIFY_ENABLED", not settings.DEBUG):
                return
            if self._degraded_filter is None:
                self._degraded_filter = SuppressRepeatedErrors(
                    window_seconds=self.degraded_mail_window_seconds,
                    cache_alias=self.cache_alias,
                )
            probe = logging.LogRecord(
                "apps.infra.errors_app",
                logging.ERROR,
                __file__,
                0,
                "error store degraded: %s",
                (type(exc).__name__,),
                None,
            )
            if not self._degraded_filter.filter(probe):
                return
            mail_admins(
                "Error store degraded: errors are not being recorded",
                (
                    f"The hub error store could not be written ({type(exc).__name__}). "
                    f"{lost} event(s) in this batch were not stored. The error "
                    "files (errors.log) still hold every record.\n\n"
                    + probe.getMessage()
                ),
                fail_silently=True,
            )
        except Exception:
            pass
