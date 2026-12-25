#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: /home/ywatanabe/proj/scitex-hub/apps/docs_app/views.py

import re
from pathlib import Path

from django.conf import settings
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext_lazy as _

from ._context_builders import build_page_context
from ._sphinx import (  # noqa: F401 — sphinx_raw used by urls.py
    check_docs_available,
    register_sphinx_packages,
    serve_sphinx_docs,
    sphinx_raw,
)

# ---------------------------------------------------------------------------
# Documentation page registry — single source of truth for sidebar + content
# ---------------------------------------------------------------------------
DOCS_PAGES = [
    # ── Getting Started ─────────────────────────────────────────────
    # First entry is the landing page a first-time visitor sees.
    {
        "slug": "overview",
        "label": _("Overview"),
        "icon": "fas fa-compass",
        "template": "docs_app/docs_overview.html",
        "badges": ["user"],
    },
    {
        "slug": "golden-path",
        "label": _("Golden path: first paper to first API call"),
        "icon": "fas fa-route",
        "template": "docs_app/docs_golden_path.html",
        "badges": ["user"],
    },
    {
        "slug": "start-here",
        "label": _("New to SciTeX? Start here"),
        "icon": "fas fa-flag-checkered",
        "template": "docs_app/docs_start_here.html",
        "badges": ["user"],
    },
    # ── How-to guides ───────────────────────────────────────────────
    {
        "slug": "howto-projects",
        "label": _("How to: Projects"),
        "icon": "fas fa-folder",
        "template": "docs_app/howto/howto_projects.html",
        "badges": ["user"],
    },
    {
        "slug": "howto-scholar",
        "label": _("How to: Scholar"),
        "icon": "fas fa-graduation-cap",
        "template": "docs_app/howto/howto_scholar.html",
        "badges": ["user"],
    },
    {
        "slug": "howto-writer",
        "label": _("How to: Writer"),
        "icon": "fas fa-pen",
        "template": "docs_app/howto/howto_writer.html",
        "badges": ["user"],
    },
    {
        "slug": "howto-figrecipe",
        "label": _("How to: FigRecipe"),
        "icon": "fas fa-palette",
        "template": "docs_app/howto/howto_figrecipe.html",
        "badges": ["user"],
    },
    {
        "slug": "howto-chat",
        "label": _("How to: Chat"),
        "icon": "fas fa-comments",
        "template": "docs_app/howto/howto_chat.html",
        "badges": ["user"],
    },
    {
        "slug": "howto-cards-agents",
        "label": _("What are Cards and Agents?"),
        "icon": "fas fa-robot",
        "template": "docs_app/howto/howto_cards_agents.html",
        "badges": ["user"],
    },
    {
        "slug": "mcp-tools-local",
        "label": "MCP Tools (Local)",
        "icon": "fas fa-desktop",
        "template": "docs_app/docs_mcp_tools_local.html",
        "badges": ["user"],
    },
    {
        "slug": "ssh-access",
        "label": "SSH Access",
        "icon": "fas fa-terminal",
        "template": "docs_app/docs_ssh.html",
        "badges": ["user"],
    },
    {
        "slug": "console",
        "label": "Console",
        "icon": "fas fa-terminal",
        "template": "docs_app/docs_console.html",
        "badges": ["user"],
    },
    # ── AI Features ─────────────────────────────────────────────────
    {
        "slug": "chat",
        "label": "AI Chat",
        "icon": "fas fa-comments",
        "template": "docs_app/docs_chat.html",
        "badges": ["user"],
    },
    {
        "slug": "agent",
        "label": "Agent Integration",
        "icon": "fas fa-robot",
        "template": "docs_app/docs_agent.html",
        "badges": ["user"],
    },
    {
        "slug": "skills",
        "label": _("Skills"),
        "icon": "fas fa-graduation-cap",
        "template": "docs_app/docs_skills.html",
        "badges": ["user"],
    },
    {
        "slug": "agent-tooling",
        "label": "AI Agent Tooling",
        "icon": "fas fa-tools",
        "template": "docs_app/docs_agent_tooling.html",
        "badges": ["user"],
    },
    {
        "slug": "auto-response",
        "label": "Auto-Response",
        "icon": "fas fa-reply",
        "template": "docs_app/docs_auto_response.html",
        "badges": ["user"],
    },
    # ── Developer Reference ─────────────────────────────────────────
    {
        "slug": "app-development",
        "label": "App Development",
        "icon": "fas fa-puzzle-piece",
        "template": "docs_app/docs_app_development.html",
        "badges": ["dev"],
    },
    {
        "slug": "context-exposure",
        "label": _("Context exposure"),
        "icon": "fas fa-ruler-combined",
        "template": "docs_app/docs_context_exposure.html",
        "section": "reference",
        "badges": ["dev"],
    },
    {
        "slug": "web-api",
        "label": _("Web API and MCP: connect your own AI"),
        "icon": "fas fa-robot",
        "template": "docs_app/docs_web_api.html",
        "badges": ["dev"],
    },
    {
        "slug": "design-rules",
        "label": "Design Rules",
        "icon": "fas fa-ruler-combined",
        "template": "docs_app/docs_design_rules.html",
        "badges": ["dev"],
    },
    {
        "slug": "shared-ts-components",
        "label": "Shared: Components",
        "icon": "fas fa-cubes",
        "template": "docs_app/docs_shared_ts_components.html",
        "badges": ["dev"],
    },
    {
        "slug": "shared-ts-utilities",
        "label": "Shared: Utilities",
        "icon": "fas fa-toolbox",
        "template": "docs_app/docs_shared_ts_utilities.html",
        "badges": ["dev"],
    },
    {
        "slug": "shared-css-system",
        "label": "Shared: CSS System",
        "icon": "fas fa-paint-brush",
        "template": "docs_app/docs_shared_css_system.html",
        "badges": ["dev"],
    },
    # ── Administration ──────────────────────────────────────────────
    {
        "slug": "self-hosting",
        "label": "Self-Hosting",
        "icon": "fas fa-server",
        "template": "docs_app/docs_self_hosting.html",
        "badges": ["admin"],
    },
    # ── Legal ───────────────────────────────────────────────────────
    {
        "slug": "agpl-v3",
        "label": "AGPL v3.0",
        "icon": "fas fa-balance-scale",
        "template": "docs_app/docs_agpl.html",
        "badges": [],
    },
]

_PAGES_BY_SLUG = {p["slug"]: p for p in DOCS_PAGES}

#: Pages that are gone, and the one that took their place: an old address
#: answers with a permanent redirect there, and neither the menu nor the search lists a page without content.
MOVED_PAGES = dict.fromkeys(
    (
        "api-getting-started",
        "api-scholar",
        "api-plot",
        "api-stats",
        "api-writer",
        "api-project",
        "api-mcp",
        "api-resources",
        "mcp-tools-https",
    ),
    "web-api",
)
# The menu says it too: the page's script opens an old "#slug" by it.
_PAGES_BY_SLUG["web-api"]["replaces"] = " ".join(MOVED_PAGES)


def _moved(request, slug: str, view: str):
    """The permanent redirect of a page that is gone, or ``None``."""
    if slug not in MOVED_PAGES:
        return None
    target = reverse(f"docs_app:{view}", kwargs={"slug": MOVED_PAGES[slug]})
    query = request.META.get("QUERY_STRING", "")
    if query and url_has_allowed_host_and_scheme(f"{target}?{query}", None):
        target = f"{target}?{query}"
    return redirect(target, permanent=True)


DEFAULT_DOC_SLUG = "overview"

# ---------------------------------------------------------------------------
# Section taxonomy — single source of truth for desktop grouping and the
# mobile two-dropdown cascade (level 1 = section, level 2 = page).
# ---------------------------------------------------------------------------
DOCS_SECTIONS = [
    ("getting-started", _("Getting Started")),
    ("howto", _("How-To Guides")),
    ("ai", _("AI Features")),
    ("reference", _("Developer Reference")),
    ("admin", _("Administration")),
    ("legal", _("Legal")),
    ("packages", _("Python Packages")),
    ("apps", _("Workspace Apps")),
]

_PAGE_SECTIONS = {
    "overview": "getting-started",
    "start-here": "getting-started",
    "golden-path": "getting-started",
    "howto-projects": "howto",
    "howto-scholar": "howto",
    "howto-writer": "howto",
    "howto-figrecipe": "howto",
    "howto-chat": "howto",
    "howto-cards-agents": "howto",
    "mcp-tools-local": "howto",
    "ssh-access": "howto",
    "console": "howto",
    "chat": "ai",
    "agent": "ai",
    "skills": "ai",
    "agent-tooling": "ai",
    "auto-response": "ai",
    "app-development": "reference",
    "web-api": "reference",
    "design-rules": "reference",
    "shared-ts-components": "reference",
    "shared-ts-utilities": "reference",
    "shared-css-system": "reference",
    "self-hosting": "admin",
    "agpl-v3": "legal",
}

for _page in DOCS_PAGES:
    _page.setdefault("section", _PAGE_SECTIONS.get(_page["slug"], "reference"))

try:
    register_sphinx_packages(DOCS_PAGES, _PAGES_BY_SLUG)
except Exception:
    pass  # Discovery unavailable at import time (e.g., Django not configured)


def register_module_docs():
    """Auto-register docs pages for workspace modules that have docs_slug set."""
    from django.template.loader import get_template

    from apps.infra.workspace_app.registry import get_all_modules

    for mod in get_all_modules():
        if not mod.docs_slug:
            continue
        if mod.docs_slug in _PAGES_BY_SLUG:
            continue
        template_path = f"{mod.app_name}/docs/{mod.docs_slug}.html"
        try:
            get_template(template_path)
        except Exception:
            continue

        icon = mod.icon_fa if mod.icon_fa else "fas fa-puzzle-piece"
        page = {
            "slug": mod.docs_slug,
            "label": mod.label,
            "icon": icon,
            "template": template_path,
            "badges": ["app"],
            "section": "howto",
        }
        DOCS_PAGES.append(page)
        _PAGES_BY_SLUG[mod.docs_slug] = page


# ---------------------------------------------------------------------------
# Context builder (called by workspace registry)
# ---------------------------------------------------------------------------
def get_docs_sections(pages=None) -> list:
    """Group docs pages into ordered sections (level 1 of mobile cascade).

    Reuses the ``section`` key on each DOCS_PAGES entry; unknown sections
    fall back to the mapping/default so every page is always reachable.
    Empty sections are omitted to keep both dropdowns free of dead ends.
    """
    pages = DOCS_PAGES if pages is None else pages
    grouped: dict[str, list] = {}
    for page in pages:
        key = page.get("section") or _PAGE_SECTIONS.get(page["slug"], "reference")
        grouped.setdefault(key, []).append(page)
    sections = []
    for key, label in DOCS_SECTIONS:
        if grouped.get(key):
            sections.append({"key": key, "label": label, "pages": grouped.pop(key)})
    # Any leftover (unregistered section keys) appended in encounter order.
    for key, section_pages in grouped.items():
        sections.append({"key": key, "label": key, "pages": section_pages})
    return sections


def build_docs_context(request, current_project=None):
    """Build context for the docs workspace partial."""
    from ._app_docs import register_installed_app_docs

    register_installed_app_docs(DOCS_PAGES, _PAGES_BY_SLUG)
    active_page = _PAGES_BY_SLUG.get(DEFAULT_DOC_SLUG, {})
    return {
        "current_project": current_project,
        "docs_pages": DOCS_PAGES,
        "active_doc": DEFAULT_DOC_SLUG,
        "docs_sections": get_docs_sections(),
        "active_section": active_page.get(
            "section", _PAGE_SECTIONS.get(DEFAULT_DOC_SLUG, "getting-started")
        ),
    }


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------
def docs_index(request):
    """Documentation page — renders inside workspace layout with docs partial."""
    context = build_docs_context(request)
    return render(request, "docs_app/docs_index.html", context)


def docs_content(request, slug):
    """Serve a documentation fragment via AJAX for the workspace partial."""
    if moved := _moved(request, slug, "content"):
        return moved
    page = _PAGES_BY_SLUG.get(slug)
    if not page:
        raise Http404(f"Documentation page '{slug}' not found")
    sphinx_page = request.GET.get("page")
    context = build_page_context(slug, sphinx_page=sphinx_page)
    return render(request, page["template"], context)


def docs_export(request, slug):
    """Export documentation as Markdown. Use slug='all' for all pages."""
    if moved := _moved(request, slug, "export"):
        return moved
    ver = _get_project_version()

    if slug == "all":
        markdown = _export_all_pages(request, ver)
        filename = f"scitex-hub-v{ver}-docs-all.md"
    else:
        page = _PAGES_BY_SLUG.get(slug)
        if not page:
            raise Http404(f"Documentation page '{slug}' not found")
        markdown = _export_single_page(request, page)
        filename = f"scitex-hub-v{ver}-docs-{slug}.md"

    response = HttpResponse(markdown, content_type="text/markdown; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def docs_export_batch(request):
    """Export selected documentation pages as Markdown (POST {slugs: [...]})."""
    import json

    if request.method != "POST":
        return HttpResponse(status=405)
    try:
        slugs = json.loads(request.body).get("slugs", [])
    except (json.JSONDecodeError, AttributeError):
        return HttpResponse("Invalid JSON", status=400)
    if not slugs:
        return HttpResponse("Missing slugs", status=400)

    ver = _get_project_version()
    converter = _make_html2text()
    parts = [f"# SciTeX Documentation (v{ver}) — Selected Pages\n"]
    for slug in slugs:
        page = _PAGES_BY_SLUG.get(slug)
        if not page:
            continue
        html = render(
            request, page["template"], build_page_context(slug)
        ).content.decode()
        parts.append(f"\n---\n\n## {page['label']}\n\n{converter.handle(html)}")

    resp = HttpResponse("\n".join(parts), content_type="text/markdown; charset=utf-8")
    resp["Content-Disposition"] = (
        f'attachment; filename="scitex-hub-v{ver}-docs-selected.md"'
    )
    return resp


def docs_python(request):
    """Serve the generated Python API documentation shipped with the Hub."""
    return serve_sphinx_docs(request, "scitex-hub", "index.html")


def docs_api(request):
    """Keep the legacy Docs alias on the same provider-backed dispatcher."""
    from apps.infra.public_app.views.api import api_docs

    return api_docs(request)


def docs_page(request, module, page):
    """Serve a specific Sphinx documentation page."""
    return serve_sphinx_docs(request, module, page)


def api_packages(request):
    """Return JSON listing all discovered Python packages (public, no auth).

    Response shape: { groups: [{ label, key, packages: [...] }] }
    """
    from ._context_builders import _get_packages_context

    ctx = _get_packages_context()

    def _serialize(pkg_list):
        return [
            {
                "pip_name": p["pip_name"],
                "module": p["module"],
                "version": p["version"],
                "description": p["description"],
                "github_url": p.get("github_url", ""),
                "has_sphinx": p.get("has_sphinx", False),
                "sphinx_url": p.get("sphinx_url", ""),
                "sphinx_content_url": f"/apps/docs/content/pkg-{p['pip_name']}/",
                "pypi_url": f"https://pypi.org/project/{p['pip_name']}/",
            }
            for p in pkg_list
        ]

    return JsonResponse(
        {
            "version": _get_project_version(),
            "groups": [
                {
                    "label": "Core Packages",
                    "key": "core",
                    "packages": _serialize(ctx.get("core_packages", [])),
                },
                {
                    "label": "Standalone Packages",
                    "key": "standalone",
                    "packages": _serialize(ctx.get("standalone_packages", [])),
                },
            ],
        }
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _get_project_version() -> str:
    """Read version from pyproject.toml (single source of truth)."""
    try:
        toml_path = Path(settings.BASE_DIR) / "pyproject.toml"
        for line in toml_path.read_text().splitlines():
            if line.startswith("version"):
                return line.split("=")[1].strip().strip('"')
    except Exception:
        pass
    return "unknown"


def _export_single_page(request, page) -> str:
    """Render a single doc page to Markdown."""
    converter = _make_html2text()
    context = build_page_context(page["slug"], sphinx_page=request.GET.get("page"))
    html = render(request, page["template"], context).content.decode()
    md = converter.handle(_content_only(html)).lstrip()
    # Most pages bring their own title.
    return md if md.startswith("# ") else f"# {page['label']}\n\n{md}"


def _content_only(html: str) -> str:
    """The text of a page: without its browser title, its breadcrumb and its icons."""
    html = re.sub(r"<template\b.*?</template>", "", html, flags=re.S)
    html = re.sub(r'<nav aria-label="breadcrumb".*?</nav>', "", html, flags=re.S)
    html = re.sub(r"<i\b[^>]*>\s*</i>", "", html)
    return re.sub(r"(<h\d[^>]*>)\s+", r"\1", html)


def _export_all_pages(request, ver) -> str:
    """Render all doc pages into a single Markdown document."""
    converter = _make_html2text()
    parts = [f"# SciTeX Documentation (v{ver})\n"]
    for page in DOCS_PAGES:
        context = build_page_context(page["slug"])
        html = render(request, page["template"], context).content.decode()
        md = converter.handle(html)
        parts.append(f"\n---\n\n## {page['label']}\n\n{md}")
    return "\n".join(parts)


def _make_html2text():
    """Create a configured html2text converter."""
    import html2text

    converter = html2text.HTML2Text()
    converter.body_width = 80
    converter.ignore_links = False
    converter.ignore_images = False
    converter.protect_links = True
    converter.wrap_links = False
    return converter
