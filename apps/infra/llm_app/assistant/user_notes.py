"""What the pane itself tells the user after an answer.

Some results need the user to do something the model must not be trusted to
pass on: dev, 2026-12-22, a search without a key was answered with "I cannot
search the web right now", with neither the reason nor the settings page. An
operation puts such a sentence, in the user's language and with its link, under
:data:`USER_NOTE` of its result; it follows the answer, once.
"""

from __future__ import annotations

#: The key of a step's result that holds the sentence (Markdown).
USER_NOTE = "user_note"


def collect(notes: list[str], data) -> None:
    """Add the note of a step's result to *notes*, each once."""
    note = data.get(USER_NOTE) if isinstance(data, dict) else None
    if isinstance(note, str) and note.strip() and note not in notes:
        notes.append(note)


def collect_from(notes: list[str], result) -> None:
    """Add what a step's result tells the user: its note, and the answer that is
    for the user alone (``ActionResult.for_user``)."""
    collect(notes, result.data)
    collect(notes, {USER_NOTE: result.for_user})


def followed_by(text: str, notes: list[str]) -> str:
    """*text* with the *notes* after it, a blank line apart; as it is without."""
    if not notes:
        return text
    return "\n\n".join(part for part in (text.rstrip(), *notes) if part)


# EOF
