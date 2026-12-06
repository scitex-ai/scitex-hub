"""A submission opens a project's Live Paper to review; withdrawing closes it."""

from __future__ import annotations

from django.db import transaction

from apps.infra.project_app.models import Issue, IssueEvent

from ._common import BODY_MAX, SUBMISSION, ReviewError, label, open_submission


def live_paper_path(project) -> str:
    return f"/{project.owner.username}/{project.slug}/live/"


def submit(project, user, note: str = ""):
    """Open ``project`` for review (owner only; one open submission)."""
    if project.owner_id != getattr(user, "pk", None):
        raise ReviewError(403, "hub.owner_only", "only the owner may submit")
    if open_submission(project) is not None:
        raise ReviewError(409, "hub.already_submitted", "already open for review")
    note = (note or "").strip()[:BODY_MAX]
    live = live_paper_path(project)
    body = (note + "\n\n" if note else "") + f"Live Paper: {live}"
    with transaction.atomic():
        issue = Issue.objects.create(
            project=project,
            title=f"Open for review: {project.name}"[:255],
            description=body,
            author=user,
        )
        issue.labels.add(label(project, SUBMISSION))
        IssueEvent.objects.create(
            issue=issue,
            user=user,
            event_type="created",
            metadata={"submission": {"live_paper": live}},
        )
    return issue


def withdraw(project, user):
    """Close the open submission (owner only). Tickets stay as they are."""
    if project.owner_id != getattr(user, "pk", None):
        raise ReviewError(403, "hub.owner_only", "only the owner may withdraw")
    issue = open_submission(project)
    if issue is None:
        raise ReviewError(404, "api.not_found", "not open for review")
    issue.close(user)
    return issue


# EOF
