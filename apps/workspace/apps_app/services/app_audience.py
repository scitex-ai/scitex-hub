#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Per-app visibility: who may see and open an app.

An app is PUBLIC (the default) unless it is restricted, by either source:

* its own manifest says ``"visibility": "restricted"`` (fails closed: only
  staff see it until an admin grants an audience), or
* an admin-set :class:`~apps.workspace.apps_app.models.AppAudience` record
  names it.

A restricted app is visible only to staff and to the users, organisation
members and project members (owner or collaborator) its record grants.
Everyone else gets no tile (Home grid and search), no sidebar, dock or
store entry, and a 404 on the app's routes and on its REST API: the same
answer as an app that does not exist.

No app is named here. Apps are matched by registry name (manifest
``slug``), routes by the registry URL, APIs by the distribution that ships
them. An API whose distribution offers no app here is named by its package
(``/api/v1/<package>/``), so it can be kept to an audience the same way.
"""

from __future__ import annotations

import logging
from functools import lru_cache

from django.db.models import Q
from django.http import Http404

logger = logging.getLogger(__name__)

#: Manifest ``visibility`` value of an app that restricts itself.
RESTRICTED = "restricted"

#: Leaf REST APIs are served at ``/api/v1/<package>/`` (config.urls).
_API_PREFIX = "/api/v1/"


def manifest_restricted_app_names() -> set[str]:
    """Apps whose own manifest restricts them (no database needed)."""
    from apps.infra.workspace_app.registry import get_all_modules

    return {m.name for m in get_all_modules() if m.visibility == RESTRICTED}


def _recorded() -> set[str]:
    from ..models import AppAudience

    return set(AppAudience.objects.values_list("app_name", flat=True))


def restricted_app_names() -> set[str]:
    """Every app restricted by its manifest or by an admin record."""
    return manifest_restricted_app_names() | _recorded()


def _is_operator(user) -> bool:
    return bool(
        getattr(user, "is_staff", False) or getattr(user, "is_superuser", False)
    )


def _granted(user, names: set[str]) -> set[str]:
    """The apps among ``names`` whose audience includes ``user``."""
    from apps.infra.project_app.services.project_scope import accessible_projects

    from ..models import AppAudience

    grants = (
        Q(users=user)
        | Q(organizations__members=user)
        | Q(projects__in=accessible_projects(user).values("pk"))
    )
    return set(
        AppAudience.objects.filter(app_name__in=names)
        .filter(grants)
        .values_list("app_name", flat=True)
    )


def hidden_app_names(user) -> frozenset[str]:
    """Names of the apps ``user`` may not see (empty for most deployments).

    Never raises: it runs on every page (chrome) and every app request. When
    the audience records cannot be read, the apps whose manifest restricts
    them stay hidden (fail closed) and a recorded-only restriction is
    skipped, the same as a deployment whose table is not migrated yet.
    """
    if _is_operator(user):
        return frozenset()
    try:
        restricted = restricted_app_names()
        if not restricted:
            return frozenset()
        if user is None or not getattr(user, "is_authenticated", False):
            return frozenset(restricted)
        return frozenset(restricted - _granted(user, restricted))
    except Exception:
        logger.exception("[app_audience] cannot resolve app visibility")
        return frozenset(manifest_restricted_app_names())


def can_see_app(user, name: str) -> bool:
    """Whether ``user`` may see and open the app registered as ``name``."""
    return name not in hidden_app_names(user)


# ---------------------------------------------------------------------------
# Routes: /apps/<slug>/... (any registry module URL)
# ---------------------------------------------------------------------------
def app_for_path(path: str):
    """The registry app whose URL prefix serves ``path``, or ``None``."""
    from apps.infra.workspace_app.registry import get_all_modules

    best = None
    for module in get_all_modules():
        prefix = module.get_url()
        if prefix.startswith("/apps/") and path.startswith(prefix):
            if best is None or len(prefix) > len(best.get_url()):
                best = module
    return best.name if best is not None else None


class AppAudienceMiddleware:
    """404 on a restricted app's routes for anyone outside its audience.

    After Authentication (``request.user`` is final) and before the plugin
    mount guard, so a non-member never learns the app exists (no login
    redirect, no 403). One prefix scan for every other request.
    """

    sync_capable = True

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith("/apps/"):
            name = app_for_path(request.path)
            if name is not None and not can_see_app(
                getattr(request, "user", None), name
            ):
                from .look_only import may_look

                if may_look(request, name) is None:
                    raise Http404
        return self.get_response(request)


# ---------------------------------------------------------------------------
# Mounted REST API: /api/v1/<package>/ (scitex.apis plugins)
# ---------------------------------------------------------------------------
def _canonical(dist: str) -> str:
    from packaging.utils import canonicalize_name

    return canonicalize_name(dist or "")


def api_owner_map(refs) -> dict[str, tuple[str, ...]]:
    """``{api package: (app names shipped by the same distribution)}``.

    An API belongs to the apps whose manifest ``pip_package`` is the
    distribution that registers the API. APIs with no such app are absent.
    """
    from apps.infra.workspace_app.registry import get_all_modules

    from .plugin_apps import _HUB_DISTRIBUTION

    # The hub's own distribution ships every built-in app and the platform
    # API; restricting one built-in must never close the whole platform API.
    host = _canonical(_HUB_DISTRIBUTION)
    by_dist: dict[str, list[str]] = {}
    for module in get_all_modules():
        if module.pip_package and _canonical(module.pip_package) != host:
            by_dist.setdefault(_canonical(module.pip_package), []).append(module.name)
    owners = {}
    for ref in refs:
        apps = by_dist.get(_canonical(getattr(ref, "distribution", "")))
        if apps:
            owners[ref.name] = tuple(apps)
    return owners


@lru_cache(maxsize=1)
def _installed_api_owners() -> dict[str, tuple[str, ...]]:
    try:
        from scitex_sdk.app.api_plugin import discover_api_plugins
    except ImportError:
        return {}
    return api_owner_map(discover_api_plugins())


def _api_owners() -> dict[str, tuple[str, ...]]:
    """Test-overridable via ``APP_AUDIENCE_API_OWNERS_OVERRIDE``."""
    from django.conf import settings

    override = getattr(settings, "APP_AUDIENCE_API_OWNERS_OVERRIDE", None)
    if override is not None:
        return dict(override)
    return _installed_api_owners()


#: The Hub's own API package: no audience record closes the platform API.
_PLATFORM_PACKAGE = "hub"


def _api_names(package: str) -> tuple[str, ...]:
    """The names an audience record can restrict the API ``package`` by."""
    if package == _PLATFORM_PACKAGE:
        return ()
    return _api_owners().get(package) or (package,)


def restricted_api_owner(path: str, user):
    """The hidden app that owns the API at ``path``, or ``None`` if allowed."""
    if not path.startswith(_API_PREFIX):
        return None
    names = _api_names(path[len(_API_PREFIX) :].split("/", 1)[0])
    if not names:
        return None
    hidden = hidden_app_names(user)
    return next((name for name in names if name in hidden), None)


def hidden_api_packages(packages, user) -> frozenset[str]:
    """Those of ``packages`` whose API answers ``user`` like a missing one.

    What lists the API (its documents, the key form, the MCP tools) leaves
    them out, by the same rule as :func:`restricted_api_owner`.
    """
    hidden = hidden_app_names(user)
    if not hidden:
        return frozenset()
    return frozenset(p for p in packages if hidden.intersection(_api_names(p)))


__all__ = [
    "RESTRICTED",
    "AppAudienceMiddleware",
    "api_owner_map",
    "app_for_path",
    "can_see_app",
    "hidden_api_packages",
    "hidden_app_names",
    "manifest_restricted_app_names",
    "restricted_api_owner",
    "restricted_app_names",
]

# EOF
