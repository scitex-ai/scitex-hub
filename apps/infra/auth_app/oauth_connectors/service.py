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
#: The longest client_name accepted at all; checked before any folding, so
#: the name checks never run over an arbitrarily long string.
MAX_NAME_INPUT = 1000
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
    if "%" in (parts.netloc or ""):
        raise Refused("invalid_redirect_uri", "a redirect_uri host may not be encoded")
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


#: The characters a connector's client_name may contain after NFKC: printable
#: ASCII (Latin letters, digits, space, punctuation), Latin-1 letters, and
#: Japanese (Hiragana, Katakana with the prolonged sound mark, CJK ideographs,
#: CJK punctuation, full/half-width forms). Anything else (Greek, Cyrillic,
#: Lisu, Cherokee, ...) is refused: a strict allowlist leaves no look-alike
#: letter for the vendor check to miss.
_NAME_RANGES = (
    (0x0020, 0x007E),  # printable ASCII
    (0x00C0, 0x00D6),  # Latin-1 letters (without the multiplication sign)
    (0x00D8, 0x00F6),  # ... and without the division sign
    (0x00F8, 0x00FF),
    (0x3000, 0x303F),  # CJK symbols and punctuation
    (0x3040, 0x309F),  # Hiragana
    (0x30A0, 0x30FF),  # Katakana (incl. U+30FC prolonged sound mark)
    (0x3400, 0x4DBF),  # CJK Unified Ideographs Extension A
    (0x4E00, 0x9FFF),  # CJK Unified Ideographs
    (0xFF00, 0xFFEF),  # half-width and full-width forms
)


def _name_char_allowed(ch: str) -> bool:
    code = ord(ch)
    return any(low <= code <= high for low, high in _NAME_RANGES)


#: Latin-1 letters that read as other letters, folded BEFORE accents are
#: stripped (NFKD would otherwise leave them as non-ASCII and drop them).
_LATIN1_FOLDS = (
    str.maketrans({"ø": "o", "ð": "d", "þ": "p", "æ": "ae", "œ": "oe"}),
    # a ligature also reads as its first letter ("Clæude" ~ "Claude")
    str.maketrans({"ø": "o", "ð": "d", "þ": "p", "æ": "a", "œ": "o"}),
)
#: ASCII characters read as letters of a vendor name ("C1aude", "OpenAl"),
#: applied to the name AND to the vendor names, so "l"/"I"/"1"/"|"/"!" all
#: compare equal, as do "0"/"o" and "rn"/"m".
_ASCII_SKELETON = str.maketrans(
    {
        "0": "o",
        "1": "l",
        "i": "l",
        "|": "l",
        "!": "l",
        "4": "a",
        "@": "a",
        "3": "e",
        "5": "s",
        "$": "s",
        "9": "g",
    }
)
#: Characters that stand in for the katakana prolonged sound mark.
_KANA_DASHES = str.maketrans(dict.fromkeys("一-‐―〜", "ー"))
_JAPANESE = re.compile(r"[\u3000-\u9fff\uff00-\uffef]")
_ASCII_ALNUM = re.compile(r"[A-Za-z0-9]")

#: Vendor names written in katakana, matched with spaces and the middle dot
#: removed (after NFKC, so half-width katakana is folded first).
KANA_BRANDS = {
    "クロード": "claude",
    "アンソロピック": "anthropic",
    "オープンエーアイ": "openai",
    "チャットジーピーティー": "chatgpt",
    "ジェミニ": "gemini",
    "グーグル": "google",
    "マイクロソフト": "microsoft",
    "コパイロット": "copilot",
    "ギットハブ": "github",
    "サイテックス": "scitex",
}


def _skeleton(text: str) -> str:
    return text.translate(_ASCII_SKELETON).replace("rn", "m")


def _katakana(text: str) -> str:
    """``text`` with Hiragana folded to Katakana and dash look-alikes to ー."""
    folded = "".join(
        chr(ord(ch) + 0x60) if "\u3041" <= ch <= "\u3096" else ch for ch in text
    )
    return folded.translate(_KANA_DASHES)


def brands_named(name: str) -> set:
    """The vendor names an allowlisted, NFKC-normalised ``name`` refers to.

    Refuses a space-separated word mixing ASCII letters or digits with
    Japanese characters (a Japanese character standing in for a letter,
    such as "C丨aude"). Latin-1 look-alikes are folded (ß -> s first),
    accents stripped, and the ASCII skeleton of the name (digits and symbols
    read as letters) is compared with the skeletons of the vendor names.
    Katakana vendor names are matched after Hiragana is folded to Katakana
    and dash look-alikes to the prolonged sound mark.
    """
    for word in name.split():
        if _ASCII_ALNUM.search(word) and _JAPANESE.search(word):
            raise Refused(
                "invalid_client_metadata",
                "a word of client_name mixes Latin letters or digits with Japanese",
            )
    found = set()
    for fold in _LATIN1_FOLDS:
        sharp_s = name.replace("ß", "s").replace("ẞ", "s")  # before casefold ("ss")
        lowered = unicodedata.normalize("NFKD", sharp_s.casefold().translate(fold))
        ascii_only = "".join(ch for ch in lowered if ch.isascii())
        folded = _skeleton(re.sub(r"[^a-z0-9|!@$]", "", ascii_only))
        found |= {brand for brand in BRAND_HOSTS if _skeleton(brand) in folded}
    kana = re.sub(r"[\s・･]", "", _katakana(name))
    found |= {brand for word, brand in KANA_BRANDS.items() if word in kana}
    return found


def clean_client_name(raw, uris) -> str:
    """The name the consent screen shows for a connector.

    NFKC-normalised, without control or format characters (bidi overrides
    included), whitespace collapsed, then held to a strict allowlist of
    characters (:data:`_NAME_RANGES`; anything else is refused). A vendor's
    name (:func:`brands_named`: look-alike letters folded, katakana vendor
    names included) is kept only when every
    redirect host belongs to that vendor; a local (loopback) app claiming one
    is shown as a neutral local app, anything else is refused.
    """
    if raw is None or raw == "":
        raw = "MCP connector"
    if not isinstance(raw, str):
        raise Refused("invalid_client_metadata", "client_name must be a string")
    if len(raw) > MAX_NAME_INPUT:
        raise Refused(
            "invalid_client_metadata",
            f"client_name must be at most {MAX_NAME_INPUT} characters",
        )
    text = unicodedata.normalize("NFKC", raw)
    text = "".join(ch for ch in text if unicodedata.category(ch)[0] != "C")
    full = " ".join(text.split()) or "MCP connector"
    name = full[:MAX_NAME]
    if not all(_name_char_allowed(ch) for ch in full):
        raise Refused(
            "invalid_client_metadata",
            "client_name may use Latin letters, digits, punctuation and Japanese only",
        )
    hosts = redirect_hosts(uris)
    for brand in sorted(brands_named(full)):
        vendor_hosts = BRAND_HOSTS[brand]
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
