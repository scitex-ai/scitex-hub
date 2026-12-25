"""The assistant pane's own cost for one project and month, from its step log.

Every model round (provider tokens, time) and every app action (time) of the
pane is a ``models.AssistantStep`` row. ``assistant_usage`` totals them so an
app's own monthly measurement (SERI's ``metrics.summary``) can show the AI
pane next to its pipeline steps: as a function for code in the same process,
and as the hub operation ``GET /api/v1/hub/assistant-months/{YYYY-MM|current}
?project=owner/slug`` (apps/infra/hub_api/_assistant_usage.py).
"""

from __future__ import annotations

import datetime as dt
import re

from django.db.models import Count, Exists, OuterRef, Q, Sum
from django.utils import timezone

_MONTH = re.compile(r"^(\d{4})-(\d{2})$")
#: The input tokens of the rounds whose provider says what it had cached:
#: ``cached_tokens`` is a part of these, not of every input token.
#: First in its query: a later total would take the names of these columns.
_CACHE_KNOWN = Sum("input_tokens", filter=Q(cached_tokens__isnull=False))


def month_range(month: str | None) -> tuple[dt.datetime, dt.datetime, str]:
    """``[start, end)`` of ``YYYY-MM`` (default: this month, UTC) and its label."""
    now = timezone.now()
    found = _MONTH.match(month or "")
    if month and not found:
        raise ValueError("month must be YYYY-MM")
    year, number = (int(found[1]), int(found[2])) if found else (now.year, now.month)
    if not 1 <= number <= 12:
        raise ValueError("month must be YYYY-MM")
    start = dt.datetime(year, number, 1, tzinfo=dt.timezone.utc)
    end = dt.datetime(year + number // 12, number % 12 + 1, 1, tzinfo=dt.timezone.utc)
    return start, end, f"{year:04d}-{number:02d}"


def assistant_usage(
    user, project_ref: str, month: str | None = None, *, since=None
) -> dict:
    """Totals of the user's pane steps on ``project_ref`` in ``month``.

    ``since`` is the project's creation: a turn begun before it belongs to an
    earlier project of the same name and is left out as a whole.
    """
    from apps.infra.llm_app.models import AssistantStep

    start, end, label = month_range(month)
    steps = AssistantStep.objects.filter(user=user, project_ref=project_ref)
    rows = steps.filter(created_at__gte=start, created_at__lt=end)
    if since is not None:
        earlier = steps.filter(turn_id=OuterRef("turn_id"), created_at__lt=since)
        rows = rows.filter(~Exists(earlier))
    model = rows.filter(kind=AssistantStep.KIND_MODEL).aggregate(
        rounds=Count("id"),
        failed=Count("id", filter=~Q(status="ok")),
        cache_known_for_tokens=_CACHE_KNOWN,
        input_tokens=Sum("input_tokens"),
        output_tokens=Sum("output_tokens"),
        cached_tokens=Sum("cached_tokens"),
        ms=Sum("duration_ms"),
    )
    # A question to the user is no run, also once it is answered ("confirmed"):
    # the run it allows is a step of its own, perhaps in the next month.
    executions = rows.filter(kind=AssistantStep.KIND_ACTION).exclude(
        status__in=("needs_confirmation", "confirmed")
    )
    actions = executions.aggregate(
        runs=Count("id"),
        failed=Count("id", filter=Q(status__in=("failed", "timeout"))),
        ms=Sum("duration_ms"),
    )
    by_action = {
        row["name"]: {"runs": row["runs"], "ms": row["ms"] or 0}
        for row in executions.values("name").annotate(
            runs=Count("id"), ms=Sum("duration_ms")
        )
    }
    # Per model id (the step's name; the destination is provider:model), so a
    # caller can price the tokens with that model's rates.
    by_model = [
        {
            "model": row["name"],
            "provider": (row["destination"] or "").partition(":")[0],
            "rounds": row["rounds"],
            "input_tokens": row["input_tokens"] or 0,
            "output_tokens": row["output_tokens"] or 0,
            "cached_tokens": row["cached_tokens"] or 0,
            "cache_known_for_tokens": row["cache_known_for_tokens"] or 0,
            "ms": row["ms"] or 0,
        }
        for row in rows.filter(kind=AssistantStep.KIND_MODEL)
        .values("name", "destination")
        .annotate(
            rounds=Count("id"),
            cache_known_for_tokens=_CACHE_KNOWN,
            input_tokens=Sum("input_tokens"),
            output_tokens=Sum("output_tokens"),
            cached_tokens=Sum("cached_tokens"),
            ms=Sum("duration_ms"),
        )
        .order_by("name", "destination")
    ]
    return {
        "project": project_ref,
        "month": label,
        "turns": rows.values("turn_id").distinct().count(),
        "model": {k: v or 0 for k, v in model.items()},
        "by_model": by_model,
        "actions": {k: v or 0 for k, v in actions.items()},
        "by_action": by_action,
    }


# EOF
