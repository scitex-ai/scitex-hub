"""Review tab: open review tickets on the project's Live Paper (Agentic Journal v0).

* ``/<owner>/<slug>/review/``       submission state, tickets, new ticket form
* ``/<owner>/<slug>/review/<n>/``   one ticket: thread, reply, status

The rules are scitex-agentic-journal's ``open_review``, reached through
``services.review_tickets`` and shared with /api/v1/hub/reviews; posts made
here are shown as "Human".
"""

from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.dateparse import parse_datetime
from django.utils.translation import gettext as _
from django.utils.translation import pgettext
from django.views.decorators.http import require_http_methods

from apps.infra.project_app.services import review_tickets as rt
from apps.infra.project_app.utils.project_lookup import get_project_by_owner_slug
from apps.user_content import render_user_markdown

_FILTERS = ("all", "open", "addressed", "resolved")


def status_words() -> dict:
    """The states of a ticket and the filter for all, in the reader's language."""
    return {
        "all": pgettext("review", "All"),
        "open": pgettext("review", "Open"),
        "addressed": pgettext("review", "Addressed"),
        "resolved": pgettext("review", "Resolved"),
    }


def _in_words(ticket: dict) -> dict:
    return {
        **ticket,
        "status_label": status_words()[ticket["status"]],
        "type_label": _(ticket["type_label"]) if ticket["type_label"] else "",
    }


def _what_happened(event) -> str:
    """What the event did to the ticket's state; empty = something else."""
    if event.event_type == "labeled" and event.metadata.get("label") == rt.ADDRESSED:
        return _("marked this as addressed")
    return {
        "closed": _("resolved this"),
        "reopened": _("opened this again"),
    }.get(event.event_type, "")


def _history(issue) -> list[dict]:
    """Replies and changes of the state, oldest first."""
    entries = [
        {"at": parse_datetime(post["created_at"]), "post": _with_html(post)}
        for post in rt.thread(issue)
    ]
    for event in issue.events.select_related("user"):
        if words := _what_happened(event):
            entries.append({"at": event.created_at, "event": event, "words": words})
    return sorted(entries, key=lambda entry: entry["at"])


def _sentence(exc) -> str:
    """The refusal as a sentence; the domain writes its own without a full stop."""
    text = exc.message[:1].upper() + exc.message[1:]
    return text if text.endswith((".", "。")) else text + "."


def _project(request, username, slug):
    project = get_project_by_owner_slug(username, slug)
    if not project.can_view(request.user):
        raise Http404("Project not found")
    return project


def _list_post(request, project):
    action = request.POST.get("action", "")
    user = request.user
    if action == "submit":
        rt.submit(project, user, request.POST.get("note", ""))
        messages.success(request, _("Your paper is open for review."))
    elif action == "withdraw":
        rt.withdraw(project, user)
        messages.success(request, _("Review is closed. Tickets are kept."))
    elif action == "open":
        issue = rt.open_ticket(
            project,
            rt.Poster(user=user, via=rt.via_of(request)),
            title=request.POST.get("title", ""),
            body=request.POST.get("body", ""),
            kind=request.POST.get("type", ""),
            claim=request.POST.get("claim", ""),
        )
        return redirect(
            "project_app:review_detail",
            project.owner.username,
            project.slug,
            issue.number,
        )
    return redirect("project_app:review_list", project.owner.username, project.slug)


@login_required
@require_http_methods(["GET", "POST"])
def review_list(request, username, slug):
    project = _project(request, username, slug)
    if request.method == "POST":
        try:
            return _list_post(request, project)
        except rt.ReviewError as exc:
            messages.error(request, _sentence(exc))
            return redirect("project_app:review_list", username, slug)
    status = request.GET.get("status", "all")
    if status not in _FILTERS:
        status = "all"
    claim = request.GET.get("claim", "").strip()
    tickets = rt.list_tickets(
        project, status="" if status == "all" else status, claim=claim
    )
    all_tickets = rt.list_tickets(project)
    counts = {
        s: sum(1 for t in all_tickets if rt.status_of(t) == s) for s in rt.STATUSES
    }
    counts["all"] = len(all_tickets)
    claims = rt.claims_of(project)
    context = {
        "project": project,
        "submission": rt.open_submission(project),
        "is_owner": project.owner_id == request.user.pk,
        "can_comment": project.can_comment(request.user),
        # In the order they were opened: a review reads from its first finding on.
        "tickets": [_in_words(rt.describe(t)) for t in reversed(tickets)],
        "status": status,
        "filters": [(f, status_words()[f], counts[f]) for f in _FILTERS],
        "claim": claim,
        "claims": sorted(claims.items()),
        "preselect_claim": request.GET.get("new_claim", "").strip(),
        "types": [(value, _(label)) for value, label in rt.TYPES.items()],
        "live_paper_url": f"/{project.owner.username}/{project.slug}/live/",
    }
    return render(request, "project_app/reviews/list.html", context)


def _with_html(post: dict) -> dict:
    """``post`` with its Markdown body as sanitised HTML; line breaks are kept."""
    return {
        **post,
        "body_html": render_user_markdown(
            post["body"], extensions=["extra", "nl2br", "sane_lists"]
        ),
    }


@login_required
@require_http_methods(["GET", "POST"])
def review_detail(request, username, slug, number):
    project = _project(request, username, slug)
    try:
        issue = rt.get_ticket(project, number)
    except rt.ReviewError:
        raise Http404("Ticket not found") from None
    if request.method == "POST":
        try:
            if request.POST.get("action") == "status":
                rt.set_status(
                    issue,
                    request.user,
                    request.POST.get("status", ""),
                    via=rt.via_of(request),
                )
            else:
                rt.reply(
                    issue,
                    rt.Poster(user=request.user, via=rt.via_of(request)),
                    body=request.POST.get("body", ""),
                    commit=request.POST.get("commit", ""),
                )
        except rt.ReviewError as exc:
            messages.error(request, _sentence(exc))
        return redirect("project_app:review_detail", username, slug, number)
    ticket = rt.describe(issue)
    editor = project.can_edit(request.user)
    context = {
        "project": project,
        "ticket": _with_html(_in_words(ticket)),
        "history": _history(issue),
        "is_editor": editor,
        "can_comment": project.can_comment(request.user),
        "can_close": rt.may_settle(issue, request.user, rt.via_of(request)),
        "claim_text": rt.claims_of(project).get(ticket["claim"] or "", ""),
        "live_paper_url": f"/{project.owner.username}/{project.slug}/live/",
    }
    return render(request, "project_app/reviews/detail.html", context)


# EOF
