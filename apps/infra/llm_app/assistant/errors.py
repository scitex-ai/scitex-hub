"""What the pane tells the user when the AI destination fails, in their language.

The provider's own error text stays in the server log (transport.py); the
user gets one sentence for the kind of failure and a Retry button.
"""

from __future__ import annotations

from django.utils import translation
from django.utils.translation import gettext as _

from .transport import TransportError


def _sentence(category: str, retry_after: float | None) -> str:
    if category == "rate_limited":
        if retry_after:
            return _(
                "All users share this AI's limit per minute, and it is used up. Send "
                "your question again in about %(seconds)d seconds."
            ) % {"seconds": max(1, round(retry_after))}
        return _(
            "All users share this AI's limit per minute, and it is used up. Send "
            "your question again a little later."
        )
    if category == "too_large":
        return _(
            "This AI can take only little text at a time, and this answer needed "
            "more. Your question is fine: start a new conversation and send it "
            "again, or choose another AI."
        )
    if category == "timeout":
        return _("The AI service did not answer in time. Try again.")
    if category == "unavailable":
        return _("The AI service is not reachable right now. Try again shortly.")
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
            "retry": exc.category != "too_large",
            "retry_label": _("Retry"),
        }


# EOF
