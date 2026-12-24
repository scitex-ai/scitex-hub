"""Request-scoped middleware for public_app.

Currently: pin the UI language to English for anonymous visitors who have not
explicitly chosen one, while still honoring the ``django_language`` cookie set
by the footer language switcher.

Why this exists (operator task 2026-09-11): stock ``LocaleMiddleware`` resolves
the request language as session → ``Accept-Language`` → ``LANGUAGE_CODE``, so a
browser advertising ``Accept-Language: ja`` silently rendered the whole landing
in Japanese even though the operator wants English by default and Japanese only
after an explicit selection. This middleware runs BEFORE ``LocaleMiddleware``
and removes the ``Accept-Language`` header whenever the visitor has no
explicit ``django_language`` cookie, forcing the resolution to fall through to
``LANGUAGE_CODE`` (English). A visitor who clicks 日本語 in the footer gets the
cookie and keeps Japanese across subsequent requests.
"""

from __future__ import annotations

from django.conf import settings
from django.http import HttpRequest, HttpResponse

DEFAULT_LANGUAGE = "en"
LANGUAGE_COOKIE = "django_language"


def deployment_language() -> str:
    """The deployment's default (``SCITEX_HUB_DEFAULT_LANGUAGE``; English)."""
    return getattr(settings, "SCITEX_HUB_DEFAULT_LANGUAGE", "") or DEFAULT_LANGUAGE


class EnglishDefaultLanguageMiddleware:
    """Pin to the deployment's default language until the user picks one.

    The default is English unless the deployment sets
    ``SCITEX_HUB_DEFAULT_LANGUAGE`` (a Japanese deployment: "ja"). A
    browser's Accept-Language is never used; the footer's explicit choice
    (the ``django_language`` cookie) always wins. Only a program that calls the
    API gets the language it asks for.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    @staticmethod
    def _is_outside_call(request: HttpRequest) -> bool:
        """A program that calls the API, not a page of this site that does."""
        return request.path.startswith("/api/v1/") and (
            request.headers.get("Sec-Fetch-Site") != "same-origin"
        )

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if self._is_outside_call(request):
            # It says what it wants in Accept-Language and has no page to choose
            # on. Without the header: English, whatever the deployment's pages are.
            return self.get_response(request)
        chosen = request.COOKIES.get(LANGUAGE_COOKIE)
        if not chosen:
            # No explicit choice: replace the browser preference with the
            # deployment default (empty = LANGUAGE_CODE, English).
            default = deployment_language()
            request.META["HTTP_ACCEPT_LANGUAGE"] = (
                "" if default == DEFAULT_LANGUAGE else default
            )
        elif chosen == DEFAULT_LANGUAGE:
            # An explicit English choice: the cookie decides; never the browser.
            request.META["HTTP_ACCEPT_LANGUAGE"] = ""
        return self.get_response(request)
