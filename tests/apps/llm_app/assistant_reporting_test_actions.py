"""An action that says what it is doing while it runs (test_assistant_live_steps)."""

import time

from apps.infra.llm_app.assistant.actions import ActionResult, AssistantAction


def _run(ctx, _arguments):
    for label in ("Read the tables", "Draw the charts"):
        ctx.report_step(label)
        time.sleep(1.2)
    return ActionResult({"ok": True})


ACTIONS = [
    AssistantAction(
        name="test_reporting",
        app="Test",
        title="Reporting",
        description="",
        run=_run,
        needs_project=False,
    )
]
