#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: config/settings/_session_store.py
"""Where sign-in sessions live: the database, with Redis as an accelerator.

Sessions used to live only in the default Redis cache
(``django.contrib.sessions.backends.cache``). Then any ``cache.clear()`` -- a
script, a management command, a cache bug -- signed every user out. Django's
``RedisCache.clear()`` is ``FLUSHDB``: it ignores ``KEY_PREFIX`` and empties
the whole Redis database, so a key prefix alone does not protect anything.

Now:

- ``SESSION_ENGINE`` is ``cached_db``: every session is written to the
  ``django_session`` table, and the cache only speeds up reads. Losing the
  cache costs one database read per session, not the sign-in.
- The accelerator is a separate cache alias, ``sessions``, on its own Redis
  database (``SESSIONS_REDIS_DB``), so clearing the default cache does not
  even drop it.

``SCITEX_HUB_REDIS_SESSIONS_URL`` overrides the derived URL when a deployment
needs another database or server. When Redis is unreachable the hub falls
back to the plain ``db`` engine: there is no shared accelerator then, and a
per-process cache would let a signed-out session live on in other workers.
"""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit, urlunsplit

CACHED_DB_ENGINE = "django.contrib.sessions.backends.cached_db"
DB_ENGINE = "django.contrib.sessions.backends.db"
REDIS_BACKEND = "django.core.cache.backends.redis.RedisCache"

#: The cache alias that holds the session accelerator (``SESSION_CACHE_ALIAS``).
SESSIONS_CACHE_ALIAS = "sessions"
#: The Redis database for sessions. 0 is the default cache and channel layer
#: in the deployed env files, 1 the Celery broker, 2 the channel layer's
#: fallback default.
SESSIONS_REDIS_DB = 3


def _redis_db(url: str) -> int:
    parts = urlsplit(url)
    if "db" in parse_qs(parts.query):
        raise ValueError(
            f"redis URL selects its database with ?db=; put it in the path: {url!r}"
        )
    path = parts.path.strip("/")
    return int(path) if path else 0


def sessions_redis_url(cache_url: str, db: int = SESSIONS_REDIS_DB) -> str:
    """``cache_url`` (same server, same credentials) pointed at database ``db``."""
    _redis_db(cache_url)
    return urlunsplit(urlsplit(cache_url)._replace(path=f"/{db}"))


def redis_caches(cache_url: str, sessions_url: str) -> dict:
    """``CACHES`` for a reachable Redis: the default cache and the sessions one.

    Raises ``ValueError`` when both point at the same Redis database, because a
    default-cache ``clear()`` would then flush the sessions accelerator too.
    """
    same_server = urlsplit(cache_url).netloc == urlsplit(sessions_url).netloc
    if same_server and _redis_db(cache_url) == _redis_db(sessions_url):
        raise ValueError(
            "the sessions cache must use its own Redis database, not the default "
            f"cache's (database {_redis_db(cache_url)})"
        )
    return {
        "default": {
            "BACKEND": REDIS_BACKEND,
            "LOCATION": cache_url,
            "KEY_PREFIX": "scitex_hub",
            "TIMEOUT": 3600,
        },
        SESSIONS_CACHE_ALIAS: {
            "BACKEND": REDIS_BACKEND,
            "LOCATION": sessions_url,
            "KEY_PREFIX": "scitex_hub_sessions",
            # cached_db sets each entry's timeout to the session's own expiry.
            "TIMEOUT": None,
        },
    }


#: Used when Redis is unreachable.
DATABASE_CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "cache_table",
    }
}


def cache_and_session_settings(redis_url: str, redis_ok: bool, sessions_url: str = ""):
    """``(CACHES, SESSION_ENGINE)`` for the shared settings.

    ``sessions_url`` is ``SCITEX_HUB_REDIS_SESSIONS_URL`` (already carrying the
    password); empty means "``redis_url`` on ``SESSIONS_REDIS_DB``".
    """
    if not redis_ok:
        return DATABASE_CACHES, DB_ENGINE
    caches = redis_caches(redis_url, sessions_url or sessions_redis_url(redis_url))
    return caches, CACHED_DB_ENGINE


# EOF
