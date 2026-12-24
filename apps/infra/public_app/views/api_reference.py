#!/usr/bin/env python3
"""API and skills reference pages: the Hub as dispatcher (rules API-P003/P004).

URLs have one shape for APIs and skills, keyed by the providing distribution
(scitex-sdk ``api_docs_path`` / ``skill_docs_path``)::

    /docs/api/                                   every section
    /docs/api/catalog.json                       the SDK catalogue (JSON)
    /docs/api/<dist>/                            one provider's operations
    /docs/api/<dist>/catalog.json                ... as JSON
    /docs/api/<dist>/<operation_id>/             one operation
    /docs/skills/<dist>/                         one provider's skills
    /docs/skills/<dist>/<namespace>/<name>/      one skill

Every row comes from the providers (``services.api_catalog`` over admitted
``scitex.apis`` plugins, ``services.installed_skill_docs`` over installed
skills); nothing is restated here. A provider without operations has no API
section: its address redirects to its skills, so no link lands on an empty
page.
"""

from __future__ import annotations

from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render


def _distribution(value: str) -> str:
    from apps.infra.public_app.services.interface_catalog import _distribution_name

    try:
        return _distribution_name(value)
    except ValueError as exc:
        raise Http404("Invalid package identifier") from exc


def _base_context(request, current=None):
    from scitex_sdk.app.api_catalog import KEY_ENV

    from apps.infra.public_app.services import api_catalog

    catalog = api_catalog.catalog(request.user)
    return {
        "api_sections": catalog["packages"],
        "api_key_env": KEY_ENV,
        "api_base_url": catalog["base_url"],
        "api_example_languages": catalog["example_languages"],
        "current_distribution": current,
    }


def api_index(request):
    """Every provider's section, one row each."""
    return render(
        request,
        "public_app/pages/api_reference.html",
        {**_base_context(request), "mode": "index"},
    )


def api_section(request, distribution):
    """One provider's operations; a provider without any goes to its skills."""
    from scitex_sdk.app.api_catalog import skill_docs_path

    from apps.infra.public_app.services import api_catalog

    name = _distribution(distribution)
    if name != distribution:
        return redirect("public_app:api_section", distribution=name, permanent=True)
    section = api_catalog.package(name, request.user)
    if section is None:
        return redirect(skill_docs_path(name))
    return render(
        request,
        "public_app/pages/api_reference.html",
        {
            **_base_context(request, name),
            "mode": "section",
            "section": section,
            "skills_path": skill_docs_path(name),
        },
    )


def api_operation(request, distribution, operation_id):
    """One operation, with its parameters and examples."""
    from scitex_sdk.app.api_catalog import skill_docs_path

    from apps.infra.public_app.services import api_catalog

    name = _distribution(distribution)
    found = api_catalog.entry(name, operation_id, request.user)
    if found is None:
        raise Http404("No such operation")
    return render(
        request,
        "public_app/pages/api_reference.html",
        {
            **_base_context(request, name),
            "mode": "operation",
            "section": api_catalog.package(name, request.user),
            "op": found,
            "skills_path": skill_docs_path(name),
        },
    )


def api_catalog_json(request, distribution=None):
    """The SDK catalogue (``scitex.api-catalog/1``), whole or one section."""
    from apps.infra.public_app.services import api_catalog

    if request.method != "GET":
        response = JsonResponse(
            {"error": {"code": "method_not_allowed", "message": "Use GET."}},
            status=405,
        )
        response["Allow"] = "GET"
        return response
    document = dict(api_catalog.catalog(request.user))
    if distribution is not None:
        section = api_catalog.package(_distribution(distribution), request.user)
        if section is None:
            raise Http404("This package provides no Web API operations")
        document["packages"] = [section]
    return JsonResponse(document)


def skills_index(request, distribution):
    """One provider's installed skills, beside its API section."""
    from scitex_sdk.app.api_catalog import api_docs_path

    from apps.infra.public_app.services import api_catalog
    from apps.infra.public_app.services.installed_skill_docs import (
        installed_skill_guides,
    )

    name = _distribution(distribution)
    if name != distribution:
        return redirect("public_app:skills_index", distribution=name, permanent=True)
    guides = installed_skill_guides(name)
    served = api_catalog.package(name, request.user) is not None
    if guides["state"] != "available" or not (guides["entries"] or served):
        raise Http404("No installed skills for this package")
    return render(
        request,
        "public_app/pages/skills_reference.html",
        {
            **_base_context(request, name),
            "guides": guides["entries"],
            "api_path": api_docs_path(name) if served else "",
        },
    )


def skill_page(request, distribution, namespace, name):
    """One installed skill, read from its owning package."""
    from scitex_sdk.app.api_catalog import skill_docs_path

    from apps.infra.public_app.services.installed_skill_docs import (
        read_installed_skill,
    )

    owner = _distribution(distribution)
    try:
        skill = read_installed_skill(owner, namespace, name)
    except (ValueError, LookupError) as exc:
        raise Http404("Installed skill not available for this package") from exc
    return render(
        request,
        "public_app/pages/api_docs_skill.html",
        {"skill": skill, "skills_path": skill_docs_path(owner)},
    )


def api_deprecations(request):
    """The legacy routes that carry ``Deprecation`` headers, and successors.

    The page their ``Link: <...>; rel="deprecation"`` header points to. Rows
    come from the same settings the SDK's ``LegacyApiDeprecationMiddleware``
    reads, and the dates from the same ``Deprecation.headers()`` it sends.
    """
    from django.conf import settings
    from scitex_sdk.app.api_deprecation import load

    entries = list(getattr(settings, "SCITEX_API_DEPRECATIONS", ()) or ())
    deprecations, beta_launch = load(
        entries, getattr(settings, "SCITEX_API_BETA_LAUNCH_DATE", None)
    )
    rows = [
        {
            "legacy": entry["pattern"].lstrip("^").rstrip("$"),
            "successor": item.successor,
            "deprecated_at": item.deprecated_at.isoformat(),
            "sunset": item.headers(beta_launch).get("Sunset", ""),
            "months_after_beta": item.sunset_months_after_beta,
        }
        for entry, item in zip(entries, deprecations)
    ]
    return render(
        request,
        "public_app/pages/api_reference.html",
        {**_base_context(request), "mode": "deprecations", "deprecations": rows},
    )


# ------------------------------------------------------------ discovery files
_DISCOVERY_MAX_AGE = 3_600


def _discovery_text(body: str):
    from django.http import HttpResponse
    from django.utils.cache import patch_cache_control

    response = HttpResponse(body, content_type="text/plain; charset=utf-8")
    patch_cache_control(response, public=True, max_age=_DISCOVERY_MAX_AGE)
    return response


def llms_txt(request):
    """``/llms.txt`` (llmstxt.org), generated from the operation catalogue."""
    from apps.infra.public_app.services import llms_txt as source

    return _discovery_text(source.llms_txt())


def llms_full_txt(request):
    """``/llms-full.txt``: ``/llms.txt`` plus every operation's examples."""
    from apps.infra.public_app.services import llms_txt as source

    return _discovery_text(source.llms_full_txt())


def mcp_server_card(request):
    """``/.well-known/mcp.json``: the hosted MCP endpoint and its auth."""
    from django.utils.cache import patch_cache_control

    from apps.infra.public_app.services import llms_txt as source

    response = JsonResponse(source.mcp_server_card())
    patch_cache_control(response, public=True, max_age=_DISCOVERY_MAX_AGE)
    return response


# ------------------------------------------------------------ old addresses
def legacy_package_redirect(request):
    """``/docs/web-api/?package=<dist>`` -> the provider's API section or skills."""
    from apps.infra.public_app.services import api_catalog

    return redirect(
        api_catalog.docs_url_for(_distribution(request.GET["package"]), request.user),
        permanent=True,
    )


def legacy_skill_redirect(request):
    """``/docs/web-api/skill/?package=&namespace=&name=`` -> ``/docs/skills/...``."""
    from scitex_sdk.app.api_catalog import skill_docs_path

    owner = _distribution(request.GET.get("package", ""))
    namespace = request.GET.get("namespace", "")
    name = request.GET.get("name", "")
    if not (namespace and name):
        raise Http404("Installed skill not available for this package")
    return redirect(skill_docs_path(owner, namespace, name), permanent=True)


def legacy_operations_json(request):
    """``/docs/web-api/operations.json`` -> ``/docs/api/catalog.json``."""
    from django.urls import reverse

    target = reverse("public_app:api_catalog_json")
    package = request.GET.get("package")
    if package:
        target = reverse(
            "public_app:api_section_json",
            kwargs={"distribution": _distribution(package)},
        )
    return redirect(target, permanent=True)


# EOF
