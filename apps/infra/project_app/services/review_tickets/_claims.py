"""Claim ids of a project's Live Paper (its bundle's ``claims.json``)."""

from __future__ import annotations

import json
from pathlib import Path

#: Where a project keeps its Live Paper bundle, most specific first; the same
#: order as the Live Paper app's ``BUNDLE_LOCATIONS``.
BUNDLE_LOCATIONS = ("data/live_paper/bundle", "data/live_paper/built", ".")


def _claims_file(project) -> Path | None:
    try:
        root = Path(project.get_local_path()).resolve()
    except Exception:  # noqa: BLE001 - a project without files has no claims
        return None
    for location in BUNDLE_LOCATIONS:
        candidate = (root / location / "claims.json").resolve()
        if candidate.is_file() and candidate.is_relative_to(root):
            return candidate
    return None


def _items(data):
    claims = data.get("claims", data) if isinstance(data, dict) else data
    if isinstance(claims, dict):
        return [(str(k), v) for k, v in claims.items()]
    if isinstance(claims, list):
        return [
            (str(c.get("id") or c.get("claim_id") or ""), c)
            for c in claims
            if isinstance(c, dict)
        ]
    return []


def _text(body) -> str:
    if isinstance(body, dict):
        for key in ("text", "statement", "claim_value", "label", "context", "value"):
            if body.get(key):
                return " ".join(str(body[key]).split())[:160]
    return ""


def claims_of(project) -> dict:
    """``{claim id: short text}`` from the project's Live Paper ``claims.json``.

    Accepts the shapes in use: ``{"claims": {id: {...}}}``,
    ``{"claims": [{"id": ...}, ...]}`` or the bare dict/list. A missing or
    unreadable file gives ``{}``: such a paper takes untagged tickets only.
    A file reached through a link out of the project is ignored.
    """
    path = _claims_file(project)
    if path is None:
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {claim_id: _text(body) for claim_id, body in _items(data) if claim_id}


# EOF
