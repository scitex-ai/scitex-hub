"""Earlier messages in a turn's record: a reference, never a second copy.

A turn sends the conversation so far again. Storing that text in every later
record would keep it past its own year, so an earlier message that is already
on record for the same person is stored as ``{"turn_id", "sha256"}`` of the
turn that holds it. When that turn's record is purged its text is gone
everywhere, and the later record says so (:func:`resolved`).

An earlier message that matches nothing on record (it came from another AI, or
a client changed or invented it) is input this AI sees for the first time: it
is stored whole, marked ``"unmatched"``, and the turns after refer to it here.

``AssistantTurnText`` holds the texts by hash and goes with its record. The
hash is of the cleaned text (``record_cleaning``) without the white space
around it. A sent message may be cut, by the browser or by the server, so the
cut form of a long text is remembered too (:func:`_forms`).
"""

from __future__ import annotations

import hashlib

UNMATCHED = "unmatched"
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


def earlier_messages(row, cleaner, messages: list) -> dict[int, dict]:
    """How the messages before the turn's own question are stored, by position."""
    from apps.infra.llm_app.models import AssistantTurnText

    asked = max(
        (i for i, m in enumerate(messages) if m.get("role") == "user"), default=0
    )
    texts = {
        i: cleaner.text(str(m.get("content") or "").strip())
        for i, m in enumerate(messages[:asked])
        if m.get("role") in ("user", "assistant")
    }
    digests = {i: _digest(text) for i, text in texts.items()}
    on_record = dict(
        AssistantTurnText.objects.filter(
            user_id=row.user_id, sha256__in=set(digests.values())
        )
        .exclude(record=row)
        .order_by("record__started_at")
        .values_list("sha256", "record__turn_id")
    )
    stored, new = {}, []
    for i, text in texts.items():
        role, turn = messages[i]["role"], on_record.get(digests[i])
        if turn is not None:
            reference = {"turn_id": turn.hex, "sha256": digests[i]}
            stored[i] = {"role": role, "history": reference}
        else:
            stored[i] = {"role": role, "content": text, "history": UNMATCHED}
            new.append(text)
    if new:
        remember(row, cleaner, *new)
    return stored


def resolved(rounds: list) -> list:
    """*rounds* for a reader: each reference shows its text, or that it is gone."""
    from apps.infra.llm_app.models import AssistantTurnRecord, AssistantTurnText
    from apps.infra.llm_app.turn_retention import unexpired

    def reference(message):
        found = message.get("history") if isinstance(message, dict) else None
        return found if isinstance(found, dict) else None

    wanted = {
        ref["sha256"]
        for one in rounds
        for message in one["messages"]
        if (ref := reference(message))
    }
    texts = {
        (turn.hex, digest): text
        for turn, digest, text in AssistantTurnText.objects.filter(
            sha256__in=wanted,
            record__in=unexpired(AssistantTurnRecord.objects.all()),
        ).values_list("record__turn_id", "sha256", "text")
    }

    def shown(message):
        ref = reference(message)
        if ref is None:
            return message
        text = texts.get((ref["turn_id"], ref["sha256"]))
        if text is None:
            text = f"[deleted with turn {ref['turn_id']}]"
        return {**message, "content": text}

    return [{**one, "messages": [shown(m) for m in one["messages"]]} for one in rounds]


# EOF
