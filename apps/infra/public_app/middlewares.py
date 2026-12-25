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

A link may carry the language, too (``?lang=ja``): whoever wrote it chose the
language of the page, nothing is guessed from the browser. It holds for that page
and the ones after it until the browser is closed, and never against a choice
made in the footer.
"""

from __future__ import annotations

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.utils.cache import patch_cache_control, patch_vary_headers

DEFAULT_LANGUAGE = "en"
LANGUAGE_COOKIE = "django_language"
#: The language a link carried, for as long as the browser is open. It has a cookie
#: of its own, so that it is never taken for the choice made in the footer.
LINK_PARAMETER = "lang"
LINK_COOKIE = "scitex_link_language"
#: These pages have a ``?lang=`` of their own: which of their two texts is shown.
OWN_LINK_LANGUAGE = ("/terms/", "/privacy/", "/cookies/", "/tokushoho")


def deployment_language() -> str:
    """The deployment's default (``SCITEX_HUB_DEFAULT_LANGUAGE``; English)."""
    return getattr(settings, "SCITEX_HUB_DEFAULT_LANGUAGE", "") or DEFAULT_LANGUAGE


class EnglishDefaultLanguageMiddleware:
    """Pin to the deployment's default language until the user picks one.

    The default is English unless the deployment sets
    ``SCITEX_HUB_DEFAULT_LANGUAGE`` (a Japanese deployment: "ja"). A
    browser's Accept-Language is never used; the footer's explicit choice
    (the ``django_language`` cookie) always wins, then a link's ``?lang=``. Only
    a program that calls the API gets the language it asks for.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    @staticmethod
    def _is_outside_call(request: HttpRequest) -> bool:
        """A program that calls the API, not a page of this site that does."""
        return request.path.startswith("/api/v1/") and (
            request.headers.get("Sec-Fetch-Site") != "same-origin"
        )

    @staticmethod
    def _known(language: str | None) -> str:
        return language if language in dict(settings.LANGUAGES) else ""

    def _from_link(self, request: HttpRequest) -> str:
        """The language in the address of a page view, or "". Other requests are left alone."""
        if (
            request.method not in ("GET", "HEAD")
            or request.path.startswith(("/api/", *OWN_LINK_LANGUAGE))
            or request.headers.get("Sec-Fetch-Dest", "document") != "document"
        ):
            return ""
        return self._known(request.GET.get(LINK_PARAMETER, "").lower())

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if self._is_outside_call(request):
            # It says what it wants in Accept-Language and has no page to choose
            # on. Without the header: English, whatever the deployment's pages are.
            return self.get_response(request)
        chosen = request.COOKIES.get(LANGUAGE_COOKIE)
        linked = ""
        if not chosen:
            # No explicit choice: replace the browser preference with the language
            # of the link, else the deployment default (empty = LANGUAGE_CODE, English).
            linked = self._from_link(request)
            language = (
                linked
                or self._known(request.COOKIES.get(LINK_COOKIE))
                or deployment_language()
            )
            request.META["HTTP_ACCEPT_LANGUAGE"] = (
                "" if language == DEFAULT_LANGUAGE else language
            )
        elif chosen == DEFAULT_LANGUAGE:
            # An explicit English choice: the cookie decides; never the browser.
            request.META["HTTP_ACCEPT_LANGUAGE"] = ""
        response = self.get_response(request)
        if getattr(response, "headers", {}).get("Content-Type", "").startswith("text/html"):
            # The language of a page hangs on cookies: no cache may give it to others.
            patch_vary_headers(response, ["Cookie"])
        if linked and request.COOKIES.get(LINK_COOKIE) != linked:
            response.set_cookie(  # without an age: gone when the browser is closed
                LINK_COOKIE, linked, secure=request.is_secure(), httponly=True, samesite="Lax"
            )
        if linked and "no-store" not in response.get("Cache-Control", ""):
            patch_cache_control(response, private=True)
        return response
