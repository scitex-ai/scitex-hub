#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Dev keeps the shared Redis cache whenever the shared settings reached it.

Rate limits, idempotency replays and sessions live in the default cache. A
per-process cache splits them by worker, so dev must only fall back to one
when Redis is genuinely unreachable at ``SCITEX_HUB_REDIS_URL`` -- not merely
absent from 127.0.0.1, which is never where the compose service listens.
"""

from config.settings._dev_cache import dev_caches

REDIS = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": "redis://redis:6379/1",
    }
}
DATABASE = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "cache_table",
    }
}


def test_shared_redis_cache_is_kept():
    # Arrange
    shared = REDIS
    # Act
    caches, _session_engine = dev_caches(shared)
    # Assert
    assert caches == REDIS


def test_shared_redis_keeps_the_shared_session_engine():
    # Arrange
    shared = REDIS
    # Act
    _caches, session_engine = dev_caches(shared)
    # Assert
    assert session_engine is None


def test_unreachable_redis_falls_back_to_local_memory():
    # Arrange
    shared = DATABASE
    # Act
    caches, _session_engine = dev_caches(shared)
    # Assert
    assert caches["default"]["BACKEND"] == (
        "django.core.cache.backends.locmem.LocMemCache"
    )


def test_unreachable_redis_keeps_sessions_in_the_database():
    # Arrange
    shared = DATABASE
    # Act
    _caches, session_engine = dev_caches(shared)
    # Assert
    assert session_engine == "django.contrib.sessions.backends.db"
