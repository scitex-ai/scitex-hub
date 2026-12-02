"""Which projects a deployment opens to people outside them.

A project is shown to people outside it (signed out, or signed in but not a
member) through the read-only Live Paper only when the deployment names it
explicitly AND the project itself is public. Being public alone is not
enough: a public project keeps its ordinary file pages, but its Live Paper is
opened to outsiders only for a project the deployment names. Two settings
name projects:

* ``SCITEX_HUB_SHOWCASE_PROJECT`` (``owner/slug``): the guided demo's project
  (``/demo/``).
* ``SCITEX_HUB_PUBLISHED_PAPERS`` (``alias=owner/slug, ...``): papers a
  deployment publishes under a stable address, ``/papers/<alias>/``. An alias
  may carry a version, e.g. ``clew=me/clew-paper, clew/v0.1=me/clew-paper-v0-1``.

Empty settings name nothing.
"""

from __future__ import annotations

import re

from django.conf import settings

#: A paper alias: lower-case words joined by ``-``, ``_`` or ``.``, with at
#: most one ``/`` for a version (``clew``, ``clew/v0.1``).
_ALIAS = re.compile(r"[a-z0-9][a-z0-9._-]*(/[a-z0-9][a-z0-9._-]*)?")


def _owner_slug(value: str) -> tuple[str, str] | None:
    owner, _, slug = (value or "").strip().partition("/")
    if not owner or not slug or "/" in slug:
        return None
    return owner, slug


def showcase_owner_slug() -> tuple[str, str] | None:
    """``(owner, slug)`` named by ``SCITEX_HUB_SHOWCASE_PROJECT``, or None."""
    return _owner_slug(getattr(settings, "SCITEX_HUB_SHOWCASE_PROJECT", "") or "")


def published_papers() -> dict[str, tuple[str, str]]:
    """``{alias: (owner, slug)}`` named by ``SCITEX_HUB_PUBLISHED_PAPERS``.

    Malformed entries are skipped, never guessed at.
    """
    papers: dict[str, tuple[str, str]] = {}
    for entry in (getattr(settings, "SCITEX_HUB_PUBLISHED_PAPERS", "") or "").split(
        ","
    ):
        alias, sep, target = entry.partition("=")
        alias = alias.strip().strip("/").lower()
        owner_slug = _owner_slug(target)
        if sep and owner_slug and _ALIAS.fullmatch(alias):
            papers[alias] = owner_slug
    return papers


def is_showcase(project, username: str, slug: str) -> bool:
    """Whether ``project`` at ``/<username>/<slug>/`` is open to outsiders.

    True for a PUBLIC project named by either setting.
    """
    if getattr(project, "visibility", "private") != "public":
        return False
    named = set(published_papers().values())
    flagged = showcase_owner_slug()
    if flagged is not None:
        named.add(flagged)
    key = (username.lower(), slug.lower())
    return any(key == (owner.lower(), name.lower()) for owner, name in named)


# EOF
