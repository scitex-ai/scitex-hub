"""What the Hub's OAuth provider (django-oauth-toolkit) accepts.

- Grants: only the authorization-code grant (PKCE is required for every client,
  ``SciTexOAuth2Validator.is_pkce_required``) and its refresh. The token
  endpoint answers ``unsupported_grant_type`` to password, client-credentials
  and device-code requests, and the authorize endpoint accepts only
  ``response_type=code``, whatever grant an application row records.
- Redirect URIs: ``https`` anywhere, ``http`` only on a loopback host
  (RFC 8252 section 7.3, for native and command-line clients).
- Application management (``/oauth/applications/...``) is staff-only
  (``apps.infra.auth_app.oauth_urls``).
- The consent screen names who registered the application
  (:func:`application_owner_label`).

Settings: ``OAUTH2_PROVIDER`` in ``config/settings/settings_auth.py``.
"""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

#: The authorization-endpoint response types and token-endpoint grant types
#: the server registers; every other one is unsupported.
RESPONSE_TYPES = ("code",)
GRANT_TYPES = ("authorization_code", "refresh_token")

#: Hosts an ``http`` redirect URI may name (RFC 8252 loopback redirection).
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def is_loopback_host(host: str) -> bool:
    host = (host or "").lower()
    if host in LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def redirect_uri_allowed(uri: str) -> bool:
    """True for an ``https`` URI, or an ``http`` URI on a loopback host."""
    try:
        parts = urlsplit(uri or "")
        host = parts.hostname or ""
    except ValueError:
        return False
    if not host:
        return False
    scheme = parts.scheme.lower()
    if scheme == "https":
        return True
    return scheme == "http" and is_loopback_host(host)


def authorization_code_server(request_validator, **kwargs):
    """``OAUTH2_SERVER_CLASS``: oauthlib's server with only the allowed grants.

    The OpenID Connect server when OIDC is enabled (it issues id_tokens for the
    ``openid`` scope), the plain OAuth 2 server otherwise, in both cases with
    every response type and grant type but :data:`RESPONSE_TYPES` and
    :data:`GRANT_TYPES` removed.
    """
    from oauth2_provider.settings import oauth2_settings

    if oauth2_settings.OIDC_ENABLED:
        from oauthlib.openid import Server
    else:
        from oauthlib.oauth2 import Server

    server = Server(request_validator, **kwargs)
    server._response_types = {
        name: grant
        for name, grant in server._response_types.items()
        if name in RESPONSE_TYPES
    }
    server._grant_types = {
        name: grant
        for name, grant in server._grant_types.items()
        if name in GRANT_TYPES
    }
    return server


#: Shown as the registrant of an application a staff member registered.
FIRST_PARTY_OWNER = "SciTeX"


def application_owner_label(application) -> str:
    """Who registered ``application``, as the consent screen names it.

    ``SciTeX`` when a staff member registered it (first party), the member's
    username when a member did, and an empty string when no account owns it
    (the screen then says the registrant is unknown).
    """
    owner = getattr(application, "user", None)
    if owner is None:
        return ""
    if owner.is_staff:
        return FIRST_PARTY_OWNER
    return owner.get_username()
