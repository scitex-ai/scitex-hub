# -*- coding: utf-8 -*-
"""The ``/api/v1`` operations: hosted MCP, the Hub dock and the admitted leaves.

Generic: scitex-sdk admits every plugin of a trusted distribution
(``SCITEX_API_TRUSTED_DISTRIBUTIONS``), restricted to the operations this Hub
opts in (``SCITEX_API_ENABLED_OPERATIONS``, default deny, in
``settings_api_tier``), and serves them (scopes, problem+json, pagination,
idempotency) through the host hooks in settings. Built from ONE admitted list,
so REST, hosted MCP ``tools/list``/``tools/call`` and the catalogue
(``public_app.services.api_catalog``) expose exactly the same operations.

The Hub's own platform resources (``/api/v1/hub/``) are the ``hub`` dock: the
same SDK machinery, admitted by an explicit ref because it lives in Hub source
(the allowlist governs leaf packages, not the Hub's own code).
"""

from __future__ import annotations

#: The hosted MCP that always asks for a credential: a remote connector
#: (Claude custom connector, ChatGPT app) points here, so its first request is
#: answered by the 401 challenge that starts OAuth sign-in instead of the
#: anonymous public-tier session ``/api/v1/mcp`` grants.
MCP_AUTH_ROUTE = "api/v1/mcp/auth"


#: The same tools for an AI assistant: a few listed, the others found
#: (``hub_api._few_mcp``). The address the documentation shows first.
MCP_FEW_ROUTE = "api/v1/mcp/few"
#: The short list for a remote connector: it asks for a sign-in, as
#: :data:`MCP_AUTH_ROUTE` does.
MCP_FEW_AUTH_ROUTE = "api/v1/mcp/few/auth"


def mcp_endpoint(*, few=False, anonymous=None, resource_metadata_url=None):
    """The hosted MCP endpoint over the Hub dock and every admitted leaf.

    Hosted MCP for ordinary user keys at ``/api/v1/mcp`` serves the same
    admitted operations as tools, filtered by the caller's scopes and tier
    (API contract v1 section 11), authenticated by ``SCITEX_API_CALLER``.
    The operator-only ``/mcp`` in ``config/asgi.py`` stays until it is retired.
    ``few``: list the core tools and a search (:data:`MCP_FEW_ROUTE`).
    ``anonymous`` and ``resource_metadata_url`` default to the settings.
    """
    from django.conf import settings
    from scitex_sdk.app.api_serve import admitted_plugins

    from apps.infra.hub_api import HUB_REF
    from apps.infra.hub_api._few_mcp import FewMcp
    from apps.infra.hub_api._hosted_mcp import HubMcp

    return (FewMcp if few else HubMcp)(
        [plugin for _ref, plugin in admitted_plugins([HUB_REF]) + admitted_plugins()],
        tool_tiers=getattr(settings, "SCITEX_API_MCP_TOOL_TIERS", None),
        anonymous=bool(getattr(settings, "SCITEX_API_MCP_ANONYMOUS", False))
        if anonymous is None
        else anonymous,
        resource_metadata_url=resource_metadata_url
        or getattr(
            settings,
            f"SCITEX_API_MCP{'_FEW' if few else ''}_RESOURCE_METADATA_URL",
            None,
        ),
        allowed_origins=tuple(
            getattr(settings, "SCITEX_API_MCP_ALLOWED_ORIGINS", ()) or ()
        ),
    )


def mcp_auth_endpoint(*, few=False):
    """The credential-only hosted MCP of :data:`MCP_AUTH_ROUTE`, or with ``few`` of
    :data:`MCP_FEW_AUTH_ROUTE`.

    Its 401 challenge names the RFC 9728 document of that route, from which a
    connector finds the Hub's OAuth authorization server.
    """
    from django.conf import settings

    name = "MCP_FEW_AUTH" if few else "MCP_AUTH"
    return mcp_endpoint(
        few=few,
        anonymous=False,
        resource_metadata_url=getattr(
            settings, f"SCITEX_API_{name}_RESOURCE_METADATA_URL", None
        ),
    )


def v1_urlpatterns(endpoint=None, auth_endpoint=None, few_endpoint=None) -> list:
    """Hosted MCP (all routes), the Hub dock, every admitted leaf (no catch-all).

    ``endpoint`` and ``auth_endpoint`` default to a fresh :func:`mcp_endpoint`
    and :func:`mcp_auth_endpoint`.
    """
    from django.urls import path
    from scitex_sdk.app.api_mcp_http import mcp_urlpattern, mcp_view
    from scitex_sdk.app.api_serve import api_urlpatterns

    from apps.infra.hub_api import HUB_REF, _faults, _outbound, _paper_years

    quoting = tuple(f"api/v1/{package}/" for package in _outbound.PACKAGES)
    patterns = (
        [
            path(
                MCP_AUTH_ROUTE,
                mcp_view(endpoint=auth_endpoint or mcp_auth_endpoint()),
                name="api-mcp-auth",
            ),
            path(
                MCP_FEW_ROUTE,
                mcp_view(endpoint=few_endpoint or mcp_endpoint(few=True)),
                name="api-mcp-few",
            ),
            path(
                MCP_FEW_AUTH_ROUTE,
                mcp_view(endpoint=mcp_auth_endpoint(few=True)),
                name="api-mcp-few-auth",
            ),
            mcp_urlpattern(endpoint=endpoint or mcp_endpoint()),
        ]
        + api_urlpatterns(refs=[HUB_REF], catch_all=False)
        + [
            _outbound.guarded(p) if str(p.pattern).startswith(quoting) else p
            for p in api_urlpatterns(catch_all=False)
        ]
    )
    for pattern in patterns:
        if str(pattern.pattern) == _paper_years.ROUTE:
            _paper_years.guarded(pattern)
    # Every answer says whose fault a failure was (outermost: it also turns an
    # exception nothing answered into a problem).
    return [_faults.guarded(p) for p in patterns]


# EOF
