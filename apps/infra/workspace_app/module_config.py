#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ModuleConfig: what the workspace registry knows about one app.

Split out of registry.py (size); registry.py re-exports every name here.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

logger = logging.getLogger("apps.infra.workspace_app.registry")

# Tile availability states (card hub-launcher-tile-availability-states).
# Honest can/cannot signalling AT the home icon, operator directive
# (Telegram 1483): "available" launches everywhere; "coming_soon" renders
# a badge and never navigates; "desktop_only" launches on desktop but is
# badged + blocked on a phone. The manifest is the SSoT for built-ins;
# the AppsModule catalog row carries it for store-published apps.
AVAILABILITY_STATES = ("available", "coming_soon", "desktop_only")
SCOPE_STATES = ("user", "project")


@dataclass
class ModuleConfig:
    """Configuration for a workspace module."""

    # Identity
    name: str  # URL slug, e.g. "writer"
    label: str  # Display label, e.g. "Writer"
    app_name: str  # Django app name, e.g. "writer_app"

    # Icon (one of icon_fa or icon_svg_tab/icon_svg_nav)
    icon_fa: str = ""  # Full FontAwesome class, e.g. "fas fa-pen"
    icon_svg_tab: str = ""  # Custom SVG for tab bar
    icon_svg_nav: str = ""  # Custom SVG for nav bar
    # Optional small overlay glyph on the launcher tile, e.g. "fas fa-globe".
    # My Projects and Public Projects share ONE folder icon (operator,
    # 2026-09-14); the globe badge + tile colour is what tells them apart.
    icon_badge: str = ""

    # Templates
    partial_template: str = ""  # e.g. "writer_app/writer_partial.html"

    # Does this module render a surface in the workspace shell at all?
    # Defaults to True, so a module that simply FORGOT its partial_template
    # still fails the registry check. Only a module that explicitly declares
    # `"renders_ui": false` in its manifest is exempt — an exemption that is
    # greppable and individually revisitable, rather than an empty string
    # that means both "no UI by design" and "not filled in yet".
    renders_ui: bool = True

    # Context builder (dotted path or callable)
    context_builder: str = (
        ""  # e.g. "apps.workspace.writer_app.views.index.main.build_writer_context"
    )

    # Layout / tracking
    body_class: str = ""  # e.g. "writer-page"
    track_module: str = ""  # Analytics tracking name (defaults to name)
    keyboard_shortcut: str = ""  # Alt+X shortcut key

    # Sort order in tab bar (lower = leftmost)
    order: int = 50

    # Launcher-tile category. Drives the tile's icon gradient (see
    # launcher/grid.css [data-tile-category]). The manifest is the SSOT: an app
    # declares what it IS. Previously the launcher took this from the AppsModule
    # DB row only, so any module without a seeded row fell back to "other" and
    # rendered with the generic yellow puzzle gradient — which is exactly the
    # look the operator flagged on the custom-app tiles.
    category: str = ""

    # Visibility defaults
    default_enabled: bool = True  # Show in tab bar for new users (no installations)

    # Tile availability (see AVAILABILITY_STATES above). "" means the
    # manifest declared nothing — readers fall back to the AppsModule
    # catalog row, then to "available". Never invented in a template.
    availability: str = ""
    availability_reason: str = ""
    builtin: bool = True

    # Persistence scope declared by the app manifest. Project-scoped apps get
    # the active Hub project in their launch URL; user-scoped apps do not.
    scope: str = "user"

    # The app's own manifest says it cannot open without a project
    # (registry.manifest_needs_project). A person without one is asked for it
    # before the app opens (apps_app.services.plugin_project_picker).
    needs_project: bool = False

    # Launcher-grid visibility. Some registered modules are workspace
    # panes / nav items, not standalone launcher apps — e.g. Clew (opens
    # within a manuscript) and comms (reached from the workspace, not the
    # grid). They stay fully registered (routes, tab bar, sidebar) but
    # are suppressed as launcher tiles. Default True = every module tiles.
    #
    # This comment used to say comms "lives in the left sidebar at /chat/".
    # It does not, and that sentence cost the site a page: comms is the
    # real-time MESSAGING app at /apps/comms/, while /chat/ is the LLM
    # welcome pane dispatched by my_projects_app.views.dispatch.root_dispatch.
    # They are different surfaces, and /chat/ has no registry entry at
    # all — so its absence from the launcher grid was never a decision
    # anyone made, it just followed from a mistaken identity.
    show_in_launcher: bool = True

    # Release-channel visibility. "public" (default) = visible to all users.
    # "internal" = staff/operators only (WIP apps before dogfood is stable).
    # The manifest is the SSoT; the AppsModule DB row can override per-deployment.
    visibility: str = "public"

    # The app declares that its pages are safe to look at: opening one changes
    # nothing, and every action asks for the right to write. People invited with
    # reading rights may then open them (apps_app.services.look_only).
    look_only: bool = False

    # Runtime state (set by context processor, not persisted)
    is_active: bool = False
    is_dev: bool = False  # True for private (non-published) apps
    status: str = ""  # Module status: stable, wip, beta, deprecated
    # Operator-marked experimental: shows the flask badge titled
    # "Experimental" INSTEAD of the dev-only badge. Set from the manifest
    # "experimental" key or MANIFEST_OVERRIDES; the leaf's own
    # visibility/status stay untouched.
    experimental: bool = False
    # Operator-ordered badge silence for a specific tile (e.g. Storage):
    # no badge of any kind renders. Hub-side override only.
    hide_badges: bool = False

    # LLM integration
    ai_hint: str = ""  # Short description for data-ai-hint (shown to LLM)
    accent_color: str = ""  # Module accent identifier (maps to CSS --app-accent-X)
    # The app's own assistant system text: a dotted path to a callable taking
    # an apps.infra.llm_app.assistant.app_prompt.AppPromptRequest and
    # returning str ("" = use the generic page guide). Manifest key
    # "assistant_prompt".
    assistant_prompt: str = ""

    # Documentation
    docs_slug: str = ""  # Slug for auto-registering docs page (e.g. "clew")

    # Privileges — declared capabilities with reasons (security, resources)
    privileges: list = field(default_factory=list)

    # Legal
    license: str = "AGPL-3.0"  # SPDX identifier, default matches SciTeX project license

    # Version — read from the app's manifest.json "version" key. This is the
    # single source of truth for the deployed/code version surfaced on the
    # launcher tiles and the app header (dev-loop aid). Empty when a manifest
    # omits it — callers degrade gracefully (hide the label, never break).
    version: str = ""  # e.g. "0.14.0"

    # URL override — empty means default to /apps/{name}/
    url: str = ""  # e.g. "/hub/" for top-level exceptions

    # File tree configuration
    tree_mode: str = ""  # WorkspaceMode in types.ts (defaults to name)
    allowed_extensions: list = field(default_factory=list)
    hidden_patterns: list = field(
        default_factory=lambda: ["__pycache__", "node_modules", ".git", ".venv"]
    )
    pip_package: str = ""  # Registered owner; appended to preserve positional callers.
    # What a user can do on this app's pages (manifest "actions"): each
    # row names an action and, when one exists, the API operation that does
    # it. Everything about the operation is derived from the API contract by
    # apps.infra.workspace_app.capabilities; nothing is restated here.
    actions: list = field(default_factory=list)
    # Django URL namespaces whose pages belong to this app although they are
    # not under its URL prefix (manifest "page_namespaces").
    page_namespaces: list = field(default_factory=list)

    def get_track_module(self) -> str:
        return self.track_module or self.name

    def get_url(self) -> str:
        """Return the navigation URL for this module."""
        if self.url:
            return self.url
        return f"/apps/{self.name}/"

    def get_tree_mode(self) -> str:
        return self.tree_mode or self.name

    def build_context(self, request, current_project=None) -> dict[str, Any]:
        """Build template context using the registered context builder."""
        if not self.context_builder:
            return {"current_project": current_project}
        builder = _import_builder(self.context_builder)
        if builder:
            return builder(request, current_project)
        return {"current_project": current_project}


def _import_builder(dotted_path: str) -> Optional[Callable]:
    """Import a context builder function from a dotted path."""
    try:
        from django.utils.module_loading import import_string

        return import_string(dotted_path)
    except ImportError as e:
        logger.warning(f"[registry] Cannot import context builder '{dotted_path}': {e}")
        return None


# EOF
