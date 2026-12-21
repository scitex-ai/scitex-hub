"""An agent's API or hosted-MCP write is announced to the project's Files panes.

Operator, 2026-12-21: when an AI changes project files, the file tree and the
"Recent" feed must react. The AI pane announces its own steps
(``llm_app.assistant.step_runner``); this covers every other agent: a program
or remote MCP client calling ``/api/v1/`` with a bearer credential.

The call is authorized only inside its view, so nothing is read beforehand:
after a successful write, the files of the named project written since the
call began are announced as the agent's (``file_changes.changed_since``).
Deletions are not seen this way; the consumer's inotify watcher reports them.
A browser session's own writes are the person's, and are not announced here.
"""

from __future__ import annotations

import json
import logging
import time

from apps.infra.project_app.services import file_changes

logger = logging.getLogger(__name__)

API_PREFIX = "/api/v1/"
MCP_PREFIX = "/api/v1/mcp"
WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _project_ref(request) -> str:
    """The ``project`` a REST call or an MCP ``tools/call`` names, or ""."""
    ref = request.GET.get("project", "")
    if ref or request.content_type != "application/json":
        return ref
    try:
        body = json.loads(request.body or b"{}")
    except Exception:  # noqa: BLE001 - unreadable/oversized: the view answers it
        return ""
    if not isinstance(body, dict):
        return ""
    arguments = (body.get("params") or {}).get("arguments") or {}
    value = body.get("project") or (
        arguments.get("project") if isinstance(arguments, dict) else ""
    )
    return value if isinstance(value, str) else ""


def _caller_user(request):
    """The user the call ran as (API key, OAuth token), or ``None``."""
    user = getattr(request, "user", None)
    if getattr(user, "is_authenticated", False):
        return user
    from apps.infra.accounts_app.services.api_caller import api_caller

    caller = api_caller(request)
    return getattr(caller, "user", None) if caller is not None else None


class AgentFileChangesMiddleware:
    """Announce the project files an agent's ``/api/v1/`` write changed."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not (
            request.path.startswith(API_PREFIX)
            and request.method in WRITE_METHODS
            and request.headers.get("Authorization", "").startswith("Bearer ")
        ):
            return self.get_response(request)
        started = time.time_ns()
        ref = _project_ref(request)
        response = self.get_response(request)
        if ref and response.status_code < 400:
            try:
                self._announce(request, ref, started)
            except Exception:  # noqa: BLE001 - feedback must never fail the call
                logger.exception("agent file changes not announced")
        return response

    @staticmethod
    def _announce(request, ref: str, started: int) -> None:
        from apps.infra.project_app.services.project_scope import (
            find_accessible_project,
        )

        user = _caller_user(request)
        if user is None:
            return
        project = find_accessible_project(user, ref)
        root = file_changes.project_root(project) if project is not None else None
        if root is None:
            return
        source = "mcp" if request.path.startswith(MCP_PREFIX) else "api"
        file_changes.publish(
            project.pk,
            file_changes.changed_since(root, started),
            actor=file_changes.ACTOR_AGENT,
            source=source,
        )


# EOF
