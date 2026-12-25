"""The pane's Cancel on a confirm card: the stored call is declined, unrun.

A destructive call waits as ``needs_confirmation`` (``assistant/turn.py``);
Confirm sends the next chat message with its token (``views/chat_managed.
_confirmed_call``). Cancel answers the same stored call the other way: it is
marked ``declined`` (so neither Confirm nor a reload's redrawn card can run
it) and nothing runs. No model is called. Served as the Hub operation
``hub.assistant-confirmations.cancel`` (``hub_api/_assistant_confirmations``).
"""

#: The status a declined call is left in (``AssistantStep.status``).
DECLINED = "declined"


def decline_call(user, token: object) -> bool:
    """Mark this user's call waiting on ``token`` as declined; True if it was.

    Claimed with one conditional update, as Confirm claims it: a call already
    confirmed (or declined), or another user's, is left as it is.
    """
    from apps.infra.llm_app.models import AssistantStep

    if not isinstance(token, str) or not 16 <= len(token) <= 64:
        return False
    return bool(
        AssistantStep.objects.filter(
            user=user, confirm_token=token, status="needs_confirmation"
        ).update(status=DECLINED)
    )


# EOF
