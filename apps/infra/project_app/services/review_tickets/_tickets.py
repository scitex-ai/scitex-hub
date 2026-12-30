"""Review tickets: open, reply (optionally linking a commit), change status, list.

Thin calls into ``scitex_agentic_journal.open_review`` (which holds every
rule) over ``HubReviewStore``; they take and return hub ``Issue`` rows so the
views and API handlers stay as they are.
"""

from __future__ import annotations

from scitex_agentic_journal import open_review as aj

from ._common import Poster, require_comment, viewer_of
from ._store import HubReviewStore, record


def ticket_queryset(project):
    """Issues of ``project`` that are review tickets (made by this package)."""
    return HubReviewStore(project).queryset(created_with=aj.TICKET_KEY)


def get_ticket(project, number: int):
    """Ticket ``number`` of ``project``; ``ReviewError`` 404 if it is not one."""
    return aj.get_ticket(HubReviewStore(project), number).ref


def open_ticket(project, poster: Poster, *, title, body, kind, claim=""):
    """Open a review ticket on ``project``'s current submission."""
    require_comment(project, poster.user)
    ticket = aj.open_ticket(
        HubReviewStore(project),
        viewer_of(project, poster.user, poster.via),
        title=title,
        body=body,
        kind=kind,
        claim=claim,
        via=poster.via,
        key=poster.key_name,
    )
    return ticket.ref


def reply(issue, poster: Poster, *, body, commit=""):
    """Reply on a ticket; a commit linked by an author marks it addressed."""
    project = issue.project
    require_comment(project, poster.user)
    comment = aj.reply(
        HubReviewStore(project),
        viewer_of(project, poster.user, poster.via),
        record(issue),
        body=body,
        commit=commit,
        via=poster.via,
        key=poster.key_name,
    )
    return comment.ref


def is_ticket(issue) -> bool:
    """Whether ``issue`` is a review ticket (else an ordinary issue)."""
    return aj.is_ticket(record(issue))


def may_settle(issue, user, via: str) -> bool:
    """Whether ``user`` may resolve or reopen the ticket ``issue``."""
    viewer = viewer_of(issue.project, user, via)
    return issue.project.can_comment(user) and aj.may_resolve_or_reopen(
        viewer, record(issue)
    )


def set_status(issue, user, status: str, *, via: str = "agent"):
    """Move a ticket to ``status`` (rules: ``open_review.transition``)."""
    project = issue.project
    require_comment(project, user)
    aj.set_status(
        HubReviewStore(project), viewer_of(project, user, via), record(issue), status
    )
    issue.refresh_from_db()
    return issue


def list_tickets(project, *, status="", claim="", kind=""):
    """Tickets of ``project``, newest first, optionally filtered."""
    rows = aj.list_tickets(
        HubReviewStore(project), status=status, claim=claim, kind=kind
    )
    return [t.ref for t in rows]


# EOF
