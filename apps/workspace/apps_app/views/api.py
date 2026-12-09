#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Apps API views — install, star, toggle, reorder, config, fork, list."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from apps.infra.project_app.services.filesystem.paths import get_project_root_path
from apps.infra.project_app.services.filesystem.permissions import (
    resolve_repository_path,
)
from apps.infra.project_app.services.project_scope import find_accessible_project

from ..models import (
    AppsModule,
    ModuleInstallation,
    ModuleReview,
    ModuleStar,
)
from ..services.launcher_display import (
    DisplayOverrideRejected,
    save_display_override,
    save_favorite,
    validate_display_override,
)
from ..services.launcher_dock import (
    DOCK_CAPACITY,
    HOME_BUTTON,
    DockRejected,
    save_dock_apps,
    validate_dock_apps,
)
from ..services.launcher_links import save_link_tile_orders
from ..services.open_with import open_with_entries
from .helpers import can_view_module, ensure_builtin_modules

logger = logging.getLogger(__name__)


@never_cache
@require_GET
def api_open_with(request):
    """List installed apps that can open an existing file in an explicit project."""
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Sign in required."}, status=401)

    project_keys = request.GET.getlist("project")
    file_paths = request.GET.getlist("path")
    if (
        len(project_keys) != 1
        or len(file_paths) != 1
        or not all(project_keys[0].split("/"))
        or project_keys[0].count("/") != 1
        or not file_paths[0]
    ):
        return JsonResponse(
            {"error": "An owner/slug project and path are required."}, status=400
        )

    project = find_accessible_project(request.user, project_keys[0])
    if project is not None:
        root = get_project_root_path(project.owner, project)
        target = resolve_repository_path(root, file_paths[0]) if root else None
        if target is not None and target.is_file():
            entries = open_with_entries(project, request.user, file_paths[0])
            return JsonResponse({"entries": [asdict(entry) for entry in entries]})

    return JsonResponse({"error": "File not found."}, status=404)


@login_required
@require_http_methods(["POST"])
def api_install(request, module_name):
    """Install a module (add to user's workspace)."""
    app_module = get_object_or_404(AppsModule, module_name=module_name)
    if not can_view_module(request.user, app_module):
        return JsonResponse(
            {"success": False, "error": "Module not available."}, status=403
        )
    if app_module.availability == "coming_soon":
        return JsonResponse(
            {"success": False, "error": "Module is not available to install."},
            status=409,
        )

    _, created = ModuleInstallation.objects.get_or_create(
        user=request.user,
        module=app_module,
        defaults={"is_enabled": True, "tab_order": app_module.install_count + 50},
    )

    if not created:
        return JsonResponse(
            {"success": False, "error": "Module already installed."}, status=400
        )

    app_module.update_stats()
    return JsonResponse(
        {
            "success": True,
            "message": f"Installed {app_module.module_name}.",
            "install_count": app_module.install_count,
        }
    )


@login_required
@require_http_methods(["POST"])
def api_uninstall(request, module_name):
    """Uninstall a module (remove from user's workspace)."""
    app_module = get_object_or_404(AppsModule, module_name=module_name)

    if app_module.is_builtin:
        return JsonResponse(
            {
                "success": False,
                "error": "Built-in modules cannot be uninstalled. Use disable instead.",
            },
            status=400,
        )

    deleted, _ = ModuleInstallation.objects.filter(
        user=request.user, module=app_module
    ).delete()

    if deleted == 0:
        return JsonResponse(
            {"success": False, "error": "Module not installed."}, status=400
        )

    app_module.update_stats()
    return JsonResponse(
        {
            "success": True,
            "message": f"Uninstalled {app_module.module_name}.",
            "install_count": app_module.install_count,
        }
    )


@login_required
@require_http_methods(["POST"])
def api_toggle(request, module_name):
    """Toggle module enabled/disabled state."""
    ensure_builtin_modules()
    app_module = get_object_or_404(AppsModule, module_name=module_name)
    if app_module.availability == "coming_soon":
        return JsonResponse(
            {"success": False, "error": "Module is not available to enable."},
            status=409,
        )
    installation = ModuleInstallation.objects.filter(
        user=request.user, module=app_module
    ).first()

    if not installation:
        installation = ModuleInstallation.objects.create(
            user=request.user,
            module=app_module,
            is_enabled=False,
            tab_order=50,
        )
    else:
        installation.is_enabled = not installation.is_enabled
        installation.save(update_fields=["is_enabled"])

    return JsonResponse(
        {
            "success": True,
            "is_enabled": installation.is_enabled,
            "message": f"{'Enabled' if installation.is_enabled else 'Disabled'} {module_name}.",
        }
    )


@login_required
@require_http_methods(["POST"])
def api_star(request, module_name):
    """Star a module."""
    app_module = get_object_or_404(AppsModule, module_name=module_name)

    _, created = ModuleStar.objects.get_or_create(user=request.user, module=app_module)
    if not created:
        return JsonResponse({"success": False, "error": "Already starred."}, status=400)

    app_module.update_stats()
    return JsonResponse(
        {
            "success": True,
            "star_count": app_module.star_count,
            "message": f"Starred {module_name}.",
        }
    )


@login_required
@require_http_methods(["POST"])
def api_unstar(request, module_name):
    """Unstar a module."""
    app_module = get_object_or_404(AppsModule, module_name=module_name)

    deleted, _ = ModuleStar.objects.filter(
        user=request.user, module=app_module
    ).delete()
    if deleted == 0:
        return JsonResponse({"success": False, "error": "Not starred."}, status=400)

    app_module.update_stats()
    return JsonResponse(
        {
            "success": True,
            "star_count": app_module.star_count,
            "message": f"Unstarred {module_name}.",
        }
    )


@login_required
@require_http_methods(["POST"])
def api_review(request, module_name):
    """Create or update a review for a module."""
    app_module = get_object_or_404(AppsModule, module_name=module_name)

    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"success": False, "error": "Invalid JSON."}, status=400)

    rating = data.get("rating")
    title = data.get("title", "")
    body = data.get("body", "")

    if not rating or not (1 <= int(rating) <= 5):
        return JsonResponse(
            {"success": False, "error": "Rating must be 1-5."}, status=400
        )

    is_installer = ModuleInstallation.objects.filter(
        user=request.user, module=app_module
    ).exists()

    review, created = ModuleReview.objects.update_or_create(
        user=request.user,
        module=app_module,
        defaults={
            "rating": int(rating),
            "title": title,
            "body": body,
            "is_from_installer": is_installer,
        },
    )

    app_module.update_stats()
    return JsonResponse(
        {
            "success": True,
            "created": created,
            "avg_rating": float(app_module.avg_rating),
            "message": f"{'Created' if created else 'Updated'} review.",
        }
    )


@login_required
@require_http_methods(["POST"])
def api_reorder(request):
    """Reorder user's installed modules (including dev apps)."""
    from ..models import DevInstallation

    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"success": False, "error": "Invalid JSON."}, status=400)

    order = data.get("order", [])
    if not isinstance(order, list):
        return JsonResponse(
            {"success": False, "error": "order must be a list of module names."},
            status=400,
        )

    installations = {
        inst.module.module_name: inst
        for inst in ModuleInstallation.objects.filter(user=request.user).select_related(
            "module"
        )
    }
    dev_installations = {
        inst.module_name: inst
        for inst in DevInstallation.objects.filter(user=request.user)
    }

    # Build AppsModule lookup for auto-creating missing installations
    all_modules = {m.module_name: m for m in AppsModule.objects.all()}

    for idx, name in enumerate(order):
        # 1000+ keeps explicit reorders clear of the curated launcher
        # positions (10..110) and the incidental defaults (50/95), so a
        # user's chosen order always wins in the launcher's _build_tiles.
        tab_order = 1000 + idx
        if name in installations:
            inst = installations[name]
            inst.tab_order = tab_order
            inst.save(update_fields=["tab_order"])
        elif name in dev_installations:
            # Persist order for dev apps
            dev_inst = dev_installations[name]
            dev_inst.tab_order = tab_order
            dev_inst.save(update_fields=["tab_order"])
        elif name in all_modules and all_modules[name].availability != "coming_soon":
            # Auto-create installation for modules without one (e.g. clew)
            inst, _created = ModuleInstallation.objects.update_or_create(
                user=request.user,
                module=all_modules[name],
                defaults={"is_enabled": True, "tab_order": tab_order},
            )
            installations[name] = inst

    # Link tiles (Chat, Settings) have no AppsModule row; keep their positions
    # too, or the first drag would jump them to the front of the grid.
    save_link_tile_orders(request.user, order)

    return JsonResponse({"success": True, "message": "Tab order updated."})


@login_required
@require_http_methods(["POST"])
def api_dock(request):
    """Save which apps the user keeps in the dock, in order."""
    from .launcher import _build_tiles

    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"success": False, "error": "Invalid JSON."}, status=400)

    ensure_builtin_modules()
    known_apps = {
        tile["name"]
        for tile in _build_tiles(request)
        if not tile["is_add_slot"] and not tile.get("is_planned")
    } | {HOME_BUTTON}
    try:
        dock_apps = validate_dock_apps(data.get("dock"), known_apps)
        save_dock_apps(request.user, dock_apps)
    except DockRejected:
        return JsonResponse(
            {
                "success": False,
                "error": "Dock request rejected.",
                "capacity": DOCK_CAPACITY,
            },
            status=400,
        )
    return JsonResponse({"success": True, "dock": dock_apps, "capacity": DOCK_CAPACITY})


@login_required
@require_http_methods(["POST"])
def api_update_config(request, module_name):
    """Update per-user config for a module installation."""
    app_module = get_object_or_404(AppsModule, module_name=module_name)
    inst = ModuleInstallation.objects.filter(
        user=request.user, module=app_module
    ).first()
    if not inst:
        return JsonResponse(
            {"success": False, "error": "Module not installed."}, status=400
        )

    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"success": False, "error": "Invalid JSON."}, status=400)

    # Merge incoming keys into existing config
    config = inst.config or {}
    for key, value in data.get("config", {}).items():
        if value is None:
            config.pop(key, None)
        else:
            config[key] = value
    inst.config = config
    inst.save(update_fields=["config"])
    return JsonResponse({"success": True, "config": inst.config})


@login_required
@require_http_methods(["POST"])
def api_launcher_display(request, module_name):
    """Save safe, per-user launcher display metadata without changing the app."""
    app_module = get_object_or_404(AppsModule, module_name=module_name)
    if not can_view_module(request.user, app_module):
        return JsonResponse(
            {"success": False, "error": "Module not available."}, status=403
        )
    ensure_builtin_modules()
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"success": False, "error": "Invalid JSON."}, status=400)
    try:
        if "favorite" in data:
            if not isinstance(data["favorite"], bool):
                raise DisplayOverrideRejected("Favorite must be true or false.")
            save_favorite(request.user, module_name, data["favorite"])
            return JsonResponse({"success": True, "favorite": data["favorite"]})
        override = (
            None if data.get("reset") is True else validate_display_override(data)
        )
        save_display_override(request.user, module_name, override)
    except (AttributeError, DisplayOverrideRejected):
        logger.warning("Display override rejected", exc_info=True)
        return JsonResponse(
            {"success": False, "error": "Display override rejected."}, status=400
        )
    return JsonResponse({"success": True, "override": override})


@login_required
@require_http_methods(["POST"])
def api_fork(request, module_name):
    """Fork a user app's source project into the requester's Gitea account."""
    app_module = get_object_or_404(AppsModule, module_name=module_name)
    if not app_module.project:
        return JsonResponse(
            {"success": False, "error": "No source project to fork."}, status=400
        )
    if app_module.is_builtin:
        return JsonResponse(
            {"success": False, "error": "Built-in modules cannot be forked."},
            status=400,
        )

    try:
        from apps.infra.gitea_app.api_client import GiteaClient

        client = GiteaClient()
        owner = app_module.project.owner.username
        repo = app_module.project.slug
        result = client.fork_repository(owner, repo, organization=request.user.username)
        fork_url = f"/{request.user.username}/{result.get('name', repo)}/"
        return JsonResponse({"success": True, "url": fork_url})
    except Exception:
        logger.exception("Failed to fork app source")
        return JsonResponse(
            {"success": False, "error": "Unable to fork app source."}, status=500
        )


@require_http_methods(["GET"])
def api_list_public(request):
    """Public JSON listing of all public apps (unauthenticated)."""
    apps = []
    # Prefetch versions once: shows_verified_badge() reads the prefetched
    # cache per row instead of issuing N queries (strict mode is production).
    # Meta.ordering (-released_at) makes cached[0] the latest release.
    for module in AppsModule.objects.filter(visibility="public").prefetch_related(
        "versions"
    ):
        # is_verified here is the BADGE decision (version-pinned in
        # production), not the raw certification flag.
        apps.append(
            {
                "module_name": module.module_name,
                "short_description": module.short_description,
                "category": module.category,
                "star_count": module.star_count,
                "install_count": module.install_count,
                "is_builtin": module.is_builtin,
                "is_verified": module.shows_verified_badge(),
                "status": module.status,
            }
        )
    return JsonResponse({"success": True, "apps": apps})


# EOF
