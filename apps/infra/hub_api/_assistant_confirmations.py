"""``hub/assistant-confirmations``: answer the assistant pane's confirm card.

* ``POST /api/v1/hub/assistant-confirmations/cancel``  ``{"token": ...}``

The pane asks before a destructive step (a delete, a publish, a grade
change): the step is stored unrun with a confirm token and the card offers
Run and Cancel. Cancel is this operation: the caller's own step waiting on
``token`` is marked declined and nothing runs
(``llm_app.assistant.decline.decline_call``). The answer carries the line the
pane shows, in the caller's language. A step that no longer waits (already
run or declined, or not the caller's) is a 409 that says nothing was
cancelled.
"""

from __future__ import annotations

from scitex_sdk.app.api_exec import ApiProblem
from scitex_sdk.app.api_ops import ApiOperation
from scitex_sdk.app.api_plugin import ApiError, ApiField

from ._common import user_of

_H = __name__

OPERATIONS = (
    ApiOperation(
        "hub",
        "assistant-confirmations",
        "cancel",
        f"{_H}:cancel_confirmation",
        item=False,
        summary=(
            "Cancel a step the assistant pane is waiting to have confirmed: "
            "it is declined, not run, and a later Confirm runs nothing"
        ),
        params=(ApiField("token", "string", True, "The confirm card's token"),),
        errors=(
            ApiError(
                "hub.confirmation_not_waiting",
                409,
                "The step no longer waits for an answer; nothing was cancelled",
            ),
        ),
    ),
)


def cancel_confirmation(call) -> dict:
    from django.utils import translation

    from apps.infra.llm_app.assistant.decline import decline_call
    from apps.infra.llm_app.assistant.turn_texts import decline_text

    language = translation.get_language()
    if not decline_call(user_of(call), call.params.get("token")):
        raise ApiProblem(
            409, "hub.confirmation_not_waiting", decline_text(False, language)
        )
    return {"declined": True, "text": decline_text(True, language)}


# EOF
