"""MCP Tools settings page — toggle MCP tool groups for Claude Code in Apptainer."""

import json
import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop as N_
from django.utils.translation import ngettext
from django.views.decorators.http import require_http_methods

from apps.infra.integrations_app.web_search_key import has_key
from apps.infra.project_app.services.failed_answer import UNREADABLE_REQUEST, told
from apps.workspace.console_app.services.agents_config import DEFAULT_MCP_GROUPS
from config.data_roots import owner_folder

logger = logging.getLogger(__name__)

# Display metadata for each MCP tool group. Labels are marked with N_ (no-op)
# and translated when the page context is built, in the request language.
MCP_GROUP_INFO = {
    "PLT": {
        "display": N_("Plotting"),
        "icon": "fa-chart-line",
        "desc": N_("Create publication-ready figures"),
    },
    "STATS": {
        "display": N_("Statistics"),
        "icon": "fa-calculator",
        "desc": N_("Statistical tests with effect sizes"),
    },
    "SCHOLAR": {
        "display": N_("Literature"),
        "icon": "fa-book",
        "desc": N_("Search papers, manage citations"),
    },
    "WRITER": {
        "display": N_("Manuscript"),
        "icon": "fa-pen-fancy",
        "desc": N_("LaTeX writing, PDF compilation"),
    },
    "CLEW": {
        "display": N_("Pipelines"),
        "icon": "fa-project-diagram",
        "desc": N_("CLEW pipeline execution"),
    },
    "AUDIO": {
        "display": N_("Speech"),
        "icon": "fa-volume-up",
        "desc": N_("Text-to-speech in browser"),
    },
    "DIAGRAM": {
        "display": N_("Diagrams"),
        "icon": "fa-sitemap",
        "desc": N_("Mermaid, Graphviz diagrams"),
    },
    "CAPTURE": {
        "display": N_("Screenshots"),
        "icon": "fa-camera",
        "desc": N_("Capture screenshots"),
    },
    "INTROSPECT": {
        "display": N_("API Inspector"),
        "icon": "fa-search-plus",
        "desc": N_("Explore scitex API"),
    },
    "TEMPLATE": {
        "display": N_("Templates"),
        "icon": "fa-copy",
        "desc": N_("Project templates"),
    },
    "PROJECT": {
        "display": N_("File Management"),
        "icon": "fa-folder-open",
        "desc": N_("Read/write project files"),
    },
    "DATASET": {
        "display": N_("Datasets"),
        "icon": "fa-database",
        "desc": N_("Access research datasets"),
    },
    "DEV": {
        "display": N_("Developer"),
        "icon": "fa-code",
        "desc": N_("Development tools"),
    },
    "LINTER": {
        "display": N_("Code Quality"),
        "icon": "fa-check-circle",
        "desc": N_("Linting and code checks"),
    },
    "SOCIAL": {
        "display": N_("Social"),
        "icon": "fa-share-alt",
        "desc": N_("Social media posting"),
    },
    "UI": {
        "display": N_("Notifications"),
        "icon": "fa-bell",
        "desc": N_("Browser notifications"),
    },
    "USAGE": {
        "display": N_("Usage"),
        "icon": "fa-tachometer-alt",
        "desc": N_("Usage tracking"),
    },
}

# Logical categories for organized display
MCP_CATEGORIES = [
    (N_("Research & Analysis"), ["PLT", "STATS", "DATASET"]),
    (N_("Writing & Publishing"), ["SCHOLAR", "WRITER", "DIAGRAM"]),
    (N_("Development"), ["DEV", "LINTER", "INTROSPECT", "TEMPLATE", "PROJECT"]),
    (N_("Automation"), ["CLEW", "CAPTURE", "AUDIO", "UI", "SOCIAL"]),
    (N_("System"), ["USAGE"]),
]


def tools_reader():
    """scitex's FastMCP 2.x/3.x tool lister, wherever this scitex keeps it.

    scitex 2.30 renamed its private ``scitex._mcp_tools`` package to
    ``scitex._mcp``; the Hub runs both (dev's image can lag), and importing
    only the old name made this page say "No module named scitex._mcp_tools".
    """
    try:
        from scitex._mcp._compat import get_tools_sync
    except ImportError:
        from scitex._mcp_tools._compat import get_tools_sync
    return get_tools_sync


def _get_tool_info() -> tuple[dict, list]:
    """Get tool counts per group and tool names. Returns (counts, tool_names_by_group)."""
    try:
        from scitex.mcp_server import FASTMCP_AVAILABLE
        from scitex.mcp_server import mcp as mcp_server

        if not FASTMCP_AVAILABLE or mcp_server is None:
            return {}, {}

        get_tools_sync = tools_reader()
        tools = get_tools_sync(mcp_server)
        if not tools:
            return {}, {}

        counts = {}
        names = {}
        for name in sorted(tools.keys()):
            prefix = name.split("_")[0].upper()
            counts[prefix] = counts.get(prefix, 0) + 1
            names.setdefault(prefix, []).append(name)
        return counts, names
    except Exception:
        return {}, {}


def _get_mcp_status() -> dict:
    """Get MCP server health status."""
    try:
        from scitex.mcp_server import FASTMCP_AVAILABLE
        from scitex.mcp_server import mcp as mcp_server

        if not FASTMCP_AVAILABLE:
            return {"status": "unavailable", "message": _("FastMCP not installed")}
        if mcp_server is None:
            return {"status": "unavailable", "message": _("MCP server not initialized")}

        get_tools_sync = tools_reader()
        tools = get_tools_sync(mcp_server)
        count = len(tools)
        return {
            "status": "healthy",
            "message": ngettext(
                "%(count)d tool in the Console on this site",
                "%(count)d tools in the Console on this site",
                count,
            )
            % {"count": count},
            "count": count,
        }
    except Exception as e:
        logger.exception("_get_mcp_status failed")
        return {"status": "error", "message": told(e)}


def _build_categories_context(prefs: dict) -> list[dict]:
    """Build template context grouped by category with tool counts."""
    tool_counts, tool_names = _get_tool_info()
    categories = []
    for cat_name, group_keys in MCP_CATEGORIES:
        groups = []
        for name in group_keys:
            if name not in DEFAULT_MCP_GROUPS:
                continue
            info = MCP_GROUP_INFO.get(
                name, {"display": name, "icon": "fa-puzzle-piece", "desc": ""}
            )
            enabled = prefs.get(name, True)
            groups.append(
                {
                    "name": name,
                    "display": _(info["display"]) if info["desc"] else info["display"],
                    "icon": info["icon"],
                    "desc": _(info["desc"]) if info["desc"] else "",
                    "enabled": enabled,
                    "tool_count": tool_counts.get(name, 0),
                    "tools": tool_names.get(name, []),
                }
            )
        if groups:
            categories.append({"name": _(cat_name), "groups": groups})
    return categories


@login_required
@require_http_methods(["POST"])
def web_search_key(request):
    """Try and keep, or remove, the user's own web search key. It is never sent back."""
    from apps.infra.integrations_app import web_search_key as keys

    if request.POST.get("remove"):
        keys.remove_key(request.user)
        messages.success(request, _("Your web search key was removed."))
        return redirect("accounts_app:mcp_tools")
    given = request.POST.get("key", "").strip()
    if not keys.is_key(given):
        messages.error(request, _("This does not look like a key. Copy it again."))
        return redirect("accounts_app:mcp_tools")
    state = keys.try_key(given)
    if state == "refused":
        messages.error(
            request,
            _("Brave refused this key, so it was not saved. Copy it again."),
        )
        return redirect("accounts_app:mcp_tools")
    keys.save_key(request.user, given)
    if state == "works":
        messages.success(
            request,
            _("Your web search key works and was saved. The AI can search now."),
            extra_tags="sticky",  # other success messages are not shown
        )
    else:
        messages.warning(
            request,
            _("Your key was saved, but Brave did not answer, so it is not tested."),
        )
    return redirect("accounts_app:mcp_tools")


def project_folders(proj_dir):
    """A person's projects on disk; a name with a dot in front is the Hub's own."""
    return [
        folder
        for folder in proj_dir.iterdir()
        if folder.is_dir()
        and folder.name != "dotfiles"
        and not folder.name.startswith(".")
    ]


def _regenerate_claude_config(user):
    """Regenerate .mcp.json and .agents/agents.json with updated MCP preferences."""
    from apps.workspace.console_app.services.agents_config import (
        ensure_agents_config,
        ensure_claude_config,
        mcp_group_env,
    )
    from apps.workspace.console_app.views.terminal.config import USER_DATA_ROOT

    username = user.username
    user_data_dir = owner_folder(USER_DATA_ROOT, username)
    if not user_data_dir.exists():
        return False

    prefs = getattr(user.profile, "mcp_preferences", {}) or {}
    mcp_env = mcp_group_env(prefs)

    proj_dir = user_data_dir / "proj"
    regenerated = False
    if proj_dir.exists():
        for project_dir in project_folders(proj_dir):
            ensure_agents_config(
                project_dir, mcp_env=mcp_env, force=True, username=username
            )
            ensure_claude_config(
                user_data_dir,
                project_dir,
                mcp_env=mcp_env,
                force=True,
                username=username,
            )
            regenerated = True
    return regenerated


@login_required
def mcp_settings(request):
    """MCP Tools settings page."""
    profile = request.user.profile
    prefs = profile.mcp_preferences or {}

    if request.method == "POST":
        new_prefs = {}
        for name in DEFAULT_MCP_GROUPS:
            new_prefs[name] = request.POST.get(f"mcp_{name}") == "on"

        profile.mcp_preferences = new_prefs
        profile.save(update_fields=["mcp_preferences"])

        regenerated = _regenerate_claude_config(request.user)
        if regenerated:
            messages.success(
                request,
                _(
                    "MCP tool preferences saved. Changes apply next time you start Claude Code."
                ),
            )
        else:
            messages.success(request, _("MCP tool preferences saved."))

        return redirect("accounts_app:mcp_tools")

    categories = _build_categories_context(prefs)
    mcp_status = _get_mcp_status()
    return render(
        request,
        "accounts_app/mcp_settings.html",
        {
            "categories": categories,
            "mcp_status": mcp_status,
            "has_web_search_key": has_key(request.user),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def mcp_settings_api(request):
    """AJAX endpoint for reading/saving MCP tool preferences."""
    if request.method == "GET":
        prefs = request.user.profile.mcp_preferences or {}
        categories = _build_categories_context(prefs)
        mcp_status = _get_mcp_status()
        return JsonResponse({"categories": categories, "status": mcp_status})

    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, ValueError):
        return JsonResponse({"error": UNREADABLE_REQUEST}, status=400)

    new_prefs = {}
    for name in DEFAULT_MCP_GROUPS:
        new_prefs[name] = bool(data.get(name, True))

    profile = request.user.profile
    profile.mcp_preferences = new_prefs
    profile.save(update_fields=["mcp_preferences"])

    regenerated = _regenerate_claude_config(request.user)
    return JsonResponse({"ok": True, "regenerated": regenerated})


# Default auto-response values (must match auto-response-config.ts DEFAULT_CONFIG)
AUTO_RESPONSE_DEFAULTS = {
    "y_n": "1",
    "y_y_n": "2",
    "waiting": "/speak-signature",
    "suggestion": "",
}

# Allowed keys for auto-response preferences
AUTO_RESPONSE_KEYS = frozenset(AUTO_RESPONSE_DEFAULTS.keys())


@login_required
@require_http_methods(["GET", "POST"])
def auto_response_prefs_api(request):
    """AJAX endpoint for reading/saving auto-response command preferences."""
    profile = request.user.profile
    prefs = profile.auto_response_preferences or {}

    if request.method == "GET":
        # Merge defaults with saved prefs
        merged = {**AUTO_RESPONSE_DEFAULTS, **prefs}
        return JsonResponse({"responses": merged})

    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, ValueError):
        return JsonResponse({"error": UNREADABLE_REQUEST}, status=400)

    # Only accept known keys, coerce to string
    new_prefs = {}
    for key in AUTO_RESPONSE_KEYS:
        if key in data:
            new_prefs[key] = str(data[key])

    profile.auto_response_preferences = new_prefs
    profile.save(update_fields=["auto_response_preferences"])
    return JsonResponse({"ok": True, "responses": new_prefs})
