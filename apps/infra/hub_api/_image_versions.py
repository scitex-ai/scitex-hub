"""``hub/image-versions``: the kept Workspace image versions a project can run on.

* ``GET /api/v1/hub/image-versions?project=<owner/slug>``  the IDs, newest first

Operator policy (2026-12-22): every official Workspace image version is kept,
and a project uses the one it was created with, fixed but switchable. The
switch is ``hub.projects.update`` with ``image_version`` (:func:`switch`), an
ID from this list. The work is ``project_app.services.agent_environment``.
"""

from __future__ import annotations

from scitex_sdk.app.api_exec import ApiPage, ApiProblem
from scitex_sdk.app.api_ops import ApiOperation
from scitex_sdk.app.api_plugin import ApiError, ApiField

from apps.infra.project_app.services import agent_environment

_H = __name__

OPERATIONS = (
    ApiOperation(
        "hub",
        "image-versions",
        "list",
        f"{_H}:list_image_versions",
        summary=(
            "Workspace image versions a project can run on: current is the "
            "latest, selected the project's own"
        ),
        project_scoped=True,
        paginated=True,
        default_limit=50,
        max_limit=200,
    ),
)

#: What ``hub.projects.update`` adds for the switch.
FIELD = ApiField(
    "image_version",
    "string",
    False,
    "Workspace image version the project runs on (an id of hub.image-versions.list)",
)
ERRORS = (
    ApiError("hub.image_version_not_kept", 422, "No kept image has this version"),
    ApiError(
        "hub.image_version_not_recorded", 409, "The project's record cannot be written"
    ),
)
_CODES = {
    "not_kept": (422, "hub.image_version_not_kept"),
    "record": (409, "hub.image_version_not_recorded"),
}


def list_image_versions(call) -> ApiPage:
    rows = agent_environment.version_choices(call.project.root)
    page = rows[call.offset : call.offset + call.limit]
    return ApiPage(page, has_more=call.offset + len(page) < len(rows), total=len(rows))


def switch(project, version: str) -> str:
    """Pin *project* to kept *version*; the ID recorded, or a problem."""
    from apps.infra.project_app.services.file_changes import project_root

    root = project_root(project)
    try:
        if root is None:
            raise agent_environment.ImageVersionRefused(
                "record", "the project has no folder here"
            )
        return agent_environment.choose_image_version(root, version)["version"]
    except agent_environment.ImageVersionRefused as exc:
        status, code = _CODES[exc.code]
        raise ApiProblem(status, code, str(exc)) from None
