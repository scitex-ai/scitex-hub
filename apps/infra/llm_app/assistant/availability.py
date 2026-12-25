"""Tools the pane could not give the model this turn, and why: never silent.

ADR-0005 (D2): when a gate leaves a tool out (no project selected, a project
the user cannot reach, view-only access, a model that runs no tools, an app
whose steps this site has not enabled), the model is told in one system line
and the user in one plain sentence, so the answer is "select a project first"
instead of "I cannot reach that tool".
"""

from __future__ import annotations

from dataclasses import dataclass

#: Why a tool is unavailable, in the order the sentences are given.
MODEL_WITHOUT_TOOLS = "model_without_tools"
NO_PROJECT = "no_project"
PROJECT_NOT_ACCESSIBLE = "project_not_accessible"
READ_ONLY = "read_only"
APP_NOT_ENABLED = "app_not_enabled"
REASONS = (
    MODEL_WITHOUT_TOOLS,
    NO_PROJECT,
    PROJECT_NOT_ACCESSIBLE,
    READ_ONLY,
    APP_NOT_ENABLED,
)

#: Tool names one sentence lists before "and N more".
MAX_NAMED = 4


@dataclass(frozen=True)
class Unavailable:
    """The tools one gate left out (their titles), and the gate's reason."""

    reason: str
    tools: tuple[str, ...]

    def as_dict(self) -> dict:
        return {"reason": self.reason, "tools": list(self.tools)}


def grouped(pairs) -> list[Unavailable]:
    """``(reason, title)`` pairs as one entry per reason, titles once each."""
    by_reason: dict[str, list[str]] = {}
    for reason, title in pairs:
        titles = by_reason.setdefault(reason, [])
        if title and title not in titles:
            titles.append(title)
    return [
        Unavailable(reason, tuple(by_reason[reason]))
        for reason in REASONS
        if by_reason.get(reason)
    ]


def _named(tools: tuple[str, ...], more: str) -> str:
    shown = ", ".join(tools[:MAX_NAMED])
    left = len(tools) - MAX_NAMED
    return shown + (more % {"count": left} if left > 0 else "")


#: What the model is told per reason (English: system text).
_MODEL_REASONS = {
    MODEL_WITHOUT_TOOLS: "this AI model cannot run tools; the user can switch "
    "to a model that can",
    NO_PROJECT: "no project is selected; the user can choose one in the "
    "project selector",
    PROJECT_NOT_ACCESSIBLE: "the project named on this page is not one the "
    "user owns or is a collaborator on",
    READ_ONLY: "the user may only view this project, not change it",
    APP_NOT_ENABLED: "this site has not enabled this app's steps for the assistant",
}


def model_note(items: list[Unavailable]) -> str:
    """The system line naming the unavailable tools and why ("" if none)."""
    if not items:
        return ""
    lines = ["Not available in this turn (and why):"]
    for item in items:
        lines.append(
            f"- {_named(item.tools, ' and %(count)d more')}: "
            f"{_MODEL_REASONS[item.reason]}."
        )
    lines.append(
        "If the user asks for one of these, say in their language that it is "
        "not available now, why, and what they can do. Never say that you "
        "cannot reach a tool or that it does not exist."
    )
    return "\n".join(lines)


def user_note(items: list[Unavailable], *, model: str = "", language=None) -> str:
    """One plain sentence per reason, in the user's language ("" if none)."""
    if not items:
        return ""
    from django.utils import translation
    from django.utils.translation import gettext as _

    with translation.override(language or translation.get_language()):
        more = _(" and %(count)d more")
        texts = {
            MODEL_WITHOUT_TOOLS: _(
                "%(model)s cannot run app actions, so the assistant cannot "
                "use: %(tools)s. Switch to a model that can to use them."
            ),
            NO_PROJECT: _(
                "No project is selected, so the assistant cannot use: "
                "%(tools)s. Choose a project to use them."
            ),
            PROJECT_NOT_ACCESSIBLE: _(
                "The project on this page is not yours or shared with you, so "
                "the assistant cannot use: %(tools)s."
            ),
            READ_ONLY: _(
                "You can only view this project, so the assistant cannot use: "
                "%(tools)s."
            ),
            APP_NOT_ENABLED: _(
                "This app's steps are not enabled for the assistant on this "
                "site: %(tools)s."
            ),
        }
        return " ".join(
            texts[item.reason]
            % {"tools": _named(item.tools, more), "model": model or _("This model")}
            for item in items
        )


def unavailable_event(
    items: list[Unavailable], *, model: str = "", language=None
) -> dict | None:
    """The ``unavailable`` stream event the pane shows as a note, or None."""
    if not items:
        return None
    return {
        "type": "unavailable",
        "text": user_note(items, model=model, language=language),
        "items": [item.as_dict() for item in items],
    }


# EOF
