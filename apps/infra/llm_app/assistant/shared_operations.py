"""Shared SciTeX operations offered to the assistant, per app page.

Operator, 2026-12-21 (uid 3308): every SciTeX tool can be installed in an app
container; WHICH ones the agent sees, which it may use and HOW (authentication
included) is a SciTeX-system design, configurable per app container, and not
part of any one app.

One registry. The pane offers the same operations hosted MCP serves: the
``scitex.apis`` operations this Hub admits (``SCITEX_API_ENABLED_OPERATIONS``,
:func:`scitex_sdk.app.api_serve.admitted_plugins`). So an operation the Hub
does not serve can never reach the pane, and the pane and MCP cannot diverge.

* **What each app page sees**: ``SCITEX_HUB_ASSISTANT_APP_TOOLS``, a mapping
  from the page's app (``seri`` for ``/apps/seri/...``) to operation-id
  patterns. ``"*"`` covers any page whose app is not listed, Hub pages
  included. Empty: :data:`DEFAULT_PATTERNS`, read-only operations only.
* **How they run**: each call goes through the operation's own REST view with
  the chat request's session (:func:`.app_operations.run_operation`), so login,
  project permission, idempotency and metering are the endpoint's own. A
  project-scoped operation runs for the pane's selected project; a writing one
  needs edit rights on it (:func:`.actions.toolset_for`).
* **Asking the user first**: an operation matching
  ``SCITEX_HUB_ASSISTANT_CONFIRM_OPERATIONS`` (empty: :data:`DEFAULT_CONFIRM`,
  anything that runs compute) waits for the user's Confirm in the pane, as
  deletes already do.

The page's own app operations come from :mod:`.app_operations` first (the
first of a name wins in :func:`.actions.candidate_actions`).
"""

from __future__ import annotations

import dataclasses
import fnmatch

from django.conf import settings

from .actions import ActionContext, AssistantAction
from .app_operations import page_package

#: Any page whose app is not listed in ``SCITEX_HUB_ASSISTANT_APP_TOOLS``.
ANY_APP = "*"
#: Offered when the setting is empty: literature, statistics, figures and
#: datasets, reading only (``op.access != "write"``).
DEFAULT_PATTERNS = ("scholar.*", "stats.*", "figrecipe.*", "dataset.*")
#: Confirmed by the user before they run when the setting is empty.
DEFAULT_CONFIRM = ("compute.*",)


def app_tool_patterns(
    package: str, defaults: tuple[str, ...] = DEFAULT_PATTERNS
) -> tuple[tuple[str, ...], bool]:
    """``(patterns, read_only)`` for the page's app ("" = a Hub page)."""
    configured = getattr(settings, "SCITEX_HUB_ASSISTANT_APP_TOOLS", None) or {}
    if not configured:
        return tuple(defaults), True
    chosen = configured.get(package) if package else None
    if chosen is None:
        chosen = configured.get(ANY_APP, ())
    return tuple(chosen), False


def confirm_patterns() -> tuple[str, ...]:
    configured = getattr(settings, "SCITEX_HUB_ASSISTANT_CONFIRM_OPERATIONS", ())
    return tuple(configured) if configured else DEFAULT_CONFIRM


def _matches(operation_id: str, patterns) -> bool:
    return any(fnmatch.fnmatchcase(operation_id, p) for p in patterns)


def shared_actions(
    ctx: ActionContext, *, defaults: tuple[str, ...] = DEFAULT_PATTERNS
) -> list[AssistantAction]:
    """The admitted operations this page's app may use, as pane actions.

    ``defaults``: the patterns offered, reading only, when
    ``SCITEX_HUB_ASSISTANT_APP_TOOLS`` is empty.
    """
    patterns, read_only = app_tool_patterns(page_package(ctx.page), defaults)
    if not patterns:
        return []
    from scitex_sdk.app.api_serve import admitted_plugins

    from .app_operations import plugin_actions

    def wanted(op) -> bool:
        if read_only and op.access == "write":
            return False
        return _matches(op.operation_id, patterns)

    confirm = confirm_patterns()
    actions = []
    for _ref, plugin in admitted_plugins():
        for action in plugin_actions(plugin, wanted):
            if _matches(action.operation, confirm) and not action.destructive:
                action = dataclasses.replace(action, exposing=True)
            actions.append(action)
    return actions


# EOF
