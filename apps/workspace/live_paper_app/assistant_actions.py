"""Live Paper actions the Hub assistant runs for the user (docs/development/assistant-actions.md).

``live_paper_open`` opens the selected project in the Live Paper viewer for
the user (the pane navigates the page it sits beside). Opening is what builds
the paper from the compiled Writer PDF, so the action only checks that a
compiled manuscript exists and says to compile first when it does not.
"""

from __future__ import annotations

from urllib.parse import urlencode

from apps.infra.llm_app.assistant.actions import (
    ActionContext,
    ActionResult,
    AssistantAction,
)


def _compiled(ctx: ActionContext) -> bool | None:
    """True/False when known; None when the project folder cannot be read."""
    from apps.infra.project_app.services.filesystem.paths import get_project_root_path
    from apps.workspace.live_paper_app.built_bundle import (
        NotCompiled,
        compiled_manuscript,
    )

    root = get_project_root_path(ctx.user, ctx.project)
    if not root:
        return None
    try:
        compiled_manuscript(root)
    except NotCompiled:
        return False
    except OSError:
        return None
    return True


def open_paper(ctx: ActionContext, arguments: dict) -> ActionResult:
    del arguments
    if _compiled(ctx) is False:
        return ActionResult(
            {
                "ok": False,
                "error": "This project has no compiled PDF yet.",
                "next": "Run writer_compile_pdf first, then open again.",
            }
        )
    url = f"/apps/live-paper/?{urlencode({'project': ctx.project_ref})}"
    return ActionResult(
        {"ok": True, "project": ctx.project_ref},
        open_url=url,
        open_label="Live Paper",
    )


ACTIONS = [
    AssistantAction(
        name="live_paper_open",
        app="Live Paper",
        title="Read the paper",
        description=(
            "Opens the selected project's compiled paper in the Live Paper "
            "viewer for the user, with each claim marked and traceable."
        ),
        run=open_paper,
    ),
]


# EOF
