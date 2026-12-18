"""Where the owner's "Share" action points, and who gets it.

Share opens Settings > Guests (invite link or guest by e-mail). It is offered
to the project OWNER only: only the owner can invite guests
(``guest_access.create_invite``), so a Share button for anyone else would lead
to a page that refuses them.

Surfaces:

- the project page: ``templates/global_base_partials/workspace_worktree_pane.html``;
- the Writer and Live Paper headers: those apps are upstream leaves rendered
  in the SDK standalone shell, so the hub stamps ``data-stx-share-url`` on the
  page (``workspace_app.middleware_site_content_frame``) and adds the action
  through the SDK AppHeader's public ``addAction`` API
  (``static/shared/ts/utils/leaf-share-action.ts``), the same host-stamping
  pattern as the header's "API" action.
"""

from __future__ import annotations

from typing import Optional

from django.urls import reverse

#: Mounted apps whose header carries the owner's Share action.
SHARE_APP_PREFIXES = ("/apps/writer/", "/apps/live-paper/")

SHARE_SECTION = "guests"


def share_url(project) -> str:
    """Settings > Guests of ``project``."""
    settings = reverse(
        "project_app:settings",
        kwargs={"username": project.owner.username, "slug": project.slug},
    )
    return f"{settings}#{SHARE_SECTION}"


def leaf_share_url(request) -> Optional[str]:
    """The Share URL for a Writer / Live Paper page, or ``None``.

    The project is the one the app opens: an explicit ``?project=owner/slug``,
    else the user's last visited project. Read only: unlike the apps' own
    resolution this never records a "last visited" project.
    """
    if not request.path.startswith(SHARE_APP_PREFIXES):
        return None
    user = getattr(request, "user", None)
    if not getattr(user, "is_authenticated", False):
        return None
    from apps.infra.project_app.services.project_scope import (
        PROJECT_QUERY_PARAM,
        find_accessible_project,
        last_visited_project,
    )

    explicit = request.GET.get(PROJECT_QUERY_PARAM)
    project = (
        find_accessible_project(user, explicit)
        if explicit
        else last_visited_project(user)
    )
    if project is None or project.owner_id != user.pk:
        return None
    return share_url(project)
