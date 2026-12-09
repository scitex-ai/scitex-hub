"""Installed apps that can open a file in an authorized Hub project."""

from dataclasses import asdict

from scitex_sdk.app.api_exec import ApiPage
from scitex_sdk.app.api_ops import ApiOperation
from scitex_sdk.app.api_plugin import ApiField

from apps.infra.project_app.services.filesystem.permissions import (
    resolve_repository_path,
)
from apps.workspace.apps_app.services.open_with import open_with_entries

from ._common import not_found, user_of
from ._files import project_of

OPERATIONS = (
    ApiOperation(
        "hub",
        "artifact-openers",
        "list",
        f"{__name__}:list_artifact_openers",
        summary="Installed apps that can open a project file",
        params=(ApiField("path", "string", True, "Project-relative file path"),),
        project_scoped=True,
        paginated=True,
        default_limit=100,
        max_limit=200,
    ),
)


def list_artifact_openers(call) -> ApiPage:
    """Resolve the file and return the same app links as the project file page."""
    path = call.params["path"]
    target = resolve_repository_path(call.project.root, path)
    if target is None or not target.is_file():
        raise not_found()

    entries = open_with_entries(project_of(call), user_of(call), path)
    end = call.offset + call.limit
    return ApiPage(
        [asdict(entry) for entry in entries[call.offset:end]],
        has_more=end < len(entries),
        total=len(entries),
    )
