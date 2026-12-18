#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A default-cache ``clear()`` must not sign anyone out.

Sessions used to live only in the default Redis cache, so one ``cache.clear()``
in a proof script signed every dev user out. Now they persist in
``django_session`` (``cached_db``) and the accelerator sits under its own cache
alias (config/settings/_session_store.py).

Real URLconf, real ORM, real sessions, real cache backends; no mocks. The
``cached_db`` tests pin two local-memory caches, because CI has no Redis and
the configured settings then use the plain ``db`` engine.
"""

from __future__ import annotations

from importlib import import_module

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from django.core.cache import caches
from django.test import Client, override_settings

from config.settings._session_store import (
    CACHED_DB_ENGINE,
    DB_ENGINE,
    SESSIONS_CACHE_ALIAS,
)

pytestmark = [pytest.mark.security, pytest.mark.django_db]

PASSWORD = "Session-Horse-Battery-51"  # pragma: allowlist secret
PROBE = "/healthz/"

SPLIT_CACHES = override_settings(
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "session-test-default",
        },
        SESSIONS_CACHE_ALIAS: {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "session-test-sessions",
        },
    },
    SESSION_ENGINE=CACHED_DB_ENGINE,
    SESSION_CACHE_ALIAS=SESSIONS_CACHE_ALIAS,
)


def _signed_in_client() -> Client:
    User.objects.create_user("session-keeper", password=PASSWORD)
    client = Client()
    assert client.login(username="session-keeper", password=PASSWORD)
    return client


def _authenticated(client: Client) -> bool:
    return client.get(PROBE).wsgi_request.user.is_authenticated


def test_configured_engine_persists_sessions_in_the_database():
    # Arrange
    persistent = {CACHED_DB_ENGINE, DB_ENGINE}
    # Act
    engine = settings.SESSION_ENGINE
    # Assert
    assert engine in persistent


def test_configured_session_cache_is_not_the_default_alias():
    # Arrange
    default_alias = "default"
    # Act
    alias = settings.SESSION_CACHE_ALIAS
    # Assert
    assert alias != default_alias


def test_sessions_app_is_installed():
    # Arrange
    app = "django.contrib.sessions"
    # Act
    installed = settings.INSTALLED_APPS
    # Assert
    assert app in installed


def test_configured_session_survives_default_cache_clear():
    # Arrange
    client = _signed_in_client()
    # Act
    caches["default"].clear()
    # Assert
    assert _authenticated(client)


@SPLIT_CACHES
def test_cached_db_session_survives_default_cache_clear():
    # Arrange
    client = _signed_in_client()
    # Act
    caches["default"].clear()
    # Assert
    assert _authenticated(client)


@SPLIT_CACHES
def test_cached_db_accelerator_survives_default_cache_clear():
    # Arrange
    client = _signed_in_client()
    key = client.session.session_key
    store = import_module(CACHED_DB_ENGINE).SessionStore
    # Act
    caches["default"].clear()
    # Assert
    assert caches[SESSIONS_CACHE_ALIAS].get(store.cache_key_prefix + key) is not None


@SPLIT_CACHES
def test_cached_db_session_survives_losing_its_accelerator():
    # Arrange
    client = _signed_in_client()
    # Act
    caches["default"].clear()
    caches[SESSIONS_CACHE_ALIAS].clear()
    # Assert
    assert _authenticated(client)


@SPLIT_CACHES
def test_cached_db_writes_the_session_row():
    # Arrange
    client = _signed_in_client()
    # Act
    key = client.session.session_key
    # Assert
    assert Session.objects.filter(session_key=key).exists()


@SPLIT_CACHES
def test_cached_db_sign_out_still_signs_out():
    # Arrange
    client = _signed_in_client()
    # Act
    client.logout()
    # Assert
    assert not _authenticated(client)
