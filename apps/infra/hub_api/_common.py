"""Shared helpers for the ``hub`` dock's handlers."""

from __future__ import annotations

import ipaddress
from datetime import datetime, timezone

from scitex_sdk.app.api_exec import ApiProblem


def rfc3339(value) -> str | None:
    """A datetime as RFC 3339 UTC with ``Z`` (API-F002), or ``None``."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_rfc3339(value: str, field: str) -> datetime:
    """Parse an RFC 3339 timestamp; a naive one is refused (no silent zone)."""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        parsed = None
    if parsed is None or parsed.tzinfo is None:
        raise ApiProblem(
            400,
            "api.invalid_parameter",
            f"{field} must be an RFC 3339 timestamp with a zone, e.g. 2027-01-01T00:00:00Z",
            errors=[
                {"field": field, "code": "invalid", "message": "RFC 3339 expected"}
            ],
        )
    return parsed


def full_address(path: str) -> str:
    """*path* of this site as an address a caller elsewhere can open.

    The address is the one the API documents name (``api_catalog.base_url``).
    A bare ``/signed/...`` was useless to an outside AI, which knows no host.
    """
    from apps.infra.public_app.services import api_catalog

    return api_catalog.base_url() + path


def not_found() -> ApiProblem:
    """API-E004: absent and not-yours are the same answer."""
    return ApiProblem(404, "api.not_found", "not found")


def user_of(call):
    """The authenticated Django user of an operation call."""
    return call.caller.user


def is_internal_host(host: str | None) -> bool:
    """Whether ``host`` names a machine only the Hub's own network reaches.

    Loopback and private addresses, ``localhost``, single-label names (a
    Docker service such as ``gitea``) and ``.local``/``.internal`` names. The
    dev and staging settings default the Git host to these; a URL built on
    one is unusable to an outside caller, so an answer gives null instead.
    """
    name = (host or "").strip().strip("[]").rstrip(".").lower()
    if not name:
        return True
    try:
        return not ipaddress.ip_address(name).is_global
    except ValueError:
        pass
    return "." not in name or name.endswith((".localhost", ".local", ".internal"))
