"""``hub/projects/{project_id}/rename``: rename a project (URL, repository, files).

* ``POST /api/v1/hub/projects/{project_id}/rename``  ``{"name": ..., "confirm": ...}``

Owner, or staff who can edit it. The new ``name`` gives the new URL name (the
slug, by the same rule as creation); the project directory and the Gitea
repository move with it, all or nothing, and the old URL redirects
(``project_app.services.project_rename``). Destructive for links that other
tools keep, so ``confirm`` must name the project as it is now (its handle
``owner/slug``, id ``owner~slug`` or uid), like ``hub.projects.delete``.
"""

from __future__ import annotations

from scitex_sdk.app.api_exec import ApiProblem
from scitex_sdk.app.api_ops import ApiOperation
from scitex_sdk.app.api_plugin import ApiError, ApiField

from apps.infra.project_app.services import project_rename
from apps.infra.project_app.services.project_scope import project_identifiers

from ._common import user_of
from ._projects import find, serialize

_H = __name__

OPERATIONS = (
    ApiOperation(
        "hub",
        "projects",
        "rename",
        f"{_H}:rename_project",
        item=True,
        summary=(
            "Rename a project: its URL name, Gitea repository and directory "
            "move together and the old URL redirects (owner or staff; confirm "
            "by naming it)"
        ),
        params=(
            ApiField("name", "string", True, "The new project name"),
            ApiField(
                "confirm",
                "string",
                True,
                "The project's current handle (owner/slug), id or uid, typed out",
            ),
        ),
        errors=(
            ApiError("hub.owner_only", 403, "Only the owner or staff may do this"),
            ApiError(
                "hub.confirmation_mismatch", 400, "confirm does not name this project"
            ),
            ApiError("hub.invalid_name", 400, "The name is not a valid project name"),
            ApiError("hub.project_exists", 409, "The owner already has this name"),
            ApiError("hub.project_protected", 422, "This project cannot be renamed"),
            ApiError("hub.rename_failed", 502, "A step failed; nothing was changed"),
        ),
    ),
)


def rename_project(call) -> dict:
    user = user_of(call)
    project = find(call.id, user)
    if not project_rename.may_rename(user, project):
        raise ApiProblem(
            403, "hub.owner_only", "only the owner or staff may rename a project"
        )
    names = project_identifiers(project)
    if call.params["confirm"].strip() not in names:
        raise ApiProblem(
            400,
            "hub.confirmation_mismatch",
            "confirm must name this project: " + ", ".join(map(repr, names)),
        )
    try:
        result = project_rename.rename_project(project, call.params["name"], user)
    except project_rename.RenameRefused as exc:
        raise ApiProblem(exc.status, f"hub.{exc.code}", str(exc)) from None
    except project_rename.RenameFailed as exc:
        raise ApiProblem(502, "hub.rename_failed", str(exc)) from None
    return {**serialize(project, user), "old_slug": result["old_slug"]}
