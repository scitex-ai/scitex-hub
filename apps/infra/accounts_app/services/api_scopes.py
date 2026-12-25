"""API key scopes in the v1 grammar, and what a stored legacy scope grants.

v1 scopes are ``<package>:<resource>:<read|write>`` with the wildcards ``*``,
``*:read``, ``*:write``, ``<package>:*``, ``<package>:*:<access>`` and
``<package>:<resource>:*`` (API-A003); ``write`` implies ``read``.

Keys minted before v1 carry legacy names. API-A005 fixes what they grant on
``/api/v1/`` (they keep their meaning on the legacy surfaces that read them):

* ``*`` stays ``*``;
* ``api`` and ``mcp`` become ``*`` for operators (staff) only, and nothing for
  anyone else: they were broad grants, and a member's key must not silently
  turn into full access;
* ``publish`` becomes ``live-paper:papers:write``;
* ``project:read`` / ``project:write`` become the Hub's project and file
  resources; ``scholar:read`` becomes ``scholar:*:read``.

Anything else grants nothing on v1.
"""

from __future__ import annotations

import re

_NAME = r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*"
#: One v1 scope, wildcards included.
V1_SCOPE_RE = re.compile(
    rf"^(?:\*|\*:(?:read|write)|{_NAME}:\*(?::(?:read|write))?"
    rf"|{_NAME}:{_NAME}:(?:read|write|\*))$"
)

_LEGACY = {
    "publish": ("live-paper:papers:write",),
    "project:read": ("hub:projects:read", "hub:files:read"),
    "project:write": ("hub:projects:write", "hub:files:write", "hub:uploads:write"),
    "scholar:read": ("scholar:*:read",),
}
_OPERATOR_ONLY = frozenset({"api", "mcp"})

#: What a key minted in the settings page or by the API gets when the caller
#: names no scope: read everything, write nothing (API-A005).
DEFAULT_SCOPES = ("*:read",)


def is_v1_scope(scope: str) -> bool:
    return isinstance(scope, str) and bool(V1_SCOPE_RE.match(scope))


def effective_scopes(stored, user) -> tuple:
    """The v1 scopes a key's stored scope list grants to ``user``."""
    out: list = []
    for scope in stored or ():
        scope = str(scope)
        if is_v1_scope(scope):
            granted = (scope,)
        elif scope in _OPERATOR_ONLY:
            granted = ("*",) if getattr(user, "is_staff", False) else ()
        else:
            granted = _LEGACY.get(scope, ())
        out.extend(s for s in granted if s not in out)
    return tuple(out)


def _parts(scope: str) -> tuple:
    """``(package, resource, access)`` with ``*`` for every wildcard part."""
    if scope == "*":
        return ("*", "*", "*")
    pieces = scope.split(":")
    if pieces[0] == "*":
        return ("*", "*", pieces[1])
    if len(pieces) == 2:
        return (pieces[0], "*", "*")
    return tuple(pieces)


def _covers_one(granted: str, requested: str) -> bool:
    gp, gr, ga = _parts(granted)
    rp, rr, ra = _parts(requested)
    if gp != "*" and gp != rp:
        return False
    if gr != "*" and gr != rr:
        return False
    # ``write`` implies ``read``, so a granted write covers any access.
    return ga in ("*", "write") or ga == ra


def covers(granted, requested: str) -> bool:
    """Whether ``granted`` scopes include everything ``requested`` grants.

    A token may mint or rotate only tokens it could itself act as: the new
    scope must be no broader than one scope the caller already holds.
    """
    return any(_covers_one(g, requested) for g in granted if is_v1_scope(g))


#: Legacy stored names that legacy routes always honoured for writes.
_LEGACY_WRITE = frozenset({"api", "project:write"})


def key_may_write(key) -> bool:
    """Whether ``key`` holds any write grant at all (v1 or legacy).

    The floor the DRF authentication class applies to unsafe methods: the
    default ``*:read`` key, and any key whose scopes grant only reads, may
    not change data on any legacy route.
    """
    stored = [str(s) for s in key.scopes or []]
    if "*" in stored or _LEGACY_WRITE.intersection(stored):
        return True
    return any(
        _parts(scope)[2] in ("*", "write")
        for scope in effective_scopes(stored, key.user)
    )


def key_allows(request, scope: str, legacy=()) -> bool:
    """Whether the API key a legacy DRF view authenticated grants ``scope``.

    Session and JWT callers carry no key and keep their previous access. A
    key passes if its v1 grant covers ``scope`` or it holds one of the
    ``legacy`` names the route always honoured (so existing ``api`` /
    ``project:write`` keys keep working); a ``publish`` key no longer reaches
    project routes.
    """
    from apps.infra.accounts_app.models.api_key import APIKey

    key = getattr(request, "auth", None)
    if not isinstance(key, APIKey):
        return True
    stored = [str(s) for s in key.scopes or []]
    if "*" in stored or any(name in stored for name in legacy):
        return True
    return covers(effective_scopes(stored, key.user), scope)


def key_has_full_rights(request, or_named=()) -> bool:
    """Whether a legacy DRF view may do what a key needs every permission for.

    Session and JWT callers carry no key: yes. A key passes with ``*``, or with
    one of the stored names in *or_named*, which stand for just this act.
    """
    from apps.infra.accounts_app.models.api_key import APIKey

    key = getattr(request, "auth", None)
    if not isinstance(key, APIKey):
        return True
    stored = [str(s) for s in key.scopes or []]
    return "*" in effective_scopes(stored, key.user) or any(
        name in stored for name in or_named
    )


__all__ = [
    "DEFAULT_SCOPES",
    "key_allows",
    "key_has_full_rights",
    "key_may_write",
    "V1_SCOPE_RE",
    "covers",
    "effective_scopes",
    "is_v1_scope",
]
