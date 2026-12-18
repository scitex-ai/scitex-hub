#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Workspace Module Registry — single source of truth for all workspace modules.

Every workspace module (Writer, Scholar, Hub, etc.) registers here.
Module configuration is loaded from manifest.json files in each app directory.
Templates, views, TypeScript, and validation all reference this registry
instead of maintaining separate hardcoded lists.

Usage:
    from apps.infra.workspace_app.registry import get_module, get_all_modules, is_workspace_path
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from .registry_overrides import MANIFEST_OVERRIDES

logger = logging.getLogger(__name__)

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


# Per-module overrides that cannot be expressed in JSON (e.g. SVG icons)
_MANIFEST_OVERRIDES = MANIFEST_OVERRIDES


# ---------------------------------------------------------------------------
# Manifest loading — build ModuleConfig from manifest.json files
# ---------------------------------------------------------------------------
_APPS_ROOT = Path(__file__).resolve().parent.parent.parent  # project root / apps/

# (manifest_path_relative_to_apps_root, )
_BUILTIN_MANIFEST_PATHS: list[str] = [
    "workspace/my_projects_app/manifest.json",
    "workspace/writer_app/manifest.json",
    "workspace/scholar_app/manifest.json",
    "workspace/figrecipe_app/manifest.json",
    "workspace/journal_app/manifest.json",
    "workspace/live_paper_app/manifest.json",
    # NOTE: infra/public_app/manifest.json is intentionally NOT listed here.
    # It declares name="tools", which collided with workspace/tools_app
    # (also name="tools") once tools_app gained its own manifest in 20279c9e
    # ("Fix tools 404"). tools_app is the canonical Tools workspace module
    # (fa-wrench, full tool set, same /apps/tools/ URL); public_app is the
    # public/landing-page infra app and must not double-register as a
    # duplicate workspace module — that broke get_all_modules() uniqueness.
    "workspace/public_projects_app/manifest.json",
    "workspace/docs_app/manifest.json",
    "workspace/apps_app/manifest.json",
    "workspace/console_app/manifest.json",
    "workspace/tools_app/manifest.json",
    # One launcher tile per Tools category, all served by tools_app.
    "workspace/tools_app/manifests/image.json",
    "workspace/tools_app/manifests/pdf.json",
    "workspace/tools_app/manifests/text.json",
    "workspace/tools_app/manifests/developer.json",
    "workspace/tools_app/manifests/media.json",
    "workspace/comms_app/manifest.json",
    "workspace/files_app/manifest.json",
]

# Upstream plugin-app tiles (agents, cards, storage, ...) need NO hub-side
# manifest and NO conditional probe here: the generic plugin mount lists
# each tile from the plugin's OWN manifest (register_plugin_modules, via
# the scitex.apps entry point), and only installed plugins are listed — so
# the launcher never shows a dead tile, with zero hub-side package names.


_SUPPORTED_SCHEMA_VERSIONS = {"1.0.0", "2.0.0"}


def _load_manifest(manifest_path: Path) -> dict:
    """Load and validate a manifest.json file."""
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    schema_ver = data.get("$schema_version", "1.0.0")
    if schema_ver not in _SUPPORTED_SCHEMA_VERSIONS:
        raise ValueError(
            f"Unsupported manifest schema version: {schema_ver} in {manifest_path}"
        )
    return data


def _resolve_version(data: dict) -> str:
    """Resolve an app's version from its INSTALLED pip package — the single
    source of truth, so the standalone package and the hub-embedded app always
    report the same version and cannot drift. ``pip_package`` names the
    distribution; the version is read at runtime via ``importlib.metadata``.

    Apps with no backing package (hub-internal panes like Home/Docs/Tools)
    report "" and the launcher simply omits the label — the hub's own version
    is shown once in the header, not per built-in pane. Never raises: a missing
    dist degrades to blank, never a launcher 500. A literal ``version`` in a
    manifest is IGNORED on purpose — hand-written versions ARE the drift we are
    removing (the scitex-app validator rejects them).
    """
    pkg = data.get("pip_package", "")
    if not pkg:
        return ""
    try:
        from importlib.metadata import version as _pkg_version

        return _pkg_version(pkg)
    except Exception:
        logger.warning(
            "[registry] app %r declares pip_package=%r which is not installed; "
            "version label omitted",
            data.get("name"),
            pkg,
        )
        return ""


def _resolve_leaf_manifest(data: dict) -> dict:
    """Read the INSTALLED leaf package's own ``_django/manifest.json``.

    Leaf-icon rule (SDK PR #63 rule 6, operator rule): a leaf's icon+label
    live in the leaf manifest; hub must not hand-carry copies that drift
    (figrecipe read "FigRecipe" in hub vs "Figrecipe" in the leaf). The hub
    manifest keeps its own icon/label keys as FALLBACK for leaves that do
    not ship a manifest yet — but whenever the leaf manifest exists, the
    leaf wins. Never raises: a missing dist or manifest degrades to ``{}``.
    """
    pkg = (data.get("pip_package", "") or "").replace("-", "_")
    if not pkg:
        return {}
    try:
        from importlib.resources import files as _files

        text = (_files(pkg) / "_django" / "manifest.json").read_text(
            encoding="utf-8"
        )
        leaf = json.loads(text)
        return leaf if isinstance(leaf, dict) else {}
    except Exception:
        return {}


def _resolve_availability(data: dict) -> str:
    """Validate the manifest's ``availability`` declaration.

    Raises ValueError on an unknown state so a typo fails LOUDLY at
    registry build time (the module is dropped with a logged error, same
    as an unsupported schema version) instead of silently rendering as a
    launchable tile — the exact dishonesty this field exists to remove.
    """
    availability = data.get("availability", "")
    if availability and availability not in AVAILABILITY_STATES:
        raise ValueError(
            f"Unknown availability {availability!r} in manifest for "
            f"{data.get('name')!r}; expected one of {AVAILABILITY_STATES}"
        )
    return availability


def _resolve_scope(data: dict) -> str:
    """Validate and return an app manifest's persistence scope."""
    scope = data.get("scope", "user")
    if scope not in SCOPE_STATES:
        raise ValueError(
            f"Unknown scope {scope!r} in manifest for {data.get('name')!r}; "
            f"expected one of {SCOPE_STATES}"
        )
    return scope


def _manifest_to_module_config(data: dict) -> ModuleConfig:
    """Convert a manifest dict to a ModuleConfig dataclass."""
    name = data["name"]
    overrides = _MANIFEST_OVERRIDES.get(name, {})
    effective_data = {**data, **overrides}

    leaf = _resolve_leaf_manifest(data)
    # Leaf-icon rule: the leaf manifest's icon+label win when present; the
    # hub manifest's own keys are fallback for leaves without one yet.
    label = (leaf.get("label") or data["label"]).strip() or data["label"]
    icon = (leaf.get("icon") or data.get("icon", "")).strip()
    return ModuleConfig(
        name=name,
        label=label,
        app_name=data["app_name"],
        pip_package=data.get("pip_package") or ("scitex-hub" if data.get("builtin", True) else ""),
        icon_fa=icon,
        icon_badge=data.get("icon_badge", ""),
        icon_svg_tab=overrides.get("icon_svg_tab", ""),
        icon_svg_nav=overrides.get("icon_svg_nav", ""),
        partial_template=data.get("partial_template", ""),
        renders_ui=data.get("renders_ui", True),
        context_builder=data.get("context_builder", ""),
        body_class=data.get("body_class", ""),
        keyboard_shortcut=data.get("keyboard_shortcut", ""),
        order=data.get("order", 50),
        category=data.get("category", ""),
        availability=_resolve_availability(effective_data),
        scope=_resolve_scope(effective_data),
        availability_reason=str(effective_data.get("availability_reason", "")),
        builtin=bool(effective_data.get("builtin", True)),
        default_enabled=data.get("default_enabled", True),
        show_in_launcher=data.get("show_in_launcher", True),
        visibility=data.get("visibility", "public"),
        experimental=bool(effective_data.get("experimental", False)),
        hide_badges=bool(effective_data.get("hide_badges", False)),
        ai_hint=data.get("ai_hint", ""),
        accent_color=data.get("accent_color", ""),
        docs_slug=data.get("docs_slug", ""),
        license=data.get("license", "AGPL-3.0"),
        version=_resolve_version(data),
        url=data.get("url", ""),
        privileges=data.get("privileges", []),
        actions=list(data.get("actions", [])),
        page_namespaces=list(data.get("page_namespaces", [])),
        allowed_extensions=data.get("allowed_extensions", []),
        hidden_patterns=data.get(
            "hidden_patterns",
            ["__pycache__", "node_modules", ".git", ".venv"],
        ),
    )


def _build_builtin_modules() -> list[ModuleConfig]:
    """Build the builtin modules list from manifest.json files."""
    modules = []
    for rel_path in _BUILTIN_MANIFEST_PATHS:
        manifest_path = _APPS_ROOT / rel_path
        try:
            data = _load_manifest(manifest_path)
            modules.append(_manifest_to_module_config(data))
        except Exception as e:
            logger.error("[registry] Failed to load manifest %s: %s", manifest_path, e)
    return modules


# ---------------------------------------------------------------------------
# Module Registry — loaded from manifest.json files
# ---------------------------------------------------------------------------
_BUILTIN_MODULES: list[ModuleConfig] = _build_builtin_modules()

# Mutable list: built-ins + external modules added at startup
_registry: list[ModuleConfig] = list(_BUILTIN_MODULES)
_registry_by_name: dict[str, ModuleConfig] = {m.name: m for m in _registry}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def get_module(name: str) -> Optional[ModuleConfig]:
    """Get a module config by name. Returns None if not found."""
    return _registry_by_name.get(name)


def get_all_modules() -> list[ModuleConfig]:
    """Get all registered modules sorted by order."""
    return sorted(_registry, key=lambda m: m.order)


def get_module_names() -> set[str]:
    """Get the set of all registered module names."""
    return set(_registry_by_name.keys())


# Non-module paths that should still render inside the workspace layout.
_WORKSPACE_EXTRA_PREFIXES = (
    "/accounts/",
    "/chat/",
    "/console/",
    "/files/",
    "/ai-setup/",
    "/search/",
)


def is_workspace_path(path: str) -> bool:
    """Check if a URL path belongs to a workspace module or extra workspace page."""
    if path == "/":
        return True
    for mod in sorted(_registry, key=lambda m: len(m.get_url()), reverse=True):
        if path.startswith(mod.get_url()):
            return True
    for prefix in _WORKSPACE_EXTRA_PREFIXES:
        if path.startswith(prefix):
            return True
    return False


def extract_module_from_path(path: str) -> Optional[str]:
    """Extract module name from URL path. Returns None if not a module path."""
    if path == "/":
        return "my_projects"
    for mod in sorted(_registry, key=lambda m: len(m.get_url()), reverse=True):
        if path.startswith(mod.get_url()):
            return mod.name
    # Dev-installed apps: /apps/dev__<owner>__<repo>/
    if path.startswith("/apps/dev__"):
        # Extract module name: /apps/dev__owner__repo/ → dev__owner__repo
        segment = path.split("/")[2] if len(path.split("/")) > 2 else ""
        if segment.startswith("dev__"):
            return segment
    return None


def register_module(config: ModuleConfig) -> None:
    """Register an external module at runtime."""
    if config.name in _registry_by_name:
        logger.warning(
            f"[registry] Module '{config.name}' already registered, skipping."
        )
        return
    for field_name, value in _MANIFEST_OVERRIDES.get(config.name, {}).items():
        if hasattr(config, field_name):
            setattr(config, field_name, value)
    _registry.append(config)
    _registry_by_name[config.name] = config
    logger.info(f"[registry] Registered external module: {config.name}")


def unregister_module(name: str) -> None:
    """Remove a runtime-registered module. No-op when absent.

    The symmetric partner of register_module — the registry is
    process-global, so anything that registers transiently (a
    deactivated dev-install, a test fixture) must be able to leave the
    registry exactly as it found it.
    """
    config = _registry_by_name.pop(name, None)
    if config is None:
        return
    try:
        _registry.remove(config)
    except ValueError:
        pass
    logger.info(f"[registry] Unregistered module: {name}")


def discover_external_modules() -> None:
    """Discover and register modules from pip-installed packages."""
    try:
        from importlib.metadata import entry_points

        eps = entry_points(group="scitex_modules")
        for ep in eps:
            try:
                config = ep.load()
                if isinstance(config, ModuleConfig):
                    register_module(config)
                else:
                    logger.warning(
                        f"[registry] Entry point '{ep.name}' did not return ModuleConfig"
                    )
            except Exception as e:
                logger.warning(f"[registry] Failed to load module '{ep.name}': {e}")
    except Exception:
        pass  # importlib.metadata not available or no entry points


# ---------------------------------------------------------------------------
# ModuleTestMixin — re-exported for backwards compatibility
# ---------------------------------------------------------------------------
from apps.infra.workspace_app.test_mixin import ModuleTestMixin  # noqa: E402,F401

# Run external module discovery at import time
discover_external_modules()


# EOF
