#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: config/settings/_dev_cache.py
"""The development cache: the shared Redis cache whenever it is reachable.

``settings_shared`` already pings ``SCITEX_HUB_REDIS_URL`` and configures
Redis when it answers. Development used to probe 127.0.0.1:6379 on its own
and replace the cache with a per-process one whenever that address was
closed -- which it always is inside the compose stack, where Redis is the
``redis`` service. API rate limits, idempotency replays and sessions then
split per worker process. Fall back only when the shared probe failed.
"""

from __future__ import annotations

REDIS_BACKEND = "django.core.cache.backends.redis.RedisCache"

LOCAL_CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "scitex-hub-dev",
        "TIMEOUT": 3600,
        "OPTIONS": {"MAX_ENTRIES": 1000},
    }
}


def dev_caches(shared_caches):
    """``(CACHES, SESSION_ENGINE or None)`` for development.

    ``SESSION_ENGINE`` is ``None`` when the shared settings stay as they are.
    """
    if shared_caches.get("default", {}).get("BACKEND") == REDIS_BACKEND:
        return shared_caches, None
    return LOCAL_CACHES, "django.contrib.sessions.backends.db"
