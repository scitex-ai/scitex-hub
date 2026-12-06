"""Collect private workspace feedback and show each author their own history."""

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .models import WorkspaceFeedback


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
    if request.method == "POST" and form.is_valid():
        entry = form.save(commit=False)
        entry.author = request.user
        entry.save()
        messages.success(request, _("Feedback saved."), extra_tags="sticky")
        return redirect("workspace_app:feedback")

    history = WorkspaceFeedback.objects.filter(author=request.user)
    page = Paginator(history, 20).get_page(request.GET.get("page"))
    return render(
        request,
        "workspace_app/feedback.html",
        {"form": form, "feedback_page": page},
    )
