"""Tickets, replies and submissions as plain data (API answers and templates)."""

from __future__ import annotations

from datetime import timezone as dt_timezone

from ._common import TYPES, review_meta, status_of


def _iso(value):
    if value is None:
        return None
    return value.astimezone(dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _handle(project) -> str:
    return f"{project.owner.username}/{project.slug}"


def ticket_id(issue) -> str:
    """The API id of a ticket: ``owner~slug~number``."""
    return f"{_handle(issue.project).replace('/', '~')}~{issue.number}"


def _person(username: str, meta: dict) -> dict:
    kind = meta.get("via", "human")
    return {
        "username": username,
        "kind": kind,
        "key": meta.get("key") if kind == "agent" else None,
    }


def describe(issue) -> dict:
    """One ticket."""
    meta = review_meta(issue) or {}
    handle = _handle(issue.project)
    return {
        "id": ticket_id(issue),
        "number": issue.number,
        "project": handle,
        "title": issue.title,
        "body": issue.description,
        "type": meta.get("type"),
        "type_label": TYPES.get(meta.get("type"), ""),
        "claim": meta.get("claim"),
        "status": status_of(issue),
        "author": _person(issue.author.username, meta),
        "replies": issue.comments.count(),
        "created_at": _iso(issue.created_at),
        "updated_at": _iso(issue.updated_at),
        "web_url": f"/{handle}/review/{issue.number}/",
    }


def thread(issue) -> list:
    """Replies in order, each with how it was posted and its linked commit."""
    provenance = {}
    for event in issue.events.all():
        if event.event_type == "referenced" and isinstance(event.metadata, dict):
            meta = event.metadata.get("review_reply")
            if isinstance(meta, dict) and meta.get("comment_id"):
                provenance[meta["comment_id"]] = meta
    handle = _handle(issue.project)
    out = []
    for comment in issue.comments.select_related("author").order_by("created_at", "pk"):
        meta = provenance.get(comment.pk, {})
        commit = meta.get("commit")
        out.append(
            {
                "id": comment.pk,
                "body": comment.content,
                "author": _person(comment.author.username, meta),
                "commit": commit,
                "commit_url": f"/{handle}/commit/{commit}/" if commit else None,
                "created_at": _iso(comment.created_at),
            }
        )
    return out


def describe_submission(issue) -> dict:
    """One submission (the project's open-for-review issue)."""
    from ._tickets import ticket_queryset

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
        "open_tickets": ticket_queryset(project).filter(state="open").count(),
    }


# EOF
