"""``hub/submissions``: Live Papers open for review (Agentic Journal v0).

* ``GET  /api/v1/hub/submissions``                         open submissions the caller can see
* ``POST /api/v1/hub/submissions``                         open a project for review (owner)
* ``POST /api/v1/hub/submissions/{submission_id}/close``   withdraw (owner)

``submission_id`` is the project's ``owner~slug``: a project has at most one
open submission. An agent finds work here, then opens tickets with
``hub/reviews``.
"""

from __future__ import annotations

from django.db.models import Q
from scitex_sdk.app.api_exec import ApiPage
from scitex_sdk.app.api_ops import ApiOperation
from scitex_sdk.app.api_plugin import ApiError, ApiField

from apps.infra.project_app.models import Issue
from apps.infra.project_app.models.repository.project import member_of_q
from apps.infra.project_app.services import review_tickets as rt

from ._common import user_of
from ._projects import find
from ._reviews import problem

_H = __name__
_OWNER = ApiError("hub.owner_only", 403, "Only the owner may do this")

OPERATIONS = (
    ApiOperation(
        "hub",
        "submissions",
        "list",
        f"{_H}:list_submissions",
        summary="Live Papers open for review that the caller can see",
        paginated=True,
        default_limit=50,
        max_limit=200,
    ),
    ApiOperation(
        "hub",
        "submissions",
        "create",
        f"{_H}:create_submission",
        summary="Open a project's Live Paper for review (owner)",
        params=(
            ApiField("project", "string", True, "owner~slug"),
            ApiField("note", "string", False, "What reviewers should look at"),
        ),
        errors=(
            _OWNER,
            ApiError("hub.already_submitted", 409, "Already open for review"),
        ),
    ),
    ApiOperation(
        "hub",
        "submissions",
        "close",
        f"{_H}:close_submission",
        item=True,
        summary="Withdraw a project from review (owner); tickets are kept",
        errors=(_OWNER,),
    ),
)


def list_submissions(call) -> ApiPage:
    user = user_of(call)
    rows = (
        Issue.objects.filter(state="open", labels__name=rt.SUBMISSION)
        .filter(
            Q(project__visibility="public")
            | Q(project__owner=user)
            | member_of_q(user, "project__")
        )
        .select_related("project__owner")
        .distinct()
        .order_by("-created_at", "-pk")
    )
    total = rows.count()
    page = list(rows[call.offset : call.offset + call.limit])
    return ApiPage(
        [rt.describe_submission(i) for i in page],
        has_more=call.offset + len(page) < total,
        total=total,
    )


def create_submission(call) -> dict:
    user = user_of(call)
    project = find(call.params["project"], user, "project")
    try:
        issue = rt.submit(project, user, call.params.get("note", ""))
    except rt.ReviewError as exc:
        raise problem(exc) from None
    return rt.describe_submission(issue)


def close_submission(call) -> dict:
    user = user_of(call)
    project = find(call.id, user)
    try:
        issue = rt.withdraw(project, user)
    except rt.ReviewError as exc:
        raise problem(exc) from None
    return rt.describe_submission(issue)


# EOF
