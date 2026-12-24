#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2025-11-28 21:31:00 (ywatanabe)"
# File: /home/ywatanabe/proj/scitex-hub/apps/public_app/views/api.py
# ----------------------------------------
from __future__ import annotations

import os

__FILE__ = "./apps/public_app/views/api.py"
__DIR__ = os.path.dirname(__FILE__)
# ----------------------------------------

"""
API and Developer Pages Views

Handles API documentation and release notes.
"""

from django.shortcuts import redirect, render
from django.urls import reverse


def _interface_docs_context(request):
    from django.http import Http404

    from apps.infra.public_app.services.interface_catalog import build_interface_catalog

    try:
        return {
            "interface_catalog": build_interface_catalog(request.GET.get("package"))
        }
    except ValueError as exc:
        raise Http404("Invalid package identifier") from exc


def _operations_context(user):
    """Every provider's section, for the landing's operations index."""
    from scitex_sdk.app.api_catalog import KEY_ENV

    from apps.infra.public_app.services import api_catalog

    return {"api_sections": api_catalog.packages(user), "api_key_env": KEY_ENV}


def _hub_version():
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("scitex-hub")
    except PackageNotFoundError:
        return "unknown"


def api_docs_catalog(request):
    """Public inert provider metadata, not domain API execution or admission."""
    from django.http import Http404, JsonResponse

    if request.method != "GET":
        response = JsonResponse(
            {
                "error": {
                    "code": "method_not_allowed",
                    "message": "Use GET for provider metadata.",
                }
            },
            status=405,
        )
        response["Allow"] = "GET"
        return response
    try:
        catalog = _interface_docs_context(request)["interface_catalog"]
    except Http404:
        return JsonResponse(
            {
                "error": {
                    "code": "invalid_package",
                    "message": "Use a valid package distribution name.",
                }
            },
            status=400,
        )
    return JsonResponse(catalog)


def _get_user_api_key(user):
    """Get user's first active API key (masked for display)."""
    try:
        from apps.infra.accounts_app.models import APIKey

        api_key = APIKey.objects.filter(user=user, is_active=True).first()
        if api_key:
            # Return masked key for display (show prefix only)
            return api_key.key_prefix + "..." if api_key.key_prefix else "sk_..."
    except Exception:
        pass
    return None


def _render_api_docs(request, section=None):
    """Compose provider-backed pages; historical section URLs stay unverified."""
    from django.conf import settings

    from apps.infra.public_app.config import (
        API_DOC_DEFAULT_SECTION,
        get_all_sections,
        get_section,
    )

    current = section if get_section(section) else API_DOC_DEFAULT_SECTION
    info = get_section(current)
    # Only sections whose examples are tested against live routes render
    # their content; the others keep their URL but show the legacy notice.
    legacy = not info.get("verified", False)
    interface = _interface_docs_context(request)
    return render(
        request,
        "public_app/pages/api_docs_section.html",
        {
            "section_title": info["text"],
            "section_template": (
                "public_app/pages/api-docs-partials/legacy_reference.html"
                if legacy
                else info["template"]
            ),
            # The landing leads with Getting Started; the provider reference
            # follows it on the same page.
            "show_reference": current == API_DOC_DEFAULT_SECTION,
            "getting_started": get_section("getting-started"),
            "interfaces": get_section("interfaces"),
            "current_section": current,
            "sections": get_all_sections(),
            "version": _hub_version(),
            "debug": settings.DEBUG,
            "legacy_reference": legacy,
            **interface,
            **_operations_context(request.user),
        },
    )


def api_docs(request):
    """Documentation dispatcher landing; never executes a leaf API.

    ``?package=<dist>`` is an old address: it moves permanently to the
    provider's API section (``/docs/api/<dist>/``) or, for a package that
    provides no operations, its skills (``/docs/skills/<dist>/``).
    """
    if request.GET.get("package"):
        from .api_reference import legacy_package_redirect

        return legacy_package_redirect(request)
    return _render_api_docs(request)


def api_docs_section(request, section):
    """Preserve old section URLs without certifying their historical examples."""
    return _render_api_docs(request, section)


def releases_view(request):
    """Installed package versions, and the archive of the first release notes."""
    from .landing import installed_ecosystem_versions

    return render(
        request,
        "public_app/release_note.html",
        {"ecosystem_versions": installed_ecosystem_versions()},
    )


def api_docs_download(request, fmt="md"):
    """Serve the interface provider catalog as a Markdown download.

    The document is a JSON dump of installed declarations, so Markdown is its
    only format. The historical ``.pdf`` address ran pandoc and a LaTeX engine
    on every unauthenticated request; the web image ships neither, so it
    answered 503 (mailed to the admins) for every visitor. It now redirects
    permanently to the Markdown download. Any other suffix is not a document.
    """
    import json

    from django.http import Http404, HttpResponse

    if fmt == "pdf":
        target = reverse("public_app:api_docs_download", kwargs={"fmt": "md"})
        query = request.META.get("QUERY_STRING", "")
        return redirect(f"{target}?{query}" if query else target, permanent=True)
    if fmt != "md":
        raise Http404("Unsupported documentation format")

    version = _hub_version()
    catalog = _interface_docs_context(request)["interface_catalog"]
    md_content = "# SciTeX interface provider catalog\n\n" + (
        "Installed declarations only. Host admission is not observed and live APIs were not probed.\n\n"
        "```json\n" + json.dumps(catalog, indent=2) + "\n```\n"
    )
    response = HttpResponse(md_content, content_type="text/markdown; charset=utf-8")
    response["Content-Disposition"] = (
        f'attachment; filename="scitex-api-docs-v{version}.md"'
    )
    return response


def api_docs_skill(request):
    """Old address of one skill: moves permanently to ``/docs/skills/...``."""
    from django.http import HttpResponseNotAllowed

    from .api_reference import legacy_skill_redirect

    if request.method != "GET":
        return HttpResponseNotAllowed(["GET"])
    return legacy_skill_redirect(request)
