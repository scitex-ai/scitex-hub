"""``hub/assistant-settings``: what the Hub assistant may do for the caller.

* ``GET   /api/v1/hub/assistant-settings/me``  ``{"id": "me", "chat_only": bool}``
* ``PATCH /api/v1/hub/assistant-settings/me``  ``{"chat_only": bool}``

``chat_only`` is the account's own setting
(``llm_app.assistant.chat_only``): on, the assistant answers but is given no
tools and no app actions, on every device. The assistant pane's switch and the
AI Providers settings page set the same value. Not booked by the meter, and
never granted to an OAuth client: only the person lifts their own limit.
"""

from __future__ import annotations

from scitex_sdk.app.api_ops import ApiOperation
from scitex_sdk.app.api_plugin import ApiField

from ._common import not_found, user_of

_H = __name__

OPERATIONS = (
    ApiOperation(
        "hub",
        "assistant-settings",
        "get",
        f"{_H}:get_assistant_settings",
        summary=(
            "Whether the caller limited the Hub assistant to conversation; "
            "assistant_setting_id is 'me'"
        ),
    ),
    ApiOperation(
        "hub",
        "assistant-settings",
        "update",
        f"{_H}:update_assistant_settings",
        summary="Limit the Hub assistant to conversation, or let it act again",
        params=(
            ApiField(
                "chat_only",
                "boolean",
                True,
                "true: it only answers; false: it may act for the caller",
            ),
        ),
    ),
)


def get_assistant_settings(call) -> dict:
    from apps.infra.llm_app.assistant.chat_only import chat_only

    if call.id != "me":
        raise not_found()
    return {"id": "me", "chat_only": chat_only(user_of(call))}


def update_assistant_settings(call) -> dict:
    from apps.infra.llm_app.assistant.chat_only import set_chat_only

    if call.id != "me":
        raise not_found()
    set_chat_only(user_of(call), call.params["chat_only"])
    return get_assistant_settings(call)


# EOF
