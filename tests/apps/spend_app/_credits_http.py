"""Real-HTTP helpers for the billing tests: a live Django server and a signed-in client.

The requests go over a real socket to a real Django server thread (pytest-django's
``LiveServer``), through the full middleware stack including CSRF, exactly as a
browser's would. Nothing is mocked.

The fixture is NOT pytest-django's ``live_server``: tests/conftest.py skips every
test that requests ``live_server`` in the headless gate, because those are the
Playwright tests. These tests launch no browser, so they must run in that gate.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import time

import pytest
import requests
from django.conf import settings
from django.test import Client

_CSRF_INPUT = re.compile(r'name="csrfmiddlewaretoken" value="([^"]+)"')


@pytest.fixture
def real_http_server(transactional_db):
    """A Django server on a real localhost port for the duration of one test."""
    live_server_helper = pytest.importorskip("pytest_django.live_server_helper")
    LiveServer = live_server_helper.LiveServer

    server = LiveServer("localhost")
    try:
        yield server
    finally:
        server.stop()


class SignedInHttp:
    """A ``requests`` session carrying a real Django login for ``user``.

    CSRF is the real check: the session holds a CSRF cookie and every POST
    sends the matching token, which is what a browser does after rendering a
    form. (An unmasked 32-character secret is a valid form token in Django.)
    """

    def __init__(self, base_url: str, user=None):
        from django.middleware.csrf import _get_new_csrf_string

        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()
        self.csrf = _get_new_csrf_string()
        self.session.cookies.set(settings.CSRF_COOKIE_NAME, self.csrf)
        if user is not None:
            login = Client()
            login.force_login(user)
            name = settings.SESSION_COOKIE_NAME
            self.session.cookies.set(name, login.cookies[name].value)

    def get(self, path: str, **kwargs) -> requests.Response:
        kwargs.setdefault("allow_redirects", False)
        kwargs.setdefault("timeout", 60)
        kwargs.setdefault("headers", {"Accept-Language": "en"})
        return self.session.get(self.base_url + path, **kwargs)

    def post(self, action: str, data: dict | None = None) -> requests.Response:
        return self.session.post(
            self.base_url + action,
            data={"csrfmiddlewaretoken": self.csrf, **(data or {})},
            headers={"Referer": self.base_url + "/", "Accept-Language": "en"},
            allow_redirects=False,
            timeout=60,
        )

    def form_token_on(self, path: str) -> str:
        """The CSRF token a rendered page embeds (proves the page has a form)."""
        match = _CSRF_INPUT.search(self.get(path).text)
        return match.group(1) if match else ""


def signed_webhook(payload: dict, secret: str) -> tuple[bytes, dict]:
    """``(body, headers)`` signed exactly as Stripe signs a delivery (v1 scheme)."""
    body = json.dumps(payload).encode()
    timestamp = int(time.time())
    digest = hmac.new(
        secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256
    ).hexdigest()
    return body, {
        "Stripe-Signature": f"t={timestamp},v1={digest}",
        "Content-Type": "application/json",
    }


__all__ = ["SignedInHttp", "real_http_server", "signed_webhook"]
