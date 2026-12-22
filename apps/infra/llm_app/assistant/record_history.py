"""Earlier messages of a conversation, on an AI that records its use.

A turn sends the conversation so far again. Storing that text in every later
record would keep it past its own year, so:

* only a message that is on record for the same person, within its period, is
  sent at all (:func:`only_on_record`). A message whose turn was deleted, one
  from another AI and one a client changed are left out, and the pane says so
  (:func:`left_out_event`);
* a record stores each such message as ``{"turn_id", "sha256"}`` of the turn
  that holds it. When that turn's record is purged its text is gone everywhere,
  and the later record says so (:func:`resolved`).

``AssistantTurnText`` holds the texts by hash and goes with its record. The
hash is of the cleaned text (``record_cleaning``) without the white space
around it. A sent message may be cut, by the browser or by the server, so the
cut form of a long text is remembered too (:func:`_forms`).
"""

from __future__ import annotations

import hashlib
import uuid

from django.utils import translation
from django.utils.translation import gettext as _

#: Characters of one earlier message that are sent: MAX_HISTORY_CHARS in
#: embed-conversation.ts (UTF-16 units), MAX_BUDGETED_CHARS_EACH in
#: views/chat_prompt.py (code points).
SENT_CHARS = 8_000


def _forms(text: str) -> set[str]:
    """*text* as a later turn may send it: whole, or cut at the limit."""
    whole = text.strip()
    units = whole.encode("utf-16-le", "surrogatepass")[: SENT_CHARS * 2]
    by_browser = units.decode("utf-16-le", "surrogatepass")
    return {whole, by_browser.strip(), whole[:SENT_CHARS].strip()} - {""}


def _digest(cleaned: str) -> str:
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()


def remember(row, cleaner, *texts: str) -> None:
    """Keep *texts* of this turn findable for the turns after it."""
    from apps.infra.llm_app.models import AssistantTurnText

    forms = {cleaner.text(form) for text in texts for form in _forms(text)}
    AssistantTurnText.objects.bulk_create(
        AssistantTurnText(
            record=row, user_id=row.user_id, sha256=_digest(form), text=form
        )
        for form in sorted(forms)
    )


def _holding_turns(user_id: int, digests) -> dict[str, object]:
    """Of *digests*, those on record for the person now -> the newest turn's id."""
    from apps.infra.llm_app.models import AssistantTurnText
    from apps.infra.llm_app.turn_retention import cutoff

    return dict(
        AssistantTurnText.objects.filter(
            user_id=user_id,
            sha256__in=set(digests),
            record__started_at__gt=cutoff(),
        )
        .order_by("record__started_at", "record_id")
        .values_list("sha256", "record__turn_id")
    )


def turn_holding(user_id: int, text: str, since):
    """The id of the person's turn since *since* that holds *text*, or None."""
    from apps.infra.llm_app.models import AssistantTurnText

    from .record_cleaning import RecordCleaner

    found = AssistantTurnText.objects.filter(
        user_id=user_id,
        sha256=_digest(RecordCleaner().text(text.strip())),
        record__started_at__gt=since,
    ).order_by("-record__started_at")
    return found.values_list("record__turn_id", flat=True).first()


def only_on_record(user_id: int, history) -> tuple[list, int]:
    """*history* as the browser sent it, without the messages that are not on
    record any more (or never were), and how many those are."""
    from .record_cleaning import RecordCleaner

    spoken = [
        (item, str(item.get("text") or "").strip())
        for item in (history if isinstance(history, list) else [])
        if isinstance(item, dict) and item.get("role") in ("user", "assistant")
    ]
    cleaner = RecordCleaner()
    digests = [_digest(cleaner.text(t[:SENT_CHARS].strip())) for _item, t in spoken]
    held = _holding_turns(user_id, digests)
    kept = [
        item
        for (item, _t), digest in zip(spoken, digests, strict=True)
        if digest in held
    ]
    lost = sum(
        1
        for (_i, text), d in zip(spoken, digests, strict=True)
        if text and d not in held
    )
    return kept, lost


def left_out_event(language=None) -> dict:
    """What the pane shows when earlier messages were not sent."""
    with translation.override(language or translation.get_language()):
        text = _(
            "Earlier messages of this conversation are no longer available to "
            "this AI and were not sent. It only gets messages from its own "
            "records, which are deleted after their period."
        )
    return {"type": "history_left_out", "text": text}


def earlier_messages(row, cleaner, messages: list) -> dict[int, dict]:
    """How the messages before the turn's own question are stored, by position.

    Raises ``LookupError`` for one that is not on record: it must not be sent.
    """
    asked = max(
        (i for i, m in enumerate(messages) if m.get("role") == "user"), default=0
    )
    digests = {
        i: _digest(cleaner.text(str(m.get("content") or "").strip()))
        for i, m in enumerate(messages[:asked])
        if m.get("role") in ("user", "assistant")
    }
    held = _holding_turns(row.user_id, digests.values())
    if not set(digests.values()) <= held.keys():
        raise LookupError("an earlier message is not on record")
    return {
        i: {
            "role": messages[i]["role"],
            "history": {"turn_id": held[digest].hex, "sha256": digest},
        }
        for i, digest in digests.items()
    }


def _reference(message) -> dict | None:
    found = message.get("history") if isinstance(message, dict) else None
    return found if isinstance(found, dict) else None


def referred_turns(rounds: list) -> set[uuid.UUID]:
    """The turns whose texts :func:`resolved` shows in *rounds*."""
    return {
        uuid.UUID(ref["turn_id"])
        for one in rounds
        for message in one["messages"]
        if (ref := _reference(message))
    }


def resolved(rounds: list) -> list:
    """*rounds* for a reader: each reference shows its text, or that it is gone."""
    from apps.infra.llm_app.models import AssistantTurnRecord, AssistantTurnText
    from apps.infra.llm_app.turn_retention import unexpired

    wanted = {
        ref["sha256"]
        for one in rounds
        for message in one["messages"]
        if (ref := _reference(message))
    }
    texts = {
        (turn.hex, digest): text
        for turn, digest, text in AssistantTurnText.objects.filter(
            sha256__in=wanted,
            record__in=unexpired(AssistantTurnRecord.objects.all()),
        ).values_list("record__turn_id", "sha256", "text")
    }

    def shown(message):
        ref = _reference(message)
        if ref is None:
            return message
        text = texts.get((ref["turn_id"], ref["sha256"]))
        if text is None:
            text = f"[deleted with turn {ref['turn_id']}]"
        return {**message, "content": text}

    return [{**one, "messages": [shown(m) for m in one["messages"]]} for one in rounds]


# EOF
