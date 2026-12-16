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
* registrations are rate-limited per client address (an IPv6 /64 counts as
  one) and in total per hour;
* a client unused for ``unused_days`` is deleted with its tokens
  (:func:`expire_unused`, a beat task); staff list and revoke them in the admin.

Registration is OFF unless ``OAUTH_CONNECTOR_REGISTRATION_ENABLED`` is set
(``SCITEX_HUB_OAUTH_CONNECTOR_REGISTRATION``); while off the endpoint answers
404 and the server metadata names no registration endpoint.

Settings: ``OAUTH_CONNECTORS = {"per_ip_per_hour", "global_per_hour",
"unused_days"}``; ``OAUTH_CONNECTOR_PROXY_PEERS`` (CIDRs of the tunnel peer
whose ``CF-Connecting-IP`` is believed for the rate limit).
"""

from __future__ import annotations

import ipaddress
import json
import re
import unicodedata
from datetime import timedelta
from urllib.parse import urlsplit

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone

DEFAULTS = {"per_ip_per_hour": 10, "global_per_hour": 200, "unused_days": 30}
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
MAX_REDIRECT_URIS = 5
MAX_NAME = 100
NEUTRAL_LOCAL_NAME = "AI app on this computer"

#: Names a connector may carry only when it sends the person back to that
#: vendor's own host (compared on the name with case, spacing and
#: punctuation removed).
BRAND_HOSTS = {
    "scitex": ("scitex.ai",),
    "anthropic": ("claude.ai", "claude.com", "anthropic.com"),
    "claude": ("claude.ai", "claude.com", "anthropic.com"),
    "openai": ("chatgpt.com", "openai.com"),
    "chatgpt": ("chatgpt.com", "openai.com"),
    "google": ("google.com",),
    "gemini": ("google.com",),
    "microsoft": ("microsoft.com",),
    "copilot": ("microsoft.com", "github.com"),
    "github": ("github.com",),
}


def config() -> dict:
    return {**DEFAULTS, **getattr(settings, "OAUTH_CONNECTORS", {})}


def registration_enabled() -> bool:
    return bool(getattr(settings, "OAUTH_CONNECTOR_REGISTRATION_ENABLED", False))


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


def _has_space_or_control(text: str) -> bool:
    return any(ch.isspace() or unicodedata.category(ch)[0] in ("C", "Z") for ch in text)


def check_redirect_uri(uri) -> str:
    """``uri`` if a connector may register it, else :class:`Refused`.

    One URL, no whitespace or control characters (the stored list is split
    on whitespace), an ASCII host (punycode for internationalised names, so
    the consent screen cannot show a look-alike), and https, or http on a
    loopback host.
    """
    if not isinstance(uri, str) or not uri or len(uri) > 2000:
        raise Refused("invalid_redirect_uri", "each redirect_uri must be a URL")
    if _has_space_or_control(uri) or not uri.isascii():
        raise Refused(
            "invalid_redirect_uri",
            "a redirect_uri must be one ASCII URL (punycode for international hosts)",
        )
    parts = urlsplit(uri)
    host = (parts.hostname or "").lower()
    if parts.fragment or not host or parts.username or parts.password:
        raise Refused("invalid_redirect_uri", "redirect_uri not allowed")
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
    name = clean_client_name(data.get("client_name"), uris)
    return {"name": name, "redirect_uris": uris}


def redirect_hosts(uris) -> list:
    return sorted({(urlsplit(u).hostname or "").lower() for u in uris})


def _host_of_vendor(host: str, vendor_hosts) -> bool:
    return any(host == d or host.endswith("." + d) for d in vendor_hosts)


#: Scripts whose letters pass for Latin ones; a name mixing one of them with
#: Latin letters is refused (a look-alike such as Cyrillic "С" in "Сlaude").
CONFUSABLE_SCRIPTS = frozenset({"CYRILLIC", "GREEK", "ARMENIAN", "CHEROKEE", "COPTIC"})

#: Letters of those scripts that read as a Latin letter, for the vendor check
#: of a single-script name (a skeleton in the spirit of UTS #39).
_SKELETON = str.maketrans(
    {
        **dict.fromkeys("аАɑα", "a"),
        **dict.fromkeys("ВвβЬ", "b"),
        **dict.fromkeys("СсϲςϹ", "c"),
        **dict.fromkeys("ԁ", "d"),
        **dict.fromkeys("ЕеЁёΕε", "e"),
        **dict.fromkeys("ԍ", "g"),
        **dict.fromkeys("НнһΗ", "h"),
        **dict.fromkeys("ІіӀӏΙιΊ", "i"),
        **dict.fromkeys("Јј", "j"),
        **dict.fromkeys("КкΚκ", "k"),
        **dict.fromkeys("Ⅼ", "l"),
        **dict.fromkeys("МмΜ", "m"),
        **dict.fromkeys("Νη", "n"),
        **dict.fromkeys("ОоΟοσ", "o"),
        **dict.fromkeys("РрΡρ", "p"),
        **dict.fromkeys("ԛ", "q"),
        **dict.fromkeys("Ѕѕ", "s"),
        **dict.fromkeys("ТтΤτ", "t"),
        **dict.fromkeys("υ", "u"),
        **dict.fromkeys("νѵ", "v"),
        **dict.fromkeys("ԝѡ", "w"),
        **dict.fromkeys("ХхΧχ", "x"),
        **dict.fromkeys("УуҮүΥγ", "y"),
        **dict.fromkeys("Ζ", "z"),
    }
)


def _scripts(text: str) -> set:
    """The scripts of the letters in ``text`` (first word of their names)."""
    out = set()
    for ch in text:
        if unicodedata.category(ch).startswith("L"):
            out.add(unicodedata.name(ch, "UNKNOWN").split(" ")[0])
    return out


def _skeleton(text: str) -> str:
    """Lower-case ASCII letters and digits a reader would see in ``text``."""
    return re.sub(r"[^a-z0-9]", "", text.casefold().translate(_SKELETON))


def clean_client_name(raw, uris) -> str:
    """The name the consent screen shows for a connector.

    NFKC-normalised, without control or format characters (bidi overrides
    included), whitespace collapsed. A name mixing Latin letters with letters
    of a look-alike script is refused; the vendor check reads the name's
    confusables skeleton, so a single-script look-alike is caught too. A
    vendor's name is kept only when every
    redirect host belongs to that vendor; a local (loopback) app claiming one
    is shown as a neutral local app, anything else is refused.
    """
    if raw is None or raw == "":
        raw = "MCP connector"
    if not isinstance(raw, str):
        raise Refused("invalid_client_metadata", "client_name must be a string")
    text = unicodedata.normalize("NFKC", raw)
    text = "".join(ch for ch in text if unicodedata.category(ch)[0] != "C")
    name = " ".join(text.split())[:MAX_NAME] or "MCP connector"
    scripts = _scripts(name)
    if "LATIN" in scripts and scripts & CONFUSABLE_SCRIPTS:
        raise Refused(
            "invalid_client_metadata",
            "client_name mixes Latin letters with look-alike letters of another script",
        )
    folded = _skeleton(name)
    hosts = redirect_hosts(uris)
    for brand, vendor_hosts in BRAND_HOSTS.items():
        if brand not in folded:
            continue
        if all(_host_of_vendor(h, vendor_hosts) for h in hosts):
            continue
        if all(_is_loopback(h) for h in hosts):
            return NEUTRAL_LOCAL_NAME
        raise Refused(
            "invalid_client_metadata",
            "client_name names a vendor whose host it does not redirect to",
        )
    return name


def _proxy_peer(address) -> bool:
    peers = getattr(settings, "OAUTH_CONNECTOR_PROXY_PEERS", ()) or ()
    try:
        ip = ipaddress.ip_address(address)
    except (TypeError, ValueError):
        return False
    for cidr in peers:
        try:
            if ip in ipaddress.ip_network(str(cidr).strip(), strict=False):
                return True
        except ValueError:
            continue
    return False


def rate_key(request) -> str:
    """The rate-limit bucket of a registration request.

    The TCP peer, unless the peer is the configured tunnel
    (``OAUTH_CONNECTOR_PROXY_PEERS``), whose ``CF-Connecting-IP`` is then
    believed; no other forwarded header picks the bucket. IPv6 is keyed by
    its /64, which one client usually holds whole.
    """
    peer = request.META.get("REMOTE_ADDR") or ""
    address = peer
    if _proxy_peer(peer):
        address = (request.META.get("HTTP_CF_CONNECTING_IP") or "").strip() or peer
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return "unknown"
    if ip.version == 6:
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


def _count(key: str) -> int:
    if cache.add(key, 1, timeout=3600):
        return 1
    try:
        return cache.incr(key)
    except ValueError:  # expired between add and incr
        cache.add(key, 1, timeout=3600)
        return 1


def _rate_limited(bucket: str) -> bool:
    """Count this registration; True once over the per-client or total cap.

    The per-client check runs first, and only a request it lets through
    counts toward the total, so one client flooding cannot use up the total
    cap and lock every other client out.
    """
    limits = config()
    if _count(f"oauth-connectors:register:{bucket}") > limits["per_ip_per_hour"]:
        return True
    return _count("oauth-connectors:register:all") > limits["global_per_hour"]


def register(request) -> JsonResponse:
    """POST /oauth/connectors/register — RFC 7591 for connectors only."""
    from oauth2_provider.models import get_application_model

    from apps.infra.accounts_app.services.api_oauth import connector_default_scopes

    from .models import ConnectorClient

    if not registration_enabled():
        return JsonResponse({"error": "not_found"}, status=404)
    if request.method != "POST":
        return JsonResponse({"error": "invalid_request"}, status=405)
    bucket = rate_key(request)
    try:
        if _rate_limited(bucket):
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
    # One URI per line; split again and compare, so nothing the checks above
    # did not see can ride along in the stored list.
    stored = "\n".join(fields["redirect_uris"])
    if stored.split() != fields["redirect_uris"]:
        return JsonResponse(
            {"error": "invalid_redirect_uri", "error_description": "bad redirect_uris"},
            status=400,
        )
    Application = get_application_model()
    with transaction.atomic():
        application = Application.objects.create(
            user=None,
            name=fields["name"],
            client_type=Application.CLIENT_PUBLIC,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            redirect_uris=stored,
            skip_authorization=False,
        )
        ConnectorClient.objects.create(
            application=application, registered_ip=bucket[:64]
        )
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
    "clean_client_name",
    "config",
    "expire_unused",
    "is_connector",
    "mark_used",
    "rate_key",
    "redirect_hosts",
    "register",
    "registration_enabled",
]
