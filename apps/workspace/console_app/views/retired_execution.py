"""The answer of console addresses that no longer have a function.

The addresses and their names stay, so an old bookmark or program gets a clear
answer: a page for a person in a browser, JSON for a program.
"""

from __future__ import annotations

from django.http import JsonResponse
from django.shortcuts import render


def _is_browser_navigation(request) -> bool:
    """A browser opening a page sends ``text/html``; scripts send ``*/*``."""
    accept = request.headers.get("Accept", "")
    return "text/html" in accept and "application/json" not in accept


def retired_execution(request, *args, **kwargs):
    """Answer 410 Gone without touching the request body."""
    if _is_browser_navigation(request):
        response = render(request, "console_app/retired.html", status=410)
    else:
        response = JsonResponse(
            {
                "success": False,
                "error": (
                    "This endpoint has been retired. Run code in the project "
                    "terminal or submit it as a job."
                ),
            },
            status=410,
        )
    response["Vary"] = "Accept"
    return response
