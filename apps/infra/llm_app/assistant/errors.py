"""What the pane tells the user when the AI destination fails, in their language.

The provider's own error text stays in the server log (transport.py); the
user gets one sentence for the kind of failure and a Retry button.
"""

from __future__ import annotations

from django.utils import translation
from django.utils.translation import gettext as _

from .approval import not_approved_message
from .transport import TransportError


def _sentence(category: str, retry_after: float | None) -> str:
    if category == "rate_limited":
        if retry_after:
            return _(
                "The AI service is busy (its per-minute limit was reached). "
                "Try again in about %(seconds)d seconds."
            ) % {"seconds": max(1, round(retry_after))}
        return _(
            "The AI service is busy (its per-minute limit was reached). "
            "Try again in a minute."
        )
    if category == "too_large":
        return _(
            "This request is too large for the selected AI model. Start a new "
            "conversation or ask for one step at a time."
        )
    if category == "timeout":
        return _("The AI service did not answer in time. Try again.")
    if category == "unavailable":
        return _("The AI service is not reachable right now. Try again shortly.")
    if category == "not_recorded":
        return _(
            "This AI must keep a record of every message, and the record could "
            "not be written, so the turn was stopped. Try again later."
        )
    if category == "approval_required":
        return not_approved_message()
    return _("The AI service could not answer this request. Try again.")


def waiting_event(seconds: float, language: str | None = None) -> dict:
    """The stream's ``waiting`` event while the provider's per-minute limit is
    waited out (the pane shows it in place of a Retry button)."""
    with translation.override(language or translation.get_language()):
        return {
            "type": "waiting",
            "seconds": round(seconds, 1),
            "text": _("Please wait a moment (the AI service is busy)…"),
        }


def error_event(exc: TransportError, language: str | None = None) -> dict:
    """The stream's ``error`` event for ``exc``: sentence, category, Retry label."""
    with translation.override(language or translation.get_language()):
        return {
            "type": "error",
            "error": _sentence(exc.category, exc.retry_after),
            "message": _sentence(exc.category, exc.retry_after),
            "category": exc.category,
            "retry_after": exc.retry_after,
            "retry": exc.category not in ("too_large", "approval_required"),
            "retry_label": _("Retry"),
        }


# EOF
