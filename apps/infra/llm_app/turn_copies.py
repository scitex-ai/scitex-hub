"""The Hub's other copies of a recorded turn, erased when its record is.

People are told that what they sent and received is deleted after the period
(``turn_retention``), so these go in the same purge:

* ``AssistantStep``: the arguments and result of the turn's tool calls. The
  row stays without them, for the usage totals (time, tokens, tool name).
* ``ChatMessage``: the conversation as the browser saved it, marked when saved
  (:func:`mark`). A shared conversation shows these same rows. A conversation
  left empty goes too, and a title made from an erased message is reset. Until
  the purge ran, nobody is shown an expired one (:func:`visible_messages`).

``docs/ops/assistant-restricted-destinations.md`` lists the places that hold
no such content or lose it sooner.
"""

from __future__ import annotations

import json
import uuid
from datetime import timedelta

from django.core import signing
from django.db.models import Q
from django.utils import timezone

NEW_TITLE = "New chat"
#: The answer to a chat request names its recorded turn in this header; the
#: browser gives the name back with each message it saves of that turn.
TURN_HEADER = "X-SciTeX-Turn"
_SALT = "llm_app.recorded_turn"


def name_turn(user, turn_id: str) -> str:
    """The server's own name for a recorded turn of *user*."""
    return signing.dumps([user.pk, turn_id], salt=_SALT)


def _named_turn(user, name) -> uuid.UUID | None:
    try:
        user_id, turn_id = signing.loads(str(name), salt=_SALT)
        return uuid.UUID(turn_id) if user_id == user.pk else None
    except (signing.BadSignature, ValueError, TypeError):
        return None


def _names_recording_ai(history_scope: str) -> bool:
    """``history_scope`` is the pane's ``[destination id, project]``."""
    from .assistant.destinations import configured_entries

    try:
        scope = json.loads(history_scope or "null")
    except ValueError:
        return False
    if not isinstance(scope, list) or not scope:
        return False
    return any(e.record_turns and e.id == scope[0] for e in configured_entries())


def mark(session, user, text: str, history_scope: str, name) -> dict:
    """``recorded_turn`` and ``turn_id`` of a message being saved.

    The server decides, from what it knows; a client that leaves something out
    gets the stricter answer. A message is recorded when it names a turn of a
    recording AI (a name that is not valid counts too), when it is a text of
    one of the person's turns of the last day, when its scope names such an AI,
    or when its conversation already holds a recorded message.
    """
    from .assistant.record_history import turn_holding

    if name:
        return {"recorded_turn": True, "turn_id": _named_turn(user, name)}
    day = timezone.now() - timedelta(days=1)
    if (turn_id := turn_holding(user.pk, text, day)) is not None:
        return {"recorded_turn": True, "turn_id": turn_id}
    recorded = (
        _names_recording_ai(history_scope)
        or session.messages.filter(recorded_turn=True).exists()
    )
    return {"recorded_turn": recorded, "turn_id": None}


def _expired(limit) -> Q:
    """Messages of turns started by *limit*: by their turn, else by their age."""
    from .models import AssistantTurnRecord

    turns = AssistantTurnRecord.objects.filter(started_at__lte=limit)
    return Q(recorded_turn=True, created_at__lte=limit) | Q(
        recorded_turn=True, turn_id__in=turns.values("turn_id")
    )


def visible_messages(session):
    """The conversation's messages whose period is not over."""
    from .turn_retention import cutoff

    return session.messages.exclude(_expired(cutoff()))


def visible_title(session) -> str:
    """The conversation's title, unless it was made from an expired message."""
    from .turn_retention import cutoff

    texts = session.messages.filter(_expired(cutoff())).values_list("text", flat=True)
    return NEW_TITLE if _made_from(session.title, texts) else session.title


def _made_from(title: str, texts) -> bool:
    # Made from the first words of a message, "..." after them (sessions.py).
    start = title.removesuffix("...").strip()
    return bool(start) and any(text.startswith(start) for text in texts)


def erase_copies(expired, limit) -> None:
    """Erase the copies of the *expired* records' turns, started by *limit*."""
    from .models import AssistantStep, ChatMessage, ChatSession

    AssistantStep.objects.filter(turn_id__in=expired.values("turn_id")).update(
        arguments={}, result_text="", result_url=""
    )
    messages = ChatMessage.objects.filter(_expired(limit))
    erased: dict[int, list[str]] = {}
    for session_id, text in messages.values_list("session_id", "text"):
        erased.setdefault(session_id, []).append(text)
    messages.delete()
    sessions = ChatSession.objects.filter(pk__in=erased)
    sessions.filter(messages__isnull=True).delete()
    for session in sessions:
        if _made_from(session.title, erased[session.pk]):
            sessions.filter(pk=session.pk).update(title=NEW_TITLE)


# EOF
