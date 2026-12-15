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


def mcp_endpoint():
    """The hosted MCP endpoint over the Hub dock and every admitted leaf.

    Hosted MCP for ordinary user keys at ``/api/v1/mcp`` serves the same
    admitted operations as tools, filtered by the caller's scopes and tier
    (API contract v1 section 11), authenticated by ``SCITEX_API_CALLER``.
    The operator-only ``/mcp`` in ``config/asgi.py`` stays until it is retired.
    """
    from django.conf import settings
    from scitex_sdk.app.api_mcp_http import HostedMcp
    from scitex_sdk.app.api_serve import admitted_plugins

    from apps.infra.hub_api import HUB_REF

    return HostedMcp(
        [plugin for _ref, plugin in admitted_plugins([HUB_REF]) + admitted_plugins()],
        tool_tiers=getattr(settings, "SCITEX_API_MCP_TOOL_TIERS", None),
        anonymous=bool(getattr(settings, "SCITEX_API_MCP_ANONYMOUS", False)),
        resource_metadata_url=getattr(
            settings, "SCITEX_API_MCP_RESOURCE_METADATA_URL", None
        ),
        allowed_origins=tuple(
            getattr(settings, "SCITEX_API_MCP_ALLOWED_ORIGINS", ()) or ()
        ),
    )


def v1_urlpatterns(endpoint=None) -> list:
    """Hosted MCP, then the Hub dock, then every admitted leaf (no catch-all).

    ``endpoint`` defaults to a fresh :func:`mcp_endpoint`.
    """
    from scitex_sdk.app.api_mcp_http import mcp_urlpattern
    from scitex_sdk.app.api_serve import api_urlpatterns

    from apps.infra.hub_api import HUB_REF

    return (
        [mcp_urlpattern(endpoint=endpoint or mcp_endpoint())]
        + api_urlpatterns(refs=[HUB_REF], catch_all=False)
        + api_urlpatterns(catch_all=False)
    )


# EOF
