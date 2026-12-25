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
from pathlib import Path
from typing import Optional

from .module_config import (  # noqa: F401 (re-exported)
    AVAILABILITY_STATES,
    SCOPE_STATES,
    ModuleConfig,
    _import_builder,
)
from .registry_overrides import MANIFEST_OVERRIDES

logger = logging.getLogger(__name__)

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
# the scitex.apps entry point), and only installed plugins this Hub offers
# (config/settings/_offered_apps.py) are listed — so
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

        text = (_files(pkg) / "_django" / "manifest.json").read_text(encoding="utf-8")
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


def manifest_needs_project(manifest: dict) -> bool:
    """Whether an app cannot open without a project, by its own manifest.

    ``mount_policy.requires_project`` decides when it is declared. Otherwise a
    project app (``scope: "project"``) needs one, unless it declares that it
    also works for the user alone (``scope_capabilities.user``), as the dataset
    search does.
    """
    policy = manifest.get("mount_policy")
    if isinstance(policy, dict) and "requires_project" in policy:
        return bool(policy["requires_project"])
    if manifest.get("scope") != "project":
        return False
    capabilities = manifest.get("scope_capabilities")
    return not (isinstance(capabilities, dict) and capabilities.get("user") is True)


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
        pip_package=data.get("pip_package")
        or ("scitex-hub" if data.get("builtin", True) else ""),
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
        # The installed app knows better than the hub's copy of its manifest.
        needs_project=manifest_needs_project(leaf or effective_data),
        availability_reason=str(effective_data.get("availability_reason", "")),
        builtin=bool(effective_data.get("builtin", True)),
        default_enabled=data.get("default_enabled", True),
        show_in_launcher=data.get("show_in_launcher", True),
        visibility=data.get("visibility", "public"),
        look_only=data.get("look_only") is True,
        experimental=bool(effective_data.get("experimental", False)),
        hide_badges=bool(effective_data.get("hide_badges", False)),
        ai_hint=data.get("ai_hint", ""),
        accent_color=data.get("accent_color", ""),
        assistant_prompt=str(
            effective_data.get("assistant_prompt") or leaf.get("assistant_prompt") or ""
        ),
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
