"""A user's own key for web search (Brave Search), encrypted, never shown again.

The operator, 2026-12-22 (uids 3656-3658): a search runs on the Hub's key for a
fee in Hub credit, and a user may bring their own key. Theirs is used first,
for their searches only and at no charge, whether the AI pane or an API key of the user asks
(``settings.SCITEX_WEB_SEARCH_KEY_HOOK`` names :func:`key_of`).
"""

from __future__ import annotations

import os
import re

import requests
from django.contrib.auth import get_user_model

from .models import IntegrationConnection

SERVICE = "brave_search"
#: What a key may look like: one word of plain characters.
_KEY = re.compile(r"[A-Za-z0-9_-]{16,200}")


def _row(user):
    if user is None or not getattr(user, "pk", None):
        return None
    return IntegrationConnection.objects.filter(user=user, service=SERVICE).first()


def key_of(user) -> str:
    """The user's own key, or ""."""
    row = _row(user)
    return row.get_api_key() if row is not None and row.api_key else ""


def has_key(user) -> bool:
    return bool(key_of(user))


def user_id_has_key(user_id) -> bool:
    """:func:`has_key` by the user's id (``CREDITS["own_key_operations"]``)."""
    return has_key(get_user_model().objects.filter(pk=user_id).first())


def is_key(text: str) -> bool:
    return bool(_KEY.fullmatch(text or ""))


def try_key(key: str) -> str:
    """One real search with *key*: "works", "refused", or "silent" (no usable answer)."""
    from scitex_web import search

    try:
        answer = requests.get(
            os.environ.get(search.ENDPOINT_ENV) or search.ENDPOINT,
            params={"q": "SciTeX", "count": 1},
            headers={"X-Subscription-Token": key, "Accept": "application/json"},
            timeout=search.SECONDS,
            allow_redirects=False,
        )
    except requests.RequestException:
        return "silent"
    # 429: the service knows the key, its allowance is used up or asked too fast.
    if answer.status_code in (200, 429):
        return "works"
    # The query above is always valid, so 422 is the service's word for a bad key.
    return "refused" if answer.status_code in (401, 403, 422) else "silent"


def save_key(user, key: str) -> None:
    """Keep *key* (checked with :func:`is_key`), in place of an earlier one."""
    if not is_key(key):
        raise ValueError("not a key")
    row = _row(user) or IntegrationConnection(user=user, service=SERVICE)
    row.set_api_key(key)
    row.status = "active"
    row.save()


def remove_key(user) -> None:
    row = _row(user)
    if row is not None:
        row.delete()
