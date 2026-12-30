"""``hub/reviews`` and ``hub/review-replies``: open review tickets on a Live Paper.

* ``GET   /api/v1/hub/reviews?project=owner~slug``   tickets (status/claim/type filters)
* ``GET   /api/v1/hub/reviews/{review_id}``         one ticket with its replies
* ``POST  /api/v1/hub/reviews``                     open a ticket (201)
* ``PATCH /api/v1/hub/reviews/{review_id}``         change its status
* ``POST  /api/v1/hub/review-replies``              reply, optionally linking a commit

``review_id`` is ``owner~slug~number``. Agents and people use the same
operations: a call made with an API key is shown as "Agent" (with the key's
name), a browser session as "Human". The rules live in
``scitex_agentic_journal.open_review``, reached through
``project_app.services.review_tickets``; these handlers only translate.
"""

from __future__ import annotations

from scitex_sdk.app.api_exec import ApiPage, ApiProblem
from scitex_sdk.app.api_ops import ApiOperation
from scitex_sdk.app.api_plugin import ApiError, ApiField

from apps.infra.project_app.services import review_tickets as rt

from ._common import not_found, user_of
from ._projects import find

_H = __name__
_TYPES = tuple(rt.TYPES)

_NOT_OPEN = ApiError(
    "hub.not_open_for_review", 409, "The project is not open for review"
)
_CLAIM = ApiError("hub.unknown_claim", 400, "claim is not a claim of this paper")
_COMMIT = ApiError("hub.unknown_commit", 400, "commit is not in this project")

OPERATIONS = (
    ApiOperation(
        "hub",
        "reviews",
        "list",
        f"{_H}:list_reviews",
        summary="Review tickets of a project the caller can see",
        params=(
            ApiField("project", "string", True, "owner~slug"),
            ApiField("status", "string", False, "Filter", rt.STATUSES),
            ApiField("claim", "string", False, "Only tickets on this claim id"),
            ApiField("type", "string", False, "Filter", _TYPES),
        ),
        paginated=True,
        default_limit=50,
        max_limit=200,
    ),
    ApiOperation(
        "hub",
        "reviews",
        "get",
        f"{_H}:get_review",
        summary="One review ticket with its replies",
    ),
    ApiOperation(
        "hub",
        "reviews",
        "create",
        f"{_H}:create_review",
        summary="Open a review ticket, optionally on one claim",
        params=(
            ApiField("project", "string", True, "owner~slug"),
            ApiField("title", "string", True),
            ApiField("body", "string", True, "Markdown"),
            ApiField("type", "string", True, "Kind of ticket", _TYPES),
            ApiField("claim", "string", False, "Claim id from the Live Paper"),
        ),
        errors=(_NOT_OPEN, _CLAIM),
    ),
    ApiOperation(
        "hub",
        "reviews",
        "update",
        f"{_H}:update_review",
        summary="Mark a ticket addressed (authors), resolved or open again",
        params=(ApiField("status", "string", True, "New status", rt.STATUSES),),
    ),
    ApiOperation(
        "hub",
        "review-replies",
        "create",
        f"{_H}:create_reply",
        summary="Reply on a review ticket; an author's commit marks it addressed",
        params=(
            ApiField("review", "string", True, "owner~slug~number"),
            ApiField("body", "string", True, "Markdown"),
            ApiField("commit", "string", False, "Commit sha in the project"),
        ),
        errors=(_COMMIT,),
    ),
)


def poster_of(call) -> rt.Poster:
    """``Agent`` for an API-key call (with the key's name), else ``Human``."""
    caller = call.caller
    user = caller.user
    if getattr(caller, "via", "") != "token":
        return rt.Poster(user=user, via="human")
    from apps.infra.accounts_app.models.api_key import APIKey

    key = APIKey.objects.filter(user=user, key_prefix=caller.token_id).first()
    return rt.Poster(user=user, via="agent", key_name=key.name if key else "")


def problem(exc: rt.ReviewError) -> ApiProblem:
    return ApiProblem(exc.status, exc.code, exc.message)


def _ticket(review_id: str, user):
    handle, sep, number = (review_id or "").rpartition("~")
    if not sep or not number.isdigit():
        raise not_found()
    project = find(handle, user)
    try:
        return rt.get_ticket(project, int(number))
    except rt.ReviewError as exc:
        raise problem(exc) from None


def _full(issue) -> dict:
    return {**rt.describe(issue), "thread": rt.thread(issue)}


def list_reviews(call) -> ApiPage:
    user = user_of(call)
    project = find(call.params["project"], user, "project")
    try:
        rows = rt.list_tickets(
            project,
            status=call.params.get("status", ""),
            claim=call.params.get("claim", ""),
            kind=call.params.get("type", ""),
        )
    except rt.ReviewError as exc:
        raise problem(exc) from None
    page = rows[call.offset : call.offset + call.limit]
    return ApiPage(
        [rt.describe(t) for t in page],
        has_more=call.offset + len(page) < len(rows),
        total=len(rows),
    )


def get_review(call) -> dict:
    return _full(_ticket(call.id, user_of(call)))


def create_review(call) -> dict:
    project = find(call.params["project"], user_of(call), "project")
    try:
        issue = rt.open_ticket(
            project,
            poster_of(call),
            title=call.params["title"],
            body=call.params["body"],
            kind=call.params["type"],
            claim=call.params.get("claim", ""),
        )
    except rt.ReviewError as exc:
        raise problem(exc) from None
    return _full(rt.get_ticket(project, issue.number))


def update_review(call) -> dict:
    user = user_of(call)
    issue = _ticket(call.id, user)
    try:
        rt.set_status(issue, user, call.params["status"], via=poster_of(call).via)
    except rt.ReviewError as exc:
        raise problem(exc) from None
    return _full(rt.get_ticket(issue.project, issue.number))


def create_reply(call) -> dict:
    issue = _ticket(call.params["review"], user_of(call))
    try:
        rt.reply(
            issue,
            poster_of(call),
            body=call.params["body"],
            commit=call.params.get("commit", ""),
        )
    except rt.ReviewError as exc:
        raise problem(exc) from None
    return _full(rt.get_ticket(issue.project, issue.number))


# EOF
