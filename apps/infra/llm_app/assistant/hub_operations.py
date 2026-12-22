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
and metering are the endpoint's own. Deletes, and the dock's ``update``
(it replaces a file's content or a project's visibility), wait for the
user's Confirm in the pane. So does reading a web page: its address leaves
the Hub, and an address a model writes could carry the project's words with it.
"""

from __future__ import annotations

import dataclasses
import fnmatch
from functools import partial

from django.conf import settings

from .actions import ActionContext, AssistantAction
from .project_operations import FILES_DELETE, PROJECTS_RESET

#: The dock operations offered when the setting is empty.
DEFAULT_HUB_OPERATIONS = ("hub.projects.*", "hub.files.*", "hub.web-sources.*")
#: Offered by :mod:`.project_operations` only, with its own gates and the
#: reset's confirmation (the pane's Confirm fills ``confirm``): never here.
PROJECT_OWN = frozenset({FILES_DELETE, PROJECTS_RESET})
#: Dock verbs that overwrite: confirmed like a delete.
OVERWRITE_VERBS = frozenset({"update"})
#: Operations that send something out of the Hub: confirmed with their address.
SENDS_OUT = frozenset({"hub.web-sources.create"})
#: Operations that answer with a page's text, and the most of it in one answer
#: of the pane (the record and the JSON around it come on top).
READS_TEXT = frozenset({"hub.web-sources.create", "hub.web-sources.get"})
TEXT_PART_CHARS = 4_000
TEXT_RESULT_CHARS = 10_000


def hub_operation_patterns() -> tuple[str, ...]:
    configured = getattr(settings, "SCITEX_HUB_ASSISTANT_HUB_OPERATIONS", ())
    return tuple(configured) if configured else DEFAULT_HUB_OPERATIONS


def _with_text(run, ctx: ActionContext, arguments: dict):
    """Run a reading operation in parts the model gets whole, never cut."""
    asked = arguments.get("max_chars")
    part = min(asked, TEXT_PART_CHARS) if isinstance(asked, int) and asked > 0 else 0
    result = run(ctx, {**arguments, "max_chars": part or TEXT_PART_CHARS})
    return dataclasses.replace(result, result_chars=TEXT_RESULT_CHARS)


def _adapted(action: AssistantAction) -> AssistantAction:
    if action.operation in SENDS_OUT:
        action = dataclasses.replace(action, exposing=True)
    if action.operation in READS_TEXT:
        action = dataclasses.replace(action, run=partial(_with_text, action.run))
    return action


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
        actions += map(
            _adapted, plugin_actions(plugin, wanted, overwrite_verbs=OVERWRITE_VERBS)
        )
    return actions


# EOF
