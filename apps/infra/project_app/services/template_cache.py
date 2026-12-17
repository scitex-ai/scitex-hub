#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Serve scitex-template's project templates without a fetch per creation.

scitex-template copies a template (Full = ``research``) out of a shallow
clone of its template repository, and refreshes that clone from GitHub on
every copy. On dev a Full project took 62 s (2026-12-16): the refresh stalled
for about 60 s, the stall the Writer template fetch shows too
(writer_template_mirror).

Here the refresh runs off the request path, at most every
``SCITEX_WRITER_TEMPLATE_MIRROR_REFRESH_SECONDS`` (the same cadence as the
Writer copy), and a creation copies from the clone as it is
(``offline=True``) while that clone is younger than
``SCITEX_WRITER_TEMPLATE_MIRROR_MAX_AGE_SECONDS``. Without a recent refresh
(first creation after a deploy, or fetches failing) creation takes
scitex-template's normal path, which fetches, and a background refresh starts.

A refresh rewrites the clone in place, so copies hold a shared lock and the
refresh an exclusive one: a creation never copies a half-updated template; at
worst it waits for a refresh already running, which is the fetch it would
have made itself before.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import shutil
import tempfile
import threading
import time
import warnings
from pathlib import Path
from typing import Optional

from django.conf import settings

from .writer_template_mirror import mirror_path

logger = logging.getLogger(__name__)

#: Templates scitex-template serves from its cache when no ref is pinned.
CACHED_TEMPLATES = ("research",)

_thread_lock = threading.Lock()
_refresh_thread: Optional[threading.Thread] = None


def _state_dir() -> Path:
    return mirror_path().parent


def _stamp_path() -> Path:
    return _state_dir() / "scitex-template-cache.json"


@contextlib.contextmanager
def _cache_lock(exclusive: bool):
    _state_dir().mkdir(parents=True, exist_ok=True)
    with open(_state_dir() / ".scitex-template-cache.lock", "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _enabled() -> bool:
    return bool(getattr(settings, "SCITEX_WRITER_TEMPLATE_MIRROR_ENABLED", True))


def _age() -> Optional[float]:
    try:
        fetched_at = float(json.loads(_stamp_path().read_text())["fetched_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return max(0.0, time.time() - fetched_at)


def clone_cached_template(template_id: str, target) -> Optional[bool]:
    """Copy ``template_id`` into ``target`` from the local clone, no fetch.

    Returns None when the caller should take scitex-template's normal path
    (template not served from the cache, feature off, or no recent refresh);
    otherwise whether the copy worked.
    """
    if template_id not in CACHED_TEMPLATES or not _enabled():
        return None
    age = _age()
    refresh_every = float(
        getattr(settings, "SCITEX_WRITER_TEMPLATE_MIRROR_REFRESH_SECONDS", 3600)
    )
    max_age = float(
        getattr(settings, "SCITEX_WRITER_TEMPLATE_MIRROR_MAX_AGE_SECONDS", 7 * 86400)
    )
    if age is None or age > refresh_every:
        refresh_in_background()
    if age is None or age > max_age:
        return None
    from scitex_template import clone_template_from_cache

    with _cache_lock(exclusive=False):
        try:
            with warnings.catch_warnings():
                # offline=True warns that the clone was not refreshed: here
                # that is the point, and its age is bounded above.
                warnings.simplefilter("ignore")
                clone_template_from_cache(template_id, target, offline=True)
        except Exception:  # noqa: BLE001 - reported; the caller rolls back
            logger.exception(
                "Copying the %s template from the cache failed", template_id
            )
            return False
    return True


@contextlib.contextmanager
def template_cache_writes(template_id: str):
    """Hold the cache exclusively around scitex-template's normal path.

    That path refreshes the clone in place; a concurrent offline copy must not
    read it halfway. Templates not served from the cache take no lock.
    """
    if template_id not in CACHED_TEMPLATES or not _enabled():
        yield
        return
    with _cache_lock(exclusive=True):
        yield


def refresh_in_background() -> bool:
    global _refresh_thread
    with _thread_lock:
        if _refresh_thread is not None and _refresh_thread.is_alive():
            return False
        _refresh_thread = threading.Thread(
            target=_refresh_quietly, name="scitex-template-cache", daemon=True
        )
        _refresh_thread.start()
        return True


def wait_for_background_refresh(timeout: float = 600.0) -> None:
    thread = _refresh_thread
    if thread is not None:
        thread.join(timeout)


def _refresh_quietly() -> None:
    try:
        refresh_cache()
    except Exception:  # noqa: BLE001 - creation then takes the normal path
        logger.exception("Could not refresh the scitex-template cache")


def refresh_cache() -> None:
    """Bring scitex-template's clone up to date (it fetches), then stamp it.

    Uses only the public API: a copy without ``offline`` refreshes the clone
    first; the copy itself goes to a scratch directory and is discarded.
    """
    from scitex_template import clone_template_from_cache

    started = time.monotonic()
    with _cache_lock(exclusive=True):
        scratch = Path(tempfile.mkdtemp(prefix="scitex-template-refresh-"))
        try:
            for template_id in CACHED_TEMPLATES:
                clone_template_from_cache(template_id, scratch / template_id)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        tmp = _stamp_path().with_suffix(".tmp")
        tmp.write_text(json.dumps({"fetched_at": time.time()}))
        tmp.replace(_stamp_path())
    logger.info("scitex-template cache refreshed in %.1f s", time.monotonic() - started)


# EOF
