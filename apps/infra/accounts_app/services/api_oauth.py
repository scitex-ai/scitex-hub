"""OAuth 2.1 access to the /api/v1 operations and hosted MCP (remote connectors).

Remote MCP connectors (Claude custom connectors, ChatGPT apps, ...) cannot be
given a pasted ``scitex_…`` key: they sign the person in with OAuth and send
the access token the Hub's authorization server (django-oauth-toolkit at
``/oauth/``) issued. Two pieces make such a token usable on ``/api/v1/``:

* :class:`ApiScopes` — the scopes the authorization server offers on its
  consent page: the OpenID ones plus the same v1 scopes a person can give an
  API key in Settings > API keys (one source, ``api_key_scope_choices``), minus
  full access ``*``, which a third-party client is never offered;
* :func:`oauth_caller` — the ``ApiCaller`` of a valid access token: the v1
  scopes the person granted at consent (``effective_scopes`` drops the
  OpenID ones), through the same project rights as a key.

What an OAuth client is granted is decided at consent, never by the token
request: the token's scopes are whatever the person approved.
"""

from __future__ import annotations

from oauth2_provider.scopes import BaseScopes

from .api_key_scope_choices import FULL_ACCESS, scope_groups
from .api_scopes import effective_scopes, is_v1_scope


def api_scope_choices() -> dict:
    """``{scope: label}`` of every v1 scope an OAuth client may ask for.

    The key page's choices for an ordinary member (so no staff-only grant),
    without full access.
    """
    from django.contrib.auth.models import AnonymousUser

    return {
        choice.scope: choice.label
        for group in scope_groups(AnonymousUser())
        for choice in group.choices
        if choice.scope != FULL_ACCESS
    }


def connector_default_scopes() -> list:
    """What a self-registered connector gets when it names no scope: read."""
    return ["*:read"]


def _is_connector(application) -> bool:
    if application is None:
        return False
    from apps.infra.auth_app.oauth_connectors.service import is_connector

    return is_connector(application)


class ApiScopes(BaseScopes):
    """django-oauth-toolkit scopes: the configured OpenID ones + the v1 ones.

    A self-registered connector (``auth_app.oauth_connectors``) may ask only
    for the v1 ones, and defaults to reading.
    """

    def get_all_scopes(self):
        from oauth2_provider.settings import oauth2_settings

        return {**oauth2_settings.SCOPES, **api_scope_choices()}

    def get_available_scopes(self, application=None, request=None, *args, **kwargs):
        if _is_connector(application):
            return list(api_scope_choices())
        return list(self.get_all_scopes())

    def get_default_scopes(self, application=None, request=None, *args, **kwargs):
        from oauth2_provider.settings import oauth2_settings

        if _is_connector(application):
            return connector_default_scopes()
        return list(oauth2_settings.DEFAULT_SCOPES)


def public_origin(request) -> str:
    """The Hub's public origin: the OAuth issuer's, else the request's.

    Behind a proxy that does not forward the scheme (dev), the request says
    ``http``; discovery documents and audience checks must use the public
    ``https`` address a connector was given.
    """
    from urllib.parse import urlsplit

    from oauth2_provider.settings import oauth2_settings

    issuer = oauth2_settings.OIDC_ISS_ENDPOINT
    if issuer:
        parts = urlsplit(issuer)
        return f"{parts.scheme}://{parts.netloc}"
    return request.build_absolute_uri("/").rstrip("/")


def oauth_caller(request, tier_of):
    """The ``ApiCaller`` of the request's OAuth access token, or ``None``.

    ``None`` when the bearer is not a valid access token of this Hub's
    authorization server: unknown, expired, revoked (DOT deletes revoked
    tokens), issued for another resource (RFC 8707 audience, checked
    against the PUBLIC URL of this request), or of an unusable application.
    The caller then treats it as an invalid credential.
    """
    import hashlib

    from oauth2_provider.models import get_access_token_model
    from scitex_sdk.app.api_exec import ApiCaller

    header = request.headers.get("Authorization", "")
    raw = header[7:].strip() if header.startswith("Bearer ") else ""
    if not raw:
        return None
    checksum = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    token = (
        get_access_token_model()
        .objects.select_related("user", "application")
        .filter(token_checksum=checksum)
        .first()
    )
    if token is None or not token.is_valid():
        return None
    if token.resource and not token.allows_audience(
        public_origin(request) + request.path
    ):
        return None
    application = token.application
    if application is not None and not application.is_usable(request):
        return None
    user = token.user
    if user is None or not user.is_active:
        return None
    request.user = user
    # Only v1 scopes, and never full access: neither a legacy grant (``mcp``
    # is full access for staff keys) nor ``*`` is offered at consent
    # (ApiScopes), so a stored token naming one gets nothing from it.
    granted = [s for s in token.scope.split() if is_v1_scope(s) and s != FULL_ACCESS]
    return ApiCaller(
        user=user,
        scopes=effective_scopes(granted, user),
        via="oauth",
        token_id=f"oauth:{getattr(application, 'client_id', '')}",
        tier=tier_of(user),
    )


__all__ = [
    "ApiScopes",
    "api_scope_choices",
    "connector_default_scopes",
    "oauth_caller",
    "public_origin",
]
