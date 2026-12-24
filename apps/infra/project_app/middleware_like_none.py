"""Who may not see a project is answered as if there were none.

The project's views each refuse in their own way (404, 403, a redirect, a JSON
"Permission denied"), so a refusal told that a project of that name exists. Here
the view is asked for a project that cannot exist instead: its answer is then the
same by construction, whatever the view does.
"""

from __future__ import annotations

from .models import Project

#: No project has this slug: ``slugify`` never leaves a bare hyphen.
NO_PROJECT = "-"
_VIEWS = "apps.infra.project_app."


class LikeNoneMiddleware:
    """Swap the slug of a project the user may not see (after authentication)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view, args, kwargs):
        username, slug = kwargs.get("username"), kwargs.get("slug")
        if not (username and slug and view.__module__.startswith(_VIEWS)):
            return None
        project = (
            Project.objects.select_related("owner")
            .filter(owner__username=username, slug=slug)
            .first()
        )
        if project is not None and not project.can_view(request.user):
            kwargs["slug"] = NO_PROJECT
        return None
