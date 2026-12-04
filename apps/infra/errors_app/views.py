"""Staff-only error pages: list, detail, and resolve / ignore / reopen.

Access needs ``is_staff`` and the model permission (``view_errorgroup`` to
read, ``change_errorgroup`` to act). The ``scitex-admin`` superuser has both.
Everyone else -- anonymous visitors included -- gets 404, as for the admin
index, so the page's existence is not disclosed. Staff MFA
(card hub-staff-2fa-totp-required-20261204) wraps these views when it lands.
"""

from __future__ import annotations

from functools import wraps

from django.core.paginator import Paginator
from django.db.models import Exists, OuterRef
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from .models import ErrorEvent, ErrorGroup

_HAS_REQUEST_CONTEXT = Exists(
    ErrorEvent.objects.filter(group=OuterRef("pk")).exclude(request_path="")
)

SORTS = {"recent": "-last_seen", "frequent": "-count", "new": "-first_seen"}
PAGE_SIZE = 50


def staff_permission_required(perm: str):
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            user = request.user
            if not (
                user.is_authenticated
                and user.is_active
                and user.is_staff
                and user.has_perm(perm)
            ):
                raise Http404
            return view(request, *args, **kwargs)

        return wrapped

    return decorator


@require_GET
@staff_permission_required("errors_app.view_errorgroup")
def error_list(request):
    sort = request.GET.get("sort", "recent")
    status = request.GET.get("status", ErrorGroup.Status.OPEN)
    source = request.GET.get("source", "")
    # "Affected users" only means something for errors raised while serving a
    # request; for a background task or a management command there is no
    # user to count, and the page shows a dash instead of a misleading 0.
    groups = ErrorGroup.objects.annotate(has_request=_HAS_REQUEST_CONTEXT)
    if status in ErrorGroup.Status.values:
        groups = groups.filter(status=status)
    else:
        status = "all"
    if source:
        groups = groups.filter(source=source)
    groups = groups.order_by(SORTS.get(sort, "-last_seen"), "-pk")
    page = Paginator(groups, PAGE_SIZE).get_page(request.GET.get("page"))
    return render(
        request,
        "errors_app/list.html",
        {
            "page": page,
            "sort": sort,
            "status": status,
            "source": source,
            "statuses": ["open", "resolved", "ignored", "all"],
            "sorts": list(SORTS),
            "sources": ErrorGroup.objects.values_list("source", flat=True)
            .distinct()
            .order_by("source"),
        },
    )


@require_GET
@staff_permission_required("errors_app.view_errorgroup")
def error_detail(request, pk: int):
    group = get_object_or_404(
        ErrorGroup.objects.annotate(has_request=_HAS_REQUEST_CONTEXT), pk=pk
    )
    events = list(group.events.all()[:20])
    return render(
        request,
        "errors_app/detail.html",
        {
            "group": group,
            "latest": events[0] if events else None,
            "events": events,
            "can_change": request.user.has_perm("errors_app.change_errorgroup"),
        },
    )


ACTIONS = {
    "resolve": ErrorGroup.Status.RESOLVED,
    "ignore": ErrorGroup.Status.IGNORED,
    "reopen": ErrorGroup.Status.OPEN,
}


@require_POST
@staff_permission_required("errors_app.change_errorgroup")
def error_action(request, pk: int, action: str):
    if action not in ACTIONS:
        raise Http404
    group = get_object_or_404(ErrorGroup, pk=pk)
    group.status = ACTIONS[action]
    if action == "resolve":
        group.resolved_at = timezone.now()
        group.resolved_by = request.user
    elif action == "reopen":
        group.resolved_at = None
        group.resolved_by = None
    group.save(update_fields=["status", "resolved_at", "resolved_by"])
    return redirect("errors_app:detail", pk=group.pk)
