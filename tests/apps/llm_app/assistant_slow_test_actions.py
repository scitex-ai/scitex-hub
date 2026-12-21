"""Real assistant actions that take longer than the pane's step wait (not mocks).

``test_slow`` declares nothing, so the Hub's step limit applies;
``test_slow_declared`` declares a longer ``timeout_seconds``. Both sleep
``SLOW_SECONDS`` and then succeed.
"""

import time

from apps.infra.llm_app.assistant.actions import ActionResult, AssistantAction

SLOW_SECONDS = 1.5


def _slow(ctx, args):
    time.sleep(SLOW_SECONDS)
    return ActionResult({"ok": True, "made": "the result"})


ACTIONS = [
    AssistantAction(
        name="test_slow",
        app="Test",
        title="Slow step",
        description="Takes a while, then succeeds.",
        run=_slow,
        needs_project=False,
    ),
    AssistantAction(
        name="test_slow_declared",
        app="Test",
        title="Slow declared step",
        description="Takes a while, declared, then succeeds.",
        run=_slow,
        needs_project=False,
        timeout_seconds=3,
    ),
]
