#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Sessions persist in the database; the Redis accelerator has its own database.

Django's ``RedisCache.clear()`` is ``FLUSHDB`` and ignores ``KEY_PREFIX``, so
the only way a default-cache ``clear()`` leaves the session accelerator alone
is a separate Redis database.
"""

import pytest

from config.settings._session_store import (
    CACHED_DB_ENGINE,
    DB_ENGINE,
    SESSIONS_CACHE_ALIAS,
    SESSIONS_REDIS_DB,
    cache_and_session_settings,
    redis_caches,
    sessions_redis_url,
)

CACHE_URL = "redis://:pw@redis:6379/0"  # pragma: allowlist secret


def test_sessions_url_keeps_server_and_credentials_on_its_own_database():
    # Arrange
    cache_url = CACHE_URL
    # Act
    url = sessions_redis_url(cache_url)
    # Assert
    assert (
        url == f"redis://:pw@redis:6379/{SESSIONS_REDIS_DB}"
    )  # pragma: allowlist secret


def test_sessions_url_from_a_url_without_a_database():
    # Arrange
    cache_url = "redis://redis:6379"
    # Act
    url = sessions_redis_url(cache_url)
    # Assert
    assert url == f"redis://redis:6379/{SESSIONS_REDIS_DB}"


def test_database_in_the_query_string_is_refused():
    # Arrange
    cache_url = "redis://redis:6379?db=0"
    # Act
    with pytest.raises(ValueError) as refused:
        sessions_redis_url(cache_url)
    # Assert
    assert "db=" in str(refused.value)


def test_sessions_on_the_default_cache_database_is_refused():
    # Arrange
    same = "redis://redis:6379/0"
    # Act
    with pytest.raises(ValueError) as refused:
        redis_caches(same, same)
    # Assert
    assert "own Redis database" in str(refused.value)


def test_reachable_redis_uses_cached_db():
    # Arrange
    redis_ok = True
    # Act
    _caches, engine = cache_and_session_settings(CACHE_URL, redis_ok)
    # Assert
    assert engine == CACHED_DB_ENGINE


def test_reachable_redis_gives_the_sessions_alias_its_own_database():
    # Arrange
    redis_ok = True
    # Act
    caches, _engine = cache_and_session_settings(CACHE_URL, redis_ok)
    # Assert
    assert caches[SESSIONS_CACHE_ALIAS]["LOCATION"].endswith(f"/{SESSIONS_REDIS_DB}")


def test_explicit_sessions_url_wins():
    # Arrange
    explicit = "redis://sessions-host:6379/5"
    # Act
    caches, _engine = cache_and_session_settings(CACHE_URL, True, explicit)
    # Assert
    assert caches[SESSIONS_CACHE_ALIAS]["LOCATION"] == explicit


def test_unreachable_redis_keeps_sessions_in_the_database():
    # Arrange
    redis_ok = False
    # Act
    _caches, engine = cache_and_session_settings(CACHE_URL, redis_ok)
    # Assert
    assert engine == DB_ENGINE
