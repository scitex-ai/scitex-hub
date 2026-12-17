"""``hub/projects/reset``: return a project to its initial state.

* ``POST /api/v1/hub/projects/reset``  ``{"project": ..., "confirm": ...}``

A development aid (operator, 2026-12-17), served only while
``SCITEX_HUB_PROJECT_RESET_ENABLED`` is on; otherwise the operation answers
404 as if it did not exist. Owner, or staff who can edit the project.

Destructive, so it needs ``confirm`` naming the project (``owner/slug``,
``owner~slug`` or its uid), like ``hub.projects.delete``. ``dry_run: true``
changes nothing and answers what a reset would do, with ``confirm_text``: the
confirm dialog's wording in the caller's language. The work itself is
``project_app.services.project_reset``.
"""

from __future__ import annotations

from scitex_sdk.app.api_exec import ApiProblem
from scitex_sdk.app.api_ops import ApiOperation
from scitex_sdk.app.api_plugin import ApiError, ApiField

from apps.infra.project_app.services import project_reset
from apps.infra.project_app.services.project_scope import project_identifiers

from ._common import not_found, user_of
from ._files import project_of

_H = __name__

OPERATIONS = (
    ApiOperation(
        "hub",
        "projects",
        "reset",
        f"{_H}:reset_project",
        item=False,
        summary=(
            "Reset the project to its initial commit (a new commit; history "
            "kept), delete untracked app outputs and start a new AI "
            "conversation. Development deployments only; owner or staff"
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
                "Only answer what a reset would do (confirm_text included)",
            ),
        ),
        project_scoped=True,
        errors=(
            ApiError("hub.owner_only", 403, "Only the owner or staff may do this"),
            ApiError(
                "hub.confirmation_mismatch", 400, "confirm does not name this project"
            ),
            ApiError("hub.reset_unavailable", 422, "This project cannot be reset"),
        ),
    ),
)


def reset_project(call) -> dict:
    if not project_reset.reset_enabled():
        raise not_found()
    user = user_of(call)
    project = project_of(call)
    if not project_reset.may_reset(user, project):
        raise ApiProblem(
            403, "hub.owner_only", "only the owner or staff may reset a project"
        )
    try:
        if call.params.get("dry_run"):
            return {
                "dry_run": True,
                **project_reset.reset_plan(project, user).as_dict(),
            }
        names = project_identifiers(project)
        if (call.params.get("confirm") or "").strip() not in names:
            raise ApiProblem(
                400,
                "hub.confirmation_mismatch",
                "confirm must name this project: " + ", ".join(map(repr, names)),
            )
        return {"dry_run": False, **project_reset.reset_project(project, user)}
    except project_reset.ResetUnavailable as exc:
        raise ApiProblem(422, "hub.reset_unavailable", str(exc)) from None
