"""The Hub's own project operations, offered to the assistant on every page.

Operator, 2026-12-17: deleting a file and 「初期状態に戻す」 (reset the project
to its initial state) are things to ask the AI pane for, like an app's steps.
Both are operations of the Hub's ``hub`` dock (``/api/v1/hub/``), so the pane
runs exactly the REST view external agents call (hosted MCP tools
``hub_files_delete`` / ``hub_projects_reset``), with the chat request's session:
authorization, CSRF, idempotency and metering are the endpoint's own
(:func:`.app_operations.run_operation`).

Both are destructive: the turn asks the user before running them. The reset
is offered only where it can run (``SCITEX_HUB_PROJECT_RESET_ENABLED``, owner
or staff); the user's Confirm in the pane is what fills its ``confirm``.

「資料を残して最初からやり直す」 (start over, keep my sources) is offered the same way
where ``SCITEX_HUB_PROJECT_START_OVER_ENABLED`` is on. Its card shows what would go
and what stays; published things always stay here, only the project's dialog
offers them.
"""

from __future__ import annotations

from functools import partial

from .actions import ActionContext, ActionResult, AssistantAction
from .app_operations import _first_sentence, _without_project, brief, run_operation

FILES_DELETE = "hub.files.delete"
PROJECTS_RESET = "hub.projects.reset"
PROJECTS_START_OVER = "hub.projects.start-over"
#: Resets of the whole project: the user's Confirm fills ``confirm``.
_RESET_TITLES = {
    PROJECTS_RESET: "Reset the project to its initial state",
    PROJECTS_START_OVER: "Start over and keep the sources",
}


def _reset(op, view, ctx: ActionContext, arguments: dict) -> ActionResult:
    """A reset, confirmed by the user in the pane: it names the project."""
    return run_operation(op, view, ctx, {"confirm": ctx.project_ref})


def _start_over_question(project, user) -> str:
    """What would go and what stays, as the project's own dialog says it."""
    from apps.infra.project_app.services import start_over
    from apps.infra.project_app.services.project_reset import ResetUnavailable

    try:
        return start_over.describe(start_over.plan_of(project, user))
    except ResetUnavailable as exc:
        return str(exc)


def _wanted(ctx: ActionContext) -> set[str]:
    from apps.infra.project_app.models import Project
    from apps.infra.project_app.services.project_reset import may_reset
    from apps.infra.project_app.services.start_over import may_start_over

    wanted = set()
    if not isinstance(ctx.project, Project):
        return wanted
    if ctx.project.can_edit(ctx.user):
        wanted.add(FILES_DELETE)
    if may_reset(ctx.user, ctx.project):
        wanted.add(PROJECTS_RESET)
    if may_start_over(ctx.user, ctx.project):
        wanted.add(PROJECTS_START_OVER)
    return wanted


def project_actions(ctx: ActionContext) -> list[AssistantAction]:
    """Delete a file / reset the project, for the selected project."""
    wanted = _wanted(ctx)
    if not wanted:
        return []
    from scitex_sdk.app.api_mcp import tool_specs
    from scitex_sdk.app.api_serve import operation_of, operation_view

    from apps.infra.hub_api._faults import told

    from apps.infra.hub_api import PLUGIN

    routes = {operation_of(PLUGIN, r).operation_id: r for r in PLUGIN.routes}
    actions = []
    for spec in tool_specs(PLUGIN):
        op = spec.operation
        if op.operation_id not in wanted:
            continue
        view = told(operation_view(PLUGIN, routes[op.operation_id]), PLUGIN.id)
        question = None
        if op.operation_id in _RESET_TITLES:
            run = partial(_reset, op, view)
            parameters = {"type": "object", "properties": {}, "required": []}
            title = _RESET_TITLES[op.operation_id]
            if op.operation_id == PROJECTS_START_OVER:
                question = partial(_start_over_question, ctx.project, ctx.user)
        else:
            run = partial(run_operation, op, view)
            parameters = _without_project(spec.input_schema)
            title = _first_sentence(spec.title)
        actions.append(
            AssistantAction(
                name=spec.name,
                app="SciTeX Hub",
                title=title,
                description=brief(spec.description),
                parameters=parameters,
                run=run,
                destructive=True,
                summary=spec.title,
                package=op.package,
                operation=op.operation_id,
                verb=op.verb,
                question=question,
            )
        )
    return actions


# EOF
