"""Which template a new paper is made from.

The one the installed scitex-writer carries, unless the deployment names another
(``SCITEX_WRITER_TEMPLATE_BRANCH``, ``_TAG`` or ``_URL``); a named one is cloned.
"""

from __future__ import annotations

from django.conf import settings


def writer_template() -> dict:
    """What to hand to scitex-writer as keywords: only what the deployment names."""
    named = {
        "branch": settings.SCITEX_WRITER_TEMPLATE_BRANCH,
        "tag": settings.SCITEX_WRITER_TEMPLATE_TAG,
        "template_url": settings.SCITEX_WRITER_TEMPLATE_URL,
    }
    # "null" is how some environment files say "none".
    return {
        key: value
        for key, value in named.items()
        if value not in (None, "", "null", "None")
    }
