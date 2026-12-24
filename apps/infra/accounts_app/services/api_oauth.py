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

Which clients' tokens act on ``/api/v1`` (:func:`api_client_allowed`): a
self-registered connector, an app the token's own user registered, or an app
staff listed in ``OAUTH_API_TRUSTED_CLIENT_IDS``. A member's app authorised
by someone else does not. Minting API keys, setting spend caps and lifting the
limit on the assistant are never delegated to an OAuth client
(:data:`DELEGATION_EXCLUDED_RESOURCES`).
"""

from __future__ import annotations

from oauth2_provider.scopes import BaseScopes

from .api_key_scope_choices import FULL_ACCESS, access_choices, scope_groups
from .api_scopes import effective_scopes, is_v1_scope

#: ``(package, resource)`` an OAuth client is never granted, even under
#: ``*:read``: API keys (``hub:tokens``), spend caps (``hub:spend-caps``) and
#: the limit on the assistant (``hub:assistant-settings``) stay with the
#: person's own key or browser session.
DELEGATION_EXCLUDED_RESOURCES = frozenset(
    {("hub", "tokens"), ("hub", "spend-caps"), ("hub", "assistant-settings")}
)


def _delegable(scope: str) -> bool:
    parts = scope.split(":")
    return len(parts) != 3 or (parts[0], parts[1]) not in DELEGATION_EXCLUDED_RESOURCES


def api_scope_choices() -> dict:
    """``{scope: label}`` of every v1 scope an OAuth client may ask for.

    The key page's choices for an ordinary member (so no staff-only grant):
    reading everything, and the single permissions; never full access. The page groups them under their package; the
    consent screen lists them flat, so a package scope's label names its
    package ("Compute: Read jobs" vs "Datasets: Read jobs").
    """
    from django.contrib.auth.models import AnonymousUser

    anybody = AnonymousUser()
    out = {
        choice.scopes[0]: choice.detail
        for choice in access_choices(anybody)
        if len(choice.scopes) == 1 and choice.scopes[0] != FULL_ACCESS
    }
    for group in scope_groups(anybody):
        for choice in group.choices:
            if _delegable(choice.scope):
                out[choice.scope] = f"{group.title}: {choice.label}"
    return out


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


def delegated_grants(scope_text: str, user) -> tuple:
    """The v1 grants an OAuth token's approved scopes give on ``/api/v1``.

    Only offered v1 scopes count (never ``*`` or a legacy grant such as
    ``mcp``), and ``*:read`` becomes the explicit read scopes it stands for,
    without the non-delegable resources.
    """
    offered = api_scope_choices()
    granted = []
    for scope in scope_text.split():
        if scope == "*:read":
            granted.extend(
                s for s in offered if s.endswith(":read") and not s.startswith("*")
            )
        elif scope in offered and is_v1_scope(scope):
            granted.append(scope)
    return effective_scopes(list(dict.fromkeys(granted)), user)


def trusted_client_ids() -> frozenset:
    from django.conf import settings

    return frozenset(getattr(settings, "OAUTH_API_TRUSTED_CLIENT_IDS", ()) or ())


def is_reviewed_client(application, user) -> bool:
    """Whether ``user`` may treat ``application`` as known (no warning).

    True for an app staff listed, or one ``user`` registered themself; False
    for a self-registered connector and for another member's app.
    """
    if application is None:
        return False
    if application.client_id in trusted_client_ids():
        return True
    if _is_connector(application):
        return False
    return bool(user is not None and application.user_id == getattr(user, "pk", None))


def api_client_allowed(application, user) -> bool:
    """Whether a token of ``application`` held by ``user`` acts on /api/v1."""
    if application is None:
        return False
    return _is_connector(application) or is_reviewed_client(application, user)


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
    if application is None or not application.is_usable(request):
        return None
    user = token.user
    if user is None or not user.is_active:
        return None
    if not api_client_allowed(application, user):
        return None
    # A connector's token must name the resource it was issued for (RFC 8707;
    # MCP clients send it), so it cannot be replayed against another API.
    if _is_connector(application) and not token.resource:
        return None
    request.user = user
    return ApiCaller(
        user=user,
        scopes=delegated_grants(token.scope, user),
        via="oauth",
        token_id=f"oauth:{getattr(application, 'client_id', '')}",
        tier=tier_of(user),
    )


__all__ = [
    "DELEGATION_EXCLUDED_RESOURCES",
    "ApiScopes",
    "api_client_allowed",
    "api_scope_choices",
    "delegated_grants",
    "is_reviewed_client",
    "connector_default_scopes",
    "oauth_caller",
    "public_origin",
    "trusted_client_ids",
]
