"""A search for papers of certain years answers papers of those years.

The databases a search asks do not all apply the limits: one of them ignored
``year_min`` and ``year_max`` without a word (dev, 2026-12-25). The search
package asks each of them; this host looks at the finished list, over REST
(:func:`guarded`) and over MCP (:mod:`._hosted_mcp`), whatever answered.

A paper whose year is not known stays: nobody can say that it is outside.
"""

from __future__ import annotations

import functools
import json
from collections.abc import Mapping

OPERATION = "scholar.papers.list"
ROUTE = "api/v1/scholar/papers"


def _number(value) -> int | None:
    try:
        return int(str(value).strip()[:4])
    except (TypeError, ValueError):
        return None


def kept(body, asked: Mapping):
    """*body* without the papers outside the years in *asked*."""
    first, last = _number(asked.get("year_min")), _number(asked.get("year_max"))
    if not isinstance(body, dict) or not isinstance(body.get("data"), list):
        return body
    if first is None and last is None:
        return body

    def fits(paper) -> bool:
        year = _number(paper.get("year")) if isinstance(paper, dict) else None
        return year is None or (
            (first is None or year >= first) and (last is None or year <= last)
        )

    return {**body, "data": [paper for paper in body["data"] if fits(paper)]}


def guarded(pattern):
    """The URL *pattern* of the paper search with :func:`kept` on its answers."""
    view = pattern.callback

    @functools.wraps(view)
    def answer(request, *args, **kwargs):
        response = view(request, *args, **kwargs)
        if (
            request.method == "GET"
            and response.status_code == 200
            and "json" in response.get("Content-Type", "")
        ):
            body = kept(json.loads(response.content), request.GET)
            response.content = json.dumps(body).encode()
        return response

    pattern.callback = answer
    return pattern


__all__ = ["OPERATION", "ROUTE", "guarded", "kept"]


# EOF
