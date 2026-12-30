"""
Issue detail view for SciTeX projects
"""

from django.contrib.auth.models import User
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.utils.translation import gettext as _

from apps.infra.project_app.models import Issue
from apps.infra.project_app.models.repository.project import active_membership_q
from apps.infra.project_app.services import review_tickets
from apps.infra.project_app.utils.project_lookup import get_project_by_owner_slug


def _what_happened(event) -> str:
    """What the event's user did, for the history; empty = nothing to show."""
    about = event.metadata
    words = {
        "closed": _("closed this issue"),
        "reopened": _("reopened this issue"),
        "renamed": _("changed the title from “%(old)s” to “%(new)s”"),
        "assigned": _("assigned %(who)s"),
        "unassigned": _("took %(who)s off this issue"),
        "labeled": _("added the label %(label)s"),
        "unlabeled": _("took the label %(label)s off"),
        "milestoned": _("set the milestone %(milestone)s"),
        "demilestoned": _("took the milestone %(milestone)s off"),
    }.get(event.event_type, "")
    return words % {
        "old": about.get("old_title", ""),
        "new": about.get("new_title", ""),
        "who": about.get("assignee", ""),
        "label": about.get("label", ""),
        "milestone": about.get("milestone", ""),
    }


def _history(issue) -> list[dict]:
    """The comments and what else happened to the issue, oldest first."""
    entries = [
        {"at": comment.created_at, "comment": comment}
        for comment in issue.comments.select_related("author")
    ]
    for event in issue.events.select_related("user"):
        if words := _what_happened(event):
            entries.append({"at": event.created_at, "event": event, "words": words})
    return sorted(entries, key=lambda entry: entry["at"])


def _may_close(request, issue) -> bool:
    """Whether the page offers to close or reopen the issue."""
    if review_tickets.is_ticket(issue):
        return review_tickets.may_settle(
            issue, request.user, review_tickets.via_of(request)
        )
    return issue.can_edit(request.user)


def issue_detail(request, username, slug, issue_number):
    """
    Display a single issue with all comments and events
    Similar to GitHub issue detail page

    Supports both user-owned and organization-owned projects.
    """
    project = get_project_by_owner_slug(username, slug)
    issue = get_object_or_404(
        Issue.objects.select_related("author", "milestone", "closed_by"),
        project=project,
        number=issue_number,
    )

    # Check permissions
    if not project.can_view(request.user):
        raise Http404("Issue not found")

    # Get labels and milestones for editing
    labels = project.issue_labels.all()
    milestones = project.issue_milestones.filter(state="open")

    # Get potential assignees (project collaborators)
    potential_assignees = project.memberships.filter(active_membership_q()).values_list(
        "user", flat=True
    )
    assignable_users = User.objects.filter(
        Q(id__in=potential_assignees) | Q(id=project.owner.id)
    ).distinct()

    context = {
        "project": project,
        "issue": issue,
        "history": _history(issue),
        "labels": labels,
        "milestones": milestones,
        "assignable_users": assignable_users,
        "can_edit": issue.can_edit(request.user),
        "can_close": _may_close(request, issue),
        "can_comment": issue.can_comment(request.user),
    }

    return render(request, "project_app/issues/detail.html", context)
