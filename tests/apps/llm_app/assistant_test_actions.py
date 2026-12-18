"""A real assistant-actions module used by the pane tests (not a mock).

``test_open_page`` needs no project and asks the pane to open a page;
``test_echo`` returns its arguments so a test can see what the model sent.
"""

from apps.infra.llm_app.assistant.actions import ActionResult, AssistantAction

ACTIONS = [
    AssistantAction(
        name="test_open_page",
        app="Test",
        title="Open the test page",
        description="Opens a page for the user.",
        run=lambda ctx, args: ActionResult(
            {"ok": True},
            open_url="/apps/live-paper/?project=a/b",
            open_label="Live Paper",
        ),
        needs_project=False,
    ),
    AssistantAction(
        name="test_echo",
        app="Test",
        title="Echo",
        description="Returns its arguments.",
        run=lambda ctx, args: ActionResult({"ok": True, "args": args}),
        needs_project=False,
    ),
    AssistantAction(
        name="test_project_only",
        app="Test",
        title="Needs a project",
        description="Only with a selected project.",
        run=lambda ctx, args: ActionResult({"ok": True}),
    ),
]
