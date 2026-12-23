"""``HubReviewStore``: the open-review ``ReviewStore`` on the hub's issue tables.

Storage only. Submissions, tickets and replies are ordinary
``Issue`` / ``IssueComment`` / ``IssueLabel`` / ``IssueEvent`` rows (no table
of their own, no migration), so the project's issue pages keep working. All
rules are in ``scitex_agentic_journal.open_review``; this class stores what
the domain tells it, following the store conventions of that package.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from django.db import transaction
from django.db.models import Count
from django.utils import timezone
from scitex_agentic_journal import open_review as aj

from apps.infra.project_app.models import Issue, IssueComment, IssueEvent, IssueLabel

from ._claims import claims_of
from ._common import TITLE_COLUMN, label


def record(issue) -> aj.IssueRecord:
    """The domain's view of a hub ``Issue`` (``ref`` is the issue itself)."""
    count = getattr(issue, "n_comments", None)
    return aj.IssueRecord(
        number=issue.number,
        title=issue.title,
        body=issue.description,
        author=issue.author.username,
        closed=issue.state == "closed",
        labels=frozenset(row.name for row in issue.labels.all()),
        events=tuple((e.event_type, e.metadata) for e in issue.events.all()),
        comment_count=issue.comments.count() if count is None else count,
        created_at=issue.created_at,
        updated_at=issue.updated_at,
        ref=issue,
    )


class HubReviewStore:
    """One project's open review, stored as hub issues."""

    def __init__(self, project):
        self.project = project

    def queryset(self, *, label=None, created_with=None, state=None, number=None):  # noqa: D401
        rows = Issue.objects.filter(project=self.project)
        if label is not None:
            rows = rows.filter(labels__name=label)
        if created_with is not None:
            rows = rows.filter(
                events__event_type="created", events__metadata__has_key=created_with
            )
        if state is not None:
            rows = rows.filter(state=state)
        if number is not None:
            rows = rows.filter(number=number)
        return (
            rows.select_related("author", "project__owner")
            .prefetch_related("labels", "events")
            .annotate(n_comments=Count("comments", distinct=True))
            .distinct()
            .order_by("-created_at", "-number")
        )

    # -- ReviewStore -------------------------------------------------------
    def find_issues(self, *, label=None, created_with=None, state=None, number=None):
        rows = self.queryset(
            label=label, created_with=created_with, state=state, number=number
        )
        return [record(issue) for issue in rows]

    def create_issue(self, *, by, title, body, labels, created_metadata):
        with transaction.atomic():
            issue = Issue.objects.create(
                project=self.project,
                title=title[:TITLE_COLUMN],
                description=body,
                author=by.ref,
            )
            issue.labels.add(*(label(self.project, name) for name in labels))
            IssueEvent.objects.create(
                issue=issue,
                user=by.ref,
                event_type="created",
                metadata=dict(created_metadata),
            )
        return record(issue)

    def add_comment(self, issue, *, by, body, event_key, event_payload, add_labels=()):
        row = issue.ref
        with transaction.atomic():
            comment = IssueComment.objects.create(
                issue=row, author=by.ref, content=body
            )
            IssueEvent.objects.create(
                issue=row,
                user=by.ref,
                event_type="referenced",
                metadata={event_key: {"comment_id": comment.pk, **event_payload}},
            )
            self._add_labels(row, by, add_labels)
            Issue.objects.filter(pk=row.pk).update(updated_at=timezone.now())
        return aj.CommentRecord(
            id=comment.pk,
            body=comment.content,
            author=by.username,
            created_at=comment.created_at,
            ref=comment,
        )

    def update_issue(
        self, issue, *, by, close=False, reopen=False, add_labels=(), remove_labels=()
    ):
        row = issue.ref
        if remove_labels:
            row.labels.remove(
                *IssueLabel.objects.filter(project=self.project, name__in=remove_labels)
            )
        if reopen and row.state == "closed":
            row.reopen(by.ref)
        if close and row.state != "closed":
            row.close(by.ref)
        self._add_labels(row, by, add_labels)
        row.refresh_from_db()
        return record(row)

    def _add_labels(self, row, by, names) -> None:
        """Add the labels that are not there yet; the history keeps who did."""
        there = set(row.labels.values_list("name", flat=True))
        for name in names:
            if name in there:
                continue
            added = label(self.project, name)
            row.labels.add(added)
            IssueEvent.objects.create(
                issue=row,
                user=by.ref,
                event_type="labeled",
                metadata={"label": added.name, "color": added.color},
            )

    def comments(self, issue):
        rows = issue.ref.comments.select_related("author").order_by("created_at", "pk")
        return [
            aj.CommentRecord(
                id=c.pk,
                body=c.content,
                author=c.author.username,
                created_at=c.created_at,
                ref=c,
            )
            for c in rows
        ]

    def resolve_commit(self, sha):
        try:
            root = Path(self.project.get_local_path())
            result = subprocess.run(  # noqa: S603 - fixed argv; sha is hex-checked
                [
                    "git",
                    "-C",
                    str(root),
                    "rev-parse",
                    "--verify",
                    "--quiet",
                    f"{sha}^{{commit}}",
                ],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except Exception:  # noqa: BLE001 - no repository = no such commit
            return None
        return result.stdout.strip() if result.returncode == 0 else None

    def claims(self):
        return claims_of(self.project)


# EOF
