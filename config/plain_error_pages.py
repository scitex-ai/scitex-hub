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

The hub's pages are templates (``404.html`` extends the full site layout), so
rendering one can itself fail: a broken URL name, a context processor that
needs the database. Such a failure is logged and the visitor gets a static
page built without the template engine, never the technical page about the
rendering error.
"""

from __future__ import annotations

import logging
import os

from django.conf import settings
from django.http import Http404, HttpResponseNotFound
from django.views import defaults
from django.views.debug import ExceptionReporter

TECHNICAL_PAGES_ENV = "SCITEX_HUB_TECHNICAL_ERROR_PAGES"

logger = logging.getLogger(__name__)

STATIC_PAGE = (
    "<!DOCTYPE html>\n"
    '<html lang="en"><head><meta charset="utf-8">'
    "<title>{title} - SciTeX</title></head>\n"
    '<body style="font-family: sans-serif; max-width: 600px; '
    'margin: 60px auto; padding: 0 16px; text-align: center">\n'
    "<h1>{title}</h1>\n<p>{detail}</p>\n"
    '<p><a href="/">Go to the SciTeX home page</a></p>\n'
    "</body></html>\n"
)
NOT_FOUND_PAGE = STATIC_PAGE.format(
    title="Page Not Found",
    detail="The page you are looking for does not exist.",
)
SERVER_ERROR_PAGE = STATIC_PAGE.format(
    title="Server Error",
    detail="Something went wrong on our side. Please try again later.",
)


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
        try:
            return defaults.server_error(self.request).content.decode()
        except Exception:
            logger.exception(
                "The hub's 500 page failed to render; answered the static page"
            )
            return SERVER_ERROR_PAGE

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
            return not_found_page(request, Http404())
        return response

    def process_exception(self, request, exception):
        if isinstance(exception, Http404) and plain_pages_apply():
            return not_found_page(request, exception)
        return None


def not_found_page(request, exception):
    """The hub's 404 page, or the static one when it cannot be rendered."""
    try:
        return defaults.page_not_found(request, exception)
    except Exception:
        logger.exception(
            "The hub's 404 page failed to render; answered the static page"
        )
        return HttpResponseNotFound(NOT_FOUND_PAGE)
