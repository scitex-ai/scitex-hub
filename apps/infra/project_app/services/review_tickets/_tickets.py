"""Review tickets: open, reply (optionally linking a commit), change status, list."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from django.db import transaction
from django.utils import timezone

from apps.infra.project_app.models import Issue, IssueComment, IssueEvent, IssueLabel

from ._claims import claims_of
from ._common import (
    ADDRESSED,
    AGENT,
    BODY_MAX,
    CLAIM_MAX,
    HUMAN,
    REVIEW,
    STATUSES,
    TITLE_MAX,
    TYPES,
    VIAS,
    Poster,
    ReviewError,
    clean_text,
    label,
    open_submission,
    require_viewer,
    review_meta,
)

_SHA = re.compile(r"^[0-9a-fA-F]{7,40}$")
_CLAIM_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/-]*$")


def ticket_queryset(project):
    """Issues of ``project`` that are review tickets (made by this package)."""
    return (
        Issue.objects.filter(
            project=project,
            events__event_type="created",
            events__metadata__has_key="review",
        )
        .select_related("author", "project__owner")
        .prefetch_related("labels", "events")
        .distinct()
    )


def get_ticket(project, number: int):
    """Ticket ``number`` of ``project``; ``ReviewError`` 404 if it is not one."""
    issue = ticket_queryset(project).filter(number=number).first()
    if issue is None:
        raise ReviewError(404, "api.not_found", "not found")
    return issue


def _bad_status() -> ReviewError:
    return ReviewError(
        400, "api.invalid_parameter", f"status must be one of {', '.join(STATUSES)}"
    )


def _checked_claim(project, claim: str) -> str:
    claim = (claim or "").strip()
    if not claim:
        return ""
    if len(claim) > CLAIM_MAX or not _CLAIM_ID.match(claim):
        raise ReviewError(400, "hub.unknown_claim", "not a claim of this paper")
    if claim not in claims_of(project):
        raise ReviewError(400, "hub.unknown_claim", "not a claim of this paper")
    return claim


def open_ticket(project, poster: Poster, *, title, body, kind, claim=""):
    """Open a review ticket on ``project``'s current submission."""
    require_viewer(project, poster.user)
    if open_submission(project) is None:
        raise ReviewError(409, "hub.not_open_for_review", "not open for review")
    if kind not in TYPES:
        raise ReviewError(
            400, "api.invalid_parameter", f"type must be one of {', '.join(TYPES)}"
        )
    if poster.via not in VIAS:
        raise ValueError(f"via must be one of {VIAS}")
    title = clean_text(title, TITLE_MAX, "title")
    body = clean_text(body, BODY_MAX, "body")
    claim = _checked_claim(project, claim)
    meta = {"type": kind, "claim": claim or None, **poster.as_metadata()}
    with transaction.atomic():
        issue = Issue.objects.create(
            project=project,
            title=(f"[{claim}] {title}" if claim else title)[:255],
            description=body,
            author=poster.user,
        )
        issue.labels.add(
            label(project, REVIEW),
            label(project, TYPES[kind]),
            label(project, AGENT if poster.via == "agent" else HUMAN),
        )
        IssueEvent.objects.create(
            issue=issue,
            user=poster.user,
            event_type="created",
            metadata={"review": meta},
        )
    return issue


def verify_commit(project, sha: str) -> str:
    """The full sha of ``sha`` in the project's repository, else 400."""
    sha = (sha or "").strip()
    if not _SHA.match(sha):
        raise ReviewError(400, "hub.unknown_commit", "not a commit sha")
    try:
        root = Path(project.get_local_path())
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
        result = None
    full = result.stdout.strip() if result is not None else ""
    if result is None or result.returncode != 0 or not _SHA.match(full):
        raise ReviewError(400, "hub.unknown_commit", "commit not found in this project")
    return full.lower()


def reply(issue, poster: Poster, *, body, commit=""):
    """Reply on a ticket; a commit linked by an author marks it addressed."""
    project = issue.project
    require_viewer(project, poster.user)
    body = clean_text(body, BODY_MAX, "body")
    full_sha = verify_commit(project, commit) if (commit or "").strip() else ""
    with transaction.atomic():
        comment = IssueComment.objects.create(
            issue=issue, author=poster.user, content=body
        )
        meta = {"comment_id": comment.pk, **poster.as_metadata()}
        if full_sha:
            meta["commit"] = full_sha
        IssueEvent.objects.create(
            issue=issue,
            user=poster.user,
            event_type="referenced",
            metadata={"review_reply": meta},
        )
        if full_sha and project.can_edit(poster.user) and issue.state == "open":
            issue.labels.add(label(project, ADDRESSED))
        Issue.objects.filter(pk=issue.pk).update(updated_at=timezone.now())
    return comment


def set_status(issue, user, status: str):
    """Move a ticket to ``status``.

    addressed: the project's authors (editors). resolved / open: the ticket's
    author or the project's authors.
    """
    if status not in STATUSES:
        raise _bad_status()
    project = issue.project
    require_viewer(project, user)
    editor = project.can_edit(user)
    if status == "addressed":
        if not editor:
            raise ReviewError(
                403, "api.forbidden", "only the authors may mark addressed"
            )
        if issue.state == "closed":
            issue.reopen(user)
        issue.labels.add(label(project, ADDRESSED))
    elif not (editor or issue.author_id == user.pk):
        raise ReviewError(
            403, "api.forbidden", "only the ticket's author or the authors may do this"
        )
    elif status == "resolved":
        if issue.state != "closed":
            issue.close(user)
    else:  # open
        issue.labels.remove(*IssueLabel.objects.filter(project=project, name=ADDRESSED))
        if issue.state == "closed":
            issue.reopen(user)
    issue.refresh_from_db()
    return issue


def list_tickets(project, *, status="", claim="", kind=""):
    """Tickets of ``project``, newest first, optionally filtered."""
    rows = ticket_queryset(project).order_by("-created_at", "-number")
    if status == "resolved":
        rows = rows.filter(state="closed")
    elif status == "addressed":
        rows = rows.filter(state="open", labels__name=ADDRESSED)
    elif status == "open":
        rows = rows.filter(state="open").exclude(labels__name=ADDRESSED)
    elif status:
        raise _bad_status()
    tickets = list(rows.distinct())
    if claim or kind:
        tickets = [
            t
            for t in tickets
            if (not claim or (review_meta(t) or {}).get("claim") == claim)
            and (not kind or (review_meta(t) or {}).get("type") == kind)
        ]
    return tickets


# EOF
