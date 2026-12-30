"""The request being served by this thread/task, for records logged during it."""

from __future__ import annotations

import contextvars

_request: contextvars.ContextVar = contextvars.ContextVar(
    "errors_app_request", default=None
)


def current_request():
    return _request.get()


def set_request(request) -> contextvars.Token:
    return _request.set(request)


def reset_request(token: contextvars.Token) -> None:
    _request.reset(token)
