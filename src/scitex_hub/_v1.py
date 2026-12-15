#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: src/scitex_hub/_v1.py
"""Client side of the Hub's v1 API (``/api/v1/hub/...``).

The request for an operation is derived from its id by the SDK grammar
(:func:`scitex_sdk.app.api_client.request_for`): ``hub.projects.list`` is
``GET /api/v1/hub/projects``, ``hub.projects.delete`` with ``project_id`` is
``DELETE /api/v1/hub/projects/{project_id}``, and so on. This module adds what
the Hub client needs on top of that grammar:

* the server from :func:`scitex_hub._config._url.hub_url`;
* the client's credential chain (on-site signature, ``SCITEX_HUB_TOKEN``, the
  cached login token, ``SCITEX_HUB_API_KEY``, then the SDK's
  ``SCITEX_API_KEY``) as ``Authorization: Bearer``. With no credential the
  request is still sent, so the server's own 401 explains what to do;
* a fresh ``Idempotency-Key`` on every write;
* cursor pagination (:func:`call_all`);
* problem+json answers raised as :class:`HubApiError` with a readable message.

Every operation id the client calls is listed in :data:`OPERATIONS_CALLED`;
:func:`call` refuses any other, and a contract test checks the list against
the server's descriptor (``apps.infra.hub_api.OPERATIONS``) so the client
cannot drift from the server again.
"""

from __future__ import annotations

import json
import os
import platform
import uuid
from typing import Any, Callable, Optional


from ._config._url import hub_url

#: Every v1 operation this package calls -> the inputs it may send (the item
#: id, e.g. ``project_id``, included). Add an entry here before calling one.
OPERATIONS_CALLED: dict[str, tuple[str, ...]] = {
    "hub.users.get": ("user_id",),
    "hub.projects.list": ("q", "limit", "cursor"),
    "hub.projects.get": ("project_id",),
    "hub.projects.create": (
        "name",
        "description",
        "visibility",
        "is_app",
        "app_category",
    ),
    "hub.projects.update": ("project_id", "description", "visibility"),
    "hub.projects.delete": ("project_id", "confirm"),
}

#: SDK-wide key variables, read after the Hub's own credential chain.
SDK_KEY_ENVS = ("SCITEX_API_KEY", "SCITEX_API_TOKEN")

#: Upper bound on pages :func:`call_all` follows (a guard, not a limit users hit).
MAX_PAGES = 1000


#: verb -> (method, on an item?) — the CRUD part of the scitex-sdk operation
#: grammar (``scitex_sdk.app.api_ops.CRUD_VERBS``), which 0.19.x does not
#: depend on.
_CRUD_VERBS = {
    "list": ("GET", False),
    "get": ("GET", True),
    "create": ("POST", False),
    "update": ("PATCH", True),
    "delete": ("DELETE", True),
}


def request_for(operation_id: str, params: dict) -> tuple:
    """``(method, path, query, body)`` for a CRUD operation id."""
    from urllib.parse import quote

    package, resource, verb = operation_id.split(".")
    inputs = dict(params)
    method, on_item = _CRUD_VERBS[verb]
    segments = ["api", "v1", package, resource]
    if on_item:
        id_param = f"{resource[:-1] if resource.endswith('s') else resource}_id"
        segments.append(quote(str(inputs.pop(id_param)), safe=""))
    path = "/" + "/".join(segments)
    if method == "GET":
        return method, path, inputs, None
    return method, path, {}, inputs


class HubApiError(RuntimeError):
    """A non-2xx answer from the Hub (problem+json when the server sent one)."""

    def __init__(self, status: int, body: Any, server: str = ""):
        self.status = status
        self.body = body
        problem = body if isinstance(body, dict) else {}
        self.code = str(problem.get("code") or "")
        self.detail = str(
            problem.get("detail") or problem.get("title") or str(body or "")[:300]
        ).strip()
        link = str(problem.get("link") or "")
        if link.startswith("/") and server:
            link = server + link
        self.link = link
        self.errors = problem.get("errors") or []
        head = (f"HTTP {status}" if status else "Connection failed") + (
            f" {self.code}" if self.code else ""
        )
        message = f"{head}: {self.detail}" if self.detail else head
        for item in self.errors:
            if isinstance(item, dict) and item.get("field"):
                message += f"\n  - {item['field']}: {item.get('message', '')}"
        if link:
            message += f"\n  See: {link}"
        super().__init__(message)

    def as_dict(self) -> dict:
        """JSON-friendly form for ``--json`` output and MCP tool results."""
        return {
            "success": False,
            "error": str(self),
            "status": self.status,
            "code": self.code,
            "detail": self.detail,
            "link": self.link or None,
        }


def user_agent() -> str:
    """``scitex-hub/<version> python/<x.y.z>`` (the edge refuses anonymous UAs)."""
    from . import __version__

    return f"scitex-hub/{__version__} python/{platform.python_version()}"


def auth_headers() -> dict[str, str]:
    """Credential headers for one request; empty when none is configured."""
    from ._mcp_tools.api import _get_config, credential_headers

    headers = credential_headers(_get_config())
    if "Authorization" not in headers and not any(
        k.lower().startswith("x-scitex-onsite") for k in headers
    ):
        key = next((os.environ[k] for k in SDK_KEY_ENVS if os.environ.get(k)), "")
        if key:
            headers["Authorization"] = f"Bearer {key}"
    return headers


def _send(method: str, url: str, headers: dict, query: dict, body) -> tuple:
    """Default transport: ``requests``; returns ``(status, text)``."""
    import requests

    try:
        response = requests.request(
            method,
            url,
            headers=headers,
            params=query or None,
            data=None if body is None else json.dumps(body),
            timeout=60,
        )
    except (requests.ConnectionError, requests.Timeout) as exc:
        raise HubApiError(0, {"detail": f"cannot reach {url} ({exc})"}) from None
    return response.status_code, response.text


def _query_value(value):
    return json.dumps(value) if isinstance(value, (bool, dict, list)) else value


def call(
    operation_id: str,
    *,
    server: Optional[str] = None,
    transport: Optional[Callable[..., tuple]] = None,
    **params,
) -> Any:
    """Run one v1 operation and return the decoded answer (``None`` for 204).

    Raises :class:`HubApiError` for a non-2xx answer and :class:`ValueError`
    for an operation id not in :data:`OPERATIONS_CALLED`.
    """
    if operation_id not in OPERATIONS_CALLED:
        raise ValueError(f"{operation_id!r} is not in scitex_hub._v1.OPERATIONS_CALLED")
    inputs = {k: v for k, v in params.items() if v is not None}
    unknown = sorted(set(inputs) - set(OPERATIONS_CALLED[operation_id]))
    if unknown:
        raise ValueError(f"{operation_id} does not take {', '.join(unknown)}")
    base = hub_url(server)
    method, path, query, body = request_for(operation_id, inputs)
    headers = {
        "Accept": "application/json",
        "User-Agent": user_agent(),
        **auth_headers(),
    }
    if method != "GET":
        headers["Idempotency-Key"] = str(uuid.uuid4())
        headers["Content-Type"] = "application/json"
        body = body or {}
    send = transport if transport is not None else _send
    status, text = send(
        method,
        base + path,
        headers,
        {k: _query_value(v) for k, v in (query or {}).items()},
        body if method != "GET" else None,
    )
    try:
        payload = json.loads(text) if text else None
    except ValueError:
        payload = text
    if status >= 400:
        raise HubApiError(status, payload, server=base)
    return payload


def call_data(operation_id: str, **kwargs) -> Any:
    """:func:`call`, unwrapped from the ``{"data": ...}`` envelope."""
    payload = call(operation_id, **kwargs)
    if isinstance(payload, dict) and "data" in payload:
        return payload["data"]
    return payload


def call_all(operation_id: str, *, limit: Optional[int] = None, **kwargs) -> list:
    """Every row of a paginated list operation, following ``next_cursor``.

    ``limit`` caps the total number of rows returned (``None`` = all).
    """
    rows: list = []
    cursor = None
    for _ in range(MAX_PAGES):
        payload = call(operation_id, cursor=cursor, **kwargs)
        page = payload.get("data", []) if isinstance(payload, dict) else []
        rows.extend(page)
        if limit is not None and len(rows) >= limit:
            return rows[:limit]
        cursor = payload.get("next_cursor") if isinstance(payload, dict) else None
        if not (isinstance(payload, dict) and payload.get("has_more") and cursor):
            return rows
    return rows


__all__ = [
    "HubApiError",
    "OPERATIONS_CALLED",
    "auth_headers",
    "call",
    "call_all",
    "call_data",
    "user_agent",
]

# EOF
