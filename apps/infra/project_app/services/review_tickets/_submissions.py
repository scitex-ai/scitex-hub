"""A submission opens a project's Live Paper to review; withdrawing closes it.

The rules are ``scitex_agentic_journal.open_review.submit`` / ``withdraw``;
this module supplies the hub's paper title and Live Paper path.
"""

from __future__ import annotations

from scitex_agentic_journal import open_review as aj

from ._common import viewer_of
from ._store import HubReviewStore


def live_paper_path(project) -> str:
    return f"/{project.owner.username}/{project.slug}/live/"


def open_submission(project):
    """The project's open submission issue, or ``None``."""
    found = aj.open_submission(HubReviewStore(project))
    return found.ref if found is not None else None


def submit(project, user, note: str = ""):
    """Open ``project`` for review (owner only; one open submission)."""
    issue = aj.submit(
        HubReviewStore(project),
        viewer_of(project, user),
        note,
        paper_title=project.name,
        live_paper_path=live_paper_path(project),
    )
    return issue.ref


def withdraw(project, user):
    """Close the open submission (owner only). Tickets stay as they are."""
    return aj.withdraw(HubReviewStore(project), viewer_of(project, user)).ref


# EOF
