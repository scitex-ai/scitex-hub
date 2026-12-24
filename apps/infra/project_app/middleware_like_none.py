"""Which project an address names, and who may know that it exists.

An organisation's project has two addresses: under the person who made it and,
in every list and link, under the organisation. The views look for the person,
so the organisation's address is changed into that one here, for all of them.

Who may not see a project is answered as if there were none.

The project's views each refuse in their own way (404, 403, a redirect, a JSON
"Permission denied"), so a refusal told that a project of that name exists. Here
the view is asked for a project that cannot exist instead: its answer is then the
same by construction, whatever the view does.
"""

from __future__ import annotations

from .models import Project
from .utils.project_lookup import project_at

#: No project has this slug: ``slugify`` never leaves a bare hyphen.
NO_PROJECT = "-"
_VIEWS = "apps.infra.project_app."


class LikeNoneMiddleware:
    """Name the project the way the views look for it (after authentication)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view, args, kwargs):
        username, slug = kwargs.get("username"), kwargs.get("slug")
        if not (username and slug and view.__module__.startswith(_VIEWS)):
            return None
        project = project_at(
            Project.objects.select_related("owner"), username, slug
        )
        if project is None:
            return None
        if not project.can_view(request.user):
            kwargs["slug"] = NO_PROJECT
        else:
            kwargs["username"] = project.owner.username
        return None
