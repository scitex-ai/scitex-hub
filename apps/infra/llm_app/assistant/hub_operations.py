"""The Hub's own operations (``hub`` dock) offered to the assistant on every page.

ADR-0005, Rule 1: what a user can do in the Hub, the pane can do too. Hosted
MCP serves the Hub dock (``admitted_plugins([HUB_REF])``) beside the leaves;
the pane offered only the leaves, so ``hub.projects.validate`` (the project
check), ``hub.projects.*`` and ``hub.files.*`` were never reachable from it.

Which dock operations are offered is configuration, by operation-id pattern:
``SCITEX_HUB_ASSISTANT_HUB_OPERATIONS`` (default projects and files only; the
dock's tokens, passwords, users and spend caps are never offered by default).
Each call runs the dock's REST view with the chat request's session
(:func:`.app_operations.run_operation`), so authorization, CSRF, idempotency
and metering are the endpoint's own. Deletes, the dock's ``update`` (it
replaces a file's content or a project's visibility), a changed grade and a
project created as public wait for the user's Confirm in the pane.
"""

from __future__ import annotations

import dataclasses
import fnmatch

from django.conf import settings

from .actions import ActionContext, AssistantAction
from .file_contents import reading
from .project_operations import FILES_DELETE, PROJECTS_RESET, PROJECTS_START_OVER

#: The dock operations offered when the setting is empty.
DEFAULT_HUB_OPERATIONS = ("hub.projects.*", "hub.files.*")
#: Offered by :mod:`.project_operations` only, with its own gates and the
#: resets' confirmation (the pane's Confirm fills ``confirm``): never here.
PROJECT_OWN = frozenset({FILES_DELETE, PROJECTS_RESET, PROJECTS_START_OVER})
#: Dock verbs that overwrite: confirmed like a delete.
OVERWRITE_VERBS = frozenset({"update"})
PROJECTS_CREATE = "hub.projects.create"


def _as_public(arguments: dict) -> bool:
    return arguments.get("visibility") == "public"


def hub_operation_patterns() -> tuple[str, ...]:
    configured = getattr(settings, "SCITEX_HUB_ASSISTANT_HUB_OPERATIONS", ())
    return tuple(configured) if configured else DEFAULT_HUB_OPERATIONS


def hub_actions(ctx: ActionContext) -> list[AssistantAction]:
    """The configured Hub dock operations, as pane actions."""
    patterns = hub_operation_patterns()
    from scitex_sdk.app.api_serve import admitted_plugins

    from apps.infra.hub_api import HUB_REF

    from .app_operations import plugin_actions

    def wanted(op) -> bool:
        if op.operation_id in PROJECT_OWN:
            return False
        return any(fnmatch.fnmatchcase(op.operation_id, p) for p in patterns)

    actions = []
    for _ref, plugin in admitted_plugins([HUB_REF]):
        actions += plugin_actions(plugin, wanted, overwrite_verbs=OVERWRITE_VERBS)
    actions = [
        dataclasses.replace(action, exposes_with=_as_public)
        if action.operation == PROJECTS_CREATE
        else action
        for action in actions
    ]
    # The one that opens a file answers with its text (file_contents.py).
    return [reading(action) for action in actions]


# EOF
