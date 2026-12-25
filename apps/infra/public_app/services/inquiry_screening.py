"""Is an inquiry sent by a person or by a program that fills in every form?

The page carries two fields a person never notices: a trap that stays empty,
and a signed note of when the page was opened. A program fills in the trap, or
posts at once, or posts without having opened the page. Nothing about the
visitor is stored and nobody else is asked.

Nothing is lost if this is wrong: the inquiry is stored as every other one and
marked as held back in the admin list; only the mail to the operator is left
out. The form comes back with what was typed and asks to send it again. For a
person that works, as some seconds have passed by then.
"""

from __future__ import annotations

import logging

from django.core import signing
from django.utils.translation import gettext

logger = logging.getLogger(__name__)

#: The trap. The name invites programs; the template hides the field.
TRAP_FIELD = "website"
OPENED_FIELD = "opened"

#: How the admin list marks an inquiry nobody was told about on purpose.
HELD_BACK = "held back"

_SALT = "public_app.inquiry"
#: Nobody reads the form, types a name and a request, and sends it faster.
MIN_SECONDS = 3
#: A page may stay open for long before somebody writes.
MAX_SECONDS = 7 * 24 * 60 * 60


def opened_now() -> str:
    """The signed note for the page that is being rendered."""
    return signing.dumps("inquiry", salt=_SALT, compress=False)


def _reason(post) -> str:
    if (post.get(TRAP_FIELD) or "").strip():
        return "trap filled in"
    note = post.get(OPENED_FIELD) or ""
    try:
        signing.loads(note, salt=_SALT, max_age=MAX_SECONDS)
    except signing.BadSignature:  # also: missing or too old
        return "no valid note of the page"
    try:
        signing.loads(note, salt=_SALT, max_age=MIN_SECONDS)
    except signing.SignatureExpired:
        return ""
    return "sent at once"


def held_back(inquiry, post, *, source: str) -> str:
    """Mark a stored inquiry that looks automated.

    Returns the sentence for the person, or ``""`` when it is to be sent on.
    """
    reason = _reason(post)
    if not reason:
        return ""
    inquiry.record_notification(ok=False, error=f"{HELD_BACK}: {reason}")
    logger.info("[inquiry] %s from %s held back: %s", inquiry.pk, source, reason)
    return gettext("This could not be sent yet. Please press Send once more.")


def form_context() -> dict:
    """What ``public_app/_inquiry_screening.html`` needs."""
    return {
        "inquiry_opened": opened_now(),
        "inquiry_trap_field": TRAP_FIELD,
        "inquiry_opened_field": OPENED_FIELD,
    }
