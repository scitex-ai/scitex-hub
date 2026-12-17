#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/scitex_hub/conftest.py
"""A real local HTTP server speaking the Hub's v1 shapes, for client tests.

The client under test runs unchanged (real ``requests`` transport, real
sockets); only the far end is a small stand-in that answers like the Hub:
problem+json 401 without a key, ``{data, has_more, next_cursor}`` pages, 201
``{data}`` on create, 204 on delete. It records every request so tests can
assert on method, path, headers and body. Env vars are set with yield-based
fixtures (no ``monkeypatch``).
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

KEY = "scitex_test_key"  # pragma: allowlist secret
ME = {
    "id": "6f1c0000-0000-0000-0000-000000000000",
    "username": "alice",
    "full_name": "Alice",
    "email": "alice@example.org",
    "plan": "free",
    "is_staff": False,
    "created_at": "2026-01-01T00:00:00Z",
    "credential": {"via": "token", "scopes": ["*"], "token_id": "sk_ab12"},
}
UNAUTHENTICATED = {
    "type": "https://scitex.ai/problems/api.unauthenticated",
    "title": "Unauthenticated",
    "status": 401,
    "detail": "a valid token is required.",
    "code": "api.unauthenticated",
    "errors": [],
    "link": "/accounts/settings/api-keys/",
}


def _project(n: int) -> dict:
    return {
        "id": f"alice~p{n}",
        "handle": f"alice/p{n}",
        "uid": f"prj_{n:032x}",
        "name": f"p{n}",
        "description": "",
        "visibility": "private",
        "owner": "alice",
        "role": "owner",
        "web_url": f"/alice/p{n}/",
        "clone_urls": {"https": None, "ssh": None},
    }


class StubHub:
    """Records requests; answers ``/api/v1/hub/{users,projects}`` like the Hub."""

    def __init__(self, n_projects: int = 3, page: int = 2):
        self.requests: list[dict] = []
        self.projects = [_project(i) for i in range(n_projects)]
        self.page = page
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # quiet
                pass

            def _answer(self, status, body=None, ctype="application/json"):
                raw = b"" if body is None else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _handle(self):
                url = urlsplit(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                stub.requests.append(
                    {
                        "method": self.command,
                        "path": url.path,
                        "query": parse_qs(url.query),
                        "headers": dict(self.headers),
                        "body": json.loads(raw) if raw else None,
                    }
                )
                if self.headers.get("Authorization") != f"Bearer {KEY}":
                    return self._answer(
                        401, UNAUTHENTICATED, "application/problem+json"
                    )
                return stub.route(self, url)

            do_GET = do_POST = do_PATCH = do_DELETE = _handle

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def route(self, h, url):
        path, query = url.path, parse_qs(url.query)
        if path == "/api/v1/hub/users/me" and h.command == "GET":
            return h._answer(200, {"data": ME})
        if path == "/api/v1/hub/projects" and h.command == "GET":
            offset = int((query.get("cursor") or ["0"])[0])
            rows = self.projects[offset : offset + self.page]
            more = offset + self.page < len(self.projects)
            return h._answer(
                200,
                {
                    "data": rows,
                    "has_more": more,
                    "next_cursor": str(offset + self.page) if more else None,
                },
            )
        if path == "/api/v1/hub/projects" and h.command == "POST":
            body = self.requests[-1]["body"] or {}
            return h._answer(201, {"data": {**_project(99), "name": body["name"]}})
        if path.startswith("/api/v1/hub/projects/") and path.endswith("/rename"):
            body = self.requests[-1]["body"] or {}
            return h._answer(200, {"data": {"handle": f"alice/{body['name']}"}})
        if path == "/api/v1/hub/projects/reset" and h.command == "POST":
            body = self.requests[-1]["body"] or {}
            return h._answer(200, {"data": {"dry_run": bool(body.get("dry_run"))}})
        if path.startswith("/api/v1/hub/projects/"):
            pid = path.rsplit("/", 1)[1]
            match = [p for p in self.projects if pid in (p["id"], p["uid"])]
            if not match:
                return h._answer(404, {"status": 404, "code": "api.not_found"})
            if h.command == "GET":
                return h._answer(200, {"data": match[0]})
            if h.command == "DELETE":
                return h._answer(204)
        return h._answer(404, {"status": 404, "code": "api.not_found"})

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


def _set_env(values: dict) -> dict:
    prior = {k: os.environ.get(k) for k in values}
    for k, v in values.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    return prior


@pytest.fixture
def clean_hub_env(tmp_path) -> Iterator[None]:
    """No server/credential env, and a HOME without a cached token or config."""
    names = (
        "SCITEX_HUB_URL",
        "SCITEX_HUB_TOKEN",
        "SCITEX_HUB_API_KEY",
        "SCITEX_API_KEY",
        "SCITEX_API_TOKEN",
        "SCITEX_API_URL",
        "SCITEX_HUB_CONFIG",
        "SCITEX_HUB_IS_ON_SITE",
        "SCITEX_DIR",
    )
    prior = _set_env({**dict.fromkeys(names), "HOME": str(tmp_path)})
    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        yield
    finally:
        os.chdir(cwd)
        _set_env(prior)


@pytest.fixture
def stub_hub(clean_hub_env) -> Iterator[StubHub]:
    """A running :class:`StubHub`, with ``SCITEX_HUB_URL`` pointing at it."""
    with StubHub() as hub:
        prior = _set_env({"SCITEX_HUB_URL": hub.url})
        try:
            yield hub
        finally:
            _set_env(prior)


@pytest.fixture
def stub_hub_with_key(stub_hub) -> Iterator[StubHub]:
    """:func:`stub_hub` plus ``SCITEX_HUB_TOKEN`` set to the accepted key."""
    prior = _set_env({"SCITEX_HUB_TOKEN": KEY})
    try:
        yield stub_hub
    finally:
        _set_env(prior)


@pytest.fixture
def v1_server_me(stub_hub_with_key) -> str:
    """The URL of a stub hub that answers ``users/me`` for the test key."""
    return stub_hub_with_key.url


# EOF
