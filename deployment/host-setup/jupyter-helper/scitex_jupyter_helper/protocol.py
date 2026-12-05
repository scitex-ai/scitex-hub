"""Wire protocol: one JSON object per connection, closed schema, strict types.

A request is ``{"verb": <name>, ...fields}``. Every field of a verb is
required, no other key is accepted, and each value is checked by type AND
pattern before any verb runs. Paths, scripts and job ids never appear in a
request: the helper derives them from its own config and state.
"""

from __future__ import annotations

import json
import re
import uuid

MAX_REQUEST_BYTES = 4096

_USERNAME_RE = re.compile(r"\A[a-z_][a-z0-9_-]{0,31}\Z")
# Hub owner usernames and project slugs as they appear in the data path.
_PATH_NAME_RE = re.compile(r"\A[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}\Z")
_TOKEN_RE = re.compile(r"\A[A-Za-z0-9_-]{43}\Z")


class ProtocolError(Exception):
    """The request is malformed; ``code`` is returned to the caller."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


def _int(value) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError("not an integer")
    if not 0 <= value <= 2**31 - 1:
        raise ValueError("out of range")
    return value


def _bool(value) -> bool:
    if not isinstance(value, bool):
        raise ValueError("not a boolean")
    return value


def _pattern(regex: re.Pattern):
    def check(value) -> str:
        if not isinstance(value, str) or not regex.match(value):
            raise ValueError("bad format")
        return value

    return check


def _path_name(value) -> str:
    value = _pattern(_PATH_NAME_RE)(value)
    if value in (".", "..") or value.startswith("."):
        raise ValueError("bad format")
    return value


def _service_id(value) -> str:
    if not isinstance(value, str):
        raise ValueError("not a string")
    parsed = uuid.UUID(value)
    if str(parsed) != value:
        raise ValueError("not a canonical uuid")
    return value


def _mode(value) -> str:
    if value not in ("rw", "ro"):
        raise ValueError("must be rw or ro")
    return value


WORKLOADS = ("jupyter", "terminal")


def _workload(value) -> str:
    if value not in WORKLOADS:
        raise ValueError("must be one of " + ", ".join(WORKLOADS))
    return value


SCHEMAS = {
    "health": {},
    "ensure_identity": {
        "uid": _int,
        "hub_username": _pattern(_USERNAME_RE),
    },
    "ensure_project": {
        "project_id": _int,
        "gid": _int,
        "owner": _path_name,
        "slug": _path_name,
        "relabel": _bool,
    },
    "submit": {
        "service_id": _service_id,
        "project_id": _int,
        "uid": _int,
        "token": _pattern(_TOKEN_RE),
        "mode": _mode,
        "cpus": _int,
        "mem_gb": _int,
        "time_min": _int,
    },
    "cancel": {
        "service_id": _service_id,
    },
    "kill_all": {},
}

#: Optional fields: (check, default). Closed like SCHEMAS; absent means default.
OPTIONAL = {
    "submit": {"workload": (_workload, "jupyter")},
}


def parse_request(raw: bytes) -> tuple[str, dict]:
    """Return ``(verb, fields)`` or raise :class:`ProtocolError`."""
    if len(raw) > MAX_REQUEST_BYTES:
        raise ProtocolError("too_large")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ProtocolError("bad_encoding") from None
    if "\0" in text:
        raise ProtocolError("bad_encoding")
    try:
        obj = json.loads(text)
    except (json.JSONDecodeError, RecursionError):
        raise ProtocolError("bad_json") from None
    if not isinstance(obj, dict):
        raise ProtocolError("bad_json", "not an object")
    verb = obj.pop("verb", None)
    if not isinstance(verb, str) or verb not in SCHEMAS:
        raise ProtocolError("unknown_verb")
    schema = SCHEMAS[verb]
    optional = OPTIONAL.get(verb, {})
    missing = set(schema) - set(obj)
    extra = set(obj) - set(schema) - set(optional)
    if missing:
        raise ProtocolError("missing_field", ",".join(sorted(missing)))
    if extra:
        raise ProtocolError("unknown_field", ",".join(sorted(extra)))
    fields = {}
    for key, check in schema.items():
        try:
            fields[key] = check(obj[key])
        except ValueError as exc:
            raise ProtocolError("bad_field", f"{key}: {exc}") from None
    for key, (check, default) in optional.items():
        try:
            fields[key] = check(obj[key]) if key in obj else default
        except ValueError as exc:
            raise ProtocolError("bad_field", f"{key}: {exc}") from None
    return verb, fields


def encode_reply(ok: bool, **fields) -> bytes:
    return (json.dumps({"ok": ok, **fields}, sort_keys=True) + "\n").encode()
