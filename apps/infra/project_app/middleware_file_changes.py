"""An agent's API or hosted-MCP write is announced to the project's Files panes.

Operator, 2026-12-21: when an AI changes project files, the file tree and the
"Recent" feed must react. The AI pane announces its own steps
(``llm_app.assistant.step_runner``); this covers every other agent: a program
or remote MCP client calling ``/api/v1/`` with a bearer credential.

The project's tree is compared before and after the call
(``file_changes.recorded``), as for a pane step, so creations, edits,
deletions, moves and copies are all announced, folders included. (Comparing
write times missed moves and copies: a rename and ``copy2`` keep a file's
mtime.) The tree is walked only for a caller who can access the named project
(the same check the view makes), and never around a read: an MCP
``tools/call`` of a reading tool, or any other MCP message.
A browser session's own writes are the person's, and are not announced here.
"""

from __future__ import annotations

import json
import logging

from apps.infra.project_app.services import file_changes

logger = logging.getLogger(__name__)

API_PREFIX = "/api/v1/"
MCP_PREFIX = "/api/v1/mcp"
WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _body(request) -> dict:
    if request.content_type != "application/json":
        return {}
    try:
        body = json.loads(request.body or b"{}")
    except Exception:  # noqa: BLE001 - unreadable/oversized: the view answers it
        return {}
    return _the_real_call(body) if isinstance(body, dict) else {}


def _the_real_call(body: dict) -> dict:
    """*body* with the tool a ``use_tool`` call runs in place of ``use_tool``."""
    from apps.infra.hub_api.find_tools import meant

    params = body.get("params")
    if body.get("method") != "tools/call" or not isinstance(params, dict):
        return body
    name, arguments = meant(params.get("name"), params.get("arguments"))
    return {**body, "params": {**params, "name": name, "arguments": arguments}}


def _project_ref(request, body: dict) -> str:
    """The ``project`` a REST call or an MCP ``tools/call`` names, or ""."""
    ref = request.GET.get("project", "")
    if ref:
        return ref
    arguments = (body.get("params") or {}).get("arguments") or {}
    value = body.get("project") or (
        arguments.get("project") if isinstance(arguments, dict) else ""
    )
    return value if isinstance(value, str) else ""


def _may_write(request, body: dict) -> bool:
    """Whether the call can change files: every REST write; for MCP, only a
    ``tools/call`` of a tool that does not just read."""
    if not request.path.startswith(MCP_PREFIX):
        return True
    if body.get("method") != "tools/call":
        return False
    name = (body.get("params") or {}).get("name")
    return isinstance(name, str) and not file_changes.only_reads(name)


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
        body = _body(request)
        ref = _project_ref(request, body)
        project = None
        if ref and _may_write(request, body):
            try:
                project = self._project(request, ref)
            except Exception:  # noqa: BLE001 - feedback must never fail the call
                logger.exception("agent file changes: project not resolved")
        source = "mcp" if request.path.startswith(MCP_PREFIX) else "api"
        with file_changes.recorded(
            project, actor=file_changes.ACTOR_AGENT, source=source
        ):
            return self.get_response(request)

    @staticmethod
    def _project(request, ref: str):
        """The named project, when the caller may access it (else ``None``)."""
        from apps.infra.project_app.services.project_scope import (
            find_accessible_project,
        )

        user = _caller_user(request)
        return find_accessible_project(user, ref) if user is not None else None


# EOF
