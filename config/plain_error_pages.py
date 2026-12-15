"""Visitors never see Django's technical error pages, even with DEBUG on.

The dev server runs with ``DEBUG=True`` and is reached by outside users and
client demos. Django would answer them with the traceback page (an uncaught
exception: source, settings, Python path) and the URL-pattern listing (an
unmatched path). This middleware gives them the hub's own ``500.html`` and
``404.html`` instead. Nothing else changes: the exception is still logged by
``django.request`` and stored by the errors app, and with ``DEBUG=False``
(production) the middleware does nothing.

A developer who wants the technical pages on a private server sets
``SCITEX_HUB_TECHNICAL_ERROR_PAGES=1``.
"""

from __future__ import annotations

import os

from django.conf import settings
from django.http import Http404
from django.views import defaults
from django.views.debug import ExceptionReporter

TECHNICAL_PAGES_ENV = "SCITEX_HUB_TECHNICAL_ERROR_PAGES"


def plain_pages_apply() -> bool:
    """True when Django would otherwise show a technical page to a visitor."""
    if not settings.DEBUG:
        return False
    return os.getenv(TECHNICAL_PAGES_ENV, "").strip().lower() not in {
        "1",
        "true",
        "yes",
    }


class PlainErrorReporter(ExceptionReporter):
    """Exception reporter whose visitor-facing output is the plain error page.

    Django's ``technical_500_response`` asks the request's reporter for the
    page body; this one answers with the hub's ``500.html`` (HTML clients) or
    one line (everything else). Logging does not go through it.
    """

    def get_traceback_html(self) -> str:
        return defaults.server_error(self.request).content.decode()

    def get_traceback_text(self) -> str:
        return "Server Error (500)\n"


class PlainErrorPagesMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not plain_pages_apply():
            return self.get_response(request)
        request.exception_reporter_class = PlainErrorReporter
        response = self.get_response(request)
        # A path no URL pattern matches never reaches a view, so its 404 is
        # built by the handler (the technical page under DEBUG) rather than
        # passing through process_exception below.
        if (
            response.status_code == 404
            and getattr(request, "resolver_match", None) is None
            and response.get("Content-Type", "").startswith("text/html")
        ):
            return defaults.page_not_found(request, Http404())
        return response

    def process_exception(self, request, exception):
        if isinstance(exception, Http404) and plain_pages_apply():
            return defaults.page_not_found(request, exception)
        return None
