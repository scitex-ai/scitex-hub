"""``hub/changes``: the API change log over /api/v1/hub/changes (row #55, API-C002).

* ``GET /api/v1/hub/changes`` — every announced rename or removal (public)

A client learns what is going away, what replaces it and when, without
parsing response headers. The log is built from the same settings the
``LegacyApiDeprecationMiddleware`` reads (``SCITEX_API_DEPRECATIONS`` and
``SCITEX_API_BETA_LAUNCH_DATE``) with the same SDK helper
(``scitex_sdk.app.api_deprecation.load``), so a row and the headers on the
route it describes always agree.

``sunset_date`` is the beta launch date plus the entry's
``sunset_months_after_beta``. While the launch date is unset it is ``null``,
exactly as the legacy route then sends no ``Sunset`` header: a guessed
removal date would be a promise nobody made.

``id`` is a snake_case slug of the successor and the legacy pattern, stable
across restarts and unique per entry.
"""

from __future__ import annotations

import re

from django.conf import settings
from scitex_sdk.app.api_deprecation import add_months, load
from scitex_sdk.app.api_exec import ApiPage
from scitex_sdk.app.api_ops import ApiOperation

_H = __name__
_NON_SLUG = re.compile(r"[^a-z0-9]+")

OPERATIONS = (
    ApiOperation(
        "hub",
        "changes",
        "list",
        f"{_H}:list_changes",
        summary="Announced API renames and removals, with their dates",
        paginated=True,
        default_limit=50,
        max_limit=200,
        public=True,
    ),
)


def slug(successor: str, pattern: str) -> str:
    """``/api/v1/hub/events`` + ``^/api/events/`` -> ``api_v1_hub_events__api_events``."""
    parts = (
        _NON_SLUG.sub("_", text.lower()).strip("_") for text in (successor, pattern)
    )
    return "__".join(parts)


def change_rows() -> list:
    """One ``deprecation`` row per configured legacy family, in settings order."""
    deprecations, beta_launch = load(
        getattr(settings, "SCITEX_API_DEPRECATIONS", ()),
        getattr(settings, "SCITEX_API_BETA_LAUNCH_DATE", None),
    )
    out = []
    for item in deprecations:
        sunset = None
        if beta_launch is not None:
            sunset = add_months(beta_launch, item.sunset_months_after_beta).isoformat()
        out.append(
            {
                "id": slug(item.successor, item.pattern.pattern),
                "kind": "deprecation",
                "legacy_pattern": item.pattern.pattern,
                "successor": item.successor or None,
                "deprecated_date": item.deprecated_at.isoformat(),
                "sunset_date": sunset,
            }
        )
    return out


def list_changes(call) -> ApiPage:
    everything = change_rows()
    page = everything[call.offset : call.offset + call.limit]
    return ApiPage(
        page,
        has_more=call.offset + len(page) < len(everything),
        total=len(everything),
    )
