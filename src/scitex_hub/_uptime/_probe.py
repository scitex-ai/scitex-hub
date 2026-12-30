#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: src/scitex_hub/_uptime/_probe.py

"""One HTTP(S) GET against a health URL, and the certificate it presented.

Standard library only (``http.client`` + ``ssl``), for two reasons. The
probe runs on a host that is NOT the hub, from a small venv, so it should
not need anything beyond Python itself. And the TLS expiry check must cost
no extra connection: the certificate is read from the socket of the very
request that checked the page, so a prod site sees exactly one GET per run.

Redirects are NOT followed and only the expected status (default 200) is
healthy. ``/healthz/`` answers 200 directly; a 302 there would mean the
route moved, which is worth an alarm rather than a silent hop.
"""

from __future__ import annotations

import http.client
import socket
import ssl
import time
from dataclasses import asdict, dataclass
from typing import Optional
from urllib.parse import urlsplit

__all__ = ["ProbeResult", "probe"]

#: Sent so the hub's access log can tell the off-host probe from a visitor.
USER_AGENT = "SciTeX-Hub-Uptime/1.0 (+off-host probe)"

#: At most this much body is read; a health page is tiny and the probe must
#: not stream a large error page into memory.
_MAX_BODY = 64 * 1024


@dataclass(frozen=True)
class ProbeResult:
    """What one GET saw. ``ok`` is the only field a verdict depends on."""

    url: str
    ok: bool
    status: Optional[int] = None
    error: Optional[str] = None
    elapsed_s: Optional[float] = None
    #: Certificate ``notAfter`` as epoch seconds; None for http:// or when
    #: no TLS session was established.
    cert_not_after: Optional[float] = None

    def to_dict(self) -> dict:
        return asdict(self)


def _connection(
    url: str, timeout_s: float, cafile: Optional[str]
) -> tuple[http.client.HTTPConnection, str]:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"not an http(s) URL: {url!r}")
    path = parts.path or "/"
    if parts.query:
        path = f"{path}?{parts.query}"
    if parts.scheme == "https":
        context = ssl.create_default_context(cafile=cafile)
        conn: http.client.HTTPConnection = http.client.HTTPSConnection(
            parts.hostname, parts.port or 443, timeout=timeout_s, context=context
        )
    else:
        conn = http.client.HTTPConnection(
            parts.hostname, parts.port or 80, timeout=timeout_s
        )
    return conn, path


def probe(
    url: str,
    timeout_s: float = 10.0,
    expect_status: int = 200,
    cafile: Optional[str] = None,
) -> ProbeResult:
    """GET ``url`` once. Never raises for a network fault: it is a result.

    A certificate that fails verification (expired, wrong host, unknown CA)
    is a FAILED probe, not a TLS warning: browsers refuse that site, so for
    its users it is down.
    """
    start = time.monotonic()
    conn, path = _connection(url, timeout_s, cafile)
    try:
        conn.request(
            "GET", path, headers={"User-Agent": USER_AGENT, "Connection": "close"}
        )
        # Read the certificate BEFORE getresponse(): with "Connection: close"
        # the connection drops its socket as soon as the response is parsed.
        not_after = None
        sock = conn.sock
        if isinstance(sock, ssl.SSLSocket):
            cert = sock.getpeercert() or {}
            if cert.get("notAfter"):
                not_after = float(ssl.cert_time_to_seconds(cert["notAfter"]))
        response = conn.getresponse()
        response.read(_MAX_BODY)
        elapsed = time.monotonic() - start
        ok = response.status == expect_status
        return ProbeResult(
            url=url,
            ok=ok,
            status=response.status,
            error=None if ok else f"HTTP {response.status} (expected {expect_status})",
            elapsed_s=round(elapsed, 3),
            cert_not_after=not_after,
        )
    except ssl.SSLCertVerificationError as exc:
        return ProbeResult(url=url, ok=False, error=f"TLS verification failed: {exc}")
    except (socket.timeout, TimeoutError):
        return ProbeResult(url=url, ok=False, error=f"timeout after {timeout_s:g}s")
    except (OSError, http.client.HTTPException) as exc:
        return ProbeResult(
            url=url, ok=False, error=f"{type(exc).__name__}: {exc}"[:300]
        )
    finally:
        conn.close()


# EOF
