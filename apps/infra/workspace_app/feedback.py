"""Collect private workspace feedback and show each author their own history."""

import json
import re

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .models import WorkspaceFeedback

PAGE_NAME = re.compile(r"[A-Za-z0-9_.:-]{1,100}\Z")
ACTIVITY_KINDS = {"page", "script_error", "request_error"}


def _recent_activity(raw):
    if not raw or len(raw) > 1600:
        return []
    try:
        events = json.loads(raw)
    except (ValueError, RecursionError):
        return []
    if not isinstance(events, list) or len(events) > 8:
        return []

    activity = []
    for event in events:
        if not isinstance(event, dict):
            continue
        kind, page, age = (event.get(key) for key in ("kind", "page", "seconds_ago"))
        if (
            isinstance(kind, str)
            and kind in ACTIVITY_KINDS
            and isinstance(page, str)
            and PAGE_NAME.fullmatch(page)
            and type(age) is int
            and 0 <= age <= 120
        ):
            activity.append({"kind": kind, "page": page, "seconds_ago": age})
    return activity


class WorkspaceFeedbackForm(forms.ModelForm):
    class Meta:
        model = WorkspaceFeedback
        fields = ("kind", "message")
        labels = {"kind": _("Type"), "message": _("Details")}
        widgets = {
            "kind": forms.Select(attrs={"class": "form-select"}),
            "message": forms.Textarea(attrs={"class": "form-control", "rows": 5}),
        }


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def feedback(request):
    """Save a submission and render the current user's feedback history."""
    form = WorkspaceFeedbackForm(request.POST if request.method == "POST" else None)
    if request.method == "POST":
        quick_submit = request.headers.get("Accept") == "application/json"
        if form.is_valid():
            entry = form.save(commit=False)
            entry.author = request.user
            if quick_submit and request.POST.get("include_activity") == "1":
                entry.recent_activity = _recent_activity(
                    request.POST.get("recent_activity")
                )
            entry.save()
            if quick_submit:
                return JsonResponse({"saved": True}, status=201)
            messages.success(request, _("Feedback sent."), extra_tags="sticky")
            return redirect("workspace_app:feedback")
        if quick_submit:
            return JsonResponse({"saved": False}, status=400)

    history = WorkspaceFeedback.objects.filter(author=request.user)
    page = Paginator(history, 20).get_page(request.GET.get("page"))
    return render(
        request,
        "workspace_app/feedback.html",
        {"form": form, "feedback_page": page},
    )
