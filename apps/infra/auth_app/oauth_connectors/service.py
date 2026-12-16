"""Dynamic client registration for remote MCP connectors, with its safeguards.

A remote connector (Claude custom connector, ChatGPT app, ``mcp-remote``)
registers itself at ``/oauth/connectors/register`` (RFC 7591) before it signs
the person in. Registration is anonymous, so what it may create is narrow:

* always a PUBLIC client (no secret; PKCE is required for every client,
  ``SciTexOAuth2Validator``) using the authorization-code grant only;
* redirect URIs must be ``https``, or ``http`` on a loopback host
  (``localhost``, ``127.0.0.1``, ``[::1]``) for desktop apps (RFC 8252);
* its scopes are the /api/v1 ones only, never full access
  (``accounts_app.services.api_oauth``);
* the person always sees the consent screen, which names the client and the
  host it will send them back to (:class:`ConnectorAuthorizationView`);
* registrations are rate-limited per client IP;
* a client unused for ``unused_days`` is deleted with its tokens
  (:func:`expire_unused`, a beat task); staff list and revoke them in the admin.

Settings: ``OAUTH_CONNECTORS = {"per_ip_per_hour", "unused_days"}``.
"""

from __future__ import annotations

import ipaddress
import json
from datetime import timedelta
from urllib.parse import urlsplit

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone

DEFAULTS = {"per_ip_per_hour": 10, "unused_days": 30}
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
MAX_REDIRECT_URIS = 5
MAX_NAME = 100


def config() -> dict:
    return {**DEFAULTS, **getattr(settings, "OAUTH_CONNECTORS", {})}


class Refused(Exception):
    """An RFC 7591 error: ``error`` code, description, HTTP status."""

    def __init__(self, error: str, description: str, status: int = 400):
        super().__init__(description)
        self.error, self.description, self.status = error, description, status


def _is_loopback(host: str) -> bool:
    if host in LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def check_redirect_uri(uri) -> str:
    """``uri`` if a connector may register it, else :class:`Refused`."""
    if not isinstance(uri, str) or not uri or len(uri) > 2000:
        raise Refused("invalid_redirect_uri", "each redirect_uri must be a URL")
    parts = urlsplit(uri)
    host = (parts.hostname or "").lower()
    if parts.fragment or not host or parts.username or parts.password:
        raise Refused("invalid_redirect_uri", f"redirect_uri not allowed: {uri}")
    if parts.scheme == "https":
        return uri
    if parts.scheme == "http" and _is_loopback(host):
        return uri
    raise Refused(
        "invalid_redirect_uri",
        "redirect_uris must be https, or http on localhost for desktop apps",
    )


def check_metadata(data) -> dict:
    """The Application fields a connector's RFC 7591 metadata may set."""
    if not isinstance(data, dict):
        raise Refused("invalid_client_metadata", "body must be a JSON object")
    uris = data.get("redirect_uris")
    if not isinstance(uris, list) or not uris or len(uris) > MAX_REDIRECT_URIS:
        raise Refused(
            "invalid_redirect_uri",
            f"redirect_uris must list 1 to {MAX_REDIRECT_URIS} URLs",
        )
    uris = [check_redirect_uri(u) for u in uris]
    grants = data.get("grant_types", ["authorization_code"])
    if (
        not isinstance(grants, list)
        or not set(grants)
        <= {
            "authorization_code",
            "refresh_token",
        }
        or "authorization_code" not in grants
    ):
        raise Refused(
            "invalid_client_metadata",
            "only the authorization_code grant (with refresh_token) is offered",
        )
    response_types = data.get("response_types", ["code"])
    if response_types != ["code"]:
        raise Refused("invalid_client_metadata", "only response_type code is offered")
    # Absent means public (RFC 7591 lets the server choose); anything named
    # other than "none" is refused: a self-registered client cannot keep a
    # secret we could trust.
    if (
        "token_endpoint_auth_method" in data
        and data["token_endpoint_auth_method"] != "none"
    ):
        raise Refused(
            "invalid_client_metadata",
            "connectors register as public clients: token_endpoint_auth_method none",
        )
    name = data.get("client_name") or "MCP connector"
    if not isinstance(name, str):
        raise Refused("invalid_client_metadata", "client_name must be a string")
    return {"name": " ".join(name.split())[:MAX_NAME], "redirect_uris": uris}


def _rate_limited(ip: str) -> bool:
    """Count this registration against ``ip``; True once over the hourly cap."""
    key = f"oauth-connectors:register:{ip}"
    if cache.add(key, 1, timeout=3600):
        return False
    try:
        count = cache.incr(key)
    except ValueError:  # expired between add and incr
        cache.add(key, 1, timeout=3600)
        return False
    return count > config()["per_ip_per_hour"]


def register(request) -> JsonResponse:
    """POST /oauth/connectors/register — RFC 7591 for connectors only."""
    from oauth2_provider.models import get_application_model

    from apps.client_ip import get_client_ip
    from apps.infra.accounts_app.services.api_oauth import connector_default_scopes

    from .models import ConnectorClient

    if request.method != "POST":
        return JsonResponse({"error": "invalid_request"}, status=405)
    ip = get_client_ip(request) or ""
    try:
        if _rate_limited(ip):
            raise Refused(
                "too_many_requests", "too many registrations; try again later", 429
            )
        try:
            data = json.loads(request.body or b"{}")
        except (ValueError, UnicodeDecodeError):
            raise Refused("invalid_client_metadata", "body must be JSON") from None
        fields = check_metadata(data)
    except Refused as exc:
        return JsonResponse(
            {"error": exc.error, "error_description": exc.description},
            status=exc.status,
        )
    Application = get_application_model()
    with transaction.atomic():
        application = Application.objects.create(
            user=None,
            name=fields["name"],
            client_type=Application.CLIENT_PUBLIC,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            redirect_uris=" ".join(fields["redirect_uris"]),
            skip_authorization=False,
        )
        ConnectorClient.objects.create(application=application, registered_ip=ip[:64])
    return JsonResponse(
        {
            "client_id": application.client_id,
            "client_id_issued_at": int(application.created.timestamp()),
            "client_name": application.name,
            "redirect_uris": fields["redirect_uris"],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
            "scope": " ".join(connector_default_scopes()),
        },
        status=201,
    )


def is_connector(application) -> bool:
    from .models import ConnectorClient

    return (
        application is not None
        and ConnectorClient.objects.filter(application_id=application.pk).exists()
    )


def mark_used(sender, request, token, **kwargs) -> None:
    """``app_authorized`` receiver: a token was issued to the client now."""
    from .models import ConnectorClient

    application = getattr(token, "application", None)
    if application is not None:
        ConnectorClient.objects.filter(application_id=application.pk).update(
            last_used_at=timezone.now()
        )


def expire_unused(now=None) -> int:
    """Delete connector clients (and their tokens) unused for ``unused_days``."""
    from django.db.models import Q

    from .models import ConnectorClient

    cutoff = (now or timezone.now()) - timedelta(days=config()["unused_days"])
    stale = ConnectorClient.objects.filter(
        Q(last_used_at__lt=cutoff)
        | Q(last_used_at__isnull=True, registered_at__lt=cutoff)
    )
    count = 0
    for client in stale.select_related("application"):
        client.application.delete()  # cascades tokens, grants and this row
        count += 1
    return count


__all__ = [
    "Refused",
    "check_metadata",
    "check_redirect_uri",
    "config",
    "expire_unused",
    "is_connector",
    "mark_used",
    "register",
]
