"""Names from the open-review domain, and the hub's view of who acts.

The concepts and rules live in ``scitex_agentic_journal.open_review``; this
module re-exports its names and turns a hub user on a project into the
domain's ``Viewer``.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.contrib.auth import SESSION_KEY
from django.utils.translation import gettext as _
from scitex_agentic_journal import open_review as aj

from apps.infra.project_app.models import IssueLabel

SUBMISSION = aj.SUBMISSION
REVIEW = aj.REVIEW
ADDRESSED = aj.ADDRESSED
AGENT = aj.AGENT
HUMAN = aj.HUMAN
TYPES = aj.TYPES
STATUSES = aj.STATUSES
VIAS = aj.VIAS
ReviewError = aj.ReviewError

#: Longest title the hub's ``Issue.title`` column holds.
TITLE_COLUMN = 255


@dataclass(frozen=True)
class Poster:
    """Who posts and how: ``via`` is ``human`` (browser) or ``agent`` (API key)."""

    user: object
    via: str = "human"
    key_name: str = ""


def via_of(request) -> str:
    """``human`` for somebody who signed in to this browser session, else ``agent``.

    A request with a key or an agent's signature carries the same account, but
    no session of it.
    """
    session = getattr(request, "session", None)
    signed_in = session.get(SESSION_KEY) if session is not None else None
    return "human" if signed_in and signed_in == str(request.user.pk) else "agent"


def viewer_of(project, user, via: str = "agent") -> aj.Viewer:
    """The domain's ``Viewer`` for ``user`` on ``project`` (hub permissions).

    ``via`` says whether a person acts (``human``) or software with a key.
    """
    authenticated = bool(getattr(user, "is_authenticated", False))
    can_view = authenticated and bool(project.can_view(user))
    return aj.Viewer(
        is_person=authenticated and via == "human",
        username=user.username if authenticated else "",
        authenticated=authenticated,
        can_view=can_view,
        can_edit=can_view and bool(project.can_edit(user)),
        is_owner=project.owner_id == getattr(user, "pk", None),
        ref=user,
    )


def require_comment(project, user) -> None:
    """Refuse who may see the review but not write in it.

    The domain knows readers and authors only. Who may not even see the project
    passes here and gets the domain's own answer (the 404 of a missing paper).
    """
    if project.can_view(user) and not project.can_comment(user):
        raise ReviewError(403, "api.forbidden", _("You can only view this project."))


def label(project, name: str) -> IssueLabel:
    """The project's label ``name``, created with the journal style if absent."""
    color, description = aj.label_style(name)
    row, _created = IssueLabel.objects.get_or_create(
        project=project,
        name=name,
        defaults={"color": color, "description": description},
    )
    return row


# EOF
