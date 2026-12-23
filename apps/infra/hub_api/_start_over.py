"""``hub/projects/start-over`` and ``hub/start-overs``: start over, keep my sources.

* ``POST /api/v1/hub/projects/start-over``  ``{"project", "confirm", "paths"}``
* ``GET  /api/v1/hub/start-overs?project=``  what can be brought back
* ``POST /api/v1/hub/start-overs/{start_over_id}/restore``  bring it back

Served only while ``SCITEX_HUB_PROJECT_START_OVER_ENABLED`` is on; otherwise 404.
The owner, or staff who can edit the project. ``dry_run: true`` changes nothing
and answers what would go and what stays, in the caller's language.

A person decides: a call with an API key or a connector's token may look
(``dry_run``, the list) but not take away or bring back. The signed-in user does
that in the project, or by confirming the step in the AI pane. The work itself is
``project_app.services.start_over``.
"""

from __future__ import annotations

from contextlib import contextmanager

from scitex_sdk.app.api_exec import ApiPage, ApiProblem
from scitex_sdk.app.api_ops import ApiOperation
from scitex_sdk.app.api_plugin import ApiError, ApiField

from apps.infra.project_app.services import project_work, start_over
from apps.infra.project_app.services.project_reset import ResetUnavailable
from apps.infra.project_app.services.project_scope import project_identifiers

from ._common import not_found, user_of
from ._files import project_of

_H = __name__

_WHO = (
    ApiError("hub.owner_only", 403, "Only the owner or staff may do this"),
    ApiError("hub.person_confirms", 403, "A signed-in person has to do this"),
)
_BUSY = ApiError("hub.project_busy", 409, "Work of the project is still running")
_FAILED = ApiError("hub.start_over_failed", 500, "It did not work; see detail")
_CLOSED = ApiError(
    "hub.folder_closed", 409, "The Hub may not change a folder; detail names it"
)
_UNAVAILABLE = ApiError(
    "hub.start_over_unavailable", 422, "This project's files cannot be moved"
)

OPERATIONS = (
    ApiOperation(
        "hub",
        "projects",
        "start-over",
        f"{_H}:start_project_over",
        item=False,
        summary=(
            "Take away what the apps made in the project and keep everything "
            "else, the user's sources included; it can be brought back for 30 days"
        ),
        params=(
            ApiField(
                "confirm",
                "string",
                False,
                "The project's handle (owner/slug), id (owner~slug) or uid, "
                "typed out; required unless dry_run",
            ),
            ApiField(
                "dry_run",
                "boolean",
                False,
                "Only answer what would go and what stays",
            ),
            ApiField(
                "paths",
                "array",
                False,
                "Which of the offered paths to take; default all but the published",
            ),
        ),
        project_scoped=True,
        errors=(
            *_WHO,
            ApiError(
                "hub.confirmation_mismatch", 400, "confirm does not name this project"
            ),
            ApiError(
                "hub.nothing_to_take", 409, "Nothing, or no longer what was shown"
            ),
            _BUSY,
            _CLOSED,
            _FAILED,
            _UNAVAILABLE,
        ),
    ),
    ApiOperation(
        "hub",
        "start-overs",
        "list",
        f"{_H}:list_start_overs",
        summary="What starting over took from the project and can be brought back",
        project_scoped=True,
        paginated=True,
        errors=_WHO[:1],
    ),
    ApiOperation(
        "hub",
        "start-overs",
        "restore",
        f"{_H}:restore_start_over",
        item=True,
        summary=(
            "Bring back what starting over took; newer files stay, the older "
            "ones are put beside them"
        ),
        project_scoped=True,
        errors=(*_WHO, _BUSY, _CLOSED, _FAILED, _UNAVAILABLE),
    ),
)


def _project(call, *, changes: bool):
    """The project, when the caller may do this to it."""
    if not project_work.enabled():
        raise not_found()
    project = project_of(call)
    if not start_over.may_start_over(user_of(call), project):
        raise ApiProblem(
            403, "hub.owner_only", "only the owner or staff may start a project over"
        )
    if changes and call.caller.via != "session":
        raise ApiProblem(
            403,
            "hub.person_confirms",
            "a person has to confirm this: open the project in the Hub",
        )
    return project


@contextmanager
def _problems():
    try:
        yield
    except project_work.ProjectBusy:
        raise ApiProblem(
            409, "hub.project_busy", start_over.busy_text(), retryable=True
        ) from None
    except start_over.NothingToTake as exc:
        raise ApiProblem(409, "hub.nothing_to_take", str(exc)) from None
    except start_over.FolderClosed as exc:
        raise ApiProblem(409, "hub.folder_closed", str(exc)) from None
    except start_over.StartOverFailed as exc:
        raise ApiProblem(500, "hub.start_over_failed", str(exc)) from None
    except ResetUnavailable as exc:
        raise ApiProblem(422, "hub.start_over_unavailable", str(exc)) from None


def _paths(call) -> list[str] | None:
    paths = call.params.get("paths")
    if paths is None:
        return None
    if not all(isinstance(path, str) for path in paths):
        raise ApiProblem(400, "api.invalid_parameter", "paths must be texts")
    return paths


def start_project_over(call) -> dict:
    only_look = bool(call.params.get("dry_run"))
    project = _project(call, changes=not only_look)
    user = user_of(call)
    with _problems():
        if only_look:
            return {"dry_run": True, **start_over.plan_of(project, user).as_dict()}
        names = project_identifiers(project)
        if (call.params.get("confirm") or "").strip() not in names:
            raise ApiProblem(
                400,
                "hub.confirmation_mismatch",
                "confirm must name this project: " + ", ".join(map(repr, names)),
            )
        return {"dry_run": False, **start_over.start_over(project, user, _paths(call))}


def list_start_overs(call) -> ApiPage:
    runs = start_over.kept_runs(_project(call, changes=False))
    end = call.offset + call.limit
    return ApiPage(runs[call.offset : end], has_more=len(runs) > end)


def restore_start_over(call) -> dict:
    project = _project(call, changes=True)
    try:
        with _problems():
            return start_over.bring_back(project, call.id)
    except start_over.NotKept:
        raise not_found() from None


# EOF
