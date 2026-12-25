#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Sphinx documentation helpers — resolution, serving, registration, extraction.

Extracted from views.py to stay under the file size limit.
"""

import logging
import re
from importlib.resources import files
from pathlib import Path

from django.conf import settings
from django.http import Http404, HttpResponse
from django.shortcuts import render

from apps.infra.project_app.services.filesystem.permissions import (
    validate_path_in_project,
)

logger = logging.getLogger(__name__)

# Repo-name → pip-name mapping for packages where they differ.
_REPO_TO_PIP = {
    "scitex-python": "scitex",
}

# Content types for static assets
_STATIC_CONTENT_TYPES = {
    ".css": "text/css",
    ".js": "application/javascript",
    ".mjs": "application/javascript",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".eot": "application/vnd.ms-fontobject",
    ".ico": "image/x-icon",
    ".json": "application/json",
}


def resolve_sphinx_path(module: str) -> "Path | None":
    """Resolve the Sphinx HTML directory for a module (repo name).

    Uses scitex_dev.docs.get_docs() for dynamic resolution, with a
    local-project fallback for scitex-hub (not a pip package).
    """
    if module in {"scitex-hub", "python"}:
        bundled = Path(str(files("scitex_hub").joinpath("_sphinx_html")))
        if (bundled / "index.html").is_file():
            return bundled
        local_build = Path(settings.BASE_DIR) / "docs" / "sphinx" / "_build" / "html"
        return local_build if (local_build / "index.html").is_file() else None

    from apps.infra.public_app.services.interface_catalog import documentation_providers

    providers, state = documentation_providers()
    matching = [row for row in providers if row.name == module]
    if state != "available" or len(matching) != 1:
        # A URL is not permission to introspect an arbitrary installed module.
        # Duplicate declarations need an explicit owner before content serving.
        return None

    pip_name = _REPO_TO_PIP.get(module, module)
    try:
        from scitex_dev import get_docs

        result = get_docs(package=pip_name, format="html")
        if isinstance(result, (str, Path)):
            result_path = Path(result)
            if (result_path / "index.html").is_file():
                return result_path
    except (LookupError, ImportError):
        logger.warning("Sphinx documentation discovery failed", exc_info=True)

    return None


def is_documented_module(module: str) -> bool:
    """Whether ``module`` names documentation this host is meant to serve.

    Separates "no such page" (404) from "the documentation build is missing"
    (503): only a module that is declared — the Hub's own docs, or a provider
    named by ``documentation_providers()`` — can be temporarily unavailable.
    While the provider registry itself is unavailable nothing can be ruled
    out, so every module counts as declared.
    """
    if module in {"scitex-hub", "python"}:
        return True
    from apps.infra.public_app.services.interface_catalog import documentation_providers

    providers, state = documentation_providers()
    if state != "available":
        return True
    return any(row.name == module for row in providers)


def check_docs_available(module: str) -> bool:
    """Check if Sphinx documentation is built for a module."""
    doc_path = resolve_sphinx_path(module)
    if doc_path is None:
        return False
    return (doc_path / "index.html").exists()


def sphinx_raw(request, module, page="index.html"):
    """Serve raw Sphinx HTML for iframe embedding (no Django template wrapping)."""
    doc_base = resolve_sphinx_path(module)
    if doc_base is None:
        raise Http404("Module documentation not found")

    doc_file = doc_base / page

    # Component-wise containment, not a string prefix match. doc_base is a
    # local Path (not a "project"), but the validator is root-agnostic.
    if not validate_path_in_project(doc_base, doc_file):
        raise Http404("Invalid documentation path")

    if not doc_file.exists():
        raise Http404(f"Documentation page not found: {page}")

    if doc_file.suffix == ".html":
        content = doc_file.read_text(encoding="utf-8")
        return HttpResponse(content, content_type="text/html; charset=utf-8")

    ct = _STATIC_CONTENT_TYPES.get(doc_file.suffix, "application/octet-stream")
    return HttpResponse(doc_file.read_bytes(), content_type=ct)


def serve_sphinx_docs(request, module, page="index.html"):
    """Serve Sphinx-built documentation files wrapped in Django template."""
    doc_base = resolve_sphinx_path(module)
    if doc_base is None:
        if not is_documented_module(module):
            raise Http404("No documentation by that name")
        return _docs_unavailable()

    doc_file = doc_base / page

    # Containment BEFORE exists(): checking existence first leaks whether an
    # escaped path exists on disk. Component-wise containment, not a prefix.
    if not validate_path_in_project(doc_base, doc_file):
        raise Http404("Invalid documentation path")

    if not doc_file.is_file():
        raise Http404("Documentation page not found")

    if doc_file.suffix == ".html":
        try:
            content = doc_file.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return _docs_unavailable()
        if not re.search(r"<!doctype\s+html|<html\b", content, re.I):
            return _docs_unavailable()
        context = {
            "module": module,
            "module_name": module.capitalize(),
            "doc_content": content,
            "page": page,
        }
        return render(request, "docs_app/docs_page.html", context)

    ct = _STATIC_CONTENT_TYPES.get(doc_file.suffix, "application/octet-stream")
    return HttpResponse(doc_file.read_bytes(), content_type=ct)


def _docs_unavailable():
    """Return an intentional, non-leaking response for a broken artifact."""
    response = HttpResponse(
        "Documentation is temporarily unavailable. Please try again later or "
        "visit https://scitex-hub.readthedocs.io/.",
        status=503,
        content_type="text/plain; charset=utf-8",
    )
    response["Retry-After"] = "300"
    return response


def register_sphinx_packages(docs_pages, pages_by_slug):
    """List the packages whose built documentation can be opened in the sidebar."""
    from collections import Counter

    from apps.infra.public_app.services.interface_catalog import (
        documentation_is_built,
        documentation_providers,
    )

    providers, state = documentation_providers()
    if state != "available":
        return
    counts = Counter(row.name for row in providers)
    for provider in providers:
        pip_name = provider.name
        if counts[pip_name] != 1 or not re.fullmatch(r"[A-Za-z0-9_-]+", pip_name):
            continue
        if not documentation_is_built(provider.target):
            continue
        slug = f"pkg-{pip_name}"
        if slug in pages_by_slug:
            continue
        page = {
            "slug": slug,
            "label": pip_name,
            "icon": "fas fa-book",
            "template": "docs_app/docs_sphinx_package.html",
            "badges": ["pkg"],
            "group": "packages",
            "section": "packages",
        }
        docs_pages.append(page)
        pages_by_slug[slug] = page


def extract_sphinx_body(html: str, pip_name: str = "") -> str:
    """Extract the main content body from a Sphinx HTML page.

    Looks for <div role="main"> ... </div> and returns just the inner content,
    stripping the RTD theme chrome (nav, footer, sidebar).
    """
    # Find <div role="main" ...>
    match = re.search(
        r'<div\s+role="main"[^>]*>\s*<div\s+itemprop="articleBody"[^>]*>',
        html,
    )
    if not match:
        # Fallback: look for just role="main"
        match = re.search(r'<div\s+role="main"[^>]*>', html)
        if not match:
            # Structure unrecognised. DEFENCE IN DEPTH
            # (sec-docs-sphinx-page-traversal-latent-20260802): this function is
            # handed whatever file the caller resolved, so returning the raw input
            # is a disclosure primitive on its own — a plain-text file (.env, a
            # key, /etc/passwd) would be echoed verbatim into the response.
            # Pass through only content that actually looks like an HTML document,
            # which preserves Sphinx themes that lack role="main"; anything else
            # gets a placeholder rather than its contents.
            if re.search(r"<\s*(html|body|div|section|article|h1)\b", html, re.I):
                return html
            return "<p>Documentation page could not be rendered.</p>"

    start = match.end()
    # Find the closing tags — count div nesting
    depth = 1 if "articleBody" not in match.group() else 2
    pos = start
    body = ""
    while pos < len(html) and depth > 0:
        next_open = html.find("<div", pos)
        next_close = html.find("</div>", pos)
        if next_close == -1:
            break
        if next_open != -1 and next_open < next_close:
            depth += 1
            pos = next_open + 4
        else:
            depth -= 1
            if depth == 0:
                body = html[start:next_close].strip()
                break
            pos = next_close + 6

    if not body:
        body = html[start:].strip()

    # Rewrite image paths to go through Django's Sphinx static serving
    if pip_name:
        body = re.sub(
            r'(src|href)="(_images/[^"]+)"',
            rf'\1="/apps/docs/sphinx/{pip_name}/\2"',
            body,
        )
        body = re.sub(
            r'(src|href)="(_static/[^"]+)"',
            rf'\1="/apps/docs/sphinx/{pip_name}/\2"',
            body,
        )

    return body


def extract_sphinx_toc(html: str) -> str:
    """Extract the table of contents sidebar from Sphinx HTML."""
    match = re.search(
        r'<div\s+class="wy-menu\s+wy-menu-vertical"[^>]*>(.*?)</div>\s*</div>\s*</nav>',
        html,
        re.DOTALL,
    )
    if match:
        return match.group(1).strip()
    return ""


def list_sphinx_pages(module: str) -> list:
    """List available HTML pages for a Sphinx-documented package."""
    import html as html_mod

    doc_base = resolve_sphinx_path(module)
    if doc_base is None:
        return []

    pages = []
    for html_file in sorted(doc_base.glob("*.html")):
        name = html_file.stem
        if name in ("genindex", "py-modindex", "search", "objects"):
            continue
        # Extract title from <title> tag
        try:
            content = html_file.read_text(encoding="utf-8")
            title_match = re.search(r"<title>(.*?)</title>", content)
            title = (
                title_match.group(1) if title_match else name.replace("_", " ").title()
            )
            # Decode HTML entities (e.g. &mdash; → —) then strip suffix
            title = html_mod.unescape(title)
            title = re.sub(r"\s*[—–]\s+.*$", "", title)
        except Exception:
            title = name.replace("_", " ").title()

        pages.append({"filename": html_file.name, "title": title, "active": False})

    return pages


# EOF
