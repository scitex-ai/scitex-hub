"""The test suite's cache, channels and job queue: this process's own memory.

Without this, the settings take any Redis that answers on
``127.0.0.1:6379/1``. On a machine where a Hub runs, that is the Hub's own
server, and a test that calls ``cache.clear()`` empties the whole database
there, waiting background jobs included (2026-12-25).

``SCITEX_HUB_TEST_REDIS=external`` keeps the server the ``SCITEX_HUB_REDIS_URL``
variable names. Only for a server that exists for this job alone (a
workflow's service container), as ``SCITEX_HUB_TEST_POSTGRES=external``.
"""

from __future__ import annotations

import os

MODE_ENV = "SCITEX_HUB_TEST_REDIS"
#: Nothing listens on port 1, so the settings use their fallbacks in memory.
NOWHERE = {
    "SCITEX_HUB_REDIS_URL": "redis://127.0.0.1:1/0",
    "SCITEX_HUB_REDIS_SESSIONS_URL": "",
    "SCITEX_HUB_CELERY_BROKER_URL": "memory://",
}


class RealServer(RuntimeError):
    """The suite would write to a server that is not its own."""


def _is_external() -> bool:
    mode = os.environ.get(MODE_ENV, "memory")
    if mode not in ("memory", "external"):
        raise RuntimeError(f"{MODE_ENV} must be 'memory' or 'external', not {mode!r}")
    return mode == "external"


def provide_test_redis() -> None:
    """Take the address of any real server away. Call before the settings."""
    if not _is_external():
        os.environ.update(NOWHERE)


def servers_in(settings) -> list[str]:
    """The settings that lead to a real server; addresses are left out."""
    found = [
        f"CACHES[{alias!r}]"
        for alias, cache in settings.CACHES.items()
        if "redis" in cache["BACKEND"].lower() or "memcache" in cache["BACKEND"].lower()
    ]
    found += [
        f"CHANNEL_LAYERS[{alias!r}]"
        for alias, layer in getattr(settings, "CHANNEL_LAYERS", {}).items()
        if "redis" in layer["BACKEND"].lower()
    ]
    broker = getattr(settings, "CELERY_BROKER_URL", None) or ""
    if not broker.startswith("memory://"):
        found.append("CELERY_BROKER_URL")
    return found


def refuse_real_servers(settings) -> None:
    """Raise when the settings were read before the addresses were taken away."""
    if _is_external():
        return
    if found := servers_in(settings):
        raise RealServer(
            f"the tests would write to a real server: {', '.join(found)}. "
            "Run pytest with the options of pyproject.toml (-p "
            f"tests._test_postgres), or set {MODE_ENV}=external for a server "
            "that belongs to this run alone."
        )
