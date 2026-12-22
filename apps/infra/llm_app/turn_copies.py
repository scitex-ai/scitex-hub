"""The Hub's other copies of a recorded turn, erased when its record is.

People are told that what they sent and received is deleted after the period
(``turn_retention``), so these go in the same purge:

* ``AssistantStep``: the arguments and result of the turn's tool calls. The
  row stays without them, for the usage totals (time, tokens, tool name).
* ``ChatMessage``: the conversation as the browser saved it, marked when saved
  (:func:`is_recorded_turn`). A shared conversation shows these same rows. A
  conversation left empty goes too, and a title made from an erased message is
  reset.

``docs/ops/assistant-restricted-destinations.md`` lists the places that hold
no such content or lose it sooner.
"""

from __future__ import annotations

import json

NEW_TITLE = "New chat"


def is_recorded_turn(session, role: str, history_scope: str) -> bool:
    """Whether a message being saved belongs to a turn on a recording AI.

    ``history_scope`` is the pane's ``[destination id, project]``. The pane
    leaves it out for a failed answer or an error line: those follow the
    conversation's last question.
    """
    from .assistant.destinations import configured_entries

    try:
        scope = json.loads(history_scope or "null")
    except ValueError:
        scope = None
    if isinstance(scope, list) and scope:
        return any(e.record_turns and e.id == scope[0] for e in configured_entries())
    if role == "user":
        return False
    question = session.messages.filter(role="user").order_by("pk").last()
    return question is not None and question.recorded_turn


def erase_copies(expired, limit) -> None:
    """Erase the copies of the *expired* records' turns, started by *limit*."""
    from .models import AssistantStep, ChatMessage, ChatSession

    AssistantStep.objects.filter(turn_id__in=expired.values("turn_id")).update(
        arguments={}, result_text="", result_url=""
    )
    messages = ChatMessage.objects.filter(recorded_turn=True, created_at__lte=limit)
    erased: dict[int, list[str]] = {}
    for session_id, text in messages.values_list("session_id", "text"):
        erased.setdefault(session_id, []).append(text)
    messages.delete()
    sessions = ChatSession.objects.filter(pk__in=erased)
    sessions.filter(messages__isnull=True).delete()
    for session in sessions:
        # Made from the first words of a message, "..." after them (sessions.py).
        start = session.title.removesuffix("...").strip()
        if start and any(text.startswith(start) for text in erased[session.pk]):
            sessions.filter(pk=session.pk).update(title=NEW_TITLE)


# EOF
