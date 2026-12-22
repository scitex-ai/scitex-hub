# -*- coding: utf-8 -*-
# File: config/keeper_review.py
"""The keeper review page, with a plain "not connected" state.

scitex-security's review view (scitex_security._django.review) answers a bare
503 text when it has no way to reach the keeper. On scitex.ai that is the
normal state until the operator has set up the review account on the keeper
host, so the hub says so in a page instead: what is missing, and where it is
configured. Everything else -- access control, the queue, approve and refuse
-- is the package's view, unchanged.
"""

from __future__ import annotations

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from scitex_security._django.review import review_view


def keeper_connected() -> bool:
    """True when the package's view has a relay or a socket to use."""
    return bool(
        getattr(settings, "SCITEX_SECURITY_KEEPER_REVIEW_RELAY", None)
        or getattr(settings, "SCITEX_SECURITY_KEEPER_REVIEW_SOCKET", None)
    )


def review(request: HttpRequest, **kwargs) -> HttpResponse:
    """Hand the request to the package, unless the keeper is not configured.

    Only an active superuser learns that state; anyone else gets the
    package's own 403, so the page reveals nothing to other accounts.
    """
    operator = request.user.is_active and request.user.is_superuser
    if operator and not keeper_connected():
        return render(request, "keeper/not_connected.html", status=503)
    return review_view(request, **kwargs)


# EOF
