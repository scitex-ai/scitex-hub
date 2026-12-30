"""Accounts that the monthly limit counts and never stops.

The site's administrators, and the accounts its operator names in
``SPEND_CONTROLS["never_stopped"]`` (``SCITEX_HUB_SPEND_NEVER_STOPPED_ACCOUNTS``):
nobody could look after the site from an account that its own limits have
closed. It lifts the stop only: no other right, no other quota.
"""

from __future__ import annotations

import functools
import logging

from django.conf import settings

logger = logging.getLogger("scitex")


@functools.lru_cache(maxsize=1)
def log_unknown_names(names: frozenset) -> None:
    """Say once which names of the setting belong to nobody; nothing else follows."""
    from django.contrib.auth import get_user_model

    known = set(
        get_user_model()
        .objects.filter(username__in=names)
        .values_list("username", flat=True)
    )
    for name in sorted(names - known):
        logger.warning(
            "SCITEX_HUB_SPEND_NEVER_STOPPED_ACCOUNTS: no account is named %r", name
        )


def is_never_stopped(user) -> bool:
    names = frozenset(settings.SPEND_CONTROLS.get("never_stopped") or ())
    if names:
        log_unknown_names(names)
    return bool(
        getattr(user, "is_staff", False)
        or getattr(user, "is_superuser", False)
        or getattr(user, "username", None) in names
    )


def mode_for(user) -> str:
    """``enforce`` or ``shadow`` (count, alert and log only) for this account."""
    return "shadow" if is_never_stopped(user) else settings.SPEND_CONTROLS["mode"]


__all__ = ["is_never_stopped", "log_unknown_names", "mode_for"]
