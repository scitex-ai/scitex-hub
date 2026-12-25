"""The opt-in "chat only" switch, and the rule that only offered tools run.

Operator, 2026-12-18: the Hub assistant has the user's full permissions by
default; narrowing it is an opt-in advanced setting. With
``UserProfile.assistant_chat_only`` on, a turn offers the model no tools and
no app actions, and its system text says it cannot act.

Whatever the setting, a turn runs only the tools it offered: a tool call the
model makes up (or one that was not offered because the user chose chat only)
is answered with a refusal, never executed or forwarded to the browser.
"""

from __future__ import annotations

from typing import Any, Iterable


def chat_only(user) -> bool:
    """Whether *user* chose chat only (anonymous users and no profile: no)."""
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    from apps.infra.accounts_app.models import UserProfile

    return UserProfile.objects.filter(user=user, assistant_chat_only=True).exists()


def set_chat_only(user, on: bool) -> None:
    """Store *user*'s choice: chat only, or full permissions."""
    from apps.infra.accounts_app.models import UserProfile

    UserProfile.objects.update_or_create(
        user=user, defaults={"assistant_chat_only": on}
    )


def offered_names(tools: Iterable[dict[str, Any]] | None) -> frozenset[str]:
    """The function names in an OpenAI-format tool list."""
    return frozenset(tool["function"]["name"] for tool in tools or ())


def refusal(name: str, offered: frozenset[str]) -> str | None:
    """The tool result for a call to *name* when it was not offered, else None."""
    if name in offered:
        return None
    return (
        f"Error: the tool {name!r} is not available in this conversation. "
        "Answer without it."
    )


# EOF
