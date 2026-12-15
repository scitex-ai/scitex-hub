"""Claim ids of a project's Live Paper (its bundle's ``claims.json``).

Where the bundle lives and how ``claims.json`` is read is the open-review
domain's (``scitex_agentic_journal.open_review.read_claims``); the hub only
says where the project's files are.
"""

from __future__ import annotations

from scitex_agentic_journal import open_review as aj


def claims_of(project) -> dict:
    """``{claim id: short text}`` from the project's Live Paper ``claims.json``.

    A project without files, or without a readable file, gives ``{}``: such a
    paper takes untagged tickets only.
    """
    try:
        root = project.get_local_path()
    except Exception:  # noqa: BLE001 - a project without files has no claims
        return {}
    return aj.read_claims(root)


# EOF
