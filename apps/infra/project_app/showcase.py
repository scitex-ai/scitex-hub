"""Which project is the deployment's public showcase.

A project is shown to people outside it (signed out, or signed in but not a
member) through the no-sign-up demo surfaces only when the deployment names
it explicitly in ``SCITEX_HUB_SHOWCASE_PROJECT`` (``owner/slug``) AND the
project itself is public. Being public alone is not enough: a public project
keeps its ordinary file pages, but its Live Paper is opened to outsiders only
for the flagged showcase. An empty setting flags nothing.
"""

from __future__ import annotations

from django.conf import settings


def showcase_owner_slug() -> tuple[str, str] | None:
    """``(owner, slug)`` named by ``SCITEX_HUB_SHOWCASE_PROJECT``, or None."""
    owner, _, slug = (
        (getattr(settings, "SCITEX_HUB_SHOWCASE_PROJECT", "") or "")
        .strip()
        .partition("/")
    )
    if not owner or not slug or "/" in slug:
        return None
    return owner, slug


def is_showcase(project, username: str, slug: str) -> bool:
    """Whether ``project`` at ``/<username>/<slug>/`` is the public showcase."""
    flagged = showcase_owner_slug()
    return (
        flagged is not None
        and getattr(project, "visibility", "private") == "public"
        and (username.lower(), slug.lower()) == (flagged[0].lower(), flagged[1].lower())
    )


# EOF
