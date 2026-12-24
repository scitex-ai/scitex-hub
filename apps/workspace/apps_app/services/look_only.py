"""Who may look at an app's pages without being in the app's audience.

Somebody invited to a project with reading rights sees the results its apps
made there, as pages and not only as files. That is all they get: GET, in the
one project the address names, for as long as the invitation lasts. The app is
told ``can_write = false`` as before, by ``Project.can_edit``.

An app is closed to them unless BOTH hold: its own manifest declares that its
pages are safe to look at (``"look_only": true``), and this deployment names it
in ``SCITEX_HUB_LOOK_ONLY_APPS``. The declaration is the app's promise, backed
by the shared test; the setting is the operator's decision.

:func:`may_look` is the only place that decides. The gate of restricted apps
(``app_audience``) and the gate of guest accounts (``guest_access``) ask it.
"""

from __future__ import annotations

#: The query parameter that names the project of a page.
PROJECT = "project"
#: Other ways to name a project. With one of them the address could mean two
#: projects, one that is checked and one that is opened.
_OTHER_NAMES = ("project_id", "scope")
_LOOKING = frozenset({"GET", "HEAD"})


def look_only_apps() -> frozenset[str]:
    """The apps whose pages people with reading rights may open here."""
    from django.conf import settings

    from apps.infra.workspace_app.registry import get_module

    named = getattr(settings, "LOOK_ONLY_APPS", ())
    return frozenset(
        name
        for name in named
        if (module := get_module(name)) is not None and module.look_only
    )


def _project_to_look_at(request):
    """The one project the address names, if the user is invited to it."""
    from apps.infra.project_app.models import ProjectMembership
    from apps.infra.project_app.models.repository.project import active_membership_q
    from apps.infra.project_app.services.project_scope import find_accessible_project

    named = request.GET.getlist(PROJECT)
    if len(named) != 1 or any(other in request.GET for other in _OTHER_NAMES):
        return None
    project = find_accessible_project(request.user, named[0])
    if project is None:
        return None
    invited = ProjectMembership.objects.filter(
        active_membership_q(), project=project, user=request.user
    ).exists()
    return project if invited else None


def may_look(request, app: str):
    """The project whose pages of *app* this request may show, or ``None``."""
    from .app_audience import can_see_app

    user = getattr(request, "user", None)
    if (
        request.method not in _LOOKING
        or user is None
        or not user.is_authenticated
        or app not in look_only_apps()
    ):
        return None
    project = _project_to_look_at(request)
    if project is None or project.can_edit(user):
        return None
    # The results of an app its owner may no longer use are not shown around.
    return project if can_see_app(project.owner, app) else None


__all__ = ["PROJECT", "look_only_apps", "may_look"]
