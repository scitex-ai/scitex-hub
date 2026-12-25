"""Routes of connector OAuth, mounted at the server root by ``config/urls.py``.

Listed BEFORE ``include("oauth2_provider.urls")`` so ``/oauth/authorize/`` is
served by the connector-aware consent view (same path, same behaviour for
every other client). Plain paths (no regex), so the product-gate audit sees
the already-classified ``.well-known`` and ``oauth`` segments.
"""

from __future__ import annotations

from django.urls import path

from . import views

_SERVER = views.ServerMetadataView.as_view()
_RESOURCE = views.ResourceMetadataView.as_view()

urlpatterns = [
    path(
        "oauth/connectors/register",
        views.register,
        name="oauth-connectors-register",
    ),
    path(
        "oauth/authorize/",
        views.ConnectorAuthorizationView.as_view(),
        name="oauth-connectors-authorize",
    ),
    # RFC 8414 at the root; the issuer is <site>/oauth, so its document is
    # /.well-known/oauth-authorization-server/oauth (the bare form is kept for
    # clients that ignore the issuer path).
    path(
        ".well-known/oauth-authorization-server",
        _SERVER,
        name="oauth-connectors-server-metadata",
    ),
    path(
        ".well-known/oauth-authorization-server/oauth",
        _SERVER,
        name="oauth-connectors-server-metadata-issuer",
    ),
    # RFC 9728 for the hosted MCP routes (and the bare origin form).
    path(
        ".well-known/oauth-protected-resource",
        _RESOURCE,
        name="oauth-connectors-resource-metadata",
    ),
    path(
        ".well-known/oauth-protected-resource/api/v1/mcp",
        _RESOURCE,
        name="oauth-connectors-resource-metadata-mcp",
    ),
    path(
        ".well-known/oauth-protected-resource/api/v1/mcp/auth",
        _RESOURCE,
        name="oauth-connectors-resource-metadata-mcp-auth",
    ),
    path(
        ".well-known/oauth-protected-resource/api/v1/mcp/few",
        _RESOURCE,
        name="oauth-connectors-resource-metadata-mcp-few",
    ),
    path(
        ".well-known/oauth-protected-resource/api/v1/mcp/few/auth",
        _RESOURCE,
        name="oauth-connectors-resource-metadata-mcp-few-auth",
    ),
]
