"""A request that may write into a project holds it as being worked on.

"Start over" (``services.start_over``) must not take files away under an app that
is reading a survey or building an article. The apps do that in the request
itself, whatever app it is, so every writing request to an app's page or to the
API holds the project's lock until it is answered (``services.project_work``).

Which project: the one the request names, else the user's current one, which is
what an app's page works in. Steps of the AI pane, compiles and jobs run on after
their request and hold the lock themselves.
"""

from __future__ import annotations

import logging

from apps.infra.project_app.services import project_work

from .middleware_file_changes import (
    MCP_PREFIX,
    WRITE_METHODS,
    AgentFileChangesMiddleware,
    _body,
    _project_ref,
)

logger = logging.getLogger(__name__)

APPS_PREFIX = "/apps/"
API_PREFIX = "/api/v1/"
#: The pane's own requests: a step holds the lock while it runs.
_PANE_PREFIX = "/apps/llm/"
#: These take the lock for themselves alone.
_START_OVER = ("/api/v1/hub/projects/start-over", "/api/v1/hub/start-overs")
_START_OVER_TOOLS = ("hub_projects_start_over", "hub_start_overs_")


def _works(request) -> bool:
    path = request.path
    if request.method not in WRITE_METHODS or path.startswith(
        (_PANE_PREFIX, *_START_OVER)
    ):
        return False
    return path.startswith((APPS_PREFIX, API_PREFIX))


def _project(request):
    """The project the request works in, or ``None``."""
    if request.path.startswith(API_PREFIX):
        body = _body(request)
        if request.path.startswith(MCP_PREFIX):
            tool = str((body.get("params") or {}).get("name") or "")
            if tool.startswith(_START_OVER_TOOLS):
                return None
        ref = _project_ref(request, body)
        return AgentFileChangesMiddleware._project(request, ref) if ref else None
    from apps.infra.project_app.services.project_scope import (
        find_accessible_project,
        last_visited_project,
    )

    if not request.user.is_authenticated:
        return None
    named = request.GET.get("project")
    if named:
        return find_accessible_project(request.user, named)
    return last_visited_project(request.user)


class ProjectWorkMiddleware:
    """Hold the project of a writing request until it is answered."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not project_work.enabled() or not _works(request):
            return self.get_response(request)
        try:
            project = _project(request)
        except Exception:  # noqa: BLE001 - the view answers what is wrong with it
            logger.exception("project of %s not resolved", request.path)
            project = None
        with project_work.working(project):
            return self.get_response(request)


# EOF
