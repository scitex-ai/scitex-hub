#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Workspace context processors — inject module registry data into all templates.

Added to TEMPLATES["OPTIONS"]["context_processors"] in settings.
"""

from __future__ import annotations

import logging

from .core_panes import visible_core_panes
from .registry import extract_module_from_path, get_all_modules, is_workspace_path

logger = logging.getLogger(__name__)


def _named_in_the_path(request) -> str:
    """``owner/name`` on a project's own pages (``/<owner>/<name>/...``), else ""."""
    match = getattr(request, "resolver_match", None)
    names = getattr(match, "kwargs", None) or {}
    if names.get("username") and names.get("slug"):
        return f"{names['username']}/{names['slug']}"
    return ""


def names_a_project(request) -> bool:
    return bool(request.GET.get("project") or _named_in_the_path(request))


def linked_project(request):
    """The project the address names: ``?project=`` or a project's own page.

    ``?project=`` is owner/name, name or number. Pages without side panes
    (Writer, Scholar) do not select it, but the page still says which project it
    shows, so that the chat beside it continues that project's conversation. The
    same holds for ``/<owner>/<name>/review/``: beside it the chat showed the
    project used last, and a question went there (operator, 2026-12-24).
    """
    key = request.GET.get("project") or _named_in_the_path(request)
    if not key or not getattr(getattr(request, "user", None), "is_authenticated", False):
        return None
    from apps.infra.project_app.services.project_scope import find_accessible_project

    return find_accessible_project(request.user, key)


def workspace_context(request):
    """Provide workspace module info to all templates."""
    path = request.path
    is_ws = is_workspace_path(path)

    # /landing/ is never a workspace (hero must render outside workspace layout)
    if path == "/landing/":
        is_ws = False

    # Root "/" is a workspace only for authenticated users.
    if path == "/" and not request.user.is_authenticated:
        is_ws = False

    # User profile pages (/<username>/...) should also show workspace chrome
    if not is_ws and request.user.is_authenticated:
        is_ws = _is_user_profile_path(path)

    # /new/ renders inside workspace frame with Hub as active module
    if path.rstrip("/") == "/new" and request.user.is_authenticated:
        is_ws = True

    # Core pane paths (/chat/, /console/, /files/) → workspace with panes.
    # /chat/ also covers the session deep-link /chat/<uuid>/, so match the
    # whole /chat/ subtree — the chat pane must render there too, not just on
    # the bare /chat/ path.
    _CORE_PANE_PATHS = {"/chat/", "/console/", "/files/"}
    is_core_pane_path = path in _CORE_PANE_PATHS or path.startswith("/chat/")
    if is_core_pane_path and request.user.is_authenticated:
        is_ws = True

    # /ai-setup/ and /search/ paths → workspace with panes
    if path.startswith(("/ai-setup/", "/search/")) and request.user.is_authenticated:
        is_ws = True

    active_name = extract_module_from_path(path) if is_ws else None
    # Pages with a real module match get workspace sidebars (AI, worktree, viewer).
    # User profile pages (/<username>/) also get panes — they render inside Hub.
    # Extra workspace paths (e.g. /accounts/) get the tab bar but no sidebars.
    has_panes = is_ws and active_name is not None
    # Non-module workspace pages: user profiles get panes, others don't
    if is_ws and active_name is None:
        # Org profiles → Public Projects context; user profiles → Home context
        active_name = "public_projects" if _is_org_profile_path(path) else "my_projects"
        if request.user.is_authenticated and (
            _is_user_profile_path(path)
            or path.rstrip("/") == "/new"
            or is_core_pane_path
            or path.startswith("/accounts/")
        ):
            has_panes = True

    from apps.workspace.apps_app.services.app_audience import hidden_app_names

    hidden = hidden_app_names(getattr(request, "user", None))
    all_modules = [m for m in get_all_modules() if m.name not in hidden]
    modules = _filter_modules_for_user(request, all_modules)

    for mod in modules:
        mod.is_active = mod.name == active_name

    active_mod = None
    if active_name:
        active_mod = next((m for m in modules if m.name == active_name), None)

    # Capitalized display name for the module header (e.g. "Hub", "Writer")
    active_label = (
        active_mod.label if active_mod and hasattr(active_mod, "label") else None
    )
    if not active_label and active_name:
        active_label = active_name.capitalize()

    # Expose current_project for the worktree pane and other global partials.
    # Project-scoped apps can select a project in the URL without persisting
    # it as the last visited project. The file tree must use the same scope.
    current_project = getattr(request, "project", None)
    workspace_project = None
    if has_panes and request.user.is_authenticated:
        try:
            project_key = request.GET.get("project")
            if project_key:
                from apps.infra.project_app.services.project_scope import (
                    find_accessible_project,
                )

                workspace_project = find_accessible_project(request.user, project_key)
            else:
                from apps.infra.project_app.services.project_utils import (
                    get_current_project,
                )

                workspace_project = (
                    current_project
                    or linked_project(request)
                    or get_current_project(request)
                )
            if workspace_project is not None:
                current_project = workspace_project
        except Exception:
            pass

    return {
        "page_project": current_project or linked_project(request),
        "is_workspace_page": is_ws,
        "workspace_has_panes": has_panes,
        "stx_project_workspace_shell": (
            "workspace_app/project_workspace_shell.html"
            if workspace_project is not None
            else ""
        ),
        "workspace_modules": modules,
        "workspace_pinned_modules": _pinned_modules_for_user(request, modules),
        # The root-mounted panes this user may be OFFERED, label + route +
        # icon together, already filtered by each pane's own visibility rule
        # (apps/infra/workspace_app/core_panes.py). The sidebar renders this
        # list rather than re-deciding per item — the sidebar's hand-written
        # copy of the list is exactly what leaked href="/console/" to every
        # regular user in PR #626.
        "workspace_core_panes": visible_core_panes(request),
        "workspace_module_names_csv": ",".join(m.name for m in modules),
        "active_module_name": active_name,
        "active_module": active_mod,
        "active_module_label": active_label,
        "current_project": current_project,
        # The shell's "New project" entry: on an app page it carries
        # ?next=<this app path>, so creation returns here with the project open.
        "new_project_url": _new_project_url(request),
    }


def _new_project_url(request) -> str:
    from apps.infra.project_app.services.return_to_app import new_project_url

    return new_project_url(request)


def _is_user_profile_path(path: str) -> bool:
    """Check if path is a user profile page (/<username>/...)."""
    parts = [p for p in path.strip("/").split("/") if p]
    if not parts:
        return False
    first = parts[0]
    # Skip registered module names
    from .registry import _registry_by_name

    if first in _registry_by_name:
        return False
    # Skip known non-user URL prefixes
    _NON_USER_PREFIXES = {
        "admin",
        ".well-known",
        "funding",
        "api",
        "static",
        "media",
        "auth",
        "healthz",
        "new",
        "files",
        "accounts",
        "public",
        "internal",
        "invite",
        "dev",
        "docs",
        "landing",
        "cloud",
        "about",
        "setup",
        "open-source",
        "demos",
        "publications",
        "contributors",
        "pricing",
        "keyboard-shortcuts",
        "donate",
        "contact",
        "privacy",
        "terms",
        "cookies",
        "demo",
        "releases",
        "api-keys",
        "api-docs",
        "server-status",
        "__reload__",
        # --- Public marketing / legal / auth routes -------------------------
        # Measured missing 2026-08-15 on production, signed in as test-user:
        #     GET /tokushoho/  ->  body class="workspace-page home-page ..."
        # i.e. the 特定商取引法 disclosure — a statutory page — was being served
        # as somebody's USER PROFILE. Two consequences, both silent:
        #   1. body.workspace-page hides .site-footer, so the page's own legal
        #      links disappeared, and
        #   2. body.workspace-page is height:100vh / overflow:hidden, so the
        #      page COULD NOT SCROLL — anything below the fold was unreachable.
        # For a disclosure whose whole purpose is that prescribed information be
        # displayed, "renders but cannot be scrolled to" is not cosmetic.
        #
        # It only happened when signed in — signed-out users take another
        # branch and get a working footer — so every casual check looked fine.
        "tokushoho",
        "tokushoho-en",
        "recruit",
        "services",
        "security",
        "integrations",
        "organizations",
        "social",
        "enter",
        "billing",
        "oauth",
        "invitations",
        "status",
        # Not a page but a FILE at /robots.txt, so it has no trailing-slash
        # directory form. The classifier only sees the first path segment and
        # would call it a username like any other. Found by the sweep in
        # tests/apps/workspace_app/test_public_routes_are_not_usernames.py,
        # not by hand — which is the point of deriving that test from the URL
        # conf rather than listing known-bad routes.
        "robots.txt",
        "llms.txt",
        "llms-full.txt",
    }
    return first not in _NON_USER_PREFIXES


def _is_org_profile_path(path: str) -> bool:
    """Check if path is an organization profile (/<org-slug>/...)."""
    parts = [p for p in path.strip("/").split("/") if p]
    if not parts:
        return False
    first = parts[0]
    try:
        from apps.infra.organizations_app.models import Organization

        return Organization.objects.filter(slug=first).exists()
    except Exception:
        return False


def _filter_modules_for_user(request, modules):
    """Filter and reorder modules based on user's apps installations."""
    if not request.user.is_authenticated:
        for mod in modules:
            mod.accent_color = ""
        return modules

    try:
        from apps.workspace.apps_app.models import ModuleInstallation

        installations = {
            inst.module.module_name: inst
            for inst in ModuleInstallation.objects.filter(
                user=request.user
            ).select_related("module")
        }

        # A module's version is NOT set here, deliberately.
        #
        # There used to be a per-request query that overwrote mod.version from
        # the AppsModule/ModuleVersion tables. It was wrong twice over:
        #
        # 1. It INVERTED the source of truth. registry._resolve_version already
        #    reads the version from the app's INSTALLED pip distribution (and
        #    returns "" for hub-internal panes, so the launcher omits the label).
        #    That is the SSOT — it is what makes the standalone package and the
        #    hub-embedded app unable to drift. The DB carries a seed_apps row of
        #    "0.1.0" for every built-in, and `db_version or manifest_version`
        #    let that placeholder WIN. Every tile read "v0.1.0" — Writer showed
        #    0.1.0 instead of its real 2.26.1.
        #
        # 2. It MUTATED PROCESS-GLOBAL STATE. `modules` are the shared
        #    ModuleConfig objects from the registry, not per-request copies. So
        #    one authenticated request clobbered them for the whole process, and
        #    the "0.1.0" then leaked into renders that never run this code at
        #    all — which is why signed-out launchers showed it too.
        #
        # The registry value is already correct. Leave it alone.
    except Exception:
        # apps_app not migrated yet or other DB issue
        for mod in modules:
            mod.accent_color = ""
        return modules

    if not installations:
        # No installations = first-time user, show default-enabled modules
        result = [m for m in modules if m.default_enabled]
        for mod in result:
            mod.accent_color = ""
        result = _append_dev_apps(request.user, result)
        return result

    # Show modules unless explicitly disabled via installation record
    visible = []
    for mod in modules:
        inst = installations.get(mod.name)
        if inst is None:
            if not mod.default_enabled:
                continue  # Respect registry default_enabled=False
            # No record = default visible, keep registry order
            # mod.order already set by registry (ModuleConfig.order)
            mod.accent_color = ""
            visible.append(mod)
        elif inst.is_enabled:
            mod.order = inst.tab_order
            mod.accent_color = (inst.config or {}).get("accent_color", "")
            visible.append(mod)

    visible = _append_dev_apps(request.user, visible)
    visible.sort(key=lambda m: m.order)
    return visible


def _pinned_modules_for_user(request, modules):
    """Modules the user pinned to the sidebar (launcher 'Pin to sidebar').

    The reduced sidebar shows only Home + pinned favourites + All apps;
    pins persist per user in ModuleInstallation.config["pinned"].
    """
    if not request.user.is_authenticated:
        return []
    try:
        from apps.workspace.apps_app.views.launcher import get_pinned_module_names

        pinned_names = get_pinned_module_names(request.user)
    except Exception:
        # Degrade to an empty pin list — a context processor that raises would
        # 500 every page — but never silently: an empty sidebar looks exactly
        # like this failure from the outside, so the cause must reach the logs.
        logger.exception(
            "[workspace] Could not resolve pinned modules for %s — sidebar will "
            "render with no app entries. Is apps_app migrated?",
            request.user,
        )
        return []
    by_name = {m.name: m for m in modules}
    return [by_name[name] for name in pinned_names if name in by_name]


def _append_dev_apps(user, modules):
    """Inject dev-installed app tabs for this user."""
    try:
        from apps.workspace.apps_app.models import DevInstallation
        from apps.workspace.apps_app.services.dev_app_loader import build_module_config

        dev_installs = DevInstallation.objects.filter(user=user, is_enabled=True)
        for dev_inst in dev_installs:
            config = build_module_config(dev_inst)
            config.accent_color = ""
            config.version = "0.1.0-dev"
            modules.append(config)
    except Exception:
        pass  # apps_app not migrated yet
    return modules


# EOF
