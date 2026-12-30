"""AI Setup hub — AI agent configuration dispatcher."""

import logging
import sys
import time

from django.shortcuts import render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from apps.infra.accounts_app.services.ai_setup_skills import (
    cached_skill_items,
    get_skill_items,
    read_skill,
)

logger = logging.getLogger(__name__)

# Simple in-memory TTL cache for the subprocess/filesystem sections. Skills
# have their own version-keyed cache (services/ai_setup_skills.py).
_cache: dict[str, tuple[float, list]] = {}
_CACHE_TTL = 300  # 5 minutes


def _cached(key: str, fetcher, ttl: int = _CACHE_TTL) -> list:
    """Cache wrapper for data fetchers."""
    now = time.time()
    if key in _cache:
        ts, data = _cache[key]
        if now - ts < ttl:
            return data
    try:
        data = fetcher()
        _cache[key] = (now, data)
        return data
    except Exception as e:
        logger.warning("Cache fetch failed for %s: %s", key, e)
        # Return stale data if available
        if key in _cache:
            return _cache[key][1]
        return []


def ai_setup_hub(request):
    """AI Setup hub — redirects to first section (no welcome screen)."""
    from django.shortcuts import redirect

    # AJAX request: load skills directly
    if request.headers.get("X-Workspace-Shell") == "1":
        return ai_setup_section(request, "skills")

    # Full page: redirect to skills
    return redirect("/ai-setup/skills/")


def _get_categories():
    """Get the AI Setup section categories."""
    categories = [
        {
            "name": _("Skills"),
            "description": _("Specialized capabilities that guide AI behavior"),
            "icon": "fas fa-graduation-cap",
            "url": "/ai-setup/skills/",
        },
        {
            "name": _("Commands"),
            "description": _("Slash commands that trigger predefined workflows"),
            "icon": "fas fa-terminal",
            "url": "/ai-setup/commands/",
        },
        {
            "name": _("Hooks"),
            "description": _("Automated actions triggered by events"),
            "icon": "fas fa-bolt",
            "url": "/ai-setup/hooks/",
        },
        {
            "name": _("MCP Servers"),
            "description": _("Model Context Protocol servers and tools"),
            "icon": "fas fa-plug",
            "url": "/ai-setup/mcp-servers/",
        },
        {
            "name": _("CLI Commands"),
            "description": _("Command-line tools in the terminal environment"),
            "icon": "fas fa-code",
            "url": "/ai-setup/cli-commands/",
        },
        {
            "name": _("AI Providers"),
            "description": _("API keys and model preferences for AI backends"),
            "icon": "fas fa-brain",
            "url": "/accounts/settings/ai-providers/",
        },
    ]
    return categories


# Valid section names and their display info
_SECTIONS = {
    "skills": {"title": gettext_lazy("Skills"), "icon": "fas fa-graduation-cap"},
    "commands": {"title": gettext_lazy("Commands"), "icon": "fas fa-terminal"},
    "hooks": {"title": gettext_lazy("Hooks"), "icon": "fas fa-bolt"},
    "mcp-servers": {"title": gettext_lazy("MCP Servers"), "icon": "fas fa-plug"},
    "cli-commands": {"title": gettext_lazy("CLI Commands"), "icon": "fas fa-code"},
}


def ai_setup_item_detail(request, section, name):
    """Return markdown content for a specific item (AJAX API)."""
    from django.http import JsonResponse

    content = ""
    try:
        if section == "skills":
            # name format: "namespace" or "namespace:relative/leaf"
            content = read_skill(name)
        elif section == "commands":
            import pathlib

            for d in [pathlib.Path.home() / ".claude" / "commands"]:
                f = d / f"{name.lstrip('/')}.md"
                if f.exists():
                    content = f.read_text()
                    break
        elif section == "hooks":
            import pathlib

            parts = name.split("/", 1)
            if len(parts) == 2:
                f = pathlib.Path.home() / ".claude" / "hooks" / parts[0] / parts[1]
                if f.exists():
                    content = f.read_text()
        elif section == "mcp-servers":
            from apps.infra.accounts_app.views.mcp_settings_views import (
                MCP_GROUP_INFO,
                _get_tool_info,
            )

            group_key = name.upper()
            _, tool_names = _get_tool_info()
            tools = tool_names.get(group_key, [])
            info = MCP_GROUP_INFO.get(group_key, {})
            lines = [
                f"# {info.get('display', name)} — {info.get('desc', '')}",
                "",
                f"**{len(tools)} tools available:**",
                "",
            ]
            for t in tools:
                lines.append(f"- `{t}`")
            content = "\n".join(lines)
    except Exception:
        content = ""

    return JsonResponse({"content": content, "name": name})


def ai_setup_section(request, section):
    """Render an AI Setup sub-section (skills, commands, etc.)."""
    from django.http import Http404

    info = _SECTIONS.get(section)
    if not info:
        raise Http404(f"Unknown AI Setup section: {section}")

    partial = request.headers.get("X-Workspace-Shell") == "1"
    # A full page never waits on a cold discovery: it renders at once and its
    # items pane fetches this same URL as a partial (which discovers).
    deferred = not partial and _cached_section_items(section) is None
    items = [] if deferred else _get_section_items(section, user=request.user)
    # Group items by package (for skills: part before ':')
    grouped = _group_items(items)

    ctx = {
        "section": section,
        "section_title": info["title"],
        "section_icon": info["icon"],
        "items": items,
        "grouped_items": grouped,
        "categories": _get_categories(),
        "deferred_url": request.path if deferred else "",
    }

    if partial:
        template = "accounts_app/ai_setup_section_partial.html"
    else:
        template = "accounts_app/ai_setup_section.html"

    return render(request, template, ctx)


def _group_items(items: list) -> list:
    """Group items by package (part before ':' in name)."""
    from collections import OrderedDict

    groups: OrderedDict[str, list] = OrderedDict()
    for item in items:
        name = item.get("name", "")
        pkg = name.split(":")[0] if ":" in name else name
        if pkg not in groups:
            groups[pkg] = []
        groups[pkg].append(item)

    return [
        {"name": pkg, "items": group_items, "count": len(group_items)}
        for pkg, group_items in groups.items()
    ]


def ai_setup_mcp_server(request, server):
    """Show individual MCP server tools with per-tool toggle."""
    from apps.infra.accounts_app.views.mcp_settings_views import (
        MCP_GROUP_INFO,
        _get_tool_info,
    )

    group_key = server.upper()
    info = MCP_GROUP_INFO.get(group_key)
    if not info:
        from django.http import Http404

        raise Http404(f"Unknown MCP server: {server}")

    _, tool_names = _get_tool_info()
    tools = tool_names.get(group_key, [])

    ctx = {
        "section": "mcp-servers",
        "section_title": info["display"],
        "section_icon": f"fas {info['icon']}",
        "server_key": group_key,
        "server_desc": info["desc"],
        "items": [
            {
                "name": name,
                "description": name.replace("_", " ").title(),
                "icon": f"fas {info['icon']}",
                "has_toggle": True,
                "enabled": True,
            }
            for name in tools
        ],
        "back_url": "/ai-setup/mcp-servers/",
    }

    if request.headers.get("X-Workspace-Shell") == "1":
        template = "accounts_app/ai_setup_section_partial.html"
    else:
        template = "accounts_app/ai_setup_section.html"

    return render(request, template, ctx)


#: Sections whose discovery is slow enough that a full page must not wait.
_DEFERRABLE = {"skills", "cli-commands"}


def _cached_section_items(section):
    """Items already in hand for a slow section, else None; [] for fast ones."""
    if section not in _DEFERRABLE:
        return []
    if section == "skills":
        return cached_skill_items()
    hit = _cache.get(section)
    if hit is not None and time.time() - hit[0] < _CACHE_TTL:
        return hit[1]
    return None


def _get_section_items(section, user=None):
    """Fetch items for an AI Setup section (with caching for slow calls)."""
    if section == "skills":
        try:
            return get_skill_items()
        except Exception:
            logger.exception("AI Setup: skill discovery failed")
            return []
    if section == "mcp-servers":
        return _get_mcp_servers(user=user)
    if section == "cli-commands":
        return _cached("cli-commands", _get_cli_commands)
    if section == "commands":
        return _cached("commands", _get_commands)
    if section == "hooks":
        return _cached("hooks", _get_hooks)
    return []


def _get_mcp_servers(user=None):
    """Get MCP tool groups with toggle state and tool counts."""
    try:
        from apps.infra.accounts_app.views.mcp_settings_views import (
            MCP_GROUP_INFO,
            _get_tool_info,
        )
        from apps.workspace.console_app.services.agents_config import DEFAULT_MCP_GROUPS

        counts, _ = _get_tool_info()

        # Get user preferences
        prefs = {}
        if user and user.is_authenticated:
            profile = getattr(user, "profile", None)
            if profile:
                prefs = getattr(profile, "mcp_preferences", None) or {}

        items = []
        for key, info in MCP_GROUP_INFO.items():
            count = counts.get(key, 0)
            enabled = prefs.get(key, key in DEFAULT_MCP_GROUPS)
            items.append(
                {
                    "name": info["display"],
                    "key": key.lower(),
                    "group_key": key,
                    "description": info["desc"],
                    "icon": f"fas {info['icon']}",
                    "count": count,
                    "enabled": enabled,
                    "url": f"/ai-setup/mcp-servers/{key.lower()}/",
                    "has_toggle": True,
                }
            )
        return items
    except Exception:
        return []


def _get_cli_commands():
    """Get CLI commands from scitex --help-recursive."""
    try:
        import subprocess

        result = subprocess.run(
            # The server's own interpreter: a bare "python" resolves through
            # PATH and may not be the environment the hub runs in.
            [sys.executable, "-m", "scitex", "--help-recursive"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        items = []
        for line in result.stdout.splitlines():
            line = line.strip()
            if line and not line.startswith("Usage") and not line.startswith("Options"):
                if line.startswith("scitex "):
                    cmd = line.split()[1] if len(line.split()) > 1 else line
                    items.append(
                        {"name": cmd, "description": line, "icon": "fas fa-code"}
                    )
        return items[:50]
    except Exception:
        return []


def _get_commands():
    """Get slash commands from .claude/commands/."""
    import pathlib

    items = []
    for d in [pathlib.Path.home() / ".claude" / "commands"]:
        if d.is_dir():
            for f in sorted(d.glob("*.md")):
                items.append(
                    {
                        "name": f"/{f.stem}",
                        "description": f.stem.replace("-", " ").title(),
                        "icon": "fas fa-terminal",
                    }
                )
    return items


def _get_hooks():
    """Get hooks from .claude/hooks/."""
    import pathlib

    items = []
    for d in [pathlib.Path.home() / ".claude" / "hooks"]:
        if d.is_dir():
            for sub in sorted(d.iterdir()):
                if sub.is_dir():
                    for f in sorted(sub.glob("*")):
                        if f.is_file() and not f.name.startswith("."):
                            items.append(
                                {
                                    "name": f"{sub.name}/{f.name}",
                                    "description": sub.name,
                                    "icon": "fas fa-bolt",
                                }
                            )
    return items
