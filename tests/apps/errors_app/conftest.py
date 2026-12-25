"""Fixtures for the error store: an isolated logger wired to a synchronous
ErrorStoreHandler, a private in-memory cache and an in-memory outbox."""

from __future__ import annotations

import logging
import time
from types import SimpleNamespace

import pytest


@pytest.fixture
def store_settings(settings):
    """Prod-like notification settings with a fresh cache and outbox."""
    from django.core import mail
    from django.core.cache import cache

    from apps.infra.errors_app import scrub

    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": f"errors-app-test-{time.monotonic_ns()}",
        }
    }
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.ADMINS = [("Ops", "dev@example.com")]
    settings.SERVER_EMAIL = "no-reply@example.com"
    settings.SITE_URL = "https://hub.example.com"
    settings.ERRORS_NOTIFY_ENABLED = True
    cache.clear()
    mail.outbox = []
    scrub.reset_setting_literals()
    yield settings
    scrub.reset_setting_literals()


@pytest.fixture
def capture(store_settings):
    """A logger whose ERRORs go straight into the store (no writer thread)."""
    from apps.infra.errors_app.handler import ErrorStoreHandler

    logger = logging.getLogger(f"tests.errors_app.{time.monotonic_ns()}")
    logger.propagate = False
    logger.setLevel(logging.DEBUG)
    handler = ErrorStoreHandler(synchronous=True, enabled=True)
    logger.addHandler(handler)
    yield logger
    logger.removeHandler(handler)


def fake_user(pk: int):
    return SimpleNamespace(pk=pk, is_authenticated=True)


def raise_and_log(logger, exc: Exception, message: str = "operation failed"):
    try:
        raise exc
    except Exception:
        logger.exception(message)
