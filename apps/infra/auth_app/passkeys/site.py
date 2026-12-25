"""The one address the passkeys of this deployment belong to.

Read from the deployment's configured public address (``SITE_URL``, set by
``SCITEX_HUB_SITE_URL``), never from the request: ``Host`` and the forwarded
headers are chosen by whoever sends them. The browser writes the page's real
origin into the signed answer, and ``forms`` compares it with this one.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from django.conf import settings

_DEFAULT_PORT = {"https": 443, "http": 80}


def relying_party_id() -> str:
    """The host name passkeys are bound to (``scitex.ai``)."""
    return urlsplit(settings.SITE_URL).hostname or ""


def _netloc() -> str:
    """Host, with the port only when it is not the scheme's default."""
    url = urlsplit(settings.SITE_URL)
    if url.port in (None, _DEFAULT_PORT.get(url.scheme)):
        return url.hostname or ""
    return f"{url.hostname}:{url.port}"


def passkey_origin() -> str | None:
    """The only page origin whose passkey answers are accepted.

    ``None`` when the configured address cannot have passkeys: browsers offer
    them on https pages, and on http only for ``localhost``.
    """
    scheme, host = urlsplit(settings.SITE_URL).scheme, relying_party_id()
    if not host or not (scheme == "https" or (scheme, host) == ("http", "localhost")):
        return None
    return f"{scheme}://{_netloc()}"


def passkeys_available(request) -> bool:
    """Is this page shown on the address passkeys belong to?

    Decides only what is OFFERED. What is accepted is decided by
    :func:`passkey_origin`.
    """
    if passkey_origin() is None:
        return False
    return request.get_host().lower().removesuffix(":443") == _netloc()
