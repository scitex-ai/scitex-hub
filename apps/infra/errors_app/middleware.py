"""Expose the current request to the error handler for the request's duration.

Any ERROR logged while the view runs -- by any logger, not only
``django.request`` -- is then stored with its method, path (no query string),
user id and app. Nothing is read from the request here; the handler reads it
lazily and only when an error is actually emitted.
"""

from __future__ import annotations

from .context import reset_request, set_request


class ErrorContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = set_request(request)
        try:
            return self.get_response(request)
        finally:
            reset_request(token)
