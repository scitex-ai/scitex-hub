"""Which projects a deployment opens to people outside them.

A project is shown to people outside it (signed out, or signed in but not a
member) through the read-only Live Paper only when the deployment names it
explicitly AND the project itself is public. Being public alone is not
enough: a public project keeps its ordinary file pages, but its Live Paper is
opened to outsiders only for a project the deployment names. Two settings
name projects:

* ``SCITEX_HUB_SHOWCASE_PROJECT`` (``owner/slug``): the guided demo's project
  (``/demo/``).
* ``SCITEX_HUB_PUBLISHED_PAPERS`` (``owner/slug, ...``): papers a deployment
  publishes, read at their Live Paper URL
  (``/apps/live-paper/?project=<owner>/<slug>``), e.g.
  ``me/clew-paper, me/clew-paper-v0-1`` for a paper and a pinned version.

Empty settings name nothing.
"""

from __future__ import annotations

from django.conf import settings


def _owner_slug(value: str) -> tuple[str, str] | None:
    owner, _, slug = (value or "").strip().partition("/")
    if not owner or not slug or "/" in slug:
        return None
    return owner, slug


def showcase_owner_slug() -> tuple[str, str] | None:
    """``(owner, slug)`` named by ``SCITEX_HUB_SHOWCASE_PROJECT``, or None."""
    return _owner_slug(getattr(settings, "SCITEX_HUB_SHOWCASE_PROJECT", "") or "")


def published_papers() -> set[tuple[str, str]]:
    """``{(owner, slug), ...}`` named by ``SCITEX_HUB_PUBLISHED_PAPERS``.

    Malformed entries are skipped, never guessed at.
    """
    papers: set[tuple[str, str]] = set()
    for entry in (getattr(settings, "SCITEX_HUB_PUBLISHED_PAPERS", "") or "").split(
        ","
    ):
        owner_slug = None if "=" in entry else _owner_slug(entry)
        if owner_slug is not None:
            papers.add(owner_slug)
    return papers


def is_showcase(project, username: str, slug: str) -> bool:
    """Whether ``project`` at ``/<username>/<slug>/`` is open to outsiders.

    True for a PUBLIC project named by either setting.
    """
    if getattr(project, "visibility", "private") != "public":
        return False
    named = published_papers()
    flagged = showcase_owner_slug()
    if flagged is not None:
        named.add(flagged)
    key = (username.lower(), slug.lower())
    return any(key == (owner.lower(), name.lower()) for owner, name in named)


# EOF
