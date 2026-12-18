#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Branding template tags.

Usage in templates:
    {% load branding_tags %}
    <title>{% page_title %}</title>

Thin adapter ONLY: every rule about how a tab is spelled -- the app names,
the brand suffix, the environment / standalone marker -- lives in pure Python
in ``config/branding.py`` (and is unit-tested there). This tag just reads the
template context and delegates, so the policy stays testable without a
template renderer and can later be lifted into a shared SciTeX package.
"""

from django import template
from django.conf import settings
from django.utils.translation import gettext

from config import branding

register = template.Library()


@register.simple_tag
def hub_package_metadata():
    """Keep standalone header fragments tied to installed package metadata too."""
    from config.package_metadata import get_hub_package_metadata

    return get_hub_package_metadata()


@register.simple_tag
def hub_release_stage():
    """The Hub's release stage and its copy (one setting: SCITEX_HUB_RELEASE_STAGE).

    A tag rather than a context processor so standalone header fragments and
    partials rendered with ``render_to_string`` read the same single source.
    """
    from config.release_stage import get_release_stage

    return get_release_stage()


def _detail_from_context(context, path=""):
    """Extract the page-level detail (project name / username), or None.

    Precedence:
      1. ``page_title_detail`` -- an explicit per-view override. A view that
         wants "Account Settings · ... — SciTeX" puts the detail in its context
         rather than writing its own <title>, so the environment marker is still
         appended exactly once, by the policy, in one place.
      2. ``current_project`` / ``project`` -- the workspace project's display
         NAME, falling back to its slug.
      3. ``profile_user`` -- the username on a profile page.

    WHY NAME BEFORE SLUG. This used to read the slug only, and the slug is a
    URL token, not a label: a first-time visitor's tab said "default-project",
    while the same page rendered the project's actual name, "Handwritten
    Digits (Example)", five times in its body. Measured on the dev preview
    2026-09-05 — title "default-project · Chat — SciTeX (dev)". The browser
    tab is often the only place a user sees which project they are in, so it
    should say what the project is called.

    The slug stays as the fallback: a project with no name (or an empty one)
    still needs a title, and every existing caller that supplies only a slug
    keeps its current behaviour.
    """
    explicit = context.get("page_title_detail")
    if explicit:
        return explicit

    # Account pages, /new/ and the console are not about a project; the
    # project in their context is only the last one the user opened, and
    # naming it in the tab mislabelled them ("dotfiles — SciTeX (dev)" on
    # Settings; site audit 2026-09-14). See branding.NON_PROJECT_PREFIXES.
    if not branding.is_project_scoped(path) or path.startswith(
        branding.APP_TITLE_ONLY_PREFIXES
    ):
        return None

    for key in ("current_project", "project"):
        obj = context.get(key)
        for attr in ("name", "slug"):
            label = getattr(obj, attr, None)
            if isinstance(label, str) and label.strip():
                return label.strip()

    profile_user = context.get("profile_user")
    username = getattr(profile_user, "username", None)
    if username:
        return username

    return None


@register.simple_tag(takes_context=True)
def page_title(context):
    """Render the browser tab title for the current page.

    Pattern (see ``config.branding.page_title``):
        ``<Detail> · <App>``            hub, production
        ``<App> (dev|staging)``         hub, non-production
        ``<App> (standalone)``          standalone app
    """
    request = context.get("request")
    path = getattr(request, "path", "") or ""

    app = branding.app_for_path(path)
    if path in branding.EXACT_PAGE_NAMES or app in branding.TRANSLATED_LABELS:
        app = gettext(app)

    return branding.page_title(
        app=app,
        detail=_detail_from_context(context, path),
        env=settings.SCITEX_ENV,
        mode=settings.SCITEX_APP_MODE,
    )
