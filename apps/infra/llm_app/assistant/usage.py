"""The assistant pane's own cost for one project and month, from its step log.

Every model round (provider tokens, time) and every app action (time) of the
pane is a ``models.AssistantStep`` row. ``assistant_usage`` totals them so an
app's own monthly measurement (SERI's ``metrics.summary``) can show the AI
pane next to its pipeline steps: as a function for code in the same process,
and as ``GET /apps/llm/api/assistant/usage/?project=owner/slug&month=YYYY-MM``.
"""

from __future__ import annotations

import datetime as dt
import re

from django.db.models import Count, Q, Sum
from django.http import JsonResponse
from django.utils import timezone

_MONTH = re.compile(r"^(\d{4})-(\d{2})$")


def month_range(month: str | None) -> tuple[dt.datetime, dt.datetime, str]:
    """``[start, end)`` of ``YYYY-MM`` (default: this month, UTC) and its label."""
    now = timezone.now()
    found = _MONTH.match(month or "")
    year, number = (int(found[1]), int(found[2])) if found else (now.year, now.month)
    if not 1 <= number <= 12:
        raise ValueError("month must be YYYY-MM")
    start = dt.datetime(year, number, 1, tzinfo=dt.timezone.utc)
    end = dt.datetime(year + number // 12, number % 12 + 1, 1, tzinfo=dt.timezone.utc)
    return start, end, f"{year:04d}-{number:02d}"


def assistant_usage(user, project_ref: str, month: str | None = None) -> dict:
    """Totals of the user's pane steps on ``project_ref`` in ``month``."""
    from apps.infra.llm_app.models import AssistantStep

    start, end, label = month_range(month)
    rows = AssistantStep.objects.filter(
        user=user, project_ref=project_ref, created_at__gte=start, created_at__lt=end
    )
    model = rows.filter(kind=AssistantStep.KIND_MODEL).aggregate(
        rounds=Count("id"),
        failed=Count("id", filter=~Q(status="ok")),
        input_tokens=Sum("input_tokens"),
        output_tokens=Sum("output_tokens"),
        ms=Sum("duration_ms"),
    )
    actions = rows.filter(kind=AssistantStep.KIND_ACTION).aggregate(
        runs=Count("id", filter=~Q(status="needs_confirmation")),
        failed=Count("id", filter=Q(status__in=("failed", "timeout"))),
        ms=Sum("duration_ms"),
    )
    by_action = {
        row["name"]: {"runs": row["runs"], "ms": row["ms"] or 0}
        for row in rows.filter(kind=AssistantStep.KIND_ACTION)
        .exclude(status="needs_confirmation")
        .values("name")
        .annotate(runs=Count("id"), ms=Sum("duration_ms"))
    }
    return {
        "project": project_ref,
        "month": label,
        "turns": rows.values("turn_id").distinct().count(),
        "model": {k: v or 0 for k, v in model.items()},
        "actions": {k: v or 0 for k, v in actions.items()},
        "by_action": by_action,
    }


def api_assistant_usage(request):
    """GET: the pane's usage on one of the user's own projects (owner/slug)."""
    from apps.infra.llm_app.assistant.actions import resolve_project

    if not request.user.is_authenticated:
        return JsonResponse({"success": False, "error": "login required"}, status=401)
    if request.method != "GET":
        return JsonResponse({"success": False, "error": "use GET"}, status=405)
    project = resolve_project(request.user, request.GET.get("project", ""))
    if project is None:
        return JsonResponse({"success": False, "error": "no such project"}, status=404)
    try:
        data = assistant_usage(
            request.user,
            f"{project.owner.username}/{project.slug}",
            request.GET.get("month"),
        )
    except ValueError as exc:
        return JsonResponse({"success": False, "error": str(exc)}, status=400)
    response = JsonResponse({"success": True, **data})
    response["Cache-Control"] = "no-store"
    return response


# EOF
