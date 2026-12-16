"""Routes of connector OAuth, mounted at the server root by ``config/urls.py``.

Listed BEFORE ``include("oauth2_provider.urls")`` so ``/oauth/authorize/`` is
served by the connector-aware consent view (same path, same behaviour for
every other client).
"""

from __future__ import annotations

from django.urls import path, re_path

from . import views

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
    re_path(
        r"^\.well-known/oauth-authorization-server(?:/(?P<issuer_path>oauth))?$",
        views.ServerMetadataView.as_view(),
        name="oauth-connectors-server-metadata",
    ),
    # RFC 9728 for the hosted MCP routes (and the bare origin form).
    re_path(
        r"^\.well-known/oauth-protected-resource(?:/(?P<resource_path>api/v1/mcp(?:/auth)?))?$",
        views.ResourceMetadataView.as_view(),
        name="oauth-connectors-resource-metadata",
    ),
]
