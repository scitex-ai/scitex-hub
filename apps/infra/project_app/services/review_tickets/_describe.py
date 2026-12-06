"""Tickets, replies and submissions as plain data (API answers and templates).

The journal's fields (type, claim, status, who posted and how) come from
``scitex_agentic_journal.open_review``; this module adds the hub's ids, URLs
and time format.
"""

from __future__ import annotations

from datetime import timezone as dt_timezone

from scitex_agentic_journal import open_review as aj

from ._store import HubReviewStore, record


def _iso(value):
    if value is None:
        return None
    return value.astimezone(dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _handle(project) -> str:
    return f"{project.owner.username}/{project.slug}"


def ticket_id(issue) -> str:
    """The API id of a ticket: ``owner~slug~number``."""
    return f"{_handle(issue.project).replace('/', '~')}~{issue.number}"


def status_of(issue) -> str:
    return aj.status_of(record(issue))


def describe(issue) -> dict:
    """One ticket."""
    ticket = record(issue)
    fields = aj.ticket_fields(ticket)
    handle = _handle(issue.project)
    return {
        "id": ticket_id(issue),
        "number": issue.number,
        "project": handle,
        "title": issue.title,
        "body": issue.description,
        "type": fields["type"],
        "type_label": fields["type_label"],
        "claim": fields["claim"],
        "status": fields["status"],
        "author": fields["author"],
        "replies": ticket.comment_count,
        "created_at": _iso(issue.created_at),
        "updated_at": _iso(issue.updated_at),
        "web_url": f"/{handle}/review/{issue.number}/",
    }


def thread(issue) -> list:
    """Replies in order, each with how it was posted and its linked commit."""
    handle = _handle(issue.project)
    out = []
    for row in aj.thread(HubReviewStore(issue.project), record(issue)):
        commit = row["commit"]
        out.append(
            {
                "id": row["id"],
                "body": row["body"],
                "author": row["author"],
                "commit": commit,
                "commit_url": f"/{handle}/commit/{commit}/" if commit else None,
                "created_at": _iso(row["created_at"]),
            }
        )
    return out


def describe_submission(issue) -> dict:
    """One submission (the project's open-for-review issue)."""
    project = issue.project
    handle = _handle(project)
    return {
        "id": handle.replace("/", "~"),
        "project": handle,
        "title": project.name,
        "note": issue.description,
        "open": issue.state == "open",
        "submitted_at": _iso(issue.created_at),
        "live_paper_url": f"/{handle}/live/",
        "review_url": f"/{handle}/review/",
        "open_tickets": aj.open_ticket_count(HubReviewStore(project)),
    }


# EOF
