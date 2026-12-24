"""What the pages of a project offer: its history, clone addresses, a ZIP.

Asked of the project itself, so every page with the project's header has it; a
view that forgot to pass an address used to show an empty field.
"""

from django import template
from django.urls import reverse

from apps.infra.project_app.services import project_history
from apps.infra.project_app.services.paper_import import paper_suffixes

register = template.Library()


@register.simple_tag(takes_context=True)
def repository_of(context, project) -> dict:
    remote = getattr(project, "project_type", "local") == "remote"
    address = {"username": project.owner.username, "slug": project.slug}
    request = context.get("request")
    return {
        "can_edit": request is not None and project.can_edit(request.user),
        "can_manage": request is not None and project.can_manage(request.user),
        "history": not remote and project_history.has_history(project.get_local_path()),
        "clone": project_history.clone_addresses(project),
        "zip": None if remote else reverse("project_app:archive_zip", kwargs=address),
    }


@register.simple_tag
def paper_files() -> dict:
    """What of a finished paper the installed Writer takes over."""
    suffixes = paper_suffixes()
    return {"word": ".docx" in suffixes, "zip": ".zip" in suffixes}
