"""Which earlier messages an AI gets when the user changed the AI on the way.

An answer may repeat what a graded material says, a user may paste one, and
an operation may read files it does not name. So a conversation is not
searched for grades: a message goes only to an AI whose clearance is at least
that of the AI it was exchanged with. From an in-house AI (the highest level)
to an outside one (the lowest) nothing goes along; between equal ones
everything does.

An AI's clearance may change. A message carries the one in force when it was
exchanged, and the stricter of that and today's counts. A message that states
none (or a level this host does not know), or whose AI is unknown (none
stated, or no longer offered), counts as
exchanged with one cleared for the highest grade: before this rule an outside
AI could be given everything, and its answers may repeat it. The very AI a
message was exchanged with may always have it again.

``change-note.ts`` tells the user by the same rule.
"""

from __future__ import annotations

from functools import partial

from apps.infra.project_app.services.grades import (
    highest,
    lowest,
    may_receive,
    strictest,
)

#: Said to the AI in place of the messages it does not get.
WITHHELD_NOTE = (
    "Earlier messages of this conversation were exchanged with an AI that may "
    "receive materials you may not, so they are not shown to you. If the user "
    "refers to them, say so and ask for what you need."
)


def clearance_of(destination_id, entries) -> str:
    """The clearance of the AI *destination_id* names; the highest if unknown."""
    if isinstance(destination_id, str) and destination_id:
        for entry in entries:
            if entry.destination.matches(destination_id):
                return entry.clearance
    return highest()


def _may_get(entry, item: dict, entries) -> bool:
    """Whether *entry* may get this message."""
    writer = item.get("destination_id")
    if isinstance(writer, str) and writer and entry.destination.matches(writer):
        return True
    # ``strictest`` takes a level that is not known here as the highest.
    then = item.get("clearance") or highest()
    return may_receive(entry.clearance, strictest(then, clearance_of(writer, entries)))


def _outside_may_get(item: dict) -> bool:
    """The same for the free messages and for an AI asked with the person's own key.

    They have no entry and no clearance, so they count as cleared for the lowest
    grade. Their own messages state none and stay; only a stated higher one goes.
    """
    then = item.get("clearance")
    return not then or may_receive(lowest(), strictest(then))


def allowed_history(raw, entry, entries) -> tuple[object, bool]:
    """*raw* without the messages *entry* may not get, and whether any was left out."""
    if not isinstance(raw, list):
        return raw, False
    may_get = _outside_may_get if entry is None else partial(_may_get, entry, entries=entries)
    kept = [item for item in raw if not isinstance(item, dict) or may_get(item)]
    return kept, len(kept) < len(raw)


# EOF
